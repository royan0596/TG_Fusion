# 账号列表筛选下拉点击搜索后生效

## Goal

账号列表顶部筛选表单中的状态下拉框不应在选择后立即触发列表筛选。用户可以先选择状态和输入手机号，只有点击“搜索”按钮或提交表单后，筛选条件才应用到账号列表，避免下拉选择过程造成列表即时变化。

## What I Already Know

* 用户明确要求：“账号列表筛选下拉，不要一选择就触发筛选，要点击搜索按钮才触发”。
* 账号列表筛选 UI 位于 `frontend/src/App.tsx` 的 `AccountsView`。
* 当前状态下拉的 `value` 绑定 `accountStatusFilter`，`onChange` 直接调用 `setAccountStatusFilter`，因此选择后会立即影响 `visibleAccounts`。
* 手机号搜索已有草稿值 `accountPhoneDraft` 和提交值 `accountPhoneQuery`，点击搜索时通过 `handleAccountFilterSubmit` 应用。

## Requirements

* 状态下拉选择只更新待提交的筛选草稿，不立即改变账号列表结果。
* 点击“搜索”按钮或在筛选表单内提交后，同时应用状态筛选和手机号筛选。
* 账号列表分页重置应跟随已应用的筛选条件变化，而不是下拉草稿值变化。
* 保持现有账号组筛选、批量操作、分页、手机号搜索的行为不变。

## Acceptance Criteria

* [ ] 在账号列表中切换状态下拉选项后，列表内容不会立即变化。
* [ ] 点击“搜索”后，列表按当前下拉状态和手机号输入共同筛选。
* [ ] 修改手机号输入仍不会立即筛选，点击“搜索”后才生效。
* [ ] 搜索提交后分页回到第 1 页。
* [ ] 切换账号组仍按现有行为刷新当前账号列表范围。

## Definition of Done

* 前端实现遵循现有 `AccountsView` 本地状态模式。
* 运行可行的前端类型检查或构建验证。
* 代码变更通过 Trellis check。
* 若发现新的项目约定或坑点，评估是否更新 `.trellis/spec/`。

## Technical Approach

在 `AccountsView` 中为状态筛选增加类似手机号搜索的草稿状态，例如保留一个“下拉当前显示值”和一个“已应用筛选值”。`visibleAccounts` 继续只依赖已应用筛选值；`handleAccountFilterSubmit` 在表单提交时把草稿状态写入已应用筛选值，并同步手机号查询。

## Decision (ADR-lite)

**Context**: 账号列表已有手机号输入草稿与提交值分离的模式，但状态下拉直接绑定实际筛选值，造成交互不一致。

**Decision**: 沿用现有本地状态模式，将状态下拉也改为草稿值加提交值。

**Consequences**: 改动范围集中在 `AccountsView`，不需要调整 API 或数据结构；用户需要点击搜索才看到筛选结果，符合本次需求。

## Out of Scope

* 不改后端账号查询 API。
* 不新增服务端分页或服务端筛选。
* 不调整账号组筛选交互。
* 不重新设计筛选栏样式。

## Technical Notes

* 相关代码：`frontend/src/App.tsx`，`AccountsView` 中的 `accountStatusFilter`、`accountPhoneDraft`、`accountPhoneQuery`、`visibleAccounts`、`handleAccountFilterSubmit` 和筛选表单。
* 相关规范入口：`.trellis/spec/frontend/index.md`。
* 用户已确认：搜索提交时应同时应用状态下拉和手机号输入的当前值。
