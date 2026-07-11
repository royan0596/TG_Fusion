# Telegram AI 自动获客系统授权 Worker

Cloudflare Workers + D1 授权服务，用于管理免费版 / PRO 版 / Team 企业版订阅。

## 路由

客户端接口：

- `POST /api/license/activate`：激活授权码并绑定设备。
- `POST /api/license/refresh`：刷新授权状态、到期时间和配额。
- `POST /api/license/deactivate-device`：解绑当前设备（预留）。
- `GET /healthz`：健康检查。

管理员后台：

- `GET /admin`：后台页面。
- `GET /admin/data`：仪表盘数据。
- `GET /admin/licenses`：授权码列表。
- `POST /admin/licenses/create`：创建授权码。
- `POST /admin/licenses/renew`：续费。
- `POST /admin/licenses/revoke`：作废授权码。
- `POST /admin/licenses/remove-device`：解绑设备。
- `POST /admin/ai-config/test`：使用当前未保存的表单配置测试 AI 上游连通性，不消耗客户配额。

## 部署步骤

```bash
cd cloudflare/license-worker
npm install

npx wrangler d1 create telegram-ai-license
# 把输出的 database_id 填入 wrangler.toml

npx wrangler d1 execute telegram-ai-license --remote --file schema.sql

npx wrangler secret put ADMIN_USER
npx wrangler secret put ADMIN_PASS
npx wrangler secret put LICENSE_SIGNING_KEY

npx wrangler deploy
```

## Grok AI Gateway 配置

在管理后台的“AI 模型配置”中选择 `Grok`，默认模型和 Provider Base URL 分别为 `grok-4` 与 `https://api.x.ai/v1`。Grok 通过已配置上游凭据的 Cloudflare AI Gateway 调用，不需要为 Worker 新增 xAI API Key Secret。

AI Gateway URL 沿用项目的 `.../compat` 格式；Worker 会将其规范化为 `.../grok/chat/completions`。未配置 AI Gateway URL 时，Worker 会因缺少 Grok 直连凭据而拒绝调用。

“测试 AI”可直接验证当前表单中尚未保存的配置。测试请求仅验证真实上游连通性，不需要客户授权码或设备，也不会消耗客户 AI 配额或保存测试配置。

## 第一版人工发码流程

1. 用户付款后，管理员访问 `/admin`。
2. 创建 PRO 月付 / 季付 / 年付 或 Team 授权码。
3. 把授权码发给用户。
4. 用户在软件设置页输入授权码激活。
5. 续费时管理员在后台搜索授权码并延长 30/90/365 天。

## 安全说明

- 授权服务只保存授权码、到期时间、设备绑定、订单和操作日志。
- 不保存 Telegram 账号、客户库、群资源库、代理数据。
- 客户端业务配额由本地后端执行，Cloudflare 只负责订阅状态和配额下发。
