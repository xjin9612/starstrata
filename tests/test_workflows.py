"""workflow 的 commit 步驟。"""

from __future__ import annotations

from pathlib import Path

DAILY = Path(__file__).parent.parent / ".github" / "workflows" / "daily.yml"


def test_push_tolerates_files_written_after_commit() -> None:
    """逾時的步驟在 commit 之後才寫完檔案時，沒有 --autostash 的 git pull --rebase 會失敗。"""
    pulls = [line for line in DAILY.read_text(encoding="utf-8").splitlines() if "git pull" in line]
    assert pulls
    assert all("--rebase --autostash" in line for line in pulls)
