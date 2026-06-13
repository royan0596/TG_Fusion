import { type MouseEvent, useEffect, useRef, useState } from "react";
import { pinyin } from "pinyin-pro";
import {
  Button,
  DataGrid,
  DataGridBody,
  DataGridCell,
  DataGridHeader,
  DataGridHeaderCell,
  DataGridRow,
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogSurface,
  DialogTitle,
  FluentProvider,
  Input,
  Label,
  Menu,
  MenuItem,
  MenuList,
  MenuPopover,
  MenuTrigger,
  Select,
  Tab,
  TabList,
  TableColumnDefinition,
  createTableColumn,
  webLightTheme,
} from "@fluentui/react-components";
import packageJson from "../package.json";
import starCoreLogo from "./assets/star-core-logo.svg";
import { ActiveUserCollectTaskDialog, type ActiveUserCollectTaskPayload } from "./active-user-collect-task-dialog";
import { GroupMessageTaskDialog, type GroupMessageRecord, type GroupMessageTaskPayload } from "./group-message-task-dialog";
import { BulkInviteTaskDialog, type BulkInviteTaskPayload } from "./bulk-invite-task-dialog";
import { AccountNurtureTaskDialog, type AccountNurtureTaskPayload } from "./account-nurture-task-dialog";
import { TaskDialogShell } from "./task-dialog-shell";
import { TgResourcesView } from "./tg-resources-view";
import { CustomersView } from "./customers-view";
import { LicensePanel, type LicenseState } from "./license-view";

type Health = { ok: boolean; app: string; version: string; time: string };
type Summary = { mode: string; data_dir: string; online_account_count?: number; license?: LicenseState | null; modules: Array<{ name: string; status: string }> };
type Account = { id: number; group_id: number | null; api_profile_id: number | null; api_source?: string; proxy_id: number | null; proxy_timeout_seconds?: number | null; phone: string; display_name: string; group_name: string; status: string; message_notifications_enabled?: boolean; joined_group_count?: number; joined_group_count_synced_at?: string; joined_group_count_error?: string; session_path: string; created_at: string; updated_at: string; api_profile_name?: string; proxy_name?: string; group_proxy_name?: string };
type AccountLoginDevice = { current: boolean; device_model: string; platform: string; system_version: string; app_name: string; app_version: string; api_id: number; ip: string; country: string; region: string; date_created: string; date_active: string };
type AccountProfile = { full_name: string; username: string; bio: string; avatar_url: string };
type AccountProfileDraft = AccountProfile & { avatarFile: File | null; avatarPreviewUrl: string; avatarDataUrl: string };
type LocalImageItem = { name: string; path: string; data_url: string };
type BulkProgress = { running: boolean; total: number; done: number; success: number; failed: number; current: string; message: string; errors: string[] };
type BulkUsernameRule = "random_prefix_sequence" | "random_prefix_phone" | "name_phone" | "random_prefix_digits";
type AccountGroup = { id: number; name: string; description: string; api_profile_id: number | null; default_proxy_id?: number | null; risk_policy: string; account_count: number; api_profile_name?: string; proxy_name?: string };
type GroupDraft = { name: string; description: string; api_profile_id: string; default_proxy_source: "inherit" | "manual" | "subscription"; default_proxy_id: string; risk_policy: string };
type AccountsResponse = { items: Account[]; total: number };
type LegacyImportResponse = { ok: boolean; imported: number; updated: number; skipped: number; message: string };
type PageKey = "tasks" | "customers" | "accounts" | "groups" | "proxies" | "knowledge" | "logs" | "settings";
type ProxyRow = { id: number; name: string; proxy_type: string; proxy_host: string; proxy_port: number; username: string; password: string; secret: string; enabled: number; account_usage_count: number; group_usage_count: number; is_valid: number; last_test_result: string; last_tested_at: string; source_type?: string; source_subscription_id?: number | null; source_node_key?: string; updated_at: string };
type ProxySubscriptionNodePreview = { name: string; type: string; server: string; port: number; latency_ms?: number | null; test_status?: string; assigned_port?: number | null; node_key?: string; _node_index?: number | null };
type ProxySubscriptionRow = { id: number; name: string; subscription_url: string; enabled: number | boolean; listen_start_port: number; port_count: number; nodes_per_group: number; strategy: string; region_filter: string; node_count: number; node_summary: string; nodes: ProxySubscriptionNodePreview[]; preview_nodes: ProxySubscriptionNodePreview[]; last_refresh_at: string; last_error: string; created_at: string; updated_at: string };
type ProxyRuntimeStatus = { ok: boolean; running: boolean; pid: number | null; message: string; enabled_node_count: number; supported_node_count: number; listen_ports: number[]; config_path: string; binary_path: string; missing_binary: boolean; last_error: string; updated_at: string };
type LogRow = { id: number; created_at: string; level: string; event_type: string; message: string; details: string };
type RiskRow = { key: string; name: string; hour: number; day: number; dm_interval_seconds: number; join_day: number; gmsg_hour: number; gmsg_day: number; cross_group_message_interval_seconds: number; passive_reply_unlimited: boolean | number; note: string; color: string };
type KnowledgeBase = { id: number; name: string; content: string; is_default: boolean | number; created_at: string; updated_at: string };
type Settings = { session_dir: string; tdata_dir: string; log_dir: string; socks5_port_start: number; socks5_port_end: number; debug_mode: boolean; ai_mode: string; ai_provider: string; ai_api_key: string; ai_model_name: string; ai_base_url: string };
type ProxyDraft = { name: string; proxy_type: "socks5" | "mtproto"; proxy_host: string; proxy_port: string; username: string; password: string; secret: string };
type ProxySubscriptionDraft = { name: string; subscription_url: string };
type AccountDraft = { phone: string; display_name: string; group_id: string; api_profile_id: string; proxy_source: "inherit" | "manual" | "subscription"; proxy_id: string; session_path: string };
type LoginAccountDraft = AccountDraft & { code: string; password: string; login_id: string; authorized: boolean; password_required: boolean; loading: boolean; message: string };
type RiskDraft = { name: string; hour: string; day: string; dm_interval_seconds: string; join_day: string; gmsg_hour: string; gmsg_day: string; cross_group_message_interval_seconds: string; passive_reply_unlimited: boolean; note: string; color: string };
type KnowledgeBaseDraft = { name: string; content: string; is_default: boolean };
type ApiProfile = { id: number; name: string; api_id: string; api_hash: string; device_model: string; system_version: string; app_version: string; lang_code: string; system_lang_code: string; lang_pack: string; description: string; is_default: boolean | number };
type ApiProfileDraft = Omit<ApiProfile, "id">;
type TaskGroupDraft = {
  group_link: string;
  group_name: string;
  member_count: number;
  account_ids: number[];
  assigned_account_id?: number | null;
};
type TaskDraft = {
  name: string;
  category: string;
  behavior_mode: string;
  daily_user_trigger_limit: number;
  monitor_collect_group_links: boolean;
  skip_join_monitor: boolean;
  poll_interval_seconds: number;
  auto_collect_customers: boolean;
  keywords: string;
  first_reply_templates: string;
  forward_as_original: boolean;
  ai_prompt_enabled: boolean;
  enable_group_profile: boolean;
  ai_followup_enabled: boolean;
  ai_knowledge_base_source: string;
  ai_knowledge_base_id: number | null;
  ai_knowledge_base: string;
  ai_followup_auto_handoff_keywords: string;
  ai_followup_safety_mode: string;
  ai_intent_enabled: boolean;
  ai_intent_prompt: string;
  ai_intent_match_action: string;
  forward_append_context: boolean;
  task_groups: TaskGroupDraft[];
  group_links: string[];
  account_ids: number[];
  group_message_config?: Record<string, unknown>;
  active_user_collect_config?: Record<string, unknown>;
  // 批量邀请任务相关字段
  contact_list?: string[];
  invites_per_account?: number;
  invite_interval_seconds?: number;
  max_concurrent_accounts?: number;
  creator_account_id?: number;
  exclude_in_group?: boolean;
  exclude_privacy_restricted?: boolean;
  require_username?: boolean;
  account_prepare_strategy?: string;
  deputy_admin_ids?: number[];
  join_interval_seconds?: number;
  admin_setup_interval_seconds?: number;
  bootstrap_admin_count?: number;
  enable_prepare_accounts?: boolean;
  enable_account_rotation?: boolean;
  account_cooldown_hours?: number;
  rotation_check_interval_seconds?: number;
  status: string;
};
type TaskRow = TaskDraft & {
  id: number;
  created_at: string;
  updated_at: string;
  group_total?: number;
  monitoring_group_count?: number;
  account_total?: number;
  account_normal_count?: number;
  account_exception_count?: number;
  runtime_seconds?: number;
  hit_count?: number;
  send_total?: number;
  send_success_count?: number;
  send_failed_count?: number;
  send_skipped_count?: number;
  send_pending_count?: number;
  // 批量邀请任务进度字段
  progress?: number;
  success_count?: number;
  failed_count?: number;
  pending_count?: number;
  skipped_count?: number;
  contact_count?: number;
  preparing_accounts?: number;
  working_accounts?: number;
  cooling_accounts?: number;
  // 账号养号任务字段
  nurture_strategy?: string;
  nurture_total_accounts?: number;
  nurture_online_accounts?: number;
  nurture_completed_accounts?: number;
  nurture_current_round?: number;
  nurture_total_rounds?: number;
  nurture_total_actions?: number;
  nurture_messages_sent?: number;
  nurture_reactions_made?: number;
  nurture_groups_joined?: number;
};
type BulkInviteWarmupChoice = "warmup" | "direct" | "continue" | "cancel";
type BulkInviteWarmupDialogState = {
  open: boolean;
  mode: "warmup" | "proxy_preflight";
  taskName: string;
  errorMessage: string;
  invalidProxyAccounts: number;
  totalAccounts: number;
  reasonCounts: Record<string, number>;
};

type BulkInviteCardStats = {
  total: number;
  success: number;
  failed: number;
  skipped: number;
  pending: number;
  running: number;
  other: number;
  percent: number;
};
type TaskConversation = { id: number; task_id: number; task_name: string; target_display_name: string; status: string; reason: string; updated_at: string; hit_keyword: string; source_group_link: string; source_group_name?: string; reply_mode: string; notifications_enabled: boolean; account_id?: number | null; account_phone?: string; account_display_name?: string; verification_type?: string; group_link?: string };
type ForwardRecord = { id: number; task_id: number; task_name: string; group_name: string; group_link: string; keyword: string; target_name: string; status: string; error_message: string; updated_at: string };
type TaskMessage = { id: number; conversation_id: number; role: string; text: string; created_at: string; verification_buttons?: string };
type VerificationButton = { text?: string; type?: string; url?: string; action_hint?: string };
type AppUpdate = { version: string; downloadAndInstall: (onEvent?: (event: { event: string; data?: { contentLength?: number; chunkLength?: number } }) => void) => Promise<void> };
type UpdateNotice = { status: "hidden" | "available" | "downloading" | "installing"; version?: string; progress?: number };

const AI_PROVIDER_DEFAULTS: Record<string, { label: string; baseUrl: string; model: string }> = {
  openai: { label: "OpenAI", baseUrl: "https://api.openai.com/v1", model: "gpt-4.1-mini" },
  deepseek: { label: "DeepSeek", baseUrl: "https://api.deepseek.com/v1", model: "deepseek-chat" },
  openrouter: { label: "OpenRouter", baseUrl: "https://openrouter.ai/api/v1", model: "openai/gpt-4.1-mini" },
  kimi: { label: "Kimi", baseUrl: "https://api.moonshot.cn/v1", model: "moonshot-v1-8k" },
  qwen: { label: "通义千问", baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
  doubao: { label: "豆包", baseUrl: "https://ark.cn-beijing.volces.com/api/v3", model: "doubao-1-5-lite-32k-250115" },
  zhipu: { label: "智谱 AI", baseUrl: "https://open.bigmodel.cn/api/paas/v4", model: "glm-4-flash" },
  gemini: { label: "Gemini", baseUrl: "https://generativelanguage.googleapis.com/v1beta", model: "gemini-1.5-flash" },
};

declare global {
  interface Window {
    __TAURI_INTERNALS__?: unknown;
    pywebview?: { api?: { minimize?: () => void; toggle_maximize?: () => void; close?: () => void; choose_session?: () => Promise<string | null>; choose_directory?: () => Promise<string | null>; save_json_file?: (filename: string, content: string) => Promise<boolean> } };
  }
}

const API_BASE = new URLSearchParams(window.location.search).get("api_base") || "http://127.0.0.1:8765";
const APP_VERSION = packageJson.version;
const AVATAR_UPLOAD_SIZE = 512;
const AVATAR_UPLOAD_QUALITY = 0.82;

async function startWindowDrag() {
  if (!window.__TAURI_INTERNALS__) return;
  const { getCurrentWindow } = await import("@tauri-apps/api/window");
  await getCurrentWindow().startDragging();
}

const TITLE_BAR_INTERACTIVE_SELECTOR = "button, a, input, textarea, select, [role='button'], [role='tab'], [role='menuitem'], [contenteditable='true'], [data-window-no-drag='true']";

function isInteractiveTitleBarTarget(target: EventTarget | null) {
  const element = target instanceof Element ? target : target instanceof Node ? target.parentElement : null;
  return Boolean(element?.closest(TITLE_BAR_INTERACTIVE_SELECTOR));
}

function handleTitleBarMouseDown(event: MouseEvent<HTMLElement>) {
  if (event.button !== 0 || isInteractiveTitleBarTarget(event.target)) return;
  void startWindowDrag();
}

async function stopBackendProcess() {
  if (!window.__TAURI_INTERNALS__) return;
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("stop_backend_process");
}

async function stopUpdateTargets() {
  try {
    await requestJson("/api/proxy-runtime/stop", { method: "POST" });
  } catch {
    // best-effort cleanup only
  }
  try {
    await stopBackendProcess();
  } catch {
    // best-effort cleanup only
  }
  await new Promise((resolve) => window.setTimeout(resolve, 1500));
}

async function minimizeWindow() {
  if (window.__TAURI_INTERNALS__) {
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    await getCurrentWindow().minimize();
    return;
  }
  window.pywebview?.api?.minimize?.();
}

async function toggleMaximizeWindow() {
  if (window.__TAURI_INTERNALS__) {
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    await getCurrentWindow().toggleMaximize();
    return;
  }
  window.pywebview?.api?.toggle_maximize?.();
}

async function closeWindow() {
  if (window.__TAURI_INTERNALS__) {
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    await getCurrentWindow().close();
    return;
  }
  window.pywebview?.api?.close?.();
}

const PAGES: Array<{ key: PageKey; label: string; description: string }> = [
  { key: "tasks", label: "控制台", description: "批量监听、引流与执行状态总览" },
  { key: "customers", label: "客户库", description: "潜在客户资产池、标签与跟进状态" },
  { key: "accounts", label: "账号库", description: "Telegram 账号资产与会话状态" },
  { key: "groups", label: "群/频道库", description: "群与频道资源池、分类与可用性" },
  { key: "proxies", label: "代理", description: "代理池、连通性与绑定关系" },
  { key: "knowledge", label: "知识库", description: "AI续聊产品资料与营销话术库" },
  { key: "logs", label: "日志", description: "运行日志与系统事件追踪" },
  { key: "settings", label: "系统配置", description: "授权、系统参数、AI配置与风控模板" },
];

const EMPTY_TASK_DRAFT: TaskDraft = {
  name: "",
  category: "monitor",
  behavior_mode: "dm",
  daily_user_trigger_limit: 1,
  monitor_collect_group_links: true,
  skip_join_monitor: true,
  poll_interval_seconds: 15,
  auto_collect_customers: true,
  keywords: "",
  first_reply_templates: "",
  forward_as_original: false,
  ai_prompt_enabled: true,
  enable_group_profile: false,
  ai_followup_enabled: true,
  ai_knowledge_base_source: "default",
  ai_knowledge_base_id: null,
  ai_knowledge_base: "",
  ai_followup_auto_handoff_keywords: "",
  ai_followup_safety_mode: "balanced",
  ai_intent_enabled: true,
  ai_intent_prompt: "",
  ai_intent_match_action: "skip",
  forward_append_context: false,
  task_groups: [],
  group_links: [],
  account_ids: [],
  status: "draft",
};

function normalizeTaskGroupLink(value: string) {
  return value.trim().toLowerCase().replace(/^https?:\/\//i, "").replace(/^(?:t\.me|telegram\.me)\//i, "").replace(/^@/, "").replace(/^\//, "").replace(/\/$/, "");
}

function splitTaskKeywords(value: string) {
  return value.split(/[\n,，]+/).map((item) => item.trim()).filter(Boolean);
}

function availabilityFromSendPermission(status?: string) {
  if (status === "can_send") return "can_send";
  if (status === "muted") return "muted";
  if (status === "channel") return "read_only";
  return "accessible";
}

function formatGroupPermissionSuffix(status?: string, slowModeSeconds?: number) {
  if (status === "can_send") return slowModeSeconds ? ` · 可发言，慢速 ${slowModeSeconds}s` : " · 可发言";
  if (status === "muted") return " · 禁言";
  if (status === "read_only") return " · 只读";
  return "";
}

function sortTaskAccountIds(availableAccounts: Account[], ids: number[]) {
  const order = new Map(availableAccounts.map((account, index) => [account.id, index]));
  return Array.from(new Set(ids)).filter((id) => availableAccounts.some((account) => account.id === id)).sort((left, right) => (order.get(left) ?? Number.MAX_SAFE_INTEGER) - (order.get(right) ?? Number.MAX_SAFE_INTEGER));
}

function rebalanceTaskGroups(taskGroups: TaskGroupDraft[], accountIds: number[], availableAccounts: Account[]) {
  const sortedAccountIds = sortTaskAccountIds(availableAccounts, accountIds);
  return taskGroups.map((group, index) => ({
    ...group,
    account_ids: sortedAccountIds.length > 0 ? [sortedAccountIds[index % sortedAccountIds.length]] : [],
  }));
}

const EMPTY_ACCOUNT_DRAFT: AccountDraft = { phone: "", display_name: "", group_id: "", api_profile_id: "", proxy_source: "inherit", proxy_id: "", session_path: "" };
const EMPTY_ACCOUNT_PROFILE_DRAFT: AccountProfileDraft = { full_name: "", username: "", bio: "", avatar_url: "", avatarFile: null, avatarPreviewUrl: "", avatarDataUrl: "" };
const EMPTY_LOGIN_ACCOUNT_DRAFT: LoginAccountDraft = { ...EMPTY_ACCOUNT_DRAFT, code: "", password: "", login_id: "", authorized: false, password_required: false, loading: false, message: "" };
const EMPTY_PROXY_DRAFT: ProxyDraft = { name: "", proxy_type: "socks5", proxy_host: "", proxy_port: "", username: "", password: "", secret: "" };
const EMPTY_PROXY_SUBSCRIPTION_DRAFT: ProxySubscriptionDraft = { name: "", subscription_url: "" };
const EMPTY_RISK_DRAFT: RiskDraft = { name: "", hour: "0", day: "0", dm_interval_seconds: "0", join_day: "0", gmsg_hour: "0", gmsg_day: "0", cross_group_message_interval_seconds: "0", passive_reply_unlimited: false, note: "", color: "#0F6CBD" };
const EMPTY_KNOWLEDGE_BASE_DRAFT: KnowledgeBaseDraft = { name: "", content: "", is_default: false };

export function App() {
  type FeedbackState = { tone: "success" | "error"; text: string; sticky?: boolean };
  const [activePage, setActivePage] = useState<PageKey>("tasks");
  const [health, setHealth] = useState<Health | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [license, setLicense] = useState<LicenseState | null>(null);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [accountGroups, setAccountGroups] = useState<AccountGroup[]>([]);
  const [selectedGroupId, setSelectedGroupId] = useState<number | null>(null);
  const [groupDialogOpen, setGroupDialogOpen] = useState(false);
  const [accountDialogOpen, setAccountDialogOpen] = useState(false);
  const [loginAccountDialogOpen, setLoginAccountDialogOpen] = useState(false);
  const [accountDeleteDialogOpen, setAccountDeleteDialogOpen] = useState(false);
  const [sessionImportDialogOpen, setSessionImportDialogOpen] = useState(false);
  const [groupDeleteDialogOpen, setGroupDeleteDialogOpen] = useState(false);
  const [editingAccountId, setEditingAccountId] = useState<number | null>(null);
  const [editingGroupId, setEditingGroupId] = useState<number | null>(null);
  const [deletingAccountId, setDeletingAccountId] = useState<number | null>(null);
  const [deletingGroupId, setDeletingGroupId] = useState<number | null>(null);
  const [proxyDialogOpen, setProxyDialogOpen] = useState(false);
  const [proxyBulkDialogOpen, setProxyBulkDialogOpen] = useState(false);
  const [proxyDeleteDialogOpen, setProxyDeleteDialogOpen] = useState(false);
  const [proxySubscriptionDialogOpen, setProxySubscriptionDialogOpen] = useState(false);
  const [taskDialogOpen, setTaskDialogOpen] = useState(false);
  const [groupMessageTaskDialogOpen, setGroupMessageTaskDialogOpen] = useState(false);
  const [bulkInviteTaskDialogOpen, setBulkInviteTaskDialogOpen] = useState(false);
  const [accountNurtureTaskDialogOpen, setAccountNurtureTaskDialogOpen] = useState(false);
  const [riskDialogOpen, setRiskDialogOpen] = useState(false);
  const [riskDeleteDialogOpen, setRiskDeleteDialogOpen] = useState(false);
  const [apiDialogOpen, setApiDialogOpen] = useState(false);
  const [apiDeleteDialogOpen, setApiDeleteDialogOpen] = useState(false);
  const [knowledgeDialogOpen, setKnowledgeDialogOpen] = useState(false);
  const [knowledgeDeleteDialogOpen, setKnowledgeDeleteDialogOpen] = useState(false);
  const [editingProxyId, setEditingProxyId] = useState<number | null>(null);
  const [editingProxySubscriptionId, setEditingProxySubscriptionId] = useState<number | null>(null);
  const [editingTaskId, setEditingTaskId] = useState<number | null>(null);
  const [editingRiskKey, setEditingRiskKey] = useState<string | null>(null);
  const [editingApiProfileId, setEditingApiProfileId] = useState<number | null>(null);
  const [editingKnowledgeBaseId, setEditingKnowledgeBaseId] = useState<number | null>(null);
  const [deletingProxyId, setDeletingProxyId] = useState<number | null>(null);
  const [deletingProxySubscriptionId, setDeletingProxySubscriptionId] = useState<number | null>(null);
  const [deletingRiskKey, setDeletingRiskKey] = useState<string | null>(null);
  const [deletingApiProfileId, setDeletingApiProfileId] = useState<number | null>(null);
  const [deletingKnowledgeBaseId, setDeletingKnowledgeBaseId] = useState<number | null>(null);
  const [groupDraft, setGroupDraft] = useState<GroupDraft>({ name: "", description: "", api_profile_id: "", default_proxy_source: "inherit", default_proxy_id: "", risk_policy: "trusted" });
  const [accountDraft, setAccountDraft] = useState<AccountDraft>(EMPTY_ACCOUNT_DRAFT);
  const [loginAccountDraft, setLoginAccountDraft] = useState<LoginAccountDraft>(EMPTY_LOGIN_ACCOUNT_DRAFT);
  const [proxyDraft, setProxyDraft] = useState<ProxyDraft>(EMPTY_PROXY_DRAFT);
  const [proxySubscriptionDraft, setProxySubscriptionDraft] = useState<ProxySubscriptionDraft>(EMPTY_PROXY_SUBSCRIPTION_DRAFT);
  const [proxyBulkText, setProxyBulkText] = useState("");
  const [riskDraft, setRiskDraft] = useState<RiskDraft>(EMPTY_RISK_DRAFT);
  const [knowledgeDraft, setKnowledgeDraft] = useState<KnowledgeBaseDraft>(EMPTY_KNOWLEDGE_BASE_DRAFT);
  const [apiDraft, setApiDraft] = useState<ApiProfileDraft>({ name: "", api_id: "", api_hash: "", device_model: "", system_version: "", app_version: "", lang_code: "", system_lang_code: "", lang_pack: "", description: "", is_default: false });
  const [accountTotal, setAccountTotal] = useState(0);
  const [selectedAccountIds, setSelectedAccountIds] = useState<Set<number>>(new Set());
  const [selectedProxyIds, setSelectedProxyIds] = useState<Set<number>>(new Set());
  const [accountsLoading, setAccountsLoading] = useState(false);
  const [accountsImporting, setAccountsImporting] = useState(false);
  const [accountsError, setAccountsError] = useState("");
  const [accountsMessage, setAccountsMessage] = useState("");
  const [proxies, setProxies] = useState<ProxyRow[]>([]);
  const [proxySubscriptions, setProxySubscriptions] = useState<ProxySubscriptionRow[]>([]);
  const [proxyRuntimeStatus, setProxyRuntimeStatus] = useState<ProxyRuntimeStatus | null>(null);
  const [tasks, setTasks] = useState<TaskRow[]>([]);
  const [taskConversations, setTaskConversations] = useState<TaskConversation[]>([]);
  const [forwardRecords, setForwardRecords] = useState<ForwardRecord[]>([]);
  const [tgResources, setTgResources] = useState<Array<{ id: number; link: string; display_link: string; title: string; kind: string }>>([]);
  const [logs, setLogs] = useState<LogRow[]>([]);
  const [riskTemplates, setRiskTemplates] = useState<RiskRow[]>([]);
  const [knowledgeBases, setKnowledgeBases] = useState<KnowledgeBase[]>([]);
  const [apiProfiles, setApiProfiles] = useState<ApiProfile[]>([]);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [settingsDraft, setSettingsDraft] = useState<Settings | null>(null);
  const [aiTesting, setAiTesting] = useState(false);
  const [taskDraft, setTaskDraft] = useState<TaskDraft>(EMPTY_TASK_DRAFT);
  const [taskSaving, setTaskSaving] = useState(false);
  const [taskStarting, setTaskStarting] = useState(false);
  const [taskStatusChanging, setTaskStatusChanging] = useState(false);
  const [activeUserCollectTaskDialogOpen, setActiveUserCollectTaskDialogOpen] = useState(false);
  const [activeUserCollectTaskSaving, setActiveUserCollectTaskSaving] = useState(false);
  const [activeUserCollectTaskStarting, setActiveUserCollectTaskStarting] = useState(false);
  const [activeUserCollectTaskStatusChanging, setActiveUserCollectTaskStatusChanging] = useState(false);
  const [editingActiveUserCollectTask, setEditingActiveUserCollectTask] = useState<TaskRow | null>(null);
  const [groupMessageTaskSaving, setGroupMessageTaskSaving] = useState(false);
  const [groupMessageTaskStarting, setGroupMessageTaskStarting] = useState(false);
  const [groupMessageTaskStatusChanging, setGroupMessageTaskStatusChanging] = useState(false);
  const [editingGroupMessageTask, setEditingGroupMessageTask] = useState<TaskRow | null>(null);
  const [groupMessageRecords, setGroupMessageRecords] = useState<GroupMessageRecord[]>([]);
  const [bulkInviteTaskSaving, setBulkInviteTaskSaving] = useState(false);
  const [bulkInviteTaskStarting, setBulkInviteTaskStarting] = useState(false);
  const [bulkInviteTaskStatusChanging, setBulkInviteTaskStatusChanging] = useState(false);
  const [editingBulkInviteTask, setEditingBulkInviteTask] = useState<TaskRow | null>(null);
  const [bulkInviteWarmupDialog, setBulkInviteWarmupDialog] = useState<BulkInviteWarmupDialogState>({ open: false, mode: "warmup", taskName: "", errorMessage: "", invalidProxyAccounts: 0, totalAccounts: 0, reasonCounts: {} });
  const bulkInviteWarmupResolverRef = useRef<((choice: BulkInviteWarmupChoice) => void) | null>(null);
  const [accountNurtureTaskSaving, setAccountNurtureTaskSaving] = useState(false);
  const [accountNurtureTaskStarting, setAccountNurtureTaskStarting] = useState(false);
  const [accountNurtureTaskStatusChanging, setAccountNurtureTaskStatusChanging] = useState(false);
  const [editingAccountNurtureTask, setEditingAccountNurtureTask] = useState<TaskRow | null>(null);
  const [refreshingTaskGroupIndex, setRefreshingTaskGroupIndex] = useState<number | null>(null);
  const [taskPreviewOpen, setTaskPreviewOpen] = useState(false);
  const [taskPreviewLoading, setTaskPreviewLoading] = useState(false);
  const [taskPreviewItems, setTaskPreviewItems] = useState<string[]>([]);
  const [taskPreviewError, setTaskPreviewError] = useState("");
  const [sessionImportDraft, setSessionImportDraft] = useState({ directory: "", group_id: "", api_profile_id: "", proxy_source: "inherit" as "inherit" | "manual" | "subscription", proxy_id: "" });
  const [feedback, setFeedback] = useState<FeedbackState | null>(null);
  const [error, setError] = useState("");
  const pendingUpdateRef = useRef<AppUpdate | null>(null);
  const [updateNotice, setUpdateNotice] = useState<UpdateNotice>({ status: "hidden" });

  useEffect(() => {
    if (!feedback) return;
    if (feedback.sticky) return;
    const timer = window.setTimeout(() => setFeedback(null), 2600);
    return () => window.clearTimeout(timer);
  }, [feedback]);

  function showProgress(text: string) {
    setFeedback({ tone: "success", text, sticky: true });
  }

  function showFeedback(tone: "success" | "error", text: string) {
    setFeedback({ tone, text });
  }

  function closeBulkInviteWarmupDialog(choice: BulkInviteWarmupChoice) {
    const resolver = bulkInviteWarmupResolverRef.current;
    bulkInviteWarmupResolverRef.current = null;
    setBulkInviteWarmupDialog({ open: false, mode: "warmup", taskName: "", errorMessage: "", invalidProxyAccounts: 0, totalAccounts: 0, reasonCounts: {} });
    resolver?.(choice);
  }

  function askBulkInviteWarmup(taskName: string, errorMessage = "") {
    return new Promise<BulkInviteWarmupChoice>((resolve) => {
      bulkInviteWarmupResolverRef.current = resolve;
      setBulkInviteWarmupDialog({ open: true, mode: "warmup", taskName, errorMessage, invalidProxyAccounts: 0, totalAccounts: 0, reasonCounts: {} });
    });
  }

  function askBulkInviteProxyPreflight(taskName: string, result: { total_accounts?: number; invalid_proxy_accounts?: number; reason_counts?: Record<string, number> }) {
    return new Promise<BulkInviteWarmupChoice>((resolve) => {
      bulkInviteWarmupResolverRef.current = resolve;
      setBulkInviteWarmupDialog({
        open: true,
        mode: "proxy_preflight",
        taskName,
        errorMessage: "",
        invalidProxyAccounts: Number(result.invalid_proxy_accounts || 0),
        totalAccounts: Number(result.total_accounts || 0),
        reasonCounts: result.reason_counts || {},
      });
    });
  }

  async function startBulkInviteTaskWithProxyWarmupPrompt(taskId: number, taskName = "批量邀请群/频道任务") {
    const preflightResult = await requestJson<{ ok?: boolean; message?: string; total_accounts?: number; invalid_proxy_accounts?: number; has_invalid_proxy_accounts?: boolean; reason_counts?: Record<string, number> }>(`/api/tasks/${taskId}/proxy-preflight`, {
      method: "GET",
    });
    if (preflightResult?.ok && preflightResult.has_invalid_proxy_accounts) {
      const preflightChoice = await askBulkInviteProxyPreflight(taskName, preflightResult);
      if (preflightChoice === "cancel") {
        setFeedback({ tone: "error", text: "已取消启动批量邀请任务" });
        return { ok: false, cancelled: true };
      }
    } else if (preflightResult && !preflightResult.ok) {
      setFeedback({ tone: "error", text: preflightResult.message || "执行账号代理配置检查失败" });
      return { ok: false };
    }

    let choice = await askBulkInviteWarmup(taskName);
    if (choice === "cancel") {
      setFeedback({ tone: "error", text: "已取消启动批量邀请任务" });
      return { ok: false, cancelled: true };
    }
    while (choice === "warmup") {
      setFeedback({ tone: "success", text: "正在预热本任务绑定的代理节点，请稍候。", sticky: true });
      const warmupResult = await requestJson<{ ok?: boolean; message?: string; tested?: number; skipped?: number }>(`/api/tasks/${taskId}/proxy-warmup`, {
        method: "POST",
      });
      if (warmupResult?.ok) {
        setFeedback({ tone: "success", text: `代理预热完成：测速 ${warmupResult.tested || 0} 个，跳过 ${warmupResult.skipped || 0} 个。正在启动任务...`, sticky: true });
        break;
      }
      choice = await askBulkInviteWarmup(taskName, warmupResult?.message || "代理预热失败");
      if (choice === "cancel") {
        setFeedback({ tone: "error", text: warmupResult?.message || "代理预热失败，已取消启动" });
        return { ok: false, cancelled: true };
      }
    }
    const startResult = await requestJson<{ ok?: boolean; license_blocked?: boolean; message?: string }>(`/api/tasks/${taskId}/status`, {
      method: "POST",
      body: JSON.stringify({ status: "running" }),
    });
    if (startResult?.license_blocked) {
      setFeedback({ tone: "error", text: startResult.message || "当前套餐运行任务已达上限，升级 PRO 版可并行运行更多任务。" });
      await refreshTasks();
      return { ok: false, license_blocked: true };
    }
    if (!startResult?.ok) {
      setFeedback({ tone: "error", text: startResult?.message || "批量邀请群/频道任务启动失败" });
      await refreshTasks();
      return { ok: false };
    }
    return { ok: true };
  }

  useEffect(() => {
    if (!window.__TAURI_INTERNALS__) return;
    let cancelled = false;
    async function checkForUpdate() {
      try {
        const { check } = await import("@tauri-apps/plugin-updater");
        const update = await check();
        if (cancelled || !update) return;
        pendingUpdateRef.current = update as AppUpdate;
        setUpdateNotice({ status: "available", version: update.version });
      } catch (exc) {
        console.debug("Update check failed", exc);
      }
    }
    void checkForUpdate();
    return () => {
      cancelled = true;
    };
  }, []);

  async function installAppUpdate() {
    const update = pendingUpdateRef.current;
    if (!update || updateNotice.status !== "available") return;
    try {
      await stopUpdateTargets();
      let downloaded = 0;
      let contentLength = 0;
      setUpdateNotice({ status: "downloading", version: update.version, progress: 0 });
      await update.downloadAndInstall((event) => {
        if (event.event === "Started") {
          contentLength = Number(event.data?.contentLength || 0);
          setUpdateNotice({ status: "downloading", version: update.version, progress: 0 });
        } else if (event.event === "Progress") {
          downloaded += Number(event.data?.chunkLength || 0);
          const progress = contentLength > 0 ? Math.min(99, Math.round((downloaded / contentLength) * 100)) : undefined;
          setUpdateNotice({ status: "downloading", version: update.version, progress });
        } else if (event.event === "Finished") {
          setUpdateNotice({ status: "installing", version: update.version });
        }
      });
      setUpdateNotice({ status: "installing", version: update.version });
      const { relaunch } = await import("@tauri-apps/plugin-process");
      await relaunch();
    } catch (exc) {
      setUpdateNotice({ status: "available", version: update.version });
      showFeedback("error", exc instanceof Error ? exc.message : "更新失败，请稍后重试");
    }
  }

  function proxyStatusFeedbackText(result: { ok?: boolean; running?: boolean; message?: string; last_error?: string }, fallback: string) {
    if (result.ok) return result.message || fallback;
    return "代理核心异常，请查看日志";
  }

  useEffect(() => {
    let cancelled = false;
    async function loadStatus() {
      try {
        const [healthResponse, summaryResponse, runtimeResponse] = await Promise.all([fetch(`${API_BASE}/health`), fetch(`${API_BASE}/api/summary`), fetch(`${API_BASE}/api/proxy-runtime/status`)]);
        if (!healthResponse.ok || !summaryResponse.ok || !runtimeResponse.ok) throw new Error("Backend returned an error response");
        const nextHealth = (await healthResponse.json()) as Health;
        const nextSummary = (await summaryResponse.json()) as Summary;
        const nextRuntime = (await runtimeResponse.json()) as ProxyRuntimeStatus;
        if (!cancelled) {
          setHealth(nextHealth);
          setSummary(nextSummary);
          if (nextSummary?.license) setLicense(nextSummary.license);
          setProxyRuntimeStatus(nextRuntime);
          setError("");
        }
      } catch (exc) {
        if (!cancelled) {
          setHealth(null);
          setSummary(null);
          setProxyRuntimeStatus(null);
          setError(exc instanceof Error ? exc.message : "Unable to reach backend");
        }
      }
    }
    loadStatus();
    const timer = window.setInterval(loadStatus, 2500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    if (activePage !== "accounts") return;
    let cancelled = false;
    loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => cancelled });
    loadJson<{ items: AccountGroup[] }>("/api/account-groups").then((data) => !cancelled && setAccountGroups(data.items)).catch(() => !cancelled && setAccountGroups([]));
    loadJson<{ items: ApiProfile[] }>("/api/api-profiles").then((data) => !cancelled && setApiProfiles(data.items)).catch(() => !cancelled && setApiProfiles([]));
    loadJson<{ items: ProxyRow[] }>("/api/proxies").then((data) => !cancelled && setProxies(data.items)).catch(() => !cancelled && setProxies([]));
    loadJson<{ items: ProxySubscriptionRow[] }>("/api/proxy-subscriptions").then((data) => !cancelled && setProxySubscriptions(data.items)).catch(() => !cancelled && setProxySubscriptions([]));
    loadJson<{ items: RiskRow[] }>("/api/risk/templates").then((data) => !cancelled && setRiskTemplates(data.items)).catch(() => !cancelled && setRiskTemplates([]));
    return () => {
      cancelled = true;
    };
  }, [activePage]);

  useEffect(() => {
    setSelectedAccountIds((current) => {
      const validIds = new Set(accounts.map((account) => account.id));
      const next = new Set<number>();
      for (const id of current) {
        if (validIds.has(id)) next.add(id);
      }
      return next;
    });
  }, [accounts]);

  useEffect(() => {
    let cancelled = false;
    if (activePage === "tasks") loadJson<{ items: TaskRow[] }>("/api/tasks").then((data) => !cancelled && setTasks(data.items)).catch(() => !cancelled && setTasks([]));
    if (activePage === "tasks") loadJson<{ items: TaskConversation[] }>("/api/tasks/conversations").then((data) => !cancelled && setTaskConversations(data.items)).catch(() => !cancelled && setTaskConversations([]));
    if (activePage === "tasks") loadJson<{ items: ForwardRecord[] }>("/api/tasks/forward-records").then((data) => !cancelled && setForwardRecords(data.items)).catch(() => !cancelled && setForwardRecords([]));
    if (activePage === "proxies") loadJson<{ items: ProxyRow[] }>("/api/proxies").then((data) => !cancelled && setProxies(data.items)).catch(() => !cancelled && setProxies([]));
    if (activePage === "proxies") loadJson<{ items: ProxySubscriptionRow[] }>("/api/proxy-subscriptions").then((data) => !cancelled && setProxySubscriptions(data.items)).catch(() => !cancelled && setProxySubscriptions([]));
    if (activePage === "proxies") loadJson<ProxyRuntimeStatus>("/api/proxy-runtime/status").then((data) => !cancelled && setProxyRuntimeStatus(data)).catch(() => !cancelled && setProxyRuntimeStatus(null));
    if (activePage === "knowledge") loadJson<{ items: KnowledgeBase[] }>("/api/knowledge-bases").then((data) => !cancelled && setKnowledgeBases(data.items)).catch(() => !cancelled && setKnowledgeBases([]));
    if (activePage === "logs") loadJson<{ items: LogRow[] }>("/api/logs").then((data) => !cancelled && setLogs(data.items)).catch(() => !cancelled && setLogs([]));
    if (activePage === "settings") loadJson<Settings>("/api/settings").then((data) => { if (!cancelled) { setSettings(data); setSettingsDraft(data); } }).catch(() => { if (!cancelled) { setSettings(null); setSettingsDraft(null); } });
    if (activePage === "settings") loadJson<{ items: ApiProfile[] }>("/api/api-profiles").then((data) => !cancelled && setApiProfiles(data.items)).catch(() => !cancelled && setApiProfiles([]));
    if (activePage === "settings") loadJson<{ items: RiskRow[] }>("/api/risk/templates").then((data) => !cancelled && setRiskTemplates(data.items)).catch(() => !cancelled && setRiskTemplates([]));
    return () => {
      cancelled = true;
    };
  }, [activePage]);

  useEffect(() => {
    if (activePage !== "logs") return;
    let cancelled = false;
    async function refreshLiveLogs() {
      try {
        const data = await loadJson<{ items: LogRow[] }>("/api/logs");
        if (!cancelled) setLogs(data.items);
      } catch {
        if (!cancelled) setLogs([]);
      }
    }
    const timer = window.setInterval(refreshLiveLogs, 2000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [activePage]);

  useEffect(() => {
    if (activePage !== "tasks") return;
    let cancelled = false;
    async function refreshLiveTasks() {
      try {
        const [taskData, conversationData, forwardData] = await Promise.all([
          loadJson<{ items: TaskRow[] }>("/api/tasks"),
          loadJson<{ items: TaskConversation[] }>("/api/tasks/conversations"),
          loadJson<{ items: ForwardRecord[] }>("/api/tasks/forward-records"),
        ]);
        if (cancelled) return;
        setTasks(taskData.items);
        setTaskConversations(conversationData.items);
        setForwardRecords(forwardData.items);
      } catch {
        if (cancelled) return;
      }
    }
    const timer = window.setInterval(refreshLiveTasks, 2000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [activePage]);

  async function handleImportLegacy() {
    setAccountsImporting(true);
    setAccountsError("");
    setAccountsMessage("");
    try {
      const response = await fetch(`${API_BASE}/api/accounts/import-legacy`, { method: "POST" });
      if (!response.ok) throw new Error("Import request failed");
      const result = (await response.json()) as LegacyImportResponse;
      if (!result.ok) throw new Error(result.message || "Legacy import failed");
      setAccountsMessage(`导入完成：新增 ${result.imported}，更新 ${result.updated}，跳过 ${result.skipped}`);
      setFeedback({ tone: "success", text: "旧版账号副本导入完成" });
      await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
      const groups = await loadJson<{ items: AccountGroup[] }>("/api/account-groups");
      setAccountGroups(groups.items);
    } catch (exc) {
      setAccountsError(exc instanceof Error ? exc.message : "Legacy import failed");
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "导入失败" });
    } finally {
      setAccountsImporting(false);
    }
  }

  async function refreshTasks() {
    const data = await loadJson<{ items: TaskRow[] }>("/api/tasks");
    setTasks(data.items);
    const conversations = await loadJson<{ items: TaskConversation[] }>("/api/tasks/conversations");
    setTaskConversations(conversations.items);
    const forwards = await loadJson<{ items: ForwardRecord[] }>("/api/tasks/forward-records");
    setForwardRecords(forwards.items);
    if (editingGroupMessageTask?.id) await loadGroupMessageRecords(editingGroupMessageTask.id);
  }

  async function loadGroupMessageRecords(taskId: number) {
    const data = await loadJson<{ items: GroupMessageRecord[] }>(`/api/tasks/${taskId}/group-message-records`);
    setGroupMessageRecords(data.items);
  }

  async function ensureTaskDependenciesLoaded() {
    const [accountsResponse, groupsResponse, knowledgeResponse] = await Promise.all([
      loadJson<AccountsResponse>("/api/accounts"),
      loadJson<{ items: AccountGroup[] }>("/api/account-groups"),
      loadJson<{ items: KnowledgeBase[] }>("/api/knowledge-bases"),
    ]);
    setAccounts(accountsResponse.items);
    setAccountTotal(accountsResponse.total);
    setAccountGroups(groupsResponse.items);
    setKnowledgeBases(knowledgeResponse.items);
  }

  async function openNewGroupMessageTask() {
    await ensureTaskDependenciesLoaded();
    setEditingGroupMessageTask(null);
    setGroupMessageRecords([]);
    setGroupMessageTaskDialogOpen(true);
  }

  async function openNewActiveUserCollectTask() {
    await ensureTaskDependenciesLoaded();
    setEditingActiveUserCollectTask(null);
    setActiveUserCollectTaskDialogOpen(true);
  }

  async function openNewBulkInviteTask() {
    await ensureTaskDependenciesLoaded();
    setEditingBulkInviteTask(null);
    setBulkInviteTaskDialogOpen(true);
  }

  async function openGroupMessageTaskEditor(task: TaskRow) {
    await ensureTaskDependenciesLoaded();
    setEditingGroupMessageTask(task);
    await loadGroupMessageRecords(task.id);
    setGroupMessageTaskDialogOpen(true);
  }

  async function openActiveUserCollectTaskEditor(task: TaskRow) {
    await ensureTaskDependenciesLoaded();
    setEditingActiveUserCollectTask(task);
    setActiveUserCollectTaskDialogOpen(true);
  }

  async function openBulkInviteTaskEditor(task: TaskRow) {
    await ensureTaskDependenciesLoaded();
    try {
      const detail = await loadJson<{ ok?: boolean; item?: TaskRow; message?: string }>(`/api/tasks/bulk-invite/${task.id}`);
      setEditingBulkInviteTask(detail.item || task);
    } catch {
      setEditingBulkInviteTask(task);
    }
    setBulkInviteTaskDialogOpen(true);
  }

  async function openNewAccountNurtureTask() {
    await ensureTaskDependenciesLoaded();
    // 加载群组资源
    try {
      const resources = await loadJson<{ items: Array<{ id: number; link: string; display_link: string; title: string; kind: string }> }>("/api/tg-resources");
      setTgResources(resources.items || []);
    } catch {
      setTgResources([]);
    }
    setEditingAccountNurtureTask(null);
    setAccountNurtureTaskDialogOpen(true);
  }

  async function openAccountNurtureTaskEditor(task: TaskRow) {
    await ensureTaskDependenciesLoaded();
    // 加载群组资源
    try {
      const resources = await loadJson<{ items: Array<{ id: number; link: string; display_link: string; title: string; kind: string }> }>("/api/tg-resources");
      setTgResources(resources.items || []);
    } catch {
      setTgResources([]);
    }
    setEditingAccountNurtureTask(task);
    setAccountNurtureTaskDialogOpen(true);
  }

  async function saveActiveUserCollectTask(draft: ActiveUserCollectTaskPayload, nextStatus: "draft" | "running") {
    if (activeUserCollectTaskSaving) return { ok: false };
    setActiveUserCollectTaskSaving(true);
    setActiveUserCollectTaskStarting(nextStatus === "running");
    setFeedback({ tone: "success", text: nextStatus === "running" ? "联系人采集任务正在保存并启动，请勿重复点击。" : "联系人采集任务正在保存。", sticky: true });
    try {
      const isEditing = Boolean(editingActiveUserCollectTask?.id || draft.id);
      const taskId = editingActiveUserCollectTask?.id || draft.id || null;
      const payload = { ...draft, status: isEditing ? (editingActiveUserCollectTask?.status || draft.status || "draft") : (nextStatus === "running" ? "draft" : nextStatus) };
      let savedTaskId = taskId;
      if (taskId) {
        const updated = await requestJson<{ ok?: boolean; license_blocked?: boolean; message?: string }>(`/api/tasks/${taskId}`, { method: "PUT", body: JSON.stringify(payload) });
        if (updated?.license_blocked) {
          setFeedback({ tone: "error", text: updated.message || "当前套餐限制了任务规模，升级后可继续使用。" });
          return { ok: false };
        }
      } else {
        const created = await requestJson<{ ok?: boolean; id?: number; license_blocked?: boolean; message?: string }>("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
        if (created?.license_blocked) {
          setFeedback({ tone: "error", text: created.message || "当前套餐任务数量已达上限，升级 PRO 版可创建更多任务。" });
          return { ok: false };
        }
        savedTaskId = created.id ?? null;
      }
      if (nextStatus === "running" && savedTaskId) {
        const startResult = await requestJson<{ ok?: boolean; license_blocked?: boolean; message?: string }>(`/api/tasks/${savedTaskId}/status`, { method: "POST", body: JSON.stringify({ status: "running" }) });
        if (startResult?.license_blocked) {
          setFeedback({ tone: "error", text: startResult.message || "当前套餐运行任务已达上限，升级 PRO 版可并行运行更多任务。" });
          await refreshTasks();
          return { ok: false };
        }
      }
      setActiveUserCollectTaskDialogOpen(false);
      setEditingActiveUserCollectTask(null);
      setFeedback({ tone: "success", text: nextStatus === "running" ? "联系人采集任务启动请求已提交，可在任务面板查看进度。" : "联系人采集任务已保存" });
      await refreshTasks();
      return { ok: true, id: savedTaskId || undefined };
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "联系人采集任务保存失败" });
      return { ok: false };
    } finally {
      setActiveUserCollectTaskSaving(false);
      setActiveUserCollectTaskStarting(false);
    }
  }

  async function saveBulkInviteTask(draft: BulkInviteTaskPayload, nextStatus: "draft" | "running") {
    if (bulkInviteTaskSaving) return { ok: false };
    setBulkInviteTaskSaving(true);
    setBulkInviteTaskStarting(nextStatus === "running");
    setFeedback({ tone: "success", text: nextStatus === "running" ? "批量邀请群/频道任务正在保存并启动，请勿重复点击。" : "批量邀请群/频道任务正在保存。", sticky: true });
    
    try {
      const isEditing = Boolean(editingBulkInviteTask?.id || draft.id);
      const taskId = editingBulkInviteTask?.id || draft.id || null;
      
      // 编辑详情可能只回填前 10000 条联系人，截断回填时保留后端真实联系人池。
      const preserveExistingContacts = Boolean(draft.preserve_existing_contacts);
      const contacts = preserveExistingContacts ? [] : draft.contact_list.map(identity => ({
        source: "manual",
        target_identity: identity,
        telegram_user_id: identity,
        username: "",
        display_name: "",
        access_hash: "",
      }));
      
      const payload = { 
        ...draft, 
        contacts,
        preserve_existing_contacts: preserveExistingContacts,
        status: nextStatus === "running" ? "draft" : nextStatus 
      };
      
      let savedTaskId: number | undefined = taskId || undefined;
      
      if (taskId) {
        // 更新现有任务
        const updated = await requestJson<{ ok?: boolean; message?: string }>(`/api/tasks/bulk-invite/${taskId}`, { 
          method: "PUT", 
          body: JSON.stringify(payload) 
        });
        if (!updated?.ok) {
          setFeedback({ tone: "error", text: updated?.message || "批量邀请群/频道任务更新失败" });
          return { ok: false };
        }
      } else {
        // 创建新任务
        const created = await requestJson<{ ok?: boolean; id?: number; message?: string }>("/api/tasks/bulk-invite", { 
          method: "POST", 
          body: JSON.stringify(payload) 
        });
        if (!created?.ok) {
          setFeedback({ tone: "error", text: created?.message || "批量邀请群/频道任务创建失败" });
          return { ok: false };
        }
        savedTaskId = created.id;
      }
       
      // 如果需要启动任务
      if (nextStatus === "running" && savedTaskId) {
        const startResult = await startBulkInviteTaskWithProxyWarmupPrompt(savedTaskId, draft.name || "批量邀请群/频道任务");
        if (!startResult.ok) {
          return { ok: false };
        }
      }
      
      setBulkInviteTaskDialogOpen(false);
      setEditingBulkInviteTask(null);
      setFeedback({ tone: "success", text: nextStatus === "running" ? "批量邀请群/频道任务已创建并启动" : "批量邀请群/频道任务草稿已保存" });
      
      // 刷新任务列表
      if (activePage === "tasks") {
        loadJson<{ items: TaskRow[] }>("/api/tasks").then((data) => setTasks(data.items)).catch(() => setTasks([]));
      }
      
      return { ok: true, id: savedTaskId };
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "批量邀请群/频道任务保存失败" });
      return { ok: false };
    } finally {
      setBulkInviteTaskSaving(false);
      setBulkInviteTaskStarting(false);
    }
  }

  async function saveAccountNurtureTask(payload: AccountNurtureTaskPayload, nextStatus: "draft" | "running") {
    if (accountNurtureTaskSaving) return { ok: false };
    setAccountNurtureTaskSaving(true);
    setAccountNurtureTaskStarting(nextStatus === "running");
    setFeedback({ tone: "success", text: nextStatus === "running" ? "账号养号任务正在保存并启动，请勿重复点击。" : "账号养号任务正在保存。", sticky: true });
    try {
      const isEditing = Boolean(editingAccountNurtureTask?.id || payload.id);
      const taskId = editingAccountNurtureTask?.id || payload.id || null;
      const finalPayload = { ...payload, status: isEditing ? (editingAccountNurtureTask?.status || payload.status || "draft") : (nextStatus === "running" ? "draft" : nextStatus) };
      let savedTaskId = taskId;
      
      if (taskId) {
        const updated = await requestJson<{ ok?: boolean; license_blocked?: boolean; message?: string }>(`/api/tasks/nurture/${taskId}`, { method: "PUT", body: JSON.stringify(finalPayload) });
        if (updated?.license_blocked) {
          setFeedback({ tone: "error", text: updated.message || "当前套餐限制了任务规模，升级后可继续使用。" });
          return { ok: false };
        }
        if (!updated?.ok) {
          setFeedback({ tone: "error", text: updated?.message || "账号养号任务更新失败" });
          return { ok: false };
        }
      } else {
        const created = await requestJson<{ ok?: boolean; id?: number; license_blocked?: boolean; message?: string }>("/api/tasks/nurture", { method: "POST", body: JSON.stringify(finalPayload) });
        if (created?.license_blocked) {
          setFeedback({ tone: "error", text: created.message || "当前套餐限制了任务规模，升级后可继续使用。" });
          return { ok: false };
        }
        if (!created?.ok || !created.id) {
          setFeedback({ tone: "error", text: created?.message || "账号养号任务创建失败" });
          return { ok: false };
        }
        savedTaskId = created.id;
      }
      
      if (nextStatus === "running" && savedTaskId) {
        const startResult = await requestJson<{ ok?: boolean; license_blocked?: boolean; message?: string }>(`/api/tasks/${savedTaskId}/status`, {
          method: "POST",
          body: JSON.stringify({ status: "running" }),
        });
        if (startResult?.license_blocked) {
          setFeedback({ tone: "error", text: startResult.message || "当前套餐运行任务已达上限，升级 PRO 版可并行运行更多任务。" });
          await refreshTasks();
          return { ok: false };
        }
        if (!startResult?.ok) {
          setFeedback({ tone: "error", text: startResult?.message || "账号养号任务启动失败" });
          await refreshTasks();
          return { ok: false };
        }
      }
      
      setAccountNurtureTaskDialogOpen(false);
      setEditingAccountNurtureTask(null);
      setFeedback({ tone: "success", text: nextStatus === "running" ? "账号养号任务已创建并启动" : "账号养号任务草稿已保存" });
      
      if (activePage === "tasks") {
        loadJson<{ items: TaskRow[] }>("/api/tasks").then((data) => setTasks(data.items)).catch(() => setTasks([]));
      }
      
      return { ok: true, id: savedTaskId };
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "账号养号任务保存失败" });
      return { ok: false };
    } finally {
      setAccountNurtureTaskSaving(false);
      setAccountNurtureTaskStarting(false);
    }
  }

  async function saveGroupMessageTask(draft: GroupMessageTaskPayload, nextStatus: "draft" | "running") {
    if (groupMessageTaskSaving) return;
    setGroupMessageTaskSaving(true);
    setGroupMessageTaskStarting(nextStatus === "running");
    setFeedback({ tone: "success", text: nextStatus === "running" ? "群发任务正在保存并启动，请勿重复点击。" : "群发任务正在保存。", sticky: true });
    try {
      const isEditing = Boolean(editingGroupMessageTask?.id || draft.id);
      const taskId = editingGroupMessageTask?.id || draft.id || null;
      const payload = { ...draft, status: isEditing ? (editingGroupMessageTask?.status || draft.status || "draft") : (nextStatus === "running" ? "draft" : nextStatus) };
      let savedTaskId = taskId;
      if (taskId) {
        const updated = await requestJson<{ ok?: boolean; license_blocked?: boolean; message?: string }>(`/api/tasks/${taskId}`, { method: "PUT", body: JSON.stringify(payload) });
        if (updated?.license_blocked) {
          setFeedback({ tone: "error", text: updated.message || "当前套餐限制了任务规模，升级后可继续使用。" });
          return;
        }
      } else {
        const created = await requestJson<{ ok?: boolean; id?: number; license_blocked?: boolean; message?: string }>("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
        if (created?.license_blocked) {
          setFeedback({ tone: "error", text: created.message || "当前套餐任务数量已达上限，升级 PRO 版可创建更多任务。" });
          return;
        }
        savedTaskId = created.id ?? null;
      }
      if (nextStatus === "running" && savedTaskId) {
        const startResult = await requestJson<{ ok?: boolean; license_blocked?: boolean; message?: string }>(`/api/tasks/${savedTaskId}/status`, { method: "POST", body: JSON.stringify({ status: "running" }) });
        if (startResult?.license_blocked) {
          setFeedback({ tone: "error", text: startResult.message || "当前套餐运行任务已达上限，升级 PRO 版可并行运行更多任务。" });
          await refreshTasks();
          return;
        }
      }
      setGroupMessageTaskDialogOpen(false);
      setEditingGroupMessageTask(null);
      setGroupMessageRecords([]);
      setFeedback({ tone: "success", text: nextStatus === "running" ? "群发任务启动请求已提交，可在任务面板和发送记录中查看进度。" : "群发任务已保存" });
      await refreshTasks();
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "群发任务保存失败" });
    } finally {
      setGroupMessageTaskSaving(false);
      setGroupMessageTaskStarting(false);
    }
  }

  async function refreshGroupMessageSnapshot(index: number, groupLink: string, accountIds: number[]) {
    try {
      const result = await requestJson<{ ok: boolean; message?: string; source?: string; item?: { group_link: string; group_name: string; member_count: number; availability?: string; send_permission_status?: string; slow_mode_seconds?: number } }>("/api/tasks/refresh-group-snapshot", { method: "POST", body: JSON.stringify({ group_link: groupLink, account_ids: accountIds }) });
      if (!result.ok || !result.item) {
        setFeedback({ tone: "error", text: result.message || "群信息刷新失败" });
        return null;
      }
      const groupStatus = result.item.availability || availabilityFromSendPermission(result.item.send_permission_status);
      setFeedback({ tone: "success", text: `群信息已刷新：${result.item.group_name} · ${result.item.member_count} 人${formatGroupPermissionSuffix(groupStatus, result.item.slow_mode_seconds)}` });
      return { group_name: result.item.group_name, member_count: Number(result.item.member_count || 0), group_status: groupStatus };
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "群信息刷新失败" });
      return null;
    }
  }

  async function retryGroupMessageRecord(recordId: number) {
    await requestJson(`/api/tasks/group-message-records/${recordId}/retry`, { method: "POST" });
    if (editingGroupMessageTask?.id) await loadGroupMessageRecords(editingGroupMessageTask.id);
    setFeedback({ tone: "success", text: "群发记录已重新排队" });
  }

  async function retryGroupMessageFailedRecords(taskId: number) {
    await requestJson(`/api/tasks/${taskId}/group-message-records/retry-failed`, { method: "POST" });
    await loadGroupMessageRecords(taskId);
    setFeedback({ tone: "success", text: "失败群发记录已重新排队" });
  }

  async function previewGroupMessageAi(prompt: string, sampleGroups: Array<{ group_name: string; group_link: string }>) {
    const data = await requestJson<{ items: string[]; total: number; message?: string }>("/api/tasks/preview-group-messages", {
      method: "POST",
      body: JSON.stringify({ prompt, sample_groups: sampleGroups, count: 3 }),
    });
    if (!data.items.length && data.message) throw new Error(data.message);
    return data.items;
  }

  async function saveTask(nextStatus?: TaskDraft["status"]) {
    if (taskSaving) return;
    if (!taskDraft.name.trim()) {
      setFeedback({ tone: "error", text: "任务名称为必填项" });
      return;
    }
    setTaskSaving(true);
    setTaskStarting(nextStatus === "running");
    setFeedback({ tone: "success", text: nextStatus === "running" ? "任务正在保存并启动，账号连接和监听准备可能需要一点时间，请勿重复点击。" : "任务正在保存，请稍候。", sticky: true });
    try {
      const isEditing = Boolean(editingTaskId);
      const cleanedGroups = taskDraft.task_groups
        .map((item) => ({
          group_link: String(item.group_link || "").trim(),
          group_name: String(item.group_name || "").trim(),
          member_count: Math.max(0, Number(item.member_count || 0)),
          account_ids: Array.isArray(item.account_ids) ? item.account_ids.map(Number).filter((id) => Number.isInteger(id) && id > 0) : [],
        }))
        .filter((item) => item.group_link)
        .filter((item, index, source) => source.findIndex((candidate) => normalizeTaskGroupLink(candidate.group_link) === normalizeTaskGroupLink(item.group_link)) === index)
        .map((item) => ({ ...item, group_name: item.group_name || normalizeTaskGroupLink(item.group_link) || "未命名群" }));
      const selectedAccountIds = sortTaskAccountIds(accounts, taskDraft.account_ids.length > 0 ? taskDraft.account_ids : cleanedGroups.flatMap((item) => item.account_ids || []));
      const balancedGroups = rebalanceTaskGroups(cleanedGroups, selectedAccountIds, accounts);
      const strictValidation = nextStatus === "running" || (isEditing && taskDraft.status === "running");
      if (strictValidation) {
        if (balancedGroups.length === 0) {
          setFeedback({ tone: "error", text: "请至少添加 1 个目标任务群" });
          return;
        }
        if (selectedAccountIds.length === 0) {
          setFeedback({ tone: "error", text: "请至少添加 1 个任务账号" });
          return;
        }
        if (balancedGroups.some((item) => !item.account_ids.length)) {
          setFeedback({ tone: "error", text: "目标任务群未完成账号分配" });
          return;
        }
        if (balancedGroups.some((item) => !item.group_link.trim())) {
          setFeedback({ tone: "error", text: "存在无效的群链接，请检查后重试" });
          return;
        }
        if (splitTaskKeywords(taskDraft.keywords).length === 0) {
          setFeedback({ tone: "error", text: "请先填写关键词" });
          return;
        }
        if (!taskDraft.first_reply_templates.trim()) {
          setFeedback({ tone: "error", text: taskDraft.behavior_mode === "forward" ? "请先填写转发目标" : "请先填写首句模板或 AI 提示词" });
          return;
        }
        if (taskDraft.ai_intent_enabled && !taskDraft.ai_intent_prompt.trim()) {
          setFeedback({ tone: "error", text: "已开启 AI 意向判断，请填写判断提示词" });
          return;
        }
      }
      const payload = {
        ...taskDraft,
        category: "monitor",
        task_groups: balancedGroups,
        group_links: balancedGroups.map((item) => item.group_link),
        account_ids: selectedAccountIds,
        status: isEditing ? taskDraft.status : (nextStatus === "running" ? "draft" : nextStatus ?? taskDraft.status),
      };
      let savedTaskId = editingTaskId;
      if (editingTaskId) {
        const updated = await requestJson<{ ok?: boolean; license_blocked?: boolean; message?: string }>(`/api/tasks/${editingTaskId}`, { method: "PUT", body: JSON.stringify(payload) });
        if (updated?.license_blocked) {
          setFeedback({ tone: "error", text: updated.message || "当前套餐限制了任务规模，升级后可继续使用。" });
          return;
        }
      } else {
        const created = await requestJson<{ ok?: boolean; id?: number; license_blocked?: boolean; message?: string }>("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
        if (created?.license_blocked) {
          setFeedback({ tone: "error", text: created.message || "当前套餐任务数量已达上限，升级 PRO 版可创建更多任务。" });
          return;
        }
        savedTaskId = created.id ?? null;
      }
      if (nextStatus === "running" && savedTaskId && (!isEditing || taskDraft.status !== "running")) {
        const startResult = await requestJson<{ ok?: boolean; license_blocked?: boolean; message?: string }>(`/api/tasks/${savedTaskId}/status`, { method: "POST", body: JSON.stringify({ status: "running" }) });
        if (startResult?.license_blocked) {
          setFeedback({ tone: "error", text: startResult.message || "当前套餐运行任务已达上限，升级 PRO 版可并行运行更多任务。" });
          await refreshTasks();
          return;
        }
      }
      setTaskDraft(EMPTY_TASK_DRAFT);
      setEditingTaskId(null);
      setTaskDialogOpen(false);
      setFeedback({ tone: "success", text: nextStatus === "running" ? "任务启动请求已提交，后台正在准备账号和监听链路，可在日志中查看进度。" : "任务已保存" });
      await refreshTasks();
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "任务保存失败" });
    } finally {
      setTaskSaving(false);
      setTaskStarting(false);
    }
  }

  async function previewTaskFirstReplies() {
    if (!taskDraft.ai_prompt_enabled) return;
    setTaskPreviewOpen(true);
    setTaskPreviewLoading(true);
    setTaskPreviewError("");
    setTaskPreviewItems([]);
    try {
      const data = await requestJson<{ items: string[]; total: number; message?: string }>("/api/tasks/preview-first-replies", {
        method: "POST",
        body: JSON.stringify({
          keywords: taskDraft.keywords,
          prompt: taskDraft.first_reply_templates,
          count: 5,
        }),
      });
      if (!data.items.length) {
        setTaskPreviewError(data.message || "生成失败，请先检查 AI 配置。\n如果还未填写 AI API Key，请先到设置里补充。".replace("\n", " "));
      } else {
        setTaskPreviewItems(data.items);
      }
    } catch (exc) {
      setTaskPreviewError(exc instanceof Error ? exc.message : "生成失败，请检查 AI 配置");
    } finally {
      setTaskPreviewLoading(false);
    }
  }

  function closeTaskPreview() {
    setTaskPreviewOpen(false);
    window.setTimeout(() => {
      const activeElement = document.activeElement as HTMLElement | null;
      activeElement?.blur?.();
    }, 0);
  }

  async function refreshTaskGroupSnapshot(index: number, groupLink: string, accountIds: number[]) {
    setRefreshingTaskGroupIndex(index);
    try {
      const result = await requestJson<{ ok: boolean; message?: string; source?: string; item?: { group_link: string; group_name: string; member_count: number; availability?: string; send_permission_status?: string; slow_mode_seconds?: number } }>("/api/tasks/refresh-group-snapshot", {
        method: "POST",
        body: JSON.stringify({ group_link: groupLink, account_ids: accountIds }),
      });
      if (!result.ok || !result.item) {
        setFeedback({ tone: "error", text: result.message || "群信息刷新失败" });
        return;
      }
      setTaskDraft((current) => {
        const nextGroups = current.task_groups.map((item, itemIndex) => itemIndex === index ? { ...item, group_name: result.item?.group_name || item.group_name, member_count: Number(result.item?.member_count || 0) } : item);
        return { ...current, task_groups: nextGroups, group_links: nextGroups.map((item) => item.group_link), account_ids: Array.from(new Set(nextGroups.flatMap((item) => item.account_ids || []))) };
      });
      const groupStatus = result.item.availability || availabilityFromSendPermission(result.item.send_permission_status);
      setFeedback({ tone: "success", text: `群信息已刷新：${result.item.group_name} · ${result.item.member_count} 人${formatGroupPermissionSuffix(groupStatus, result.item.slow_mode_seconds)}${result.source === "public_preview" ? "（网页预览）" : ""}` });
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "群信息刷新失败" });
    } finally {
      setRefreshingTaskGroupIndex(null);
    }
  }

  async function openTaskEditor(task: TaskRow) {
    await ensureTaskDependenciesLoaded();
    setEditingTaskId(task.id);
    setTaskDraft({
      name: task.name,
      category: task.category,
      behavior_mode: task.behavior_mode,
      daily_user_trigger_limit: Number(task.daily_user_trigger_limit || 0),
      monitor_collect_group_links: Boolean(task.monitor_collect_group_links),
      skip_join_monitor: Boolean(task.skip_join_monitor),
      poll_interval_seconds: Number(task.poll_interval_seconds || 5),
      auto_collect_customers: task.auto_collect_customers !== undefined ? Boolean(task.auto_collect_customers) : true,
      keywords: task.keywords,
      first_reply_templates: task.first_reply_templates || "",
      forward_as_original: Boolean(task.forward_as_original),
      ai_prompt_enabled: Boolean(task.ai_prompt_enabled),
      enable_group_profile: Boolean(task.enable_group_profile),
      ai_followup_enabled: Boolean(task.ai_followup_enabled),
      ai_knowledge_base_source: task.ai_knowledge_base_source || "default",
      ai_knowledge_base_id: task.ai_knowledge_base_id ? Number(task.ai_knowledge_base_id) : null,
      ai_knowledge_base: task.ai_knowledge_base || "",
      ai_followup_auto_handoff_keywords: task.ai_followup_auto_handoff_keywords || "",
      ai_followup_safety_mode: task.ai_followup_safety_mode || "balanced",
      ai_intent_enabled: Boolean(task.ai_intent_enabled),
      ai_intent_prompt: task.ai_intent_prompt || "",
      ai_intent_match_action: task.ai_intent_match_action || "skip",
      forward_append_context: Boolean(task.forward_append_context),
      task_groups: task.task_groups || [],
      group_links: task.group_links || [],
      account_ids: task.account_ids || [],
      status: task.status,
    });
    setTaskDialogOpen(true);
  }

  async function deleteTaskRow(id: number) {
    await requestJson(`/api/tasks/${id}`, { method: "DELETE" });
    setFeedback({ tone: "success", text: "任务已删除" });
    await refreshTasks();
  }

  async function changeTaskStatus(id: number, status: string) {
    const task = tasks.find((item) => item.id === id);
    if (status === "stopped" && task?.category === "bulk_invite") {
      setFeedback({ tone: "success", text: `任务「${task.name || id}」正在停止，正在取消执行账号并移除临时管理员权限，请勿重复点击。`, sticky: true });
    }
    if (status === "running" && task?.category === "bulk_invite") {
      const startResult = await startBulkInviteTaskWithProxyWarmupPrompt(id, task.name || "批量邀请群/频道任务");
      if (startResult.ok) {
        setFeedback({ tone: "success", text: "批量邀请群/频道任务启动请求已提交，可在任务面板查看进度。" });
        await refreshTasks();
      }
      return;
    }
    const result = await requestJson<{ ok?: boolean; status?: string; license_blocked?: boolean; message?: string }>(`/api/tasks/${id}/status`, { method: "POST", body: JSON.stringify({ status }) });
    if (result?.license_blocked) {
      setFeedback({ tone: "error", text: result.message || "当前套餐运行任务已达上限，升级 PRO 版可并行运行更多任务。" });
      await refreshTasks();
      return;
    }
    if (!result?.ok) {
      setFeedback({ tone: "error", text: result?.message || `任务${status === "running" ? "启动" : "状态切换"}失败` });
      await refreshTasks();
      return;
    }
    setFeedback({ tone: "success", text: result?.message || `任务状态已切换为 ${result?.status || status}` });
    await refreshTasks();
  }

  async function addAccountGroup() {
    if (!groupDraft.name.trim()) {
      setFeedback({ tone: "error", text: "分组名称为必填项" });
      return;
    }
    try {
      if (editingGroupId) {
        await requestJson(`/api/account-groups/${editingGroupId}`, { method: "PUT", body: JSON.stringify({ ...groupDraft, api_profile_id: groupDraft.api_profile_id ? Number(groupDraft.api_profile_id) : null, default_proxy_id: groupDraft.default_proxy_source === "inherit" ? null : groupDraft.default_proxy_id ? Number(groupDraft.default_proxy_id) : null }) });
      } else {
        await requestJson("/api/account-groups", { method: "POST", body: JSON.stringify({ ...groupDraft, api_profile_id: groupDraft.api_profile_id ? Number(groupDraft.api_profile_id) : null, default_proxy_id: groupDraft.default_proxy_source === "inherit" ? null : groupDraft.default_proxy_id ? Number(groupDraft.default_proxy_id) : null }) });
      }
      const groups = await loadJson<{ items: AccountGroup[] }>("/api/account-groups");
      setAccountGroups(groups.items);
      setGroupDraft({ name: "", description: "", api_profile_id: "", default_proxy_source: "inherit", default_proxy_id: "", risk_policy: "trusted" });
      setEditingGroupId(null);
      setGroupDialogOpen(false);
      setFeedback({ tone: "success", text: "分组已保存" });
      await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "分组保存失败" });
    }
  }

  async function deleteAccountGroupRow(id: number) {
    await requestJson(`/api/account-groups/${id}`, { method: "DELETE" });
    setDeletingGroupId(null);
    setGroupDeleteDialogOpen(false);
    const groups = await loadJson<{ items: AccountGroup[] }>("/api/account-groups");
    setAccountGroups(groups.items);
    await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
  }

  async function addAccount() {
    if (!accountDraft.phone.trim()) {
      setFeedback({ tone: "error", text: "手机号为必填项" });
      return;
    }
    try {
      const payload = {
        ...accountDraft,
        group_id: accountDraft.group_id ? Number(accountDraft.group_id) : null,
        api_profile_id: accountDraft.api_profile_id ? Number(accountDraft.api_profile_id) : null,
        api_source: "",
        proxy_id: accountDraft.proxy_source === "inherit" ? null : accountDraft.proxy_id ? Number(accountDraft.proxy_id) : null,
      };
      if (editingAccountId) {
        const updated = await requestJson<{ ok?: boolean; license_blocked?: boolean; message?: string }>(`/api/accounts/${editingAccountId}`, { method: "PUT", body: JSON.stringify(payload) });
        if (updated?.license_blocked) {
          setFeedback({ tone: "error", text: updated.message || "当前套餐限制了账号规模，升级后可继续使用。" });
          return;
        }
      } else {
        const created = await requestJson<{ ok?: boolean; license_blocked?: boolean; message?: string }>("/api/accounts", { method: "POST", body: JSON.stringify(payload) });
        if (created?.license_blocked) {
          setFeedback({ tone: "error", text: created.message || "当前套餐账号数量已达上限，升级 PRO 版可管理更多账号。" });
          return;
        }
      }
      await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
      const groups = await loadJson<{ items: AccountGroup[] }>("/api/account-groups");
      setAccountGroups(groups.items);
      setAccountDraft(EMPTY_ACCOUNT_DRAFT);
      setEditingAccountId(null);
      setAccountDialogOpen(false);
      setFeedback({ tone: "success", text: "账号已保存" });
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "账号保存失败" });
    }
  }

  async function startLoginAccount() {
    if (!loginAccountDraft.phone.trim()) {
      setFeedback({ tone: "error", text: "手机号为必填项" });
      return;
    }
    setLoginAccountDraft((current) => ({ ...current, loading: true, message: "正在发送验证码..." }));
    try {
      const result = await requestJson<{ ok: boolean; login_id?: string; message?: string }>("/api/accounts/login/start", { method: "POST", body: JSON.stringify({ phone: loginAccountDraft.phone, api_profile_id: loginAccountDraft.api_profile_id ? Number(loginAccountDraft.api_profile_id) : null, proxy_id: loginAccountDraft.proxy_source === "inherit" ? null : loginAccountDraft.proxy_id ? Number(loginAccountDraft.proxy_id) : null }) });
      if (!result.ok || !result.login_id) throw new Error(result.message || "验证码发送失败");
      setLoginAccountDraft((current) => ({ ...current, login_id: result.login_id || "", code: "", password: "", password_required: false, authorized: false, loading: false, message: result.message || "验证码已发送" }));
      setFeedback({ tone: "success", text: result.message || "验证码已发送" });
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : "验证码发送失败";
      setLoginAccountDraft((current) => ({ ...current, loading: false, message: text }));
      setFeedback({ tone: "error", text });
    }
  }

  async function confirmLoginAccountCode() {
    if (!loginAccountDraft.login_id) return;
    if (!loginAccountDraft.code.trim()) {
      setFeedback({ tone: "error", text: "验证码为必填项" });
      return;
    }
    setLoginAccountDraft((current) => ({ ...current, loading: true, message: "正在登录..." }));
    try {
      const result = await requestJson<{ ok: boolean; authorized?: boolean; password_required?: boolean; display_name?: string; session_path?: string; message?: string }>(`/api/accounts/login/${loginAccountDraft.login_id}/code`, { method: "POST", body: JSON.stringify({ code: loginAccountDraft.code }) });
      if (!result.ok) throw new Error(result.message || "验证码登录失败");
      setLoginAccountDraft((current) => ({ ...current, display_name: result.display_name || current.display_name, session_path: result.session_path || current.session_path, authorized: Boolean(result.authorized), password_required: Boolean(result.password_required), loading: false, message: result.message || (result.password_required ? "请输入二级密码" : "登录成功") }));
      setFeedback({ tone: "success", text: result.message || "登录成功" });
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : "验证码登录失败";
      setLoginAccountDraft((current) => ({ ...current, loading: false, message: text }));
      setFeedback({ tone: "error", text });
    }
  }

  async function confirmLoginAccountPassword() {
    if (!loginAccountDraft.login_id) return;
    if (!loginAccountDraft.password.trim()) {
      setFeedback({ tone: "error", text: "二级密码为必填项" });
      return;
    }
    setLoginAccountDraft((current) => ({ ...current, loading: true, message: "正在验证二级密码..." }));
    try {
      const result = await requestJson<{ ok: boolean; authorized?: boolean; display_name?: string; session_path?: string; message?: string }>(`/api/accounts/login/${loginAccountDraft.login_id}/password`, { method: "POST", body: JSON.stringify({ password: loginAccountDraft.password }) });
      if (!result.ok) throw new Error(result.message || "二级密码登录失败");
      setLoginAccountDraft((current) => ({ ...current, display_name: result.display_name || current.display_name, session_path: result.session_path || current.session_path, authorized: Boolean(result.authorized), password_required: false, loading: false, message: result.message || "登录成功" }));
      setFeedback({ tone: "success", text: result.message || "登录成功" });
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : "二级密码登录失败";
      setLoginAccountDraft((current) => ({ ...current, loading: false, message: text }));
      setFeedback({ tone: "error", text });
    }
  }

  async function saveLoginAccount() {
    if (!loginAccountDraft.login_id || !loginAccountDraft.authorized) {
      setFeedback({ tone: "error", text: "请先完成登录" });
      return;
    }
    setLoginAccountDraft((current) => ({ ...current, loading: true, message: "正在保存账号..." }));
    try {
      const payload = {
        ...loginAccountDraft,
        group_id: loginAccountDraft.group_id ? Number(loginAccountDraft.group_id) : null,
        api_profile_id: loginAccountDraft.api_profile_id ? Number(loginAccountDraft.api_profile_id) : null,
        api_source: "",
        proxy_id: loginAccountDraft.proxy_source === "inherit" ? null : loginAccountDraft.proxy_id ? Number(loginAccountDraft.proxy_id) : null,
      };
      const result = await requestJson<{ ok: boolean; message?: string }>(`/api/accounts/login/${loginAccountDraft.login_id}/save`, { method: "POST", body: JSON.stringify(payload) });
      if (!result.ok) throw new Error(result.message || "账号保存失败");
      await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
      const groups = await loadJson<{ items: AccountGroup[] }>("/api/account-groups");
      setAccountGroups(groups.items);
      setLoginAccountDraft(EMPTY_LOGIN_ACCOUNT_DRAFT);
      setLoginAccountDialogOpen(false);
      setFeedback({ tone: "success", text: result.message || "账号已登录并保存" });
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : "账号保存失败";
      setLoginAccountDraft((current) => ({ ...current, loading: false, message: text }));
      setFeedback({ tone: "error", text });
    }
  }

  async function closeLoginAccountDialog() {
    const loginId = loginAccountDraft.login_id;
    setLoginAccountDialogOpen(false);
    setLoginAccountDraft(EMPTY_LOGIN_ACCOUNT_DRAFT);
    if (loginId) {
      try {
        await requestJson(`/api/accounts/login/${loginId}`, { method: "DELETE" });
      } catch {
        // best-effort cleanup only
      }
    }
  }

  async function deleteAccountRow(id: number) {
    await requestJson(`/api/accounts/${id}`, { method: "DELETE" });
    setSelectedAccountIds((current) => {
      const next = new Set(current);
      next.delete(id);
      return next;
    });
    setDeletingAccountId(null);
    setAccountDeleteDialogOpen(false);
    await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
  }

  async function bulkDeleteSelectedAccounts() {
    const accountIds = Array.from(selectedAccountIds);
    if (accountIds.length === 0) return;
    await requestJson("/api/accounts/bulk-delete", { method: "POST", body: JSON.stringify({ account_ids: accountIds }) });
    setSelectedAccountIds(new Set());
    setFeedback({ tone: "success", text: "选中账号已删除" });
    await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
  }

  async function bulkMoveSelectedAccountsToGroup(groupId: number | null) {
    const accountIds = Array.from(selectedAccountIds);
    if (accountIds.length === 0) return;
    const result = await requestJson<{ ok: boolean; updated: number; group_name?: string }>("/api/accounts/bulk-move-group", {
      method: "POST",
      body: JSON.stringify({ account_ids: accountIds, group_id: groupId }),
    });
    if (result.ok) {
      setSelectedAccountIds(new Set());
      setFeedback({ tone: "success", text: `已移动 ${result.updated} 个账号到${result.group_name || "未分组"}` });
      await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
      const groups = await loadJson<{ items: AccountGroup[] }>("/api/account-groups");
      setAccountGroups(groups.items);
    } else {
      setFeedback({ tone: "error", text: "批量变更分组失败" });
    }
  }

  async function setBulkInviteTaskStatusFromDialog(taskId: number, status: "running" | "stopped") {
    if (bulkInviteTaskStatusChanging) return;
    setBulkInviteTaskStatusChanging(true);
    try {
      await changeTaskStatus(taskId, status);
      setEditingBulkInviteTask((current) => current?.id === taskId ? { ...current, status } : current);
    } finally {
      setBulkInviteTaskStatusChanging(false);
    }
  }

  async function setActiveUserCollectTaskStatusFromDialog(taskId: number, status: "running" | "stopped") {
    if (activeUserCollectTaskStatusChanging) return;
    setActiveUserCollectTaskStatusChanging(true);
    try {
      await changeTaskStatus(taskId, status);
      setEditingActiveUserCollectTask((current) => current?.id === taskId ? { ...current, status } : current);
    } finally {
      setActiveUserCollectTaskStatusChanging(false);
    }
  }

  async function setMonitorTaskStatusFromDialog(taskId: number, status: "running" | "stopped") {
    if (taskStatusChanging) return;
    setTaskStatusChanging(true);
    try {
      await changeTaskStatus(taskId, status);
      setTaskDraft((current) => ({ ...current, status }));
    } finally {
      setTaskStatusChanging(false);
    }
  }

  async function setGroupMessageTaskStatusFromDialog(taskId: number, status: "running" | "stopped") {
    if (groupMessageTaskStatusChanging) return;
    setGroupMessageTaskStatusChanging(true);
    try {
      await changeTaskStatus(taskId, status);
      setEditingGroupMessageTask((current) => current?.id === taskId ? { ...current, status } : current);
    } finally {
      setGroupMessageTaskStatusChanging(false);
    }
  }

  async function setAccountNurtureTaskStatusFromDialog(taskId: number, status: "running" | "stopped") {
    if (accountNurtureTaskStatusChanging) return;
    setAccountNurtureTaskStatusChanging(true);
    try {
      await changeTaskStatus(taskId, status);
      setEditingAccountNurtureTask((current) => current?.id === taskId ? { ...current, status } : current);
    } finally {
      setAccountNurtureTaskStatusChanging(false);
    }
  }

  async function bulkOnlineSelectedAccounts() {
    const accountIds = Array.from(selectedAccountIds);
    if (accountIds.length === 0) return;
    setAccounts((current) => current.map((account) => selectedAccountIds.has(account.id) && account.status !== "online" ? { ...account, status: "connecting" } : account));
    try {
      const result = await requestJson<{ ok: boolean; updated: number; failed: number; message: string }>("/api/accounts/bulk-online", {
        method: "POST",
        body: JSON.stringify({ account_ids: accountIds, online: true }),
      });
      setFeedback({ tone: result.ok ? "success" : "error", text: result.message || `批量上线完成：成功 ${result.updated} / ${accountIds.length}` });
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "批量上线失败" });
    } finally {
      await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
    }
  }

  async function bulkOfflineSelectedAccounts() {
    const accountIds = Array.from(selectedAccountIds);
    if (accountIds.length === 0) return;
    setAccounts((current) => current.map((account) => selectedAccountIds.has(account.id) && account.status === "online" ? { ...account, status: "disconnecting" } : account));
    try {
      const result = await requestJson<{ ok: boolean; updated: number; failed: number; message: string }>("/api/accounts/bulk-online", {
        method: "POST",
        body: JSON.stringify({ account_ids: accountIds, online: false }),
      });
      setFeedback({ tone: result.ok ? "success" : "error", text: result.message || `批量下线完成：成功 ${result.updated} / ${accountIds.length}` });
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "批量下线失败" });
    } finally {
      await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
    }
  }

  async function bulkValidateSelectedAccounts() {
    const accountIds = Array.from(selectedAccountIds);
    if (accountIds.length === 0) return;
    setAccounts((current) => current.map((account) => selectedAccountIds.has(account.id) ? { ...account, status: "validating" } : account));
    setFeedback({ tone: "success", text: "批量验证已开始，请查看状态和日志进度" });
    try {
      const result = await requestJson<{ ok: boolean; updated: number; failed: number; message: string }>("/api/accounts/bulk-validate", {
        method: "POST",
        body: JSON.stringify({ account_ids: accountIds }),
      });
      setFeedback({ tone: result.ok ? "success" : "error", text: result.message || `批量验证完成：成功 ${result.updated} / ${accountIds.length}` });
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "批量验证失败" });
    } finally {
      await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
    }
  }

  async function bulkAssignSelectedAccountProxies(sourceType: "manual" | "subscription") {
    const accountIds = Array.from(selectedAccountIds);
    if (accountIds.length === 0) return;
    const label = sourceType === "manual" ? "手工代理" : "机场订阅代理";
    try {
      const result = await requestJson<{ ok: boolean; updated: number; message: string }>("/api/accounts/bulk-assign-proxy", {
        method: "POST",
        body: JSON.stringify({ account_ids: accountIds, source_type: sourceType }),
      });
      setFeedback({ tone: result.ok ? "success" : "error", text: result.message || `已智能分配${label}` });
      await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : `智能分配${label}失败` });
    }
  }

  async function toggleAccountOnline(id: number, online: boolean) {
    setAccounts((current) => current.map((account) => account.id === id ? { ...account, status: online ? "connecting" : "disconnecting" } : account));
    try {
      const result = await requestJson<{ ok: boolean; message?: string; status?: string }>(`/api/accounts/${id}/online`, { method: "POST", body: JSON.stringify({ online }) });
      setFeedback({ tone: result.ok ? "success" : "error", text: result.message || (online ? "账号已上线" : "账号已下线") });
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : (online ? "账号上线失败" : "账号下线失败") });
    } finally {
      await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
    }
  }

  async function toggleAccountMessageNotifications(id: number, enabled: boolean) {
    try {
      const result = await requestJson<{ ok: boolean; message?: string; enabled?: boolean }>(`/api/accounts/${id}/message-notifications`, { method: "POST", body: JSON.stringify({ enabled }) });
      setFeedback({ tone: result.ok ? "success" : "error", text: result.message || (enabled ? "账号接收消息已开启" : "账号接收消息已关闭") });
    } catch (exc) {
      const message = exc instanceof Error && exc.message !== "Failed to fetch" ? exc.message : `后端未响应，${enabled ? "开启" : "关闭"}账号接收消息失败`;
      setFeedback({ tone: "error", text: message });
    } finally {
      await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
    }
  }

  async function validateAccountRow(id: number) {
    setAccounts((current) => current.map((account) => account.id === id ? { ...account, status: "validating" } : account));
    setFeedback({ tone: "success", text: "账号验证已开始，请查看状态和日志进度" });
    const result = await requestJson<{ ok: boolean; message?: string; status?: string }>(`/api/accounts/${id}/validate`, { method: "POST" });
    setFeedback({ tone: result.ok ? "success" : "error", text: result.message || "账号验证已完成" });
    await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
  }

  async function importSessionFiles() {
    if (!sessionImportDraft.directory.trim()) {
      setFeedback({ tone: "error", text: "Session 目录为必填项" });
      return;
    }
    try {
      await requestJson("/api/accounts/import-sessions", {
        method: "POST",
        body: JSON.stringify({
          directory: sessionImportDraft.directory,
          group_id: sessionImportDraft.group_id ? Number(sessionImportDraft.group_id) : null,
          api_profile_id: sessionImportDraft.api_profile_id ? Number(sessionImportDraft.api_profile_id) : null,
          api_source: "",
          proxy_id: sessionImportDraft.proxy_source === "inherit" ? null : sessionImportDraft.proxy_id ? Number(sessionImportDraft.proxy_id) : null,
        }),
      });
      setSessionImportDialogOpen(false);
      setSessionImportDraft({ directory: "", group_id: "", api_profile_id: "", proxy_source: "inherit", proxy_id: "" });
      setFeedback({ tone: "success", text: "Session 导入完成" });
      await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false });
      const groups = await loadJson<{ items: AccountGroup[] }>("/api/account-groups");
      setAccountGroups(groups.items);
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "Session 导入失败" });
    }
  }

  function openGroupEditor(group: AccountGroup) {
    setEditingGroupId(group.id);
    const proxy = proxies.find((item) => item.id === group.default_proxy_id);
    setGroupDraft({ name: group.name, description: group.description, api_profile_id: group.api_profile_id ? String(group.api_profile_id) : "", default_proxy_source: !group.default_proxy_id ? "inherit" : proxy?.source_type === "subscription" ? "subscription" : "manual", default_proxy_id: group.default_proxy_id ? String(group.default_proxy_id) : "", risk_policy: group.risk_policy });
    setGroupDialogOpen(true);
  }

  function openAccountEditor(account: Account) {
    setEditingAccountId(account.id);
    setSelectedGroupId(account.group_id);
      const proxy = proxies.find((item) => item.id === account.proxy_id);
      setAccountDraft({ phone: account.phone, display_name: account.display_name, group_id: account.group_id ? String(account.group_id) : "", api_profile_id: account.api_profile_id ? String(account.api_profile_id) : "", proxy_source: !account.proxy_id ? "inherit" : proxy?.source_type === "subscription" ? "subscription" : "manual", proxy_id: account.proxy_id ? String(account.proxy_id) : "", session_path: account.session_path || "" });
    setAccountDialogOpen(true);
  }

  function confirmDeleteGroup(id: number) {
    setDeletingGroupId(id);
    setGroupDeleteDialogOpen(true);
  }

  function confirmDeleteAccount(id: number) {
    setDeletingAccountId(id);
    setAccountDeleteDialogOpen(true);
  }

  async function refreshLogs() {
    const data = await loadJson<{ items: LogRow[] }>("/api/logs");
    setLogs(data.items);
  }

  async function clearLogRows() {
    await requestJson("/api/logs", { method: "DELETE" });
    await refreshLogs();
  }

  async function refreshProxies() {
    const data = await loadJson<{ items: ProxyRow[] }>("/api/proxies");
    setProxies(data.items);
  }

  async function refreshProxyRuntimeStatus() {
    const data = await loadJson<ProxyRuntimeStatus>("/api/proxy-runtime/status");
    setProxyRuntimeStatus(data);
  }

  async function refreshProxySubscriptions() {
    const data = await loadJson<{ items: ProxySubscriptionRow[] }>("/api/proxy-subscriptions");
    setProxySubscriptions(data.items);
    await refreshProxyRuntimeStatus();
    await refreshProxies();
  }

  async function restartProxyRuntimeNow() {
    const result = await requestJson<ProxyRuntimeStatus>("/api/proxy-runtime/restart", { method: "POST" });
    setProxyRuntimeStatus(result);
    showFeedback(result.ok ? "success" : "error", proxyStatusFeedbackText(result, result.running ? "代理核心已启动" : "代理核心重启完成"));
    await refreshProxies();
  }

  async function stopProxyRuntimeNow() {
    const result = await requestJson<ProxyRuntimeStatus>("/api/proxy-runtime/stop", { method: "POST" });
    setProxyRuntimeStatus(result);
    showFeedback(result.ok ? "success" : "error", proxyStatusFeedbackText(result, "代理核心已停止"));
    await refreshProxies();
  }

  async function refreshProxySubscriptionsWithFeedback() {
    showProgress("正在刷新机场订阅列表...");
    try {
      await refreshProxySubscriptions();
      showFeedback("success", "机场订阅列表已刷新");
    } catch (exc) {
      showFeedback("error", exc instanceof Error ? exc.message : "机场订阅列表刷新失败");
    }
  }

  async function refreshProxySubscriptionRow(id: number) {
    const target = proxySubscriptions.find((item) => item.id === id);
    showProgress(`正在刷新订阅 ${target?.name || id}...`);
    try {
      const result = await requestJson<{ ok: boolean; message: string }>(`/api/proxy-subscriptions/${id}/refresh`, { method: "POST" });
      showFeedback(result.ok ? "success" : "error", result.ok ? result.message : "代理核心异常，请查看日志");
      await refreshProxySubscriptions();
    } catch (exc) {
      showFeedback("error", exc instanceof Error ? exc.message : "订阅刷新失败");
    }
  }

  async function speedTestProxySubscriptionNodes(target: ProxySubscriptionRow, nodes: ProxySubscriptionNodePreview[], options?: { prefix?: string; subscriptionIndex?: number; subscriptionTotal?: number; progressOffset?: number; totalNodes?: number }) {
    let testedCount = 0;
    let successCount = 0;
    for (const node of nodes) {
      const currentNode = (options?.progressOffset ?? 0) + testedCount + 1;
      const totalNodes = options?.totalNodes ?? nodes.length;
      const prefix = options?.prefix || "正在测速订阅";
      const subscriptionText = options?.subscriptionTotal ? ` ${options.subscriptionIndex}/${options.subscriptionTotal}` : "";
      showProgress(`${prefix}${subscriptionText} ${currentNode}/${totalNodes}: ${target.name} / ${node.name}`);
      const result = await requestJson<{ ok: boolean; message: string; node?: ProxySubscriptionNodePreview | null }>(`/api/proxy-subscriptions/${target.id}/speed-test-node`, {
        method: "POST",
        body: JSON.stringify({ node_key: subscriptionNodeKey(node) }),
      });
      if (!result.ok) throw new Error(result.message || "节点测速失败");
      testedCount += 1;
      if (result.node?.test_status === "ok") successCount += 1;
      await refreshProxySubscriptions();
    }
    return { testedCount, successCount };
  }

  async function speedTestProxySubscriptionRow(id: number) {
    const target = proxySubscriptions.find((item) => item.id === id);
    const visibleNodes = ((target?.nodes && target.nodes.length > 0 ? target.nodes : target?.preview_nodes) || []).filter((node) => Boolean(node.server) && Number(node.port || 0) > 0);
    if (!target || visibleNodes.length === 0) {
      showFeedback("error", "请先刷新订阅，当前没有可测速节点");
      return;
    }
    showProgress(`正在测速订阅 ${target.name} 0/${visibleNodes.length}...`);
    try {
      const result = await speedTestProxySubscriptionNodes(target, visibleNodes);
      showFeedback(result.successCount === result.testedCount ? "success" : "error", `测速完成：成功 ${result.successCount} / ${result.testedCount}`);
    } catch (exc) {
      showFeedback("error", exc instanceof Error ? exc.message : "订阅测速失败");
      await refreshProxySubscriptions();
    }
  }


  async function speedTestAllProxySubscriptions() {
    const targets = proxySubscriptions
      .map((item) => ({
        item,
        nodes: ((item.nodes && item.nodes.length > 0 ? item.nodes : item.preview_nodes) || [])
          .filter((node) => Boolean(node.server) && Number(node.port || 0) > 0),
      }))
      .filter(({ nodes }) => nodes.length > 0);
    const totalNodes = targets.reduce((total, target) => total + target.nodes.length, 0);
    if (targets.length === 0 || totalNodes === 0) {
      showFeedback("error", "请先刷新订阅，当前没有可测速节点");
      return;
    }
    showProgress(`正在全部测速 0/${targets.length} 个订阅...`);
    try {
      let successCount = 0;
      let testedNodeCount = 0;
      for (const [index, { item, nodes }] of targets.entries()) {
        try {
          const result = await speedTestProxySubscriptionNodes(item, nodes, {
            prefix: "正在全部测速",
            subscriptionIndex: index + 1,
            subscriptionTotal: targets.length,
            progressOffset: testedNodeCount,
            totalNodes,
          });
          testedNodeCount += result.testedCount;
          successCount += result.successCount;
        } catch (nodeError) {
          console.warn(`订阅测速失败: ${item.name}`, nodeError);
        }
      }
      const summary = `全部测速完成：成功 ${successCount} / ${testedNodeCount || totalNodes}`;
      showFeedback(successCount === (testedNodeCount || totalNodes) ? "success" : "error", summary);
    } catch (exc) {
      showFeedback("error", exc instanceof Error ? exc.message : "全部测速失败");
    }
  }


  async function toggleProxySubscriptionEnabled(id: number, enabled: boolean) {
    const target = proxySubscriptions.find((item) => item.id === id);
    showProgress(`${enabled ? "正在启用" : "正在停用"}订阅 ${target?.name || id}...`);
    try {
      const result = await requestJson<{ ok: boolean; message: string }>(`/api/proxy-subscriptions/${id}/enabled`, { method: "POST", body: JSON.stringify({ enabled }) });
      showFeedback(result.ok ? "success" : "error", result.ok ? result.message : "代理核心异常，请查看日志");
      await refreshProxySubscriptions();
    } catch (exc) {
      showFeedback("error", exc instanceof Error ? exc.message : "订阅启停失败");
    }
  }

  async function addProxy() {
    if (!proxyDraft.name.trim()) {
      setFeedback({ tone: "error", text: "代理名称为必填项" });
      return;
    }
    if (!proxyDraft.proxy_host.trim()) {
      setFeedback({ tone: "error", text: "服务器地址为必填项" });
      return;
    }
    if (!proxyDraft.proxy_port.trim()) {
      setFeedback({ tone: "error", text: "端口为必填项" });
      return;
    }
    if (proxyDraft.proxy_type === "mtproto" && !proxyDraft.secret.trim()) {
      setFeedback({ tone: "error", text: "MTProto Secret 为必填项" });
      return;
    }
    if (editingProxyId) {
      const target = proxies.find((proxy) => proxy.id === editingProxyId);
      if (target?.source_type === "subscription") {
        setFeedback({ tone: "error", text: "订阅同步代理不可手动编辑，请在机场订阅中刷新或调整" });
        return;
      }
    }
    try {
      const payload = { ...proxyDraft, proxy_port: Number(proxyDraft.proxy_port) };
      if (editingProxyId) {
        await requestJson(`/api/proxies/${editingProxyId}`, { method: "PUT", body: JSON.stringify(payload) });
      } else {
        await requestJson("/api/proxies", { method: "POST", body: JSON.stringify(payload) });
      }
      setProxyDraft(EMPTY_PROXY_DRAFT);
      setEditingProxyId(null);
      setProxyDialogOpen(false);
      setFeedback({ tone: "success", text: "代理已保存" });
      await refreshProxies();
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "代理保存失败" });
    }
  }

  function openProxyEditor(proxy: ProxyRow) {
    setEditingProxyId(proxy.id);
    setProxyDraft({ name: proxy.name, proxy_type: proxy.proxy_type === "mtproto" ? "mtproto" : "socks5", proxy_host: proxy.proxy_host, proxy_port: String(proxy.proxy_port || ""), username: proxy.username || "", password: proxy.password || "", secret: proxy.secret || "" });
    setProxyDialogOpen(true);
  }

  async function bulkImportProxies() {
    if (!proxyBulkText.trim()) {
      setFeedback({ tone: "error", text: "请先输入要导入的代理内容" });
      return;
    }
    try {
      await requestJson("/api/proxies/bulk-import", { method: "POST", body: JSON.stringify({ text: proxyBulkText }) });
      setProxyBulkText("");
      setProxyBulkDialogOpen(false);
      setFeedback({ tone: "success", text: "代理批量导入完成" });
      await refreshProxies();
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "代理批量导入失败" });
    }
  }

  async function testProxyRow(id: number) {
    const target = proxies.find((proxy) => proxy.id === id);
    setFeedback({ tone: "success", text: `正在测试代理 ${target?.name || id}...` });
    try {
      const result = await requestJson<{ ok: boolean; message: string }>(`/api/proxies/${id}/test`, { method: "POST" });
      setFeedback({ tone: result.ok ? "success" : "error", text: `${target?.name || id}: ${result.message}` });
      await refreshProxies();
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "代理测试失败" });
    }
  }

  async function toggleProxyEnabled(id: number, enabled: boolean) {
    const target = proxies.find((proxy) => proxy.id === id);
    if (target?.source_type === "subscription") {
      setFeedback({ tone: "error", text: "订阅同步代理不可单独启停，请在机场订阅中统一操作" });
      return;
    }
    await requestJson(`/api/proxies/${id}/enabled`, { method: "POST", body: JSON.stringify({ enabled }) });
    setFeedback({ tone: "success", text: enabled ? "代理已启用" : "代理已停用" });
    await refreshProxies();
  }

  async function bulkTestSelectedProxies() {
    const proxyIds = Array.from(selectedProxyIds);
    if (proxyIds.length === 0) return;
    let successCount = 0;
    for (const [index, proxyId] of proxyIds.entries()) {
      const target = proxies.find((proxy) => proxy.id === proxyId);
      setFeedback({ tone: "success", text: `正在测试代理 ${index + 1}/${proxyIds.length}: ${target?.name || proxyId}` });
      try {
        const result = await requestJson<{ ok: boolean; message: string }>(`/api/proxies/${proxyId}/test`, { method: "POST" });
        if (result.ok) successCount += 1;
      } catch {
        // Keep going so the user gets a full batch result.
      }
    }
    setFeedback({ tone: successCount === proxyIds.length ? "success" : "error", text: `代理测试完成：成功 ${successCount} / ${proxyIds.length}` });
    await refreshProxies();
  }

  async function deleteProxyRow(id: number) {
    const target = proxies.find((proxy) => proxy.id === id);
    if (target?.source_type === "subscription") {
      setFeedback({ tone: "error", text: "订阅同步代理不可直接删除，请停用或删除对应机场订阅" });
      return;
    }
    await requestJson(`/api/proxies/${id}`, { method: "DELETE" });
    setSelectedProxyIds((current) => {
      const next = new Set(current);
      next.delete(id);
      return next;
    });
    setDeletingProxyId(null);
    setProxyDeleteDialogOpen(false);
    await refreshProxies();
  }

  async function bulkDeleteSelectedProxies() {
    const proxyIds = Array.from(selectedProxyIds);
    if (proxyIds.length === 0) return;
    const subscriptionBacked = proxyIds.some((proxyId) => proxies.find((proxy) => proxy.id === proxyId)?.source_type === "subscription");
    if (subscriptionBacked) {
      setFeedback({ tone: "error", text: "批量删除中包含订阅同步代理，请先取消选择这些节点" });
      return;
    }
    for (const proxyId of proxyIds) {
      await requestJson(`/api/proxies/${proxyId}`, { method: "DELETE" });
    }
    setSelectedProxyIds(new Set());
    setFeedback({ tone: "success", text: `已删除 ${proxyIds.length} 个代理` });
    await refreshProxies();
  }

  function confirmDeleteProxy(id: number) {
    setDeletingProxyId(id);
    setProxyDeleteDialogOpen(true);
  }

  async function saveProxySubscription() {
    if (!proxySubscriptionDraft.subscription_url.trim()) {
      setFeedback({ tone: "error", text: "订阅 URL 为必填项" });
      return;
    }
    try {
      const payload = { ...proxySubscriptionDraft };
      if (editingProxySubscriptionId) {
        await requestJson(`/api/proxy-subscriptions/${editingProxySubscriptionId}`, { method: "PUT", body: JSON.stringify(payload) });
      } else {
        await requestJson("/api/proxy-subscriptions", { method: "POST", body: JSON.stringify(payload) });
      }
      setProxySubscriptionDraft(EMPTY_PROXY_SUBSCRIPTION_DRAFT);
      setEditingProxySubscriptionId(null);
      setProxySubscriptionDialogOpen(false);
      setFeedback({ tone: "success", text: "机场订阅已保存" });
      await refreshProxySubscriptions();
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "机场订阅保存失败" });
    }
  }

  function openProxySubscriptionEditor(item: ProxySubscriptionRow) {
    setEditingProxySubscriptionId(item.id);
    setProxySubscriptionDraft({
      name: item.name,
      subscription_url: item.subscription_url,
    });
    setProxySubscriptionDialogOpen(true);
  }

  async function deleteProxySubscription(id: number) {
    await requestJson(`/api/proxy-subscriptions/${id}`, { method: "DELETE" });
    setDeletingProxySubscriptionId(null);
    setFeedback({ tone: "success", text: "机场订阅已删除" });
    await refreshProxySubscriptions();
  }

  function confirmDeleteProxySubscription(id: number) {
    setDeletingProxySubscriptionId(id);
  }

  async function saveSettingsDraft() {
    if (!settingsDraft) return;
    const data = await requestJson<Settings>("/api/settings", { method: "PUT", body: JSON.stringify(settingsDraft) });
    setSettings(data);
    setSettingsDraft(data);
    setFeedback({ tone: "success", text: "设置已保存" });
  }

  async function testAiSettingsDraft() {
    if (!settingsDraft || aiTesting) return;
    setAiTesting(true);
    try {
      const result = await requestJson<{ ok: boolean; message?: string; sample?: string }>("/api/settings/test-ai", { method: "POST", body: JSON.stringify(settingsDraft) });
      setFeedback({ tone: result.ok ? "success" : "error", text: result.message || (result.ok ? "AI 配置测试成功" : "AI 配置测试失败") });
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "AI 配置测试失败" });
    } finally {
      setAiTesting(false);
    }
  }

  async function refreshApiProfiles() {
    const data = await loadJson<{ items: ApiProfile[] }>("/api/api-profiles");
    setApiProfiles(data.items);
  }

  async function saveApiProfile() {
    if (!apiDraft.name.trim() || !apiDraft.api_id.trim() || !apiDraft.api_hash.trim()) {
      setFeedback({ tone: "error", text: "配置名称、API ID 和 API Hash 为必填项" });
      return;
    }
    try {
      if (editingApiProfileId) {
        await requestJson(`/api/api-profiles/${editingApiProfileId}`, { method: "PUT", body: JSON.stringify(apiDraft) });
      } else {
        await requestJson("/api/api-profiles", { method: "POST", body: JSON.stringify(apiDraft) });
      }
      setApiDraft({ name: "", api_id: "", api_hash: "", device_model: "", system_version: "", app_version: "", lang_code: "", system_lang_code: "", lang_pack: "", description: "", is_default: false });
      setEditingApiProfileId(null);
      setApiDialogOpen(false);
      await refreshApiProfiles();
      setFeedback({ tone: "success", text: "API 配置已保存" });
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "API 配置保存失败" });
    }
  }

  function openApiProfileEditor(profile: ApiProfile) {
    setEditingApiProfileId(profile.id);
    setApiDraft({ name: profile.name, api_id: profile.api_id, api_hash: profile.api_hash, device_model: profile.device_model, system_version: profile.system_version, app_version: profile.app_version, lang_code: profile.lang_code, system_lang_code: profile.system_lang_code, lang_pack: profile.lang_pack, description: profile.description, is_default: Boolean(profile.is_default) });
    setApiDialogOpen(true);
  }

  async function deleteApiProfile(id: number) {
    await requestJson(`/api/api-profiles/${id}`, { method: "DELETE" });
    setDeletingApiProfileId(null);
    setApiDeleteDialogOpen(false);
    await refreshApiProfiles();
  }

  async function toggleApiProfileDefault(profile: ApiProfile, isDefault: boolean) {
    try {
      const payload: ApiProfileDraft = {
        name: profile.name,
        api_id: profile.api_id,
        api_hash: profile.api_hash,
        device_model: profile.device_model,
        system_version: profile.system_version,
        app_version: profile.app_version,
        lang_code: profile.lang_code,
        system_lang_code: profile.system_lang_code,
        lang_pack: profile.lang_pack,
        description: profile.description,
        is_default: isDefault,
      };
      await requestJson(`/api/api-profiles/${profile.id}`, { method: "PUT", body: JSON.stringify(payload) });
      await refreshApiProfiles();
      setFeedback({ tone: "success", text: isDefault ? "已设为默认 API 配置" : "已取消默认 API 配置" });
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "默认 API 配置更新失败" });
    }
  }

  function confirmDeleteApiProfile(id: number) {
    setDeletingApiProfileId(id);
    setApiDeleteDialogOpen(true);
  }

  async function refreshRiskTemplates() {
    const data = await loadJson<{ items: RiskRow[] }>("/api/risk/templates");
    setRiskTemplates(data.items);
  }

  async function saveRiskTemplate() {
    if (!riskDraft.name.trim()) {
      setFeedback({ tone: "error", text: "模板名称为必填项" });
      return;
    }
    try {
      const toLimit = (value: string) => Math.max(0, Math.trunc(Number(value) || 0));
      const payload = {
        name: riskDraft.name,
        hour: toLimit(riskDraft.hour),
        day: toLimit(riskDraft.day),
        dm_interval_seconds: toLimit(riskDraft.dm_interval_seconds),
        join_day: toLimit(riskDraft.join_day),
        gmsg_hour: toLimit(riskDraft.gmsg_hour),
        gmsg_day: toLimit(riskDraft.gmsg_day),
        cross_group_message_interval_seconds: toLimit(riskDraft.cross_group_message_interval_seconds),
        passive_reply_unlimited: riskDraft.passive_reply_unlimited,
        note: riskDraft.note,
        color: riskDraft.color,
      };
      if (editingRiskKey) {
        await requestJson(`/api/risk/templates/${encodeURIComponent(editingRiskKey)}`, { method: "PUT", body: JSON.stringify(payload) });
      } else {
        await requestJson("/api/risk/templates", { method: "POST", body: JSON.stringify(payload) });
      }
      setRiskDraft(EMPTY_RISK_DRAFT);
      setEditingRiskKey(null);
      setRiskDialogOpen(false);
      await refreshRiskTemplates();
      setFeedback({ tone: "success", text: "风控模板已保存" });
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "风控模板保存失败" });
    }
  }

  function openRiskEditor(item: RiskRow) {
    setEditingRiskKey(item.key);
    setRiskDraft({ name: item.name, hour: String(item.hour), day: String(item.day), dm_interval_seconds: String(item.dm_interval_seconds || 0), join_day: String(item.join_day), gmsg_hour: String(item.gmsg_hour), gmsg_day: String(item.gmsg_day), cross_group_message_interval_seconds: String(item.cross_group_message_interval_seconds || 0), passive_reply_unlimited: Boolean(item.passive_reply_unlimited), note: item.note, color: item.color });
    setRiskDialogOpen(true);
  }

  async function copyRiskTemplate(key: string) {
    await requestJson(`/api/risk/templates/${encodeURIComponent(key)}/copy`, { method: "POST" });
    await refreshRiskTemplates();
  }

  async function deleteRiskTemplate(key: string) {
    await requestJson(`/api/risk/templates/${encodeURIComponent(key)}`, { method: "DELETE" });
    setDeletingRiskKey(null);
    setRiskDeleteDialogOpen(false);
    await refreshRiskTemplates();
  }

  function confirmDeleteRiskTemplate(key: string) {
    setDeletingRiskKey(key);
    setRiskDeleteDialogOpen(true);
  }

  async function refreshKnowledgeBases() {
    const data = await loadJson<{ items: KnowledgeBase[] }>("/api/knowledge-bases");
    setKnowledgeBases(data.items);
  }

  function openKnowledgeBaseEditor(item: KnowledgeBase) {
    setEditingKnowledgeBaseId(item.id);
    setKnowledgeDraft({ name: item.name, content: item.content, is_default: Boolean(item.is_default) });
    setKnowledgeDialogOpen(true);
  }

  async function saveKnowledgeBase() {
    if (!knowledgeDraft.name.trim()) {
      setFeedback({ tone: "error", text: "知识库名称为必填项" });
      return;
    }
    try {
      if (editingKnowledgeBaseId) {
        await requestJson(`/api/knowledge-bases/${editingKnowledgeBaseId}`, { method: "PUT", body: JSON.stringify(knowledgeDraft) });
      } else {
        await requestJson("/api/knowledge-bases", { method: "POST", body: JSON.stringify(knowledgeDraft) });
      }
      setKnowledgeDraft(EMPTY_KNOWLEDGE_BASE_DRAFT);
      setEditingKnowledgeBaseId(null);
      setKnowledgeDialogOpen(false);
      await refreshKnowledgeBases();
      setFeedback({ tone: "success", text: "知识库已保存" });
    } catch (exc) {
      setFeedback({ tone: "error", text: exc instanceof Error ? exc.message : "知识库保存失败" });
    }
  }

  async function copyKnowledgeBase(id: number) {
    await requestJson(`/api/knowledge-bases/${id}/copy`, { method: "POST" });
    await refreshKnowledgeBases();
  }

  async function setDefaultKnowledgeBase(id: number) {
    await requestJson(`/api/knowledge-bases/${id}/set-default`, { method: "POST" });
    await refreshKnowledgeBases();
  }

  function confirmDeleteKnowledgeBase(id: number) {
    setDeletingKnowledgeBaseId(id);
    setKnowledgeDeleteDialogOpen(true);
  }

  async function deleteKnowledgeBase(id: number) {
    await requestJson(`/api/knowledge-bases/${id}`, { method: "DELETE" });
    setDeletingKnowledgeBaseId(null);
    setKnowledgeDeleteDialogOpen(false);
    await refreshKnowledgeBases();
  }

  const activeIndex = PAGES.findIndex((page) => page.key === activePage) + 1;
  const activeMeta = PAGES.find((page) => page.key === activePage) ?? PAGES[0];
  const online = Boolean(health?.ok);
  const runningTaskCount = tasks.filter((task) => task.status === "running").length;
  const pausedTaskCount = tasks.filter((task) => task.status === "paused").length;
  const taskRuntimeStatus = `任务 ${runningTaskCount} 运行 / ${pausedTaskCount} 暂停 / ${tasks.length} 总数`;

  return (
    <FluentProvider theme={webLightTheme}>
      <main className="app-shell">
        <header className="title-bar" data-tauri-drag-region onMouseDown={handleTitleBarMouseDown}>
          <div className="drag-region" data-tauri-drag-region>
            <img className="brand-mark" src={starCoreLogo} alt="星核引擎" />
            <div className="brand-copy" data-tauri-drag-region><div className="brand-title-row" data-tauri-drag-region><strong data-tauri-drag-region>星核引擎</strong><small className="brand-version" data-tauri-drag-region>v{APP_VERSION}</small></div><span data-tauri-drag-region>Telegram AI 自动获客系统</span></div>
            <nav className="top-nav" aria-label="主导航">
              {PAGES.map((page) => <Button appearance={page.key === activePage ? "primary" : "subtle"} className="nav-chip" key={page.key} shape="rounded" onClick={() => setActivePage(page.key)}>{page.label}</Button>)}
            </nav>
            <div className="window-drag-surface" data-tauri-drag-region />
          </div>
          <div className="title-meta">
            {updateNotice.status !== "hidden" && <button className="update-notice" disabled={updateNotice.status !== "available"} onClick={() => void installAppUpdate()} type="button">{renderUpdateNoticeText(updateNotice)}</button>}
          </div>
          <div className="window-controls">
            <button aria-label="最小化" onClick={() => void minimizeWindow()}>-</button>
            <button aria-label="最大化" onClick={() => void toggleMaximizeWindow()}>□</button>
            <button className="close-button" aria-label="关闭" onClick={() => void closeWindow()}>x</button>
          </div>
        </header>
        <section className="content-shell">
          {activePage === "tasks" && <TasksConsole conversations={taskConversations} forwardRecords={forwardRecords} tasks={tasks} summary={summary} online={online} onAddActiveUserCollect={openNewActiveUserCollectTask} onAddGroupMessage={openNewGroupMessageTask} onAddBulkInvite={openNewBulkInviteTask} onAddAccountNurture={openNewAccountNurtureTask} onAddMonitor={async () => { await ensureTaskDependenciesLoaded(); setEditingTaskId(null); setTaskDraft({ ...EMPTY_TASK_DRAFT, category: "monitor", behavior_mode: "dm" }); setTaskDialogOpen(true); }} onEdit={(task) => task.category === "bulk_invite" ? openBulkInviteTaskEditor(task) : task.category === "group_message" ? openGroupMessageTaskEditor(task) : task.category === "active_user_collect" ? openActiveUserCollectTaskEditor(task) : task.category === "account_nurture" ? openAccountNurtureTaskEditor(task) : openTaskEditor(task)} onDelete={deleteTaskRow} onRefresh={refreshTasks} onSetStatus={changeTaskStatus} onShowFeedback={showFeedback} />}
          {activePage === "customers" && <CustomersView apiBase={API_BASE} onShowFeedback={showFeedback} />}
          {activePage === "accounts" && <AccountsView accounts={accounts} apiProfiles={apiProfiles} groups={accountGroups} proxies={proxies} selectedAccountIds={selectedAccountIds} selectedGroupId={selectedGroupId} total={accountTotal} loading={accountsLoading} error={accountsError} message={accountsMessage} onRefreshAccounts={async () => { await loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled: () => false }); }} onSelectAccounts={setSelectedAccountIds} onSelectGroup={setSelectedGroupId} onAddGroup={() => { setEditingGroupId(null); setGroupDraft({ name: "", description: "", api_profile_id: "", default_proxy_source: "inherit", default_proxy_id: "", risk_policy: "trusted" }); setGroupDialogOpen(true); }} onEditGroup={openGroupEditor} onDeleteGroup={confirmDeleteGroup} onAddAccount={() => { setEditingAccountId(null); setAccountDraft({ ...EMPTY_ACCOUNT_DRAFT, group_id: selectedGroupId ? String(selectedGroupId) : "" }); setAccountDialogOpen(true); }} onLoginAddAccount={() => { setLoginAccountDraft({ ...EMPTY_LOGIN_ACCOUNT_DRAFT, group_id: selectedGroupId ? String(selectedGroupId) : "" }); setLoginAccountDialogOpen(true); }} onBulkAssignProxy={bulkAssignSelectedAccountProxies} onBulkDelete={bulkDeleteSelectedAccounts} onBulkMoveToGroup={bulkMoveSelectedAccountsToGroup} onBulkOffline={bulkOfflineSelectedAccounts} onBulkOnline={bulkOnlineSelectedAccounts} onBulkValidate={bulkValidateSelectedAccounts} onEditAccount={openAccountEditor} onDeleteAccount={confirmDeleteAccount} onImportSessions={() => { setSessionImportDraft({ directory: "", group_id: "", api_profile_id: "", proxy_source: "inherit", proxy_id: "" }); setSessionImportDialogOpen(true); }} onToggleOnline={toggleAccountOnline} onToggleMessageNotifications={toggleAccountMessageNotifications} onValidate={validateAccountRow} onShowFeedback={showFeedback} />}
          {activePage === "groups" && <TgResourcesView accounts={accounts} apiBase={API_BASE} onShowFeedback={showFeedback} />}
          {activePage === "proxies" && <ProxiesView proxies={proxies} proxySubscriptions={proxySubscriptions} selectedProxyIds={selectedProxyIds} onSelectProxies={setSelectedProxyIds} onAdd={() => { setEditingProxyId(null); setProxyDraft(EMPTY_PROXY_DRAFT); setProxyDialogOpen(true); }} onBulkDelete={bulkDeleteSelectedProxies} onBulkImport={() => setProxyBulkDialogOpen(true)} onBulkTest={bulkTestSelectedProxies} onRefresh={refreshProxies} onRestartProxyRuntime={restartProxyRuntimeNow} onStopProxyRuntime={stopProxyRuntimeNow} onToggleEnabled={toggleProxyEnabled} onTest={testProxyRow} onDelete={confirmDeleteProxy} onEdit={openProxyEditor} onProxySubscriptionAdd={() => { setEditingProxySubscriptionId(null); setProxySubscriptionDraft(EMPTY_PROXY_SUBSCRIPTION_DRAFT); setProxySubscriptionDialogOpen(true); }} onProxySubscriptionDelete={confirmDeleteProxySubscription} onProxySubscriptionRefresh={refreshProxySubscriptionRow} onProxySubscriptionSpeedTest={speedTestProxySubscriptionRow} onProxySubscriptionSpeedTestAll={speedTestAllProxySubscriptions} onProxySubscriptionToggleEnabled={toggleProxySubscriptionEnabled} />}
          {activePage === "knowledge" && <KnowledgeView items={knowledgeBases} onAdd={() => { setEditingKnowledgeBaseId(null); setKnowledgeDraft(EMPTY_KNOWLEDGE_BASE_DRAFT); setKnowledgeDialogOpen(true); }} onCopy={copyKnowledgeBase} onDelete={confirmDeleteKnowledgeBase} onEdit={openKnowledgeBaseEditor} onSetDefault={setDefaultKnowledgeBase} />}
          {activePage === "logs" && <LogsView logs={logs} onClear={clearLogRows} onRefresh={refreshLogs} />}
          {activePage === "settings" && <SettingsViewClean aiTesting={aiTesting} apiBase={API_BASE} apiProfiles={apiProfiles} draft={settingsDraft} riskTemplates={riskTemplates} onAddApi={() => { setEditingApiProfileId(null); setApiDraft({ name: "", api_id: "", api_hash: "", device_model: "", system_version: "", app_version: "", lang_code: "", system_lang_code: "", lang_pack: "", description: "", is_default: false }); setApiDialogOpen(true); }} onAddRisk={() => { setEditingRiskKey(null); setRiskDraft(EMPTY_RISK_DRAFT); setRiskDialogOpen(true); }} onChange={setSettingsDraft} onCopyRisk={copyRiskTemplate} onDeleteApi={confirmDeleteApiProfile} onDeleteRisk={confirmDeleteRiskTemplate} onEditApi={openApiProfileEditor} onEditRisk={openRiskEditor} onSave={saveSettingsDraft} onShowFeedback={showFeedback} onTestAi={testAiSettingsDraft} onLicenseChanged={setLicense} onToggleApiDefault={toggleApiProfileDefault} />}
        </section>
        <footer className="status-bar"><div className="status-summary"><span className={online ? "status-dot online" : "status-dot offline"} />后端{online ? "在线" : "离线"}<span className="status-separator" />在线账号 {summary?.online_account_count ?? 0} 个<span className="status-separator" />{taskRuntimeStatus}<span className="status-separator" />{renderProxyRuntimeSummary(proxyRuntimeStatus)}<span className="status-separator" /><span className={`status-license-chip status-license-${license?.plan || "free"}`} title={license?.expires_at ? `到期：${license.expires_at}` : ""}>{license?.plan_label || "免费版"}{license?.days_remaining !== null && license?.days_remaining !== undefined && license.plan !== "free" ? ` · ${license.days_remaining}天` : ""}</span></div><div className={feedback?.tone === "error" ? "status-feedback error" : "status-feedback"}>{feedback?.text || "等待操作"}</div></footer>
      </main>
      <AccountDialogsV2 accountDraft={accountDraft} accountDeleteOpen={accountDeleteDialogOpen} accountEditing={Boolean(editingAccountId)} accountGroups={accountGroups} accountOpen={accountDialogOpen} apiProfiles={apiProfiles} feedback={feedback} groupDeleteOpen={groupDeleteDialogOpen} groupDraft={groupDraft} groupEditing={Boolean(editingGroupId)} groupOpen={groupDialogOpen} onAccountChange={setAccountDraft} onAccountSave={addAccount} onCloseAccount={() => setAccountDialogOpen(false)} onCloseAccountDelete={() => setAccountDeleteDialogOpen(false)} onCloseGroup={() => setGroupDialogOpen(false)} onCloseGroupDelete={() => setGroupDeleteDialogOpen(false)} onConfirmAccountDelete={() => deletingAccountId && deleteAccountRow(deletingAccountId)} onConfirmGroupDelete={() => deletingGroupId && deleteAccountGroupRow(deletingGroupId)} onGroupChange={setGroupDraft} onGroupSave={addAccountGroup} proxies={proxies} proxySubscriptions={proxySubscriptions} riskTemplates={riskTemplates} />
      <LoginAccountDialog accountGroups={accountGroups} apiProfiles={apiProfiles} onChange={setLoginAccountDraft} onClose={() => void closeLoginAccountDialog()} onConfirmCode={() => void confirmLoginAccountCode()} onConfirmPassword={() => void confirmLoginAccountPassword()} onSave={() => void saveLoginAccount()} onStart={() => void startLoginAccount()} open={loginAccountDialogOpen} proxies={proxies} proxySubscriptions={proxySubscriptions} value={loginAccountDraft} />
      <TaskDialogShell accounts={accounts} accountGroups={accountGroups} apiBase={API_BASE} draft={taskDraft} editing={Boolean(editingTaskId)} knowledgeBases={knowledgeBases} taskId={editingTaskId} taskConversations={taskConversations} forwardRecords={forwardRecords} onChange={setTaskDraft} onClose={() => { if (!taskSaving && !taskStatusChanging) setTaskDialogOpen(false); }} onClosePreview={closeTaskPreview} onPreviewFirstReplies={previewTaskFirstReplies} previewError={taskPreviewError} previewItems={taskPreviewItems} previewLoading={taskPreviewLoading} previewOpen={taskPreviewOpen} refreshingGroupIndex={refreshingTaskGroupIndex} onRefreshTaskGroupSnapshot={refreshTaskGroupSnapshot} onSave={saveTask} onSetStatus={setMonitorTaskStatusFromDialog} open={taskDialogOpen} saving={taskSaving} starting={taskStarting} statusChanging={taskStatusChanging} />
      <ActiveUserCollectTaskDialog apiBase={API_BASE} accounts={accounts} accountGroups={accountGroups} editingTask={editingActiveUserCollectTask} saving={activeUserCollectTaskSaving} starting={activeUserCollectTaskStarting} statusChanging={activeUserCollectTaskStatusChanging} open={activeUserCollectTaskDialogOpen} onClose={() => { if (!activeUserCollectTaskSaving && !activeUserCollectTaskStatusChanging) { setActiveUserCollectTaskDialogOpen(false); setEditingActiveUserCollectTask(null); } }} onRefreshTaskGroupSnapshot={refreshGroupMessageSnapshot} onSave={(draft) => saveActiveUserCollectTask(draft, "draft")} onSaveAndStart={(draft) => saveActiveUserCollectTask(draft, "running").then(() => undefined)} onSetStatus={setActiveUserCollectTaskStatusFromDialog} />
      <GroupMessageTaskDialog apiBase={API_BASE} accounts={accounts} accountGroups={accountGroups} editingTask={editingGroupMessageTask} knowledgeBases={knowledgeBases} records={groupMessageRecords} saving={groupMessageTaskSaving} starting={groupMessageTaskStarting} statusChanging={groupMessageTaskStatusChanging} open={groupMessageTaskDialogOpen} onClose={() => { if (!groupMessageTaskSaving && !groupMessageTaskStatusChanging) { setGroupMessageTaskDialogOpen(false); setEditingGroupMessageTask(null); setGroupMessageRecords([]); } }} onRefreshTaskGroupSnapshot={refreshGroupMessageSnapshot} onRetryFailedRecords={retryGroupMessageFailedRecords} onRetryRecord={retryGroupMessageRecord} onPreviewAi={previewGroupMessageAi} onSave={saveGroupMessageTask} onSetStatus={setGroupMessageTaskStatusFromDialog} />
      <BulkInviteTaskDialog apiBase={API_BASE} accounts={accounts} accountGroups={accountGroups} editingTask={editingBulkInviteTask} saving={bulkInviteTaskSaving} starting={bulkInviteTaskStarting} statusChanging={bulkInviteTaskStatusChanging} open={bulkInviteTaskDialogOpen} onClose={() => { if (!bulkInviteTaskSaving && !bulkInviteTaskStatusChanging) { setBulkInviteTaskDialogOpen(false); setEditingBulkInviteTask(null); } }} onSave={saveBulkInviteTask} onSetStatus={setBulkInviteTaskStatusFromDialog} />
      <AccountNurtureTaskDialog apiBase={API_BASE} open={accountNurtureTaskDialogOpen} accounts={accounts} accountGroups={accountGroups} tgResources={tgResources} editingTask={editingAccountNurtureTask} saving={accountNurtureTaskSaving} starting={accountNurtureTaskStarting} statusChanging={accountNurtureTaskStatusChanging} onClose={() => { if (!accountNurtureTaskSaving && !accountNurtureTaskStatusChanging) { setAccountNurtureTaskDialogOpen(false); setEditingAccountNurtureTask(null); } }} onSave={(draft) => saveAccountNurtureTask(draft, "draft")} onSaveAndStart={(draft) => saveAccountNurtureTask(draft, "running").then(() => undefined)} onSetStatus={setAccountNurtureTaskStatusFromDialog} />
      <SessionImportDialogs accountGroups={accountGroups} apiProfiles={apiProfiles} open={sessionImportDialogOpen} onChange={setSessionImportDraft} onClose={() => setSessionImportDialogOpen(false)} onSave={importSessionFiles} proxies={proxies} proxySubscriptions={proxySubscriptions} value={sessionImportDraft} />
      <ProxyDialogs bulkOpen={proxyBulkDialogOpen} bulkText={proxyBulkText} deleteOpen={proxyDeleteDialogOpen} draft={proxyDraft} editing={Boolean(editingProxyId)} feedback={feedback} onBulkChange={setProxyBulkText} onBulkSave={bulkImportProxies} onChange={setProxyDraft} onCloseBulk={() => setProxyBulkDialogOpen(false)} onCloseDelete={() => setProxyDeleteDialogOpen(false)} onCloseProxy={() => setProxyDialogOpen(false)} onConfirmDelete={() => deletingProxyId && deleteProxyRow(deletingProxyId)} onSave={addProxy} proxyOpen={proxyDialogOpen} />
      <ProxySubscriptionDialogs draft={proxySubscriptionDraft} editing={Boolean(editingProxySubscriptionId)} onChange={setProxySubscriptionDraft} onClose={() => { setProxySubscriptionDialogOpen(false); setEditingProxySubscriptionId(null); }} onSave={saveProxySubscription} open={proxySubscriptionDialogOpen} />
      <Dialog open={bulkInviteWarmupDialog.open} onOpenChange={(_, data) => { if (!data.open) closeBulkInviteWarmupDialog("cancel"); }}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{bulkInviteWarmupDialog.mode === "proxy_preflight" ? "执行账号代理配置风险" : bulkInviteWarmupDialog.errorMessage ? "代理预热未完成" : "启动前代理测速"}</DialogTitle>
            <DialogContent>
              {bulkInviteWarmupDialog.mode === "proxy_preflight" ? (
                <div className="dialog-stack">
                  <p className="error-text bulk-invite-start-warning">检测到执行账号组中有 {bulkInviteWarmupDialog.invalidProxyAccounts} / {bulkInviteWarmupDialog.totalAccounts} 个账号未绑定有效代理节点。</p>
                  <p className="error-text bulk-invite-start-warning">这些账号启动后可能直连或上线失败，请先到账号库绑定代理，或使用“智能分配机场订阅代理”。</p>
                  {Object.keys(bulkInviteWarmupDialog.reasonCounts).length > 0 ? <p>原因汇总：{Object.entries(bulkInviteWarmupDialog.reasonCounts).map(([reason, count]) => `${reason} ${count} 个`).join("；")}</p> : null}
                  <p>建议取消启动并处理代理配置；如果你确认这些账号允许直连，也可以继续启动。</p>
                </div>
              ) : (
                <div className="dialog-stack">
                  <p>{bulkInviteWarmupDialog.errorMessage ? `本次代理预热未完成：${bulkInviteWarmupDialog.errorMessage}` : `任务「${bulkInviteWarmupDialog.taskName || "批量邀请群/频道任务"}」即将启动。是否先对本任务账号当前绑定的机场订阅节点进行 TCP 测速？`}</p>
                  <p>测速可以提前发现明显不通的节点，减少账号上线失败和任务启动后的无效等待。</p>
                  <p>范围只包含本任务账号当前绑定的订阅节点，不会扫描全部机场节点。</p>
                </div>
              )}
            </DialogContent>
            <DialogActions>
              {bulkInviteWarmupDialog.mode === "proxy_preflight" ? (
                <>
                  <Button appearance="primary" onClick={() => closeBulkInviteWarmupDialog("cancel")}>取消启动</Button>
                  <Button onClick={() => closeBulkInviteWarmupDialog("continue")}>仍然继续</Button>
                </>
              ) : (
                <>
                  <Button onClick={() => closeBulkInviteWarmupDialog("cancel")}>取消启动</Button>
                  <Button onClick={() => closeBulkInviteWarmupDialog("direct")}>{bulkInviteWarmupDialog.errorMessage ? "仍然启动" : "直接启动"}</Button>
                  <Button appearance="primary" className="bulk-invite-start-dialog-button" onClick={() => closeBulkInviteWarmupDialog("warmup")}>{bulkInviteWarmupDialog.errorMessage ? "重新测速" : "先测速再启动"}</Button>
                </>
              )}
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={Boolean(deletingProxySubscriptionId)}><DialogSurface><DialogBody><DialogTitle>删除机场订阅</DialogTitle><DialogContent>确认删除这条机场订阅记录吗？当前只会删除本地保存的订阅配置，不会影响已存在的手动代理。</DialogContent><DialogActions><Button onClick={() => setDeletingProxySubscriptionId(null)}>取消</Button><Button appearance="primary" onClick={() => deletingProxySubscriptionId && deleteProxySubscription(deletingProxySubscriptionId)}>删除</Button></DialogActions></DialogBody></DialogSurface></Dialog>
      <RiskDialogs deleteOpen={riskDeleteDialogOpen} draft={riskDraft} editing={Boolean(editingRiskKey)} onChange={setRiskDraft} onCloseDelete={() => setRiskDeleteDialogOpen(false)} onCloseTemplate={() => setRiskDialogOpen(false)} onConfirmDelete={() => deletingRiskKey && deleteRiskTemplate(deletingRiskKey)} onSave={saveRiskTemplate} templateOpen={riskDialogOpen} />
      <KnowledgeBaseDialogs deleteOpen={knowledgeDeleteDialogOpen} draft={knowledgeDraft} editing={Boolean(editingKnowledgeBaseId)} onChange={setKnowledgeDraft} onCloseDelete={() => setKnowledgeDeleteDialogOpen(false)} onCloseEditor={() => setKnowledgeDialogOpen(false)} onConfirmDelete={() => deletingKnowledgeBaseId && deleteKnowledgeBase(deletingKnowledgeBaseId)} onSave={saveKnowledgeBase} open={knowledgeDialogOpen} />
      <ApiProfileDialogs deleteOpen={apiDeleteDialogOpen} draft={apiDraft} editing={Boolean(editingApiProfileId)} onChange={setApiDraft} onCloseDelete={() => setApiDeleteDialogOpen(false)} onCloseProfile={() => setApiDialogOpen(false)} onConfirmDelete={() => deletingApiProfileId && deleteApiProfile(deletingApiProfileId)} onSave={saveApiProfile} profileOpen={apiDialogOpen} />
    </FluentProvider>
  );
}

async function loadAccounts({ setAccounts, setAccountTotal, setAccountsError, setAccountsLoading, cancelled }: { setAccounts: (accounts: Account[]) => void; setAccountTotal: (total: number) => void; setAccountsError: (error: string) => void; setAccountsLoading: (loading: boolean) => void; cancelled: () => boolean }) {
  setAccountsLoading(true);
  setAccountsError("");
  try {
    const response = await fetch(`${API_BASE}/api/accounts`);
    if (!response.ok) throw new Error("Unable to load accounts");
    const data = (await response.json()) as AccountsResponse;
    if (!cancelled()) { setAccounts(data.items); setAccountTotal(data.total); }
  } catch (exc) {
    if (!cancelled()) { setAccounts([]); setAccountTotal(0); setAccountsError(exc instanceof Error ? exc.message : "Unable to load accounts"); }
  } finally {
    if (!cancelled()) setAccountsLoading(false);
  }
}

async function loadJson<T>(path: string): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`);
  if (!response.ok) throw new Error(`Unable to load ${path}`);
  return (await response.json()) as T;
}

function fileToDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(reader.error || new Error("文件读取失败"));
    reader.readAsDataURL(file);
  });
}

function revokeObjectUrl(url: string) {
  if (url.startsWith("blob:")) {
    window.URL.revokeObjectURL(url);
  }
}


function loadImageFromDataUrl(dataUrl: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error("头像压缩失败"));
    image.src = dataUrl;
  });
}

async function processAvatarFile(file: File): Promise<{ file: File; dataUrl: string }> {
  if (!file.type.startsWith("image/")) throw new Error("请选择图片文件");
  const originalDataUrl = await fileToDataUrl(file);
  const image = await loadImageFromDataUrl(originalDataUrl);
  const sourceWidth = image.naturalWidth || image.width;
  const sourceHeight = image.naturalHeight || image.height;
  if (!sourceWidth || !sourceHeight) throw new Error("头像压缩失败");

  const sourceSize = Math.min(sourceWidth, sourceHeight);
  const sourceX = Math.floor((sourceWidth - sourceSize) / 2);
  const sourceY = Math.floor((sourceHeight - sourceSize) / 2);
  const canvas = document.createElement("canvas");
  canvas.width = AVATAR_UPLOAD_SIZE;
  canvas.height = AVATAR_UPLOAD_SIZE;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("当前环境不支持图片处理");
  context.fillStyle = "#ffffff";
  context.fillRect(0, 0, AVATAR_UPLOAD_SIZE, AVATAR_UPLOAD_SIZE);
  context.imageSmoothingEnabled = true;
  context.imageSmoothingQuality = "high";
  context.drawImage(image, sourceX, sourceY, sourceSize, sourceSize, 0, 0, AVATAR_UPLOAD_SIZE, AVATAR_UPLOAD_SIZE);

  const blob = await new Promise<Blob>((resolve, reject) => {
    canvas.toBlob((result) => result ? resolve(result) : reject(new Error("头像压缩失败")), "image/jpeg", AVATAR_UPLOAD_QUALITY);
  });
  const dataUrl = await fileToDataUrl(new File([blob], "profile-avatar.jpg", { type: "image/jpeg" }));
  return { file: new File([blob], "profile-avatar.jpg", { type: "image/jpeg", lastModified: Date.now() }), dataUrl };
}

function dataUrlToFile(dataUrl: string, filename: string): File {
  const [header, payload = ""] = dataUrl.split(",", 2);
  const mime = header.match(/data:(.*?);base64/)?.[1] || "image/jpeg";
  const binary = atob(payload);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return new File([bytes], filename, { type: mime, lastModified: Date.now() });
}

function randomLetters(length: number) {
  const alphabet = "abcdefghijklmnopqrstuvwxyz";
  return Array.from({ length: Math.max(1, length) }, () => alphabet[Math.floor(Math.random() * alphabet.length)]).join("");
}

function randomDigits(length: number) {
  return Array.from({ length: Math.max(1, length) }, () => String(Math.floor(Math.random() * 10))).join("");
}

function phoneLastFour(account: Account) {
  const digits = String(account.phone || "").replace(/\D/g, "");
  return (digits.slice(-4) || String(account.id).slice(-4)).padStart(4, "0");
}

function normalizeTelegramUsername(value: string) {
  let username = value.trim().replace(/^@+/, "").replace(/\s+/g, "_").replace(/[^A-Za-z0-9_]/g, "_").replace(/_+/g, "_").replace(/^_+|_+$/g, "");
  if (!/^[A-Za-z]/.test(username)) username = `u_${username}`;
  if (username.length < 5) username = `${username}${randomLetters(5 - username.length)}`;
  return username.slice(0, 32);
}

function nameToUsernamePart(value: string) {
  const spaced = value.trim().replace(/\s+/g, "_");
  const converted = pinyin(spaced, { toneType: "none", type: "array", nonZh: "consecutive" }).join("");
  return normalizeTelegramUsername(converted || spaced || `user_${randomLetters(4)}`);
}

function buildBulkUsername(account: Account, profile: AccountProfile | null, rule: BulkUsernameRule, prefixLength: number, sequenceStart: number, randomDigitLength: number, index: number) {
  const prefix = randomLetters(prefixLength);
  if (rule === "random_prefix_sequence") return normalizeTelegramUsername(`${prefix}${sequenceStart + index}`);
  if (rule === "random_prefix_phone") return normalizeTelegramUsername(`${prefix}${phoneLastFour(account)}`);
  if (rule === "random_prefix_digits") return normalizeTelegramUsername(`${prefix}${randomDigits(randomDigitLength)}`);
  const name = profile?.full_name || account.display_name || account.phone || `user${account.id}`;
  return normalizeTelegramUsername(`${nameToUsernamePart(name)}${phoneLastFour(account)}`);
}

function emptyBulkProgress(message = ""): BulkProgress {
  return { running: false, total: 0, done: 0, success: 0, failed: 0, current: "", message, errors: [] };
}

function accountLabel(account: Account) {
  return account.display_name || account.phone || `账号 ${account.id}`;
}

async function requestJson<T>(path: string, init: RequestInit): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("content-type")) headers.set("content-type", "application/json");
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  } catch (exc) {
    throw new Error(exc instanceof Error ? exc.message : `Request failed ${path}`);
  }
  if (!response.ok) {
    let message = `Request failed ${path}`;
    try {
      const payload = await response.json() as { message?: string; detail?: string };
      message = payload.message || payload.detail || message;
    } catch {
      try {
        const text = await response.text();
        if (text.trim()) message = text.trim();
      } catch {
        // keep fallback message
      }
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

function BackendBadge({ online, error, health }: { online: boolean; error: string; health: Health | null }) {
  return <div className={online ? "backend-badge online" : "backend-badge offline"}><strong>{online ? "Backend Online" : "Backend Offline"}</strong><span>{online ? `${health?.app ?? "API"} · v${health?.version ?? "0.1.0"}` : error || "等待后端启动"}</span></div>;
}

function PlayTaskIcon() {
  return <svg aria-hidden="true" fill="currentColor" height="22" viewBox="0 0 24 24" width="22"><path d="M8 5.5v13l10-6.5z" /></svg>;
}

function StopTaskIcon() {
  return <svg aria-hidden="true" fill="currentColor" height="18" viewBox="0 0 24 24" width="18"><rect height="12" rx="2" width="12" x="6" y="6" /></svg>;
}

function EditTaskIcon() {
  return <svg aria-hidden="true" fill="none" height="22" viewBox="0 0 24 24" width="22"><path d="M4 20l4.2-1 9.1-9.1-3.2-3.2L5 15.8 4 20z" fill="currentColor" /><path d="M13.1 5.9l3.2 3.2" stroke="#fff" strokeLinecap="round" strokeWidth="1.2" /></svg>;
}

function DeleteTaskIcon() {
  return <svg aria-hidden="true" fill="none" height="22" viewBox="0 0 24 24" width="22"><path d="M7 8h10" stroke="currentColor" strokeLinecap="round" strokeWidth="2" /><path d="M9 8V6.5h6V8" stroke="currentColor" strokeLinecap="round" strokeWidth="2" /><path d="M8.5 8.5v9a1 1 0 0 0 1 1h5a1 1 0 0 0 1-1v-9" stroke="currentColor" strokeWidth="2" /><path d="M10.5 11v5M13.5 11v5" stroke="currentColor" strokeLinecap="round" strokeWidth="2" /></svg>;
}

function CopyTaskIcon() {
  return <svg aria-hidden="true" fill="none" height="18" viewBox="0 0 24 24" width="18"><rect height="12" rx="2" stroke="currentColor" strokeWidth="1.8" width="10" x="8" y="8" /><path d="M6 16H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v1" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /></svg>;
}

function ChatAiIcon() {
  return <svg aria-hidden="true" fill="none" height="18" viewBox="0 0 24 24" width="18"><rect height="10" rx="3" width="12" x="6" y="8" stroke="currentColor" strokeWidth="1.8" /><path d="M9 8V6.8A3 3 0 0 1 12 4a3 3 0 0 1 3 2.8V8" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /><circle cx="10" cy="13" fill="currentColor" r="1.1" /><circle cx="14" cy="13" fill="currentColor" r="1.1" /><path d="M10 16c.6.5 1.2.8 2 .8s1.4-.3 2-.8" stroke="currentColor" strokeLinecap="round" strokeWidth="1.6" /></svg>;
}

function ChatManualIcon() {
  return <svg aria-hidden="true" fill="none" height="18" viewBox="0 0 24 24" width="18"><path d="M12 12a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z" stroke="currentColor" strokeWidth="1.8" /><path d="M5.5 19a6.5 6.5 0 0 1 13 0" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /><path d="M18.5 9.5a2.5 2.5 0 0 1 0 5" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /></svg>;
}

function ChatSendIcon() {
  return <svg aria-hidden="true" fill="none" height="18" viewBox="0 0 24 24" width="18"><path d="M20 4 9 15" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" /><path d="m20 4-7 16-3.5-6.5L3 10 20 4Z" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.8" /></svg>;
}

function BellOnIcon() {
  return <svg aria-hidden="true" fill="none" height="16" viewBox="0 0 24 24" width="16"><path d="M12 4a4 4 0 0 1 4 4v2.6c0 .8.2 1.6.7 2.3l1.1 1.6a1 1 0 0 1-.8 1.5H7a1 1 0 0 1-.8-1.5l1.1-1.6c.5-.7.7-1.5.7-2.3V8a4 4 0 0 1 4-4Z" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.8" /><path d="M9.8 18a2.4 2.4 0 0 0 4.4 0" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /></svg>;
}

function BellOffIcon() {
  return <svg aria-hidden="true" fill="none" height="16" viewBox="0 0 24 24" width="16"><path d="M5 5 19 19" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /><path d="M15.5 16H7a1 1 0 0 1-.8-1.5l1.1-1.6c.5-.7.7-1.5.7-2.3V8a4 4 0 0 1 6.8-2.8" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.8" /><path d="M16 11.5c0 .5.2 1 .5 1.5l1.3 1.9a1 1 0 0 1-.8 1.6h-1.8" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.8" /><path d="M9.8 18a2.4 2.4 0 0 0 4.4 0" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /></svg>;
}

function MessageInboxIcon({ enabled }: { enabled: boolean }) {
  return enabled ? <BellOnIcon /> : <BellOffIcon />;
}

function displayConversationGroup(item: TaskConversation | null) {
  if (!item) return "-";
  return (item.source_group_name || "").trim() || (item.source_group_link || "").trim() || "-";
}

function displayConversationAccount(item: TaskConversation | null) {
  if (!item) return "-";
  const phone = (item.account_phone || "").trim();
  return phone || (item.account_id ? `账号 ${item.account_id}` : "-");
}

function ValidateAccountIcon() {
 return <svg aria-hidden="true" fill="none" height="22" viewBox="0 0 24 24" width="22"><path d="M12 3.5 18.5 6v5.1c0 4.1-2.6 7.1-6.5 9.4-3.9-2.3-6.5-5.3-6.5-9.4V6L12 3.5z" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.8" /><path d="m8.8 12.1 2.1 2.1 4.5-4.8" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" /></svg>;
}

function TestProxyIcon() {
 return <svg aria-hidden="true" fill="none" height="22" viewBox="0 0 24 24" width="22"><path d="M4.5 12a7.5 7.5 0 0 1 12.8-5.3" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /><path d="M17.5 5.5v4h-4" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" /><path d="M19.5 12a7.5 7.5 0 0 1-12.8 5.3" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /><path d="M6.5 18.5v-4h4" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" /></svg>;
}

function WifiProxyIcon() {
 return <svg aria-hidden="true" fill="none" height="22" viewBox="0 0 24 24" width="22"><path d="M5 9.5a11 11 0 0 1 14 0" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /><path d="M8 12.5a6.5 6.5 0 0 1 8 0" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /><path d="M10.8 15.6a2.3 2.3 0 0 1 2.4 0" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /><circle cx="12" cy="18" fill="currentColor" r="1.3" /></svg>;
}

function CollapseChevronIcon({ collapsed }: { collapsed: boolean }) {
 return <svg aria-hidden="true" className={collapsed ? "collapse-chevron collapsed" : "collapse-chevron"} fill="none" height="20" viewBox="0 0 20 20" width="20"><path d="m5.5 7.5 4.5 4.5 4.5-4.5" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" /></svg>;
}

function TasksConsole({ conversations, forwardRecords, tasks, summary, online, onAddActiveUserCollect, onAddGroupMessage, onAddBulkInvite, onAddAccountNurture, onAddMonitor, onEdit, onDelete, onRefresh, onSetStatus, onShowFeedback }: { conversations: TaskConversation[]; forwardRecords: ForwardRecord[]; tasks: TaskRow[]; summary: Summary | null; online: boolean; onAddActiveUserCollect: () => void; onAddGroupMessage: () => void; onAddBulkInvite: () => void; onAddAccountNurture: () => void; onAddMonitor: () => void; onEdit: (task: TaskRow) => void; onDelete: (id: number) => Promise<void> | void; onRefresh: () => Promise<void>; onSetStatus: (id: number, status: string) => Promise<void>; onShowFeedback: (tone: "success" | "error", text: string) => void }) {
  void forwardRecords;
  const [leftTab, setLeftTab] = useState<"running" | "draft">("running");
  const [selectedConversationId, setSelectedConversationId] = useState<number | null>(null);
  const [messageDraft, setMessageDraft] = useState("");
  const [messages, setMessages] = useState<TaskMessage[]>([]);
  const [conversationFilter, setConversationFilter] = useState("all");
  const [messageSending, setMessageSending] = useState(false);
  const [modeSwitching, setModeSwitching] = useState(false);
  const [notificationUpdatingId, setNotificationUpdatingId] = useState<number | null>(null);
  const [taskStatusUpdating, setTaskStatusUpdating] = useState<{ id: number; status: string } | null>(null);
  const [selectedConversationMessagesVersion, setSelectedConversationMessagesVersion] = useState(0);
  const [conversationMenu, setConversationMenu] = useState<{ id: number; x: number; y: number } | null>(null);
  const [deleteConversationConfirmOpen, setDeleteConversationConfirmOpen] = useState(false);
  const [clearConversationsConfirmOpen, setClearConversationsConfirmOpen] = useState(false);
  const [conversationToDelete, setConversationToDelete] = useState<number | null>(null);
  const [taskToDelete, setTaskToDelete] = useState<TaskRow | null>(null);
  const messagesRef = useRef<HTMLDivElement | null>(null);

  const runningTasks = tasks.filter((task) => task.status !== "draft");
  const draftTasks = tasks.filter((task) => task.status === "draft");
  const visibleTasks = leftTab === "running" ? runningTasks : draftTasks;
  const filteredConversations = conversations.filter((item) => conversationFilter === "all" ? true : item.status === conversationFilter);
  const selectedConversation = filteredConversations.find((item) => item.id === selectedConversationId) ?? filteredConversations[0] ?? null;
  const conversationStatus = selectedConversation?.status || "waiting";
  const isAiMode = conversationStatus === "ai";
  const isCompletedMode = conversationStatus === "completed";
  const canCompose = Boolean(selectedConversation) && !isAiMode && !isCompletedMode;
  const canSend = canCompose && Boolean(messageDraft.trim()) && !messageSending && !modeSwitching;
  const isAiTyping = isAiMode && /输入中|正在输入/.test(selectedConversation?.reason || "");

  useEffect(() => {
    if (!selectedConversation && filteredConversations.length > 0) setSelectedConversationId(filteredConversations[0].id);
    if (selectedConversationId && !filteredConversations.some((item) => item.id === selectedConversationId)) setSelectedConversationId(filteredConversations[0]?.id ?? null);
  }, [filteredConversations, selectedConversation, selectedConversationId]);

  useEffect(() => {
    if (!conversationMenu) return;
    function closeConversationMenu() {
      setConversationMenu(null);
    }
    function closeConversationMenuWithEscape(event: KeyboardEvent) {
      if (event.key === "Escape") closeConversationMenu();
    }
    window.addEventListener("click", closeConversationMenu);
    window.addEventListener("keydown", closeConversationMenuWithEscape);
    window.addEventListener("blur", closeConversationMenu);
    return () => {
      window.removeEventListener("click", closeConversationMenu);
      window.removeEventListener("keydown", closeConversationMenuWithEscape);
      window.removeEventListener("blur", closeConversationMenu);
    };
  }, [conversationMenu]);

  useEffect(() => {
    let cancelled = false;
    async function loadMessages() {
      if (!selectedConversation) {
        setMessages([]);
        return;
      }
      try {
        const data = await loadJson<{ items: TaskMessage[] }>(`/api/tasks/conversations/${selectedConversation.id}/messages`);
        if (!cancelled) setMessages(data.items);
      } catch {
        if (!cancelled) setMessages([]);
      }
    }
    loadMessages();
    setMessageDraft("");
    setMessageSending(false);
    setModeSwitching(false);
    return () => {
      cancelled = true;
    };
  }, [selectedConversation?.id, selectedConversationMessagesVersion]);

  useEffect(() => {
    if (!selectedConversation) return;
    let cancelled = false;
    const timer = window.setInterval(async () => {
      try {
        const data = await loadJson<{ items: TaskMessage[] }>(`/api/tasks/conversations/${selectedConversation.id}/messages`);
        if (!cancelled) setMessages(data.items);
      } catch {
        return;
      }
    }, 1500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [selectedConversation?.id]);

  useEffect(() => {
    if (!selectedConversation) return;
    setSelectedConversationMessagesVersion((current) => current + 1);
  }, [selectedConversation?.updated_at]);

  useEffect(() => {
    const messageBox = messagesRef.current;
    if (!messageBox) return;
    messageBox.scrollTop = messageBox.scrollHeight;
  }, [messages.length, selectedConversation?.id, isAiTyping]);

  async function sendMessage() {
    if (!selectedConversation || !canSend) return;
    setMessageSending(true);
    try {
      // 如果是验证会话，使用验证回答 API
      if (selectedConversation.status === "pending_verification") {
        await requestJson(`/api/verification/conversations/${selectedConversation.id}/answer`, { method: "POST", body: JSON.stringify({ text: messageDraft.trim() }) });
      } else {
        await requestJson(`/api/tasks/conversations/${selectedConversation.id}/messages`, { method: "POST", body: JSON.stringify({ text: messageDraft.trim() }) });
      }
      await onRefresh();
      const data = await loadJson<{ items: TaskMessage[] }>(`/api/tasks/conversations/${selectedConversation.id}/messages`);
      setMessages(data.items);
      setMessageDraft("");
    } finally {
      setMessageSending(false);
    }
  }

  async function handleVerificationButtonClick(conversationId: number, buttonIndex: number) {
    try {
      const result = await requestJson<{ ok: boolean; message: string }>(`/api/verification/conversations/${conversationId}/click-button`, {
        method: "POST",
        body: JSON.stringify({ button_index: buttonIndex })
      });
      
      if (result.ok) {
        onShowFeedback("success", result.message || "验证已完成");
        await onRefresh();
        const data = await loadJson<{ items: TaskMessage[] }>(`/api/tasks/conversations/${conversationId}/messages`);
        setMessages(data.items);
      } else {
        onShowFeedback("error", result.message || "验证失败");
      }
    } catch (exc) {
      const message = exc instanceof Error && exc.message !== "Failed to fetch" ? exc.message : "后端未响应，验证失败";
      onShowFeedback("error", message);
    }
  }

  async function setConversationMode(status: string) {
    if (!selectedConversation) return;
    setModeSwitching(true);
    try {
      await requestJson(`/api/tasks/conversations/${selectedConversation.id}/status`, { method: "POST", body: JSON.stringify({ status }) });
      if (status === "ai") setMessageDraft("");
      await onRefresh();
      const data = await loadJson<{ items: TaskMessage[] }>(`/api/tasks/conversations/${selectedConversation.id}/messages`);
      setMessages(data.items);
    } finally {
      setModeSwitching(false);
    }
  }

  async function setConversationNotifications(conversationId: number, enabled: boolean) {
    setNotificationUpdatingId(conversationId);
    try {
      const result = await requestJson<{ ok: boolean; enabled: boolean; message?: string }>(`/api/tasks/conversations/${conversationId}/notifications`, { method: "POST", body: JSON.stringify({ enabled }) });
      onShowFeedback(result.ok ? "success" : "error", result.message || (enabled ? "接收消息已开启" : "接收消息已关闭"));
      await onRefresh();
      if (selectedConversation?.id === conversationId) setSelectedConversationMessagesVersion((current) => current + 1);
    } catch (exc) {
      const message = exc instanceof Error && exc.message !== "Failed to fetch" ? exc.message : `后端未响应，${enabled ? "开启" : "关闭"}接收失败`;
      onShowFeedback("error", message);
    } finally {
      setNotificationUpdatingId(null);
    }
  }

  async function removeConversation(conversationId: number) {
    setConversationMenu(null);
    setDeleteConversationConfirmOpen(false);
    await requestJson(`/api/tasks/conversations/${conversationId}`, { method: "DELETE" });
    if (selectedConversationId === conversationId) {
      const nextConversation = filteredConversations.find((item) => item.id !== conversationId) ?? null;
      setSelectedConversationId(nextConversation?.id ?? null);
      setMessages([]);
    }
    await onRefresh();
  }

  function confirmDeleteConversation(conversationId: number) {
    setConversationToDelete(conversationId);
    setConversationMenu(null);
    setDeleteConversationConfirmOpen(true);
  }

  async function clearAllConversations() {
    setClearConversationsConfirmOpen(false);
    setConversationMenu(null);
    try {
      await requestJson("/api/tasks/conversations", { method: "DELETE" });
      setSelectedConversationId(null);
      setMessages([]);
      await onRefresh();
      onShowFeedback("success", "已清空所有会话");
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "清空会话列表失败");
    }
  }

  function confirmClearAllConversations() {
    setConversationMenu(null);
    setClearConversationsConfirmOpen(true);
  }

  function confirmDeleteTask(task: TaskRow) {
    setTaskToDelete(task);
  }

  async function deleteTaskAfterConfirm() {
    if (!taskToDelete) return;
    const task = taskToDelete;
    setTaskToDelete(null);
    try {
      await onDelete(task.id);
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "任务删除失败");
    }
  }

  async function updateTaskStatus(task: TaskRow, status: string) {
    if (taskStatusUpdating) return;
    const actionText = status === "running" ? "启动" : status === "stopped" ? "停止" : "切换";
    setTaskStatusUpdating({ id: task.id, status });
    onShowFeedback("success", `任务「${task.name}」正在${actionText}，后台准备链路可能需要一点时间，请勿重复点击。`);
    try {
      await onSetStatus(task.id, status);
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : `任务${actionText}失败`);
    } finally {
      setTaskStatusUpdating((current) => current?.id === task.id ? null : current);
    }
  }

  function renderCreateTaskMenu() {
    return (
      <Menu>
        <MenuTrigger disableButtonEnhancement>
          <Button appearance="primary">新建任务 ▾</Button>
        </MenuTrigger>
        <MenuPopover>
          <MenuList>
            <MenuItem onClick={onAddMonitor}>群组信息监控</MenuItem>
            <MenuItem onClick={onAddActiveUserCollect}>采集联系人</MenuItem>
            <MenuItem onClick={onAddGroupMessage}>批量群组信息</MenuItem>
            <MenuItem onClick={onAddBulkInvite}>批量邀请群/频道</MenuItem>
            <MenuItem onClick={onAddAccountNurture}>账号养号</MenuItem>
          </MenuList>
        </MenuPopover>
      </Menu>
    );
  }

  return (
    <div className="old-two-pane tasks-layout">
      <section className="panel side-panel">
        <div className="panel-title-row">
          <div>
            <h2>任务面板</h2>
          </div>
          <div className="icon-actions">
            {renderCreateTaskMenu()}
          </div>
        </div>
        <TabList className="pretty-tabs" selectedValue={leftTab} onTabSelect={(_, data) => setLeftTab(data.value as "running" | "draft")}>
          <Tab id="tasks-running" value="running">进行中任务</Tab>
          <Tab id="tasks-draft" value="draft">任务草稿</Tab>
        </TabList>
        <div className="task-card-list">
          {visibleTasks.length === 0 ? <div className="empty-state">当前没有任务，点击“新建任务”开始。</div> : visibleTasks.map((task) => {
            const isUpdating = taskStatusUpdating?.id === task.id;
            const pendingStatus = taskStatusUpdating?.status;
            const isStopping = task.status === "stopping" || (isUpdating && pendingStatus === "stopped");
            const taskMeta = formatTaskMeta(task);
            const taskRuntime = isUpdating ? `${pendingStatus === "running" ? "启动中" : "停止中"}，请稍候...` : formatTaskRuntimeSummary(task);
            return <TaskCard actions={<div className="task-card-actions">
              {task.status === "running" || task.status === "stopping"
                ? <button className="task-icon-button stop" disabled={isUpdating || task.status === "stopping"} onClick={() => void updateTaskStatus(task, "stopped")} title={isStopping ? "停止中..." : "停止"} type="button">{isStopping ? <span className="task-action-pending-text">停</span> : <StopTaskIcon />}</button>
                : <button className="task-icon-button play" disabled={isUpdating} onClick={() => void updateTaskStatus(task, "running")} title={isUpdating ? "启动中..." : "启动"} type="button">{isUpdating && pendingStatus === "running" ? <span className="task-action-pending-text">启</span> : <PlayTaskIcon />}</button>}
              <button className="task-icon-button edit" disabled={isUpdating || task.status === "stopping"} onClick={() => onEdit(task)} title={isUpdating || task.status === "stopping" ? "状态切换中" : "编辑"} type="button"><EditTaskIcon /></button>
              <button className="task-icon-button delete" disabled={isUpdating || task.status === "stopping"} onClick={() => confirmDeleteTask(task)} title={isUpdating || task.status === "stopping" ? "状态切换中" : "删除"} type="button"><DeleteTaskIcon /></button>
            </div>} content={task.category === "bulk_invite" ? <BulkInviteTaskCardContent task={task} meta={taskMeta} runtime={formatTaskRuntime(task.runtime_seconds || 0)} /> : undefined} key={task.id} meta={taskMeta} metaClassName={getTaskTypeClassName(task)} runtime={taskRuntime} status={isUpdating ? "starting" : task.status} title={formatTaskCardTitle(task)} />;
          })}
        </div>
      </section>

      <section className="right-tabs chat-only-panel">
        <div className="chat-shell">
          <aside className="conversation-list">
            <div className="chat-list-header">
              <select className="chat-filter-select" value={conversationFilter} onChange={(event) => setConversationFilter(event.target.value)}>
                <option value="all">全部状态</option>
                <option value="waiting">等待回复</option>
                <option value="ai">AI续聊中</option>
                <option value="manual">人工接管</option>
                <option value="pending_verification">待验证</option>
                <option value="completed">已完成</option>
                <option value="exception">异常</option>
              </select>
            </div>
            {filteredConversations.length === 0 ? <div className="empty-state">当前还没有匹配筛选条件的会话。</div> : filteredConversations.map((item) => <ConversationCard key={item.id} notificationsEnabled={Boolean(item.notifications_enabled)} notificationsLoading={notificationUpdatingId === item.id} onContextMenu={(event) => setConversationMenu({ id: item.id, x: event.clientX, y: event.clientY })} onClick={() => setSelectedConversationId(item.id)} onToggleNotifications={() => void setConversationNotifications(item.id, !Boolean(item.notifications_enabled))} selected={selectedConversation?.id === item.id} status={item.status} title={item.target_display_name || item.task_name || "会话"} meta={item.reason || item.task_name || "等待回复"} />)}
            {conversationMenu ? <div className="conversation-context-menu" style={{ left: conversationMenu.x, top: conversationMenu.y }} onClick={(event) => event.stopPropagation()} role="menu"><button className="danger" onClick={() => confirmDeleteConversation(conversationMenu.id)} role="menuitem" type="button">删除会话</button><button className="danger" onClick={confirmClearAllConversations} role="menuitem" type="button">清空会话列表</button></div> : null}
          </aside>
          <section className="chat-main">
            <header className="chat-header">
              <div className="avatar">聊</div>
              <div className="chat-header-copy">
                <h2>{selectedConversation?.target_display_name || "请选择一个会话"}</h2>
                <p>{selectedConversation?.reason || "等待私聊 / AI 续聊 / 人工接管"}</p>
              </div>
              <span className="status-pill">{selectedConversation?.status || "待私聊"}</span>
            </header>
            <div className="chat-meta-bar"><span className="meta-chip">任务：{selectedConversation?.task_name || "未关联"}</span><span className="meta-chip">聊天账号：{displayConversationAccount(selectedConversation)}</span><span className="meta-chip">更新时间：{selectedConversation?.updated_at || "-"}</span><span className="meta-chip">触发关键词：{selectedConversation?.hit_keyword || "-"}</span><span className="meta-chip">来自群：{displayConversationGroup(selectedConversation)}</span></div>
            <div className="chat-messages" ref={messagesRef}>
              {messages.length === 0 ? <div className="message-bubble incoming">当前还没有消息。</div> : messages.map((message) => {
                // 验证消息特殊渲染
                if (message.role === "system" && message.verification_buttons) {
                  let buttons: VerificationButton[] = [];
                  try {
                    buttons = JSON.parse(message.verification_buttons);
                  } catch {}
                  
                  return (
                    <div className="message-bubble verification" key={message.id}>
                      <div className="verification-header">🔐 群组验证</div>
                      <div className="verification-question">{message.text}</div>
                      {buttons.length > 0 && (
                        <div className="verification-buttons">
                          {buttons.map((btn, idx) => (
                            <button
                              key={idx}
                              className="verification-button"
                              onClick={() => handleVerificationButtonClick(message.conversation_id, idx)}
                            >
                              {btn.text || (btn.type === "url" ? "打开链接" : "验证按钮")}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                }
                
                // 普通消息渲染
                return (
                  <div 
                    className={
                      message.role === "operator" ? "message-bubble outgoing" :
                      message.role === "system" ? "message-bubble system" :
                      "message-bubble incoming"
                    } 
                    key={message.id}
                  >
                    {message.text}
                  </div>
                );
              })}
              {isAiTyping ? <div className="message-bubble typing" key="typing-indicator"><span className="typing-dot" /><span className="typing-dot" /><span className="typing-dot" /></div> : null}
            </div>
            <footer className="chat-input">
              <div className="chat-mode-switches">
                <button aria-label="切换 AI 接管" className={isAiMode ? "chat-mode-button active ai" : "chat-mode-button ai"} disabled={!selectedConversation || modeSwitching} onClick={() => setConversationMode("ai")} title="AI 接管" type="button"><ChatAiIcon /></button>
                <button aria-label="切换人工接管" className={!isAiMode && !isCompletedMode && selectedConversation ? "chat-mode-button active manual" : "chat-mode-button manual"} disabled={!selectedConversation || modeSwitching} onClick={() => setConversationMode("manual")} title="人工接管" type="button"><ChatManualIcon /></button>
              </div>
              <input disabled={!canCompose || modeSwitching} onChange={(event) => setMessageDraft(event.target.value)} placeholder={!selectedConversation ? "请选择会话后开始沟通" : isAiMode ? "AI 接管中，切换人工后可输入" : isCompletedMode ? "会话已完成" : "输入消息..."} value={messageDraft} />
              <button aria-label="发送消息" className="chat-send-button" disabled={!canSend} onClick={sendMessage} title="发送" type="button"><ChatSendIcon /></button>
            </footer>
          </section>
        </div>
      </section>
      <Dialog open={deleteConversationConfirmOpen}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>确认删除会话</DialogTitle>
            <DialogContent>确定要删除这个会话吗？删除后无法恢复。</DialogContent>
            <DialogActions>
              <Button appearance="secondary" onClick={() => setDeleteConversationConfirmOpen(false)}>取消</Button>
              <Button appearance="primary" onClick={() => conversationToDelete && removeConversation(conversationToDelete)}>确认删除</Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={Boolean(taskToDelete)}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>确认删除任务</DialogTitle>
            <DialogContent>确定要删除任务「{taskToDelete?.name || "未命名任务"}」吗？删除后无法恢复。</DialogContent>
            <DialogActions>
              <Button appearance="secondary" onClick={() => setTaskToDelete(null)}>取消</Button>
              <Button appearance="primary" onClick={() => void deleteTaskAfterConfirm()}>确认删除</Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={clearConversationsConfirmOpen}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>确认清空会话列表</DialogTitle>
            <DialogContent>确定要清空所有会话吗？此操作将删除所有会话记录，无法恢复。</DialogContent>
            <DialogActions>
              <Button appearance="secondary" onClick={() => setClearConversationsConfirmOpen(false)}>取消</Button>
              <Button appearance="primary" onClick={() => void clearAllConversations()}>确认清空</Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
    </div>
  );
}

function TasksView({ conversations, forwardRecords, tasks, summary, online, onAdd, onEdit, onDelete, onSetStatus }: { conversations: TaskConversation[]; forwardRecords: ForwardRecord[]; tasks: TaskRow[]; summary: Summary | null; online: boolean; onAdd: () => void; onEdit: (task: TaskRow) => void; onDelete: (id: number) => void; onSetStatus: (id: number, status: string) => void }) {
  const [leftTab, setLeftTab] = useState<"running" | "draft">("running");
  const [rightTab, setRightTab] = useState<"chat" | "forward">("chat");
  const [selectedConversationId, setSelectedConversationId] = useState<number | null>(null);
  const [messageDraft, setMessageDraft] = useState("");
  const [messages, setMessages] = useState<TaskMessage[]>([]);
  const runningTasks = tasks.filter((task) => task.status !== "draft");
  const draftTasks = tasks.filter((task) => task.status === "draft");
  const visibleTasks = leftTab === "running" ? runningTasks : draftTasks;
  const selectedConversation = conversations.find((item) => item.id === selectedConversationId) ?? conversations[0] ?? null;

  useEffect(() => {
    let cancelled = false;
    async function loadMessages() {
      if (!selectedConversation) {
        setMessages([]);
        return;
      }
      try {
        const data = await loadJson<{ items: TaskMessage[] }>(`/api/tasks/conversations/${selectedConversation.id}/messages`);
        if (!cancelled) setMessages(data.items);
      } catch {
        if (!cancelled) setMessages([]);
      }
    }
    loadMessages();
    return () => {
      cancelled = true;
    };
  }, [selectedConversation?.id]);

  async function sendMessage() {
    if (!selectedConversation || !messageDraft.trim()) return;
    await requestJson(`/api/tasks/conversations/${selectedConversation.id}/messages`, { method: "POST", body: JSON.stringify({ text: messageDraft }) });
    const data = await loadJson<{ items: TaskMessage[] }>(`/api/tasks/conversations/${selectedConversation.id}/messages`);
    setMessages(data.items);
    setMessageDraft("");
  }

  async function setConversationMode(status: string) {
    if (!selectedConversation) return;
    await requestJson(`/api/tasks/conversations/${selectedConversation.id}/status`, { method: "POST", body: JSON.stringify({ status }) });
    const data = await loadJson<{ items: TaskConversation[] }>("/api/tasks/conversations");
    const next = data.items;
    const current = next.find((item) => item.id === selectedConversation.id) ?? null;
    if (current) setSelectedConversationId(current.id);
  }
  return <div className="old-two-pane tasks-layout"><section className="panel side-panel"><div className="panel-title-row"><div><h2>任务面板</h2><p>{summary?.mode ?? "isolated"} · 后端{online ? "正常" : "离线"}</p></div><div className="icon-actions"><Button appearance="primary" onClick={onAdd}>新建任务</Button></div></div><div className="tabs-strip"><Button appearance={runningTasks.length > 0 ? "primary" : "subtle"}>进行中任务</Button><Button appearance={runningTasks.length === 0 ? "primary" : "subtle"}>任务草稿</Button></div><div className="task-card-list">{visibleTasks.length === 0 ? <div className="empty-state">当前没有任务，点击“新建任务”开始。</div> : visibleTasks.map((task) => <TaskCard actions={<div className="row-actions"><Button size="small" onClick={() => onSetStatus(task.id, 'running')}>启动</Button><Button size="small" onClick={() => onSetStatus(task.id, 'paused')}>暂停</Button><Button size="small" onClick={() => onSetStatus(task.id, 'stopped')}>停止</Button><Button size="small" onClick={() => onEdit(task)}>编辑</Button><Button size="small" onClick={() => onDelete(task.id)}>删除</Button></div>} key={task.id} meta={(task.category === "monitor" ? "监控任务" : "养号任务") + " · " + (task.behavior_mode === "forward" ? "转发" : "私聊")} status={task.status} title={task.name} />)}</div></section><section className="right-tabs"><div className="tabs-strip"><Button appearance={rightTab === 'chat' ? 'primary' : 'subtle'} onClick={() => setRightTab('chat')}>私聊</Button><Button appearance={rightTab === 'forward' ? 'primary' : 'subtle'} onClick={() => setRightTab('forward')}>转发记录</Button></div>{rightTab === 'chat' ? <div className="chat-shell"><aside className="conversation-list"><div className="chat-list-header">状态筛选：全部</div>{conversations.length === 0 ? <div className="empty-state">当前还没有真实会话。</div> : conversations.map((item) => <ConversationCard key={item.id} selected={selectedConversation?.id === item.id} title={item.target_display_name || item.task_name || '会话'} meta={item.reason || item.task_name || '等待回复'} onClick={() => setSelectedConversationId(item.id)} status={item.status} />)}</aside><section className="chat-main"><header className="chat-header"><div className="avatar">聊</div><div><h2>{selectedConversation?.target_display_name || '请选择一个会话'}</h2><p>{selectedConversation?.reason || '等待私聊 / AI 续聊 / 人工接管'}</p></div><span className="status-pill">{selectedConversation?.status || '待私聊'}</span></header><div className="chat-meta-bar">任务：{selectedConversation?.task_name || '未关联'} | 更新时间：{selectedConversation?.updated_at || '-'}</div><div className="chat-messages"><div className="message-bubble incoming">当前会话数据已接到真实 API。</div><div className="message-bubble outgoing">后续这里会展示完整消息流。</div></div><footer className="chat-input"><input placeholder="输入消息..." /><Button appearance="subtle">AI</Button><Button appearance="subtle">人工</Button><Button appearance="primary">发送</Button></footer></section></div> : <section className="panel table-panel"><div className="table-toolbar"><div><h2>转发记录</h2><p>展示任务模式为转发时产生的命中、成功与失败记录。</p></div></div><div className="task-card-list">{forwardRecords.length === 0 ? <div className="empty-state">当前还没有转发记录。</div> : forwardRecords.map((item) => <div className="list-card" key={item.id}><strong>{item.target_name || item.task_name || '目标'}</strong><span>{item.task_name || '未知任务'}</span><small>{item.status}</small></div>)}</div></section>}</section></div>;
}

function formatTaskRuntime(seconds: number) {
  const total = Math.max(0, Number(seconds || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hours > 0) return `${hours}h ${minutes}m ${secs}s`;
  if (minutes > 0) return `${minutes}m ${secs}s`;
  return `${secs}s`;
}

function formatTaskAccountSummary(task: Pick<TaskRow, "account_total" | "account_normal_count" | "account_exception_count">) {
  const normalCount = task.account_normal_count ?? 0;
  const exceptionCount = task.account_exception_count ?? 0;
  const total = normalCount + exceptionCount;
  return `账号[总:${total}|正常:${normalCount}|异常:${exceptionCount}]`;
}

function formatTaskMeta(task: TaskRow) {
  if (task.category === "group_message") {
    const config = task.group_message_config || {};
    const mode = config.schedule_mode === "scheduled" ? "定时发送" : config.schedule_mode === "recurring" ? `周期发送 每${config.recurring_minutes || 60}分钟` : "立即发送";
    return `批量群组信息，${mode}，群:${task.group_total ?? task.task_groups.length}，账号:${task.account_total ?? task.account_ids.length}`;
  }
  if (task.category === "active_user_collect") {
    const config = task.active_user_collect_config || {};
    const mode = config.schedule_mode === "once" ? "扫描一次" : config.schedule_mode === "recurring" ? `周期采集 每${config.recurring_minutes || 360}分钟` : "持续采集";
    return `采集联系人，${mode}，群:${task.group_total ?? task.task_groups.length}，账号:${task.account_total ?? task.account_ids.length}`;
  }
  if (task.category === "bulk_invite") {
    const contactCount = task.contact_count ?? task.contact_list?.length ?? 0;
    const accountCount = task.account_ids?.length || 0;
    return `批量邀请群/频道，目标1个，联系人${contactCount}，账号${accountCount}`;
  }
  if (task.category === "account_nurture") {
    const strategyMap: Record<string, string> = {
      conservative: "保守模式",
      moderate: "适度模式",
      aggressive: "激进模式",
    };
    const strategy = strategyMap[task.nurture_strategy || "moderate"] || "适度模式";
    const groupCount = task.group_links?.length || 0;
    const accountCount = task.nurture_total_accounts || 0;
    const currentRound = task.nurture_current_round || 0;
    const totalRounds = task.nurture_total_rounds || 0;
    const roundText = totalRounds > 0 ? `，轮次:${currentRound}/${totalRounds}` : "";
    return `养号任务，${strategy}，群:${groupCount}，账号:${accountCount}${roundText}`;
  }
  return `${task.category === "monitor" ? "群组信息监控" : "养号任务"}，${task.behavior_mode === "forward" ? "转发" : "私聊"}，${formatTaskAccountSummary(task)}`;
}

function formatTaskCardTitle(task: TaskRow) {
  return `[${task.id}]${task.name || "未命名任务"}`;
}

function getTaskTypeClassName(task: TaskRow) {
  return `task-card-type-${task.category || "default"}`;
}

function splitTaskMeta(meta: string) {
  const trimmed = meta.trim();
  if (!trimmed) return { typeLabel: "", detailText: "" };
  const separatorIndex = trimmed.search(/[，,]/);
  if (separatorIndex < 0) return { typeLabel: trimmed, detailText: "" };
  return {
    typeLabel: trimmed.slice(0, separatorIndex).trim(),
    detailText: trimmed.slice(separatorIndex + 1).trim(),
  };
}

function TaskMetaLine({ meta, typeClassName = "" }: { meta: string; typeClassName?: string }) {
  const { typeLabel, detailText } = splitTaskMeta(meta);
  return (
    <span className="task-card-info-line">
      {typeLabel ? <span className={`task-card-type-label ${typeClassName}`}>{typeLabel}</span> : null}
      {detailText ? <span className="task-card-meta-detail">{`${typeLabel ? "，" : ""}${detailText}`}</span> : null}
    </span>
  );
}

function formatTaskRuntimeSummary(task: TaskRow) {

  if (task.category === "group_message") {
    return `发送 成功:${task.send_success_count ?? 0} / 失败:${task.send_failed_count ?? 0} / 待处理:${task.send_pending_count ?? 0}`;
  }
  if (task.category === "active_user_collect") {
    return `运行 ${formatTaskRuntime(task.runtime_seconds ?? 0)} · 采集 ${task.hit_count ?? 0} 个联系人`;
  }
  if (task.category === "bulk_invite") {
    if (task.status === "stopping") return "正在停止任务并移除临时管理员权限，请稍候...";
    const successCount = task.success_count || 0;
    const failedCount = task.failed_count || 0;
    const skippedCount = task.skipped_count || 0;
    const pendingCount = task.pending_count || 0;
    const preparingAccounts = task.preparing_accounts || 0;
    const workingAccounts = task.working_accounts || 0;
    const coolingAccounts = task.cooling_accounts || 0;
    const exceptionAccounts = task.account_exception_count || 0;
    const totalCount = task.contact_count ?? task.contact_list?.length ?? 0;
    const runtime = formatTaskRuntime(task.runtime_seconds || 0);
    return `运行 ${runtime} · 成功:${successCount}/${totalCount} 失败:${failedCount} 跳过:${skippedCount} 待处理:${pendingCount} · 准备中:${preparingAccounts} 邀请中:${workingAccounts} 冷却:${coolingAccounts} 异常:${exceptionAccounts}`;
  }
  if (task.category === "account_nurture") {
    const runtime = formatTaskRuntime(task.runtime_seconds ?? 0);
    const completedAccounts = task.nurture_completed_accounts || 0;
    const totalAccounts = task.nurture_total_accounts || 0;
    const messagesSent = task.nurture_messages_sent || 0;
    const reactionsMade = task.nurture_reactions_made || 0;
    const currentRound = task.nurture_current_round || 0;
    const totalRounds = task.nurture_total_rounds || 0;
    const roundText = totalRounds > 0 ? ` · 轮次:${currentRound}/${totalRounds}` : "";
    return `运行 ${runtime} · 进度:${completedAccounts}/${totalAccounts}${roundText} · 消息:${messagesSent} 反应:${reactionsMade}`;
  }
  return `运行 ${formatTaskRuntime(task.runtime_seconds ?? 0)} · 命中 ${task.hit_count ?? 0} 次`;
}

function getBulkInviteCardStats(task: TaskRow): BulkInviteCardStats {
  const total = task.contact_count ?? task.contact_list?.length ?? 0;
  const success = task.success_count || 0;
  const failed = task.failed_count || 0;
  const skipped = task.skipped_count || 0;
  const pending = task.pending_count || 0;
  const running = Number((task as TaskRow & { running_count?: number }).running_count || 0);
  const known = success + failed + skipped + pending + running;
  const other = Math.max(0, total - known);
  const done = success + failed + skipped;
  const percent = total > 0 ? Math.min(100, (done / total) * 100) : 0;
  return { total, success, failed, skipped, pending, running, other, percent };
}

function BulkInviteTaskCardContent({ task, meta, runtime }: { task: TaskRow; meta: string; runtime: string }) {
  const stats = getBulkInviteCardStats(task);
  const otherText = stats.other + stats.skipped + stats.pending + stats.running;
  return (
    <div className="task-card-info-block bulk-task-card-progress">
      <TaskMetaLine meta={meta} typeClassName={getTaskTypeClassName(task)} />

      <div className="bulk-task-card-progress-row">
        <div className="bulk-task-card-progress-track">
          <div className="bulk-task-card-progress-fill" style={{ width: `${stats.percent}%` }} />
        </div>
        <strong>{stats.percent.toFixed(2)}%</strong>
      </div>
      <span className="task-card-info-line muted">
        {runtime} · 成功{stats.success} · 失败{stats.failed} · 其它:{otherText}
      </span>
    </div>
  );
}

function formatAccountStatus(status: string) {
 return { online: "在线", offline: "离线", validating: "验证中", connecting: "连接中", disconnecting: "断开中", session_ok: "正常", session_limited: "已登录受限", session_revoked: "Session作废", frozen: "冻结", unauthorized: "未授权", session_unauthorized: "未授权", missing_api_config: "缺API配置", missing_api: "缺API", missing_session: "缺Session", session_not_found: "Session不存在", invalid_session: "Session错误", ready_for_login: "待登录", login_check_failed: "验证失败", connect_failed: "连接失败", exception: "异常", quarantined: "已隔离", error: "异常" }[status] || status.slice(0,4);
}

function formatForwardStatus(status: string) {
 return { forwarded: "转发成功", failed: "转发失败", pending: "等待中", claimed: "处理中" }[status] || status;
}

function formatForwardGroup(groupName: string, groupLink: string) {
 const name = (groupName || "").trim();
 if (name) return name;
 const value = (groupLink || "").trim();
 if (!value) return "-";
  return value.replace(/^https?:\/\//i, "").replace(/^(?:t\.me|telegram\.me)\//i, "@").replace(/^@+/, "@").replace(/\/$/, "");
}

function TaskCard({ actions, title, meta, metaClassName = "", runtime = "", status, content }: { actions?: React.ReactNode; title: string; meta: string; metaClassName?: string; runtime?: string; status: string; content?: React.ReactNode }) {
  const statusLabel = { draft: "草稿", running: "运行中", stopping: "停止中", paused: "已暂停", stopped: "已停止" }[status] || status;
  return (
    <div className={`task-status-card task-status-card-${status}`}>
      <div className="task-card-topbar">
        <strong className="task-card-title">{title}</strong>
        <div className="task-card-actions">{actions}</div>
      </div>
      <div className="task-card-body">
        {content || (
          <div className="task-card-info-block">
            <TaskMetaLine meta={meta} typeClassName={metaClassName} />

            <span className="task-card-info-line muted">{runtime}</span>
          </div>
        )}
        <div className={`task-card-corner-status task-card-corner-status-${status}`}>
          <strong>{statusLabel}</strong>
        </div>
      </div>
    </div>
  );
}

function AccountDialogsV2({ accountDeleteOpen, accountDraft, accountEditing, accountGroups, accountOpen, apiProfiles, feedback, groupDeleteOpen, groupDraft, groupEditing, groupOpen, onAccountChange, onAccountSave, onCloseAccount, onCloseAccountDelete, onCloseGroup, onCloseGroupDelete, onConfirmAccountDelete, onConfirmGroupDelete, onGroupChange, onGroupSave, proxies, proxySubscriptions, riskTemplates }: { accountDeleteOpen: boolean; accountDraft: AccountDraft; accountEditing: boolean; accountGroups: AccountGroup[]; accountOpen: boolean; apiProfiles: ApiProfile[]; feedback: { tone: "success" | "error"; text: string } | null; groupDeleteOpen: boolean; groupDraft: GroupDraft; groupEditing: boolean; groupOpen: boolean; onAccountChange: (draft: AccountDraft) => void; onAccountSave: () => void; onCloseAccount: () => void; onCloseAccountDelete: () => void; onCloseGroup: () => void; onCloseGroupDelete: () => void; onConfirmAccountDelete: () => void; onConfirmGroupDelete: () => void; onGroupChange: (draft: GroupDraft) => void; onGroupSave: () => void; proxies: ProxyRow[]; proxySubscriptions: ProxySubscriptionRow[]; riskTemplates: RiskRow[] }) {
  async function chooseSessionFile() {
    const sessionPath = await window.pywebview?.api?.choose_session?.();
    if (sessionPath) onAccountChange({ ...accountDraft, session_path: sessionPath });
  }

  const proxyOptions = splitProxyOptions(proxies);
  const visibleAccountProxies = accountDraft.proxy_source === "subscription" ? proxyOptions.subscription : proxyOptions.manual;
  const visibleGroupProxies = groupDraft.default_proxy_source === "subscription" ? proxyOptions.subscription : proxyOptions.manual;

  return (
    <>
      <Dialog open={groupOpen}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{groupEditing ? "编辑分组" : "新增分组"}</DialogTitle>
            <DialogContent>
              <div className="dialog-form">
                <p className="required-hint">带 <span className="required-mark">*</span> 的字段为必填项</p>
                <Label>分组名称 <span className="required-mark">*</span></Label>
                <Input value={groupDraft.name} onChange={(_, data) => onGroupChange({ ...groupDraft, name: data.value })} />
                <Label>分组说明</Label>
                <Input value={groupDraft.description} onChange={(_, data) => onGroupChange({ ...groupDraft, description: data.value })} />
                <Label>API 配置</Label>
                <select value={groupDraft.api_profile_id} onChange={(event) => onGroupChange({ ...groupDraft, api_profile_id: event.target.value })}>
                  <option value="">未设置</option>
                  {apiProfiles.map((profile) => <option key={profile.id} value={String(profile.id)}>{profile.name}</option>)}
                </select>
                <Label>默认代理</Label>
                <div className="account-proxy-picker-grid">
                  <select value={groupDraft.default_proxy_source} onChange={(event) => onGroupChange({ ...groupDraft, default_proxy_source: event.target.value as GroupDraft["default_proxy_source"], default_proxy_id: "" })}>
                    <option value="inherit">未设置</option>
                    <option value="subscription">机场订阅</option>
                    <option value="manual">手动代理</option>
                  </select>
                  <select disabled={groupDraft.default_proxy_source === "inherit"} value={groupDraft.default_proxy_id} onChange={(event) => onGroupChange({ ...groupDraft, default_proxy_id: event.target.value })}>
                    <option value="">{groupDraft.default_proxy_source === "inherit" ? "未设置" : "请选择具体代理"}</option>
                    {visibleGroupProxies.map((proxy) => <option key={proxy.id} value={String(proxy.id)}>{proxyOptionLabel(proxy, proxySubscriptions)}</option>)}
                  </select>
                </div>
                <small className="account-proxy-field-hint">一级先选代理来源，二级再选具体代理；选项后缀会直接显示该代理当前测速结果。</small>
                <Label>风控模板</Label>
                <select value={groupDraft.risk_policy} onChange={(event) => onGroupChange({ ...groupDraft, risk_policy: event.target.value })}>
                  <option value="">无风控</option>
                  {riskTemplates.map((template) => <option key={template.key} value={template.key}>{template.name}</option>)}
                </select>
              </div>
            </DialogContent>
            <DialogActions>
              {feedback?.text ? <div className={feedback.tone === "error" ? "dialog-inline-feedback error" : "dialog-inline-feedback success"}>{feedback.text}</div> : <div className="dialog-inline-feedback" />}
              <Button onClick={onCloseGroup}>取消</Button>
              <Button appearance="primary" onClick={onGroupSave}>保存分组</Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={accountOpen}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{accountEditing ? "编辑账号" : "新增账号"}</DialogTitle>
            <DialogContent>
              <div className="dialog-form">
                <p className="required-hint">带 <span className="required-mark">*</span> 的字段为必填项</p>
                <Label>手机号 <span className="required-mark">*</span></Label>
                <Input placeholder="例如 +8613800000000" value={accountDraft.phone} onChange={(_, data) => onAccountChange({ ...accountDraft, phone: data.value })} />
                <Label>账号备注</Label>
                <Input value={accountDraft.display_name} onChange={(_, data) => onAccountChange({ ...accountDraft, display_name: data.value })} />
                <Label>所属分组</Label>
                <select value={accountDraft.group_id} onChange={(event) => onAccountChange({ ...accountDraft, group_id: event.target.value })}>
                  <option value="">未分组</option>
                  {accountGroups.map((group) => <option key={group.id} value={String(group.id)}>{group.name}</option>)}
                </select>
                <Label>账号 API 配置</Label>
                <select value={accountDraft.api_profile_id} onChange={(event) => onAccountChange({ ...accountDraft, api_profile_id: event.target.value })}>
                  <option value="">默认跟随分组</option>
                  {apiProfiles.map((profile) => <option key={profile.id} value={String(profile.id)}>{profile.name}</option>)}
                </select>
                <Label>代理</Label>
                <label className="account-proxy-field">
                  <div className="account-proxy-picker-grid">
                    <select value={accountDraft.proxy_source} onChange={(event) => onAccountChange({ ...accountDraft, proxy_source: event.target.value as AccountDraft["proxy_source"], proxy_id: "" })}>
                      <option value="inherit">跟随分组</option>
                      <option value="subscription">机场订阅</option>
                      <option value="manual">手动代理</option>
                    </select>
                    <select disabled={accountDraft.proxy_source === "inherit"} value={accountDraft.proxy_id} onChange={(event) => onAccountChange({ ...accountDraft, proxy_id: event.target.value })}>
                      <option value="">{accountDraft.proxy_source === "inherit" ? "跟随分组设置" : "请选择具体代理"}</option>
                      {visibleAccountProxies.map((proxy) => <option key={proxy.id} value={String(proxy.id)}>{proxyOptionLabel(proxy, proxySubscriptions)}</option>)}
                    </select>
                  </div>
                  <small className="account-proxy-field-hint">一级先选代理来源，二级再选具体代理；选项后缀会直接显示该代理当前测速结果。</small>
                </label>
                <Label>Session 路径</Label>
                <div className="account-session-row">
                  <Input className="account-session-input" placeholder="可选" value={accountDraft.session_path} onChange={(_, data) => onAccountChange({ ...accountDraft, session_path: data.value })} />
                  <Button appearance="primary" className="account-session-button" onClick={chooseSessionFile}>选择 Session</Button>
                </div>
              </div>
            </DialogContent>
            <DialogActions>
              {feedback?.text ? <div className={feedback.tone === "error" ? "dialog-inline-feedback error" : "dialog-inline-feedback success"}>{feedback.text}</div> : <div className="dialog-inline-feedback" />}
              <Button onClick={onCloseAccount}>取消</Button>
              <Button appearance="primary" onClick={onAccountSave}>保存账号</Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={groupDeleteOpen}><DialogSurface><DialogBody><DialogTitle>删除分组</DialogTitle><DialogContent><p>删除后，该分组下账号会保留，但会变成未分组状态。确认继续吗？</p></DialogContent><DialogActions><Button onClick={onCloseGroupDelete}>取消</Button><Button appearance="primary" onClick={onConfirmGroupDelete}>确认删除</Button></DialogActions></DialogBody></DialogSurface></Dialog>
      <Dialog open={accountDeleteOpen}><DialogSurface><DialogBody><DialogTitle>删除账号</DialogTitle><DialogContent><p>确认删除这个账号吗？删除后账号记录将从列表中移除。</p></DialogContent><DialogActions><Button onClick={onCloseAccountDelete}>取消</Button><Button appearance="primary" onClick={onConfirmAccountDelete}>确认删除</Button></DialogActions></DialogBody></DialogSurface></Dialog>
    </>
  );
}

function ConversationCard({ title, meta, onClick, onContextMenu, onToggleNotifications, notificationsEnabled = true, notificationsLoading = false, selected = false, status }: { title: string; meta: string; onClick?: () => void; onContextMenu?: (event: React.MouseEvent<HTMLDivElement>) => void; onToggleNotifications?: () => void; notificationsEnabled?: boolean; notificationsLoading?: boolean; selected?: boolean; status: string }) {
  function handleContextMenu(event: React.MouseEvent<HTMLDivElement>) {
    event.preventDefault();
    onContextMenu?.(event);
  }

  return <div className={selected ? "conversation-card selected" : "conversation-card"} onClick={onClick} onContextMenu={handleContextMenu}><div className="avatar small">聊</div><div className="conversation-card-copy"><strong>{title}</strong><span title={meta}>{meta}</span></div><div className="conversation-card-side"><small>{status}</small><button aria-label={notificationsEnabled ? "关闭接收消息" : "开启接收消息"} className={notificationsEnabled ? "conversation-notify-button on" : "conversation-notify-button"} disabled={notificationsLoading} onClick={(event) => { event.stopPropagation(); onToggleNotifications?.(); }} title={notificationsEnabled ? "接收中，点击关闭" : "已关闭，点击开启"} type="button">{notificationsEnabled ? <BellOnIcon /> : <BellOffIcon />}</button></div></div>;
}

function AccountsView({ accounts, apiProfiles, groups, proxies, selectedAccountIds, selectedGroupId, total, loading, error, message, onRefreshAccounts, onSelectAccounts, onSelectGroup, onAddGroup, onEditGroup, onDeleteGroup, onAddAccount, onLoginAddAccount, onBulkAssignProxy, onBulkDelete, onBulkMoveToGroup, onBulkOffline, onBulkOnline, onBulkValidate, onEditAccount, onDeleteAccount, onImportSessions, onToggleOnline, onToggleMessageNotifications, onValidate, onShowFeedback }: { accounts: Account[]; apiProfiles: ApiProfile[]; groups: AccountGroup[]; proxies: ProxyRow[]; selectedAccountIds: Set<number>; selectedGroupId: number | null; total: number; loading: boolean; error: string; message: string; onRefreshAccounts: () => Promise<void>; onSelectAccounts: (accountIds: Set<number>) => void; onSelectGroup: (id: number | null) => void; onAddGroup: () => void; onEditGroup: (group: AccountGroup) => void; onDeleteGroup: (id: number) => void; onAddAccount: () => void; onLoginAddAccount: () => void; onBulkAssignProxy: (sourceType: "manual" | "subscription") => void; onBulkDelete: () => void; onBulkMoveToGroup: (groupId: number | null) => void; onBulkOffline: () => void; onBulkOnline: () => void; onBulkValidate: () => void; onEditAccount: (account: Account) => void; onDeleteAccount: (id: number) => void; onImportSessions: () => void; onToggleOnline: (id: number, online: boolean) => void; onToggleMessageNotifications: (id: number, enabled: boolean) => void; onValidate: (id: number) => void; onShowFeedback: (tone: "success" | "error", text: string) => void }) {
  const pageSize = 12;
  const [page, setPage] = useState(1);
  const [draggingSelectedAccounts, setDraggingSelectedAccounts] = useState(false);
  const [dragOverGroupId, setDragOverGroupId] = useState<number | null>(null);
  const [dragPointer, setDragPointer] = useState<{ x: number; y: number } | null>(null);
  const [accountMenu, setAccountMenu] = useState<{ id: number; x: number; y: number } | null>(null);
  const [twoStepAccount, setTwoStepAccount] = useState<Account | null>(null);
  const [twoStepPassword, setTwoStepPassword] = useState("");
  const [twoStepConfirm, setTwoStepConfirm] = useState("");
  const [twoStepCurrentPassword, setTwoStepCurrentPassword] = useState("");
  const [twoStepSaving, setTwoStepSaving] = useState(false);
  const [bulkTwoStepOpen, setBulkTwoStepOpen] = useState(false);
  const [bulkTwoStepPassword, setBulkTwoStepPassword] = useState("");
  const [bulkTwoStepConfirm, setBulkTwoStepConfirm] = useState("");
  const [bulkTwoStepCurrentPassword, setBulkTwoStepCurrentPassword] = useState("");
  const [bulkTwoStepAccounts, setBulkTwoStepAccounts] = useState<Account[]>([]);
  const [bulkTwoStepProgress, setBulkTwoStepProgress] = useState<BulkProgress>({ running: false, total: 0, done: 0, success: 0, failed: 0, current: "", message: "", errors: [] });
  const [devicesAccount, setDevicesAccount] = useState<Account | null>(null);
  const [devicesLoading, setDevicesLoading] = useState(false);
  const [devicesError, setDevicesError] = useState("");
  const [loginDevices, setLoginDevices] = useState<AccountLoginDevice[]>([]);
  const [profileAccount, setProfileAccount] = useState<Account | null>(null);
  const [profileDraft, setProfileDraft] = useState<AccountProfileDraft>(EMPTY_ACCOUNT_PROFILE_DRAFT);
  const [profileLoading, setProfileLoading] = useState(false);
  const [profileSaving, setProfileSaving] = useState(false);
  const [profileAvatarProcessing, setProfileAvatarProcessing] = useState(false);
  const [profileError, setProfileError] = useState("");
  const [bulkProfileOpen, setBulkProfileOpen] = useState(false);
  const [bulkProfileAccounts, setBulkProfileAccounts] = useState<Account[]>([]);
  const [bulkProfileDirectory, setBulkProfileDirectory] = useState("");
  const [bulkProfileImages, setBulkProfileImages] = useState<LocalImageItem[]>([]);
  const [bulkProfileImageLoading, setBulkProfileImageLoading] = useState(false);
  const [bulkProfileRule, setBulkProfileRule] = useState<BulkUsernameRule>("random_prefix_phone");
  const [bulkProfilePrefixLength, setBulkProfilePrefixLength] = useState("4");
  const [bulkProfileSequenceStart, setBulkProfileSequenceStart] = useState("1");
  const [bulkProfileRandomDigitLength, setBulkProfileRandomDigitLength] = useState("6");
  const [bulkProfileProgress, setBulkProfileProgress] = useState<BulkProgress>({ running: false, total: 0, done: 0, success: 0, failed: 0, current: "", message: "", errors: [] });
  const [accountStatusDraft, setAccountStatusDraft] = useState("all");
  const [accountStatusFilter, setAccountStatusFilter] = useState("all");
  const [accountPhoneDraft, setAccountPhoneDraft] = useState("");
  const [accountPhoneQuery, setAccountPhoneQuery] = useState("");
  const accountTableRef = useRef<HTMLElement | null>(null);
  const profileAvatarInputRef = useRef<HTMLInputElement | null>(null);
  const groupFilteredAccounts = selectedGroupId === null ? accounts : accounts.filter((account) => account.group_id === selectedGroupId);
  const normalizedPhoneQuery = accountPhoneQuery.trim().toLowerCase();
  const visibleAccounts = groupFilteredAccounts.filter((account) => {
    if (accountStatusFilter === "missing_proxy_config" && (account.proxy_name || account.group_proxy_name)) return false;
    if (accountStatusFilter !== "all" && accountStatusFilter !== "missing_proxy_config" && account.status !== accountStatusFilter) return false;
    if (normalizedPhoneQuery && !account.phone.toLowerCase().includes(normalizedPhoneQuery)) return false;
    return true;
  });
  const totalPages = Math.max(1, Math.ceil(visibleAccounts.length / pageSize));
  const currentPage = Math.min(page, totalPages);
  const pagedAccounts = visibleAccounts.slice((currentPage - 1) * pageSize, currentPage * pageSize);
  const allPageSelected = pagedAccounts.length > 0 && pagedAccounts.every((account) => selectedAccountIds.has(account.id));
  const selectedCount = selectedAccountIds.size;
  const columns: TableColumnDefinition<Account>[] = [
    createTableColumn<Account>({ columnId: "select", renderHeaderCell: () => <input aria-label="全选当前页账号" checked={allPageSelected} onChange={() => { const next = new Set(selectedAccountIds); if (allPageSelected) pagedAccounts.forEach((account) => next.delete(account.id)); else pagedAccounts.forEach((account) => next.add(account.id)); onSelectAccounts(next); }} type="checkbox" />, renderCell: (account) => <input checked={selectedAccountIds.has(account.id)} onChange={(event) => { const next = new Set(selectedAccountIds); if (event.target.checked) next.add(account.id); else next.delete(account.id); onSelectAccounts(next); }} type="checkbox" /> }),
    createTableColumn<Account>({ columnId: "id", renderHeaderCell: () => "ID", renderCell: (account) => <span className="account-id-cell" title={`账号ID: ${account.id}`}>{account.id}</span> }),
    createTableColumn<Account>({ columnId: "phone", renderHeaderCell: () => "手机号", renderCell: (account) => account.phone || "-" }),
    createTableColumn<Account>({ columnId: "group", renderHeaderCell: () => "所属分组", renderCell: (account) => account.group_name || "未分组" }),
    createTableColumn<Account>({ columnId: "joinedGroups", renderHeaderCell: () => "已加群数", renderCell: (account) => <span title={account.joined_group_count_error || (account.joined_group_count_synced_at ? `同步时间：${account.joined_group_count_synced_at}` : "账号上线或验证后自动同步")}>{account.joined_group_count_synced_at ? account.joined_group_count ?? 0 : "-"}</span> }),
    createTableColumn<Account>({ columnId: "status", renderHeaderCell: () => "状态", renderCell: (account) => <span className={`status-chip account-status-${account.status}`}>{formatAccountStatus(account.status)}</span> }),
    createTableColumn<Account>({ columnId: "proxy", renderHeaderCell: () => "代理", renderCell: (account) => account.proxy_name || account.group_proxy_name || "未配置" }),
    createTableColumn<Account>({ columnId: "api", renderHeaderCell: () => "API", renderCell: (account) => account.api_profile_name || "-" }),
    createTableColumn<Account>({ columnId: "actions", renderHeaderCell: () => "操作", renderCell: (account) => <div className="account-row-actions"><button className={account.status === "online" ? "account-online-switch on" : "account-online-switch"} onClick={() => onToggleOnline(account.id, account.status !== "online")} title={account.status === "online" ? "下线" : "上线"} type="button"><span /></button><button className={Boolean(account.message_notifications_enabled) ? "account-action-icon inbox on" : "account-action-icon inbox"} disabled={account.status !== "online"} onClick={() => onToggleMessageNotifications(account.id, !Boolean(account.message_notifications_enabled))} title={account.status !== "online" ? "账号在线后可开启接收消息" : Boolean(account.message_notifications_enabled) ? "关闭接收消息" : "开启接收消息"} type="button"><MessageInboxIcon enabled={Boolean(account.message_notifications_enabled)} /></button><button className="account-action-icon validate" onClick={() => onValidate(account.id)} title="验证" type="button"><ValidateAccountIcon /></button><button className="account-action-icon edit" onClick={() => onEditAccount(account)} title="编辑" type="button"><EditTaskIcon /></button><button className="account-action-icon delete" onClick={() => onDeleteAccount(account.id)} title="删除" type="button"><DeleteTaskIcon /></button></div> }),
  ];

  useEffect(() => {
    setPage(1);
  }, [selectedGroupId, accountStatusFilter, accountPhoneQuery]);

  useEffect(() => {
    setPage((current) => Math.min(current, Math.max(1, Math.ceil(visibleAccounts.length / pageSize))));
  }, [visibleAccounts.length]);

  useEffect(() => {
    if (!accountMenu) return;
    function closeAccountMenu() {
      setAccountMenu(null);
    }
    function closeAccountMenuWithEscape(event: KeyboardEvent) {
      if (event.key === "Escape") closeAccountMenu();
    }
    window.addEventListener("click", closeAccountMenu);
    window.addEventListener("keydown", closeAccountMenuWithEscape);
    window.addEventListener("blur", closeAccountMenu);
    return () => {
      window.removeEventListener("click", closeAccountMenu);
      window.removeEventListener("keydown", closeAccountMenuWithEscape);
      window.removeEventListener("blur", closeAccountMenu);
    };
  }, [accountMenu]);

  useEffect(() => {
    return () => {
      revokeObjectUrl(profileDraft.avatarPreviewUrl);
    };
  }, [profileDraft.avatarPreviewUrl]);

  const contextAccount = accounts.find((account) => account.id === accountMenu?.id) ?? null;
  const suppressGroupClickIdRef = useRef<number | null>(null);

  function requireOnlineAccount(account: Account | null) {
    setAccountMenu(null);
    if (!account) return null;
    if (account.status !== "online") {
      onShowFeedback("error", "请先设置账号上线");
      return null;
    }
    return account;
  }

  function openTwoStepPasswordDialog(account: Account | null) {
    const onlineAccount = requireOnlineAccount(account);
    if (!onlineAccount) return;
    setTwoStepPassword("");
    setTwoStepConfirm("");
    setTwoStepCurrentPassword("");
    setTwoStepAccount(onlineAccount);
  }

  function selectedOnlineAccounts() {
    return accounts.filter((account) => selectedAccountIds.has(account.id) && account.status === "online");
  }

  function openBulkTwoStepPasswordDialog() {
    const onlineAccounts = selectedOnlineAccounts();
    if (onlineAccounts.length === 0) {
      onShowFeedback("error", "请选择至少一个在线账号");
      return;
    }
    setBulkTwoStepAccounts(onlineAccounts);
    setBulkTwoStepPassword("");
    setBulkTwoStepConfirm("");
    setBulkTwoStepCurrentPassword("");
    setBulkTwoStepProgress(emptyBulkProgress());
    setBulkTwoStepOpen(true);
  }

  function openBulkProfileDialog() {
    const onlineAccounts = selectedOnlineAccounts();
    if (onlineAccounts.length === 0) {
      onShowFeedback("error", "请选择至少一个在线账号");
      return;
    }
    setBulkProfileAccounts(onlineAccounts);
    setBulkProfileProgress(emptyBulkProgress());
    setBulkProfileOpen(true);
  }

  async function openLoginDevicesDialog(account: Account | null) {
    const onlineAccount = requireOnlineAccount(account);
    if (!onlineAccount) return;
    setDevicesAccount(onlineAccount);
    setLoginDevices([]);
    setDevicesError("");
    setDevicesLoading(true);
    try {
      const result = await loadJson<{ ok: boolean; items: AccountLoginDevice[]; message?: string }>(`/api/accounts/${onlineAccount.id}/login-devices`);
      if (!result.ok) throw new Error(result.message || "登录设备读取失败");
      setLoginDevices(result.items || []);
      onShowFeedback("success", result.message || "登录设备已加载");
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : "登录设备读取失败";
      setDevicesError(text);
      onShowFeedback("error", text);
    } finally {
      setDevicesLoading(false);
    }
  }

  function resetProfileDraft() {
    setProfileDraft((current) => {
      revokeObjectUrl(current.avatarPreviewUrl);
      return EMPTY_ACCOUNT_PROFILE_DRAFT;
    });
  }

  async function openAccountProfileDialog(account: Account | null) {
    const onlineAccount = requireOnlineAccount(account);
    if (!onlineAccount) return;
    resetProfileDraft();
    setProfileError("");
    setProfileLoading(true);
    setProfileAccount(onlineAccount);
    try {
      const result = await loadJson<{ ok: boolean; profile?: AccountProfile; message?: string }>(`/api/accounts/${onlineAccount.id}/profile`);
      if (!result.ok || !result.profile) throw new Error(result.message || "账号资料读取失败");
      setProfileDraft({ ...EMPTY_ACCOUNT_PROFILE_DRAFT, ...result.profile, avatarPreviewUrl: result.profile.avatar_url || "" });
      onShowFeedback("success", result.message || "账号资料已加载");
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : "账号资料读取失败";
      setProfileError(text);
      onShowFeedback("error", text);
    } finally {
      setProfileLoading(false);
    }
  }

  function closeAccountProfileDialog() {
    setProfileAccount(null);
    setProfileError("");
    setProfileLoading(false);
    setProfileSaving(false);
    setProfileAvatarProcessing(false);
    resetProfileDraft();
  }

  async function handleProfileAvatarChange(file: File | null) {
    if (profileAvatarInputRef.current) {
      profileAvatarInputRef.current.value = "";
    }
    if (!file) {
      setProfileError("");
      setProfileDraft((current) => {
        revokeObjectUrl(current.avatarPreviewUrl);
        return { ...current, avatarFile: null, avatarDataUrl: "", avatarPreviewUrl: current.avatar_url || "" };
      });
      return;
    }
    setProfileAvatarProcessing(true);
    setProfileError("正在裁剪并压缩头像...");
    try {
      const processed = await processAvatarFile(file);
      setProfileDraft((current) => {
        revokeObjectUrl(current.avatarPreviewUrl);
        return { ...current, avatarFile: processed.file, avatarDataUrl: processed.dataUrl, avatarPreviewUrl: processed.dataUrl };
      });
      setProfileError(`头像已处理为 ${AVATAR_UPLOAD_SIZE}×${AVATAR_UPLOAD_SIZE} JPEG，上传时不会使用原图。`);
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : "头像处理失败";
      setProfileError(text);
      onShowFeedback("error", text);
    } finally {
      setProfileAvatarProcessing(false);
    }
  }

  async function saveAccountProfile() {
    if (!profileAccount) return;
    if (!profileDraft.full_name.trim()) {
      setProfileError("姓名不能为空");
      return;
    }
    setProfileSaving(true);
    setProfileError("");
    try {
      const avatarBase64 = profileDraft.avatarFile ? profileDraft.avatarDataUrl || await fileToDataUrl(profileDraft.avatarFile) : "";
      const result = await requestJson<{ ok: boolean; profile?: AccountProfile; message?: string }>(`/api/accounts/${profileAccount.id}/profile`, { method: "PUT", body: JSON.stringify({ full_name: profileDraft.full_name, username: profileDraft.username, bio: profileDraft.bio, avatar_base64: avatarBase64 }) });
      if (!result.ok) throw new Error(result.message || "账号资料更新失败");
      await onRefreshAccounts();
      onShowFeedback("success", result.message || "账号资料已更新");
      closeAccountProfileDialog();
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : "账号资料更新失败";
      setProfileError(text);
      onShowFeedback("error", text);
    } finally {
      setProfileSaving(false);
    }
  }

  async function chooseBulkProfileDirectory() {
    const directory = await window.pywebview?.api?.choose_directory?.();
    if (!directory) return;
    setBulkProfileDirectory(directory);
    await loadBulkProfileImages(directory);
  }

  async function loadBulkProfileImages(directory: string) {
    if (!directory.trim()) return;
    setBulkProfileImageLoading(true);
    try {
      const result = await requestJson<{ ok: boolean; items: LocalImageItem[]; total: number; message?: string }>("/api/local-images/list", { method: "POST", body: JSON.stringify({ directory }) });
      if (!result.ok) throw new Error(result.message || "头像目录读取失败");
      setBulkProfileImages(result.items || []);
      onShowFeedback("success", result.message || `已读取 ${result.total} 张头像图片`);
    } catch (exc) {
      setBulkProfileImages([]);
      onShowFeedback("error", exc instanceof Error ? exc.message : "头像目录读取失败");
    } finally {
      setBulkProfileImageLoading(false);
    }
  }

  async function runBulkTwoStepPassword() {
    if (!bulkTwoStepPassword.trim()) {
      onShowFeedback("error", "请输入二级密码");
      return;
    }
    if (bulkTwoStepPassword !== bulkTwoStepConfirm) {
      onShowFeedback("error", "两次输入的二级密码不一致");
      return;
    }
    const targetAccounts = bulkTwoStepAccounts.filter((account) => account.status === "online");
    if (targetAccounts.length === 0) {
      onShowFeedback("error", "请选择至少一个在线账号");
      return;
    }
    setBulkTwoStepProgress({ running: true, total: targetAccounts.length, done: 0, success: 0, failed: 0, current: "", message: "正在批量设置二级密码...", errors: [] });
    for (const account of targetAccounts) {
      setBulkTwoStepProgress((current) => ({ ...current, current: accountLabel(account), message: `正在设置 ${accountLabel(account)}` }));
      try {
        const result = await requestJson<{ ok: boolean; message?: string }>(`/api/accounts/${account.id}/two-step-password`, { method: "POST", body: JSON.stringify({ password: bulkTwoStepPassword, current_password: bulkTwoStepCurrentPassword }) });
        if (!result.ok) throw new Error(result.message || "设置失败");
        setBulkTwoStepProgress((current) => ({ ...current, done: current.done + 1, success: current.success + 1 }));
      } catch (exc) {
        const text = `${accountLabel(account)}：${exc instanceof Error ? exc.message : "设置失败"}`;
        setBulkTwoStepProgress((current) => ({ ...current, done: current.done + 1, failed: current.failed + 1, errors: [text, ...current.errors].slice(0, 8) }));
      }
    }
    setBulkTwoStepProgress((current) => ({ ...current, running: false, current: "", message: `批量设置完成：成功 ${current.success}，失败 ${current.failed}` }));
    await onRefreshAccounts();
  }

  async function runBulkProfileUpdate() {
    const targetAccounts = bulkProfileAccounts.filter((account) => account.status === "online");
    if (targetAccounts.length === 0) {
      onShowFeedback("error", "请选择至少一个在线账号");
      return;
    }
    const shouldUpdateAvatar = bulkProfileDirectory.trim() && bulkProfileImages.length > 0;
    const prefixLength = Math.max(1, Math.min(12, Number(bulkProfilePrefixLength) || 4));
    const sequenceStart = Math.max(0, Number(bulkProfileSequenceStart) || 1);
    const randomDigitLength = Math.max(1, Math.min(12, Number(bulkProfileRandomDigitLength) || 6));
    setBulkProfileProgress({ running: true, total: targetAccounts.length, done: 0, success: 0, failed: 0, current: "", message: "正在批量设置资料...", errors: [] });
    for (let index = 0; index < targetAccounts.length; index += 1) {
      const account = targetAccounts[index];
      setBulkProfileProgress((current) => ({ ...current, current: accountLabel(account), message: `正在设置 ${accountLabel(account)}` }));
      try {
        const profileResult = await loadJson<{ ok: boolean; profile?: AccountProfile; message?: string }>(`/api/accounts/${account.id}/profile`);
        if (!profileResult.ok || !profileResult.profile) throw new Error(profileResult.message || "账号资料读取失败");
        const image = shouldUpdateAvatar ? bulkProfileImages[index % bulkProfileImages.length] : null;
        const avatarBase64 = image ? (await processAvatarFile(dataUrlToFile(image.data_url, image.name))).dataUrl : "";
        const username = buildBulkUsername(account, profileResult.profile, bulkProfileRule, prefixLength, sequenceStart, randomDigitLength, index);
        const fullName = profileResult.profile.full_name.trim() || account.display_name || account.phone || `Account ${account.id}`;
        const result = await requestJson<{ ok: boolean; profile?: AccountProfile; message?: string }>(`/api/accounts/${account.id}/profile`, { method: "PUT", body: JSON.stringify({ full_name: fullName, username, bio: profileResult.profile.bio || "", avatar_base64: avatarBase64 }) });
        if (!result.ok) throw new Error(result.message || "资料设置失败");
        setBulkProfileProgress((current) => ({ ...current, done: current.done + 1, success: current.success + 1 }));
      } catch (exc) {
        const text = `${accountLabel(account)}：${exc instanceof Error ? exc.message : "资料设置失败"}`;
        setBulkProfileProgress((current) => ({ ...current, done: current.done + 1, failed: current.failed + 1, errors: [text, ...current.errors].slice(0, 8) }));
      }
    }
    setBulkProfileProgress((current) => ({ ...current, running: false, current: "", message: `批量设置完成：成功 ${current.success}，失败 ${current.failed}` }));
    await onRefreshAccounts();
  }

  async function confirmTwoStepPassword() {
    if (!twoStepPassword.trim()) {
      onShowFeedback("error", "请输入二级密码");
      return;
    }
    if (twoStepPassword !== twoStepConfirm) {
      onShowFeedback("error", "两次输入的二级密码不一致");
      return;
    }
    if (!twoStepAccount) return;
    setTwoStepSaving(true);
    try {
      const result = await requestJson<{ ok: boolean; message?: string }>(`/api/accounts/${twoStepAccount.id}/two-step-password`, { method: "POST", body: JSON.stringify({ password: twoStepPassword, current_password: twoStepCurrentPassword }) });
      if (!result.ok) throw new Error(result.message || "二级密码设置失败");
      setTwoStepAccount(null);
      setTwoStepPassword("");
      setTwoStepConfirm("");
      setTwoStepCurrentPassword("");
      onShowFeedback("success", result.message || "二级密码已设置");
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "二级密码设置失败");
    } finally {
      setTwoStepSaving(false);
    }
  }

  function resolveGroupIdFromPoint(clientX: number, clientY: number) {
    const element = document.elementFromPoint(clientX, clientY);
    const groupCard = element instanceof HTMLElement ? element.closest<HTMLElement>("[data-account-group-id]") : null;
    const rawGroupId = groupCard?.dataset.accountGroupId ?? "";
    const groupId = Number(rawGroupId);
    return Number.isFinite(groupId) && groupId > 0 ? groupId : null;
  }

  function handleSelectedAccountsPointerDown(event: React.PointerEvent<HTMLDivElement>) {
    if (selectedCount === 0 || event.button !== 0) return;
    event.preventDefault();
    setDraggingSelectedAccounts(true);
    setDragOverGroupId(null);
    setDragPointer({ x: event.clientX, y: event.clientY });
  }

  function handleGroupClick(groupId: number) {
    if (suppressGroupClickIdRef.current === groupId) {
      suppressGroupClickIdRef.current = null;
      return;
    }
    onSelectGroup(selectedGroupId === groupId ? null : groupId);
  }

  useEffect(() => {
    if (!draggingSelectedAccounts) return;

    function handlePointerMove(event: PointerEvent) {
      setDragOverGroupId(resolveGroupIdFromPoint(event.clientX, event.clientY));
      setDragPointer({ x: event.clientX, y: event.clientY });
    }

    function clearDragState() {
      setDragOverGroupId(null);
      setDraggingSelectedAccounts(false);
      setDragPointer(null);
    }

    function handlePointerUp(event: PointerEvent) {
      const groupId = resolveGroupIdFromPoint(event.clientX, event.clientY);
      clearDragState();
      if (!groupId) return;
      suppressGroupClickIdRef.current = groupId;
      window.setTimeout(() => {
        if (suppressGroupClickIdRef.current === groupId) suppressGroupClickIdRef.current = null;
      }, 0);
      void onBulkMoveToGroup(groupId);
    }

    function handlePointerCancel() {
      clearDragState();
    }

    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", handlePointerUp);
    window.addEventListener("pointercancel", handlePointerCancel);
    window.addEventListener("blur", handlePointerCancel);
    const previousCursor = document.body.style.cursor;
    const previousUserSelect = document.body.style.userSelect;
    document.body.style.cursor = "grabbing";
    document.body.style.userSelect = "none";
    return () => {
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", handlePointerUp);
      window.removeEventListener("pointercancel", handlePointerCancel);
      window.removeEventListener("blur", handlePointerCancel);
      document.body.style.cursor = previousCursor;
      document.body.style.userSelect = previousUserSelect;
    };
  }, [draggingSelectedAccounts, onBulkMoveToGroup]);

  function openAccountContextMenu(event: React.MouseEvent, account: Account) {
    const rect = accountTableRef.current?.getBoundingClientRect();
    setAccountMenu({ id: account.id, x: event.clientX - (rect?.left ?? 0), y: event.clientY - (rect?.top ?? 0) });
  }

  function handleAccountFilterSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAccountStatusFilter(accountStatusDraft);
    setAccountPhoneQuery(accountPhoneDraft.trim());
  }

  function renderAddAccountMenu() {
    return (
      <Menu>
        <MenuTrigger disableButtonEnhancement>
          <Button appearance="primary">新增账号 ▾</Button>
        </MenuTrigger>
        <MenuPopover>
          <MenuList>
            <MenuItem onClick={onLoginAddAccount}>收验证码添加</MenuItem>
            <MenuItem onClick={onAddAccount}>Session 添加</MenuItem>
            <MenuItem onClick={onImportSessions}>批量导入Session</MenuItem>
          </MenuList>
        </MenuPopover>
      </Menu>
    );
  }

  function renderBulkActionsMenu() {
    return (
      <Menu>
        <MenuTrigger disableButtonEnhancement>
          <Button disabled={selectedCount === 0}>批量操作...</Button>
        </MenuTrigger>
        <MenuPopover>
          <MenuList>
            <MenuItem onClick={onBulkDelete}>批量删除</MenuItem>
            <MenuItem onClick={() => onBulkAssignProxy("manual")}>智能分配手工代理</MenuItem>
            <MenuItem onClick={() => onBulkAssignProxy("subscription")}>智能分配机场订阅代理</MenuItem>
            <MenuItem onClick={onBulkOnline}>批量上线</MenuItem>
            <MenuItem onClick={onBulkOffline}>批量下线</MenuItem>
            <MenuItem onClick={onBulkValidate}>批量验证</MenuItem>
            <MenuItem onClick={openBulkTwoStepPasswordDialog}>批量设置二级密码</MenuItem>
            <MenuItem onClick={openBulkProfileDialog}>批量设置资料</MenuItem>
          </MenuList>
        </MenuPopover>
      </Menu>
    );
  }

  return (
    <div className="old-two-pane accounts-layout">
      <section className="panel side-panel">
        <div className="panel-title-row"><div><h2>分组列表</h2><p>共 {groups.length} 个分组</p></div><Button appearance="primary" onClick={onAddGroup}>新增分组</Button></div>
        {selectedCount > 0 && <div className={draggingSelectedAccounts ? "account-bulk-drag-chip dragging" : "account-bulk-drag-chip"} onPointerDown={handleSelectedAccountsPointerDown}>已勾选 {selectedCount} 个账号，拖到分组卡可批量改组</div>}
        <div className="group-list">{groups.map((group) => <AccountGroupCard count={group.account_count} description={group.description} dragActive={dragOverGroupId === group.id} groupId={group.id} key={group.id} name={group.name} onClick={() => handleGroupClick(group.id)} onDelete={(event) => { event.stopPropagation(); onDeleteGroup(group.id); }} onEdit={(event) => { event.stopPropagation(); onEditGroup(group); }} proxyName={group.proxy_name} apiName={group.api_profile_name} riskPolicy={group.risk_policy} selected={selectedGroupId === group.id} />)}</div>
      </section>
      <section className="panel table-panel" ref={accountTableRef}>
        <div className="table-toolbar"><div><h2>账号列表</h2><p>{loading ? "正在加载..." : `当前列表，共 ${visibleAccounts.length} 个`}</p></div><form className="account-toolbar-filter" onSubmit={handleAccountFilterSubmit}><select aria-label="状态筛选" value={accountStatusDraft} onChange={(event) => setAccountStatusDraft(event.target.value)}><option value="all">全部状态</option><option value="online">在线</option><option value="offline">离线</option><option value="validating">验证中</option><option value="connecting">连接中</option><option value="missing_api_config">缺API配置</option><option value="missing_proxy_config">缺代理配置</option><option value="missing_session">缺Session</option><option value="session_revoked">Session作废</option><option value="unauthorized">未授权</option><option value="exception">异常</option></select><Input className="account-toolbar-phone-input" placeholder="手机号搜索" value={accountPhoneDraft} onChange={(_, data) => setAccountPhoneDraft(data.value)} /><Button type="submit">搜索</Button></form><div className="hero-actions">{renderBulkActionsMenu()}{renderAddAccountMenu()}</div></div>
        {message && <strong className="success-text">{message}</strong>}
        {error && <strong className="error-text">{error}</strong>}
        <ResponsiveGrid items={pagedAccounts} columns={columns} getRowId={(account) => account.id} onRowContextMenu={openAccountContextMenu} emptyText="暂无账号记录，点击账号列表中的“新增账号”创建第一条。" />
        <div className="account-pagination"><span>每页 12 条 · 第 {currentPage} / {totalPages} 页</span><div><Button disabled={currentPage <= 1} onClick={() => setPage((current) => Math.max(1, current - 1))}>上一页</Button><Button disabled={currentPage >= totalPages} onClick={() => setPage((current) => Math.min(totalPages, current + 1))}>下一页</Button></div></div>
        {accountMenu ? <div className="conversation-context-menu account-context-menu" style={{ left: accountMenu.x, top: accountMenu.y }} onClick={(event) => event.stopPropagation()} role="menu"><button onClick={() => openTwoStepPasswordDialog(contextAccount)} role="menuitem" type="button">设置二级密码</button><button onClick={() => void openLoginDevicesDialog(contextAccount)} role="menuitem" type="button">查看登录设备</button><button onClick={() => void openAccountProfileDialog(contextAccount)} role="menuitem" type="button">修改资料</button></div> : null}
      </section>
      <Dialog open={Boolean(twoStepAccount)}><DialogSurface><DialogBody><DialogTitle>设置二级密码</DialogTitle><DialogContent><div className="dialog-form"><p>当前账号：{twoStepAccount?.display_name || twoStepAccount?.phone || "-"}</p><Label>旧二级密码（已有二级密码时填写）</Label><Input disabled={twoStepSaving} type="password" value={twoStepCurrentPassword} onChange={(_, data) => setTwoStepCurrentPassword(data.value)} /><Label>新二级密码</Label><Input disabled={twoStepSaving} type="password" value={twoStepPassword} onChange={(_, data) => setTwoStepPassword(data.value)} /><Label>确认新二级密码</Label><Input disabled={twoStepSaving} type="password" value={twoStepConfirm} onChange={(_, data) => setTwoStepConfirm(data.value)} /><small className="account-dialog-hint">如果账号已有二级密码，Telegram 通常需要旧二级密码才能修改。</small></div></DialogContent><DialogActions><Button disabled={twoStepSaving} onClick={() => setTwoStepAccount(null)}>取消</Button><Button appearance="primary" disabled={twoStepSaving} onClick={() => void confirmTwoStepPassword()}>{twoStepSaving ? "设置中..." : "确认"}</Button></DialogActions></DialogBody></DialogSurface></Dialog>
      <Dialog open={bulkTwoStepOpen}><DialogSurface className="account-bulk-dialog-surface"><DialogBody><DialogTitle>批量设置二级密码</DialogTitle><DialogContent><div className="dialog-form account-bulk-dialog-form"><p>将对 {bulkTwoStepAccounts.length} 个已选在线账号设置二级密码。</p><Label>旧二级密码（已有二级密码时填写）</Label><Input disabled={bulkTwoStepProgress.running} type="password" value={bulkTwoStepCurrentPassword} onChange={(_, data) => setBulkTwoStepCurrentPassword(data.value)} /><Label>新二级密码</Label><Input disabled={bulkTwoStepProgress.running} type="password" value={bulkTwoStepPassword} onChange={(_, data) => setBulkTwoStepPassword(data.value)} /><Label>确认新二级密码</Label><Input disabled={bulkTwoStepProgress.running} type="password" value={bulkTwoStepConfirm} onChange={(_, data) => setBulkTwoStepConfirm(data.value)} /><BulkProgressPanel progress={bulkTwoStepProgress} /></div></DialogContent><DialogActions><Button disabled={bulkTwoStepProgress.running} onClick={() => setBulkTwoStepOpen(false)}>关闭</Button><Button appearance="primary" disabled={bulkTwoStepProgress.running} onClick={() => void runBulkTwoStepPassword()}>{bulkTwoStepProgress.running ? "设置中..." : "开始设置"}</Button></DialogActions></DialogBody></DialogSurface></Dialog>
      <Dialog open={bulkProfileOpen}><DialogSurface className="account-bulk-dialog-surface"><DialogBody><DialogTitle>批量设置资料</DialogTitle><DialogContent><div className="dialog-form account-bulk-dialog-form"><p>将对 {bulkProfileAccounts.length} 个已选在线账号设置资料；不选头像目录时只设置用户名。</p><Label>头像文件目录（可选）</Label><div className="account-bulk-inline-row"><Input disabled={bulkProfileProgress.running || bulkProfileImageLoading} value={bulkProfileDirectory} onChange={(_, data) => setBulkProfileDirectory(data.value)} /><Button disabled={bulkProfileProgress.running || bulkProfileImageLoading} onClick={() => void chooseBulkProfileDirectory()}>{bulkProfileImageLoading ? "读取中..." : "选择目录"}</Button><Button disabled={bulkProfileProgress.running || bulkProfileImageLoading || !bulkProfileDirectory.trim()} onClick={() => void loadBulkProfileImages(bulkProfileDirectory)}>读取</Button></div><small className="account-dialog-hint">已读取 {bulkProfileImages.length} 张图片；读取到图片时按账号顺序循环使用并压缩裁剪为 512×512 JPEG。</small><Label>用户名生成规则</Label><select disabled={bulkProfileProgress.running} value={bulkProfileRule} onChange={(event) => setBulkProfileRule(event.target.value as BulkUsernameRule)}><option value="random_prefix_sequence">随机英文前缀 + 序号</option><option value="random_prefix_phone">随机英文前缀 + 手机号后四位</option><option value="name_phone">姓名 + 手机号后四位</option><option value="random_prefix_digits">随机英文前缀 + 随机数字</option></select><div className="account-bulk-rule-grid"><label><span>随机英文位数</span><Input disabled={bulkProfileProgress.running} type="number" value={bulkProfilePrefixLength} onChange={(_, data) => setBulkProfilePrefixLength(data.value)} /></label><label><span>起始序号</span><Input disabled={bulkProfileProgress.running} type="number" value={bulkProfileSequenceStart} onChange={(_, data) => setBulkProfileSequenceStart(data.value)} /></label><label><span>随机数字位数</span><Input disabled={bulkProfileProgress.running} type="number" value={bulkProfileRandomDigitLength} onChange={(_, data) => setBulkProfileRandomDigitLength(data.value)} /></label></div><BulkProgressPanel progress={bulkProfileProgress} /></div></DialogContent><DialogActions><Button disabled={bulkProfileProgress.running} onClick={() => setBulkProfileOpen(false)}>关闭</Button><Button appearance="primary" disabled={bulkProfileProgress.running} onClick={() => void runBulkProfileUpdate()}>{bulkProfileProgress.running ? "设置中..." : "开始设置"}</Button></DialogActions></DialogBody></DialogSurface></Dialog>
      <Dialog open={Boolean(devicesAccount)}><DialogSurface className="account-devices-dialog-surface"><DialogBody><DialogTitle>查看登录设备</DialogTitle><DialogContent><div className="account-devices-dialog"><p>当前账号：{devicesAccount?.display_name || devicesAccount?.phone || "-"}</p>{devicesLoading ? <div className="empty-state">正在读取登录设备...</div> : devicesError ? <strong className="error-text">{devicesError}</strong> : loginDevices.length === 0 ? <div className="empty-state">暂无登录设备。</div> : <div className="account-device-list">{loginDevices.map((device, index) => <div className={device.current ? "account-device-card current" : "account-device-card"} key={`${device.api_id}-${device.ip}-${index}`}><div className="account-device-card-top"><strong>{device.device_model || device.app_name || "未知设备"}</strong>{device.current && <span>当前会话</span>}</div><p>{[device.platform, device.system_version, device.app_name, device.app_version].filter(Boolean).join(" · ") || "设备信息未返回"}</p><small>IP：{device.ip || "-"} · 地区：{[device.country, device.region].filter(Boolean).join(" ") || "-"}</small><small>创建：{device.date_created || "-"} · 活跃：{device.date_active || "-"}</small></div>)}</div>}</div></DialogContent><DialogActions><Button onClick={() => setDevicesAccount(null)}>关闭</Button><Button appearance="primary" disabled={!devicesAccount || devicesLoading} onClick={() => devicesAccount && void openLoginDevicesDialog(devicesAccount)}>刷新</Button></DialogActions></DialogBody></DialogSurface></Dialog>
      <Dialog open={Boolean(profileAccount)}><DialogSurface className="account-profile-dialog-surface"><DialogBody><DialogTitle>修改资料</DialogTitle><DialogContent className="account-profile-dialog-content">{profileLoading ? <div className="empty-state account-profile-loading">正在读取账号资料...</div> : <div className="account-profile-dialog"><section className="account-profile-hero compact"><input accept="image/*" hidden onChange={(event) => void handleProfileAvatarChange(event.target.files?.[0] || null)} ref={profileAvatarInputRef} type="file" /><button className="account-profile-avatar-button" onClick={() => profileAvatarInputRef.current?.click()} type="button"><div className="account-profile-avatar-preview large">{profileDraft.avatarPreviewUrl ? <img alt="头像预览" src={profileDraft.avatarPreviewUrl} /> : <span>暂无头像</span>}</div></button>{profileAvatarProcessing ? <small className="account-profile-avatar-hint">正在裁剪压缩...</small> : profileDraft.avatarFile ? <small className="account-profile-avatar-hint">已裁剪压缩为 512×512 JPEG</small> : <small className="account-profile-avatar-hint">选择图片后会自动裁剪压缩</small>}{profileDraft.avatarFile ? <button className="account-profile-reset-avatar" onClick={() => void handleProfileAvatarChange(null)} type="button">恢复原头像</button> : null}<div className="account-profile-hero-copy"><h3>{profileDraft.full_name || profileAccount?.display_name || profileAccount?.phone || "未命名账号"}</h3><p>{profileAccount ? (profileAccount.status === "online" ? "在线" : formatAccountStatus(profileAccount.status || "")) : "-"}</p></div></section><section className="account-profile-field-list"><label className="account-profile-inline-field"><span>简介</span><textarea className="account-profile-bio" value={profileDraft.bio} onChange={(event) => setProfileDraft((current) => ({ ...current, bio: event.target.value }))} /></label><label className="account-profile-inline-field"><span>姓名</span><Input value={profileDraft.full_name} onChange={(_, data) => setProfileDraft((current) => ({ ...current, full_name: data.value }))} /></label><div className="account-profile-inline-field readonly"><span>手机号</span><div className="account-profile-field-value">{profileAccount?.phone || "-"}</div></div><label className="account-profile-inline-field"><span>用户名</span><Input placeholder="username" value={profileDraft.username} onChange={(_, data) => setProfileDraft((current) => ({ ...current, username: data.value.replace(/^@+/, "") }))} /></label></section></div>}{profileError ? <strong className="error-text">{profileError}</strong> : null}</DialogContent><DialogActions><Button onClick={closeAccountProfileDialog}>取消</Button><Button appearance="primary" disabled={profileLoading || profileSaving || profileAvatarProcessing || !profileAccount} onClick={() => void saveAccountProfile()}>{profileSaving ? "保存中..." : "保存资料"}</Button></DialogActions></DialogBody></DialogSurface></Dialog>
      {draggingSelectedAccounts && dragPointer ? <div className="account-bulk-drag-ghost" style={{ left: dragPointer.x, top: dragPointer.y }}>移动 {selectedCount} 个账号到分组</div> : null}
    </div>
  );
}

function BulkProgressPanel({ progress }: { progress: BulkProgress }) {
  if (!progress.total && !progress.message && progress.errors.length === 0) return null;
  const percent = progress.total ? Math.round((progress.done / progress.total) * 100) : 0;
  return (
    <div className="account-bulk-progress-panel">
      <div className="bulk-progress-overview">
        <div className="bulk-progress-bar-head"><span>{progress.message || "等待开始"}</span><strong>{progress.done} / {progress.total}</strong></div>
        <div className="bulk-progress-track"><div className="bulk-progress-fill" style={{ width: `${percent}%` }} /></div>
        <div className="bulk-progress-percent">{percent}%{progress.current ? ` · 当前：${progress.current}` : ""}</div>
      </div>
      <div className="bulk-progress-stats-grid"><div><span>成功</span><strong>{progress.success}</strong></div><div><span>失败</span><strong>{progress.failed}</strong></div></div>
      {progress.errors.length > 0 ? <div className="account-bulk-error-list">{progress.errors.map((item, index) => <div key={`${item}-${index}`}>{item}</div>)}</div> : null}
    </div>
  );
}

function AccountGroupCard({ apiName = "未设置", count, description = "查看所有账号", dragActive = false, groupId, name, onClick, onDelete, onEdit, proxyName = "未设置", riskPolicy = "-", selected = false }: { apiName?: string; count: number; description?: string; dragActive?: boolean; groupId: number; name: string; onClick: () => void; onDelete?: (event: React.MouseEvent) => void; onEdit?: (event: React.MouseEvent) => void; proxyName?: string; riskPolicy?: string; selected?: boolean }) {
  const riskPolicyLabel = riskPolicy || "无风控";
  return <div className={dragActive ? selected ? "account-group-card selected drag-active" : "account-group-card drag-active" : selected ? "account-group-card selected" : "account-group-card"} data-account-group-id={String(groupId)} onClick={onClick}><div className="account-group-topbar"><strong className="account-group-title">{name}</strong>{(onEdit || onDelete) && <div className="account-group-actions">{onEdit && <button className="task-icon-button edit" onClick={onEdit} title="编辑" type="button"><EditTaskIcon /></button>}{onDelete && <button className="task-icon-button delete" onClick={onDelete} title="删除" type="button"><DeleteTaskIcon /></button>}</div>}</div><div className="account-group-body"><div className="account-group-info-block"><span className="account-group-info-line">代理配置：{proxyName || "未设置"}</span><span className="account-group-info-line muted">API配置：{apiName || "未设置"}</span><span className="account-group-info-line muted">风控模板：{riskPolicyLabel}</span></div><div className={selected ? "account-group-corner-status selected" : "account-group-corner-status"}><strong>{count}</strong></div></div></div>;
}

function LoginAccountDialog({ accountGroups, apiProfiles, onChange, onClose, onConfirmCode, onConfirmPassword, onSave, onStart, open, proxies, proxySubscriptions, value }: { accountGroups: AccountGroup[]; apiProfiles: ApiProfile[]; onChange: (value: LoginAccountDraft) => void; onClose: () => void; onConfirmCode: () => void; onConfirmPassword: () => void; onSave: () => void; onStart: () => void; open: boolean; proxies: ProxyRow[]; proxySubscriptions: ProxySubscriptionRow[]; value: LoginAccountDraft }) {
  const proxyOptions = splitProxyOptions(proxies);
  const visibleProxies = value.proxy_source === "subscription" ? proxyOptions.subscription : proxyOptions.manual;
  const loginApiProfiles = apiProfiles.filter((profile) => profile.name === "Web Z" || profile.name === "Desktop");
  return <Dialog open={open}><DialogSurface><DialogBody><DialogTitle>登录新增账号</DialogTitle><DialogContent><div className="dialog-form"><p className="required-hint">先选分组、API 和代理，再发送验证码；登录成功后才能保存账号。</p><Label>手机号 <span className="required-mark">*</span></Label><div className="account-session-row"><Input className="account-session-input" disabled={Boolean(value.login_id) || value.loading} placeholder="例如 +8613800000000" value={value.phone} onChange={(_, data) => onChange({ ...value, phone: data.value })} /><Button appearance="primary" disabled={value.loading || Boolean(value.login_id)} onClick={onStart}>{value.login_id ? "已发送" : "发送验证码"}</Button></div><Label>所属分组</Label><select disabled={Boolean(value.login_id) && !value.authorized} value={value.group_id} onChange={(event) => onChange({ ...value, group_id: event.target.value })}><option value="">未分组</option>{accountGroups.map((group) => <option key={group.id} value={String(group.id)}>{group.name}</option>)}</select><Label>账号 API 配置</Label><select disabled={Boolean(value.login_id) && !value.authorized} value={value.api_profile_id} onChange={(event) => onChange({ ...value, api_profile_id: event.target.value })}><option value="">默认跟随分组</option>{loginApiProfiles.map((profile) => <option key={profile.id} value={String(profile.id)}>{profile.name}</option>)}</select><Label>代理</Label><label className="account-proxy-field"><div className="account-proxy-picker-grid"><select disabled={Boolean(value.login_id) && !value.authorized} value={value.proxy_source} onChange={(event) => onChange({ ...value, proxy_source: event.target.value as LoginAccountDraft["proxy_source"], proxy_id: "" })}><option value="inherit">跟随分组</option><option value="subscription">机场订阅</option><option value="manual">手动代理</option></select><select disabled={(value.proxy_source === "inherit" || (Boolean(value.login_id) && !value.authorized))} value={value.proxy_id} onChange={(event) => onChange({ ...value, proxy_id: event.target.value })}><option value="">{value.proxy_source === "inherit" ? "跟随分组设置" : "请选择具体代理"}</option>{visibleProxies.map((proxy) => <option key={proxy.id} value={String(proxy.id)}>{proxyOptionLabel(proxy, proxySubscriptions)}</option>)}</select></div><small className="account-proxy-field-hint">发送验证码时使用这里选定的 API 和代理。</small></label>{value.login_id && !value.authorized ? <><Label>验证码 <span className="required-mark">*</span></Label><div className="account-session-row"><Input className="account-session-input" disabled={value.loading || value.password_required} value={value.code} onChange={(_, data) => onChange({ ...value, code: data.value })} /><Button appearance="primary" disabled={value.loading || value.password_required} onClick={onConfirmCode}>登录</Button></div></> : null}{value.password_required && !value.authorized ? <><Label>二级密码 <span className="required-mark">*</span></Label><div className="account-session-row"><Input className="account-session-input" disabled={value.loading} type="password" value={value.password} onChange={(_, data) => onChange({ ...value, password: data.value })} /><Button appearance="primary" disabled={value.loading} onClick={onConfirmPassword}>确认二级密码</Button></div></> : null}{value.authorized ? <><strong className="success-text">登录成功，请补充账号备注后保存</strong><Label>账号备注</Label><Input value={value.display_name} onChange={(_, data) => onChange({ ...value, display_name: data.value })} /><Label>Session 路径</Label><Input readOnly value={value.session_path} /></> : null}{value.message ? <small className="account-dialog-hint">{value.message}</small> : null}</div></DialogContent><DialogActions><Button disabled={value.loading} onClick={onClose}>取消</Button><Button appearance="primary" disabled={!value.authorized || value.loading} onClick={onSave}>保存账号</Button></DialogActions></DialogBody></DialogSurface></Dialog>;
}

function AccountDialogs({ accountDeleteOpen, accountDraft, accountEditing, accountGroups, accountOpen, apiProfiles, groupDeleteOpen, groupDraft, groupEditing, groupOpen, onAccountChange, onAccountSave, onCloseAccount, onCloseAccountDelete, onCloseGroup, onCloseGroupDelete, onConfirmAccountDelete, onConfirmGroupDelete, onGroupChange, onGroupSave, proxies, riskTemplates }: { accountDeleteOpen: boolean; accountDraft: AccountDraft; accountEditing: boolean; accountGroups: AccountGroup[]; accountOpen: boolean; apiProfiles: ApiProfile[]; groupDeleteOpen: boolean; groupDraft: { name: string; description: string; api_profile_id: string; default_proxy_id: string; risk_policy: string }; groupEditing: boolean; groupOpen: boolean; onAccountChange: (draft: AccountDraft) => void; onAccountSave: () => void; onCloseAccount: () => void; onCloseAccountDelete: () => void; onCloseGroup: () => void; onCloseGroupDelete: () => void; onConfirmAccountDelete: () => void; onConfirmGroupDelete: () => void; onGroupChange: (draft: { name: string; description: string; api_profile_id: string; default_proxy_id: string; risk_policy: string }) => void; onGroupSave: () => void; proxies: ProxyRow[]; riskTemplates: RiskRow[] }) {
  async function chooseSessionFile() {
    const sessionPath = await window.pywebview?.api?.choose_session?.();
    if (sessionPath) onAccountChange({ ...accountDraft, session_path: sessionPath });
  }

  const selectedGroupName = accountGroups.find((group) => String(group.id) === accountDraft.group_id)?.name ?? "未分组";

  return <><Dialog open={groupOpen}><DialogSurface><DialogBody><DialogTitle>{groupEditing ? "编辑分组" : "新增分组"}</DialogTitle><DialogContent><div className="dialog-form"><Label>分组名称</Label><Input value={groupDraft.name} onChange={(_, data) => onGroupChange({ ...groupDraft, name: data.value })} /><Label>分组说明</Label><Input value={groupDraft.description} onChange={(_, data) => onGroupChange({ ...groupDraft, description: data.value })} /><Label>API 配置</Label><select value={groupDraft.api_profile_id} onChange={(event) => onGroupChange({ ...groupDraft, api_profile_id: event.target.value })}><option value="">未设置</option>{apiProfiles.map((profile) => <option key={profile.id} value={String(profile.id)}>{profile.name}</option>)}</select><Label>默认代理</Label><select value={groupDraft.default_proxy_id} onChange={(event) => onGroupChange({ ...groupDraft, default_proxy_id: event.target.value })}><option value="">未设置</option>{proxies.map((proxy) => <option key={proxy.id} value={String(proxy.id)}>{proxy.name}</option>)}</select><Label>风控模板</Label><select value={groupDraft.risk_policy} onChange={(event) => onGroupChange({ ...groupDraft, risk_policy: event.target.value })}>{riskTemplates.map((template) => <option key={template.key} value={template.key}>{template.name}</option>)}</select></div></DialogContent><DialogActions><Button onClick={onCloseGroup}>取消</Button><Button appearance="primary" onClick={onGroupSave}>保存分组</Button></DialogActions></DialogBody></DialogSurface></Dialog><Dialog open={accountOpen}><DialogSurface><DialogBody><DialogTitle>{accountEditing ? "编辑账号" : "新增账号"}</DialogTitle><DialogContent><div className="dialog-form"><Label>手机号</Label><Input placeholder="例如 +8613800000000" value={accountDraft.phone} onChange={(_, data) => onAccountChange({ ...accountDraft, phone: data.value })} /><Label>账号备注</Label><Input value={accountDraft.display_name} onChange={(_, data) => onAccountChange({ ...accountDraft, display_name: data.value })} /><Label>API 配置</Label><select value={accountDraft.api_profile_id} onChange={(event) => onAccountChange({ ...accountDraft, api_profile_id: event.target.value })}><option value="">未设置</option>{apiProfiles.map((profile) => <option key={profile.id} value={String(profile.id)}>{profile.name}</option>)}</select><Label>代理</Label><select value={accountDraft.proxy_id} onChange={(event) => onAccountChange({ ...accountDraft, proxy_id: event.target.value })}><option value="">未设置</option>{proxies.map((proxy) => <option key={proxy.id} value={String(proxy.id)}>{proxy.name}</option>)}</select><p>所属分组：{selectedGroupName}</p></div></DialogContent><DialogActions><Button onClick={onCloseAccount}>取消</Button><Button appearance="primary" onClick={onAccountSave}>保存账号</Button></DialogActions></DialogBody></DialogSurface></Dialog><Dialog open={groupDeleteOpen}><DialogSurface><DialogBody><DialogTitle>删除分组</DialogTitle><DialogContent><p>删除后，该分组下账号会保留，但会变成未分组状态。确认继续吗？</p></DialogContent><DialogActions><Button onClick={onCloseGroupDelete}>取消</Button><Button appearance="primary" onClick={onConfirmGroupDelete}>确认删除</Button></DialogActions></DialogBody></DialogSurface></Dialog><Dialog open={accountDeleteOpen}><DialogSurface><DialogBody><DialogTitle>删除账号</DialogTitle><DialogContent><p>确认删除这个账号吗？删除后账号记录将从列表中移除。</p></DialogContent><DialogActions><Button onClick={onCloseAccountDelete}>取消</Button><Button appearance="primary" onClick={onConfirmAccountDelete}>确认删除</Button></DialogActions></DialogBody></DialogSurface></Dialog></>;
}

function ProxyDialogs({ bulkOpen, bulkText, deleteOpen, draft, editing, feedback, onBulkChange, onBulkSave, onChange, onCloseBulk, onCloseDelete, onCloseProxy, onConfirmDelete, onSave, proxyOpen }: { bulkOpen: boolean; bulkText: string; deleteOpen: boolean; draft: ProxyDraft; editing: boolean; feedback: { tone: "success" | "error"; text: string } | null; onBulkChange: (value: string) => void; onBulkSave: () => void; onChange: (draft: ProxyDraft) => void; onCloseBulk: () => void; onCloseDelete: () => void; onCloseProxy: () => void; onConfirmDelete: () => void; onSave: () => void; proxyOpen: boolean }) {
  return <>
    <Dialog open={proxyOpen}>
      <DialogSurface>
        <DialogBody>
          <DialogTitle>{editing ? "编辑代理" : "新增代理"}</DialogTitle>
          <DialogContent>
            <div className="dialog-form">
              <p className="required-hint">带 <span className="required-mark">*</span> 的字段为必填项</p>
              <Label>代理名称 <span className="required-mark">*</span></Label>
              <Input value={draft.name} onChange={(_, data) => onChange({ ...draft, name: data.value })} />
              <Label>代理类型 <span className="required-mark">*</span></Label>
              <Input value="SOCKS5" readOnly />
              <Label>服务器地址 <span className="required-mark">*</span></Label>
              <Input placeholder="例如 127.0.0.1" value={draft.proxy_host} onChange={(_, data) => onChange({ ...draft, proxy_host: data.value })} />
              <Label>端口 <span className="required-mark">*</span></Label>
              <Input placeholder="例如 1080" value={draft.proxy_port} onChange={(_, data) => onChange({ ...draft, proxy_port: data.value })} />
              <Label>用户名</Label>
              <Input placeholder="可选" value={draft.username} onChange={(_, data) => onChange({ ...draft, username: data.value })} />
              <Label>密码</Label>
              <Input placeholder="可选" type="password" value={draft.password} onChange={(_, data) => onChange({ ...draft, password: data.value })} />
            </div>
          </DialogContent>
          <DialogActions>
            {feedback?.text ? <div className={feedback.tone === "error" ? "dialog-inline-feedback error" : "dialog-inline-feedback success"}>{feedback.text}</div> : <div className="dialog-inline-feedback" />}
            <Button onClick={onCloseProxy}>取消</Button>
            <Button appearance="primary" onClick={onSave}>保存代理</Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
    <Dialog open={bulkOpen}>
      <DialogSurface className="proxy-bulk-dialog-surface">
        <DialogBody>
          <DialogTitle>批量导入代理</DialogTitle>
          <DialogContent>
            <div className="dialog-form proxy-bulk-dialog-form">
              <p>当前仅支持 SOCKS5。可带账号密码，也支持粘贴 `https://t.me/socks?...` 和 `socks5://...` 这类链接。</p>
              <textarea value={bulkText} onChange={(event) => onBulkChange(event.target.value)} placeholder="socks5://user:pass@127.0.0.1:1080&#10;https://t.me/socks?server=43.249.174.88&port=10808&user=user&pass=user88&#10;名称,socks5,127.0.0.1,1080,user,pass" />
            </div>
          </DialogContent>
          <DialogActions>
            {feedback?.text ? <div className={feedback.tone === "error" ? "dialog-inline-feedback error" : "dialog-inline-feedback success"}>{feedback.text}</div> : <div className="dialog-inline-feedback" />}
            <Button onClick={onCloseBulk}>取消</Button>
            <Button appearance="primary" onClick={onBulkSave}>开始导入</Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
    <Dialog open={deleteOpen}>
      <DialogSurface>
        <DialogBody>
          <DialogTitle>删除代理</DialogTitle>
          <DialogContent>
            <p>确认删除这个代理吗？</p>
          </DialogContent>
          <DialogActions>
            <Button onClick={onCloseDelete}>取消</Button>
            <Button appearance="primary" onClick={onConfirmDelete}>确认删除</Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  </>;
}

function RiskDialogs({ deleteOpen, draft, editing, onChange, onCloseDelete, onCloseTemplate, onConfirmDelete, onSave, templateOpen }: { deleteOpen: boolean; draft: RiskDraft; editing: boolean; onChange: (draft: RiskDraft) => void; onCloseDelete: () => void; onCloseTemplate: () => void; onConfirmDelete: () => void; onSave: () => void; templateOpen: boolean }) {
  const colorValue = /^#[0-9a-f]{6}$/i.test(draft.color) ? draft.color : "#0F6CBD";
  const numberProps = { inputMode: "numeric" as const, min: 0, step: 1, type: "number" as const };

  return <><Dialog open={templateOpen}><DialogSurface><DialogBody><DialogTitle>{editing ? "编辑模板" : "新增模板"}</DialogTitle><DialogContent><div className="dialog-form"><Label>模板名称</Label><Input value={draft.name} onChange={(_, data) => onChange({ ...draft, name: data.value })} /><Label>私聊每小时上限</Label><Input {...numberProps} value={draft.hour} onChange={(_, data) => onChange({ ...draft, hour: data.value })} /><Label>私聊每日上限</Label><Input {...numberProps} value={draft.day} onChange={(_, data) => onChange({ ...draft, day: data.value })} /><Label>私聊消息间隔（秒）</Label><Input {...numberProps} value={draft.dm_interval_seconds} onChange={(_, data) => onChange({ ...draft, dm_interval_seconds: data.value })} /><Label>每日加群上限</Label><Input {...numberProps} value={draft.join_day} onChange={(_, data) => onChange({ ...draft, join_day: data.value })} /><Label>群内发言每小时上限</Label><Input {...numberProps} value={draft.gmsg_hour} onChange={(_, data) => onChange({ ...draft, gmsg_hour: data.value })} /><Label>群内发言每日上限</Label><Input {...numberProps} value={draft.gmsg_day} onChange={(_, data) => onChange({ ...draft, gmsg_day: data.value })} /><Label>跨群发言时间间隔（秒）</Label><Input {...numberProps} value={draft.cross_group_message_interval_seconds} onChange={(_, data) => onChange({ ...draft, cross_group_message_interval_seconds: data.value })} /><Label>备注</Label><Input value={draft.note} onChange={(_, data) => onChange({ ...draft, note: data.value })} /><Label>标识色</Label><div className="color-picker-row"><input aria-label="标识色" type="color" value={colorValue} onChange={(event) => onChange({ ...draft, color: event.target.value })} /><Input value={draft.color} onChange={(_, data) => onChange({ ...draft, color: data.value })} /></div><label className="check-row risk-dialog-check"><input checked={draft.passive_reply_unlimited} onChange={(event) => onChange({ ...draft, passive_reply_unlimited: event.target.checked })} type="checkbox" /> <span>被动回复不受限制</span></label></div></DialogContent><DialogActions><Button onClick={onCloseTemplate}>取消</Button><Button appearance="primary" onClick={onSave}>保存</Button></DialogActions></DialogBody></DialogSurface></Dialog><Dialog open={deleteOpen}><DialogSurface><DialogBody><DialogTitle>删除模板</DialogTitle><DialogContent><p>确认删除这个模板吗？已绑定该模板的分组需要重新选择。</p></DialogContent><DialogActions><Button onClick={onCloseDelete}>取消</Button><Button appearance="primary" onClick={onConfirmDelete}>确认删除</Button></DialogActions></DialogBody></DialogSurface></Dialog></>;
}

function ApiProfileDialogs({ deleteOpen, draft, editing, onChange, onCloseDelete, onCloseProfile, onConfirmDelete, onSave, profileOpen }: { deleteOpen: boolean; draft: ApiProfileDraft; editing: boolean; onChange: (draft: ApiProfileDraft) => void; onCloseDelete: () => void; onCloseProfile: () => void; onConfirmDelete: () => void; onSave: () => void; profileOpen: boolean }) {
  return <><Dialog open={profileOpen}><DialogSurface><DialogBody><DialogTitle>{editing ? "编辑 API 配置" : "新增 API 配置"}</DialogTitle><DialogContent><div className="dialog-form"><Label>配置名称</Label><Input value={draft.name} onChange={(_, data) => onChange({ ...draft, name: data.value })} /><Label>API ID</Label><Input value={draft.api_id} onChange={(_, data) => onChange({ ...draft, api_id: data.value })} /><Label>API Hash</Label><Input value={draft.api_hash} onChange={(_, data) => onChange({ ...draft, api_hash: data.value })} /><Label>环境机型</Label><Input placeholder="例如 iPhone 13 Pro Max" value={draft.device_model} onChange={(_, data) => onChange({ ...draft, device_model: data.value })} /><Label>系统版本</Label><Input placeholder="例如 iOS 17.0" value={draft.system_version} onChange={(_, data) => onChange({ ...draft, system_version: data.value })} /><Label>App 版本</Label><Input placeholder="例如 8.4" value={draft.app_version} onChange={(_, data) => onChange({ ...draft, app_version: data.value })} /><Label>Lang Code</Label><Input placeholder="例如 en" value={draft.lang_code} onChange={(_, data) => onChange({ ...draft, lang_code: data.value })} /><Label>System Lang</Label><Input placeholder="例如 en-US" value={draft.system_lang_code} onChange={(_, data) => onChange({ ...draft, system_lang_code: data.value })} /><Label>Lang Pack</Label><Input placeholder="例如 android" value={draft.lang_pack} onChange={(_, data) => onChange({ ...draft, lang_pack: data.value })} /><Label>备注</Label><Input value={draft.description} onChange={(_, data) => onChange({ ...draft, description: data.value })} /><label className="check-row risk-dialog-check"><input checked={Boolean(draft.is_default)} onChange={(event) => onChange({ ...draft, is_default: event.target.checked })} type="checkbox" /> <span>设为默认配置</span></label></div></DialogContent><DialogActions><Button onClick={onCloseProfile}>取消</Button><Button appearance="primary" onClick={onSave}>保存配置</Button></DialogActions></DialogBody></DialogSurface></Dialog><Dialog open={deleteOpen}><DialogSurface><DialogBody><DialogTitle>删除 API 配置</DialogTitle><DialogContent><p>确认删除这组 API 配置吗？如果账号或分组仍在使用它，相关选择将失效。</p></DialogContent><DialogActions><Button onClick={onCloseDelete}>取消</Button><Button appearance="primary" onClick={onConfirmDelete}>确认删除</Button></DialogActions></DialogBody></DialogSurface></Dialog></>;
}

function countCommaLines(value: string) {
  return value.split(/[,，\n]+/).map((item) => item.trim()).filter(Boolean).length;
}

function countLines(value: string) {
  return value.split(/\n+/).map((item) => item.trim()).filter(Boolean).length;
}

function inferGroupName(groupLink: string) {
  const cleaned = normalizeTaskGroupLink(groupLink);
  return cleaned || "未命名群";
}

function AccountPickerIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="18" viewBox="0 0 24 24" width="18">
      <path d="M15.5 15.5L21 21" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" />
      <circle cx="10" cy="10" r="5.5" stroke="currentColor" strokeWidth="1.8" />
      <path d="M4.5 21C5.6 18.9 7.6 17.8 10 17.8" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" />
    </svg>
  );
}

function LegacyTaskDialogsUnused({ accounts, accountGroups, draft, editing, onChange, onClose, onPreviewFirstReplies, onSave, open }: { accounts: Account[]; accountGroups: AccountGroup[]; draft: TaskDraft; editing: boolean; onChange: (draft: TaskDraft) => void; onClose: () => void; onPreviewFirstReplies: () => void; onSave: (nextStatus?: TaskDraft["status"]) => void; open: boolean }) {
  const isNurture = draft.category === "nurture";
  const isForward = !isNurture && draft.behavior_mode === "forward";
  const selectedAccounts = accounts.filter((account) => draft.task_groups.flatMap((item) => item.account_ids).includes(account.id));
  const summary = [
    `任务：${draft.name.trim() || "未命名"}`,
    `分类 ${draft.category === "monitor" ? "监控任务" : "养号任务"}`,
    `行为 ${isForward ? "转发" : "私聊"}`,
    `关键词 ${countCommaLines(draft.keywords)} 个`,
    `${isForward ? "转发目标" : "首句模板"} ${countLines(draft.first_reply_templates)} 条`,
    `已选群 ${draft.task_groups.length} 个`,
    `账号 ${new Set(draft.task_groups.flatMap((item) => item.account_ids)).size} 个`,
    `策略 ${isForward ? "转发" : draft.ai_followup_enabled ? "AI续聊" : "人工接管"}`,
  ].join(" · ");
  const groupedAccounts = accountGroups
    .map((group) => ({ group, items: accounts.filter((account) => account.group_id === group.id) }))
    .filter((entry) => entry.items.length > 0);
  const ungroupedAccounts = accounts.filter((account) => account.group_id == null);
  const [pendingGroupLink, setPendingGroupLink] = useState("");
  const [pendingAccountIds, setPendingAccountIds] = useState<number[]>([]);
  const [accountPickerOpen, setAccountPickerOpen] = useState(false);

  function update(patch: Partial<TaskDraft>) {
    onChange({ ...draft, ...patch });
  }

  function toggleAccount(accountId: number, checked: boolean) {
    const next = checked
      ? Array.from(new Set([...pendingAccountIds, accountId]))
      : pendingAccountIds.filter((id) => id !== accountId);
    setPendingAccountIds(next);
  }

  function addTaskGroup() {
    const groupLink = pendingGroupLink.trim();
    if (!groupLink) return;
    const nextGroups = [
      ...draft.task_groups,
      {
        group_link: groupLink,
        group_name: inferGroupName(groupLink),
        member_count: 0,
        account_ids: pendingAccountIds,
      },
    ];
    update({
      task_groups: nextGroups,
      group_links: nextGroups.map((item) => item.group_link),
      account_ids: Array.from(new Set(nextGroups.flatMap((item) => item.account_ids))),
    });
    setPendingGroupLink("");
    setPendingAccountIds([]);
  }

  function removeTaskGroup(index: number) {
    const nextGroups = draft.task_groups.filter((_, itemIndex) => itemIndex !== index);
    update({
      task_groups: nextGroups,
      group_links: nextGroups.map((item) => item.group_link),
      account_ids: Array.from(new Set(nextGroups.flatMap((item) => item.account_ids))),
    });
  }

  return <Dialog open={open}><DialogSurface className="task-dialog-surface"><DialogBody><DialogTitle>{editing ? "编辑任务" : "新建任务"}</DialogTitle><DialogContent className="task-dialog-content"><div className="task-dialog-layout"><section className="task-form-card"><div className="task-summary-banner">{summary}</div><div className="task-form-section"><div><h3>任务配置</h3></div><div className="task-form-grid top"><label><select value={draft.category} onChange={(event) => update({ category: event.target.value, behavior_mode: event.target.value === "nurture" ? "dm" : draft.behavior_mode })}><option value="monitor">监控任务</option><option value="nurture">养号任务</option></select></label><label><select disabled={isNurture} value={draft.behavior_mode} onChange={(event) => update({ behavior_mode: event.target.value })}><option value="dm">私聊</option><option value="forward">转发</option></select></label><label><Input placeholder="任务名称" value={draft.name} onChange={(_, data) => update({ name: data.value })} /></label><label className="span-2"><Input disabled={isNurture} placeholder="多个关键词用换行分隔" value={draft.keywords} onChange={(_, data) => update({ keywords: data.value })} /></label></div></div><div className="task-form-section"><div className="task-section-head inline"><div><h3>{isForward ? "转发目标" : "首句模板 / AI 提示词"}</h3></div>{!isForward && !isNurture && <div className="task-toggle-row"><label className="check-row"><input checked={draft.ai_followup_enabled} onChange={(event) => update({ ai_followup_enabled: event.target.checked })} type="checkbox" /> <span>AI续聊</span></label><label className="check-row"><input checked={draft.ai_prompt_enabled} onChange={(event) => update({ ai_prompt_enabled: event.target.checked })} type="checkbox" /> <span>AI首句生成</span></label>{draft.ai_prompt_enabled && <Button appearance="secondary" className="task-preview-button" onClick={onPreviewFirstReplies}>预测生成效果</Button>}</div>}</div><label><textarea placeholder={isForward ? "每行一个目标" : "每行一条；可以是固定话术，也可以写成 AI 生成提示词。"} rows={6} value={draft.first_reply_templates} onChange={(event) => update({ first_reply_templates: event.target.value })} /></label></div><div className="task-form-section"><div className="task-section-head"><div><h3>监控群与账号</h3></div></div><div className="task-group-input-row"><Input placeholder="群链接" value={pendingGroupLink} onChange={(_, data) => setPendingGroupLink(data.value)} /><Input placeholder="监控账号" value={pendingAccountIds.map((accountId) => accounts.find((account) => account.id === accountId)?.phone || accountId).join("，")} readOnly /><Button appearance="secondary" onClick={addTaskGroup}>确认添加</Button></div><div className="task-group-table"><div className="task-group-table-header"><span>群链接</span><span>群名称</span><span>群人数</span><span>已分配监控账号</span><span>操作</span></div>{draft.task_groups.length === 0 ? <div className="task-group-table-empty">暂无监控群，点击“确认添加”添加第一条。</div> : draft.task_groups.map((item, index) => <div className="task-group-table-row" key={`${item.group_link}-${index}`}><span title={item.group_link}>{item.group_link}</span><strong>{item.group_name || inferGroupName(item.group_link)}</strong><span>{item.member_count || 0}</span><span>{item.account_ids.map((accountId) => accounts.find((account) => account.id === accountId)?.phone || accountId).join("，") || "未分配"}</span><div className="row-actions"><Button appearance="subtle" onClick={() => removeTaskGroup(index)}>删除</Button></div></div>)}</div><div className="task-account-panel"><strong>监控账号</strong><div className="task-account-groups">{groupedAccounts.map(({ group, items }) => <div className="task-account-group" key={group.id}><div className="task-account-group-title">{group.name}</div>{items.map((account) => <label className="task-account-option" key={account.id}><input checked={pendingAccountIds.includes(account.id)} onChange={(event) => toggleAccount(account.id, event.target.checked)} type="checkbox" /> <span>{account.phone || "-"}</span><small>{account.display_name || account.group_name || "未命名账号"}</small></label>)}</div>)}{ungroupedAccounts.length > 0 && <div className="task-account-group"><div className="task-account-group-title">未分组</div>{ungroupedAccounts.map((account) => <label className="task-account-option" key={account.id}><input checked={pendingAccountIds.includes(account.id)} onChange={(event) => toggleAccount(account.id, event.target.checked)} type="checkbox" /> <span>{account.phone || "-"}</span><small>{account.display_name || "未命名账号"}</small></label>)}</div>}</div></div></div></section></div></DialogContent><DialogActions><Button onClick={onClose}>取消</Button><Button appearance="secondary" onClick={() => onSave("draft")}>保存草稿</Button><Button appearance="primary" onClick={() => onSave("running")}>保存并启动</Button></DialogActions></DialogBody></DialogSurface></Dialog>;
}

function SessionImportDialogs({ accountGroups, apiProfiles, onChange, onClose, onSave, open, proxies, proxySubscriptions, value }: { accountGroups: AccountGroup[]; apiProfiles: ApiProfile[]; onChange: (value: { directory: string; group_id: string; api_profile_id: string; proxy_source: "inherit" | "manual" | "subscription"; proxy_id: string }) => void; onClose: () => void; onSave: () => void; open: boolean; proxies: ProxyRow[]; proxySubscriptions: ProxySubscriptionRow[]; value: { directory: string; group_id: string; api_profile_id: string; proxy_source: "inherit" | "manual" | "subscription"; proxy_id: string } }) {
  const proxyOptions = splitProxyOptions(proxies);
  const visibleImportProxies = value.proxy_source === "subscription" ? proxyOptions.subscription : proxyOptions.manual;
  return <Dialog open={open}><DialogSurface><DialogBody><DialogTitle>导入 Session</DialogTitle><DialogContent><div className="dialog-form"><Label>Session 目录</Label><Input value={value.directory} onChange={(_, data) => onChange({ ...value, directory: data.value })} /><Label>所在分组</Label><select value={value.group_id} onChange={(event) => onChange({ ...value, group_id: event.target.value })}><option value="">未分组</option>{accountGroups.map((group) => <option key={group.id} value={String(group.id)}>{group.name}</option>)}</select><Label>API 配置</Label><select value={value.api_profile_id} onChange={(event) => onChange({ ...value, api_profile_id: event.target.value })}><option value="">默认跟随分组</option>{apiProfiles.map((profile) => <option key={profile.id} value={String(profile.id)}>{profile.name}</option>)}</select><Label>代理</Label><label className="account-proxy-field"><div className="account-proxy-picker-grid"><select value={value.proxy_source} onChange={(event) => onChange({ ...value, proxy_source: event.target.value as "inherit" | "manual" | "subscription", proxy_id: "" })}><option value="inherit">跟随分组</option><option value="subscription">机场订阅</option><option value="manual">手动代理</option></select><select disabled={value.proxy_source === "inherit"} value={value.proxy_id} onChange={(event) => onChange({ ...value, proxy_id: event.target.value })}><option value="">{value.proxy_source === "inherit" ? "跟随分组设置" : "请选择具体代理"}</option>{visibleImportProxies.map((proxy) => <option key={proxy.id} value={String(proxy.id)}>{proxyOptionLabel(proxy, proxySubscriptions)}</option>)}</select></div><small className="account-proxy-field-hint">一级先选代理来源，二级再选具体代理；选项后缀会直接显示该代理当前测速结果。</small></label><p>会递归扫描所选目录及所有子目录中的 .session 文件。</p></div></DialogContent><DialogActions><Button onClick={onClose}>取消</Button><Button appearance="primary" onClick={onSave}>扫描并导入</Button></DialogActions></DialogBody></DialogSurface></Dialog>;
}

function ProxySubscriptionDialogs({ draft, editing, onChange, onClose, onSave, open }: { draft: ProxySubscriptionDraft; editing: boolean; onChange: (draft: ProxySubscriptionDraft) => void; onClose: () => void; onSave: () => void; open: boolean }) {
  return <Dialog open={open}><DialogSurface><DialogBody><DialogTitle>{editing ? "编辑订阅" : "新建订阅"}</DialogTitle><DialogContent><div className="dialog-form"><p>只需要填写订阅地址即可导入。名称可选，留空会自动根据链接生成。</p><Label>订阅名称（可选）</Label><Input placeholder="例如 我的主订阅" value={draft.name} onChange={(_, data) => onChange({ ...draft, name: data.value })} /><Label>订阅地址</Label><Input placeholder="https://example.com/subscribe" value={draft.subscription_url} onChange={(_, data) => onChange({ ...draft, subscription_url: data.value })} /></div></DialogContent><DialogActions><Button onClick={onClose}>取消</Button><Button appearance="primary" onClick={onSave}>{editing ? "保存并刷新" : "导入订阅"}</Button></DialogActions></DialogBody></DialogSurface></Dialog>;
}

function SettingsView({ apiProfiles, draft, onAddApi, onChange, onDeleteApi, onEditApi, onSave, onToggleApiDefault }: { apiProfiles: ApiProfile[]; draft: Settings | null; onAddApi: () => void; onChange: (settings: Settings) => void; onDeleteApi: (id: number) => void; onEditApi: (profile: ApiProfile) => void; onSave: () => void; onToggleApiDefault: (profile: ApiProfile, isDefault: boolean) => void }) {
  return <SettingsViewV2 apiProfiles={apiProfiles} draft={draft} onAddApi={onAddApi} onChange={onChange} onDeleteApi={onDeleteApi} onEditApi={onEditApi} onSave={onSave} onToggleApiDefault={onToggleApiDefault} />;
  const value = draft ?? { session_dir: "backend/data/sessions", tdata_dir: "backend/data/tdata", log_dir: "backend/data/logs", socks5_port_start: 11001, socks5_port_end: 11999, debug_mode: true, ai_mode: "builtin", ai_provider: "openai", ai_api_key: "", ai_model_name: "", ai_base_url: "" };
  const providerOptions = [...Object.entries(AI_PROVIDER_DEFAULTS).map(([key, item]) => ({ value: key, label: item.label })), { value: "custom", label: "自定义" }];
  const selectedProviderDefault = AI_PROVIDER_DEFAULTS[value.ai_provider];
  const isCustomAiProvider = value.ai_provider === "custom";
  useEffect(() => {
    const addressInput = document.querySelector(".settings-ai-grid label:nth-child(4) input");
    if (addressInput instanceof HTMLInputElement) {
      addressInput.readOnly = !isCustomAiProvider;
    }
    if (!isCustomAiProvider && selectedProviderDefault && value.ai_base_url !== selectedProviderDefault.baseUrl) {
      onChange({ ...value, ai_base_url: selectedProviderDefault.baseUrl });
    }
  }, [isCustomAiProvider, onChange, selectedProviderDefault, value]);
  const update = (patch: Partial<Settings>) => onChange({ ...value, ...patch });
  const apiColumns: TableColumnDefinition<ApiProfile>[] = [
    createTableColumn<ApiProfile>({ columnId: "name", renderHeaderCell: () => "配置名称", renderCell: (profile) => <strong>{profile.name}</strong> }),
    createTableColumn<ApiProfile>({ columnId: "apiId", renderHeaderCell: () => "API ID", renderCell: (profile) => profile.api_id }),
    createTableColumn<ApiProfile>({ columnId: "apiHash", renderHeaderCell: () => "API Hash", renderCell: (profile) => profile.api_hash }),
    createTableColumn<ApiProfile>({ columnId: "environment", renderHeaderCell: () => "环境", renderCell: (profile) => formatApiEnvironment(profile) }),
    createTableColumn<ApiProfile>({ columnId: "description", renderHeaderCell: () => "备注", renderCell: (profile) => profile.description || "-" }),
    createTableColumn<ApiProfile>({ columnId: "default", renderHeaderCell: () => "默认", renderCell: (profile) => <button className={Boolean(profile.is_default) ? "account-online-switch on" : "account-online-switch"} onClick={() => onToggleApiDefault(profile, !profile.is_default)} title={Boolean(profile.is_default) ? "取消默认" : "设为默认"} type="button"><span /></button> }),
    createTableColumn<ApiProfile>({ columnId: "actions", renderHeaderCell: () => "操作", renderCell: (profile) => <div className="account-row-actions"><button className="account-action-icon edit" onClick={() => onEditApi(profile)} title="编辑" type="button"><EditTaskIcon /></button><button className="account-action-icon delete" onClick={() => onDeleteApi(profile.id)} title="删除" type="button"><DeleteTaskIcon /></button></div> }),
  ];
  return <div className="settings-stack"><section className="panel settings-panel settings-basic-panel"><h2>基础设置</h2><div className="form-grid settings-basic-grid"><label>Session 目录<input value={value.session_dir} onChange={(event) => update({ session_dir: event.target.value })} /></label><label>TData 目录<input value={value.tdata_dir} onChange={(event) => update({ tdata_dir: event.target.value })} /></label><label>日志目录<input value={value.log_dir} onChange={(event) => update({ log_dir: event.target.value })} /></label><Button appearance="primary" className="settings-save-button" onClick={onSave}>保存设置</Button></div></section><section className="panel settings-panel settings-ai-panel"><div className="table-toolbar"><div><h2>AI 配置</h2><p>选择主流 AI 提供商后填写 KEY 即可，模型 ID 可选；自定义提供商需填写接口地址、KEY 和模型 ID。<a className="settings-inline-link" href="https://aihop.org" rel="noreferrer" target="_blank">推荐中转站 https://aihop.org</a></p></div><span className="status-pill">已读取</span></div><div className="form-grid settings-ai-grid"><label>模型提供商<select value={value.ai_provider} onChange={(event) => update({ ai_provider: event.target.value })}>{providerOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label><label>API Key<input value="" placeholder="未显示" readOnly /></label><label>模型 ID<input value={value.ai_model_name} onChange={(event) => update({ ai_model_name: event.target.value })} /></label><label>接口地址<input value={value.ai_base_url} onChange={(event) => update({ ai_base_url: event.target.value })} /></label><Button appearance="primary" className="settings-save-button" onClick={onSave}>保存 AI 配置</Button></div></section><section className="panel settings-panel"><div className="table-toolbar"><h2>API管理</h2><Button appearance="primary" onClick={onAddApi}>新增 API 配置</Button></div><div className="api-profile-list">{apiProfiles.length === 0 && <div className="module-row"><span>还没有 API 配置</span><strong>点击新增 API 配置创建第一条</strong></div>}{apiProfiles.map((profile) => <div className="module-row" key={profile.id}><span>{profile.name} | {profile.api_id}</span><div className="row-actions"><Button size="small" onClick={() => onEditApi(profile)}>编辑</Button><Button size="small" onClick={() => onDeleteApi(profile.id)}>删除</Button></div></div>)}</div></section></div>;
}

function SettingsViewV2({ apiProfiles, draft, onAddApi, onChange, onDeleteApi, onEditApi, onSave, onToggleApiDefault }: { apiProfiles: ApiProfile[]; draft: Settings | null; onAddApi: () => void; onChange: (settings: Settings) => void; onDeleteApi: (id: number) => void; onEditApi: (profile: ApiProfile) => void; onSave: () => void; onToggleApiDefault: (profile: ApiProfile, isDefault: boolean) => void }) {
  const value = draft ?? { session_dir: "backend/data/sessions", tdata_dir: "backend/data/tdata", log_dir: "backend/data/logs", socks5_port_start: 11001, socks5_port_end: 11999, debug_mode: true, ai_mode: "builtin", ai_provider: "openai", ai_api_key: "", ai_model_name: "", ai_base_url: "" };
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      document.querySelectorAll(".settings-ai-panel input[type='password']").forEach((node) => {
        if (node instanceof HTMLInputElement) node.type = "text";
      });
    });
    return () => window.cancelAnimationFrame(frame);
  });
  const providerOptions = [
    { value: "openai", label: "OpenAI" },
    { value: "deepseek", label: "DeepSeek" },
    { value: "kimi", label: "Kimi" },
    { value: "qwen", label: "通义千问" },
    { value: "doubao", label: "豆包" },
    { value: "zhipu", label: "智谱 AI" },
    { value: "gemini", label: "Gemini" },
    { value: "custom", label: "中转站（自定义）" },
  ];
  const update = (patch: Partial<Settings>) => onChange({ ...value, ...patch });
  const apiColumns: TableColumnDefinition<ApiProfile>[] = [
    createTableColumn<ApiProfile>({ columnId: "name", renderHeaderCell: () => "配置名称", renderCell: (profile) => <strong>{profile.name}</strong> }),
    createTableColumn<ApiProfile>({ columnId: "apiId", renderHeaderCell: () => "API ID", renderCell: (profile) => profile.api_id }),
    createTableColumn<ApiProfile>({ columnId: "apiHash", renderHeaderCell: () => "API Hash", renderCell: (profile) => profile.api_hash }),
    createTableColumn<ApiProfile>({ columnId: "environment", renderHeaderCell: () => "环境", renderCell: (profile) => formatApiEnvironment(profile) }),
    createTableColumn<ApiProfile>({ columnId: "description", renderHeaderCell: () => "备注", renderCell: (profile) => profile.description || "-" }),
    createTableColumn<ApiProfile>({ columnId: "default", renderHeaderCell: () => "默认", renderCell: (profile) => <button className={Boolean(profile.is_default) ? "account-online-switch on" : "account-online-switch"} onClick={() => onToggleApiDefault(profile, !profile.is_default)} title={Boolean(profile.is_default) ? "取消默认" : "设为默认"} type="button"><span /></button> }),
    createTableColumn<ApiProfile>({ columnId: "actions", renderHeaderCell: () => "操作", renderCell: (profile) => <div className="account-row-actions"><button className="account-action-icon edit" onClick={() => onEditApi(profile)} title="编辑" type="button"><EditTaskIcon /></button><button className="account-action-icon delete" onClick={() => onDeleteApi(profile.id)} title="删除" type="button"><DeleteTaskIcon /></button></div> }),
  ];

  return <div className="settings-stack"><section className="panel settings-panel settings-basic-panel"><h2>基础设置</h2><div className="form-grid settings-basic-grid"><label>Session 目录<input value={value.session_dir} onChange={(event) => update({ session_dir: event.target.value })} /></label><label>TData 目录<input value={value.tdata_dir} onChange={(event) => update({ tdata_dir: event.target.value })} /></label><label>日志目录<input value={value.log_dir} onChange={(event) => update({ log_dir: event.target.value })} /></label><label>SOCKS5 起始端口<input value={String(value.socks5_port_start)} onChange={(event) => update({ socks5_port_start: Number(event.target.value) || 0 })} /></label><label>SOCKS5 结束端口<input value={String(value.socks5_port_end)} onChange={(event) => update({ socks5_port_end: Number(event.target.value) || 0 })} /></label><Button appearance="primary" className="settings-save-button" onClick={onSave}>保存设置</Button></div></section><section className="panel settings-panel settings-ai-panel"><div className="table-toolbar"><div><h2>AI 配置</h2><p>选择主流 AI 提供商后填写 KEY 即可，模型 ID 可选；自定义提供商需填写接口地址、KEY 和模型 ID。<a className="settings-inline-link" href="https://aihop.org" rel="noreferrer" target="_blank">推荐中转站 https://aihop.org</a></p></div><span className="status-pill">已读取</span></div><div className="form-grid settings-ai-grid"><label>模型提供商<select value={value.ai_provider} onChange={(event) => update({ ai_provider: event.target.value })}>{providerOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label><label className="settings-api-key-field">API Key<input autoComplete="off" value={value.ai_api_key} onChange={(event) => update({ ai_api_key: event.target.value })} placeholder="填写 AI API Key" type="password" /></label><label>模型 ID<input value={value.ai_model_name} onChange={(event) => update({ ai_model_name: event.target.value })} /></label><label>接口地址<input value={value.ai_base_url} onChange={(event) => update({ ai_base_url: event.target.value })} /></label><Button appearance="primary" className="settings-save-button" onClick={onSave}>保存 AI 配置</Button></div></section><section className="panel settings-panel"><div className="table-toolbar"><h2>API管理</h2><div className="hero-actions"><Button appearance="primary" onClick={onAddApi}>新增 API 配置</Button></div></div><ResponsiveGrid className="api-profile-grid-wrap" items={apiProfiles} columns={apiColumns} getRowId={(profile) => profile.id} emptyText="还没有 API 配置" /></section></div>;

  return <div className="settings-stack"><section className="panel settings-panel settings-basic-panel"><h2>基础设置</h2><div className="form-grid settings-basic-grid"><label>Session 目录<input value={value.session_dir} onChange={(event) => update({ session_dir: event.target.value })} /></label><label>TData 目录<input value={value.tdata_dir} onChange={(event) => update({ tdata_dir: event.target.value })} /></label><label>日志目录<input value={value.log_dir} onChange={(event) => update({ log_dir: event.target.value })} /></label><Button appearance="primary" className="settings-save-button" onClick={onSave}>保存设置</Button></div></section><section className="panel settings-panel settings-ai-panel"><div className="table-toolbar"><div><h2>AI 配置</h2><p>选择主流 AI 提供商后填写 KEY 即可，模型 ID 可选；自定义提供商需填写接口地址、KEY 和模型 ID。<a className="settings-inline-link" href="https://aihop.org" rel="noreferrer" target="_blank">推荐中转站 https://aihop.org</a></p></div><span className="status-pill">已读取</span></div><div className="form-grid settings-ai-grid"><label>模型提供商<select value={value.ai_provider} onChange={(event) => update({ ai_provider: event.target.value })}>{providerOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label><label className="settings-api-key-field">API Key<input autoComplete="off" value={value.ai_api_key} onChange={(event) => update({ ai_api_key: event.target.value })} placeholder="填写 AI API Key" type="password" /></label><label>模型 ID<input value={value.ai_model_name} onChange={(event) => update({ ai_model_name: event.target.value })} /></label><label>接口地址<input value={value.ai_base_url} onChange={(event) => update({ ai_base_url: event.target.value })} /></label><Button appearance="primary" className="settings-save-button" onClick={onSave}>保存 AI 配置</Button></div></section><section className="panel settings-panel"><div className="table-toolbar"><h2>API管理</h2><div className="hero-actions"><Button appearance="primary" onClick={onAddApi}>新增 API 配置</Button></div></div><ResponsiveGrid className="api-profile-grid-wrap" items={apiProfiles} columns={apiColumns} getRowId={(profile) => profile.id} emptyText="暂无 API 配置，点击新增 API 配置创建第一条。" /></section></div>;
}

function formatApiEnvironment(profile: ApiProfile) {
  return [profile.device_model, profile.system_version, profile.app_version].filter(Boolean).join(" / ") || "-";
}

function SettingsViewClean({ aiTesting, apiBase, apiProfiles, draft, riskTemplates, onAddApi, onAddRisk, onChange, onCopyRisk, onDeleteApi, onDeleteRisk, onEditApi, onEditRisk, onSave, onShowFeedback, onTestAi, onLicenseChanged, onToggleApiDefault }: { aiTesting: boolean; apiBase: string; apiProfiles: ApiProfile[]; draft: Settings | null; riskTemplates: RiskRow[]; onAddApi: () => void; onAddRisk: () => void; onChange: (settings: Settings) => void; onCopyRisk: (key: string) => void; onDeleteApi: (id: number) => void; onDeleteRisk: (key: string) => void; onEditApi: (profile: ApiProfile) => void; onEditRisk: (item: RiskRow) => void; onSave: () => void; onShowFeedback: (tone: "success" | "error", text: string) => void; onTestAi: () => void; onLicenseChanged: (state: LicenseState) => void; onToggleApiDefault: (profile: ApiProfile, isDefault: boolean) => void }) {
  const value = draft ?? { session_dir: "backend/data/sessions", tdata_dir: "backend/data/tdata", log_dir: "backend/data/logs", socks5_port_start: 11001, socks5_port_end: 11999, debug_mode: true, ai_mode: "builtin", ai_provider: "openai", ai_api_key: "", ai_model_name: "", ai_base_url: "" };
  const update = (patch: Partial<Settings>) => onChange({ ...value, ...patch });
  const providerOptions = [...Object.entries(AI_PROVIDER_DEFAULTS).map(([key, item]) => ({ value: key, label: item.label })), { value: "custom", label: "自定义" }];
  const selectedProviderDefault = AI_PROVIDER_DEFAULTS[value.ai_provider];
  const isCustomAiMode = value.ai_mode === "custom";
  const isCustomAiProvider = value.ai_provider === "custom";
  const updateProvider = (provider: string) => {
    const defaults = AI_PROVIDER_DEFAULTS[provider];
    update({ ai_provider: provider, ai_base_url: defaults ? defaults.baseUrl : value.ai_base_url });
  };
  const apiColumns: TableColumnDefinition<ApiProfile>[] = [
    createTableColumn<ApiProfile>({ columnId: "name", renderHeaderCell: () => "配置名称", renderCell: (profile) => <strong>{profile.name}</strong> }),
    createTableColumn<ApiProfile>({ columnId: "apiId", renderHeaderCell: () => "API ID", renderCell: (profile) => profile.api_id }),
    createTableColumn<ApiProfile>({ columnId: "apiHash", renderHeaderCell: () => "API Hash", renderCell: (profile) => profile.api_hash }),
    createTableColumn<ApiProfile>({ columnId: "environment", renderHeaderCell: () => "环境", renderCell: (profile) => formatApiEnvironment(profile) }),
    createTableColumn<ApiProfile>({ columnId: "description", renderHeaderCell: () => "备注", renderCell: (profile) => profile.description || "-" }),
    createTableColumn<ApiProfile>({ columnId: "default", renderHeaderCell: () => "默认", renderCell: (profile) => <button className={Boolean(profile.is_default) ? "account-online-switch on" : "account-online-switch"} onClick={() => onToggleApiDefault(profile, !profile.is_default)} title={Boolean(profile.is_default) ? "取消默认" : "设为默认"} type="button"><span /></button> }),
    createTableColumn<ApiProfile>({ columnId: "actions", renderHeaderCell: () => "操作", renderCell: (profile) => <div className="account-row-actions"><button className="account-action-icon edit" onClick={() => onEditApi(profile)} title="编辑" type="button"><EditTaskIcon /></button><button className="account-action-icon delete" onClick={() => onDeleteApi(profile.id)} title="删除" type="button"><DeleteTaskIcon /></button></div> }),
  ];
  return <div className="settings-stack">
    <LicensePanel apiBase={apiBase} onShowFeedback={onShowFeedback} onLicenseChanged={onLicenseChanged} />
    <section className="panel settings-panel settings-basic-panel">
      <div className="settings-basic-header"><h2>基础设置</h2><div className="settings-links"><a href="https://xinghe.aihop.org" rel="noreferrer" target="_blank">官网</a><a href="https://t.me/xinghe_9527" rel="noreferrer" target="_blank">交流群</a></div></div>
      <div className="form-grid settings-basic-grid">
        <label className="settings-path-field">Session 目录<input value={value.session_dir} onChange={(event) => update({ session_dir: event.target.value })} /></label>
        <label className="settings-path-field">TData 目录<input value={value.tdata_dir} onChange={(event) => update({ tdata_dir: event.target.value })} /></label>
        <label className="settings-path-field">日志目录<input value={value.log_dir} onChange={(event) => update({ log_dir: event.target.value })} /></label>
        <label className="settings-port-field">SOCKS5 起始端口<input inputMode="numeric" min="1" step="1" type="number" value={String(value.socks5_port_start)} onChange={(event) => update({ socks5_port_start: Number(event.target.value) || 0 })} /></label>
        <label className="settings-port-field">SOCKS5 结束端口<input inputMode="numeric" min="1" step="1" type="number" value={String(value.socks5_port_end)} onChange={(event) => update({ socks5_port_end: Number(event.target.value) || 0 })} /></label>
        <Button appearance="primary" className="settings-save-button settings-save-button-compact" onClick={onSave}>保存设置</Button>
      </div>
    </section>
    <section className="panel settings-panel settings-ai-panel">
      <div className="table-toolbar"><h2>AI 配置</h2></div>
      <div className="settings-ai-card-actions"><label className="settings-ai-mode-switch"><span>AI 模式</span><Select value={value.ai_mode || "builtin"} onChange={(_, data) => update({ ai_mode: data.value })}><option value="builtin">内置 AI</option><option value="custom">自定义 AI</option></Select></label><Button appearance="secondary" className="settings-test-button" disabled={aiTesting} onClick={onTestAi}>{aiTesting ? "测试中..." : isCustomAiMode ? "测试自定义 AI" : "测试内置 AI"}</Button></div>
      {isCustomAiMode && <div className="form-grid settings-ai-grid settings-ai-custom-grid">
        <label>模型提供商<select value={value.ai_provider} onChange={(event) => updateProvider(event.target.value)}>{providerOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>
        <label>接口地址<input readOnly={!isCustomAiProvider} value={isCustomAiProvider ? value.ai_base_url : selectedProviderDefault?.baseUrl || value.ai_base_url} onChange={(event) => update({ ai_base_url: event.target.value })} /></label>
        <label className="settings-api-key-field">API Key<input autoComplete="off" value={value.ai_api_key} onChange={(event) => update({ ai_api_key: event.target.value })} placeholder="填写自己的 AI API Key" type="password" /></label>
        <label>模型 ID<input placeholder={selectedProviderDefault?.model || ""} value={value.ai_model_name} onChange={(event) => update({ ai_model_name: event.target.value })} /></label>
        <div className="settings-ai-actions"><Button appearance="primary" className="settings-save-button" onClick={onSave}>保存自定义 AI</Button></div>
      </div>}
    </section>
    <section className="panel settings-panel"><div className="table-toolbar"><h2>API管理</h2><div className="hero-actions"><Button appearance="primary" onClick={onAddApi}>新增 API 配置</Button></div></div><ResponsiveGrid className="api-profile-grid-wrap" items={apiProfiles} columns={apiColumns} getRowId={(profile) => profile.id} emptyText="还没有 API 配置" /></section>
    <section className="panel settings-panel"><div className="table-toolbar"><div><h2>风控模板</h2><p>可新增、编辑、复制、删除模板；分组在账号管理里绑定。</p></div><div className="hero-actions"><Button appearance="primary" onClick={onAddRisk}>新增风控模板</Button></div></div><RiskTemplateTable items={riskTemplates} onCopy={onCopyRisk} onDelete={onDeleteRisk} onEdit={onEditRisk} /></section>
  </div>;
}

function SettingsViewCompact({ aiTesting, apiProfiles, draft, onAddApi, onChange, onDeleteApi, onEditApi, onSave, onTestAi, onToggleApiDefault }: { aiTesting: boolean; apiProfiles: ApiProfile[]; draft: Settings | null; onAddApi: () => void; onChange: (settings: Settings) => void; onDeleteApi: (id: number) => void; onEditApi: (profile: ApiProfile) => void; onSave: () => void; onTestAi: () => void; onToggleApiDefault: (profile: ApiProfile, isDefault: boolean) => void }) {
  const value = draft ?? { session_dir: "backend/data/sessions", tdata_dir: "backend/data/tdata", log_dir: "backend/data/logs", socks5_port_start: 11001, socks5_port_end: 11999, debug_mode: true, ai_mode: "builtin", ai_provider: "openai", ai_api_key: "", ai_model_name: "", ai_base_url: "" };
  const providerOptions = [...Object.entries(AI_PROVIDER_DEFAULTS).map(([key, item]) => ({ value: key, label: item.label })), { value: "custom", label: "自定义" }];
  const selectedProviderDefault = AI_PROVIDER_DEFAULTS[value.ai_provider];
  const isCustomAiProvider = value.ai_provider === "custom";
  useEffect(() => {
    const addressInput = document.querySelector(".settings-ai-grid label:nth-child(4) input");
    if (addressInput instanceof HTMLInputElement) {
      addressInput.readOnly = !isCustomAiProvider;
    }
    if (!isCustomAiProvider && selectedProviderDefault && value.ai_base_url !== selectedProviderDefault.baseUrl) {
      onChange({ ...value, ai_base_url: selectedProviderDefault.baseUrl });
    }
  }, [isCustomAiProvider, onChange, selectedProviderDefault, value]);
  const update = (patch: Partial<Settings>) => onChange({ ...value, ...patch });
  const apiColumns: TableColumnDefinition<ApiProfile>[] = [
    createTableColumn<ApiProfile>({ columnId: "name", renderHeaderCell: () => "配置名称", renderCell: (profile) => <strong>{profile.name}</strong> }),
    createTableColumn<ApiProfile>({ columnId: "apiId", renderHeaderCell: () => "API ID", renderCell: (profile) => profile.api_id }),
    createTableColumn<ApiProfile>({ columnId: "apiHash", renderHeaderCell: () => "API Hash", renderCell: (profile) => profile.api_hash }),
    createTableColumn<ApiProfile>({ columnId: "environment", renderHeaderCell: () => "环境", renderCell: (profile) => formatApiEnvironment(profile) }),
    createTableColumn<ApiProfile>({ columnId: "description", renderHeaderCell: () => "备注", renderCell: (profile) => profile.description || "-" }),
    createTableColumn<ApiProfile>({ columnId: "default", renderHeaderCell: () => "默认", renderCell: (profile) => <button className={Boolean(profile.is_default) ? "account-online-switch on" : "account-online-switch"} onClick={() => onToggleApiDefault(profile, !profile.is_default)} title={Boolean(profile.is_default) ? "取消默认" : "设为默认"} type="button"><span /></button> }),
    createTableColumn<ApiProfile>({ columnId: "actions", renderHeaderCell: () => "操作", renderCell: (profile) => <div className="account-row-actions"><button className="account-action-icon edit" onClick={() => onEditApi(profile)} title="编辑" type="button"><EditTaskIcon /></button><button className="account-action-icon delete" onClick={() => onDeleteApi(profile.id)} title="删除" type="button"><DeleteTaskIcon /></button></div> }),
  ];

  return <div className="settings-stack"><section className="panel settings-panel settings-basic-panel"><div className="settings-basic-header"><h2>基础设置</h2><div className="settings-links"><a href="https://xinghe.aihop.org" rel="noreferrer" target="_blank">官网</a><a href="https://t.me/xinghe_9527" rel="noreferrer" target="_blank">交流群</a></div></div><div className="form-grid settings-basic-grid"><label className="settings-path-field">Session 目录<input value={value.session_dir} onChange={(event) => update({ session_dir: event.target.value })} /></label><label className="settings-path-field">TData 目录<input value={value.tdata_dir} onChange={(event) => update({ tdata_dir: event.target.value })} /></label><label className="settings-path-field">日志目录<input value={value.log_dir} onChange={(event) => update({ log_dir: event.target.value })} /></label><label className="settings-port-field">SOCKS5 起始端口<input inputMode="numeric" min="1" step="1" type="number" value={String(value.socks5_port_start)} onChange={(event) => update({ socks5_port_start: Number(event.target.value) || 0 })} /></label><label className="settings-port-field">SOCKS5 结束端口<input inputMode="numeric" min="1" step="1" type="number" value={String(value.socks5_port_end)} onChange={(event) => update({ socks5_port_end: Number(event.target.value) || 0 })} /></label><Button appearance="primary" className="settings-save-button settings-save-button-compact" onClick={onSave}>保存设置</Button></div></section><section className="panel settings-panel settings-ai-panel"><div className="table-toolbar"><div><h2>AI 配置</h2><p>选择主流 AI 提供商后填写 KEY 即可，模型 ID 可选；自定义提供商需填写接口地址、KEY 和模型 ID。<a className="settings-inline-link" href="https://aihop.org" rel="noreferrer" target="_blank">推荐中转站 https://aihop.org</a></p></div><span className="status-pill">已读取</span></div><div className="form-grid settings-ai-grid"><label>模型提供商<select value={value.ai_provider} onChange={(event) => update({ ai_provider: event.target.value })}>{providerOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label><label className="settings-api-key-field">API Key<input autoComplete="off" value={value.ai_api_key} onChange={(event) => update({ ai_api_key: event.target.value })} placeholder="填写 AI API Key" type="password" /></label><label>模型 ID<input value={value.ai_model_name} onChange={(event) => update({ ai_model_name: event.target.value })} /></label><label>接口地址<input value={value.ai_base_url} onChange={(event) => update({ ai_base_url: event.target.value })} /></label><Button appearance="primary" className="settings-save-button" onClick={onSave}>保存 AI 配置</Button></div></section><section className="panel settings-panel"><div className="table-toolbar"><h2>API管理</h2><div className="hero-actions"><Button appearance="primary" onClick={onAddApi}>新增 API 配置</Button></div></div><ResponsiveGrid className="api-profile-grid-wrap" items={apiProfiles} columns={apiColumns} getRowId={(profile) => profile.id} emptyText="还没有 API 配置" /></section></div>;
}

function renderProxyTestResult(row: ProxyRow) {
  const text = (row.last_test_result || "").trim();
  if (!text && row.last_tested_at) return <span className="proxy-test-chip error">失败</span>;
  if (!text) return <span className="proxy-test-chip idle">未测试</span>;

  const latencyMatch = text.match(/(\d+)ms/i);
  if (row.is_valid && latencyMatch) return <span className="proxy-test-chip success">{latencyMatch[1]}ms</span>;
  if (row.is_valid) return <span className="proxy-test-chip success">可用</span>;

  const normalized = text.toLowerCase();
  let label = "异常";
  let tone = "error";

  if (normalized.includes("authentication failed")) label = "认证失败";
  else if (normalized.includes("timed out") || normalized.includes("timeout")) label = "超时";
  else if (normalized.includes("refused")) label = "被拒绝";
  else if (normalized.includes("closed") || normalized.includes("reset")) label = "已断开";
  else if (normalized.includes("not found")) label = "不存在";
  else if (normalized.includes("rejected")) label = "已拒绝";
  else if (normalized.includes("version") || normalized.includes("protocol") || normalized.includes("method")) {
    label = "协议错";
    tone = "warning";
  } else if (normalized.includes("unreachable") || normalized.includes("host") || normalized.includes("network")) {
    label = "网络异常";
    tone = "warning";
  }

  return <span className={`proxy-test-chip ${tone}`}>{label}</span>;
}

function nodeFlag(name: string) {
  const normalized = name.toLowerCase();
  if (normalized.includes("singapore")) return "SG";
  if (normalized.includes("japan")) return "JP";
  if (normalized.includes("korea")) return "KR";
  if (normalized.includes("hong kong")) return "HK";
  if (normalized.includes("taiwan")) return "TW";
  if (normalized.includes("netherlands")) return "NL";
  if (normalized.includes("united kingdom")) return "UK";
  if (normalized.includes("united states")) return "US";
  if (normalized.includes("germany")) return "DE";
  return "--";
}

function renderNodeLatency(node: ProxySubscriptionNodePreview) {
  if (node.test_status === "ok" && typeof node.latency_ms === "number") {
    return <strong className="proxy-node-latency ok">{node.latency_ms} ms</strong>;
  }
  if (node.test_status === "timeout") {
    return <strong className="proxy-node-latency error">Timeout</strong>;
  }
  if (node.test_status === "error") {
    return <strong className="proxy-node-latency error">Failed</strong>;
  }
  return <strong className="proxy-node-latency idle">未测速</strong>;
}

function renderProxyRuntimeSummary(status: ProxyRuntimeStatus | null) {
  if (!status) return "代理核心状态未读取";
  if (status.running) return `代理核心运行中 · ${status.enabled_node_count || 0} 节点 · PID ${status.pid ?? "-"}`;
  if (status.missing_binary) return "代理核心缺少 sing-box 可执行文件";
  if (!status.ok || status.last_error) return "代理核心异常，请查看日志";
  return status.message || "代理核心未运行";
}

function renderUpdateNoticeText(notice: UpdateNotice) {
  if (notice.status === "available") return `发现新版本 v${notice.version ?? ""}，点击更新`;
  if (notice.status === "downloading") return typeof notice.progress === "number" ? `正在下载更新 ${notice.progress}%` : "正在下载更新...";
  if (notice.status === "installing") return "正在安装更新...";
  return "";
}

function splitProxyOptions(proxies: ProxyRow[]) {
  const manual = proxies.filter((proxy) => proxy.source_type !== "subscription");
  const subscription = proxies.filter((proxy) => proxy.source_type === "subscription");
  return { manual, subscription };
}

function proxyOptionLabel(proxy: ProxyRow, proxySubscriptions: ProxySubscriptionRow[]) {
  // 在所有代理下拉中显示端口，避免同名代理难以区分
  const portSuffix = proxy.proxy_port > 0 ? `:${proxy.proxy_port}` : "";
  const displayName = `${proxy.name}${portSuffix}`;

  if (proxy.source_type === "subscription" && proxy.source_subscription_id) {
    const subscription = proxySubscriptions.find((item) => item.id === proxy.source_subscription_id);
    const node = subscription?.nodes?.find((item) => subscriptionNodeKey(item) === (proxy.source_node_key || ""))
      ?? subscription?.preview_nodes?.find((item) => subscriptionNodeKey(item) === (proxy.source_node_key || ""));
    if (node) {
      if (node.test_status === "ok" && typeof node.latency_ms === "number") return `${displayName} · ${node.latency_ms}ms`;
      if (node.test_status === "timeout") return `${displayName} · 超时`;
      if (node.test_status === "error") return `${displayName} · 异常`;
      return `${displayName} · 未测速`;
    }
  }
  const test = (proxy.last_test_result || "").trim();
  if (!test) return `${displayName} · 未测试`;
  if (proxy.is_valid) {
    const latencyMatch = test.match(/(\d+)ms/i);
    return `${displayName} · ${latencyMatch ? `${latencyMatch[1]}ms` : "可用"}`;
  }
  const normalized = test.toLowerCase();
  if (normalized.includes("timed out") || normalized.includes("timeout")) return `${displayName} · 超时`;
  if (normalized.includes("refused")) return `${displayName} · 被拒绝`;
  if (normalized.includes("authentication failed")) return `${displayName} · 认证失败`;
  return `${displayName} · 异常`;
}

function subscriptionNodeKey(node: ProxySubscriptionNodePreview) {
  if (node.node_key) return node.node_key;
  return [node.name || "", node.type || "", node.server || "", String(node.port || 0), String(Math.max(0, Number(node._node_index ?? 0) || 0))].join("|");
}

function SubscriptionProxyPanel({ items, onAdd, onDelete, onRefresh, onRestartRuntime, onSpeedTest, onSpeedTestAll, onStopRuntime, onToggleEnabled }: { items: ProxySubscriptionRow[]; onAdd: () => void; onDelete: (id: number) => void; onRefresh: (id: number) => void; onRestartRuntime: () => void; onSpeedTest: (id: number) => void; onSpeedTestAll: () => void; onStopRuntime: () => void; onToggleEnabled: (id: number, enabled: boolean) => void }) {
  const [collapsedIds, setCollapsedIds] = useState<Set<number>>(() => new Set());

  const toggleCollapsed = (id: number) => {
    setCollapsedIds((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  return <section className="proxy-subscription-panel">
    <div className="table-toolbar proxy-subscription-toolbar">
      <div className="hero-actions">
        <Button appearance="primary" onClick={onAdd}>新建订阅</Button>
        <Button onClick={onSpeedTestAll}>全部测速</Button>
        <Button onClick={onStopRuntime}>停止核心</Button>
        <Button appearance="primary" onClick={onRestartRuntime}>重启核心</Button>
      </div>
    </div>

    <div className="proxy-subscription-list">
      {items.length === 0 ? <div className="proxy-subscription-empty"><strong>当前还没有订阅</strong><span>点击“新建订阅”导入第一条机场订阅，保存后系统会自动解析节点。</span></div> : items.map((item) => {
        const visibleNodes = (item.nodes && item.nodes.length > 0 ? item.nodes : item.preview_nodes) || [];
        const collapsed = collapsedIds.has(item.id);
        return <section className="proxy-subscription-section" key={item.id}><div className="proxy-subscription-divider"><span>{item.name}</span><div className="proxy-subscription-divider-line" /><div className="account-row-actions"><button aria-label={collapsed ? "展开节点" : "折叠节点"} className="account-action-icon collapse" onClick={() => toggleCollapsed(item.id)} title={collapsed ? "展开节点" : "折叠节点"} type="button"><CollapseChevronIcon collapsed={collapsed} /></button><button className={Boolean(item.enabled) ? "account-online-switch on" : "account-online-switch"} onClick={() => onToggleEnabled(item.id, !Boolean(item.enabled))} title={Boolean(item.enabled) ? "停用" : "启用"} type="button"><span /></button><button className="account-action-icon validate" onClick={() => onRefresh(item.id)} title="刷新订阅" type="button"><TestProxyIcon /></button><button className="account-action-icon speed" onClick={() => onSpeedTest(item.id)} title="测速" type="button"><WifiProxyIcon /></button><button className="account-action-icon delete" onClick={() => onDelete(item.id)} title="删除" type="button"><DeleteTaskIcon /></button></div></div><div className="proxy-subscription-meta-row"><span title={item.subscription_url}>{item.subscription_url}</span><small>{item.node_count ? `节点数 ${item.node_count}` : "未解析"}{item.node_summary ? ` · ${item.node_summary}` : ""}{item.last_error ? ` · ${item.last_error}` : item.last_refresh_at ? ` · ${item.last_refresh_at}` : ""}</small></div>{collapsed ? null : <div className="proxy-node-grid">{visibleNodes.map((node, index) => <div className="proxy-node-card" key={`${item.id}-${index}-${node.name}`}><div className="proxy-node-flag">{nodeFlag(node.name)}</div><strong className="proxy-node-name">{node.name}</strong><span className="proxy-node-type">{node.type || "-"}</span>{node.assigned_port ? <span className="proxy-node-port">:{node.assigned_port}</span> : null}{renderNodeLatency(node)}</div>)}</div>}</section>;
      })}
    </div>
  </section>;
}

function ProxiesView({ proxies, proxySubscriptions, selectedProxyIds, onAdd, onBulkDelete, onBulkImport, onBulkTest, onRefresh, onRestartProxyRuntime, onSelectProxies, onStopProxyRuntime, onToggleEnabled, onTest, onDelete, onEdit, onProxySubscriptionAdd, onProxySubscriptionDelete, onProxySubscriptionRefresh, onProxySubscriptionSpeedTest, onProxySubscriptionSpeedTestAll, onProxySubscriptionToggleEnabled }: { proxies: ProxyRow[]; proxySubscriptions: ProxySubscriptionRow[]; selectedProxyIds: Set<number>; onAdd: () => void; onBulkDelete: () => void; onBulkImport: () => void; onBulkTest: () => void; onRefresh: () => void; onRestartProxyRuntime: () => void; onSelectProxies: (proxyIds: Set<number>) => void; onStopProxyRuntime: () => void; onToggleEnabled: (id: number, enabled: boolean) => void; onTest: (id: number) => void; onDelete: (id: number) => void; onEdit: (proxy: ProxyRow) => void; onProxySubscriptionAdd: () => void; onProxySubscriptionDelete: (id: number) => void; onProxySubscriptionRefresh: (id: number) => void; onProxySubscriptionSpeedTest: (id: number) => void; onProxySubscriptionSpeedTestAll: () => void; onProxySubscriptionToggleEnabled: (id: number, enabled: boolean) => void }) {
  const [proxyTab, setProxyTab] = useState<"manual" | "subscription">("subscription");
  const manualProxies = proxies.filter((proxy) => proxy.source_type !== "subscription");
  const columns: TableColumnDefinition<ProxyRow>[] = [
    createTableColumn<ProxyRow>({ columnId: "select", renderHeaderCell: () => "勾选", renderCell: (row) => <input checked={selectedProxyIds.has(row.id)} onChange={(event) => { const next = new Set(selectedProxyIds); if (event.target.checked) next.add(row.id); else next.delete(row.id); onSelectProxies(next); }} type="checkbox" /> }),
    createTableColumn<ProxyRow>({ columnId: "name", renderHeaderCell: () => "名称", renderCell: (row) => row.name }),
    createTableColumn<ProxyRow>({ columnId: "endpoint", renderHeaderCell: () => "链接信息", renderCell: (row) => `${row.proxy_host || "-"}:${row.proxy_port || "-"}${row.username ? " / 账号密码" : ""}` }),
    createTableColumn<ProxyRow>({ columnId: "protocol", renderHeaderCell: () => "类型", renderCell: (row) => row.proxy_type.toUpperCase() }),
    createTableColumn<ProxyRow>({ columnId: "test", renderHeaderCell: () => "测试结果", renderCell: (row) => renderProxyTestResult(row) }),
    createTableColumn<ProxyRow>({ columnId: "testedAt", renderHeaderCell: () => "最后测试时间", renderCell: (row) => row.last_tested_at || "-" }),
    createTableColumn<ProxyRow>({ columnId: "actions", renderHeaderCell: () => "操作", renderCell: (row) => <div className="account-row-actions"><button className={row.enabled ? "account-online-switch on" : "account-online-switch"} disabled={row.source_type === "subscription"} onClick={() => onToggleEnabled(row.id, !row.enabled)} title={row.source_type === "subscription" ? "请在机场订阅中统一启停" : row.enabled ? "停用" : "启用"} type="button"><span /></button><button className="account-action-icon validate" onClick={() => onTest(row.id)} title="测试" type="button"><TestProxyIcon /></button><button className="account-action-icon edit" disabled={row.source_type === "subscription"} onClick={() => onEdit(row)} title={row.source_type === "subscription" ? "订阅同步代理不可编辑" : "编辑"} type="button"><EditTaskIcon /></button><button className="account-action-icon delete" disabled={row.source_type === "subscription"} onClick={() => onDelete(row.id)} title={row.source_type === "subscription" ? "订阅同步代理不可删除" : "删除"} type="button"><DeleteTaskIcon /></button></div> }),
  ];
  return <section className="panel table-panel proxy-panel"><div className="table-toolbar"><div><h2>代理列表</h2></div></div><TabList className="panel-tabs" selectedValue={proxyTab} onTabSelect={(_, data) => setProxyTab(data.value as "manual" | "subscription")}><Tab id="proxy-subscription" value="subscription">机场订阅</Tab><Tab id="proxy-manual" value="manual">手动代理</Tab></TabList>{proxyTab === "manual" ? <><div className="table-toolbar proxy-toolbar"><div className="hero-actions"><Button disabled={selectedProxyIds.size === 0} onClick={onBulkTest}>批量测试</Button><Button disabled={selectedProxyIds.size === 0} onClick={onBulkDelete}>批量删除</Button><Button onClick={onBulkImport}>批量导入</Button><Button onClick={onRefresh}>刷新</Button><Button appearance="primary" onClick={onAdd}>新增代理</Button></div></div><ResponsiveGrid className="proxy-grid-wrap" items={manualProxies} columns={columns} getRowId={(row) => row.id} emptyText="暂无手动代理，点击“新增代理”创建第一条。" /></> : <SubscriptionProxyPanel items={proxySubscriptions} onAdd={onProxySubscriptionAdd} onDelete={onProxySubscriptionDelete} onRefresh={onProxySubscriptionRefresh} onRestartRuntime={onRestartProxyRuntime} onSpeedTest={onProxySubscriptionSpeedTest} onSpeedTestAll={onProxySubscriptionSpeedTestAll} onStopRuntime={onStopProxyRuntime} onToggleEnabled={onProxySubscriptionToggleEnabled} />}</section>;
}

function LogsView({ logs, onClear, onRefresh }: { logs: LogRow[]; onClear: () => void; onRefresh: () => void }) {
  const [levelFilter, setLevelFilter] = useState("all");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [eventTypeFilter, setEventTypeFilter] = useState("all");
  const [keywordFilter, setKeywordFilter] = useState("");
  const [expandedLogId, setExpandedLogId] = useState<number | null>(null);
  const levels = Array.from(new Set(logs.map((row) => row.level.toLowerCase()).filter(Boolean))).sort();
  const eventTypes = Array.from(new Set(logs.map((row) => row.event_type).filter(Boolean))).sort();
  const categoryOptions = [
    { value: "all", label: "全部大类" },
    { value: "monitor", label: "群组信息监控" },
    { value: "group_message", label: "群发任务" },
    { value: "bulk_invite", label: "批量邀请建群" },
    { value: "nurture", label: "账号养号" },
    { value: "active_user_collect", label: "活跃用户采集" },
    { value: "verification", label: "群验证" },
    { value: "account", label: "账号操作" },
    { value: "conversation", label: "私聊/会话" },
    { value: "proxy", label: "代理/机场" },
    { value: "resource", label: "资源库/群组资源" },
    { value: "task", label: "任务管理" },
    { value: "risk", label: "风控/运行准备" },
    { value: "other", label: "系统/其它" },
  ];
  const matchesCategory = (eventType: string, category: string) => {
    if (category === "all") return true;
    const matchers: Record<string, (value: string) => boolean> = {
      monitor: (value) => value.startsWith("task_worker_") || value.startsWith("task_group_") || value.startsWith("task_listener_") || value.startsWith("keyword_") || value.startsWith("forward_") || value.startsWith("catch_up_") || value.startsWith("pending_first_reply_"),
      group_message: (value) => value.startsWith("group_message_"),
      bulk_invite: (value) => value.startsWith("bulk_invite_"),
      nurture: (value) => value.startsWith("nurture_"),
      active_user_collect: (value) => value.startsWith("active_user_collect_"),
      verification: (value) => value.startsWith("group_verification_") || value.startsWith("verification_"),
      account: (value) => value.startsWith("account_") || value.startsWith("accounts_") || value === "session_import",
      conversation: (value) => value.startsWith("dm_") || value.startsWith("conversation_"),
      proxy: (value) => value.startsWith("proxy_") || value.startsWith("task_proxy_warmup_"),
      resource: (value) => value.startsWith("tg_resource_") || value.startsWith("resource_"),
      task: (value) => value === "task_saved" || value === "task_deleted" || value === "task_status_changed",
      risk: (value) => value === "task_account_risk_blocked" || value.startsWith("task_runtime_prepare_") || value.startsWith("task_auto_stopped_") || value.startsWith("risk_"),
    };
    if (category === "other") return !Object.keys(matchers).some((key) => matchers[key](eventType));
    return matchers[category]?.(eventType) || false;
  };
  const visibleLogs = logs.filter((row) => {
    if (levelFilter !== "all" && row.level.toLowerCase() !== levelFilter) return false;
    if (!matchesCategory(row.event_type, categoryFilter)) return false;
    if (eventTypeFilter !== "all" && row.event_type !== eventTypeFilter) return false;
    const keyword = keywordFilter.trim().toLowerCase();
    if (keyword) {
      const label = EVENT_LABELS[row.event_type] || "";
      const haystack = `${row.event_type} ${label} ${row.message || ""} ${row.details || ""}`.toLowerCase();
      if (!haystack.includes(keyword)) return false;
    }
    return true;
  });
  
  // 验证相关事件的中文标签映射
  const EVENT_LABELS: Record<string, string> = {
    verification_not_detected: "🔓 未检测到验证",
    verification_detected: "🔐 检测到验证",
    verification_channel_follow_success: "✅ 频道关注验证成功",
    verification_channel_follow_failed: "⚠️ 频道关注验证失败",
    verification_button_quiz_auto: "🤖 AI 自动回答按钮验证",
    verification_text_answer_auto: "🤖 AI 自动回答文字验证",
    verification_needs_manual: "👤 需要人工验证",
    verification_complex: "⚠️ 复杂验证待处理",
    verification_pushed_to_chat: "📬 验证已推送聊天",
    verification_handler_error: "❌ 验证处理异常",
    group_verification_check_started: "开始检测群验证",
    group_verification_not_detected: "未检测到群验证",
    group_verification_detected: "检测到群验证",
    group_verification_auto_failed: "自动处理群验证失败",
    group_verification_manual_created: "群验证已推送人工处理",
    group_verification_manual_completed: "人工群验证已完成",
    // 群发任务相关
    group_message_send_success: "✅ 群发成功",
    group_message_send_permission_blocked: "⏭️ 加群前检测到不可发言",
    group_message_resolve_group_failed: "❌ 准备群失败",
    group_message_join_pending_approval: "⏳ 加群审批中",
    group_message_send_group_forbidden: "⏭️ 群禁止发言已跳过",
    group_message_send_group_paid: "💰 付费群已跳过",
    group_message_send_group_not_found: "❌ 群不存在",
    group_message_send_group_invalid_link: "❌ 群链接错误",
    group_message_account_consecutive_failures: "⚠️ 账号连续失败",
    group_message_task_started: "群发任务已启动",
    group_message_task_finished: "群发任务已完成",
    group_message_task_stopped: "群发任务已停止",
    group_message_record_retry: "群发记录已重试",
    group_message_failed_records_retry: "失败群发记录已重试",
    group_message_verification_blocked: "群发被群验证阻塞",
    bulk_invite_contact_success: "批量邀请成功",
    bulk_invite_contact_skipped: "批量邀请已跳过",
    bulk_invite_contact_failed: "批量邀请失败",
    bulk_invite_contact_floodwait: "批量邀请遇限流",
    bulk_invite_contact_error: "批量邀请异常",
    bulk_invite_contact_preparing: "批量邀请账号准备中",
    bulk_invite_contact_running: "批量邀请账号邀请中",
    bulk_invite_account_states_reset: "批量邀请账号状态已重置",
    nurture_task_initialized: "养号任务已初始化",
    nurture_task_stopped: "养号任务已停止",
    nurture_task_loop_error: "养号运行循环异常",
    nurture_task_fatal_error: "养号任务致命错误",
    active_user_collect_started: "活跃用户采集已启动",
    active_user_collect_stopped: "活跃用户采集已停止",
    active_user_collect_group_done: "群活跃用户采集完成",
    active_user_collect_group_error: "群活跃用户采集异常",
    active_user_collect_error: "活跃用户采集任务异常",
    task_saved: "任务已保存",
    task_deleted: "任务已删除",
    task_status_changed: "任务状态已变更",
    account_frozen_detected: "🥶 账号被冻结",
  };
  
  const renderEventCell = (row: LogRow) => {
    const label = EVENT_LABELS[row.event_type];
    if (label) {
      return <span title={row.event_type}>{label}</span>;
    }
    return row.event_type;
  };
  
  const columns: TableColumnDefinition<LogRow>[] = [
    createTableColumn<LogRow>({ columnId: "time", renderHeaderCell: () => "时间", renderCell: (row) => <span style={{ fontWeight: 400 }}>{row.created_at}</span> }),
    createTableColumn<LogRow>({ columnId: "level", renderHeaderCell: () => "级别", renderCell: (row) => row.level.toUpperCase() }),
    createTableColumn<LogRow>({ columnId: "event", renderHeaderCell: () => "事件", renderCell: renderEventCell }),
    createTableColumn<LogRow>({ columnId: "message", renderHeaderCell: () => "执行详情", renderCell: (row) => { const text = row.message || row.details || "-"; return <span className="log-message-cell" title={text}>{text}</span>; } }),
  ];
  return <section className="panel table-panel"><div className="table-toolbar"><div><h2>系统运行日志</h2></div><div className="hero-actions"><select className="log-level-filter" value={categoryFilter} onChange={(event) => { setCategoryFilter(event.target.value); setEventTypeFilter("all"); }}><option value="all">全部大类</option>{categoryOptions.filter((option) => option.value !== "all").map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select><select className="log-level-filter" value={eventTypeFilter} onChange={(event) => setEventTypeFilter(event.target.value)}><option value="all">全部具体事件</option>{eventTypes.filter((eventType) => matchesCategory(eventType, categoryFilter)).map((eventType) => <option key={eventType} value={eventType}>{EVENT_LABELS[eventType] || eventType}</option>)}</select><select className="log-level-filter" value={levelFilter} onChange={(event) => setLevelFilter(event.target.value)}><option value="all">全部级别</option>{levels.map((level) => <option key={level} value={level}>{level.toUpperCase()}</option>)}</select><input className="log-level-filter" placeholder="搜索事件/详情/details" value={keywordFilter} onChange={(event) => setKeywordFilter(event.target.value)} /><Button onClick={() => { setCategoryFilter("all"); setEventTypeFilter("all"); setLevelFilter("all"); setKeywordFilter(""); }}>重置筛选</Button><Button onClick={onClear}>清空日志</Button><Button onClick={onRefresh}>刷新</Button></div></div><ResponsiveGrid className="logs-grid-wrap" items={visibleLogs} columns={columns} getRowId={(row) => row.id} getRowClassName={(row) => row.id === expandedLogId ? "log-row-expanded" : ""} onRowDoubleClick={(_, row) => setExpandedLogId((current) => current === row.id ? null : row.id)} emptyText="暂无系统运行日志。" /></section>;
}

function RiskView({ templates, onAdd, onCopy, onDelete, onEdit }: { templates: RiskRow[]; onAdd: () => void; onCopy: (key: string) => void; onDelete: (key: string) => void; onEdit: (item: RiskRow) => void }) {
  return <section className="panel risk-template-panel"><div className="table-toolbar"><div><h2>规则模板</h2><p>可新增、编辑、复制、删除模板；分组在账号管理里绑定。</p></div><Button appearance="primary" onClick={onAdd}>新增模板</Button></div><div className="risk-notice"><strong>当前风控模型：账号管理分组绑定规则</strong><span>在账号管理里创建账号池并选择风控规则；这里负责维护规则模板和全局底线。</span></div><div className="policy-list">{templates.map((item) => <RiskTemplateCard item={item} key={item.key} onCopy={onCopy} onDelete={onDelete} onEdit={onEdit} />)}</div></section>;
}

function RiskTemplateCard({ item, onCopy, onDelete, onEdit }: { item: RiskRow; onCopy: (key: string) => void; onDelete: (key: string) => void; onEdit: (item: RiskRow) => void }) {
  return <div className="policy-card"><i style={{ background: item.color }} /><div><strong>{item.name}</strong><span>{"私聊 " + item.hour + "/小时 · " + item.day + "/日 · 间隔 " + (item.dm_interval_seconds || 0) + " 秒"}</span><span>{"加群 " + item.join_day + "/日 · 群发言 " + item.gmsg_hour + "/小时 · " + item.gmsg_day + "/日 · 跨群间隔 " + (item.cross_group_message_interval_seconds || 0) + " 秒"}</span>{Boolean(item.passive_reply_unlimited) && <span>被动回复不受限制</span>}<small>{item.note || "无备注"}</small></div><em>绑定 0 组</em><div className="row-actions"><Button size="small" onClick={() => onEdit(item)}>编辑</Button><Button size="small" onClick={() => onCopy(item.key)}>复制</Button><Button size="small" onClick={() => onDelete(item.key)}>删除</Button></div></div>;
}

function RiskTemplateTable({ items, onCopy, onDelete, onEdit }: { items: RiskRow[]; onCopy: (key: string) => void; onDelete: (key: string) => void; onEdit: (item: RiskRow) => void }) {
  return <div className="customers-table risk-template-table"><div className="customers-table-header risk-template-table-row"><span>模板名称</span><span>私聊限制</span><span>加群限制</span><span>群发言</span><span>跨群间隔</span><span>被动回复</span><span>备注</span><span>操作</span></div><div className="customers-table-body">{items.length === 0 && <div className="customers-table-empty">还没有风控模板</div>}{items.map((item) => <div className="customers-table-row risk-template-table-row" key={item.key}><span className="risk-template-name-cell"><i style={{ background: item.color }} /><strong>{item.name}</strong></span><span className="customers-cell-ellipsis">{item.hour}/时 · {item.day}/日 · 间隔{item.dm_interval_seconds || 0}秒</span><span>{item.join_day}/日</span><span>{item.gmsg_hour}/时 · {item.gmsg_day}/日</span><span>{item.cross_group_message_interval_seconds || 0}秒</span><span>{Boolean(item.passive_reply_unlimited) ? "不受限" : "受限"}</span><span className="customers-cell-ellipsis">{item.note || "-"}</span><span className="customers-cell-actions"><button className="account-action-icon edit" onClick={() => onEdit(item)} title="编辑" type="button"><EditTaskIcon /></button><button className="account-action-icon copy" onClick={() => onCopy(item.key)} title="复制" type="button"><CopyTaskIcon /></button><button className="account-action-icon delete" onClick={() => onDelete(item.key)} title="删除" type="button"><DeleteTaskIcon /></button></span></div>)}</div></div>;
}

function KnowledgeView({ items, onAdd, onCopy, onDelete, onEdit, onSetDefault }: { items: KnowledgeBase[]; onAdd: () => void; onCopy: (id: number) => void; onDelete: (id: number) => void; onEdit: (item: KnowledgeBase) => void; onSetDefault: (id: number) => void }) {
  return <section className="panel knowledge-panel"><div className="table-toolbar"><div><h2>知识库</h2><p>集中维护 AI 续聊产品资料、营销话术和禁答规则，后续任务可复用。</p></div><div className="hero-actions"><Button appearance="primary" onClick={onAdd}>新建知识库</Button></div></div><div className="customers-table knowledge-table"><div className="customers-table-header knowledge-table-row"><span>知识库名称</span><span>内容摘要</span><span>默认</span><span>更新时间</span><span>操作</span></div><div className="customers-table-body">{items.length === 0 && <div className="customers-table-empty">还没有知识库，点击新建知识库创建第一条。</div>}{items.map((item) => <div className="customers-table-row knowledge-table-row" key={item.id}><span className="knowledge-name-cell"><strong>{item.name}</strong></span><span className="customers-cell-ellipsis" title={item.content}>{item.content ? item.content.slice(0, 120) : "-"}</span><span>{Boolean(item.is_default) ? <span className="customers-tag">默认</span> : "-"}</span><span className="customers-cell-ellipsis">{item.updated_at || "-"}</span><span className="customers-cell-actions"><button className="account-action-icon edit" onClick={() => onEdit(item)} title="编辑" type="button"><EditTaskIcon /></button><button className="account-action-icon copy" onClick={() => onCopy(item.id)} title="复制" type="button"><CopyTaskIcon /></button>{!Boolean(item.is_default) && <button className="account-action-icon default" onClick={() => onSetDefault(item.id)} title="设为默认" type="button">默</button>}<button className="account-action-icon delete" onClick={() => onDelete(item.id)} title="删除" type="button"><DeleteTaskIcon /></button></span></div>)}</div></div></section>;
}

function KnowledgeBaseDialogs({ deleteOpen, draft, editing, onChange, onCloseDelete, onCloseEditor, onConfirmDelete, onSave, open }: { deleteOpen: boolean; draft: KnowledgeBaseDraft; editing: boolean; onChange: (draft: KnowledgeBaseDraft) => void; onCloseDelete: () => void; onCloseEditor: () => void; onConfirmDelete: () => void; onSave: () => void; open: boolean }) {
  return <><Dialog open={open} modalType="modal"><DialogSurface className="knowledge-dialog"><DialogBody><DialogTitle>{editing ? "编辑知识库" : "新建知识库"}</DialogTitle><DialogContent><div className="dialog-form knowledge-dialog-form"><Label>知识库名称</Label><Input value={draft.name} onChange={(_, data) => onChange({ ...draft, name: data.value })} /><Label>知识库内容</Label><textarea className="monitor-task-flat-textarea knowledge-content-textarea" placeholder="填写产品介绍、价格规则、联系方式、禁答规则、转人工条件等内容。" value={draft.content} onChange={(event) => onChange({ ...draft, content: event.target.value })} /><label className="check-row"><input checked={draft.is_default} onChange={(event) => onChange({ ...draft, is_default: event.target.checked })} type="checkbox" /> <span>设为默认知识库</span></label></div></DialogContent><DialogActions><Button onClick={onCloseEditor}>取消</Button><Button appearance="primary" onClick={onSave}>保存</Button></DialogActions></DialogBody></DialogSurface></Dialog><Dialog open={deleteOpen}><DialogSurface><DialogBody><DialogTitle>删除知识库</DialogTitle><DialogContent>确认删除这个知识库吗？已配置任务后续可能无法引用该知识库。</DialogContent><DialogActions><Button onClick={onCloseDelete}>取消</Button><Button appearance="primary" onClick={onConfirmDelete}>删除</Button></DialogActions></DialogBody></DialogSurface></Dialog></>;
}

function ResponsiveGrid<T>({ className = "", items, columns, getRowId, getRowClassName, onRowContextMenu, onRowDoubleClick, emptyText = "暂无数据。" }: { className?: string; items: T[]; columns: TableColumnDefinition<T>[]; getRowId: (item: T) => string | number; getRowClassName?: (item: T) => string; onRowContextMenu?: (event: React.MouseEvent, item: T) => void; onRowDoubleClick?: (event: React.MouseEvent, item: T) => void; emptyText?: string }) {
  return <div className={`account-grid-wrap copyable-grid ${className}`.trim()}>{items.length === 0 ? <div className="empty-state">{emptyText}</div> : <DataGrid items={items} columns={columns} sortable getRowId={getRowId} focusMode="composite"><DataGridHeader><DataGridRow>{({ renderHeaderCell }) => <DataGridHeaderCell>{renderHeaderCell()}</DataGridHeaderCell>}</DataGridRow></DataGridHeader><DataGridBody<T>>{({ item, rowId }) => <DataGridRow<T> className={getRowClassName?.(item) || undefined} key={rowId} onContextMenu={(event: React.MouseEvent) => { if (!onRowContextMenu) return; event.preventDefault(); onRowContextMenu(event, item); }} onDoubleClick={(event: React.MouseEvent) => onRowDoubleClick?.(event, item)}>{({ renderCell }) => <DataGridCell>{renderCell(item)}</DataGridCell>}</DataGridRow>}</DataGridBody></DataGrid>}</div>;
}

