from __future__ import annotations

import os
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from starstrata.config import Config, I18nConfig, SiblingConfig, load_config
from starstrata.site_page import detect_repo, fill_index, version_assets
from tests.conftest import TEST_CONFIG

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = """<!doctype html>
<html lang="zh-Hant">
<head>
<title>t</title>
<!-- site:meta -->
</head>
<body>
<footer>
  <!-- site:starcore-link -->
  <a class="core" href="__STARCORE_URL__">starcore</a>
  <!-- /site:starcore-link -->
  <!-- site:starfault-link -->
  <a class="fault" href="__STARFAULT_URL__">starfault</a>
  <!-- /site:starfault-link -->
  <!-- site:repo-link -->
  <a href="__REPO_URL__">__REPO_NAME__</a>
  <!-- /site:repo-link -->
</footer>
</body>
</html>
"""


@pytest.fixture
def cfg() -> Config:
    return load_config(TEST_CONFIG)


def _with(
    cfg: Config,
    *,
    locale: str = "zh-TW",
    site_url: str = "https://u.github.io/s/",
    starcore: str = "https://u.github.io/core/",
    starfault: str = "https://u.github.io/fault/",
) -> Config:
    return replace(
        cfg,
        i18n=I18nConfig(locale=locale),
        notify=replace(cfg.notify, site_url=site_url),
        starcore=SiblingConfig(url=starcore),
        starfault=SiblingConfig(url=starfault),
    )


def test_fill_index_with_site_url_and_repo(cfg: Config) -> None:
    page = fill_index(PAGE, _with(cfg), "o/r")
    assert '<html lang="zh-Hant">' in page
    assert '<meta property="og:url" content="https://u.github.io/s/">' in page
    assert '<meta property="og:image" content="https://u.github.io/s/social-preview.png">' in page
    assert '<a href="https://github.com/o/r">o/r</a>' in page
    assert '<a class="core" href="https://u.github.io/core/">starcore</a>' in page
    assert '<a class="fault" href="https://u.github.io/fault/">starfault</a>' in page
    assert "site:" not in page and "__" not in page


def test_fill_index_english_without_site_url_or_repo(cfg: Config) -> None:
    page = fill_index(PAGE, _with(cfg, locale="en", site_url="", starcore="", starfault=""), None)
    assert '<html lang="en">' in page
    assert 'name="description" content="starstrata collects GitHub trends' in page
    assert "og:url" not in page and "og:image" not in page
    assert "<a " not in page and "site:" not in page


@pytest.mark.parametrize(("starcore", "starfault"), [("https://c/", ""), ("", "https://f/")])
def test_sibling_links_are_removed_one_by_one(cfg: Config, starcore: str, starfault: str) -> None:
    page = fill_index(PAGE, _with(cfg, starcore=starcore, starfault=starfault), "o/r")
    assert ('class="core"' in page) == bool(starcore)
    assert ('class="fault"' in page) == bool(starfault)
    assert "site:" not in page and "__" not in page


def test_sibling_url_is_escaped(cfg: Config) -> None:
    page = fill_index(PAGE, _with(cfg, starcore='https://c/"&/'), None)
    assert 'href="https://c/&quot;&amp;/"' in page


def test_site_url_without_trailing_slash(cfg: Config) -> None:
    page = fill_index(PAGE, _with(cfg, site_url="https://u.github.io/s"), None)
    assert 'content="https://u.github.io/s/social-preview.png"' in page


def test_site_url_is_escaped(cfg: Config) -> None:
    page = fill_index(PAGE, _with(cfg, site_url='https://u.github.io/s/"&/'), None)
    assert '<meta property="og:url" content="https://u.github.io/s/&quot;&amp;/">' in page
    assert 'content="https://u.github.io/s/&quot;&amp;/social-preview.png"' in page


@pytest.fixture
def clean_git_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """移除 GIT_DIR 等變數，git 指令只看測試建立的 repo。"""
    for name in list(os.environ):
        if name.startswith("GIT_"):
            monkeypatch.delenv(name)


def test_detect_repo_prefers_environment(tmp_path: Path) -> None:
    assert detect_repo({"GITHUB_REPOSITORY": "a/b"}, tmp_path) == "a/b"


@pytest.mark.parametrize(
    ("remote", "expected"),
    [
        ("https://github.com/a/b.git", "a/b"),
        ("git@github.com:a/b.git", "a/b"),
        ("https://github.com/a/b", "a/b"),
        ("https://gitlab.com/a/b.git", None),
    ],
)
@pytest.mark.usefixtures("clean_git_env")
def test_detect_repo_from_git_remote(tmp_path: Path, remote: str, expected: str | None) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", remote], check=True)
    assert detect_repo({"GITHUB_REPOSITORY": "not a repo"}, tmp_path) == expected


@pytest.mark.usefixtures("clean_git_env")
def test_detect_repo_without_origin_remote(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    assert detect_repo({}, tmp_path) is None


def test_version_assets_follow_file_content(tmp_path: Path) -> None:
    page = (
        '<link rel="stylesheet" href="shared/base.css">\n'
        '<link rel="stylesheet" href="style.css">\n<link rel="icon" href="icon.svg">\n'
        '<script src="shared/shell.js"></script>\n'
        '<script src="app.js"></script>\n<script src="gone.js"></script>'
    )
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared" / "base.css").write_text("base", encoding="utf-8")
    (tmp_path / "shared" / "shell.js").write_text("shell", encoding="utf-8")
    (tmp_path / "style.css").write_text("a", encoding="utf-8")
    (tmp_path / "app.js").write_text("b", encoding="utf-8")
    first = version_assets(page, tmp_path)
    assert '<link rel="stylesheet" href="shared/base.css?v=' in first
    assert '<script src="shared/shell.js?v=' in first
    assert '<link rel="stylesheet" href="style.css?v=' in first
    assert '<script src="app.js?v=' in first
    # 不是 css、js，或檔案不存在的維持原樣
    assert 'href="icon.svg"' in first and 'src="gone.js"' in first
    (tmp_path / "app.js").write_text("c", encoding="utf-8")
    second = version_assets(page, tmp_path)
    assert second.split("app.js?v=")[1][:10] != first.split("app.js?v=")[1][:10]
    assert second.split("style.css?v=")[1][:10] == first.split("style.css?v=")[1][:10]
