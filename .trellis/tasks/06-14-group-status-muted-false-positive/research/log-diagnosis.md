# 群状态禁言误判日志诊断

## 现象

用户反馈 `https://t.me/wen_xiaoshuo_love` 没有群级禁言列表，但资源列表显示为“禁言”。问题疑似发生在运行“批量群组信息”任务时。

## 数据库记录

查询 `backend/data/db.sqlite3`：

```text
tg_resources|1113|wen_xiaoshuo_love|https://t.me/wen_xiaoshuo_love|AI爱好者中文社区（二群）|group|muted|0|0|2026-06-13 18:13:57|420|[自动标记: 当前账号在该群被禁言]
```

关键点：

* `availability=muted`。
* `can_send_messages=0`。
* `last_checked_by_account_id=420`。
* `note` 明确写入“当前账号在该群被禁言”。

## 事件日志

相关 `event_logs`：

```text
94427|2026-06-13 18:13:57|warning|group_message_send_permission_blocked|账号 420 加群前检测到 AI爱好者中文社区（二群） 不可发言：当前账号在该群被禁言（群已自动标记为不可用）
93905|2026-06-13 13:43:03|warning|group_message_send_permission_blocked|账号 420 加群前检测到 AI爱好者中文社区（二群） 不可发言：当前账号在该群被禁言（群已自动标记为不可用）
```

日志 `details` 中 `permission` 为：

```json
{
  "known": true,
  "can_send_messages": false,
  "send_permission_status": "muted",
  "slow_mode_seconds": 0,
  "reason": "当前账号在该群被禁言"
}
```

并写入：

```json
{"marked_availability": "muted"}
```

## 任务与运行记录

任务：

```text
task|19|Batch Group Info Task|group_message|group_message|stopped|...|2026-06-13 09:49:58|2026-06-13 18:18:49
config|19|rotation|auto_join|0|1|2|
account|420|+12244829829|12244829829|offline|8
```

运行记录：

```text
bindings|19|https://t.me/wen_xiaoshuo_love|AI爱好者中文社区（二群）|420|stopped|0|当前账号在该群被禁言|2026-06-13 18:18:49
records|240|19|https://t.me/wen_xiaoshuo_love|AI爱好者中文社区（二群）|420|skipped|群不可发言：当前账号在该群被禁言（已自动跳过该群后续发送）|2026-06-13 18:13:57
records|216|19|https://t.me/wen_xiaoshuo_love|AI爱好者中文社区（二群）|420|skipped|群不可发言：当前账号在该群被禁言（已自动跳过该群后续发送）|2026-06-13 13:43:03
```

## 代码路径

* `backend/app/task_runtime.py` 中 `_resolve_entity` 在 `not_in_group_strategy=auto_join` 时调用 `inspect_group_send_permission`。
* 当 `permission.can_send_messages is False` 时，如果 `send_permission_status == "muted"`，当前代码会调用 `mark_tg_resource_availability(..., "muted")`。
* `backend/app/db.py` 中 `_group_send_permission_from_entity` 把账号级 `entity.banned_rights` 和群级 `entity.default_banned_rights` 都映射为同一个 `send_permission_status="muted"`。

## 根因判断

这是权限作用域混淆：

* “当前账号在该群被禁言”是账号级状态，只应影响该任务/该账号绑定或发送记录。
* “该群默认禁止成员发言”才是群级状态，才适合写入 `tg_resources.availability=muted`。
* 当前代码将两者都表示为 `muted`，导致账号 420 的个人禁言状态污染了全局群资源状态。

## 修复方向

推荐最小修复：

* 让权限检测结果区分账号级禁言与群级禁言，例如新增/使用更精确的 `send_permission_status` 或 `scope`。
* `_resolve_entity` 仍跳过当前账号发送，但只有群级不可发言状态才调用 `mark_tg_resource_availability`。
* 对账号级禁言保留 task binding / record 的错误原因，不更新 `tg_resources.availability`。
* 保留频道只读、群默认禁言、群不存在、付费群等群级不可用标记行为。
