# 调整新建任务菜单名称

## Goal

将任务面板“新建任务”下拉菜单的中文名称统一为用户指定的简洁命名，不改变菜单顺序、任务类型或点击行为。

## What I Already Know

- 菜单定义在 `frontend/src/App.tsx` 的 `renderCreateTaskMenu()`。
- “群组信息监控”“采集联系人”“批量邀请群/频道”“账号养号”来自 `frontend/src/i18n.tsx`。
- “批量群组信息任务”和“批量加群”目前为中文硬编码。
- 目标顺序与当前顺序一致。

## Requirements

- 菜单按现有顺序显示：`群组信息监控`、`采集用户`、`批量群组信息`、`批量邀请`、`批量加群`、`账号养号`。
- 将中文 `采集联系人` 改为 `采集用户`。
- 将中文 `批量群组信息任务` 改为 `批量群组信息`。
- 将中文 `批量邀请群/频道` 改为 `批量邀请`。
- 已符合目标的 `群组信息监控`、`批量加群`、`账号养号` 保持不变。
- 所有菜单点击处理、禁用状态和排列顺序保持不变。
- 英文语言下的现有菜单名称保持不变。

## Acceptance Criteria

- [ ] 中文界面的“新建任务”菜单依次显示 6 个指定名称。
- [ ] 不再显示 `采集联系人`、`批量群组信息任务`、`批量邀请群/频道`。
- [ ] 每个菜单项仍打开原本对应的任务弹窗。
- [ ] 英文界面名称未发生变化。
- [ ] 前端 TypeScript 检查或生产构建通过。

## Definition of Done

- 完成最小文案修改。
- 验证菜单行为代码未改变。
- 前端构建通过。

## Technical Approach

更新 `frontend/src/i18n.tsx` 中中文语言包的 `tasksConsole.collectContacts` 与 `tasksConsole.bulkInvite`，并更新 `frontend/src/App.tsx` 中新版批量群组信息菜单的硬编码中文。无需修改组件结构或事件处理。

## Decision (ADR-lite)

**Context**: 当前菜单名称长短和产品命名不一致。

**Decision**: 仅调整用户指定的中文显示名称，保持英文翻译和交互逻辑不变。

**Consequences**: 中文菜单更简洁；任务类型、历史任务和英文界面不受影响。

## Out of Scope

- 修改任务弹窗标题、任务卡片类型名称或其它页面文案。
- 修改英文翻译。
- 调整菜单顺序、样式或行为。
- 重命名后端任务类型或 API。

## Technical Notes

- 修改文件：`frontend/src/App.tsx`、`frontend/src/i18n.tsx`。
- 相关规范：`.trellis/spec/frontend/component-guidelines.md`。

## Open Questions

- 无。
