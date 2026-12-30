"""dashboard（web/）的瀏覽器測試。資料見 conftest.py 的 write_fixture_data()。"""

from __future__ import annotations

import itertools
import re
from datetime import datetime, timedelta
from typing import Any

import pytest
from playwright.sync_api import FloatRect, Locator, Page, Route, expect

from starstrata.messages import ZH_TW
from tests.e2e.conftest import (
    COLLECTED_AT,
    GITHUB_REPO,
    SEARCH_ONLY_NEW,
    SITE_URL,
    STARCORE_URL,
    STARFAULT_URL,
    Patch,
    store_seen,
)

pytestmark = pytest.mark.e2e
COLLECTED = datetime.fromisoformat(COLLECTED_AT)

# 介面文字：移除 repo 說明、名稱、作者短評、報告內容等資料後的文字與屬性。
_UI_TEXT_JS = """() => {
  const c = document.body.cloneNode(true);
  c.querySelectorAll('.desc,.pop,.d-desc,.note-box,.dd-snip,.topics,.name,.dd-name,td.repo,'
    + '.report,.rp-toc ol,.rp-toc-m ol,.rp-tops,.foot-src span:not(.sr)').forEach(e => e.remove());
  const attrs = [...c.querySelectorAll('[aria-label],[title],[placeholder]')].map(e =>
    ["aria-label", "title", "placeholder"].map(a => e.getAttribute(a)).join(" "));
  return c.innerText + ' ' + attrs.join(' ') + ' ' + document.title;
}"""
_CJK = re.compile(r"[㐀-鿿＀-￯　-〿぀-ヿ]")

ROUTES = [
    "#/trending",
    "#/tracked",
    "#/new",
    "#/daily",
    "#/alerts",
    "#/streaks",
    "#/reports",
    "#/reports/weekly/2026-W47",
    "#/repo/hot/rocket",
    "#/repo/o/steady",
]


def _kpi(page: Page, label: str) -> str:
    # 數字與註記分兩行顯示，比對時接成一行
    dd = page.locator(".kpi", has=page.locator("dt", has_text=label)).locator("dd")
    return dd.inner_text().replace("\n", "")


def _cards(page: Page) -> list[str]:
    expect(page.locator(".card").first).to_be_visible()
    return page.locator(".card .name a").all_inner_texts()


def _card(page: Page, name: str) -> Locator:
    return page.locator(".card", has=page.locator(".name", has_text=name))


def _loaded(page: Page) -> None:
    expect(page.locator("#view h1").first).to_be_attached()
    page.wait_for_load_state("networkidle")


# 等兩個畫格：rAF 與 IntersectionObserver 的回呼都在繪製前執行，之後再斷言「沒有發生」的事。
_TWO_FRAMES = "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"


def _with_run(**run: Any) -> Any:
    base = {"trending_missing": [], "search_ok": True, "repos_missing": 0}
    return lambda meta: meta | {"run": base | run}


def test_trending_rank_changes(page: Page, base_url: str) -> None:
    page.goto(base_url)
    expect(page.locator(".head-count")).to_have_text("共 4 筆・依 GitHub Trending 的名次排序")
    assert _cards(page) == ["o/steady", "hot/rocket", "late/single", "o/typed"]
    expect(_card(page, "o/steady").locator(".rk-chg")).to_have_count(0)
    entered = _card(page, "hot/rocket").locator(".rk-chg.in")
    expect(entered).to_contain_text("進榜")
    expect(entered).to_have_attribute("title", "11-23 未上榜")
    single = _card(page, "late/single")
    expect(single.locator(".rk-chg")).to_have_count(0)
    expect(single.locator(".flag.new")).to_have_count(1)
    down = _card(page, "o/typed").locator(".rk-chg.down")
    expect(down).to_have_text("↓2")
    expect(down).to_have_attribute("title", "較 11-23 下降 2 名")


def test_trending_rank_up(page: Page, base_url: str, patch_json: Patch) -> None:
    def climb(body: Any) -> Any:
        typed = next(it for it in body["daily"]["all"] if it["full_name"] == "o/typed")
        typed["prev_rank"] = 6
        return body

    patch_json("trending", climb)
    page.goto(base_url)
    up = _card(page, "o/typed").locator(".rk-chg.up")
    expect(up).to_have_text("↑2")
    expect(up).to_have_attribute("title", "較 11-23 上升 2 名")
    expect(_card(page, "o/typed").locator(".sr", has_text="較 11-23 上升 2 名")).to_have_count(1)


def test_trending_filters_and_sort_in_url(page: Page, base_url: str) -> None:
    page.goto(base_url)
    page.locator('#filters [data-lang="python"]').click()
    expect(page).to_have_url(f"{base_url}#/trending?lang=python")
    expect(page.locator('#filters [data-lang="python"]')).to_have_attribute("aria-pressed", "true")
    assert _cards(page) == ["o/steady"]

    page.goto(f"{base_url}#/trending?sort=stars")
    expect(page.locator(".head-count")).to_have_text("共 4 筆・依新增 star 排序")
    assert _cards(page) == ["hot/rocket", "o/steady", "o/typed", "late/single"]
    expect(page.locator(".rk-chg")).to_have_count(0)

    page.locator('#filters [data-period="weekly"]').click()
    expect(page).to_have_url(f"{base_url}#/trending?period=weekly&sort=stars")
    expect(page.locator(".head-count")).to_have_text("共 1 筆・依新增 star 排序")


def test_trending_unknown_filters_are_removed_from_url(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/trending?lang=bogus&period=x")
    expect(page.locator(".head-count")).to_have_text("共 4 筆・依 GitHub Trending 的名次排序")
    expect(page).to_have_url(f"{base_url}#/trending")


def test_trending_empty_filter(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/trending?lang=rust")
    expect(page.get_by_text("Rust 目前沒有上榜的 repo")).to_be_visible()
    page.get_by_role("button", name="顯示全部語言").click()
    expect(page.locator(".head-count")).to_have_text("共 4 筆・依 GitHub Trending 的名次排序")


@pytest.mark.parametrize(
    ("route", "title"),
    [("#/new", "今天沒有 Rust 的新上榜 repo"), ("#/daily", "日增排行沒有 Rust 的 repo")],
    ids=["new", "daily"],
)
def test_new_and_daily_language_filter_empty_state(
    page: Page, base_url: str, route: str, title: str
) -> None:
    page.goto(f"{base_url}{route}?lang=rust")
    _loaded(page)
    expect(page.locator("#view .empty h2")).to_have_text(title)
    page.get_by_role("button", name="顯示全部語言").click()
    expect(page.locator("#view .card").first).to_be_visible()


def test_trending_missing_board(page: Page, base_url: str, patch_json: Patch) -> None:
    patch_json("meta", _with_run(trending_missing=[{"period": "daily", "language": "rust"}]))
    page.goto(f"{base_url}#/trending?lang=rust")
    expect(page.get_by_text("今日・Rust 沒有收集到資料")).to_be_visible()
    expect(page.locator("#notice")).to_contain_text("有部分 Trending 榜沒有收集到資料：今日・Rust")


def test_data_exactly_36_hours_old_has_no_notice(page: Page, base_url: str) -> None:
    page.clock.set_fixed_time(COLLECTED + timedelta(hours=36))
    page.goto(base_url)
    expect(page.locator("#hdrUpd")).to_have_text("・07:38 更新")
    _loaded(page)
    expect(page.locator("#notice")).to_be_hidden()


@pytest.mark.parametrize(
    ("lang", "text"), [("zh", "07:38 更新"), ("en", "Updated 07:38")], ids=["zh", "en"]
)
def test_update_time_is_visible_on_mobile(
    page: Page, base_url: str, base_url_en: str, lang: str, text: str
) -> None:
    page.set_viewport_size({"width": 390, "height": 800})
    page.goto((base_url if lang == "zh" else base_url_en) + "#/trending")
    _loaded(page)
    upd = page.locator("#hdrUpd")
    expect(upd).to_be_visible()
    assert upd.inner_text() == text
    expect(page.locator("#hdrDate")).to_be_visible()


def test_phone_shows_the_first_card_early(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(base_url)
    box = page.locator("ol.grid .card").first.bounding_box()
    assert box and box["y"] <= 640
    search = page.locator(".search").bounding_box()
    theme = page.locator("#themeBtn").bounding_box()
    assert search and theme
    assert search["x"] + search["width"] == theme["x"] + theme["width"]


@pytest.mark.parametrize("touch", [True], indirect=True)
@pytest.mark.parametrize("route", ["#/trending", "#/new", "#/alerts", "#/repo/hot/rocket"])
def test_touch_targets_are_at_least_44px(page: Page, base_url: str, route: str) -> None:
    """從控制項中心往上下各量到點不到為止。分段按鈕會被外框裁切，不在此列。"""
    page.goto(base_url + route)
    _loaded(page)
    toggle = page.locator("[data-filters-toggle]")
    if toggle.count():
        toggle.click()
    sizes = page.locator(
        ".brand, .theme-btn, .tab, .btn, .chip, .ai, .link-btn, a.fam-btn, .data .repo a"
    ).evaluate_all(
        """els => els.filter(e => e.checkVisibility()).map(e => {
            e.scrollIntoView({ block: 'center', inline: 'center' });
            const r = e.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
            const hit = d => e.contains(document.elementFromPoint(x, y + d));
            let up = 0, down = 0;
            while (up < 44 && hit(-up - 1)) up++;
            while (down < 44 && hit(down + 1)) down++;
            return [e.textContent.trim().slice(0, 20), up + down + 1];
        })"""
    )
    assert sizes and [s for s in sizes if s[1] < 43] == []


def test_stale_and_partial_notice(page: Page, base_url: str, patch_json: Patch) -> None:
    patch_json("meta", _with_run(search_ok=False, repos_missing=3))
    page.clock.set_fixed_time(COLLECTED + timedelta(hours=36, minutes=1))
    page.goto(base_url)
    notice = page.locator("#notice")
    expect(notice).to_contain_text("資料超過一天未更新，最後更新 11-24 07:38。")
    expect(notice).to_contain_text("2026-11-24 的 GitHub Search 沒有成功，新上榜可能不完整。")
    expect(notice).to_contain_text("有 3 個 repo 在 2026-11-24 沒有收集到數字。")


def test_interrupted_collection_notice(page: Page, base_url: str, patch_json: Patch) -> None:
    patch_json("meta", _with_run(incomplete=True))
    page.goto(base_url)
    expect(page.locator("#notice")).to_contain_text("2026-11-24 的收集尚未完成")


def _scroll_to_list_end(page: Page) -> None:
    page.locator("#listMore").scroll_into_view_if_needed()


def test_new_shows_search_only_and_more(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/new")
    search_only = _card(page, "s/new-00")
    expect(search_only.locator(".per.src")).to_have_text("來自 Search，沒有今日 Trending 數字")
    expect(search_only.locator(".delta")).to_have_count(0)

    total = SEARCH_ONLY_NEW + 1
    expect(page.locator(".card")).to_have_count(24)
    _scroll_to_list_end(page)
    expect(page.locator(".card")).to_have_count(total)
    expect(page.locator("#listMore")).to_have_text(f"已顯示全部 {total} 筆")
    trending_only = _card(page, "late/single")
    expect(trending_only.locator(".delta")).to_have_text("—")
    expect(trending_only.locator(".per.src")).to_have_count(0)


def test_daily_ranks_by_gain(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/daily")
    assert _cards(page)[:2] == ["hot/rocket", "late/burst"]
    expect(page.locator(".card").first.locator(".delta")).to_have_text("+900")


def test_alerts_rule_and_rows(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/alerts")
    expect(page.locator(".rule")).to_have_text(
        "規則當日新增 ≥ 近 7 日平均的 3 倍，且至少 200 star。同一 repo 7 天內只警示一次；"
        "歷史不足 7 天時，只看 200 star 門檻。"
    )
    expect(page.locator(".head-count")).to_have_text(
        "共 2 則・依日期由新到舊，同一天只在第一列寫日期"
    )
    rows = page.locator(".data tbody tr")
    expect(rows).to_have_count(2)
    # 兩則都是最新資料日：日期只寫在第一列並標「今日」，第二列的日期只給螢幕閱讀器
    expect(rows.nth(0).locator("td.date .flag.hot")).to_have_text("今日")
    expect(rows.nth(1)).to_have_class("cont")
    expect(rows.nth(1).locator("td.date .sr")).to_have_text("2026-11-24")
    # 同一天的列之間不畫分隔線
    expect(rows.nth(0).locator("td").first).to_have_css("border-bottom-color", "rgba(0, 0, 0, 0)")
    hot = rows.filter(has_text="hot/rocket")
    expect(hot.locator('td[data-label="近 7 日平均"]')).to_have_text("10")
    expect(hot.locator(".mult")).to_have_text("×90.0")
    burst = rows.filter(has_text="late/burst")
    expect(burst.locator('td[data-label="近 7 日平均"]')).to_have_text("基準不足")
    expect(burst.locator('td[data-label="倍數"]')).to_have_text("—")


def test_alert_multiplier_uses_unrounded_average(
    page: Page, base_url: str, patch_json: Patch
) -> None:
    def fractional(body: Any) -> Any:
        body["items"][0].update(added=3003, baseline=181 / 7)
        return body

    patch_json("alerts", fractional)
    page.goto(f"{base_url}#/alerts")
    row = page.locator(".data tbody tr").first
    expect(row.locator('td[data-label="近 7 日平均"]')).to_have_text("25.9")
    expect(row.locator(".mult")).to_have_text("×116.1")


def test_alerts_from_before_a_rule_change_are_explained(
    page: Page, base_url: str, patch_json: Patch
) -> None:
    patch_json("alerts", lambda body: body | {"other_rule": True})
    page.goto(f"{base_url}#/alerts")
    expect(page.locator(".rule")).to_contain_text(
        "只看 200 star 門檻。門檻調整前的警示照當時的設定判定。"
    )


def test_multiplier_bars_use_log_scale(page: Page, base_url: str, patch_json: Patch) -> None:
    def ratios(body: Any) -> Any:
        rows = [("o/a", 300, 100.0), ("o/b", 1000, 10.0), ("o/c", 900, None)]
        body["items"] = [
            {"date": "2026-11-24", "full_name": n, "added": a, "baseline": b} for n, a, b in rows
        ]
        return body

    patch_json("alerts", ratios)
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{base_url}#/alerts")
    bars = page.locator(".mult-bar")
    expect(bars).to_have_count(2)
    # ×100 是最長的 120 px；×3 依對數刻度是 ln 3 / ln 100 × 120 ≈ 29 px，線性刻度只有 4 px
    assert [b["width"] for b in (x.bounding_box() for x in bars.all()) if b] == [120, 29]


def test_alert_rows_on_mobile_put_numbers_in_three_columns(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 360, "height": 800})
    page.goto(f"{base_url}#/alerts")
    rows = page.locator(".data tbody tr")
    expect(rows).to_have_count(2)
    cols = rows.first.evaluate("e => getComputedStyle(e).gridTemplateColumns.split(' ').length")
    assert cols == 3
    expect(rows.first.locator("td.date")).to_be_visible()
    expect(rows.nth(1).locator("td.date")).to_be_hidden()
    # owner 自成一行，repo 名稱從下一行開始
    expect(rows.first.locator(".repo .own")).to_have_css("display", "block")


def test_streaks_page(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/trending")
    page.locator('#tabs a[href="#/streaks"]').click()
    expect(page.locator("#view h1")).to_have_text("連霸紀錄")
    expect(page.locator(".head-count")).to_have_text("共 1 段・依日期由新到舊")
    rows = page.locator(".data tbody tr")
    # hot/rocket 只有最後一天第一，沒有達到 3 天
    expect(rows).to_have_count(1)
    expect(rows.locator("td.date")).to_have_text("2026-11-16 – 2026-11-23")
    expect(rows.locator('td[data-label="連霸天數"]')).to_have_text("8")
    expect(rows.locator('td[data-label="單日最高 ★"]')).to_have_text("+50")
    rows.locator(".repo a").click()
    expect(page).to_have_url(f"{base_url}#/repo/o/steady")


def test_ongoing_streak_without_gain(page: Page, base_url: str, patch_json: Patch) -> None:
    def ongoing(body: Any) -> Any:
        return {"items": [it | {"ongoing": True, "peak": None} for it in body["items"]]}

    patch_json("streaks", ongoing)
    page.goto(f"{base_url}#/streaks")
    row = page.locator(".data tbody tr")
    expect(row.locator(".flag.hot")).to_have_text("進行中")
    expect(row.locator('td[data-label="單日最高 ★"]')).to_have_text("—")


def test_no_streaks_shows_empty_state(page: Page, base_url: str, patch_json: Patch) -> None:
    patch_json("streaks", lambda body: {"items": []})
    page.goto(f"{base_url}#/streaks")
    expect(page.locator(".empty h2")).to_have_text("還沒有連霸紀錄")
    expect(page.locator(".empty p")).to_contain_text("連續 3 天")


def test_chart_x_axis_has_three_labels_on_mobile(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 360, "height": 800})
    page.goto(f"{base_url}#/repo/hot/rocket")
    labels = page.locator('#chartCum svg text[text-anchor="middle"]')
    expect(labels).to_have_count(3)


def test_reports_list(page: Page, base_url: str) -> None:
    page.goto(base_url)
    badge = page.locator('#tabs a[href="#/reports"] .badge')
    expect(badge).to_contain_text("新")
    # 「新」是實心主色，數量徽章是中性底，都不隨分頁選中狀態改變
    expect(badge).to_have_css("background-color", _color(page, "--accent"))
    expect(badge).to_have_css("color", _color(page, "--on-accent"))
    count = page.locator('#tabs a[href="#/new"] .badge')
    expect(count).to_have_css("background-color", _color(page, "--bg"))
    page.locator('#tabs a[href="#/reports"]').click()
    page.mouse.move(0, 0)
    expect(badge).to_have_css("background-color", _color(page, "--accent"))
    expect(page.locator(".rp-year h2")).to_have_text(["2026", "2025"])
    expect(page.locator(".rp-year.block")).to_have_count(2)
    expect(page.locator(".rp-item").first).to_have_css("border-top-width", "0px")
    items = page.locator(".rp-item")
    expect(items).to_have_count(3)
    expect(items.nth(0)).to_contain_text("2026-W47")
    flag = items.nth(0).locator(".flag.new")
    expect(flag).to_have_count(1)
    expect(flag).to_have_css("background-color", _color(page, "--accent"))
    expect(items.nth(1).locator(".flag.new")).to_have_count(0)
    expect(items.nth(0).locator(".rp-tops")).to_contain_text("hot/rocket")

    page.locator('[data-rkind="monthly"]').click()
    expect(page).to_have_url(f"{base_url}#/reports?kind=monthly")
    expect(page.locator(".rp-item")).to_have_count(1)


def test_report_reader(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/reports/weekly/2026-W47")
    report = page.locator(".report")
    expect(report.locator(".rp-sec h2").first).to_have_text("摘要")
    expect(report.locator('.rp-sec[data-sec="new"] .block-head p')).to_have_text(ZH_TW.sec_new)
    expect(report.locator(".rp-stat b")).to_have_text("3 個")
    expect(report.locator('a[href="#/repo/hot/rocket"]')).to_have_count(2)
    expect(report.locator("code")).to_have_text("m")
    expect(report.locator(".rp-pick dt")).to_have_text(["在做什麼", "為何受關注"])
    hidden = report.get_by_text("hidden-repo")
    expect(hidden).to_be_hidden()
    more = report.locator("[data-more-rows]")
    expect(more).to_have_text("另有 1 個")
    more.click()
    expect(hidden).to_be_visible()
    expect(more).to_have_count(0)
    expect(report.locator(".rp-more-rows tr").first).to_be_focused()
    # 同一天的警示之間沒有分隔線，不同天之間有
    cells = report.locator(".rp-data").last.locator("tbody tr td:first-child")
    expect(cells.nth(0)).to_have_css("border-bottom-color", "rgba(0, 0, 0, 0)")
    expect(cells.nth(1)).not_to_have_css("border-bottom-color", "rgba(0, 0, 0, 0)")
    expect(page.locator(".rp-meta")).to_have_text(
        "2026-11-16 – 11-22 · 每週一產生，涵蓋上週一到週日"
    )
    expect(page.locator(".rp-src")).to_have_attribute(
        "href", f"https://github.com/{GITHUB_REPO}/blob/HEAD/reports/weekly/2026-W47.md"
    )
    nav = page.locator(".rp-nav a")
    expect(nav).to_have_count(1)
    expect(nav).to_have_text("上一期 2026-W46")

    report.locator('a[href="#/repo/hot/rocket"]').first.click()
    expect(page.locator("h1")).to_contain_text("hot/rocket")
    page.locator(".back[data-back]").click()
    expect(page).to_have_url(f"{base_url}#/reports/weekly/2026-W47")


@pytest.mark.parametrize("touch", [False, True], indirect=True)
def test_report_back_restores_expanded_link(page: Page, base_url: str, patch_json: Patch) -> None:
    def repeated(body: Any) -> Any:
        link = '<a href="#/repo/hot/rocket">hot/rocket</a>'
        return body | {"html": body["html"].replace("hidden-repo", link)}

    patch_json("reports/weekly/2026-W47", repeated)
    page.goto(f"{base_url}#/reports/weekly/2026-W47")
    page.locator("[data-more-rows]").click()
    link = page.locator(".rp-more-rows a")
    link.evaluate("a => a.scrollIntoView({block: 'center'})")
    y = page.evaluate("window.scrollY")
    link.click()
    expect(page.locator("h1")).to_contain_text("hot/rocket")
    page.go_back()
    expect(link).to_be_focused()
    expect(link).to_be_in_viewport()
    page.wait_for_function("y => Math.abs(window.scrollY - y) < 2", arg=y)
    page.reload()
    expect(link).to_be_focused()
    expect(link).to_be_in_viewport()


def test_back_and_reload_focus_the_link_that_was_clicked(page: Page, base_url: str) -> None:
    page.goto(base_url)
    _loaded(page)
    link = page.locator("#view .card .name a").nth(1)
    link.click()
    expect(page.locator("#view h1")).to_be_focused()
    page.go_back()
    expect(link).to_be_focused()
    page.reload()
    expect(link).to_be_focused()


def test_report_not_found(page: Page, base_url: str, failed_requests: list[str]) -> None:
    page.goto(f"{base_url}#/reports/weekly/2099-W01")
    expect(page.get_by_text("找不到這份報告")).to_be_visible()
    assert failed_requests == [f"{base_url}data/reports/weekly/2099-W01.json"]
    failed_requests.clear()


def test_repo_with_backfill(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/repo/hot/rocket")
    expect(page.locator("h1")).to_contain_text("hot/rocket")
    assert _kpi(page, "總 star") == "1,970"
    assert _kpi(page, "近 7 日新增") == "+960"
    assert _kpi(page, "近 30 日新增") == "+975含回補推算"
    assert _kpi(page, "Trending 上榜天數") == "1天"
    expect(page.locator("#chartCum svg")).to_have_count(1)
    expect(page.locator("#chartDaily svg")).to_have_count(1)


def _touch_tap(page: Page, x: float, y: float) -> None:
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 1})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def test_chart_tip_stays_after_touch_tap_until_tapping_elsewhere(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/repo/hot/rocket")
    _loaded(page)
    chart = page.locator("#chartDaily")
    chart.scroll_into_view_if_needed()
    box = chart.bounding_box()
    assert box
    # 繪圖區右緣（右邊界 12px）內側是最後一天的長條
    _touch_tap(page, box["x"] + box["width"] - 14, box["y"] + box["height"] / 2)
    page.evaluate(_TWO_FRAMES)
    tip = chart.locator(".tip")
    expect(tip).to_be_visible()
    expect(tip.locator(".t-date")).to_have_text("2026-11-24")
    head = _box(page, "#view h1")
    _touch_tap(page, head["x"] + 4, head["y"] + head["height"] / 2)
    expect(tip).to_be_hidden()


def test_repo_with_estimated_days(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/repo/o/gappy")
    expect(page.locator("h1")).to_contain_text("o/gappy")
    assert _kpi(page, "近 7 日新增") == "+28含推算"
    expect(page.locator(".legend").first).to_contain_text("推算")
    page.locator("#chartDaily").press("End")
    expect(page.locator("#chartDaily .tip")).to_have_text("2026-11-24+4推算")
    page.locator("#chartCum").press("End")
    expect(page.locator("#chartCum .tip")).to_have_text("2026-11-2472 ★每日實測")


def test_repo_with_fewer_stars_shows_negative_gains(
    page: Page, base_url: str, patch_json: Patch
) -> None:
    def reverse(body: Any) -> Any:
        counts = [c for _, c, _ in body["points"]][::-1]
        body["points"] = [[d, c, s] for (d, _, s), c in zip(body["points"], counts, strict=True)]
        return body

    # o/gappy 的快照是 11-16、11-20、11-24 的 40、56、72，反過來後每天推算 -4。
    patch_json("repos/o/gappy", reverse)
    page.goto(f"{base_url}#/repo/o/gappy")
    expect(page.locator("h1")).to_contain_text("o/gappy")
    assert _kpi(page, "近 7 日新增") == "-28含推算"
    assert _kpi(page, "近 30 日新增") == "-32含推算"
    tile = page.locator(".kpi", has=page.locator("dt", has_text="近 7 日新增")).locator("dd")
    expect(tile).to_have_class("neg")
    chart = page.locator("#chartDaily")
    zero = float(chart.locator("line.zero").get_attribute("y1") or "nan")
    bars = chart.locator("svg > rect")
    expect(bars).to_have_count(8)
    for i in range(8):
        assert float(bars.nth(i).get_attribute("y") or "nan") == pytest.approx(zero)
        assert float(bars.nth(i).get_attribute("height") or "0") > 1
    chart.focus()
    chart.press("End")
    expect(chart.locator(".t-val")).to_have_text("-4")


@pytest.mark.parametrize(("width", "title"), [(390, "24px"), (1280, "28px")])
def test_note_and_review_headings_keep_their_size_under_repo_title(
    page: Page, base_url: str, width: int, title: str
) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{base_url}#/repo/hot/rocket")
    expect(page.locator(".d-head h1")).to_have_css("font-size", title)
    expect(page.locator("#view .core-box h2")).to_have_css("font-size", "14px")
    page.goto(f"{base_url}#/repo/o/steady")
    expect(page.locator(".note-box h2")).to_have_css("font-size", "14px")


def test_repo_with_note_and_translation(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/repo/o/steady")
    note = page.locator(".note-box")
    expect(note).to_contain_text("穩定的參考實作。")
    expect(note).to_contain_text("更新於 2026-11-20")
    expect(note.locator("a")).to_have_attribute("href", "https://example.com/steady")
    # 短評框與原文框一樣填滿卡片寬度
    nb, ob = _box(page, ".note-box"), _box(page, ".d-orig")
    assert nb["x"] + nb["width"] == pytest.approx(ob["x"] + ob["width"], abs=1)
    expect(page.locator(".d-desc p").first).to_have_text("穩定成長")
    expect(page.locator(".d-desc p").first).to_have_attribute("lang", "zh-TW")
    orig = page.locator(".d-orig")
    expect(orig.locator("summary")).to_have_text("AI 翻譯・顯示原文")
    expect(orig.locator(".orig")).to_be_hidden()
    orig.locator("summary").click()
    expect(orig.locator(".orig")).to_have_text("steady")
    assert _kpi(page, "Trending 上榜天數") == "9天"


def test_trending_history_shows_ten_rows_until_expanded(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/repo/o/steady")
    block = page.locator("section.block", has=page.locator("h2", has_text="Trending 上榜紀錄"))
    rows = block.locator("tbody tr")
    expect(block.locator("tbody tr:visible")).to_have_count(10)
    total = rows.count()
    assert total > 10
    more = block.locator("[data-hist-more]")
    expect(more).to_have_text(f"顯示全部 {total} 筆")
    more.click()
    expect(block.locator("tbody tr:visible")).to_have_count(total)
    expect(more).to_have_count(0)
    expect(rows.nth(10)).to_be_focused()


def test_repo_with_single_snapshot(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/repo/late/single")
    expect(page.locator("h1")).to_contain_text("late/single")
    assert _kpi(page, "近 7 日新增") == "尚無資料"
    assert _kpi(page, "近 30 日新增") == "尚無資料"
    expect(page.get_by_text("歷史資料收集中")).to_be_visible()
    expect(page.locator(".note-box")).to_have_count(0)


def test_repo_not_found(page: Page, base_url: str, failed_requests: list[str]) -> None:
    page.goto(f"{base_url}#/repo/nobody/nothing")
    expect(page.get_by_text("找不到這個 repo")).to_be_visible()
    assert failed_requests == [f"{base_url}data/repos/nobody/nothing.json"]
    failed_requests.clear()


def _assert_page_title(page: Page, text: str) -> None:
    h1 = page.locator("#view h1")
    expect(h1).to_have_text(text)
    expect(h1).to_have_count(1)
    assert h1.evaluate("e => getComputedStyle(e).fontSize") == "20px"


def test_error_page_has_single_h1(page: Page, base_url: str) -> None:
    page.add_init_script(
        "window.__logged = []; console.error = e => window.__logged.push(String(e));"
    )
    page.route("**/data/meta.json", lambda route: route.abort())
    page.goto(f"{base_url}#/trending")
    _assert_page_title(page, "資料讀取失敗")
    assert page.evaluate("window.__logged.length") == 1


@pytest.mark.parametrize(
    ("route", "title"),
    [("#/repo/nobody/nothing", "找不到這個 repo"), ("#/reports/weekly/2099-W01", "找不到這份報告")],
    ids=["repo", "report"],
)
def test_not_found_page_has_single_h1(
    page: Page, base_url: str, failed_requests: list[str], route: str, title: str
) -> None:
    page.goto(base_url + route)
    _assert_page_title(page, title)
    page.wait_for_load_state("networkidle")
    assert len(failed_requests) == 1
    failed_requests.clear()


def test_spark_with_star_loss_stays_inside_its_box(
    page: Page, base_url: str, patch_json: Patch
) -> None:
    def shrink(data: Any) -> Any:
        items = [it | {"spark": [5, -40, 3, None, -2, 10, -15]} for it in data["items"]]
        return data | {"items": items}

    patch_json("tracked", shrink)
    page.goto(f"{base_url}#/tracked")
    spark = page.locator(".card svg.spark").first
    expect(spark).to_be_visible()
    ys = page.evaluate(
        """el => [...el.querySelectorAll('path, circle')].flatMap(n => n.tagName === 'circle'
            ? [+n.getAttribute('cy')]
            : [...n.getAttribute('d').matchAll(/[ML][\\d.]+,(-?[\\d.]+)/g)].map(m => +m[1]))""",
        spark.element_handle(),
    )
    assert ys and all(0 <= y <= 22 for y in ys)
    expect(page.locator(".card .sr", has_text="近 7 日共新增 -39 star").first).to_be_attached()


def test_cards_show_translation_note_and_spark(page: Page, base_url: str) -> None:
    page.goto(base_url)
    steady = _card(page, "o/steady")
    expect(steady.locator(".desc")).to_have_text("穩定成長")
    expect(steady.locator(".desc")).to_have_attribute("lang", "zh-TW")
    expect(steady.locator("button.ai")).to_have_text("AI 翻譯・原文")
    expect(steady.locator(".note-ic")).to_have_count(1)
    expect(steady.locator("svg.spark")).to_have_count(1)
    expect(steady.get_by_text("近 7 日共新增 35 star")).to_have_count(1)
    rocket = _card(page, "hot/rocket")
    expect(rocket.locator(".desc")).to_have_text("desc")
    expect(rocket.locator("button.ai")).to_have_count(0)
    expect(rocket.locator(".note-ic")).to_have_count(0)


def test_seen_merges_visits_from_another_tab(page: Page, base_url: str) -> None:
    page.goto(base_url)
    _loaded(page)
    other = page.context.new_page()
    other.goto(f"{base_url}#/new")
    expect(_card(other, "s/new-00")).to_be_visible()
    other.close()
    page.locator('#filters [data-lang="python"]').click()
    expect(page.locator('#filters [data-lang="python"]')).to_have_attribute("aria-pressed", "true")
    seen = page.evaluate("JSON.parse(localStorage.getItem('starstrata-seen'))")
    assert seen["s/new-00"] == seen["o/steady"] == "2026-11-24"


def test_unseen_marks_only_after_first_visit(page: Page, base_url: str) -> None:
    page.goto(base_url)
    expect(page.locator(".card")).to_have_count(4)
    expect(page.locator(".seen-dot")).to_have_count(0)

    store_seen(page, ["o/steady"])
    page.reload()
    expect(page.locator(".card")).to_have_count(4)
    expect(_card(page, "o/steady").locator(".seen-dot")).to_have_count(0)
    expect(_card(page, "o/typed").locator(".seen-dot")).to_have_count(1)


@pytest.mark.parametrize(
    ("term", "name", "snippet"),
    [
        ("rocket", "hot/rocket", None),
        ("rocketry", "hot/rocket", "#rocketry"),
        ("穩定", "o/steady", "穩定成長"),
    ],
)
def test_search(page: Page, base_url: str, term: str, name: str, snippet: str | None) -> None:
    page.goto(base_url)
    _loaded(page)
    page.locator("#q").fill(term)
    first = page.locator("#qList .dd-item").first
    expect(first.locator(".dd-name")).to_have_text(name)
    if snippet:
        expect(first).to_contain_text(snippet)
    page.locator("#q").press("Enter")
    expect(page).to_have_url(f"{base_url}#/repo/{name}")


@pytest.mark.parametrize(
    ("term", "marks"), [("hot/rocket", ["hot/", "rocket"]), ("T/Roc", ["t/", "roc"])]
)
def test_search_highlights_term_across_slash(
    page: Page, base_url: str, term: str, marks: list[str]
) -> None:
    page.goto(base_url)
    _loaded(page)
    page.locator("#q").fill(term)
    name = page.locator("#qList .dd-item").first.locator(".dd-name")
    expect(name).to_have_text("hot/rocket")
    expect(name.locator("mark")).to_have_text(marks)
    expect(name.locator(".own mark")).to_have_text(marks[0])


def test_search_ranks_name_prefix_before_owner_match(
    page: Page, base_url: str, patch_json: Patch
) -> None:
    patch_json("search-index", lambda rows: [["rocketeer/tools", None, 99999], *rows])
    page.goto(base_url)
    _loaded(page)
    page.locator("#q").fill("rocket")
    names = page.locator("#qList .dd-item .dd-name")
    expect(names).to_have_text(["hot/rocket", "rocketeer/tools"])


def test_search_delayed_full_index_preserves_selection(page: Page, base_url: str) -> None:
    held: list[Route] = []
    page.route("**/data/search-full.json", held.append)
    page.goto(base_url)
    _loaded(page)
    q = page.locator("#q")
    with page.expect_request("**/data/search-full.json"):
        q.fill("new-")
    second = page.locator("#qList .dd-item").nth(1)
    expect(second).to_be_visible()
    q.press("ArrowDown")
    name = second.locator(".dd-name").inner_text()
    held[0].continue_()
    page.wait_for_load_state("networkidle")
    expect(second).to_have_attribute("aria-selected", "true")
    q.press("Enter")
    expect(page.locator("h1")).to_contain_text(name)


@pytest.mark.parametrize("dismiss", ["escape", "clear"])
def test_search_closed_panel_ignores_arrows(page: Page, base_url: str, dismiss: str) -> None:
    page.goto(base_url)
    _loaded(page)
    q = page.locator("#q")
    q.fill("rocketry")
    expect(page.locator("#qList .dd-item")).to_have_count(1)
    if dismiss == "escape":
        q.press("Escape")
    else:
        page.locator("#qClear").click()
    expect(page.locator("#qPanel")).to_be_hidden()
    url = page.url
    q.press("ArrowDown")
    q.press("Enter")
    expect(page).to_have_url(url)
    expect(q).to_be_focused()


def _failing_search_index(page: Page) -> None:
    """第一次讀取 search-index 時連線失敗，之後照常回應。"""
    failed: list[bool] = []

    def handle(route: Route) -> None:
        if failed:
            route.fallback()
        else:
            failed.append(True)
            route.abort()

    page.route("**/data/search-index.json", handle)


@pytest.mark.parametrize("key", ["Enter", " "])
def test_search_retry_with_keyboard(page: Page, base_url: str, key: str) -> None:
    _failing_search_index(page)
    page.goto(base_url)
    page.locator("#q").fill("rocket")
    retry = page.locator("#qRetry")
    expect(retry).to_be_visible()
    page.locator("#q").press("Tab")
    expect(retry).to_be_focused()
    page.keyboard.press(key)
    expect(page.locator("#qList .dd-item .dd-name").first).to_have_text("hot/rocket")
    expect(page.locator("#q")).to_be_focused()


def test_search_retry_with_mouse_keeps_focus_in_search_box(page: Page, base_url: str) -> None:
    _failing_search_index(page)
    page.goto(base_url)
    page.locator("#q").fill("rocket")
    page.locator("#qRetry").click()
    expect(page.locator("#qList .dd-item .dd-name").first).to_have_text("hot/rocket")
    expect(page.locator("#q")).to_be_focused()


def test_search_index_failure_retries_when_search_box_is_focused_again(
    page: Page, base_url: str
) -> None:
    _failing_search_index(page)
    page.goto(base_url)
    _loaded(page)
    q = page.locator("#q")
    q.fill("rocket")
    expect(page.locator("#qRetry")).to_be_visible()
    q.blur()
    q.focus()
    expect(page.locator("#qList .dd-item .dd-name").first).to_have_text("hot/rocket")


def _next_day(page: Page) -> None:
    """瀏覽器時鐘跨過 UTC 日期後，分頁回到前景。"""
    page.clock.set_fixed_time(COLLECTED + timedelta(days=1, hours=2))
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")


def _add_repo(route: Route) -> None:
    """在兩份搜尋索引加入一個新 repo。"""
    rows = route.fetch().json()
    full = route.request.url.endswith("search-full.json")
    rows.append(["new/arrival", "freshly baked", None, []] if full else ["new/arrival", "Go", 7])
    route.fulfill(json=rows)


@pytest.mark.parametrize("refresh", ["next_day", "same_day"])
def test_search_finds_new_repos_after_refresh(page: Page, base_url: str, refresh: str) -> None:
    page.goto(base_url)
    _loaded(page)
    q, names = page.locator("#q"), page.locator("#qList .dd-item .dd-name")
    q.fill("rocketry")
    expect(names.first).to_have_text("hot/rocket")
    page.route("**/data/search-*.json", _add_repo)
    if refresh == "next_day":
        _next_day(page)
    else:
        page.clock.set_fixed_time(COLLECTED + timedelta(hours=3))
    q.fill("arrival")
    expect(names).to_have_text(["new/arrival"])
    q.fill("freshly")
    expect(names).to_have_text(["new/arrival"])


@pytest.mark.parametrize("refresh", ["next_day", "site_update"])
def test_search_restarts_pending_query_after_refresh(
    page: Page, base_url: str, refresh: str
) -> None:
    page.goto(base_url)
    _loaded(page)
    meta: list[Route] = []
    if refresh == "site_update":
        page.goto(f"{base_url}#/tracked")
        expect(page.locator("#moreBtn")).to_be_visible()
        page.clock.set_fixed_time(COLLECTED + timedelta(hours=3))
        page.route("**/data/meta.json", meta.append)
        with page.expect_request("**/data/meta.json"):
            page.go_back()

    held: list[Route] = []
    page.route("**/data/search-index.json", held.append, times=1)
    q, names = page.locator("#q"), page.locator("#qList .dd-item .dd-name")
    with page.expect_request("**/data/search-index.json"):
        q.fill("arrival")
    expect(page.locator("#qFoot")).to_contain_text("載入")
    page.route("**/data/search-*.json", _add_repo)
    if refresh == "next_day":
        _next_day(page)
    else:
        response = meta[0].fetch()
        meta[0].fulfill(json=response.json() | {"generated_at": "2026-11-24T02:00:00Z"})

    # 不再輸入也要看到新版結果，較晚回來的舊索引不能蓋過它。
    expect(names).to_have_text(["new/arrival"])
    held[0].continue_()
    page.wait_for_load_state("networkidle")
    q.fill("arriva")
    expect(names).to_have_text(["new/arrival"])


def test_search_keeps_selection_when_meta_requested_before_the_day_changed_loads(
    page: Page, base_url: str
) -> None:
    page.goto(base_url)
    _loaded(page)
    page.clock.set_fixed_time(COLLECTED + timedelta(hours=3))
    held: list[Route] = []
    page.route("**/data/meta.json", held.append, times=1)
    with page.expect_request("**/data/meta.json"):
        page.click('#tabs a[href="#/tracked"]')
    _next_day(page)
    q, items = page.locator("#q"), page.locator("#qList .dd-item")
    with page.expect_response("**/data/search-full.json"):
        q.fill("new-")
    expect(items.nth(1)).to_be_visible()
    page.evaluate(_TWO_FRAMES)
    q.press("ArrowDown")
    href = items.nth(1).locator("a").get_attribute("href")
    expect(page.locator("#view")).to_have_attribute("aria-busy", "true")
    response = held[0].fetch()
    held[0].fulfill(json=response.json() | {"generated_at": "2026-11-24T02:00:00Z"})
    expect(page.locator("#view")).not_to_have_attribute("aria-busy", "true")
    page.evaluate(_TWO_FRAMES)
    expect(items.nth(1)).to_have_attribute("aria-selected", "true")
    q.press("Enter")
    expect(page).to_have_url(f"{base_url}{href}")


def test_data_requests_revalidate_with_server(page: Page, base_url: str) -> None:
    page.add_init_script("""
      window.__fetches = [];
      const orig = window.fetch;
      window.fetch = (url, init) => {
        window.__fetches.push({ url: String(url), cache: init?.cache ?? null });
        return orig(url, init);
      };
    """)
    page.goto(f"{base_url}#/trending")
    _loaded(page)
    fetches: list[dict[str, Any]] = page.evaluate("window.__fetches")
    data = [f for f in fetches if "data/" in f["url"]]
    assert data
    assert all(f["cache"] == "no-cache" for f in data), data


def _outline(page: Page, selector: str) -> str:
    style: str = page.locator(selector).evaluate("e => getComputedStyle(e).outlineStyle")
    return style


def test_focus_moved_by_keyboard_action_shows_outline_except_page_title(
    page: Page, base_url: str
) -> None:
    page.goto(f"{base_url}#/trending")
    _loaded(page)
    page.locator('#view a[href="#/repo/o/steady"]').first.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#view h1")).to_be_focused()
    assert _outline(page, "#view h1") == "none"
    page.locator("[data-hist-more]").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#view tbody tr").nth(10)).to_be_focused()
    assert _outline(page, "#view tbody tr:focus") == "solid"


def test_report_toc_jump_by_keyboard_shows_outline_on_section(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 500})
    page.goto(f"{base_url}#/reports/weekly/2026-W47")
    _loaded(page)
    page.locator(".rp-toc").get_by_role("button", name="Star 成長最多").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#rp-s2")).to_be_focused()
    assert _outline(page, "#rp-s2") == "solid"


@pytest.mark.parametrize("action", ["open", "back", "filter"])
def test_search_keeps_focus_when_the_page_finishes_loading(
    page: Page, base_url: str, action: str
) -> None:
    page.goto(base_url)
    _loaded(page)
    if action == "back":
        page.locator("#view .name a").first.click()
        _loaded(page)
        expect(page.locator("#view h1")).to_be_focused()
    page.evaluate("dataCache.delete('meta')")
    held: list[Route] = []
    page.route("**/data/meta.json", held.append, times=1)
    with page.expect_request("**/data/meta.json"):
        if action == "open":
            page.click('#tabs a[href="#/tracked"]')
        elif action == "back":
            page.go_back()
        else:
            page.locator('#filters button[aria-pressed="false"]').first.click()
    q, items = page.locator("#q"), page.locator("#qList .dd-item")
    q.fill("new-")
    expect(items.first).to_be_visible()
    expect(page.locator("#view")).to_have_attribute("aria-busy", "true")
    held[0].continue_()
    expect(page.locator("#view")).not_to_have_attribute("aria-busy", "true")
    page.evaluate(_TWO_FRAMES)
    expect(q).to_be_focused()
    expect(items.first).to_be_visible()


def test_back_focuses_the_link_when_the_viewport_shrinks(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 390, "height": 500})
    page.goto(base_url)
    _loaded(page)
    link = page.locator("#view .name a").last
    link.click()
    _loaded(page)
    page.set_viewport_size({"width": 390, "height": 150})
    page.go_back()
    expect(link).to_be_focused()
    expect(link).not_to_be_in_viewport()


@pytest.mark.parametrize("action", ["reload", "forward_back"])
def test_link_scrolled_out_of_view_is_not_focused_again(
    page: Page, base_url: str, action: str
) -> None:
    page.set_viewport_size({"width": 390, "height": 500})
    page.goto(base_url)
    _loaded(page)
    link = page.locator("#view .name a").last
    link.click()
    _loaded(page)
    page.go_back()
    expect(link).to_be_focused()
    expect(link).to_be_in_viewport()
    page.evaluate("window.scrollTo(0, 0)")
    page.click("#themeBtn")
    page.evaluate(_TWO_FRAMES)
    if action == "reload":
        page.reload()
    else:
        page.go_forward()
        _loaded(page)
        page.go_back()
    expect(link).to_be_attached()
    _loaded(page)
    page.evaluate(_TWO_FRAMES)
    expect(link).not_to_be_focused()
    page.keyboard.press("Tab")
    page.evaluate(_TWO_FRAMES)
    assert page.evaluate("scrollY") == 0


@pytest.mark.parametrize("searching", [True, False])
@pytest.mark.parametrize("action", ["back", "reload"])
def test_scroll_is_restored_unless_searching(
    page: Page, base_url: str, action: str, searching: bool
) -> None:
    page.set_viewport_size({"width": 390, "height": 500})
    page.goto(base_url)
    _loaded(page)
    links = page.locator("#view .name a")
    links.last.scroll_into_view_if_needed()
    page.evaluate(_TWO_FRAMES)
    y = page.evaluate("scrollY")
    assert y > 200
    if action == "back":
        links.last.click()
        _loaded(page)
        page.evaluate("dataCache.delete('meta')")
    held: list[Route] = []
    page.route("**/data/meta.json", held.append, times=1)
    with page.expect_request("**/data/meta.json"):
        page.go_back() if action == "back" else page.reload()
    view, q = page.locator("#view"), page.locator("#q")
    expect(view).to_have_attribute("aria-busy", "true")
    if searching:
        page.keyboard.press("/")
        page.keyboard.type("e")
    held[0].continue_()
    expect(view).not_to_have_attribute("aria-busy", "true")
    page.evaluate(_TWO_FRAMES)
    if searching:
        expect(q).to_be_focused()
        expect(q).to_be_in_viewport()
    else:
        assert page.evaluate("scrollY") == pytest.approx(y, abs=2)


def test_search_ignores_keys_while_composing(page: Page, base_url: str) -> None:
    page.goto(base_url)
    _loaded(page)
    page.locator("#q").fill("rocket")
    expect(page.locator("#qList .dd-item").first).to_be_visible()
    # 結束組字的按鍵可能只帶 keyCode 229，isComposing 是 false。
    for init in ({"isComposing": True}, {"keyCode": 229}):
        for key in ("Enter", "Escape"):
            page.locator("#q").dispatch_event("keydown", {"key": key} | init)
    expect(page.locator("#q")).to_have_value("rocket")
    expect(page.locator("#qPanel")).to_be_visible()
    expect(page).to_have_url(base_url)


def test_search_without_results(page: Page, base_url: str) -> None:
    page.goto(base_url)
    page.locator("#q").fill("zzz-none")
    expect(page.locator("#qPanel")).to_contain_text("找不到符合「zzz-none」的 repo")
    page.locator("#q").press("Tab")
    expect(page.locator("#qPanel")).to_be_hidden()


def test_ai_popup_allows_selecting_and_card_foot_whitespace_opens_repo(
    page: Page, base_url: str
) -> None:
    page.goto(base_url)
    steady = _card(page, "o/steady")
    ai = steady.locator("button.ai")
    box = ai.bounding_box()
    assert box and box["height"] >= 24
    ai.click()
    pop = steady.locator(".pop")
    expect(pop).to_be_visible()
    pop.click()
    expect(pop).to_be_visible()
    page.keyboard.press("Escape")
    expect(pop).to_be_hidden()
    # 點擊 .c-foot 按鈕右側空白處仍能開啟 repo 詳細頁
    foot = steady.locator(".c-foot").bounding_box()
    assert foot
    page.mouse.click(foot["x"] + foot["width"] - 8, foot["y"] + foot["height"] / 2)
    expect(page).to_have_url(f"{base_url}#/repo/o/steady")


def test_open_ai_popup_stays_below_sticky_bars(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/tracked")
    _loaded(page)
    steady = _card(page, "o/steady")
    steady.locator("button.ai").click()
    pop = steady.locator(".pop")
    expect(pop).to_be_visible()
    top_at = "([x, y, sel]) => !!document.elementFromPoint(x, y)?.closest(sel)"
    box = pop.bounding_box()
    assert box
    x = box["x"] + box["width"] / 2
    assert page.evaluate(top_at, [x, box["y"] + box["height"] / 2, ".pop"])
    # 先捲到底讓吸頂列固定，再量它們的位置
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    page.evaluate(_TWO_FRAMES)
    bars = {bar: _box(page, bar) for bar in ["#subnav", "#filters"]}
    for bar, bar_box in bars.items():
        box = pop.bounding_box()
        assert box
        bar_mid = bar_box["y"] + bar_box["height"] / 2
        page.evaluate(f"window.scrollBy(0, {box['y'] + box['height'] / 2 - bar_mid})")
        page.evaluate(_TWO_FRAMES)
        expect(pop).to_be_visible()
        assert page.evaluate(top_at, [x, bar_mid, bar]), bar


def test_filter_scrolls_back_to_list_top(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/tracked")
    _loaded(page)
    _scroll_to_list_end(page)
    page.wait_for_function("window.scrollY > 400")
    before = page.evaluate("window.scrollY")
    page.locator('#filters [data-sort="total"]').click()
    expect(page).to_have_url(f"{base_url}#/tracked?sort=total")
    after = page.evaluate("window.scrollY")
    assert after < before - 100
    first_box = page.locator("#view .card, #view .trow").first.bounding_box()
    assert first_box and 0 < first_box["y"] < 600


def test_dense_cumulative_chart_omits_overlapping_dots(
    page: Page, base_url: str, patch_json: Patch
) -> None:
    """實測點密集時只保留最新點圓點，避免重疊成粗線。"""

    def many_days(body: Any) -> Any:
        from datetime import date, timedelta

        start = date(2026, 9, 1)
        pts = [[(start + timedelta(days=i)).isoformat(), 100 + i * 5, "s"] for i in range(80)]
        daily = [[(start + timedelta(days=i)).isoformat(), 5, "s"] for i in range(1, 80)]
        return body | {"points": pts, "daily": daily}

    patch_json("repos/o/steady", many_days)
    page.set_viewport_size({"width": 1200, "height": 800})
    page.goto(f"{base_url}#/repo/o/steady")
    expect(page.locator("#chartCum svg")).to_have_count(1)
    assert page.locator("#chartCum svg circle.pt-s").count() == 1


def test_tabs_and_kpis_share_the_same_order(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/trending")
    tabs = page.locator("#tabs a.tab")
    expect(tabs).to_have_count(7)
    assert [a.get_attribute("href") for a in tabs.all()] == [
        "#/trending",
        "#/alerts",
        "#/streaks",
        "#/new",
        "#/daily",
        "#/tracked",
        "#/reports",
    ]
    expect(page.locator('#tabs a[href="#/trending"]')).to_have_attribute("aria-current", "page")
    expect(page.locator(".kpi dt")).to_have_text(
        ["今日爆紅", "今日新上榜", "今日最高日增", "追蹤中 repo"]
    )
    assert [a.get_attribute("href") for a in page.locator(".kpi-link").all()] == [
        "#/alerts",
        "#/new",
        "#/daily",
        "#/tracked",
    ]
    page.locator('#tabs a[href="#/tracked"]').click()
    expect(page.locator("#kpis")).to_have_count(0)


def test_loading_kpis_use_the_same_order(page: Page, base_url: str) -> None:
    held: list[Route] = []
    page.route("**/data/meta.json", lambda route: held.append(route))
    page.goto(base_url)
    expect(page.locator(".kpi dt")).to_have_text(
        ["今日爆紅", "今日新上榜", "今日最高日增", "追蹤中 repo"]
    )
    expect(page.locator(".kpi .sk")).to_have_count(4)
    page.unroute("**/data/meta.json")
    held[0].fallback()
    expect(page.locator(".kpi .sk")).to_have_count(0)


def test_negative_gains_are_not_accent_colored(
    page: Page, base_url: str, patch_json: Patch
) -> None:
    def shrink(data: Any) -> Any:
        items = [
            it | {"period_stars": -7} if it["full_name"] == "o/typed" else it
            for it in data["items"]
        ]
        return data | {"items": items}

    patch_json("tracked", shrink)
    page.goto(f"{base_url}#/tracked")
    first = _card(page, "o/typed").locator(".delta")
    second = _card(page, "o/steady").locator(".delta")
    expect(first).to_have_text("-7")
    expect(first).to_have_class(re.compile(r"\bneg\b"))
    expect(second).not_to_have_class(re.compile(r"\bneg\b"))
    muted = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--muted')")
    color = first.evaluate("el => getComputedStyle(el).color")
    accent = second.evaluate("el => getComputedStyle(el).color")
    assert color != accent
    probe = page.evaluate(
        "c => { const d = document.createElement('i'); d.style.color = c; document.body.append(d);"
        " const v = getComputedStyle(d).color; d.remove(); return v; }",
        muted.strip(),
    )
    assert color == probe
    unit = _card(page, "o/typed").locator(".per").evaluate("el => getComputedStyle(el).color")
    assert unit == probe


def test_tracked_list_from_kpi(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/trending")
    page.locator('.kpi-link[href="#/tracked"]').click()
    expect(page).to_have_url(f"{base_url}#/tracked")
    expect(page.locator("#view h1")).to_have_text("追蹤中的 repo")
    expect(page.locator(".head-count")).to_have_text("共 36 個・依今日新增排序")
    assert _cards(page)[:4] == ["hot/rocket", "late/burst", "o/steady", "o/typed"]
    expect(page.locator(".card")).to_have_count(24)
    expect(page.locator("#listMore .list-status")).to_have_text("已顯示 24 / 36 筆")
    expect(page.locator("#moreBtn")).to_have_text("顯示更多（還有 12 筆）")
    _scroll_to_list_end(page)
    expect(page.locator(".card")).to_have_count(36)
    expect(page.locator("#listMore")).to_have_text("已顯示全部 36 筆")
    expect(page.locator("#live")).to_have_text("已顯示全部 36 筆")


def test_list_loads_more_without_moving_keyboard_focus(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/tracked")
    _loaded(page)
    expect(page.locator(".card")).to_have_count(24)
    last = page.locator(".card .name a").nth(23)
    href = last.get_attribute("href")
    last.focus()
    expect(page.locator(".card")).to_have_count(36)
    assert page.evaluate("document.activeElement.getAttribute('href')") == href


def test_list_keeps_loading_while_its_end_stays_in_view(
    page: Page, base_url: str, patch_json: Patch
) -> None:
    def more_items(data: Any) -> Any:
        extra = [it | {"full_name": f"extra/r{i:02}"} for i, it in enumerate(data["items"])]
        return data | {"items": data["items"] + extra + extra[:8]}

    patch_json("tracked", more_items)
    page.set_viewport_size({"width": 1440, "height": 2400})
    page.goto(f"{base_url}#/tracked")
    # 第一次判定接上第 2 批；接上後清單底部仍在範圍內時要再接，否則停在 48 筆。
    page.wait_for_function("document.querySelectorAll('.card').length > 48")
    page.wait_for_function(
        "document.querySelectorAll('.card').length === 80"
        " || document.querySelector('#listMore').getBoundingClientRect().top > innerHeight + 400"
    )
    assert page.evaluate("window.scrollY") == 0


def test_list_loads_with_button_without_intersection_observer(page: Page, base_url: str) -> None:
    page.add_init_script("delete window.IntersectionObserver")
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/tracked")
    _loaded(page)
    _scroll_to_list_end(page)
    expect(page.locator(".card")).to_have_count(24)
    page.locator("#moreBtn").click()
    expect(page.locator(".card")).to_have_count(36)
    expect(page.locator("#listMore")).to_have_text("已顯示全部 36 筆")


def test_auto_loading_waits_while_more_button_has_focus(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/tracked")
    _loaded(page)
    button = page.locator("#moreBtn")
    button.focus()
    page.evaluate(_TWO_FRAMES)
    expect(button).to_be_focused()
    expect(page.locator(".card")).to_have_count(24)
    page.keyboard.press("Enter")
    expect(page.locator(".card")).to_have_count(36)
    expect(page.locator(".card .name a").nth(24)).to_be_focused()


def test_more_after_day_change_keeps_translations(
    page: Page, base_url: str, patch_json: Patch
) -> None:
    def translated(body: Any) -> Any:
        for item in body["items"]:
            item.update(description="original", description_tr="譯文", tr_native=False)
        return body

    patch_json("tracked", translated)
    page.goto(f"{base_url}#/tracked")
    expect(page.locator(".card .desc[lang='zh-TW']")).to_have_count(24)
    _next_day(page)
    page.locator("#moreBtn").press("Enter")
    added = page.locator(".card").nth(24)
    expect(added.locator(".desc")).to_have_text("譯文")
    expect(added.locator(".desc")).to_have_attribute("lang", "zh-TW")
    expect(added.locator("button.ai")).to_be_visible()


def test_more_button_moves_focus_to_first_new_card(page: Page, base_url: str) -> None:
    page.add_init_script("delete window.IntersectionObserver")
    page.goto(f"{base_url}#/tracked")
    _loaded(page)
    page.locator("#moreBtn").focus()
    page.keyboard.press("Enter")
    expect(page.locator(".card")).to_have_count(36)
    expect(page.locator(".card .name a").nth(24)).to_be_focused()
    expect(page.locator("#live")).to_have_text("已顯示全部 36 筆")


def test_auto_loading_stops_at_cap_so_footer_is_reachable(
    page: Page, base_url: str, patch_json: Patch
) -> None:
    def many(data: Any) -> Any:
        extra = [
            it | {"full_name": f"extra/r{k}-{i:02}"}
            for k in range(4)
            for i, it in enumerate(data["items"])
        ]
        return data | {"items": data["items"] + extra}

    patch_json("tracked", many)
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/tracked")
    _loaded(page)
    cards = page.locator(".card")
    for expected in (48, 72, 96):
        page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
        expect(cards).to_have_count(expected)
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    page.evaluate(_TWO_FRAMES)
    expect(cards).to_have_count(96)
    expect(page.locator(".foot")).to_be_in_viewport()
    expect(page.locator("#moreBtn")).to_have_text("顯示更多（還有 84 筆）")
    page.locator("#moreBtn").click()
    expect(page.locator(".card")).to_have_count(120)


def test_cards_loaded_by_scrolling_are_recorded_as_seen(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/tracked")
    _loaded(page)
    names = _cards(page)
    _scroll_to_list_end(page)
    expect(page.locator(".card")).to_have_count(36)
    later = _cards(page)[24:]
    seen = page.evaluate("Object.keys(JSON.parse(localStorage.getItem('starstrata-seen')))")
    assert set(names + later) <= set(seen)


def test_filter_change_resets_loaded_count(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/tracked")
    _loaded(page)
    _scroll_to_list_end(page)
    expect(page.locator(".card")).to_have_count(36)
    page.evaluate("window.scrollTo(0, 0)")
    page.locator('#filters [data-sort="total"]').click()
    expect(page).to_have_url(f"{base_url}#/tracked?sort=total")
    expect(page.locator(".card")).to_have_count(24)


@pytest.mark.parametrize(
    ("name", "route", "heading"),
    [("（查看新上榜）", "#/new", "今日新上榜"), ("（查看爆紅警示）", "#/alerts", "爆紅警示")],
    ids=["new", "alerts"],
)
def test_kpi_links_to_new_and_alerts(
    page: Page, base_url: str, name: str, route: str, heading: str
) -> None:
    page.goto(f"{base_url}#/trending")
    page.get_by_role("link", name=name).click()
    expect(page).to_have_url(base_url + route)
    expect(page.locator("#view h1")).to_have_text(heading)


def test_kpi_has_no_new_and_hot_links_on_first_day(
    page: Page, base_url: str, patch_json: Patch
) -> None:
    patch_json("meta", lambda meta: meta | {"is_first_day": True})
    page.goto(f"{base_url}#/trending")
    expect(page.locator(".kpi dd", has_text="首日，明天起計算")).to_have_count(3)
    expect(page.locator(".kpi-link")).to_have_count(1)
    expect(page.locator(".kpi-link")).to_have_attribute("href", "#/tracked")


def test_tracked_sort_and_filter(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/tracked")
    page.locator('#filters [data-sort="total"]').click()
    expect(page).to_have_url(f"{base_url}#/tracked?sort=total")
    expect(page.locator(".head-count")).to_have_text("共 36 個・依總 star 排序")
    assert _cards(page)[:2] == ["hot/rocket", "s/new-00"]
    page.locator('#filters [data-sort="recent"]').click()
    expect(page).to_have_url(f"{base_url}#/tracked?sort=recent")
    expect(page.locator(".card").first.locator(".created")).to_have_text("首次出現 2026-11-24")
    page.locator('#filters [data-lang="typescript"]').click()
    expect(page).to_have_url(f"{base_url}#/tracked?lang=typescript&sort=recent")
    assert _cards(page) == ["o/typed"]
    page.locator('#filters [data-lang="rust"]').click()
    expect(page.get_by_text("沒有 Rust 的追蹤中 repo")).to_be_visible()
    page.locator('#view .btn[data-lang="all"]').click()
    expect(page).to_have_url(f"{base_url}#/tracked?sort=recent")


def test_tracked_back_restores_sort_and_shown(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/tracked?sort=total")
    _loaded(page)
    _scroll_to_list_end(page)
    expect(page.locator(".card")).to_have_count(36)
    # 第 2 批的卡片：返回時要先畫出同樣的筆數，焦點才回得來。
    link = page.locator(".card .name a").nth(30)
    href = link.get_attribute("href")
    link.click()
    expect(page.locator("#view h1")).to_be_focused()
    page.locator(".back[data-back]").click()
    expect(page).to_have_url(f"{base_url}#/tracked?sort=total")
    expect(page.locator(f'#view .card .name a[href="{href}"]')).to_be_focused()
    expect(page.locator(".card")).to_have_count(36)


def test_tracked_url_is_kept_when_leaving_during_load(page: Page, base_url: str) -> None:
    held: list[Route] = []

    def hold(route: Route) -> None:
        held.append(route)

    page.route("**/data/tracked.json", hold)
    with page.expect_request("**/data/tracked.json"):
        page.goto(f"{base_url}#/tracked?sort=bogus")
    page.goto(f"{base_url}#/new")
    expect(page.locator("#view h1")).to_have_text("今日新上榜")
    with page.expect_response("**/data/tracked.json"):
        held[0].fallback()
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(f"{base_url}#/new")


def test_tracked_shows_zero_and_negative_gains(
    page: Page, base_url: str, patch_json: Patch
) -> None:
    def change(body: Any) -> Any:
        body["items"][0]["period_stars"] = -2
        body["items"][1]["period_stars"] = 0
        return body

    patch_json("tracked", change)
    page.goto(f"{base_url}#/tracked")
    # 今日新增 0 與負數排在正數之後、未知之前。
    assert _cards(page)[:5] == ["o/steady", "o/typed", "late/burst", "hot/rocket", "s/new-00"]
    deltas = page.locator(".card .delta")
    expect(deltas.nth(0)).to_have_text("+5")
    expect(deltas.nth(2)).to_have_text("0")
    expect(deltas.nth(3)).to_have_text("-2")


def test_tracked_matches_multi_word_language(page: Page, base_url: str, patch_json: Patch) -> None:
    def add_board(body: Any) -> Any:
        body["daily"]["jupyter-notebook"] = []
        return body

    def set_language(body: Any) -> Any:
        body["items"][0]["language"] = "Jupyter Notebook"
        return body

    patch_json("trending", add_board)
    patch_json("tracked", set_language)
    page.goto(f"{base_url}#/tracked?lang=jupyter-notebook")
    assert _cards(page) == ["hot/rocket"]


def test_back_restores_filter(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/trending?lang=python")
    page.locator(".card .name a", has_text="o/steady").click()
    expect(page.locator("h1")).to_contain_text("o/steady")
    page.locator(".back[data-back]").click()
    expect(page).to_have_url(f"{base_url}#/trending?lang=python")
    expect(page.locator('#filters [data-lang="python"]')).to_have_attribute("aria-pressed", "true")


def test_back_and_forward_restore_scroll_focus_and_range(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 280})
    page.goto(f"{base_url}#/tracked")
    link = page.locator(".card .name a", has_text="o/typed")
    link.scroll_into_view_if_needed()
    href = link.get_attribute("href")
    scroll_y = page.evaluate("window.scrollY")
    assert scroll_y > 0
    link.click()
    expect(page.locator("#view h1")).to_be_focused()
    page.locator('[data-range="30"]').click()
    expect(page.locator('[data-range="30"]')).to_have_attribute("aria-pressed", "true")

    page.locator(".back[data-back]").click()
    expect(page).to_have_url(f"{base_url}#/tracked")
    page.wait_for_function("y => window.scrollY === y", arg=scroll_y)
    expect(page.locator(f'#view .card .name a[href="{href}"]')).to_be_focused()

    # 圖表期間屬於詳細頁那一筆歷史紀錄，前進時還原。
    page.go_forward()
    expect(page.locator('[data-range="30"]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator('[data-range="all"]')).to_have_attribute("aria-pressed", "false")


def _box(page: Page, selector: str) -> FloatRect:
    box = page.locator(selector).bounding_box()
    assert box is not None
    return box


def _open_repo_from_trending(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/trending")
    page.locator(".card .name a", has_text="hot/rocket").click()
    _loaded(page)


def test_repo_mini_bar_appears_after_name_scrolls_out(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    _open_repo_from_trending(page, base_url)
    mini = page.locator("#view .d-mini")
    expect(mini).to_be_hidden()
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    expect(mini).to_be_visible()
    # 詳細頁的分頁列跟著捲走，精簡列貼齊視窗頂端。
    expect(page.locator("#subnav")).not_to_be_in_viewport()
    assert _box(page, "#view .d-mini")["y"] == pytest.approx(0, abs=1)
    expect(mini.locator(".d-mini-title")).to_have_text("hot/rocket")
    page.evaluate("window.scrollTo(0, 0)")
    expect(mini).to_be_hidden()
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    mini.locator("[data-back]").click()
    expect(page).to_have_url(f"{base_url}#/trending")


def test_scroll_padding_leaves_room_for_mini_bar(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/repo/hot/rocket")
    _loaded(page)
    padding = page.evaluate(
        "parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop)"
    )
    # 分頁列不吸頂，只讓出精簡列（--mini-h 56px）+ 8px 間距
    assert padding == pytest.approx(56 + 8, abs=1)


def test_tabs_fit_on_mobile_without_scrolling(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 360, "height": 800})
    page.goto(f"{base_url}#/trending")
    _loaded(page)
    tabs = page.locator("#tabs")
    assert tabs.evaluate("e => e.scrollWidth - e.clientWidth") <= 0
    for expected in (2, 4):
        boxes = [t.bounding_box() for t in tabs.locator(".tab").filter(visible=True).all()]
        assert len({round(b["y"]) for b in boxes if b}) == expected
        page.click("[data-tabs-more]")


# 每個分頁的內容寬度、超出分頁或視窗的部分，以及分頁列本身是否需要捲動。
_TABS_JS = """() => {
  const tabs = document.getElementById('tabs');
  const outer = tabs.getBoundingClientRect();
  return {
    scroll: tabs.scrollWidth - tabs.clientWidth,
    clipped: [...tabs.querySelectorAll('.tab')].filter(a => a.offsetParent).filter(a => {
      const r = a.getBoundingClientRect();
      return a.scrollWidth > a.clientWidth || r.left < outer.left - 0.5
        || r.right > outer.right + 0.5 || r.right > window.innerWidth;
    }).map(a => a.textContent),
  };
}"""


def _assert_tabs_fit(page: Page) -> None:
    result = page.evaluate(_TABS_JS)
    assert result["scroll"] <= 0
    assert result["clipped"] == []
    _assert_no_horizontal_scroll(page)


@pytest.mark.parametrize("width", [320, 360, 390])
@pytest.mark.parametrize("lang", ["zh", "en"])
def test_all_tabs_are_fully_visible_on_mobile(
    page: Page, base_url: str, base_url_en: str, lang: str, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto((base_url if lang == "zh" else base_url_en) + "#/trending")
    _loaded(page)
    # 收合時爆紅警示與「更多」有徽章；展開後再加上新上榜與報告。
    badges = page.locator("#tabs .badge").filter(visible=True)
    expect(badges).to_have_count(2)
    _assert_tabs_fit(page)
    page.click("[data-tabs-more]")
    expect(badges).to_have_count(4)
    _assert_tabs_fit(page)


def test_tab_with_long_badge_fits_on_narrow_mobile(
    page: Page, base_url_en: str, patch_json: Patch
) -> None:
    patch_json("meta", lambda meta: meta | {"hot_count": 12345, "new_count": 12345})
    page.set_viewport_size({"width": 320, "height": 800})
    page.goto(base_url_en + "#/trending")
    _loaded(page)
    expect(page.locator("#tabs .badge.hot")).to_contain_text("12,345")
    page.click("[data-tabs-more]")
    _assert_tabs_fit(page)


@pytest.mark.parametrize("route", ["#/trending", "#/repo/hot/rocket"])
def test_number_groups_are_one_card(page: Page, base_url: str, route: str) -> None:
    # 數字組卡：外框畫在整組上，格子本身沒有外框
    page.goto(base_url + route)
    _loaded(page)
    group = page.locator(".tiles" if "repo" in route else ".kpis")
    expect(group).to_have_css("border-top-width", "1px")
    expect(group.locator(".kpi").first).to_have_css("border-top-width", "0px")
    expect(group).to_have_css("column-gap", "1px")


def test_tabs_stay_sticky_on_list_pages_after_leaving_repo(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    _open_repo_from_trending(page, base_url)
    page.locator('#tabs a[href="#/tracked"]').click()
    expect(page.locator(".card")).to_have_count(24)
    page.evaluate("window.scrollTo(0, 1500)")
    expect(page.locator("#subnav")).to_be_in_viewport()
    assert _box(page, "#subnav")["y"] == pytest.approx(0, abs=1)


def test_repo_mini_bar_is_not_shown_on_mobile(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 360, "height": 600})
    page.goto(f"{base_url}#/repo/hot/rocket")
    _loaded(page)
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    page.evaluate(_TWO_FRAMES)
    expect(page.locator("#view .d-mini")).to_be_hidden()
    # 頁頂的名稱：owner 自成一行
    expect(page.locator("#view .d-head h1 .own")).to_have_css("display", "block")


@pytest.mark.parametrize("width", [768, 1024])
def test_long_repo_name_wraps_at_top_and_scrolling_does_not_jump(
    page: Page, base_url: str, patch_json: Patch, width: int
) -> None:
    name = "o/" + "very-long-repository-name-" * 3
    patch_json("repos/hot/rocket", lambda det: det | {"full_name": name})
    page.set_viewport_size({"width": width, "height": 600})
    page.goto(f"{base_url}#/repo/hot/rocket")
    _loaded(page)
    h1 = page.locator("#view .d-head h1")
    assert _box(page, "#view .d-head h1")["height"] > 36
    assert h1.evaluate("el => el.scrollWidth <= el.clientWidth")
    expect(page.locator("#view .d-badges .btn")).to_be_in_viewport(ratio=1)
    # 精簡列出現與消失時不能改變版面，否則捲動錨定會讓捲動位置跳動。
    jumps = page.evaluate(
        """async () => {
          const raf = () => new Promise(r => requestAnimationFrame(r));
          const down = [...Array(60).keys()].map(i => i * 8);
          const bad = [];
          for (const y of down.concat([...down].reverse())) {
            window.scrollTo(0, y); await raf(); await raf();
            if (Math.round(window.scrollY) !== y) bad.push([y, window.scrollY]);
          }
          return bad;
        }"""
    )
    assert jumps == []
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    title = page.locator("#view .d-mini-title")
    expect(title).to_be_visible()
    assert title.evaluate("el => el.scrollWidth > el.clientWidth")
    _assert_no_horizontal_scroll(page)


def test_repo_detail_links_starcore_review(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/repo/hot/rocket")
    box = page.locator("#view .core-box")
    expect(box.locator("h2")).to_have_text("starcore 評測")
    expect(box.locator("p")).to_contain_text("推薦程度：必備")
    link = box.locator("a")
    expect(link).to_have_attribute("href", f"{STARCORE_URL}#/a/Hot/Rocket")
    expect(link).to_have_attribute("target", "_blank")
    # 評測框與說明一樣填滿卡片寬度
    core, desc = _box(page, "#view .core-box"), _box(page, "#view .d-desc")
    assert core["x"] + core["width"] == pytest.approx(desc["x"] + desc["width"], abs=1)
    page.goto(f"{base_url}#/repo/late/single")
    expect(page.locator("#view .d-head h1")).to_contain_text("late/single")
    expect(page.locator("#view .core-box")).to_have_count(0)


def test_starcore_rating_follows_interface_language(page: Page, base_url_en: str) -> None:
    page.goto(f"{base_url_en}#/repo/hot/rocket")
    expect(page.locator("#view .core-box p")).to_contain_text("Rating: Must-have")


def test_trending_topic_filter(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/trending")
    topics = page.locator('#filters [role="group"][aria-label="主題"] .chip')
    expect(topics).to_have_text(["全部主題", "#rocketry", "#t", "#unused"])
    page.locator('#filters [data-topic="rocketry"]').click()
    expect(page).to_have_url(f"{base_url}#/trending?topic=rocketry")
    assert _cards(page) == ["hot/rocket"]
    expect(page.locator(".head-count")).to_have_text("共 1 筆・依 GitHub Trending 的名次排序")
    expect(page.locator('#filters [data-topic="rocketry"]')).to_be_focused()
    page.locator('#filters [data-topic="all"]').click()
    expect(page).to_have_url(f"{base_url}#/trending")
    expect(page.locator(".card")).to_have_count(4)


def test_tracked_topic_combines_with_language(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/tracked?lang=typescript&topic=rocketry")
    expect(page.get_by_text("沒有標 #rocketry 的 repo")).to_be_visible()
    page.locator('#view .btn[data-topic="all"]').click()
    expect(page).to_have_url(f"{base_url}#/tracked?lang=typescript")
    assert _cards(page) == ["o/typed"]


def test_unknown_topic_in_url_is_removed(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/tracked?topic=bogus")
    expect(page.locator('#filters [data-topic="all"]')).to_have_attribute("aria-pressed", "true")
    expect(page).to_have_url(f"{base_url}#/tracked")


def test_new_topic_filter_and_empty_state(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/new?topic=unused")
    expect(page.get_by_text("沒有標 #unused 的 repo")).to_be_visible()
    page.locator('#filters [data-topic="t"]').click()
    expect(page).to_have_url(f"{base_url}#/new?topic=t")
    expect(page.locator(".card")).to_have_count(24)
    expect(page.locator(".head-count")).to_have_text(f"共 {SEARCH_ONLY_NEW + 1} 筆")


def test_new_topic_change_resets_loaded_count(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/new")
    _loaded(page)
    _scroll_to_list_end(page)
    expect(page.locator(".card")).to_have_count(SEARCH_ONLY_NEW + 1)
    page.evaluate("window.scrollTo(0, 0)")
    page.locator('#filters [data-topic="t"]').click()
    expect(page).to_have_url(f"{base_url}#/new?topic=t")
    expect(page.locator(".card")).to_have_count(24)


def test_featured_topics_on_repo_page_link_to_tracked(
    page: Page, base_url: str, patch_json: Patch
) -> None:
    patch_json("repos/hot/rocket", lambda det: det | {"topics": ["rocketry", "other"]})
    page.goto(f"{base_url}#/repo/hot/rocket")
    topics = page.locator("#view .topics li")
    expect(topics.nth(0).locator("a")).to_have_attribute("href", "#/tracked?topic=rocketry")
    expect(topics.nth(1).locator("a")).to_have_count(0)
    # 可點的 topic 是外框膠囊、不加底線；不可點的維持淡底膠囊
    expect(topics.nth(0)).to_have_css("background-color", _color(page, "--surface"))
    expect(topics.nth(0).locator("a")).to_have_css("text-decoration-line", "none")
    expect(topics.nth(1)).to_have_css("background-color", _color(page, "--accent-soft"))
    topics.nth(0).hover()
    expect(topics.nth(0)).to_have_css("background-color", _color(page, "--accent-soft"))
    expect(topics.nth(0)).to_have_css("border-top-color", _color(page, "--accent"))
    topics.nth(0).locator("a").click()
    expect(page).to_have_url(f"{base_url}#/tracked?topic=rocketry")
    assert _cards(page) == ["hot/rocket"]


def test_theme_persists_after_reload(page: Page, base_url: str) -> None:
    page.goto(base_url)
    html = page.locator("html")
    page.locator("#themeBtn").click()
    expect(html).to_have_attribute("data-theme", "light")
    page.locator("#themeBtn").click()
    expect(html).to_have_attribute("data-theme", "dark")
    page.reload()
    expect(html).to_have_attribute("data-theme", "dark")


def test_page_meta_and_footer(page: Page, base_url: str) -> None:
    page.goto(base_url)
    expect(page.locator("html")).to_have_attribute("lang", "zh-Hant")
    expect(page.locator('meta[property="og:image"]')).to_have_attribute(
        "content", f"{SITE_URL}social-preview.png"
    )
    link = page.locator(".foot-src")
    expect(link).to_have_attribute("href", f"https://github.com/{GITHUB_REPO}")
    expect(link).to_contain_text(GITHUB_REPO)
    expect(page.locator(".fam-name")).to_have_text("地層觀測站")
    buttons = page.locator(".fam-links .fam-btn")
    expect(buttons).to_have_text(
        ["starstrata 每日趨勢", "starcore 項目收藏（另開分頁）", "starfault CVE 警示（另開分頁）"]
    )
    current = buttons.nth(0)
    expect(current).to_have_attribute("aria-current", "page")
    assert current.evaluate("el => el.tagName") == "SPAN"
    for i, url in ((1, STARCORE_URL), (2, STARFAULT_URL)):
        expect(buttons.nth(i)).to_have_attribute("href", url)
        expect(buttons.nth(i)).to_have_attribute("target", "_blank")


@pytest.mark.parametrize("route", ROUTES)
def test_english_interface_has_no_chinese(page: Page, base_url_en: str, route: str) -> None:
    page.goto(base_url_en + route)
    _loaded(page)
    expect(page.locator("html")).to_have_attribute("lang", "en")
    assert _CJK.findall(page.evaluate(_UI_TEXT_JS)) == []


def test_report_body_keeps_its_own_language(page: Page, base_url_en: str) -> None:
    page.goto(f"{base_url_en}#/reports/weekly/2026-W47")
    expect(page.locator(".report")).to_have_attribute("lang", "zh-Hant")
    expect(page.locator(".rp-toc ol").first).to_have_attribute("lang", "zh-Hant")


def test_content_width_is_capped_on_wide_screens(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 2560, "height": 900})
    page.goto(f"{base_url}#/trending")
    _loaded(page)
    assert _box(page, "header")["width"] == 2560
    for selector in [".hdr-in", "#main", ".foot-in"]:
        box = _box(page, selector)
        assert box["width"] == 1680
        assert box["x"] == pytest.approx((2560 - 1680) / 2, abs=1)
    columns = page.evaluate(
        "getComputedStyle(document.querySelector('.grid')).gridTemplateColumns.split(' ').length"
    )
    assert columns == 4


@pytest.mark.parametrize(("width", "expected"), [(1440, 4), (1000, 3), (390, 1)])
def test_card_grid_has_at_most_four_columns(
    page: Page, base_url: str, width: int, expected: int
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{base_url}#/trending")
    _loaded(page)
    columns = page.evaluate(
        "getComputedStyle(document.querySelector('.grid')).gridTemplateColumns.split(' ').length"
    )
    assert columns == expected


@pytest.mark.parametrize("width", [1200, 1440, 2560])
def test_report_toc_and_reader_align_left(page: Page, base_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{base_url}#/reports/weekly/2026-W47")
    expect(page.locator(".rp-toc")).to_be_visible()
    left = _box(page, "#subnav")["x"]
    toc, reader = _box(page, ".rp-toc"), _box(page, ".rp-page")
    assert _box(page, ".btn.back")["x"] == pytest.approx(left, abs=1)
    assert toc["x"] == pytest.approx(left, abs=1)
    assert toc["width"] == pytest.approx(240, abs=1)
    assert toc["y"] == pytest.approx(_box(page, ".rp-titlecard")["y"], abs=1)
    assert reader["x"] == pytest.approx(left + 240 + 16, abs=1)
    # 閱讀欄和 repo 詳細頁一樣延伸到內容區右緣
    nav = _box(page, "#subnav")
    assert reader["x"] + reader["width"] == pytest.approx(nav["x"] + nav["width"], abs=1)


def _color(page: Page, var: str) -> str:
    """CSS 變數換算成 getComputedStyle 的 rgb() 字串。"""
    return str(
        page.evaluate(
            "v => { const d = document.createElement('div'); d.style.color = `var(${v})`;"
            " document.body.append(d); const c = getComputedStyle(d).color; d.remove();"
            " return c; }",
            var,
        )
    )


def test_hover_rules(page: Page, base_url: str) -> None:
    # 能點的項目卡：底色 --hover、邊框主色、名稱底線；表格列：底色 --hover、名稱底線
    page.goto(f"{base_url}#/trending")
    card = page.locator(".card").first
    card.hover()
    expect(card).to_have_css("background-color", _color(page, "--hover"))
    expect(card).to_have_css("border-top-color", _color(page, "--accent"))
    expect(card.locator(".name a")).to_have_css("text-decoration-line", "underline")

    page.goto(f"{base_url}#/alerts")
    row = page.locator(".data tbody tr").first
    row.hover()
    expect(row).to_have_css("background-color", _color(page, "--hover"))
    expect(row.locator(".repo a")).to_have_css("text-decoration-line", "underline")

    page.goto(f"{base_url}#/reports/weekly/2026-W47")
    report = page.locator(".report")
    row = report.locator(".rp-data tbody tr").first
    row.hover()
    expect(row).to_have_css("background-color", _color(page, "--hover"))
    pick = report.locator(".rp-pick").first
    pick.hover()
    expect(pick).to_have_css("background-color", _color(page, "--hover"))
    expect(pick).to_have_css("border-top-color", _color(page, "--accent"))
    # 返回是一般按鈕：有外框，hover 時主色淡底
    back = page.locator(".btn.back")
    expect(back).to_have_css("border-top-width", "1px")
    back.hover()
    expect(back).to_have_css("background-color", _color(page, "--accent-soft"))
    # 整張解讀卡都是連到 repo 詳細頁的連結
    pick.scroll_into_view_if_needed()
    box = pick.bounding_box()
    assert box is not None
    page.mouse.click(box["x"] + box["width"] - 8, box["y"] + box["height"] - 8)
    expect(page).to_have_url(f"{base_url}#/repo/hot/rocket")

    page.goto(f"{base_url}#/reports")
    item = page.locator(".rp-item").first
    item.hover()
    expect(item).to_have_css("background-color", _color(page, "--hover"))
    expect(item.locator(".name a")).to_have_css("text-decoration-line", "underline")


def test_rows_without_links_have_no_hover(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/repo/o/steady")
    block = page.locator("section.block", has=page.locator("h2", has_text="Trending 上榜紀錄"))
    row = block.locator("tbody tr").first
    row.hover()
    expect(row).to_have_css("background-color", "rgba(0, 0, 0, 0)")


@pytest.mark.parametrize(("lang", "capped"), [("zh", False), ("en", True)])
def test_repo_description_width_follows_language(
    page: Page, base_url: str, base_url_en: str, lang: str, capped: bool
) -> None:
    page.goto(f"{base_url if lang == 'zh' else base_url_en}#/repo/hot/rocket")
    desc = page.locator("#view .d-desc > p").first
    expect(desc).to_be_visible()
    # 中文填滿欄寬；英文最寬 80ch
    expect(desc).to_have_css("max-width", "none" if not capped else re.compile(r"\d+(\.\d+)?px"))
    page.goto(f"{base_url if lang == 'zh' else base_url_en}#/repo/o/steady")
    note = page.locator("#view .note-box p")
    expect(note).to_have_css("max-width", "none" if not capped else re.compile(r"\d+(\.\d+)?px"))


@pytest.mark.parametrize(("width", "side_by_side"), [(1440, True), (1080, False)])
def test_report_picks_are_one_column(
    page: Page, base_url: str, width: int, side_by_side: bool
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{base_url}#/reports/weekly/2026-W47")
    assert _box(page, ".rp-pick")["width"] == pytest.approx(_box(page, ".rp-picks")["width"], abs=1)
    expect(page.locator(".rp-pick .rp-gain").first).to_contain_text("本期 +")
    head, qa = _box(page, ".rp-pick h3"), _box(page, ".rp-pick .rp-qa")
    # 寬螢幕時名次與 repo 在左欄、解讀在右欄；窄螢幕時上下排列
    if side_by_side:
        pick = _box(page, ".rp-pick")
        assert head["width"] >= 200  # 左欄最窄 220px，含卡片的左邊框與內距
        assert qa["x"] == pytest.approx(head["x"] + head["width"] + 24, abs=1)
        assert qa["y"] == pytest.approx(head["y"], abs=1)
        # 解讀文字填滿右欄，不留空白
        inset = page.locator(".rp-pick").first.evaluate(
            "e => { const s = getComputedStyle(e);"
            " return parseFloat(s.paddingRight) + parseFloat(s.borderRightWidth); }"
        )
        assert qa["x"] + qa["width"] == pytest.approx(pick["x"] + pick["width"] - inset, abs=1)
    else:
        assert qa["x"] == pytest.approx(head["x"], abs=1) and qa["y"] > head["y"]


def test_report_toc_jumps_and_tracks_position(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 500})
    page.goto(f"{base_url}#/reports/weekly/2026-W47")
    toc = page.locator(".rp-toc")
    items = toc.locator("[data-toc]")
    expect(items).to_have_text(
        ["摘要", "Star 成長最多", "重點專案解讀", "1. rocket", "新上榜", "爆紅警示"]
    )
    expect(items.nth(3)).to_have_attribute("title", "1. hot/rocket")
    expect(toc.locator('[aria-current="location"]')).to_have_text("摘要")

    toc.get_by_role("button", name="Star 成長最多").click()
    expect(toc.locator('[aria-current="location"]')).to_have_text("Star 成長最多")
    expect(page.locator("#rp-s2")).to_be_focused()
    # 平滑捲動結束前目錄就會標示段落，所以等段落停在吸頂列下方。
    page.wait_for_function(
        "Math.abs(document.getElementById('rp-s2').getBoundingClientRect().top"
        " - parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop)) <= 2"
    )
    assert _box(page, ".rp-toc")["y"] >= 0


def test_report_toc_is_hidden_on_narrow_screens(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1080, "height": 900})
    page.goto(f"{base_url}#/reports/weekly/2026-W47")
    expect(page.locator(".report")).to_be_visible()
    assert _box(page, ".rp-page")["width"] == pytest.approx(_box(page, "#subnav")["width"], abs=1)
    expect(page.locator(".rp-toc")).to_be_hidden()
    toc = page.locator(".rp-toc-m")
    toc.locator("summary").click()
    items = toc.locator("[data-toc]")
    expect(items).to_have_text(["摘要", "Star 成長最多", "重點專案解讀", "新上榜", "爆紅警示"])
    items.nth(3).click()
    expect(toc).not_to_have_attribute("open", "")
    expect(page.locator('.rp-sec[data-sec="new"]')).to_be_focused()


def test_report_mobile_toc_is_hidden_on_wide_screens(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{base_url}#/reports/weekly/2026-W47")
    expect(page.locator(".rp-toc")).to_be_visible()
    expect(page.locator(".rp-toc-m")).to_be_hidden()


# 超出視窗右緣的元素，失敗時列出以便找出原因。
_OVERFLOW_JS = """() => {
  const w = window.innerWidth;
  const wide = [...document.querySelectorAll('body *')]
    .filter(e => e.getBoundingClientRect().right > w + 0.5)
    .map(e => `${e.tagName}.${[...e.classList].join('.')} ${e.getBoundingClientRect().right}`);
  return { over: document.documentElement.scrollWidth - w, wide: wide.slice(0, 10) };
}"""


def _assert_no_horizontal_scroll(page: Page) -> None:
    result = page.evaluate(_OVERFLOW_JS)
    assert result["over"] <= 0, result["wide"]


@pytest.mark.parametrize("width", [320, 360, 768, 1440, 2560])
@pytest.mark.parametrize("route", ROUTES)
def test_no_horizontal_scroll(page: Page, base_url: str, width: int, route: str) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(base_url + route)
    _loaded(page)
    _assert_no_horizontal_scroll(page)


@pytest.mark.parametrize("width", [320, 360, 1440])
@pytest.mark.parametrize("route", ROUTES)
def test_english_no_horizontal_scroll(page: Page, base_url_en: str, width: int, route: str) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(base_url_en + route)
    _loaded(page)
    _assert_no_horizontal_scroll(page)


@pytest.mark.parametrize(("data_date", "fresh"), [("2026-11-29", 1), ("2026-11-30", 0)])
def test_report_new_mark_boundary(
    page: Page, base_url: str, patch_json: Patch, data_date: str, fresh: int
) -> None:
    patch_json("meta", lambda meta: meta | {"data_date": data_date})
    page.goto(f"{base_url}#/reports")
    # 2026-W47 結束於 11-22：距 11-29 是 7 天，距 11-30 是 8 天。
    expect(page.locator(".rp-item").first.locator(".flag.new")).to_have_count(fresh)


def test_long_back_label_wraps_on_mobile(page: Page, base_url_en: str) -> None:
    page.set_viewport_size({"width": 320, "height": 800})
    page.goto(base_url_en + "#/trending?period=weekly&sort=stars")
    _loaded(page)
    page.locator('#view a[href="#/repo/o/steady"]').first.click()
    expect(page.locator(".btn.back")).to_contain_text("Stars gained")
    _loaded(page)
    _assert_no_horizontal_scroll(page)


def test_seen_store_keeps_newest_entries(page: Page, base_url: str) -> None:
    store_seen(page, [f"old/{n}" for n in range(5000)])
    page.goto(base_url)
    expect(page.locator(".card")).to_have_count(4)
    _loaded(page)
    seen = page.evaluate("JSON.parse(localStorage.getItem('starstrata-seen'))")
    assert len(seen) == 5000
    assert {"o/steady", "hot/rocket", "late/single", "o/typed"} <= set(seen)


def test_english_uses_singular_for_one(page: Page, base_url_en: str, patch_json: Patch) -> None:
    def one(meta: Any) -> Any:
        rule = meta["alert_rule"] | {"baseline_days": 1, "cooldown_days": 1}
        return meta | {"hot_count": 1, "new_count": 1, "alert_rule": rule}

    def spark(body: Any) -> Any:
        body["daily"]["all"][0]["spark"] = [0, 0, 0, 0, 0, 0, 1]
        return body

    patch_json("meta", one)
    patch_json("trending", spark)
    page.goto(f"{base_url_en}#/trending")
    _loaded(page)
    expect(page.locator(".card").first.locator(".nums .sr")).to_have_text(
        "1 star in the last 7 days"
    )
    expect(page.locator("#tabs .badge.hot .sr")).to_have_text(" alert today")
    expect(page.locator('#tabs a[href="#/new"] .badge .sr')).to_have_text(" item")
    page.locator('#tabs a[href="#/alerts"]').click()
    expect(page.locator(".rule")).to_contain_text("Each repo alerts at most once a day.")
    expect(page.locator(".rule")).to_contain_text("With less than 1 day of history,")


def test_english_missing_board_name(page: Page, base_url_en: str, patch_json: Patch) -> None:
    patch_json("meta", _with_run(trending_missing=[{"period": "weekly", "language": "rust"}]))
    page.goto(base_url_en)
    expect(page.locator("#notice")).to_contain_text("This week · Rust")


HTML = "<img src=x onerror=window.__xss=1>\"&'"


def test_data_is_escaped(page: Page, base_url: str, patch_json: Patch) -> None:
    def item(it: dict[str, Any]) -> dict[str, Any]:
        return it | {"description": HTML, "description_tr": HTML, "language": HTML}

    def board(body: Any) -> Any:
        body["daily"]["all"] = [item(it) for it in body["daily"]["all"]]
        return body

    def detail(body: Any) -> Any:
        note = body["note"] | {"text": HTML}
        return body | {"description": HTML, "description_tr": HTML, "topics": [HTML], "note": note}

    patch_json("trending", board)
    patch_json("tracked", lambda body: {"items": [item(it) for it in body["items"]]})
    patch_json("repos/o/steady", detail)
    patch_json("meta", _with_run(trending_missing=[{"period": "daily", "language": HTML}]))
    patch_json("search-index", lambda rows: [["evil/x", HTML, 1], *rows])
    injected = "#view img, #notice img, #qPanel img"

    page.goto(base_url)
    expect(_card(page, "hot/rocket").locator(".desc")).to_have_text(HTML)
    expect(_card(page, "hot/rocket").locator(".lang")).to_have_text(HTML)
    expect(page.locator("#notice")).to_contain_text(HTML)
    page.locator("#q").fill("evil")
    expect(page.locator("#qList .dd-item").first).to_contain_text(HTML)
    page.locator("#q").press("Escape")
    assert page.locator(injected).count() == 0

    page.goto(f"{base_url}#/tracked")
    expect(_card(page, "o/steady").locator(".desc")).to_have_text(HTML)
    assert page.locator(injected).count() == 0

    page.goto(f"{base_url}#/repo/o/steady")
    expect(page.locator(".note-box p")).to_have_text(HTML)
    expect(page.locator(".topics li")).to_have_text(HTML)
    expect(page.locator(".d-desc .orig")).to_contain_text(HTML)
    page.wait_for_load_state("networkidle")
    assert page.locator(injected).count() == 0
    assert page.evaluate("window.__xss") is None


def test_late_repo_response_does_not_affect_next_page(page: Page, base_url: str) -> None:
    """repo 詳細檔晚到時，已換到的下一頁不能被它影響（例如找不到圖表元素而出錯）。"""
    held: dict[str, Route] = {}
    page.route("**/data/repos/**", lambda route: held.__setitem__("repo", route))
    page.route("**/data/trending.json", lambda route: held.__setitem__("trending", route))
    with page.expect_request("**/data/repos/**"):
        page.goto(f"{base_url}#/repo/hot/rocket")
    with page.expect_request("**/data/trending.json"):
        page.evaluate("location.hash = '#/trending'")
    with page.expect_response("**/data/repos/**"):
        held["repo"].continue_()
    # 等舊的 render 處理完晚到的詳細檔，再放行下一頁的資料。
    page.evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    assert page.locator("#view .d-head").count() == 0
    assert not page.title().startswith("hot/rocket")
    held["trending"].continue_()
    expect(page.locator(".card")).to_have_count(4)
    page.wait_for_load_state("networkidle")
    expect(page.locator("#chartCum")).to_have_count(0)


def test_skip_link_moves_focus_without_changing_route(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/repo/o/steady")
    _loaded(page)
    history_length = page.evaluate("history.length")
    page.keyboard.press("Tab")
    expect(page.locator(".skip")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#main")).to_be_focused()
    expect(page).to_have_url(f"{base_url}#/repo/o/steady")
    expect(page.locator("#view h1")).to_contain_text("o/steady")
    assert page.evaluate("history.length") == history_length


@pytest.mark.parametrize(
    "path", ["../meta", "o/..", "%2e%2e/meta", "o%2F..%2F../meta", "o//steady", "o/steady/"]
)
def test_repo_path_with_dot_segments_is_not_found(page: Page, base_url: str, path: str) -> None:
    requests: list[str] = []
    page.on("request", lambda r: requests.append(r.url) if "/data/" in r.url else None)
    page.goto(f"{base_url}#/repo/{path}")
    expect(page.get_by_text("找不到這個 repo")).to_be_visible()
    page.wait_for_load_state("networkidle")
    assert requests == [f"{base_url}data/meta.json"]


def test_page_works_without_local_storage(page: Page, base_url: str) -> None:
    page.add_init_script(
        "Object.defineProperty(window, 'localStorage', { get() { throw new Error('blocked'); } })"
    )
    page.goto(base_url)
    expect(page.locator(".card")).to_have_count(4)
    expect(page.locator(".seen-dot")).to_have_count(0)


@pytest.mark.parametrize("stored", ["5", "[]", "null", "{"])
def test_seen_store_that_is_not_a_json_object_is_reset(
    page: Page, base_url: str, stored: str
) -> None:
    page.add_init_script(f"localStorage.setItem('starstrata-seen', '{stored}')")
    page.goto(base_url)
    expect(page.locator(".card")).to_have_count(4)
    expect(page.locator(".seen-dot")).to_have_count(0)
    _loaded(page)
    seen = page.evaluate("JSON.parse(localStorage.getItem('starstrata-seen'))")
    assert isinstance(seen, dict)
    assert {"o/steady", "hot/rocket", "late/single", "o/typed"} <= set(seen)


def test_search_clear_button_and_multiword_and_matching(page: Page, base_url: str) -> None:
    page.goto(base_url)
    q = page.locator("#q")
    clear = page.locator("#qClear")
    expect(clear).to_be_hidden()
    q.fill("hot rocket")
    expect(clear).to_be_visible()
    items = page.locator("#qList .dd-item")
    expect(items).to_have_count(1)
    expect(items.first.locator("a.dd-link")).to_have_attribute("href", "#/repo/hot/rocket")
    clear.click()
    expect(q).to_have_value("")
    expect(q).to_be_focused()
    expect(clear).to_be_hidden()
    expect(page.locator("#qPanel")).to_be_hidden()


def test_new_and_daily_support_language_filter_and_clear_all(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}#/daily")
    _loaded(page)
    page.locator('#filters [data-lang="python"]').click()
    expect(page).to_have_url(f"{base_url}#/daily?lang=python")
    clear = page.locator("#filters [data-clear-filters]")
    expect(clear).to_be_visible()
    clear.click()
    expect(page).to_have_url(f"{base_url}#/daily")
    expect(clear).to_have_count(0)


def test_report_page_has_sticky_mini_bar_on_scroll(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 600})
    page.goto(f"{base_url}#/reports/weekly/2026-W47")
    _loaded(page)
    mini = page.locator("#view .d-mini")
    expect(mini).to_be_hidden()
    page.evaluate("window.scrollTo(0, 500)")
    expect(mini).to_be_visible()
    expect(page.locator("#subnav")).not_to_be_in_viewport()
    assert _box(page, "#view .d-mini")["y"] == pytest.approx(0, abs=1)


@pytest.mark.parametrize(
    "route",
    [
        "#/trending",
        "#/alerts",
        "#/streaks",
        "#/new",
        "#/daily",
        "#/tracked",
        "#/reports",
        "#/reports/weekly/2026-W47",
        "#/repo/hot/rocket",
    ],
)
def test_every_route_has_single_h1_and_unbroken_headings(
    page: Page, base_url: str, route: str
) -> None:
    page.goto(base_url + route)
    _loaded(page)
    levels: list[int] = page.evaluate(
        "[...document.querySelectorAll('#view h1, #view h2, #view h3, #view h4')]"
        ".filter(e => e.offsetParent !== null || e.classList.contains('sr'))"
        ".map(e => Number(e.tagName[1]))"
    )
    assert levels.count(1) == 1
    assert levels[0] == 1
    for prev, cur in itertools.pairwise(levels):
        assert cur <= prev + 1, f"{route} skipped heading level: {levels}"


def test_mobile_tabs_show_the_rest_under_more(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(base_url)
    _loaded(page)
    more, tabs = page.locator("[data-tabs-more]"), page.locator("#tabs a.tab")
    expect(tabs.filter(visible=True)).to_have_count(3)
    expect(more).to_have_attribute("aria-expanded", "false")
    more.click()
    expect(more).to_have_attribute("aria-expanded", "true")
    expect(more).to_be_focused()
    expect(tabs.filter(visible=True)).to_have_count(7)
    page.click('#tabs a[href="#/daily"]')
    expect(more).to_have_text(re.compile("目前是日增排行"))
    expect(more).to_have_attribute("aria-expanded", "false")
    expect(tabs.filter(visible=True)).to_have_count(3)
    page.set_viewport_size({"width": 1440, "height": 844})
    expect(more).to_be_hidden()
    expect(tabs.filter(visible=True)).to_have_count(7)


def test_mobile_filters_are_collapsed_until_opened(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(base_url)
    _loaded(page)
    name = page.locator("#view .grid .name").first.bounding_box()
    assert name and name["y"] + name["height"] <= 844, "第一筆的名稱在首屏內"
    toggle, chips = page.locator("[data-filters-toggle]"), page.locator("#filters .chips")
    expect(page.locator('[data-period="weekly"]')).to_be_visible()
    expect(chips.filter(visible=True)).to_have_count(0)
    expect(page.locator('[data-sort="stars"]')).to_be_hidden()
    toggle.click()
    page.click('[data-lang="python"]')
    expect(page.locator('[data-lang="python"]')).to_be_focused()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(toggle.locator(".badge")).to_have_text("1 個條件")
    toggle.click()
    expect(chips.filter(visible=True)).to_have_count(0)
    expect(page.locator("[data-clear-filters]")).to_be_hidden()
    page.set_viewport_size({"width": 1440, "height": 844})
    expect(toggle).to_be_hidden()
    expect(chips.filter(visible=True)).to_have_count(2)


def test_topics_use_the_full_width_on_desktop(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1250, "height": 880})
    page.goto(base_url)
    _loaded(page)
    row, langs, topics, right = (
        page.locator(s).bounding_box()
        for s in ("#filters .f-row", ".chips >> nth=0", ".chips >> nth=1", ".f-right")
    )
    assert row and langs and topics and right
    assert topics["width"] == row["width"] and right["y"] == langs["y"]
