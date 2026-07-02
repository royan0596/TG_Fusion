# 状态管理

> 本项目中状态的管理方式。

---

## 概览

<!--
在这里记录本项目的状态管理约定。

需要回答的问题：
- 使用什么状态管理方案？
- 如何决定使用本地状态还是全局状态？
- 如何处理服务端状态？
- 派生状态有哪些模式？
-->

（由团队补充）

---

## 状态类别

<!-- 本地状态、全局状态、服务端状态、URL 状态 -->

### 筛选表单的草稿值与已应用值

需要点击“搜索”或提交表单才生效的筛选 UI，应同时维护草稿值和已应用值。输入控件绑定草稿值，列表/查询逻辑只读取已应用值，表单提交时一次性同步。

```tsx
const [statusDraft, setStatusDraft] = useState("all");
const [statusFilter, setStatusFilter] = useState("all");

function handleFilterSubmit(event: React.FormEvent<HTMLFormElement>) {
  event.preventDefault();
  setStatusFilter(statusDraft);
}
```

不要让下拉框 `onChange` 直接写入列表正在读取的筛选值，否则用户选择选项时会绕过“搜索”按钮即时刷新结果。分页重置也应监听已应用值，而不是草稿值。

### 分页选择器的全集与当前页

左右分栏的 transfer picker 如果两侧都有分页，必须把“已选全集”和“当前页切片”分开维护。提交 payload、去重、待选列表排除逻辑都必须读取已选全集；当前页切片只用于渲染当前页。

```tsx
const selectedPageItems = selectedItems.slice(
  (selectedPage - 1) * SELECTED_PAGE_SIZE,
  selectedPage * SELECTED_PAGE_SIZE,
);

const selectedIds = new Set(selectedItems.map((item) => item.id));
const payload = { item_ids: selectedItems.map((item) => item.id) };
```

分页大小应通过常量统一驱动服务端请求 `limit` 和本地切片大小，避免 UI 文案、请求参数和分页计算漂移。

```tsx
const RESOURCE_PAGE_SIZE = 20;
const SELECTED_PAGE_SIZE = 20;

await requestJson(`/api/resources?limit=${RESOURCE_PAGE_SIZE}&offset=${offset}`);
```

删除或清空已选项后必须 clamp 当前页，避免停留在空页；新增已选项不应强制跳页，避免用户在当前筛选上下文中丢失位置。

### 编辑模式与创建模式的 UI 差异

对话框或表单同时用于创建和编辑时，应根据是否有实体 ID 判断模式，并调整 UI 文案。

```tsx
// 判断模式
const isEditMode = !!draft.id;

// 按钮文案
<Button type="submit">
  {isEditMode ? "保存" : "保存草稿"}
</Button>

// 标题
<DialogTitle>
  {isEditMode ? "编辑任务" : "创建任务"}
</DialogTitle>
```

编辑模式应展示"保存"而非"保存草稿"，因为用户正在修改已存在的实体，而非创建草稿。创建模式可使用"保存草稿"提示用户该操作不会立即执行任务。

避免所有场景都使用同一文案，这会让用户困惑于当前操作的语义。

---

## 何时使用全局状态

<!-- 将状态提升为全局状态的标准 -->

（由团队补充）

---

## 服务端状态

<!-- 如何缓存和同步服务端数据 -->

（由团队补充）

---

## 常见错误

<!-- 团队曾犯过的状态管理错误 -->

（由团队补充）
