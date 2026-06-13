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
