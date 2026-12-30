from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from starstrata import db
from starstrata.config import AlertsConfig, Config, NotifyConfig, load_config
from starstrata.ingest import sync
from starstrata.messages import EN, ZH_TW
from starstrata.notify import (
    DESCRIPTION_LIMIT,
    INDENT,
    TOP_DESCRIPTION_LIMIT,
    Message,
    SummaryData,
    alert_message,
    format_alert,
    format_summary,
    notify,
    short_count,
    summary_message,
)
from starstrata.queries import AlertLine, RepoLine, TrendingLine, day_streak, streaks, top_gainers
from starstrata.snapshots import RUN_FILE, day_dir, write_json
from starstrata.telegram import Button
from starstrata.translate import text_key
from tests.conftest import TEST_CONFIG
from tests.snapshot_builder import meta, repo, search, trending, write_day

D1 = date(2026, 11, 1)
NOTIFY = NotifyConfig(
    trending_top=4, top_gainers=2, streak_min_days=3, site_url="https://example.com/s/"
)


def day(n: int) -> date:
    return D1 + timedelta(days=n - 1)


@pytest.fixture
def cfg() -> Config:
    base = load_config(TEST_CONFIG)
    return replace(
        base,
        alerts=AlertsConfig(baseline_days=2, multiplier=3.0, min_daily_stars=100, cooldown_days=7),
        notify=NOTIFY,
    )


@pytest.fixture
def world(cfg: Config, tmp_path: Path) -> Iterator[tuple[Any, Path]]:
    data = tmp_path / "data"
    write_day(
        data,
        day(1),
        repos=[
            repo("R_a", 100, full_name="o/a", meta=meta(description="A <tool> & more")),
            repo("R_b", 50, full_name="o/b", meta=meta(language=None)),
        ],
        search_rows=[search("R_a", "o/a"), search("R_b", "o/b", rank=2)],
    )
    write_day(
        data, day(2), repos=[repo("R_a", 110, full_name="o/a"), repo("R_b", 55, full_name="o/b")]
    )
    write_day(
        data, day(3), repos=[repo("R_a", 120, full_name="o/a"), repo("R_b", 56, full_name="o/b")]
    )
    write_day(
        data,
        day(4),
        repos=[
            repo("R_a", 520, full_name="o/a"),
            repo("R_b", 57, full_name="o/b"),
            repo("R_c", 9, full_name="new/c", meta=meta()),
        ],
        trending_rows=[trending("new/c")],
    )
    db_path = tmp_path / "db.sqlite"
    sync(db_path, cfg, data)
    conn = db.connect(db_path)
    yield conn, data
    conn.close()


Sent = list[Message]


def _discard(message: Message) -> None:
    pass


def _complete(data: Path, d: date) -> None:
    """當天 run.json 記錄 repos 收集完整。"""
    merged = {"trending_missing": [], "search_ok": True, "repos_missing": []}
    write_json(
        day_dir(data, d) / RUN_FILE,
        {"date": d.isoformat(), "tracking_fresh": True, "merged": merged},
    )


def test_summary_and_alert_are_sent_once(world: tuple[Any, Path]) -> None:
    conn, data = world
    _complete(data, day(4))
    sent: Sent = []
    result = notify(conn, NOTIFY, day(4), data, sent.append, messages=ZH_TW)
    assert result.summary_sent and result.alerts_sent == ["R_a"]
    assert [m.silent for m in sent] == [True, False]
    assert sent[0].buttons == (Button("打開 dashboard 看完整榜單", "https://example.com/s/"),)
    assert sent[1].buttons == (
        Button("GitHub", "https://github.com/o/a"),
        Button("看走勢", "https://example.com/s/#/repo/o/a"),
    )
    summary, alert = (m.text for m in sent)
    assert summary == "\n".join(
        [
            "<b>⭐ starstrata 每日摘要</b>",
            "2026-11-04 · 追蹤中 3 個 repo",
            "",
            "<b>📈 Trending 今日新增最多</b>",
            '🥇 <a href="https://github.com/new/c">new/c</a> 🆕',
            "      今日 <b>+10</b> · Python · ★9",
            "      desc",
            "",
            "<b>🚀 日增排行</b>（追蹤中的 repo，與昨日快照相比）",
            '1. <a href="https://github.com/o/a">o/a</a> 🔥  <b>+400</b> · ★520',
            '2. <a href="https://github.com/o/b">o/b</a>  <b>+1</b> · ★57',
            "",
            "新上榜 1 個 · 爆紅 1 則",
        ]
    )
    assert "單日 +400 ★，是近期日均 10.0 的 40.0 倍" in alert
    assert "A &lt;tool&gt; &amp; more" in alert

    log = json.loads((data / "2026/11/04/notified.json").read_text(encoding="utf-8"))
    assert log == {"summary": True, "alerts": ["R_a"], "streak": False}
    frozen = (data / "2026/11/04/alerts.jsonl").read_text(encoding="utf-8")
    assert frozen == '{"baseline":10.0,"daily_stars":400,"node_id":"R_a"}\n'
    again: Sent = []
    result2 = notify(conn, NOTIFY, day(4), data, again.append, messages=ZH_TW)
    assert again == [] and not result2.summary_sent and result2.alerts_sent == []


def test_trending_is_ordered_by_gain(cfg: Config, tmp_path: Path) -> None:
    data = tmp_path / "data"
    names = ["o/r1", "o/r2", "o/r3", "o/r4", "o/r5"]
    gains = [5, None, 300, 1_234, 40]
    write_day(
        data,
        D1,
        repos=[
            repo(
                f"R_{i}", 1_500_000 if i == 0 else 10, full_name=n, meta=meta(description="x" * 80)
            )
            for i, n in enumerate(names[:4])
        ],
        trending_rows=[
            trending(n, i + 1, stars=g) for i, (n, g) in enumerate(zip(names, gains, strict=True))
        ],
    )
    sync(tmp_path / "db.sqlite", cfg, data)
    conn = db.connect(tmp_path / "db.sqlite")
    try:
        sent: Sent = []
        notify(conn, NOTIFY, D1, data, sent.append, messages=ZH_TW)
    finally:
        conn.close()
    lines = sent[0].text.split("\n")
    section = lines[lines.index("<b>📈 Trending 今日新增最多</b>") + 1 :]
    assert section[0] == '🥇 <a href="https://github.com/o/r4">o/r4</a>'
    assert section[2] == "      " + "x" * 49 + "…"
    assert section[3].startswith("🥈") and section[6].startswith("🥉")
    assert section[6:9] == [
        '🥉 <a href="https://github.com/o/r5">o/r5</a>',
        "      今日 <b>+40</b>",
        '4. <a href="https://github.com/o/r1">o/r1</a>  <b>+5</b>',
    ]
    assert section[9] == "      Python · ★1.5M"
    assert "o/r2" not in sent[0].text


def test_top_gainers_exclude_flat_and_shrinking_repos(cfg: Config, tmp_path: Path) -> None:
    data = tmp_path / "data"
    write_day(
        data,
        day(1),
        repos=[repo("R_up", 10, full_name="o/up"), repo("R_flat", 10), repo("R_down", 50)],
    )
    write_day(
        data,
        day(2),
        repos=[repo("R_up", 11, full_name="o/up"), repo("R_flat", 10), repo("R_down", 20)],
    )
    sync(tmp_path / "db.sqlite", cfg, data)
    conn = db.connect(tmp_path / "db.sqlite")
    try:
        gainers = top_gainers(conn, day(2), 10)
    finally:
        conn.close()
    assert [(g.node_id, g.delta) for g in gainers] == [("R_up", 1)]


def test_translations_replace_descriptions(world: tuple[Any, Path]) -> None:
    conn, data = world
    sent: Sent = []
    translations = {text_key("desc"): "說明", text_key("A <tool> & more"): "工具 <與> 更多"}
    notify(conn, NOTIFY, day(4), data, sent.append, messages=ZH_TW, translations=translations)
    summary, alert = (m.text for m in sent)
    assert "      說明" in summary.split("\n")
    assert "工具 &lt;與&gt; 更多" in alert


def test_failure_mid_way_does_not_resend(world: tuple[Any, Path]) -> None:
    conn, data = world
    calls: list[str] = []

    def flaky(message: Message) -> None:
        calls.append(message.text)
        if len(calls) == 2:
            raise RuntimeError("network")

    with pytest.raises(RuntimeError):
        notify(conn, NOTIFY, day(4), data, flaky, messages=ZH_TW)
    retry: Sent = []
    notify(conn, NOTIFY, day(4), data, retry.append, messages=ZH_TW)
    assert len(retry) == 1 and "爆紅警示" in retry[0].text


def test_day_without_snapshots_reports_missing(world: tuple[Any, Path]) -> None:
    conn, data = world
    sent: Sent = []
    notify(conn, NOTIFY, day(9), data, sent.append, messages=ZH_TW)
    assert [m.text for m in sent] == [
        "<b>⭐ starstrata 每日摘要</b>\n2026-11-09\n\n"
        "⚠️ 今天沒有收到任何快照，請檢查 daily workflow 是否失敗。"
    ]
    assert sent[0].silent


def test_first_day_has_no_new_marks_or_counts(world: tuple[Any, Path]) -> None:
    conn, data = world
    sent: Sent = []
    notify(conn, NOTIFY, day(1), data, sent.append, messages=ZH_TW)
    text = sent[0].text
    assert "今天先建立基準，新上榜與日增從明天開始計算。" in text
    assert "🆕" not in text and "新上榜 " not in text
    assert "日增排行" not in text and "今日新增最多" not in text
    assert text.endswith("\n\n爆紅 0 則")


def test_frozen_day_is_not_rebuilt_on_next_sync(
    world: tuple[Any, Path], cfg: Config, tmp_path: Path
) -> None:
    conn, data = world
    _complete(data, day(4))
    notify(conn, NOTIFY, day(4), data, _discard, messages=ZH_TW)
    assert (day_dir(data, day(4)) / "alerts.jsonl").is_file()
    assert not sync(tmp_path / "db.sqlite", cfg, data).rebuilt


def test_incomplete_day_is_not_frozen_and_rerun_sends_new_alert(
    cfg: Config, tmp_path: Path
) -> None:
    data, db_path = tmp_path / "data", tmp_path / "db.sqlite"
    write_day(data, day(1), repos=[repo("R_a", 100, full_name="o/a", meta=meta())])
    # 第一次收集 repos 來源失敗：當天只有 Search，run.json 記錄 R_a 缺快照。
    write_day(data, day(2), search_rows=[search("R_a", "o/a")])
    merged = {"trending_missing": [], "search_ok": True, "repos_missing": ["R_a"]}
    write_json(
        day_dir(data, day(2)) / RUN_FILE,
        {"date": "2026-11-02", "tracking_fresh": True, "merged": merged},
    )
    sync(db_path, cfg, data)
    conn = db.connect(db_path)
    try:
        notify(conn, NOTIFY, day(2), data, _discard, messages=ZH_TW)
    finally:
        conn.close()
    assert not (day_dir(data, day(2)) / "alerts.jsonl").exists()

    write_day(data, day(2), repos=[repo("R_a", 5100, full_name="o/a")])
    _complete(data, day(2))
    sync(db_path, cfg, data)
    sent: Sent = []
    conn = db.connect(db_path)
    try:
        result = notify(conn, NOTIFY, day(2), data, sent.append, messages=ZH_TW)
    finally:
        conn.close()
    assert result.alerts_sent == ["R_a"] and not result.summary_sent


@pytest.mark.parametrize("failure", ["interrupted", "missing_run", "stale_tracking"])
def test_incomplete_collection_waits_for_retry(failure: str, cfg: Config, tmp_path: Path) -> None:
    data, path = tmp_path / "data", tmp_path / "db.sqlite"
    write_day(data, day(1), repos=[repo("A", 100, meta=meta())])
    write_day(data, day(2), trending_rows=[trending("o/a")])
    folder = day_dir(data, day(2))
    if failure == "interrupted":
        write_json(folder / RUN_FILE, {"started_at": "2026-11-02T00:00:00+00:00"})
    if failure == "stale_tracking":
        write_day(data, day(2), repos=[repo("B", 50, meta=meta())])
        write_json(folder / RUN_FILE, {"tracking_fresh": False, "merged": {"repos_missing": []}})
    sync(path, cfg, data)
    sent: Sent = []
    conn = db.connect(path)
    try:
        reminder = notify(conn, NOTIFY, day(2), data, sent.append, messages=EN)
        assert reminder.reminder_sent and not reminder.summary_sent
    finally:
        conn.close()
    assert len(sent) == 1 and EN.incomplete_collection in sent[0].text
    assert not (folder / "notified.json").exists()
    assert not (folder / "alerts.jsonl").exists()

    write_day(data, day(2), repos=[repo("A", 3100)])
    _complete(data, day(2))
    sync(path, cfg, data)
    conn = db.connect(path)
    try:
        result = notify(conn, NOTIFY, day(2), data, sent.append, messages=EN)
        assert result.summary_sent and result.alerts_sent == ["A"]
        assert (folder / "alerts.jsonl").is_file()
    finally:
        conn.close()


def test_english_summary_and_alert(world: tuple[Any, Path]) -> None:
    conn, data = world
    sent: Sent = []
    notify(conn, NOTIFY, day(4), data, sent.append, messages=EN)
    summary, alert = (m.text for m in sent)
    assert summary == "\n".join(
        [
            "<b>⭐ starstrata daily summary</b>",
            "2026-11-04 · tracking 3 repos",
            "",
            "<b>📈 Most stars today</b>",
            '🥇 <a href="https://github.com/new/c">new/c</a> 🆕',
            "      <b>+10</b> today · Python · ★9",
            "      desc",
            "",
            "<b>🚀 Top daily gains</b> (tracked repos)",
            '1. <a href="https://github.com/o/a">o/a</a> 🔥  <b>+400</b> · ★520',
            '2. <a href="https://github.com/o/b">o/b</a>  <b>+1</b> · ★57',
            "",
            "New 1 · Spikes 1",
        ]
    )
    assert alert.splitlines()[:4] == [
        "🔥 <b>Spike alert</b> 2026-11-04",
        '<a href="https://github.com/o/a">o/a</a>',
        "★+400 today, 40.0× the recent average (10.0/day)",
        "★520 total · Python",
    ]
    assert [b.text for b in sent[0].buttons] == ["Open dashboard"]
    assert [b.text for b in sent[1].buttons] == ["GitHub", "Details"]


def test_english_messages_for_first_day_and_missing_snapshot() -> None:
    data = SummaryData(
        active=2,
        first_day=True,
        trending=[],
        gainers=[],
        new_ids=frozenset(),
        alert_ids=frozenset(),
    )
    text = format_summary(D1, data, EN)
    assert "The first day sets the baseline." in text and text.endswith("\n\nSpikes 0")
    assert format_summary(D1, None, EN).endswith(
        "No snapshots were imported today. Check the daily workflow."
    )
    line = RepoLine("R", "o/a", None, None, 1)
    assert "not enough history for a baseline" in format_alert(D1, AlertLine(line, 100, None), EN)


def test_summary_without_site_url_has_no_link() -> None:
    data = SummaryData(
        active=0,
        first_day=False,
        trending=[],
        gainers=[],
        new_ids=frozenset(),
        alert_ids=frozenset(),
    )
    message = summary_message(replace(NOTIFY, site_url=""), D1, data, ZH_TW)
    assert message.buttons == ()
    assert message.text.endswith("新上榜 0 個 · 爆紅 0 則")


def test_alert_buttons_encode_names() -> None:
    line = RepoLine("R_a/b+c", "o/a b", None, None, 1)
    message = alert_message(NOTIFY, D1, AlertLine(line, 100, None), ZH_TW)
    assert message.buttons == (
        Button("GitHub", "https://github.com/o/a%20b"),
        Button("看走勢", "https://example.com/s/#/repo/o/a%20b"),
    )
    no_site = alert_message(replace(NOTIFY, site_url=""), D1, AlertLine(line, 100, None), ZH_TW)
    assert [b.text for b in no_site.buttons] == ["GitHub"]


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (999, "999"),
        (1_000, "1k"),
        (19_262, "19.3k"),
        (999_949, "999.9k"),
        (999_950, "1M"),
        (1_250_000, "1.2M"),
    ],
)
def test_short_count(n: int, expected: str) -> None:
    assert short_count(n) == expected


def test_repo_names_are_escaped() -> None:
    line = RepoLine("R", 'evil/"x"<y>', None, None, 1)
    text = format_alert(D1, AlertLine(line, 100, None), ZH_TW)
    assert '"x"' not in text.split("\n")[1].split(">")[0]
    assert "&lt;y&gt;" in text
    assert "近期資料不足，以門檻判定" in text


@pytest.mark.parametrize(
    ("baseline", "expected"),
    [
        (0.0, "單日 +300 ★，近期日均 +0.0"),
        (-3.4, "單日 +300 ★，近期日均 -3.4"),
        (88.6, "單日 +300 ★，是近期日均 88.6 的 3.4 倍"),
        (1234.5, "單日 +300 ★，是近期日均 1,234.5 的 0.2 倍"),
    ],
)
def test_alert_baseline_sign(baseline: float, expected: str) -> None:
    text = format_alert(D1, AlertLine(RepoLine("R", "o/a", None, None, 1), 300, baseline), ZH_TW)
    assert expected in text


def test_missing_day_reminder_does_not_block_real_summary(
    world: tuple[Any, Path], cfg: Config, tmp_path: Path
) -> None:
    conn, data = world
    first: Sent = []
    notify(conn, NOTIFY, day(5), data, first.append, messages=ZH_TW)
    assert "今天沒有收到任何快照" in first[0].text
    write_day(data, day(5), repos=[repo("R_a", 530, full_name="o/a")])
    sync(tmp_path / "db.sqlite", cfg, data)
    conn2 = db.connect(tmp_path / "db.sqlite")
    try:
        second: Sent = []
        result = notify(conn2, NOTIFY, day(5), data, second.append, messages=ZH_TW)
    finally:
        conn2.close()
    assert result.summary_sent and "今天沒有收到任何快照" not in second[0].text
    third: Sent = []
    conn3 = db.connect(tmp_path / "db.sqlite")
    try:
        notify(conn3, NOTIFY, day(5), data, third.append, messages=ZH_TW)
    finally:
        conn3.close()
    assert third == []


@pytest.mark.parametrize(
    ("length", "expected"),
    [
        (TOP_DESCRIPTION_LIMIT, "a" * TOP_DESCRIPTION_LIMIT),
        (TOP_DESCRIPTION_LIMIT + 1, "a" * (TOP_DESCRIPTION_LIMIT - 1) + "…"),
    ],
)
def test_top_description_limit(length: int, expected: str) -> None:
    line = TrendingLine(1, "o/a", "R", 10, 100, None, "a" * length)
    data = SummaryData(
        active=1,
        first_day=False,
        trending=[line],
        gainers=[],
        new_ids=frozenset(),
        alert_ids=frozenset(),
    )
    assert f"\n{INDENT}{expected}\n" in format_summary(D1, data, ZH_TW)


@pytest.mark.parametrize(
    ("length", "expected"),
    [
        (DESCRIPTION_LIMIT, "a" * DESCRIPTION_LIMIT),
        (DESCRIPTION_LIMIT + 1, "a" * (DESCRIPTION_LIMIT - 1) + "…"),
    ],
)
def test_alert_description_limit(length: int, expected: str) -> None:
    line = RepoLine("R", "o/a", "a" * length, None, 1)
    text = format_alert(D1, AlertLine(line, 100, None), ZH_TW)
    assert text.split("\n")[-1] == expected


def _tops(cfg: Config, tmp_path: Path, tops: list[str | None]) -> tuple[Any, Path]:
    """第 n 天的第一名是 tops[n - 1]，GitHub 名次排第 2；None 表示當天沒有 Trending。"""
    data = tmp_path / "data"
    for n, name in enumerate(tops, start=1):
        rows = [trending("x/first", 1, stars=1), trending(name, 2, stars=1000 + n)] if name else []
        repos = [repo("R_x", 10, full_name="x/first", meta=meta())]
        if name and name != "o/unknown":
            repos.append(repo(f"R_{name[2:]}", 5000 + n, full_name=name, meta=meta()))
        write_day(data, day(n), repos=repos, trending_rows=rows)
    sync(tmp_path / "db.sqlite", cfg, data)
    return db.connect(tmp_path / "db.sqlite"), data


def test_streak_notice_starts_at_threshold_and_is_sent_once(cfg: Config, tmp_path: Path) -> None:
    conn, data = _tops(cfg, tmp_path, ["o/a"] * 4)
    try:
        below: Sent = []
        assert not notify(conn, NOTIFY, day(2), data, below.append, messages=ZH_TW).streak_sent
        assert "連霸" not in "".join(m.text for m in below)

        sent: Sent = []
        assert notify(conn, NOTIFY, day(3), data, sent.append, messages=ZH_TW).streak_sent
        again: Sent = []
        assert not notify(conn, NOTIFY, day(3), data, again.append, messages=ZH_TW).streak_sent
        following: Sent = []
        notify(conn, NOTIFY, day(4), data, following.append, messages=EN)
    finally:
        conn.close()
    summary, streak = sent[0], sent[-1]
    link = '<a href="https://github.com/o/a">o/a</a>'
    assert f"🥇 {link} 👑 連霸 3 天" in summary.text.split("\n")
    assert summary.text.count("👑") == 1
    assert streak.text.split("\n") == [
        "👑 <b>連霸第 3 天</b> 2026-11-03",
        link,
        "2026-11-01 起，Trending 今日新增 star 連續 3 天第一",
        "今日 +1,003 ★",
        "總計 5,003 ★ · Python",
        "desc",
    ]
    assert not streak.silent and [b.text for b in streak.buttons] == ["GitHub", "看走勢"]
    assert again == []
    assert "👑 <b>4 days at #1</b> 2026-11-04" in following[-1].text


def test_failed_streak_notice_is_retried(cfg: Config, tmp_path: Path) -> None:
    conn, data = _tops(cfg, tmp_path, ["o/a"] * 3)

    def flaky(message: Message) -> None:
        if message.text.startswith("👑"):
            raise RuntimeError("network")

    try:
        with pytest.raises(RuntimeError):
            notify(conn, NOTIFY, day(3), data, flaky, messages=ZH_TW)
        retry: Sent = []
        notify(conn, NOTIFY, day(3), data, retry.append, messages=ZH_TW)
    finally:
        conn.close()
    assert [m.text[:1] for m in retry] == ["👑"]


@pytest.mark.parametrize(
    ("tops", "expected"),
    [
        (["o/a", "o/b", "o/a", "o/a"], [("o/a", 1), ("o/b", 1), ("o/a", 2)]),
        (["o/a", None, "o/a"], [("o/a", 2)]),
        (["o/unknown", "O/Unknown"], [("O/Unknown", 2)]),
    ],
    ids=["interrupted", "missing-day", "no-node-id"],
)
def test_streak_boundaries(
    cfg: Config, tmp_path: Path, tops: list[str | None], expected: list[tuple[str, int]]
) -> None:
    conn, _ = _tops(cfg, tmp_path, tops)
    try:
        assert [(s.full_name, s.days) for s in streaks(conn, day(len(tops)))] == expected
    finally:
        conn.close()


def test_streak_is_not_reported_on_day_without_trending(cfg: Config, tmp_path: Path) -> None:
    conn, _ = _tops(cfg, tmp_path, ["o/a", "o/a", "o/a", None])
    try:
        assert day_streak(conn, day(3), 3) is not None
        assert day_streak(conn, day(4), 3) is None
    finally:
        conn.close()
