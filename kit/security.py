"""Offline security primitives for EPUB zip validation, XXE-safe XML parsing, and XSS/tracker sanitization."""

import hashlib
import posixpath
import stat
import zipfile
from lxml import etree

XHTML_NS = "http://www.w3.org/1999/xhtml"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"

DANGEROUS_TAGS = frozenset({"script", "iframe", "object", "embed", "applet", "form"})
DANGEROUS_URI_PREFIXES = ("javascript:", "vbscript:", "data:text/html")


def SAFE_XML_PARSER():
    """Return a hardened lxml XMLParser that blocks external entities and network access (anti-XXE)."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        dtd_validation=False,
        load_dtd=False,
        huge_tree=False,
    )


def parse_xml_safe(raw_bytes: bytes):
    """Parse XML/XHTML bytes using the hardened anti-XXE parser."""
    return etree.fromstring(raw_bytes, parser=SAFE_XML_PARSER())


def localname(el) -> str:
    """Return XML local tag name without namespace."""
    return etree.QName(el).localname


def safe_remove_element(el) -> None:
    """Remove an XML element from its parent while preserving any .tail text."""
    parent = el.getparent()
    if parent is None:
        return
    prev = el.getprevious()
    tail = el.tail or ""
    if tail:
        if prev is not None:
            prev.tail = (prev.tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail
    parent.remove(el)


def validate_zip_members(zf: zipfile.ZipFile, max_total_bytes: int = 500 * 1024 * 1024) -> None:
    """Validate EPUB zip archive against Zip-Slip path traversal, symlinks, and zip-bombs."""
    total_size = 0
    for info in zf.infolist():
        name = info.filename
        if name.startswith(("/", "\\")) or "\\" in name:
            raise ValueError(f"Unsafe zip entry path: {name}")
        norm = posixpath.normpath(name)
        parts = norm.split("/")
        if norm.startswith("..") or ".." in parts:
            raise ValueError(f"Zip-Slip path traversal detected: {name}")
        mode = (info.external_attr >> 16) & 0o170000
        if mode == stat.S_IFLNK:
            raise ValueError(f"Symlink entry blocked inside zip: {name}")
        if info.file_size < 0:
            raise ValueError(f"Invalid negative file size: {name}")
        total_size += info.file_size
        if total_size > max_total_bytes:
            raise ValueError(f"EPUB uncompressed size exceeds limit ({max_total_bytes} bytes)")


def sanitize_xhtml_tree(root) -> dict:
    """Strip active script tags, event handlers, dangerous URIs, and remote tracking images."""
    counts = {
        "dangerous_tags_removed": 0,
        "event_attrs_removed": 0,
        "dangerous_uris_removed": 0,
        "remote_trackers_removed": 0,
    }

    # 1. Remove dangerous elements & meta-refresh tags
    for el in list(root.iter()):
        if not isinstance(el.tag, str):
            continue
        tag = localname(el).lower()
        if tag in DANGEROUS_TAGS:
            safe_remove_element(el)
            counts["dangerous_tags_removed"] += 1
            continue
        if tag == "meta" and (el.get("http-equiv") or "").strip().lower() == "refresh":
            safe_remove_element(el)
            counts["dangerous_tags_removed"] += 1
            continue

    # 2. Strip on* event handlers, dangerous URIs, and remote tracking <img> tags
    for el in list(root.iter()):
        if not isinstance(el.tag, str):
            continue
        tag = localname(el).lower()
        for attr_name in list(el.attrib.keys()):
            attr_l = attr_name.lower()
            if attr_l.startswith("on"):
                del el.attrib[attr_name]
                counts["event_attrs_removed"] += 1
            elif attr_name in ("href", "src", XLINK_HREF):
                val = (el.get(attr_name) or "").strip()
                val_l = val.lower()
                if any(val_l.startswith(p) for p in DANGEROUS_URI_PREFIXES):
                    del el.attrib[attr_name]
                    counts["dangerous_uris_removed"] += 1
                elif tag == "img" and attr_name == "src" and (
                    val_l.startswith("http://") or val_l.startswith("https://")
                ):
                    safe_remove_element(el)
                    counts["remote_trackers_removed"] += 1
                    break

    return counts


def sha256_file(path: str) -> str:
    """Compute SHA-256 hex digest of a file in streaming chunks."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()
