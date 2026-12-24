from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any
from urllib import error
from urllib import request

from app.db import fetch_license_identity
from app.db import fetch_settings
from app.db import post_license_service_json


DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "kimi": "https://api.moonshot.cn/v1",
    "qwen": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "doubao": "https://ark.cn-beijing.volces.com/api/v3",
    "zhipu": "https://open.bigmodel.cn/api/paas/v4",
}

DEFAULT_MODELS = {
    "openai": "gpt-4.1-mini",
    "gemini": "gemini-1.5-flash",
    "deepseek": "deepseek-chat",
    "openrouter": "openai/gpt-4.1-mini",
    "kimi": "moonshot-v1-8k",
    "qwen": "qwen-plus",
    "doubao": "doubao-1-5-lite-32k-250115",
    "zhipu": "glm-4-flash",
}

LOCAL_AI_ENV_ENABLED = os.environ.get("TG_AI_USE_LOCAL_KEY", "").strip().lower() in {"1", "true", "yes"}


class AiQuotaError(RuntimeError):
    def __init__(self, message: str, ai_usage: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.ai_usage = ai_usage or {}


def _parse_lines(text: str, count: int) -> list[str]:
    import re

    normalized = re.sub(r"(?<!^)(?=\s*\d+[.、)])", "\n", text or "")
    results: list[str] = []
    seen: set[str] = set()
    for raw_line in normalized.splitlines():
        line = raw_line.strip().strip('"').strip("'").strip()
        if not line:
            continue
        line = line.lstrip("-• ").strip()
        line = re.sub(r"^\d+[.、)]\s*", "", line).strip()
        if not line or line in seen:
            continue
        seen.add(line)
        results.append(line)
        if len(results) >= count:
            break
    return results


def _extract_error_text(exc: error.HTTPError) -> str:
    try:
        body = exc.read().decode("utf-8", errors="ignore").strip()
    except Exception:
        return ""
    if not body:
        return ""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return body[:300]
    if isinstance(data, dict):
        detail = data.get("error")
        if isinstance(detail, dict):
            message = detail.get("message") or detail.get("code") or ""
            return str(message).strip()[:300]
        if detail:
            return str(detail).strip()[:300]
        message = data.get("message") or data.get("detail") or ""
        if message:
            return str(message).strip()[:300]
    return body[:300]


def _friendly_http_error(exc: error.HTTPError, provider_label: str) -> RuntimeError:
    detail = _extract_error_text(exc)
    if exc.code == 401:
        message = f"{provider_label} API 鉴权失败（401），请检查 API Key 是否正确，或确认所选提供商与 Key 匹配"
    elif exc.code == 403:
        message = f"{provider_label} 拒绝访问（403），请检查账号权限、模型权限或余额状态"
    elif exc.code == 404:
        message = f"{provider_label} 接口地址或模型不存在（404），请检查接口地址和模型 ID"
    elif exc.code == 429:
        message = f"{provider_label} 请求过于频繁或额度不足（429），请稍后重试并检查配额"
    else:
        message = f"{provider_label} 请求失败（HTTP {exc.code}）"
    if detail:
        message = f"{message}：{detail}"
    return RuntimeError(message)


def _post_json(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    *,
    provider_label: str,
    timeout_seconds: int = 60,
) -> dict[str, Any]:
    req = request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=True).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=max(5, min(int(timeout_seconds), 120))) as response:
            return json.loads(response.read().decode("utf-8"))
    except error.HTTPError as exc:
        raise _friendly_http_error(exc, provider_label) from exc
    except error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, TimeoutError):
            raise RuntimeError(f"{provider_label} 响应超时（{timeout_seconds} 秒），请重试或更换模型") from exc
        raise RuntimeError(f"{provider_label} 网络请求失败：{reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError(f"{provider_label} 响应超时（{timeout_seconds} 秒），请重试或更换模型") from exc


async def _remote_ai_text(prompt: str, *, scenario: str = "general", max_tokens: int = 500, timeout_seconds: int = 60) -> str:
    identity = await fetch_license_identity()
    license_key = str(identity.get("license_key") or "").strip()
    device_id = str(identity.get("device_id") or "").strip()
    data = await post_license_service_json(
        "/api/ai/chat",
        {
            "license_key": license_key or "FREE",
            "device_id": device_id,
            "scenario": scenario,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
        },
        timeout=max(5, min(int(timeout_seconds), 120)),
    )
    if data.get("license_blocked"):
        raise AiQuotaError(str(data.get("message") or "AI 请求额度已用完"), data.get("ai_usage") if isinstance(data.get("ai_usage"), dict) else None)
    if not data.get("ok"):
        raise RuntimeError(str(data.get("message") or "AI 请求失败"))
    return str(data.get("text") or "").strip()


async def _remote_ai_vision(
    *,
    prompt: str,
    image_data_url: str,
    candidate_buttons: list[str] | None = None,
    scenario: str = "verification_captcha_vision",
    max_tokens: int = 160,
) -> str:
    identity = await fetch_license_identity()
    license_key = str(identity.get("license_key") or "").strip()
    device_id = str(identity.get("device_id") or "").strip()
    data = await post_license_service_json(
        "/api/ai/chat",
        {
            "license_key": license_key or "FREE",
            "device_id": device_id,
            "scenario": scenario,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": image_data_url}},
                    ],
                }
            ],
            "image_data_url": image_data_url,
            "candidate_buttons": candidate_buttons or [],
            "max_tokens": max_tokens,
        },
        timeout=45,
    )
    if data.get("license_blocked"):
        raise AiQuotaError(str(data.get("message") or "AI 请求额度已用完"), data.get("ai_usage") if isinstance(data.get("ai_usage"), dict) else None)
    if not data.get("ok"):
        raise RuntimeError(str(data.get("message") or "AI 图片识别请求失败"))
    text = data.get("text")
    if text is None:
        message = data.get("message")
        if isinstance(message, dict):
            text = message.get("content")
        elif isinstance(message, str):
            text = message
    return str(text or "").strip()


async def generate_ai_text(prompt: str, *, scenario: str = "general", max_tokens: int = 500, timeout_seconds: int | None = None) -> str:
    from app.prompt_templates import render_prompt_for_scenario
    prompt = await render_prompt_for_scenario(scenario, prompt)
    settings = await fetch_settings()
    ai_mode = str(settings.get("ai_mode") or "builtin").strip().lower()
    if ai_mode != "custom" and not LOCAL_AI_ENV_ENABLED:
        return await _remote_ai_text(prompt, scenario=scenario, max_tokens=max_tokens, timeout_seconds=timeout_seconds or 60)
    provider_name = (settings.get("ai_provider") or "openai").strip().lower()
    api_key = str(settings.get("ai_api_key") or "").strip()
    model = (settings.get("ai_model_name") or DEFAULT_MODELS.get(provider_name) or DEFAULT_MODELS["openai"]).strip()
    base_url = (settings.get("ai_base_url") or DEFAULT_BASE_URLS.get(provider_name) or DEFAULT_BASE_URLS["openai"]).strip()
    if not api_key:
        raise RuntimeError("AI API Key 未配置")
    custom_timeout = timeout_seconds or 60
    if provider_name == "gemini":
        return await _gemini_preview(api_key=api_key, model=model, prompt=prompt, timeout_seconds=custom_timeout)
    return await _openai_preview(api_key=api_key, base_url=base_url, model=model, prompt=prompt, max_tokens=max_tokens, timeout_seconds=custom_timeout)


def _openai_chat_payload(*, model: str, prompt: str, max_tokens: int, minimal_request: bool) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
    }
    if not minimal_request:
        payload.update({"temperature": 0.9, "max_tokens": max_tokens})
    return payload


def _can_retry_without_optional_parameters(exc: RuntimeError) -> bool:
    return re.search(r"(?:HTTP\s+|error code:\s*)5\d\d\b", str(exc), flags=re.IGNORECASE) is not None


async def _openai_preview(
    *,
    api_key: str,
    base_url: str,
    model: str,
    prompt: str,
    max_tokens: int = 500,
    minimal_request: bool = False,
    timeout_seconds: int = 60,
) -> str:
    provider_label = _provider_label_from_base_url(base_url)
    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = _openai_chat_payload(
        model=model,
        prompt=prompt,
        max_tokens=max_tokens,
        minimal_request=minimal_request,
    )
    minimal_payload = _openai_chat_payload(model=model, prompt=prompt, max_tokens=max_tokens, minimal_request=True)
    attempts = [payload, minimal_payload, minimal_payload]
    for index, attempt_payload in enumerate(attempts):
        try:
            data = await asyncio.to_thread(
                _post_json,
                endpoint,
                headers,
                attempt_payload,
                provider_label=provider_label,
                timeout_seconds=timeout_seconds,
            )
            break
        except RuntimeError as exc:
            if index == len(attempts) - 1 or not _can_retry_without_optional_parameters(exc):
                raise
            await asyncio.sleep(0.35 * (index + 1))
    return (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()


async def _openai_vision(*, api_key: str, base_url: str, model: str, prompt: str, image_data_url: str) -> str:
    provider_label = _provider_label_from_base_url(base_url)
    data = await asyncio.to_thread(
        _post_json,
        f"{base_url.rstrip('/')}/chat/completions",
        {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": image_data_url}},
                    ],
                }
            ],
            "temperature": 0,
            "max_tokens": 160,
        },
        provider_label=provider_label,
    )
    return (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()


async def _gemini_preview(*, api_key: str, model: str, prompt: str, timeout_seconds: int = 60) -> str:
    data = await asyncio.to_thread(
        _post_json,
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}",
        {"Content-Type": "application/json"},
        {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.9,
                "maxOutputTokens": 500,
            },
        },
        provider_label="Gemini",
        timeout_seconds=timeout_seconds,
    )
    candidates = data.get("candidates") or []
    if not candidates:
        return ""
    return "".join(part.get("text", "") for part in candidates[0].get("content", {}).get("parts", [])).strip()


async def _gemini_vision(*, api_key: str, model: str, prompt: str, image_data_url: str) -> str:
    if not image_data_url.startswith("data:") or ";base64," not in image_data_url:
        raise RuntimeError("验证码图片格式不支持")
    header, data_part = image_data_url.split(",", 1)
    mime = header.removeprefix("data:").split(";", 1)[0] or "image/png"
    data = await asyncio.to_thread(
        _post_json,
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}",
        {"Content-Type": "application/json"},
        {
            "contents": [{"role": "user", "parts": [{"text": prompt}, {"inline_data": {"mime_type": mime, "data": data_part}}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 160},
        },
        provider_label="Gemini",
    )
    candidates = data.get("candidates") or []
    if not candidates:
        return ""
    return "".join(part.get("text", "") for part in candidates[0].get("content", {}).get("parts", [])).strip()


def _parse_ai_json_object(text: str) -> dict[str, Any]:
    import re

    raw = (text or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        return {}
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _normalize_suggested_tag_name(value: object) -> str:
    """Normalize an AI tag without silently turning invalid output into a tag."""
    name = " ".join(str(value or "").split()).strip(" ,，、;；")
    if not name or len(name) > 80 or any(ord(character) < 32 for character in name):
        return ""
    return name


async def suggest_group_tags(
    *,
    group_name: str,
    messages: list[str],
    vocabulary: list[dict[str, Any]],
    current_tag_ids: list[int],
) -> list[dict[str, Any]]:
    """Suggest up to three unassigned tags without changing vocabulary or links."""
    normalized_vocabulary: list[dict[str, Any]] = []
    vocabulary_by_name: dict[str, dict[str, Any]] = {}
    for item in vocabulary:
        try:
            tag_id = int(item.get("id") or 0)
        except (TypeError, ValueError):
            tag_id = 0
        name = _normalize_suggested_tag_name(item.get("name"))
        if tag_id <= 0 or not name or name.casefold() in vocabulary_by_name:
            continue
        tag = {"id": tag_id, "name": name, "is_system": bool(item.get("is_system"))}
        normalized_vocabulary.append(tag)
        vocabulary_by_name[name.casefold()] = tag

    assigned_ids = {int(tag_id) for tag_id in current_tag_ids if isinstance(tag_id, int) and tag_id > 0}
    clean_messages = [" ".join(str(message or "").split())[:500] for message in messages[:30]]
    clean_messages = [message for message in clean_messages if message]
    prompt = "\n".join([
        f"Group name: {str(group_name or '').strip()[:200]}",
        f"Existing vocabulary: {json.dumps([tag['name'] for tag in normalized_vocabulary if not tag['is_system']], ensure_ascii=False)}",
        f"Already assigned tag IDs: {json.dumps(sorted(assigned_ids), ensure_ascii=True)}",
        f"Recent messages: {json.dumps(clean_messages, ensure_ascii=False)}",
    ])
    response = await generate_ai_text(prompt, scenario="group_tag_suggestions", max_tokens=220)
    parsed = _parse_ai_json_object(response)
    raw_tags = parsed.get("tags")
    if not isinstance(raw_tags, list):
        raise ValueError("AI 标签建议返回格式无效")
    if any(not isinstance(raw_name, str) for raw_name in raw_tags):
        raise ValueError("AI 标签建议返回格式无效")

    suggestions: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_name in raw_tags:
        name = _normalize_suggested_tag_name(raw_name)
        key = name.casefold()
        if not name or key in seen:
            continue
        seen.add(key)
        existing = vocabulary_by_name.get(key)
        # System tags are assigned by application rules and cannot be attached
        # through the ordinary exact-set API. Never present one as applicable.
        if existing and existing["is_system"]:
            continue
        if existing and existing["id"] in assigned_ids:
            continue
        suggestions.append({
            "name": existing["name"] if existing else name,
            "kind": "existing" if existing else "new",
            "tag_id": existing["id"] if existing else None,
        })
        if len(suggestions) >= 3:
            break
    return suggestions


async def solve_verification_captcha(*, image_data_url: str, candidate_buttons: list[str]) -> dict[str, Any]:
    candidates = [str(item or "").strip() for item in candidate_buttons if str(item or "").strip()]
    if not image_data_url or not candidates:
        return {"ok": False, "reason": "missing_image_or_candidates"}
    settings = await fetch_settings()
    ai_mode = str(settings.get("ai_mode") or "builtin").strip().lower()
    prompt = f"Candidate buttons: {json.dumps(candidates, ensure_ascii=False)}"
    from app.prompt_templates import render_prompt_for_scenario
    prompt = await render_prompt_for_scenario("verification_captcha_vision", prompt)
    try:
        if ai_mode != "custom" and not LOCAL_AI_ENV_ENABLED:
            text = await _remote_ai_vision(prompt=prompt, image_data_url=image_data_url, candidate_buttons=candidates)
        else:
            provider_name = str(settings.get("ai_provider") or "openai").strip().lower()
            api_key = str(settings.get("ai_api_key") or "").strip()
            model = str(settings.get("ai_model_name") or DEFAULT_MODELS.get(provider_name) or DEFAULT_MODELS["openai"]).strip()
            base_url = str(settings.get("ai_base_url") or DEFAULT_BASE_URLS.get(provider_name) or DEFAULT_BASE_URLS["openai"]).strip()
            if not api_key:
                return {"ok": False, "reason": "ai_api_key_missing"}
            if provider_name == "gemini":
                text = await _gemini_vision(api_key=api_key, model=model, prompt=prompt, image_data_url=image_data_url)
            else:
                text = await _openai_vision(api_key=api_key, base_url=base_url, model=model, prompt=prompt, image_data_url=image_data_url)
    except AiQuotaError as exc:
        return {"ok": False, "reason": "builtin_ai_quota_blocked", "message": str(exc).strip()}
    except Exception as exc:
        return {"ok": False, "reason": "ai_vision_request_failed", "message": str(exc).strip() or type(exc).__name__}
    parsed = _parse_ai_json_object(text)
    selected = str(parsed.get("selected_text") or parsed.get("button_text") or "").strip()
    try:
        confidence = float(parsed.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0.0
    if selected not in candidates:
        return {"ok": False, "selected_text": selected, "confidence": confidence, "reason": "selected_button_not_in_candidates", "raw": text[:500]}
    return {"ok": True, "selected_text": selected, "confidence": confidence, "reason": str(parsed.get("reason") or ""), "raw": text[:500]}


def _provider_label_from_base_url(base_url: str) -> str:
    value = (base_url or "").lower()
    if "deepseek" in value:
        return "DeepSeek"
    if "openrouter" in value:
        return "OpenRouter"
    if "moonshot" in value:
        return "Kimi"
    if "dashscope" in value:
        return "通义千问"
    if "volces" in value or "ark" in value:
        return "豆包"
    if "bigmodel" in value or "zhipu" in value:
        return "智谱 AI"
    if "openai" in value:
        return "OpenAI"
    return "AI 提供商"


async def analyze_group_profile(messages: list[str], group_name: str) -> dict:
    """
    分析群聊天记录，生成群画像

    返回格式：
    {
        "style": "技术讨论" | "灰产广告" | "跨境电商" | "资源对接" | "闲聊社交" | "其他",
        "tone": "专业严肃" | "轻松活泼" | "商务正式" | "随意自然",
        "topics": ["区块链", "NFT", "DeFi"],
        "ad_tolerance": "高" | "中" | "低",
        "activity_level": "高" | "中" | "低",
        "summary": "这是一个专注于加密货币技术讨论的群..."
    }
    """
    # Keep the AI boundary compact even when this helper is called outside the API.
    # A single non-empty message is a valid sample; do not reintroduce a minimum
    # length or count in callers of this shared analyzer.
    sample_messages = [msg.strip()[:500] for msg in messages if isinstance(msg, str) and msg.strip()][:30]

    if not sample_messages:
        return {
            "style": "",
            "tone": "",
            "topics": [],
            "ad_tolerance": "",
            "activity_level": "",
            "summary": ""
        }

    prompt = f"""群名称：{str(group_name or '').strip()[:200]}
最近聊天记录（共 {len(sample_messages)} 条）：
{chr(10).join(f"{i+1}. {msg}" for i, msg in enumerate(sample_messages))}"""

    response = await generate_ai_text(prompt, scenario="group_profile_analysis", max_tokens=500)
    profile = _parse_ai_json_object(response)
    topics = profile.get("topics")
    text_fields = ("style", "tone", "ad_tolerance", "activity_level", "summary")
    if (
        not isinstance(topics, list)
        or any(not isinstance(topic, str) for topic in topics)
        or any(not isinstance(profile.get(field), str) for field in text_fields)
    ):
        raise ValueError("AI 群画像返回格式无效")
    normalized = {
        "style": profile["style"].strip()[:80],
        "tone": profile["tone"].strip()[:80],
        "topics": [topic.strip()[:80] for topic in topics if topic.strip()][:5],
        "ad_tolerance": profile["ad_tolerance"].strip()[:40],
        "activity_level": profile["activity_level"].strip()[:40],
        "summary": profile["summary"].strip()[:300],
    }
    if (
        not normalized["style"]
        or not normalized["tone"]
        or not normalized["topics"]
        or not normalized["ad_tolerance"]
        or not normalized["activity_level"]
        or not normalized["summary"]
    ):
        raise ValueError("AI 群画像返回格式无效")
    return normalized


TG_GROUP_AI_CATEGORIES = ["正常群组", "色情", "博彩", "诈骗", "灰产工具", "资源交易", "跨境电商", "虚拟货币", "可疑"]


def _normalize_group_ai_category(value: object) -> str:
    category = str(value or "").strip()
    if category in TG_GROUP_AI_CATEGORIES:
        return category
    compact = category.replace(" ", "")
    if "色情" in compact or "成人" in compact or "外围" in compact or "修车" in compact:
        return "色情"
    if "博彩" in compact or "赌博" in compact or "菠菜" in compact or compact.upper() == "BC":
        return "博彩"
    if "诈骗" in compact or "杀猪" in compact or "带单" in compact:
        return "诈骗"
    if "灰产" in compact or "接码" in compact or "号商" in compact or "代理" in compact or "刷量" in compact:
        return "灰产工具"
    if "交易" in compact or "资源" in compact or "引流" in compact or "数据" in compact:
        return "资源交易"
    if "电商" in compact or "跨境" in compact or "COD" in compact.upper() or "SHOPIFY" in compact.upper():
        return "跨境电商"
    if "虚拟货币" in compact or "USDT" in compact.upper() or "OTC" in compact.upper() or "币" in compact:
        return "虚拟货币"
    if "正常" in compact or "技术" in compact or "社区" in compact:
        return "正常群组"
    return "可疑"


def _build_batch_group_classification_prompt(groups: list[dict]) -> str:
    groups_json = json.dumps(groups, ensure_ascii=False, indent=2)
    return f"待分类群组 JSON：\n{groups_json}"


async def classify_groups_by_name_batch(groups: list[dict]) -> list[dict]:
    """批量根据群名和简介进行AI分类。"""
    cleaned: list[dict] = []
    for group in groups:
        try:
            group_id = int(group.get("id") or 0)
        except (TypeError, ValueError):
            group_id = 0
        if group_id <= 0:
            continue
        cleaned.append({
            "id": group_id,
            "title": str(group.get("title") or "").strip()[:120],
            "description": str(group.get("description") or "").strip()[:300],
        })
    if not cleaned:
        return []

    results: list[dict] = []
    # 保守分批，避免长简介或低token模型截断输出。
    for start in range(0, len(cleaned), 40):
        batch = cleaned[start:start + 40]
        prompt = _build_batch_group_classification_prompt(batch)
        response = await generate_ai_text(prompt, scenario="batch_group_classification", max_tokens=min(4000, 120 + len(batch) * 80))
        import re
        json_match = re.search(r"\[.*\]", response or "", re.DOTALL)
        parsed: list[dict] = []
        if json_match:
            try:
                value = json.loads(json_match.group())
                if isinstance(value, list):
                    parsed = [item for item in value if isinstance(item, dict)]
            except json.JSONDecodeError:
                parsed = []
        parsed_by_id = {}
        for item in parsed:
            try:
                item_id = int(item.get("id") or 0)
            except (TypeError, ValueError):
                item_id = 0
            if item_id > 0:
                parsed_by_id[item_id] = item
        for group in batch:
            item = parsed_by_id.get(group["id"], {})
            results.append({
                "id": group["id"],
                "category": _normalize_group_ai_category(item.get("category")),
                "reason": str(item.get("reason") or "AI未返回对应结果").strip()[:80],
            })
    return results

def _preview_language_name(language: str) -> str:
    return "English" if str(language or "").lower().startswith("en") else "Chinese"


async def generate_first_reply_preview(*, keywords: list[str], prompt: str, count: int = 5, language: str = "zh-CN") -> list[str]:
    output_language = _preview_language_name(language)
    if output_language == "English":
        keywords_text = ", ".join(keywords) if keywords else "not provided"
        user_prompt = (
            "Output language: English\n"
            f"Candidate count: {count}\n"
            f"Keywords: {keywords_text}\n"
            f"Administrator's opener requirements:\n{prompt or 'not provided'}"
        )
    else:
        keywords_text = "、".join(keywords) if keywords else "未填写"
        user_prompt = (
            "输出语言：中文\n"
            f"候选数量：{count}\n"
            f"关键词：{keywords_text}\n"
            f"管理员填写的首句要求：\n{prompt or '未填写'}"
        )

    text = await generate_ai_text(user_prompt, scenario="first_reply_preview", max_tokens=500)
    return _parse_lines(text, count)


async def _generate_ai_text(prompt: str, *, max_tokens: int = 500) -> str:
    return await generate_ai_text(prompt, scenario="group_message", max_tokens=max_tokens)


async def test_ai_settings(settings: dict[str, Any]) -> dict[str, Any]:
    ai_mode = str(settings.get("ai_mode") or "builtin").strip().lower()
    if ai_mode != "custom" and not LOCAL_AI_ENV_ENABLED:
        try:
            text = await _remote_ai_text("请只回复 OK，用于测试内置 AI 服务是否可用。", scenario="settings_test", max_tokens=32)
            return {"ok": True, "message": "内置 AI 服务测试成功", "sample": text[:120]}
        except AiQuotaError as exc:
            return {"ok": False, "license_blocked": True, "message": str(exc), "ai_usage": exc.ai_usage}
        except Exception as exc:
            return {"ok": False, "message": str(exc).strip() or "内置 AI 服务测试失败"}

    provider_name = str(settings.get("ai_provider") or "openai").strip().lower()
    api_key = str(settings.get("ai_api_key") or "").strip()
    model = str(settings.get("ai_model_name") or DEFAULT_MODELS.get(provider_name) or DEFAULT_MODELS["openai"]).strip()
    base_url = str(settings.get("ai_base_url") or DEFAULT_BASE_URLS.get(provider_name) or DEFAULT_BASE_URLS["openai"]).strip()
    if not api_key:
        return {"ok": False, "message": "AI API Key 未填写"}
    try:
        prompt = "请只回复 OK，用于测试 AI 配置是否可用。"
        if provider_name == "gemini":
            text = await _gemini_preview(api_key=api_key, model=model, prompt=prompt)
        else:
            text = await _openai_preview(
                api_key=api_key,
                base_url=base_url,
                model=model,
                prompt=prompt,
                max_tokens=32,
                minimal_request=True,
            )
        return {"ok": True, "message": "AI 配置测试成功", "provider": provider_name, "model": model, "base_url": base_url, "sample": text[:120]}
    except Exception as exc:
        message = str(exc).strip() or "AI 配置测试失败"
        if isinstance(exc, RuntimeError) and _can_retry_without_optional_parameters(exc):
            message = f"AI 中转站暂时不可用（已自动重试），这不表示 API Key 或模型配置错误：{message}"
        return {"ok": False, "message": message, "provider": provider_name, "model": model, "base_url": base_url}


def _group_message_prompt(*, user_prompt: str, task_name: str, group_name: str, group_link: str, account_name: str, count: int = 1, group_profile: dict | None = None, language: str = "zh-CN") -> str:
    today = __import__("datetime").datetime.now().strftime("%Y-%m-%d")
    now_time = __import__("datetime").datetime.now().strftime("%H:%M")
    output_language = _preview_language_name(language)
    profile: dict[str, Any] = {}
    if group_profile and group_profile.get("style"):
        profile = {
            "style": str(group_profile.get("style") or ""),
            "tone": str(group_profile.get("tone") or ""),
            "topics": list(group_profile.get("topics") or [])[:5] if isinstance(group_profile.get("topics"), list) else [],
            "ad_tolerance": str(group_profile.get("ad_tolerance") or ""),
            "summary": str(group_profile.get("summary") or ""),
        }

    if output_language == "English":
        return "\n".join([
            "Output language: English",
            f"Candidate count: {max(1, count)}",
            f"Task name: {task_name or 'Untitled task'}",
            f"Target group name: {group_name or 'Unknown group'}",
            f"Target group link: {group_link or 'unknown'}",
            f"Sending account: {account_name or 'Unknown account'}",
            f"Date: {today}",
            f"Time: {now_time}",
            f"Group profile: {json.dumps(profile, ensure_ascii=False) if profile else 'not available'}",
            f"Administrator requirements: {user_prompt or 'not provided'}",
        ])
    return "\n".join([
        "输出语言：中文",
        f"候选数量：{max(1, count)}",
        f"任务名称：{task_name or '未命名任务'}",
        f"目标群名称：{group_name or '未知群'}",
        f"目标群链接：{group_link or '未知'}",
        f"发送账号：{account_name or '未知账号'}",
        f"日期：{today}",
        f"时间：{now_time}",
        f"群画像：{json.dumps(profile, ensure_ascii=False) if profile else '未提供'}",
        f"管理员任务要求：{user_prompt or '未填写'}",
    ])


async def generate_group_message_text(*, prompt: str, task_name: str = "", group_name: str = "", group_link: str = "", account_name: str = "", group_profile: dict | None = None, language: str = "zh-CN") -> str:
    user_prompt = (prompt or "").strip()
    if not user_prompt:
        raise RuntimeError("AI 群发提示词为空")
    ai_prompt = _group_message_prompt(user_prompt=user_prompt, task_name=task_name, group_name=group_name, group_link=group_link, account_name=account_name, count=1, group_profile=group_profile, language=language)
    text = (await _generate_ai_text(ai_prompt, max_tokens=360)).strip()
    candidates = _parse_lines(text, 1)
    return (candidates[0] if candidates else text.splitlines()[0].strip() if text else "")[:2000]


async def generate_group_message_preview(*, prompt: str, sample_groups: list[dict] | None = None, count: int = 3, language: str = "zh-CN") -> list[str]:
    user_prompt = (prompt or "").strip()
    if not user_prompt:
        raise RuntimeError("请先填写 AI 群发提示词")
    sample = (sample_groups or [{}])[0] if sample_groups else {}
    ai_prompt = _group_message_prompt(
        user_prompt=user_prompt,
        task_name=str(sample.get("task_name") or "群发任务预览"),
        group_name=str(sample.get("group_name") or "示例群"),
        group_link=str(sample.get("group_link") or "https://t.me/example"),
        account_name=str(sample.get("account_name") or "示例账号"),
        count=max(1, min(count, 5)),
        group_profile=None,  # 预览时不使用群画像
        language=language,
    )
    text = await _generate_ai_text(ai_prompt, max_tokens=500)
    return _parse_lines(text, max(1, min(count, 5)))
