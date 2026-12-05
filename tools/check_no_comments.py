import argparse
import ast
import io
import re
import sys
import tokenize
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

CACHE_DIRS = frozenset({"__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache"})
SKIP_DIRS = frozenset({".git", ".venv", "node_modules", "var", "docs", ".hypothesis"})
SKIP_DIRS |= CACHE_DIRS | {"htmlcov"}
SKIP_FILES = frozenset({"uv.lock", "package-lock.json"})
HASH_NAMES = frozenset({"Makefile", "makefile", "GNUmakefile", ".env.example", ".gitignore"})
HASH_SUFFIXES = frozenset({".toml", ".yml", ".yaml", ".mk"})
DIRECTIVE = re.compile(
    r"type:\s*ignore\[[\w-]+(\s*,\s*[\w-]+)*\]|noqa:\s*[A-Z]+[0-9]+(\s*,\s*[A-Z]+[0-9]+)*"
)
OPERATOR_WORDS = frozenset({"typeof", "in", "of", "new", "delete", "void", "instanceof"})
STATEMENT_WORDS = frozenset({"return", "case", "do", "else", "throw", "yield", "await"})
JS_KEYWORDS = OPERATOR_WORDS | STATEMENT_WORDS
REGEX_PRECEDERS = frozenset("(,=:[!&|?{};+-*%<>~^}")
TAG_OPEN = re.compile(r"<(/?)([A-Za-z][\w:-]*)")
DOC_OWNERS = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)

type Hit = tuple[int, str]


@dataclass(frozen=True, order=True)
class Finding:
    path: str
    line: int
    message: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.message}"


@dataclass(frozen=True)
class Syntax:
    line_comment: str | None
    quotes: str
    templates: bool
    regexes: bool


JS = Syntax(line_comment="//", quotes="'\"", templates=True, regexes=True)
CSS = Syntax(line_comment=None, quotes="'\"", templates=False, regexes=False)
SQL = Syntax(line_comment="--", quotes="'\"", templates=False, regexes=False)


def line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _allowed_comment(text: str, line: int) -> bool:
    if line == 1 and text.startswith("#!"):
        return True
    return all(DIRECTIVE.fullmatch(part.strip()) for part in text.split("#")[1:])


def _is_bare_string(statement: ast.stmt) -> bool:
    if not isinstance(statement, ast.Expr):
        return False
    value = statement.value
    if isinstance(value, ast.JoinedStr):
        return True
    return isinstance(value, ast.Constant) and isinstance(value.value, str)


def python_hits(source: str) -> list[Hit]:
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        return [(error.lineno or 1, "cannot parse Python")]
    hits = [
        (token.start[0], "comment")
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.COMMENT and not _allowed_comment(token.string, token.start[0])
    ]
    hits.extend(
        (node.body[0].lineno, "docstring")
        for node in ast.walk(tree)
        if isinstance(node, DOC_OWNERS) and node.body and _is_bare_string(node.body[0])
    )
    return hits


class CodeScanner:
    def __init__(self, text: str, syntax: Syntax) -> None:
        self.text = text
        self.syntax = syntax
        self.pos = 0
        self.found: list[int] = []

    def scan(self) -> list[int]:
        self._code(nested=False)
        return self.found

    def _code(self, nested: bool) -> None:
        depth = 0
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if nested and char == "}" and depth == 0:
                self.pos += 1
                return
            if self._special():
                continue
            depth += {"{": 1, "}": -1}.get(char, 0)
            self.pos += 1

    def _special(self) -> bool:
        char = self.text[self.pos]
        if self.text.startswith("/*", self.pos):
            self._skip_comment("*/")
        elif self.syntax.line_comment and self.text.startswith(self.syntax.line_comment, self.pos):
            self._skip_comment("\n")
        elif char in self.syntax.quotes:
            self._skip_quoted(char)
        elif self.syntax.templates and char == "`":
            self._skip_template()
        elif self.syntax.regexes and char == "/" and self._regex_allowed():
            self._skip_regex()
        else:
            return False
        return True

    def _skip_comment(self, terminator: str) -> None:
        self.found.append(self.pos)
        end = self.text.find(terminator, self.pos + 2)
        self.pos = len(self.text) if end < 0 else end + len(terminator)

    def _skip_quoted(self, quote: str) -> None:
        self.pos += 1
        while self.pos < len(self.text):
            char = self.text[self.pos]
            self.pos += 2 if char == "\\" else 1
            if char == quote:
                return

    def _skip_template(self) -> None:
        self.pos += 1
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char == "\\":
                self.pos += 2
            elif char == "`":
                self.pos += 1
                return
            elif self.text.startswith("${", self.pos):
                self.pos += 2
                self._code(nested=True)
            else:
                self.pos += 1

    def _skip_regex(self) -> None:
        start = self.pos
        self.pos += 1
        in_class = False
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char == "\n":
                self.pos = start + 1
                return
            self.pos += 2 if char == "\\" else 1
            if char == "[" or (char == "]" and in_class):
                in_class = char == "["
            elif char == "/" and not in_class:
                return

    def _regex_allowed(self) -> bool:
        before = self.text[: self.pos].rstrip()
        if not before or before[-1] in REGEX_PRECEDERS:
            return True
        word = re.search(r"[\w$]+$", before)
        return word is not None and word.group(0) in JS_KEYWORDS


def code_hits(text: str, syntax: Syntax) -> list[Hit]:
    return [(line_of(text, pos), "comment") for pos in CodeScanner(text, syntax).scan()]


def _tag_end(text: str, pos: int) -> int:
    quote = ""
    while pos < len(text):
        char = text[pos]
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == ">":
            return pos + 1
        pos += 1
    return pos


def _embedded(text: str, start: int, name: str, hits: list[Hit]) -> int:
    close = text.lower().find(f"</{name}", start)
    end = len(text) if close < 0 else close
    offset = line_of(text, start) - 1
    syntax = JS if name == "script" else CSS
    hits.extend((offset + line, message) for line, message in code_hits(text[start:end], syntax))
    return end


def html_hits(text: str) -> list[Hit]:
    hits: list[Hit] = []
    pos = 0
    while pos < len(text):
        if text.startswith("<!--", pos):
            hits.append((line_of(text, pos), "comment"))
            end = text.find("-->", pos + 4)
            pos = len(text) if end < 0 else end + 3
            continue
        match = TAG_OPEN.match(text, pos)
        if match is None:
            pos += 1
            continue
        pos = _tag_end(text, match.end())
        name = match.group(2).lower()
        if not match.group(1) and name in ("script", "style"):
            pos = _embedded(text, pos, name, hits)
    return hits


def _hash_comment(line: str) -> bool:
    quote = ""
    escaped = False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
        elif quote:
            escaped = char == "\\" and quote == '"'
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return True
    return False


def hash_hits(text: str) -> list[Hit]:
    return [(n, "comment") for n, line in enumerate(text.splitlines(), 1) if _hash_comment(line)]


SUFFIX_CHECKERS: dict[str, Callable[[str], list[Hit]]] = dict.fromkeys((".py", ".pyi"), python_hits)
SUFFIX_CHECKERS |= dict.fromkeys((".js", ".mjs", ".cjs"), partial(code_hits, syntax=JS))
SUFFIX_CHECKERS |= {".css": partial(code_hits, syntax=CSS), ".sql": partial(code_hits, syntax=SQL)}
SUFFIX_CHECKERS |= dict.fromkeys((".html", ".htm"), html_hits)


def checker_for(path: Path) -> Callable[[str], list[Hit]] | None:
    if path.name in SKIP_FILES:
        return None
    if path.name in HASH_NAMES or path.suffix in HASH_SUFFIXES:
        return hash_hits
    return SUFFIX_CHECKERS.get(path.suffix)


def iter_files(paths: Sequence[Path]) -> Iterator[Path]:
    for path in paths:
        if path.is_dir():
            yield from _walk(path)
        elif path.is_file():
            yield path


def _walk(root: Path) -> Iterator[Path]:
    for child in sorted(root.iterdir()):
        if child.is_dir() and child.name not in SKIP_DIRS:
            yield from _walk(child)
        elif child.is_file():
            yield child


def check_file(path: Path) -> list[Finding]:
    checker = checker_for(path)
    if checker is None:
        return []
    try:
        text = path.read_text("utf-8")
    except UnicodeDecodeError:
        return [Finding(str(path), 1, "not UTF-8 text")]
    return [Finding(str(path), line, message) for line, message in checker(text)]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail on comments and docstrings.")
    parser.add_argument("paths", nargs="*", type=Path, default=[Path()])
    paths: list[Path] = parser.parse_args(argv).paths
    findings = sorted(f for path in iter_files(paths) for f in check_file(path))
    if findings:
        sys.stdout.write("".join(f.render() + "\n" for f in findings))
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
