# 群状态禁言误判断

## Goal

修复批量群组信息/群发任务运行时把“某个账号在某群被禁言”的账号级权限状态误写为全局群资源 `muted` 的问题，避免可正常发言的群被错误显示为“禁言”并被后续任务过滤。

## What I Already Know

* 用户反馈示例：`https://t.me/wen_xiaoshuo_love` 没有群级禁言列表，但显示为禁言。
* 数据库中该资源 `availability=muted`，`last_checked_by_account_id=420`，备注为“当前账号在该群被禁言”。
* 事件日志 `group_message_send_permission_blocked` 显示任务 `19` 的账号 `420` 加群前检测到当前账号被禁言，并写入 `marked_availability=muted`。
* 任务 `19` 为 `group_message`，配置 `not_in_group_strategy=auto_join`。
* 代码路径集中在 `backend/app/db.py` 的权限判断和 `backend/app/task_runtime.py` 的资源库标记逻辑。

## Requirements

* 区分账号级禁言和群级不可发言状态。
* 当检测结果是“当前账号在该群被禁言”时，只影响当前任务记录/当前账号绑定，不更新 `tg_resources.availability=muted`。
* 当检测结果是“该群默认禁止成员发言”时，仍可把资源标记为 `muted`。
* 频道只读仍应标记为 `read_only`。
* 现有群不存在、链接无效、付费群等群级不可用标记行为保持不变。
* 修复后不应破坏群验证、自动加群、任务跳过当前记录等现有流程。

## Acceptance Criteria

* [ ] `entity.banned_rights` 导致的“当前账号在该群被禁言”不会调用 `mark_tg_resource_availability(..., "muted")`。
* [ ] `entity.default_banned_rights` 导致的“该群默认禁止成员发言”仍会标记群资源为 `muted`。
* [ ] 账号级禁言时，当前任务记录仍会被跳过并记录原因，避免继续用该账号发送。
* [ ] 频道只读仍标记为 `read_only`，不回归。
* [ ] 有针对性测试覆盖账号级禁言与群级禁言的差异。

## Definition of Done

* 通过相关后端测试或新增针对性测试。
* 通过 Trellis check。
* 若产生新的权限状态约定，评估并更新 `.trellis/spec/`。

## Technical Approach

推荐最小方案：在 `inspect_group_send_permission` / `_group_send_permission_from_entity` 返回值中保留权限作用域信息，让 `task_runtime._resolve_entity` 能判断“是否应该写入全局资源状态”。账号级禁言继续跳过当前账号任务记录，但不污染 `tg_resources`；群级默认禁言、频道只读等继续写入资源库。

## Decision (ADR-lite)

**Context**: 当前 `send_permission_status="muted"` 同时表示账号级禁言和群默认禁言，调用方无法区分作用域。

**Decision**: 修复时让权限检测输出可区分账号级与群级结果，并只把群级事实写入 `tg_resources.availability`。

**Consequences**: 避免单账号状态污染全局群资源；后续如果需要展示“某账号在某群被禁言”，应通过任务绑定/记录或账号-群维度状态表达，而不是全局资源可用性。

## Out of Scope

* 不直接清理历史已误标记的 `tg_resources` 数据。
* 不重做群资源状态模型或新增账号-群权限表。
* 不调整前端状态展示文案，除非实现发现必须同步。

## Research References

* `research/log-diagnosis.md` — 记录 `wen_xiaoshuo_love` 误标记的数据库、日志和代码路径证据。

## Technical Notes

* 关键文件：`backend/app/db.py`、`backend/app/task_runtime.py`。
* 示例资源：`tg_resources.id=1113`，`link=wen_xiaoshuo_love`。
* 示例任务：`tasks.id=19`，账号 `420`。
