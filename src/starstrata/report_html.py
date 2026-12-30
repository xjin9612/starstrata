"""把 reports.render() 產生的週報、月報 Markdown 轉成 dashboard 顯示用的 HTML。

只轉換 render() 會用到的語法，規則見 docs/DEVELOPMENT.md「報告轉 HTML」。
所有文字一律跳脫，也不輸出外部連結：解讀內容源自 README。
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from starstrata.messages import MESSAGES
from starstrata.reports import GAINERS_HEADINGS, LEGACY_GAINERS_HEADINGS, has_missing

_REPO_URL = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")
_LINK = re.compile(r"\[([^\]\\]+)\]\((https://[^)\s]+)\)")
_ALIGN = re.compile(r"\s*:?-{3,}:?\s*")
_BLOCK_START = re.compile(r"(#{1,3} |\||- |> |<details><summary>|</details>$)")
_DETAILS = re.compile(r"<details><summary>(.*)</summary>")
# 重點專案標題結尾的本期新增，例如 ` · +8,607 ★`。
_PICK_GAIN = re.compile(r"(.*\S) · (\+[\d,]+ ★)")
_PICK_NUM = re.compile(r"(\d+\.) (.*)")
_QA = re.compile(r"\*\*(.+?)\*\*(?:：|: )(.*)")
# 摘要的一行，例如「本期新上榜：45 個（不含 …）」「New repos this period: 45 (excluding …)」。
_STAT = re.compile(r"(.+?)(?:：|: )([\d,]+)([^（(]*?)\s*(?:[（(](.*)[）)])?")

# 段落標題 → (data-sec 代號, 段落說明)
_SECTIONS: dict[str, tuple[str, str]] = {}
for _h, _loc in LEGACY_GAINERS_HEADINGS.items():
    _SECTIONS[_h] = ("gainers", MESSAGES[_loc].sec_gainers)
for _m in MESSAGES.values():
    _SECTIONS[_m.summary_heading] = ("summary", "")
    _SECTIONS[_m.gainers_report_heading] = ("gainers", _m.sec_gainers)
    _SECTIONS[_m.interpretation_heading] = ("interpretation", _m.sec_interpretation)
    _SECTIONS[_m.new_heading] = ("new", _m.sec_new)
    _SECTIONS[_m.alerts_heading] = ("alerts", _m.sec_alerts)


def _inline(text: str, repo_names: Mapping[str, str] | None = None) -> str:
    out: list[str] = []
    i = 0
    while i < len(text):
        c = text[i]
        if c == "\\" and i + 1 < len(text):
            out.append(html.escape(text[i + 1]))
            i += 2
            continue
        if text.startswith("**", i):
            end = text.find("**", i + 2)
            if end > i + 2:
                out.append(f"<strong>{_inline(text[i + 2 : end], repo_names)}</strong>")
                i = end + 2
                continue
        if c == "`":
            end = text.find("`", i + 1)
            if end > i + 1:
                out.append(f"<code>{html.escape(text[i + 1 : end])}</code>")
                i = end + 1
                continue
        if c == "[" and (link := _LINK.match(text, i)):
            label, url = link.group(1), link.group(2)
            repo = _REPO_URL.fullmatch(url)
            if repo and f"{repo.group(1)}/{repo.group(2)}" == label:
                owner, name = html.escape(repo.group(1)), html.escape(repo.group(2))
                target = repo_names.get(label.lower(), label) if repo_names else label
                out.append(
                    f'<a href="#/repo/{html.escape(target)}">'
                    f'<span class="own">{owner}/</span>{name}</a>'
                )
            else:
                out.append(html.escape(label))
            i = link.end()
            continue
        out.append(html.escape(c))
        i += 1
    return "".join(out)


def _cells(row: str) -> list[str]:
    """以沒有被反斜線跳脫的 | 切開表格列。"""
    row = row.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    cells: list[str] = []
    current = ""
    i = 0
    while i < len(row):
        if row[i] == "\\" and i + 1 < len(row):
            current += row[i : i + 2]
            i += 2
            continue
        if row[i] == "|":
            cells.append(current.strip())
            current = ""
        else:
            current += row[i]
        i += 1
    cells.append(current.strip())
    return cells


def _table(
    rows: list[list[str]], more: list[list[str]], repo_names: Mapping[str, str] | None
) -> str:
    """rows 是表頭、對齊列與資料列；more 是收合的資料列，放在隱藏的第二個 tbody。"""
    head, body = rows[0], rows[2:]
    aligns = rows[1] if len(rows) > 1 else []
    right = (
        [a.strip().endswith(":") for a in aligns]
        if all(_ALIGN.fullmatch(a) for a in aligns)
        else []
    )

    def cls(k: int) -> str:
        return ' class="num"' if k < len(right) and right[k] else ""

    def trs(rs: list[list[str]]) -> str:
        return "".join(
            ('<tr class="cont">' if r and not r[0] else "<tr>")
            + "".join(f"<td{cls(k)}>{_inline(c, repo_names)}</td>" for k, c in enumerate(r))
            + "</tr>"
            for r in rs
        )

    th = "".join(f'<th scope="col"{cls(k)}>{_inline(h)}</th>' for k, h in enumerate(head))
    hidden = f'<tbody class="rp-more-rows" hidden>{trs(more)}</tbody>' if more else ""
    table = (
        f'<table class="rp-data"><thead><tr>{th}</tr></thead><tbody>{trs(body)}</tbody>'
        f"{hidden}</table>"
    )
    return f'<div class="rp-table">{table}</div>'


def _list(lines: list[str], i: int) -> tuple[list[str], int]:
    """從第 i 行起連續的 `- ` 清單項目，回傳 (項目的 Markdown, 清單後的行號)。"""
    items: list[str] = []
    while i < len(lines) and lines[i].startswith("- "):
        items.append(lines[i][2:])
        i += 1
    return items, i


def _ul(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{_inline(x)}</li>" for x in items) + "</ul>"


def _qa(items: list[str]) -> str:
    """有一項不是「**標籤**：內文」時照一般清單輸出。"""
    pairs = [m for x in items if (m := _QA.fullmatch(x))]
    if len(pairs) != len(items):
        return _ul(items)
    rows = "".join(f"<dt>{_inline(p.group(1))}</dt><dd>{_inline(p.group(2))}</dd>" for p in pairs)
    return f'<dl class="rp-qa">{rows}</dl>'


def _stats(items: list[str]) -> str:
    """有一項不是「標籤：數字 單位（註記）」時照一般清單輸出。"""
    stats = [m for x in items if (m := _STAT.fullmatch(x))]
    if len(stats) != len(items):
        return _ul(items)
    cells = []
    for st in stats:
        label, value, unit, note = st.group(1), st.group(2), st.group(3).strip(), st.group(4)
        small = f" <small>{_inline(unit)}</small>" if unit else ""
        extra = f'<span class="note">{_inline(note)}</span>' if note else ""
        cells.append(
            f'<div class="inset rp-stat"><span class="lbl">{_inline(label)}</span>'
            f"<b>{_inline(value)}{small}</b>{extra}</div>"
        )
    return f'<div class="rp-stats">{"".join(cells)}</div>'


def _pick_head(text: str, gain_fmt: str, repo_names: Mapping[str, str] | None) -> str:
    head, gain = text, ""
    if m := _PICK_GAIN.fullmatch(text):
        label = gain_fmt.format(gain=m.group(2))
        head, gain = m.group(1), f'<span class="rp-gain">{html.escape(label)}</span>'
    if num := _PICK_NUM.fullmatch(head):
        prefix = f'<span class="rp-num">{html.escape(num.group(1))}</span>'
        inner = f"{prefix} {_inline(num.group(2), repo_names)}"
    else:
        inner = _inline(head, repo_names)
    return f"<span>{inner}</span>{gain}"


@dataclass
class _Token:
    # h2 | pick | table | list | details | /details | html
    kind: str
    text: str = ""
    rows: list[list[str]] = field(default_factory=list)
    items: list[str] = field(default_factory=list)


def _tokens(md: str) -> list[_Token]:
    lines = md.splitlines()
    out: list[_Token] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.startswith("# "):
            i += 1
        elif line.startswith("### "):
            i += 1
            while i < len(lines) and not lines[i].strip():
                i += 1
            items: list[str] = []
            if i < len(lines) and lines[i].startswith("- "):
                items, i = _list(lines, i)
            out.append(_Token("pick", text=line[4:], items=items))
        elif line.startswith("## "):
            out.append(_Token("h2", text=line[3:]))
            i += 1
        elif line.startswith("|"):
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            out.append(_Token("table", rows=rows))
        elif line.startswith("- "):
            items, i = _list(lines, i)
            out.append(_Token("list", items=items))
        elif details := _DETAILS.fullmatch(line):
            out.append(_Token("details", text=details.group(1)))
            i += 1
        elif line == "</details>":
            out.append(_Token("/details"))
            i += 1
        elif line.startswith("> "):
            quote: list[str] = []
            warn = False
            while i < len(lines) and lines[i].startswith("> "):
                warn = warn or has_missing(lines[i])
                quote.append(_inline(lines[i][2:]))
                i += 1
            cls = "inset rp-note rp-warn" if warn else "inset rp-note"
            out.append(
                _Token("html", text=f'<blockquote class="{cls}">{"<br>".join(quote)}</blockquote>')
            )
        else:
            # 至少取一行：像區塊開頭但格式不完整的行（例如少了 </summary>）當成段落。
            para = [_inline(line)]
            i += 1
            while i < len(lines) and lines[i].strip() and not _BLOCK_START.match(lines[i]):
                para.append(_inline(lines[i]))
                i += 1
            out.append(_Token("html", text=f"<p>{' '.join(para)}</p>"))
    return out


def _collapsed_rows(toks: list[_Token], k: int) -> tuple[str, list[list[str]]]:
    """toks[k] 是表格；後面緊接同表頭的收合表格時回傳 (摘要文字, 收合的資料列)。"""
    nxt = toks[k + 1 : k + 4]
    if [t.kind for t in nxt] == ["details", "table", "/details"] and (
        nxt[1].rows[:1] == toks[k].rows[:1]
    ):
        return nxt[0].text, nxt[1].rows[2:]
    return "", []


def to_html(
    md: str, gain_fmt: str = "{gain}", *, repo_names: Mapping[str, str] | None = None
) -> str:
    """gain_fmt 是解讀卡上本期新增 ★ 的寫法，`{gain}` 換成「+1,234 ★」。

    repo_names 是小寫的歷史名稱 → 目前名稱，只改連結目標，顯示的文字不變。
    """
    toks = _tokens(md)
    out: list[str] = []
    sections = picks = 0
    key = ""
    # 目前開著的容器：段落卡（section）或解讀卡格線（picks）
    opened = ""

    def close() -> None:
        nonlocal opened
        out.append({"section": "</div></section>", "picks": "</div>"}.get(opened, ""))
        opened = ""

    k = 0
    while k < len(toks):
        tok = toks[k]
        if tok.kind == "h2":
            close()
            sections += 1
            key, desc = _SECTIONS.get(tok.text, ("", ""))
            sec = f' data-sec="{key}"' if key else ""
            p = f"<p>{html.escape(desc)}</p>" if desc else ""
            out.append(
                f'<section class="rp-sec" id="rp-s{sections}"{sec}>'
                f'<div class="block-head"><div><h2>{_inline(tok.text)}</h2>{p}</div></div>'
                '<div class="rp-body">'
            )
            opened = "section"
        elif tok.kind == "pick":
            if opened != "picks":
                close()
                out.append('<div class="rp-picks">')
                opened = "picks"
            picks += 1
            body = _qa(tok.items) if tok.items else ""
            out.append(
                f'<section class="rp-pick" id="rp-p{picks}">'
                f"<h3>{_pick_head(tok.text, gain_fmt, repo_names)}</h3>{body}</section>"
            )
        elif tok.kind == "table":
            summary, more = _collapsed_rows(toks, k)
            out.append(_table(tok.rows, more, repo_names))
            if more:
                out.append(
                    '<div class="rp-foot"><button type="button" class="link-btn" data-more-rows>'
                    f"{_inline(summary)}</button></div>"
                )
                k += 3
        elif tok.kind == "list":
            out.append(_stats(tok.items) if key == "summary" else _ul(tok.items))
        elif tok.kind == "details":
            out.append(f'<details class="rp-more"><summary>{_inline(tok.text)}</summary>')
        elif tok.kind == "/details":
            out.append("</details>")
        else:
            out.append(tok.text)
        k += 1
    close()
    return "\n".join(x for x in out if x)


def title(md: str) -> str | None:
    """報告的 `#` 標題；沒有時回傳 None。"""
    for line in md.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return None


def top_repos(md: str, n: int = 3) -> list[str]:
    """「Star 成長最多」段落表格的前 n 個 repo；找不到段落時回傳空清單。"""
    headings = "|".join(re.escape(h) for h in GAINERS_HEADINGS)
    section = re.search(rf"^## (?:{headings})\s*$(.*?)(?:^## |\Z)", md, re.S | re.M)
    if not section:
        return []
    return re.findall(
        r"\[([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\]\(https://github\.com/", section.group(1)
    )[:n]
