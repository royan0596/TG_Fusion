/// <reference types="@cloudflare/workers-types" />

export interface Env {
  DB: D1Database;
  APP_NAME?: string;
  ADMIN_USER?: string;
  ADMIN_PASS?: string;
  LICENSE_SIGNING_KEY?: string;
  AI_PROVIDER?: string;
  AI_MODEL_NAME?: string;
  AI_BASE_URL?: string;
  AI_GATEWAY_URL?: string;
  AI_GATEWAY_TOKEN?: string;
  AI_ENABLED?: string;
  OPENAI_API_KEY?: string;
  DEEPSEEK_API_KEY?: string;
  OPENROUTER_API_KEY?: string;
  KIMI_API_KEY?: string;
  QWEN_API_KEY?: string;
  DOUBAO_API_KEY?: string;
  ZHIPU_API_KEY?: string;
  GEMINI_API_KEY?: string;
}

type Plan = "free" | "pro" | "team";

type LicenseRow = {
  license_key: string;
  plan: Plan;
  billing_period: string;
  status: string;
  device_limit: number;
  expires_at: number;
  quota_override_json: string;
  note: string;
  created_at: number;
  updated_at: number;
};

type DeviceRow = {
  id: number;
  license_key: string;
  device_id: string;
  app_version: string;
  os: string;
  first_activated_at: number;
  last_seen_at: number;
  status: string;
};

type QuotaMap = Record<string, number | boolean>;

type AiConfig = {
  enabled: boolean;
  provider: string;
  model: string;
  baseUrl: string;
  gatewayUrl: string;
};

const ADMIN_QUOTA_FIELDS: Array<{ key: string; label: string; group: string; type?: "boolean" }> = [
  { key: "max_running_tasks", label: "同时运行任务", group: "core" },
  { key: "max_tasks", label: "任务总数", group: "core" },
  { key: "max_accounts", label: "Telegram 账号", group: "core" },
  { key: "max_account_groups", label: "账号分组", group: "core" },
  { key: "max_customers", label: "客户库容量", group: "core" },
  { key: "max_contacts", label: "联系人库容量", group: "core" },
  { key: "max_tg_resources", label: "群/频道资源库", group: "core" },
  { key: "max_ai_requests_monthly", label: "每月内置 AI 请求", group: "core" },
  { key: "allow_export", label: "允许导出", group: "core", type: "boolean" },
  { key: "allow_group_monitor", label: "允许创建和运行", group: "monitor", type: "boolean" },
  { key: "max_groups_per_task", label: "每任务目标群", group: "monitor" },
  { key: "max_keywords_per_task", label: "每任务关键词", group: "monitor" },
  { key: "max_daily_hits", label: "每日获客命中", group: "monitor" },
  { key: "allow_active_user_collect", label: "允许创建和运行", group: "collect", type: "boolean" },
  { key: "allow_asset_group_message", label: "允许创建和运行", group: "group_message", type: "boolean" },
  { key: "allow_bulk_invite", label: "允许创建和运行", group: "bulk_invite", type: "boolean" },
  { key: "max_bulk_invite_per_account", label: "每账号邀请数", group: "bulk_invite" },
  { key: "max_bulk_invite_contacts_import", label: "导入联系人上限", group: "bulk_invite" },
  { key: "allow_bulk_join_groups", label: "允许创建和运行", group: "bulk_join", type: "boolean" },
  { key: "max_bulk_join_groups_per_task", label: "每任务目标群", group: "bulk_join" },
  { key: "max_bulk_join_accounts_per_group", label: "每群加入账号", group: "bulk_join" },
  { key: "max_bulk_join_concurrent_accounts", label: "同时执行账号", group: "bulk_join" },
  { key: "max_daily_bulk_join_attempts", label: "每日加群尝试", group: "bulk_join" },
  { key: "allow_group_engagement", label: "允许创建和运行", group: "engagement", type: "boolean" },
  { key: "max_group_engagement_targets_per_task", label: "每任务监听群", group: "engagement" },
  { key: "max_group_engagement_targets_total", label: "监听群总量", group: "engagement" },
  { key: "max_daily_group_engagement_sends", label: "每日互动发送", group: "engagement" },
  { key: "allow_group_engagement_auto_send", label: "允许自动发送", group: "engagement", type: "boolean" },
  { key: "allow_group_engagement_proactive", label: "允许主动互动", group: "engagement", type: "boolean" },
  { key: "allow_account_nurture", label: "允许创建和运行", group: "nurture", type: "boolean" },
];

const CORS_HEADERS: Record<string, string> = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Authorization",
  "Access-Control-Max-Age": "86400",
};

const LICENSE_RE = /^(PRO|TEAM)-[A-Z0-9]{4,8}-[A-Z0-9]{4,8}$/;
const DEVICE_RE = /^[A-Za-z0-9-]{8,128}$/;

const DEFAULT_QUOTAS: Record<Plan, QuotaMap> = {
  free: {
    max_running_tasks: 1,
    max_tasks: 3,
    max_accounts: 10,
    max_account_groups: 0,
    max_groups_per_task: 50,
    max_keywords_per_task: 10,
    max_customers: 200,
    max_contacts: 1000,
    max_tg_resources: 100,
    max_daily_hits: 50,
    max_daily_dm_sends: 0,
    max_daily_forward_records: 0,
    max_daily_group_message_groups: 0,
    max_daily_collected_contacts: 0,
    allow_group_monitor: true,
    allow_active_user_collect: true,
    allow_asset_group_message: true,
    allow_bulk_invite: true,
    max_bulk_invite_per_account: 5,
    max_bulk_invite_contacts_import: 1000,
    allow_bulk_join_groups: true,
    max_bulk_join_groups_per_task: 10,
    max_bulk_join_accounts_per_group: 1,
    max_bulk_join_concurrent_accounts: 1,
    max_daily_bulk_join_attempts: 20,
    max_group_engagement_targets_per_task: 2,
    max_group_engagement_targets_total: 2,
    max_daily_group_engagement_sends: 10,
    allow_group_engagement: true,
    allow_group_engagement_auto_send: false,
    allow_group_engagement_proactive: false,
    allow_account_nurture: true,
    max_ai_requests_monthly: 500,
    log_retention_count: 0,
    log_retention_days: 0,
    allow_export: true,
  },
  pro: {
    max_running_tasks: 10,
    max_tasks: 100,
    max_accounts: 0,
    max_account_groups: 0,
    max_groups_per_task: 1000,
    max_keywords_per_task: 0,
    max_customers: 50000,
    max_contacts: 100000,
    max_tg_resources: 50000,
    max_daily_hits: 5000,
    max_daily_dm_sends: 0,
    max_daily_forward_records: 0,
    max_daily_group_message_groups: 0,
    max_daily_collected_contacts: 0,
    allow_group_monitor: true,
    allow_active_user_collect: true,
    allow_asset_group_message: true,
    allow_bulk_invite: true,
    max_bulk_invite_per_account: 0,
    max_bulk_invite_contacts_import: 10000,
    allow_bulk_join_groups: true,
    max_bulk_join_groups_per_task: 500,
    max_bulk_join_accounts_per_group: 10,
    max_bulk_join_concurrent_accounts: 10,
    max_daily_bulk_join_attempts: 1000,
    max_group_engagement_targets_per_task: 50,
    max_group_engagement_targets_total: 100,
    max_daily_group_engagement_sends: 200,
    allow_group_engagement: true,
    allow_group_engagement_auto_send: true,
    allow_group_engagement_proactive: true,
    allow_account_nurture: true,
    max_ai_requests_monthly: 5000,
    log_retention_count: 0,
    log_retention_days: 0,
    allow_export: true,
  },
  team: {
    max_running_tasks: 0,
    max_tasks: 0,
    max_accounts: 0,
    max_account_groups: 0,
    max_groups_per_task: 0,
    max_keywords_per_task: 0,
    max_customers: 0,
    max_contacts: 0,
    max_tg_resources: 0,
    max_daily_hits: 0,
    max_daily_dm_sends: 0,
    max_daily_forward_records: 0,
    max_daily_group_message_groups: 0,
    max_daily_collected_contacts: 0,
    allow_group_monitor: true,
    allow_active_user_collect: true,
    allow_asset_group_message: true,
    allow_bulk_invite: true,
    max_bulk_invite_per_account: 0,
    max_bulk_invite_contacts_import: 0,
    allow_bulk_join_groups: true,
    max_bulk_join_groups_per_task: 0,
    max_bulk_join_accounts_per_group: 0,
    max_bulk_join_concurrent_accounts: 30,
    max_daily_bulk_join_attempts: 5000,
    max_group_engagement_targets_per_task: 300,
    max_group_engagement_targets_total: 1000,
    max_daily_group_engagement_sends: 2000,
    allow_group_engagement: true,
    allow_group_engagement_auto_send: true,
    allow_group_engagement_proactive: true,
    allow_account_nurture: true,
    max_ai_requests_monthly: 30000,
    log_retention_count: 0,
    log_retention_days: 0,
    allow_export: true,
  },
};

function unixNow(): number {
  return Math.floor(Date.now() / 1000);
}

function todayUtc(): string {
  return new Date().toISOString().slice(0, 10);
}

function currentMonthUtc(): string {
  return new Date().toISOString().slice(0, 7);
}

function nextMonthStartUtcIso(): string {
  const now = new Date();
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 1, 0, 0, 0)).toISOString();
}

function clampStr(value: unknown, max: number, fallback = ""): string {
  if (typeof value !== "string") return fallback;
  const trimmed = value.trim();
  if (!trimmed) return fallback;
  return trimmed.length > max ? trimmed.slice(0, max) : trimmed;
}

function normalizeLicenseKey(value: unknown): string {
  return clampStr(value, 64).toUpperCase();
}

function normalizePlan(value: unknown): Plan {
  const plan = clampStr(value, 16).toLowerCase();
  if (plan === "pro" || plan === "team") return plan;
  return "free";
}

function normalizeBillingPeriod(value: unknown): string {
  const period = clampStr(value, 32).toLowerCase();
  if (["monthly", "quarterly", "yearly", "manual"].includes(period)) return period;
  return "manual";
}

function normalizeProvider(value: unknown): string {
  const provider = clampStr(value, 32).toLowerCase();
  if (["openai", "deepseek", "openrouter", "kimi", "qwen", "doubao", "zhipu", "grok", "gemini", "custom"].includes(provider)) return provider;
  return "openai";
}

function defaultModelForProvider(provider: string): string {
  const models: Record<string, string> = {
    openai: "gpt-4.1-mini",
    deepseek: "deepseek-chat",
    openrouter: "openai/gpt-4.1-mini",
    kimi: "moonshot-v1-8k",
    qwen: "qwen-plus",
    doubao: "doubao-1-5-lite-32k-250115",
    zhipu: "glm-4-flash",
    grok: "grok-4",
    gemini: "gemini-1.5-flash",
  };
  return models[provider] || models.openai;
}

function defaultBaseUrlForProvider(provider: string): string {
  const urls: Record<string, string> = {
    openai: "https://api.openai.com/v1",
    deepseek: "https://api.deepseek.com/v1",
    openrouter: "https://openrouter.ai/api/v1",
    kimi: "https://api.moonshot.cn/v1",
    qwen: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    doubao: "https://ark.cn-beijing.volces.com/api/v3",
    zhipu: "https://open.bigmodel.cn/api/paas/v4",
    grok: "https://api.x.ai/v1",
  };
  return urls[provider] || urls.openai;
}

function jsonResponse(data: unknown, init: ResponseInit = {}): Response {
  return new Response(JSON.stringify(data), {
    ...init,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      ...CORS_HEADERS,
      ...(init.headers ?? {}),
    },
  });
}

function htmlResponse(html: string): Response {
  return new Response(html, {
    status: 200,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
}

function noContent(): Response {
  return new Response(null, { status: 204, headers: CORS_HEADERS });
}

function badRequest(message: string): Response {
  return jsonResponse({ ok: false, message }, { status: 400 });
}

function unauthorized(): Response {
  return new Response("Unauthorized", {
    status: 401,
    headers: {
      "WWW-Authenticate": 'Basic realm="telegram-ai-license"',
      "Cache-Control": "no-store",
    },
  });
}

function timingSafeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let mismatch = 0;
  for (let i = 0; i < a.length; i++) mismatch |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return mismatch === 0;
}

function checkBasicAuth(request: Request, env: Env): boolean {
  const expectedUser = env.ADMIN_USER;
  const expectedPass = env.ADMIN_PASS;
  if (!expectedUser || !expectedPass) return false;
  const header = request.headers.get("Authorization");
  if (!header || !header.startsWith("Basic ")) return false;
  let decoded = "";
  try {
    decoded = atob(header.slice(6).trim());
  } catch {
    return false;
  }
  const index = decoded.indexOf(":");
  if (index < 0) return false;
  const user = decoded.slice(0, index);
  const pass = decoded.slice(index + 1);
  return timingSafeEqual(user, expectedUser) && timingSafeEqual(pass, expectedPass);
}

async function sha256Hex(input: string): Promise<string> {
  const data = new TextEncoder().encode(input);
  const hash = await crypto.subtle.digest("SHA-256", data);
  const bytes = new Uint8Array(hash);
  return Array.from(bytes).map((item) => item.toString(16).padStart(2, "0")).join("");
}

async function signPayload(env: Env, payload: Record<string, unknown>): Promise<string> {
  const secret = env.LICENSE_SIGNING_KEY || "";
  const body = JSON.stringify(payload);
  return await sha256Hex(`${secret}:${body}`);
}

function parseQuotaJson(text: string, fallback: QuotaMap): QuotaMap {
  if (!text) return { ...fallback };
  try {
    const parsed = JSON.parse(text);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return { ...fallback };
    return { ...fallback, ...parsed };
  } catch {
    return { ...fallback };
  }
}

function normalizeQuotaInput(value: unknown, fallback: QuotaMap): QuotaMap {
  const source = value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
  const quota: QuotaMap = { ...fallback };
  for (const field of ADMIN_QUOTA_FIELDS) {
    if (field.type === "boolean") {
      quota[field.key] = Boolean(source[field.key]);
    } else {
      const nextValue = Number(source[field.key]);
      quota[field.key] = Number.isFinite(nextValue) ? Math.max(0, Math.floor(nextValue)) : Number(fallback[field.key] || 0);
    }
  }
  return quota;
}

async function ensureDefaultPlanQuotas(env: Env): Promise<void> {
  const current = unixNow();
  for (const [plan, quota] of Object.entries(DEFAULT_QUOTAS)) {
    await env.DB.prepare(
      `INSERT INTO plan_quotas(plan, quota_json, updated_at) VALUES (?1, ?2, ?3)
       ON CONFLICT(plan) DO NOTHING`,
    )
      .bind(plan, JSON.stringify(quota), current)
      .run();
  }
}

async function getPlanQuota(env: Env, plan: Plan): Promise<QuotaMap> {
  const row = await env.DB.prepare(`SELECT quota_json FROM plan_quotas WHERE plan = ?1`).bind(plan).first<{ quota_json: string }>();
  return parseQuotaJson(row?.quota_json || "", DEFAULT_QUOTAS[plan]);
}

async function getAllPlanQuotas(env: Env): Promise<Record<Plan, QuotaMap>> {
  const [free, pro, team] = await Promise.all([
    getPlanQuota(env, "free"),
    getPlanQuota(env, "pro"),
    getPlanQuota(env, "team"),
  ]);
  return { free, pro, team };
}

async function getConfigValue(env: Env, key: string): Promise<string> {
  try {
    const row = await env.DB.prepare(`SELECT value FROM ai_gateway_config WHERE key = ?1`).bind(key).first<{ value: string }>();
    return String(row?.value || "").trim();
  } catch {
    return "";
  }
}

function normalizeAiConfigInput(payload: Record<string, unknown>): AiConfig {
  const provider = normalizeProvider(payload.ai_provider || payload.provider);
  const enabledValue = String(payload.ai_enabled ?? payload.enabled ?? "true").trim().toLowerCase();
  return {
    enabled: !["0", "false", "off", "no"].includes(enabledValue),
    provider,
    model: clampStr(payload.ai_model_name || payload.model, 128, defaultModelForProvider(provider)),
    baseUrl: clampStr(payload.ai_base_url || payload.base_url, 300, defaultBaseUrlForProvider(provider)),
    gatewayUrl: clampStr(payload.ai_gateway_url || payload.gateway_url, 500),
  };
}

async function getAiConfig(env: Env): Promise<AiConfig> {
  const provider = normalizeProvider((await getConfigValue(env, "ai_provider")) || env.AI_PROVIDER || "openai");
  const model = clampStr((await getConfigValue(env, "ai_model_name")) || env.AI_MODEL_NAME || defaultModelForProvider(provider), 128, defaultModelForProvider(provider));
  const baseUrl = clampStr((await getConfigValue(env, "ai_base_url")) || env.AI_BASE_URL || defaultBaseUrlForProvider(provider), 300, defaultBaseUrlForProvider(provider));
  const gatewayUrl = clampStr((await getConfigValue(env, "ai_gateway_url")) || env.AI_GATEWAY_URL || "", 500);
  const enabledValue = ((await getConfigValue(env, "ai_enabled")) || env.AI_ENABLED || "true").toLowerCase();
  return { enabled: !["0", "false", "off", "no"].includes(enabledValue), provider, model, baseUrl, gatewayUrl };
}

function getProviderApiKey(env: Env, provider: string): string {
  const keys: Record<string, string | undefined> = {
    openai: env.OPENAI_API_KEY,
    deepseek: env.DEEPSEEK_API_KEY,
    openrouter: env.OPENROUTER_API_KEY,
    kimi: env.KIMI_API_KEY,
    qwen: env.QWEN_API_KEY,
    doubao: env.DOUBAO_API_KEY,
    zhipu: env.ZHIPU_API_KEY,
    gemini: env.GEMINI_API_KEY,
    custom: env.OPENAI_API_KEY,
  };
  return String(keys[provider] || "").trim();
}

function sanitizeAiTestError(error: unknown, env: Env): string {
  let message = error instanceof Error ? error.message : "AI 请求失败";
  const secrets = [
    env.AI_GATEWAY_TOKEN,
    env.OPENAI_API_KEY,
    env.DEEPSEEK_API_KEY,
    env.OPENROUTER_API_KEY,
    env.KIMI_API_KEY,
    env.QWEN_API_KEY,
    env.DOUBAO_API_KEY,
    env.ZHIPU_API_KEY,
    env.GEMINI_API_KEY,
  ].map((value) => String(value || "").trim()).filter(Boolean);
  for (const secret of secrets) {
    message = message.split(secret).join("[REDACTED]");
    message = message.split(encodeURIComponent(secret)).join("[REDACTED]");
  }
  message = message
    .replace(/\bBearer\s+[^\s,;"']+/gi, "Bearer [REDACTED]")
    .replace(/([?&](?:key|api[_-]?key|token|access[_-]?token)=)[^&\s]+/gi, "$1[REDACTED]")
    .replace(/((?:authorization|api[_-]?key|token)\s*[:=]\s*)[^\s,;}]+/gi, "$1[REDACTED]");
  return clampStr(message, 300, "AI 请求失败");
}

function normalizeGatewayChatEndpoint(rawUrl: string, provider: string): string {
  const value = String(rawUrl || "").trim().replace(/\/+$/, "");
  if (!value) return "";
  if (value.endsWith("/compat/chat/completions")) {
    return `${value.slice(0, -"/compat/chat/completions".length)}/${provider}/chat/completions`;
  }
  if (value.endsWith("/compat")) {
    return `${value.slice(0, -"/compat".length)}/${provider}/chat/completions`;
  }
  if (value.endsWith("/chat/completions")) return value;
  if (value.endsWith(`/${provider}`)) return `${value}/chat/completions`;
  return `${value}/${provider}/chat/completions`;
}

function extractChatCompletionText(data: any): string {
  const choice = data?.choices?.[0] || {};
  const message = choice?.message || {};
  const content = message?.content;
  if (typeof content === "string" && content.trim()) return content.trim();
  if (Array.isArray(content)) {
    const text = content.map((part) => typeof part === "string" ? part : String(part?.text || part?.content || "")).join("").trim();
    if (text) return text;
  }
  const fallbacks = [
    message?.reasoning_content,
    choice?.text,
    data?.output_text,
    data?.response,
  ];
  for (const item of fallbacks) {
    if (typeof item === "string" && item.trim()) return item.trim();
  }
  return "";
}

function aiUsagePayload(plan: Plan, used: number, limit: number): Record<string, unknown> {
  const unlimited = limit <= 0;
  return {
    period: currentMonthUtc(),
    used,
    limit,
    remaining: unlimited ? null : Math.max(0, limit - used),
    unlimited,
    reset_at: nextMonthStartUtcIso(),
    plan,
  };
}

async function fetchAiUsage(env: Env, licenseKey: string, deviceId: string, plan: Plan, quota: QuotaMap): Promise<Record<string, unknown>> {
  const limit = Number(quota.max_ai_requests_monthly || 0);
  const period = currentMonthUtc();
  const row = await env.DB.prepare(
    `SELECT used_count, limit_count FROM ai_usage_monthly WHERE license_key = ?1 AND device_id = ?2 AND period = ?3`,
  ).bind(licenseKey, deviceId, period).first<{ used_count: number; limit_count: number }>();
  return aiUsagePayload(plan, Number(row?.used_count || 0), Number(row?.limit_count ?? limit));
}

async function ensureAiUsageRow(env: Env, licenseKey: string, deviceId: string, plan: Plan, limit: number): Promise<number> {
  const period = currentMonthUtc();
  const current = unixNow();
  await env.DB.prepare(
    `INSERT INTO ai_usage_monthly(license_key, device_id, period, plan, used_count, limit_count, updated_at)
     VALUES (?1, ?2, ?3, ?4, 0, ?5, ?6)
     ON CONFLICT(license_key, device_id, period) DO UPDATE SET plan = excluded.plan, limit_count = excluded.limit_count, updated_at = excluded.updated_at`,
  ).bind(licenseKey, deviceId, period, plan, limit, current).run();
  const row = await env.DB.prepare(
    `SELECT used_count FROM ai_usage_monthly WHERE license_key = ?1 AND device_id = ?2 AND period = ?3`,
  ).bind(licenseKey, deviceId, period).first<{ used_count: number }>();
  return Number(row?.used_count || 0);
}

async function incrementAiUsage(env: Env, licenseKey: string, deviceId: string, plan: Plan, limit: number): Promise<Record<string, unknown>> {
  const period = currentMonthUtc();
  const current = unixNow();
  await env.DB.prepare(
    `UPDATE ai_usage_monthly SET used_count = used_count + 1, plan = ?4, limit_count = ?5, updated_at = ?6
     WHERE license_key = ?1 AND device_id = ?2 AND period = ?3`,
  ).bind(licenseKey, deviceId, period, plan, limit, current).run();
  const row = await env.DB.prepare(
    `SELECT used_count FROM ai_usage_monthly WHERE license_key = ?1 AND device_id = ?2 AND period = ?3`,
  ).bind(licenseKey, deviceId, period).first<{ used_count: number }>();
  return aiUsagePayload(plan, Number(row?.used_count || 0), limit);
}

async function writeAiUsageEvent(env: Env, params: { licenseKey: string; deviceId: string; plan: Plan; provider: string; model: string; scenario: string; ok: boolean; error?: string }): Promise<void> {
  await env.DB.prepare(
    `INSERT INTO ai_usage_events(id, license_key, device_id, period, plan, provider, model, scenario, created_at, ok, error)
     VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11)`,
  ).bind(
    crypto.randomUUID(),
    params.licenseKey,
    params.deviceId,
    currentMonthUtc(),
    params.plan,
    params.provider,
    params.model,
    params.scenario,
    unixNow(),
    params.ok ? 1 : 0,
    clampStr(params.error || "", 500),
  ).run();
}

async function getLicense(env: Env, licenseKey: string): Promise<LicenseRow | null> {
  return await env.DB.prepare(`SELECT * FROM licenses WHERE license_key = ?1`).bind(licenseKey).first<LicenseRow>();
}

async function getActiveDeviceCount(env: Env, licenseKey: string): Promise<number> {
  const row = await env.DB.prepare(`SELECT COUNT(*) AS c FROM license_devices WHERE license_key = ?1 AND status = 'active'`).bind(licenseKey).first<{ c: number }>();
  return Number(row?.c || 0);
}

async function getLicenseDevices(env: Env, licenseKey: string): Promise<Array<Record<string, unknown>>> {
  const rows = await env.DB.prepare(
    `SELECT id, license_key, device_id, app_version, os, first_activated_at, last_seen_at, status
     FROM license_devices WHERE license_key = ?1 ORDER BY id ASC`,
  )
    .bind(licenseKey)
    .all<DeviceRow>();
  return (rows.results || []).map((row) => ({
    ...row,
    first_activated_at_iso: new Date(Number(row.first_activated_at) * 1000).toISOString(),
    last_seen_at_iso: new Date(Number(row.last_seen_at) * 1000).toISOString(),
  }));
}

async function buildLicenseState(env: Env, license: LicenseRow, deviceId: string): Promise<Record<string, unknown>> {
  const defaultQuota = await getPlanQuota(env, license.plan);
  const quota = parseQuotaJson(license.quota_override_json, defaultQuota);
  const aiUsage = await fetchAiUsage(env, license.license_key, deviceId, license.plan, quota);
  const payload: Record<string, unknown> = {
    plan: license.plan,
    plan_label: license.plan === "pro" ? "PRO 版" : license.plan === "team" ? "Team 企业版" : "免费版",
    license_key: license.license_key,
    license_status: license.status === "active" && license.expires_at > unixNow() ? "active" : license.expires_at <= unixNow() ? "expired" : license.status,
    billing_period: license.billing_period,
    subscription_status: license.status === "active" && license.expires_at > unixNow() ? "active" : license.expires_at <= unixNow() ? "expired" : license.status,
    device_id: deviceId,
    device_limit: Number(license.device_limit || 1),
    expires_at: new Date(license.expires_at * 1000).toISOString(),
    activated_at: new Date(license.created_at * 1000).toISOString(),
    renewed_at: new Date(license.updated_at * 1000).toISOString(),
    last_checked_at: new Date(unixNow() * 1000).toISOString(),
    quota,
    ai_usage: aiUsage,
    expired: license.expires_at <= unixNow(),
    days_remaining: license.expires_at > unixNow() ? Math.max(0, Math.floor((license.expires_at - unixNow()) / 86400)) : null,
    endpoint: "license.aihop.org",
  };
  const signature = await signPayload(env, payload);
  return { ...payload, signature };
}

async function writeAuditLog(env: Env, adminUser: string, action: string, licenseKey: string, beforeJson: unknown, afterJson: unknown, note = ""): Promise<void> {
  await env.DB.prepare(
    `INSERT INTO license_audit_logs(license_key, admin_user, action, before_json, after_json, note, created_at)
     VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)`,
  )
    .bind(
      licenseKey,
      adminUser,
      action,
      JSON.stringify(beforeJson ?? ""),
      JSON.stringify(afterJson ?? ""),
      note,
      unixNow(),
    )
    .run();
}

async function readJson(request: Request): Promise<any> {
  try {
    return await request.json();
  } catch {
    return null;
  }
}

async function handleActivate(request: Request, env: Env): Promise<Response> {
  if (request.method === "OPTIONS") return noContent();
  if (request.method !== "POST") return badRequest("method_not_allowed");
  const payload = await readJson(request);
  if (!payload) return badRequest("invalid_json");

  const licenseKey = normalizeLicenseKey(payload.license_key);
  const deviceId = clampStr(payload.device_id, 128);
  const appVersion = clampStr(payload.app_version, 32);
  const os = clampStr(payload.os, 32, "windows");

  if (!LICENSE_RE.test(licenseKey)) return badRequest("invalid_license_key");
  if (!DEVICE_RE.test(deviceId)) return badRequest("invalid_device_id");

  await ensureDefaultPlanQuotas(env);
  const license = await getLicense(env, licenseKey);
  if (!license) return jsonResponse({ ok: false, message: "授权码不存在" }, { status: 404 });
  if (license.status === "revoked") return jsonResponse({ ok: false, message: "授权码已作废" }, { status: 403 });
  if (license.expires_at <= unixNow()) return jsonResponse({ ok: false, message: "授权码已过期" }, { status: 403 });

  const device = await env.DB.prepare(
    `SELECT * FROM license_devices WHERE license_key = ?1 AND device_id = ?2`,
  )
    .bind(licenseKey, deviceId)
    .first<DeviceRow>();

  if (!device) {
    const activeCount = await getActiveDeviceCount(env, licenseKey);
    if (activeCount >= Number(license.device_limit || 1)) {
      return jsonResponse({ ok: false, message: "授权码已绑定其他设备，请联系客服解绑后重试" }, { status: 403 });
    }
    await env.DB.prepare(
      `INSERT INTO license_devices(license_key, device_id, app_version, os, first_activated_at, last_seen_at, status)
       VALUES (?1, ?2, ?3, ?4, ?5, ?5, 'active')`,
    )
      .bind(licenseKey, deviceId, appVersion, os, unixNow())
      .run();
  } else {
    await env.DB.prepare(
      `UPDATE license_devices SET app_version = ?3, os = ?4, last_seen_at = ?5, status = 'active'
       WHERE license_key = ?1 AND device_id = ?2`,
    )
      .bind(licenseKey, deviceId, appVersion, os, unixNow())
      .run();
  }

  const state = await buildLicenseState(env, license, deviceId);
  return jsonResponse({ ok: true, state });
}

async function handleRefresh(request: Request, env: Env): Promise<Response> {
  if (request.method === "OPTIONS") return noContent();
  if (request.method !== "POST") return badRequest("method_not_allowed");
  const payload = await readJson(request);
  if (!payload) return badRequest("invalid_json");

  const licenseKey = normalizeLicenseKey(payload.license_key);
  const deviceId = clampStr(payload.device_id, 128);
  const appVersion = clampStr(payload.app_version, 32);
  const os = clampStr(payload.os, 32, "windows");

  if (!LICENSE_RE.test(licenseKey)) return badRequest("invalid_license_key");
  if (!DEVICE_RE.test(deviceId)) return badRequest("invalid_device_id");

  await ensureDefaultPlanQuotas(env);
  const license = await getLicense(env, licenseKey);
  if (!license) return jsonResponse({ ok: false, message: "授权码不存在" }, { status: 404 });

  const device = await env.DB.prepare(
    `SELECT * FROM license_devices WHERE license_key = ?1 AND device_id = ?2 AND status = 'active'`,
  )
    .bind(licenseKey, deviceId)
    .first<DeviceRow>();
  if (!device) return jsonResponse({ ok: false, message: "当前设备未绑定该授权码" }, { status: 403 });

  await env.DB.prepare(
    `UPDATE license_devices SET app_version = ?3, os = ?4, last_seen_at = ?5 WHERE license_key = ?1 AND device_id = ?2`,
  )
    .bind(licenseKey, deviceId, appVersion, os, unixNow())
    .run();

  const state = await buildLicenseState(env, license, deviceId);
  return jsonResponse({ ok: true, state });
}

async function handleFreeQuota(env: Env): Promise<Response> {
  await ensureDefaultPlanQuotas(env);
  const quota = await getPlanQuota(env, "free");
  return jsonResponse({ ok: true, plan: "free", quota, last_checked_at: new Date(unixNow() * 1000).toISOString() });
}

async function handleDeactivateDevice(request: Request, env: Env): Promise<Response> {
  if (request.method === "OPTIONS") return noContent();
  if (request.method !== "POST") return badRequest("method_not_allowed");
  const payload = await readJson(request);
  if (!payload) return badRequest("invalid_json");
  const licenseKey = normalizeLicenseKey(payload.license_key);
  const deviceId = clampStr(payload.device_id, 128);
  if (!LICENSE_RE.test(licenseKey)) return badRequest("invalid_license_key");
  if (!DEVICE_RE.test(deviceId)) return badRequest("invalid_device_id");
  await env.DB.prepare(
    `UPDATE license_devices SET status = 'removed', last_seen_at = ?3 WHERE license_key = ?1 AND device_id = ?2`,
  )
    .bind(licenseKey, deviceId, unixNow())
    .run();
  return jsonResponse({ ok: true });
}

async function resolveLicenseForDevice(env: Env, licenseKeyInput: unknown, deviceIdInput: unknown): Promise<{ license: LicenseRow; deviceId: string; quota: QuotaMap } | Response> {
  const rawLicenseKey = clampStr(licenseKeyInput, 64).toUpperCase();
  const deviceId = clampStr(deviceIdInput, 128);
  if (!DEVICE_RE.test(deviceId)) return badRequest("invalid_device_id");
  await ensureDefaultPlanQuotas(env);

  if (!rawLicenseKey || rawLicenseKey === "FREE") {
    const quota = await getPlanQuota(env, "free");
    const current = unixNow();
    return {
      license: {
        license_key: `FREE-${deviceId}`,
        plan: "free",
        billing_period: "monthly",
        status: "active",
        device_limit: 1,
        expires_at: current + 366 * 86400,
        quota_override_json: "",
        note: "anonymous_free_device",
        created_at: current,
        updated_at: current,
      },
      deviceId,
      quota,
    };
  }

  const licenseKey = normalizeLicenseKey(rawLicenseKey);
  if (!LICENSE_RE.test(licenseKey)) return badRequest("invalid_license_key");
  const license = await getLicense(env, licenseKey);
  if (!license) return jsonResponse({ ok: false, message: "授权码不存在" }, { status: 404 });
  if (license.status === "revoked") return jsonResponse({ ok: false, message: "授权码已作废" }, { status: 403 });
  if (license.expires_at <= unixNow()) return jsonResponse({ ok: false, message: "授权码已过期" }, { status: 403 });
  const device = await env.DB.prepare(
    `SELECT * FROM license_devices WHERE license_key = ?1 AND device_id = ?2 AND status = 'active'`,
  ).bind(licenseKey, deviceId).first<DeviceRow>();
  if (!device) return jsonResponse({ ok: false, message: "当前设备未绑定该授权码" }, { status: 403 });
  const defaultQuota = await getPlanQuota(env, license.plan);
  return { license, deviceId, quota: parseQuotaJson(license.quota_override_json, defaultQuota) };
}

async function callOpenAiCompatible(env: Env, config: { provider: string; model: string; baseUrl: string; gatewayUrl: string }, apiKey: string, messages: Array<Record<string, string>>, maxTokens: number, temperature = 0.8): Promise<string> {
  const endpoint = config.gatewayUrl ? normalizeGatewayChatEndpoint(config.gatewayUrl, config.provider) : `${config.baseUrl.replace(/\/$/, "")}/chat/completions`;
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const gatewayToken = String(env.AI_GATEWAY_TOKEN || "").trim();
  if (config.gatewayUrl && gatewayToken) headers["cf-aig-authorization"] = `Bearer ${gatewayToken}`;
  if (apiKey) headers.Authorization = `Bearer ${apiKey}`;
  const response = await fetch(endpoint, {
    method: "POST",
    headers,
    body: JSON.stringify({ model: config.model, messages, temperature, max_tokens: maxTokens }),
  });
  const text = await response.text();
  let data: any = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = {}; }
  if (!response.ok) {
    const detail = data?.error?.message || data?.message || text.slice(0, 300) || `HTTP ${response.status}`;
    throw new Error(String(detail));
  }
  const textResult = extractChatCompletionText(data);
  if (!textResult) throw new Error(`AI 服务返回空内容${data?.choices?.[0]?.finish_reason ? `（${data.choices[0].finish_reason}）` : ""}`);
  return textResult;
}

async function callGemini(env: Env, config: { model: string; gatewayUrl: string }, apiKey: string, messages: Array<Record<string, string>>, maxTokens: number, temperature = 0.8): Promise<string> {
  const prompt = messages.map((item) => item.content || "").join("\n\n").trim();
  const endpoint = config.gatewayUrl || `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(config.model)}:generateContent?key=${encodeURIComponent(apiKey)}`;
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const gatewayToken = String(env.AI_GATEWAY_TOKEN || "").trim();
  if (config.gatewayUrl && gatewayToken) headers["cf-aig-authorization"] = `Bearer ${gatewayToken}`;
  const response = await fetch(endpoint, {
    method: "POST",
    headers,
    body: JSON.stringify({
      contents: [{ role: "user", parts: [{ text: prompt }] }],
      generationConfig: { temperature, maxOutputTokens: maxTokens },
    }),
  });
  const text = await response.text();
  let data: any = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = {}; }
  if (!response.ok) {
    const detail = data?.error?.message || data?.message || text.slice(0, 300) || `HTTP ${response.status}`;
    throw new Error(String(detail));
  }
  const parts = data?.candidates?.[0]?.content?.parts || [];
  return parts.map((part: any) => String(part?.text || "")).join("").trim();
}

async function handleAiChat(request: Request, env: Env): Promise<Response> {
  if (request.method === "OPTIONS") return noContent();
  if (request.method !== "POST") return badRequest("method_not_allowed");
  const payload = await readJson(request);
  if (!payload || typeof payload !== "object") return badRequest("invalid_json");

  const resolved = await resolveLicenseForDevice(env, payload.license_key, payload.device_id);
  if (resolved instanceof Response) return resolved;

  const config = await getAiConfig(env);
  const scenario = clampStr(payload.scenario, 64, "general");
  const messages = Array.isArray(payload.messages) ? payload.messages.slice(0, 12).map((item: any) => ({ role: clampStr(item?.role, 16, "user"), content: clampStr(item?.content, 12000) })).filter((item: any) => item.content) : [];
  const maxTokens = Math.max(16, Math.min(1200, Number(payload.max_tokens || 500)));
  if (!config.enabled) return jsonResponse({ ok: false, message: "AI 服务暂不可用，请稍后再试" }, { status: 503 });
  if (!messages.length) return badRequest("messages_required");

  const limit = Number(resolved.quota.max_ai_requests_monthly || 0);
  const used = await ensureAiUsageRow(env, resolved.license.license_key, resolved.deviceId, resolved.license.plan, limit);
  if (limit > 0 && used >= limit) {
    const usage = aiUsagePayload(resolved.license.plan, used, limit);
    const planName = resolved.license.plan === "free" ? "免费版" : resolved.license.plan === "pro" ? "PRO 版" : "Team 版";
    return jsonResponse({ ok: false, license_blocked: true, message: `${planName}每月 ${limit.toLocaleString("zh-CN")} 次内置 AI 请求额度已用完，额度将在下月重置。`, ai_usage: usage }, { status: 429 });
  }

  const apiKey = getProviderApiKey(env, config.provider);
  if (!apiKey && !config.gatewayUrl) {
    return jsonResponse({ ok: false, message: "AI 服务未配置 API Key 或 Cloudflare AI Gateway 地址" }, { status: 503 });
  }

  try {
    const text = config.provider === "gemini"
      ? await callGemini(env, config, apiKey, messages, maxTokens)
      : await callOpenAiCompatible(env, config, apiKey, messages, maxTokens);
    const aiUsage = await incrementAiUsage(env, resolved.license.license_key, resolved.deviceId, resolved.license.plan, limit);
    await writeAiUsageEvent(env, { licenseKey: resolved.license.license_key, deviceId: resolved.deviceId, plan: resolved.license.plan, provider: config.provider, model: config.model, scenario, ok: true });
    return jsonResponse({ ok: true, text, provider: config.provider, model: config.model, ai_usage: aiUsage });
  } catch (error) {
    const message = error instanceof Error ? error.message : "AI 请求失败";
    await writeAiUsageEvent(env, { licenseKey: resolved.license.license_key, deviceId: resolved.deviceId, plan: resolved.license.plan, provider: config.provider, model: config.model, scenario, ok: false, error: message });
    return jsonResponse({ ok: false, message: `AI 请求失败：${message}` }, { status: 502 });
  }
}

async function handleAiUsage(request: Request, env: Env): Promise<Response> {
  if (request.method !== "GET") return badRequest("method_not_allowed");
  const url = new URL(request.url);
  const resolved = await resolveLicenseForDevice(env, url.searchParams.get("license_key"), url.searchParams.get("device_id"));
  if (resolved instanceof Response) return resolved;
  const aiUsage = await fetchAiUsage(env, resolved.license.license_key, resolved.deviceId, resolved.license.plan, resolved.quota);
  return jsonResponse({ ok: true, ai_usage: aiUsage });
}

async function handleAdminAiConfig(request: Request, env: Env): Promise<Response> {
  if (request.method === "GET") {
    const config = await getAiConfig(env);
    return jsonResponse({ ok: true, config });
  }
  if (request.method !== "POST" && request.method !== "PUT") return badRequest("method_not_allowed");
  const payload = await readJson(request);
  if (!payload || typeof payload !== "object") return badRequest("invalid_json");
  const config = normalizeAiConfigInput(payload);
  const updates: Record<string, string> = {
    ai_enabled: String(config.enabled),
    ai_provider: config.provider,
    ai_model_name: config.model,
    ai_base_url: config.baseUrl,
    ai_gateway_url: config.gatewayUrl,
  };
  const current = unixNow();
  for (const [key, value] of Object.entries(updates)) {
    await env.DB.prepare(
      `INSERT INTO ai_gateway_config(key, value, updated_at) VALUES (?1, ?2, ?3)
       ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at`,
    ).bind(key, value, current).run();
  }
  await writeAuditLog(env, env.ADMIN_USER || "admin", "update_ai_config", "", null, updates, clampStr(payload.note, 500));
  return jsonResponse({ ok: true, config: await getAiConfig(env) });
}

async function handleAdminAiConfigTest(request: Request, env: Env): Promise<Response> {
  if (request.method !== "POST") return badRequest("method_not_allowed");
  const payload = await readJson(request);
  if (!payload || typeof payload !== "object") return badRequest("invalid_json");

  const config = normalizeAiConfigInput(payload);
  if (!config.enabled) return jsonResponse({ ok: false, message: "AI 服务已在当前配置中停用，请先启用后再测试" }, { status: 503 });

  const apiKey = getProviderApiKey(env, config.provider);
  if (!apiKey && !config.gatewayUrl) {
    return jsonResponse({ ok: false, message: "AI 服务未配置 API Key 或 Cloudflare AI Gateway 地址" }, { status: 503 });
  }

  const startedAt = Date.now();
  const messages = [{ role: "user", content: "请只回复：AI 连接测试成功" }];
  try {
    const text = config.provider === "gemini"
      ? await callGemini(env, config, apiKey, messages, 16, 0)
      : await callOpenAiCompatible(env, config, apiKey, messages, 16, 0);
    if (!text) throw new Error("AI 服务返回空内容");
    return jsonResponse({
      ok: true,
      provider: config.provider,
      model: config.model,
      latency_ms: Date.now() - startedAt,
      text: clampStr(text, 200),
    });
  } catch (error) {
    const message = sanitizeAiTestError(error, env);
    return jsonResponse({ ok: false, message: `AI 连接测试失败：${message}` }, { status: 502 });
  }
}

async function handleAdminCreate(request: Request, env: Env): Promise<Response> {
  const payload = await readJson(request);
  if (!payload) return badRequest("invalid_json");
  const plan = normalizePlan(payload.plan);
  const billingPeriod = normalizeBillingPeriod(payload.billing_period);
  const deviceLimit = Math.max(1, Number(payload.device_limit || (plan === "team" ? 5 : 1)));
  const amount = Math.max(0, Number(payload.amount || 0));
  const note = clampStr(payload.note, 500);
  let extendDays = Math.max(0, Number(payload.extend_days || 0));
  if (!extendDays) {
    if (billingPeriod === "monthly") extendDays = 30;
    else if (billingPeriod === "quarterly") extendDays = 90;
    else if (billingPeriod === "yearly") extendDays = 365;
  }
  if (plan !== "team" && ![30, 90, 365].includes(extendDays) && billingPeriod !== "manual") {
    return badRequest("invalid_extend_days");
  }
  const prefix = plan === "team" ? "TEAM" : "PRO";
  const licenseKey = `${prefix}-${crypto.randomUUID().replace(/-/g, "").slice(0, 6).toUpperCase()}-${crypto.randomUUID().replace(/-/g, "").slice(0, 6).toUpperCase()}`;
  const current = unixNow();
  const expiresAt = current + extendDays * 86400;
  await env.DB.prepare(
    `INSERT INTO licenses(license_key, plan, billing_period, status, device_limit, expires_at, quota_override_json, note, created_at, updated_at)
     VALUES (?1, ?2, ?3, 'active', ?4, ?5, '', ?6, ?7, ?7)`,
  )
    .bind(licenseKey, plan, billingPeriod, deviceLimit, expiresAt, note, current)
    .run();
  if (amount > 0) {
    await env.DB.prepare(
      `INSERT INTO license_orders(license_key, order_no, amount, currency, billing_period, extend_days, payment_channel, status, paid_at, note, created_at)
       VALUES (?1, ?2, ?3, 'CNY', ?4, ?5, ?6, 'paid', ?7, ?8, ?7)`,
    )
      .bind(
        licenseKey,
        clampStr(payload.order_no, 100) || `manual-${current}`,
        amount,
        billingPeriod,
        extendDays,
        clampStr(payload.payment_channel, 64) || "manual",
        current,
        note,
      )
      .run();
  }
  await writeAuditLog(env, env.ADMIN_USER || "admin", "create_license", licenseKey, null, { plan, billingPeriod, deviceLimit, extendDays, amount, expiresAt }, note);
  return jsonResponse({ ok: true, license_key: licenseKey, expires_at: new Date(expiresAt * 1000).toISOString() });
}

async function handleAdminRenew(request: Request, env: Env): Promise<Response> {
  const payload = await readJson(request);
  if (!payload) return badRequest("invalid_json");
  const licenseKey = normalizeLicenseKey(payload.license_key);
  if (!LICENSE_RE.test(licenseKey)) return badRequest("invalid_license_key");
  const license = await getLicense(env, licenseKey);
  if (!license) return jsonResponse({ ok: false, message: "授权码不存在" }, { status: 404 });
  let extendDays = Math.max(0, Number(payload.extend_days || 0));
  const billingPeriod = normalizeBillingPeriod(payload.billing_period || license.billing_period);
  if (!extendDays) {
    if (billingPeriod === "monthly") extendDays = 30;
    else if (billingPeriod === "quarterly") extendDays = 90;
    else if (billingPeriod === "yearly") extendDays = 365;
  }
  if (extendDays <= 0) return badRequest("invalid_extend_days");
  const base = Math.max(unixNow(), Number(license.expires_at || unixNow()));
  const nextExpiresAt = base + extendDays * 86400;
  const note = clampStr(payload.note, 500);
  await env.DB.prepare(
    `UPDATE licenses SET expires_at = ?2, status = 'active', billing_period = ?3, updated_at = ?4 WHERE license_key = ?1`,
  )
    .bind(licenseKey, nextExpiresAt, billingPeriod, unixNow())
    .run();
  const amount = Math.max(0, Number(payload.amount || 0));
  await env.DB.prepare(
    `INSERT INTO license_orders(license_key, order_no, amount, currency, billing_period, extend_days, payment_channel, status, paid_at, note, created_at)
     VALUES (?1, ?2, ?3, 'CNY', ?4, ?5, ?6, 'paid', ?7, ?8, ?7)`,
  )
    .bind(
      licenseKey,
      clampStr(payload.order_no, 100) || `renew-${unixNow()}`,
      amount,
      billingPeriod,
      extendDays,
      clampStr(payload.payment_channel, 64) || "manual",
      unixNow(),
      note,
    )
    .run();
  await writeAuditLog(env, env.ADMIN_USER || "admin", "renew_license", licenseKey, license, { expires_at: nextExpiresAt, billing_period: billingPeriod, extend_days: extendDays }, note);
  return jsonResponse({ ok: true, expires_at: new Date(nextExpiresAt * 1000).toISOString() });
}

async function handleAdminRevoke(request: Request, env: Env): Promise<Response> {
  const payload = await readJson(request);
  if (!payload) return badRequest("invalid_json");
  const licenseKey = normalizeLicenseKey(payload.license_key);
  if (!LICENSE_RE.test(licenseKey)) return badRequest("invalid_license_key");
  const license = await getLicense(env, licenseKey);
  if (!license) return jsonResponse({ ok: false, message: "授权码不存在" }, { status: 404 });
  const note = clampStr(payload.note, 500);
  await env.DB.prepare(`UPDATE licenses SET status = 'revoked', updated_at = ?2 WHERE license_key = ?1`).bind(licenseKey, unixNow()).run();
  await writeAuditLog(env, env.ADMIN_USER || "admin", "revoke_license", licenseKey, license, { status: "revoked" }, note);
  return jsonResponse({ ok: true });
}

async function handleAdminRemoveDevice(request: Request, env: Env): Promise<Response> {
  const payload = await readJson(request);
  if (!payload) return badRequest("invalid_json");
  const licenseKey = normalizeLicenseKey(payload.license_key);
  const deviceId = clampStr(payload.device_id, 128);
  if (!LICENSE_RE.test(licenseKey)) return badRequest("invalid_license_key");
  if (!DEVICE_RE.test(deviceId)) return badRequest("invalid_device_id");
  await env.DB.prepare(
    `UPDATE license_devices SET status = 'removed', last_seen_at = ?3 WHERE license_key = ?1 AND device_id = ?2`,
  )
    .bind(licenseKey, deviceId, unixNow())
    .run();
  await writeAuditLog(env, env.ADMIN_USER || "admin", "remove_device", licenseKey, { device_id: deviceId }, { status: "removed" }, "");
  return jsonResponse({ ok: true });
}

async function handleAdminPlanQuotas(request: Request, env: Env): Promise<Response> {
  await ensureDefaultPlanQuotas(env);
  if (request.method === "GET") {
    return jsonResponse({ ok: true, fields: ADMIN_QUOTA_FIELDS, quotas: await getAllPlanQuotas(env) });
  }
  if (request.method !== "POST") return badRequest("method_not_allowed");

  const payload = await readJson(request);
  if (!payload || typeof payload !== "object") return badRequest("invalid_json");
  const quotas = payload.quotas && typeof payload.quotas === "object" ? payload.quotas as Record<string, unknown> : {};
  const current = unixNow();
  const before = await getAllPlanQuotas(env);
  const next: Record<Plan, QuotaMap> = {
    free: normalizeQuotaInput(quotas.free, before.free),
    pro: normalizeQuotaInput(quotas.pro, before.pro),
    team: normalizeQuotaInput(quotas.team, before.team),
  };

  for (const plan of ["free", "pro", "team"] as Plan[]) {
    await env.DB.prepare(
      `INSERT INTO plan_quotas(plan, quota_json, updated_at) VALUES (?1, ?2, ?3)
       ON CONFLICT(plan) DO UPDATE SET quota_json = excluded.quota_json, updated_at = excluded.updated_at`,
    )
      .bind(plan, JSON.stringify(next[plan]), current)
      .run();
  }

  await writeAuditLog(env, env.ADMIN_USER || "admin", "update_plan_quotas", "", before, next, clampStr(payload.note, 500));
  return jsonResponse({ ok: true, fields: ADMIN_QUOTA_FIELDS, quotas: next });
}

async function handleAdminData(env: Env): Promise<Response> {
  await ensureDefaultPlanQuotas(env);
  const nowTs = unixNow();
  const soonTs = nowTs + 7 * 86400;
  const [activeRow, expiringRow, expiredRow, revokedRow, new7dRow, renew7dRow, monthlyRow, yearlyRow] = await Promise.all([
    env.DB.prepare(`SELECT COUNT(*) AS c FROM licenses WHERE status = 'active' AND expires_at > ?1`).bind(nowTs).first<{ c: number }>(),
    env.DB.prepare(`SELECT COUNT(*) AS c FROM licenses WHERE status = 'active' AND expires_at > ?1 AND expires_at <= ?2`).bind(nowTs, soonTs).first<{ c: number }>(),
    env.DB.prepare(`SELECT COUNT(*) AS c FROM licenses WHERE expires_at <= ?1 AND status != 'revoked'`).bind(nowTs).first<{ c: number }>(),
    env.DB.prepare(`SELECT COUNT(*) AS c FROM licenses WHERE status = 'revoked'`).first<{ c: number }>(),
    env.DB.prepare(`SELECT COUNT(*) AS c FROM licenses WHERE created_at >= ?1`).bind(nowTs - 7 * 86400).first<{ c: number }>(),
    env.DB.prepare(`SELECT COUNT(*) AS c FROM license_orders WHERE created_at >= ?1`).bind(nowTs - 7 * 86400).first<{ c: number }>(),
    env.DB.prepare(`SELECT COUNT(*) AS c FROM licenses WHERE billing_period = 'monthly' AND status = 'active'`).first<{ c: number }>(),
    env.DB.prepare(`SELECT COUNT(*) AS c FROM licenses WHERE billing_period = 'yearly' AND status = 'active'`).first<{ c: number }>(),
  ]);

  const licenses = await env.DB.prepare(
    `SELECT license_key, plan, billing_period, status, device_limit, expires_at, note, created_at, updated_at
     FROM licenses ORDER BY updated_at DESC LIMIT 50`,
  ).all<LicenseRow>();

  return jsonResponse({
    ok: true,
    metrics: {
      active: Number(activeRow?.c || 0),
      expiring_7d: Number(expiringRow?.c || 0),
      expired: Number(expiredRow?.c || 0),
      revoked: Number(revokedRow?.c || 0),
      new_7d: Number(new7dRow?.c || 0),
      renew_7d: Number(renew7dRow?.c || 0),
      monthly: Number(monthlyRow?.c || 0),
      yearly: Number(yearlyRow?.c || 0),
    },
    licenses: (licenses.results || []).map((item) => ({
      ...item,
      expires_at_iso: new Date(item.expires_at * 1000).toISOString(),
      created_at_iso: new Date(item.created_at * 1000).toISOString(),
      updated_at_iso: new Date(item.updated_at * 1000).toISOString(),
    })),
  });
}

async function handleAdminLicenseDetail(request: Request, env: Env): Promise<Response> {
  const url = new URL(request.url);
  const licenseKey = normalizeLicenseKey(url.searchParams.get("license_key"));
  if (!LICENSE_RE.test(licenseKey)) return badRequest("invalid_license_key");
  const license = await getLicense(env, licenseKey);
  if (!license) return jsonResponse({ ok: false, message: "授权码不存在" }, { status: 404 });
  const [devices, orders, logs] = await Promise.all([
    getLicenseDevices(env, licenseKey),
    env.DB.prepare(`SELECT * FROM license_orders WHERE license_key = ?1 ORDER BY created_at DESC LIMIT 50`).bind(licenseKey).all(),
    env.DB.prepare(`SELECT * FROM license_audit_logs WHERE license_key = ?1 ORDER BY created_at DESC LIMIT 50`).bind(licenseKey).all(),
  ]);
  return jsonResponse({
    ok: true,
    license,
    devices,
    orders: orders.results || [],
    logs: logs.results || [],
  });
}

function renderAdminPage(appName: string, authorizationHeader: string): string {
  return `<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>${appName} 授权后台</title>
    <style>
      body { font-family: Inter, system-ui, sans-serif; margin: 0; background: #0b1020; color: #e8eefc; }
      .wrap { max-width: 1240px; margin: 0 auto; padding: 24px; }
      h1,h2,h3 { margin: 0; }
      .hero { display: flex; justify-content: space-between; align-items: flex-end; gap: 16px; margin-bottom: 20px; }
      .hero p { color: #94a3b8; margin: 8px 0 0; }
      .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px,1fr)); gap: 12px; margin-bottom: 20px; }
      .card { background: #12182b; border: 1px solid #1f2942; border-radius: 12px; padding: 14px; }
      .card strong { display: block; font-size: 26px; margin-top: 8px; }
      .panel { background: #12182b; border: 1px solid #1f2942; border-radius: 12px; padding: 16px; margin-bottom: 16px; }
      table { width: 100%; border-collapse: collapse; margin-top: 12px; }
      th, td { padding: 10px 8px; border-bottom: 1px solid #1f2942; text-align: left; font-size: 13px; }
      th { color: #94a3b8; font-weight: 600; }
      code { background: #0d1426; padding: 2px 6px; border-radius: 6px; }
      input, select, textarea, button { font: inherit; }
      input, select, textarea { width: 100%; box-sizing: border-box; background: #0d1426; color: #e8eefc; border: 1px solid #26314f; border-radius: 8px; padding: 10px 12px; }
      textarea { min-height: 72px; resize: vertical; }
      button { background: #2563eb; color: white; border: 0; border-radius: 8px; padding: 10px 14px; cursor: pointer; }
      button.secondary { background: #334155; }
      button:disabled { cursor: not-allowed; opacity: .65; }
      .actions { display: flex; gap: 8px; flex-wrap: wrap; }
      .form-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px,1fr)); gap: 12px; }
      .quota-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px,1fr)); gap: 12px; margin-top: 12px; }
      .quota-card h3 { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 12px; }
      .quota-fields { display: grid; gap: 14px; }
      .quota-section { border: 0; border-top: 1px solid #26314f; margin: 0; padding: 12px 0 0; display: grid; gap: 8px; }
      .quota-section legend { padding: 0 8px 0 0; color: #e8eefc; font-size: 12px; font-weight: 700; }
      .quota-fields label { display: grid; grid-template-columns: 1fr 110px; gap: 8px; align-items: center; color: #94a3b8; font-size: 13px; }
      .quota-fields input, .quota-fields select { padding: 8px 10px; }
      .ai-config-grid { display: grid; grid-template-columns: 130px minmax(150px, .8fr) minmax(220px, 1fr) minmax(320px, 1.4fr); gap: 12px; align-items: end; margin-top: 12px; }
      .ai-config-grid label { display: grid; gap: 6px; color: #94a3b8; font-size: 13px; }
      .ai-config-help { margin-top: 10px; color: #94a3b8; font-size: 13px; line-height: 1.6; }
      .ai-test-result { margin: 10px 0 0; font-size: 13px; line-height: 1.6; overflow-wrap: anywhere; }
      .ai-test-result.success { color: #7ee8b6; }
      .ai-test-result.error { color: #f5a3ad; }
      .muted { color: #94a3b8; }
      .badge { padding: 3px 8px; border-radius: 999px; font-size: 12px; }
      .status-active { background: #053321; color: #7ee8b6; }
      .status-expired { background: #3b0e12; color: #f5a3ad; }
      .status-revoked { background: #3d2a0d; color: #ffd489; }
      .detail { display: none; }
      .detail.visible { display: block; }
      a.inline { color: #93c5fd; text-decoration: none; }
    </style>
  </head>
  <body>
    <div class="wrap">
      <div class="hero">
        <div>
          <h1>${appName} 授权后台</h1>
          <p>管理 PRO / Team 授权码、续费、设备解绑和操作记录。</p>
        </div>
        <div class="actions">
          <button class="secondary" id="refreshBtn">刷新数据</button>
        </div>
      </div>

      <div class="grid" id="metrics"></div>

      <div class="panel">
        <div class="actions" style="justify-content:space-between; align-items:flex-start;">
          <div>
            <h2>套餐配额</h2>
            <p class="muted" style="margin:6px 0 0;">这里控制客户端授权页展示的任务数、账号数、客户库容量等参数。0 表示不限额。</p>
          </div>
          <button id="saveQuotasBtn">保存配额</button>
        </div>
        <div id="quotaEditor" class="quota-grid"><div class="muted">正在加载配额...</div></div>
      </div>

      <div class="panel">
        <div class="actions" style="justify-content:space-between; align-items:flex-start;">
          <div>
            <h2>AI 模型配置</h2>
            <p class="muted" style="margin:6px 0 0;">这里控制内置 AI 实际调用的 provider、模型和 Cloudflare AI Gateway 地址，不会向客户端返回 API Key。</p>
          </div>
          <div class="actions">
            <button id="saveAiConfigBtn">保存 AI 配置</button>
            <button class="secondary" id="testAiConfigBtn">测试 AI</button>
          </div>
        </div>
        <div class="ai-config-grid">
          <label><span>启用 AI</span><select id="aiEnabled"><option value="true">启用</option><option value="false">停用</option></select></label>
          <label><span>Provider</span><select id="aiProvider"><option value="openai">OpenAI</option><option value="deepseek">DeepSeek</option><option value="openrouter">OpenRouter</option><option value="kimi">Kimi</option><option value="qwen">通义千问</option><option value="doubao">豆包</option><option value="zhipu">智谱 AI</option><option value="grok">Grok</option><option value="gemini">Gemini</option><option value="custom">自定义</option></select></label>
          <label><span>模型 ID</span><input id="aiModelName" placeholder="例如 gpt-4.1-mini" /></label>
          <label><span>AI Gateway URL / Base URL</span><input id="aiGatewayUrl" placeholder="优先填 Cloudflare AI Gateway 完整 chat/completions 地址" /></label>
        </div>
        <div class="ai-config-grid" style="grid-template-columns:minmax(320px, 1fr);">
          <label><span>Provider Base URL（未使用 AI Gateway 时作为直连兜底）</span><input id="aiBaseUrl" placeholder="例如 https://api.openai.com/v1" /></label>
        </div>
        <p class="ai-config-help">API Key 请使用 Cloudflare Secrets 配置，例如 OPENAI_API_KEY、DEEPSEEK_API_KEY、GEMINI_API_KEY。AI Gateway 地址和 provider key 不会出现在客户端设置页。</p>
        <p class="ai-test-result muted" id="aiTestResult" role="status" aria-live="polite"></p>
      </div>

      <div class="panel">
        <h2>创建授权码</h2>
        <div class="form-grid" style="margin-top:12px;">
          <label><span class="muted">套餐</span><select id="plan"><option value="pro">PRO 版</option><option value="team">Team 企业版</option></select></label>
          <label><span class="muted">周期</span><select id="billingPeriod"><option value="monthly">月付</option><option value="quarterly">季付</option><option value="yearly">年付</option><option value="manual">手动</option></select></label>
          <label><span class="muted">设备数</span><input id="deviceLimit" type="number" value="1" min="1" /></label>
          <label><span class="muted">金额 (CNY)</span><input id="amount" type="number" value="99" min="0" /></label>
          <label><span class="muted">延长天数（可选）</span><input id="extendDays" type="number" value="" min="0" /></label>
          <label><span class="muted">支付渠道</span><input id="paymentChannel" value="manual" /></label>
        </div>
        <div style="margin-top:12px;"><label><span class="muted">备注</span><textarea id="note" placeholder="客户微信 / 订单说明 / 特殊约定"></textarea></label></div>
        <div class="actions" style="margin-top:12px;"><button id="createBtn">创建授权码</button></div>
      </div>

      <div class="panel">
        <div class="actions" style="justify-content:space-between; align-items:center;">
          <h2>授权码列表</h2>
          <input id="searchInput" placeholder="搜索授权码" style="max-width:280px;" />
        </div>
        <table>
          <thead>
            <tr><th>授权码</th><th>套餐</th><th>周期</th><th>状态</th><th>到期时间</th><th>设备数</th><th>备注</th><th>操作</th></tr>
          </thead>
          <tbody id="licensesBody"></tbody>
        </table>
      </div>

      <div class="panel detail" id="detailPanel">
        <h2>授权详情</h2>
        <div id="detailContent" class="muted" style="margin-top:12px;">请选择一条授权码</div>
      </div>
    </div>
    <script>
      const ADMIN_AUTHORIZATION = ${JSON.stringify(authorizationHeader)};
      const state = { data: null, detail: null };
      const metricsEl = document.getElementById('metrics');
      const quotaEditor = document.getElementById('quotaEditor');
      const bodyEl = document.getElementById('licensesBody');
      const detailPanel = document.getElementById('detailPanel');
      const detailContent = document.getElementById('detailContent');
      const searchInput = document.getElementById('searchInput');
      const aiEnabled = document.getElementById('aiEnabled');
      const aiProvider = document.getElementById('aiProvider');
      const aiModelName = document.getElementById('aiModelName');
      const aiGatewayUrl = document.getElementById('aiGatewayUrl');
      const aiBaseUrl = document.getElementById('aiBaseUrl');
      const saveAiConfigBtn = document.getElementById('saveAiConfigBtn');
      const testAiConfigBtn = document.getElementById('testAiConfigBtn');
      const aiTestResult = document.getElementById('aiTestResult');

      async function request(path, init) {
        const headers = new Headers((init && init.headers) || {});
        if (ADMIN_AUTHORIZATION) headers.set('Authorization', ADMIN_AUTHORIZATION);
        const absoluteUrl = new URL(path, location.origin).toString();
        const res = await fetch(absoluteUrl, { ...(init || {}), headers });
        const data = await res.json();
        if (!res.ok || data.ok === false) throw new Error(data.message || 'Request failed');
        return data;
      }

      function badge(status) {
        const normalized = status === 'active' ? 'status-active' : status === 'revoked' ? 'status-revoked' : 'status-expired';
        return '<span class="badge ' + normalized + '">' + status + '</span>';
      }

      function renderMetrics(metrics) {
        metricsEl.innerHTML = [
          ['有效授权', metrics.active],
          ['7天内到期', metrics.expiring_7d],
          ['已过期', metrics.expired],
          ['已作废', metrics.revoked],
          ['近7天新增', metrics.new_7d],
          ['近7天续费', metrics.renew_7d],
          ['月付中', metrics.monthly],
          ['年付中', metrics.yearly],
        ].map(([label, value]) => '<div class="card"><div class="muted">' + label + '</div><strong>' + value + '</strong></div>').join('');
      }

      function escapeHtml(value) {
        return String(value ?? '')
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;')
          .replace(/"/g, '&quot;')
          .replace(/'/g, '&#39;');
      }

      function renderLicenses() {
        const keyword = (searchInput.value || '').trim().toUpperCase();
        const list = (state.data?.licenses || []).filter(item => !keyword || item.license_key.includes(keyword));
        bodyEl.innerHTML = list.map(item => {
          const deviceText = String(item.device_limit || 1);
          const licenseKey = escapeHtml(item.license_key);
          return '<tr>' +
            '<td><code>' + licenseKey + '</code></td>' +
            '<td>' + escapeHtml(item.plan) + '</td>' +
            '<td>' + escapeHtml(item.billing_period) + '</td>' +
            '<td>' + badge(item.status === 'active' && Date.parse(item.expires_at_iso) > Date.now() ? 'active' : item.status === 'revoked' ? 'revoked' : 'expired') + '</td>' +
            '<td>' + escapeHtml(item.expires_at_iso.replace('T', ' ').replace('Z', '')) + '</td>' +
            '<td>' + escapeHtml(deviceText) + '</td>' +
            '<td>' + escapeHtml(item.note || '-') + '</td>' +
            '<td class="actions">' +
              '<button class="secondary" data-action="detail" data-license-key="' + licenseKey + '">详情</button>' +
              '<button data-action="renew" data-license-key="' + licenseKey + '">续费</button>' +
              '<button class="secondary" data-action="revoke" data-license-key="' + licenseKey + '">作废</button>' +
            '</td>' +
          '</tr>';
        }).join('');
      }

      function planLabel(plan) {
        return plan === 'free' ? '免费版' : plan === 'pro' ? 'PRO 版' : 'Team 企业版';
      }

      function renderQuotaEditor() {
        const fields = state.quotas?.fields || [];
        const quotas = state.quotas?.quotas || {};
        const plans = ['free', 'pro', 'team'];
        const groups = [
          ['core', '基础配额'],
          ['monitor', '群组信息监控'],
          ['collect', '采集用户'],
          ['group_message', '批量群组信息'],
          ['bulk_invite', '批量邀请'],
          ['bulk_join', '批量加群'],
          ['engagement', 'AI 群互动'],
          ['nurture', '账号养号'],
        ];
        quotaEditor.innerHTML = plans.map(plan => {
          const quota = quotas[plan] || {};
          const fieldsHtml = groups.map(([groupKey, groupLabel]) => {
            const controls = fields.filter(field => field.group === groupKey).map(field => {
              const value = quota[field.key];
              if (field.type === 'boolean') {
                return '<label><span>' + escapeHtml(field.label) + '</span><select data-plan="' + plan + '" data-key="' + escapeHtml(field.key) + '"><option value="true"' + (value ? ' selected' : '') + '>允许</option><option value="false"' + (!value ? ' selected' : '') + '>不允许</option></select></label>';
              }
              return '<label><span>' + escapeHtml(field.label) + '</span><input data-plan="' + plan + '" data-key="' + escapeHtml(field.key) + '" min="0" step="1" type="number" value="' + escapeHtml(value ?? 0) + '" /></label>';
            }).join('');
            return '<fieldset class="quota-section"><legend>' + escapeHtml(groupLabel) + '</legend>' + controls + '</fieldset>';
          }).join('');
          return '<div class="card quota-card"><h3><span>' + planLabel(plan) + '</span><code>' + plan + '</code></h3><div class="quota-fields">' + fieldsHtml + '</div></div>';
        }).join('');
      }

      async function loadData() {
        const data = await request('/admin/data');
        state.data = data;
        renderMetrics(data.metrics);
        renderLicenses();
      }

      async function loadQuotas() {
        const data = await request('/admin/plan-quotas');
        state.quotas = data;
        renderQuotaEditor();
      }

      async function loadAiConfig() {
        const data = await request('/admin/ai-config');
        state.aiConfig = data.config || {};
        aiEnabled.value = state.aiConfig.enabled ? 'true' : 'false';
        aiProvider.value = state.aiConfig.provider || 'openai';
        aiModelName.value = state.aiConfig.model || '';
        aiGatewayUrl.value = state.aiConfig.gatewayUrl || '';
        aiBaseUrl.value = state.aiConfig.baseUrl || '';
      }

      async function saveAiConfig() {
        const payload = currentAiConfigPayload();
        payload.note = '后台调整 AI 模型配置';
        const data = await request('/admin/ai-config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
        state.aiConfig = data.config || {};
        alert('AI 配置已保存。客户端下次请求立即生效。');
        await loadAiConfig();
      }

      function currentAiConfigPayload() {
        return {
          ai_enabled: aiEnabled.value,
          ai_provider: aiProvider.value,
          ai_model_name: aiModelName.value,
          ai_gateway_url: aiGatewayUrl.value,
          ai_base_url: aiBaseUrl.value,
        };
      }

      async function testAiConfig() {
        if (testAiConfigBtn.disabled) return;
        testAiConfigBtn.disabled = true;
        saveAiConfigBtn.disabled = true;
        testAiConfigBtn.textContent = '测试中...';
        aiTestResult.className = 'ai-test-result muted';
        aiTestResult.textContent = '正在使用当前表单配置连接 AI，请稍候...';
        try {
          const data = await request('/admin/ai-config/test', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(currentAiConfigPayload()) });
          aiTestResult.className = 'ai-test-result success';
          aiTestResult.textContent = '连接成功 · Provider：' + data.provider + ' · 模型：' + data.model + ' · 延迟：' + data.latency_ms + ' ms · 返回：' + data.text;
        } catch (error) {
          aiTestResult.className = 'ai-test-result error';
          aiTestResult.textContent = error instanceof Error ? error.message : 'AI 连接测试失败';
        } finally {
          testAiConfigBtn.disabled = false;
          saveAiConfigBtn.disabled = false;
          testAiConfigBtn.textContent = '测试 AI';
        }
      }

      aiProvider.addEventListener('change', () => {
        if (aiProvider.value !== 'grok') return;
        aiModelName.value = 'grok-4';
        aiBaseUrl.value = 'https://api.x.ai/v1';
      });

      async function saveQuotas() {
        if (!state.quotas) return;
        const quotas = { free: {}, pro: {}, team: {} };
        quotaEditor.querySelectorAll('[data-plan][data-key]').forEach(node => {
          const plan = node.getAttribute('data-plan');
          const key = node.getAttribute('data-key');
          if (!quotas[plan] || !key) return;
          if (node instanceof HTMLSelectElement) quotas[plan][key] = node.value === 'true';
          if (node instanceof HTMLInputElement) quotas[plan][key] = Math.max(0, Math.floor(Number(node.value || 0)));
        });
        const data = await request('/admin/plan-quotas', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ quotas, note: '后台调整套餐配额' }) });
        state.quotas = data;
        renderQuotaEditor();
        alert('配额已保存。客户端刷新授权或重新激活后生效。');
      }

      async function loadDetail(licenseKey) {
        const data = await request('/admin/license-detail?license_key=' + encodeURIComponent(licenseKey));
        state.detail = data;
        detailPanel.classList.add('visible');
        const safeLicenseKey = escapeHtml(data.license.license_key);
        const devices = (data.devices || []).map(d => '<tr><td><code>' + escapeHtml(d.device_id) + '</code></td><td>' + escapeHtml(d.app_version || '-') + '</td><td>' + escapeHtml(d.os || '-') + '</td><td>' + escapeHtml(d.last_seen_at_iso || '-') + '</td><td><button class="secondary" data-action="remove-device" data-license-key="' + safeLicenseKey + '" data-device-id="' + escapeHtml(d.device_id) + '">解绑</button></td></tr>').join('') || '<tr><td colspan="5" class="muted">暂无设备</td></tr>';
        const orders = (data.orders || []).map(o => '<tr><td>' + escapeHtml(o.order_no || '-') + '</td><td>' + escapeHtml(o.amount || 0) + '</td><td>' + escapeHtml(o.billing_period || '-') + '</td><td>' + escapeHtml(o.extend_days || 0) + '</td><td>' + escapeHtml(new Date((o.paid_at || 0) * 1000).toISOString().replace('T', ' ').replace('Z', '')) + '</td></tr>').join('') || '<tr><td colspan="5" class="muted">暂无订单</td></tr>';
        const logs = (data.logs || []).map(o => '<tr><td>' + escapeHtml(o.action || '-') + '</td><td>' + escapeHtml(o.note || '-') + '</td><td>' + escapeHtml(new Date((o.created_at || 0) * 1000).toISOString().replace('T', ' ').replace('Z', '')) + '</td></tr>').join('') || '<tr><td colspan="3" class="muted">暂无日志</td></tr>';
        detailContent.innerHTML = '<div class="actions" style="margin-bottom:12px; justify-content:space-between; align-items:center;">' +
          '<div><code>' + safeLicenseKey + '</code> · ' + escapeHtml(data.license.plan) + ' · 到期 ' + escapeHtml(new Date(data.license.expires_at * 1000).toISOString().replace('T', ' ').replace('Z', '')) + '</div>' +
          '<div class="actions"><button data-action="renew" data-license-key="' + safeLicenseKey + '">续费</button><button class="secondary" data-action="revoke" data-license-key="' + safeLicenseKey + '">作废</button></div>' +
          '</div>' +
          '<h3>设备</h3><table><thead><tr><th>设备ID</th><th>版本</th><th>系统</th><th>最近校验</th><th>操作</th></tr></thead><tbody>' + devices + '</tbody></table>' +
          '<h3 style="margin-top:16px;">订单</h3><table><thead><tr><th>订单号</th><th>金额</th><th>周期</th><th>延长天数</th><th>付款时间</th></tr></thead><tbody>' + orders + '</tbody></table>' +
          '<h3 style="margin-top:16px;">操作日志</h3><table><thead><tr><th>动作</th><th>备注</th><th>时间</th></tr></thead><tbody>' + logs + '</tbody></table>';
      }

      async function createLicense() {
        const payload = {
          plan: document.getElementById('plan').value,
          billing_period: document.getElementById('billingPeriod').value,
          device_limit: Number(document.getElementById('deviceLimit').value || 1),
          amount: Number(document.getElementById('amount').value || 0),
          extend_days: Number(document.getElementById('extendDays').value || 0),
          payment_channel: document.getElementById('paymentChannel').value,
          note: document.getElementById('note').value,
        };
        const data = await request('/admin/licenses/create', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
        alert('已创建授权码：' + data.license_key);
        await loadData();
      }

      async function renewLicense(licenseKey) {
        const days = prompt('请输入续费天数（30 / 90 / 365）', '30');
        if (!days) return;
        await request('/admin/licenses/renew', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ license_key: licenseKey, extend_days: Number(days), note: '后台手动续费' }) });
        alert('续费成功');
        await loadData();
        if (state.detail?.license?.license_key === licenseKey) await loadDetail(licenseKey);
      }

      async function revokeLicense(licenseKey) {
        if (!confirm('确认作废该授权码？')) return;
        await request('/admin/licenses/revoke', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ license_key: licenseKey, note: '后台手动作废' }) });
        alert('已作废');
        await loadData();
        if (state.detail?.license?.license_key === licenseKey) await loadDetail(licenseKey);
      }

      async function removeDevice(licenseKey, deviceId) {
        if (!confirm('确认解绑该设备？')) return;
        await request('/admin/licenses/remove-device', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ license_key: licenseKey, device_id: deviceId }) });
        alert('设备已解绑');
        await loadDetail(licenseKey);
        await loadData();
      }

      document.getElementById('refreshBtn').addEventListener('click', () => void Promise.all([loadData(), loadQuotas(), loadAiConfig()]));
      document.getElementById('saveQuotasBtn').addEventListener('click', () => void saveQuotas());
      saveAiConfigBtn.addEventListener('click', () => void saveAiConfig());
      testAiConfigBtn.addEventListener('click', () => void testAiConfig());
      document.getElementById('createBtn').addEventListener('click', () => void createLicense());
      searchInput.addEventListener('input', renderLicenses);
      document.addEventListener('click', (event) => {
        const target = event.target;
        if (!(target instanceof HTMLElement)) return;
        const action = target.getAttribute('data-action');
        if (!action) return;
        const licenseKey = target.getAttribute('data-license-key') || '';
        const deviceId = target.getAttribute('data-device-id') || '';
        if (action === 'detail') void loadDetail(licenseKey);
        if (action === 'renew') void renewLicense(licenseKey);
        if (action === 'revoke') void revokeLicense(licenseKey);
        if (action === 'remove-device') void removeDevice(licenseKey, deviceId);
      });
      Promise.all([loadData(), loadQuotas(), loadAiConfig()]).catch((error) => {
        document.body.innerHTML = '<div class="wrap"><div class="panel">加载失败：' + error.message + '</div></div>';
      });
    </script>
  </body>
</html>`;
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    const path = url.pathname;

    if (request.method === 'OPTIONS') return noContent();
    if (path === '/healthz') return jsonResponse({ ok: true, app: env.APP_NAME || 'Telegram AI 自动获客系统', time: new Date().toISOString() });

    if (path === '/api/license/activate') return handleActivate(request, env);
    if (path === '/api/license/refresh') return handleRefresh(request, env);
    if (path === '/api/license/free-quota') return handleFreeQuota(env);
    if (path === '/api/license/deactivate-device') return handleDeactivateDevice(request, env);
    if (path === '/api/ai/chat' || path === '/ai/chat') return handleAiChat(request, env);
    if (path === '/api/ai/usage' || path === '/ai/usage') return handleAiUsage(request, env);

    if (path.startsWith('/admin')) {
      if (!checkBasicAuth(request, env)) return unauthorized();
      await ensureDefaultPlanQuotas(env);
      if (path === '/admin') return htmlResponse(renderAdminPage(env.APP_NAME || 'Telegram AI 自动获客系统', request.headers.get('Authorization') || ''));
      if (path === '/admin/data') return handleAdminData(env);
      if (path === '/admin/ai-config/test') return handleAdminAiConfigTest(request, env);
      if (path === '/admin/ai-config') return handleAdminAiConfig(request, env);
      if (path === '/admin/plan-quotas') return handleAdminPlanQuotas(request, env);
      if (path === '/admin/license-detail') return handleAdminLicenseDetail(request, env);
      if (path === '/admin/licenses/create' && request.method === 'POST') return handleAdminCreate(request, env);
      if (path === '/admin/licenses/renew' && request.method === 'POST') return handleAdminRenew(request, env);
      if (path === '/admin/licenses/revoke' && request.method === 'POST') return handleAdminRevoke(request, env);
      if (path === '/admin/licenses/remove-device' && request.method === 'POST') return handleAdminRemoveDevice(request, env);
      return jsonResponse({ ok: false, message: 'not_found' }, { status: 404 });
    }

    return jsonResponse({ ok: false, message: 'not_found' }, { status: 404 });
  },
};
