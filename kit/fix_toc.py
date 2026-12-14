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


def _build_nav_ol(nodes: list[dict], hdir: str, depth: int = 1, parent_is_part: bool = False, root_id: str | None = None):
    """Build a semantic multi-level EPUB3 <ol> hierarchy from parsed toc.ncx nodes."""
    ol = etree.Element(f"{{{XHTML_NS}}}ol")
    ol.set("class", "toc-root" if depth == 1 else "toc-sublist")
    if depth == 1 and root_id:
        ol.set("id", root_id)

    for node in nodes:
        lbl = unicodedata.normalize("NFC", " ".join((node["label"] or "").split()))
        target_file = node["target_file"]
        frag = node["frag"]

        if hdir:
            rel_file = posixpath.relpath(target_file, hdir)
        else:
            rel_file = target_file
        if rel_file == ".":
            rel_file = posixpath.basename(target_file)
        href = f"{rel_file}#{frag}" if frag else rel_file

        if re.match(r"^(?:Phần|Part)\s+(?:[IVXLCDM]+|\d+)\b", lbl, re.IGNORECASE):
            li_cls = "toc-part"
        elif (
            depth == 1
            or parent_is_part
            or re.match(r"^(?:Chương|Chapter|Phụ lục|Giới thiệu|Lời mở đầu|Lời cảm ơn|Mục lục)\b", lbl, re.IGNORECASE)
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

        if node["children"]:
            sub_ol = _build_nav_ol(node["children"], hdir, depth=depth + 1, parent_is_part=(li_cls == "toc-part"))
            li.append(sub_ol)

    return ol


def _count_tree_nodes(nodes: list[dict]) -> int:
    return sum(1 + _count_tree_nodes(n["children"]) for n in nodes)


def inspect_and_repair_toc(epub_path: str, repair_broken_anchors: bool = False) -> dict:
    tmp_path = epub_path + ".tocfix.tmp"
    repaired_ncx = []
    repaired_html_links = []
    rebuilt_nav_toc = 0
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

            if repair_broken_anchors and ncx_changed:
                updated[ncx_path] = etree.tostring(ncx_root, encoding="utf-8", xml_declaration=True, pretty_print=True)

        # Inspect/rebuild flattened EPUB3 <nav> TOCs and clean broken hidden auxiliary <nav> lists
        has_ncx_tree = _count_tree_nodes(primary_ncx_tree) >= 2
        for hname, root in html_map.items():
            hdir = posixpath.dirname(hname)
            nav_changed = False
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
                    has_empty_li_list = any(
                        not any(isinstance(k.tag, str) and localname(k).lower() == "li" for k in lc)
                        for lc in list_children
                    )
                    if a_cnt == 0 or (list_children and has_empty_li_list):
                        if not repair_broken_anchors:
                            broken_html_links.append({"file": hname, "href": "#toc", "reason": "flattened_unlinked_nav_toc"})
                        else:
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

            if repair_broken_anchors and nav_changed:
                updated[hname] = etree.tostring(root, encoding="utf-8", xml_declaration=True)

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
            with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    if item.filename in updated:
                        zout.writestr(item, updated[item.filename])
                    else:
                        zout.writestr(item, zin.read(item.filename))

    if repair_broken_anchors and updated:
        shutil.move(tmp_path, epub_path)

    degraded_anchors = list(repaired_ncx) + list(repaired_html_links)
    return {
        "epub": epub_path,
        "ncx_files": len(ncx_paths),
        "broken_ncx": broken_ncx,
        "broken_html_links": broken_html_links,
        "repaired_ncx": repaired_ncx,
        "repaired_html_links": repaired_html_links,
        "degraded_anchors_count": len(degraded_anchors),
        "degraded_anchors": degraded_anchors[:20],
        "rebuilt_nav_toc": rebuilt_nav_toc,
        "passed": len(broken_ncx) == 0 and len(broken_html_links) == 0,
    }


def main():
    parser = argparse.ArgumentParser(description="Validate and optionally repair EPUB TOC, flattened nav TOCs & internal anchor links.")
    parser.add_argument("epub_path", help="Path to target EPUB file.")
    parser.add_argument("--check", action="store_true", help="Check only (default).")
    parser.add_argument("--repair-broken-anchors", action="store_true", help="Rebuild flattened nav TOCs & strip unresolvable #fragment anchors.")
    parser.add_argument("--json", action="store_true", help="Output JSON report.")
    args = parser.parse_args()

    res = inspect_and_repair_toc(args.epub_path, repair_broken_anchors=args.repair_broken_anchors)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("TOC_OK:" if res["passed"] else "TOC_ISSUES:", json.dumps(res, ensure_ascii=False))
    sys.exit(0 if res["passed"] else 1)


if __name__ == "__main__":
    main()
