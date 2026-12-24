# 会话人工消息发送

> 记录实时聊天窗口的人工文本和图片发送契约，覆盖普通私聊会话与待验证会话。

## Scenario: 全部在线账号统一回复

* GET `/api/tasks/fixed-replies` 保留单号配置 `items`，另有 `unified` 配置和运行统计。PUT `/api/tasks/fixed-replies/all` 与单号使用同一请求模型；固定路径必须在参数路由之前声明。
* 全局规则单独保存，默认关闭，不批量写入单号配置。统一开启时优先于单号固定回复和 AI 续聊，关闭后恢复各号独立规则，保留统一文本供下次使用。开启期间不能误编辑单号规则。
* 当前在线账号绑定监听，之后上线自动加入；不批量登录离线账号，不在保存时主动发消息，不补发历史消息。账号库显式关闭接收会暂停该号参与统一回复，重新开启接收可恢复。
* 会话列表的 `unified` 只返回开关、在线/生效/暂停/失败统计，不暴露文案；即使没有任何会话也能查看状态。保存成功且没有活动监听时不显示为正在回复。
* 沿用原接收账号私聊去重、限频、目标和失败反馈。每个账号的每位联系人独立限频。只在新私聊触发时回复，不主动触达历史客户。

## Scenario: 接收账号固定回复

* 聊天顶部提供“固定回复”设置。GET `/api/tasks/fixed-replies` 只返回选择账号和编辑规则所需字段；PUT `/api/tasks/fixed-replies/{account_id}` 接收 `enabled`、`text`、`interval_minutes`。消息列表仅提供开关和运行态，不携带文案。
* 账号间独立，默认关闭，未启用可保存文案。启用时校验非空、最多 1000 字、时间可选 5/30/60/1440 分钟，连接或监听失败不报告开启成功。使用已有 settings 和 action_counters，无需迁移数据库。
* 适用于该号所有新的人对人私聊，优先于 AI 续聊；保留会话原有人工或 AI 模式。仅通过接收账号的已连接客户端向事件原发送者发送纯文本，不换号，不进入重试队列。
* 不向机器人、自身、Telegram 服务号、群聊、验证会话或历史补录发固定回复。每账号串行处理，同一联系人限频；重复事件不再次回复。固定回复仍先检查 dm_passive 风控。失败在会话原因中展示，丢失回执标注待确认。
* 关闭固定回复保留文案。软件需保持运行，账号重新连接时自动恢复已开启规则的私聊监听；不因启动程序而批量登录。账号库关闭账号接收时一并停用此账号固定回复。
* 相关回归：`backend/tests/test_fixed_reply.py` 与 `backend/tests/test_conversation_sync.py`。

## Scenario: 消息面板发送结果、双向同步与联系人用户名

* HTTP 200 不等于发送成功：人工回复和验证回答必须检查 JSON `ok`。`ok=false` 时显示后端原因并保留草稿，不能清空输入框或追加成功气泡。
* 发送成功后刷新当前消息流；列表刷新失败不能误报为发送失败，否则操作者可能重复发送。
* 会话 `updated_at` 和轮询刷新不得清空草稿、图片或解除发送中的互斥状态；切换会话时载入该会话保留的草稿，并隔离发送状态。旧会话的异步发送/读取结果不能覆盖当前会话。
* 发送失败时在输入框上方持续显示“消息未发送”、原因和手动重试入口；风控响应返回 `code=risk_blocked` 和 `retry_after_seconds`，倒计时未结束时发送及重试按钮禁用，到期不自动发送。
* 风控拦截同时更新会话 `reason` 为“消息未发送：<原因>”，不再继续显示上一条消息的成功状态。不得擅自修改风控模板或重新发送旧消息。
* 网络丢失响应时不能确定是否已发送，应提示“发送状态待确认，先核对记录再重试”，不能误报确定成功或确定未发送。
* 普通私聊监听 `NewMessage` 双向事件；出站事件通过 `get_chat()` 识别对方，不能用代表自己的 `get_sender()`。出站同步不触发 AI 自动回复或已读操作。
* 重连更换 Telethon 客户端后，解绑旧客户端的监听并绑定新客户端。
* 同一会话、同一消息角色、同一非空 `tg_message_id` 原子去重，避免实时事件与投递落库/历史补漏竞争。无 Telegram ID 的系统消息保留原行为。
* 已启用接收、账号已连接的普通进行中会话可在读取消息时有界补漏：每会话最多每 15 秒一次、最近 50 条、4 秒超时；不导入本地会话开始之前的历史，不执行 AI 补发，不自动连接离线账号。
* 关闭接收、完成及待验证会话不走普通私聊历史补漏；Telegram 不可用时继续返回本地记录。按 `created_at, id` 展示，保证补录消息在正确时间位置。
* `/api/tasks/conversations` 返回 `target_username` 和 `target_user_id`，但不返回 `target_access_hash`。面板优先显示可点击复制的 `@用户名`；无公开用户名显示“未设置”，不能把自己的聊天账号手机号冒充对方信息。
* `backend/tests/test_conversation_sync.py` 覆盖去重、重连、方向识别、补漏节流/失败回退、离线不连接、用户名及发送风控失败保真；浏览器隔离回归覆盖草稿/发送并发和业务失败提示。

---

## Scenario: 聊天窗口文本与图片发送

### 1. Scope / Trigger

触发条件：前端实时聊天窗口向会话发送人工消息，消息可以是纯文本、纯图片，或图片带文字说明。

问题背景：普通会话和 `pending_verification` 会话有不同后端入口。验证会话必须继续走验证回答 API，否则图片发送会绕过验证状态、风控检查和完成验证逻辑。

### 2. Signatures

普通会话入口：

```http
POST /api/tasks/conversations/{conversation_id}/messages
```

验证会话入口：

```http
POST /api/verification/conversations/{conversation_id}/answer
```

共享 JSON 请求字段：

```json
{
  "text": "optional caption or message",
  "image_data_url": "data:image/png;base64,...",
  "image_name": "screenshot.png",
  "image_mime": "image/png"
}
```

运行时入口：

```python
await send_conversation_message(
    conversation_id,
    text,
    image_data_url=image_data_url,
    image_name=image_name,
    image_mime=image_mime,
)
```

### 3. Contracts

* `text` 可为空；为空但有 `image_data_url` 时发送纯图片。
* `image_data_url` 可为空；为空但有 `text` 时发送纯文本。
* `text` 和 `image_data_url` 不能同时为空。
* `image_data_url` 必须是 base64 data URL 或可被后端 base64 解码的字符串。
* `image_name` 只用于安全推断临时文件后缀和聊天记录标签，不应作为磁盘路径使用。
* `image_mime` 只用于安全推断临时文件后缀；未知 MIME 回退 `.jpg`。
* 普通会话使用 `TaskRuntimeManager.send_manual_message()` 并最终通过 Telethon `send_message` 或 `send_file` 投递。
* 验证会话必须使用 `/api/verification/conversations/{conversation_id}/answer`，通过验证上下文的 `chat_id` 发送，并保留验证风控与 `finalize_manual_verification()` 流程。
* 数据库 `conversation_messages.text` 保存可读文本；图片消息保存 `[图片: <name>]` fallback，不要求存储图片二进制或 data URL。

### 4. Validation & Error Matrix

| 条件 | 行为 |
|---|---|
| `text == ""` 且 `image_data_url == ""` | 返回 `ok=false`，提示消息/回答不能为空 |
| `image_data_url` base64 无法解码 | 返回发送失败，不能写入成功消息 |
| 普通会话发送图片 | 使用 `send_file(entity, tmp_path, caption=text or None)` |
| 验证会话发送图片 | 使用 `send_file(verification_data["chat_id"], tmp_path, caption=text or None)` 后完成验证流程 |
| 验证会话状态不是 `pending_verification` | 返回 `ok=false`，不发送 |
| Telegram 发送失败 | 普通会话进入现有失败处理；验证会话返回发送回答失败 |

### 5. Good/Base/Bad Cases

* Good：待验证会话中发送截图时仍调用验证回答 API，发送成功后会话完成验证。
* Base：普通人工会话中发送文字继续使用原有 JSON payload 的 `text` 字段。
* Bad：前端看到有图片就统一调用普通消息 API，导致 `pending_verification` 会话绕过验证流程。

### 6. Tests Required

修改聊天发送链路时，应至少断言：

* 普通会话纯文本 payload 仍可发送。
* 普通会话纯图片 payload 通过 `send_file` 发送，并写入 `[图片: name]` 聊天记录 fallback。
* `pending_verification` 会话纯文本和图片 payload 都走 `/api/verification/conversations/{id}/answer`。
* 空文本且无图片时前端禁用发送，后端也返回 `ok=false`。
* `Shift+Enter` 保留换行，`Enter` 只在可发送时触发发送。

### 7. Wrong vs Correct

#### Wrong

```tsx
await requestJson(`/api/tasks/conversations/${conversation.id}/messages`, {
  method: "POST",
  body: JSON.stringify({ text, image_data_url }),
});
```

#### Correct

```tsx
const endpoint = conversation.status === "pending_verification"
  ? `/api/verification/conversations/${conversation.id}/answer`
  : `/api/tasks/conversations/${conversation.id}/messages`;

await requestJson(endpoint, {
  method: "POST",
  body: JSON.stringify({ text, image_data_url, image_name, image_mime }),
});
```

---

## Scenario: 待验证会话按钮与权限确认完成

### Signatures

群内验证按钮点击入口：

```http
POST /api/verification/conversations/{conversation_id}/click-button
```

stale callback 刷新后的失败响应：

```json
{
  "ok": false,
  "message": "...",
  "verification_refreshed": true
}
```

### Contracts

* 待验证会话的 inline button 点击入口必须保持严格成功语义：只有 Telegram callback、加入频道或其它真实动作成功后，才能自动调用 `finalize_manual_verification()`。
* 群验证识别不能只凭 `限时`、`分钟内`、`within` 等泛后果词和多个 callback 按钮创建待验证会话；这类后果词必须结合验证关键词、入群用户引用或验证语义按钮才可进入 `button_quiz` / `manual_unknown` 路径。
* 普通广告/推广上下文（例如 `限时活动`、`注册就送`、`大额秒提`、赛事或充值推广）即使来自 bot 且带 callback 按钮，也应优先排除，避免批量加群任务被无关广告暂停为人工验证。
* 如果 Telegram 返回原消息已失效、消息 ID 无效、消息不可操作等 callback 错误，API 应返回清晰的人可读失败提示，并保持会话为 `pending_verification`。
* stale callback 失败时，后端应尝试从群内最近验证消息刷新当前会话的 `verification_data` 与现有群验证系统消息；刷新成功后仍返回失败语义，要求操作者改点新按钮或点击“检查是否已入群”，不能自动重试新按钮。
* stale callback 刷新只应更新原群验证系统消息；`conversation_messages.tg_message_id` 形如 `bot:%` 的 bot 私聊代理消息不得被覆盖。
* 新成员冷却/慢速模式可能让账号暂时不可发言，但这不代表验证失败；“完成验证”入口必须由系统检查账号当前是否已成功入群后决定是否完成。
* 入群确认入口同样必须校验会话仍是 `pending_verification`，避免重复完成或错误状态切换。
* 入群确认入口只有在 `inspect_group_membership()` 返回 `known=true` 且 `joined=true` 时才能调用 `finalize_manual_verification()`；`inspect_group_send_permission()` 只能作为记录/展示发言限制的辅助快照，不能阻塞完成。
* 入群状态未知、账号未连接、账号明确未入群时，必须保持会话为 `pending_verification` 并返回可读原因。
* 按钮验证码验证必须展示足够完整的原验证内容；如果 Telegram 原消息包含图片验证码，人工验证消息应保存并展示有界的 `verification_media` payload。
* 图片按钮验证码应先尝试 AI 识别：`ai_mode=builtin` 必须携带 `image_data_url` 和 `candidate_buttons` 调用授权/内置 AI 视觉服务，`ai_mode=custom` 使用已配置的视觉模型；不能因为内置 AI 模式直接跳过图片识别。
* 图片按钮验证码只有 AI 返回精确候选按钮且置信度达到保守阈值时，才允许自动点击；否则必须回退人工处理。
* AI 图片验证码失败或保守回退时，`verification_data.ai_captcha_decision` 必须保存脱敏后的结构化原因，人工消息正文必须显示可读的 `AI 识别状态`，不能只显示笼统的“当前验证类型需人工处理”。
* 待验证会话的 `verification_data` 应保留轻量审计字段：`debug_snapshot` 记录命中消息与候选消息摘要，`action_history` 记录按钮点击、加入频道、失败和权限确认动作。
* 批量账号并发进入同一个群时，群验证候选消息必须按当前账号身份做归属判断：明确引用当前账号的消息优先，明确引用其它账号的消息不能创建当前账号的 `pending_verification` 会话，无用户引用的通用验证消息才作为兜底。
* 归属判断中的 `@username` 必须保守：只有出现在欢迎/入群用户位置的 username 才视为账号引用；频道/链接类 `@channel` 不能误判为其它账号并阻断通用验证。
* `debug_snapshot`、`verification_media` 和 `action_history` 不应存储 session、auth key、代理密码或其它账号凭据；按钮 callback data 仅沿用现有可执行按钮字段。
* `ai_captcha_decision` 不应保存模型原始大段输出、图片 data URL、API Key、Authorization、access token、auth key 等敏感信息。

### Validation & Error Matrix

| 条件 | 行为 |
|---|---|
| callback 点击返回原消息失效/消息 ID 无效，且群内找到更新后的验证快照 | 返回 `ok=false`、`verification_refreshed=true` 和可读提示；会话保持 `pending_verification`，现有群验证消息按钮/媒体更新为最新快照 |
| callback 点击返回原消息失效/消息 ID 无效，但群内未找到新快照 | 返回原 stale 提示；会话保持 `pending_verification`，原消息不变 |
| `ai_mode=builtin` 且图片/候选按钮齐全 | 调用授权/内置 AI 视觉服务，payload 包含 `image_data_url` 与 `candidate_buttons` |
| 内置 AI 服务额度不足或请求失败 | 回退人工，`ai_captcha_decision.reason` 保存结构化失败码，人工消息展示可读状态 |
| 自定义 AI 未配置 API Key | 回退人工，提示自定义 AI API Key 未配置 |
| AI 返回候选按钮且 `confidence >= 0.85` | 点击对应 callback 按钮并记录 `ai_auto` 成功 |
| AI 返回非候选按钮 | 不点击，回退人工并展示“答案不在候选按钮中” |
| AI 返回候选按钮但 `confidence < 0.85` | 不点击，回退人工并展示低置信度和阈值 |
| 图片缺失、图片过大或没有 callback 候选按钮 | 不调用或不继续 AI 自动点击，回退人工并展示具体原因 |

### Good/Base/Bad Cases

* Good：`GetBotCallbackAnswerRequest` 提示 message ID invalid 时返回“原验证消息已失效或不可点击”，会话仍待验证，前端显示“检查是否已入群”。
* Good：stale callback 后群里已经出现新的验证消息，当前会话会刷新为新题目/新按钮/新媒体，但接口仍返回失败，要求用户点击刷新后的新按钮。
* Good：按钮验证码消息的题目图片出现在候选按钮上方，用户能基于图片选择正确按钮。
* Good：AI 从验证码图片中识别出 `cadd`，候选按钮存在 `cadd` 且置信度足够高，系统自动点击该按钮。
* Good：内置 AI 模式下图片验证码识别请求包含图片 data URL 和候选按钮，远端返回低置信度时会进入人工并显示低置信度原因。
* Good：同一群中同时有账号 A 和账号 B 的验证消息时，账号 A 的会话只选择引用账号 A 的消息。
* Good：`限时活动：注册就送68U` 这类广告消息即使有两个同名 callback 按钮，也不会生成 `pending_verification` 会话。
* Base：频道关注验证仍先执行加入频道，再点击确认按钮；成功后完成会话。
* Base：验证消息没有任何用户引用时，仍可作为通用验证进入人工处理。
* Base：stale callback 刷新时，如果候选里同时存在未变化的旧高优先级消息和已变化的新快照，应优先选中已变化的新快照。
* Bad：按钮验证码只显示候选按钮，不显示图片/完整题目，导致用户只能猜。
* Bad：账号 B 的欢迎验证码被账号 A 的检测流程选中，导致聊天界面不同账号展示同一份不属于自己的验证码快照。
* Bad：把“请关注 @example_channel 后验证”里的频道 username 当成其它账号引用，导致合法通用验证被忽略。
* Bad：AI 返回不在候选列表里的文本或低置信度时仍自动点击。
* Bad：`ai_mode=builtin` 时直接返回 `vision_requires_custom_ai_provider`，导致有视觉能力的内置 AI 永远不会尝试识别图片验证码。
* Bad：把模型原始输出、图片 data URL 或 API Key 写入 `verification_data.ai_captcha_decision` 或系统消息正文。
* Bad：只因为广告文案包含 `限时` 且带多个按钮，就误判为 `button_quiz` 并暂停批量加群任务。
* Bad：点击 `我已加入`、`解禁我` 或其它 callback 失败后直接把会话标记为 completed，或要求用户主观确认“我已完成”。

### Tests Required

修改图片按钮验证码自动识别链路时，应至少断言：

* `ai_mode=builtin` 会调用授权/内置 AI 视觉服务，且请求中包含 `image_data_url` 和 `candidate_buttons`。
* 内置 AI 请求失败、额度不可用、返回非候选按钮或低置信度时，不会自动点击 Telegram callback。
* 低置信度和非候选按钮回退会写入脱敏后的 `verification_data.ai_captcha_decision`，人工消息包含 `AI 识别状态`。
* 成功路径仍要求精确候选按钮和 `confidence >= 0.85`。
* 测试不能进行真实网络请求，需 mock 授权/内置 AI 调用。
* stale callback 回归测试必须覆盖：找到新快照时返回 `verification_refreshed=true` 且更新现有群验证消息；未找到快照时保持原按钮；bot 私聊代理消息存在时不会被群验证刷新覆盖。

---

## Scenario: Bot 私聊群验证代理

### 1. Scope / Trigger

触发条件：群验证消息的按钮会打开 Telegram bot 私聊，例如 `https://t.me/<bot>?start=<payload>`、`tg://resolve?domain=<bot>&start=<payload>`，或在强验证上下文中的裸 Telegram 用户名/链接（如 `mbot`、`t.me/mbot`），需要让操作者在系统聊天窗口内完成 bot 问答、按钮或投票验证。

问题背景：这类验证不是群内 callback，也不是频道关注确认。bot 可能返回普通文本、inline callback、poll/quiz 或后续编辑消息；系统必须代理同一账号与 bot 的交互，但完成验证仍要回到群成员关系检查。

### 2. Signatures

启动群验证 bot 私聊仍复用验证按钮入口：

```http
POST /api/verification/conversations/{conversation_id}/click-button
```

bot 私聊内按钮/投票动作入口：

```http
POST /api/verification/conversations/{conversation_id}/bot-action
```

请求体：

```json
{
  "message_id": "123",
  "control_index": 0
}
```

bot 私聊已启动后，操作者输入框仍使用验证回答入口，但目标 peer 切换为 bot：

```http
POST /api/verification/conversations/{conversation_id}/answer
```

关键按钮字段：

```json
{
  "type": "url",
  "url": "https://t.me/TGBot?start=abc",
  "action_hint": "start_bot_verification",
  "bot_username": "TGBot",
  "start_payload": "abc"
}
```

bot 消息控件字段：

```json
{
  "type": "poll_option",
  "action_hint": "bot_poll_option",
  "text": "10",
  "option": "<base64 option bytes>"
}
```

bot 图片验证码媒体字段复用 `conversation_messages.verification_media`：

```json
[
  {
    "type": "image",
    "mime": "image/png",
    "size": 12345,
    "data_url": "data:image/png;base64,..."
  }
]
```

### 3. Contracts

* bot start URL 只识别显式 `start` 参数；`startgroup` 不能当作私聊验证启动链接。
* 裸 Telegram 用户名/链接没有 `start` 参数时，只能在“按钮文本是验证动作”且“群验证消息上下文强烈指向验证/验证码/禁言/恢复发言，或限时后果 + 入群用户引用”时标记为 `start_bot_verification`，并使用空 `start_payload` 发送 `/start`。
* 旧记录兼容必须保守：只有 URL 按钮里能解析出 bot start，或 URL 按钮携带明确 bot metadata 时才自动执行；不能仅凭 `点我验证`、`tgbot` 这类文本猜测目标 bot。
* 普通频道/群链接即使按钮文案像“点我验证”，只要缺少强验证上下文，不得被重分类为 bot 私聊入口。
* 启动 bot 验证后，`verification_data` 只能保存轻量状态，例如 bot username、start payload、peer id、last message id 和 action history；不得保存 session、auth key、代理密码或 API key。
* 启动 bot 验证发送 `/start` 后必须短暂轮询 bot 私聊消息再返回接口结果；如果 bot 已回复或稍后回复，应把可见 bot 消息追加到当前验证会话。
* 如果 bot 回复引用“上方内容”（例如 `Type the text shown above`），启动后可带入 `/start` 前紧邻的少量入站 bot 消息作为上下文；这个窗口必须按抓取后的消息顺序计数，不能按 Telegram message ID 数值距离判断，因为 message ID 可能存在大间隔。
* 如果短暂轮询后仍没有可见 bot 回复，必须追加一条可读、可操作的 no-reply 状态，提示操作者稍后重试按钮或重新打开 Telegram 侧群验证入口；不能只保留“Bot verification started”。
* bot 私聊消息必须序列化成现有 `conversation_messages` 可展示结构；重复抓到同一条 bot 消息且文本或控件变化时，应更新已有消息，避免 bot 编辑后 UI 保持旧题目/旧选项。
* bot 私聊图片/照片验证码必须写入同一条代理消息的 `verification_media` 字段，使用现有 data URL 格式和大小限制；前端应通过已有验证媒体展示路径显示图片，不新增 UI 协议。
* bot 私聊和群内按钮验证码中的 GIF/动图媒体也必须进入同一 `verification_media` 展示协议：`image/gif` 保持为 `type="image"` data URL；Telegram animated document/video 类媒体可保存为有界 `type="video"` data URL，由前端用验证媒体区域展示。
* Telegram document MIME 为 `application/octet-stream` 或缺失时，如果文件名/属性能保守推断为 GIF 或动画媒体，应使用推断出的可展示 MIME；不能因为泛 MIME 直接丢弃验证码媒体。
* bot 私聊媒体下载失败时不得中断消息代理；应保留文本和按钮，`verification_media` 可为空。媒体超过大小限制时保存 bounded skip payload（`skipped=true`、`reason=media_too_large`、`size`、`mime`），不得保存原始大图。
* 群内按钮验证码媒体下载失败时同样不得静默消失；应保存 bounded skip payload（例如 `skipped=true`、`reason=media_unavailable`、`mime`），让人工处理页展示可读的不可用原因。
* 重复抓到同一条 bot 消息时，若 `text`、`verification_buttons` 或 `verification_media` 任一变化，都必须更新已有 `conversation_messages` 行。
* bot poll/quiz 消息如果普通文本为空，必须从 `message.media.poll.question` 或 `title` 提取可读题目；不能显示 `[Bot message with unsupported media]` 让操作者无法答题。
* bot inline callback 和 poll/quiz 选项只表示 bot 私聊动作；成功后不得自动完成群验证。
* 群验证会话只能由现有确认入口完成：`inspect_group_membership()` 返回 `known=true` 且 `joined=true` 后才能 `finalize_manual_verification()`；发言权限/慢速模式只记录为辅助信息，不能作为完成门槛。

### 4. Validation & Error Matrix

| 条件 | 行为 |
|---|---|
| URL 为 `https://t.me/TGBot?start=abc` | 标记/兼容为 `start_bot_verification`，点击后启动 bot 私聊 |
| URL 为 `tg://resolve?domain=TGBot&start=abc` | 标记/兼容为 `start_bot_verification` |
| 强验证上下文中按钮为 `点我验证` 且 URL 为 `t.me/mbot` 或 `mbot` | 标记为 `start_bot_verification`，`start_payload=""`，点击后向 bot 发送 `/start` |
| URL 为 `https://t.me/TGBot?startgroup=abc` | 不标记为私聊 bot 验证 |
| 普通欢迎/公告上下文中按钮为 `点我验证` 且 URL 为 `https://t.me/example_channel` | 不标记为私聊 bot 验证 |
| 旧按钮只有 `text=点我验证` 且无 URL/metadata | 不执行 bot 验证，保持人工处理 |
| bot `/start` 后短暂延迟才回复 | 在接口返回前轮询并追加 bot 回复 |
| bot `/start` 后回复 `Type the text shown above` 且前一条入站 bot 消息是图片验证码 | 同时追加前一条入站 bot 消息及其 `verification_media`，但不追加更旧无关历史 |
| `/start` 前紧邻验证码消息的 message ID 与 `/start` ID 数值差距很大 | 仍按消息顺序把这条紧邻入站消息纳入上下文 |
| bot `/start` 后无可见回复 | 追加可读 no-reply 状态，提示重试或重新打开 Telegram 侧入口 |
| bot 消息包含图片验证码且大小在限制内 | `verification_media` 保存 `data:image/...;base64,...`，候选按钮仍写入 `verification_buttons` |
| bot 图片验证码超过大小限制 | `verification_media` 保存 skipped payload，文本/按钮继续展示 |
| bot 图片验证码下载失败或无 bytes | `verification_media` 为空，文本/按钮继续展示，接口不报错 |
| 群内按钮验证码为 `image/gif` 或文件名可推断为 `.gif` | `verification_media` 保存 `data:image/gif;base64,...`，候选按钮继续展示 |
| 群内按钮验证码为 Telegram animated document/video | `verification_media` 保存有界 `type="video"` payload，候选按钮继续展示 |
| 群内按钮验证码媒体下载失败 | `verification_media` 保存 skipped payload 并在前端展示不可用原因 |
| 同一 `bot:<message_id>` 再次抓到且媒体变化 | 更新原 `conversation_messages.verification_media` |
| bot poll/quiz 无普通文本但有 question/title | 使用 question/title 作为消息正文并保留选项控件 |
| bot action 成功但群仍不可发言 | 会话保持 `pending_verification`，提示继续检查/处理 |
| bot action 失败或控件不可执行 | 记录失败并保持 `pending_verification` |

### 5. Good/Base/Bad Cases

* Good：群内 `点我验证` 是 `https://t.me/TGBot?start=token`，系统打开 `@TGBot` 私聊，显示 “请选择正确答案 9 + 1” 和 `14/10/1/15` 选项。
* Good：群内验证正文提示“请在 1 分钟内点击按钮完成验证”，按钮 `点我验证 -> t.me/mbot`，系统打开 `@mbot` 私聊并发送 `/start`。
* Good：bot 回复“请点击图片中正确的验证码”并附带图片和 `YZKL/Y1KL/GEAS/210A` 按钮，系统消息同时展示图片、文字和候选按钮。
* Good：群内按钮验证码附带闪烁 GIF，人工验证页在候选按钮上方显示 GIF，操作者能按图选择正确按钮。
* Good：Telegram 把 GIF 作为 `application/octet-stream` document 返回，但文件名是 `captcha.gif`，系统仍推断为 `image/gif` 并展示。
* Good：验证码媒体下载失败时，人工验证页显示“媒体不可用/下载失败”原因，而不是只剩候选按钮。
* Good：bot 回复 `Type the text shown above`，系统同时展示 `/start` 前紧邻的验证码图片消息，即使两条 Telegram message ID 数值相差很大。
* Good：bot 编辑同一条 quiz 消息后，系统更新已存 bot 消息文本和控件，而不是追加重复旧消息。
* Base：bot 返回普通文字问题，操作者在验证会话输入框发送答案到 bot 私聊。
* Bad：bot quiz 只有选项没有题目，正文显示 `[Bot message with unsupported media]`。
* Bad：bot 图片验证码只显示文字和选项，不保存 `verification_media`，导致操作者无法看图选择。
* Bad：群内 GIF 验证码因为 MIME 是 `application/octet-stream` 或 animated document 就被丢弃，导致人工验证页只能猜候选按钮。
* Bad：媒体下载失败时返回空列表，前端没有任何提示，操作者不知道是无图验证还是系统漏图。
* Bad：用 `after_message_id - 1` 这类数值距离推断“上一条消息”，导致 Telegram message ID 有间隔时漏掉真正紧邻的验证码图片。
* Bad：为显示 bot 图片把原始大图或账号/session/auth/proxy 信息写入聊天记录。
* Bad：把 `startgroup` 或普通频道链接当成私聊 bot 验证，导致错误打开 bot 或误导操作者。
* Bad：只因为按钮文本是 `点我验证` 就把任意裸 `t.me/<username>` 当成 bot；必须同时检查群验证上下文。
* Bad：bot 按钮点击成功后直接把群验证会话标记为 completed，绕过群成员关系检查。

### 6. Tests Required

修改 bot 私聊验证链路时，应至少断言：

* bot start URL 识别覆盖 `https://t.me/<bot>?start=...` 和 `tg://resolve?domain=...&start=...`。
* 裸 `t.me/<username>` / `<username>` 只在强验证上下文中识别为 bot 私聊入口，断言 `start_payload == ""`。
* `startgroup` 和普通频道 URL 不会被识别为私聊 bot 验证。
* 旧 URL 按钮可通过 URL 或明确 metadata 兼容启动，纯文本旧按钮不会被猜测执行。
* bot `/start` 后延迟回复时，启动入口会在返回前追加 bot 回复。
* bot 回复 `Type the text shown above` 时，会展示 `/start` 前紧邻的验证码上下文，并断言更旧无关历史不会被追加。
* `/start` 前紧邻验证码消息与 `/start` message ID 存在大数值间隔时，仍按消息顺序纳入该验证码上下文。
* bot `/start` 后没有回复时，会话会追加可读 no-reply 状态。
* bot 图片验证码消息会写入 `verification_media` data URL，且 `verification_buttons` 仍包含候选按钮。
* 群内 GIF/animated document 验证码会写入 `verification_media`，静态图片验证码行为保持不变。
* bot 图片过大、下载失败或无 bytes 时不抛异常，并保留文本/按钮展示。
* 群内验证码媒体过大或下载失败时不抛异常，并保存可见 skipped payload。
* 重复抓取同一 bot 消息时，媒体 payload 变化会更新已有行。
* bot poll/quiz 普通文本为空时，序列化消息正文包含 question/title，且选项仍为 `bot_poll_option` 控件。
* bot action 成功不调用 `finalize_manual_verification()`；完成仍由权限检查路径决定。

### 7. Wrong vs Correct

#### Wrong

```python
if "tgbot" in button_text.lower() or "验证" in button_text:
    await start_bot_verification(button_text)
```

#### Correct

```python
metadata = bot_start_metadata_from_button(button)
if button.get("type") == "url" and metadata:
    await start_bot_verification(metadata)
```

#### Correct

```python
metadata = bot_start_metadata_from_button(button, verification_context_text)
if button.get("type") == "url" and metadata:
    await start_bot_verification({**button, **metadata})
```

#### Wrong

```python
text = message.text or "[Bot message with unsupported media]"
```

#### Correct

```python
text = message.text or poll.question or poll.title or "[Bot message with unsupported media]"
```

#### Wrong

```python
await insert_bot_message(text=text, verification_buttons=controls_json)
```

#### Correct

```python
media_json = json.dumps(await bot_message_media_payload(message), ensure_ascii=False)
await insert_bot_message(text=text, verification_buttons=controls_json, verification_media=media_json)
```

#### Wrong

```python
if not mime.startswith("image/"):
    return []
```

#### Correct

```python
media = await build_verification_media_payload(client, message)
# Supports image/gif, conservatively inferred GIF filenames, animated video payloads,
# and bounded skipped payloads for unavailable media.
```
