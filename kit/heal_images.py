"""Detect and stitch multi-strip sliced illustrations in EPUBs and inject responsive CSS."""

import argparse
import io
import json
import os
import posixpath
import shutil
import sys
import zipfile
from lxml import etree
from PIL import Image

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.security import XHTML_NS, localname, parse_xml_safe, validate_zip_members

import re

NS = {"x": XHTML_NS}

RESPONSIVE_IMG_START = "/* Responsive image & figure containment fix */"
RESPONSIVE_IMG_END = "/* End Responsive image & figure containment fix */"

RESPONSIVE_IMG_CSS = f"""
{RESPONSIVE_IMG_START}
img:not(.inline):not([class^="inline"]):not([class*=" inline"]), svg {{
  max-width: 100%;
  max-height: 82vh;
  object-fit: contain;
  page-break-inside: avoid;
  break-inside: avoid;
}}
figure.icon-figure img {{
  max-width: 56px !important;
  width: auto;
  height: auto;
}}
table.icon-legend td.icon-cell img {{
  width: 48px;
  max-width: 48px !important;
  height: auto;
}}
img.stitched-figure {{
  width: auto !important;
  height: auto !important;
}}
img.stitched-figure, img.class_s2, img.class_s4, img.class_s5, img.class_s9u, img.class_sj1, img.class_su {{
  display: block;
  margin: 0.75em auto;
}}
img.class_s1f, img.class_s6 {{
  max-width: 5.5em !important;
  display: inline-block;
}}
img.class_s8, img.class_s9j {{
  max-width: 12em !important;
  display: block;
  margin: 0.5em auto;
}}
{RESPONSIVE_IMG_END}
"""


def strip_old_responsive_img_css(css_text: str) -> str:
    if RESPONSIVE_IMG_START not in css_text:
        return css_text
    if RESPONSIVE_IMG_END in css_text:
        pattern = re.escape(RESPONSIVE_IMG_START) + r".*?" + re.escape(RESPONSIVE_IMG_END)
        return re.sub(pattern, "", css_text, flags=re.S).strip()
    pattern = re.escape(RESPONSIVE_IMG_START) + r".*?(?=/\*|$)"
    return re.sub(pattern, "", css_text, flags=re.S).strip()


def ink_spans(pil_img):
    rgb = pil_img.convert("RGB")
    w, h = rgb.size
    top = [px for px in range(w) if sum(rgb.getpixel((px, 0))) < 720]
    bot = [px for px in range(w) if sum(rgb.getpixel((px, h - 1))) < 720]
    t_span = (min(top), max(top)) if top else None
    b_span = (min(bot), max(bot)) if bot else None
    return (w, h, t_span, b_span)


def spans_overlap(s1, s2) -> bool:
    if s1 is None or s2 is None:
        return False
    return max(s1[0], s2[0]) <= min(s1[1], s2[1]) + 8


def resolve_img_path(xhtml_name: str, src: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(xhtml_name), src))


def heal_epub_images(epub_path: str, bilingual: bool = False) -> dict:
    tmp_path = epub_path + ".healimg.tmp"
    stitched_images = {}
    img_meta_cache = {}
    stitched_groups = []
    dedup_count = 0
    css_updated = []

    with zipfile.ZipFile(epub_path, "r") as zin:
        validate_zip_members(zin)
        namelist = set(zin.namelist())

        def get_meta(zpath):
            if zpath not in img_meta_cache:
                im = Image.open(io.BytesIO(zin.read(zpath)))
                img_meta_cache[zpath] = ink_spans(im)
            return img_meta_cache[zpath]

        def can_stitch(zpath_a, zpath_b) -> bool:
            if zpath_a not in namelist or zpath_b not in namelist:
                return False
            wa, ha, _, ba = get_meta(zpath_a)
            wb, hb, tb, _ = get_meta(zpath_b)
            return wa == wb and abs(ha - hb) <= 6 and spans_overlap(ba, tb)

        updated_files = {}
        for name in sorted(namelist):
            if name.endswith((".xhtml", ".html", ".htm")):
                root = parse_xml_safe(zin.read(name))
                changed = False

                for parent in list(root.iter()):
                    if not isinstance(parent.tag, str):
                        continue
                    children = list(parent)
                    i = 0
                    while i < len(children):
                        if not isinstance(children[i].tag, str) or localname(children[i]) != "img":
                            i += 1
                            continue
                        run = [children[i]]
                        j = i
                        while j + 1 < len(children) and isinstance(children[j + 1].tag, str) and localname(children[j + 1]) == "img":
                            if children[j].tail and children[j].tail.strip():
                                break
                            pa = resolve_img_path(name, children[j].get("src", ""))
                            pb = resolve_img_path(name, children[j + 1].get("src", ""))
                            if can_stitch(pa, pb):
                                run.append(children[j + 1])
                                j += 1
                            else:
                                break

                        if len(run) >= 2:
                            changed = True
                            zpaths = tuple(resolve_img_path(name, el.get("src", "")) for el in run)
                            target_zpath = zpaths[0]
                            if target_zpath not in stitched_images:
                                pils = [Image.open(io.BytesIO(zin.read(zp))).convert("RGB") for zp in zpaths]
                                w = pils[0].size[0]
                                total_h = sum(im.size[1] for im in pils)
                                canvas = Image.new("RGB", (w, total_h), (255, 255, 255))
                                y = 0
                                for im in pils:
                                    canvas.paste(im, (0, y))
                                    y += im.size[1]
                                buf = io.BytesIO()
                                ext = posixpath.splitext(target_zpath)[1].lower()
                                fmt = "PNG" if ext == ".png" else "JPEG"
                                save_kw = {"format": fmt}
                                if fmt == "JPEG":
                                    save_kw.update({"quality": 92, "subsampling": 0})
                                canvas.save(buf, **save_kw)
                                stitched_images[target_zpath] = buf.getvalue()
                                stitched_groups.append({
                                    "file": name,
                                    "strips": [el.get("src") for el in run],
                                    "size": [w, total_h],
                                })

                            first = run[0]
                            first.set("class", "stitched-figure")
                            last_tail = run[-1].tail or ""
                            if last_tail:
                                first.tail = (first.tail or "") + last_tail
                            for rem in run[1:]:
                                rid = rem.get("id")
                                if rid and not first.get("id"):
                                    first.set("id", rid)
                                parent.remove(rem)
                            children = list(parent)
                        i += 1

                if bilingual:
                    body = root.find("./x:body", namespaces=NS)
                    if body is not None:
                        bchildren = list(body)
                        for idx in range(len(bchildren) - 1):
                            p0, p1 = bchildren[idx], bchildren[idx + 1]
                            if (
                                isinstance(p0.tag, str)
                                and isinstance(p1.tag, str)
                                and localname(p0) == "p"
                                and localname(p1) == "p"
                                and p0.get("lang") != "vi"
                                and p1.get("lang") == "vi"
                            ):
                                imgs0 = [c for c in p0 if isinstance(c.tag, str) and localname(c) == "img"]
                                imgs1 = [c for c in p1 if isinstance(c.tag, str) and localname(c) == "img"]
                                if imgs0 and [im.get("src") for im in imgs0] == [im.get("src") for im in imgs1]:
                                    last_tail = imgs1[-1].tail or ""
                                    for im in imgs1:
                                        p1.remove(im)
                                    if last_tail:
                                        p1.text = last_tail + (p1.text or "")
                                    dedup_count += 1
                                    changed = True

                if changed:
                    updated_files[name] = etree.tostring(root, encoding="utf-8", xml_declaration=True)

            elif name.endswith("stylesheet.css"):
                css_text = zin.read(name).decode("utf-8", errors="ignore")
                base_css = strip_old_responsive_img_css(css_text)
                new_css = base_css.rstrip() + "\n" + RESPONSIVE_IMG_CSS
                if new_css != css_text:
                    updated_files[name] = new_css.encode("utf-8")
                    css_updated.append(name)

        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename in stitched_images:
                    zout.writestr(item, stitched_images[item.filename])
                elif item.filename in updated_files:
                    zout.writestr(item, updated_files[item.filename])
                else:
                    zout.writestr(item, zin.read(item.filename))

    shutil.move(tmp_path, epub_path)
    strips_merged = sum(max(0, len(g.get("strips", [])) - 1) for g in stitched_groups)
    return {
        "epub": epub_path,
        "stitched_count": len(stitched_groups),
        "strips_merged": strips_merged,
        "stitched_groups": stitched_groups,
        "bilingual_dedup_count": dedup_count,
        "css_updated": css_updated,
    }


def main():
    parser = argparse.ArgumentParser(description="Stitch sliced images and add responsive CSS in EPUB.")
    parser.add_argument("epub_path", help="Path to target EPUB file.")
    parser.add_argument("--bilingual", action="store_true", help="Deduplicate EN/VI repeated inline images.")
    parser.add_argument("--json", action="store_true", help="Output JSON summary.")
    args = parser.parse_args()

    res = heal_epub_images(args.epub_path, bilingual=args.bilingual)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"HEALED_IMAGES: stitched={res['stitched_count']}, dedup={res['bilingual_dedup_count']}")


if __name__ == "__main__":
    main()
