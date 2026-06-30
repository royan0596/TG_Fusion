# 组件规范

> 本项目中组件的构建方式。

---

## 概览

<!--
在这里记录本项目的组件约定。

需要回答的问题：
- 使用哪些组件模式？
- props 如何定义？
- 如何处理组合？
- 适用哪些可访问性标准？
-->

（由团队补充）

---

## 组件结构

<!-- 组件文件的标准结构 -->

（由团队补充）

---

## Props 约定

<!-- props 应如何定义和标注类型 -->

（由团队补充）

---

## 样式模式

<!-- 如何应用样式（CSS modules、styled-components、Tailwind 等） -->

### 账号网格状态列

账号列表使用 Fluent `DataGrid` 加自定义 CSS 网格列宽。状态列展示本地化后的 `status-chip`，不得套用通用省略号规则；如果状态文案较长，应优先给状态列和 chip 足够宽度，并让外层表格保持横向滚动。

```css
.account-grid-wrap [role="columnheader"]:nth-child(6),
.account-grid-wrap [role="gridcell"]:nth-child(6) {
  min-width: 128px;
}

.account-grid-wrap [role="gridcell"]:nth-child(6) .status-chip {
  flex: none;
  max-width: none;
  overflow: visible;
  text-overflow: clip;
  white-space: nowrap;
}
```

原因：账号状态包含 `Session不存在`、`缺API配置`、`已登录受限` 等较长中文文案；如果状态列参与 `overflow: hidden` / `text-overflow: ellipsis`，用户无法直接判断账号真实状态。

### 账号网格操作列宽度

账号列表操作列宽度应跟直接展示的行级操作数量同步调整。当前账号行只直接展示上下线、接收消息、删除三个高频操作，其它单账号操作放入右键菜单；对应网格最后一列保持紧凑宽度，并只在账号网格内收紧按钮间距。

```css
.account-grid-wrap [role="row"] {
  grid-template-columns: 36px 50px minmax(118px, .58fr) minmax(82px, .44fr) 76px 128px minmax(170px, 1.18fr) 50px 132px !important;
}

.account-grid-wrap .account-row-actions {
  gap: 4px;
}
```

原因：减少直接按钮数量后，如果仍保留旧操作列宽度，会浪费横向空间并挤压前面的账号信息列；收窄规则必须限定在 `.account-grid-wrap`，避免影响其它表格复用的 `.account-row-actions`。

### 账号状态展示与筛选共用定义

账号列表的状态 chip 和状态筛选下拉必须共用同一份状态选项定义，筛选下拉只在此基础上追加前端派生项（例如 `missing_proxy_config`）。不要手写第二份 `<option>` 列表，否则新增状态时容易出现列表能显示但无法筛选的问题，中英文文案也会漂移。

```tsx
const ACCOUNT_STATUS_OPTIONS = [
  { value: "online", labelKey: "accounts.statusOnline" },
  { value: "session_unauthorized", labelKey: "accounts.statusUnauthorized" },
] as const;

const ACCOUNT_STATUS_FILTER_OPTIONS = [
  ...ACCOUNT_STATUS_OPTIONS,
  { value: "missing_proxy_config", labelKey: "accounts.unconfigured" },
] as const;
```

未知账号状态应完整回退显示原始状态值，不要截断；这能保留排查线索，并避免新后端状态上线时前端只显示部分字符。

### 用户配置文本不走本地化

模板名称、备注、知识库名称、代理名称等由用户创建或从后端持久化返回的文本，应按原值显示，不要传入 `t()` 或按内置 key 强制替换。只有表头、按钮、占位提示、状态枚举等应用文案才应使用 i18n。

```tsx
<strong>{template.name}</strong>
<span>{template.note || "-"}</span>
```

原因：用户配置值是数据，不是界面文案；跟随系统语言切换会导致英文模式下显示错误 key，或把用户保存的中文/英文备注意外替换。

### Fluent 弹窗内抽屉优先使用内置组件

任务弹窗内需要从侧边滑出的选择器、导入面板或临时工作区时，优先使用 Fluent UI 已提供的 Drawer 组件，例如 `OverlayDrawer`、`InlineDrawer`、`DrawerHeader`、`DrawerHeaderTitle`、`DrawerBody`、`DrawerFooter`。不要为单个任务弹窗重新手写 `div` backdrop、panel 和 slide animation，除非 Fluent 组件无法满足明确需求。

如果抽屉语义上属于某个 `DialogSurface`，必须让抽屉视觉范围受该弹窗约束。不要只把 `OverlayDrawer` 写在 `DialogSurface` 的 JSX 子树里就假定它会在弹窗内弹出；overlay 组件可能通过 portal 挂到页面 overlay 层。可行做法是给 `DialogSurface` 绑定 ref，并把该节点传给 `OverlayDrawer.mountNode`，或改用适合父容器布局的 `InlineDrawer`。

```tsx
<OverlayDrawer
  className="task-drawer"
  mountNode={dialogSurfaceRef.current}
  modalType="modal"
  onOpenChange={(_, data) => setDrawerOpen(data.open)}
  open={drawerOpen}
  position="start"
>
  <DrawerHeader>
    <DrawerHeaderTitle>选择资源</DrawerHeaderTitle>
  </DrawerHeader>
  <DrawerBody>{/* picker content */}</DrawerBody>
  <DrawerFooter>{/* actions */}</DrawerFooter>
</OverlayDrawer>
```

原因：Fluent Drawer 自带可访问性、焦点管理、遮罩和关闭语义；手写侧滑层容易遗漏键盘/焦点行为，也会造成每个任务弹窗维护一套不一致的抽屉样式。

---

## 可访问性

<!-- A11y 要求和模式 -->

（由团队补充）

---

## 常见错误

<!-- 团队曾犯过的组件相关错误 -->

（由团队补充）
