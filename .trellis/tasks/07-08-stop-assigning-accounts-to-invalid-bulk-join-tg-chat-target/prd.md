# Stop Assigning Accounts to Invalid Bulk Join tg://chat Target

## Goal

When bulk join encounters a target-level Telegram resolution error such as `Cannot find any entity corresponding to "tg://chat/3579410128"`, classify it as an invalid/not-found group target and stop assigning more accounts to the same target.

## What I Already Know

* User reported repeated logs: `批量加群失败：账号 246 加入 tg://chat/3579410128 失败：Cannot find any entity corresponding to "tg://chat/3579410128"`.
* User also reported `批量加群失败：账号 266 加入 https://t.me/example1 失败：Nobody is using this username, or the username is unacceptable... (caused by ResolveUsernameRequest)`.
* This is a target/group resolution problem, not an account-specific problem.
* `backend/app/bulk_join_groups_runtime.py:_target_error_code()` currently maps `USERNAME_INVALID`, `INVITE_HASH_INVALID`, `USERNAME_NOT_OCCUPIED`, `CHANNEL_PRIVATE`, `INVITE_HASH_EXPIRED`, and `No user has ... as username` to target-level terminal codes.
* `_target_error_code()` does not currently map `Cannot find any entity corresponding to ...`, so the error falls through to a generic exception type.
* `backend/app/db.py:claim_next_bulk_join_target()` already excludes `partial` targets whose `error_code` is `INVALID_GROUP_LINK` or `GROUP_NOT_FOUND`.
* `backend/app/db.py:update_bulk_join_attempt_result()` already marks failed target-terminal errors as `failed` or `partial` based on existing success count.
* `backend/app/send_error_analyzer.py` already classifies `CANNOT FIND ANY ENTITY` as group invalid link for group-message sends.
* Existing backend spec `.trellis/spec/backend/bulk-join-groups-runtime.md` states terminal target errors like invalid group links or missing groups must not continue being claimed by later accounts.

## Requirements

* Classify `Cannot find any entity corresponding to ...` during bulk join as a target-level terminal error.
* Classify `Nobody is using this username, or the username is unacceptable...` during bulk join as a target-level terminal error.
* Mark the target as `failed` if it has no successful coverage, or `partial` if it already has some successful coverage.
* Ensure later accounts do not claim the same invalid/not-found target after this failure.
* Keep account state handling unchanged for true account-level errors such as `USER_CHANNELS_TOO_MUCH`, floodwait, or disconnects.
* Keep success cases such as already joined and requested-join-pending unchanged.
* Improve test coverage for this error classification and target claim exclusion.

## Acceptance Criteria

* [ ] `_target_error_code()` maps `Cannot find any entity corresponding to "tg://chat/..."` to `INVALID_GROUP_LINK` or `GROUP_NOT_FOUND` consistently with existing target-terminal handling.
* [ ] `_target_error_code()` maps `Nobody is using this username, or the username is unacceptable...` to `INVALID_GROUP_LINK` or `GROUP_NOT_FOUND` consistently with existing target-terminal handling.
* [ ] A failed attempt with this error updates the target into a terminal target state and records a readable error message.
* [ ] `claim_next_bulk_join_target()` does not return that target for another account after the target-terminal failure.
* [ ] Existing non-terminal account errors still allow replacement accounts where appropriate.
* [ ] Targeted backend tests pass.

## Definition of Done

* Tests added/updated for the new error classification and claim behavior.
* Relevant backend tests pass.
* Spec updated if implementation reveals a new executable contract.

## Technical Approach

Minimal approach: update `bulk_join_groups_runtime._target_error_code()` to include the `Cannot find any entity corresponding to ...` text as a target-terminal invalid/not-found group code. Existing DB target status and claim exclusion logic should then stop reassignment automatically.

## Decision (ADR-lite)

**Context**: The same invalid `tg://chat/...` target keeps being retried by different accounts, creating noisy logs and wasting account capacity.

**Decision**: Treat Telegram entity-resolution failures for the target as target-terminal errors rather than account failures.

**Consequences**: Invalid target groups are stopped early. If Telegram temporarily fails entity resolution with the same text, the target may require user correction/retry rather than automatic repeated account assignment, which is preferable to burning many accounts.

## Out of Scope

* Rewriting target import/normalization for all `tg://chat/...` links.
* Adding a user-facing repair workflow for invalid targets.
* Changing account-level floodwait, disconnect, or join-limit handling.

## Technical Notes

* Likely files: `backend/app/bulk_join_groups_runtime.py`, `backend/app/db.py`, backend tests around bulk join runtime/DB helpers.
* Existing spec: `.trellis/spec/backend/bulk-join-groups-runtime.md`.
* Existing related classifier: `backend/app/send_error_analyzer.py:analyze_send_error()`.

## Open Questions

* None for MVP.
