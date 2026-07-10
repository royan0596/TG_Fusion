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

### Convention: Fluent 表单控件放入网格时必须允许收缩

Fluent `Dropdown`、`Input` 等控件放入 CSS Grid 时，弹性列应使用 `minmax(0, 1fr)`，控件根节点同时设置 `min-width: 0`。如果同一区域同时包含宽下拉框和输入/按钮组合，优先让下拉框独占一行，避免 Fluent 控件的固有最小尺寸侵入相邻网格列。

```css
.tag-controls {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
}

.tag-picker,
.tag-input {
  width: 100%;
  min-width: 0;
}

.tag-picker {
  grid-column: 1 / -1;
}
```

窄屏断点应把网格收敛为单列，并让操作按钮占满列宽。不要使用多个带正数下限的 `minmax(140px, 1fr)` 列强行排列 Fluent 控件；容器宽度不足时，即使视觉上分配了列，控件仍可能横向重叠。

原因：Fluent 控件根节点可能保留内容驱动的最小尺寸，CSS Grid 默认也不会让 `1fr` 轨道缩到其 min-content 以下；两者叠加会造成下拉框覆盖后续输入框或按钮。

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

### Convention: 自定义右键菜单坐标和定位上下文必须一致

当页面在卡片、面板或弹窗上使用 `transform` 做悬浮动画时，渲染在这些容器内部的自定义右键菜单、悬浮操作层或临时 popup，不能继续直接使用视口 `clientX/clientY` 配 `position: fixed`。`transform` 会让 fixed descendants 改为相对该祖先定位，最终表现为“鼠标点击点和菜单弹出点不一致”。

如果 popup 节点渲染在局部容器内，优先使用 `position: absolute`，并把视口坐标换算成该容器的本地坐标；只有 popup 真正挂到应用级根节点或 portal 根节点时，才继续使用视口坐标加 `position: fixed`。

```tsx
const clampedX = Math.max(margin, Math.min(event.clientX, leftLimit));
const clampedY = Math.max(margin, Math.min(preferredTop, topLimit));
const containerRect = containerRef.current?.getBoundingClientRect();

setMenu({
  x: clampedX - (containerRect?.left ?? 0),
  y: clampedY - (containerRect?.top ?? 0),
});
```

```css
.custom-context-menu {
  position: absolute;
}
```

Good：菜单渲染在 `.panel` 内部时，把点击坐标减去 panel 的 `getBoundingClientRect()`，菜单仍然贴近鼠标位置。

Bad：菜单 JSX 写在带 `transform: scale(1)` 的 `.panel` 内，样式仍然是 `position: fixed`，同时直接把 `event.clientX` / `event.clientY` 填到 `left` / `top`。

测试要求：至少手动验证一次普通位置和靠近视口边缘的位置，确认菜单既贴近点击点，又不会跑出屏幕。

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

### 后端枚举状态展示必须本地化

后端返回的状态枚举、权限标记和可用性标记可以保留原值用于逻辑判断或 CSS class，但用户可见文本必须映射到 i18n 文案。不要直接把 `can_send`、`read_only`、`muted`、`unknown` 等原始值渲染到界面；中文模式下这会形成中英混排，也会把内部协议暴露给用户。

```tsx
function statusClassName(value: string | undefined): string {
  const normalized = (value || "unknown").toLowerCase().replace(/[^a-z0-9_-]+/g, "-");
  return `target-status-${normalized || "unknown"}`;
}

function statusLabel(value: string | undefined, t: Translate): string {
  const labels: Record<string, string> = {
    can_send: t("tgResources.canSend"),
    read_only: t("tgResources.readOnly"),
    muted: t("tgResources.muted"),
    unknown: t("tgResources.availabilityUnknown"),
  };
  return labels[(value || "unknown").toLowerCase()] || t("tgResources.availabilityUnknown");
}

<span className={`target-status ${statusClassName(item.availability)}`}>
  {statusLabel(item.availability, t)}
</span>
```

原因：枚举原值是跨层协议，不是最终 UI 文案。视觉样式需要稳定 class 时仍可使用原值，但显示层必须遵守当前语言，避免中文界面出现英文状态或后端内部命名。

### Fluent 弹窗内抽屉优先使用内置组件

任务弹窗内需要从侧边滑出的选择器、导入面板或临时工作区时，优先使用 Fluent UI 已提供的 Drawer 组件，例如 `OverlayDrawer`、`InlineDrawer`、`DrawerHeader`、`DrawerHeaderTitle`、`DrawerBody`、`DrawerFooter`。不要为单个任务弹窗重新手写 `div` backdrop、panel 和 slide animation，除非 Fluent 组件无法满足明确需求。

如果抽屉语义上属于某个 `DialogSurface`，必须让抽屉成为该弹窗内部布局的一部分，首选 `InlineDrawer`。不要只把 `OverlayDrawer` 写在 `DialogSurface` 的 JSX 子树里就假定它会在弹窗内弹出；overlay 组件可能通过 portal/fixed positioning 使用应用级动画，即使指定 `mountNode` 也可能从主窗口边缘进入。`OverlayDrawer` 更适合应用级侧栏，不应作为 Dialog 内部抽屉的默认方案。

```tsx
<InlineDrawer className="task-drawer" open={drawerOpen} position="start">
  <DrawerHeader>
    <DrawerHeaderTitle>选择资源</DrawerHeaderTitle>
  </DrawerHeader>
  <DrawerBody>{/* picker content */}</DrawerBody>
  <DrawerFooter>{/* actions */}</DrawerFooter>
</InlineDrawer>
```

原因：Fluent Drawer 自带可访问性、焦点管理、遮罩和关闭语义；手写侧滑层容易遗漏键盘/焦点行为，也会造成每个任务弹窗维护一套不一致的抽屉样式。

### Convention: 异步预览抽屉必须展示阶段状态并防旧响应覆盖

任务弹窗内的预览抽屉如果会触发后端连接账号、读取 Telegram、刷新列表等长耗时请求，必须在抽屉内部展示阶段状态，而不是只显示一个泛化 loading。阶段文案应来自后端结构化 `stages` 或前端乐观阶段，并在请求完成后用后端确认结果替换。

```tsx
const requestId = previewRequestRef.current + 1;
previewRequestRef.current = requestId;
const isCurrentRequest = () => previewRequestRef.current === requestId;

setPreviewStages([
  { key: "connect", status: "active", message: "正在检查候选账号连接状态" },
  { key: "read", status: "skipped", message: "等待账号连接后读取群聊" },
]);

const data = await response.json().catch(() => ({}));
if (!isCurrentRequest()) return;
setPreviewStages(Array.isArray(data.stages) ? data.stages : []);
```

关闭抽屉、切换目标或重新刷新时，必须让旧请求失效，避免较慢的旧响应覆盖当前抽屉状态。预览按钮、行点击和 checkbox 同处一行时，按钮和 checkbox 必须 `stopPropagation()`；行级键盘快捷键必须忽略来自按钮、输入框、复选框等 interactive descendants 的事件。

原因：账号自动连接和 Telegram 读取通常不是流式响应，用户需要知道当前是在连接账号还是读取消息；同时抽屉目标切换很快时，旧响应覆盖新目标会显示错误群的消息。

### Convention: 紧凑阶段状态必须保留 enrichment 失败优先级

当抽屉把 `stages[]` 压缩成一行当前状态时，不能简单显示数组最后一项。主读取成功后，后端可能先返回 `metadata failed`，再追加通用 `success done`；此时紧凑状态必须优先显示 enrichment 失败，同时继续展示已经成功加载的消息等主内容。

```tsx
function compactPreviewStage(stages: PreviewStage[]) {
  const reversed = [...stages].reverse();
  const activeStage = reversed.find((stage) => stage.status === "active");
  const enrichmentFailure = reversed.find(
    (stage) => ["metadata", "tags"].includes(stage.key) && stage.status === "failed",
  );

  return activeStage
    ?? enrichmentFailure
    ?? reversed.find((stage) => stage.status === "failed")
    ?? reversed.find((stage) => stage.status !== "skipped")
    ?? null;
}

const currentStage = compactPreviewStage(preview.stages);
const showMessages = preview.ok || preview.items.length > 0;
```

`metadata_warning` 或 failed metadata stage 属于局部降级，不得清空 `items`、切换为整页错误态或隐藏聊天列表。只有连接/读取等主流程失败且没有可显示内容时，才使用阻断式错误状态。

原因：阶段数组表达的是多个子操作结果，不是“最后一项覆盖前面所有项”的日志；若通用 success 吞掉 enrichment warning，用户会误以为成员数、权限或标签已经刷新成功。

### Convention: 服务端刷新不得覆盖 dirty 的 exact-set 草稿

抽屉同时支持服务端刷新和 exact-set 标签编辑时，必须分开维护服务端确认态与用户草稿态。刷新响应可以随时更新确认态和只读展示，但只有草稿未修改时才能同步覆盖草稿；显式保存成功或切换资源时才重置 dirty 状态。

```tsx
const tagDraftDirtyRef = useRef(false);
const [confirmedTags, setConfirmedTags] = useState<ResourceTag[]>([]);
const [tagDraftIds, setTagDraftIds] = useState<string[]>([]);

function applyConfirmedTags(tags: ResourceTag[]) {
  setConfirmedTags(tags);
  if (!tagDraftDirtyRef.current) {
    setTagDraftIds(tags.map((tag) => String(tag.id)));
  }
}

function changeTagDraft(nextIds: string[]) {
  tagDraftDirtyRef.current = true;
  setTagDraftIds(nextIds);
}

function applySavedTags(tags: ResourceTag[]) {
  setConfirmedTags(tags);
  setTagDraftIds(tags.map((tag) => String(tag.id)));
  tagDraftDirtyRef.current = false;
}
```

切换抽屉目标时应先按新的稳定资源身份重建确认态和草稿；旧目标的异步响应仍须通过 request ID/资源 ID 检查后才能调用 `applyConfirmedTags()`。测试或人工检查至少覆盖：编辑草稿后刷新消息不会丢失勾选，以及保存成功后草稿与服务端确认集合重新一致。

原因：exact-set 草稿代表用户即将提交的完整集合。后台消息/元数据刷新属于独立操作，若把返回标签无条件写回同一 state，会静默丢失尚未保存的增删选择。

### Convention: Fluent 富内容多选项必须提供稳定文本并锁定系统项

Fluent `Dropdown`/多选控件的 `Option` 如果用色点、锁图标、标签 chip 等 JSX 作为 children，必须显式提供稳定的 `text` 和可访问名称。标签名称是用户数据，应原样作为搜索/选中摘要文本；锁定说明等应用文案通过 i18n 放入 `aria-label`。系统标签必须保持在 controlled `selectedOptions` 中，并设为不可操作，不能只隐藏删除按钮。

```tsx
const lockedIds = tags
  .filter((tag) => tag.is_system)
  .map((tag) => String(tag.id));

<Dropdown
  multiselect
  selectedOptions={Array.from(new Set([...tagDraftIds, ...lockedIds]))}
  onOptionSelect={(_, data) => {
    const nextIds = Array.from(new Set([...data.selectedOptions, ...lockedIds]));
    changeTagDraft(nextIds);
  }}
>
  {tags.map((tag) => (
    <Option
      key={tag.id}
      value={String(tag.id)}
      text={tag.name}
      aria-label={tag.is_system ? `${tag.name} · ${t("assetGroupMessageDrawer.systemTagLocked")}` : tag.name}
      disabled={Boolean(tag.is_system)}
    >
      <span aria-hidden="true" style={{ backgroundColor: tag.color }} />
      <span>{tag.name}</span>
    </Option>
  ))}
</Dropdown>
```

提交 exact-set payload 前也必须把系统标签并回集合，后端继续作为最终保护边界。验证时应覆盖键盘/读屏可识别标签名、富内容选项仍能按名称匹配，以及用户修改普通标签后系统标签仍处于选中且不可移除状态。

原因：只依赖富 JSX children 会让 Fluent 无法稳定生成按钮摘要、类型匹配文本或无障碍名称；只在视觉上加锁则可能在 controlled selection 更新时意外丢掉系统标签。

### Convention: 群聊预览头像真实图片可选，占位兜底必备

群聊预览抽屉需要呈现消息界面时，头像必须先有前端从 `sender_name` / `sender_id` 派生的确定性占位：稳定色块 + initials/首字符。后端如果返回 `avatar_url`，前端可以在占位头像上方渲染真实头像图片；图片加载失败时必须隐藏图片，露出占位头像，不得显示 broken-image 图标或让布局跳动。

```tsx
function chatAvatarSeed(message: ChatPreviewMessage) {
  return String(message.sender_name || message.sender_id || "unknown");
}

function chatAvatarInitials(message: ChatPreviewMessage) {
  const seed = chatAvatarSeed(message).trim();
  return seed.slice(0, 2).toUpperCase() || "?";
}

<span className="asset-gmt-chat-avatar" style={{ background: avatarColor(chatAvatarSeed(message)) }}>
  {chatAvatarInitials(message)}
  {message.avatar_url ? (
    <img
      alt=""
      className="asset-gmt-chat-avatar-img"
      src={message.avatar_url}
      onError={(event) => {
        event.currentTarget.style.display = "none";
      }}
    />
  ) : null}
</span>
```

消息列表应使用 chat-like row/bubble 布局：头像、发送者、时间、消息气泡分层展示；`outgoing` 可用于右对齐或高亮当前账号消息。头像是视觉辅助，`avatar_url` 不应成为 API 必填字段，也不能影响消息文本渲染。

原因：真实 Telegram 头像存在权限、匿名 sender、下载失败和体积问题；确定性占位保证所有消息都能稳定显示，真实头像只作为渐进增强。

### 任务弹窗表单必须使用分区网格

复杂任务弹窗不要把 `<label>`、输入框、按钮直接顺序堆在一个流式容器里。凡是包含 8 个以上字段或跨多个业务概念的任务配置弹窗，必须使用分区卡片和响应式表单网格：标题/说明、字段标签、控件、帮助文本要有固定结构；桌面端优先 2 列或 3 列，窄屏收敛到 1 列。

```tsx
<section className="asset-gmt-card">
  <div className="asset-gmt-section-head">
    <h3>发送批次与重复</h3>
    <p>控制每批发送量、重复投放和任务完成条件。</p>
  </div>
  <div className="asset-gmt-grid asset-gmt-grid-three">
    <Field label="每批数量" hint="每个调度间隔内启动的发送动作数。">
      <Input type="number" value={String(batchSize)} />
    </Field>
    <Field label="批次间隔秒">
      <Input type="number" value={String(batchIntervalSeconds)} />
    </Field>
    <Field label="结束条件">
      <Select value={endCondition}>{/* options */}</Select>
    </Field>
  </div>
</section>
```

布尔配置使用可点击的设置行，标题和说明分开展示，并给 Fluent `Checkbox` 补充可访问名称。不要把复选框和多个说明文字挤在同一行里。

```tsx
<label className="asset-gmt-check-row">
  <Checkbox aria-label="每群无限重复" checked={unlimitedRepeats} />
  <span>
    <strong>每群无限重复</strong>
    <small>启用后不再使用每群发送次数，直到任务结束条件满足。</small>
  </span>
</label>
```

任务弹窗底部操作区应与内容区分离；弹窗内容可滚动时，保存/启动等主操作应保持在固定底部或清晰的 footer 区域，按钮顺序保持 `取消`、`保存草稿`、`保存并启动`。

原因：任务弹窗字段多且类型混杂，流式布局会导致中文标签和输入框相互挤压，用户无法建立配置顺序，也容易漏配隐藏字段。分区网格让字段按业务概念组织，并保证桌面和窄屏都有稳定对齐。

### Convention: 重复次数字段用 0 表示不限

批量任务弹窗里的重复次数、每目标次数、每群次数等数值字段，如果业务需要“无限/不限”语义，应优先用 `0` 表示不限，而不是额外增加一个“无限重复”复选框。界面文案必须在 label 或 placeholder 中明确说明，例如 `每群次数（0=无限）`。

```tsx
<Field label="每群次数（0=无限）">
  <Input
    min={0}
    placeholder="0=无限"
    type="number"
    value={String(config.per_group_send_limit)}
  />
</Field>
```

保存 payload 时要把展示语义归一化到后端已有字段：

```tsx
const perGroupLimit = positiveInt(config.per_group_send_limit, 1);
const payloadConfig = {
  ...config,
  per_group_send_limit: perGroupLimit,
  unlimited_per_group: perGroupLimit === 0,
};
```

编辑旧任务时，如果旧配置中存在 `unlimited_per_group: true`，前端应把对应次数字段显示为 `0`，避免用户看到一个已隐藏的旧开关状态。

原因：同一个含义同时由数值字段和复选框表达，会让布局变高、状态组合变复杂，还容易出现 `per_group_send_limit` 与 `unlimited_per_group` 不一致。使用 `0=不限` 是批量配置里更紧凑且可测试的约定。

### Convention: 任务进度与尝试记录分开展示

批量任务如果同时存在“目标进度”和“执行/尝试记录”，主进度条必须使用任务目标口径，不能直接用记录表行数作为分母。记录表只表示实际尝试历史，适合排查失败原因，不等于计划工作量。

```tsx
const goalTotal = config.end_condition === "success_total"
  ? Math.max(1, config.total_success_target)
  : Math.max(1, targetProgress.totalTargets);
const goalDone = config.end_condition === "success_total"
  ? targetProgress.success
  : targetProgress.completedTargets;

<strong>{Math.round((goalDone / goalTotal) * 100)}%</strong>
<span>成功发送 {goalDone} / {goalTotal}</span>
<small>目标群 {targetProgress.totalTargets} 个 · 尝试记录 {records.length} 条</small>
```

Good：资产群发任务配置 `total_success_target=10000`，只有 19 条发送尝试时，主进度显示 `成功发送 0 / 10000`，辅助信息显示 `尝试记录 19 条`。

Bad：用 `records.length` 同时作为 Tab 计数、进度条分母和“总计”，导致 19 条失败/跳过记录显示为 `100%`。

测试要求：修改任务记录页时，应覆盖至少一个“目标总量大于尝试记录数”的场景，断言 UI 或计算逻辑不会显示 `attempts / attempts` 作为主目标进度。

### Convention: Telegram 记录复制优先使用浏览器可打开链接

任务记录、资源表格或审计列表里提供“点击复制 Telegram 群/消息”的交互时，复制值应优先是浏览器可打开的 `https://t.me/...` 链接。不要复制内部 `tg://...` 作为首选值，也不要根据私密群、数字 chat id 或不可解析值伪造公开链接。

```tsx
function publicTelegramUsername(value: string | undefined) {
  const link = String(value || "").trim();
  const usernameMatch = link.match(/^@?([A-Za-z0-9_]{5,32})$/);
  if (usernameMatch) return usernameMatch[1];
  const urlMatch = link.match(/^(?:https?:\/\/)?(?:www\.)?(?:t\.me|telegram\.me)\/([A-Za-z0-9_]{5,32})(?:[/?#].*)?$/i);
  return urlMatch ? urlMatch[1] : null;
}

const groupCopyText = publicTelegramUsername(record.group_link)
  ? `https://t.me/${publicTelegramUsername(record.group_link)}`
  : record.group_link || record.group_name || "";
const messageCopyText = publicTelegramUsername(record.group_link) && record.tg_message_id
  ? `https://t.me/${publicTelegramUsername(record.group_link)}/${encodeURIComponent(record.tg_message_id)}`
  : record.tg_message_id || "";
```

失败/跳过记录的“消息/原因”列应复制原始完整错误文本（例如 `record.reason || record.error_message`），展示层可以本地化或截断，但复制值必须保留排查所需的原始内容。

复制成功/失败反馈应使用轻量、自动消失的非阻塞提示；不要把 copy 成功写进持久表单错误区域，避免用户误以为任务配置有错误。

---

## 可访问性

<!-- A11y 要求和模式 -->

（由团队补充）

---

## 常见错误

<!-- 团队曾犯过的组件相关错误 -->

（由团队补充）
