# 群权限与资源可用性

> 记录 Telegram 群发言权限检测结果如何映射到任务记录和 `tg_resources` 全局可用性。

---

## Scenario: 区分账号级禁言和群级禁言

### 1. Scope / Trigger

触发条件：后端通过 Telethon 检测群发言权限，并把结果用于任务跳过、运行绑定、事件日志或 `tg_resources.availability`。

问题背景：`entity.banned_rights` 表示当前账号在该群的个人限制；`entity.default_banned_rights` 表示群默认成员权限。两者都可能禁止发文字，但不能都写成全局群状态。

### 2. Signatures

权限检测结果由 `backend/app/db.py` 的 `_group_send_permission_from_entity(entity, full_chat)` 和 `inspect_group_send_permission(client, raw_link)` 产出。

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
