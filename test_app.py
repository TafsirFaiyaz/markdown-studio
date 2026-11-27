"""Headless test-suite for Markdown Studio.

Run:  python -m pytest test_app.py -v
The PDF test renders through Qt WebEngine, so it needs a desktop session
(Windows) just like the app itself.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
from pathlib import Path

import pytest

import markdown_studio as ms
from PySide6.QtGui import QTextCursor

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAM0lEQVR42mNkYPhfz0AEYBxVSF+F"
    "jIyM/xkYGP4zMjL+Z2Rk/M/AwPCfkZHxPwMDAwMAHqQJ/8fL5s8AAAAASUVORK5CYII="
)

SAMPLE_MD = """# Sample Note

## Introduction

Some **bold** text, a [link](#introduction), and `inline code`.

## Features

| Feature | Works |
| --- | --- |
| Tables | yes |

- [x] done
- [ ] todo

## Code

```python
def add(a, b):
    return a + b
```

Footnote here.[^1]

[^1]: The footnote text.
"""


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    yield app


# ---------------------------------------------------------------------------
# Markdown -> HTML
# ---------------------------------------------------------------------------


def test_markdown_conversion():
    body, toc = ms.render_markdown(SAMPLE_MD, auto_toc=True)
    assert '<h1 id="sample-note">' in body
    assert "<table>" in body and "<th>Feature</th>" in body
    assert 'class="task-list"' in body
    assert "highlight" in body and "def" in body
    assert 'class="footnote"' in body
    assert 'class="toc"' in body and "#introduction" in toc
    assert "<strong>bold</strong>" in body


def test_auto_toc_can_be_disabled():
    body, _ = ms.render_markdown(SAMPLE_MD, auto_toc=False)
    assert 'class="toc"' not in body


def test_explicit_toc_marker_is_honoured():
    text = "# Title\n\n## One\n\n## Two\n\n## Three\n\n[TOC]\n"
    body, _ = ms.render_markdown(text, auto_toc=True)
    assert body.count('class="toc"') == 1


def test_derive_title_and_word_count():
    assert ms.derive_title("# Hello **World**\n\ntext") == "Hello World"
    assert ms.derive_title("no heading here", fallback="note") == "note"
    assert ms.word_count("one two\nthree\tfour") == 4


# ---------------------------------------------------------------------------
# Standalone HTML export
# ---------------------------------------------------------------------------


def test_standalone_html_embeds_css_and_base64_image(tmp_path: Path):
    (tmp_path / "images").mkdir()
    image_path = tmp_path / "images" / "dot.png"
    image_path.write_bytes(PNG_BYTES)
    md_text = "# Picture note\n\n## Section\n\n![dot](images/dot.png)\n\nText.\n"

    html_doc = ms.build_standalone_html(
        md_text, base_dir=tmp_path, theme="Academic", title="Picture note"
    )

    assert html_doc.startswith("<!DOCTYPE html>")
    assert "<style>" in html_doc
    assert "<link" not in html_doc.lower()
    assert "data:image/png;base64," in html_doc
    assert "src=\"images/dot.png\"" not in html_doc
    assert "Academic" not in html_doc or "Cambria" in html_doc  # theme CSS embedded
    # No external resource references at all.
    assert not re.search(r'<(?:script|link|img)[^>]+(?:src|href)="https?://', html_doc, re.I)

    out = ms.export_html(md_text, tmp_path / "note.html", base_dir=tmp_path, theme="Academic")
    written = out.read_text(encoding="utf-8")
    assert written == html_doc
    assert out.exists() and out.stat().st_size > 1000


def test_standalone_html_keeps_missing_image_reference(tmp_path: Path):
    md_text = "# Missing\n\n![nope](nope.png)\n"
    html_doc = ms.build_standalone_html(md_text, base_dir=tmp_path)
    assert 'src="nope.png"' in html_doc
    assert "data:image" not in html_doc


# ---------------------------------------------------------------------------
# Output naming
# ---------------------------------------------------------------------------


def test_output_name_collisions(tmp_path: Path):
    base = tmp_path / "note.pdf"
    assert ms.unique_output_path(base) == base
    base.write_bytes(b"pdf")
    first = ms.unique_output_path(base)
    assert first.name == "note_1.pdf"
    first.write_bytes(b"pdf")
    second = ms.unique_output_path(base)
    assert second.name == "note_2.pdf"
    assert not second.exists()

    html_base = tmp_path / "note.html"
    html_base.write_text("x", encoding="utf-8")
    assert ms.unique_output_path(html_base).name == "note_1.html"


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


def test_settings_round_trip(tmp_path: Path):
    path = tmp_path / "cfg" / "settings.json"
    settings = ms.Settings(path)
    assert settings.get("theme") == "GitHub"
    assert settings.get("pdf")["page_size"] == "A4"

    settings.set("theme", "Academic")
    settings.set("dark_mode", True)
    settings.set("splitter", [700, 500])
    settings.set("pdf", {"page_size": "Letter", "margin_mm": 22.5, "page_numbers": True})
    settings.set("window", {"x": 10, "y": 20, "w": 1100, "h": 700, "maximized": False})
    settings.save()

    assert path.exists()
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["theme"] == "Academic"

    reloaded = ms.Settings(path)
    assert reloaded.get("theme") == "Academic"
    assert reloaded.get("dark_mode") is True
    assert reloaded.get("splitter") == [700, 500]
    assert reloaded.get("pdf")["page_size"] == "Letter"
    assert reloaded.get("pdf")["margin_mm"] == 22.5
    assert reloaded.get("pdf")["page_numbers"] is True
    assert reloaded.get("window")["w"] == 1100
    # Defaults that were not written survive the round-trip.
    assert reloaded.get("auto_toc") is True


def test_settings_tolerates_corrupt_file(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    settings = ms.Settings(path)
    assert settings.get("theme") == "GitHub"
    settings.set("theme", "Clean")
    settings.save()
    assert ms.Settings(path).get("theme") == "Clean"


# ---------------------------------------------------------------------------
# Main window behaviour (needs Qt WebEngine, runs without showing the window)
# ---------------------------------------------------------------------------


def test_unsaved_changes_prompt_blocks_new_and_close(qapp, tmp_path: Path, monkeypatch):
    window = ms.MainWindow(ms.Settings(tmp_path / "settings.json"))
    try:
        window.editor.setPlainText("# Draft\n\ntext")
        window.editor.document().setModified(True)
        assert window.editor.document().isModified()

        # Cancel: nothing is discarded, New does nothing.
        monkeypatch.setattr(ms.QMessageBox, "exec", lambda self: ms.QMessageBox.Cancel)
        assert window._confirm_discard() is False
        window.new_document()
        assert window.editor.toPlainText() == "# Draft\n\ntext"

        # Discard: New clears the document.
        monkeypatch.setattr(ms.QMessageBox, "exec", lambda self: ms.QMessageBox.Discard)
        assert window._confirm_discard() is True
        window.new_document()
        assert window.editor.toPlainText() == ""
        assert not window.editor.document().isModified()
    finally:
        window._closing_ok = True
        window.close()


def test_unsaved_changes_save_button_saves_file(qapp, tmp_path: Path, monkeypatch):
    target = tmp_path / "saved.md"
    window = ms.MainWindow(ms.Settings(tmp_path / "settings.json"))
    try:
        window.editor.setPlainText("# Save me\n")
        window.editor.document().setModified(True)
        monkeypatch.setattr(ms.QMessageBox, "exec", lambda self: ms.QMessageBox.Save)
        monkeypatch.setattr(ms.QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
        assert window._confirm_discard() is True
        assert target.read_text(encoding="utf-8") == "# Save me\n"
        assert not window.editor.document().isModified()
        assert window.current_path == target
    finally:
        window._closing_ok = True
        window.close()


def test_bold_italic_wrapping(qapp, tmp_path: Path):
    window = ms.MainWindow(ms.Settings(tmp_path / "settings.json"))
    try:
        window.editor.setPlainText("hello world")
        cursor = window.editor.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(5, QTextCursor.KeepAnchor)
        window.editor.setTextCursor(cursor)

        window.wrap_selection("**")
        assert window.editor.toPlainText() == "**hello** world"

        # Selecting the wrapped text and wrapping again unwraps it.
        cursor = window.editor.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(9, QTextCursor.KeepAnchor)
        window.editor.setTextCursor(cursor)
        window.wrap_selection("**")
        assert window.editor.toPlainText() == "hello world"

        # No selection: insert markers and leave the cursor inside them.
        cursor = window.editor.textCursor()
        cursor.setPosition(0)
        window.editor.setTextCursor(cursor)
        window.wrap_selection("*")
        assert window.editor.toPlainText() == "**hello world"
        assert window.editor.textCursor().position() == 1
    finally:
        window._closing_ok = True
        window.close()


def test_toolbar_and_shortcuts_exist(qapp, tmp_path: Path):
    window = ms.MainWindow(ms.Settings(tmp_path / "settings.json"))
    try:
        assert window.act_export_pdf.shortcut().toString() == "Ctrl+E"
        assert window.act_export_html.shortcut().toString() == "Ctrl+Shift+E"
        assert window.act_bold.shortcut().toString() == "Ctrl+B"
        assert window.act_italic.shortcut().toString() == "Ctrl+I"
        assert window.act_refresh.shortcut().toString() == "F5"
        assert window.act_save.shortcut().toString() == "Ctrl+S"
        assert window.theme_combo.count() >= 3
        assert window.windowTitle().endswith("Markdown Studio")
    finally:
        window._closing_ok = True
        window.close()


# ---------------------------------------------------------------------------
# PDF export (Qt WebEngine)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def pdf_note(tmp_path_factory) -> tuple[Path, str]:
    folder = tmp_path_factory.mktemp("pdfnote")
    (folder / "images").mkdir()
    (folder / "images" / "dot.png").write_bytes(PNG_BYTES)
    md_text = SAMPLE_MD + "\n![dot](images/dot.png)\n"
    (folder / "note.md").write_text(md_text, encoding="utf-8")
    return folder, md_text


def test_pdf_export(qapp, pdf_note, tmp_path: Path):
    fitz = pytest.importorskip("fitz")
    folder, md_text = pdf_note
    out = ms.unique_output_path(tmp_path / "note.pdf")
    result = ms.export_pdf(
        md_text,
        out,
        base_dir=folder,
        theme="GitHub",
        page_size="A4",
        margin_mm=18,
        page_numbers=False,
    )
    assert result.exists() and result.stat().st_size > 1000

    doc = fitz.open(result)
    try:
        assert doc.page_count >= 1
        text = " ".join(page.get_text() for page in doc)
        normalized = re.sub(r"\s+", " ", text)
        assert "Sample Note" in normalized
        assert "Introduction" in normalized
        assert "The footnote text" in normalized
        rect = doc[0].rect
        assert abs(rect.width - 595) < 4 and abs(rect.height - 842) < 4  # A4
        assert len(doc[0].get_images()) >= 1  # relative image made it into the PDF
    finally:
        doc.close()


def test_pdf_export_letter_with_page_numbers(qapp, pdf_note, tmp_path: Path):
    fitz = pytest.importorskip("fitz")
    folder, md_text = pdf_note
    out = tmp_path / "letter.pdf"
    ms.export_pdf(
        md_text,
        out,
        base_dir=folder,
        theme="Academic",
        page_size="Letter",
        margin_mm=20,
        page_numbers=True,
    )
    doc = fitz.open(out)
    try:
        assert doc.page_count >= 1
        rect = doc[0].rect
        assert abs(rect.width - 612) < 4 and abs(rect.height - 792) < 4  # Letter
        text = " ".join(page.get_text() for page in doc)
        normalized = re.sub(r"\s+", " ", text)
        # The body stays vector text; only a small overlay adds the numbers.
        assert "Sample Note" in normalized
        assert "The footnote text" in normalized
        assert str(doc.page_count) in normalized
    finally:
        doc.close()
