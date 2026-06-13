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
