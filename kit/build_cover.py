#!/usr/bin/env python3
"""Deterministic 2x-supersampled studio cover generator (3200x1800 -> 1600x900) for ebook-vn-studio.

Runs 100% offline via Calibre's Python + Pillow runtime:
    /Applications/calibre.app/Contents/MacOS/calibre-debug -e kit/build_cover.py
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = REPO_ROOT / "docs" / "images" / "cover.png"

FONT_PATHS = {
    "sfns": "/System/Library/Fonts/SFNS.ttf",
    "sfns_mono": "/System/Library/Fonts/SFNSMono.ttf",
    "arial": "/System/Library/Fonts/Supplemental/Arial.ttf",
    "arial_bold": "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "menlo": "/System/Library/Fonts/Menlo.ttc",
    "georgia": "/System/Library/Fonts/Supplemental/Georgia.ttf",
    "georgia_bold": "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
    "georgia_italic": "/System/Library/Fonts/Supplemental/Georgia Italic.ttf",
}


def _font(kind: str, size: int, weight: int = 400, italic: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load macOS system fonts with variable weight support and zero-.notdef fallbacks."""
    if kind == "sans":
        p = Path(FONT_PATHS["sfns"])
        if p.exists():
            try:
                f = ImageFont.truetype(str(p), size=size)
                opsz = min(96, max(17, size // 2))
                f.set_variation_by_axes([100, opsz, 400, weight])
                return f
            except Exception:
                pass
        fb = Path(FONT_PATHS["arial_bold"] if weight >= 600 else FONT_PATHS["arial"])
        if fb.exists():
            return ImageFont.truetype(str(fb), size=size)
    elif kind == "mono":
        p = Path(FONT_PATHS["sfns_mono"])
        if p.exists():
            try:
                f = ImageFont.truetype(str(p), size=size)
                w_clamped = min(900, max(294, weight))
                f.set_variation_by_axes([294, w_clamped])
                return f
            except Exception:
                pass
        fb = Path(FONT_PATHS["menlo"])
        if fb.exists():
            return ImageFont.truetype(str(fb), size=size, index=1 if weight >= 600 else 0)
    elif kind == "serif":
        key = "georgia_italic" if italic else ("georgia_bold" if weight >= 600 else "georgia")
        p = Path(FONT_PATHS[key])
        if p.exists():
            return ImageFont.truetype(str(p), size=size)
    return ImageFont.load_default()


def draw_fitted_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    kind: str,
    size: int,
    max_w: float,
    fill: tuple[int, int, int, int],
    weight: int = 400,
    italic: bool = False,
    anchor: str | None = None,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Decrement font size until text width fits strictly inside max_w."""
    cur_size = size
    fnt = _font(kind, cur_size, weight=weight, italic=italic)
    while cur_size > 10 and draw.textlength(text, font=fnt) > max_w:
        cur_size -= 1
        fnt = _font(kind, cur_size, weight=weight, italic=italic)
    draw.text(xy, text, font=fnt, fill=fill, anchor=anchor)
    return fnt


def _draw_shadowed_card(
    canvas: Image.Image,
    box: tuple[int, int, int, int],
    radius: int,
    fill: tuple[int, int, int, int] = (255, 255, 255, 255),
    border: tuple[int, int, int, int] = (212, 212, 216, 255),
    shadow_alpha: int = 34,
) -> None:
    x0, y0, x1, y1 = box
    sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.rounded_rectangle([x0 + 6, y0 + 26, x1 + 6, y1 + 36], radius=radius, fill=(24, 24, 27, shadow_alpha))
    sh = sh.filter(ImageFilter.GaussianBlur(28))
    canvas.alpha_composite(sh)

    sh2 = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd2 = ImageDraw.Draw(sh2)
    sd2.rounded_rectangle([x0, y0 + 4, x1, y1 + 8], radius=radius, fill=(24, 24, 27, 22))
    sh2 = sh2.filter(ImageFilter.GaussianBlur(8))
    canvas.alpha_composite(sh2)

    card = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    cd.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill, outline=border, width=2)
    canvas.alpha_composite(card)


def _draw_vector_arrow(
    draw: ImageDraw.ImageDraw,
    x0: float,
    y: float,
    x1: float,
    color: tuple[int, int, int, int],
    width: int = 2,
) -> None:
    draw.line([(x0, y), (x1, y)], fill=color, width=width)
    head = 7
    draw.line([(x1 - head, y - head + 1), (x1, y), (x1 - head, y + head - 1)], fill=color, width=width)


def _draw_vector_check_badge(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    r: float,
    bg_color: tuple[int, int, int, int],
    fg_color: tuple[int, int, int, int],
) -> None:
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=bg_color)
    pts = [
        (cx - r * 0.45, cy + r * 0.02),
        (cx - r * 0.12, cy + r * 0.36),
        (cx + r * 0.48, cy - r * 0.32),
    ]
    draw.line(pts, fill=fg_color, width=3, joint="curve")


def _draw_dashed_line(
    draw: ImageDraw.ImageDraw,
    p0: tuple[float, float],
    p1: tuple[float, float],
    color: tuple[int, int, int, int],
    dash: int = 8,
    gap: int = 6,
    width: int = 2,
) -> None:
    x0, y0 = p0
    x1, y1 = p1
    dx, dy = x1 - x0, y1 - y0
    dist = (dx * dx + dy * dy) ** 0.5
    if dist == 0:
        return
    ux, uy = dx / dist, dy / dist
    pos = 0.0
    while pos < dist:
        end = min(dist, pos + dash)
        draw.line(
            [(x0 + ux * pos, y0 + uy * pos), (x0 + ux * end, y0 + uy * end)],
            fill=color,
            width=width,
        )
        pos += dash + gap


def _draw_left_card(canvas: Image.Image) -> None:
    left_box = (120, 248, 980, 1590)
    _draw_shadowed_card(canvas, left_box, radius=28)
    draw = ImageDraw.Draw(canvas)

    draw_fitted_text(draw, (168, 294), "GATE 0 & PLUGIN  ·  CALIBRE TRANSLATOR", "mono", 22, 764, (227, 99, 35, 255), weight=700)
    draw_fitted_text(draw, (168, 334), "Voice Card, Glossary & 1:1 DP Patch", "sans", 34, 764, (18, 18, 21, 255), weight=700)

    # Top Panel: Dark Inspector Card (168, 404, 932, 924)
    px0, py0, px1, py1 = 168, 404, 932, 924
    pw, ph = px1 - px0, py1 - py0
    panel = Image.new("RGBA", (pw, ph), (20, 20, 23, 255))
    pd = ImageDraw.Draw(panel)
    pd.rectangle([0, 0, pw, 54], fill=(28, 28, 33, 255))
    pd.line([(0, 54), (pw, 54)], fill=(45, 45, 52, 255), width=2)
    for idx, col in enumerate(((63, 63, 70, 255), (82, 82, 91, 255), (113, 113, 122, 255))):
        cx = 26 + idx * 20
        pd.ellipse([cx - 6, 21, cx + 6, 33], fill=col)
    draw_fitted_text(pd, (92, 17), "book_profile.py · glossary.txt", "mono", 17, 420, (180, 180, 190, 255), weight=500)
    pd.rounded_rectangle([pw - 190, 12, pw - 20, 42], radius=15, fill=(20, 83, 45, 255))
    draw_fitted_text(pd, (pw - 105, 27), "GATE 0 LOCKED", "mono", 15, 150, (74, 222, 128, 255), weight=700, anchor="mm")

    mask = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, pw, ph], radius=18, fill=255)
    canvas.paste(panel, (px0, py0), mask)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([px0, py0, px1, py1], radius=18, outline=(39, 39, 42, 255), width=2)

    # [BOOK CONTEXT] sub-box (194, 476, 906, 676)
    draw.rounded_rectangle([194, 476, 906, 676], radius=12, fill=(29, 29, 35, 255), outline=(48, 48, 58, 255), width=2)
    draw_fitted_text(draw, (216, 496), "[BOOK CONTEXT] · GLOBAL VOICE & XƯNG HÔ", "mono", 18, 668, (227, 99, 35, 255), weight=700)
    draw_fitted_text(draw, (216, 536), "Genre   : Non-fiction / Practical Guide", "mono", 18, 668, (228, 228, 231, 255), weight=400)
    draw_fitted_text(draw, (216, 574), "Tone    : Clear, witty, zero translationese", "mono", 18, 668, (228, 228, 231, 255), weight=400)
    draw_fitted_text(draw, (216, 612), 'Pronoun : "tôi" -> "bạn" locked across chunks', "mono", 18, 668, (253, 230, 138, 255), weight=500)

    # Domain Glossary sub-box (194, 694, 906, 900)
    draw.rounded_rectangle([194, 694, 906, 900], radius=12, fill=(29, 29, 35, 255), outline=(48, 48, 58, 255), width=2)
    draw_fitted_text(draw, (216, 712), "CLEAN GLOSSARY (59 TERMS · 0 PAREN CLUTTER)", "mono", 17, 668, (161, 161, 170, 255), weight=700)
    glossary_rows = [
        ("critical thinking", "tư duy phản biện"),
        ("cognitive bias", "thiên kiến nhận thức"),
        ("logical fallacy", "ngụy biện logic"),
    ]
    for idx, (en_term, vi_term) in enumerate(glossary_rows):
        ry = 750 + idx * 48
        draw.rounded_rectangle([216, ry, 504, ry + 38], radius=9, fill=(39, 39, 47, 255), outline=(58, 58, 68, 255), width=1)
        draw_fitted_text(draw, (360, ry + 19), en_term, "mono", 16, 268, (212, 212, 216, 255), weight=500, anchor="mm")
        _draw_vector_arrow(draw, 518, ry + 19, 566, (161, 161, 170, 255), width=2)
        draw.rounded_rectangle([580, ry, 884, ry + 38], radius=9, fill=(41, 29, 24, 255), outline=(120, 53, 28, 255), width=1)
        draw_fitted_text(draw, (732, ry + 19), vi_term, "mono", 16, 284, (253, 186, 116, 255), weight=600, anchor="mm")

    # Bottom Panel: Light Alignment & Audit Card (168, 956, 932, 1492)
    draw.rounded_rectangle([168, 956, 932, 1492], radius=18, fill=(248, 248, 247, 255), outline=(224, 224, 228, 255), width=2)
    draw_fitted_text(draw, (196, 980), "PATCHED_ELEMENT.PY · 1:1 DP ALIGNMENT", "mono", 18, 708, (82, 82, 91, 255), weight=700)

    align_rows = [
        ('<p id="c04"> §1..§4', "1:1 DP", '<p id="c04" lang="vi">'),
        ("<ul><li> 4 items", "KEEP LI", "<ul><li> 4 mục chuẩn"),
        ("1990-2000  ! (NFD)", "NFC", "1990–2000! (en-dash)"),
        ("SQLite Cache", "0 COST", "VI-Only / Bilingual"),
    ]
    for idx, (left_txt, mid_txt, right_txt) in enumerate(align_rows):
        ry = 1024 + idx * 70
        draw.rounded_rectangle([196, ry, 492, ry + 54], radius=10, fill=(255, 255, 255, 255), outline=(212, 212, 216, 255), width=2)
        draw_fitted_text(draw, (344, ry + 27), left_txt, "mono", 16, 276, (39, 39, 42, 255), weight=500, anchor="mm")

        draw.rounded_rectangle([504, ry + 8, 588, ry + 46], radius=10, fill=(18, 18, 21, 255))
        draw_fitted_text(draw, (546, ry + 27), mid_txt, "mono", 14, 76, (255, 255, 255, 255), weight=700, anchor="mm")

        draw.rounded_rectangle([600, ry, 904, ry + 54], radius=10, fill=(255, 247, 237, 255), outline=(253, 186, 116, 255), width=2)
        draw_fitted_text(draw, (752, ry + 27), right_txt, "mono", 16, 284, (154, 52, 18, 255), weight=600, anchor="mm")

    # Exception Audit Box (196, 1326, 904, 1466)
    draw.rounded_rectangle([196, 1326, 904, 1466], radius=14, fill=(255, 255, 255, 255), outline=(226, 226, 230, 255), width=2)
    draw_fitted_text(draw, (218, 1344), "AUDIT_EXCEPTIONS.PY · 53 SPINE FILES VERIFIED", "mono", 17, 664, (113, 113, 122, 255), weight=700)

    audit_pills = [
        (218, 422, "P0 CRITICAL: 0", (220, 252, 231, 255), (22, 101, 52, 255)),
        (438, 616, "P1 HIGH: 0", (220, 252, 231, 255), (22, 101, 52, 255)),
        (632, 882, "CLEAN PASS: 100%", (18, 18, 21, 255), (255, 255, 255, 255)),
    ]
    for x0, x1, txt, bg, fg in audit_pills:
        draw.rounded_rectangle([x0, 1386, x1, 1442], radius=12, fill=bg)
        draw_fitted_text(draw, ((x0 + x1) / 2, 1414), txt, "mono", 16, (x1 - x0) - 20, fg, weight=700, anchor="mm")

    draw_fitted_text(draw, (168, 1524), "DP 1:1 ALIGN · 0 SECRET EXPOSURE · OFFLINE CACHE", "mono", 21, 764, (82, 82, 91, 255), weight=500)


def _draw_center_card(canvas: Image.Image) -> None:
    center_box = (1030, 248, 2170, 1590)
    _draw_shadowed_card(canvas, center_box, radius=28, border=(24, 24, 27, 45))
    draw = ImageDraw.Draw(canvas)

    draw_fitted_text(draw, (1084, 294), "DESIGN 101 ENGINE  ·  EDITORIAL TYPOGRAPHY & 9 GATES", "mono", 22, 1032, (227, 99, 35, 255), weight=700)
    draw_fitted_text(draw, (1084, 334), "Vietnamese Micro-Typography & Anti-River Layout", "sans", 34, 1032, (18, 18, 21, 255), weight=700)

    # Inner CAD drafting stage (1084, 404, 2116, 1388)
    sx0, sy0, sx1, sy1 = 1084, 404, 2116, 1388
    draw.rounded_rectangle([sx0, sy0, sx1, sy1], radius=20, fill=(248, 248, 246, 255), outline=(222, 222, 226, 255), width=2)
    grid_step = 64
    for gx in range(sx0 + grid_step, sx1, grid_step):
        draw.line([(gx, sy0 + 4), (gx, sy1 - 4)], fill=(235, 235, 233, 255), width=2)
    for gy in range(sy0 + grid_step, sy1, grid_step):
        draw.line([(sx0 + 4, gy), (sx1 - 4, gy)], fill=(235, 235, 233, 255), width=2)

    # Left Open Book Page Specimen (1124, 444, 1756, 1348)
    page_box = (1124, 444, 1756, 1348)
    _draw_shadowed_card(canvas, page_box, radius=16, fill=(255, 255, 255, 255), border=(226, 226, 230, 255), shadow_alpha=24)
    draw = ImageDraw.Draw(canvas)

    # Blueprint measure guides
    guide_blue = (37, 99, 235, 110)
    _draw_dashed_line(draw, (1170, 464), (1170, 1330), guide_blue, dash=8, gap=6, width=2)
    _draw_dashed_line(draw, (1710, 464), (1710, 1330), guide_blue, dash=8, gap=6, width=2)
    draw.line([(1170, 480), (1710, 480)], fill=(37, 99, 235, 140), width=2)
    draw.line([(1170, 472), (1170, 488)], fill=(37, 99, 235, 180), width=2)
    draw.line([(1710, 472), (1710, 488)], fill=(37, 99, 235, 180), width=2)
    draw.rounded_rectangle([1262, 462, 1618, 496], radius=10, fill=(239, 246, 255, 255), outline=(191, 219, 254, 255), width=1)
    draw_fitted_text(draw, (1440, 479), "MAX-WIDTH: 38EM · LINE-HEIGHT: 1.65", "mono", 14, 340, (37, 99, 235, 255), weight=700, anchor="mm")

    # Chapter label + heading (inset cleanly inside blueprint guides: x=1186..1694)
    draw_fitted_text(draw, (1186, 514), "CHƯƠNG 04", "sans", 19, 200, (113, 113, 122, 255), weight=700)
    draw_fitted_text(draw, (1694, 515), "0.88EM · UPPERCASE ONLY", "mono", 14, 270, (227, 99, 35, 255), weight=700, anchor="ra")

    draw_fitted_text(draw, (1186, 550), "Nghệ thuật đặt câu hỏi", "serif", 32, 504, (18, 18, 21, 255), weight=700)
    draw_fitted_text(draw, (1186, 594), "và tư duy phản biện", "serif", 32, 504, (18, 18, 21, 255), weight=700)

    # Gestalt Proximity dimension ticks (above vs below)
    draw.line([(1154, 514), (1154, 548)], fill=(37, 99, 235, 170), width=2)
    draw.line([(1154, 636), (1154, 666)], fill=(227, 99, 35, 180), width=2)
    draw_fitted_text(draw, (1694, 642), "PROXIMITY >= 2.5X · RATIO 1.25X", "mono", 13, 330, (37, 99, 235, 255), weight=600, anchor="ra")

    # Body prose lines
    prose_lines = [
        "Trong giai đoạn 1990–2026, kỹ năng phân tích",
        "giúp người đọc nhận diện ngụy biện ẩn sau dữ",
        "liệu. Xem Chương 4 (100% mẫu thực tế) để giữ",
        "nhịp đọc mạch lạc, rõ dấu ể, ẫ, ự trên E-Ink.",
    ]
    for idx, line in enumerate(prose_lines):
        draw_fitted_text(draw, (1186, 668 + idx * 36), line, "serif", 21, 504, (39, 39, 42, 255))

    # Micro-typography tag pills below prose (1186..1694 = 508px)
    micro_tags = [
        (1186, 66, "NFC"),
        (1264, 144, "NBSP: Chương 4"),
        (1420, 118, "1990–2026"),
        (1550, 144, "<u> -> italic"),
    ]
    for tx, tw, lbl in micro_tags:
        draw.rounded_rectangle([tx, 824, tx + tw, 862], radius=10, fill=(244, 244, 245, 255), outline=(212, 212, 216, 255), width=1)
        draw_fitted_text(draw, (tx + tw / 2, 843), lbl, "mono", 14, tw - 12, (63, 63, 70, 255), weight=600, anchor="mm")

    # Anti-River Callout Specimen (1186, 892, 1694, 1168)
    draw.rounded_rectangle([1186, 892, 1694, 1168], radius=10, fill=(245, 245, 243, 255), outline=(228, 228, 231, 255), width=2)
    draw.rounded_rectangle([1186, 892, 1196, 1168], radius=4, fill=(227, 99, 35, 255))
    draw_fitted_text(draw, (1214, 914), "ANTI-RIVER BLOCKQUOTE · LEFT · HYPHENS: NONE", "mono", 15, 464, (227, 99, 35, 255), weight=700)
    quote_lines = [
        "“Đặt câu hỏi đúng quan trọng hơn câu trả",
        "lời vội: khối hẹp luôn căn trái để triệt",
        "tiêu hoàn toàn dòng sông trắng trên trang.”",
    ]
    for idx, qline in enumerate(quote_lines):
        draw_fitted_text(draw, (1214, 962 + idx * 42), qline, "serif", 21, 464, (39, 39, 42, 255), italic=True)

    # Caption Specimen (1186, 1206, 1694, 1314)
    draw.rounded_rectangle([1186, 1206, 1694, 1314], radius=10, fill=(250, 250, 250, 255), outline=(228, 228, 231, 255), width=2)
    draw_fitted_text(draw, (1440, 1236), "Hình 4.1 — Sơ đồ kiểm chứng giả thuyết", "serif", 18, 480, (82, 82, 91, 255), anchor="mm")
    draw_fitted_text(draw, (1440, 1280), "FIGCAPTION LOCKED: 0.86EM · LINE-HEIGHT 1.45", "mono", 15, 480, (113, 113, 122, 255), weight=600, anchor="mm")

    # Right Verification Column (1784..2080, y: 444..1348)
    themes = [
        (444, (255, 255, 255, 255), (212, 212, 216, 255), (24, 24, 27, 255), (113, 113, 122, 255), "LIGHT · CURRENTCOLOR"),
        (540, (244, 236, 216, 255), (223, 211, 184, 255), (59, 47, 35, 255), (120, 98, 74, 255), "SEPIA · 0 #FFF TRAPS"),
        (636, (20, 20, 23, 255), (39, 39, 42, 255), (244, 244, 245, 255), (161, 161, 170, 255), "DARK · 0 #000 TRAPS"),
    ]
    for ty, bg, bd, fg, sub_fg, label in themes:
        draw.rounded_rectangle([1784, ty, 2080, ty + 82], radius=14, fill=bg, outline=bd, width=2)
        draw_fitted_text(draw, (1806, ty + 14), "Aa Tiếng Việt", "serif", 21, 250, fg, weight=700)
        draw_fitted_text(draw, (1806, ty + 48), label, "mono", 14, 250, sub_fg, weight=600)

    # 9-Gate Checklist Card (1784, 740, 2080, 1348)
    _draw_shadowed_card(canvas, (1784, 740, 2080, 1348), radius=16, fill=(255, 255, 255, 255), border=(226, 226, 230, 255), shadow_alpha=20)
    draw = ImageDraw.Draw(canvas)
    draw_fitted_text(draw, (1806, 764), "9-GATE EPUB VERIFIER", "mono", 17, 252, (18, 18, 21, 255), weight=700)
    draw.line([(1806, 796), (2058, 796)], fill=(228, 228, 231, 255), width=2)

    gates = [
        "zip_and_xml_valid",
        "zero_active_threats",
        "zero_placeholders",
        "untranslated_check",
        "zero_mega_blobs",
        "zero_sliced_strips",
        "toc_4lvl_integrity",
        "design_101_layout",
        "source_4d_parity",
    ]
    for idx, gname in enumerate(gates):
        gy = 824 + idx * 57
        _draw_vector_check_badge(draw, 1822, gy + 10, 12, (22, 163, 74, 255), (255, 255, 255, 255))
        draw_fitted_text(draw, (1846, gy), gname, "mono", 16, 216, (39, 39, 42, 255), weight=500)

    # Bottom 3 Metric Boxes (y: 1418..1546)
    metrics = [
        ("TYPE & RHYTHM", "1.25× · LH 1.65"),
        ("4D SOURCE PARITY", "100% DATA RECALL"),
        ("HARD QA GATES", "9/9 PASS · 0 TRAPS"),
    ]
    mx = 1084
    mw = 326
    for idx, (mk, mv) in enumerate(metrics):
        bx = mx + idx * (mw + 24)
        draw.rounded_rectangle([bx, 1418, bx + mw, 1546], radius=16, fill=(244, 244, 242, 255), outline=(224, 224, 228, 255), width=2)
        draw_fitted_text(draw, (bx + 24, 1442), mk, "mono", 20, mw - 48, (100, 100, 110, 255), weight=600)
        draw_fitted_text(draw, (bx + 24, 1484), mv, "sans", 28, mw - 48, (18, 18, 21, 255), weight=700)


def _draw_right_card(canvas: Image.Image) -> None:
    right_box = (2220, 248, 3080, 1590)
    _draw_shadowed_card(canvas, right_box, radius=28)
    draw = ImageDraw.Draw(canvas)

    draw_fitted_text(draw, (2268, 294), "ONYX BOOX GO 6  ·  ADB & KOREADER KIT", "mono", 22, 764, (227, 99, 35, 255), weight=700)
    draw_fitted_text(draw, (2268, 334), "88MB E-Ink, 235k Dict & Offline Sync", "sans", 34, 764, (18, 18, 21, 255), weight=700)

    # Top Panel: Studio Surface + Boox Go 6 Device Frame (2268, 404, 3032, 920)
    draw.rounded_rectangle([2268, 404, 3032, 920], radius=18, fill=(230, 229, 224, 255), outline=(212, 212, 216, 255), width=2)
    _draw_shadowed_card(canvas, (2344, 426, 2956, 898), radius=28, fill=(28, 28, 32, 255), border=(50, 50, 58, 255), shadow_alpha=36)
    draw = ImageDraw.Draw(canvas)

    # E-Ink Carta Display (2372, 452, 2928, 848)
    draw.rounded_rectangle([2372, 452, 2928, 848], radius=10, fill=(239, 236, 228, 255), outline=(213, 209, 199, 255), width=2)
    draw_fitted_text(draw, (2650, 872), "BOOX GO 6", "mono", 14, 180, (113, 113, 122, 255), weight=600, anchor="mm")

    # E-Ink Reader Bar
    draw_fitted_text(draw, (2394, 470), "KOReader · Noto Serif 23", "mono", 15, 320, (87, 83, 78, 255), weight=600)
    draw_fitted_text(draw, (2906, 470), "Wi-Fi OFF · 68%", "mono", 15, 200, (87, 83, 78, 255), weight=600, anchor="ra")
    draw.line([(2394, 496), (2906, 496)], fill=(214, 210, 200, 255), width=1)

    # E-Ink Book Text + Highlighted Phrase
    draw_fitted_text(draw, (2394, 510), "Khi đánh giá một lập luận, việc nhận ra", "serif", 20, 512, (28, 25, 23, 255))
    hl_prefix = "nhanh các "
    hl_target = "ngụy biện logic"
    hl_suffix = " giúp ta tránh kết luận vội."
    f_eink = _font("serif", 20)
    w_pre = draw.textlength(hl_prefix, font=f_eink)
    w_tgt = draw.textlength(hl_target, font=f_eink)
    hx0 = 2394 + w_pre
    draw.rounded_rectangle([hx0 - 4, 540, hx0 + w_tgt + 4, 570], radius=5, fill=(214, 210, 196, 255))
    draw_fitted_text(draw, (2394, 544), hl_prefix + hl_target + hl_suffix, "serif", 20, 512, (28, 25, 23, 255))

    # Floating Offline Translate Card (2394, 592, 2906, 828)
    draw.rounded_rectangle([2394, 592, 2906, 828], radius=12, fill=(250, 249, 245, 255), outline=(28, 25, 23, 255), width=2)
    draw_fitted_text(draw, (2416, 610), "OFFLINE TRANSLATE · STARDICT 235,561", "mono", 15, 468, (227, 99, 35, 255), weight=700)
    draw_fitted_text(draw, (2416, 644), "ngụy biện logic — lỗi lập luận ẩn", "sans", 21, 468, (24, 24, 27, 255), weight=700)
    draw_fitted_text(draw, (2416, 682), "1-tap highlight · Google Dịch Offline (0đ)", "sans", 17, 468, (63, 63, 70, 255), weight=500)
    draw.line([(2416, 726), (2884, 726)], fill=(228, 224, 214, 255), width=1)

    actions = ["Highlight", "Ghi chú", "Từ điển", "Onyx Sync"]
    ax0 = 2416
    aw = 108
    for idx, act in enumerate(actions):
        bx = ax0 + idx * (aw + 12)
        is_accent = idx == 0
        bg_btn = (28, 25, 23, 255) if is_accent else (239, 236, 228, 255)
        fg_btn = (255, 255, 255, 255) if is_accent else (28, 25, 23, 255)
        draw.rounded_rectangle([bx, 750, bx + aw, 804], radius=10, fill=bg_btn, outline=(200, 196, 186, 255), width=1)
        draw_fitted_text(draw, (bx + aw / 2, 777), act, "sans", 15, aw - 12, fg_btn, weight=600, anchor="mm")

    # Bottom Panel: Boox OS 4.x RAM & Highlight Pipeline (2268, 952, 3032, 1388)
    draw.rounded_rectangle([2268, 952, 3032, 1388], radius=18, fill=(248, 248, 247, 255), outline=(224, 224, 228, 255), width=2)
    draw_fitted_text(draw, (2296, 976), "BOOX OS 4.X RAM & HIGHLIGHT PIPELINE", "mono", 18, 708, (82, 82, 91, 255), weight=700)

    # RAM Telemetry Bars
    draw_fitted_text(draw, (2296, 1022), "NeoReader Stock", "sans", 19, 320, (63, 63, 70, 255), weight=600)
    draw_fitted_text(draw, (3004, 1023), "505 MB PSS", "mono", 17, 220, (113, 113, 122, 255), weight=600, anchor="ra")
    draw.rounded_rectangle([2296, 1054, 3004, 1082], radius=8, fill=(212, 212, 216, 255))

    draw_fitted_text(draw, (2296, 1102), "KOReader Tuned", "sans", 19, 320, (18, 18, 21, 255), weight=700)
    draw_fitted_text(draw, (3004, 1103), "88 MB PSS (-82%)", "mono", 17, 260, (227, 99, 35, 255), weight=700, anchor="ra")
    draw.rounded_rectangle([2296, 1134, 3004, 1162], radius=8, fill=(236, 236, 238, 255))
    draw.rounded_rectangle([2296, 1134, 2420, 1162], radius=8, fill=(227, 99, 35, 255))

    # Pipeline Receipt Box (2296, 1196, 3004, 1362)
    draw.rounded_rectangle([2296, 1196, 3004, 1362], radius=14, fill=(255, 255, 255, 255), outline=(226, 226, 230, 255), width=2)
    draw_fitted_text(draw, (2318, 1216), "~769 MB FREE RAM · BOOX LIBRARY COVERS INTACT", "mono", 17, 664, (24, 24, 27, 255), weight=700)
    draw_fitted_text(draw, (2318, 1262), "push-book: cr3cache clean · MD5 match · .sdr safe", "mono", 16, 664, (82, 82, 91, 255), weight=500)
    draw_fitted_text(draw, (2318, 1306), "highlights -> ALL-HIGHLIGHTS.md (Obsidian/Notion)", "mono", 16, 664, (21, 128, 61, 255), weight=600)

    # 4 Token/Surface Swatches (y: 1418..1546)
    swatches = [
        ("#E36323", (227, 99, 35, 255), (255, 255, 255, 255)),
        ("#EFECE4", (239, 236, 228, 255), (18, 18, 21, 255)),
        ("#F4ECD8", (244, 236, 216, 255), (18, 18, 21, 255)),
        ("#121215", (18, 18, 21, 255), (255, 255, 255, 255)),
    ]
    sw_x = 2268
    sw_w = 179
    for idx, (hex_txt, bgc, fgc) in enumerate(swatches):
        sx = sw_x + idx * (sw_w + 16)
        draw.rounded_rectangle([sx, 1418, sx + sw_w, 1546], radius=16, fill=bgc, outline=(212, 212, 216, 255), width=2)
        draw_fitted_text(draw, (sx + 20, 1492), hex_txt, "mono", 22, sw_w - 40, fgc, weight=600)


def build_cover(out_path: Path = DEFAULT_OUT) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    W, H = 3200, 1800
    canvas = Image.new("RGBA", (W, H), (240, 239, 236, 255))

    # Subtle radial studio cyclorama lighting
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([320, -120, W - 320, H - 180], fill=(252, 252, 250, 235))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    canvas.alpha_composite(glow)

    draw = ImageDraw.Draw(canvas)
    tick_col = (186, 186, 192, 255)
    for tx, ty, dx, dy in [(72, 72, 28, 28), (W - 72, 72, -28, 28), (72, H - 72, 28, -28), (W - 72, H - 72, -28, -28)]:
        draw.line([(tx, ty), (tx + dx, ty)], fill=tick_col, width=2)
        draw.line([(tx, ty), (tx, ty + dy)], fill=tick_col, width=2)

    # Top header strip
    draw_fitted_text(
        draw,
        (120, 86),
        "EBOOK VN STUDIO  ·  CALIBRE DESIGN 101 & ONYX BOOX E-INK TOOLKIT",
        "mono",
        25,
        2320,
        (92, 92, 100, 255),
        weight=500,
    )
    draw_fitted_text(
        draw,
        (120, 128),
        "English EPUB to 9-Gate Vietnamese Book & 88MB Boox E-Ink",
        "sans",
        50,
        2360,
        (18, 18, 21, 255),
        weight=700,
    )

    # Right pill badge in header
    pill_box = [W - 640, 108, W - 120, 174]
    draw.rounded_rectangle(pill_box, radius=33, fill=(18, 18, 21, 255))
    draw_fitted_text(
        draw,
        ((pill_box[0] + pill_box[2]) / 2, (pill_box[1] + pill_box[3]) / 2),
        "9/9 HARD GATES · 100% OFFLINE",
        "mono",
        22,
        480,
        (244, 244, 245, 255),
        weight=600,
        anchor="mm",
    )

    _draw_left_card(canvas)
    _draw_center_card(canvas)
    _draw_right_card(canvas)

    # Bottom technical specification bar
    draw = ImageDraw.Draw(canvas)
    draw.line([(120, 1656), (W - 120, 1656)], fill=(214, 214, 218, 255), width=2)
    draw_fitted_text(
        draw,
        (120, 1686),
        "CALIBRE-DEBUG PYTHON + PILLOW  ·  100% OFFLINE KIT  ·  ZERO SECRET EXPOSURE  ·  STARDICT 235K  ·  ADB REVERSIBLE",
        "mono",
        21,
        2400,
        (82, 82, 91, 255),
        weight=500,
    )
    draw_fitted_text(
        draw,
        (W - 120, 1686),
        "kit/ + skills/boox-ereader-optimizer",
        "mono",
        21,
        520,
        (18, 18, 21, 255),
        weight=700,
        anchor="ra",
    )

    final = canvas.convert("RGB").resize((1600, 900), Image.Resampling.LANCZOS)
    final.save(out_path, format="PNG", optimize=True)
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 1600x900 studio cover image for ebook-vn-studio.")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Output PNG path.")
    args = parser.parse_args()
    saved = build_cover(Path(args.out))
    print(f"COVER_OK: {saved}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
