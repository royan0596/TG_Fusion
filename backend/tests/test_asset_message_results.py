from __future__ import annotations

from collections import Counter
from copy import deepcopy
from pathlib import Path
import sys

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.asset_message_results import build_asset_message_results, classify_asset_failure


@pytest.mark.parametrize(("message", "scope", "code"), [
    ("RPCError 403: CHAT_SEND_PHOTOS_FORBIDDEN (caused by ForwardMessagesRequest)", "group", "content.photo"),
    ("该群禁止发送图片/媒体，已自动跳过该群", "group", "content.media"),
    ("不能发图片 / 媒体", "group", "content.media"),
    ("该群禁止发送图片/媒体，已自动跳过该群（CHAT_SEND_PHOTOS_FORBIDDEN）", "group", "content.photo"),
    ("不能发图", "group", "content.photo"),
    ("You can't send media in this chat", "group", "content.media"),
    ("禁止发送链接", "group", "content.external_link"),
    ("不能发外链", "group", "content.external_link"),
    ("CHAT_SEND_LINKS_FORBIDDEN", "group", "content.external_link"),
    ("禁止发送链接预览", "group", "content.link_preview"),
    ("You can't send link previews in this chat", "group", "content.link_preview"),
    ("CHAT_EMBED_LINKS_FORBIDDEN", "group", "content.link_preview"),
    ("禁止转发", "group", "content.forward"),
    ("CHAT_FORWARDS_RESTRICTED", "target", "target.source_protected"),
    ("CHAT_SEND_VIDEOS_FORBIDDEN", "group", "content.video"),
    ("chat_send_docs_forbidden", "group", "content.document"),
    ("CHAT_SEND_PLAIN_FORBIDDEN", "group", "content.text"),
    ("付费群（需要 Telegram Stars 才能发言）", "group", "group.paid"),
    ("禁止广告", "group", "content.advertisement"),
    ("新成员禁言", "group", "account.new_member"),
    ("该群限制字数", "group", "content.text_length"),
    ("SLOWMODE_WAIT_180", "group", "frequency.rate"),
    ("群不可发言：该群默认禁止成员发言", "group", "group.read_only"),
    ("群不可发言：当前账号在该群被禁言（已自动跳过该群后续发送）", "membership", "membership.muted"),
    ("当前账号在该群不能发图片", "membership", "membership.content"),
    ("该群是私密群且当前账号无权访问（可能被踢出或群已私有化）", "membership", "membership.private"),
    ("该群禁止发言（已被禁言/群默认禁言/慢速模式限制）", "membership", "membership.no_access"),
    ("USER_BANNED_IN_CHANNEL", "membership", "membership.banned"),
    ("未识别错误：已达 join 每日上限 15", "account", "account.join_daily_limit"),
    ("已达 gmsg 每小时上限 9", "account", "account.send_hourly_limit"),
    ("账号被 Telegram 限制在超级群/频道发言，需要降低发送频率或等待限制解除", "account", "account.restricted"),
    ("FLOOD_WAIT_120", "account", "account.rate"),
    ("未识别错误：The chat the user tried to join has expired and is not valid anymore", "target", "target.invite_expired"),
    ("未识别错误：RPCError 400: TOPIC_CLOSED (caused by ForwardMessagesRequest)", "target", "target.topic_closed"),
    ("网络连接异常，将稍后重试", "network", "network.connection"),
    ("二次确认：消息已被删除", "unknown", "delivery.deleted"),
    ("did not work", "unknown", "unknown"),
])
def test_failure_scope_and_specificity(message, scope, code):
    item = classify_asset_failure({"error_message": message, "message_text": "禁止发送链接"})
    assert set(item) == {"scope", "code", "label"}
    assert (item["scope"], item["code"]) == (scope, code)
    assert item["label"]


def test_only_sent_confirmations_count_and_checks_take_precedence():
    targets = [{"id": i, "group_link": str(i), "status": "completed"} for i in range(1, 9)]
    records = [
        {"group_link": "1", "status": "sent", "delivery_status": "confirmed"},
        {"group_link": "2", "status": "sent", "delivery_status": "uncertain"},
        {"group_link": "3", "status": "sent", "delivery_status": "confirmed",
         "delivery_checks": [{"check_index": 2, "status": "deleted"}, {"check_index": 1, "status": "exists"}]},
        {"group_link": "4", "status": "failed", "delivery_status": "confirmed", "tg_message_id": "345"},
        {"group_link": "5", "status": "skipped", "delivery_status": "confirmed"},
        {"group_link": "6", "status": "pending", "delivery_status": "confirmed"},
        {"group_link": "7", "status": "sent", "delivery_checks": [{"status": "exists"}]},
        {"group_link": "8", "status": "sent", "delivery_status": "confirmed",
         "delivery_checks": [{"status": "exists"}, {"status": "unavailable"}]},
    ]
    results = build_asset_message_results(targets, records)
    assert [r["outcome"] for r in results] == [
        "confirmed", "unconfirmed", "failed", "failed", "failed", "pending", "confirmed", "unconfirmed",
    ]
    assert results[2]["reasons"][0]["code"] == "delivery.deleted"
    assert sum(row["confirmed_count"] for row in results) == 2


def test_mixed_history_exact_links_distinct_attempts_without_mutating_inputs():
    targets = [{"id": 7, "task_id": 1, "group_link": "@Case", "group_name": "A"}]
    records = [
        {"id": 1, "group_link": "@Case", "status": "sent", "delivery_status": "confirmed", "updated_at": "11:00"},
        {"id": 1, "group_link": "@Case", "status": "pending", "updated_at": "10:00"},
        {"id": 2, "group_link": "@Case", "status": "skipped", "error_message": "禁止发送图片"},
        {"id": 3, "group_link": "@Case", "status": "failed", "error_message": "网络异常"},
        {"id": 4, "group_link": "@Case", "status": "failed", "error_message": "网络异常", "created_at": "12:00"},
        {"id": 5, "group_link": "@case", "status": "sent", "delivery_status": "confirmed"},
        {"id": 6, "group_link": "@Case", "task_id": 2, "status": "sent", "delivery_status": "confirmed"},
    ]
    before = deepcopy((targets, records))
    rows = build_asset_message_results(targets, records)
    assert rows == [{
        "target_id": 7, "group_link": "@Case", "group_name": "A", "outcome": "confirmed",
        "attempts": 4, "confirmed_count": 1, "fail_count": 3, "last_at": "12:00",
        "reasons": [
            {"scope": "group", "code": "content.photo", "label": "禁止发送图片", "count": 1},
            {"scope": "network", "code": "network.connection", "label": "网络或代理连接异常", "count": 2},
        ],
    }]
    assert (targets, records) == before


def test_targets_without_attempts_do_not_create_fictitious_failures():
    targets = [
        {"id": 1, "group_link": "a", "status": "blocked", "blocked_reason_code": "GROUP_PAID"},
        {"id": 2, "group_link": "b", "status": "cooling"},
        {"id": 3, "group_link": "c", "status": "running"},
    ]
    rows = build_asset_message_results(targets, [
        {"group_link": "c", "status": "failed"},
        {"group_link": "c", "status": "sending"},
    ])
    assert [r["outcome"] for r in rows] == ["failed", "pending", "pending"]
    assert rows[0]["fail_count"] == rows[0]["attempts"] == rows[0]["reasons"][0]["count"] == 0
    assert rows[0]["reasons"][0]["code"] == "group.paid"


def test_per_group_counts_for_156_attempts():
    targets = [{"id": i, "group_link": f"g{i}"} for i in range(62)]
    records = [
        {"group_link": f"g{i}", "status": "sent", "delivery_status": "confirmed" if i < 24 else "uncertain"}
        for i in range(25)
    ]
    records += [
        {"group_link": f"g{25 + i % 37}", "status": "failed" if i < 97 else "skipped",
         "tg_message_id": "123" if i < 19 else "", "delivery_status": "deleted" if i < 19 else "sending"}
        for i in range(131)
    ]
    results = build_asset_message_results(targets, records)
    assert Counter(row["outcome"] for row in results) == {"confirmed": 24, "unconfirmed": 1, "failed": 37}
    assert sum(row["attempts"] for row in results) == 156
    assert sum(row["fail_count"] for row in results) == 131
