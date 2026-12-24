from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from saas.models import Account, AccountJoinedGroup, TgResource

_TG_HOST_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/(.+)$",
    re.IGNORECASE,
)
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,64}$")


def normalize_tg_group_key(raw: str) -> str:
    """Return a canonical, collision-free deduplication key for any Telegram group/channel link.

    - `@AICommunity_models`, `https://t.me/aicommunity_models`, `t.me/aicommunity_models/`
      all normalize to `u:aicommunity_models`.
    - `https://t.me/+AbC123`, `+AbC123`, `https://t.me/joinchat/AbC123`
      all normalize to `invite:AbC123` (preserving invite-hash case).
    - `tg://chat/-100123456` normalizes to `chat:-100123456`.
    """
    s = str(raw or "").strip()
    if not s:
        return ""
    low = s.lower()
    if low.startswith("tg://chat/"):
        return "chat:" + s[10:].strip().strip("/")
    if low.startswith("tgid:"):
        return "chat:" + s[5:].strip()

    m = _TG_HOST_RE.match(s)
    if m:
        rest = m.group(1).strip().strip("/").split("?", 1)[0].split("#", 1)[0]
        if rest.startswith("+"):
            return "invite:" + rest[1:].strip()
        if rest.lower().startswith("joinchat/"):
            return "invite:" + rest[9:].strip().strip("/")
        first = rest.split("/", 1)[0].strip().lstrip("@")
        if first:
            return "u:" + first.lower()
        return ""

    if s.startswith("+"):
        return "invite:" + s[1:].strip()
    if s.startswith("@"):
        uname = s[1:].strip().split("/", 1)[0].split("?", 1)[0]
        return ("u:" + uname.lower()) if uname else ""
    if _USERNAME_RE.fullmatch(s):
        return "u:" + s.lower()
    return low


def canonicalize_tg_group_link(raw: str) -> str:
    """Return the unified display/storage form of a Telegram group/channel link.

    Public usernames -> `https://t.me/<username>` (matches Telegram web & desktop library)
    Private invites  -> `https://t.me/+<hash>`
    Numeric chat IDs -> `tg://chat/<id>`
    """
    s = str(raw or "").strip()
    if not s:
        return ""
    low = s.lower()
    if low.startswith("tg://chat/"):
        return "tg://chat/" + s[10:].strip().strip("/")
    if low.startswith("tgid:"):
        return "tg://chat/" + s[5:].strip()

    m = _TG_HOST_RE.match(s)
    if m:
        rest = m.group(1).strip().strip("/").split("?", 1)[0].split("#", 1)[0]
        if rest.startswith("+"):
            return f"https://t.me/+{(rest[1:].strip())}"
        if rest.lower().startswith("joinchat/"):
            return f"https://t.me/+{rest[9:].strip().strip('/')}"
        first = rest.split("/", 1)[0].strip().lstrip("@")
        if first:
            return f"https://t.me/{first}"
        return s

    if s.startswith("+"):
        return f"https://t.me/+{s[1:].strip()}"
    if s.startswith("@"):
        uname = s[1:].strip().split("/", 1)[0].split("?", 1)[0]
        return f"https://t.me/{uname}" if uname else s
    if _USERNAME_RE.fullmatch(s):
        return f"https://t.me/{s}"
    return s


def _has_blocking_policy(policies: list[dict[str, Any]] | None) -> str | None:
    for p in policies or []:
        if not isinstance(p, dict) or p.get("enabled") is False:
            continue
        rk = str(p.get("rule_key") or "")
        if rk == "group.read_only":
            return "禁言/仅浏览"
        if rk == "group.paid":
            return "禁言/受限"
    return None


def _merge_policies(groups: list[TgResource]) -> list[dict[str, Any]]:
    by_rule: dict[str, dict[str, Any]] = {}
    for g in groups:
        for p in g.manual_policies or []:
            if not isinstance(p, dict):
                continue
            rk = str(p.get("rule_key") or "").strip()
            if not rk:
                continue
            prev = by_rule.get(rk)
            if prev is None:
                by_rule[rk] = dict(p)
                continue
            # Prefer user manual rule over runtime_auto; otherwise prefer newer created_at
            prev_manual = str(prev.get("origin") or "manual") != "runtime_auto"
            cur_manual = str(p.get("origin") or "manual") != "runtime_auto"
            if cur_manual and not prev_manual:
                by_rule[rk] = dict(p)
            elif cur_manual == prev_manual and str(p.get("created_at") or "") > str(prev.get("created_at") or ""):
                by_rule[rk] = dict(p)
    return list(by_rule.values())


def _merge_tags(groups: list[TgResource]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for g in groups:
        for t in g.tags or []:
            s = str(t or "").strip()
            if not s:
                continue
            low = s.lower()
            if low not in seen:
                seen.add(low)
                out.append(s)
    return out


async def deduplicate_tenant_groups(db: AsyncSession, tenant_id: str) -> dict[str, int]:
    """Losslessly merge duplicate TgResource & AccountJoinedGroup rows caused by mixed link formats."""
    rows = (
        await db.scalars(
            select(TgResource)
            .where(TgResource.tenant_id == tenant_id)
            .order_by(TgResource.created_at.asc())
        )
    ).all()

    by_key: dict[str, list[TgResource]] = defaultdict(list)
    for r in rows:
        key = normalize_tg_group_key(r.link) or r.id
        by_key[key].append(r)

    merged_groups = 0
    removed_group_rows = 0
    canonicalized_links = 0

    for _key, dup_list in by_key.items():
        if len(dup_list) == 1:
            r = dup_list[0]
            canon_link = canonicalize_tg_group_link(r.link)
            if canon_link and canon_link != r.link:
                r.link = canon_link[:255]
                canonicalized_links += 1
            continue

        merged_groups += 1
        # Choose keeper: prefer row with https://t.me/ link and richest metadata (tags/policies), else earliest
        def _keep_rank(g: TgResource) -> tuple[int, int, int, int]:
            has_http = 1 if (g.link or "").lower().startswith("https://t.me/") else 0
            has_pol = len(g.manual_policies or [])
            has_tags = len(g.tags or [])
            has_note = 1 if (g.note or "").strip() else 0
            return (has_http, has_pol, has_tags, has_note)

        dup_list_sorted = sorted(dup_list, key=_keep_rank, reverse=True)
        keeper = dup_list_sorted[0]
        others = dup_list_sorted[1:]

        # Newest row (usually live dialog sync with fresher member_count / permission)
        by_newest = sorted(dup_list, key=lambda g: g.created_at or 0, reverse=True)
        newest = by_newest[0]

        merged_policies = _merge_policies(dup_list)
        merged_tags = _merge_tags(dup_list)

        # Canonical link
        canon_link = canonicalize_tg_group_link(keeper.link) or canonicalize_tg_group_link(newest.link) or keeper.link
        keeper.link = canon_link[:255]

        # Richest title (prefer non-link title from newest row)
        best_title = keeper.title
        for cand in by_newest:
            t = (cand.title or "").strip()
            if t and not t.startswith(("http://", "https://", "@", "tg://")):
                best_title = t
                break
        keeper.title = (best_title or keeper.link)[:190]

        # Max member count
        keeper.member_count = max(int(g.member_count or 0) for g in dup_list)

        # Kind: channel wins if explicitly detected as channel
        if any((g.kind or "") == "channel" for g in dup_list):
            keeper.kind = "channel"

        # Permission resolution:
        # 1) Explicit active blocking policy wins
        # 2) Otherwise trust the newest live-synced permission (`账号已加群` / newest non-pending)
        blocking_perm = _has_blocking_policy(merged_policies)
        if blocking_perm:
            keeper.permission = blocking_perm
        else:
            live_synced = [g for g in by_newest if (g.list_type or "") == "账号已加群" and (g.permission or "") not in ("", "待核验")]
            if live_synced:
                keeper.permission = live_synced[0].permission
            else:
                non_pending = [g for g in by_newest if (g.permission or "") not in ("", "待核验")]
                if non_pending:
                    keeper.permission = non_pending[0].permission

        keeper.tags = merged_tags
        keeper.manual_policies = merged_policies

        # Preserve non-empty language / note / ai_profile
        if not (keeper.language or "").strip():
            for g in dup_list:
                if (g.language or "").strip():
                    keeper.language = g.language
                    break
        notes = []
        for g in dup_list:
            n = (g.note or "").strip()
            if n and n not in notes:
                notes.append(n)
        if notes:
            keeper.note = " | ".join(notes)[:1000]
        if not keeper.ai_profile:
            for g in dup_list:
                if g.ai_profile:
                    keeper.ai_profile = dict(g.ai_profile)
                    break

        for o in others:
            await db.delete(o)
            removed_group_rows += 1

    # Also deduplicate AccountJoinedGroup per (account_id, canonical_key)
    ajg_rows = (
        await db.scalars(
            select(AccountJoinedGroup)
            .where(AccountJoinedGroup.tenant_id == tenant_id)
            .order_by(AccountJoinedGroup.synced_at.desc())
        )
    ).all()
    ajg_by_acc_key: dict[tuple[str, str], list[AccountJoinedGroup]] = defaultdict(list)
    for a in ajg_rows:
        ak = normalize_tg_group_key(a.link) or a.tg_chat_id or a.id
        ajg_by_acc_key[(a.account_id, ak)].append(a)

    removed_joined_rows = 0
    affected_accounts: set[str] = set()
    for (acc_id, _ak), items in ajg_by_acc_key.items():
        keeper = items[0]
        canon = canonicalize_tg_group_link(keeper.link)
        if canon and canon != keeper.link:
            keeper.link = canon[:250]
        if len(items) > 1:
            affected_accounts.add(acc_id)
            keeper.member_count = max(int(x.member_count or 0) for x in items)
            if not (keeper.tg_chat_id or "").strip():
                for x in items[1:]:
                    if (x.tg_chat_id or "").strip():
                        keeper.tg_chat_id = x.tg_chat_id
                        break
            for x in items[1:]:
                await db.delete(x)
                removed_joined_rows += 1

    await db.flush()

    # Refresh joined_group_count on affected accounts
    if affected_accounts:
        rem_rows = (
            await db.scalars(
                select(AccountJoinedGroup).where(
                    AccountJoinedGroup.tenant_id == tenant_id,
                    AccountJoinedGroup.account_id.in_(affected_accounts),
                )
            )
        ).all()
        counts: dict[str, int] = defaultdict(int)
        for r in rem_rows:
            counts[r.account_id] += 1
        accs = (
            await db.scalars(
                select(Account).where(Account.tenant_id == tenant_id, Account.id.in_(affected_accounts))
            )
        ).all()
        for acc in accs:
            acc.joined_group_count = counts.get(acc.id, 0)

    await db.commit()
    return {
        "merged_groups": merged_groups,
        "removed_group_rows": removed_group_rows,
        "canonicalized_links": canonicalized_links,
        "removed_joined_rows": removed_joined_rows,
    }
