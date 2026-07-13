# 群聊预览抽屉更新标签后同步目标列表

## Goal

在“批量群组信息任务”的群聊预览抽屉中成功更新群标签后，立即刷新同一任务面板目标群组列表对应行的“群标签”显示，无需重新点击“加载目标群组”或重新打开任务。

## What I Already Know

- 抽屉与目标列表都由 `frontend/src/asset-group-message-task-dialog.tsx` 管理。
- 目标列表读取 `preview.items[].resource_tags`，并以 `/` 拼接显示。
- 抽屉标签状态读取独立的 `resourceTags`；当前保存成功后只更新抽屉状态，没有回写 `preview.items`。
- 标签有三个持久化入口：多选 exact-set 保存、快速新建并绑定、AI 标签应用。
- 所有成功响应都返回服务端确认后的 `resource_tags`，这是列表应展示的权威值。

## Requirements

- 多选标签保存成功后，目标列表对应资源行立即显示服务端确认标签。
- 快速新建并绑定成功后，目标列表对应资源行立即显示服务端确认标签。
- AI 标签应用成功后，目标列表对应资源行立即显示服务端确认标签。
- 只使用成功响应中的 `resource_tags` 更新列表，不显示尚未持久化的标签草稿。
- 使用稳定 `tg_resource_id` 匹配目标行，并同步当前 `chatTarget` / `chatPreview` 的确认标签状态。
- 保存失败、响应过期或用户已切换目标时，不修改目标列表标签。
- 无标签时列表继续显示 `-`，标签顺序沿用服务端响应顺序并以 `/` 拼接。

## Acceptance Criteria

- [ ] 在抽屉多选中增加或删除标签并保存成功后，对应目标行无需重载即更新。
- [ ] 快速创建标签并成功绑定后，对应目标行无需重载即更新。
- [ ] AI 标签成功应用后，对应目标行无需重载即更新。
- [ ] 其他目标行保持不变，相同标准化链接但不同 `tg_resource_id` 的行不会被错误更新。
- [ ] 保存失败时列表仍显示之前的服务端确认标签。
- [ ] 前端 TypeScript 检查和生产构建通过。

## Definition of Done

- 实现单一、可复用的确认标签回写路径，避免三个成功分支各自维护不同同步逻辑。
- 保留现有请求 ID 和资源 ID 的旧响应保护。
- 完成独立代码检查和前端构建验证。

## Technical Approach

在 `AssetGroupMessageTaskDialog` 内增加一个小型状态同步函数，参数为目标资源和服务端确认的 `ResourceTag[]`。该函数按有效 `tg_resource_id` 更新 `preview.items[].resource_tags`、当前 `chatTarget.resource_tags` 和 `chatPreview.resource_tags`。三个标签持久化成功分支在通过现有 `isCurrentResource()` 校验后调用该函数。

列表回写只使用 API 成功响应，不从 `selectedResourceTagIds` 推导，确保快速新建期间保留的未保存 exact-set 草稿不会泄漏到列表展示。

## Decision (ADR-lite)

**Context**: 抽屉标签和目标列表标签是同一服务端资源的两个前端状态副本，当前只更新前者导致界面不一致。

**Decision**: 在成功响应边界统一传播服务端确认标签，并使用资源 ID 作为同步身份。

**Consequences**: 列表可即时一致，无需额外网络请求；未来新增标签写入入口时必须复用同一确认态同步函数。

## Out of Scope

- 修改标签 API 或后端数据库逻辑。
- 在不同窗口、不同任务弹窗之间做实时广播。
- 自动重新执行目标筛选或改变当前目标选择。
- 将未保存标签草稿实时投影到列表。
- 修改目标列表标签的样式、排序或拼接格式。

## Technical Notes

- 主要文件：`frontend/src/asset-group-message-task-dialog.tsx`。
- 相关前端规范：`.trellis/spec/frontend/component-guidelines.md` 中服务端确认态与 exact-set 草稿分离约定。
- 相关 API 规范：`.trellis/spec/backend/asset-group-message-preview.md` 中资源身份和 `resource_tags` 契约。

## Open Questions

- 无。
