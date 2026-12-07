"""產生網站時填入 index.html：語言、說明、Open Graph 標籤、頁尾連結，以及 css、js 的版本參數。

web/index.html 用 HTML 註解標出要填入的位置，未經 starstrata site 處理時仍是合法的頁面。
"""

from __future__ import annotations

import hashlib
import html
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path

from starstrata.config import Config
from starstrata.messages import HTML_LANG

META_MARK = "<!-- site:meta -->"
REPO_START = "<!-- site:repo-link -->"
REPO_END = "<!-- /site:repo-link -->"
REPO_URL_TOKEN = "__REPO_URL__"
REPO_NAME_TOKEN = "__REPO_NAME__"
STARCORE_START = "<!-- site:starcore-link -->"
STARCORE_END = "<!-- /site:starcore-link -->"
STARCORE_URL_TOKEN = "__STARCORE_URL__"
STARFAULT_START = "<!-- site:starfault-link -->"
STARFAULT_END = "<!-- /site:starfault-link -->"
STARFAULT_URL_TOKEN = "__STARFAULT_URL__"
SOCIAL_PREVIEW = "social-preview.png"

DESCRIPTIONS = {
    "zh-TW": (
        "starstrata 每天收集 GitHub 趨勢，累積成長期歷史：今天什麼在紅、"
        "什麼是新冒出來的、哪些 repo 突然爆紅。"
    ),
    "en": (
        "starstrata collects GitHub trends every day and keeps the long-term history: "
        "what is hot today, what just appeared, and which repos suddenly took off."
    ),
}

# index.html 引用的本地 css、js（含 shared/ 等子目錄，不含上層路徑）
_ASSET = re.compile(
    r'(?P<attr>src|href)="(?P<name>(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.(?:css|js))"'
)
_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_REMOTE = re.compile(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$")


def detect_repo(environ: Mapping[str, str], cwd: Path) -> str | None:
    """網站所屬的 GitHub repo（owner/name）。

    依序取 GITHUB_REPOSITORY 環境變數（GitHub Actions 提供）與 git 的 origin remote；
    都取不到或不是 GitHub 時回傳 None。
    """
    env = environ.get("GITHUB_REPOSITORY", "")
    if _REPO.fullmatch(env):
        return env
    try:
        remote = subprocess.run(
            ["git", "-C", str(cwd), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        ).stdout.strip()
    except OSError, subprocess.SubprocessError:
        return None
    match = _REMOTE.search(remote)
    return match.group(1) if match else None


def _meta_tags(cfg: Config) -> str:
    description = html.escape(DESCRIPTIONS[cfg.i18n.locale])
    tags = [
        f'<meta name="description" content="{description}">',
        '<meta property="og:type" content="website">',
        '<meta property="og:title" content="starstrata">',
        f'<meta property="og:description" content="{description}">',
        '<meta name="twitter:card" content="summary_large_image">',
    ]
    site_url = cfg.notify.site_url
    if site_url:
        base = site_url if site_url.endswith("/") else site_url + "/"
        tags += [
            f'<meta property="og:url" content="{html.escape(base)}">',
            f'<meta property="og:image" content="{html.escape(base + SOCIAL_PREVIEW)}">',
        ]
    return "\n".join(tags)


def _fill_block(text: str, start_mark: str, end_mark: str, values: Mapping[str, str] | None) -> str:
    """把標記之間的 token 換成值並去掉標記；values 為 None 時移除整段。找不到標記時不變。"""
    start, end = text.find(start_mark), text.find(end_mark)
    if start < 0 or end < start:
        return text
    if values is None:
        return text[:start] + text[end + len(end_mark) :]
    block = text[start + len(start_mark) : end]
    for token, value in values.items():
        block = block.replace(token, html.escape(value))
    return text[:start] + block + text[end + len(end_mark) :]


def fill_index(text: str, cfg: Config, repo: str | None) -> str:
    """填入 index.html 的內容。

    repo 為 None 時移除頁尾的 GitHub 連結；家族網址為空字串時移除該站。
    """
    text = re.sub(
        r"<html lang=\"[^\"]*\"", f'<html lang="{HTML_LANG[cfg.i18n.locale]}"', text, count=1
    )
    text = text.replace(META_MARK, _meta_tags(cfg), 1)
    text = _fill_block(
        text,
        REPO_START,
        REPO_END,
        {REPO_URL_TOKEN: f"https://github.com/{repo}", REPO_NAME_TOKEN: repo} if repo else None,
    )
    for start, end, token, url in (
        (STARCORE_START, STARCORE_END, STARCORE_URL_TOKEN, cfg.starcore.url),
        (STARFAULT_START, STARFAULT_END, STARFAULT_URL_TOKEN, cfg.starfault.url),
    ):
        text = _fill_block(text, start, end, {token: url} if url else None)
    return text


def version_assets(text: str, root: Path) -> str:
    """在 css、js 的網址加上 ?v=內容 hash，檔案一改網址就變，瀏覽器不會沿用快取。

    root 底下找不到的檔案維持原樣。
    """

    def repl(m: re.Match[str]) -> str:
        if ".." in m["name"].split("/"):
            return m[0]
        path = root / m["name"]
        if not path.is_file():
            return m[0]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:10]
        return f'{m["attr"]}="{m["name"]}?v={digest}"'

    return _ASSET.sub(repl, text)
