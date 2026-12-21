"""Validate and repair EPUB toc.ncx, flattened EPUB3 nav TOCs, and internal HTML anchor links."""

import argparse
import json
import os
import posixpath
import re
import shutil
import sys
import unicodedata
import zipfile
from lxml import etree

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.security import XHTML_NS, localname, parse_xml_safe, validate_zip_members

NCX_NS = "http://www.daisy.org/z3986/2005/ncx/"
EPUB_TYPE_ATTR = "{http://www.idpf.org/2007/ops}type"

ROMAN_SEQ = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"]
ROMAN_TO_INT = {r: i + 1 for i, r in enumerate(ROMAN_SEQ)}

INBOOK_TOC_HEADING_RE = re.compile(
    r"^(?:mục\s+lục(?:\s+tóm\s+tắt|\s+chi\s+tiết)?|table\s+of\s+contents|contents\s+at\s+a\s+glance|contents)$",
    re.IGNORECASE,
)
GLANCE_TOC_HEADING_RE = re.compile(
    r"(?:tóm\s+tắt|at\s+a\s+glance)",
    re.IGNORECASE,
)
PART_LABEL_RE = re.compile(r"^(Phần|Part)\s+([IVXLCDM]+|\d+|\||l)\b(.*)$", re.IGNORECASE)


def _clean_toc_label(raw: str) -> str:
    """Normalize NFC, collapse whitespace, and heal common OCR typos like 'Phần |' -> 'Phần I'."""
    lbl = unicodedata.normalize("NFC", " ".join((raw or "").split())).strip()
    m = PART_LABEL_RE.match(lbl)
    if m and m.group(2) in ("|", "l"):
        lbl = f"{m.group(1)} I{m.group(3)}"
    return lbl


def _normalize_toc_tree(nodes: list[dict]) -> tuple[list[dict], int]:
    """Heal OCR Part numerals, hoist misplaced Part I out of Introduction, and remove empty noise."""
    fixes = 0

    def _clean_rec(items: list[dict]) -> list[dict]:
        nonlocal fixes
        cleaned = []
        for nd in items:
            orig_lbl = nd["label"]
            new_lbl = _clean_toc_label(orig_lbl)
            if new_lbl != orig_lbl:
                fixes += 1
            ch = _clean_rec(nd.get("children") or [])
            cleaned.append(
                {
                    "label": new_lbl,
                    "target_file": nd["target_file"],
                    "frag": nd["frag"],
                    "children": ch,
                }
            )
        return cleaned

    tree = _clean_rec(nodes)

    # Hoist a misplaced Part I (e.g. 'Phần I' accidentally nested inside 'Lời mở đầu'/'Introduction')
    hoisted: list[dict] = []
    for idx, nd in enumerate(tree):
        ch = nd["children"]
        part_pos = next(
            (i for i, c in enumerate(ch) if re.match(r"^(?:Phần|Part)\s+(?:I|1)\b", c["label"], re.IGNORECASE)),
            None,
        )
        if part_pos is not None and not re.match(r"^(?:Phần|Part)\b", nd["label"], re.IGNORECASE):
            part_node = ch[part_pos]
            trailing = ch[part_pos + 1 :]
            nd["children"] = ch[:part_pos]
            # Merge bare subtitle immediately following 'Phần I' (e.g. 'Phần I' + 'Customer Experience là gì?')
            if (
                len(trailing) == 1
                and re.fullmatch(r"(?:Phần|Part)\s+(?:I|1)[:.\-–—]?", part_node["label"], re.IGNORECASE)
                and not re.match(r"^(?:Chương|Chapter)\b", trailing[0]["label"], re.IGNORECASE)
            ):
                part_node["label"] = f"{part_node['label'].rstrip(':.-–— ')}: {trailing[0]['label']}"
                part_node["children"].extend(trailing[0].get("children") or [])
                trailing = []
            hoisted.append(nd)
            hoisted.append(part_node)
            hoisted.extend(trailing)
            fixes += 1
        else:
            hoisted.append(nd)
    tree = hoisted

    # Fix sequential duplicate Roman Part numerals (e.g., Phần I, Phần II, Phần II, Phần IV -> Phần III)
    part_indices = []
    for i, nd in enumerate(tree):
        m = PART_LABEL_RE.match(nd["label"])
        if m and m.group(2).upper() in ROMAN_TO_INT:
            part_indices.append((i, m.group(1), ROMAN_TO_INT[m.group(2).upper()], m.group(3)))
    if len(part_indices) >= 2:
        for pos in range(1, len(part_indices)):
            idx_cur, prefix, num_cur, tail = part_indices[pos]
            prev_num = part_indices[pos - 1][2]
            next_num = part_indices[pos + 1][2] if pos + 1 < len(part_indices) else None
            if num_cur == prev_num and (next_num is None or next_num == prev_num + 2):
                expected = prev_num + 1
                if 1 <= expected <= len(ROMAN_SEQ):
                    new_roman = ROMAN_SEQ[expected - 1]
                    tree[idx_cur]["label"] = f"{prefix} {new_roman}{tail}"
                    part_indices[pos] = (idx_cur, prefix, expected, tail)
                    fixes += 1

    return tree, fixes


def _build_nav_ol(
    nodes: list[dict],
    hdir: str,
    depth: int = 1,
    parent_is_part: bool = False,
    root_id: str | None = None,
    max_depth: int | None = None,
    skip_files: set[str] | None = None,
):
    """Build a semantic multi-level EPUB3 <ol> hierarchy from parsed toc.ncx nodes."""
    ol = etree.Element(f"{{{XHTML_NS}}}ol")
    ol.set("class", "toc-root" if depth == 1 else "toc-sublist")
    if depth == 1 and root_id:
        ol.set("id", root_id)

    skipped = skip_files or set()
    for node in nodes:
        target_file = node["target_file"]
        if target_file in skipped:
            continue
        lbl = _clean_toc_label(node["label"] or "")
        if not lbl:
            continue
        frag = node["frag"]

        if hdir:
            rel_file = posixpath.relpath(target_file, hdir)
        else:
            rel_file = target_file
        if rel_file == ".":
            rel_file = posixpath.basename(target_file)
        href = f"{rel_file}#{frag}" if frag else rel_file

        if depth <= 2 and re.match(r"^(?:Phần|Part)\s+(?:[IVXLCDM]+|\d+)\b", lbl, re.IGNORECASE):
            li_cls = "toc-part"
        elif (
            depth == 1
            or parent_is_part
            or re.match(r"^(?:Chương|Chapter|Phụ lục|Giới thiệu|Lời mở đầu|Lời nói đầu|Lời cảm ơn|Mục lục)\b", lbl, re.IGNORECASE)
        ):
            li_cls = "toc-chap"
        elif depth >= 4 or re.match(r"^(?:Bước|Step)\s+\d+\b", lbl, re.IGNORECASE):
            li_cls = "toc-subsec"
        else:
            li_cls = "toc-sec"

        li = etree.SubElement(ol, f"{{{XHTML_NS}}}li")
        li.set("class", li_cls)
        li.set("dir", "auto")
        li.set("lang", "vi")

        a = etree.SubElement(li, f"{{{XHTML_NS}}}a")
        a.set("href", href)
        a.text = lbl

        if node["children"] and (max_depth is None or depth < max_depth):
            sub_ol = _build_nav_ol(
                node["children"],
                hdir,
                depth=depth + 1,
                parent_is_part=(li_cls == "toc-part"),
                max_depth=max_depth,
                skip_files=skipped,
            )
            if len(sub_ol) > 0:
                li.append(sub_ol)

    return ol


def _detect_dead_print_toc_page(
    root,
    hname: str,
    html_index: int = 0,
    total_html: int = 1,
    files_with_subentries: set[str] | None = None,
) -> tuple[bool, bool]:
    """Detect an in-book print-artifact TOC chapter (OCR dot-leaders / 0 clickable chapter links).

    Returns (is_dead_print_toc, is_at_a_glance).
    Guards against back-of-book Index chapters mis-translated as 'Mục lục' by requiring:
    - frontmatter position (first 35% of book),
    - zero <h2>/<h3> subheadings inside the page,
    - zero child navPoints under this file in toc.ncx.
    """
    if "nav" in posixpath.basename(hname).lower():
        return False, False
    if total_html >= 8 and html_index >= max(8, int(total_html * 0.35)):
        return False, False
    if files_with_subentries and hname in files_with_subentries:
        return False, False
    body = root.find(f"./{{{XHTML_NS}}}body")
    if body is None:
        return False, False
    if body.find(f".//{{{XHTML_NS}}}nav") is not None:
        return False, False
    if body.find(f".//{{{XHTML_NS}}}h2") is not None or body.find(f".//{{{XHTML_NS}}}h3") is not None:
        return False, False

    first_heading = None
    for el in body.iter():
        if isinstance(el.tag, str) and localname(el).lower() in ("h1", "h2"):
            txt = " ".join("".join(el.itertext()).split()).strip()
            if txt:
                first_heading = txt
                break
    if not first_heading or not INBOOK_TOC_HEADING_RE.match(first_heading):
        return False, False

    # Count clickable internal chapter links
    internal_links = 0
    for a in body.findall(f".//{{{XHTML_NS}}}a"):
        href = (a.get("href") or "").strip()
        if href and not href.startswith(("http://", "https://", "mailto:", "#")):
            internal_links += 1
    if internal_links >= 3:
        return False, False

    tables = body.findall(f".//{{{XHTML_NS}}}table")
    paras = body.findall(f".//{{{XHTML_NS}}}p")
    full_txt = " ".join("".join(body.itertext()).split())
    has_dot_or_ocr_leader = bool(re.search(r"\.{4,}|[cC]{4,}\d*", full_txt))
    is_dead = bool(tables) or has_dot_or_ocr_leader or len(paras) >= 6
    is_glance = bool(GLANCE_TOC_HEADING_RE.search(first_heading))
    return is_dead, is_glance


def _rebuild_dead_print_toc_page(root, hname: str, toc_tree: list[dict], is_glance: bool) -> bool:
    """Replace broken print-artifact TOC tables/lines inside an in-book TOC chapter with clickable Design 101 links."""
    body = root.find(f"./{{{XHTML_NS}}}body")
    if body is None:
        return False
    hdir = posixpath.dirname(hname)

    # Preserve container (<section> if body wraps a single section, else body) and first heading
    container = body
    body_children = [c for c in body if isinstance(c.tag, str)]
    if len(body_children) == 1 and localname(body_children[0]).lower() == "section":
        container = body_children[0]

    kept_heading = None
    for ch in list(container):
        if isinstance(ch.tag, str) and localname(ch).lower() in ("h1", "h2") and kept_heading is None:
            kept_heading = ch
            continue
        container.remove(ch)

    if kept_heading is None:
        kept_heading = etree.Element(f"{{{XHTML_NS}}}h1")
        kept_heading.text = "Mục lục tóm tắt" if is_glance else "Mục lục"
        container.insert(0, kept_heading)

    # Exclude self-link and sibling TOC pages from the generated clickable list
    skip_files = {hname}
    has_nested_parts = any(
        re.match(r"^(?:Phần|Part)\s+(?:[IVXLCDM]+|\d+)\b", nd["label"], re.IGNORECASE) and nd.get("children")
        for nd in toc_tree
    )
    glance_depth = 2 if has_nested_parts else 1
    full_depth = 3 if has_nested_parts else 2
    new_ol = _build_nav_ol(
        toc_tree,
        hdir,
        depth=1,
        max_depth=(glance_depth if is_glance else full_depth),
        skip_files=skip_files,
    )
    if len(new_ol) == 0:
        return False
    container.append(new_ol)
    return True


def _strip_empty_lists(root) -> int:
    """Remove empty <ul>/<ol> elements that cause W3C EPUBCheck RSC-005 incomplete list errors."""
    removed = 0
    changed = True
    while changed:
        changed = False
        for el in list(root.iter()):
            if not isinstance(el.tag, str):
                continue
            if localname(el).lower() in ("ul", "ol"):
                has_li = any(isinstance(c.tag, str) and localname(c).lower() == "li" for c in el)
                has_text = bool("".join(el.itertext()).strip())
                if not has_li and not has_text:
                    par = el.getparent()
                    if par is not None:
                        par.remove(el)
                        removed += 1
                        changed = True
    return removed


def _count_tree_nodes(nodes: list[dict]) -> int:
    return sum(1 + _count_tree_nodes(n["children"]) for n in nodes)


def _build_anchor_label_maps(html_map: dict, ncx_tree: list[dict]) -> tuple[dict, dict, dict]:
    """Build (file, id) -> translated text, (file, id) -> ncx label, and file -> ncx top label maps."""
    dom_anchor_labels: dict[tuple[str, str], str] = {}
    ncx_anchor_labels: dict[tuple[str, str], str] = {}
    ncx_file_labels: dict[str, str] = {}

    def _walk_ncx(items: list[dict]):
        for nd in items:
            tf = nd["target_file"]
            fg = nd["frag"]
            lb = _clean_toc_label(nd["label"])
            if lb:
                if fg:
                    ncx_anchor_labels.setdefault((tf, fg), lb)
                ncx_file_labels.setdefault(tf, lb)
            if nd.get("children"):
                _walk_ncx(nd["children"])

    _walk_ncx(ncx_tree)

    for fn, root in html_map.items():
        body = root.find(f"./{{{XHTML_NS}}}body")
        if body is None:
            continue
        for el in body.iter():
            if not isinstance(el.tag, str):
                continue
            eid = el.get("id")
            if not eid:
                continue
            txt = " ".join("".join(el.itertext()).split()).strip()
            if not txt:
                par = el.getparent()
                if par is not None and isinstance(par.tag, str):
                    txt = " ".join("".join(par.itertext()).split()).strip()
                    if not txt:
                        nxt = par.getnext()
                        if nxt is not None and isinstance(nxt.tag, str):
                            txt = " ".join("".join(nxt.itertext()).split()).strip()
            if txt:
                dom_anchor_labels[(fn, eid)] = _clean_toc_label(txt)
    return dom_anchor_labels, ncx_anchor_labels, ncx_file_labels


def _is_html_toc_file(hname: str, root, ncx_toc_files: set[str]) -> bool:
    """True if hname is a dedicated in-book HTML TOC file (e.g., OEBPS/toc.xhtml)."""
    bname = posixpath.basename(hname).lower()
    if "nav" in bname:
        return False
    # Back-of-book index / backmatter files (e.g. b01.xhtml, index.xhtml) can have their
    # NCX label mistranslated from "Index" to "Mục lục"; never treat them as HTML TOCs
    # unless they explicitly declare a <div class="toc"> container.
    is_backmatter_index = (
        "index" in bname
        or "idx" in bname
        or bool(re.match(r"^b\d+(?:_|\.)", bname))
    )
    if not is_backmatter_index and (
        hname in ncx_toc_files or bname in ("toc.xhtml", "toc.html", "contents.xhtml", "contents.html")
    ):
        return True
    body = root.find(f"./{{{XHTML_NS}}}body")
    if body is None:
        return False
    return body.find(f".//{{{XHTML_NS}}}div[@class='toc']") is not None


def _has_flattened_toc_blockquotes(root) -> bool:
    """Detect Calibre-flattened Wiley/EPUB2 TOCs where nested <blockquote> link lists were crushed into prose blobs."""
    body = root.find(f"./{{{XHTML_NS}}}body")
    if body is None:
        return False
    for bq in body.findall(f".//{{{XHTML_NS}}}blockquote"):
        a_cnt = len(bq.findall(f".//{{{XHTML_NS}}}a"))
        txt_len = len(" ".join("".join(bq.itertext()).split()))
        if a_cnt == 0 and txt_len >= 120:
            return True
    return False


def _extract_source_toc_tree(
    src_root,
    src_hdir: str,
    html_map: dict,
    id_map: dict,
    dom_anchor_labels: dict,
    ncx_anchor_labels: dict,
    ncx_file_labels: dict,
) -> list[dict]:
    """Extract hierarchical TOC tree from a source HTML TOC page (blockquote/ol/ul depth) mapped to translated labels."""
    body = src_root.find(f"./{{{XHTML_NS}}}body")
    if body is None:
        return []

    # Prefer div.toc container if present so header/promo links outside TOC are skipped
    toc_scope = body.find(f".//{{{XHTML_NS}}}div[@class='toc']")
    if toc_scope is None:
        toc_scope = body

    flat_entries: list[tuple[int, dict]] = []
    seen_targets: set[tuple[str, str]] = set()
    for a in toc_scope.findall(f".//{{{XHTML_NS}}}a"):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("http://", "https://", "mailto:", "tel:", "#")):
            continue
        fname, _, frag = href.partition("#")
        t_file = posixpath.normpath(posixpath.join(src_hdir, fname)) if src_hdir else posixpath.normpath(fname)
        if t_file not in html_map:
            # Try matching by basename if EPUB directory layout shifted (e.g. OEBPS/ vs root)
            base_name = posixpath.basename(t_file)
            b_match = next((k for k in html_map if posixpath.basename(k) == base_name), None)
            if not b_match:
                # Calibre splits large chapters into <stem>_split_000.xhtml, _split_001.xhtml, ...
                stem, ext = posixpath.splitext(base_name)
                split_matches = sorted(
                    k for k in html_map
                    if posixpath.basename(k).startswith(stem + "_split_")
                    and posixpath.basename(k).endswith(ext)
                )
                if split_matches:
                    if frag:
                        b_match = next(
                            (k for k in split_matches if frag in id_map.get(k, set())),
                            split_matches[0],
                        )
                    else:
                        b_match = split_matches[0]
            if not b_match:
                continue
            t_file = b_match

        clean_frag = frag if (not frag or frag in id_map.get(t_file, set())) else ""
        key = (t_file, clean_frag)
        if key in seen_targets:
            continue
        seen_targets.add(key)

        # Compute nesting depth from ancestor <blockquote> / <ol> / <ul> containers inside toc_scope
        depth = 0
        cur = a.getparent()
        while cur is not None and cur is not toc_scope:
            if isinstance(cur.tag, str) and localname(cur).lower() in ("blockquote", "ol", "ul"):
                depth += 1
            cur = cur.getparent()

        # Resolve translated Vietnamese label:
        # Prefer full NCX Part/Chapter/Cheat-Sheet label on primary chapter anchors (#a1 / depth<=1),
        # and exact translated chapter heading DOM text for all section/subsection anchors (#a2..#aN).
        label = ""
        if clean_frag and (t_file, clean_frag) in ncx_anchor_labels:
            label = ncx_anchor_labels[(t_file, clean_frag)]
        elif depth <= 1 and t_file in ncx_file_labels and (not clean_frag or clean_frag == "a1"):
            label = ncx_file_labels[t_file]
        if not label and clean_frag and (t_file, clean_frag) in dom_anchor_labels:
            label = dom_anchor_labels[(t_file, clean_frag)]
        if not label and t_file in ncx_file_labels:
            label = ncx_file_labels[t_file]
        if not label:
            label = _clean_toc_label("".join(a.itertext()))
        if not label:
            continue

        flat_entries.append((depth, {"label": label, "target_file": t_file, "frag": clean_frag, "children": []}))

    # Convert (depth, node) list into a proper nested tree
    root_nodes: list[dict] = []
    stack: list[tuple[int, dict]] = []
    for depth, node in flat_entries:
        while stack and stack[-1][0] >= depth:
            stack.pop()
        if stack:
            stack[-1][1]["children"].append(node)
        else:
            root_nodes.append(node)
        stack.append((depth, node))
    return root_nodes


def _replace_flattened_html_toc(root, hname: str, toc_tree: list[dict]) -> bool:
    """Replace crushed <blockquote>/<div> TOC container with a clean Design 101 4-level <ol class='toc-root'>."""
    body = root.find(f"./{{{XHTML_NS}}}body")
    if body is None or not toc_tree:
        return False
    hdir = posixpath.dirname(hname)
    new_ol = _build_nav_ol(toc_tree, hdir, depth=1, skip_files={hname})
    if len(new_ol) == 0:
        return False

    # Locate the div containing the flattened blockquotes (or fall back to body)
    target_div = None
    for ch in list(body):
        if isinstance(ch.tag, str) and localname(ch).lower() == "div":
            if ch.find(f".//{{{XHTML_NS}}}blockquote") is not None or "toc" in (ch.get("class") or "").lower():
                target_div = ch
                break

    if target_div is not None:
        # Preserve only the heading label paragraph (e.g., <p>Mục lục</p>) at the top of the TOC div
        kept_heading = None
        for ch in list(target_div):
            if (
                kept_heading is None
                and isinstance(ch.tag, str)
                and localname(ch).lower() in ("h1", "h2", "h3", "p")
                and INBOOK_TOC_HEADING_RE.match(" ".join("".join(ch.itertext()).split()).strip())
            ):
                kept_heading = ch
                continue
            target_div.remove(ch)
        if kept_heading is not None:
            kept_heading.tag = f"{{{XHTML_NS}}}h2"
            kept_heading.attrib.pop("class", None)
        target_div.set("class", "toc")
        target_div.append(new_ol)
    else:
        for ch in list(body):
            if isinstance(ch.tag, str) and localname(ch).lower() in ("blockquote", "ol", "ul"):
                body.remove(ch)
        body.append(new_ol)
    return True


def inspect_and_repair_toc(
    epub_path: str,
    repair_broken_anchors: bool = False,
    source_path: str | None = None,
) -> dict:
    tmp_path = epub_path + ".tocfix.tmp"
    repaired_ncx = []
    repaired_html_links = []
    rebuilt_nav_toc = 0
    rebuilt_inbook_toc = 0
    restored_flattened_html_toc = 0
    empty_lists_removed = 0
    toc_tree_fixes = 0
    nav_toc_files = 0
    broken_ncx = []
    broken_html_links = []

    with zipfile.ZipFile(epub_path, "r") as zin:
        validate_zip_members(zin)
        namelist = sorted(zin.namelist())
        html_map = {}
        id_map = {}
        for n in namelist:
            if n.endswith((".xhtml", ".html", ".htm")):
                r = parse_xml_safe(zin.read(n))
                html_map[n] = r
                id_map[n] = {el.get("id") for el in r.iter() if isinstance(el.tag, str) and el.get("id")}

        ncx_paths = [n for n in namelist if n.endswith("toc.ncx")]
        updated = {}
        primary_ncx_tree = []

        for ncx_path in ncx_paths:
            ncx_root = parse_xml_safe(zin.read(ncx_path))
            ncx_dir = posixpath.dirname(ncx_path)
            ncx_changed = False
            if ncx_root.get("{http://www.w3.org/XML/1998/namespace}lang") != "vi":
                ncx_root.set("{http://www.w3.org/XML/1998/namespace}lang", "vi")
                ncx_changed = True

            for np in ncx_root.findall(f".//{{{NCX_NS}}}navPoint"):
                content_el = np.find(f"{{{NCX_NS}}}content")
                if content_el is None:
                    continue
                src = content_el.get("src") or ""
                fname, _, frag = src.partition("#")
                target_file = posixpath.normpath(posixpath.join(ncx_dir, fname)) if ncx_dir else posixpath.normpath(fname)
                lbl_el = np.find(f"{{{NCX_NS}}}navLabel/{{{NCX_NS}}}text")
                label = lbl_el.text if lbl_el is not None else ""

                if target_file not in html_map:
                    broken_ncx.append({"label": label, "src": src, "reason": "missing_file"})
                elif frag and frag not in id_map[target_file]:
                    if repair_broken_anchors:
                        content_el.set("src", fname)
                        repaired_ncx.append({"label": label, "old": src, "new": fname})
                        ncx_changed = True
                    else:
                        broken_ncx.append({"label": label, "src": src, "reason": "missing_anchor"})

            if not primary_ncx_tree:
                nav_map = ncx_root.find(f"{{{NCX_NS}}}navMap")
                if nav_map is not None:
                    def parse_np_tree(parent_el) -> list[dict]:
                        out = []
                        for np in parent_el.findall(f"{{{NCX_NS}}}navPoint"):
                            c_el = np.find(f"{{{NCX_NS}}}content")
                            lbl_el = np.find(f"{{{NCX_NS}}}navLabel/{{{NCX_NS}}}text")
                            lbl_txt = (lbl_el.text or "").strip() if lbl_el is not None else ""
                            src_val = (c_el.get("src") or "") if c_el is not None else ""
                            fname, _, frag = src_val.partition("#")
                            t_file = posixpath.normpath(posixpath.join(ncx_dir, fname)) if ncx_dir else posixpath.normpath(fname)
                            children = parse_np_tree(np)
                            if t_file in html_map and lbl_txt:
                                clean_frag = frag if (not frag or frag in id_map[t_file]) else ""
                                out.append({"label": lbl_txt, "target_file": t_file, "frag": clean_frag, "children": children})
                            elif children:
                                out.extend(children)
                        return out

                    primary_ncx_tree = parse_np_tree(nav_map)
                    primary_ncx_tree, tree_fixes = _normalize_toc_tree(primary_ncx_tree)
                    toc_tree_fixes += tree_fixes
                    if repair_broken_anchors and tree_fixes > 0:
                        # Sync cleaned Part labels & hoisted structure back into toc.ncx
                        for old_np in list(nav_map):
                            nav_map.remove(old_np)
                        play_counter = [0]

                        def _emit_ncx_nodes(parent_xml, items: list[dict]):
                            for nd in items:
                                play_counter[0] += 1
                                np_el = etree.SubElement(parent_xml, f"{{{NCX_NS}}}navPoint")
                                np_el.set("id", f"np_{play_counter[0]}")
                                np_el.set("playOrder", str(play_counter[0]))
                                nl_el = etree.SubElement(np_el, f"{{{NCX_NS}}}navLabel")
                                tx_el = etree.SubElement(nl_el, f"{{{NCX_NS}}}text")
                                tx_el.text = nd["label"]
                                ct_el = etree.SubElement(np_el, f"{{{NCX_NS}}}content")
                                rel_t = posixpath.relpath(nd["target_file"], ncx_dir) if ncx_dir else nd["target_file"]
                                ct_el.set("src", f"{rel_t}#{nd['frag']}" if nd["frag"] else rel_t)
                                if nd["children"]:
                                    _emit_ncx_nodes(np_el, nd["children"])

                        _emit_ncx_nodes(nav_map, primary_ncx_tree)
                        ncx_changed = True

            if repair_broken_anchors and ncx_changed:
                updated[ncx_path] = etree.tostring(ncx_root, encoding="utf-8", xml_declaration=True, pretty_print=True)

        # Inspect/rebuild EPUB3 <nav> TOCs to Design 101 4-level hierarchy, heal dead print-artifact TOC chapters,
        # restore Calibre-flattened Wiley/EPUB2 HTML TOC pages (source-guided), and strip stray empty lists.
        has_ncx_tree = _count_tree_nodes(primary_ncx_tree) >= 2
        dom_anchor_labels, ncx_anchor_labels, ncx_file_labels = _build_anchor_label_maps(html_map, primary_ncx_tree)
        ncx_toc_files: set[str] = {
            nd["target_file"]
            for nd in primary_ncx_tree
            if INBOOK_TOC_HEADING_RE.match(_clean_toc_label(nd["label"]))
        }

        src_toc_roots: dict[str, tuple[object, str, int]] = {}
        if source_path and os.path.exists(source_path) and source_path.lower().endswith(".epub"):
            try:
                with zipfile.ZipFile(source_path, "r") as zsrc:
                    validate_zip_members(zsrc)
                    for sn in zsrc.namelist():
                        if not sn.endswith((".xhtml", ".html", ".htm")):
                            continue
                        sb = posixpath.basename(sn).lower()
                        if "toc" in sb or "contents" in sb or sn in ncx_toc_files:
                            sroot = parse_xml_safe(zsrc.read(sn))
                            # Guard against source Index/Glossary files whose NCX label was
                            # mistranslated to "Mục lục" in Vietnamese.
                            sbody = sroot.find(f"./{{{XHTML_NS}}}body")
                            src_first_h = ""
                            if sbody is not None:
                                for el in sbody.iter():
                                    if isinstance(el.tag, str) and localname(el).lower() in ("h1", "h2"):
                                        txt = " ".join("".join(el.itertext()).split()).strip()
                                        if txt:
                                            src_first_h = txt
                                            break
                            if src_first_h and re.match(
                                r"^(?:index|subject\s+index|author\s+index|glossary|bibliography)$",
                                src_first_h,
                                re.IGNORECASE,
                            ):
                                ncx_toc_files.discard(sn)
                                continue
                            s_a = sum(
                                1
                                for a in sroot.findall(f".//{{{XHTML_NS}}}a")
                                if (a.get("href") or "").strip()
                                and not (a.get("href") or "").strip().startswith(("http://", "https://", "mailto:", "#"))
                            )
                            if s_a >= 10:
                                src_toc_roots[sn] = (sroot, posixpath.dirname(sn), s_a)
                                src_toc_roots[sb] = (sroot, posixpath.dirname(sn), s_a)
            except Exception:
                src_toc_roots = {}

        files_with_subentries: set[str] = set()

        def _collect_subentry_files(nodes_list: list[dict]):
            for nd in nodes_list:
                if nd.get("children"):
                    files_with_subentries.add(nd["target_file"])
                    _collect_subentry_files(nd["children"])

        _collect_subentry_files(primary_ncx_tree)
        sorted_html_names = sorted(html_map.keys())
        total_html_cnt = len(sorted_html_names)
        for h_idx, hname in enumerate(sorted_html_names):
            root = html_map[hname]
            hdir = posixpath.dirname(hname)
            nav_changed = False
            h_has_valid_nav_toc = False
            for nav in list(root.iter()):
                if not isinstance(nav.tag, str) or localname(nav).lower() != "nav":
                    continue
                epub_type = (nav.get(EPUB_TYPE_ATTR) or nav.get("type") or "").lower()
                is_hidden_aux = (
                    nav.get("hidden") is not None
                    or "landmarks" in epub_type
                    or "page-list" in epub_type
                )
                is_toc_nav = (not is_hidden_aux) and (
                    "toc" in epub_type or nav.get("role") == "doc-toc" or nav.get("id") == "toc"
                )
                if is_toc_nav:
                    nav_a_cnt = sum(
                        1
                        for el in nav.iter()
                        if isinstance(el.tag, str) and localname(el).lower() == "a" and (el.get("href") or "").strip()
                    )
                    if nav_a_cnt >= 1:
                        h_has_valid_nav_toc = True

                list_children = [c for c in nav if isinstance(c.tag, str) and localname(c).lower() in ("ol", "ul")]
                if is_hidden_aux:
                    if repair_broken_anchors:
                        for lc in list_children:
                            if not any(isinstance(k.tag, str) and localname(k).lower() == "li" for k in lc):
                                nav.remove(lc)
                                nav_changed = True
                    continue

                if is_toc_nav and has_ncx_tree:
                    a_cnt = sum(1 for el in nav.iter() if isinstance(el.tag, str) and localname(el).lower() == "a" and el.get("href"))
                    has_any_empty_list = any(
                        not any(isinstance(k.tag, str) and localname(k).lower() == "li" for k in ol_el)
                        for ol_el in nav.iter()
                        if isinstance(ol_el.tag, str) and localname(ol_el).lower() in ("ol", "ul")
                    )
                    has_design101_toc = any(
                        isinstance(lc.tag, str) and "toc-root" in (lc.get("class") or "")
                        for lc in list_children
                    )
                    needs_structural_rebuild = (a_cnt == 0) or has_any_empty_list
                    needs_design101_upgrade = (not has_design101_toc) or (toc_tree_fixes > 0)
                    if needs_structural_rebuild and not repair_broken_anchors:
                        broken_html_links.append({"file": hname, "href": "#toc", "reason": "flattened_or_empty_nav_toc"})
                    elif repair_broken_anchors and (needs_structural_rebuild or needs_design101_upgrade):
                        root_id = None
                        insert_idx = len(nav)
                        for idx, lc in enumerate(list_children):
                            if idx == 0:
                                root_id = lc.get("id")
                                insert_idx = list(nav).index(lc)
                            nav.remove(lc)
                        new_ol = _build_nav_ol(primary_ncx_tree, hdir, depth=1, root_id=root_id)
                        nav.insert(min(insert_idx, len(nav)), new_ol)
                        rebuilt_nav_toc += 1
                        nav_changed = True

            # Detect & restore Calibre-flattened Wiley/EPUB2 HTML TOC pages (e.g., OEBPS/toc.xhtml)
            if _is_html_toc_file(hname, root, ncx_toc_files):
                cur_internal_links = sum(
                    1
                    for a in root.findall(f".//{{{XHTML_NS}}}a")
                    if (a.get("href") or "").strip()
                    and not (a.get("href") or "").strip().startswith(("http://", "https://", "mailto:", "#"))
                )
                src_match = src_toc_roots.get(hname) or src_toc_roots.get(posixpath.basename(hname).lower())
                src_link_cnt = src_match[2] if src_match else 0
                is_flattened_bq = _has_flattened_toc_blockquotes(root)
                is_link_collapsed = (src_link_cnt >= 15) and (cur_internal_links < int(src_link_cnt * 0.60))
                if is_flattened_bq or is_link_collapsed:
                    if not repair_broken_anchors:
                        broken_html_links.append(
                            {
                                "file": hname,
                                "href": "#toc",
                                "reason": f"flattened_html_toc_missing_links ({cur_internal_links}/{src_link_cnt or 'flattened'})",
                            }
                        )
                    else:
                        restored_tree = []
                        if src_match is not None:
                            sroot, sdir, _ = src_match
                            restored_tree = _extract_source_toc_tree(
                                sroot,
                                sdir,
                                html_map,
                                id_map,
                                dom_anchor_labels,
                                ncx_anchor_labels,
                                ncx_file_labels,
                            )
                        if not restored_tree and has_ncx_tree:
                            restored_tree = primary_ncx_tree
                        if restored_tree and _replace_flattened_html_toc(root, hname, restored_tree):
                            restored_flattened_html_toc += 1
                            nav_changed = True

            if repair_broken_anchors and has_ncx_tree:
                is_dead_print_toc, is_glance = _detect_dead_print_toc_page(
                    root,
                    hname,
                    html_index=h_idx,
                    total_html=total_html_cnt,
                    files_with_subentries=files_with_subentries,
                )
                if is_dead_print_toc:
                    if _rebuild_dead_print_toc_page(root, hname, primary_ncx_tree, is_glance=is_glance):
                        rebuilt_inbook_toc += 1
                        nav_changed = True

            if repair_broken_anchors:
                removed_here = _strip_empty_lists(root)
                if removed_here > 0:
                    empty_lists_removed += removed_here
                    nav_changed = True

            if repair_broken_anchors and nav_changed:
                updated[hname] = etree.tostring(root, encoding="utf-8", xml_declaration=True)
            if h_has_valid_nav_toc:
                nav_toc_files += 1

        # Check internal <a href="..."> links across HTML files (including any rebuilt nav links)
        for hname, root in html_map.items():
            hdir = posixpath.dirname(hname)
            hchanged = False
            for a in root.iter():
                if not isinstance(a.tag, str) or localname(a) != "a":
                    continue
                href = (a.get("href") or "").strip()
                if not href or href.startswith(("http://", "https://", "mailto:", "tel:")):
                    continue
                if href.lower().startswith("kindle:"):
                    if repair_broken_anchors:
                        del a.attrib["href"]
                        repaired_html_links.append({"file": hname, "old": href, "new": "(removed)"})
                        hchanged = True
                    else:
                        broken_html_links.append({"file": hname, "href": href, "reason": "non_registered_kindle_uri"})
                    continue
                if href.startswith("#"):
                    frag = href[1:]
                    if frag and frag not in id_map[hname]:
                        broken_html_links.append({"file": hname, "href": href, "reason": "missing_local_anchor"})
                    continue
                fname, _, frag = href.partition("#")
                target_file = posixpath.normpath(posixpath.join(hdir, fname)) if hdir else posixpath.normpath(fname)
                if target_file not in html_map:
                    broken_html_links.append({"file": hname, "href": href, "reason": "missing_file"})
                elif frag and frag not in id_map[target_file]:
                    if repair_broken_anchors:
                        a.set("href", fname)
                        repaired_html_links.append({"file": hname, "old": href, "new": fname})
                        hchanged = True
                    else:
                        broken_html_links.append({"file": hname, "href": href, "reason": "missing_anchor"})
            if repair_broken_anchors and hchanged:
                updated[hname] = etree.tostring(root, encoding="utf-8", xml_declaration=True)

        if repair_broken_anchors and updated:
            written_names: set[str] = set()
            with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
                if "mimetype" in zin.namelist():
                    zout.writestr("mimetype", zin.read("mimetype"), compress_type=zipfile.ZIP_STORED)
                    written_names.add("mimetype")
                for item in zin.infolist():
                    if item.filename in written_names:
                        continue
                    if item.filename in updated:
                        zout.writestr(item.filename, updated[item.filename], compress_type=zipfile.ZIP_DEFLATED)
                    else:
                        zout.writestr(item, zin.read(item.filename))
                    written_names.add(item.filename)

    if repair_broken_anchors and updated:
        shutil.move(tmp_path, epub_path)

    degraded_anchors = list(repaired_ncx) + list(repaired_html_links)
    return {
        "epub": epub_path,
        "ncx_files": len(ncx_paths),
        "nav_toc_files": nav_toc_files,
        "broken_ncx": broken_ncx,
        "broken_html_links": broken_html_links,
        "repaired_ncx": repaired_ncx,
        "repaired_html_links": repaired_html_links,
        "degraded_anchors_count": len(degraded_anchors),
        "degraded_anchors": degraded_anchors[:20],
        "rebuilt_nav_toc": rebuilt_nav_toc,
        "rebuilt_inbook_toc": rebuilt_inbook_toc,
        "restored_flattened_html_toc": restored_flattened_html_toc,
        "empty_lists_removed": empty_lists_removed,
        "toc_tree_fixes": toc_tree_fixes,
        "passed": len(broken_ncx) == 0 and len(broken_html_links) == 0,
    }


def main():
    parser = argparse.ArgumentParser(description="Validate and optionally repair EPUB TOC, flattened nav/HTML TOCs & internal anchor links.")
    parser.add_argument("epub_path", help="Path to target EPUB file.")
    parser.add_argument("--source", default=None, help="Optional original EPUB to restore flattened HTML TOC links.")
    parser.add_argument("--check", action="store_true", help="Check only (default).")
    parser.add_argument("--repair-broken-anchors", action="store_true", help="Rebuild flattened nav/HTML TOCs & strip unresolvable #fragment anchors.")
    parser.add_argument("--json", action="store_true", help="Output JSON report.")
    args = parser.parse_args()

    res = inspect_and_repair_toc(args.epub_path, repair_broken_anchors=args.repair_broken_anchors, source_path=args.source)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("TOC_OK:" if res["passed"] else "TOC_ISSUES:", json.dumps(res, ensure_ascii=False))
    sys.exit(0 if res["passed"] else 1)


if __name__ == "__main__":
    main()
