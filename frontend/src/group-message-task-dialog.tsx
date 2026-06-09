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
  id: number;
  time?: string;
  account_phone?: string;
  group_name?: string;
  group_link?: string;
  message_text?: string;
  status: string;
  reason?: string;
  error_message?: string;
  tg_message_id?: string;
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
function inferGroupName(groupLink: string) {
  const cleaned = normalizeGroupLink(groupLink);
  return cleaned || "未命名群";
}
function formatAccountStatus(status?: string) {
  const labels: Record<string, string> = {
    online: "在线",
    offline: "离线",
    validating: "验证中",
    connecting: "连接中",
    disconnecting: "断开中",
    imported: "已导入",
    valid: "可用",
    authorized: "已授权",
    exception: "异常",
    frozen: "冻结",
    session_limited: "已登录受限",
    session_revoked: "Session作废",
    session_unauthorized: "未授权",
    invalid: "不可用",
  };
  return labels[(status || "offline").trim()] || status || "未知";
}
function formatRiskStatus(status?: string) {
  const labels: Record<string, string> = {
    available: "可用",
    floodwait_30s: "FloodWait 30s",
    daily_exhausted: "当日已用尽",
    paused: "已暂停",
  };
  return labels[status || "available"] || status || "可用";
}
function formatGroupStatus(status?: string) {
  const labels: Record<string, string> = {
    joined: "已加群",
    can_send: "可发言",
    read_only: "只读",
    not_joined: "未加群",
    muted: "已禁言",
    not_found: "不存在",
    paid_only: "付费群",
    invalid: "链接错误",
    pending_approval: "待审批",
    in_group: "已加群",
    sent: "已发送",
    failed: "失败",
    skipped: "已跳过",
    exception: "异常",
  };
  return labels[status || "not_joined"] || status || "未知";
}
function sortIdsByAccountOrder(accounts: Account[], ids: number[]) {
  const order = new Map(accounts.map((account, index) => [account.id, index]));
  return Array.from(new Set(ids))
    .filter((id) => accounts.some((account) => account.id === id))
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
      category_id?: number | null;
    }>
  >([]);
  const [resourcePickerSearch, setResourcePickerSearch] = useState("");
  const [resourcePickerCategory, setResourcePickerCategory] = useState("");
  const [resourcePickerCategories, setResourcePickerCategories] = useState<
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
    if (resourcePickerCategory)
      list = list.filter(
        (item) => String(item.category_id ?? "") === resourcePickerCategory,
      );
    const term = resourcePickerSearch.trim().toLowerCase();
    if (term)
      list = list.filter(
        (item) =>
          (item.display_link || item.link || "").toLowerCase().includes(term) ||
          (item.title || "").toLowerCase().includes(term),
      );
    return list;
  }, [resourcePickerItems, resourcePickerSearch, resourcePickerCategory]);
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
    setResourcePickerCategory("");
    setResourcePickerCategories([]);
    setResourcePickerSelected(new Set());
    setResourcePickerPage(1);
    setSelectedGroupRowIds(new Set());
    setAccountPickerOpen(false);
    setAccountFilter("all");
    setValidationError("");
    const groups = (editingTask?.task_groups || []).map((group, index) => ({
      id: index + 1,
      link: group.group_link,
      group_name: group.group_name || inferGroupName(group.group_link),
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
          group_name: inferGroupName(l),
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
    setResourcePickerCategory("");
    setResourcePickerSelected(new Set());
    setResourcePickerPage(1);
    try {
      const [resResponse, catResponse] = await Promise.all([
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
      if (catResponse.ok) {
        const data = (await catResponse.json()) as {
          items: Array<{ id: number; name: string }>;
        };
        setResourcePickerCategories(data.items || []);
      }
    } catch {
      setResourcePickerItems([]);
      setResourcePickerCategories([]);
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
          item.title || inferGroupName(item.display_link || item.link),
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
        group_name: group.group_name.trim() || inferGroupName(group.link),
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
      if (!key) return fail("存在无效的群链接");
      if (normalized.has(key)) return fail("目标群链接重复，请去重后保存");
      normalized.add(key);
    }
    if (!taskName.trim()) return fail("任务名称为必填项");
    if (strictValidation) {
      if (scheduleMode === "scheduled" && !scheduledAt)
        return fail("定时发送必须填写发送时间");
      if (scheduleMode === "recurring" && endCondition === "until" && !endUntil)
        return fail("周期任务按结束时间停止时必须填写结束时间");
      if (templateMode === "rotation" && splitLines(templates).length === 0)
        return fail("请至少填写一条消息话术");
      if (templateMode === "ai" && !aiPrompt.trim())
        return fail("AI 生成模式必须填写提示词");
      if (cleanGroups.length === 0) return fail("请至少添加 1 个目标任务群");
      if (selectedAccountIds.length === 0) return fail("请至少选择 1 个任务账号");
      if (
        assignStrategy === "manual" &&
        cleanGroups.some((group) => !group.assigned_account_id)
      )
        return fail("指定绑定模式下每个目标群都必须选择账号");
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
      if (!onPreviewAi) throw new Error("AI 预览接口未接入");
      const items = await onPreviewAi(
        aiPrompt,
        groupRows
          .slice(0, 3)
          .map((group) => ({
            group_name: group.group_name,
            group_link: group.link,
          })),
      );
      if (!items.length) setPreviewError("AI 未返回可用群发话术");
      setPreviewItems(items);
    } catch (exc) {
      setPreviewError(exc instanceof Error ? exc.message : "AI 群发预览失败");
    } finally {
      setPreviewLoading(false);
    }
  }

  const volumeSummary = `每群 ${messagesPerGroup} 条${dedupePerGroup ? " · 同任务内不重复" : ""}`;
  const failureSummary = `重试 ${retryMax} 次 · 遇 FloodWait ${floodwaitStrategy === "respect" ? "等待" : floodwaitStrategy === "skip" ? "跳过" : "暂停任务"} · 未加群${notInGroupStrategy === "auto_join" ? "自动加入" : notInGroupStrategy === "skip" ? "跳过" : "失败"}`;
  const assignSummary = `${assignStrategy === "even" ? "均分" : assignStrategy === "round_robin" ? "轮转" : assignStrategy === "random" ? "随机" : "指定绑定"} · ${allowMultiAccount ? "多账号同群" : "单群单账号"} · 失联${offlineStrategy === "pause_group" ? "暂停" : "顶替"}`;
  const busy = saving || starting || statusChanging;
  const statusButtonLabel = editingTask?.id
    ? editingTask.status === "running"
      ? statusChanging ? "停止中..." : "停止"
      : statusChanging ? "启动中..." : "启动"
    : starting ? "启动中..." : "启动";
  const showRecordsTab = Boolean(editingTask?.id);

  return (
    <>
      <Dialog open={open}>
        <DialogSurface className="group-message-dialog-surface">
          <DialogBody className="group-message-dialog-body">
            <DialogTitle>
              {editingTask ? "编辑批量群组信息" : "批量群组信息"}
            </DialogTitle>
            <DialogContent className="group-message-dialog-content gmt-dialog-content-fixed">
              <TabList
                className="group-message-tab-list"
                selectedValue={activeTab}
                onTabSelect={(_, data) => setActiveTab(data.value as DialogTab)}
              >
                <Tab value="basic">任务基本信息</Tab>
                <Tab value="groups">目标任务群（{groupCount}）</Tab>
                <Tab value="accounts">任务账号（{accountCount}）</Tab>
                {showRecordsTab && (
                  <Tab value="records">发送记录（{records.length}）</Tab>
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
                          任务名称 <span className="required-mark">*</span>
                        </span>
                        <Input
                          className="task-field-input"
                          placeholder="请输入任务名称"
                          value={taskName}
                          onChange={(_, d) => setTaskName(d.value)}
                        />
                      </label>
                    </div>
                    <div className="gmt-block">
                      <div className="gmt-block-head">
                        <h3 className="gmt-block-title">调度</h3>
                      </div>
                      <div className="gmt-row">
                        <label className="gmt-field">
                          <span className="task-field-label">调度方式</span>
                          <RadioGroup
                            layout="horizontal"
                            value={scheduleMode}
                            onChange={(_, d) =>
                              setScheduleMode(d.value as ScheduleMode)
                            }
                          >
                            <Radio value="immediate" label="立即发送" />
                            <Radio value="scheduled" label="定时发送" />
                            <Radio value="recurring" label="周期发送" />
                          </RadioGroup>
                        </label>
                      </div>
                      {scheduleMode === "scheduled" && (
                        <div className="gmt-row">
                          <label className="gmt-field">
                            <span className="task-field-label">发送时间</span>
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
                            <span className="task-field-label">周期类型</span>
                            <select
                              className="task-field-select"
                              value={recurringType}
                              onChange={(e) =>
                                setRecurringType(
                                  e.target.value as "daily" | "weekly",
                                )
                              }
                            >
                              <option value="daily">每天</option>
                              <option value="weekly">每周</option>
                            </select>
                          </label>
                          <label className="gmt-field">
                            <span className="task-field-label">
                              每隔（分钟）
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
                            <span className="task-field-label">结束条件</span>
                            <select
                              className="task-field-select"
                              value={endCondition}
                              onChange={(e) =>
                                setEndCondition(e.target.value as EndCondition)
                              }
                            >
                              <option value="never">永不</option>
                              <option value="until">指定结束时间</option>
                              <option value="rounds">发送 N 轮</option>
                            </select>
                          </label>
                        </div>
                      )}
                      {scheduleMode === "recurring" &&
                        endCondition === "until" && (
                          <div className="gmt-row">
                            <label className="gmt-field">
                              <span className="task-field-label">结束时间</span>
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
                              <span className="task-field-label">发送轮数</span>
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
                          <span className="task-field-label">生效时段起</span>
                          <Input
                            type="time"
                            className="task-field-input"
                            value={activeWindowStart}
                            onChange={(_, d) => setActiveWindowStart(d.value)}
                          />
                        </label>
                        <label className="gmt-field">
                          <span className="task-field-label">生效时段止</span>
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
                        <h3 className="gmt-block-title">发送量</h3>
                        <span className="gmt-chip-summary">
                          {volumeSummary}
                        </span>
                      </button>
                      {expandVolume && (
                        <div className="gmt-collapse-body">
                          <div className="gmt-row gmt-row-3col">
                            <label className="gmt-field">
                              <span className="task-field-label">
                                每群每轮发送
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
                                同群消息间隔（秒）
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
                                label="同一群在本任务内不重复发送"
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
                        <h3 className="gmt-block-title">失败处理</h3>
                        <span className="gmt-chip-summary">
                          {failureSummary}
                        </span>
                      </button>
                      {expandFailure && (
                        <div className="gmt-collapse-body">
                          <div className="gmt-row gmt-row-3col">
                            <label className="gmt-field">
                              <span className="task-field-label">
                                失败重试次数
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
                                重试间隔（秒）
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
                                连续失败暂停阈值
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
                                触发 FloodWait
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
                                <option value="respect">按返回时间等待</option>
                                <option value="skip">跳过该账号本轮</option>
                                <option value="pause_task">暂停整个任务</option>
                              </select>
                            </label>
                            <label className="gmt-field">
                              <span className="task-field-label">
                                账号未加群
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
                                  尝试自动加群一次
                                </option>
                                <option value="skip">跳过</option>
                                <option value="fail">直接失败</option>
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
                        <h3 className="gmt-block-title">账号分配</h3>
                        <span className="gmt-chip-summary">
                          {assignSummary}
                        </span>
                      </button>
                      {expandAssign && (
                        <div className="gmt-collapse-body">
                          <div className="gmt-row">
                            <label className="gmt-field">
                              <span className="task-field-label">分配策略</span>
                              <RadioGroup
                                layout="horizontal"
                                value={assignStrategy}
                                onChange={(_, d) =>
                                  setAssignStrategy(d.value as AssignStrategy)
                                }
                              >
                                <Radio value="even" label="均分" />
                                <Radio value="round_robin" label="轮转" />
                                <Radio value="random" label="随机" />
                                <Radio value="manual" label="指定绑定" />
                              </RadioGroup>
                            </label>
                          </div>
                          <div className="gmt-row gmt-row-2col">
                            <label className="gmt-field gmt-field-check">
                              <Checkbox
                                checked={allowMultiAccount}
                                label="允许同一群多账号发送"
                                onChange={(_, d) =>
                                  setAllowMultiAccount(!!d.checked)
                                }
                              />
                            </label>
                            <label className="gmt-field">
                              <span className="task-field-label">
                                账号失联策略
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
                                  暂停其负责的群
                                </option>
                                <option value="failover">自动顶替</option>
                              </select>
                            </label>
                          </div>
                        </div>
                      )}
                    </div>
                    <div className="gmt-block">
                      <div className="gmt-block-head">
                        <h3 className="gmt-block-title">私聊回复监听</h3>
                        <Checkbox checked={enableDmReply} label="监听私聊回复" onChange={(_, d) => setEnableDmReply(!!d.checked)} />
                      </div>
                      {enableDmReply && (
                        <div className="gmt-collapse-body">
                          <div className="gmt-row gmt-row-3col">
                            <label className="gmt-field">
                              <span className="task-field-label">回复模式</span>
                              <select className="task-field-select" value={dmReplyMode} onChange={(event) => setDmReplyMode(event.target.value as "manual" | "ai")}>
                                <option value="manual">人工回复</option>
                                <option value="ai">AI 自动续聊</option>
                              </select>
                            </label>
                            {dmReplyMode === "ai" && (
                              <label className="gmt-field">
                                <span className="task-field-label">知识库来源</span>
                                <select className="task-field-select" value={aiKnowledgeBaseSource} onChange={(event) => setAiKnowledgeBaseSource(event.target.value as AiKnowledgeBaseSource)}>
                                  <option value="default">使用默认知识库</option>
                                  <option value="select">选择已有知识库</option>
                                  <option value="custom">为此任务单独填写</option>
                                </select>
                              </label>
                            )}
                            {dmReplyMode === "ai" && aiKnowledgeBaseSource === "select" && (
                              <label className="gmt-field">
                                <span className="task-field-label">选择知识库</span>
                                <select className="task-field-select" value={String(aiKnowledgeBaseId || "")} onChange={(event) => setAiKnowledgeBaseId(event.target.value ? Number(event.target.value) : null)}>
                                  <option value="">请选择</option>
                                  {knowledgeBases.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                                </select>
                              </label>
                            )}
                            {dmReplyMode === "ai" && (
                              <label className="gmt-field">
                                <span className="task-field-label">安全模式</span>
                                <select className="task-field-select" value={aiFollowupSafetyMode} onChange={(event) => setAiFollowupSafetyMode(event.target.value as AiFollowupSafetyMode)}>
                                  <option value="strict">严格</option>
                                  <option value="balanced">平衡</option>
                                  <option value="creative">创意</option>
                                </select>
                              </label>
                            )}
                          </div>
                          {dmReplyMode === "ai" && aiKnowledgeBaseSource === "custom" && (
                            <textarea className="monitor-task-flat-textarea monitor-task-flat-textarea-compact" placeholder="填写本发群任务专用产品资料、价格规则、联系方式、禁答规则等。" value={aiKnowledgeBase} onChange={(event) => setAiKnowledgeBase(event.target.value)} />
                          )}
                          {dmReplyMode === "ai" && (
                            <Input placeholder="转人工关键词，可用逗号分隔，例如：价格,合同,发票,退款" value={aiHandoffKeywords} onChange={(_, data) => setAiHandoffKeywords(data.value)} />
                          )}
                        </div>
                      )}
                    </div>
                    <div className="gmt-block">
                      <div className="gmt-block-head">
                        <h3 className="gmt-block-title">
                          消息话术 <span className="required-mark">*</span>
                        </h3>
                        <Toolbar
                          className="monitor-task-flat-toolbar"
                          aria-label="消息话术工具栏"
                        >
                          <Checkbox
                            checked={templateMode === "rotation"}
                            label="多条轮换"
                            onChange={(_, d) => {
                              if (d.checked) setTemplateMode("rotation");
                            }}
                          />
                          <Checkbox
                            checked={templateMode === "ai"}
                            label="AI生成"
                            onChange={(_, d) => {
                              if (d.checked) setTemplateMode("ai");
                            }}
                          />
                          {templateMode === "ai" && (
                            <>
                              <Checkbox
                                checked={enableGroupProfile}
                                label="识别群组画像"
                                onChange={(_, d) => {
                                  setEnableGroupProfile(d.checked === true);
                                }}
                              />
                              <Tooltip
                                content="AI会先分析群聊天记录，识别群风格（技术讨论/灰产广告/跨境电商等），然后生成更贴合群氛围的话术"
                                relationship="description"
                              >
                                <button className="task-field-help-button" type="button">
                                  <span className="task-field-help-icon">?</span>
                                </button>
                              </Tooltip>
                              <ToolbarButton
                                onClick={() => void previewAiMessages()}
                              >
                                预览生成效果
                              </ToolbarButton>
                            </>
                          )}
                        </Toolbar>
                      </div>
                      <span className="gmt-variable-hint">
                        AI 模式会调用设置中的 AI API
                        逐群生成；轮换模式支持变量：{"{group_name}"}{" "}
                        {"{account_name}"} {"{date}"} {"{time}"}
                      </span>
                      <div className="gmt-content-grid">
                        <div className="gmt-content-left">
                          <textarea
                            className="monitor-task-flat-textarea gmt-content-textarea"
                            placeholder={
                              templateMode === "ai"
                                ? "填写 AI 生成要求，例如：结合群名写一条自然、不硬广的活动提醒"
                                : "每行一条候选话术，发送时轮换选用"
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
                            <span className="task-field-label">图片或文件</span>
                            <span className="gmt-attachment-actions">
                              <button
                                className="gmt-link-button"
                                type="button"
                                onClick={() => fileInputRef.current?.click()}
                              >
                                选择
                              </button>
                              {selectedAttachment && (
                                <button
                                  className="gmt-link-button gmt-link-danger"
                                  type="button"
                                  onClick={clearAttachment}
                                >
                                  清除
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
                                暂无附件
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
                        <h3 className="gmt-block-title">任务备注</h3>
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
                            placeholder="选填，给运营留个说明"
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
                        外部导入
                      </Button>
                      <Button
                        appearance="secondary"
                        onClick={() => void openResourcePicker()}
                      >
                        从库里选择
                      </Button>
                      <Button
                        appearance="secondary"
                        disabled={!selectedGroupRowCount}
                        onClick={removeSelectedGroupRows}
                      >
                        批量删除
                        {selectedGroupRowCount
                          ? `（${selectedGroupRowCount}）`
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
                            aria-label="全选目标任务群"
                            checked={allGroupRowsSelected}
                            disabled={groupRows.length === 0}
                            onChange={(e) =>
                              toggleAllGroupRows(e.target.checked)
                            }
                            type="checkbox"
                          />
                        </span>
                        <span>群链接</span>
                        <span>群名称</span>
                        <span>成员数</span>
                        <span>状态</span>
                        <span>已发数</span>
                        <span>失败数</span>
                        <span>最后发送时间</span>
                        {assignStrategy === "manual" && <span>指定账号</span>}
                        <span>操作</span>
                      </div>
                      <div className="group-message-data-table-body">
                        {groupRows.length === 0 ? (
                          <div className="group-message-data-table-empty">
                            暂无群数据，点击“外部导入”或“从库里选择”添加。
                          </div>
                        ) : (
                          groupRows.map((item, index) => (
                            <div
                              className="group-message-data-table-row"
                              key={item.id}
                            >
                              <span className="group-message-selection-cell">
                                <input
                                  aria-label={`选择目标任务群 ${item.group_name || item.link}`}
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
                                  {formatGroupStatus(item.group_status)}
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
                                    <option value="">未分配</option>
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
                                  title="刷新"
                                  type="button"
                                >
                                  <RefreshMiniIcon />
                                </button>
                                <button
                                  className="group-message-table-icon delete"
                                  onClick={() => removeGroupRow(item.id)}
                                  title="删除"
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
                        选择账号
                      </Button>
                    </div>
                    <div className="group-message-data-table gmt-account-table">
                      <div className="group-message-data-table-header">
                        <span>手机号</span>
                        <span>状态</span>
                        <span>风控状态</span>
                        <span>已发数</span>
                        <span>失败数</span>
                        <span>最后发送时间</span>
                        <span>操作</span>
                      </div>
                      <div className="group-message-data-table-body">
                        {accountRows.length === 0 && accountSelectionTouched ? (
                          <div className="group-message-data-table-empty">
                            暂无账号数据，点击“选择账号”添加。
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
                                  {formatAccountStatus(item.status)}
                                </span>
                              </span>
                              <span>
                                <span
                                  className={`status-chip gmt-risk-${item.risk_status}`}
                                >
                                  {formatRiskStatus(item.risk_status)}
                                </span>
                              </span>
                              <span>{item.sentCount || "0"}</span>
                              <span>{item.failCount || "0"}</span>
                              <span>{item.lastSentAt || "-"}</span>
                              <div className="group-message-row-actions">
                                <button
                                  className="group-message-table-icon delete"
                                  onClick={() => removeAccountRow(item.id)}
                                  title="删除"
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
                        <option value="all">全部</option>
                        <option value="success">成功</option>
                        <option value="failed">失败</option>
                        <option value="skipped">跳过</option>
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
                        全部重发失败项
                      </Button>
                    </div>
                    <div className="group-message-data-table gmt-record-table">
                      <div className="group-message-data-table-header">
                        <span>时间</span>
                        <span>账号</span>
                        <span>群名</span>
                        <span>发送内容</span>
                        <span>状态</span>
                        <span>消息ID / 失败原因</span>
                        <span>操作</span>
                      </div>
                      <div className="group-message-data-table-body">
                        {filteredRecords.length === 0 ? (
                          <div className="group-message-data-table-empty">
                            任务启动后将在此处显示发送记录
                          </div>
                        ) : (
                          filteredRecords.map((item) => {
                            const status = normalizeRecordStatus(item.status);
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
                                      ? "成功"
                                      : status === "failed"
                                        ? "失败"
                                        : "跳过"}
                                  </span>
                                </span>
                                <span
                                  className="group-message-table-cell-ellipsis"
                                  title={
                                    item.reason ||
                                    item.error_message ||
                                    item.tg_message_id ||
                                    ""
                                  }
                                >
                                  {item.reason ||
                                    item.error_message ||
                                    item.tg_message_id ||
                                    "-"}
                                </span>
                                <div className="group-message-row-actions">
                                  {status !== "success" && (
                                    <button
                                      className="gmt-link-button"
                                      onClick={() => onRetryRecord?.(item.id)}
                                      type="button"
                                    >
                                      重发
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
                取消
              </Button>
              <Button
                appearance="secondary"
                disabled={busy}
                onClick={() => void save("draft")}
              >
                {saving && !starting ? "保存中..." : "保存"}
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
                aria-label="批量导入群链接"
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>批量导入群链接</h3>
                </div>
                <div className="task-inline-panel-body">
                  <textarea
                    className="group-message-textarea group-message-import-textarea"
                    placeholder="每行一条群链接"
                    value={groupImportText}
                    onChange={(e) => setGroupImportText(e.target.value)}
                  />
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setGroupImportOpen(false)}>
                    取消
                  </Button>
                  <Button
                    appearance="secondary"
                    onClick={() => setGroupImportText("")}
                  >
                    清空
                  </Button>
                  <Button appearance="primary" onClick={applyGroupImport}>
                    导入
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
                aria-label="选择账号"
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>选择账号</h3>
                  <select
                    className="task-field-select task-resource-picker-filter"
                    value={accountFilter}
                    onChange={(e) => {
                      setAccountFilter(e.target.value);
                      setAccountPickerPage(1);
                    }}
                  >
                    <option value="all">全部目录</option>
                    <option value="none">未分组</option>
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
                      <span>手机号</span>
                      <span>状态</span>
                      <span>所在组</span>
                    </div>
                    <div className="task-resource-picker-body">
                      {gmtPagedAccounts.length === 0 ? (
                        <div className="group-message-data-table-empty">
                          该分组下没有账号。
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
                            <span>{formatAccountStatus(a.status)}</span>
                            <span>{a.group_name || "未分组"}</span>
                          </label>
                        ))
                      )}
                    </div>
                  </div>
                  {filteredAccounts.length > GMT_ACCOUNT_PAGE_SIZE && (
                    <div className="task-picker-pagination">
                      <span>
                        {filteredAccounts.length} 条 · 第{" "}
                        {gmtAccountCurrentPage}/{gmtAccountTotalPages} 页
                      </span>
                      <div className="task-picker-pagination-actions">
                        <button
                          disabled={gmtAccountCurrentPage <= 1}
                          onClick={() => setAccountPickerPage((v) => v - 1)}
                          type="button"
                        >
                          上一页
                        </button>
                        <button
                          disabled={
                            gmtAccountCurrentPage >= gmtAccountTotalPages
                          }
                          onClick={() => setAccountPickerPage((v) => v + 1)}
                          type="button"
                        >
                          下一页
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setAccountPickerOpen(false)}>
                    取消
                  </Button>
                  <Button appearance="primary" onClick={confirmAccountPicker}>
                    确认选择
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
                aria-label="从库里选择群"
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>从库里选择群</h3>
                  <select
                    className="task-field-select task-resource-picker-filter"
                    value={resourcePickerCategory}
                    onChange={(event) => {
                      setResourcePickerCategory(event.target.value);
                      setResourcePickerPage(1);
                    }}
                  >
                    <option value="">全部分类</option>
                    {resourcePickerCategories.map((cat) => (
                      <option key={cat.id} value={String(cat.id)}>
                        {cat.name}
                      </option>
                    ))}
                  </select>
                  <Input
                    className="task-resource-picker-search"
                    placeholder="搜索链接/名称"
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
                      <span>链接</span>
                      <span>名称</span>
                      <span>语言</span>
                      <span>成员数</span>
                    </div>
                    <div className="task-resource-picker-body">
                      {pagedResourcePickerItems.length === 0 ? (
                        <div className="group-message-data-table-empty">
                          没有找到群资源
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
                                inferGroupName(item.display_link || item.link)}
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
                        {filteredResourcePickerItems.length} 条 · 第{" "}
                        {resourcePickerCurrentPage}/{resourcePickerTotalPages}{" "}
                        页
                      </span>
                      <div className="task-picker-pagination-actions">
                        <button
                          disabled={resourcePickerCurrentPage <= 1}
                          onClick={() => setResourcePickerPage((v) => v - 1)}
                          type="button"
                        >
                          上一页
                        </button>
                        <button
                          disabled={
                            resourcePickerCurrentPage >=
                            resourcePickerTotalPages
                          }
                          onClick={() => setResourcePickerPage((v) => v + 1)}
                          type="button"
                        >
                          下一页
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setResourcePickerOpen(false)}>
                    取消
                  </Button>
                  <Button appearance="primary" onClick={confirmResourcePicker}>
                    加入目标群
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
                aria-label="预览生成效果"
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>预览生成效果</h3>
                </div>
                <div className="task-inline-panel-body">
                  <div className="group-message-preview-list">
                    {previewLoading ? (
                      <div className="group-message-preview-item">
                        正在调用 AI 生成...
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
                        暂无预览结果
                      </div>
                    )}
                  </div>
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setPreviewOpen(false)}>关闭</Button>
                  <Button
                    appearance="primary"
                    disabled={previewLoading}
                    onClick={() => void previewAiMessages()}
                  >
                    重新生成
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
                aria-label="确认启动"
                className="task-inline-panel"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>即将启动群发任务</h3>
                </div>
                <div className="task-inline-panel-body">
                  <div className="gmt-confirm-body">
                    <p>· 任务名称：{taskName || "（未填写）"}</p>
                    <p>· 目标群数：{groupCount} 个</p>
                    <p>· 使用账号：{accountCount} 个</p>
                    <p>· 分配策略：{assignSummary}</p>
                    <p>
                      · 调度方式：
                      {scheduleMode === "immediate"
                        ? "立即发送"
                        : scheduleMode === "scheduled"
                          ? `定时 ${scheduledAt}`
                          : `周期 每${recurringMinutes}分钟`}
                    </p>
                    <p>
                      · 单群发送：{messagesPerGroup} 条 / 轮
                      {dedupePerGroup ? " · 不重复" : ""}
                    </p>
                    <p>· 失败处理：重试 {retryMax} 次</p>
                    <p>
                      · 生效时段：{activeWindowStart} - {activeWindowEnd}
                    </p>
                    <p className="gmt-confirm-warning">
                      群发为高风险操作，请确认账号风控配置已就绪。
                    </p>
                  </div>
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setConfirmOpen(false)}>取消</Button>
                  <Button
                    appearance="primary"
                    disabled={busy}
                    onClick={() => void handleConfirmStart()}
                  >
                    确认启动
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
