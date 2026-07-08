# 批量加群运行时

> 记录批量加群任务的目标覆盖、不可靠账号处理和运行时状态契约。

---

## Core Invariant

批量加群任务的核心目标是：每个目标群达到配置的 `target_count` 个成功加入账号。

执行账号只是可替换的运行容量。某个账号无法上线、断线、限流或失败时，不应让目标群永久卡在 `running`，也不应让整个任务看起来仍在工作但没有实际进展。

## Contracts

* `bulk_join_group_targets.success_count >= target_count` 才表示目标群覆盖完成。
* 账号上线失败、客户端缺失或客户端已断开时，应把该账号的任务内状态标记为 `error` 或 `cooldown`，并继续使用其它 `pending` 账号。
* 加群前必须检查真实 Telegram client 连接状态，不能只检查内存字典里存在 client 对象。
* 后端重启或运行时中断留下的 `running` attempt 必须释放，避免占用目标群并阻止替换账号领取。
* 非终态目标错误（例如断线、单账号风控、单账号限流、待人工验证）不能把目标群视为完成；后续账号仍应能继续尝试该群。
* Telethon `JoinChannelRequest` 返回 `You have successfully requested to join this chat or channel` 表示已提交需审核群的加入申请，必须记录为成功覆盖结果（`success` + `REQUESTED_JOIN_PENDING`），增加目标群 `success_count`，保留等待管理员审核的 `error_message` 给前端展示，不能写 `bulk_join_group_failed` 日志，也不能增加 failed 计数。
* Telegram 返回 `USER_CHANNELS_TOO_MUCH` 表示账号已达到加群/频道数量上限；这是账号维度终态，不是目标群错误。当前 attempt 可记为 `skipped`，但该账号在当前任务内必须标记为非 `pending`/非 `running`（例如 `error`），并立即停止继续领取目标，避免同一账号继续刷失败。
* 外层派发必须使用有界动态 worker pool：活跃账号数不得超过 `max_concurrent_accounts`，任意账号 worker 结束后，只要仍有未完成目标，就应立即从 `pending` 账号池补入新账号，不能等待整批 worker 全部结束。
* 外层派发循环发现仍有未完成目标但没有 `pending` 执行账号时，必须写出明确日志（例如 `bulk_join_no_available_accounts`）后再 finalize 未完成目标并结束任务，不能静默完成。
* 终态目标错误（例如无效群链接、群不存在，包含 Telegram/Telethon 文本 `No user has "..." as username` 或 `Cannot find any entity corresponding to "..."`）可以把目标标记为 `failed` 或 `partial`；这类 `partial` 只表示已有部分成功覆盖用于报表展示，不应继续被后续账号领取。
* 启动前记录预存在 `account_joined_groups` 的账号-群关系时，只能按实际插入并成功计入目标额度的 attempt 增加 `success_count`；不能使用连接级累计变更数判断 `INSERT OR IGNORE` 是否成功，避免超过 `target_count` 多计。

## Scenario: 重置未成功批量加群运行状态

### 1. Scope / Trigger

* Trigger: 批量加群任务因账号上线失败、限流、断线或无可用候选账号而停止后，用户需要显式重置未成功运行状态再重试。
* 重置是跨层操作：前端按钮调用后端 API，后端修改 `bulk_join_group_targets`、`bulk_join_group_attempts`、`bulk_join_group_account_states`。

### 2. Signatures

* API: `POST /api/tasks/bulk-join-groups/{task_id}/reset-runtime`
* Backend function: `reset_bulk_join_groups_runtime(task_id: int) -> dict`
* Success response: `{"ok": true, "reset_targets": number, "deleted_attempts": number, "reset_accounts": number}`
* Error response: `{"ok": false, "message": string}`

### 3. Contracts

* 只有 `tasks.category = 'bulk_join_groups'` 的任务可以重置；不存在或类别不匹配必须返回失败。
* `tasks.status = 'running'` 时必须拒绝重置，不能只依赖前端禁用按钮，避免和活跃 worker 竞态。
* 重置目标只影响 `status IN ('running', 'failed', 'partial')` 的目标：`success_count >= target_count` 保持 `success`，否则恢复 `pending`，并清空 `error_code` / `error_message`。
* 重置 attempts 只删除非 `success` 记录；成功加入或已提交审核并计入覆盖的记录必须保留。
* 重置账号状态会把当前任务内账号恢复为 `pending`，清空 `next_available_at`、`floodwait_until`、`error_message`，让用户修复代理/账号后可以重新尝试。
* 返回计数用于前端反馈：被恢复目标数、删除的非成功尝试数、重置账号状态数。

### 4. Validation & Error Matrix

* 任务不存在或不是批量加群任务 -> `ok=false`, `message='批量加群任务不存在'`。
* 任务正在运行 -> `ok=false`, `message='任务运行中不能重置运行时状态，请先停止任务'`，且不得修改 targets/attempts/account states。
* 任务非运行中 -> 执行重置并返回计数。

### 5. Good/Base/Bad Cases

* Good：任务停止后，部分目标 `failed/partial`，账号多为 `error/cooldown`；用户点击重置，成功 attempts 保留，未成功目标变回 `pending`，账号变回 `pending`。
* Base：目标已有 `success_count = 1` 但未达 `target_count = 5`；重置后仍保留 `success_count = 1`，目标可继续补足剩余覆盖。
* Bad：运行中任务直接调用 reset API，导致 worker 正在写 attempt 时被删除或账号状态被抢改为 `pending`。

### 6. Tests Required

* 覆盖非运行任务 reset：成功 attempt 保留，非成功 attempt 删除，`failed/partial` 目标恢复 `pending`，账号状态恢复 `pending`，返回计数正确。
* 覆盖运行中任务 reset：返回失败，目标、attempt、账号状态均不变。
* 前端构建必须通过，确保 reset API response 计数字段和按钮状态类型安全。

### 7. Wrong vs Correct

#### Wrong

只在前端禁用运行中重置按钮，后端 reset API 无条件执行：

```python
await db.execute("DELETE FROM bulk_join_group_attempts WHERE task_id = ? AND status NOT IN ('success')", (task_id,))
```

#### Correct

后端先验证任务存在且不是 `running`，再重置未成功运行状态：

```python
task_cursor = await db.execute("SELECT status FROM tasks WHERE id = ? AND category = 'bulk_join_groups'", (task_id,))
task_row = await task_cursor.fetchone()
if task_row is None:
    return {"ok": False, "message": "批量加群任务不存在"}
if str(task_row[0] or "").lower() == "running":
    return {"ok": False, "message": "任务运行中不能重置运行时状态，请先停止任务"}
```

## Good/Base/Bad Cases

* Good：账号 A 无法上线，任务标记账号 A 为 `error`，随后账号 B 继续领取未完成目标群。
* Base：账号触发 `FLOOD_WAIT` 后进入冷却，其它 pending 账号继续补足目标群覆盖数。
* Base：并发上限为 2 时，账号 A 快速失败、账号 B 仍在运行，外层调度立即投放账号 C 补位，活跃账号数仍不超过 2。
* Base：账号向需审核群提交加入申请，attempt 记录 `success` + `REQUESTED_JOIN_PENDING`，目标群成功覆盖数增加，日志提示等待管理员审核，不展示为“批量加群失败”。
* Base：账号返回 `USER_CHANNELS_TOO_MUCH`，当前 attempt 记录 `skipped` + `USER_CHANNELS_TOO_MUCH`，账号状态变为 `error` 并写 `bulk_join_account_join_limit_reached` 日志，后续 pending 账号继续补足目标群。
* Bad：外层用 `asyncio.gather()` 等整批账号全部返回，导致一个长运行账号阻塞后续 pending 账号补位。
* Bad：预存成员扫描时用 `db.total_changes` 判断插入成功，导致 `INSERT OR IGNORE` 被误判为成功并把目标成功数加到超过 `target_count`。
* Bad：账号断线后仍保留 `running` 状态，目标群也保留 running attempt，导致任务显示 running 但没有新增 attempt。
* Bad：把 `You have successfully requested to join this chat or channel` 归类为异常失败，导致失败日志刷屏并误增 failed 计数。
* Bad：账号达到加群上限后仍保持 `pending` 或 `cooldown`，导致下一轮继续领取其它群并重复失败。

## Tests Required

修改批量加群运行时应至少覆盖：

* 断线账号不会领取目标。
* 当前账号失败后，外层任务循环会继续选取 replacement pending 账号。
* 某个账号 worker 结束而其它 worker 仍在运行时，外层任务循环会立即补入 pending 账号，且活跃 worker 数不超过 `max_concurrent_accounts`。
* stale `running` attempt 不会永久占用目标覆盖名额。
* 预存成员扫描不会把 `success_count` 或 success attempts 计到超过 `target_count`。
* `JoinChannelRequest` 成功提交加入申请时不会产生 `bulk_join_group_failed`，且 success 增加、failed/skipped 不增加，同时目标行保留等待管理员审核提示。
* `USER_CHANNELS_TOO_MUCH` 后同一账号不再领取第二个目标，账号状态不会被 `restore_due_bulk_join_accounts()` 恢复为 `pending`。
* 有未完成目标但无 pending 账号时，事件日志明确记录无可用账号继续派发。
