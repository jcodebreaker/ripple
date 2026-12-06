from pathlib import Path

import pytest

from check_no_comments import (
    CSS,
    JS,
    SQL,
    code_hits,
    hash_hits,
    html_hits,
    main,
    python_hits,
)


def lines(hits: list[tuple[int, str]]) -> list[int]:
    return [line for line, _ in hits]


@pytest.mark.parametrize(
    "source",
    [
        "x = 1\n",
        "#!/usr/bin/env python3\nx = 1\n",
        "x = f()  # type: ignore[attr-defined, arg-type]\n",
        "import os  # noqa: F401, E501\n",
    ],
)
def test_python_allows_clean_code_and_tool_directives(source: str) -> None:
    assert python_hits(source) == []


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("x = 1  # explain\n", [(1, "comment")]),
        ("x = f()  # type: ignore\n", [(1, "comment")]),
        ("import os  # noqa\n", [(1, "comment")]),
        ('"""Module docstring."""\nx = 1\n', [(1, "docstring")]),
        ('def f() -> None:\n    """Doc."""\n', [(2, "docstring")]),
        ('class A:\n    """Doc."""\n', [(2, "docstring")]),
        ("def f(:\n", [(1, "cannot parse Python")]),
    ],
)
def test_python_flags_comments_and_docstrings(source: str, expected: list[tuple[int, str]]) -> None:
    assert python_hits(source) == expected


@pytest.mark.parametrize(
    "source",
    [
        'const s = "/* not */ // not";\n',
        "const t = `outer ${`inner // ${x} /*`} end`;\n",
        "const o = `${ {a: 1}.a } // still template`;\n",
        "const r = /\\/\\/ not a comment/g;\n",
        "const q = a / b / c;\n",
        "const e = 'it\\'s // fine';\n",
    ],
)
def test_js_ignores_comment_markers_inside_strings_templates_and_regexes(source: str) -> None:
    assert code_hits(source, JS) == []


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("const a = 1; // note\n", [1]),
        ("const a = 1;\n/* block\n spans */\nconst b = 2;\n", [2]),
        ("const t = `x ${a /* hidden */} y`;\n", [1]),
    ],
)
def test_js_flags_comments(source: str, expected: list[int]) -> None:
    assert lines(code_hits(source, JS)) == expected


def test_css_and_sql_comments() -> None:
    assert code_hits(".a { background: url(http://x/y.png); content: '/*'; }\n", CSS) == []
    assert lines(code_hits(".a { color: red; }\n/* note */\n", CSS)) == [2]
    assert code_hits("SELECT '--' AS x, \"a--b\" FROM t;\n", SQL) == []
    assert lines(code_hits("SELECT 1;\n-- note\nSELECT 2; /* x */\n", SQL)) == [2, 3]


def test_html_comments_and_embedded_code() -> None:
    clean = (
        "<!DOCTYPE html>\n<html>\n<a title=\"<!-- not -->\" href='x'>link</a>\n"
        '<script type="module" src="main.js"></script>\n'
        "<style>.a { color: red; }</style>\n</html>\n"
    )
    assert html_hits(clean) == []
    dirty = (
        "<html>\n<!-- note -->\n<script>\nconst a = 1; // js\n</script>\n"
        "<style>\n.a { color: red; } /* css */\n</style>\n<!-- unclosed\n"
    )
    assert lines(html_hits(dirty)) == [2, 4, 7, 9]
    assert lines(html_hits("<p>text</p>\n<script>\n// open")) == [3]
    assert html_hits("<p title='unterminated") == []


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('url = "https://x/#frag"\n', []),
        ('escaped = "say \\"#\\" here"\n', []),
        ("key = 1 # note\n", [1]),
        ("a: b\n  # indented\n", [2]),
    ],
)
def test_hash_family(source: str, expected: list[int]) -> None:
    assert lines(hash_hits(source)) == expected


def _plant(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")


def test_main_fails_on_planted_comment_and_docstring(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _plant(tmp_path, "pkg/clean.py", "x = 1\n")
    _plant(tmp_path, "pkg/comment.py", "x = 1  # planted\n")
    _plant(tmp_path, "pkg/doc.py", 'def f() -> None:\n    """Planted."""\n')
    assert main([str(tmp_path)]) == 1
    output = capsys.readouterr().out.splitlines()
    assert output == [
        f"{tmp_path / 'pkg' / 'comment.py'}:1: comment",
        f"{tmp_path / 'pkg' / 'doc.py'}:2: docstring",
    ]


def test_main_skips_excluded_directories_and_data(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for skipped in ("node_modules", ".venv", "var", "docs", ".git"):
        _plant(tmp_path, f"{skipped}/x.py", "x = 1  # skipped\n")
    _plant(tmp_path, "fixtures/data.json", '{"a": "# fine"}\n')
    _plant(tmp_path, "README.md", "# Heading\n")
    _plant(tmp_path, "uv.lock", "# lockfile\n")
    _plant(tmp_path, "app/main.js", "export const a = 1;\n")
    assert main([str(tmp_path)]) == 0
    assert capsys.readouterr().out == ""


def test_main_checks_explicit_files_and_rejects_bad_encoding(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "bad.py"
    bad.write_bytes(b"\xff\xfe\x00")
    assert main([str(bad), str(tmp_path / "missing.py")]) == 1
    assert capsys.readouterr().out == f"{bad}:1: not UTF-8 text\n"
