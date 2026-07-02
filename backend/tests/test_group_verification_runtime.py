import unittest
from datetime import datetime
from datetime import timezone
from types import SimpleNamespace

from app.group_verification_runtime import VerificationMatch
from app.group_verification_runtime import _format_manual_message
from app.group_verification_runtime import _match_message


class FakeMessage:
    def __init__(self, text, buttons=None, sender=None):
        self.id = 123
        self.text = text
        self.message = text
        self.raw_text = text
        self.date = datetime.now(timezone.utc)
        self.reply_markup = self._markup(buttons or [])
        self._sender = sender or SimpleNamespace(id=1, bot=True, username="guard_bot", first_name="Guard")

    async def get_sender(self):
        return self._sender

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


if __name__ == "__main__":
    unittest.main()
