"""
Non-destructive, strictly READ-ONLY desktop SQLite -> StarCore Cloud PostgreSQL importer.

Safety guarantee:
- Opens `backend/data/db.sqlite3` strictly in SQLite read-only mode (`?mode=ro`).
- Reads `backend/data/sessions/*.session` strictly read-only (`read_bytes()`) and encrypts
  every session with AES-256-GCM before storing in PostgreSQL `accounts.session_cipher`.
- NEVER writes, modifies, moves, or deletes any desktop file or desktop database record.
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.proxy_runtime import _node_key, supports_subscription_node
import saas.database as saas_db
from saas.models import (
    Account,
    AccountGroup,
    AccountJoinedGroup,
    AccountLease,
    ContactCustomer,
    Conversation,
    ConversationMessage,
    EventLog,
    KnowledgeBase,
    Plan,
    ProxyRuntimeState,
    ProxyServer,
    Subscription,
    Task,
    TaskOutboxEvent,
    TaskRunRecord,
    TenantMembership,
    TenantSetting,
    TgResource,
    TgResourceTag,
    UploadedFile,
    User,
    utcnow,
)
from saas.runtime.ai_engine import save_tenant_ai_config
from saas.runtime.proxy_engine import make_route_id
from saas.security import encrypt_secret_bytes

DATA_DIR = (BACKEND_DIR / "data").resolve()
SQLITE_PATH = DATA_DIR / "db.sqlite3"
SESSIONS_DIR = DATA_DIR / "sessions"


def _safe_json(raw: Any, default: Any) -> Any:
    if raw is None:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except Exception:
        return default


async def import_desktop_into_tenant(target_email: str, database_url: str) -> dict[str, Any]:
    if not SQLITE_PATH.is_file():
        raise FileNotFoundError(f"Desktop SQLite not found: {SQLITE_PATH}")

    saas_db.configure_database(database_url)
    await saas_db.init_schema()

    # Open desktop SQLite strictly READ-ONLY!
    con = sqlite3.connect(f"file:{SQLITE_PATH.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    try:
        async with saas_db.SessionLocal() as db:
            user = await db.scalar(select(User).where(User.email == target_email.strip().lower()))
            if user is None:
                raise RuntimeError(f"未在 PostgreSQL 中找到用户 {target_email}")
            membership = await db.scalar(select(TenantMembership).where(TenantMembership.user_id == user.id))
            if membership is None:
                raise RuntimeError(f"用户 {target_email} 没有关联工作空间")
            tenant_id = membership.tenant_id
            await saas_db.set_tenant_context(db, tenant_id)

            # 1. Clear old demo/placeholder business rows for this tenant
            for model in (
                ConversationMessage,
                Conversation,
                TaskRunRecord,
                TaskOutboxEvent,
                Task,
                AccountLease,
                AccountJoinedGroup,
                Account,
                AccountGroup,
                ProxyServer,
                ContactCustomer,
                TgResource,
                TgResourceTag,
                KnowledgeBase,
                UploadedFile,
                EventLog,
            ):
                await db.execute(delete(model).where(model.tenant_id == tenant_id))

            # 2. Ensure generous owner/team quota so all 362+ real accounts work cleanly
            team_plan = await db.get(Plan, "team")
            if team_plan is not None:
                team_plan.max_accounts = max(team_plan.max_accounts, 1000)
                team_plan.max_running_tasks = max(team_plan.max_running_tasks, 50)
            sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant_id))
            if sub is not None:
                sub.plan_code = "team"
                sub.status = "active"

            # 3. Copy settings (AI config + unified fixed reply)
            settings_map = {r["key"]: r["value"] for r in cur.execute("SELECT key, value FROM settings")}
            ai_key = str(settings_map.get("ai_api_key") or "").strip()
            ai_url = str(settings_map.get("ai_base_url") or "").strip()
            ai_model = str(settings_map.get("ai_model_name") or "").strip()
            ai_provider = str(settings_map.get("ai_provider") or "custom").strip() or "custom"
            if ai_url or ai_model or ai_key:
                await save_tenant_ai_config(
                    db,
                    tenant_id,
                    provider=ai_provider,
                    base_url=ai_url,
                    model=ai_model,
                    api_key=ai_key or None,
                    system_prompt="",
                )

            fixed_raw = _safe_json(settings_map.get("fixed_reply:all"), {})
            if isinstance(fixed_raw, dict):
                rec = await db.get(TenantSetting, (tenant_id, "fixed_reply_all"))
                val = {
                    "enabled": bool(fixed_raw.get("enabled", False)),
                    "text": str(fixed_raw.get("text") or ""),
                }
                if rec is None:
                    db.add(TenantSetting(tenant_id=tenant_id, key="fixed_reply_all", value=val))
                else:
                    rec.value = val

            # 4. Copy Proxy Subscriptions (2) + Manual Proxies (1) with Plan B route_id (ZERO per-node ports!)
            old_sub_to_new: dict[int, str] = {}
            old_proxy_to_new: dict[int, tuple[str, str]] = {}  # old proxy_servers.id -> (new ProxyServer.id, exact node_key)

            # Index desktop subscription proxy_servers rows by (sub_id, source_node_key) and (sub_id, old_port)
            desk_sub_rows = list(
                cur.execute(
                    "SELECT id, source_subscription_id, source_node_key, proxy_port, is_valid, last_test_result "
                    "FROM proxy_servers WHERE source_type='subscription'"
                )
            )
            desk_by_key: dict[tuple[int, str], sqlite3.Row] = {}
            desk_by_port: dict[tuple[int, int], sqlite3.Row] = {}
            sub_valid_map: dict[int, tuple[int, int]] = {}
            for dr in desk_sub_rows:
                if dr["source_subscription_id"] is None:
                    continue
                sid = int(dr["source_subscription_id"])
                tot, ok_c = sub_valid_map.get(sid, (0, 0))
                sub_valid_map[sid] = (tot + 1, ok_c + (1 if dr["is_valid"] else 0))
                if dr["source_node_key"]:
                    desk_by_key[(sid, str(dr["source_node_key"]))] = dr
                if dr["proxy_port"]:
                    desk_by_port[(sid, int(dr["proxy_port"]))] = dr

            imported_subs = 0
            imported_nodes_total = 0
            for r in cur.execute("SELECT * FROM proxy_subscriptions ORDER BY id"):
                sid = int(r["id"])
                p_id = str(uuid.uuid4())
                raw_nodes = _safe_json(r["nodes"], [])
                assigned: list[dict[str, Any]] = []
                for n in raw_nodes:
                    if not isinstance(n, dict) or not supports_subscription_node(n):
                        continue
                    nc = dict(n)
                    nk = _node_key(nc)
                    old_port = int(nc.get("assigned_port") or 0)
                    matched_dr = desk_by_key.get((sid, nk)) or (desk_by_port.get((sid, old_port)) if old_port else None)
                    nc["node_key"] = nk
                    nc["route_id"] = make_route_id(tenant_id, p_id, nk)
                    nc.pop("assigned_port", None)
                    nc["ok"] = bool(matched_dr["is_valid"]) if matched_dr is not None else True
                    nc["latency_ms"] = int(n.get("latency_ms") or 0)
                    if matched_dr is not None:
                        old_proxy_to_new[int(matched_dr["id"])] = (p_id, nk)
                    assigned.append(nc)

                tot, ok_cnt = sub_valid_map.get(sid, (len(assigned), len(assigned)))
                db.add(
                    ProxyServer(
                        id=p_id,
                        tenant_id=tenant_id,
                        name=str(r["name"] or f"订阅 #{sid}")[:150],
                        short_name=str(r["name"] or f"Sub-{sid}")[:30],
                        proxy_type="订阅",
                        endpoint=str(r["subscription_url"] or "")[:500],
                        nodes_total=max(1, len(assigned)),
                        nodes_online=sum(1 for x in assigned if x.get("ok")),
                        latency_ms=0,
                        is_valid=len(assigned) > 0,
                        enabled=bool(r["enabled"]),
                        last_test_result=f"已从桌面端导入 {len(assigned)} 个真实节点（原有效 {ok_cnt}/{tot}，单端口按需热路由 · 0 端口占用）"
                        if assigned
                        else "已导入订阅链接，点击「刷新」拉取节点",
                        subscription_nodes=assigned,
                        last_tested_at=utcnow(),
                    )
                )
                old_sub_to_new[sid] = p_id
                imported_subs += 1
                imported_nodes_total += len(assigned)

            imported_manual_proxies = 0
            for r in cur.execute("SELECT * FROM proxy_servers ORDER BY id"):
                if r["source_type"] == "subscription" and r["source_subscription_id"] is not None:
                    if int(r["id"]) not in old_proxy_to_new:
                        mapped_sub = old_sub_to_new.get(int(r["source_subscription_id"]))
                        if mapped_sub:
                            old_proxy_to_new[int(r["id"])] = (mapped_sub, str(r["source_node_key"] or ""))
                    continue
                p_id = str(uuid.uuid4())
                pwd_raw = str(r["password"] or "")
                db.add(
                    ProxyServer(
                        id=p_id,
                        tenant_id=tenant_id,
                        name=str(r["name"] or f"{r['proxy_host']}:{r['proxy_port']}")[:150],
                        short_name=str(r["name"] or f"{r['proxy_host']}")[:30],
                        proxy_type=str(r["proxy_type"] or "SOCKS5").upper(),
                        endpoint=f"{r['proxy_host']}:{r['proxy_port']}",
                        username=str(r["username"] or ""),
                        password_cipher=encrypt_secret_bytes(pwd_raw.encode("utf-8")) if pwd_raw else None,
                        nodes_total=1,
                        nodes_online=1 if r["is_valid"] else 0,
                        latency_ms=0,
                        is_valid=bool(r["is_valid"]),
                        enabled=bool(r["enabled"]),
                        last_test_result=str(r["last_test_result"] or "从桌面端导入")[:300],
                        last_tested_at=utcnow(),
                    )
                )
                old_proxy_to_new[int(r["id"])] = (p_id, "")
                imported_manual_proxies += 1

            await db.flush()

            # 5. Copy Account Groups (7)
            old_grp_to_new: dict[int, str] = {}
            old_grp_name: dict[int, str] = {}
            for r in cur.execute("SELECT * FROM account_groups ORDER BY id"):
                gid = str(uuid.uuid4())
                def_pair = old_proxy_to_new.get(int(r["default_proxy_id"])) if r["default_proxy_id"] else None
                db.add(
                    AccountGroup(
                        id=gid,
                        tenant_id=tenant_id,
                        name=str(r["name"] or f"分组 #{r['id']}")[:115],
                        default_proxy_id=def_pair[0] if def_pair else None,
                    )
                )
                old_grp_to_new[int(r["id"])] = gid
                old_grp_name[int(r["id"])] = str(r["name"] or "默认分组")
            await db.flush()

            # 6. Copy ALL Accounts (362) + exact per-node proxy binding + encrypt .session strictly read-only
            api_profiles = {
                int(r["id"]): (int(r["api_id"] or 2040), str(r["api_hash"] or ""))
                for r in cur.execute("SELECT id, api_id, api_hash FROM api_profiles")
            }

            # Load per-account AI personas from desktop SQLite (31 personas)
            persona_by_old_acc: dict[int, dict[str, Any]] = {}
            for pr in cur.execute("SELECT * FROM account_ai_personas"):
                pd = dict(pr)
                old_aid = int(pd.pop("account_id"))
                pd.pop("created_at", None)
                pd.pop("updated_at", None)
                persona_by_old_acc[old_aid] = {k: v for k, v in pd.items() if v not in (None, "")}

            imported_accounts = 0
            sessions_encrypted = 0
            exact_node_bindings = 0
            old_acc_to_new: dict[int, str] = {}
            for r in cur.execute("SELECT * FROM accounts ORDER BY id"):
                phone = str(r["phone"] or "").strip()
                disp = str(r["display_name"] or phone or f"TG-{r['id']}")[:115]
                gid = old_grp_to_new.get(int(r["group_id"])) if r["group_id"] else None
                gname = str(r["group_name"] or (old_grp_name.get(int(r["group_id"])) if r["group_id"] else "") or "默认分组")[:115]
                px_pair = old_proxy_to_new.get(int(r["proxy_id"])) if r["proxy_id"] else None
                px_id = px_pair[0] if px_pair else None
                px_node_key = px_pair[1] if px_pair else ""
                if px_node_key:
                    exact_node_bindings += 1

                # Resolve API ID & Hash
                api_id = 2040
                api_hash = "b18441a1ff607e10a989891a5462e627"
                if r["detected_api_id"] and str(r["detected_api_id"]).isdigit() and r["detected_api_hash"]:
                    api_id = int(r["detected_api_id"])
                    api_hash = str(r["detected_api_hash"])
                elif r["api_profile_id"] and int(r["api_profile_id"]) in api_profiles:
                    api_id, prof_hash = api_profiles[int(r["api_profile_id"])]
                    if prof_hash:
                        api_hash = prof_hash

                # Read .session strictly read-only & AES-256 encrypt into PG
                sess_cipher: bytes | None = None
                sess_format = "sqlite_file"
                sess_path_str = str(r["session_path"] or "").strip()
                if sess_path_str:
                    cand = Path(sess_path_str)
                    if not cand.is_absolute():
                        cand = (SESSIONS_DIR / sess_path_str).resolve()
                    if not cand.is_file():
                        cand = (SESSIONS_DIR / Path(sess_path_str).name).resolve()
                    if cand.is_file():
                        sess_cipher = encrypt_secret_bytes(cand.read_bytes())
                        sessions_encrypted += 1

                new_acc_id = str(uuid.uuid4())
                old_acc_to_new[int(r["id"])] = new_acc_id
                notif_val = r["message_notifications_enabled"]
                db.add(
                    Account(
                        id=new_acc_id,
                        tenant_id=tenant_id,
                        group_id=gid,
                        proxy_id=px_id,
                        proxy_node_key=px_node_key[:250],
                        phone=phone[:45],
                        display_name=disp,
                        handle=f"@{phone.lstrip('+')}" if phone else f"@tg_{r['id']}",
                        group_name=gname,
                        status="offline",
                        joined_group_count=int(r["joined_group_count"] or 0),
                        message_notifications_enabled=bool(notif_val) if notif_val is not None else True,
                        ai_persona=persona_by_old_acc.get(int(r["id"]), {}),
                        api_id=api_id,
                        api_hash=api_hash[:120],
                        session_format=sess_format,
                        session_cipher=sess_cipher,
                        session_source="desktop_import",
                    )
                )
                imported_accounts += 1
            await db.flush()

            # 6b. Copy ALL per-account joined group assets (4,747 rows)
            jg_batch: list[dict[str, Any]] = []
            imported_joined_groups = 0
            for r in cur.execute("SELECT * FROM account_joined_groups ORDER BY id"):
                mapped_aid = old_acc_to_new.get(int(r["account_id"])) if r["account_id"] else None
                if not mapped_aid:
                    continue
                jg_batch.append(
                    {
                        "id": str(uuid.uuid4()),
                        "tenant_id": tenant_id,
                        "account_id": mapped_aid,
                        "tg_chat_id": str(r["tg_chat_id"] or "")[:60],
                        "title": str(r["title"] or r["link"] or "未命名群")[:190],
                        "link": str(r["link"] or "")[:250],
                        "member_count": int(r["member_count"] or 0),
                        "permission": "禁言/受限" if r["send_restricted_until"] else "可发言",
                        "synced_at": utcnow(),
                    }
                )
                imported_joined_groups += 1
                if len(jg_batch) >= 1000:
                    await db.execute(AccountJoinedGroup.__table__.insert(), jg_batch)
                    jg_batch.clear()
            if jg_batch:
                await db.execute(AccountJoinedGroup.__table__.insert(), jg_batch)
                jg_batch.clear()

            # 7. Copy Knowledge Bases (2)
            imported_kbs = 0
            for r in cur.execute("SELECT * FROM ai_knowledge_bases ORDER BY id"):
                content = str(r["content"] or "")
                lines = [ln for ln in content.splitlines() if ln.strip()]
                db.add(
                    KnowledgeBase(
                        tenant_id=tenant_id,
                        name=str(r["name"] or f"知识库 #{r['id']}")[:170],
                        content_text=content,
                        items_count=max(1, len(lines)),
                        is_default=bool(r["is_default"]),
                        model_label=(ai_model or "Custom LLM")[:75],
                    )
                )
                imported_kbs += 1

            # 8. Copy Tasks (2)
            imported_tasks = 0
            continuous_kinds = {"monitor", "group_engagement", "account_nurture"}
            for r in cur.execute("SELECT * FROM tasks ORDER BY id"):
                kind = str(r["category"] or r["behavior_mode"] or "monitor")
                targets = _safe_json(r["group_links"], [])
                if not isinstance(targets, list):
                    targets = []
                kws = [k.strip() for k in str(r["keywords"] or "").replace("，", ",").split(",") if k.strip()]
                g_ids = _safe_json(r["account_group_ids"], [])
                grp_label = old_grp_name.get(int(g_ids[0]), "默认分组") if isinstance(g_ids, list) and g_ids and str(g_ids[0]).isdigit() else "默认分组"
                is_cont = kind in continuous_kinds
                db.add(
                    Task(
                        tenant_id=tenant_id,
                        kind=kind[:45],
                        name=str(r["name"] or f"任务 #{r['id']}")[:190],
                        status="paused" if r["status"] in {"stopped", "paused"} else "draft",
                        group_name=grp_label[:115],
                        continuous=is_cont,
                        config={"targets": [str(t) for t in targets], "keywords": kws, "message": str(r["description"] or "")},
                        metrics=(
                            {"covered_groups": len(targets), "active_hours": "已导入", "hits": int(r["hit_count"] or 0)}
                            if is_cont
                            else {"done": 0, "total": len(targets), "failed": 0}
                        ),
                    )
                )
                imported_tasks += 1

            # 9. Import ALL desktop tag definitions + tag links + 50 manual restriction policies + 8,050 tg_resources
            cat_by_id: dict[int, str] = {}
            imported_group_tags = 0
            for r in cur.execute(
                "SELECT id, name, color, sort_order, note, is_system FROM tg_resource_categories ORDER BY sort_order, id"
            ):
                tname = str(r["name"] or "").strip()[:80]
                if not tname:
                    continue
                cat_by_id[int(r["id"])] = tname
                db.add(
                    TgResourceTag(
                        tenant_id=tenant_id,
                        name=tname,
                        color=str(r["color"] or "#0F6CBD")[:24],
                        sort_order=int(r["sort_order"] or 0),
                        is_system=bool(r["is_system"]),
                        note=str(r["note"] or "")[:300],
                    )
                )
                imported_group_tags += 1

            tag_links_by_res: dict[int, list[str]] = {}
            for r in cur.execute("SELECT resource_id, tag_id FROM tg_resource_tag_links"):
                tname = cat_by_id.get(int(r["tag_id"]))
                if tname:
                    tag_links_by_res.setdefault(int(r["resource_id"]), []).append(tname)

            policies_by_res: dict[int, list[dict[str, Any]]] = {}
            imported_policies = 0
            for r in cur.execute("SELECT * FROM tg_resource_manual_policies ORDER BY id"):
                rid = int(r["resource_id"])
                params_obj = _safe_json(r["params_json"], {})
                if not isinstance(params_obj, dict):
                    params_obj = {}
                policies_by_res.setdefault(rid, []).append(
                    {
                        "id": f"desktop-{r['id']}",
                        "rule_key": str(r["rule_key"] or "other"),
                        "action": str(r["action"] or "warn"),
                        "params": params_obj,
                        "note": str(r["note"] or "")[:400],
                        "expires_at": str(r["expires_at"]) if r["expires_at"] else None,
                        "origin": str(r["origin"] or "manual")[:24],
                        "enabled": bool(r["enabled"]) if r["enabled"] is not None else True,
                        "created_at": str(r["created_at"] or utcnow().isoformat()),
                    }
                )
                imported_policies += 1

            res_batch: list[dict[str, Any]] = []
            imported_groups = 0
            for r in cur.execute("SELECT * FROM tg_resources ORDER BY id"):
                link = str(r["display_link"] or r["link"] or "").strip()
                if not link:
                    continue
                can_send = r["can_send_messages"]
                perm = "可发言" if can_send == 1 else ("禁言/受限" if can_send == 0 else "待核验")
                old_rid = int(r["id"])
                tags_raw = _safe_json(r["tags"], [])
                merged_tags: list[str] = []
                for cand in (
                    tag_links_by_res.get(old_rid, [])
                    + ([cat_by_id[int(r["category_id"])]] if r["category_id"] and int(r["category_id"]) in cat_by_id else [])
                    + ([str(t) for t in tags_raw] if isinstance(tags_raw, list) else [])
                ):
                    c = str(cand or "").strip()[:80]
                    if c and c not in merged_tags:
                        merged_tags.append(c)

                prof: dict[str, Any] = {}
                if r["profile_summary"] or r["profile_style"] or r["ai_suggested_category_name"]:
                    prof = {
                        "style": str(r["profile_style"] or ""),
                        "tone": str(r["profile_tone"] or ""),
                        "topics": _safe_json(r["profile_topics"], []),
                        "ad_tolerance": str(r["profile_ad_tolerance"] or ""),
                        "activity_level": str(r["profile_activity_level"] or ""),
                        "summary": str(r["profile_summary"] or ""),
                        "suggested_tag": str(r["ai_suggested_category_name"] or ""),
                        "reason": str(r["ai_classification_reason"] or ""),
                        "analyzed_at": str(r["profile_analyzed_at"] or r["ai_classified_at"] or ""),
                    }

                kind_val = str(r["kind"] or "group").strip().lower()
                if kind_val not in {"group", "channel", "other"}:
                    kind_val = "group"

                res_batch.append(
                    {
                        "id": str(uuid.uuid4()),
                        "tenant_id": tenant_id,
                        "title": str(r["title"] or r["username"] or link)[:190],
                        "link": link[:250],
                        "kind": kind_val,
                        "language": str(r["language"] or "")[:32],
                        "member_count": int(r["member_count"] or 0),
                        "permission": perm[:30],
                        "list_type": str(r["source"] or "桌面端群库")[:45],
                        "note": str(r["note"] or "")[:1000],
                        "tags": merged_tags,
                        "manual_policies": policies_by_res.get(old_rid, []),
                        "ai_profile": prof,
                        "created_at": utcnow(),
                    }
                )
                imported_groups += 1
                if len(res_batch) >= 1000:
                    await db.execute(TgResource.__table__.insert(), res_batch)
                    res_batch.clear()
            if res_batch:
                await db.execute(TgResource.__table__.insert(), res_batch)
                res_batch.clear()

            # 10. Batch-copy ALL customers (85) + ALL contacts (30,215) with full desktop metadata
            crm_batch, imported_customers, imported_contacts = _build_desktop_crm_rows(cur, tenant_id)
            for idx in range(0, len(crm_batch), 1500):
                await db.execute(ContactCustomer.__table__.insert(), crm_batch[idx : idx + 1500])
            crm_batch.clear()

            # 11. Reset ProxyRuntimeState ready to start native sing-box
            rt = await db.get(ProxyRuntimeState, tenant_id)
            if rt is None:
                db.add(ProxyRuntimeState(tenant_id=tenant_id, status="running", engine="sing-box-cloud", pid=0))
            else:
                rt.status = "running"
                rt.pid = 0
                rt.error_message = ""

            db.add(
                EventLog(
                    tenant_id=tenant_id,
                    level="info",
                    event_type="DESKTOP_DATA_IMPORTED",
                    message=(
                        f"已从原桌面端只读导入全部业务数据：{imported_accounts} 个账号（{sessions_encrypted} 份加密 Session）、"
                        f"{imported_subs} 个订阅（{imported_nodes_total} 节点）+ {imported_manual_proxies} 手动代理、"
                        f"{imported_groups} 群资源、{imported_customers} 客户 + {imported_contacts} 联系人、"
                        f"{imported_kbs} 知识库、{imported_tasks} 任务及 AI/固定回复配置"
                    ),
                )
            )
            await db.commit()

            return {
                "ok": True,
                "tenant_id": tenant_id,
                "email": target_email,
                "account_groups": len(old_grp_to_new),
                "accounts": imported_accounts,
                "sessions_encrypted": sessions_encrypted,
                "exact_node_bindings": exact_node_bindings,
                "personas_imported": len(persona_by_old_acc),
                "account_joined_groups": imported_joined_groups,
                "proxy_subscriptions": imported_subs,
                "subscription_nodes": imported_nodes_total,
                "manual_proxies": imported_manual_proxies,
                "groups": imported_groups,
                "group_tags": imported_group_tags,
                "group_policies": imported_policies,
                "customers": imported_customers,
                "contacts": imported_contacts,
                "knowledge_bases": imported_kbs,
                "tasks": imported_tasks,
                "ai_configured": bool(ai_key and ai_url),
                "fixed_reply_copied": bool(fixed_raw),
            }
    finally:
        con.close()


async def sync_desktop_groups_metadata_into_tenant(target_email: str, database_url: str) -> dict[str, Any]:
    """
    Non-destructive backfill: ONLY syncs TgResourceTag catalog + TgResource tags / manual_policies / kind / language / note
    from read-only desktop SQLite into an existing PostgreSQL tenant, leaving accounts, proxies, speed tests & tasks untouched.
    """
    if not SQLITE_PATH.is_file():
        raise FileNotFoundError(f"Desktop SQLite not found: {SQLITE_PATH}")

    saas_db.configure_database(database_url)
    await saas_db.init_schema()

    con = sqlite3.connect(f"file:{SQLITE_PATH.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    try:
        async with saas_db.SessionLocal() as db:
            user = await db.scalar(select(User).where(User.email == target_email.strip().lower()))
            if user is None:
                raise RuntimeError(f"未在 PostgreSQL 中找到用户 {target_email}")
            membership = await db.scalar(select(TenantMembership).where(TenantMembership.user_id == user.id))
            if membership is None:
                raise RuntimeError(f"用户 {target_email} 没有关联工作空间")
            tenant_id = membership.tenant_id
            await saas_db.set_tenant_context(db, tenant_id)

            # 1. Sync tag catalog (insert missing, update metadata)
            existing_tags = {
                t.name: t
                for t in (await db.scalars(select(TgResourceTag).where(TgResourceTag.tenant_id == tenant_id))).all()
            }
            cat_by_id: dict[int, str] = {}
            tags_synced = 0
            for r in cur.execute(
                "SELECT id, name, color, sort_order, note, is_system FROM tg_resource_categories ORDER BY sort_order, id"
            ):
                tname = str(r["name"] or "").strip()[:80]
                if not tname:
                    continue
                cat_by_id[int(r["id"])] = tname
                ex = existing_tags.get(tname)
                if ex is None:
                    db.add(
                        TgResourceTag(
                            tenant_id=tenant_id,
                            name=tname,
                            color=str(r["color"] or "#0F6CBD")[:24],
                            sort_order=int(r["sort_order"] or 0),
                            is_system=bool(r["is_system"]),
                            note=str(r["note"] or "")[:300],
                        )
                    )
                else:
                    ex.color = str(r["color"] or ex.color)[:24]
                    ex.sort_order = int(r["sort_order"] or 0)
                    ex.is_system = bool(r["is_system"])
                tags_synced += 1

            # 2. Load desktop tag links & manual policies keyed by normalized link
            tag_links_by_res: dict[int, list[str]] = {}
            for r in cur.execute("SELECT resource_id, tag_id FROM tg_resource_tag_links"):
                tname = cat_by_id.get(int(r["tag_id"]))
                if tname:
                    tag_links_by_res.setdefault(int(r["resource_id"]), []).append(tname)

            policies_by_res: dict[int, list[dict[str, Any]]] = {}
            for r in cur.execute("SELECT * FROM tg_resource_manual_policies ORDER BY id"):
                rid = int(r["resource_id"])
                params_obj = _safe_json(r["params_json"], {})
                if not isinstance(params_obj, dict):
                    params_obj = {}
                policies_by_res.setdefault(rid, []).append(
                    {
                        "id": f"desktop-{r['id']}",
                        "rule_key": str(r["rule_key"] or "other"),
                        "action": str(r["action"] or "warn"),
                        "params": params_obj,
                        "note": str(r["note"] or "")[:400],
                        "expires_at": str(r["expires_at"]) if r["expires_at"] else None,
                        "origin": str(r["origin"] or "manual")[:24],
                        "enabled": bool(r["enabled"]) if r["enabled"] is not None else True,
                        "created_at": str(r["created_at"] or utcnow().isoformat()),
                    }
                )

            desktop_by_link: dict[str, dict[str, Any]] = {}
            for r in cur.execute("SELECT * FROM tg_resources ORDER BY id"):
                link = str(r["display_link"] or r["link"] or "").strip()
                if not link:
                    continue
                old_rid = int(r["id"])
                tags_raw = _safe_json(r["tags"], [])
                merged_tags: list[str] = []
                for cand in (
                    tag_links_by_res.get(old_rid, [])
                    + ([cat_by_id[int(r["category_id"])]] if r["category_id"] and int(r["category_id"]) in cat_by_id else [])
                    + ([str(t) for t in tags_raw] if isinstance(tags_raw, list) else [])
                ):
                    c = str(cand or "").strip()[:80]
                    if c and c not in merged_tags:
                        merged_tags.append(c)

                kind_val = str(r["kind"] or "group").strip().lower()
                if kind_val not in {"group", "channel", "other"}:
                    kind_val = "group"

                desktop_by_link[link.lower()] = {
                    "kind": kind_val,
                    "language": str(r["language"] or "")[:32],
                    "note": str(r["note"] or "")[:1000],
                    "tags": merged_tags,
                    "manual_policies": policies_by_res.get(old_rid, []),
                }

            pg_rows = (await db.scalars(select(TgResource).where(TgResource.tenant_id == tenant_id))).all()
            updated_rows = 0
            tagged_rows = 0
            policy_rows = 0
            for g in pg_rows:
                meta = desktop_by_link.get((g.link or "").strip().lower())
                if not meta:
                    continue
                g.kind = meta["kind"]
                g.language = meta["language"]
                if meta["note"] and not g.note:
                    g.note = meta["note"]
                # Merge existing PG tags with desktop tags
                merged = list(g.tags or [])
                for tn in meta["tags"]:
                    if tn not in merged:
                        merged.append(tn)
                g.tags = merged
                if merged:
                    tagged_rows += 1
                # Merge policies by id
                existing_pols = [p for p in (g.manual_policies or []) if isinstance(p, dict)]
                ex_ids = {str(p.get("id") or "") for p in existing_pols}
                for p in meta["manual_policies"]:
                    if p["id"] not in ex_ids:
                        existing_pols.append(p)
                g.manual_policies = existing_pols
                if existing_pols:
                    policy_rows += 1
                updated_rows += 1

            await db.commit()
            return {
                "ok": True,
                "mode": "sync-groups-only",
                "tags_synced": tags_synced,
                "groups_matched": updated_rows,
                "groups_with_tags": tagged_rows,
                "groups_with_policies": policy_rows,
            }
    finally:
        con.close()


def _opt_tri_bool(val: Any) -> bool | None:
    if val is None or val == "":
        return None
    try:
        return bool(int(val))
    except Exception:
        return None


def _build_desktop_crm_rows(cur: sqlite3.Cursor, tenant_id: str) -> tuple[list[dict[str, Any]], int, int]:
    now = utcnow()
    rows: list[dict[str, Any]] = []
    imported_customers = 0
    for r in cur.execute("SELECT * FROM customers ORDER BY id"):
        uname = str(r["username"] or "").strip()
        uid_str = str(r["telegram_user_id"] or "").strip()
        handle = f"@{uname}" if uname else (f"id:{uid_str}" if uid_str else "-")
        tags_raw = _safe_json(r["tags"], [])
        tags = [str(t).strip()[:80] for t in tags_raw if str(t).strip()] if isinstance(tags_raw, list) else []
        hits_raw = _safe_json(r["hit_records"], [])
        hits = hits_raw if isinstance(hits_raw, list) else []
        lang = str(r["language_code"] or "").strip()
        if lang.lower() == "none":
            lang = ""
        rows.append(
            {
                "id": str(uuid.uuid4()),
                "tenant_id": tenant_id,
                "name": str(r["display_name"] or uname or f"客户_{r['id']}")[:115],
                "handle": handle[:75],
                "telegram_user_id": uid_str[:60],
                "phone": str(r["phone"] or "")[:45],
                "language_code": lang[:30],
                "bio": str(r["bio"] or "")[:500],
                "kind": "customer",
                "stage": str(r["status"] or "new")[:45],
                "source": str(r["source"] or "manual")[:115],
                "account_handle": "",
                "tags": tags,
                "hit_count": len(hits),
                "hit_records": hits[:50],
                "groups_seen": [],
                "can_message": _opt_tri_bool(r["can_message"]),
                "can_message_reason": str(r["can_message_reason"] or "")[:400],
                "can_invite": _opt_tri_bool(r["can_invite"]),
                "can_invite_reason": str(r["can_invite_reason"] or "")[:400],
                "is_premium": False,
                "last_seen_at": str(r["updated_at"] or r["created_at"] or "")[:60],
                "notes": str(r["notes"] or "")[:1500],
                "created_at": now,
                "updated_at": now,
            }
        )
        imported_customers += 1

    imported_contacts = 0
    for r in cur.execute("SELECT * FROM contacts ORDER BY id"):
        uname = str(r["username"] or "").strip()
        uid_str = str(r["telegram_user_id"] or "").strip()
        handle = f"@{uname}" if uname else (f"id:{uid_str}" if uid_str else "-")
        tags_raw = _safe_json(r["tags"], [])
        tags = [str(t).strip()[:80] for t in tags_raw if str(t).strip()] if isinstance(tags_raw, list) else []
        groups_raw = _safe_json(r["groups_seen"], [])
        groups_seen = groups_raw[:25] if isinstance(groups_raw, list) else []
        sampled_raw = _safe_json(r["sampled_messages"], [])
        sampled_msgs = sampled_raw[:20] if isinstance(sampled_raw, list) else []
        lang = str(r["language_code"] or "").strip()
        if lang.lower() == "none":
            lang = ""
        rows.append(
            {
                "id": str(uuid.uuid4()),
                "tenant_id": tenant_id,
                "name": str(r["display_name"] or uname or f"联系人_{r['id']}")[:115],
                "handle": handle[:75],
                "telegram_user_id": uid_str[:60],
                "phone": "",
                "language_code": lang[:30],
                "bio": str(r["bio"] or "")[:500],
                "kind": "contact",
                "stage": str(r["status"] or "active")[:45],
                "source": "桌面活跃采集池",
                "account_handle": "",
                "tags": tags,
                "hit_count": int(r["message_count"] or 0),
                "hit_records": sampled_msgs,
                "groups_seen": groups_seen,
                "can_message": _opt_tri_bool(r["can_message"]),
                "can_message_reason": str(r["can_message_reason"] or "")[:400],
                "can_invite": _opt_tri_bool(r["can_invite"]),
                "can_invite_reason": str(r["can_invite_reason"] or "")[:400],
                "is_premium": bool(r["is_premium"]),
                "last_seen_at": str(r["last_seen_at"] or r["updated_at"] or "")[:60],
                "notes": str(r["notes"] or "")[:1500],
                "created_at": now,
                "updated_at": now,
            }
        )
        imported_contacts += 1
    return rows, imported_customers, imported_contacts


async def sync_desktop_crm_metadata_into_tenant(target_email: str, database_url: str) -> dict[str, Any]:
    """
    Non-destructive CRM backfill: ONLY refreshes contact_customers from read-only desktop SQLite
    (preserving accounts, proxies, speed tests, tasks & groups untouched).
    """
    if not SQLITE_PATH.is_file():
        raise FileNotFoundError(f"Desktop SQLite not found: {SQLITE_PATH}")

    saas_db.configure_database(database_url)
    await saas_db.init_schema()

    con = sqlite3.connect(f"file:{SQLITE_PATH.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    try:
        async with saas_db.SessionLocal() as db:
            user = await db.scalar(select(User).where(User.email == target_email.strip().lower()))
            if user is None:
                raise RuntimeError(f"未在 PostgreSQL 中找到用户 {target_email}")
            membership = await db.scalar(select(TenantMembership).where(TenantMembership.user_id == user.id))
            if membership is None:
                raise RuntimeError(f"用户 {target_email} 没有关联工作空间")
            tenant_id = membership.tenant_id
            await saas_db.set_tenant_context(db, tenant_id)

            await db.execute(delete(ContactCustomer).where(ContactCustomer.tenant_id == tenant_id))
            crm_rows, imported_customers, imported_contacts = _build_desktop_crm_rows(cur, tenant_id)
            for idx in range(0, len(crm_rows), 1500):
                await db.execute(ContactCustomer.__table__.insert(), crm_rows[idx : idx + 1500])
            await db.commit()

            with_tags = sum(1 for r in crm_rows if r["tags"])
            with_hits = sum(1 for r in crm_rows if r["hit_count"] > 0)
            msg_blocked = sum(1 for r in crm_rows if r["can_message"] is False)
            inv_blocked = sum(1 for r in crm_rows if r["can_invite"] is False)
            return {
                "ok": True,
                "mode": "sync-crm-only",
                "customers": imported_customers,
                "contacts": imported_contacts,
                "with_tags": with_tags,
                "with_hits": with_hits,
                "can_message_blocked": msg_blocked,
                "can_invite_blocked": inv_blocked,
            }
    finally:
        con.close()


if __name__ == "__main__":
    args = sys.argv[1:]
    sync_groups = "--sync-groups-only" in args
    sync_crm = "--sync-crm-only" in args
    pos = [a for a in args if not a.startswith("--")]
    email_arg = pos[0] if pos else "freedom2130@gmail.com"
    db_arg = os.environ.get("SAAS_DATABASE_URL") or "postgresql+asyncpg://postgres@127.0.0.1:5439/postgres"
    if sync_groups:
        res = asyncio.run(sync_desktop_groups_metadata_into_tenant(email_arg, db_arg))
    elif sync_crm:
        res = asyncio.run(sync_desktop_crm_metadata_into_tenant(email_arg, db_arg))
    else:
        res = asyncio.run(import_desktop_into_tenant(email_arg, db_arg))
    print(json.dumps(res, ensure_ascii=False, indent=2))
