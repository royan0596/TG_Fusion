import type { GroupMessageRecord } from "./group-message-task-dialog";

export type FollowUpKind = "reconciling" | "retry" | "retrying" | "ended" | "recovered" | "done" |
  "active" | "next" | "paused" | "history" | "waiting";
export type FollowUp = {
  kind: FollowUpKind;
  label: string;
  note: string;
  detail: string;
  latest: boolean;
};

type Run = {
  id?: number;
  status?: string;
  targets?: { group_link: string; status?: string; next_send_at?: string | null;
    blocked_reason_code?: string; blocked_reason?: string; candidate_account_ids?: number[] }[];
  asset_group_message_config?: { current_period?: number; execution_mode?: string };
};

// SQLite stores UTC without a zone. Keep explicit offsets on imported timestamps.
export function localRecordTime(raw?: string | null): string {
  if (!raw) return "";
  const utc = /^\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:\.\d+)?$/.test(raw);
  const date = new Date(utc ? raw.replace(" ", "T") + "Z" : raw);
  if (Number.isNaN(date.valueOf())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate()) + " " +
    pad(date.getHours()) + ":" + pad(date.getMinutes()) + ":" + pad(date.getSeconds());
}

export function preparationRetries(row: GroupMessageRecord) {
  return Array.isArray(row.network_trace) ? row.network_trace.filter(e => e?.phase === "preflight_retry").length : 0;
}

function hasPhotoTextFallback(row: GroupMessageRecord) {
  return Array.isArray(row.network_trace) && row.network_trace.some(event => event?.phase === "photo_text_fallback");
}

function result(row: GroupMessageRecord) {
  if (row.delivery_status === "deleted") return "failed";
  if (["sent", "success"].includes(row.status)) return "sent";
  if (["skipped", "skip"].includes(row.status)) return "skipped";
  if (["failed", "fail", "error"].includes(row.status)) return "failed";
  return "active";
}

// Compute against the full response before filtering or pagination. A historical attempt
// never adds a second queued group, even when another account handled its follow-up.
export function recordFollowUps(records: GroupMessageRecord[], run: Run | null | undefined, roundEnded: boolean) {
  const output = new Map<number, FollowUp>();
  const targets = new Map((run?.targets ?? []).map(t => [t.group_link, t]));
  const period = run?.asset_group_message_config?.current_period ?? 0;
  const onePass = run?.asset_group_message_config?.execution_mode === "one_pass";
  const groups = new Map<string, GroupMessageRecord[]>();
  const put = (r: GroupMessageRecord, kind: FollowUpKind, label: string, note = "", detail = "", latest = true) => {
    const description = detail || [label, note].filter(Boolean).join(" · ");
    const prefix = (!latest || kind === "next") && hasPhotoTextFallback(r) ? "禁图改发文字 · " : "";
    output.set(r.id, {kind, label, note, detail: prefix + description, latest});
  };
  for (const row of records) {
    const key = row.group_link;
    if (!run?.targets) {
      put(row, "waiting", "等待同步", "", "等待任务状态与目标群列表", false);
      continue;
    }
    if (!key || (row.task_id != null && run?.id != null && row.task_id !== run.id) ||
        (row.round_index ?? 0) !== period || !targets.has(key)) {
      const note = (row.round_index ?? 0) !== period ? "其他轮次" : "非本轮目标";
      put(row, "history", "历史记录", note, "此记录不参与本轮调度", false);
      continue;
    }
    const items = groups.get(key) ?? [];
    items.push(row);
    groups.set(key, items);
  }
  for (const [key, items] of groups) {
    items.sort((a,b) => b.id - a.id);
    const row = items[0];
    const target = targets.get(key)!;
    const state = result(row);
    const end = roundEnded || target.status === "completed" || target.status === "blocked" ||
      ["completed", "partial", "failed", "stopped", "cancelled"].includes(run?.status ?? "");
    const checks = row.delivery_checks;
    const confirmation = checks?.[checks.length - 1]?.status || row.delivery_status;
    const confirmed = state === "sent" && ["confirmed", "exists"].includes(confirmation ?? "");
    const ambiguous = row.delivery_status === "uncertain";
    const retries = preparationRetries(row);
    const earlierFailure = items.slice(1).some(i => ["failed","skipped"].includes(result(i)));
    const nextTime = localRecordTime(target.next_send_at);
    const timing = nextTime ? "最早 " + nextTime.slice(11) : "";
    const when = nextTime ? "最早调度时间 " + nextTime + "（本地），实际执行取决于账号和批次安排" : "";
    const queued = ["cooling", "pending"].includes(target.status ?? "");
    const stopped = run?.status === "stopped";
    const explicitlyRejected = /\b(?:CHAT_RESTRICTED|ChatRestrictedError)\b|the chat is restricted and cannot be used in that request/i.test(row.error_message || row.reason || "");
    const terminalResult = state === "sent" ? (confirmed ? "已确认" : "待核实") :
      row.delivery_status === "deleted" ? "已删除" : state === "skipped" ? "已跳过" : "失败";
    const retriesText = retries ? "发送前重试 " + retries + " 次" : "";
    const phase = row.delivery_status;
    // A denied photo gets one text-only attempt on this same record, not a new retry.
    const textFallback = hasPhotoTextFallback(row);
    // A submitted message can still be under read-only verification when another
    // group reaches the quota. Keep this check ahead of terminal/fallback labels.
    const reconciling = run?.status === "running" && target.status === "running" &&
      ((row.status === "failed" && ambiguous) || (row.status === "sending" && phase === "unconfirmed")) &&
      String(row.tg_message_id || "").trim() && Array.isArray(row.network_trace) &&
      row.network_trace.some(event => event?.phase === "delivery_reconcile");
    if (reconciling) {
      put(row, "reconciling", "自动核实中", "只读原消息", "正在检查原消息的正文，不会再次发送");
    } else if (textFallback && state === "active" && !end && run?.status === "running") {
      put(row, "active", "改发文字中", "群内禁止图片");
    } else if (textFallback && state !== "sent") {
      put(row, "ended", "不再重试", "禁图改发文字", ["禁图改发文字", row.error_message, "不再重试"].filter(Boolean).join(" · "));
    } else if (textFallback && (end || !queued || onePass)) {
      const pendingCheck = !confirmed && !end && !ambiguous && confirmation !== "unavailable";
      put(row, pendingCheck ? "active" : "done", pendingCheck ? "确认中" : confirmed ? "已完成" : "待核实", "禁图改发文字");
    } else if (phase === "edit_failed" || phase === "edit_interrupted") {
      put(row, "ended", "不再重试", phase === "edit_failed" ? "编辑失败" : "编辑中断", row.error_message);
    } else if (phase === "greeting_wait" || phase === "greeting_editing") {
      const editTime = localRecordTime(row.scheduled_at);
      if (end || run?.status !== "running") put(row, "ended", "不再重试", "请核实原消息");
      else if (phase === "greeting_editing") put(row, "active", "正在替换正文");
      else put(row, "active", "等待替换正文", editTime ? "预计 " + editTime.slice(11) : "问候语已发送",
        editTime ? "问候语已发送，预计 " + editTime + "（本地）开始编辑原消息" : "问候语已发送，等待编辑原消息");
    } else if (state === "sent" && end) {
      if (confirmed && (earlierFailure || retries > 0)) put(row, "recovered", "重试成功", retriesText || "已确认");
      else put(row, "done", "已完成", !confirmed ? "待核实" : "", "本轮已结束，不再自动重发");
    } else if (end || (state !== "sent" && (ambiguous || explicitlyRejected || row.delivery_status === "deleted" ||
               (onePass && state !== "active" && !queued && target.status !== "running") ||
               (state !== "active" && row.delivery_status === "not_sent" && !queued && target.status !== "running")))) {
      const noCandidate = target.status === "blocked" &&
        (["ALL_ACCOUNTS_BLOCKED", "NO_CANDIDATE_ACCOUNT"].includes(target.blocked_reason_code || "") ||
          (Array.isArray(target.candidate_account_ids) && target.candidate_account_ids.length === 0));
      const reason = ambiguous ? "请核实送达" : noCandidate ? "无可用候选账号" : stopped ? "任务已停止" : retriesText;
      const detail = ambiguous ? "结果不明，请核对群内消息，避免重复发送" :
        noCandidate ? "该群候选账号均不可发送；请补充已入群且有发言权限的账号后重新加载" :
        "本轮不再自动重试" + (reason ? " · " + reason : "");
      put(row, "ended", "不再重试", reason, detail);
    } else if (run?.status === "paused") {
      put(row, "paused", "已暂停", "等待恢复");
    } else if (run?.status !== "running") {
      put(row, "waiting", "未运行");
    } else if (state === "sent") {
      if (queued && !onePass) put(row, "next", "等待下次", timing, when || "按发送计划等待下一次发送");
      else put(row, "active", confirmed ? "已确认" : "确认中");
    } else if (state === "active" && row.status === "sending") {
      if (retries || earlierFailure) put(row, "retrying", "重试中", retriesText || "正在处理");
      else put(row, "active", "执行中");
    } else if (!onePass && queued && (state !== "active" || Boolean(row.error_message))) {
      put(row, "retry", "待重试", timing || (target.status === "cooling" ? "冷却中" : "等待调度"), when);
    } else if (target.status === "running" && state !== "active") {
      put(row, "waiting", "处理中", "等待调度结果");
    } else {
      put(row, "waiting", "等待调度");
    }

    const follow = output.get(row.id)!;
    for (const [offset, old] of items.entries()) {
      if (!offset) continue;
      const wasFailure = ["failed", "skipped"].includes(result(old));
      const detail = "同群后续有 " + offset + " 条记录，最新记录 #" + row.id +
        " · " + terminalResult + " · " + follow.detail;
      if (!wasFailure) put(old, "history", "历史记录", "已有后续", detail, false);
      else if (confirmed && end) put(old, "recovered", "重试成功", "后续已确认", detail, false);
      else if (follow.kind === "ended" || follow.kind === "done")
        put(old, "ended", "不再重试", "后续" + terminalResult, detail, false);
      else put(old, "history", "已有后续", follow.label, detail, false);
    }
  }
  return output;
}

