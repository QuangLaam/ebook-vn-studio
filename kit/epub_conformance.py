"""W3C EPUBCheck runner and offline Blitz/Readium/Accessibility conformance checks (100% offline)."""

from __future__ import annotations

import json
import os
import posixpath
import re
import shutil
import subprocess
import tempfile
import zipfile

from kit.css_foundation import (
    FOUNDATION_CSS_FILENAME,
    HAS_CSS_PARSER,
    HEADING_OR_SPECIAL_RE,
    PROSE_FONT_LOCK_RE,
    css_parser,
    find_opf_path,
    is_crushing_prose_line_height,
    is_dark_neutral_color,
    is_fixed_prose_font_size,
    is_light_neutral_color,
    resolve_foundation_css_path,
)
from kit.security import XHTML_NS, localname, parse_xml_safe, validate_zip_members

# Calibre's Ebook Translator / legacy converters often emit `version="2.0"` OPF headers on books that
# contain valid EPUB3/HTML5/ARIA markup (`lang`, `dir`, `aria-*`, `role`, `epub:type`, `<figure>`,
# `<section>`, bare inline children inside `<blockquote>`).
# On EPUB 2.x containers, separate XHTML 1.1 DTD schema mismatches (`RSC-005`) into
# `epub2_dtd_advisory_errors` so real packaging (`PKG-*`), CSS (`CSS-*`), manifest (`OPF-*`),
# navigation (`NCX-*`), missing-file/broken-link (`RSC-001`/`007`/`012`), and XML (`RSC-016`)
# errors always hard-block without false rollbacks on EPUB3-downgraded-to-EPUB2 retail books.
EPUB2_DTD_NONBLOCKING_IDS = frozenset({"RSC-005"})


def find_epubcheck_binary() -> str | None:
    """Locate official W3C EPUBCheck binary on the local machine."""
    candidates = [
        shutil.which("epubcheck"),
        "/opt/homebrew/bin/epubcheck",
        "/usr/local/bin/epubcheck",
    ]
    for path in candidates:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def _clean_subproc_env() -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PYTHON", "CALIBRE", "DYLD_", "QT_"))
    }
    cur_path = env.get("PATH", "")
    for extra in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"):
        if extra not in cur_path.split(":"):
            cur_path = f"{extra}:{cur_path}" if cur_path else extra
    env["PATH"] = cur_path
    return env


def run_epubcheck(
    epub_path: str,
    timeout_s: int = 90,
    ignore_epub2_translator_attrs: bool = True,
) -> dict:
    """Run official W3C EPUBCheck CLI offline and parse structured JSON results."""
    binary = find_epubcheck_binary()
    if not binary:
        return {
            "available": False,
            "binary": None,
            "version": None,
            "ok": True,
            "status": "SKIPPED_NO_BINARY",
            "epub_version": None,
            "fatal": 0,
            "errors": 0,
            "actionable_errors": 0,
            "epub2_translator_attr_errors": 0,
            "warnings": 0,
            "usage": 0,
            "error_samples": [],
            "warning_samples": [],
        }

    fd, json_out = tempfile.mkstemp(prefix="epubcheck_", suffix=".json")
    os.close(fd)
    try:
        proc = subprocess.run(
            [binary, "--json", json_out, epub_path],
            env=_clean_subproc_env(),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        if not os.path.exists(json_out) or os.path.getsize(json_out) == 0:
            return {
                "available": True,
                "binary": binary,
                "version": None,
                "ok": False,
                "status": "RUNNER_ERROR",
                "epub_version": None,
                "fatal": 1,
                "errors": 0,
                "actionable_errors": 1,
                "epub2_translator_attr_errors": 0,
                "warnings": 0,
                "usage": 0,
                "error_samples": [
                    {
                        "id": "RUNNER",
                        "severity": "FATAL",
                        "path": "",
                        "line": 0,
                        "message": (proc.stderr or proc.stdout or f"exit {proc.returncode}")[:120],
                    }
                ],
                "warning_samples": [],
            }

        with open(json_out, "r", encoding="utf-8", errors="replace") as fh:
            data = json.load(fh)

        checker = data.get("checker") or {}
        pub = data.get("publication") or {}
        epub_ver = str(pub.get("ePubVersion") or "")
        is_epub2 = epub_ver.startswith("2.")

        n_fatal = int(checker.get("nFatal") or 0)
        n_error = int(checker.get("nError") or 0)
        n_warn = int(checker.get("nWarning") or 0)
        n_usage = int(checker.get("nUsage") or 0)

        error_samples: list[dict] = []
        warning_samples: list[dict] = []
        translator_attr_count = 0
        actionable_error_count = 0

        for msg in data.get("messages") or []:
            sev = str(msg.get("severity") or "").upper()
            mid = str(msg.get("ID") or "")
            mtxt = str(msg.get("message") or "").strip()[:120]
            locs = msg.get("locations") or []
            occ = max(1, len(locs)) + int(msg.get("additionalLocations") or 0)
            first_loc = locs[0] if locs else {}
            sample = {
                "id": mid,
                "severity": sev,
                "path": str(first_loc.get("path") or ""),
                "line": int(first_loc.get("line") or 0),
                "occurrences": occ,
                "message": mtxt,
            }
            if sev in ("FATAL", "ERROR"):
                if is_epub2 and ignore_epub2_translator_attrs and sev == "ERROR" and mid in EPUB2_DTD_NONBLOCKING_IDS:
                    translator_attr_count += occ
                    continue
                actionable_error_count += occ
                if len(error_samples) < 12:
                    error_samples.append(sample)
            elif sev == "WARNING":
                if len(warning_samples) < 8:
                    warning_samples.append(sample)

        ok = (n_fatal == 0) and (actionable_error_count == 0)
        return {
            "available": True,
            "binary": binary,
            "version": checker.get("checkerVersion"),
            "ok": ok,
            "status": "PASS" if ok else "FAIL",
            "epub_version": epub_ver or None,
            "fatal": n_fatal,
            "errors": n_error,
            "actionable_errors": actionable_error_count,
            "epub2_translator_attr_errors": translator_attr_count,
            "warnings": n_warn,
            "usage": n_usage,
            "error_samples": error_samples,
            "warning_samples": warning_samples,
        }
    except subprocess.TimeoutExpired:
        return {
            "available": True,
            "binary": binary,
            "version": None,
            "ok": False,
            "status": "TIMEOUT",
            "epub_version": None,
            "fatal": 1,
            "errors": 0,
            "actionable_errors": 1,
            "epub2_translator_attr_errors": 0,
            "warnings": 0,
            "usage": 0,
            "error_samples": [{"id": "TIMEOUT", "severity": "FATAL", "path": "", "line": 0, "message": "EPUBCheck timed out"}],
            "warning_samples": [],
        }
    finally:
        if os.path.exists(json_out):
            try:
                os.remove(json_out)
            except OSError:
                pass


def run_offline_layout_conformance(epub_path: str) -> dict:
    """Fast 100% offline Blitz + Readium + Accessibility conformance audit inside calibre-debug."""
    unlinked_chapters: list[str] = []
    missing_titles: list[str] = []
    missing_lang_docs: list[str] = []
    heading_skips: list[dict] = []
    images_total = 0
    images_missing_alt = 0
    css_parse_errors: list[dict] = []
    css_color_traps = 0
    css_slider_locks = 0
    foundation_present = False
    foundation_in_opf = False
    mimetype_valid = False

    with zipfile.ZipFile(epub_path, "r") as zf:
        validate_zip_members(zf)
        infos = zf.infolist()
        namelist = [i.filename for i in infos]
        if infos and infos[0].filename == "mimetype" and infos[0].compress_type == zipfile.ZIP_STORED:
            raw_mt = zf.read("mimetype").decode("ascii", errors="ignore").strip()
            mimetype_valid = (raw_mt == "application/epub+zip")

        css_names = [n for n in namelist if n.endswith(".css")]
        opf_path = find_opf_path(zf)
        expected_foundation = resolve_foundation_css_path(opf_path, css_names)
        foundation_present = any(posixpath.basename(c) == FOUNDATION_CSS_FILENAME for c in css_names)

        if opf_path and opf_path in namelist:
            opf_dir = posixpath.dirname(opf_path)
            opf_root = parse_xml_safe(zf.read(opf_path))
            for item in opf_root.iter():
                if isinstance(item.tag, str) and localname(item).lower() == "item":
                    href = (item.get("href") or "").strip()
                    norm_h = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
                    if posixpath.basename(norm_h) == FOUNDATION_CSS_FILENAME:
                        foundation_in_opf = True
                        expected_foundation = norm_h
                        break

        # Inspect all CSS files via css_parser for syntax validity, Readium color safety & Blitz slider safety
        for cname in css_names:
            raw_css = zf.read(cname).decode("utf-8", errors="ignore")
            is_foundation = posixpath.basename(cname) == FOUNDATION_CSS_FILENAME
            if not HAS_CSS_PARSER:
                continue
            try:
                sheet = css_parser.parseString(raw_css, validate=False)
                for rule in sheet.cssRules:
                    if rule.type != rule.STYLE_RULE:
                        continue
                    sel_txt = (rule.selectorText or "").strip()
                    is_prose = bool(PROSE_FONT_LOCK_RE.search(sel_txt)) and not bool(HEADING_OR_SPECIAL_RE.search(sel_txt))
                    for prop in rule.style:
                        pn = prop.name.strip().lower()
                        pv = prop.value.strip()
                        prio = bool((prop.priority or "").strip())
                        if pn == "color" and is_dark_neutral_color(pv):
                            css_color_traps += 1
                        elif pn in ("background", "background-color") and is_light_neutral_color(pv):
                            css_color_traps += 1
                        elif is_prose and pn == "line-height" and is_crushing_prose_line_height(pv, has_important=prio):
                            css_slider_locks += 1
                        elif is_prose and pn == "font-size" and is_fixed_prose_font_size(pv, has_important=prio):
                            css_slider_locks += 1
            except Exception as exc:
                css_parse_errors.append({"file": cname, "error": str(exc)[:100]})
            if is_foundation and "Blitz+Readium Foundation" not in raw_css:
                foundation_present = False

        # Inspect all XHTML content files for link coverage, title, lang, heading outline, and alt text
        html_names = sorted(n for n in namelist if n.endswith((".xhtml", ".html", ".htm")))
        xml_lang = "{http://www.w3.org/XML/1998/namespace}lang"
        for hname in html_names:
            try:
                root = parse_xml_safe(zf.read(hname))
            except Exception:
                continue
            hdir = posixpath.dirname(hname)
            head = root.find(f"./{{{XHTML_NS}}}head")
            body = root.find(f"./{{{XHTML_NS}}}body")

            if head is None:
                missing_titles.append(hname)
                if foundation_present:
                    unlinked_chapters.append(hname)
            else:
                t_el = head.find(f"./{{{XHTML_NS}}}title")
                if t_el is None or not (t_el.text or "").strip():
                    missing_titles.append(hname)
                if foundation_present:
                    links = [
                        el for el in head
                        if isinstance(el.tag, str)
                        and localname(el).lower() == "link"
                        and (el.get("rel") or "").strip().lower() == "stylesheet"
                    ]
                    if not links:
                        unlinked_chapters.append(hname)
                    else:
                        last_href = (links[-1].get("href") or "").strip()
                        resolved_last = posixpath.normpath(posixpath.join(hdir, last_href)) if hdir else posixpath.normpath(last_href)
                        if resolved_last != posixpath.normpath(expected_foundation):
                            unlinked_chapters.append(hname)

            if not root.get("lang") and not root.get(xml_lang):
                if body is not None and any(isinstance(el.tag, str) and el.get("lang") == "vi" for el in body.iter()):
                    missing_lang_docs.append(hname)

            if body is not None:
                prev_lvl = 0
                for el in body.iter():
                    if not isinstance(el.tag, str):
                        continue
                    ln = localname(el).lower()
                    if ln == "img":
                        images_total += 1
                        if el.get("alt") is None:
                            images_missing_alt += 1
                    elif ln in ("h1", "h2", "h3", "h4", "h5", "h6"):
                        lvl = int(ln[1])
                        if prev_lvl > 0 and lvl > prev_lvl + 1 and len(heading_skips) < 10:
                            heading_skips.append({"file": hname, "from": f"h{prev_lvl}", "to": f"h{lvl}"})
                        prev_lvl = lvl

    ok = (
        mimetype_valid
        and foundation_present
        and foundation_in_opf
        and len(unlinked_chapters) == 0
        and len(missing_titles) == 0
        and len(css_parse_errors) == 0
        and css_color_traps == 0
        and css_slider_locks == 0
    )
    return {
        "ok": ok,
        "mimetype_valid": mimetype_valid,
        "foundation_present": foundation_present,
        "foundation_in_opf": foundation_in_opf,
        "unlinked_chapters": unlinked_chapters[:10],
        "missing_titles": missing_titles[:10],
        "missing_lang_docs": missing_lang_docs[:10],
        "css_parse_errors": css_parse_errors[:5],
        "css_color_traps": css_color_traps,
        "css_slider_locks": css_slider_locks,
        "heading_skips_advisory": heading_skips,
        "images_total": images_total,
        "images_missing_alt_advisory": images_missing_alt,
    }


def run_epub_conformance(
    epub_path: str,
    require_epubcheck: bool = False,
    skip_epubcheck: bool = False,
) -> dict:
    """Combined Gate #10: Blitz/Readium offline conformance + official W3C EPUBCheck."""
    offline = run_offline_layout_conformance(epub_path)
    if skip_epubcheck:
        ec = {
            "available": False,
            "ok": not require_epubcheck,
            "status": "SKIPPED_BY_FLAG",
            "fatal": 0,
            "errors": 0,
            "actionable_errors": 0,
            "warnings": 0,
            "error_samples": [],
            "warning_samples": [],
        }
    else:
        ec = run_epubcheck(epub_path)
        if require_epubcheck and not ec["available"]:
            ec["ok"] = False
            ec["status"] = "FAIL_NO_BINARY"

    ok = offline["ok"] and ec["ok"]
    return {
        "ok": ok,
        "status": "PASS" if ok else "FAIL",
        "offline_layout": offline,
        "epubcheck": ec,
    }
