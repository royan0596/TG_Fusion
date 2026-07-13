# 目标群列表用群标签替换聊天 ID 和预览列

## Goal

精简批量群组信息任务的目标群列表，移除价值较低的“聊天 ID”和独立“预览”列，改为直接展示群资源标签，便于用户快速识别和筛选后的目标群特征。

## What I Already Know

* 用户要求移除“聊天 ID”和“预览”两列。
* 新列名称为“群标签”，标签使用 `XXX/XXX/XXX` 形式展示。
* 目标群整行当前已经支持鼠标点击和键盘 Enter/Space 打开群聊预览，因此独立“查看”按钮不是唯一入口。
* `preview-targets` 当前未返回资源标签，需要从 `tg_resource_tag_links` 和标签词表补充数据。

## Requirements

* 目标群列表移除“聊天 ID”列及其单元格。
* 目标群列表移除“预览”列及“查看”按钮。
* 新增“群标签”列。
* 多个标签使用 `/` 连接，例如 `重点群/行业交流/高活跃`。
* 无标签目标显示 `-`。
* 后端目标预览接口返回每个资源当前关联的标签。
* 保留点击整行及使用 Enter/Space 打开群聊预览的现有交互。

## Acceptance Criteria

* [ ] 表头和数据行均不再显示聊天 ID。
* [ ] 表头和数据行均不再显示独立预览按钮列。
* [ ] 有标签的目标按 `标签1/标签2/标签3` 显示。
* [ ] 无标签的目标显示 `-`。
* [ ] 点击目标行或聚焦后按 Enter/Space 仍可打开群聊预览。
* [ ] 标签列不会破坏列表桌面及窄屏布局。
* [ ] 前端构建与相关后端测试通过。

## Definition of Done

* 前后端标签数据契约一致。
* 列网格和无用样式已同步清理。
* 不修改无关目标筛选与任务执行逻辑。

## Technical Approach

扩展 `_collect_asset_group_message_targets` 查询/聚合逻辑，为每个目标返回稳定排序的资源标签；前端目标类型接收标签数组并拼接名称。将目标列表 CSS 网格从九列调整为八列，用群标签列替换聊天 ID 和预览两列占用的空间。

## Decision (ADR-lite)

**Context**: 独立“查看”按钮占用一列，但目标行本身已有完整的鼠标和键盘预览交互。

**Decision**: 删除按钮列但保留整行预览交互，将释放的空间用于展示群标签。

**Consequences**: 列表更紧凑；需要继续保留行的可点击提示、焦点样式和键盘行为，避免预览能力变得不可发现或不可访问。

## Out of Scope

* 不在列表内编辑标签。
* 不改变目标群标签筛选逻辑。
* 不改变群聊预览抽屉本身。

## Technical Notes

* 前端：`frontend/src/asset-group-message-task-dialog.tsx`
* 样式：`frontend/src/styles.css`
* 后端：`backend/app/db.py`
* 标签关联：`tg_resource_tag_links` 与 `tg_resource_categories`
