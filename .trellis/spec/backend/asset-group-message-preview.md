# 批量群组信息预览接口

> 记录批量群组信息任务中目标群聊天预览的 API、自动连接和只读边界。

---

## Scenario: 目标群列表标签预览

### 1. Scope / Trigger

触发条件：批量群组信息任务根据账号组和筛选条件加载目标群列表，需要在列表中展示每个已解析群资源的当前标签。

该能力是只读预览，不修改标签、目标筛选或任务执行快照。标签数据必须绑定最终分组目标保留的 `tg_resource_id`，不能因多个账号行或相同标准化链接混入其它资源标签。

### 2. Signatures

```http
POST /api/tasks/asset-group-message/preview-targets
```

目标项新增字段：

```json
{
  "tg_resource_id": 123,
  "group_link": "https://t.me/example_group",
  "resource_tags": [
    { "id": 5, "name": "重点群", "color": "#0F6CBD", "is_system": false }
  ]
}
```

### 3. Contracts

* `resource_tags` 始终为数组；资源无标签或目标未解析到 `tg_resources` 时返回 `[]`。
* 每个标签只包含 `id`、`name`、`color`、`is_system`，与现有 `ResourceTag` 前端类型兼容。
* 标签按系统标签优先、`sort_order`、标签 ID 稳定排序，同一标签不得重复。
* 目标先按标准化群链接聚合候选账号，再使用该目标最终保留的 `tg_resource_id` 单独加载标签。不得直接把标签 JOIN 行跨资源累加到链接分组结果。
* 前端列表使用标签原始名称并以 `/` 拼接；空数组显示 `-`。标签名称属于用户数据，不走 i18n。
* 列表不展示聊天 ID 和独立查看按钮，但必须保留整行点击及 Enter/Space 打开群聊预览；checkbox 交互不得冒泡打开预览。
* 群聊抽屉内的 exact-set 保存、快速新建绑定或 AI 标签应用成功后，前端必须把响应中的完整 `resource_tags` 按有效 `tg_resource_id` 同步到目标列表行、当前抽屉目标和聊天预览确认态。不得按链接回退匹配，也不得把 `selectedResourceTagIds` 等未保存草稿投影到列表。
* 标签写入响应只有在 HTTP/API 成功且仍通过当前 request ID 与 resource ID 校验后才能传播。快速新建只持久化新标签时，列表使用服务端确认集合，但多选草稿必须通过函数式 state 更新保留用户并发修改。

### 4. Validation & Error Matrix

| 条件 | 行为 |
|---|---|
| 一个资源关联多个标签 | 按稳定顺序完整返回并以 `/` 展示 |
| 多个账号行指向同一目标 | 候选账号与标签分别去重，目标只返回一次 |
| 资源没有标签 | 返回 `resource_tags=[]`，前端显示 `-` |
| 目标没有有效 `tg_resource_id` | 返回 `resource_tags=[]`，不得按链接猜测其它资源标签 |
| 两个资源标准化为同一链接 | 只返回分组目标最终保留资源 ID 的标签，不混入另一资源标签 |
| 抽屉标签写入成功 | 使用响应 `resource_tags` 立即更新同资源目标行和抽屉确认态 |
| 标签写入失败、响应过期或用户已切换资源 | 不修改目标列表和当前资源确认态 |
| 快速新建时同时存在未保存多选草稿 | 列表显示服务端确认标签；草稿保留最新选择并追加新建标签和系统标签 |

### 5. Good/Base/Bad Cases

* Good：两个账号都加入同一资源，列表返回一个目标、两个候选账号及一份去重且稳定排序的标签。
* Good：资源 123 快速创建标签成功，列表只更新 `tg_resource_id=123` 的行；用户同时勾选但尚未保存的其它标签仍保留在多选草稿中。
* Base：目标没有资源关联或没有标签，列表标签列显示 `-`，其它目标信息正常显示。
* Bad：在主目标 SQL 中 JOIN 标签后按标准化链接聚合所有行，使另一 `tg_resource_id` 的标签泄漏到当前目标。
* Bad：保存成功后只调用 `setResourceTags()` 更新抽屉，导致目标列表继续显示旧标签；或用 render-time 草稿闭包重建快速创建后的选择，覆盖用户较新的操作。

### 6. Tests Required

* 多标签：断言系统标签优先，其后按 `sort_order` 和 ID 排序，字段形状严格兼容 `ResourceTag`。
* 多账号分组：断言目标、候选账号和标签均不重复。
* 资源身份：构造相同标准化链接的不同资源，断言标签不会跨资源泄漏。
* 空标签与未解析资源：断言都返回 `resource_tags=[]`。
* 筛选回归：断言既有 tag filter 仍按资源标签筛选目标。
* 前端：production build 通过；源码或交互检查确认八列对齐、`/` 拼接、空值 `-`、整行鼠标与键盘预览仍可用。
* 前端确认态同步：覆盖 exact-set 保存、快速新建绑定和 AI 应用，断言都只使用成功响应标签并按 `tg_resource_id` 更新列表、抽屉目标和聊天预览。
* 前端失败与并发：断言失败/过期响应不更新列表；相同链接不同资源不串流；快速新建使用函数式更新保留最新未保存草稿。

### 7. Wrong vs Correct

#### Wrong

```python
# 标签 JOIN 行与账号行一起按链接累计，可能混入同链接的另一资源。
item["resource_tags"].append(tag_from_current_row)
```

#### Correct

```python
# 先完成目标分组，再按最终资源身份批量加载和映射标签。
resource_ids = {item["tg_resource_id"] for item in grouped.values() if item["tg_resource_id"]}
tags_by_resource = await load_tags_for_resources(db, resource_ids)
for item in grouped.values():
    item["resource_tags"] = tags_by_resource.get(item["tg_resource_id"], [])
```

#### Wrong

```typescript
setResourceTags(response.resource_tags);
setSelectedResourceTagIds([...selectedResourceTagIds, createdTagId]);
```

#### Correct

```typescript
if (isCurrentResource() && response.ok) {
  applyConfirmedResourceTags(resourceId, response.resource_tags);
  setSelectedResourceTagIds((current) =>
    Array.from(new Set([...current, createdTagId])),
  );
}
```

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

---

## Scenario: AI 群标签建议与确认应用

### 1. Scope / Trigger

触发条件：群聊天预览抽屉已成功读取群名称、近期消息和资源标签，用户主动请求 AI 判断标签。

AI 分析必须保持只读；标签词表创建和资源关联只能发生在用户从当前抽屉内联确认建议后。确认应用必须是单事务追加，不能覆盖已有普通标签或系统标签。

### 2. Signatures

分析接口：

```http
POST /api/tasks/asset-group-message/suggest-tags
```

```json
{
  "group_name": "Example Group",
  "messages": ["message one", "message two"],
  "vocabulary": [
    { "id": 5, "name": "重点群", "is_system": false }
  ],
  "current_tag_ids": [8]
}
```

确认应用接口：

```http
POST /api/tg-resources/{resource_id}/tags/apply-ai-suggestions
```

```json
{
  "existing_tag_ids": [5],
  "new_tag_names": ["行业交流"]
}
```

### 3. Contracts

* 分析接口必须复用 `generate_ai_text(..., scenario="group_tag_suggestions")`，由系统设置统一选择内置或自定义 AI，不得复制 Provider 分流逻辑。
* 分析上下文使用实时群名称和最多 30 条抽屉消息；消息及标签名称必须在 API / AI 边界限制长度。
* 系统标签不得进入 AI 可选词表，也不得作为可应用建议返回。
* AI 返回值必须解析为字符串标签名称数组，经过 trim、大小写无关去重、已分配标签过滤后最多返回 3 项。
* 每项建议必须明确返回 `kind="existing"` 及有效 `tag_id`，或 `kind="new"` 且不带可应用 ID。
* 分析接口不得写 `tg_resource_categories`、`tg_resource_tag_links` 或其它业务表。
* 前端必须在现有群聊天预览抽屉的标签控件下方内联展示建议，不得打开嵌套 dialog、drawer 或额外 overlay。
* 建议默认选中但允许逐项取消；只有显式确认调用应用接口，取消、重试、关闭抽屉和切换目标都不得写标签。
* 关闭抽屉、切换目标或取消分析时必须失效未完成请求，旧响应不得重新填充当前目标的建议。
* 应用接口必须在单个 SQLite transaction 内校验资源和已有标签 ID、复用或创建普通标签、追加资源标签链接，并返回服务端确认后的完整 `resource_tags`。
* 应用操作只追加，不删除当前普通标签或系统标签；任何一步失败必须整体回滚，包括本次新建的词表项。

### 4. Validation & Error Matrix

| 条件 | 行为 |
|---|---|
| AI Provider、配额或网络失败 | 分析返回可读错误；不写标签，抽屉内联显示失败和重试入口 |
| AI JSON 无效、标签数组缺失或包含非字符串值 | 返回解析错误，不得当作合法空建议 |
| AI 合法返回空数组或结果均已分配 | 返回 `ok=true` 和空建议，由内联区域显示无建议状态 |
| AI 返回重复或超过 3 个名称 | 规范化去重并截取前 3 个 |
| AI 返回系统标签名称 | 过滤，不作为现有或新标签建议 |
| 应用请求包含不存在或系统标签 ID | 整个 transaction 回滚，返回标签校验错误 |
| 新标签名称无效、保留或导致总标签数超过 200 | 整个 transaction 回滚，不保留新词表项或部分链接 |
| 抽屉已关闭、取消或切换目标后分析才返回 | 忽略陈旧响应，不重新显示建议 |

### 5. Good/Base/Bad Cases

* Good：AI 返回一个现有普通标签和一个新名称，用户取消新名称后确认；事务只追加所选现有标签，保留全部当前标签。
* Base：AI 合法返回空建议；抽屉内联显示空状态，不调用应用接口。
* Bad：分析结果到达后立即创建全局标签，或用多个前端请求逐项应用，导致用户取消前写入或失败后留下部分结果。
* Bad：在群聊抽屉上再打开确认弹窗，使用户脱离当前聊天和标签上下文。

### 6. Tests Required

* AI 解析：断言规范化、大小写无关去重、已分配过滤、系统标签过滤和最多 3 项。
* AI 错误：断言非字符串数组项和无效 JSON 返回解析失败，合法空数组仍成功。
* Provider 边界：mock `generate_ai_text`，断言使用 `group_tag_suggestions` scenario，分析路径无数据库写入。
* 应用事务：断言已有和新标签都只追加，当前普通/系统标签保持不变。
* 应用回滚：构造无效已有 ID、系统标签或无效新名称，断言词表和链接均无部分写入。
* 前端构建：TypeScript 和 production build 必须通过；source review 或交互测试确认无嵌套 overlay，取消/关闭/切换目标会使陈旧分析响应失效。

### 7. Wrong vs Correct

#### Wrong

```typescript
for (const suggestion of selectedSuggestions) {
  await fetch(`/api/tg-resources/${resourceId}/tags/quick-create`, {
    method: "POST",
    body: JSON.stringify({ name: suggestion.name }),
  });
}
```

#### Correct

```typescript
await fetch(`/api/tg-resources/${resourceId}/tags/apply-ai-suggestions`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ existing_tag_ids: existingIds, new_tag_names: newNames }),
});
```

---

## Scenario: 群画像广告内容预览

### 1. Scope / Trigger

触发条件：群聊天预览抽屉已经读取当前群名称和近期聊天文本，用户可以先独立分析群画像，再基于该临时画像和独立提示词生成广告文案。

该能力只读，不持久化画像、提示词或文案，也不发送 Telegram 消息。抽屉提示词不得读取或修改任务级 `group_message_config.ai_prompt`。

### 2. Signatures

画像分析：

```http
POST /api/tasks/asset-group-message/analyze-profile
```

```json
{
  "group_name": "跨境卖家交流群",
  "messages": ["最近有人讨论欧洲专线时效"]
}
```

文案生成：

```http
POST /api/tasks/asset-group-message/generate-ad
```

```json
{
  "prompt": "介绍我们的跨境物流服务",
  "group_name": "跨境卖家交流群",
  "group_link": "https://t.me/example_group",
  "profile": {
    "style": "跨境电商",
    "tone": "商务正式",
    "topics": ["欧洲物流", "履约时效"],
    "ad_tolerance": "中",
    "activity_level": "低",
    "summary": "关注跨境物流履约的卖家交流群"
  },
  "language": "zh-CN"
}
```

### 3. Contracts

* 画像分析不读取也不要求 `prompt`；`messages` 只保留去除首尾空白后非空的文本，最多 30 条，每条最多 500 字符。
* 任意一条非空文本都足以生成画像；不得设置消息条数下限或最短字符数。群名称与所有现有可用文本共同参与判断。
* 完全没有文本消息时拒绝分析，不允许仅依据群名称猜测画像。
* 画像分析必须复用 `analyze_group_profile`；分析接口还必须在 API 边界验证完整画像，不能只信任 AI service 返回形状。
* 画像必须完整包含非空字符串 `style`、`tone`、`ad_tolerance`、`activity_level`、`summary` 和非空字符串数组 `topics`；分析与生成接口都使用同一完整性契约。
* 文案生成必须要求前端显式传入已分析画像和非空 `prompt`，不得在生成接口内隐式调用 `analyze_group_profile`。文案必须复用 `generate_group_message_text` 和群消息 prompt 约束。
* `language` 去除首尾空白并限制为 32 字符；空值回退 `zh-CN`。
* 两个接口都不得读写持久化群画像，不得写任务配置、业务表或发送消息。
* 前端开始重新分析时必须立即清空旧画像和旧文案；画像与文案分别展示，画像成功不依赖文案成功。
* 前端切换群、刷新聊天、关闭抽屉、关闭父任务弹窗或重置任务时必须使两类在途请求失效；旧请求的成功、失败和 `finally` 均不得覆盖新状态。

### 4. Validation & Error Matrix

| 条件 | 行为 |
|---|---|
| 分析请求的 `messages` 为空、仅空白或仅媒体占位 | 返回 `ok=false` 和“没有可用聊天文本”，不调用 AI |
| 分析请求只有一条短文本 | 正常结合群名称分析并返回完整画像，不生成文案 |
| 超过 30 条文本 | 只使用前 30 条非空文本 |
| 单条文本超过 500 字符 | 截断为 500 字符后参与分析 |
| 分析结果或生成请求画像缺字段、空 topics 或字段类型错误 | 返回 `ok=false`，生成接口不调用文案生成 |
| 生成请求 `prompt` 为空或仅空白 | 返回 `ok=false` 和可读提示，不调用 AI |
| 文案生成失败 | 返回失败，但前端保留此前独立分析成功的画像 |
| AI 配额不足 | 保留 `license_blocked` 和 `ai_usage` 契约，前端显示可读错误 |
| 请求完成前切换群、刷新、关闭抽屉或父弹窗 | 前端忽略旧响应及其 `finally`，不显示到当前群 |

### 5. Good/Base/Bad Cases

* Good：用户先用一条短消息分析画像，确认结果后填写提示词，生成接口复用该画像生成文案且不再次分析。
* Base：用户只想了解群特征，完成画像分析后不填写提示词也不生成文案。
* Bad：用“至少 10 条、每条超过 10 个字符”作为生成门槛，导致少消息群无法使用已有上下文。
* Bad：仍保留一个“分析并生成”接口，或点击生成时后台自动重新分析，造成两个按钮名义拆分但行为仍耦合。

### 6. Tests Required

* 单条短文本：断言分析接口只调用画像分析，并返回完整画像，不要求提示词。
* 空文本：数组为空、全空白和无文本消息均断言不调用 AI。
* 输入边界：断言最多传递 30 条消息，每条最多 500 字符。
* 画像契约：断言分析响应及生成请求中的缺字段、空 topics、对象或数组型标量字段均失败。
* 生成前置：断言空提示词或无完整画像时不调用文案生成，且生成路径从不调用画像分析。
* 显式复用：断言 `generate_group_message_text` 收到客户端传入的完整画像，并且 `language` 最多 32 字符。
* 配额错误：断言两个接口的 `license_blocked` 和 `ai_usage` 均不丢失。
* 前端构建：TypeScript 和 production build 通过；代码检查确认切群、刷新、关闭抽屉和父弹窗会失效两类旧请求，重新分析会清空旧文案。

### 7. Wrong vs Correct

#### Wrong

```python
profile = await analyze_group_profile(payload.messages, payload.group_name)
message = await generate_group_message_text(prompt=payload.prompt, group_profile=profile)
```

#### Correct

```python
@router.post("/tasks/asset-group-message/analyze-profile")
async def analyze_profile(payload: GroupProfilePreviewPayload) -> dict:
    profile = await analyze_group_profile(bounded_messages(payload.messages), payload.group_name)
    return {"ok": True, "profile": validate_complete_profile(profile)}

@router.post("/tasks/asset-group-message/generate-ad")
async def generate_ad(payload: GroupAdGenerationPayload) -> dict:
    profile = validate_complete_profile(payload.profile)
    message = await generate_group_message_text(prompt=payload.prompt, group_profile=profile)
    return {"ok": True, "message": message}
```
