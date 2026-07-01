# Codebase Findings

## 群验证链条

- `backend/app/group_verification_runtime.py` 提供 `handle_group_verification(GroupVerificationRequest)`，可作为批量加群成功后的验证处理入口。
- 已支持自动处理频道关注确认、简单 callback、按钮问答、文本问答，并在无法处理时创建 `pending_verification` 人工会话。
- 人工验证入口依赖现有 `/api/verification/conversations/{conversation_id}/click-button` 和 `/api/verification/conversations/{conversation_id}/answer`。
- 新任务应使用 `source="bulk_join_groups"` 接入，避免复制验证逻辑。

## 批量任务运行模式

- `backend/app/task_runtime.py` 的 `TaskRuntimeManager` 按 `tasks.category` 路由运行时，新增任务需要添加 `bulk_join_groups` 的 start/stop 分支。
- `backend/app/bulk_invite_runtime.py` 是最接近的参考：包含账号准备、并发账号调度、冷却轮换、动态领取待处理项、错误分类和事件日志。
- 新任务应建立独立 runtime 模块，避免把批量加群状态塞进既有批量邀请表。

## 账号群资产

- `backend/app/db.py` 已有 `tg_resources` 群库表，保存群/频道资源。
- `backend/app/db.py` 已有 `account_joined_groups` 账号群资产表，使用 `account_id + tg_chat_id` 唯一约束。
- `_record_account_joined_group(account_id, group_link, group_entity)` 可在成功加群后 best-effort 写入账号群资产。
- 资产匹配应优先使用 `tg_chat_id`，其次使用规范化 `link`，避免群 username 变化导致重复资源。

## 风控和错误处理

- `backend/app/send_error_analyzer.py` 已有 FloodWait 和 PEER_FLOOD 分类，可复用错误语义。
- 批量邀请使用账号冷却、随机抖动、目标释放给其他账号、目标侧错误跳过等模式，新任务应沿用。
- 目标解析和加群动作都可能触发 FloodWait，不能包装成普通失败；需要保存恢复时间并让账号进入冷却。

## 前端参考

- `frontend/src/bulk-invite-task-dialog.tsx` 可参考任务创建、编辑、导入、资源选择和进度展示结构。
- `frontend/src/App.tsx` 已按任务 category 对批量邀请做特殊展示，新增 `bulk_join_groups` 需要接入任务类型、日志分类和进度UI。

## Open Implementation Notes

- 需要确认 Telethon 加群入口在现有任务中的具体封装位置，优先复用已有 join/resolve helper。
- 需要为外部导入链接实现规范化、去重、自动 upsert `tg_resources`。
- 需要设计群级覆盖状态：`pending`、`running`、`success`、`partial`、`failed` 或等价状态。
