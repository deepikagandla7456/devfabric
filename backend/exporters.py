"""Export DevFabric analysis results in JSON, Markdown, HTML, and PDF formats.

Uses only the Python standard library so all four export formats work
out-of-the-box without external PDF or templating dependencies.
"""

from __future__ import annotations

import html
import json
import re
import textwrap
from datetime import datetime, timezone
from typing import Any, Literal, Sequence

ExportFormat = Literal["json", "markdown", "html", "pdf"]
SUPPORTED_EXPORT_FORMATS: tuple[ExportFormat, ...] = ("json", "markdown", "html", "pdf")

MEDIA_TYPES: dict[ExportFormat, str] = {
    "json": "application/json; charset=utf-8",
    "markdown": "text/markdown; charset=utf-8",
    "html": "text/html; charset=utf-8",
    "pdf": "application/pdf",
}

FILE_EXTENSIONS: dict[ExportFormat, str] = {
    "json": "json",
    "markdown": "md",
    "html": "html",
    "pdf": "pdf",
}

_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9_-]+")


def _sanitize_stem(title: str) -> str:
    cleaned = _SAFE_STEM_RE.sub("-", title.strip().lower()).strip("-_")
    return (cleaned or "devfabric-report")[:60]


def _build_sections(
    *,
    title: str,
    operation: str,
    language: str,
    analysis: str,
    suggestions: Sequence[str],
    issues: Sequence[str],
    tests: Sequence[str],
    metadata: dict[str, Any],
) -> list[tuple[str, list[str]]]:
    sections: list[tuple[str, list[str]]] = [
        (
            "Overview",
            [
                f"Title: {title}",
                f"Operation: {operation}",
                f"Language: {language}",
                f"Exported: {datetime.now(timezone.utc).isoformat()}",
            ],
        )
    ]
    if analysis.strip():
        sections.append(("Analysis", analysis.splitlines()))
    if suggestions:
        sections.append(("Suggestions", [f"- {item}" for item in suggestions]))
    if issues:
        sections.append(("Issues", [f"- {item}" for item in issues]))
    if tests:
        sections.append(("Generated Tests", list(tests)))
    if metadata:
        sections.append(("Metadata", [f"{k}: {v}" for k, v in metadata.items()]))
    return sections


def _render_json(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _render_markdown(
    *,
    title: str,
    sections: list[tuple[str, list[str]]],
    tests: Sequence[str],
    language: str,
) -> bytes:
    lines: list[str] = [f"# {title}", ""]
    for heading, body_lines in sections:
        lines.append(f"## {heading}")
        lines.append("")
        if heading == "Generated Tests":
            for test_snippet in tests:
                lines.append(f"```{language}")
                lines.append(test_snippet)
                lines.append("```")
                lines.append("")
        else:
            lines.extend(body_lines)
            lines.append("")
    return "\n".join(lines).encode("utf-8")


def _render_html(
    *,
    title: str,
    sections: list[tuple[str, list[str]]],
    tests: Sequence[str],
) -> bytes:
    escaped_title = html.escape(title)
    blocks: list[str] = []
    for heading, body_lines in sections:
        escaped_heading = html.escape(heading)
        if heading == "Analysis":
            escaped_body = html.escape("\n".join(body_lines))
            blocks.append(f"<section><h2>{escaped_heading}</h2><pre>{escaped_body}</pre></section>")
        elif heading == "Generated Tests":
            snippets = "".join(f"<pre><code>{html.escape(snippet)}</code></pre>" for snippet in tests)
            blocks.append(f"<section><h2>{escaped_heading}</h2>{snippets}</section>")
        else:
            items = "".join(f"<li>{html.escape(line.lstrip('- ').strip())}</li>" for line in body_lines)
            blocks.append(f"<section><h2>{escaped_heading}</h2><ul>{items}</ul></section>")

    document = (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        f"  <title>{escaped_title}</title>\n"
        "  <style>\n"
        "    body { font-family: system-ui, sans-serif; max-width: 860px; margin: 2rem auto; "
        "padding: 0 1rem; color: #1f2328; line-height: 1.5; }\n"
        "    pre { background: #f6f8fa; border: 1px solid #d0d7de; border-radius: 6px; "
        "padding: 1rem; overflow-x: auto; white-space: pre-wrap; }\n"
        "    section { margin-bottom: 1.5rem; }\n"
        "  </style>\n"
        "</head>\n"
        "<body>\n"
        f"  <h1>{escaped_title}</h1>\n"
        f"  {''.join(blocks)}\n"
        "</body>\n"
        "</html>\n"
    )
    return document.encode("utf-8")


def _pdf_escape(text: str) -> str:
    safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _render_pdf(title: str, sections: list[tuple[str, list[str]]]) -> bytes:
    """Build a valid multi-page PDF 1.4 document using only the stdlib."""
    lines: list[str] = [title, "=" * min(len(title), 80), ""]
    for heading, body_lines in sections:
        lines.append(heading)
        lines.append("-" * min(len(heading), 80))
        for raw_line in body_lines:
            for sub_line in raw_line.splitlines() or [""]:
                wrapped = textwrap.wrap(sub_line, width=88, replace_whitespace=False) or [""]
                lines.extend(wrapped)
        lines.append("")

    lines_per_page = 48
    pages = [lines[idx : idx + lines_per_page] for idx in range(0, len(lines), lines_per_page)] or [[""]]

    objects: list[bytes] = []

    def add_object(data: bytes) -> int:
        objects.append(data)
        return len(objects)

    catalog_id = add_object(b"")  # placeholder
    pages_id = add_object(b"")  # placeholder
    font_id = add_object(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    page_ids: list[int] = []
    for page_lines in pages:
        commands = ["BT", "/F1 10 Tf", "50 760 Td", "14 TL"]
        for line in page_lines:
            commands.append(f"({_pdf_escape(line)}) Tj")
            commands.append("T*")
        commands.append("ET")
        stream = "\n".join(commands).encode("latin-1")
        content_id = add_object(
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream"
        )
        page_id = add_object(
            (
                f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>"
            ).encode("ascii")
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{idx} 0 obj\n".encode("ascii"))
        output.extend(obj)
        output.extend(b"\nendobj\n")

    xref_offset = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))

    output.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root {catalog_id} 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(output)


def export_analysis_result(
    export_format: ExportFormat,
    *,
    title: str = "DevFabric Analysis Report",
    operation: str = "explain",
    language: str = "python",
    analysis: str = "",
    suggestions: Sequence[str] = (),
    issues: Sequence[str] = (),
    tests: Sequence[str] = (),
    metadata: dict[str, Any] | None = None,
) -> tuple[bytes, str, str]:
    """Render an analysis result into ``export_format``.

    Returns ``(content_bytes, media_type, filename)``.
    """
    fmt = export_format.strip().lower()
    if fmt not in MEDIA_TYPES:
        supported = ", ".join(SUPPORTED_EXPORT_FORMATS)
        raise ValueError(f"Unsupported export format '{export_format}'. Supported: {supported}.")

    safe_meta = dict(metadata or {})
    filename = f"{_sanitize_stem(title)}.{FILE_EXTENSIONS[fmt]}"
    sections = _build_sections(
        title=title,
        operation=operation,
        language=language,
        analysis=analysis,
        suggestions=suggestions,
        issues=issues,
        tests=tests,
        metadata=safe_meta,
    )

    if fmt == "json":
        payload = {
            "title": title,
            "operation": operation,
            "language": language,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "analysis": analysis,
            "suggestions": list(suggestions),
            "issues": list(issues),
            "tests": list(tests),
            "metadata": safe_meta,
        }
        return _render_json(payload), MEDIA_TYPES["json"], filename
    if fmt == "markdown":
        return (
            _render_markdown(title=title, sections=sections, tests=tests, language=language),
            MEDIA_TYPES["markdown"],
            filename,
        )
    if fmt == "html":
        return _render_html(title=title, sections=sections, tests=tests), MEDIA_TYPES["html"], filename
    return _render_pdf(title, sections), MEDIA_TYPES["pdf"], filename
