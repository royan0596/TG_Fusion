# 日志事件写入规范

本文档定义 TG Fusion 的运行日志写入标准。所有写入 `event_logs` 的代码必须遵守本规范，避免日志中心出现分类混乱、事件名不可搜索、详情字段不一致等问题。

## 核心原则

- 每条日志必须有稳定的 `event_type`，不能使用临时中文句子、异常原文或用户输入作为事件名。
- `event_type` 必须使用小写蛇形命名法：`module_action_result`。
- 同一业务模块必须使用统一前缀，前端日志筛选只能依赖这些稳定前缀。
- `message` 写给运营人员看，必须是简短中文说明。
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

`message` 必须面向运营人员，要求：

- 使用中文。
- 一句话说明发生了什么。
- 包含必要对象：任务、账号、群、资源或记录 ID。
- 不包含大段 JSON、堆栈、敏感信息。

示例：

```text
群发任务 42 发送成功：Web3 交流群，内容：欢迎了解产品...
账号 18 加入群 Startup Leads 需要管理员审批，申请已提交
养号任务 9 已完成一轮账号轮换：上线 20 个账号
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
- `message` 是否是运营人员能看懂的中文说明。
- `details` 是否包含 `task_id`、`account_id`、`group_link`、`record_id` 等可检索字段。
- 是否避免写入敏感信息。
- 前端 `EVENT_LABELS` 是否需要补中文标签。
- 如果新增了新模块前缀，是否同步更新日志中心分类规则和本文档。

## 前端筛选要求

日志中心必须支持：

- 按大类筛选。
- 按具体 `event_type` 筛选。
- 按级别筛选。
- 按关键词搜索 `event_type`、中文标签、`message`、`details`。

前端不得只维护少量硬编码事件选项。具体事件列表应从当前日志数据或后端接口动态生成。

## 后端查询要求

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
