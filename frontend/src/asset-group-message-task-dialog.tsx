import { type CSSProperties, type KeyboardEvent, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import {
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogSurface,
  DialogTitle,
  DrawerBody,
  DrawerFooter,
  DrawerHeader,
  DrawerHeaderTitle,
  Dropdown,
  Input,
  Option,
  InlineDrawer,
  Select,
  SpinButton,
  Tab,
  TabList,
  Textarea,
  Tooltip,
} from "@fluentui/react-components";
import { Toolbar, ToolbarButton } from "@fluentui/react-toolbar";
import { AddRegular, ArrowDownRegular, ArrowForwardRegular, ArrowResetRegular, ArrowSyncRegular, ArrowUpRegular, BotRegular, ChatRegular, DeleteRegular, DocumentRegular, QuestionCircle16Regular } from "@fluentui/react-icons";
import { useI18n } from "./i18n";
import { localizeGroupMessageRecordReason, type GroupMessageRecord } from "./group-message-task-dialog";
import { AssetMessageResults, type AssetMessageResult } from "./asset-message-results";
import { GROUP_POLICY_OPTIONS as MANUAL_POLICY_OPTIONS } from "./shared-group-policies";
import { localRecordTime, preparationRetries, recordFollowUps } from "./asset-record-followup";
import type { TgResourceCategory } from "./tg-resource-types";

type AccountGroup = { id: number; name: string };
type KnowledgeBase = { id: number; name: string; is_default?: boolean | number };
type RestrictedGroup = {
  group_link: string;
  group_name: string;
  restricted_account_count: number;
  available_account_count: number;
};
type TargetPreview = {
  items: PreviewTarget[];
  account_count: number;
  restricted_groups: RestrictedGroup[];
  fromTask?: boolean;
};
type PreviewTarget = {
  tg_resource_id?: number | null;
  group_link: string;
  display_link?: string;
  group_name?: string;
  member_count?: number;
  availability?: string;
  send_exclusion_reason?: string;
  resource_tags?: ResourceTag[];
  manual_policies?: ManualPolicy[];
  candidate_account_ids?: number[];
  send_count?: number;
  failed_count?: number;
  skipped_count?: number;
  status?: string;
  next_send_at?: string | null;
  blocked_reason?: string;
  blocked_reason_code?: string;
  error_message?: string;
};
type Attachment = { path: string; name: string; mime_type: string; size: number };
type Translate = (key: string, params?: Record<string, string | number>) => string;
type AssetDialogTab = "config" | "records" | "results";
type SavedGroupList = { id: number; name: string; mode: "fixed" | "dynamic"; total: number };
type AssetSendStatus = "success" | "failed" | "skipped" | "pending";
type AssetRecordFilter = "all" | "unassigned" | "uncertain" | "edit_incomplete" | AssetSendStatus | "retry" | "ended" | "recovered" | "history";
type ManualPolicy = NonNullable<GroupMessageRecord["manual_policies"]>[number];

function manualPolicyLabel(ruleKey: string): string {
  return MANUAL_POLICY_OPTIONS.find(([key]) => key === ruleKey)?.[1] || "其他限制";
}

function manualPolicyActionLabel(action: string): string {
  if (action === "exclude") return "建议排除";
  if (action === "fallback") return "建议兼容素材";
  if (action === "cooldown") return "建议等待";
  return "仅提示";
}

function manualPolicySummary(policy: ManualPolicy): string {
  const params = policy.params || {};
  let parameter = "";
  if (policy.rule_key === "content.text_length" && Number(params.max_chars) > 0) parameter = ` ≤ ${Number(params.max_chars)} 字`;
  if (policy.rule_key === "frequency.rate" && Number(params.max_per_hour) > 0) parameter = ` ≤ ${Number(params.max_per_hour)} 次/小时`;
  if (policy.rule_key === "account.new_member" && Number(params.min_join_hours) > 0) parameter = ` ≥ 入群 ${Number(params.min_join_hours)} 小时`;
  const scope = policy.account_id ? `账号 #${policy.account_id}` : "群级";
  return `${manualPolicyLabel(policy.rule_key)}${parameter} · ${scope} · ${manualPolicyActionLabel(policy.action)}`;
}

function manualPolicyParameterLabel(ruleKey: string): string {
  if (ruleKey === "content.text_length") return "最大字符数";
  if (ruleKey === "frequency.rate") return "每小时最多发送次数";
  if (ruleKey === "account.new_member") return "入群满多少小时后可发送";
  return "限制参数";
}

function manualPolicyParams(ruleKey: string, value: string): Record<string, number> {
  const amount = positiveInt(value, 0);
  if (ruleKey === "content.text_length" && amount > 0) return { max_chars: amount };
  if (ruleKey === "frequency.rate" && amount > 0) return { max_per_hour: amount };
  if (ruleKey === "account.new_member" && amount > 0) return { min_join_hours: amount };
  return {};
}
type ChatPreviewMessage = {
  id?: number | string | null;
  text: string;
  sender_name?: string;
  sender_id?: string | number | null;
  avatar_url?: string;
  date?: string;
  outgoing?: boolean;
  has_media?: boolean;
};
type ChatPreviewResult = {
  tg_resource_id?: number | null;
  items: ChatPreviewMessage[];
  total: number;
  account_id?: number | null;
  account_label?: string;
  group_name?: string;
  message?: string;
  stage?: string;
  stages?: ChatPreviewStage[];
  group_metadata?: GroupMetadata | null;
  resource_tags?: ResourceTag[];
  metadata_warning?: string;
  metadata_warning_code?: string;
};
type GroupMetadata = {
  send_exclusion_reason?: string;
  resource_id?: number | null;
  group_name?: string;
  kind?: string;
  member_count?: number;
  availability?: string;
  can_send_messages?: boolean | null;
  send_permission_status?: string;
  send_permission_scope?: string;
  slow_mode_seconds?: number;
  send_permission_reason?: string;
  last_checked_at?: string;
};
type ResourceTag = Pick<TgResourceCategory, "id" | "name" | "color" | "is_system">;
type AiTagSuggestion = {
  name: string;
  kind: "existing" | "new";
  tag_id?: number | null;
};
type GroupAdProfile = {
  style: string;
  tone: string;
  topics: string[];
  ad_tolerance: string;
  activity_level: string;
  summary: string;
};
function parseGroupAdProfile(value: unknown): GroupAdProfile | null {
  const profile = value && typeof value === "object" ? value as Record<string, unknown> : null;
  const topics = Array.isArray(profile?.topics)
    ? profile.topics.filter((topic): topic is string => typeof topic === "string" && Boolean(topic.trim()))
    : [];
  const style = typeof profile?.style === "string" ? profile.style.trim() : "";
  const tone = typeof profile?.tone === "string" ? profile.tone.trim() : "";
  const adTolerance = typeof profile?.ad_tolerance === "string" ? profile.ad_tolerance.trim() : "";
  const activityLevel = typeof profile?.activity_level === "string" ? profile.activity_level.trim() : "";
  const summary = typeof profile?.summary === "string" ? profile.summary.trim() : "";
  return topics.length && style && tone && adTolerance && activityLevel && summary
    ? { style, tone, topics, ad_tolerance: adTolerance, activity_level: activityLevel, summary }
    : null;
}
type ChatPreviewStage = {
  key: string;
  status: "active" | "done" | "failed" | "skipped" | string;
  message: string;
  account_id?: number | null;
};

const TARGET_PAGE_SIZE = 25;
const RECORD_PAGE_SIZE = 8;
const SPEED_PROFILES = {
  safe: { label: "稳妥", cap: 5, batchInterval: 120, accountInterval: 120, repeatInterval: 3600 },
  balanced: { label: "均衡", cap: 10, batchInterval: 60, accountInterval: 60, repeatInterval: 1800 },
  fast: { label: "快速", cap: 20, batchInterval: 30, accountInterval: 30, repeatInterval: 900 },
} as const;

export type AssetGroupMessageTaskPayload = {
  id?: number;
  name: string;
  description: string;
  account_group_ids: number[];
  selected_group_links?: string[];
  follow_entire_list?: boolean;
  source_result_task_id?: number;
  group_results?: AssetMessageResult[];
  targets?: PreviewTarget[];
  restricted_groups?: RestrictedGroup[];
  asset_group_message_config: {
    group_list_id?: number | null;
    current_period?: number;
    execution_mode?: "goal" | "one_pass";
    target_scope?: {group_link:string}[] | null;
    account_group_ids: number[];
    target_statuses: string[];
    exclude_unsendable?: boolean;
    tag_ids: number[];
    min_member_count: number;
    max_member_count: number;
    synced_within_days: number;
    batch_size: number;
    batch_interval_seconds: number;
    total_success_target: number;
    per_group_send_limit: number;
    unlimited_per_group: boolean;
    repeat_interval_seconds: number;
    account_interval_seconds: number;
    delivery_check_delay_seconds: number;
    per_account_send_limit: number;
    end_condition: "success_total" | "per_group_complete";
    recurring_target_strategy: "repeat_interval" | "prefer_unseen";
    speed_profile: "safe" | "balanced" | "fast" | "custom";
    network_failure_strategy: "rotate_known_healthy" | "cooldown";
    network_switch_limit: number;
    network_health_max_age_minutes: number;
    transient_retry_limit: number;
  };
  group_message_config: {
    delivery_mode: "direct" | "forward" | "inline";
    greeting_enabled: boolean;
    greeting_text: string;
    greeting_delay_seconds: number;
    forward_message_url: string;
    inline_bot_username: string;
    inline_query: string;
    inline_result_index: number;
    template_mode: "rotation" | "ai";
    templates: string[];
    ai_prompt: string;
    schedule_mode: "immediate" | "scheduled" | "recurring";
    scheduled_at: string;
    recurring_minutes: number;
    active_window_start: string;
    active_window_end: string;
    enable_group_profile: boolean;
    enable_dm_reply: boolean;
    dm_reply_mode: "manual" | "ai";
    ai_knowledge_base_source: string;
    ai_knowledge_base_id: number | null;
    ai_knowledge_base: string;
    attachment: Attachment | null;
  };
  status: string;
};

type Props = {
  open: boolean;
  apiBase: string;
  accountGroups: AccountGroup[];
  knowledgeBases: KnowledgeBase[];
  editingTask?: Partial<AssetGroupMessageTaskPayload> | null;
  records?: GroupMessageRecord[];
  saving?: boolean;
  starting?: boolean;
  restarting?: boolean;
  statusChanging?: boolean;
  activeTab?: AssetDialogTab;
  onReuseConfirmed?: (links: string[]) => void;
  onClose: () => void;
  onSave: (payload: AssetGroupMessageTaskPayload, nextStatus: "draft" | "running" | "restart") => Promise<{ ok: boolean; id?: number }>;
  onSetStatus?: (taskId: number, status: "running" | "stopped") => Promise<void>;
  onTabChange?: (tab: AssetDialogTab) => void;
  onRefreshRecords?: () => Promise<void>;
};

const DEFAULT_PAYLOAD: AssetGroupMessageTaskPayload = {
  name: "",
  description: "",
  account_group_ids: [],
  asset_group_message_config: {
    account_group_ids: [],
    target_statuses: [],
    exclude_unsendable: false,
    tag_ids: [],
    min_member_count: 0,
    max_member_count: 0,
    synced_within_days: 0,
    batch_size: 5,
    batch_interval_seconds: 120,
    total_success_target: 100,
    per_group_send_limit: 1,
    unlimited_per_group: false,
    repeat_interval_seconds: 3600,
    account_interval_seconds: 120,
    delivery_check_delay_seconds: 5,
    per_account_send_limit: 0,
    end_condition: "success_total",
    recurring_target_strategy: "repeat_interval",
    speed_profile: "safe",
    network_failure_strategy: "rotate_known_healthy",
    network_switch_limit: 3,
    network_health_max_age_minutes: 1440,
    transient_retry_limit: 3,
  },
  group_message_config: {
    delivery_mode: "direct",
    greeting_enabled: false,
    greeting_text: "",
    greeting_delay_seconds: 5,
    forward_message_url: "",
    inline_bot_username: "",
    inline_query: "",
    inline_result_index: 1,
    template_mode: "rotation",
    templates: ["大家好，欢迎了解 {task_name}"],
    ai_prompt: "请生成一条适合发送到 Telegram 群的自然营销消息。",
    schedule_mode: "immediate",
    scheduled_at: "",
    recurring_minutes: 60,
    active_window_start: "09:00",
    active_window_end: "22:00",
    enable_group_profile: false,
    enable_dm_reply: false,
    dm_reply_mode: "manual",
    ai_knowledge_base_source: "default",
    ai_knowledge_base_id: null,
    ai_knowledge_base: "",
    attachment: null,
  },
  status: "draft",
};

function positiveInt(value: unknown, fallback: number): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed >= 0 ? Math.floor(parsed) : fallback;
}

function idList(value: unknown): number[] {
  const raw = Array.isArray(value) ? value : [];
  return Array.from(new Set(raw.map((item) => Number(item)).filter((item) => Number.isFinite(item) && item > 0).map((item) => Math.floor(item))));
}

function templateList(value: unknown): string[] {
  if (Array.isArray(value)) {
    const items = value.filter((item): item is string => typeof item === "string");
    return items.length > 0 ? items : [""];
  }
  const legacyItems = String(value || "").split(/\n+/).map((item) => item.trim()).filter(Boolean);
  return legacyItems.length > 0 ? legacyItems : [""];
}

function feedbackText(value: unknown, fallback: string): string {
  if (typeof value === "string" && value.trim()) return value;
  if (value == null) return fallback;
  try {
    const serialized = JSON.stringify(value);
    return serialized && serialized !== "{}" ? serialized : fallback;
  } catch {
    return fallback;
  }
}

function resourceTagApiError(data: unknown, fallback: string, t: Translate): string {
  if (data && typeof data === "object") {
    const payload = data as Record<string, unknown>;
    const errorKeyByCode: Record<string, string> = {
      TAG_NAME_REQUIRED: "assetGroupMessageDrawer.tagNameRequired",
      TAG_NAME_RESERVED: "assetGroupMessageDrawer.tagNameReserved",
      TAG_NAME_EXISTS: "assetGroupMessageDrawer.tagNameExists",
      TAG_NAME_TOO_LONG: "assetGroupMessageDrawer.tagNameTooLong",
      TAG_COLOR_INVALID: "assetGroupMessageDrawer.tagColorInvalid",
      TAG_ID_INVALID: "assetGroupMessageDrawer.tagIdInvalid",
      TAG_LIMIT_EXCEEDED: "assetGroupMessageDrawer.tagLimitExceeded",
      TAG_NOT_FOUND: "assetGroupMessageDrawer.tagMissing",
      RESOURCE_NOT_FOUND: "assetGroupMessageDrawer.resourceMissing",
    };
    const key = errorKeyByCode[String(payload.error_code || "")];
    if (key) return t(key);
    return feedbackText(payload.message ?? payload.detail, fallback);
  }
  return feedbackText(data, fallback);
}

function statusClassName(value: string | undefined): string {
  const normalized = (value || "unknown").toLowerCase().replace(/[^a-z0-9_-]+/g, "-");
  return `asset-gmt-target-status-${normalized || "unknown"}`;
}

function resourceTagList(value: unknown): ResourceTag[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (!item || typeof item !== "object") return [];
    const raw = item as Record<string, unknown>;
    const id = Number(raw.id);
    if (!Number.isFinite(id) || id <= 0) return [];
    return [{
      id,
      name: String(raw.name || ""),
      color: String(raw.color || "#0F6CBD"),
      is_system: Boolean(raw.is_system),
    }];
  });
}

function aiTagSuggestionList(value: unknown): AiTagSuggestion[] | null {
  if (!Array.isArray(value)) return null;
  return value.slice(0, 3).map((item) => {
    if (!item || typeof item !== "object") throw new TypeError("invalid suggestion");
    const raw = item as Record<string, unknown>;
    const name = typeof raw.name === "string" ? raw.name.trim() : "";
    const kind = raw.kind === "existing" ? "existing" : raw.kind === "new" ? "new" : null;
    const tagId = Number(raw.tag_id || 0);
    if (!name || !kind || (kind === "existing" && (!Number.isInteger(tagId) || tagId <= 0))) {
      throw new TypeError("invalid suggestion");
    }
    return { name, kind, tag_id: kind === "existing" ? tagId : null };
  });
}

function aiTagSuggestionKey(suggestion: AiTagSuggestion): string {
  return suggestion.kind === "existing" ? `existing:${suggestion.tag_id}` : `new:${suggestion.name.toLocaleLowerCase()}`;
}

function samePreviewTarget(left: PreviewTarget | null, right: PreviewTarget): boolean {
  if (!left) return false;
  const leftResourceId = Number(left.tg_resource_id || 0);
  const rightResourceId = Number(right.tg_resource_id || 0);
  return leftResourceId > 0 && rightResourceId > 0
    ? leftResourceId === rightResourceId
    : left.group_link === right.group_link;
}

function translateTargetAvailability(value: string | undefined, t: Translate): string {
  const normalized = (value || "unknown").toLowerCase();
  const map: Record<string, string> = {
    accessible: t("tgResources.accessible"),
    can_send: t("tgResources.canSend"),
    muted: t("tgResources.muted"),
    read_only: t("tgResources.readOnly"),
    paid_only: t("tgResources.paidOnly"),
    not_found: t("tgResources.notFound"),
    invalid: t("tgResources.invalid"),
    unknown: t("tgResources.availabilityUnknown"),
  };
  return map[normalized] || t("tgResources.availabilityUnknown");
}

function normalizeAssetRecordStatus(status: string | undefined): AssetSendStatus {
  const normalized = (status || "").toLowerCase();
  if (normalized === "sent" || normalized === "success") return "success";
  if (normalized === "skipped" || normalized === "skip") return "skipped";
  if (normalized === "failed" || normalized === "fail" || normalized === "error") return "failed";
  return "pending";
}

function assetRecordStatusLabel(status: AssetSendStatus, t: Translate) {
  if (status === "success") return t("groupMessageDialog.recordSuccess");
  if (status === "failed") return t("groupMessageDialog.recordFailed");
  if (status === "skipped") return t("groupMessageDialog.recordSkipped");
  return t("groupMessageDialog.recordPending");
}

function validGreetingDelay(seconds: number) {
  return Number.isInteger(seconds) && seconds >= 1 && seconds <= 3600;
}

function greetingStage(record: GroupMessageRecord) {
  if (record.delivery_status === "greeting_wait") return "待编辑";
  if (record.delivery_status === "greeting_editing") return "编辑中";
  return "";
}

function greetingEditFailed(record: GroupMessageRecord) {
  return record.delivery_status === "edit_failed" || record.delivery_status === "edit_interrupted";
}

function assetRecordSendStatus(record: GroupMessageRecord): AssetSendStatus {
  if (greetingStage(record)) return "pending";
  if (record.delivery_status === "deleted" || greetingEditFailed(record)) return "failed";
  return normalizeAssetRecordStatus(record.status);
}

function assetRecordConfirmation(record: GroupMessageRecord) {
  if (greetingStage(record)) return { label: "—", tone: "neutral", detail: "问候语已发出，正在等待正文编辑完成" };
  if (greetingEditFailed(record)) return { label: "—", tone: "neutral", detail: "正文编辑未完成" };
  if (!String(record.tg_message_id || "").trim()) {
    if (record.delivery_status === "uncertain") {
      return { label: "待核实", tone: "skipped", detail: "未获得消息编号，无法确定是否送达" };
    }
    return { label: "-", tone: "neutral", detail: "" };
  }
  const latestCheck = record.delivery_checks?.[record.delivery_checks.length - 1];
  const normalized = String(latestCheck?.status || record.delivery_status || "").trim().toLowerCase();
  if (normalized === "exists" || normalized === "confirmed") {
    return { label: "已确认", tone: "success", detail: latestCheck?.message || "" };
  }
  if (normalized === "deleted") {
    return { label: "已删除", tone: "failed", detail: latestCheck?.message || "" };
  }
  if (normalized === "unavailable" || normalized === "uncertain") {
    return { label: "无法确认", tone: "skipped", detail: latestCheck?.message || "" };
  }
  return { label: "待确认", tone: "pending", detail: "" };
}

function recordDiagnostics(record: GroupMessageRecord) {
  const times = record.edit_timings;
  const steps: Record<string, string> = { upload: "上传", edit: "提交编辑及回执", complete: "完成", combined: "上传与编辑合计" };
  const ms = (title: string, value?: number) => value != null && Number.isFinite(value) ? title + " " + value + " ms" : "";
  return [
    times?.stage && "阶段：" + (steps[times.stage] || times.stage),
    times?.upload_percent != null && "上传进度 " + times.upload_percent + "%",
    ms("上传", times?.upload_ms),
    times?.edit_started != null && times.total_ms != null && (times.edit_started ? "已调用编辑接口" : "未调用编辑接口"),
    ms("编辑", times?.edit_ms),
    ms("总计", times?.total_ms),
    times?.error_type,
    record.account_hold && "账号：" + record.account_hold,
  ].filter(Boolean).join(" · ");
}

function eligibleForRecheck(row: GroupMessageRecord, taskId?: number) {
  return !!taskId && (row.task_id == null || row.task_id === taskId) && row.id > 0 &&
    (row.status === "failed" || row.status === "sent") && row.delivery_status === "uncertain" &&
    Boolean(String(row.tg_message_id || "").trim());
}

function publicTelegramUsername(value: string | undefined) {
  const link = String(value || "").trim();
  if (!link) return null;
  const usernameMatch = link.match(/^@?([A-Za-z0-9_]{5,32})$/);
  if (usernameMatch) return usernameMatch[1];
  const urlMatch = link.match(/^(?:https?:\/\/)?(?:www\.)?(?:t\.me|telegram\.me)\/([A-Za-z0-9_]{5,32})(?:[/?#].*)?$/i);
  if (urlMatch) return urlMatch[1];
  const tgResolveMatch = link.match(/^tg:\/\/resolve\?(?:[^#]*&)?domain=([A-Za-z0-9_]{5,32})(?:[&#].*)?$/i);
  return tgResolveMatch ? tgResolveMatch[1] : null;
}

function browserTelegramGroupUrl(groupLink: string | undefined) {
  const link = String(groupLink || "").trim();
  if (!link) return null;
  const username = publicTelegramUsername(link);
  if (username) return `https://t.me/${username}`;
  const telegramUrlMatch = link.match(/^(?:https?:\/\/)?(?:www\.)?(?:t\.me|telegram\.me)\/(.+)$/i);
  if (!telegramUrlMatch) return null;
  const path = telegramUrlMatch[1].replace(/^\/+/, "");
  return path ? `https://t.me/${path}` : null;
}

function bestRecordGroupCopyText(record: GroupMessageRecord) {
  const groupLink = String(record.group_link || "").trim();
  const groupName = String(record.group_name || "").trim();
  const browserLink = browserTelegramGroupUrl(groupLink) || browserTelegramGroupUrl(groupName);
  if (browserLink) return browserLink;
  if (groupLink && !groupLink.toLowerCase().startsWith("tg://")) return groupLink;
  return groupName;
}

function publicTelegramMessageUrl(groupLink: string | undefined, messageId: string | undefined) {
  const id = String(messageId || "").trim();
  if (!id) return null;
  const username = publicTelegramUsername(groupLink);
  if (!username) return null;
  return `https://t.me/${username}/${encodeURIComponent(id)}`;
}

function formatChatPreviewTime(value: string | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", { hour12: false });
}

function chatAvatarSeed(message: ChatPreviewMessage): string {
  const senderName = String(message.sender_name || "").trim();
  const senderId = String(message.sender_id || "").trim();
  return senderName || senderId || "unknown";
}

function chatAvatarInitials(message: ChatPreviewMessage): string {
  const seed = chatAvatarSeed(message);
  const normalized = seed.replace(/^@+/, "").trim();
  const latinParts = normalized.match(/[A-Za-z0-9]+/g) || [];
  if (latinParts.length >= 2) return `${latinParts[0]?.[0] || ""}${latinParts[1]?.[0] || ""}`.toUpperCase() || "?";
  if (latinParts.length === 1) return latinParts[0].slice(0, 2).toUpperCase();
  return Array.from(normalized).slice(0, 2).join("") || "?";
}

function chatAvatarStyle(message: ChatPreviewMessage): CSSProperties {
  const palette = ["#2563eb", "#7c3aed", "#db2777", "#ea580c", "#0f766e", "#16a34a", "#4f46e5", "#0891b2"];
  const seed = chatAvatarSeed(message);
  const hash = Array.from(seed).reduce((sum, char) => sum + char.charCodeAt(0), 0);
  return { backgroundColor: palette[hash % palette.length] || palette[0] };
}

function isInteractivePreviewTarget(value: EventTarget | null): boolean {
  return value instanceof HTMLElement && Boolean(value.closest("button,input,select,textarea,a,[role='button'],[role='checkbox']"));
}

function noCandidate(group: RestrictedGroup) {
  return group.available_account_count === 0;
}

// Keep the execution snapshot intact for progress and history. Only the
// editable preview drops groups with no remaining candidate.
function previewFromTask(targets: PreviewTarget[] = [], restricted: RestrictedGroup[] = []): TargetPreview | null {
  if (!targets.length && !restricted.length) return null;
  const unavailable = new Set(restricted.filter(noCandidate).map(group => group.group_link));
  const items = targets.filter(target => target?.group_link && !unavailable.has(target.group_link));
  const accountIds = new Set(items.flatMap(item => idList(item.candidate_account_ids)));
  return { items, account_count: accountIds.size, restricted_groups: restricted, fromTask: true };
}

function RestrictedAccountNotice({ groups }: { groups?: RestrictedGroup[] }) {
  if (!groups?.length) return null;
  const unavailable = groups.filter(noCandidate);
  const partial = groups.filter(group => group.available_account_count > 0);
  return (
    <details className="asset-gmt-check-notice asset-gmt-exclusion-details">
      <summary aria-live="polite">
        {groups.length} 个群有账号被禁言或受限，已从对应群的候选中排除。
        {unavailable.length > 0 && (
          <strong>其中 {unavailable.length} 个群无可用账号，请核实权限或补充有发言权限的账号后重新加载。</strong>
        )}
      </summary>
      <ul>
        {[...unavailable, ...partial].map(group => (
          <li key={group.group_link}>
            <span title={[group.group_name, group.group_link].filter(Boolean).join("\n")}>{group.group_name || group.group_link}</span>
            <span>受限 {group.restricted_account_count} 个 · {group.available_account_count ? `可用 ${group.available_account_count} 个` : "无可用账号"}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

function SectionHeader({ title, actions }: { title: string; actions?: ReactNode }) {
  return (
    <div className="asset-gmt-section-head">
      <h3>{title}</h3>
      {actions && <div className="asset-gmt-section-actions">{actions}</div>}
    </div>
  );
}

function Field({ label, hint, tooltip, full, compact, children }: { label: string; hint?: string; tooltip?: string; full?: boolean; compact?: boolean; children: ReactNode }) {
  const className = ["asset-gmt-field", full && "asset-gmt-field-full", compact && "asset-gmt-field-compact"].filter(Boolean).join(" ");
  return (
    <label className={className}>
      <span className="asset-gmt-field-label">
        <span>{label}</span>
        {tooltip && (
          <Tooltip content={tooltip} relationship="description">
            <span className="asset-gmt-field-help" role="img" tabIndex={0} aria-label={`${label}说明`}>
              <QuestionCircle16Regular />
            </span>
          </Tooltip>
        )}
      </span>
      {children}
      {hint && <em>{hint}</em>}
    </label>
  );
}



export function AssetGroupMessageTaskDialog({ open, apiBase, accountGroups, knowledgeBases, editingTask, records = [], saving, starting, restarting, statusChanging, activeTab: externalActiveTab, onClose, onSave, onSetStatus, onTabChange, onRefreshRecords, onReuseConfirmed }: Props) {
  const { language, t } = useI18n();
  const [draft, setDraft] = useState<AssetGroupMessageTaskPayload>(DEFAULT_PAYLOAD);
  const [greetingDelay, setGreetingDelay] = useState<number | null>(DEFAULT_PAYLOAD.group_message_config.greeting_delay_seconds);
  const [templateDrafts, setTemplateDrafts] = useState<string[]>(DEFAULT_PAYLOAD.group_message_config.templates);
  const [tagText, setTagText] = useState("");
  const [savedLists, setSavedLists] = useState<SavedGroupList[]>([]);
  const [listWarning, setListWarning] = useState("");
  const [followList, setFollowList] = useState(false);
  const [sourceChanged, setSourceChanged] = useState(false);
  const [keepSelection, setKeepSelection] = useState(false);
  const groupResults = editingTask?.group_results ?? [];
  const listId = draft.asset_group_message_config.group_list_id || 0;
  const seed = editingTask?.source_result_task_id;
  const activeList = savedLists.find(item => item.id === listId);
  const onePass = draft.asset_group_message_config.execution_mode === "one_pass";
  const previewSequence = useRef(0);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [preview, setPreview] = useState<TargetPreview | null>(null);
  const [selectedTargetLinks, setSelectedTargetLinks] = useState<Set<string>>(new Set());
  const [targetPage, setTargetPage] = useState(1);
  const [selectedAttachment, setSelectedAttachment] = useState<Attachment | null>(null);
  const [attachmentUploading, setAttachmentUploading] = useState(false);
  const [internalActiveTab, setInternalActiveTab] = useState<AssetDialogTab>("config");
  const activeTab = externalActiveTab ?? internalActiveTab;
  const [recordFilter, setRecordFilter] = useState<AssetRecordFilter>("all");
  const [recordPage, setRecordPage] = useState(1);
  const [policyRecord, setPolicyRecord] = useState<GroupMessageRecord | null>(null);
  const [policyRuleKey, setPolicyRuleKey] = useState("content.photo");
  const [policyScope, setPolicyScope] = useState<"group" | "account">("group");
  const [policyAction, setPolicyAction] = useState("warn");
  const [policyParameter, setPolicyParameter] = useState("");
  const [policyNote, setPolicyNote] = useState("");
  const [policyExpiresAt, setPolicyExpiresAt] = useState("");
  const [policySaving, setPolicySaving] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [copyNotice, setCopyNotice] = useState<{ text: string; tone: "success" | "error" } | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [checkingId, setCheckingId] = useState<number | null>(null);
  const [checkNotice, setCheckNotice] = useState("");
  const checkRequest = useRef<AbortController | null>(null);
  useEffect(() => {
    setCheckingId(null);
    setCheckNotice("");
    return () => {
      checkRequest.current?.abort();
      checkRequest.current = null;
    };
  }, [open, editingTask?.id]);
  const [chatDrawerOpen, setChatDrawerOpen] = useState(false);
  const [chatTarget, setChatTarget] = useState<PreviewTarget | null>(null);
  const [chatPreview, setChatPreview] = useState<ChatPreviewResult | null>(null);
  const [chatPreviewLoading, setChatPreviewLoading] = useState(false);
  const [chatPreviewError, setChatPreviewError] = useState("");
  const [chatPreviewStages, setChatPreviewStages] = useState<ChatPreviewStage[]>([]);
  const [resourceTagOptions, setResourceTagOptions] = useState<TgResourceCategory[]>([]);
  const [resourceTagOptionsReady, setResourceTagOptionsReady] = useState(false);
  const [resourceTags, setResourceTags] = useState<ResourceTag[]>([]);
  const [selectedResourceTagIds, setSelectedResourceTagIds] = useState<number[]>([]);
  const [resourceTagsReady, setResourceTagsReady] = useState(false);
  const [resourceTagsLoading, setResourceTagsLoading] = useState(false);
  const [resourceTagsSaving, setResourceTagsSaving] = useState(false);
  const [resourceTagFeedback, setResourceTagFeedback] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const [quickTagName, setQuickTagName] = useState("");
  const [quickTagCreating, setQuickTagCreating] = useState(false);
  const [aiTagPanelOpen, setAiTagPanelOpen] = useState(false);
  const [aiTagSuggestions, setAiTagSuggestions] = useState<AiTagSuggestion[]>([]);
  const [selectedAiTagKeys, setSelectedAiTagKeys] = useState<Set<string>>(new Set());
  const [aiTagAnalyzing, setAiTagAnalyzing] = useState(false);
  const [aiTagApplying, setAiTagApplying] = useState(false);
  const [aiTagError, setAiTagError] = useState("");
  const [drawerAdPrompt, setDrawerAdPrompt] = useState("");
  const [drawerAdProfile, setDrawerAdProfile] = useState<GroupAdProfile | null>(null);
  const [drawerAdMessage, setDrawerAdMessage] = useState("");
  const [drawerProfileLoading, setDrawerProfileLoading] = useState(false);
  const [drawerProfileError, setDrawerProfileError] = useState("");
  const [drawerAdLoading, setDrawerAdLoading] = useState(false);
  const [drawerAdError, setDrawerAdError] = useState("");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const targetSelectAllRef = useRef<HTMLInputElement | null>(null);
  const chatPreviewTriggerRef = useRef<HTMLElement | null>(null);
  const strategyGoalInputRef = useRef<HTMLInputElement | null>(null);
  const copyNoticeTimerRef = useRef<number | null>(null);
  const chatPreviewRequestRef = useRef(0);
  const aiTagRequestRef = useRef(0);
  const drawerAdRequestRef = useRef(0);
  const resourceTagsSavingRef = useRef(false);
  useEffect(() => {
    if (!open) return;
    let active = true;
    fetch(apiBase + "/api/asset-group-lists").then(r => r.json()).then(data => {
      if (active && data?.ok) setSavedLists(data.items);
    }).catch(() => { if (active) setListWarning("名单加载失败，请重新打开任务。"); });
    return () => { active = false; };
  }, [apiBase, open, editingTask?.id]);

  async function saveGroupList(mode: "fixed" | "dynamic", name: string, links: string[]) {
    const response = await fetch(apiBase + "/api/asset-group-lists", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source_task_id: editingTask?.id, name, mode, group_links: links }),
    });
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.message || "保存名单失败");
    setSavedLists(current => [{id: data.id, name, mode, total: data.total}, ...current]);
  }

  const recordViewTaskIdRef = useRef<number | null | undefined>(undefined);

  const taskPreview = useMemo(
    () => previewFromTask(editingTask?.targets ?? [], editingTask?.restricted_groups ?? []),
    [editingTask?.targets, editingTask?.restricted_groups],
  );

  useEffect(() => {
    // Polling may change the task's candidates, but must not replace a manually loaded preview.
    if (open) setPreview(current => current?.fromTask ? taskPreview : current);
  }, [open, taskPreview]);

  useEffect(() => {
    previewSequence.current++;
    setPreviewLoading(false);
    if (!open) {
      recordViewTaskIdRef.current = undefined;
      setPolicyRecord(null);
      setPolicySaving(false);
      chatPreviewRequestRef.current += 1;
      aiTagRequestRef.current += 1;
      drawerAdRequestRef.current += 1;
      setChatPreviewLoading(false);
      setAiTagAnalyzing(false);
      setAiTagApplying(false);
      setDrawerProfileLoading(false);
      setDrawerAdLoading(false);
      return;
    }
    const recordViewTaskId = editingTask?.id ?? null;
    const shouldResetRecordView = recordViewTaskIdRef.current === undefined || recordViewTaskIdRef.current !== recordViewTaskId;
    recordViewTaskIdRef.current = recordViewTaskId;
    setSourceChanged(false);
    setKeepSelection(Boolean(editingTask?.targets?.length || editingTask?.asset_group_message_config?.target_scope));
    setListWarning("");
    setFollowList(Boolean(editingTask?.asset_group_message_config?.group_list_id && !editingTask.asset_group_message_config.target_scope));
    const assetConfig = { ...DEFAULT_PAYLOAD.asset_group_message_config, ...(editingTask?.asset_group_message_config || {}) };
    if (editingTask?.source_result_task_id) {
      assetConfig.execution_mode = "one_pass";
      assetConfig.per_group_send_limit = 1;
      assetConfig.unlimited_per_group = false;
      assetConfig.end_condition = "per_group_complete";
    }
    const accountGroupIds = idList(editingTask?.account_group_ids || assetConfig.account_group_ids);
    assetConfig.account_group_ids = accountGroupIds;
    assetConfig.tag_ids = idList(assetConfig.tag_ids);
    assetConfig.unlimited_per_group = Boolean(assetConfig.unlimited_per_group);
    if (assetConfig.unlimited_per_group) {
      assetConfig.per_group_send_limit = 0;
    }
    const groupConfig = { ...DEFAULT_PAYLOAD.group_message_config, ...(editingTask?.group_message_config || {}) };
    groupConfig.enable_group_profile = Boolean(groupConfig.enable_group_profile);
    groupConfig.greeting_enabled = Boolean(groupConfig.greeting_enabled);
    groupConfig.greeting_text = (groupConfig.greeting_text || "").replace(/[\r\n]+/g, " ");
    setGreetingDelay(groupConfig.greeting_delay_seconds);
    setDraft({ ...DEFAULT_PAYLOAD, ...editingTask, account_group_ids: accountGroupIds, asset_group_message_config: assetConfig, group_message_config: groupConfig } as AssetGroupMessageTaskPayload);
    setTemplateDrafts(templateList(groupConfig.templates));
    setTagText(assetConfig.tag_ids.join(","));
    setPreview(taskPreview);
    const originalScope = editingTask?.targets?.length ? editingTask.targets : assetConfig.target_scope;
    setSelectedTargetLinks(new Set(originalScope?.map(t => t?.group_link).filter(Boolean) ?? []));
    setTargetPage(1);
    const savedAttachment = groupConfig.attachment;
    setSelectedAttachment(savedAttachment && typeof savedAttachment === "object" && savedAttachment.path ? savedAttachment as Attachment : null);
    setAttachmentUploading(false);
    setInternalActiveTab("config");
    if (shouldResetRecordView) {
      setRecordFilter("all");
      setRecordPage(1);
    }
    setFeedback("");
    setCopyNotice(null);
    chatPreviewRequestRef.current += 1;
    aiTagRequestRef.current += 1;
    drawerAdRequestRef.current += 1;
    setChatDrawerOpen(false);
    setChatTarget(null);
    setChatPreview(null);
    setChatPreviewError("");
    setChatPreviewStages([]);
    setResourceTagOptions([]);
    setResourceTagOptionsReady(false);
    setResourceTags([]);
    setSelectedResourceTagIds([]);
    setResourceTagsReady(false);
    setResourceTagsLoading(false);
    setResourceTagsSaving(false);
    resourceTagsSavingRef.current = false;
    setResourceTagFeedback(null);
    setQuickTagName("");
    setQuickTagCreating(false);
    setAiTagPanelOpen(false);
    setAiTagSuggestions([]);
    setSelectedAiTagKeys(new Set());
    setAiTagAnalyzing(false);
    setAiTagApplying(false);
    setAiTagError("");
    setDrawerAdPrompt("");
    setDrawerAdProfile(null);
    setDrawerAdMessage("");
    setDrawerProfileLoading(false);
    setDrawerProfileError("");
    setDrawerAdLoading(false);
    setDrawerAdError("");
    setPolicyRecord(null);
    setPolicySaving(false);
  // Polling updates the summary, never reinitializes a user's unfinished configuration.
  }, [open, editingTask?.id, editingTask?.source_result_task_id, !!editingTask?.targets]);

  useEffect(() => () => {
    if (copyNoticeTimerRef.current !== null) {
      window.clearTimeout(copyNoticeTimerRef.current);
    }
  }, []);

  useEffect(() => {
    if (!editingTask?.id && activeTab !== "config") {
      setInternalActiveTab("config");
      onTabChange?.("config");
    }
  }, [activeTab, editingTask?.id, onTabChange]);

  const selectedGroupNames = useMemo(() => {
    const selected = new Set(draft.account_group_ids);
    return accountGroups.filter((group) => selected.has(group.id)).map((group) => group.name);
  }, [accountGroups, draft.account_group_ids]);

  function updateAssetConfig(patch: Partial<AssetGroupMessageTaskPayload["asset_group_message_config"]>) {
    setDraft((current) => {
      const assetConfig = { ...current.asset_group_message_config, ...patch };
      return { ...current, account_group_ids: assetConfig.account_group_ids, asset_group_message_config: assetConfig };
    });
  }

  function applySpeedProfile(profileKey: keyof typeof SPEED_PROFILES) {
    const profile = SPEED_PROFILES[profileKey];
    updateAssetConfig({
      speed_profile: profileKey,
      batch_size: Math.max(1, Math.min(selectedLoadedTargetCount || profile.cap, selectedTargetAccountCount || profile.cap, profile.cap)),
      batch_interval_seconds: profile.batchInterval,
      account_interval_seconds: profile.accountInterval,
      repeat_interval_seconds: profile.repeatInterval,
    });
  }

  function updateAdvancedAssetConfig(patch: Partial<AssetGroupMessageTaskPayload["asset_group_message_config"]>) {
    updateAssetConfig({ ...patch, speed_profile: "custom" });
  }

  function updateGroupConfig(patch: Partial<AssetGroupMessageTaskPayload["group_message_config"]>) {
    setDraft((current) => ({ ...current, group_message_config: { ...current.group_message_config, ...patch } }));
  }

  function updateTemplate(index: number, value: string) {
    setTemplateDrafts((current) => current.map((item, itemIndex) => itemIndex === index ? value : item));
  }

  function addTemplate() {
    setTemplateDrafts((current) => [...current, ""]);
  }

  function removeTemplate(index: number) {
    setTemplateDrafts((current) => current.length <= 1 ? [""] : current.filter((_, itemIndex) => itemIndex !== index));
  }

  function moveTemplate(index: number, direction: -1 | 1) {
    setTemplateDrafts((current) => {
      const nextIndex = index + direction;
      if (nextIndex < 0 || nextIndex >= current.length) return current;
      const next = [...current];
      [next[index], next[nextIndex]] = [next[nextIndex], next[index]];
      return next;
    });
  }

  function payloadForSave(): AssetGroupMessageTaskPayload {
    const tagIds = idList(tagText.split(/[,，\s]+/));
    const templates = templateDrafts.map((item) => item.trim()).filter(Boolean);
    const perGroupLimit = positiveInt(draft.asset_group_message_config.per_group_send_limit, DEFAULT_PAYLOAD.asset_group_message_config.per_group_send_limit);
    const greetingEnabled = draft.group_message_config.delivery_mode === "direct" && draft.group_message_config.greeting_enabled;
    const seconds = greetingDelay ?? 0;
    return {
      ...draft,
      group_results: undefined,
      targets: undefined,
      restricted_groups: undefined,
      follow_entire_list: Boolean(listId && followList),
      selected_group_links: listId && followList ? undefined : preview ? loadedTargetLinks.filter(link => selectedTargetLinks.has(link)) : seed ? editingTask?.selected_group_links : undefined,
      asset_group_message_config: {
        ...draft.asset_group_message_config,
        account_group_ids: draft.account_group_ids,
        tag_ids: tagIds,
        per_group_send_limit: perGroupLimit,
        unlimited_per_group: perGroupLimit === 0,
      },
      group_message_config: {
        ...draft.group_message_config,
        templates,
        attachment: selectedAttachment,
        greeting_enabled: greetingEnabled,
        greeting_text: draft.group_message_config.greeting_text.trim(),
        greeting_delay_seconds: greetingEnabled || validGreetingDelay(seconds) ? seconds : draft.group_message_config.greeting_delay_seconds,
      },
    };
  }

  function showCopyNotice(text: string, tone: "success" | "error" = "success") {
    if (copyNoticeTimerRef.current !== null) {
      window.clearTimeout(copyNoticeTimerRef.current);
    }
    setCopyNotice({ text, tone });
    copyNoticeTimerRef.current = window.setTimeout(() => {
      setCopyNotice(null);
      copyNoticeTimerRef.current = null;
    }, 2200);
  }

  async function copyRecordText(value: string, label: string) {
    const text = value.trim();
    if (!text) {
      showCopyNotice("没有可复制的内容", "error");
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      showCopyNotice(`${label}链接/内容已复制`);
    } catch (exc) {
      showCopyNotice(feedbackText(exc instanceof Error ? exc.message : exc, "复制失败"), "error");
    }
  }

  function handleCopyKeyDown(event: KeyboardEvent<HTMLElement>, value: string, label: string) {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    void copyRecordText(value, label);
  }

  async function handleAttachmentPick(files: FileList | null) {
    if (!files?.length) return;
    const file = Array.from(files)[0];
    if (!file) return;
    if (file.size > 20 * 1024 * 1024) {
      setFeedback("附件不能超过 20 MB");
      return;
    }
    setAttachmentUploading(true);
    setFeedback("");
    try {
      const response = await fetch(`${apiBase}/api/tasks/asset-group-message/attachment`, {
        method: "POST",
        headers: {
          "Content-Type": file.type || "application/octet-stream",
          "X-File-Name": encodeURIComponent(file.name),
        },
        body: file,
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data?.ok || !data?.attachment?.path) {
        throw new Error(feedbackText(data?.message ?? data?.detail, "附件上传失败"));
      }
      setSelectedAttachment(data.attachment as Attachment);
    } catch (exc) {
      setFeedback(feedbackText(exc instanceof Error ? exc.message : exc, "附件上传失败"));
    } finally {
      setAttachmentUploading(false);
    }
  }

  function clearAttachment() {
    setSelectedAttachment(null);
  }

  // Keep the original selection separate so switching the filter off restores
  // manual choices. Every task action uses only the visible intersection.
  const excludeUnsendable = Boolean(draft.asset_group_message_config.exclude_unsendable);
  const noAvailableAccount = preview && !preview.items.length && preview.restricted_groups.some(noCandidate);
  const excludedTargets = useMemo(() => (preview?.items ?? []).filter(item => item.send_exclusion_reason), [preview]);
  const eligibleTargets = useMemo(() => {
    const items = preview?.items ?? [];
    return excludeUnsendable ? items.filter(item => !item.send_exclusion_reason) : items;
  }, [preview, excludeUnsendable]);
  const targetTotalPages = Math.ceil(eligibleTargets.length / TARGET_PAGE_SIZE);
  const currentTargetPage = Math.min(targetPage, Math.max(1, targetTotalPages));
  const targetStart = (currentTargetPage - 1) * TARGET_PAGE_SIZE;
  const paginatedTargets = eligibleTargets.slice(targetStart, targetStart + TARGET_PAGE_SIZE);

  const loadedTargetLinks = useMemo(() => {
    return Array.from(new Set(eligibleTargets.map(item => item.group_link).filter(Boolean)));
  }, [eligibleTargets]);

  const selectedLoadedTargetCount = useMemo(() => {
    return loadedTargetLinks.filter((link) => selectedTargetLinks.has(link)).length;
  }, [loadedTargetLinks, selectedTargetLinks]);

  const selectedTargetAccountCount = useMemo(() => {
    const accountIds = new Set<number>();
    eligibleTargets.forEach((target) => {
      if (!selectedTargetLinks.has(target.group_link)) return;
      idList(target.candidate_account_ids).forEach((accountId) => accountIds.add(accountId));
    });
    return accountIds.size;
  }, [eligibleTargets, selectedTargetLinks]);

  const selectedTargetAccountPairCount = useMemo(() => {
    return eligibleTargets.reduce((count, target) => {
      if (!selectedTargetLinks.has(target.group_link)) return count;
      return count + idList(target.candidate_account_ids).length;
    }, 0);
  }, [eligibleTargets, selectedTargetLinks]);

  const requiredSuccessCount = draft.asset_group_message_config.end_condition === "per_group_complete"
    ? selectedLoadedTargetCount * Math.max(1, draft.asset_group_message_config.per_group_send_limit)
    : Math.max(1, draft.asset_group_message_config.total_success_target);
  const estimatedDurationMinutes = Math.max(1, Math.ceil(
    requiredSuccessCount * Math.max(1, draft.asset_group_message_config.account_interval_seconds) / Math.max(1, selectedTargetAccountCount) / 60,
  ));

  useEffect(() => {
    const profileKey = draft.asset_group_message_config.speed_profile;
    if (profileKey === "custom") return;
    const profile = SPEED_PROFILES[profileKey];
    const recommendedBatchSize = Math.max(1, Math.min(selectedLoadedTargetCount || profile.cap, selectedTargetAccountCount || profile.cap, profile.cap));
    if (draft.asset_group_message_config.batch_size !== recommendedBatchSize) {
      updateAssetConfig({ batch_size: recommendedBatchSize });
    }
  }, [draft.asset_group_message_config.batch_size, draft.asset_group_message_config.speed_profile, selectedLoadedTargetCount, selectedTargetAccountCount]);

  const allLoadedTargetsSelected = loadedTargetLinks.length > 0 && selectedLoadedTargetCount === loadedTargetLinks.length;
  const someLoadedTargetsSelected = selectedLoadedTargetCount > 0 && selectedLoadedTargetCount < loadedTargetLinks.length;

  useEffect(() => {
    if (targetSelectAllRef.current) {
      targetSelectAllRef.current.indeterminate = someLoadedTargetsSelected;
    }
  }, [someLoadedTargetsSelected, loadedTargetLinks.length]);

  function toggleAllLoadedTargets() {
    setFollowList(false);
    setSelectedTargetLinks((current) => {
      const next = new Set(current);
      if (allLoadedTargetsSelected) {
        loadedTargetLinks.forEach((link) => next.delete(link));
      } else {
        loadedTargetLinks.forEach((link) => next.add(link));
      }
      return next;
    });
  }

  const targetRange = {
    start: eligibleTargets.length ? targetStart + 1 : 0,
    end: targetStart + paginatedTargets.length,
  };

  const recordSummary = useMemo(() => {
    const summary = { total: records.length, success: 0, confirmationSuccess: 0, failed: 0, skipped: 0, pending: 0, preflightRetries: 0 };
    records.forEach((record) => {
      const status = assetRecordSendStatus(record);
      summary[status] += 1;
      summary.preflightRetries += preparationRetries(record);
      if (status === "success" && assetRecordConfirmation(record).tone === "success") {
        summary.confirmationSuccess += 1;
      }
    });
    return summary;
  }, [records]);

  const targetProgress = useMemo(() => {
    const targets = Array.isArray(editingTask?.targets) ? editingTask.targets : [];
    const success = targets.reduce((sum, target) => sum + positiveInt(target.send_count, 0), 0);
    const completedTargets = targets.filter((target) => String(target.status || "") === "completed").length;
    const coolingTargets = targets.filter((target) => String(target.status || "") === "cooling").length;
    const blockedTargets = targets.filter((target) => String(target.status || "") === "blocked");
    const blockedReason = blockedTargets.map((target) => String(target.blocked_reason || target.error_message || "").trim()).find(Boolean) || "";
    const finished = completedTargets + blockedTargets.length;
    return { totalTargets: targets.length, success, completedTargets, coolingTargets, blockedTargets: blockedTargets.length,
      blockedReason, finished, remaining: targets.length - finished };
  }, [editingTask?.targets]);
  const networkSwitchCount = useMemo(
    () => records.reduce((sum, record) => sum + positiveInt(record.network_switch_count, 0), 0),
    [records],
  );

  // Count terminal groups once, regardless of how many records each group generated.
  const runConfig = editingTask?.asset_group_message_config ?? draft.asset_group_message_config;
  const byGroup = runConfig.execution_mode === "one_pass" || runConfig.end_condition === "per_group_complete";
  const { totalTargets, completedTargets, blockedTargets, finished, remaining } = targetProgress;
  const allGroupsFinished = totalTargets > 0 && remaining === 0;
  // A message quota can be reached while some groups are still eligible to receive messages.
  const successGoal = Math.max(1, positiveInt(runConfig.total_success_target, 1));
  const progressDone = byGroup ? finished : targetProgress.success;
  const progressTotal = byGroup ? totalTargets : successGoal;
  const progressPercent = progressTotal === 0 ? 0 : progressDone >= progressTotal ? 100
    : Math.min(99.99, Math.round((progressDone / progressTotal) * 10000) / 100);
  const progressName = byGroup ? "本轮执行进度" : "本轮发送目标达成率";
  const progressLabel = byGroup
    ? "已处理 " + finished + " / " + totalTargets + " 群"
    : "成功发送 " + targetProgress.success + " / " + successGoal + " 条";
  const roundGoalMet = allGroupsFinished || (!byGroup && targetProgress.success >= successGoal)
    || (totalTargets > 0 && (editingTask?.status === "completed" || editingTask?.status === "partial"));
  const rate = totalTargets > 0 ? Math.round((completedTargets / totalTargets) * 10000) / 100 : 0;
  const followUps = useMemo(() => recordFollowUps(records, editingTask, roundGoalMet), [records, editingTask, roundGoalMet]);
  const reconciling = Array.from(followUps.values()).filter(item => item.latest && item.kind === "reconciling").length;
  const roundEnded = roundGoalMet && reconciling === 0;
  const scheduledRetries = Array.from(followUps.values()).filter(item => item.latest && item.kind === "retry").length;
  const activeRetries = Array.from(followUps.values()).filter(item => item.latest && item.kind === "retrying").length;
  // The target snapshot belongs to one period. The record list includes all periods.
  const currentGroups = useMemo(() => {
    const targets = editingTask?.targets ?? [];
    const scope = new Set(targets.map(target => target.group_link));
    const attempted = new Set<string>();
    const confirmed = new Set<string>();
    for (const row of records) {
      const link = row.group_link;
      if (!link || !scope.has(link) || (row.round_index ?? 0) !== (runConfig.current_period ?? 0)
          || (row.task_id != null && row.task_id !== editingTask?.id)) continue;
      attempted.add(link);
      if (assetRecordSendStatus(row) === "success" && assetRecordConfirmation(row).tone === "success") confirmed.add(link);
    }
    const unassigned = targets.filter(target =>
      (target.status === "blocked" || target.status === "completed") && !attempted.has(target.group_link));
    return { attempted: attempted.size, confirmed: confirmed.size, unassigned };
  }, [editingTask?.id, editingTask?.targets, records, runConfig.current_period]);
  const confirmedRate = totalTargets ? Math.round(10000 * currentGroups.confirmed / totalTargets) / 100 : 0;
  const showingUnassigned = recordFilter === "unassigned";
  const filteredRecords = useMemo(() => {
    if (recordFilter === "all") return records;
    if (recordFilter === "unassigned") return [];
    return records.filter(record => {
      if (recordFilter === "uncertain") return record.delivery_status === "uncertain";
      if (recordFilter === "edit_incomplete") return greetingEditFailed(record);
      const next = followUps.get(record.id);
      if (recordFilter === "retry") return next?.kind === "retry" || next?.kind === "retrying";
      if (["ended", "recovered", "history"].includes(recordFilter)) return next?.kind === recordFilter;
      return assetRecordSendStatus(record) === recordFilter;
    });
  }, [records, recordFilter, followUps]);

  const visibleRowCount = showingUnassigned ? currentGroups.unassigned.length : filteredRecords.length;
  const recordTotalPages = Math.max(1, Math.ceil(visibleRowCount / RECORD_PAGE_SIZE));
  const currentRecordPage = Math.min(recordPage, recordTotalPages);
  const paginatedRecords = useMemo(() => {
    const start = (currentRecordPage - 1) * RECORD_PAGE_SIZE;
    return filteredRecords.slice(start, start + RECORD_PAGE_SIZE);
  }, [filteredRecords, currentRecordPage]);
  const recordRange = visibleRowCount === 0
    ? { start: 0, end: 0 }
    : {
        start: (currentRecordPage - 1) * RECORD_PAGE_SIZE + 1,
        end: Math.min(currentRecordPage * RECORD_PAGE_SIZE, visibleRowCount),
      };
  useEffect(() => {
    setRecordPage(1);
  }, [recordFilter]);

  useEffect(() => {
    setRecordPage((current) => Math.min(current, recordTotalPages));
  }, [recordTotalPages]);

  async function handleRefreshRecords() {
    if (!onRefreshRecords) return;
    setRefreshing(true);
    try {
      await onRefreshRecords();
    } finally {
      setRefreshing(false);
    }
  }

  async function recheckRecord(record: GroupMessageRecord) {
    const taskId = editingTask?.id;
    if (!eligibleForRecheck(record, taskId) || checkRequest.current || editingTask?.status === "running" || busy || refreshing) return;
    const controller = new AbortController();
    checkRequest.current = controller;
    setCheckingId(record.id);
    setCheckNotice("");
    const timeout = window.setTimeout(() => controller.abort(), 45000);
    try {
      const response = await fetch(`${apiBase}/api/tasks/asset-group-message/${taskId}/records/${record.id}/recheck`, {
        method: "POST", signal: controller.signal,
      });
      const data = await response.json() as { ok?: boolean; message?: string; status?: string; detail?: unknown };
      if (controller !== checkRequest.current) return;
      const result = feedbackText(data.message || data.detail, response.ok && data.ok ? "核实完成" : "重新核实失败，请稍后再试");
      setCheckNotice(`消息 ${record.tg_message_id} · ${result}`);
      await onRefreshRecords?.();
    } catch {
      if (controller === checkRequest.current) setCheckNotice("核实结果未同步，请刷新记录后查看。");
    } finally {
      window.clearTimeout(timeout);
      if (controller === checkRequest.current) {
        checkRequest.current = null;
        setCheckingId(null);
      }
    }
  }

  function openManualPolicy(record: GroupMessageRecord) {
    setPolicyRecord(record);
    setPolicyRuleKey("content.photo");
    setPolicyScope("group");
    setPolicyAction("warn");
    setPolicyParameter("");
    setPolicyNote(String(record.error_message || record.reason || "").trim());
    setPolicyExpiresAt("");
  }

  async function saveManualPolicy() {
    const resourceId = Number(policyRecord?.tg_resource_id || 0);
    if (!resourceId || policySaving) return;
    if (["content.text_length", "frequency.rate", "account.new_member"].includes(policyRuleKey) && positiveInt(policyParameter, 0) <= 0) {
      setFeedback(`${manualPolicyParameterLabel(policyRuleKey)}必须大于 0`);
      return;
    }
    setPolicySaving(true);
    try {
      const expiresDate = policyExpiresAt ? new Date(policyExpiresAt) : null;
      if (expiresDate && Number.isNaN(expiresDate.getTime())) {
        setFeedback("失效时间格式无效");
        return;
      }
      const expiresAt = expiresDate
        ? expiresDate.toISOString().replace("T", " ").slice(0, 19)
        : null;
      const response = await fetch(`${apiBase}/api/tg-resources/${resourceId}/manual-policies`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          account_id: policyScope === "account" ? Number(policyRecord?.account_id || 0) || null : null,
          rule_key: policyRuleKey,
          params: manualPolicyParams(policyRuleKey, policyParameter),
          action: policyAction,
          note: policyNote.trim(),
          source_record_id: policyRecord?.id || null,
          expires_at: expiresAt,
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data?.ok) throw new Error(String(data?.message || "保存群限制失败"));
      const savedPolicy = data.policy as ManualPolicy | undefined;
      if (savedPolicy?.id) {
        setPreview((current) => current ? {
          ...current,
          items: current.items.map((item) => item.tg_resource_id === resourceId ? {
            ...item,
            manual_policies: [savedPolicy, ...(item.manual_policies || []).filter((policy) => policy.id !== savedPolicy.id)],
          } : item),
        } : current);
      }
      if (preview && !savedPolicy?.account_id && ["group.read_only", "group.paid"].includes(policyRuleKey)) {
        await previewTargets();
      }
      setFeedback("群限制已保存，后续选群可按该标记制定发送策略");
      await onRefreshRecords?.();
      setPolicyRecord(null);
    } catch (exc) {
      setFeedback(exc instanceof Error ? exc.message : "保存群限制失败");
    } finally {
      setPolicySaving(false);
    }
  }

  async function deleteManualPolicy(policy: ManualPolicy) {
    if (policySaving) return;
    setPolicySaving(true);
    try {
      const response = await fetch(`${apiBase}/api/tg-resource-manual-policies/${policy.id}`, { method: "DELETE" });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data?.ok) throw new Error(String(data?.message || "删除群限制失败"));
      setPolicyRecord((current) => current ? {
        ...current,
        manual_policies: (current.manual_policies || []).filter((item) => item.id !== policy.id),
      } : current);
      setPreview((current) => current ? {
        ...current,
        items: current.items.map((item) => item.tg_resource_id === policy.resource_id ? {
          ...item,
          manual_policies: (item.manual_policies || []).filter((itemPolicy) => itemPolicy.id !== policy.id),
        } : item),
      } : current);
      if (preview && !policy.account_id && ["group.read_only", "group.paid"].includes(policy.rule_key)) {
        await previewTargets();
      }
      setFeedback("群限制已删除");
      await onRefreshRecords?.();
    } catch (exc) {
      setFeedback(exc instanceof Error ? exc.message : "删除群限制失败");
    } finally {
      setPolicySaving(false);
    }
  }

  function applyConfirmedGroupMetadata(target: PreviewTarget, metadata: GroupMetadata | null) {
    if (!metadata) return;
    const patch: Partial<PreviewTarget> = {
      group_name: metadata.group_name || target.group_name,
      member_count: Number(metadata.member_count) || 0,
      availability: metadata.availability || target.availability,
      send_exclusion_reason: metadata.send_exclusion_reason ?? target.send_exclusion_reason,
    };
    setPreview((current) => current ? {
      ...current,
      items: current.items.map((item) => samePreviewTarget(item, target) ? { ...item, ...patch } : item),
    } : current);
    setChatTarget((current) => current && samePreviewTarget(current, target) ? { ...current, ...patch } : current);
  }

  function applyConfirmedResourceTags(resourceId: number, confirmedTags: ResourceTag[]) {
    if (!Number.isInteger(resourceId) || resourceId <= 0) return;
    setPreview((current) => current ? {
      ...current,
      items: current.items.map((item) => Number(item.tg_resource_id || 0) === resourceId
        ? { ...item, resource_tags: confirmedTags }
        : item),
    } : current);
    setChatTarget((current) => current && Number(current.tg_resource_id || 0) === resourceId
      ? { ...current, resource_tags: confirmedTags }
      : current);
    setChatPreview((current) => current && Number(current.tg_resource_id || 0) === resourceId
      ? { ...current, resource_tags: confirmedTags }
      : current);
    setResourceTags(confirmedTags);
  }

  async function loadResourceTagOptions(target: PreviewTarget, requestId: number) {
    if (!Number(target.tg_resource_id || 0)) {
      setResourceTagOptions([]);
      setResourceTagOptionsReady(false);
      setResourceTagsLoading(false);
      return;
    }
    setResourceTagsLoading(true);
    setResourceTagOptionsReady(false);
    try {
      const response = await fetch(`${apiBase}/api/tg-resource-categories`);
      const data = await response.json().catch(() => ({}));
      if (chatPreviewRequestRef.current !== requestId) return;
      if (!response.ok) throw new Error(feedbackText(data?.message ?? data?.detail, t("assetGroupMessageDrawer.tagOptionsLoadFailed")));
      setResourceTagOptions(Array.isArray(data.items) ? data.items : []);
      setResourceTagOptionsReady(true);
    } catch (exc) {
      if (chatPreviewRequestRef.current !== requestId) return;
      setResourceTagFeedback({
        tone: "error",
        text: feedbackText(exc instanceof Error ? exc.message : exc, t("assetGroupMessageDrawer.tagOptionsLoadFailed")),
      });
    } finally {
      if (chatPreviewRequestRef.current === requestId) setResourceTagsLoading(false);
    }
  }

  async function loadChatPreview(target: PreviewTarget) {
    const requestId = chatPreviewRequestRef.current + 1;
    chatPreviewRequestRef.current = requestId;
    drawerAdRequestRef.current += 1;
    setDrawerAdProfile(null);
    setDrawerAdMessage("");
    setDrawerProfileLoading(false);
    setDrawerProfileError("");
    setDrawerAdError("");
    setDrawerAdLoading(false);
    const isCurrentRequest = () => chatPreviewRequestRef.current === requestId;
    const preserveTagDraft = resourceTagsReady && (
      selectedResourceTagIds.length !== resourceTags.length
      || selectedResourceTagIds.some((tagId) => !resourceTags.some((tag) => tag.id === tagId))
    );
    const firstCandidateId = (target.candidate_account_ids || [])[0];
    setChatPreviewLoading(true);
    setChatPreviewError("");
    setResourceTagFeedback(null);
    setResourceTagsReady(false);
    void loadResourceTagOptions(target, requestId);
    setChatPreviewStages([
      {
        key: "connect",
        status: "active",
        account_id: firstCandidateId ?? null,
        message: firstCandidateId
          ? t("assetGroupMessageDrawer.stageConnectingAccount", { account: firstCandidateId })
          : t("assetGroupMessageDrawer.stageFindingAccount"),
      },
    ]);
    const phaseTimers = [
      window.setTimeout(() => {
        if (isCurrentRequest()) {
          setChatPreviewStages([{ key: "read", status: "active", account_id: firstCandidateId ?? null, message: t("assetGroupMessageDrawer.stageReading") }]);
        }
      }, 700),
      window.setTimeout(() => {
        if (isCurrentRequest()) {
          setChatPreviewStages([{ key: "metadata", status: "active", account_id: firstCandidateId ?? null, message: t("assetGroupMessageDrawer.stageRefreshingMetadata") }]);
        }
      }, 1800),
    ];
    try {
      const response = await fetch(`${apiBase}/api/tasks/asset-group-message/group-chat-preview`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          group_link: target.group_link,
          candidate_account_ids: target.candidate_account_ids || [],
          limit: 30,
          tg_resource_id: Number(target.tg_resource_id || 0) || null,
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (!isCurrentRequest()) return;
      const stages = Array.isArray(data.stages) ? data.stages : [];
      if (stages.length > 0) setChatPreviewStages(stages);
      if (!response.ok || !data?.ok) throw new Error(feedbackText(data?.message, "加载群聊天预览失败"));
      const metadata = data.group_metadata && typeof data.group_metadata === "object" ? data.group_metadata as GroupMetadata : null;
      const confirmedTags = resourceTagList(data.resource_tags);
      setChatPreview({
        tg_resource_id: Number(target.tg_resource_id || 0) || null,
        items: Array.isArray(data.items) ? data.items : [],
        total: Number(data.total) || 0,
        account_id: data.account_id ?? null,
        account_label: typeof data.account_label === "string" ? data.account_label : "",
        group_name: typeof data.group_name === "string" ? data.group_name : "",
        message: typeof data.message === "string" ? data.message : "",
        stage: typeof data.stage === "string" ? data.stage : "success",
        stages,
        group_metadata: metadata,
        resource_tags: confirmedTags,
        metadata_warning: typeof data.metadata_warning === "string" ? data.metadata_warning : "",
        metadata_warning_code: typeof data.metadata_warning_code === "string" ? data.metadata_warning_code : "",
      });
      // Live metadata is still valid for display when persistence is unavailable
      // (for example, a target without a resource id). A mismatched resource id
      // is the only branch that must not patch the resource-keyed target row.
      if (metadata && data.metadata_warning_code !== "RESOURCE_ID_MISMATCH") {
        applyConfirmedGroupMetadata(target, metadata);
      }
      setResourceTags(confirmedTags);
      if (!preserveTagDraft) setSelectedResourceTagIds(confirmedTags.map((tag) => tag.id));
      setResourceTagsReady(Boolean(Number(target.tg_resource_id || 0)) && !data.metadata_warning);
      if (data.metadata_warning_code === "resource_tags_load_failed") {
        setResourceTagFeedback({ tone: "error", text: t("assetGroupMessageDrawer.tagStateLoadFailed") });
      }
      setChatPreviewStages(stages.length > 0 ? stages : [{ key: "success", status: "done", message: t("assetGroupMessageDrawer.stageSuccess") }]);
    } catch (exc) {
      if (!isCurrentRequest()) return;
      setChatPreview(null);
      setChatPreviewError(feedbackText(exc instanceof Error ? exc.message : exc, "加载群聊天预览失败"));
      setChatPreviewStages((current) => {
        const next = current.length > 0 ? [...current] : [];
        const failedMessage = feedbackText(exc instanceof Error ? exc.message : exc, "加载群聊天预览失败");
        if (next.length === 0) return [{ key: "failed", status: "failed", message: failedMessage }];
        return next.map((stage, index) => index === next.length - 1 ? { ...stage, status: "failed", message: failedMessage } : stage);
      });
    } finally {
      phaseTimers.forEach((timerId) => window.clearTimeout(timerId));
      if (isCurrentRequest()) setChatPreviewLoading(false);
    }
  }

  function closeChatPreview() {
    chatPreviewRequestRef.current += 1;
    aiTagRequestRef.current += 1;
    drawerAdRequestRef.current += 1;
    setResourceTagsLoading(false);
    setResourceTagsSaving(false);
    resourceTagsSavingRef.current = false;
    setQuickTagCreating(false);
    setAiTagPanelOpen(false);
    setAiTagSuggestions([]);
    setSelectedAiTagKeys(new Set());
    setAiTagError("");
    setAiTagAnalyzing(false);
    setAiTagApplying(false);
    setDrawerAdProfile(null);
    setDrawerAdMessage("");
    setDrawerProfileLoading(false);
    setDrawerProfileError("");
    setDrawerAdError("");
    setDrawerAdLoading(false);
    setChatDrawerOpen(false);
    window.requestAnimationFrame(() => {
      const trigger = chatPreviewTriggerRef.current;
      if (trigger?.isConnected) trigger.focus();
      else strategyGoalInputRef.current?.focus();
    });
  }

  function openChatPreview(target: PreviewTarget, trigger: HTMLElement) {
    aiTagRequestRef.current += 1;
    drawerAdRequestRef.current += 1;
    chatPreviewTriggerRef.current = trigger;
    setChatTarget(target);
    setChatPreview(null);
    setChatPreviewError("");
    setChatPreviewStages([]);
    setResourceTagOptions([]);
    setResourceTagOptionsReady(false);
    setResourceTags([]);
    setSelectedResourceTagIds([]);
    setResourceTagsReady(false);
    setResourceTagFeedback(null);
    setQuickTagName("");
    setResourceTagsLoading(false);
    setResourceTagsSaving(false);
    resourceTagsSavingRef.current = false;
    setQuickTagCreating(false);
    setAiTagPanelOpen(false);
    setAiTagSuggestions([]);
    setSelectedAiTagKeys(new Set());
    setAiTagError("");
    setAiTagAnalyzing(false);
    setAiTagApplying(false);
    setDrawerAdProfile(null);
    setDrawerAdMessage("");
    setDrawerProfileLoading(false);
    setDrawerProfileError("");
    setDrawerAdError("");
    setDrawerAdLoading(false);
    setChatDrawerOpen(true);
    void loadChatPreview(target);
  }

  async function saveResourceTags(tagIds: number[]) {
    const resourceId = Number(chatTarget?.tg_resource_id || 0);
    if (!resourceId || resourceTagsSavingRef.current) return;
    const requestId = chatPreviewRequestRef.current;
    const confirmedTagIds = resourceTags.map((tag) => tag.id);
    const isCurrentResource = () => chatPreviewRequestRef.current === requestId && Number(chatTarget?.tg_resource_id || 0) === resourceId;
    resourceTagsSavingRef.current = true;
    setResourceTagsSaving(true);
    setResourceTagFeedback(null);
    try {
      const response = await fetch(`${apiBase}/api/tg-resources/${resourceId}/tags`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tag_ids: tagIds }),
      });
      const data = await response.json().catch(() => ({}));
      if (!isCurrentResource()) return;
      if (!response.ok || !data?.ok) throw new Error(resourceTagApiError(data, t("assetGroupMessageDrawer.tagSaveFailed"), t));
      const confirmedTags = resourceTagList(data.resource_tags);
      applyConfirmedResourceTags(resourceId, confirmedTags);
      setSelectedResourceTagIds(confirmedTags.map((tag) => tag.id));
      setResourceTagsReady(true);
      setResourceTagFeedback({ tone: "success", text: t("assetGroupMessageDrawer.tagsSaved") });
    } catch (exc) {
      if (!isCurrentResource()) return;
      setSelectedResourceTagIds(confirmedTagIds);
      setResourceTagFeedback({
        tone: "error",
        text: feedbackText(exc instanceof Error ? exc.message : exc, t("assetGroupMessageDrawer.tagSaveFailed")),
      });
    } finally {
      if (isCurrentResource()) {
        resourceTagsSavingRef.current = false;
        setResourceTagsSaving(false);
      }
    }
  }

  async function quickCreateResourceTag() {
    const resourceId = Number(chatTarget?.tg_resource_id || 0);
    const name = quickTagName.trim();
    if (!resourceId || !name) return;
    const requestId = chatPreviewRequestRef.current;
    const isCurrentResource = () => chatPreviewRequestRef.current === requestId && Number(chatTarget?.tg_resource_id || 0) === resourceId;
    setQuickTagCreating(true);
    setResourceTagFeedback(null);
    try {
      const response = await fetch(`${apiBase}/api/tg-resources/${resourceId}/tags/quick-create`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
      const data = await response.json().catch(() => ({}));
      if (!isCurrentResource()) return;
      if (!response.ok || !data?.ok) throw new Error(resourceTagApiError(data, t("assetGroupMessageDrawer.quickCreateFailed"), t));
      const confirmedTags = resourceTagList(data.resource_tags);
      const createdTag = data.tag && typeof data.tag === "object" ? data.tag as TgResourceCategory : null;
      if (createdTag) {
        setResourceTagOptions((current) => current.some((item) => item.id === createdTag.id) ? current : [...current, createdTag]);
      }
      applyConfirmedResourceTags(resourceId, confirmedTags);
      // Quick-create persists only the newly created tag. Preserve any other
      // unsaved exact-set edits instead of silently resetting the user's draft.
      const createdTagId = Number(createdTag?.id || 0);
      setSelectedResourceTagIds((current) => {
        const nextSelectedTagIds = new Set(current);
        if (createdTagId > 0) nextSelectedTagIds.add(createdTagId);
        confirmedTags.filter((tag) => Boolean(tag.is_system)).forEach((tag) => nextSelectedTagIds.add(tag.id));
        return Array.from(nextSelectedTagIds);
      });
      setResourceTagsReady(true);
      setQuickTagName("");
      setResourceTagFeedback({ tone: "success", text: t("assetGroupMessageDrawer.quickCreateBound") });
    } catch (exc) {
      if (!isCurrentResource()) return;
      setResourceTagFeedback({
        tone: "error",
        text: feedbackText(exc instanceof Error ? exc.message : exc, t("assetGroupMessageDrawer.quickCreateFailed")),
      });
    } finally {
      if (isCurrentResource()) setQuickTagCreating(false);
    }
  }

  async function analyzeAiTags() {
    if (!chatPreview || !chatTarget || !resourceTagsReady || !resourceTagOptionsReady || aiTagAnalyzing || aiTagApplying) return;
    const chatRequestId = chatPreviewRequestRef.current;
    const requestId = ++aiTagRequestRef.current;
    const resourceId = Number(chatTarget.tg_resource_id || 0);
    const isCurrentResource = () => chatPreviewRequestRef.current === chatRequestId
      && aiTagRequestRef.current === requestId
      && Number(chatTarget?.tg_resource_id || 0) === resourceId;
    setAiTagPanelOpen(true);
    setAiTagAnalyzing(true);
    setAiTagError("");
    setAiTagSuggestions([]);
    setSelectedAiTagKeys(new Set());
    try {
      const response = await fetch(`${apiBase}/api/tasks/asset-group-message/suggest-tags`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          group_name: chatPreview.group_name || chatTarget.group_name || chatTarget.display_link || chatTarget.group_link,
          messages: chatPreview.items.map((message) => message.text).filter(Boolean).slice(0, 30),
          vocabulary: resourceTagOptions.map((tag) => ({ id: tag.id, name: tag.name, is_system: Boolean(tag.is_system) })),
          current_tag_ids: resourceTags.map((tag) => tag.id),
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (!isCurrentResource()) return;
      if (!response.ok || !data?.ok) throw new Error(feedbackText(data?.message ?? data?.detail, t("assetGroupMessageDrawer.aiTagAnalyzeFailed")));
      let suggestions: AiTagSuggestion[] | null = null;
      try {
        suggestions = aiTagSuggestionList(data.items);
      } catch {
        suggestions = null;
      }
      if (!suggestions) throw new Error(t("assetGroupMessageDrawer.aiTagInvalidResponse"));
      setAiTagSuggestions(suggestions);
      setSelectedAiTagKeys(new Set(suggestions.map(aiTagSuggestionKey)));
    } catch (exc) {
      if (isCurrentResource()) setAiTagError(feedbackText(exc instanceof Error ? exc.message : exc, t("assetGroupMessageDrawer.aiTagAnalyzeFailed")));
    } finally {
      if (isCurrentResource()) setAiTagAnalyzing(false);
    }
  }

  async function applyAiTags() {
    const resourceId = Number(chatTarget?.tg_resource_id || 0);
    const selected = aiTagSuggestions.filter((suggestion) => selectedAiTagKeys.has(aiTagSuggestionKey(suggestion)));
    if (!resourceId || selected.length === 0 || aiTagApplying || resourceTagsSavingRef.current) return;
    const requestId = chatPreviewRequestRef.current;
    const isCurrentResource = () => chatPreviewRequestRef.current === requestId && Number(chatTarget?.tg_resource_id || 0) === resourceId;
    setAiTagApplying(true);
    setResourceTagsSaving(true);
    resourceTagsSavingRef.current = true;
    setAiTagError("");
    setResourceTagFeedback(null);
    try {
      const existingIds = selected.flatMap((suggestion) => suggestion.kind === "existing" && suggestion.tag_id ? [suggestion.tag_id] : []);
      const response = await fetch(`${apiBase}/api/tg-resources/${resourceId}/tags/apply-ai-suggestions`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          existing_tag_ids: existingIds,
          new_tag_names: selected.filter((item) => item.kind === "new").map((item) => item.name),
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (!isCurrentResource()) return;
      if (!response.ok || !data?.ok) throw new Error(resourceTagApiError(data, t("assetGroupMessageDrawer.aiTagApplyFailed"), t));
      const confirmedTags = resourceTagList(data.resource_tags);
      const createdTags = Array.isArray(data.created_tags) ? data.created_tags as TgResourceCategory[] : [];
      setResourceTagOptions((current) => createdTags.reduce(
        (next, tag) => next.some((item) => item.id === tag.id) ? next : [...next, tag],
        current,
      ));
      applyConfirmedResourceTags(resourceId, confirmedTags);
      setSelectedResourceTagIds(confirmedTags.map((tag) => tag.id));
      setResourceTagsReady(true);
      setResourceTagFeedback({ tone: "success", text: t("assetGroupMessageDrawer.aiTagsApplied") });
      setAiTagPanelOpen(false);
      setAiTagSuggestions([]);
      setSelectedAiTagKeys(new Set());
    } catch (exc) {
      if (!isCurrentResource()) return;
      setAiTagError(feedbackText(exc instanceof Error ? exc.message : exc, t("assetGroupMessageDrawer.aiTagApplyFailed")));
    } finally {
      if (isCurrentResource()) {
        resourceTagsSavingRef.current = false;
        setResourceTagsSaving(false);
        setAiTagApplying(false);
      }
    }
  }

  async function analyzeDrawerGroupProfile() {
    if (!chatPreview || !chatTarget || drawerProfileLoading || drawerAdLoading) return;
    const messages = chatPreview.items
      .map((message) => message.text.trim())
      .filter(Boolean)
      .slice(0, 30);
    if (messages.length === 0) {
      setDrawerProfileError(t("assetGroupMessageDrawer.adSamplesInsufficient"));
      return;
    }
    const chatRequestId = chatPreviewRequestRef.current;
    const requestId = ++drawerAdRequestRef.current;
    const targetLink = chatTarget.group_link;
    const isCurrentTarget = () => chatPreviewRequestRef.current === chatRequestId
      && drawerAdRequestRef.current === requestId
      && chatTarget?.group_link === targetLink;
    setDrawerProfileLoading(true);
    setDrawerProfileError("");
    setDrawerAdProfile(null);
    setDrawerAdMessage("");
    setDrawerAdError("");
    try {
      const response = await fetch(`${apiBase}/api/tasks/asset-group-message/analyze-profile`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          group_name: chatPreview.group_name || chatTarget.group_name || chatTarget.display_link || chatTarget.group_link,
          messages,
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (!isCurrentTarget()) return;
      if (!response.ok || !data?.ok) {
        throw new Error(feedbackText(data?.message ?? data?.detail, t("assetGroupMessageDrawer.profileAnalyzeFailed")));
      }
      const profile = parseGroupAdProfile(data.profile);
      if (!profile) throw new Error(t("assetGroupMessageDrawer.profileInvalidResponse"));
      setDrawerAdProfile(profile);
    } catch (exc) {
      if (isCurrentTarget()) setDrawerProfileError(feedbackText(exc instanceof Error ? exc.message : exc, t("assetGroupMessageDrawer.profileAnalyzeFailed")));
    } finally {
      if (isCurrentTarget()) setDrawerProfileLoading(false);
    }
  }

  async function generateDrawerAdPreview() {
    if (!chatTarget || !drawerAdProfile || drawerProfileLoading || drawerAdLoading) return;
    const prompt = drawerAdPrompt.trim();
    if (!prompt) {
      setDrawerAdError(t("assetGroupMessageDrawer.adPromptRequired"));
      return;
    }
    const chatRequestId = chatPreviewRequestRef.current;
    const requestId = ++drawerAdRequestRef.current;
    const targetLink = chatTarget.group_link;
    const isCurrentTarget = () => chatPreviewRequestRef.current === chatRequestId
      && drawerAdRequestRef.current === requestId
      && chatTarget?.group_link === targetLink;
    setDrawerAdLoading(true);
    setDrawerAdError("");
    setDrawerAdMessage("");
    try {
      const response = await fetch(`${apiBase}/api/tasks/asset-group-message/generate-ad`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt,
          group_name: chatPreview?.group_name || chatTarget.group_name || chatTarget.display_link || chatTarget.group_link,
          group_link: chatTarget.group_link,
          profile: drawerAdProfile,
          language,
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (!isCurrentTarget()) return;
      if (!response.ok || !data?.ok) throw new Error(feedbackText(data?.message ?? data?.detail, t("assetGroupMessageDrawer.adGenerateFailed")));
      const message = typeof data.message === "string" ? data.message.trim() : "";
      if (!message) throw new Error(t("assetGroupMessageDrawer.adInvalidResponse"));
      setDrawerAdMessage(message);
    } catch (exc) {
      if (isCurrentTarget()) setDrawerAdError(feedbackText(exc instanceof Error ? exc.message : exc, t("assetGroupMessageDrawer.adGenerateFailed")));
    } finally {
      if (isCurrentTarget()) setDrawerAdLoading(false);
    }
  }

  async function previewTargets() {
    const sequence = ++previewSequence.current;
    setPreviewLoading(true);
    setFeedback("");
    try {
      const response = await fetch(`${apiBase}/api/tasks/asset-group-message/preview-targets`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...payloadForSave(),
          ...(seed ? { selected_group_links: editingTask?.selected_group_links } : {}),
        }),
      });
      const data = await response.json();
      if (sequence !== previewSequence.current) return;
      if (!data?.ok) throw new Error(feedbackText(data?.message, "预览失败"));
      const allowed = seed ? new Set(editingTask?.selected_group_links ?? []) : null;
      const items: PreviewTarget[] = (data.items || []).filter((item: PreviewTarget) => !allowed || allowed.has(item.group_link));
      const restricted: RestrictedGroup[] = (data.restricted_groups ?? []).filter((group: RestrictedGroup) => !allowed || allowed.has(group.group_link));
      setPreview({ items, account_count: Number(data.account_count) || 0, restricted_groups: restricted });
      const retain = !followList && (keepSelection || preview !== null || selectedTargetLinks.size > 0);
      setKeepSelection(true);
      setSelectedTargetLinks(new Set(items.filter(t => !retain || selectedTargetLinks.has(t.group_link)).map(t => t.group_link)));
      setSourceChanged(false);
      // List/seed unmatched already includes groups where every account is restricted.
      const unmatched = Math.max(0, (allowed ? allowed.size - items.length : Number(data.unmatched) || 0)
        - restricted.filter(noCandidate).length);
      setListWarning(unmatched ? "有 " + unmatched + " 个群未匹配，已排除。只使用匹配到的群。" : "");
      setTargetPage(1);
    } catch (exc) {
      if (sequence === previewSequence.current) setFeedback(feedbackText(exc instanceof Error ? exc.message : exc, "预览失败"));
    } finally {
      if (sequence === previewSequence.current) setPreviewLoading(false);
    }
  }

  function deliveryValidationError(payload: AssetGroupMessageTaskPayload): string {
    if (sourceChanged || ((listId || seed) && !preview)) return "请选择账号组并加载目标群组，确认名单范围";
    if (noAvailableAccount) return "排除禁言或受限账号后没有可用目标群，请核实发言权限后重新加载。";
    if (excludeUnsendable && preview && !eligibleTargets.length) return "筛选后没有可用目标群，请调整筛选或重新加载";
    if (preview && !selectedLoadedTargetCount) return "请先选择目标群，空名单不会自动扩大范围";
    if (!preview && editingTask?.asset_group_message_config?.target_scope) return "请重新加载并勾选目标群";
    const config = payload.group_message_config;
    if (config.delivery_mode === "forward" && !config.forward_message_url.trim()) return "请填写频道消息链接";
    if (config.delivery_mode === "inline" && !config.inline_bot_username.trim()) return "请填写 Inline Bot 用户名";
    if (config.delivery_mode === "direct") {
      if (config.greeting_enabled) {
        if (!config.greeting_text) return "请填写问候语";
        if (config.greeting_text.length > 4096) return "问候语不能超过 4096 个字符";
        if (!validGreetingDelay(config.greeting_delay_seconds)) return "等待秒数须为 1 到 3600 之间的整数";
        if (config.attachment && config.template_mode === "rotation" && config.templates.some(text => text.length > 1024)) {
          return "启用问候语后，附带图片或文件的正文不能超过 1024 个字符";
        }
      }
      if (config.template_mode === "ai" && !config.ai_prompt.trim() && !config.attachment) return "请填写 AI 提示词或选择附件";
      if (config.template_mode === "rotation" && config.templates.length === 0 && !config.attachment) return "请至少添加一条消息模板或选择附件";
    }
    return "";
  }

  function handleSave(nextStatus: "draft" | "running") {
    const payload = payloadForSave();
    const error = deliveryValidationError(payload);
    if (error) {
      setFeedback(error);
      return;
    }
    setFeedback("");
    void onSave(payload, nextStatus);
  }

  function handleToggleStatus() {
    if (editingTask?.id && editingTask.status === "running" && onSetStatus) {
      void onSetStatus(editingTask.id, editingTask.status === "running" ? "stopped" : "running");
      return;
    }
    // Starting an existing task must persist the current form first.
    handleSave("running");
  }

  function handleRestart() {
    if (!editingTask?.id) return;
    const payload = payloadForSave();
    const error = deliveryValidationError(payload);
    if (error) {
      setFeedback(error);
      return;
    }
    const confirmed = window.confirm(
      "确认重新开始该批量群组信息任务吗？\n\n" +
      "系统会先保存当前配置，然后清空该任务全部执行数据，包括成功、失败、跳过、待发送记录，以及各目标群的发送计数和错误状态。\n\n" +
      "已经发送到 Telegram 的消息不会被撤回。确认后任务将从头开始运行。",
    );
    if (!confirmed) return;
    setFeedback("");
    void onSave(payload, "restart");
  }

  const isEditing = Boolean(editingTask?.id);
  const busy = checkingId !== null || saving || starting || restarting || statusChanging || attachmentUploading || previewLoading || Boolean(editingTask?.id && !editingTask?.targets);
  const statusButtonLabel = editingTask?.id
    ? editingTask.status === "running"
      ? statusChanging ? "停止中..." : "停止"
      : statusChanging ? "启动中..." : "启动"
    : "保存并启动";
  const chatMetadata = chatPreview?.group_metadata || null;
  const drawerAdSampleCount = chatPreview?.items.filter((message) => Boolean(message.text.trim())).slice(0, 30).length || 0;
  const lockedResourceTagIds = new Set(resourceTags.filter((tag) => Boolean(tag.is_system)).map((tag) => tag.id));
  const currentPreviewStage = useMemo(() => {
    const activeStage = [...chatPreviewStages].reverse().find((stage) => stage.status === "active");
    if (activeStage) return activeStage;
    if (chatPreview?.metadata_warning && chatPreview.metadata_warning_code !== "RESOURCE_ID_MISSING") {
      const failedEnrichmentStage = [...chatPreviewStages].reverse().find((stage) =>
        stage.status === "failed" && (stage.key === "metadata" || stage.key === "tags")
      );
      if (failedEnrichmentStage) return failedEnrichmentStage;
    }
    return [...chatPreviewStages].reverse().find((stage) => stage.status !== "skipped")
      || chatPreviewStages[chatPreviewStages.length - 1]
      || null;
  }, [chatPreview?.metadata_warning, chatPreview?.metadata_warning_code, chatPreviewStages]);
  const currentPreviewStageMessage = currentPreviewStage
    ? currentPreviewStage.key === "connect"
      ? currentPreviewStage.status === "done"
        ? t("assetGroupMessageDrawer.stageConnected")
        : currentPreviewStage.status === "failed"
          ? t("assetGroupMessageDrawer.stageConnectFailed")
          : currentPreviewStage.message
      : currentPreviewStage.key === "read"
        ? currentPreviewStage.status === "done"
          ? t("assetGroupMessageDrawer.stageReadDone", { count: chatPreview?.total || 0 })
          : currentPreviewStage.status === "failed"
            ? t("assetGroupMessageDrawer.stageReadFailed")
            : t("assetGroupMessageDrawer.stageReading")
        : currentPreviewStage.key === "metadata"
          ? currentPreviewStage.status === "done" ? t("assetGroupMessageDrawer.metadataUpdated") : currentPreviewStage.status === "failed" ? t("assetGroupMessageDrawer.metadataWarningStatus") : t("assetGroupMessageDrawer.stageRefreshingMetadata")
          : currentPreviewStage.key === "tags" && currentPreviewStage.status === "failed"
            ? t("assetGroupMessageDrawer.tagStateLoadFailed")
          : currentPreviewStage.key === "success"
            ? t("assetGroupMessageDrawer.stageSuccess")
            : currentPreviewStage.message
    : "";
  const currentPreviewStageStatus = currentPreviewStage?.status === "done"
    ? t("assetGroupMessageDrawer.stageDone")
    : currentPreviewStage?.status === "failed"
      ? t("assetGroupMessageDrawer.stageFailed")
      : currentPreviewStage?.status === "skipped"
        ? t("assetGroupMessageDrawer.stageWaiting")
        : t("assetGroupMessageDrawer.stageActive");
  const resourceTagEditingDisabled = !Number(chatTarget?.tg_resource_id || 0) || !chatPreview || !resourceTagsReady;
  const resourceTagDisabledText = !Number(chatTarget?.tg_resource_id || 0)
    ? t("assetGroupMessageDrawer.tagEditingUnavailable")
    : chatPreviewLoading
      ? t("assetGroupMessageDrawer.tagStateWaiting")
      : t("assetGroupMessageDrawer.tagStateUnavailable");
  return (
    <>
      <Dialog open={open} onOpenChange={(_, data) => { if (!data.open) onClose(); }}>
        <DialogSurface className="wide-dialog asset-gmt-dialog-surface">
          {copyNotice && (
            <div className={`asset-gmt-copy-toast asset-gmt-copy-toast-${copyNotice.tone}`} role="status" aria-live="polite">
              {copyNotice.text}
            </div>
          )}
          <DialogBody className="asset-gmt-dialog-body">
            <DialogTitle>{editingTask?.id ? "编辑批量群组信息任务" : "新建批量群组信息任务"}</DialogTitle>
            <DialogContent className="asset-gmt-dialog-content">
              <TabList
                aria-label="批量群组信息任务编辑区域"
                className="group-message-tab-list asset-gmt-tab-list"
                selectedValue={activeTab}
                onTabSelect={(_, data) => {
                  const newTab = data.value as AssetDialogTab;
                  setInternalActiveTab(newTab);
                  onTabChange?.(newTab);
                }}
              >
                <Tab value="config">任务配置</Tab>
                {isEditing && <Tab value="records">执行记录({records.length})</Tab>}
                {isEditing && <Tab value="results">群组结果 ({groupResults.length})</Tab>}
              </TabList>
              {isEditing && activeTab === "results" && (
                <AssetMessageResults key={editingTask?.id} rows={groupResults} busy={busy || !onReuseConfirmed}
                  onReuse={links => onReuseConfirmed?.(links)} onSaveList={saveGroupList} />
              )}
              {activeTab === "config" && (
                <>
            <SectionHeader title="基本信息" />
            <div className="asset-gmt-form-grid">
              <Field label="任务名称">
                <Input value={draft.name} placeholder="例如：7月群资产触达" onChange={(_, data) => setDraft((current) => ({ ...current, name: data.value }))} />
              </Field>
              <Field label="描述">
                <Input value={draft.description} placeholder="补充任务目的、投放策略等" onChange={(_, data) => setDraft((current) => ({ ...current, description: data.value }))} />
              </Field>
            </div>
            <hr className="asset-gmt-divider" />

            <SectionHeader title="目标池" />
            <div className="asset-gmt-form-grid">
              <Field label="目标来源">
                {seed ? <span>任务 #{seed} 确认成功的 {editingTask?.selected_group_links?.length} 个群 · 固定范围</span> :
                <Select disabled={previewLoading} aria-label="目标来源" value={String(listId)} onChange={(_, data) => {
                  const id = Number(data.value);
                  updateAssetConfig(id && !isEditing
                    ? {group_list_id: id, execution_mode: "one_pass", end_condition: "per_group_complete", per_group_send_limit: 1, unlimited_per_group: false}
                    : {group_list_id: id || null});
                  setFollowList(Boolean(id));
                  setKeepSelection(false);
                  setSourceChanged(true);
                  setListWarning("");
                  setFeedback("");
                  setSelectedTargetLinks(new Set());
                  setPreview(null);
                }}>
                  <option value="0">账号已加入的群</option>
                  {listId > 0 && !activeList && <option value={listId}>名单 #{listId}（待加载）</option>}
                  {savedLists.map(item => <option key={item.id} value={item.id}>{item.mode === "fixed" ? "固定" : "动态"} · {item.name}（{item.total} 群）</option>)}
                </Select>}
              </Field>
              <Field label="执行模式">
                <Select aria-label="执行模式" value={onePass ? "one_pass" : "goal"} onChange={(_, data) =>
                  updateAssetConfig(data.value === "one_pass" ? {execution_mode: "one_pass", end_condition: "per_group_complete",
                    per_group_send_limit: 1, unlimited_per_group: false} : {execution_mode: "goal"})}>
                  <option value="goal">按成功目标执行 · 有限重试</option>
                  <option value="one_pass">执行一轮 · 每群最多投递一次</option>
                </Select>
              </Field>
            </div>
            {listId > 0 && <Checkbox label="每轮使用整份名单的可用群，随名单更新。手动勾选后只用选中的群。"
              checked={followList} onChange={(_, data) => {
                setFollowList(Boolean(data.checked));
                if (data.checked) setSelectedTargetLinks(new Set(preview?.items.map(item => item.group_link) ?? []));
              }} />}
            {listWarning && <p role="status">{listWarning}</p>}
            <div className="asset-gmt-target-pool-row">
              <Field label="账号组">
                <Dropdown
                  multiselect
                  disabled={previewLoading}
                  value={selectedGroupNames.join(", ")}
                  selectedOptions={draft.account_group_ids.map(String)}
                  placeholder="选择一个或多个账号组"
                  onOptionSelect={(_, data) => {
                    const ids = data.selectedOptions.map(Number).filter((item) => Number.isFinite(item) && item > 0);
                    updateAssetConfig({ account_group_ids: ids });
                    if (preview || listId || seed) {
                      setListWarning("");
                      setFeedback("");
                      setPreview(null);
                      setSourceChanged(true);
                    }
                  }}
                >
                  {accountGroups.map((group) => <Option key={group.id} value={String(group.id)}>{group.name}</Option>)}
                </Dropdown>
              </Field>
              <Button onClick={previewTargets} disabled={previewLoading || draft.account_group_ids.length === 0}>
                {previewLoading ? "加载中..." : "加载目标群组"}
              </Button>
            </div>
            {preview && (
              <div className="asset-gmt-target-preview">
                <div className="asset-gmt-preview-summary">
                  <span>共 {preview.items.length} 个群，涉及 {preview.account_count} 个账号</span>
                  <span>已选择 {selectedLoadedTargetCount} 个群，涉及 {selectedTargetAccountCount} 个账号</span>
                </div>
                <RestrictedAccountNotice groups={preview.restricted_groups} />
                <div className="asset-gmt-exclusion-bar">
                  <Checkbox label="排除明确不可发的群" aria-label="排除明确不可发的群"
                    checked={excludeUnsendable} disabled={busy || editingTask?.status === "running"}
                    onChange={(_, data) => {
                      updateAssetConfig({ exclude_unsendable: Boolean(data.checked) });
                      setTargetPage(1);
                      setFeedback("");
                    }}
                  />
                  <span title="排除只读、全员禁言、发言需付费或链接已失效的目标。可展开右侧数量查看依据。">保留权限未知或仅限制部分内容的群。受限账号始终按群排除。</span>
                  {excludedTargets.length > 0 ? (
                    <details className="asset-gmt-exclusion-details">
                      <summary>{excludeUnsendable ? "已排除" : "可排除"} {excludedTargets.length} 群</summary>
                      <ul>
                        {excludedTargets.map(item => (
                          <li key={item.group_link}>
                            <span title={item.group_link}>{item.group_name || item.display_link || item.group_link}</span>
                            <span>{item.send_exclusion_reason}</span>
                          </li>
                        ))}
                      </ul>
                    </details>
                  ) : <span>可排除 0 群</span>}
                </div>
                <div className="asset-gmt-target-list" role="table" aria-label="目标群组预览">
                  <div className="asset-gmt-target-header" role="row">
                    <span title="全选/取消全选已加载目标群">
                      <Checkbox
                        ref={targetSelectAllRef}
                        aria-label="全选或取消全选已加载目标群"
                        checked={someLoadedTargetsSelected ? "mixed" : allLoadedTargetsSelected}
                        disabled={loadedTargetLinks.length === 0}
                        onChange={toggleAllLoadedTargets}
                      />
                    </span>
                    <span>#</span>
                    <span>群名称</span>
                    <span>链接</span>
                    <span>成员</span>
                    <span>候选账号</span>
                    <span>状态</span>
                    <span>群标签</span>
                    <span>人工限制</span>
                  </div>
                  {!eligibleTargets.length && (
                    <div className="asset-gmt-target-empty" role="status">
                      {noAvailableAccount ? "排除禁言或受限账号后没有可用目标群。"
                        : excludeUnsendable && excludedTargets.length ? "筛选后没有可用目标群，取消筛选可查看原名单。" : "当前没有匹配的目标群。"}
                    </div>
                  )}
                  {paginatedTargets.map((item, index) => (
                    <div
                      key={item.group_link}
                      className="asset-gmt-target-item"
                      role="row"
                      tabIndex={0}
                      title="点击查看最近群聊内容"
                      onClick={(event) => openChatPreview(item, event.currentTarget)}
                      onKeyDown={(event: KeyboardEvent<HTMLDivElement>) => {
                        if (isInteractivePreviewTarget(event.target)) return;
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          openChatPreview(item, event.currentTarget);
                        }
                      }}
                    >
                      <Checkbox
                        aria-label={`选择目标群 ${item.group_name || item.display_link || item.group_link}`}
                        checked={selectedTargetLinks.has(item.group_link)}
                        onClick={(event) => event.stopPropagation()}
                        onChange={(_, data) => {
                          setFollowList(false);
                          setSelectedTargetLinks((current) => {
                            const next = new Set(current);
                            if (data.checked) next.add(item.group_link);
                            else next.delete(item.group_link);
                            return next;
                          });
                        }}
                      />
                      <span className="asset-gmt-target-index">{targetStart + index + 1}</span>
                      <strong className="asset-gmt-target-name" title={item.group_name || item.display_link || item.group_link}>{item.group_name || item.display_link || item.group_link}</strong>
                      <span className="asset-gmt-target-link" title={item.display_link || item.group_link}>{item.display_link || item.group_link}</span>
                      <span>{item.member_count || 0}</span>
                      <span>{(item.candidate_account_ids || []).length}</span>
                      <span className={`asset-gmt-target-status ${statusClassName(item.availability)}`} title={item.send_exclusion_reason || undefined}>{translateTargetAvailability(item.availability, t)}</span>
                      <span className="asset-gmt-target-tags" title={(item.resource_tags || []).map((tag) => tag.name).join("/")}>
                        {(item.resource_tags || []).map((tag) => tag.name).join("/") || "-"}
                      </span>
                      <span className="asset-gmt-target-policies" title={(item.manual_policies || []).map(manualPolicySummary).join("\n")}>
                        {(item.manual_policies || []).slice(0, 2).map((policy) => (
                          <span key={policy.id} className={`asset-gmt-target-policy asset-gmt-target-policy-${policy.action}`}>
                            {manualPolicyLabel(policy.rule_key)}{policy.account_id ? " · 账号" : ""}
                          </span>
                        ))}
                        {(item.manual_policies || []).length > 2 && <span className="asset-gmt-target-policy-more">+{(item.manual_policies || []).length - 2}</span>}
                        {(item.manual_policies || []).length === 0 && "-"}
                      </span>
                    </div>
                  ))}
                </div>
                <div className="asset-gmt-pagination">
                  <span>显示 {targetRange.start}-{targetRange.end} / {eligibleTargets.length} 个目标 · 第 {targetTotalPages === 0 ? 0 : currentTargetPage} / {targetTotalPages} 页</span>
                  <div className="asset-gmt-pagination-actions">
                    <Button size="small" disabled={currentTargetPage <= 1} onClick={() => setTargetPage(currentTargetPage - 1)}>上一页</Button>
                    <Button size="small" disabled={currentTargetPage >= targetTotalPages} onClick={() => setTargetPage(currentTargetPage + 1)}>下一页</Button>
                  </div>
                </div>
              </div>
            )}
            <hr className="asset-gmt-divider" />

            <SectionHeader title="发送策略" />
            <section className="asset-gmt-goal-panel">
              <div className="asset-gmt-goal-grid">
                <Field label="发送目标">
                  <Select disabled={onePass} value={draft.asset_group_message_config.end_condition} onChange={(_, data) => {
                    const endCondition = data.value as "success_total" | "per_group_complete";
                    updateAssetConfig({ end_condition: endCondition, unlimited_per_group: endCondition === "success_total", per_group_send_limit: endCondition === "success_total" ? 0 : Math.max(1, draft.asset_group_message_config.per_group_send_limit) });
                  }}>
                    <option value="success_total">总成功发送数</option>
                    <option value="per_group_complete">每群成功发送数</option>
                  </Select>
                </Field>
                <Field label={draft.asset_group_message_config.end_condition === "success_total" ? "目标成功条数" : "每群成功条数"}>
                  <Input
                    disabled={onePass}
                    ref={strategyGoalInputRef}
                    type="number"
                    min={1}
                    value={String(draft.asset_group_message_config.end_condition === "success_total" ? draft.asset_group_message_config.total_success_target : Math.max(1, draft.asset_group_message_config.per_group_send_limit))}
                    onChange={(_, data) => draft.asset_group_message_config.end_condition === "success_total"
                      ? updateAssetConfig({ total_success_target: Math.max(1, positiveInt(data.value, 100)) })
                      : updateAssetConfig({ per_group_send_limit: Math.max(1, positiveInt(data.value, 1)), unlimited_per_group: false })}
                  />
                </Field>
                <Field label="启动方式">
                  <Select value={draft.group_message_config.schedule_mode === "scheduled" ? "scheduled" : "immediate"} onChange={(_, data) => updateGroupConfig({ schedule_mode: data.value as "immediate" | "scheduled" })}>
                    <option value="immediate">立即启动</option>
                    <option value="scheduled">定时启动</option>
                  </Select>
                </Field>
                <Field label="二次确认间隔(秒)" tooltip="首次发送成功后，等待该时间确认消息仍存在" compact>
                  <Input
                    type="number"
                    min={1}
                    max={3600}
                    value={String(draft.asset_group_message_config.delivery_check_delay_seconds)}
                    onChange={(_, data) => updateAdvancedAssetConfig({ delivery_check_delay_seconds: Math.min(3600, Math.max(1, positiveInt(data.value, 5))) })}
                  />
                </Field>
                <div className="asset-gmt-speed-field">
                  <span>速度档位 {draft.asset_group_message_config.speed_profile === "custom" && <em>自定义</em>}</span>
                  <div className="asset-gmt-profile-row" role="radiogroup" aria-label="发送速度档位">
                    {(Object.keys(SPEED_PROFILES) as Array<keyof typeof SPEED_PROFILES>).map((profileKey) => (
                      <Button key={profileKey} appearance={draft.asset_group_message_config.speed_profile === profileKey ? "primary" : "secondary"} aria-pressed={draft.asset_group_message_config.speed_profile === profileKey} onClick={() => applySpeedProfile(profileKey)}>
                        {SPEED_PROFILES[profileKey].label}
                      </Button>
                    ))}
                  </div>
                </div>
                {draft.group_message_config.schedule_mode === "scheduled" && (
                  <Field label="启动时间">
                    <Input type="datetime-local" value={draft.group_message_config.scheduled_at} onChange={(_, data) => updateGroupConfig({ scheduled_at: data.value })} />
                  </Field>
                )}
              </div>
              <div className="asset-gmt-strategy-summary" aria-live="polite">
                <span>已选群 <b>{selectedLoadedTargetCount}</b></span>
                <span>涉及账号 <b>{selectedTargetAccountCount}</b></span>
                <span>可发送组合 <b>{selectedTargetAccountPairCount}</b></span>
                <span>目标成功 <b>{requiredSuccessCount}</b></span>
                <span>预计耗时 <b>{preview && !selectedLoadedTargetCount ? "—" : estimatedDurationMinutes + " 分钟"}</b></span>
              </div>
            </section>

            <details className="asset-gmt-advanced-settings">
              <summary>高级设置</summary>
              <div className="asset-gmt-strategy-panel-grid">
                <section className="asset-gmt-strategy-panel">
                  <h4>调度参数</h4>
                  <div className="asset-gmt-strategy-field-list">
                    <Field label="最多同时处理群数"><Input type="number" min={1} value={String(draft.asset_group_message_config.batch_size)} onChange={(_, data) => updateAdvancedAssetConfig({ batch_size: Math.max(1, positiveInt(data.value, 5)) })} /></Field>
                    <Field label="批次间隔(秒)"><Input type="number" min={1} value={String(draft.asset_group_message_config.batch_interval_seconds)} onChange={(_, data) => updateAdvancedAssetConfig({ batch_interval_seconds: Math.max(1, positiveInt(data.value, 120)) })} /></Field>
                    <Field label="账号间隔(秒)"><Input type="number" min={1} value={String(draft.asset_group_message_config.account_interval_seconds)} onChange={(_, data) => updateAdvancedAssetConfig({ account_interval_seconds: Math.max(1, positiveInt(data.value, 120)) })} /></Field>
                    <Field label="同群再次发送间隔(秒)"><Input type="number" min={1} value={String(draft.asset_group_message_config.repeat_interval_seconds)} onChange={(_, data) => updateAdvancedAssetConfig({ repeat_interval_seconds: Math.max(1, positiveInt(data.value, 3600)) })} /></Field>
                  </div>
                </section>
                <section className="asset-gmt-strategy-panel">
                  <h4>异常恢复</h4>
                  <div className="asset-gmt-strategy-field-list">
                    <Field label="网络故障" full><Select value={draft.asset_group_message_config.network_failure_strategy} onChange={(_, data) => updateAdvancedAssetConfig({ network_failure_strategy: data.value as "rotate_known_healthy" | "cooldown" })}><option value="rotate_known_healthy">自动切换可用网络</option><option value="cooldown">仅冷却重试</option></Select></Field>
                    <Field label="发送前最多尝试次数" full
                      hint="1–10 次，含首次，默认 3 次。投递前网络超时，先在原节点重试。连续两次网络错误且还有剩余次数时，才按自动切换设置尝试换网。成员信息缺失只重查，不换网。提交后结果不明时不会自动重发。执行一轮时，每群最多投递一次。">
                      <Input type="number" aria-label="发送前最多尝试次数" min={1} max={10}
                        value={String(draft.asset_group_message_config.transient_retry_limit)}
                        onChange={(_, data) => updateAdvancedAssetConfig({
                          transient_retry_limit: Math.min(10, Math.max(1, positiveInt(data.value, 3))),
                        })} />
                    </Field>
                    <Field label="最多换网次数">
                      <Input type="number" min={1} max={10}
                        disabled={draft.asset_group_message_config.network_failure_strategy !== "rotate_known_healthy"}
                        value={String(draft.asset_group_message_config.network_switch_limit)}
                        onChange={(_, data) => updateAdvancedAssetConfig({ network_switch_limit: Math.min(10, Math.max(1, positiveInt(data.value, 3))) })} />
                    </Field>
                    <Field label="每账号成功上限"><Input type="number" min={0} value={String(draft.asset_group_message_config.per_account_send_limit)} onChange={(_, data) => updateAdvancedAssetConfig({ per_account_send_limit: positiveInt(data.value, 0) })} /></Field>
                  </div>
                </section>
                <section className="asset-gmt-strategy-panel">
                  <h4>周期执行</h4>
                  <label className="asset-gmt-check-row"><Checkbox checked={draft.group_message_config.schedule_mode === "recurring"} onChange={(_, data) => updateGroupConfig({ schedule_mode: data.checked ? "recurring" : "immediate" })} /><span><strong>循环执行</strong></span></label>
                  {draft.group_message_config.schedule_mode === "recurring" && <div className="asset-gmt-strategy-field-list">
                    <Field label="循环间隔(分钟)" full><Input type="number" min={1} value={String(draft.group_message_config.recurring_minutes)} onChange={(_, data) => updateGroupConfig({ recurring_minutes: Math.max(1, positiveInt(data.value, 60)) })} /></Field>
                    <Field label="活跃开始"><Input type="time" value={draft.group_message_config.active_window_start} onChange={(_, data) => updateGroupConfig({ active_window_start: data.value })} /></Field>
                    <Field label="活跃结束"><Input type="time" value={draft.group_message_config.active_window_end} onChange={(_, data) => updateGroupConfig({ active_window_end: data.value })} /></Field>
                  </div>}
                </section>
              </div>
            </details>
            <hr className="asset-gmt-divider" />

            <SectionHeader title="内容设置" />
            <div className="asset-gmt-delivery-switch" role="radiogroup" aria-label="发送方式">
              <Button icon={<ChatRegular />} appearance={draft.group_message_config.delivery_mode === "direct" ? "primary" : "secondary"} aria-pressed={draft.group_message_config.delivery_mode === "direct"} onClick={() => updateGroupConfig({ delivery_mode: "direct" })}>直接发送</Button>
              <Button icon={<ArrowForwardRegular />} appearance={draft.group_message_config.delivery_mode === "forward" ? "primary" : "secondary"} aria-pressed={draft.group_message_config.delivery_mode === "forward"} onClick={() => updateGroupConfig({ delivery_mode: "forward" })}>频道消息</Button>
              <Button icon={<BotRegular />} appearance={draft.group_message_config.delivery_mode === "inline" ? "primary" : "secondary"} aria-pressed={draft.group_message_config.delivery_mode === "inline"} onClick={() => updateGroupConfig({ delivery_mode: "inline" })}>Inline Bot</Button>
            </div>

            {draft.group_message_config.delivery_mode === "direct" && (
              <div className="asset-gmt-content-editor">
                <div className="asset-gmt-greeting">
                  <Checkbox
                    label="先发问候语"
                    checked={draft.group_message_config.greeting_enabled}
                    onChange={(_, data) => updateGroupConfig({ greeting_enabled: Boolean(data.checked) })}
                  />
                  {draft.group_message_config.greeting_enabled && (
                    <>
                      <Input
                        className="asset-gmt-greeting-text"
                        aria-label="问候语"
                        placeholder="输入问候语"
                        value={draft.group_message_config.greeting_text}
                        onChange={(_, data) => updateGroupConfig({ greeting_text: data.value })}
                      />
                      <div className="asset-gmt-greeting-delay">
                        <span>等待</span>
                        <SpinButton
                          aria-label="等待秒数"
                          aria-invalid={greetingDelay === null}
                          inputMode="numeric"
                          min={1}
                          max={3600}
                          step={1}
                          precision={0}
                          value={greetingDelay}
                          incrementButton={{ "aria-label": "增加一秒" }}
                          decrementButton={{ "aria-label": "减少一秒" }}
                          onChange={(_, data) => {
                            const typed = data.displayValue?.trim() ?? "";
                            const seconds = data.value ?? (/^[0-9]+$/.test(typed) ? Number(typed) : 0);
                            setGreetingDelay(validGreetingDelay(seconds) ? seconds : null);
                          }}
                        />
                        <span>秒后替换正文</span>
                      </div>
                    </>
                  )}
                  <Tooltip
                    relationship="description"
                    content={"等待 1–3600 秒后，将同一条问候语编辑为正文。支持 {group_name}、{task_name}。编辑失败时不补发。"
                      + (selectedAttachment ? "编辑时附加文件，正文最多 1024 个字符。" : "")}
                  >
                    <span className="asset-gmt-field-help" role="img" tabIndex={0} aria-label="问候语说明">
                      <QuestionCircle16Regular />
                    </span>
                  </Tooltip>
                </div>
                <div className="asset-gmt-content-editor-head">
                  <div>
                    <h4>{draft.group_message_config.template_mode === "ai" ? "AI 提示词" : "消息模板"}</h4>
                    <p>{draft.group_message_config.template_mode === "ai" ? "描述目标群体、语气、产品卖点和发送约束。" : "模板保持单行，完整内容可在输入框中编辑。"}</p>
                  </div>
                  <Toolbar className="asset-gmt-content-toolbar" aria-label="内容编辑工具栏">
                    <ToolbarButton aria-pressed={draft.group_message_config.template_mode === "rotation"} className={draft.group_message_config.template_mode === "rotation" ? "asset-gmt-toolbar-mode is-active" : "asset-gmt-toolbar-mode"} onClick={() => updateGroupConfig({ template_mode: "rotation" })}>模板轮换</ToolbarButton>
                    <ToolbarButton aria-pressed={draft.group_message_config.template_mode === "ai"} className={draft.group_message_config.template_mode === "ai" ? "asset-gmt-toolbar-mode is-active" : "asset-gmt-toolbar-mode"} onClick={() => updateGroupConfig({ template_mode: "ai" })}>AI生成</ToolbarButton>
                    {draft.group_message_config.template_mode === "ai" && (
                      <label className="asset-gmt-toolbar-check" title="发送前读取群画像，辅助 AI 生成更贴合目标群的文案。">
                        <Checkbox aria-label="启用群画像判断" checked={draft.group_message_config.enable_group_profile} onChange={(_, data) => updateGroupConfig({ enable_group_profile: Boolean(data.checked) })} />
                        <span>群画像</span>
                      </label>
                    )}
                  </Toolbar>
                </div>
                <div className="asset-gmt-content-layout">
                  <div className="asset-gmt-content-main">
                    {draft.group_message_config.template_mode === "ai" ? (
                      <Textarea aria-label="AI 提示词" className="asset-gmt-content-textarea" rows={7} value={draft.group_message_config.ai_prompt} placeholder="描述目标群体、语气、产品卖点和约束" onChange={(_, data) => updateGroupConfig({ ai_prompt: data.value })} />
                    ) : (
                      <div className="asset-gmt-template-list" aria-label="消息模板列表">
                        <div className="asset-gmt-template-list-head">
                          <span>{templateDrafts.filter((item) => item.trim()).length} 条有效模板</span>
                          <Button appearance="secondary" size="small" icon={<AddRegular />} onClick={addTemplate}>添加</Button>
                        </div>
                        <div className="asset-gmt-template-items">
                          {templateDrafts.map((template, index) => (
                            <div className="asset-gmt-template-item" key={index}>
                              <span className="asset-gmt-template-index">{index + 1}</span>
                              <Input aria-label={`模板 ${index + 1} 内容`} className="asset-gmt-template-input" value={template} placeholder="输入消息模板" title={template} onChange={(_, data) => updateTemplate(index, data.value)} />
                              <div className="asset-gmt-template-item-actions">
                                <Button appearance="subtle" size="small" icon={<ArrowUpRegular />} aria-label={`上移模板 ${index + 1}`} title="上移" disabled={index === 0} onClick={() => moveTemplate(index, -1)} />
                                <Button appearance="subtle" size="small" icon={<ArrowDownRegular />} aria-label={`下移模板 ${index + 1}`} title="下移" disabled={index === templateDrafts.length - 1} onClick={() => moveTemplate(index, 1)} />
                                <Button appearance="subtle" size="small" icon={<DeleteRegular />} aria-label={`删除模板 ${index + 1}`} title="删除" onClick={() => removeTemplate(index)} />
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                  <aside className="asset-gmt-attachment-section" aria-label="附件设置">
                    <div className="asset-gmt-attachment-head"><span>媒体附件</span></div>
                    <button className="asset-gmt-attachment-box" type="button" disabled={attachmentUploading} onClick={() => fileInputRef.current?.click()}>
                      <DocumentRegular />
                      <span className={selectedAttachment ? "asset-gmt-attachment-name" : "asset-gmt-attachment-empty"}>{attachmentUploading ? "上传中..." : selectedAttachment?.name || "选择图片或文件"}</span>
                    </button>
                    {selectedAttachment && <button className="asset-gmt-link-button asset-gmt-link-danger" type="button" onClick={clearAttachment}>移除附件</button>}
                    <small>单个附件，最大 20 MB</small>
                    <input ref={fileInputRef} accept="*/*" hidden onChange={(event) => { void handleAttachmentPick(event.target.files); event.currentTarget.value = ""; }} type="file" />
                  </aside>
                </div>
              </div>
            )}

            {draft.group_message_config.delivery_mode === "forward" && (
              <div className="asset-gmt-delivery-fields">
                <Field label="频道消息链接" hint="支持公开频道链接和 t.me/c 私有频道消息链接。" full>
                  <Input value={draft.group_message_config.forward_message_url} placeholder="https://t.me/channel/123" onChange={(_, data) => updateGroupConfig({ forward_message_url: data.value })} />
                </Field>
                <p>发送账号需要能够访问来源频道；目标群中会显示原消息的转发来源。</p>
              </div>
            )}

            {draft.group_message_config.delivery_mode === "inline" && (
              <div className="asset-gmt-delivery-fields asset-gmt-inline-fields">
                <Field label="Bot 用户名"><Input value={draft.group_message_config.inline_bot_username} placeholder="@your_bot" onChange={(_, data) => updateGroupConfig({ inline_bot_username: data.value })} /></Field>
                <Field label="结果序号"><Input type="number" min={1} max={100} value={String(draft.group_message_config.inline_result_index)} onChange={(_, data) => updateGroupConfig({ inline_result_index: Math.max(1, positiveInt(data.value, 1)) })} /></Field>
                <Field label="查询关键词"><Input value={draft.group_message_config.inline_query} placeholder="例如：产品A" onChange={(_, data) => updateGroupConfig({ inline_query: data.value })} /></Field>
                <p>支持变量：{'{group_name}'}、{'{task_name}'}、{'{date}'}、{'{time}'}。系统使用当前普通账号查询，并发送第 {draft.group_message_config.inline_result_index} 条结果。</p>
              </div>
            )}
            <div className="asset-gmt-dm-secondary">
              <label className="asset-gmt-check-row asset-gmt-dm-check-row">
                <Checkbox aria-label="启用私聊回复监控" checked={draft.group_message_config.enable_dm_reply} onChange={(_, data) => updateGroupConfig({ enable_dm_reply: Boolean(data.checked) })} />
                <span>
                  <strong>启用私聊回复监控</strong>
                  <small>记录群消息引发的私聊，并支持人工或 AI 接管。</small>
                </span>
              </label>
              {draft.group_message_config.enable_dm_reply ? (
                <div className="asset-gmt-dm-config">
                <div className="asset-gmt-form-grid asset-gmt-form-grid-compact">
                  <Field label="回复模式">
                    <Select value={draft.group_message_config.dm_reply_mode} onChange={(_, data) => updateGroupConfig({ dm_reply_mode: data.value as "manual" | "ai" })}>
                      <option value="manual">人工</option>
                      <option value="ai">AI 接管</option>
                    </Select>
                  </Field>
                  {draft.group_message_config.dm_reply_mode === "ai" && (
                    <>
                      <Field label="知识库来源">
                        <Select value={draft.group_message_config.ai_knowledge_base_source} onChange={(_, data) => updateGroupConfig({ ai_knowledge_base_source: data.value })}>
                          <option value="default">默认知识库</option>
                          <option value="select">选择知识库</option>
                          <option value="custom">自定义输入</option>
                        </Select>
                      </Field>
                      {draft.group_message_config.ai_knowledge_base_source === "select" && (
                        <Field label="知识库">
                          <Select value={String(draft.group_message_config.ai_knowledge_base_id || "")} onChange={(_, data) => updateGroupConfig({ ai_knowledge_base_id: data.value ? Number(data.value) : null })}>
                            <option value="">选择知识库</option>
                            {knowledgeBases.map((kb) => <option key={kb.id} value={kb.id}>{kb.name}</option>)}
                          </Select>
                        </Field>
                      )}
                    </>
                  )}
                </div>
                {draft.group_message_config.dm_reply_mode === "ai" && draft.group_message_config.ai_knowledge_base_source === "custom" && (
                  <Field label="自定义知识库" full>
                    <Textarea rows={4} value={draft.group_message_config.ai_knowledge_base} placeholder="输入自定义知识库内容" onChange={(_, data) => updateGroupConfig({ ai_knowledge_base: data.value })} />
                  </Field>
                )}
                </div>
              ) : null}
            </div>
                </>
              )}
            {isEditing && activeTab === "records" && (
                <section className="asset-gmt-records-panel" aria-label="执行记录">
                  <div className="asset-gmt-records-head">
                    <div>
                      <h3>发送记录</h3>
                      <p>{roundEnded ? "本轮已结束，失败和跳过的记录不会再自动重试。待核实表示送达结果未知。"
                        : editingTask?.status === "paused" ? "任务已暂停，恢复后才会继续调度。"
                        : editingTask?.status === "stopped" ? "任务已停止，当前不会自动重试。"
                        : "发送显示本次结果，后续显示该群本轮安排。重试时间为最早调度时间。"}</p>
                    </div>
                    <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                      <Button
                        appearance="subtle"
                        icon={<ArrowSyncRegular />}
                        disabled={refreshing || checkingId !== null || !onRefreshRecords}
                        onClick={() => void handleRefreshRecords()}
                        aria-label="刷新执行记录"
                        title="刷新执行记录"
                      />
                      <Select
                        aria-label="发送记录状态筛选"
                        className="asset-gmt-record-filter"
                        value={recordFilter}
                        onChange={(_, data) => setRecordFilter(data.value as AssetRecordFilter)}
                      >
                        <option value="all">全部记录</option>
                        <option value="unassigned">本轮未派发</option>
                        <option value="uncertain">待核实</option>
                        <option value="edit_incomplete">编辑未完成</option>
                        <option value="success">成功</option>
                        <option value="failed">失败</option>
                        <option value="skipped">跳过</option>
                        <option value="pending">待发送/发送中</option>
                        <option value="retry">待重试 / 重试中</option>
                        <option value="ended">不再重试</option>
                        <option value="recovered">重试成功</option>
                        <option value="history">历史记录</option>
                      </Select>
                    </div>
                  </div>
                  {checkNotice && <div className="asset-gmt-check-notice" role="status">{checkNotice}</div>}
                  <RestrictedAccountNotice groups={editingTask?.restricted_groups} />
                  <div className="asset-gmt-record-progress">
                    <div className="asset-gmt-record-progress-top">
                      <div className="asset-gmt-progress-heading">
                        <span>{progressName}</span>
                        <strong>{progressPercent}%</strong>
                        {roundEnded && <span className="asset-gmt-round-ended">本轮已结束</span>}
                      </div>
                      <span>{progressLabel}</span>
                    </div>
                    <div className="asset-gmt-record-progress-track" aria-label={progressName} aria-valuetext={progressLabel + "，" + progressPercent + "%"} role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progressPercent}>
                      <span style={{ width: `${progressPercent}%` }} />
                    </div>
                    <div className="asset-gmt-record-progress-meta">
                      {byGroup && <span>达标 {completedTargets} 群{totalTargets > 0 ? "（达标率 " + rate + "%）" : ""}</span>}
                      <span title="本轮至少一次二次确认正文成功的群数 ÷ 本轮目标群数。每群只计一次。">
                        正文确认 {currentGroups.confirmed} 群{totalTargets > 0 ? "（正文确认率 " + confirmedRate + "%）" : ""}
                      </span>
                      <span title="本轮目标中至少有一条执行记录的群，按群去重。">有记录 {currentGroups.attempted} 群</span>
                      <button type="button" className="asset-gmt-unassigned" title="本轮已结束且没有执行记录的目标群，点击查看原因"
                        aria-pressed={showingUnassigned} onClick={() => setRecordFilter(showingUnassigned ? "all" : "unassigned")}>
                        未派发 {currentGroups.unassigned.length} 群
                      </button>
                      <span title={targetProgress.blockedReason || undefined}>{byGroup ? "未达标" : "已终止"} {blockedTargets} 群</span>
                      {byGroup && <span>未结束 {remaining} 群{targetProgress.coolingTargets > 0 ? "（含冷却 " + targetProgress.coolingTargets + " 群）" : ""}</span>}
                      {!byGroup && !roundEnded && <span>冷却中 {targetProgress.coolingTargets} 群</span>}
                      <span className={scheduledRetries > 0 ? "asset-gmt-retry-count" : ""}>待重试 {scheduledRetries} 群</span>
                      {activeRetries > 0 && <span className="asset-gmt-retry-count">重试中 {activeRetries} 群</span>}
                      {reconciling > 0 && <span className="asset-gmt-retry-count">自动核实中 {reconciling} 群</span>}
                      {recordSummary.preflightRetries > 0 && <span>累计发送前重试 {recordSummary.preflightRetries} 次</span>}
                      {networkSwitchCount > 0 && <span>自动换网 {networkSwitchCount} 次</span>}
                    </div>
                  </div>
                  <div className="asset-gmt-record-stats">
                    <span title="所有轮次的真实执行记录。同群多次尝试分别计数，未派发群不计入。"><strong>{recordSummary.total}</strong>累计执行记录（条）</span>
                    <span className="asset-gmt-record-stat-success"><strong>{recordSummary.success}</strong>成功</span>
                    <span className="asset-gmt-record-stat-confirmed" title="二次确认消息仍存在。无法确认的群不纳入确认成功名单。"><strong>{recordSummary.confirmationSuccess}</strong>其中已确认</span>
                    <span className="asset-gmt-record-stat-failed"><strong>{recordSummary.failed}</strong>失败</span>
                    <span className="asset-gmt-record-stat-skipped"><strong>{recordSummary.skipped}</strong>跳过</span>
                    <span><strong>{recordSummary.pending}</strong>待发送/发送中</span>
                  </div>
                  <div className="asset-gmt-record-table" role="table" aria-label="发送记录列表">
                    <div className="asset-gmt-record-row asset-gmt-record-header" role="row">
                      <span>群组 / 账号</span>
                      <span>发送</span>
                      <span>确认</span>
                      <span>后续</span>
                      <span>消息/原因</span>
                      <span>时间（本地）</span>
                      <span>发送内容</span>
                      <span>群限制</span>
                    </div>
                    {showingUnassigned ? (
                      visibleRowCount ? currentGroups.unassigned.slice(recordRange.start - 1, recordRange.end).map(target => (
                        <div className="asset-gmt-record-row" key={target.group_link} role="row">
                          <span className="asset-gmt-record-main" title={target.group_link}>{target.group_name || target.display_link || target.group_link}</span>
                          <span className="asset-gmt-record-status">未派发</span>
                          <span>—</span>
                          <span>本轮结束</span>
                          <span className="asset-gmt-unassigned-reason">{target.blocked_reason || target.error_message || "本轮没有执行记录"}</span>
                        </div>
                      )) : <div className="asset-gmt-record-empty">本轮没有未派发的群</div>
                    ) : paginatedRecords.length === 0 ? (
                      <div className="asset-gmt-record-empty">{records.length ? "没有符合筛选条件的记录" : "任务开始发送后，发送记录会显示在这里。"}</div>
                    ) : (
                      paginatedRecords.map((record) => {
                        const status = assetRecordSendStatus(record);
                        const followUp = followUps.get(record.id)!;
                        const localTime = localRecordTime(record.time);
                        const messageId = String(record.tg_message_id || "").trim();
                        const fallback = record.delivery_status === "edit_interrupted" ? "正文编辑已中断" : "正文编辑失败";
                        const rawReason = status === "success" ? "" : record.error_message || (greetingEditFailed(record) ? fallback : record.reason || "");
                        // Legacy failed attempts carried a retry promise even after the task ended.
                        const reason = status !== "pending" && rawReason.trim() === "网络连接异常，将稍后重试"
                          ? (language === "zh-CN" ? "网络连接异常，本次尝试失败" : "Network error. This attempt failed.")
                          : /the chat is restricted and cannot be used in that request|\b(?:CHAT_RESTRICTED|ChatRestrictedError)\b/i.test(rawReason)
                            ? (language === "zh-CN" ? "当前群受限，无法发送" : "This chat is restricted.")
                            : rawReason;
                        const localizedReason = reason ? localizeGroupMessageRecordReason(reason, language, t) : "";
                        const messageUrl = publicTelegramMessageUrl(record.group_link, record.tg_message_id);
                        const confirmation = assetRecordConfirmation(record);
                        const diagnostics = recordDiagnostics(record);
                        const canCheck = eligibleForRecheck(record, editingTask?.id);
                        const showPartialFailure = Boolean(messageId && status === "failed" && localizedReason);
                        const recordResult = messageId ? `消息 ${messageId}` : localizedReason || "-";
                        const recordResultTitle = showPartialFailure ? `${messageUrl || messageId} · ${localizedReason}` : messageId ? messageUrl || messageId : reason;
                        const groupCopyText = bestRecordGroupCopyText(record);
                        const resultCopyText = messageId ? messageUrl || messageId : reason || localizedReason || "";
                        return (
                          <div className="asset-gmt-record-row" key={record.id} role="row">
                            <div className="asset-gmt-record-identity">
                              <span
                                className="asset-gmt-record-main asset-gmt-record-copyable"
                                onClick={() => void copyRecordText(groupCopyText, "群组")}
                                onKeyDown={(event) => handleCopyKeyDown(event, groupCopyText, "群组")}
                                role="button"
                                tabIndex={0}
                                title={groupCopyText || record.group_name || ""}
                              >
                                {record.group_name || record.group_link || "-"}
                              </span>
                              <span className="asset-gmt-record-muted" title={record.account_phone || ""}>{record.account_phone || "-"}</span>
                            </div>
                            <span><span className={`asset-gmt-record-status asset-gmt-record-status-${status}`}>{status === "pending" ? greetingStage(record) || (record.status === "sending" ? "发送中" : "待发送") : assetRecordStatusLabel(status, t)}</span></span>
                            <span className="asset-gmt-record-check">
                              <span className={`asset-gmt-record-status asset-gmt-record-status-${confirmation.tone}`} title={confirmation.detail}>{confirmation.label}</span>
                              {canCheck && (
                                <button type="button" disabled={editingTask?.status === "running" || busy || refreshing}
                                  title={editingTask?.status === "running" ? "请在任务暂停或结束后核实" : "只读核实原消息，不会重新发送"}
                                  onClick={() => void recheckRecord(record)}>
                                  {checkingId === record.id ? "核实中…" : "重新核实"}
                                </button>
                              )}
                            </span>
                            <span className={"asset-gmt-followup asset-gmt-followup-" + followUp.kind} title={[followUp.detail, diagnostics].filter(Boolean).join("\n")}>
                              <strong>{followUp.label}</strong>
                              {followUp.note && <small>{followUp.note}</small>}
                            </span>
                            <span
                              className="asset-gmt-record-result asset-gmt-record-copyable"
                              style={showPartialFailure ? { whiteSpace: "normal", overflowWrap: "anywhere" } : undefined}
                              onClick={() => void copyRecordText(resultCopyText, messageId ? "消息" : "原因")}
                              onKeyDown={(event) => handleCopyKeyDown(event, resultCopyText, messageId ? "消息" : "原因")}
                              role="button"
                              tabIndex={0}
                              title={[recordResultTitle, diagnostics].filter(Boolean).join("\n")}
                            >
                              {recordResult}
                              {showPartialFailure && <><br />{localizedReason}</>}
                            </span>
                            <span className="asset-gmt-record-time" title={localTime || record.time || ""}>
                              {localTime ? <>{localTime.slice(11)}<small>{localTime.slice(0, 10)}</small></> : record.time || "-"}
                            </span>
                            <span className="asset-gmt-record-content" title={record.message_text || ""}>{record.message_text || "-"}</span>
                            <span className="asset-gmt-record-policy-cell">
                              {(record.manual_policies || []).length > 0 && (
                                <span className="asset-gmt-record-policy-count" title={(record.manual_policies || []).map((policy) => manualPolicyLabel(policy.rule_key)).join("、")}>
                                  已标记 {(record.manual_policies || []).length}
                                </span>
                              )}
                              <Button
                                size="small"
                                appearance="subtle"
                                disabled={!Number(record.tg_resource_id || 0)}
                                title={record.tg_resource_id ? "人工标记该群的发送限制" : "当前记录未关联群资源"}
                                onClick={() => openManualPolicy(record)}
                              >
                                标记限制
                              </Button>
                            </span>
                          </div>
                        );
                      })
                    )}
                  </div>
                  <div className="asset-gmt-pagination">
                    <span>显示 {recordRange.start}-{recordRange.end} / {visibleRowCount} {showingUnassigned ? "个未派发群" : "条记录"} · 第 {visibleRowCount === 0 ? 0 : currentRecordPage} / {visibleRowCount === 0 ? 0 : recordTotalPages} 页</span>
                    <div className="asset-gmt-pagination-actions">
                      <Button size="small" disabled={currentRecordPage <= 1 || visibleRowCount === 0} onClick={() => setRecordPage((p) => Math.max(1, p - 1))}>上一页</Button>
                      <Button size="small" disabled={currentRecordPage >= recordTotalPages || visibleRowCount === 0} onClick={() => setRecordPage((p) => Math.min(recordTotalPages, p + 1))}>下一页</Button>
                    </div>
                  </div>
                </section>
            )}
            {feedback && <div className="form-error">{feedback}</div>}
          </DialogContent>
          <DialogActions className="asset-gmt-dialog-actions">
            {activeTab === "results" ? <>
              <Button appearance="secondary" disabled={busy || refreshing} onClick={handleRefreshRecords}>刷新结果</Button>
              <Button appearance="primary" onClick={onClose}>关闭</Button>
            </> : <>
            <Button appearance="secondary" disabled={busy} onClick={onClose}>取消</Button>
            <Button appearance="secondary" disabled={busy} onClick={() => handleSave("draft")}>{saving ? "保存中..." : isEditing ? "保存" : "保存草稿"}</Button>
            {isEditing && <Button appearance="secondary" icon={<ArrowResetRegular />} disabled={busy} onClick={handleRestart}>{restarting ? "重新开始中..." : "重新开始"}</Button>}
            <Button appearance="primary" disabled={busy} onClick={handleToggleStatus}>{statusButtonLabel}</Button>
            </>}
          </DialogActions>
        </DialogBody>
      <InlineDrawer
        className="asset-gmt-chat-inline-drawer"
        open={chatDrawerOpen}
        position="end"
        size="medium"
      >
        <DrawerHeader className="asset-gmt-chat-drawer-head">
          <DrawerHeaderTitle action={<Button appearance="subtle" disabled={aiTagApplying} onClick={closeChatPreview}>关闭</Button>}>
            群聊预览
          </DrawerHeaderTitle>
          <div className="asset-gmt-chat-drawer-meta">
            <strong title={chatMetadata?.group_name || chatTarget?.group_name || chatTarget?.display_link || chatTarget?.group_link}>{chatMetadata?.group_name || chatTarget?.group_name || chatTarget?.display_link || chatTarget?.group_link || "未选择群组"}</strong>
            <span title={chatTarget?.display_link || chatTarget?.group_link}>{chatTarget?.display_link || chatTarget?.group_link || "-"}</span>
            <div className="asset-gmt-chat-drawer-summary">
              <span>{t("assetGroupMessageDrawer.members")} <b>{chatMetadata?.member_count ?? chatTarget?.member_count ?? 0}</b></span>
              {chatTarget && (
                <span className={`asset-gmt-target-status ${statusClassName(chatMetadata?.availability || chatTarget.availability)}`}>
                  {translateTargetAvailability(chatMetadata?.availability || chatTarget.availability, t)}
                </span>
              )}
              <span>{t("assetGroupMessageDrawer.candidateAccounts", { count: (chatTarget?.candidate_account_ids || []).length })}</span>
              {chatPreview?.account_id && <span>{t("assetGroupMessageDrawer.selectedAccount", { account: chatPreview.account_label || chatPreview.account_id })}</span>}
            </div>
          </div>
        </DrawerHeader>
        <DrawerBody className="asset-gmt-chat-drawer-body">
          {chatPreview?.metadata_warning && chatPreview.metadata_warning_code !== "resource_tags_load_failed" && (
            <div className="asset-gmt-chat-resource-warning" role="status">
              <strong>{chatPreview.metadata_warning_code === "RESOURCE_ID_MISSING" ? t("assetGroupMessageDrawer.noResourceTitle") : t("assetGroupMessageDrawer.metadataWarningTitle")}</strong>
              <span>{chatPreview.metadata_warning_code === "RESOURCE_ID_MISSING" ? t("assetGroupMessageDrawer.noResourceHint") : t("assetGroupMessageDrawer.metadataWarningHint")}</span>
            </div>
          )}
          {currentPreviewStage && (
            <div className={`asset-gmt-chat-live-status asset-gmt-chat-live-status-${currentPreviewStage.status || "active"}`} role="status" aria-live="polite" aria-label={t("assetGroupMessageDrawer.previewStatus")}>
              <span>{currentPreviewStageStatus}</span>
              <p>{currentPreviewStageMessage}</p>
            </div>
          )}

          <section className="asset-gmt-chat-tags-panel" aria-label={t("assetGroupMessageDrawer.tagsTitle")}>
            <div className="asset-gmt-chat-tags-heading">
              <strong>{t("assetGroupMessageDrawer.tagsTitle")}</strong>
              <small>{t("assetGroupMessageDrawer.tagsHint")}</small>
              <Button
                size="small"
                appearance="subtle"
                disabled={resourceTagEditingDisabled || !resourceTagOptionsReady || resourceTagsLoading || resourceTagsSaving || quickTagCreating || aiTagAnalyzing || aiTagApplying}
                onClick={() => void analyzeAiTags()}
              >
                {aiTagAnalyzing ? t("assetGroupMessageDrawer.aiTagAnalyzing") : t("assetGroupMessageDrawer.aiSuggestTags")}
              </Button>
            </div>
            {resourceTags.length > 0 ? (
              <div className="asset-gmt-chat-tag-chips" role="list" aria-label={t("assetGroupMessageDrawer.currentTags")}>
                {resourceTags.map((tag) => (
                  <span
                    key={tag.id}
                    role="listitem"
                    style={{ borderColor: tag.color, color: tag.color }}
                    title={tag.is_system ? t("assetGroupMessageDrawer.systemTagLocked") : tag.name}
                    aria-label={tag.is_system ? `${tag.name}. ${t("assetGroupMessageDrawer.systemTagLocked")}` : tag.name}
                  >
                    {tag.is_system ? <span className="asset-gmt-chat-tag-lock" aria-hidden="true">🔒</span> : null}
                    <span className="asset-gmt-chat-tag-name">{tag.name}</span>
                  </span>
                ))}
              </div>
            ) : (
              <small className="asset-gmt-chat-tag-empty">{resourceTagsLoading ? t("assetGroupMessageDrawer.tagsLoading") : t("assetGroupMessageDrawer.noTags")}</small>
            )}
            {resourceTagEditingDisabled ? (
              <div className="asset-gmt-chat-resource-disabled">
                {resourceTagDisabledText}
              </div>
            ) : (
              <>
                <div className="asset-gmt-chat-tag-controls">
                  <Dropdown
                    multiselect
                    className="asset-gmt-chat-tag-picker"
                    aria-label={t("assetGroupMessageDrawer.selectTags")}
                    placeholder={resourceTagsLoading ? t("assetGroupMessageDrawer.tagsLoading") : t("assetGroupMessageDrawer.selectTags")}
                    value={t("assetGroupMessageDrawer.selectedTagCount", { count: selectedResourceTagIds.length })}
                    selectedOptions={selectedResourceTagIds.map(String)}
                    disabled={chatPreviewLoading || !chatPreview || !resourceTagsReady || resourceTagsLoading || resourceTagsSaving || quickTagCreating || aiTagApplying}
                    onOptionSelect={(_, data) => {
                      if (resourceTagsSavingRef.current) return;
                      const selected = data.selectedOptions.map(Number).filter((tagId) => Number.isFinite(tagId) && tagId > 0);
                      const nextSelectedTagIds = Array.from(new Set([...selected, ...lockedResourceTagIds]));
                      const selectionChanged = nextSelectedTagIds.length !== selectedResourceTagIds.length
                        || nextSelectedTagIds.some((tagId) => !selectedResourceTagIds.includes(tagId));
                      if (!selectionChanged) return;
                      setSelectedResourceTagIds(nextSelectedTagIds);
                      void saveResourceTags(nextSelectedTagIds);
                    }}
                  >
                    {resourceTagOptions.map((tag) => (
                      <Option
                        key={tag.id}
                        value={String(tag.id)}
                        text={tag.name}
                        aria-label={tag.is_system ? `${tag.name}. ${t("assetGroupMessageDrawer.systemTagLocked")}` : tag.name}
                        disabled={Boolean(tag.is_system)}
                      >
                        {tag.is_system ? <><span aria-hidden="true">🔒 </span>{tag.name}</> : tag.name}
                      </Option>
                    ))}
                  </Dropdown>
                  <Input
                    className="asset-gmt-chat-quick-tag-input"
                    size="small"
                    value={quickTagName}
                    maxLength={80}
                    aria-label={t("assetGroupMessageDrawer.newTagName")}
                    placeholder={t("assetGroupMessageDrawer.newTagPlaceholder")}
                    disabled={chatPreviewLoading || !chatPreview || !resourceTagsReady || quickTagCreating || resourceTagsSaving || aiTagApplying}
                    onChange={(_, data) => setQuickTagName(data.value)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" && !event.nativeEvent.isComposing) {
                        event.preventDefault();
                        void quickCreateResourceTag();
                      }
                    }}
                  />
                  <Button size="small" disabled={chatPreviewLoading || !chatPreview || !resourceTagsReady || !quickTagName.trim() || quickTagCreating || resourceTagsSaving || aiTagApplying} onClick={() => void quickCreateResourceTag()}>
                    {quickTagCreating ? t("assetGroupMessageDrawer.creatingTag") : t("assetGroupMessageDrawer.createAndAdd")}
                  </Button>
                </div>
              </>
            )}
            {aiTagPanelOpen && (
              <section
                className="asset-gmt-ai-tag-panel"
                aria-labelledby="asset-gmt-ai-tag-panel-title"
              >
                <div className="asset-gmt-ai-tag-panel-heading">
                  <strong id="asset-gmt-ai-tag-panel-title">{t("assetGroupMessageDrawer.aiTagPanelTitle")}</strong>
                  <p className="asset-gmt-ai-tag-hint">{t("assetGroupMessageDrawer.aiTagPanelHint")}</p>
                </div>
                {aiTagError && <div className="form-error" role="alert">{aiTagError}</div>}
                {aiTagAnalyzing ? (
                  <p className="asset-gmt-ai-tag-status" role="status">{t("assetGroupMessageDrawer.aiTagAnalyzing")}</p>
                ) : aiTagSuggestions.length > 0 ? (
                  <div className="asset-gmt-ai-tag-list">
                    {aiTagSuggestions.map((suggestion) => {
                      const key = aiTagSuggestionKey(suggestion);
                      return (
                        <label key={key} className="asset-gmt-ai-tag-option">
                          <Checkbox
                            aria-label={`${suggestion.name} · ${suggestion.kind === "existing" ? t("assetGroupMessageDrawer.aiTagExisting") : t("assetGroupMessageDrawer.aiTagNew")}`}
                            checked={selectedAiTagKeys.has(key)}
                            disabled={aiTagApplying}
                            onChange={(_, data) => setSelectedAiTagKeys((current) => {
                              const next = new Set(current);
                              if (data.checked) next.add(key); else next.delete(key);
                              return next;
                            })}
                          />
                          <span>{suggestion.name}</span>
                          <small className={`asset-gmt-ai-tag-kind asset-gmt-ai-tag-kind-${suggestion.kind}`}>
                            {suggestion.kind === "existing" ? t("assetGroupMessageDrawer.aiTagExisting") : t("assetGroupMessageDrawer.aiTagNew")}
                          </small>
                        </label>
                      );
                    })}
                  </div>
                ) : !aiTagError ? (
                  <div className="asset-gmt-ai-tag-empty" role="status">{t("assetGroupMessageDrawer.aiTagEmpty")}</div>
                ) : null}
                <div className="asset-gmt-ai-tag-actions">
                  <Button size="small" disabled={aiTagAnalyzing || aiTagApplying} onClick={() => void analyzeAiTags()}>
                    {aiTagAnalyzing ? t("assetGroupMessageDrawer.aiTagAnalyzing") : t("assetGroupMessageDrawer.aiTagRetry")}
                  </Button>
                  <Button size="small" appearance="primary" disabled={aiTagAnalyzing || aiTagApplying || selectedAiTagKeys.size === 0} onClick={() => void applyAiTags()}>
                    {aiTagApplying ? t("assetGroupMessageDrawer.aiTagApplying") : t("assetGroupMessageDrawer.aiTagConfirm")}
                  </Button>
                  <Button
                    size="small"
                    disabled={aiTagApplying}
                    onClick={() => {
                      aiTagRequestRef.current += 1;
                      setAiTagPanelOpen(false);
                      setAiTagSuggestions([]);
                      setSelectedAiTagKeys(new Set());
                      setAiTagAnalyzing(false);
                      setAiTagError("");
                    }}
                  >
                    {t("assetGroupMessageDrawer.aiTagCancel")}
                  </Button>
                </div>
              </section>
            )}
            {resourceTagFeedback && (
              <div className={`asset-gmt-chat-tag-feedback asset-gmt-chat-tag-feedback-${resourceTagFeedback.tone}`} role="status">
                {resourceTagFeedback.text}
              </div>
            )}
          </section>
          <section className="asset-gmt-ad-preview-panel" aria-labelledby="asset-gmt-ad-preview-title">
            <div className="asset-gmt-ad-preview-heading">
              <div>
                <strong id="asset-gmt-ad-preview-title">{t("assetGroupMessageDrawer.adPreviewTitle")}</strong>
                <p>{t("assetGroupMessageDrawer.adPreviewHint")}</p>
              </div>
              <small>{t("assetGroupMessageDrawer.adSampleCount", { count: drawerAdSampleCount })}</small>
            </div>
            <Textarea
              value={drawerAdPrompt}
              maxLength={4000}
              resize="vertical"
              aria-label={t("assetGroupMessageDrawer.adPromptLabel")}
              placeholder={t("assetGroupMessageDrawer.adPromptPlaceholder")}
              disabled={drawerAdLoading}
              onChange={(_, data) => setDrawerAdPrompt(data.value)}
            />
            {drawerAdSampleCount === 0 && chatPreview && (
              <div className="asset-gmt-ad-preview-notice" role="status">{t("assetGroupMessageDrawer.adSamplesInsufficient")}</div>
            )}
            {drawerProfileError && <div className="form-error" role="alert">{drawerProfileError}</div>}
            <div className="asset-gmt-ad-preview-actions">
              <Button
                appearance="primary"
                disabled={drawerProfileLoading || drawerAdLoading || chatPreviewLoading || !chatPreview || drawerAdSampleCount === 0}
                onClick={() => void analyzeDrawerGroupProfile()}
              >
                {drawerProfileLoading ? t("assetGroupMessageDrawer.profileAnalyzing") : t("assetGroupMessageDrawer.profileAnalyze")}
              </Button>
              <Button
                appearance="primary"
                disabled={drawerProfileLoading || drawerAdLoading || !drawerAdProfile || !drawerAdPrompt.trim()}
                onClick={() => void generateDrawerAdPreview()}
              >
                {drawerAdLoading ? t("assetGroupMessageDrawer.adGenerating") : t("assetGroupMessageDrawer.adGenerate")}
              </Button>
            </div>
            {drawerProfileLoading && <p className="asset-gmt-ad-preview-status" role="status">{t("assetGroupMessageDrawer.profileAnalyzingHint")}</p>}
            {drawerAdLoading && <p className="asset-gmt-ad-preview-status" role="status">{t("assetGroupMessageDrawer.adGeneratingHint")}</p>}
            {drawerAdError && <div className="form-error" role="alert">{drawerAdError}</div>}
            {(drawerAdProfile || drawerAdMessage) && (
              <div className="asset-gmt-ad-preview-result">
                {drawerAdProfile && <div className="asset-gmt-ad-profile-card">
                  <strong>{t("assetGroupMessageDrawer.adProfileTitle")}</strong>
                  <p>{drawerAdProfile.summary}</p>
                  <dl>
                    <div><dt>{t("assetGroupMessageDrawer.adTopics")}</dt><dd>{drawerAdProfile.topics.join(" · ") || "-"}</dd></div>
                    <div><dt>{t("assetGroupMessageDrawer.adTone")}</dt><dd>{drawerAdProfile.tone || "-"}</dd></div>
                    <div><dt>{t("assetGroupMessageDrawer.adTolerance")}</dt><dd>{drawerAdProfile.ad_tolerance || "-"}</dd></div>
                    <div><dt>{t("assetGroupMessageDrawer.adActivity")}</dt><dd>{drawerAdProfile.activity_level || "-"}</dd></div>
                  </dl>
                </div>}
                {drawerAdMessage && <div className="asset-gmt-ad-message-card">
                  <strong>{t("assetGroupMessageDrawer.adMessageTitle")}</strong>
                  <p>{drawerAdMessage}</p>
                </div>}
              </div>
            )}
          </section>
          {!chatPreviewLoading && chatPreviewError && <div className="asset-gmt-chat-state asset-gmt-chat-state-error">{chatPreviewError}</div>}
          {!chatPreviewLoading && !chatPreviewError && chatPreview && chatPreview.items.length === 0 && (
            <div className="asset-gmt-chat-state">最近没有可显示的文本消息，或当前候选账号无法读取消息。</div>
          )}
          {!chatPreviewLoading && !chatPreviewError && chatPreview && chatPreview.items.length > 0 && (
            <div className="asset-gmt-chat-message-list" aria-label="最近群聊消息列表">
              {chatPreview.items.map((message, index) => {
                const senderLabel = String(message.sender_name || message.sender_id || "未知成员");
                return (
                  <article key={`${String(message.id ?? "message")}-${index}`} className={message.outgoing ? "asset-gmt-chat-message asset-gmt-chat-message-outgoing" : "asset-gmt-chat-message"}>
                    <div className="asset-gmt-chat-avatar" style={chatAvatarStyle(message)} aria-hidden="true">
                      {chatAvatarInitials(message)}
                      {message.avatar_url && (
                        <img
                          alt=""
                          loading="lazy"
                          src={message.avatar_url}
                          onError={(event) => { event.currentTarget.style.display = "none"; }}
                        />
                      )}
                    </div>
                    <div className="asset-gmt-chat-bubble">
                      <header>
                        <strong title={senderLabel}>{senderLabel}</strong>
                        <span>{formatChatPreviewTime(message.date)}</span>
                      </header>
                      <p>{message.text || (message.has_media ? "[媒体消息]" : "[空消息]")}</p>
                      {(message.outgoing || message.has_media) && <footer>{message.outgoing ? "本账号发出" : ""}{message.outgoing && message.has_media ? " · " : ""}{message.has_media ? "包含媒体" : ""}</footer>}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </DrawerBody>
        <DrawerFooter className="asset-gmt-chat-drawer-footer">
          <Button
            disabled={!chatTarget || chatPreviewLoading || resourceTagsSaving || quickTagCreating || aiTagAnalyzing || aiTagApplying}
            onClick={() => chatTarget && void loadChatPreview(chatTarget)}
          >
            {chatPreviewLoading ? t("assetGroupMessageDrawer.refreshing") : t("assetGroupMessageDrawer.refresh")}
          </Button>
          <Button disabled={aiTagApplying} onClick={closeChatPreview}>关闭</Button>
        </DrawerFooter>
      </InlineDrawer>
      </DialogSurface>
      </Dialog>
      <Dialog open={Boolean(policyRecord)} onOpenChange={(_, data) => { if (!data.open && !policySaving) setPolicyRecord(null); }}>
        <DialogSurface className="asset-gmt-policy-dialog">
          <DialogBody>
            <DialogTitle>人工标记群限制</DialogTitle>
            <DialogContent>
              <div className="asset-gmt-policy-context">
                <strong>{policyRecord?.group_name || policyRecord?.group_link || "未识别群组"}</strong>
                <span>{policyRecord?.group_link || "-"}</span>
                {(policyRecord?.error_message || policyRecord?.reason) && <p>{policyRecord.error_message || policyRecord.reason}</p>}
              </div>
              {(policyRecord?.manual_policies || []).length > 0 && (
                <section className="asset-gmt-policy-existing">
                  <strong>已有标记</strong>
                  <div>
                    {(policyRecord?.manual_policies || []).map((policy) => (
                      <span key={policy.id}>
                        <span title={manualPolicySummary(policy)}>{manualPolicyLabel(policy.rule_key)}{policy.account_id ? ` · 账号 #${policy.account_id}` : " · 整个群"}</span>
                        <Button
                          size="small"
                          appearance="subtle"
                          icon={<DeleteRegular />}
                          disabled={policySaving}
                          aria-label={`删除${manualPolicyLabel(policy.rule_key)}`}
                          title={`删除${manualPolicyLabel(policy.rule_key)}`}
                          onClick={() => void deleteManualPolicy(policy)}
                        />
                      </span>
                    ))}
                  </div>
                </section>
              )}
              <div className="asset-gmt-policy-form">
                <Field label="限制类型">
                  <Select value={policyRuleKey} onChange={(_, data) => { setPolicyRuleKey(data.value); setPolicyParameter(""); }}>
                    {MANUAL_POLICY_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                  </Select>
                </Field>
                <Field label="作用范围">
                  <Select value={policyScope} onChange={(_, data) => setPolicyScope(data.value as "group" | "account")}>
                    <option value="group">整个群</option>
                    <option value="account" disabled={!Number(policyRecord?.account_id || 0)}>仅当前账号</option>
                  </Select>
                </Field>
                <Field label="策略建议">
                  <Select value={policyAction} onChange={(_, data) => setPolicyAction(data.value)}>
                    <option value="warn">仅提示</option>
                    <option value="exclude">建议排除</option>
                    <option value="fallback">建议使用兼容素材</option>
                    <option value="cooldown">建议等待后再发送</option>
                  </Select>
                </Field>
                {["content.text_length", "frequency.rate", "account.new_member"].includes(policyRuleKey) && (
                  <Field label={manualPolicyParameterLabel(policyRuleKey)}>
                    <Input type="number" min={1} value={policyParameter} onChange={(_, data) => setPolicyParameter(data.value)} />
                  </Field>
                )}
                <Field label="失效时间" hint="不填写表示长期有效">
                  <Input type="datetime-local" value={policyExpiresAt} onChange={(_, data) => setPolicyExpiresAt(data.value)} />
                </Field>
                <Field label="人工核查备注" full>
                  <Textarea rows={4} value={policyNote} placeholder="记录机器人提示、处罚情况或人工核查结论" onChange={(_, data) => setPolicyNote(data.value)} />
                </Field>
              </div>
            </DialogContent>
            <DialogActions>
              <Button appearance="secondary" disabled={policySaving} onClick={() => setPolicyRecord(null)}>取消</Button>
              <Button appearance="primary" disabled={policySaving || !policyRecord?.tg_resource_id} onClick={() => void saveManualPolicy()}>
                {policySaving ? "保存中..." : "保存限制"}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
    </>
  );
}
