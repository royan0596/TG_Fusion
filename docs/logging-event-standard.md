# 日志事件写入规范

本文档定义 TG Fusion 的运行日志写入标准。所有写入 `event_logs` 的代码必须遵守本规范，避免日志中心出现分类混乱、事件名不可搜索、详情字段不一致等问题。

## 核心原则

- 每条日志必须有稳定的 `event_type`，不能使用临时中文句子、异常原文或用户输入作为事件名。
- `event_type` 必须使用小写蛇形命名法：`module_action_result`。
- 同一业务模块必须使用统一前缀，前端日志筛选只能依赖这些稳定前缀。
- `message` 只作为中文 fallback / 历史兼容字段；日志展示必须优先基于 `event_type + details` 按当前语言生成。
- `details` 写给排障和搜索使用，必须包含结构化字段。
- 不允许在 `details` 写入 API Key、Session、验证码、密码、完整代理密码等敏感信息。
- 新增事件类型时，必须同步确认它属于哪个日志大类；如果没有合适大类，先补充分类规则再写入。

## 事件命名格式

标准格式：

```text
<module>_<action>_<result>
```

示例：

```text
group_message_send_success
group_message_send_group_forbidden
group_verification_detected
bulk_invite_contact_failed
nurture_action_message_sent
active_user_collect_group_done
account_connect_failed
proxy_subscription_refresh_failed
```

允许省略 `result`，但仅限生命周期事件：

```text
task_saved
task_deleted
task_status_changed
nurture_task_initialized
group_message_task_started
```

禁止写法：

```text
send error
发送失败
error_123
groupMessageSuccess
missing invitees
```

## 日志大类与固定前缀

前端日志中心按以下大类筛选。新增写日志代码时，必须优先选择已有前缀。

| 大类 | 事件前缀 / 事件名 | 说明 |
| --- | --- | --- |
| 群组信息监控 | `task_worker_`, `task_group_`, `task_listener_`, `keyword_`, `forward_`, `catch_up_`, `pending_first_reply_` | 关键词监听、群消息回捞、转发、首句私聊等监控任务 |
| 群发任务 | `group_message_` | 批量群发、发群任务、发送记录重试、发群错误分析 |
| 批量邀请建群 | `bulk_invite_`, `bulk_invite_contact_` | 批量邀请联系人、缺失邀请人、入群确认、账号分配等 |
| 账号养号 | `nurture_` | 养号任务初始化、轮换、加群、发言、浏览、动作结果 |
| 活跃用户采集 | `active_user_collect_` | 群成员/活跃用户采集任务 |
| 群验证 | `group_verification_`, `verification_` | 入群验证检测、自动处理、人工处理、验证消息推送 |
| 账号操作 | `account_`, `accounts_`, `session_import` | 账号上线、下线、校验、资料、通知、批量移动、Session 导入 |
| 私聊/会话 | `dm_`, `conversation_` | 私聊接收、AI 回复、会话状态、通知开关、会话删除 |
| 代理/机场 | `proxy_`, `task_proxy_warmup_` | 手动代理测试、机场订阅刷新、代理预热 |
| 资源库/群组资源 | `tg_resource_`, `resource_` | 群组资源、资源分类、可用性标记、AI 分类和画像 |
| 任务管理 | `task_saved`, `task_deleted`, `task_status_changed` | 任务保存、删除、启停状态变化 |
| 风控/运行准备 | `task_account_risk_blocked`, `task_runtime_prepare_`, `task_auto_stopped_` | 任务运行账号准备、风控阻止、自动停止 |
| 系统/其它 | 无匹配前缀 | 临时兜底；新增业务日志不应长期停留在该类 |

## 客户库反馈规则

系统内所有涉及发私信、邀请用户加入群/频道的动作，都必须把可明确归因的执行结果反馈到客户库：

- 私信发送成功时，必须反馈为“私信策略：可以”。
- 私信失败且可明确判断为目标用户侧限制时，必须反馈为“私信策略：不可以”。
- 邀请加群/频道成功时，必须反馈为“受邀策略：可以”。
- 邀请失败且可明确判断为目标用户侧限制时，必须反馈为“受邀策略：不可以”。
- 账号风控、`FLOOD_WAIT`、`PEER_FLOOD`、账号未连接、账号权限不足、网络异常、任务异常等执行侧问题，不得写成目标用户“不可以”。
- 回写必须同时兼容客户与联系人，以 Telegram 用户 ID 为主键，用户名仅作为兜底匹配。
- 新增或修改私信/邀请执行链路时，必须同步检查是否已接入客户库反馈。

这类反馈只表示最近一次可明确归因的系统执行结果，不表示 Telegram 当前隐私策略的实时状态。

## 推荐模块前缀

新增功能应优先使用以下模块前缀：

| 模块 | 前缀 |
| --- | --- |
| 群组信息监控 | `monitor_` 或既有 `task_worker_` / `task_group_` / `task_listener_` / `keyword_` / `forward_` |
| 群发任务 | `group_message_` |
| 批量邀请建群 | `bulk_invite_` |
| 账号养号 | `nurture_` |
| 活跃用户采集 | `active_user_collect_` |
| 群验证 | `group_verification_` |
| 账号 | `account_` / `accounts_` |
| 私聊 | `dm_` |
| 会话 | `conversation_` |
| 代理 | `proxy_` |
| 资源库 | `tg_resource_` |
| 风控 | `risk_` 或 `task_account_risk_` |

注意：已有代码里已经存在 `verification_` 事件。新写入群验证运行时日志优先使用 `group_verification_`，但前端筛选必须兼容两者。

## 日志级别

| 级别 | 使用场景 |
| --- | --- |
| `info` | 正常生命周期、成功结果、可预期的状态变化 |
| `warning` | 可恢复异常、跳过、等待审批、风控阻止、单账号/单群失败但任务可继续 |
| `error` | 操作失败、任务异常、账号不可用、不可自动恢复的问题 |

不要为了突出信息滥用 `error`。例如“群不可发言已跳过”应为 `warning`，不是 `error`。

## `message` 规范

`message` 是中文 fallback / 历史兼容字段，不再作为唯一展示来源。新增日志必须同时保证 `event_type` 稳定、`details` 足够结构化，便于日志 API 按语言生成展示文案。

`message` 要求：

- 使用中文，作为中文界面 fallback 和历史兼容。
- 一句话说明发生了什么。
- 包含必要对象：任务、账号、群、资源或记录 ID。
- 不包含大段 JSON、堆栈、敏感信息。

示例：

```text
群发任务 42 发送成功：Web3 交流群，内容：欢迎了解产品...
账号 18 加入群 Startup Leads 需要管理员审批，申请已提交
养号任务 9 已完成一轮账号轮换：上线 20 个账号
```

## 多语言日志展示规则

TG Fusion 是中英双语产品，运行日志不得只依赖中文自由文本展示。所有新增日志必须遵守“结构化事件 + 展示层本地化”的规则。

## 多语言 UI 文案约束

TG Fusion 已按多语言产品架构组织界面文案。任何开发、修改、增加、修复，只要涉及 UI 界面可见信息，都必须同步考虑中文和英文版本，不允许新增只适配单一语言的硬编码文案。

适用范围包括但不限于：

- 按钮、菜单、Tab、筛选项、操作入口。
- 表单标签、placeholder、帮助说明、校验提示。
- Toast、反馈条、错误提示、成功提示、确认提示。
- 弹窗标题、弹窗正文、确认/取消按钮文案。
- 表格列名、空状态、状态标签、工具栏文字。
- 日志中心事件名、日志详情展示模板。
- 后端 API 返回后会直接显示到前端的可预测业务提示。

实现规则：

- 前端新增或修改界面文案时，必须使用 `frontend/src/i18n.tsx` 中的 key，不得在 TSX 中直接写固定中文或固定英文。
- 同一个新 key 必须同时补充中文和英文文案，不能只补当前开发语言。
- 后端可预测业务提示如果会展示给用户，必须设计多语言展示路径：优先返回稳定状态码/事件码/结构化字段，由前端或 i18n 层按当前语言渲染；确需返回 `message` 时，应确保对应界面有本地化处理或兼容策略。
- 日志展示必须遵守“结构化事件 + 展示层本地化”，新增 `event_type` 时同步补充中英文展示模板。
- 不可预测的异常原文、Telegram/系统错误、第三方返回错误可以保留原文，不做机器翻译，但外层业务说明仍应本地化。
- 代码评审或自检时，凡发现新增 UI 文案未同步中英文，视为未完成。

示例：

```tsx
// 正确：走多语言 key
<Button>{t("appFeedback.resendCode")}</Button>

// 错误：硬编码单语言
<Button>重发验证码</Button>
```

写入规则：

- `event_type` 是稳定事件代码，必须使用小写蛇形命名法。
- `details` 必须包含生成日志文案所需的结构化变量，例如 `task_id`、`account_id`、`phone`、`group_name`、`proxy_name`、`count`、`status`。
- `message` 仅作为中文 fallback / 历史兼容字段，不再作为唯一展示来源。
- 不可预测错误必须放入 `raw_error` 或 `error_message`，不得为了翻译而改写、截断关键排障信息。
- `raw_error` / `error_message` 默认原样展示，不做机器翻译。
- 新增 `event_type` 时，应同步补充中英文日志展示模板。
- 如果暂时没有模板，`details` 也必须足够结构化，保证后续可以补模板。

展示规则：

- `/api/logs` 必须根据 `Accept-Language` 返回适合当前语言的展示文案。
- 中文界面优先返回中文模板；没有模板时可以 fallback 到中文 `message`。
- 英文界面优先使用 `event_type + details` 生成英文文案。
- 模板只翻译可预测的业务语义，不翻译不可预测错误原文。
- 未覆盖模板时，允许 fallback 到原始 `message`，但新代码不应长期依赖 fallback。

示例：

```py
await _append_event_log(
    db,
    level="error",
    event_type="account_connect_failed",
    message=f"账号 {phone}（ID {account_id}）上线失败",
    details={
        "account_id": account_id,
        "phone": phone,
        "raw_error": str(exc)[:500],
    },
)
```

英文界面展示：

```text
Account +86138... (ID 12) failed to connect. Error: TimeoutError(...)
```

中文界面展示：

```text
账号 +86138...（ID 12）上线失败：TimeoutError(...)
```

## `details` 规范

`details` 必须是 JSON 对象，建议包含以下字段。

通用字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `task_id` | number | 关联任务 ID |
| `account_id` | number | 关联账号 ID |
| `group_link` | string | 群链接或群标识 |
| `group_name` | string | 群名称 |
| `record_id` | number | 发送记录、联系人记录或业务记录 ID |
| `status` | string | 业务状态 |
| `error_code` | string | 标准错误码，没有则空字符串 |
| `error_message` | string | 清洗后的错误信息 |
| `raw_error` | string | 原始错误摘要，最多 500 字符 |
| `source` | string | 来源模块 |

批量邀请建群建议字段：

| 字段 | 说明 |
| --- | --- |
| `contact_id` | 联系人记录 ID |
| `target_identity` | 目标用户名或用户 ID |
| `missing_invitees_count` | 缺失邀请人数 |
| `missing_invitees` | 缺失邀请人摘要 |
| `confirmed_in_group` | 是否确认已入群 |
| `confirm_source` | 确认来源 |

群发任务建议字段：

| 字段 | 说明 |
| --- | --- |
| `message_text` | 发送内容摘要，最多 1000 字符 |
| `error_category` | 错误分类 |
| `marked_availability` | 标记后的群可用性 |
| `verification_status` | 群验证状态 |

账号养号建议字段：

| 字段 | 说明 |
| --- | --- |
| `batch_index` | 轮换批次 |
| `action_type` | 养号动作类型，例如 `join_group`、`send_message`、`browse` |
| `next_rotation_at` | 下次轮换时间 |
| `duration_seconds` | 动作耗时 |

群验证建议字段：

| 字段 | 说明 |
| --- | --- |
| `verification_type` | 验证类型 |
| `handler_name` | 处理器名称 |
| `conversation_id` | 人工处理会话 ID |
| `question` | 验证问题摘要 |

## 写入示例

Python 示例：

```py
await _append_event_log(
    db,
    level="warning",
    event_type="group_message_send_group_forbidden",
    message=f"账号 {account_id} 在 {group_name} 发送失败并跳过：{friendly_message}",
    details={
        "task_id": task_id,
        "account_id": account_id,
        "group_link": group_link,
        "group_name": group_name,
        "error_category": "group_forbidden",
        "raw_error": raw_error[:500],
        "marked_availability": "muted",
    },
)
```

## 新增事件检查清单

新增或修改日志写入前，必须检查：

- `event_type` 是否使用稳定小写蛇形命名。
- `event_type` 是否命中本文档中的某个大类。
- `message` 是否是可读的中文 fallback，而不是唯一展示来源。
- `details` 是否包含 `task_id`、`account_id`、`group_link`、`record_id` 等可检索字段。
- `details` 是否包含生成中英文展示文案所需的变量。
- 新增 `event_type` 是否同步补充中英文日志展示模板。
- 不可预测错误是否放入 `raw_error` / `error_message` 并保留原文。
- 是否避免写入敏感信息。
- 前端 `EVENT_LABELS` 是否需要补中英文标签。
- 如果新增了新模块前缀，是否同步更新日志中心分类规则和本文档。

## 前端筛选要求

日志中心必须支持：

- 按大类筛选。
- 按具体 `event_type` 筛选。
- 按级别筛选。
- 按关键词搜索 `event_type`、中文标签、`message`、`details`。

前端不得只维护少量硬编码事件选项。具体事件列表应从当前日志数据或后端接口动态生成。

## 后端查询要求

后端 `/api/logs` 返回日志时，必须读取 `Accept-Language` 并在 API 边界生成当前语言的展示文案。日志入库层不应为了当前语言直接写入英文或其它语言，避免切换语言后历史日志混杂。

日志本地化推荐流程：

1. 用 `event_type` 找到当前语言的日志模板。
2. 用 `details` 填充模板变量。
3. 如果存在 `raw_error` / `error_message`，原样追加到展示文案。
4. 没有模板时 fallback 到原始 `message`。
5. 不对不可预测错误文本做机器翻译。

日志数据量增长后，不能只在前端筛选最近固定数量日志。后端 `/api/logs` 应逐步支持以下查询参数：

```text
level
category
event_type
keyword
task_id
account_id
group_link
limit
```

这样才能查到历史日志中的具体事件，而不是只在最近 150 条里查找。
