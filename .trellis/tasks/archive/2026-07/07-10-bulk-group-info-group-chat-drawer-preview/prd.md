# Bulk Group Info Group Chat Drawer Preview

## Goal

When configuring a batch group message task, users should be able to click a loaded target group and quickly inspect recent group chat content in a right-side drawer. This helps decide per-group sending strategy and message copy before saving or starting the task.

## What I already know

* The user wants the group list shown after selecting account groups and loading group resources to support simple chat-content viewing.
* The preferred UI direction is a drawer sliding in from the right.
* The target list is implemented in `frontend/src/asset-group-message-task-dialog.tsx` as the preview table under the batch group message task dialog.
* Existing drawer usage is available in `frontend/src/bulk-join-groups-task-dialog.tsx` using Fluent UI `OverlayDrawer`, `DrawerHeader`, `DrawerBody`, and `DrawerFooter`.
* The preview target rows include `group_link`, display name/link, candidate account IDs, availability, and `tg_chat_id`.
* Backend already has Telegram message iteration in `/api/tg-resources/analyze-profile`, but that endpoint requires AI analysis and at least 10 valid messages, so it is not suitable as a lightweight chat preview by itself.
* Existing `/api/tasks/conversations/*` endpoints are for DM/manual verification conversations, not group chat previews.

## Assumptions (temporary)

* MVP should fetch recent group messages on demand from Telegram using one of the candidate accounts that can access the target group.
* The drawer is read-only; sending messages or editing strategy per group from the drawer is out of scope unless requested.
* If no candidate account can load messages, the drawer should show a clear error/empty state instead of blocking the whole task dialog.

## Open Questions

* Final confirmation before implementation.

## Requirements (evolving)

* Add a click affordance to each loaded target group row to open a right-side drawer.
* Fetch recent messages live when the drawer opens, automatically choosing the first usable candidate account for the target group.
* If no candidate account is currently connected, the preview request should automatically try to bring a candidate account online before reading messages.
* Provide a refresh action in the drawer to re-fetch the selected group's recent messages.
* Drawer shows group identity, link, selected/candidate account context, connection stage, message-reading stage, loading state, empty state, and error state.
* Drawer shows recent group chat messages in a compact read-only list suitable for judging tone/topics/activity.
* Message preview should visually read like a chat interface: real sender avatars when available, deterministic sender avatar fallback, sender/timestamp row, bubble-style message body, and visible outgoing/current-account differentiation when available.
* MVP shows raw recent messages only; no AI summary, strategy suggestion, or persistent per-group strategy editing.
* Preview must not change target selection unexpectedly when clicking a group row or preview button.

## Acceptance Criteria (evolving)

* [ ] After loading target groups, clicking a group opens a right-side drawer without closing the task dialog.
* [ ] The drawer displays the clicked group's name/link and recent chat messages when available.
* [ ] The drawer can refresh the selected group's chat preview without reloading the target list.
* [ ] If the candidate account is offline, opening or refreshing the drawer visibly shows automatic account connection before message reading.
* [ ] Loading, empty, and backend error states are visible and localized consistently with the existing Chinese UI copy.
* [ ] Checkbox selection in the target table still works independently from opening preview.
* [ ] The feature works for paginated target lists.

## Decision (ADR-lite)

**Context**: Users need current group chat content to judge sending strategy, and the database does not currently keep a full reusable group chat text snapshot for target resources.

**Decision**: Use live on-demand preview for the MVP. When a user opens the drawer, the backend should use one available candidate account to fetch recent messages for that target group. The drawer should also provide a refresh action.

**Consequences**: Chat preview is current and useful for strategy decisions. The trade-off is that preview depends on Telegram client availability and group access, so the UI needs explicit loading/error/empty states and should not block the main task dialog.

## Definition of Done (team quality bar)

* Tests added/updated where practical for backend parsing/error behavior.
* Lint/type-check/build command run where feasible.
* Docs/notes updated if behavior or API surface changes meaningfully.
* Rollout/rollback considered if Telegram live fetch adds runtime risk.

## Out of Scope (explicit)

* Editing or saving per-group custom strategy in this task.
* Sending messages from the preview drawer.
* AI summary or AI strategy generation from the drawer.
* Replacing the existing group profile analysis flow.

## Technical Notes

* Frontend target list: `frontend/src/asset-group-message-task-dialog.tsx` lines around 657-733.
* Existing drawer pattern: `frontend/src/bulk-join-groups-task-dialog.tsx` lines around 486-565.
* Existing AI group preview call in App: `frontend/src/App.tsx` around `previewGroupMessageAi`.
* Existing backend group message iteration for profile analysis: `backend/app/api.py` around `/tg-resources/analyze-profile`.
* Data schema has no dedicated persisted group chat preview table; `conversation_messages` is scoped to conversation IDs, and `processed_group_messages` stores IDs/actions rather than text.
