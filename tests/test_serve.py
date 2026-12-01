"""scripts/serve.py 的測試。"""

from __future__ import annotations

import importlib.util
import threading
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load() -> ModuleType:
    path = ROOT / "scripts" / "serve.py"
    spec = importlib.util.spec_from_file_location("serve", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def base(tmp_path: Path) -> Iterator[str]:
    site, web = tmp_path / "site", tmp_path / "web"
    for d, name in [(site, "built"), (web, "source")]:
        (d / "data").mkdir(parents=True)
        (d / "app.js").write_text(name, encoding="utf-8")
        (d / "index.html").write_text(name, encoding="utf-8")
    (site / "data" / "meta.json").write_text("built", encoding="utf-8")
    (site / "only-built.js").write_text("built", encoding="utf-8")
    server = _load().make_server(site, web, 0, "127.0.0.1")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def _get(url: str) -> str:
    with urllib.request.urlopen(url) as r:
        assert r.headers["Cache-Control"] == "no-cache"
        return str(r.read().decode())


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/app.js", "source"),
        ("/app.js?v=1", "source"),
        ("/", "built"),
        ("/index.html", "built"),
        ("/data/meta.json", "built"),
        ("/only-built.js", "built"),
    ],
)
def test_web_files_come_from_source(base: str, path: str, expected: str) -> None:
    assert _get(base + path) == expected
