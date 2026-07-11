# 授权 Worker AI 配置与连接测试

## 1. Scope / Trigger

适用于 `cloudflare/license-worker` 中管理员 AI Provider 配置、Cloudflare AI Gateway 调用和配置连通性测试。新增 Provider 或修改 `/admin/ai-config` 接口时必须同步检查本契约。

## 2. Signatures

* `GET /admin/ai-config`：读取持久化 AI 配置。
* `POST|PUT /admin/ai-config`：规范化并持久化 AI 配置。
* `POST /admin/ai-config/test`：使用请求中的临时配置执行真实连通性测试，不持久化。
* 三个接口均位于现有 `/admin` Basic Auth 边界内。

## 3. Contracts

保存和测试请求共用以下字段及规范化逻辑：

| 字段 | 类型 | 约束 |
|---|---|---|
| `ai_enabled` | string/boolean | `0`、`false`、`off`、`no` 表示停用 |
| `ai_provider` | string | 必须经 Provider 白名单规范化 |
| `ai_model_name` | string | 最长 128；空值使用 Provider 默认模型 |
| `ai_base_url` | string | 最长 300；空值使用 Provider 默认 Base URL |
| `ai_gateway_url` | string | 最长 500；优先于直连 Base URL |

测试成功响应包含 `ok`、`provider`、`model`、`latency_ms` 和最长 200 字符的 `text`。测试不得写入 `ai_gateway_config`，不得要求 license/device，不得调用客户配额或 AI usage 写入函数。

Provider Secret 只从 Worker 环境读取。Grok 不定义 `GROK_API_KEY`，仅在配置 Gateway 时可调用；`.../compat` 按既有规则转换为 `.../grok/chat/completions`。

## 4. Validation & Error Matrix

| 条件 | 行为 |
|---|---|
| 非 `POST` 测试请求 | `method_not_allowed` |
| JSON 无效 | `invalid_json` |
| 临时配置停用 AI | HTTP 503，提示先启用 |
| Provider 无 Secret 且无 Gateway URL | HTTP 503，提示缺少 API Key 或 Gateway 地址 |
| 上游调用失败 | HTTP 502，返回经脱敏且最多 300 字符的错误 |
| 上游返回空文本 | HTTP 502，提示返回空内容 |

错误响应不得包含 API Key、Bearer Token、Gateway Token 或 URL 查询参数中的 key/token 值。

## 5. Good / Base / Bad Cases

* Good：管理员填写尚未保存的 Grok + `grok-4` + `.../compat`，测试成功并看到模型、延迟和返回摘要，刷新页面后持久化配置不变。
* Base：管理员测试已保存的普通 Provider，调用真实上游但不增加客户 AI 使用次数。
* Bad：Grok 未填 Gateway URL，测试被凭据校验拒绝，且不会回退到 xAI 直连。

## 6. Tests Required

* TypeScript：`npm run types` 必须通过。
* 路由：断言 `/admin/ai-config/test` 仅在管理员鉴权后可访问且仅接受 `POST`。
* 数据边界：断言测试处理器不执行 D1 配置写入、license/device 解析、`incrementAiUsage` 或 `writeAiUsageEvent`。
* Provider：断言 Grok 默认 `grok-4`、无 `GROK_API_KEY`、Gateway `.../compat` 路径正确。
* UI：断言测试使用当前表单值，执行期间禁用测试和保存按钮，并在成功或失败后恢复。
* 安全：构造包含 Bearer、API Key 和 token 查询参数的上游错误，断言响应已脱敏。

## 7. Wrong vs Correct

### Wrong

连接测试先保存表单，再调用客户 `/api/ai/chat`。这会覆盖线上配置，并错误消耗授权额度、写入客户使用记录。

### Correct

连接测试把当前表单值发送到 `POST /admin/ai-config/test`，与保存接口共用规范化函数，但直接调用 Provider 传输函数，不进入持久化、授权和客户用量链路。
