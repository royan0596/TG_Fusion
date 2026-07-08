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
* 重置目标只影响 `status IN ('running', 'failed', 'partial')` 且 `error_code` 不属于 `BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES` 的目标：`success_count >= target_count` 保持 `success`，否则恢复 `pending`，并清空 `error_code` / `error_message`。
* `BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES = ("INVALID_GROUP_LINK", "GROUP_NOT_FOUND")` 表示群/链接维度终态失败；reset 必须保留这些目标的 `status`、`error_code`、`error_message`，不能把它们重新变为可派发。
* 重置 attempts 只删除可重试目标上的非 `success` 记录；成功加入、已提交审核并计入覆盖的记录，以及不可重试目标对应的失败记录必须保留。
* 重置账号状态会把当前任务内账号恢复为 `pending`，清空 `next_available_at`、`floodwait_until`、`error_message`，让用户修复代理/账号后可以重新尝试。
* 返回计数用于前端反馈：被恢复目标数、删除的非成功尝试数、重置账号状态数。
* `claim_next_bulk_join_target()` 必须排除任何 `COALESCE(error_code, '') IN BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES` 的目标，不应只排除 `status = 'partial'` 的子集。
* `_has_unfinished_targets()` 必须忽略不可重试目标错误，否则带部分成功覆盖的坏群会让任务永远显示未完成。
* 编辑任务删除目标时，必须按 `bulk_join_group_targets.id` 删除 `bulk_join_group_attempts.target_id`；`bulk_join_group_attempts` 不承载 `tg_resource_id` 或 `group_link`，不能按这些列删除。

### 4. Validation & Error Matrix

* 任务不存在或不是批量加群任务 -> `ok=false`, `message='批量加群任务不存在'`。
* 任务正在运行 -> `ok=false`, `message='任务运行中不能重置运行时状态，请先停止任务'`，且不得修改 targets/attempts/account states。
* 任务非运行中 -> 执行重置并返回计数。
* 目标 `error_code IN ('INVALID_GROUP_LINK', 'GROUP_NOT_FOUND')` -> 保留目标和对应 attempts，不参与 `reset_targets` / `deleted_attempts`。
* 派发领取目标时发现不可重试 `error_code` -> 跳过该目标，不给后续账号继续执行。

### 5. Good/Base/Bad Cases

* Good：任务停止后，部分目标 `failed/partial`，账号多为 `error/cooldown`；用户点击重置，成功 attempts 保留，未成功目标变回 `pending`，账号变回 `pending`。
* Base：目标已有 `success_count = 1` 但未达 `target_count = 5`；重置后仍保留 `success_count = 1`，目标可继续补足剩余覆盖。
* Base：目标因为 `INVALID_GROUP_LINK` 或 `GROUP_NOT_FOUND` 停在 `failed/partial`；重置后该目标仍保留原状态和错误信息，后续账号不会继续领取它。
* Bad：运行中任务直接调用 reset API，导致 worker 正在写 attempt 时被删除或账号状态被抢改为 `pending`。
* Bad：坏群链接被 reset 清空错误后回到 `pending`，导致继续消耗账号尝试同一个不可加入目标。

### 6. Tests Required

* 覆盖非运行任务 reset：成功 attempt 保留，非成功 attempt 删除，`failed/partial` 目标恢复 `pending`，账号状态恢复 `pending`，返回计数正确。
* 覆盖不可重试目标 reset：`INVALID_GROUP_LINK` / `GROUP_NOT_FOUND` 目标和对应失败 attempt 保留，计数只包含可重试目标和 attempts。
* 覆盖派发领取：带不可重试错误码的目标不会被 `claim_next_bulk_join_target()` 返回。
* 覆盖任务完成判断：只有不可重试 `partial` 目标未达 `target_count` 时，`_has_unfinished_targets()` 返回 `False`。
* 覆盖编辑任务删除目标：移除目标时通过 `target_id` 删除 attempts，不引用不存在的 `tg_resource_id` / `group_link` 列。
* 覆盖运行中任务 reset：返回失败，目标、attempt、账号状态均不变。
* 前端构建必须通过，确保 reset API response 计数字段和按钮状态类型安全。

### 7. Wrong vs Correct

#### Wrong

只在前端禁用运行中重置按钮，后端 reset API 无条件执行：

```python
await db.execute("DELETE FROM bulk_join_group_attempts WHERE task_id = ? AND status NOT IN ('success')", (task_id,))
```

或领取目标时只跳过部分终态，导致 reset 后坏群重新变为 `pending` 并被派发：

```python
AND NOT (t.status = 'partial' AND t.error_code IN ('INVALID_GROUP_LINK', 'GROUP_NOT_FOUND'))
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

所有 reset、claim 和未完成目标判断都复用同一个不可重试错误码集合，并用动态 placeholders 绑定参数：

```python
BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES = ("INVALID_GROUP_LINK", "GROUP_NOT_FOUND")
terminal_placeholders = ",".join("?" for _ in BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES)

await db.execute(
    f"""
    UPDATE bulk_join_group_targets
    SET status = CASE WHEN success_count >= target_count THEN 'success' ELSE 'pending' END,
        error_code = '',
        error_message = ''
    WHERE task_id = ?
      AND status IN ('running', 'failed', 'partial')
      AND COALESCE(error_code, '') NOT IN ({terminal_placeholders})
    """,
    (task_id, *BULK_JOIN_NON_RETRYABLE_TARGET_ERROR_CODES),
)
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

## Scenario: 停止任务后手动完成群验证同步进度

### 1. Scope / Trigger

* Trigger: 批量加群任务停止后，用户在聊天面板手动完成待验证群消息，确认账号已成功加入群组。
* 这是跨层契约：聊天面板调用 `complete_verification_manually()` → 后端更新 `bulk_join_group_attempts`、`bulk_join_group_targets`、`bulk_join_group_account_states`、`account_joined_groups` → 任务列表 stats 显示更新后的 `joined_account_count`。

### 2. Signatures

* API: `POST /api/group-verification/conversations/{conversation_id}/complete-manually`
* Backend function: `finalize_manual_verification(conversation_id: int, *, action_text: str) -> dict`
* Internal function: `_complete_bulk_join_pending_verification(db: aiosqlite.Connection, conversation: dict, verification_data: dict, action_text: str) -> dict`
* Success response: `{"ok": true, "bulk_join_update": {"updated": true, "task_id": int, "target_id": int, "account_id": int, ...}}`

### 3. Contracts

* 手动完成验证时，`_complete_bulk_join_pending_verification()` 不检查 `tasks.status`；即使任务已 `stopped`，仍会更新所有相关表。
* 只有 `verification_data.source = "bulk_join_groups"` 且存在 `status='skipped'` + `error_code='PENDING_VERIFICATION'` 的 attempt 时才执行更新。
* 匹配待回填 attempt 时优先使用 `verification_data.context.target_id`；如果 target id 缺失或陈旧，可按同一 `task_id` + `account_id` 下的稳定群身份回退匹配，顺序为 `tg_chat_id`（含 `-100` 归一化）→ `tg_resource_id` → 归一化后的 `group_link/display_link`。
* 所有回退匹配都必须保守：只允许唯一 pending attempt 命中；多个候选或无法确认时返回 `pending_attempt_not_found`，不能为了“尽量完成”更新任意一个目标。
* 单次手动完成只能将一个 pending verification attempt 从 `skipped` 转为 `success`，幂等性保证重复完成不会多次增加计数。
* 目标表 `success_count` 增量受 `target_count` 上限保护：`success_count < target_count` 时增加 1，否则增加 0，防止超过配置覆盖数。
* 目标状态根据新的 `success_count` 判断：`>= target_count` 变为 `success`，否则为 `partial`。
* 账号状态 `success_count` 无条件增加 1，`skipped_count` 减少 1（下限 0）。
* `action_counters` 记录加群动作，`account_joined_groups` upsert 群资产记录。
* 任务列表通过 `_fetch_bulk_join_stats()` 查询 `bulk_join_group_targets` 聚合 `success_count`，自动反映手动完成后的进度。

### 4. Validation & Error Matrix

* `source != "bulk_join_groups"` → `{"updated": false, "reason": "not_bulk_join_groups"}`，会话仍完成但不触及批量加群表。
* 找不到 `status='skipped' AND error_code='PENDING_VERIFICATION'` 的 attempt → `{"updated": false, "reason": "pending_attempt_not_found"}`。
* `target_id` 陈旧，但 `tg_chat_id` / `tg_resource_id` / 归一化 link 唯一命中同任务同账号 pending attempt → 正常回填该 attempt。
* 回退匹配命中多个同任务同账号 pending attempt → `{"updated": false, "reason": "pending_attempt_not_found"}`，不更新任何 attempt。
* attempt 已是 `success` 或其它终态 → UPDATE 的 `rowcount = 0` → `{"updated": false, "reason": "already_completed"}`。
* 会话不存在或状态不是 `pending_verification` → `{"ok": false, "message": "验证会话不存在"/"会话不是待验证状态"}`。

### 5. Good/Base/Bad Cases

* Good：任务 `stopped`，一个 attempt 为 `skipped/PENDING_VERIFICATION`，用户在聊天面板确认账号已加入，手动完成后 attempt 变为 `success`，target `success_count` 增加，任务列表显示 `joined_account_count` 增加。
* Base：`target_count = 5`、`success_count = 4`，手动完成第 5 个后，target 变为 `success`，`success_count = 5`。
* Base：`target_count = 5`、`success_count = 5`，再次手动完成（例如重复点击或其它账号）时，`success_count` 不会增加到 6。
* Base：会话里的 `target_id` 指向旧目标，但 `tg_chat_id = -1001001` 能唯一对应目标 `tg_chat_id = 1001`，手动完成仍回填正确目标。
* Base：重复调用同一 conversation 完成，第二次返回 `already_completed`，计数不变。
* Bad：同一账号同一任务存在多个 `PENDING_VERIFICATION` attempt 时，仅按账号或任意最近一条回填，导致错误目标被计为成功。
* Bad：手动完成时检查 `tasks.status = 'running'` 才更新，导致停止任务后的手动完成无效。
* Bad：不检查 attempt 当前状态，直接 `UPDATE ... SET status='success'`，导致已完成的 attempt 被重复计数。

### 6. Tests Required

* 覆盖停止任务手动完成：`tasks.status = 'stopped'`，手动完成后 attempt 变 `success`，target `success_count` 增加，`_fetch_bulk_join_stats()` 返回更新后的 `joined_accounts`。
* 覆盖 target 部分完成：`target_count = 2`，手动完成 1 个后 target 仍为 `partial`，`success_count = 1`。
* 覆盖幂等性：重复完成同一 conversation，第二次返回 `already_completed`，`success_count` 不再增加。
* 覆盖非批量加群会话：`source != "bulk_join_groups"`，手动完成不触及 `bulk_join_group_*` 表。
* 覆盖陈旧/缺失 target id：可通过唯一 `tg_chat_id` 或归一化 link 命中；多个 pending 候选时不回填。
* 断言 `bulk_join_group_attempts.status`、`bulk_join_group_targets.success_count/skipped_count/status`、`bulk_join_group_account_states.success_count/skipped_count`、`account_joined_groups` 一致更新。

### 7. Wrong vs Correct

#### Wrong

手动完成时检查任务状态，导致停止任务后无法同步进度：

```python
async def _complete_bulk_join_pending_verification(db, conversation, verification_data, action_text):
    task_status = await db.execute("SELECT status FROM tasks WHERE id = ?", (task_id,))
    if task_status != "running":
        return {"updated": False, "reason": "task_not_running"}
```

或不保护 `target_count` 上限，导致超过配置覆盖数：

```python
await db.execute(
    "UPDATE bulk_join_group_targets SET success_count = success_count + 1 WHERE id = ?",
    (target_id,)
)
```

或 target id 缺失时按同账号最近 pending attempt 回填，可能更新错误目标：

```python
cursor = await db.execute(
    """
    SELECT * FROM bulk_join_group_attempts
    WHERE task_id = ? AND account_id = ?
      AND status = 'skipped' AND error_code = 'PENDING_VERIFICATION'
    ORDER BY updated_at DESC
    LIMIT 1
    """,
    (task_id, account_id),
)
```

#### Correct

手动完成不检查任务状态，直接更新数据层契约表：

```python
async def _complete_bulk_join_pending_verification(db, conversation, verification_data, action_text):
    if str(verification_data.get("source") or "") != "bulk_join_groups":
        return {"updated": False, "reason": "not_bulk_join_groups"}
    
    # 原子更新 attempt，只有 pending verification 才能转为 success
    # attempt 来自 target_id 或唯一稳定群身份匹配；多候选时必须拒绝。
    cursor = await db.execute(
        """
        UPDATE bulk_join_group_attempts
        SET status = 'success', error_code = '', error_message = ?, completed_at = CURRENT_TIMESTAMP
        WHERE id = ? AND task_id = ? AND target_id = ? AND account_id = ?
          AND status = 'skipped' AND error_code = 'PENDING_VERIFICATION'
        """,
        (action_text[:500], attempt_id, task_id, target_id, account_id),
    )
    changed = int(cursor.rowcount or 0)
    if changed <= 0:
        return {"updated": False, "reason": "already_completed"}
    
    # 保护 target_count 上限
    target_row = await (await db.execute("SELECT success_count, target_count FROM bulk_join_group_targets WHERE id = ?", (target_id,))).fetchone()
    current_success = int(target_row["success_count"] or 0)
    target_count = int(target_row["target_count"] or 1)
    target_success_delta = 1 if current_success < target_count else 0
    next_success = current_success + target_success_delta
    target_status = "success" if next_success >= target_count else "partial"
    
    await db.execute(
        """
        UPDATE bulk_join_group_targets
        SET success_count = success_count + ?,
            skipped_count = CASE WHEN skipped_count > 0 THEN skipped_count - 1 ELSE 0 END,
            status = ?, error_code = '', error_message = ''
        WHERE id = ?
        """,
        (target_success_delta, target_status, target_id),
    )
```

---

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
* 停止任务后手动完成群验证，task-list stats 反映新的 `joined_account_count`。
