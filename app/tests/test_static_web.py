import re
from pathlib import Path

from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1] / "web"
INDEX = WEB / "index.html"
MODULES = sorted((WEB / "js").glob("*.js"))


def test_index_has_no_inline_script_or_handler() -> None:
    html = INDEX.read_text("utf-8")
    scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", html, re.S)
    assert scripts
    assert all('src="' in attrs and not body.strip() for attrs, body in scripts)
    assert not re.search(r"\son[a-z]+\s*=", html, re.I)
    assert "javascript:" not in html
    assert "fonts.googleapis" not in html


def test_every_module_import_resolves() -> None:
    assert MODULES
    names = {path.name for path in MODULES}
    for path in MODULES:
        for target in re.findall(
            r"from '\./([\w-]+\.js)'|import '\./([\w-]+\.js)'", path.read_text("utf-8")
        ):
            assert next(t for t in target if t) in names, path.name


def test_static_assets_are_served(client: TestClient) -> None:
    index = client.get("/")
    assert index.status_code == 200
    assert "text/html" in index.headers["content-type"]
    assert client.get("/js/main.js").status_code == 200
    assert client.get("/styles/tokens.css").status_code == 200
