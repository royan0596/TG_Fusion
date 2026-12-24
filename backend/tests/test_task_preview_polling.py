import asyncio
import unittest

from app import task_runtime


class _Manager:
    pass


class _Client:
    def __init__(self, connected: bool):
        self.connected = connected

    def is_connected(self):
        return self.connected


class TaskPreviewPollingTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.worker = task_runtime.TaskWorker(29, _Manager())
        self.original_connect_account = task_runtime.connect_account
        self.original_clients = dict(task_runtime.TELEGRAM_CLIENTS)

    async def asyncTearDown(self):
        task_runtime.connect_account = self.original_connect_account
        task_runtime.TELEGRAM_CLIENTS.clear()
        task_runtime.TELEGRAM_CLIENTS.update(self.original_clients)

    async def test_connection_errors_are_classified_and_summarized(self):
        exc = ValueError("Request was unsuccessful 6 time(s)")

        self.assertTrue(task_runtime._is_transient_preview_connection_error(exc))
        self.assertEqual(
            task_runtime._preview_poll_error_summary(exc),
            "Telegram 请求重试耗尽，当前连接不稳定",
        )

    async def test_transient_failure_logging_is_throttled_per_account(self):
        exc = ConnectionError("Cannot send requests while disconnected")

        self.assertTrue(self.worker._should_log_preview_failure(540, exc, now=100.0))
        self.assertFalse(self.worker._should_log_preview_failure(540, exc, now=159.9))
        self.assertTrue(self.worker._should_log_preview_failure(540, exc, now=160.0))
        self.assertTrue(self.worker._should_log_preview_failure(539, exc, now=101.0))

    async def test_account_request_slot_serializes_and_spaces_requests(self):
        self.worker._preview_account_interval_seconds = 0.02
        entered_at = []

        async def enter_slot():
            async with self.worker._preview_account_request_slot(540):
                entered_at.append(asyncio.get_running_loop().time())

        await asyncio.gather(enter_slot(), enter_slot(), enter_slot())

        self.assertEqual(len(entered_at), 3)
        self.assertGreaterEqual(entered_at[1] - entered_at[0], 0.015)
        self.assertGreaterEqual(entered_at[2] - entered_at[1], 0.015)

    async def test_disconnected_client_is_replaced_after_account_reconnect(self):
        stale_client = _Client(False)
        replacement_client = _Client(True)

        async def fake_connect_account(account_id):
            self.assertEqual(account_id, 540)
            task_runtime.TELEGRAM_CLIENTS[account_id] = replacement_client
            return {"ok": True, "status": "online"}

        task_runtime.connect_account = fake_connect_account

        result = await self.worker._ensure_preview_client_connected(stale_client, 540)

        self.assertIs(result, replacement_client)

    async def test_failed_reconnect_observes_account_cooldown(self):
        stale_client = _Client(False)
        attempts = 0

        async def fake_connect_account(account_id):
            nonlocal attempts
            attempts += 1
            return {"ok": False, "status": "connect_failed", "message": "proxy unavailable"}

        task_runtime.connect_account = fake_connect_account

        with self.assertRaisesRegex(ConnectionError, "自动重连失败"):
            await self.worker._ensure_preview_client_connected(stale_client, 541)
        with self.assertRaisesRegex(ConnectionError, "自动重连冷却中"):
            await self.worker._ensure_preview_client_connected(stale_client, 541)

        self.assertEqual(attempts, 1)


if __name__ == "__main__":
    unittest.main()
