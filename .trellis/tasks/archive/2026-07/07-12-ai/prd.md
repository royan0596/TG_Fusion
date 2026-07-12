# 群组预览抽屉 AI 广告内容生成预览

## Goal

在批量群信息任务的群组预览抽屉中，允许运营人员输入 AI 提示词，并结合当前群标题与抽屉中已加载的最近聊天内容分析群组画像，生成可直接投放到该群的广告信息预览，从而在启动任务前判断提示词与目标群是否匹配。

## What I Already Know

- 功能入口位于 `frontend/src/asset-group-message-task-dialog.tsx` 的群聊预览抽屉。
- 抽屉当前通过 `/api/tasks/asset-group-message/group-chat-preview` 加载最多 30 条最近消息，并已持有群名称、群链接、候选账号和群元数据。
- 抽屉已有 AI 标签建议交互，可复用独立 loading/error/result 状态和 request-id 防止切换群组时旧响应串台。
- 任务“内容设置”已有 `group_message_config.ai_prompt` 和普通 AI 预览，但现有预览只使用群名称、群链接，不使用聊天内容或群画像。
- 后端已有 `_group_message_prompt` 和 `generate_group_message_text`，实际任务发送也复用它们；新预览应复用同一文案约束，避免预览与发送逻辑形成两套规则。
- 后端已有 `analyze_group_profile`，目标输出包含风格、语气、话题、广告容忍度、活跃度和摘要。
- `analyze_group_profile` 当前实现存在结构性缺陷：有效消息分支的提示词与返回逻辑位于另一个函数的 `return` 之后，属于不可达代码，因此本任务若要真正结合画像，必须修复并验证该函数。
- 最近聊天内容已经在前端内存中，本功能可直接将受限消息样本发送到独立 AI 预览端点，无需后端再次连接 Telegram。

## Assumptions (Temporary)

- “群主画像”按上下文理解为“群组画像”，依据群标题和群内用户聊天内容生成，不分析或推断单个群主个人画像。
- 本次生成结果仅用于预览，不自动保存为任务模板，也不直接发送到群。
- MVP 每次针对当前抽屉中的一个群生成广告内容，不做跨多个群的批量生成。
- 仅发送抽屉当前已加载的文本消息给 AI；媒体消息不上传、不做视觉分析。
- 抽屉提示词是完全独立的临时输入，不读取、不修改任务“内容设置”的 AI 提示词。
- 每次生成使用当前抽屉已加载的聊天快照重新分析，不读取或写入持久化群画像。
- 切换群组时保留独立提示词，立即清空上一群的画像、文案、错误和生成状态。

## Open Questions

- 无。

## Requirements (Evolving)

- 在当前群组预览抽屉内提供提示词输入区和生成操作。
- 抽屉提示词仅在当前编辑会话中临时使用，与任务内容设置完全独立。
- 生成请求结合当前群标题、群链接和最近聊天文本分析群组画像。
- 使用用户提示词、群组画像和当前群上下文生成可直接发送的广告信息预览。
- 每次请求返回一个结构化群组画像和一条广告文案。
- 抽屉展示画像摘要、主要话题、语气和广告容忍度，并展示一条可直接发送的文案。
- 当前群只要有至少一条去除首尾空白后非空的文本消息即可生成，并使用现有的全部可用样本；只有完全没有文本消息时才禁止调用 AI，并提示刷新或选择有聊天记录的群。
- 展示生成中、生成失败、聊天样本不足和生成成功状态。
- 切换群组、刷新群聊或关闭抽屉时，不得让旧 AI 响应覆盖当前群的结果。
- AI 配额不足和 provider 错误沿用现有 AI API 的反馈方式。
- 修复 `analyze_group_profile` 的不可达实现，并保持实际任务发送的画像能力可用。

## Acceptance Criteria (Evolving)

- [ ] 打开有聊天记录的群组预览抽屉后，可以输入提示词并发起广告内容生成。
- [ ] 后端生成时使用当前群标题及受限数量、受限长度的最近聊天文本。
- [ ] 成功响应包含群组画像和至少一条广告信息预览，并在当前抽屉中可读展示。
- [ ] 单次成功响应只生成一条广告文案。
- [ ] 空提示词不会调用 AI，并显示明确提示。
- [ ] 编辑抽屉提示词不会改变任务内容设置中的 `group_message_config.ai_prompt`。
- [ ] 没有可用文本聊天时不伪造画像，并显示明确状态。
- [ ] 只有没有任何非空文本聊天时，生成按钮才不可用且不会调用 AI；单条短文本也允许生成。
- [ ] 快速切换群或关闭抽屉后，过期响应不会显示到其他群。
- [ ] 切换群组时保留临时提示词，但清空上一群的画像和文案。
- [ ] AI 配额不足或生成失败时，抽屉保留输入并允许重试。
- [ ] `analyze_group_profile` 对有效消息能返回结构完整的画像，对无有效消息返回结构完整的空画像。
- [ ] 前端类型检查、后端相关测试通过。

## Technical Approach

- 新增抽屉专用的广告预览 payload 和 API；输入包括独立提示词、当前群名称、群链接、受限聊天文本和界面语言。
- API 边界再次规范化消息：仅保留去除首尾空白后非空的文本，限制消息数量和单条长度，并校验至少有一条文本，不能只依赖前端校验。
- 修复 `analyze_group_profile` 的不可达实现，使其成为可独立测试的结构化画像分析函数。
- 单次请求先调用 `analyze_group_profile`，再将返回画像传入 `generate_group_message_text` 生成一条文案；复用实际任务发送的群消息约束。
- 返回 `{ok, profile, message}` 结构；画像分析或文案生成任一步失败均作为本次预览失败，不返回伪造或半成品结果。
- 前端在抽屉中增加独立提示词、生成按钮、画像卡片和单条文案结果；沿用 AI 标签建议的 request-id 模式防止异步串台。
- 不新增数据库字段，不读取或保存持久化画像，不更改任务级 `group_message_config.ai_prompt`。

## Decision (ADR-lite)

**Context**: 抽屉已有实时聊天快照，而任务级 AI 预览没有聊天上下文；用户需要针对单群试写，且明确要求提示词与任务设置完全独立。

**Decision**: 使用独立抽屉端点，以当前聊天快照实时生成“结构化画像 + 一条广告文案”；仅在没有任何文本聊天时拒绝生成。

**Consequences**: 预览与任务实际发送提示词彼此独立，适合探索但不会自动同步；每次生成需要两次 AI 调用，结果更贴合当前群，但成本和耗时高于仅凭标题生成。

## Implementation Plan

- 修复并测试后端群画像分析函数。
- 新增抽屉广告预览 payload、AI 编排函数和 API 错误处理测试。
- 增加抽屉独立提示词、画像和文案结果交互，并补充样式与文案。
- 运行后端定向测试、前端类型检查和构建，再执行 Trellis 质量检查。

## Definition of Done

- Tests added or updated for profile analysis, API validation/error paths, and critical frontend behavior where existing test infrastructure supports it.
- Frontend typecheck/build and targeted backend tests pass.
- Existing task-level AI preview and runtime group-message generation remain compatible.
- No unrelated dirty-worktree changes are reverted or overwritten.

## Out of Scope

- 自动发送抽屉内生成的广告信息。
- 持久化每个群的广告预览历史。
- 上传媒体消息给视觉模型分析。
- 批量为所有目标群一次性生成并保存个性化文案。
- 将抽屉提示词或生成结果一键采用到任务“内容设置”。
- 仅依据群标题降级生成画像或广告文案。
- 改造目标群选择、附件持久化或任务启动时目标快照刷新行为。

## Technical Notes

- Frontend primary file: `frontend/src/asset-group-message-task-dialog.tsx`.
- Frontend API wrapper: `frontend/src/App.tsx::previewGroupMessageAi`，现有接口不携带聊天内容或画像。
- Backend endpoints and payloads: `backend/app/api.py::GroupMessagePreviewPayload`, `preview_group_messages`, `suggest_asset_group_message_tags`.
- AI implementation: `backend/app/ai_preview.py::analyze_group_profile`, `_group_message_prompt`, `generate_group_message_text`, `generate_group_message_preview`.
- Reuse the drawer's current `chatPreview.items`; cap message count and per-message length at the API/AI boundary, following `suggest_group_tags` conventions.
- Prefer a dedicated preview request over coupling AI generation into the chat-loading endpoint, so Telegram loading/metadata refresh failures remain independent from AI failures.
