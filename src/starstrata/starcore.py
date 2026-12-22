"""讀取 starcore 已發布的文章清單，讓 repo 詳細頁連回 starcore 的評測。"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from starstrata.config import Config

log = logging.getLogger(__name__)

ARTICLES_PATH = "data/articles.json"
TAGS_PATH = "data/tags.json"
# 5xx 與連線錯誤的嘗試次數；間隔依序為 1、2 秒。
MAX_ATTEMPTS = 3
TIMEOUT_SECONDS = 20.0

_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class Review:
    # starcore 文章頁的網址。
    url: str
    # 推薦程度，依介面語言取 tags.json 的 label 或 label_en。
    rating: str


class _Invalid(ValueError):
    pass


def _fetch(client: httpx.Client, url: str, sleep: Callable[[float], None]) -> Any:
    for attempt in range(MAX_ATTEMPTS):
        try:
            response = client.get(url)
        except httpx.TransportError:
            if attempt == MAX_ATTEMPTS - 1:
                raise
        else:
            if response.status_code < 500 or attempt == MAX_ATTEMPTS - 1:
                response.raise_for_status()
                return response.json()
        sleep(2**attempt)
    raise AssertionError("unreachable")


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _labels(tags: Any, locale: str) -> dict[str, str]:
    ratings = tags.get("ratings") if isinstance(tags, dict) else None
    if not isinstance(ratings, list):
        raise _Invalid("tags.json 沒有 ratings 陣列")
    field = "label_en" if locale == "en" else "label"
    labels: dict[str, str] = {}
    for r in ratings:
        if not (isinstance(r, dict) and isinstance(r.get("key"), str)):
            raise _Invalid("tags.json 的 ratings 有不合格式的項目")
        label = r.get(field)
        if not isinstance(label, str) or not label:
            raise _Invalid(f"tags.json 的推薦程度 {r['key']} 沒有 {field}")
        labels[r["key"]] = label
    return labels


def _reviews(articles: Any, labels: dict[str, str], base: str) -> dict[str, Review]:
    items = articles.get("items") if isinstance(articles, dict) else None
    if not isinstance(items, list):
        raise _Invalid("articles.json 沒有 items 陣列")
    reviews: dict[str, Review] = {}
    for item in items:
        repo = item.get("repo") if isinstance(item, dict) else None
        rating = item.get("rating") if isinstance(item, dict) else None
        if not isinstance(repo, str) or not _REPO.fullmatch(repo):
            raise _Invalid(f"articles.json 有不合格式的 repo：{repo!r}")
        if not isinstance(rating, str) or rating not in labels:
            raise _Invalid(f"articles.json 的 {repo} 推薦程度 {rating!r} 不在 tags.json")
        # _REPO 只允許網址路徑可直接使用的字元，不需要再編碼
        reviews[repo.lower()] = Review(url=f"{base}#/a/{repo}", rating=labels[rating])
    return reviews


def load_reviews(
    cfg: Config,
    *,
    articles_file: Path | None = None,
    tags_file: Path | None = None,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Review]:
    """starcore 的評測，key 是小寫的 full_name。

    starcore.url 為空字串時不讀取。給了 articles_file 與 tags_file 時讀本機檔案，不連網路。
    讀不到或格式不符時記警告並回傳空的 dict，建置照常完成。
    """
    base = cfg.starcore.url
    if not base:
        return {}
    try:
        if articles_file is not None and tags_file is not None:
            articles, tags = _read(articles_file), _read(tags_file)
        else:
            with httpx.Client(
                transport=transport, timeout=TIMEOUT_SECONDS, follow_redirects=True
            ) as client:
                articles = _fetch(client, base + ARTICLES_PATH, sleep)
                tags = _fetch(client, base + TAGS_PATH, sleep)
        return _reviews(articles, _labels(tags, cfg.i18n.locale), base)
    except (OSError, ValueError, httpx.HTTPError) as e:
        log.warning("讀不到 starcore 的文章清單，詳細頁不附評測連結：%s", e)
        return {}
