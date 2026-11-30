"""把 reports.render() 產生的週報、月報 Markdown 轉成 dashboard 顯示用的 HTML。

報告格式由 render() 固定產生，只轉換它會用到的語法，不引入 Markdown 套件：
- 標題 `#`（不輸出，由頁面顯示）、`##`、`###`，層級各下移一級。
- 段落、`- ` 清單、`> ` 引言、表格（對齊列的 `---:` 靠右）。
- 整行的 `<details><summary>文字</summary>` 與 `</details>`，摘要文字照樣跳脫。
- 行內：反斜線跳脫、`**粗體**`、行內 code、`[owner/name](https://github.com/owner/name)` 連結。

`##` 依序加上 id `rp-s1`、`rp-s2`…；`###` 連同緊接的清單包成 `<section class="rp-pick">`，
id 依序為 `rp-p1`、`rp-p2`…，供頁面目錄跳轉。含 missing_marker 的引言加上 class `rp-warn`。
表格中第一欄空白的列加上 class `cont`。重點專案標題結尾的本期新增放進 `span.rp-gain`。

所有文字一律跳脫。只有網址與文字都是同一個 GitHub repo 的連結會轉成站內詳細頁連結，
其他連結只留文字，因為解讀內容源自 README，不能在頁面產生外部連結。
"""

from __future__ import annotations

import html
import re

from starstrata.reports import GAINERS_HEADINGS, has_missing

_REPO_URL = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")
_LINK = re.compile(r"\[([^\]\\]+)\]\((https://[^)\s]+)\)")
_ALIGN = re.compile(r"\s*:?-{3,}:?\s*")
_BLOCK_START = re.compile(r"(#{1,3} |\||- |> |<details><summary>|</details>$)")
_DETAILS = re.compile(r"<details><summary>(.*)</summary>")
# 重點專案標題結尾的本期新增，例如 ` · +8,607 ★`。
_PICK_GAIN = re.compile(r"(.*\S) · (\+[\d,]+ ★)")


def _inline(text: str) -> str:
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
                out.append(f"<strong>{_inline(text[i + 2 : end])}</strong>")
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
                out.append(
                    f'<a href="#/repo/{owner}/{name}"><span class="own">{owner}/</span>{name}</a>'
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


def _table(rows: list[list[str]]) -> str:
    head, body = rows[0], rows[2:]
    aligns = rows[1] if len(rows) > 1 else []
    right = (
        [a.strip().endswith(":") for a in aligns]
        if all(_ALIGN.fullmatch(a) for a in aligns)
        else []
    )

    def cls(k: int) -> str:
        return ' class="num"' if k < len(right) and right[k] else ""

    th = "".join(f'<th scope="col"{cls(k)}>{_inline(h)}</th>' for k, h in enumerate(head))
    # 第一欄空白的列延續上一列的分組，例如同一天的爆紅警示。
    trs = "".join(
        ('<tr class="cont">' if r and not r[0] else "<tr>")
        + "".join(f"<td{cls(k)}>{_inline(c)}</td>" for k, c in enumerate(r))
        + "</tr>"
        for r in body
    )
    table = f'<table class="rp-data"><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>'
    return f'<div class="rp-table">{table}</div>'


def _list(lines: list[str], i: int) -> tuple[str, int]:
    """從第 i 行起連續的 `- ` 清單，回傳 (HTML, 清單後的行號)。"""
    items: list[str] = []
    while i < len(lines) and lines[i].startswith("- "):
        items.append(f"<li>{_inline(lines[i][2:])}</li>")
        i += 1
    return f"<ul>{''.join(items)}</ul>", i


def to_html(md: str) -> str:
    lines = md.splitlines()
    out: list[str] = []
    sections = picks = 0
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.startswith("# "):
            i += 1
        elif line.startswith("### "):
            picks += 1
            i += 1
            while i < len(lines) and not lines[i].strip():
                i += 1
            body = ""
            if i < len(lines) and lines[i].startswith("- "):
                body, i = _list(lines, i)
            head = _inline(line[4:])
            if gain := _PICK_GAIN.fullmatch(line[4:]):
                head = (
                    f"<span>{_inline(gain.group(1))}</span>"
                    f'<span class="rp-gain">{html.escape(gain.group(2))}</span>'
                )
            out.append(f'<section class="rp-pick" id="rp-p{picks}"><h4>{head}</h4>{body}</section>')
        elif line.startswith("## "):
            sections += 1
            out.append(f'<h3 id="rp-s{sections}">{_inline(line[3:])}</h3>')
            i += 1
        elif line.startswith("|"):
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            out.append(_table(rows))
        elif line.startswith("- "):
            body, i = _list(lines, i)
            out.append(body)
        elif details := _DETAILS.fullmatch(line):
            out.append(f'<details class="rp-more"><summary>{_inline(details.group(1))}</summary>')
            i += 1
        elif line == "</details>":
            out.append("</details>")
            i += 1
        elif line.startswith("> "):
            quote: list[str] = []
            warn = False
            while i < len(lines) and lines[i].startswith("> "):
                warn = warn or has_missing(lines[i])
                quote.append(_inline(lines[i][2:]))
                i += 1
            cls = ' class="rp-warn"' if warn else ""
            out.append(f"<blockquote{cls}>{'<br>'.join(quote)}</blockquote>")
        else:
            para: list[str] = []
            while i < len(lines) and lines[i].strip() and not _BLOCK_START.match(lines[i]):
                para.append(_inline(lines[i]))
                i += 1
            out.append(f"<p>{' '.join(para)}</p>")
    return "\n".join(out)


def title(md: str) -> str | None:
    """報告的 `#` 標題；沒有時回傳 None。"""
    for line in md.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return None


def top_repos(md: str, n: int = 3) -> list[str]:
    """「Star 增加最多」段落表格的前 n 個 repo；找不到段落時回傳空清單。"""
    headings = "|".join(re.escape(h) for h in GAINERS_HEADINGS)
    section = re.search(rf"^## (?:{headings})\s*$(.*?)(?:^## |\Z)", md, re.S | re.M)
    if not section:
        return []
    return re.findall(
        r"\[([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\]\(https://github\.com/", section.group(1)
    )[:n]
