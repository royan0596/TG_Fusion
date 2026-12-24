"""Read an original asset message and commit its evidence without dispatching work."""
from __future__ import annotations

import json
import re

import aiosqlite

from app import asset_group_lists as lists, db


_IN_PROGRESS: set[tuple[int, int]] = set()


def _result(message: str, status: str = "uncertain", *, ok: bool = False) -> dict:
    return {"ok": ok, "status": status, "message": message}


async def _one(conn, sql, *args):
    async with conn.execute(sql, args) as cur:
        row = await cur.fetchone()
        return dict(row) if row else {}


async def _snapshot(conn, task_id: int, record_id: int):
    # The same snapshot must still be present at commit. Never keep a database
    # transaction open across the potentially slow Telegram read.
    task = await _one(conn, """SELECT t.status,t.started_at,t.updated_at,c.current_period,
            c.execution_mode,c.end_condition,c.per_group_send_limit,c.unlimited_per_group
        FROM tasks t JOIN asset_group_message_task_configs c ON c.task_id=t.id
        WHERE t.id=? AND t.category='asset_group_message'""", task_id)
    row = await _one(conn, """SELECT r.*, (SELECT COALESCE(MAX(check_index),0)
        FROM group_message_delivery_checks WHERE record_id=r.id) AS check_index
        FROM group_message_send_records r JOIN accounts a ON a.id=r.account_id
        WHERE r.task_id=? AND r.id=?""", task_id, record_id)
    config = await _one(conn, "SELECT * FROM group_message_task_configs WHERE task_id=?", task_id)
    target = await _one(conn, """SELECT t.*,g.tg_chat_id AS resource_chat_id
        FROM asset_group_message_targets t LEFT JOIN tg_resources g ON g.id=t.tg_resource_id
        WHERE t.task_id=? AND t.group_link=?""", task_id, row.get("group_link"))
    return task, row, config, target


def _original_chat(row: dict, target: dict, current: bool) -> str:
    try:
        events = json.loads(row["network_trace"] or "[]")
        if not isinstance(events, list):
            return ""
        snapshot = next((e for e in reversed(events) if isinstance(e, dict) and
                         e.get("phase") == "edit_expected"), None)
    except (ValueError, TypeError, RecursionError):
        return ""
    original = str(snapshot.get("chat_id") or "").strip() if snapshot is not None else ""
    chat = str(target.get("tg_chat_id") or "").strip()
    if current:
        if not chat or (snapshot is not None and original != chat):
            return ""
        # Pre-snapshot records cannot use a target that was rebuilt after delivery.
        if snapshot is None and target["created_at"] > row["created_at"]:
            return ""
        if target.get("resource_chat_id") and target["resource_chat_id"] != chat:
            return ""
        original = chat
    # Historical periods require immutable evidence of the original chat.
    return original if re.fullmatch(r"-?[1-9][0-9]{0,18}", original) else ""


async def _adjust_target(conn, task, row, target, status, message):
    # sent+uncertain already counted in ordinary sends. Check the other records
    # too, in case the worker stopped between receipt and counter bookkeeping.
    summary = await _one(conn, """SELECT COUNT(DISTINCT CASE
            WHEN status='sent' THEN account_id || ':' || tg_message_id END) AS sent,
            MAX(id) AS last_id FROM group_message_send_records
        WHERE task_id=? AND group_link=? AND round_index=?""",
        row["task_id"], row["group_link"], row["round_index"])
    confirmed = status == "confirmed"
    count = int(target["send_count"])
    if confirmed:
        count = max(count, summary["sent"])
    elif row["status"] == "sent" and count > summary["sent"]:
        count -= 1
    failures = max(0, target["failed_count"] + int(not confirmed) - int(row["status"] == "failed"))
    change_state = summary["last_id"] == row["id"]
    state = target["status"]
    code, reason = target["blocked_reason_code"], target["blocked_reason"]
    if change_state:
        if confirmed:
            enough = task["execution_mode"] == "one_pass" or (
                task["end_condition"] == "per_group_complete" and not task["unlimited_per_group"]
                and count >= max(1, task["per_group_send_limit"]))
            if enough or state == "completed":
                state, code, reason = "completed", "", ""
            elif state in {"running", "pending", "cooling"} or code in {"DELIVERY_UNCERTAIN", "GREETING_EDIT_INCOMPLETE"}:
                state, code, reason = "blocked", "RECHECK_CONFIRMED", "原消息已确认，剩余目标不会自动投递"
        else:
            state = "blocked"
            code = "DELIVERY_DELETED" if status == "deleted" else "GREETING_EDIT_INCOMPLETE"
            reason = message
    await conn.execute("""UPDATE asset_group_message_targets SET send_count=?,failed_count=?,
            status=?,blocked_reason_code=?,blocked_reason=?,
            error_message=CASE WHEN ? THEN ? ELSE error_message END,
            next_send_at=CASE WHEN ? THEN NULL ELSE next_send_at END,
            last_sent_at=CASE WHEN ? THEN COALESCE(?,last_sent_at,?) ELSE last_sent_at END,
            completed_at=CASE WHEN ? THEN COALESCE(completed_at,CURRENT_TIMESTAMP) ELSE completed_at END,
            updated_at=CURRENT_TIMESTAMP WHERE id=? AND task_id=?""",
        (count,failures,state,code,reason,change_state,reason,state in ("completed","blocked"),
         change_state and confirmed,row["sent_at"],row["created_at"],state in ("completed","blocked"),
         target["id"],row["task_id"]))


async def _commit(conn, snapshot, status, message):
    task, row, _, target = snapshot
    task_id, record_id = row["task_id"], row["id"]
    await conn.execute("BEGIN IMMEDIATE")
    if await _snapshot(conn, task_id, record_id) != snapshot:
        return _result("任务或记录已变化，请刷新后再核实")
    check = {"confirmed": "exists", "uncertain": "unavailable"}.get(status, status)
    await conn.execute("""INSERT INTO group_message_delivery_checks
        (task_id,record_id,check_index,status,message) VALUES (?,?,?,?,?)""",
        (task_id,record_id,row["check_index"]+1,check,"手动复查：" + message))
    if status != "uncertain":
        confirmed = status == "confirmed"
        # Keep all earlier diagnostics private and preserve the original failure
        # before replacing the record's current outcome.
        trace = json.loads(row["network_trace"] or "[]")
        trace.append({"phase":"manual_recheck","old_status":row["status"],
                      "old_delivery":row["delivery_status"],"old_error":row["error_message"]})
        await conn.execute("""UPDATE group_message_send_records SET status=?,delivery_status=?,
            error_message=?,network_trace=?,updated_at=CURRENT_TIMESTAMP,
            sent_at=CASE WHEN ? THEN COALESCE(sent_at,created_at) ELSE sent_at END
            WHERE task_id=? AND id=?""",
            ("sent" if confirmed else "failed",status,"" if confirmed else message,
             json.dumps(trace,ensure_ascii=True),confirmed,task_id,record_id))
        if row["round_index"] == task["current_period"]:
            await _adjust_target(conn, task, row, target, status, message)
            await lists.sync_dynamic(conn, task_id, task["current_period"])
    await conn.commit()
    return _result(message, status, ok=True)


async def recheck_original(task_id: int, record_id: int) -> dict:
    from app import asset_reconcile
    key = (task_id, record_id)
    if key in _IN_PROGRESS:
        return _result("正在核实这条消息，请勿重复操作")
    if not all(0 < i <= 2**63 - 1 for i in key):
        return _result("任务或记录编号无效")
    _IN_PROGRESS.add(key)
    try:
        async with aiosqlite.connect(db.DB_PATH) as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("BEGIN")
            snapshot = await _snapshot(conn, task_id, record_id)
        task, row, config, target = snapshot
        if not task or not row:
            return _result("找不到对应的批量群组信息任务、原账号或记录")
        if task["status"] not in {"partial","completed","paused","stopped","failed","draft"}:
            return _result("请先暂停任务或等待本轮结束")
        if row["status"] not in ("failed", "sent") or row["delivery_status"] != "uncertain":
            return _result("仅可核实送达结果不明的记录")
        message_id = str(row["tg_message_id"] or "")
        if not re.fullmatch(r"[1-9][0-9]{0,9}", message_id) or int(message_id) > 2147483647:
            return _result("缺少有效的原消息编号，无法核实")
        chat = _original_chat(row, target, row["round_index"] == task["current_period"])
        if not chat:
            return _result("缺少原群编号或目标已变化，保留待核实状态")
        expected = asset_reconcile.expected_from_record(row, config, chat)
        if not expected or expected.get("chat_id") != chat:
            return _result("无法从原发送记录验证正文或群组，保留待核实状态")
        client = db.TELEGRAM_CLIENTS.get(row["account_id"])
        if client is None or not client.is_connected():
            return _result("原账号未连接，暂时无法核实")
        status, message = await asset_reconcile.read_original(client, chat, message_id, expected)
        if db.TELEGRAM_CLIENTS.get(row["account_id"]) is not client:
            return _result("原账号连接已变化，请再次核实")
        if status not in {"confirmed", "uncertain", "deleted", "edit_failed"}:
            return _result("暂时无法确认原消息")
        async with aiosqlite.connect(db.DB_PATH) as conn:
            conn.row_factory = aiosqlite.Row
            return await _commit(conn, snapshot, status, message[:480])
    except aiosqlite.Error:
        return _result("复查记录读写失败，请稍后再试")
    finally:
        _IN_PROGRESS.discard(key)

