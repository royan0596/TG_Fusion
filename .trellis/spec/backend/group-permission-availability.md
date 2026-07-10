# 群权限与资源可用性

> 记录 Telegram 群发言权限检测结果如何映射到任务记录和 `tg_resources` 全局可用性。

---

## Scenario: 区分账号级禁言和群级禁言

### 1. Scope / Trigger

触发条件：后端通过 Telethon 检测群发言权限，并把结果用于任务跳过、运行绑定、事件日志或 `tg_resources.availability`。

问题背景：`entity.banned_rights` 表示当前账号在该群的个人限制；`entity.default_banned_rights` 表示群默认成员权限。两者都可能禁止发文字，但不能都写成全局群状态。

### 2. Signatures

权限检测结果由 `backend/app/db.py` 的 `_group_send_permission_from_entity(entity, full_chat, participant=None)` 和 `inspect_group_send_permission(client, raw_link)` 产出。

```python
{
    "known": True,
    "can_send_messages": False,
    "send_permission_status": "muted",
    "send_permission_scope": "account",
    "slow_mode_seconds": 0,
    "reason": "当前账号在该群被禁言",
}
```

`send_permission_scope` 的有效值：

* `account`：当前账号维度状态，不能写入全局资源可用性。
* `group`：群/频道维度状态，可以写入全局资源可用性。
* `none`：可正常发言。
* `unknown`：无法确定权限。

### 3. Contracts

`send_permission_status` 的兼容语义保持不变：

* `can_send`：可发言。
* `muted`：不可发文字；必须结合 `send_permission_scope` 判断是否为账号级或群级。
* `channel`：频道只读，属于群/资源维度。
* `unknown`：未知，不应覆盖已有全局可用性。

写入 `tg_resources.availability` 的规则：

* `send_permission_scope == "account"` 时，不覆盖 `availability`，不覆盖 `can_send_messages`。
* `send_permission_scope == "group"` 且 `status == "muted"` 时，可写入 `availability="muted"`。
* `status == "channel"` 或 `kind == "channel"` 时，可写入 `availability="read_only"`。
* `status == "can_send"` 时，可写入 `availability="can_send"`。
* `inspect_group_send_permission()` 检查频道/超级群时，应优先用当前账号的 fresh participant `banned_rights` 判断账号级禁言；`entity.banned_rights` 只能作为无法取得 participant 时的兜底，避免验证码解除后使用 stale entity 权限误报仍被禁言。
* `entity.default_banned_rights` 表示群默认限制，必须优先于 participant/account 维度权限。

### 4. Validation & Error Matrix

| 条件 | 任务记录 | `tg_resources.availability` |
|---|---|---|
| 当前账号 `banned_rights` 禁止发文字 | 当前账号记录跳过，记录原因 | 不更新 |
| 群 `default_banned_rights` 禁止发文字 | 当前记录跳过，记录原因 | `muted` |
| 频道非 megagroup/gigagroup | 当前记录跳过，记录原因 | `read_only` |
| 正常群可发言 | 继续运行 | `can_send` 或保持调用方策略 |
| 权限未知 | 由调用方决定重试/降级 | 不覆盖已有可用性 |

### 5. Good/Base/Bad Cases

* Good：账号 A 被某群禁言时，只跳过账号 A 的任务记录，资源库仍可供账号 B 使用。
* Base：群默认禁止成员发言时，资源库标记 `muted`，后续任务选群过滤掉该群。
* Bad：把“当前账号在该群被禁言”写入 `tg_resources.availability=muted`，导致可用群被全局过滤。

### 6. Tests Required

变更群权限映射时，应至少断言：

* `entity.banned_rights` -> `send_permission_scope="account"`，`_availability_from_send_permission(..., fallback="accessible") == "accessible"`。
* `entity.default_banned_rights` -> `send_permission_scope="group"`，availability 为 `muted`。
* 两者同时存在时，群级默认禁言优先，scope 为 `group`。
* 频道返回 `send_permission_status="channel"`，availability 为 `read_only`。
* 正常群返回 `can_send` 和 `send_permission_scope="none"`。

### 7. Wrong vs Correct

#### Wrong

```python
if _banned_rights_block_text(entity.banned_rights):
    return {"send_permission_status": "muted"}

if permission["send_permission_status"] == "muted":
    await mark_tg_resource_availability(group_link, "muted")
```

#### Correct

```python
permission = inspect_group_send_permission(...)

if permission["send_permission_status"] == "muted" and permission.get("send_permission_scope") == "group":
    await mark_tg_resource_availability(group_link, "muted")
```

---

## 常见错误

不要把账号维度限制写入 `tg_resources`。`tg_resources` 表示群/频道资源本身的全局状态；账号维度权限应留在任务记录、运行绑定或未来的账号-群维度状态中。

发送记录中的友好中文错误文案也必须遵守同一边界。批量群组信息任务复用群发发送记录时，可以把“群链接格式错误”“群不可发言”“付费群”“群已不存在”等群级文案映射回 `tg_resources.availability`；但 `USER_BANNED_IN_CHANNEL`、包含“当前账号”或“该账号”的文案只能表示账号-群组合限制，不能写成全局 `muted`。

#### Wrong

```python
analysis = analyze_send_error(record_error)
if analysis.category == CATEGORY_GROUP_FORBIDDEN:
    await mark_tg_resource_availability(group_link, "muted")
```

#### Correct

```python
if "USER_BANNED_IN_CHANNEL" not in record_error and "当前账号" not in record_error and "该账号" not in record_error:
    analysis = analyze_send_error(record_error)
    if analysis.mark_group_unavailable:
        await mark_tg_resource_availability(group_link, analysis.mark_group_unavailable)
```

---

## Scenario: 批量邀请目标解析与管理员名额恢复

### 1. Scope / Trigger

触发条件：批量邀请准备阶段需要执行账号加入目标、邀请其它执行账号入场，或用主控/副管理员账号调用 `EditAdminRequest` 给执行账号授予邀请权限。

问题背景：同一任务内按账号链条重复解析同一个公开群/频道链接，会反复触发 Telegram `ResolveUsernameRequest`，账号多时容易产生长时间 `FloodWaitError`。同时，旧任务遗留的临时“邀请助手”管理员可能占满管理员名额，导致新的 `EditAdminRequest` 返回 `Too many admins`。

### 2. Signatures

批量邀请准备入口：

```python
await prepare_bulk_invite_accounts(task_id: int, account_ids: list[int] | None = None)
```

管理员授权 helper 必须支持复用已解析目标实体：

```python
await _set_bulk_invite_admins(
    admin_account_id,
    group_link,
    target_account_ids,
    group_entity=resolved_entity,
    interval_seconds=admin_interval,
    protected_account_ids=task_account_ids,
)
```

目标解析 FloodWait 的结构化结果：

```python
{
    "ok": False,
    "error_code": "TARGET_RESOLVE_FLOODWAIT",
    "floodwait_seconds": 31775,
    "floodwait_until": "2026-06-16T12:34:56+00:00",
    "message": "解析目标群/频道触发 Telegram 限流，需等待 31775 秒后重试",
}
```

### 3. Contracts

* 同一任务、同一授权账号、同一目标链接的目标实体解析应尽量复用；缓存 key 至少包含 `task_id`、`admin_account_id`、`group_link`。
* `_set_bulk_invite_admins()` 如果收到 `group_entity`，不得再无条件调用 `admin_client.get_entity(group_link)`。
* 目标解析触发 `FloodWaitError` 时，调用方必须透传 `TARGET_RESOLVE_FLOODWAIT`、等待秒数和恢复时间。
* 运行时看到 `TARGET_RESOLVE_FLOODWAIT` 时，应把账号分配标记为 `floodwait`/冷却，并释放已分配联系人，不应包装成普通 `ACCOUNT_PREPARE_FAILED`。
* 自动清理管理员名额只能清理低风险、rank 为 `邀请助手` 的历史临时管理员；必须保护群主、主控账号、本任务账号和高权限管理员。

### 4. Validation & Error Matrix

| 条件 | 行为 |
|---|---|
| 首次解析目标成功 | 写入进程内目标实体缓存，后续同 key 复用 |
| 目标解析 `FloodWaitError` | 返回 `TARGET_RESOLVE_FLOODWAIT`，包含 `floodwait_seconds` / `floodwait_until` |
| 当前缓存 FloodWait 未到期 | 直接返回缓存的 FloodWait 结果，不再次请求 Telegram |
| 当前缓存 FloodWait 已到期 | 清除缓存并允许重新解析 |
| `EditAdminRequest` 返回管理员数量已满 | 最多清理一个低风险历史 `邀请助手`，再重试一次当前授权 |
| 无可安全清理管理员 | 当前账号准备失败，消息明确说明管理员名额已满且无法安全释放 |

### 5. Good/Base/Bad Cases

* Good：100 个账号使用同一个主控准备同一目标，主控只在任务内首次解析目标；后续授权复用实体。
* Base：主控解析目标被限流，当前账号标记 `floodwait`，日志保留恢复时间，其它链条不被错误包装误导。
* Bad：每个执行账号链条都调用 `admin_client.get_entity(group_link)`，导致同一主控账号反复 `ResolveUsernameRequest` 并触发 8 小时级 FloodWait。

### 6. Tests Required

修改批量邀请准备逻辑时，应至少断言：

* `_set_bulk_invite_admins(..., group_entity=entity)` 不再调用 `admin_client.get_entity(group_link)`。
* 目标解析 `FloodWaitError(seconds=...)` 返回 `TARGET_RESOLVE_FLOODWAIT` 和 UTC 恢复时间。
* `prepare_account_chain()` 不把 `TARGET_RESOLVE_FLOODWAIT` 包装成 `ACCOUNT_PREPARE_FAILED`。
* `run_account_chain()` 对该错误调用 `update_bulk_invite_assignment_status(..., "floodwait", ...)`。
* 管理员满额清理不会撤销非 `邀请助手`、高权限管理员、主控或本任务账号。

### 7. Wrong vs Correct

#### Wrong

```python
group_entity = await admin_client.get_entity(group_link)
await admin_client(EditAdminRequest(channel=group_entity, ...))
```

#### Correct

```python
target_result = await _resolve_bulk_invite_target_entity(task_id, admin_account_id, group_link, admin_client)
if not target_result["ok"]:
    return target_result

await _set_bulk_invite_admins(..., group_entity=target_result["group_entity"])
```

---

## Scenario: 人工频道关注验证确认

### 1. Scope / Trigger

触发条件：群验证人工会话包含 `join_channel` 按钮和 `confirm_joined` 按钮，用户先加入频道，再回到会话确认已加入。

问题背景：`confirm_joined` 是本地人工确认语义，不是 Telegram bot callback 语义。加入频道后，原始验证消息可能已被机器人编辑、删除或失效；继续用旧 `message_id` 调用 `GetBotCallbackAnswerRequest` 会出现 `The specified message ID is invalid`。

### 2. Signatures

按钮入口：`POST /api/verification/conversations/{conversation_id}/click-button`

请求体：

```json
{"button_index": 1}
```

`verification_data.buttons[]` 关键字段：

```json
{
  "type": "callback",
  "action_hint": "confirm_joined",
  "text": "我已加入"
}
```

### 3. Contracts

* `action_hint == "join_channel"`：执行加入频道逻辑，成功后返回提示用户点击确认按钮。
* `action_hint == "confirm_joined"`：直接调用 `finalize_manual_verification()` 完成本地会话，不要求账号客户端在线，不做风控发送检查，不调用 `GetBotCallbackAnswerRequest`。
* 其他 callback 按钮：保留 Telegram callback 行为，继续使用 `click_verification_callback()`。
* 人工验证提示和前端引导应保持中英双语，明确第一步加入频道、第二步只是确认已完成。

### 4. Validation & Error Matrix

| 条件 | 行为 |
|---|---|
| `confirm_joined` 点击时账号客户端不在线 | 仍可完成本地人工验证 |
| `confirm_joined` 对应原始 Telegram 消息已失效 | 不访问 Telegram，避免 message ID invalid |
| `join_channel` URL 无法解析目标 | 返回 URL 按钮缺少可加入链接 |
| 普通 callback 按钮无 `data` | 返回按钮无法点击或保留现有 callback 错误 |

### 5. Good/Base/Bad Cases

* Good：用户点击“加入频道”成功后，再点“我已加入”，会话变为 `completed`，任务绑定恢复为 `assigned`。
* Base：用户只点击“加入频道”，会话仍保持 `pending_verification` 并提示继续确认。
* Bad：把 `confirm_joined` 当成普通 callback，再用旧 `message_id` 请求 Telegram。

### 6. Tests Required

修改人工验证按钮逻辑时，应至少断言：

* `confirm_joined` 分支不会调用 `click_verification_callback()`。
* `confirm_joined` 在没有 `TELEGRAM_CLIENTS[account_id]` 时仍能完成会话。
* `join_channel` 分支成功后仍返回“继续点击确认验证按钮”的中英提示。
* 前端中文和英文文案都说明 join/confirm 两步职责。

### 7. Wrong vs Correct

#### Wrong

```python
if button_type == "callback":
    await click_verification_callback(client, peer, verification_data["message_id"], button)
```

#### Correct

```python
if button_type == "callback" and action_hint == "confirm_joined":
    return await finalize_manual_verification(conversation_id, action_text="人工确认已加入 / Manual join confirmed")
```
