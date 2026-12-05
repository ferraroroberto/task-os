"""An arrow or geometric-shape character in UI copy stands in for an icon; the
design system draws icons from Lucide only. Scans the app's own HTML text and JS
string literals — comments are not rendered, vendored files are not ours to edit.
"""

from __future__ import annotations

import re
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parents[2] / "app" / "webapp" / "static"

_GLYPH = re.compile("[\u2190-\u21ff\u25a0-\u25ff]")
# comments are matched first so a quote inside one never opens a "string"
_JS_TOKEN = re.compile(
    r"""//[^\n]*|/\*.*?\*/|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`""",
    re.S,
)
_HTML_NOT_TEXT = re.compile(r"<!--.*?-->|<(script|style)\b.*?</\1>|<[^>]*>", re.S | re.I)


def _own_files(pattern: str) -> list[Path]:
    return [p for p in sorted(STATIC_DIR.rglob(pattern))
            if not {"_vendored", "vendor"} & set(p.relative_to(STATIC_DIR).parts)]


def test_ui_copy_draws_no_arrow_or_shape_characters() -> None:
    found: list[str] = []
    for path in _own_files("*.js"):
        source = path.read_text(encoding="utf-8")
        for token in _JS_TOKEN.finditer(source):
            text = token.group()
            if not text.startswith("/") and _GLYPH.search(text):
                line = source.count("\n", 0, token.start()) + 1
                found.append(f"{path.relative_to(STATIC_DIR).as_posix()}:{line} {text}")
    for path in _own_files("*.html"):
        # blanked, not removed, so the line numbers stay the file's
        source = _HTML_NOT_TEXT.sub(lambda m: "\n" * m.group().count("\n"), path.read_text(encoding="utf-8"))
        found += [f"{path.name}:{n}" for n, line in enumerate(source.splitlines(), 1) if _GLYPH.search(line)]
    assert not found, "use a Lucide glyph or words:\n" + "\n".join(found)
