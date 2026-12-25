export interface AuthSession {
  access_token: string;
  refresh_token: string;
  user: { id: string; email: string; display_name: string; is_superadmin?: boolean };
  tenant: { id: string; name: string; slug: string; role: string; status?: string };
}

export interface RegisterPolicyResponse {
  mode: "open" | "invite_only" | "admin_only";
  default_plan_code: string;
  trial_days: number;
  announcement: { enabled: boolean; text: string; tone: "info" | "warn" | "ok" };
}

export interface WorkspaceMemberItem {
  id?: string;
  user_id: string;
  email: string;
  display_name: string;
  role: string;
  role_label?: string;
  permissions_override?: Record<string, boolean>;
  is_active?: boolean;
  last_login_at?: string | null;
  created_at?: string;
}

export interface WorkspaceInviteItem {
  id: string;
  code: string;
  role: string;
  role_label?: string;
  max_uses: number;
  used_count: number;
  revoked: boolean;
  expired: boolean;
  expires_at: string | null;
  note: string;
  created_at: string;
}

export interface SupportGrantItem {
  id: string;
  mode: "readonly" | "assist" | string;
  reason: string;
  granted_by_email: string;
  active: boolean;
  expires_at: string;
  revoked_at?: string | null;
  last_entered_by_email?: string;
  last_entered_at?: string | null;
  created_at: string;
}

export interface MeResponse {
  user: { id: string; email: string; display_name: string; is_superadmin?: boolean; is_agent?: boolean };
  agent_info?: {
    id: string;
    code: string;
    name: string;
    mode: "both" | "commission" | "wholesale" | string;
    status: string;
    prepaid_balance_usdt: number;
    commission_balance_usdt: number;
  } | null;
  support_info?: {
    support_contact: string;
    source: "agent" | "platform" | string;
    agent_name?: string;
    backup_domains?: string[];
    maintenance_notice?: string;
  };
  announcements?: Array<{
    id: string;
    title: string;
    content: string;
    level: "info" | "warn" | "danger" | string;
    display_mode: "banner" | "popup" | string;
    created_at: string;
  }>;
  tenant: { id: string; name: string; slug: string; role: string; status?: string; referred_by_agent_id?: string | null };
  permissions?: Record<string, boolean>;
  workspaces?: Array<{ id: string; name: string; slug: string; role: string; status: string }>;
  support_session?: {
    grant_id: string;
    mode: "readonly" | "assist" | string;
    expires_at: string;
    tenant_name: string;
  } | null;
  active_support_grant?: {
    id: string;
    mode: string;
    reason: string;
    granted_by_email: string;
    expires_at: string;
    last_entered_by_email?: string;
    last_entered_at?: string | null;
  } | null;
  announcement?: { enabled: boolean; text: string; tone: string };
  subscription: {
    plan_code: string;
    plan_name: string;
    price_cents: number;
    price_usdt?: number;
    status: string;
    max_accounts: number;
    max_running_tasks: number;
    max_members?: number;
    extra_accounts?: number;
    extra_running_tasks?: number;
    extra_members?: number;
    addon_expires_at?: string | null;
    max_proxy_subs?: number;
    max_proxy_nodes?: number;
    monthly_ai_tokens: number;
    ai_tokens_used: number;
    members_count?: number;
    quota_overrides?: Record<string, number>;
    current_period_end: string;
    expired?: boolean;
    in_grace?: boolean;
    days_left?: number;
  };
  members: WorkspaceMemberItem[];
}

export interface AdminOverviewResponse {
  kpis: {
    users_total: number;
    active_users: number;
    superadmins_total: number;
    tenants_total: number;
    suspended_tenants: number;
    accounts_total: number;
    live_tg_accounts: number;
    running_tasks: number;
    active_proxy_routes: number;
    ai_tokens_total: number;
    active_support_grants: number;
  };
  plan_distribution: Record<string, number>;
}

export interface AdminUserItem {
  id: string;
  email: string;
  display_name: string;
  is_active: boolean;
  is_superadmin: boolean;
  disabled_reason: string;
  last_login_at: string | null;
  created_at: string;
  workspaces: Array<{ tenant_id: string; tenant_name: string; role: string; status: string }>;
}

export interface AdminTenantItem {
  id: string;
  name: string;
  slug: string;
  status: "active" | "suspended";
  suspended_reason: string;
  owner_email: string;
  plan_code: string;
  plan_name: string;
  sub_status: string;
  current_period_end: string;
  ai_tokens_used: number;
  quota_overrides: Record<string, number>;
  quotas: {
    max_accounts: number;
    max_running_tasks: number;
    max_members: number;
    max_proxy_subs: number;
    max_proxy_nodes: number;
    monthly_ai_tokens: number;
  };
  usage: {
    accounts: number;
    members: number;
    running_tasks: number;
    proxy_subs: number;
    proxy_nodes: number;
  };
  active_support_grant: {
    id: string;
    mode: "readonly" | "assist" | string;
    reason: string;
    granted_by_email: string;
    expires_at: string;
  } | null;
  created_at: string;
}

export interface AdminPlanItem {
  code: string;
  name: string;
  price_cents: number;
  price_usdt?: number;
  max_accounts: number;
  max_running_tasks: number;
  max_members: number;
  monthly_ai_tokens: number;
  max_upload_mb: number;
  max_proxy_subs: number;
  max_proxy_nodes: number;
}

export interface AdminInviteItem {
  id: string;
  code: string;
  plan_code: string;
  grant_days: number;
  max_uses: number;
  used_count: number;
  revoked: boolean;
  expired: boolean;
  expires_at: string | null;
  note: string;
  created_at: string;
}

export interface AdminAuditItem {
  id: string;
  actor_email: string;
  action: string;
  target_type: string;
  target_id: string;
  target_label: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface ProxySubNode {
  node_key: string;
  route_id?: string;
  is_active?: boolean;
  name: string;
  protocol: string;
  server: string;
  port: number;
  masked_endpoint?: string;
  is_system?: boolean;
  assigned_port: number;
  ok: boolean;
  latency_ms: number;
  handshake_ms?: number;
  bound_accounts: number;
  last_error?: string;
}

export interface ProxyTestProgress {
  proxy_id: string;
  proxy_name?: string;
  scope: "subscription" | "node" | "all";
  stage: "preparing" | "testing" | "done" | "error";
  done: number;
  total: number;
  ok_count: number;
  failed_count: number;
  avg_latency_ms: number;
  current_node?: string;
  last_node_key?: string;
  last_ok?: boolean;
  last_latency_ms?: number;
  last_handshake_ms?: number;
  last_error?: string;
  finished?: boolean;
}

export interface ProxyNodeItem {
  id: string;
  name: string;
  short_name: string;
  proxy_type: string;
  endpoint: string;
  is_system?: boolean;
  nodes_total: number;
  nodes_online: number;
  latency_ms: number;
  handshake_ms?: number;
  status_cls: "ok" | "warn" | "err" | "off";
  status_label: string;
  last_test_result?: string;
  bound_accounts: number;
  sub_nodes?: ProxySubNode[];
}

export interface AdminSystemProxyItem {
  id: string;
  tenant_id: string;
  tenant_name: string;
  name: string;
  short_name: string;
  proxy_type: string;
  endpoint: string;
  username: string;
  has_password: boolean;
  is_system: boolean;
  allowed_plans?: string[];
  enabled: boolean;
  is_valid: boolean;
  nodes_total: number;
  nodes_online: number;
  latency_ms: number;
  handshake_ms?: number;
  last_test_result: string;
  bound_accounts: number;
  sub_nodes: ProxySubNode[];
  created_at: string;
}

export interface ApiProfileItem {
  id: string;
  is_system: boolean;
  name: string;
  api_id: number;
  api_hash: string;
  device_model: string;
  system_version: string;
  app_version: string;
  lang_code: string;
  system_lang_code: string;
  lang_pack: string;
  env_summary: string;
  note: string;
  is_default: boolean;
  sort_order: number;
}

export interface RiskTemplateItem {
  id: string;
  is_system: boolean;
  key: string;
  name: string;
  dm_hour: number;
  dm_day: number;
  dm_interval_seconds: number;
  join_day: number;
  gmsg_hour: number;
  gmsg_day: number;
  cross_group_interval_seconds: number;
  passive_reply_unlimited: boolean;
  note: string;
  color: string;
  sort_order: number;
}

export interface ProxySummary {
  status: "running" | "degraded" | "stopped" | "error";
  raw_status: string;
  engine: string;
  gateway_mode?: string;
  gateway_port?: number;
  active_routes?: number;
  tenant_active_routes?: number;
  max_proxy_subs?: number;
  max_proxy_nodes?: number;
  gateway_node: string;
  pid: number;
  error_message: string;
  last_checked_at: string;
  proxy_count: number;
  manual_count: number;
  sub_count: number;
  nodes_total: number;
  nodes_online: number;
  nodes_healthy: number;
  nodes_slow: number;
  nodes_offline: number;
  avg_latency_ms: number;
  bound_accounts: number;
  items: ProxyNodeItem[];
}

export interface TaskItem {
  id: string;
  kind: string;
  name: string;
  status: string;
  group_name: string;
  continuous: boolean;
  config: Record<string, unknown>;
  metrics: Record<string, unknown>;
  attachment_file_ids: string[];
  updated_at: string;
}

export interface TaskRunRecordItem {
  id: string;
  task_id: string;
  record_type: string;
  status: string;
  account_id: string | null;
  account_handle: string;
  target_ref: string;
  target_name: string;
  keyword_or_action: string;
  content: string;
  error_message: string;
  meta: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface TaskGroupResultItem {
  target_ref: string;
  target_name: string;
  attempts: number;
  success: number;
  confirmed: number;
  failed: number;
  skipped: number;
  last_error: string;
  last_message_id?: string | number | null;
  last_message_url?: string;
  last_at: string;
}

export interface TaskDetailResponse extends TaskItem {
  records_total: number;
  records_by_status: Record<string, number>;
  group_results: TaskGroupResultItem[];
}

export interface OverviewResponse {
  kpis: {
    online_accounts: number;
    total_accounts: number;
    real_accounts?: number;
    demo_accounts?: number;
    risk_accounts: number;
    running_tasks: number;
    total_tasks: number;
    unread_messages: number;
    today_leads: number;
    monitor_hits: number;
    engage_hits: number;
  };
  proxy_summary: ProxySummary;
  risk_alert: { account_id: string; handle: string; reason: string } | null;
  fixed_reply_all: boolean;
  fixed_reply_text?: string;
  recent_tasks: TaskItem[];
}

export interface ConvMessage {
  id: string;
  direction: "in" | "out";
  sender_type: string;
  content: string;
  attachment_file_id?: string | null;
  meta?: Record<string, any>;
  created_at: string;
}

export interface ConversationItem {
  id: string;
  peer_name: string;
  peer_handle: string;
  initials: string;
  account_handle: string;
  source_group: string;
  stage: string;
  mode: "ai" | "human";
  unread_count: number;
  tags: string[];
  meta?: Record<string, any>;
  updated_at: string;
  messages: ConvMessage[];
}

export interface CrmHitRecord {
  task_id?: number | string;
  account_id?: number | string;
  group_link?: string;
  keyword?: string;
  message?: string;
  text?: string;
  time?: string;
  msg_id?: string;
}

export interface CrmGroupSeen {
  group_link?: string;
  group_name?: string;
  count?: number;
  last_at?: string;
}

export interface CrmItem {
  id: string;
  name: string;
  handle: string;
  telegram_user_id?: string;
  phone?: string;
  language_code?: string;
  bio?: string;
  kind: "contact" | "customer";
  stage: string;
  source: string;
  account_handle: string;
  tags?: string[];
  hit_count?: number;
  hit_records?: CrmHitRecord[];
  groups_seen?: CrmGroupSeen[];
  can_message?: boolean | null;
  can_message_reason?: string;
  can_invite?: boolean | null;
  can_invite_reason?: string;
  is_premium?: boolean;
  last_seen_at?: string;
  notes?: string;
  created_at?: string;
  updated_at?: string;
}

export interface CrmListResponse {
  total: number;
  customers_total: number;
  contacts_total: number;
  stats?: {
    status_counts: Record<string, number>;
    can_message_blocked: number;
    can_invite_blocked: number;
  };
  items: CrmItem[];
}

export interface AccountProxyDetail {
  source_name: string;
  node_name: string;
  protocol: string;
  remote_endpoint: string;
  local_endpoint: string;
  route_id?: string;
  is_active?: boolean;
  assigned_port: number;
  latency_ms: number;
  ok: boolean;
  is_subscription: boolean;
  is_system?: boolean;
}

export interface AccountItem {
  id: string;
  phone: string;
  display_name: string;
  handle: string;
  group_name: string;
  proxy_id: string | null;
  proxy_node_key?: string;
  proxy_label: string;
  proxy_detail?: AccountProxyDetail | null;
  joined_group_count: number;
  message_notifications_enabled?: boolean;
  has_persona?: boolean;
  api_id?: number;
  api_hash?: string;
  api_profile_name?: string;
  status: string;
  live_connected?: boolean;
  risk_code: string;
  risk_reason: string;
  session_source: string;
  has_encrypted_session: boolean;
}

export interface AccountJoinedGroupItem {
  id: string;
  tg_chat_id: string;
  title: string;
  link: string;
  member_count: number;
  permission: string;
  synced_at: string;
}

export interface LoginDeviceItem {
  hash: string;
  current: boolean;
  official_app: boolean;
  device_model: string;
  platform: string;
  system_version: string;
  app_name: string;
  app_version: string;
  ip: string;
  country: string;
  region: string;
  date_created: string;
  date_active: string;
}

export interface AccountGroupItem {
  id: string;
  name: string;
  description: string;
  risk_policy: string;
  default_proxy_id: string | null;
  default_proxy_name?: string;
  account_count: number;
  online_count?: number;
  created_at?: string;
}

export interface BatchOpResultItem {
  account_id: string;
  phone: string;
  ok: boolean;
  message: string;
  terminated?: number;
}

export interface GroupPolicyItem {
  id: string;
  rule_key: string;
  action: "warn" | "exclude" | "cooldown" | "fallback" | string;
  params: Record<string, number | string>;
  note: string;
  expires_at: string | null;
  origin: string;
  enabled: boolean;
  created_at?: string;
}

export interface GroupTagItem {
  id: string;
  name: string;
  color: string;
  sort_order: number;
  is_system: boolean;
  note?: string;
  count: number;
}

export interface GroupResourceItem {
  id: string;
  title: string;
  link: string;
  kind?: string;
  language?: string;
  member_count: number;
  permission: string;
  list_type: string;
  note?: string;
  tags: string[];
  manual_policies?: GroupPolicyItem[];
  active_policy_count?: number;
  ai_profile?: Record<string, unknown>;
  created_at?: string;
  source?: "system" | "tenant";
  is_system?: boolean;
  in_my_library?: boolean;
}

export interface SystemGroupCatalogMeta {
  enabled: boolean;
  available_for_plan: boolean;
  plan_code: string;
  allowed_plans: string[];
  free_limit: number;
  truncated_by_plan: boolean;
  total_in_catalog: number;
}

export interface GroupsListResponse {
  total: number;
  all_total: number;
  groups_count?: number;
  channels_count?: number;
  system_total?: number;
  tenant_total?: number;
  untagged_count: number;
  with_policies_count: number;
  tag_counts: GroupTagItem[];
  system_catalog?: SystemGroupCatalogMeta;
  items: GroupResourceItem[];
}

export interface AdminSystemGroupsResponse {
  enabled: boolean;
  config: {
    enabled: boolean;
    allowed_plans: string[];
    free_limit: number;
  };
  plans: Array<{ code: string; name: string }>;
  total: number;
  all_total: number;
  groups_count?: number;
  channels_count?: number;
  untagged_count: number;
  with_policies_count: number;
  tag_counts: GroupTagItem[];
  items: GroupResourceItem[];
}

export interface KnowledgeBaseItem {
  id: string;
  name: string;
  items_count: number;
  char_count?: number;
  content_text?: string;
  is_default: boolean;
  model_label: string;
  updated_at: string;
}

export interface EventLogItem {
  id: string;
  level: string;
  event_type: string;
  message: string;
  created_at: string;
}

export interface AiConfigResponse {
  config: {
    source: "system" | "custom";
    provider: string;
    base_url: string;
    model: string;
    system_prompt: string;
    has_api_key: boolean;
    api_key_masked: string;
    system_ai?: {
      enabled: boolean;
      configured: boolean;
      available_for_plan: boolean;
      display_name: string;
      allowed_plans: string[];
      plan_code: string;
      unavailable_reason: string;
    };
    quota?: {
      monthly_ai_tokens: number;
      ai_tokens_used: number;
      remaining_tokens: number;
      usage_month: string;
      billed_to_quota: boolean;
    };
  };
  providers: Record<string, { base_url: string; model: string }>;
}

export interface AdminSystemAiConfigResponse {
  config: {
    enabled: boolean;
    configured: boolean;
    display_name: string;
    provider: string;
    base_url: string;
    model: string;
    allowed_plans: string[];
    has_api_key: boolean;
    api_key_masked: string;
  };
  providers: Record<string, { base_url: string; model: string }>;
  plans?: Array<{ code: string; name: string; monthly_ai_tokens: number }>;
  stats?: {
    usage_month: string;
    total_month_tokens: number;
    active_billed_tenants: number;
  };
}

export interface UploadedFileItem {
  id: string;
  category: string;
  original_name: string;
  content_type: string;
  size_bytes: number;
  is_encrypted: boolean;
  url: string | null;
  created_at: string;
}

const TOKEN_KEY = "starcore.saas.tokens";
const ADMIN_RETURN_KEY = "starcore.saas.admin_return_tokens";

export function enterSupportSessionTokens(supportAccessToken: string): void {
  const cur = loadStoredTokens();
  if (cur && !localStorage.getItem(ADMIN_RETURN_KEY)) {
    localStorage.setItem(ADMIN_RETURN_KEY, JSON.stringify(cur));
  }
  localStorage.setItem(TOKEN_KEY, JSON.stringify({ access: supportAccessToken, refresh: "" }));
}

export function hasSupportReturnTokens(): boolean {
  return Boolean(localStorage.getItem(ADMIN_RETURN_KEY));
}

export function restoreAdminReturnTokens(): boolean {
  try {
    const raw = localStorage.getItem(ADMIN_RETURN_KEY);
    if (!raw) return false;
    const parsed = JSON.parse(raw);
    if (parsed?.access) {
      localStorage.setItem(TOKEN_KEY, JSON.stringify(parsed));
      localStorage.removeItem(ADMIN_RETURN_KEY);
      return true;
    }
  } catch {
    // ignore
  }
  localStorage.removeItem(ADMIN_RETURN_KEY);
  return false;
}

export function loadStoredTokens(): { access: string; refresh: string } | null {
  try {
    const raw = localStorage.getItem(TOKEN_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed?.access) return parsed;
  } catch {
    return null;
  }
  return null;
}

export function saveStoredTokens(access: string, refresh: string): void {
  localStorage.setItem(TOKEN_KEY, JSON.stringify({ access, refresh }));
}

export function clearStoredTokens(): void {
  localStorage.removeItem(TOKEN_KEY);
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  retryAuth = true,
): Promise<T> {
  const tokens = loadStoredTokens();
  const headers = new Headers(options.headers || {});
  if (tokens?.access && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${tokens.access}`);
  }
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(path, { ...options, headers });
  if (res.status === 401 && retryAuth && tokens?.refresh && !path.includes("/auth/")) {
    const refRes = await fetch("/api/saas/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: tokens.refresh }),
    });
    if (refRes.ok) {
      const next = (await refRes.json()) as AuthSession;
      saveStoredTokens(next.access_token, next.refresh_token);
      return apiRequest<T>(path, options, false);
    }
    clearStoredTokens();
  }

  if (!res.ok) {
    let detail = `请求失败 (${res.status})`;
    try {
      const err = await res.json();
      if (err?.detail) detail = typeof err.detail === "string" ? err.detail : JSON.stringify(err.detail);
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export async function uploadGeneralFiles(category: string, files: FileList | File[]): Promise<UploadedFileItem[]> {
  const fd = new FormData();
  fd.append("category", category);
  Array.from(files).forEach((f) => fd.append("files", f));
  const res = await apiRequest<{ items: UploadedFileItem[] }>("/api/saas/uploads/files", {
    method: "POST",
    body: fd,
  });
  return res.items;
}

export async function uploadSessionFiles(
  files: FileList | File[],
  groupName: string,
  proxyId: string,
  apiProfileId?: string,
): Promise<{ imported: number }> {
  const fd = new FormData();
  fd.append("group_name", groupName);
  if (proxyId) fd.append("proxy_id", proxyId);
  if (apiProfileId) fd.append("api_profile_id", apiProfileId);
  Array.from(files).forEach((f) => fd.append("files", f));
  return apiRequest<{ imported: number }>("/api/saas/uploads/sessions", {
    method: "POST",
    body: fd,
  });
}

export async function uploadTargetListFile(
  targetKind: "groups" | "contacts",
  file: File,
): Promise<{ imported: number; filename: string }> {
  const fd = new FormData();
  fd.append("target_kind", targetKind);
  fd.append("file", file);
  return apiRequest<{ imported: number; filename: string }>("/api/saas/uploads/import-list", {
    method: "POST",
    body: fd,
  });
}

export async function uploadKnowledgeFile(file: File, name = ""): Promise<{ id: string; name: string; items_count: number }> {
  const fd = new FormData();
  if (name) fd.append("name", name);
  fd.append("file", file);
  return apiRequest<{ id: string; name: string; items_count: number }>("/api/saas/uploads/knowledge", {
    method: "POST",
    body: fd,
  });
}

export function openTenantSocket(onEvent: (evt: { type: string; payload?: unknown }) => void): () => void {
  const tokens = loadStoredTokens();
  if (!tokens?.access) return () => { };
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${window.location.host}/ws/tenant?token=${encodeURIComponent(tokens.access)}`);
  const timer = window.setInterval(() => {
    if (ws.readyState === WebSocket.OPEN) ws.send("ping");
  }, 25000);
  ws.onmessage = (ev) => {
    if (ev.data === "pong") return;
    try {
      const parsed = JSON.parse(ev.data);
      if (parsed?.type === "connected") return;
      onEvent(parsed);
    } catch {
      // ignore
    }
  };
  return () => {
    window.clearInterval(timer);
    ws.close();
  };
}

export function formatShortTime(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
