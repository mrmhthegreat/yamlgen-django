"""Deterministic file writing.

Never overwrites migrations or user-editable files; every file ends with a
newline.
"""

from __future__ import annotations

import re
from pathlib import Path

TEMPLATES_DIR = Path(__file__).parent / "templates"

# files that are never overwritten if they already exist (user-editable)
WRITE_ONCE = {
    ".env.example",
    "requirements.txt",
}


class Writer:
    """Writes rendered files and records what happened to each."""

    def __init__(self, root: Path, force: bool = False):
        self.root = root
        self.force = force
        self.written: list[Path] = []
        self.skipped: list[Path] = []
        self.outdated: list[Path] = []
        self.log: list[str] = []

    def write(self, rel_path: str | Path, content: str) -> Path:
        path = self.root / rel_path
        rel = str(rel_path).replace("\\", "/")
        if content and not content.endswith("\n"):
            content += "\n"
        exists = path.exists()
        same = exists and path.read_text(encoding="utf-8") == content
        migration = "/migrations/" in rel
        if exists and not same and (migration or (rel in WRITE_ONCE and not self.force)):
            self.skipped.append(path)
            if not migration:
                self.outdated.append(path)
            self.log.append(f"keep  {rel}")
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        if same:
            self.skipped.append(path)
            self.log.append(f"same  {rel_path}")
            return path
        path.write_text(content, encoding="utf-8", newline="\n")
        self.written.append(path)
        self.log.append(f"write {rel_path}")
        return path


def normalize_py(text: str) -> str:
    """Cosmetic cleanup: trailing spaces, blank-line runs, PEP8 class spacing."""
    text = re.sub(r"[ \t]+$", "", text, flags=re.M)
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    text = _pep8_blank_lines(text)
    return text


def _pep8_blank_lines(text: str) -> str:
    """Two blank lines before top-level definitions, one before methods.

    Definitions stay attached to their decorators, and a section banner
    (three comment lines) stays in one piece.
    """
    out: list[str] = []
    for line in text.split("\n"):
        top = line.startswith(("class ", "def ", "@", "# -----"))
        method = line.startswith(("    def ", "    @", "    class "))
        previous = next((o for o in reversed(out) if o.strip()), "")
        if previous and (top or method) and not previous.lstrip().startswith(("@", "#")):
            while not out[-1].strip():
                out.pop()
            if top:
                out += ["", ""]
            elif not previous.startswith("class "):
                out.append("")
        out.append(line)
    return "\n".join(out)
