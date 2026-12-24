import {
  type ChangeEvent,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent,
  useEffect,
  useRef,
  useState,
} from "react";
import { pinyin } from "pinyin-pro";
import {
  Button,
  Checkbox,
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
  Textarea,
  createTableColumn,
  webLightTheme,
} from "@fluentui/react-components";
import { SaveRegular } from "@fluentui/react-icons";
import packageJson from "../package.json";
import { localRecordTime } from "./asset-record-followup";
import starCoreLogo from "./assets/star-core-logo.svg";
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { open } from "@tauri-apps/plugin-shell";
import {
  ActiveUserCollectTaskDialog,
  type ActiveUserCollectTaskPayload,
} from "./active-user-collect-task-dialog";
import {
  GroupMessageTaskDialog,
  localizeGroupMessageLogMessage,
  type GroupMessageRecord,
  type GroupMessageTaskPayload,
} from "./group-message-task-dialog";
import {
  BulkInviteTaskDialog,
  type BulkInviteTaskPayload,
} from "./bulk-invite-task-dialog";
import {
  BulkJoinGroupsTaskDialog,
  type BulkJoinGroupsTaskPayload,
} from "./bulk-join-groups-task-dialog";
import {
  AssetGroupMessageTaskDialog,
  type AssetGroupMessageTaskPayload,
} from "./asset-group-message-task-dialog";
import {
  AccountNurtureTaskDialog,
  type AccountNurtureTaskPayload,
} from "./account-nurture-task-dialog";
import {
  GroupEngagementTaskDialog,
  type AccountAiPersona,
  type GroupEngagementTaskPayload,
} from "./group-engagement-task-dialog";
import { TaskDialogShell } from "./task-dialog-shell";
import { TgResourcesView } from "./tg-resources-view";
import { CustomersView } from "./customers-view";
import { LicensePanel, type LicenseState } from "./license-view";
import { type AppLanguage, useI18n } from "./i18n";
import { FixedReplyControl, type UnifiedReplyStatus } from "./fixed-reply";
import { PromptTemplatesPanel } from "./prompt-templates-panel";
import {
  EMPTY_AI_PERSONA,
  EMPTY_TELEGRAM_PROFILE,
  PersonaEditor,
  type TelegramProfileDraft,
} from "./persona-editor";
import { AVATAR_UPLOAD_SIZE, fileToDataUrl, processAvatarFile } from "./profile-avatar";

type Health = { ok: boolean; app: string; version: string; time: string };
type Summary = {
  mode: string;
  data_dir: string;
  online_account_count?: number;
  license?: LicenseState | null;
  modules: Array<{ name: string; status: string }>;
};
type AccountRisk = {
  level: "restricted" | "review";
  code: string;
  reason: string;
  detected_at: string;
  task_id: number;
  record_id: number;
  version: number;
};
type Account = {
  account_risk?: AccountRisk | null;
  id: number;
  group_id: number | null;
  api_profile_id: number | null;
  api_source?: string;
  proxy_id: number | null;
  proxy_timeout_seconds?: number | null;
  phone: string;
  display_name: string;
  group_name: string;
  status: string;
  message_notifications_enabled?: boolean;
  joined_group_count?: number;
  joined_group_count_synced_at?: string;
  joined_group_count_error?: string;
  session_path: string;
  created_at: string;
  updated_at: string;
  api_profile_name?: string;
  proxy_name?: string;
  group_proxy_name?: string;
};
type AccountLoginDevice = {
  current: boolean;
  device_model: string;
  platform: string;
  system_version: string;
  app_name: string;
  app_version: string;
  api_id: number;
  ip: string;
  country: string;
  region: string;
  date_created: string;
  date_active: string;
};
type AccountProfile = {
  full_name: string;
  username: string;
  bio: string;
  avatar_url: string;
};
type AccountProfileDraft = AccountProfile & {
  avatarFile: File | null;
  avatarPreviewUrl: string;
  avatarDataUrl: string;
};
const ACCOUNT_STATUS_OPTIONS = [
  { value: "online", labelKey: "accounts.statusOnline" },
  { value: "offline", labelKey: "accounts.statusOffline" },
  { value: "validating", labelKey: "accounts.statusValidating" },
  { value: "connecting", labelKey: "accounts.statusConnecting" },
  { value: "disconnecting", labelKey: "accounts.statusDisconnecting" },
  { value: "session_ok", labelKey: "accounts.statusNormal" },
  { value: "session_limited", labelKey: "accounts.statusLimited" },
  { value: "session_revoked", labelKey: "accounts.statusRevoked" },
  { value: "frozen", labelKey: "accounts.statusFrozen" },
  { value: "unauthorized", labelKey: "accounts.statusUnauthorized" },
  { value: "session_unauthorized", labelKey: "accounts.statusUnauthorized" },
  { value: "missing_api_config", labelKey: "accounts.statusMissingApiConfig" },
  { value: "missing_api", labelKey: "accounts.statusMissingApi" },
  { value: "missing_session", labelKey: "accounts.statusMissingSession" },
  { value: "session_not_found", labelKey: "accounts.statusSessionNotFound" },
  { value: "invalid_session", labelKey: "accounts.statusInvalidSession" },
  { value: "ready_for_login", labelKey: "accounts.statusReadyLogin" },
  { value: "login_check_failed", labelKey: "accounts.statusLoginFailed" },
  { value: "connect_failed", labelKey: "accounts.statusConnectFailed" },
  { value: "exception", labelKey: "accounts.statusException" },
  { value: "quarantined", labelKey: "accounts.statusQuarantined" },
  { value: "error", labelKey: "accounts.statusException" },
] as const;
const ACCOUNT_STATUS_FILTER_OPTIONS = [
  { value: "risk_any", labelKey: "accounts.riskAny" },
  { value: "risk_restricted", labelKey: "accounts.riskRestricted" },
  { value: "risk_review", labelKey: "accounts.riskReview" },
  ...ACCOUNT_STATUS_OPTIONS,
  { value: "missing_proxy_config", labelKey: "accounts.unconfigured" },
] as const;
type LocalImageItem = { name: string; path: string; data_url: string };
const EMPTY_BULK_PROFILE_FIELDS = { avatar: false, username: false, bio: false };
type BulkProgress = {
  running: boolean;
  total: number;
  done: number;
  success: number;
  failed: number;
  current: string;
  message: string;
  errors: string[];
};
type BulkUsernameRule =
  | "random_prefix_sequence"
  | "random_prefix_phone"
  | "name_phone"
  | "random_prefix_digits";
type AccountGroup = {
  id: number;
  name: string;
  description: string;
  api_profile_id: number | null;
  default_proxy_id?: number | null;
  risk_policy: string;
  account_count: number;
  api_profile_name?: string;
  proxy_name?: string;
};
type GroupDraft = {
  name: string;
  description: string;
  api_profile_id: string;
  default_proxy_source: "inherit" | "manual" | "subscription";
  default_proxy_id: string;
  risk_policy: string;
};
type AccountsResponse = { items: Account[]; total: number };
type LegacyImportResponse = {
  ok: boolean;
  imported: number;
  updated: number;
  skipped: number;
  message: string;
};
type SessionHardeningSummary = {
  ok: boolean;
  updated: number;
  failed: number;
  terminated: number;
  message?: string;
};
type PageKey =
  | "tasks"
  | "customers"
  | "accounts"
  | "groups"
  | "proxies"
  | "knowledge"
  | "logs"
  | "settings";
type ProxyRow = {
  id: number;
  name: string;
  proxy_type: string;
  proxy_host: string;
  proxy_port: number;
  username: string;
  password: string;
  secret: string;
  enabled: number;
  account_usage_count: number;
  group_usage_count: number;
  is_valid: number;
  last_test_result: string;
  last_tested_at: string;
  source_type?: string;
  source_subscription_id?: number | null;
  source_node_key?: string;
  updated_at: string;
};
type ProxySubscriptionNodePreview = {
  name: string;
  type: string;
  server: string;
  port: number;
  latency_ms?: number | null;
  test_status?: string;
  assigned_port?: number | null;
  node_key?: string;
  _node_index?: number | null;
};
type ProxySubscriptionRow = {
  id: number;
  name: string;
  subscription_url: string;
  enabled: number | boolean;
  listen_start_port: number;
  port_count: number;
  nodes_per_group: number;
  strategy: string;
  region_filter: string;
  node_count: number;
  node_summary: string;
  nodes: ProxySubscriptionNodePreview[];
  preview_nodes: ProxySubscriptionNodePreview[];
  last_refresh_at: string;
  last_error: string;
  created_at: string;
  updated_at: string;
};
type ProxyRuntimeStatus = {
  ok: boolean;
  running: boolean;
  pid: number | null;
  message: string;
  enabled_node_count: number;
  supported_node_count: number;
  listen_ports: number[];
  config_path: string;
  binary_path: string;
  missing_binary: boolean;
  last_error: string;
  updated_at: string;
};
type LogRow = {
  id: number;
  created_at: string;
  level: string;
  event_type: string;
  message: string;
  details: string;
};
type RiskRow = {
  key: string;
  name: string;
  hour: number;
  day: number;
  dm_interval_seconds: number;
  join_day: number;
  gmsg_hour: number;
  gmsg_day: number;
  cross_group_message_interval_seconds: number;
  passive_reply_unlimited: boolean | number;
  note: string;
  color: string;
};
type KnowledgeBase = {
  id: number;
  name: string;
  content: string;
  is_default: boolean | number;
  created_at: string;
  updated_at: string;
};
type Settings = {
  session_dir: string;
  tdata_dir: string;
  log_dir: string;
  socks5_port_start: number;
  socks5_port_end: number;
  debug_mode: boolean;
  ai_mode: string;
  ai_provider: string;
  ai_api_key: string;
  ai_model_name: string;
  ai_base_url: string;
};
type ProxyDraft = {
  name: string;
  proxy_type: "socks5" | "mtproto";
  proxy_host: string;
  proxy_port: string;
  username: string;
  password: string;
  secret: string;
};
type ProxySubscriptionDraft = { name: string; subscription_url: string };
type AccountDraft = {
  phone: string;
  display_name: string;
  group_id: string;
  api_profile_id: string;
  proxy_source: "inherit" | "manual" | "subscription";
  proxy_id: string;
  session_path: string;
};
type LoginAccountDraft = AccountDraft & {
  code: string;
  password: string;
  login_id: string;
  authorized: boolean;
  password_required: boolean;
  resend_cooldown_seconds: number;
  loading: boolean;
  message: string;
};
type RiskDraft = {
  name: string;
  hour: string;
  day: string;
  dm_interval_seconds: string;
  join_day: string;
  gmsg_hour: string;
  gmsg_day: string;
  cross_group_message_interval_seconds: string;
  passive_reply_unlimited: boolean;
  note: string;
  color: string;
};
type KnowledgeBaseDraft = {
  name: string;
  content: string;
  is_default: boolean;
};
type ApiProfile = {
  id: number;
  name: string;
  api_id: string;
  api_hash: string;
  device_model: string;
  system_version: string;
  app_version: string;
  lang_code: string;
  system_lang_code: string;
  lang_pack: string;
  description: string;
  is_default: boolean | number;
};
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
  asset_group_message_config?: Record<string, unknown>;
  period_success_count?: number;
  group_engagement_config?: Record<string, unknown>;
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
  partial_count?: number;
  target_group_count?: number;
  completed_group_count?: number;
  blocked_group_count?: number;
  cooling_group_count?: number;
  joined_account_count?: number;
  target_account_count?: number;
  target_accounts_per_group?: number;
  targets?: Array<Record<string, unknown>>;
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
  engagement_pending_review_count?: number;
  engagement_sent_count?: number;
  engagement_failed_count?: number;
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
type ConversationPanel = { items: TaskConversation[]; unified?: UnifiedReplyStatus };
type TaskConversation = {
  id: number;
  task_id: number;
  task_name: string;
  target_display_name: string;
  target_username?: string;
  target_user_id?: string;
  fixed_reply_enabled?: boolean;
  fixed_reply_active?: boolean;
  status: string;
  reason: string;
  updated_at: string;
  hit_keyword: string;
  source_group_link: string;
  source_group_name?: string;
  reply_mode: string;
  notifications_enabled: boolean;
  account_id?: number | null;
  account_phone?: string;
  account_display_name?: string;
  verification_type?: string;
  group_link?: string;
};
type ForwardRecord = {
  id: number;
  task_id: number;
  task_name: string;
  group_name: string;
  group_link: string;
  keyword: string;
  target_name: string;
  status: string;
  error_message: string;
  updated_at: string;
};
type TaskMessage = {
  id: number;
  conversation_id: number;
  role: string;
  text: string;
  tg_message_id?: string;
  created_at: string;
  verification_buttons?: string;
  verification_media?: string;
};
type VerificationMedia = {
  type?: string;
  mime?: string;
  size?: number;
  data_url?: string;
  skipped?: boolean;
  reason?: string;
};
type ChatImageDraft = {
  name: string;
  mime: string;
  dataUrl: string;
};
type VerificationButton = {
  text?: string;
  type?: string;
  url?: string;
  action_hint?: string;
  data?: string;
  data_encoding?: string;
  bot_username?: string;
  start_payload?: string;
};

function normalizeBotStartUrlForUi(url: string | undefined): boolean {
  const raw = String(url || "").trim();
  if (!raw) return false;
  try {
    const parsed = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(raw) ? raw : `https://${raw.replace(/^\/+/, "")}`);
    const scheme = parsed.protocol.replace(":", "").toLowerCase();
    let username = "";
    if (
      (scheme === "http" || scheme === "https") &&
      ["t.me", "www.t.me", "telegram.me", "www.telegram.me"].includes(parsed.hostname.toLowerCase())
    ) {
      username = parsed.pathname.replace(/^\/+/, "").split("/")[0] || "";
    } else if (scheme === "tg" && parsed.hostname.toLowerCase() === "resolve") {
      username = parsed.searchParams.get("domain") || "";
    }
    return (
      parsed.searchParams.has("start") &&
      /^[A-Za-z0-9_]{5,32}$/.test(username.replace(/^@/, "")) &&
      username.toLowerCase().endsWith("bot")
    );
  } catch {
    return false;
  }
}

function isBotStartVerificationButton(button: VerificationButton): boolean {
  if (button.action_hint === "start_bot_verification") return true;
  if (normalizeBotStartUrlForUi(button.url)) return true;
  const botUsername = String(button.bot_username || "").replace(/^@/, "").trim();
  return /^[A-Za-z0-9_]{5,32}$/.test(botUsername) && botUsername.toLowerCase().endsWith("bot");
}
type AppUpdate = {
  version: string;
  downloadAndInstall: (
    onEvent?: (event: {
      event: string;
      data?: { contentLength?: number; chunkLength?: number };
    }) => void,
  ) => Promise<void>;
};
type UpdateNotice = {
  status: "hidden" | "available" | "downloading" | "installing";
  version?: string;
  progress?: number;
};

const AI_PROVIDER_DEFAULTS: Record<
  string,
  { label: string; baseUrl: string; model: string }
> = {
  openai: {
    label: "OpenAI",
    baseUrl: "https://api.openai.com/v1",
    model: "gpt-4.1-mini",
  },
  deepseek: {
    label: "DeepSeek",
    baseUrl: "https://api.deepseek.com/v1",
    model: "deepseek-chat",
  },
  openrouter: {
    label: "OpenRouter",
    baseUrl: "https://openrouter.ai/api/v1",
    model: "openai/gpt-4.1-mini",
  },
  kimi: {
    label: "Kimi",
    baseUrl: "https://api.moonshot.cn/v1",
    model: "moonshot-v1-8k",
  },
  qwen: {
    label: "通义千问",
    baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    model: "qwen-plus",
  },
  doubao: {
    label: "豆包",
    baseUrl: "https://ark.cn-beijing.volces.com/api/v3",
    model: "doubao-1-5-lite-32k-250115",
  },
  zhipu: {
    label: "智谱 AI",
    baseUrl: "https://open.bigmodel.cn/api/paas/v4",
    model: "glm-4-flash",
  },
  gemini: {
    label: "Gemini",
    baseUrl: "https://generativelanguage.googleapis.com/v1beta",
    model: "gemini-1.5-flash",
  },
};

declare global {
  interface Window {
    __TAURI_INTERNALS__?: unknown;
    pywebview?: {
      api?: {
        minimize?: () => void;
        toggle_maximize?: () => void;
        close?: () => void;
        choose_session?: () => Promise<string | null>;
        choose_directory?: () => Promise<string | null>;
        save_json_file?: (
          filename: string,
          content: string,
        ) => Promise<boolean>;
        save_text_file?: (
          filename: string,
          content: string,
        ) => Promise<boolean>;
      };
    };
  }
}

const API_BASE =
  new URLSearchParams(window.location.search).get("api_base") ||
  "http://127.0.0.1:8765";
const APP_VERSION = packageJson.version;
async function startWindowDrag() {
  if (!window.__TAURI_INTERNALS__) return;
  const { getCurrentWindow } = await import("@tauri-apps/api/window");
  await getCurrentWindow().startDragging();
}

const TITLE_BAR_INTERACTIVE_SELECTOR =
  "button, a, input, textarea, select, [role='button'], [role='tab'], [role='menuitem'], [contenteditable='true'], [data-window-no-drag='true']";

function isInteractiveTitleBarTarget(target: EventTarget | null) {
  const element =
    target instanceof Element
      ? target
      : target instanceof Node
        ? target.parentElement
        : null;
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

const PAGES: Array<{ key: PageKey; labelKey: string }> = [
  { key: "tasks", labelKey: "nav.tasks" },
  { key: "customers", labelKey: "nav.customers" },
  { key: "accounts", labelKey: "nav.accounts" },
  { key: "groups", labelKey: "nav.groups" },
  { key: "proxies", labelKey: "nav.proxies" },
  { key: "knowledge", labelKey: "nav.knowledge" },
  { key: "logs", labelKey: "nav.logs" },
  { key: "settings", labelKey: "nav.settings" },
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
  return value
    .trim()
    .toLowerCase()
    .replace(/^https?:\/\//i, "")
    .replace(/^(?:t\.me|telegram\.me)\//i, "")
    .replace(/^@/, "")
    .replace(/^\//, "")
    .replace(/\/$/, "");
}

function splitTaskKeywords(value: string) {
  return value
    .split(/[\n,，]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function availabilityFromSendPermission(status?: string) {
  if (status === "can_send") return "can_send";
  if (status === "muted") return "muted";
  if (status === "channel") return "read_only";
  return "accessible";
}

function formatGroupPermissionSuffix(
  status?: string,
  slowModeSeconds?: number,
  t?: (key: string, params?: Record<string, string | number>) => string,
) {
  if (!t) return "";
  if (status === "can_send")
    return slowModeSeconds
      ? t("groups.permissionCanSendSlow", { seconds: slowModeSeconds })
      : t("groups.permissionCanSend");
  if (status === "muted") return t("groups.permissionMuted");
  if (status === "read_only") return t("groups.permissionReadOnly");
  return "";
}

function sortTaskAccountIds(availableAccounts: Account[], ids: number[]) {
  const order = new Map(
    availableAccounts.map((account, index) => [account.id, index]),
  );
  return Array.from(new Set(ids))
    .filter((id) => availableAccounts.some((account) => account.id === id))
    .sort(
      (left, right) =>
        (order.get(left) ?? Number.MAX_SAFE_INTEGER) -
        (order.get(right) ?? Number.MAX_SAFE_INTEGER),
    );
}

function rebalanceTaskGroups(
  taskGroups: TaskGroupDraft[],
  accountIds: number[],
  availableAccounts: Account[],
) {
  const sortedAccountIds = sortTaskAccountIds(availableAccounts, accountIds);
  return taskGroups.map((group, index) => ({
    ...group,
    account_ids:
      sortedAccountIds.length > 0
        ? [sortedAccountIds[index % sortedAccountIds.length]]
        : [],
  }));
}

const EMPTY_ACCOUNT_DRAFT: AccountDraft = {
  phone: "",
  display_name: "",
  group_id: "",
  api_profile_id: "",
  proxy_source: "inherit",
  proxy_id: "",
  session_path: "",
};
const EMPTY_ACCOUNT_PROFILE_DRAFT: AccountProfileDraft = {
  full_name: "",
  username: "",
  bio: "",
  avatar_url: "",
  avatarFile: null,
  avatarPreviewUrl: "",
  avatarDataUrl: "",
};
const EMPTY_LOGIN_ACCOUNT_DRAFT: LoginAccountDraft = {
  ...EMPTY_ACCOUNT_DRAFT,
  code: "",
  password: "",
  login_id: "",
  authorized: false,
  password_required: false,
  resend_cooldown_seconds: 0,
  loading: false,
  message: "",
};
const EMPTY_PROXY_DRAFT: ProxyDraft = {
  name: "",
  proxy_type: "socks5",
  proxy_host: "",
  proxy_port: "",
  username: "",
  password: "",
  secret: "",
};
const EMPTY_PROXY_SUBSCRIPTION_DRAFT: ProxySubscriptionDraft = {
  name: "",
  subscription_url: "",
};
const EMPTY_RISK_DRAFT: RiskDraft = {
  name: "",
  hour: "0",
  day: "0",
  dm_interval_seconds: "0",
  join_day: "0",
  gmsg_hour: "0",
  gmsg_day: "0",
  cross_group_message_interval_seconds: "0",
  passive_reply_unlimited: false,
  note: "",
  color: "#0F6CBD",
};
const EMPTY_KNOWLEDGE_BASE_DRAFT: KnowledgeBaseDraft = {
  name: "",
  content: "",
  is_default: false,
};

export function App() {
  type FeedbackState = {
    tone: "success" | "error";
    text: string;
    sticky?: boolean;
  };
  const { language, setLanguage, t } = useI18n();
  const [settingsLanguageDraft, setSettingsLanguageDraft] =
    useState<AppLanguage>(language);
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
  const [deletingAccountId, setDeletingAccountId] = useState<number | null>(
    null,
  );
  const [deletingGroupId, setDeletingGroupId] = useState<number | null>(null);
  const [proxyDialogOpen, setProxyDialogOpen] = useState(false);
  const [proxyBulkDialogOpen, setProxyBulkDialogOpen] = useState(false);
  const [proxyDeleteDialogOpen, setProxyDeleteDialogOpen] = useState(false);
  const [proxySubscriptionDialogOpen, setProxySubscriptionDialogOpen] =
    useState(false);
  const [taskDialogOpen, setTaskDialogOpen] = useState(false);
  const [groupMessageTaskDialogOpen, setGroupMessageTaskDialogOpen] =
    useState(false);
  const [assetGroupMessageTaskDialogOpen, setAssetGroupMessageTaskDialogOpen] =
    useState(false);
  const [groupEngagementTaskDialogOpen, setGroupEngagementTaskDialogOpen] = useState(false);
  const [bulkInviteTaskDialogOpen, setBulkInviteTaskDialogOpen] =
    useState(false);
  const [bulkJoinGroupsTaskDialogOpen, setBulkJoinGroupsTaskDialogOpen] =
    useState(false);
  const [accountNurtureTaskDialogOpen, setAccountNurtureTaskDialogOpen] =
    useState(false);
  const [riskDialogOpen, setRiskDialogOpen] = useState(false);
  const [riskDeleteDialogOpen, setRiskDeleteDialogOpen] = useState(false);
  const [apiDialogOpen, setApiDialogOpen] = useState(false);
  const [apiDeleteDialogOpen, setApiDeleteDialogOpen] = useState(false);
  const [knowledgeDialogOpen, setKnowledgeDialogOpen] = useState(false);
  const [knowledgeDeleteDialogOpen, setKnowledgeDeleteDialogOpen] =
    useState(false);
  const [editingProxyId, setEditingProxyId] = useState<number | null>(null);
  const [editingProxySubscriptionId, setEditingProxySubscriptionId] = useState<
    number | null
  >(null);
  const [editingTaskId, setEditingTaskId] = useState<number | null>(null);
  const [editingRiskKey, setEditingRiskKey] = useState<string | null>(null);
  const [editingApiProfileId, setEditingApiProfileId] = useState<number | null>(
    null,
  );
  const [editingKnowledgeBaseId, setEditingKnowledgeBaseId] = useState<
    number | null
  >(null);
  const [deletingProxyId, setDeletingProxyId] = useState<number | null>(null);
  const [deletingProxySubscriptionId, setDeletingProxySubscriptionId] =
    useState<number | null>(null);
  const [deletingRiskKey, setDeletingRiskKey] = useState<string | null>(null);
  const [deletingApiProfileId, setDeletingApiProfileId] = useState<
    number | null
  >(null);
  const [deletingKnowledgeBaseId, setDeletingKnowledgeBaseId] = useState<
    number | null
  >(null);
  const [groupDraft, setGroupDraft] = useState<GroupDraft>({
    name: "",
    description: "",
    api_profile_id: "",
    default_proxy_source: "inherit",
    default_proxy_id: "",
    risk_policy: "trusted",
  });
  const [accountDraft, setAccountDraft] =
    useState<AccountDraft>(EMPTY_ACCOUNT_DRAFT);
  const [loginAccountDraft, setLoginAccountDraft] = useState<LoginAccountDraft>(
    EMPTY_LOGIN_ACCOUNT_DRAFT,
  );

  useEffect(() => {
    if (!loginAccountDialogOpen || loginAccountDraft.resend_cooldown_seconds <= 0)
      return;
    const timer = window.setInterval(() => {
      setLoginAccountDraft((current) => ({
        ...current,
        resend_cooldown_seconds: Math.max(
          0,
          current.resend_cooldown_seconds - 1,
        ),
      }));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [loginAccountDialogOpen, loginAccountDraft.resend_cooldown_seconds]);

  const [proxyDraft, setProxyDraft] = useState<ProxyDraft>(EMPTY_PROXY_DRAFT);
  const [proxySubscriptionDraft, setProxySubscriptionDraft] =
    useState<ProxySubscriptionDraft>(EMPTY_PROXY_SUBSCRIPTION_DRAFT);
  const [proxyBulkText, setProxyBulkText] = useState("");
  const [riskDraft, setRiskDraft] = useState<RiskDraft>(EMPTY_RISK_DRAFT);
  const [knowledgeDraft, setKnowledgeDraft] = useState<KnowledgeBaseDraft>(
    EMPTY_KNOWLEDGE_BASE_DRAFT,
  );
  const [apiDraft, setApiDraft] = useState<ApiProfileDraft>({
    name: "",
    api_id: "",
    api_hash: "",
    device_model: "",
    system_version: "",
    app_version: "",
    lang_code: "",
    system_lang_code: "",
    lang_pack: "",
    description: "",
    is_default: false,
  });
  const [accountTotal, setAccountTotal] = useState(0);
  const [selectedAccountIds, setSelectedAccountIds] = useState<Set<number>>(
    new Set(),
  );
  const [selectedProxyIds, setSelectedProxyIds] = useState<Set<number>>(
    new Set(),
  );
  const [accountsLoading, setAccountsLoading] = useState(false);
  const [accountsImporting, setAccountsImporting] = useState(false);
  const [accountsError, setAccountsError] = useState("");
  const [accountsMessage, setAccountsMessage] = useState("");
  const [proxies, setProxies] = useState<ProxyRow[]>([]);
  const [proxySubscriptions, setProxySubscriptions] = useState<
    ProxySubscriptionRow[]
  >([]);
  const [proxyRuntimeStatus, setProxyRuntimeStatus] =
    useState<ProxyRuntimeStatus | null>(null);
  const [tasks, setTasks] = useState<TaskRow[]>([]);
  const [conversationPanel, setConversationPanel] = useState<ConversationPanel>({ items: [] });
  const taskConversations = conversationPanel.items;
  const [forwardRecords, setForwardRecords] = useState<ForwardRecord[]>([]);
  const [tgResources, setTgResources] = useState<
    Array<{
      id: number;
      link: string;
      display_link: string;
      title: string;
      kind: string;
    }>
  >([]);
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
  const [activeUserCollectTaskDialogOpen, setActiveUserCollectTaskDialogOpen] =
    useState(false);
  const [activeUserCollectTaskSaving, setActiveUserCollectTaskSaving] =
    useState(false);
  const [activeUserCollectTaskStarting, setActiveUserCollectTaskStarting] =
    useState(false);
  const [
    activeUserCollectTaskStatusChanging,
    setActiveUserCollectTaskStatusChanging,
  ] = useState(false);
  const [editingActiveUserCollectTask, setEditingActiveUserCollectTask] =
    useState<TaskRow | null>(null);
  const [groupMessageTaskSaving, setGroupMessageTaskSaving] = useState(false);
  const [groupMessageTaskStarting, setGroupMessageTaskStarting] =
    useState(false);
  const [groupMessageTaskStatusChanging, setGroupMessageTaskStatusChanging] =
    useState(false);
  const [editingGroupMessageTask, setEditingGroupMessageTask] =
    useState<TaskRow | null>(null);
  const [assetGroupMessageTaskSaving, setAssetGroupMessageTaskSaving] = useState(false);
  const [assetGroupMessageTaskStarting, setAssetGroupMessageTaskStarting] = useState(false);
  const [assetGroupMessageTaskRestarting, setAssetGroupMessageTaskRestarting] = useState(false);
  const [assetGroupMessageTaskStatusChanging, setAssetGroupMessageTaskStatusChanging] = useState(false);
  const [editingAssetGroupMessageTask, setEditingAssetGroupMessageTask] = useState<TaskRow | null>(null);
  const [groupEngagementTaskSaving, setGroupEngagementTaskSaving] = useState(false);
  const [groupEngagementTaskStarting, setGroupEngagementTaskStarting] = useState(false);
  const [groupEngagementTaskStatusChanging, setGroupEngagementTaskStatusChanging] = useState(false);
  const [editingGroupEngagementTask, setEditingGroupEngagementTask] = useState<TaskRow | null>(null);
  const [groupMessageRecords, setGroupMessageRecords] = useState<
    GroupMessageRecord[]
  >([]);
  const [assetGroupMessageRecords, setAssetGroupMessageRecords] = useState<
    GroupMessageRecord[]
  >([]);
  const assetSync = useRef<{
    id: number;
    pending?: Promise<void>;
    controller?: AbortController;
    refreshAgain: boolean;
  } | null>(null);
  const [assetGroupMessageActiveTab, setAssetGroupMessageActiveTab] = useState<"config" | "records" | "results">("config");
  const [assetSeed, setAssetSeed] = useState<Partial<AssetGroupMessageTaskPayload> | null>(null);
  const [bulkInviteTaskSaving, setBulkInviteTaskSaving] = useState(false);
  const [bulkInviteTaskStarting, setBulkInviteTaskStarting] = useState(false);
  const [bulkInviteTaskStatusChanging, setBulkInviteTaskStatusChanging] =
    useState(false);
  const [editingBulkInviteTask, setEditingBulkInviteTask] =
    useState<TaskRow | null>(null);
  const [bulkJoinGroupsTaskSaving, setBulkJoinGroupsTaskSaving] = useState(false);
  const [bulkJoinGroupsTaskStarting, setBulkJoinGroupsTaskStarting] = useState(false);
  const [bulkJoinGroupsTaskStatusChanging, setBulkJoinGroupsTaskStatusChanging] = useState(false);
  const [bulkJoinGroupsTaskResetting, setBulkJoinGroupsTaskResetting] = useState(false);
  const [editingBulkJoinGroupsTask, setEditingBulkJoinGroupsTask] = useState<TaskRow | null>(null);
  const [bulkInviteWarmupDialog, setBulkInviteWarmupDialog] =
    useState<BulkInviteWarmupDialogState>({
      open: false,
      mode: "warmup",
      taskName: "",
      errorMessage: "",
      invalidProxyAccounts: 0,
      totalAccounts: 0,
      reasonCounts: {},
    });
  const bulkInviteWarmupResolverRef = useRef<
    ((choice: BulkInviteWarmupChoice) => void) | null
  >(null);
  const [accountNurtureTaskSaving, setAccountNurtureTaskSaving] =
    useState(false);
  const [accountNurtureTaskStarting, setAccountNurtureTaskStarting] =
    useState(false);
  const [
    accountNurtureTaskStatusChanging,
    setAccountNurtureTaskStatusChanging,
  ] = useState(false);
  const [editingAccountNurtureTask, setEditingAccountNurtureTask] =
    useState<TaskRow | null>(null);
  const [refreshingTaskGroupIndex, setRefreshingTaskGroupIndex] = useState<
    number | null
  >(null);
  const [taskPreviewOpen, setTaskPreviewOpen] = useState(false);
  const [taskPreviewLoading, setTaskPreviewLoading] = useState(false);
  const [taskPreviewItems, setTaskPreviewItems] = useState<string[]>([]);
  const [taskPreviewError, setTaskPreviewError] = useState("");
  const [sessionImportDraft, setSessionImportDraft] = useState({
    directory: "",
    group_id: "",
    api_profile_id: "",
    proxy_source: "inherit" as "inherit" | "manual" | "subscription",
    proxy_id: "",
    harden_after_import: false,
  });
  const [feedback, setFeedback] = useState<FeedbackState | null>(null);
  const [error, setError] = useState("");
  const pendingUpdateRef = useRef<AppUpdate | null>(null);
  const [updateNotice, setUpdateNotice] = useState<UpdateNotice>({
    status: "hidden",
  });

  useEffect(() => {
    const appName = t("app.name");
    document.title = appName;
    if (window.__TAURI_INTERNALS__) {
      void import("@tauri-apps/api/window")
        .then(({ getCurrentWindow }) => getCurrentWindow().setTitle(appName))
        .catch(() => undefined);
    }
  }, [t]);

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
    setBulkInviteWarmupDialog({
      open: false,
      mode: "warmup",
      taskName: "",
      errorMessage: "",
      invalidProxyAccounts: 0,
      totalAccounts: 0,
      reasonCounts: {},
    });
    resolver?.(choice);
  }

  function askBulkInviteWarmup(taskName: string, errorMessage = "") {
    return new Promise<BulkInviteWarmupChoice>((resolve) => {
      bulkInviteWarmupResolverRef.current = resolve;
      setBulkInviteWarmupDialog({
        open: true,
        mode: "warmup",
        taskName,
        errorMessage,
        invalidProxyAccounts: 0,
        totalAccounts: 0,
        reasonCounts: {},
      });
    });
  }

  function askBulkInviteProxyPreflight(
    taskName: string,
    result: {
      total_accounts?: number;
      invalid_proxy_accounts?: number;
      reason_counts?: Record<string, number>;
    },
  ) {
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

  async function startBulkInviteTaskWithProxyWarmupPrompt(
    taskId: number,
    taskName = t("appFeedback.bulkInviteTaskName"),
  ) {
    const preflightResult = await requestJson<{
      ok?: boolean;
      message?: string;
      total_accounts?: number;
      invalid_proxy_accounts?: number;
      has_invalid_proxy_accounts?: boolean;
      reason_counts?: Record<string, number>;
    }>(`/api/tasks/${taskId}/proxy-preflight`, {
      method: "GET",
    });
    if (preflightResult?.ok && preflightResult.has_invalid_proxy_accounts) {
      const preflightChoice = await askBulkInviteProxyPreflight(
        taskName,
        preflightResult,
      );
      if (preflightChoice === "cancel") {
        setFeedback({
          tone: "error",
          text: t("appFeedback.bulkInviteStartCancelled"),
        });
        return { ok: false, cancelled: true };
      }
    } else if (preflightResult && !preflightResult.ok) {
      setFeedback({
        tone: "error",
        text: preflightResult.message || t("appFeedback.proxyPreflightFailed"),
      });
      return { ok: false };
    }

    let choice = await askBulkInviteWarmup(taskName);
    if (choice === "cancel") {
      setFeedback({
        tone: "error",
        text: t("appFeedback.bulkInviteStartCancelled"),
      });
      return { ok: false, cancelled: true };
    }
    while (choice === "warmup") {
      setFeedback({
        tone: "success",
        text: t("appFeedback.proxyWarmupStarting"),
        sticky: true,
      });
      const warmupResult = await requestJson<{
        ok?: boolean;
        message?: string;
        tested?: number;
        skipped?: number;
      }>(`/api/tasks/${taskId}/proxy-warmup`, {
        method: "POST",
      });
      if (warmupResult?.ok) {
        setFeedback({
          tone: "success",
          text: t("appFeedback.proxyWarmupDone", {
            tested: warmupResult.tested || 0,
            skipped: warmupResult.skipped || 0,
          }),
          sticky: true,
        });
        break;
      }
      choice = await askBulkInviteWarmup(
        taskName,
        warmupResult?.message || t("appFeedback.proxyWarmupFailed"),
      );
      if (choice === "cancel") {
        setFeedback({
          tone: "error",
          text:
            warmupResult?.message ||
            t("appFeedback.proxyWarmupFailedCancelled"),
        });
        return { ok: false, cancelled: true };
      }
    }
    const startResult = await requestJson<{
      ok?: boolean;
      license_blocked?: boolean;
      message?: string;
    }>(`/api/tasks/${taskId}/status`, {
      method: "POST",
      body: JSON.stringify({ status: "running" }),
    });
    if (startResult?.license_blocked) {
      setFeedback({
        tone: "error",
        text: startResult.message || t("appFeedback.licenseRunningLimit"),
      });
      await refreshTasks();
      return { ok: false, license_blocked: true };
    }
    if (!startResult?.ok) {
      setFeedback({
        tone: "error",
        text: startResult?.message || t("appFeedback.bulkInviteStartFailed"),
      });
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
      setUpdateNotice({
        status: "downloading",
        version: update.version,
        progress: 0,
      });
      await update.downloadAndInstall((event) => {
        if (event.event === "Started") {
          contentLength = Number(event.data?.contentLength || 0);
          setUpdateNotice({
            status: "downloading",
            version: update.version,
            progress: 0,
          });
        } else if (event.event === "Progress") {
          downloaded += Number(event.data?.chunkLength || 0);
          const progress =
            contentLength > 0
              ? Math.min(99, Math.round((downloaded / contentLength) * 100))
              : undefined;
          setUpdateNotice({
            status: "downloading",
            version: update.version,
            progress,
          });
        } else if (event.event === "Finished") {
          setUpdateNotice({ status: "installing", version: update.version });
        }
      });
      setUpdateNotice({ status: "installing", version: update.version });
      const { relaunch } = await import("@tauri-apps/plugin-process");
      await relaunch();
    } catch (exc) {
      setUpdateNotice({ status: "available", version: update.version });
      showFeedback(
        "error",
        exc instanceof Error ? exc.message : t("appFeedback.updateFailed"),
      );
    }
  }

  function proxyStatusFeedbackText(
    result: {
      ok?: boolean;
      running?: boolean;
      message?: string;
      last_error?: string;
    },
    fallback: string,
  ) {
    if (result.ok) return result.message || fallback;
    return t("appFeedback.proxyRuntimeError");
  }

  useEffect(() => {
    let cancelled = false;
    async function loadStatus() {
      try {
        const [healthResponse, summaryResponse, runtimeResponse] =
          await Promise.all([
            fetch(`${API_BASE}/health`),
            fetch(`${API_BASE}/api/summary`),
            fetch(`${API_BASE}/api/proxy-runtime/status`),
          ]);
        if (!healthResponse.ok || !summaryResponse.ok || !runtimeResponse.ok)
          throw new Error("Backend returned an error response");
        const nextHealth = (await healthResponse.json()) as Health;
        const nextSummary = (await summaryResponse.json()) as Summary;
        const nextRuntime =
          (await runtimeResponse.json()) as ProxyRuntimeStatus;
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
          setError(
            exc instanceof Error ? exc.message : "Unable to reach backend",
          );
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
    loadAccounts({
      setAccounts,
      setAccountTotal,
      setAccountsError,
      setAccountsLoading,
      cancelled: () => cancelled,
    });
    loadJson<{ items: AccountGroup[] }>("/api/account-groups")
      .then((data) => !cancelled && setAccountGroups(data.items))
      .catch(() => !cancelled && setAccountGroups([]));
    loadJson<{ items: ApiProfile[] }>("/api/api-profiles")
      .then((data) => !cancelled && setApiProfiles(data.items))
      .catch(() => !cancelled && setApiProfiles([]));
    loadJson<{ items: ProxyRow[] }>("/api/proxies")
      .then((data) => !cancelled && setProxies(data.items))
      .catch(() => !cancelled && setProxies([]));
    loadJson<{ items: ProxySubscriptionRow[] }>("/api/proxy-subscriptions")
      .then((data) => !cancelled && setProxySubscriptions(data.items))
      .catch(() => !cancelled && setProxySubscriptions([]));
    loadJson<{ items: RiskRow[] }>("/api/risk/templates")
      .then((data) => !cancelled && setRiskTemplates(data.items))
      .catch(() => !cancelled && setRiskTemplates([]));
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
    if (activePage === "tasks")
      loadJson<{ items: TaskRow[] }>("/api/tasks")
        .then((data) => !cancelled && setTasks(data.items))
        .catch(() => !cancelled && setTasks([]));
    if (activePage === "tasks")
      loadJson<ConversationPanel>("/api/tasks/conversations")
        .then((data) => !cancelled && setConversationPanel(data))
        .catch(() => !cancelled && setConversationPanel({ items: [] }));
    if (activePage === "tasks")
      loadJson<{ items: ForwardRecord[] }>("/api/tasks/forward-records")
        .then((data) => !cancelled && setForwardRecords(data.items))
        .catch(() => !cancelled && setForwardRecords([]));
    if (activePage === "proxies")
      loadJson<{ items: ProxyRow[] }>("/api/proxies")
        .then((data) => !cancelled && setProxies(data.items))
        .catch(() => !cancelled && setProxies([]));
    if (activePage === "proxies")
      loadJson<{ items: ProxySubscriptionRow[] }>("/api/proxy-subscriptions")
        .then((data) => !cancelled && setProxySubscriptions(data.items))
        .catch(() => !cancelled && setProxySubscriptions([]));
    if (activePage === "proxies")
      loadJson<ProxyRuntimeStatus>("/api/proxy-runtime/status")
        .then((data) => !cancelled && setProxyRuntimeStatus(data))
        .catch(() => !cancelled && setProxyRuntimeStatus(null));
    if (activePage === "knowledge")
      loadJson<{ items: KnowledgeBase[] }>("/api/knowledge-bases")
        .then((data) => !cancelled && setKnowledgeBases(data.items))
        .catch(() => !cancelled && setKnowledgeBases([]));
    if (activePage === "logs")
      loadJson<{ items: LogRow[] }>("/api/logs")
        .then((data) => !cancelled && setLogs(data.items))
        .catch(() => !cancelled && setLogs([]));
    if (activePage === "settings")
      loadJson<Settings>("/api/settings")
        .then((data) => {
          if (!cancelled) {
            setSettings(data);
            setSettingsDraft(data);
          }
        })
        .catch(() => {
          if (!cancelled) {
            setSettings(null);
            setSettingsDraft(null);
          }
        });
    if (activePage === "settings")
      loadJson<{ items: ApiProfile[] }>("/api/api-profiles")
        .then((data) => !cancelled && setApiProfiles(data.items))
        .catch(() => !cancelled && setApiProfiles([]));
    if (activePage === "settings")
      loadJson<{ items: RiskRow[] }>("/api/risk/templates")
        .then((data) => !cancelled && setRiskTemplates(data.items))
        .catch(() => !cancelled && setRiskTemplates([]));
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
          loadJson<ConversationPanel>("/api/tasks/conversations"),
          loadJson<{ items: ForwardRecord[] }>("/api/tasks/forward-records"),
        ]);
        if (cancelled) return;
        setTasks(taskData.items);
        setConversationPanel(conversationData);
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
      const response = await fetch(`${API_BASE}/api/accounts/import-legacy`, {
        method: "POST",
      });
      if (!response.ok) throw new Error("Import request failed");
      const result = (await response.json()) as LegacyImportResponse;
      if (!result.ok) throw new Error(result.message || "Legacy import failed");
      setAccountsMessage(
        t("accounts.legacyImportDone", {
          imported: result.imported,
          updated: result.updated,
          skipped: result.skipped,
        }),
      );
      setFeedback({ tone: "success", text: t("accounts.legacyImportCopyDone") });
      await loadAccounts({
        setAccounts,
        setAccountTotal,
        setAccountsError,
        setAccountsLoading,
        cancelled: () => false,
      });
      const groups = await loadJson<{ items: AccountGroup[] }>(
        "/api/account-groups",
      );
      setAccountGroups(groups.items);
    } catch (exc) {
      setAccountsError(
        exc instanceof Error ? exc.message : "Legacy import failed",
      );
      setFeedback({
        tone: "error",
        text: exc instanceof Error ? exc.message : t("accounts.legacyImportFailed"),
      });
    } finally {
      setAccountsImporting(false);
    }
  }

  async function refreshTasks() {
    const data = await loadJson<{ items: TaskRow[] }>("/api/tasks");
    setTasks(data.items);
    const conversations = await loadJson<ConversationPanel>(
      "/api/tasks/conversations",
    );
    setConversationPanel(conversations);
    const forwards = await loadJson<{ items: ForwardRecord[] }>(
      "/api/tasks/forward-records",
    );
    setForwardRecords(forwards.items);
    if (editingGroupMessageTask?.id)
      await loadGroupMessageRecords(editingGroupMessageTask.id);
    if (editingAssetGroupMessageTask?.id)
      await refreshAssetSnapshot(editingAssetGroupMessageTask.id, true);
  }

  async function loadGroupMessageRecords(taskId: number) {
    const data = await loadJson<{ items: GroupMessageRecord[] }>(
      `/api/tasks/${taskId}/group-message-records`,
    );
    setGroupMessageRecords(data.items);
  }

  // Each opening owns its requests, even if the same task is reopened.
  function resetAssetSync(taskId?: number) {
    assetSync.current?.controller?.abort();
    assetSync.current = taskId ? { id: taskId, refreshAgain: false } : null;
  }

  useEffect(() => () => resetAssetSync(), []);

  async function refreshAssetSnapshot(taskId: number, explicit = false) {
    const session = assetSync.current;
    if (!session || session.id !== taskId) return;
    if (session.pending) {
      // Coalesce timer ticks. A manual refresh or completed write needs a fresh read.
      if (explicit) session.refreshAgain = true;
      return session.pending;
    }
    session.pending = (async () => {
      do {
        const reportError = explicit || session.refreshAgain;
        session.refreshAgain = false;
        const controller = new AbortController();
        session.controller = controller;
        const timeout = window.setTimeout(() => controller.abort(), 30000);
        try {
          // Read records after status so a terminal snapshot includes the last attempt.
          const init = { signal: controller.signal, cache: "no-store" } as const;
          const detail = await requestJson<Partial<TaskRow> & { ok?: boolean }>(
            `/api/tasks/asset-group-message/${taskId}`, init,
          );
          if (session !== assetSync.current) return;
          if (detail.ok === false || detail.id !== taskId || !Array.isArray(detail.targets))
            throw new Error("Invalid task detail");
          const data = await requestJson<{ items: GroupMessageRecord[] }>(
            `/api/tasks/${taskId}/group-message-records`, init,
          );
          if (session !== assetSync.current) return;
          if (!Array.isArray(data.items)) throw new Error("Invalid task records");
          if (session.refreshAgain) continue;
          setEditingAssetGroupMessageTask(current =>
            current?.id === taskId ? { ...current, ...detail } : current,
          );
          setAssetGroupMessageRecords(data.items);
        } catch {
          // Keep both previous snapshots, including running status, for the next poll.
          if (session === assetSync.current && reportError && !session.refreshAgain)
            setFeedback({ tone: "error", text: "任务详情和执行记录刷新失败，请重试" });
        } finally {
          window.clearTimeout(timeout);
        }
      } while (session === assetSync.current && session.refreshAgain);
    })().finally(() => { session.pending = undefined; });
    return session.pending;
  }

  const assetViewId = assetGroupMessageTaskDialogOpen && assetGroupMessageActiveTab !== "config"
    ? editingAssetGroupMessageTask?.id : undefined;
  useEffect(() => {
    if (assetViewId) void refreshAssetSnapshot(assetViewId);
  }, [assetViewId, assetGroupMessageActiveTab]);

  useEffect(() => {
    if (!assetViewId || editingAssetGroupMessageTask?.status !== "running") return;
    const timer = window.setInterval(() => void refreshAssetSnapshot(assetViewId), 5000);
    return () => window.clearInterval(timer);
  }, [assetViewId, editingAssetGroupMessageTask?.status]);

  async function ensureTaskDependenciesLoaded() {
    const [accountsResponse, groupsResponse, knowledgeResponse] =
      await Promise.all([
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
    setEditingGroupMessageTask(null);
    setGroupMessageRecords([]);
    setGroupMessageTaskDialogOpen(true);
    await ensureTaskDependenciesLoaded();
  }

  async function openNewAssetGroupMessageTask() {
    resetAssetSync();
    setAssetSeed(null);
    setEditingAssetGroupMessageTask(null);
    setAssetGroupMessageRecords([]);
    setAssetGroupMessageActiveTab("config");
    setAssetGroupMessageTaskDialogOpen(true);
    await ensureTaskDependenciesLoaded();
  }

  async function openNewGroupEngagementTask() {
    setEditingGroupEngagementTask(null);
    setGroupEngagementTaskDialogOpen(true);
    await ensureTaskDependenciesLoaded();
  }

  async function openNewActiveUserCollectTask() {
    setEditingActiveUserCollectTask(null);
    setActiveUserCollectTaskDialogOpen(true);
    await ensureTaskDependenciesLoaded();
  }

  async function openNewBulkInviteTask() {
    setEditingBulkInviteTask(null);
    setBulkInviteTaskDialogOpen(true);
    await ensureTaskDependenciesLoaded();
  }

  async function openNewBulkJoinGroupsTask() {
    setEditingBulkJoinGroupsTask(null);
    setBulkJoinGroupsTaskDialogOpen(true);
    await ensureTaskDependenciesLoaded();
  }

  async function openGroupMessageTaskEditor(task: TaskRow) {
    setEditingGroupMessageTask(task);
    setGroupMessageTaskDialogOpen(true);
    await Promise.all([
      ensureTaskDependenciesLoaded(),
      loadGroupMessageRecords(task.id),
    ]);
  }

  async function openAssetGroupMessageTaskEditor(task: TaskRow) {
    resetAssetSync(task.id);
    const session = assetSync.current;
    setAssetSeed(null);
    setEditingAssetGroupMessageTask(task);
    setAssetGroupMessageRecords([]);
    setAssetGroupMessageActiveTab("config");
    setAssetGroupMessageTaskDialogOpen(true);
    try {
      await Promise.all([
        refreshAssetSnapshot(task.id, true),
        ensureTaskDependenciesLoaded(),
      ]);
    } catch {
      if (session === assetSync.current) setFeedback({tone: "error", text: "任务明细加载失败，请重新打开"});
    }
  }

  async function openGroupEngagementTaskEditor(task: TaskRow) {
    try {
      const [detail] = await Promise.all([
        loadJson<Record<string, unknown>>(`/api/tasks/group-engagement/${task.id}`),
        ensureTaskDependenciesLoaded(),
      ]);
      if (detail.ok === false) {
        throw new Error(formatApiFeedbackText(detail.message, "AI 群组互动任务详情加载失败"));
      }
      setEditingGroupEngagementTask({ ...task, ...(detail as Record<string, unknown>) } as TaskRow);
      setGroupEngagementTaskDialogOpen(true);
    } catch (exc) {
      setEditingGroupEngagementTask(null);
      setFeedback({
        tone: "error",
        text: formatApiFeedbackText(exc, "AI 群组互动任务详情加载失败"),
      });
    }
  }

  async function openActiveUserCollectTaskEditor(task: TaskRow) {
    setEditingActiveUserCollectTask(task);
    setActiveUserCollectTaskDialogOpen(true);
    await ensureTaskDependenciesLoaded();
  }

  async function openBulkInviteTaskEditor(task: TaskRow) {
    setEditingBulkInviteTask(task);
    setBulkInviteTaskDialogOpen(true);
    try {
      const [detail] = await Promise.all([
        loadJson<{
          ok?: boolean;
          item?: TaskRow;
          message?: string;
        }>(`/api/tasks/bulk-invite/${task.id}`),
        ensureTaskDependenciesLoaded(),
      ]);
      setEditingBulkInviteTask(detail.item || task);
    } catch {
      setEditingBulkInviteTask(task);
    }
  }

  async function openBulkJoinGroupsTaskEditor(task: TaskRow) {
    setEditingBulkJoinGroupsTask(task);
    setBulkJoinGroupsTaskDialogOpen(true);
    try {
      const [detail] = await Promise.all([
        loadJson<{ ok?: boolean; targets?: Array<Record<string, unknown>>; message?: string }>(`/api/tasks/bulk-join-groups/${task.id}`),
        ensureTaskDependenciesLoaded(),
      ]);
      setEditingBulkJoinGroupsTask({ ...task, ...(detail as Record<string, unknown>) } as TaskRow);
    } catch {
      setEditingBulkJoinGroupsTask(task);
    }
  }

  async function openNewAccountNurtureTask() {
    setEditingAccountNurtureTask(null);
    setAccountNurtureTaskDialogOpen(true);
    await ensureTaskDependenciesLoaded();
    // 加载群组资源
    try {
      const resources = await loadJson<{
        items: Array<{
          id: number;
          link: string;
          display_link: string;
          title: string;
          kind: string;
        }>;
      }>("/api/tg-resources");
      setTgResources(resources.items || []);
    } catch {
      setTgResources([]);
    }
  }

  async function openAccountNurtureTaskEditor(task: TaskRow) {
    setEditingAccountNurtureTask(task);
    setAccountNurtureTaskDialogOpen(true);
    await ensureTaskDependenciesLoaded();
    // 加载群组资源
    try {
      const resources = await loadJson<{
        items: Array<{
          id: number;
          link: string;
          display_link: string;
          title: string;
          kind: string;
        }>;
      }>("/api/tg-resources");
      setTgResources(resources.items || []);
    } catch {
      setTgResources([]);
    }
  }

  async function saveActiveUserCollectTask(
    draft: ActiveUserCollectTaskPayload,
    nextStatus: "draft" | "running",
  ) {
    if (activeUserCollectTaskSaving) return { ok: false };
    setActiveUserCollectTaskSaving(true);
    setActiveUserCollectTaskStarting(nextStatus === "running");
    setFeedback({
      tone: "success",
      text:
        nextStatus === "running"
          ? t("appFeedback.activeCollectSavingStarting")
          : t("appFeedback.activeCollectSaving"),
      sticky: true,
    });
    try {
      const isEditing = Boolean(editingActiveUserCollectTask?.id || draft.id);
      const taskId = editingActiveUserCollectTask?.id || draft.id || null;
      const payload = {
        ...draft,
        status: isEditing
          ? editingActiveUserCollectTask?.status || draft.status || "draft"
          : nextStatus === "running"
            ? "draft"
            : nextStatus,
      };
      let savedTaskId = taskId;
      if (taskId) {
        const updated = await requestJson<{
          ok?: boolean;
          license_blocked?: boolean;
          message?: string;
        }>(`/api/tasks/${taskId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        if (updated?.license_blocked) {
          setFeedback({
            tone: "error",
            text: updated.message || t("appFeedback.licenseTaskScaleLimit"),
          });
          return { ok: false };
        }
      } else {
        const created = await requestJson<{
          ok?: boolean;
          id?: number;
          license_blocked?: boolean;
          message?: string;
        }>("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
        if (created?.license_blocked) {
          setFeedback({
            tone: "error",
            text: created.message || t("appFeedback.licenseTaskCountLimit"),
          });
          return { ok: false };
        }
        savedTaskId = created.id ?? null;
      }
      if (nextStatus === "running" && savedTaskId) {
        const startResult = await requestJson<{
          ok?: boolean;
          license_blocked?: boolean;
          message?: string;
        }>(`/api/tasks/${savedTaskId}/status`, {
          method: "POST",
          body: JSON.stringify({ status: "running" }),
        });
        if (startResult?.license_blocked) {
          setFeedback({
            tone: "error",
            text: startResult.message || t("appFeedback.licenseRunningLimit"),
          });
          await refreshTasks();
          return { ok: false };
        }
      }
      setActiveUserCollectTaskDialogOpen(false);
      setEditingActiveUserCollectTask(null);
      setFeedback({
        tone: "success",
        text:
          nextStatus === "running"
            ? t("appFeedback.activeCollectStarted")
            : t("appFeedback.activeCollectSaved"),
      });
      await refreshTasks();
      return { ok: true, id: savedTaskId || undefined };
    } catch (exc) {
      setFeedback({
        tone: "error",
        text:
          exc instanceof Error
            ? exc.message
            : t("appFeedback.activeCollectSaveFailed"),
      });
      return { ok: false };
    } finally {
      setActiveUserCollectTaskSaving(false);
      setActiveUserCollectTaskStarting(false);
    }
  }

  async function saveBulkInviteTask(
    draft: BulkInviteTaskPayload,
    nextStatus: "draft" | "running",
    options: { keepOpen?: boolean } = {},
  ) {
    if (bulkInviteTaskSaving) return { ok: false };
    setBulkInviteTaskSaving(true);
    setBulkInviteTaskStarting(nextStatus === "running");
    setFeedback({
      tone: "success",
      text:
        nextStatus === "running"
          ? t("appFeedback.bulkInviteSavingStarting")
          : t("appFeedback.bulkInviteSaving"),
      sticky: true,
    });

    try {
      const isEditing = Boolean(editingBulkInviteTask?.id || draft.id);
      const taskId = editingBulkInviteTask?.id || draft.id || null;

      // 编辑详情可能只回填前 10000 条联系人，截断回填时保留后端真实联系人池。
      const preserveExistingContacts = Boolean(
        draft.preserve_existing_contacts,
      );
      const contacts = preserveExistingContacts
        ? []
        : draft.contact_list.map((identity) => ({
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
        status: nextStatus === "running" ? "draft" : nextStatus,
      };

      let savedTaskId: number | undefined = taskId || undefined;

      if (taskId) {
        // 更新现有任务
        const updated = await requestJson<{ ok?: boolean; message?: string }>(
          `/api/tasks/bulk-invite/${taskId}`,
          {
            method: "PUT",
            body: JSON.stringify(payload),
          },
        );
        if (!updated?.ok) {
          setFeedback({
            tone: "error",
            text: updated?.message || t("appFeedback.bulkInviteUpdateFailed"),
          });
          return { ok: false };
        }
      } else {
        // 创建新任务
        const created = await requestJson<{
          ok?: boolean;
          id?: number;
          message?: string;
        }>("/api/tasks/bulk-invite", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        if (!created?.ok) {
          setFeedback({
            tone: "error",
            text: created?.message || t("appFeedback.bulkInviteCreateFailed"),
          });
          return { ok: false };
        }
        savedTaskId = created.id;
      }

      // 如果需要启动任务
      if (nextStatus === "running" && savedTaskId) {
        const startResult = await startBulkInviteTaskWithProxyWarmupPrompt(
          savedTaskId,
          draft.name || t("appFeedback.bulkInviteTaskName"),
        );
        if (!startResult.ok) {
          return { ok: false };
        }
      }

      if (options.keepOpen && savedTaskId) {
        try {
          const detail = await loadJson<{
            ok?: boolean;
            item?: TaskRow;
          }>(`/api/tasks/bulk-invite/${savedTaskId}`);
          if (detail.item) setEditingBulkInviteTask(detail.item);
        } catch {
          // The caller still receives the new task id and can continue the import flow.
        }
      } else {
        setBulkInviteTaskDialogOpen(false);
        setEditingBulkInviteTask(null);
      }
      setFeedback({
        tone: "success",
        text:
          nextStatus === "running"
            ? t("appFeedback.bulkInviteStarted")
            : t("appFeedback.bulkInviteDraftSaved"),
      });

      // 刷新任务列表
      if (activePage === "tasks") {
        loadJson<{ items: TaskRow[] }>("/api/tasks")
          .then((data) => setTasks(data.items))
          .catch(() => setTasks([]));
      }

      return { ok: true, id: savedTaskId };
    } catch (exc) {
      setFeedback({
        tone: "error",
        text:
          exc instanceof Error
            ? exc.message
            : t("appFeedback.bulkInviteSaveFailed"),
      });
      return { ok: false };
    } finally {
      setBulkInviteTaskSaving(false);
      setBulkInviteTaskStarting(false);
    }
  }

  async function saveBulkJoinGroupsTask(
    draft: BulkJoinGroupsTaskPayload,
    nextStatus: "draft" | "running",
  ) {
    if (bulkJoinGroupsTaskSaving) return { ok: false };
    setBulkJoinGroupsTaskSaving(true);
    setBulkJoinGroupsTaskStarting(nextStatus === "running");
    try {
      const taskId = editingBulkJoinGroupsTask?.id || draft.id || null;
      const payload = { ...draft, status: "draft" };
      let savedTaskId = taskId || undefined;
      const result = taskId
        ? await requestJson<{ ok?: boolean; message?: unknown }>(`/api/tasks/bulk-join-groups/${taskId}`, { method: "PUT", body: JSON.stringify(payload) })
        : await requestJson<{ ok?: boolean; id?: number; message?: unknown }>("/api/tasks/bulk-join-groups", { method: "POST", body: JSON.stringify(payload) });
      if (!result?.ok) {
        setFeedback({ tone: "error", text: formatApiFeedbackText(result?.message, "批量加群任务保存失败") });
        return { ok: false };
      }
      if (!taskId && "id" in result && typeof result.id === "number") savedTaskId = result.id;
      if (nextStatus === "running" && savedTaskId) {
        const startResult = await requestJson<{ ok?: boolean; message?: unknown }>(`/api/tasks/${savedTaskId}/status`, { method: "POST", body: JSON.stringify({ status: "running" }) });
        if (!startResult?.ok) {
          setFeedback({ tone: "error", text: formatApiFeedbackText(startResult?.message, "批量加群任务启动失败") });
          return { ok: false };
        }
      }
      setBulkJoinGroupsTaskDialogOpen(false);
      setEditingBulkJoinGroupsTask(null);
      setFeedback({ tone: "success", text: nextStatus === "running" ? "批量加群任务已启动" : "批量加群任务已保存" });
      await refreshTasks();
      return { ok: true, id: savedTaskId };
    } catch (exc) {
      setFeedback({ tone: "error", text: formatApiFeedbackText(exc, "批量加群任务保存失败") });
      return { ok: false };
    } finally {
      setBulkJoinGroupsTaskSaving(false);
      setBulkJoinGroupsTaskStarting(false);
    }
  }

  async function saveAssetGroupMessageTask(
    draft: AssetGroupMessageTaskPayload,
    nextStatus: "draft" | "running" | "restart",
  ) {
    if (assetGroupMessageTaskSaving) return { ok: false };
    setAssetGroupMessageTaskSaving(true);
    setAssetGroupMessageTaskStarting(nextStatus === "running");
    setAssetGroupMessageTaskRestarting(nextStatus === "restart");
    let pausedRunningTaskId: number | null = null;
    try {
      const taskId = editingAssetGroupMessageTask?.id || draft.id || null;
      const currentStatus = taskId
        ? String(editingAssetGroupMessageTask?.status || draft.status || "draft")
        : "draft";
      const wasRunning = currentStatus === "running";
      const shouldRunAfterSave = nextStatus === "running" || nextStatus === "restart" || wasRunning;
      // Existing tasks keep their current lifecycle state. A running task is
      // paused while its target snapshot/configuration is replaced, then
      // resumed after the save completes.
      const payload = {
        ...draft,
        status: taskId ? (wasRunning ? "stopped" : currentStatus) : "draft",
      };
      let savedTaskId = taskId || undefined;
      if (wasRunning && taskId) {
        const stopResult = await requestJson<{ ok?: boolean; message?: unknown }>(`/api/tasks/${taskId}/status`, { method: "POST", body: JSON.stringify({ status: "stopped" }) });
        if (!stopResult?.ok) {
          setFeedback({ tone: "error", text: formatApiFeedbackText(stopResult?.message, "批量群组信息任务暂停失败") });
          return { ok: false };
        }
        pausedRunningTaskId = taskId;
      }
      const result = taskId
        ? await requestJson<{ ok?: boolean; message?: unknown }>(`/api/tasks/asset-group-message/${taskId}`, { method: "PUT", body: JSON.stringify(payload) })
        : await requestJson<{ ok?: boolean; id?: number; message?: unknown }>("/api/tasks/asset-group-message", { method: "POST", body: JSON.stringify(payload) });
      if (!result?.ok) {
        if (wasRunning && taskId) {
          await requestJson(`/api/tasks/${taskId}/status`, { method: "POST", body: JSON.stringify({ status: "running" }) }).catch(() => undefined);
          pausedRunningTaskId = null;
        }
        setFeedback({ tone: "error", text: formatApiFeedbackText(result?.message, "批量群组信息任务保存失败") });
        return { ok: false };
      }
      if (!taskId && "id" in result && typeof result.id === "number") savedTaskId = result.id;
      if (nextStatus === "restart" && savedTaskId) {
        const resetResult = await requestJson<{ ok?: boolean; message?: unknown }>(`/api/tasks/asset-group-message/${savedTaskId}/reset-runtime`, { method: "POST" });
        if (!resetResult?.ok) {
          if (wasRunning) {
            await requestJson(`/api/tasks/${savedTaskId}/status`, { method: "POST", body: JSON.stringify({ status: "running" }) }).catch(() => undefined);
            pausedRunningTaskId = null;
          }
          setFeedback({ tone: "error", text: formatApiFeedbackText(resetResult?.message, "批量群组信息任务执行记录重置失败") });
          return { ok: false };
        }
      }
      if (shouldRunAfterSave && savedTaskId) {
        const startResult = await requestJson<{ ok?: boolean; message?: unknown }>(`/api/tasks/${savedTaskId}/status`, { method: "POST", body: JSON.stringify({ status: "running" }) });
        if (!startResult?.ok) {
          setFeedback({ tone: "error", text: formatApiFeedbackText(startResult?.message, "批量群组信息任务启动失败") });
          return { ok: false };
        }
        pausedRunningTaskId = null;
      }
      resetAssetSync();
      setAssetGroupMessageTaskDialogOpen(false);
      setEditingAssetGroupMessageTask(null);
      setAssetGroupMessageRecords([]);
      setFeedback({
        tone: "success",
        text: nextStatus === "restart"
          ? "批量群组信息任务已重置并重新启动"
          : shouldRunAfterSave
          ? (wasRunning && nextStatus !== "running" ? "批量群组信息任务已保存并继续运行" : "批量群组信息任务已启动")
          : "批量群组信息任务已保存",
      });
      await refreshTasks();
      return { ok: true, id: savedTaskId };
    } catch (exc) {
      if (pausedRunningTaskId) {
        await requestJson(`/api/tasks/${pausedRunningTaskId}/status`, { method: "POST", body: JSON.stringify({ status: "running" }) }).catch(() => undefined);
      }
      setFeedback({ tone: "error", text: formatApiFeedbackText(exc, "批量群组信息任务保存失败") });
      return { ok: false };
    } finally {
      setAssetGroupMessageTaskSaving(false);
      setAssetGroupMessageTaskStarting(false);
      setAssetGroupMessageTaskRestarting(false);
    }
  }

  async function saveGroupEngagementTask(
    draft: GroupEngagementTaskPayload,
    action: "draft" | "save" | "running",
  ) {
    if (groupEngagementTaskSaving) return { ok: false };
    setGroupEngagementTaskSaving(true);
    setGroupEngagementTaskStarting(action === "running");
    try {
      const taskId = editingGroupEngagementTask?.id || draft.id || null;
      const payload = {
        ...draft,
        status: taskId ? String(editingGroupEngagementTask?.status || draft.status || "draft") : "draft",
      };
      let savedTaskId = taskId || undefined;
      const result = taskId
        ? await requestJson<{ ok?: boolean; message?: unknown }>(`/api/tasks/group-engagement/${taskId}`, { method: "PUT", body: JSON.stringify(payload) })
        : await requestJson<{ ok?: boolean; id?: number; message?: unknown }>("/api/tasks/group-engagement", { method: "POST", body: JSON.stringify(payload) });
      if (!result?.ok) {
        setFeedback({ tone: "error", text: formatApiFeedbackText(result?.message, "AI 群组互动任务保存失败") });
        return { ok: false };
      }
      if (!taskId && "id" in result && typeof result.id === "number") savedTaskId = result.id;
      if (action === "running" && savedTaskId) {
        const startResult = await requestJson<{ ok?: boolean; message?: unknown }>(`/api/tasks/${savedTaskId}/status`, { method: "POST", body: JSON.stringify({ status: "running" }) });
        if (!startResult?.ok) {
          setFeedback({ tone: "error", text: formatApiFeedbackText(startResult?.message, "AI 群组互动任务启动失败") });
          return { ok: false, id: savedTaskId };
        }
      }
      setGroupEngagementTaskDialogOpen(false);
      setEditingGroupEngagementTask(null);
      setFeedback({ tone: "success", text: action === "running" ? "AI 群组互动任务已启动" : "AI 群组互动任务已保存" });
      await refreshTasks();
      return { ok: true, id: savedTaskId };
    } catch (exc) {
      setFeedback({ tone: "error", text: formatApiFeedbackText(exc, "AI 群组互动任务保存失败") });
      return { ok: false };
    } finally {
      setGroupEngagementTaskSaving(false);
      setGroupEngagementTaskStarting(false);
    }
  }

  async function saveAccountNurtureTask(
    payload: AccountNurtureTaskPayload,
    nextStatus: "draft" | "running",
  ) {
    if (accountNurtureTaskSaving) return { ok: false };
    setAccountNurtureTaskSaving(true);
    setAccountNurtureTaskStarting(nextStatus === "running");
    setFeedback({
      tone: "success",
      text:
        nextStatus === "running"
          ? t("appFeedback.accountNurtureSavingStarting")
          : t("appFeedback.accountNurtureSaving"),
      sticky: true,
    });
    try {
      const isEditing = Boolean(editingAccountNurtureTask?.id || payload.id);
      const taskId = editingAccountNurtureTask?.id || payload.id || null;
      const finalPayload = {
        ...payload,
        status: isEditing
          ? editingAccountNurtureTask?.status || payload.status || "draft"
          : nextStatus === "running"
            ? "draft"
            : nextStatus,
      };
      let savedTaskId = taskId;

      if (taskId) {
        const updated = await requestJson<{
          ok?: boolean;
          license_blocked?: boolean;
          message?: string;
        }>(`/api/tasks/nurture/${taskId}`, {
          method: "PUT",
          body: JSON.stringify(finalPayload),
        });
        if (updated?.license_blocked) {
          setFeedback({
            tone: "error",
            text: updated.message || t("appFeedback.licenseTaskScaleLimit"),
          });
          return { ok: false };
        }
        if (!updated?.ok) {
          setFeedback({
            tone: "error",
            text:
              updated?.message || t("appFeedback.accountNurtureUpdateFailed"),
          });
          return { ok: false };
        }
      } else {
        const created = await requestJson<{
          ok?: boolean;
          id?: number;
          license_blocked?: boolean;
          message?: string;
        }>("/api/tasks/nurture", {
          method: "POST",
          body: JSON.stringify(finalPayload),
        });
        if (created?.license_blocked) {
          setFeedback({
            tone: "error",
            text: created.message || t("appFeedback.licenseTaskScaleLimit"),
          });
          return { ok: false };
        }
        if (!created?.ok || !created.id) {
          setFeedback({
            tone: "error",
            text:
              created?.message || t("appFeedback.accountNurtureCreateFailed"),
          });
          return { ok: false };
        }
        savedTaskId = created.id;
      }

      if (nextStatus === "running" && savedTaskId) {
        const startResult = await requestJson<{
          ok?: boolean;
          license_blocked?: boolean;
          message?: string;
        }>(`/api/tasks/${savedTaskId}/status`, {
          method: "POST",
          body: JSON.stringify({ status: "running" }),
        });
        if (startResult?.license_blocked) {
          setFeedback({
            tone: "error",
            text: startResult.message || t("appFeedback.licenseRunningLimit"),
          });
          await refreshTasks();
          return { ok: false };
        }
        if (!startResult?.ok) {
          setFeedback({
            tone: "error",
            text:
              startResult?.message ||
              t("appFeedback.accountNurtureStartFailed"),
          });
          await refreshTasks();
          return { ok: false };
        }
      }

      setAccountNurtureTaskDialogOpen(false);
      setEditingAccountNurtureTask(null);
      setFeedback({
        tone: "success",
        text:
          nextStatus === "running"
            ? t("appFeedback.accountNurtureStarted")
            : t("appFeedback.accountNurtureDraftSaved"),
      });

      if (activePage === "tasks") {
        loadJson<{ items: TaskRow[] }>("/api/tasks")
          .then((data) => setTasks(data.items))
          .catch(() => setTasks([]));
      }

      return { ok: true, id: savedTaskId };
    } catch (exc) {
      setFeedback({
        tone: "error",
        text:
          exc instanceof Error
            ? exc.message
            : t("appFeedback.accountNurtureSaveFailed"),
      });
      return { ok: false };
    } finally {
      setAccountNurtureTaskSaving(false);
      setAccountNurtureTaskStarting(false);
    }
  }

  async function saveGroupMessageTask(
    draft: GroupMessageTaskPayload,
    nextStatus: "draft" | "running",
  ) {
    if (groupMessageTaskSaving) return;
    setGroupMessageTaskSaving(true);
    setGroupMessageTaskStarting(nextStatus === "running");
    setFeedback({
      tone: "success",
      text:
        nextStatus === "running"
          ? t("appFeedback.groupMessageSavingStarting")
          : t("appFeedback.groupMessageSaving"),
      sticky: true,
    });
    try {
      const isEditing = Boolean(editingGroupMessageTask?.id || draft.id);
      const taskId = editingGroupMessageTask?.id || draft.id || null;
      const payload = {
        ...draft,
        status: isEditing
          ? editingGroupMessageTask?.status || draft.status || "draft"
          : nextStatus === "running"
            ? "draft"
            : nextStatus,
      };
      let savedTaskId = taskId;
      if (taskId) {
        const updated = await requestJson<{
          ok?: boolean;
          license_blocked?: boolean;
          message?: string;
        }>(`/api/tasks/${taskId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        if (updated?.license_blocked) {
          setFeedback({
            tone: "error",
            text: updated.message || t("appFeedback.licenseTaskScaleLimit"),
          });
          return;
        }
      } else {
        const created = await requestJson<{
          ok?: boolean;
          id?: number;
          license_blocked?: boolean;
          message?: string;
        }>("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
        if (created?.license_blocked) {
          setFeedback({
            tone: "error",
            text: created.message || t("appFeedback.licenseTaskCountLimit"),
          });
          return;
        }
        savedTaskId = created.id ?? null;
      }
      if (nextStatus === "running" && savedTaskId) {
        const startResult = await requestJson<{
          ok?: boolean;
          license_blocked?: boolean;
          message?: string;
        }>(`/api/tasks/${savedTaskId}/status`, {
          method: "POST",
          body: JSON.stringify({ status: "running" }),
        });
        if (startResult?.license_blocked) {
          setFeedback({
            tone: "error",
            text: startResult.message || t("appFeedback.licenseRunningLimit"),
          });
          await refreshTasks();
          return;
        }
      }
      setGroupMessageTaskDialogOpen(false);
      setEditingGroupMessageTask(null);
      setGroupMessageRecords([]);
      setFeedback({
        tone: "success",
        text:
          nextStatus === "running"
            ? t("appFeedback.groupMessageStarted")
            : t("appFeedback.groupMessageSaved"),
      });
      await refreshTasks();
    } catch (exc) {
      setFeedback({
        tone: "error",
        text:
          exc instanceof Error
            ? exc.message
            : t("appFeedback.groupMessageSaveFailed"),
      });
    } finally {
      setGroupMessageTaskSaving(false);
      setGroupMessageTaskStarting(false);
    }
  }

  async function refreshGroupMessageSnapshot(
    index: number,
    groupLink: string,
    accountIds: number[],
  ) {
    try {
      const result = await requestJson<{
        ok: boolean;
        message?: string;
        source?: string;
        item?: {
          group_link: string;
          group_name: string;
          member_count: number;
          availability?: string;
          send_permission_status?: string;
          slow_mode_seconds?: number;
        };
      }>("/api/tasks/refresh-group-snapshot", {
        method: "POST",
        body: JSON.stringify({
          group_link: groupLink,
          account_ids: accountIds,
        }),
      });
      if (!result.ok || !result.item) {
        setFeedback({
          tone: "error",
          text: result.message || t("appFeedback.groupRefreshFailed"),
        });
        return null;
      }
      const groupStatus =
        result.item.availability ||
        availabilityFromSendPermission(result.item.send_permission_status);
      setFeedback({
        tone: "success",
        text: t("appFeedback.groupRefreshDone", {
          name: result.item.group_name,
          members: result.item.member_count,
          permission: formatGroupPermissionSuffix(
            groupStatus,
            result.item.slow_mode_seconds,
            t,
          ),
          source: "",
        }),
      });
      return {
        group_name: result.item.group_name,
        member_count: Number(result.item.member_count || 0),
        group_status: groupStatus,
      };
    } catch (exc) {
      setFeedback({
        tone: "error",
        text:
          exc instanceof Error
            ? exc.message
            : t("appFeedback.groupRefreshFailed"),
      });
      return null;
    }
  }

  async function retryGroupMessageRecord(recordId: number) {
    await requestJson(`/api/tasks/group-message-records/${recordId}/retry`, {
      method: "POST",
    });
    if (editingGroupMessageTask?.id)
      await loadGroupMessageRecords(editingGroupMessageTask.id);
    setFeedback({
      tone: "success",
      text: t("appFeedback.groupMessageRecordRetried"),
    });
  }

  async function retryGroupMessageFailedRecords(taskId: number) {
    await requestJson(
      `/api/tasks/${taskId}/group-message-records/retry-failed`,
      { method: "POST" },
    );
    await loadGroupMessageRecords(taskId);
    setFeedback({
      tone: "success",
      text: t("appFeedback.groupMessageFailedRecordsRetried"),
    });
  }

  async function previewGroupMessageAi(
    prompt: string,
    sampleGroups: Array<{ group_name: string; group_link: string }>,
  ) {
    const data = await requestJson<{
      items: string[];
      total: number;
      message?: string;
    }>("/api/tasks/preview-group-messages", {
      method: "POST",
      body: JSON.stringify({
        prompt,
        sample_groups: sampleGroups,
        count: 3,
        language,
      }),
    });
    if (!data.items.length && data.message) throw new Error(data.message);
    return data.items;
  }

  async function saveTask(nextStatus?: TaskDraft["status"]) {
    if (taskSaving) return;
    if (!taskDraft.name.trim()) {
      setFeedback({
        tone: "error",
        text: t("appFeedback.monitorTaskNameRequired"),
      });
      return;
    }
    setTaskSaving(true);
    setTaskStarting(nextStatus === "running");
    setFeedback({
      tone: "success",
      text:
        nextStatus === "running"
          ? t("appFeedback.monitorSavingStarting")
          : t("appFeedback.monitorSaving"),
      sticky: true,
    });
    try {
      const isEditing = Boolean(editingTaskId);
      const cleanedGroups = taskDraft.task_groups
        .map((item) => ({
          group_link: String(item.group_link || "").trim(),
          group_name: String(item.group_name || "").trim(),
          member_count: Math.max(0, Number(item.member_count || 0)),
          account_ids: Array.isArray(item.account_ids)
            ? item.account_ids
                .map(Number)
                .filter((id) => Number.isInteger(id) && id > 0)
            : [],
        }))
        .filter((item) => item.group_link)
        .filter(
          (item, index, source) =>
            source.findIndex(
              (candidate) =>
                normalizeTaskGroupLink(candidate.group_link) ===
                normalizeTaskGroupLink(item.group_link),
            ) === index,
        )
        .map((item) => ({
          ...item,
          group_name:
            item.group_name ||
            normalizeTaskGroupLink(item.group_link) ||
            t("appFeedback.unnamedGroup"),
        }));
      const selectedAccountIds = sortTaskAccountIds(
        accounts,
        taskDraft.account_ids.length > 0
          ? taskDraft.account_ids
          : cleanedGroups.flatMap((item) => item.account_ids || []),
      );
      const balancedGroups = rebalanceTaskGroups(
        cleanedGroups,
        selectedAccountIds,
        accounts,
      );
      const strictValidation =
        nextStatus === "running" ||
        (isEditing && taskDraft.status === "running");
      if (strictValidation) {
        if (balancedGroups.length === 0) {
          setFeedback({
            tone: "error",
            text: t("appFeedback.monitorNeedGroup"),
          });
          return;
        }
        if (selectedAccountIds.length === 0) {
          setFeedback({
            tone: "error",
            text: t("appFeedback.monitorNeedAccount"),
          });
          return;
        }
        if (balancedGroups.some((item) => !item.account_ids.length)) {
          setFeedback({
            tone: "error",
            text: t("appFeedback.monitorGroupsUnassigned"),
          });
          return;
        }
        if (balancedGroups.some((item) => !item.group_link.trim())) {
          setFeedback({
            tone: "error",
            text: t("appFeedback.monitorInvalidGroupLink"),
          });
          return;
        }
        if (splitTaskKeywords(taskDraft.keywords).length === 0) {
          setFeedback({
            tone: "error",
            text: t("appFeedback.monitorNeedKeywords"),
          });
          return;
        }
        if (!taskDraft.first_reply_templates.trim()) {
          setFeedback({
            tone: "error",
            text:
              taskDraft.behavior_mode === "forward"
                ? t("appFeedback.monitorNeedForwardTarget")
                : t("appFeedback.monitorNeedReplyOrPrompt"),
          });
          return;
        }
        if (taskDraft.ai_intent_enabled && !taskDraft.ai_intent_prompt.trim()) {
          setFeedback({
            tone: "error",
            text: t("appFeedback.monitorNeedIntentPrompt"),
          });
          return;
        }
      }
      const payload = {
        ...taskDraft,
        category: "monitor",
        task_groups: balancedGroups,
        group_links: balancedGroups.map((item) => item.group_link),
        account_ids: selectedAccountIds,
        status: isEditing
          ? taskDraft.status
          : nextStatus === "running"
            ? "draft"
            : (nextStatus ?? taskDraft.status),
      };
      let savedTaskId = editingTaskId;
      if (editingTaskId) {
        const updated = await requestJson<{
          ok?: boolean;
          license_blocked?: boolean;
          message?: string;
        }>(`/api/tasks/${editingTaskId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        if (updated?.license_blocked) {
          setFeedback({
            tone: "error",
            text: updated.message || t("appFeedback.licenseTaskScaleLimit"),
          });
          return;
        }
      } else {
        const created = await requestJson<{
          ok?: boolean;
          id?: number;
          license_blocked?: boolean;
          message?: string;
        }>("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
        if (created?.license_blocked) {
          setFeedback({
            tone: "error",
            text: created.message || t("appFeedback.licenseTaskCountLimit"),
          });
          return;
        }
        savedTaskId = created.id ?? null;
      }
      if (
        nextStatus === "running" &&
        savedTaskId &&
        (!isEditing || taskDraft.status !== "running")
      ) {
        const startResult = await requestJson<{
          ok?: boolean;
          license_blocked?: boolean;
          message?: string;
        }>(`/api/tasks/${savedTaskId}/status`, {
          method: "POST",
          body: JSON.stringify({ status: "running" }),
        });
        if (startResult?.license_blocked) {
          setFeedback({
            tone: "error",
            text: startResult.message || t("appFeedback.licenseRunningLimit"),
          });
          await refreshTasks();
          return;
        }
      }
      setTaskDraft(EMPTY_TASK_DRAFT);
      setEditingTaskId(null);
      setTaskDialogOpen(false);
      setFeedback({
        tone: "success",
        text:
          nextStatus === "running"
            ? t("appFeedback.monitorStarted")
            : t("appFeedback.monitorSaved"),
      });
      await refreshTasks();
    } catch (exc) {
      setFeedback({
        tone: "error",
        text:
          exc instanceof Error
            ? exc.message
            : t("appFeedback.monitorSaveFailed"),
      });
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
      const data = await requestJson<{
        items: string[];
        total: number;
        message?: string;
      }>("/api/tasks/preview-first-replies", {
        method: "POST",
        body: JSON.stringify({
          keywords: taskDraft.keywords,
          prompt: taskDraft.first_reply_templates,
          count: 5,
          language,
        }),
      });
      if (!data.items.length) {
        setTaskPreviewError(
          data.message || t("appFeedback.aiPreviewFailedWithHint"),
        );
      } else {
        setTaskPreviewItems(data.items);
      }
    } catch (exc) {
      setTaskPreviewError(
        exc instanceof Error ? exc.message : t("appFeedback.aiPreviewFailed"),
      );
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

  async function refreshTaskGroupSnapshot(
    index: number,
    groupLink: string,
    accountIds: number[],
  ) {
    setRefreshingTaskGroupIndex(index);
    try {
      const result = await requestJson<{
        ok: boolean;
        message?: string;
        source?: string;
        item?: {
          group_link: string;
          group_name: string;
          member_count: number;
          availability?: string;
          send_permission_status?: string;
          slow_mode_seconds?: number;
        };
      }>("/api/tasks/refresh-group-snapshot", {
        method: "POST",
        body: JSON.stringify({
          group_link: groupLink,
          account_ids: accountIds,
        }),
      });
      if (!result.ok || !result.item) {
        setFeedback({
          tone: "error",
          text: result.message || t("appFeedback.groupRefreshFailed"),
        });
        return;
      }
      setTaskDraft((current) => {
        const nextGroups = current.task_groups.map((item, itemIndex) =>
          itemIndex === index
            ? {
                ...item,
                group_name: result.item?.group_name || item.group_name,
                member_count: Number(result.item?.member_count || 0),
              }
            : item,
        );
        return {
          ...current,
          task_groups: nextGroups,
          group_links: nextGroups.map((item) => item.group_link),
          account_ids: Array.from(
            new Set(nextGroups.flatMap((item) => item.account_ids || [])),
          ),
        };
      });
      const groupStatus =
        result.item.availability ||
        availabilityFromSendPermission(result.item.send_permission_status);
      setFeedback({
        tone: "success",
        text: t("appFeedback.groupRefreshDone", {
          name: result.item.group_name,
          members: result.item.member_count,
          permission: formatGroupPermissionSuffix(
            groupStatus,
            result.item.slow_mode_seconds,
            t,
          ),
          source:
            result.source === "public_preview"
              ? t("appFeedback.groupRefreshPublicPreview")
              : "",
        }),
      });
    } catch (exc) {
      setFeedback({
        tone: "error",
        text:
          exc instanceof Error
            ? exc.message
            : t("appFeedback.groupRefreshFailed"),
      });
    } finally {
      setRefreshingTaskGroupIndex(null);
    }
  }

  async function openTaskEditor(task: TaskRow) {
    setEditingTaskId(task.id);
    setTaskDraft({
      name: task.name,
      category: task.category,
      behavior_mode: task.behavior_mode,
      daily_user_trigger_limit: Number(task.daily_user_trigger_limit || 0),
      monitor_collect_group_links: Boolean(task.monitor_collect_group_links),
      skip_join_monitor: Boolean(task.skip_join_monitor),
      poll_interval_seconds: Number(task.poll_interval_seconds || 5),
      auto_collect_customers:
        task.auto_collect_customers !== undefined
          ? Boolean(task.auto_collect_customers)
          : true,
      keywords: task.keywords,
      first_reply_templates: task.first_reply_templates || "",
      forward_as_original: Boolean(task.forward_as_original),
      ai_prompt_enabled: Boolean(task.ai_prompt_enabled),
      enable_group_profile: Boolean(task.enable_group_profile),
      ai_followup_enabled: Boolean(task.ai_followup_enabled),
      ai_knowledge_base_source: task.ai_knowledge_base_source || "default",
      ai_knowledge_base_id: task.ai_knowledge_base_id
        ? Number(task.ai_knowledge_base_id)
        : null,
      ai_knowledge_base: task.ai_knowledge_base || "",
      ai_followup_auto_handoff_keywords:
        task.ai_followup_auto_handoff_keywords || "",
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
    await ensureTaskDependenciesLoaded();
  }

  async function deleteTaskRow(id: number) {
    await requestJson(`/api/tasks/${id}`, { method: "DELETE" });
    setFeedback({ tone: "success", text: t("appFeedback.taskDeleted") });
    await refreshTasks();
  }

  async function changeTaskStatus(id: number, status: string) {
    const task = tasks.find((item) => item.id === id);
    if (status === "stopped" && task?.category === "bulk_invite") {
      setFeedback({
        tone: "success",
        text: t("appFeedback.bulkInviteStopping", { name: task.name || id }),
        sticky: true,
      });
    }
    if (status === "running" && task?.category === "bulk_invite") {
      const startResult = await startBulkInviteTaskWithProxyWarmupPrompt(
        id,
        task.name || t("appFeedback.bulkInviteTaskName"),
      );
      if (startResult.ok) {
        setFeedback({
          tone: "success",
          text: t("appFeedback.bulkInviteStartSubmitted"),
        });
        await refreshTasks();
      }
      return;
    }
    const result = await requestJson<{
      ok?: boolean;
      status?: string;
      license_blocked?: boolean;
      message?: unknown;
    }>(`/api/tasks/${id}/status`, {
      method: "POST",
      body: JSON.stringify({ status }),
    });
    if (result?.license_blocked) {
      setFeedback({
        tone: "error",
        text: formatApiFeedbackText(result.message, t("appFeedback.licenseRunningLimit")),
      });
      await refreshTasks();
      return;
    }
    if (!result?.ok) {
      setFeedback({
        tone: "error",
        text: formatApiFeedbackText(
          result?.message,
          status === "running"
            ? t("appFeedback.taskStartFailed")
            : t("appFeedback.taskStatusChangeFailed"),
        ),
      });
      await refreshTasks();
      return;
    }
    setFeedback({
      tone: "success",
      text: formatApiFeedbackText(
        result?.message,
        t("appFeedback.taskStatusChanged", {
          status: result?.status || status,
        }),
      ),
    });
    await refreshTasks();
  }

  async function addAccountGroup() {
    if (!groupDraft.name.trim()) {
      setFeedback({ tone: "error", text: t("appFeedback.groupNameRequired") });
      return;
    }
    try {
      if (editingGroupId) {
        await requestJson(`/api/account-groups/${editingGroupId}`, {
          method: "PUT",
          body: JSON.stringify({
            ...groupDraft,
            api_profile_id: groupDraft.api_profile_id
              ? Number(groupDraft.api_profile_id)
              : null,
            default_proxy_id:
              groupDraft.default_proxy_source === "inherit"
                ? null
                : groupDraft.default_proxy_id
                  ? Number(groupDraft.default_proxy_id)
                  : null,
          }),
        });
      } else {
        await requestJson("/api/account-groups", {
          method: "POST",
          body: JSON.stringify({
            ...groupDraft,
            api_profile_id: groupDraft.api_profile_id
              ? Number(groupDraft.api_profile_id)
              : null,
            default_proxy_id:
              groupDraft.default_proxy_source === "inherit"
                ? null
                : groupDraft.default_proxy_id
                  ? Number(groupDraft.default_proxy_id)
                  : null,
          }),
        });
      }
      const groups = await loadJson<{ items: AccountGroup[] }>(
        "/api/account-groups",
      );
      setAccountGroups(groups.items);
      setGroupDraft({
        name: "",
        description: "",
        api_profile_id: "",
        default_proxy_source: "inherit",
        default_proxy_id: "",
        risk_policy: "trusted",
      });
      setEditingGroupId(null);
      setGroupDialogOpen(false);
      setFeedback({ tone: "success", text: t("appFeedback.groupSaved") });
      await loadAccounts({
        setAccounts,
        setAccountTotal,
        setAccountsError,
        setAccountsLoading,
        cancelled: () => false,
      });
    } catch (exc) {
      setFeedback({
        tone: "error",
        text: exc instanceof Error ? exc.message : t("appFeedback.groupSaveFailed"),
      });
    }
  }

  async function deleteAccountGroupRow(id: number) {
    await requestJson(`/api/account-groups/${id}`, { method: "DELETE" });
    setDeletingGroupId(null);
    setGroupDeleteDialogOpen(false);
    const groups = await loadJson<{ items: AccountGroup[] }>(
      "/api/account-groups",
    );
    setAccountGroups(groups.items);
    await loadAccounts({
      setAccounts,
      setAccountTotal,
      setAccountsError,
      setAccountsLoading,
      cancelled: () => false,
    });
  }

  async function addAccount() {
    if (!accountDraft.phone.trim()) {
      setFeedback({ tone: "error", text: t("appFeedback.phoneRequired") });
      return;
    }
    try {
      const payload = {
        ...accountDraft,
        group_id: accountDraft.group_id ? Number(accountDraft.group_id) : null,
        api_profile_id: accountDraft.api_profile_id
          ? Number(accountDraft.api_profile_id)
          : null,
        api_source: "",
        proxy_id:
          accountDraft.proxy_source === "inherit"
            ? null
            : accountDraft.proxy_id
              ? Number(accountDraft.proxy_id)
              : null,
      };
      if (editingAccountId) {
        const updated = await requestJson<{
          ok?: boolean;
          license_blocked?: boolean;
          message?: string;
        }>(`/api/accounts/${editingAccountId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        if (updated?.license_blocked) {
          setFeedback({
            tone: "error",
            text: updated.message || t("appFeedback.accountScaleLimit"),
          });
          return;
        }
      } else {
        const created = await requestJson<{
          ok?: boolean;
          license_blocked?: boolean;
          message?: string;
        }>("/api/accounts", { method: "POST", body: JSON.stringify(payload) });
        if (created?.license_blocked) {
          setFeedback({
            tone: "error",
            text: created.message || t("appFeedback.accountCountLimit"),
          });
          return;
        }
      }
      await loadAccounts({
        setAccounts,
        setAccountTotal,
        setAccountsError,
        setAccountsLoading,
        cancelled: () => false,
      });
      const groups = await loadJson<{ items: AccountGroup[] }>(
        "/api/account-groups",
      );
      setAccountGroups(groups.items);
      setAccountDraft(EMPTY_ACCOUNT_DRAFT);
      setEditingAccountId(null);
      setAccountDialogOpen(false);
      setFeedback({ tone: "success", text: t("appFeedback.accountSaved") });
    } catch (exc) {
      setFeedback({
        tone: "error",
        text:
          exc instanceof Error
            ? exc.message
            : t("appFeedback.accountSaveFailed"),
      });
    }
  }

  async function startLoginAccount() {
    if (!loginAccountDraft.phone.trim()) {
      setFeedback({ tone: "error", text: t("appFeedback.phoneRequired") });
      return;
    }
    setLoginAccountDraft((current) => ({
      ...current,
      loading: true,
      message: t("appFeedback.sendingCode"),
    }));
    try {
      const result = await requestJson<{
        ok: boolean;
        login_id?: string;
        message?: string;
        timeout?: number;
      }>("/api/accounts/login/start", {
        method: "POST",
        body: JSON.stringify({
          phone: loginAccountDraft.phone,
          api_profile_id: loginAccountDraft.api_profile_id
            ? Number(loginAccountDraft.api_profile_id)
            : null,
          proxy_id:
            loginAccountDraft.proxy_source === "inherit"
              ? null
              : loginAccountDraft.proxy_id
                ? Number(loginAccountDraft.proxy_id)
                : null,
        }),
      });
      if (!result.ok || !result.login_id)
        throw new Error(result.message || t("appFeedback.sendCodeFailed"));
      setLoginAccountDraft((current) => ({
        ...current,
        login_id: result.login_id || "",
        code: "",
        password: "",
        password_required: false,
        authorized: false,
        resend_cooldown_seconds: Math.max(30, Number(result.timeout || 0)),
        loading: false,
        message: result.message || t("appFeedback.codeSent"),
      }));
      setFeedback({
        tone: "success",
        text: result.message || t("appFeedback.codeSent"),
      });
    } catch (exc) {
      const text =
        exc instanceof Error ? exc.message : t("appFeedback.sendCodeFailed");
      setLoginAccountDraft((current) => ({
        ...current,
        loading: false,
        message: text,
      }));
      setFeedback({ tone: "error", text });
    }
  }

  async function resendLoginAccountCode() {
    if (!loginAccountDraft.login_id) return;
    if (loginAccountDraft.resend_cooldown_seconds > 0) return;
    setLoginAccountDraft((current) => ({
      ...current,
      loading: true,
      message: t("appFeedback.resendingCode"),
    }));
    try {
      const result = await requestJson<{
        ok: boolean;
        message?: string;
        timeout?: number;
      }>(`/api/accounts/login/${loginAccountDraft.login_id}/resend-code`, {
        method: "POST",
      });
      if (!result.ok)
        throw new Error(result.message || t("appFeedback.resendCodeFailed"));
      const cooldown = Math.max(45, Number(result.timeout || 0));
      setLoginAccountDraft((current) => ({
        ...current,
        code: "",
        resend_cooldown_seconds: cooldown,
        loading: false,
        message: result.message || t("appFeedback.codeResent"),
      }));
      setFeedback({
        tone: "success",
        text: result.message || t("appFeedback.codeResent"),
      });
    } catch (exc) {
      const text =
        exc instanceof Error ? exc.message : t("appFeedback.resendCodeFailed");
      setLoginAccountDraft((current) => ({
        ...current,
        loading: false,
        message: text,
      }));
      setFeedback({ tone: "error", text });
    }
  }

  async function confirmLoginAccountCode() {
    if (!loginAccountDraft.login_id) return;
    if (!loginAccountDraft.code.trim()) {
      setFeedback({ tone: "error", text: t("appFeedback.codeRequired") });
      return;
    }
    setLoginAccountDraft((current) => ({
      ...current,
      loading: true,
      message: t("appFeedback.loggingIn"),
    }));
    try {
      const result = await requestJson<{
        ok: boolean;
        authorized?: boolean;
        password_required?: boolean;
        display_name?: string;
        session_path?: string;
        message?: string;
      }>(`/api/accounts/login/${loginAccountDraft.login_id}/code`, {
        method: "POST",
        body: JSON.stringify({ code: loginAccountDraft.code }),
      });
      if (!result.ok)
        throw new Error(result.message || t("appFeedback.codeLoginFailed"));
      setLoginAccountDraft((current) => ({
        ...current,
        display_name: result.display_name || current.display_name,
        session_path: result.session_path || current.session_path,
        authorized: Boolean(result.authorized),
        password_required: Boolean(result.password_required),
        loading: false,
        message:
          result.message ||
          (result.password_required
            ? t("appFeedback.twoFactorRequired")
            : t("appFeedback.loginSuccess")),
      }));
      setFeedback({
        tone: "success",
        text: result.message || t("appFeedback.loginSuccess"),
      });
    } catch (exc) {
      const text =
        exc instanceof Error ? exc.message : t("appFeedback.codeLoginFailed");
      setLoginAccountDraft((current) => ({
        ...current,
        loading: false,
        message: text,
      }));
      setFeedback({ tone: "error", text });
    }
  }

  async function confirmLoginAccountPassword() {
    if (!loginAccountDraft.login_id) return;
    if (!loginAccountDraft.password.trim()) {
      setFeedback({ tone: "error", text: t("appFeedback.passwordRequired") });
      return;
    }
    setLoginAccountDraft((current) => ({
      ...current,
      loading: true,
      message: t("appFeedback.verifyingPassword"),
    }));
    try {
      const result = await requestJson<{
        ok: boolean;
        authorized?: boolean;
        display_name?: string;
        session_path?: string;
        message?: string;
      }>(`/api/accounts/login/${loginAccountDraft.login_id}/password`, {
        method: "POST",
        body: JSON.stringify({ password: loginAccountDraft.password }),
      });
      if (!result.ok)
        throw new Error(result.message || t("appFeedback.passwordLoginFailed"));
      setLoginAccountDraft((current) => ({
        ...current,
        display_name: result.display_name || current.display_name,
        session_path: result.session_path || current.session_path,
        authorized: Boolean(result.authorized),
        password_required: false,
        loading: false,
        message: result.message || t("appFeedback.loginSuccess"),
      }));
      setFeedback({
        tone: "success",
        text: result.message || t("appFeedback.loginSuccess"),
      });
    } catch (exc) {
      const text =
        exc instanceof Error
          ? exc.message
          : t("appFeedback.passwordLoginFailed");
      setLoginAccountDraft((current) => ({
        ...current,
        loading: false,
        message: text,
      }));
      setFeedback({ tone: "error", text });
    }
  }

  async function saveLoginAccount() {
    if (!loginAccountDraft.login_id || !loginAccountDraft.authorized) {
      setFeedback({ tone: "error", text: t("appFeedback.loginFirst") });
      return;
    }
    setLoginAccountDraft((current) => ({
      ...current,
      loading: true,
      message: t("appFeedback.savingAccount"),
    }));
    try {
      const payload = {
        ...loginAccountDraft,
        group_id: loginAccountDraft.group_id
          ? Number(loginAccountDraft.group_id)
          : null,
        api_profile_id: loginAccountDraft.api_profile_id
          ? Number(loginAccountDraft.api_profile_id)
          : null,
        api_source: "",
        proxy_id:
          loginAccountDraft.proxy_source === "inherit"
            ? null
            : loginAccountDraft.proxy_id
              ? Number(loginAccountDraft.proxy_id)
              : null,
      };
      const result = await requestJson<{ ok: boolean; message?: string }>(
        `/api/accounts/login/${loginAccountDraft.login_id}/save`,
        { method: "POST", body: JSON.stringify(payload) },
      );
      if (!result.ok)
        throw new Error(result.message || t("appFeedback.accountSaveFailed"));
      await loadAccounts({
        setAccounts,
        setAccountTotal,
        setAccountsError,
        setAccountsLoading,
        cancelled: () => false,
      });
      const groups = await loadJson<{ items: AccountGroup[] }>(
        "/api/account-groups",
      );
      setAccountGroups(groups.items);
      setLoginAccountDraft(EMPTY_LOGIN_ACCOUNT_DRAFT);
      setLoginAccountDialogOpen(false);
      setFeedback({
        tone: "success",
        text: result.message || t("appFeedback.accountLoggedInSaved"),
      });
    } catch (exc) {
      const text =
        exc instanceof Error ? exc.message : t("appFeedback.accountSaveFailed");
      setLoginAccountDraft((current) => ({
        ...current,
        loading: false,
        message: text,
      }));
      setFeedback({ tone: "error", text });
    }
  }

  async function closeLoginAccountDialog() {
    const loginId = loginAccountDraft.login_id;
    setLoginAccountDialogOpen(false);
    setLoginAccountDraft(EMPTY_LOGIN_ACCOUNT_DRAFT);
    if (loginId) {
      try {
        await requestJson(`/api/accounts/login/${loginId}`, {
          method: "DELETE",
        });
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
    await loadAccounts({
      setAccounts,
      setAccountTotal,
      setAccountsError,
      setAccountsLoading,
      cancelled: () => false,
    });
    const groups = await loadJson<{ items: AccountGroup[] }>(
      "/api/account-groups",
    );
    setAccountGroups(groups.items);
  }

  async function bulkDeleteSelectedAccounts() {
    const accountIds = Array.from(selectedAccountIds);
    if (accountIds.length === 0) return;
    const confirmed = window.confirm(
      t("appFeedback.bulkDeleteAccountsConfirm", { count: accountIds.length }),
    );
    if (!confirmed) return;
    await requestJson("/api/accounts/bulk-delete", {
      method: "POST",
      body: JSON.stringify({ account_ids: accountIds }),
    });
    setSelectedAccountIds(new Set());
    setFeedback({ tone: "success", text: t("appFeedback.selectedAccountsDeleted") });
    await loadAccounts({
      setAccounts,
      setAccountTotal,
      setAccountsError,
      setAccountsLoading,
      cancelled: () => false,
    });
    const groups = await loadJson<{ items: AccountGroup[] }>(
      "/api/account-groups",
    );
    setAccountGroups(groups.items);
  }

  async function bulkMoveSelectedAccountsToGroup(groupId: number | null) {
    const accountIds = Array.from(selectedAccountIds);
    if (accountIds.length === 0) return;
    const result = await requestJson<{
      ok: boolean;
      updated: number;
      group_name?: string;
    }>("/api/accounts/bulk-move-group", {
      method: "POST",
      body: JSON.stringify({ account_ids: accountIds, group_id: groupId }),
    });
    if (result.ok) {
      setSelectedAccountIds(new Set());
      setFeedback({
        tone: "success",
        text: t("appFeedback.accountsMovedToGroup", {
          count: result.updated,
          group: result.group_name || t("appFeedback.ungrouped"),
        }),
      });
      await loadAccounts({
        setAccounts,
        setAccountTotal,
        setAccountsError,
        setAccountsLoading,
        cancelled: () => false,
      });
      const groups = await loadJson<{ items: AccountGroup[] }>(
        "/api/account-groups",
      );
      setAccountGroups(groups.items);
    } else {
      setFeedback({ tone: "error", text: t("appFeedback.bulkMoveGroupFailed") });
    }
  }

  async function setBulkInviteTaskStatusFromDialog(
    taskId: number,
    status: "running" | "stopped",
  ) {
    if (bulkInviteTaskStatusChanging) return;
    setBulkInviteTaskStatusChanging(true);
    try {
      await changeTaskStatus(taskId, status);
      setEditingBulkInviteTask((current) =>
        current?.id === taskId ? { ...current, status } : current,
      );
    } finally {
      setBulkInviteTaskStatusChanging(false);
    }
  }

  async function setBulkJoinGroupsTaskStatusFromDialog(
    taskId: number,
    status: "running" | "stopped",
  ) {
    if (bulkJoinGroupsTaskStatusChanging) return;
    setBulkJoinGroupsTaskStatusChanging(true);
    try {
      await changeTaskStatus(taskId, status);
      setEditingBulkJoinGroupsTask((current) =>
        current?.id === taskId ? { ...current, status } : current,
      );
    } finally {
      setBulkJoinGroupsTaskStatusChanging(false);
    }
  }

  async function resetBulkJoinGroupsRuntimeFromDialog(taskId: number) {
    if (bulkJoinGroupsTaskResetting) return { ok: false };
    setBulkJoinGroupsTaskResetting(true);
    setFeedback({
      tone: "success",
      text: "正在重置批量加群未成功运行状态...",
      sticky: true,
    });
    try {
      const result = await requestJson<{
        ok?: boolean;
        message?: unknown;
        reset_targets?: number;
        deleted_attempts?: number;
        reset_accounts?: number;
      }>(`/api/tasks/bulk-join-groups/${taskId}/reset-runtime`, { method: "POST" });
      if (!result?.ok) {
        const text = formatApiFeedbackText(result?.message, "批量加群运行状态重置失败");
        setFeedback({ tone: "error", text });
        return { ok: false, message: text };
      }
      const summary = [
        typeof result.reset_targets === "number" ? `目标 ${result.reset_targets} 个` : "",
        typeof result.deleted_attempts === "number" ? `非成功尝试 ${result.deleted_attempts} 条` : "",
        typeof result.reset_accounts === "number" ? `账号状态 ${result.reset_accounts} 个` : "",
      ].filter(Boolean).join("、");
      const text = summary
        ? `批量加群未成功状态已重置（${summary}），成功覆盖已保留。`
        : "批量加群未成功状态已重置，成功覆盖已保留。";
      setFeedback({ tone: "success", text });
      await refreshTasks();
      return { ok: true, message: text };
    } catch (exc) {
      const text = formatApiFeedbackText(exc, "批量加群运行状态重置失败");
      setFeedback({ tone: "error", text });
      return { ok: false, message: text };
    } finally {
      setBulkJoinGroupsTaskResetting(false);
    }
  }

  async function setAssetGroupMessageTaskStatusFromDialog(
    taskId: number,
    status: "running" | "stopped",
  ) {
    if (assetGroupMessageTaskStatusChanging) return;
    setAssetGroupMessageTaskStatusChanging(true);
    try {
      await changeTaskStatus(taskId, status);
    } finally {
      setAssetGroupMessageTaskStatusChanging(false);
    }
  }

  async function setGroupEngagementTaskStatusFromDialog(
    taskId: number,
    status: "running" | "stopped",
  ) {
    if (groupEngagementTaskStatusChanging) return;
    setGroupEngagementTaskStatusChanging(true);
    try {
      await changeTaskStatus(taskId, status);
      setEditingGroupEngagementTask((current) =>
        current?.id === taskId ? { ...current, status } : current,
      );
    } finally {
      setGroupEngagementTaskStatusChanging(false);
    }
  }

  async function setActiveUserCollectTaskStatusFromDialog(
    taskId: number,
    status: "running" | "stopped",
  ) {
    if (activeUserCollectTaskStatusChanging) return;
    setActiveUserCollectTaskStatusChanging(true);
    try {
      await changeTaskStatus(taskId, status);
      setEditingActiveUserCollectTask((current) =>
        current?.id === taskId ? { ...current, status } : current,
      );
    } finally {
      setActiveUserCollectTaskStatusChanging(false);
    }
  }

  async function setMonitorTaskStatusFromDialog(
    taskId: number,
    status: "running" | "stopped",
  ) {
    if (taskStatusChanging) return;
    setTaskStatusChanging(true);
    try {
      await changeTaskStatus(taskId, status);
      setTaskDraft((current) => ({ ...current, status }));
    } finally {
      setTaskStatusChanging(false);
    }
  }

  async function setGroupMessageTaskStatusFromDialog(
    taskId: number,
    status: "running" | "stopped",
  ) {
    if (groupMessageTaskStatusChanging) return;
    setGroupMessageTaskStatusChanging(true);
    try {
      await changeTaskStatus(taskId, status);
      setEditingGroupMessageTask((current) =>
        current?.id === taskId ? { ...current, status } : current,
      );
    } finally {
      setGroupMessageTaskStatusChanging(false);
    }
  }

  async function setAccountNurtureTaskStatusFromDialog(
    taskId: number,
    status: "running" | "stopped",
  ) {
    if (accountNurtureTaskStatusChanging) return;
    setAccountNurtureTaskStatusChanging(true);
    try {
      await changeTaskStatus(taskId, status);
      setEditingAccountNurtureTask((current) =>
        current?.id === taskId ? { ...current, status } : current,
      );
    } finally {
      setAccountNurtureTaskStatusChanging(false);
    }
  }

  async function bulkOnlineSelectedAccounts() {
    const accountIds = Array.from(selectedAccountIds);
    if (accountIds.length === 0) return;
    setAccounts((current) =>
      current.map((account) =>
        selectedAccountIds.has(account.id) && account.status !== "online"
          ? { ...account, status: "connecting" }
          : account,
      ),
    );
    try {
      const result = await requestJson<{
        ok: boolean;
        updated: number;
        failed: number;
        message: string;
      }>("/api/accounts/bulk-online", {
        method: "POST",
        body: JSON.stringify({ account_ids: accountIds, online: true }),
      });
      setFeedback({
        tone: result.ok ? "success" : "error",
        text:
          result.message ||
          t("appFeedback.bulkOnlineDone", {
            updated: result.updated,
            total: accountIds.length,
          }),
      });
    } catch (exc) {
      setFeedback({
        tone: "error",
        text: exc instanceof Error ? exc.message : t("appFeedback.bulkOnlineFailed"),
      });
    } finally {
      await loadAccounts({
        setAccounts,
        setAccountTotal,
        setAccountsError,
        setAccountsLoading,
        cancelled: () => false,
      });
    }
  }

  async function bulkOfflineSelectedAccounts() {
    const accountIds = Array.from(selectedAccountIds);
    if (accountIds.length === 0) return;
    setAccounts((current) =>
      current.map((account) =>
        selectedAccountIds.has(account.id) && account.status === "online"
          ? { ...account, status: "disconnecting" }
          : account,
      ),
    );
    try {
      const result = await requestJson<{
        ok: boolean;
        updated: number;
        failed: number;
        message: string;
      }>("/api/accounts/bulk-online", {
        method: "POST",
        body: JSON.stringify({ account_ids: accountIds, online: false }),
      });
      setFeedback({
        tone: result.ok ? "success" : "error",
        text:
          result.message ||
          t("appFeedback.bulkOfflineDone", {
            updated: result.updated,
            total: accountIds.length,
          }),
      });
    } catch (exc) {
      setFeedback({
        tone: "error",
        text: exc instanceof Error ? exc.message : t("appFeedback.bulkOfflineFailed"),
      });
    } finally {
      await loadAccounts({
        setAccounts,
        setAccountTotal,
        setAccountsError,
        setAccountsLoading,
        cancelled: () => false,
      });
    }
  }

  async function bulkValidateSelectedAccounts() {
    const accountIds = Array.from(selectedAccountIds);
    if (accountIds.length === 0) return;
    setAccounts((current) =>
      current.map((account) =>
        selectedAccountIds.has(account.id)
          ? { ...account, status: "validating" }
          : account,
      ),
    );
    setFeedback({
      tone: "success",
      text: t("appFeedback.bulkValidateStarted"),
    });
    try {
      const result = await requestJson<{
        ok: boolean;
        updated: number;
        failed: number;
        message: string;
      }>("/api/accounts/bulk-validate", {
        method: "POST",
        body: JSON.stringify({ account_ids: accountIds }),
      });
      setFeedback({
        tone: result.ok ? "success" : "error",
        text:
          result.message ||
          t("appFeedback.bulkValidateDone", {
            updated: result.updated,
            total: accountIds.length,
          }),
      });
    } catch (exc) {
      setFeedback({
        tone: "error",
        text: exc instanceof Error ? exc.message : t("appFeedback.bulkValidateFailed"),
      });
    } finally {
      await loadAccounts({
        setAccounts,
        setAccountTotal,
        setAccountsError,
        setAccountsLoading,
        cancelled: () => false,
      });
    }
  }

  async function bulkAssignSelectedAccountProxies(
    sourceType: "manual" | "subscription",
  ) {
    const accountIds = Array.from(selectedAccountIds);
    if (accountIds.length === 0) return;
    const label = sourceType === "manual" ? t("appFeedback.manualProxyLabel") : t("appFeedback.subscriptionProxyLabel");
    try {
      const result = await requestJson<{
        ok: boolean;
        updated: number;
        message: string;
      }>("/api/accounts/bulk-assign-proxy", {
        method: "POST",
        body: JSON.stringify({
          account_ids: accountIds,
          source_type: sourceType,
        }),
      });
      setFeedback({
        tone: result.ok ? "success" : "error",
        text: result.message || t("appFeedback.smartAssignProxyDone", { label }),
      });
      await loadAccounts({
        setAccounts,
        setAccountTotal,
        setAccountsError,
        setAccountsLoading,
        cancelled: () => false,
      });
    } catch (exc) {
      setFeedback({
        tone: "error",
        text: exc instanceof Error ? exc.message : t("appFeedback.smartAssignProxyFailed", { label }),
      });
    }
  }

  async function toggleAccountOnline(id: number, online: boolean) {
    setAccounts((current) =>
      current.map((account) =>
        account.id === id
          ? { ...account, status: online ? "connecting" : "disconnecting" }
          : account,
      ),
    );
    try {
      const result = await requestJson<{
        ok: boolean;
        message?: string;
        status?: string;
      }>(`/api/accounts/${id}/online`, {
        method: "POST",
        body: JSON.stringify({ online }),
      });
      setFeedback({
        tone: result.ok ? "success" : "error",
        text:
          result.message ||
          (online
              ? t("appFeedback.accountOnlineDone")
              : t("appFeedback.accountOfflineDone")),
      });
      return result.ok;
    } catch (exc) {
      setFeedback({
        tone: "error",
        text:
          exc instanceof Error
            ? exc.message
            : online
              ? t("appFeedback.accountOnlineFailed")
              : t("appFeedback.accountOfflineFailed"),
      });
      return false;
    } finally {
      await loadAccounts({
        setAccounts,
        setAccountTotal,
        setAccountsError,
        setAccountsLoading,
        cancelled: () => false,
      });
    }
  }

  async function toggleAccountMessageNotifications(
    id: number,
    enabled: boolean,
  ) {
    try {
      const result = await requestJson<{
        ok: boolean;
        message?: string;
        enabled?: boolean;
      }>(`/api/accounts/${id}/message-notifications`, {
        method: "POST",
        body: JSON.stringify({ enabled }),
      });
      setFeedback({
        tone: result.ok ? "success" : "error",
        text:
          result.message ||
          (enabled
            ? t("appFeedback.accountNotificationsEnabled")
            : t("appFeedback.accountNotificationsDisabled")),
      });
    } catch (exc) {
      const message =
        exc instanceof Error && exc.message !== "Failed to fetch"
          ? exc.message
          : t("appFeedback.accountNotificationsFailed", {
              action: enabled ? t("tasksConsole.enable") : t("tasksConsole.disable"),
            });
      setFeedback({ tone: "error", text: message });
    } finally {
      await loadAccounts({
        setAccounts,
        setAccountTotal,
        setAccountsError,
        setAccountsLoading,
        cancelled: () => false,
      });
    }
  }

  async function validateAccountRow(id: number) {
    setAccounts((current) =>
      current.map((account) =>
        account.id === id ? { ...account, status: "validating" } : account,
      ),
    );
    setFeedback({
      tone: "success",
      text: t("appFeedback.accountValidateStarted"),
    });
    const result = await requestJson<{
      ok: boolean;
      message?: string;
      status?: string;
    }>(`/api/accounts/${id}/validate`, { method: "POST" });
    setFeedback({
      tone: result.ok ? "success" : "error",
      text: result.message || t("appFeedback.accountValidateDone"),
    });
    await loadAccounts({
      setAccounts,
      setAccountTotal,
      setAccountsError,
      setAccountsLoading,
      cancelled: () => false,
    });
  }

  async function importSessionFiles() {
    if (!sessionImportDraft.directory.trim()) {
      setFeedback({ tone: "error", text: t("appFeedback.sessionDirectoryRequired") });
      return;
    }
    try {
      const result = await requestJson<{
        ok: boolean;
        message?: string;
        hardening?: SessionHardeningSummary | null;
      }>("/api/accounts/import-sessions", {
        method: "POST",
        body: JSON.stringify({
          directory: sessionImportDraft.directory,
          group_id: sessionImportDraft.group_id
            ? Number(sessionImportDraft.group_id)
            : null,
          api_profile_id: sessionImportDraft.api_profile_id
            ? Number(sessionImportDraft.api_profile_id)
            : null,
          api_source: "",
          proxy_id:
            sessionImportDraft.proxy_source === "inherit"
              ? null
              : sessionImportDraft.proxy_id
                ? Number(sessionImportDraft.proxy_id)
                : null,
          harden_after_import: sessionImportDraft.harden_after_import,
        }),
      });
      setSessionImportDialogOpen(false);
      setSessionImportDraft({
        directory: "",
        group_id: "",
        api_profile_id: "",
        proxy_source: "inherit",
        proxy_id: "",
        harden_after_import: false,
      });
      setFeedback({
        tone: result.hardening?.failed ? "error" : "success",
        text: result.hardening?.message || t("appFeedback.sessionImportDone"),
      });
      await loadAccounts({
        setAccounts,
        setAccountTotal,
        setAccountsError,
        setAccountsLoading,
        cancelled: () => false,
      });
      const groups = await loadJson<{ items: AccountGroup[] }>(
        "/api/account-groups",
      );
      setAccountGroups(groups.items);
    } catch (exc) {
      setFeedback({
        tone: "error",
        text: exc instanceof Error ? exc.message : t("appFeedback.sessionImportFailed"),
      });
    }
  }

  function openGroupEditor(group: AccountGroup) {
    setEditingGroupId(group.id);
    const proxy = proxies.find((item) => item.id === group.default_proxy_id);
    setGroupDraft({
      name: group.name,
      description: group.description,
      api_profile_id: group.api_profile_id ? String(group.api_profile_id) : "",
      default_proxy_source: !group.default_proxy_id
        ? "inherit"
        : proxy?.source_type === "subscription"
          ? "subscription"
          : "manual",
      default_proxy_id: group.default_proxy_id
        ? String(group.default_proxy_id)
        : "",
      risk_policy: group.risk_policy,
    });
    setGroupDialogOpen(true);
  }

  function openAccountEditor(account: Account) {
    setEditingAccountId(account.id);
    setSelectedGroupId(account.group_id);
    const proxy = proxies.find((item) => item.id === account.proxy_id);
    
    // Determine proxy_source and proxy_id
    // If proxy_id points to deleted proxy, reset to inherit
    let proxySource: "inherit" | "manual" | "subscription";
    let proxyId: string;
    
    if (!account.proxy_id || !proxy) {
      // No proxy assigned OR proxy deleted (stale reference)
      proxySource = "inherit";
      proxyId = "";
    } else {
      // Valid proxy exists
      proxySource = proxy.source_type === "subscription" ? "subscription" : "manual";
      proxyId = String(account.proxy_id);
    }
    
    setAccountDraft({
      phone: account.phone,
      display_name: account.display_name,
      group_id: account.group_id ? String(account.group_id) : "",
      api_profile_id: account.api_profile_id
        ? String(account.api_profile_id)
        : "",
      proxy_source: proxySource,
      proxy_id: proxyId,
      session_path: account.session_path || "",
    });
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
    if (!window.confirm(t("logs.confirmClear"))) return;
    await requestJson("/api/logs", { method: "DELETE" });
    await refreshLogs();
  }

  async function refreshProxies() {
    const data = await loadJson<{ items: ProxyRow[] }>("/api/proxies");
    setProxies(data.items);
  }

  async function refreshProxyRuntimeStatus() {
    const data = await loadJson<ProxyRuntimeStatus>(
      "/api/proxy-runtime/status",
    );
    setProxyRuntimeStatus(data);
  }

  async function refreshProxySubscriptions() {
    const data = await loadJson<{ items: ProxySubscriptionRow[] }>(
      "/api/proxy-subscriptions",
    );
    setProxySubscriptions(data.items);
    await refreshProxyRuntimeStatus();
    await refreshProxies();
  }

  async function restartProxyRuntimeNow() {
    const result = await requestJson<ProxyRuntimeStatus>(
      "/api/proxy-runtime/restart",
      { method: "POST" },
    );
    setProxyRuntimeStatus(result);
    showFeedback(
      result.ok ? "success" : "error",
      proxyStatusFeedbackText(
        result,
        result.running
          ? t("appFeedback.proxyRuntimeStarted")
          : t("appFeedback.proxyRuntimeRestarted"),
      ),
    );
    await refreshProxies();
  }

  async function stopProxyRuntimeNow() {
    const result = await requestJson<ProxyRuntimeStatus>(
      "/api/proxy-runtime/stop",
      { method: "POST" },
    );
    setProxyRuntimeStatus(result);
    showFeedback(
      result.ok ? "success" : "error",
      proxyStatusFeedbackText(result, t("appFeedback.proxyRuntimeStopped")),
    );
    await refreshProxies();
  }

  async function refreshProxySubscriptionsWithFeedback() {
    showProgress(t("appFeedback.subscriptionRefreshListProgress"));
    try {
      await refreshProxySubscriptions();
      showFeedback("success", t("appFeedback.subscriptionRefreshListDone"));
    } catch (exc) {
      showFeedback(
        "error",
        exc instanceof Error
          ? exc.message
          : t("appFeedback.subscriptionRefreshListFailed"),
      );
    }
  }

  async function refreshProxySubscriptionRow(id: number) {
    const target = proxySubscriptions.find((item) => item.id === id);
    showProgress(
      t("appFeedback.subscriptionRefreshing", { name: target?.name || id }),
    );
    try {
      const result = await requestJson<{ ok: boolean; message: string }>(
        `/api/proxy-subscriptions/${id}/refresh`,
        { method: "POST" },
      );
      showFeedback(
        result.ok ? "success" : "error",
        result.ok ? result.message : t("appFeedback.proxyRuntimeError"),
      );
      await refreshProxySubscriptions();
    } catch (exc) {
      showFeedback(
        "error",
        exc instanceof Error
          ? exc.message
          : t("appFeedback.subscriptionRefreshFailed"),
      );
    }
  }

  async function speedTestProxySubscriptionNodes(
    target: ProxySubscriptionRow,
    nodes: ProxySubscriptionNodePreview[],
    options?: {
      prefix?: string;
      subscriptionIndex?: number;
      subscriptionTotal?: number;
      progressOffset?: number;
      totalNodes?: number;
    },
  ) {
    let testedCount = 0;
    let successCount = 0;
    for (const node of nodes) {
      const currentNode = (options?.progressOffset ?? 0) + testedCount + 1;
      const totalNodes = options?.totalNodes ?? nodes.length;
      const prefix = options?.prefix || t("appFeedback.speedTestingAllPrefix");
      const subscriptionText = options?.subscriptionTotal
        ? ` ${options.subscriptionIndex}/${options.subscriptionTotal}`
        : "";
      showProgress(
        `${prefix}${subscriptionText} ${currentNode}/${totalNodes}: ${target.name} / ${node.name}`,
      );
      const result = await requestJson<{
        ok: boolean;
        message: string;
        node?: ProxySubscriptionNodePreview | null;
      }>(`/api/proxy-subscriptions/${target.id}/speed-test-node`, {
        method: "POST",
        body: JSON.stringify({
          node_key: subscriptionNodeKey(node),
          name: node.name || "",
          type: node.type || "",
          server: node.server || "",
          port: Number(node.port || 0),
          assigned_port: Number(node.assigned_port || 0),
          node_index: Number(node._node_index ?? 0),
        }),
      });
      if (!result.ok)
        throw new Error(result.message || t("appFeedback.nodeSpeedTestFailed"));
      testedCount += 1;
      if (result.node?.test_status === "ok") successCount += 1;
      await refreshProxySubscriptions();
    }
    return { testedCount, successCount };
  }

  async function speedTestProxySubscriptionRow(id: number) {
    const target = proxySubscriptions.find((item) => item.id === id);
    const visibleNodes = (
      (target?.nodes && target.nodes.length > 0
        ? target.nodes
        : target?.preview_nodes) || []
    ).filter((node) => Boolean(node.server) && Number(node.port || 0) > 0);
    if (!target || visibleNodes.length === 0) {
      showFeedback("error", t("appFeedback.noSpeedTestNodes"));
      return;
    }
    showProgress(
      t("appFeedback.speedTestingSubscription", {
        name: target.name,
        total: visibleNodes.length,
      }),
    );
    try {
      const result = await speedTestProxySubscriptionNodes(
        target,
        visibleNodes,
      );
      showFeedback(
        result.successCount === result.testedCount ? "success" : "error",
        t("appFeedback.speedTestDone", {
          success: result.successCount,
          total: result.testedCount,
        }),
      );
    } catch (exc) {
      showFeedback(
        "error",
        exc instanceof Error
          ? exc.message
          : t("appFeedback.subscriptionSpeedTestFailed"),
      );
      await refreshProxySubscriptions();
    }
  }

  async function speedTestAllProxySubscriptions() {
    const targets = proxySubscriptions
      .map((item) => ({
        item,
        nodes: (
          (item.nodes && item.nodes.length > 0
            ? item.nodes
            : item.preview_nodes) || []
        ).filter((node) => Boolean(node.server) && Number(node.port || 0) > 0),
      }))
      .filter(({ nodes }) => nodes.length > 0);
    const totalNodes = targets.reduce(
      (total, target) => total + target.nodes.length,
      0,
    );
    if (targets.length === 0 || totalNodes === 0) {
      showFeedback("error", t("appFeedback.noSpeedTestNodes"));
      return;
    }
    showProgress(t("appFeedback.speedTestingAll", { total: targets.length }));
    try {
      let successCount = 0;
      let testedNodeCount = 0;
      for (const [index, { item, nodes }] of targets.entries()) {
        try {
          const result = await speedTestProxySubscriptionNodes(item, nodes, {
            prefix: t("appFeedback.speedTestingAllPrefix"),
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
      const summary = t("appFeedback.allSpeedTestDone", {
        success: successCount,
        total: testedNodeCount || totalNodes,
      });
      showFeedback(
        successCount === (testedNodeCount || totalNodes) ? "success" : "error",
        summary,
      );
    } catch (exc) {
      showFeedback(
        "error",
        exc instanceof Error
          ? exc.message
          : t("appFeedback.allSpeedTestFailed"),
      );
    }
  }

  async function toggleProxySubscriptionEnabled(id: number, enabled: boolean) {
    const target = proxySubscriptions.find((item) => item.id === id);
    showProgress(
      t(
        enabled
          ? "appFeedback.enablingSubscription"
          : "appFeedback.disablingSubscription",
        { name: target?.name || id },
      ),
    );
    try {
      const result = await requestJson<{ ok: boolean; message: string }>(
        `/api/proxy-subscriptions/${id}/enabled`,
        { method: "POST", body: JSON.stringify({ enabled }) },
      );
      showFeedback(
        result.ok ? "success" : "error",
        result.ok ? result.message : t("appFeedback.proxyRuntimeError"),
      );
      await refreshProxySubscriptions();
    } catch (exc) {
      showFeedback(
        "error",
        exc instanceof Error
          ? exc.message
          : t("appFeedback.subscriptionToggleFailed"),
      );
    }
  }

  async function addProxy() {
    if (!proxyDraft.name.trim()) {
      setFeedback({ tone: "error", text: t("appFeedback.proxyNameRequired") });
      return;
    }
    if (!proxyDraft.proxy_host.trim()) {
      setFeedback({ tone: "error", text: t("appFeedback.proxyHostRequired") });
      return;
    }
    if (!proxyDraft.proxy_port.trim()) {
      setFeedback({ tone: "error", text: t("appFeedback.proxyPortRequired") });
      return;
    }
    if (proxyDraft.proxy_type === "mtproto" && !proxyDraft.secret.trim()) {
      setFeedback({
        tone: "error",
        text: t("appFeedback.mtprotoSecretRequired"),
      });
      return;
    }
    if (editingProxyId) {
      const target = proxies.find((proxy) => proxy.id === editingProxyId);
      if (target?.source_type === "subscription") {
        setFeedback({
          tone: "error",
          text: t("appFeedback.subscriptionProxyEditBlocked"),
        });
        return;
      }
    }
    try {
      const payload = {
        ...proxyDraft,
        proxy_port: Number(proxyDraft.proxy_port),
      };
      if (editingProxyId) {
        await requestJson(`/api/proxies/${editingProxyId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
      } else {
        await requestJson("/api/proxies", {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }
      setProxyDraft(EMPTY_PROXY_DRAFT);
      setEditingProxyId(null);
      setProxyDialogOpen(false);
      setFeedback({ tone: "success", text: t("appFeedback.proxySaved") });
      await refreshProxies();
    } catch (exc) {
      setFeedback({
        tone: "error",
        text:
          exc instanceof Error ? exc.message : t("appFeedback.proxySaveFailed"),
      });
    }
  }

  function openProxyEditor(proxy: ProxyRow) {
    setEditingProxyId(proxy.id);
    setProxyDraft({
      name: proxy.name,
      proxy_type: proxy.proxy_type === "mtproto" ? "mtproto" : "socks5",
      proxy_host: proxy.proxy_host,
      proxy_port: String(proxy.proxy_port || ""),
      username: proxy.username || "",
      password: proxy.password || "",
      secret: proxy.secret || "",
    });
    setProxyDialogOpen(true);
  }

  async function bulkImportProxies() {
    if (!proxyBulkText.trim()) {
      setFeedback({
        tone: "error",
        text: t("appFeedback.proxyImportTextRequired"),
      });
      return;
    }
    try {
      await requestJson("/api/proxies/bulk-import", {
        method: "POST",
        body: JSON.stringify({ text: proxyBulkText }),
      });
      setProxyBulkText("");
      setProxyBulkDialogOpen(false);
      setFeedback({
        tone: "success",
        text: t("appFeedback.proxyBulkImportDone"),
      });
      await refreshProxies();
    } catch (exc) {
      setFeedback({
        tone: "error",
        text:
          exc instanceof Error
            ? exc.message
            : t("appFeedback.proxyBulkImportFailed"),
      });
    }
  }

  async function testProxyRow(id: number) {
    const target = proxies.find((proxy) => proxy.id === id);
    setFeedback({
      tone: "success",
      text: t("appFeedback.proxyTesting", { name: target?.name || id }),
    });
    try {
      const result = await requestJson<{ ok: boolean; message: string }>(
        `/api/proxies/${id}/test`,
        { method: "POST" },
      );
      setFeedback({
        tone: result.ok ? "success" : "error",
        text: `${target?.name || id}: ${result.message}`,
      });
      await refreshProxies();
    } catch (exc) {
      setFeedback({
        tone: "error",
        text:
          exc instanceof Error ? exc.message : t("appFeedback.proxyTestFailed"),
      });
    }
  }

  async function toggleProxyEnabled(id: number, enabled: boolean) {
    const target = proxies.find((proxy) => proxy.id === id);
    if (target?.source_type === "subscription") {
      setFeedback({
        tone: "error",
        text: t("appFeedback.subscriptionProxyToggleBlocked"),
      });
      return;
    }
    await requestJson(`/api/proxies/${id}/enabled`, {
      method: "POST",
      body: JSON.stringify({ enabled }),
    });
    setFeedback({
      tone: "success",
      text: enabled
        ? t("appFeedback.proxyEnabled")
        : t("appFeedback.proxyDisabled"),
    });
    await refreshProxies();
  }

  async function bulkTestSelectedProxies() {
    const proxyIds = Array.from(selectedProxyIds);
    if (proxyIds.length === 0) return;
    let successCount = 0;
    for (const [index, proxyId] of proxyIds.entries()) {
      const target = proxies.find((proxy) => proxy.id === proxyId);
      setFeedback({
        tone: "success",
        text: t("appFeedback.proxyBatchTesting", {
          index: index + 1,
          total: proxyIds.length,
          name: target?.name || proxyId,
        }),
      });
      try {
        const result = await requestJson<{ ok: boolean; message: string }>(
          `/api/proxies/${proxyId}/test`,
          { method: "POST" },
        );
        if (result.ok) successCount += 1;
      } catch {
        // Keep going so the user gets a full batch result.
      }
    }
    setFeedback({
      tone: successCount === proxyIds.length ? "success" : "error",
      text: t("appFeedback.proxyBatchTestDone", {
        success: successCount,
        total: proxyIds.length,
      }),
    });
    await refreshProxies();
  }

  async function deleteProxyRow(id: number) {
    const target = proxies.find((proxy) => proxy.id === id);
    if (target?.source_type === "subscription") {
      setFeedback({
        tone: "error",
        text: t("appFeedback.subscriptionProxyDeleteBlocked"),
      });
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
    const subscriptionBacked = proxyIds.some(
      (proxyId) =>
        proxies.find((proxy) => proxy.id === proxyId)?.source_type ===
        "subscription",
    );
    if (subscriptionBacked) {
      setFeedback({
        tone: "error",
        text: t("appFeedback.subscriptionProxyBulkDeleteBlocked"),
      });
      return;
    }
    for (const proxyId of proxyIds) {
      await requestJson(`/api/proxies/${proxyId}`, { method: "DELETE" });
    }
    setSelectedProxyIds(new Set());
    setFeedback({
      tone: "success",
      text: t("appFeedback.proxiesDeleted", { count: proxyIds.length }),
    });
    await refreshProxies();
  }

  function confirmDeleteProxy(id: number) {
    setDeletingProxyId(id);
    setProxyDeleteDialogOpen(true);
  }

  async function saveProxySubscription() {
    if (!proxySubscriptionDraft.subscription_url.trim()) {
      setFeedback({
        tone: "error",
        text: t("appFeedback.subscriptionUrlRequired"),
      });
      return;
    }
    try {
      const payload = { ...proxySubscriptionDraft };
      if (editingProxySubscriptionId) {
        await requestJson(
          `/api/proxy-subscriptions/${editingProxySubscriptionId}`,
          { method: "PUT", body: JSON.stringify(payload) },
        );
      } else {
        await requestJson("/api/proxy-subscriptions", {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }
      setProxySubscriptionDraft(EMPTY_PROXY_SUBSCRIPTION_DRAFT);
      setEditingProxySubscriptionId(null);
      setProxySubscriptionDialogOpen(false);
      setFeedback({
        tone: "success",
        text: t("appFeedback.subscriptionSaved"),
      });
      await refreshProxySubscriptions();
    } catch (exc) {
      setFeedback({
        tone: "error",
        text: exc instanceof Error ? exc.message : t("appFeedback.subscriptionSaveFailed"),
      });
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
    setFeedback({ tone: "success", text: t("appFeedback.subscriptionDeleted") });
    await refreshProxySubscriptions();
  }

  function confirmDeleteProxySubscription(id: number) {
    setDeletingProxySubscriptionId(id);
  }

  async function saveSettingsDraft() {
    if (!settingsDraft) return;
    const data = await requestJson<Settings>("/api/settings", {
      method: "PUT",
      body: JSON.stringify(settingsDraft),
    });
    setSettings(data);
    setSettingsDraft(data);
    setLanguage(settingsLanguageDraft);
    setFeedback({ tone: "success", text: t("settings.saved") });
  }

  async function testAiSettingsDraft() {
    if (!settingsDraft || aiTesting) return;
    setAiTesting(true);
    try {
      const result = await requestJson<{
        ok: boolean;
        message?: string;
        sample?: string;
      }>("/api/settings/test-ai", {
        method: "POST",
        body: JSON.stringify(settingsDraft),
      });
      setFeedback({
        tone: result.ok ? "success" : "error",
        text:
          result.message ||
          (result.ok
            ? t("settings.aiTestSuccess")
            : t("settings.aiTestFailed")),
      });
    } catch (exc) {
      setFeedback({
        tone: "error",
        text: exc instanceof Error ? exc.message : t("settings.aiTestFailed"),
      });
    } finally {
      setAiTesting(false);
    }
  }

  async function refreshApiProfiles() {
    const data = await loadJson<{ items: ApiProfile[] }>("/api/api-profiles");
    setApiProfiles(data.items);
  }

  async function saveApiProfile() {
    if (
      !apiDraft.name.trim() ||
      !apiDraft.api_id.trim() ||
      !apiDraft.api_hash.trim()
    ) {
      setFeedback({ tone: "error", text: t("settings.apiRequired") });
      return;
    }
    try {
      if (editingApiProfileId) {
        await requestJson(`/api/api-profiles/${editingApiProfileId}`, {
          method: "PUT",
          body: JSON.stringify(apiDraft),
        });
      } else {
        await requestJson("/api/api-profiles", {
          method: "POST",
          body: JSON.stringify(apiDraft),
        });
      }
      setApiDraft({
        name: "",
        api_id: "",
        api_hash: "",
        device_model: "",
        system_version: "",
        app_version: "",
        lang_code: "",
        system_lang_code: "",
        lang_pack: "",
        description: "",
        is_default: false,
      });
      setEditingApiProfileId(null);
      setApiDialogOpen(false);
      await refreshApiProfiles();
      setFeedback({ tone: "success", text: t("appFeedback.apiProfileSaved") });
    } catch (exc) {
      setFeedback({
        tone: "error",
        text: exc instanceof Error ? exc.message : t("appFeedback.apiProfileSaveFailed"),
      });
    }
  }

  function openApiProfileEditor(profile: ApiProfile) {
    setEditingApiProfileId(profile.id);
    setApiDraft({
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
      is_default: Boolean(profile.is_default),
    });
    setApiDialogOpen(true);
  }

  async function deleteApiProfile(id: number) {
    await requestJson(`/api/api-profiles/${id}`, { method: "DELETE" });
    setDeletingApiProfileId(null);
    setApiDeleteDialogOpen(false);
    await refreshApiProfiles();
  }

  async function toggleApiProfileDefault(
    profile: ApiProfile,
    isDefault: boolean,
  ) {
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
      await requestJson(`/api/api-profiles/${profile.id}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      await refreshApiProfiles();
      setFeedback({
        tone: "success",
        text: isDefault
          ? t("settings.apiDefaultSet")
          : t("settings.apiDefaultUnset"),
      });
    } catch (exc) {
      setFeedback({
        tone: "error",
        text:
          exc instanceof Error ? exc.message : t("settings.apiDefaultFailed"),
      });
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
      setFeedback({ tone: "error", text: t("appFeedback.riskTemplateNameRequired") });
      return;
    }
    try {
      const toLimit = (value: string) =>
        Math.max(0, Math.trunc(Number(value) || 0));
      const payload = {
        name: riskDraft.name,
        hour: toLimit(riskDraft.hour),
        day: toLimit(riskDraft.day),
        dm_interval_seconds: toLimit(riskDraft.dm_interval_seconds),
        join_day: toLimit(riskDraft.join_day),
        gmsg_hour: toLimit(riskDraft.gmsg_hour),
        gmsg_day: toLimit(riskDraft.gmsg_day),
        cross_group_message_interval_seconds: toLimit(
          riskDraft.cross_group_message_interval_seconds,
        ),
        passive_reply_unlimited: riskDraft.passive_reply_unlimited,
        note: riskDraft.note,
        color: riskDraft.color,
      };
      if (editingRiskKey) {
        await requestJson(
          `/api/risk/templates/${encodeURIComponent(editingRiskKey)}`,
          { method: "PUT", body: JSON.stringify(payload) },
        );
      } else {
        await requestJson("/api/risk/templates", {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }
      setRiskDraft(EMPTY_RISK_DRAFT);
      setEditingRiskKey(null);
      setRiskDialogOpen(false);
      await refreshRiskTemplates();
      setFeedback({ tone: "success", text: t("appFeedback.riskTemplateSaved") });
    } catch (exc) {
      setFeedback({
        tone: "error",
        text: exc instanceof Error ? exc.message : t("appFeedback.riskTemplateSaveFailed"),
      });
    }
  }

  function openRiskEditor(item: RiskRow) {
    setEditingRiskKey(item.key);
    setRiskDraft({
      name: item.name,
      hour: String(item.hour),
      day: String(item.day),
      dm_interval_seconds: String(item.dm_interval_seconds || 0),
      join_day: String(item.join_day),
      gmsg_hour: String(item.gmsg_hour),
      gmsg_day: String(item.gmsg_day),
      cross_group_message_interval_seconds: String(
        item.cross_group_message_interval_seconds || 0,
      ),
      passive_reply_unlimited: Boolean(item.passive_reply_unlimited),
      note: item.note,
      color: item.color,
    });
    setRiskDialogOpen(true);
  }

  async function copyRiskTemplate(key: string) {
    await requestJson(`/api/risk/templates/${encodeURIComponent(key)}/copy`, {
      method: "POST",
    });
    await refreshRiskTemplates();
  }

  async function deleteRiskTemplate(key: string) {
    await requestJson(`/api/risk/templates/${encodeURIComponent(key)}`, {
      method: "DELETE",
    });
    setDeletingRiskKey(null);
    setRiskDeleteDialogOpen(false);
    await refreshRiskTemplates();
  }

  function confirmDeleteRiskTemplate(key: string) {
    setDeletingRiskKey(key);
    setRiskDeleteDialogOpen(true);
  }

  async function refreshKnowledgeBases() {
    const data = await loadJson<{ items: KnowledgeBase[] }>(
      "/api/knowledge-bases",
    );
    setKnowledgeBases(data.items);
  }

  function openKnowledgeBaseEditor(item: KnowledgeBase) {
    setEditingKnowledgeBaseId(item.id);
    setKnowledgeDraft({
      name: item.name,
      content: item.content,
      is_default: Boolean(item.is_default),
    });
    setKnowledgeDialogOpen(true);
  }

  async function saveKnowledgeBase() {
    if (!knowledgeDraft.name.trim()) {
      setFeedback({ tone: "error", text: t("knowledge.nameRequired") });
      return;
    }
    try {
      if (editingKnowledgeBaseId) {
        await requestJson(`/api/knowledge-bases/${editingKnowledgeBaseId}`, {
          method: "PUT",
          body: JSON.stringify(knowledgeDraft),
        });
      } else {
        await requestJson("/api/knowledge-bases", {
          method: "POST",
          body: JSON.stringify(knowledgeDraft),
        });
      }
      setKnowledgeDraft(EMPTY_KNOWLEDGE_BASE_DRAFT);
      setEditingKnowledgeBaseId(null);
      setKnowledgeDialogOpen(false);
      await refreshKnowledgeBases();
      setFeedback({ tone: "success", text: t("knowledge.saved") });
    } catch (exc) {
      setFeedback({
        tone: "error",
        text: exc instanceof Error ? exc.message : t("knowledge.saveFailed"),
      });
    }
  }

  async function copyKnowledgeBase(id: number) {
    await requestJson(`/api/knowledge-bases/${id}/copy`, { method: "POST" });
    await refreshKnowledgeBases();
  }

  async function setDefaultKnowledgeBase(id: number) {
    await requestJson(`/api/knowledge-bases/${id}/set-default`, {
      method: "POST",
    });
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

  const online = Boolean(health?.ok);
  const runningTaskCount = tasks.filter(
    (task) => task.status === "running",
  ).length;
  const pausedTaskCount = tasks.filter(
    (task) => task.status === "paused",
  ).length;
  const taskRuntimeStatus = t("status.taskRuntime", {
    running: runningTaskCount,
    paused: pausedTaskCount,
    total: tasks.length,
  });

  return (
    <FluentProvider theme={webLightTheme}>
      <main className="app-shell">
        <header
          className="title-bar"
          data-tauri-drag-region
          onMouseDown={handleTitleBarMouseDown}
        >
          <div className="drag-region" data-tauri-drag-region>
            <img
              className="brand-mark"
              src={starCoreLogo}
              alt={t("app.name")}
            />
            <div className="brand-copy" data-tauri-drag-region>
              <div className="brand-title-row" data-tauri-drag-region>
                <strong data-tauri-drag-region>{t("app.name")}</strong>
                <small className="brand-version" data-tauri-drag-region>
                  v{APP_VERSION}
                </small>
              </div>
              <span data-tauri-drag-region>{t("app.subtitle")}</span>
            </div>
            <nav className="top-nav" aria-label={t("nav.label")}>
              {PAGES.map((page) => (
                <Button
                  appearance={page.key === activePage ? "primary" : "subtle"}
                  className="nav-chip"
                  key={page.key}
                  shape="rounded"
                  onClick={() => setActivePage(page.key)}
                >
                  {t(page.labelKey)}
                </Button>
              ))}
            </nav>
            <div className="window-drag-surface" data-tauri-drag-region />
          </div>
          <div className="title-meta">
            {updateNotice.status !== "hidden" && (
              <button
                className="update-notice"
                disabled={updateNotice.status !== "available"}
                onClick={() => void installAppUpdate()}
                type="button"
              >
                {renderUpdateNoticeText(updateNotice, t)}
              </button>
            )}
          </div>
          <div className="window-controls">
            <button
              aria-label={t("window.minimize")}
              onClick={() => void minimizeWindow()}
            >
              -
            </button>
            <button
              aria-label={t("window.maximize")}
              onClick={() => void toggleMaximizeWindow()}
            >
              □
            </button>
            <button
              className="close-button"
              aria-label={t("window.close")}
              onClick={() => void closeWindow()}
            >
              x
            </button>
          </div>
        </header>
        <section className="content-shell">
          {activePage === "tasks" && (
            <TasksConsole
              conversations={taskConversations}
              unifiedReply={conversationPanel.unified}
              forwardRecords={forwardRecords}
              tasks={tasks}
              summary={summary}
              online={online}
              onAddActiveUserCollect={openNewActiveUserCollectTask}
              onAddAssetGroupMessage={openNewAssetGroupMessageTask}
              onAddGroupEngagement={openNewGroupEngagementTask}
              onAddBulkInvite={openNewBulkInviteTask}
              onAddBulkJoinGroups={openNewBulkJoinGroupsTask}
              onAddAccountNurture={openNewAccountNurtureTask}
              onAddMonitor={async () => {
                setEditingTaskId(null);
                setTaskDraft({
                  ...EMPTY_TASK_DRAFT,
                  category: "monitor",
                  behavior_mode: "dm",
                });
                setTaskDialogOpen(true);
                await ensureTaskDependenciesLoaded();
              }}
              onEdit={(task) =>
                task.category === "bulk_invite"
                  ? openBulkInviteTaskEditor(task)
                  : task.category === "bulk_join_groups"
                    ? openBulkJoinGroupsTaskEditor(task)
                  : task.category === "asset_group_message"
                    ? openAssetGroupMessageTaskEditor(task)
                  : task.category === "group_engagement"
                    ? openGroupEngagementTaskEditor(task)
                  : task.category === "group_message"
                    ? openGroupMessageTaskEditor(task)
                    : task.category === "active_user_collect"
                      ? openActiveUserCollectTaskEditor(task)
                      : task.category === "account_nurture"
                        ? openAccountNurtureTaskEditor(task)
                        : openTaskEditor(task)
              }
              onDelete={deleteTaskRow}
              onRefresh={refreshTasks}
              onSetStatus={changeTaskStatus}
              onShowFeedback={showFeedback}
            />
          )}
          {activePage === "customers" && (
            <CustomersView apiBase={API_BASE} onShowFeedback={showFeedback} />
          )}
          {activePage === "accounts" && (
            <AccountsView
              accounts={accounts}
              apiProfiles={apiProfiles}
              groups={accountGroups}
              proxies={proxies}
              selectedAccountIds={selectedAccountIds}
              selectedGroupId={selectedGroupId}
              total={accountTotal}
              loading={accountsLoading}
              error={accountsError}
              message={accountsMessage}
              onRefreshAccounts={async () => {
                await loadAccounts({
                  setAccounts,
                  setAccountTotal,
                  setAccountsError,
                  setAccountsLoading,
                  cancelled: () => false,
                });
              }}
              onSelectAccounts={setSelectedAccountIds}
              onSelectGroup={setSelectedGroupId}
              onAddGroup={() => {
                setEditingGroupId(null);
                setGroupDraft({
                  name: "",
                  description: "",
                  api_profile_id: "",
                  default_proxy_source: "inherit",
                  default_proxy_id: "",
                  risk_policy: "trusted",
                });
                setGroupDialogOpen(true);
              }}
              onEditGroup={openGroupEditor}
              onDeleteGroup={confirmDeleteGroup}
              onAddAccount={() => {
                setEditingAccountId(null);
                setAccountDraft({
                  ...EMPTY_ACCOUNT_DRAFT,
                  group_id: selectedGroupId ? String(selectedGroupId) : "",
                });
                setAccountDialogOpen(true);
              }}
              onLoginAddAccount={() => {
                setLoginAccountDraft({
                  ...EMPTY_LOGIN_ACCOUNT_DRAFT,
                  group_id: selectedGroupId ? String(selectedGroupId) : "",
                });
                setLoginAccountDialogOpen(true);
              }}
              onBulkAssignProxy={bulkAssignSelectedAccountProxies}
              onBulkDelete={bulkDeleteSelectedAccounts}
              onBulkMoveToGroup={bulkMoveSelectedAccountsToGroup}
              onBulkOffline={bulkOfflineSelectedAccounts}
              onBulkOnline={bulkOnlineSelectedAccounts}
              onBulkValidate={bulkValidateSelectedAccounts}
              onEditAccount={openAccountEditor}
              onDeleteAccount={confirmDeleteAccount}
              onImportSessions={() => {
                setSessionImportDraft({
                  directory: "",
                  group_id: "",
                  api_profile_id: "",
                  proxy_source: "inherit",
                  proxy_id: "",
                  harden_after_import: false,
                });
                setSessionImportDialogOpen(true);
              }}
              onToggleOnline={toggleAccountOnline}
              onToggleMessageNotifications={toggleAccountMessageNotifications}
              onValidate={validateAccountRow}
              onShowFeedback={showFeedback}
            />
          )}
          {activePage === "groups" && (
            <TgResourcesView
              accounts={accounts}
              apiBase={API_BASE}
              onShowFeedback={showFeedback}
            />
          )}
          {activePage === "proxies" && (
            <ProxiesView
              proxies={proxies}
              proxySubscriptions={proxySubscriptions}
              selectedProxyIds={selectedProxyIds}
              onSelectProxies={setSelectedProxyIds}
              onAdd={() => {
                setEditingProxyId(null);
                setProxyDraft(EMPTY_PROXY_DRAFT);
                setProxyDialogOpen(true);
              }}
              onBulkDelete={bulkDeleteSelectedProxies}
              onBulkImport={() => setProxyBulkDialogOpen(true)}
              onBulkTest={bulkTestSelectedProxies}
              onRefresh={refreshProxies}
              onRestartProxyRuntime={restartProxyRuntimeNow}
              onStopProxyRuntime={stopProxyRuntimeNow}
              onToggleEnabled={toggleProxyEnabled}
              onTest={testProxyRow}
              onDelete={confirmDeleteProxy}
              onEdit={openProxyEditor}
              onProxySubscriptionAdd={() => {
                setEditingProxySubscriptionId(null);
                setProxySubscriptionDraft(EMPTY_PROXY_SUBSCRIPTION_DRAFT);
                setProxySubscriptionDialogOpen(true);
              }}
              onProxySubscriptionDelete={confirmDeleteProxySubscription}
              onProxySubscriptionRefresh={refreshProxySubscriptionRow}
              onProxySubscriptionSpeedTest={speedTestProxySubscriptionRow}
              onProxySubscriptionSpeedTestAll={speedTestAllProxySubscriptions}
              onProxySubscriptionToggleEnabled={toggleProxySubscriptionEnabled}
            />
          )}
          {activePage === "knowledge" && (
            <KnowledgeView
              items={knowledgeBases}
              onAdd={() => {
                setEditingKnowledgeBaseId(null);
                setKnowledgeDraft(EMPTY_KNOWLEDGE_BASE_DRAFT);
                setKnowledgeDialogOpen(true);
              }}
              onCopy={copyKnowledgeBase}
              onDelete={confirmDeleteKnowledgeBase}
              onEdit={openKnowledgeBaseEditor}
              onSetDefault={setDefaultKnowledgeBase}
            />
          )}
          {activePage === "logs" && (
            <LogsView
              logs={logs}
              onClear={clearLogRows}
              onRefresh={refreshLogs}
            />
          )}
          {activePage === "settings" && (
            <SettingsViewClean
              aiTesting={aiTesting}
              apiBase={API_BASE}
              apiProfiles={apiProfiles}
              draft={settingsDraft}
              languageDraft={settingsLanguageDraft}
              riskTemplates={riskTemplates}
              onAddApi={() => {
                setEditingApiProfileId(null);
                setApiDraft({
                  name: "",
                  api_id: "",
                  api_hash: "",
                  device_model: "",
                  system_version: "",
                  app_version: "",
                  lang_code: "",
                  system_lang_code: "",
                  lang_pack: "",
                  description: "",
                  is_default: false,
                });
                setApiDialogOpen(true);
              }}
              onAddRisk={() => {
                setEditingRiskKey(null);
                setRiskDraft(EMPTY_RISK_DRAFT);
                setRiskDialogOpen(true);
              }}
              onChange={setSettingsDraft}
              onCopyRisk={copyRiskTemplate}
              onDeleteApi={confirmDeleteApiProfile}
              onDeleteRisk={confirmDeleteRiskTemplate}
              onEditApi={openApiProfileEditor}
              onEditRisk={openRiskEditor}
              onLanguageChange={setSettingsLanguageDraft}
              onSave={saveSettingsDraft}
              onShowFeedback={showFeedback}
              onTestAi={testAiSettingsDraft}
              onLicenseChanged={setLicense}
              onToggleApiDefault={toggleApiProfileDefault}
            />
          )}
        </section>
        <footer className="status-bar">
          <div className="status-summary">
            <span
              className={online ? "status-dot online" : "status-dot offline"}
            />
            {t("status.backend")}{" "}
            {online ? t("status.online") : t("status.offline")}
            <span className="status-separator" />
            {t("status.onlineAccounts", {
              count: summary?.online_account_count ?? 0,
            })}
            <span className="status-separator" />
            {taskRuntimeStatus}
            <span className="status-separator" />
            {renderProxyRuntimeSummary(proxyRuntimeStatus, t)}
            <span className="status-separator" />
            <span
              className={`status-license-chip status-license-${license?.plan || "free"}`}
              title={
                license?.expires_at
                  ? t("status.expiresAt", { date: license.expires_at })
                  : ""
              }
            >
              {license?.plan_label || t("status.freePlan")}
              {license?.days_remaining !== null &&
              license?.days_remaining !== undefined &&
              license.plan !== "free"
                ? ` · ${t("status.daysRemaining", { days: license.days_remaining })}`
                : ""}
            </span>
          </div>
          <div
            className={
              feedback?.tone === "error"
                ? "status-feedback error"
                : "status-feedback"
            }
          >
            {feedback?.text || t("status.waiting")}
          </div>
        </footer>
      </main>
      <AccountDialogsV2
        accountDraft={accountDraft}
        accountDeleteOpen={accountDeleteDialogOpen}
        accountEditing={Boolean(editingAccountId)}
        accountGroups={accountGroups}
        accountOpen={accountDialogOpen}
        apiProfiles={apiProfiles}
        feedback={feedback}
        groupDeleteOpen={groupDeleteDialogOpen}
        groupDraft={groupDraft}
        groupEditing={Boolean(editingGroupId)}
        groupOpen={groupDialogOpen}
        onAccountChange={setAccountDraft}
        onAccountSave={addAccount}
        onCloseAccount={() => setAccountDialogOpen(false)}
        onCloseAccountDelete={() => setAccountDeleteDialogOpen(false)}
        onCloseGroup={() => setGroupDialogOpen(false)}
        onCloseGroupDelete={() => setGroupDeleteDialogOpen(false)}
        onConfirmAccountDelete={() =>
          deletingAccountId && deleteAccountRow(deletingAccountId)
        }
        onConfirmGroupDelete={() =>
          deletingGroupId && deleteAccountGroupRow(deletingGroupId)
        }
        onGroupChange={setGroupDraft}
        onGroupSave={addAccountGroup}
        proxies={proxies}
        proxySubscriptions={proxySubscriptions}
        riskTemplates={riskTemplates}
      />
      <LoginAccountDialog
        accountGroups={accountGroups}
        apiProfiles={apiProfiles}
        onChange={setLoginAccountDraft}
        onClose={() => void closeLoginAccountDialog()}
        onConfirmCode={() => void confirmLoginAccountCode()}
        onConfirmPassword={() => void confirmLoginAccountPassword()}
        onResendCode={() => void resendLoginAccountCode()}
        onSave={() => void saveLoginAccount()}
        onStart={() => void startLoginAccount()}
        open={loginAccountDialogOpen}
        proxies={proxies}
        proxySubscriptions={proxySubscriptions}
        value={loginAccountDraft}
      />
      <TaskDialogShell
        accounts={accounts}
        accountGroups={accountGroups}
        apiBase={API_BASE}
        draft={taskDraft}
        editing={Boolean(editingTaskId)}
        knowledgeBases={knowledgeBases}
        taskId={editingTaskId}
        taskConversations={taskConversations}
        forwardRecords={forwardRecords}
        onChange={setTaskDraft}
        onClose={() => {
          if (!taskSaving && !taskStatusChanging) setTaskDialogOpen(false);
        }}
        onClosePreview={closeTaskPreview}
        onPreviewFirstReplies={previewTaskFirstReplies}
        previewError={taskPreviewError}
        previewItems={taskPreviewItems}
        previewLoading={taskPreviewLoading}
        previewOpen={taskPreviewOpen}
        refreshingGroupIndex={refreshingTaskGroupIndex}
        onRefreshTaskGroupSnapshot={refreshTaskGroupSnapshot}
        onSave={saveTask}
        onSetStatus={setMonitorTaskStatusFromDialog}
        open={taskDialogOpen}
        saving={taskSaving}
        starting={taskStarting}
        statusChanging={taskStatusChanging}
      />
      <ActiveUserCollectTaskDialog
        apiBase={API_BASE}
        accounts={accounts}
        accountGroups={accountGroups}
        editingTask={editingActiveUserCollectTask}
        saving={activeUserCollectTaskSaving}
        starting={activeUserCollectTaskStarting}
        statusChanging={activeUserCollectTaskStatusChanging}
        open={activeUserCollectTaskDialogOpen}
        onClose={() => {
          if (
            !activeUserCollectTaskSaving &&
            !activeUserCollectTaskStatusChanging
          ) {
            setActiveUserCollectTaskDialogOpen(false);
            setEditingActiveUserCollectTask(null);
          }
        }}
        onRefreshTaskGroupSnapshot={refreshGroupMessageSnapshot}
        onSave={(draft) => saveActiveUserCollectTask(draft, "draft")}
        onSaveAndStart={(draft) =>
          saveActiveUserCollectTask(draft, "running").then(() => undefined)
        }
        onSetStatus={setActiveUserCollectTaskStatusFromDialog}
      />
      <GroupMessageTaskDialog
        apiBase={API_BASE}
        accounts={accounts}
        accountGroups={accountGroups}
        editingTask={editingGroupMessageTask}
        knowledgeBases={knowledgeBases}
        records={groupMessageRecords}
        saving={groupMessageTaskSaving}
        starting={groupMessageTaskStarting}
        statusChanging={groupMessageTaskStatusChanging}
        open={groupMessageTaskDialogOpen}
        onClose={() => {
          if (!groupMessageTaskSaving && !groupMessageTaskStatusChanging) {
            setGroupMessageTaskDialogOpen(false);
            setEditingGroupMessageTask(null);
            setGroupMessageRecords([]);
          }
        }}
        onRefreshTaskGroupSnapshot={refreshGroupMessageSnapshot}
        onRetryFailedRecords={retryGroupMessageFailedRecords}
        onRetryRecord={retryGroupMessageRecord}
        onPreviewAi={previewGroupMessageAi}
        onSave={saveGroupMessageTask}
        onSetStatus={setGroupMessageTaskStatusFromDialog}
      />
      <AssetGroupMessageTaskDialog
        apiBase={API_BASE}
        accountGroups={accountGroups}
        editingTask={(editingAssetGroupMessageTask as Partial<AssetGroupMessageTaskPayload> | null) ?? assetSeed}
        onReuseConfirmed={(links) => {
          if (!editingAssetGroupMessageTask?.id || !links.length) return;
          resetAssetSync();
          setAssetSeed({name: editingAssetGroupMessageTask.name + " · 确认成功群",
            source_result_task_id: editingAssetGroupMessageTask.id, selected_group_links: links});
          setEditingAssetGroupMessageTask(null);
          setAssetGroupMessageRecords([]);
          setAssetGroupMessageActiveTab("config");
        }}
        knowledgeBases={knowledgeBases}
        records={assetGroupMessageRecords}
        saving={assetGroupMessageTaskSaving}
        starting={assetGroupMessageTaskStarting}
        restarting={assetGroupMessageTaskRestarting}
        statusChanging={assetGroupMessageTaskStatusChanging}
        activeTab={assetGroupMessageActiveTab}
        open={assetGroupMessageTaskDialogOpen}
        onClose={() => {
          if (!assetGroupMessageTaskSaving && !assetGroupMessageTaskStatusChanging) {
            resetAssetSync();
            setAssetGroupMessageTaskDialogOpen(false);
            setEditingAssetGroupMessageTask(null);
            setAssetGroupMessageRecords([]);
            setAssetGroupMessageActiveTab("config");
          }
        }}
        onSave={saveAssetGroupMessageTask}
        onSetStatus={setAssetGroupMessageTaskStatusFromDialog}
        onTabChange={setAssetGroupMessageActiveTab}
        onRefreshRecords={async () => {
          if (editingAssetGroupMessageTask?.id) {
            await refreshAssetSnapshot(editingAssetGroupMessageTask.id, true);
          }
        }}
      />
      <GroupEngagementTaskDialog
        apiBase={API_BASE}
        accounts={accounts}
        accountGroups={accountGroups}
        knowledgeBases={knowledgeBases}
        editingTask={editingGroupEngagementTask as unknown as Partial<GroupEngagementTaskPayload> | null}
        saving={groupEngagementTaskSaving}
        starting={groupEngagementTaskStarting}
        statusChanging={groupEngagementTaskStatusChanging}
        open={groupEngagementTaskDialogOpen}
        onClose={() => {
          if (!groupEngagementTaskSaving && !groupEngagementTaskStatusChanging) {
            setGroupEngagementTaskDialogOpen(false);
            setEditingGroupEngagementTask(null);
          }
        }}
        onSave={saveGroupEngagementTask}
        onSetStatus={setGroupEngagementTaskStatusFromDialog}
        onToggleAccountOnline={toggleAccountOnline}
        onRefreshAccounts={async () => {
          await loadAccounts({
            setAccounts,
            setAccountTotal,
            setAccountsError,
            setAccountsLoading,
            cancelled: () => false,
          });
        }}
      />
      <BulkInviteTaskDialog
        apiBase={API_BASE}
        accounts={accounts}
        accountGroups={accountGroups}
        editingTask={editingBulkInviteTask}
        saving={bulkInviteTaskSaving}
        starting={bulkInviteTaskStarting}
        statusChanging={bulkInviteTaskStatusChanging}
        open={bulkInviteTaskDialogOpen}
        onClose={() => {
          if (!bulkInviteTaskSaving && !bulkInviteTaskStatusChanging) {
            setBulkInviteTaskDialogOpen(false);
            setEditingBulkInviteTask(null);
          }
        }}
        onSave={saveBulkInviteTask}
        onSetStatus={setBulkInviteTaskStatusFromDialog}
      />
      <BulkJoinGroupsTaskDialog
        apiBase={API_BASE}
        accounts={accounts}
        accountGroups={accountGroups}
        editingTask={editingBulkJoinGroupsTask as Partial<BulkJoinGroupsTaskPayload> | null}
        saving={bulkJoinGroupsTaskSaving}
        starting={bulkJoinGroupsTaskStarting}
        statusChanging={bulkJoinGroupsTaskStatusChanging}
        resetRuntimeChanging={bulkJoinGroupsTaskResetting}
        open={bulkJoinGroupsTaskDialogOpen}
        onClose={() => {
          if (!bulkJoinGroupsTaskSaving && !bulkJoinGroupsTaskStatusChanging && !bulkJoinGroupsTaskResetting) {
            setBulkJoinGroupsTaskDialogOpen(false);
            setEditingBulkJoinGroupsTask(null);
          }
        }}
        onSave={saveBulkJoinGroupsTask}
        onSetStatus={setBulkJoinGroupsTaskStatusFromDialog}
        onResetRuntime={resetBulkJoinGroupsRuntimeFromDialog}
      />
      <AccountNurtureTaskDialog
        apiBase={API_BASE}
        open={accountNurtureTaskDialogOpen}
        accounts={accounts}
        accountGroups={accountGroups}
        tgResources={tgResources}
        editingTask={editingAccountNurtureTask}
        saving={accountNurtureTaskSaving}
        starting={accountNurtureTaskStarting}
        statusChanging={accountNurtureTaskStatusChanging}
        onClose={() => {
          if (!accountNurtureTaskSaving && !accountNurtureTaskStatusChanging) {
            setAccountNurtureTaskDialogOpen(false);
            setEditingAccountNurtureTask(null);
          }
        }}
        onSave={(draft) => saveAccountNurtureTask(draft, "draft")}
        onSaveAndStart={(draft) =>
          saveAccountNurtureTask(draft, "running").then(() => undefined)
        }
        onSetStatus={setAccountNurtureTaskStatusFromDialog}
      />
      <SessionImportDialogs
        accountGroups={accountGroups}
        apiProfiles={apiProfiles}
        open={sessionImportDialogOpen}
        onChange={setSessionImportDraft}
        onClose={() => setSessionImportDialogOpen(false)}
        onSave={importSessionFiles}
        proxies={proxies}
        proxySubscriptions={proxySubscriptions}
        value={sessionImportDraft}
      />
      <ProxyDialogs
        bulkOpen={proxyBulkDialogOpen}
        bulkText={proxyBulkText}
        deleteOpen={proxyDeleteDialogOpen}
        draft={proxyDraft}
        editing={Boolean(editingProxyId)}
        feedback={feedback}
        onBulkChange={setProxyBulkText}
        onBulkSave={bulkImportProxies}
        onChange={setProxyDraft}
        onCloseBulk={() => setProxyBulkDialogOpen(false)}
        onCloseDelete={() => setProxyDeleteDialogOpen(false)}
        onCloseProxy={() => setProxyDialogOpen(false)}
        onConfirmDelete={() =>
          deletingProxyId && deleteProxyRow(deletingProxyId)
        }
        onSave={addProxy}
        proxyOpen={proxyDialogOpen}
      />
      <ProxySubscriptionDialogs
        draft={proxySubscriptionDraft}
        editing={Boolean(editingProxySubscriptionId)}
        onChange={setProxySubscriptionDraft}
        onClose={() => {
          setProxySubscriptionDialogOpen(false);
          setEditingProxySubscriptionId(null);
        }}
        onSave={saveProxySubscription}
        open={proxySubscriptionDialogOpen}
      />
      <Dialog
        open={bulkInviteWarmupDialog.open}
        onOpenChange={(_, data) => {
          if (!data.open) closeBulkInviteWarmupDialog("cancel");
        }}
      >
        <DialogSurface>
          <DialogBody>
            <DialogTitle>
              {bulkInviteWarmupDialog.mode === "proxy_preflight"
                ? t("appFeedback.proxyPreflightTitle")
                : bulkInviteWarmupDialog.errorMessage
                  ? t("appFeedback.proxyWarmupIncompleteTitle")
                  : t("appFeedback.proxyWarmupTitle")}
            </DialogTitle>
            <DialogContent>
              {bulkInviteWarmupDialog.mode === "proxy_preflight" ? (
                <div className="dialog-stack">
                  <p className="error-text bulk-invite-start-warning">
                    {t("appFeedback.proxyPreflightInvalidAccounts", {
                      invalid: bulkInviteWarmupDialog.invalidProxyAccounts,
                      total: bulkInviteWarmupDialog.totalAccounts,
                    })}
                  </p>
                  <p className="error-text bulk-invite-start-warning">
                    {t("appFeedback.proxyPreflightWarning")}
                  </p>
                  {Object.keys(bulkInviteWarmupDialog.reasonCounts).length >
                  0 ? (
                    <p>
                      {t("appFeedback.proxyPreflightReasons", {
                        reasons: Object.entries(
                          bulkInviteWarmupDialog.reasonCounts,
                        )
                          .map(([reason, count]) =>
                            t("appFeedback.proxyPreflightReasonItem", {
                              reason,
                              count,
                            }),
                          )
                          .join("; "),
                      })}
                    </p>
                  ) : null}
                  <p>{t("appFeedback.proxyPreflightSuggestion")}</p>
                </div>
              ) : (
                <div className="dialog-stack">
                  <p>
                    {bulkInviteWarmupDialog.errorMessage
                      ? t("appFeedback.proxyWarmupIncomplete", {
                          message: bulkInviteWarmupDialog.errorMessage,
                        })
                      : t("appFeedback.proxyWarmupPrompt", {
                          name:
                            bulkInviteWarmupDialog.taskName ||
                            t("appFeedback.bulkInviteTaskName"),
                        })}
                  </p>
                  <p>{t("appFeedback.proxyWarmupBenefit")}</p>
                  <p>{t("appFeedback.proxyWarmupScope")}</p>
                </div>
              )}
            </DialogContent>
            <DialogActions>
              {bulkInviteWarmupDialog.mode === "proxy_preflight" ? (
                <>
                  <Button
                    appearance="primary"
                    onClick={() => closeBulkInviteWarmupDialog("cancel")}
                  >
                    {t("appFeedback.cancelStart")}
                  </Button>
                  <Button
                    onClick={() => closeBulkInviteWarmupDialog("continue")}
                  >
                    {t("appFeedback.continueAnyway")}
                  </Button>
                </>
              ) : (
                <>
                  <Button onClick={() => closeBulkInviteWarmupDialog("cancel")}>
                    {t("appFeedback.cancelStart")}
                  </Button>
                  <Button onClick={() => closeBulkInviteWarmupDialog("direct")}>
                    {bulkInviteWarmupDialog.errorMessage
                      ? t("appFeedback.startAnyway")
                      : t("appFeedback.startDirectly")}
                  </Button>
                  <Button
                    appearance="primary"
                    className="bulk-invite-start-dialog-button"
                    onClick={() => closeBulkInviteWarmupDialog("warmup")}
                  >
                    {bulkInviteWarmupDialog.errorMessage
                      ? t("appFeedback.retest")
                      : t("appFeedback.testThenStart")}
                  </Button>
                </>
              )}
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={Boolean(deletingProxySubscriptionId)} onOpenChange={(_, data) => !data.open && setDeletingProxySubscriptionId(null)}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{t("appFeedback.deleteSubscriptionTitle")}</DialogTitle>
            <DialogContent>
              {t("appFeedback.deleteSubscriptionConfirm")}
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setDeletingProxySubscriptionId(null)}>
                {t("common.cancel")}
              </Button>
              <Button
                appearance="primary"
                onClick={() =>
                  deletingProxySubscriptionId &&
                  deleteProxySubscription(deletingProxySubscriptionId)
                }
              >
                {t("common.delete")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <RiskDialogs
        deleteOpen={riskDeleteDialogOpen}
        draft={riskDraft}
        editing={Boolean(editingRiskKey)}
        onChange={setRiskDraft}
        onCloseDelete={() => setRiskDeleteDialogOpen(false)}
        onCloseTemplate={() => setRiskDialogOpen(false)}
        onConfirmDelete={() =>
          deletingRiskKey && deleteRiskTemplate(deletingRiskKey)
        }
        onSave={saveRiskTemplate}
        templateOpen={riskDialogOpen}
      />
      <KnowledgeBaseDialogs
        deleteOpen={knowledgeDeleteDialogOpen}
        draft={knowledgeDraft}
        editing={Boolean(editingKnowledgeBaseId)}
        onChange={setKnowledgeDraft}
        onCloseDelete={() => setKnowledgeDeleteDialogOpen(false)}
        onCloseEditor={() => setKnowledgeDialogOpen(false)}
        onConfirmDelete={() =>
          deletingKnowledgeBaseId &&
          deleteKnowledgeBase(deletingKnowledgeBaseId)
        }
        onSave={saveKnowledgeBase}
        open={knowledgeDialogOpen}
      />
      <ApiProfileDialogs
        deleteOpen={apiDeleteDialogOpen}
        draft={apiDraft}
        editing={Boolean(editingApiProfileId)}
        onChange={setApiDraft}
        onCloseDelete={() => setApiDeleteDialogOpen(false)}
        onCloseProfile={() => setApiDialogOpen(false)}
        onConfirmDelete={() =>
          deletingApiProfileId && deleteApiProfile(deletingApiProfileId)
        }
        onSave={saveApiProfile}
        profileOpen={apiDialogOpen}
      />
    </FluentProvider>
  );
}

async function loadAccounts({
  setAccounts,
  setAccountTotal,
  setAccountsError,
  setAccountsLoading,
  cancelled,
}: {
  setAccounts: (accounts: Account[]) => void;
  setAccountTotal: (total: number) => void;
  setAccountsError: (error: string) => void;
  setAccountsLoading: (loading: boolean) => void;
  cancelled: () => boolean;
}) {
  setAccountsLoading(true);
  setAccountsError("");
  try {
    const response = await fetch(`${API_BASE}/api/accounts`);
    if (!response.ok) throw new Error("Unable to load accounts");
    const data = (await response.json()) as AccountsResponse;
    if (!cancelled()) {
      setAccounts(data.items);
      setAccountTotal(data.total);
    }
  } catch (exc) {
    if (!cancelled()) {
      setAccounts([]);
      setAccountTotal(0);
      setAccountsError(
        exc instanceof Error ? exc.message : "Unable to load accounts",
      );
    }
  } finally {
    if (!cancelled()) setAccountsLoading(false);
  }
}

async function loadJson<T>(path: string): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`);
  if (!response.ok) throw new Error(`Unable to load ${path}`);
  return (await response.json()) as T;
}

function formatApiFeedbackText(value: unknown, fallback: string): string {
  const text = formatApiMessageValue(value);
  if (!text || text === "[object Object]") return fallback;
  return text;
}

function formatApiMessageValue(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  if (value instanceof Error) {
    return formatApiMessageValue(value.message);
  }
  if (typeof value === "string") {
    const text = value.trim();
    return text && text !== "[object Object]" ? text : null;
  }
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) {
    const text = value
      .map((item) => formatApiMessageValue(item))
      .filter((item): item is string => Boolean(item))
      .join("；");
    return text || null;
  }
  if (typeof value === "object") {
    const record = value as Record<string, unknown>;
    for (const key of ["message", "detail", "error", "reason", "msg", "errors"]) {
      const text = formatApiMessageValue(record[key]);
      if (text) return text;
    }
    const text = Object.entries(record)
      .map(([key, item]) => {
        const itemText = formatApiMessageValue(item);
        return itemText ? `${key}: ${itemText}` : "";
      })
      .filter(Boolean)
      .join("；");
    return text || null;
  }
  return null;
}

function revokeObjectUrl(url: string) {
  if (url.startsWith("blob:")) {
    window.URL.revokeObjectURL(url);
  }
}

function dataUrlToFile(dataUrl: string, filename: string): File {
  const [header, payload = ""] = dataUrl.split(",", 2);
  const mime = header.match(/data:(.*?);base64/)?.[1] || "image/jpeg";
  const binary = atob(payload);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1)
    bytes[index] = binary.charCodeAt(index);
  return new File([bytes], filename, { type: mime, lastModified: Date.now() });
}

function randomLetters(length: number) {
  const alphabet = "abcdefghijklmnopqrstuvwxyz";
  return Array.from(
    { length: Math.max(1, length) },
    () => alphabet[Math.floor(Math.random() * alphabet.length)],
  ).join("");
}

function randomDigits(length: number) {
  return Array.from({ length: Math.max(1, length) }, () =>
    String(Math.floor(Math.random() * 10)),
  ).join("");
}

function phoneLastFour(account: Account) {
  const digits = String(account.phone || "").replace(/\D/g, "");
  return (digits.slice(-4) || String(account.id).slice(-4)).padStart(4, "0");
}

function normalizeTelegramUsername(value: string) {
  let username = value
    .trim()
    .replace(/^@+/, "")
    .replace(/\s+/g, "_")
    .replace(/[^A-Za-z0-9_]/g, "_")
    .replace(/_+/g, "_")
    .replace(/^_+|_+$/g, "");
  if (!/^[A-Za-z]/.test(username)) username = `u_${username}`;
  if (username.length < 5)
    username = `${username}${randomLetters(5 - username.length)}`;
  return username.slice(0, 32);
}

function nameToUsernamePart(value: string) {
  const spaced = value.trim().replace(/\s+/g, "_");
  const converted = pinyin(spaced, {
    toneType: "none",
    type: "array",
    nonZh: "consecutive",
  }).join("");
  return normalizeTelegramUsername(
    converted || spaced || `user_${randomLetters(4)}`,
  );
}

function buildBulkUsername(
  account: Account,
  profile: AccountProfile | null,
  rule: BulkUsernameRule,
  prefixLength: number,
  sequenceStart: number,
  randomDigitLength: number,
  index: number,
) {
  const prefix = randomLetters(prefixLength);
  if (rule === "random_prefix_sequence")
    return normalizeTelegramUsername(`${prefix}${sequenceStart + index}`);
  if (rule === "random_prefix_phone")
    return normalizeTelegramUsername(`${prefix}${phoneLastFour(account)}`);
  if (rule === "random_prefix_digits")
    return normalizeTelegramUsername(
      `${prefix}${randomDigits(randomDigitLength)}`,
    );
  const name =
    profile?.full_name ||
    account.display_name ||
    account.phone ||
    `user${account.id}`;
  return normalizeTelegramUsername(
    `${nameToUsernamePart(name)}${phoneLastFour(account)}`,
  );
}

function emptyBulkProgress(message = ""): BulkProgress {
  return {
    running: false,
    total: 0,
    done: 0,
    success: 0,
    failed: 0,
    current: "",
    message,
    errors: [],
  };
}

function accountLabel(
  account: Account,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  return (
    account.display_name ||
    account.phone ||
    t("accounts.fallbackAccount", { id: account.id })
  );
}

async function requestJson<T>(path: string, init: RequestInit): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("content-type"))
    headers.set("content-type", "application/json");
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  } catch (exc) {
    throw new Error(
      exc instanceof Error ? exc.message : `Request failed ${path}`,
    );
  }
  if (!response.ok) {
    let message = `Request failed ${path}`;
    try {
      const payload = (await response.json()) as {
        message?: unknown;
        detail?: unknown;
      };
      message = formatApiFeedbackText(payload.message ?? payload.detail, message);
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

function BackendBadge({
  online,
  error,
  health,
}: {
  online: boolean;
  error: string;
  health: Health | null;
}) {
  const { t } = useI18n();
  return (
    <div className={online ? "backend-badge online" : "backend-badge offline"}>
      <strong>
        {online ? t("backendBadge.online") : t("backendBadge.offline")}
      </strong>
      <span>
        {online
          ? `${health?.app ?? "API"} · v${health?.version ?? "0.1.0"}`
          : error || t("backendBadge.waiting")}
      </span>
    </div>
  );
}

function PlayTaskIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="currentColor"
      height="22"
      viewBox="0 0 24 24"
      width="22"
    >
      <path d="M8 5.5v13l10-6.5z" />
    </svg>
  );
}

function StopTaskIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="currentColor"
      height="18"
      viewBox="0 0 24 24"
      width="18"
    >
      <rect height="12" rx="2" width="12" x="6" y="6" />
    </svg>
  );
}

function EditTaskIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="22"
      viewBox="0 0 24 24"
      width="22"
    >
      <path d="M4 20l4.2-1 9.1-9.1-3.2-3.2L5 15.8 4 20z" fill="currentColor" />
      <path
        d="M13.1 5.9l3.2 3.2"
        stroke="#fff"
        strokeLinecap="round"
        strokeWidth="1.2"
      />
    </svg>
  );
}

function DeleteTaskIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="22"
      viewBox="0 0 24 24"
      width="22"
    >
      <path
        d="M7 8h10"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="2"
      />
      <path
        d="M9 8V6.5h6V8"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="2"
      />
      <path
        d="M8.5 8.5v9a1 1 0 0 0 1 1h5a1 1 0 0 0 1-1v-9"
        stroke="currentColor"
        strokeWidth="2"
      />
      <path
        d="M10.5 11v5M13.5 11v5"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="2"
      />
    </svg>
  );
}

function CopyTaskIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="18"
      viewBox="0 0 24 24"
      width="18"
    >
      <rect
        height="12"
        rx="2"
        stroke="currentColor"
        strokeWidth="1.8"
        width="10"
        x="8"
        y="8"
      />
      <path
        d="M6 16H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v1"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
    </svg>
  );
}

function ChatAiIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="18"
      viewBox="0 0 24 24"
      width="18"
    >
      <rect
        height="10"
        rx="3"
        width="12"
        x="6"
        y="8"
        stroke="currentColor"
        strokeWidth="1.8"
      />
      <path
        d="M9 8V6.8A3 3 0 0 1 12 4a3 3 0 0 1 3 2.8V8"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <circle cx="10" cy="13" fill="currentColor" r="1.1" />
      <circle cx="14" cy="13" fill="currentColor" r="1.1" />
      <path
        d="M10 16c.6.5 1.2.8 2 .8s1.4-.3 2-.8"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.6"
      />
    </svg>
  );
}

function ChatManualIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="18"
      viewBox="0 0 24 24"
      width="18"
    >
      <path
        d="M12 12a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z"
        stroke="currentColor"
        strokeWidth="1.8"
      />
      <path
        d="M5.5 19a6.5 6.5 0 0 1 13 0"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <path
        d="M18.5 9.5a2.5 2.5 0 0 1 0 5"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
    </svg>
  );
}

function ChatSendIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="18"
      viewBox="0 0 24 24"
      width="18"
    >
      <path
        d="M20 4 9 15"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
      <path
        d="m20 4-7 16-3.5-6.5L3 10 20 4Z"
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
    </svg>
  );
}

function BellOnIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="16"
      viewBox="0 0 24 24"
      width="16"
    >
      <path
        d="M12 4a4 4 0 0 1 4 4v2.6c0 .8.2 1.6.7 2.3l1.1 1.6a1 1 0 0 1-.8 1.5H7a1 1 0 0 1-.8-1.5l1.1-1.6c.5-.7.7-1.5.7-2.3V8a4 4 0 0 1 4-4Z"
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
      <path
        d="M9.8 18a2.4 2.4 0 0 0 4.4 0"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
    </svg>
  );
}

function BellOffIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="16"
      viewBox="0 0 24 24"
      width="16"
    >
      <path
        d="M5 5 19 19"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <path
        d="M15.5 16H7a1 1 0 0 1-.8-1.5l1.1-1.6c.5-.7.7-1.5.7-2.3V8a4 4 0 0 1 6.8-2.8"
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
      <path
        d="M16 11.5c0 .5.2 1 .5 1.5l1.3 1.9a1 1 0 0 1-.8 1.6h-1.8"
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
      <path
        d="M9.8 18a2.4 2.4 0 0 0 4.4 0"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
    </svg>
  );
}

function MessageInboxIcon({ enabled }: { enabled: boolean }) {
  return enabled ? <BellOnIcon /> : <BellOffIcon />;
}

function displayConversationGroup(item: TaskConversation | null) {
  if (!item) return "-";
  return (
    (item.source_group_name || "").trim() ||
    (item.source_group_link || "").trim() ||
    "-"
  );
}

function displayConversationAccount(
  item: TaskConversation | null,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  if (!item) return "-";
  const phone = (item.account_phone || "").trim();
  return phone || (item.account_id ? t("accounts.fallbackAccount", { id: item.account_id }) : "-");
}

function formatChatConsoleText(
  text: string,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  const trimmed = text.trim();
  const mappedText = {
    人工回复已发送: t("tasksConsole.manualReplySent"),
    固定回复已发送: t("fixedReply.sent"),
    "已收到新消息，间隔内不重复回复": t("fixedReply.throttled"),
    "AI 回复已发送": t("tasksConsole.aiReplySent"),
    接收消息已开启: t("tasksConsole.notificationsOn"),
    接收消息已关闭: t("tasksConsole.notificationsOff"),
    人工完成验证: t("tasksConsole.manualVerificationDone"),
    "人工完成验证 / Manual verification completed": t("tasksConsole.manualVerificationDone"),
    "系统确认账号已恢复发言权限 / Send permission restored": t("tasksConsole.permissionRestored"),
    "系统确认账号已入群 / Group membership confirmed": t("tasksConsole.permissionRestored"),
    人工确认已加入: t("tasksConsole.manualJoinConfirmed"),
    "人工确认已加入 / Manual join confirmed": t("tasksConsole.manualJoinConfirmed"),
    "我已手动完成验证 / I handled verification manually": t("tasksConsole.manualVerificationDone"),
    人工发送验证回答: t("tasksConsole.manualVerificationAnswerSent"),
    "人工发送验证回答 / Manual verification answer sent": t("tasksConsole.manualVerificationAnswerSent"),
    当前验证类型需人工处理: t("tasksConsole.verificationNeedsManual"),
    当前验证类型不支持自动处理: t("tasksConsole.verificationUnsupported"),
    等待人工完成验证: t("tasksConsole.waitingManualVerification"),
  }[trimmed];
  if (mappedText) return mappedText;

  return text.replace(/^\[图片[:：]\s*(.+)]$/gm, (_, name: string) =>
    t("tasksConsole.imageMessage", { name }),
  );
}

function formatVerificationMediaUnavailable(
  item: VerificationMedia,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  const reason = String(item.reason || "").trim();
  const reasonText = reason
    ? reason === "media_too_large"
      ? "media too large"
      : reason === "media_unavailable"
        ? "media unavailable"
        : reason
    : "media unavailable";
  const details = [reasonText, item.mime || "", item.size ? `${item.size} bytes` : ""]
    .filter(Boolean)
    .join(" · ");
  return `${t("tasksConsole.verificationMediaUnavailable")} (${details})`;
}

function formatConversationTitle(
  title: string,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  return title.replace(/^群组验证(?=\s*-|$)/, t("tasksConsole.groupVerification"));
}

function TestProxyIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="22"
      viewBox="0 0 24 24"
      width="22"
    >
      <path
        d="M4.5 12a7.5 7.5 0 0 1 12.8-5.3"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <path
        d="M17.5 5.5v4h-4"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
      <path
        d="M19.5 12a7.5 7.5 0 0 1-12.8 5.3"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <path
        d="M6.5 18.5v-4h4"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
    </svg>
  );
}

function WifiProxyIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="22"
      viewBox="0 0 24 24"
      width="22"
    >
      <path
        d="M5 9.5a11 11 0 0 1 14 0"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <path
        d="M8 12.5a6.5 6.5 0 0 1 8 0"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <path
        d="M10.8 15.6a2.3 2.3 0 0 1 2.4 0"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <circle cx="12" cy="18" fill="currentColor" r="1.3" />
    </svg>
  );
}

function CollapseChevronIcon({ collapsed }: { collapsed: boolean }) {
  return (
    <svg
      aria-hidden="true"
      className={collapsed ? "collapse-chevron collapsed" : "collapse-chevron"}
      fill="none"
      height="20"
      viewBox="0 0 20 20"
      width="20"
    >
      <path
        d="m5.5 7.5 4.5 4.5 4.5-4.5"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
    </svg>
  );
}

function TasksConsole({
  conversations,
  unifiedReply,
  forwardRecords,
  tasks,
  summary,
  online,
  onAddActiveUserCollect,
  onAddAssetGroupMessage,
  onAddGroupEngagement,
  onAddBulkInvite,
  onAddBulkJoinGroups,
  onAddAccountNurture,
  onAddMonitor,
  onEdit,
  onDelete,
  onRefresh,
  onSetStatus,
  onShowFeedback,
}: {
  conversations: TaskConversation[];
  unifiedReply?: UnifiedReplyStatus;
  forwardRecords: ForwardRecord[];
  tasks: TaskRow[];
  summary: Summary | null;
  online: boolean;
  onAddActiveUserCollect: () => Promise<void> | void;
  onAddAssetGroupMessage: () => Promise<void> | void;
  onAddGroupEngagement: () => Promise<void> | void;
  onAddBulkInvite: () => Promise<void> | void;
  onAddBulkJoinGroups: () => Promise<void> | void;
  onAddAccountNurture: () => Promise<void> | void;
  onAddMonitor: () => Promise<void> | void;
  onEdit: (task: TaskRow) => Promise<void> | void;
  onDelete: (id: number) => Promise<void> | void;
  onRefresh: () => Promise<void>;
  onSetStatus: (id: number, status: string) => Promise<void>;
  onShowFeedback: (tone: "success" | "error", text: string) => void;
}) {
  void forwardRecords;
  const { language, t } = useI18n();
  const [leftTab, setLeftTab] = useState<"running" | "draft">("running");
  const [selectedConversationId, setSelectedConversationId] = useState<
    number | null
  >(null);
  const [messageDraft, setMessageDraft] = useState("");
  const [messages, setMessages] = useState<TaskMessage[]>([]);
  const [conversationFilter, setConversationFilter] = useState("all");
  const [messageSending, setMessageSending] = useState(false);
  const [sendFailures, setSendFailures] = useState<Record<number, {
    message: string; retryAt: number; uncertain: boolean;
  }>>({});
  const [sendFeedbackNow, setSendFeedbackNow] = useState(Date.now());
  const [imageDraft, setImageDraft] = useState<ChatImageDraft | null>(null);
  const [modeSwitching, setModeSwitching] = useState(false);
  const [notificationUpdatingId, setNotificationUpdatingId] = useState<
    number | null
  >(null);
  const [taskStatusUpdating, setTaskStatusUpdating] = useState<{
    id: number;
    status: string;
  } | null>(null);
  const [openingTaskDialog, setOpeningTaskDialog] = useState(false);
  const openingTaskDialogRef = useRef(false);
  const [
    selectedConversationMessagesVersion,
    setSelectedConversationMessagesVersion,
  ] = useState(0);
  const [conversationMenu, setConversationMenu] = useState<{
    id: number;
    x: number;
    y: number;
  } | null>(null);
  const [deleteConversationConfirmOpen, setDeleteConversationConfirmOpen] =
    useState(false);
  const [clearConversationsConfirmOpen, setClearConversationsConfirmOpen] =
    useState(false);
  const [conversationToDelete, setConversationToDelete] = useState<
    number | null
  >(null);
  const [taskToDelete, setTaskToDelete] = useState<TaskRow | null>(null);
  const messagesRef = useRef<HTMLDivElement | null>(null);
  const imageInputRef = useRef<HTMLInputElement | null>(null);
  const activeConversationRef = useRef<number | null>(null);
  const messageRequestRef = useRef(0);
  const messageSendTokenRef = useRef<symbol | null>(null);
  const conversationDraftsRef = useRef<Record<number, { text: string; image: ChatImageDraft | null }>>({});

  const runningTasks = tasks.filter((task) => task.status !== "draft");
  const draftTasks = tasks.filter((task) => task.status === "draft");
  const visibleTasks = leftTab === "running" ? runningTasks : draftTasks;
  const filteredConversations = conversations.filter((item) =>
    conversationFilter === "all" ? true : item.status === conversationFilter,
  );
  const selectedConversation =
    filteredConversations.find((item) => item.id === selectedConversationId) ??
    filteredConversations[0] ??
    null;
  const conversationStatus = selectedConversation?.status || "waiting";
  activeConversationRef.current = selectedConversation?.id ?? null;
  const peerUsername = (selectedConversation?.target_username || "").trim().replace(/^@+/, "");
  const isAiMode = conversationStatus === "ai";
  const isCompletedMode = conversationStatus === "completed";
  const canCompose =
    Boolean(selectedConversation) && !isAiMode && !isCompletedMode;
  const sendFailure = selectedConversation ? sendFailures[selectedConversation.id] : undefined;
  const retryInSeconds = sendFailure ? Math.max(0, Math.ceil((sendFailure.retryAt - sendFeedbackNow) / 1000)) : 0;
  const canSend =
    canCompose &&
    (Boolean(messageDraft.trim()) || Boolean(imageDraft)) &&
    !messageSending &&
    !modeSwitching &&
    retryInSeconds === 0;
  const isAiTyping =
    isAiMode && /输入中|正在输入|typing/i.test(selectedConversation?.reason || "");
  const labelSeparator = language === "zh-CN" ? "：" : ": ";

  useEffect(() => {
    if (!selectedConversation && filteredConversations.length > 0)
      setSelectedConversationId(filteredConversations[0].id);
    if (
      selectedConversationId &&
      !filteredConversations.some((item) => item.id === selectedConversationId)
    )
      setSelectedConversationId(filteredConversations[0]?.id ?? null);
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
    setMessages([]);
    const savedDraft = selectedConversation ? conversationDraftsRef.current[selectedConversation.id] : undefined;
    setMessageDraft(savedDraft?.text || "");
    setImageDraft(savedDraft?.image || null);
    setMessageSending(false);
    setModeSwitching(false);
    messageSendTokenRef.current = null;
  }, [selectedConversation?.id]);

  useEffect(() => {
    if (!sendFailure?.retryAt) return;
    setSendFeedbackNow(Date.now());
    const timer = window.setInterval(() => setSendFeedbackNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [selectedConversation?.id, sendFailure?.retryAt]);

  useEffect(() => {
    const conversationId = selectedConversation?.id;
    if (!conversationId) return;
    let cancelled = false;
    let timer: number | undefined;
    async function refreshMessages() {
      const requestId = ++messageRequestRef.current;
      try {
        if (messageSendTokenRef.current) return;
        const data = await loadJson<{ items: TaskMessage[] }>(
          `/api/tasks/conversations/${conversationId}/messages`,
        );
        if (!cancelled && requestId === messageRequestRef.current && activeConversationRef.current === conversationId) {
          setMessages(data.items);
        }
      } catch {
        // Keep the last good transcript through a transient refresh failure.
      } finally {
        if (!cancelled) timer = window.setTimeout(refreshMessages, 1500);
      }
    }
    void refreshMessages();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [selectedConversation?.id, selectedConversationMessagesVersion]);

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
    if (!selectedConversation || !canSend || messageSendTokenRef.current) return;
    const conversationId = selectedConversation.id;
    const draft = messageDraft;
    const image = imageDraft;
    const token = Symbol("message-send");
    messageSendTokenRef.current = token;
    ++messageRequestRef.current;
    setMessageSending(true);
    try {
      // Verification chats must retain their own answer/permission flow, including images.
      const endpoint = selectedConversation.status === "pending_verification"
        ? `/api/verification/conversations/${conversationId}/answer`
        : `/api/tasks/conversations/${conversationId}/messages`;
      const result = await requestJson<{ ok: boolean; message?: string; retry_after_seconds?: number }>(endpoint, {
        method: "POST",
        body: JSON.stringify({
          text: draft.trim(),
          image_data_url: image?.dataUrl || "",
          image_name: image?.name || "",
          image_mime: image?.mime || "",
        }),
      });
      if (!result.ok) {
        const message = result.message || t("tasksConsole.sendFailed");
        const secondsMatch = message.match(/(\d+)\s*(?:秒|seconds?)/i);
        const seconds = Math.max(0, Number(result.retry_after_seconds ?? secondsMatch?.[1] ?? 0) || 0);
        setSendFeedbackNow(Date.now());
        setSendFailures((current) => ({ ...current, [conversationId]: { message, retryAt: seconds ? Date.now() + seconds * 1000 : 0, uncertain: false } }));
        onShowFeedback("error", `${t("tasksConsole.messageNotSent")}：${message}`);
        void onRefresh().catch(() => {});
        return;
      }
      setSendFailures((current) => {
        const next = { ...current };
        delete next[conversationId];
        return next;
      });
      const saved = conversationDraftsRef.current[conversationId];
      if (saved) conversationDraftsRef.current[conversationId] = {
        text: saved.text === draft ? "" : saved.text,
        image: saved.image === image ? null : saved.image,
      };
      if (activeConversationRef.current === conversationId) {
        setMessageDraft((current) => current === draft ? "" : current);
        setImageDraft((current) => current === image ? null : current);
        setSelectedConversationMessagesVersion((current) => current + 1);
      }
      onShowFeedback("success", t("tasksConsole.messageSent"));
      // A failed sidebar refresh must not misreport an already delivered message as failed.
      void onRefresh().catch(() => onShowFeedback("error", t("tasksConsole.sentRefreshFailed")));
    } catch (error) {
      const message = error instanceof Error ? error.message : t("tasksConsole.sendFailed");
      setSendFailures((current) => ({ ...current, [conversationId]: { message, retryAt: 0, uncertain: true } }));
      onShowFeedback("error", t("tasksConsole.sendStatusUnknown"));
    } finally {
      if (messageSendTokenRef.current === token) {
        messageSendTokenRef.current = null;
        setMessageSending(false);
      }
    }
  }

  async function copyPeerUsername() {
    if (!peerUsername) return;
    try {
      await navigator.clipboard.writeText(`@${peerUsername}`);
      onShowFeedback("success", t("tasksConsole.usernameCopied"));
    } catch {
      onShowFeedback("error", t("tasksConsole.usernameCopyFailed"));
    }
  }

  function handleMessageKeyDown(event: ReactKeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    if (canSend) void sendMessage();
  }

  function handleImageChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    const conversationId = activeConversationRef.current;
    const reader = new FileReader();
    reader.onload = () => {
      const result = typeof reader.result === "string" ? reader.result : "";
      if (!result) return;
      const image = {
        name: file.name,
        mime: file.type || "image/*",
        dataUrl: result,
      };
      if (conversationId) {
        const saved = conversationDraftsRef.current[conversationId];
        conversationDraftsRef.current[conversationId] = { text: saved?.text || "", image };
        if (activeConversationRef.current === conversationId) setImageDraft(image);
      }
    };
    reader.readAsDataURL(file);
  }

  async function handleVerificationButtonClick(
    conversationId: number,
    buttonIndex: number,
  ) {
    try {
      const result = await requestJson<{ ok: boolean; message: string; open_in_browser?: boolean; url?: string }>(
        `/api/verification/conversations/${conversationId}/click-button`,
        {
          method: "POST",
          body: JSON.stringify({ button_index: buttonIndex }),
        },
      );

      if (result.ok) {
        // Handle browser opening for URL auth buttons
        if (result.open_in_browser && result.url) {
          try {
            // Try Tauri shell API first, fallback to window.open for webview mode
            if (typeof open === 'function') {
              await open(result.url);
            } else {
              window.open(result.url, '_blank');
            }
            onShowFeedback(
              "success",
              "✓ 已打开浏览器，请在浏览器中完成验证",
            );
          } catch (browserErr) {
            // Fallback to window.open if Tauri API fails
            try {
              window.open(result.url, '_blank');
              onShowFeedback(
                "success",
                "✓ 已打开浏览器，请在浏览器中完成验证",
              );
            } catch (fallbackErr) {
              onShowFeedback(
                "error",
                `浏览器打开失败：${browserErr instanceof Error ? browserErr.message : String(browserErr)}`,
              );
            }
          }
        } else {
          onShowFeedback(
            "success",
            result.message || t("tasksConsole.verificationDone"),
          );
        }
        
        await onRefresh();
        const data = await loadJson<{ items: TaskMessage[] }>(
          `/api/tasks/conversations/${conversationId}/messages`,
        );
        setMessages(data.items);
      } else {
        onShowFeedback(
          "error",
          result.message || t("tasksConsole.verificationFailed"),
        );
      }
    } catch (exc) {
      const message =
        exc instanceof Error && exc.message !== "Failed to fetch"
          ? exc.message
          : t("tasksConsole.backendVerificationFailed");
      onShowFeedback("error", message);
    }
  }

  async function handleBotVerificationControl(
    conversationId: number,
    messageId: string | undefined,
    controlIndex: number,
  ) {
    const numericMessageId = Number(String(messageId || "").replace(/^bot:/, ""));
    if (!Number.isFinite(numericMessageId) || numericMessageId <= 0) {
      onShowFeedback("error", t("tasksConsole.verificationFailed"));
      return;
    }
    try {
      const result = await requestJson<{ ok: boolean; message: string; open_in_browser?: boolean; url?: string }>(
        `/api/verification/conversations/${conversationId}/bot-action`,
        {
          method: "POST",
          body: JSON.stringify({
            message_id: numericMessageId,
            control_index: controlIndex,
          }),
        },
      );
      if (result.ok) {
        // Handle browser opening for URL auth buttons
        if (result.open_in_browser && result.url) {
          try {
            // Try Tauri shell API first, fallback to window.open for webview mode
            if (typeof open === 'function') {
              await open(result.url);
            } else {
              window.open(result.url, '_blank');
            }
            onShowFeedback(
              "success",
              "✓ 已打开浏览器，请在浏览器中完成验证",
            );
          } catch (browserErr) {
            // Fallback to window.open if Tauri API fails
            try {
              window.open(result.url, '_blank');
              onShowFeedback(
                "success",
                "✓ 已打开浏览器，请在浏览器中完成验证",
              );
            } catch (fallbackErr) {
              onShowFeedback(
                "error",
                `浏览器打开失败：${browserErr instanceof Error ? browserErr.message : String(browserErr)}`,
              );
            }
          }
        } else {
          onShowFeedback("success", result.message || t("tasksConsole.botActionSent"));
        }
        
        await onRefresh();
        const data = await loadJson<{ items: TaskMessage[] }>(
          `/api/tasks/conversations/${conversationId}/messages`,
        );
        setMessages(data.items);
      } else {
        onShowFeedback("error", result.message || t("tasksConsole.verificationFailed"));
      }
    } catch (exc) {
      const message =
        exc instanceof Error && exc.message !== "Failed to fetch"
          ? exc.message
          : t("tasksConsole.backendVerificationFailed");
      onShowFeedback("error", message);
    }
  }

  async function handleVerificationPermissionCheck(conversationId: number) {
    try {
      const result = await requestJson<{ ok: boolean; message: string }>(
        `/api/verification/conversations/${conversationId}/manual-complete`,
        { method: "POST" },
      );
      if (result.ok) {
        onShowFeedback(
          "success",
          result.message || t("tasksConsole.verificationDone"),
        );
        await onRefresh();
        const data = await loadJson<{ items: TaskMessage[] }>(
          `/api/tasks/conversations/${conversationId}/messages`,
        );
        setMessages(data.items);
      } else {
        onShowFeedback(
          "error",
          result.message || t("tasksConsole.verificationFailed"),
        );
      }
    } catch (exc) {
      const message =
        exc instanceof Error && exc.message !== "Failed to fetch"
          ? exc.message
          : t("tasksConsole.backendVerificationFailed");
      onShowFeedback("error", message);
    }
  }

  async function setConversationMode(status: string) {
    if (!selectedConversation) return;
    setModeSwitching(true);
    try {
      await requestJson(
        `/api/tasks/conversations/${selectedConversation.id}/status`,
        { method: "POST", body: JSON.stringify({ status }) },
      );
      if (status === "ai") {
        setMessageDraft("");
        setImageDraft(null);
      }
      await onRefresh();
      const data = await loadJson<{ items: TaskMessage[] }>(
        `/api/tasks/conversations/${selectedConversation.id}/messages`,
      );
      setMessages(data.items);
    } finally {
      setModeSwitching(false);
    }
  }

  async function setConversationNotifications(
    conversationId: number,
    enabled: boolean,
  ) {
    setNotificationUpdatingId(conversationId);
    try {
      const result = await requestJson<{
        ok: boolean;
        enabled: boolean;
        message?: string;
      }>(`/api/tasks/conversations/${conversationId}/notifications`, {
        method: "POST",
        body: JSON.stringify({ enabled }),
      });
      onShowFeedback(
        result.ok ? "success" : "error",
        result.message ||
          (enabled
            ? t("tasksConsole.notificationsOn")
            : t("tasksConsole.notificationsOff")),
      );
      await onRefresh();
      if (selectedConversation?.id === conversationId)
        setSelectedConversationMessagesVersion((current) => current + 1);
    } catch (exc) {
      const message =
        exc instanceof Error && exc.message !== "Failed to fetch"
          ? exc.message
          : t("tasksConsole.backendNotificationsFailed", {
              action: enabled
                ? t("tasksConsole.enable")
                : t("tasksConsole.disable"),
            });
      onShowFeedback("error", message);
    } finally {
      setNotificationUpdatingId(null);
    }
  }

  async function removeConversation(conversationId: number) {
    setConversationMenu(null);
    setDeleteConversationConfirmOpen(false);
    await requestJson(`/api/tasks/conversations/${conversationId}`, {
      method: "DELETE",
    });
    if (selectedConversationId === conversationId) {
      const nextConversation =
        filteredConversations.find((item) => item.id !== conversationId) ??
        null;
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
      onShowFeedback("success", t("tasksConsole.conversationsCleared"));
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error
          ? exc.message
          : t("tasksConsole.clearConversationsFailed"),
      );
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
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("tasksConsole.deleteTaskFailed"),
      );
    }
  }

  async function updateTaskStatus(task: TaskRow, status: string) {
    if (taskStatusUpdating) return;
    const actionText =
      status === "running"
        ? t("common.start")
        : status === "stopped"
          ? t("common.stop")
          : t("tasksConsole.switching");
    setTaskStatusUpdating({ id: task.id, status });
    onShowFeedback(
      "success",
      t("tasksConsole.taskActioning", { name: task.name, action: actionText }),
    );
    try {
      await onSetStatus(task.id, status);
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error
          ? exc.message
          : t("tasksConsole.taskActionFailed", { action: actionText }),
      );
    } finally {
      setTaskStatusUpdating((current) =>
        current?.id === task.id ? null : current,
      );
    }
  }

  async function openTaskDialog(action: () => Promise<void> | void) {
    if (openingTaskDialogRef.current) return;
    openingTaskDialogRef.current = true;
    setOpeningTaskDialog(true);
    try {
      await action();
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("tasksConsole.taskLoadFailed"),
      );
    } finally {
      openingTaskDialogRef.current = false;
      setOpeningTaskDialog(false);
    }
  }

  function renderCreateTaskMenu() {
    return (
      <Menu>
        <MenuTrigger disableButtonEnhancement>
          <Button appearance="primary" disabled={openingTaskDialog}>
            {openingTaskDialog ? `${t("tasksConsole.pleaseWait")}...` : `${t("tasksConsole.newTask")} ▾`}
          </Button>
        </MenuTrigger>
        <MenuPopover>
          <MenuList>
            <MenuItem disabled={openingTaskDialog} onClick={() => void openTaskDialog(onAddMonitor)}>
              {t("tasksConsole.monitorTask")}
            </MenuItem>
            <MenuItem disabled={openingTaskDialog} onClick={() => void openTaskDialog(onAddActiveUserCollect)}>
              {t("tasksConsole.collectContacts")}
            </MenuItem>
            <MenuItem disabled={openingTaskDialog} onClick={() => void openTaskDialog(onAddAssetGroupMessage)}>
              批量群组信息
            </MenuItem>
            <MenuItem disabled={openingTaskDialog} onClick={() => void openTaskDialog(onAddGroupEngagement)}>
              AI 群组互动
            </MenuItem>
            <MenuItem disabled={openingTaskDialog} onClick={() => void openTaskDialog(onAddBulkInvite)}>
              {t("tasksConsole.bulkInvite")}
            </MenuItem>
            <MenuItem disabled={openingTaskDialog} onClick={() => void openTaskDialog(onAddBulkJoinGroups)}>
              批量加群
            </MenuItem>
            <MenuItem disabled={openingTaskDialog} onClick={() => void openTaskDialog(onAddAccountNurture)}>
              {t("tasksConsole.accountNurture")}
            </MenuItem>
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
            <h2>{t("tasksConsole.title")}</h2>
          </div>
          <div className="icon-actions">{renderCreateTaskMenu()}</div>
        </div>
        <TabList
          className="pretty-tabs"
          selectedValue={leftTab}
          onTabSelect={(_, data) =>
            setLeftTab(data.value as "running" | "draft")
          }
        >
          <Tab id="tasks-running" value="running">
            {t("tasksConsole.runningTasks")}
          </Tab>
          <Tab id="tasks-draft" value="draft">
            {t("tasksConsole.taskDrafts")}
          </Tab>
        </TabList>
        <div className="task-card-list">
          {visibleTasks.length === 0 ? (
            <div className="empty-state">{t("tasksConsole.emptyTasks")}</div>
          ) : (
            visibleTasks.map((task) => {
              const isUpdating = taskStatusUpdating?.id === task.id;
              const pendingStatus = taskStatusUpdating?.status;
              const isStopping =
                task.status === "stopping" ||
                (isUpdating && pendingStatus === "stopped");
              const taskMeta = formatTaskMeta(task, t);
              const taskRuntime = isUpdating
                ? `${pendingStatus === "running" ? t("tasksConsole.starting") : t("tasksConsole.stopping")}，${t("tasksConsole.pleaseWait")}`
                : formatTaskRuntimeSummary(task, t);
              return (
                <TaskCard
                  actions={
                    <div className="task-card-actions">
                      {task.status === "running" ||
                      task.status === "stopping" ? (
                        <button
                          className="task-icon-button stop"
                          disabled={isUpdating || task.status === "stopping"}
                          onClick={() => void updateTaskStatus(task, "stopped")}
                          title={
                            isStopping
                              ? `${t("tasksConsole.stopping")}...`
                              : t("common.stop")
                          }
                          type="button"
                        >
                          {isStopping ? (
                            <span className="task-action-pending-text">{t("tasksConsole.stopPendingShort")}</span>
                          ) : (
                            <StopTaskIcon />
                          )}
                        </button>
                      ) : (
                        <button
                          className="task-icon-button play"
                          disabled={isUpdating}
                          onClick={() => void updateTaskStatus(task, "running")}
                          title={
                            isUpdating
                              ? `${t("tasksConsole.starting")}...`
                              : t("common.start")
                          }
                          type="button"
                        >
                          {isUpdating && pendingStatus === "running" ? (
                            <span className="task-action-pending-text">{t("tasksConsole.startPendingShort")}</span>
                          ) : (
                            <PlayTaskIcon />
                          )}
                        </button>
                      )}
                      <button
                        className="task-icon-button edit"
                        disabled={
                          openingTaskDialog || isUpdating || task.status === "stopping"
                        }
                        onClick={() => void openTaskDialog(() => onEdit(task))}
                        title={
                          openingTaskDialog
                            ? `${t("tasksConsole.pleaseWait")}...`
                            : isUpdating || task.status === "stopping"
                            ? t("tasksConsole.switchingState")
                            : t("common.edit")
                        }
                        type="button"
                      >
                        <EditTaskIcon />
                      </button>
                      <button
                        className="task-icon-button delete"
                        disabled={isUpdating || task.status === "stopping"}
                        onClick={() => confirmDeleteTask(task)}
                        title={
                          isUpdating || task.status === "stopping"
                            ? t("tasksConsole.switchingState")
                            : t("common.delete")
                        }
                        type="button"
                      >
                        <DeleteTaskIcon />
                      </button>
                    </div>
                  }
                  content={
                    task.category === "bulk_invite" ? (
                      <BulkInviteTaskCardContent
                        task={task}
                        meta={taskMeta}
                        runtime={formatTaskRuntime(task.runtime_seconds || 0)}
                      />
                    ) : undefined
                  }
                  key={task.id}
                  meta={taskMeta}
                  metaClassName={getTaskTypeClassName(task)}
                  runtime={taskRuntime}
                  status={isUpdating ? "starting" : task.status}
                  title={formatTaskCardTitle(task, t)}
                />
              );
            })
          )}
        </div>
      </section>

      <section className="right-tabs chat-only-panel">
        <div className="chat-shell">
          <aside className="conversation-list">
            <div className="chat-list-header">
              <select
                className="chat-filter-select"
                value={conversationFilter}
                onChange={(event) => setConversationFilter(event.target.value)}
              >
                <option value="all">{t("tasksConsole.allStatus")}</option>
                <option value="waiting">
                  {t("tasksConsole.waitingReply")}
                </option>
                <option value="ai">{t("tasksConsole.aiChatting")}</option>
                <option value="manual">
                  {t("tasksConsole.manualHandoff")}
                </option>
                <option value="pending_verification">
                  {t("tasksConsole.pendingVerification")}
                </option>
                <option value="completed">{t("tasksConsole.completed")}</option>
                <option value="exception">{t("tasksConsole.exception")}</option>
              </select>
            </div>
            {filteredConversations.length === 0 ? (
              <div className="empty-state">
                {t("tasksConsole.emptyConversations")}
              </div>
            ) : (
              filteredConversations.map((item) => (
                <ConversationCard
                  key={item.id}
                  notificationsEnabled={Boolean(item.notifications_enabled)}
                  notificationsLoading={notificationUpdatingId === item.id}
                  onContextMenu={(event) =>
                    setConversationMenu({
                      id: item.id,
                      x: event.clientX,
                      y: event.clientY,
                    })
                  }
                  onClick={() => setSelectedConversationId(item.id)}
                  onToggleNotifications={() =>
                    void setConversationNotifications(
                      item.id,
                      !Boolean(item.notifications_enabled),
                    )
                  }
                  selected={selectedConversation?.id === item.id}
                  status={item.fixed_reply_active && ["manual", "ai", "waiting"].includes(item.status)
                    ? (unifiedReply?.enabled ? "unified" : "fixed") : item.status}
                  title={
                    formatConversationTitle(
                      item.target_display_name ||
                        item.task_name ||
                        t("tasksConsole.conversation"),
                      t,
                    )
                  }
                  meta={
                    (item.reason ? formatChatConsoleText(item.reason, t) : "") ||
                    item.task_name ||
                    t("tasksConsole.waitingReply")
                  }
                />
              ))
            )}
            {conversationMenu ? (
              <div
                className="conversation-context-menu"
                style={{ left: conversationMenu.x, top: conversationMenu.y }}
                onClick={(event) => event.stopPropagation()}
                role="menu"
              >
                <button
                  className="danger"
                  onClick={() => confirmDeleteConversation(conversationMenu.id)}
                  role="menuitem"
                  type="button"
                >
                  {t("tasksConsole.deleteConversation")}
                </button>
                <button
                  className="danger"
                  onClick={confirmClearAllConversations}
                  role="menuitem"
                  type="button"
                >
                  {t("tasksConsole.clearConversationList")}
                </button>
              </div>
            ) : null}
          </aside>
          <section className={sendFailure ? "chat-main has-send-feedback" : "chat-main"}>
            <header className="chat-header">
              <div className="avatar">{t("tasksConsole.chatAvatar")}</div>
              <div className="chat-header-copy">
                <h2>
                  {formatConversationTitle(
                    selectedConversation?.target_display_name ||
                      t("tasksConsole.chooseConversation"),
                    t,
                  )}
                </h2>
                <p className={/^固定回复(未发送|状态待确认)/.test(selectedConversation?.reason || "") ? "fixed-reply-warning" : undefined}>
                  {(selectedConversation?.reason
                    ? formatChatConsoleText(selectedConversation.reason, t)
                    : "") ||
                    t("tasksConsole.chatSubtitle")}
                </p>
              </div>
              <FixedReplyControl
                accountId={selectedConversation?.account_id}
                unified={unifiedReply}
                enabled={selectedConversation?.fixed_reply_enabled}
                active={selectedConversation?.fixed_reply_active}
                load={loadJson}
                request={requestJson}
                refresh={onRefresh}
                feedback={onShowFeedback}
              />
              {!selectedConversation?.fixed_reply_active || !["manual", "ai", "waiting"].includes(conversationStatus) ? (
                <span className="status-pill">
                  {selectedConversation?.status
                    ? formatConversationStatus(selectedConversation.status, t)
                    : t("tasksConsole.directMessagePending")}
                </span>
              ) : null}
            </header>
            <div className="chat-meta-bar">
              {peerUsername ? (
                <button
                  className="meta-chip meta-chip-action"
                  type="button"
                  onClick={() => void copyPeerUsername()}
                  title={t("tasksConsole.copyUsername", { username: `@${peerUsername}` })}
                >
                  {t("tasksConsole.peerUsername")}{labelSeparator}@{peerUsername}
                </button>
              ) : (
                <span className="meta-chip" title={t("tasksConsole.noUsernameHint")}>
                  {t("tasksConsole.peerUsername")}{labelSeparator}{t("tasksConsole.noUsername")}
                </span>
              )}
              <span className="meta-chip">
                {t("tasksConsole.task")}{labelSeparator}
                {selectedConversation?.task_name || t("tasksConsole.unlinked")}
              </span>
              <span className="meta-chip">
                {t("tasksConsole.chatAccount")}{labelSeparator}
                {displayConversationAccount(selectedConversation, t)}
              </span>
              <span className="meta-chip">
                {t("tasksConsole.updatedAt")}{labelSeparator}
                {selectedConversation?.updated_at || "-"}
              </span>
              <span className="meta-chip">
                {t("tasksConsole.triggerKeyword")}{labelSeparator}
                {selectedConversation?.hit_keyword || "-"}
              </span>
              <span className="meta-chip">
                {t("tasksConsole.sourceGroup")}{labelSeparator}
                {displayConversationGroup(selectedConversation)}
              </span>
            </div>
            <div className="chat-messages" ref={messagesRef}>
              {messages.length === 0 ? (
                <div className="message-bubble incoming">
                  {t("tasksConsole.emptyMessages")}
                </div>
              ) : (
                messages.map((message) => {
                  // 验证消息特殊渲染
                  if (
                    message.role === "system" &&
                    (message.verification_buttons || message.verification_media)
                  ) {
                    let buttons: VerificationButton[] = [];
                    let mediaItems: VerificationMedia[] = [];
                    try {
                      buttons = message.verification_buttons
                        ? JSON.parse(message.verification_buttons)
                        : [];
                    } catch {}
                    try {
                      mediaItems = message.verification_media
                        ? JSON.parse(message.verification_media)
                        : [];
                    } catch {}
                    const hasJoinConfirmFlow = buttons.some(
                      (button) => button.action_hint === "join_channel",
                    ) && buttons.some(
                      (button) => button.action_hint === "confirm_joined",
                    );
                    const isBotMessage = String(message.tg_message_id || "").startsWith("bot:") ||
                      buttons.some((button) =>
                        String(button.action_hint || "").startsWith("bot_") ||
                        button.action_hint === "url_auth" ||
                        button.action_hint === "unsupported_bot_url" ||
                        button.action_hint === "unsupported_bot_control" ||
                        isBotStartVerificationButton(button),
                      );

                    return (
                      <div
                        className="message-bubble verification"
                        key={message.id}
                      >
                        <div className="verification-header">
                          {isBotMessage
                            ? `🤖 ${t("tasksConsole.botVerification")}`
                            : `🔐 ${t("tasksConsole.groupVerification")}`}
                        </div>
                        <div className="verification-question">
                          {formatChatConsoleText(message.text, t)}
                          {mediaItems.length > 0 ? (
                            <div className="verification-media-list">
                              {mediaItems.map((item, index) => {
                                if (item.data_url && item.type === "image") {
                                  return (
                                    <img
                                      alt={t("tasksConsole.verificationMediaAlt")}
                                      className="verification-media-image"
                                      key={index}
                                      src={item.data_url}
                                    />
                                  );
                                }
                                if (item.data_url && item.type === "video") {
                                  return (
                                    <video
                                      autoPlay
                                      className="verification-media-image"
                                      controls
                                      key={index}
                                      loop
                                      muted
                                      playsInline
                                      src={item.data_url}
                                    />
                                  );
                                }
                                return (
                                  <div className="verification-media-note" key={index}>
                                    {formatVerificationMediaUnavailable(item, t)}
                                  </div>
                                );
                              })}
                            </div>
                          ) : null}
                          {hasJoinConfirmFlow ? (
                            <div className="verification-guide">
                              {t("tasksConsole.verificationJoinConfirmGuide")}
                            </div>
                          ) : null}
                        </div>
                        {buttons.length > 0 && (
                          <div className="verification-buttons">
                            {buttons.map((btn, idx) => {
                              const isBotStartButton = isBotStartVerificationButton(btn);
                              const buttonText = btn.text
                                ? isBotStartButton && btn.action_hint !== "start_bot_verification"
                                  ? `${btn.text} · ${t("tasksConsole.startBotVerificationButton")}`
                                  : btn.text
                                : btn.type === "url_auth"
                                  ? t("tasksConsole.openBrowserVerification")
                                  : btn.type === "url"
                                    ? isBotStartButton
                                      ? t("tasksConsole.startBotVerificationButton")
                                      : btn.action_hint === "join_channel"
                                        ? t("tasksConsole.joinChannelButton")
                                        : t("tasksConsole.openLink")
                                    : btn.type === "poll_option"
                                      ? t("tasksConsole.botPollOption")
                                      : btn.action_hint === "confirm_joined"
                                        ? t("tasksConsole.confirmJoinedButton")
                                        : t("tasksConsole.verificationButton");
                              return (
                                <button
                                  key={idx}
                                  className="verification-button"
                                  onClick={() =>
                                    btn.action_hint === "bot_callback" ||
                                    btn.action_hint === "bot_poll_option" ||
                                    btn.action_hint === "url_auth" ||
                                    btn.action_hint === "unsupported_bot_url" ||
                                    btn.action_hint === "unsupported_bot_control"
                                      ? handleBotVerificationControl(
                                          message.conversation_id,
                                          message.tg_message_id,
                                          idx,
                                        )
                                      : handleVerificationButtonClick(
                                          message.conversation_id,
                                          idx,
                                        )
                                  }
                                  title={isBotStartButton ? t("tasksConsole.startBotVerificationButton") : undefined}
                                >
                                  {buttonText}
                                </button>
                              );
                            })}
                          </div>
                        )}
                        {selectedConversation?.status === "pending_verification" ? (
                          <button
                            className="verification-manual-complete"
                            onClick={() =>
                              handleVerificationPermissionCheck(
                                message.conversation_id,
                              )
                            }
                            type="button"
                          >
                            {t("tasksConsole.checkVerificationPermission")}
                          </button>
                        ) : null}
                      </div>
                    );
                  }

                  // 普通消息渲染
                  return (
                    <div
                      className={
                        message.role === "operator"
                          ? "message-bubble outgoing"
                          : message.role === "system"
                            ? "message-bubble system"
                            : "message-bubble incoming"
                      }
                      key={message.id}
                    >
                      {formatChatConsoleText(message.text, t)}
                    </div>
                  );
                })
              )}
              {isAiTyping ? (
                <div className="message-bubble typing" key="typing-indicator">
                  <span className="typing-dot" />
                  <span className="typing-dot" />
                  <span className="typing-dot" />
                </div>
              ) : null}
            </div>
            {sendFailure ? (
              <div className="chat-send-feedback">
                <div className="chat-send-feedback-copy">
                  <div role="alert">
                    <strong>{t(sendFailure.uncertain ? "tasksConsole.sendStatusUnknown" : "tasksConsole.messageNotSent")}</strong>
                    <p>{sendFailure.uncertain
                      ? t("tasksConsole.sendStatusUnknownHint")
                      : sendFailure.retryAt > 0 ? t("tasksConsole.sendCooldownHint") : sendFailure.message}</p>
                  </div>
                  <small aria-live="off">{retryInSeconds > 0
                    ? t("tasksConsole.retryAfterSeconds", { seconds: retryInSeconds })
                    : t("tasksConsole.unsentDraftPreserved")}</small>
                </div>
                <button className="chat-retry-button" disabled={!canSend} onClick={() => void sendMessage()} type="button">
                  {t(sendFailure.uncertain ? "tasksConsole.retryAfterChecking" : "tasksConsole.retrySend")}
                </button>
              </div>
            ) : null}
            <footer className="chat-input">
              <div className="chat-mode-switches">
                <button
                  aria-label={t("tasksConsole.switchAi")}
                  className={
                    isAiMode
                      ? "chat-mode-button active ai"
                      : "chat-mode-button ai"
                  }
                  disabled={!selectedConversation || modeSwitching}
                  onClick={() => setConversationMode("ai")}
                  title={t("tasksConsole.aiMode")}
                  type="button"
                >
                  <ChatAiIcon />
                </button>
                <button
                  aria-label={t("tasksConsole.switchManual")}
                  className={
                    !isAiMode && !isCompletedMode && selectedConversation
                      ? "chat-mode-button active manual"
                      : "chat-mode-button manual"
                  }
                  disabled={!selectedConversation || modeSwitching}
                  onClick={() => setConversationMode("manual")}
                  title={t("tasksConsole.manualMode")}
                  type="button"
                >
                  <ChatManualIcon />
                </button>
              </div>
              <button
                aria-label={t("tasksConsole.chooseImage")}
                className={imageDraft ? "chat-attach-button active" : "chat-attach-button"}
                disabled={!canCompose || modeSwitching || messageSending}
                onClick={() => imageInputRef.current?.click()}
                title={
                  imageDraft
                    ? t("tasksConsole.selectedImage", { name: imageDraft.name })
                    : t("tasksConsole.chooseImage")
                }
                type="button"
              >
                📷
              </button>
              <input
                accept="image/*"
                className="chat-image-input"
                onChange={handleImageChange}
                ref={imageInputRef}
                type="file"
              />
              <textarea
                disabled={!canCompose || modeSwitching}
                onChange={(event) => {
                  const text = event.target.value;
                  setMessageDraft(text);
                  if (selectedConversation) conversationDraftsRef.current[selectedConversation.id] = { text, image: imageDraft };
                }}
                onKeyDown={handleMessageKeyDown}
                placeholder={
                  !selectedConversation
                    ? t("tasksConsole.chooseConversationPlaceholder")
                    : isAiMode
                      ? t("tasksConsole.aiPlaceholder")
                      : isCompletedMode
                        ? t("tasksConsole.completedPlaceholder")
                        : t("tasksConsole.messagePlaceholder")
                }
                rows={1}
                value={messageDraft}
              />
              {imageDraft ? (
                <button
                  aria-label={t("tasksConsole.removeImage")}
                  className="chat-image-chip"
                  disabled={messageSending}
                  onClick={() => {
                    setImageDraft(null);
                    if (selectedConversation) conversationDraftsRef.current[selectedConversation.id] = { text: messageDraft, image: null };
                  }}
                  title={t("tasksConsole.removeImage")}
                  type="button"
                >
                  {imageDraft.name} ×
                </button>
              ) : null}
              <button
                aria-label={t("tasksConsole.sendMessage")}
                className="chat-send-button"
                disabled={!canSend}
                onClick={sendMessage}
                title={t("tasksConsole.send")}
                type="button"
              >
                <ChatSendIcon />
              </button>
            </footer>
          </section>
        </div>
      </section>
      <Dialog open={deleteConversationConfirmOpen} onOpenChange={(_, data) => !data.open && setDeleteConversationConfirmOpen(false)}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>
              {t("tasksConsole.deleteConversationTitle")}
            </DialogTitle>
            <DialogContent>
              {t("tasksConsole.deleteConversationBody")}
            </DialogContent>
            <DialogActions>
              <Button
                appearance="secondary"
                onClick={() => setDeleteConversationConfirmOpen(false)}
              >
                {t("common.cancel")}
              </Button>
              <Button
                appearance="primary"
                onClick={() =>
                  conversationToDelete &&
                  removeConversation(conversationToDelete)
                }
              >
                {t("common.confirmDelete")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={Boolean(taskToDelete)} onOpenChange={(_, data) => !data.open && setTaskToDelete(null)}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{t("tasksConsole.deleteTaskTitle")}</DialogTitle>
            <DialogContent>
              {t("tasksConsole.deleteTaskBody", {
                name: taskToDelete?.name || t("tasksConsole.unnamedTask"),
              })}
            </DialogContent>
            <DialogActions>
              <Button
                appearance="secondary"
                onClick={() => setTaskToDelete(null)}
              >
                {t("common.cancel")}
              </Button>
              <Button
                appearance="primary"
                onClick={() => void deleteTaskAfterConfirm()}
              >
                {t("common.confirmDelete")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={clearConversationsConfirmOpen} onOpenChange={(_, data) => !data.open && setClearConversationsConfirmOpen(false)}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>
              {t("tasksConsole.clearConversationsTitle")}
            </DialogTitle>
            <DialogContent>
              {t("tasksConsole.clearConversationsBody")}
            </DialogContent>
            <DialogActions>
              <Button
                appearance="secondary"
                onClick={() => setClearConversationsConfirmOpen(false)}
              >
                {t("common.cancel")}
              </Button>
              <Button
                appearance="primary"
                onClick={() => void clearAllConversations()}
              >
                {t("tasksConsole.confirmClear")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
    </div>
  );
}

function TasksView({
  conversations,
  forwardRecords,
  tasks,
  summary,
  online,
  onAdd,
  onEdit,
  onDelete,
  onSetStatus,
}: {
  conversations: TaskConversation[];
  forwardRecords: ForwardRecord[];
  tasks: TaskRow[];
  summary: Summary | null;
  online: boolean;
  onAdd: () => void;
  onEdit: (task: TaskRow) => void;
  onDelete: (id: number) => void;
  onSetStatus: (id: number, status: string) => void;
}) {
  const { t } = useI18n();
  const [leftTab, setLeftTab] = useState<"running" | "draft">("running");
  const [rightTab, setRightTab] = useState<"chat" | "forward">("chat");
  const [selectedConversationId, setSelectedConversationId] = useState<
    number | null
  >(null);
  const [messageDraft, setMessageDraft] = useState("");
  const [messages, setMessages] = useState<TaskMessage[]>([]);
  const runningTasks = tasks.filter((task) => task.status !== "draft");
  const draftTasks = tasks.filter((task) => task.status === "draft");
  const visibleTasks = leftTab === "running" ? runningTasks : draftTasks;
  const selectedConversation =
    conversations.find((item) => item.id === selectedConversationId) ??
    conversations[0] ??
    null;

  useEffect(() => {
    let cancelled = false;
    async function loadMessages() {
      if (!selectedConversation) {
        setMessages([]);
        return;
      }
      try {
        const data = await loadJson<{ items: TaskMessage[] }>(
          `/api/tasks/conversations/${selectedConversation.id}/messages`,
        );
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
    await requestJson(
      `/api/tasks/conversations/${selectedConversation.id}/messages`,
      { method: "POST", body: JSON.stringify({ text: messageDraft }) },
    );
    const data = await loadJson<{ items: TaskMessage[] }>(
      `/api/tasks/conversations/${selectedConversation.id}/messages`,
    );
    setMessages(data.items);
    setMessageDraft("");
  }

  async function setConversationMode(status: string) {
    if (!selectedConversation) return;
    await requestJson(
      `/api/tasks/conversations/${selectedConversation.id}/status`,
      { method: "POST", body: JSON.stringify({ status }) },
    );
    const data = await loadJson<{ items: TaskConversation[] }>(
      "/api/tasks/conversations",
    );
    const next = data.items;
    const current =
      next.find((item) => item.id === selectedConversation.id) ?? null;
    if (current) setSelectedConversationId(current.id);
  }
  return (
    <div className="old-two-pane tasks-layout">
      <section className="panel side-panel">
        <div className="panel-title-row">
          <div>
            <h2>{t("tasksConsole.title")}</h2>
            <p>
              {summary?.mode ?? "isolated"} · {t("status.backend")}
              {online ? t("status.online") : t("status.offline")}
            </p>
          </div>
          <div className="icon-actions">
            <Button appearance="primary" onClick={onAdd}>
              {t("tasksConsole.newTask")}
            </Button>
          </div>
        </div>
        <div className="tabs-strip">
          <Button appearance={runningTasks.length > 0 ? "primary" : "subtle"}>
            {t("tasksConsole.runningTasks")}
          </Button>
          <Button appearance={runningTasks.length === 0 ? "primary" : "subtle"}>
            {t("tasksConsole.taskDrafts")}
          </Button>
        </div>
        <div className="task-card-list">
          {visibleTasks.length === 0 ? (
            <div className="empty-state">
              {t("tasksConsole.emptyTasks")}
            </div>
          ) : (
            visibleTasks.map((task) => (
              <TaskCard
                actions={
                  <div className="row-actions">
                    <Button
                      size="small"
                      onClick={() => onSetStatus(task.id, "running")}
                    >
                      {t("common.start")}
                    </Button>
                    <Button
                      size="small"
                      onClick={() => onSetStatus(task.id, "paused")}
                    >
                      {t("tasks.paused")}
                    </Button>
                    <Button
                      size="small"
                      onClick={() => onSetStatus(task.id, "stopped")}
                    >
                      {t("common.stop")}
                    </Button>
                    <Button size="small" onClick={() => onEdit(task)}>
                      {t("common.edit")}
                    </Button>
                    <Button size="small" onClick={() => onDelete(task.id)}>
                      {t("common.delete")}
                    </Button>
                  </div>
                }
                key={task.id}
                meta={
                  (task.category === "monitor"
                    ? t("tasksConsole.monitorTask")
                    : t("tasksConsole.accountNurture")) +
                  " · " +
                  (task.behavior_mode === "forward"
                    ? t("tasksConsole.forwardRecords")
                    : t("tasksConsole.directMessagePending"))
                }
                status={task.status}
                title={task.name}
              />
            ))
          )}
        </div>
      </section>
      <section className="right-tabs">
        <div className="tabs-strip">
          <Button
            appearance={rightTab === "chat" ? "primary" : "subtle"}
            onClick={() => setRightTab("chat")}
          >
            {t("tasksConsole.directMessagePending")}
          </Button>
          <Button
            appearance={rightTab === "forward" ? "primary" : "subtle"}
            onClick={() => setRightTab("forward")}
          >
            {t("tasksConsole.forwardRecords")}
          </Button>
        </div>
        {rightTab === "chat" ? (
          <div className="chat-shell">
            <aside className="conversation-list">
              <div className="chat-list-header">{t("tasksConsole.statusFilterAll")}</div>
              {conversations.length === 0 ? (
                <div className="empty-state">{t("tasksConsole.noRealConversations")}</div>
              ) : (
                conversations.map((item) => (
                  <ConversationCard
                    key={item.id}
                    selected={selectedConversation?.id === item.id}
                    title={formatConversationTitle(
                      item.target_display_name || item.task_name || t("tasksConsole.conversation"),
                      t,
                    )}
                    meta={item.reason || item.task_name || t("tasksConsole.waitingReply")}
                    onClick={() => setSelectedConversationId(item.id)}
                    status={item.status}
                  />
                ))
              )}
            </aside>
            <section className="chat-main">
              <header className="chat-header">
                <div className="avatar">{t("tasksConsole.chatAvatar")}</div>
                <div>
                  <h2>
                    {formatConversationTitle(
                      selectedConversation?.target_display_name ||
                        t("tasksConsole.chooseConversation"),
                      t,
                    )}
                  </h2>
                  <p>
                    {selectedConversation?.reason ||
                      t("tasksConsole.chatSubtitle")}
                  </p>
                </div>
                <span className="status-pill">
                  {selectedConversation?.status || t("tasksConsole.directMessagePending")}
                </span>
              </header>
              <div className="chat-meta-bar">
                {t("tasksConsole.task")}：{selectedConversation?.task_name || t("tasksConsole.unlinked")} | {t("tasksConsole.updatedAt")}：
                {selectedConversation?.updated_at || "-"}
              </div>
              <div className="chat-messages">
                <div className="message-bubble incoming">
                  {t("tasksConsole.realApiConnected")}
                </div>
                <div className="message-bubble outgoing">
                  {t("tasksConsole.fullMessagesComing")}
                </div>
              </div>
              <footer className="chat-input">
                <input placeholder={t("tasksConsole.messagePlaceholder")} />
                <Button appearance="subtle">AI</Button>
                <Button appearance="subtle">{t("tasksConsole.manualMode")}</Button>
                <Button appearance="primary">{t("tasksConsole.send")}</Button>
              </footer>
            </section>
          </div>
        ) : (
          <section className="panel table-panel">
            <div className="table-toolbar">
              <div>
                  <h2>{t("tasksConsole.forwardRecords")}</h2>
                  <p>{t("tasksConsole.forwardDescription")}</p>
              </div>
            </div>
            <div className="task-card-list">
              {forwardRecords.length === 0 ? (
                  <div className="empty-state">{t("tasksConsole.noForwardRecords")}</div>
              ) : (
                forwardRecords.map((item) => (
                  <div className="list-card" key={item.id}>
                    <strong>
                      {item.target_name || item.task_name || t("tasksConsole.target")}
                    </strong>
                    <span>{item.task_name || t("tasksConsole.unknownTask")}</span>
                    <small>{item.status}</small>
                  </div>
                ))
              )}
            </div>
          </section>
        )}
      </section>
    </div>
  );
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

function formatTaskAccountSummary(
  task: Pick<
    TaskRow,
    "account_ids" | "account_total" | "account_normal_count" | "account_exception_count"
  >,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  const reportedNormalCount = task.account_normal_count ?? 0;
  const reportedExceptionCount = task.account_exception_count ?? 0;
  const total = Math.max(
    task.account_ids.length,
    task.account_total ?? 0,
    reportedNormalCount + reportedExceptionCount,
  );
  const exceptionCount = Math.min(total, reportedExceptionCount);
  const normalCount = Math.max(reportedNormalCount, total - exceptionCount);
  return t("taskText.accountSummary", {
    total,
    normal: normalCount,
    exception: exceptionCount,
  });
}

function formatTaskMeta(
  task: TaskRow,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  if (task.category === "group_message") {
    const config = task.group_message_config || {};
    const scheduleMode = String(config.schedule_mode || "");
    const recurringMinutes = Number(config.recurring_minutes || 60);
    const mode =
      scheduleMode === "scheduled"
        ? t("taskText.scheduled")
        : scheduleMode === "recurring"
          ? t("taskText.recurringSend", { minutes: recurringMinutes })
          : t("taskText.immediateSend");
    return t("taskText.groupMessageMeta", {
      mode,
      groups: task.group_total ?? task.task_groups.length,
      accounts: task.account_total ?? task.account_ids.length,
    });
  }
  if (task.category === "asset_group_message") {
    const config = task.asset_group_message_config || {};
    const blocked = task.blocked_group_count ?? 0;
    const completed = task.completed_group_count ?? 0;
    const cooling = task.cooling_group_count ? "，冷却 " + task.cooling_group_count + " 群" : "";
    if (config.execution_mode === "one_pass" || config.end_condition === "per_group_complete") {
      return "批量群组信息任务，已处理 " + (completed + blocked) + "/" + (task.target_group_count ?? 0)
        + " 群，达标 " + completed + " 群，未达标 " + blocked + " 群" + cooling;
    }
    return "批量群组信息任务，本轮成功 " + (task.period_success_count ?? task.send_success_count ?? 0) + "/"
      + Number(config.total_success_target || 1) + " 条" + (blocked ? "，已终止 " + blocked + " 群" : "") + cooling;
  }
  if (task.category === "group_engagement") {
    return `AI 群组互动，目标群 ${task.target_group_count ?? 0} 个，待审核 ${task.engagement_pending_review_count ?? 0}，累计发送 ${task.engagement_sent_count ?? 0}`;
  }
  if (task.category === "active_user_collect") {
    const config = task.active_user_collect_config || {};
    const scheduleMode = String(config.schedule_mode || "");
    const recurringMinutes = Number(config.recurring_minutes || 360);
    const mode =
      scheduleMode === "once"
        ? t("taskText.scanOnce")
        : scheduleMode === "recurring"
          ? t("taskText.recurringCollect", { minutes: recurringMinutes })
          : t("taskText.continuousCollect");
    return t("taskText.collectMeta", {
      mode,
      groups: task.group_total ?? task.task_groups.length,
      accounts: task.account_total ?? task.account_ids.length,
    });
  }
  if (task.category === "bulk_invite") {
    const contactCount = task.contact_count ?? task.contact_list?.length ?? 0;
    const accountCount = task.account_ids?.length || 0;
    return t("taskText.bulkInviteMeta", {
      contacts: contactCount,
      accounts: accountCount,
    });
  }
  if (task.category === "bulk_join_groups") {
    const groups = task.target_group_count ?? task.group_links?.length ?? 0;
    const joined = task.joined_account_count ?? 0;
    const target = task.target_account_count ?? (groups * Number(task.target_accounts_per_group || 1));
    const success = task.success_count ?? 0;
    const partial = task.partial_count ?? 0;
    const failed = task.failed_count ?? 0;
    const pending = task.pending_count ?? 0;
    
    // If we have detailed stats, show the full breakdown
    // Note: backend combines 'pending' and 'running' status into pending_count
    if (success > 0 || partial > 0 || failed > 0 || pending > 0) {
      return t("taskText.bulkJoinMeta", {
        groups,
        joined,
        target,
        success,
        partial,
        pending,
        failed,
      });
    }
    
    // Fallback to simple format if no detailed stats
    return t("taskText.bulkJoinMetaSimple", {
      groups,
      joined,
      target,
    });
  }
  if (task.category === "account_nurture") {
    const strategyMap: Record<string, string> = {
      conservative: t("taskText.conservative"),
      moderate: t("taskText.moderate"),
      aggressive: t("taskText.aggressive"),
    };
    const strategy =
      strategyMap[task.nurture_strategy || "moderate"] ||
      t("taskText.moderate");
    const groupCount = task.group_links?.length || 0;
    const accountCount = task.nurture_total_accounts || 0;
    const currentRound = task.nurture_current_round || 0;
    const totalRounds = task.nurture_total_rounds || 0;
    const roundText =
      totalRounds > 0
        ? t("taskText.roundText", { current: currentRound, total: totalRounds })
        : "";
    return t("taskText.nurtureMeta", {
      strategy,
      groups: groupCount,
      accounts: accountCount,
      roundText,
    });
  }
  return t("taskText.defaultMeta", {
    category:
      task.category === "monitor"
        ? t("taskText.monitor")
        : task.category === "bulk_join_groups"
          ? "批量加群"
        : task.category === "asset_group_message"
          ? "批量群组信息任务"
        : t("taskText.nurture"),
    mode:
      task.behavior_mode === "forward"
        ? t("taskText.forward")
        : t("taskText.dm"),
    accounts: formatTaskAccountSummary(task, t),
  });
}

function formatTaskCardTitle(
  task: TaskRow,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  return `[${task.id}]${task.name || t("tasksConsole.unnamedTask")}`;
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

function TaskMetaLine({
  meta,
  typeClassName = "",
}: {
  meta: string;
  typeClassName?: string;
}) {
  const { typeLabel, detailText } = splitTaskMeta(meta);
  return (
    <span className="task-card-info-line">
      {typeLabel ? (
        <span className={`task-card-type-label ${typeClassName}`}>
          {typeLabel}
        </span>
      ) : null}
      {detailText ? (
        <span className="task-card-meta-detail">{`${typeLabel ? "，" : ""}${detailText}`}</span>
      ) : null}
    </span>
  );
}

function formatTaskRuntimeSummary(
  task: TaskRow,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  if (task.category === "group_message" || task.category === "asset_group_message") {
    return (task.category === "asset_group_message" ? "累计" : "") + t("taskText.sendSummary", {
      success: task.send_success_count ?? 0,
      failed: task.send_failed_count ?? 0,
      pending: task.send_pending_count ?? 0,
    });
  }
  if (task.category === "group_engagement") {
    return `运行 ${formatTaskRuntime(task.runtime_seconds ?? 0)} · 监听 ${task.monitoring_group_count ?? 0}/${task.target_group_count ?? 0} · 待审核 ${task.engagement_pending_review_count ?? 0} · 失败记录 ${task.engagement_failed_count ?? 0}`;
  }
  if (task.category === "active_user_collect") {
    return t("taskText.runCollectSummary", {
      runtime: formatTaskRuntime(task.runtime_seconds ?? 0),
      count: task.hit_count ?? 0,
    });
  }
  if (task.category === "bulk_invite") {
    if (task.status === "stopping") return t("taskText.stoppingBulk");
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
    return t("taskText.bulkSummary", {
      runtime,
      success: successCount,
      total: totalCount,
      failed: failedCount,
      skipped: skippedCount,
      pending: pendingCount,
      preparing: preparingAccounts,
      working: workingAccounts,
      cooling: coolingAccounts,
      exception: exceptionAccounts,
    });
  }
  if (task.category === "account_nurture") {
    const runtime = formatTaskRuntime(task.runtime_seconds ?? 0);
    const completedAccounts = task.nurture_completed_accounts || 0;
    const totalAccounts = task.nurture_total_accounts || 0;
    const messagesSent = task.nurture_messages_sent || 0;
    const reactionsMade = task.nurture_reactions_made || 0;
    const currentRound = task.nurture_current_round || 0;
    const totalRounds = task.nurture_total_rounds || 0;
    const roundText =
      totalRounds > 0
        ? t("taskText.roundText", { current: currentRound, total: totalRounds })
        : "";
    return t("taskText.nurtureSummary", {
      runtime,
      completed: completedAccounts,
      total: totalAccounts,
      roundText,
      messages: messagesSent,
      reactions: reactionsMade,
    });
  }
  if (task.category === "bulk_join_groups") {
    // For bulk join tasks, just show runtime - detailed stats are in meta line
    const runtime = formatTaskRuntime(task.runtime_seconds ?? 0);
    return t("taskText.runtimeOnly", { runtime });
  }
  return t("taskText.hitSummary", {
    runtime: formatTaskRuntime(task.runtime_seconds ?? 0),
    count: task.hit_count ?? 0,
  });
}

function getBulkInviteCardStats(task: TaskRow): BulkInviteCardStats {
  const total = task.contact_count ?? task.contact_list?.length ?? 0;
  const success = task.success_count || 0;
  const failed = task.failed_count || 0;
  const skipped = task.skipped_count || 0;
  const pending = task.pending_count || 0;
  const running = Number(
    (task as TaskRow & { running_count?: number }).running_count || 0,
  );
  const known = success + failed + skipped + pending + running;
  const other = Math.max(0, total - known);
  const done = success + failed + skipped;
  const percent = total > 0 ? Math.min(100, (done / total) * 100) : 0;
  return { total, success, failed, skipped, pending, running, other, percent };
}

function BulkInviteTaskCardContent({
  task,
  meta,
  runtime,
}: {
  task: TaskRow;
  meta: string;
  runtime: string;
}) {
  const { t } = useI18n();
  const stats = getBulkInviteCardStats(task);
  const otherText = stats.other + stats.skipped + stats.pending + stats.running;
  return (
    <div className="task-card-info-block bulk-task-card-progress">
      <TaskMetaLine meta={meta} typeClassName={getTaskTypeClassName(task)} />

      <div className="bulk-task-card-progress-row">
        <div className="bulk-task-card-progress-track">
          <div
            className="bulk-task-card-progress-fill"
            style={{ width: `${stats.percent}%` }}
          />
        </div>
        <strong>{stats.percent.toFixed(2)}%</strong>
      </div>
      <span className="task-card-info-line muted">
        {t("taskText.bulkCardLine", {
          runtime,
          success: stats.success,
          failed: stats.failed,
          other: otherText,
        })}
      </span>
    </div>
  );
}

function formatAccountStatus(
  status: string,
  t?: (key: string, params?: Record<string, string | number>) => string,
) {
  if (!t) return status;
  const option = ACCOUNT_STATUS_OPTIONS.find((item) => item.value === status);
  return option ? t(option.labelKey) : status;
}

function formatForwardGroup(groupName: string, groupLink: string) {
  const name = (groupName || "").trim();
  if (name) return name;
  const value = (groupLink || "").trim();
  if (!value) return "-";
  return value
    .replace(/^https?:\/\//i, "")
    .replace(/^(?:t\.me|telegram\.me)\//i, "@")
    .replace(/^@+/, "@")
    .replace(/\/$/, "");
}

function TaskCard({
  actions,
  title,
  meta,
  metaClassName = "",
  runtime = "",
  status,
  content,
}: {
  actions?: React.ReactNode;
  title: string;
  meta: string;
  metaClassName?: string;
  runtime?: string;
  status: string;
  content?: React.ReactNode;
}) {
  const { t } = useI18n();
  const statusLabel =
    {
      draft: t("taskStatus.draft"),
      running: t("taskStatus.running"),
      starting: t("taskStatus.starting"),
      stopping: t("taskStatus.stopping"),
      paused: t("taskStatus.paused"),
      stopped: t("taskStatus.stopped"),
      completed: "已完成",
      partial: metaClassName === "task-card-type-asset_group_message" ? "已结束" : "部分完成",
      failed: "失败",
    }[status] || status;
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
        <div
          className={`task-card-corner-status task-card-corner-status-${status}`}
        >
          <strong>{statusLabel}</strong>
        </div>
      </div>
    </div>
  );
}

function AccountDialogsV2({
  accountDeleteOpen,
  accountDraft,
  accountEditing,
  accountGroups,
  accountOpen,
  apiProfiles,
  feedback,
  groupDeleteOpen,
  groupDraft,
  groupEditing,
  groupOpen,
  onAccountChange,
  onAccountSave,
  onCloseAccount,
  onCloseAccountDelete,
  onCloseGroup,
  onCloseGroupDelete,
  onConfirmAccountDelete,
  onConfirmGroupDelete,
  onGroupChange,
  onGroupSave,
  proxies,
  proxySubscriptions,
  riskTemplates,
}: {
  accountDeleteOpen: boolean;
  accountDraft: AccountDraft;
  accountEditing: boolean;
  accountGroups: AccountGroup[];
  accountOpen: boolean;
  apiProfiles: ApiProfile[];
  feedback: { tone: "success" | "error"; text: string } | null;
  groupDeleteOpen: boolean;
  groupDraft: GroupDraft;
  groupEditing: boolean;
  groupOpen: boolean;
  onAccountChange: (draft: AccountDraft) => void;
  onAccountSave: () => void;
  onCloseAccount: () => void;
  onCloseAccountDelete: () => void;
  onCloseGroup: () => void;
  onCloseGroupDelete: () => void;
  onConfirmAccountDelete: () => void;
  onConfirmGroupDelete: () => void;
  onGroupChange: (draft: GroupDraft) => void;
  onGroupSave: () => void;
  proxies: ProxyRow[];
  proxySubscriptions: ProxySubscriptionRow[];
  riskTemplates: RiskRow[];
}) {
  const { t } = useI18n();
  async function chooseSessionFile() {
    const sessionPath = await window.pywebview?.api?.choose_session?.();
    if (sessionPath)
      onAccountChange({ ...accountDraft, session_path: sessionPath });
  }

  const proxyOptions = splitProxyOptions(proxies);
  const visibleAccountProxies =
    accountDraft.proxy_source === "subscription"
      ? proxyOptions.subscription
      : proxyOptions.manual;
  const visibleGroupProxies =
    groupDraft.default_proxy_source === "subscription"
      ? proxyOptions.subscription
      : proxyOptions.manual;

  return (
    <>
      <Dialog open={groupOpen} onOpenChange={(_, data) => !data.open && onCloseGroup()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{groupEditing ? t("appFeedback.editGroup") : t("appFeedback.newGroup")}</DialogTitle>
            <DialogContent>
              <div className="dialog-form">
                <p className="required-hint">
                  {t("appFeedback.requiredFieldsHint")}
                </p>
                <Label>
                  {t("appFeedback.groupName")} <span className="required-mark">*</span>
                </Label>
                <Input
                  value={groupDraft.name}
                  onChange={(_, data) =>
                    onGroupChange({ ...groupDraft, name: data.value })
                  }
                />
                <Label>{t("appFeedback.groupDescription")}</Label>
                <Input
                  value={groupDraft.description}
                  onChange={(_, data) =>
                    onGroupChange({ ...groupDraft, description: data.value })
                  }
                />
                <Label>{t("appFeedback.apiConfig")}</Label>
                <select
                  value={groupDraft.api_profile_id}
                  onChange={(event) =>
                    onGroupChange({
                      ...groupDraft,
                      api_profile_id: event.target.value,
                    })
                  }
                >
                  <option value="">{t("appFeedback.unset")}</option>
                  {apiProfiles.map((profile) => (
                    <option key={profile.id} value={String(profile.id)}>
                      {profile.name}
                    </option>
                  ))}
                </select>
                <Label>{t("appFeedback.defaultProxy")}</Label>
                <div className="account-proxy-picker-grid">
                  <select
                    value={groupDraft.default_proxy_source}
                    onChange={(event) =>
                      onGroupChange({
                        ...groupDraft,
                        default_proxy_source: event.target
                          .value as GroupDraft["default_proxy_source"],
                        default_proxy_id: "",
                      })
                    }
                  >
                    <option value="inherit">{t("appFeedback.unset")}</option>
                    <option value="subscription">{t("appFeedback.subscriptionProxy")}</option>
                    <option value="manual">{t("appFeedback.manualProxy")}</option>
                  </select>
                  <select
                    disabled={groupDraft.default_proxy_source === "inherit"}
                    value={groupDraft.default_proxy_id}
                    onChange={(event) =>
                      onGroupChange({
                        ...groupDraft,
                        default_proxy_id: event.target.value,
                      })
                    }
                  >
                    <option value="">
                      {groupDraft.default_proxy_source === "inherit"
                        ? t("appFeedback.unset")
                        : t("appFeedback.chooseProxy")}
                    </option>
                    {visibleGroupProxies.map((proxy) => (
                      <option key={proxy.id} value={String(proxy.id)}>
                        {proxyOptionLabel(proxy, proxySubscriptions, t)}
                      </option>
                    ))}
                  </select>
                </div>
                <small className="account-proxy-field-hint">
                  {t("appFeedback.proxyPickerHint")}
                </small>
                <Label>{t("appFeedback.riskTemplate")}</Label>
                <select
                  value={groupDraft.risk_policy}
                  onChange={(event) =>
                    onGroupChange({
                      ...groupDraft,
                      risk_policy: event.target.value,
                    })
                  }
                >
                  <option value="">{t("appFeedback.noRisk")}</option>
                  {riskTemplates.map((template) => (
                    <option key={template.key} value={template.key}>
                      {template.name}
                    </option>
                  ))}
                </select>
              </div>
            </DialogContent>
            <DialogActions>
              {feedback?.text ? (
                <div
                  className={
                    feedback.tone === "error"
                      ? "dialog-inline-feedback error"
                      : "dialog-inline-feedback success"
                  }
                >
                  {feedback.text}
                </div>
              ) : (
                <div className="dialog-inline-feedback" />
              )}
              <Button onClick={onCloseGroup}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onGroupSave}>
                {t("appFeedback.saveGroup")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={accountOpen} onOpenChange={(_, data) => !data.open && onCloseAccount()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>
              {accountEditing ? t("appFeedback.editAccount") : t("appFeedback.newAccount")}
            </DialogTitle>
            <DialogContent>
              <div className="dialog-form">
                <p className="required-hint">
                  {t("appFeedback.requiredFieldsHint")}
                </p>
                <Label>
                  {t("appFeedback.phoneLabel")} <span className="required-mark">*</span>
                </Label>
                <Input
                  placeholder={t("appFeedback.examplePhone")}
                  value={accountDraft.phone}
                  onChange={(_, data) =>
                    onAccountChange({ ...accountDraft, phone: data.value })
                  }
                />
                <Label>{t("appFeedback.accountRemark")}</Label>
                <Input
                  value={accountDraft.display_name}
                  onChange={(_, data) =>
                    onAccountChange({
                      ...accountDraft,
                      display_name: data.value,
                    })
                  }
                />
                <Label>{t("appFeedback.accountGroupLabel")}</Label>
                <select
                  value={accountDraft.group_id}
                  onChange={(event) =>
                    onAccountChange({
                      ...accountDraft,
                      group_id: event.target.value,
                    })
                  }
                >
                  <option value="">{t("appFeedback.ungrouped")}</option>
                  {accountGroups.map((group) => (
                    <option key={group.id} value={String(group.id)}>
                      {group.name}
                    </option>
                  ))}
                </select>
                <Label>{t("appFeedback.accountApiProfile")}</Label>
                <select
                  value={accountDraft.api_profile_id}
                  onChange={(event) =>
                    onAccountChange({
                      ...accountDraft,
                      api_profile_id: event.target.value,
                    })
                  }
                >
                  <option value="">{t("appFeedback.defaultFollowGroup")}</option>
                  {apiProfiles.map((profile) => (
                    <option key={profile.id} value={String(profile.id)}>
                      {profile.name}
                    </option>
                  ))}
                </select>
                <Label>{t("appFeedback.proxyLabel")}</Label>
                <label className="account-proxy-field">
                  <div className="account-proxy-picker-grid">
                    <select
                      value={accountDraft.proxy_source}
                      onChange={(event) =>
                        onAccountChange({
                          ...accountDraft,
                          proxy_source: event.target
                            .value as AccountDraft["proxy_source"],
                          proxy_id: "",
                        })
                      }
                    >
                      <option value="inherit">{t("appFeedback.inheritGroup")}</option>
                      <option value="subscription">{t("appFeedback.subscriptionProxy")}</option>
                      <option value="manual">{t("appFeedback.manualProxy")}</option>
                    </select>
                    <select
                      disabled={accountDraft.proxy_source === "inherit"}
                      value={accountDraft.proxy_id}
                      onChange={(event) =>
                        onAccountChange({
                          ...accountDraft,
                          proxy_id: event.target.value,
                        })
                      }
                    >
                      <option value="">
                        {accountDraft.proxy_source === "inherit"
                          ? t("appFeedback.followGroupSetting")
                          : t("appFeedback.chooseProxy")}
                      </option>
                      {visibleAccountProxies.map((proxy) => (
                        <option key={proxy.id} value={String(proxy.id)}>
                          {proxyOptionLabel(proxy, proxySubscriptions, t)}
                        </option>
                      ))}
                    </select>
                  </div>
                  <small className="account-proxy-field-hint">
                    {t("appFeedback.proxyPickerHint")}
                  </small>
                </label>
                <Label>{t("appFeedback.sessionPath")}</Label>
                <div className="account-session-row">
                  <Input
                    className="account-session-input"
                    placeholder={t("appFeedback.optional")}
                    value={accountDraft.session_path}
                    onChange={(_, data) =>
                      onAccountChange({
                        ...accountDraft,
                        session_path: data.value,
                      })
                    }
                  />
                  <Button
                    appearance="primary"
                    className="account-session-button"
                    onClick={chooseSessionFile}
                  >
                    {t("appFeedback.chooseSession")}
                  </Button>
                </div>
              </div>
            </DialogContent>
            <DialogActions>
              {feedback?.text ? (
                <div
                  className={
                    feedback.tone === "error"
                      ? "dialog-inline-feedback error"
                      : "dialog-inline-feedback success"
                  }
                >
                  {feedback.text}
                </div>
              ) : (
                <div className="dialog-inline-feedback" />
              )}
              <Button onClick={onCloseAccount}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onAccountSave}>
                {t("appFeedback.saveAccount")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={groupDeleteOpen} onOpenChange={(_, data) => !data.open && onCloseGroupDelete()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{t("appFeedback.deleteGroupTitle")}</DialogTitle>
            <DialogContent>
              <p>{t("appFeedback.deleteGroupConfirm")}</p>
            </DialogContent>
            <DialogActions>
              <Button onClick={onCloseGroupDelete}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onConfirmGroupDelete}>
                {t("common.confirmDelete")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={accountDeleteOpen} onOpenChange={(_, data) => !data.open && onCloseAccountDelete()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{t("appFeedback.deleteAccountTitle")}</DialogTitle>
            <DialogContent>
              <p>{t("appFeedback.deleteAccountConfirm")}</p>
            </DialogContent>
            <DialogActions>
              <Button onClick={onCloseAccountDelete}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onConfirmAccountDelete}>
                {t("common.confirmDelete")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
    </>
  );
}

function ConversationCard({
  title,
  meta,
  onClick,
  onContextMenu,
  onToggleNotifications,
  notificationsEnabled = true,
  notificationsLoading = false,
  selected = false,
  status,
}: {
  title: string;
  meta: string;
  onClick?: () => void;
  onContextMenu?: (event: React.MouseEvent<HTMLDivElement>) => void;
  onToggleNotifications?: () => void;
  notificationsEnabled?: boolean;
  notificationsLoading?: boolean;
  selected?: boolean;
  status: string;
}) {
  const { t } = useI18n();
  function handleContextMenu(event: React.MouseEvent<HTMLDivElement>) {
    event.preventDefault();
    onContextMenu?.(event);
  }

  return (
    <div
      className={selected ? "conversation-card selected" : "conversation-card"}
      onClick={onClick}
      onContextMenu={handleContextMenu}
    >
      <div className="avatar small">{t("tasksConsole.chatAvatar")}</div>
      <div className="conversation-card-copy">
        <strong>{title}</strong>
        <span title={meta}>{meta}</span>
      </div>
      <div className="conversation-card-side">
        <small>{formatConversationStatus(status, t)}</small>
        <button
          aria-label={
            notificationsEnabled
              ? t("tasksConsole.notificationsDisableLabel")
              : t("tasksConsole.notificationsEnableLabel")
          }
          className={
            notificationsEnabled
              ? "conversation-notify-button on"
              : "conversation-notify-button"
          }
          disabled={notificationsLoading}
          onClick={(event) => {
            event.stopPropagation();
            onToggleNotifications?.();
          }}
          title={
            notificationsEnabled
              ? t("tasksConsole.notificationsOnTitle")
              : t("tasksConsole.notificationsOffTitle")
          }
          type="button"
        >
          {notificationsEnabled ? <BellOnIcon /> : <BellOffIcon />}
        </button>
      </div>
    </div>
  );
}

function formatConversationStatus(
  status: string,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  return (
    {
      waiting: t("tasksConsole.statusWaiting"),
      ai: t("tasksConsole.statusAi"),
      fixed: t("fixedReply.active"),
      unified: t("fixedReply.allActive"),
      manual: t("tasksConsole.statusManual"),
      pending_verification: t("tasksConsole.statusPendingVerification"),
      completed: t("tasksConsole.statusCompleted"),
      exception: t("tasksConsole.statusException"),
    }[status] || status
  );
}

function AccountsView({
  accounts,
  apiProfiles,
  groups,
  proxies,
  selectedAccountIds,
  selectedGroupId,
  total,
  loading,
  error,
  message,
  onRefreshAccounts,
  onSelectAccounts,
  onSelectGroup,
  onAddGroup,
  onEditGroup,
  onDeleteGroup,
  onAddAccount,
  onLoginAddAccount,
  onBulkAssignProxy,
  onBulkDelete,
  onBulkMoveToGroup,
  onBulkOffline,
  onBulkOnline,
  onBulkValidate,
  onEditAccount,
  onDeleteAccount,
  onImportSessions,
  onToggleOnline,
  onToggleMessageNotifications,
  onValidate,
  onShowFeedback,
}: {
  accounts: Account[];
  apiProfiles: ApiProfile[];
  groups: AccountGroup[];
  proxies: ProxyRow[];
  selectedAccountIds: Set<number>;
  selectedGroupId: number | null;
  total: number;
  loading: boolean;
  error: string;
  message: string;
  onRefreshAccounts: () => Promise<void>;
  onSelectAccounts: (accountIds: Set<number>) => void;
  onSelectGroup: (id: number | null) => void;
  onAddGroup: () => void;
  onEditGroup: (group: AccountGroup) => void;
  onDeleteGroup: (id: number) => void;
  onAddAccount: () => void;
  onLoginAddAccount: () => void;
  onBulkAssignProxy: (sourceType: "manual" | "subscription") => void;
  onBulkDelete: () => void;
  onBulkMoveToGroup: (groupId: number | null) => void;
  onBulkOffline: () => void;
  onBulkOnline: () => void;
  onBulkValidate: () => void;
  onEditAccount: (account: Account) => void;
  onDeleteAccount: (id: number) => void;
  onImportSessions: () => void;
  onToggleOnline: (id: number, online: boolean) => Promise<boolean>;
  onToggleMessageNotifications: (id: number, enabled: boolean) => void;
  onValidate: (id: number) => void;
  onShowFeedback: (tone: "success" | "error", text: string) => void;
}) {
  const { t } = useI18n();
  const pageSize = 12;
  const [page, setPage] = useState(1);
  const [draggingSelectedAccounts, setDraggingSelectedAccounts] =
    useState(false);
  const [dragOverGroupId, setDragOverGroupId] = useState<number | null>(null);
  const [dragPointer, setDragPointer] = useState<{
    x: number;
    y: number;
  } | null>(null);
  const [accountMenu, setAccountMenu] = useState<{
    id: number;
    x: number;
    y: number;
  } | null>(null);
  const [twoStepAccount, setTwoStepAccount] = useState<Account | null>(null);
  const [twoStepPassword, setTwoStepPassword] = useState("");
  const [twoStepConfirm, setTwoStepConfirm] = useState("");
  const [twoStepCurrentPassword, setTwoStepCurrentPassword] = useState("");
  const [twoStepSaving, setTwoStepSaving] = useState(false);
  const [bulkTwoStepOpen, setBulkTwoStepOpen] = useState(false);
  const [bulkTwoStepPassword, setBulkTwoStepPassword] = useState("");
  const [bulkTwoStepConfirm, setBulkTwoStepConfirm] = useState("");
  const [bulkTwoStepCurrentPassword, setBulkTwoStepCurrentPassword] =
    useState("");
  const [bulkTwoStepAccounts, setBulkTwoStepAccounts] = useState<Account[]>([]);
  const [bulkTwoStepProgress, setBulkTwoStepProgress] = useState<BulkProgress>({
    running: false,
    total: 0,
    done: 0,
    success: 0,
    failed: 0,
    current: "",
    message: "",
    errors: [],
  });
  const [bulkHardenOpen, setBulkHardenOpen] = useState(false);
  const [bulkHardenAccounts, setBulkHardenAccounts] = useState<Account[]>([]);
  const [bulkHardenProgress, setBulkHardenProgress] = useState<BulkProgress>(emptyBulkProgress());
  const [devicesAccount, setDevicesAccount] = useState<Account | null>(null);
  const [devicesLoading, setDevicesLoading] = useState(false);
  const [devicesError, setDevicesError] = useState("");
  const [loginDevices, setLoginDevices] = useState<AccountLoginDevice[]>([]);
  const [groupAssetsAccount, setGroupAssetsAccount] = useState<Account | null>(null);
  const [groupAssetsLoading, setGroupAssetsLoading] = useState(false);
  const [groupAssetsSyncing, setGroupAssetsSyncing] = useState(false);
  const [allGroupAssetsSyncing, setAllGroupAssetsSyncing] = useState(false);
  const [groupAssetsError, setGroupAssetsError] = useState("");
  const [groupAssets, setGroupAssets] = useState<Array<{tg_resource_id: number | null; tg_chat_id: string; title: string; link: string; member_count: number; status: string; synced_at: string}>>([]);
  const [profileAccount, setProfileAccount] = useState<Account | null>(null);
  const [profileDraft, setProfileDraft] = useState<AccountProfileDraft>(
    EMPTY_ACCOUNT_PROFILE_DRAFT,
  );
  const [profileLoading, setProfileLoading] = useState(false);
  const [profileSaving, setProfileSaving] = useState(false);
  const [profileAvatarProcessing, setProfileAvatarProcessing] = useState(false);
  const [profileError, setProfileError] = useState("");
  const [personaAccount, setPersonaAccount] = useState<Account | null>(null);
  const [personaDraft, setPersonaDraft] = useState<AccountAiPersona>({ ...EMPTY_AI_PERSONA });
  const [personaTelegramProfile, setPersonaTelegramProfile] = useState<TelegramProfileDraft>({ ...EMPTY_TELEGRAM_PROFILE });
  const [personaTelegramProfileSnapshot, setPersonaTelegramProfileSnapshot] = useState("");
  const [personaTelegramProfileLoading, setPersonaTelegramProfileLoading] = useState(false);
  const [personaTelegramProfileError, setPersonaTelegramProfileError] = useState("");
  const [personaTelegramProfileSaving, setPersonaTelegramProfileSaving] = useState(false);
  const [personaAccountOnlineChanging, setPersonaAccountOnlineChanging] = useState(false);
  const [personaLoading, setPersonaLoading] = useState(false);
  const [personaSaving, setPersonaSaving] = useState(false);
  const [personaError, setPersonaError] = useState("");
  const [bulkProfileOpen, setBulkProfileOpen] = useState(false);
  const [bulkProfileAccounts, setBulkProfileAccounts] = useState<Account[]>([]);
  const [bulkProfileFields, setBulkProfileFields] = useState(EMPTY_BULK_PROFILE_FIELDS);
  const [bulkProfileBio, setBulkProfileBio] = useState("");
  const [bulkProfileDirectory, setBulkProfileDirectory] = useState("");
  const [bulkProfileImages, setBulkProfileImages] = useState<LocalImageItem[]>(
    [],
  );
  const [bulkProfileImageLoading, setBulkProfileImageLoading] = useState(false);
  const [bulkProfileRule, setBulkProfileRule] = useState<BulkUsernameRule>(
    "random_prefix_phone",
  );
  const [bulkProfilePrefixLength, setBulkProfilePrefixLength] = useState("4");
  const [bulkProfileSequenceStart, setBulkProfileSequenceStart] = useState("1");
  const [bulkProfileRandomDigitLength, setBulkProfileRandomDigitLength] =
    useState("6");
  const [bulkProfileProgress, setBulkProfileProgress] = useState<BulkProgress>(emptyBulkProgress);
  const canRunBulkProfile =
    !bulkProfileProgress.running &&
    (bulkProfileFields.avatar || bulkProfileFields.username || bulkProfileFields.bio) &&
    (!bulkProfileFields.bio || bulkProfileBio.trim().length > 0) &&
    (!bulkProfileFields.avatar ||
      (!bulkProfileImageLoading && bulkProfileDirectory.trim().length > 0 && bulkProfileImages.length > 0));
  const [riskDetail, setRiskDetail] = useState<{ id: number; phone: string; risk: AccountRisk } | null>(null);
  const [riskSaving, setRiskSaving] = useState(false);
  const riskPending = useRef(false);
  const [accountStatusDraft, setAccountStatusDraft] = useState("all");
  const [accountStatusFilter, setAccountStatusFilter] = useState("all");
  const [accountPhoneDraft, setAccountPhoneDraft] = useState("");
  const [accountPhoneQuery, setAccountPhoneQuery] = useState("");
  const accountTableRef = useRef<HTMLElement | null>(null);
  const profileAvatarInputRef = useRef<HTMLInputElement | null>(null);
  const groupFilteredAccounts =
    selectedGroupId === null
      ? accounts
      : accounts.filter((account) => account.group_id === selectedGroupId);
  const normalizedPhoneQuery = accountPhoneQuery.trim().toLowerCase();
  const visibleAccounts = groupFilteredAccounts.filter((account) => {
    if (accountStatusFilter.startsWith("risk_")) {
      const risk = account.account_risk;
      if (!risk || (accountStatusFilter !== "risk_any" && accountStatusFilter !== "risk_" + risk.level)) return false;
    } else if (accountStatusFilter === "missing_proxy_config") {
      if (account.proxy_name || account.group_proxy_name) return false;
    } else if (accountStatusFilter !== "all" && account.status !== accountStatusFilter) {
      return false;
    }
    if (
      normalizedPhoneQuery &&
      !account.phone.toLowerCase().includes(normalizedPhoneQuery)
    )
      return false;
    return true;
  });
  const totalPages = Math.max(1, Math.ceil(visibleAccounts.length / pageSize));
  const currentPage = Math.min(page, totalPages);
  const pagedAccounts = visibleAccounts.slice(
    (currentPage - 1) * pageSize,
    currentPage * pageSize,
  );
  const allPageSelected =
    pagedAccounts.length > 0 &&
    pagedAccounts.every((account) => selectedAccountIds.has(account.id));
  const selectedCount = selectedAccountIds.size;
  const columns: TableColumnDefinition<Account>[] = [
    createTableColumn<Account>({
      columnId: "select",
      renderHeaderCell: () => (
        <input
          aria-label={t("accounts.selectPage")}
          checked={allPageSelected}
          onChange={() => {
            const next = new Set(selectedAccountIds);
            if (allPageSelected)
              pagedAccounts.forEach((account) => next.delete(account.id));
            else pagedAccounts.forEach((account) => next.add(account.id));
            onSelectAccounts(next);
          }}
          type="checkbox"
        />
      ),
      renderCell: (account) => (
        <input
          checked={selectedAccountIds.has(account.id)}
          onChange={(event) => {
            const next = new Set(selectedAccountIds);
            if (event.target.checked) next.add(account.id);
            else next.delete(account.id);
            onSelectAccounts(next);
          }}
          type="checkbox"
        />
      ),
    }),
    createTableColumn<Account>({
      columnId: "id",
      renderHeaderCell: () => t("accounts.id"),
      renderCell: (account) => (
        <span
          className="account-id-cell"
          title={t("accounts.accountIdTitle", { id: account.id })}
        >
          {account.id}
        </span>
      ),
    }),
    createTableColumn<Account>({
      columnId: "phone",
      renderHeaderCell: () => t("accounts.phone"),
      renderCell: (account) => account.phone || "-",
    }),
    createTableColumn<Account>({
      columnId: "group",
      renderHeaderCell: () => t("accounts.group"),
      renderCell: (account) => account.group_name || t("accounts.ungrouped"),
    }),
    createTableColumn<Account>({
      columnId: "joinedGroups",
      renderHeaderCell: () => t("accounts.joinedGroups"),
      renderCell: (account) => (
        <span
          title={
            account.joined_group_count_error ||
            (account.joined_group_count_synced_at
              ? t("accounts.joinedGroupsSyncTime", { time: account.joined_group_count_synced_at })
              : t("accounts.joinedGroupsSyncAfterOnline"))
          }
        >
          {account.joined_group_count_synced_at
            ? (account.joined_group_count ?? 0)
            : "-"}
        </span>
      ),
    }),
    createTableColumn<Account>({
      columnId: "status",
      renderHeaderCell: () => t("accounts.status"),
      renderCell: (account) => (
        <div className="account-health">
          <span className={`status-chip account-status-${account.status}`}>
            {formatAccountStatus(account.status, t)}
          </span>
          {account.account_risk && (
            <button type="button" className={`account-risk-label account-risk-${account.account_risk.level}`}
              title={account.account_risk.reason} aria-haspopup="dialog"
              onClick={() => {
                if (account.account_risk) setRiskDetail({ id: account.id, phone: account.phone, risk: account.account_risk });
              }}>
              {t(account.account_risk.level === "restricted" ? "accounts.riskRestricted" : "accounts.riskReview")}
            </button>
          )}
        </div>
      ),
    }),
    createTableColumn<Account>({
      columnId: "proxy",
      renderHeaderCell: () => t("accounts.proxy"),
      renderCell: (account) => {
        const proxyName = account.proxy_name || account.group_proxy_name;
        if (!proxyName) return t("accounts.unconfigured");
        
        // Lookup full proxy record to get port
        let proxy: ProxyRow | undefined;
        
        if (account.proxy_name && account.proxy_id) {
          // Account has direct proxy assignment
          proxy = proxies.find(p => p.id === account.proxy_id);
        } else if (account.group_proxy_name && account.group_id) {
          // Account uses inherited proxy from group
          const group = groups.find(g => g.id === account.group_id);
          if (group?.default_proxy_id) {
            proxy = proxies.find(p => p.id === group.default_proxy_id);
          }
        }
        
        // If proxy found and has valid port, append :port
        if (proxy && proxy.proxy_port > 0) {
          return `${proxyName}:${proxy.proxy_port}`;
        }
        
        // Fallback to name only
        return proxyName;
      },
    }),
    createTableColumn<Account>({
      columnId: "api",
      renderHeaderCell: () => "API",
      renderCell: (account) => account.api_profile_name || "-",
    }),
    createTableColumn<Account>({
      columnId: "actions",
      renderHeaderCell: () => t("accounts.actions"),
      renderCell: (account) => (
        <div className="account-row-actions">
          <button
            className={
              account.status === "online"
                ? "account-online-switch on"
                : "account-online-switch"
            }
            onClick={() =>
              onToggleOnline(account.id, account.status !== "online")
            }
            title={
              account.status === "online"
                ? t("accounts.goOffline")
                : t("accounts.goOnline")
            }
            type="button"
          >
            <span />
          </button>
          <button
            className={
              Boolean(account.message_notifications_enabled)
                ? "account-action-icon inbox on"
                : "account-action-icon inbox"
            }
            disabled={account.status !== "online"}
            onClick={() =>
              onToggleMessageNotifications(
                account.id,
                !Boolean(account.message_notifications_enabled),
              )
            }
            title={
              account.status !== "online"
                ? t("accounts.inboxAfterOnline")
                : Boolean(account.message_notifications_enabled)
                  ? t("accounts.inboxDisable")
                  : t("accounts.inboxEnable")
            }
            type="button"
          >
            <MessageInboxIcon
              enabled={Boolean(account.message_notifications_enabled)}
            />
          </button>
          <button
            className="account-action-icon delete"
            onClick={() => onDeleteAccount(account.id)}
            title={t("accounts.delete")}
            type="button"
          >
            <DeleteTaskIcon />
          </button>
        </div>
      ),
    }),
  ];

  useEffect(() => {
    setPage(1);
  }, [selectedGroupId, accountStatusFilter, accountPhoneQuery]);

  useEffect(() => {
    setPage((current) =>
      Math.min(
        current,
        Math.max(1, Math.ceil(visibleAccounts.length / pageSize)),
      ),
    );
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

  const contextAccount =
    accounts.find((account) => account.id === accountMenu?.id) ?? null;
  const currentPersonaAccount =
    accounts.find((account) => account.id === personaAccount?.id) ?? personaAccount;
  const personaTelegramProfileDirty =
    JSON.stringify(personaTelegramProfile) !== personaTelegramProfileSnapshot;
  const suppressGroupClickIdRef = useRef<number | null>(null);

  function requireOnlineAccount(account: Account | null) {
    setAccountMenu(null);
    if (!account) return null;
    if (account.status !== "online") {
      onShowFeedback("error", t("accounts.requireOnlineFirst"));
      return null;
    }
    return account;
  }

  async function loadPersonaTelegramProfile(accountId: number) {
    setPersonaTelegramProfileLoading(true);
    setPersonaTelegramProfileError("");
    try {
      const response = await fetch(`${API_BASE}/api/accounts/${accountId}/profile`);
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok || !data.profile) throw new Error(String(data.message || "Telegram 公开资料读取失败"));
      const profile: TelegramProfileDraft = {
        full_name: String(data.profile.full_name || ""),
        username: String(data.profile.username || "").replace(/^@+/, ""),
        bio: String(data.profile.bio || ""),
        avatar_url: String(data.profile.avatar_url || ""),
        avatar_base64: "",
      };
      setPersonaTelegramProfile(profile);
      setPersonaTelegramProfileSnapshot(JSON.stringify(profile));
    } catch (exc) {
      setPersonaTelegramProfileError(exc instanceof Error ? exc.message : "Telegram 公开资料读取失败");
    } finally {
      setPersonaTelegramProfileLoading(false);
    }
  }

  async function togglePersonaAccountOnline(online: boolean) {
    if (!personaAccount) return;
    setPersonaAccountOnlineChanging(true);
    setPersonaTelegramProfileError("");
    try {
      const ok = await onToggleOnline(personaAccount.id, online);
      if (!ok) {
        setPersonaTelegramProfileError(online ? "账号上线失败" : "账号下线失败");
        return;
      }
      if (online) await loadPersonaTelegramProfile(personaAccount.id);
      else setPersonaTelegramProfileError("请先设置账号上线");
    } finally {
      setPersonaAccountOnlineChanging(false);
    }
  }

  async function openAiPersonaDialog(account: Account | null) {
    setAccountMenu(null);
    if (!account) return;
    setPersonaAccount(account);
    setPersonaDraft({ ...EMPTY_AI_PERSONA, account_id: account.id });
    setPersonaTelegramProfile({ ...EMPTY_TELEGRAM_PROFILE });
    setPersonaTelegramProfileSnapshot(JSON.stringify(EMPTY_TELEGRAM_PROFILE));
    setPersonaTelegramProfileError("");
    setPersonaError("");
    setPersonaAccountOnlineChanging(false);
    setPersonaLoading(true);
    void Promise.all([
      (async () => {
        try {
          const response = await fetch(`${API_BASE}/api/accounts/${account.id}/ai-persona`);
          const data = await response.json();
          if (!response.ok || !data.ok) throw new Error(data.message || "AI 人设加载失败");
          setPersonaDraft((current) => ({ ...current, ...data.item, account_id: account.id }));
        } catch (exc) {
          setPersonaError(exc instanceof Error ? exc.message : "AI 人设加载失败");
        } finally {
          setPersonaLoading(false);
        }
      })(),
      loadPersonaTelegramProfile(account.id),
    ]);
  }

  async function savePersonaTelegramProfile() {
    if (!personaAccount) return;
    if (!personaTelegramProfile.full_name.trim()) {
      setPersonaTelegramProfileError("姓名不能为空");
      return;
    }
    setPersonaTelegramProfileSaving(true);
    setPersonaTelegramProfileError("");
    try {
      const response = await fetch(`${API_BASE}/api/accounts/${personaAccount.id}/profile`, {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(personaTelegramProfile),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok) throw new Error(String(data.message || "Telegram 公开资料保存失败"));
      const savedProfile: TelegramProfileDraft = {
        full_name: String(data.profile?.full_name || personaTelegramProfile.full_name),
        username: String(data.profile?.username || personaTelegramProfile.username).replace(/^@+/, ""),
        bio: String(data.profile?.bio || personaTelegramProfile.bio),
        avatar_url: String(data.profile?.avatar_url || personaTelegramProfile.avatar_url),
        avatar_base64: "",
      };
      setPersonaTelegramProfile(savedProfile);
      setPersonaTelegramProfileSnapshot(JSON.stringify(savedProfile));
      await onRefreshAccounts();
      onShowFeedback("success", "Telegram 公开资料已保存");
    } catch (exc) {
      setPersonaTelegramProfileError(exc instanceof Error ? exc.message : "Telegram 公开资料保存失败");
    } finally {
      setPersonaTelegramProfileSaving(false);
    }
  }

  async function saveAiPersona() {
    if (!personaAccount) return;
    const hasUnsavedTelegramProfile = personaTelegramProfileDirty;
    setPersonaSaving(true);
    setPersonaError("");
    try {
      const response = await fetch(`${API_BASE}/api/accounts/${personaAccount.id}/ai-persona`, {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(personaDraft),
      });
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.message || "AI 人设保存失败");
      setPersonaDraft(data.item);
      const syncedAccountCount = Number(data.synced_account_count || 0);
      onShowFeedback("success", syncedAccountCount > 1 ? `共享人设已同步至 ${syncedAccountCount} 个账号` : "群组互动人设已保存");
      if (!hasUnsavedTelegramProfile) setPersonaAccount(null);
    } catch (exc) {
      setPersonaError(exc instanceof Error ? exc.message : "AI 人设保存失败");
    } finally {
      setPersonaSaving(false);
    }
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
    return accounts.filter(
      (account) =>
        selectedAccountIds.has(account.id) && account.status === "online",
    );
  }

  function openBulkTwoStepPasswordDialog() {
    const onlineAccounts = selectedOnlineAccounts();
    if (onlineAccounts.length === 0) {
      onShowFeedback("error", t("appFeedback.selectOnlineAccount"));
      return;
    }
    setBulkTwoStepAccounts(onlineAccounts);
    setBulkTwoStepPassword("");
    setBulkTwoStepConfirm("");
    setBulkTwoStepCurrentPassword("");
    setBulkTwoStepProgress(emptyBulkProgress());
    setBulkTwoStepOpen(true);
  }

  function openBulkHardenSessionDialog() {
    const onlineAccounts = selectedOnlineAccounts();
    if (onlineAccounts.length === 0) {
      onShowFeedback("error", t("appFeedback.selectOnlineAccount"));
      return;
    }
    setBulkHardenAccounts(onlineAccounts);
    setBulkHardenProgress(emptyBulkProgress());
    setBulkHardenOpen(true);
  }

  function openBulkProfileDialog() {
    const onlineAccounts = selectedOnlineAccounts();
    if (onlineAccounts.length === 0) {
      onShowFeedback("error", t("appFeedback.selectOnlineAccount"));
      return;
    }
    setBulkProfileAccounts(onlineAccounts);
    setBulkProfileFields(EMPTY_BULK_PROFILE_FIELDS);
    setBulkProfileBio("");
    setBulkProfileDirectory("");
    setBulkProfileImages([]);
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
      const result = await loadJson<{
        ok: boolean;
        items: AccountLoginDevice[];
        message?: string;
      }>(`/api/accounts/${onlineAccount.id}/login-devices`);
      if (!result.ok) throw new Error(result.message || t("appFeedback.loginDevicesLoadFailed"));
      setLoginDevices(result.items || []);
      onShowFeedback("success", result.message || t("appFeedback.loginDevicesLoaded"));
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : t("appFeedback.loginDevicesLoadFailed");
      setDevicesError(text);
      onShowFeedback("error", text);
    } finally {
      setDevicesLoading(false);
    }
  }

  async function hardenSingleAccountSession(account: Account | null) {
    const onlineAccount = requireOnlineAccount(account);
    if (!onlineAccount) return;
    try {
      const result = await requestJson<{ ok: boolean; terminated?: number; message?: string }>(
        `/api/accounts/${onlineAccount.id}/harden-session`,
        { method: "POST", body: "{}" },
      );
      if (!result.ok) throw new Error(result.message || t("appFeedback.sessionHardenFailed"));
      onShowFeedback(
        "success",
        result.message || t("appFeedback.sessionHardenDone", { count: result.terminated ?? 0 }),
      );
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("appFeedback.sessionHardenFailed"),
      );
    }
  }

  async function openGroupAssetsDialog(account: Account) {
    setGroupAssetsAccount(account);
    setGroupAssets([]);
    setGroupAssetsError("");
    setGroupAssetsLoading(true);
    try {
      const result = await loadJson<{ ok: boolean; items: typeof groupAssets; message?: string }>(
        `/api/accounts/${account.id}/joined-groups`
      );
      if (!result.ok) throw new Error(result.message || t("accounts.groupAssetsLoadFailed"));
      setGroupAssets(result.items || []);
    } catch (exc) {
      setGroupAssetsError(exc instanceof Error ? exc.message : t("accounts.groupAssetsLoadFailed"));
    } finally {
      setGroupAssetsLoading(false);
    }
  }

  async function syncGroupAssets(account: Account) {
    setGroupAssetsSyncing(true);
    try {
      const result = await requestJson<{ ok: boolean; joined_group_count?: number; message?: string }>(
        `/api/accounts/${account.id}/sync-joined-groups`,
        { method: "POST", body: "{}" }
      );
      if (!result.ok) throw new Error(result.message || t("accounts.groupAssetsSyncFailed"));
      onShowFeedback("success", t("accounts.groupAssetsSynced", { count: result.joined_group_count ?? 0 }));
      await openGroupAssetsDialog(account);
      void onRefreshAccounts();
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : t("accounts.groupAssetsSyncFailed");
      setGroupAssetsError(text);
      onShowFeedback("error", text);
    } finally {
      setGroupAssetsSyncing(false);
    }
  }

  async function syncAllGroupAssets() {
    setAllGroupAssetsSyncing(true);
    try {
      const result = await requestJson<{
        ok: boolean;
        success_count?: number;
        failed_count?: number;
        message?: string;
      }>("/api/accounts/sync-all-joined-groups", { method: "POST", body: "{}" });
      if (!result.ok) throw new Error(result.message || t("accounts.groupAssetsSyncFailed"));
      onShowFeedback(
        "success",
        result.message ||
          t("accounts.groupAssetsAllSynced", {
            success: result.success_count ?? 0,
            failed: result.failed_count ?? 0,
          }),
      );
      void onRefreshAccounts();
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("accounts.groupAssetsSyncFailed"),
      );
    } finally {
      setAllGroupAssetsSyncing(false);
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
      const result = await loadJson<{
        ok: boolean;
        profile?: AccountProfile;
        message?: string;
      }>(`/api/accounts/${onlineAccount.id}/profile`);
      if (!result.ok || !result.profile)
        throw new Error(result.message || t("appFeedback.profileReadFailed"));
      setProfileDraft({
        ...EMPTY_ACCOUNT_PROFILE_DRAFT,
        ...result.profile,
        avatarPreviewUrl: result.profile.avatar_url || "",
      });
      onShowFeedback("success", result.message || t("appFeedback.accountProfileLoaded"));
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : t("appFeedback.profileReadFailed");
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
        return {
          ...current,
          avatarFile: null,
          avatarDataUrl: "",
          avatarPreviewUrl: current.avatar_url || "",
        };
      });
      return;
    }
    setProfileAvatarProcessing(true);
    setProfileError(t("appFeedback.avatarProcessing"));
    try {
      const processed = await processAvatarFile(file);
      setProfileDraft((current) => {
        revokeObjectUrl(current.avatarPreviewUrl);
        return {
          ...current,
          avatarFile: processed.file,
          avatarDataUrl: processed.dataUrl,
          avatarPreviewUrl: processed.dataUrl,
        };
      });
      setProfileError(
        t("appFeedback.avatarProcessed", { size: AVATAR_UPLOAD_SIZE }),
      );
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : t("appFeedback.avatarProcessFailed");
      setProfileError(text);
      onShowFeedback("error", text);
    } finally {
      setProfileAvatarProcessing(false);
    }
  }

  async function saveAccountProfile() {
    if (!profileAccount) return;
    if (!profileDraft.full_name.trim()) {
      setProfileError(t("appFeedback.profileNameRequired"));
      return;
    }
    setProfileSaving(true);
    setProfileError("");
    try {
      const avatarBase64 = profileDraft.avatarFile
        ? profileDraft.avatarDataUrl ||
          (await fileToDataUrl(profileDraft.avatarFile))
        : "";
      const result = await requestJson<{
        ok: boolean;
        profile?: AccountProfile;
        message?: string;
      }>(`/api/accounts/${profileAccount.id}/profile`, {
        method: "PUT",
        body: JSON.stringify({
          full_name: profileDraft.full_name,
          username: profileDraft.username,
          bio: profileDraft.bio,
          avatar_base64: avatarBase64,
        }),
      });
      if (!result.ok) throw new Error(result.message || t("appFeedback.accountProfileUpdateFailed"));
      await onRefreshAccounts();
      onShowFeedback("success", result.message || t("appFeedback.accountProfileUpdated"));
      closeAccountProfileDialog();
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : t("appFeedback.accountProfileUpdateFailed");
      setProfileError(text);
      onShowFeedback("error", text);
    } finally {
      setProfileSaving(false);
    }
  }

  async function chooseBulkProfileDirectory() {
    try {
      const directory = window.__TAURI_INTERNALS__
        ? await openDialog({ directory: true, multiple: false })
        : await window.pywebview?.api?.choose_directory?.();
      if (!directory) return;
      setBulkProfileDirectory(directory);
      await loadBulkProfileImages(directory);
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : t("appFeedback.avatarDirectoryReadFailed"));
    }
  }

  async function loadBulkProfileImages(directory: string) {
    if (!directory.trim()) return;
    setBulkProfileImages([]);
    setBulkProfileImageLoading(true);
    try {
      const result = await requestJson<{
        ok: boolean;
        items: LocalImageItem[];
        total: number;
        message?: string;
      }>("/api/local-images/list", {
        method: "POST",
        body: JSON.stringify({ directory }),
      });
      if (!result.ok) throw new Error(result.message || t("appFeedback.avatarDirectoryReadFailed"));
      setBulkProfileImages(result.items || []);
      onShowFeedback(
        "success",
        result.message || t("appFeedback.avatarImagesRead", { count: result.total }),
      );
    } catch (exc) {
      setBulkProfileImages([]);
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("appFeedback.avatarDirectoryReadFailed"),
      );
    } finally {
      setBulkProfileImageLoading(false);
    }
  }

  async function runBulkTwoStepPassword() {
    if (!bulkTwoStepPassword.trim()) {
      onShowFeedback("error", t("appFeedback.enterTwoStepPassword"));
      return;
    }
    if (bulkTwoStepPassword !== bulkTwoStepConfirm) {
      onShowFeedback("error", t("appFeedback.twoStepPasswordMismatch"));
      return;
    }
    const targetAccounts = bulkTwoStepAccounts.filter(
      (account) => account.status === "online",
    );
    if (targetAccounts.length === 0) {
      onShowFeedback("error", t("appFeedback.selectOnlineAccount"));
      return;
    }
    setBulkTwoStepProgress({
      running: true,
      total: targetAccounts.length,
      done: 0,
      success: 0,
      failed: 0,
      current: "",
      message: t("appFeedback.bulkTwoStepSetting"),
      errors: [],
    });
    for (const account of targetAccounts) {
      setBulkTwoStepProgress((current) => ({
        ...current,
        current: accountLabel(account, t),
        message: t("appFeedback.settingAccount", {
          account: accountLabel(account, t),
        }),
      }));
      try {
        const result = await requestJson<{ ok: boolean; message?: string }>(
          `/api/accounts/${account.id}/two-step-password`,
          {
            method: "POST",
            body: JSON.stringify({
              password: bulkTwoStepPassword,
              current_password: bulkTwoStepCurrentPassword,
            }),
          },
        );
        if (!result.ok)
          throw new Error(result.message || t("appFeedback.settingFailed"));
        setBulkTwoStepProgress((current) => ({
          ...current,
          done: current.done + 1,
          success: current.success + 1,
        }));
      } catch (exc) {
        const text = t("appFeedback.accountError", {
          account: accountLabel(account, t),
          error:
            exc instanceof Error ? exc.message : t("appFeedback.settingFailed"),
        });
        setBulkTwoStepProgress((current) => ({
          ...current,
          done: current.done + 1,
          failed: current.failed + 1,
          errors: [text, ...current.errors].slice(0, 8),
        }));
      }
    }
    setBulkTwoStepProgress((current) => ({
      ...current,
      running: false,
      current: "",
      message: t("appFeedback.bulkSettingDone", {
        success: current.success,
        failed: current.failed,
      }),
    }));
    await onRefreshAccounts();
  }

  async function runBulkHardenSession() {
    const targetAccounts = bulkHardenAccounts.filter((account) => account.status === "online");
    if (targetAccounts.length === 0) {
      onShowFeedback("error", t("appFeedback.selectOnlineAccount"));
      return;
    }
    setBulkHardenProgress({
      running: true,
      total: targetAccounts.length,
      done: 0,
      success: 0,
      failed: 0,
      current: "",
      message: t("appFeedback.bulkSessionHardening"),
      errors: [],
    });
    for (const account of targetAccounts) {
      setBulkHardenProgress((current) => ({
        ...current,
        current: accountLabel(account, t),
        message: t("appFeedback.hardeningAccount", { account: accountLabel(account, t) }),
      }));
      try {
        const result = await requestJson<{ ok: boolean; terminated?: number; message?: string }>(
          `/api/accounts/${account.id}/harden-session`,
          { method: "POST", body: "{}" },
        );
        if (!result.ok) throw new Error(result.message || t("appFeedback.sessionHardenFailed"));
        setBulkHardenProgress((current) => ({
          ...current,
          done: current.done + 1,
          success: current.success + 1,
        }));
      } catch (exc) {
        const text = t("appFeedback.accountError", {
          account: accountLabel(account, t),
          error: exc instanceof Error ? exc.message : t("appFeedback.sessionHardenFailed"),
        });
        setBulkHardenProgress((current) => ({
          ...current,
          done: current.done + 1,
          failed: current.failed + 1,
          errors: [text, ...current.errors].slice(0, 8),
        }));
      }
    }
    setBulkHardenProgress((current) => ({
      ...current,
      running: false,
      current: "",
      message: t("appFeedback.bulkSessionHardenDone", { success: current.success, failed: current.failed }),
    }));
    await onRefreshAccounts();
  }

  async function runBulkProfileUpdate() {
    if (!canRunBulkProfile) return;
    const targetAccounts = bulkProfileAccounts.filter(
      (account) => account.status === "online",
    );
    if (targetAccounts.length === 0) {
      onShowFeedback("error", t("appFeedback.selectOnlineAccount"));
      return;
    }
    const prefixLength = Math.max(
      1,
      Math.min(12, Number(bulkProfilePrefixLength) || 4),
    );
    const sequenceStart = Math.max(0, Number(bulkProfileSequenceStart) || 1);
    const randomDigitLength = Math.max(
      1,
      Math.min(12, Number(bulkProfileRandomDigitLength) || 6),
    );
    setBulkProfileProgress({
      running: true,
      total: targetAccounts.length,
      done: 0,
      success: 0,
      failed: 0,
      current: "",
      message: t("appFeedback.bulkProfileSetting"),
      errors: [],
    });
    for (let index = 0; index < targetAccounts.length; index += 1) {
      const account = targetAccounts[index];
      setBulkProfileProgress((current) => ({
        ...current,
        current: accountLabel(account, t),
        message: t("appFeedback.settingAccount", { account: accountLabel(account, t) }),
      }));
      try {
        const path = `/api/accounts/${account.id}/profile`;
        const changes: Partial<Pick<TelegramProfileDraft, "username" | "bio" | "avatar_base64">> = {};
        if (bulkProfileFields.bio) changes.bio = bulkProfileBio.trim();
        if (bulkProfileFields.username) {
          let profile: AccountProfile | null = null;
          if (bulkProfileRule === "name_phone") {
            const result = await loadJson<{ ok: boolean; profile?: AccountProfile; message?: string }>(path);
            if (!result.ok || !result.profile)
              throw new Error(result.message || t("appFeedback.profileReadFailed"));
            profile = result.profile;
          }
          changes.username = buildBulkUsername(
            account, profile, bulkProfileRule, prefixLength, sequenceStart, randomDigitLength, index,
          );
        }
        if (bulkProfileFields.avatar) {
          const image = bulkProfileImages[index % bulkProfileImages.length];
          const avatar = await processAvatarFile(dataUrlToFile(image.data_url, image.name));
          changes.avatar_base64 = avatar.dataUrl;
        }
        const result = await requestJson<{
          ok: boolean;
          message?: string;
        }>(path, {
          method: "PUT",
          body: JSON.stringify(changes),
        });
        if (!result.ok) throw new Error(result.message || t("appFeedback.profileSetFailed"));
        setBulkProfileProgress((current) => ({
          ...current,
          done: current.done + 1,
          success: current.success + 1,
        }));
      } catch (exc) {
        const text = t("appFeedback.accountError", { account: accountLabel(account, t), error: exc instanceof Error ? exc.message : t("appFeedback.profileSetFailed") });
        setBulkProfileProgress((current) => ({
          ...current,
          done: current.done + 1,
          failed: current.failed + 1,
          errors: [text, ...current.errors].slice(0, 8),
        }));
      }
    }
    setBulkProfileProgress((current) => ({
      ...current,
      running: false,
      current: "",
      message: t("appFeedback.bulkSettingDone", { success: current.success, failed: current.failed }),
    }));
    await onRefreshAccounts();
  }

  async function confirmTwoStepPassword() {
    if (!twoStepPassword.trim()) {
      onShowFeedback("error", t("appFeedback.enterTwoStepPassword"));
      return;
    }
    if (twoStepPassword !== twoStepConfirm) {
      onShowFeedback("error", t("appFeedback.twoStepPasswordMismatch"));
      return;
    }
    if (!twoStepAccount) return;
    setTwoStepSaving(true);
    try {
      const result = await requestJson<{ ok: boolean; message?: string }>(
        `/api/accounts/${twoStepAccount.id}/two-step-password`,
        {
          method: "POST",
          body: JSON.stringify({
            password: twoStepPassword,
            current_password: twoStepCurrentPassword,
          }),
        },
      );
      if (!result.ok)
        throw new Error(result.message || t("appFeedback.twoStepSetFailed"));
      setTwoStepAccount(null);
      setTwoStepPassword("");
      setTwoStepConfirm("");
      setTwoStepCurrentPassword("");
      onShowFeedback(
        "success",
        result.message || t("appFeedback.twoStepSetDone"),
      );
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("appFeedback.twoStepSetFailed"),
      );
    } finally {
      setTwoStepSaving(false);
    }
  }

  function resolveGroupIdFromPoint(clientX: number, clientY: number) {
    const element = document.elementFromPoint(clientX, clientY);
    const groupCard =
      element instanceof HTMLElement
        ? element.closest<HTMLElement>("[data-account-group-id]")
        : null;
    const rawGroupId = groupCard?.dataset.accountGroupId ?? "";
    const groupId = Number(rawGroupId);
    return Number.isFinite(groupId) && groupId > 0 ? groupId : null;
  }

  function handleSelectedAccountsPointerDown(
    event: React.PointerEvent<HTMLDivElement>,
  ) {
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
        if (suppressGroupClickIdRef.current === groupId)
          suppressGroupClickIdRef.current = null;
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
    const menuHeight = 7 * 37 + 12;
    const menuWidth = 154 + 14;
    const margin = 8;
    const leftLimit = Math.max(margin, window.innerWidth - menuWidth - margin);
    const topLimit = Math.max(margin, window.innerHeight - menuHeight - margin);
    const opensDownward = window.innerHeight - event.clientY >= menuHeight + margin;
    const preferredTop = opensDownward ? event.clientY : event.clientY - menuHeight;
    const clampedX = Math.max(margin, Math.min(event.clientX, leftLimit));
    const clampedY = Math.max(margin, Math.min(preferredTop, topLimit));
    const tableElement = accountTableRef.current;
    const tableRect = tableElement?.getBoundingClientRect();
    const tableLeft = tableElement && tableRect
      ? tableRect.left + tableElement.clientLeft
      : 0;
    const tableTop = tableElement && tableRect
      ? tableRect.top + tableElement.clientTop
      : 0;

    setAccountMenu({
      id: account.id,
      x: clampedX - tableLeft,
      y: clampedY - tableTop,
    });
  }

  async function acknowledgeRisk() {
    if (!riskDetail || riskPending.current) return;
    riskPending.current = true;
    setRiskSaving(true);
    try {
      const result = await requestJson<{ ok: boolean; message: string }>(
        `/api/accounts/${riskDetail.id}/risk/acknowledge`,
        { method: "POST", body: JSON.stringify({ version: riskDetail.risk.version }) },
      );
      onShowFeedback(result.ok ? "success" : "error", result.ok
        ? t("accounts.riskCleared")
        : result.message || t("accounts.riskChanged"));
      setRiskDetail(null);
      await onRefreshAccounts();
    } catch (error) {
      setRiskDetail(null);
      onShowFeedback("error", error instanceof Error ? error.message : t("accounts.riskChanged"));
      await onRefreshAccounts();
    } finally {
      riskPending.current = false;
      setRiskSaving(false);
    }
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
          <Button appearance="primary">{t("accounts.addAccount")} ▾</Button>
        </MenuTrigger>
        <MenuPopover>
          <MenuList>
            <MenuItem onClick={onLoginAddAccount}>
              {t("accounts.loginAdd")}
            </MenuItem>
            <MenuItem onClick={onAddAccount}>
              {t("accounts.sessionAdd")}
            </MenuItem>
            <MenuItem onClick={onImportSessions}>
              {t("accounts.importSessions")}
            </MenuItem>
          </MenuList>
        </MenuPopover>
      </Menu>
    );
  }

  function renderBulkActionsMenu() {
    return (
      <Menu>
        <MenuTrigger disableButtonEnhancement>
          <Button disabled={selectedCount === 0}>
            {t("accounts.bulkActions")}
          </Button>
        </MenuTrigger>
        <MenuPopover>
          <MenuList>
            <MenuItem onClick={onBulkDelete}>
              {t("accounts.batchDelete")}
            </MenuItem>
            <MenuItem onClick={() => onBulkAssignProxy("manual")}>
              {t("accounts.assignManualProxy")}
            </MenuItem>
            <MenuItem onClick={() => onBulkAssignProxy("subscription")}>
              {t("accounts.assignSubscriptionProxy")}
            </MenuItem>
            <MenuItem onClick={onBulkOnline}>
              {t("accounts.batchOnline")}
            </MenuItem>
            <MenuItem onClick={onBulkOffline}>
              {t("accounts.batchOffline")}
            </MenuItem>
            <MenuItem onClick={onBulkValidate}>
              {t("accounts.batchValidate")}
            </MenuItem>
            <MenuItem onClick={openBulkTwoStepPasswordDialog}>
              {t("accounts.batchTwoStep")}
            </MenuItem>
            <MenuItem onClick={openBulkHardenSessionDialog}>
              {t("accounts.batchHardenSession")}
            </MenuItem>
            <MenuItem onClick={openBulkProfileDialog}>
              {t("accounts.batchProfile")}
            </MenuItem>
          </MenuList>
        </MenuPopover>
      </Menu>
    );
  }

  return (
    <div className="old-two-pane accounts-layout">
      <section className="panel side-panel">
        <div className="panel-title-row">
          <div>
            <h2>{t("accounts.groupList")}</h2>
            <p>{t("accounts.groupCount", { count: groups.length })}</p>
          </div>
          <Button appearance="primary" onClick={onAddGroup}>
            {t("accounts.addGroup")}
          </Button>
        </div>
        {selectedCount > 0 && (
          <div
            className={
              draggingSelectedAccounts
                ? "account-bulk-drag-chip dragging"
                : "account-bulk-drag-chip"
            }
            onPointerDown={handleSelectedAccountsPointerDown}
          >
            <span>{t("accounts.selectedDragHint", { count: selectedCount })}</span>
            <button
              aria-label={t("accounts.clearSelectedAccounts")}
              className="account-bulk-drag-clear"
              onClick={(event) => {
                event.stopPropagation();
                onSelectAccounts(new Set());
              }}
              onPointerDown={(event) => event.stopPropagation()}
              title={t("accounts.clearSelectedAccounts")}
              type="button"
            >
              ×
            </button>
          </div>
        )}
        <div className="group-list">
          {groups.map((group) => (
            <AccountGroupCard
              count={group.account_count}
              description={group.description}
              dragActive={dragOverGroupId === group.id}
              groupId={group.id}
              key={group.id}
              name={group.name}
              onClick={() => handleGroupClick(group.id)}
              onDelete={(event) => {
                event.stopPropagation();
                onDeleteGroup(group.id);
              }}
              onEdit={(event) => {
                event.stopPropagation();
                onEditGroup(group);
              }}
              proxyName={group.proxy_name}
              apiName={group.api_profile_name}
              riskPolicy={group.risk_policy}
              selected={selectedGroupId === group.id}
            />
          ))}
        </div>
      </section>
      <section className="panel table-panel" ref={accountTableRef}>
        <div className="table-toolbar">
          <div>
            <h2>{t("accounts.accountList")}</h2>
            <p>
              {loading
                ? t("accounts.loading")
                : t("accounts.currentList", { count: visibleAccounts.length })}
            </p>
          </div>
          <form
            className="account-toolbar-filter"
            onSubmit={handleAccountFilterSubmit}
          >
            <select
              aria-label={t("accounts.status")}
              value={accountStatusDraft}
              onChange={(event) => setAccountStatusDraft(event.target.value)}
            >
              <option value="all">{t("accounts.allStatus")}</option>
              {ACCOUNT_STATUS_FILTER_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {t(option.labelKey)}
                </option>
              ))}
            </select>
            <Input
              className="account-toolbar-phone-input"
              placeholder={t("accounts.phoneSearch")}
              value={accountPhoneDraft}
              onChange={(_, data) => setAccountPhoneDraft(data.value)}
            />
            <Button type="submit">{t("accounts.search")}</Button>
          </form>
          <div className="hero-actions">
            <Button disabled={allGroupAssetsSyncing} onClick={() => void syncAllGroupAssets()}>
              {allGroupAssetsSyncing ? t("accounts.syncing") : t("accounts.syncAllGroupAssets")}
            </Button>
            {renderBulkActionsMenu()}
            {renderAddAccountMenu()}
          </div>
        </div>
        {message && <strong className="success-text">{message}</strong>}
        {error && <strong className="error-text">{error}</strong>}
        <ResponsiveGrid
          items={pagedAccounts}
          columns={columns}
          getRowId={(account) => account.id}
          onRowContextMenu={openAccountContextMenu}
          emptyText={t("accounts.noAccounts")}
        />
        <div className="account-pagination">
          <span>
            {t("accounts.pagination", { page: currentPage, total: totalPages })}
          </span>
          <div>
            <Button
              disabled={currentPage <= 1}
              onClick={() => setPage((current) => Math.max(1, current - 1))}
            >
              {t("accounts.previous")}
            </Button>
            <Button
              disabled={currentPage >= totalPages}
              onClick={() =>
                setPage((current) => Math.min(totalPages, current + 1))
              }
            >
              {t("accounts.next")}
            </Button>
          </div>
        </div>
        {accountMenu ? (
          <div
            className="conversation-context-menu account-context-menu"
            style={{ left: accountMenu.x, top: accountMenu.y }}
            onClick={(event) => event.stopPropagation()}
            role="menu"
          >
            <button
              onClick={() => {
                if (!contextAccount) return;
                setAccountMenu(null);
                onValidate(contextAccount.id);
              }}
              role="menuitem"
              type="button"
            >
              {t("accounts.validate")}
            </button>
            <button
              onClick={() => void hardenSingleAccountSession(contextAccount)}
              role="menuitem"
              type="button"
            >
              {t("accounts.contextHardenSession")}
            </button>
            <button
              onClick={() => {
                if (!contextAccount) return;
                setAccountMenu(null);
                void openGroupAssetsDialog(contextAccount);
              }}
              role="menuitem"
              type="button"
            >
              {t("accounts.viewGroupAssets")}
            </button>
            <button
              onClick={() => {
                if (!contextAccount) return;
                setAccountMenu(null);
                onEditAccount(contextAccount);
              }}
              role="menuitem"
              type="button"
            >
              {t("accounts.edit")}
            </button>
            <button
              onClick={() => openTwoStepPasswordDialog(contextAccount)}
              role="menuitem"
              type="button"
            >
              {t("accounts.contextTwoStep")}
            </button>
            <button
              onClick={() => void openLoginDevicesDialog(contextAccount)}
              role="menuitem"
              type="button"
            >
              {t("accounts.contextDevices")}
            </button>
            <button
              onClick={() => void openAccountProfileDialog(contextAccount)}
              role="menuitem"
              type="button"
            >
              {t("accounts.contextProfile")}
            </button>
            <button
              onClick={() => void openAiPersonaDialog(contextAccount)}
              role="menuitem"
              type="button"
            >
              群组互动人设
            </button>
          </div>
        ) : null}
      </section>
      <Dialog open={Boolean(riskDetail)} onOpenChange={(_, data) => {
        if (!data.open && !riskSaving) setRiskDetail(null);
      }}>
        <DialogSurface className="account-risk-dialog">
          {riskDetail && <DialogBody>
            <DialogTitle>{t(riskDetail.risk.level === "restricted" ? "accounts.riskRestricted" : "accounts.riskReview")} · {riskDetail.phone || "#" + riskDetail.id}</DialogTitle>
            <DialogContent>
              <dl className="account-risk-detail">
                <dt>{t("accounts.riskReason")}</dt><dd>{riskDetail.risk.reason || riskDetail.risk.code}</dd>
                <dt>{t("accounts.riskTime")}</dt><dd>{localRecordTime(riskDetail.risk.detected_at) || "—"}</dd>
                <dt>{t("accounts.riskTask")}</dt><dd>{riskDetail.risk.task_id ? "#" + riskDetail.risk.task_id : "—"}</dd>
                <dt>{t("accounts.riskRecord")}</dt><dd>{riskDetail.risk.record_id ? "#" + riskDetail.risk.record_id : "—"}</dd>
              </dl>
              <p className="account-risk-note">{t("accounts.riskNote")}</p>
            </DialogContent>
            <DialogActions>
              <Button disabled={riskSaving} onClick={() => setRiskDetail(null)}>{t("common.cancel")}</Button>
              <Button appearance="primary" disabled={riskSaving} onClick={() => void acknowledgeRisk()}>
                {t(riskSaving ? "accounts.riskClearing" : "accounts.riskClear")}
              </Button>
            </DialogActions>
          </DialogBody>}
        </DialogSurface>
      </Dialog>
      <Dialog open={Boolean(personaAccount)} onOpenChange={(_, data) => !data.open && !personaSaving && !personaTelegramProfileSaving && !personaAccountOnlineChanging && setPersonaAccount(null)}>
        <DialogSurface className="account-persona-dialog-surface">
          <DialogBody>
            <DialogTitle>群组互动人设</DialogTitle>
            <DialogContent>
              {personaError ? <div className="task-validation-error">{personaError}</div> : null}
              {personaLoading ? <div className="group-engagement-empty">正在加载人设...</div> : <PersonaEditor
                key={personaAccount?.id}
                accountLabel={personaAccount?.display_name || personaAccount?.phone}
                disabled={personaSaving}
                telegramProfile={personaTelegramProfile}
                telegramProfileLoading={personaTelegramProfileLoading}
                telegramProfileError={personaTelegramProfileError}
                telegramProfileSaving={personaTelegramProfileSaving}
                telegramProfileDirty={personaTelegramProfileDirty}
                telegramAccountOnline={currentPersonaAccount?.status === "online"}
                telegramAccountOnlineChanging={personaAccountOnlineChanging}
                value={personaDraft}
                onChange={setPersonaDraft}
                onTelegramProfileChange={(profile) => { setPersonaTelegramProfile(profile); setPersonaTelegramProfileError(""); }}
                onTelegramProfileSave={() => void savePersonaTelegramProfile()}
                onTelegramAccountOnlineChange={(online) => void togglePersonaAccountOnline(online)}
              />}
            </DialogContent>
            <DialogActions>
              <Button disabled={personaSaving || personaTelegramProfileSaving || personaAccountOnlineChanging} onClick={() => setPersonaAccount(null)}>取消</Button>
              <Button appearance="primary" icon={<SaveRegular />} disabled={personaLoading || personaTelegramProfileLoading || personaSaving || personaTelegramProfileSaving || personaAccountOnlineChanging} onClick={() => void saveAiPersona()}>{personaSaving ? "保存中..." : "保存人设"}</Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={Boolean(twoStepAccount)} onOpenChange={(_, data) => !data.open && setTwoStepAccount(null)}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{t("appFeedback.twoStepTitle")}</DialogTitle>
            <DialogContent>
              <div className="dialog-form">
                <p>
                  {t("appFeedback.currentAccount", { account: twoStepAccount?.display_name || twoStepAccount?.phone || "-" })}
                </p>
                <Label>{t("appFeedback.currentPasswordLabel")}</Label>
                <Input
                  disabled={twoStepSaving}
                  type="password"
                  value={twoStepCurrentPassword}
                  onChange={(_, data) => setTwoStepCurrentPassword(data.value)}
                />
                <Label>{t("appFeedback.newPasswordLabel")}</Label>
                <Input
                  disabled={twoStepSaving}
                  type="password"
                  value={twoStepPassword}
                  onChange={(_, data) => setTwoStepPassword(data.value)}
                />
                <Label>{t("appFeedback.confirmNewPasswordLabel")}</Label>
                <Input
                  disabled={twoStepSaving}
                  type="password"
                  value={twoStepConfirm}
                  onChange={(_, data) => setTwoStepConfirm(data.value)}
                />
                <small className="account-dialog-hint">
                  {t("appFeedback.twoStepHint")}
                </small>
              </div>
            </DialogContent>
            <DialogActions>
              <Button
                disabled={twoStepSaving}
                onClick={() => setTwoStepAccount(null)}
              >
                {t("common.cancel")}
              </Button>
              <Button
                appearance="primary"
                disabled={twoStepSaving}
                onClick={() => void confirmTwoStepPassword()}
              >
                {twoStepSaving ? t("appFeedback.setting") : t("appFeedback.confirm")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={bulkTwoStepOpen} onOpenChange={(_, data) => !data.open && !bulkTwoStepProgress.running && setBulkTwoStepOpen(false)}>
        <DialogSurface className="account-bulk-dialog-surface">
          <DialogBody>
            <DialogTitle>{t("appFeedback.bulkTwoStepTitle")}</DialogTitle>
            <DialogContent>
              <div className="dialog-form account-bulk-dialog-form">
                <p>
                  {t("appFeedback.bulkTwoStepHint", { count: bulkTwoStepAccounts.length })}
                </p>
                <Label>{t("appFeedback.currentPasswordLabel")}</Label>
                <Input
                  disabled={bulkTwoStepProgress.running}
                  type="password"
                  value={bulkTwoStepCurrentPassword}
                  onChange={(_, data) =>
                    setBulkTwoStepCurrentPassword(data.value)
                  }
                />
                <Label>{t("appFeedback.newPasswordLabel")}</Label>
                <Input
                  disabled={bulkTwoStepProgress.running}
                  type="password"
                  value={bulkTwoStepPassword}
                  onChange={(_, data) => setBulkTwoStepPassword(data.value)}
                />
                <Label>{t("appFeedback.confirmNewPasswordLabel")}</Label>
                <Input
                  disabled={bulkTwoStepProgress.running}
                  type="password"
                  value={bulkTwoStepConfirm}
                  onChange={(_, data) => setBulkTwoStepConfirm(data.value)}
                />
                <BulkProgressPanel progress={bulkTwoStepProgress} />
              </div>
            </DialogContent>
            <DialogActions>
              <Button
                disabled={bulkTwoStepProgress.running}
                onClick={() => setBulkTwoStepOpen(false)}
              >
                {t("tgResources.close")}
              </Button>
              <Button
                appearance="primary"
                disabled={bulkTwoStepProgress.running}
                onClick={() => void runBulkTwoStepPassword()}
              >
                {bulkTwoStepProgress.running ? t("appFeedback.setting") : t("appFeedback.startSetting")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={bulkHardenOpen} onOpenChange={(_, data) => !data.open && !bulkHardenProgress.running && setBulkHardenOpen(false)}>
        <DialogSurface className="account-bulk-dialog-surface">
          <DialogBody>
            <DialogTitle>{t("appFeedback.bulkSessionHardenTitle")}</DialogTitle>
            <DialogContent>
              <div className="dialog-form account-bulk-dialog-form">
                <p>{t("appFeedback.bulkSessionHardenHint", { count: bulkHardenAccounts.length })}</p>
                <small className="account-dialog-hint">{t("appFeedback.sessionHardenExplain")}</small>
                <BulkProgressPanel progress={bulkHardenProgress} />
              </div>
            </DialogContent>
            <DialogActions>
              <Button disabled={bulkHardenProgress.running} onClick={() => setBulkHardenOpen(false)}>
                {t("tgResources.close")}
              </Button>
              <Button appearance="primary" disabled={bulkHardenProgress.running} onClick={() => void runBulkHardenSession()}>
                {bulkHardenProgress.running ? t("appFeedback.hardening") : t("appFeedback.startHardening")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={bulkProfileOpen} onOpenChange={(_, data) => !data.open && !bulkProfileProgress.running && setBulkProfileOpen(false)}>
        <DialogSurface className="account-bulk-dialog-surface">
          <DialogBody>
            <DialogTitle>{t("appFeedback.bulkProfileTitle")}</DialogTitle>
            <DialogContent>
              <div className="dialog-form account-bulk-dialog-form">
                <p>
                  {t("appFeedback.bulkProfileHint", { count: bulkProfileAccounts.length })}
                </p>
                <div className="account-bulk-profile-fields" role="group" aria-labelledby="bulk-profile-fields">
                  <Label id="bulk-profile-fields">{t("appFeedback.bulkProfileFields")}</Label>
                  {(["avatar", "username", "bio"] as const).map((field) => (
                    <Checkbox
                      key={field}
                      label={t(`appFeedback.${field}`)}
                      checked={bulkProfileFields[field]}
                      disabled={bulkProfileProgress.running}
                      onChange={(_, data) =>
                        setBulkProfileFields((current) => ({ ...current, [field]: data.checked === true }))
                      }
                    />
                  ))}
                </div>
                {bulkProfileFields.avatar && (
                  <>
                    <Label htmlFor="bulk-profile-directory">{t("appFeedback.avatarDirectory")}</Label>
                    <div className="account-bulk-inline-row">
                      <Input
                        id="bulk-profile-directory"
                        disabled={bulkProfileProgress.running || bulkProfileImageLoading}
                        value={bulkProfileDirectory}
                        onChange={(_, data) => {
                          setBulkProfileDirectory(data.value);
                          setBulkProfileImages([]);
                        }}
                      />
                      <Button
                        disabled={bulkProfileProgress.running || bulkProfileImageLoading}
                        onClick={() => void chooseBulkProfileDirectory()}
                      >
                        {bulkProfileImageLoading ? t("appFeedback.reading") : t("appFeedback.chooseDirectory")}
                      </Button>
                      <Button
                        disabled={bulkProfileProgress.running || bulkProfileImageLoading || !bulkProfileDirectory.trim()}
                        onClick={() => void loadBulkProfileImages(bulkProfileDirectory)}
                      >
                        {t("appFeedback.read")}
                      </Button>
                    </div>
                    <small className="account-dialog-hint">
                      {bulkProfileImages.length
                        ? t("appFeedback.avatarImagesLoadedHint", { count: bulkProfileImages.length })
                        : t("appFeedback.avatarImagesRequired")}
                    </small>
                  </>
                )}
                {bulkProfileFields.username && (
                  <>
                    <Label htmlFor="bulk-profile-rule">{t("appFeedback.usernameRule")}</Label>
                    <select
                      id="bulk-profile-rule"
                      disabled={bulkProfileProgress.running}
                      value={bulkProfileRule}
                      onChange={(event) => setBulkProfileRule(event.target.value as BulkUsernameRule)}
                    >
                      <option value="random_prefix_sequence">{t("appFeedback.usernameRulePrefixSequence")}</option>
                      <option value="random_prefix_phone">{t("appFeedback.usernameRulePrefixPhone")}</option>
                      <option value="name_phone">{t("appFeedback.usernameRuleNamePhone")}</option>
                      <option value="random_prefix_digits">{t("appFeedback.usernameRulePrefixDigits")}</option>
                    </select>
                    {bulkProfileRule !== "name_phone" && (
                      <div className="account-bulk-rule-grid">
                        <label>
                          <span>{t("appFeedback.randomPrefixLength")}</span>
                          <Input
                            disabled={bulkProfileProgress.running}
                            type="number"
                            value={bulkProfilePrefixLength}
                            onChange={(_, data) => setBulkProfilePrefixLength(data.value)}
                          />
                        </label>
                        {bulkProfileRule === "random_prefix_sequence" && (
                          <label>
                            <span>{t("appFeedback.sequenceStart")}</span>
                            <Input
                              disabled={bulkProfileProgress.running}
                              type="number"
                              value={bulkProfileSequenceStart}
                              onChange={(_, data) => setBulkProfileSequenceStart(data.value)}
                            />
                          </label>
                        )}
                        {bulkProfileRule === "random_prefix_digits" && (
                          <label>
                            <span>{t("appFeedback.randomDigitsLength")}</span>
                            <Input
                              disabled={bulkProfileProgress.running}
                              type="number"
                              value={bulkProfileRandomDigitLength}
                              onChange={(_, data) => setBulkProfileRandomDigitLength(data.value)}
                            />
                          </label>
                        )}
                      </div>
                    )}
                  </>
                )}
                {bulkProfileFields.bio && (
                  <>
                    <Label htmlFor="bulk-profile-bio">{t("appFeedback.bio")}</Label>
                    <textarea
                      className="account-bulk-profile-bio"
                      id="bulk-profile-bio"
                      rows={3}
                      required
                      placeholder={t("appFeedback.bulkProfileBioPlaceholder")}
                      disabled={bulkProfileProgress.running}
                      value={bulkProfileBio}
                      onChange={(event) => setBulkProfileBio(event.target.value)}
                    />
                  </>
                )}
                <BulkProgressPanel progress={bulkProfileProgress} />
              </div>
            </DialogContent>
            <DialogActions>
              <Button
                disabled={bulkProfileProgress.running}
                onClick={() => setBulkProfileOpen(false)}
              >
                {t("tgResources.close")}
              </Button>
              <Button
                appearance="primary"
                disabled={!canRunBulkProfile}
                onClick={() => void runBulkProfileUpdate()}
              >
                {bulkProfileProgress.running ? t("appFeedback.setting") : t("appFeedback.startSetting")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={Boolean(devicesAccount)} onOpenChange={(_, data) => !data.open && setDevicesAccount(null)}>
        <DialogSurface className="account-devices-dialog-surface">
          <DialogBody>
            <DialogTitle>{t("appFeedback.devicesTitle")}</DialogTitle>
            <DialogContent>
              <div className="account-devices-dialog">
                <p>
                  {t("appFeedback.currentAccount", { account: devicesAccount?.display_name || devicesAccount?.phone || "-" })}
                </p>
                {devicesLoading ? (
                  <div className="empty-state">{t("appFeedback.loadingDevices")}</div>
                ) : devicesError ? (
                  <strong className="error-text">{devicesError}</strong>
                ) : loginDevices.length === 0 ? (
                  <div className="empty-state">{t("appFeedback.noDevices")}</div>
                ) : (
                  <div className="account-device-list">
                    {loginDevices.map((device, index) => (
                      <div
                        className={
                          device.current
                            ? "account-device-card current"
                            : "account-device-card"
                        }
                        key={`${device.api_id}-${device.ip}-${index}`}
                      >
                        <div className="account-device-card-top">
                          <strong>
                            {device.device_model ||
                              device.app_name ||
                              t("appFeedback.unknownDevice")}
                          </strong>
                          {device.current && <span>{t("appFeedback.currentSession")}</span>}
                        </div>
                        <p>
                          {[
                            device.platform,
                            device.system_version,
                            device.app_name,
                            device.app_version,
                          ]
                            .filter(Boolean)
                            .join(" · ") || t("appFeedback.deviceInfoMissing")}
                        </p>
                        <small>
                          IP: {device.ip || "-"} · {t("appFeedback.region")}:
                          {[device.country, device.region]
                            .filter(Boolean)
                            .join(" ") || "-"}
                        </small>
                        <small>
                          {t("appFeedback.created")}: {device.date_created || "-"} · {t("appFeedback.active")}:
                          {device.date_active || "-"}
                        </small>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setDevicesAccount(null)}>{t("tgResources.close")}</Button>
              <Button
                appearance="primary"
                disabled={!devicesAccount || devicesLoading}
                onClick={() =>
                  devicesAccount && void openLoginDevicesDialog(devicesAccount)
                }
              >
                {t("tgResources.refresh")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={Boolean(groupAssetsAccount)} onOpenChange={(_, data) => !data.open && setGroupAssetsAccount(null)}>
        <DialogSurface className="account-group-assets-dialog-surface">
          <DialogBody>
            <DialogTitle>{t("accounts.groupAssetsTitle")}</DialogTitle>
            <DialogContent>
              <div className="account-group-assets-dialog">
                <p>
                  {t("appFeedback.currentAccount", { account: groupAssetsAccount?.display_name || groupAssetsAccount?.phone || "-" })}
                </p>
                {groupAssetsLoading ? (
                  <div className="empty-state">{t("accounts.loadingGroupAssets")}</div>
                ) : groupAssetsError ? (
                  <strong className="error-text">{groupAssetsError}</strong>
                ) : groupAssets.length === 0 ? (
                  <div className="empty-state">{t("accounts.noGroupAssets")}</div>
                ) : (
                  <div className="account-group-assets-list">
                    {groupAssets.map((asset, index) => (
                      <div className="account-group-asset-card" key={`${asset.tg_chat_id}-${index}`}>
                        <div className="account-group-asset-card-top">
                          <strong>{asset.title || t("accounts.untitledGroup")}</strong>
                          <span className={`status-chip group-asset-status-${asset.status}`}>
                            {asset.status === "active" ? t("accounts.groupAssetActive") : asset.status}
                          </span>
                        </div>
                        {asset.link && (
                          <p className="account-group-asset-link">
                            <a href={asset.link} target="_blank" rel="noopener noreferrer">{asset.link}</a>
                          </p>
                        )}
                        <small>
                          {t("accounts.groupAssetMembers")}: {asset.member_count.toLocaleString()} ·
                          {t("accounts.groupAssetSyncedAt")}: {asset.synced_at || "-"}
                        </small>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setGroupAssetsAccount(null)}>{t("tgResources.close")}</Button>
              <Button
                appearance="primary"
                disabled={!groupAssetsAccount || groupAssetsSyncing}
                onClick={() => groupAssetsAccount && void syncGroupAssets(groupAssetsAccount)}
              >
                {groupAssetsSyncing ? t("accounts.syncing") : t("tgResources.refresh")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={Boolean(profileAccount)} onOpenChange={(_, data) => !data.open && closeAccountProfileDialog()}>
        <DialogSurface className="account-profile-dialog-surface">
          <DialogBody>
            <DialogTitle>{t("appFeedback.profileTitle")}</DialogTitle>
            <DialogContent className="account-profile-dialog-content">
              {profileLoading ? (
                <div className="empty-state account-profile-loading">
                  {t("appFeedback.loadingProfile")}
                </div>
              ) : (
                <div className="account-profile-dialog">
                  <section className="account-profile-hero compact">
                    <input
                      accept="image/*"
                      hidden
                      onChange={(event) =>
                        void handleProfileAvatarChange(
                          event.target.files?.[0] || null,
                        )
                      }
                      ref={profileAvatarInputRef}
                      type="file"
                    />
                    <button
                      className="account-profile-avatar-button"
                      onClick={() => profileAvatarInputRef.current?.click()}
                      type="button"
                    >
                      <div className="account-profile-avatar-preview large">
                        {profileDraft.avatarPreviewUrl ? (
                          <img
                            alt={t("appFeedback.avatarPreview")}
                            src={profileDraft.avatarPreviewUrl}
                          />
                        ) : (
                          <span>{t("appFeedback.noAvatar")}</span>
                        )}
                      </div>
                    </button>
                    {profileAvatarProcessing ? (
                      <small className="account-profile-avatar-hint">
                        {t("appFeedback.avatarProcessing")}
                      </small>
                    ) : profileDraft.avatarFile ? (
                      <small className="account-profile-avatar-hint">
                        {t("appFeedback.avatarProcessedHint")}
                      </small>
                    ) : (
                      <small className="account-profile-avatar-hint">
                        {t("appFeedback.avatarAutoHint")}
                      </small>
                    )}
                    {profileDraft.avatarFile ? (
                      <button
                        className="account-profile-reset-avatar"
                        onClick={() => void handleProfileAvatarChange(null)}
                        type="button"
                      >
                        {t("appFeedback.restoreAvatar")}
                      </button>
                    ) : null}
                    <div className="account-profile-hero-copy">
                      <h3>
                        {profileDraft.full_name ||
                          profileAccount?.display_name ||
                          profileAccount?.phone ||
                          t("appFeedback.unnamedAccount")}
                      </h3>
                      <p>
                        {profileAccount
                          ? profileAccount.status === "online"
                            ? t("appFeedback.online")
                            : formatAccountStatus(profileAccount.status || "")
                          : "-"}
                      </p>
                    </div>
                  </section>
                  <section className="account-profile-field-list">
                    <label className="account-profile-inline-field">
                      <span>{t("appFeedback.bio")}</span>
                      <textarea
                        className="account-profile-bio"
                        value={profileDraft.bio}
                        onChange={(event) =>
                          setProfileDraft((current) => ({
                            ...current,
                            bio: event.target.value,
                          }))
                        }
                      />
                    </label>
                    <label className="account-profile-inline-field">
                      <span>{t("appFeedback.fullName")}</span>
                      <Input
                        value={profileDraft.full_name}
                        onChange={(_, data) =>
                          setProfileDraft((current) => ({
                            ...current,
                            full_name: data.value,
                          }))
                        }
                      />
                    </label>
                    <div className="account-profile-inline-field readonly">
                      <span>{t("appFeedback.phoneLabel")}</span>
                      <div className="account-profile-field-value">
                        {profileAccount?.phone || "-"}
                      </div>
                    </div>
                    <label className="account-profile-inline-field">
                      <span>{t("appFeedback.username")}</span>
                      <Input
                        placeholder="username"
                        value={profileDraft.username}
                        onChange={(_, data) =>
                          setProfileDraft((current) => ({
                            ...current,
                            username: data.value.replace(/^@+/, ""),
                          }))
                        }
                      />
                    </label>
                  </section>
                </div>
              )}
              {profileError ? (
                <strong className="error-text">{profileError}</strong>
              ) : null}
            </DialogContent>
            <DialogActions>
              <Button onClick={closeAccountProfileDialog}>{t("common.cancel")}</Button>
              <Button
                appearance="primary"
                disabled={
                  profileLoading ||
                  profileSaving ||
                  profileAvatarProcessing ||
                  !profileAccount
                }
                onClick={() => void saveAccountProfile()}
              >
                {profileSaving ? t("appFeedback.saving") : t("appFeedback.saveProfile")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      {draggingSelectedAccounts && dragPointer ? (
        <div
          className="account-bulk-drag-ghost"
          style={{ left: dragPointer.x, top: dragPointer.y }}
        >
          {t("accounts.moveGhost", { count: selectedCount })}
        </div>
      ) : null}
    </div>
  );
}

function BulkProgressPanel({ progress }: { progress: BulkProgress }) {
  const { t } = useI18n();
  if (!progress.total && !progress.message && progress.errors.length === 0)
    return null;
  const percent = progress.total
    ? Math.round((progress.done / progress.total) * 100)
    : 0;
  return (
    <div className="account-bulk-progress-panel">
      <div className="bulk-progress-overview">
        <div className="bulk-progress-bar-head">
          <span>{progress.message || t("appFeedback.progressWaiting")}</span>
          <strong>
            {progress.done} / {progress.total}
          </strong>
        </div>
        <div className="bulk-progress-track">
          <div
            className="bulk-progress-fill"
            style={{ width: `${percent}%` }}
          />
        </div>
        <div className="bulk-progress-percent">
          {percent}%
          {progress.current
            ? ` · ${t("appFeedback.progressCurrent", { value: progress.current })}`
            : ""}
        </div>
      </div>
      <div className="bulk-progress-stats-grid">
        <div>
          <span>{t("appFeedback.progressSuccess")}</span>
          <strong>{progress.success}</strong>
        </div>
        <div>
          <span>{t("appFeedback.progressFailed")}</span>
          <strong>{progress.failed}</strong>
        </div>
      </div>
      {progress.errors.length > 0 ? (
        <div className="account-bulk-error-list">
          {progress.errors.map((item, index) => (
            <div key={`${item}-${index}`}>{item}</div>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function AccountGroupCard({
  apiName = "",
  count,
  description = "",
  dragActive = false,
  groupId,
  name,
  onClick,
  onDelete,
  onEdit,
  proxyName = "",
  riskPolicy = "-",
  selected = false,
}: {
  apiName?: string;
  count: number;
  description?: string;
  dragActive?: boolean;
  groupId: number;
  name: string;
  onClick: () => void;
  onDelete?: (event: React.MouseEvent) => void;
  onEdit?: (event: React.MouseEvent) => void;
  proxyName?: string;
  riskPolicy?: string;
  selected?: boolean;
}) {
  void description;
  const { t } = useI18n();
  const unset = t("accounts.unconfigured");
  const riskPolicyLabel = riskPolicy || t("accounts.noRisk");
  return (
    <div
      className={
        dragActive
          ? selected
            ? "account-group-card selected drag-active"
            : "account-group-card drag-active"
          : selected
            ? "account-group-card selected"
            : "account-group-card"
      }
      data-account-group-id={String(groupId)}
      onClick={onClick}
    >
      <div className="account-group-topbar">
        <strong className="account-group-title">{name}</strong>
        {(onEdit || onDelete) && (
          <div className="account-group-actions">
            {onEdit && (
              <button
                className="task-icon-button edit"
                onClick={onEdit}
                title={t("accounts.edit")}
                type="button"
              >
                <EditTaskIcon />
              </button>
            )}
            {onDelete && (
              <button
                className="task-icon-button delete"
                onClick={onDelete}
                title={t("accounts.delete")}
                type="button"
              >
                <DeleteTaskIcon />
              </button>
            )}
          </div>
        )}
      </div>
      <div className="account-group-body">
        <div className="account-group-info-block">
          <span className="account-group-info-line">
            {t("accounts.proxyConfig", { value: proxyName || unset })}
          </span>
          <span className="account-group-info-line muted">
            {t("accounts.apiConfig", { value: apiName || unset })}
          </span>
          <span className="account-group-info-line muted">
            {t("accounts.riskTemplate", { value: riskPolicyLabel })}
          </span>
        </div>
        <div
          className={
            selected
              ? "account-group-corner-status selected"
              : "account-group-corner-status"
          }
        >
          <strong>{count}</strong>
        </div>
      </div>
    </div>
  );
}

function LoginAccountDialog({
  accountGroups,
  apiProfiles,
  onChange,
  onClose,
  onConfirmCode,
  onConfirmPassword,
  onResendCode,
  onSave,
  onStart,
  open,
  proxies,
  proxySubscriptions,
  value,
}: {
  accountGroups: AccountGroup[];
  apiProfiles: ApiProfile[];
  onChange: (value: LoginAccountDraft) => void;
  onClose: () => void;
  onConfirmCode: () => void;
  onConfirmPassword: () => void;
  onResendCode: () => void;
  onSave: () => void;
  onStart: () => void;
  open: boolean;
  proxies: ProxyRow[];
  proxySubscriptions: ProxySubscriptionRow[];
  value: LoginAccountDraft;
}) {
  const { t } = useI18n();
  const proxyOptions = splitProxyOptions(proxies);
  const visibleProxies =
    value.proxy_source === "subscription"
      ? proxyOptions.subscription
      : proxyOptions.manual;
  const loginApiProfiles = apiProfiles.filter(
    (profile) => profile.name === "Web Z" || profile.name === "Desktop",
  );
  return (
    <Dialog open={open} onOpenChange={(_, data) => !data.open && onClose()}>
      <DialogSurface>
        <DialogBody>
          <DialogTitle>{t("appFeedback.loginAddAccountTitle")}</DialogTitle>
          <DialogContent>
            <div className="dialog-form">
              <p className="required-hint">
                {t("appFeedback.loginAddAccountHint")}
              </p>
              <Label>
                {t("appFeedback.phoneLabel")} <span className="required-mark">*</span>
              </Label>
              <div className="account-session-row">
                <Input
                  className="account-session-input"
                  disabled={Boolean(value.login_id) || value.loading}
                  placeholder={t("appFeedback.examplePhone")}
                  value={value.phone}
                  onChange={(_, data) =>
                    onChange({ ...value, phone: data.value })
                  }
                />
                <Button
                  appearance="primary"
                  disabled={value.loading || Boolean(value.login_id)}
                  onClick={onStart}
                >
                  {value.login_id ? t("appFeedback.sent") : t("appFeedback.sendCode")}
                </Button>
              </div>
              <Label>{t("appFeedback.accountGroupLabel")}</Label>
              <select
                disabled={Boolean(value.login_id) && !value.authorized}
                value={value.group_id}
                onChange={(event) =>
                  onChange({ ...value, group_id: event.target.value })
                }
              >
                <option value="">{t("appFeedback.ungrouped")}</option>
                {accountGroups.map((group) => (
                  <option key={group.id} value={String(group.id)}>
                    {group.name}
                  </option>
                ))}
              </select>
              <Label>{t("appFeedback.accountApiProfile")}</Label>
              <select
                disabled={Boolean(value.login_id) && !value.authorized}
                value={value.api_profile_id}
                onChange={(event) =>
                  onChange({ ...value, api_profile_id: event.target.value })
                }
              >
                <option value="">{t("appFeedback.defaultFollowGroup")}</option>
                {loginApiProfiles.map((profile) => (
                  <option key={profile.id} value={String(profile.id)}>
                    {profile.name}
                  </option>
                ))}
              </select>
              <Label>{t("appFeedback.proxyLabel")}</Label>
              <label className="account-proxy-field">
                <div className="account-proxy-picker-grid">
                  <select
                    disabled={Boolean(value.login_id) && !value.authorized}
                    value={value.proxy_source}
                    onChange={(event) =>
                      onChange({
                        ...value,
                        proxy_source: event.target
                          .value as LoginAccountDraft["proxy_source"],
                        proxy_id: "",
                      })
                    }
                  >
                    <option value="inherit">{t("appFeedback.inheritGroup")}</option>
                    <option value="subscription">{t("appFeedback.subscriptionProxy")}</option>
                    <option value="manual">{t("appFeedback.manualProxy")}</option>
                  </select>
                  <select
                    disabled={
                      value.proxy_source === "inherit" ||
                      (Boolean(value.login_id) && !value.authorized)
                    }
                    value={value.proxy_id}
                    onChange={(event) =>
                      onChange({ ...value, proxy_id: event.target.value })
                    }
                  >
                    <option value="">
                      {value.proxy_source === "inherit"
                        ? t("appFeedback.followGroupSetting")
                        : t("appFeedback.chooseProxy")}
                    </option>
                    {visibleProxies.map((proxy) => (
                      <option key={proxy.id} value={String(proxy.id)}>
                        {proxyOptionLabel(proxy, proxySubscriptions, t)}
                      </option>
                    ))}
                  </select>
                </div>
                <small className="account-proxy-field-hint">
                  {t("appFeedback.proxyPickerHint")}
                </small>
              </label>
              {value.login_id && !value.authorized ? (
                <>
                  <Label>
                    {t("appFeedback.codeLabel")} <span className="required-mark">*</span>
                  </Label>
                  <div className="account-session-row">
                    <Input
                      className="account-session-input"
                      disabled={value.loading || value.password_required}
                      value={value.code}
                      onChange={(_, data) =>
                        onChange({ ...value, code: data.value })
                      }
                    />
                    <Button
                      appearance="primary"
                      disabled={value.loading || value.password_required}
                      onClick={onConfirmCode}
                    >
                      {t("appFeedback.login")}
                    </Button>
                    <Button
                      disabled={
                        value.loading ||
                        value.password_required ||
                        value.resend_cooldown_seconds > 0
                      }
                      onClick={onResendCode}
                    >
                      {value.resend_cooldown_seconds > 0
                        ? t("appFeedback.resendCodeCountdown", {
                            seconds: value.resend_cooldown_seconds,
                          })
                        : t("appFeedback.resendCode")}
                    </Button>
                  </div>
                  <small className="account-dialog-hint">
                    {t("appFeedback.resendCodeHint")}
                  </small>
                </>
              ) : null}
              {value.password_required && !value.authorized ? (
                <>
                  <Label>
                    {t("appFeedback.twoStepPasswordLabel")} <span className="required-mark">*</span>
                  </Label>
                  <div className="account-session-row">
                    <Input
                      className="account-session-input"
                      disabled={value.loading}
                      type="password"
                      value={value.password}
                      onChange={(_, data) =>
                        onChange({ ...value, password: data.value })
                      }
                    />
                    <Button
                      appearance="primary"
                      disabled={value.loading}
                      onClick={onConfirmPassword}
                    >
                      {t("appFeedback.confirmTwoStepPassword")}
                    </Button>
                  </div>
                </>
              ) : null}
              {value.authorized ? (
                <>
                  <strong className="success-text">
                    {t("appFeedback.loginSuccessSaveHint")}
                  </strong>
                  <Label>{t("appFeedback.accountRemark")}</Label>
                  <Input
                    value={value.display_name}
                    onChange={(_, data) =>
                      onChange({ ...value, display_name: data.value })
                    }
                  />
                  <Label>{t("appFeedback.sessionPath")}</Label>
                  <Input readOnly value={value.session_path} />
                </>
              ) : null}
              {value.message ? (
                <small className="account-dialog-hint">{value.message}</small>
              ) : null}
            </div>
          </DialogContent>
          <DialogActions>
            <Button disabled={value.loading} onClick={onClose}>
              {t("common.cancel")}
            </Button>
            <Button
              appearance="primary"
              disabled={!value.authorized || value.loading}
              onClick={onSave}
            >
              {t("appFeedback.saveAccount")}
            </Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}

function AccountDialogs({
  accountDeleteOpen,
  accountDraft,
  accountEditing,
  accountGroups,
  accountOpen,
  apiProfiles,
  groupDeleteOpen,
  groupDraft,
  groupEditing,
  groupOpen,
  onAccountChange,
  onAccountSave,
  onCloseAccount,
  onCloseAccountDelete,
  onCloseGroup,
  onCloseGroupDelete,
  onConfirmAccountDelete,
  onConfirmGroupDelete,
  onGroupChange,
  onGroupSave,
  proxies,
  riskTemplates,
}: {
  accountDeleteOpen: boolean;
  accountDraft: AccountDraft;
  accountEditing: boolean;
  accountGroups: AccountGroup[];
  accountOpen: boolean;
  apiProfiles: ApiProfile[];
  groupDeleteOpen: boolean;
  groupDraft: {
    name: string;
    description: string;
    api_profile_id: string;
    default_proxy_id: string;
    risk_policy: string;
  };
  groupEditing: boolean;
  groupOpen: boolean;
  onAccountChange: (draft: AccountDraft) => void;
  onAccountSave: () => void;
  onCloseAccount: () => void;
  onCloseAccountDelete: () => void;
  onCloseGroup: () => void;
  onCloseGroupDelete: () => void;
  onConfirmAccountDelete: () => void;
  onConfirmGroupDelete: () => void;
  onGroupChange: (draft: {
    name: string;
    description: string;
    api_profile_id: string;
    default_proxy_id: string;
    risk_policy: string;
  }) => void;
  onGroupSave: () => void;
  proxies: ProxyRow[];
  riskTemplates: RiskRow[];
}) {
  const { t } = useI18n();
  async function chooseSessionFile() {
    const sessionPath = await window.pywebview?.api?.choose_session?.();
    if (sessionPath)
      onAccountChange({ ...accountDraft, session_path: sessionPath });
  }

  const selectedGroupName =
    accountGroups.find((group) => String(group.id) === accountDraft.group_id)
      ?.name ?? t("appFeedback.ungrouped");

  return (
    <>
      <Dialog open={groupOpen} onOpenChange={(_, data) => !data.open && onCloseGroup()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>
              {groupEditing ? t("appFeedback.editGroup") : t("appFeedback.newGroup")}
            </DialogTitle>
            <DialogContent>
              <div className="dialog-form">
                <Label>{t("appFeedback.groupName")}</Label>
                <Input
                  value={groupDraft.name}
                  onChange={(_, data) =>
                    onGroupChange({ ...groupDraft, name: data.value })
                  }
                />
                <Label>{t("appFeedback.groupDescription")}</Label>
                <Input
                  value={groupDraft.description}
                  onChange={(_, data) =>
                    onGroupChange({ ...groupDraft, description: data.value })
                  }
                />
                <Label>{t("appFeedback.apiConfig")}</Label>
                <select
                  value={groupDraft.api_profile_id}
                  onChange={(event) =>
                    onGroupChange({
                      ...groupDraft,
                      api_profile_id: event.target.value,
                    })
                  }
                >
                  <option value="">{t("appFeedback.unset")}</option>
                  {apiProfiles.map((profile) => (
                    <option key={profile.id} value={String(profile.id)}>
                      {profile.name}
                    </option>
                  ))}
                </select>
                <Label>{t("appFeedback.defaultProxy")}</Label>
                <select
                  value={groupDraft.default_proxy_id}
                  onChange={(event) =>
                    onGroupChange({
                      ...groupDraft,
                      default_proxy_id: event.target.value,
                    })
                  }
                >
                  <option value="">{t("appFeedback.unset")}</option>
                  {proxies.map((proxy) => (
                    <option key={proxy.id} value={String(proxy.id)}>
                      {proxy.name}
                    </option>
                  ))}
                </select>
                <Label>{t("appFeedback.riskTemplate")}</Label>
                <select
                  value={groupDraft.risk_policy}
                  onChange={(event) =>
                    onGroupChange({
                      ...groupDraft,
                      risk_policy: event.target.value,
                    })
                  }
                >
                  {riskTemplates.map((template) => (
                    <option key={template.key} value={template.key}>
                      {template.name}
                    </option>
                  ))}
                </select>
              </div>
            </DialogContent>
            <DialogActions>
              <Button onClick={onCloseGroup}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onGroupSave}>
                {t("appFeedback.saveGroup")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={accountOpen} onOpenChange={(_, data) => !data.open && onCloseAccount()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>
              {accountEditing ? t("appFeedback.editAccount") : t("appFeedback.newAccount")}
            </DialogTitle>
            <DialogContent>
              <div className="dialog-form">
                <Label>{t("appFeedback.phoneLabel")}</Label>
                <Input
                  placeholder={t("appFeedback.examplePhone")}
                  value={accountDraft.phone}
                  onChange={(_, data) =>
                    onAccountChange({ ...accountDraft, phone: data.value })
                  }
                />
                <Label>{t("appFeedback.accountRemark")}</Label>
                <Input
                  value={accountDraft.display_name}
                  onChange={(_, data) =>
                    onAccountChange({
                      ...accountDraft,
                      display_name: data.value,
                    })
                  }
                />
                <Label>{t("appFeedback.apiConfig")}</Label>
                <select
                  value={accountDraft.api_profile_id}
                  onChange={(event) =>
                    onAccountChange({
                      ...accountDraft,
                      api_profile_id: event.target.value,
                    })
                  }
                >
                  <option value="">{t("appFeedback.unset")}</option>
                  {apiProfiles.map((profile) => (
                    <option key={profile.id} value={String(profile.id)}>
                      {profile.name}
                    </option>
                  ))}
                </select>
                <Label>{t("appFeedback.proxyLabel")}</Label>
                <select
                  value={accountDraft.proxy_id}
                  onChange={(event) =>
                    onAccountChange({
                      ...accountDraft,
                      proxy_id: event.target.value,
                    })
                  }
                >
                  <option value="">{t("appFeedback.unset")}</option>
                  {proxies.map((proxy) => (
                    <option key={proxy.id} value={String(proxy.id)}>
                      {proxy.name}
                    </option>
                  ))}
                </select>
                <p>{t("appFeedback.currentGroup", { group: selectedGroupName })}</p>
              </div>
            </DialogContent>
            <DialogActions>
              <Button onClick={onCloseAccount}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onAccountSave}>
                {t("appFeedback.saveAccount")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={groupDeleteOpen} onOpenChange={(_, data) => !data.open && onCloseGroupDelete()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{t("appFeedback.deleteGroupTitle")}</DialogTitle>
            <DialogContent>
              <p>{t("appFeedback.deleteGroupConfirm")}</p>
            </DialogContent>
            <DialogActions>
              <Button onClick={onCloseGroupDelete}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onConfirmGroupDelete}>
                {t("common.confirmDelete")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={accountDeleteOpen} onOpenChange={(_, data) => !data.open && onCloseAccountDelete()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{t("appFeedback.deleteAccountTitle")}</DialogTitle>
            <DialogContent>
              <p>{t("appFeedback.deleteAccountConfirm")}</p>
            </DialogContent>
            <DialogActions>
              <Button onClick={onCloseAccountDelete}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onConfirmAccountDelete}>
                {t("common.confirmDelete")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
    </>
  );
}

function ProxyDialogs({
  bulkOpen,
  bulkText,
  deleteOpen,
  draft,
  editing,
  feedback,
  onBulkChange,
  onBulkSave,
  onChange,
  onCloseBulk,
  onCloseDelete,
  onCloseProxy,
  onConfirmDelete,
  onSave,
  proxyOpen,
}: {
  bulkOpen: boolean;
  bulkText: string;
  deleteOpen: boolean;
  draft: ProxyDraft;
  editing: boolean;
  feedback: { tone: "success" | "error"; text: string } | null;
  onBulkChange: (value: string) => void;
  onBulkSave: () => void;
  onChange: (draft: ProxyDraft) => void;
  onCloseBulk: () => void;
  onCloseDelete: () => void;
  onCloseProxy: () => void;
  onConfirmDelete: () => void;
  onSave: () => void;
  proxyOpen: boolean;
}) {
  const { t } = useI18n();
  return (
    <>
      <Dialog open={proxyOpen} onOpenChange={(_, data) => !data.open && onCloseProxy()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{editing ? t("proxies.editProxyTitle") : t("proxies.newProxyTitle")}</DialogTitle>
            <DialogContent>
              <div className="dialog-form">
                <p className="required-hint">
                  {t("accounts.requiredFieldsHint")}
                </p>
                <Label>
                  {t("proxies.proxyNameLabel")} <span className="required-mark">*</span>
                </Label>
                <Input
                  value={draft.name}
                  onChange={(_, data) =>
                    onChange({ ...draft, name: data.value })
                  }
                />
                <Label>
                  {t("proxies.proxyTypeLabel")} <span className="required-mark">*</span>
                </Label>
                <Input value="SOCKS5" readOnly />
                <Label>
                  {t("proxies.proxyHostLabel")} <span className="required-mark">*</span>
                </Label>
                <Input
                  placeholder={t("proxies.proxyHostPlaceholder")}
                  value={draft.proxy_host}
                  onChange={(_, data) =>
                    onChange({ ...draft, proxy_host: data.value })
                  }
                />
                <Label>
                  {t("proxies.proxyPortLabel")} <span className="required-mark">*</span>
                </Label>
                <Input
                  placeholder={t("proxies.proxyPortPlaceholder")}
                  value={draft.proxy_port}
                  onChange={(_, data) =>
                    onChange({ ...draft, proxy_port: data.value })
                  }
                />
                <Label>{t("proxies.proxyUsernameLabel")}</Label>
                <Input
                  placeholder={t("proxies.optionalPlaceholder")}
                  value={draft.username}
                  onChange={(_, data) =>
                    onChange({ ...draft, username: data.value })
                  }
                />
                <Label>{t("proxies.proxyPasswordLabel")}</Label>
                <Input
                  placeholder={t("proxies.optionalPlaceholder")}
                  type="password"
                  value={draft.password}
                  onChange={(_, data) =>
                    onChange({ ...draft, password: data.value })
                  }
                />
              </div>
            </DialogContent>
            <DialogActions>
              {feedback?.text ? (
                <div
                  className={
                    feedback.tone === "error"
                      ? "dialog-inline-feedback error"
                      : "dialog-inline-feedback success"
                  }
                >
                  {feedback.text}
                </div>
              ) : (
                <div className="dialog-inline-feedback" />
              )}
              <Button onClick={onCloseProxy}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onSave}>
                {t("proxies.saveProxy")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={bulkOpen} onOpenChange={(_, data) => !data.open && onCloseBulk()}>
        <DialogSurface className="proxy-bulk-dialog-surface">
          <DialogBody>
            <DialogTitle>{t("proxies.bulkImportTitle")}</DialogTitle>
            <DialogContent>
              <div className="dialog-form proxy-bulk-dialog-form">
                <p>
                  {t("proxies.bulkImportHint")}
                </p>
                <textarea
                  value={bulkText}
                  onChange={(event) => onBulkChange(event.target.value)}
                  placeholder={t("proxies.bulkImportPlaceholder")}
                />
              </div>
            </DialogContent>
            <DialogActions>
              {feedback?.text ? (
                <div
                  className={
                    feedback.tone === "error"
                      ? "dialog-inline-feedback error"
                      : "dialog-inline-feedback success"
                  }
                >
                  {feedback.text}
                </div>
              ) : (
                <div className="dialog-inline-feedback" />
              )}
              <Button onClick={onCloseBulk}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onBulkSave}>
                {t("proxies.startImport")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={deleteOpen} onOpenChange={(_, data) => !data.open && onCloseDelete()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{t("proxies.deleteTitle")}</DialogTitle>
            <DialogContent>
              <p>{t("proxies.deleteConfirm")}</p>
            </DialogContent>
            <DialogActions>
              <Button onClick={onCloseDelete}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onConfirmDelete}>
                {t("common.confirmDelete")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
    </>
  );
}

function RiskDialogs({
  deleteOpen,
  draft,
  editing,
  onChange,
  onCloseDelete,
  onCloseTemplate,
  onConfirmDelete,
  onSave,
  templateOpen,
}: {
  deleteOpen: boolean;
  draft: RiskDraft;
  editing: boolean;
  onChange: (draft: RiskDraft) => void;
  onCloseDelete: () => void;
  onCloseTemplate: () => void;
  onConfirmDelete: () => void;
  onSave: () => void;
  templateOpen: boolean;
}) {
  const { t } = useI18n();
  const colorValue = /^#[0-9a-f]{6}$/i.test(draft.color)
    ? draft.color
    : "#0F6CBD";
  const numberProps = {
    inputMode: "numeric" as const,
    min: 0,
    step: 1,
    type: "number" as const,
  };

  return (
    <>
      <Dialog open={templateOpen} onOpenChange={(_, data) => !data.open && onCloseTemplate()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{editing ? t("appFeedback.editTemplate") : t("appFeedback.newTemplate")}</DialogTitle>
            <DialogContent>
              <div className="dialog-form">
                <Label>{t("appFeedback.templateName")}</Label>
                <Input
                  value={draft.name}
                  onChange={(_, data) =>
                    onChange({ ...draft, name: data.value })
                  }
                />
                <Label>{t("appFeedback.dmHourlyLimit")}</Label>
                <Input
                  {...numberProps}
                  value={draft.hour}
                  onChange={(_, data) =>
                    onChange({ ...draft, hour: data.value })
                  }
                />
                <Label>{t("appFeedback.dmDailyLimit")}</Label>
                <Input
                  {...numberProps}
                  value={draft.day}
                  onChange={(_, data) =>
                    onChange({ ...draft, day: data.value })
                  }
                />
                <Label>{t("appFeedback.dmIntervalSeconds")}</Label>
                <Input
                  {...numberProps}
                  value={draft.dm_interval_seconds}
                  onChange={(_, data) =>
                    onChange({ ...draft, dm_interval_seconds: data.value })
                  }
                />
                <Label>{t("appFeedback.joinDailyLimit")}</Label>
                <Input
                  {...numberProps}
                  value={draft.join_day}
                  onChange={(_, data) =>
                    onChange({ ...draft, join_day: data.value })
                  }
                />
                <Label>{t("appFeedback.groupMessageHourlyLimit")}</Label>
                <Input
                  {...numberProps}
                  value={draft.gmsg_hour}
                  onChange={(_, data) =>
                    onChange({ ...draft, gmsg_hour: data.value })
                  }
                />
                <Label>{t("appFeedback.groupMessageDailyLimit")}</Label>
                <Input
                  {...numberProps}
                  value={draft.gmsg_day}
                  onChange={(_, data) =>
                    onChange({ ...draft, gmsg_day: data.value })
                  }
                />
                <Label>{t("appFeedback.crossGroupMessageInterval")}</Label>
                <Input
                  {...numberProps}
                  value={draft.cross_group_message_interval_seconds}
                  onChange={(_, data) =>
                    onChange({
                      ...draft,
                      cross_group_message_interval_seconds: data.value,
                    })
                  }
                />
                <Label>{t("appFeedback.notes")}</Label>
                <Input
                  value={draft.note}
                  onChange={(_, data) =>
                    onChange({ ...draft, note: data.value })
                  }
                />
                <Label>{t("appFeedback.markerColor")}</Label>
                <div className="color-picker-row">
                  <input
                    aria-label={t("appFeedback.markerColor")}
                    type="color"
                    value={colorValue}
                    onChange={(event) =>
                      onChange({ ...draft, color: event.target.value })
                    }
                  />
                  <Input
                    value={draft.color}
                    onChange={(_, data) =>
                      onChange({ ...draft, color: data.value })
                    }
                  />
                </div>
                <label className="check-row risk-dialog-check">
                  <input
                    checked={draft.passive_reply_unlimited}
                    onChange={(event) =>
                      onChange({
                        ...draft,
                        passive_reply_unlimited: event.target.checked,
                      })
                    }
                    type="checkbox"
                  />{" "}
                  <span>{t("appFeedback.passiveReplyUnlimited")}</span>
                </label>
              </div>
            </DialogContent>
            <DialogActions>
              <Button onClick={onCloseTemplate}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onSave}>
                {t("tgResources.save")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={deleteOpen} onOpenChange={(_, data) => !data.open && onCloseDelete()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{t("appFeedback.deleteTemplate")}</DialogTitle>
            <DialogContent>
              <p>{t("appFeedback.deleteTemplateConfirm")}</p>
            </DialogContent>
            <DialogActions>
              <Button onClick={onCloseDelete}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onConfirmDelete}>
                {t("common.confirmDelete")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
    </>
  );
}

function ApiProfileDialogs({
  deleteOpen,
  draft,
  editing,
  onChange,
  onCloseDelete,
  onCloseProfile,
  onConfirmDelete,
  onSave,
  profileOpen,
}: {
  deleteOpen: boolean;
  draft: ApiProfileDraft;
  editing: boolean;
  onChange: (draft: ApiProfileDraft) => void;
  onCloseDelete: () => void;
  onCloseProfile: () => void;
  onConfirmDelete: () => void;
  onSave: () => void;
  profileOpen: boolean;
}) {
  const { t } = useI18n();
  return (
    <>
      <Dialog open={profileOpen} onOpenChange={(_, data) => !data.open && onCloseProfile()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>
              {editing ? t("appFeedback.editApiProfile") : t("appFeedback.newApiProfile")}
            </DialogTitle>
            <DialogContent>
              <div className="dialog-form">
                <Label>{t("appFeedback.profileName")}</Label>
                <Input
                  value={draft.name}
                  onChange={(_, data) =>
                    onChange({ ...draft, name: data.value })
                  }
                />
                <Label>API ID</Label>
                <Input
                  value={draft.api_id}
                  onChange={(_, data) =>
                    onChange({ ...draft, api_id: data.value })
                  }
                />
                <Label>API Hash</Label>
                <Input
                  value={draft.api_hash}
                  onChange={(_, data) =>
                    onChange({ ...draft, api_hash: data.value })
                  }
                />
                <Label>{t("appFeedback.deviceModel")}</Label>
                <Input
                  placeholder={t("appFeedback.exampleDeviceModel")}
                  value={draft.device_model}
                  onChange={(_, data) =>
                    onChange({ ...draft, device_model: data.value })
                  }
                />
                <Label>{t("appFeedback.systemVersion")}</Label>
                <Input
                  placeholder={t("appFeedback.exampleSystemVersion")}
                  value={draft.system_version}
                  onChange={(_, data) =>
                    onChange({ ...draft, system_version: data.value })
                  }
                />
                <Label>{t("appFeedback.appVersion")}</Label>
                <Input
                  placeholder={t("appFeedback.exampleAppVersion")}
                  value={draft.app_version}
                  onChange={(_, data) =>
                    onChange({ ...draft, app_version: data.value })
                  }
                />
                <Label>Lang Code</Label>
                <Input
                  placeholder={t("appFeedback.exampleLangCode")}
                  value={draft.lang_code}
                  onChange={(_, data) =>
                    onChange({ ...draft, lang_code: data.value })
                  }
                />
                <Label>System Lang</Label>
                <Input
                  placeholder={t("appFeedback.exampleSystemLang")}
                  value={draft.system_lang_code}
                  onChange={(_, data) =>
                    onChange({ ...draft, system_lang_code: data.value })
                  }
                />
                <Label>Lang Pack</Label>
                <Input
                  placeholder={t("appFeedback.exampleLangPack")}
                  value={draft.lang_pack}
                  onChange={(_, data) =>
                    onChange({ ...draft, lang_pack: data.value })
                  }
                />
                <Label>{t("appFeedback.notes")}</Label>
                <Input
                  value={draft.description}
                  onChange={(_, data) =>
                    onChange({ ...draft, description: data.value })
                  }
                />
                <label className="check-row risk-dialog-check">
                  <input
                    checked={Boolean(draft.is_default)}
                    onChange={(event) =>
                      onChange({ ...draft, is_default: event.target.checked })
                    }
                    type="checkbox"
                  />{" "}
                  <span>{t("appFeedback.setDefaultProfile")}</span>
                </label>
              </div>
            </DialogContent>
            <DialogActions>
              <Button onClick={onCloseProfile}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onSave}>
                {t("appFeedback.saveConfig")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={deleteOpen} onOpenChange={(_, data) => !data.open && onCloseDelete()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{t("appFeedback.deleteApiProfile")}</DialogTitle>
            <DialogContent>
              <p>
                {t("appFeedback.deleteApiProfileConfirm")}
              </p>
            </DialogContent>
            <DialogActions>
              <Button onClick={onCloseDelete}>{t("common.cancel")}</Button>
              <Button appearance="primary" onClick={onConfirmDelete}>
                {t("common.confirmDelete")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
    </>
  );
}

function countCommaLines(value: string) {
  return value
    .split(/[,，\n]+/)
    .map((item) => item.trim())
    .filter(Boolean).length;
}

function countLines(value: string) {
  return value
    .split(/\n+/)
    .map((item) => item.trim())
    .filter(Boolean).length;
}

function inferGroupName(groupLink: string, fallback = "Unnamed Group") {
  const cleaned = normalizeTaskGroupLink(groupLink);
  return cleaned || fallback;
}

function AccountPickerIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="18"
      viewBox="0 0 24 24"
      width="18"
    >
      <path
        d="M15.5 15.5L21 21"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <circle cx="10" cy="10" r="5.5" stroke="currentColor" strokeWidth="1.8" />
      <path
        d="M4.5 21C5.6 18.9 7.6 17.8 10 17.8"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
    </svg>
  );
}

function LegacyTaskDialogsUnused({
  accounts,
  accountGroups,
  draft,
  editing,
  onChange,
  onClose,
  onPreviewFirstReplies,
  onSave,
  open,
}: {
  accounts: Account[];
  accountGroups: AccountGroup[];
  draft: TaskDraft;
  editing: boolean;
  onChange: (draft: TaskDraft) => void;
  onClose: () => void;
  onPreviewFirstReplies: () => void;
  onSave: (nextStatus?: TaskDraft["status"]) => void;
  open: boolean;
}) {
  const { t } = useI18n();
  const isNurture = draft.category === "nurture";
  const isForward = !isNurture && draft.behavior_mode === "forward";
  const selectedAccounts = accounts.filter((account) =>
    draft.task_groups.flatMap((item) => item.account_ids).includes(account.id),
  );
  const monitorLabel = t("tasksConsole.monitorTask");
  const nurtureLabel = t("tasksConsole.accountNurture");
  const forwardLabel = t("legacyTaskDialog.forward");
  const dmLabel = t("legacyTaskDialog.directMessage");
  const templateLabel = isForward
    ? t("legacyTaskDialog.forwardTarget")
    : t("legacyTaskDialog.firstReplyOrPrompt");
  const summary = [
    t("legacyTaskDialog.taskSummary", {
      name: draft.name.trim() || t("legacyTaskDialog.unnamed"),
    }),
    t("legacyTaskDialog.categorySummary", {
      category: draft.category === "monitor" ? monitorLabel : nurtureLabel,
    }),
    t("legacyTaskDialog.behaviorSummary", {
      behavior: isForward ? forwardLabel : dmLabel,
    }),
    t("legacyTaskDialog.keywordSummary", {
      count: countCommaLines(draft.keywords),
    }),
    t("legacyTaskDialog.templateSummary", {
      label: templateLabel,
      count: countLines(draft.first_reply_templates),
    }),
    t("legacyTaskDialog.selectedGroupsSummary", {
      count: draft.task_groups.length,
    }),
    t("legacyTaskDialog.accountsSummary", {
      count: new Set(draft.task_groups.flatMap((item) => item.account_ids)).size,
    }),
    t("legacyTaskDialog.strategySummary", {
      strategy: isForward
        ? forwardLabel
        : draft.ai_followup_enabled
          ? t("legacyTaskDialog.aiFollowup")
          : t("tasksConsole.manualHandoff"),
    }),
  ].join(" · ");
  const groupedAccounts = accountGroups
    .map((group) => ({
      group,
      items: accounts.filter((account) => account.group_id === group.id),
    }))
    .filter((entry) => entry.items.length > 0);
  const ungroupedAccounts = accounts.filter(
    (account) => account.group_id == null,
  );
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
        group_name: inferGroupName(groupLink, t("appFeedback.unnamedGroup")),
        member_count: 0,
        account_ids: pendingAccountIds,
      },
    ];
    update({
      task_groups: nextGroups,
      group_links: nextGroups.map((item) => item.group_link),
      account_ids: Array.from(
        new Set(nextGroups.flatMap((item) => item.account_ids)),
      ),
    });
    setPendingGroupLink("");
    setPendingAccountIds([]);
  }

  function removeTaskGroup(index: number) {
    const nextGroups = draft.task_groups.filter(
      (_, itemIndex) => itemIndex !== index,
    );
    update({
      task_groups: nextGroups,
      group_links: nextGroups.map((item) => item.group_link),
      account_ids: Array.from(
        new Set(nextGroups.flatMap((item) => item.account_ids)),
      ),
    });
  }

  return (
    <Dialog open={open} onOpenChange={(_, data) => !data.open && onClose()}>
      <DialogSurface className="task-dialog-surface">
        <DialogBody>
          <DialogTitle>
            {editing
              ? t("legacyTaskDialog.editTask")
              : t("legacyTaskDialog.newTask")}
          </DialogTitle>
          <DialogContent className="task-dialog-content">
            <div className="task-dialog-layout">
              <section className="task-form-card">
                <div className="task-summary-banner">{summary}</div>
                <div className="task-form-section">
                  <div>
                    <h3>{t("legacyTaskDialog.config")}</h3>
                  </div>
                  <div className="task-form-grid top">
                    <label>
                      <select
                        value={draft.category}
                        onChange={(event) =>
                          update({
                            category: event.target.value,
                            behavior_mode:
                              event.target.value === "nurture"
                                ? "dm"
                                : draft.behavior_mode,
                          })
                        }
                      >
                        <option value="monitor">{monitorLabel}</option>
                        <option value="nurture">{nurtureLabel}</option>
                      </select>
                    </label>
                    <label>
                      <select
                        disabled={isNurture}
                        value={draft.behavior_mode}
                        onChange={(event) =>
                          update({ behavior_mode: event.target.value })
                        }
                      >
                        <option value="dm">{dmLabel}</option>
                        <option value="forward">{forwardLabel}</option>
                      </select>
                    </label>
                    <label>
                      <Input
                        placeholder={t("legacyTaskDialog.taskName")}
                        value={draft.name}
                        onChange={(_, data) => update({ name: data.value })}
                      />
                    </label>
                    <label className="span-2">
                      <Input
                        disabled={isNurture}
                        placeholder={t("legacyTaskDialog.keywordsPlaceholder")}
                        value={draft.keywords}
                        onChange={(_, data) => update({ keywords: data.value })}
                      />
                    </label>
                  </div>
                </div>
                <div className="task-form-section">
                  <div className="task-section-head inline">
                    <div>
                      <h3>{templateLabel}</h3>
                    </div>
                    {!isForward && !isNurture && (
                      <div className="task-toggle-row">
                        <label className="check-row">
                          <input
                            checked={draft.ai_followup_enabled}
                            onChange={(event) =>
                              update({
                                ai_followup_enabled: event.target.checked,
                              })
                            }
                            type="checkbox"
                          />{" "}
                          <span>{t("legacyTaskDialog.aiFollowup")}</span>
                        </label>
                        <label className="check-row">
                          <input
                            checked={draft.ai_prompt_enabled}
                            onChange={(event) =>
                              update({
                                ai_prompt_enabled: event.target.checked,
                              })
                            }
                            type="checkbox"
                          />{" "}
                          <span>{t("legacyTaskDialog.aiFirstReply")}</span>
                        </label>
                        {draft.ai_prompt_enabled && (
                          <Button
                            appearance="secondary"
                            className="task-preview-button"
                            onClick={onPreviewFirstReplies}
                          >
                            {t("legacyTaskDialog.preview")}
                          </Button>
                        )}
                      </div>
                    )}
                  </div>
                  <label>
                    <textarea
                      placeholder={
                        isForward
                          ? t("legacyTaskDialog.targetPlaceholder")
                          : t("legacyTaskDialog.templatePlaceholder")
                      }
                      rows={6}
                      value={draft.first_reply_templates}
                      onChange={(event) =>
                        update({ first_reply_templates: event.target.value })
                      }
                    />
                  </label>
                </div>
                <div className="task-form-section">
                  <div className="task-section-head">
                    <div>
                      <h3>{t("legacyTaskDialog.monitorGroupsAccounts")}</h3>
                    </div>
                  </div>
                  <div className="task-group-input-row">
                    <Input
                      placeholder={t("legacyTaskDialog.groupLink")}
                      value={pendingGroupLink}
                      onChange={(_, data) => setPendingGroupLink(data.value)}
                    />
                    <Input
                      placeholder={t("legacyTaskDialog.monitorAccount")}
                      value={pendingAccountIds
                        .map(
                          (accountId) =>
                            accounts.find((account) => account.id === accountId)
                              ?.phone || accountId,
                        )
                        .join("，")}
                      readOnly
                    />
                    <Button appearance="secondary" onClick={addTaskGroup}>
                      {t("legacyTaskDialog.confirmAdd")}
                    </Button>
                  </div>
                  <div className="task-group-table">
                    <div className="task-group-table-header">
                      <span>{t("legacyTaskDialog.groupLink")}</span>
                      <span>{t("legacyTaskDialog.groupName")}</span>
                      <span>{t("legacyTaskDialog.memberCount")}</span>
                      <span>{t("legacyTaskDialog.assignedAccounts")}</span>
                      <span>{t("settings.actions")}</span>
                    </div>
                    {draft.task_groups.length === 0 ? (
                      <div className="task-group-table-empty">
                        {t("legacyTaskDialog.noMonitorGroups")}
                      </div>
                    ) : (
                      draft.task_groups.map((item, index) => (
                        <div
                          className="task-group-table-row"
                          key={`${item.group_link}-${index}`}
                        >
                          <span title={item.group_link}>{item.group_link}</span>
                          <strong>
                            {item.group_name || inferGroupName(item.group_link, t("appFeedback.unnamedGroup"))}
                          </strong>
                          <span>{item.member_count || 0}</span>
                          <span>
                            {item.account_ids
                              .map(
                                (accountId) =>
                                  accounts.find(
                                    (account) => account.id === accountId,
                                  )?.phone || accountId,
                              )
                              .join("，") || t("legacyTaskDialog.unassigned")}
                          </span>
                          <div className="row-actions">
                            <Button
                              appearance="subtle"
                              onClick={() => removeTaskGroup(index)}
                            >
                              {t("common.delete")}
                            </Button>
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                  <div className="task-account-panel">
                    <strong>{t("legacyTaskDialog.monitorAccount")}</strong>
                    <div className="task-account-groups">
                      {groupedAccounts.map(({ group, items }) => (
                        <div className="task-account-group" key={group.id}>
                          <div className="task-account-group-title">
                            {group.name}
                          </div>
                          {items.map((account) => (
                            <label
                              className="task-account-option"
                              key={account.id}
                            >
                              <input
                                checked={pendingAccountIds.includes(account.id)}
                                onChange={(event) =>
                                  toggleAccount(
                                    account.id,
                                    event.target.checked,
                                  )
                                }
                                type="checkbox"
                              />{" "}
                              <span>{account.phone || "-"}</span>
                              <small>
                                {account.display_name ||
                                  account.group_name ||
                                  t("appFeedback.unnamedAccount")}
                              </small>
                            </label>
                          ))}
                        </div>
                      ))}
                      {ungroupedAccounts.length > 0 && (
                        <div className="task-account-group">
                          <div className="task-account-group-title">{t("appFeedback.ungrouped")}</div>
                          {ungroupedAccounts.map((account) => (
                            <label
                              className="task-account-option"
                              key={account.id}
                            >
                              <input
                                checked={pendingAccountIds.includes(account.id)}
                                onChange={(event) =>
                                  toggleAccount(
                                    account.id,
                                    event.target.checked,
                                  )
                                }
                                type="checkbox"
                              />{" "}
                              <span>{account.phone || "-"}</span>
                              <small>
                                {account.display_name || t("appFeedback.unnamedAccount")}
                              </small>
                            </label>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              </section>
            </div>
          </DialogContent>
          <DialogActions>
            <Button onClick={onClose}>{t("common.cancel")}</Button>
            <Button appearance="secondary" onClick={() => onSave("draft")}>
              {t("legacyTaskDialog.saveDraft")}
            </Button>
            <Button appearance="primary" onClick={() => onSave("running")}>
              {t("legacyTaskDialog.saveAndStart")}
            </Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}

function SessionImportDialogs({
  accountGroups,
  apiProfiles,
  onChange,
  onClose,
  onSave,
  open,
  proxies,
  proxySubscriptions,
  value,
}: {
  accountGroups: AccountGroup[];
  apiProfiles: ApiProfile[];
  onChange: (value: {
    directory: string;
    group_id: string;
    api_profile_id: string;
    proxy_source: "inherit" | "manual" | "subscription";
    proxy_id: string;
    harden_after_import: boolean;
  }) => void;
  onClose: () => void;
  onSave: () => void;
  open: boolean;
  proxies: ProxyRow[];
  proxySubscriptions: ProxySubscriptionRow[];
  value: {
    directory: string;
    group_id: string;
    api_profile_id: string;
    proxy_source: "inherit" | "manual" | "subscription";
    proxy_id: string;
    harden_after_import: boolean;
  };
}) {
  const { t } = useI18n();
  const proxyOptions = splitProxyOptions(proxies);
  const visibleImportProxies =
    value.proxy_source === "subscription"
      ? proxyOptions.subscription
      : proxyOptions.manual;
  return (
    <Dialog open={open} onOpenChange={(_, data) => !data.open && onClose()}>
      <DialogSurface>
        <DialogBody>
          <DialogTitle>{t("appFeedback.importSessionTitle")}</DialogTitle>
          <DialogContent>
            <div className="dialog-form">
              <Label>{t("appFeedback.sessionDirectory")}</Label>
              <Input
                value={value.directory}
                onChange={(_, data) =>
                  onChange({ ...value, directory: data.value })
                }
              />
              <Label>{t("appFeedback.accountGroupLabel")}</Label>
              <select
                value={value.group_id}
                onChange={(event) =>
                  onChange({ ...value, group_id: event.target.value })
                }
              >
                <option value="">{t("appFeedback.ungrouped")}</option>
                {accountGroups.map((group) => (
                  <option key={group.id} value={String(group.id)}>
                    {group.name}
                  </option>
                ))}
              </select>
              <Label>{t("appFeedback.apiConfig")}</Label>
              <select
                value={value.api_profile_id}
                onChange={(event) =>
                  onChange({ ...value, api_profile_id: event.target.value })
                }
              >
                <option value="">{t("appFeedback.defaultFollowGroup")}</option>
                {apiProfiles.map((profile) => (
                  <option key={profile.id} value={String(profile.id)}>
                    {profile.name}
                  </option>
                ))}
              </select>
              <Label>{t("appFeedback.proxyLabel")}</Label>
              <label className="account-proxy-field">
                <div className="account-proxy-picker-grid">
                  <select
                    value={value.proxy_source}
                    onChange={(event) =>
                      onChange({
                        ...value,
                        proxy_source: event.target.value as
                          | "inherit"
                          | "manual"
                          | "subscription",
                        proxy_id: "",
                      })
                    }
                  >
                    <option value="inherit">{t("appFeedback.inheritGroup")}</option>
                    <option value="subscription">{t("appFeedback.subscriptionProxy")}</option>
                    <option value="manual">{t("appFeedback.manualProxy")}</option>
                  </select>
                  <select
                    disabled={value.proxy_source === "inherit"}
                    value={value.proxy_id}
                    onChange={(event) =>
                      onChange({ ...value, proxy_id: event.target.value })
                    }
                  >
                    <option value="">
                      {value.proxy_source === "inherit"
                        ? t("appFeedback.followGroupSetting")
                        : t("appFeedback.chooseProxy")}
                    </option>
                    {visibleImportProxies.map((proxy) => (
                      <option key={proxy.id} value={String(proxy.id)}>
                        {proxyOptionLabel(proxy, proxySubscriptions, t)}
                      </option>
                    ))}
                  </select>
                </div>
                <small className="account-proxy-field-hint">
                  {t("appFeedback.proxyPickerHint")}
                </small>
              </label>
              <label className="account-proxy-field">
                <span>
                  <input
                    checked={value.harden_after_import}
                    onChange={(event) =>
                      onChange({ ...value, harden_after_import: event.target.checked })
                    }
                    type="checkbox"
                  />{" "}
                  {t("appFeedback.hardenAfterImport")}
                </span>
                <small className="account-proxy-field-hint">
                  {t("appFeedback.hardenAfterImportHint")}
                </small>
              </label>
              <p>{t("appFeedback.importSessionRecursive")}</p>
            </div>
          </DialogContent>
          <DialogActions>
            <Button onClick={onClose}>{t("common.cancel")}</Button>
            <Button appearance="primary" onClick={onSave}>
              {t("appFeedback.scanAndImport")}
            </Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}

function ProxySubscriptionDialogs({
  draft,
  editing,
  onChange,
  onClose,
  onSave,
  open,
}: {
  draft: ProxySubscriptionDraft;
  editing: boolean;
  onChange: (draft: ProxySubscriptionDraft) => void;
  onClose: () => void;
  onSave: () => void;
  open: boolean;
}) {
  const { t } = useI18n();
  return (
    <Dialog open={open} onOpenChange={(_, data) => !data.open && onClose()}>
      <DialogSurface>
        <DialogBody>
          <DialogTitle>{editing ? t("proxies.editSubscription") : t("proxies.newSubscription")}</DialogTitle>
          <DialogContent>
            <div className="dialog-form">
              <p>
                {t("proxies.subscriptionHint")}
              </p>
              <Label>{t("proxies.subscriptionName")}</Label>
              <Input
                placeholder={t("proxies.subscriptionNamePlaceholder")}
                value={draft.name}
                onChange={(_, data) => onChange({ ...draft, name: data.value })}
              />
              <Label>{t("proxies.subscriptionUrl")}</Label>
              <Input
                placeholder="https://example.com/subscribe"
                value={draft.subscription_url}
                onChange={(_, data) =>
                  onChange({ ...draft, subscription_url: data.value })
                }
              />
            </div>
          </DialogContent>
          <DialogActions>
            <Button onClick={onClose}>{t("common.cancel")}</Button>
            <Button appearance="primary" onClick={onSave}>
              {editing ? t("proxies.saveAndRefresh") : t("proxies.importSubscription")}
            </Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}

function formatApiEnvironment(profile: ApiProfile) {
  return (
    [profile.device_model, profile.system_version, profile.app_version]
      .filter(Boolean)
      .join(" / ") || "-"
  );
}

function SettingsViewClean({
  aiTesting,
  apiBase,
  apiProfiles,
  draft,
  languageDraft,
  riskTemplates,
  onAddApi,
  onAddRisk,
  onChange,
  onCopyRisk,
  onDeleteApi,
  onDeleteRisk,
  onEditApi,
  onEditRisk,
  onLanguageChange,
  onSave,
  onShowFeedback,
  onTestAi,
  onLicenseChanged,
  onToggleApiDefault,
}: {
  aiTesting: boolean;
  apiBase: string;
  apiProfiles: ApiProfile[];
  draft: Settings | null;
  languageDraft: AppLanguage;
  riskTemplates: RiskRow[];
  onAddApi: () => void;
  onAddRisk: () => void;
  onChange: (settings: Settings) => void;
  onCopyRisk: (key: string) => void;
  onDeleteApi: (id: number) => void;
  onDeleteRisk: (key: string) => void;
  onEditApi: (profile: ApiProfile) => void;
  onEditRisk: (item: RiskRow) => void;
  onLanguageChange: (language: AppLanguage) => void;
  onSave: () => void;
  onShowFeedback: (tone: "success" | "error", text: string) => void;
  onTestAi: () => void;
  onLicenseChanged: (state: LicenseState) => void;
  onToggleApiDefault: (profile: ApiProfile, isDefault: boolean) => void;
}) {
  const { t } = useI18n();
  const value = draft ?? {
    session_dir: "backend/data/sessions",
    tdata_dir: "backend/data/tdata",
    log_dir: "backend/data/logs",
    socks5_port_start: 11001,
    socks5_port_end: 11999,
    debug_mode: true,
    ai_mode: "builtin",
    ai_provider: "openai",
    ai_api_key: "",
    ai_model_name: "",
    ai_base_url: "",
  };
  const update = (patch: Partial<Settings>) => onChange({ ...value, ...patch });
  const providerOptions = [
    ...Object.entries(AI_PROVIDER_DEFAULTS).map(([key, item]) => ({
      value: key,
      label: item.label,
    })),
    { value: "custom", label: t("settings.customProvider") },
  ];
  const selectedProviderDefault = AI_PROVIDER_DEFAULTS[value.ai_provider];
  const isCustomAiMode = value.ai_mode === "custom";
  const isCustomAiProvider = value.ai_provider === "custom";
  const updateProvider = (provider: string) => {
    const defaults = AI_PROVIDER_DEFAULTS[provider];
    update({
      ai_provider: provider,
      ai_base_url: defaults ? defaults.baseUrl : value.ai_base_url,
    });
  };
  const apiColumns: TableColumnDefinition<ApiProfile>[] = [
    createTableColumn<ApiProfile>({
      columnId: "name",
      renderHeaderCell: () => t("settings.profileName"),
      renderCell: (profile) => <strong>{profile.name}</strong>,
    }),
    createTableColumn<ApiProfile>({
      columnId: "apiId",
      renderHeaderCell: () => "API ID",
      renderCell: (profile) => profile.api_id,
    }),
    createTableColumn<ApiProfile>({
      columnId: "apiHash",
      renderHeaderCell: () => "API Hash",
      renderCell: (profile) => profile.api_hash,
    }),
    createTableColumn<ApiProfile>({
      columnId: "environment",
      renderHeaderCell: () => t("settings.environment"),
      renderCell: (profile) => formatApiEnvironment(profile),
    }),
    createTableColumn<ApiProfile>({
      columnId: "description",
      renderHeaderCell: () => t("settings.notes"),
      renderCell: (profile) => profile.description || "-",
    }),
    createTableColumn<ApiProfile>({
      columnId: "default",
      renderHeaderCell: () => t("settings.default"),
      renderCell: (profile) => (
        <button
          className={
            Boolean(profile.is_default)
              ? "account-online-switch on"
              : "account-online-switch"
          }
          onClick={() => onToggleApiDefault(profile, !profile.is_default)}
          title={
            Boolean(profile.is_default)
              ? t("settings.unsetDefault")
              : t("settings.setDefault")
          }
          type="button"
        >
          <span />
        </button>
      ),
    }),
    createTableColumn<ApiProfile>({
      columnId: "actions",
      renderHeaderCell: () => t("settings.actions"),
      renderCell: (profile) => (
        <div className="account-row-actions">
          <button
            className="account-action-icon edit"
            onClick={() => onEditApi(profile)}
            title={t("settings.edit")}
            type="button"
          >
            <EditTaskIcon />
          </button>
          <button
            className="account-action-icon delete"
            onClick={() => onDeleteApi(profile.id)}
            title={t("settings.delete")}
            type="button"
          >
            <DeleteTaskIcon />
          </button>
        </div>
      ),
    }),
  ];
  return (
    <div className="settings-stack">
      <LicensePanel
        apiBase={apiBase}
        onShowFeedback={onShowFeedback}
        onLicenseChanged={onLicenseChanged}
      />
      <section className="panel settings-panel settings-basic-panel">
        <div className="settings-basic-header">
          <h2>{t("settings.basic")}</h2>
          <div className="settings-links">
            <a href="https://xinghe.aihop.org" rel="noreferrer" target="_blank">
              {t("settings.officialSite")}
            </a>
            <a href="https://t.me/xinghe_9527" rel="noreferrer" target="_blank">
              {t("settings.community")}
            </a>
          </div>
        </div>
        <div className="form-grid settings-basic-grid">
          <label className="settings-path-field">
            {t("settings.sessionDir")}
            <input
              value={value.session_dir}
              onChange={(event) => update({ session_dir: event.target.value })}
            />
          </label>
          <label className="settings-path-field">
            {t("settings.tdataDir")}
            <input
              value={value.tdata_dir}
              onChange={(event) => update({ tdata_dir: event.target.value })}
            />
          </label>
          <label className="settings-path-field">
            {t("settings.logDir")}
            <input
              value={value.log_dir}
              onChange={(event) => update({ log_dir: event.target.value })}
            />
          </label>
          <label className="settings-port-field">
            {t("settings.socksStart")}
            <input
              inputMode="numeric"
              min="1"
              step="1"
              type="number"
              value={String(value.socks5_port_start)}
              onChange={(event) =>
                update({ socks5_port_start: Number(event.target.value) || 0 })
              }
            />
          </label>
          <label className="settings-port-field">
            {t("settings.socksEnd")}
            <input
              inputMode="numeric"
              min="1"
              step="1"
              type="number"
              value={String(value.socks5_port_end)}
              onChange={(event) =>
                update({ socks5_port_end: Number(event.target.value) || 0 })
              }
            />
          </label>
          <label className="settings-language-field">
            {t("language.label")}
            <select
              value={languageDraft}
              onChange={(event) =>
                onLanguageChange(event.target.value as AppLanguage)
              }
            >
              <option value="zh-CN">{t("language.zhCN")}</option>
              <option value="en-US">{t("language.enUS")}</option>
            </select>
          </label>
          <Button
            appearance="primary"
            className="settings-save-button settings-save-button-compact"
            onClick={onSave}
          >
            {t("settings.saveSettings")}
          </Button>
        </div>
      </section>
      <section className="panel settings-panel settings-ai-panel">
        <div className="table-toolbar">
          <h2>{t("settings.aiConfig")}</h2>
        </div>
        <div className="settings-ai-card-actions">
          <label className="settings-ai-mode-switch">
            <span>{t("settings.aiMode")}</span>
            <Select
              value={value.ai_mode || "builtin"}
              onChange={(_, data) => update({ ai_mode: data.value })}
            >
              <option value="builtin">{t("settings.builtinAi")}</option>
              <option value="custom">{t("settings.customAi")}</option>
            </Select>
          </label>
          <Button
            appearance="secondary"
            className="settings-test-button"
            disabled={aiTesting}
            onClick={onTestAi}
          >
            {aiTesting
              ? t("settings.testing")
              : isCustomAiMode
                ? t("settings.testCustomAi")
                : t("settings.testBuiltinAi")}
          </Button>
        </div>
        {isCustomAiMode && (
          <div className="form-grid settings-ai-grid settings-ai-custom-grid">
            <label>
              {t("settings.provider")}
              <select
                value={value.ai_provider}
                onChange={(event) => updateProvider(event.target.value)}
              >
                {providerOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("settings.endpoint")}
              <input
                readOnly={!isCustomAiProvider}
                value={
                  isCustomAiProvider
                    ? value.ai_base_url
                    : selectedProviderDefault?.baseUrl || value.ai_base_url
                }
                onChange={(event) =>
                  update({ ai_base_url: event.target.value })
                }
              />
            </label>
            <label className="settings-api-key-field">
              API Key
              <input
                autoComplete="off"
                value={value.ai_api_key}
                onChange={(event) => update({ ai_api_key: event.target.value })}
                placeholder={t("settings.aiKeyPlaceholder")}
                type="password"
              />
            </label>
            <label>
              {t("settings.modelId")}
              <input
                placeholder={selectedProviderDefault?.model || ""}
                value={value.ai_model_name}
                onChange={(event) =>
                  update({ ai_model_name: event.target.value })
                }
              />
            </label>
            <div className="settings-ai-actions">
              <Button
                appearance="primary"
                className="settings-save-button"
                onClick={onSave}
              >
                {t("settings.saveCustomAi")}
              </Button>
            </div>
          </div>
        )}
      </section>
      <PromptTemplatesPanel apiBase={apiBase} onShowFeedback={onShowFeedback} />
      <section className="panel settings-panel">
        <div className="table-toolbar">
          <h2>{t("settings.apiManagement")}</h2>
          <div className="hero-actions">
            <Button appearance="primary" onClick={onAddApi}>
              {t("settings.addApi")}
            </Button>
          </div>
        </div>
        <ResponsiveGrid
          className="api-profile-grid-wrap"
          items={apiProfiles}
          columns={apiColumns}
          getRowId={(profile) => profile.id}
          emptyText={t("settings.noApiProfiles")}
        />
      </section>
      <section className="panel settings-panel">
        <div className="table-toolbar">
          <div>
            <h2>{t("settings.riskTemplates")}</h2>
            <p>{t("settings.riskDescription")}</p>
          </div>
          <div className="hero-actions">
            <Button appearance="primary" onClick={onAddRisk}>
              {t("settings.addRiskTemplate")}
            </Button>
          </div>
        </div>
        <RiskTemplateTable
          items={riskTemplates}
          onCopy={onCopyRisk}
          onDelete={onDeleteRisk}
          onEdit={onEditRisk}
        />
      </section>
    </div>
  );
}

function SettingsViewCompact({
  aiTesting,
  apiProfiles,
  draft,
  onAddApi,
  onChange,
  onDeleteApi,
  onEditApi,
  onSave,
  onTestAi,
  onToggleApiDefault,
}: {
  aiTesting: boolean;
  apiProfiles: ApiProfile[];
  draft: Settings | null;
  onAddApi: () => void;
  onChange: (settings: Settings) => void;
  onDeleteApi: (id: number) => void;
  onEditApi: (profile: ApiProfile) => void;
  onSave: () => void;
  onTestAi: () => void;
  onToggleApiDefault: (profile: ApiProfile, isDefault: boolean) => void;
}) {
  const { t } = useI18n();
  const value = draft ?? {
    session_dir: "backend/data/sessions",
    tdata_dir: "backend/data/tdata",
    log_dir: "backend/data/logs",
    socks5_port_start: 11001,
    socks5_port_end: 11999,
    debug_mode: true,
    ai_mode: "builtin",
    ai_provider: "openai",
    ai_api_key: "",
    ai_model_name: "",
    ai_base_url: "",
  };
  const providerOptions = [
    ...Object.entries(AI_PROVIDER_DEFAULTS).map(([key, item]) => ({
      value: key,
      label: item.label,
    })),
    { value: "custom", label: t("settings.customProvider") },
  ];
  const selectedProviderDefault = AI_PROVIDER_DEFAULTS[value.ai_provider];
  const isCustomAiProvider = value.ai_provider === "custom";
  useEffect(() => {
    const addressInput = document.querySelector(
      ".settings-ai-grid label:nth-child(4) input",
    );
    if (addressInput instanceof HTMLInputElement) {
      addressInput.readOnly = !isCustomAiProvider;
    }
    if (
      !isCustomAiProvider &&
      selectedProviderDefault &&
      value.ai_base_url !== selectedProviderDefault.baseUrl
    ) {
      onChange({ ...value, ai_base_url: selectedProviderDefault.baseUrl });
    }
  }, [isCustomAiProvider, onChange, selectedProviderDefault, value]);
  const update = (patch: Partial<Settings>) => onChange({ ...value, ...patch });
  const apiColumns: TableColumnDefinition<ApiProfile>[] = [
    createTableColumn<ApiProfile>({
      columnId: "name",
      renderHeaderCell: () => t("settings.profileName"),
      renderCell: (profile) => <strong>{profile.name}</strong>,
    }),
    createTableColumn<ApiProfile>({
      columnId: "apiId",
      renderHeaderCell: () => "API ID",
      renderCell: (profile) => profile.api_id,
    }),
    createTableColumn<ApiProfile>({
      columnId: "apiHash",
      renderHeaderCell: () => "API Hash",
      renderCell: (profile) => profile.api_hash,
    }),
    createTableColumn<ApiProfile>({
      columnId: "environment",
      renderHeaderCell: () => t("settings.environment"),
      renderCell: (profile) => formatApiEnvironment(profile),
    }),
    createTableColumn<ApiProfile>({
      columnId: "description",
      renderHeaderCell: () => t("settings.notes"),
      renderCell: (profile) => profile.description || "-",
    }),
    createTableColumn<ApiProfile>({
      columnId: "default",
      renderHeaderCell: () => t("settings.default"),
      renderCell: (profile) => (
        <button
          className={
            Boolean(profile.is_default)
              ? "account-online-switch on"
              : "account-online-switch"
          }
          onClick={() => onToggleApiDefault(profile, !profile.is_default)}
          title={
            Boolean(profile.is_default)
              ? t("settings.unsetDefault")
              : t("settings.setDefault")
          }
          type="button"
        >
          <span />
        </button>
      ),
    }),
    createTableColumn<ApiProfile>({
      columnId: "actions",
      renderHeaderCell: () => t("settings.actions"),
      renderCell: (profile) => (
        <div className="account-row-actions">
          <button
            className="account-action-icon edit"
            onClick={() => onEditApi(profile)}
            title={t("settings.edit")}
            type="button"
          >
            <EditTaskIcon />
          </button>
          <button
            className="account-action-icon delete"
            onClick={() => onDeleteApi(profile.id)}
            title={t("settings.delete")}
            type="button"
          >
            <DeleteTaskIcon />
          </button>
        </div>
      ),
    }),
  ];

  return (
    <div className="settings-stack">
      <section className="panel settings-panel settings-basic-panel">
        <div className="settings-basic-header">
          <h2>{t("settings.basic")}</h2>
          <div className="settings-links">
            <a href="https://xinghe.aihop.org" rel="noreferrer" target="_blank">
              {t("settings.officialSite")}
            </a>
            <a href="https://t.me/xinghe_9527" rel="noreferrer" target="_blank">
              {t("settings.community")}
            </a>
          </div>
        </div>
        <div className="form-grid settings-basic-grid">
          <label className="settings-path-field">
            {t("settings.sessionDir")}
            <input
              value={value.session_dir}
              onChange={(event) => update({ session_dir: event.target.value })}
            />
          </label>
          <label className="settings-path-field">
            {t("settings.tdataDir")}
            <input
              value={value.tdata_dir}
              onChange={(event) => update({ tdata_dir: event.target.value })}
            />
          </label>
          <label className="settings-path-field">
            {t("settings.logDir")}
            <input
              value={value.log_dir}
              onChange={(event) => update({ log_dir: event.target.value })}
            />
          </label>
          <label className="settings-port-field">
            {t("settings.socksStart")}
            <input
              inputMode="numeric"
              min="1"
              step="1"
              type="number"
              value={String(value.socks5_port_start)}
              onChange={(event) =>
                update({ socks5_port_start: Number(event.target.value) || 0 })
              }
            />
          </label>
          <label className="settings-port-field">
            {t("settings.socksEnd")}
            <input
              inputMode="numeric"
              min="1"
              step="1"
              type="number"
              value={String(value.socks5_port_end)}
              onChange={(event) =>
                update({ socks5_port_end: Number(event.target.value) || 0 })
              }
            />
          </label>
          <Button
            appearance="primary"
            className="settings-save-button settings-save-button-compact"
            onClick={onSave}
          >
            {t("settings.saveSettings")}
          </Button>
        </div>
      </section>
      <section className="panel settings-panel settings-ai-panel">
        <div className="table-toolbar">
          <div>
            <h2>{t("settings.aiConfig")}</h2>
            <p>
              {t("settings.customAiDescription")}
              <a
                className="settings-inline-link"
                href="https://aihop.org"
                rel="noreferrer"
                target="_blank"
              >
                {t("settings.recommendedRelay")}
              </a>
            </p>
          </div>
          <span className="status-pill">{t("settings.loaded")}</span>
        </div>
        <div className="form-grid settings-ai-grid">
          <label>
            {t("settings.provider")}
            <select
              value={value.ai_provider}
              onChange={(event) => update({ ai_provider: event.target.value })}
            >
              {providerOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="settings-api-key-field">
            API Key
            <input
              autoComplete="off"
              value={value.ai_api_key}
              onChange={(event) => update({ ai_api_key: event.target.value })}
              placeholder={t("settings.aiKeyPlaceholder")}
              type="password"
            />
          </label>
          <label>
            {t("settings.modelId")}
            <input
              value={value.ai_model_name}
              onChange={(event) =>
                update({ ai_model_name: event.target.value })
              }
            />
          </label>
          <label>
            {t("settings.endpoint")}
            <input
              value={value.ai_base_url}
              onChange={(event) => update({ ai_base_url: event.target.value })}
            />
          </label>
          <Button
            appearance="primary"
            className="settings-save-button"
            onClick={onSave}
          >
            {t("settings.saveCustomAi")}
          </Button>
        </div>
      </section>
      <section className="panel settings-panel">
        <div className="table-toolbar">
          <h2>{t("settings.apiManagement")}</h2>
          <div className="hero-actions">
            <Button appearance="primary" onClick={onAddApi}>
              {t("settings.addApi")}
            </Button>
          </div>
        </div>
        <ResponsiveGrid
          className="api-profile-grid-wrap"
          items={apiProfiles}
          columns={apiColumns}
          getRowId={(profile) => profile.id}
          emptyText={t("settings.noApiProfiles")}
        />
      </section>
    </div>
  );
}

function renderProxyTestResult(
  row: ProxyRow,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  const text = (row.last_test_result || "").trim();
  if (!text && row.last_tested_at)
    return <span className="proxy-test-chip error">{t("proxies.failed")}</span>;
  if (!text)
    return (
      <span className="proxy-test-chip idle">
        {t("proxies.manualUntested")}
      </span>
    );

  const latencyMatch = text.match(/(\d+)ms/i);
  if (row.is_valid && latencyMatch)
    return <span className="proxy-test-chip success">{latencyMatch[1]}ms</span>;
  if (row.is_valid)
    return (
      <span className="proxy-test-chip success">{t("proxies.available")}</span>
    );

  const normalized = text.toLowerCase();
  let label = t("proxies.error");
  let tone = "error";

  if (normalized.includes("authentication failed"))
    label = t("proxies.authFailed");
  else if (normalized.includes("timed out") || normalized.includes("timeout"))
    label = t("proxies.timeout");
  else if (normalized.includes("refused")) label = t("proxies.refused");
  else if (normalized.includes("closed") || normalized.includes("reset"))
    label = t("proxies.disconnected");
  else if (normalized.includes("not found")) label = t("proxies.notFound");
  else if (normalized.includes("rejected")) label = t("proxies.rejected");
  else if (
    normalized.includes("version") ||
    normalized.includes("protocol") ||
    normalized.includes("method")
  ) {
    label = t("proxies.protocolError");
    tone = "warning";
  } else if (
    normalized.includes("unreachable") ||
    normalized.includes("host") ||
    normalized.includes("network")
  ) {
    label = t("proxies.networkError");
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

function renderNodeLatency(
  node: ProxySubscriptionNodePreview,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  if (node.test_status === "ok" && typeof node.latency_ms === "number") {
    return (
      <strong className="proxy-node-latency ok">{node.latency_ms} ms</strong>
    );
  }
  if (node.test_status === "timeout") {
    return <strong className="proxy-node-latency error">Timeout</strong>;
  }
  if (node.test_status === "error") {
    return <strong className="proxy-node-latency error">Failed</strong>;
  }
  return (
    <strong className="proxy-node-latency idle">{t("proxies.untested")}</strong>
  );
}

function renderProxyRuntimeSummary(
  status: ProxyRuntimeStatus | null,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  if (!status) return t("proxyRuntime.unread");
  if (status.running)
    return t("proxyRuntime.running", {
      count: status.enabled_node_count || 0,
      pid: status.pid ?? "-",
    });
  if (status.missing_binary) return t("proxyRuntime.missingBinary");
  if (!status.ok || status.last_error) return t("proxyRuntime.error");
  return status.message || t("proxyRuntime.stopped");
}

function renderUpdateNoticeText(
  notice: UpdateNotice,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  if (notice.status === "available")
    return t("update.available", { version: notice.version ?? "" });
  if (notice.status === "downloading")
    return typeof notice.progress === "number"
      ? t("update.downloading", { progress: notice.progress })
      : t("update.downloadingUnknown");
  if (notice.status === "installing") return t("update.installing");
  return "";
}

function splitProxyOptions(proxies: ProxyRow[]) {
  const manual = proxies.filter(
    (proxy) => proxy.source_type !== "subscription",
  );
  const subscription = proxies.filter(
    (proxy) => proxy.source_type === "subscription",
  );
  return { manual, subscription };
}

function proxyOptionLabel(
  proxy: ProxyRow,
  proxySubscriptions: ProxySubscriptionRow[],
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  const portSuffix = proxy.proxy_port > 0 ? `:${proxy.proxy_port}` : "";
  const displayName = `${proxy.name}${portSuffix}`;

  if (proxy.source_type === "subscription" && proxy.source_subscription_id) {
    const subscription = proxySubscriptions.find(
      (item) => item.id === proxy.source_subscription_id,
    );
    const node =
      subscription?.nodes?.find(
        (item) => subscriptionNodeKey(item) === (proxy.source_node_key || ""),
      ) ??
      subscription?.preview_nodes?.find(
        (item) => subscriptionNodeKey(item) === (proxy.source_node_key || ""),
      );
    if (node) {
      if (node.test_status === "ok" && typeof node.latency_ms === "number")
        return `${displayName} · ${node.latency_ms}ms`;
      if (node.test_status === "timeout") return `${displayName} · ${t("proxies.timeout")}`;
      if (node.test_status === "error") return `${displayName} · ${t("proxies.error")}`;
      return `${displayName} · ${t("proxies.untested")}`;
    }
  }
  const test = (proxy.last_test_result || "").trim();
  if (!test) return `${displayName} · ${t("proxies.manualUntested")}`;
  if (proxy.is_valid) {
    const latencyMatch = test.match(/(\d+)ms/i);
    return `${displayName} · ${latencyMatch ? `${latencyMatch[1]}ms` : t("proxies.available")}`;
  }
  const normalized = test.toLowerCase();
  if (normalized.includes("timed out") || normalized.includes("timeout"))
    return `${displayName} · ${t("proxies.timeout")}`;
  if (normalized.includes("refused")) return `${displayName} · ${t("proxies.refused")}`;
  if (normalized.includes("authentication failed"))
    return `${displayName} · ${t("proxies.authFailed")}`;
  return `${displayName} · ${t("proxies.error")}`;
}

function subscriptionNodeKey(node: ProxySubscriptionNodePreview) {
  if (node.node_key) return node.node_key;
  return [
    node.name || "",
    node.type || "",
    node.server || "",
    String(node.port || 0),
    String(Math.max(0, Number(node._node_index ?? 0) || 0)),
  ].join("|");
}

function SubscriptionProxyPanel({
  items,
  onAdd,
  onDelete,
  onRefresh,
  onRestartRuntime,
  onSpeedTest,
  onSpeedTestAll,
  onStopRuntime,
  onToggleEnabled,
}: {
  items: ProxySubscriptionRow[];
  onAdd: () => void;
  onDelete: (id: number) => void;
  onRefresh: (id: number) => void;
  onRestartRuntime: () => void;
  onSpeedTest: (id: number) => void;
  onSpeedTestAll: () => void;
  onStopRuntime: () => void;
  onToggleEnabled: (id: number, enabled: boolean) => void;
}) {
  const { t } = useI18n();
  const [collapsedIds, setCollapsedIds] = useState<Set<number>>(
    () => new Set(),
  );

  const toggleCollapsed = (id: number) => {
    setCollapsedIds((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  return (
    <section className="proxy-subscription-panel">
      <div className="table-toolbar proxy-subscription-toolbar">
        <div className="hero-actions">
          <Button appearance="primary" onClick={onAdd}>
            {t("proxies.newSubscription")}
          </Button>
          <Button onClick={onSpeedTestAll}>{t("proxies.speedTestAll")}</Button>
          <Button onClick={onStopRuntime}>{t("proxies.stopCore")}</Button>
          <Button appearance="primary" onClick={onRestartRuntime}>
            {t("proxies.restartCore")}
          </Button>
        </div>
      </div>

      <div className="proxy-subscription-list">
        {items.length === 0 ? (
          <div className="proxy-subscription-empty">
            <strong>{t("proxies.emptySubscriptionTitle")}</strong>
            <span>{t("proxies.emptySubscriptionText")}</span>
          </div>
        ) : (
          items.map((item) => {
            const visibleNodes =
              (item.nodes && item.nodes.length > 0
                ? item.nodes
                : item.preview_nodes) || [];
            const collapsed = collapsedIds.has(item.id);
            return (
              <section className="proxy-subscription-section" key={item.id}>
                <div className="proxy-subscription-divider">
                  <span>{item.name}</span>
                  <div className="proxy-subscription-divider-line" />
                  <div className="account-row-actions">
                    <button
                      aria-label={
                        collapsed
                          ? t("proxies.expandNodes")
                          : t("proxies.collapseNodes")
                      }
                      className="account-action-icon collapse"
                      onClick={() => toggleCollapsed(item.id)}
                      title={
                        collapsed
                          ? t("proxies.expandNodes")
                          : t("proxies.collapseNodes")
                      }
                      type="button"
                    >
                      <CollapseChevronIcon collapsed={collapsed} />
                    </button>
                    <button
                      className={
                        Boolean(item.enabled)
                          ? "account-online-switch on"
                          : "account-online-switch"
                      }
                      onClick={() =>
                        onToggleEnabled(item.id, !Boolean(item.enabled))
                      }
                      title={
                        Boolean(item.enabled)
                          ? t("proxies.disable")
                          : t("proxies.enable")
                      }
                      type="button"
                    >
                      <span />
                    </button>
                    <button
                      className="account-action-icon validate"
                      onClick={() => onRefresh(item.id)}
                      title={t("proxies.refreshSubscription")}
                      type="button"
                    >
                      <TestProxyIcon />
                    </button>
                    <button
                      className="account-action-icon speed"
                      onClick={() => onSpeedTest(item.id)}
                      title={t("proxies.speedTest")}
                      type="button"
                    >
                      <WifiProxyIcon />
                    </button>
                    <button
                      className="account-action-icon delete"
                      onClick={() => onDelete(item.id)}
                      title={t("proxies.delete")}
                      type="button"
                    >
                      <DeleteTaskIcon />
                    </button>
                  </div>
                </div>
                <div className="proxy-subscription-meta-row">
                  <span title={item.subscription_url}>
                    {item.subscription_url}
                  </span>
                  <small>
                    {item.node_count
                      ? t("proxies.nodeCount", { count: item.node_count })
                      : t("proxies.notParsed")}
                    {item.node_summary ? ` · ${item.node_summary}` : ""}
                    {item.last_error
                      ? ` · ${item.last_error}`
                      : item.last_refresh_at
                        ? ` · ${item.last_refresh_at}`
                        : ""}
                  </small>
                </div>
                {collapsed ? null : (
                  <div className="proxy-node-grid">
                    {visibleNodes.map((node, index) => (
                      <div
                        className="proxy-node-card"
                        key={`${item.id}-${index}-${node.name}`}
                      >
                        <div className="proxy-node-flag">
                          {nodeFlag(node.name)}
                        </div>
                        <strong className="proxy-node-name">{node.name}</strong>
                        <span className="proxy-node-type">
                          {node.type || "-"}
                        </span>
                        {node.assigned_port ? (
                          <span className="proxy-node-port">
                            :{node.assigned_port}
                          </span>
                        ) : null}
                        {renderNodeLatency(node, t)}
                      </div>
                    ))}
                  </div>
                )}
              </section>
            );
          })
        )}
      </div>
    </section>
  );
}

function ProxiesView({
  proxies,
  proxySubscriptions,
  selectedProxyIds,
  onAdd,
  onBulkDelete,
  onBulkImport,
  onBulkTest,
  onRefresh,
  onRestartProxyRuntime,
  onSelectProxies,
  onStopProxyRuntime,
  onToggleEnabled,
  onTest,
  onDelete,
  onEdit,
  onProxySubscriptionAdd,
  onProxySubscriptionDelete,
  onProxySubscriptionRefresh,
  onProxySubscriptionSpeedTest,
  onProxySubscriptionSpeedTestAll,
  onProxySubscriptionToggleEnabled,
}: {
  proxies: ProxyRow[];
  proxySubscriptions: ProxySubscriptionRow[];
  selectedProxyIds: Set<number>;
  onAdd: () => void;
  onBulkDelete: () => void;
  onBulkImport: () => void;
  onBulkTest: () => void;
  onRefresh: () => void;
  onRestartProxyRuntime: () => void;
  onSelectProxies: (proxyIds: Set<number>) => void;
  onStopProxyRuntime: () => void;
  onToggleEnabled: (id: number, enabled: boolean) => void;
  onTest: (id: number) => void;
  onDelete: (id: number) => void;
  onEdit: (proxy: ProxyRow) => void;
  onProxySubscriptionAdd: () => void;
  onProxySubscriptionDelete: (id: number) => void;
  onProxySubscriptionRefresh: (id: number) => void;
  onProxySubscriptionSpeedTest: (id: number) => void;
  onProxySubscriptionSpeedTestAll: () => void;
  onProxySubscriptionToggleEnabled: (id: number, enabled: boolean) => void;
}) {
  const { t } = useI18n();
  const [proxyTab, setProxyTab] = useState<"manual" | "subscription">(
    "subscription",
  );
  const manualProxies = proxies.filter(
    (proxy) => proxy.source_type !== "subscription",
  );
  const columns: TableColumnDefinition<ProxyRow>[] = [
    createTableColumn<ProxyRow>({
      columnId: "select",
      renderHeaderCell: () => t("proxies.select"),
      renderCell: (row) => (
        <input
          checked={selectedProxyIds.has(row.id)}
          onChange={(event) => {
            const next = new Set(selectedProxyIds);
            if (event.target.checked) next.add(row.id);
            else next.delete(row.id);
            onSelectProxies(next);
          }}
          type="checkbox"
        />
      ),
    }),
    createTableColumn<ProxyRow>({
      columnId: "name",
      renderHeaderCell: () => t("proxies.name"),
      renderCell: (row) => row.name,
    }),
    createTableColumn<ProxyRow>({
      columnId: "endpoint",
      renderHeaderCell: () => t("proxies.endpoint"),
      renderCell: (row) =>
        `${row.proxy_host || "-"}:${row.proxy_port || "-"}${row.username ? ` / ${t("proxies.credential")}` : ""}`,
    }),
    createTableColumn<ProxyRow>({
      columnId: "protocol",
      renderHeaderCell: () => t("proxies.type"),
      renderCell: (row) => row.proxy_type.toUpperCase(),
    }),
    createTableColumn<ProxyRow>({
      columnId: "test",
      renderHeaderCell: () => t("proxies.testResult"),
      renderCell: (row) => renderProxyTestResult(row, t),
    }),
    createTableColumn<ProxyRow>({
      columnId: "testedAt",
      renderHeaderCell: () => t("proxies.lastTestedAt"),
      renderCell: (row) => row.last_tested_at || "-",
    }),
    createTableColumn<ProxyRow>({
      columnId: "actions",
      renderHeaderCell: () => t("proxies.actions"),
      renderCell: (row) => (
        <div className="account-row-actions">
          <button
            className={
              row.enabled ? "account-online-switch on" : "account-online-switch"
            }
            disabled={row.source_type === "subscription"}
            onClick={() => onToggleEnabled(row.id, !row.enabled)}
            title={
              row.source_type === "subscription"
                ? t("proxies.manageInSubscription")
                : row.enabled
                  ? t("proxies.disable")
                  : t("proxies.enable")
            }
            type="button"
          >
            <span />
          </button>
          <button
            className="account-action-icon validate"
            onClick={() => onTest(row.id)}
            title={t("proxies.test")}
            type="button"
          >
            <TestProxyIcon />
          </button>
          <button
            className="account-action-icon edit"
            disabled={row.source_type === "subscription"}
            onClick={() => onEdit(row)}
            title={
              row.source_type === "subscription"
                ? t("proxies.subscriptionProxyEditDisabled")
                : t("proxies.edit")
            }
            type="button"
          >
            <EditTaskIcon />
          </button>
          <button
            className="account-action-icon delete"
            disabled={row.source_type === "subscription"}
            onClick={() => onDelete(row.id)}
            title={
              row.source_type === "subscription"
                ? t("proxies.subscriptionProxyDeleteDisabled")
                : t("proxies.delete")
            }
            type="button"
          >
            <DeleteTaskIcon />
          </button>
        </div>
      ),
    }),
  ];
  return (
    <section className="panel table-panel proxy-panel">
      <div className="table-toolbar">
        <div>
          <h2>{t("proxies.title")}</h2>
        </div>
      </div>
      <TabList
        className="panel-tabs"
        selectedValue={proxyTab}
        onTabSelect={(_, data) =>
          setProxyTab(data.value as "manual" | "subscription")
        }
      >
        <Tab id="proxy-subscription" value="subscription">
          {t("proxies.subscriptionTab")}
        </Tab>
        <Tab id="proxy-manual" value="manual">
          {t("proxies.manualTab")}
        </Tab>
      </TabList>
      {proxyTab === "manual" ? (
        <>
          <div className="table-toolbar proxy-toolbar">
            <div className="hero-actions">
              <Button
                disabled={selectedProxyIds.size === 0}
                onClick={onBulkTest}
              >
                {t("proxies.bulkTest")}
              </Button>
              <Button
                disabled={selectedProxyIds.size === 0}
                onClick={onBulkDelete}
              >
                {t("proxies.bulkDelete")}
              </Button>
              <Button onClick={onBulkImport}>{t("proxies.bulkImport")}</Button>
              <Button onClick={onRefresh}>{t("proxies.refresh")}</Button>
              <Button appearance="primary" onClick={onAdd}>
                {t("proxies.addProxy")}
              </Button>
            </div>
          </div>
          <ResponsiveGrid
            className="proxy-grid-wrap"
            items={manualProxies}
            columns={columns}
            getRowId={(row) => row.id}
            emptyText={t("proxies.emptyManual")}
          />
        </>
      ) : (
        <SubscriptionProxyPanel
          items={proxySubscriptions}
          onAdd={onProxySubscriptionAdd}
          onDelete={onProxySubscriptionDelete}
          onRefresh={onProxySubscriptionRefresh}
          onRestartRuntime={onRestartProxyRuntime}
          onSpeedTest={onProxySubscriptionSpeedTest}
          onSpeedTestAll={onProxySubscriptionSpeedTestAll}
          onStopRuntime={onStopProxyRuntime}
          onToggleEnabled={onProxySubscriptionToggleEnabled}
        />
      )}
    </section>
  );
}

function LogsView({
  logs,
  onClear,
  onRefresh,
}: {
  logs: LogRow[];
  onClear: () => void;
  onRefresh: () => void;
}) {
  const { language, t } = useI18n();
  const [levelFilter, setLevelFilter] = useState("all");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [eventTypeFilter, setEventTypeFilter] = useState("all");
  const [keywordFilter, setKeywordFilter] = useState("");
  const [expandedLogId, setExpandedLogId] = useState<number | null>(null);
  const levels = Array.from(
    new Set(logs.map((row) => row.level.toLowerCase()).filter(Boolean)),
  ).sort();
  const eventTypes = Array.from(
    new Set(logs.map((row) => row.event_type).filter(Boolean)),
  ).sort();
  const categoryOptions = [
    { value: "all", label: t("logs.allCategories") },
    { value: "monitor", label: t("logs.categoryMonitor") },
    { value: "group_message", label: t("logs.categoryGroupMessage") },
    { value: "bulk_invite", label: t("logs.categoryBulkInvite") },
    { value: "nurture", label: t("logs.categoryNurture") },
    {
      value: "active_user_collect",
      label: t("logs.categoryActiveUserCollect"),
    },
    { value: "verification", label: t("logs.categoryVerification") },
    { value: "account", label: t("logs.categoryAccount") },
    { value: "conversation", label: t("logs.categoryConversation") },
    { value: "proxy", label: t("logs.categoryProxy") },
    { value: "resource", label: t("logs.categoryResource") },
    { value: "task", label: t("logs.categoryTask") },
    { value: "risk", label: t("logs.categoryRisk") },
    { value: "other", label: t("logs.categoryOther") },
  ];
  const matchesCategory = (eventType: string, category: string) => {
    if (category === "all") return true;
    const matchers: Record<string, (value: string) => boolean> = {
      monitor: (value) =>
        value.startsWith("task_worker_") ||
        value.startsWith("task_group_") ||
        value.startsWith("task_listener_") ||
        value.startsWith("keyword_") ||
        value.startsWith("forward_") ||
        value.startsWith("catch_up_") ||
        value.startsWith("pending_first_reply_"),
      group_message: (value) =>
        value.startsWith("group_message_") || value.startsWith("asset_group_message_"),
      bulk_invite: (value) => value.startsWith("bulk_invite_"),
      nurture: (value) => value.startsWith("nurture_"),
      active_user_collect: (value) => value.startsWith("active_user_collect_"),
      verification: (value) =>
        value.startsWith("group_verification_") ||
        value.startsWith("verification_"),
      account: (value) =>
        value.startsWith("account_") ||
        value.startsWith("accounts_") ||
        value === "session_import",
      conversation: (value) =>
        value.startsWith("dm_") || value.startsWith("conversation_"),
      proxy: (value) =>
        value.startsWith("proxy_") || value.startsWith("task_proxy_warmup_"),
      resource: (value) =>
        value.startsWith("tg_resource_") || value.startsWith("resource_"),
      task: (value) =>
        value === "task_saved" ||
        value === "task_deleted" ||
        value === "task_status_changed",
      risk: (value) =>
        value === "task_account_risk_blocked" ||
        value.startsWith("task_runtime_prepare_") ||
        value.startsWith("task_auto_stopped_") ||
        value.startsWith("risk_"),
    };
    if (category === "other")
      return !Object.keys(matchers).some((key) => matchers[key](eventType));
    return matchers[category]?.(eventType) || false;
  };
  const visibleLogs = logs.filter((row) => {
    if (levelFilter !== "all" && row.level.toLowerCase() !== levelFilter)
      return false;
    if (!matchesCategory(row.event_type, categoryFilter)) return false;
    if (eventTypeFilter !== "all" && row.event_type !== eventTypeFilter)
      return false;
    const keyword = keywordFilter.trim().toLowerCase();
    if (keyword) {
      const label = EVENT_LABELS[row.event_type] || "";
      const haystack =
        `${row.event_type} ${label} ${row.message || ""} ${row.details || ""}`.toLowerCase();
      if (!haystack.includes(keyword)) return false;
    }
    return true;
  });

  // Map stable event codes to localized labels while leaving backend log bodies untouched.
  const EVENT_LABELS: Record<string, string> = {
    verification_not_detected: t("logs.eventVerificationNotDetected"),
    verification_detected: t("logs.eventVerificationDetected"),
    verification_channel_follow_success: t(
      "logs.eventVerificationChannelFollowSuccess",
    ),
    verification_channel_follow_failed: t(
      "logs.eventVerificationChannelFollowFailed",
    ),
    verification_button_quiz_auto: t("logs.eventVerificationButtonQuizAuto"),
    verification_text_answer_auto: t("logs.eventVerificationTextAnswerAuto"),
    verification_needs_manual: t("logs.eventVerificationNeedsManual"),
    verification_complex: t("logs.eventVerificationComplex"),
    verification_pushed_to_chat: t("logs.eventVerificationPushedToChat"),
    verification_handler_error: t("logs.eventVerificationHandlerError"),
    group_verification_check_started: t(
      "logs.eventGroupVerificationCheckStarted",
    ),
    group_verification_not_detected: t(
      "logs.eventGroupVerificationNotDetected",
    ),
    group_verification_detected: t("logs.eventGroupVerificationDetected"),
    group_verification_auto_failed: t("logs.eventGroupVerificationAutoFailed"),
    group_verification_manual_created: t(
      "logs.eventGroupVerificationManualCreated",
    ),
    group_verification_manual_completed: t(
      "logs.eventGroupVerificationManualCompleted",
    ),
    group_message_send_success: t("logs.eventGroupMessageSendSuccess"),
    group_message_send_permission_blocked: t(
      "logs.eventGroupMessageSendPermissionBlocked",
    ),
    group_message_resolve_group_failed: t(
      "logs.eventGroupMessageResolveGroupFailed",
    ),
    group_message_join_pending_approval: t(
      "logs.eventGroupMessageJoinPendingApproval",
    ),
    group_message_send_group_forbidden: t(
      "logs.eventGroupMessageSendGroupForbidden",
    ),
    group_message_send_group_paid: t("logs.eventGroupMessageSendGroupPaid"),
    group_message_send_group_not_found: t(
      "logs.eventGroupMessageSendGroupNotFound",
    ),
    group_message_send_group_invalid_link: t(
      "logs.eventGroupMessageSendGroupInvalidLink",
    ),
    group_message_account_consecutive_failures: t(
      "logs.eventGroupMessageAccountConsecutiveFailures",
    ),
    group_message_task_started: t("logs.eventGroupMessageTaskStarted"),
    group_message_task_finished: t("logs.eventGroupMessageTaskFinished"),
    group_message_task_stopped: t("logs.eventGroupMessageTaskStopped"),
    group_message_record_retry: t("logs.eventGroupMessageRecordRetry"),
    group_message_failed_records_retry: t(
      "logs.eventGroupMessageFailedRecordsRetry",
    ),
    group_message_verification_blocked: t(
      "logs.eventGroupMessageVerificationBlocked",
    ),
    group_message_task_missing_resources: t(
      "logs.eventGroupMessageTaskMissingResources",
    ),
    group_message_task_runtime_error: t(
      "logs.eventGroupMessageTaskRuntimeError",
    ),
    group_message_task_scheduled_wait: t(
      "logs.eventGroupMessageTaskScheduledWait",
    ),
    group_message_ai_generate_failed: t(
      "logs.eventGroupMessageAiGenerateFailed",
    ),
    bulk_invite_contact_success: t("logs.eventBulkInviteContactSuccess"),
    bulk_invite_contact_skipped: t("logs.eventBulkInviteContactSkipped"),
    bulk_invite_contact_failed: t("logs.eventBulkInviteContactFailed"),
    bulk_invite_contact_floodwait: t("logs.eventBulkInviteContactFloodwait"),
    bulk_invite_contact_error: t("logs.eventBulkInviteContactError"),
    bulk_invite_contact_preparing: t("logs.eventBulkInviteContactPreparing"),
    bulk_invite_contact_running: t("logs.eventBulkInviteContactRunning"),
    bulk_invite_account_states_reset: t(
      "logs.eventBulkInviteAccountStatesReset",
    ),
    bulk_invite_contact_admin_cleanup_success: t(
      "logs.eventBulkInviteAdminCleanupSuccess",
    ),
    bulk_invite_contact_admin_cleanup_skipped: t(
      "logs.eventBulkInviteAdminCleanupSkipped",
    ),
    bulk_invite_contact_admin_cleanup_error: t(
      "logs.eventBulkInviteAdminCleanupError",
    ),
    bulk_invite_admin_cleanup_started: t(
      "logs.eventBulkInviteAdminCleanupStarted",
    ),
    bulk_invite_stop_finished: t("logs.eventBulkInviteStopFinished"),
    bulk_invite_admin_cleanup_failed: t(
      "logs.eventBulkInviteAdminCleanupError",
    ),
    nurture_task_initialized: t("logs.eventNurtureTaskInitialized"),
    nurture_task_stopped: t("logs.eventNurtureTaskStopped"),
    nurture_task_loop_error: t("logs.eventNurtureTaskLoopError"),
    nurture_task_fatal_error: t("logs.eventNurtureTaskFatalError"),
    active_user_collect_started: t("logs.eventActiveUserCollectStarted"),
    active_user_collect_stopped: t("logs.eventActiveUserCollectStopped"),
    active_user_collect_group_done: t("logs.eventActiveUserCollectGroupDone"),
    active_user_collect_group_error: t("logs.eventActiveUserCollectGroupError"),
    active_user_collect_error: t("logs.eventActiveUserCollectError"),
    task_saved: t("logs.eventTaskSaved"),
    task_deleted: t("logs.eventTaskDeleted"),
    task_status_changed: t("logs.eventTaskStatusChanged"),
    account_frozen_detected: t("logs.eventAccountFrozenDetected"),
  };

  const parseLogDetails = (value: string | undefined) => {
    if (!value?.trim()) return {};
    try {
      const parsed = JSON.parse(value) as unknown;
      return parsed && typeof parsed === "object" && !Array.isArray(parsed)
        ? (parsed as Record<string, unknown>)
        : {};
    } catch {
      return {};
    }
  };

  const logDetailValue = (value: unknown, fallback = "-") => {
    const text = String(value ?? "").trim();
    return text || fallback;
  };

  const localizeBulkInviteLogMessage = (row: LogRow) => {
    const details = parseLogDetails(row.details);
    const reason = logDetailValue(
      details.reason || details.error_message || row.message,
    );
    const params = {
      taskId: logDetailValue(details.task_id),
      accountId: logDetailValue(details.account_id),
      reason,
    };
    const templates: Record<string, string> = {
      bulk_invite_contact_admin_cleanup_success:
        "logs.detailBulkInviteAdminCleanupSuccess",
      bulk_invite_contact_admin_cleanup_skipped:
        "logs.detailBulkInviteAdminCleanupSkipped",
      bulk_invite_contact_admin_cleanup_error:
        "logs.detailBulkInviteAdminCleanupError",
      bulk_invite_admin_cleanup_started:
        "logs.detailBulkInviteAdminCleanupStarted",
      bulk_invite_stop_finished: "logs.detailBulkInviteStopFinished",
      bulk_invite_admin_cleanup_failed:
        "logs.detailBulkInviteAdminCleanupError",
    };
    const template = templates[row.event_type];
    return template ? t(template, params) : row.message || row.details || "-";
  };

  const localizeLogMessage = (row: LogRow) => {
    if (row.event_type.startsWith("bulk_invite_")) {
      return localizeBulkInviteLogMessage(row);
    }
    return localizeGroupMessageLogMessage(row, language, t);
  };

  const renderEventCell = (row: LogRow) => {
    const label = EVENT_LABELS[row.event_type];
    if (label) {
      return <span title={row.event_type}>{label}</span>;
    }
    return row.event_type;
  };

  const columns: TableColumnDefinition<LogRow>[] = [
    createTableColumn<LogRow>({
      columnId: "time",
      renderHeaderCell: () => t("logs.time"),
      renderCell: (row) => (
        <span style={{ fontWeight: 400 }}>{row.created_at}</span>
      ),
    }),
    createTableColumn<LogRow>({
      columnId: "level",
      renderHeaderCell: () => t("logs.level"),
      renderCell: (row) => row.level.toUpperCase(),
    }),
    createTableColumn<LogRow>({
      columnId: "event",
      renderHeaderCell: () => t("logs.event"),
      renderCell: renderEventCell,
    }),
    createTableColumn<LogRow>({
      columnId: "message",
      renderHeaderCell: () => t("logs.details"),
      renderCell: (row) => {
        const text = localizeLogMessage(row);
        return (
          <span className="log-message-cell" title={text}>
            {text}
          </span>
        );
      },
    }),
  ];
  return (
    <section className="panel table-panel">
      <div className="table-toolbar">
        <div>
          <h2>{t("logs.title")}</h2>
        </div>
        <div className="hero-actions">
          <select
            className="log-level-filter"
            value={categoryFilter}
            onChange={(event) => {
              setCategoryFilter(event.target.value);
              setEventTypeFilter("all");
            }}
          >
            <option value="all">{t("logs.allCategories")}</option>
            {categoryOptions
              .filter((option) => option.value !== "all")
              .map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
          </select>
          <select
            className="log-level-filter"
            value={eventTypeFilter}
            onChange={(event) => setEventTypeFilter(event.target.value)}
          >
            <option value="all">{t("logs.allEvents")}</option>
            {eventTypes
              .filter((eventType) => matchesCategory(eventType, categoryFilter))
              .map((eventType) => (
                <option key={eventType} value={eventType}>
                  {EVENT_LABELS[eventType] || eventType}
                </option>
              ))}
          </select>
          <select
            className="log-level-filter"
            value={levelFilter}
            onChange={(event) => setLevelFilter(event.target.value)}
          >
            <option value="all">{t("logs.allLevels")}</option>
            {levels.map((level) => (
              <option key={level} value={level}>
                {level.toUpperCase()}
              </option>
            ))}
          </select>
          <input
            className="log-level-filter"
            placeholder={t("logs.searchPlaceholder")}
            value={keywordFilter}
            onChange={(event) => setKeywordFilter(event.target.value)}
          />
          <Button
            onClick={() => {
              setCategoryFilter("all");
              setEventTypeFilter("all");
              setLevelFilter("all");
              setKeywordFilter("");
            }}
          >
            {t("logs.resetFilters")}
          </Button>
          <Button onClick={onClear}>{t("logs.clear")}</Button>
          <Button onClick={onRefresh}>{t("logs.refresh")}</Button>
        </div>
      </div>
      <ResponsiveGrid
        className="logs-grid-wrap"
        items={visibleLogs}
        columns={columns}
        getRowId={(row) => row.id}
        getRowClassName={(row) =>
          row.id === expandedLogId ? "log-row-expanded" : ""
        }
        onRowDoubleClick={(_, row) =>
          setExpandedLogId((current) => (current === row.id ? null : row.id))
        }
        emptyText={t("logs.empty")}
      />
    </section>
  );
}

function RiskView({
  templates,
  onAdd,
  onCopy,
  onDelete,
  onEdit,
}: {
  templates: RiskRow[];
  onAdd: () => void;
  onCopy: (key: string) => void;
  onDelete: (key: string) => void;
  onEdit: (item: RiskRow) => void;
}) {
  const { t } = useI18n();
  return (
    <section className="panel risk-template-panel">
      <div className="table-toolbar">
        <div>
          <h2>{t("settings.riskTemplates")}</h2>
          <p>{t("settings.riskDescription")}</p>
        </div>
        <Button appearance="primary" onClick={onAdd}>
          {t("settings.addRiskTemplate")}
        </Button>
      </div>
      <div className="risk-notice">
        <strong>{t("settings.currentRiskModel")}</strong>
        <span>{t("settings.riskNoticeBody")}</span>
      </div>
      <div className="policy-list">
        {templates.map((item) => (
          <RiskTemplateCard
            item={item}
            key={item.key}
            onCopy={onCopy}
            onDelete={onDelete}
            onEdit={onEdit}
          />
        ))}
      </div>
    </section>
  );
}

function RiskTemplateCard({
  item,
  onCopy,
  onDelete,
  onEdit,
}: {
  item: RiskRow;
  onCopy: (key: string) => void;
  onDelete: (key: string) => void;
  onEdit: (item: RiskRow) => void;
}) {
  const { t } = useI18n();
  return (
    <div className="policy-card">
      <i style={{ background: item.color }} />
      <div>
        <strong>{item.name}</strong>
        <span>
          {t("settings.dmSummary", {
            hour: item.hour,
            day: item.day,
            seconds: item.dm_interval_seconds || 0,
          })}
        </span>
        <span>
          {t("settings.groupSummary", {
            joinDay: item.join_day,
            groupHour: item.gmsg_hour,
            groupDay: item.gmsg_day,
            seconds: item.cross_group_message_interval_seconds || 0,
          })}
        </span>
        {Boolean(item.passive_reply_unlimited) && (
          <span>{t("appFeedback.passiveReplyUnlimited")}</span>
        )}
        <small>{item.note || t("settings.noNotes")}</small>
      </div>
      <em>{t("settings.boundGroups", { count: 0 })}</em>
      <div className="row-actions">
        <Button size="small" onClick={() => onEdit(item)}>
          {t("settings.edit")}
        </Button>
        <Button size="small" onClick={() => onCopy(item.key)}>
          {t("settings.copy")}
        </Button>
        <Button size="small" onClick={() => onDelete(item.key)}>
          {t("settings.delete")}
        </Button>
      </div>
    </div>
  );
}

function RiskTemplateTable({
  items,
  onCopy,
  onDelete,
  onEdit,
}: {
  items: RiskRow[];
  onCopy: (key: string) => void;
  onDelete: (key: string) => void;
  onEdit: (item: RiskRow) => void;
}) {
  const { t } = useI18n();
  return (
    <div className="customers-table risk-template-table">
      <div className="customers-table-header risk-template-table-row">
        <span>{t("settings.riskTemplateName")}</span>
        <span>{t("settings.dmLimit")}</span>
        <span>{t("settings.joinLimit")}</span>
        <span>{t("settings.groupMessage")}</span>
        <span>{t("settings.crossGroupInterval")}</span>
        <span>{t("settings.passiveReply")}</span>
        <span>{t("settings.notes")}</span>
        <span>{t("settings.actions")}</span>
      </div>
      <div className="customers-table-body">
        {items.length === 0 && (
          <div className="customers-table-empty">
            {t("settings.noRiskTemplates")}
          </div>
        )}
        {items.map((item) => (
          <div
            className="customers-table-row risk-template-table-row"
            key={item.key}
          >
            <span className="risk-template-name-cell">
              <i style={{ background: item.color }} />
              <strong>{item.name}</strong>
            </span>
            <span className="customers-cell-ellipsis">
              {item.hour}
              {t("settings.perHour")} · {item.day}
              {t("settings.perDay")} ·{" "}
              {t("settings.interval", {
                seconds: item.dm_interval_seconds || 0,
              })}
            </span>
            <span>
              {item.join_day}
              {t("settings.perDay")}
            </span>
            <span>
              {item.gmsg_hour}
              {t("settings.perHour")} · {item.gmsg_day}
              {t("settings.perDay")}
            </span>
            <span>
              {t("settings.seconds", {
                seconds: item.cross_group_message_interval_seconds || 0,
              })}
            </span>
            <span>
              {Boolean(item.passive_reply_unlimited)
                ? t("settings.unlimited")
                : t("settings.limited")}
            </span>
            <span className="customers-cell-ellipsis">
              {item.note || "-"}
            </span>
            <span className="customers-cell-actions">
              <button
                className="account-action-icon edit"
                onClick={() => onEdit(item)}
                title={t("settings.edit")}
                type="button"
              >
                <EditTaskIcon />
              </button>
              <button
                className="account-action-icon copy"
                onClick={() => onCopy(item.key)}
                title={t("settings.copy")}
                type="button"
              >
                <CopyTaskIcon />
              </button>
              <button
                className="account-action-icon delete"
                onClick={() => onDelete(item.key)}
                title={t("settings.delete")}
                type="button"
              >
                <DeleteTaskIcon />
              </button>
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function KnowledgeView({
  items,
  onAdd,
  onCopy,
  onDelete,
  onEdit,
  onSetDefault,
}: {
  items: KnowledgeBase[];
  onAdd: () => void;
  onCopy: (id: number) => void;
  onDelete: (id: number) => void;
  onEdit: (item: KnowledgeBase) => void;
  onSetDefault: (id: number) => void;
}) {
  const { t } = useI18n();
  return (
    <section className="panel knowledge-panel">
      <div className="table-toolbar">
        <div>
          <h2>{t("knowledge.title")}</h2>
          <p>{t("knowledge.subtitle")}</p>
        </div>
        <div className="hero-actions">
          <Button appearance="primary" onClick={onAdd}>
            {t("knowledge.add")}
          </Button>
        </div>
      </div>
      <div className="customers-table knowledge-table">
        <div className="customers-table-header knowledge-table-row">
          <span>{t("knowledge.name")}</span>
          <span>{t("knowledge.summary")}</span>
          <span>{t("knowledge.default")}</span>
          <span>{t("knowledge.updatedAt")}</span>
          <span>{t("knowledge.actions")}</span>
        </div>
        <div className="customers-table-body">
          {items.length === 0 && (
            <div className="customers-table-empty">{t("knowledge.empty")}</div>
          )}
          {items.map((item) => (
            <div
              className="customers-table-row knowledge-table-row"
              key={item.id}
            >
              <span className="knowledge-name-cell">
                <strong>{item.name}</strong>
              </span>
              <span className="customers-cell-ellipsis" title={item.content}>
                {item.content ? item.content.slice(0, 120) : "-"}
              </span>
              <span>
                {Boolean(item.is_default) ? (
                  <span className="customers-tag">
                    {t("knowledge.default")}
                  </span>
                ) : (
                  "-"
                )}
              </span>
              <span className="customers-cell-ellipsis">
                {item.updated_at || "-"}
              </span>
              <span className="customers-cell-actions">
                <button
                  className="account-action-icon edit"
                  onClick={() => onEdit(item)}
                  title={t("knowledge.edit")}
                  type="button"
                >
                  <EditTaskIcon />
                </button>
                <button
                  className="account-action-icon copy"
                  onClick={() => onCopy(item.id)}
                  title={t("knowledge.copy")}
                  type="button"
                >
                  <CopyTaskIcon />
                </button>
                {!Boolean(item.is_default) && (
                  <button
                    className="account-action-icon default"
                    onClick={() => onSetDefault(item.id)}
                    title={t("knowledge.setDefault")}
                    type="button"
                  >
                    {t("knowledge.setDefaultShort")}
                  </button>
                )}
                <button
                  className="account-action-icon delete"
                  onClick={() => onDelete(item.id)}
                  title={t("knowledge.delete")}
                  type="button"
                >
                  <DeleteTaskIcon />
                </button>
              </span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function KnowledgeBaseDialogs({
  deleteOpen,
  draft,
  editing,
  onChange,
  onCloseDelete,
  onCloseEditor,
  onConfirmDelete,
  onSave,
  open,
}: {
  deleteOpen: boolean;
  draft: KnowledgeBaseDraft;
  editing: boolean;
  onChange: (draft: KnowledgeBaseDraft) => void;
  onCloseDelete: () => void;
  onCloseEditor: () => void;
  onConfirmDelete: () => void;
  onSave: () => void;
  open: boolean;
}) {
  const { t } = useI18n();
  return (
    <>
      <Dialog open={open} modalType="modal" onOpenChange={(_, data) => !data.open && onCloseEditor()}>
        <DialogSurface className="knowledge-dialog">
          <DialogBody>
            <DialogTitle>
              {editing ? t("knowledge.editTitle") : t("knowledge.addTitle")}
            </DialogTitle>
            <DialogContent>
              <div className="dialog-form knowledge-dialog-form">
                <Label>{t("knowledge.name")}</Label>
                <Input
                  value={draft.name}
                  onChange={(_, data) =>
                    onChange({ ...draft, name: data.value })
                  }
                />
                <Label>{t("knowledge.content")}</Label>
                <textarea
                  className="monitor-task-flat-textarea knowledge-content-textarea"
                  placeholder={t("knowledge.contentPlaceholder")}
                  value={draft.content}
                  onChange={(event) =>
                    onChange({ ...draft, content: event.target.value })
                  }
                />
                <label className="check-row">
                  <input
                    checked={draft.is_default}
                    onChange={(event) =>
                      onChange({ ...draft, is_default: event.target.checked })
                    }
                    type="checkbox"
                  />{" "}
                  <span>{t("knowledge.setAsDefault")}</span>
                </label>
              </div>
            </DialogContent>
            <DialogActions>
              <Button onClick={onCloseEditor}>{t("knowledge.cancel")}</Button>
              <Button appearance="primary" onClick={onSave}>
                {t("knowledge.save")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={deleteOpen} onOpenChange={(_, data) => !data.open && onCloseDelete()}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>{t("knowledge.deleteTitle")}</DialogTitle>
            <DialogContent>{t("knowledge.deleteBody")}</DialogContent>
            <DialogActions>
              <Button onClick={onCloseDelete}>{t("knowledge.cancel")}</Button>
              <Button appearance="primary" onClick={onConfirmDelete}>
                {t("knowledge.delete")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
    </>
  );
}

function ResponsiveGrid<T>({
  className = "",
  items,
  columns,
  getRowId,
  getRowClassName,
  onRowContextMenu,
  onRowDoubleClick,
  emptyText = "No data.",
}: {
  className?: string;
  items: T[];
  columns: TableColumnDefinition<T>[];
  getRowId: (item: T) => string | number;
  getRowClassName?: (item: T) => string;
  onRowContextMenu?: (event: React.MouseEvent, item: T) => void;
  onRowDoubleClick?: (event: React.MouseEvent, item: T) => void;
  emptyText?: string;
}) {
  return (
    <div className={`account-grid-wrap copyable-grid ${className}`.trim()}>
      {items.length === 0 ? (
        <div className="empty-state">{emptyText}</div>
      ) : (
        <DataGrid
          items={items}
          columns={columns}
          sortable
          getRowId={getRowId}
          focusMode="composite"
        >
          <DataGridHeader>
            <DataGridRow>
              {({ renderHeaderCell }) => (
                <DataGridHeaderCell>{renderHeaderCell()}</DataGridHeaderCell>
              )}
            </DataGridRow>
          </DataGridHeader>
          <DataGridBody<T>>
            {({ item, rowId }) => (
              <DataGridRow<T>
                className={getRowClassName?.(item) || undefined}
                key={rowId}
                onContextMenu={(event: React.MouseEvent) => {
                  if (!onRowContextMenu) return;
                  event.preventDefault();
                  onRowContextMenu(event, item);
                }}
                onDoubleClick={(event: React.MouseEvent) =>
                  onRowDoubleClick?.(event, item)
                }
              >
                {({ renderCell }) => (
                  <DataGridCell>{renderCell(item)}</DataGridCell>
                )}
              </DataGridRow>
            )}
          </DataGridBody>
        </DataGrid>
      )}
    </div>
  );
}
