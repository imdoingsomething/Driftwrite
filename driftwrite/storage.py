"""Turning a Document into files on disk."""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape

FILE_TYPES = [".md", ".txt", ".docx"]
DEFAULT_PATTERN = "%Y-%m-%d-%H%M"
PATTERN_PRESETS = [
    ("Timestamp  (2026-12-13-2229)", "%Y-%m-%d-%H%M"),
    ("Date only  (2026-12-13)", "%Y-%m-%d"),
    ("Journal  (journal-2026-12-13-2229)", "journal-%Y-%m-%d-%H%M"),
]

_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def sanitize_stem(stem: str) -> str:
    stem = _BAD.sub("-", stem).strip().strip(".")
    return stem or "untitled"


def stem_from_pattern(pattern: str, now: Optional[datetime] = None) -> str:
    try:
        return sanitize_stem((now or datetime.now()).strftime(pattern))
    except (ValueError, TypeError):
        return sanitize_stem((now or datetime.now()).strftime(DEFAULT_PATTERN))


def unique_stem(folder: Path, stem: str, ext: str) -> str:
    candidate, n = stem, 1
    while (folder / (candidate + ext)).exists():
        n += 1
        candidate = f"{stem}-{n}"
    return candidate


# ---------------------------------------------------------------- renderers

def render_text(blocks: list[tuple], md: bool) -> bytes:
    out: list[str] = []
    for b in blocks:
        if b[0] == "line":
            out.append(b[1] + "\n")
        elif md:
            # Obsidian-style callout at the point the line was pulled out.
            quoted = "\n".join("> " + t for t in (b[2] or "").split("\n"))
            out.append(f"\n> [!pin] {b[1]}\n{quoted}\n\n")
        else:
            out.append(f"[{b[1]}] {b[2]}\n")
    text = "".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text) if md else text
    return text.encode("utf-8")


def render_docx(blocks: list[tuple]) -> bytes:
    """A minimal but valid Word document (standard library only)."""

    def para(text: str, italic: bool = False) -> str:
        if not text:
            return "<w:p/>"
        rpr = "<w:rPr><w:i/></w:rPr>" if italic else ""
        ppr = '<w:pPr><w:ind w:left="720"/></w:pPr>' if italic else ""
        return (f'<w:p>{ppr}<w:r>{rpr}<w:t xml:space="preserve">'
                f"{escape(text)}</w:t></w:r></w:p>")

    body = []
    for b in blocks:
        if b[0] == "line":
            body.append(para(b[1]))
        else:
            body.append(para(f"{b[1]}: {b[2]}", italic=True))
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:document xmlns:w="{ns}"><w:body>{"".join(body)}'
                '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
                '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
                'w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>'
                "</w:body></w:document>")
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
        'officedocument.wordprocessingml.document.main+xml"/></Types>')
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)
    return buf.getvalue()


def render(blocks: list[tuple], ext: str) -> bytes:
    if ext == ".docx":
        return render_docx(blocks)
    return render_text(blocks, md=(ext == ".md"))


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".driftwrite-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# -------------------------------------------------------------------- saver

class Saver:
    """Owns the current file's name/location.  The file appears on disk with
    the first real text, and is rewritten whole every time (files are tiny)."""

    def __init__(self, folder: str, ext: str, pattern: str):
        self.folder = Path(folder).expanduser()
        self.ext = ext
        self.stem = stem_from_pattern(pattern)

    @property
    def path(self) -> Path:
        return self.folder / (self.stem + self.ext)

    def save(self, doc) -> bool:
        """Write the document.  Returns True if something was written."""
        if not self.path.exists():
            if not doc.has_content():
                return False
            self.stem = unique_stem(self.folder, self.stem, self.ext)
        write_atomic(self.path, render(doc.blocks(), self.ext))
        return True

    def rename(self, new_stem: str) -> Path:
        new_stem = sanitize_stem(new_stem)
        if new_stem == self.stem:
            return self.path
        new = self.folder / (new_stem + self.ext)
        if new.exists():
            raise FileExistsError(f"{new.name} already exists")
        if self.path.exists():
            os.rename(self.path, new)
        self.stem = new_stem
        return new

    def change_ext(self, ext: str, doc) -> None:
        old = self.path
        self.ext = ext
        if old.exists():
            if self.path.exists():
                self.stem = unique_stem(self.folder, self.stem, ext)
            self.save(doc)
            if old != self.path:
                old.unlink(missing_ok=True)

    def change_folder(self, folder: str, doc) -> None:
        old = self.path
        self.folder = Path(folder).expanduser()
        if old.exists():
            self.stem = unique_stem(self.folder, self.stem, self.ext)
            self.save(doc)
            old.unlink(missing_ok=True)


def open_with_default_app(path: Path) -> bool:
    for cmd in (["xdg-open"], ["gio", "open"]):
        if shutil.which(cmd[0]):
            subprocess.Popen(cmd + [str(path)], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            return True
    return False
