import { useEffect, useMemo, useState } from "react";
import {
  Button,
  Checkbox,
  Combobox,
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogSurface,
  DialogTitle,
  Input,
  Option,
  Tab,
  TabList,
} from "@fluentui/react-components";
import { useI18n } from "./i18n";

type Account = {
  id: number;
  group_id: number | null;
  phone: string;
  display_name: string;
  group_name: string;
  status?: string;
};
type AccountGroup = { id: number; name: string };
type DialogTab = "basic" | "contacts" | "accounts";
type TargetKind = "group" | "channel";
type AccountPrepareStrategy = "auto_join_admin" | "rotating_invite" | "hierarchical_admin";
type LibrarySource = "customers" | "contacts";
type BulkInviteProgress = {
  total: number;
  pending: number;
  assigned: number;
  running: number;
  success: number;
  failed: number;
  skipped: number;
  floodwait: number;
  preparing_accounts: number;
  working_accounts: number;
  completed_accounts: number;
  cooling_accounts: number;
  error_accounts: number;
  floodwait_accounts: number;
  runtime_seconds: number;
  next_invite_at?: string;
  next_invite_seconds?: number | null;
  actual_member_count?: number | null;
  actual_member_count_source?: string;
  actual_member_count_error?: string;
  execution_accounts_in_group?: number | null;
  execution_accounts_total?: number;
  execution_accounts_unchecked?: number;
  execution_accounts_in_group_error?: string;
};
type BulkInviteRecord = {
  id: number;
  target_identity: string;
  username: string;
  telegram_user_id: string;
  status: string;
  assigned_account_id?: number;
  invited_by_account_id?: number;
  error_code?: string;
  error_message?: string;
  invited_at?: string;
  updated_at?: string;
};
type ContactLibraryRow = {
  id: number;
  source: LibrarySource;
  telegram_user_id: string;
  username: string;
  display_name: string;
  tags: string;
  access_hash: string;
  can_invite: boolean | null;
  created_at?: string;
};

type ContactRow = {
  id: number;
  username: string;
  status?: string;
  error_message?: string;
  invited_at?: string;
};

export type BulkInviteTaskPayload = {
  id?: number;
  name: string;
  category: "bulk_invite";
  behavior_mode: "bulk_invite";
  description: string;
  target_kind: TargetKind;
  group_link: string;
  group_name: string;
  member_count: number;
  creator_account_id: number;
  contact_list: string[];
  account_group_id: number;
  account_ids: number[];
  invites_per_account: number;
  invite_interval_seconds: number;
  max_concurrent_accounts: number;
  exclude_in_group: boolean;
  exclude_privacy_restricted: boolean;
  require_username: boolean;
  account_prepare_strategy: string;
  deputy_admin_ids: number[];
  join_interval_seconds: number;
  admin_setup_interval_seconds: number;
  bootstrap_admin_count: number;
  enable_prepare_accounts: boolean;
  enable_account_rotation: boolean;
  account_cooldown_hours: number;
  rotation_check_interval_seconds: number;
  status: string;
  contact_count?: number;
  contact_list_truncated?: boolean;
  preserve_existing_contacts?: boolean;
  // 进度相关（仅运行时）
  progress?: number;
  success_count?: number;
  failed_count?: number;
  pending_count?: number;
  skipped_count?: number;
  working_accounts?: number;
  runtime_seconds?: number;
};

type InitialTask = Partial<Omit<BulkInviteTaskPayload, "category" | "behavior_mode">> & {
  id?: number;
  category?: string;
  behavior_mode?: string;
};

const MIN_ROTATION_CHECK_MINUTES = 30;

type Props = {
  open: boolean;
  apiBase: string;
  accounts: Account[];
  accountGroups: AccountGroup[];
  editingTask?: InitialTask | null;
  saving?: boolean;
  starting?: boolean;
  statusChanging?: boolean;
  onClose: () => void;
  onSave: (
    draft: BulkInviteTaskPayload,
    nextStatus: "draft" | "running",
    options?: { keepOpen?: boolean },
  ) => Promise<{ ok: boolean; id?: number }>;
  onSetStatus?: (taskId: number, status: "running" | "stopped") => Promise<void>;
};

const DEFAULT_PAYLOAD: Omit<BulkInviteTaskPayload, "id"> = {
  name: "",
  category: "bulk_invite",
  behavior_mode: "bulk_invite",
  description: "",
  target_kind: "group",
  group_link: "",
  group_name: "",
  member_count: 0,
  creator_account_id: 0,
  contact_list: [],
  account_group_id: 0,
  account_ids: [],
  invites_per_account: 15,
  invite_interval_seconds: 60,
  max_concurrent_accounts: 30,
  exclude_in_group: true,
  exclude_privacy_restricted: true,
  require_username: false,
  account_prepare_strategy: "auto_join_admin",
  deputy_admin_ids: [],
  join_interval_seconds: 5,
  admin_setup_interval_seconds: 3,
  bootstrap_admin_count: 10,
  enable_prepare_accounts: true,
  enable_account_rotation: true,
  account_cooldown_hours: 6,
  rotation_check_interval_seconds: MIN_ROTATION_CHECK_MINUTES * 60,
  status: "draft",
};

const PREPARE_STRATEGIES: Array<{
  value: AccountPrepareStrategy;
}> = [
  { value: "auto_join_admin" },
  { value: "rotating_invite" },
  { value: "hierarchical_admin" },
];

const CONTACT_LIBRARY_PAGE_SIZE = 30;
const CONTACT_TABLE_PAGE_SIZE = 100;

function formatDuration(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m`;
  return `${seconds}s`;
}

function formatReadableDuration(seconds: number, t: (key: string, params?: Record<string, string | number>) => string): string {
  const safeSeconds = Math.max(0, Math.floor(seconds || 0));
  const h = Math.floor(safeSeconds / 3600);
  const m = Math.floor((safeSeconds % 3600) / 60);
  if (h > 0) return `${h}${t("bulkInviteDialog.hourShort")} ${m}${t("bulkInviteDialog.minuteShort")}`;
  if (m > 0) return `${m}${t("bulkInviteDialog.minuteShort")}`;
  return `${safeSeconds}${t("bulkInviteDialog.secondShort")}`;
}

function formatNextInviteTime(seconds: number | null | undefined, t: (key: string, params?: Record<string, string | number>) => string): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(Number(seconds))) return "--";
  const safeSeconds = Math.max(0, Math.floor(Number(seconds)));
  if (safeSeconds <= 0) return t("bulkInviteDialog.now");
  return t("bulkInviteDialog.later", { duration: formatReadableDuration(safeSeconds, t) });
}

function formatAccountLabel(account: Account | undefined, t: (key: string, params?: Record<string, string | number>) => string): string {
  if (!account) return "-";
  if (account.phone) return account.phone.replace(/(\+?\d{3})\d+(\d{4})$/, "$1***$2");
  return account.display_name || t("bulkInviteDialog.accountFallback", { id: account.id });
}

function formatCount(value: unknown): string {
  const numeric = Number(value ?? 0);
  return Number.isFinite(numeric) ? numeric.toLocaleString() : "0";
}

function normalizeLibraryText(value: unknown): string {
  const text = String(value ?? "").trim();
  return text && text.toLowerCase() !== "none" && text.toLowerCase() !== "null" ? text : "";
}

function normalizeInviteEligibility(value: unknown): boolean | null {
  if (value === true || value === 1) return true;
  if (value === false || value === 0) return false;
  return null;
}

function formatLibraryTags(value: unknown): string {
  if (Array.isArray(value)) {
    return value.map((item) => normalizeLibraryText(item)).filter(Boolean).join("、");
  }
  const text = normalizeLibraryText(value);
  if (!text) return "";
  try {
    const parsed = JSON.parse(text) as unknown;
    if (Array.isArray(parsed)) {
      return parsed.map((item) => normalizeLibraryText(item)).filter(Boolean).join("、");
    }
  } catch {
    // Tags may come from older rows as plain text rather than JSON.
  }
  return text;
}

function formatBeijingDateTime(value: unknown): string {
  const text = normalizeLibraryText(value);
  if (!text) return "";
  const normalized = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(text) ? text : `${text}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return text;
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).formatToParts(date);
  const part = (type: Intl.DateTimeFormatPartTypes) => parts.find((item) => item.type === type)?.value || "";
  return `${part("year")}-${part("month")}-${part("day")} ${part("hour")}:${part("minute")}:${part("second")}`;
}

function normalizeContactIdentity(value: string): string {
  return value.trim().replace(/^@+/, "").toLowerCase();
}

function formatAccountOption(account: Account, t: (key: string, params?: Record<string, string | number>) => string): string {
  const name = account.display_name || account.phone || t("bulkInviteDialog.accountFallback", { id: account.id });
  return `${name} (${account.phone}) #${account.id}`;
}

function getPrepareStrategyText(value: AccountPrepareStrategy, t: (key: string, params?: Record<string, string | number>) => string) {
  const prefix = value === "auto_join_admin" ? "strategyAutoJoin" : value === "rotating_invite" ? "strategyRotating" : "strategyHierarchical";
  return {
    title: t(`bulkInviteDialog.${prefix}Title`),
    speed: t(`bulkInviteDialog.${prefix}Speed`),
    flow: t(`bulkInviteDialog.${prefix}Flow`),
    pros: t(`bulkInviteDialog.${prefix}Pros`),
    cons: t(`bulkInviteDialog.${prefix}Cons`),
    bestFor: t(`bulkInviteDialog.${prefix}BestFor`),
  };
}

export function BulkInviteTaskDialog({
  open,
  apiBase,
  accounts,
  accountGroups,
  editingTask,
  saving,
  starting,
  statusChanging,
  onClose,
  onSave,
  onSetStatus,
}: Props) {
  const { t } = useI18n();
  const [activeTab, setActiveTab] = useState<DialogTab>("basic");
  const [draft, setDraft] = useState<BulkInviteTaskPayload>({
    ...DEFAULT_PAYLOAD,
  });
  const [selectedContactIds, setSelectedContactIds] = useState<Set<number>>(new Set());
  const [contactImportOpen, setContactImportOpen] = useState(false);
  const [contactImportText, setContactImportText] = useState("");
  const [contactLibraryOpen, setContactLibraryOpen] = useState(false);
  const [libraryAllContacts, setLibraryAllContacts] = useState<ContactLibraryRow[]>([]);
  const [libraryContacts, setLibraryContacts] = useState<ContactLibraryRow[]>([]);
  const [selectedLibraryKeys, setSelectedLibraryKeys] = useState<Set<string>>(new Set());
  const [selectedLibraryRows, setSelectedLibraryRows] = useState<Record<string, ContactLibraryRow>>({});
  const [libraryLoading, setLibraryLoading] = useState(false);
  const [librarySearch, setLibrarySearch] = useState("");
  const [librarySource, setLibrarySource] = useState<LibrarySource>("contacts");
  const [libraryPage, setLibraryPage] = useState(1);
  const [libraryTotal, setLibraryTotal] = useState(0);
  const [libraryLoadedSearch, setLibraryLoadedSearch] = useState("");
  const [libraryLoadedSource, setLibraryLoadedSource] = useState<LibrarySource>("contacts");
  const [contactRows, setContactRows] = useState<ContactRow[]>([]);
  const [contactPage, setContactPage] = useState(1);
  const [contactListDirty, setContactListDirty] = useState(false);
  const [contactLoading, setContactLoading] = useState(false);
  const [creatorAccountQuery, setCreatorAccountQuery] = useState("");
  const [progressLoading, setProgressLoading] = useState(false);
  const [progressError, setProgressError] = useState<string | null>(null);
  const [progressSummary, setProgressSummary] = useState<BulkInviteProgress | null>(null);
  const [resettingAccountStates, setResettingAccountStates] = useState(false);
  const [filteredImporting, setFilteredImporting] = useState(false);

  // 初始化或编辑时加载数据
  useEffect(() => {
    if (open) {
      if (editingTask?.id) {
        setDraft({
          ...DEFAULT_PAYLOAD,
          ...editingTask,
          category: "bulk_invite",
          behavior_mode: "bulk_invite",
          contact_list: editingTask.contact_list || [],
        } as BulkInviteTaskPayload);
        // 初始化联系人行
        const contacts = editingTask.contact_list || [];
        const rows: ContactRow[] = contacts.map((username, index) => ({
          id: Date.now() + index,
          username,
          status: "pending", // 编辑时默认也是待邀请状态
        }));
        setContactRows(rows);
        setContactPage(1);
        setContactListDirty(false);
      } else {
        setDraft({ ...DEFAULT_PAYLOAD });
        setContactRows([]);
        setContactPage(1);
        setContactListDirty(false);
      }
      setActiveTab("basic");
      setSelectedContactIds(new Set());
      setContactImportText("");
    }
  }, [open, editingTask]);

  useEffect(() => {
    if (!open) return;
    const selected = accounts.find((account) => account.id === draft.creator_account_id);
    setCreatorAccountQuery(selected ? formatAccountOption(selected, t) : "");
  }, [accounts, draft.creator_account_id, open]);

  const loadProgress = async () => {
    if (!editingTask?.id) return;
    setProgressLoading(true);
    setProgressError(null); // 清除之前的错误
    try {
      const progressRes = await fetch(`${apiBase}/api/tasks/bulk-invite/${editingTask.id}/progress`);
      
      if (!progressRes.ok) {
        const errorMsg = `HTTP ${progressRes.status}`;
        console.error(errorMsg);
        setProgressError(errorMsg);
        return;
      }
      
      const progressData = await progressRes.json();
      
      setProgressSummary(progressData.ok ? progressData : null);
    } catch (err) {
      const errorMsg = err instanceof Error ? err.message : t("bulkInviteDialog.progressLoadFailed", { message: "unknown" });
      console.error("加载批量邀请进度失败:", err);
      setProgressError(errorMsg);
      // 出错时清空数据，防止渲染错误导致白屏
      setProgressSummary(null);
    } finally {
      setProgressLoading(false);
    }
  };

  const loadContactPage = async (page: number, taskIdOverride?: number) => {
    const taskId = taskIdOverride || editingTask?.id;
    if (!taskId) return;
    setContactLoading(true);
    try {
      const res = await fetch(`${apiBase}/api/tasks/bulk-invite/${taskId}/contacts?page=${page}&page_size=${CONTACT_TABLE_PAGE_SIZE}`);
      if (!res.ok) return;
      const data = await res.json();
      const items = ((data.items || []) as BulkInviteRecord[]).map((item, index) => ({
        id: Number(item.id || Date.now() + index),
        username: item.target_identity || item.username || item.telegram_user_id || "",
        status: item.status || "pending",
        error_message: item.error_message || "",
        invited_at: item.invited_at || item.updated_at || "",
      })).filter((item) => item.username);
      setContactRows(items);
      setContactPage(Number(data.page || page));
      updateDraft({
        contact_count: Number(data.total || items.length),
        contact_list_truncated: Number(data.total || items.length) > items.length,
        preserve_existing_contacts: true,
      });
    } catch (err) {
      console.error("加载批量邀请联系人分页失败:", err);
    } finally {
      setContactLoading(false);
    }
  };

  useEffect(() => {
    if (!open || activeTab !== "accounts" || !editingTask?.id) return;
    
    // 添加错误保护，防止加载失败导致白屏
    const safeLoadProgress = async () => {
      try {
        await loadProgress();
      } catch (err) {
        console.error("自动刷新进度失败:", err);
      }
    };
    
    void safeLoadProgress();
    const timer = window.setInterval(() => void safeLoadProgress(), 5000);
    return () => window.clearInterval(timer);
  }, [open, activeTab, editingTask?.id, apiBase]);

  useEffect(() => {
    if (!open || activeTab !== "contacts" || !editingTask?.id || contactListDirty) return;
    void loadContactPage(contactPage);
  }, [open, activeTab, editingTask?.id, apiBase, contactPage, contactListDirty]);

  // 更新draft
  const updateDraft = (updates: Partial<BulkInviteTaskPayload>) => {
    setDraft((prev) => ({ ...prev, ...updates }));
  };

  const updateDraftContacts = (rows: ContactRow[]) => {
    setContactListDirty(true);
    updateDraft({
      contact_list: rows.map((row) => row.username),
      contact_count: rows.length,
      contact_list_truncated: false,
      preserve_existing_contacts: false,
    });
  };

  // 解析联系人列表
  const parseContactList = (text: string): string[] => {
    return text
      .split(/[\n,，]+/)
      .map((line) => line.trim())
      .filter(Boolean);
  };

  // 从文本导入联系人
  const appendContactsToServer = async (contacts: string[]) => {
    if (!editingTask?.id || contacts.length === 0) return;
    const res = await fetch(`${apiBase}/api/tasks/bulk-invite/${editingTask.id}/contacts`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ contact_list: contacts }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      throw new Error(data.message || t("bulkInviteDialog.appendContactsFailed"));
    }
    const nextTotal = Number(data.total || 0);
    const nextPage = Math.max(1, Math.ceil(nextTotal / CONTACT_TABLE_PAGE_SIZE));
    setContactPage(nextPage);
    await loadContactPage(nextPage);
  };

  const appendLibraryContactsToServer = async (contacts: ContactLibraryRow[]) => {
    if (!editingTask?.id || contacts.length === 0) return;
    const payloadContacts = contacts.map((contact) => ({
      source: contact.source,
      source_id: contact.id,
      target_identity: contact.username || contact.telegram_user_id,
      telegram_user_id: contact.telegram_user_id,
      username: contact.username,
      display_name: contact.display_name,
      access_hash: contact.access_hash,
    })).filter((contact) => contact.target_identity);
    if (payloadContacts.length === 0) return;
    const res = await fetch(`${apiBase}/api/tasks/bulk-invite/${editingTask.id}/contacts`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ contacts: payloadContacts }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      throw new Error(data.message || t("bulkInviteDialog.appendContactsFailed"));
    }
    const nextTotal = Number(data.total || 0);
    const nextPage = Math.max(1, Math.ceil(nextTotal / CONTACT_TABLE_PAGE_SIZE));
    setContactPage(nextPage);
    await loadContactPage(nextPage);
  };

  const importFilteredLibraryContactsToServer = async (taskId: number, search: string, source: LibrarySource) => {
    const res = await fetch(`${apiBase}/api/tasks/bulk-invite/${taskId}/contacts/import-filter`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source, search }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      throw new Error(data.message || t("bulkInviteDialog.importContactsFailed"));
    }
    const nextTotal = Number(data.total || 0);
    setContactPage(1);
    await loadContactPage(1, taskId);
    return { inserted: Number(data.inserted || 0), total: nextTotal };
  };

  const deleteContactsFromServer = async (contactIds: number[]) => {
    if (!editingTask?.id || contactIds.length === 0) return;
    const res = await fetch(`${apiBase}/api/tasks/bulk-invite/${editingTask.id}/contacts`, {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ contact_ids: contactIds }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      throw new Error(data.message || t("bulkInviteDialog.deleteContactsFailed"));
    }
    const nextTotal = Number(data.total || 0);
    const nextPage = Math.min(contactPage, Math.max(1, Math.ceil(nextTotal / CONTACT_TABLE_PAGE_SIZE)));
    setSelectedContactIds(new Set());
    setContactPage(nextPage);
    await loadContactPage(nextPage);
  };

  const clearContactsFromServer = async () => {
    if (!editingTask?.id) return;
    const res = await fetch(`${apiBase}/api/tasks/bulk-invite/${editingTask.id}/contacts`, {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clear_all: true }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      throw new Error(data.message || t("bulkInviteDialog.clearContactsFailed"));
    }
    setSelectedContactIds(new Set());
    setContactPage(1);
    await loadContactPage(1);
  };

  const importContactsFromText = async () => {
    const contacts = parseContactList(contactImportText);
    if (serverPagedContacts) {
      try {
        await appendContactsToServer(contacts);
        setContactImportText("");
        setContactImportOpen(false);
      } catch (err) {
        alert(err instanceof Error ? err.message : t("bulkInviteDialog.appendContactsFailed"));
      }
      return;
    }
    const newRows: ContactRow[] = contacts.map((username, index) => ({
      id: Date.now() + index,
      username,
      status: "pending", // 默认状态为待邀请
    }));
    const nextRows = [...contactRows, ...newRows];
    setContactRows(nextRows);
    setContactPage(Math.max(1, Math.ceil(nextRows.length / CONTACT_TABLE_PAGE_SIZE)));
    updateDraftContacts(nextRows);
    setContactImportText("");
    setContactImportOpen(false);
  };

  // 加载联系人库
  const libraryKey = (row: Pick<ContactLibraryRow, "source" | "id">) => `${row.source}:${row.id}`;

  const showLibraryPage = (items: ContactLibraryRow[], page: number) => {
    const totalPages = Math.max(1, Math.ceil(items.length / CONTACT_LIBRARY_PAGE_SIZE));
    const safePage = Math.min(Math.max(1, page), totalPages);
    const start = (safePage - 1) * CONTACT_LIBRARY_PAGE_SIZE;
    setLibraryContacts(items.slice(start, start + CONTACT_LIBRARY_PAGE_SIZE));
    setLibraryPage(safePage);
    setLibraryTotal(items.length);
  };

  const fetchLibraryContacts = async (search = librarySearch, source = librarySource) => {
    setLibraryLoading(true);
    try {
      const existingIdentities = new Set(
        contactRows
          .map((row) => normalizeContactIdentity(row.username))
          .filter(Boolean),
      );
      const backendPageSize = 1000;
      let backendPage = 1;
      let total = 0;
      let totalPages = 1;
      const allContacts: ContactLibraryRow[] = [];

      // Build client-side pages after excluding already-added contacts. This
      // avoids blank UI pages when a server page is fully filtered out.
      while (backendPage <= totalPages) {
        const params = new URLSearchParams({
          page: String(backendPage),
          page_size: String(backendPageSize),
        });
        if (source === "contacts") params.set("has_username", "true");
        if (search.trim()) params.set("search", search.trim());
        const res = await fetch(`${apiBase}/api/${source}?${params}`);
        const data = await res.json();
        total = Number(data.total || 0);
        totalPages = Math.max(1, Math.ceil(total / backendPageSize));
        const pageContacts: ContactLibraryRow[] = ((data.items || []) as Array<Record<string, unknown>>).map((item) => ({
          id: Number(item.id || 0),
          source,
          telegram_user_id: normalizeLibraryText(item.telegram_user_id),
          username: normalizeLibraryText(item.username),
          display_name: normalizeLibraryText(item.display_name),
          tags: formatLibraryTags(item.tags),
          access_hash: normalizeLibraryText(item.access_hash),
          can_invite: normalizeInviteEligibility(item.can_invite),
          created_at: formatBeijingDateTime(item.created_at),
        })).filter((c) => {
          if (c.can_invite === false) return false;
          if (!c.id || !c.username || /^\d+$/.test(c.username)) return false;
          const usernameKey = normalizeContactIdentity(c.username);
          return Boolean(usernameKey) && !existingIdentities.has(usernameKey);
        });
        allContacts.push(...pageContacts);
        backendPage += 1;
      }

      return allContacts;
    } catch (err) {
      console.error("加载联系人库失败:", err);
      return [];
    } finally {
      setLibraryLoading(false);
    }
  };

  const loadContactLibrary = async (search = librarySearch, source = librarySource, page = 1) => {
    const allContacts = await fetchLibraryContacts(search, source);
    setLibraryAllContacts(allContacts);
    setLibraryLoadedSearch(search.trim());
    setLibraryLoadedSource(source);
    showLibraryPage(allContacts, page);
  };

  const rowsFromLibraryContacts = (contacts: ContactLibraryRow[], existingRows = contactRows) => {
    const existing = new Set(existingRows.map((row) => normalizeContactIdentity(row.username)));
    const nextRows: ContactRow[] = [];
    for (const contact of contacts) {
      const username = contact.username;
      const identity = normalizeContactIdentity(username);
      if (!username || !identity || /^\d+$/.test(username) || existing.has(identity)) continue;
      existing.add(identity);
      nextRows.push({
        id: Date.now() + nextRows.length,
        username,
        status: "pending",
      });
    }
    return nextRows;
  };

  // 打开联系人库选择
  const openContactLibrary = () => {
    setContactLibraryOpen(true);
    setSelectedLibraryKeys(new Set());
    setSelectedLibraryRows({});
    setLibraryAllContacts([]);
    setLibraryContacts([]);
    setLibraryLoadedSearch("__loading__");
    setLibraryTotal(0);
    setLibrarySearch("");
    setLibrarySource("contacts");
    setLibraryPage(1);
    void loadContactLibrary("", "contacts", 1);
  };

  // 从联系人库导入选中的联系人
  const importFromLibrary = async () => {
    const selected = Object.values(selectedLibraryRows);
    const newRows = rowsFromLibraryContacts(selected);
    if (serverPagedContacts) {
      try {
        await appendLibraryContactsToServer(selected);
        setContactLibraryOpen(false);
        setSelectedLibraryKeys(new Set());
        setSelectedLibraryRows({});
      } catch (err) {
        alert(err instanceof Error ? err.message : t("bulkInviteDialog.appendContactsFailed"));
      }
      return;
    }
    const nextRows = [...contactRows, ...newRows];
    setContactRows(nextRows);
    setContactPage(Math.max(1, Math.ceil(nextRows.length / CONTACT_TABLE_PAGE_SIZE)));
    updateDraftContacts(nextRows);
    setContactLibraryOpen(false);
    setSelectedLibraryKeys(new Set());
    setSelectedLibraryRows({});
  };

  const importFilteredContactsFromLibrary = async () => {
    const source = librarySource;
    const search = librarySearch.trim();
    setFilteredImporting(true);
    try {
      let taskId = editingTask?.id || draft.id || 0;
      if (!taskId) {
        const saved = await handleSave("draft", { keepOpen: true });
        if (!saved.ok || !saved.id) {
          throw new Error(t("bulkInviteDialog.saveDraftBeforeImportFailed"));
        }
        taskId = saved.id;
        updateDraft({ id: taskId, status: "draft" });
      }

      const result = await importFilteredLibraryContactsToServer(taskId, search, source);
      if (result.inserted === 0) {
        alert(t("bulkInviteDialog.noImportableContacts"));
        return;
      }
      setContactLibraryOpen(false);
      setSelectedLibraryKeys(new Set());
      setSelectedLibraryRows({});
      setActiveTab("contacts");
    } catch (err) {
      alert(err instanceof Error ? err.message : t("bulkInviteDialog.importContactsFailed"));
    } finally {
      setFilteredImporting(false);
    }
  };

  const clearContactRows = async () => {
    if (contactCount === 0) return;
    if (!window.confirm(t("bulkInviteDialog.confirmClearContacts"))) return;
    if (serverPagedContacts) {
      try {
        await clearContactsFromServer();
      } catch (err) {
        alert(err instanceof Error ? err.message : t("bulkInviteDialog.clearContactsFailed"));
      }
      return;
    }
    setContactRows([]);
    setSelectedContactIds(new Set());
    setContactPage(1);
    updateDraftContacts([]);
  };

  const allLibraryContactsSelected = libraryContacts.length > 0 && libraryContacts.every((row) => selectedLibraryKeys.has(libraryKey(row)));
  const libraryTotalPages = Math.max(1, Math.ceil(libraryTotal / CONTACT_LIBRARY_PAGE_SIZE));

  // 切换联系人库选择
  const toggleLibrarySelection = (row: ContactLibraryRow, checked: boolean) => {
    const key = libraryKey(row);
    const newSet = new Set(selectedLibraryKeys);
    const newRows = { ...selectedLibraryRows };
    if (checked) {
      newSet.add(key);
      newRows[key] = row;
    } else {
      newSet.delete(key);
      delete newRows[key];
    }
    setSelectedLibraryKeys(newSet);
    setSelectedLibraryRows(newRows);
  };

  // 全选/取消全选联系人库
  const toggleAllLibraryContacts = (checked: boolean) => {
    const newSet = new Set(selectedLibraryKeys);
    const newRows = { ...selectedLibraryRows };
    if (checked) {
      for (const row of libraryContacts) {
        const key = libraryKey(row);
        newSet.add(key);
        newRows[key] = row;
      }
    } else {
      for (const row of libraryContacts) {
        const key = libraryKey(row);
        newSet.delete(key);
        delete newRows[key];
      }
    }
    setSelectedLibraryKeys(newSet);
    setSelectedLibraryRows(newRows);
  };

  // 删除联系人
  const removeContactRow = async (id: number) => {
    if (serverPagedContacts) {
      try {
        await deleteContactsFromServer([id]);
      } catch (err) {
        alert(err instanceof Error ? err.message : t("bulkInviteDialog.deleteContactsFailed"));
      }
      return;
    }
    const newRows = contactRows.filter(r => r.id !== id);
    setContactRows(newRows);
    updateDraftContacts(newRows);
    setContactPage((page) => Math.min(page, Math.max(1, Math.ceil(newRows.length / CONTACT_TABLE_PAGE_SIZE))));
  };

  // 批量删除联系人
  const removeSelectedContacts = async () => {
    if (serverPagedContacts) {
      try {
        await deleteContactsFromServer(Array.from(selectedContactIds));
      } catch (err) {
        alert(err instanceof Error ? err.message : t("bulkInviteDialog.deleteContactsFailed"));
      }
      return;
    }
    const newRows = contactRows.filter(r => !selectedContactIds.has(r.id));
    setContactRows(newRows);
    updateDraftContacts(newRows);
    setSelectedContactIds(new Set());
    setContactPage((page) => Math.min(page, Math.max(1, Math.ceil(newRows.length / CONTACT_TABLE_PAGE_SIZE))));
  };

  // 切换联系人选择
  const toggleContactSelection = (id: number, checked: boolean) => {
    const newSet = new Set(selectedContactIds);
    if (checked) {
      newSet.add(id);
    } else {
      newSet.delete(id);
    }
    setSelectedContactIds(newSet);
  };

  // 全选/取消全选
  const toggleAllContacts = (checked: boolean) => {
    const pageIds = pagedContactRows.map((row) => row.id);
    if (checked) {
      setSelectedContactIds((prev) => new Set([...prev, ...pageIds]));
    } else {
      setSelectedContactIds((prev) => {
        const next = new Set(prev);
        pageIds.forEach((id) => next.delete(id));
        return next;
      });
    }
  };

  // 计算统计信息
  const loadedContactCount = contactRows.length;
  const storedContactCount = Number(draft.contact_count || loadedContactCount);
  const contactCount = draft.contact_list_truncated ? storedContactCount : loadedContactCount;
  const serverPagedContacts = Boolean(editingTask?.id && draft.contact_list_truncated);
  const uniqueContacts = Array.from(new Set(contactRows.map(r => r.username)));
  const uniqueCount = draft.contact_list_truncated ? contactCount : uniqueContacts.length;
  const duplicateCount = draft.contact_list_truncated ? 0 : contactCount - uniqueCount;
  const selectedContactCount = selectedContactIds.size;
  const contactTotalPages = Math.max(1, Math.ceil(contactCount / CONTACT_TABLE_PAGE_SIZE));
  const safeContactPage = Math.min(Math.max(1, contactPage), contactTotalPages);
  const pagedContactRows = serverPagedContacts
    ? contactRows
    : contactRows.slice((safeContactPage - 1) * CONTACT_TABLE_PAGE_SIZE, safeContactPage * CONTACT_TABLE_PAGE_SIZE);
  const allContactsSelected = pagedContactRows.length > 0 && pagedContactRows.every((row) => selectedContactIds.has(row.id));

  // 计算需要的账号数
  const neededAccounts = Math.ceil(
    uniqueCount / (draft.invites_per_account || 1),
  );

  // 计算预估时间
  const estimatedMinutes = Math.ceil(
    (uniqueCount * draft.invite_interval_seconds) /
      (draft.max_concurrent_accounts * 60),
  );
  const estimatedHours = (estimatedMinutes / 60).toFixed(1);

  // 获取已选执行账号分组下的账号。未选择分组时不展示/使用全量账号，避免账号数量不可控。
  const availableAccounts = useMemo(() => {
    if (!draft.account_group_id) return [];
    return accounts.filter((acc) => acc.group_id === draft.account_group_id);
  }, [accounts, draft.account_group_id]);

  const availableAccountCount = availableAccounts.length;
  const perRoundCapacity = availableAccountCount * Math.max(1, draft.invites_per_account || 1);
  const estimatedRounds = perRoundCapacity > 0 ? Math.ceil(uniqueCount / perRoundCapacity) : 0;
  const progress = progressSummary || {
    total: uniqueCount,
    pending: uniqueCount,
    assigned: 0,
    running: 0,
    success: 0,
    failed: 0,
    skipped: 0,
    floodwait: 0,
    preparing_accounts: 0,
    working_accounts: 0,
    completed_accounts: 0,
    cooling_accounts: 0,
    error_accounts: 0,
    floodwait_accounts: 0,
    runtime_seconds: 0,
    next_invite_at: "",
    next_invite_seconds: null,
    actual_member_count: null,
    actual_member_count_source: "",
    actual_member_count_error: "",
    execution_accounts_in_group: null,
    execution_accounts_total: 0,
    execution_accounts_unchecked: 0,
    execution_accounts_in_group_error: "",
  };
  const progressTotal = Math.max(0, Number(progress.total || 0));
  const progressDone = Number(progress.success || 0) + Number(progress.failed || 0) + Number(progress.skipped || 0);
  const progressPercent = progressTotal > 0 ? Math.min(100, (progressDone / progressTotal) * 100) : 0;
  const waitingCount = Math.max(0, progressTotal - progressDone - Number(progress.running || 0));
  const runtimeSeconds = Number(progress.runtime_seconds || 0);
  const nextInviteText = formatNextInviteTime(progress.next_invite_seconds, t);
  const actualMemberCount = progress.actual_member_count;
  const rotationCheckMinutes = Math.max(
    MIN_ROTATION_CHECK_MINUTES,
    Math.ceil(Number(draft.rotation_check_interval_seconds || 0) / 60),
  );
  const executionAccountsInGroup = progress.execution_accounts_in_group;
  const executionAccountsTotal = Number(progress.execution_accounts_total || draft.account_ids.length || 0);
  const executionAccountsUnchecked = Math.max(0, Number(progress.execution_accounts_unchecked || 0));
  const executionAccountsInGroupText = executionAccountsInGroup === null || executionAccountsInGroup === undefined
    ? `--/${formatCount(executionAccountsTotal)}`
    : `${formatCount(executionAccountsInGroup)}/${formatCount(executionAccountsTotal)}`;
  const executionAccountsInGroupTitle = progress.execution_accounts_in_group_error
    ? t("bulkInviteDialog.checkFailed", { message: progress.execution_accounts_in_group_error })
    : executionAccountsUnchecked > 0
      ? t("bulkInviteDialog.inTargetUnchecked", { count: formatCount(executionAccountsUnchecked) })
      : t("bulkInviteDialog.inTargetConfirmed");
  const isChannelTarget = draft.target_kind === "channel";
  const targetLinkLabel = isChannelTarget ? t("bulkInviteDialog.channelLink") : t("bulkInviteDialog.groupLink");
  const accountGroupLabel = isChannelTarget ? t("bulkInviteDialog.backupInvitePool") : t("bulkInviteDialog.executionAccountGroup");
  const concurrentLabel = isChannelTarget ? t("bulkInviteDialog.currentInviteSlots") : t("bulkInviteDialog.maxConcurrentAccounts");
  const invitesPerAccountLabel = isChannelTarget ? t("bulkInviteDialog.invitesPerInviteAccount") : t("bulkInviteDialog.invitesPerAccount");
  const joinIntervalLabel = isChannelTarget ? t("bulkInviteDialog.inviteSelfSubscribeInterval") : t("bulkInviteDialog.autoJoinInterval");
  const rotationLabel = isChannelTarget ? t("bulkInviteDialog.enableInviteFailover") : t("bulkInviteDialog.enableAccountRotation");
  const rotationHint = isChannelTarget
    ? t("bulkInviteDialog.inviteFailoverHint")
    : t("bulkInviteDialog.accountRotationHint");
  const selectedPrepareStrategy = getPrepareStrategyText((PREPARE_STRATEGIES.find((item) => item.value === draft.account_prepare_strategy) || PREPARE_STRATEGIES[0]).value, t);
  const filteredCreatorAccounts = accounts.filter((account) => {
    const query = creatorAccountQuery.trim().toLowerCase();
    if (!query) return true;
    return formatAccountOption(account, t).toLowerCase().includes(query)
      || String(account.id).includes(query)
      || account.phone.toLowerCase().includes(query)
      || account.display_name.toLowerCase().includes(query);
  });

  const handleCreatorAccountQueryChange = (value: string) => {
    setCreatorAccountQuery(value);
    const selected = accounts.find((account) => formatAccountOption(account, t) === value);
    if (selected) {
      updateDraft({ creator_account_id: selected.id });
    } else if (!value.trim()) {
      updateDraft({ creator_account_id: 0 });
    }
  };

  const normalizeCreatorAccountQuery = () => {
    const selected = accounts.find((account) => account.id === draft.creator_account_id);
    setCreatorAccountQuery(selected ? formatAccountOption(selected, t) : "");
  };

  const handleCreatorAccountSelect = (optionValue: string | undefined) => {
    const accountId = Number(optionValue || 0);
    const selected = accounts.find((account) => account.id === accountId);
    updateDraft({ creator_account_id: selected?.id || 0 });
    setCreatorAccountQuery(selected ? formatAccountOption(selected, t) : "");
  };

  // 保存处理
  const handleSave = async (
    nextStatus: "draft" | "running",
    options?: { keepOpen?: boolean },
  ) => {
    // 基本验证
    if (!draft.name.trim()) {
      alert(t("bulkInviteDialog.taskNameRequired"));
      return { ok: false };
    }
    if (!draft.group_link.trim()) {
      alert(t("bulkInviteDialog.targetLinkRequired"));
      return { ok: false };
    }
    if (!draft.creator_account_id) {
      alert(t("bulkInviteDialog.creatorRequired"));
      return { ok: false };
    }
    if (nextStatus === "running" && uniqueCount === 0) {
      alert(t("bulkInviteDialog.contactRequired"));
      return { ok: false };
    }
    if (!draft.account_group_id) {
      alert(t("bulkInviteDialog.accountGroupRequired"));
      return { ok: false };
    }
    if (!draft.enable_account_rotation && neededAccounts > availableAccountCount) {
      alert(
        t("bulkInviteDialog.insufficientAccounts", { needed: neededAccounts, available: availableAccountCount }),
      );
      return { ok: false };
    }
    if (draft.enable_account_rotation) {
      const safeRotationCheckMinutes = Math.max(
        MIN_ROTATION_CHECK_MINUTES,
        Math.ceil(Number(draft.rotation_check_interval_seconds || 0) / 60),
      );
      if (safeRotationCheckMinutes < MIN_ROTATION_CHECK_MINUTES) {
        alert(t("bulkInviteDialog.rotationCheckMin"));
        return { ok: false };
      }
      if (Number(draft.account_cooldown_hours || 0) * 60 <= safeRotationCheckMinutes) {
        alert(t("bulkInviteDialog.cooldownTooShort"));
        return { ok: false };
      }
    }

    const preserveExistingContacts = Boolean(editingTask?.id && !contactListDirty);

    // 使用去重后的联系人列表。编辑已有任务且未改联系人时，不随配置保存重建联系人池。
    const payload: BulkInviteTaskPayload = {
      ...draft,
      rotation_check_interval_seconds: draft.enable_account_rotation
        ? Math.max(
            MIN_ROTATION_CHECK_MINUTES,
            Math.ceil(Number(draft.rotation_check_interval_seconds || 0) / 60),
          ) * 60
        : draft.rotation_check_interval_seconds,
      contact_list: preserveExistingContacts
        ? []
        : draft.contact_list_truncated
          ? draft.contact_list
          : uniqueContacts,
      preserve_existing_contacts: preserveExistingContacts || Boolean(draft.contact_list_truncated),
      account_ids: availableAccounts.slice(0, draft.enable_account_rotation ? availableAccountCount : neededAccounts).map((a) => a.id),
    };

    return await onSave(payload, nextStatus, options);
  };

  const handleToggleStatus = async () => {
    const taskId = editingTask?.id;
    if (draft.status === "stopping") return;
    if (!taskId || !onSetStatus) {
      await handleSave("running");
      return;
    }
    if (draft.status !== "running") {
      await handleSave("running");
      return;
    }
    const nextStatus = "stopped";
    await onSetStatus(taskId, nextStatus);
    setDraft((current) => ({ ...current, status: nextStatus }));
  };

  const handleResetAccountStates = async () => {
    if (!editingTask?.id || resettingAccountStates) return;
    const confirmed = window.confirm(
      t("bulkInviteDialog.resetConfirm"),
    );
    if (!confirmed) return;

    setResettingAccountStates(true);
    try {
      const res = await fetch(`${apiBase}/api/tasks/bulk-invite/${editingTask.id}/reset-account-states`, { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) {
        throw new Error(data.message || t("bulkInviteDialog.resetFailedStatus", { status: res.status }));
      }
      alert(data.message || t("bulkInviteDialog.resetDone"));
      await loadProgress();
    } catch (err) {
      alert(err instanceof Error ? err.message : t("bulkInviteDialog.resetFailed"));
    } finally {
      setResettingAccountStates(false);
    }
  };

  const isStopping = draft.status === "stopping";
  const busy = saving || starting || statusChanging || resettingAccountStates || filteredImporting || isStopping;
  const showAccountsTab = Boolean(editingTask?.id);
  const statusButtonLabel = editingTask?.id
    ? isStopping
      ? t("taskDialog.stopping")
      : draft.status === "running"
      ? statusChanging ? t("taskDialog.stopping") : t("common.stop")
      : statusChanging ? t("taskDialog.starting") : t("common.start")
    : starting ? t("taskDialog.starting") : t("common.start");

  return (
    <>
      <Dialog open={open} onOpenChange={(_, data) => !data.open && onClose()}>
        <DialogSurface className="group-message-dialog-surface bulk-invite-dialog-surface">
          <DialogBody className="group-message-dialog-body">
            <DialogTitle>
              {editingTask?.id ? t("bulkInviteDialog.editTitle") : t("bulkInviteDialog.newTitle")}
            </DialogTitle>

          <DialogContent className="group-message-dialog-content gmt-dialog-content-fixed">
            <TabList
              className="group-message-tab-list"
              selectedValue={activeTab}
              onTabSelect={(_, data) => setActiveTab(data.value as DialogTab)}
            >
              <Tab value="basic">{t("bulkInviteDialog.basicTab")}</Tab>
              <Tab value="contacts">{t("bulkInviteDialog.contactsTab", { count: formatCount(uniqueCount) })}</Tab>
              {showAccountsTab && <Tab value="accounts">{t("bulkInviteDialog.accountsTab")}</Tab>}
            </TabList>

            <div className="gmt-scroll-body">
              {/* Tab 1: 任务配置 */}
              {activeTab === "basic" && (
                <section className="gmt-basic-flat">
                  <div className="gmt-block">
                    <div className="gmt-row bulk-invite-target-row">
                      <label className="gmt-field">
                        <span className="task-field-label">
                          {t("taskDialog.taskName")} <span className="required-mark">*</span>
                        </span>
                        <Input
                          className="task-field-input"
                          value={draft.name}
                          onChange={(_, data) => updateDraft({ name: data.value })}
                          placeholder={t("bulkInviteDialog.taskNamePlaceholder")}
                        />
                      </label>

                      <label className="gmt-field bulk-invite-target-kind-field">
                        <span className="task-field-label">{t("bulkInviteDialog.targetType")} <span className="required-mark">*</span></span>
                        <select
                          className="task-field-select"
                          value={draft.target_kind}
                          onChange={(event) => updateDraft({ target_kind: event.target.value as TargetKind })}
                        >
                          <option value="group">{t("bulkInviteDialog.group")}</option>
                          <option value="channel">{t("bulkInviteDialog.channel")}</option>
                        </select>
                      </label>

                      <label className="gmt-field">
                        <span className="task-field-label">
                          {targetLinkLabel} <span className="required-mark">*</span>
                        </span>
                        <Input
                          className="task-field-input"
                          value={draft.group_link}
                          onChange={(_, data) =>
                            updateDraft({ group_link: data.value })
                          }
                           placeholder="https://t.me/your_group_or_channel"
                        />
                      </label>

                      <label className="gmt-field">
                        <span className="task-field-label">
                          {t("bulkInviteDialog.creatorAccount")} <span className="required-mark">*</span>
                        </span>
                        <Combobox
                          className="task-field-input bulk-invite-creator-combobox"
                          clearable
                          inlinePopup
                          listbox={{ className: "bulk-invite-creator-listbox" }}
                          onBlur={normalizeCreatorAccountQuery}
                          onInput={(event) => handleCreatorAccountQueryChange(event.currentTarget.value)}
                          onOptionSelect={(_, data) => handleCreatorAccountSelect(data.optionValue)}
                          placeholder={t("bulkInviteDialog.searchAccountPlaceholder")}
                          selectedOptions={draft.creator_account_id ? [String(draft.creator_account_id)] : []}
                          value={creatorAccountQuery}
                        >
                          {filteredCreatorAccounts.map((acc) => (
                            <Option key={acc.id} text={formatAccountOption(acc, t)} value={String(acc.id)}>
                              {formatAccountOption(acc, t)}
                            </Option>
                          ))}
                        </Combobox>
                      </label>
                    </div>
                  </div>

                  <div className="gmt-block">
                    <div className="gmt-block-head">
                      <h3 className="gmt-block-title">{t("bulkInviteDialog.riskRotation")}</h3>
                    </div>
                    <div className="bulk-rotation-summary">
                      <div className="bulk-rotation-metric">
                        <span>{t("bulkInviteDialog.perRoundCapacity")}</span>
                        <strong>{perRoundCapacity || 0}</strong>
                        <em>{t("bulkInviteDialog.accountGroupInvites")}</em>
                      </div>
                      <div className="bulk-rotation-metric">
                        <span>{t("bulkInviteDialog.estimatedRounds")}</span>
                        <strong>{estimatedRounds || 0}</strong>
                        <em>{t("bulkInviteDialog.rotationAutoRun")}</em>
                      </div>
                      <div className="bulk-rotation-metric">
                        <span>{t("bulkInviteDialog.accountGroupAccounts")}</span>
                        <strong>{availableAccountCount}</strong>
                        <em>{t("bulkInviteDialog.pipelineExecution")}</em>
                      </div>
                    </div>
                    <div className="gmt-row gmt-row-3col">
                      <label className="gmt-field">
                        <span className="task-field-label">{invitesPerAccountLabel}</span>
                        <Input
                          className="task-field-input"
                          type="number"
                          value={String(draft.invites_per_account)}
                          onChange={(_, data) =>
                            updateDraft({
                              invites_per_account: Number(data.value),
                            })
                          }
                          contentAfter={<span>{t("bulkInviteDialog.peopleUnit")}</span>}
                        />
                      </label>

                      <label className="gmt-field">
                        <span className="task-field-label">{t("bulkInviteDialog.inviteInterval")}</span>
                        <Input
                          className="task-field-input"
                          type="number"
                          value={String(draft.invite_interval_seconds)}
                          onChange={(_, data) =>
                            updateDraft({
                              invite_interval_seconds: Number(data.value),
                            })
                          }
                          contentAfter={<span>{t("bulkInviteDialog.secondsUnit")}</span>}
                        />
                      </label>

                      <label className="gmt-field">
                        <span className="task-field-label">{concurrentLabel}</span>
                        <Input
                          className="task-field-input"
                          type="number"
                          value={String(draft.max_concurrent_accounts)}
                          onChange={(_, data) =>
                            updateDraft({
                              max_concurrent_accounts: Number(data.value),
                            })
                          }
                          contentAfter={<span>{t("bulkInviteDialog.countUnit")}</span>}
                        />
                      </label>
                    </div>
                    <div className="bulk-rotation-options">
                      <label className="bulk-rotation-switch">
                        <Checkbox
                          checked={draft.enable_account_rotation}
                          onChange={(_, data) => updateDraft({ enable_account_rotation: data.checked as boolean })}
                          label={rotationLabel}
                        />
                        <span>{rotationHint}</span>
                      </label>
                      <div className="gmt-row gmt-row-2col">
                        <label className="gmt-field">
                          <span className="task-field-label">{t("bulkInviteDialog.accountCooldown")}</span>
                          <Input
                            className="task-field-input"
                            disabled={!draft.enable_account_rotation}
                            type="number"
                            value={String(draft.account_cooldown_hours)}
                            onChange={(_, data) => updateDraft({ account_cooldown_hours: Number(data.value) })}
                            contentAfter={<span>{t("bulkInviteDialog.hoursUnit")}</span>}
                          />
                        </label>
                        <label className="gmt-field">
                          <span className="task-field-label">{t("bulkInviteDialog.cooldownCheckInterval")}</span>
                          <Input
                            className="task-field-input"
                            disabled={!draft.enable_account_rotation}
                            type="number"
                            min={MIN_ROTATION_CHECK_MINUTES}
                            value={String(rotationCheckMinutes)}
                            onChange={(_, data) => {
                              const minutes = Math.max(MIN_ROTATION_CHECK_MINUTES, Number(data.value) || MIN_ROTATION_CHECK_MINUTES);
                              updateDraft({ rotation_check_interval_seconds: minutes * 60 });
                            }}
                            contentAfter={<span>{t("bulkInviteDialog.minutesUnit")}</span>}
                          />
                        </label>
                      </div>
                    </div>
                  </div>

                  <div className="gmt-block">
                    <div className="gmt-row gmt-row-2col">
                      <label className="gmt-field">
                        <span className="task-field-label">
                          {accountGroupLabel} <span className="required-mark">*</span>
                        </span>
                        <select
                          className="task-field-select"
                          value={draft.account_group_id}
                          onChange={(e) =>
                            updateDraft({ account_group_id: Number(e.target.value) })
                          }
                        >
                          <option value={0}>{t("bulkInviteDialog.selectAccountGroup")}</option>
                          {accountGroups.map((group) => (
                            <option key={group.id} value={group.id}>
                              {group.name}
                            </option>
                          ))}
                        </select>
                      </label>

                      <label className="gmt-field">
                        <span className="task-field-label">{t("bulkInviteDialog.executionStrategy")}</span>
                        <select
                          className="task-field-select"
                          disabled={isChannelTarget}
                          value={draft.account_prepare_strategy}
                          onChange={(e) => updateDraft({ account_prepare_strategy: e.target.value as AccountPrepareStrategy })}
                        >
                          {PREPARE_STRATEGIES.map((strategy) => (
                            <option key={strategy.value} value={strategy.value}>
                              {getPrepareStrategyText(strategy.value, t).title}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                  </div>

                  <div className="gmt-block">
                    <div className="estimate-banner" style={{ display: "block", lineHeight: 1.7 }}>
                      {isChannelTarget ? (
                        <>
                          <strong>{t("bulkInviteDialog.channelStrategyTitle")}</strong>
                          <div>{t("bulkInviteDialog.channelStrategyFlow")}</div>
                          <div>{t("bulkInviteDialog.channelStrategyPool")}</div>
                          <div>{t("bulkInviteDialog.channelStrategyProtection")}</div>
                        </>
                      ) : (
                        <>
                          <strong>{selectedPrepareStrategy.title}</strong>
                          <div>{t("bulkInviteDialog.speed")}：{selectedPrepareStrategy.speed}</div>
                          <div>{t("bulkInviteDialog.flow")}：{selectedPrepareStrategy.flow}</div>
                          <div>{t("bulkInviteDialog.pros")}：{selectedPrepareStrategy.pros}</div>
                          <div>{t("bulkInviteDialog.cons")}：{selectedPrepareStrategy.cons}</div>
                          <div>{t("bulkInviteDialog.bestFor")}：{selectedPrepareStrategy.bestFor}</div>
                        </>
                      )}
                    </div>
                    <div className="gmt-row gmt-row-2col" style={{ marginTop: 12 }}>
                      <label className="gmt-field">
                          <span className="task-field-label">{joinIntervalLabel}</span>
                        <Input
                          className="task-field-input"
                          type="number"
                          value={String(draft.join_interval_seconds)}
                          onChange={(_, data) => updateDraft({ join_interval_seconds: Number(data.value) })}
                          contentAfter={<span>{t("bulkInviteDialog.secondsUnit")}</span>}
                        />
                      </label>
                      <label className="gmt-field">
                        <span className="task-field-label">{t("bulkInviteDialog.adminSetupInterval")}</span>
                        <Input
                          className="task-field-input"
                          type="number"
                          value={String(draft.admin_setup_interval_seconds)}
                          onChange={(_, data) => updateDraft({ admin_setup_interval_seconds: Number(data.value) })}
                          contentAfter={<span>{t("bulkInviteDialog.secondsUnit")}</span>}
                        />
                      </label>
                    </div>
                  </div>
                </section>
              )}

              {/* Tab 2: 联系人列表 */}
              {activeTab === "contacts" && (
                <section className="group-message-section group-message-tab-panel group-message-list-panel bulk-invite-contact-panel">
                  <div className="monitor-task-group-toolbar">
                    <Button onClick={() => setContactImportOpen(true)}>
                      {t("taskDialog.externalImport")}
                    </Button>
                    <Button appearance="secondary" onClick={openContactLibrary}>
                      {t("bulkInviteDialog.chooseFromContactLibrary")}
                    </Button>
                    <Button
                      appearance="secondary"
                      disabled={contactCount === 0}
                      onClick={() => void clearContactRows()}
                    >
                      {t("taskDialog.clear")}
                    </Button>
                    <Button
                      appearance="secondary"
                      disabled={selectedContactCount === 0}
                      onClick={() => void removeSelectedContacts()}
                    >
                      {t("taskDialog.batchDelete")}{selectedContactCount ? `(${selectedContactCount})` : ""}
                    </Button>
                  </div>

                  <div className="customers-table bulk-invite-contact-table">
                    <div className="customers-table-header gmt-contact-table-header">
                      <span className="customers-cell-check">
                        <input
                          aria-label={t("bulkInviteDialog.selectAllContacts")}
                          checked={allContactsSelected}
                          disabled={pagedContactRows.length === 0}
                          onChange={(e) => toggleAllContacts(e.target.checked)}
                          type="checkbox"
                        />
                      </span>
                      <span>{t("bulkInviteDialog.contact")}</span>
                      <span>{t("taskDialog.status")}</span>
                      <span>{t("taskDialog.actions")}</span>
                    </div>
                    <div className="customers-table-body">
                      {contactRows.length === 0 ? (
                        <div className="customers-table-empty">
                          {t("bulkInviteDialog.noContacts")}
                        </div>
                      ) : (
                        pagedContactRows.map((item) => (
                          <div
                            className="customers-table-row gmt-contact-table-header"
                            key={item.id}
                          >
                            <span className="customers-cell-check">
                              <input
                                aria-label={t("bulkInviteDialog.selectContact", { name: item.username })}
                                checked={selectedContactIds.has(item.id)}
                                onChange={(e) =>
                                  toggleContactSelection(item.id, e.target.checked)
                                }
                                type="checkbox"
                              />
                            </span>
                            <span
                              className="customers-cell-ellipsis"
                              title={item.username}
                            >
                              {item.username}
                            </span>
                            <span>
                              {item.status === "success" && (
                                <span className="status-chip account-status-online">
                                  {t("bulkInviteDialog.invited")}
                                </span>
                              )}
                              {item.status === "failed" && (
                                <span className="status-chip account-status-frozen" title={item.error_message}>
                                  {t("bulkInviteDialog.failed")}
                                </span>
                              )}
                              {item.status === "skipped" && (
                                <span className="status-chip account-status-offline">
                                  {t("bulkInviteDialog.skipped")}
                                </span>
                              )}
                              {item.status === "pending" && (
                                <span className="status-chip account-status-connecting">
                                  {t("bulkInviteDialog.pendingInvite")}
                                </span>
                              )}
                            </span>
                            <div className="customers-cell-actions">
                              <button
                                className="customers-action-btn delete"
                                onClick={() => void removeContactRow(item.id)}
                                title={t("common.delete")}
                                type="button"
                              >
                                {t("common.delete")}
                              </button>
                            </div>
                          </div>
                        ))
                      )}
                    </div>
                  </div>

                  <div className="bulk-progress-record-pager">
                    <span>
                      {t("bulkInviteDialog.contactPager", { page: safeContactPage, totalPages: contactTotalPages, pageSize: CONTACT_TABLE_PAGE_SIZE, count: formatCount(loadedContactCount) })}
                    </span>
                    <div>
                      <Button
                        size="small"
                        appearance="secondary"
                        disabled={safeContactPage <= 1}
                        onClick={() => setContactPage((page) => Math.max(1, page - 1))}
                      >
                        {t("taskDialog.previousPage")}
                      </Button>
                      <Button
                        size="small"
                        appearance="secondary"
                        disabled={safeContactPage >= contactTotalPages}
                        onClick={() => setContactPage((page) => Math.min(contactTotalPages, page + 1))}
                      >
                        {t("taskDialog.nextPage")}
                      </Button>
                    </div>
                  </div>

                  <div className="contact-stats" style={{ marginTop: "12px" }}>
                    <span>
                      {t("bulkInviteDialog.total")}：<strong>{formatCount(contactCount)}</strong>
                    </span>
                    {draft.contact_list_truncated ? (
                      <span>
                        {t("bulkInviteDialog.pagedMode")}
                      </span>
                    ) : null}
                    <span>
                      {t("bulkInviteDialog.valid")}：<strong>{formatCount(uniqueCount)}</strong>
                    </span>
                    <span>
                      {t("bulkInviteDialog.duplicate")}：<strong>{formatCount(duplicateCount)}</strong>
                    </span>
                  </div>

                  <div className="gmt-block" style={{ marginTop: "16px" }}>
                    <div className="gmt-block-head">
                      <h3 className="gmt-block-title">{t("bulkInviteDialog.filters")}</h3>
                    </div>
                    <div style={{ display: "flex", gap: "20px", flexWrap: "wrap" }}>
                      <Checkbox
                        checked={draft.exclude_in_group}
                        onChange={(_, data) =>
                          updateDraft({ exclude_in_group: data.checked as boolean })
                        }
                            label={t("bulkInviteDialog.excludeInTarget")}
                      />
                      <Checkbox
                        checked={draft.exclude_privacy_restricted}
                        onChange={(_, data) =>
                          updateDraft({
                            exclude_privacy_restricted: data.checked as boolean,
                          })
                        }
                        label={t("bulkInviteDialog.excludePrivacyRestricted")}
                      />
                      <Checkbox
                        checked={draft.require_username}
                        onChange={(_, data) =>
                          updateDraft({
                            require_username: data.checked as boolean,
                          })
                        }
                        label={t("bulkInviteDialog.requireUsername")}
                      />
                    </div>
                  </div>
                </section>
              )}

              {/* Tab 3: 任务执行进度（仅编辑时显示） */}
              {activeTab === "accounts" && editingTask?.id && (
                <section className="bulk-progress-panel">
                  <div className="bulk-progress-card">
                    <div className="gmt-block-head">
                      <h3 className="gmt-block-title">{t("bulkInviteDialog.progressTitle")}</h3>
                      <Button size="small" appearance="secondary" onClick={() => void loadProgress()} disabled={progressLoading}>
                        {progressLoading ? t("bulkInviteDialog.refreshing") : t("bulkInviteDialog.refresh")}
                      </Button>
                    </div>
                    {progressError ? (
                      <div className="bulk-progress-error" role="alert">
                        {t("bulkInviteDialog.progressLoadFailed", { message: progressError })}
                      </div>
                    ) : null}
                    <div className="bulk-progress-overview">
                      <div className="bulk-progress-bar-head">
                        <span>{t("bulkInviteDialog.overallProgress")}</span>
                        <strong>{formatCount(progressDone)}/{formatCount(progressTotal)}</strong>
                      </div>
                      <div className="bulk-progress-track">
                        <div className="bulk-progress-fill" style={{ width: `${progressPercent}%` }} />
                      </div>
                      <div className="bulk-progress-percent">{t("bulkInviteDialog.percentDone", { percent: progressPercent.toFixed(2) })}</div>
                    </div>
                  </div>

                  <div className="bulk-progress-card">
                    <h3 className="gmt-block-title">{t("bulkInviteDialog.realtimeStats")}</h3>
                    {isStopping ? <div className="bulk-progress-error" role="status">{t("bulkInviteDialog.stoppingMessage")}</div> : null}
                    <div className="bulk-progress-stats-grid">
                      <div><span>{t("bulkInviteDialog.successInvites")}</span><strong>{formatCount(progress.success)} {t("bulkInviteDialog.peopleUnit")}</strong></div>
                      <div><span>{t("bulkInviteDialog.actualMembers")}</span><strong>{actualMemberCount === null || actualMemberCount === undefined ? "--" : `${formatCount(actualMemberCount)} ${t("bulkInviteDialog.peopleUnit")}`}</strong></div>
                      <div><span>{t("bulkInviteDialog.waiting")}</span><strong>{formatCount(waitingCount)} {t("bulkInviteDialog.peopleUnit")}</strong></div>
                      <div><span>{t("bulkInviteDialog.failed")}</span><strong>{formatCount(progress.failed)} {t("bulkInviteDialog.peopleUnit")}</strong></div>
                      <div><span>{t("bulkInviteDialog.skipped")}</span><strong>{formatCount(progress.skipped)} {t("bulkInviteDialog.peopleUnit")}</strong></div>
                      <div><span>{t("bulkInviteDialog.preparingAccounts")}</span><strong>{formatCount(progress.preparing_accounts)} {t("bulkInviteDialog.countUnit")}</strong></div>
                      <div><span>{t("bulkInviteDialog.workingAccounts")}</span><strong>{formatCount(progress.working_accounts)} {t("bulkInviteDialog.countUnit")}</strong></div>
                      <div><span>{t("bulkInviteDialog.coolingAccounts")}</span><strong>{formatCount(progress.cooling_accounts)} {t("bulkInviteDialog.countUnit")}</strong></div>
                      <div><span>{t("bulkInviteDialog.floodwaitAccounts")}</span><strong>{formatCount(progress.floodwait_accounts)} {t("bulkInviteDialog.countUnit")}</strong></div>
                      <div><span>{t("bulkInviteDialog.errorAccounts")}</span><strong>{formatCount(progress.error_accounts)} {t("bulkInviteDialog.countUnit")}</strong></div>
                      <div><span>{t("bulkInviteDialog.runtime")}</span><strong>{formatReadableDuration(runtimeSeconds, t)}</strong></div>
                      <div><span>{t("bulkInviteDialog.nextInviteTime")}</span><strong>{nextInviteText}</strong></div>
                      <div><span>{t("bulkInviteDialog.completedAccounts")}</span><strong>{formatCount(progress.completed_accounts)} {t("bulkInviteDialog.countUnit")}</strong></div>
                      <div title={executionAccountsInGroupTitle}><span>{t("bulkInviteDialog.accountsInTarget")}</span><strong className={progress.execution_accounts_in_group_error ? "bulk-progress-stat-error" : undefined}>{executionAccountsInGroupText} {t("bulkInviteDialog.countUnit")}</strong></div>
                    </div>
                  </div>

                </section>
              )}
            </div>
          </DialogContent>

          <DialogActions className="bulk-invite-dialog-actions">
            <Button onClick={onClose} disabled={busy}>
              {t("taskDialog.cancel")}
            </Button>
            {editingTask?.id ? (
              <Button
                appearance="secondary"
                onClick={() => void handleResetAccountStates()}
                disabled={busy}
              >
                {resettingAccountStates ? t("bulkInviteDialog.resetting") : t("bulkInviteDialog.resetAccountStates")}
              </Button>
            ) : null}
            <Button
              appearance="secondary"
              onClick={() => handleSave("draft")}
              disabled={busy}
            >
              {saving && !starting ? t("taskDialog.saving") : t("taskDialog.save")}
            </Button>
            <Button
              appearance="primary"
              onClick={() => void handleToggleStatus()}
              disabled={busy}
            >
              {statusButtonLabel}
            </Button>
          </DialogActions>
          </DialogBody>

          {contactImportOpen && (
            <div className="task-inline-layer" role="presentation">
              <div
                className="task-inline-backdrop"
                onClick={() => setContactImportOpen(false)}
              />
              <section
                aria-label={t("bulkInviteDialog.externalImportContacts")}
                className="task-inline-panel task-inline-panel-wide bulk-contact-library-panel"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>{t("bulkInviteDialog.externalImportContacts")}</h3>
                </div>
                <div className="task-inline-panel-body">
                  <textarea
                    className="group-message-textarea group-message-import-textarea"
                    value={contactImportText}
                    onChange={(e) => setContactImportText(e.target.value)}
                    placeholder={t("bulkInviteDialog.usernameOrIdPlaceholder")}
                  />
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setContactImportOpen(false)}>{t("taskDialog.cancel")}</Button>
                  <Button appearance="secondary" onClick={() => setContactImportText("")}>
                    {t("taskDialog.clear")}
                  </Button>
                  <Button
                    appearance="primary"
                    onClick={() => void importContactsFromText()}
                    disabled={!contactImportText.trim()}
                  >
                    {t("taskDialog.import")}
                  </Button>
                </div>
              </section>
            </div>
          )}

          {contactLibraryOpen && (
            <div className="task-inline-layer" role="presentation">
              <div
                className="task-inline-backdrop"
                onClick={() => setContactLibraryOpen(false)}
              />
              <section
                aria-label={t("bulkInviteDialog.contactLibraryTitle")}
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>{t("bulkInviteDialog.contactLibraryTitle")}</h3>
                  <select
                    className="task-field-select task-resource-picker-filter"
                    value={librarySource}
                    onChange={(event) => {
                      const nextSource = event.target.value as LibrarySource;
                      setLibrarySource(nextSource);
                      setLibraryPage(1);
                      void loadContactLibrary(librarySearch, nextSource, 1);
                    }}
                  >
                    <option value="customers">{t("bulkInviteDialog.customersSource")}</option>
                    <option value="contacts">{t("bulkInviteDialog.contactsSource")}</option>
                  </select>
                  <Input
                    className="task-resource-picker-search"
                    placeholder={t("bulkInviteDialog.librarySearchPlaceholder")}
                    value={librarySearch}
                    onChange={(_, data) => setLibrarySearch(data.value)}
                  />
                  <Button size="small" onClick={() => { setLibraryPage(1); void loadContactLibrary(librarySearch, librarySource, 1); }}>
                    {t("bulkInviteDialog.search")}
                  </Button>
                  <Button size="small" appearance="secondary" onClick={() => { setLibrarySearch(""); setLibraryPage(1); void loadContactLibrary("", librarySource, 1); }}>
                    {t("bulkInviteDialog.reset")}
                  </Button>
                </div>

                <div className="task-inline-panel-body">
                  <div className="task-resource-picker-table bulk-contact-library-picker">
                    <div className="task-resource-picker-header">
                      <span>
                        <input
                          aria-label={t("bulkInviteDialog.selectAllLibraryContacts")}
                          checked={allLibraryContactsSelected}
                          disabled={libraryContacts.length === 0}
                          onChange={(event) => toggleAllLibraryContacts(event.target.checked)}
                          type="checkbox"
                        />
                      </span>
                      <span>{t("bulkInviteDialog.usernameOrId")}</span>
                      <span>{t("bulkInviteDialog.nickname")}</span>
                      <span>{t("bulkInviteDialog.tags")}</span>
                      <span>{t("bulkInviteDialog.createdAt")}</span>
                    </div>
                    <div className="task-resource-picker-body bulk-contact-library-body">
                      {libraryLoading ? (
                        <div className="group-message-data-table-empty">{t("bulkInviteDialog.libraryLoading")}</div>
                      ) : libraryContacts.length === 0 ? (
                        <div className="group-message-data-table-empty">{t("bulkInviteDialog.libraryEmpty")}</div>
                      ) : (
                        libraryContacts.map((item) => {
                          const identity = item.username || item.telegram_user_id;
                          return (
                            <label className="task-resource-picker-row" key={item.id}>
                              <span>
                                <input
                                  aria-label={t("bulkInviteDialog.selectContact", { name: identity })}
                                  checked={selectedLibraryKeys.has(libraryKey(item))}
                                  onChange={(event) => toggleLibrarySelection(item, event.target.checked)}
                                  type="checkbox"
                                />
                              </span>
                              <span className="group-message-table-cell-ellipsis" title={identity}>{identity}</span>
                              <span className="group-message-table-cell-ellipsis" title={item.display_name}>{item.display_name || "-"}</span>
                              <span className="group-message-table-cell-ellipsis" title={item.tags}>{item.tags || "-"}</span>
                              <span className="group-message-table-cell-ellipsis" title={item.created_at}>{item.created_at || "-"}</span>
                            </label>
                          );
                        })
                      )}
                    </div>
                  </div>
                  {libraryTotal > CONTACT_LIBRARY_PAGE_SIZE && (
                    <div className="task-picker-pagination">
                      <span>
                        {t("taskDialog.pagination", { total: libraryTotal, page: libraryPage, totalPages: libraryTotalPages })}
                      </span>
                      <div className="task-picker-pagination-actions">
                        <button
                          disabled={libraryPage <= 1 || libraryLoading}
                          onClick={() => {
                            const nextPage = Math.max(1, libraryPage - 1);
                            showLibraryPage(libraryAllContacts, nextPage);
                          }}
                          type="button"
                        >
                          {t("taskDialog.previousPage")}
                        </button>
                        <button
                          disabled={libraryPage >= libraryTotalPages || libraryLoading}
                          onClick={() => {
                            const nextPage = Math.min(libraryTotalPages, libraryPage + 1);
                            showLibraryPage(libraryAllContacts, nextPage);
                          }}
                          type="button"
                        >
                          {t("taskDialog.nextPage")}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="task-inline-panel-actions">
                  <span className="task-inline-panel-note">
                    {t("bulkInviteDialog.selectedItems", { count: selectedLibraryKeys.size })}
                  </span>
                  <Button onClick={() => setContactLibraryOpen(false)}>{t("taskDialog.cancel")}</Button>
                  <Button
                    appearance="secondary"
                    disabled={libraryLoading || filteredImporting || libraryTotal === 0}
                    onClick={() => void importFilteredContactsFromLibrary()}
                  >
                    {filteredImporting
                      ? t("bulkInviteDialog.savingDraftAndImporting")
                      : t("bulkInviteDialog.importFiltered")}
                  </Button>
                  <Button
                    appearance="primary"
                    disabled={selectedLibraryKeys.size === 0}
                    onClick={() => void importFromLibrary()}
                  >
                    {t("bulkInviteDialog.importSelected")}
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
