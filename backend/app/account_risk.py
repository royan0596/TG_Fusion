"""Local, reviewable account-level warnings. No Telegram operations or scheduling."""
from __future__ import annotations

import re

import aiosqlite


# Only keep normalized reasons. The source error may include private connection details.
_REASONS = {
    "PEER_FLOOD": "Telegram 返回反垃圾限制，账号部分发送操作受限。",
    "USER_RESTRICTED": "Telegram 明确限制了该账号的部分操作。",
    "ACCOUNT_RESTRICTED": "平台返回账号级限制，具体能力和期限需核实。",
    "FROZEN_METHOD_INVALID": "Telegram 返回账号冻结，当前操作受限。",
    "ACCOUNT_FROZEN": "平台返回账号冻结。",
    "PHONE_NUMBER_BANNED": "平台返回该账号的号码已被封禁。",
    "USER_DEACTIVATED_BAN": "平台返回该账号已被封禁停用。",
    "SUPERGROUP_SEND_REVIEW": "记录提示超级群或频道发言受限，暂时无法确定是否影响其他群。",
}
_NAMES = {
    "PEERFLOODERROR": "PEER_FLOOD",
    "USERRESTRICTEDERROR": "USER_RESTRICTED",
    "ACCOUNTRESTRICTEDERROR": "ACCOUNT_RESTRICTED",
    "FROZENMETHODINVALIDERROR": "FROZEN_METHOD_INVALID",
    "ACCOUNTFROZENERROR": "ACCOUNT_FROZEN",
    "PHONENUMBERBANNEDERROR": "PHONE_NUMBER_BANNED",
    "USERDEACTIVATEDBANERROR": "USER_DEACTIVATED_BAN",
}
_EXPLICIT = re.compile(r"(?<![A-Z0-9_])(" + "|".join(_NAMES.values()) + r")(?![A-Z0-9_])")
_MIGRATION = "migration.account_risk.group_messages.v1"


def classify(message: str, error_name: str = "") -> str:
    """A concrete RPC error takes precedence over its sometimes ambiguous description."""
    name = (error_name or "").upper()
    text = (message or "").upper()
    if name in _NAMES:
        return _NAMES[name]
    if name == "USERBANNEDINCHANNELERROR" or "USER_BANNED_IN_CHANNEL" in text:
        return ""
    match = _EXPLICIT.search(text)
    if match:
        return match.group(1)
    if "账号触发 TELEGRAM 反垃圾限制" in text:
        return "PEER_FLOOD"
    if "限制在超级群/频道发言" in text or "BANNED FROM SENDING MESSAGES IN SUPERGROUPS/CHANNELS" in text:
        return "SUPERGROUP_SEND_REVIEW"
    return ""


async def capture(conn, record_id: int, task_id: int, code: str) -> None:
    """Write in the send record transaction, once per record. Never store raw diagnostics."""
    if code not in _REASONS:
        return
    await conn.execute(
        """INSERT INTO account_risk_events(account_id, task_id, record_id, code, detected_at)
           SELECT r.account_id, r.task_id, r.id, ?, r.updated_at
           FROM group_message_send_records r JOIN accounts a ON a.id=r.account_id
           WHERE r.id=? AND r.task_id=? AND r.status IN ('failed','skipped')
           ON CONFLICT(record_id) DO NOTHING""",
        (code, record_id, task_id),
    )


async def import_history(conn) -> None:
    """One local migration, even after a warning was acknowledged or the task deleted."""
    async with conn.execute("SELECT 1 FROM settings WHERE key=?", (_MIGRATION,)) as cursor:
        if await cursor.fetchone():
            return
    async with conn.execute(
        """SELECT id,task_id,error_message FROM group_message_send_records
           WHERE status IN ('failed','skipped') AND account_id IS NOT NULL AND error_message<>''
           ORDER BY id"""
    ) as cursor:
        async for record_id, task_id, message in cursor:
            code = classify(message)
            if code:
                await capture(conn, record_id, task_id, code)
    await conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?, '1')", (_MIGRATION,))


async def current(conn) -> dict[int, dict]:
    # Prefer explicit evidence over review-only reports. Version covers all pending
    # evidence, so a stale dialog cannot clear a new warning of either kind.
    async with conn.execute(
        """SELECT account_id,code,detected_at,task_id,record_id,revision FROM (
               SELECT *, MAX(id) OVER (PARTITION BY account_id) AS revision,
                      ROW_NUMBER() OVER (PARTITION BY account_id ORDER BY
                        (code='SUPERGROUP_SEND_REVIEW'),detected_at DESC,id DESC) AS rn
               FROM account_risk_events WHERE acknowledged_at IS NULL
           ) WHERE rn=1"""
    ) as cursor:
        return {
            account_id: {
                "level": "review" if code == "SUPERGROUP_SEND_REVIEW" else "restricted",
                "code": code, "reason": _REASONS[code], "detected_at": stamp,
                "task_id": task_id, "record_id": record_id, "version": revision,
            }
            for account_id, code, stamp, task_id, record_id, revision in await cursor.fetchall()
            if code in _REASONS
        }


async def acknowledge(path, account_id: int, version: int) -> dict:
    if not (0 < account_id < 2**63 and 0 < version < 2**63):
        return {"ok": False, "message": "账号或标记编号无效"}
    async with aiosqlite.connect(path) as conn:
        async with conn.execute(
            """UPDATE account_risk_events SET acknowledged_at=CURRENT_TIMESTAMP
               WHERE account_id=? AND acknowledged_at IS NULL
                 AND EXISTS (SELECT 1 FROM accounts WHERE id=?)
                 AND ?=(SELECT MAX(id) FROM account_risk_events
                        WHERE account_id=? AND acknowledged_at IS NULL)""",
            (account_id, account_id, version, account_id),
        ) as cursor:
            changed = cursor.rowcount > 0
        await conn.commit()
    if not changed:
        return {"ok": False, "message": "标记已发生变化，请刷新账号列表后重新核对"}
    return {"ok": True, "message": "已清除本地标记。平台限制和任务状态保持不变。"}
