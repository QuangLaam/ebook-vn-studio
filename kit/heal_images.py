"""Detect and stitch multi-strip sliced illustrations in EPUBs and inject responsive CSS."""

import argparse
import io
import json
import os
import posixpath
import shutil
import sys
import zipfile
from collections import Counter
from lxml import etree
from PIL import Image, ImageFilter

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


MAX_EINK_SIDE = 1600
MAX_EINK_GATE_SIDE = 2200
MAX_EINK_GATE_MP = 4.5


def _rgb_to_hsv_stats(r: int, g: int, b: int) -> tuple[float, float, float]:
    mx = max(r, g, b)
    mn = min(r, g, b)
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    if mx == 0:
        return 0.0, 0.0, luma
    sat = (mx - mn) / mx
    val = mx / 255.0
    return sat, val, luma


def _detect_flat_muddy_diagram(pil_rgb: Image.Image) -> tuple[int, int, int] | None:
    """Detect non-cover diagrams with large flat saturated fills in the E-Ink mid-gray mud zone
    (luma 55..178, saturation >= 0.45) carrying dark text/lines or forming a large solid flat shape."""
    w, h = pil_rgb.size
    # Protect small brand logos / publisher icons (e.g., 340-410px red/cyan ship badges)
    if max(w, h) < 550:
        return None

    sm = pil_rgb.copy()
    sm.thumbnail((160, 160), Image.BILINEAR)
    sw, sh = sm.size
    px = list(sm.getdata())
    total = len(px)
    if total < 400:
        return None

    bins: Counter[tuple[int, int, int]] = Counter()
    for r, g, b in px:
        sat, val, luma = _rgb_to_hsv_stats(r, g, b)
        if sat >= 0.45 and val >= 0.35 and 55 <= luma <= 178:
            bins[(r // 16 * 16 + 8, g // 16 * 16 + 8, b // 16 * 16 + 8)] += 1

    if not bins:
        return None
    dom_bin, _ = bins.most_common(1)[0]
    r0, g0, b0 = dom_bin

    # Refine dominant RGB centroid and build binary masks on thumbnail
    dom_mask = [0] * total
    white_mask = [0] * total
    dark_mask = [0] * total
    sr = sg = sb = dom_cnt = tight_cnt = 0
    for idx, (r, g, b) in enumerate(px):
        dr = r - r0
        dg = g - g0
        db = b - b0
        dsq = dr * dr + dg * dg + db * db
        if dsq <= 52 * 52:
            dom_mask[idx] = 1
            sr += r
            sg += g
            sb += b
            dom_cnt += 1
            if dsq <= 20 * 20:
                tight_cnt += 1
        sat, _val, luma = _rgb_to_hsv_stats(r, g, b)
        if luma >= 228 and sat <= 0.14:
            white_mask[idx] = 1
        elif luma <= 95:
            dark_mask[idx] = 1

    dom_ratio = dom_cnt / total
    tight_ratio = tight_cnt / total
    # Reject photos / continuous gradients (sepia portraits, etc.): real flat diagrams hold >= 16%
    # pixels tightly clustered within RGB distance 20 of the dominant solid color.
    if dom_ratio < 0.18 or tight_ratio < 0.16 or dom_cnt == 0:
        return None

    r_avg = sr // dom_cnt
    g_avg = sg // dom_cnt
    b_avg = sb // dom_cnt

    # Check interior polarity: dark text inside fill vs thick white silhouette inside fill
    dark_in_dom = 0
    thick_white_in_dom = 0
    dom_im = Image.new("L", (sw, sh))
    dom_im.putdata([255 if v else 0 for v in dom_mask])
    # Close thin dividers/text to approximate the filled diagram interior
    dom_closed = dom_im.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.MinFilter(7))
    closed_data = list(dom_closed.getdata())
    white_im = Image.new("L", (sw, sh))
    white_im.putdata([255 if v else 0 for v in white_mask])
    # Eroding white leaves only thick solid white blobs (excludes thin divider lines & white text strokes)
    white_thick_data = list(white_im.filter(ImageFilter.MinFilter(5)).getdata())

    for idx in range(total):
        if closed_data[idx] > 127:
            if dark_mask[idx]:
                dark_in_dom += 1
            if white_thick_data[idx] > 127:
                thick_white_in_dom += 1

    dark_ratio = dark_in_dom / total
    thick_white_ratio = thick_white_in_dom / total
    # Reject white-on-color posters/logos where thick white shapes sit on colored backgrounds without dark text
    if dark_ratio >= 0.012:
        return (r_avg, g_avg, b_avg)
    if dom_ratio >= 0.32 and thick_white_ratio <= 0.025:
        return (r_avg, g_avg, b_avg)
    return None


def _keep_large_components(mask_im: Image.Image, min_area_ratio: float = 0.08) -> Image.Image:
    """Keep only connected components covering >= min_area_ratio of the image (BFS on small mask)."""
    mw, mh = mask_im.size
    data = mask_im.tobytes()
    total = mw * mh
    min_area = int(total * min_area_ratio)
    visited = bytearray(total)
    keep = bytearray(total)
    for start in range(total):
        if data[start] < 128 or visited[start]:
            continue
        stack = [start]
        visited[start] = 1
        comp = []
        while stack:
            cur = stack.pop()
            comp.append(cur)
            y, x = divmod(cur, mw)
            if x > 0:
                nb = cur - 1
                if not visited[nb] and data[nb] >= 128:
                    visited[nb] = 1
                    stack.append(nb)
            if x + 1 < mw:
                nb = cur + 1
                if not visited[nb] and data[nb] >= 128:
                    visited[nb] = 1
                    stack.append(nb)
            if y > 0:
                nb = cur - mw
                if not visited[nb] and data[nb] >= 128:
                    visited[nb] = 1
                    stack.append(nb)
            if y + 1 < mh:
                nb = cur + mw
                if not visited[nb] and data[nb] >= 128:
                    visited[nb] = 1
                    stack.append(nb)
        if len(comp) >= min_area:
            for idx in comp:
                keep[idx] = 255
    return Image.frombytes("L", (mw, mh), bytes(keep))


def _rescue_diagram_for_eink(pil_rgb: Image.Image, dom_rgb: tuple[int, int, int]) -> Image.Image:
    """Convert flat saturated mid-gray diagram fills (e.g. cyan pie wedges behind black text)
    into crisp paper-white fills with dark anti-aliased text, clean enclosed dividers, and darkened accents."""
    w, h = pil_rgb.size
    r0, g0, b0 = dom_rgb
    luma0 = 0.299 * r0 + 0.587 * g0 + 0.114 * b0

    # Build connected-component large-fill mask at ~256px scale so thin colored headings outside the
    # chart stay cleanly separated without punching square morphological holes inside text regions.
    scale = min(1.0, 256.0 / max(w, h))
    mw, mh = max(32, int(round(w * scale))), max(32, int(round(h * scale)))
    small = pil_rgb.resize((mw, mh), Image.BILINEAR)
    spx = list(small.getdata())

    dom_sm_bytes = bytearray(mw * mh)
    dark_sm_bytes = bytearray(mw * mh)
    for idx, (r, g, b) in enumerate(spx):
        dr, dg, db = r - r0, g - g0, b - b0
        if dr * dr + dg * dg + db * db <= 64 * 64:
            dom_sm_bytes[idx] = 255
        if 0.299 * r + 0.587 * g + 0.114 * b <= 92.0:
            dark_sm_bytes[idx] = 255

    dom_sm = Image.frombytes("L", (mw, mh), bytes(dom_sm_bytes))
    # Keep only solid wedge/shape components (>= 1.5% area) BEFORE any dilation so bold colored
    # headings/labels outside the chart (individual glyphs < 0.3% area) never merge into large_sm.
    wedges_sm = _keep_large_components(dom_sm, min_area_ratio=0.015)
    # Close thin white radial dividers and fill ALL interior holes (including the center star hub!)
    # via border flood-fill so zero interior cyan pixels ever fall into the exterior dark-text branch.
    bridged_sm = wedges_sm.filter(ImageFilter.MaxFilter(9))
    padded = Image.new("L", (mw + 2, mh + 2), 0)
    padded.paste(bridged_sm, (1, 1))
    pw, ph = padded.size
    pdata = bytearray(padded.tobytes())
    ext_stack = [0]
    pdata[0] = 128
    while ext_stack:
        cur = ext_stack.pop()
        y, x = divmod(cur, pw)
        if x > 0 and pdata[cur - 1] == 0:
            pdata[cur - 1] = 128
            ext_stack.append(cur - 1)
        if x + 1 < pw and pdata[cur + 1] == 0:
            pdata[cur + 1] = 128
            ext_stack.append(cur + 1)
        if y > 0 and pdata[cur - pw] == 0:
            pdata[cur - pw] = 128
            ext_stack.append(cur - pw)
        if y + 1 < ph and pdata[cur + pw] == 0:
            pdata[cur + pw] = 128
            ext_stack.append(cur + pw)
    filled_sm = Image.frombytes("L", (pw, ph), bytes(255 if v != 128 else 0 for v in pdata)).crop((1, 1, mw + 1, mh + 1))
    large_sm = filled_sm.filter(ImageFilter.MinFilter(9))
    # Slightly expanded rim buffer prevents outer-edge anti-aliased cyan pixels from turning into dark speckles
    rim_buf_sm = large_sm.filter(ImageFilter.MaxFilter(5))

    # Build halo mask around dark text so white radial dividers passing behind center black titles stay clear
    dark_halo_sm = Image.frombytes("L", (mw, mh), bytes(dark_sm_bytes)).filter(ImageFilter.MaxFilter(11))
    # Build exact geometric sandwich mask for enclosed thin white dividers & white interior text
    large_data = large_sm.tobytes()
    wedges_data = wedges_sm.filter(ImageFilter.MaxFilter(3)).tobytes()
    enclosed_sm = bytearray(mw * mh)
    rad = max(3, int(round(min(mw, mh) * 0.025)))
    dr_d = max(2, int(round(rad * 0.75)))
    for y in range(rad, mh - rad):
        row = y * mw
        for x in range(rad, mw - rad):
            idx = row + x
            if large_data[idx] < 128:
                continue
            h_hit = wedges_data[idx - rad] >= 128 and wedges_data[idx + rad] >= 128
            v_hit = wedges_data[idx - rad * mw] >= 128 and wedges_data[idx + rad * mw] >= 128
            d1_hit = wedges_data[idx - dr_d * mw - dr_d] >= 128 and wedges_data[idx + dr_d * mw + dr_d] >= 128
            d2_hit = wedges_data[idx - dr_d * mw + dr_d] >= 128 and wedges_data[idx + dr_d * mw - dr_d] >= 128
            if h_hit or v_hit or d1_hit or d2_hit:
                enclosed_sm[idx] = 255
    enclosed_full = Image.frombytes("L", (mw, mh), bytes(enclosed_sm)).resize((w, h), Image.BILINEAR).tobytes()
    large_full = large_sm.resize((w, h), Image.BILINEAR).tobytes()
    rim_buf_full = rim_buf_sm.resize((w, h), Image.BILINEAR).tobytes()
    dark_halo_full = dark_halo_sm.resize((w, h), Image.BILINEAR).tobytes()

    src = pil_rgb.tobytes()
    out = bytearray(len(src))
    r0f, g0f, b0f = float(r0), float(g0), float(b0)
    paper_v = 248
    ink_v = 16
    divider_v = 112
    denom_dark = max(1.0, luma0 - 16.0)
    denom_light = max(1.0, 255.0 - luma0)
    n_px = w * h

    for i in range(n_px):
        o = i * 3
        r = src[o]
        g = src[o + 1]
        b = src[o + 2]
        dr = r - r0f
        dg = g - g0f
        db = b - b0f
        dist_sq = dr * dr + dg * dg + db * db
        luma = 0.299 * r + 0.587 * g + 0.114 * b

        if large_full[i] > 127:
            mx = r if r >= g and r >= b else (g if g >= b else b)
            mn = r if r <= g and r <= b else (g if g <= b else b)
            sat = (mx - mn) / mx if mx > 0 else 0.0

            if dist_sq <= 56 * 56:
                out[o] = paper_v
                out[o + 1] = paper_v
                out[o + 2] = paper_v
            elif luma < luma0 - 6.0:
                t = (luma - 16.0) / denom_dark
                if t < 0.0:
                    t = 0.0
                elif t > 1.0:
                    t = 1.0
                v = int(ink_v + t * (paper_v - ink_v))
                out[o] = v
                out[o + 1] = v
                out[o + 2] = v
            elif enclosed_full[i] > 127 and dark_halo_full[i] < 128 and (sat <= 0.42 or luma > luma0 + 18.0):
                t = (255.0 - luma) / denom_light
                if t < 0.0:
                    t = 0.0
                elif t > 1.0:
                    t = 1.0
                v = int(divider_v + t * (paper_v - divider_v))
                out[o] = v
                out[o + 1] = v
                out[o + 2] = v
            else:
                out[o] = paper_v
                out[o + 1] = paper_v
                out[o + 2] = paper_v
        else:
            if rim_buf_full[i] > 127 and luma >= luma0 - 8.0:
                # Outer contour rim of the rescued shape -> clean paper white/light gray (no dashed speckles)
                out[o] = paper_v if dist_sq <= 96 * 96 else r
                out[o + 1] = paper_v if dist_sq <= 96 * 96 else g
                out[o + 2] = paper_v if dist_sq <= 96 * 96 else b
                continue
            mx = r if r >= g and r >= b else (g if g >= b else b)
            mn = r if r <= g and r <= b else (g if g <= b else b)
            sat = (mx - mn) / mx if mx > 0 else 0.0
            # Darken standalone thin colored headings/arrows outside the rescued shape
            if sat >= 0.40 and luma <= 198.0 and dist_sq <= 96 * 96:
                out[o] = 28
                out[o + 1] = 28
                out[o + 2] = 28
            elif sat >= 0.18 and luma > luma0 and luma < 245.0:
                t = (luma - luma0) / denom_light
                if t < 0.0:
                    t = 0.0
                elif t > 1.0:
                    t = 1.0
                v = int(32 + t * (255 - 32))
                out[o] = v
                out[o + 1] = v
                out[o + 2] = v
            else:
                out[o] = r
                out[o + 1] = g
                out[o + 2] = b

    return Image.frombytes("RGB", (w, h), bytes(out))


def optimize_image_for_eink(img_bytes: bytes, zpath: str, max_side: int = MAX_EINK_SIDE) -> tuple[bytes, dict]:
    """Resize oversized content images to E-Ink-safe dimensions and rescue low-contrast flat-fill diagrams."""
    stats = {"resized": False, "contrast_rescued": False, "orig_size": None, "new_size": None, "bytes_before": len(img_bytes), "bytes_after": len(img_bytes)}
    bname = posixpath.basename(zpath).lower()
    ext = posixpath.splitext(bname)[1]
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        return img_bytes, stats
    if "cover" in bname:
        return img_bytes, stats

    try:
        im = Image.open(io.BytesIO(img_bytes))
        orig_fmt = im.format or ("PNG" if ext == ".png" else "JPEG")
        w, h = im.size
        stats["orig_size"] = [w, h]
        changed = False

        if im.mode not in ("RGB", "L"):
            im_work = im.convert("RGB")
        elif im.mode == "L":
            im_work = im.convert("RGB")
        else:
            im_work = im

        if max(w, h) > max_side:
            im_work = im_work.copy()
            im_work.thumbnail((max_side, max_side), Image.LANCZOS)
            stats["resized"] = True
            changed = True

        dom_rgb = _detect_flat_muddy_diagram(im_work)
        if dom_rgb is not None:
            im_work = _rescue_diagram_for_eink(im_work, dom_rgb)
            stats["contrast_rescued"] = True
            changed = True

        stats["new_size"] = [im_work.size[0], im_work.size[1]]
        if not changed:
            return img_bytes, stats

        buf = io.BytesIO()
        if orig_fmt == "JPEG":
            im_out = im_work.convert("L") if stats["contrast_rescued"] else im_work
            im_out.save(buf, format="JPEG", quality=(90 if stats["contrast_rescued"] else 88), optimize=True)
        else:
            # Keep lossless PNG for diagrams & rescued graphics (sharp text edges, zero ringing)
            im_out = im_work.convert("L") if stats["contrast_rescued"] else im_work
            im_out.save(buf, format="PNG", optimize=True)
        new_bytes = buf.getvalue()
        stats["bytes_after"] = len(new_bytes)
        return new_bytes, stats
    except Exception:
        return img_bytes, stats


def heal_epub_images(epub_path: str, bilingual: bool = False) -> dict:
    tmp_path = epub_path + ".healimg.tmp"
    stitched_images = {}
    eink_images = {}
    eink_stats = {
        "resized_count": 0,
        "contrast_rescued_count": 0,
        "bytes_before": 0,
        "bytes_after": 0,
        "rescued_files": [],
    }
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

        # E-Ink safe resize & contrast rescue for all non-cover raster images (after stitching)
        for zname in sorted(namelist):
            ext = posixpath.splitext(zname)[1].lower()
            if ext not in (".png", ".jpg", ".jpeg", ".webp"):
                continue
            raw_data = stitched_images[zname] if zname in stitched_images else zin.read(zname)
            opt_data, opt_st = optimize_image_for_eink(raw_data, zname)
            eink_stats["bytes_before"] += opt_st["bytes_before"]
            eink_stats["bytes_after"] += opt_st["bytes_after"]
            if opt_st["resized"] or opt_st["contrast_rescued"]:
                eink_images[zname] = opt_data
                if opt_st["resized"]:
                    eink_stats["resized_count"] += 1
                if opt_st["contrast_rescued"]:
                    eink_stats["contrast_rescued_count"] += 1
                    eink_stats["rescued_files"].append(zname)

        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename in eink_images:
                    zout.writestr(item, eink_images[item.filename])
                elif item.filename in stitched_images:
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
        "eink_optimized": eink_stats,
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
