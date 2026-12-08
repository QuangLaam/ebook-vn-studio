#!/usr/bin/env python3
"""Offline KOReader .sdr/metadata.*.lua highlight & note extractor to Markdown."""

from __future__ import annotations
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


class LuaTableParser:
    """Minimal deterministic parser for KOReader Lua table dumps (`return { ... }`)."""

    def __init__(self, text: str) -> None:
        # Strip single-line comments starting with --
        lines = [line for line in text.splitlines() if not line.lstrip().startswith("--")]
        self.src = "\n".join(lines)
        self.pos = 0
        self.n = len(self.src)

    def skip_ws(self) -> None:
        while self.pos < self.n and self.src[self.pos] in " \t\r\n":
            self.pos += 1

    def parse(self) -> Any:
        self.skip_ws()
        if self.src.startswith("return", self.pos):
            self.pos += 6
        return self.parse_value()

    def parse_value(self) -> Any:
        self.skip_ws()
        if self.pos >= self.n:
            return None
        ch = self.src[self.pos]
        if ch == "{":
            return self.parse_table()
        if ch in ('"', "'"):
            return self.parse_string()
        if self.src.startswith("true", self.pos):
            self.pos += 4
            return True
        if self.src.startswith("false", self.pos):
            self.pos += 5
            return False
        if self.src.startswith("nil", self.pos):
            self.pos += 3
            return None
        return self.parse_number()

    def parse_string(self) -> str:
        quote = self.src[self.pos]
        self.pos += 1
        out: list[str] = []
        while self.pos < self.n:
            ch = self.src[self.pos]
            if ch == "\\":
                self.pos += 1
                if self.pos >= self.n:
                    break
                esc = self.src[self.pos]
                escapes = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "'": "'", "\\": "\\"}
                out.append(escapes.get(esc, esc))
            elif ch == quote:
                self.pos += 1
                break
            else:
                out.append(ch)
            self.pos += 1
        return "".join(out)

    def parse_number(self) -> Any:
        m = re.match(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", self.src[self.pos :])
        if not m:
            # Fallback identifier skip
            m2 = re.match(r"[A-Za-z_][A-Za-z0-9_]*", self.src[self.pos :])
            if m2:
                self.pos += len(m2.group(0))
                return m2.group(0)
            self.pos += 1
            return None
        raw = m.group(0)
        self.pos += len(raw)
        return float(raw) if ("." in raw or "e" in raw.lower()) else int(raw)

    def parse_table(self) -> Any:
        self.pos += 1  # skip '{'
        result: dict[Any, Any] = {}
        auto_idx = 1
        while self.pos < self.n:
            self.skip_ws()
            if self.pos >= self.n:
                break
            if self.src[self.pos] == "}":
                self.pos += 1
                break
            if self.src[self.pos] == "[":
                self.pos += 1
                key = self.parse_value()
                self.skip_ws()
                if self.pos < self.n and self.src[self.pos] == "]":
                    self.pos += 1
                self.skip_ws()
                if self.pos < self.n and self.src[self.pos] == "=":
                    self.pos += 1
                val = self.parse_value()
                result[key] = val
            else:
                m = re.match(r"([A-Za-z_][A-Za-z0-9_]*)\s*=", self.src[self.pos :])
                if m:
                    key = m.group(1)
                    self.pos += len(m.group(0))
                    result[key] = self.parse_value()
                else:
                    result[auto_idx] = self.parse_value()
                    auto_idx += 1
            self.skip_ws()
            if self.pos < self.n and self.src[self.pos] in (",", ";"):
                self.pos += 1
        return result


def slugify(name: str) -> str:
    cleaned = re.sub(r"[^\w\s-]", "", name, flags=re.UNICODE).strip()
    cleaned = re.sub(r"[\s]+", "-", cleaned)
    return cleaned[:80] or "Untitled-Book"


def extract_book_highlights(meta_file: Path) -> dict[str, Any] | None:
    try:
        data = LuaTableParser(meta_file.read_text(encoding="utf-8", errors="replace")).parse()
    except Exception:
        return None
    if not isinstance(data, dict):
        return None

    doc_props = data.get("doc_props") if isinstance(data.get("doc_props"), dict) else {}
    sdr_name = meta_file.parent.name
    fallback_title = re.sub(r"\.sdr$", "", sdr_name)
    title = (doc_props.get("display_title") or doc_props.get("title") or fallback_title).strip()
    authors = (doc_props.get("authors") or "").strip()

    entries: list[dict[str, Any]] = []

    # Modern KOReader annotations table
    annotations = data.get("annotations")
    if isinstance(annotations, dict):
        for idx in sorted(k for k in annotations.keys() if isinstance(k, int)):
            item = annotations[idx]
            if not isinstance(item, dict):
                continue
            text = (item.get("text") or "").strip()
            note = (item.get("note") or "").strip()
            if not text and not note:
                continue
            entries.append(
                {
                    "chapter": (item.get("chapter") or "").strip(),
                    "page": item.get("pageref") or item.get("pageno") or "",
                    "datetime": (item.get("datetime") or "").strip(),
                    "text": text,
                    "note": note,
                }
            )

    # Legacy KOReader highlight table fallback if annotations is empty
    if not entries and isinstance(data.get("highlight"), dict):
        highlights = data["highlight"]
        for page in sorted(highlights.keys(), key=lambda x: str(x)):
            page_items = highlights[page]
            if not isinstance(page_items, dict):
                continue
            for idx in sorted(k for k in page_items.keys() if isinstance(k, int)):
                item = page_items[idx]
                if not isinstance(item, dict):
                    continue
                text = (item.get("text") or "").strip()
                if not text:
                    continue
                entries.append(
                    {
                        "chapter": (item.get("chapter") or "").strip(),
                        "page": page,
                        "datetime": (item.get("datetime") or "").strip(),
                        "text": text,
                        "note": "",
                    }
                )

    if not entries:
        return None

    return {"title": title, "authors": authors, "entries": entries}


def render_book_markdown(book: dict[str, Any]) -> str:
    lines: list[str] = [f"# {book['title']}"]
    if book["authors"]:
        lines.append(f"**Tác giả:** {book['authors']}  ")
    lines.append(f"**Tổng số đoạn Highlight / Ghi chú:** {len(book['entries'])}\n")
    lines.append("---\n")

    current_chapter = None
    for idx, entry in enumerate(book["entries"], 1):
        ch = entry["chapter"]
        if ch and ch != current_chapter:
            lines.append(f"## {ch}\n")
            current_chapter = ch

        meta_bits: list[str] = [f"#{idx}"]
        if entry["page"] != "":
            meta_bits.append(f"Trang {entry['page']}")
        if entry["datetime"]:
            meta_bits.append(entry["datetime"])
        lines.append(f"**{' · '.join(meta_bits)}**")

        if entry["text"]:
            quoted = "\n> ".join(entry["text"].splitlines())
            lines.append(f"> {quoted}\n")
        if entry["note"]:
            lines.append(f"- **Ghi chú / Dịch:** {entry['note']}\n")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    if len(sys.argv) < 3:
        print("Usage: extract_highlights.py <raw_sdr_root> <output_markdown_dir>", file=sys.stderr)
        return 1

    raw_root = Path(sys.argv[1])
    out_dir = Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)

    meta_files = sorted(raw_root.rglob("metadata.*.lua"))
    books: list[dict[str, Any]] = []
    for mf in meta_files:
        if mf.name.endswith(".old"):
            continue
        parsed = extract_book_highlights(mf)
        if parsed:
            books.append(parsed)

    if not books:
        print("Chưa tìm thấy đoạn Highlight hay Ghi chú nào trong các sách đã mở trên KOReader.")
        return 0

    combined_lines = [
        f"# Tổng hợp Highlight & Ghi chú từ Boox Go 6",
        f"_Cập nhật lúc: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}_\n",
    ]
    total_notes = 0
    for book in books:
        md_text = render_book_markdown(book)
        book_file = out_dir / f"{slugify(book['title'])}.md"
        book_file.write_text(md_text, encoding="utf-8")
        total_notes += len(book["entries"])
        combined_lines.append(md_text)
        print(f"  + {book['title']}: {len(book['entries'])} highlight -> {book_file}")

    all_file = out_dir / "ALL-HIGHLIGHTS.md"
    all_file.write_text("\n\n".join(combined_lines), encoding="utf-8")
    print(f"\nĐã trích xuất thành công {total_notes} highlight từ {len(books)} cuốn sách vào: {out_dir}")
    print(f"File tổng hợp tất cả sách: {all_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
