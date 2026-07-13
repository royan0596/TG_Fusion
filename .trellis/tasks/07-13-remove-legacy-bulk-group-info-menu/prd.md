# 移除旧“批量群组信息”菜单

## Goal

从任务面板的“新建任务”下拉菜单中移除旧版“批量群组信息”入口，引导用户统一使用已经成熟的“批量群组信息任务”。

## What I Already Know

- 旧入口位于 `frontend/src/App.tsx` 的任务创建菜单中，文案来自 `tasksConsole.groupMessage`，点击后调用 `onAddGroupMessage`。
- 新入口“批量群组信息任务”紧邻旧入口，点击后调用 `onAddAssetGroupMessage`。
- 旧 `group_message` 类型仍用于已有任务的展示、编辑和执行兼容；删除创建入口不要求删除这些兼容逻辑。

## Requirements

- “新建任务”下拉菜单不再显示旧版“批量群组信息”。
- “批量群组信息任务”入口继续显示且行为不变。
- 保留已有 `group_message` 任务的查看、编辑、运行和展示能力。
- 移除因旧创建入口消失而不再需要的组件参数传递，但不扩大到旧功能的后端或数据清理。

## Acceptance Criteria

- [ ] 任务面板“新建任务”菜单中不存在“批量群组信息”旧入口。
- [ ] 菜单中仍存在“批量群组信息任务”，并可正常打开新版任务弹窗。
- [ ] 已有 `group_message` 类型任务仍可正常展示和打开编辑弹窗。
- [ ] 前端构建或类型检查通过。

## Definition of Done

- 完成最小前端代码清理。
- 通过前端生产构建。
- 检查变更未删除历史任务兼容路径。

## Technical Approach

从 `TasksConsole` 的创建菜单中删除旧 `MenuItem`，并沿组件边界移除仅供该菜单使用的 `onAddGroupMessage` prop。保留顶层 `openNewGroupMessageTask`、旧弹窗及编辑旧任务的调用链，因为这些路径仍服务于已保存任务。

## Decision (ADR-lite)

**Context**: 新版“批量群组信息任务”已取代旧版创建流程，但数据库中可能仍存在旧任务。

**Decision**: 仅下线旧任务的新建入口，不删除旧任务类型及其编辑、执行兼容代码。

**Consequences**: 用户不能再创建旧任务，但已有旧任务不会失效；后续若确认历史任务已迁移，可另建任务清理旧实现。

## Out of Scope

- 删除或迁移已有 `group_message` 任务。
- 删除旧任务弹窗、后端接口、数据库字段或执行逻辑。
- 重命名“批量群组信息任务”菜单。
- 调整其他任务菜单的顺序或视觉样式。

## Technical Notes

- 主要修改文件：`frontend/src/App.tsx`。
- `frontend/src/i18n.tsx` 中的 `tasksConsole.groupMessage` 可能仍被旧功能文案使用；只有确认无引用时才考虑删除键值。
- 相关规范：`.trellis/spec/frontend/index.md`、`.trellis/spec/frontend/component-guidelines.md`。

## Open Questions

- 无。
