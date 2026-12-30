"""從 SQLite 產生 dashboard：複製 web/ 的靜態檔，並寫入 data/ 下的 JSON。

JSON 格式見 docs/DEVELOPMENT.md「Dashboard」。
"""

from __future__ import annotations

import itertools
import json
import logging
import re
import shutil
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from starstrata.config import AlertsConfig, Config
from starstrata.db import ACTIVE, OVERALL
from starstrata.messages import HTML_LANG, MESSAGES
from starstrata.notes import Note
from starstrata.queries import active_count, is_first_day, streaks, top_gainers
from starstrata.report_html import title, to_html, top_repos
from starstrata.reports import MONTHLY, WEEKLY, Period, parse_period, report_locale
from starstrata.site_page import fill_index, version_assets
from starstrata.snapshots import RUN_FILE, collection_incomplete, day_dir, read_run
from starstrata.starcore import Review
from starstrata.translate import lookup, normalize

# 日增排行的數量與爆紅警示列出的天數。
GAINERS_LIMIT = 50
ALERT_DAYS = 30
OVERALL_KEY = "all"
# 期間結束後這麼多天內的報告標為新報告。
REPORT_NEW_DAYS = 7
# 卡片走勢線涵蓋的資料日數。
SPARK_DAYS = 7

log = logging.getLogger(__name__)

# GitHub 的 owner 與 repo 名稱只含這些字元；用 full_name 組檔案路徑前先確認。
_SEGMENT = re.compile(r"[A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class SiteStats:
    latest: date | None
    repos: int


@dataclass(frozen=True)
class _Repo:
    node_id: str
    full_name: str
    description: str | None
    language: str | None
    created_at: str | None
    first_seen: str
    state: str
    last_snapshot: str | None
    stars: int | None
    topics: tuple[str, ...]


def _write(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _latest(conn: sqlite3.Connection) -> date | None:
    row = conn.execute("SELECT max(date) AS d FROM ingested_dates").fetchone()
    return date.fromisoformat(row["d"]) if row["d"] else None


def repo_path(full_name: str) -> Path | None:
    """repo 詳細檔相對於 data/repos 的路徑；名稱不是 owner/name 格式時回傳 None。"""
    parts = full_name.split("/")
    if len(parts) != 2 or not all(_SEGMENT.fullmatch(p) and p not in (".", "..") for p in parts):
        return None
    return Path(parts[0]) / f"{parts[1]}.json"


def _description_fields(translations: Mapping[str, str], description: str | None) -> dict[str, Any]:
    """description_tr 是譯文，沒有譯文時為 None；tr_native 表示原文就是目標語言。"""
    translated = lookup(translations, description)
    native = (
        translated is not None and description is not None and translated == normalize(description)
    )
    return {"description": description, "description_tr": translated, "tr_native": native}


class _Context:
    def __init__(
        self,
        conn: sqlite3.Connection,
        latest: date | None,
        translations: Mapping[str, str],
        notes: Mapping[str, Note],
        reviews: Mapping[str, Review],
        featured: tuple[str, ...] = (),
    ) -> None:
        self.translations = translations
        self.notes = notes
        self.reviews = reviews
        self.featured = frozenset(featured)
        self.repos = {
            r["node_id"]: _Repo(
                node_id=r["node_id"],
                full_name=r["full_name"],
                description=r["description"],
                language=r["language"],
                created_at=r["created_at"][:10] if r["created_at"] else None,
                first_seen=r["first_seen"],
                state=r["state"],
                last_snapshot=r["last_snapshot"],
                stars=r["stars"],
                topics=tuple(json.loads(r["topics"])) if r["topics"] else (),
            )
            for r in conn.execute(
                "SELECT r.*, s.stars FROM repos r "
                "LEFT JOIN repo_daily s ON s.node_id = r.node_id AND s.date = r.last_snapshot"
            )
        }
        self.first_day = latest is None or is_first_day(conn, latest)
        day = latest.isoformat() if latest else ""
        self.new_ids = (
            set() if self.first_day else {n for n, r in self.repos.items() if r.first_seen == day}
        )
        self.hot_ids = {
            r["node_id"] for r in conn.execute("SELECT node_id FROM alerts WHERE date = ?", (day,))
        }
        self.spark_days = [
            date.fromisoformat(r["date"])
            for r in conn.execute(
                "SELECT date FROM ingested_dates WHERE date <= ? ORDER BY date DESC LIMIT ?",
                (day, SPARK_DAYS),
            )
        ][::-1]
        self.window: dict[str, dict[date, int]] = {}
        if self.spark_days:
            start = self.spark_days[0] - timedelta(days=1)
            for r in conn.execute(
                "SELECT node_id, date, stars FROM repo_daily WHERE date >= ?", (start.isoformat(),)
            ):
                self.window.setdefault(r["node_id"], {})[date.fromisoformat(r["date"])] = r["stars"]

    def spark(self, node_id: str | None) -> list[int | None] | None:
        """最近 SPARK_DAYS 個資料日的日增 star；不在 repos 表的 repo 為 None。"""
        if node_id is None or node_id not in self.repos:
            return None
        stars = self.window.get(node_id, {})
        out: list[int | None] = []
        for d in self.spark_days:
            today, before = stars.get(d), stars.get(d - timedelta(days=1))
            out.append(today - before if today is not None and before is not None else None)
        return out

    def item(
        self, rank: int, full_name: str, node_id: str | None, period_stars: int | None
    ) -> dict[str, Any]:
        repo = self.repos.get(node_id) if node_id else None
        return {
            "rank": rank,
            "full_name": repo.full_name if repo else full_name,
            "language": repo.language if repo else None,
            "period_stars": period_stars,
            "stargazers": repo.stars if repo else None,
            **_description_fields(self.translations, repo.description if repo else None),
            "created_at": repo.created_at if repo else None,
            "is_new": node_id in self.new_ids,
            "is_hot": node_id in self.hot_ids,
            "spark": self.spark(node_id),
            "has_note": (repo.full_name if repo else full_name).lower() in self.notes,
            "topics": [t for t in repo.topics if t in self.featured] if repo else [],
        }

    def review(self, full_name: str) -> dict[str, str] | None:
        review = self.reviews.get(full_name.lower())
        return {"url": review.url, "rating": review.rating} if review else None

    def note(self, full_name: str) -> dict[str, Any] | None:
        note = self.notes.get(full_name.lower())
        if note is None:
            return None
        return {
            "text": note.text,
            "article_url": note.article_url,
            "updated": note.updated.isoformat(),
        }


def _tracked(ctx: _Context) -> list[dict[str, Any]]:
    """period_stars 是最新資料日的日增 star；rank 是輸出順序的名次，前端換排序時重新編號。"""
    items: list[dict[str, Any]] = []
    for r in ctx.repos.values():
        if r.state != ACTIVE:
            continue
        item = ctx.item(0, r.full_name, r.node_id, None) | {"first_seen": r.first_seen}
        spark = item["spark"]
        item["period_stars"] = spark[-1] if spark else None
        items.append(item)
    items.sort(
        key=lambda i: (
            i["period_stars"] is None,
            -(i["period_stars"] or 0),
            -(i["stargazers"] or 0),
            i["full_name"].lower(),
        )
    )
    return [item | {"rank": n} for n, item in enumerate(items, start=1)]


def _run_status(data_root: Path | None, latest: date | None) -> dict[str, Any]:
    """最新資料日期的收集完成時間、合併結果與未完成標記。"""
    if data_root is None or latest is None:
        return {"collected_at": None, "run": None}
    folder = day_dir(data_root, latest)
    run = read_run(folder / RUN_FILE)
    status: dict[str, Any] = {}
    if merged := run.get("merged"):
        status = {
            "trending_missing": merged.get("trending_missing", []),
            "search_ok": merged.get("search_ok"),
            "repos_missing": len(merged.get("repos_missing", [])),
        }
    if collection_incomplete(folder, run):
        status["incomplete"] = True
    return {"collected_at": run.get("finished_at"), "run": status or None}


def _meta(
    conn: sqlite3.Connection,
    cfg: Config,
    ctx: _Context,
    latest: date | None,
    data_root: Path | None,
) -> dict[str, Any]:
    alerts = cfg.alerts
    return {
        "data_date": latest.isoformat() if latest else None,
        "tracked_count": active_count(conn),
        "is_first_day": ctx.first_day,
        "new_count": None if ctx.first_day else len(ctx.new_ids),
        "hot_count": None if ctx.first_day else len(ctx.hot_ids),
        "timezone": cfg.schedule.timezone.key,
        "locale": cfg.i18n.locale,
        "translation_lang": cfg.translation.target or None,
        "topics": list(cfg.topics.featured),
        "alert_rule": {
            "baseline_days": alerts.baseline_days,
            "multiplier": alerts.multiplier,
            "min_daily_stars": alerts.min_daily_stars,
            "cooldown_days": alerts.cooldown_days,
        },
        "streak_min_days": cfg.notify.streak_min_days,
        **_run_status(data_root, latest),
    }


def _trending_prev_date(conn: sqlite3.Connection, day: date) -> str | None:
    """day 之前最近一個有 Trending 資料的日期。"""
    row = conn.execute(
        "SELECT max(date) AS d FROM trending_entries WHERE date < ?", (day.isoformat(),)
    ).fetchone()
    return str(row["d"]) if row["d"] else None


def _trending(
    conn: sqlite3.Connection, cfg: Config, ctx: _Context, day: date, prev_date: str | None
) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """prev_date 那天有同期間、同語言的榜時，Item 加上 prev_rank：那天的名次，沒上榜為 None。

    依 node_id 比對；查不到 node_id 的列改用不分大小寫的 full_name。
    """
    by_node: dict[tuple[str, str, str], int] = {}
    by_name: dict[tuple[str, str, str], int] = {}
    # prev_date 收集到的榜。沒收集到的榜無法判斷名次變化。
    compared: set[tuple[str, str]] = set()
    for r in conn.execute(
        "SELECT period, language, node_id, full_name, rank FROM trending_entries WHERE date = ?",
        (prev_date,),
    ):
        compared.add((r["period"], r["language"]))
        if r["node_id"] is not None:
            by_node[(r["period"], r["language"], r["node_id"])] = r["rank"]
        by_name[(r["period"], r["language"], r["full_name"].lower())] = r["rank"]

    def prev_rank(r: sqlite3.Row) -> int | None:
        if r["node_id"] is not None:
            return by_node.get((r["period"], r["language"], r["node_id"]))
        return by_name.get((r["period"], r["language"], r["full_name"].lower()))

    keys = [OVERALL_KEY, *cfg.trending.languages]
    out: dict[str, dict[str, list[dict[str, Any]]]] = {
        period: {key: [] for key in keys} for period in cfg.trending.periods
    }
    rows = conn.execute(
        "SELECT period, language, rank, full_name, node_id, stars_in_period "
        "FROM trending_entries WHERE date = ? ORDER BY period, language, rank",
        (day.isoformat(),),
    )
    for r in rows:
        key = OVERALL_KEY if r["language"] == OVERALL else r["language"]
        page = out.get(r["period"], {}).get(key)
        if page is None:
            continue
        item = ctx.item(r["rank"], r["full_name"], r["node_id"], r["stars_in_period"])
        if (r["period"], r["language"]) in compared:
            item["prev_rank"] = prev_rank(r)
        page.append(item)
    return out


def _new(conn: sqlite3.Connection, ctx: _Context, day: date) -> list[dict[str, Any]]:
    """新上榜依今日 Trending 新增 star 排序；只出現在 Search 的 repo 沒有今日新增，排在後面。

    from_search 表示這個 repo 不在今日的 daily Trending、只由今日的 Search 找到。
    """
    if ctx.first_day:
        return []
    gains = {
        r["node_id"]: r["gain"]
        for r in conn.execute(
            "SELECT node_id, max(stars_in_period) AS gain FROM trending_entries "
            "WHERE date = ? AND period = 'daily' AND node_id IS NOT NULL GROUP BY node_id",
            (day.isoformat(),),
        )
    }
    searched = {
        r["node_id"]
        for r in conn.execute("SELECT node_id FROM search_hits WHERE date = ?", (day.isoformat(),))
    }
    ids = sorted(
        ctx.new_ids,
        key=lambda n: (
            gains.get(n) is None,
            -(gains.get(n) or 0),
            -(ctx.repos[n].stars or 0),
            ctx.repos[n].full_name,
        ),
    )
    return [
        ctx.item(i, ctx.repos[n].full_name, n, gains.get(n))
        | {"from_search": n not in gains and n in searched}
        for i, n in enumerate(ids, start=1)
    ]


def _judged_by_other_rule(row: sqlite3.Row, cfg: AlertsConfig) -> bool:
    """警示不符合目前的門檻：判定之後改過 [alerts]，凍結的警示不重新判定。"""
    stars, baseline = row["daily_stars"], row["baseline"]
    return stars < cfg.min_daily_stars or (
        baseline is not None and stars < cfg.multiplier * baseline
    )


def _alerts(
    conn: sqlite3.Connection, cfg: AlertsConfig, ctx: _Context, day: date
) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT date, node_id, daily_stars, baseline FROM alerts WHERE date > ? "
        "ORDER BY date DESC, daily_stars DESC",
        ((day - timedelta(days=ALERT_DAYS)).isoformat(),),
    )
    listed = [r for r in rows if r["node_id"] in ctx.repos]
    return {
        "items": [
            {
                "date": r["date"],
                "full_name": ctx.repos[r["node_id"]].full_name,
                "added": r["daily_stars"],
                "baseline": r["baseline"],
            }
            for r in listed
        ],
        "other_rule": any(_judged_by_other_rule(r, cfg) for r in listed),
    }


def _streaks(
    conn: sqlite3.Connection, ctx: _Context, day: date, min_days: int
) -> list[dict[str, Any]]:
    """達到 min_days 天的所有連霸，新的在前；ongoing 表示到最近一個有總榜資料的日子仍是第一。"""
    found = streaks(conn, day)
    items = []
    for s in reversed(found):
        if s.days < min_days:
            continue
        repo = ctx.repos.get(s.node_id) if s.node_id else None
        items.append(
            {
                "full_name": repo.full_name if repo else s.full_name,
                "start": s.start.isoformat(),
                "end": s.end.isoformat(),
                "days": s.days,
                "peak": s.peak,
                "ongoing": s is found[-1],
            }
        )
    return items


def _search_order(ctx: _Context) -> list[_Repo]:
    owners = set(_page_owners(ctx).values())
    repos = (r for r in ctx.repos.values() if r.node_id in owners)
    return sorted(repos, key=lambda r: (-(r.stars or 0), r.full_name))


def _search_index(ctx: _Context) -> list[list[Any]]:
    return [[r.full_name, r.language, r.stars or 0] for r in _search_order(ctx)]


def _search_full(ctx: _Context) -> list[list[Any]]:
    """與 search-index 同順序的 [full_name, 原文說明, 譯文, topics]。

    沒有譯文，或原文已是目標語言時，譯文為 None。
    """
    rows: list[list[Any]] = []
    for r in _search_order(ctx):
        fields = _description_fields(ctx.translations, r.description)
        translated = None if fields["tr_native"] else fields["description_tr"]
        rows.append([r.full_name, r.description, translated, list(r.topics)])
    return rows


def _page_owners(ctx: _Context) -> dict[str, str]:
    """詳細檔路徑（不分大小寫）→ 使用該路徑的 node_id。

    改名或刪除後重建的 repo 可能與舊紀錄同名；優先不是 gone、最近有快照的。
    """
    owners: dict[str, str] = {}
    ranked = sorted(ctx.repos.values(), key=lambda r: r.last_snapshot or "", reverse=True)
    ranked.sort(key=lambda r: (r.state == "gone", r.last_snapshot is None))
    for r in ranked:
        path = repo_path(r.full_name)
        if path is not None:
            owners.setdefault(str(path).lower(), r.node_id)
    return owners


class _Groups:
    """依 node_id 排序的查詢結果，按 node_id 遞增順序逐個取出，不一次讀進記憶體。"""

    def __init__(self, conn: sqlite3.Connection, sql: str) -> None:
        self._groups = itertools.groupby(conn.execute(sql), key=lambda r: str(r["node_id"]))
        self._current = next(self._groups, None)

    def take(self, node_id: str) -> list[sqlite3.Row]:
        """node_id 必須以遞增順序傳入。"""
        while self._current is not None and self._current[0] < node_id:
            self._current = next(self._groups, None)
        if self._current is None or self._current[0] != node_id:
            return []
        rows = list(self._current[1])
        self._current = next(self._groups, None)
        return rows


def repo_series(
    snapshots: list[tuple[str, int]], backfill: list[tuple[str, int]]
) -> tuple[list[list[Any]], list[list[Any]]]:
    """合併回補與快照，回傳 (star 累計點, 每日新增 star)。

    第一筆快照之前用回補資料，之後用快照。每個點附來源：b 為回補，s 為快照。
    每日新增只在快照前一天也有快照時才計算。
    """
    first_snapshot = snapshots[0][0] if snapshots else None
    points: list[list[Any]] = []
    daily: list[list[Any]] = []
    total = 0
    for d, added in backfill:
        total += added
        if first_snapshot is None or d < first_snapshot:
            points.append([d, total, "b"])
            daily.append([d, added, "b"])
    previous: tuple[date, int] | None = None
    for d, stars in snapshots:
        points.append([d, stars, "s"])
        current = date.fromisoformat(d)
        if previous is not None and current - previous[0] == timedelta(days=1):
            daily.append([d, stars - previous[1], "s"])
        previous = (current, stars)
    return points, daily


def _report_names(
    conn: sqlite3.Connection, ctx: _Context, owners: Mapping[str, str]
) -> dict[str, str]:
    """只改寫歷史名稱指向單一 node_id，且詳細頁仍屬於該 repo 的連結。"""
    rows = conn.execute(
        """
        SELECT lower(full_name) AS name, min(node_id) AS id FROM (
            SELECT full_name, node_id FROM repos
            UNION ALL SELECT full_name, node_id FROM trending_entries
            UNION ALL SELECT full_name, node_id FROM search_hits
        ) GROUP BY lower(full_name) HAVING count(DISTINCT node_id) = 1
        """
    )
    published = set(owners.values())
    return {r["name"]: ctx.repos[r["id"]].full_name for r in rows if r["id"] in published}


def _reports(
    reports_root: Path,
    data: Path,
    github_repo: str | None,
    locale: str,
    repo_names: Mapping[str, str],
) -> list[tuple[Period, dict[str, Any]]]:
    """把 reports_root 下的週報與月報轉成 data/reports/ 的 JSON，回傳新的在前的期間與索引項目。

    locale 用於沒有標題的報告；lang 依報告內容判斷，報告可能以先前的 locale 產生。
    """
    found: list[tuple[Period, dict[str, Any]]] = []
    for kind in (WEEKLY, MONTHLY):
        for path in sorted((reports_root / kind).glob("*.md")):
            period = parse_period(kind, path.stem)
            if period is None:
                log.warning("略過無法辨識期間的報告 %s", path)
                continue
            md = path.read_text(encoding="utf-8")
            lang = report_locale(md)
            url = (
                f"https://github.com/{github_repo}/blob/HEAD/{reports_root.name}/{kind}/{path.name}"
                if github_repo
                else None
            )
            item = {
                "kind": kind,
                "period": period.label,
                "start": period.start.isoformat(),
                "end": period.end.isoformat(),
                "title": title(md) or period.title(MESSAGES[locale]),
                "lang": HTML_LANG[lang] if lang else None,
                "url": url,
            }
            gain_fmt = MESSAGES[lang].pick_gain if lang else "{gain}"
            body = to_html(md, gain_fmt, repo_names=repo_names)
            _write(data / "reports" / kind / f"{period.label}.json", item | {"html": body})
            found.append((period, item | {"top": top_repos(md)}))
    found.sort(key=lambda f: (f[0].end, f[0].kind == MONTHLY), reverse=True)
    return found


def build_site(
    conn: sqlite3.Connection,
    cfg: Config,
    out_dir: Path,
    web_dir: Path,
    generated_at: datetime,
    translations: Mapping[str, str] | None = None,
    data_root: Path | None = None,
    github_repo: str | None = None,
    notes: Mapping[str, Note] | None = None,
    reports_root: Path | None = None,
    reviews: Mapping[str, Review] | None = None,
) -> SiteStats:
    """把整個網站寫進空目錄 out_dir。

    translations 是 translation.target 的說明譯文，見 translate.load；沒有設定翻譯時為空。
    data_root 是快照根目錄，用來讀最新資料日期的 run.json；為 None 時 collected_at 與 run 為 null。
    github_repo 是網站所屬的 GitHub repo（owner/name），填入頁尾連結；None 時不顯示連結。
    notes 是作者短評，key 是小寫的 full_name，見 notes.load_notes。
    reports_root 是週報與月報的根目錄；為 None 時報告清單是空的。
    reviews 是 starcore 的評測，key 是小寫的 full_name，見 starcore.load_reviews。
    """
    shutil.copytree(web_dir, out_dir, dirs_exist_ok=True)
    index = out_dir / "index.html"
    if index.is_file():
        index.write_text(
            version_assets(
                fill_index(index.read_text(encoding="utf-8"), cfg, github_repo), out_dir
            ),
            encoding="utf-8",
        )
    data = out_dir / "data"
    latest = _latest(conn)
    ctx = _Context(
        conn, latest, translations or {}, notes or {}, reviews or {}, cfg.topics.featured
    )
    known = {r.full_name.lower() for r in ctx.repos.values()}
    for key in sorted(set(ctx.notes) - known):
        log.warning("notes.toml 的 %s 對不到任何 repo", key)

    meta = _meta(conn, cfg, ctx, latest, data_root) | {
        "generated_at": generated_at.isoformat(timespec="seconds")
    }
    trending: dict[str, Any] = {p: {} for p in cfg.trending.periods}
    new: list[dict[str, Any]] = []
    daily: list[dict[str, Any]] = []
    tracked: list[dict[str, Any]] = []
    alerts: dict[str, Any] = {"items": [], "other_rule": False}
    streak_items: list[dict[str, Any]] = []
    prev_date = _trending_prev_date(conn, latest) if latest else None
    meta["trending_prev_date"] = prev_date
    if latest:
        trending = _trending(conn, cfg, ctx, latest, prev_date)
        new = _new(conn, ctx, latest)
        daily = [
            ctx.item(i, r.full_name, r.node_id, r.delta)
            for i, r in enumerate(top_gainers(conn, latest, GAINERS_LIMIT), start=1)
        ]
        alerts = _alerts(conn, cfg.alerts, ctx, latest)
        streak_items = _streaks(conn, ctx, latest, cfg.notify.streak_min_days)
        tracked = _tracked(ctx)
    owners = _page_owners(ctx)
    reports = (
        _reports(reports_root, data, github_repo, cfg.i18n.locale, _report_names(conn, ctx, owners))
        if reports_root
        else []
    )
    _write(data / "reports" / "index.json", {"items": [item for _, item in reports]})
    meta["reports_new"] = (
        sum(1 for period, _ in reports if (latest - period.end).days <= REPORT_NEW_DAYS)
        if latest
        else 0
    )
    meta["top_gainer"] = (
        {"full_name": daily[0]["full_name"], "delta": daily[0]["period_stars"]} if daily else None
    )
    _write(data / "meta.json", meta)
    _write(data / "trending.json", trending)
    _write(data / "new.json", {"items": new})
    _write(data / "daily.json", {"items": daily})
    _write(data / "alerts.json", alerts)
    _write(data / "streaks.json", {"items": streak_items})
    _write(data / "tracked.json", {"items": tracked})
    _write(data / "search-index.json", _search_index(ctx))
    _write(data / "search-full.json", _search_full(ctx))

    snapshots = _Groups(conn, "SELECT node_id, date, stars FROM repo_daily ORDER BY node_id, date")
    backfill = _Groups(
        conn, "SELECT node_id, date, stars_added FROM star_backfill ORDER BY node_id, date"
    )
    trending_rows = _Groups(
        conn,
        "SELECT node_id, date, period, language, rank FROM trending_entries "
        "WHERE node_id IS NOT NULL ORDER BY node_id, date DESC, language, period",
    )
    count = 0
    for r in conn.execute("SELECT * FROM repos ORDER BY node_id"):
        node_id = r["node_id"]
        points, daily_series = repo_series(
            [(s["date"], s["stars"]) for s in snapshots.take(node_id)],
            [(b["date"], b["stars_added"]) for b in backfill.take(node_id)],
        )
        history = trending_rows.take(node_id)
        path = repo_path(r["full_name"])
        if path is None or owners.get(str(path).lower()) != node_id:
            continue
        repo = ctx.repos[node_id]
        _write(
            data / "repos" / path,
            {
                "full_name": r["full_name"],
                **_description_fields(ctx.translations, r["description"]),
                "topics": json.loads(r["topics"]) if r["topics"] else [],
                "language": r["language"],
                "archived": bool(r["archived"]),
                "created_at": repo.created_at,
                "first_seen": r["first_seen"],
                "state": r["state"],
                "stargazers": repo.stars,
                "points": points,
                "daily": daily_series,
                "trending": [
                    [t["date"], t["period"], t["language"] or None, t["rank"]] for t in history
                ],
                "note": ctx.note(r["full_name"]),
                "starcore": ctx.review(r["full_name"]),
            },
        )
        count += 1
    return SiteStats(latest=latest, repos=count)
