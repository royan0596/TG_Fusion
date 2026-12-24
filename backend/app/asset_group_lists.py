"""Account-independent group lists and the guard used for every target refresh."""
from __future__ import annotations

import json

import aiosqlite

from app.asset_message_results import build_asset_message_results, classify_asset_failure


async def rows(db, sql, args=()):
    async with db.execute(sql, args) as cursor:
        return [dict(row) for row in await cursor.fetchall()]


async def fetch_results(db, task_id, period=None, targets=None):
    if targets is None:
        targets = await rows(db, """SELECT id,task_id,tg_chat_id,tg_resource_id,group_name,group_link,
            status,blocked_reason_code,blocked_reason,error_message FROM asset_group_message_targets
            WHERE task_id=? ORDER BY id""", (task_id,))
    if period is None:
        current = await rows(db, "SELECT current_period FROM asset_group_message_task_configs WHERE task_id=?", (task_id,))
        period = int(current[0]["current_period"]) if current else 0
    records = await rows(db, """SELECT r.id,r.task_id,r.group_link,r.status,r.delivery_status,
           r.error_message,r.updated_at,
           (SELECT status FROM group_message_delivery_checks c WHERE c.record_id=r.id
              ORDER BY check_index DESC, id DESC LIMIT 1) checked
           FROM group_message_send_records r WHERE task_id=? AND round_index=? ORDER BY r.id""",
                         (task_id, period))
    for item in records:
        if item["checked"]:
            item["delivery_checks"] = [{"status": item["checked"]}]
    results = build_asset_message_results(targets, records)
    for target, result in zip(targets, results):
        result["tg_chat_id"] = str(target.get("tg_chat_id") or "")
    return results


def group_ref(item):
    return {key: str(item.get(key) or "").strip() for key in ("group_link", "group_name", "tg_chat_id")}


def unique_groups(items):
    groups, ids, links = [], set(), set()
    for item in items:
        ref = group_ref(item)
        chat, link = ref["tg_chat_id"], ref["group_link"]
        if not link or link in links or (chat and chat in ids):
            continue
        links.add(link)
        ids.add(chat)
        groups.append(ref)
    return groups


async def members(db, list_id):
    return await rows(db, """SELECT group_link,group_name,tg_chat_id FROM asset_group_list_members
        WHERE list_id=? ORDER BY rowid""", (list_id,))


async def replace_members(db, list_id, items):
    groups = unique_groups(items)
    await db.execute("DELETE FROM asset_group_list_members WHERE list_id=?", (list_id,))
    await db.executemany("""INSERT INTO asset_group_list_members(list_id,group_link,group_name,tg_chat_id)
        VALUES (?,?,?,?)""", [(list_id, g["group_link"], g["group_name"], g["tg_chat_id"]) for g in groups])
    await db.execute("UPDATE asset_group_lists SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (list_id,))
    return len(groups)


def intersect(targets, allowed):
    # Where a numerical chat id was known, fail closed if a username has changed hands.
    ids = {str(x["tg_chat_id"]) for x in allowed if x.get("tg_chat_id")}
    links = {x["group_link"] for x in allowed if not x.get("tg_chat_id")}
    found, seen = [], set()
    for row in targets:
        chat = str(row.get("tg_chat_id") or "")
        key = chat or row["group_link"]
        if key not in seen and (chat in ids or row["group_link"] in links):
            seen.add(key)
            found.append(row)
    return found


def restricted(config):
    return bool(config.get("group_list_id") or config.get("target_scope") is not None)


async def apply_scope(db, config, targets):
    if config.get("group_list_id"):
        targets = intersect(targets, await members(db, config["group_list_id"]))
    if config.get("target_scope") is not None:
        targets = intersect(targets, config["target_scope"])
    return targets


async def sync_dynamic(db, task_id, period):
    lists = await rows(db, "SELECT id FROM asset_group_lists WHERE source_task_id=? AND mode='dynamic'", (task_id,))
    if lists:
        items = await fetch_results(db, task_id, period)
        confirmed = [item for item in items if item["outcome"] == "confirmed"]
        for entry in lists:
            await replace_members(db, entry["id"], confirmed)


def _restriction_evidence(attempts):
    # A photo rejection can precede a successful text send or a different error.
    # Only the policy store needs that extra evidence. Keep the real attempt intact.
    for item in attempts:
        if item["status"] in ("failed", "skipped"):
            yield item, classify_asset_failure(item)
        try:
            trace = json.loads(item["network_trace"] or "[]")
        except (TypeError, ValueError, RecursionError):
            continue
        if isinstance(trace, list) and any(
            isinstance(event, dict) and event.get("phase") == "photo_text_fallback" for event in trace
        ):
            yield item, classify_asset_failure({"error_code": "CHAT_SEND_PHOTOS_FORBIDDEN"})


async def remember_restrictions(db, task_id, period):
    """Persist observations as warnings. Do not overwrite human edits or revive dismissed evidence."""
    attempts = await rows(db, """SELECT r.id,r.status,r.error_message,r.delivery_status,r.network_trace,
            t.tg_resource_id,r.updated_at
        FROM group_message_send_records r JOIN asset_group_message_targets t
        ON t.task_id=r.task_id AND t.group_link=r.group_link
        WHERE r.task_id=? AND r.round_index=? AND t.tg_resource_id>0
          AND (r.status IN ('failed','skipped') OR (r.status='sent' AND r.network_trace <> '[]'))
        ORDER BY r.id DESC""", (task_id, period))
    seen = set()
    for item, reason in _restriction_evidence(attempts):
        code = reason["code"]
        key = (item["tg_resource_id"], code)
        if reason["scope"] != "group" or key in seen or code in {"frequency.rate", "content.text_length", "account.new_member"}:
            continue
        seen.add(key)
        await db.execute("""INSERT OR IGNORE INTO tg_resource_manual_policies
              (resource_id,account_id,rule_key,action,note,source_record_id,origin,expires_at)
              SELECT ?,0,?,'warn',?,?,'auto',datetime(?, '+30 days')
              WHERE NOT EXISTS (SELECT 1 FROM tg_resource_manual_policies
                     WHERE resource_id=? AND account_id=0 AND rule_key=?)""",
                         (*key, reason["label"] + "（历史记录，仅提示，请核实适用范围）", item["id"], item["updated_at"], *key))
        await db.execute("""UPDATE tg_resource_manual_policies SET source_record_id=?,expires_at=datetime(?, '+30 days'),
              updated_at=CURRENT_TIMESTAMP WHERE resource_id=? AND account_id=0 AND rule_key=? AND origin='auto'
              AND enabled=1 AND source_record_id<?""", (item["id"], item["updated_at"], *key, item["id"]))


async def manage(path, action, list_id=None, data=None):
    data = data or {}
    async with aiosqlite.connect(path) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("BEGIN" if action == "read" else "BEGIN IMMEDIATE")
        if action == "create":
            return await _create(db, data)
        info = await rows(db, """SELECT l.*, (SELECT count(*) FROM asset_group_list_members WHERE list_id=l.id) AS total
               FROM asset_group_lists l WHERE (? IS NULL OR l.id=?) ORDER BY updated_at DESC,id DESC""", (list_id, list_id))
        if list_id is None:
            return {"ok": True, "items": info}
        if not info:
            return {"ok": False, "message": "群组名单不存在"}
        item = info[0]
        if action == "read":
            item["members"] = await members(db, list_id)
            return {"ok": True, "item": item}
        if action == "delete":
            if await rows(db, "SELECT task_id FROM asset_group_message_task_configs WHERE group_list_id=? LIMIT 1", (list_id,)):
                return {"ok": False, "message": "有任务正在引用该名单，请先修改任务的目标来源"}
            await db.execute("DELETE FROM asset_group_list_members WHERE list_id=?", (list_id,))
            await db.execute("DELETE FROM asset_group_lists WHERE id=?", (list_id,))
        elif action == "update":
            name = str(data.get("name", item["name"])).strip()
            if not 0 < len(name) <= 100:
                return {"ok": False, "message": "名单名称须为 1–100 个字符"}
            if data.get("group_links") is not None or data.get("merge_list_id") or data.get("resource_ids"):
                if item["mode"] != "fixed":
                    return {"ok": False, "message": "动态名单由来源任务更新，不能手动修改成员"}
                groups = await members(db, list_id)
                if data.get("group_links") is not None:
                    keep = set(data["group_links"])
                    groups = [g for g in groups if g["group_link"] in keep]
                if data.get("merge_list_id"):
                    if not await rows(db, "SELECT 1 FROM asset_group_lists WHERE id=?", (data["merge_list_id"],)):
                        return {"ok": False, "message": "合并来源已失效"}
                    groups += await members(db, data["merge_list_id"])
                if data.get("resource_ids"):
                    from app.db import _normalize_group_link
                    extra = await rows(db, """SELECT title AS group_name, link AS group_link,tg_chat_id FROM tg_resources
                        WHERE id IN (SELECT value FROM json_each(?)) AND kind IN ('group','supergroup','gigagroup')""", (json.dumps(data["resource_ids"]),))
                    for group in extra:
                        group["group_link"] = _normalize_group_link(group["group_link"])
                    if not extra:
                        return {"ok": False, "message": "未选择有效的群组资源"}
                    groups += extra
                await replace_members(db, list_id, groups)
            await db.execute("UPDATE asset_group_lists SET name=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (name, list_id))
        else:
            raise ValueError(action)
        await db.commit()
        return {"ok": True, "id": list_id}


async def _create(db, data):
    task_id, mode = data["source_task_id"], data["mode"]
    name = str(data.get("name") or "").strip()
    if not 0 < len(name) <= 100 or mode not in ("dynamic", "fixed"):
        return {"ok": False, "message": "请输入 1–100 个字符的名称并选择名单类型"}
    if not await rows(db, "SELECT id FROM tasks WHERE id=? AND category='asset_group_message'", (task_id,)):
        return {"ok": False, "message": "来源任务不存在"}
    results = await fetch_results(db, task_id)
    links = set(data.get("group_links") or [])
    if mode == "dynamic":
        selected = [g for g in results if g["outcome"] == "confirmed"]
    else:
        selected = [g for g in results if g["group_link"] in links]
    if not selected or links != {g["group_link"] for g in selected}:
        return {"ok": False, "message": "来源结果已更新或范围为空，请刷新后重新保存"}
    async with db.execute("INSERT INTO asset_group_lists(name,mode,source_task_id) VALUES (?,?,?)",
                          (name, mode, task_id)) as cursor:
        list_id = cursor.lastrowid
    count = await replace_members(db, list_id, selected)
    await db.commit()
    return {"ok": True, "id": list_id, "total": count}

