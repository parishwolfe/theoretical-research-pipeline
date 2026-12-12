#!/usr/bin/env python3
"""PDF & SVG helper utilities for theoretical-research-pipeline.

Uses macOS native Swift (PDFKit, AppKit, WebKit) with optional pypdf / exiftool
support so the pipeline runs cleanly with zero external Python packages.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from config import find_executable

SWIFT_EXTRACT_SCRIPT = r"""
import Foundation
import PDFKit

guard CommandLine.arguments.count >= 2 else {
    fputs("Usage: extract <pdf_path>\n", stderr)
    exit(1)
}
let path = CommandLine.arguments[1]
let url = URL(fileURLWithPath: path)
guard let doc = PDFDocument(url: url) else {
    fputs("Error: Could not open PDF at \(path)\n", stderr)
    exit(2)
}

var meta: [String: String] = [:]
if let attrs = doc.documentAttributes {
    for (k, v) in attrs {
        let key = String(describing: k)
        if let arr = v as? [Any] {
            meta[key] = arr.map { String(describing: $0) }.joined(separator: ", ")
        } else {
            meta[key] = String(describing: v)
        }
    }
}

var pages: [[String: Any]] = []
for i in 0..<doc.pageCount {
    if let page = doc.page(at: i) {
        let text = page.string ?? ""
        let bounds = page.bounds(for: .mediaBox)
        pages.append([
            "page": i + 1,
            "width": bounds.width,
            "height": bounds.height,
            "annotation_count": page.annotations.count,
            "text": text,
        ])
    }
}

let output: [String: Any] = [
    "path": path,
    "page_count": doc.pageCount,
    "metadata": meta,
    "pages": pages,
]

let data = try JSONSerialization.data(withJSONObject: output, options: [.prettyPrinted])
FileHandle.standardOutput.write(data)
"""

SWIFT_RENDER_PAGES_SCRIPT = r"""
import Foundation
import PDFKit
import AppKit

guard CommandLine.arguments.count >= 3 else {
    fputs("Usage: render <pdf_path> <out_dir> [dpi]\n", stderr)
    exit(1)
}
let path = CommandLine.arguments[1]
let outDir = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
let dpi = CommandLine.arguments.count >= 4 ? (Double(CommandLine.arguments[3]) ?? 150.0) : 150.0
let scale = CGFloat(dpi / 72.0)

try FileManager.default.createDirectory(at: outDir, withIntermediateDirectories: true)
guard let doc = PDFDocument(url: URL(fileURLWithPath: path)) else {
    fputs("Error: Could not open PDF at \(path)\n", stderr)
    exit(2)
}

var rendered: [String] = []
for i in 0..<doc.pageCount {
    guard let page = doc.page(at: i) else { continue }
    let bounds = page.bounds(for: .mediaBox)
    let width = max(1, Int(bounds.width * scale))
    let height = max(1, Int(bounds.height * scale))
    guard let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil,
        pixelsWide: width,
        pixelsHigh: height,
        bitsPerSample: 8,
        samplesPerPixel: 4,
        hasAlpha: true,
        isPlanar: false,
        colorSpaceName: .deviceRGB,
        bytesPerRow: 0,
        bitsPerPixel: 0
    ) else { continue }

    NSGraphicsContext.saveGraphicsState()
    if let ctx = NSGraphicsContext(bitmapImageRep: rep) {
        NSGraphicsContext.current = ctx
        let cg = ctx.cgContext
        cg.setFillColor(NSColor.white.cgColor)
        cg.fill(CGRect(x: 0, y: 0, width: width, height: height))
        cg.scaleBy(x: scale, y: scale)
        page.draw(with: .mediaBox, to: cg)
    }
    NSGraphicsContext.restoreGraphicsState()

    if let pngData = rep.representation(using: .png, properties: [:]) {
        let filename = String(format: "page-%03d.png", i + 1)
        let outFile = outDir.appendingPathComponent(filename)
        try pngData.write(to: outFile)
        rendered.append(outFile.path)
    }
}

let jsonData = try JSONSerialization.data(withJSONObject: ["rendered": rendered], options: [.prettyPrinted])
FileHandle.standardOutput.write(jsonData)
"""

SWIFT_UPDATE_META_SCRIPT = r"""
import Foundation
import PDFKit

guard CommandLine.arguments.count >= 3 else {
    fputs("Usage: update_meta <pdf_path> <meta_json>\n", stderr)
    exit(1)
}
let path = CommandLine.arguments[1]
let metaJson = CommandLine.arguments[2]
let url = URL(fileURLWithPath: path)
guard let doc = PDFDocument(url: url) else {
    fputs("Error: Could not open PDF at \(path)\n", stderr)
    exit(2)
}
guard let jsonData = metaJson.data(using: .utf8),
      let parsed = try JSONSerialization.jsonObject(with: jsonData) as? [String: Any] else {
    fputs("Error: Invalid metadata JSON\n", stderr)
    exit(3)
}

var attrs = doc.documentAttributes ?? [:]
if let title = parsed["title"] as? String, !title.isEmpty {
    attrs[PDFDocumentAttribute.titleAttribute] = title
}
if let author = parsed["author"] as? String, !author.isEmpty {
    attrs[PDFDocumentAttribute.authorAttribute] = author
}
if let subject = parsed["subject"] as? String, !subject.isEmpty {
    attrs[PDFDocumentAttribute.subjectAttribute] = subject
}
if let keywords = parsed["keywords"] as? [String], !keywords.isEmpty {
    attrs[PDFDocumentAttribute.keywordsAttribute] = keywords
} else if let kwStr = parsed["keywords"] as? String, !kwStr.isEmpty {
    attrs[PDFDocumentAttribute.keywordsAttribute] = kwStr.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }
}
doc.documentAttributes = attrs

let tmpURL = url.deletingLastPathComponent().appendingPathComponent(".\(url.lastPathComponent).tmp.pdf")
guard doc.write(to: tmpURL) else {
    fputs("Error: Failed to write updated PDF\n", stderr)
    exit(4)
}
try FileManager.default.replaceItemAt(url, withItemAt: tmpURL)
print("OK")
"""

SWIFT_SVG_TO_PDF_SCRIPT = r'''
import Foundation
import AppKit
import WebKit

guard CommandLine.arguments.count >= 5 else {
    fputs("Usage: svg_to_pdf <svg_path> <pdf_path> <width> <height>\n", stderr)
    exit(1)
}
let svgPath = CommandLine.arguments[1]
let outPath = CommandLine.arguments[2]
let width = Double(CommandLine.arguments[3]) ?? 800.0
let height = Double(CommandLine.arguments[4]) ?? 500.0

let svgContent = try String(contentsOfFile: svgPath, encoding: .utf8)
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)

class SvgRenderer: NSObject, WKNavigationDelegate {
    let wv: WKWebView
    let outPath: String
    let rect: NSRect
    init(outPath: String, width: Double, height: Double) {
        self.outPath = outPath
        self.rect = NSRect(x: 0, y: 0, width: width, height: height)
        let cfg = WKWebViewConfiguration()
        self.wv = WKWebView(frame: self.rect, configuration: cfg)
        super.init()
        self.wv.navigationDelegate = self
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        let pdfCfg = WKPDFConfiguration()
        pdfCfg.rect = self.rect
        webView.createPDF(configuration: pdfCfg) { result in
            switch result {
            case .success(let data):
                do {
                    try data.write(to: URL(fileURLWithPath: self.outPath))
                    print("OK")
                    exit(0)
                } catch {
                    fputs("Error writing PDF: \(error)\n", stderr)
                    exit(2)
                }
            case .failure(let err):
                fputs("Error rendering SVG to PDF: \(err)\n", stderr)
                exit(3)
            }
        }
    }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        fputs("WebView navigation failed: \(error)\n", stderr)
        exit(4)
    }
}

let renderer = SvgRenderer(outPath: outPath, width: width, height: height)
let html = """
<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>
html, body { margin: 0; padding: 0; width: \(width)px; height: \(height)px; background: transparent; overflow: hidden; }
svg { display: block; width: \(width)px; height: \(height)px; }
</style>
</head>
<body>\(svgContent)</body>
</html>
"""
renderer.wv.loadHTMLString(html, baseURL: URL(fileURLWithPath: svgPath).deletingLastPathComponent())
RunLoop.main.run(until: Date(timeIntervalSinceNow: 15.0))
fputs("Error: Timed out converting SVG to PDF\n", stderr)
exit(5)
'''


def _run_swift(script: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    swift_bin = find_executable("swift") or "/usr/bin/swift"
    with tempfile.NamedTemporaryFile("w", suffix=".swift", delete=False, encoding="utf-8") as f:
        f.write(script)
        script_path = Path(f.name)
    try:
        return subprocess.run(
            [swift_bin, str(script_path), *args],
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        script_path.unlink(missing_ok=True)


def extract_pdf(pdf_path: Path) -> dict[str, Any]:
    """Extract text page-by-page and document metadata from a PDF."""
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    # Prefer macOS native PDFKit via Swift for highest fidelity on macOS
    proc = _run_swift(SWIFT_EXTRACT_SCRIPT, [str(pdf_path.resolve())])
    if proc.returncode == 0 and proc.stdout.strip():
        return json.loads(proc.stdout)

    # Fallback to pypdf if available
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(pdf_path))
        meta = {str(k).lstrip("/"): str(v) for k, v in (reader.metadata or {}).items()}
        pages = []
        for idx, page in enumerate(reader.pages, start=1):
            pages.append(
                {
                    "page": idx,
                    "text": page.extract_text() or "",
                    "annotation_count": len(page.get("/Annots", []) or []),
                }
            )
        return {
            "path": str(pdf_path.resolve()),
            "page_count": len(reader.pages),
            "metadata": meta,
            "pages": pages,
        }
    except ImportError as exc:
        raise RuntimeError(
            f"PDF text extraction failed (swift rc={proc.returncode}: {proc.stderr.strip()}) "
            "and pypdf is not installed."
        ) from exc


def render_pdf_pages(pdf_path: Path, out_dir: Path, dpi: int = 150) -> list[str]:
    """Render each page of a PDF to PNG images inside out_dir."""
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = _run_swift(SWIFT_RENDER_PAGES_SCRIPT, [str(pdf_path.resolve()), str(out_dir.resolve()), str(dpi)])
    if proc.returncode != 0:
        raise RuntimeError(f"Failed to render PDF pages: {proc.stderr.strip()}")
    data = json.loads(proc.stdout)
    return data.get("rendered", [])


def _normalize_for_fidelity(text: str, strip_markdown: bool = False) -> list[str]:
    text = unicodedata.normalize("NFKC", text)
    # Repair common PDF ligatures & hyphenated line breaks
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)
    text = text.replace("\u00ad", "")  # soft hyphen
    if strip_markdown:
        # Remove YAML frontmatter if any
        text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.DOTALL)
        # Remove image markdown links while keeping alt text
        text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r" \1 ", text)
        # Convert markdown links [label](url) -> label
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r" \1 ", text)
        # Remove code fences markers and heading hashes
        text = re.sub(r"```[A-Za-z0-9_-]*", " ", text)
        text = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", text)
        # Remove LaTeX structural commands (keep words inside braces)
        text = re.sub(r"\\[a-zA-Z]+\*?", " ", text)
    # Normalize punctuation and case to compare word tokens
    text = text.lower()
    tokens = re.findall(r"[a-z0-9]+", text)
    return tokens


def verify_fidelity(source_pdf: Path, markdown_path: Path) -> dict[str, Any]:
    """Compare normalized word sequences between source PDF and converted Markdown."""
    extracted = extract_pdf(source_pdf)
    pdf_text = "\n\n".join(page.get("text", "") for page in extracted.get("pages", []))
    md_text = markdown_path.read_text(encoding="utf-8")

    pdf_tokens = _normalize_for_fidelity(pdf_text, strip_markdown=False)
    md_tokens = _normalize_for_fidelity(md_text, strip_markdown=True)

    matcher = difflib.SequenceMatcher(None, pdf_tokens, md_tokens, autojunk=False)
    ratio = matcher.ratio()

    missing_segments: list[str] = []
    extra_segments: list[str] = []
    matched_source_words = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            matched_source_words += i2 - i1
        elif tag in ("delete", "replace"):
            seg = " ".join(pdf_tokens[i1:i2])
            if seg and len(missing_segments) < 25:
                missing_segments.append(seg[:180])
            if tag == "replace":
                extra = " ".join(md_tokens[j1:j2])
                if extra and len(extra_segments) < 25:
                    extra_segments.append(extra[:180])
        elif tag == "insert":
            extra = " ".join(md_tokens[j1:j2])
            if extra and len(extra_segments) < 25:
                extra_segments.append(extra[:180])

    source_coverage = (matched_source_words / len(pdf_tokens)) if pdf_tokens else 1.0
    return {
        "source_pdf": str(source_pdf),
        "markdown_file": str(markdown_path),
        "source_word_count": len(pdf_tokens),
        "markdown_word_count": len(md_tokens),
        "sequence_similarity": round(ratio, 4),
        "source_word_coverage": round(source_coverage, 4),
        "missing_from_markdown_samples": missing_segments,
        "extra_in_markdown_samples": extra_segments,
    }


def update_pdf_metadata(
    pdf_path: Path,
    title: str = "",
    author: str = "",
    subject: str = "",
    keywords: list[str] | str = "",
) -> str:
    """Update PDF metadata via pypdf, exiftool, or macOS Swift PDFKit."""
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    kw_str = ", ".join(keywords) if isinstance(keywords, list) else str(keywords)

    # 1. Try pypdf
    try:
        from pypdf import PdfReader, PdfWriter  # type: ignore

        reader = PdfReader(str(pdf_path))
        writer = PdfWriter()
        writer.append(reader)
        meta = dict(reader.metadata or {})
        if title:
            meta["/Title"] = title
        if author:
            meta["/Author"] = author
        if subject:
            meta["/Subject"] = subject
        if kw_str:
            meta["/Keywords"] = kw_str
        writer.add_metadata(meta)
        tmp_path = pdf_path.with_suffix(".tmp.pdf")
        with tmp_path.open("wb") as fh:
            writer.write(fh)
        tmp_path.replace(pdf_path)
        return "pypdf"
    except ImportError:
        pass

    # 2. Try exiftool
    exiftool_bin = find_executable("exiftool")
    if exiftool_bin:
        cmd = [exiftool_bin, "-overwrite_original"]
        if title:
            cmd.append(f"-Title={title}")
        if author:
            cmd.append(f"-Author={author}")
        if subject:
            cmd.append(f"-Subject={subject}")
        if kw_str:
            cmd.append(f"-Keywords={kw_str}")
        cmd.append(str(pdf_path))
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            return "exiftool"

    # 3. Fallback to macOS native Swift PDFKit
    payload = json.dumps(
        {
            "title": title,
            "author": author,
            "subject": subject,
            "keywords": keywords if isinstance(keywords, list) else [k.strip() for k in kw_str.split(",") if k.strip()],
        }
    )
    proc = _run_swift(SWIFT_UPDATE_META_SCRIPT, [str(pdf_path.resolve()), payload])
    if proc.returncode == 0:
        return "swift-pdfkit"

    raise RuntimeError(f"Could not update PDF metadata: {proc.stderr.strip()}")


def _parse_svg_dimensions(svg_path: Path) -> tuple[float, float]:
    """Read width/height or viewBox from an SVG file, defaulting to (800, 500)."""
    try:
        tree = ET.parse(svg_path)
        root = tree.getroot()
        vb = root.attrib.get("viewBox") or root.attrib.get("viewbox")
        if vb:
            parts = [float(p) for p in re.split(r"[\s,]+", vb.strip()) if p]
            if len(parts) == 4 and parts[2] > 0 and parts[3] > 0:
                return (parts[2], parts[3])
        w_raw = root.attrib.get("width", "")
        h_raw = root.attrib.get("height", "")
        w_m = re.match(r"([0-9.]+)", w_raw.strip())
        h_m = re.match(r"([0-9.]+)", h_raw.strip())
        if w_m and h_m:
            return (float(w_m.group(1)), float(h_m.group(1)))
    except Exception:
        pass
    return (800.0, 500.0)


def svg_to_pdf(svg_path: Path, pdf_path: Path) -> str:
    """Convert a standalone SVG figure into a vector PDF for Tectonic \\includegraphics."""
    if not svg_path.is_file():
        raise FileNotFoundError(f"SVG not found: {svg_path}")
    pdf_path.parent.mkdir(parents=True, exist_ok=True)

    rsvg = find_executable("rsvg-convert")
    if rsvg:
        proc = subprocess.run(
            [rsvg, "-f", "pdf", "-o", str(pdf_path), str(svg_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and pdf_path.is_file():
            return "rsvg-convert"

    width, height = _parse_svg_dimensions(svg_path)
    proc = _run_swift(
        SWIFT_SVG_TO_PDF_SCRIPT,
        [str(svg_path.resolve()), str(pdf_path.resolve()), f"{width:.2f}", f"{height:.2f}"],
    )
    if proc.returncode == 0 and pdf_path.is_file():
        return "swift-webkit"

    raise RuntimeError(f"Failed to convert SVG to PDF: {proc.stderr.strip()}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PDF & SVG tools for theoretical-research-pipeline.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ext = sub.add_parser("extract-text", help="Extract text and metadata from a PDF.")
    p_ext.add_argument("pdf", type=Path)
    p_ext.add_argument("--json", action="store_true", dest="as_json")

    p_ren = sub.add_parser("render-pages", help="Render PDF pages to PNG files.")
    p_ren.add_argument("pdf", type=Path)
    p_ren.add_argument("out_dir", type=Path)
    p_ren.add_argument("--dpi", type=int, default=150)

    p_fid = sub.add_parser("verify-fidelity", help="Compare word-for-word fidelity between PDF and Markdown.")
    p_fid.add_argument("source_pdf", type=Path)
    p_fid.add_argument("markdown", type=Path)

    p_meta = sub.add_parser("update-metadata", help="Update PDF document metadata.")
    p_meta.add_argument("pdf", type=Path)
    p_meta.add_argument("--title", default="")
    p_meta.add_argument("--author", default="")
    p_meta.add_argument("--subject", default="")
    p_meta.add_argument("--keywords", default="")

    p_svg = sub.add_parser("svg-to-pdf", help="Convert standalone SVG to vector PDF for Tectonic.")
    p_svg.add_argument("svg", type=Path)
    p_svg.add_argument("pdf", type=Path)

    args = parser.parse_args(argv)

    if args.command == "extract-text":
        data = extract_pdf(args.pdf)
        if args.as_json:
            print(json.dumps(data, indent=2, ensure_ascii=False))
        else:
            print(f"PDF: {data['path']}")
            print(f"Pages: {data['page_count']}")
            if data.get("metadata"):
                print("Metadata:", json.dumps(data["metadata"], ensure_ascii=False))
            for page in data.get("pages", []):
                print(f"\n=== PAGE {page['page']} ===")
                print(page.get("text", ""))
        return 0

    if args.command == "render-pages":
        files = render_pdf_pages(args.pdf, args.out_dir, dpi=args.dpi)
        print(json.dumps({"rendered": files}, indent=2))
        return 0

    if args.command == "verify-fidelity":
        report = verify_fidelity(args.source_pdf, args.markdown)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0

    if args.command == "update-metadata":
        backend = update_pdf_metadata(
            args.pdf,
            title=args.title,
            author=args.author,
            subject=args.subject,
            keywords=args.keywords,
        )
        print(f"Updated PDF metadata via {backend}: {args.pdf}")
        return 0

    if args.command == "svg-to-pdf":
        backend = svg_to_pdf(args.svg, args.pdf)
        print(f"Converted SVG to PDF via {backend}: {args.pdf}")
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
