"""產生並發送每日摘要、爆紅警示與連霸通知。"""

from __future__ import annotations

import html
import json
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import quote

from starstrata.config import NotifyConfig
from starstrata.ingest import freeze_alerts
from starstrata.messages import Messages
from starstrata.queries import (
    AlertLine,
    RepoLine,
    Streak,
    TrendingLine,
    active_count,
    day_alerts,
    day_streak,
    is_first_day,
    is_ingested,
    new_repos,
    top_gainers,
    trending_top,
)
from starstrata.snapshots import RUN_FILE, collection_incomplete, day_dir, read_run, write_json
from starstrata.telegram import Button
from starstrata.translate import lookup

NOTIFIED_FILE = "notified.json"
DESCRIPTION_LIMIT = 120
# 今日新增最多的前 3 名附說明，長度上限較短。
TOP_DESCRIPTION_LIMIT = 50
MEDALS = ("🥇", "🥈", "🥉")
INDENT = "      "


@dataclass
class NotifyResult:
    summary_sent: bool = False
    alerts_sent: list[str] = field(default_factory=list)
    streak_sent: bool = False
    reminder_sent: bool = False


@dataclass(frozen=True)
class Message:
    text: str
    # True 時收訊者不會收到通知音。
    silent: bool
    buttons: tuple[Button, ...] = ()


@dataclass(frozen=True)
class SummaryData:
    active: int
    # day 之前沒有匯入過任何日期；新上榜與日增還沒有比較基準。
    first_day: bool
    trending: list[TrendingLine]
    gainers: list[RepoLine]
    new_ids: frozenset[str]
    alert_ids: frozenset[str]
    # 說明的鍵 → translation.target 的譯文，見 translate.text_key。
    translations: Mapping[str, str] = field(default_factory=dict)
    # 達到門檻的連霸，一定是 trending 的第一名。
    streak: Streak | None = None


def _link(full_name: str) -> str:
    url = f"https://github.com/{html.escape(full_name, quote=True)}"
    return f'<a href="{url}">{html.escape(full_name)}</a>'


def _description(text: str | None, limit: int = DESCRIPTION_LIMIT) -> str:
    if not text:
        return ""
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return html.escape(text)


def short_count(n: int) -> str:
    """1234 → 1.2k、1234567 → 1.2M，千以下原樣。"""
    for unit, size in (("M", 1_000_000), ("k", 1_000)):
        if n >= size or (unit == "M" and round(n / 1_000, 1) >= 1_000):
            return f"{n / size:.1f}".removesuffix(".0") + unit
    return str(n)


def _marks(node_id: str | None, data: SummaryData) -> str:
    if node_id is None:
        return ""
    marks = ""
    if node_id in data.new_ids and not data.first_day:
        marks += " 🆕"
    if node_id in data.alert_ids:
        marks += " 🔥"
    return marks


def _facts(language: str | None, stars: int | None) -> list[str]:
    facts = [html.escape(language)] if language else []
    if stars is not None:
        facts.append(f"★{short_count(stars)}")
    return facts


def _trending_lines(data: SummaryData, m: Messages) -> list[str]:
    lines = ["", f"<b>{m.trending_heading}</b>"]
    for i, t in enumerate(data.trending):
        gain = f"<b>+{t.gain:,}</b>" if t.gain is not None else ""
        facts = _facts(t.language, t.stars)
        if i < len(MEDALS):
            streak = ""
            if i == 0 and data.streak:
                streak = f" 👑 {m.streak_mark.format(n=data.streak.days)}"
            lines.append(f"{MEDALS[i]} {_link(t.full_name)}{_marks(t.node_id, data)}{streak}")
            detail = [m.gain_today.format(gain=gain)] if gain else []
            lines.append(INDENT + " · ".join(detail + facts))
            description = lookup(data.translations, t.description) or t.description
            if description:
                lines.append(INDENT + _description(description, TOP_DESCRIPTION_LIMIT))
        else:
            head = f"{i + 1}. {_link(t.full_name)}{_marks(t.node_id, data)}"
            lines.append(f"{head}  {gain}" if gain else head)
            if facts:
                lines.append(INDENT + " · ".join(facts))
    return lines


def format_summary(day: date, data: SummaryData | None, m: Messages) -> str:
    """data 為 None 表示當天沒有匯入快照。"""
    lines = [f"<b>{m.summary_title}</b>"]
    if data is None:
        lines += [day.isoformat(), "", m.no_snapshot]
        return "\n".join(lines)

    lines.append(m.tracking.format(day=day.isoformat(), n=f"{data.active:,}"))
    if data.first_day:
        lines += ["", m.first_day]
    if data.trending:
        lines += _trending_lines(data, m)
    if data.gainers:
        lines += ["", f"<b>{m.gainers_heading}</b>{m.gainers_scope}"]
        for i, repo in enumerate(data.gainers, start=1):
            stars = f" · ★{short_count(repo.stars)}" if repo.stars is not None else ""
            lines.append(
                f"{i}. {_link(repo.full_name)}{_marks(repo.node_id, data)}"
                f"  <b>+{repo.delta:,}</b>{stars}"
            )
    stats = [] if data.first_day else [m.stat_new.format(n=len(data.new_ids))]
    stats.append(m.stat_alerts.format(n=len(data.alert_ids)))
    lines += ["", " · ".join(stats)]
    return "\n".join(lines)


def summary_message(cfg: NotifyConfig, day: date, data: SummaryData | None, m: Messages) -> Message:
    buttons = (Button(m.open_dashboard, cfg.site_url),) if cfg.site_url else ()
    return Message(format_summary(day, data, m), silent=True, buttons=buttons)


def repo_page_url(site_url: str, full_name: str) -> str:
    """dashboard 的 repo 詳細頁網址，格式與 web/app.js 的 repoHref 一致。"""
    return f"{site_url}#/repo/" + "/".join(quote(part, safe="") for part in full_name.split("/"))


def _repo_buttons(cfg: NotifyConfig, full_name: str, m: Messages) -> tuple[Button, ...]:
    buttons = [Button("GitHub", f"https://github.com/{quote(full_name)}")]
    if cfg.site_url:
        buttons.append(Button(m.repo_page, repo_page_url(cfg.site_url, full_name)))
    return tuple(buttons)


def alert_message(
    cfg: NotifyConfig,
    day: date,
    alert: AlertLine,
    m: Messages,
    translations: Mapping[str, str] | None = None,
) -> Message:
    return Message(
        format_alert(day, alert, m, translations),
        silent=False,
        buttons=_repo_buttons(cfg, alert.repo.full_name, m),
    )


def _repo_details(
    repo: RepoLine | TrendingLine, m: Messages, translations: Mapping[str, str] | None
) -> list[str]:
    """總 star 與語言一行、說明一行；沒有資料的部分省略。"""
    detail = []
    if repo.stars is not None:
        detail.append(m.alert_total.format(n=f"{repo.stars:,}"))
    if repo.language:
        detail.append(html.escape(repo.language))
    lines = [" · ".join(detail)] if detail else []
    description = lookup(translations or {}, repo.description) or repo.description
    if description:
        lines.append(_description(description))
    return lines


def streak_message(
    cfg: NotifyConfig,
    day: date,
    streak: Streak,
    top: TrendingLine,
    m: Messages,
    translations: Mapping[str, str] | None = None,
) -> Message:
    """top 是 day 當天的第一名，也就是連霸中的 repo。"""
    lines = [
        f"👑 <b>{m.streak_title.format(n=streak.days)}</b> {day.isoformat()}",
        _link(top.full_name),
        m.streak_since.format(n=streak.days, start=streak.start.isoformat()),
    ]
    if top.gain is not None:
        lines.append(m.streak_gain.format(n=f"{top.gain:,}"))
    lines += _repo_details(top, m, translations)
    return Message("\n".join(lines), silent=False, buttons=_repo_buttons(cfg, top.full_name, m))


def format_alert(
    day: date, alert: AlertLine, m: Messages, translations: Mapping[str, str] | None = None
) -> str:
    repo = alert.repo
    if alert.baseline is None:
        baseline = m.alert_no_baseline
    elif alert.baseline > 0:
        ratio = alert.daily_stars / alert.baseline
        baseline = m.alert_ratio.format(value=f"{alert.baseline:,.1f}", ratio=f"{ratio:,.1f}")
    else:
        # 基準為 0 或負數時倍數沒有意義，只寫基準。
        baseline = m.alert_baseline.format(value=f"{alert.baseline:+,.1f}")
    lines = [
        f"🔥 <b>{m.alert_title}</b> {day.isoformat()}",
        _link(repo.full_name),
        m.alert_daily.format(n=f"{alert.daily_stars:,}", baseline=baseline),
    ]
    return "\n".join(lines + _repo_details(repo, m, translations))


def _load_log(path: Path) -> tuple[bool, list[str], bool]:
    """回傳 (摘要是否已發送, 已發送警示的 node_id, 連霸通知是否已發送)。"""
    if not path.is_file():
        return False, [], False
    loaded = json.loads(path.read_text(encoding="utf-8"))
    alerts = [str(a) for a in loaded.get("alerts", [])]
    return bool(loaded.get("summary")), alerts, bool(loaded.get("streak"))


def notify(
    conn: sqlite3.Connection,
    cfg: NotifyConfig,
    day: date,
    data_root: Path,
    send: Callable[[Message], None],
    *,
    messages: Messages,
    translations: Mapping[str, str] | None = None,
) -> NotifyResult:
    """發送 day 的摘要、每則警示與連霸通知；repos 收集完整時發送前先凍結當天警示，不完整時不凍結。

    每成功一則就寫入當天的 notified.json，重跑不重送。資料不完整的提醒不記錄。
    """
    folder = day_dir(data_root, day)
    log_path = folder / NOTIFIED_FILE
    summary_sent, sent_alerts, streak_sent = _load_log(log_path)
    result = NotifyResult()

    def save() -> None:
        log = {"summary": summary_sent, "alerts": sent_alerts, "streak": streak_sent}
        write_json(log_path, log)

    run = read_run(folder / RUN_FILE)
    ingested = is_ingested(conn, day)
    if not ingested or collection_incomplete(folder, run):
        if not summary_sent:
            reminder = (
                Message(f"{day.isoformat()}\n{messages.incomplete_collection}", silent=True)
                if ingested
                else summary_message(cfg, day, None, messages)
            )
            send(reminder)
            result.reminder_sent = True
        return result

    merged = run.get("merged")
    if (
        run.get("tracking_fresh") is True
        and isinstance(merged, dict)
        and merged.get("repos_missing") == []
    ):
        with conn:
            freeze_alerts(conn, data_root, day)
    alerts = day_alerts(conn, day)
    streak = day_streak(conn, day, cfg.streak_min_days)
    if not summary_sent:
        data = SummaryData(
            active=active_count(conn),
            first_day=is_first_day(conn, day),
            trending=trending_top(conn, day, cfg.trending_top),
            gainers=top_gainers(conn, day, cfg.top_gainers),
            new_ids=frozenset(r.node_id for r in new_repos(conn, day)),
            alert_ids=frozenset(a.repo.node_id for a in alerts),
            translations=translations or {},
            streak=streak,
        )
        send(summary_message(cfg, day, data, messages))
        summary_sent = result.summary_sent = True
        save()
    for alert in alerts:
        if alert.repo.node_id in sent_alerts:
            continue
        send(alert_message(cfg, day, alert, messages, translations))
        sent_alerts.append(alert.repo.node_id)
        result.alerts_sent.append(alert.repo.node_id)
        save()
    if streak and not streak_sent:
        top = trending_top(conn, day, 1)[0]
        send(streak_message(cfg, day, streak, top, messages, translations))
        streak_sent = result.streak_sent = True
        save()
    return result
