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
  title: string;
  speed: string;
  flow: string;
  pros: string;
  cons: string;
  bestFor: string;
}> = [
  {
    value: "auto_join_admin",
    title: "自动加入目标 + 主控授权",
    speed: "中等：100 个账号约 8-15 分钟",
    flow: "执行账号先自动进入目标群/频道，再由主控账号逐个授予邀请权限，最后各账号开始邀请联系人。",
    pros: "流程最简单，适合公开群/频道或可用邀请链接；风险集中但可控。",
    cons: "管理员授权都由主控账号完成，账号多时主控账号更容易触发 FloodWait。",
    bestFor: "几十到一两百个执行账号，准备频率不高的任务。",
  },
  {
    value: "rotating_invite",
    title: "分批邀请 + 轮换邀请者",
    speed: "较快：先引导首批账号，再轮换邀请剩余账号",
    flow: "主控先把首批账号拉进目标，首批账号再轮流邀请后续执行账号入场，准备完成后统一开始邀请联系人。",
    pros: "适合私密群或链接不可直接加入；邀请压力可分散到首批账号。",
    cons: "最后仍需主控账号给执行账号授权；流程比自动加入目标更复杂。",
    bestFor: "私密大群/频道、链接受限或需要逐步扩容执行账号的场景。",
  },
  {
    value: "hierarchical_admin",
    title: "分层副管理员授权",
    speed: "最快：100+ 账号可由多个副管理员并行授权",
    flow: "主控先授权少量可信副管理员，副管理员再分批给执行账号授权，多个授权链路并行推进。",
    pros: "最适合 1W 人大群和大量执行账号；显著降低单群主授权压力。",
    cons: "需要给副管理员 add_admins 权限，必须选择可信账号。",
    bestFor: "1W 人以上大群、100 个以上执行账号、长期重复使用。",
  },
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

function formatReadableDuration(seconds: number): string {
  const safeSeconds = Math.max(0, Math.floor(seconds || 0));
  const h = Math.floor(safeSeconds / 3600);
  const m = Math.floor((safeSeconds % 3600) / 60);
  if (h > 0) return `${h}小时${m}分`;
  if (m > 0) return `${m}分`;
  return `${safeSeconds}秒`;
}

function formatNextInviteTime(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(Number(seconds))) return "--";
  const safeSeconds = Math.max(0, Math.floor(Number(seconds)));
  if (safeSeconds <= 0) return "现在";
  return `${formatReadableDuration(safeSeconds)}后`;
}

function formatAccountLabel(account?: Account): string {
  if (!account) return "-";
  if (account.phone) return account.phone.replace(/(\+?\d{3})\d+(\d{4})$/, "$1***$2");
  return account.display_name || `账号 ${account.id}`;
}

function formatCount(value: unknown): string {
  const numeric = Number(value ?? 0);
  return Number.isFinite(numeric) ? numeric.toLocaleString() : "0";
}

function normalizeLibraryText(value: unknown): string {
  const text = String(value ?? "").trim();
  return text && text.toLowerCase() !== "none" && text.toLowerCase() !== "null" ? text : "";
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

function formatAccountOption(account: Account): string {
  const name = account.display_name || account.phone || `账号 ${account.id}`;
  return `${name} (${account.phone}) #${account.id}`;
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
    setCreatorAccountQuery(selected ? formatAccountOption(selected) : "");
  }, [accounts, draft.creator_account_id, open]);

  const loadProgress = async () => {
    if (!editingTask?.id) return;
    setProgressLoading(true);
    setProgressError(null); // 清除之前的错误
    try {
      const progressRes = await fetch(`${apiBase}/api/tasks/bulk-invite/${editingTask.id}/progress`);
      
      if (!progressRes.ok) {
        const errorMsg = `加载失败: ${progressRes.status}`;
        console.error(errorMsg);
        setProgressError(errorMsg);
        return;
      }
      
      const progressData = await progressRes.json();
      
      setProgressSummary(progressData.ok ? progressData : null);
    } catch (err) {
      const errorMsg = err instanceof Error ? err.message : "加载进度失败";
      console.error("加载批量邀请进度失败:", err);
      setProgressError(errorMsg);
      // 出错时清空数据，防止渲染错误导致白屏
      setProgressSummary(null);
    } finally {
      setProgressLoading(false);
    }
  };

  const loadContactPage = async (page: number) => {
    if (!editingTask?.id) return;
    setContactLoading(true);
    try {
      const res = await fetch(`${apiBase}/api/tasks/bulk-invite/${editingTask.id}/contacts?page=${page}&page_size=${CONTACT_TABLE_PAGE_SIZE}`);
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
    if (!open || activeTab !== "contacts" || !editingTask?.id) return;
    void loadContactPage(contactPage);
  }, [open, activeTab, editingTask?.id, apiBase, contactPage]);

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
      throw new Error(data.message || "追加联系人失败");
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
      throw new Error(data.message || "追加联系人失败");
    }
    const nextTotal = Number(data.total || 0);
    const nextPage = Math.max(1, Math.ceil(nextTotal / CONTACT_TABLE_PAGE_SIZE));
    setContactPage(nextPage);
    await loadContactPage(nextPage);
  };

  const importFilteredLibraryContactsToServer = async (search: string, source: LibrarySource) => {
    if (!editingTask?.id) return { inserted: 0, total: 0 };
    const res = await fetch(`${apiBase}/api/tasks/bulk-invite/${editingTask.id}/contacts/import-filter`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source, search }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      throw new Error(data.message || "导入联系人失败");
    }
    const nextTotal = Number(data.total || 0);
    setContactPage(1);
    await loadContactPage(1);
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
      throw new Error(data.message || "删除联系人失败");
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
      throw new Error(data.message || "清空联系人失败");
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
        alert(err instanceof Error ? err.message : "追加联系人失败");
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
          created_at: formatBeijingDateTime(item.created_at),
        })).filter((c) => {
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
        alert(err instanceof Error ? err.message : "追加联系人失败");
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
    if (editingTask?.id) {
      try {
        const result = await importFilteredLibraryContactsToServer(search, source);
        if (result.inserted === 0) {
          alert("当前筛选条件下没有可导入的新联系人");
          return;
        }
        setContactLibraryOpen(false);
        setSelectedLibraryKeys(new Set());
        setSelectedLibraryRows({});
        return;
      } catch (err) {
        alert(err instanceof Error ? err.message : "导入联系人失败");
        return;
      }
    }
    alert("大批量导入需要先保存任务草稿。请先点击保存，再重新打开任务导入筛选联系人。");
  };

  const clearContactRows = async () => {
    if (contactCount === 0) return;
    if (!window.confirm("确定要清空联系人列表吗？")) return;
    if (serverPagedContacts) {
      try {
        await clearContactsFromServer();
      } catch (err) {
        alert(err instanceof Error ? err.message : "清空联系人失败");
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
        alert(err instanceof Error ? err.message : "删除联系人失败");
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
        alert(err instanceof Error ? err.message : "删除联系人失败");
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
  const nextInviteText = formatNextInviteTime(progress.next_invite_seconds);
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
    ? `检查失败：${progress.execution_accounts_in_group_error}`
    : executionAccountsUnchecked > 0
      ? `已确认在目标内；还有 ${formatCount(executionAccountsUnchecked)} 个账号暂未检查，未检查不代表不在目标内`
      : "已确认执行账号是否在目标内";
  const isChannelTarget = draft.target_kind === "channel";
  const targetLinkLabel = isChannelTarget ? "频道链接" : "群组链接";
  const accountGroupLabel = isChannelTarget ? "后备邀请账号池" : "执行账号分组配置";
  const concurrentLabel = isChannelTarget ? "当前邀请坑位数" : "同时执行账号上限";
  const invitesPerAccountLabel = isChannelTarget ? "每个邀请号直添人数" : "每个账号邀请人数";
  const joinIntervalLabel = isChannelTarget ? "邀请号自助订阅间隔" : "自动加入目标间隔";
  const rotationLabel = isChannelTarget ? "启用邀请号异常补位" : "启用账号冷却轮换";
  const rotationHint = isChannelTarget
    ? "邀请号风控或异常后，从后备账号池补位；全部不可用时停止任务。"
    : "账号完成后冷却，到期自动接收新联系人继续执行。";
  const selectedPrepareStrategy = PREPARE_STRATEGIES.find((item) => item.value === draft.account_prepare_strategy) || PREPARE_STRATEGIES[0];
  const filteredCreatorAccounts = accounts.filter((account) => {
    const query = creatorAccountQuery.trim().toLowerCase();
    if (!query) return true;
    return formatAccountOption(account).toLowerCase().includes(query)
      || String(account.id).includes(query)
      || account.phone.toLowerCase().includes(query)
      || account.display_name.toLowerCase().includes(query);
  });

  const handleCreatorAccountQueryChange = (value: string) => {
    setCreatorAccountQuery(value);
    const selected = accounts.find((account) => formatAccountOption(account) === value);
    if (selected) {
      updateDraft({ creator_account_id: selected.id });
    } else if (!value.trim()) {
      updateDraft({ creator_account_id: 0 });
    }
  };

  const normalizeCreatorAccountQuery = () => {
    const selected = accounts.find((account) => account.id === draft.creator_account_id);
    setCreatorAccountQuery(selected ? formatAccountOption(selected) : "");
  };

  const handleCreatorAccountSelect = (optionValue: string | undefined) => {
    const accountId = Number(optionValue || 0);
    const selected = accounts.find((account) => account.id === accountId);
    updateDraft({ creator_account_id: selected?.id || 0 });
    setCreatorAccountQuery(selected ? formatAccountOption(selected) : "");
  };

  // 保存处理
  const handleSave = async (nextStatus: "draft" | "running") => {
    // 基本验证
    if (!draft.name.trim()) {
      alert("请输入任务名称");
      return;
    }
    if (!draft.group_link.trim()) {
      alert("请输入目标群/频道链接");
      return;
    }
    if (!draft.creator_account_id) {
      alert("请选择主控账号");
      return;
    }
    if (nextStatus === "running" && uniqueCount === 0) {
      alert("请添加至少1个联系人");
      return;
    }
    if (!draft.account_group_id) {
      alert("请选择账号组");
      return;
    }
    if (!draft.enable_account_rotation && neededAccounts > availableAccountCount) {
      alert(
        `账号数量不足！需要${neededAccounts}个账号，但账号组内只有${availableAccountCount}个账号`,
      );
      return;
    }
    if (draft.enable_account_rotation) {
      const safeRotationCheckMinutes = Math.max(
        MIN_ROTATION_CHECK_MINUTES,
        Math.ceil(Number(draft.rotation_check_interval_seconds || 0) / 60),
      );
      if (safeRotationCheckMinutes < MIN_ROTATION_CHECK_MINUTES) {
        alert("冷却检查间隔最小为30分钟");
        return;
      }
      if (Number(draft.account_cooldown_hours || 0) * 60 <= safeRotationCheckMinutes) {
        alert("账号冷却时间必须大于冷却检查间隔");
        return;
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

    await onSave(payload, nextStatus);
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
      "重置账号状态会把本任务中冷却中和遇限流的执行账号恢复为待执行，并清除它们的冷却时间与限流等待时间。\n\n不会删除联系人，也不会清空已成功、失败或跳过的邀请记录。重置后任务运行时可能立刻重新使用这些账号，请确认你要继续。",
    );
    if (!confirmed) return;

    setResettingAccountStates(true);
    try {
      const res = await fetch(`${apiBase}/api/tasks/bulk-invite/${editingTask.id}/reset-account-states`, { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) {
        throw new Error(data.message || `重置失败: ${res.status}`);
      }
      alert(data.message || "账号状态已重置");
      await loadProgress();
    } catch (err) {
      alert(err instanceof Error ? err.message : "重置账号状态失败");
    } finally {
      setResettingAccountStates(false);
    }
  };

  const isStopping = draft.status === "stopping";
  const busy = saving || starting || statusChanging || resettingAccountStates || isStopping;
  const showAccountsTab = Boolean(editingTask?.id);
  const statusButtonLabel = editingTask?.id
    ? isStopping
      ? "停止中..."
      : draft.status === "running"
      ? statusChanging ? "停止中..." : "停止"
      : statusChanging ? "启动中..." : "启动"
    : starting ? "启动中..." : "启动";

  return (
    <>
      <Dialog open={open}>
        <DialogSurface className="group-message-dialog-surface bulk-invite-dialog-surface">
          <DialogBody className="group-message-dialog-body">
            <DialogTitle>
              {editingTask?.id ? "编辑批量邀请群/频道任务" : "批量邀请群/频道任务"}
            </DialogTitle>

          <DialogContent className="group-message-dialog-content gmt-dialog-content-fixed">
            <TabList
              className="group-message-tab-list"
              selectedValue={activeTab}
              onTabSelect={(_, data) => setActiveTab(data.value as DialogTab)}
            >
              <Tab value="basic">任务配置</Tab>
              <Tab value="contacts">联系人列表（{formatCount(uniqueCount)}）</Tab>
              {showAccountsTab && <Tab value="accounts">任务执行进度</Tab>}
            </TabList>

            <div className="gmt-scroll-body">
              {/* Tab 1: 任务配置 */}
              {activeTab === "basic" && (
                <section className="gmt-basic-flat">
                  <div className="gmt-block">
                    <div className="gmt-row bulk-invite-target-row">
                      <label className="gmt-field">
                        <span className="task-field-label">
                          任务名称 <span className="required-mark">*</span>
                        </span>
                        <Input
                          className="task-field-input"
                          value={draft.name}
                          onChange={(_, data) => updateDraft({ name: data.value })}
                          placeholder="例如：邀请10000人加入XX频道"
                        />
                      </label>

                      <label className="gmt-field bulk-invite-target-kind-field">
                        <span className="task-field-label">目标类型 <span className="required-mark">*</span></span>
                        <select
                          className="task-field-select"
                          value={draft.target_kind}
                          onChange={(event) => updateDraft({ target_kind: event.target.value as TargetKind })}
                        >
                          <option value="group">群组</option>
                          <option value="channel">频道</option>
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
                          主控账号 <span className="required-mark">*</span>
                        </span>
                        <Combobox
                          className="task-field-input bulk-invite-creator-combobox"
                          clearable
                          inlinePopup
                          listbox={{ className: "bulk-invite-creator-listbox" }}
                          onBlur={normalizeCreatorAccountQuery}
                          onInput={(event) => handleCreatorAccountQueryChange(event.currentTarget.value)}
                          onOptionSelect={(_, data) => handleCreatorAccountSelect(data.optionValue)}
                          placeholder="搜索账号名称、手机号或ID"
                          selectedOptions={draft.creator_account_id ? [String(draft.creator_account_id)] : []}
                          value={creatorAccountQuery}
                        >
                          {filteredCreatorAccounts.map((acc) => (
                            <Option key={acc.id} text={formatAccountOption(acc)} value={String(acc.id)}>
                              {formatAccountOption(acc)}
                            </Option>
                          ))}
                        </Combobox>
                      </label>
                    </div>
                  </div>

                  <div className="gmt-block">
                    <div className="gmt-block-head">
                      <h3 className="gmt-block-title">风控与轮换</h3>
                    </div>
                    <div className="bulk-rotation-summary">
                      <div className="bulk-rotation-metric">
                        <span>单轮处理容量</span>
                        <strong>{perRoundCapacity || 0}</strong>
                        <em>账号组 × 每号邀请</em>
                      </div>
                      <div className="bulk-rotation-metric">
                        <span>预计轮次</span>
                        <strong>{estimatedRounds || 0}</strong>
                        <em>轮换模式自动续跑</em>
                      </div>
                      <div className="bulk-rotation-metric">
                        <span>账号组账号</span>
                        <strong>{availableAccountCount}</strong>
                        <em>流水线逐个上线执行</em>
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
                          contentAfter={<span>人</span>}
                        />
                      </label>

                      <label className="gmt-field">
                        <span className="task-field-label">邀请间隔时间</span>
                        <Input
                          className="task-field-input"
                          type="number"
                          value={String(draft.invite_interval_seconds)}
                          onChange={(_, data) =>
                            updateDraft({
                              invite_interval_seconds: Number(data.value),
                            })
                          }
                          contentAfter={<span>秒</span>}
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
                          contentAfter={<span>个</span>}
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
                          <span className="task-field-label">账号冷却时间</span>
                          <Input
                            className="task-field-input"
                            disabled={!draft.enable_account_rotation}
                            type="number"
                            value={String(draft.account_cooldown_hours)}
                            onChange={(_, data) => updateDraft({ account_cooldown_hours: Number(data.value) })}
                            contentAfter={<span>小时</span>}
                          />
                        </label>
                        <label className="gmt-field">
                          <span className="task-field-label">冷却检查间隔</span>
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
                            contentAfter={<span>分钟</span>}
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
                          <option value={0}>选择账号组</option>
                          {accountGroups.map((group) => (
                            <option key={group.id} value={group.id}>
                              {group.name}
                            </option>
                          ))}
                        </select>
                      </label>

                      <label className="gmt-field">
                        <span className="task-field-label">执行策略</span>
                        <select
                          className="task-field-select"
                          disabled={isChannelTarget}
                          value={draft.account_prepare_strategy}
                          onChange={(e) => updateDraft({ account_prepare_strategy: e.target.value as AccountPrepareStrategy })}
                        >
                          {PREPARE_STRATEGIES.map((strategy) => (
                            <option key={strategy.value} value={strategy.value}>
                              {strategy.title}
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
                          <strong>频道坑位轮换直添</strong>
                          <div>流程：邀请坑位账号通过链接自行订阅频道，主控授权邀请权限，再轮询主动添加目标联系人。</div>
                          <div>账号组：作为后备邀请账号池，不会全部加入频道；同时执行账号上限表示当前邀请坑位数。</div>
                          <div>保护：不私信发送链接；保存和启动时会校验链接必须真实为频道。</div>
                        </>
                      ) : (
                        <>
                          <strong>{selectedPrepareStrategy.title}</strong>
                          <div>速度：{selectedPrepareStrategy.speed}</div>
                          <div>流程：{selectedPrepareStrategy.flow}</div>
                          <div>优点：{selectedPrepareStrategy.pros}</div>
                          <div>缺点：{selectedPrepareStrategy.cons}</div>
                          <div>适合：{selectedPrepareStrategy.bestFor}</div>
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
                          contentAfter={<span>秒</span>}
                        />
                      </label>
                      <label className="gmt-field">
                        <span className="task-field-label">授权管理员间隔</span>
                        <Input
                          className="task-field-input"
                          type="number"
                          value={String(draft.admin_setup_interval_seconds)}
                          onChange={(_, data) => updateDraft({ admin_setup_interval_seconds: Number(data.value) })}
                          contentAfter={<span>秒</span>}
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
                      外部导入
                    </Button>
                    <Button appearance="secondary" onClick={openContactLibrary}>
                      从联系人库选择
                    </Button>
                    <Button
                      appearance="secondary"
                      disabled={contactCount === 0}
                      onClick={() => void clearContactRows()}
                    >
                      清空
                    </Button>
                    <Button
                      appearance="secondary"
                      disabled={selectedContactCount === 0}
                      onClick={() => void removeSelectedContacts()}
                    >
                      批量删除{selectedContactCount ? `（${selectedContactCount}）` : ""}
                    </Button>
                  </div>

                  <div className="customers-table bulk-invite-contact-table">
                    <div className="customers-table-header gmt-contact-table-header">
                      <span className="customers-cell-check">
                        <input
                          aria-label="全选联系人"
                          checked={allContactsSelected}
                          disabled={pagedContactRows.length === 0}
                          onChange={(e) => toggleAllContacts(e.target.checked)}
                          type="checkbox"
                        />
                      </span>
                      <span>联系人</span>
                      <span>状态</span>
                      <span>操作</span>
                    </div>
                    <div className="customers-table-body">
                      {contactRows.length === 0 ? (
                        <div className="customers-table-empty">
                          暂无联系人，点击"外部导入"或"从联系人库选择"添加。
                        </div>
                      ) : (
                        pagedContactRows.map((item) => (
                          <div
                            className="customers-table-row gmt-contact-table-header"
                            key={item.id}
                          >
                            <span className="customers-cell-check">
                              <input
                                aria-label={`选择联系人 ${item.username}`}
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
                                  已邀请
                                </span>
                              )}
                              {item.status === "failed" && (
                                <span className="status-chip account-status-frozen" title={item.error_message}>
                                  失败
                                </span>
                              )}
                              {item.status === "skipped" && (
                                <span className="status-chip account-status-offline">
                                  已跳过
                                </span>
                              )}
                              {item.status === "pending" && (
                                <span className="status-chip account-status-connecting">
                                  待邀请
                                </span>
                              )}
                            </span>
                            <div className="customers-cell-actions">
                              <button
                                className="customers-action-btn delete"
                                onClick={() => void removeContactRow(item.id)}
                                title="删除"
                                type="button"
                              >
                                删除
                              </button>
                            </div>
                          </div>
                        ))
                      )}
                    </div>
                  </div>

                  <div className="bulk-progress-record-pager">
                    <span>
                      当前第 {safeContactPage}/{contactTotalPages} 页，每页 {CONTACT_TABLE_PAGE_SIZE} 条；当前页 {formatCount(loadedContactCount)} 条。
                    </span>
                    <div>
                      <Button
                        size="small"
                        appearance="secondary"
                        disabled={safeContactPage <= 1}
                        onClick={() => setContactPage((page) => Math.max(1, page - 1))}
                      >
                        上一页
                      </Button>
                      <Button
                        size="small"
                        appearance="secondary"
                        disabled={safeContactPage >= contactTotalPages}
                        onClick={() => setContactPage((page) => Math.min(contactTotalPages, page + 1))}
                      >
                        下一页
                      </Button>
                    </div>
                  </div>

                  <div className="contact-stats" style={{ marginTop: "12px" }}>
                    <span>
                      总计：<strong>{formatCount(contactCount)}</strong>
                    </span>
                    {draft.contact_list_truncated ? (
                      <span>
                        当前为分页查看模式，仅加载当前页数据
                      </span>
                    ) : null}
                    <span>
                      有效：<strong>{formatCount(uniqueCount)}</strong>
                    </span>
                    <span>
                      重复：<strong>{formatCount(duplicateCount)}</strong>
                    </span>
                  </div>

                  <div className="gmt-block" style={{ marginTop: "16px" }}>
                    <div className="gmt-block-head">
                      <h3 className="gmt-block-title">过滤选项</h3>
                    </div>
                    <div style={{ display: "flex", gap: "20px", flexWrap: "wrap" }}>
                      <Checkbox
                        checked={draft.exclude_in_group}
                        onChange={(_, data) =>
                          updateDraft({ exclude_in_group: data.checked as boolean })
                        }
                            label="排除已在目标内的用户"
                      />
                      <Checkbox
                        checked={draft.exclude_privacy_restricted}
                        onChange={(_, data) =>
                          updateDraft({
                            exclude_privacy_restricted: data.checked as boolean,
                          })
                        }
                        label="排除隐私受限的用户"
                      />
                      <Checkbox
                        checked={draft.require_username}
                        onChange={(_, data) =>
                          updateDraft({
                            require_username: data.checked as boolean,
                          })
                        }
                        label="仅邀请有username的用户"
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
                      <h3 className="gmt-block-title">任务执行进度</h3>
                      <Button size="small" appearance="secondary" onClick={() => void loadProgress()} disabled={progressLoading}>
                        {progressLoading ? "刷新中..." : "刷新"}
                      </Button>
                    </div>
                    {progressError ? (
                      <div className="bulk-progress-error" role="alert">
                        执行进度加载失败：{progressError}
                      </div>
                    ) : null}
                    <div className="bulk-progress-overview">
                      <div className="bulk-progress-bar-head">
                        <span>总体进度</span>
                        <strong>{formatCount(progressDone)}/{formatCount(progressTotal)}</strong>
                      </div>
                      <div className="bulk-progress-track">
                        <div className="bulk-progress-fill" style={{ width: `${progressPercent}%` }} />
                      </div>
                      <div className="bulk-progress-percent">{progressPercent.toFixed(2)}% 完成</div>
                    </div>
                  </div>

                  <div className="bulk-progress-card">
                    <h3 className="gmt-block-title">实时统计</h3>
                    {isStopping ? <div className="bulk-progress-error" role="status">正在停止任务，系统正在取消执行账号并移除群/频道管理员权限。</div> : null}
                    <div className="bulk-progress-stats-grid">
                      <div><span>成功邀请</span><strong>{formatCount(progress.success)} 人</strong></div>
                      <div><span>实际成员/订阅者</span><strong>{actualMemberCount === null || actualMemberCount === undefined ? "--" : `${formatCount(actualMemberCount)} 人`}</strong></div>
                      <div><span>等待中</span><strong>{formatCount(waitingCount)} 人</strong></div>
                      <div><span>失败</span><strong>{formatCount(progress.failed)} 人</strong></div>
                      <div><span>已跳过</span><strong>{formatCount(progress.skipped)} 人</strong></div>
                      <div><span>准备中账号</span><strong>{formatCount(progress.preparing_accounts)} 个</strong></div>
                      <div><span>邀请中账号</span><strong>{formatCount(progress.working_accounts)} 个</strong></div>
                      <div><span>冷却中账号</span><strong>{formatCount(progress.cooling_accounts)} 个</strong></div>
                      <div><span>遇限流账号</span><strong>{formatCount(progress.floodwait_accounts)} 个</strong></div>
                      <div><span>异常账号</span><strong>{formatCount(progress.error_accounts)} 个</strong></div>
                      <div><span>已运行时间</span><strong>{formatReadableDuration(runtimeSeconds)}</strong></div>
                      <div><span>下次邀请时间</span><strong>{nextInviteText}</strong></div>
                      <div><span>已完成账号</span><strong>{formatCount(progress.completed_accounts)} 个</strong></div>
                      <div title={executionAccountsInGroupTitle}><span>执行账号在目标内</span><strong className={progress.execution_accounts_in_group_error ? "bulk-progress-stat-error" : undefined}>{executionAccountsInGroupText} 个</strong></div>
                    </div>
                  </div>

                </section>
              )}
            </div>
          </DialogContent>

          <DialogActions className="bulk-invite-dialog-actions">
            <Button onClick={onClose} disabled={busy}>
              取消
            </Button>
            {editingTask?.id ? (
              <Button
                appearance="secondary"
                onClick={() => void handleResetAccountStates()}
                disabled={busy}
              >
                {resettingAccountStates ? "重置中..." : "重置账号状态"}
              </Button>
            ) : null}
            <Button
              appearance="secondary"
              onClick={() => handleSave("draft")}
              disabled={busy}
            >
              {saving && !starting ? "保存中..." : "保存"}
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
                aria-label="外部导入联系人"
                className="task-inline-panel task-inline-panel-wide bulk-contact-library-panel"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>外部导入联系人</h3>
                </div>
                <div className="task-inline-panel-body">
                  <textarea
                    className="group-message-textarea group-message-import-textarea"
                    value={contactImportText}
                    onChange={(e) => setContactImportText(e.target.value)}
                    placeholder="每行一个 username 或 user_id"
                  />
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setContactImportOpen(false)}>取消</Button>
                  <Button appearance="secondary" onClick={() => setContactImportText("")}>
                    清空
                  </Button>
                  <Button
                    appearance="primary"
                    onClick={() => void importContactsFromText()}
                    disabled={!contactImportText.trim()}
                  >
                    导入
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
                aria-label="从联系人库选择"
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>从联系人库选择</h3>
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
                    <option value="customers">客户</option>
                    <option value="contacts">普通联系人</option>
                  </select>
                  <Input
                    className="task-resource-picker-search"
                    placeholder="搜索用户名、昵称、ID或标签"
                    value={librarySearch}
                    onChange={(_, data) => setLibrarySearch(data.value)}
                  />
                  <Button size="small" onClick={() => { setLibraryPage(1); void loadContactLibrary(librarySearch, librarySource, 1); }}>
                    搜索
                  </Button>
                  <Button size="small" appearance="secondary" onClick={() => { setLibrarySearch(""); setLibraryPage(1); void loadContactLibrary("", librarySource, 1); }}>
                    重置
                  </Button>
                </div>

                <div className="task-inline-panel-body">
                  <div className="task-resource-picker-table bulk-contact-library-picker">
                    <div className="task-resource-picker-header">
                      <span>
                        <input
                          aria-label="全选联系人库"
                          checked={allLibraryContactsSelected}
                          disabled={libraryContacts.length === 0}
                          onChange={(event) => toggleAllLibraryContacts(event.target.checked)}
                          type="checkbox"
                        />
                      </span>
                      <span>用户名 / ID</span>
                      <span>昵称</span>
                      <span>标签</span>
                      <span>入库时间</span>
                    </div>
                    <div className="task-resource-picker-body bulk-contact-library-body">
                      {libraryLoading ? (
                        <div className="group-message-data-table-empty">正在加载联系人库...</div>
                      ) : libraryContacts.length === 0 ? (
                        <div className="group-message-data-table-empty">联系人库暂无可选联系人。</div>
                      ) : (
                        libraryContacts.map((item) => {
                          const identity = item.username || item.telegram_user_id;
                          return (
                            <label className="task-resource-picker-row" key={item.id}>
                              <span>
                                <input
                                  aria-label={`选择联系人 ${identity}`}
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
                        {libraryTotal} 条 · 第 {libraryPage}/{libraryTotalPages} 页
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
                          上一页
                        </button>
                        <button
                          disabled={libraryPage >= libraryTotalPages || libraryLoading}
                          onClick={() => {
                            const nextPage = Math.min(libraryTotalPages, libraryPage + 1);
                            showLibraryPage(libraryAllContacts, nextPage);
                          }}
                          type="button"
                        >
                          下一页
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="task-inline-panel-actions">
                  <span className="task-inline-panel-note">
                    已选 {selectedLibraryKeys.size} 项
                  </span>
                  <Button onClick={() => setContactLibraryOpen(false)}>取消</Button>
                  <Button
                    appearance="secondary"
                    disabled={libraryLoading || libraryTotal === 0}
                    onClick={() => void importFilteredContactsFromLibrary()}
                  >
                    导入筛选的所有联系人
                  </Button>
                  <Button
                    appearance="primary"
                    disabled={selectedLibraryKeys.size === 0}
                    onClick={() => void importFromLibrary()}
                  >
                    导入选中联系人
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
