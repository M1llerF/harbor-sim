"""Checks the plain text rules: no semicolons, long dashes, arrows, curly quotes or the like.

    python -m harbor_sim.tools.check_text [file or folder ...]

It reads the comments, docstrings and strings of the code, the docs and the voice files.
Code samples in the docs, command line flags and minus signs are allowed.
Exit code 0 if nothing was found, 1 otherwise."""

from __future__ import annotations

import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from pathlib import Path
from typing import Iterator, NamedTuple

REPO = Path(__file__).resolve().parents[2]
CODE = {".py"}
NATIVE = {".cpp", ".hpp"}
DOCS = {".md", ".txt", ".toml"}
# Allowed beyond ASCII: accented letters, and minus, times, plus-minus, micro and degree.
TYPOGRAPHY = [
    ("long dash", re.compile(r"[\u2010-\u2015]")),
    ("curly quote", re.compile(r"[\u2018-\u201f\u00ab\u00bb]")),
    ("arrow", re.compile(r"[\u2190-\u21ff\u25b2-\u25c5\u27f0-\u27ff\u2900-\u297f]")),
    ("special character", re.compile(r"[^\x00-\x7f\u00b0\u00b1\u00b5\u00c0-\u024f\u2212"
                                     r"\u2010-\u201f\u00ab\u00bb\u2190-\u21ff\u25b2-\u25c5\u27f0-\u27ff\u2900-\u297f]")),
]
PROSE = [
    ("semicolon", re.compile(r";")),
    ("double hyphen", re.compile(r"(?<![-\w])--(?![-\w])|\w--(?=\s|$)|\w--\w")),
    ("arrow", re.compile(r"(?<![-<])--?>|=>|<--?(?!-)(?=\s)")),
]
CODE_SAMPLE = re.compile(r"\) -> \w+|python -m .*")
SENTENCE = re.compile(r"[A-Za-z]{2,}[,;]? +[A-Za-z(]")


class Finding(NamedTuple):
    path: str
    line: int
    kind: str
    text: str


def text_of_python(source: str) -> Iterator[tuple[int, str, bool]]:
    """Yields (line, text, is it prose) for every comment, docstring and string."""
    tree = ast.parse(source)
    prose, inside = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            inside.update(id(part) for part in ast.walk(node) if part is not node)
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr):
            prose.add(id(body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(part.value if isinstance(part, ast.Constant) else "0" for part in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in inside:
            text = node.value
        else:
            continue
        is_prose = id(node) in prose or bool(SENTENCE.search(text))
        for offset, line in enumerate(text.split("\n")):
            yield node.lineno + offset, line, is_prose
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            yield token.start[0], token.string, True


def text_of_native(source: str) -> Iterator[tuple[int, str, bool]]:
    for number, line in enumerate(source.split("\n"), 1):
        _, slashes, comment = line.partition("//")
        if slashes:
            yield number, comment, True


def text_of_doc(source: str) -> Iterator[tuple[int, str, bool]]:
    in_code = False
    for number, line in enumerate(source.split("\n"), 1):
        if line.lstrip().startswith("```"):
            in_code = not in_code
        elif in_code:
            yield number, line, False
        elif not re.fullmatch(r"[\s|:-]*", line):
            yield number, re.sub(r"`[^`]*`", "", line), True


def text_of_json(source: str) -> Iterator[tuple[int, str, bool]]:
    json.loads(source)
    for number, line in enumerate(source.split("\n"), 1):
        yield number, line.replace("\\u", "u"), True


def reader_of(path: Path):
    if path.suffix in CODE:
        return text_of_python
    if path.suffix in NATIVE:
        return text_of_native
    if path.suffix in DOCS:
        return text_of_doc
    if path.suffix == ".json" and path.parent.name == "voices":
        return text_of_json
    return None


def check(path: Path) -> list[Finding]:
    found = set()
    for line, text, is_prose in reader_of(path)(path.read_text(encoding="utf-8")):
        text = CODE_SAMPLE.sub(" ", text)
        for kind, pattern in TYPOGRAPHY + (PROSE if is_prose else []):
            if pattern.search(text):
                found.add(Finding(path.as_posix(), line, kind, re.sub(r"[^ -~]", "?", text.strip())[:110]))
    return sorted(found)


def tracked_files() -> list[Path]:
    names = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True).stdout
    return [REPO / name for name in names.decode("utf-8").split("\0") if name]


def main(argv: list[str] | None = None) -> int:
    args = [Path(name).resolve() for name in (sys.argv[1:] if argv is None else argv)]
    files = [path for path in tracked_files() if reader_of(path) and path.exists()]
    if args:
        files = [path for path in files if any(path == arg or arg in path.parents for arg in args)]
    findings = [finding for path in files for finding in check(path)]
    for path, line, kind, text in findings:
        print(f"{Path(path).relative_to(REPO).as_posix()}:{line}: {kind}: {text}")
    print(f"{len(findings)} findings in {len(files)} files")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
