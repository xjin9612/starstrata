from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from starstrata.config import Config, I18nConfig, SiblingConfig, load_config
from starstrata.starcore import Review, load_reviews
from tests.conftest import TEST_CONFIG

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "starcore"
BASE = "https://u.example/core/"
ARTICLES = json.loads((FIXTURES / "articles.json").read_text(encoding="utf-8"))
TAGS = json.loads((FIXTURES / "tags.json").read_text(encoding="utf-8"))


@pytest.fixture
def cfg() -> Config:
    return replace(load_config(TEST_CONFIG), starcore=SiblingConfig(url=BASE))


def _transport(
    responses: dict[str, list[httpx.Response | Exception]], seen: list[str]
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        result = responses[str(request.url)].pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    return httpx.MockTransport(handler)


def _ok(data: Any) -> httpx.Response:
    return httpx.Response(200, json=data)


def test_local_files_are_read_without_network(cfg: Config) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise AssertionError("不應連網路")

    reviews = load_reviews(
        cfg,
        articles_file=FIXTURES / "articles.json",
        tags_file=FIXTURES / "tags.json",
        transport=httpx.MockTransport(fail),
    )
    assert reviews["hot/rocket"] == Review(url=f"{BASE}#/a/Hot/Rocket", rating="必備")
    assert reviews["o/steady"].rating == "觀望"
    assert set(reviews) == {"hot/rocket", "o/steady", "nobody/elsewhere"}


def test_english_locale_uses_english_labels(cfg: Config) -> None:
    cfg = replace(cfg, i18n=I18nConfig(locale="en"))
    reviews = load_reviews(
        cfg, articles_file=FIXTURES / "articles.json", tags_file=FIXTURES / "tags.json"
    )
    assert reviews["hot/rocket"].rating == "Must-have"


def test_empty_url_reads_nothing(cfg: Config) -> None:
    seen: list[str] = []
    cfg = replace(cfg, starcore=SiblingConfig(url=""))
    assert load_reviews(cfg, transport=_transport({}, seen)) == {}
    assert seen == []


def test_published_files_are_fetched(cfg: Config) -> None:
    seen: list[str] = []
    responses: dict[str, list[httpx.Response | Exception]] = {
        f"{BASE}data/articles.json": [_ok(ARTICLES)],
        f"{BASE}data/tags.json": [_ok(TAGS)],
    }
    reviews = load_reviews(cfg, transport=_transport(responses, seen), sleep=lambda s: None)
    assert seen == [f"{BASE}data/articles.json", f"{BASE}data/tags.json"]
    assert reviews["o/steady"] == Review(url=f"{BASE}#/a/o/steady", rating="觀望")


def test_server_errors_and_connection_errors_are_retried(cfg: Config) -> None:
    seen: list[str] = []
    sleeps: list[float] = []
    articles = f"{BASE}data/articles.json"
    responses: dict[str, list[httpx.Response | Exception]] = {
        articles: [httpx.Response(503), httpx.ConnectError("down"), _ok(ARTICLES)],
        f"{BASE}data/tags.json": [_ok(TAGS)],
    }
    reviews = load_reviews(cfg, transport=_transport(responses, seen), sleep=sleeps.append)
    assert seen.count(articles) == 3 and sleeps == [1, 2]
    assert "hot/rocket" in reviews


@pytest.mark.parametrize(
    "failures",
    [
        [httpx.Response(503), httpx.Response(503), httpx.Response(503)],
        [httpx.ConnectError("down")] * 3,
    ],
)
def test_gives_up_after_three_attempts(
    cfg: Config, caplog: pytest.LogCaptureFixture, failures: list[httpx.Response | Exception]
) -> None:
    seen: list[str] = []
    responses: dict[str, list[httpx.Response | Exception]] = {
        f"{BASE}data/articles.json": list(failures)
    }
    assert load_reviews(cfg, transport=_transport(responses, seen), sleep=lambda s: None) == {}
    assert len(seen) == 3
    assert "讀不到 starcore" in caplog.text


def test_client_error_is_not_retried(cfg: Config, caplog: pytest.LogCaptureFixture) -> None:
    seen: list[str] = []
    responses: dict[str, list[httpx.Response | Exception]] = {
        f"{BASE}data/articles.json": [httpx.Response(404)]
    }
    assert load_reviews(cfg, transport=_transport(responses, seen), sleep=lambda s: None) == {}
    assert len(seen) == 1
    assert "讀不到 starcore" in caplog.text


@pytest.mark.parametrize(
    ("articles", "tags"),
    [
        ([], TAGS),
        ({"items": [{"repo": "no-slash", "rating": "must"}]}, TAGS),
        ({"items": [{"repo": "o/r", "rating": "great"}]}, TAGS),
        ({"items": [{"repo": "o/r", "rating": ["must"]}]}, TAGS),
        ({"items": [{"repo": "o/r", "rating": {}}]}, TAGS),
        ({"items": ["o/r"]}, TAGS),
        (ARTICLES, {"ratings": [{"key": "must"}]}),
        (ARTICLES, {}),
    ],
)
def test_malformed_files_give_no_reviews(
    cfg: Config, tmp_path: Path, caplog: pytest.LogCaptureFixture, articles: Any, tags: Any
) -> None:
    a, t = tmp_path / "a.json", tmp_path / "t.json"
    a.write_text(json.dumps(articles), encoding="utf-8")
    t.write_text(json.dumps(tags), encoding="utf-8")
    assert load_reviews(cfg, articles_file=a, tags_file=t) == {}
    assert "讀不到 starcore" in caplog.text


def test_unreadable_local_file_gives_no_reviews(cfg: Config, tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    assert load_reviews(cfg, articles_file=missing, tags_file=FIXTURES / "tags.json") == {}
