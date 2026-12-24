"""An account may still be a member without contributing any usable coverage."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json


def restriction_until(rights) -> str:
    """Use Telegram's deadline or retain an undated observation for 30 days."""
    until = getattr(rights, "until_date", None)
    if isinstance(until, datetime) and until.year > 1970:
        until = until.replace(tzinfo=until.tzinfo or timezone.utc).astimezone(timezone.utc)
    else:
        until = datetime.now(timezone.utc) + timedelta(days=30)
    return until.strftime("%Y-%m-%d %H:%M:%S")


def chat_key(chat_id) -> str:
    value = str(chat_id or "").strip()
    return value[4:] if value.startswith("-100") and len(value) > 4 else value.lstrip("+")


async def set_restriction(db, until: str | None, account_id: int, chat_id: str):
    # A past timestamp rather than NULL on recovery lets old credited attempts
    # contribute again even if a previous restart stored a reduced group total.
    chat = chat_key(chat_id)
    if not chat:
        return
    await db.execute("""UPDATE account_joined_groups SET send_restricted_until=COALESCE(?1,CURRENT_TIMESTAMP)
        WHERE account_id=?2 AND tg_chat_id IN (?3,?4) AND status='active'
          AND (?1 IS NOT NULL OR send_restricted_until>CURRENT_TIMESTAMP)""",
        (until, account_id, chat, "-100" + chat))


async def migrate(db):
    # Only import unambiguous preflight results, once. A later successful send
    # by the SAME account in the SAME chat supersedes an old mute.
    await db.execute("ALTER TABLE account_joined_groups ADD COLUMN send_restricted_until TEXT")
    await db.execute(f"""
        WITH evidence AS (
            SELECT r.account_id,{_chat("t.tg_chat_id")} AS chat,r.status,r.updated_at,
                   row_number() OVER (PARTITION BY r.account_id,{_chat("t.tg_chat_id")} ORDER BY r.id DESC) AS newest
            FROM group_message_send_records r
            JOIN asset_group_message_targets t ON t.task_id=r.task_id AND t.group_link=r.group_link
            WHERE r.account_id>0 AND t.tg_chat_id<>''
              AND r.updated_at>datetime('now','-30 days')
              AND (r.status='sent' OR (r.status IN ('skipped','failed')
                   AND r.error_message LIKE '当前账号在该群被禁言%'))
        )
        UPDATE account_joined_groups AS g SET send_restricted_until=datetime(e.updated_at,'+30 days')
        FROM evidence e WHERE e.newest=1 AND e.status<>'sent' AND g.status='active'
          AND e.chat<>'' AND g.tg_chat_id IN (e.chat,'-100'||e.chat) AND g.account_id=e.account_id
    """)


async def filter_candidates(db, targets: list[dict], account_ids: list[int]) -> list[dict]:
    """Filter in memory, retaining empty targets for progress and reporting."""
    if not targets or not account_ids:
        return []
    muted = defaultdict(set)
    async with db.execute("""
        SELECT tg_chat_id,account_id FROM account_joined_groups
        WHERE status='active' AND send_restricted_until>CURRENT_TIMESTAMP
          AND account_id IN (SELECT value FROM json_each(?))
    """, (json.dumps(account_ids),)) as cursor:
        for chat_id, account_id in await cursor.fetchall():
            muted[chat_key(chat_id)].add(account_id)
    notices = []
    for target in targets:
        restricted = muted.get(chat_key(target.get("tg_chat_id")))
        if not restricted:
            continue
        available = [a for a in target["candidate_account_ids"] if a not in restricted]
        target["candidate_account_ids"] = available
        for key in ("primary_account_id", "current_account_id"):
            if target.get(key) in restricted:
                target[key] = available[0] if available else None
        notices.append({
            "group_link": target["group_link"],
            "group_name": target.get("group_name") or target["group_link"],
            "restricted_account_count": len(restricted),
            "available_account_count": len(available),
        })
    return notices


# Telegram may return a bare id or a marked channel id. Resource/link
# fallbacks are only safe when at least one side has no numerical chat id.
def _chat(column):
    return f"""CASE WHEN {column} GLOB '*[^0-9-]*' THEN ''
        WHEN {column} LIKE '-100_%' THEN substr({column},5) ELSE {column} END"""


TARGET_MATCH = f"""(
    ({_chat("g.tg_chat_id")}<>'' AND {_chat("g.tg_chat_id")}={_chat("t.tg_chat_id")})
    OR (({_chat("g.tg_chat_id")}='' OR {_chat("t.tg_chat_id")}='')
        AND (g.tg_resource_id=t.tg_resource_id OR (g.link<>'' AND g.link IN (t.group_link,t.display_link))))
)"""


async def restricted_for_target(db, target_id: int, account_id: int) -> bool:
    # An "already joined" response or a completed verification proves
    # membership, not the right to speak.
    async with db.execute(f"""
        SELECT 1 FROM bulk_join_group_targets t JOIN account_joined_groups g ON {TARGET_MATCH}
        WHERE t.id=? AND g.account_id=? AND g.send_restricted_until>CURRENT_TIMESTAMP LIMIT 1
    """, (target_id, account_id)) as cursor:
        return await cursor.fetchone() is not None


def _pairs(member_filter: str) -> str:
    # Separate equijoins let SQLite index each key once instead of scanning
    # every membership for every group. LIMIT -1 prevents SQLite 3.37 from
    # flattening the computed chat keys back into quadratic expression joins.
    return f"""
    groups AS (
        SELECT id, tg_resource_id, group_link, display_link, {_chat("tg_chat_id")} AS chat FROM selected LIMIT -1
    ), members AS (
        SELECT account_id, tg_resource_id, link, {_chat("tg_chat_id")} AS chat,
               send_restricted_until>CURRENT_TIMESTAMP AS restricted
        FROM account_joined_groups WHERE status='active' AND {member_filter} LIMIT -1
    ), pairs AS (
        SELECT t.id,g.account_id,g.restricted FROM groups t JOIN members g ON g.chat=t.chat WHERE t.chat<>''
        UNION ALL
        SELECT t.id,g.account_id,g.restricted FROM groups t JOIN members g ON g.tg_resource_id=t.tg_resource_id
            WHERE g.chat='' OR t.chat=''
        UNION ALL
        SELECT t.id,g.account_id,g.restricted FROM groups t JOIN members g ON g.link=t.group_link
            WHERE g.link<>'' AND (g.chat='' OR t.chat='')
        UNION ALL
        SELECT t.id,g.account_id,g.restricted FROM groups t JOIN members g ON g.link=t.display_link
            WHERE g.link<>'' AND (g.chat='' OR t.chat='')
    )
    """


RESOURCE_UNDER_TARGET = f"""
    r.id NOT IN (
        WITH selected AS (
            SELECT id,id AS tg_resource_id,tg_chat_id,link AS group_link,display_link FROM tg_resources
        ), {_pairs("account_id IN (SELECT value FROM json_each(?))")}
        SELECT id FROM (
            SELECT id,account_id FROM pairs GROUP BY id,account_id HAVING NOT COALESCE(MAX(restricted),0)
        ) GROUP BY id HAVING COUNT(*)>=?
    )
"""

PREEXISTING = f"""
    WITH selected AS (
        SELECT * FROM bulk_join_group_targets WHERE task_id=?1 AND success_count<target_count
    ), {_pairs("account_id IN (SELECT account_id FROM bulk_join_group_account_states WHERE task_id=?1)")}
    SELECT id AS target_id,account_id FROM pairs p
    WHERE NOT EXISTS (
        SELECT 1 FROM bulk_join_group_attempts a
        WHERE a.task_id=?1 AND a.target_id=p.id AND a.account_id=p.account_id
    )
    GROUP BY id,account_id HAVING NOT COALESCE(MAX(restricted),0)
"""


def _bulk_coverage(*, preview: bool) -> str:
    """Success attempts are history; their contribution can change on mute or expiry.

    Read-only progress also includes usable, as-yet unrecorded members of the
    selected pool. At startup PREEXISTING must still record those exactly once.
    """
    member_filter = "send_restricted_until IS NOT NULL"
    if preview:
        member_filter += """ OR account_id IN (
            SELECT account_id FROM bulk_join_group_account_states
            WHERE task_id IN (SELECT DISTINCT task_id FROM selected)
        )"""
    extra = "i.unrecorded" if preview else "0"
    return f"""
    WITH selected AS (
        SELECT * FROM bulk_join_group_targets WHERE task_id IN (SELECT value FROM json_each(?))
    ), {_pairs(f"EXISTS (SELECT 1 FROM selected) AND ({member_filter})")}, matched AS (
        SELECT p.id,t.task_id,p.account_id,MAX(p.restricted) AS active
        FROM pairs p JOIN selected t ON t.id=p.id GROUP BY p.id,p.account_id
    ), impact AS (
        SELECT r.id, SUM(CASE WHEN s.account_id IS NOT NULL AND r.active THEN 1 ELSE 0 END) AS restricted,
               SUM(CASE WHEN a.status='success' AND r.active IS NOT NULL THEN 1 ELSE 0 END) AS affected,
               SUM(CASE WHEN a.status='success' AND r.active THEN 1 ELSE 0 END) AS lost,
               SUM(CASE WHEN s.account_id IS NOT NULL AND a.account_id IS NULL
                         AND NOT COALESCE(r.active,0) THEN 1 ELSE 0 END) AS unrecorded
        FROM matched r
        LEFT JOIN bulk_join_group_account_states s ON s.task_id=r.task_id AND s.account_id=r.account_id
        LEFT JOIN bulk_join_group_attempts a ON a.task_id=r.task_id AND a.target_id=r.id AND a.account_id=r.account_id
        GROUP BY r.id
    ), counted AS (
        SELECT t.*, COALESCE(i.restricted,0) AS restricted_account_count,
            CASE WHEN i.affected>0 THEN MIN(t.target_count, (
                SELECT COUNT(*) FROM bulk_join_group_attempts a
                WHERE a.task_id=t.task_id AND a.target_id=t.id AND a.status='success'
            ) - i.lost + {extra})
            WHEN t.success_count<t.target_count AND {extra}>0 THEN MIN(t.target_count,t.success_count+{extra})
            ELSE t.success_count END AS effective_count
        FROM selected t LEFT JOIN impact i ON i.id=t.id
    ), coverage AS (
        SELECT *, CASE WHEN effective_count>=target_count THEN 'success'
            WHEN status='success' THEN CASE WHEN effective_count>0 THEN 'partial' ELSE 'pending' END
            ELSE status END AS effective_status
        FROM counted
    )
    """


BULK_COVERAGE = _bulk_coverage(preview=True)
RECONCILE_COVERAGE = _bulk_coverage(preview=False)
