"""Hardened, 100% offline universal PDF-to-Clean-EPUB3 converter (PyMuPDF + IBM Docling + Pandoc --sandbox).

Architecture (4 stages + --check-env):
  0. --check-env --json : Verifies isolated docling-venv, zero-pickle models_dir, CVE guards
                          (docling-core >= 2.48.4, PyMuPDF > 1.27.0), Apple Vision ocrmac,
                          and Pandoc --sandbox readiness.
  1. Stage 1 (PyMuPDF)  : Pre-PDF intake + surgical text-only watermark redaction (preserves
                          vector diagrams, images, tables, and body prose) + Page 1 cover PNG.
  2. Stage 2 (Docling)  : 100% offline IBM Docling layout/table/figure extraction (HF_HUB_OFFLINE=1,
                          enable_remote_services=False, artifacts_path=<local_models>, Apple Vision
                          OcrMacOptions only when scanned_ratio >= 0.15 or --ocr; omits FURNITURE).
  3. Stage 3 (Pandoc)   : Defense-in-depth HTML sanitization (strips scripts/iframes/events/remote
                          URLs/path escapes) + clean e-ink CSS + sandboxed `pandoc --sandbox` EPUB3.
  4. Stage 4 (Validate) : Zip-Slip & XXE-safe XML validation (`kit/security.py`), active-threat audit,
                          and TOC/anchor integrity verification (`kit/fix_toc.py`).

Security Mandates:
  - ZERO network imports anywhere in this module.
  - Auto-delegates cleanly from `calibre-debug` or system Python to `workspace/docling-venv/bin/python`
    with stripped PYTHON*/CALIBRE* env vars and forced offline flags.
  - Emits deterministic JSON metrics and verdicts only (never prints raw book prose).
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import html as html_mod
import importlib.metadata
import importlib.util
import inspect
import io
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import warnings
import zipfile
from collections import Counter
from pathlib import Path

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

DEFAULT_VENV_PYTHON = os.path.join(REPO_ROOT, "workspace", "docling-venv", "bin", "python")
DEFAULT_MODELS_DIR = os.path.join(REPO_ROOT, "workspace", "docling-models")

MIN_DOCLING_CORE_VERSION = (2, 48, 4)  # CVE-2026-24009 fix
MIN_PYMUPDF_EXCLUSIVE_VERSION = (1, 27, 0)  # CVE-2026-3308 fix (strictly > 1.27.0)

FORBIDDEN_PICKLE_EXTS = frozenset({".pt", ".pth", ".pkl", ".pickle"})

EXPLICIT_WATERMARK_KEYWORDS = (
    "member copy",
    "not for distribution",
    "complimentary iiba",
    "do not distribute",
)

DANGEROUS_HTML_TAGS = frozenset(
    {"script", "iframe", "object", "embed", "applet", "form", "base", "link", "style"}
)
DANGEROUS_URI_PREFIXES = ("javascript:", "vbscript:", "data:text/html", "file:")
SAFE_DATA_IMAGE_PREFIXES = (
    "data:image/png;base64,",
    "data:image/jpeg;base64,",
    "data:image/jpg;base64,",
    "data:image/webp;base64,",
    "data:image/gif;base64,",
)

EINK_BASE_CSS = """@page {
  margin-top: 18pt;
  margin-bottom: 18pt;
  margin-left: 16pt;
  margin-right: 16pt;
}
body {
  font-family: serif;
  line-height: 1.6;
  margin: 0;
  padding: 0 2%;
  widows: 2;
  orphans: 2;
}
h1, h2, h3, h4, h5, h6 {
  font-family: sans-serif;
  line-height: 1.25;
  page-break-after: avoid;
  break-after: avoid;
  margin-top: 1.3em;
  margin-bottom: 0.45em;
}
h1 {
  font-size: 1.65em;
  border-bottom: 1px solid #888;
  padding-bottom: 0.25em;
}
h2 { font-size: 1.35em; }
h3 { font-size: 1.15em; }
h4 { font-size: 1.02em; }
p {
  margin-top: 0;
  margin-bottom: 0.7em;
  text-align: left;
  hyphens: none;
  -webkit-hyphens: none;
}
ul, ol {
  margin-top: 0.3em;
  margin-bottom: 0.8em;
  padding-left: 1.4em;
}
li {
  margin-bottom: 0.35em;
}
figure {
  margin: 1.1em 0;
  text-align: center;
  page-break-inside: avoid;
  break-inside: avoid;
}
img {
  max-width: 100%;
  max-height: 82vh;
  height: auto;
  object-fit: contain;
  display: block;
  margin: 0.6em auto;
}
figcaption {
  font-size: 0.88em;
  font-style: italic;
  line-height: 1.4;
  margin-top: 0.35em;
  text-align: center;
}
table {
  width: 100%;
  border-collapse: collapse;
  margin: 0.85em 0 1.1em 0;
  font-size: 0.9em;
  line-height: 1.4;
}
th, td {
  border: 1px solid #888;
  padding: 0.4em 0.55em;
  text-align: left;
  vertical-align: top;
}
th {
  font-weight: bold;
}
.footnote {
  font-size: 0.9em;
  line-height: 1.45;
  margin: 0.6em 0 0.8em 0.6em;
  padding-left: 0.65em;
  border-left: 2px solid #888;
}
pre, code {
  font-family: monospace;
  font-size: 0.9em;
}
pre {
  white-space: pre-wrap;
  word-break: break-word;
  border-left: 2px solid #888;
  padding: 0.5em 0.75em;
  margin: 0.8em 0;
  line-height: 1.45;
  page-break-inside: avoid;
  break-inside: avoid;
}
blockquote {
  margin: 0.8em 0;
  padding-left: 1em;
  border-left: 2px solid #888;
  font-style: italic;
}
"""


def _enforce_offline_env() -> None:
    """Force offline and zero-telemetry environment variables in-process."""
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["DO_NOT_TRACK"] = "1"


def _build_clean_subprocess_env() -> dict[str, str]:
    """Strip PYTHON*/CALIBRE* vars and enforce offline flags for isolated venv subprocesses."""
    clean_env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PYTHON", "CALIBRE", "DYLD_", "QT_", "VIRTUAL_ENV", "CONDA_"))
    }
    path_parts = [p for p in clean_env.get("PATH", "").split(os.pathsep) if p]
    for extra in ("/opt/homebrew/bin", "/usr/local/bin"):
        if extra not in path_parts:
            path_parts.insert(0, extra)
    clean_env["PATH"] = os.pathsep.join(path_parts)
    clean_env["HF_HUB_OFFLINE"] = "1"
    clean_env["HF_HUB_DISABLE_TELEMETRY"] = "1"
    clean_env["TRANSFORMERS_OFFLINE"] = "1"
    clean_env["DO_NOT_TRACK"] = "1"
    clean_env["EBOOK_VN_DOCLING_DELEGATED"] = "1"
    return clean_env


def _is_running_in_venv(venv_python: str) -> bool:
    """Return True if the current interpreter belongs to the target virtualenv."""
    if not venv_python:
        return False
    venv_root = os.path.dirname(os.path.dirname(os.path.abspath(venv_python)))
    return os.path.realpath(sys.prefix) == os.path.realpath(venv_root)


def _import_pymupdf():
    """Import PyMuPDF cleanly without emitting deprecation warnings on stdout/stderr."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        try:
            import pymupdf as fitz_mod

            return fitz_mod
        except ImportError:
            import fitz as fitz_mod

            return fitz_mod


def _parse_version_tuple(version_str: str | None) -> tuple[int, ...] | None:
    """Parse leading numeric version components from a PEP 440 version string."""
    if not version_str:
        return None
    m = re.match(r"^\s*(\d+(?:\.\d+)*)", str(version_str))
    if not m:
        return None
    return tuple(int(part) for part in m.group(1).split("."))


def _compare_versions(ver_str: str | None, ref: tuple[int, ...]) -> int | None:
    """Compare parsed version against ref tuple; returns -1, 0, 1, or None if unparseable."""
    parsed = _parse_version_tuple(ver_str)
    if parsed is None:
        return None
    n = max(len(parsed), len(ref))
    a = parsed + (0,) * (n - len(parsed))
    b = ref + (0,) * (n - len(ref))
    if a < b:
        return -1
    if a > b:
        return 1
    return 0


def _version_ge(ver_str: str | None, ref: tuple[int, ...]) -> bool:
    cmp_res = _compare_versions(ver_str, ref)
    return cmp_res is not None and cmp_res >= 0


def _version_gt(ver_str: str | None, ref: tuple[int, ...]) -> bool:
    cmp_res = _compare_versions(ver_str, ref)
    return cmp_res is not None and cmp_res > 0


def _get_pkg_version(*names: str) -> str | None:
    for name in names:
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            continue
    return None


def _get_pymupdf_version() -> str | None:
    ver = _get_pkg_version("PyMuPDF", "pymupdf")
    if ver:
        return ver
    try:
        fitz_mod = _import_pymupdf()
        fver = getattr(fitz_mod, "version", None)
        if isinstance(fver, (tuple, list)) and fver:
            return str(fver[0])
    except Exception:
        pass
    return None


def _find_pandoc() -> str | None:
    candidates = [
        shutil.which("pandoc") or "",
        "/opt/homebrew/bin/pandoc",
        "/usr/local/bin/pandoc",
        "/usr/bin/pandoc",
    ]
    for cand in candidates:
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def _check_pandoc_sandbox(pandoc_path: str | None) -> tuple[str | None, bool]:
    """Return (pandoc_version_line, sandbox_supported) by probing `pandoc --sandbox`."""
    if not pandoc_path:
        return None, False
    version_line = None
    try:
        vproc = subprocess.run(
            [pandoc_path, "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
            check=False,
        )
        if vproc.returncode == 0:
            lines = vproc.stdout.decode("utf-8", errors="ignore").splitlines()
            if lines:
                version_line = lines[0].strip()
    except Exception:
        version_line = None

    sandbox_ok = False
    try:
        sproc = subprocess.run(
            [pandoc_path, "--sandbox", "--from=html", "--to=plain"],
            input=b"<p>ok</p>",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=15,
            check=False,
        )
        sandbox_ok = sproc.returncode == 0
    except Exception:
        sandbox_ok = False
    return version_line, sandbox_ok


def _scan_models_dir(models_dir: str) -> dict:
    """Audit models directory for presence, safetensors weights, and zero forbidden pickle weights."""
    exists = os.path.isdir(models_dir)
    if not exists:
        return {
            "exists": False,
            "model_files_count": 0,
            "safetensors_files_count": 0,
            "pickle_files_count": 0,
            "pickle_files_sample": [],
        }

    total_files = 0
    safetensors_count = 0
    pickle_files: list[str] = []
    for root, _dirs, files in os.walk(models_dir, followlinks=False):
        for fname in files:
            total_files += 1
            low = fname.lower()
            _, ext = os.path.splitext(low)
            if ext == ".safetensors":
                safetensors_count += 1
            elif ext in FORBIDDEN_PICKLE_EXTS:
                rel = os.path.relpath(os.path.join(root, fname), models_dir)
                pickle_files.append(rel)

    return {
        "exists": True,
        "model_files_count": total_files,
        "safetensors_files_count": safetensors_count,
        "pickle_files_count": len(pickle_files),
        "pickle_files_sample": sorted(pickle_files)[:10],
    }


def _check_ocrmac_available() -> bool:
    """Verify Apple Vision `ocrmac` and Docling's `OcrMacOptions` are importable."""
    if importlib.util.find_spec("ocrmac") is None:
        return False
    try:
        import ocrmac  # noqa: F401
        from docling.datamodel.pipeline_options import OcrMacOptions  # noqa: F401

        return True
    except Exception:
        return False


def _delegate_json_call(args_list: list[str], venv_python: str, timeout: int = 1800) -> dict:
    """Delegate a CLI invocation to the isolated docling-venv and parse its JSON response."""
    clean_env = _build_clean_subprocess_env()
    proc = subprocess.run(
        [venv_python, os.path.abspath(__file__), *args_list],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=clean_env,
        timeout=timeout,
        check=False,
    )
    out_txt = proc.stdout.decode("utf-8", errors="ignore").strip()
    json_start = out_txt.find("{")
    parsed_obj = None
    if json_start != -1:
        try:
            parsed_obj = json.loads(out_txt[json_start:])
        except json.JSONDecodeError:
            parsed_obj = None
    if parsed_obj is not None:
        if proc.returncode == 0 and parsed_obj.get("passed", True) is not False:
            return parsed_obj
        errs = parsed_obj.get("errors") or []
        err_msg = "; ".join(str(e) for e in errs) if errs else f"passed={parsed_obj.get('passed')}"
        raise RuntimeError(f"Delegated docling-venv subprocess failed (rc={proc.returncode}): {err_msg}")
    err_tail = proc.stderr.decode("utf-8", errors="ignore").strip()[-300:]
    raise RuntimeError(
        f"Delegated docling-venv subprocess failed (rc={proc.returncode}): {err_tail or 'no JSON output'}"
    )


def check_docling_env(
    venv_python: str = DEFAULT_VENV_PYTHON,
    models_dir: str = DEFAULT_MODELS_DIR,
) -> dict:
    """Run security & offline readiness audit for Docling + PyMuPDF + Apple Vision + Pandoc."""
    _enforce_offline_env()

    if (
        os.path.exists(venv_python)
        and not _is_running_in_venv(venv_python)
        and os.environ.get("EBOOK_VN_DOCLING_DELEGATED") != "1"
    ):
        return _delegate_json_call(
            [
                "--check-env",
                "--json",
                "--venv-python",
                venv_python,
                "--models-dir",
                models_dir,
            ],
            venv_python=venv_python,
            timeout=120,
        )

    venv_exists = os.path.isfile(venv_python) and os.access(venv_python, os.X_OK)
    models_scan = _scan_models_dir(models_dir)
    docling_ver = _get_pkg_version("docling")
    docling_core_ver = _get_pkg_version("docling-core", "docling_core")
    pymupdf_ver = _get_pymupdf_version()
    docling_core_ok = _version_ge(docling_core_ver, MIN_DOCLING_CORE_VERSION)
    pymupdf_ok = _version_gt(pymupdf_ver, MIN_PYMUPDF_EXCLUSIVE_VERSION)
    ocrmac_ok = _check_ocrmac_available()
    easyocr_installed = importlib.util.find_spec("easyocr") is not None
    pandoc_path = _find_pandoc()
    pandoc_version, pandoc_sandbox_ok = _check_pandoc_sandbox(pandoc_path)

    issues: list[str] = []
    if not venv_exists:
        issues.append(f"venv_python missing: {venv_python}")
    if not models_scan["exists"]:
        issues.append(f"models_dir missing: {models_dir}")
    elif models_scan["model_files_count"] == 0:
        issues.append(f"models_dir is empty: {models_dir}")
    if models_scan["pickle_files_count"] > 0:
        issues.append(
            f"forbidden pickle weights found in models_dir ({models_scan['pickle_files_count']})"
        )
    if not docling_ver:
        issues.append("docling package not installed in active environment")
    if not docling_core_ok:
        issues.append(
            f"docling-core {docling_core_ver or 'missing'} < 2.48.4 (CVE-2026-24009)"
        )
    if not pymupdf_ok:
        issues.append(
            f"PyMuPDF {pymupdf_ver or 'missing'} <= 1.27.0 (CVE-2026-3308)"
        )
    if not ocrmac_ok:
        issues.append("ocrmac (Apple Vision OCR) not available")
    if easyocr_installed:
        issues.append("easyocr must not be installed (pickle weight security rule)")
    if not pandoc_path:
        issues.append("pandoc binary not found")
    elif not pandoc_sandbox_ok:
        issues.append(f"pandoc at {pandoc_path} does not support --sandbox")

    ready = len(issues) == 0
    return {
        "ready": ready,
        "python_executable": sys.executable,
        "running_in_docling_venv": _is_running_in_venv(venv_python),
        "venv_python": venv_python,
        "venv_python_exists": venv_exists,
        "models_dir": models_dir,
        "models_dir_exists": models_scan["exists"],
        "model_files_count": models_scan["model_files_count"],
        "safetensors_files_count": models_scan["safetensors_files_count"],
        "pickle_files_count": models_scan["pickle_files_count"],
        "pickle_files_sample": models_scan["pickle_files_sample"],
        "docling_version": docling_ver,
        "docling_core_version": docling_core_ver,
        "docling_core_cve_2026_24009_ok": docling_core_ok,
        "pymupdf_version": pymupdf_ver,
        "pymupdf_cve_2026_3308_ok": pymupdf_ok,
        "ocrmac_available": ocrmac_ok,
        "easyocr_installed": easyocr_installed,
        "pandoc_path": pandoc_path,
        "pandoc_version": pandoc_version,
        "pandoc_sandbox_supported": pandoc_sandbox_ok,
        "offline_env_enforced": (
            os.environ.get("HF_HUB_OFFLINE") == "1"
            and os.environ.get("HF_HUB_DISABLE_TELEMETRY") == "1"
            and os.environ.get("TRANSFORMERS_OFFLINE") == "1"
        ),
        "issues": issues,
    }


def parse_page_range(spec: str | None) -> tuple[int, int] | None:
    """Parse a 1-based inclusive page range string like '1-5' or '3'."""
    if not spec:
        return None
    raw = spec.strip()
    if re.fullmatch(r"\d+", raw):
        p = int(raw)
        if p < 1:
            raise ValueError(f"Page numbers must be >= 1: {spec}")
        return (p, p)
    m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", raw)
    if not m:
        raise ValueError(f"Invalid --page-range format (expected START-END): {spec}")
    start, end = int(m.group(1)), int(m.group(2))
    if start < 1 or end < start:
        raise ValueError(f"Invalid --page-range bounds (1 <= start <= end): {spec}")
    return (start, end)


def _sanitize_metadata_value(val: str | None, fallback: str) -> str:
    txt = unicodedata.normalize("NFC", " ".join((val or "").split())).strip()
    txt = re.sub(r"[\x00-\x1f\x7f]", "", txt)
    return txt or fallback


# ---------------------------------------------------------------------------
# Stage 1: Pre-PDF Intake + Surgical Watermark Pre-Clean (PyMuPDF)
# ---------------------------------------------------------------------------
def _estimate_deskew_angle(pil_img) -> float:
    """Fast pure-PIL horizontal-projection deskew estimator (-3.0..+3.0 deg in 0.5 deg steps)."""
    from PIL import Image

    gray = pil_img.convert("L")
    w, h = gray.size
    if w < 100 or h < 100:
        return 0.0
    scale = min(1.0, 420.0 / max(w, h))
    small = gray.resize((max(32, int(w * scale)), max(32, int(h * scale))), Image.BILINEAR)

    def _row_variance(im) -> float:
        sw, sh = im.size
        data = im.tobytes()
        # Invert so dark ink has high weight; measure variance of row ink sums
        row_sums = []
        for y in range(sh):
            row = data[y * sw : (y + 1) * sw]
            row_sums.append(sum(255 - b for b in row if b < 180))
        if not row_sums:
            return 0.0
        mean = sum(row_sums) / len(row_sums)
        return sum((v - mean) ** 2 for v in row_sums) / len(row_sums)

    base_score = _row_variance(small)
    if base_score <= 0.0:
        return 0.0

    best_angle = 0.0
    best_score = base_score
    for step in (-6, -5, -4, -3, -2, -1, 1, 2, 3, 4, 5, 6):
        ang = step * 0.5
        rot = small.rotate(ang, resample=Image.BILINEAR, fillcolor=255)
        sc = _row_variance(rot)
        if sc > best_score:
            best_score = sc
            best_angle = ang

    # Require >= 3% projection-variance gain before rotating so straight scans stay untouched
    if best_score < base_score * 1.03:
        return 0.0
    return best_angle


def _crop_white_margins(pil_img, pad_px: int = 28):
    """CleanShot-style tight text-region crop: trim excessive outer white margins so OCR gets larger glyphs."""
    from PIL import ImageOps

    gray = pil_img.convert("L")
    # Invert so ink (> 18) becomes non-zero; threshold light scanner paper noise (< 18 -> 0)
    inv = ImageOps.invert(gray).point(lambda p: 255 if p > 22 else 0)
    bbox = inv.getbbox()
    if not bbox:
        return pil_img, False
    w, h = pil_img.size
    x0 = max(0, bbox[0] - pad_px)
    y0 = max(0, bbox[1] - pad_px)
    x1 = min(w, bbox[2] + pad_px)
    y1 = min(h, bbox[3] + pad_px)
    cw, ch = x1 - x0, y1 - y0
    # Only crop when it meaningfully trims >= 12% area while keeping a valid content block
    if cw < w * 0.25 or ch < h * 0.20 or (cw * ch) > (w * h * 0.88):
        return pil_img, False
    return pil_img.crop((x0, y0, x1, y1)), True


def _enhance_scanned_pdf(
    doc,
    fitz,
    work_dir: str,
    page_range: tuple[int, int] | None = None,
) -> tuple[str, dict]:
    """Deskew, CleanShot-style margin-crop, contrast-boost, and rebuild scanned pages into a sterile pixel-only PDF."""
    from PIL import Image, ImageFilter, ImageOps

    out_pdf = os.path.join(work_dir, "enhanced_scans.pdf")
    clean_doc = fitz.open()
    page_count = len(doc)
    start_idx = (page_range[0] - 1) if page_range else 0
    end_idx = min(page_count, page_range[1]) if page_range else page_count

    enhanced_pages = 0
    deskewed_pages = 0
    cropped_pages = 0
    try:
        for pno in range(start_idx, end_idx):
            page = doc[pno]
            rect = page.rect
            longest = max(1.0, rect.width, rect.height)
            # Target ~200 DPI equivalent (capped at 2200px longest side for speed & memory safety)
            scale = min(2.6, 2200.0 / longest)
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

            # Keep Page 1 cover color intact; deskew + margin-crop + contrast/sharpen content pages for OCR
            out_w, out_h = rect.width, rect.height
            if pno > 0:
                ang = _estimate_deskew_angle(img)
                if abs(ang) >= 0.5:
                    img = img.rotate(ang, resample=Image.BICUBIC, fillcolor=(255, 255, 255))
                    deskewed_pages += 1
                img, did_crop = _crop_white_margins(img, pad_px=28)
                if did_crop:
                    cropped_pages += 1
                    # Keep natural aspect ratio scaled to target page width for clean Docling layout
                    out_h = max(100.0, rect.width * (img.height / max(1, img.width)))
                img = ImageOps.autocontrast(img, cutoff=1)
                img = img.filter(ImageFilter.SHARPEN)
                enhanced_pages += 1

            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=92, optimize=True)
            new_rect = fitz.Rect(0, 0, out_w, out_h)
            new_page = clean_doc.new_page(width=out_w, height=out_h)
            new_page.insert_image(new_rect, stream=buf.getvalue())

        clean_doc.save(out_pdf, deflate=True, garbage=3)
    finally:
        clean_doc.close()

    return out_pdf, {
        "enhanced_pages": enhanced_pages,
        "deskewed_pages": deskewed_pages,
        "cropped_pages": cropped_pages,
        "sterile_pixel_rebuild": True,
    }


def stage1_intake_and_clean(
    pdf_path: str,
    work_dir: str,
    strip_watermarks: str = "auto",
    extract_cover: bool = True,
    page_range: tuple[int, int] | None = None,
) -> dict:
    """Run Pre-PDF intake, surgical text-only watermark redaction, and optional cover render."""
    from kit.pdf_intake import inspect_pdf_intake

    with contextlib.redirect_stdout(io.StringIO()):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)
            intake = inspect_pdf_intake(pdf_path)

    fitz = _import_pymupdf()
    redact_img_none = getattr(fitz, "PDF_REDACT_IMAGE_NONE", 0)
    redact_gfx_none = getattr(fitz, "PDF_REDACT_GRAPHICS_NONE", 0)

    doc = fitz.open(pdf_path)
    watermarks_redacted = 0
    watermark_pages_cleaned = 0
    working_pdf = pdf_path
    cover_path: str | None = None

    try:
        page_count = len(doc)
        raw_meta = doc.metadata or {}
        pdf_meta = {
            "title": (raw_meta.get("title") or "").strip(),
            "author": (raw_meta.get("author") or "").strip(),
        }

        if page_range is not None:
            start_idx = max(0, page_range[0] - 1)
            end_idx = min(page_count, page_range[1])
            target_indices = list(range(start_idx, end_idx))
        else:
            target_indices = list(range(page_count))

        should_strip = False
        if strip_watermarks == "on":
            should_strip = True
        elif strip_watermarks == "auto":
            should_strip = (
                intake.get("watermark_pages", 0) >= 5
                or intake.get("watermark_hits", 0) > 0
                or bool(intake.get("repeated_rotated_watermarks"))
            )

        if should_strip and target_indices:
            repeated_rotated_keys: set[str] = {
                str(item.get("token_preview", "")).lower()
                for item in intake.get("repeated_rotated_watermarks", [])
                if item.get("token_preview")
            }

            # Also count rotated repeating spans across target pages if not already captured
            if not repeated_rotated_keys and page_count >= 5:
                rot_counter: Counter[str] = Counter()
                for idx in range(page_count):
                    try:
                        tdict = doc[idx].get_text("dict")
                        seen_page: set[str] = set()
                        for blk in tdict.get("blocks", []):
                            if blk.get("type") != 0:
                                continue
                            for ln in blk.get("lines", []):
                                _dx, dy = ln.get("dir", (1.0, 0.0))
                                if abs(dy) > 0.35:
                                    ltxt = " ".join(
                                        (sp.get("text") or "").strip()
                                        for sp in ln.get("spans", [])
                                    ).strip()
                                    if len(ltxt) >= 6:
                                        key = ltxt[:40].lower()
                                        if key not in seen_page:
                                            seen_page.add(key)
                                            rot_counter[key] += 1
                    except Exception:
                        continue
                min_rep = max(5, int(page_count * 0.20))
                for k, cnt in rot_counter.items():
                    if cnt >= min_rep:
                        repeated_rotated_keys.add(k)

            for idx in target_indices:
                page = doc[idx]
                page_redactions = 0
                try:
                    tdict = page.get_text("dict")
                except Exception:
                    continue

                for blk in tdict.get("blocks", []):
                    if blk.get("type") != 0:
                        continue
                    for ln in blk.get("lines", []):
                        _dx, dy = ln.get("dir", (1.0, 0.0))
                        is_rotated = abs(dy) > 0.35
                        spans = ln.get("spans", [])
                        line_txt = " ".join(
                            (sp.get("text") or "").strip() for sp in spans
                        ).strip()
                        if not line_txt:
                            continue
                        line_low = line_txt.lower()
                        line_key = line_low[:40]

                        is_explicit_wm = any(
                            kw in line_low for kw in EXPLICIT_WATERMARK_KEYWORDS
                        )
                        is_repeated_rot_wm = (
                            is_rotated
                            and len(line_txt) >= 6
                            and line_key in repeated_rotated_keys
                        )
                        if not (is_explicit_wm or is_repeated_rot_wm):
                            continue

                        # Redact individual non-empty spans with fill=False so underlying
                        # vector diagrams, images, tables, and body prose stay untouched.
                        span_added = False
                        for sp in spans:
                            if not (sp.get("text") or "").strip():
                                continue
                            bbox = sp.get("bbox")
                            if not bbox:
                                continue
                            rect = fitz.Rect(bbox)
                            if rect.is_empty or rect.width <= 0 or rect.height <= 0:
                                continue
                            page.add_redact_annot(rect, fill=False)
                            span_added = True
                        if not span_added and ln.get("bbox"):
                            rect = fitz.Rect(ln["bbox"])
                            if not rect.is_empty and rect.width > 0 and rect.height > 0:
                                page.add_redact_annot(rect, fill=False)
                                span_added = True
                        if span_added:
                            page_redactions += 1

                if page_redactions > 0:
                    page.apply_redactions(
                        images=redact_img_none,
                        graphics=redact_gfx_none,
                    )
                    watermarks_redacted += page_redactions
                    watermark_pages_cleaned += 1

            if watermarks_redacted > 0:
                cleaned_pdf = os.path.join(work_dir, "cleaned_input.pdf")
                doc.save(cleaned_pdf, deflate=True, garbage=3)
                working_pdf = cleaned_pdf

        if extract_cover and page_count > 0:
            p0 = doc[0]
            longest = max(1.0, p0.rect.width, p0.rect.height)
            scale = min(2.0, 1600.0 / longest)
            pix = p0.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            cover_file = os.path.join(work_dir, "cover.png")
            pix.save(cover_file)
            if os.path.isfile(cover_file) and os.path.getsize(cover_file) > 0:
                cover_path = cover_file

        scan_enhance_stats = {
            "enhanced_pages": 0,
            "deskewed_pages": 0,
            "sterile_pixel_rebuild": False,
        }
        scanned_ratio = float(intake.get("scanned_ratio", 0.0) or 0.0)
        if scanned_ratio >= 0.15 and page_count > 0:
            try:
                working_pdf, scan_enhance_stats = _enhance_scanned_pdf(
                    doc=doc,
                    fitz=fitz,
                    work_dir=work_dir,
                    page_range=page_range,
                )
            except Exception:
                scan_enhance_stats["error"] = "fallback_original_pdf"

        pdf_toc: list[list] = []
        try:
            raw_toc = doc.get_toc() or []
            for entry in raw_toc:
                if not isinstance(entry, (list, tuple)) or len(entry) < 3:
                    continue
                lvl, ttl, pg = int(entry[0]), str(entry[1] or "").strip(), int(entry[2] or 0)
                if not ttl or lvl < 1:
                    continue
                if page_range is not None and pg > 0:
                    if pg < page_range[0] or pg > page_range[1]:
                        continue
                pdf_toc.append([lvl, ttl, pg])
        except Exception:
            pdf_toc = []
    finally:
        doc.close()

    return {
        "intake": intake,
        "working_pdf": working_pdf,
        "watermarks_redacted": watermarks_redacted,
        "watermark_pages_cleaned": watermark_pages_cleaned,
        "cover_path": cover_path,
        "pdf_meta": pdf_meta,
        "page_count": page_count,
        "pdf_toc": pdf_toc,
        "scan_enhance": scan_enhance_stats,
    }


# ---------------------------------------------------------------------------
# Stage 2: Hardened Offline IBM Docling Extraction
# ---------------------------------------------------------------------------
def stage2_docling_extract(
    working_pdf: str,
    work_dir: str,
    models_dir: str,
    intake: dict,
    lang: str = "en",
    image_scale: float = 2.0,
    ocr_mode: str = "auto",
    page_range: tuple[int, int] | None = None,
) -> dict:
    """Run strictly offline IBM Docling extraction with local models & Apple Vision OCR only."""
    _enforce_offline_env()

    # Runtime security gates before loading any ML weights
    docling_core_ver = _get_pkg_version("docling-core", "docling_core")
    if not _version_ge(docling_core_ver, MIN_DOCLING_CORE_VERSION):
        raise RuntimeError(
            f"Security block: docling-core {docling_core_ver or 'missing'} < 2.48.4 (CVE-2026-24009)"
        )
    pymupdf_ver = _get_pymupdf_version()
    if not _version_gt(pymupdf_ver, MIN_PYMUPDF_EXCLUSIVE_VERSION):
        raise RuntimeError(
            f"Security block: PyMuPDF {pymupdf_ver or 'missing'} <= 1.27.0 (CVE-2026-3308)"
        )
    models_scan = _scan_models_dir(models_dir)
    if not models_scan["exists"] or models_scan["model_files_count"] == 0:
        raise RuntimeError(f"Security block: offline models_dir missing or empty: {models_dir}")
    if models_scan["pickle_files_count"] > 0:
        raise RuntimeError(
            f"Security block: forbidden pickle weights found in {models_dir} "
            f"({models_scan['pickle_files_count']})"
        )

    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import OcrMacOptions, PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from docling_core.types.doc import ContentLayer, ImageRefMode

    scanned_ratio = float(intake.get("scanned_ratio", 0.0) or 0.0)
    if ocr_mode == "on":
        use_ocr = True
    elif ocr_mode == "off":
        use_ocr = False
    else:
        use_ocr = scanned_ratio >= 0.15

    if use_ocr and not _check_ocrmac_available():
        raise RuntimeError(
            "OCR requested/required for scanned PDF, but Apple Vision `ocrmac` is unavailable "
            "(EasyOCR is strictly prohibited)."
        )

    ocr_options = (
        OcrMacOptions(lang=["vi-VT", "en-US"])
        if str(lang or "").strip().lower().startswith("vi")
        else OcrMacOptions()
    )

    pipeline_options = PdfPipelineOptions(
        artifacts_path=Path(models_dir),
        enable_remote_services=False,
        do_table_structure=True,
        generate_picture_images=True,
        generate_page_images=False,
        images_scale=float(image_scale),
        do_ocr=use_ocr,
        ocr_options=ocr_options,
    )

    converter = DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options),
        }
    )

    convert_kwargs: dict = {"raises_on_error": True}
    if page_range is not None:
        convert_kwargs["page_range"] = page_range

    with contextlib.redirect_stdout(io.StringIO()):
        conv_result = converter.convert(Path(working_pdf), **convert_kwargs)

    docling_doc = conv_result.document
    raw_html_path = Path(work_dir) / "raw_docling.html"
    artifacts_rel = Path("artifacts")

    save_sig = inspect.signature(docling_doc.save_as_html)
    save_kwargs: dict = {}
    if "artifacts_dir" in save_sig.parameters:
        save_kwargs["artifacts_dir"] = artifacts_rel
    if "image_mode" in save_sig.parameters:
        save_kwargs["image_mode"] = ImageRefMode.REFERENCED
    if "included_content_layers" in save_sig.parameters:
        layers = {ContentLayer.BODY}
        if hasattr(ContentLayer, "NOTES"):
            layers.add(ContentLayer.NOTES)
        save_kwargs["included_content_layers"] = layers
    if "split_page_view" in save_sig.parameters:
        save_kwargs["split_page_view"] = False
    if "html_lang" in save_sig.parameters:
        save_kwargs["html_lang"] = lang

    with contextlib.redirect_stdout(io.StringIO()):
        docling_doc.save_as_html(raw_html_path, **save_kwargs)

    docling_figures = len(getattr(docling_doc, "pictures", []) or [])
    docling_tables = len(getattr(docling_doc, "tables", []) or [])

    return {
        "raw_html_path": str(raw_html_path),
        "ocr_used": use_ocr,
        "docling_figures_detected": docling_figures,
        "docling_tables_detected": docling_tables,
    }


# ---------------------------------------------------------------------------
# Stage 3: Defense-in-Depth HTML Sanitization + Sandboxed Pandoc EPUB3
# ---------------------------------------------------------------------------
def _sniff_raster_mime(data: bytes) -> str | None:
    """Sniff safe raster image MIME type from magic bytes (blocks SVG/HTML/arbitrary files)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return None


def _resolve_safe_local_image(src: str, html_dir: str, work_dir: str) -> tuple[str, str] | None:
    """Resolve a local image strictly inside work_dir, verify raster magic bytes, return (rel_path, data_uri)."""
    clean = src.strip()
    if not clean:
        return None
    if "\\" in clean or re.match(r"^[a-zA-Z]:", clean):
        return None
    clean = clean.split("#", 1)[0].split("?", 1)[0].strip()
    if not clean:
        return None

    real_work = os.path.realpath(work_dir)
    candidates = []
    if os.path.isabs(clean):
        candidates.append(clean)
    else:
        candidates.append(os.path.join(html_dir, clean))
        candidates.append(os.path.join(work_dir, clean))

    for cand in candidates:
        real_cand = os.path.realpath(cand)
        try:
            common = os.path.commonpath([real_work, real_cand])
        except ValueError:
            continue
        if common != real_work:
            continue
        if not os.path.isfile(real_cand):
            continue
        size = os.path.getsize(real_cand)
        if size <= 0 or size > 50 * 1024 * 1024:
            continue
        raw = Path(real_cand).read_bytes()
        mime = _sniff_raster_mime(raw)
        if not mime:
            continue
        rel = os.path.relpath(real_cand, real_work).replace(os.sep, "/")
        # Optimize & rescue contrast for E-Ink BEFORE base64-inlining into HTML so `pandoc --sandbox`
        # never bloats multi-GB heap on 20-26 MP Docling figures (prevents swap thrashing & timeouts).
        try:
            from kit.heal_images import optimize_image_for_eink

            opt_raw, _opt_st = optimize_image_for_eink(raw, rel)
            opt_mime = _sniff_raster_mime(opt_raw)
            if opt_mime:
                raw = opt_raw
                mime = opt_mime
        except Exception:
            pass
        data_uri = f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
        return rel, data_uri
    return None


def _norm_heading_key(text: str) -> str:
    """Normalize heading/TOC text for deterministic matching."""
    norm = unicodedata.normalize("NFKC", text or "").lower()
    return re.sub(r"[^a-z0-9]+", " ", norm).strip()


def _unwrap_docling_page_divs(body) -> int:
    """Unwrap top-level Docling `<div class="page">` containers so Pandoc sees top-level headings."""
    from lxml import etree

    unwrapped = 0
    changed = True
    while changed:
        changed = False
        children = list(body)
        for child in children:
            if not isinstance(child.tag, str):
                continue
            tag = child.tag.split("}", 1)[-1].lower()
            if tag != "div":
                continue
            cls_tokens = set((child.get("class") or "").lower().split())
            has_heading = any(
                isinstance(el.tag, str)
                and el.tag.split("}", 1)[-1].lower() in ("h1", "h2", "h3", "h4", "h5", "h6")
                for el in child
            )
            if "page" not in cls_tokens and not (len(children) == 1 and has_heading):
                continue
            idx = body.index(child)
            lead_text = (child.text or "").strip()
            tail_text = child.tail or ""
            sub_children = list(child)
            if lead_text:
                p_el = etree.Element("p")
                p_el.text = lead_text
                body.insert(idx, p_el)
                idx += 1
            for sub in sub_children:
                child.remove(sub)
                body.insert(idx, sub)
                idx += 1
            if tail_text.strip():
                if idx > 0:
                    prev = body[idx - 1]
                    prev.tail = (prev.tail or "") + tail_text
                else:
                    body.text = (body.text or "") + tail_text
            body.remove(child)
            unwrapped += 1
            changed = True
            break
    return unwrapped


def _align_headings_to_pdf_toc(
    body,
    pdf_toc: list[list],
    page_count: int,
) -> dict:
    """Align flat Docling headings to the source PDF outline hierarchy when available."""
    heading_tags = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
    entries: list[tuple[int, str, int]] = []
    for item in pdf_toc or []:
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        lvl = int(item[0])
        raw_title = str(item[1] or "").strip()
        pg = int(item[2] or 0)
        if raw_title and lvl >= 1:
            entries.append((lvl, raw_title, pg))

    if len(entries) < 5:
        return {"applied": False, "matched": 0, "target": len(entries)}

    # Drop lone root book-title bookmark wrapper (e.g., L1: Book Title, L2: Parts, L3: Chapters)
    l1_count = sum(1 for lvl, _, _ in entries if lvl == 1)
    l2_count = sum(1 for lvl, _, _ in entries if lvl == 2)
    if l1_count == 1 and l2_count >= 3:
        entries = [(lvl - 1, ttl, pg) for lvl, ttl, pg in entries if lvl >= 2]

    min_lvl = min(lvl for lvl, _, _ in entries)
    if min_lvl > 1:
        entries = [(lvl - (min_lvl - 1), ttl, pg) for lvl, ttl, pg in entries]
    # Clamp TOC hierarchy depth to 1..4 so unmatched minor headings cleanly sit at h5 (or h4)
    entries = [(min(4, max(1, lvl)), ttl, pg) for lvl, ttl, pg in entries]

    # Collect headings and their cumulative character offsets in body
    headings: list[tuple[object, str, float]] = []
    total_chars = 0
    for el in body.iter():
        if not isinstance(el.tag, str):
            continue
        tag = el.tag.split("}", 1)[-1].lower()
        if tag in heading_tags:
            txt = " ".join("".join(el.itertext()).split()).strip()
            headings.append((el, _norm_heading_key(txt), float(total_chars)))
        if el.text:
            total_chars += len(el.text)
        if el.tail:
            total_chars += len(el.tail)

    if not headings:
        return {"applied": False, "matched": 0, "target": len(entries)}

    denom = float(max(1, total_chars))
    h_records = [(el, key, offset / denom) for el, key, offset in headings]

    prefix_re = re.compile(
        r"^(?P<prefix>chapter\s+\d+|part\s+[ivxlcdm\d]+|appendix\s+[a-z0-9]+|introduction|\d+)\s+(?P<rest>.+)$"
    )

    matches: list[tuple[int, int, str, str | None, int | None]] = []
    cursor = 0
    total_entries = len(entries)
    prev_valid_pg = 0

    for e_idx, (lvl, raw_title, pg) in enumerate(entries):
        nt = _norm_heading_key(raw_title)
        if not nt:
            continue
        m_pre = prefix_re.match(nt)
        nt_prefix = m_pre.group("prefix") if m_pre else None
        nt_suffix = m_pre.group("rest").strip() if m_pre else ""
        if len(nt_suffix) < 4:
            nt_suffix = ""

        has_trustworthy_pg = page_count > 0 and pg > 0 and pg >= prev_valid_pg
        if has_trustworthy_pg:
            prev_valid_pg = pg
            expected_frac = max(0.0, min(1.0, (pg - 1) / float(page_count)))
            max_dist = 0.35
        else:
            expected_frac = e_idx / float(max(1, total_entries))
            max_dist = 1.0

        best: tuple[float, int, str | None, int | None] | None = None
        for h_idx in range(cursor, len(h_records)):
            el, h_key, h_frac = h_records[h_idx]
            if not h_key:
                continue
            dist = abs(h_frac - expected_frac)
            if dist > max_dist:
                continue

            match_penalty: float | None = None
            suffix_prefix: str | None = None
            merge_next_idx: int | None = None

            if h_key == nt:
                match_penalty = 0.0
            elif nt_suffix and h_key == nt_suffix:
                match_penalty = 0.02
                suffix_prefix = nt_prefix
            else:
                # Check 2-line split heading (adjacent sibling heading in DOM)
                next_pair_key = ""
                if h_idx + 1 < len(h_records):
                    next_el, next_key, _ = h_records[h_idx + 1]
                    if el.getnext() is next_el and next_key:
                        next_pair_key = f"{h_key} {next_key}"
                if next_pair_key and (next_pair_key == nt or (nt_suffix and next_pair_key == nt_suffix)):
                    match_penalty = 0.03
                    suffix_prefix = nt_prefix if next_pair_key == nt_suffix else None
                    merge_next_idx = h_idx + 1
                elif len(h_key) >= 16 and (
                    nt.startswith(h_key + " ") or (nt_suffix and nt_suffix.startswith(h_key + " "))
                ):
                    match_penalty = 0.05
                    suffix_prefix = nt_prefix if (nt_suffix and nt_suffix.startswith(h_key + " ")) else None
                    # Also absorb immediate next sibling if it completes the split title
                    if h_idx + 1 < len(h_records):
                        next_el, next_key, _ = h_records[h_idx + 1]
                        target_str = nt_suffix if suffix_prefix else nt
                        if el.getnext() is next_el and next_key and target_str.endswith(next_key):
                            merge_next_idx = h_idx + 1

            if match_penalty is None:
                continue
            score = dist + match_penalty
            if best is None or score < best[0]:
                best = (score, h_idx, suffix_prefix, merge_next_idx)

        if best is not None:
            _score, chosen_idx, suffix_prefix, merge_next_idx = best
            matches.append((chosen_idx, lvl, raw_title, suffix_prefix, merge_next_idx))
            cursor = (merge_next_idx if merge_next_idx is not None else chosen_idx) + 1

    if len(matches) < max(3, int(len(entries) * 0.40)):
        return {"applied": False, "matched": len(matches), "target": len(entries)}

    max_lvl = max(lvl for _, lvl, _, _, _ in matches)
    demote_tag = f"h{min(6, max_lvl + 1)}"
    matched_indices = {
        h_idx: (lvl, raw_title, suffix_prefix, merge_next_idx)
        for h_idx, lvl, raw_title, suffix_prefix, merge_next_idx in matches
    }
    absorbed_next = {m_next for _, _, _, _, m_next in matches if m_next is not None}

    to_remove: list[object] = []
    for h_idx, (el, _h_key, _h_frac) in enumerate(h_records):
        if h_idx in absorbed_next:
            to_remove.append(el)
            continue
        info = matched_indices.get(h_idx)
        if info is None:
            el.tag = demote_tag
            continue
        lvl, raw_title, suffix_prefix, merge_next_idx = info
        el.tag = f"h{lvl}"
        should_set_full_title = merge_next_idx is not None
        if suffix_prefix:
            prev = el.getprevious()
            if prev is not None and isinstance(prev.tag, str):
                prev_key = _norm_heading_key(" ".join("".join(prev.itertext()).split()))
                if prev_key == suffix_prefix:
                    to_remove.append(prev)
            should_set_full_title = True
        if should_set_full_title:
            for sub in list(el):
                el.remove(sub)
            el.text = raw_title

    for orphan in to_remove:
        parent = orphan.getparent()
        if parent is not None:
            parent.remove(orphan)

    h1_cnt = sum(1 for _, lvl, _, _, _ in matches if lvl == 1)
    h2_cnt = sum(1 for _, lvl, _, _, _ in matches if lvl == 2)
    split_level = 2 if (h1_cnt >= 1 and h2_cnt >= 3) else 1
    toc_depth = min(4, max(2, max_lvl))

    return {
        "applied": True,
        "matched": len(matches),
        "target": len(entries),
        "max_level": max_lvl,
        "split_level": split_level,
        "toc_depth": toc_depth,
        "merged_prefix_orphans": len(to_remove),
    }


def _structure_flat_headings_heuristically(body) -> dict:
    """When a PDF has no bookmarks and Docling emits 60+ flat headings, infer Part/Chapter hierarchy."""
    heading_tags = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
    headings = [
        el
        for el in body.iter()
        if isinstance(el.tag, str) and el.tag.split("}", 1)[-1].lower() in heading_tags
    ]
    if len(headings) < 60:
        return {"applied": False}

    part_re = re.compile(r"(?i)^(?:part|phần)\s+(?:[ivxlcdm]+|\d+)\b")
    chap_re = re.compile(r"(?i)^(?:chapter|chương)\s+(?:[ivxlcdm]+|\d+)\b")
    bare_chap_re = re.compile(r"(?i)^(?:chapter|chương|part|phần)\s+(?:[ivxlcdm]+|\d+)[:.\s-]*$")
    matter_re = re.compile(
        r"(?i)^(?:introduction|preface|foreword|conclusion|epilogue|acknowledgements?|"
        r"about\s+the\s+authors?|contents\s+at\s+a\s+glance|table\s+of\s+contents|"
        r"appendix(?:\s+[a-z0-9]+)?(?:\s*[:.-].*)?|index|glossary|bibliography|"
        r"mục\s+lục|lời\s+giới\s+thiệu|lời\s+nói\s+đầu|lời\s+tựa|dẫn\s+nhập(?:\b.*)?|"
        r"mở\s+đầu|kết\s+luận|phụ\s+lục(?:\s+[a-z0-9]+)?(?:\s*[:.-].*)?|tài\s+liệu\s+tham\s+khảo)$"
    )
    callout_re = re.compile(
        r"(?i)^(?:in\s+this\s+chapter|tip|remember|warning|technical\s+stuff|sidebar|note|example)s?$"
    )

    major_indices: set[int] = set()
    for idx, el in enumerate(headings):
        txt = " ".join("".join(el.itertext()).split()).strip()
        if part_re.match(txt) or chap_re.match(txt) or matter_re.match(txt):
            major_indices.add(idx)

    struct_hits = sum(
        1
        for idx in major_indices
        if chap_re.match(" ".join("".join(headings[idx].itertext()).split()).strip())
        or part_re.match(" ".join("".join(headings[idx].itertext()).split()).strip())
    )
    if struct_hits < 3 and len(major_indices) < 4:
        return {"applied": False}

    to_remove: list[object] = []
    absorbed: set[int] = set()
    for idx, el in enumerate(headings):
        if idx in absorbed:
            continue
        txt = " ".join("".join(el.itertext()).split()).strip()
        if idx in major_indices:
            el.tag = "h1"
            if bare_chap_re.match(txt) and idx + 1 < len(headings):
                nxt = headings[idx + 1]
                nxt_txt = " ".join("".join(nxt.itertext()).split()).strip()
                if (
                    el.getnext() is nxt
                    and nxt_txt
                    and not callout_re.match(nxt_txt)
                    and (idx + 1) not in major_indices
                    and len(nxt_txt) <= 120
                ):
                    for sub in list(el):
                        el.remove(sub)
                    el.text = f"{txt.rstrip(':-. ')}: {nxt_txt}"
                    to_remove.append(nxt)
                    absorbed.add(idx + 1)
        elif callout_re.match(txt):
            el.tag = "h4"
        else:
            el.tag = "h2"

    for el in to_remove:
        parent = el.getparent()
        if parent is not None:
            parent.remove(el)

    return {
        "applied": True,
        "major_headings": len(major_indices),
        "merged_bare_chapters": len(to_remove),
        "split_level": 1,
        "toc_depth": 2,
    }


def _strip_running_headers_footers(body) -> int:
    """Remove repeated running headers/footers and bare page numbers that break reading flow."""
    bare_page_re = re.compile(
        r"(?i)^(?:[-–—•·|\s]*(?:trang|page|p\.)?\s*\d{1,4}\s*[-–—•·|]*)$"
    )
    digit_strip_re = re.compile(r"\b\d{1,4}\b")
    candidate_tags = frozenset({"p", "h2", "h3", "h4", "h5", "h6"})

    def _norm_running_key(text: str) -> str:
        t = digit_strip_re.sub("", text)
        t = re.sub(r"[\s|\-–—•·:.,/]+", " ", t).strip().lower()
        return t

    counts: Counter[str] = Counter()
    nodes: list[tuple[object, str, str]] = []
    for el in list(body):
        if not isinstance(el.tag, str):
            continue
        tag = el.tag.split("}", 1)[-1].lower()
        if tag not in candidate_tags:
            continue
        # Never touch blocks containing images, tables, or links
        if any(
            isinstance(sub.tag, str)
            and sub.tag.split("}", 1)[-1].lower() in ("img", "table", "figure", "a")
            for sub in el.iter()
            if sub is not el
        ):
            continue
        txt = " ".join("".join(el.itertext()).split()).strip()
        if not txt or len(txt) > 85:
            continue
        if bare_page_re.match(txt):
            nodes.append((el, txt, "__BARE_PAGE__"))
            continue
        key = _norm_running_key(txt)
        if 4 <= len(key) <= 75:
            counts[key] += 1
            nodes.append((el, txt, key))

    removed = 0
    for el, _txt, key in nodes:
        if key == "__BARE_PAGE__" or counts.get(key, 0) >= 3:
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
                removed += 1
    return removed


def _tag_footnotes(body) -> int:
    """Protect footnote blocks (<p> starting with [1]/(1)/* or explicit footnote markers) from prose merging."""
    fn_re = re.compile(
        r"^(?:\[\d{1,3}\]|\(\d{1,3}\)|\*+)\s+\S"
    )
    fn_prefix_re = re.compile(
        r"(?i)^(?:chú\s+thích|ghi\s+chú|footnote|note)\s*\d*\s*[:.]\s+\S"
    )
    tagged = 0
    for el in list(body):
        if not isinstance(el.tag, str):
            continue
        tag = el.tag.split("}", 1)[-1].lower()
        if tag != "p":
            continue
        txt = " ".join("".join(el.itertext()).split()).strip()
        if not txt or len(txt) > 500:
            continue
        if fn_re.match(txt) or fn_prefix_re.match(txt):
            el.tag = "div"
            el.set("class", "footnote")
            tagged += 1
    return tagged


def _rejoin_split_paragraphs(body) -> int:
    """Rejoin consecutive <p> siblings broken mid-sentence across PDF page boundaries."""
    block_tags = frozenset({"img", "table", "figure", "div", "ul", "ol", "pre", "blockquote"})
    terminal_re = re.compile(r"""(?:[.!?…:]["'”’)\]]*)$""")
    hyphen_break_re = re.compile(r"[A-Za-z]-$")
    list_lead_re = re.compile(r"^(?:[\u2022•▪▸–—-]|\d+[.)]|[a-z][.)])\s+")

    def _has_block_descendant(el) -> bool:
        for sub in el.iter():
            if sub is el or not isinstance(sub.tag, str):
                continue
            if sub.tag.split("}", 1)[-1].lower() in block_tags:
                return True
        return False

    rejoined = 0
    children = list(body)
    idx = 0
    while idx + 1 < len(children):
        prev = children[idx]
        curr = children[idx + 1]
        if (
            not isinstance(prev.tag, str)
            or not isinstance(curr.tag, str)
            or prev.tag.split("}", 1)[-1].lower() != "p"
            or curr.tag.split("}", 1)[-1].lower() != "p"
        ):
            idx += 1
            continue
        if _has_block_descendant(prev) or _has_block_descendant(curr):
            idx += 1
            continue

        prev_txt = " ".join("".join(prev.itertext()).split()).strip()
        curr_txt = " ".join("".join(curr.itertext()).split()).strip()
        if len(prev_txt) < 30 or len(curr_txt) < 10:
            idx += 1
            continue
        if (terminal_re.search(prev_txt) and not re.search(r"\((?:\.\.\.|…)\)\s*$", prev_txt)) or list_lead_re.match(curr_txt):
            idx += 1
            continue

        starts_lower = curr_txt[0].islower()
        comma_or_dash_cont = prev_txt.endswith((",", ";", "-", "—")) and curr_txt[0].isalpha()
        if not (starts_lower or comma_or_dash_cont):
            idx += 1
            continue

        # Merge curr cleanly into prev, preserving inline tags (<em>, <strong>, <a>, etc.)
        dehyphen = bool(hyphen_break_re.search(prev_txt)) and starts_lower
        sep = "" if dehyphen else " "

        if len(prev) == 0:
            base = (prev.text or "").rstrip()
            if dehyphen and base.endswith("-"):
                base = base[:-1]
            prev.text = base + sep + (curr.text or "").lstrip()
        else:
            last_child = prev[-1]
            tail = (last_child.tail or "").rstrip()
            if dehyphen and tail.endswith("-"):
                tail = tail[:-1]
            last_child.tail = tail + sep + (curr.text or "").lstrip()

        for sub in list(curr):
            curr.remove(sub)
            prev.append(sub)

        body.remove(curr)
        children.pop(idx + 1)
        rejoined += 1
        # Keep idx pointing at prev in case a sentence spanned 3 fragments

    return rejoined


def _sanitize_docling_html(
    raw_html_path: str,
    work_dir: str,
    title: str,
    lang: str = "en",
    pdf_toc: list[list] | None = None,
    page_count: int = 0,
) -> tuple[str, dict]:
    """Sanitize Docling HTML against XSS/SSRF/remote trackers/path escapes and normalize headings."""
    from lxml import etree, html as lxml_html
    from kit.security import safe_remove_element

    raw_bytes = Path(raw_html_path).read_bytes()
    parser = lxml_html.HTMLParser(remove_comments=True, recover=True, encoding="utf-8")
    root = lxml_html.fromstring(raw_bytes, parser=parser)

    body = root.find(".//body")
    if body is None:
        body = root

    stats = {
        "dangerous_tags_removed": 0,
        "event_attrs_removed": 0,
        "dangerous_uris_removed": 0,
        "remote_images_removed": 0,
        "broken_local_images_removed": 0,
        "page_wrappers_unwrapped": 0,
        "split_paragraphs_rejoined": 0,
        "headings_promoted": False,
        "toc_alignment_applied": False,
        "toc_aligned_headings": 0,
        "toc_target_entries": 0,
        "split_level": 1,
        "toc_depth": 3,
    }

    html_dir = os.path.dirname(os.path.abspath(raw_html_path))

    # 1. Remove dangerous tags and meta refresh
    for el in list(body.iter()):
        if not isinstance(el.tag, str):
            continue
        tag = el.tag.split("}", 1)[-1].lower()
        if tag in DANGEROUS_HTML_TAGS:
            safe_remove_element(el)
            stats["dangerous_tags_removed"] += 1
            continue
        if tag == "meta" and (el.get("http-equiv") or "").strip().lower() == "refresh":
            safe_remove_element(el)
            stats["dangerous_tags_removed"] += 1
            continue

    # 2. Sanitize attributes, URIs, and remote/unsafe images
    for el in list(body.iter()):
        if not isinstance(el.tag, str):
            continue
        tag = el.tag.split("}", 1)[-1].lower()
        removed_el = False

        for attr_name in list(el.attrib.keys()):
            attr_low = attr_name.split("}", 1)[-1].lower()
            if attr_low.startswith("on"):
                del el.attrib[attr_name]
                stats["event_attrs_removed"] += 1
                continue
            if attr_low in ("srcset",):
                del el.attrib[attr_name]
                continue
            if attr_low in ("href", "src", "action", "poster", "data"):
                val = (el.get(attr_name) or "").strip()
                val_low = val.lower()
                if any(val_low.startswith(p) for p in DANGEROUS_URI_PREFIXES):
                    del el.attrib[attr_name]
                    stats["dangerous_uris_removed"] += 1
                    if tag in ("img", "source", "audio", "video"):
                        safe_remove_element(el)
                        removed_el = True
                        break
                    continue

                if tag in ("img", "source", "audio", "video") and attr_low == "src":
                    if (
                        val_low.startswith("http://")
                        or val_low.startswith("https://")
                        or val_low.startswith("//")
                    ):
                        safe_remove_element(el)
                        stats["remote_images_removed"] += 1
                        removed_el = True
                        break
                    if val_low.startswith("data:"):
                        if not any(val_low.startswith(p) for p in SAFE_DATA_IMAGE_PREFIXES):
                            safe_remove_element(el)
                            stats["dangerous_uris_removed"] += 1
                            removed_el = True
                            break
                        continue
                    resolved = _resolve_safe_local_image(val, html_dir, work_dir)
                    if not resolved:
                        safe_remove_element(el)
                        stats["broken_local_images_removed"] += 1
                        removed_el = True
                        break
                    _safe_rel, data_uri = resolved
                    # Encode validated local raster images as data URIs so `pandoc --sandbox`
                    # unpacks them cleanly into binary EPUB/media/fileN.* with zero disk I/O.
                    el.set(attr_name, data_uri)
        if removed_el:
            continue

    # 2b. Unwrap Docling's top-level `<div class="page">` wrapper so Pandoc sees real chapter headings
    stats["page_wrappers_unwrapped"] = _unwrap_docling_page_divs(body)

    # 2b-ii. Strip repeated running headers/footers & bare page numbers before rejoining sentences
    stats["running_headers_footers_stripped"] = _strip_running_headers_footers(body)

    # 2b-iii. Protect footnote blocks so they stay visually distinct and never merge into body prose
    stats["footnotes_preserved"] = _tag_footnotes(body)

    # 2c. Rejoin paragraphs broken mid-sentence across PDF page boundaries
    stats["split_paragraphs_rejoined"] = _rejoin_split_paragraphs(body)

    # 3. Align headings to source PDF outline when available; otherwise promote h2..h6 if no h1 exists
    toc_align = _align_headings_to_pdf_toc(body, pdf_toc or [], page_count=page_count)
    if toc_align.get("applied"):
        stats["toc_alignment_applied"] = True
        stats["toc_aligned_headings"] = int(toc_align.get("matched", 0))
        stats["toc_target_entries"] = int(toc_align.get("target", 0))
        stats["split_level"] = int(toc_align.get("split_level", 1))
        stats["toc_depth"] = int(toc_align.get("toc_depth", 3))
    else:
        heur = _structure_flat_headings_heuristically(body)
        if heur.get("applied"):
            stats["headings_promoted"] = True
            stats["split_level"] = int(heur.get("split_level", 1))
            stats["toc_depth"] = int(heur.get("toc_depth", 2))
            stats["heuristic_major_headings"] = int(heur.get("major_headings", 0))
        else:
            h_counts = Counter(
                el.tag.split("}", 1)[-1].lower()
                for el in body.iter()
                if isinstance(el.tag, str)
                and el.tag.split("}", 1)[-1].lower() in ("h1", "h2", "h3", "h4", "h5", "h6")
            )
            if h_counts["h1"] == 0 and h_counts["h2"] > 0:
                promote_map = {"h2": "h1", "h3": "h2", "h4": "h3", "h5": "h4", "h6": "h5"}
                for el in body.iter():
                    if isinstance(el.tag, str):
                        t = el.tag.split("}", 1)[-1].lower()
                        if t in promote_map:
                            el.tag = promote_map[t]
                stats["headings_promoted"] = True

    # 4. Normalize text nodes to Unicode NFC
    for el in body.iter():
        if el.text:
            el.text = unicodedata.normalize("NFC", el.text)
        if el.tail:
            el.tail = unicodedata.normalize("NFC", el.tail)

    html_figures = sum(
        1
        for el in body.iter()
        if isinstance(el.tag, str) and el.tag.split("}", 1)[-1].lower() == "img"
    )
    html_tables = sum(
        1
        for el in body.iter()
        if isinstance(el.tag, str) and el.tag.split("}", 1)[-1].lower() == "table"
    )
    stats["html_figures"] = html_figures
    stats["html_tables"] = html_tables

    body_inner = "".join(
        etree.tostring(child, method="html", encoding="unicode") for child in body
    )
    if body.text and body.text.strip():
        body_inner = f"<p>{html_mod.escape(body.text.strip())}</p>\n{body_inner}"

    safe_doc = (
        "<!DOCTYPE html>\n"
        f'<html lang="{html_mod.escape(lang, quote=True)}">\n'
        "<head>\n"
        '<meta charset="utf-8"/>\n'
        f"<title>{html_mod.escape(title)}</title>\n"
        "</head>\n"
        "<body>\n"
        f"{body_inner}\n"
        "</body>\n"
        "</html>\n"
    )

    sanitized_path = os.path.join(work_dir, "sanitized.html")
    Path(sanitized_path).write_text(safe_doc, encoding="utf-8")
    return sanitized_path, stats


def _finalize_sandbox_epub(
    src_epub: str,
    dest_epub: str,
    css_text: str,
    cover_path: str | None,
    title: str,
    lang: str,
) -> None:
    """Inject clean e-ink CSS and optional Page-1 cover into the sandboxed Pandoc EPUB3."""
    from lxml import etree
    from kit.security import parse_xml_safe, validate_zip_members

    opf_ns = "http://www.idpf.org/2007/opf"
    cover_bytes: bytes | None = None
    if cover_path and os.path.isfile(cover_path):
        raw_cover = Path(cover_path).read_bytes()
        if _sniff_raster_mime(raw_cover) == "image/png":
            cover_bytes = raw_cover

    tmp_final = src_epub + ".final.epub"
    with zipfile.ZipFile(src_epub, "r") as zin:
        validate_zip_members(zin)
        namelist = zin.namelist()
        opf_name = next((n for n in namelist if n.lower().endswith(".opf")), None)
        css_names = [n for n in namelist if n.lower().endswith(".css")]

        updated_files: dict[str, bytes] = {}
        extra_files: dict[str, bytes] = {}

        # Replace Pandoc's default stylesheet with our clean e-ink CSS
        css_bytes = css_text.encode("utf-8")
        for cname in css_names:
            updated_files[cname] = css_bytes

        # Inject Page-1 cover image & cover.xhtml into OPF when present
        if cover_bytes and opf_name:
            opf_dir = posixpath.dirname(opf_name)
            cover_img_rel = "media/cover.png"
            cover_xhtml_rel = "text/cover.xhtml"
            cover_img_zip = posixpath.join(opf_dir, cover_img_rel) if opf_dir else cover_img_rel
            cover_xhtml_zip = posixpath.join(opf_dir, cover_xhtml_rel) if opf_dir else cover_xhtml_rel

            css_href_from_text = "../styles/stylesheet1.css"
            if css_names:
                rel_css = posixpath.relpath(css_names[0], posixpath.dirname(cover_xhtml_zip))
                css_href_from_text = rel_css

            cover_xhtml = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<!DOCTYPE html>\n'
                '<html xmlns="http://www.w3.org/1999/xhtml" '
                'xmlns:epub="http://www.idpf.org/2007/ops" '
                f'lang="{html_mod.escape(lang, quote=True)}" '
                f'xml:lang="{html_mod.escape(lang, quote=True)}">\n'
                "<head>\n"
                '  <meta charset="utf-8" />\n'
                f"  <title>{html_mod.escape(title)}</title>\n"
                f'  <link rel="stylesheet" type="text/css" href="{html_mod.escape(css_href_from_text, quote=True)}" />\n'
                "</head>\n"
                '<body epub:type="cover">\n'
                '  <figure class="cover-figure" style="margin:0;text-align:center;">\n'
                '    <img src="../media/cover.png" alt="Cover" style="max-width:100%;max-height:95vh;height:auto;" />\n'
                "  </figure>\n"
                "</body>\n"
                "</html>\n"
            )
            extra_files[cover_img_zip] = cover_bytes
            extra_files[cover_xhtml_zip] = cover_xhtml.encode("utf-8")

            opf_root = parse_xml_safe(zin.read(opf_name))
            metadata_el = opf_root.find(f"{{{opf_ns}}}metadata")
            manifest_el = opf_root.find(f"{{{opf_ns}}}manifest")
            spine_el = opf_root.find(f"{{{opf_ns}}}spine")
            guide_el = opf_root.find(f"{{{opf_ns}}}guide")

            if metadata_el is not None:
                meta_cover = etree.SubElement(metadata_el, f"{{{opf_ns}}}meta")
                meta_cover.set("name", "cover")
                meta_cover.set("content", "cover_image_png")

            if manifest_el is not None:
                img_item = etree.SubElement(manifest_el, f"{{{opf_ns}}}item")
                img_item.set("id", "cover_image_png")
                img_item.set("href", cover_img_rel)
                img_item.set("media-type", "image/png")
                img_item.set("properties", "cover-image")

                xhtml_item = etree.SubElement(manifest_el, f"{{{opf_ns}}}item")
                xhtml_item.set("id", "cover_xhtml")
                xhtml_item.set("href", cover_xhtml_rel)
                xhtml_item.set("media-type", "application/xhtml+xml")

            if spine_el is not None:
                itemref = etree.Element(f"{{{opf_ns}}}itemref")
                itemref.set("idref", "cover_xhtml")
                itemref.set("linear", "yes")
                spine_el.insert(0, itemref)

            if guide_el is None:
                guide_el = etree.SubElement(opf_root, f"{{{opf_ns}}}guide")
            ref_el = etree.SubElement(guide_el, f"{{{opf_ns}}}reference")
            ref_el.set("type", "cover")
            ref_el.set("title", "Cover")
            ref_el.set("href", cover_xhtml_rel)

            updated_files[opf_name] = etree.tostring(
                opf_root, encoding="utf-8", xml_declaration=True, pretty_print=True
            )

        with zipfile.ZipFile(tmp_final, "w", zipfile.ZIP_DEFLATED) as zout:
            # EPUB3 OCF requirement: `mimetype` must be first and stored uncompressed
            if "mimetype" in namelist:
                zout.writestr(
                    "mimetype",
                    zin.read("mimetype"),
                    compress_type=zipfile.ZIP_STORED,
                )
            for item in zin.infolist():
                if item.filename == "mimetype":
                    continue
                if item.filename in updated_files:
                    zout.writestr(item.filename, updated_files[item.filename])
                else:
                    zout.writestr(item.filename, zin.read(item.filename))
            for fname, payload in extra_files.items():
                if fname not in namelist:
                    zout.writestr(fname, payload)

    out_dir = os.path.dirname(os.path.abspath(dest_epub))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    shutil.copy2(tmp_final, dest_epub)


def stage3_sanitize_and_pandoc(
    raw_html_path: str,
    work_dir: str,
    output_epub: str,
    title: str,
    author: str,
    lang: str = "en",
    cover_path: str | None = None,
    pdf_toc: list[list] | None = None,
    page_count: int = 0,
) -> dict:
    """Sanitize Docling HTML and assemble EPUB3 strictly via `pandoc --sandbox`."""
    pandoc_path = _find_pandoc()
    if not pandoc_path:
        raise RuntimeError("pandoc binary not found")
    _, sandbox_ok = _check_pandoc_sandbox(pandoc_path)
    if not sandbox_ok:
        raise RuntimeError(f"pandoc at {pandoc_path} does not support --sandbox")

    sanitized_html_path, san_stats = _sanitize_docling_html(
        raw_html_path=raw_html_path,
        work_dir=work_dir,
        title=title,
        lang=lang,
        pdf_toc=pdf_toc,
        page_count=page_count,
    )

    tmp_epub_name = "assembled.epub"
    tmp_epub = os.path.join(work_dir, tmp_epub_name)
    sanitized_name = os.path.basename(sanitized_html_path)
    split_level = int(san_stats.get("split_level", 1))
    toc_depth = int(san_stats.get("toc_depth", 3))

    # Invoke Pandoc strictly under `--sandbox` (PandocPure: zero network, zero disk resource reads).
    # Validated local figures were converted to raster data URIs so Pandoc extracts them cleanly
    # into EPUB/media/fileN.*; clean e-ink CSS and Page-1 cover are then injected into the EPUB3 zip.
    cmd = [
        pandoc_path,
        "--sandbox",
        "--from=html",
        "--to=epub3",
        "--toc",
        f"--toc-depth={toc_depth}",
        f"--split-level={split_level}",
        f"--resource-path={work_dir}",
        f"--metadata=title:{title}",
        f"--metadata=author:{author}",
        f"--metadata=lang:{lang}",
        "-o",
        tmp_epub_name,
        sanitized_name,
    ]

    proc = subprocess.run(
        cmd,
        cwd=work_dir,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=_build_clean_subprocess_env(),
        timeout=600,
        check=False,
    )
    if proc.returncode != 0 or not os.path.isfile(tmp_epub):
        err_msg = proc.stderr.decode("utf-8", errors="ignore").strip()[-400:]
        raise RuntimeError(f"pandoc --sandbox failed (rc={proc.returncode}): {err_msg}")

    out_abs = os.path.abspath(output_epub)
    _finalize_sandbox_epub(
        src_epub=tmp_epub,
        dest_epub=out_abs,
        css_text=EINK_BASE_CSS,
        cover_path=cover_path,
        title=title,
        lang=lang,
    )

    return {
        "sanitization": san_stats,
        "pandoc_path": pandoc_path,
        "output_epub": out_abs,
    }


# ---------------------------------------------------------------------------
# Stage 4: Post-Build Structural & Security Validation
# ---------------------------------------------------------------------------
def stage4_validate_epub(output_epub: str) -> dict:
    """Validate EPUB zip integrity, XXE-safe XML, zero active threats, and TOC/anchors."""
    from kit.fix_toc import EPUB_TYPE_ATTR, NCX_NS, inspect_and_repair_toc
    from kit.security import (
        DANGEROUS_TAGS,
        DANGEROUS_URI_PREFIXES as SEC_DANGEROUS_URI_PREFIXES,
        XLINK_HREF,
        localname,
        parse_xml_safe,
        validate_zip_members,
    )

    xml_valid = True
    xml_files_checked = 0
    active_threats = 0
    epub_tables = 0
    epub_figures = 0
    nav_toc_entries = 0
    ncx_toc_entries = 0
    errors: list[str] = []

    size_bytes = os.path.getsize(output_epub) if os.path.isfile(output_epub) else 0
    if size_bytes == 0:
        return {
            "size_bytes": 0,
            "xml_valid": False,
            "xml_files_checked": 0,
            "active_threats_found": 0,
            "epub_figures": 0,
            "epub_tables": 0,
            "toc_entries": 0,
            "toc_passed": False,
            "errors": ["output EPUB missing or 0 bytes"],
        }

    try:
        with zipfile.ZipFile(output_epub, "r") as zf:
            validate_zip_members(zf)
            for name in sorted(zf.namelist()):
                low = name.lower()
                if not low.endswith((".xhtml", ".html", ".htm", ".opf", ".ncx", ".xml")):
                    continue
                try:
                    root = parse_xml_safe(zf.read(name))
                    xml_files_checked += 1
                except Exception as exc:
                    xml_valid = False
                    errors.append(f"XML parse error in {name}: {type(exc).__name__}")
                    continue

                if low.endswith(".ncx"):
                    ncx_toc_entries += len(root.findall(f".//{{{NCX_NS}}}navPoint"))
                    continue

                if low.endswith((".xhtml", ".html", ".htm")):
                    bname = posixpath.basename(low)
                    is_aux = bname in ("nav.xhtml", "cover.xhtml", "title_page.xhtml")
                    for el in root.iter():
                        if not isinstance(el.tag, str):
                            continue
                        tag = localname(el).lower()
                        if tag in DANGEROUS_TAGS:
                            active_threats += 1
                        if tag == "meta" and (el.get("http-equiv") or "").strip().lower() == "refresh":
                            active_threats += 1
                        for attr_name in el.attrib:
                            al = attr_name.split("}", 1)[-1].lower()
                            if al.startswith("on"):
                                active_threats += 1
                            elif attr_name in ("href", "src", XLINK_HREF):
                                val_l = (el.get(attr_name) or "").strip().lower()
                                if any(val_l.startswith(p) for p in SEC_DANGEROUS_URI_PREFIXES):
                                    active_threats += 1
                                elif tag == "img" and attr_name == "src" and (
                                    val_l.startswith("http://") or val_l.startswith("https://")
                                ):
                                    active_threats += 1

                        if not is_aux:
                            if tag == "table":
                                epub_tables += 1
                            elif tag == "img":
                                epub_figures += 1

                        if tag == "nav":
                            etype = (el.get(EPUB_TYPE_ATTR) or el.get("type") or "").lower()
                            if "toc" in etype or el.get("role") == "doc-toc":
                                nav_toc_entries += sum(
                                    1
                                    for a in el.iter()
                                    if isinstance(a.tag, str)
                                    and localname(a).lower() == "a"
                                    and a.get("href")
                                )
    except Exception as exc:
        xml_valid = False
        errors.append(f"EPUB zip validation error: {exc}")

    toc_passed = False
    toc_summary: dict = {}
    if xml_valid:
        try:
            toc_res = inspect_and_repair_toc(output_epub, repair_broken_anchors=False)
            toc_passed = bool(toc_res.get("passed", False))
            toc_summary = {
                "ncx_files": toc_res.get("ncx_files", 0),
                "broken_ncx_count": len(toc_res.get("broken_ncx", [])),
                "broken_html_links_count": len(toc_res.get("broken_html_links", [])),
                "passed": toc_passed,
            }
            if not toc_passed:
                errors.append(
                    f"TOC validation failed (broken_ncx={toc_summary['broken_ncx_count']}, "
                    f"broken_html_links={toc_summary['broken_html_links_count']})"
                )
        except Exception as exc:
            errors.append(f"TOC check exception: {type(exc).__name__}: {exc}")

    if active_threats > 0:
        errors.append(f"active threats found in output EPUB: {active_threats}")

    return {
        "size_bytes": size_bytes,
        "xml_valid": xml_valid,
        "xml_files_checked": xml_files_checked,
        "active_threats_found": active_threats,
        "epub_figures": epub_figures,
        "epub_tables": epub_tables,
        "toc_entries": max(nav_toc_entries, ncx_toc_entries),
        "toc_passed": toc_passed,
        "toc_summary": toc_summary,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# End-to-End Pipeline Orchestrator
# ---------------------------------------------------------------------------
def convert_pdf_to_epub(
    pdf_path: str,
    output_epub: str,
    *,
    title: str | None = None,
    author: str | None = None,
    lang: str = "en",
    page_range: tuple[int, int] | None = None,
    image_scale: float = 2.0,
    strip_watermarks: str = "auto",
    ocr_mode: str = "auto",
    extract_cover: bool = True,
    models_dir: str = DEFAULT_MODELS_DIR,
    venv_python: str = DEFAULT_VENV_PYTHON,
) -> dict:
    """Convert PDF to clean EPUB3 through all 4 hardened offline stages."""
    _enforce_offline_env()

    pdf_abs = os.path.abspath(pdf_path)
    out_abs = os.path.abspath(output_epub)
    if not os.path.isfile(pdf_abs):
        raise FileNotFoundError(f"PDF not found: {pdf_abs}")

    if (
        not _is_running_in_venv(venv_python)
        and os.environ.get("EBOOK_VN_DOCLING_DELEGATED") != "1"
    ):
        if not os.path.isfile(venv_python):
            raise RuntimeError(f"Isolated docling-venv Python not found: {venv_python}")
        cli_args = [
            pdf_abs,
            "--output",
            out_abs,
            "--lang",
            lang,
            "--image-scale",
            str(image_scale),
            "--strip-watermarks",
            strip_watermarks,
            "--models-dir",
            models_dir,
            "--venv-python",
            venv_python,
            "--json",
        ]
        if title:
            cli_args.extend(["--title", title])
        if author:
            cli_args.extend(["--author", author])
        if page_range is not None:
            cli_args.extend(["--page-range", f"{page_range[0]}-{page_range[1]}"])
        if ocr_mode == "on":
            cli_args.append("--ocr")
        elif ocr_mode == "off":
            cli_args.append("--no-ocr")
        if not extract_cover:
            cli_args.append("--no-extract-cover")
        return _delegate_json_call(cli_args, venv_python=venv_python, timeout=3600)

    stem_title = Path(pdf_abs).stem.replace("_", " ").strip() or "Untitled Book"

    with tempfile.TemporaryDirectory(prefix="docling_epub_") as work_dir:
        # Stage 1: Intake + surgical watermark clean + cover
        s1 = stage1_intake_and_clean(
            pdf_path=pdf_abs,
            work_dir=work_dir,
            strip_watermarks=strip_watermarks,
            extract_cover=extract_cover,
            page_range=page_range,
        )

        final_title = _sanitize_metadata_value(
            title or s1["pdf_meta"].get("title"), stem_title
        )
        final_author = _sanitize_metadata_value(
            author or s1["pdf_meta"].get("author"), "Unknown Author"
        )
        final_lang = _sanitize_metadata_value(lang, "en")

        # Stage 2: Offline IBM Docling extraction
        effective_page_range = (
            None
            if s1.get("scan_enhance", {}).get("sterile_pixel_rebuild")
            else page_range
        )
        s2 = stage2_docling_extract(
            working_pdf=s1["working_pdf"],
            work_dir=work_dir,
            models_dir=models_dir,
            intake=s1["intake"],
            lang=final_lang,
            image_scale=image_scale,
            ocr_mode=ocr_mode,
            page_range=effective_page_range,
        )

        # Stage 3: Defense-in-depth HTML sanitization + Pandoc --sandbox EPUB3
        s3 = stage3_sanitize_and_pandoc(
            raw_html_path=s2["raw_html_path"],
            work_dir=work_dir,
            output_epub=out_abs,
            title=final_title,
            author=final_author,
            lang=final_lang,
            cover_path=s1["cover_path"],
            pdf_toc=s1.get("pdf_toc"),
            page_count=s1["page_count"],
        )

    # Stage 4: Post-build structural & security validation
    s4 = stage4_validate_epub(s3["output_epub"])

    passed = (
        s4["size_bytes"] > 0
        and s4["xml_valid"]
        and s4["active_threats_found"] == 0
        and s4["toc_passed"]
        and len(s4["errors"]) == 0
    )

    return {
        "pdf": pdf_abs,
        "output_epub": s3["output_epub"],
        "size_bytes": s4["size_bytes"],
        "page_count": s1["page_count"],
        "page_range": list(page_range) if page_range is not None else None,
        "intake_verdict": s1["intake"].get("verdict"),
        "watermarks_redacted": s1["watermarks_redacted"],
        "watermark_pages_cleaned": s1["watermark_pages_cleaned"],
        "scan_enhance": s1.get("scan_enhance"),
        "cover_extracted": bool(s1["cover_path"]),
        "ocr_used": s2["ocr_used"],
        "figures_extracted": s4["epub_figures"],
        "tables_extracted": s4["epub_tables"],
        "docling_figures_detected": s2["docling_figures_detected"],
        "docling_tables_detected": s2["docling_tables_detected"],
        "sanitization": s3["sanitization"],
        "toc_entries": s4["toc_entries"],
        "xml_valid": s4["xml_valid"],
        "xml_files_checked": s4["xml_files_checked"],
        "active_threats_found": s4["active_threats_found"],
        "toc_passed": s4["toc_passed"],
        "toc_summary": s4.get("toc_summary", {}),
        "errors": s4["errors"],
        "passed": passed,
    }


def _extract_flag_value(argv: list[str], flag: str, default: str) -> str:
    for idx, tok in enumerate(argv):
        if tok == flag and idx + 1 < len(argv):
            return argv[idx + 1]
        if tok.startswith(flag + "="):
            return tok.split("=", 1)[1]
    return default


def _maybe_delegate_cli(argv: list[str]) -> int | None:
    """If invoked outside docling-venv (e.g., calibre-debug), cleanly delegate via subprocess."""
    if os.environ.get("EBOOK_VN_DOCLING_DELEGATED") == "1":
        return None
    venv_python = _extract_flag_value(argv, "--venv-python", DEFAULT_VENV_PYTHON)
    if _is_running_in_venv(venv_python):
        return None
    if not (os.path.isfile(venv_python) and os.access(venv_python, os.X_OK)):
        return None
    proc = subprocess.run(
        [venv_python, os.path.abspath(__file__), *argv],
        env=_build_clean_subprocess_env(),
        check=False,
    )
    return proc.returncode


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Hardened 100% offline PDF-to-Clean-EPUB3 converter (PyMuPDF + IBM Docling + Pandoc --sandbox)."
    )
    parser.add_argument(
        "pdf_path",
        nargs="?",
        help="Path to source PDF file (required unless --check-env is specified).",
    )
    parser.add_argument(
        "--check-env",
        action="store_true",
        help="Run offline security readiness check (venv, zero-pickle models, CVE guards, ocrmac, pandoc --sandbox).",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="Destination path for the clean EPUB3 file.",
    )
    parser.add_argument("--title", help="Override EPUB title metadata.")
    parser.add_argument("--author", help="Override EPUB author metadata.")
    parser.add_argument("--lang", default="en", help="EPUB language tag (default: en).")
    parser.add_argument(
        "--page-range",
        help="Optional 1-based inclusive page range (e.g. '1-5') for fast test/partial conversion.",
    )
    parser.add_argument(
        "--image-scale",
        type=float,
        default=2.0,
        help="Docling figure render scale multiplier (default: 2.0).",
    )
    parser.add_argument(
        "--strip-watermarks",
        choices=("auto", "on", "off"),
        default="auto",
        help="Surgical watermark pre-clean mode (default: auto).",
    )
    ocr_group = parser.add_mutually_exclusive_group()
    ocr_group.add_argument(
        "--ocr",
        action="store_true",
        help="Force Apple Vision OCR (OcrMacOptions) on.",
    )
    ocr_group.add_argument(
        "--no-ocr",
        action="store_true",
        help="Force OCR off even if scanned_ratio >= 0.15.",
    )
    parser.add_argument(
        "--extract-cover",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Render Page 1 as cover.png for EPUB cover (default: True).",
    )
    parser.add_argument(
        "--models-dir",
        default=DEFAULT_MODELS_DIR,
        help=f"Local offline Docling models directory (default: {DEFAULT_MODELS_DIR}).",
    )
    parser.add_argument(
        "--venv-python",
        default=DEFAULT_VENV_PYTHON,
        help=f"Isolated docling-venv Python binary (default: {DEFAULT_VENV_PYTHON}).",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON report.")
    return parser


def main(argv: list[str] | None = None) -> None:
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    # Auto-delegate cleanly to workspace/docling-venv/bin/python when invoked from calibre-debug or system python
    delegated_rc = _maybe_delegate_cli(raw_argv)
    if delegated_rc is not None:
        sys.exit(delegated_rc)

    _enforce_offline_env()
    parser = build_arg_parser()
    args = parser.parse_args(raw_argv)

    if args.check_env:
        res = check_docling_env(
            venv_python=args.venv_python,
            models_dir=args.models_dir,
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            status = "DOCLING_ENV_READY" if res["ready"] else "DOCLING_ENV_NOT_READY"
            print(f"{status}:", json.dumps(res, ensure_ascii=False))
        sys.exit(0 if res["ready"] else 1)

    if not args.pdf_path:
        parser.error("pdf_path is required unless --check-env is passed.")

    page_range = parse_page_range(args.page_range)
    output_epub = args.output
    if not output_epub:
        pdf_p = Path(args.pdf_path).resolve()
        output_epub = str(pdf_p.with_name(f"{pdf_p.stem}_Docling_Clean.epub"))

    ocr_mode = "on" if args.ocr else ("off" if args.no_ocr else "auto")

    try:
        report = convert_pdf_to_epub(
            pdf_path=args.pdf_path,
            output_epub=output_epub,
            title=args.title,
            author=args.author,
            lang=args.lang,
            page_range=page_range,
            image_scale=args.image_scale,
            strip_watermarks=args.strip_watermarks,
            ocr_mode=ocr_mode,
            extract_cover=args.extract_cover,
            models_dir=args.models_dir,
            venv_python=args.venv_python,
        )
    except Exception as exc:
        err_report = {
            "pdf": os.path.abspath(args.pdf_path),
            "output_epub": os.path.abspath(output_epub),
            "passed": False,
            "errors": [f"{type(exc).__name__}: {exc}"],
        }
        if args.json:
            print(json.dumps(err_report, ensure_ascii=False, indent=2))
        else:
            print("DOCLING_EPUB_ERROR:", json.dumps(err_report, ensure_ascii=False))
        sys.exit(1)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        status = "DOCLING_EPUB_PASSED" if report["passed"] else "DOCLING_EPUB_FAILED"
        print(f"{status}:", json.dumps(report, ensure_ascii=False))
    sys.exit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
