# Codebase Findings

## Relevant Frontend Files

* `frontend/src/asset-group-message-task-dialog.tsx` owns the batch group message task dialog and target preview table. The target preview section renders after `加载目标群组` and currently uses row labels with checkboxes for target selection.
* `PreviewTarget` already contains `group_link`, `display_link`, `group_name`, `tg_chat_id`, `candidate_account_ids`, `member_count`, and availability fields. These are enough to request a live preview without adding target persistence.
* Existing target pagination is client-side through `paginatedTargets`, `targetPage`, and `TARGET_PAGE_SIZE`. The chat preview affordance must work against paginated rows without changing selection state.
* `frontend/src/bulk-join-groups-task-dialog.tsx` has an existing Fluent drawer pattern using `OverlayDrawer`, `DrawerHeader`, `DrawerHeaderTitle`, `DrawerBody`, and `DrawerFooter`.
* Frontend component spec now prefers Fluent Drawer components and notes dialog-owned drawers should generally use `InlineDrawer` when the drawer must belong inside a dialog surface. For this task, preserve the user's right-side drawer expectation while keeping focus/close behavior sane.

## Relevant Backend Files

* `backend/app/api.py` has `/tg-resources/analyze-profile`, which already resolves a Telegram client by `account_id`, gets a group entity, and iterates recent messages. That logic is close to the needed live preview, but it is tied to AI analysis and a minimum valid-message count, so it should not be reused directly as the preview endpoint.
* `backend/app/db.py` imports/exports `TELEGRAM_CLIENTS`, used by API code to find connected Telethon clients. The live preview endpoint can follow that pattern.
* Existing `/api/tasks/conversations/*` endpoints and `conversation_messages` table are scoped to DM/manual verification conversations, not group chat preview. Do not overload those endpoints or tables for this feature.
* `processed_group_messages` and `forwarded_group_messages` store message IDs/actions/status for task runtime behavior, not enough message text for a drawer preview.

## Implementation Notes

* Add a lightweight API endpoint that accepts `group_link`, optional `candidate_account_ids`, and a bounded `limit`. It should choose the first connected candidate account that can resolve/read the group and return raw recent messages plus the account used.
* When a candidate account is not already connected, reuse the existing backend `connect_account(account_id)` primitive instead of adding a separate connection path. The preview endpoint returns `stage` / `stages` metadata so the drawer can show account connection, message reading, success, and failure phases.
* Return structured `ok`, `items`, `total`, and `message` fields so the frontend can show loading, empty, and error states without throwing unformatted objects.
* Do not update `tg_resources.availability` from this read-only preview. Account-level read failures should be reported to the drawer only, not persisted globally.
* Keep message payload compact: id, text, sender/display name if cheaply available, date/time, outgoing/media flags where available. Avoid downloading media.
* Frontend should stop event propagation from preview controls so checkbox selection remains independent.
* Chat preview avatars now support best-effort real Telegram sender profile photos. The backend deduplicates by sender, caps downloads, applies short timeouts and size limits, and omits `avatar_url` for missing/unavailable/anonymous senders. The frontend keeps deterministic initials/color placeholders as the required fallback.
* Keep MVP raw-message only. No AI summary, strategy generation, sending, or per-group strategy persistence.

## Verification Suggestions

* Run frontend typecheck/build if available.
* Run backend tests or targeted tests if adding helper functions with deterministic behavior.
* Manually verify a loaded target row can be selected via checkbox and previewed via the new affordance without cross-interference.
