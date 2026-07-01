# 批量加群任务实现

## Goal

实现新的任务类型 `bulk_join_groups`，让小号批量加入目标群组，沉淀为账号持有的群资产。后续做批量发送或其他群内操作时，可以基于这些账号-群资产关系快速选择可用账号。

## Requirements

- 新增“批量加群”任务类型，目标模式采用“每个目标群加入 N 个账号”。
- 每个群的目标账号数 N 采用任务级统一配置，所有目标群使用同一个覆盖数量。
- 支持两种群来源：外部导入群链接，以及从现有群库 `tg_resources` 中选择导入。
- 外部导入群链接时需要规范化链接；如果命中现有 `tg_resources.link`，自动绑定对应 `tg_resource_id`。
- 外部导入群链接如果未命中群库，需要自动创建 `tg_resources` 记录，后续加群成功或同步时补齐标题、`tg_chat_id`、成员数等资料。
- 支持两种账号来源：账号分组选择，以及手动勾选具体账号；最终执行账号池为两者合并去重后的账号集合。
- 从群库导入或任务分配时，需要避开已经持有该群的账号，优先利用 `account_joined_groups` 的 `active` 记录判断。
- 成功加群后，需要记录账号群资产，复用现有 `_record_account_joined_group()` 或同等写入逻辑。
- 加群后遇到反垃圾验证时，复用现有 `handle_group_verification()` 链条，策略为“尽量自动处理，无法处理再转人工”。
- 任务执行采用批量任务模式：账号准备、并发调度、动态领取目标、状态持久化、可停止/恢复。
- 每个群需要追踪目标账号数、成功加入账号数、失败/跳过记录，以及是否已经满足 N 个账号覆盖。
- 当某个群候选账号不足以达到 N 个覆盖时，任务尽力完成可用账号加入，并将该群标记为 `partial` 或等价未达标状态，整体任务继续。
- 风控必须包含加群间隔、随机抖动、账号并发上限、FloodWait 冷却、PEER_FLOOD 长冷却、目标侧错误跳过。
- 前端需要提供任务创建/编辑、群来源导入、账号选择、进度查看、失败明细查看，并复用现有人工验证入口。

## Acceptance Criteria

- 可以创建 `bulk_join_groups` 任务，并配置每个群需要加入的账号数量 N。
- 每个任务只配置一个统一的目标账号数 N，所有目标群共用该配置。
- 创建任务时可以选择账号分组，也可以手动选择账号，系统合并去重后作为候选账号池。
- 可以从外部文本/CSV 导入群链接，去重后进入任务目标池。
- 外部导入链接如果已存在于群库，会自动关联到对应群库资源，并参与已持有账号去重。
- 外部导入链接如果不存在于群库，会自动写入 `tg_resources`，并作为群资产体系的一部分参与后续任务。
- 可以从群库选择群导入，并且不会给已经持有该群的账号重复分配加群动作。
- 任务启动后，多个账号按并发限制执行加群，且同一群直到成功账号数达到 N 后停止继续分配。
- 某个群可用账号不足时，任务不会整体失败；该群保留已成功加入结果并展示未达标原因。
- 成功加入群后，账号群资产会写入或刷新到 `account_joined_groups`。
- 遇到频道关注、按钮确认、AI问答等验证时优先自动处理；无法自动处理时进入现有人工验证流程。
- FloodWait/PEER_FLOOD 会使当前账号进入冷却，目标群释放给其他可用账号继续尝试。
- 群链接失效、群不可访问等目标侧错误会标记目标失败或跳过，不拖垮整个任务。
- 前端可展示任务整体进度、每个群覆盖进度、账号状态、等待人工验证数量、错误明细。

## Technical Approach

- 后端新增 runtime 模块，参考 `bulk_invite_runtime.py` 的账号并发、状态机、冷却和错误分类模式。
- `TaskRuntimeManager` 按 `category == "bulk_join_groups"` 路由到新 runtime 的启动/停止函数。
- 数据库新增配置表、目标群表、账号分配表、尝试/结果表；字段设计需要支持“每群 N 个账号”的覆盖进度。
- 群库来源复用 `tg_resources`；账号已持有判断复用 `account_joined_groups`，按 `tg_resource_id`、`tg_chat_id` 或规范化链接做匹配。
- 外部导入来源需要先做链接规范化，并优先关联 `tg_resources` 中已有资源。
- 外部导入未命中群库时应创建最小 `tg_resources` 记录，字段至少包含 `kind='group'`、`link`、`display_link`、`source='bulk_join_groups'`。
- 加群成功后调用现有账号群资产记录逻辑，避免新增重复资产同步实现。
- 验证处理通过 `GroupVerificationRequest(source="bulk_join_groups")` 接入现有 `group_verification_runtime.py`。
- 前端可参考 `bulk-invite-task-dialog.tsx` 的任务配置、资源选择、导入和进度展示模式，但文案和数据模型按“群覆盖”调整。
- 账号选择UI需要同时支持账号分组和手动账号列表，避免只靠单一方式限制运营灵活性。

## Decision (ADR-lite)

**Context**: 批量加群既可以按“每账号加 N 个群”设计，也可以按“每群加入 N 个账号”设计。用户明确选择模式B。

**Decision**: MVP采用“每个目标群加入 N 个账号”的覆盖模式。

**Consequences**: 需要以群为核心追踪覆盖进度，分配时要避开已持有该群的账号；相比每账号配额模式，进度模型更复杂，但更贴合后续针对特定群做批量发送的需求。

**Context**: 任务执行账号可以只按账号分组、只手动选择，或两者都支持。用户选择两者都支持。

**Decision**: MVP支持账号分组和手动账号选择，最终候选账号池合并去重。

**Consequences**: 前端配置稍复杂，但复用现有任务的账号分组能力，同时保留临时排除/加入个别账号的灵活性。

**Context**: 每个群的目标账号数可以任务级统一，也可以每个群单独配置。用户选择任务级统一配置。

**Decision**: MVP仅支持任务级统一 N。

**Consequences**: 降低导入、UI、分配和进度统计复杂度；未来如需重点群特殊覆盖，可在目标群表上扩展单群覆盖字段。

**Context**: 外部导入群链接可能已经存在于群库。如果不关联群库，会降低账号已持有去重准确性。

**Decision**: 外部导入时自动规范化链接，并在命中 `tg_resources.link` 时绑定 `tg_resource_id`。

**Consequences**: 外部导入和群库选择可以复用同一套资产判断逻辑；实现上需要在导入阶段或分配阶段维护链接到资源的映射。

**Context**: 外部导入的新群如果只存在于任务目标里，会削弱后续资产复用和去重能力。用户选择自动写入群库。

**Decision**: 外部导入的新群在导入阶段自动创建 `tg_resources` 记录。

**Consequences**: 群资产体系保持统一；导入阶段需要处理链接规范化、重复链接去重和最小资源记录创建。

**Context**: 某些群可能因为账号已持有、账号不可用或风控冷却，无法达到目标 N 个账号覆盖。用户选择尽力完成。

**Decision**: 候选账号不足时尽力加群，并将群标记为未达标/部分完成，整体任务继续。

**Consequences**: 批量任务更稳健，不会被单个群阻塞；进度展示需要区分 `success`、`partial`、`failed` 等群级结果。

## Out of Scope

- 不实现智能推荐群，群来源仅为用户导入或从现有群库选择。
- 不实现加群后的自动发言、养号互动或群内活跃行为。
- 不实现批量退群。
- 不重写现有群验证链条，只做复用和必要接入。
- 不新增独立的账号健康度评分系统，先复用现有账号状态、风险策略和错误分类。

## Technical Notes

- `backend/app/group_verification_runtime.py` 已有完整验证链条，支持自动处理和人工兜底。
- `backend/app/bulk_invite_runtime.py` 是最接近的批量任务参考，包含并发账号调度、冷却和错误状态处理。
- `backend/app/task_runtime.py` 是任务类型启动/停止路由入口。
- `backend/app/send_error_analyzer.py` 包含 FloodWait、PEER_FLOOD 等错误分类逻辑。
- `backend/app/db.py` 已有 `tg_resources` 群库表。
- `backend/app/db.py` 已有 `account_joined_groups` 账号群资产表，字段包含 `account_id`、`tg_resource_id`、`tg_chat_id`、`link`、`status`。
- `backend/app/db.py` 已有 `_record_account_joined_group()`，可在单次成功加群后立即记录资产。
- `frontend/src/bulk-invite-task-dialog.tsx` 可作为批量任务创建/导入/进度UI参考。

## Open Questions

- 当前已确认需求是否足够进入实现阶段？

## Definition of Done

- Backend 数据表、API、runtime、TaskRuntimeManager 路由完成。
- Frontend 创建/编辑任务、群导入/群库选择、进度展示完成。
- 自动验证和人工验证链条可用于批量加群任务。
- 关键状态机、错误分类、去重分配逻辑有测试或可复现验证。
- `implement.jsonl` 和 `check.jsonl` 已注入相关 spec/research 上下文。
