import json
import tempfile
import unittest
from datetime import datetime
from datetime import timezone
from pathlib import Path
from types import SimpleNamespace

import aiosqlite

from app import db as app_db
from app import api as app_api
from app.api import _bot_message_text
from app.api import _start_bot_verification
from app.api import _serialize_bot_message_controls
from app.group_verification_runtime import VerificationMatch
from app.group_verification_runtime import AccountIdentity
from app.group_verification_runtime import _format_manual_message
from app.group_verification_runtime import _match_message
from app.group_verification_runtime import _match_sort_key
from app.group_verification_runtime import build_verification_debug_snapshot
from app.group_verification_runtime import extract_buttons
from app.group_verification_runtime import GroupVerificationRequest
from app.group_verification_runtime import normalize_bot_start_url
from app.group_verification_runtime import bot_start_metadata_from_button
from app.group_verification_runtime import refresh_manual_verification_snapshot
from app.group_verification_runtime import STALE_CALLBACK_REFRESHED_USER_MESSAGE
from app.group_verification_runtime import STALE_CALLBACK_USER_MESSAGE
from app.group_verification_runtime import _build_verification_media_payload
from app.group_verification_runtime import _handle_auto
from app.group_verification_runtime import is_stale_callback_error
from app import group_verification_runtime as runtime


class FakeMessage:
    def __init__(self, text, buttons=None, sender=None, media_bytes=None, mime_type="image/png"):
        self.id = 123
        self.text = text
        self.message = text
        self.raw_text = text
        self.date = datetime.now(timezone.utc)
        self.reply_markup = self._markup(buttons or [])
        self._sender = sender or SimpleNamespace(id=1, bot=True, username="guard_bot", first_name="Guard")
        self._media_bytes = media_bytes
        self.file = SimpleNamespace(mime_type=mime_type) if media_bytes else None
        self.photo = object() if media_bytes else None

    async def get_sender(self):
        return self._sender

    async def download_media(self, file=bytes):
        return self._media_bytes

    @staticmethod
    def _markup(rows):
        if not rows:
            return None
        markup_rows = []
        for row in rows:
            markup_rows.append(SimpleNamespace(buttons=[SimpleNamespace(**button) for button in row]))
        return SimpleNamespace(rows=markup_rows)


def callback_button(text):
    return {"text": text, "data": b"ok", "url": ""}


def url_button(text, url="https://t.me/example"):
    return {"text": text, "data": b"", "url": url}


class GroupSendPermissionTest(unittest.TestCase):
    def test_fresh_participant_overrides_stale_entity_account_ban(self):
        entity = SimpleNamespace(broadcast=False, megagroup=True, default_banned_rights=None, banned_rights=SimpleNamespace(send_messages=True))
        participant = SimpleNamespace(banned_rights=None)

        permission = app_db._group_send_permission_from_entity(entity, None, participant)

        self.assertTrue(permission["known"])
        self.assertTrue(permission["can_send_messages"])
        self.assertEqual(permission["send_permission_status"], "can_send")
        self.assertEqual(permission["send_permission_scope"], "none")

    def test_fresh_participant_active_ban_is_account_muted(self):
        entity = SimpleNamespace(broadcast=False, megagroup=True, default_banned_rights=None, banned_rights=None)
        participant = SimpleNamespace(banned_rights=SimpleNamespace(send_messages=True))

        permission = app_db._group_send_permission_from_entity(entity, None, participant)

        self.assertFalse(permission["can_send_messages"])
        self.assertEqual(permission["send_permission_status"], "muted")
        self.assertEqual(permission["send_permission_scope"], "account")

    def test_group_default_ban_precedes_participant_permission(self):
        entity = SimpleNamespace(broadcast=False, megagroup=True, default_banned_rights=SimpleNamespace(send_messages=True), banned_rights=None)
        participant = SimpleNamespace(banned_rights=None)

        permission = app_db._group_send_permission_from_entity(entity, None, participant)

        self.assertFalse(permission["can_send_messages"])
        self.assertEqual(permission["send_permission_status"], "muted")
        self.assertEqual(permission["send_permission_scope"], "group")

    def test_broadcast_channel_remains_read_only(self):
        entity = SimpleNamespace(broadcast=True, megagroup=False, gigagroup=False, default_banned_rights=None, banned_rights=None)

        permission = app_db._group_send_permission_from_entity(entity)

        self.assertFalse(permission["can_send_messages"])
        self.assertEqual(permission["send_permission_status"], "channel")
        self.assertEqual(permission["send_permission_scope"], "group")


class GroupMembershipInspectionTest(unittest.IsolatedAsyncioTestCase):
    async def test_participant_success_confirms_joined(self):
        from telethon.tl.types import Channel

        class FakeClient:
            async def get_entity(self, target):
                return Channel(id=1001, title="Example", photo=None, date=None, megagroup=True, access_hash=123)

            async def get_me(self):
                return SimpleNamespace(id=88)

            async def __call__(self, request):
                return SimpleNamespace(participant=SimpleNamespace())

        result = await app_db.inspect_group_membership(FakeClient(), "https://t.me/example_group")

        self.assertTrue(result["known"])
        self.assertTrue(result["joined"])
        self.assertEqual(result["membership_status"], "member")

    async def test_not_participant_error_confirms_not_joined(self):
        from telethon.tl.types import Channel

        class UserNotParticipantError(Exception):
            pass

        class FakeClient:
            async def get_entity(self, target):
                return Channel(id=1001, title="Example", photo=None, date=None, megagroup=True, access_hash=123)

            async def get_me(self):
                return SimpleNamespace(id=88)

            async def __call__(self, request):
                raise UserNotParticipantError("The user is not a participant of this channel")

        result = await app_db.inspect_group_membership(FakeClient(), "https://t.me/example_group")

        self.assertTrue(result["known"])
        self.assertFalse(result["joined"])
        self.assertEqual(result["membership_status"], "not_member")

    async def test_broadcast_channel_is_not_confirmed_as_joined_group(self):
        from telethon.tl.types import Channel

        class FakeClient:
            async def get_entity(self, target):
                return Channel(id=1001, title="Example Channel", photo=None, date=None, broadcast=True, megagroup=False, access_hash=123)

            async def get_me(self):
                raise AssertionError("broadcast channels should not require participant lookup")

            async def __call__(self, request):
                raise AssertionError("broadcast channels should not require participant lookup")

        result = await app_db.inspect_group_membership(FakeClient(), "https://t.me/example_channel")

        self.assertTrue(result["known"])
        self.assertFalse(result["joined"])
        self.assertEqual(result["membership_status"], "not_group")


class GroupVerificationRuntimeTest(unittest.IsolatedAsyncioTestCase):
    async def assert_no_match(self, text, buttons=None):
        match = await _match_message(FakeMessage(text, buttons), 1001)
        self.assertIsNone(match)

    async def test_plain_welcome_is_not_verification(self):
        await self.assert_no_match("欢迎 Rebecca 加入!!\n关注防走失：https://t.me/moyu01bot", [[url_button("私密搜索")]])

    async def test_group_intro_welcome_is_not_verification(self):
        await self.assert_no_match(
            "🎉🎉 欢迎 Andrea 加入群组\n👉 本群可以使用 cx 命令轻松查询您想要的电子书\n📚 尽情畅游知识的海洋吧",
            [[url_button("大流量卡")], [url_button("免费节点")]],
        )

    async def test_search_ad_is_not_verification(self):
        await self.assert_no_match(
            "TG必备的索引机器人！超级索引帮您精准找到：群组、频道、音乐、视频等\n👇 点击下方按钮，开启搜索把！👇",
            [[url_button("超级索引 @CJSY 中文搜索")]],
        )

    async def test_limited_time_betting_promo_callbacks_are_not_verification(self):
        await self.assert_no_match(
            "🔥限时活动：注册就送68U🔥\n"
            "大额秒提，投注返水天天送，热门赛事共燃世界杯。\n"
            "多渠道充值大额秒提，点击下方按钮立即参与。",
            [
                [callback_button("多渠道充值大额秒提 共燃世界杯")],
                [callback_button("多渠道充值大额秒提 共燃世界杯")],
            ],
        )

    async def test_stale_callback_copy_uses_membership_check_action(self):
        self.assertNotIn("我已手动完成验证", STALE_CALLBACK_USER_MESSAGE)
        self.assertNotIn("I handled this manually", STALE_CALLBACK_USER_MESSAGE)
        self.assertIn("检查是否已入群", STALE_CALLBACK_USER_MESSAGE)
        self.assertIn("Check group membership", STALE_CALLBACK_USER_MESSAGE)

    async def test_sign_in_message_is_not_verification(self):
        await self.assert_no_match(
            "[bai python](tg://user?id=6814848715) 冠希又来签到了啊，以后优先考虑积分抽奖，平时多多水群加积分",
            [[url_button("积分规则")]],
        )

    async def test_group_rule_prompt_is_not_verification(self):
        await self.assert_no_match(
            "欢迎回来 [Julia](tg://user?id=7655191074)，记得看一下方的群规按钮，谢谢喵٩(>ō<)و",
            [[url_button("记得看群规")], [url_button("极搜搜索（全能搜索）")]],
        )

    async def test_english_welcome_ad_is_not_verification(self):
        await self.assert_no_match(
            "Welcome Alice joined the group. Use /search to find books and check the official channel.",
            [[url_button("Official Channel")], [url_button("Search Engine")]],
        )

    async def test_traditional_welcome_rules_are_not_verification(self):
        await self.assert_no_match(
            "歡迎回來 [Julia](tg://user?id=7655191074)，記得看一下方的群規按鈕，謝謝喵",
            [[url_button("記得看群規")], [url_button("頻道導航")]],
        )

    async def test_callback_verification_still_matches(self):
        match = await _match_message(
            FakeMessage("欢迎 @newuser 加入，请在 2 分钟内点击下方按钮完成验证，否则将被移除", [[callback_button("开始验证")]]),
            1001,
        )
        self.assertIsNotNone(match)
        self.assertEqual(match.verification_type, "simple_callback_confirm")

    def test_bot_start_urls_are_normalized(self):
        self.assertEqual(
            normalize_bot_start_url("https://t.me/GuardBot?start=abc123"),
            {"bot_username": "GuardBot", "start_payload": "abc123", "url": "https://t.me/GuardBot?start=abc123"},
        )
        self.assertEqual(
            normalize_bot_start_url("https://t.me/xiaoku?start=join_123"),
            {"bot_username": "xiaoku", "start_payload": "join_123", "url": "https://t.me/xiaoku?start=join_123"},
        )
        self.assertEqual(
            normalize_bot_start_url("tg://resolve?domain=GuardBot&start=payload")["start_payload"],
            "payload",
        )
        self.assertEqual(
            normalize_bot_start_url("https://t.me/GuardBot?start=")["start_payload"],
            "",
        )
        self.assertEqual(
            normalize_bot_start_url("tg://resolve?domain=GuardBot&start")["start_payload"],
            "",
        )
        self.assertIsNone(normalize_bot_start_url("https://t.me/example_channel"))
        self.assertIsNone(normalize_bot_start_url("https://t.me/GuardBot?startgroup=abc123"))

    def test_legacy_bot_start_button_metadata_is_conservative(self):
        self.assertEqual(
            bot_start_metadata_from_button({"type": "url", "text": "点我验证", "url": "https://t.me/GuardBot?start=abc123"}),
            {"bot_username": "GuardBot", "start_payload": "abc123", "url": "https://t.me/GuardBot?start=abc123"},
        )
        self.assertEqual(
            bot_start_metadata_from_button({"type": "url", "text": "点我验证", "bot_username": "GuardBot", "start_payload": "abc123"}),
            {"bot_username": "GuardBot", "start_payload": "abc123"},
        )
        self.assertEqual(
            bot_start_metadata_from_button({"type": "url", "text": "点我验证", "url": "https://t.me/xiaoku?start=join_123"}),
            {"bot_username": "xiaoku", "start_payload": "join_123", "url": "https://t.me/xiaoku?start=join_123"},
        )
        self.assertIsNone(bot_start_metadata_from_button({"type": "url", "text": "点我验证", "url": "https://t.me/example_channel"}))
        self.assertIsNone(bot_start_metadata_from_button({"type": "url", "text": "点我验证 tgbot"}))

    async def test_bot_start_button_is_preserved_with_action_hint(self):
        message = FakeMessage(
            "欢迎 @newuser，请点击按钮完成机器人验证后再回群发言",
            [[url_button("开始 Bot 验证", "t.me/xiaoku?start=join_123")]],
        )
        buttons = extract_buttons(message)

        self.assertEqual(buttons[0]["action_hint"], "start_bot_verification")
        self.assertEqual(buttons[0]["bot_username"], "xiaoku")
        self.assertEqual(buttons[0]["start_payload"], "join_123")

        match = await _match_message(message, 1001)
        self.assertIsNotNone(match)
        self.assertEqual(match.buttons[0]["action_hint"], "start_bot_verification")

    async def test_single_step_bot_verification_is_classified_for_auto_handling(self):
        message = FakeMessage(
            "[哈吉米](tg://user?id=8506706955) 请在 1 分钟内点击按钮完成验证。",
            [[url_button("点我验证", "https://t.me/tgbot?start=verify_payload")]],
        )

        match = await _match_message(message, 1001)

        self.assertIsNotNone(match)
        self.assertEqual(match.verification_type, "bot_private_confirm")
        self.assertEqual(match.handler_name, "BotPrivateConfirmHandler")
        self.assertEqual(match.buttons[0]["bot_username"], "tgbot")
        self.assertEqual(match.buttons[0]["start_payload"], "verify_payload")

    async def test_single_step_bot_verification_starts_bot_and_clicks_unique_confirm(self):
        group_message = FakeMessage(
            "[哈吉米](tg://user?id=8506706955) 请在 1 分钟内点击按钮完成验证。",
            [[url_button("点我验证", "https://t.me/tgbot?start=verify_payload")]],
        )
        match = await _match_message(group_message, 1001)
        self.assertIsNotNone(match)

        bot_message = FakeMessage("请完成验证", [[callback_button("点我验证")]])
        bot_message.id = 102
        bot_message.out = False
        peer = SimpleNamespace(id=9001, username="tgbot")

        class BotClient:
            def __init__(self):
                self.sent = []

            async def get_entity(self, target):
                return peer

            async def send_message(self, target, text):
                self.sent.append((target, text))
                return SimpleNamespace(id=101)

            async def iter_messages(self, target, limit=8):
                yield bot_message

        client = BotClient()
        request = GroupVerificationRequest(
            task_id=77,
            account_id=88,
            group_link="https://t.me/xiaou8528",
            entity=SimpleNamespace(id=1001),
            client=client,
            source="bulk_join_groups",
        )
        captured = {}
        original_click = runtime.click_verification_callback
        original_membership = runtime.inspect_group_membership
        original_permission = runtime.inspect_group_send_permission
        original_record = runtime.record_verification
        original_settle = runtime.BOT_AUTO_CONFIRM_SETTLE_SECONDS

        async def fake_click(client_arg, chat_id, message_id, button, *, group_link=""):
            captured["clicked"] = {"chat_id": chat_id, "message_id": message_id, "button": button}

        async def fake_membership(client_arg, group_link):
            return {"known": True, "joined": True, "membership_status": "member", "reason": ""}

        async def fake_permission(client_arg, group_link):
            return {"known": True, "can_send_messages": True, "send_permission_status": "can_send"}

        async def fake_record(*args, **kwargs):
            captured["record"] = args

        try:
            runtime.click_verification_callback = fake_click
            runtime.inspect_group_membership = fake_membership
            runtime.inspect_group_send_permission = fake_permission
            runtime.record_verification = fake_record
            runtime.BOT_AUTO_CONFIRM_SETTLE_SECONDS = 0

            outcome = await _handle_auto(request, match)
        finally:
            runtime.click_verification_callback = original_click
            runtime.inspect_group_membership = original_membership
            runtime.inspect_group_send_permission = original_permission
            runtime.record_verification = original_record
            runtime.BOT_AUTO_CONFIRM_SETTLE_SECONDS = original_settle

        self.assertEqual(outcome.status, "auto_completed")
        self.assertTrue(outcome.can_continue)
        self.assertEqual(client.sent[0][1], "/start verify_payload")
        self.assertEqual(captured["clicked"]["message_id"], "102")
        self.assertEqual(captured["clicked"]["button"]["text"], "点我验证")
        self.assertEqual(captured["record"][7], "bot_auto")
        self.assertEqual(outcome.details["bot_username"], "tgbot")

    async def test_bare_bot_username_verification_button_starts_bot_with_empty_payload(self):
        message = FakeMessage(
            "欢迎 @newuser，请点击下方按钮完成机器人验证后再回群发言",
            [[url_button("点我验证", "t.me/mbot")]],
        )

        buttons = extract_buttons(message, message.text)

        self.assertEqual(buttons[0]["action_hint"], "start_bot_verification")
        self.assertEqual(buttons[0]["bot_username"], "mbot")
        self.assertEqual(buttons[0]["start_payload"], "")
        self.assertEqual(
            bot_start_metadata_from_button(buttons[0]),
            {"bot_username": "mbot", "start_payload": "", "url": "t.me/mbot"},
        )

        match = await _match_message(message, 1001)

        self.assertIsNotNone(match)
        self.assertEqual(match.buttons[0]["action_hint"], "start_bot_verification")
        self.assertEqual(match.buttons[0]["bot_username"], "mbot")
        self.assertEqual(match.buttons[0]["start_payload"], "")

    async def test_bare_channel_url_without_verification_context_is_not_bot_start(self):
        await self.assert_no_match(
            "欢迎加入，官方频道 https://t.me/example_channel 会发布公告",
            [[url_button("官方频道", "https://t.me/example_channel")]],
        )

        buttons = extract_buttons(FakeMessage("官方频道", [[url_button("官方频道", "https://t.me/example_channel")]]), "官方频道")

        self.assertNotEqual(buttons[0].get("action_hint"), "start_bot_verification")
        self.assertIsNone(bot_start_metadata_from_button(buttons[0], "官方频道"))

    async def test_bare_channel_url_with_generic_welcome_and_verify_button_is_not_bot_start(self):
        context = "欢迎 @newuser 加入，官方频道会发布公告"
        buttons = extract_buttons(FakeMessage(context, [[url_button("点我验证", "https://t.me/example_channel")]]), context)

        self.assertNotEqual(buttons[0].get("action_hint"), "start_bot_verification")
        self.assertIsNone(bot_start_metadata_from_button(buttons[0], context))

    async def test_bare_bot_username_with_timed_join_context_is_bot_start(self):
        context = "欢迎 @newuser 加入，请在 2 分钟内点击下方按钮，否则将被移除"
        buttons = extract_buttons(FakeMessage(context, [[url_button("点我验证", "mbot")]]), context)

        self.assertEqual(buttons[0]["action_hint"], "start_bot_verification")
        self.assertEqual(buttons[0]["bot_username"], "mbot")
        self.assertEqual(buttons[0]["start_payload"], "")

    def test_bot_poll_question_is_used_as_message_text(self):
        message = SimpleNamespace(
            raw_text="",
            message="",
            text="",
            media=SimpleNamespace(
                poll=SimpleNamespace(
                    question=SimpleNamespace(text="How many days are in two weeks?"),
                    answers=[
                        SimpleNamespace(text=SimpleNamespace(text="14"), option=b"0"),
                        SimpleNamespace(text=SimpleNamespace(text="10"), option=b"1"),
                    ],
                )
            ),
        )

        text = _bot_message_text("GuardBot", message)
        controls = _serialize_bot_message_controls(message)

        self.assertIn("How many days are in two weeks?", text)
        self.assertNotIn("[Bot message with unsupported media]", text)
        self.assertEqual([control["text"] for control in controls], ["14", "10"])
        self.assertEqual([control["action_hint"] for control in controls], ["bot_poll_option", "bot_poll_option"])

    def test_bot_poll_title_fallback_keeps_controls_and_avoids_media_payload(self):
        message = SimpleNamespace(
            raw_text="",
            message="",
            text="",
            media=SimpleNamespace(
                poll=SimpleNamespace(
                    title=SimpleNamespace(text="Select the green option"),
                    answers=[SimpleNamespace(text="Green", option=b"green")],
                    data_url="data:image/png;base64,secret",
                )
            ),
        )

        text = _bot_message_text("GuardBot", message)
        controls = _serialize_bot_message_controls(message)
        serialized = json.dumps({"text": text, "controls": controls}, ensure_ascii=False)

        self.assertIn("Select the green option", text)
        self.assertEqual(controls[0]["action_hint"], "bot_poll_option")
        self.assertEqual(controls[0]["data"], "green")
        self.assertNotIn("data:image", serialized)
        self.assertNotIn("secret", serialized)

    async def test_current_account_referenced_message_wins_over_other_account_candidate(self):
        identity = AccountIdentity(user_id="111", username="current_user", display_name="Current User", first_name="Current")
        messages = [
            FakeMessage("欢迎 [Other](tg://user?id=222) 加入，请在 2 分钟内点击下方按钮完成验证，否则将被移除", [[callback_button("开始验证")]]),
            FakeMessage("欢迎加入，请在 2 分钟内点击下方按钮完成验证，否则将被移除", [[callback_button("开始验证")]]),
            FakeMessage("欢迎 [Current User](tg://user?id=111) 加入，请在 2 分钟内点击下方按钮完成验证，否则将被移除", [[callback_button("开始验证")]]),
        ]

        matches = []
        for message in messages:
            match = await _match_message(message, 1001, account_identity=identity)
            if match:
                matches.append(match)
        matches.sort(key=_match_sort_key, reverse=True)

        self.assertEqual(len(matches), 2)
        self.assertIn("Current User", matches[0].text)
        self.assertEqual(matches[0].metadata["ownership"]["classification"], "current_account")
        self.assertEqual(matches[1].metadata["ownership"]["classification"], "generic")

    async def test_other_account_referenced_message_is_not_matched_for_current_account(self):
        identity = AccountIdentity(user_id="111", username="current_user", display_name="Current User", first_name="Current")
        match = await _match_message(
            FakeMessage("欢迎 [Other](tg://user?id=222) 加入，请在 2 分钟内点击下方按钮完成验证，否则将被移除", [[callback_button("开始验证")]]),
            1001,
            account_identity=identity,
        )

        self.assertIsNone(match)

    async def test_generic_no_reference_verification_matches_as_fallback(self):
        identity = AccountIdentity(user_id="111", username="current_user", display_name="Current User", first_name="Current")
        match = await _match_message(
            FakeMessage("请在 2 分钟内点击下方按钮完成验证，否则将被移除", [[callback_button("开始验证")]]),
            1001,
            account_identity=identity,
        )

        self.assertIsNotNone(match)
        self.assertEqual(match.metadata["ownership"]["classification"], "generic")

    async def test_channel_username_reference_does_not_block_generic_verification(self):
        identity = AccountIdentity(user_id="111", username="current_user", display_name="Current User", first_name="Current")
        match = await _match_message(
            FakeMessage("欢迎加入，请关注 @example_channel 后点击我已加入完成验证", [[callback_button("我已加入")]]),
            1001,
            account_identity=identity,
        )

        self.assertIsNotNone(match)
        self.assertNotEqual(match.metadata["ownership"]["classification"], "other_account")

    async def test_welcome_username_for_other_account_is_not_matched(self):
        identity = AccountIdentity(user_id="111", username="current_user", display_name="Current User", first_name="Current")
        match = await _match_message(
            FakeMessage("欢迎 @other_user 加入，请在 2 分钟内点击下方按钮完成验证，否则将被移除", [[callback_button("开始验证")]]),
            1001,
            account_identity=identity,
        )

        self.assertIsNone(match)

    async def test_channel_follow_verification_requires_callback_confirm(self):
        match = await _match_message(
            FakeMessage("欢迎 @newuser，请先加入频道 https://t.me/example 后点击我已加入完成验证", [[url_button("加入频道")], [callback_button("我已加入")]]),
            1001,
        )
        self.assertIsNotNone(match)
        self.assertEqual(match.verification_type, "channel_follow_confirm")

    async def test_english_callback_verification_still_matches(self):
        match = await _match_message(
            FakeMessage("Welcome @newuser. Verification required: click to verify within 2 minutes or you will be removed.", [[callback_button("Verify")]]),
            1001,
        )
        self.assertIsNotNone(match)
        self.assertEqual(match.verification_type, "simple_callback_confirm")

    async def test_traditional_channel_follow_verification_still_matches(self):
        match = await _match_message(
            FakeMessage("歡迎 @newuser，請先加入頻道 https://t.me/example 後點擊我已加入完成驗證", [[url_button("加入頻道")], [callback_button("我已加入")]]),
            1001,
        )
        self.assertIsNotNone(match)
        self.assertEqual(match.verification_type, "channel_follow_confirm")

    async def test_rules_unlock_chat_verification_still_matches(self):
        match = await _match_message(
            FakeMessage("Welcome @newuser. Please read the rules and click I agree to unlock chat.", [[callback_button("I agree")]]),
            1001,
        )
        self.assertIsNotNone(match)
        self.assertEqual(match.verification_type, "simple_callback_confirm")

    async def test_unlock_me_button_verification_shows_candidate_button(self):
        match = await _match_message(
            FakeMessage("[Robert](tg://user?id=8013417353)，1 分钟内 **点击下方按钮** 以获得发言的权限👇🏻", [[callback_button("👉🏻 解禁我 👈🏻")]]),
            1001,
        )

        self.assertIsNotNone(match)
        self.assertEqual(match.verification_type, "simple_callback_confirm")

        message = _format_manual_message(match, "当前验证类型需人工处理")
        self.assertIn("Candidate buttons：👉🏻 解禁我 👈🏻", message)
        self.assertIn("频道/链接 / Channel links：无", message)

    async def test_unique_unlock_callback_auto_clicks_without_exact_button_phrase(self):
        message = FakeMessage(
            "[eBrah_im](tg://user?id=8703152857)，1 分钟内点击下方按钮以获得发言的权限👇🏻",
            [[callback_button("👉🏻 解禁我 👈🏻")]],
        )
        match = await _match_message(message, 1001)
        self.assertIsNotNone(match)
        self.assertEqual(match.verification_type, "simple_callback_confirm")
        request = GroupVerificationRequest(
            task_id=77,
            account_id=88,
            group_link="https://t.me/xiuchenadu",
            entity=SimpleNamespace(id=1001),
            client=object(),
            source="bulk_join_groups",
        )
        captured = {}
        original_click = runtime.click_verification_callback
        original_membership = runtime.inspect_group_membership
        original_permission = runtime.inspect_group_send_permission
        original_record = runtime.record_verification
        original_settle = runtime.SIMPLE_CALLBACK_CONFIRM_SETTLE_SECONDS

        async def fake_click(client, chat_id, message_id, button, *, group_link=""):
            captured["button"] = button

        async def fake_membership(client, group_link):
            return {"known": True, "joined": True, "membership_status": "member", "reason": ""}

        async def fake_permission(client, group_link):
            return {"known": True, "can_send_messages": True, "send_permission_status": "can_send", "send_permission_scope": "none"}

        async def fake_record(*args, **kwargs):
            captured["record"] = args

        try:
            runtime.click_verification_callback = fake_click
            runtime.inspect_group_membership = fake_membership
            runtime.inspect_group_send_permission = fake_permission
            runtime.record_verification = fake_record
            runtime.SIMPLE_CALLBACK_CONFIRM_SETTLE_SECONDS = 0

            outcome = await _handle_auto(request, match)
        finally:
            runtime.click_verification_callback = original_click
            runtime.inspect_group_membership = original_membership
            runtime.inspect_group_send_permission = original_permission
            runtime.record_verification = original_record
            runtime.SIMPLE_CALLBACK_CONFIRM_SETTLE_SECONDS = original_settle

        self.assertEqual(outcome.status, "auto_completed")
        self.assertEqual(captured["button"]["text"], "👉🏻 解禁我 👈🏻")
        self.assertEqual(captured["record"][7], "auto")

    async def test_targeted_single_callback_matches_without_known_language_or_button_keywords(self):
        identity = AccountIdentity(user_id="111", username="current_user", display_name="Current User", first_name="Current")
        match = await _match_message(
            FakeMessage("[Usuario](tg://user?id=111) Complete este paso para participar.", [[callback_button("Continuar")]]),
            1001,
            account_identity=identity,
        )

        self.assertIsNotNone(match)
        self.assertEqual(match.verification_type, "simple_callback_confirm")
        self.assertEqual(match.buttons[0]["text"], "Continuar")

    async def test_targeted_unknown_language_multiple_callbacks_are_not_single_confirm(self):
        identity = AccountIdentity(user_id="111", username="current_user", display_name="Current User", first_name="Current")
        match = await _match_message(
            FakeMessage(
                "[Usuario](tg://user?id=111) Seleccione la respuesta correcta.",
                [[callback_button("Opcion A"), callback_button("Opcion B")]],
            ),
            1001,
            account_identity=identity,
        )

        self.assertIsNotNone(match)
        self.assertEqual(match.verification_type, "button_quiz")

    async def test_channel_follow_without_callback_is_not_verification(self):
        await self.assert_no_match(
            "欢迎 @newuser，请关注频道 https://t.me/example 获取更多资源",
            [[url_button("加入频道")]],
        )

    def test_manual_button_quiz_message_does_not_show_join_channel_instruction(self):
        match = VerificationMatch(
            True,
            0.8,
            "button_quiz",
            "ButtonQuizHandler",
            None,
            "123",
            1001,
            "[BradMccann](tg://user?id=8677245805) 请在5分钟内选择正确的验证码完成验证。",
            [
                {"text": "dz3P", "type": "callback", "action_hint": ""},
                {"text": "dben", "type": "callback", "action_hint": ""},
                {"text": "aXBb", "type": "callback", "action_hint": ""},
                {"text": "M6pH", "type": "callback", "action_hint": ""},
            ],
            [],
            "当前验证类型需人工处理",
        )

        message = _format_manual_message(match, "当前验证类型需人工处理")

        self.assertNotIn("先点击加入频道按钮", message)
        self.assertIn("选择下方正确的验证码/答案按钮", message)
        self.assertIn("Candidate buttons：dz3P, dben, aXBb, M6pH", message)
        self.assertIn("频道/链接 / Channel links：无", message)

    def test_manual_channel_follow_message_keeps_join_channel_instruction(self):
        match = VerificationMatch(
            True,
            0.96,
            "channel_follow_confirm",
            "ChannelFollowConfirmHandler",
            None,
            "123",
            1001,
            "欢迎 @newuser，请先加入频道 https://t.me/example 后点击我已加入完成验证",
            [
                {"text": "加入频道", "type": "url", "url": "https://t.me/example", "action_hint": "join_channel"},
                {"text": "我已加入", "type": "callback", "action_hint": "confirm_joined"},
            ],
            ["https://t.me/example"],
            "配置为人工处理验证",
        )

        message = _format_manual_message(match, "配置为人工处理验证")

        self.assertIn("先点击加入频道按钮", message)
        self.assertIn("https://t.me/example", message)

    def test_stale_callback_error_detection(self):
        exc = RuntimeError("The specified message ID is invalid or you can't do that operation on such message (caused by GetBotCallbackAnswerRequest)")

        self.assertTrue(is_stale_callback_error(exc))
        self.assertFalse(is_stale_callback_error(RuntimeError("FLOOD_WAIT_10")))

    async def test_debug_snapshot_includes_match_and_candidates(self):
        first_message = FakeMessage("普通欢迎消息", [[url_button("频道")]])
        first_message.id = 122
        matched_message = FakeMessage("欢迎 @newuser 加入，请在 2 分钟内点击下方按钮完成验证，否则将被移除", [[callback_button("开始验证")]])
        matched_message.id = 123
        match = await _match_message(matched_message, 1001)
        self.assertIsNotNone(match)
        request = GroupVerificationRequest(
            task_id=77,
            account_id=88,
            group_link="https://t.me/example_group",
            entity=SimpleNamespace(id=1001),
            client=None,
            source="test",
            recent_message_limit=2,
        )

        snapshot = build_verification_debug_snapshot(request, match, [first_message, matched_message], [match])

        self.assertEqual(snapshot["task_id"], 77)
        self.assertEqual(snapshot["matched_message"]["message_id"], "123")
        self.assertEqual(snapshot["match"]["verification_type"], "simple_callback_confirm")
        self.assertEqual(len(snapshot["candidate_messages"]), 2)
        self.assertFalse(snapshot["candidate_messages"][0]["matched"])
        self.assertTrue(snapshot["candidate_messages"][1]["matched"])
        self.assertEqual(snapshot["candidate_messages"][1]["buttons"][0]["text"], "开始验证")

    async def test_verification_media_payload_includes_small_image(self):
        media_bytes = b"fake-image"
        message = FakeMessage("请选择正确验证码", [[callback_button("zk55")]], media_bytes=media_bytes)
        match = VerificationMatch(
            True,
            0.8,
            "button_quiz",
            "ButtonQuizHandler",
            message,
            "123",
            1001,
            message.text,
            [{"text": "zk55", "type": "callback"}],
            [],
            "当前验证类型需人工处理",
        )
        request = GroupVerificationRequest(
            task_id=77,
            account_id=88,
            group_link="https://t.me/example_group",
            entity=SimpleNamespace(id=1001),
            client=None,
            source="test",
        )

        payload = await _build_verification_media_payload(request, match)

        self.assertEqual(payload[0]["type"], "image")
        self.assertEqual(payload[0]["mime"], "image/png")
        self.assertEqual(payload[0]["size"], len(media_bytes))
        self.assertTrue(payload[0]["data_url"].startswith("data:image/png;base64,"))

    async def test_verification_media_payload_preserves_animated_gif(self):
        media_bytes = b"GIF89a-fake"
        message = FakeMessage("请选择正确验证码", [[callback_button("zk55")]], media_bytes=media_bytes, mime_type="image/gif")
        match = VerificationMatch(
            True,
            0.8,
            "button_quiz",
            "ButtonQuizHandler",
            message,
            "123",
            1001,
            message.text,
            [{"text": "zk55", "type": "callback"}],
            [],
            "当前验证类型需人工处理",
        )
        request = GroupVerificationRequest(
            task_id=77,
            account_id=88,
            group_link="https://t.me/example_group",
            entity=SimpleNamespace(id=1001),
            client=None,
            source="test",
        )

        payload = await _build_verification_media_payload(request, match)

        self.assertEqual(payload[0]["type"], "image")
        self.assertEqual(payload[0]["mime"], "image/gif")
        self.assertEqual(payload[0]["size"], len(media_bytes))
        self.assertTrue(payload[0]["data_url"].startswith("data:image/gif;base64,"))

    async def test_verification_media_payload_infers_gif_mime_from_document_filename(self):
        media_bytes = b"GIF89a-fake"
        message = FakeMessage("请选择正确验证码", [[callback_button("zk55")]], media_bytes=media_bytes, mime_type="application/octet-stream")
        message.media = SimpleNamespace(document=SimpleNamespace(mime_type="", attributes=[SimpleNamespace(file_name="captcha.gif")]))
        match = VerificationMatch(
            True,
            0.8,
            "button_quiz",
            "ButtonQuizHandler",
            message,
            "123",
            1001,
            message.text,
            [{"text": "zk55", "type": "callback"}],
            [],
            "当前验证类型需人工处理",
        )
        request = GroupVerificationRequest(
            task_id=77,
            account_id=88,
            group_link="https://t.me/example_group",
            entity=SimpleNamespace(id=1001),
            client=None,
            source="test",
        )

        payload = await _build_verification_media_payload(request, match)

        self.assertEqual(payload[0]["type"], "image")
        self.assertEqual(payload[0]["mime"], "image/gif")
        self.assertTrue(payload[0]["data_url"].startswith("data:image/gif;base64,"))

    async def test_verification_media_payload_preserves_telegram_animation_document(self):
        class DocumentAttributeAnimatedFake:
            pass

        media_bytes = b"fake-mp4-animation"
        message = FakeMessage("请选择正确验证码", [[callback_button("zk55")]], media_bytes=None)
        message._media_bytes = media_bytes
        message.file = SimpleNamespace(mime_type="video/mp4", attributes=[DocumentAttributeAnimatedFake()])
        message.photo = None
        match = VerificationMatch(
            True,
            0.8,
            "button_quiz",
            "ButtonQuizHandler",
            message,
            "123",
            1001,
            message.text,
            [{"text": "zk55", "type": "callback"}],
            [],
            "当前验证类型需人工处理",
        )
        request = GroupVerificationRequest(
            task_id=77,
            account_id=88,
            group_link="https://t.me/example_group",
            entity=SimpleNamespace(id=1001),
            client=None,
            source="test",
        )

        payload = await _build_verification_media_payload(request, match)

        self.assertEqual(payload[0]["type"], "video")
        self.assertEqual(payload[0]["mime"], "video/mp4")
        self.assertEqual(payload[0]["size"], len(media_bytes))
        self.assertTrue(payload[0]["data_url"].startswith("data:video/mp4;base64,"))

    async def test_verification_media_payload_records_unavailable_media_reason(self):
        class UnavailableMediaMessage(FakeMessage):
            async def download_media(self, file=bytes):
                raise RuntimeError("download failed")

        message = UnavailableMediaMessage("请选择正确验证码", [[callback_button("zk55")]], media_bytes=b"fake-image")
        match = VerificationMatch(
            True,
            0.8,
            "button_quiz",
            "ButtonQuizHandler",
            message,
            "123",
            1001,
            message.text,
            [{"text": "zk55", "type": "callback"}],
            [],
            "当前验证类型需人工处理",
        )
        request = GroupVerificationRequest(
            task_id=77,
            account_id=88,
            group_link="https://t.me/example_group",
            entity=SimpleNamespace(id=1001),
            client=None,
            source="test",
        )

        payload = await _build_verification_media_payload(request, match)

        self.assertEqual(payload, [{"type": "image", "mime": "image/png", "skipped": True, "reason": "media_unavailable"}])

    async def test_button_quiz_with_confident_ai_decision_auto_clicks(self):
        clicked = {}
        recorded = {}
        media_bytes = b"fake-image"
        message = FakeMessage("请选择正确验证码", [[callback_button("cadd"), callback_button("8KwC")]], media_bytes=media_bytes)
        match = VerificationMatch(
            True,
            0.8,
            "button_quiz",
            "ButtonQuizHandler",
            message,
            "123",
            1001,
            message.text,
            [
                {"text": "cadd", "type": "callback", "data": "ok", "data_encoding": "text"},
                {"text": "8KwC", "type": "callback", "data": "no", "data_encoding": "text"},
            ],
            [],
            "检测到按钮问答验证",
        )
        request = GroupVerificationRequest(
            task_id=77,
            account_id=88,
            group_link="https://t.me/example_group",
            entity=SimpleNamespace(id=1001),
            client=object(),
            source="test",
        )

        original_solve = runtime.solve_verification_captcha
        original_click = runtime.click_verification_callback
        original_record = runtime.record_verification

        async def fake_solve(*args, **kwargs):
            return {"ok": True, "selected_text": "cadd", "confidence": 0.96, "reason": "matched image text"}

        async def fake_click(client, chat_id, message_id, button, *, group_link=""):
            clicked["button"] = button
            clicked["message_id"] = message_id

        async def fake_record(*args, **kwargs):
            recorded["args"] = args

        try:
            runtime.solve_verification_captcha = fake_solve
            runtime.click_verification_callback = fake_click
            runtime.record_verification = fake_record

            outcome = await _handle_auto(request, match)
        finally:
            runtime.solve_verification_captcha = original_solve
            runtime.click_verification_callback = original_click
            runtime.record_verification = original_record

        self.assertEqual(outcome.status, "auto_completed")
        self.assertEqual(clicked["button"]["text"], "cadd")
        self.assertEqual(recorded["args"][6], 0.96)

    def test_arithmetic_challenge_solver_accepts_only_safe_supported_expressions(self):
        self.assertEqual(runtime._solve_arithmetic_challenge("请完成入群验证：\n\n5 + 3 = ?"), "8")
        self.assertEqual(runtime._solve_arithmetic_challenge("(12 - 2) × 3 = ?"), "30")
        self.assertEqual(runtime._solve_arithmetic_challenge("5 ** 3 = ?"), "")
        self.assertEqual(runtime._solve_arithmetic_challenge("5 / 0 = ?"), "")
        self.assertEqual(runtime._solve_arithmetic_challenge("请点击 8 完成验证"), "")

    async def test_group_arithmetic_button_quiz_clicks_exact_answer(self):
        clicked = {}
        recorded = {}
        message = FakeMessage(
            "👋 欢迎 [monday](tg://user?id=8772346609) 加入群组。\n请在 300 秒内完成入群验证：\n\n5 + 3 = ?",
            [[callback_button("9"), callback_button("13"), callback_button("6"), callback_button("12"), callback_button("3"), callback_button("8")]],
        )
        match = await _match_message(message, 1001)
        self.assertIsNotNone(match)
        self.assertEqual(match.verification_type, "button_quiz")
        request = GroupVerificationRequest(
            task_id=77,
            account_id=88,
            group_link="https://t.me/Dbase6",
            entity=SimpleNamespace(id=1001),
            client=object(),
            source="bulk_join_groups",
        )
        original_click = runtime.click_verification_callback
        original_membership = runtime.inspect_group_membership
        original_record = runtime.record_verification
        original_settle = runtime.ARITHMETIC_AUTO_CONFIRM_SETTLE_SECONDS

        async def fake_click(client, chat_id, message_id, button, *, group_link=""):
            clicked["button"] = button

        async def fake_membership(client, group_link):
            return {"known": True, "joined": True, "membership_status": "member", "reason": ""}

        async def fake_record(*args, **kwargs):
            recorded["args"] = args

        try:
            runtime.click_verification_callback = fake_click
            runtime.inspect_group_membership = fake_membership
            runtime.record_verification = fake_record
            runtime.ARITHMETIC_AUTO_CONFIRM_SETTLE_SECONDS = 0

            outcome = await _handle_auto(request, match)
        finally:
            runtime.click_verification_callback = original_click
            runtime.inspect_group_membership = original_membership
            runtime.record_verification = original_record
            runtime.ARITHMETIC_AUTO_CONFIRM_SETTLE_SECONDS = original_settle

        self.assertEqual(outcome.status, "auto_completed")
        self.assertTrue(outcome.can_continue)
        self.assertEqual(clicked["button"]["text"], "8")
        self.assertEqual(recorded["args"][5], "8")
        self.assertEqual(recorded["args"][7], "rule_auto")
        self.assertEqual(outcome.details["answer"], "8")

    async def test_button_quiz_low_confidence_falls_back_with_structured_ai_reason(self):
        captured = {}
        message = FakeMessage("请选择正确验证码", [[callback_button("cadd"), callback_button("8KwC")]], media_bytes=b"fake-image")
        match = VerificationMatch(
            True,
            0.8,
            "button_quiz",
            "ButtonQuizHandler",
            message,
            "123",
            1001,
            message.text,
            [
                {"text": "cadd", "type": "callback", "data": "ok", "data_encoding": "text"},
                {"text": "8KwC", "type": "callback", "data": "no", "data_encoding": "text"},
            ],
            [],
            "检测到按钮问答验证",
        )
        request = GroupVerificationRequest(
            task_id=77,
            account_id=88,
            group_link="https://t.me/example_group",
            entity=SimpleNamespace(id=1001),
            client=object(),
            source="test",
        )

        original_solve = runtime.solve_verification_captcha
        original_click = runtime.click_verification_callback
        original_create_manual = runtime._create_manual_conversation

        async def fake_solve(*args, **kwargs):
            captured["solve_kwargs"] = kwargs
            return {"ok": True, "selected_text": "cadd", "confidence": 0.50, "reason": "matched but uncertain"}

        async def fail_click(*args, **kwargs):
            raise AssertionError("low-confidence captcha must not auto-click")

        async def fake_create_manual(request_arg, match_arg, reason):
            captured["reason"] = reason
            captured["match"] = match_arg
            return runtime.GroupVerificationOutcome("manual_created", False, False, True, match_arg.verification_type, match_arg.handler_name, reason)

        try:
            runtime.solve_verification_captcha = fake_solve
            runtime.click_verification_callback = fail_click
            runtime._create_manual_conversation = fake_create_manual

            outcome = await _handle_auto(request, match)
        finally:
            runtime.solve_verification_captcha = original_solve
            runtime.click_verification_callback = original_click
            runtime._create_manual_conversation = original_create_manual

        self.assertEqual(outcome.status, "manual_created")
        self.assertEqual(captured["solve_kwargs"]["candidate_buttons"], ["cadd", "8KwC"])
        self.assertIn("低于自动点击阈值", captured["reason"])
        decision = captured["match"].metadata["ai_captcha_decision"]
        self.assertFalse(decision["auto_click_allowed"])
        self.assertEqual(decision["manual_fallback_reason"], "confidence_below_threshold")
        self.assertEqual(decision["selected_text"], "cadd")
        self.assertEqual(decision["confidence"], 0.50)
        self.assertIn("低于自动点击阈值", _format_manual_message(captured["match"], captured["reason"]))

    async def test_button_quiz_non_candidate_fallback_sanitizes_ai_error_details(self):
        captured = {}
        secret = "sk-1234567890abcdef"
        message = FakeMessage("请选择正确验证码", [[callback_button("cadd"), callback_button("8KwC")]], media_bytes=b"fake-image")
        match = VerificationMatch(
            True,
            0.8,
            "button_quiz",
            "ButtonQuizHandler",
            message,
            "123",
            1001,
            message.text,
            [
                {"text": "cadd", "type": "callback", "data": "ok", "data_encoding": "text"},
                {"text": "8KwC", "type": "callback", "data": "no", "data_encoding": "text"},
            ],
            [],
            "检测到按钮问答验证",
        )
        request = GroupVerificationRequest(
            task_id=77,
            account_id=88,
            group_link="https://t.me/example_group",
            entity=SimpleNamespace(id=1001),
            client=object(),
            source="test",
        )

        original_solve = runtime.solve_verification_captcha
        original_create_manual = runtime._create_manual_conversation

        async def fake_solve(*args, **kwargs):
            return {
                "ok": False,
                "selected_text": "wrong",
                "confidence": 0.99,
                "reason": "selected_button_not_in_candidates",
                "message": f"Authorization: Bearer {secret}",
                "raw": f"image answer debug {secret}",
            }

        async def fake_create_manual(request_arg, match_arg, reason):
            captured["reason"] = reason
            captured["match"] = match_arg
            return runtime.GroupVerificationOutcome("manual_created", False, False, True, match_arg.verification_type, match_arg.handler_name, reason)

        try:
            runtime.solve_verification_captcha = fake_solve
            runtime._create_manual_conversation = fake_create_manual

            outcome = await _handle_auto(request, match)
        finally:
            runtime.solve_verification_captcha = original_solve
            runtime._create_manual_conversation = original_create_manual

        self.assertEqual(outcome.status, "manual_created")
        self.assertIn("不在候选按钮", captured["reason"])
        decision = captured["match"].metadata["ai_captcha_decision"]
        self.assertEqual(decision["manual_fallback_reason"], "selected_button_not_in_candidates")
        self.assertNotIn("raw", decision)
        self.assertNotIn(secret, json.dumps(decision, ensure_ascii=False))
        self.assertNotIn("image answer debug", json.dumps(decision, ensure_ascii=False))


class BotPrivateVerificationStartTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._original_api_db_path = app_api.DB_PATH
        self._original_timeout = app_api.BOT_REPLY_POLL_TIMEOUT_SECONDS
        self._original_interval = app_api.BOT_REPLY_POLL_INTERVAL_SECONDS
        self.db_path = Path(self._tmp.name) / "db.sqlite3"
        app_api.DB_PATH = self.db_path
        app_api.BOT_REPLY_POLL_TIMEOUT_SECONDS = 0.08
        app_api.BOT_REPLY_POLL_INTERVAL_SECONDS = 0.001
        async with aiosqlite.connect(self.db_path) as db:
            await db.executescript(
                """
                CREATE TABLE conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL DEFAULT 1,
                    account_id INTEGER,
                    status TEXT NOT NULL DEFAULT 'pending_verification',
                    verification_data TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE conversation_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id INTEGER NOT NULL,
                    role TEXT NOT NULL DEFAULT 'system',
                    text TEXT NOT NULL DEFAULT '',
                    tg_message_id TEXT NOT NULL DEFAULT '',
                    verification_buttons TEXT NOT NULL DEFAULT '',
                    verification_media TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            cursor = await db.execute("INSERT INTO conversations(account_id, verification_data) VALUES (88, '{}')")
            self.conversation_id = int(cursor.lastrowid)
            await db.commit()

    async def asyncTearDown(self):
        app_api.DB_PATH = self._original_api_db_path
        app_api.BOT_REPLY_POLL_TIMEOUT_SECONDS = self._original_timeout
        app_api.BOT_REPLY_POLL_INTERVAL_SECONDS = self._original_interval
        app_db.TELEGRAM_CLIENTS.pop(88, None)
        self._tmp.cleanup()

    async def _message_texts(self):
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute("SELECT role, text, tg_message_id FROM conversation_messages ORDER BY id")
            rows = await cursor.fetchall()
            await cursor.close()
        return [(row[0], row[1], row[2]) for row in rows]

    async def _message_rows(self):
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT role, text, tg_message_id, verification_media FROM conversation_messages ORDER BY id"
            )
            rows = await cursor.fetchall()
            await cursor.close()
        return [dict(row) for row in rows]

    async def test_start_bot_verification_polls_and_appends_delayed_reply(self):
        class FakeClient:
            def __init__(self):
                self.iter_calls = 0

            async def get_entity(self, username):
                return SimpleNamespace(id=7001, username=username)

            async def send_message(self, peer, text):
                return SimpleNamespace(id=10, out=True, raw_text=text)

            async def iter_messages(self, peer, limit=6):
                self.iter_calls += 1
                messages = [] if self.iter_calls == 1 else [
                    SimpleNamespace(
                        id=11,
                        out=False,
                        raw_text="请选择正确答案 9 + 1",
                        message="请选择正确答案 9 + 1",
                        text="请选择正确答案 9 + 1",
                        reply_markup=None,
                        media=None,
                    )
                ]
                for message in messages:
                    yield message

        result = await _start_bot_verification(
            self.conversation_id,
            FakeClient(),
            {"type": "url", "url": "https://t.me/GuardBot?start=abc"},
        )

        self.assertTrue(result["ok"])
        texts = self._text_blob(await self._message_texts())
        self.assertIn("Bot verification started: @GuardBot", texts)
        self.assertIn("🤖 @GuardBot", texts)
        self.assertIn("请选择正确答案 9 + 1", texts)
        self.assertNotIn("No bot verification reply", texts)

    async def test_start_bot_verification_appends_actionable_status_when_no_reply(self):
        class SilentClient:
            async def get_entity(self, username):
                return SimpleNamespace(id=7001, username=username)

            async def send_message(self, peer, text):
                return SimpleNamespace(id=20, out=True, raw_text=text)

            async def iter_messages(self, peer, limit=6):
                if False:
                    yield None

        result = await _start_bot_verification(
            self.conversation_id,
            SilentClient(),
            {"type": "url", "url": "https://t.me/GuardBot?start=abc"},
        )

        self.assertTrue(result["ok"])
        texts = self._text_blob(await self._message_texts())
        self.assertIn("Bot verification started: @GuardBot", texts)
        self.assertIn("未收到 @GuardBot 的 Bot 验证回复", texts)
        self.assertIn("No bot verification reply was received", texts)
        self.assertIn("reopen the Telegram-side group verification", texts)

    async def test_start_bot_verification_includes_bounded_prior_captcha_context_for_shown_above_prompt(self):
        class CaptchaMessage:
            def __init__(self, message_id, text, *, media_bytes=None, out=False):
                self.id = message_id
                self.out = out
                self.raw_text = text
                self.message = text
                self.text = text
                self.reply_markup = None
                self.media = object() if media_bytes is not None else None
                self.file = SimpleNamespace(mime_type="image/png") if media_bytes is not None else None
                self.photo = object() if media_bytes is not None else None
                self._media_bytes = media_bytes

            async def download_media(self, file=bytes):
                return self._media_bytes

        class ContextClient:
            async def get_entity(self, username):
                return SimpleNamespace(id=7001, username=username)

            async def send_message(self, peer, text):
                return SimpleNamespace(id=100, out=True, raw_text=text)

            async def iter_messages(self, peer, limit=8):
                messages = [
                    CaptchaMessage(101, "Type the text shown above. You have 3 attempt(s)."),
                    CaptchaMessage(100, "/start abc", out=True),
                    CaptchaMessage(98, "Captcha image is above this prompt", media_bytes=b"captcha-image"),
                    CaptchaMessage(96, "unrelated old bot message"),
                ]
                for message in messages[-limit:]:
                    yield message

        result = await _start_bot_verification(
            self.conversation_id,
            ContextClient(),
            {"type": "url", "url": "https://t.me/GuardBot?start=abc"},
        )

        self.assertTrue(result["ok"])
        rows = await self._message_rows()
        texts = self._text_blob([(row["role"], row["text"], row["tg_message_id"]) for row in rows])
        self.assertIn("Captcha image is above this prompt", texts)
        self.assertIn("Type the text shown above. You have 3 attempt(s).", texts)
        self.assertNotIn("unrelated old bot message", texts)
        media_rows = [row for row in rows if row["tg_message_id"] == "bot:98"]
        self.assertEqual(len(media_rows), 1)
        media = json.loads(media_rows[0]["verification_media"])
        self.assertEqual(media[0]["type"], "image")
        self.assertEqual(media[0]["size"], len(b"captcha-image"))
        self.assertTrue(media[0]["data_url"].startswith("data:image/png;base64,"))
        self.assertNotIn("No bot verification reply", texts)

    async def test_prior_captcha_context_uses_message_count_not_numeric_id_distance(self):
        class CaptchaMessage:
            def __init__(self, message_id, text, *, media_bytes=None, out=False):
                self.id = message_id
                self.out = out
                self.raw_text = text
                self.message = text
                self.text = text
                self.reply_markup = None
                self.media = object() if media_bytes is not None else None
                self.file = SimpleNamespace(mime_type="image/png") if media_bytes is not None else None
                self.photo = object() if media_bytes is not None else None
                self._media_bytes = media_bytes

            async def download_media(self, file=bytes):
                return self._media_bytes

        class ContextClient:
            async def get_entity(self, username):
                return SimpleNamespace(id=7001, username=username)

            async def send_message(self, peer, text):
                return SimpleNamespace(id=1000, out=True, raw_text=text)

            async def iter_messages(self, peer, limit=8):
                messages = [
                    CaptchaMessage(1001, "Type the text shown above. You have 3 attempt(s)."),
                    CaptchaMessage(1000, "/start abc", out=True),
                    CaptchaMessage(900, "Captcha image separated by service messages", media_bytes=b"captcha-image"),
                    CaptchaMessage(100, "unrelated old bot message"),
                ]
                for message in messages[-limit:]:
                    yield message

        result = await _start_bot_verification(
            self.conversation_id,
            ContextClient(),
            {"type": "url", "url": "https://t.me/GuardBot?start=abc"},
        )

        self.assertTrue(result["ok"])
        rows = await self._message_rows()
        texts = self._text_blob([(row["role"], row["text"], row["tg_message_id"]) for row in rows])
        self.assertIn("Captcha image separated by service messages", texts)
        self.assertIn("Type the text shown above. You have 3 attempt(s).", texts)
        self.assertNotIn("unrelated old bot message", texts)

    async def _insert_bot_control_message(self, controls):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE conversations SET verification_data = ? WHERE id = ?",
                (json.dumps({"bot_interaction": {"bot_username": "nmnmfunbot"}}, ensure_ascii=False), self.conversation_id),
            )
            await db.execute(
                "INSERT INTO conversation_messages(conversation_id, role, text, tg_message_id, verification_buttons) VALUES (?, 'system', ?, 'bot:123', ?)",
                (self.conversation_id, "🤖 @nmnmfunbot\n入群验证", json.dumps(controls, ensure_ascii=False)),
            )
            await db.commit()

    async def test_bot_private_url_button_joins_public_channel(self):
        await self._insert_bot_control_message([
            {"index": 0, "text": "加入频道", "type": "url", "action_hint": "unsupported_bot_url", "url": "https://t.me/example_channel"}
        ])

        class JoinClient:
            def __init__(self):
                self.requests = []

            async def get_entity(self, username):
                return SimpleNamespace(id=7001, username=username)

            async def iter_messages(self, peer, limit=6):
                if False:
                    yield None

            async def __call__(self, request):
                self.requests.append(type(request).__name__)

        class FakeRequest:
            async def json(self):
                return {"message_id": 123, "control_index": 0}

        client = JoinClient()
        app_db.TELEGRAM_CLIENTS[88] = client

        result = await app_api.click_bot_verification_control(self.conversation_id, FakeRequest())

        self.assertTrue(result["ok"])
        self.assertEqual(client.requests, ["JoinChannelRequest"])
        texts = self._text_blob(await self._message_texts())
        self.assertIn("Bot option selected: 加入频道", texts)

    async def test_bot_private_url_button_imports_invite_link(self):
        await self._insert_bot_control_message([
            {"index": 0, "text": "加入频道", "type": "url", "action_hint": "unsupported_bot_url", "url": "https://t.me/+InviteHash"}
        ])

        class InviteClient:
            def __init__(self):
                self.requests = []

            async def get_entity(self, username):
                return SimpleNamespace(id=7001, username=username)

            async def iter_messages(self, peer, limit=6):
                if False:
                    yield None

            async def __call__(self, request):
                self.requests.append(type(request).__name__)

        class FakeRequest:
            async def json(self):
                return {"message_id": 123, "control_index": 0}

        client = InviteClient()
        app_db.TELEGRAM_CLIENTS[88] = client

        result = await app_api.click_bot_verification_control(self.conversation_id, FakeRequest())

        self.assertTrue(result["ok"])
        self.assertEqual(client.requests, ["ImportChatInviteRequest"])

    async def test_bot_private_url_button_imports_joinchat_invite_link(self):
        await self._insert_bot_control_message([
            {"index": 0, "text": "加入频道", "type": "url", "action_hint": "unsupported_bot_url", "url": "https://t.me/joinchat/InviteHash"}
        ])

        class JoinChatInviteClient:
            def __init__(self):
                self.requests = []

            async def get_entity(self, username):
                return SimpleNamespace(id=7001, username=username)

            async def iter_messages(self, peer, limit=6):
                if False:
                    yield None

            async def __call__(self, request):
                self.requests.append(type(request).__name__)

        class FakeRequest:
            async def json(self):
                return {"message_id": 123, "control_index": 0}

        client = JoinChatInviteClient()
        app_db.TELEGRAM_CLIENTS[88] = client

        result = await app_api.click_bot_verification_control(self.conversation_id, FakeRequest())

        self.assertTrue(result["ok"])
        self.assertEqual(client.requests, ["ImportChatInviteRequest"])

    async def test_bot_private_non_telegram_url_remains_unsupported(self):
        await self._insert_bot_control_message([
            {"index": 0, "text": "打开网页", "type": "url", "action_hint": "unsupported_bot_url", "url": "https://example.com"}
        ])

        class ExternalUrlClient:
            def __init__(self):
                self.requests = []

            async def get_entity(self, username):
                return SimpleNamespace(id=7001, username=username)

            async def __call__(self, request):
                self.requests.append(type(request).__name__)

        class FakeRequest:
            async def json(self):
                return {"message_id": 123, "control_index": 0}

        client = ExternalUrlClient()
        app_db.TELEGRAM_CLIENTS[88] = client

        result = await app_api.click_bot_verification_control(self.conversation_id, FakeRequest())

        self.assertFalse(result["ok"])
        self.assertIn("Bot URL 控件暂不支持", result["message"])
        self.assertEqual(client.requests, [])

    @staticmethod
    def _text_blob(rows):
        return "\n".join(row[1] for row in rows)


class StaleCallbackRefreshTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._original_runtime_db_path = runtime.DB_PATH
        self._original_api_db_path = app_api.DB_PATH
        self.db_path = Path(self._tmp.name) / "db.sqlite3"
        runtime.DB_PATH = self.db_path
        app_api.DB_PATH = self.db_path
        async with aiosqlite.connect(self.db_path) as db:
            await db.executescript(
                """
                CREATE TABLE conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL DEFAULT 77,
                    account_id INTEGER NOT NULL DEFAULT 88,
                    source_group_link TEXT NOT NULL DEFAULT '',
                    group_link TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending_verification',
                    reply_mode TEXT NOT NULL DEFAULT 'manual',
                    verification_type TEXT NOT NULL DEFAULT 'button_quiz',
                    verification_data TEXT NOT NULL DEFAULT '{}',
                    reason TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE conversation_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id INTEGER NOT NULL,
                    role TEXT NOT NULL DEFAULT 'system',
                    text TEXT NOT NULL DEFAULT '',
                    tg_message_id TEXT NOT NULL DEFAULT '',
                    verification_buttons TEXT NOT NULL DEFAULT '',
                    verification_media TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            await db.commit()
        app_db.TELEGRAM_CLIENTS.pop(88, None)

    async def asyncTearDown(self):
        runtime.DB_PATH = self._original_runtime_db_path
        app_api.DB_PATH = self._original_api_db_path
        app_db.TELEGRAM_CLIENTS.pop(88, None)
        self._tmp.cleanup()

    async def _insert_pending_conversation(self):
        verification_data = {
            "source": "bulk_join_groups",
            "task_id": 77,
            "account_id": 88,
            "group_link": "https://t.me/example_group",
            "chat_id": "1001",
            "message_id": "111",
            "question": "旧验证题目",
            "buttons": [{"text": "旧按钮", "type": "callback", "data": "old", "data_encoding": "text"}],
            "channel_links": [],
            "debug_snapshot": {"version": "old"},
            "media": [],
            "action_history": [],
        }
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """
                INSERT INTO conversations(task_id, account_id, source_group_link, group_link, status, reply_mode, verification_type, verification_data, reason)
                VALUES (77, 88, 'https://t.me/example_group', 'https://t.me/example_group', 'pending_verification', 'manual', 'button_quiz', ?, '等待人工验证')
                """,
                (json.dumps(verification_data, ensure_ascii=False),),
            )
            conversation_id = int(cursor.lastrowid)
            await db.execute(
                "INSERT INTO conversation_messages(conversation_id, role, text, verification_buttons, verification_media) VALUES (?, 'system', ?, ?, ?)",
                (
                    conversation_id,
                    "旧验证消息",
                    json.dumps(verification_data["buttons"], ensure_ascii=False),
                    json.dumps([], ensure_ascii=False),
                ),
            )
            await db.commit()
        return conversation_id

    async def _fetch_conversation(self, conversation_id):
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,))
            row = await cursor.fetchone()
            await cursor.close()
        return dict(row) if row else None

    async def _fetch_messages(self, conversation_id):
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM conversation_messages WHERE conversation_id = ? ORDER BY id",
                (conversation_id,),
            )
            rows = await cursor.fetchall()
            await cursor.close()
        return [dict(row) for row in rows]

    async def test_refresh_manual_verification_snapshot_updates_existing_verification_message(self):
        conversation_id = await self._insert_pending_conversation()

        class RefreshClient:
            async def get_entity(self, target):
                return SimpleNamespace(id=1001, title="Example Group")

            async def get_me(self):
                return SimpleNamespace(id=88, username="current_user", first_name="Current", last_name="User", phone="123456")

            async def iter_messages(self, peer, limit=15):
                message = FakeMessage(
                    "请在 2 分钟内点击下方按钮完成验证，否则将被移除",
                    [[callback_button("新按钮")]],
                    media_bytes=b"new-image",
                )
                message.id = 222
                yield message

            def add_event_handler(self, handler, event):
                return None

            def remove_event_handler(self, handler):
                return None

        result = await refresh_manual_verification_snapshot(conversation_id, RefreshClient())

        self.assertTrue(result["ok"])
        self.assertTrue(result["refreshed"])
        self.assertEqual(result["message"], STALE_CALLBACK_REFRESHED_USER_MESSAGE)

        conversation = await self._fetch_conversation(conversation_id)
        verification_data = json.loads(conversation["verification_data"])
        messages = await self._fetch_messages(conversation_id)

        self.assertEqual(conversation["status"], "pending_verification")
        self.assertEqual(verification_data["message_id"], "222")
        self.assertEqual(verification_data["chat_id"], "1001")
        self.assertEqual(verification_data["question"], "请在 2 分钟内点击下方按钮完成验证，否则将被移除")
        self.assertEqual(verification_data["buttons"][0]["text"], "新按钮")
        self.assertEqual(verification_data["reason"], STALE_CALLBACK_REFRESHED_USER_MESSAGE)
        self.assertEqual(len(messages), 1)
        self.assertIn("新按钮", messages[0]["text"])
        self.assertEqual(json.loads(messages[0]["verification_buttons"])[0]["text"], "新按钮")
        self.assertEqual(json.loads(messages[0]["verification_media"])[0]["type"], "image")

    async def test_click_verification_button_stale_callback_refreshes_snapshot_and_returns_recovery_message(self):
        conversation_id = await self._insert_pending_conversation()

        class RouteClient:
            async def get_entity(self, target):
                return SimpleNamespace(id=1001, title="Example Group")

            async def get_me(self):
                return SimpleNamespace(id=88, username="current_user", first_name="Current", last_name="User", phone="123456")

            async def iter_messages(self, peer, limit=15):
                message = FakeMessage(
                    "请在 2 分钟内点击下方按钮完成验证，否则将被移除",
                    [[callback_button("刷新后按钮")]],
                    media_bytes=b"new-image",
                )
                message.id = 333
                yield message

            def add_event_handler(self, handler, event):
                return None

            def remove_event_handler(self, handler):
                return None

        class FakeRequest:
            async def json(self):
                return {"button_index": 0}

        app_db.TELEGRAM_CLIENTS[88] = RouteClient()
        original_click = app_api.click_verification_callback
        original_risk = app_api._check_group_reply_risk

        async def fake_click(*args, **kwargs):
            raise RuntimeError("The specified message ID is invalid or you can't do that operation on such message (caused by GetBotCallbackAnswerRequest)")

        async def allow_risk(*args, **kwargs):
            return {"allow": True}

        try:
            app_api.click_verification_callback = fake_click
            app_api._check_group_reply_risk = allow_risk
            result = await app_api.click_verification_button(conversation_id, FakeRequest())
        finally:
            app_api.click_verification_callback = original_click
            app_api._check_group_reply_risk = original_risk

        self.assertFalse(result["ok"])
        self.assertTrue(result["verification_refreshed"])
        self.assertEqual(result["message"], STALE_CALLBACK_REFRESHED_USER_MESSAGE)

        conversation = await self._fetch_conversation(conversation_id)
        verification_data = json.loads(conversation["verification_data"])
        messages = await self._fetch_messages(conversation_id)

        self.assertEqual(verification_data["message_id"], "333")
        self.assertEqual(verification_data["buttons"][0]["text"], "刷新后按钮")
        self.assertEqual(len(messages), 1)
        self.assertEqual(json.loads(messages[0]["verification_buttons"])[0]["text"], "刷新后按钮")

    async def test_click_verification_button_stale_callback_keeps_original_message_when_refresh_finds_nothing(self):
        conversation_id = await self._insert_pending_conversation()

        class NoRefreshClient:
            async def get_entity(self, target):
                return SimpleNamespace(id=1001, title="Example Group")

            async def get_me(self):
                return SimpleNamespace(id=88, username="current_user", first_name="Current", last_name="User", phone="123456")

            async def iter_messages(self, peer, limit=15):
                if False:
                    yield None

            def add_event_handler(self, handler, event):
                return None

            def remove_event_handler(self, handler):
                return None

        class FakeRequest:
            async def json(self):
                return {"button_index": 0}

        app_db.TELEGRAM_CLIENTS[88] = NoRefreshClient()
        original_click = app_api.click_verification_callback
        original_risk = app_api._check_group_reply_risk

        async def fake_click(*args, **kwargs):
            raise RuntimeError("The specified message ID is invalid or you can't do that operation on such message (caused by GetBotCallbackAnswerRequest)")

        async def allow_risk(*args, **kwargs):
            return {"allow": True}

        try:
            app_api.click_verification_callback = fake_click
            app_api._check_group_reply_risk = allow_risk
            result = await app_api.click_verification_button(conversation_id, FakeRequest())
        finally:
            app_api.click_verification_callback = original_click
            app_api._check_group_reply_risk = original_risk

        self.assertFalse(result["ok"])
        self.assertFalse(result["verification_refreshed"])
        self.assertEqual(result["message"], STALE_CALLBACK_USER_MESSAGE)

        conversation = await self._fetch_conversation(conversation_id)
        verification_data = json.loads(conversation["verification_data"])
        messages = await self._fetch_messages(conversation_id)

        self.assertEqual(verification_data["message_id"], "111")
        self.assertEqual(verification_data["buttons"][0]["text"], "旧按钮")
        self.assertEqual(len(messages), 1)
        self.assertEqual(json.loads(messages[0]["verification_buttons"])[0]["text"], "旧按钮")

    async def test_refresh_prefers_changed_snapshot_over_unchanged_higher_rank_old_match(self):
        conversation_id = await self._insert_pending_conversation()

        class RefreshClient:
            async def get_entity(self, target):
                return SimpleNamespace(id=1001, title="Example Group")

            async def get_me(self):
                return SimpleNamespace(id=88, username="current_user", first_name="Current", last_name="User", phone="123456")

            async def iter_messages(self, peer, limit=15):
                old_message = FakeMessage(
                    "欢迎 [Current User](tg://user?id=88) 加入，请在 2 分钟内点击下方按钮完成验证，否则将被移除",
                    [[callback_button("旧按钮")]],
                )
                old_message.id = 111
                new_message = FakeMessage(
                    "请在 2 分钟内点击下方按钮完成验证，否则将被移除",
                    [[callback_button("新按钮")]],
                    media_bytes=b"new-image",
                )
                new_message.id = 444
                yield old_message
                yield new_message

            def add_event_handler(self, handler, event):
                return None

            def remove_event_handler(self, handler):
                return None

        result = await refresh_manual_verification_snapshot(conversation_id, RefreshClient())

        self.assertTrue(result["ok"])
        self.assertTrue(result["refreshed"])
        conversation = await self._fetch_conversation(conversation_id)
        verification_data = json.loads(conversation["verification_data"])
        self.assertEqual(verification_data["message_id"], "444")
        self.assertEqual(verification_data["buttons"][0]["text"], "新按钮")

    async def test_refresh_updates_group_verification_row_without_overwriting_bot_message(self):
        conversation_id = await self._insert_pending_conversation()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO conversation_messages(conversation_id, role, text, tg_message_id, verification_buttons, verification_media) VALUES (?, 'system', ?, ?, ?, ?)",
                (
                    conversation_id,
                    "🤖 @GuardBot\n请选择正确答案",
                    "bot:901",
                    json.dumps([{"text": "14", "type": "poll_option", "action_hint": "bot_poll_option"}], ensure_ascii=False),
                    json.dumps([], ensure_ascii=False),
                ),
            )
            await db.commit()

        class RefreshClient:
            async def get_entity(self, target):
                return SimpleNamespace(id=1001, title="Example Group")

            async def get_me(self):
                return SimpleNamespace(id=88, username="current_user", first_name="Current", last_name="User", phone="123456")

            async def iter_messages(self, peer, limit=15):
                message = FakeMessage(
                    "请在 2 分钟内点击下方按钮完成验证，否则将被移除",
                    [[callback_button("新按钮")]],
                    media_bytes=b"new-image",
                )
                message.id = 555
                yield message

            def add_event_handler(self, handler, event):
                return None

            def remove_event_handler(self, handler):
                return None

        result = await refresh_manual_verification_snapshot(conversation_id, RefreshClient())

        self.assertTrue(result["ok"])
        self.assertTrue(result["refreshed"])
        messages = await self._fetch_messages(conversation_id)
        group_rows = [row for row in messages if not str(row.get("tg_message_id") or "").startswith("bot:")]
        bot_rows = [row for row in messages if str(row.get("tg_message_id") or "").startswith("bot:")]
        self.assertEqual(len(group_rows), 1)
        self.assertEqual(len(bot_rows), 1)
        self.assertEqual(json.loads(group_rows[0]["verification_buttons"])[0]["text"], "新按钮")
        self.assertIn("@GuardBot", bot_rows[0]["text"])
        self.assertEqual(json.loads(bot_rows[0]["verification_buttons"])[0]["text"], "14")


class GroupVerificationFinalizeBulkJoinTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._original_app_db_path = app_db.DB_PATH
        self._original_runtime_db_path = runtime.DB_PATH
        self._original_api_db_path = app_api.DB_PATH
        self.db_path = Path(self._tmp.name) / "db.sqlite3"
        app_db.DB_PATH = self.db_path
        runtime.DB_PATH = self.db_path
        app_api.DB_PATH = self.db_path
        await app_db.initialize_database()

    async def asyncTearDown(self):
        app_db.DB_PATH = self._original_app_db_path
        runtime.DB_PATH = self._original_runtime_db_path
        app_api.DB_PATH = self._original_api_db_path
        app_db.TELEGRAM_CLIENTS.pop(88, None)
        self._tmp.cleanup()

    async def _seed_bulk_join_pending_conversation(self, *, source="bulk_join_groups", target_count=1, target_success_count=0, conversation_group_link="https://t.me/example_group", verification_overrides=None, target_overrides=None):
        target_overrides = target_overrides or {}
        target_group_link = str(target_overrides.get("group_link") or "https://t.me/example_group")
        target_display_link = str(target_overrides.get("display_link") or target_group_link)
        target_tg_resource_id = int(target_overrides.get("tg_resource_id") or 0)
        target_tg_chat_id = str(target_overrides.get("tg_chat_id") or "1001")
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO tasks(id, name, category, behavior_mode, group_links, account_ids, status)
                VALUES (77, 'Stopped bulk join', 'bulk_join_groups', 'bulk_join_groups', ?, '[88]', 'stopped')
                """,
                (json.dumps([target_group_link]),),
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_task_configs(task_id, target_accounts_per_group, manual_account_ids)
                VALUES (77, ?, '[88]')
                """,
                (target_count,),
            )
            cursor = await db.execute(
                """
                INSERT INTO bulk_join_group_targets(task_id, tg_resource_id, group_link, display_link, group_name, tg_chat_id, target_count, success_count, skipped_count, status, error_code, error_message)
                VALUES (77, ?, ?, ?, 'Example Group', ?, ?, ?, 1, 'running', 'PENDING_VERIFICATION', '等待人工验证')
                """,
                (target_tg_resource_id, target_group_link, target_display_link, target_tg_chat_id, target_count, target_success_count),
            )
            target_id = int(cursor.lastrowid)
            await db.execute(
                """
                INSERT INTO bulk_join_group_attempts(task_id, target_id, account_id, status, error_code, error_message)
                VALUES (77, ?, 88, 'skipped', 'PENDING_VERIFICATION', '等待人工验证')
                """,
                (target_id,),
            )
            await db.execute(
                """
                INSERT INTO bulk_join_group_account_states(task_id, account_id, status, skipped_count, error_message)
                VALUES (77, 88, 'completed', 1, '等待人工验证')
                """
            )
            await db.execute(
                """
                INSERT INTO task_runtime_bindings(task_id, group_link, account_id, status, in_group, exception_reason)
                VALUES (77, ?, 88, 'paused', 1, '等待人工验证')
                """,
                (conversation_group_link,),
            )
            verification_data = {
                "source": source,
                "task_id": 77,
                "account_id": 88,
                "group_link": conversation_group_link,
                "context": {"target_id": target_id},
            }
            if verification_overrides:
                for key, value in verification_overrides.items():
                    if key == "context" and isinstance(value, dict):
                        verification_data.setdefault("context", {}).update(value)
                    else:
                        verification_data[key] = value
            cursor = await db.execute(
                """
                INSERT INTO conversations(task_id, account_id, source_group_link, group_link, status, reply_mode, verification_type, verification_data, reason)
                VALUES (77, 88, ?, ?, 'pending_verification', 'manual', 'button_quiz', ?, '等待人工验证')
                """,
                (conversation_group_link, conversation_group_link, json.dumps(verification_data)),
            )
            conversation_id = int(cursor.lastrowid)
            await db.commit()
        return conversation_id, target_id

    async def test_finalize_bulk_join_manual_verification_rebalances_pending_skipped_attempt_to_success(self):
        conversation_id, target_id = await self._seed_bulk_join_pending_conversation()

        result = await runtime.finalize_manual_verification(conversation_id, action_text="系统确认账号已入群 / Group membership confirmed")

        self.assertTrue(result["ok"])
        self.assertTrue(result["bulk_join_update"]["updated"])
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            attempt = await (await db.execute("SELECT * FROM bulk_join_group_attempts WHERE target_id = ?", (target_id,))).fetchone()
            target = await (await db.execute("SELECT * FROM bulk_join_group_targets WHERE id = ?", (target_id,))).fetchone()
            account_state = await (await db.execute("SELECT * FROM bulk_join_group_account_states WHERE task_id = 77 AND account_id = 88")).fetchone()
            counter_count = await (await db.execute("SELECT COUNT(*) FROM action_counters WHERE account_id = 88 AND kind = 'join'")).fetchone()
            joined = await (await db.execute("SELECT * FROM account_joined_groups WHERE account_id = 88 AND tg_chat_id = '1001'")).fetchone()

        self.assertEqual(attempt["status"], "success")
        self.assertEqual(attempt["error_code"], "")
        self.assertEqual(target["status"], "success")
        self.assertEqual(target["success_count"], 1)
        self.assertEqual(target["skipped_count"], 0)
        self.assertEqual(account_state["success_count"], 1)
        self.assertEqual(account_state["skipped_count"], 0)
        self.assertEqual(counter_count[0], 1)
        self.assertIsNotNone(joined)

    async def test_finalize_bulk_join_manual_verification_matches_stale_target_by_tg_chat_id(self):
        conversation_id, target_id = await self._seed_bulk_join_pending_conversation(
            conversation_group_link="https://t.me/renamed_group",
            verification_overrides={"target_id": 999999, "context": {"target_id": 999999, "tg_chat_id": "-1001001"}},
            target_overrides={"group_link": "example_group", "display_link": "https://t.me/example_group", "tg_chat_id": "1001"},
        )

        result = await runtime.finalize_manual_verification(conversation_id, action_text="confirmed by chat id")

        self.assertTrue(result["ok"])
        self.assertTrue(result["bulk_join_update"]["updated"])
        self.assertEqual(result["bulk_join_update"]["target_id"], target_id)
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            attempt = await (await db.execute("SELECT status, error_code FROM bulk_join_group_attempts WHERE target_id = ?", (target_id,))).fetchone()
            target = await (await db.execute("SELECT status, success_count, skipped_count FROM bulk_join_group_targets WHERE id = ?", (target_id,))).fetchone()
            joined = await (await db.execute("SELECT * FROM account_joined_groups WHERE account_id = 88 AND tg_chat_id = '1001'")).fetchone()

        self.assertEqual(attempt["status"], "success")
        self.assertEqual(attempt["error_code"], "")
        self.assertEqual(target["status"], "success")
        self.assertEqual(target["success_count"], 1)
        self.assertEqual(target["skipped_count"], 0)
        self.assertIsNotNone(joined)

    async def test_finalize_bulk_join_manual_verification_matches_missing_target_by_normalized_link(self):
        conversation_id, target_id = await self._seed_bulk_join_pending_conversation(
            conversation_group_link="HTTPS://T.ME/Example_Group/",
            verification_overrides={"target_id": 0, "context": {"target_id": 0}},
            target_overrides={"group_link": "example_group", "display_link": "https://t.me/example_group"},
        )

        result = await runtime.finalize_manual_verification(conversation_id, action_text="confirmed by normalized link")

        self.assertTrue(result["ok"])
        self.assertTrue(result["bulk_join_update"]["updated"])
        self.assertEqual(result["bulk_join_update"]["target_id"], target_id)
        async with aiosqlite.connect(self.db_path) as db:
            target = await (await db.execute("SELECT status, success_count, skipped_count FROM bulk_join_group_targets WHERE id = ?", (target_id,))).fetchone()
            attempt = await (await db.execute("SELECT status, error_code FROM bulk_join_group_attempts WHERE target_id = ?", (target_id,))).fetchone()

        self.assertEqual(target[0], "success")
        self.assertEqual(target[1], 1)
        self.assertEqual(target[2], 0)
        self.assertEqual(attempt[0], "success")
        self.assertEqual(attempt[1], "")

    async def test_finalize_bulk_join_manual_verification_does_not_broadly_match_ambiguous_pending_attempts(self):
        conversation_id, first_target_id = await self._seed_bulk_join_pending_conversation(
            conversation_group_link="https://t.me/unknown_group",
            verification_overrides={"target_id": 0, "group_link": "https://t.me/unknown_group", "context": {"target_id": 0}},
        )
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                """
                INSERT INTO bulk_join_group_targets(task_id, group_link, display_link, group_name, tg_chat_id, target_count, success_count, skipped_count, status, error_code, error_message)
                VALUES (77, 'https://t.me/another_group', 'https://t.me/another_group', 'Another Group', '2002', 1, 0, 1, 'running', 'PENDING_VERIFICATION', '等待人工验证')
                """
            )
            second_target_id = int(cursor.lastrowid)
            await db.execute(
                """
                INSERT INTO bulk_join_group_attempts(task_id, target_id, account_id, status, error_code, error_message)
                VALUES (77, ?, 88, 'skipped', 'PENDING_VERIFICATION', '等待人工验证')
                """,
                (second_target_id,),
            )
            await db.commit()

        result = await runtime.finalize_manual_verification(conversation_id, action_text="ambiguous")

        self.assertTrue(result["ok"])
        self.assertFalse(result["bulk_join_update"]["updated"])
        self.assertEqual(result["bulk_join_update"]["reason"], "pending_attempt_not_found")
        async with aiosqlite.connect(self.db_path) as db:
            first = await (await db.execute("SELECT status, error_code FROM bulk_join_group_attempts WHERE target_id = ?", (first_target_id,))).fetchone()
            second = await (await db.execute("SELECT status, error_code FROM bulk_join_group_attempts WHERE target_id = ?", (second_target_id,))).fetchone()

        self.assertEqual(first[0], "skipped")
        self.assertEqual(first[1], "PENDING_VERIFICATION")
        self.assertEqual(second[0], "skipped")
        self.assertEqual(second[1], "PENDING_VERIFICATION")

    async def test_finalize_bulk_join_manual_verification_is_idempotent_after_conversation_completed(self):
        conversation_id, target_id = await self._seed_bulk_join_pending_conversation()

        first = await runtime.finalize_manual_verification(conversation_id, action_text="done")
        second = await runtime.finalize_manual_verification(conversation_id, action_text="done again")

        self.assertTrue(first["ok"])
        self.assertFalse(second["ok"])
        async with aiosqlite.connect(self.db_path) as db:
            target = await (await db.execute("SELECT success_count, skipped_count FROM bulk_join_group_targets WHERE id = ?", (target_id,))).fetchone()
            counter_count = await (await db.execute("SELECT COUNT(*) FROM action_counters WHERE account_id = 88 AND kind = 'join'")).fetchone()

        self.assertEqual(target[0], 1)
        self.assertEqual(target[1], 0)
        self.assertEqual(counter_count[0], 1)

    async def test_finalize_non_bulk_manual_verification_does_not_touch_bulk_join_stats(self):
        conversation_id, target_id = await self._seed_bulk_join_pending_conversation(source="manual_chat")

        result = await runtime.finalize_manual_verification(conversation_id, action_text="done")

        self.assertTrue(result["ok"])
        self.assertEqual(result["bulk_join_update"]["reason"], "not_bulk_join_groups")
        async with aiosqlite.connect(self.db_path) as db:
            target = await (await db.execute("SELECT success_count, skipped_count FROM bulk_join_group_targets WHERE id = ?", (target_id,))).fetchone()
            attempt = await (await db.execute("SELECT status, error_code FROM bulk_join_group_attempts WHERE target_id = ?", (target_id,))).fetchone()
            counter_count = await (await db.execute("SELECT COUNT(*) FROM action_counters WHERE account_id = 88 AND kind = 'join'")).fetchone()

        self.assertEqual(target[0], 0)
        self.assertEqual(target[1], 1)
        self.assertEqual(attempt[0], "skipped")
        self.assertEqual(attempt[1], "PENDING_VERIFICATION")
        self.assertEqual(counter_count[0], 0)

    async def test_finalize_bulk_join_does_not_raise_target_success_above_target_count(self):
        conversation_id, target_id = await self._seed_bulk_join_pending_conversation(target_count=1, target_success_count=1)

        result = await runtime.finalize_manual_verification(conversation_id, action_text="done")

        self.assertTrue(result["ok"])
        self.assertTrue(result["bulk_join_update"]["updated"])
        self.assertFalse(result["bulk_join_update"]["target_success_incremented"])
        async with aiosqlite.connect(self.db_path) as db:
            target = await (await db.execute("SELECT success_count, skipped_count, status FROM bulk_join_group_targets WHERE id = ?", (target_id,))).fetchone()
            account_state = await (await db.execute("SELECT success_count, skipped_count FROM bulk_join_group_account_states WHERE task_id = 77 AND account_id = 88")).fetchone()
            attempt = await (await db.execute("SELECT status, error_code FROM bulk_join_group_attempts WHERE target_id = ?", (target_id,))).fetchone()

        self.assertEqual(target[0], 1)
        self.assertEqual(target[1], 0)
        self.assertEqual(target[2], "success")
        self.assertEqual(account_state[0], 1)
        self.assertEqual(account_state[1], 0)
        self.assertEqual(attempt[0], "success")
        self.assertEqual(attempt[1], "")

    async def test_manual_complete_finalizes_when_membership_joined_even_if_muted(self):
        conversation_id, target_id = await self._seed_bulk_join_pending_conversation()
        app_db.TELEGRAM_CLIENTS[88] = SimpleNamespace(is_connected=lambda: True)
        original_membership = app_api.inspect_group_membership
        original_permission = app_api.inspect_group_send_permission
        async def fake_membership(client, link):
            return {"known": True, "joined": True, "membership_status": "member", "reason": ""}

        async def fake_permission(client, link):
            return {"known": True, "can_send_messages": False, "send_permission_status": "muted", "reason": "new member cooldown"}

        app_api.inspect_group_membership = fake_membership
        app_api.inspect_group_send_permission = fake_permission
        try:
            result = await app_api.complete_verification_manually(conversation_id)
        finally:
            app_api.inspect_group_membership = original_membership
            app_api.inspect_group_send_permission = original_permission

        self.assertTrue(result["ok"])
        async with aiosqlite.connect(self.db_path) as db:
            target = await (await db.execute("SELECT status, success_count, skipped_count FROM bulk_join_group_targets WHERE id = ?", (target_id,))).fetchone()
            conversation = await (await db.execute("SELECT status FROM conversations WHERE id = ?", (conversation_id,))).fetchone()
        self.assertEqual(target[0], "success")
        self.assertEqual(target[1], 1)
        self.assertEqual(target[2], 0)
        self.assertEqual(conversation[0], "completed")

    async def test_manual_complete_updates_stopped_bulk_join_task_list_stats(self):
        conversation_id, target_id = await self._seed_bulk_join_pending_conversation()
        app_db.TELEGRAM_CLIENTS[88] = SimpleNamespace(is_connected=lambda: True)
        original_membership = app_api.inspect_group_membership
        original_permission = app_api.inspect_group_send_permission

        async def fake_membership(client, link):
            return {"known": True, "joined": True, "membership_status": "member", "reason": ""}

        async def fake_permission(client, link):
            return {"known": True, "can_send_messages": True, "send_permission_status": "can_send", "reason": ""}

        app_api.inspect_group_membership = fake_membership
        app_api.inspect_group_send_permission = fake_permission
        try:
            result = await app_api.complete_verification_manually(conversation_id)
        finally:
            app_api.inspect_group_membership = original_membership
            app_api.inspect_group_send_permission = original_permission

        self.assertTrue(result["ok"])
        self.assertTrue(result["bulk_join_update"]["updated"])
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            task_status = await (await db.execute("SELECT status FROM tasks WHERE id = 77")).fetchone()
            stats = (await app_db._fetch_bulk_join_stats(db, [77]))[77]
            attempt = await (await db.execute("SELECT status, error_code FROM bulk_join_group_attempts WHERE target_id = ?", (target_id,))).fetchone()

        tasks = await app_db.fetch_tasks()
        task = next(item for item in tasks if int(item["id"]) == 77)
        progress = await app_db.fetch_bulk_join_groups_progress(77)

        self.assertEqual(task_status["status"], "stopped")
        self.assertEqual(attempt["status"], "success")
        self.assertEqual(attempt["error_code"], "")
        self.assertEqual(int(stats["joined_accounts"]), 1)
        self.assertEqual(task["joined_account_count"], 1)
        self.assertEqual(task["target_account_count"], 1)
        self.assertEqual(progress["joined_accounts"], 1)

        second = await runtime.finalize_manual_verification(conversation_id, action_text="done again")
        self.assertFalse(second["ok"])
        tasks_after_repeat = await app_db.fetch_tasks()
        repeated_task = next(item for item in tasks_after_repeat if int(item["id"]) == 77)
        self.assertEqual(repeated_task["joined_account_count"], 1)

    async def test_manual_complete_marks_stopped_bulk_join_target_partial_until_target_count_met(self):
        conversation_id, target_id = await self._seed_bulk_join_pending_conversation(target_count=2)
        app_db.TELEGRAM_CLIENTS[88] = SimpleNamespace(is_connected=lambda: True)
        original_membership = app_api.inspect_group_membership
        original_permission = app_api.inspect_group_send_permission

        async def fake_membership(client, link):
            return {"known": True, "joined": True, "membership_status": "member", "reason": ""}

        async def fake_permission(client, link):
            return {"known": True, "can_send_messages": True, "send_permission_status": "can_send", "reason": ""}

        app_api.inspect_group_membership = fake_membership
        app_api.inspect_group_send_permission = fake_permission
        try:
            result = await app_api.complete_verification_manually(conversation_id)
        finally:
            app_api.inspect_group_membership = original_membership
            app_api.inspect_group_send_permission = original_permission

        self.assertTrue(result["ok"])
        async with aiosqlite.connect(self.db_path) as db:
            target = await (await db.execute("SELECT status, success_count, target_count, skipped_count FROM bulk_join_group_targets WHERE id = ?", (target_id,))).fetchone()

        self.assertEqual(target[0], "partial")
        self.assertEqual(target[1], 1)
        self.assertEqual(target[2], 2)
        self.assertEqual(target[3], 0)

    async def test_manual_complete_finalizes_when_membership_joined_even_if_permission_snapshot_fails(self):
        conversation_id, target_id = await self._seed_bulk_join_pending_conversation()
        app_db.TELEGRAM_CLIENTS[88] = SimpleNamespace(is_connected=lambda: True)
        original_membership = app_api.inspect_group_membership
        original_permission = app_api.inspect_group_send_permission

        async def fake_membership(client, link):
            return {"known": True, "joined": True, "membership_status": "member", "reason": ""}

        async def fake_permission(client, link):
            raise RuntimeError("slow mode probe failed")

        app_api.inspect_group_membership = fake_membership
        app_api.inspect_group_send_permission = fake_permission
        try:
            result = await app_api.complete_verification_manually(conversation_id)
        finally:
            app_api.inspect_group_membership = original_membership
            app_api.inspect_group_send_permission = original_permission

        self.assertTrue(result["ok"])
        async with aiosqlite.connect(self.db_path) as db:
            target = await (await db.execute("SELECT status, success_count FROM bulk_join_group_targets WHERE id = ?", (target_id,))).fetchone()
            conversation = await (await db.execute("SELECT status FROM conversations WHERE id = ?", (conversation_id,))).fetchone()
        self.assertEqual(target[0], "success")
        self.assertEqual(target[1], 1)
        self.assertEqual(conversation[0], "completed")

    async def test_manual_complete_keeps_pending_when_membership_known_false(self):
        conversation_id, target_id = await self._seed_bulk_join_pending_conversation()
        app_db.TELEGRAM_CLIENTS[88] = SimpleNamespace(is_connected=lambda: True)
        original_membership = app_api.inspect_group_membership
        original_permission = app_api.inspect_group_send_permission
        async def fake_membership(client, link):
            return {"known": True, "joined": False, "membership_status": "not_member", "reason": "not a participant"}

        async def fake_permission(client, link):
            return {"known": False, "can_send_messages": None, "send_permission_status": "unknown", "reason": "not checked"}

        app_api.inspect_group_membership = fake_membership
        app_api.inspect_group_send_permission = fake_permission
        try:
            result = await app_api.complete_verification_manually(conversation_id)
        finally:
            app_api.inspect_group_membership = original_membership
            app_api.inspect_group_send_permission = original_permission

        self.assertFalse(result["ok"])
        self.assertIn("not confirmed", result["message"])
        async with aiosqlite.connect(self.db_path) as db:
            target = await (await db.execute("SELECT status, success_count, skipped_count FROM bulk_join_group_targets WHERE id = ?", (target_id,))).fetchone()
            conversation = await (await db.execute("SELECT status FROM conversations WHERE id = ?", (conversation_id,))).fetchone()
        self.assertEqual(target[0], "running")
        self.assertEqual(target[1], 0)
        self.assertEqual(target[2], 1)
        self.assertEqual(conversation[0], "pending_verification")

    async def test_manual_complete_keeps_pending_when_membership_unknown(self):
        conversation_id, target_id = await self._seed_bulk_join_pending_conversation()
        app_db.TELEGRAM_CLIENTS[88] = SimpleNamespace(is_connected=lambda: True)
        original_membership = app_api.inspect_group_membership
        original_permission = app_api.inspect_group_send_permission
        async def fake_membership(client, link):
            return {"known": False, "joined": None, "membership_status": "unknown", "reason": "RPC failed"}

        async def fake_permission(client, link):
            return {"known": False, "can_send_messages": None, "send_permission_status": "unknown", "reason": "not checked"}

        app_api.inspect_group_membership = fake_membership
        app_api.inspect_group_send_permission = fake_permission
        try:
            result = await app_api.complete_verification_manually(conversation_id)
        finally:
            app_api.inspect_group_membership = original_membership
            app_api.inspect_group_send_permission = original_permission

        self.assertFalse(result["ok"])
        self.assertIn("Cannot confirm group membership", result["message"])
        async with aiosqlite.connect(self.db_path) as db:
            target = await (await db.execute("SELECT status, success_count, skipped_count FROM bulk_join_group_targets WHERE id = ?", (target_id,))).fetchone()
            conversation = await (await db.execute("SELECT status FROM conversations WHERE id = ?", (conversation_id,))).fetchone()
        self.assertEqual(target[0], "running")
        self.assertEqual(target[1], 0)
        self.assertEqual(target[2], 1)
        self.assertEqual(conversation[0], "pending_verification")


class ProxySubscriptionNodeSpeedTestTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._original_db_path = app_db.DB_PATH
        self._original_probe = app_db._speed_test_subscription_node_connectivity
        app_db.DB_PATH = Path(self._tmp.name) / "db.sqlite3"

        async def fake_probe(node):
            return "ok", 42, "test probe"

        app_db._speed_test_subscription_node_connectivity = fake_probe
        async with aiosqlite.connect(app_db.DB_PATH) as db:
            await db.execute(
                """
                CREATE TABLE proxy_subscriptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL DEFAULT '',
                    nodes TEXT NOT NULL DEFAULT '[]',
                    preview_nodes TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            await db.commit()

    async def asyncTearDown(self):
        app_db.DB_PATH = self._original_db_path
        app_db._speed_test_subscription_node_connectivity = self._original_probe
        self._tmp.cleanup()

    async def _insert_subscription(self, nodes):
        async with aiosqlite.connect(app_db.DB_PATH) as db:
            cursor = await db.execute(
                "INSERT INTO proxy_subscriptions(name, nodes, preview_nodes) VALUES (?, ?, ?)",
                ("机场", json.dumps(nodes, ensure_ascii=True), json.dumps(nodes[: min(8, len(nodes))], ensure_ascii=True)),
            )
            await db.commit()
            return int(cursor.lastrowid)

    async def _fetch_nodes(self, subscription_id):
        async with aiosqlite.connect(app_db.DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT nodes, preview_nodes FROM proxy_subscriptions WHERE id = ?", (subscription_id,))
            row = await cursor.fetchone()
            await cursor.close()
        return json.loads(row["nodes"]), json.loads(row["preview_nodes"])

    async def test_structured_payload_matches_full_node_key_and_updates_nodes(self):
        node = {"name": "HK 01", "type": "vmess", "server": "example.com", "port": 443, "_node_index": 0}
        node_key = app_db._node_key(node)
        subscription_id = await self._insert_subscription([node])

        result = await app_db.speed_test_proxy_subscription_node(
            subscription_id,
            {"node_key": node_key, "name": "HK 01", "type": "vmess", "server": "example.com", "port": 443, "node_index": 0},
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["node"]["node_key"], node_key)
        nodes, preview_nodes = await self._fetch_nodes(subscription_id)
        self.assertEqual(nodes[0]["test_status"], "ok")
        self.assertEqual(nodes[0]["latency_ms"], 42)
        self.assertEqual(preview_nodes[0]["test_status"], "ok")

    async def test_structured_payload_can_fallback_to_metadata(self):
        nodes = [
            {"name": "HK 01", "type": "vmess", "server": "example.com", "port": 443, "_node_index": 0},
            {"name": "HK 01", "type": "vmess", "server": "example.com", "port": 443, "_node_index": 1},
        ]
        subscription_id = await self._insert_subscription(nodes)

        result = await app_db.speed_test_proxy_subscription_node(
            subscription_id,
            {"node_key": "stale-key", "name": "HK 01", "type": "vmess", "server": "example.com", "port": 443, "node_index": 1},
        )

        self.assertTrue(result["ok"])
        nodes, _ = await self._fetch_nodes(subscription_id)
        self.assertNotIn("test_status", nodes[0])
        self.assertEqual(nodes[1]["test_status"], "ok")

    async def test_structured_payload_metadata_index_is_independent_from_legacy_key_index(self):
        nodes = [
            {"name": "HK 01", "type": "vmess", "server": "example.com", "port": 443, "_node_index": 0},
            {"name": "HK 01", "type": "vmess", "server": "example.com", "port": 443, "_node_index": 1},
        ]
        subscription_id = await self._insert_subscription(nodes)

        result = await app_db.speed_test_proxy_subscription_node(
            subscription_id,
            {
                "node_key": "old|key|with|parts|0",
                "name": "HK 01",
                "type": "vmess",
                "server": "example.com",
                "port": 443,
                "node_index": 1,
            },
        )

        self.assertTrue(result["ok"])
        nodes, _ = await self._fetch_nodes(subscription_id)
        self.assertNotIn("test_status", nodes[0])
        self.assertEqual(nodes[1]["test_status"], "ok")

    async def test_legacy_string_node_key_still_matches(self):
        node = {"name": "JP 01", "type": "trojan", "server": "legacy.example", "port": 443, "_node_index": 0}
        subscription_id = await self._insert_subscription([node])

        result = await app_db.speed_test_proxy_subscription_node(subscription_id, "JP 01|trojan|legacy.example|443")

        self.assertTrue(result["ok"])
        nodes, _ = await self._fetch_nodes(subscription_id)
        self.assertEqual(nodes[0]["test_status"], "ok")


if __name__ == "__main__":
    unittest.main()
