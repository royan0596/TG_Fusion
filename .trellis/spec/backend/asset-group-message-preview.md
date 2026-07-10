# 批量群组信息预览接口

> 记录批量群组信息任务中目标群聊天预览的 API、自动连接和只读边界。

---

## Scenario: 目标群聊天预览抽屉

### 1. Scope / Trigger


触发条件：批量群组信息任务前端需要在目标群列表中打开群聊天预览抽屉，并通过后端实时读取 Telegram 最近消息。

该接口跨越前端抽屉、后端 API、账号连接和 Telethon 读取。它必须保持只读预览语义，避免把账号级读取失败误写成全局群资源状态。

### 2. Signatures

API 入口：

```http
POST /api/tasks/asset-group-message/group-chat-preview
```

请求体：

```json
{
  "group_link": "https://t.me/example_group",
  "candidate_account_ids": [101, 102],
  "tg_resource_id": 123,
  "limit": 30
}
```

响应体：

```json
{
  "ok": true,
  "items": [
    {
      "id": "12345",
      "text": "最近群消息文本",
      "sender": "Alice",
      "date": "2026-07-10T12:34:56+00:00",
      "outgoing": false,
      "has_media": false,
      "avatar_url": "data:image/jpeg;base64,..."
    }
  ],
  "total": 1,
  "message": "群聊预览已更新",
  "account_id": 101,
  "account_label": "101",
  "group_name": "Example Group",
  "group_metadata": {
    "resource_id": 123,
    "group_name": "Example Group",
    "kind": "group",
    "member_count": 100,
    "availability": "can_send",
    "can_send_messages": true,
    "send_permission_status": "can_send",
    "send_permission_scope": "none",
    "slow_mode_seconds": 0
  },
  "resource_tags": [
    { "id": 5, "name": "重点群", "color": "#0F6CBD", "is_system": false }
  ],
  "metadata_warning": "",
  "metadata_warning_code": "",
  "stage": "success",
  "stages": [
    { "key": "connect", "status": "done", "message": "账号 101 已连接，准备读取群聊", "account_id": 101 },
    { "key": "read", "status": "done", "message": "读取完成，共 1 条可显示消息", "account_id": 101 },
    { "key": "success", "status": "done", "message": "群聊预览已更新", "account_id": 101 }
  ]
}
```

### 3. Contracts

* `group_link` 必填，空值返回 `ok=false`，并且也必须返回 `stage` / `stages`，保证前端抽屉阶段 UI 契约一致。
* `candidate_account_ids` 是预览账号候选池，后端按顺序尝试，最多扫描 50 个账号。
* `limit` 必须有上限，当前最多读取 50 条消息。
* 如果候选账号已有可用 Telegram client，直接读取，不应重复连接。
* 如果候选账号未连接，必须复用已有 `connect_account(account_id)`，不要创建平行账号连接机制。
* 自动连接成功后必须重新从 `TELEGRAM_CLIENTS` 获取 client，再读取群消息。
* 响应必须包含结构化阶段：`stage` 和 `stages[]`。阶段状态只使用 `active`、`done`、`failed`、`skipped` 等 UI 可映射值。
* 消息 payload 必须保持紧凑，不下载媒体；文本和 sender 名称必须截断到安全长度。
* `avatar_url` 是可选字段，只能用于视觉辅助。后端可以 best-effort 下载真实 Telegram sender profile photo，但必须按 sender 去重、最多下载 20 个 sender 头像、优先小图、单头像最大 128 KiB，并给每个头像下载设置短 timeout。
* 头像下载失败、sender 缺失、匿名管理员、频道/群身份等非个人 sender 必须静默省略 `avatar_url`，让前端回退占位头像；不得因为头像失败导致整次群聊预览失败。
* 消息读取本身保持只读：不得写 `conversation_messages`，不得触发 AI 摘要、发送消息或单群策略持久化。
* 当请求带有效 `tg_resource_id` 且该资源身份与当前成功解析的 Telegram entity 匹配时，可以用**同一个成功读取消息的 client/entity** best-effort 刷新该行 `tg_resources` 的基础信息、成员数和全局权限状态，并返回 `group_metadata` / `resource_tags`。
* `tg_resource_id` 来自客户端，写入或读取标签前必须验证资源的 `tg_chat_id`，无稳定 chat ID 时再验证标准化 link/username；不匹配时不得更新资源，也不得返回该资源的标签。
* 元数据或标签 enrichment 失败不得把成功的消息读取改成失败；应返回 `ok=true`、保留 `items`，并用 `metadata_warning` / `metadata_warning_code` 和 failed metadata stage 告知前端。
* 账号级禁言只更新返回给前端的账号维度权限说明，不得覆盖共享资源的 `availability` / `can_send_messages`；群默认禁言、频道只读和正常可发送状态才按群权限 spec 更新全局字段。
* 没有 `tg_resource_id` 时仍返回实时基础信息用于展示，但必须返回 `RESOURCE_ID_MISSING` warning，且不得持久化或开放标签编辑。

### 4. Validation & Error Matrix

| 条件 | 行为 |
|---|---|
| `group_link` 为空 | 返回 `ok=false`、`stage="failed"`、`stages=[read failed]` |
| `candidate_account_ids` 为空或无有效正整数 | 返回 `ok=false`、`stage="failed"`、`stages=[connect failed]` |
| 候选账号未在线但 `connect_account()` 成功 | 返回 connect done 后继续 read 阶段 |
| 候选账号未在线且连接失败 | 记录该账号 connect failed，继续尝试下一个候选账号 |
| 账号连接后 client 仍不可用 | 记录 read failed，继续尝试下一个候选账号 |
| 账号能解析群但读取消息失败 | 记录 read failed，继续尝试下一个候选账号 |
| 所有候选账号失败 | 返回最后的阶段列表和可读 `message` |
| 群没有可显示文本消息 | 返回 `ok=true`、`items=[]`、`total=0`，由前端显示空状态 |
| sender 头像不可访问或下载超时 | 当前 message 不带 `avatar_url`，预览仍成功 |
| 最近消息来自超过 20 个不同个人 sender | 只尝试前 20 个 sender 头像，其它 message 不带 `avatar_url` |
| 单个头像下载结果超过 128 KiB | 丢弃该头像，当前 message 不带 `avatar_url` |
| `tg_resource_id` 与当前 entity 不匹配 | 消息仍成功，返回 `RESOURCE_ID_MISMATCH` warning，不写资源且不返回标签 |
| 元数据读取/持久化超时或失败 | 消息仍成功，返回 metadata failed stage 和 warning |
| 当前账号被禁言但群本身可用 | 保留资源原有全局 availability/can-send，返回 account scope 权限 |

### 5. Good/Base/Bad Cases
* Good：账号 101 未在线，接口调用 `connect_account(101)` 成功后读取群消息，并返回 connect/read/success 阶段供抽屉展示。
* Base：账号 101 已在线，接口返回 connect skipped/read done/success，不重复连接；消息带有最多 20 个 sender 的 `avatar_url`，其它消息由前端占位头像兜底。
* Bad：读取失败后调用 `mark_tg_resource_availability(group_link, "muted")`，把账号级读取失败污染为全局资源不可用。
* Bad：逐条消息顺序下载头像，或把头像下载异常作为预览接口失败返回。

### 6. Tests Required
* 已在线候选账号：断言不调用 `connect_account()`，返回 `ok=true` 和消息列表。
* 未在线候选账号：断言调用 `connect_account(account_id)`，连接后使用该账号读取消息。
* 无候选账号：断言响应包含 `ok=false`、可读 `message` 和 `stages`。
* 空 `group_link`：断言响应包含失败 `stage` / `stages`，避免前端阶段 UI 缺字段。
* 头像：断言 sender 去重、最多下载 20 个头像、头像失败不影响 `ok=true` 和消息列表序列化。
* 元数据：断言使用成功读取消息的同一个 client/entity，持久化成员数、群级 availability、slow mode，并返回标签。
* 账号级权限边界：断言 account scope mute 不覆盖资源的全局 availability/can-send。
* 资源身份：断言错配 `tg_resource_id` 不更新资源、不泄露该资源标签，但消息仍成功。
* 只读边界：代码 review 必须确认该接口不写会话表、不发送消息；唯一允许的写入是身份验证后的共享资源元数据 enrichment。

### 7. Wrong vs Correct

#### Wrong

```python
if account_id not in TELEGRAM_CLIENTS:
    client = TelegramClient(...)
    await client.connect()
```

#### Correct

```python
if not _client_connected(client):
    connect_result = await connect_account(account_id)
    client = TELEGRAM_CLIENTS.get(account_id)
```

#### Wrong

```python
except Exception:
    await mark_tg_resource_availability(group_link, "muted")
    return {"ok": False, "message": "群不可用"}
```

#### Correct

```python
except Exception as exc:
    stages[-1] = _group_chat_preview_stage("read", "failed", f"账号 {account_id} 读取失败：{exc}", account_id)
    continue
```

#### Wrong

```python
for message in messages:
    message["avatar_url"] = await client.download_profile_photo(message["sender"], file=bytes)
```

#### Correct

```python
sender_entities = _dedupe_person_senders(messages)[:20]
avatar_results = await asyncio.gather(*[
    _download_preview_avatar(client, sender, timeout_seconds=2.0)
    for sender in sender_entities
])
```
