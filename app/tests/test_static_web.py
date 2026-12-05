import re
from pathlib import Path

from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1] / "web"
INDEX = WEB / "index.html"
MODULES = sorted((WEB / "js").glob("*.js"))
MAX_LINES = 300
FONT_STACK = '-apple-system,BlinkMacSystemFont,"SF Pro Text","SF Pro Display"'


def test_index_has_no_inline_script_or_handler() -> None:
    html = INDEX.read_text("utf-8")
    scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", html, re.S)
    assert scripts
    assert all('src="' in attrs and not body.strip() for attrs, body in scripts)
    assert not re.search(r"\son[a-z]+\s*=", html, re.I)
    assert "javascript:" not in html


def test_modules_stay_small() -> None:
    assert MODULES
    sizes = {path.name: len(path.read_text("utf-8").splitlines()) for path in MODULES}
    assert max(sizes.values()) <= MAX_LINES, sizes


def test_every_module_import_resolves() -> None:
    names = {path.name for path in MODULES}
    for path in MODULES:
        for target in re.findall(
            r"from '\./([\w-]+\.js)'|import '\./([\w-]+\.js)'", path.read_text("utf-8")
        ):
            assert next(t for t in target if t) in names, path.name


def test_uses_system_fonts_only() -> None:
    css = "".join(path.read_text("utf-8") for path in (WEB / "styles").glob("*.css"))
    assert FONT_STACK in css
    assert "@font-face" not in css
    assert "Inter" not in css
    assert "fonts.googleapis" not in INDEX.read_text("utf-8")


def test_static_assets_are_served(client: TestClient) -> None:
    assert client.get("/js/main.js").status_code == 200
    assert client.get("/styles/tokens.css").status_code == 200
