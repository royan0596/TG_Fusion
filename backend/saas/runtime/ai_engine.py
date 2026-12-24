from __future__ import annotations

import base64
import json
from typing import Any

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from saas.deps import compute_effective_quotas
from saas.models import (
    KnowledgeBase,
    Plan,
    PlatformSetting,
    Subscription,
    Tenant,
    TenantSetting,
    utcnow,
)
from saas.security import decrypt_secret_bytes, encrypt_secret_bytes

PROVIDER_DEFAULTS: dict[str, tuple[str, str]] = {
    "openai": ("https://api.openai.com/v1", "gpt-4.1-mini"),
    "deepseek": ("https://api.deepseek.com/v1", "deepseek-chat"),
    "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4.1-mini"),
    "kimi": ("https://api.moonshot.cn/v1", "moonshot-v1-8k"),
    "qwen": ("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    "doubao": ("https://ark.cn-beijing.volces.com/api/v3", "doubao-1-5-lite-32k-250115"),
    "zhipu": ("https://open.bigmodel.cn/api/paas/v4", "glm-4-flash"),
    "custom": ("", ""),
}

DEFAULT_SYSTEM_PROMPT = "你是专业、自然的跨境/社群业务顾问，请结合知识库简洁准确地回复客户问题，避免生硬推销。"
SYSTEM_AI_SETTING_KEY = "system_ai_config"


def current_ai_month() -> str:
    return utcnow().strftime("%Y-%m")


def effective_sub_ai_tokens_used(sub: Subscription | None) -> int:
    """Return effective current-month AI token usage (resets virtually on a new calendar month)."""
    if sub is None:
        return 0
    cur_m = current_ai_month()
    stored_m = str(getattr(sub, "ai_tokens_month", "") or "").strip()
    if stored_m and stored_m != cur_m:
        return 0
    return max(0, int(sub.ai_tokens_used or 0))


def _decrypt_b64_key(cipher_b64: str) -> str:
    if not cipher_b64:
        return ""
    try:
        return decrypt_secret_bytes(base64.b64decode(cipher_b64)).decode("utf-8")
    except Exception:
        return ""


def _encrypt_b64_key(raw_key: str) -> tuple[str, str]:
    clean = raw_key.strip()
    cipher_b64 = base64.b64encode(encrypt_secret_bytes(clean.encode("utf-8"))).decode("ascii")
    tail = clean[-4:] if len(clean) >= 4 else "****"
    return cipher_b64, tail


def _clean_allowed_plans(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        code = str(item or "").strip().lower()
        if code and code not in out:
            out.append(code)
    return out


async def load_system_ai_config(db: AsyncSession, include_secret: bool = False) -> dict[str, Any]:
    rec = await db.get(PlatformSetting, SYSTEM_AI_SETTING_KEY)
    raw = dict(rec.value) if rec and isinstance(rec.value, dict) else {}
    provider = str(raw.get("provider") or "deepseek").strip() or "deepseek"
    def_url, def_model = PROVIDER_DEFAULTS.get(provider, ("", ""))
    base_url = str(raw.get("base_url") or def_url).strip()
    model = str(raw.get("model") or def_model).strip()
    display_name = str(raw.get("display_name") or "星核云内置 AI").strip() or "星核云内置 AI"
    enabled = bool(raw.get("enabled", False))
    allowed_plans = _clean_allowed_plans(raw.get("allowed_plans"))
    cipher_b64 = str(raw.get("api_key_cipher") or "")
    has_key = bool(cipher_b64)
    configured = bool(base_url and model and has_key)

    result: dict[str, Any] = {
        "enabled": enabled,
        "configured": configured,
        "display_name": display_name,
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "allowed_plans": allowed_plans,
        "has_api_key": has_key,
        "api_key_masked": ("sk-••••" + str(raw.get("key_tail") or "")) if has_key else "",
    }
    if include_secret:
        result["api_key"] = _decrypt_b64_key(cipher_b64) if has_key else ""
    return result


async def save_system_ai_config(
    db: AsyncSession,
    *,
    enabled: bool,
    display_name: str,
    provider: str,
    base_url: str,
    model: str,
    api_key: str | None = None,
    clear_api_key: bool = False,
    allowed_plans: list[str] | None = None,
) -> dict[str, Any]:
    rec = await db.get(PlatformSetting, SYSTEM_AI_SETTING_KEY)
    existing = dict(rec.value) if rec and isinstance(rec.value, dict) else {}
    clean_provider = provider.strip() or "deepseek"
    def_url, def_model = PROVIDER_DEFAULTS.get(clean_provider, ("", ""))

    next_val: dict[str, Any] = {
        "enabled": bool(enabled),
        "display_name": (display_name.strip() or "星核云内置 AI")[:80],
        "provider": clean_provider[:40],
        "base_url": (base_url.strip() or def_url).rstrip("/")[:255],
        "model": (model.strip() or def_model)[:120],
        "allowed_plans": _clean_allowed_plans(allowed_plans if allowed_plans is not None else existing.get("allowed_plans", [])),
        "api_key_cipher": existing.get("api_key_cipher", ""),
        "key_tail": existing.get("key_tail", ""),
    }
    if clear_api_key:
        next_val["api_key_cipher"] = ""
        next_val["key_tail"] = ""
    elif api_key is not None and api_key.strip():
        cipher_b64, tail = _encrypt_b64_key(api_key)
        next_val["api_key_cipher"] = cipher_b64
        next_val["key_tail"] = tail

    if rec is None:
        db.add(PlatformSetting(key=SYSTEM_AI_SETTING_KEY, value=next_val))
    else:
        rec.value = next_val
        rec.updated_at = utcnow()
    await db.commit()
    return await load_system_ai_config(db, include_secret=False)


async def test_system_ai_connection(db: AsyncSession) -> dict[str, Any]:
    cfg = await load_system_ai_config(db, include_secret=True)
    if not cfg["base_url"] or not cfg["model"] or not cfg.get("api_key"):
        raise RuntimeError("请先填写并保存系统自带 AI 的 Base URL、模型 ID 和 API Key。")
    reply, tokens = await call_openai_compatible(
        base_url=cfg["base_url"],
        api_key=cfg["api_key"],
        model=cfg["model"],
        messages=[{"role": "user", "content": "请回复 OK 表示系统 AI 接口连通。"}],
        max_tokens=32,
        timeout=20.0,
    )
    return {
        "ok": True,
        "model": cfg["model"],
        "display_name": cfg["display_name"],
        "reply": reply[:80],
        "tokens": tokens,
    }


async def _load_tenant_subscription_context(
    db: AsyncSession, tenant_id: str
) -> tuple[Subscription | None, Plan | None, Tenant | None, dict[str, int]]:
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant_id))
    plan = await db.get(Plan, sub.plan_code) if sub else None
    tenant = await db.get(Tenant, tenant_id)
    quotas = compute_effective_quotas(plan, sub, tenant)
    return sub, plan, tenant, quotas


async def load_tenant_ai_config(db: AsyncSession, tenant_id: str, include_secret: bool = False) -> dict[str, Any]:
    rec = await db.get(TenantSetting, (tenant_id, "ai_config"))
    raw = dict(rec.value) if rec and isinstance(rec.value, dict) else {}
    provider = str(raw.get("provider") or "deepseek")
    def_url, def_model = PROVIDER_DEFAULTS.get(provider, ("", ""))
    base_url = str(raw.get("base_url") or def_url).strip()
    model = str(raw.get("model") or def_model).strip()
    system_prompt = str(raw.get("system_prompt") or DEFAULT_SYSTEM_PROMPT)
    cipher_b64 = str(raw.get("api_key_cipher") or "")
    has_key = bool(cipher_b64)

    # Backward compatibility: tenants with an existing custom API key default to "custom";
    # new tenants without a custom key default to "system".
    raw_source = str(raw.get("source") or "").strip().lower()
    if raw_source in {"system", "custom"}:
        source = raw_source
    else:
        source = "custom" if has_key else "system"

    api_key = ""
    if include_secret and has_key:
        api_key = _decrypt_b64_key(cipher_b64)

    sys_cfg = await load_system_ai_config(db, include_secret=False)
    sub, _plan, _tenant, quotas = await _load_tenant_subscription_context(db, tenant_id)
    plan_code = (sub.plan_code if sub else "free").strip().lower()
    allowed_plans = list(sys_cfg.get("allowed_plans") or [])
    plan_allowed = (not allowed_plans) or (plan_code in allowed_plans)

    unavailable_reason = ""
    if not sys_cfg["enabled"]:
        unavailable_reason = "平台暂未开启系统自带 AI，请切换为自定义 API Key 或联系管理员"
    elif not sys_cfg["configured"]:
        unavailable_reason = "平台尚未完成系统自带 AI 密钥配置，请切换为自定义 API Key"
    elif not plan_allowed:
        unavailable_reason = "当前套餐暂不支持使用系统自带 AI，请升级套餐或切换为自定义 API Key"

    monthly_limit = int(quotas.get("monthly_ai_tokens") or 20000)
    used_tokens = effective_sub_ai_tokens_used(sub)
    remaining_tokens = max(0, monthly_limit - used_tokens)

    result: dict[str, Any] = {
        "source": source,
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "system_prompt": system_prompt,
        "has_api_key": has_key,
        "api_key_masked": ("sk-••••" + str(raw.get("key_tail") or "")) if has_key else "",
        "system_ai": {
            "enabled": bool(sys_cfg["enabled"]),
            "configured": bool(sys_cfg["configured"]),
            "available_for_plan": bool(sys_cfg["enabled"] and sys_cfg["configured"] and plan_allowed),
            "display_name": sys_cfg["display_name"],
            "allowed_plans": allowed_plans,
            "plan_code": plan_code,
            "unavailable_reason": unavailable_reason,
        },
        "quota": {
            "monthly_ai_tokens": monthly_limit,
            "ai_tokens_used": used_tokens,
            "remaining_tokens": remaining_tokens,
            "usage_month": current_ai_month(),
            "billed_to_quota": source == "system",
        },
    }
    if include_secret:
        result["api_key"] = api_key
    return result


async def save_tenant_ai_config(
    db: AsyncSession,
    tenant_id: str,
    *,
    source: str | None = None,
    provider: str,
    base_url: str,
    model: str,
    api_key: str | None,
    system_prompt: str,
) -> dict[str, Any]:
    rec = await db.get(TenantSetting, (tenant_id, "ai_config"))
    existing = dict(rec.value) if rec and isinstance(rec.value, dict) else {}
    def_url, def_model = PROVIDER_DEFAULTS.get(provider, ("", ""))

    has_existing_key = bool(existing.get("api_key_cipher"))
    will_have_key = has_existing_key or bool(api_key and api_key.strip())
    clean_source = (source or "").strip().lower()
    if clean_source not in {"system", "custom"}:
        existing_src = str(existing.get("source") or "").strip().lower()
        if existing_src in {"system", "custom"}:
            clean_source = existing_src
        else:
            clean_source = "custom" if will_have_key else "system"

    next_val: dict[str, Any] = {
        "source": clean_source,
        "provider": provider.strip() or "deepseek",
        "base_url": (base_url.strip() or def_url).rstrip("/"),
        "model": model.strip() or def_model,
        "system_prompt": system_prompt.strip(),
        "api_key_cipher": existing.get("api_key_cipher", ""),
        "key_tail": existing.get("key_tail", ""),
    }
    if api_key is not None and api_key.strip():
        cipher_b64, tail = _encrypt_b64_key(api_key)
        next_val["api_key_cipher"] = cipher_b64
        next_val["key_tail"] = tail

    if rec is None:
        db.add(TenantSetting(tenant_id=tenant_id, key="ai_config", value=next_val))
    else:
        rec.value = next_val
        rec.updated_at = utcnow()
    await db.commit()
    return await load_tenant_ai_config(db, tenant_id, include_secret=False)


async def call_openai_compatible(
    *,
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, str]],
    max_tokens: int = 400,
    temperature: float = 0.6,
    timeout: float = 30.0,
) -> tuple[str, int]:
    if not base_url or not api_key or not model:
        raise RuntimeError("尚未配置 AI 接口地址、模型 ID 或 API Key，请先在「套餐与工作空间 → AI 模型配置」填写。")
    url = base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, headers=headers, json=payload)
    if resp.status_code >= 400:
        detail = resp.text[:260]
        try:
            err = resp.json()
            detail = str((err.get("error") or {}).get("message") or err.get("message") or detail)
        except Exception:
            pass
        raise RuntimeError(f"AI 接口请求失败 (HTTP {resp.status_code})：{detail}")
    data = resp.json()
    choices = data.get("choices") or []
    text = str(((choices[0] or {}).get("message") or {}).get("content") or "").strip() if choices else ""
    usage = data.get("usage") or {}
    total_tokens = int(usage.get("total_tokens") or max(1, len(text) // 2))
    if not text:
        raise RuntimeError("AI 模型返回内容为空")
    return text, total_tokens


async def _record_system_ai_usage(db: AsyncSession, sub: Subscription, tokens: int) -> None:
    if tokens <= 0:
        return
    cur_m = current_ai_month()
    stored_m = str(getattr(sub, "ai_tokens_month", "") or "").strip()
    if stored_m and stored_m != cur_m:
        await db.execute(
            update(Subscription)
            .where(Subscription.id == sub.id)
            .values(ai_tokens_used=tokens, ai_tokens_month=cur_m)
            .execution_options(synchronize_session=False)
        )
    else:
        await db.execute(
            update(Subscription)
            .where(Subscription.id == sub.id)
            .values(
                ai_tokens_used=Subscription.ai_tokens_used + tokens,
                ai_tokens_month=cur_m,
            )
            .execution_options(synchronize_session=False)
        )
    await db.commit()
    await db.refresh(sub)


async def _invoke_tenant_llm(
    db: AsyncSession,
    tenant_id: str,
    *,
    messages: list[dict[str, str]],
    max_tokens: int = 400,
    temperature: float = 0.6,
    timeout: float = 30.0,
) -> tuple[str, int, str, str, bool]:
    """
    Unified LLM invocation entrypoint for a tenant.
    - source == 'system': uses platform-managed AI, enforces plan + monthly token quota, and deducts tokens.
    - source == 'custom': uses tenant's own API key, NEVER checks or deducts platform token quota.
    Returns: (reply_text, total_tokens, source, model_label, billed_to_quota)
    """
    cfg = await load_tenant_ai_config(db, tenant_id, include_secret=True)
    source = str(cfg.get("source") or "system")

    if source == "custom":
        if not cfg["base_url"] or not cfg["model"] or not cfg.get("api_key"):
            raise RuntimeError(
                "当前已选择「自定义 API Key」，但尚未填写完整的接口地址、模型 ID 或 API Key。"
                "请前往「套餐与工作空间 → AI 大模型配置」补全，或切换为「系统自带 AI」。"
            )
        text, tokens = await call_openai_compatible(
            base_url=cfg["base_url"],
            api_key=cfg["api_key"],
            model=cfg["model"],
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            timeout=timeout,
        )
        return text, tokens, "custom", cfg["model"], False

    # System built-in AI path
    sys_cfg = await load_system_ai_config(db, include_secret=True)
    if not sys_cfg["enabled"] or not sys_cfg["configured"] or not sys_cfg.get("api_key"):
        raise RuntimeError(
            "平台暂未开启或未配置系统自带 AI，请前往「套餐与工作空间 → AI 大模型配置」切换为自定义 API Key。"
        )

    sub, _plan, _tenant, quotas = await _load_tenant_subscription_context(db, tenant_id)
    plan_code = (sub.plan_code if sub else "free").strip().lower()
    allowed_plans = list(sys_cfg.get("allowed_plans") or [])
    if allowed_plans and plan_code not in allowed_plans:
        raise RuntimeError(
            "当前套餐暂不支持使用系统自带 AI，请升级套餐或在「套餐与工作空间 → AI 大模型配置」切换为自定义 API Key。"
        )

    monthly_limit = int(quotas.get("monthly_ai_tokens") or 20000)
    used_tokens = effective_sub_ai_tokens_used(sub)
    if sub is not None and used_tokens >= monthly_limit:
        raise RuntimeError(
            f"本月系统自带 AI Token 配额已用尽（{used_tokens:,} / {monthly_limit:,}），"
            "请升级套餐、联系管理员加额，或切换为自定义 API Key（自有 Key 不计入套餐配额）。"
        )

    text, tokens = await call_openai_compatible(
        base_url=sys_cfg["base_url"],
        api_key=sys_cfg["api_key"],
        model=sys_cfg["model"],
        messages=messages,
        max_tokens=max_tokens,
        temperature=temperature,
        timeout=timeout,
    )
    if sub is not None and tokens > 0:
        await _record_system_ai_usage(db, sub, tokens)
    return text, tokens, "system", sys_cfg["display_name"], True


async def load_default_kb_text(db: AsyncSession, tenant_id: str) -> str:
    kb = await db.scalar(
        select(KnowledgeBase)
        .where(KnowledgeBase.tenant_id == tenant_id, KnowledgeBase.is_default.is_(True))
        .limit(1)
    )
    if kb is None:
        kb = await db.scalar(
            select(KnowledgeBase)
            .where(KnowledgeBase.tenant_id == tenant_id)
            .order_by(KnowledgeBase.updated_at.desc())
            .limit(1)
        )
    return (kb.content_text or "")[:6000] if kb else ""


async def generate_tenant_reply(
    db: AsyncSession,
    tenant_id: str,
    *,
    history: list[dict[str, str]],
    extra_instruction: str = "",
) -> tuple[str, int]:
    cfg = await load_tenant_ai_config(db, tenant_id, include_secret=False)
    kb_text = await load_default_kb_text(db, tenant_id)
    sys_parts = [cfg["system_prompt"]]
    if kb_text:
        sys_parts.append(f"\n【企业知识库参考】\n{kb_text}")
    if extra_instruction:
        sys_parts.append(f"\n【补充要求】\n{extra_instruction}")
    messages = [{"role": "system", "content": "\n".join(sys_parts)}, *history[-12:]]
    text, tokens, _src, _model, _billed = await _invoke_tenant_llm(
        db, tenant_id, messages=messages
    )
    return text, tokens


async def test_tenant_ai_connection(db: AsyncSession, tenant_id: str) -> dict[str, Any]:
    reply, tokens, source, model_label, billed = await _invoke_tenant_llm(
        db,
        tenant_id,
        messages=[{"role": "user", "content": "请回复 OK 表示接口连通。"}],
        max_tokens=32,
        timeout=20.0,
    )
    return {
        "ok": True,
        "source": source,
        "model": model_label,
        "reply": reply[:80],
        "tokens": tokens,
        "billed_to_quota": billed,
    }


async def evaluate_group_engagement(
    db: AsyncSession,
    tenant_id: str,
    *,
    persona: str,
    recent_messages: list[str],
) -> tuple[bool, str, int]:
    """Ask tenant AI whether to engage in a group conversation and generate natural reply."""
    kb_text = await load_default_kb_text(db, tenant_id)
    prompt = (
        f"你的群内人设：{persona or '友好专业的行业成员'}\n"
        f"知识库参考：{kb_text[:2500] if kb_text else '无'}\n"
        f"群内最近消息：\n" + "\n".join(recent_messages[-10:]) + "\n\n"
        '请判断是否值得自然接话。严格输出 JSON：{"should_reply": true或false, "reply": "不超过80字的自然回复，如果不该回复留空"}'
    )
    raw, tokens, _src, _model, _billed = await _invoke_tenant_llm(
        db,
        tenant_id,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=200,
    )
    try:
        start = raw.find("{")
        end = raw.rfind("}")
        parsed = json.loads(raw[start : end + 1]) if start >= 0 and end > start else {}
        return bool(parsed.get("should_reply")), str(parsed.get("reply") or "").strip(), tokens
    except Exception:
        return False, "", tokens


async def evaluate_monitor_intent(
    db: AsyncSession,
    tenant_id: str,
    *,
    behavior_mode: str,
    matched_keyword: str,
    original_text: str,
    intent_prompt: str = "",
    match_action: str = "skip",
) -> tuple[bool, str, int]:
    """Evaluate whether a keyword-matched group message passes the AI intent filter rule."""
    mode_label = "转发" if str(behavior_mode or "") == "forward" else "私聊"
    rule_text = str(intent_prompt or "").strip() or "判断是否存在明确业务意向"
    action = str(match_action or "skip").strip() or "skip"
    system_msg = (
        "你是任务执行前的消息意向过滤器。按照管理员配置的过滤规则，判断群消息是否真正符合规则。\n"
        "只依据提供的文本判断；信息不足或仅有关键词但没有对应意图时，判为不符合。\n"
        "请第一行先只输出「符合」或「不符合」，第二行简短说明原因（不超过40字）。"
    )
    user_msg = "\n".join(
        [
            f"任务模式：{mode_label}",
            f"命中关键词：{matched_keyword}",
            f"群消息内容：{original_text[:1000]}",
            f"用户过滤规则：{rule_text}",
        ]
    )
    raw, tokens, _src, _model, _billed = await _invoke_tenant_llm(
        db,
        tenant_id,
        messages=[
            {"role": "system", "content": system_msg},
            {"role": "user", "content": user_msg},
        ],
        max_tokens=120,
        temperature=0.1,
        timeout=25.0,
    )
    answer = str(raw or "").strip()
    if not answer:
        return False, "AI 返回为空", tokens
    first_line = answer.splitlines()[0].strip().lower()
    matched_rule = first_line.startswith(("yes", "y", "是", "可以", "符合")) and not first_line.startswith(("不符合", "不是", "不可以"))
    passed = (not matched_rule) if action == "skip" else matched_rule
    return passed, answer.replace("\n", " ")[:300], tokens
