"""上传文件校验、文本抽取与分块（M3 同步入库）。"""

from __future__ import annotations

import csv
import io
import re
from html.parser import HTMLParser
from pathlib import PurePosixPath

from blissagent.common.errors import bad_request

EXTENSION_KINDS: dict[str, str] = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
    ".html": "html",
    ".htm": "html",
    ".csv": "csv",
}

_BINARY_MAGIC = (
    b"%PDF-",
    b"PK\x03\x04",
    b"\x89PNG",
    b"\xff\xd8\xff",
    b"\xd0\xcf\x11\xe0",
    b"\x1f\x8b",
    b"{\\rtf",
)

_SEPARATORS = ("\n\n", "\n", "。", "！", "？", "；", ". ", "! ", "? ", "; ", " ")


def validate_upload_filename(raw_name: str) -> tuple[str, str, str]:
    """返回 (展示名, 小写扩展名, 类型)；兼容旧式 Windows 路径文件名。"""
    name = (raw_name or "").replace("\\", "/")
    base = PurePosixPath(name).name.strip()
    if not base or base in {".", ".."} or any(ord(ch) < 32 for ch in base):
        raise bad_request("文件名不合法")
    if len(base) > 255:
        raise bad_request("文件名过长")
    suffix = PurePosixPath(base).suffix.lower()
    kind = EXTENSION_KINDS.get(suffix)
    if kind is None:
        raise bad_request("不支持的文件类型，仅支持 Markdown、TXT、HTML、CSV")
    return base, suffix, kind


class _HtmlTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"script", "style"}:
            self._skip += 1
        elif tag in {
            "p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
            "section", "article", "blockquote", "pre",
        }:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._parts.append(data)

    def text(self) -> str:
        return "".join(self._parts)


def _html_to_text(text: str) -> str:
    parser = _HtmlTextExtractor()
    parser.feed(text)
    parser.close()
    return parser.text()


def _csv_to_text(text: str) -> str:
    csv.field_size_limit(1024 * 1024)
    rows: list[str] = []
    for row in csv.reader(io.StringIO(text)):
        cells = [re.sub(r"\s+", " ", cell).strip() for cell in row]
        cells = [cell for cell in cells if cell]
        if cells:
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def _normalize(text: str) -> str:
    text = text.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    blank = False
    for raw_line in text.split("\n"):
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if line:
            lines.append(line)
            blank = False
        elif not blank:
            lines.append("")
            blank = True
    return "\n".join(lines).strip()


def decode_and_parse(*, kind: str, content: bytes) -> str:
    """按扩展名抽取文本；内容视为不可信数据，不做任何指令解析。"""
    if not content or b"\x00" in content or content.startswith(_BINARY_MAGIC):
        raise bad_request("文件格式不受支持")
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise bad_request("文件必须为 UTF-8 编码") from exc
    if kind == "html":
        text = _html_to_text(text)
    elif kind == "csv":
        text = _csv_to_text(text)
    normalized = _normalize(text)
    if not normalized:
        raise bad_request("文件内容为空")
    return normalized


def split_text(
    text: str, *, chunk_size: int, overlap: int, max_chunks: int
) -> list[str]:
    """按自然边界切分并保留 overlap；返回非空块列表。"""
    remaining = text.strip()
    if not remaining:
        return []
    chunks: list[str] = []
    start = 0
    n = len(remaining)
    half = chunk_size // 2
    while start < n:
        end = min(start + chunk_size, n)
        if end < n:
            window = remaining[start + half : end]
            for separator in _SEPARATORS:
                index = window.rfind(separator)
                if index >= 0:
                    end = start + half + index + len(separator)
                    break
        piece = remaining[start:end].strip()
        if piece:
            chunks.append(piece)
            if len(chunks) > max_chunks:
                raise bad_request("文档分块数量超过限制，请拆分后上传")
        if end >= n:
            break
        next_start = max(end - overlap, start + 1)
        while next_start < n and remaining[next_start].isspace():
            next_start += 1
        if next_start <= start:
            next_start = start + 1
        start = next_start
    return chunks
