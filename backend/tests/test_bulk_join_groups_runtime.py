from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import aiosqlite


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import bulk_join_groups_runtime as runtime


def test_run_account_sets_row_factory_for_risk_check(monkeypatch, tmp_path):
    calls: dict[str, object] = {}

    async def fake_update_account_state(*args, **kwargs):
        return None

    async def fake_runtime_ready(*args, **kwargs):
        return {"ok": True}

    targets = [{"id": 1, "display_link": "https://t.me/test_group"}]

    async def fake_claim_next_target(task_id: int, account_id: int):
        if targets:
            return targets.pop(0)
        return None

    async def fake_is_task_stopped(task_id: int):
        return False

    async def fake_check_account_risk(db, account_id: int, action: str, target_key: str = ""):
        calls["row_factory"] = db.row_factory
        calls["action"] = action
        calls["target_key"] = target_key
        return {"allow": False, "reason": "blocked by test", "cooldown_seconds": 0}

    async def fake_update_attempt_result(*args, **kwargs):
        calls["attempt_status"] = args[3]
        calls["attempt_error_code"] = kwargs.get("error_code")
        return None

    async def run_test():
        monkeypatch.setattr(runtime, "DB_PATH", tmp_path / "runtime.sqlite3")
        monkeypatch.setattr(runtime, "TELEGRAM_CLIENTS", {36: object()})
        monkeypatch.setattr(runtime, "update_bulk_join_account_state", fake_update_account_state)
        monkeypatch.setattr(runtime, "_ensure_account_runtime_ready", fake_runtime_ready)
        monkeypatch.setattr(runtime, "_is_task_stopped", fake_is_task_stopped)
        monkeypatch.setattr(runtime, "claim_next_bulk_join_target", fake_claim_next_target)
        monkeypatch.setattr(runtime, "_check_account_risk", fake_check_account_risk)
        monkeypatch.setattr(runtime, "update_bulk_join_attempt_result", fake_update_attempt_result)

        result = await runtime._run_account(100, 36, {"join_interval_seconds": 1, "account_cooldown_hours": 0})

        assert result == {"ok": True}
        assert calls["row_factory"] is aiosqlite.Row
        assert calls["action"] == "group_join"
        assert calls["target_key"] == "https://t.me/test_group"
        assert calls["attempt_status"] == "skipped"
        assert calls["attempt_error_code"] == "RISK_BLOCKED"

    asyncio.run(run_test())
