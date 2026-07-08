# Fix Bulk Join Non-Retryable Group Failures

## Goal

Prevent bulk-join reset and dispatch flows from retrying target groups that failed because the group/link itself is not joinable. Reset should recover account/runtime failures without clearing group-level terminal failures.

## Requirements

* Classify group/link failures that make a target non-retryable as target-level terminal errors.
* Once a target is marked with a non-retryable group error, later account dispatch must not claim that target again.
* Resetting bulk-join unfinished runtime state must preserve non-retryable target failures and their failure records.
* Resetting should still preserve successful coverage and clear retryable unfinished state so repaired accounts/proxies can continue.
* UI feedback/copy should not imply that all failed group targets are reset if non-retryable group failures are retained.

## Acceptance Criteria

* [ ] `INVALID_GROUP_LINK` and `GROUP_NOT_FOUND` target failures remain failed/partial after reset and keep their error fields.
* [ ] Non-success attempts for non-retryable target failures are not deleted by reset.
* [ ] Retryable failed/partial/running targets still reset to pending or success based on coverage count.
* [ ] Dispatch continues to skip any target marked with a non-retryable group error.
* [ ] Targeted backend tests cover reset preservation and retryable reset behavior.

## Definition of Done

* Tests added/updated for reset and dispatch behavior.
* Targeted backend tests pass.
* Frontend copy is updated if reset summary behavior changes.
* No unrelated user worktree changes are reverted.

## Technical Approach

Use a shared backend constant for non-retryable bulk-join target error codes and apply it consistently to target claim/reset behavior. Keep the change minimal: preserve existing success records, preserve terminal target failure attempts, and only reset retryable targets/attempts/account runtime state.

## Decision (ADR-lite)

**Context**: Bulk join already detects invalid/missing group links, but reset currently clears failed/partial target rows and deletes non-success attempts indiscriminately.

**Decision**: Treat non-retryable group/link failures as target terminal state that survives reset and is excluded from dispatch.

**Consequences**: Users can safely reset account/runtime failures without spending more accounts on known-bad groups. If a bad group link is later corrected, it should be edited/reimported rather than revived by runtime reset.

## Out of Scope

* Building a separate UI for manually reviving non-retryable target groups.
* Reclassifying every Telegram error category beyond the existing group/link terminal errors.
* Changing bulk invite behavior.

## Technical Notes

* `backend/app/bulk_join_groups_runtime.py` maps invalid/missing groups to `INVALID_GROUP_LINK` and `GROUP_NOT_FOUND`.
* `backend/app/db.py` contains `claim_next_bulk_join_target`, `update_bulk_join_attempt_result`, and `reset_bulk_join_groups_runtime`.
* Current reset updates all `running/failed/partial` targets and deletes all non-success attempts, including group-level terminal failures.
* `frontend/src/bulk-join-groups-task-dialog.tsx` reset confirmation copy currently says failed/partial targets are cleared.
