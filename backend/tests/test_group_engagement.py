from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import aiosqlite


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import db as app_db
from app import api as app_api
from app import group_engagement_runtime
from app import task_runtime


def test_analysis_base_prompt_contains_only_runtime_context():
    worker = group_engagement_runtime.GroupEngagementWorker(1, object())
    worker.config = {"allow_reply_reference": True, "allow_user_mention": False}
    prompt = worker._analysis_prompt(
        {"group_name": "跨境物流交流群", "group_link": "example"},
        [{
            "tg_message_id": "88",
            "sender_name": "Alice",
            "sender_username": "alice",
            "text": "欧洲物流一般多久？",
        }],
        {
            "nickname": "小A",
            "speaking_style": "短句、自然",
            "personality_tags": ["直接"],
            "reply_length": "short",
            "emoji_frequency": "rarely",
            "allow_product_mention": False,
            "interaction_principles": "优先正常参与话题",
        },
        {"style": "跨境电商"},
        "欧洲专线通常需要 7 到 10 天。",
    )

    assert "跨境物流交流群" in prompt
    assert "欧洲物流一般多久" in prompt
    assert "允许引用原消息：是" in prompt
    assert "允许 @ 用户：否" in prompt
    assert '"personality_tags": ["直接"]' in prompt
    assert "回复长度为短句为主" in prompt
    assert "禁止提及、暗示或推荐任何产品" in prompt
    assert "群组互动决策器" not in prompt
    assert "risk_level" not in prompt
    assert "只输出 JSON" not in prompt


def test_detection_modes_have_distinct_scheduling_and_scenarios():
    worker = group_engagement_runtime.GroupEngagementWorker(1, object())

    assert worker._analysis_delay("keywords", True) == 0
    assert worker._analysis_delay("keywords", False) is None
    assert worker._analysis_delay("hybrid", True) == 0
    assert worker._analysis_delay("hybrid", False) == 20
    assert worker._analysis_delay("semantic", True) == 20
    assert worker._analysis_delay("semantic", False) == 20
    assert worker._analysis_scenario("hybrid") == "group_engagement"
    assert worker._analysis_scenario("keywords") == "group_engagement"
    assert worker._analysis_scenario("semantic") == "group_engagement_natural"
    assert worker._analysis_scenario("hybrid", "balanced") == "group_engagement_natural"
    assert worker._analysis_scenario("keywords", "active") == "group_engagement_natural"
    assert worker._analysis_scenario("semantic", "conservative") == "group_engagement"


def test_mentions_and_replies_are_distinct_program_level_triggers():
    class Me:
        id = 42
        username = "support_agent"

    class RepliedMessage:
        sender_id = 42

    class Message:
        def __init__(self, *, is_reply=False, replied_sender_id=42):
            self.is_reply = is_reply
            self.replied_sender_id = replied_sender_id

        async def get_reply_message(self):
            replied = RepliedMessage()
            replied.sender_id = self.replied_sender_id
            return replied

    class Event:
        def __init__(self, message):
            self.message = message

    async def run_test():
        worker = group_engagement_runtime.GroupEngagementWorker(1, object())
        worker.config = {"trigger_keywords": "报价"}
        me = Me()

        assert await worker._message_trigger_kind(Event(Message()), "请问 @Support_Agent 在吗", me) == "mention"
        assert await worker._message_trigger_kind(Event(Message(is_reply=True)), "继续说一下", me) == "reply"
        assert await worker._message_trigger_kind(Event(Message(is_reply=True, replied_sender_id=99)), "报价多少", me) == "keyword"
        assert await worker._message_trigger_kind(Event(Message()), "普通聊天", me) == ""

    asyncio.run(run_test())


def test_mandatory_reply_does_not_send_a_fallback_when_ai_cannot_generate(monkeypatch):
    async def run_test():
        worker = group_engagement_runtime.GroupEngagementWorker(1, object())
        worker.config = {"engagement_level": "conservative"}
        prompt = worker._analysis_prompt(
            {"group_name": "Example", "group_link": "example"},
            [{"tg_message_id": "1", "sender_name": "Alice", "sender_username": "alice", "text": "在吗？"}],
            {},
            {},
            "",
            mandatory_reply=True,
            trigger_kind="reply",
        )
        assert "引用或回复了当前账号" in prompt
        assert "should_engage 必须为 true" in prompt

        responses = iter([
            '{"should_engage":false,"draft_text":""}',
            "not-json",
        ])

        async def generate(*_args, **_kwargs):
            return next(responses)

        monkeypatch.setattr(group_engagement_runtime, "generate_ai_text", generate)
        result = await worker._generate_reply_decision(
            prompt,
            scenario="group_engagement",
            mandatory_reply=True,
            trigger_kind="reply",
        )
        assert result == {}

    asyncio.run(run_test())


def test_mandatory_reply_retries_json_refusal_before_accepting_a_draft(monkeypatch):
    async def run_test():
        worker = group_engagement_runtime.GroupEngagementWorker(1, object())
        responses = iter([
            '{"should_engage":true,"draft_text":"抱歉，我无法协助这个请求，因为它违反内容安全政策。"}',
            '{"should_engage":true,"draft_text":"在的，请问具体想了解哪一部分？","risk_level":"safe"}',
        ])

        async def generate(*_args, **_kwargs):
            return next(responses)

        monkeypatch.setattr(group_engagement_runtime, "generate_ai_text", generate)
        result = await worker._generate_reply_decision(
            "群聊上下文",
            scenario="group_engagement",
            mandatory_reply=True,
            trigger_kind="mention",
        )
        assert result["draft_text"] == "在的，请问具体想了解哪一部分？"
        assert result["should_engage"] is True

    asyncio.run(run_test())


def test_undeliverable_ai_draft_is_never_sent(monkeypatch):
    async def run_test():
        worker = group_engagement_runtime.GroupEngagementWorker(1, object())
        failures = []
        events = []

        async def fail(opportunity_id, error):
            failures.append((opportunity_id, error))

        async def log(*args, **kwargs):
            events.append((args, kwargs))

        monkeypatch.setattr(worker, "_fail_opportunity", fail)
        monkeypatch.setattr(group_engagement_runtime, "_log_event", log)
        await worker._send_opportunity({
            "id": 700,
            "target_id": 701,
            "account_id": 1,
            "opportunity_type": "proactive",
            "risk_level": "review",
            "draft_text": "I'm sorry, but I can't help with that request due to the content policy.",
        })

        assert failures == [(700, "AI 拒绝生成或返回异常内容，已拦截且未发送")]
        assert events and events[0][0][1] == "group_engagement_undeliverable_draft"

    asyncio.run(run_test())


def test_safe_mandatory_reply_is_queued_outside_active_window(monkeypatch):
    async def run_test():
        worker = group_engagement_runtime.GroupEngagementWorker(1, object())
        worker.status = "running"
        worker.config = {
            "detection_mode": "hybrid",
            "engagement_level": "balanced",
            "auto_send_enabled": False,
            "auto_send_confidence_threshold": 95,
            "allow_reply_reference": True,
            "allow_user_mention": True,
        }
        target = {"id": 7, "account_id": 12, "group_link": "example", "group_name": "Example"}
        captured = {}

        async def claim(_target_id, **kwargs):
            captured["claim"] = kwargs
            return None

        async def load_context(_target_id):
            return [
                {
                    "tg_message_id": "101",
                    "sender_id": "501",
                    "sender_name": "Alice",
                    "sender_username": "alice",
                    "direction": "incoming",
                    "text": "@support_agent 在吗？",
                },
                {
                    "tg_message_id": "102",
                    "sender_id": "",
                    "sender_name": "AI客服",
                    "sender_username": "",
                    "direction": "outgoing",
                    "text": "上一条自己的发言",
                },
            ]

        async def decision(*_args, **_kwargs):
            return {
                "should_engage": False,
                "reason": "程序级点名回应",
                "draft_text": "在的，请问有什么可以帮你？",
                "confidence": 0.5,
                "risk_level": "safe",
                "knowledge_grounded": True,
                "contains_commercial_cta": False,
                "suggest_reply_reference": True,
                "suggest_user_mention": True,
                "source_message_id": "102",
            }

        async def insert(*args, **kwargs):
            captured["insert_args"] = args
            captured["insert_kwargs"] = kwargs
            return True

        async def persona(_account_id):
            return {"ok": True, "item": {}}

        async def profile(_group_link):
            return {}

        async def knowledge():
            return ""

        async def ignore_log(*_args, **_kwargs):
            return None

        monkeypatch.setattr(worker, "_within_active_window", lambda: False)
        monkeypatch.setattr(worker, "_claim_analysis_slot", claim)
        monkeypatch.setattr(worker, "_load_context", load_context)
        monkeypatch.setattr(worker, "_generate_reply_decision", decision)
        monkeypatch.setattr(worker, "_insert_opportunity", insert)
        monkeypatch.setattr(worker, "_knowledge_base", knowledge)
        monkeypatch.setattr(group_engagement_runtime, "fetch_account_ai_persona", persona)
        monkeypatch.setattr(group_engagement_runtime, "fetch_group_profile", profile)
        monkeypatch.setattr(group_engagement_runtime, "_log_event", ignore_log)

        await worker._analyze_after(target, 0, mandatory_reply=True, trigger_kind="mention")

        assert captured["claim"]["force"] is True
        assert captured["insert_args"][3] == "101"
        assert captured["insert_args"][4] == "501"
        assert captured["insert_args"][-1] == "approved"
        assert captured["insert_kwargs"]["mandatory_reply"] is True

    asyncio.run(run_test())


def test_engagement_level_guidance_is_injected_into_reply_and_proactive_prompts():
    worker = group_engagement_runtime.GroupEngagementWorker(1, object())
    worker.config = {"engagement_level": "active"}
    target = {"group_name": "示例群", "group_link": "example"}
    context = [{"tg_message_id": "1", "sender_name": "Alice", "sender_username": "alice", "text": "今天挺热闹"}]

    reply_prompt = worker._analysis_prompt(target, context, {}, {}, "")
    proactive_prompt = worker._proactive_prompt(target, context, {}, {}, "")

    assert "介入倾向：活跃" in reply_prompt
    assert "不要求每次提供新信息" in reply_prompt
    assert "介入倾向：活跃" in proactive_prompt


def test_natural_mode_auto_sends_only_high_confidence_safe_content():
    worker = group_engagement_runtime.GroupEngagementWorker(1, object())
    safe = {"knowledge_grounded": True, "contains_commercial_cta": False}

    assert worker._should_auto_send("semantic", "", safe, 0.95, "safe") is True
    assert worker._should_auto_send("semantic", "", safe, 0.85, "safe") is True
    assert worker._should_auto_send("semantic", "", safe, 0.84, "safe") is False
    assert worker._should_auto_send("semantic", "", safe, 0.89, "safe", 0.90) is False
    assert worker._should_auto_send("semantic", "", safe, 0.90, "safe", 0.90) is True
    assert worker._should_auto_send("semantic", "", {**safe, "knowledge_grounded": False}, 0.95, "safe") is False
    assert worker._should_auto_send("semantic", "", {**safe, "contains_commercial_cta": True}, 0.95, "safe") is False
    assert worker._should_auto_send("hybrid", "", safe, 0.95, "safe") is False
    assert worker._should_auto_send("hybrid", "", safe, 0.95, "safe", scenario="group_engagement_natural") is True
    assert worker._should_auto_send("hybrid", "", safe, 0.95, "safe", scenario="group_engagement") is False
    assert worker._should_auto_send("hybrid", "", {**safe, "knowledge_grounded": False}, 0.95, "safe", scenario="group_engagement_natural") is True
    assert worker._should_auto_send("hybrid", "有依据的知识", safe, 0.85, "safe") is True


def test_proactive_prompt_uses_knowledge_base_and_runtime_context():
    worker = group_engagement_runtime.GroupEngagementWorker(1, object())
    prompt = worker._proactive_prompt(
        {"group_name": "跨境物流交流群", "group_link": "example"},
        [{"sender_name": "Alice", "text": "欧洲物流最近是不是变慢了？"}],
        {"assistant_name": "小A", "identity_text": "智能客服"},
        {"style": "跨境电商"},
        "欧洲专线通常需要 7 到 10 天。",
    )

    assert "跨境物流交流群" in prompt
    assert "欧洲物流最近是不是变慢了" in prompt
    assert "欧洲专线通常需要 7 到 10 天" in prompt
    assert "群画像" in prompt
    assert "内容材料" not in prompt


def test_sent_message_links_support_public_and_private_groups():
    assert app_db._group_engagement_message_link({
        "sent_message_id": "456",
        "group_link": "example_group",
        "display_link": "https://t.me/example_group",
    }) == "https://t.me/example_group/456"
    assert app_db._group_engagement_message_link({
        "sent_message_id": "789",
        "group_link": "tg://chat/-1002238041572",
        "tg_chat_id": "-1002238041572",
    }) == "https://t.me/c/2238041572/789"
    assert app_db._group_engagement_message_link({"sent_message_id": ""}) == ""


def test_persona_effect_preview_uses_unsaved_persona_and_live_context(monkeypatch):
    async def run_test():
        prompts: list[str] = []

        async def fake_chat_preview(payload):
            assert payload.candidate_account_ids == [12]
            assert payload.group_link == "example_group"
            return {
                "ok": True,
                "group_name": "示例交流群",
                "items": [
                    {"id": 22, "sender_name": "Alice", "text": "最新的问题是什么？", "outgoing": False},
                    {"id": 21, "sender_name": "Bob", "text": "前一条讨论", "outgoing": False},
                ],
            }

        async def fake_group_profile(_group_link):
            return {"style": "业务交流", "tone": "自然"}

        async def fake_generate(prompt, *, scenario, max_tokens, timeout_seconds):
            prompts.append(prompt)
            assert scenario == "general"
            assert max_tokens == 300
            assert timeout_seconds == 60
            return "这是生成的预览内容。"

        monkeypatch.setattr(app_api, "preview_asset_group_message_group_chat", fake_chat_preview)
        monkeypatch.setattr(app_api, "fetch_group_profile", fake_group_profile)
        monkeypatch.setattr(app_api, "generate_ai_text", fake_generate)

        base_payload = {
            "account_id": 12,
            "group_link": "example_group",
            "group_name": "示例交流群",
            "preview_type": "reply",
            "persona": {
                "nickname": "未保存的小林",
                "gender": "女",
                "age": 29,
                "city": "杭州",
                "occupation": "电商运营",
                "personality_tags": ["外向健谈", "热心"],
                "speaking_style": "友好、简洁，多用短句。",
                "interaction_principles": "优先回答群友问题，不连续刷屏。",
                "allow_product_mention": False,
            },
            "group_engagement_config": {
                "context_message_limit": 20,
                "ai_knowledge_base_source": "custom",
                "ai_knowledge_base": "退款申请需要提供订单号。",
            },
        }
        reply = await app_api.preview_group_engagement_persona_effect(
            app_api.GroupEngagementPersonaPreviewPayload(**base_payload)
        )
        assert reply["ok"] is True
        assert reply["preview_type"] == "reply"
        assert reply["text"] == "这是生成的预览内容。"
        assert reply["source_message"]["text"] == "最新的问题是什么？"
        assert "未保存的小林" in prompts[0]
        assert "退款申请需要提供订单号" in prompts[0]
        assert prompts[0].index("前一条讨论") < prompts[0].index("最新的问题是什么")

        proactive_payload = {**base_payload, "preview_type": "proactive"}
        proactive = await app_api.preview_group_engagement_persona_effect(
            app_api.GroupEngagementPersonaPreviewPayload(**proactive_payload)
        )
        assert proactive["ok"] is True
        assert proactive["preview_type"] == "proactive"
        assert proactive["source_message"] is None
        assert "不要假装回复某个具体用户" in prompts[1]

    asyncio.run(run_test())


def test_persona_effect_preview_retries_incomplete_text(monkeypatch):
    async def run_test():
        calls: list[tuple[str, int]] = []

        async def fake_chat_preview(_payload):
            return {
                "ok": True,
                "group_name": "示例交流群",
                "items": [{"sender_name": "Alice", "text": "最近在折腾什么？", "outgoing": False}],
            }

        async def fake_generate(prompt, *, scenario, max_tokens, timeout_seconds):
            calls.append((prompt, max_tokens))
            assert timeout_seconds == 60
            return "天天折腾这些新轮子、换" if len(calls) == 1 else "别急着换，先把现在这套跑稳了再说。"

        async def fake_group_profile(_group_link):
            return {}

        monkeypatch.setattr(app_api, "preview_asset_group_message_group_chat", fake_chat_preview)
        monkeypatch.setattr(app_api, "fetch_group_profile", fake_group_profile)
        monkeypatch.setattr(app_api, "generate_ai_text", fake_generate)

        result = await app_api.preview_group_engagement_persona_effect(
            app_api.GroupEngagementPersonaPreviewPayload(
                account_id=12,
                group_link="example_group",
                preview_type="proactive",
                persona={
                    "nickname": "小林",
                    "speaking_style": "自然、简洁。",
                    "interaction_principles": "不连续刷屏。",
                },
                group_engagement_config={"ai_knowledge_base_source": "custom"},
            )
        )

        assert result["ok"] is True
        assert result["text"] == "别急着换，先把现在这套跑稳了再说。"
        assert [max_tokens for _, max_tokens in calls] == [300, 500]
        assert "上一版预览不完整，或包含模型拒绝/异常提示" in calls[1][0]

    asyncio.run(run_test())


def test_persona_effect_preview_shows_blocked_for_ai_refusal(monkeypatch):
    async def run_test():
        calls: list[tuple[str, int]] = []

        async def fake_chat_preview(_payload):
            return {
                "ok": True,
                "group_name": "示例交流群",
                "items": [{"sender_name": "Alice", "text": "能帮忙看看吗？", "outgoing": False}],
            }

        async def fake_generate(prompt, *, scenario, max_tokens, timeout_seconds):
            calls.append((prompt, max_tokens))
            assert timeout_seconds == 60
            return "The prompt could not be submitted. The prompt contains sensitive words that violate Google's Generative AI Prohibited Use policy. Try rephrasing the prompt."

        async def fake_group_profile(_group_link):
            return {}

        monkeypatch.setattr(app_api, "preview_asset_group_message_group_chat", fake_chat_preview)
        monkeypatch.setattr(app_api, "fetch_group_profile", fake_group_profile)
        monkeypatch.setattr(app_api, "generate_ai_text", fake_generate)

        result = await app_api.preview_group_engagement_persona_effect(
            app_api.GroupEngagementPersonaPreviewPayload(
                account_id=12,
                group_link="example_group",
                preview_type="reply",
                persona={
                    "nickname": "小林",
                    "speaking_style": "自然、简洁。",
                    "interaction_principles": "不连续刷屏。",
                },
                group_engagement_config={"ai_knowledge_base_source": "custom"},
            )
        )

        assert result["ok"] is True
        assert result["delivery_status"] == "blocked"
        assert result["text"] == ""
        assert "不会发送到群组" in result["status_message"]
        assert [max_tokens for _, max_tokens in calls] == [300, 500]

    asyncio.run(run_test())


def test_proactive_can_join_natural_chat_without_knowledge_and_dedupes_context(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "proactive.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        monkeypatch.setattr(group_engagement_runtime, "DB_PATH", db_path)
        await app_db.initialize_database()

        worker = group_engagement_runtime.GroupEngagementWorker(1, object())
        worker.config = {"daily_proactive_limit": 1, "auto_send_enabled": True}

        context_loads = 0

        async def load_context(_target_id):
            nonlocal context_loads
            context_loads += 1
            context = [
                {"direction": "incoming", "sender_name": "A", "text": "消息一", "tg_message_id": "1"},
                {"direction": "incoming", "sender_name": "B", "text": "消息二", "tg_message_id": "2"},
                {"direction": "incoming", "sender_name": "C", "text": "消息三", "tg_message_id": "3"},
            ]
            if context_loads > 1:
                context.append({"direction": "outgoing", "sender_name": "AI客服", "text": "任务刚刚发出的消息", "tg_message_id": "4"})
            return context

        async def no_knowledge():
            return ""

        ai_calls = 0
        prompts: list[str] = []
        inserted: list[dict] = []

        async def generate_natural(prompt, **_kwargs):
            nonlocal ai_calls
            ai_calls += 1
            prompts.append(prompt)
            return '{"should_engage":true,"reason":"可以自然接话","draft_text":"这波讨论挺热闹的","confidence":0.88,"risk_level":"safe","knowledge_grounded":true,"contains_commercial_cta":false}'

        async def insert_opportunity(*_args, **_kwargs):
            inserted.append({"risk": _args[8], "status": _args[12]})
            return True

        monkeypatch.setattr(worker, "_load_context", load_context)
        monkeypatch.setattr(worker, "_knowledge_base", no_knowledge)
        monkeypatch.setattr(group_engagement_runtime, "generate_ai_text", generate_natural)
        monkeypatch.setattr(worker, "_insert_opportunity", insert_opportunity)

        target = {"id": 1, "account_id": 1, "group_link": "example", "group_name": "Example"}
        await worker._consider_proactive(target)
        await worker._consider_proactive(target)
        assert ai_calls == 1
        assert inserted == [{"risk": "safe", "status": "approved"}]
        assert "未配置；可以参与无事实主张的日常聊天" in prompts[0]

    asyncio.run(run_test())


async def _seed_group_asset(db_path: Path) -> tuple[int, int, int, str]:
    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute("INSERT INTO account_groups(name) VALUES ('AI CS')")
        group_id = int(cursor.lastrowid or 0)
        await cursor.close()
        cursor = await db.execute("INSERT INTO accounts(group_id, phone, display_name, status) VALUES (?, '+1001', '小A', 'online')", (group_id,))
        owner_id = int(cursor.lastrowid or 0)
        await cursor.close()
        cursor = await db.execute("INSERT INTO accounts(group_id, phone, display_name, status) VALUES (?, '+1002', '小B', 'online')", (group_id,))
        other_id = int(cursor.lastrowid or 0)
        await cursor.close()
        cursor = await db.execute(
            "INSERT INTO tg_resources(kind, link, display_link, title, tg_chat_id, member_count, availability, can_send_messages) VALUES ('group', 'ai_group', 'https://t.me/ai_group', 'AI Group', '10001', 88, 'can_send', 1)"
        )
        resource_id = int(cursor.lastrowid or 0)
        await cursor.close()
        await db.execute(
            "INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, title, link, member_count, status) VALUES (?, ?, '10001', 'AI Group', 'https://t.me/ai_group', 88, 'active')",
            (owner_id, resource_id),
        )
        await db.commit()
    return group_id, owner_id, other_id, "ai_group"


def test_group_engagement_target_validation_and_persona(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        group_id, owner_id, other_id, link = await _seed_group_asset(db_path)

        persona = await app_db.upsert_account_ai_persona(owner_id, {
            "brand_name": "Example",
            "assistant_name": "小A",
            "identity_text": "Example 的智能客服",
            "responsibilities": "回答跨境业务问题",
        })
        assert persona["ok"] is True
        assert persona["item"]["complete"] is True

        preview = await app_db.preview_group_engagement_targets({
            "account_group_ids": [group_id],
            "group_engagement_config": {"account_group_ids": [group_id]},
        })
        assert preview["total"] == 1
        assert preview["items"][0]["candidate_account_ids"] == [owner_id]
        assert preview["items"][0]["candidate_persona_status"][str(owner_id)] is True
        assert preview["items"][0]["candidate_persona_names"][str(owner_id)] == "小A"

        async def no_license_block():
            return None

        monkeypatch.setattr(app_db, "check_can_create_task", no_license_block)
        invalid = await app_db.create_group_engagement_task({
            "name": "invalid",
            "account_group_ids": [group_id],
            "targets": [{"group_link": link, "account_id": other_id}],
            "group_engagement_config": {"account_group_ids": [group_id]},
        })
        assert invalid["ok"] is False
        assert "未持有目标群" in invalid["message"]

        created = await app_db.create_group_engagement_task({
            "name": "AI engagement",
            "account_group_ids": [group_id],
            "targets": [{"group_link": link, "account_id": owner_id}],
            "group_engagement_config": {
                "account_group_ids": [group_id],
                "engagement_level": "active",
                "auto_send_confidence_threshold": 92,
                "allow_reply_reference": False,
                "allow_user_mention": False,
                "mandatory_reply_on_mention_or_reply": True,
            },
        })
        assert created["ok"] is True
        detail = await app_db.fetch_group_engagement_task_detail(created["id"])
        assert detail["targets"][0]["account_id"] == owner_id
        assert detail["targets"][0]["group_name"] == "AI Group"
        assert detail["targets"][0]["member_count"] == 88
        assert detail["targets"][0]["candidate_account_ids"] == [owner_id]
        assert detail["targets"][0]["candidate_persona_status"][str(owner_id)] is True
        assert detail["targets"][0]["candidate_persona_names"][str(owner_id)] == "小A"
        progress = await app_db.fetch_group_engagement_progress(created["id"])
        assert progress["targets"][0]["account_id"] == owner_id
        assert progress["targets"][0]["persona_name"] == "小A"
        assert progress["targets"][0]["inbound_message_count"] == 0
        assert progress["recent_decisions"] == []
        async with aiosqlite.connect(db_path) as db:
            target_id = int(progress["targets"][0]["id"])
            await db.execute(
                "INSERT INTO group_engagement_messages(task_id, target_id, account_id, tg_message_id, sender_id, sender_name, direction, text) VALUES (?, ?, ?, '101', '501', 'Alice', 'incoming', '最近有什么新消息？')",
                (created["id"], target_id, owner_id),
            )
            await app_db._append_event_log(
                db,
                level="info",
                event_type="group_engagement_reply_skipped",
                message="AI Group 本轮保持沉默：没有可补充的信息",
                details={"task_id": created["id"], "target_id": target_id},
            )
            await app_db._append_event_log(
                db,
                level="warning",
                event_type="group_engagement_analysis_failed",
                message="AI 群组互动分析失败：AI 余额不足，请充值后重试",
                details={"task_id": created["id"], "target_id": target_id, "error": "AI 余额不足"},
            )
            await db.commit()
        progress = await app_db.fetch_group_engagement_progress(created["id"])
        assert progress["targets"][0]["inbound_message_count"] == 1
        assert progress["recent_decisions"][0]["event_type"] == "group_engagement_analysis_failed"
        assert progress["recent_decisions"][0]["level"] == "warning"
        assert "余额不足" in progress["recent_decisions"][0]["message"]
        assert progress["recent_decisions"][0]["details"]["target_id"] == target_id
        assert progress["recent_decisions"][1]["event_type"] == "group_engagement_reply_skipped"
        updated = await app_db.update_group_engagement_task(created["id"], {
            "name": "AI engagement updated",
            "account_group_ids": [group_id],
            "targets": [{"group_link": link, "account_id": owner_id}],
            "group_engagement_config": {"account_group_ids": [group_id]},
        })
        assert updated["ok"] is True
        preserved = await app_db.fetch_group_engagement_progress(created["id"])
        assert preserved["targets"][0]["id"] == target_id
        assert preserved["targets"][0]["inbound_message_count"] == 1
        assert detail["group_engagement_config"]["allow_reply_reference"] is False
        assert detail["group_engagement_config"]["mandatory_reply_on_mention_or_reply"] is True
        assert detail["group_engagement_config"]["proactive_enabled"] is False
        assert detail["group_engagement_config"]["auto_send_enabled"] is False
        assert detail["group_engagement_config"]["analysis_interval_seconds"] == 300
        assert detail["group_engagement_config"]["engagement_level"] == "active"
        assert detail["group_engagement_config"]["auto_send_confidence_threshold"] == 92
        task_row = next(item for item in await app_db.fetch_tasks() if item["id"] == created["id"])
        assert task_row["category"] == "group_engagement"
        assert task_row["target_group_count"] == 1
        assert task_row["engagement_pending_review_count"] == 0

    asyncio.run(run_test())


def test_group_engagement_draft_preserves_targets_without_persona(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement-without-persona.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        group_id, owner_id, _, link = await _seed_group_asset(db_path)

        async def no_license_block():
            return None

        monkeypatch.setattr(app_db, "check_can_create_task", no_license_block)
        created = await app_db.create_group_engagement_task({
            "name": "Draft without persona",
            "account_group_ids": [group_id],
            "targets": [{"group_link": link, "account_id": owner_id}],
            "group_engagement_config": {"account_group_ids": [group_id]},
        })
        assert created["ok"] is True

        async with aiosqlite.connect(db_path) as db:
            persona_count = await (await db.execute(
                "SELECT COUNT(*) FROM account_ai_personas WHERE account_id = ?",
                (owner_id,),
            )).fetchone()
            saved_target = await (await db.execute(
                "SELECT group_link, account_id FROM group_engagement_targets WHERE task_id = ?",
                (created["id"],),
            )).fetchone()

        assert persona_count[0] == 0
        assert saved_target == (link, owner_id)

        detail = await app_db.fetch_group_engagement_task_detail(created["id"])
        assert detail["ok"] is True
        assert len(detail["targets"]) == 1
        assert detail["targets"][0]["group_link"] == link
        assert detail["targets"][0]["account_id"] == owner_id
        assert detail["targets"][0]["candidate_persona_status"][str(owner_id)] is False

    asyncio.run(run_test())


def test_group_engagement_runtime_skips_only_targets_with_incomplete_personas(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement-runtime-mixed.sqlite3"
        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                """
                CREATE TABLE group_engagement_targets (
                    id INTEGER PRIMARY KEY,
                    task_id INTEGER NOT NULL,
                    group_link TEXT NOT NULL,
                    group_name TEXT NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_message TEXT NOT NULL DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            await db.executemany(
                "INSERT INTO group_engagement_targets(id, task_id, group_link, group_name, account_id) VALUES (?, 1, ?, ?, ?)",
                [
                    (11, "complete_group", "Complete Group", 101),
                    (12, "incomplete_group", "Incomplete Group", 202),
                ],
            )
            await db.commit()

        monkeypatch.setattr(group_engagement_runtime, "DB_PATH", db_path)

        async def fetch_config(_task_id):
            return {"id": 1, "name": "Mixed personas"}

        async def fetch_persona(account_id):
            return {"ok": True, "item": {"complete": account_id == 101}}

        events = []

        async def log_event(level, event_type, message, details):
            events.append({"level": level, "event_type": event_type, "message": message, "details": details})

        statuses = []

        async def set_task_status(task_id, status, *, started=False):
            statuses.append((task_id, status, started))

        synced_bindings = []

        async def sync_bindings(_task_id, bindings):
            synced_bindings.extend(bindings)

        async def setup_target(_self, _target):
            return True

        async def finished_loop(_self):
            return None

        monkeypatch.setattr(group_engagement_runtime, "fetch_group_engagement_config", fetch_config)
        monkeypatch.setattr(group_engagement_runtime, "fetch_account_ai_persona", fetch_persona)
        monkeypatch.setattr(group_engagement_runtime, "_log_event", log_event)
        monkeypatch.setattr(task_runtime, "_set_task_status_row", set_task_status)
        monkeypatch.setattr(task_runtime, "_sync_runtime_bindings", sync_bindings)
        monkeypatch.setattr(group_engagement_runtime.GroupEngagementWorker, "_setup_target", setup_target)
        monkeypatch.setattr(group_engagement_runtime.GroupEngagementWorker, "_sender_loop", finished_loop)
        monkeypatch.setattr(group_engagement_runtime.GroupEngagementWorker, "_proactive_loop", finished_loop)
        monkeypatch.setattr(group_engagement_runtime.GroupEngagementWorker, "_recovery_loop", finished_loop)

        worker = group_engagement_runtime.GroupEngagementWorker(1, object())
        assert await worker.start() is True
        assert [int(item["id"]) for item in worker.targets] == [11]
        assert [binding.group_link for binding in synced_bindings] == ["complete_group"]
        assert statuses[-1] == (1, "running", True)

        async with aiosqlite.connect(db_path) as db:
            skipped = await (await db.execute(
                "SELECT status, error_message FROM group_engagement_targets WHERE id = 12"
            )).fetchone()
        assert skipped[0] == "persona_incomplete"
        assert "已跳过" in skipped[1]
        assert any(item["event_type"] == "group_engagement_persona_targets_skipped" for item in events)

    asyncio.run(run_test())


def test_group_engagement_runtime_pauses_when_all_personas_are_incomplete(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement-runtime-all-incomplete.sqlite3"
        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                """
                CREATE TABLE group_engagement_targets (
                    id INTEGER PRIMARY KEY,
                    task_id INTEGER NOT NULL,
                    group_link TEXT NOT NULL,
                    group_name TEXT NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_message TEXT NOT NULL DEFAULT '',
                    updated_at TEXT
                )
                """
            )
            await db.executemany(
                "INSERT INTO group_engagement_targets(id, task_id, group_link, group_name, account_id) VALUES (?, 1, ?, ?, ?)",
                [(21, "group_one", "Group One", 201), (22, "group_two", "Group Two", 202)],
            )
            await db.commit()

        monkeypatch.setattr(group_engagement_runtime, "DB_PATH", db_path)

        async def fetch_config(_task_id):
            return {"id": 1, "name": "Incomplete personas"}

        async def fetch_persona(_account_id):
            return {"ok": True, "item": {"complete": False}}

        events = []

        async def log_event(level, event_type, message, details):
            events.append({"level": level, "event_type": event_type, "message": message, "details": details})

        statuses = []

        async def set_task_status(task_id, status, *, started=False):
            statuses.append((task_id, status, started))

        monkeypatch.setattr(group_engagement_runtime, "fetch_group_engagement_config", fetch_config)
        monkeypatch.setattr(group_engagement_runtime, "fetch_account_ai_persona", fetch_persona)
        monkeypatch.setattr(group_engagement_runtime, "_log_event", log_event)
        monkeypatch.setattr(task_runtime, "_set_task_status_row", set_task_status)

        worker = group_engagement_runtime.GroupEngagementWorker(1, object())
        assert await worker.start() is False
        assert worker.targets == []
        assert statuses[-1] == (1, "paused", False)

        async with aiosqlite.connect(db_path) as db:
            rows = await (await db.execute(
                "SELECT status, error_message FROM group_engagement_targets ORDER BY id"
            )).fetchall()
        assert [row[0] for row in rows] == ["persona_incomplete", "persona_incomplete"]
        assert all("已跳过" in row[1] for row in rows)
        assert events[-1]["event_type"] == "group_engagement_persona_missing"

    asyncio.run(run_test())


def test_persona_save_activates_skipped_targets_in_running_task(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement-persona-refresh.sqlite3"
        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                """
                CREATE TABLE group_engagement_targets (
                    id INTEGER PRIMARY KEY,
                    task_id INTEGER NOT NULL,
                    group_link TEXT NOT NULL,
                    group_name TEXT NOT NULL,
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'persona_incomplete'
                )
                """
            )
            await db.execute(
                "INSERT INTO group_engagement_targets(id, task_id, group_link, group_name, account_id) VALUES (31, 1, 'new_group', 'New Group', 202)"
            )
            await db.commit()

        monkeypatch.setattr(group_engagement_runtime, "DB_PATH", db_path)

        async def fetch_persona(_account_id):
            return {"ok": True, "item": {"complete": True, "nickname": "New Persona"}}

        bound = []
        setup = []
        events = []

        async def upsert_binding(task_id, group, account_id):
            bound.append((task_id, group.group_link, account_id))

        async def setup_target(_self, target):
            setup.append(int(target["id"]))
            return True

        async def log_event(level, event_type, message, details):
            events.append((level, event_type, message, details))

        monkeypatch.setattr(group_engagement_runtime, "fetch_account_ai_persona", fetch_persona)
        monkeypatch.setattr(task_runtime, "_upsert_runtime_binding", upsert_binding)
        monkeypatch.setattr(group_engagement_runtime.GroupEngagementWorker, "_setup_target", setup_target)
        monkeypatch.setattr(group_engagement_runtime, "_log_event", log_event)

        worker = group_engagement_runtime.GroupEngagementWorker(1, object())
        worker.status = "running"
        result = await worker.refresh_account_persona(202)

        assert result == {"target_count": 1, "activated_count": 1}
        assert [int(item["id"]) for item in worker.targets] == [31]
        assert bound == [(1, "new_group", 202)]
        assert setup == [31]
        assert events[-1][1] == "group_engagement_persona_refreshed"

    asyncio.run(run_test())


def test_persona_save_notifies_running_group_engagement_runtime(monkeypatch):
    async def run_test():
        refresh_calls = []

        async def save_persona(account_id, payload):
            return {"ok": True, "item": {"account_id": account_id, **payload}}

        class RuntimeManager:
            async def refresh_group_engagement_persona(self, account_id):
                refresh_calls.append(account_id)
                return {"task_count": 1, "target_count": 2, "activated_count": 1}

        monkeypatch.setattr(app_api, "upsert_account_ai_persona", save_persona)
        monkeypatch.setattr(task_runtime, "get_task_runtime_manager", lambda: RuntimeManager())

        result = await app_api.put_account_ai_persona(
            202,
            app_api.AccountAiPersonaPayload(
                nickname="小新",
                speaking_style="简洁自然",
                interaction_principles="先理解上下文再回复",
            ),
        )

        assert result["ok"] is True
        assert result["runtime_refresh"] == {
            "account_count": 1,
            "failed_account_count": 0,
            "task_count": 1,
            "target_count": 2,
            "activated_count": 1,
        }
        assert refresh_calls == [202]

    asyncio.run(run_test())


def test_runtime_manager_refreshes_persona_across_running_tasks():
    async def run_test():
        class Worker:
            status = "running"

            def __init__(self, target_count, activated_count):
                self.target_count = target_count
                self.activated_count = activated_count
                self.calls = []

            async def refresh_account_persona(self, account_id):
                self.calls.append(account_id)
                return {"target_count": self.target_count, "activated_count": self.activated_count}

        active_one = Worker(2, 1)
        active_two = Worker(1, 0)
        paused = Worker(4, 4)
        paused.status = "paused"
        manager = object.__new__(task_runtime.TaskRuntimeManager)
        manager._workers = {1: active_one, 2: active_two, 3: paused}

        result = await manager.refresh_group_engagement_persona(202)

        assert result == {"task_count": 2, "target_count": 3, "activated_count": 1}
        assert active_one.calls == [202]
        assert active_two.calls == [202]
        assert paused.calls == []

    asyncio.run(run_test())


def test_group_engagement_update_preserves_running_status(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement-status.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        group_id, owner_id, _, link = await _seed_group_asset(db_path)

        async def no_license_block():
            return None

        monkeypatch.setattr(app_db, "check_can_create_task", no_license_block)
        created = await app_db.create_group_engagement_task({
            "name": "Running engagement",
            "account_group_ids": [group_id],
            "targets": [{"group_link": link, "account_id": owner_id}],
            "group_engagement_config": {"account_group_ids": [group_id]},
        })
        assert created["ok"] is True

        async with aiosqlite.connect(db_path) as db:
            await db.execute("UPDATE tasks SET status = 'running' WHERE id = ?", (created["id"],))
            await db.execute("UPDATE group_engagement_targets SET status = 'monitoring' WHERE task_id = ?", (created["id"],))
            await db.commit()

        updated = await app_db.update_group_engagement_task(created["id"], {
            "name": "Running engagement updated",
            "account_group_ids": [group_id],
            "targets": [{"group_link": link, "account_id": owner_id}],
            "group_engagement_config": {"account_group_ids": [group_id]},
        }, "draft")
        assert updated["ok"] is True

        task_row = next(item for item in await app_db.fetch_tasks() if item["id"] == created["id"])
        assert task_row["name"] == "Running engagement updated"
        assert task_row["status"] == "running"
        progress = await app_db.fetch_group_engagement_progress(created["id"])
        assert progress["targets"][0]["status"] == "monitoring"

    asyncio.run(run_test())


def test_group_engagement_config_only_update_allows_stale_existing_target(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement-stale-target.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        group_id, owner_id, _, link = await _seed_group_asset(db_path)

        async def no_license_block():
            return None

        monkeypatch.setattr(app_db, "check_can_create_task", no_license_block)
        created = await app_db.create_group_engagement_task({
            "name": "Stale target",
            "account_group_ids": [group_id],
            "targets": [{"group_link": link, "account_id": owner_id}],
            "group_engagement_config": {"account_group_ids": [group_id]},
        })
        assert created["ok"] is True

        async with aiosqlite.connect(db_path) as db:
            target = await (await db.execute(
                "SELECT id FROM group_engagement_targets WHERE task_id = ?",
                (created["id"],),
            )).fetchone()
            target_id = int(target[0])
            await db.execute(
                "UPDATE group_engagement_targets SET status = 'exception', error_message = 'account disconnected' WHERE id = ?",
                (target_id,),
            )
            await db.execute("DELETE FROM account_joined_groups WHERE account_id = ?", (owner_id,))
            await db.commit()

        updated = await app_db.update_group_engagement_task(created["id"], {
            "name": "Stale target",
            "account_group_ids": [group_id],
            "targets": [{"group_link": link, "account_id": owner_id}],
            "group_engagement_config": {
                "account_group_ids": [group_id],
                "allow_reply_reference": True,
                "allow_user_mention": True,
            },
        })

        assert updated["ok"] is True
        detail = await app_db.fetch_group_engagement_task_detail(created["id"])
        assert detail["group_engagement_config"]["allow_reply_reference"] is True
        assert detail["group_engagement_config"]["allow_user_mention"] is True
        assert detail["targets"][0]["id"] == target_id
        assert detail["targets"][0]["status"] == "exception"
        assert detail["targets"][0]["error_message"] == "account disconnected"

    asyncio.run(run_test())


def test_running_group_engagement_target_can_rebind_and_remove(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement-live-targets.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        group_id, owner_id, other_id, link = await _seed_group_asset(db_path)

        async with aiosqlite.connect(db_path) as db:
            resource_id = int((await (await db.execute("SELECT id FROM tg_resources WHERE link = ?", (link,))).fetchone())[0])
            await db.execute(
                "INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, title, link, member_count, status) VALUES (?, ?, '10001', 'AI Group', 'https://t.me/ai_group', 88, 'active')",
                (other_id, resource_id),
            )
            cursor = await db.execute(
                "INSERT INTO tg_resources(kind, link, display_link, title, tg_chat_id, member_count, availability, can_send_messages) VALUES ('group', 'ai_group_2', 'https://t.me/ai_group_2', 'AI Group 2', '10002', 66, 'can_send', 1)"
            )
            second_resource_id = int(cursor.lastrowid or 0)
            await cursor.close()
            await db.execute(
                "INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, title, link, member_count, status) VALUES (?, ?, '10002', 'AI Group 2', 'https://t.me/ai_group_2', 66, 'active')",
                (owner_id, second_resource_id),
            )
            await db.commit()

        for account_id, nickname in ((owner_id, "小A"), (other_id, "小B")):
            saved = await app_db.upsert_account_ai_persona(account_id, {
                "nickname": nickname,
                "speaking_style": "自然简洁",
                "interaction_principles": "理解上下文后再回复",
            })
            assert saved["ok"] is True

        async def no_license_block():
            return None

        monkeypatch.setattr(app_db, "check_can_create_task", no_license_block)
        created = await app_db.create_group_engagement_task({
            "name": "Live targets",
            "account_group_ids": [group_id],
            "targets": [
                {"group_link": link, "account_id": owner_id},
                {"group_link": "ai_group_2", "account_id": owner_id},
            ],
            "group_engagement_config": {"account_group_ids": [group_id]},
        })
        assert created["ok"] is True
        async with aiosqlite.connect(db_path) as db:
            await db.execute("UPDATE tasks SET status = 'running' WHERE id = ?", (created["id"],))
            rows = await (await db.execute("SELECT id, group_link FROM group_engagement_targets WHERE task_id = ? ORDER BY id", (created["id"],))).fetchall()
            first_target_id = int(next(row[0] for row in rows if row[1] == link))
            second_target_id = int(next(row[0] for row in rows if row[1] == "ai_group_2"))
            await db.execute(
                "INSERT INTO group_engagement_opportunities(task_id, target_id, account_id, status) VALUES (?, ?, ?, 'pending_review')",
                (created["id"], first_target_id, owner_id),
            )
            await db.commit()

        rebound = await app_db.update_running_group_engagement_target_account(created["id"], first_target_id, other_id)
        assert rebound["ok"] is True
        assert rebound["previous_account_id"] == owner_id
        async with aiosqlite.connect(db_path) as db:
            target = await (await db.execute("SELECT account_id, status FROM group_engagement_targets WHERE id = ?", (first_target_id,))).fetchone()
            opportunity = await (await db.execute("SELECT status FROM group_engagement_opportunities WHERE target_id = ?", (first_target_id,))).fetchone()
            task = await (await db.execute("SELECT account_ids FROM tasks WHERE id = ?", (created["id"],))).fetchone()
        assert tuple(target) == (other_id, "pending")
        assert opportunity[0] == "expired"
        assert set(app_db._json_load_list(task[0])) == {owner_id, other_id}

        removed = await app_db.delete_running_group_engagement_target(created["id"], second_target_id)
        assert removed["ok"] is True
        progress = await app_db.fetch_group_engagement_progress(created["id"])
        assert [item["id"] for item in progress["targets"]] == [first_target_id]
        last_target = await app_db.delete_running_group_engagement_target(created["id"], first_target_id)
        assert last_target["ok"] is False
        assert "至少要保留一个" in last_target["message"]

    asyncio.run(run_test())


def test_same_account_can_bind_different_personas_per_target(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement-target-personas.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        group_id, owner_id, _, first_link = await _seed_group_asset(db_path)

        async with aiosqlite.connect(db_path) as db:
            cursor = await db.execute(
                "INSERT INTO tg_resources(kind, link, display_link, title, tg_chat_id, member_count, availability, can_send_messages) VALUES ('group', 'ai_group_2', 'https://t.me/ai_group_2', 'AI Group 2', '10002', 66, 'can_send', 1)"
            )
            second_resource_id = int(cursor.lastrowid or 0)
            await cursor.close()
            await db.execute(
                "INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, title, link, member_count, status) VALUES (?, ?, '10002', 'AI Group 2', 'https://t.me/ai_group_2', 66, 'active')",
                (owner_id, second_resource_id),
            )
            await db.commit()

        presets = (await app_db.fetch_ai_persona_presets())["items"]
        tech = next(item for item in presets if item["builtin_key"] == "tech_expert")
        crypto = next(item for item in presets if item["builtin_key"] == "crypto_trader")
        russian = next(item for item in presets if item["builtin_key"] == "russian_tg_regular")

        async def no_license_block():
            return None

        monkeypatch.setattr(app_db, "check_can_create_task", no_license_block)
        created = await app_db.create_group_engagement_task({
            "name": "Per-target personas",
            "account_group_ids": [group_id],
            "targets": [
                {"group_link": first_link, "account_id": owner_id, "persona_preset_id": tech["id"]},
                {"group_link": "ai_group_2", "account_id": owner_id, "persona_preset_id": crypto["id"]},
            ],
            "group_engagement_config": {"account_group_ids": [group_id]},
        })
        assert created["ok"] is True

        progress = await app_db.fetch_group_engagement_progress(created["id"])
        targets = {item["group_link"]: item for item in progress["targets"]}
        first_target = targets[first_link]
        second_target = targets["ai_group_2"]
        assert first_target["account_id"] == second_target["account_id"] == owner_id
        assert first_target["persona_preset_id"] == tech["id"]
        assert second_target["persona_preset_id"] == crypto["id"]
        assert first_target["persona_name"] == tech["nickname"]
        assert second_target["persona_name"] == crypto["nickname"]

        first_persona = await app_db.fetch_group_engagement_target_persona(first_target["id"], owner_id)
        second_persona = await app_db.fetch_group_engagement_target_persona(second_target["id"], owner_id)
        assert first_persona["item"]["preset_id"] == tech["id"]
        assert second_persona["item"]["preset_id"] == crypto["id"]
        assert first_persona["item"]["nickname"] != second_persona["item"]["nickname"]

        async with aiosqlite.connect(db_path) as db:
            await db.executemany(
                "INSERT INTO group_engagement_opportunities(task_id, target_id, account_id, status) VALUES (?, ?, ?, 'pending_review')",
                [
                    (created["id"], first_target["id"], owner_id),
                    (created["id"], second_target["id"], owner_id),
                ],
            )
            await db.commit()

        rebound = await app_db.bind_group_engagement_target_persona_preset(
            created["id"], first_target["id"], russian["id"]
        )
        assert rebound["ok"] is True
        assert rebound["item"]["persona_preset_id"] == russian["id"]

        async with aiosqlite.connect(db_path) as db:
            opportunity_rows = await (await db.execute(
                "SELECT target_id, status FROM group_engagement_opportunities WHERE task_id = ? ORDER BY target_id",
                (created["id"],),
            )).fetchall()
        statuses = {int(row[0]): str(row[1]) for row in opportunity_rows}
        assert statuses[first_target["id"]] == "expired"
        assert statuses[second_target["id"]] == "pending_review"

        refreshed_first = await app_db.fetch_group_engagement_target_persona(first_target["id"], owner_id)
        unchanged_second = await app_db.fetch_group_engagement_target_persona(second_target["id"], owner_id)
        assert refreshed_first["item"]["preset_id"] == russian["id"]
        assert unchanged_second["item"]["preset_id"] == crypto["id"]

    asyncio.run(run_test())


def test_running_group_engagement_worker_reloads_changed_targets(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement-runtime-target-reload.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        monkeypatch.setattr(group_engagement_runtime, "DB_PATH", db_path)
        monkeypatch.setattr(task_runtime, "DB_PATH", db_path)
        await app_db.initialize_database()
        async with aiosqlite.connect(db_path) as db:
            await db.executemany(
                "INSERT INTO group_engagement_targets(id, task_id, group_link, group_name, account_id) VALUES (?, 1, ?, ?, ?)",
                [(1, "group_one", "Group One", 20), (2, "group_two", "Group Two", 20)],
            )
            await db.executemany(
                "INSERT INTO task_runtime_bindings(task_id, group_link, group_name, account_id) VALUES (1, ?, ?, ?)",
                [("group_one", "Group One", 10), ("group_removed", "Removed", 10)],
            )
            await db.commit()

        async def complete_persona(_account_id):
            return {"ok": True, "item": {"complete": True}}

        setup_ids = []

        async def setup_target(target):
            setup_ids.append(int(target["id"]))
            return True

        monkeypatch.setattr(group_engagement_runtime, "fetch_account_ai_persona", complete_persona)
        worker = group_engagement_runtime.GroupEngagementWorker(1, object())
        worker.status = "running"
        worker.targets = [
            {"id": 1, "task_id": 1, "group_link": "group_one", "group_name": "Group One", "account_id": 10},
            {"id": 3, "task_id": 1, "group_link": "group_removed", "group_name": "Removed", "account_id": 10},
        ]
        monkeypatch.setattr(worker, "_setup_target", setup_target)

        result = await worker.reload_targets()
        assert result == {"ok": True, "changed_count": 1, "added_count": 1, "removed_count": 1, "monitoring_count": 2}
        assert setup_ids == [1, 2]
        assert [(item["id"], item["account_id"]) for item in worker.targets] == [(1, 20), (2, 20)]
        async with aiosqlite.connect(db_path) as db:
            bindings = await (await db.execute("SELECT group_link, account_id FROM task_runtime_bindings WHERE task_id = 1 ORDER BY group_link")).fetchall()
        assert [tuple(row) for row in bindings] == [("group_one", 20), ("group_two", 20)]

    asyncio.run(run_test())


def test_ai_persona_presets_can_be_created_updated_and_deleted(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "persona-presets.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()

        payload = {
            "name": "热心群友",
            "nickname": "小林",
            "gender": "女",
            "age": 29,
            "city": "杭州",
            "occupation": "电商运营",
            "personality_tags": ["外向健谈", "热心"],
            "speaking_style": "自然、简短，偶尔使用语气词。",
            "emoji_frequency": "occasionally",
            "reply_length": "short",
            "background": "做过几年电商和社群运营。",
            "interests": ["电商", "效率工具"],
            "expertise_tags": ["社群运营"],
            "current_focus": "研究工作流自动化",
            "allow_product_mention": False,
            "lead_style": "when_asked",
            "lead_principles": "不硬推，不使用绝对化用语。",
            "interaction_principles": "优先正常参与话题，不连续刷屏。",
            "prohibited_behaviors": ["不连续刷屏", "不在无关话题硬插产品"],
            "special_restrictions": "不讨论未经核实的价格。",
        }
        created = await app_db.create_ai_persona_preset(payload)
        assert created["ok"] is True
        preset_id = int(created["item"]["id"])

        async with aiosqlite.connect(db_path) as db:
            await db.executemany(
                "INSERT INTO accounts(id, phone, display_name) VALUES (?, ?, ?)",
                [(101, "+101", "绑定账号 A"), (102, "+102", "绑定账号 B"), (103, "+103", "独立账号")],
            )
            await db.commit()
        assert (await app_db.upsert_account_ai_persona(101, {**payload, "preset_id": preset_id}))["ok"] is True
        assert (await app_db.upsert_account_ai_persona(102, {**payload, "preset_id": preset_id}))["ok"] is True
        assert (await app_db.upsert_account_ai_persona(103, {**payload, "speaking_style": "保持独立"}))["ok"] is True

        account_update = await app_db.upsert_account_ai_persona(
            101,
            {**payload, "preset_id": preset_id, "speaking_style": "从绑定账号统一完善。"},
        )
        assert account_update["synced_account_ids"] == [101, 102]
        assert account_update["preset_item"]["speaking_style"] == "从绑定账号统一完善。"
        assert (await app_db.fetch_account_ai_persona(102))["item"]["speaking_style"] == "从绑定账号统一完善。"

        listed = await app_db.fetch_ai_persona_presets()
        custom_items = [item for item in listed["items"] if not item["builtin_key"]]
        assert [item["name"] for item in custom_items] == ["热心群友"]
        assert custom_items[0]["personality_tags"] == ["外向健谈", "热心"]
        assert custom_items[0]["allow_product_mention"] is False

        updated = await app_db.update_ai_persona_preset(preset_id, {**payload, "name": "通用群友人设", "speaking_style": "轻松、自然，可以少量吐槽。", "allow_product_mention": True})
        assert updated["ok"] is True
        assert updated["item"]["name"] == "通用群友人设"
        assert updated["item"]["speaking_style"] == "轻松、自然，可以少量吐槽。"
        assert updated["item"]["allow_product_mention"] is True
        assert updated["synced_account_ids"] == [101, 102]
        assert updated["synced_account_count"] == 2
        linked_a = (await app_db.fetch_account_ai_persona(101))["item"]
        linked_b = (await app_db.fetch_account_ai_persona(102))["item"]
        independent = (await app_db.fetch_account_ai_persona(103))["item"]
        assert linked_a["preset_id"] == preset_id
        assert linked_b["preset_id"] == preset_id
        assert linked_a["speaking_style"] == "轻松、自然，可以少量吐槽。"
        assert linked_b["allow_product_mention"] is True
        assert independent["preset_id"] is None
        assert independent["speaking_style"] == "保持独立"

        duplicate = await app_db.create_ai_persona_preset({**payload, "name": "通用群友人设"})
        assert duplicate["ok"] is False
        assert "同名" in duplicate["message"]

        deleted = await app_db.delete_ai_persona_preset(preset_id)
        assert deleted == {"ok": True, "deleted": 1, "unlinked_account_count": 2, "unlinked_target_count": 0}
        remaining = (await app_db.fetch_ai_persona_presets())["items"]
        assert {item["builtin_key"] for item in remaining} == {
            "tech_expert",
            "crypto_trader",
            "social_lifestyle_expert",
            "tg_veteran",
            "overseas_group_regular",
            "russian_tg_regular",
        }
        assert all(item["builtin_key"] for item in remaining)
        unlinked = (await app_db.fetch_account_ai_persona(101))["item"]
        assert unlinked["preset_id"] is None
        assert unlinked["speaking_style"] == "轻松、自然，可以少量吐槽。"

    asyncio.run(run_test())


def test_builtin_personas_are_seeded_editable_persistent_and_not_deletable(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "builtin-personas.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()

        listed = (await app_db.fetch_ai_persona_presets())["items"]
        by_key = {item["builtin_key"]: item for item in listed if item["builtin_key"]}
        assert set(by_key) == {
            "tech_expert",
            "crypto_trader",
            "social_lifestyle_expert",
            "tg_veteran",
            "overseas_group_regular",
            "russian_tg_regular",
        }
        assert by_key["tech_expert"]["nickname"] == "老码"
        assert by_key["crypto_trader"]["nickname"] == "昊哥"
        assert by_key["social_lifestyle_expert"]["nickname"] == "探花陈"
        assert by_key["tg_veteran"]["nickname"] == "老鬼"
        assert by_key["overseas_group_regular"]["nickname"] == "Alex Rivera"
        assert by_key["overseas_group_regular"]["city"].startswith("Lisbon, Portugal")
        assert "gonna" in by_key["overseas_group_regular"]["speaking_style"]
        assert by_key["russian_tg_regular"]["nickname"] == "Дима"
        assert by_key["russian_tg_regular"]["city"] == "Москва (Moscow)"
        assert "Нормально, живём потихоньку" in by_key["russian_tg_regular"]["speaking_style"]

        tech = by_key["tech_expert"]
        renamed = await app_db.update_ai_persona_preset(
            int(tech["id"]),
            {**tech, "name": "我的科技圈大神", "speaking_style": "修改后的表达方式。"},
        )
        assert renamed["ok"] is True

        await app_db.initialize_database()
        reloaded = (await app_db.fetch_ai_persona_presets())["items"]
        reloaded_tech = next(item for item in reloaded if item["builtin_key"] == "tech_expert")
        assert reloaded_tech["name"] == "我的科技圈大神"
        assert reloaded_tech["speaking_style"] == "修改后的表达方式。"

        refused = await app_db.delete_ai_persona_preset(int(reloaded_tech["id"]))
        assert refused["ok"] is False
        assert "不能删除" in refused["message"]

    asyncio.run(run_test())


def test_account_persona_binding_is_explicit_and_account_scoped(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "persona-binding.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()

        presets = (await app_db.fetch_ai_persona_presets())["items"]
        tech = next(item for item in presets if item["builtin_key"] == "tech_expert")
        crypto = next(item for item in presets if item["builtin_key"] == "crypto_trader")
        async with aiosqlite.connect(db_path) as db:
            await db.executemany(
                "INSERT INTO accounts(id, phone, display_name) VALUES (?, ?, ?)",
                [(301, "+301", "待绑定账号"), (302, "+302", "其他账号")],
            )
            await db.commit()

        assert (await app_db.fetch_account_ai_persona(301))["item"]["preset_id"] is None
        selected_only = (await app_db.fetch_ai_persona_presets())["items"]
        assert next(item for item in selected_only if item["id"] == crypto["id"])["bound_account_count"] == 0

        bound = await app_db.bind_account_ai_persona_preset(301, int(tech["id"]))
        assert bound["ok"] is True
        assert bound["item"]["preset_id"] == tech["id"]
        assert bound["item"]["nickname"] == tech["nickname"]
        assert (await app_db.fetch_account_ai_persona(302))["item"]["preset_id"] is None

        rebound = await app_db.bind_account_ai_persona_preset(301, int(crypto["id"]))
        assert rebound["ok"] is True
        assert rebound["item"]["preset_id"] == crypto["id"]
        assert rebound["item"]["nickname"] == crypto["nickname"]

    asyncio.run(run_test())


def test_target_persona_migration_backfills_account_default(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "target-persona-migration.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()

        tech = next(
            item for item in (await app_db.fetch_ai_persona_presets())["items"]
            if item["builtin_key"] == "tech_expert"
        )
        async with aiosqlite.connect(db_path) as db:
            await db.execute("INSERT INTO accounts(id, phone, display_name) VALUES (401, '+401', 'Legacy account')")
            await db.commit()
        assert (await app_db.bind_account_ai_persona_preset(401, int(tech["id"])))["ok"] is True

        async with aiosqlite.connect(db_path) as db:
            await db.execute("DROP TABLE group_engagement_targets")
            await db.execute(
                """
                CREATE TABLE group_engagement_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    tg_resource_id INTEGER,
                    group_link TEXT NOT NULL DEFAULT '',
                    display_link TEXT NOT NULL DEFAULT '',
                    group_name TEXT NOT NULL DEFAULT '',
                    tg_chat_id TEXT NOT NULL DEFAULT '',
                    account_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    last_inbound_at TEXT,
                    last_action_at TEXT,
                    last_proactive_at TEXT,
                    cooldown_until TEXT,
                    error_message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(task_id, group_link)
                )
                """
            )
            cursor = await db.execute(
                "INSERT INTO group_engagement_targets(task_id, group_link, group_name, account_id) VALUES (1, 'legacy_group', 'Legacy Group', 401)"
            )
            target_id = int(cursor.lastrowid or 0)
            await cursor.close()
            await db.commit()

        await app_db.initialize_database()

        async with aiosqlite.connect(db_path) as db:
            columns = {str(row[1]) for row in await (await db.execute("PRAGMA table_info(group_engagement_targets)")).fetchall()}
            target = await (await db.execute(
                "SELECT account_id, persona_preset_id FROM group_engagement_targets WHERE id = ?",
                (target_id,),
            )).fetchone()
        assert "persona_preset_id" in columns
        assert tuple(target) == (401, tech["id"])

        persona = await app_db.fetch_group_engagement_target_persona(target_id, 401)
        assert persona["ok"] is True
        assert persona["item"]["persona_source"] == "target"
        assert persona["item"]["preset_id"] == tech["id"]

    asyncio.run(run_test())


def test_persona_preset_migration_links_unchanged_matching_accounts(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "persona-preset-migration.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()

        payload = {
            "name": "科技圈小满",
            "nickname": "小满",
            "speaking_style": "自然分享科技圈见闻。",
            "interaction_principles": "围绕上下文参与讨论，不刷屏。",
        }
        preset = await app_db.create_ai_persona_preset(payload)
        preset_id = int(preset["item"]["id"])
        async with aiosqlite.connect(db_path) as db:
            await db.execute("INSERT INTO accounts(id, phone, display_name) VALUES (201, '+201', '旧绑定账号')")
            await db.commit()
        assert (await app_db.upsert_account_ai_persona(201, payload))["ok"] is True

        async with aiosqlite.connect(db_path) as db:
            await db.execute("DROP INDEX idx_account_ai_personas_preset")
            await db.execute("ALTER TABLE account_ai_personas DROP COLUMN preset_id")
            await db.commit()

        await app_db.initialize_database()
        migrated = (await app_db.fetch_account_ai_persona(201))["item"]
        assert migrated["preset_id"] == preset_id

    asyncio.run(run_test())


def test_persona_preset_update_refreshes_all_bound_runtimes(monkeypatch):
    async def run_test():
        refresh_calls = []

        async def update_preset(_preset_id, _payload):
            return {
                "ok": True,
                "item": {"id": 9, "name": "共享人设"},
                "synced_account_ids": [301, 302],
                "synced_account_count": 2,
            }

        class RuntimeManager:
            async def refresh_group_engagement_persona(self, account_id):
                refresh_calls.append(account_id)
                return {"task_count": 1, "target_count": 2, "activated_count": 0}

        monkeypatch.setattr(app_api, "update_ai_persona_preset", update_preset)
        monkeypatch.setattr(task_runtime, "get_task_runtime_manager", lambda: RuntimeManager())

        result = await app_api.put_ai_persona_preset(
            9,
            app_api.AiPersonaPresetPayload(
                name="共享人设",
                nickname="小满",
                speaking_style="自然分享科技圈见闻。",
                interaction_principles="围绕上下文参与讨论，不刷屏。",
            ),
        )

        assert refresh_calls == [301, 302]
        assert result["runtime_refresh"] == {
            "account_count": 2,
            "failed_account_count": 0,
            "task_count": 2,
            "target_count": 4,
            "activated_count": 0,
        }

    asyncio.run(run_test())


def test_runtime_backfills_recent_incoming_messages_in_chronological_order(monkeypatch, tmp_path):
    class Sender:
        def __init__(self, sender_id=501):
            self.id = sender_id
            self.username = "alice"
            self.first_name = "Alice"
            self.bot = False

    class Message:
        def __init__(self, message_id, text, *, out=False, sender_id=501):
            self.id = message_id
            self.message = text
            self.text = text
            self.out = out
            self.sender = Sender(sender_id)

        async def get_sender(self):
            return self.sender

    class Client:
        async def get_me(self):
            return Sender(9)

        async def iter_messages(self, _entity, limit):
            assert limit == 20
            for message in (
                Message(4, "自己的消息但 out 标记异常", sender_id=9),
                Message(3, "最新消息"),
                Message(2, "账号自己发送", out=True),
                Message(1, "较早消息"),
            ):
                yield message

    async def run_test():
        db_path = tmp_path / "backfill.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        monkeypatch.setattr(group_engagement_runtime, "DB_PATH", db_path)
        await app_db.initialize_database()
        async with aiosqlite.connect(db_path) as db:
            await db.execute("INSERT INTO tasks(id, name, category) VALUES (1, 'Backfill', 'group_engagement')")
            await db.execute("INSERT INTO group_engagement_targets(id, task_id, group_link, group_name, account_id) VALUES (1, 1, 'example', 'Example', 9)")
            await db.commit()

        stored: list[str] = []

        async def store_message(_target_id, _account_id, message_id, *_args):
            stored.append(message_id)
            return True

        async def ignore_log(*_args, **_kwargs):
            return None

        worker = group_engagement_runtime.GroupEngagementWorker(1, object())
        worker.config = {"context_message_limit": 20}
        monkeypatch.setattr(worker, "_store_message", store_message)
        monkeypatch.setattr(group_engagement_runtime, "_log_event", ignore_log)
        inserted = await worker._backfill_recent_messages(Client(), object(), {"id": 1, "account_id": 9, "group_link": "example", "group_name": "Example"})

        assert inserted == 2
        assert stored == ["1", "3"]

    asyncio.run(run_test())


def test_runtime_rejects_own_realtime_messages_before_analysis(monkeypatch):
    class Message:
        id = 55
        text = "账号自己刚发出的内容"
        out = True

    class Event:
        message = Message()
        out = False

        async def get_sender(self):
            raise AssertionError("自己的 outgoing 消息不应继续读取发送者")

    async def run_test():
        worker = group_engagement_runtime.GroupEngagementWorker(1, object())

        async def should_not_store(*_args, **_kwargs):
            raise AssertionError("自己的 outgoing 消息不应写入 incoming 消息记录")

        monkeypatch.setattr(worker, "_store_message", should_not_store)
        await worker._on_message(Event(), {"id": 1, "account_id": 9})

    asyncio.run(run_test())


def test_message_storage_never_keeps_task_sent_message_as_incoming(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "own-message-direction.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        monkeypatch.setattr(group_engagement_runtime, "DB_PATH", db_path)
        await app_db.initialize_database()
        async with aiosqlite.connect(db_path) as db:
            await db.execute("INSERT INTO tasks(id, name, category) VALUES (1, 'Own message', 'group_engagement')")
            await db.execute("INSERT INTO group_engagement_targets(id, task_id, group_link, group_name, account_id) VALUES (1, 1, 'example', 'Example', 9)")
            await db.commit()

        worker = group_engagement_runtime.GroupEngagementWorker(1, object())
        assert await worker._store_message(1, 9, "50", "9", "support", "Support", "outgoing", "自己发送") is True
        assert await worker._store_message(1, 9, "50", "9", "support", "Support", "incoming", "自己发送") is False

        assert await worker._store_message(1, 9, "60", "9", "support", "Support", "incoming", "竞态下先收到事件") is True
        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                "INSERT INTO group_engagement_opportunities(task_id, target_id, account_id, source_message_id, status) VALUES (1, 1, 9, '60', 'approved')"
            )
            await db.commit()
        assert await worker._store_message(1, 9, "60", "9", "support", "Support", "outgoing", "竞态下先收到事件") is True

        async with aiosqlite.connect(db_path) as db:
            rows = await (await db.execute(
                "SELECT tg_message_id, direction FROM group_engagement_messages ORDER BY tg_message_id"
            )).fetchall()
            opportunity = await (await db.execute(
                "SELECT status, error_message FROM group_engagement_opportunities WHERE source_message_id = '60'"
            )).fetchone()
        assert rows == [("50", "outgoing"), ("60", "outgoing")]
        assert opportunity[0] == "rejected"
        assert "自己的发言" in opportunity[1]

    asyncio.run(run_test())


class _RecoveryClient:
    def __init__(self):
        self.handlers = []

    def is_connected(self):
        return True

    async def get_entity(self, target):
        return f"entity:{target}"

    def add_event_handler(self, handler, builder):
        self.handlers.append((handler, builder))

    def remove_event_handler(self, handler, builder):
        if (handler, builder) in self.handlers:
            self.handlers.remove((handler, builder))

    async def iter_messages(self, _entity, limit):
        if False:
            yield limit


class _RecoveryPmListener:
    async def register_account(self, _account_id):
        return None


class _RecoveryManager:
    pm_listener = _RecoveryPmListener()


def test_runtime_recovers_exception_target_after_account_reconnect(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "target-recovery.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        monkeypatch.setattr(task_runtime, "DB_PATH", db_path)
        monkeypatch.setattr(group_engagement_runtime, "DB_PATH", db_path)
        await app_db.initialize_database()
        async with aiosqlite.connect(db_path) as db:
            await db.execute("INSERT INTO tasks(id, name, category) VALUES (81, 'Recovery', 'group_engagement')")
            await db.execute("INSERT INTO group_engagement_targets(id, task_id, group_link, group_name, account_id) VALUES (91, 81, 'example', 'Example', 9)")
            await db.execute("INSERT INTO task_runtime_bindings(task_id, group_link, group_name, account_id) VALUES (81, 'example', 'Example', 9)")
            await db.commit()

        ready = False
        client = _RecoveryClient()

        async def ensure_ready(*_args, **_kwargs):
            return {"ok": ready, "message": "Telegram 连接超时" if not ready else "账号运行时已就绪"}

        monkeypatch.setattr(group_engagement_runtime, "_ensure_account_runtime_ready", ensure_ready)
        original_clients = dict(app_db.TELEGRAM_CLIENTS)
        app_db.TELEGRAM_CLIENTS.pop(9, None)
        target = {"id": 91, "task_id": 81, "group_link": "example", "group_name": "Example", "account_id": 9}
        worker = group_engagement_runtime.GroupEngagementWorker(81, _RecoveryManager())
        worker.status = "running"
        worker.targets = [target]
        try:
            assert await worker._setup_target(target) is False
            async with aiosqlite.connect(db_path) as db:
                row = await (await db.execute("SELECT status, error_message FROM group_engagement_targets WHERE id = 91")).fetchone()
            assert row[0] == "exception"
            assert "15 秒后自动重试" in row[1]

            ready = True
            app_db.TELEGRAM_CLIENTS[9] = client
            await worker._recover_targets()
            async with aiosqlite.connect(db_path) as db:
                row = await (await db.execute("SELECT status, error_message FROM group_engagement_targets WHERE id = 91")).fetchone()
            assert row == ("monitoring", "")
            assert worker._target_clients[91] is client
            assert len(client.handlers) == 1

            await worker._recover_targets()
            assert len(client.handlers) == 1
        finally:
            worker._detach_target(91)
            app_db.TELEGRAM_CLIENTS.clear()
            app_db.TELEGRAM_CLIENTS.update(original_clients)

    asyncio.run(run_test())


def test_runtime_keeps_recovery_alive_when_every_target_starts_in_exception(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "all-targets-recovering.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        monkeypatch.setattr(task_runtime, "DB_PATH", db_path)
        monkeypatch.setattr(group_engagement_runtime, "DB_PATH", db_path)
        await app_db.initialize_database()
        async with aiosqlite.connect(db_path) as db:
            await db.execute("INSERT INTO tasks(id, name, category, behavior_mode, status) VALUES (82, 'Recovery', 'group_engagement', 'group_engagement', 'draft')")
            await db.execute("INSERT INTO group_engagement_task_configs(task_id) VALUES (82)")
            await db.execute("INSERT INTO accounts(id, phone, display_name, status) VALUES (10, '+1010', 'Recovery account', 'offline')")
            await db.execute("INSERT INTO account_ai_personas(account_id, assistant_name, identity_text, responsibilities) VALUES (10, 'AI', '智能客服', '群聊互动')")
            await db.execute("INSERT INTO group_engagement_targets(id, task_id, group_link, group_name, account_id) VALUES (92, 82, 'example', 'Example', 10)")
            await db.commit()

        async def unavailable(*_args, **_kwargs):
            return {"ok": False, "message": "Telegram 连接超时"}

        monkeypatch.setattr(group_engagement_runtime, "_ensure_account_runtime_ready", unavailable)
        worker = group_engagement_runtime.GroupEngagementWorker(82, _RecoveryManager())
        started = await worker.start()
        try:
            assert started is True
            assert worker.status == "running"
            assert worker._recovery_task is not None
            async with aiosqlite.connect(db_path) as db:
                task_row = await (await db.execute("SELECT status FROM tasks WHERE id = 82")).fetchone()
                target_row = await (await db.execute("SELECT status FROM group_engagement_targets WHERE id = 92")).fetchone()
            assert task_row[0] == "running"
            assert target_row[0] == "exception"
        finally:
            await worker.stop(final_status="stopped")

    asyncio.run(run_test())


def test_review_cannot_bypass_task_reply_and_mention_switches(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "review.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        group_id, owner_id, _, link = await _seed_group_asset(db_path)
        async with aiosqlite.connect(db_path) as db:
            task_cursor = await db.execute("INSERT INTO tasks(name, category, behavior_mode, account_ids) VALUES ('Review', 'group_engagement', 'group_engagement', ?)", (f"[{owner_id}]",))
            task_id = int(task_cursor.lastrowid or 0)
            await task_cursor.close()
            await db.execute("INSERT INTO group_engagement_task_configs(task_id, account_group_ids, allow_reply_reference, allow_user_mention) VALUES (?, ?, 0, 0)", (task_id, f"[{group_id}]"))
            target_cursor = await db.execute("INSERT INTO group_engagement_targets(task_id, group_link, group_name, account_id) VALUES (?, ?, 'AI Group', ?)", (task_id, link, owner_id))
            target_id = int(target_cursor.lastrowid or 0)
            await target_cursor.close()
            opportunity_cursor = await db.execute(
                "INSERT INTO group_engagement_opportunities(task_id, target_id, account_id, source_message_id, target_username, draft_text, status) VALUES (?, ?, ?, '55', 'alice', 'hello', 'pending_review')",
                (task_id, target_id, owner_id),
            )
            opportunity_id = int(opportunity_cursor.lastrowid or 0)
            await opportunity_cursor.close()
            await db.commit()

        result = await app_db.review_group_engagement_opportunity(task_id, opportunity_id, {
            "draft_text": "edited",
            "use_reply_reference": True,
            "use_user_mention": True,
        }, "approve")
        assert result["ok"] is True
        async with aiosqlite.connect(db_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute("SELECT * FROM group_engagement_opportunities WHERE id = ?", (opportunity_id,))).fetchone()
        assert row["status"] == "approved"
        assert row["risk_level"] == "reviewed"
        assert row["use_reply_reference"] == 0
        assert row["use_user_mention"] == 0

    asyncio.run(run_test())


def test_failed_opportunity_can_retry_with_another_joined_account(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "retry-with-fallback-account.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        group_id, owner_id, other_id, link = await _seed_group_asset(db_path)
        async with aiosqlite.connect(db_path) as db:
            resource_id = int((await (await db.execute("SELECT id FROM tg_resources WHERE link = ?", (link,))).fetchone())[0])
            await db.execute(
                "INSERT INTO account_joined_groups(account_id, tg_resource_id, tg_chat_id, title, link, member_count, status) VALUES (?, ?, '10001', 'AI Group', 'https://t.me/ai_group', 88, 'active')",
                (other_id, resource_id),
            )
            task_cursor = await db.execute(
                "INSERT INTO tasks(name, category, behavior_mode, account_ids, status) VALUES ('Retry', 'group_engagement', 'group_engagement', ?, 'running')",
                (f"[{owner_id}]",),
            )
            task_id = int(task_cursor.lastrowid or 0)
            await task_cursor.close()
            await db.execute(
                "INSERT INTO group_engagement_task_configs(task_id, account_group_ids) VALUES (?, ?)",
                (task_id, f"[{group_id}]"),
            )
            target_cursor = await db.execute(
                "INSERT INTO group_engagement_targets(task_id, tg_resource_id, group_link, group_name, account_id, status, error_message) VALUES (?, ?, ?, 'AI Group', ?, 'exception', '原账号发送失败')",
                (task_id, resource_id, link, owner_id),
            )
            target_id = int(target_cursor.lastrowid or 0)
            await target_cursor.close()
            opportunity_cursor = await db.execute(
                "INSERT INTO group_engagement_opportunities(task_id, target_id, account_id, draft_text, status, error_message) VALUES (?, ?, ?, '换账号重试', 'failed', '原账号受限')",
                (task_id, target_id, owner_id),
            )
            opportunity_id = int(opportunity_cursor.lastrowid or 0)
            await opportunity_cursor.close()
            await db.commit()

        listed = await app_db.fetch_group_engagement_opportunities(task_id)
        assert listed["items"][0]["retry_candidate_account_ids"] == [owner_id, other_id]

        retried = await app_db.review_group_engagement_opportunity(
            task_id,
            opportunity_id,
            {"draft_text": "换账号重试", "account_id": other_id},
            "retry",
        )
        assert retried == {"ok": True, "status": "approved", "account_id": other_id}
        relisted = await app_db.fetch_group_engagement_opportunities(task_id)
        assert relisted["items"][0]["sending_account_name"] == "小B"
        assert relisted["items"][0]["sending_account_phone"] == "+1002"
        async with aiosqlite.connect(db_path) as db:
            opportunity = await (await db.execute("SELECT account_id, status, error_message FROM group_engagement_opportunities WHERE id = ?", (opportunity_id,))).fetchone()
            target = await (await db.execute("SELECT account_id, status, error_message FROM group_engagement_targets WHERE id = ?", (target_id,))).fetchone()
        assert tuple(opportunity) == (other_id, "approved", "")
        assert tuple(target) == (owner_id, "monitoring", "")

    asyncio.run(run_test())


def test_group_engagement_opportunities_are_server_paginated(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement-opportunity-pagination.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()

        async with aiosqlite.connect(db_path) as db:
            await db.execute("INSERT INTO accounts(id, phone, display_name) VALUES (501, '+501', '分页账号')")
            await db.execute("INSERT INTO tasks(id, name, category, behavior_mode, account_ids) VALUES (91, 'Paged opportunities', 'group_engagement', 'group_engagement', '[501]')")
            cursor = await db.execute(
                "INSERT INTO group_engagement_targets(task_id, group_link, group_name, account_id) VALUES (91, 'paged_group', 'Paged Group', 501)"
            )
            target_id = int(cursor.lastrowid or 0)
            await cursor.close()
            await db.executemany(
                "INSERT INTO group_engagement_opportunities(task_id, target_id, account_id, draft_text, status) VALUES (91, ?, 501, ?, 'sent')",
                [(target_id, f"draft-{index}") for index in range(1, 46)],
            )
            await db.commit()

        first_page = await app_db.fetch_group_engagement_opportunities(91, page=1, page_size=20)
        assert first_page["total"] == 45
        assert first_page["page"] == 1
        assert first_page["page_size"] == 20
        assert len(first_page["items"]) == 20
        assert [item["draft_text"] for item in first_page["items"][:2]] == ["draft-45", "draft-44"]

        last_page = await app_db.fetch_group_engagement_opportunities(91, page=3, page_size=20)
        assert last_page["total"] == 45
        assert last_page["page"] == 3
        assert len(last_page["items"]) == 5
        assert [item["draft_text"] for item in last_page["items"]] == [
            "draft-5", "draft-4", "draft-3", "draft-2", "draft-1"
        ]

        clamped_page = await app_db.fetch_group_engagement_opportunities(91, page=99, page_size=20)
        assert clamped_page["page"] == 3
        assert len(clamped_page["items"]) == 5

    asyncio.run(run_test())


def test_group_engagement_opportunities_support_bulk_delete_and_clear(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement-opportunity-delete.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()

        async with aiosqlite.connect(db_path) as db:
            await db.execute("INSERT INTO tasks(id, name, category, behavior_mode) VALUES (93, 'Delete opportunities', 'group_engagement', 'group_engagement')")
            await db.execute("INSERT INTO tasks(id, name, category, behavior_mode) VALUES (94, 'Other opportunities', 'group_engagement', 'group_engagement')")
            await db.execute("INSERT INTO group_engagement_targets(id, task_id, group_link, group_name, account_id) VALUES (503, 93, 'delete_group', 'Delete Group', 1)")
            await db.execute("INSERT INTO group_engagement_targets(id, task_id, group_link, group_name, account_id) VALUES (504, 94, 'other_group', 'Other Group', 1)")
            await db.executemany(
                "INSERT INTO group_engagement_opportunities(id, task_id, target_id, account_id, draft_text) VALUES (?, 93, 503, 1, ?)",
                [(601, "one"), (602, "two"), (603, "three")],
            )
            await db.execute("INSERT INTO group_engagement_opportunities(id, task_id, target_id, account_id, draft_text) VALUES (604, 94, 504, 1, 'other')")
            await db.commit()

        deleted = await app_db.delete_group_engagement_opportunities(93, [601, 603, 604])
        assert deleted == {"ok": True, "deleted": 2}
        remaining = await app_db.fetch_group_engagement_opportunities(93)
        assert [item["id"] for item in remaining["items"]] == [602]
        other = await app_db.fetch_group_engagement_opportunities(94)
        assert [item["id"] for item in other["items"]] == [604]

        cleared = await app_db.clear_group_engagement_opportunities(93)
        assert cleared == {"ok": True, "deleted": 1}
        assert (await app_db.fetch_group_engagement_opportunities(93))["total"] == 0
        assert (await app_db.fetch_group_engagement_opportunities(94))["total"] == 1

    asyncio.run(run_test())


def test_group_engagement_opportunity_retention_keeps_latest_records(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement-opportunity-retention.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()

        async with aiosqlite.connect(db_path) as db:
            await db.execute("INSERT INTO tasks(id, name, category, behavior_mode) VALUES (95, 'Retained opportunities', 'group_engagement', 'group_engagement')")
            await db.execute("INSERT INTO group_engagement_task_configs(task_id) VALUES (95)")
            await db.execute("INSERT INTO group_engagement_targets(id, task_id, group_link, group_name, account_id) VALUES (505, 95, 'retain_group', 'Retain Group', 1)")
            await db.executemany(
                "INSERT INTO group_engagement_opportunities(task_id, target_id, account_id, draft_text, status) VALUES (95, 505, 1, ?, 'sent')",
                [(f"draft-{index}",) for index in range(1, 7)],
            )
            for index in range(1, 7):
                await app_db._append_event_log(
                    db,
                    level="info",
                    event_type="group_engagement_message_sent",
                    message=f"sent-{index}",
                    details={"task_id": 95, "opportunity_id": index},
                )
            await db.commit()

        await app_db.initialize_database()
        result = await app_db.update_group_engagement_opportunity_retention(95, 3)
        assert result == {"ok": True, "retention_limit": 3, "deleted": 3, "total": 3}
        retained = await app_db.fetch_group_engagement_opportunities(95)
        assert [item["draft_text"] for item in retained["items"]] == ["draft-6", "draft-5", "draft-4"]
        progress = await app_db.fetch_group_engagement_progress(95)
        assert progress["stats"]["total"] == 3
        assert progress["stats"]["sent"] == 3
        assert progress["stats"]["sent_total"] == 6
        task = next(item for item in await app_db.fetch_tasks() if item["id"] == 95)
        assert task["engagement_sent_count"] == 6

        config = await app_db.fetch_group_engagement_config(95)
        assert config["opportunity_retention_limit"] == 3
        unlimited = await app_db.update_group_engagement_opportunity_retention(95, 0)
        assert unlimited == {"ok": True, "retention_limit": 0, "deleted": 0, "total": 3}
        cleared = await app_db.clear_group_engagement_opportunities(95)
        assert cleared == {"ok": True, "deleted": 3}
        cleared_progress = await app_db.fetch_group_engagement_progress(95)
        assert cleared_progress["stats"]["total"] == 0
        assert cleared_progress["stats"]["sent"] == 0
        assert cleared_progress["stats"]["sent_total"] == 6

    asyncio.run(run_test())


def test_fetch_group_engagement_opportunities_marks_expired_as_not_sent(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "engagement-expired.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()
        async with aiosqlite.connect(db_path) as db:
            await db.execute("INSERT INTO tasks(id, name, category, behavior_mode, status) VALUES (92, 'Expired', 'group_engagement', 'group_engagement', 'running')")
            await db.execute("INSERT INTO accounts(id, phone, display_name, status) VALUES (502, '+1502', 'Expired account', 'online')")
            await db.execute("INSERT INTO group_engagement_targets(id, task_id, group_link, group_name, account_id) VALUES (502, 92, 'expired_group', 'Expired Group', 502)")
            await db.execute(
                "INSERT INTO group_engagement_opportunities(task_id, target_id, account_id, draft_text, status, expires_at) VALUES (92, 502, 502, 'too late', 'pending_review', datetime('now', '-1 minute'))"
            )
            await db.commit()

        result = await app_db.fetch_group_engagement_opportunities(92)

        assert result["items"][0]["status"] == "expired"
        assert result["items"][0]["error_message"] == "审核等待时间已过，消息未发送"
        assert result["items"][0]["sent_message_id"] == ""

    asyncio.run(run_test())


def test_retry_sender_connects_selected_fallback_account(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "retry-fallback-connect.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        monkeypatch.setattr(group_engagement_runtime, "DB_PATH", db_path)
        await app_db.initialize_database()
        async with aiosqlite.connect(db_path) as db:
            await db.execute("INSERT INTO group_engagement_opportunities(id, task_id, target_id, account_id, draft_text, status) VALUES (501, 50, 500, 22, '备用账号发送', 'approved')")
            await db.execute("INSERT INTO group_engagement_targets(id, task_id, group_link, group_name, account_id, status) VALUES (500, 50, 'ai_group', 'AI Group', 11, 'monitoring')")
            await db.commit()

        client = _Client()

        async def connect_fallback(account_id, **_kwargs):
            assert account_id == 22
            app_db.TELEGRAM_CLIENTS[account_id] = client
            return {"ok": True}

        async def allow_risk(*_args, **_kwargs):
            return {"allow": True}

        async def record_action(*_args, **_kwargs):
            return None

        monkeypatch.setattr(group_engagement_runtime, "_ensure_account_runtime_ready", connect_fallback)
        monkeypatch.setattr(task_runtime, "_check_group_message_risk", allow_risk)
        monkeypatch.setattr(task_runtime, "_record_action", record_action)
        original_clients = dict(app_db.TELEGRAM_CLIENTS)
        app_db.TELEGRAM_CLIENTS.pop(22, None)
        try:
            worker = group_engagement_runtime.GroupEngagementWorker(50, object())
            worker.config = {"allow_reply_reference": False, "allow_user_mention": False, "group_cooldown_seconds": 0, "daily_auto_reply_limit": 6}
            await worker._send_opportunity({
                "id": 501,
                "task_id": 50,
                "target_id": 500,
                "account_id": 22,
                "group_link": "ai_group",
                "group_name": "AI Group",
                "draft_text": "备用账号发送",
                "opportunity_type": "reply",
                "risk_level": "reviewed",
            })
        finally:
            app_db.TELEGRAM_CLIENTS.clear()
            app_db.TELEGRAM_CLIENTS.update(original_clients)
        assert client.calls == [("ai_group", "备用账号发送", {})]

    asyncio.run(run_test())


class _Sent:
    id = 9001


class _Client:
    def __init__(self):
        self.calls = []

    def is_connected(self):
        return True

    async def send_message(self, target, text, **kwargs):
        self.calls.append((target, text, kwargs))
        return _Sent()


class _FloodClient(_Client):
    async def send_message(self, target, text, **kwargs):
        raise RuntimeError("FLOOD_WAIT_45")


class _NetworkFailureClient(_Client):
    async def send_message(self, target, text, **kwargs):
        raise TimeoutError("connection timed out")


class _PreviewSendClient(_Client):
    async def get_entity(self, target):
        return f"entity:{target}"


class _RestrictedPreviewSendClient(_PreviewSendClient):
    async def send_message(self, target, text, **kwargs):
        raise RuntimeError("CHAT_WRITE_FORBIDDEN")


def test_group_engagement_preview_message_reports_send_capability(monkeypatch):
    async def run_test():
        account_id = 42
        client = _PreviewSendClient()
        original_clients = dict(app_db.TELEGRAM_CLIENTS)

        async def allow_risk(*_args, **_kwargs):
            return {"allow": True}

        recorded = []

        async def record_action(record_account_id, group_link):
            recorded.append((record_account_id, group_link))

        monkeypatch.setattr(app_api, "_check_group_reply_risk", allow_risk)
        monkeypatch.setattr(app_api, "_record_group_reply_action", record_action)
        app_db.TELEGRAM_CLIENTS[account_id] = client
        try:
            result = await app_api.send_group_engagement_test_message(app_api.GroupChatTestMessagePayload(
                group_link="ai_group",
                account_id=account_id,
                text="测试发言权限",
            ))
        finally:
            app_db.TELEGRAM_CLIENTS.clear()
            app_db.TELEGRAM_CLIENTS.update(original_clients)

        assert result["ok"] is True
        assert result["category"] == "can_send"
        assert result["restricted"] is False
        assert client.calls == [("entity:ai_group", "测试发言权限", {})]
        assert recorded == [(account_id, "ai_group")]

    asyncio.run(run_test())


def test_group_engagement_preview_message_surfaces_group_restriction(monkeypatch):
    async def run_test():
        account_id = 43
        original_clients = dict(app_db.TELEGRAM_CLIENTS)

        async def allow_risk(*_args, **_kwargs):
            return {"allow": True}

        monkeypatch.setattr(app_api, "_check_group_reply_risk", allow_risk)
        app_db.TELEGRAM_CLIENTS[account_id] = _RestrictedPreviewSendClient()
        try:
            result = await app_api.send_group_engagement_test_message(app_api.GroupChatTestMessagePayload(
                group_link="restricted_group",
                account_id=account_id,
                text="测试发言权限",
            ))
        finally:
            app_db.TELEGRAM_CLIENTS.clear()
            app_db.TELEGRAM_CLIENTS.update(original_clients)

        assert result["ok"] is False
        assert result["category"] == "group_forbidden"
        assert result["restricted"] is True
        assert "无法在该群发言" in result["message"]

    asyncio.run(run_test())


def test_runtime_applies_allowed_reply_and_mention(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "send.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        monkeypatch.setattr(group_engagement_runtime, "DB_PATH", db_path)
        await app_db.initialize_database()
        _, owner_id, _, link = await _seed_group_asset(db_path)
        async with aiosqlite.connect(db_path) as db:
            await db.execute("INSERT INTO tasks(id, name, category, behavior_mode, account_ids) VALUES (77, 'Send', 'group_engagement', 'group_engagement', ?)", (f"[{owner_id}]",))
            await db.execute("INSERT INTO group_engagement_task_configs(task_id, allow_reply_reference, allow_user_mention) VALUES (77, 1, 1)")
            cursor = await db.execute("INSERT INTO group_engagement_targets(task_id, group_link, group_name, account_id, status) VALUES (77, ?, 'AI Group', ?, 'monitoring')", (link, owner_id))
            target_id = int(cursor.lastrowid or 0)
            await cursor.close()
            cursor = await db.execute("INSERT INTO group_engagement_opportunities(task_id, target_id, account_id, source_message_id, target_username, draft_text, use_reply_reference, use_user_mention, status, risk_level) VALUES (77, ?, ?, '123', 'alice', '有一个相关建议', 1, 1, 'approved', 'reviewed')", (target_id, owner_id))
            opportunity_id = int(cursor.lastrowid or 0)
            await cursor.close()
            await db.commit()

        async def allow_risk(*args, **kwargs):
            return {"allow": True}

        async def record_action(*args, **kwargs):
            return None

        monkeypatch.setattr(task_runtime, "_check_group_message_risk", allow_risk)
        monkeypatch.setattr(task_runtime, "_record_action", record_action)
        client = _Client()
        original_clients = dict(app_db.TELEGRAM_CLIENTS)
        app_db.TELEGRAM_CLIENTS[owner_id] = client
        try:
            worker = group_engagement_runtime.GroupEngagementWorker(77, object())
            worker.config = {"allow_reply_reference": True, "allow_user_mention": True, "group_cooldown_seconds": 0, "daily_auto_reply_limit": 6}
            await worker._send_opportunity({
                "id": opportunity_id,
                "task_id": 77,
                "target_id": target_id,
                "account_id": owner_id,
                "group_link": link,
                "group_name": "AI Group",
                "source_message_id": "123",
                "target_username": "alice",
                "draft_text": "有一个相关建议",
                "use_reply_reference": 1,
                "use_user_mention": 1,
                "opportunity_type": "reply",
                "risk_level": "reviewed",
            })
        finally:
            app_db.TELEGRAM_CLIENTS.clear()
            app_db.TELEGRAM_CLIENTS.update(original_clients)

        assert client.calls == [(link, "@alice 有一个相关建议", {"reply_to": 123})]
        async with aiosqlite.connect(db_path) as db:
            row = await (await db.execute("SELECT status, sent_message_id, sent_at FROM group_engagement_opportunities WHERE id = ?", (opportunity_id,))).fetchone()
        assert row[0] == "sent"
        assert row[1] == "9001"
        assert row[2]
        async with aiosqlite.connect(db_path) as db:
            total_row = await (await db.execute("SELECT engagement_sent_total FROM tasks WHERE id = 77")).fetchone()
        assert total_row[0] == 1
        opportunities = await app_db.fetch_group_engagement_opportunities(77)
        assert opportunities["items"][0]["message_link"] == f"https://t.me/{link}/9001"
        assert opportunities["items"][0]["sent_at"]
        assert opportunities["items"][0]["sending_account_name"] == "小A"
        assert opportunities["items"][0]["sending_account_phone"] == "+1001"

    asyncio.run(run_test())


def test_runtime_keeps_floodwait_opportunity_approved(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "flood.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        monkeypatch.setattr(group_engagement_runtime, "DB_PATH", db_path)
        await app_db.initialize_database()
        _, owner_id, _, link = await _seed_group_asset(db_path)
        async with aiosqlite.connect(db_path) as db:
            await db.execute("INSERT INTO tasks(id, name, category, behavior_mode, account_ids) VALUES (78, 'Flood', 'group_engagement', 'group_engagement', ?)", (f"[{owner_id}]",))
            await db.execute("INSERT INTO group_engagement_task_configs(task_id) VALUES (78)")
            cursor = await db.execute("INSERT INTO group_engagement_targets(task_id, group_link, group_name, account_id, status) VALUES (78, ?, 'AI Group', ?, 'monitoring')", (link, owner_id))
            target_id = int(cursor.lastrowid or 0)
            await cursor.close()
            cursor = await db.execute("INSERT INTO group_engagement_opportunities(task_id, target_id, account_id, draft_text, status, risk_level) VALUES (78, ?, ?, 'hello', 'approved', 'reviewed')", (target_id, owner_id))
            opportunity_id = int(cursor.lastrowid or 0)
            await cursor.close()
            await db.commit()

        async def allow_risk(*args, **kwargs):
            return {"allow": True}

        monkeypatch.setattr(task_runtime, "_check_group_message_risk", allow_risk)
        original_clients = dict(app_db.TELEGRAM_CLIENTS)
        app_db.TELEGRAM_CLIENTS[owner_id] = _FloodClient()
        try:
            worker = group_engagement_runtime.GroupEngagementWorker(78, object())
            worker.config = {"allow_reply_reference": False, "allow_user_mention": False}
            await worker._send_opportunity({
                "id": opportunity_id,
                "target_id": target_id,
                "account_id": owner_id,
                "group_link": link,
                "group_name": "AI Group",
                "source_message_id": "",
                "target_username": "",
                "draft_text": "hello",
                "use_reply_reference": 0,
                "use_user_mention": 0,
                "opportunity_type": "reply",
                "risk_level": "reviewed",
            })
        finally:
            app_db.TELEGRAM_CLIENTS.clear()
            app_db.TELEGRAM_CLIENTS.update(original_clients)

        async with aiosqlite.connect(db_path) as db:
            db.row_factory = aiosqlite.Row
            opportunity = await (await db.execute("SELECT status, error_message FROM group_engagement_opportunities WHERE id = ?", (opportunity_id,))).fetchone()
            target = await (await db.execute("SELECT status, cooldown_until FROM group_engagement_targets WHERE id = ?", (target_id,))).fetchone()
        assert opportunity["status"] == "approved"
        assert "FloodWait" in opportunity["error_message"]
        assert target["status"] == "monitoring"
        assert target["cooldown_until"]

    asyncio.run(run_test())


def test_mandatory_reply_network_failure_stays_queued(monkeypatch):
    async def run_test():
        account_id = 84
        worker = group_engagement_runtime.GroupEngagementWorker(84, object())
        worker.config = {"daily_auto_reply_limit": 1}
        deferred = []

        async def allow_risk(*_args, **_kwargs):
            return {"allow": True}

        async def defer(opportunity_id, target_id, error, delay_seconds):
            deferred.append((opportunity_id, target_id, error, delay_seconds))

        monkeypatch.setattr(task_runtime, "_check_group_message_risk", allow_risk)
        monkeypatch.setattr(worker, "_defer_opportunity", defer)
        original_clients = dict(app_db.TELEGRAM_CLIENTS)
        app_db.TELEGRAM_CLIENTS[account_id] = _NetworkFailureClient()
        try:
            await worker._send_opportunity({
                "id": 801,
                "target_id": 802,
                "account_id": account_id,
                "group_link": "example",
                "draft_text": "在的，请问有什么可以帮你？",
                "opportunity_type": "reply",
                "risk_level": "safe",
                "mandatory_reply": 1,
            })
        finally:
            app_db.TELEGRAM_CLIENTS.clear()
            app_db.TELEGRAM_CLIENTS.update(original_clients)

        assert len(deferred) == 1
        assert deferred[0][0:2] == (801, 802)
        assert deferred[0][3] == 60

    asyncio.run(run_test())
