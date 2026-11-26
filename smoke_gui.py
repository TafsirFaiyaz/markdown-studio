"""GUI smoke test: launch the real window, verify the preview + debounce, close it.

Run:  python smoke_gui.py
Exit code 0 means the window opened, Markdown (including a relative image)
rendered in the preview, typing updated the preview within the debounce window,
and the app closed cleanly.
"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="ms_smoke_"))
os.environ["MARKDOWN_STUDIO_SETTINGS"] = str(TMP / "settings.json")

from PySide6.QtCore import QTimer, Qt  # noqa: E402
from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
app = QApplication(sys.argv)
app.setStyle("Fusion")

import markdown_studio as ms  # noqa: E402

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAM0lEQVR42mNkYPhfz0AEYBxVSF+F"
    "jIyM/xkYGP4zMjL+Z2Rk/M/AwPCfkZHxPwMDAwMAHqQJ/8fL5s8AAAAASUVORK5CYII="
)
DOC = TMP / "note.md"
(DOC.parent / "images").mkdir(parents=True, exist_ok=True)
(DOC.parent / "images" / "dot.png").write_bytes(PNG)
DOC.write_text(
    "# Smoke Test Note\n\n"
    "## Section One\n\nHello **world**.\n\n"
    "![dot](images/dot.png)\n\n"
    "## Section Two\n\n```python\nprint('hi')\n```\n\n"
    "## Section Three\n\n- [x] task\n",
    encoding="utf-8",
)

window = ms.MainWindow(ms.Settings())
window.show()
window.load_file(DOC)

result: dict = {}
typed_at = {"t": 0.0}

DOM_SCRIPT = (
    "JSON.stringify({len: document.getElementById('content').innerHTML.length,"
    " imgs: Array.from(document.images).map(function(i){return i.naturalWidth;}),"
    " h1: (document.querySelector('h1')||{}).textContent || '',"
    " marker: document.body.innerText.indexOf('LIVE_MARKER') !== -1})"
)


def step1() -> None:
    result["title"] = window.windowTitle()
    window.preview_page.runJavaScript(DOM_SCRIPT, step2)


def step2(value) -> None:
    result["dom"] = value
    window.editor.moveCursor(QTextCursor.End)
    window.editor.insertPlainText("\n\n## Live Update\n\nLIVE_MARKER\n")
    typed_at["t"] = time.monotonic()
    QTimer.singleShot(25, poll_marker)


def poll_marker() -> None:
    if time.monotonic() - typed_at["t"] > 2.0:
        result["dom2"] = '{"marker":false}'
        result["debounce_ms"] = 2000
        QTimer.singleShot(100, step5)
        return
    window.preview_page.runJavaScript(
        "JSON.stringify({marker: document.body.innerText.indexOf('LIVE_MARKER') !== -1,"
        " imgs: Array.from(document.images).map(function(i){return i.naturalWidth;})})",
        on_marker,
    )


def on_marker(value) -> None:
    dom2 = (value or "").replace(" ", "")
    if '"marker":true' in dom2:
        result["dom2"] = value
        result["debounce_ms"] = int((time.monotonic() - typed_at["t"]) * 1000)
        QTimer.singleShot(100, step5)
    else:
        QTimer.singleShot(25, poll_marker)


def step5() -> None:
    window._closing_ok = True
    window.close()
    app.quit()


QTimer.singleShot(3500, step1)
app.exec()

dom = (result.get("dom") or "").replace(" ", "")
dom2 = (result.get("dom2") or "").replace(" ", "")
print("window title:", result.get("title"))
print("initial dom: ", result.get("dom"))
print("after typing:", result.get("dom2"))
print("elapsed after keystroke (ms):", result.get("debounce_ms"))

ok = (
    result.get("title", "").startswith("note.md")
    and '"h1":"smoketestnote"' in dom.lower()
    and '"imgs":[16]' in dom
    and '"marker":true' in dom2
    and result.get("debounce_ms", 9999) <= 1000
)
print("SMOKE:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
