# 后端开发规范

> 本项目后端运行时、数据库和 API 边界约定。

---

## 规范索引

| 指南 | 说明 | 状态 |
|---|---|---|
| [会话人工消息发送](./conversation-manual-messaging.md) | 实时聊天窗口人工文本/图片发送、验证会话入口和消息记录契约 | 已记录 |
| [群权限与资源可用性](./group-permission-availability.md) | Telegram 群发言权限、任务记录、资源库可用性之间的边界 | 已记录 |
| [账号群资产](./account-group-assets.md) | 账号已加入群组资产、群资源库关联、同步 API 与状态契约 | 已记录 |
| [批量群组信息预览接口](./asset-group-message-preview.md) | 目标群聊天预览、自动连接候选账号、阶段响应和只读边界 | 已记录 |
| [批量加群运行时](./bulk-join-groups-runtime.md) | 每群目标覆盖、账号换号、断线和陈旧 running 状态契约 | 已记录 |
| [数据库查询契约](./database-query-contracts.md) | SQLite/aiosqlite 跨表查询、同名列和详情接口字段回显契约 | 已记录 |
| [授权 Worker AI 配置](./license-worker-ai-configuration.md) | AI Provider 配置、Gateway 凭据边界与管理员连通性测试契约 | 已记录 |

---

**语言**：所有文档应优先使用**中文**，必要的代码、命令、路径和专有名词保留英文。
