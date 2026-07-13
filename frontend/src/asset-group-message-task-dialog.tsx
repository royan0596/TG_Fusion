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
  OverlayDrawer,
  Select,
  Tab,
  TabList,
  Textarea,
} from "@fluentui/react-components";
import { Toolbar, ToolbarButton } from "@fluentui/react-toolbar";
import { ArrowSyncRegular } from "@fluentui/react-icons";
import { useI18n } from "./i18n";
import { localizeGroupMessageRecordReason, type GroupMessageRecord } from "./group-message-task-dialog";
import type { TgResourceCategory } from "./tg-resource-types";

type AccountGroup = { id: number; name: string };
type KnowledgeBase = { id: number; name: string; is_default?: boolean | number };
type PreviewTarget = {
  tg_resource_id?: number | null;
  group_link: string;
  display_link?: string;
  group_name?: string;
  member_count?: number;
  availability?: string;
  resource_tags?: ResourceTag[];
  candidate_account_ids?: number[];
  send_count?: number;
  failed_count?: number;
  skipped_count?: number;
  status?: string;
};
type AttachmentKind = "file" | "image";
type Attachment = { kind: AttachmentKind; name: string; url?: string };
type Translate = (key: string, params?: Record<string, string | number>) => string;
type AssetDialogTab = "config" | "records";
type AssetRecordFilter = "all" | "success" | "failed" | "skipped" | "pending";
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

export type AssetGroupMessageTaskPayload = {
  id?: number;
  name: string;
  description: string;
  account_group_ids: number[];
  selected_group_links?: string[];
  targets?: PreviewTarget[];
  asset_group_message_config: {
    account_group_ids: number[];
    target_statuses: string[];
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
    per_account_send_limit: number;
    end_condition: "success_total" | "per_group_complete";
    recurring_target_strategy: "repeat_interval" | "prefer_unseen";
  };
  group_message_config: {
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
  statusChanging?: boolean;
  activeTab?: AssetDialogTab;
  onClose: () => void;
  onSave: (payload: AssetGroupMessageTaskPayload, nextStatus: "draft" | "running") => Promise<{ ok: boolean; id?: number }>;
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
    tag_ids: [],
    min_member_count: 0,
    max_member_count: 0,
    synced_within_days: 0,
    batch_size: 10,
    batch_interval_seconds: 60,
    total_success_target: 100,
    per_group_send_limit: 1,
    unlimited_per_group: false,
    repeat_interval_seconds: 3600,
    account_interval_seconds: 60,
    per_account_send_limit: 0,
    end_condition: "success_total",
    recurring_target_strategy: "repeat_interval",
  },
  group_message_config: {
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

function templateText(value: unknown): string {
  return Array.isArray(value) ? value.join("\n") : String(value || "");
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

function normalizeAssetRecordStatus(status: string | undefined): Exclude<AssetRecordFilter, "all"> {
  const normalized = (status || "").toLowerCase();
  if (normalized === "sent" || normalized === "success") return "success";
  if (normalized === "skipped" || normalized === "skip") return "skipped";
  if (normalized === "failed" || normalized === "fail" || normalized === "error") return "failed";
  return "pending";
}

function assetRecordStatusLabel(status: Exclude<AssetRecordFilter, "all">, t: Translate) {
  if (status === "success") return t("groupMessageDialog.recordSuccess");
  if (status === "failed") return t("groupMessageDialog.recordFailed");
  if (status === "skipped") return t("groupMessageDialog.recordSkipped");
  return t("groupMessageDialog.recordPending");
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

function SectionHeader({ title, actions }: { title: string; actions?: ReactNode }) {
  return (
    <div className="asset-gmt-section-head">
      <h3>{title}</h3>
      {actions && <div className="asset-gmt-section-actions">{actions}</div>}
    </div>
  );
}

function Field({ label, hint, full, children }: { label: string; hint?: string; full?: boolean; children: ReactNode }) {
  return (
    <label className={full ? "asset-gmt-field asset-gmt-field-full" : "asset-gmt-field"}>
      <span>{label}</span>
      {children}
      {hint && <em>{hint}</em>}
    </label>
  );
}



export function AssetGroupMessageTaskDialog({ open, apiBase, accountGroups, knowledgeBases, editingTask, records = [], saving, starting, statusChanging, activeTab: externalActiveTab, onClose, onSave, onSetStatus, onTabChange, onRefreshRecords }: Props) {
  const { language, t } = useI18n();
  const [draft, setDraft] = useState<AssetGroupMessageTaskPayload>(DEFAULT_PAYLOAD);
  const [templatesText, setTemplatesText] = useState(DEFAULT_PAYLOAD.group_message_config.templates.join("\n"));
  const [tagText, setTagText] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [preview, setPreview] = useState<{ total: number; account_count: number; items: PreviewTarget[] } | null>(null);
  const [selectedTargetLinks, setSelectedTargetLinks] = useState<Set<string>>(new Set());
  const [targetPage, setTargetPage] = useState(1);
  const [selectedAttachment, setSelectedAttachment] = useState<Attachment | null>(null);
  const [internalActiveTab, setInternalActiveTab] = useState<AssetDialogTab>("config");
  const activeTab = externalActiveTab ?? internalActiveTab;
  const [recordFilter, setRecordFilter] = useState<AssetRecordFilter>("all");
  const [recordPage, setRecordPage] = useState(1);
  const [feedback, setFeedback] = useState("");
  const [copyNotice, setCopyNotice] = useState<{ text: string; tone: "success" | "error" } | null>(null);
  const [refreshing, setRefreshing] = useState(false);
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
  const copyNoticeTimerRef = useRef<number | null>(null);
  const chatPreviewRequestRef = useRef(0);
  const aiTagRequestRef = useRef(0);
  const drawerAdRequestRef = useRef(0);
  const resourceTagsSavingRef = useRef(false);

  useEffect(() => {
    if (!open) {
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
    const assetConfig = { ...DEFAULT_PAYLOAD.asset_group_message_config, ...(editingTask?.asset_group_message_config || {}) };
    const accountGroupIds = idList(editingTask?.account_group_ids || assetConfig.account_group_ids);
    assetConfig.account_group_ids = accountGroupIds;
    assetConfig.tag_ids = idList(assetConfig.tag_ids);
    assetConfig.unlimited_per_group = Boolean(assetConfig.unlimited_per_group);
    if (assetConfig.unlimited_per_group) {
      assetConfig.per_group_send_limit = 0;
    }
    const groupConfig = { ...DEFAULT_PAYLOAD.group_message_config, ...(editingTask?.group_message_config || {}) };
    groupConfig.enable_group_profile = Boolean(groupConfig.enable_group_profile);
    setDraft({ ...DEFAULT_PAYLOAD, ...editingTask, account_group_ids: accountGroupIds, asset_group_message_config: assetConfig, group_message_config: groupConfig } as AssetGroupMessageTaskPayload);
    setTemplatesText(templateText(groupConfig.templates));
    setTagText(assetConfig.tag_ids.join(","));
    const editingTargets = Array.isArray(editingTask?.targets)
      ? editingTask.targets.filter((target): target is PreviewTarget => Boolean(target?.group_link))
      : [];
    if (editingTargets.length > 0) {
      const accountIds = new Set<number>();
      editingTargets.forEach((target) => idList(target.candidate_account_ids).forEach((accountId) => accountIds.add(accountId)));
      setPreview({ total: editingTargets.length, account_count: accountIds.size, items: editingTargets });
      setSelectedTargetLinks(new Set(editingTargets.map((target) => target.group_link)));
    } else {
      setPreview(null);
      setSelectedTargetLinks(new Set());
    }
    setTargetPage(1);
    setSelectedAttachment(null);
    setInternalActiveTab("config");
    setRecordFilter("all");
    setRecordPage(1);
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
  }, [open, editingTask]);

  useEffect(() => () => {
    if (copyNoticeTimerRef.current !== null) {
      window.clearTimeout(copyNoticeTimerRef.current);
    }
  }, []);

  useEffect(() => {
    if (!editingTask?.id && activeTab === "records") {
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

  function updateGroupConfig(patch: Partial<AssetGroupMessageTaskPayload["group_message_config"]>) {
    setDraft((current) => ({ ...current, group_message_config: { ...current.group_message_config, ...patch } }));
  }

  function payloadForSave(): AssetGroupMessageTaskPayload {
    const tagIds = idList(tagText.split(/[,，\s]+/));
    const templates = templatesText.split(/\n+/).map((item) => item.trim()).filter(Boolean);
    const perGroupLimit = positiveInt(draft.asset_group_message_config.per_group_send_limit, DEFAULT_PAYLOAD.asset_group_message_config.per_group_send_limit);
    return {
      ...draft,
      selected_group_links: preview ? Array.from(selectedTargetLinks) : undefined,
      asset_group_message_config: {
        ...draft.asset_group_message_config,
        account_group_ids: draft.account_group_ids,
        tag_ids: tagIds,
        per_group_send_limit: perGroupLimit,
        unlimited_per_group: perGroupLimit === 0,
      },
      group_message_config: { ...draft.group_message_config, templates },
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

  function handleAttachmentPick(_kind: AttachmentKind, files: FileList | null) {
    if (!files?.length) return;
    const file = Array.from(files)[0];
    if (!file) return;
    setSelectedAttachment((current) => {
      if (current?.url) window.URL.revokeObjectURL(current.url);
      const kind: AttachmentKind = file.type.startsWith("image/") ? "image" : "file";
      return {
        kind,
        name: file.name,
        url: kind === "image" ? window.URL.createObjectURL(file) : undefined,
      };
    });
  }

  function clearAttachment() {
    setSelectedAttachment((current) => {
      if (current?.url) window.URL.revokeObjectURL(current.url);
      return null;
    });
  }

  const paginatedTargets = useMemo(() => {
    if (!preview) return [];
    const start = (targetPage - 1) * TARGET_PAGE_SIZE;
    return preview.items.slice(start, start + TARGET_PAGE_SIZE);
  }, [preview, targetPage]);

  const loadedTargetLinks = useMemo(() => {
    return Array.from(new Set((preview?.items || []).map((item) => item.group_link).filter(Boolean)));
  }, [preview]);

  const selectedLoadedTargetCount = useMemo(() => {
    return loadedTargetLinks.filter((link) => selectedTargetLinks.has(link)).length;
  }, [loadedTargetLinks, selectedTargetLinks]);

  const allLoadedTargetsSelected = loadedTargetLinks.length > 0 && selectedLoadedTargetCount === loadedTargetLinks.length;
  const someLoadedTargetsSelected = selectedLoadedTargetCount > 0 && selectedLoadedTargetCount < loadedTargetLinks.length;

  useEffect(() => {
    if (targetSelectAllRef.current) {
      targetSelectAllRef.current.indeterminate = someLoadedTargetsSelected;
    }
  }, [someLoadedTargetsSelected, loadedTargetLinks.length]);

  function toggleAllLoadedTargets() {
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

  const targetRange = useMemo(() => {
    if (!preview || preview.items.length === 0) return { start: 0, end: 0 };
    const start = (targetPage - 1) * TARGET_PAGE_SIZE + 1;
    return { start, end: Math.min(start + TARGET_PAGE_SIZE - 1, preview.items.length) };
  }, [preview, targetPage]);

  const targetTotalPages = useMemo(() => {
    if (!preview) return 0;
    return Math.ceil(preview.items.length / TARGET_PAGE_SIZE);
  }, [preview]);

  const recordSummary = useMemo(() => {
    const summary = { total: records.length, success: 0, failed: 0, skipped: 0, pending: 0 };
    records.forEach((record) => {
      summary[normalizeAssetRecordStatus(record.status)] += 1;
    });
    return summary;
  }, [records]);

  const targetProgress = useMemo(() => {
    const targets = Array.isArray(editingTask?.targets) ? editingTask.targets : [];
    const success = targets.reduce((sum, target) => sum + positiveInt(target.send_count, 0), 0);
    const failed = targets.reduce((sum, target) => sum + positiveInt(target.failed_count, 0), 0);
    const skipped = targets.reduce((sum, target) => sum + positiveInt(target.skipped_count, 0), 0);
    const completedTargets = targets.filter((target) => String(target.status || "") === "completed").length;
    return { totalTargets: targets.length, success, failed, skipped, completedTargets };
  }, [editingTask?.targets]);

  const filteredRecords = useMemo(() => {
    if (recordFilter === "all") return records;
    return records.filter((record) => normalizeAssetRecordStatus(record.status) === recordFilter);
  }, [records, recordFilter]);

  const recordTotalPages = Math.max(1, Math.ceil(filteredRecords.length / RECORD_PAGE_SIZE));
  const currentRecordPage = Math.min(recordPage, recordTotalPages);
  const paginatedRecords = useMemo(() => {
    const start = (currentRecordPage - 1) * RECORD_PAGE_SIZE;
    return filteredRecords.slice(start, start + RECORD_PAGE_SIZE);
  }, [filteredRecords, currentRecordPage]);
  const recordRange = filteredRecords.length === 0
    ? { start: 0, end: 0 }
    : {
        start: (currentRecordPage - 1) * RECORD_PAGE_SIZE + 1,
        end: Math.min(currentRecordPage * RECORD_PAGE_SIZE, filteredRecords.length),
      };
  const goalTotal = draft.asset_group_message_config.end_condition === "success_total"
    ? Math.max(1, positiveInt(draft.asset_group_message_config.total_success_target, DEFAULT_PAYLOAD.asset_group_message_config.total_success_target))
    : Math.max(1, targetProgress.totalTargets);
  const goalDone = draft.asset_group_message_config.end_condition === "success_total"
    ? recordSummary.success
    : targetProgress.completedTargets;
  const progressPercent = goalTotal > 0
    ? Math.min(100, Math.round((goalDone / goalTotal) * 10000) / 100)
    : 0;
  const progressLabel = draft.asset_group_message_config.end_condition === "success_total"
    ? `成功发送 ${goalDone} / ${goalTotal}`
    : `完成目标群 ${goalDone} / ${targetProgress.totalTargets}`;
  useEffect(() => {
    setRecordPage(1);
  }, [recordFilter, records.length]);

  async function handleRefreshRecords() {
    if (!onRefreshRecords) return;
    setRefreshing(true);
    try {
      await onRefreshRecords();
    } finally {
      setRefreshing(false);
    }
  }

  function applyConfirmedGroupMetadata(target: PreviewTarget, metadata: GroupMetadata | null) {
    if (!metadata) return;
    const patch: Partial<PreviewTarget> = {
      group_name: metadata.group_name || target.group_name,
      member_count: Number(metadata.member_count) || 0,
      availability: metadata.availability || target.availability,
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
  }

  function openChatPreview(target: PreviewTarget) {
    aiTagRequestRef.current += 1;
    drawerAdRequestRef.current += 1;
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
    setPreviewLoading(true);
    setFeedback("");
    try {
      const response = await fetch(`${apiBase}/api/tasks/asset-group-message/preview-targets`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payloadForSave()),
      });
      const data = await response.json();
      if (!data?.ok) throw new Error(feedbackText(data?.message, "预览失败"));
      setPreview({ total: Number(data.total) || 0, account_count: Number(data.account_count) || 0, items: data.items || [] });
      setTargetPage(1);
    } catch (exc) {
      setFeedback(feedbackText(exc instanceof Error ? exc.message : exc, "预览失败"));
    } finally {
      setPreviewLoading(false);
    }
  }

  function handleToggleStatus() {
    if (editingTask?.id && onSetStatus) {
      void onSetStatus(editingTask.id, editingTask.status === "running" ? "stopped" : "running");
      return;
    }
    void onSave(payloadForSave(), "running");
  }

  const isEditing = Boolean(editingTask?.id);
  const busy = saving || starting || statusChanging;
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
              </TabList>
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
            <div className="asset-gmt-target-pool-row">
              <Field label="账号组">
                <Dropdown
                  multiselect
                  value={selectedGroupNames.join(", ")}
                  selectedOptions={draft.account_group_ids.map(String)}
                  placeholder="选择一个或多个账号组"
                  onOptionSelect={(_, data) => {
                    const ids = data.selectedOptions.map(Number).filter((item) => Number.isFinite(item) && item > 0);
                    updateAssetConfig({ account_group_ids: ids });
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
                  <span>共 {preview.total} 个群，涉及 {preview.account_count} 个账号</span>
                  {selectedTargetLinks.size > 0 && <span>已选择 {selectedTargetLinks.size} 个</span>}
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
                  </div>
                  {paginatedTargets.map((item, index) => (
                    <div
                      key={item.group_link}
                      className="asset-gmt-target-item"
                      role="row"
                      tabIndex={0}
                      title="点击查看最近群聊内容"
                      onClick={() => openChatPreview(item)}
                      onKeyDown={(event: KeyboardEvent<HTMLDivElement>) => {
                        if (isInteractivePreviewTarget(event.target)) return;
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          openChatPreview(item);
                        }
                      }}
                    >
                      <Checkbox
                        aria-label={`选择目标群 ${item.group_name || item.display_link || item.group_link}`}
                        checked={selectedTargetLinks.has(item.group_link)}
                        onClick={(event) => event.stopPropagation()}
                        onChange={(_, data) => {
                          setSelectedTargetLinks((current) => {
                            const next = new Set(current);
                            if (data.checked) next.add(item.group_link);
                            else next.delete(item.group_link);
                            return next;
                          });
                        }}
                      />
                      <span className="asset-gmt-target-index">{(targetPage - 1) * TARGET_PAGE_SIZE + index + 1}</span>
                      <strong className="asset-gmt-target-name" title={item.group_name || item.display_link || item.group_link}>{item.group_name || item.display_link || item.group_link}</strong>
                      <span className="asset-gmt-target-link" title={item.display_link || item.group_link}>{item.display_link || item.group_link}</span>
                      <span>{item.member_count || 0}</span>
                      <span>{(item.candidate_account_ids || []).length}</span>
                      <span className={`asset-gmt-target-status ${statusClassName(item.availability)}`}>{translateTargetAvailability(item.availability, t)}</span>
                      <span className="asset-gmt-target-tags" title={(item.resource_tags || []).map((tag) => tag.name).join("/")}>
                        {(item.resource_tags || []).map((tag) => tag.name).join("/") || "-"}
                      </span>
                    </div>
                  ))}
                </div>
                <div className="asset-gmt-pagination">
                  <span>显示 {targetRange.start}-{targetRange.end} / {preview.items.length} 个目标 · 第 {targetTotalPages === 0 ? 0 : targetPage} / {targetTotalPages} 页</span>
                  <div className="asset-gmt-pagination-actions">
                    <Button size="small" disabled={targetPage === 1 || targetTotalPages <= 1} onClick={() => setTargetPage((p) => Math.max(1, p - 1))}>上一页</Button>
                    <Button size="small" disabled={targetPage >= targetTotalPages || targetTotalPages <= 1} onClick={() => setTargetPage((p) => Math.min(targetTotalPages, p + 1))}>下一页</Button>
                  </div>
                </div>
              </div>
            )}
            <hr className="asset-gmt-divider" />

            <SectionHeader title="发送策略" />
            <div className="asset-gmt-strategy-panel-grid">
              <section className="asset-gmt-strategy-panel">
                <h4>批次调度</h4>
                <div className="asset-gmt-strategy-field-list">
                  <Field label="每批数量(个)">
                    <Input className="asset-gmt-control-number" type="number" min={0} value={String(draft.asset_group_message_config.batch_size)} onChange={(_, data) => updateAssetConfig({ batch_size: positiveInt(data.value, 10) })} />
                  </Field>
                  <Field label="批次间隔(秒)">
                    <Input className="asset-gmt-control-number" type="number" min={0} value={String(draft.asset_group_message_config.batch_interval_seconds)} onChange={(_, data) => updateAssetConfig({ batch_interval_seconds: positiveInt(data.value, 60) })} />
                  </Field>
                  <Field label="账号间隔(秒)">
                    <Input className="asset-gmt-control-number" type="number" min={0} value={String(draft.asset_group_message_config.account_interval_seconds)} onChange={(_, data) => updateAssetConfig({ account_interval_seconds: positiveInt(data.value, 60) })} />
                  </Field>
                </div>
              </section>

              <section className="asset-gmt-strategy-panel asset-gmt-strategy-panel-repeat">
                <h4>重复策略</h4>
                <div className="asset-gmt-strategy-field-list asset-gmt-strategy-field-list-repeat">
                  <Field label="总成功目标">
                    <Input className="asset-gmt-control-number" type="number" min={0} value={String(draft.asset_group_message_config.total_success_target)} onChange={(_, data) => updateAssetConfig({ total_success_target: positiveInt(data.value, 100) })} />
                  </Field>
                  <Field label="每群次数（0=无限）">
                    <Input className="asset-gmt-control-number" type="number" min={0} placeholder="0=无限" value={String(draft.asset_group_message_config.per_group_send_limit)} onChange={(_, data) => updateAssetConfig({ per_group_send_limit: positiveInt(data.value, 1) })} />
                  </Field>
                  <Field label="同群重复间隔(秒)">
                    <Input className="asset-gmt-control-number-wide" type="number" min={0} value={String(draft.asset_group_message_config.repeat_interval_seconds)} onChange={(_, data) => updateAssetConfig({ repeat_interval_seconds: positiveInt(data.value, 3600) })} />
                  </Field>
                  <Field label="每账号上限">
                    <Input className="asset-gmt-control-number" type="number" min={0} value={String(draft.asset_group_message_config.per_account_send_limit)} onChange={(_, data) => updateAssetConfig({ per_account_send_limit: positiveInt(data.value, 0) })} />
                  </Field>
                  <Field label="结束条件">
                    <Select className="asset-gmt-control-select" value={draft.asset_group_message_config.end_condition} onChange={(_, data) => updateAssetConfig({ end_condition: data.value as "success_total" | "per_group_complete" })}>
                      <option value="success_total">总成功数</option>
                      <option value="per_group_complete">每群完成</option>
                    </Select>
                  </Field>
                  <Field label="循环目标策略">
                    <Select className="asset-gmt-control-select-wide" value={draft.asset_group_message_config.recurring_target_strategy} onChange={(_, data) => updateAssetConfig({ recurring_target_strategy: data.value as "repeat_interval" | "prefer_unseen" })}>
                      <option value="repeat_interval">按重复间隔</option>
                      <option value="prefer_unseen">优先未触达</option>
                    </Select>
                  </Field>
                </div>
              </section>

              <section className="asset-gmt-strategy-panel">
                <h4>计划窗口</h4>
                <div className="asset-gmt-strategy-field-list">
                  <Field label="发送模式">
                    <Select className="asset-gmt-control-select" value={draft.group_message_config.schedule_mode} onChange={(_, data) => updateGroupConfig({ schedule_mode: data.value as "immediate" | "scheduled" | "recurring" })}>
                      <option value="immediate">立即</option>
                      <option value="scheduled">定时</option>
                      <option value="recurring">循环</option>
                    </Select>
                  </Field>
                  {draft.group_message_config.schedule_mode === "scheduled" && (
                    <Field label="定时时间">
                      <Input className="asset-gmt-control-datetime" type="datetime-local" value={draft.group_message_config.scheduled_at} onChange={(_, data) => updateGroupConfig({ scheduled_at: data.value })} />
                    </Field>
                  )}
                  {draft.group_message_config.schedule_mode === "recurring" && (
                    <Field label="循环间隔(分钟)">
                      <Input className="asset-gmt-control-number-wide" type="number" min={0} value={String(draft.group_message_config.recurring_minutes)} onChange={(_, data) => updateGroupConfig({ recurring_minutes: positiveInt(data.value, 60) })} />
                    </Field>
                  )}
                  <Field label="活跃开始">
                    <Input className="asset-gmt-control-time" type="time" value={draft.group_message_config.active_window_start} onChange={(_, data) => updateGroupConfig({ active_window_start: data.value })} />
                  </Field>
                  <Field label="活跃结束">
                    <Input className="asset-gmt-control-time" type="time" value={draft.group_message_config.active_window_end} onChange={(_, data) => updateGroupConfig({ active_window_end: data.value })} />
                  </Field>
                </div>
              </section>
            </div>
            <hr className="asset-gmt-divider" />

            <SectionHeader title="内容设置" />
            <div className="asset-gmt-content-editor">
              <div className="asset-gmt-content-editor-head">
                <div>
                  <h4>{draft.group_message_config.template_mode === "ai" ? "AI 提示词" : "消息模板"}</h4>
                  <p>{draft.group_message_config.template_mode === "ai" ? "描述目标群体、语气、产品卖点和发送约束。" : "每行一条模板，发送时按配置轮换使用。"}</p>
                </div>
                <Toolbar className="asset-gmt-content-toolbar" aria-label="内容编辑工具栏">
                  <ToolbarButton
                    aria-pressed={draft.group_message_config.template_mode === "rotation"}
                    className={draft.group_message_config.template_mode === "rotation" ? "asset-gmt-toolbar-mode is-active" : "asset-gmt-toolbar-mode"}
                    onClick={() => updateGroupConfig({ template_mode: "rotation" })}
                  >
                    模板轮换
                  </ToolbarButton>
                  <ToolbarButton
                    aria-pressed={draft.group_message_config.template_mode === "ai"}
                    className={draft.group_message_config.template_mode === "ai" ? "asset-gmt-toolbar-mode is-active" : "asset-gmt-toolbar-mode"}
                    onClick={() => updateGroupConfig({ template_mode: "ai" })}
                  >
                    AI生成
                  </ToolbarButton>
                  {draft.group_message_config.template_mode === "ai" && (
                    <label className="asset-gmt-toolbar-check" title="发送前读取群画像，辅助 AI 生成更贴合目标群的文案。">
                      <Checkbox aria-label="启用群画像判断" checked={draft.group_message_config.enable_group_profile} onChange={(_, data) => updateGroupConfig({ enable_group_profile: Boolean(data.checked) })} />
                      <span>启用群画像判断</span>
                    </label>
                  )}
                </Toolbar>
              </div>
              <div className="asset-gmt-content-layout">
                <div className="asset-gmt-content-main">
                  <Textarea
                    aria-label={draft.group_message_config.template_mode === "ai" ? "AI 提示词" : "消息模板"}
                    className="asset-gmt-content-textarea"
                    rows={9}
                    value={draft.group_message_config.template_mode === "ai" ? draft.group_message_config.ai_prompt : templatesText}
                    placeholder={draft.group_message_config.template_mode === "ai" ? "描述目标群体、语气、产品卖点和约束" : "每行一条模板，发送时轮换使用"}
                    onChange={(_, data) => {
                      if (draft.group_message_config.template_mode === "ai") updateGroupConfig({ ai_prompt: data.value });
                      else setTemplatesText(data.value);
                    }}
                  />
                </div>
                <aside className="asset-gmt-attachment-section" aria-label="附件设置">
                  <div className="asset-gmt-attachment-head">
                    <span>附件</span>
                    <span className="asset-gmt-attachment-actions">
                      <button className="asset-gmt-link-button" type="button" onClick={() => fileInputRef.current?.click()}>选择</button>
                      {selectedAttachment && <button className="asset-gmt-link-button asset-gmt-link-danger" type="button" onClick={clearAttachment}>清除</button>}
                    </span>
                  </div>
                  <div className="asset-gmt-attachment-box">
                    {selectedAttachment ? (
                      <span className="asset-gmt-attachment-name">{selectedAttachment.name}</span>
                    ) : (
                      <span className="asset-gmt-attachment-empty">未选择附件</span>
                    )}
                  </div>
                  <input ref={fileInputRef} accept="*/*" hidden onChange={(e) => handleAttachmentPick("file", e.target.files)} type="file" />
                </aside>
              </div>
            </div>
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
                      <p>查看当前批量群组信息任务的目标进度、实际发送执行和失败原因。</p>
                    </div>
                    <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                      <Button
                        appearance="subtle"
                        icon={<ArrowSyncRegular />}
                        disabled={refreshing || !onRefreshRecords}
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
                        <option value="all">全部</option>
                        <option value="success">成功</option>
                        <option value="failed">失败</option>
                        <option value="skipped">跳过</option>
                        <option value="pending">待发送/发送中</option>
                      </Select>
                    </div>
                  </div>
                  <div className="asset-gmt-record-progress">
                    <div className="asset-gmt-record-progress-top">
                      <strong>{progressPercent}%</strong>
                      <span>{progressLabel}</span>
                    </div>
                    <div className="asset-gmt-record-progress-track" aria-label={`目标进度 ${progressPercent}%`} role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progressPercent}>
                      <span style={{ width: `${progressPercent}%` }} />
                    </div>
                    <div className="asset-gmt-record-progress-meta">
                      <span>目标群 {targetProgress.totalTargets} 个</span>
                      <span>执行记录 {recordSummary.total} 条</span>
                      <span>目标累计失败 {targetProgress.failed} 次</span>
                      <span>目标累计跳过 {targetProgress.skipped} 次</span>
                    </div>
                  </div>
                  <div className="asset-gmt-record-stats">
                    <span><strong>{recordSummary.total}</strong>执行记录</span>
                    <span className="asset-gmt-record-stat-success"><strong>{recordSummary.success}</strong>成功</span>
                    <span className="asset-gmt-record-stat-failed"><strong>{recordSummary.failed}</strong>失败</span>
                    <span className="asset-gmt-record-stat-skipped"><strong>{recordSummary.skipped}</strong>跳过</span>
                    <span><strong>{recordSummary.pending}</strong>待发送/发送中</span>
                  </div>
                  <div className="asset-gmt-record-table" role="table" aria-label="发送记录列表">
                    <div className="asset-gmt-record-row asset-gmt-record-header" role="row">
                      <span>群组</span>
                      <span>账号</span>
                      <span>发送内容</span>
                      <span>状态</span>
                      <span>消息/原因</span>
                      <span>时间</span>
                    </div>
                    {paginatedRecords.length === 0 ? (
                      <div className="asset-gmt-record-empty">任务开始发送后，发送记录会显示在这里。</div>
                    ) : (
                      paginatedRecords.map((record) => {
                        const status = normalizeAssetRecordStatus(record.status);
                        const reason = status === "success" ? "" : record.reason || record.error_message || "";
                        const localizedReason = reason ? localizeGroupMessageRecordReason(reason, language, t) : "";
                        const messageUrl = publicTelegramMessageUrl(record.group_link, record.tg_message_id);
                        const recordResult = localizedReason || (record.tg_message_id ? `消息 ${record.tg_message_id}` : "-");
                        const recordResultTitle = reason || messageUrl || record.tg_message_id || "";
                        const groupCopyText = bestRecordGroupCopyText(record);
                        const resultCopyText = status === "success"
                          ? messageUrl || record.tg_message_id || ""
                          : reason || localizedReason || "";
                        return (
                          <div className="asset-gmt-record-row" key={record.id} role="row">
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
                            <span className="asset-gmt-record-content" title={record.message_text || ""}>{record.message_text || "-"}</span>
                            <span><span className={`asset-gmt-record-status asset-gmt-record-status-${status}`}>{assetRecordStatusLabel(status, t)}</span></span>
                            <span
                              className="asset-gmt-record-result asset-gmt-record-copyable"
                              onClick={() => void copyRecordText(resultCopyText, status === "success" ? "消息" : "原因")}
                              onKeyDown={(event) => handleCopyKeyDown(event, resultCopyText, status === "success" ? "消息" : "原因")}
                              role="button"
                              tabIndex={0}
                              title={recordResultTitle}
                            >
                              {recordResult}
                            </span>
                            <span className="asset-gmt-record-muted" title={record.time || ""}>{record.time || "-"}</span>
                          </div>
                        );
                      })
                    )}
                  </div>
                  <div className="asset-gmt-pagination">
                    <span>显示 {recordRange.start}-{recordRange.end} / {filteredRecords.length} 条记录 · 第 {filteredRecords.length === 0 ? 0 : currentRecordPage} / {filteredRecords.length === 0 ? 0 : recordTotalPages} 页</span>
                    <div className="asset-gmt-pagination-actions">
                      <Button size="small" disabled={currentRecordPage <= 1 || filteredRecords.length === 0} onClick={() => setRecordPage((p) => Math.max(1, p - 1))}>上一页</Button>
                      <Button size="small" disabled={currentRecordPage >= recordTotalPages || filteredRecords.length === 0} onClick={() => setRecordPage((p) => Math.min(recordTotalPages, p + 1))}>下一页</Button>
                    </div>
                  </div>
                </section>
            )}
            {feedback && <div className="form-error">{feedback}</div>}
          </DialogContent>
          <DialogActions className="asset-gmt-dialog-actions">
            <Button appearance="secondary" disabled={busy} onClick={onClose}>取消</Button>
            <Button appearance="secondary" disabled={busy} onClick={() => void onSave(payloadForSave(), "draft")}>{saving ? "保存中..." : isEditing ? "保存" : "保存草稿"}</Button>
            <Button appearance="primary" disabled={busy} onClick={handleToggleStatus}>{statusButtonLabel}</Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
      </Dialog>
      <OverlayDrawer
        open={chatDrawerOpen}
        onOpenChange={(_, data) => !data.open && !aiTagApplying && closeChatPreview()}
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
      </OverlayDrawer>
    </>
  );
}
