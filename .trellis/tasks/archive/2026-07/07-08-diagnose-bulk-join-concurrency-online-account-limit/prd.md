# Reset Unsuccessful Bulk Join Runtime Accounts

## Goal

Explain why a bulk join task configured with `max_concurrent_accounts = 20` exhausted its usable accounts, and add an operator-facing way to reset unsuccessful account/target runtime state so the task can retry after proxy/account issues are fixed.

## What I Already Know

* User reports a running bulk join task with account concurrency limit set to 20, but only 7 accounts are online/usable.
* Bulk join runtime uses `max_concurrent_accounts` as an upper bound for active account workers, not as a guarantee to keep exactly that many accounts online.
* Runtime pulls workers from `bulk_join_group_account_states` where `status = 'pending'`.
* Each worker must pass `_ensure_account_runtime_ready()` and have a connected Telethon client before it can keep processing join targets.
* In local `backend/data/db.sqlite3`, task `26` has `max_concurrent_accounts = 20`, account pool size 259, and final state counts: `completed=2`, `cooldown=5`, `error=252`.
* Event log for task `26` contains `bulk_join_no_available_accounts`, meaning unfinished targets remained but no pending accounts were available.
* Many account errors are readiness/connectivity failures, including Telegram connection timeout, proxy logs, and local proxy port bind conflicts.
* Screenshot shows target-level failures with `0/5` and `没有可用候选账号完成该群覆盖`.
* That text is written by `finalize_unmet_bulk_join_targets()` when a target has `success_count = 0`, `success_count < target_count`, and the task has no available candidate accounts left.
* User wants a reset flow for unsuccessful accounts plus runtime reset so those accounts can be attempted again.
* Backend already exposes `POST /api/tasks/bulk-join-groups/{task_id}/reset-runtime`, but the frontend bulk join task dialog does not currently expose a visible reset action.
* Existing reset behavior preserves successful attempts, deletes non-success attempts, restores unfinished targets to `pending`, and restores all task account states to `pending`.

## Requirements

* Explain whether `max_concurrent_accounts` is a cap or a target count.
* Identify the concrete reason only 7 accounts remained usable for the observed task.
* Explain the target-level `没有可用候选账号完成该群覆盖` message and how it relates to account-state exhaustion.
* Provide a visible bulk join dialog action to reset unsuccessful runtime state for the current task.
* Reset must preserve successful joins/coverage and only clear non-success runtime attempts plus account states so retry can proceed.
* Reset should be disabled or guarded while the task is running to avoid racing active workers.
* After reset, refresh progress in the dialog so `failed/partial` target rows reflect retryable `pending` state.
* Preserve existing dynamic worker-pool invariant: active workers must not exceed `max_concurrent_accounts` and should refill from pending accounts as workers finish.
* Keep the fix minimal and focused on making the existing reset capability usable and understandable.

## Acceptance Criteria

* [ ] Diagnosis identifies the relevant task/account-state evidence.
* [ ] User can distinguish scheduler behavior from account/proxy readiness failures.
* [ ] Existing bulk join reset endpoint can be triggered from the UI for an existing non-running task.
* [ ] Reset action preserves successful coverage while making failed/partial target rows retryable.
* [ ] User receives clear success/failure feedback after reset.
* [ ] Existing bulk join runtime tests still pass.

## Definition of Done

* Diagnosis shared with actionable next steps.
* Existing reset capability exposed or adjusted with minimal backend/frontend code.
* No unrelated worktree changes touched.

## Technical Approach

Use the existing `reset_bulk_join_groups_runtime()` API as the core behavior. Add a small frontend action in the bulk join task dialog for existing stopped/completed/error bulk join tasks, with confirmation copy explaining that successful joins are preserved and unsuccessful accounts/targets are reset for retry.

## Out of Scope

* Reworking the bulk join scheduling model.
* Changing account/proxy assignment policy unless specifically required.
* Automatically forcing offline/error accounts back into the task without explicit user reset action.

## Technical Notes

* Runtime file: `backend/app/bulk_join_groups_runtime.py`.
* DB helpers: `backend/app/db.py` around `fetch_pending_bulk_join_account_ids`, `_ensure_account_runtime_ready`, and bulk join task create/update helpers.
* Spec: `.trellis/spec/backend/bulk-join-groups-runtime.md`.
* Evidence query from local DB: task `26` had account states `completed=2`, `cooldown=5`, `error=252`, with `max_concurrent_accounts=20`.
