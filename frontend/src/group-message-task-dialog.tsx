import { useEffect, useMemo, useRef, useState } from "react";
import {
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogSurface,
  DialogTitle,
  Input,
  Radio,
  RadioGroup,
  Tab,
  TabList,
  Tooltip,
} from "@fluentui/react-components";
import { Toolbar, ToolbarButton } from "@fluentui/react-toolbar";
import { type AppLanguage, useI18n } from "./i18n";

type Translate = (key: string, params?: Record<string, string | number>) => string;

type GroupMessageLogRowLike = {
  event_type: string;
  message?: string;
  details?: string;
};

const SEND_ERROR_REASON_KEYS: Array<[RegExp, string]> = [
  [/^目标群未分配账号$/, "groupMessageReasons.unassignedAccount"],
  [/^同任务内该群已发送，按去重策略跳过$/, "groupMessageReasons.dedupeSkipped"],
  [/^AI 未生成可发送内容$/, "groupMessageReasons.aiEmpty"],
  [/^消息内容为空$/, "groupMessageReasons.emptyMessage"],
  [/^账号不可用$/, "groupMessageReasons.accountUnavailable"],
  [/^账号连接失败$/, "groupMessageReasons.accountConnectFailed"],
  [/^客户端不可用$/, "groupMessageReasons.clientUnavailable"],
  [/^风控阻止$/, "groupMessageReasons.riskBlocked"],
  [/^加群风控阻止$/, "groupMessageReasons.joinRiskBlocked"],
  [/^当前账号在该群被禁言$/, "groupMessageReasons.accountMutedInGroup"],
  [/^该群当前不可发言$/, "groupMessageReasons.groupCannotSend"],
  [/^群验证需要人工处理$/, "groupMessageReasons.verificationManualRequired"],
  [/^等待人工完成验证$/, "groupMessageReasons.waitingManualVerification"],
  [/^配置为人工处理验证$/, "groupMessageReasons.configuredManualVerification"],
  [/^验证后仍不可发言$/, "groupMessageReasons.permissionBlockedAfterVerification"],
  [/^自动完成频道关注验证$/, "groupMessageReasons.channelFollowVerificationDone"],
  [/^加群申请已提交，等待管理员审批通过$/, "groupMessageReasons.pendingApproval"],
  [/^加群申请已提交，等待管理员审批通过后将自动重试$/, "groupMessageReasons.pendingApprovalRetry"],
  [/^该群禁止发言（已被禁言\/群默认禁言\/慢速模式限制），已自动跳过该群后续发送$/, "groupMessageReasons.groupForbiddenSkipped"],
  [/^该账号已被该群封禁，已自动标记不可用$/, "groupMessageReasons.accountBannedInGroup"],
  [/^群启用了慢速模式，发送过于频繁，已稍后重试$/, "groupMessageReasons.slowModeRetry"],
  [/^该群为付费群（需要 Telegram Stars 才能发言），已自动跳过$/, "groupMessageReasons.paidGroupSkipped"],
  [/^群链接错误或群已不存在（找不到对应用户名），请检查群链接$/, "groupMessageReasons.groupLinkNotFound"],
  [/^群链接格式错误（疑似带消息 ID），无法定位群组$/, "groupMessageReasons.invalidGroupLinkWithMessageId"],
  [/^群用户名无效或不存在，请检查群链接$/, "groupMessageReasons.invalidOrMissingUsername"],
  [/^该群是私密群且当前账号无权访问（可能被踢出或群已私有化）$/, "groupMessageReasons.privateGroupNoAccess"],
  [/^群邀请链接已失效或无效，请重新获取邀请链接$/, "groupMessageReasons.inviteLinkInvalid"],
  [/^账号被 Telegram 限制在超级群\/频道发言，需要降低发送频率或等待限制解除$/, "groupMessageReasons.accountRestrictedSupergroups"],
  [/^账号已被 Telegram 冻结\/封禁\/限制，已自动标记账号为冻结状态，停止派单$/, "groupMessageReasons.accountFrozen"],
  [/^账号触发 Telegram 反垃圾限制（PEER_FLOOD），需要降低发送频率$/, "groupMessageReasons.peerFlood"],
  [/^触发 Telegram 速率限制（FloodWait），按返回时间等待后将重试$/, "groupMessageReasons.floodWaitRetry"],
  [/^网络连接异常，将稍后重试$/, "groupMessageReasons.networkRetry"],
];

const EVENT_TEMPLATE_KEYS: Record<string, string> = {
  group_message_task_missing_resources: "logs.detailGroupMessageTaskMissingResources",
  group_message_task_started: "logs.detailGroupMessageTaskStarted",
  group_message_task_finished: "logs.detailGroupMessageTaskFinished",
  group_message_task_stopped: "logs.detailGroupMessageTaskStopped",
  group_message_task_runtime_error: "logs.detailGroupMessageTaskRuntimeError",
  group_message_task_scheduled_wait: "logs.detailGroupMessageTaskScheduledWait",
  group_message_ai_generate_failed: "logs.detailGroupMessageAiGenerateFailed",
  group_message_send_success: "logs.detailGroupMessageSendSuccess",
  group_message_send_permission_blocked: "logs.detailGroupMessageSendPermissionBlocked",
  group_message_resolve_group_failed: "logs.detailGroupMessageResolveGroupFailed",
  group_message_join_pending_approval: "logs.detailGroupMessageJoinPendingApproval",
  group_message_send_group_forbidden: "logs.detailGroupMessageSendFailure",
  group_message_send_group_paid: "logs.detailGroupMessageSendFailure",
  group_message_send_group_not_found: "logs.detailGroupMessageSendFailure",
  group_message_send_group_invalid_link: "logs.detailGroupMessageSendFailure",
  group_message_account_consecutive_failures: "logs.detailGroupMessageAccountConsecutiveFailures",
  group_message_record_retry: "logs.detailGroupMessageRecordRetry",
  group_message_failed_records_retry: "logs.detailGroupMessageFailedRecordsRetry",
  group_message_verification_blocked: "logs.detailGroupMessageVerificationBlocked",
};

export function localizeGroupMessageRecordReason(
  value: string,
  language: AppLanguage,
  t: Translate,
) {
  const text = value.trim();
  if (!text || language === "zh-CN") return value;
  return translateKnownGroupMessageReason(text, t);
}

export function localizeGroupMessageLogMessage(
  row: GroupMessageLogRowLike,
  language: AppLanguage,
  t: Translate,
) {
  if (language === "zh-CN" || !row.event_type.startsWith("group_message_")) {
    return row.message || row.details || "-";
  }
  const details = parseDetails(row.details);
  const templateKey = EVENT_TEMPLATE_KEYS[row.event_type];
  if (!templateKey) return row.message || row.details || "-";
  const reason = eventReason(row, details, t);
  const rendered = t(templateKey, {
    taskId: stringValue(details.task_id),
    recordId: stringValue(details.record_id),
    accountId: stringValue(details.account_id),
    groupLink: stringValue(details.group_link),
    groupCount: stringValue(details.group_count),
    accountCount: stringValue(details.account_count),
    status: translateStatus(stringValue(details.status), t),
    scheduledAt: stringValue(details.scheduled_at),
    delaySeconds: stringValue(details.delay_seconds),
    threshold: stringValue(details.threshold),
    updated: stringValue(details.updated),
    category: translateErrorCategory(stringValue(details.error_category), t),
    availability: translateAvailability(stringValue(details.marked_availability || details.marked_group_unavailable), t),
    verificationStatus: translateVerificationStatus(stringValue(details.verification_status), t),
    conversationId: stringValue(details.conversation_id),
    reason,
    messageText: trimForDisplay(stringValue(details.message_text), 120),
  });
  return appendRawError(rendered, details, t);
}

function eventReason(row: GroupMessageLogRowLike, details: Record<string, unknown>, t: Translate) {
  const permission = details.permission;
  if (permission && typeof permission === "object" && "reason" in permission) {
    return translateKnownGroupMessageReason(String(permission.reason || ""), t);
  }
  const businessReason = stringValue(details.reason || details.error_message || details.message);
  if (businessReason !== "-") return translateKnownGroupMessageReason(businessReason, t);
  const category = stringValue(details.error_category);
  if (category !== "-") return translateErrorCategory(category, t);
  const raw = stringValue(details.error || details.raw_error);
  if (raw !== "-") return translateKnownGroupMessageReason(raw, t);
  if (row.event_type === "group_message_join_pending_approval") {
    return t("groupMessageReasons.pendingApprovalRetry");
  }
  return "-";
}

function translateKnownGroupMessageReason(value: string, t: Translate): string {
  const text = value.trim();
  if (!text) return text;
  const cannotSendMatch = text.match(/^群不可发言：(.+)（已自动跳过该群后续发送）$/);
  if (cannotSendMatch) {
    return t("groupMessageReasons.groupCannotSendWithReason", {
      reason: translateKnownGroupMessageReason(cannotSendMatch[1], t),
    });
  }
  const aiFailureMatch = text.match(/^AI 生成失败：(.+)$/);
  if (aiFailureMatch) return t("groupMessageReasons.aiGenerateFailed", { error: aiFailureMatch[1] });
  const unknownMatch = text.match(/^未识别错误：(.+)$/);
  if (unknownMatch) return t("groupMessageReasons.unknownError", { error: unknownMatch[1] });
  const floodWaitMatch = text.match(/^触发限流，需等待 (\d+) 秒$/);
  if (floodWaitMatch) return t("groupMessageReasons.rateLimitedSeconds", { seconds: floodWaitMatch[1] });
  const accountClientMatch = text.match(/^账号 (\d+) 客户端未连接$/);
  if (accountClientMatch) return t("groupMessageReasons.accountClientDisconnected", { accountId: accountClientMatch[1] });
  const accountDisconnectedMatch = text.match(/^账号 (\d+) 未连接$/);
  if (accountDisconnectedMatch) return t("groupMessageReasons.accountDisconnected", { accountId: accountDisconnectedMatch[1] });
  for (const [pattern, key] of SEND_ERROR_REASON_KEYS) {
    if (pattern.test(text)) return t(key);
  }
  return text;
}

function parseDetails(value: string | undefined) {
  if (!value?.trim()) return {};
  try {
    const parsed = JSON.parse(value) as unknown;
    return parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : {};
  } catch {
    return {};
  }
}

function appendRawError(text: string, details: Record<string, unknown>, t: Translate) {
  const raw = stringValue(details.raw_error || details.error);
  if (raw === "-" || text.includes(raw)) return text;
  return `${text} ${t("logs.rawErrorSuffix", { error: raw })}`;
}

function stringValue(value: unknown) {
  if (value === null || value === undefined || value === "") return "-";
  return String(value);
}

function trimForDisplay(value: string, maxLength: number) {
  if (value === "-" || value.length <= maxLength) return value;
  return `${value.slice(0, maxLength)}...`;
}

function translateStatus(status: string, t: Translate) {
  const map: Record<string, string> = {
    running: t("logs.statusRunning"),
    stopped: t("logs.statusStopped"),
    paused: t("logs.statusPaused"),
    exception: t("logs.statusException"),
  };
  return map[status] || status || "-";
}

function translateErrorCategory(category: string, t: Translate) {
  const map: Record<string, string> = {
    group_forbidden: t("logs.errorCategoryGroupForbidden"),
    group_paid: t("logs.errorCategoryGroupPaid"),
    group_not_found: t("logs.errorCategoryGroupNotFound"),
    group_invalid_link: t("logs.errorCategoryGroupInvalidLink"),
    pending_approval: t("logs.errorCategoryPendingApproval"),
    account_frozen: t("logs.errorCategoryAccountFrozen"),
    account_restricted: t("logs.errorCategoryAccountRestricted"),
    floodwait: t("logs.errorCategoryFloodWait"),
    network: t("logs.errorCategoryNetwork"),
    unknown: t("logs.errorCategoryUnknown"),
  };
  return map[category] || category || "-";
}

function translateAvailability(value: string, t: Translate) {
  const map: Record<string, string> = {
    muted: t("logs.availabilityMuted"),
    read_only: t("logs.availabilityReadOnly"),
    paid_only: t("logs.availabilityPaidOnly"),
    not_found: t("logs.availabilityNotFound"),
    invalid: t("logs.availabilityInvalid"),
  };
  return map[value] || value || "-";
}

function translateVerificationStatus(value: string, t: Translate) {
  const map: Record<string, string> = {
    manual_created: t("logs.verificationStatusManualCreated"),
    permission_blocked_after_verification: t("logs.verificationStatusPermissionBlocked"),
    auto_failed: t("logs.verificationStatusAutoFailed"),
  };
  return map[value] || value || "-";
}

type Account = {
  id: number;
  group_id: number | null;
  phone: string;
  display_name: string;
  group_name: string;
  status?: string;
};
type AccountGroup = { id: number; name: string };
type AttachmentKind = "file" | "image";
type TemplateMode = "rotation" | "ai";
type ScheduleMode = "immediate" | "scheduled" | "recurring";
type EndCondition = "never" | "until" | "rounds";
type FloodwaitStrategy = "respect" | "skip" | "pause_task";
type NotInGroupStrategy = "auto_join" | "skip" | "fail";
type AssignStrategy = "even" | "round_robin" | "random" | "manual";
type AccountOfflineStrategy = "pause_group" | "failover";
type AiKnowledgeBaseSource = "default" | "select" | "custom";
type AiFollowupSafetyMode = "strict" | "balanced" | "creative";
type DialogTab = "basic" | "groups" | "accounts" | "records";

type GroupRow = {
  id: number;
  link: string;
  group_name: string;
  member_count: number;
  group_status: string;
  sentCount: string;
  failCount: string;
  lastSentAt: string;
  assigned_account_id?: number;
};
type AccountRow = {
  id: number;
  phone: string;
  status: string;
  risk_status: string;
  sentCount: string;
  failCount: string;
  lastSentAt: string;
};
type AttachmentItem = { kind: AttachmentKind; name: string; url?: string };
type KnowledgeBase = { id: number; name: string; content: string; is_default: boolean | number };
export type GroupMessageRecord = {
  task_id?: number;
  round_index?: number;
  scheduled_at?: string;
  id: number;
  account_id?: number | null;
  tg_resource_id?: number | null;
  time?: string;
  account_phone?: string;
  group_name?: string;
  group_link?: string;
  message_text?: string;
  status: string;
  reason?: string;
  error_message?: string;
  tg_message_id?: string;
  network_switch_count?: number;
  network_trace?: Array<{ phase?: string }>;
  edit_timings?: { upload_percent?: number; upload_ms?: number; edit_ms?: number; total_ms?: number; stage?: string; error_type?: string; edit_started?: boolean };
  account_hold?: string;
  delivery_status?: string;
  delivery_checks?: Array<{
    check_index: number;
    status: string;
    message?: string;
    checked_at?: string;
  }>;
  manual_policies?: Array<{
    id: number;
    resource_id: number;
    account_id?: number | null;
    rule_key: string;
    params?: Record<string, unknown>;
    action: string;
    note?: string;
    expires_at?: string | null;
    enabled?: boolean;
  }>;
};
export type GroupMessageTaskPayload = {
  id?: number;
  name: string;
  category: "group_message";
  behavior_mode: "group_message";
  description: string;
  task_groups: Array<{
    group_link: string;
    group_name: string;
    member_count: number;
    account_ids: number[];
    assigned_account_id?: number | null;
    group_status?: string;
    sentCount?: string;
    failCount?: string;
    lastSentAt?: string;
  }>;
  group_links: string[];
  account_ids: number[];
  group_message_config: Record<string, unknown>;
  status: string;
};
type InitialTask = Omit<
  Partial<GroupMessageTaskPayload>,
  "category" | "behavior_mode"
> & {
  id?: number;
  category?: string;
  behavior_mode?: string;
  group_message_config?: Record<string, unknown>;
};

type Props = {
  open: boolean;
  apiBase: string;
  accounts: Account[];
  accountGroups: AccountGroup[];
  editingTask?: InitialTask | null;
  records?: GroupMessageRecord[];
  saving?: boolean;
  starting?: boolean;
  statusChanging?: boolean;
  onClose: () => void;
  onRefreshTaskGroupSnapshot?: (
    index: number,
    groupLink: string,
    accountIds: number[],
  ) => Promise<{
    group_name: string;
    member_count: number;
    group_status?: string;
  } | null>;
  onRetryFailedRecords?: (taskId: number) => Promise<void>;
  onRetryRecord?: (recordId: number) => Promise<void>;
  onPreviewAi?: (
    prompt: string,
    sampleGroups: Array<{ group_name: string; group_link: string }>,
  ) => Promise<string[]>;
  onSave: (
    draft: GroupMessageTaskPayload,
    nextStatus: "draft" | "running",
  ) => Promise<void>;
  onSetStatus?: (taskId: number, status: "running" | "stopped") => Promise<void>;
  knowledgeBases?: KnowledgeBase[];
};

function splitLines(text: string) {
  return text
    .split(/[\n,，]+/)
    .map((line) => line.trim())
    .filter(Boolean);
}
function normalizeGroupLink(value: string) {
  return value
    .trim()
    .toLowerCase()
    .replace(/^https?:\/\//i, "")
    .replace(/^(?:t\.me|telegram\.me)\//i, "")
    .replace(/^@/, "")
    .replace(/^\//, "")
    .replace(/\/$/, "");
}
function inferGroupName(groupLink: string, fallback: string) {
  const cleaned = normalizeGroupLink(groupLink);
  return cleaned || fallback;
}
function formatAccountStatus(status: string | undefined, t: (key: string, params?: Record<string, string | number>) => string) {
  const labels: Record<string, string> = {
    online: t("taskDialog.accountOnline"),
    offline: t("taskDialog.accountOffline"),
    validating: t("taskDialog.accountValidating"),
    connecting: t("accounts.statusConnecting"),
    disconnecting: t("groupMessageDialog.statusDisconnecting"),
    imported: t("groupMessageDialog.statusImported"),
    valid: t("groupMessageDialog.statusValid"),
    authorized: t("groupMessageDialog.statusAuthorized"),
    exception: t("taskDialog.accountException"),
    frozen: t("accounts.statusFrozen"),
    session_limited: t("groupMessageDialog.statusSessionLimited"),
    session_revoked: t("groupMessageDialog.statusSessionRevoked"),
    session_unauthorized: t("groupMessageDialog.statusSessionUnauthorized"),
    invalid: t("groupMessageDialog.statusInvalid"),
  };
  return labels[(status || "offline").trim()] || status || t("taskDialog.accountUnknown");
}
function formatRiskStatus(status: string | undefined, t: (key: string, params?: Record<string, string | number>) => string) {
  const labels: Record<string, string> = {
    available: t("groupMessageDialog.riskAvailable"),
    floodwait_30s: "FloodWait 30s",
    daily_exhausted: t("groupMessageDialog.riskDailyExhausted"),
    paused: t("groupMessageDialog.riskPaused"),
  };
  return labels[status || "available"] || status || t("groupMessageDialog.riskAvailable");
}
function formatGroupStatus(status: string | undefined, t: (key: string, params?: Record<string, string | number>) => string) {
  const labels: Record<string, string> = {
    joined: t("groupMessageDialog.groupJoined"),
    can_send: t("groupMessageDialog.groupCanSend"),
    read_only: t("groupMessageDialog.groupReadOnly"),
    not_joined: t("groupMessageDialog.groupNotJoined"),
    muted: t("groupMessageDialog.groupMuted"),
    not_found: t("groupMessageDialog.groupNotFound"),
    paid_only: t("groupMessageDialog.groupPaidOnly"),
    invalid: t("groupMessageDialog.groupInvalid"),
    pending_approval: t("groupMessageDialog.groupPendingApproval"),
    in_group: t("groupMessageDialog.groupJoined"),
    sent: t("groupMessageDialog.recordSuccess"),
    failed: t("groupMessageDialog.recordFailed"),
    skipped: t("groupMessageDialog.recordSkipped"),
    exception: t("taskDialog.accountException"),
  };
  return labels[status || "not_joined"] || status || t("taskDialog.accountUnknown");
}
function sortIdsByAccountOrder(accounts: Account[], ids: number[]) {
  const order = new Map(accounts.map((account, index) => [account.id, index]));
  return Array.from(new Set(ids.map(Number).filter((id) => Number.isInteger(id) && id > 0)))
    .sort(
      (left, right) =>
        (order.get(left) ?? Number.MAX_SAFE_INTEGER) -
        (order.get(right) ?? Number.MAX_SAFE_INTEGER),
    );
}

function RefreshMiniIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="16"
      viewBox="0 0 24 24"
      width="16"
    >
      <path
        d="M20 6v5h-5"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
      <path
        d="M4 18a8 8 0 0 0 13.7-5.7"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <path
        d="M4 6v5h5"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
      <path
        d="M20 18a8 8 0 0 0-13.7-5.7"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
    </svg>
  );
}
function TrashMiniIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="16"
      viewBox="0 0 24 24"
      width="16"
    >
      <path
        d="M8 7h8"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <path
        d="M10 7V5.8h4V7"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <path
        d="M6.8 7.4h10.4l-.9 10.1a1 1 0 0 1-1 .9H8.7a1 1 0 0 1-1-.9L6.8 7.4Z"
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
    </svg>
  );
}
function ChevronIcon({ expanded }: { expanded: boolean }) {
  return (
    <svg
      aria-hidden="true"
      className={`gmt-chevron ${expanded ? "gmt-chevron-expanded" : ""}`}
      fill="none"
      height="14"
      viewBox="0 0 24 24"
      width="14"
    >
      <path
        d="M9 6l6 6-6 6"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  );
}

export function GroupMessageTaskDialog({
  open,
  apiBase,
  accounts,
  accountGroups,
  editingTask = null,
  records = [],
  saving = false,
  starting = false,
  statusChanging = false,
  onClose,
  onRefreshTaskGroupSnapshot,
  onRetryFailedRecords,
  onRetryRecord,
  onPreviewAi,
  onSave,
  onSetStatus,
  knowledgeBases = [],
}: Props) {
  const { language, t } = useI18n();
  const [activeTab, setActiveTab] = useState<DialogTab>("basic");
  const [taskName, setTaskName] = useState("");
  const [scheduleMode, setScheduleMode] = useState<ScheduleMode>("immediate");
  const [scheduledAt, setScheduledAt] = useState("");
  const [recurringType, setRecurringType] = useState<"daily" | "weekly">(
    "daily",
  );
  const [recurringMinutes, setRecurringMinutes] = useState(60);
  const [activeWindowStart, setActiveWindowStart] = useState("09:00");
  const [activeWindowEnd, setActiveWindowEnd] = useState("22:00");
  const [endCondition, setEndCondition] = useState<EndCondition>("never");
  const [endUntil, setEndUntil] = useState("");
  const [endRounds, setEndRounds] = useState(1);
  const [expandVolume, setExpandVolume] = useState(false);
  const [messagesPerGroup, setMessagesPerGroup] = useState(1);
  const [maxConcurrentAccounts, setMaxConcurrentAccounts] = useState(3);
  const [intraGroupInterval, setIntraGroupInterval] = useState(60);
  const [dedupePerGroup, setDedupePerGroup] = useState(true);
  const [expandFailure, setExpandFailure] = useState(false);
  const [retryMax, setRetryMax] = useState(2);
  const [retryInterval, setRetryInterval] = useState(60);
  const [floodwaitStrategy, setFloodwaitStrategy] =
    useState<FloodwaitStrategy>("respect");
  const [notInGroupStrategy, setNotInGroupStrategy] =
    useState<NotInGroupStrategy>("auto_join");
  const [consecutiveFailThreshold, setConsecutiveFailThreshold] = useState(3);
  const [expandAssign, setExpandAssign] = useState(false);
  const [assignStrategy, setAssignStrategy] = useState<AssignStrategy>("even");
  const [allowMultiAccount, setAllowMultiAccount] = useState(false);
  const [offlineStrategy, setOfflineStrategy] =
    useState<AccountOfflineStrategy>("pause_group");
  const [templateMode, setTemplateMode] = useState<TemplateMode>("rotation");
  const [templates, setTemplates] = useState("");
  const [aiPrompt, setAiPrompt] = useState("");
  const [enableGroupProfile, setEnableGroupProfile] = useState(false);
  const [enableDmReply, setEnableDmReply] = useState(false);
  const [dmReplyMode, setDmReplyMode] = useState<"manual" | "ai">("manual");
  const [aiKnowledgeBaseSource, setAiKnowledgeBaseSource] = useState<AiKnowledgeBaseSource>("default");
  const [aiKnowledgeBaseId, setAiKnowledgeBaseId] = useState<number | null>(null);
  const [aiKnowledgeBase, setAiKnowledgeBase] = useState("");
  const [aiHandoffKeywords, setAiHandoffKeywords] = useState("");
  const [aiFollowupSafetyMode, setAiFollowupSafetyMode] = useState<AiFollowupSafetyMode>("balanced");
  const [selectedAttachment, setSelectedAttachment] =
    useState<AttachmentItem | null>(null);
  const [expandNote, setExpandNote] = useState(false);
  const [note, setNote] = useState("");
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [previewItems, setPreviewItems] = useState<string[]>([]);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [groupRows, setGroupRows] = useState<GroupRow[]>([]);
  const [groupImportOpen, setGroupImportOpen] = useState(false);
  const [groupImportText, setGroupImportText] = useState("");
  const [resourcePickerOpen, setResourcePickerOpen] = useState(false);
  const [resourcePickerItems, setResourcePickerItems] = useState<
    Array<{
      id: number;
      link: string;
      display_link: string;
      title: string;
      member_count: number;
      language?: string;
      availability?: string;
      tag_ids?: number[];
    }>
  >([]);
  const [resourcePickerSearch, setResourcePickerSearch] = useState("");
  const [resourcePickerTagFilter, setResourcePickerTagFilter] = useState<string[]>([]);
  const [resourcePickerTags, setResourcePickerTags] = useState<
    Array<{ id: number; name: string }>
  >([]);
  const [resourcePickerSelected, setResourcePickerSelected] = useState<
    Set<number>
  >(new Set());
  const [resourcePickerPage, setResourcePickerPage] = useState(1);
  const [refreshingGroupId, setRefreshingGroupId] = useState<number | null>(
    null,
  );
  const [selectedGroupRowIds, setSelectedGroupRowIds] = useState<Set<number>>(
    new Set(),
  );
  const [accountRows, setAccountRows] = useState<AccountRow[]>([]);
  const [accountSelectionTouched, setAccountSelectionTouched] = useState(false);
  const [accountPickerOpen, setAccountPickerOpen] = useState(false);
  const [accountFilter, setAccountFilter] = useState("all");
  const [accountPickerPage, setAccountPickerPage] = useState(1);
  const [selectedAccountIds, setSelectedAccountIds] = useState<number[]>([]);
  const [draftSelectedAccountIds, setDraftSelectedAccountIds] = useState<
    number[]
  >([]);
  const [recordFilter, setRecordFilter] = useState("all");
  const [validationError, setValidationError] = useState("");

  const selectAllRef = useRef<HTMLInputElement | null>(null);
  const groupRowSelectAllRef = useRef<HTMLInputElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const filteredAccounts = useMemo(
    () =>
      accountFilter === "all"
        ? accounts
        : accountFilter === "none"
          ? accounts.filter((a) => a.group_id == null)
          : accounts.filter((a) => String(a.group_id ?? "") === accountFilter),
    [accountFilter, accounts],
  );
  const visibleSelectedCount = filteredAccounts.filter((a) =>
    draftSelectedAccountIds.includes(a.id),
  ).length;
  const allVisibleSelected =
    filteredAccounts.length > 0 &&
    visibleSelectedCount === filteredAccounts.length;
  const someVisibleSelected = visibleSelectedCount > 0 && !allVisibleSelected;
  const GMT_ACCOUNT_PAGE_SIZE = 30;
  const gmtAccountTotalPages = Math.max(
    1,
    Math.ceil(filteredAccounts.length / GMT_ACCOUNT_PAGE_SIZE),
  );
  const gmtAccountCurrentPage = Math.min(
    accountPickerPage,
    gmtAccountTotalPages,
  );
  const gmtPagedAccounts = useMemo(
    () =>
      filteredAccounts.slice(
        (gmtAccountCurrentPage - 1) * GMT_ACCOUNT_PAGE_SIZE,
        gmtAccountCurrentPage * GMT_ACCOUNT_PAGE_SIZE,
      ),
    [filteredAccounts, gmtAccountCurrentPage],
  );
  const filteredResourcePickerItems = useMemo(() => {
    let list = resourcePickerItems;
    if (resourcePickerTagFilter.length > 0) {
      list = list.filter(
        (item) => item.tag_ids && item.tag_ids.some(id => resourcePickerTagFilter.includes(String(id)))
      );
    }
    const term = resourcePickerSearch.trim().toLowerCase();
    if (term)
      list = list.filter(
        (item) =>
          (item.display_link || item.link || "").toLowerCase().includes(term) ||
          (item.title || "").toLowerCase().includes(term),
      );
    return list;
  }, [resourcePickerItems, resourcePickerSearch, resourcePickerTagFilter]);
  const RESOURCE_PICKER_PAGE_SIZE = 30;
  const resourcePickerTotalPages = Math.max(
    1,
    Math.ceil(filteredResourcePickerItems.length / RESOURCE_PICKER_PAGE_SIZE),
  );
  const resourcePickerCurrentPage = Math.min(
    resourcePickerPage,
    resourcePickerTotalPages,
  );
  const pagedResourcePickerItems = useMemo(
    () =>
      filteredResourcePickerItems.slice(
        (resourcePickerCurrentPage - 1) * RESOURCE_PICKER_PAGE_SIZE,
        resourcePickerCurrentPage * RESOURCE_PICKER_PAGE_SIZE,
      ),
    [filteredResourcePickerItems, resourcePickerCurrentPage],
  );
  const filteredRecords = useMemo(
    () =>
      recordFilter === "all"
        ? records
        : records.filter(
            (r) => normalizeRecordStatus(r.status) === recordFilter,
          ),
    [records, recordFilter],
  );
  const groupCount = groupRows.length;
  const selectedGroupRowCount = groupRows.filter((row) =>
    selectedGroupRowIds.has(row.id),
  ).length;
  const allGroupRowsSelected =
    groupRows.length > 0 && selectedGroupRowCount === groupRows.length;
  const someGroupRowsSelected =
    selectedGroupRowCount > 0 && !allGroupRowsSelected;
  const accountCount = accountRows.length;

  useEffect(() => {
    if (!open) return;
    const config = editingTask?.group_message_config || {};
    setActiveTab("basic");
    setTaskName(String(editingTask?.name || ""));
    setScheduleMode((config.schedule_mode as ScheduleMode) || "immediate");
    setScheduledAt(String(config.scheduled_at || ""));
    setRecurringType((config.recurring_type as "daily" | "weekly") || "daily");
    setRecurringMinutes(Number(config.recurring_minutes || 60));
    setActiveWindowStart(String(config.active_window_start || "09:00"));
    setActiveWindowEnd(String(config.active_window_end || "22:00"));
    setEndCondition((config.end_condition as EndCondition) || "never");
    setEndUntil(String(config.end_until || ""));
    setEndRounds(Number(config.end_rounds || 1));
    setMessagesPerGroup(Number(config.messages_per_group || 1));
    setMaxConcurrentAccounts(Math.max(1, Number(config.max_concurrent_accounts || 3)));
    setIntraGroupInterval(Number(config.intra_group_interval || 60));
    setDedupePerGroup(config.dedupe_per_group !== false);
    setRetryMax(Number(config.retry_max || 2));
    setRetryInterval(Number(config.retry_interval || 60));
    setFloodwaitStrategy(
      (config.floodwait_strategy as FloodwaitStrategy) || "respect",
    );
    setNotInGroupStrategy(
      (config.not_in_group_strategy as NotInGroupStrategy) || "auto_join",
    );
    setConsecutiveFailThreshold(Number(config.consecutive_fail_threshold || 3));
    setAssignStrategy((config.assign_strategy as AssignStrategy) || "even");
    setAllowMultiAccount(Boolean(config.allow_multi_account));
    setOfflineStrategy(
      (config.offline_strategy as AccountOfflineStrategy) || "pause_group",
    );
    setTemplateMode((config.template_mode as TemplateMode) || "rotation");
    setTemplates(
      Array.isArray(config.templates) ? config.templates.join("\n") : "",
    );
    setAiPrompt(String(config.ai_prompt || ""));
    setEnableGroupProfile(Boolean(config.enable_group_profile));
    setEnableDmReply(Boolean(config.enable_dm_reply));
    setDmReplyMode((config.dm_reply_mode as "manual" | "ai") || "manual");
    setAiKnowledgeBaseSource((config.ai_knowledge_base_source as AiKnowledgeBaseSource) || "default");
    setAiKnowledgeBaseId(config.ai_knowledge_base_id ? Number(config.ai_knowledge_base_id) : null);
    setAiKnowledgeBase(String(config.ai_knowledge_base || ""));
    setAiHandoffKeywords(String(config.ai_followup_auto_handoff_keywords || ""));
    setAiFollowupSafetyMode((config.ai_followup_safety_mode as AiFollowupSafetyMode) || "balanced");
    setNote(String(config.note || editingTask?.description || ""));
    setSelectedAttachment(null);
    setPreviewOpen(false);
    setPreviewLoading(false);
    setPreviewError("");
    setPreviewItems([]);
    setConfirmOpen(false);
    setGroupImportOpen(false);
    setGroupImportText("");
    setResourcePickerOpen(false);
    setResourcePickerItems([]);
    setResourcePickerSearch("");
    setResourcePickerTagFilter([]);
    setResourcePickerTags([]);
    setResourcePickerSelected(new Set());
    setResourcePickerPage(1);
    setSelectedGroupRowIds(new Set());
    setAccountPickerOpen(false);
    setAccountFilter("all");
    setValidationError("");
    const groups = (editingTask?.task_groups || []).map((group, index) => ({
      id: index + 1,
      link: group.group_link,
      group_name: group.group_name || inferGroupName(group.group_link, t("taskDialog.unnamedGroup")),
      member_count: Number(group.member_count || 0),
      group_status: group.group_status || "not_joined",
      sentCount: String(
        group.sentCount ||
          records.filter(
          (r) =>
            r.group_link === group.group_link &&
            normalizeRecordStatus(r.status) === "success",
          ).length,
      ),
      failCount: String(
        group.failCount ||
          records.filter(
          (r) =>
            r.group_link === group.group_link &&
            normalizeRecordStatus(r.status) === "failed",
          ).length,
      ),
      lastSentAt:
        group.lastSentAt ||
        records.find((r) => r.group_link === group.group_link)?.time ||
        "",
      assigned_account_id: group.assigned_account_id || group.account_ids?.[0],
    }));
    setGroupRows(groups);
    const initialIds = sortIdsByAccountOrder(
      accounts,
      editingTask?.account_ids ||
        groups.flatMap((group) =>
          group.assigned_account_id ? [group.assigned_account_id] : [],
        ),
    );
    setSelectedAccountIds(initialIds);
    setDraftSelectedAccountIds(initialIds);
    setAccountRows(buildAccountRowsFromIds(initialIds, []));
    setAccountSelectionTouched(Boolean(editingTask));
  }, [open, editingTask?.id]);

  useEffect(() => {
    if (!editingTask?.id && activeTab === "records") {
      setActiveTab("basic");
    }
  }, [editingTask?.id, activeTab]);

  useEffect(() => {
    if (selectAllRef.current)
      selectAllRef.current.indeterminate = someVisibleSelected;
  }, [someVisibleSelected, accountPickerOpen, filteredAccounts.length]);
  useEffect(() => {
    if (groupRowSelectAllRef.current)
      groupRowSelectAllRef.current.indeterminate = someGroupRowsSelected;
  }, [someGroupRowsSelected, groupRows.length]);
  useEffect(
    () => () => {
      if (selectedAttachment?.url)
        window.URL.revokeObjectURL(selectedAttachment.url);
    },
    [selectedAttachment?.url],
  );

  function buildAccountRowsFromIds(
    nextIds: number[],
    currentRows: AccountRow[],
  ) {
    const currentMap = new Map(currentRows.map((i) => [i.id, i]));
    return nextIds.map((id) => {
      const a = accounts.find((x) => x.id === id);
      const e = currentMap.get(id);
      const accountRecords = records.filter(
        (r) => r.account_phone === a?.phone,
      );
      return {
        id,
        phone: a?.phone || e?.phone || "",
        status: a?.status || e?.status || "offline",
        risk_status: e?.risk_status || "available",
        sentCount: String(
          accountRecords.filter(
            (r) => normalizeRecordStatus(r.status) === "success",
          ).length ||
            e?.sentCount ||
            "0",
        ),
        failCount: String(
          accountRecords.filter(
            (r) => normalizeRecordStatus(r.status) === "failed",
          ).length ||
            e?.failCount ||
            "0",
        ),
        lastSentAt: accountRecords[0]?.time || e?.lastSentAt || "",
      };
    });
  }
  function applyDraftSelectedAccountIds(nextIds: number[]) {
    setDraftSelectedAccountIds(sortIdsByAccountOrder(accounts, nextIds));
  }
  function toggleVisibleAccounts(checked: boolean) {
    const vis = filteredAccounts.map((a) => a.id);
    applyDraftSelectedAccountIds(
      checked
        ? [...draftSelectedAccountIds, ...vis]
        : draftSelectedAccountIds.filter((id) => !vis.includes(id)),
    );
  }
  function toggleAccount(accountId: number, checked: boolean) {
    applyDraftSelectedAccountIds(
      checked
        ? [...draftSelectedAccountIds, accountId]
        : draftSelectedAccountIds.filter((id) => id !== accountId),
    );
  }
  function openAccountPicker() {
    setDraftSelectedAccountIds(selectedAccountIds);
    setAccountPickerOpen(true);
  }
  function confirmAccountPicker() {
    const next = sortIdsByAccountOrder(accounts, draftSelectedAccountIds);
    setAccountSelectionTouched(true);
    setSelectedAccountIds(next);
    setAccountRows((c) => buildAccountRowsFromIds(next, c));
    setAccountPickerOpen(false);
  }
  function removeAccountRow(accountId: number) {
    setAccountSelectionTouched(true);
    setSelectedAccountIds((c) => c.filter((id) => id !== accountId));
    setDraftSelectedAccountIds((c) => c.filter((id) => id !== accountId));
    setAccountRows((c) => c.filter((r) => r.id !== accountId));
    setGroupRows((c) =>
      c.map((r) =>
        r.assigned_account_id === accountId
          ? { ...r, assigned_account_id: undefined }
          : r,
      ),
    );
  }
  function handleAttachmentPick(_kind: AttachmentKind, files: FileList | null) {
    if (!files?.length) return;
    const file = Array.from(files)[0];
    if (!file) return;
    setSelectedAttachment((c) => {
      if (c?.url) window.URL.revokeObjectURL(c.url);
      const k: AttachmentKind = file.type.startsWith("image/")
        ? "image"
        : "file";
      return {
        kind: k,
        name: file.name,
        url: k === "image" ? window.URL.createObjectURL(file) : undefined,
      };
    });
  }
  function clearAttachment() {
    setSelectedAttachment((c) => {
      if (c?.url) window.URL.revokeObjectURL(c.url);
      return null;
    });
  }
  function applyGroupImport() {
    const links = splitLines(groupImportText);
    if (!links.length) return;
    setGroupRows((c) => {
      const existing = new Set(c.map((i) => normalizeGroupLink(i.link)));
      const appended = links
        .filter((l) => !existing.has(normalizeGroupLink(l)))
        .map((l, i) => ({
          id: Date.now() + i,
          link: l,
          group_name: inferGroupName(l, t("taskDialog.unnamedGroup")),
          member_count: 0,
          group_status: "not_joined",
          sentCount: "0",
          failCount: "0",
          lastSentAt: "",
        }));
      return [...c, ...appended];
    });
    setGroupImportText("");
    setGroupImportOpen(false);
  }
  async function openResourcePicker() {
    setResourcePickerOpen(true);
    setResourcePickerSearch("");
    setResourcePickerTagFilter([]);
    setResourcePickerSelected(new Set());
    setResourcePickerPage(1);
    try {
      const [resResponse, tagResponse] = await Promise.all([
        fetch(`${apiBase}/api/tg-resources/for-sending?kind=group`),
        fetch(`${apiBase}/api/tg-resource-categories`),
      ]);
      if (resResponse.ok) {
        const data = (await resResponse.json()) as {
          items: typeof resourcePickerItems;
        };
        const items = data.items || [];
        const existing = new Set(
          groupRows.map((item) => normalizeGroupLink(item.link)),
        );
        setResourcePickerItems(items);
        setResourcePickerSelected(
          new Set(
            items
              .filter((item) =>
                existing.has(normalizeGroupLink(item.display_link || item.link)),
              )
              .map((item) => item.id),
          ),
        );
      }
      if (tagResponse.ok) {
        const data = (await tagResponse.json()) as {
          items: Array<{ id: number; name: string }>;
        };
        setResourcePickerTags(data.items || []);
      }
    } catch {
      setResourcePickerItems([]);
      setResourcePickerTags([]);
    }
  }
  function confirmResourcePicker() {
    const existing = new Set(
      groupRows.map((item) => normalizeGroupLink(item.link)),
    );
    const appended = resourcePickerItems
      .filter(
        (item) =>
          resourcePickerSelected.has(item.id) &&
          !existing.has(normalizeGroupLink(item.display_link || item.link)),
      )
      .map((item, index) => ({
        id: Date.now() + index,
        link: item.display_link || item.link,
        group_name:
          item.title || inferGroupName(item.display_link || item.link, t("taskDialog.unnamedGroup")),
        member_count: Number(item.member_count || 0),
        group_status: item.availability || "not_joined",
        sentCount: "0",
        failCount: "0",
        lastSentAt: "",
      }));
    if (appended.length) setGroupRows((current) => [...current, ...appended]);
    setResourcePickerOpen(false);
  }
  function toggleAllGroupRows(checked: boolean) {
    setSelectedGroupRowIds(
      new Set(checked ? groupRows.map((row) => row.id) : []),
    );
  }
  function toggleGroupRowSelection(groupId: number, checked: boolean) {
    setSelectedGroupRowIds((current) => {
      const next = new Set(current);
      if (checked) next.add(groupId);
      else next.delete(groupId);
      return next;
    });
  }
  function removeGroupRow(groupId: number) {
    setGroupRows((current) => current.filter((row) => row.id !== groupId));
    setSelectedGroupRowIds((current) => {
      const next = new Set(current);
      next.delete(groupId);
      return next;
    });
  }
  function removeSelectedGroupRows() {
    if (!selectedGroupRowCount) return;
    setGroupRows((current) =>
      current.filter((row) => !selectedGroupRowIds.has(row.id)),
    );
    setSelectedGroupRowIds(new Set());
  }
  async function refreshGroup(row: GroupRow, index: number) {
    if (!onRefreshTaskGroupSnapshot) return;
    setRefreshingGroupId(row.id);
    try {
      const result = await onRefreshTaskGroupSnapshot(
        index,
        row.link,
        selectedAccountIds,
      );
      if (result)
        setGroupRows((current) =>
          current.map((item) =>
            item.id === row.id
              ? {
                  ...item,
                  group_name: result.group_name,
                  member_count: result.member_count,
                  group_status: result.group_status || item.group_status,
                }
              : item,
          ),
        );
    } finally {
      setRefreshingGroupId(null);
    }
  }
  function normalizeRecordStatus(status: string) {
    return status === "sent" || status === "success"
      ? "success"
      : status === "skipped"
        ? "skipped"
        : "failed";
  }

  function buildPayload(strictValidation: boolean = true): GroupMessageTaskPayload | null {
    const cleanGroups = groupRows
      .map((group, index) => ({
        group_link: group.link.trim(),
        group_name: group.group_name.trim() || inferGroupName(group.link, t("taskDialog.unnamedGroup")),
        member_count: Math.max(0, Number(group.member_count || 0)),
        account_ids:
          assignStrategy === "manual"
            ? group.assigned_account_id
              ? [group.assigned_account_id]
              : []
            : selectedAccountIds.length
              ? [selectedAccountIds[index % selectedAccountIds.length]]
              : [],
        assigned_account_id: group.assigned_account_id || null,
      }))
      .filter((group) => group.group_link);
    const normalized = new Set<string>();
    for (const group of cleanGroups) {
      const key = normalizeGroupLink(group.group_link);
      if (!key) return fail(t("groupMessageDialog.invalidGroupLink"));
      if (normalized.has(key)) return fail(t("groupMessageDialog.duplicateGroupLink"));
      normalized.add(key);
    }
    if (!taskName.trim()) return fail(t("groupMessageDialog.taskNameRequired"));
    if (strictValidation) {
      if (scheduleMode === "scheduled" && !scheduledAt)
        return fail(t("groupMessageDialog.scheduledAtRequired"));
      if (scheduleMode === "recurring" && endCondition === "until" && !endUntil)
        return fail(t("groupMessageDialog.endUntilRequired"));
      if (templateMode === "rotation" && splitLines(templates).length === 0)
        return fail(t("groupMessageDialog.templateRequired"));
      if (templateMode === "ai" && !aiPrompt.trim())
        return fail(t("groupMessageDialog.aiPromptRequired"));
      if (cleanGroups.length === 0) return fail(t("groupMessageDialog.groupRequired"));
      if (selectedAccountIds.length === 0) return fail(t("groupMessageDialog.accountRequired"));
      if (
        assignStrategy === "manual" &&
        cleanGroups.some((group) => !group.assigned_account_id)
      )
        return fail(t("groupMessageDialog.manualAssignRequired"));
    }
    setValidationError("");
    return {
      id: editingTask?.id,
      name: taskName.trim(),
      category: "group_message",
      behavior_mode: "group_message",
      description: note.trim(),
      task_groups: cleanGroups,
      group_links: cleanGroups.map((group) => group.group_link),
      account_ids: selectedAccountIds,
      status: editingTask?.status || "draft",
      group_message_config: {
        template_mode: templateMode,
        templates: splitLines(templates),
        ai_prompt: aiPrompt.trim(),
        enable_group_profile: enableGroupProfile,
        enable_dm_reply: enableDmReply,
        dm_reply_mode: dmReplyMode,
        ai_knowledge_base_source: aiKnowledgeBaseSource,
        ai_knowledge_base_id: aiKnowledgeBaseId,
        ai_knowledge_base: aiKnowledgeBase.trim(),
        ai_followup_auto_handoff_keywords: aiHandoffKeywords.trim(),
        ai_followup_safety_mode: aiFollowupSafetyMode,
        schedule_mode: scheduleMode,
        scheduled_at: scheduledAt,
        recurring_type: recurringType,
        recurring_minutes: recurringMinutes,
        active_window_start: activeWindowStart,
        active_window_end: activeWindowEnd,
        end_condition: endCondition,
        end_until: endUntil,
        end_rounds: endRounds,
        messages_per_group: messagesPerGroup,
        max_concurrent_accounts: maxConcurrentAccounts,
        intra_group_interval: intraGroupInterval,
        dedupe_per_group: dedupePerGroup,
        retry_max: retryMax,
        retry_interval: retryInterval,
        floodwait_strategy: floodwaitStrategy,
        not_in_group_strategy: notInGroupStrategy,
        consecutive_fail_threshold: consecutiveFailThreshold,
        assign_strategy: assignStrategy,
        allow_multi_account: allowMultiAccount,
        offline_strategy: offlineStrategy,
        note: note.trim(),
        attachment: selectedAttachment
          ? { kind: selectedAttachment.kind, name: selectedAttachment.name }
          : {},
      },
    };
  }
  function fail(message: string): null {
    setValidationError(message);
    return null;
  }
  async function save(nextStatus: "draft" | "running") {
    const payload = buildPayload(nextStatus === "running");
    if (!payload) return;
    await onSave(payload, nextStatus);
  }
  function handleSaveAndStart() {
    const payload = buildPayload(true);
    if (!payload) return;
    setConfirmOpen(true);
  }
  async function handleConfirmStart() {
    setConfirmOpen(false);
    await save("running");
  }
  function handleToggleStatus() {
    if (editingTask?.id && onSetStatus) {
      void onSetStatus(editingTask.id, editingTask.status === "running" ? "stopped" : "running");
      return;
    }
    handleSaveAndStart();
  }
  async function previewAiMessages() {
    setPreviewOpen(true);
    setPreviewLoading(true);
    setPreviewError("");
    setPreviewItems([]);
    try {
      if (!onPreviewAi) throw new Error(t("groupMessageDialog.previewApiMissing"));
      const items = await onPreviewAi(
        aiPrompt,
        groupRows
          .slice(0, 3)
          .map((group) => ({
            group_name: group.group_name,
            group_link: group.link,
          })),
      );
      if (!items.length) setPreviewError(t("groupMessageDialog.previewEmpty"));
      setPreviewItems(items);
    } catch (exc) {
      setPreviewError(exc instanceof Error ? exc.message : t("groupMessageDialog.previewFailed"));
    } finally {
      setPreviewLoading(false);
    }
  }

  const volumeSummary = t("groupMessageDialog.volumeSummary", {
    count: messagesPerGroup,
    concurrency: t("groupMessageDialog.concurrencySummary", { count: maxConcurrentAccounts }),
    dedupe: dedupePerGroup ? t("groupMessageDialog.dedupeSummary") : "",
  });
  const floodwaitLabel = floodwaitStrategy === "respect" ? t("groupMessageDialog.floodwaitRespect") : floodwaitStrategy === "skip" ? t("groupMessageDialog.floodwaitSkip") : t("groupMessageDialog.floodwaitPause");
  const notInGroupLabel = notInGroupStrategy === "auto_join" ? t("groupMessageDialog.autoJoinOnce") : notInGroupStrategy === "skip" ? t("groupMessageDialog.skip") : t("groupMessageDialog.fail");
  const failureSummary = t("groupMessageDialog.failureSummary", { retry: retryMax, floodwait: floodwaitLabel, notInGroup: notInGroupLabel });
  const assignStrategyLabel = assignStrategy === "even" ? t("groupMessageDialog.assignEven") : assignStrategy === "round_robin" ? t("groupMessageDialog.assignRoundRobin") : assignStrategy === "random" ? t("groupMessageDialog.assignRandom") : t("groupMessageDialog.assignManual");
  const assignSummary = t("groupMessageDialog.assignSummary", { strategy: assignStrategyLabel, multi: allowMultiAccount ? t("groupMessageDialog.multiAccountGroup") : t("groupMessageDialog.singleAccountGroup"), offline: offlineStrategy === "pause_group" ? t("groupMessageDialog.offlinePause") : t("groupMessageDialog.offlineFailover") });
  const busy = saving || starting || statusChanging;
  const statusButtonLabel = editingTask?.id
    ? editingTask.status === "running"
      ? statusChanging ? t("taskDialog.stopping") : t("common.stop")
      : statusChanging ? t("taskDialog.starting") : t("common.start")
    : starting ? t("taskDialog.starting") : t("common.start");
  const showRecordsTab = Boolean(editingTask?.id);

  return (
    <>
      <Dialog open={open} onOpenChange={(_, data) => !data.open && onClose()}>
        <DialogSurface className="group-message-dialog-surface">
          <DialogBody className="group-message-dialog-body">
            <DialogTitle>
              {editingTask ? t("groupMessageDialog.editTitle") : t("groupMessageDialog.newTitle")}
            </DialogTitle>
            <DialogContent className="group-message-dialog-content gmt-dialog-content-fixed">
              <TabList
                className="group-message-tab-list"
                selectedValue={activeTab}
                onTabSelect={(_, data) => setActiveTab(data.value as DialogTab)}
              >
                <Tab value="basic">{t("taskDialog.basicTab")}</Tab>
                <Tab value="groups">{t("taskDialog.groupsTab", { count: groupCount })}</Tab>
                <Tab value="accounts">{t("taskDialog.accountsTab", { count: accountCount })}</Tab>
                {showRecordsTab && (
                  <Tab value="records">{t("groupMessageDialog.recordsTab", { count: records.length })}</Tab>
                )}
              </TabList>
              <div className="gmt-scroll-body">
                {validationError && (
                  <div className="group-message-data-table-empty">
                    {validationError}
                  </div>
                )}
                {activeTab === "basic" && (
                  <section className="gmt-basic-flat">
                    <div className="gmt-block">
                      <label className="gmt-field-full">
                        <span className="task-field-label">
                          {t("taskDialog.taskName")} <span className="required-mark">*</span>
                        </span>
                        <Input
                          className="task-field-input"
                          placeholder={t("taskDialog.taskName")}
                          value={taskName}
                          onChange={(_, d) => setTaskName(d.value)}
                        />
                      </label>
                    </div>
                    <div className="gmt-block">
                      <div className="gmt-block-head">
                        <h3 className="gmt-block-title">{t("groupMessageDialog.schedule")}</h3>
                      </div>
                      <div className="gmt-row">
                        <label className="gmt-field">
                          <span className="task-field-label">{t("groupMessageDialog.scheduleMode")}</span>
                          <RadioGroup
                            layout="horizontal"
                            value={scheduleMode}
                            onChange={(_, d) =>
                              setScheduleMode(d.value as ScheduleMode)
                            }
                          >
                            <Radio value="immediate" label={t("groupMessageDialog.immediate")} />
                            <Radio value="scheduled" label={t("groupMessageDialog.scheduled")} />
                            <Radio value="recurring" label={t("groupMessageDialog.recurring")} />
                          </RadioGroup>
                        </label>
                      </div>
                      {scheduleMode === "scheduled" && (
                        <div className="gmt-row">
                          <label className="gmt-field">
                            <span className="task-field-label">{t("groupMessageDialog.sendTime")}</span>
                            <Input
                              type="datetime-local"
                              className="task-field-input"
                              value={scheduledAt}
                              onChange={(_, d) => setScheduledAt(d.value)}
                            />
                          </label>
                        </div>
                      )}
                      {scheduleMode === "recurring" && (
                        <div className="gmt-row gmt-row-3col">
                          <label className="gmt-field">
                            <span className="task-field-label">{t("groupMessageDialog.recurringType")}</span>
                            <select
                              className="task-field-select"
                              value={recurringType}
                              onChange={(e) =>
                                setRecurringType(
                                  e.target.value as "daily" | "weekly",
                                )
                              }
                            >
                              <option value="daily">{t("groupMessageDialog.daily")}</option>
                              <option value="weekly">{t("groupMessageDialog.weekly")}</option>
                            </select>
                          </label>
                          <label className="gmt-field">
                            <span className="task-field-label">
                              {t("groupMessageDialog.everyMinutes")}
                            </span>
                            <Input
                              className="task-field-input"
                              type="number"
                              min="1"
                              value={String(recurringMinutes)}
                              onChange={(_, d) =>
                                setRecurringMinutes(
                                  Math.max(1, Number(d.value) || 60),
                                )
                              }
                            />
                          </label>
                          <label className="gmt-field">
                            <span className="task-field-label">{t("groupMessageDialog.endCondition")}</span>
                            <select
                              className="task-field-select"
                              value={endCondition}
                              onChange={(e) =>
                                setEndCondition(e.target.value as EndCondition)
                              }
                            >
                              <option value="never">{t("groupMessageDialog.never")}</option>
                              <option value="until">{t("groupMessageDialog.untilTime")}</option>
                              <option value="rounds">{t("groupMessageDialog.rounds")}</option>
                            </select>
                          </label>
                        </div>
                      )}
                      {scheduleMode === "recurring" &&
                        endCondition === "until" && (
                          <div className="gmt-row">
                            <label className="gmt-field">
                              <span className="task-field-label">{t("groupMessageDialog.endTime")}</span>
                              <Input
                                type="datetime-local"
                                className="task-field-input"
                                value={endUntil}
                                onChange={(_, d) => setEndUntil(d.value)}
                              />
                            </label>
                          </div>
                        )}
                      {scheduleMode === "recurring" &&
                        endCondition === "rounds" && (
                          <div className="gmt-row">
                            <label className="gmt-field">
                              <span className="task-field-label">{t("groupMessageDialog.sendRounds")}</span>
                              <Input
                                className="task-field-input"
                                type="number"
                                min="1"
                                value={String(endRounds)}
                                onChange={(_, d) =>
                                  setEndRounds(
                                    Math.max(1, Number(d.value) || 1),
                                  )
                                }
                              />
                            </label>
                          </div>
                        )}
                      <div className="gmt-row gmt-row-2col">
                        <label className="gmt-field">
                          <span className="task-field-label">{t("groupMessageDialog.activeStart")}</span>
                          <Input
                            type="time"
                            className="task-field-input"
                            value={activeWindowStart}
                            onChange={(_, d) => setActiveWindowStart(d.value)}
                          />
                        </label>
                        <label className="gmt-field">
                          <span className="task-field-label">{t("groupMessageDialog.activeEnd")}</span>
                          <Input
                            type="time"
                            className="task-field-input"
                            value={activeWindowEnd}
                            onChange={(_, d) => setActiveWindowEnd(d.value)}
                          />
                        </label>
                      </div>
                    </div>
                    <div className="gmt-block">
                      <button
                        className="gmt-collapse-trigger"
                        type="button"
                        onClick={() => setExpandVolume(!expandVolume)}
                      >
                        <ChevronIcon expanded={expandVolume} />
                        <h3 className="gmt-block-title">{t("groupMessageDialog.volume")}</h3>
                        <span className="gmt-chip-summary">
                          {volumeSummary}
                        </span>
                      </button>
                      {expandVolume && (
                        <div className="gmt-collapse-body">
                          <div className="gmt-row gmt-row-3col">
                            <label className="gmt-field">
                              <span className="task-field-label">
                                {t("groupMessageDialog.perGroupRound")}
                              </span>
                              <Input
                                className="task-field-input"
                                type="number"
                                min="1"
                                max="5"
                                value={String(messagesPerGroup)}
                                onChange={(_, d) =>
                                  setMessagesPerGroup(
                                    Math.max(
                                      1,
                                      Math.min(5, Number(d.value) || 1),
                                    ),
                                  )
                                }
                              />
                            </label>
                            <label className="gmt-field">
                              <span className="task-field-label">
                                {t("groupMessageDialog.maxConcurrentAccounts")}
                              </span>
                              <Input
                                className="task-field-input"
                                type="number"
                                min="1"
                                value={String(maxConcurrentAccounts)}
                                onChange={(_, d) =>
                                  setMaxConcurrentAccounts(
                                    Math.max(1, Number(d.value) || 3),
                                  )
                                }
                              />
                            </label>
                            <label className="gmt-field">
                              <span className="task-field-label">
                                {t("groupMessageDialog.intraGroupInterval")}
                              </span>
                              <Input
                                className="task-field-input"
                                type="number"
                                min="10"
                                value={String(intraGroupInterval)}
                                onChange={(_, d) =>
                                  setIntraGroupInterval(
                                    Math.max(10, Number(d.value) || 60),
                                  )
                                }
                                disabled={messagesPerGroup <= 1}
                              />
                            </label>
                            <label className="gmt-field gmt-field-check">
                              <Checkbox
                                checked={dedupePerGroup}
                                label={t("groupMessageDialog.dedupePerGroup")}
                                onChange={(_, d) =>
                                  setDedupePerGroup(!!d.checked)
                                }
                              />
                            </label>
                          </div>
                        </div>
                      )}
                    </div>
                    <div className="gmt-block">
                      <button
                        className="gmt-collapse-trigger"
                        type="button"
                        onClick={() => setExpandFailure(!expandFailure)}
                      >
                        <ChevronIcon expanded={expandFailure} />
                        <h3 className="gmt-block-title">{t("groupMessageDialog.failure")}</h3>
                        <span className="gmt-chip-summary">
                          {failureSummary}
                        </span>
                      </button>
                      {expandFailure && (
                        <div className="gmt-collapse-body">
                          <div className="gmt-row gmt-row-3col">
                            <label className="gmt-field">
                              <span className="task-field-label">
                                {t("groupMessageDialog.retryMax")}
                              </span>
                              <Input
                                className="task-field-input"
                                type="number"
                                min="0"
                                max="10"
                                value={String(retryMax)}
                                onChange={(_, d) =>
                                  setRetryMax(
                                    Math.max(
                                      0,
                                      Math.min(10, Number(d.value) || 0),
                                    ),
                                  )
                                }
                              />
                            </label>
                            <label className="gmt-field">
                              <span className="task-field-label">
                                {t("groupMessageDialog.retryInterval")}
                              </span>
                              <Input
                                className="task-field-input"
                                type="number"
                                min="10"
                                value={String(retryInterval)}
                                onChange={(_, d) =>
                                  setRetryInterval(
                                    Math.max(10, Number(d.value) || 60),
                                  )
                                }
                              />
                            </label>
                            <label className="gmt-field">
                              <span className="task-field-label">
                                {t("groupMessageDialog.failThreshold")}
                              </span>
                              <Input
                                className="task-field-input"
                                type="number"
                                min="1"
                                value={String(consecutiveFailThreshold)}
                                onChange={(_, d) =>
                                  setConsecutiveFailThreshold(
                                    Math.max(1, Number(d.value) || 3),
                                  )
                                }
                              />
                            </label>
                          </div>
                          <div className="gmt-row gmt-row-2col">
                            <label className="gmt-field">
                              <span className="task-field-label">
                                {t("groupMessageDialog.floodwait")}
                              </span>
                              <select
                                className="task-field-select"
                                value={floodwaitStrategy}
                                onChange={(e) =>
                                  setFloodwaitStrategy(
                                    e.target.value as FloodwaitStrategy,
                                  )
                                }
                              >
                                <option value="respect">{t("groupMessageDialog.floodwaitRespect")}</option>
                                <option value="skip">{t("groupMessageDialog.floodwaitSkip")}</option>
                                <option value="pause_task">{t("groupMessageDialog.floodwaitPause")}</option>
                              </select>
                            </label>
                            <label className="gmt-field">
                              <span className="task-field-label">
                                {t("groupMessageDialog.notInGroup")}
                              </span>
                              <select
                                className="task-field-select"
                                value={notInGroupStrategy}
                                onChange={(e) =>
                                  setNotInGroupStrategy(
                                    e.target.value as NotInGroupStrategy,
                                  )
                                }
                              >
                                <option value="auto_join">
                                  {t("groupMessageDialog.autoJoinOnce")}
                                </option>
                                <option value="skip">{t("groupMessageDialog.skip")}</option>
                                <option value="fail">{t("groupMessageDialog.fail")}</option>
                              </select>
                            </label>
                          </div>
                        </div>
                      )}
                    </div>
                    <div className="gmt-block">
                      <button
                        className="gmt-collapse-trigger"
                        type="button"
                        onClick={() => setExpandAssign(!expandAssign)}
                      >
                        <ChevronIcon expanded={expandAssign} />
                        <h3 className="gmt-block-title">{t("groupMessageDialog.accountAssign")}</h3>
                        <span className="gmt-chip-summary">
                          {assignSummary}
                        </span>
                      </button>
                      {expandAssign && (
                        <div className="gmt-collapse-body">
                          <div className="gmt-row">
                            <label className="gmt-field">
                              <span className="task-field-label">{t("groupMessageDialog.assignStrategy")}</span>
                              <RadioGroup
                                layout="horizontal"
                                value={assignStrategy}
                                onChange={(_, d) =>
                                  setAssignStrategy(d.value as AssignStrategy)
                                }
                              >
                                <Radio value="even" label={t("groupMessageDialog.assignEven")} />
                                <Radio value="round_robin" label={t("groupMessageDialog.assignRoundRobin")} />
                                <Radio value="random" label={t("groupMessageDialog.assignRandom")} />
                                <Radio value="manual" label={t("groupMessageDialog.assignManual")} />
                              </RadioGroup>
                            </label>
                          </div>
                          <div className="gmt-row gmt-row-2col">
                            <label className="gmt-field gmt-field-check">
                              <Checkbox
                                checked={allowMultiAccount}
                                label={t("groupMessageDialog.allowMultiAccount")}
                                onChange={(_, d) =>
                                  setAllowMultiAccount(!!d.checked)
                                }
                              />
                            </label>
                            <label className="gmt-field">
                              <span className="task-field-label">
                                {t("groupMessageDialog.offlineStrategy")}
                              </span>
                              <select
                                className="task-field-select"
                                value={offlineStrategy}
                                onChange={(e) =>
                                  setOfflineStrategy(
                                    e.target.value as AccountOfflineStrategy,
                                  )
                                }
                              >
                                <option value="pause_group">
                                  {t("groupMessageDialog.offlinePauseGroup")}
                                </option>
                                <option value="failover">{t("groupMessageDialog.offlineFailoverOption")}</option>
                              </select>
                            </label>
                          </div>
                        </div>
                      )}
                    </div>
                    <div className="gmt-block">
                      <div className="gmt-block-head">
                        <h3 className="gmt-block-title">{t("groupMessageDialog.dmReplyMonitor")}</h3>
                        <Checkbox checked={enableDmReply} label={t("groupMessageDialog.enableDmReply")} onChange={(_, d) => setEnableDmReply(!!d.checked)} />
                      </div>
                      {enableDmReply && (
                        <div className="gmt-collapse-body">
                          <div className="gmt-row gmt-row-3col">
                            <label className="gmt-field">
                              <span className="task-field-label">{t("groupMessageDialog.replyMode")}</span>
                              <select className="task-field-select" value={dmReplyMode} onChange={(event) => setDmReplyMode(event.target.value as "manual" | "ai")}>
                                <option value="manual">{t("groupMessageDialog.manualReply")}</option>
                                <option value="ai">{t("groupMessageDialog.aiAutoFollowup")}</option>
                              </select>
                            </label>
                            {dmReplyMode === "ai" && (
                              <label className="gmt-field">
                                <span className="task-field-label">{t("taskDialog.knowledgeSource")}</span>
                                <select className="task-field-select" value={aiKnowledgeBaseSource} onChange={(event) => setAiKnowledgeBaseSource(event.target.value as AiKnowledgeBaseSource)}>
                                  <option value="default">{t("taskDialog.defaultKnowledge")}</option>
                                  <option value="select">{t("taskDialog.selectKnowledge")}</option>
                                  <option value="custom">{t("taskDialog.customKnowledge")}</option>
                                </select>
                              </label>
                            )}
                            {dmReplyMode === "ai" && aiKnowledgeBaseSource === "select" && (
                              <label className="gmt-field">
                                <span className="task-field-label">{t("taskDialog.selectKnowledge")}</span>
                                <select className="task-field-select" value={String(aiKnowledgeBaseId || "")} onChange={(event) => setAiKnowledgeBaseId(event.target.value ? Number(event.target.value) : null)}>
                                  <option value="">{t("taskDialog.chooseKnowledge")}</option>
                                  {knowledgeBases.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                                </select>
                              </label>
                            )}
                            {dmReplyMode === "ai" && (
                              <label className="gmt-field">
                                <span className="task-field-label">{t("taskDialog.safetyMode")}</span>
                                <select className="task-field-select" value={aiFollowupSafetyMode} onChange={(event) => setAiFollowupSafetyMode(event.target.value as AiFollowupSafetyMode)}>
                                  <option value="strict">{t("taskDialog.strict")}</option>
                                  <option value="balanced">{t("taskDialog.balanced")}</option>
                                  <option value="creative">{t("taskDialog.creative")}</option>
                                </select>
                              </label>
                            )}
                          </div>
                          {dmReplyMode === "ai" && aiKnowledgeBaseSource === "custom" && (
                            <textarea className="monitor-task-flat-textarea monitor-task-flat-textarea-compact" placeholder={t("taskDialog.customKnowledgePlaceholder")} value={aiKnowledgeBase} onChange={(event) => setAiKnowledgeBase(event.target.value)} />
                          )}
                          {dmReplyMode === "ai" && (
                            <Input placeholder={t("taskDialog.handoffKeywordsPlaceholder")} value={aiHandoffKeywords} onChange={(_, data) => setAiHandoffKeywords(data.value)} />
                          )}
                        </div>
                      )}
                    </div>
                    <div className="gmt-block">
                      <div className="gmt-block-head">
                        <h3 className="gmt-block-title">
                          {t("groupMessageDialog.messageScripts")} <span className="required-mark">*</span>
                        </h3>
                        <Toolbar
                          className="monitor-task-flat-toolbar"
                          aria-label={t("groupMessageDialog.scriptToolbar")}
                        >
                          <Checkbox
                            checked={templateMode === "rotation"}
                            label={t("groupMessageDialog.rotationMode")}
                            onChange={(_, d) => {
                              if (d.checked) setTemplateMode("rotation");
                            }}
                          />
                          <Checkbox
                            checked={templateMode === "ai"}
                            label={t("groupMessageDialog.aiGenerate")}
                            onChange={(_, d) => {
                              if (d.checked) setTemplateMode("ai");
                            }}
                          />
                          {templateMode === "ai" && (
                            <>
                              <Checkbox
                                checked={enableGroupProfile}
                                label={t("taskDialog.groupProfile")}
                                onChange={(_, d) => {
                                  setEnableGroupProfile(d.checked === true);
                                }}
                              />
                              <Tooltip
                                content={t("taskDialog.groupProfileHelp")}
                                relationship="description"
                              >
                                <button className="task-field-help-button" type="button">
                                  <span className="task-field-help-icon">?</span>
                                </button>
                              </Tooltip>
                              <ToolbarButton
                                onClick={() => void previewAiMessages()}
                              >
                                {t("taskDialog.previewGenerate")}
                              </ToolbarButton>
                            </>
                          )}
                        </Toolbar>
                      </div>
                      <span className="gmt-variable-hint">
                        {t("groupMessageDialog.variableHint", { groupName: "{group_name}", accountName: "{account_name}", date: "{date}", time: "{time}" })}
                      </span>
                      <div className="gmt-content-grid">
                        <div className="gmt-content-left">
                          <textarea
                            className="monitor-task-flat-textarea gmt-content-textarea"
                            placeholder={
                              templateMode === "ai"
                                ? t("groupMessageDialog.aiScriptPlaceholder")
                                : t("groupMessageDialog.rotationPlaceholder")
                            }
                            value={templateMode === "ai" ? aiPrompt : templates}
                            onChange={(e) =>
                              templateMode === "ai"
                                ? setAiPrompt(e.target.value)
                                : setTemplates(e.target.value)
                            }
                          />
                        </div>
                        <div className="gmt-content-right">
                          <div className="gmt-attachment-head">
                            <span className="task-field-label">{t("groupMessageDialog.attachment")}</span>
                            <span className="gmt-attachment-actions">
                              <button
                                className="gmt-link-button"
                                type="button"
                                onClick={() => fileInputRef.current?.click()}
                              >
                                {t("groupMessageDialog.choose")}
                              </button>
                              {selectedAttachment && (
                                <button
                                  className="gmt-link-button gmt-link-danger"
                                  type="button"
                                  onClick={clearAttachment}
                                >
                                  {t("groupMessageDialog.clear")}
                                </button>
                              )}
                            </span>
                          </div>
                          <div className="gmt-attachment-box">
                            {selectedAttachment ? (
                              <span className="group-message-preview-caption">
                                {selectedAttachment.name}
                              </span>
                            ) : (
                              <span className="group-message-empty-hint">
                                {t("groupMessageDialog.noAttachment")}
                              </span>
                            )}
                          </div>
                          <input
                            ref={fileInputRef}
                            accept="*/*"
                            hidden
                            onChange={(e) =>
                              handleAttachmentPick("file", e.target.files)
                            }
                            type="file"
                          />
                        </div>
                      </div>
                    </div>
                    <div className="gmt-block">
                      <button
                        className="gmt-collapse-trigger"
                        type="button"
                        onClick={() => setExpandNote(!expandNote)}
                      >
                        <ChevronIcon expanded={expandNote} />
                        <h3 className="gmt-block-title">{t("groupMessageDialog.note")}</h3>
                        {!expandNote && note && (
                          <span className="gmt-chip-summary">
                            {note.slice(0, 30)}
                            {note.length > 30 ? "..." : ""}
                          </span>
                        )}
                      </button>
                      {expandNote && (
                        <div className="gmt-collapse-body">
                          <textarea
                            className="monitor-task-flat-textarea monitor-task-flat-textarea-compact"
                            placeholder={t("groupMessageDialog.notePlaceholder")}
                            value={note}
                            onChange={(e) => setNote(e.target.value)}
                          />
                        </div>
                      )}
                    </div>
                  </section>
                )}
                {activeTab === "groups" && (
                  <section className="group-message-section group-message-tab-panel group-message-list-panel">
                    <div className="monitor-task-group-toolbar">
                      <Button onClick={() => setGroupImportOpen(true)}>
                        {t("taskDialog.externalImport")}
                      </Button>
                      <Button
                        appearance="secondary"
                        onClick={() => void openResourcePicker()}
                      >
                        {t("taskDialog.chooseFromLibrary")}
                      </Button>
                      <Button
                        appearance="secondary"
                        disabled={!selectedGroupRowCount}
                        onClick={removeSelectedGroupRows}
                      >
                        {t("taskDialog.batchDelete")}
                        {selectedGroupRowCount
                          ? `(${selectedGroupRowCount})`
                          : ""}
                      </Button>
                    </div>
                    <div
                      className={`group-message-data-table gmt-group-table ${assignStrategy === "manual" ? "gmt-group-table-manual" : ""}`}
                    >
                      <div className="group-message-data-table-header">
                        <span className="group-message-selection-cell">
                          <input
                            ref={groupRowSelectAllRef}
                            aria-label={t("taskDialog.selectAllGroups")}
                            checked={allGroupRowsSelected}
                            disabled={groupRows.length === 0}
                            onChange={(e) =>
                              toggleAllGroupRows(e.target.checked)
                            }
                            type="checkbox"
                          />
                        </span>
                        <span>{t("taskDialog.groupLink")}</span>
                        <span>{t("taskDialog.groupName")}</span>
                        <span>{t("taskDialog.members")}</span>
                        <span>{t("taskDialog.status")}</span>
                        <span>{t("groupMessageDialog.sentCount")}</span>
                        <span>{t("groupMessageDialog.failedCount")}</span>
                        <span>{t("groupMessageDialog.lastSentAt")}</span>
                        {assignStrategy === "manual" && <span>{t("groupMessageDialog.manualAccount")}</span>}
                        <span>{t("taskDialog.actions")}</span>
                      </div>
                      <div className="group-message-data-table-body">
                        {groupRows.length === 0 ? (
                          <div className="group-message-data-table-empty">
                            {t("groupMessageDialog.noGroupRows")}
                          </div>
                        ) : (
                          groupRows.map((item, index) => (
                            <div
                              className="group-message-data-table-row"
                              key={item.id}
                            >
                              <span className="group-message-selection-cell">
                                <input
                                  aria-label={t("taskDialog.selectTargetGroup", { name: item.group_name || item.link })}
                                  checked={selectedGroupRowIds.has(item.id)}
                                  onChange={(e) =>
                                    toggleGroupRowSelection(
                                      item.id,
                                      e.target.checked,
                                    )
                                  }
                                  type="checkbox"
                                />
                              </span>
                              <span
                                className="group-message-table-cell-ellipsis"
                                title={item.link}
                              >
                                {item.link}
                              </span>
                              <span
                                className="group-message-table-cell-ellipsis"
                                title={item.group_name}
                              >
                                {item.group_name}
                              </span>
                              <span>{item.member_count || 0}</span>
                              <span>
                                <span
                                  className={`status-chip gmt-group-status-${item.group_status}`}
                                >
                                  {formatGroupStatus(item.group_status, t)}
                                </span>
                              </span>
                              <span>{item.sentCount || "0"}</span>
                              <span>{item.failCount || "0"}</span>
                              <span>{item.lastSentAt || "-"}</span>
                              {assignStrategy === "manual" && (
                                <span>
                                  <select
                                    className="task-field-select gmt-assign-select"
                                    value={String(
                                      item.assigned_account_id || "",
                                    )}
                                    onChange={(e) =>
                                      setGroupRows((c) =>
                                        c.map((r) =>
                                          r.id === item.id
                                            ? {
                                                ...r,
                                                assigned_account_id:
                                                  Number(e.target.value) ||
                                                  undefined,
                                              }
                                            : r,
                                        ),
                                      )
                                    }
                                  >
                                    <option value="">{t("taskDialog.unassigned")}</option>
                                    {selectedAccountIds.map((aid) => {
                                      const a = accounts.find(
                                        (x) => x.id === aid,
                                      );
                                      return (
                                        <option key={aid} value={String(aid)}>
                                          {a?.phone || String(aid)}
                                        </option>
                                      );
                                    })}
                                  </select>
                                </span>
                              )}
                              <div className="group-message-row-actions">
                                <button
                                  className="group-message-table-icon refresh"
                                  disabled={refreshingGroupId === item.id}
                                  onClick={() => void refreshGroup(item, index)}
                                  title={t("taskDialog.refresh")}
                                  type="button"
                                >
                                  <RefreshMiniIcon />
                                </button>
                                <button
                                  className="group-message-table-icon delete"
                                  onClick={() => removeGroupRow(item.id)}
                                  title={t("common.delete")}
                                  type="button"
                                >
                                  <TrashMiniIcon />
                                </button>
                              </div>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  </section>
                )}
                {activeTab === "accounts" && (
                  <section className="group-message-section group-message-tab-panel group-message-list-panel">
                    <div className="group-message-list-actions">
                      <Button
                        appearance="secondary"
                        onClick={openAccountPicker}
                      >
                        {t("taskDialog.chooseAccounts")}
                      </Button>
                    </div>
                    <div className="group-message-data-table gmt-account-table">
                      <div className="group-message-data-table-header">
                        <span>{t("taskDialog.phone")}</span>
                        <span>{t("taskDialog.status")}</span>
                        <span>{t("groupMessageDialog.riskStatus")}</span>
                        <span>{t("groupMessageDialog.sentCount")}</span>
                        <span>{t("groupMessageDialog.failedCount")}</span>
                        <span>{t("groupMessageDialog.lastSentAt")}</span>
                        <span>{t("taskDialog.actions")}</span>
                      </div>
                      <div className="group-message-data-table-body">
                        {accountRows.length === 0 && accountSelectionTouched ? (
                          <div className="group-message-data-table-empty">
                            {t("groupMessageDialog.noAccountRows")}
                          </div>
                        ) : (
                          accountRows.map((item) => (
                            <div
                              className="group-message-data-table-row"
                              key={item.id}
                            >
                              <span
                                className="group-message-table-cell-ellipsis"
                                title={item.phone}
                              >
                                {item.phone}
                              </span>
                              <span>
                                <span
                                  className={`status-chip account-status-${item.status}`}
                                >
                                  {formatAccountStatus(item.status, t)}
                                </span>
                              </span>
                              <span>
                                <span
                                  className={`status-chip gmt-risk-${item.risk_status}`}
                                >
                                  {formatRiskStatus(item.risk_status, t)}
                                </span>
                              </span>
                              <span>{item.sentCount || "0"}</span>
                              <span>{item.failCount || "0"}</span>
                              <span>{item.lastSentAt || "-"}</span>
                              <div className="group-message-row-actions">
                                <button
                                  className="group-message-table-icon delete"
                                  onClick={() => removeAccountRow(item.id)}
                                  title={t("common.delete")}
                                  type="button"
                                >
                                  <TrashMiniIcon />
                                </button>
                              </div>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  </section>
                )}
                {showRecordsTab && activeTab === "records" && (
                  <section className="group-message-section group-message-tab-panel group-message-list-panel">
                    <div className="group-message-list-actions">
                      <select
                        className="task-field-select gmt-record-filter"
                        value={recordFilter}
                        onChange={(e) => setRecordFilter(e.target.value)}
                      >
                        <option value="all">{t("groupMessageDialog.recordAll")}</option>
                        <option value="success">{t("groupMessageDialog.recordSuccess")}</option>
                        <option value="failed">{t("groupMessageDialog.recordFailed")}</option>
                        <option value="skipped">{t("groupMessageDialog.recordSkipped")}</option>
                      </select>
                      <Button
                        appearance="secondary"
                        disabled={
                          !editingTask?.id ||
                          !records.some(
                            (r) => normalizeRecordStatus(r.status) === "failed",
                          )
                        }
                        onClick={() =>
                          editingTask?.id &&
                          onRetryFailedRecords?.(editingTask.id)
                        }
                      >
                        {t("groupMessageDialog.retryAllFailed")}
                      </Button>
                    </div>
                    <div className="group-message-data-table gmt-record-table">
                      <div className="group-message-data-table-header">
                        <span>{t("taskDialog.time")}</span>
                        <span>{t("groupMessageDialog.account")}</span>
                        <span>{t("groupMessageDialog.groupName")}</span>
                        <span>{t("groupMessageDialog.sentContent")}</span>
                        <span>{t("taskDialog.status")}</span>
                        <span>{t("groupMessageDialog.messageIdOrReason")}</span>
                        <span>{t("taskDialog.actions")}</span>
                      </div>
                      <div className="group-message-data-table-body">
                        {filteredRecords.length === 0 ? (
                          <div className="group-message-data-table-empty">
                            {t("groupMessageDialog.noRecords")}
                          </div>
                        ) : (
                          filteredRecords.map((item) => {
                            const status = normalizeRecordStatus(item.status);
                            const messageIdOrReason = item.reason
                              ? localizeGroupMessageRecordReason(item.reason, language, t)
                              : item.error_message
                                ? localizeGroupMessageRecordReason(item.error_message, language, t)
                                : item.tg_message_id || "-";
                            return (
                              <div
                                className="group-message-data-table-row"
                                key={item.id}
                              >
                                <span>{item.time || "-"}</span>
                                <span className="group-message-table-cell-ellipsis">
                                  {item.account_phone || "-"}
                                </span>
                                <span className="group-message-table-cell-ellipsis">
                                  {item.group_name || item.group_link || "-"}
                                </span>
                                <span
                                  className="group-message-table-cell-ellipsis"
                                  title={item.message_text || ""}
                                >
                                  {item.message_text || "-"}
                                </span>
                                <span>
                                  <span
                                    className={`status-chip gmt-record-${status}`}
                                  >
                                    {status === "success"
                                      ? t("groupMessageDialog.recordSuccess")
                                      : status === "failed"
                                        ? t("groupMessageDialog.recordFailed")
                                        : t("groupMessageDialog.recordSkipped")}
                                  </span>
                                </span>
                                <span
                                  className="group-message-table-cell-ellipsis"
                                  title={messageIdOrReason === "-" ? "" : messageIdOrReason}
                                >
                                  {messageIdOrReason}
                                </span>
                                <div className="group-message-row-actions">
                                  {status !== "success" && (
                                    <button
                                      className="gmt-link-button"
                                      onClick={() => onRetryRecord?.(item.id)}
                                      type="button"
                                    >
                                      {t("groupMessageDialog.retry")}
                                    </button>
                                  )}
                                </div>
                              </div>
                            );
                          })
                        )}
                      </div>
                    </div>
                  </section>
                )}
              </div>
            </DialogContent>
            <DialogActions>
              <Button disabled={busy} onClick={onClose}>
                {t("taskDialog.cancel")}
              </Button>
              <Button
                appearance="secondary"
                disabled={busy}
                onClick={() => void save("draft")}
              >
                {saving && !starting ? t("taskDialog.saving") : t("taskDialog.save")}
              </Button>
              <Button
                appearance="primary"
                disabled={busy}
                onClick={handleToggleStatus}
              >
                {statusButtonLabel}
              </Button>
            </DialogActions>
          </DialogBody>
          {groupImportOpen && (
            <div className="task-inline-layer" role="presentation">
              <div
                className="task-inline-backdrop"
                onClick={() => setGroupImportOpen(false)}
              />
              <section
                aria-label={t("taskDialog.importGroupLinks")}
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>{t("taskDialog.importGroupLinks")}</h3>
                </div>
                <div className="task-inline-panel-body">
                  <textarea
                    className="group-message-textarea group-message-import-textarea"
                    placeholder={t("taskDialog.importGroupLinksPlaceholder")}
                    value={groupImportText}
                    onChange={(e) => setGroupImportText(e.target.value)}
                  />
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setGroupImportOpen(false)}>
                    {t("taskDialog.cancel")}
                  </Button>
                  <Button
                    appearance="secondary"
                    onClick={() => setGroupImportText("")}
                  >
                    {t("taskDialog.clear")}
                  </Button>
                  <Button appearance="primary" onClick={applyGroupImport}>
                    {t("taskDialog.import")}
                  </Button>
                </div>
              </section>
            </div>
          )}
          {accountPickerOpen && (
            <div className="task-inline-layer" role="presentation">
              <div
                className="task-inline-backdrop"
                onClick={() => setAccountPickerOpen(false)}
              />
              <section
                aria-label={t("taskDialog.chooseAccounts")}
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>{t("taskDialog.chooseAccounts")}</h3>
                  <select
                    className="task-field-select task-resource-picker-filter"
                    value={accountFilter}
                    onChange={(e) => {
                      setAccountFilter(e.target.value);
                      setAccountPickerPage(1);
                    }}
                  >
                    <option value="all">{t("taskDialog.allFolders")}</option>
                    <option value="none">{t("taskDialog.ungrouped")}</option>
                    {accountGroups.map((g) => (
                      <option key={g.id} value={String(g.id)}>
                        {g.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="task-inline-panel-body">
                  <div className="task-resource-picker-table">
                    <div className="task-resource-picker-header">
                      <span>
                        <input
                          ref={selectAllRef}
                          checked={allVisibleSelected}
                          disabled={filteredAccounts.length === 0}
                          onChange={(e) =>
                            toggleVisibleAccounts(e.target.checked)
                          }
                          type="checkbox"
                        />
                      </span>
                      <span>{t("taskDialog.phone")}</span>
                      <span>{t("taskDialog.status")}</span>
                      <span>{t("taskDialog.group")}</span>
                    </div>
                    <div className="task-resource-picker-body">
                      {gmtPagedAccounts.length === 0 ? (
                        <div className="group-message-data-table-empty">
                          {t("taskDialog.noAccountsInGroup")}
                        </div>
                      ) : (
                        gmtPagedAccounts.map((a) => (
                          <label
                            className="task-resource-picker-row"
                            key={a.id}
                          >
                            <span>
                              <input
                                checked={draftSelectedAccountIds.includes(a.id)}
                                onChange={(e) =>
                                  toggleAccount(a.id, e.target.checked)
                                }
                                type="checkbox"
                              />
                            </span>
                            <span>{a.phone || "-"}</span>
                            <span>{formatAccountStatus(a.status, t)}</span>
                            <span>{a.group_name || t("taskDialog.ungrouped")}</span>
                          </label>
                        ))
                      )}
                    </div>
                  </div>
                  {filteredAccounts.length > GMT_ACCOUNT_PAGE_SIZE && (
                    <div className="task-picker-pagination">
                      <span>
                        {t("taskDialog.pagination", { total: filteredAccounts.length, page: gmtAccountCurrentPage, totalPages: gmtAccountTotalPages })}
                      </span>
                      <div className="task-picker-pagination-actions">
                        <button
                          disabled={gmtAccountCurrentPage <= 1}
                          onClick={() => setAccountPickerPage((v) => v - 1)}
                          type="button"
                        >
                          {t("taskDialog.previousPage")}
                        </button>
                        <button
                          disabled={
                            gmtAccountCurrentPage >= gmtAccountTotalPages
                          }
                          onClick={() => setAccountPickerPage((v) => v + 1)}
                          type="button"
                        >
                          {t("taskDialog.nextPage")}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setAccountPickerOpen(false)}>
                    {t("taskDialog.cancel")}
                  </Button>
                  <Button appearance="primary" onClick={confirmAccountPicker}>
                    {t("taskDialog.confirmSelect")}
                  </Button>
                </div>
              </section>
            </div>
          )}
          {resourcePickerOpen && (
            <div className="task-inline-layer" role="presentation">
              <div
                className="task-inline-backdrop"
                onClick={() => setResourcePickerOpen(false)}
              />
              <section
                aria-label={t("taskDialog.chooseGroupsFromLibrary")}
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>{t("taskDialog.chooseGroupsFromLibrary")}</h3>
                  <select
                    multiple
                    size={1}
                    className="task-field-select task-resource-picker-filter"
                    value={resourcePickerTagFilter}
                    onChange={(event) => {
                      const selected = Array.from(event.target.selectedOptions).map(opt => opt.value);
                      setResourcePickerTagFilter(selected);
                      setResourcePickerPage(1);
                    }}
                    style={{ minWidth: "150px" }}
                  >
                    {resourcePickerTags.map((tag) => (
                      <option key={tag.id} value={String(tag.id)}>
                        {tag.name}
                      </option>
                    ))}
                  </select>
                  <Input
                    className="task-resource-picker-search"
                    placeholder={t("taskDialog.searchLinkName")}
                    value={resourcePickerSearch}
                    onChange={(_, data) => {
                      setResourcePickerSearch(data.value);
                      setResourcePickerPage(1);
                    }}
                  />
                </div>
                <div className="task-inline-panel-body">
                  <div className="task-resource-picker-table task-resource-picker-table-groups">
                    <div className="task-resource-picker-header">
                      <span>
                        <input
                          checked={
                            pagedResourcePickerItems.length > 0 &&
                            pagedResourcePickerItems.every((item) =>
                              resourcePickerSelected.has(item.id),
                            )
                          }
                          onChange={(event) => {
                            const ids = pagedResourcePickerItems.map(
                              (item) => item.id,
                            );
                            setResourcePickerSelected((prev) => {
                              const next = new Set(prev);
                              if (event.target.checked) {
                                for (const id of ids) next.add(id);
                              } else {
                                for (const id of ids) next.delete(id);
                              }
                              return next;
                            });
                          }}
                          type="checkbox"
                        />
                      </span>
                      <span>{t("taskDialog.link")}</span>
                      <span>{t("taskDialog.name")}</span>
                      <span>{t("taskDialog.language")}</span>
                      <span>{t("taskDialog.members")}</span>
                    </div>
                    <div className="task-resource-picker-body">
                      {pagedResourcePickerItems.length === 0 ? (
                        <div className="group-message-data-table-empty">
                          {t("taskDialog.noGroupResources")}
                        </div>
                      ) : (
                        pagedResourcePickerItems.map((item) => (
                          <label
                            className="task-resource-picker-row"
                            key={item.id}
                          >
                            <span>
                              <input
                                checked={resourcePickerSelected.has(item.id)}
                                onChange={(event) =>
                                  setResourcePickerSelected((prev) => {
                                    const next = new Set(prev);
                                    if (event.target.checked) next.add(item.id);
                                    else next.delete(item.id);
                                    return next;
                                  })
                                }
                                type="checkbox"
                              />
                            </span>
                            <span className="task-resource-picker-link">
                              {item.display_link || item.link}
                            </span>
                            <span>
                              {item.title ||
                                inferGroupName(item.display_link || item.link, t("taskDialog.unnamedGroup"))}
                            </span>
                            <span
                              className="group-message-table-cell-ellipsis"
                              title={item.language || ""}
                            >
                              {item.language || "-"}
                            </span>
                            <span>{item.member_count || 0}</span>
                          </label>
                        ))
                      )}
                    </div>
                  </div>
                  {filteredResourcePickerItems.length >
                    RESOURCE_PICKER_PAGE_SIZE && (
                    <div className="task-picker-pagination">
                      <span>
                        {t("taskDialog.pagination", { total: filteredResourcePickerItems.length, page: resourcePickerCurrentPage, totalPages: resourcePickerTotalPages })}
                      </span>
                      <div className="task-picker-pagination-actions">
                        <button
                          disabled={resourcePickerCurrentPage <= 1}
                          onClick={() => setResourcePickerPage((v) => v - 1)}
                          type="button"
                        >
                          {t("taskDialog.previousPage")}
                        </button>
                        <button
                          disabled={
                            resourcePickerCurrentPage >=
                            resourcePickerTotalPages
                          }
                          onClick={() => setResourcePickerPage((v) => v + 1)}
                          type="button"
                        >
                          {t("taskDialog.nextPage")}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setResourcePickerOpen(false)}>
                    {t("taskDialog.cancel")}
                  </Button>
                  <Button appearance="primary" onClick={confirmResourcePicker}>
                    {t("groupMessageDialog.addTargetGroups")}
                  </Button>
                </div>
              </section>
            </div>
          )}
          {previewOpen && (
            <div className="task-inline-layer" role="presentation">
              <div
                className="task-inline-backdrop"
                onClick={() => setPreviewOpen(false)}
              />
              <section
                aria-label={t("taskDialog.previewGenerate")}
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>{t("taskDialog.previewGenerate")}</h3>
                </div>
                <div className="task-inline-panel-body">
                  <div className="group-message-preview-list">
                    {previewLoading ? (
                      <div className="group-message-preview-item">
                        {t("groupMessageDialog.previewGenerating")}
                      </div>
                    ) : previewError ? (
                      <div className="group-message-preview-item">
                        {previewError}
                      </div>
                    ) : previewItems.length ? (
                      previewItems.map((item, index) => (
                        <div
                          className="group-message-preview-item"
                          key={`${index}-${item}`}
                        >
                          {index + 1}. {item}
                        </div>
                      ))
                    ) : (
                      <div className="group-message-preview-item">
                        {t("taskDialog.noPreview")}
                      </div>
                    )}
                  </div>
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setPreviewOpen(false)}>{t("taskDialog.close")}</Button>
                  <Button
                    appearance="primary"
                    disabled={previewLoading}
                    onClick={() => void previewAiMessages()}
                  >
                    {t("taskDialog.regenerate")}
                  </Button>
                </div>
              </section>
            </div>
          )}
          {confirmOpen && (
            <div className="task-inline-layer" role="presentation">
              <div
                className="task-inline-backdrop"
                onClick={() => setConfirmOpen(false)}
              />
              <section
                aria-label={t("groupMessageDialog.confirmStartAria")}
                className="task-inline-panel"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>{t("groupMessageDialog.confirmStartTitle")}</h3>
                </div>
                <div className="task-inline-panel-body">
                  <div className="gmt-confirm-body">
                    <p>{t("groupMessageDialog.confirmName", { name: taskName || t("groupMessageDialog.unnamed") })}</p>
                    <p>{t("groupMessageDialog.confirmGroups", { count: groupCount })}</p>
                    <p>{t("groupMessageDialog.confirmAccounts", { count: accountCount })}</p>
                    <p>{t("groupMessageDialog.confirmAssign", { value: assignSummary })}</p>
                    <p>
                      {t("groupMessageDialog.confirmSchedule", {
                        value: scheduleMode === "immediate"
                          ? t("groupMessageDialog.immediate")
                          : scheduleMode === "scheduled"
                            ? t("groupMessageDialog.scheduledAt", { time: scheduledAt })
                            : t("groupMessageDialog.recurringEvery", { minutes: recurringMinutes }),
                      })}
                    </p>
                    <p>
                      {t("groupMessageDialog.confirmVolume", { count: messagesPerGroup, dedupe: dedupePerGroup ? t("groupMessageDialog.noDuplicate") : "" })}
                    </p>
                    <p>{t("groupMessageDialog.confirmFailure", { count: retryMax })}</p>
                    <p>
                      {t("groupMessageDialog.confirmWindow", { start: activeWindowStart, end: activeWindowEnd })}
                    </p>
                    <p className="gmt-confirm-warning">
                      {t("groupMessageDialog.confirmWarning")}
                    </p>
                  </div>
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setConfirmOpen(false)}>{t("taskDialog.cancel")}</Button>
                  <Button
                    appearance="primary"
                    disabled={busy}
                    onClick={() => void handleConfirmStart()}
                  >
                    {t("groupMessageDialog.confirmStart")}
                  </Button>
                </div>
              </section>
            </div>
          )}
        </DialogSurface>
      </Dialog>
    </>
  );
}
