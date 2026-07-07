from types import SimpleNamespace

from app.group_verification_runtime import bot_start_metadata_from_button
from app.group_verification_runtime import extract_buttons
from app.group_verification_runtime import normalize_bot_start_url


class UrlButton:
    def __init__(self, text: str, url: str):
        self.text = text
        self.url = url
        self.data = b""


def message_with_url(text: str, button_text: str, url: str):
    return SimpleNamespace(
        text=text,
        message=text,
        raw_text=text,
        reply_markup=SimpleNamespace(rows=[SimpleNamespace(buttons=[UrlButton(button_text, url)])]),
    )


def test_non_bot_suffix_start_url_is_bot_verification_entry():
    assert normalize_bot_start_url("https://t.me/xiaoku?start=join_123") == {
        "bot_username": "xiaoku",
        "start_payload": "join_123",
        "url": "https://t.me/xiaoku?start=join_123",
    }
    assert bot_start_metadata_from_button({"type": "url", "text": "点我验证", "url": "https://t.me/xiaoku?start=join_123"}) == {
        "bot_username": "xiaoku",
        "start_payload": "join_123",
        "url": "https://t.me/xiaoku?start=join_123",
    }


def test_bare_bot_link_in_verification_context_uses_empty_start_payload():
    context = "欢迎 @newuser，请点击下方按钮完成机器人验证后再回群发言"
    buttons = extract_buttons(message_with_url(context, "点我验证", "t.me/mbot"), context)

    assert buttons[0]["action_hint"] == "start_bot_verification"
    assert buttons[0]["bot_username"] == "mbot"
    assert buttons[0]["start_payload"] == ""
    assert bot_start_metadata_from_button(buttons[0]) == {
        "bot_username": "mbot",
        "start_payload": "",
        "url": "t.me/mbot",
    }


def test_bare_channel_link_without_strong_verification_context_is_not_bot_start():
    context = "欢迎 @newuser 加入，官方频道会发布公告"
    buttons = extract_buttons(message_with_url(context, "点我验证", "https://t.me/example_channel"), context)

    assert buttons[0].get("action_hint") != "start_bot_verification"
    assert bot_start_metadata_from_button(buttons[0], context) is None
