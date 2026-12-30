"""daily workflow 執行程式與 commit 的步驟。"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
DAILY = Path(__file__).parent.parent / ".github" / "workflows" / "daily.yml"


def test_push_tolerates_files_written_after_commit() -> None:
    """逾時的步驟在 commit 之後才寫完檔案時，沒有 --autostash 的 git pull --rebase 會失敗。"""
    pulls = [line for line in DAILY.read_text(encoding="utf-8").splitlines() if "git pull" in line]
    assert pulls
    assert all("--rebase --autostash" in line for line in pulls)


def test_each_attempt_deploys_the_site_it_uploaded() -> None:
    """重跑失敗的 job 時會再上傳一次：同一次執行裡兩個檔案同名時，deploy-pages 會失敗。"""
    text = DAILY.read_text(encoding="utf-8")
    uploads = re.findall(
        r"actions/upload-pages-artifact@.*\n(?:        if: .*\n)?((?: {8,}.*\n)+)", text
    )
    assert uploads
    assert all("          name: github-pages-${{ github.run_attempt }}\n" in u for u in uploads)
    names = re.findall(r'echo "uploaded=(.*?)"', text)
    assert names == ["github-pages-$GITHUB_RUN_ATTEMPT"] * len(uploads)
    [deployed] = re.findall(
        r"actions/deploy-pages@.*\n        with:\n +artifact_name: (.*)\n", text
    )
    assert deployed == "${{ needs.daily.outputs.site || needs.site.outputs.site }}"


def _runs(job: str, *, event: str, scheduled: bool, collected: bool = False) -> bool:
    """以 job 的 if 條件判斷它在 main 上會不會執行。"""
    text = DAILY.read_text(encoding="utf-8")
    found = re.search(rf"(?m)^  {job}:\n(?:    .*\n)*?    if: (.+)\n", text)
    assert found
    condition = found[1].removeprefix("${{ ").removesuffix(" }}")
    for name, value in {
        "cancelled()": False,
        "github.ref": "refs/heads/main",
        "github.event_name": event,
        "inputs.scheduled": scheduled,
        "inputs.site_only": False,
        "needs.check.outputs.skip": str(collected).lower(),
    }.items():
        condition = condition.replace(name, repr(value))
    condition = re.sub(r"!(?!=)", " not ", condition)
    return bool(eval(condition.replace("&&", "and").replace("||", "or"), {"__builtins__": {}}))


@pytest.mark.parametrize(
    ("event", "scheduled", "checked"),
    [
        ("schedule", False, True),
        ("workflow_dispatch", True, True),
        ("workflow_dispatch", False, False),
    ],
    ids=["schedule", "external-cron", "manual"],
)
def test_only_manual_runs_collect_a_complete_day_again(
    event: str, scheduled: bool, checked: bool
) -> None:
    """外部 cron 與延遲的排程同一天都觸發時，後到的跳過；手動執行不檢查，照常收集。"""
    assert _runs("check", event=event, scheduled=scheduled) is checked
    # check 沒有執行時，skip 是空的。
    assert _runs("daily", event=event, scheduled=scheduled, collected=checked) is not checked
    assert _runs("daily", event=event, scheduled=scheduled, collected=False)


def _step(name: str) -> str:
    steps = DAILY.read_text(encoding="utf-8").split("\n      - ")
    return next(s for s in steps if s.startswith(f"name: {name}\n"))


def _script(name: str) -> str:
    """名為 name 的步驟的 run 內容。"""
    _, _, script = _step(name).partition("\n        run: ")
    lines = script.split("\n")
    if lines[0] != "|":
        return lines[0] + "\n"
    body = [line for line in lines[1:] if not line or line.startswith(" " * 10)]
    return textwrap.dedent("\n".join(body))


def test_translation_step_failure_only_warns() -> None:
    assert "continue-on-error: true" in _step("翻譯說明")
    condition = "if: ${{ !cancelled() && steps.translate.outcome == 'failure' }}"
    assert condition in _step("翻譯異常提醒")
    assert "steps.translate.outcome" not in _step("各步驟結果")
    done = subprocess.run(
        ["bash", "-e", "-c", _script("翻譯異常提醒")], capture_output=True, text=True, check=True
    )
    assert done.stdout.startswith("::warning::")


def test_programs_replace_the_shell_of_their_step() -> None:
    """沒有 exec 時，逾時的步驟留下的程式會和後面的步驟同時改資料。"""
    text = DAILY.read_text(encoding="utf-8")
    commands = [
        line.strip().removeprefix("run: ")
        for line in text.splitlines()
        if "python -m starstrata" in line
    ]
    assert len(commands) == 9 and all(c.startswith("exec uv run ") for c in commands)


@pytest.mark.parametrize("sent", [signal.SIGINT, signal.SIGTERM])
def test_program_stops_when_the_runner_cancels_its_step(
    tmp_path: Path, sent: signal.Signals
) -> None:
    """runner 把步驟寫成腳本檔執行，取消時對 shell 送 SIGINT，再送 SIGTERM。"""
    started = tmp_path / "pid"
    program = tmp_path / "slow.py"
    program.write_text(
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "Path(sys.argv[1]).write_text(str(os.getpid()))\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    script = tmp_path / "step.sh"
    script.write_text(f"exec uv run --no-sync python {program} {started}\n", encoding="utf-8")
    shell = subprocess.Popen(
        ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", str(script)],
        cwd=REPO_ROOT,
        start_new_session=True,
        # 子行程會繼承「忽略 SIGINT」的狀態，例如從某些背景 shell 執行 pytest 時。
        preexec_fn=lambda: signal.signal(sent, signal.SIG_DFL),
    )
    try:
        deadline = time.monotonic() + 30
        while not (started.is_file() and started.read_text(encoding="utf-8")):
            assert time.monotonic() < deadline and shell.poll() is None
            time.sleep(0.05)
        pid = int(started.read_text(encoding="utf-8"))
        shell.send_signal(sent)
        shell.wait(timeout=30)
        while _alive(pid):
            assert time.monotonic() < deadline
            time.sleep(0.05)
    finally:
        if shell.poll() is None:
            shell.kill()


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.parametrize(
    ("day", "expected"), [("2026-12-01", ["--date", "2026-12-01"]), (None, [])]
)
def test_notify_uses_the_day_that_was_collected(
    tmp_path: Path, day: str | None, expected: list[str]
) -> None:
    """執行跨過午夜時，通知仍是收集那天的；沒有收集時由 notify 取今天。"""
    (tmp_path / "uv").write_text(
        f"#!{sys.executable}\nimport sys\nprint(*sys.argv[1:])\n", encoding="utf-8"
    )
    (tmp_path / "uv").chmod(0o755)
    if day:
        (tmp_path / "day").write_text(day, encoding="utf-8")
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "DAY_FILE": "day"}
    done = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", _script("通知")],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    command = ["run", "--no-sync", "python", "-m", "starstrata", "notify"]
    assert done.stdout.split() == [*command, *expected]


def test_commit_message_uses_the_day_that_was_collected() -> None:
    script = _script("commit 並 push 資料")
    found = re.search(r'git commit -q -m "chore\(data\): \$\((.+)\) 每日快照"', script)
    assert found and found[1] == 'cat "$DAY_FILE" 2> /dev/null || date +%F'
    assert 'collect --day-file "$DAY_FILE"' in _script("收集")


@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"], ids=["plain", "bom"])
def test_locale_step_reads_the_config_the_program_accepts(tmp_path: Path, bom: bytes) -> None:
    """「讀取語言」步驟與程式讀同一個 config.toml：開頭有 BOM 時也讀得到。"""
    commands = re.findall(
        r"run: python -c '(.+)' >> \"\$GITHUB_OUTPUT\"", DAILY.read_text(encoding="utf-8")
    )
    assert len(commands) == 2 and len(set(commands)) == 1
    (tmp_path / "config.toml").write_bytes(bom + '# 註解\n[i18n]\nlocale = "en"\n'.encode())
    done = subprocess.run(
        [sys.executable, "-c", commands[0]], cwd=tmp_path, capture_output=True, text=True
    )
    assert (done.returncode, done.stdout) == (0, "locale=en\n"), done.stderr
