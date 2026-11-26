#!/usr/bin/env python3
"""Markdown Studio - a local-first Markdown editor with live preview and PDF/HTML export.

Single-file PySide6 application. No network access at runtime: the web engine
blocks every http(s) request, and all assets (CSS, images) are embedded.
"""

from __future__ import annotations

import base64
import copy
import gc
import html as html_mod
import json
import mimetypes
import os
import re
import sys
import traceback
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlparse

import markdown as md_lib
from markdown.extensions.codehilite import CodeHiliteExtension  # noqa: F401  (registers ext)
from pygments.formatters import HtmlFormatter

APP_NAME = "Markdown Studio"
APP_DIR = "MarkdownStudio"
VERSION = "1.0.0"
OWNER = "TafsirFaiyaz"
REPO_NAME = "markdown-studio"
REPO_URL = f"https://github.com/{OWNER}/{REPO_NAME}"
DOWNLOAD_URL = f"{REPO_URL}/releases/latest/download/MarkdownStudio.exe"

TEXT_EXTENSIONS = (".md", ".markdown", ".mdown", ".mkd", ".txt")

# ---------------------------------------------------------------------------
# Markdown -> HTML
# ---------------------------------------------------------------------------

MD_EXTENSIONS = [
    "fenced_code",
    "tables",
    "toc",
    "footnotes",
    "sane_lists",
    "codehilite",
    "attr_list",
    "md_in_html",
    "pymdownx.tasklist",
]

MD_CONFIG = {
    "codehilite": {"guess_lang": False, "css_class": "highlight", "linenums": False},
    "toc": {"permalink": False, "toc_depth": "2-4", "title": "Contents"},
    "pymdownx.tasklist": {"custom_checkbox": True, "clickable_checkbox": False},
}


def render_markdown(text: str, auto_toc: bool = True) -> tuple[str, str]:
    """Convert Markdown to an HTML fragment. Returns (body_html, toc_html)."""
    md = md_lib.Markdown(
        extensions=MD_EXTENSIONS,
        extension_configs=MD_CONFIG,
        output_format="html5",
    )
    body = md.convert(text or "")
    # Use an arrow glyph that renders reliably in the bundled fonts.
    body = re.sub(
        r'(<a class="footnote-backref"[^>]*>)&#8617;(</a>)',
        r"\1&#8593;\2",
        body,
    )
    toc = getattr(md, "toc", "") or ""
    tokens = getattr(md, "toc_tokens", []) or []
    already_has_toc = "[TOC]" in (text or "")
    if auto_toc and not already_has_toc and len(tokens) >= 3:
        cut = body.find("</h1>")
        if cut != -1:
            cut += len("</h1>")
            body = body[:cut] + "\n" + toc + body[cut:]
        else:
            body = f"{toc}\n{body}"
    return body, toc


def derive_title(markdown_text: str, fallback: str = "Untitled") -> str:
    """Best-effort document title: first ATX heading, else fallback."""
    for line in (markdown_text or "").splitlines():
        m = re.match(r"^\s{0,3}#{1,6}\s+(.*\S)\s*$", line)
        if m:
            title = re.sub(r"[*_`\[\]]", "", m.group(1)).strip()
            if title:
                return title
    return fallback or "Untitled"


_IMG_SRC_RE = re.compile(r"(<img\b[^>]*?\bsrc=)([\"'])(.*?)\2", re.IGNORECASE | re.DOTALL)


def resolve_local_path(src: str, base_dir: Path | None) -> Path | None:
    """Resolve an image reference to a local file path, or None."""
    if not src:
        return None
    src = html_mod.unescape(src).strip()
    if src.startswith(("data:", "http://", "https://", "//", "#")):
        return None
    if src.lower().startswith("file://"):
        try:
            parsed = urlparse(src)
            raw = unquote(parsed.path)
            if raw.startswith("/") and re.match(r"^/[A-Za-z]:", raw):
                raw = raw[1:]
            return Path(raw)
        except Exception:
            return None
    src = src.split("#", 1)[0].split("?", 1)[0]
    src = unquote(src).replace("/", os.sep)
    p = Path(src)
    if p.is_absolute():
        return p
    if base_dir is None:
        return None
    return (Path(base_dir) / p).resolve()


def inline_images(html_text: str, base_dir: Path | None) -> str:
    """Replace local <img src> with base64 data URIs so the HTML is portable."""

    def repl(match: re.Match) -> str:
        prefix, quote, src = match.group(1), match.group(2), match.group(3)
        path = resolve_local_path(src, base_dir)
        if path is None or not path.is_file():
            return match.group(0)
        try:
            data = base64.b64encode(path.read_bytes()).decode("ascii")
        except OSError:
            return match.group(0)
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if not mime.startswith("image/"):
            mime = "image/" + (path.suffix.lstrip(".").lower() or "png")
        return f"{prefix}{quote}data:{mime};base64,{data}{quote}"

    return _IMG_SRC_RE.sub(repl, html_text)


# ---------------------------------------------------------------------------
# CSS themes
# ---------------------------------------------------------------------------

BASE_CSS = r"""
:root {
  --fg: #1f2328;
  --muted: #59636e;
  --bg: #ffffff;
  --accent: #0969da;
  --border: #d1d9e0;
  --code-bg: #f6f8fa;
  --th-bg: #f6f8fa;
  --quote-bg: transparent;
  --font-body: "Segoe UI", Arial, sans-serif;
  --font-head: "Segoe UI", Arial, sans-serif;
  --font-mono: "Cascadia Mono", Consolas, "Courier New", monospace;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: var(--bg); }
body {
  color: var(--fg);
  font-family: var(--font-body);
  font-size: 16px;
  line-height: 1.65;
  padding: 40px 48px 72px;
  max-width: 940px;
  margin: 0 auto;
  overflow-wrap: break-word;
  -webkit-font-smoothing: antialiased;
}
#content > :first-child, body > :first-child { margin-top: 0; }
h1, h2, h3, h4, h5, h6 {
  font-family: var(--font-head);
  font-weight: 700;
  line-height: 1.25;
  margin: 1.6em 0 0.6em;
}
h1 { font-size: 2em; border-bottom: 1px solid var(--border); padding-bottom: 0.3em; }
h2 { font-size: 1.5em; }
h3 { font-size: 1.22em; }
h4 { font-size: 1.05em; }
h5, h6 { font-size: 0.95em; color: var(--muted); }
p { margin: 0 0 1em; }
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
strong { font-weight: 700; }
del { color: var(--muted); }
hr { border: 0; border-top: 1px solid var(--border); margin: 2em 0; }
ul, ol { margin: 0 0 1em; padding-left: 1.7em; }
li { margin: 0.22em 0; }
li > p { margin: 0.3em 0; }
li input[type="checkbox"] { margin-right: 0.55em; vertical-align: middle; }
ul.task-list, ol.task-list { padding-left: 1.2em; }
.task-list-item { list-style: none; }
.task-list-item label { display: inline; }
blockquote {
  margin: 1.2em 0;
  padding: 0.15em 1.1em;
  color: var(--muted);
  border-left: 4px solid var(--border);
  background: var(--quote-bg);
}
blockquote > :last-child { margin-bottom: 0; }
code {
  font-family: var(--font-mono);
  font-size: 0.88em;
  background: var(--code-bg);
  padding: 0.15em 0.38em;
  border-radius: 4px;
}
pre {
  font-family: var(--font-mono);
  font-size: 0.86em;
  line-height: 1.5;
  background: var(--code-bg);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px 16px;
  margin: 1.1em 0;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
}
pre code { background: transparent; padding: 0; font-size: 1em; border: 0; }
.highlight { background: var(--code-bg); border-radius: 8px; }
.highlight pre { border: 0; background: transparent; margin: 0; }
table {
  border-collapse: collapse;
  width: 100%;
  margin: 1.2em 0;
  font-size: 0.94em;
  display: table;
}
th, td { border: 1px solid var(--border); padding: 8px 12px; text-align: left; vertical-align: top; }
th { background: var(--th-bg); font-weight: 600; }
img { max-width: 100%; height: auto; }
figure { margin: 1.2em 0; }
figcaption { color: var(--muted); font-size: 0.88em; }
.toc {
  border: 1px solid var(--border);
  background: var(--quote-bg);
  border-radius: 8px;
  padding: 12px 20px 14px;
  margin: 1.4em 0 2em;
  font-size: 0.94em;
}
.toc-title,
.toc .toctitle {
  display: block;
  margin: 0 0 0.45em;
  font-size: 0.78em;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--muted);
  border: 0;
  padding: 0;
}
.toc ul { margin: 0; padding-left: 1.15em; }
.toc > ul { padding-left: 0; }
.toc li { margin: 0.12em 0; }
.toc a { color: var(--fg); }
.footnote { font-size: 0.9em; color: var(--muted); margin-top: 2em; }
.footnote hr { margin: 1.5em 0 1em; }
.footnote ol { padding-left: 1.4em; }
.footnote-ref a { padding: 0 0.15em; }
kbd {
  font-family: var(--font-mono);
  font-size: 0.82em;
  border: 1px solid var(--border);
  border-bottom-width: 2px;
  border-radius: 4px;
  padding: 0.1em 0.35em;
  background: var(--code-bg);
}
#content:empty::before {
  content: "Start typing to see the preview…";
  color: #9aa4ae;
  font-style: italic;
}
@media print {
  html, body { background: #ffffff; }
  body {
    max-width: none;
    margin: 0;
    padding: 0;
    font-size: 11pt;
    line-height: 1.55;
  }
  a { color: inherit; text-decoration: underline; }
  h1, h2, h3, h4, h5, h6 { break-after: avoid; page-break-after: avoid; }
  pre, table, blockquote, figure, img, .toc, .footnote { break-inside: avoid; page-break-inside: avoid; }
  tr, th, td { break-inside: avoid; }
  #content:empty::before { content: ""; }
  @page { size: __PAGE_SIZE__; margin: 0; }
}
"""

THEMES: dict[str, dict] = {
    "GitHub": {
        "label": "GitHub",
        "css": r"""
:root {
  --font-body: -apple-system, "Segoe UI", "Helvetica Neue", Arial, sans-serif;
  --font-head: -apple-system, "Segoe UI", "Helvetica Neue", Arial, sans-serif;
  --font-mono: "Cascadia Mono", Consolas, "Courier New", monospace;
  --fg: #1f2328;
  --muted: #59636e;
  --accent: #0969da;
  --border: #d1d9e0;
  --code-bg: #f6f8fa;
  --th-bg: #f6f8fa;
  --quote-bg: transparent;
}
h1, h2 { border-bottom: 1px solid var(--border); padding-bottom: 0.3em; }
h1 { border-bottom-width: 1px; }
blockquote { border-left-color: #d1d9e0; }
""",
    },
    "Clean": {
        "label": "Clean",
        "css": r"""
:root {
  --font-body: "Segoe UI", Inter, Calibri, Arial, sans-serif;
  --font-head: "Segoe UI", Inter, Calibri, Arial, sans-serif;
  --font-mono: "Cascadia Mono", Consolas, monospace;
  --fg: #202124;
  --muted: #5f6368;
  --accent: #1a73e8;
  --border: #e3e5e8;
  --code-bg: #f4f6f8;
  --th-bg: #f8f9fa;
  --quote-bg: #f8f9fa;
}
h1 { border: none; font-size: 2.15em; letter-spacing: -0.015em; }
h2 { border: none; margin-top: 2.1em; font-weight: 600; }
h3 { font-weight: 600; }
blockquote {
  border-left: 3px solid var(--accent);
  border-radius: 0 6px 6px 0;
  padding: 0.5em 1.1em;
}
table { border: 0; }
th { border: 0; border-bottom: 2px solid var(--border); }
td { border: 0; border-bottom: 1px solid var(--border); }
pre { border: 0; background: var(--code-bg); }
.toc { background: #f8f9fa; border: 0; }
""",
    },
    "Academic": {
        "label": "Academic",
        "css": r"""
:root {
  --font-body: Cambria, Georgia, "Times New Roman", serif;
  --font-head: "Palatino Linotype", Palatino, Georgia, serif;
  --font-mono: "Cascadia Mono", Consolas, monospace;
  --fg: #1a1a1a;
  --muted: #4a4a4a;
  --accent: #7b2d26;
  --border: #cfcfcf;
  --code-bg: #f7f7f4;
  --th-bg: #f2f0ea;
  --quote-bg: transparent;
}
body { text-align: justify; }
h1 { text-align: center; border: none; font-size: 1.95em; letter-spacing: 0.02em; }
h2 {
  border-bottom: 1px solid var(--border);
  font-variant: small-caps;
  letter-spacing: 0.04em;
  font-size: 1.35em;
}
h3 { font-size: 1.12em; font-style: italic; }
blockquote { border-left: 2px solid var(--accent); font-style: italic; }
th, td { border-left: 0; border-right: 0; }
th { border-top: 2px solid var(--fg); }
tr:last-child td { border-bottom: 2px solid var(--fg); }
table { font-size: 0.92em; }
pre, code { text-align: left; }
.toc { border: 0; border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); border-radius: 0; }
""",
    },
}


@lru_cache(maxsize=1)
def pygments_css() -> str:
    return HtmlFormatter(style="default").get_style_defs(".highlight")


def build_css(theme_name: str = "GitHub", page_size: str = "A4", margin_mm: float = 18) -> str:
    theme = THEMES.get(theme_name, THEMES["GitHub"])
    page = "letter" if str(page_size).lower().startswith("l") else "A4"
    base = BASE_CSS.replace("__MARGIN__", f"{float(margin_mm):g}").replace("__PAGE_SIZE__", page)
    return f"{pygments_css()}\n{base}\n{theme['css']}"


def document_html(body: str, css: str, title: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="{APP_NAME} {VERSION}">
<title>{html_mod.escape(title)}</title>
<style>
{css}
</style>
</head>
<body>
<main id="content">
{body}
</main>
</body>
</html>
"""


def build_standalone_html(
    markdown_text: str,
    base_dir: str | Path | None = None,
    theme: str = "GitHub",
    title: str | None = None,
    auto_toc: bool = True,
    page_size: str = "A4",
    margin_mm: float = 18,
) -> str:
    """Build one self-contained HTML document (embedded CSS + base64 images)."""
    body, _ = render_markdown(markdown_text, auto_toc=auto_toc)
    body = inline_images(body, Path(base_dir) if base_dir else None)
    doc_title = title or derive_title(markdown_text)
    css = build_css(theme, page_size=page_size, margin_mm=margin_mm)
    return document_html(body, css, doc_title)


# ---------------------------------------------------------------------------
# Files, settings, helpers
# ---------------------------------------------------------------------------

DEFAULT_SETTINGS: dict = {
    "theme": "GitHub",
    "dark_mode": False,
    "preview_visible": True,
    "sync_scroll": True,
    "auto_toc": True,
    "last_dir": "",
    "recent_files": [],
    "splitter": [620, 620],
    "window": {"x": None, "y": None, "w": 1220, "h": 800, "maximized": False},
    "pdf": {"page_size": "A4", "margin_mm": 18.0, "page_numbers": False},
}


def settings_path() -> Path:
    override = os.environ.get("MARKDOWN_STUDIO_SETTINGS")
    if override:
        return Path(override)
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    return base / APP_DIR / "settings.json"


class Settings:
    """Small JSON settings store with defaults merged in."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else settings_path()
        self.data = copy.deepcopy(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            return
        if isinstance(raw, dict):
            self._merge(raw)

    def _merge(self, raw: dict) -> None:
        for key, value in raw.items():
            if (
                key in self.data
                and isinstance(self.data[key], dict)
                and isinstance(value, dict)
            ):
                self.data[key].update(value)
            else:
                self.data[key] = value

    def get(self, key: str, default=None):
        return self.data.get(key, default)

    def set(self, key: str, value) -> None:
        self.data[key] = value

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass


def unique_output_path(path: str | Path) -> Path:
    """Return path, or path_1/path_2/... if it already exists."""
    path = Path(path)
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    index = 1
    while True:
        candidate = path.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def word_count(text: str) -> int:
    return len(re.findall(r"\S+", text or ""))


def js_literal(value: str) -> str:
    """Encode a Python string as a safe JavaScript string literal."""
    return (
        json.dumps(value)
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def read_text_file(path: str | Path) -> str:
    raw = Path(path).read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def make_app_icon():
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap

    pm = QPixmap(256, 256)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#1f6feb"))
    painter.drawRoundedRect(QRectF(8, 8, 240, 240), 52, 52)
    painter.setBrush(QColor("#0d3f8a"))
    painter.drawRoundedRect(QRectF(20, 176, 216, 52), 26, 26)
    painter.setPen(QColor("#ffffff"))
    font = QFont("Segoe UI", 104)
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(pm.rect().adjusted(0, -26, 0, -26), Qt.AlignCenter, "M")
    painter.end()
    return QIcon(pm)


# ---------------------------------------------------------------------------
# Qt / WebEngine
# ---------------------------------------------------------------------------

from PySide6.QtCore import (  # noqa: E402
    QEventLoop,
    QMarginsF,
    QPoint,
    QRectF,
    QSizeF,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (  # noqa: E402
    QAction,
    QActionGroup,
    QColor,
    QDesktopServices,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QFontMetricsF,
    QKeySequence,
    QPageLayout,
    QPageSize,
    QPainter,
    QPalette,
    QPdfWriter,
    QTextCursor,
)
from PySide6.QtWebEngineCore import (  # noqa: E402
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineUrlRequestInterceptor,
)
from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QStyle,
    QToolBar,
    QVBoxLayout,
    QWidget,
)


class LocalOnlyInterceptor(QWebEngineUrlRequestInterceptor):
    """Blocks all remote requests so the app is fully offline."""

    def interceptRequest(self, info):  # noqa: N802 (Qt naming)
        scheme = info.requestUrl().scheme().lower()
        if scheme in ("http", "https", "ftp", "ws", "wss"):
            info.block(True)


class PreviewPage(QWebEnginePage):
    """Preview page that stays on the rendered document (anchor links still work)."""

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):  # noqa: N802
        if nav_type != QWebEnginePage.NavigationTypeLinkClicked:
            return True
        current = self.url()
        if url.hasFragment() and url.adjusted(QUrl.RemoveFragment) == current.adjusted(QUrl.RemoveFragment):
            return True
        return False


PREVIEW_SHELL = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Preview</title>
<style id="doc-style"></style>
</head>
<body>
<main id="content"></main>
<script>
(function () {
  var se = document.scrollingElement || document.documentElement;
  window.__apply = function (html, css) {
    var maxBefore = se.scrollHeight - se.clientHeight;
    var ratio = maxBefore > 0 ? se.scrollTop / maxBefore : 0;
    var style = document.getElementById('doc-style');
    if (style.textContent !== css) { style.textContent = css; }
    document.getElementById('content').innerHTML = html;
    var maxAfter = se.scrollHeight - se.clientHeight;
    if (maxAfter > 0) { se.scrollTop = ratio * maxAfter; }
  };
  window.__setScroll = function (ratio) {
    var max = se.scrollHeight - se.clientHeight;
    if (max > 0) {
      se.scrollTop = Math.max(0, Math.min(1, ratio)) * max;
    }
  };
})();
</script>
</body>
</html>
"""


class ElidedLabel(QLabel):
    """QLabel that elides long text instead of growing the status bar."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._full_text = text
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def setText(self, text: str) -> None:  # noqa: N802
        self._full_text = text or ""
        self.setToolTip(self._full_text)
        super().setText(self._full_text)
        self.update()

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        metrics = QFontMetrics(self.font())
        elided = metrics.elidedText(self._full_text, Qt.ElideMiddle, max(0, self.width() - 4))
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(self.rect(), Qt.AlignVCenter | Qt.AlignLeft, elided)


# ---------------------------------------------------------------------------
# PDF export (Qt WebEngine printToPdf, optional page numbers)
# ---------------------------------------------------------------------------

PDF_PAGE_SIZES = {"A4": QPageSize.A4, "Letter": QPageSize.Letter}


def _print_html_to_pdf(
    html_doc: str,
    out_path: Path,
    page_size: str,
    margin_mm: float = 18,
    timeout_ms: int = 30000,
) -> None:
    app = QApplication.instance()
    if app is None:
        raise RuntimeError("A QApplication is required to export PDF")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()

    profile = QWebEngineProfile()
    interceptor = LocalOnlyInterceptor()
    profile.setUrlRequestInterceptor(interceptor)
    page = QWebEnginePage(profile)

    loaded = {"ok": False}
    load_loop = QEventLoop()

    def on_load(ok: bool) -> None:
        loaded["ok"] = bool(ok)
        load_loop.quit()

    page.loadFinished.connect(on_load)
    page.setHtml(html_doc, QUrl.fromLocalFile(str(out_path.parent) + os.sep))
    QTimer.singleShot(timeout_ms, load_loop.quit)
    load_loop.exec()
    if not loaded["ok"]:
        page.deleteLater()
        profile.deleteLater()
        raise RuntimeError("Failed to load the document for PDF export")

    # Let fonts / inlined images settle before printing.
    settle = QEventLoop()
    QTimer.singleShot(300, settle.quit)
    settle.exec()

    printed = {"ok": False, "path": ""}
    print_loop = QEventLoop()

    def on_printed(path: str, ok: bool) -> None:
        printed["ok"] = bool(ok)
        printed["path"] = path
        print_loop.quit()

    page.pdfPrintingFinished.connect(on_printed)
    key = "Letter" if str(page_size).lower().startswith("l") else "A4"
    margins = QMarginsF(margin_mm, margin_mm, margin_mm, margin_mm)
    layout = QPageLayout(
        QPageSize(PDF_PAGE_SIZES[key]),
        QPageLayout.Portrait,
        margins,
        QPageLayout.Millimeter,
    )
    page.printToPdf(str(out_path), layout)
    QTimer.singleShot(timeout_ms, print_loop.quit)
    print_loop.exec()
    page.deleteLater()
    profile.deleteLater()
    app.processEvents()

    if not printed["ok"] or not out_path.exists() or out_path.stat().st_size == 0:
        raise RuntimeError("PDF export failed")


def _write_page_number_overlay(path: Path, sizes: list[tuple[float, float]], margin_mm: float, dpi: int = 300) -> None:
    """Create a transparent one-page-per-sheet PDF containing only page numbers."""
    writer = QPdfWriter(str(path))
    writer.setCreator(f"{APP_NAME} {VERSION}")
    writer.setResolution(dpi)
    first_w, first_h = sizes[0]
    writer.setPageLayout(
        QPageLayout(
            QPageSize(QSizeF(first_w, first_h), QPageSize.Point, "Custom", QPageSize.ExactMatch),
            QPageLayout.Portrait,
            QMarginsF(0, 0, 0, 0),
            QPageLayout.Millimeter,
        )
    )
    painter = QPainter(writer)
    if not painter.isActive():
        raise RuntimeError("Could not start the page-number painter")
    font = QFont("Segoe UI")
    font.setPointSizeF(9)
    painter.setFont(font)
    painter.setPen(QColor("#666666"))
    margin_px = margin_mm * dpi / 25.4
    for index, (width_pt, height_pt) in enumerate(sizes):
        if index:
            writer.newPage()
            if abs(width_pt - first_w) > 0.5 or abs(height_pt - first_h) > 0.5:
                writer.setPageSize(
                    QPageSize(QSizeF(width_pt, height_pt), QPageSize.Point, "Custom", QPageSize.ExactMatch)
                )
        footer = QRectF(0, writer.height() - margin_px, writer.width(), margin_px)
        painter.drawText(footer, Qt.AlignHCenter | Qt.AlignVCenter, str(index + 1))
    painter.end()
    del painter
    del writer
    gc.collect()


def _add_page_numbers(src_path: Path, dest_path: Path, margin_mm: float = 18) -> None:
    """Merge a vector page-number overlay into the exported PDF.

    The original pages stay untouched (vector text, selectable), and the
    numbers are real text in the bottom margin.
    """
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(str(src_path))
    if not reader.pages:
        raise RuntimeError("The exported PDF has no pages")
    sizes = [
        (float(page.mediabox.width), float(page.mediabox.height)) for page in reader.pages
    ]

    overlay_path = dest_path.with_name(dest_path.stem + ".__overlay.pdf")
    _write_page_number_overlay(overlay_path, sizes, margin_mm)
    overlay = PdfReader(str(overlay_path))

    writer = PdfWriter(clone_from=str(src_path))
    for index, page in enumerate(writer.pages):
        page.merge_page(overlay.pages[index], over=True)
    with open(dest_path, "wb") as handle:
        writer.write(handle)

    try:
        overlay_path.unlink()
    except OSError:
        pass


def export_pdf(
    markdown_text: str,
    out_path: str | Path,
    base_dir: str | Path | None = None,
    theme: str = "GitHub",
    page_size: str = "A4",
    margin_mm: float = 18,
    page_numbers: bool = False,
    title: str | None = None,
    auto_toc: bool = True,
    timeout_ms: int = 30000,
) -> Path:
    """Render Markdown to a print-ready PDF that matches the preview."""
    out_path = Path(out_path)
    doc_title = title or derive_title(markdown_text)
    html_doc = build_standalone_html(
        markdown_text,
        base_dir=base_dir,
        theme=theme,
        title=doc_title,
        auto_toc=auto_toc,
        page_size=page_size,
        margin_mm=margin_mm,
    )
    if page_numbers:
        base_pdf = out_path.with_name(out_path.stem + ".__base.pdf")
        _print_html_to_pdf(html_doc, base_pdf, page_size, margin_mm, timeout_ms=timeout_ms)
        _add_page_numbers(base_pdf, out_path, margin_mm=margin_mm)
        try:
            base_pdf.unlink()
        except OSError:
            pass
    else:
        _print_html_to_pdf(html_doc, out_path, page_size, margin_mm, timeout_ms=timeout_ms)
    return out_path


def export_html(
    markdown_text: str,
    out_path: str | Path,
    base_dir: str | Path | None = None,
    theme: str = "GitHub",
    title: str | None = None,
    auto_toc: bool = True,
    page_size: str = "A4",
    margin_mm: float = 18,
) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    html_doc = build_standalone_html(
        markdown_text,
        base_dir=base_dir,
        theme=theme,
        title=title or derive_title(markdown_text),
        auto_toc=auto_toc,
        page_size=page_size,
        margin_mm=margin_mm,
    )
    out_path.write_text(html_doc, encoding="utf-8")
    return out_path


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------


class PdfExportDialog(QDialog):
    def __init__(self, parent, page_size: str, margin_mm: float, page_numbers: bool, out_path: Path):
        super().__init__(parent)
        self.setWindowTitle("Export PDF")
        self.setModal(True)

        self.size_combo = QComboBox()
        self.size_combo.addItems(["A4", "Letter"])
        self.size_combo.setCurrentText("Letter" if str(page_size).lower().startswith("l") else "A4")

        self.margin_spin = QDoubleSpinBox()
        self.margin_spin.setRange(5.0, 40.0)
        self.margin_spin.setSingleStep(1.0)
        self.margin_spin.setDecimals(1)
        self.margin_spin.setSuffix(" mm")
        self.margin_spin.setValue(float(margin_mm))

        self.numbers_check = QCheckBox("Page numbers")
        self.numbers_check.setChecked(bool(page_numbers))

        path_label = QLabel(str(out_path))
        path_label.setWordWrap(True)
        path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)

        form = QFormLayout()
        form.addRow("Page size:", self.size_combo)
        form.addRow("Margins:", self.margin_spin)
        form.addRow("", self.numbers_check)
        form.addRow("Output file:", path_label)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Export")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.resize(420, 220)

    def values(self) -> tuple[str, float, bool]:
        return (
            self.size_combo.currentText(),
            float(self.margin_spin.value()),
            self.numbers_check.isChecked(),
        )


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

STARTER_MARKDOWN = """# Welcome to Markdown Studio

A local, offline Markdown editor with **live preview** and print-ready exports.

## Try it out

- Type on the left — the preview updates as you type
- Use **bold**, *italic*, `inline code`, and [links](#try-it-out)
- Tables, task lists, footnotes[^1], and syntax-highlighted code all work

| Shortcut | Action |
| --- | --- |
| Ctrl+E | Export PDF |
| Ctrl+Shift+E | Export HTML |
| F5 | Refresh preview |

```python
def greet(name: str) -> str:
    return f"Hello, {name}!"
```

- [x] Live preview with debounce
- [x] PDF and standalone HTML export
- [ ] Write your first note

> Tip: drop a `.md` file onto the window to open it.

[^1]: Footnotes render at the bottom of the page.
"""

DARK_QSS = """
QWidget { background: #24262b; color: #e4e6eb; }
QMainWindow, QDialog { background: #24262b; }
QMenuBar, QMenu, QToolBar, QStatusBar { background: #1e2024; color: #e4e6eb; border: 0; }
QMenuBar::item:selected, QMenu::item:selected { background: #33363d; }
QMenu::separator { height: 1px; background: #3a3d44; margin: 4px 8px; }
QToolBar { border-bottom: 1px solid #34373d; padding: 2px 4px; spacing: 4px; }
QToolButton { padding: 5px 8px; border-radius: 5px; background: transparent; }
QToolButton:hover { background: #33363d; }
QToolButton:checked { background: #3a3f47; }
QStatusBar QLabel { color: #b9bec7; background: transparent; }
QSplitter::handle { background: #34373d; }
QSplitter::handle:hover { background: #4a4f58; }
QComboBox, QDoubleSpinBox, QLineEdit {
  background: #2c2f35; color: #e4e6eb; border: 1px solid #3d414a;
  border-radius: 5px; padding: 3px 6px;
}
QComboBox QAbstractItemView { background: #2c2f35; color: #e4e6eb; selection-background-color: #3d6ea8; }
QPushButton { background: #33363d; color: #e4e6eb; border: 1px solid #454952; border-radius: 5px; padding: 6px 14px; }
QPushButton:hover { background: #3d414a; }
QPushButton:default { background: #1f6feb; border-color: #1f6feb; }
QCheckBox { background: transparent; }
QToolTip { background: #1e2024; color: #e4e6eb; border: 1px solid #454952; }
QScrollBar:vertical { background: #24262b; width: 12px; }
QScrollBar::handle:vertical { background: #454952; border-radius: 6px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""


LIGHT_QSS = """
QToolBar { background: #f7f7f8; border-bottom: 1px solid #e2e4e8; padding: 2px 4px; spacing: 4px; }
QToolButton { padding: 5px 8px; border-radius: 5px; background: transparent; }
QToolButton:hover { background: #e8eaed; }
QToolButton:checked { background: #dde3ea; }
QStatusBar QLabel { color: #44474d; }
QSplitter::handle { background: #e4e6e9; }
QSplitter::handle:hover { background: #c9ced6; }
QComboBox, QDoubleSpinBox, QLineEdit {
  background: #ffffff; color: #1b1b1b; border: 1px solid #cfd3d9;
  border-radius: 5px; padding: 3px 6px;
}
QComboBox QAbstractItemView { background: #ffffff; color: #1b1b1b; selection-background-color: #dbe9ff; }
QPushButton { background: #ffffff; color: #1b1b1b; border: 1px solid #cfd3d9; border-radius: 5px; padding: 6px 14px; }
QPushButton:hover { background: #f0f2f5; }
QPushButton:default { background: #1f6feb; color: #ffffff; border-color: #1f6feb; }
QMenuBar { background: #f7f7f8; }
QMenuBar::item:selected { background: #e8eaed; }
QMenu { background: #ffffff; border: 1px solid #d8dbe0; }
QMenu::item:selected { background: #e8f0fe; }
QMenu::separator { height: 1px; background: #e4e6e9; margin: 4px 8px; }
"""


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings | None = None):
        super().__init__()
        self.settings = settings or Settings()
        self.current_path: Path | None = None
        self._preview_ready = False
        self._preview_base: Path | None = None
        self._last_split_sizes = list(self.settings.get("splitter") or [620, 620])
        self._scroll_ratio = 0.0
        self._closing_ok = False

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(make_app_icon())
        self.setAcceptDrops(True)
        self.resize(1220, 800)

        self._create_widgets()
        self._create_actions()
        self._create_menus()
        self._create_toolbar()
        self._create_statusbar()
        self._connect_signals()
        self._restore_state()
        self._apply_appearance()
        self._load_starter()
        self._load_preview_shell()
        QTimer.singleShot(250, self._render_preview)

    # -- construction -------------------------------------------------------

    def _create_widgets(self) -> None:
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("Write Markdown here…")
        self.editor.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.editor.setAcceptDrops(False)
        self.editor.setTabChangesFocus(False)
        fixed = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        fixed.setPointSize(11)
        self.editor.setFont(fixed)
        self.editor.setTabStopDistance(QFontMetricsF(fixed).horizontalAdvance(" ") * 4)
        self.editor.setFrameShape(QPlainTextEdit.NoFrame)
        self.editor.document().setDocumentMargin(14)

        self.profile = QWebEngineProfile(self)
        self._interceptor = LocalOnlyInterceptor(self)
        self.profile.setUrlRequestInterceptor(self._interceptor)

        self.preview = QWebEngineView(self)
        self.preview_page = PreviewPage(self.profile, self.preview)
        self.preview.setPage(self.preview_page)
        self.preview_page.setBackgroundColor(QColor("#ffffff"))
        self.preview.setContextMenuPolicy(Qt.NoContextMenu)
        self.preview.setAcceptDrops(False)

        self.splitter = QSplitter(Qt.Horizontal, self)
        self.splitter.addWidget(self.editor)
        self.splitter.addWidget(self.preview)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(5)
        self.splitter.setSizes(self._last_split_sizes or [620, 620])
        self.setCentralWidget(self.splitter)

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(200)
        self._preview_timer.timeout.connect(self._render_preview)

        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.setInterval(30)
        self._scroll_timer.timeout.connect(self._apply_scroll_sync)

    def _create_actions(self) -> None:
        style = self.style()
        self.act_new = QAction(style.standardIcon(QStyle.SP_FileIcon), "&New", self)
        self.act_new.setShortcut(QKeySequence("Ctrl+N"))
        self.act_new.setStatusTip("Start a new document")
        self.act_new.triggered.connect(self.new_document)

        self.act_open = QAction(style.standardIcon(QStyle.SP_DirOpenIcon), "&Open…", self)
        self.act_open.setShortcut(QKeySequence("Ctrl+O"))
        self.act_open.setStatusTip("Open a Markdown file")
        self.act_open.triggered.connect(self.open_document)

        self.act_save = QAction(style.standardIcon(QStyle.SP_DialogSaveButton), "&Save", self)
        self.act_save.setShortcut(QKeySequence("Ctrl+S"))
        self.act_save.triggered.connect(self.save_document)

        self.act_save_as = QAction("Save &As…", self)
        self.act_save_as.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self.act_save_as.triggered.connect(self.save_document_as)

        self.act_export_pdf = QAction("Export &PDF…", self)
        self.act_export_pdf.setShortcut(QKeySequence("Ctrl+E"))
        self.act_export_pdf.triggered.connect(self.export_pdf_action)

        self.act_export_html = QAction("Export &HTML", self)
        self.act_export_html.setShortcut(QKeySequence("Ctrl+Shift+E"))
        self.act_export_html.triggered.connect(self.export_html_action)

        self.act_quit = QAction("E&xit", self)
        self.act_quit.setShortcut(QKeySequence("Ctrl+Q"))
        self.act_quit.triggered.connect(self.close)

        self.act_undo = QAction("&Undo", self)
        self.act_undo.setShortcut(QKeySequence(QKeySequence.StandardKey.Undo))
        self.act_undo.triggered.connect(self.editor.undo)
        self.act_redo = QAction("&Redo", self)
        self.act_redo.setShortcut(QKeySequence(QKeySequence.StandardKey.Redo))
        self.act_redo.triggered.connect(self.editor.redo)
        self.act_cut = QAction("Cu&t", self)
        self.act_cut.setShortcut(QKeySequence(QKeySequence.StandardKey.Cut))
        self.act_cut.triggered.connect(self.editor.cut)
        self.act_copy = QAction("&Copy", self)
        self.act_copy.setShortcut(QKeySequence(QKeySequence.StandardKey.Copy))
        self.act_copy.triggered.connect(self.editor.copy)
        self.act_paste = QAction("&Paste", self)
        self.act_paste.setShortcut(QKeySequence(QKeySequence.StandardKey.Paste))
        self.act_paste.triggered.connect(self.editor.paste)

        self.act_bold = QAction("&Bold", self)
        self.act_bold.setShortcut(QKeySequence("Ctrl+B"))
        self.act_bold.triggered.connect(lambda: self.wrap_selection("**"))
        self.act_italic = QAction("&Italic", self)
        self.act_italic.setShortcut(QKeySequence("Ctrl+I"))
        self.act_italic.triggered.connect(lambda: self.wrap_selection("*"))

        self.act_toggle_preview = QAction("Show &Preview", self)
        self.act_toggle_preview.setCheckable(True)
        self.act_toggle_preview.setChecked(bool(self.settings.get("preview_visible", True)))
        self.act_toggle_preview.setShortcut(QKeySequence("Ctrl+Shift+P"))
        self.act_toggle_preview.toggled.connect(self.set_preview_visible)

        self.act_sync = QAction("&Synchronized Scrolling", self)
        self.act_sync.setCheckable(True)
        self.act_sync.setChecked(bool(self.settings.get("sync_scroll", True)))
        self.act_sync.toggled.connect(lambda v: self.settings.set("sync_scroll", bool(v)))

        self.act_auto_toc = QAction("Automatic &Table of Contents", self)
        self.act_auto_toc.setCheckable(True)
        self.act_auto_toc.setChecked(bool(self.settings.get("auto_toc", True)))
        self.act_auto_toc.toggled.connect(self._on_auto_toc_toggled)

        self.act_dark = QAction("&Dark Mode", self)
        self.act_dark.setCheckable(True)
        self.act_dark.setChecked(bool(self.settings.get("dark_mode", False)))
        self.act_dark.toggled.connect(self._on_dark_toggled)

        self.act_refresh = QAction("&Refresh Preview", self)
        self.act_refresh.setShortcut(QKeySequence("F5"))
        self.act_refresh.triggered.connect(lambda: self._render_preview(force=True))

        self.act_about = QAction("&About Markdown Studio", self)
        self.act_about.triggered.connect(self.show_about)

        self.theme_actions = QActionGroup(self)
        self.theme_actions.setExclusive(True)
        self.theme_action_map: dict[str, QAction] = {}
        for name in THEMES:
            action = QAction(name, self)
            action.setCheckable(True)
            action.setChecked(name == self.settings.get("theme", "GitHub"))
            action.triggered.connect(lambda _=False, n=name: self.set_theme(n))
            self.theme_actions.addAction(action)
            self.theme_action_map[name] = action

    def _create_menus(self) -> None:
        bar = self.menuBar()

        file_menu = bar.addMenu("&File")
        file_menu.addAction(self.act_new)
        file_menu.addAction(self.act_open)
        self.recent_menu = file_menu.addMenu("Open &Recent")
        self._rebuild_recent_menu()
        file_menu.addSeparator()
        file_menu.addAction(self.act_save)
        file_menu.addAction(self.act_save_as)
        file_menu.addSeparator()
        file_menu.addAction(self.act_export_pdf)
        file_menu.addAction(self.act_export_html)
        file_menu.addSeparator()
        file_menu.addAction(self.act_quit)

        edit_menu = bar.addMenu("&Edit")
        edit_menu.addAction(self.act_undo)
        edit_menu.addAction(self.act_redo)
        edit_menu.addSeparator()
        edit_menu.addAction(self.act_cut)
        edit_menu.addAction(self.act_copy)
        edit_menu.addAction(self.act_paste)
        edit_menu.addSeparator()
        edit_menu.addAction(self.act_bold)
        edit_menu.addAction(self.act_italic)

        view_menu = bar.addMenu("&View")
        view_menu.addAction(self.act_toggle_preview)
        view_menu.addAction(self.act_sync)
        view_menu.addSeparator()
        theme_menu = view_menu.addMenu("&Theme")
        for action in self.theme_action_map.values():
            theme_menu.addAction(action)
        view_menu.addAction(self.act_auto_toc)
        view_menu.addAction(self.act_dark)
        view_menu.addSeparator()
        view_menu.addAction(self.act_refresh)

        help_menu = bar.addMenu("&Help")
        help_menu.addAction(self.act_about)

    def _create_toolbar(self) -> None:
        bar = QToolBar("Main", self)
        bar.setMovable(False)
        bar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.addToolBar(Qt.TopToolBarArea, bar)
        bar.addAction(self.act_new)
        bar.addAction(self.act_open)
        bar.addAction(self.act_save)
        bar.addSeparator()
        bar.addAction(self.act_export_pdf)
        bar.addAction(self.act_export_html)
        bar.addSeparator()

        label = QLabel("Theme:")
        label.setContentsMargins(6, 0, 4, 0)
        bar.addWidget(label)
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(list(THEMES.keys()))
        self.theme_combo.setCurrentText(self.settings.get("theme", "GitHub"))
        self.theme_combo.setMinimumWidth(120)
        self.theme_combo.currentTextChanged.connect(self.set_theme)
        bar.addWidget(self.theme_combo)
        bar.addSeparator()
        bar.addAction(self.act_toggle_preview)
        self.toolbar = bar

    def _create_statusbar(self) -> None:
        status = QStatusBar(self)
        self.setStatusBar(status)
        self.lbl_file = ElidedLabel("Untitled")
        self.lbl_words = QLabel("0 words")
        self.lbl_chars = QLabel("0 chars")
        self.lbl_pos = QLabel("Ln 1, Col 1")
        self.lbl_dirty = QLabel("")
        self.lbl_dirty.setStyleSheet("color: #d9822b; font-weight: 600;")
        status.addWidget(self.lbl_file, 1)
        for widget in (self.lbl_words, self.lbl_chars, self.lbl_pos, self.lbl_dirty):
            status.addPermanentWidget(widget)
        status.showMessage("Ready", 3000)

    def _connect_signals(self) -> None:
        self.editor.textChanged.connect(self._on_text_changed)
        self.editor.cursorPositionChanged.connect(self._update_cursor)
        self.editor.document().modificationChanged.connect(self._on_modified)
        self.editor.verticalScrollBar().valueChanged.connect(self._on_editor_scrolled)
        self.preview_page.loadFinished.connect(self._on_preview_loaded)
        self.splitter.splitterMoved.connect(self._remember_split_sizes)

    # -- settings / appearance ---------------------------------------------

    def _restore_state(self) -> None:
        win = self.settings.get("window", {}) or {}
        width = int(win.get("w") or 1220)
        height = int(win.get("h") or 800)
        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
        if avail is not None:
            width = max(760, min(width, avail.width() - 40))
            height = max(520, min(height, avail.height() - 60))
        self.resize(width, height)
        x, y = win.get("x"), win.get("y")
        if isinstance(x, int) and isinstance(y, int):
            if avail is not None:
                x = max(avail.left(), min(x, avail.right() - 240))
                y = max(avail.top(), min(y, avail.bottom() - 160))
            self.move(QPoint(x, y))
        if win.get("maximized"):
            self.setWindowState(self.windowState() | Qt.WindowMaximized)

        sizes = self.settings.get("splitter") or [620, 620]
        if isinstance(sizes, list) and len(sizes) == 2 and all(isinstance(v, int) for v in sizes):
            self._last_split_sizes = sizes
            self.splitter.setSizes(sizes)

        if not self.act_toggle_preview.isChecked():
            self.preview.setVisible(False)

    def _apply_appearance(self) -> None:
        dark = bool(self.act_dark.isChecked())
        apply_app_style(QApplication.instance(), dark)
        if dark:
            self.editor.setStyleSheet(
                "QPlainTextEdit { background: #1e1f22; color: #e6e6e6; border: none;"
                " selection-background-color: #264f78; selection-color: #ffffff; }"
            )
        else:
            self.editor.setStyleSheet(
                "QPlainTextEdit { background: #ffffff; color: #1f2328; border: none;"
                " selection-background-color: #b6d7ff; }"
            )
        self.theme_combo.setCurrentText(self.settings.get("theme", "GitHub"))

    def _on_dark_toggled(self, enabled: bool) -> None:
        self.settings.set("dark_mode", bool(enabled))
        self._apply_appearance()
        _set_titlebar_dark(self, bool(enabled))
        self.settings.save()

    def _on_auto_toc_toggled(self, enabled: bool) -> None:
        self.settings.set("auto_toc", bool(enabled))
        self._schedule_preview()
        self.settings.save()

    def set_theme(self, name: str) -> None:
        if name not in THEMES:
            return
        self.settings.set("theme", name)
        action = self.theme_action_map.get(name)
        if action is not None and not action.isChecked():
            action.setChecked(True)
        if self.theme_combo.currentText() != name:
            self.theme_combo.blockSignals(True)
            self.theme_combo.setCurrentText(name)
            self.theme_combo.blockSignals(False)
        self._schedule_preview()
        self.settings.save()

    # -- document lifecycle ------------------------------------------------

    def _load_starter(self) -> None:
        self.editor.setPlainText(STARTER_MARKDOWN)
        self.editor.document().setModified(False)
        self.current_path = None
        self._update_title()
        self._update_counts()
        self._update_cursor()
        self.lbl_file.setText("Untitled")

    def _document_dir(self) -> Path:
        if self.current_path is not None:
            return self.current_path.parent
        last = self.settings.get("last_dir") or ""
        if last and Path(last).is_dir():
            return Path(last)
        return Path.home()

    def _load_preview_shell(self) -> None:
        base = self._document_dir()
        if self._preview_ready and self._preview_base == base:
            self._schedule_preview()
            return
        self._preview_base = base
        self._preview_ready = False
        self.preview_page.setHtml(PREVIEW_SHELL, QUrl.fromLocalFile(str(base) + os.sep))

    def _on_preview_loaded(self, ok: bool) -> None:
        self._preview_ready = bool(ok)
        if ok:
            self._render_preview(force=True)

    def _schedule_preview(self) -> None:
        self._preview_timer.start(200)

    def _render_preview(self, force: bool = False) -> None:
        if not self.preview.isVisible():
            return
        if not self._preview_ready:
            return
        text = self.editor.toPlainText()
        auto_toc = bool(self.act_auto_toc.isChecked())
        body, _ = render_markdown(text, auto_toc=auto_toc)
        pdf_cfg = self.settings.get("pdf", {}) or {}
        css = build_css(
            self.settings.get("theme", "GitHub"),
            page_size=pdf_cfg.get("page_size", "A4"),
            margin_mm=float(pdf_cfg.get("margin_mm", 18)),
        )
        script = "window.__apply(%s, %s);" % (js_literal(body), js_literal(css))
        self.preview_page.runJavaScript(script)

    def _on_text_changed(self) -> None:
        self._update_counts()
        self._schedule_preview()

    def _update_counts(self) -> None:
        text = self.editor.toPlainText()
        self.lbl_words.setText(f"{word_count(text):,} words")
        self.lbl_chars.setText(f"{len(text):,} chars")

    def _update_cursor(self) -> None:
        cursor = self.editor.textCursor()
        line = cursor.blockNumber() + 1
        col = cursor.positionInBlock() + 1
        self.lbl_pos.setText(f"Ln {line}, Col {col}")

    def _on_modified(self, modified: bool) -> None:
        self.lbl_dirty.setText("● Unsaved" if modified else "")
        self._update_title()

    def _update_title(self) -> None:
        name = self.current_path.name if self.current_path else "Untitled"
        modified = self.editor.document().isModified()
        self.setWindowTitle(f"{'● ' if modified else ''}{name} — {APP_NAME}")
        if self.current_path:
            self.lbl_file.setText(str(self.current_path))
        else:
            self.lbl_file.setText("Untitled")

    def _set_document(self, path: Path | None, text: str) -> None:
        self.current_path = path
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        if path is not None:
            self.settings.set("last_dir", str(path.parent))
            self._add_recent(path)
        self._update_title()
        self._update_counts()
        self._update_cursor()
        self._load_preview_shell()
        self._schedule_preview()

    def new_document(self) -> None:
        if not self._confirm_discard():
            return
        self._set_document(None, "")
        self.statusBar().showMessage("New document", 2500)

    def open_document(self) -> None:
        if not self._confirm_discard():
            return
        start_dir = str(self.settings.get("last_dir") or self._document_dir())
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Open Markdown file",
            start_dir,
            "Markdown (*.md *.markdown *.mdown *.mkd *.txt);;All files (*)",
        )
        if path_str:
            self.load_file(Path(path_str))

    def load_file(self, path: str | Path) -> None:
        path = Path(path)
        if not path.is_file():
            QMessageBox.warning(self, "Open failed", f"File not found:\n{path}")
            return
        try:
            text = read_text_file(path)
        except OSError as exc:
            QMessageBox.warning(self, "Open failed", f"Could not read the file:\n{exc}")
            return
        self._set_document(path, text)
        self.statusBar().showMessage(f"Opened {path.name}", 3000)

    def _write_document(self, path: Path) -> bool:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.editor.toPlainText(), encoding="utf-8", newline="\n")
        except OSError as exc:
            QMessageBox.critical(self, "Save failed", f"Could not save the file:\n{exc}")
            return False
        self.current_path = path
        self.editor.document().setModified(False)
        self.settings.set("last_dir", str(path.parent))
        self._add_recent(path)
        self._update_title()
        self._load_preview_shell()
        self._schedule_preview()
        self.statusBar().showMessage(f"Saved {path.name}", 3000)
        return True

    def save_document(self) -> bool:
        if self.current_path is None:
            return self.save_document_as()
        return self._write_document(self.current_path)

    def save_document_as(self) -> bool:
        start_dir = self._document_dir()
        suggested = self.current_path.name if self.current_path else "Untitled.md"
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Save Markdown file",
            str(Path(start_dir) / suggested),
            "Markdown (*.md);;All files (*)",
        )
        if not path_str:
            return False
        path = Path(path_str)
        if not path.suffix:
            path = path.with_suffix(".md")
        return self._write_document(path)

    def _confirm_discard(self) -> bool:
        if not self.editor.document().isModified():
            return True
        name = self.current_path.name if self.current_path else "Untitled"
        box = QMessageBox(self)
        box.setWindowTitle("Unsaved changes")
        box.setIcon(QMessageBox.Warning)
        box.setText(f"Save changes to “{name}” before continuing?")
        box.setInformativeText("Your changes will be lost if you don’t save them.")
        box.setStandardButtons(QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Save)
        result = box.exec()
        if result == QMessageBox.Save:
            return self.save_document()
        if result == QMessageBox.Discard:
            return True
        return False

    # -- recent files ------------------------------------------------------

    def _add_recent(self, path: Path) -> None:
        recent = [str(p) for p in (self.settings.get("recent_files") or [])]
        entry = str(path.resolve())
        recent = [p for p in recent if p != entry]
        recent.insert(0, entry)
        self.settings.set("recent_files", recent[:10])
        self._rebuild_recent_menu()
        self.settings.save()

    def _rebuild_recent_menu(self) -> None:
        if not hasattr(self, "recent_menu"):
            return
        self.recent_menu.clear()
        recent = [p for p in (self.settings.get("recent_files") or []) if Path(p).is_file()]
        if not recent:
            empty = self.recent_menu.addAction("(no recent files)")
            empty.setEnabled(False)
            return
        for entry in recent:
            action = self.recent_menu.addAction(Path(entry).name)
            action.setToolTip(entry)
            action.triggered.connect(lambda _=False, p=entry: self._open_recent(p))
        self.recent_menu.addSeparator()
        clear = self.recent_menu.addAction("Clear Recent Files")
        clear.triggered.connect(self._clear_recent)

    def _open_recent(self, path: str) -> None:
        if not self._confirm_discard():
            return
        self.load_file(Path(path))

    def _clear_recent(self) -> None:
        self.settings.set("recent_files", [])
        self._rebuild_recent_menu()
        self.settings.save()

    # -- preview / scrolling ----------------------------------------------

    def set_preview_visible(self, visible: bool) -> None:
        self.preview.setVisible(bool(visible))
        self.settings.set("preview_visible", bool(visible))
        if visible:
            self.splitter.setSizes(self._last_split_sizes or [620, 620])
            self._schedule_preview()
        self.settings.save()

    def _remember_split_sizes(self, *_args) -> None:
        sizes = self.splitter.sizes()
        if self.preview.isVisible() and len(sizes) == 2 and min(sizes) > 0:
            self._last_split_sizes = sizes

    def _on_editor_scrolled(self, _value: int) -> None:
        if not self.act_sync.isChecked() or not self.preview.isVisible():
            return
        bar = self.editor.verticalScrollBar()
        span = bar.maximum() - bar.minimum()
        self._scroll_ratio = (bar.value() - bar.minimum()) / span if span > 0 else 0.0
        self._scroll_timer.start()

    def _apply_scroll_sync(self) -> None:
        if self._preview_ready:
            self.preview_page.runJavaScript(f"window.__setScroll({self._scroll_ratio:.6f});")

    # -- editing helpers ---------------------------------------------------

    def wrap_selection(self, marker: str) -> None:
        cursor = self.editor.textCursor()
        if cursor.hasSelection():
            selected = cursor.selectedText().replace("\u2029", "\n")
            if selected.startswith(marker) and selected.endswith(marker) and len(selected) >= 2 * len(marker):
                new_text = selected[len(marker): len(selected) - len(marker)]
                start = cursor.selectionStart()
                cursor.insertText(new_text)
                cursor.setPosition(start)
                cursor.setPosition(start + len(new_text), QTextCursor.KeepAnchor)
                self.editor.setTextCursor(cursor)
                return
            new_text = f"{marker}{selected}{marker}"
            start = cursor.selectionStart()
            cursor.insertText(new_text)
            cursor.setPosition(start + len(marker))
            cursor.setPosition(start + len(marker) + len(selected), QTextCursor.KeepAnchor)
            self.editor.setTextCursor(cursor)
        else:
            cursor.insertText(marker * 2)
            cursor.movePosition(QTextCursor.PreviousCharacter, QTextCursor.MoveAnchor, len(marker))
            self.editor.setTextCursor(cursor)

    # -- exports -----------------------------------------------------------

    def _output_base(self) -> Path:
        if self.current_path is not None:
            return self.current_path.with_suffix("")
        last = self.settings.get("last_dir") or str(Path.home())
        return Path(last) / "Untitled"

    def _pdf_output_path(self) -> Path:
        return unique_output_path(self._output_base().with_suffix(".pdf"))

    def export_pdf_action(self) -> None:
        cfg = self.settings.get("pdf", {}) or {}
        out_path = self._pdf_output_path()
        dialog = PdfExportDialog(
            self,
            page_size=cfg.get("page_size", "A4"),
            margin_mm=float(cfg.get("margin_mm", 18)),
            page_numbers=bool(cfg.get("page_numbers", False)),
            out_path=out_path,
        )
        if dialog.exec() != QDialog.Accepted:
            return
        page_size, margin_mm, page_numbers = dialog.values()
        cfg = {"page_size": page_size, "margin_mm": margin_mm, "page_numbers": page_numbers}
        self.settings.set("pdf", cfg)
        self.settings.save()
        out_path = self._pdf_output_path()

        QApplication.setOverrideCursor(Qt.WaitCursor)
        self.statusBar().showMessage(f"Exporting PDF to {out_path.name}…")
        try:
            export_pdf(
                self.editor.toPlainText(),
                out_path,
                base_dir=self._document_dir(),
                theme=self.settings.get("theme", "GitHub"),
                page_size=page_size,
                margin_mm=margin_mm,
                page_numbers=page_numbers,
                title=self.current_path.stem if self.current_path else "Untitled",
                auto_toc=bool(self.act_auto_toc.isChecked()),
            )
        except Exception as exc:  # pragma: no cover - UI error path
            QApplication.restoreOverrideCursor()
            self.statusBar().showMessage("PDF export failed", 5000)
            QMessageBox.critical(self, "PDF export failed", str(exc))
            return
        QApplication.restoreOverrideCursor()
        self.statusBar().showMessage(f"PDF exported: {out_path}", 6000)
        self._notify_export(out_path, "PDF")

    def export_html_action(self) -> None:
        out_path = unique_output_path(self._output_base().with_suffix(".html"))
        cfg = self.settings.get("pdf", {}) or {}
        try:
            export_html(
                self.editor.toPlainText(),
                out_path,
                base_dir=self._document_dir(),
                theme=self.settings.get("theme", "GitHub"),
                title=self.current_path.stem if self.current_path else "Untitled",
                auto_toc=bool(self.act_auto_toc.isChecked()),
                page_size=cfg.get("page_size", "A4"),
                margin_mm=float(cfg.get("margin_mm", 18)),
            )
        except Exception as exc:  # pragma: no cover - UI error path
            QMessageBox.critical(self, "HTML export failed", str(exc))
            return
        self.statusBar().showMessage(f"HTML exported: {out_path}", 6000)
        self._notify_export(out_path, "HTML")

    def _notify_export(self, path: Path, kind: str) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle(f"{kind} exported")
        box.setText(f"{kind} saved to:\n{path}")
        show_button = box.addButton("Show in Folder", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Ok)
        box.exec()
        if box.clickedButton() is show_button:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    # -- misc UI -----------------------------------------------------------

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            f"About {APP_NAME}",
            f"<h3>{APP_NAME} {VERSION}</h3>"
            "<p>A local-first Markdown editor with live preview and "
            "print-ready PDF / standalone HTML export.</p>"
            "<p><b>Fully offline.</b> No accounts, no telemetry, no network requests.</p>"
            f"<p>Built with PySide6 + Qt WebEngine.<br>"
            f'<a href="{REPO_URL}">{REPO_URL}</a></p>'
            "<p style='color:#666'>Shortcuts: Ctrl+N/O/S, Ctrl+E (PDF), "
            "Ctrl+Shift+E (HTML), Ctrl+B/I, F5.</p>",
        )

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        _set_titlebar_dark(self, bool(self.act_dark.isChecked()))

    def dragEnterEvent(self, event):  # noqa: N802
        mime = event.mimeData()
        if mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile() and url.toLocalFile().lower().endswith(TEXT_EXTENSIONS):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event):  # noqa: N802
        for url in event.mimeData().urls():
            if url.isLocalFile():
                path = Path(url.toLocalFile())
                if path.suffix.lower() in TEXT_EXTENSIONS:
                    if self._confirm_discard():
                        self.load_file(path)
                    event.acceptProposedAction()
                    return
        event.ignore()

    def closeEvent(self, event):  # noqa: N802
        if not self._closing_ok:
            if not self._confirm_discard():
                event.ignore()
                return
            self._closing_ok = True
        self._save_window_state()
        super().closeEvent(event)

    def _save_window_state(self) -> None:
        self._remember_split_sizes()
        normal = self.normalGeometry() if self.isMaximized() else self.geometry()
        self.settings.set(
            "window",
            {
                "x": normal.x(),
                "y": normal.y(),
                "w": normal.width(),
                "h": normal.height(),
                "maximized": self.isMaximized(),
            },
        )
        if self.preview.isVisible():
            self.settings.set("splitter", self._last_split_sizes)
        self.settings.set("theme", self.settings.get("theme", "GitHub"))
        self.settings.set("preview_visible", self.act_toggle_preview.isChecked())
        self.settings.set("sync_scroll", self.act_sync.isChecked())
        self.settings.set("auto_toc", self.act_auto_toc.isChecked())
        self.settings.set("dark_mode", self.act_dark.isChecked())
        self.settings.save()


def _set_titlebar_dark(window: QMainWindow, dark: bool) -> None:
    """Match the Windows title bar to the app theme (best effort)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        hwnd = int(window.winId())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE, older builds
            result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
            )
            if result == 0:
                break
    except Exception:
        pass


def apply_app_style(app: QApplication | None, dark: bool) -> None:
    if app is None:
        return
    palette = QPalette()
    if dark:
        palette.setColor(QPalette.Window, QColor("#24262b"))
        palette.setColor(QPalette.WindowText, QColor("#e4e6eb"))
        palette.setColor(QPalette.Base, QColor("#1e1f22"))
        palette.setColor(QPalette.AlternateBase, QColor("#2c2f35"))
        palette.setColor(QPalette.Text, QColor("#e4e6eb"))
        palette.setColor(QPalette.Button, QColor("#2c2f35"))
        palette.setColor(QPalette.ButtonText, QColor("#e4e6eb"))
        palette.setColor(QPalette.Highlight, QColor("#1f6feb"))
        palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
        palette.setColor(QPalette.ToolTipBase, QColor("#1e2024"))
        palette.setColor(QPalette.ToolTipText, QColor("#e4e6eb"))
        palette.setColor(QPalette.PlaceholderText, QColor("#8b949e"))
        palette.setColor(QPalette.Disabled, QPalette.Text, QColor("#7d838c"))
        palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#7d838c"))
        app.setPalette(palette)
        app.setStyleSheet(DARK_QSS)
    else:
        # An explicit light palette: Fusion otherwise follows the OS dark theme.
        palette.setColor(QPalette.Window, QColor("#f3f4f6"))
        palette.setColor(QPalette.WindowText, QColor("#1b1b1b"))
        palette.setColor(QPalette.Base, QColor("#ffffff"))
        palette.setColor(QPalette.AlternateBase, QColor("#f7f8fa"))
        palette.setColor(QPalette.Text, QColor("#1b1b1b"))
        palette.setColor(QPalette.Button, QColor("#f3f4f6"))
        palette.setColor(QPalette.ButtonText, QColor("#1b1b1b"))
        palette.setColor(QPalette.Highlight, QColor("#1f6feb"))
        palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
        palette.setColor(QPalette.ToolTipBase, QColor("#ffffdc"))
        palette.setColor(QPalette.ToolTipText, QColor("#1b1b1b"))
        palette.setColor(QPalette.PlaceholderText, QColor("#8b949e"))
        palette.setColor(QPalette.Disabled, QPalette.Text, QColor("#9aa0a6"))
        palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#9aa0a6"))
        app.setPalette(palette)
        app.setStyleSheet(LIGHT_QSS)


def _install_crash_log() -> None:
    def hook(exc_type, exc_value, exc_tb):
        try:
            path = settings_path().parent / "error.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write("".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
                handle.write("\n")
        except OSError:
            pass
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = hook


def _run_selftest(window: "MainWindow", out_path: Path) -> None:
    """Headless-ish verification used by the packaging smoke test."""
    script = (
        "JSON.stringify({"
        "len: (document.getElementById('content') || {}).innerHTML ? "
        "document.getElementById('content').innerHTML.length : 0,"
        "imgs: Array.from(document.images).map(function (i) { return i.naturalWidth; }),"
        "h1: ((document.querySelector('h1') || {}).textContent || '')"
        "})"
    )

    def collect(value) -> None:
        dom = value or ""
        payload = {
            "app": APP_NAME,
            "version": VERSION,
            "title": window.windowTitle(),
            "dom": dom,
            "preview_ok": '"len"' in dom and not dom.startswith('{"len":0'),
            "ok": bool(window.isVisible()) and '"len"' in dom and not dom.startswith('{"len":0'),
        }
        try:
            out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except OSError:
            pass
        window._closing_ok = True
        window.close()
        QApplication.instance().quit()

    QTimer.singleShot(3000, lambda: window.preview_page.runJavaScript(script, collect))


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    _install_crash_log()
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setStyle("Fusion")
    app.setWindowIcon(make_app_icon())

    settings = Settings()
    window = MainWindow(settings)
    window.show()

    selftest_path: Path | None = None
    if "--selftest" in argv:
        index = argv.index("--selftest")
        if index + 1 < len(argv):
            selftest_path = Path(argv[index + 1])

    if len(argv) > 1 and not argv[1].startswith("--"):
        candidate = Path(argv[1])
        if candidate.is_file() and candidate.suffix.lower() in TEXT_EXTENSIONS:
            window.load_file(candidate)

    if selftest_path is not None:
        _run_selftest(window, selftest_path)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
