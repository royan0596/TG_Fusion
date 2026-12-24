import unittest

from app.telegram_feedback import typing_feedback


class _Action:
    def __init__(self, events: list[str], *, fail_enter: bool = False) -> None:
        self.events = events
        self.fail_enter = fail_enter

    async def __aenter__(self):
        self.events.append("enter")
        if self.fail_enter:
            raise RuntimeError("typing unavailable")
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        self.events.append("exit")


class _Client:
    def __init__(self, events: list[str], *, fail_enter: bool = False) -> None:
        self.events = events
        self.fail_enter = fail_enter

    def action(self, target, action_name):
        self.events.append(f"action:{target}:{action_name}")
        return _Action(self.events, fail_enter=self.fail_enter)


class TelegramTypingFeedbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_typing_feedback_wraps_send_operation(self):
        events: list[str] = []

        async with typing_feedback(_Client(events), "peer", min_display_seconds=0):
            events.append("send")

        self.assertEqual(events, ["action:peer:typing", "enter", "send", "exit"])

    async def test_typing_failure_does_not_block_send_operation(self):
        events: list[str] = []

        async with typing_feedback(_Client(events, fail_enter=True), "peer", min_display_seconds=0):
            events.append("send")

        self.assertEqual(events, ["action:peer:typing", "enter", "send"])

    async def test_client_without_action_still_runs_send_operation(self):
        events: list[str] = []

        async with typing_feedback(object(), "peer", min_display_seconds=0):
            events.append("send")

        self.assertEqual(events, ["send"])
