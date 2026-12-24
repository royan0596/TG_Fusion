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
  DrawerBody,
  DrawerFooter,
  DrawerHeader,
  DrawerHeaderTitle,
  Dropdown,
  Input,
  Option,
  OverlayDrawer,
  Select,
  Spinner,
  Tab,
  TabList,
  Textarea,
  Tooltip,
} from "@fluentui/react-components";
import {
  AddRegular,
  ArrowClockwiseRegular,
  ChatRegular,
  ChatSparkleRegular,
  CheckmarkCircleRegular,
  ChevronLeftRegular,
  ChevronRightRegular,
  DeleteDismissRegular,
  DismissRegular,
  DeleteRegular,
  ErrorCircleRegular,
  MegaphoneRegular,
  OpenRegular,
  SaveRegular,
  SearchRegular,
  SendRegular,
  WarningRegular,
} from "@fluentui/react-icons";
import {
  EMPTY_AI_PERSONA,
  EMPTY_TELEGRAM_PROFILE,
  PersonaEditor,
  type AccountAiPersona,
  type TelegramProfileDraft,
} from "./persona-editor";

export type { AccountAiPersona } from "./persona-editor";

type AccountGroup = { id: number; name: string };
type Account = { id: number; display_name?: string; phone?: string; status?: string };
type KnowledgeBase = { id: number; name: string; is_default?: boolean | number };
type Target = {
  id?: number;
  tg_resource_id?: number | null;
  group_link: string;
  display_link?: string;
  group_name?: string;
  member_count?: number;
  candidate_account_ids?: number[];
  candidate_persona_status?: Record<string, boolean>;
  candidate_persona_names?: Record<string, string>;
  account_id?: number;
  persona_preset_id?: number | null;
  persona_preset_name?: string;
  persona_name?: string;
  status?: string;
  error_message?: string;
  last_inbound_at?: string;
  inbound_message_count?: number;
};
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
  items: ChatPreviewMessage[];
  total: number;
  account_id?: number | null;
  account_label?: string;
  group_name?: string;
  group_metadata?: {
    member_count?: number;
  } | null;
};
type ChatSendFeedback = {
  tone: "success" | "restricted" | "error";
  message: string;
};
type Persona = AccountAiPersona;
type SavedPersonaPreset = Omit<AccountAiPersona, "account_id" | "complete" | "preset_id"> & {
  id: number;
  name: string;
  builtin_key?: string;
  bound_account_count?: number;
  bound_target_count?: number;
  created_at?: string;
  updated_at?: string;
};
type PersonaPreviewKind = "reply" | "proactive";
type PersonaPreviewResult = {
  preview_type: PersonaPreviewKind;
  delivery_status?: "ready" | "blocked";
  text: string;
  status_message?: string;
  group_name: string;
  context_count: number;
  source_message?: { sender_name?: string; text?: string } | null;
};
type Opportunity = {
  id: number;
  account_id: number;
  sending_account_name?: string;
  sending_account_phone?: string;
  group_name: string;
  group_link?: string;
  display_link?: string;
  source_text?: string;
  target_username?: string;
  trigger_reason?: string;
  confidence: number;
  risk_level: string;
  draft_text: string;
  use_reply_reference: boolean;
  use_user_mention: boolean;
  status: string;
  error_message?: string;
  created_at?: string;
  sent_message_id?: string;
  sent_at?: string;
  message_link?: string;
  retry_candidate_account_ids?: number[];
  retry_account_id?: number;
};
type RuntimeDecision = {
  level: string;
  event_type: string;
  message: string;
  created_at?: string;
  details?: Record<string, unknown>;
};
type Config = {
  account_group_ids: number[];
  trigger_keywords: string;
  detection_mode: "hybrid" | "keywords" | "semantic";
  engagement_level: "conservative" | "balanced" | "active";
  active_window_start: string;
  active_window_end: string;
  analysis_interval_seconds: number;
  group_cooldown_seconds: number;
  daily_auto_reply_limit: number;
  daily_proactive_limit: number;
  review_expiry_minutes: number;
  context_message_limit: number;
  allow_reply_reference: boolean;
  allow_user_mention: boolean;
  mandatory_reply_on_mention_or_reply: boolean;
  proactive_enabled: boolean;
  auto_send_enabled: boolean;
  auto_send_confidence_threshold: number;
  opportunity_retention_limit: number;
  ai_knowledge_base_source: "default" | "select" | "custom";
  ai_knowledge_base_id: number | null;
  ai_knowledge_base: string;
  dm_reply_mode: "manual" | "ai";
};

export type GroupEngagementTaskPayload = {
  id?: number;
  name: string;
  description: string;
  account_group_ids: number[];
  targets: Array<{ group_link: string; account_id: number; persona_preset_id?: number | null }>;
  target_filters: Record<string, unknown>;
  group_engagement_config: Config;
  status: string;
};

type Props = {
  open: boolean;
  apiBase: string;
  accounts: Account[];
  accountGroups: AccountGroup[];
  knowledgeBases: KnowledgeBase[];
  editingTask?: Partial<GroupEngagementTaskPayload> & { status?: string; targets?: Target[] } | null;
  saving?: boolean;
  starting?: boolean;
  statusChanging?: boolean;
  onClose: () => void;
  onSave: (payload: GroupEngagementTaskPayload, action: "draft" | "save" | "running") => Promise<{ ok: boolean; id?: number }>;
  onSetStatus?: (taskId: number, status: "running" | "stopped") => Promise<void>;
  onToggleAccountOnline?: (accountId: number, online: boolean) => Promise<boolean>;
  onRefreshAccounts?: () => Promise<void>;
};

const DEFAULT_CONFIG: Config = {
  account_group_ids: [],
  trigger_keywords: "",
  detection_mode: "hybrid",
  engagement_level: "balanced",
  active_window_start: "09:00",
  active_window_end: "22:00",
  analysis_interval_seconds: 300,
  group_cooldown_seconds: 900,
  daily_auto_reply_limit: 6,
  daily_proactive_limit: 6,
  review_expiry_minutes: 30,
  context_message_limit: 20,
  allow_reply_reference: false,
  allow_user_mention: false,
  mandatory_reply_on_mention_or_reply: false,
  proactive_enabled: false,
  auto_send_enabled: false,
  auto_send_confidence_threshold: 85,
  opportunity_retention_limit: 0,
  ai_knowledge_base_source: "default",
  ai_knowledge_base_id: null,
  ai_knowledge_base: "",
  dm_reply_mode: "manual",
};

const EMPTY_PERSONA: Persona = EMPTY_AI_PERSONA;
const OPPORTUNITY_PAGE_SIZE = 20;

const OPPORTUNITY_STATUS_META: Record<string, { label: string; delivery: string; tone: string }> = {
  pending_review: { label: "待审核", delivery: "尚未发送，请批准或拒绝", tone: "pending" },
  approved: { label: "等待发送", delivery: "已批准，正在等待发送", tone: "pending" },
  sent: { label: "发送成功", delivery: "消息已发送", tone: "success" },
  failed: { label: "发送失败", delivery: "消息未发送，可选择账号重试", tone: "failed" },
  rejected: { label: "已拒绝", delivery: "消息未发送，审核时已拒绝", tone: "inactive" },
  expired: { label: "已过期", delivery: "消息未发送，审核等待时间已过", tone: "inactive" },
  ignored: { label: "已忽略", delivery: "消息未发送，机会已忽略", tone: "inactive" },
};

function opportunityStatusMeta(status: string) {
  return OPPORTUNITY_STATUS_META[status] || {
    label: status || "状态未知",
    delivery: "发送结果暂时无法确认，请刷新后重试",
    tone: "unknown",
  };
}

function telegramProfileSignature(profile: TelegramProfileDraft) {
  return JSON.stringify({
    full_name: profile.full_name,
    username: profile.username,
    bio: profile.bio,
    avatar_base64: profile.avatar_base64,
  });
}

const ENGAGEMENT_LEVELS: Array<{ value: Config["engagement_level"]; label: string; description: string }> = [
  { value: "conservative", label: "克制", description: "只在明确提问、纠错或有重要补充时参与" },
  { value: "balanced", label: "平衡", description: "问题、情绪和自然接话点都可参与" },
  { value: "active", label: "活跃", description: "最近话题可延续时优先接话，不要求与业务相关" },
];

function accountLabel(account: Account | undefined, accountId: number) {
  return account?.display_name || account?.phone || `账号 ${accountId}`;
}

function targetAccountLabel(account: Account | undefined, accountId: number, target: Target, persona?: Persona) {
  const label = accountLabel(account, accountId);
  const accountKey = String(accountId);
  const personaName = String(persona?.nickname || target.candidate_persona_names?.[accountKey] || target.persona_name || "").trim();
  if (personaName) return `${label}（${personaName}）`;
  return target.candidate_persona_status?.[accountKey] === false ? `${label}（人设未配置）` : label;
}

function telegramGroupUrl(...values: Array<string | undefined>) {
  for (const value of values) {
    const link = String(value || "").trim();
    if (!link) continue;

    const usernameMatch = link.match(/^@?([A-Za-z0-9_]{5,32})$/);
    if (usernameMatch) return `https://t.me/${usernameMatch[1]}`;

    const webLinkMatch = link.match(/^(?:https?:\/\/)?(?:www\.)?(?:t\.me|telegram\.me)\/(.+)$/i);
    if (webLinkMatch) {
      const path = webLinkMatch[1].replace(/^\/+/, "");
      if (path) return `https://t.me/${path}`;
    }

    const resolveMatch = link.match(/^tg:\/\/resolve\?(?:[^#]*&)?domain=([A-Za-z0-9_]{5,32})(?:[&#].*)?$/i);
    if (resolveMatch) return `https://t.me/${resolveMatch[1]}`;

    const inviteMatch = link.match(/^tg:\/\/join\?(?:[^#]*&)?invite=([A-Za-z0-9_-]+)(?:[&#].*)?$/i);
    if (inviteMatch) return `https://t.me/+${inviteMatch[1]}`;
  }
  return null;
}

function formatChatPreviewTime(value: string | undefined) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", { hour12: false });
}

function formatRuntimeTime(value: string | undefined) {
  if (!value) return "尚未收到";
  const normalized = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value.replace(" ", "T")}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", { hour12: false });
}

function chatAvatarSeed(message: ChatPreviewMessage) {
  return String(message.sender_name || message.sender_id || "unknown").trim() || "unknown";
}

function chatAvatarInitials(message: ChatPreviewMessage) {
  const normalized = chatAvatarSeed(message).replace(/^@+/, "").trim();
  const latinParts = normalized.match(/[A-Za-z0-9]+/g) || [];
  if (latinParts.length >= 2) return `${latinParts[0]?.[0] || ""}${latinParts[1]?.[0] || ""}`.toUpperCase() || "?";
  if (latinParts.length === 1) return latinParts[0].slice(0, 2).toUpperCase();
  return Array.from(normalized).slice(0, 2).join("") || "?";
}

function chatAvatarColor(message: ChatPreviewMessage) {
  const palette = ["#2563eb", "#7c3aed", "#db2777", "#ea580c", "#0f766e", "#16a34a", "#4f46e5", "#0891b2"];
  const hash = Array.from(chatAvatarSeed(message)).reduce((sum, char) => sum + char.charCodeAt(0), 0);
  return palette[hash % palette.length] || palette[0];
}

export function GroupEngagementTaskDialog({
  open,
  apiBase,
  accounts,
  accountGroups,
  knowledgeBases,
  editingTask,
  saving,
  starting,
  statusChanging,
  onClose,
  onSave,
  onSetStatus,
  onToggleAccountOnline,
  onRefreshAccounts,
}: Props) {
  const [tab, setTab] = useState("basic");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [config, setConfig] = useState<Config>(DEFAULT_CONFIG);
  const [previewTargets, setPreviewTargets] = useState<Target[]>([]);
  const [targetSearch, setTargetSearch] = useState("");
  const [assignments, setAssignments] = useState<Record<string, number>>({});
  const [previewLoading, setPreviewLoading] = useState(false);
  const [error, setError] = useState("");
  const [targetMutationId, setTargetMutationId] = useState<number | null>(null);
  const [targetMutationFeedback, setTargetMutationFeedback] = useState<Record<number, string>>({});
  const [targetDeleteTarget, setTargetDeleteTarget] = useState<Target | null>(null);
  const [personas, setPersonas] = useState<Record<number, Persona>>({});
  const [targetPersonaDrafts, setTargetPersonaDrafts] = useState<Record<string, Persona>>({});
  const [telegramProfiles, setTelegramProfiles] = useState<Record<number, TelegramProfileDraft>>({});
  const [telegramProfileSnapshots, setTelegramProfileSnapshots] = useState<Record<number, string>>({});
  const [telegramProfileLoading, setTelegramProfileLoading] = useState<Record<number, boolean>>({});
  const [telegramProfileErrors, setTelegramProfileErrors] = useState<Record<number, string>>({});
  const [telegramProfileSaving, setTelegramProfileSaving] = useState(false);
  const [personaAccountOnlineChanging, setPersonaAccountOnlineChanging] = useState(false);
  const [personaAccountId, setPersonaAccountId] = useState<number | null>(null);
  const [personaSaving, setPersonaSaving] = useState(false);
  const [personaPresets, setPersonaPresets] = useState<SavedPersonaPreset[]>([]);
  const [selectedPersonaChoice, setSelectedPersonaChoice] = useState("");
  const selectedPersonaPresetId = selectedPersonaChoice.startsWith("saved:")
    ? Number(selectedPersonaChoice.slice("saved:".length)) || null
    : null;
  const [personaPresetDialogMode, setPersonaPresetDialogMode] = useState<"create" | "delete" | "update_shared" | null>(null);
  const personaPresetReturnFocusRef = useRef<HTMLElement | null>(null);
  const [personaPresetName, setPersonaPresetName] = useState("");
  const [personaPresetSaving, setPersonaPresetSaving] = useState(false);
  const [personaFeedback, setPersonaFeedback] = useState("");
  const [personaPreviewTargetLink, setPersonaPreviewTargetLink] = useState("");
  const [personaPreviewLoading, setPersonaPreviewLoading] = useState<PersonaPreviewKind | null>(null);
  const [personaPreviewResult, setPersonaPreviewResult] = useState<PersonaPreviewResult | null>(null);
  const [personaPreviewError, setPersonaPreviewError] = useState("");
  const [opportunities, setOpportunities] = useState<Opportunity[]>([]);
  const [opportunityEdits, setOpportunityEdits] = useState<Record<number, Opportunity>>({});
  const [opportunitiesLoading, setOpportunitiesLoading] = useState(false);
  const [opportunityPage, setOpportunityPage] = useState(1);
  const [opportunityTotal, setOpportunityTotal] = useState(0);
  const [selectedOpportunityIds, setSelectedOpportunityIds] = useState<number[]>([]);
  const [opportunityActionDialog, setOpportunityActionDialog] = useState<"selected" | "all" | "retention" | null>(null);
  const [opportunityMutation, setOpportunityMutation] = useState<"delete" | "clear" | "retention" | null>(null);
  const [appliedOpportunityRetentionLimit, setAppliedOpportunityRetentionLimit] = useState(0);
  const [opportunityFeedback, setOpportunityFeedback] = useState("");
  const [runtimeLoading, setRuntimeLoading] = useState(false);
  const [progress, setProgress] = useState<Record<string, number>>({});
  const [recentDecisions, setRecentDecisions] = useState<RuntimeDecision[]>([]);
  const [chatDrawerOpen, setChatDrawerOpen] = useState(false);
  const [chatTarget, setChatTarget] = useState<Target | null>(null);
  const [chatPreview, setChatPreview] = useState<ChatPreviewResult | null>(null);
  const [chatPreviewLoading, setChatPreviewLoading] = useState(false);
  const [chatPreviewError, setChatPreviewError] = useState("");
  const [chatMessageDraft, setChatMessageDraft] = useState("");
  const [chatMessageSending, setChatMessageSending] = useState(false);
  const [chatSendFeedback, setChatSendFeedback] = useState<ChatSendFeedback | null>(null);
  const chatPreviewRequestRef = useRef(0);
  const chatSendRequestRef = useRef(0);
  const opportunityRequestRef = useRef(0);

  const taskId = Number(editingTask?.id || 0);
  const assignedAccountIds = useMemo(
    () => Array.from(new Set(Object.values(assignments).filter((id) => id > 0))),
    [assignments],
  );
  const assignedTargetCount = Object.values(assignments).filter((accountId) => accountId > 0).length;
  const visiblePreviewTargets = useMemo(() => {
    const query = targetSearch.trim().toLocaleLowerCase();
    if (!query) return previewTargets;
    return previewTargets.filter((target) => [target.group_name, target.display_link, target.group_link]
      .some((value) => String(value || "").toLocaleLowerCase().includes(query)));
  }, [previewTargets, targetSearch]);
  const opportunityTotalPages = Math.max(1, Math.ceil(opportunityTotal / OPPORTUNITY_PAGE_SIZE));
  const selectedOpportunityIdSet = useMemo(() => new Set(selectedOpportunityIds), [selectedOpportunityIds]);
  const currentOpportunityIds = opportunities.map((item) => item.id);
  const selectedCurrentOpportunityCount = currentOpportunityIds.filter((id) => selectedOpportunityIdSet.has(id)).length;
  const allCurrentOpportunitiesSelected = currentOpportunityIds.length > 0 && selectedCurrentOpportunityCount === currentOpportunityIds.length;
  const personaPreviewTargets = useMemo(
    () => previewTargets.filter((target) => Number(assignments[target.group_link] || target.account_id || 0) > 0),
    [previewTargets, assignments],
  );
  const runtimeVisibleTargets = useMemo(
    () => previewTargets.filter((target) => {
      if (target.status === "persona_incomplete") return false;
      const accountId = Number(target.account_id || assignments[target.group_link] || 0);
      if (accountId <= 0) return false;
      const presetId = Number(target.persona_preset_id || 0);
      if (presetId > 0) {
        const preset = personaPresets.find((item) => item.id === presetId);
        return Boolean(preset?.nickname.trim() && preset?.speaking_style.trim() && preset?.interaction_principles.trim());
      }
      if (personas[accountId]) return Boolean(personas[accountId].complete);
      return target.candidate_persona_status?.[String(accountId)] !== false;
    }),
    [previewTargets, assignments, personas, personaPresets],
  );

  useEffect(() => {
    if (!open) {
      chatPreviewRequestRef.current += 1;
      setChatPreviewLoading(false);
      return;
    }
    const rawConfig = (editingTask?.group_engagement_config || {}) as Partial<Config>;
    setName(String(editingTask?.name || ""));
    setDescription(String(editingTask?.description || ""));
    setConfig({
      ...DEFAULT_CONFIG,
      ...rawConfig,
      trigger_keywords: String(rawConfig.trigger_keywords || "")
        .split(/[,，\r\n]+/)
        .map((keyword) => keyword.trim())
        .filter(Boolean)
        .join(", "),
      account_group_ids: Array.isArray(rawConfig.account_group_ids)
        ? rawConfig.account_group_ids.map(Number)
        : Array.isArray(editingTask?.account_group_ids)
          ? editingTask.account_group_ids.map(Number)
          : [],
      allow_reply_reference: Boolean(rawConfig.allow_reply_reference),
      allow_user_mention: Boolean(rawConfig.allow_user_mention),
      mandatory_reply_on_mention_or_reply: Boolean(rawConfig.mandatory_reply_on_mention_or_reply),
      proactive_enabled: Boolean(rawConfig.proactive_enabled),
      auto_send_enabled: Boolean(rawConfig.auto_send_enabled),
      opportunity_retention_limit: Math.max(0, Number(rawConfig.opportunity_retention_limit || 0)),
    });
    setAppliedOpportunityRetentionLimit(Math.max(0, Number(rawConfig.opportunity_retention_limit || 0)));
    const targets = Array.isArray(editingTask?.targets) ? editingTask.targets : [];
    setPreviewTargets(targets);
    setTargetSearch("");
    setAssignments(Object.fromEntries(targets.map((target) => [target.group_link, Number(target.account_id || 0)])));
    setTab("basic");
    setError("");
    setTargetMutationId(null);
    setTargetMutationFeedback({});
    setTargetDeleteTarget(null);
    setOpportunities([]);
    setOpportunityEdits({});
    setOpportunityPage(1);
    setOpportunityTotal(0);
    setSelectedOpportunityIds([]);
    setOpportunityActionDialog(null);
    setOpportunityMutation(null);
    setOpportunityFeedback("");
    setOpportunitiesLoading(false);
    setRuntimeLoading(false);
    setProgress({});
    setRecentDecisions([]);
    chatPreviewRequestRef.current += 1;
    chatSendRequestRef.current += 1;
    opportunityRequestRef.current += 1;
    setChatDrawerOpen(false);
    setChatTarget(null);
    setChatPreview(null);
    setChatPreviewLoading(false);
    setChatPreviewError("");
    setChatMessageDraft("");
    setChatMessageSending(false);
    setChatSendFeedback(null);
    setPersonaPreviewTargetLink("");
    setPersonaPreviewLoading(null);
    setPersonaPreviewResult(null);
    setPersonaPreviewError("");
    setTelegramProfiles({});
    setTelegramProfileSnapshots({});
    setTelegramProfileLoading({});
    setTelegramProfileErrors({});
    setTelegramProfileSaving(false);
    setPersonaAccountOnlineChanging(false);
    setPersonaAccountId(null);
    setTargetPersonaDrafts({});
    setSelectedPersonaChoice("");
    setPersonaPresetDialogMode(null);
    setPersonaPresetName("");
    setPersonaFeedback("");
  }, [open, editingTask]);

  useEffect(() => {
    if (!open) return;
    void loadPersonaPresets();
  }, [open]);

  useEffect(() => {
    if (!open || assignedAccountIds.length === 0) return;
    void Promise.all(assignedAccountIds.flatMap((accountId) => [loadPersona(accountId), loadTelegramProfile(accountId)]));
  }, [open, assignedAccountIds.join(",")]);

  useEffect(() => {
    if (!open || !taskId || !["opportunities", "runtime"].includes(tab)) return;
    void refreshRuntime();
  }, [open, taskId, tab]);

  useEffect(() => {
    if (!open || !taskId || tab !== "runtime") return;
    const timer = window.setInterval(() => void refreshRuntime(), 5000);
    return () => window.clearInterval(timer);
  }, [open, taskId, tab]);

  useEffect(() => {
    if (!open || !taskId || tab !== "opportunities") return;
    void loadOpportunities(opportunityPage);
  }, [open, taskId, tab, opportunityPage]);

  useEffect(() => {
    if (!open) return;
    const target = personaPreviewTargets.find((item) => item.group_link === personaPreviewTargetLink)
      || personaPreviewTargets[0];
    if (!target) {
      setPersonaAccountId(null);
      setPersonaPreviewTargetLink("");
      return;
    }
    if (target.group_link !== personaPreviewTargetLink) setPersonaPreviewTargetLink(target.group_link);
    const accountId = Number(assignments[target.group_link] || target.account_id || 0);
    if (accountId <= 0) return;
    if (personaAccountId !== accountId) setPersonaAccountId(accountId);
    const presetId = Number(target.persona_preset_id || 0);
    const boundPreset = personaPresets.find((preset) => preset.id === presetId);
    if (presetId > 0 && !boundPreset) return;
    setSelectedPersonaChoice(boundPreset ? `saved:${presetId}` : "");
    setPersonaPresetName(boundPreset?.name || "");
    setTargetPersonaDrafts((current) => {
      const existing = current[target.group_link];
      if (existing && Number(existing.account_id || 0) === accountId && Number(existing.preset_id || 0) === presetId) return current;
      const source = boundPreset || personas[accountId];
      if (!source) return current;
      return {
        ...current,
        [target.group_link]: {
          ...EMPTY_PERSONA,
          ...source,
          account_id: accountId,
          preset_id: presetId || personas[accountId]?.preset_id || null,
          complete: Boolean(source.nickname.trim() && source.speaking_style.trim() && source.interaction_principles.trim()),
        },
      };
    });
    setPersonaPreviewResult(null);
    setPersonaPreviewError("");
  }, [open, personaPreviewTargetLink, personaPreviewTargets.map((target) => `${target.group_link}:${target.persona_preset_id || 0}:${assignments[target.group_link] || target.account_id || 0}`).join("|"), personaPresets.map((preset) => `${preset.id}:${preset.name}`).join(","), Object.keys(personas).join(",")]);

  function updateConfig(patch: Partial<Config>) {
    setConfig((current) => ({ ...current, ...patch }));
  }

  async function preview() {
    if (!config.account_group_ids.length) {
      setError("请先选择至少一个账号组。");
      return;
    }
    setPreviewLoading(true);
    setError("");
    try {
      const response = await fetch(`${apiBase}/api/tasks/group-engagement/preview-targets`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ name: name || "预览", account_group_ids: config.account_group_ids, group_engagement_config: config }),
      });
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.message || "目标群加载失败");
      const items = Array.isArray(data.items) ? data.items as Target[] : [];
      setPreviewTargets((current) => items.map((item) => {
        const existing = current.find((target) => target.group_link === item.group_link);
        return existing ? {
          ...item,
          persona_preset_id: existing.persona_preset_id,
          persona_preset_name: existing.persona_preset_name,
          persona_name: existing.persona_name,
        } : item;
      }));
      setAssignments((current) => {
        const next: Record<string, number> = {};
        for (const target of items) {
          const candidates = target.candidate_account_ids || [];
          next[target.group_link] = current[target.group_link] && candidates.includes(current[target.group_link])
            ? current[target.group_link]
            : 0;
        }
        return next;
      });
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "目标群加载失败");
    } finally {
      setPreviewLoading(false);
    }
  }

  function toggleTarget(target: Target, selected: boolean) {
    setAssignments((current) => ({
      ...current,
      [target.group_link]: selected ? Number(target.candidate_account_ids?.[0] || 0) : 0,
    }));
  }

  async function loadChatPreview(target: Target) {
    const requestId = chatPreviewRequestRef.current + 1;
    chatPreviewRequestRef.current = requestId;
    const candidateAccountIds = Array.from(new Set([
      Number(assignments[target.group_link] || target.account_id || 0),
      ...(target.candidate_account_ids || []).map(Number),
    ].filter((accountId) => Number.isFinite(accountId) && accountId > 0)));
    setChatPreviewLoading(true);
    setChatPreviewError("");
    try {
      const response = await fetch(`${apiBase}/api/tasks/asset-group-message/group-chat-preview`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          group_link: target.group_link,
          candidate_account_ids: candidateAccountIds,
          limit: 30,
          tg_resource_id: Number(target.tg_resource_id || 0) || null,
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (chatPreviewRequestRef.current !== requestId) return;
      if (!response.ok || !data?.ok) throw new Error(String(data?.message || "加载群聊天预览失败"));
      setChatPreview({
        items: Array.isArray(data.items) ? data.items : [],
        total: Number(data.total) || 0,
        account_id: Number(data.account_id || 0) || null,
        account_label: typeof data.account_label === "string" ? data.account_label : "",
        group_name: typeof data.group_name === "string" ? data.group_name : "",
        group_metadata: data.group_metadata && typeof data.group_metadata === "object" ? data.group_metadata : null,
      });
    } catch (exc) {
      if (chatPreviewRequestRef.current !== requestId) return;
      setChatPreview(null);
      setChatPreviewError(exc instanceof Error ? exc.message : "加载群聊天预览失败");
    } finally {
      if (chatPreviewRequestRef.current === requestId) setChatPreviewLoading(false);
    }
  }

  function openChatPreview(target: Target) {
    chatSendRequestRef.current += 1;
    setChatTarget(target);
    setChatPreview(null);
    setChatPreviewError("");
    setChatMessageDraft("");
    setChatSendFeedback(null);
    setChatDrawerOpen(true);
    void loadChatPreview(target);
  }

  function closeChatPreview() {
    chatPreviewRequestRef.current += 1;
    chatSendRequestRef.current += 1;
    setChatPreviewLoading(false);
    setChatMessageSending(false);
    setChatDrawerOpen(false);
  }

  async function sendChatMessage() {
    if (!chatTarget || chatMessageSending || !chatMessageDraft.trim()) return;
    const requestId = chatSendRequestRef.current + 1;
    chatSendRequestRef.current = requestId;
    const accountId = Number(
      chatPreview?.account_id
      || assignments[chatTarget.group_link]
      || chatTarget.account_id
      || chatTarget.candidate_account_ids?.[0]
      || 0,
    );
    if (!accountId) {
      setChatSendFeedback({ tone: "error", message: "当前群组没有可用于发送的账号" });
      return;
    }

    setChatMessageSending(true);
    setChatSendFeedback(null);
    try {
      const response = await fetch(`${apiBase}/api/tasks/group-engagement/group-chat-message`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          group_link: chatTarget.group_link,
          account_id: accountId,
          text: chatMessageDraft.trim(),
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (chatSendRequestRef.current !== requestId) return;
      if (!response.ok || !data?.ok) {
        setChatSendFeedback({
          tone: data?.restricted ? "restricted" : "error",
          message: String(data?.message || "消息发送失败"),
        });
        return;
      }
      setChatMessageDraft("");
      setChatSendFeedback({ tone: "success", message: String(data.message || "消息已发送，当前账号可在该群发言") });
      await loadChatPreview(chatTarget);
    } catch (exc) {
      if (chatSendRequestRef.current !== requestId) return;
      setChatSendFeedback({ tone: "error", message: exc instanceof Error ? exc.message : "消息发送失败" });
    } finally {
      if (chatSendRequestRef.current === requestId) setChatMessageSending(false);
    }
  }

  function syncPersonaToTargets(accountId: number, persona: Persona) {
    const accountKey = String(accountId);
    const personaName = String(persona.nickname || "").trim();
    const complete = Boolean(persona.complete);
    setPreviewTargets((current) => current.map((target) => {
      if (!(target.candidate_account_ids || []).includes(accountId)) return target;
      return {
        ...target,
        candidate_persona_status: {
          ...(target.candidate_persona_status || {}),
          [accountKey]: complete,
        },
        candidate_persona_names: {
          ...(target.candidate_persona_names || {}),
          [accountKey]: personaName,
        },
      };
    }));
  }

  function personaPresetPayload(persona: Persona, presetName: string) {
    return {
      name: presetName.trim(),
      nickname: persona.nickname,
      gender: persona.gender,
      age: persona.age,
      city: persona.city,
      occupation: persona.occupation,
      personality_tags: persona.personality_tags,
      speaking_style: persona.speaking_style,
      emoji_frequency: persona.emoji_frequency,
      reply_length: persona.reply_length,
      background: persona.background,
      interests: persona.interests,
      expertise_tags: persona.expertise_tags,
      current_focus: persona.current_focus,
      allow_product_mention: persona.allow_product_mention,
      lead_style: persona.lead_style,
      lead_principles: persona.lead_principles,
      interaction_principles: persona.interaction_principles,
      prohibited_behaviors: persona.prohibited_behaviors,
      special_restrictions: persona.special_restrictions,
    };
  }

  function applySavedPersonaPresetResult(saved: SavedPersonaPreset, rawAccountIds: unknown) {
    const syncedAccountIds = new Set<number>((Array.isArray(rawAccountIds) ? rawAccountIds : []).map(Number));
    setPersonaPresets((current) => [saved, ...current.filter((item) => item.id !== saved.id)]);
    setPersonas((current) => {
      const next = { ...current };
      for (const accountId of syncedAccountIds) {
        if (!next[accountId]) continue;
        next[accountId] = {
          ...EMPTY_PERSONA,
          ...saved,
          account_id: accountId,
          preset_id: saved.id,
          complete: Boolean(saved.nickname.trim() && saved.speaking_style.trim() && saved.interaction_principles.trim()),
        };
      }
      return next;
    });
    setPreviewTargets((current) => current.map((target) => (
      Number(target.persona_preset_id || 0) === saved.id
        ? { ...target, persona_preset_name: saved.name, persona_name: saved.nickname }
        : target
    )));
    setTargetPersonaDrafts((current) => Object.fromEntries(
      Object.entries(current).map(([groupLink, persona]) => [
        groupLink,
        Number(previewTargets.find((target) => target.group_link === groupLink)?.persona_preset_id || 0) === saved.id
          ? { ...EMPTY_PERSONA, ...saved, account_id: persona.account_id, preset_id: saved.id, complete: true }
          : persona,
      ]),
    ));
    setSelectedPersonaChoice(`saved:${saved.id}`);
  }

  async function loadPersonaPresets() {
    try {
      const response = await fetch(`${apiBase}/api/ai/persona-presets`);
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.message || "自定义人设加载失败");
      setPersonaPresets(Array.isArray(data.items) ? data.items as SavedPersonaPreset[] : []);
    } catch (exc) {
      setPersonaPresets([]);
      setError(exc instanceof Error ? exc.message : "自定义人设加载失败");
    }
  }

  function applyPersonaChoice(choice: string) {
    setSelectedPersonaChoice(choice);
    setPersonaFeedback("");
    if (!personaAccountId || !personaPreviewTargetLink) return;
    if (!choice) {
      setPersonaPresetName("");
      return;
    }
    const savedId = choice.startsWith("saved:") ? Number(choice.slice("saved:".length)) : 0;
    const saved = personaPresets.find((item) => item.id === savedId);
    if (!saved) return;
    const currentTarget = previewTargets.find((target) => target.group_link === personaPreviewTargetLink);
    const currentPresetId = currentTarget?.persona_preset_id || null;
    const nextPersona: Persona = {
      ...EMPTY_PERSONA,
      ...saved,
      account_id: personaAccountId,
      preset_id: currentPresetId,
      complete: Boolean(saved.nickname.trim() && saved.speaking_style.trim() && saved.interaction_principles.trim()),
    };
    setPersonaPresetName(saved.name);
    setTargetPersonaDrafts((current) => ({ ...current, [personaPreviewTargetLink]: nextPersona }));
    setPersonaPreviewResult(null);
    setPersonaPreviewError("");
  }

  function startNewPersona() {
    if (!personaAccountId || !personaPreviewTargetLink) return;
    setSelectedPersonaChoice("");
    setPersonaPresetName("");
    setPersonaFeedback("正在编辑一个尚未保存、尚未绑定的新人设");
    setTargetPersonaDrafts((current) => ({
      ...current,
      [personaPreviewTargetLink]: { ...EMPTY_PERSONA, account_id: personaAccountId, preset_id: null, complete: false },
    }));
    setPersonaPreviewResult(null);
    setPersonaPreviewError("");
  }

  async function bindSelectedPersonaPreset(presetId = selectedPersonaPresetId) {
    if (!personaAccountId || !personaPreviewTargetLink || !presetId) return false;
    const target = previewTargets.find((item) => item.group_link === personaPreviewTargetLink);
    const preset = personaPresets.find((item) => item.id === presetId);
    if (!target || !preset) return false;
    setPersonaSaving(true);
    setError("");
    setPersonaFeedback("");
    try {
      let data: Record<string, any> = { ok: true };
      if (taskId && Number(target.id || 0) > 0) {
        const response = await fetch(`${apiBase}/api/tasks/group-engagement/${taskId}/targets/${target.id}/persona-binding`, {
          method: "PUT",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ preset_id: presetId }),
        });
        data = await response.json();
        if (!response.ok || !data.ok) throw new Error(data.message || "目标群人设绑定失败");
      }
      const savedPersona = { ...EMPTY_PERSONA, ...preset, account_id: personaAccountId, preset_id: presetId, complete: true } as Persona;
      setTargetPersonaDrafts((current) => ({ ...current, [personaPreviewTargetLink]: savedPersona }));
      setPreviewTargets((current) => current.map((item) => item.group_link === personaPreviewTargetLink
        ? { ...item, ...(data.item || {}), persona_preset_id: presetId, persona_preset_name: preset.name, persona_name: preset.nickname }
        : item));
      setSelectedPersonaChoice(`saved:${presetId}`);
      setPersonaPresetName(preset.name);
      setPersonaFeedback(Number(target.id || 0) > 0
        ? `绑定成功；“${target.group_name || target.group_link}”将独立使用该人设`
        : `已为“${target.group_name || target.group_link}”选择该人设，保存任务后生效`);
      await loadPersonaPresets();
      return true;
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "人设绑定失败");
      return false;
    } finally {
      setPersonaSaving(false);
    }
  }

  function openCreatePersonaPresetDialog() {
    const persona = currentPersona;
    rememberPersonaPresetDialogTrigger();
    setError("");
    setPersonaPresetName(persona?.nickname.trim() ? `${persona.nickname.trim()} · 独立人设` : "");
    setPersonaPresetDialogMode("create");
  }

  async function savePersonaPreset(mode: "create" | "update") {
    if (!personaAccountId || !currentPersona) return;
    const persona = currentPersona;
    const name = personaPresetName;
    if (!name.trim()) {
      setError("请输入自定义人设名称。");
      return;
    }
    setPersonaPresetSaving(true);
    setError("");
    try {
      const response = await fetch(
        mode === "create" ? `${apiBase}/api/ai/persona-presets` : `${apiBase}/api/ai/persona-presets/${persona.preset_id}`,
        {
          method: mode === "create" ? "POST" : "PUT",
          headers: { "content-type": "application/json" },
          body: JSON.stringify(personaPresetPayload(persona, name)),
        },
      );
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.message || "自定义人设保存失败");
      const saved = data.item as SavedPersonaPreset;
      if (mode === "create") {
        setPersonaPresets((current) => [saved, ...current.filter((item) => item.id !== saved.id)]);
        const bound = await bindSelectedPersonaPreset(saved.id);
        if (!bound) throw new Error("人设已创建，但目标群绑定失败，请重新选择后点击绑定");
      } else {
        applySavedPersonaPresetResult(saved, data.synced_account_ids);
        for (const accountId of Array.isArray(data.synced_account_ids) ? data.synced_account_ids.map(Number) : []) {
          syncPersonaToTargets(accountId, { ...EMPTY_PERSONA, ...saved, account_id: accountId, preset_id: saved.id, complete: true });
        }
        setPersonaFeedback(`已更新“${saved.name}”，影响 ${Number(saved.bound_target_count || 0)} 个目标群和 ${Number(data.synced_account_count || 0)} 个默认绑定账号`);
      }
      closePersonaPresetDialog(mode === "update");
      setPersonaPresetName(saved.name);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "自定义人设保存失败");
    } finally {
      setPersonaPresetSaving(false);
    }
  }

  async function deleteSelectedPersonaPreset() {
    const currentTarget = previewTargets.find((target) => target.group_link === personaPreviewTargetLink);
    const deletedPresetId = Number(currentTarget?.persona_preset_id || 0);
    if (!deletedPresetId) return;
    setPersonaPresetSaving(true);
    setError("");
    try {
      const response = await fetch(`${apiBase}/api/ai/persona-presets/${deletedPresetId}`, { method: "DELETE" });
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.message || "自定义人设删除失败");
      setPersonaPresets((current) => current.filter((item) => item.id !== deletedPresetId));
      setPersonas((current) => Object.fromEntries(
        Object.entries(current).map(([accountId, persona]) => [
          accountId,
          persona.preset_id === deletedPresetId ? { ...persona, preset_id: null } : persona,
        ]),
      ));
      setTargetPersonaDrafts((current) => Object.fromEntries(
        Object.entries(current).map(([groupLink, persona]) => [
          groupLink,
          persona.preset_id === deletedPresetId ? { ...persona, preset_id: null } : persona,
        ]),
      ));
      setPreviewTargets((current) => current.map((target) => target.persona_preset_id === deletedPresetId
        ? { ...target, persona_preset_id: null, persona_preset_name: "" }
        : target));
      setSelectedPersonaChoice("");
      closePersonaPresetDialog(false);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "自定义人设删除失败");
    } finally {
      setPersonaPresetSaving(false);
    }
  }

  async function loadPersona(accountId: number) {
    try {
      const response = await fetch(`${apiBase}/api/accounts/${accountId}/ai-persona`);
      const data = await response.json();
      if (response.ok && data.ok) {
        const loadedPersona = { ...EMPTY_PERSONA, ...data.item, account_id: accountId };
        setPersonas((current) => ({ ...current, [accountId]: loadedPersona }));
        syncPersonaToTargets(accountId, loadedPersona);
      }
    } catch {
      setPersonas((current) => ({ ...current, [accountId]: { ...EMPTY_PERSONA, account_id: accountId } }));
    }
  }

  async function loadTelegramProfile(accountId: number) {
    setTelegramProfileLoading((current) => ({ ...current, [accountId]: true }));
    setTelegramProfileErrors((current) => ({ ...current, [accountId]: "" }));
    try {
      const response = await fetch(`${apiBase}/api/accounts/${accountId}/profile`);
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok || !data.profile) throw new Error(String(data.message || "Telegram 公开资料读取失败"));
      const profile: TelegramProfileDraft = {
        full_name: String(data.profile.full_name || ""),
        username: String(data.profile.username || "").replace(/^@+/, ""),
        bio: String(data.profile.bio || ""),
        avatar_url: String(data.profile.avatar_url || ""),
        avatar_base64: "",
      };
      setTelegramProfiles((current) => ({ ...current, [accountId]: profile }));
      setTelegramProfileSnapshots((current) => ({ ...current, [accountId]: telegramProfileSignature(profile) }));
    } catch (exc) {
      setTelegramProfiles((current) => ({ ...current, [accountId]: current[accountId] || { ...EMPTY_TELEGRAM_PROFILE } }));
      setTelegramProfileSnapshots((current) => ({ ...current, [accountId]: current[accountId] || telegramProfileSignature(EMPTY_TELEGRAM_PROFILE) }));
      setTelegramProfileErrors((current) => ({ ...current, [accountId]: exc instanceof Error ? exc.message : "Telegram 公开资料读取失败" }));
    } finally {
      setTelegramProfileLoading((current) => ({ ...current, [accountId]: false }));
    }
  }

  async function togglePersonaAccountOnline(online: boolean) {
    if (!personaAccountId || !onToggleAccountOnline) return;
    setPersonaAccountOnlineChanging(true);
    setTelegramProfileErrors((current) => ({ ...current, [personaAccountId]: "" }));
    try {
      const ok = await onToggleAccountOnline(personaAccountId, online);
      if (!ok) {
        setTelegramProfileErrors((current) => ({ ...current, [personaAccountId]: online ? "账号上线失败" : "账号下线失败" }));
        return;
      }
      if (online) await loadTelegramProfile(personaAccountId);
      else setTelegramProfileErrors((current) => ({ ...current, [personaAccountId]: "请先设置账号上线" }));
    } finally {
      setPersonaAccountOnlineChanging(false);
    }
  }

  async function saveTelegramProfile() {
    if (!personaAccountId) return;
    const telegramProfile = telegramProfiles[personaAccountId] || { ...EMPTY_TELEGRAM_PROFILE };
    if (!telegramProfile.full_name.trim()) {
      setTelegramProfileErrors((current) => ({ ...current, [personaAccountId]: "姓名不能为空" }));
      return;
    }
    setTelegramProfileSaving(true);
    setError("");
    setTelegramProfileErrors((current) => ({ ...current, [personaAccountId]: "" }));
    try {
      const response = await fetch(`${apiBase}/api/accounts/${personaAccountId}/profile`, {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(telegramProfile),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok) throw new Error(String(data.message || "Telegram 公开资料保存失败"));
      const savedProfile: TelegramProfileDraft = {
        full_name: String(data.profile?.full_name || telegramProfile.full_name),
        username: String(data.profile?.username || telegramProfile.username).replace(/^@+/, ""),
        bio: String(data.profile?.bio || telegramProfile.bio),
        avatar_url: String(data.profile?.avatar_url || telegramProfile.avatar_url),
        avatar_base64: "",
      };
      setTelegramProfiles((current) => ({ ...current, [personaAccountId]: savedProfile }));
      setTelegramProfileSnapshots((current) => ({ ...current, [personaAccountId]: telegramProfileSignature(savedProfile) }));
      await onRefreshAccounts?.();
    } catch (exc) {
      const message = exc instanceof Error ? exc.message : "Telegram 公开资料保存失败";
      setTelegramProfileErrors((current) => ({ ...current, [personaAccountId]: message }));
    } finally {
      setTelegramProfileSaving(false);
    }
  }

  function requestSavePersona() {
    if (!personaAccountId || !currentPersona) return;
    if (personaBindingPending) {
      setError("当前只是预览所选人设，请先点击“绑定”应用到当前目标群，再保存修改。");
      return;
    }
    const boundPresetId = Number(currentPersonaTarget?.persona_preset_id || 0);
    const boundPreset = boundPresetId
      ? personaPresets.find((preset) => preset.id === boundPresetId)
      : null;
    if (boundPresetId && !boundPreset) {
      setError("当前共享人设已不存在或尚未加载，请重新选择人设后保存。");
      return;
    }
    setError("");
    if (boundPreset) {
      rememberPersonaPresetDialogTrigger();
      setPersonaPresetDialogMode("update_shared");
      return;
    }
    openCreatePersonaPresetDialog();
  }

  function rememberPersonaPresetDialogTrigger() {
    personaPresetReturnFocusRef.current = document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null;
  }

  function closePersonaPresetDialog(preserveName: boolean) {
    const returnFocusTarget = personaPresetReturnFocusRef.current;
    personaPresetReturnFocusRef.current = null;
    setPersonaPresetDialogMode(null);
    if (!preserveName) setPersonaPresetName("");
    window.requestAnimationFrame(() => {
      if (returnFocusTarget?.isConnected) returnFocusTarget.focus();
    });
  }

  async function previewPersonaEffect(previewType: PersonaPreviewKind) {
    if (!personaAccountId || !currentPersona) return;
    const target = personaPreviewTargets.find((item) => item.group_link === personaPreviewTargetLink);
    if (!target) {
      setPersonaPreviewError("请先为当前客服账号选择一个目标群");
      return;
    }
    const persona = currentPersona;
    setPersonaPreviewLoading(previewType);
    setPersonaPreviewError("");
    try {
      const response = await fetch(`${apiBase}/api/tasks/group-engagement/persona-preview`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          account_id: personaAccountId,
          group_link: target.group_link,
          group_name: target.group_name || target.group_link,
          tg_resource_id: Number(target.tg_resource_id || 0) || null,
          preview_type: previewType,
          persona,
          group_engagement_config: config,
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok) throw new Error(String(data.message || "人设效果预览生成失败"));
      setPersonaPreviewResult(data as PersonaPreviewResult);
    } catch (exc) {
      setPersonaPreviewResult(null);
      setPersonaPreviewError(exc instanceof Error ? exc.message : "人设效果预览生成失败");
    } finally {
      setPersonaPreviewLoading(null);
    }
  }

  async function loadOpportunities(page: number) {
    if (!taskId) return;
    const requestId = opportunityRequestRef.current + 1;
    opportunityRequestRef.current = requestId;
    setOpportunitiesLoading(true);
    setOpportunities([]);
    setOpportunityEdits({});
    try {
      const params = new URLSearchParams({
        status: "all",
        page: String(page),
        page_size: String(OPPORTUNITY_PAGE_SIZE),
      });
      const opportunityResponse = await fetch(`${apiBase}/api/tasks/group-engagement/${taskId}/opportunities?${params}`);
      const opportunityData = await opportunityResponse.json();
      if (!opportunityResponse.ok || !opportunityData.ok) throw new Error(opportunityData.message || "互动机会加载失败");
      if (opportunityRequestRef.current !== requestId) return;
      const items = (Array.isArray(opportunityData.items) ? opportunityData.items as Opportunity[] : []).map((item) => {
        const candidates = (item.retry_candidate_account_ids || []).map(Number).filter((accountId) => accountId > 0);
        return {
          ...item,
          retry_candidate_account_ids: candidates,
          retry_account_id: candidates.includes(Number(item.account_id || 0)) ? Number(item.account_id) : Number(candidates[0] || 0),
        };
      });
      setOpportunities(items);
      setOpportunityEdits(Object.fromEntries(items.map((item) => [item.id, { ...item }])));
      setOpportunityTotal(Number(opportunityData.total || 0));
      const returnedPage = Math.max(1, Number(opportunityData.page || page));
      if (returnedPage !== page) setOpportunityPage(returnedPage);
    } catch (exc) {
      if (opportunityRequestRef.current === requestId) setError(exc instanceof Error ? exc.message : "互动机会加载失败");
    } finally {
      if (opportunityRequestRef.current === requestId) setOpportunitiesLoading(false);
    }
  }

  async function refreshRuntime() {
    if (!taskId) return;
    setRuntimeLoading(true);
    try {
      const progressResponse = await fetch(`${apiBase}/api/tasks/group-engagement/${taskId}/progress`);
      const progressData = await progressResponse.json();
      if (!progressResponse.ok || !progressData.ok) throw new Error(progressData.message || "运行数据加载失败");
      setProgress(progressData.stats || {});
      setRecentDecisions(Array.isArray(progressData.recent_decisions) ? progressData.recent_decisions as RuntimeDecision[] : []);
      if (Array.isArray(progressData.targets)) {
        const runtimeTargets = progressData.targets as Target[];
        setPreviewTargets((current) => runtimeTargets.map((runtimeTarget) => {
          const existingTarget = current.find((target) => (
            (runtimeTarget.id && target.id === runtimeTarget.id)
            || (runtimeTarget.tg_resource_id && target.tg_resource_id === runtimeTarget.tg_resource_id)
            || target.group_link === runtimeTarget.group_link
          ));
          const accountId = Number(runtimeTarget.account_id || 0);
          const candidateAccountIds = Array.from(new Set([
            ...(existingTarget?.candidate_account_ids || []),
            ...(accountId > 0 ? [accountId] : []),
          ]));
          const personaName = String(runtimeTarget.persona_name || "").trim();
          return {
            ...existingTarget,
            ...runtimeTarget,
            candidate_account_ids: candidateAccountIds,
            candidate_persona_status: { ...(existingTarget?.candidate_persona_status || {}) },
            candidate_persona_names: {
              ...(existingTarget?.candidate_persona_names || {}),
              ...(accountId > 0 && personaName ? { [String(accountId)]: personaName } : {}),
            },
          };
        }));
        setAssignments((current) => {
          const next = { ...current };
          for (const target of runtimeTargets) {
            const accountId = Number(target.account_id || 0);
            if (target.group_link && accountId > 0) next[target.group_link] = accountId;
          }
          return next;
        });
      }
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "运行数据加载失败");
    } finally {
      setRuntimeLoading(false);
    }
  }

  function toggleOpportunitySelection(id: number, selected: boolean) {
    setSelectedOpportunityIds((current) => {
      const next = new Set(current);
      if (selected) next.add(id);
      else next.delete(id);
      return Array.from(next);
    });
  }

  function toggleCurrentOpportunityPage(selected: boolean) {
    setSelectedOpportunityIds((current) => {
      const next = new Set(current);
      for (const id of currentOpportunityIds) {
        if (selected) next.add(id);
        else next.delete(id);
      }
      return Array.from(next);
    });
  }

  function requestOpportunityRetentionUpdate() {
    const limit = Math.max(0, Number(config.opportunity_retention_limit || 0));
    setError("");
    if (limit > 0 && opportunityTotal > limit) {
      setOpportunityActionDialog("retention");
      return;
    }
    void updateOpportunityRetention();
  }

  async function updateOpportunityRetention() {
    if (!taskId) return;
    const limit = Math.max(0, Math.min(100000, Number(config.opportunity_retention_limit || 0)));
    setOpportunityMutation("retention");
    setError("");
    setOpportunityFeedback("");
    try {
      const response = await fetch(`${apiBase}/api/tasks/group-engagement/${taskId}/opportunities/retention`, {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ retention_limit: limit }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok) throw new Error(String(data.message || "保留条数设置失败"));
      setConfig((current) => ({ ...current, opportunity_retention_limit: Number(data.retention_limit || 0) }));
      setAppliedOpportunityRetentionLimit(Number(data.retention_limit || 0));
      setSelectedOpportunityIds([]);
      setOpportunityActionDialog(null);
      setOpportunityPage(1);
      setOpportunityFeedback(Number(data.deleted || 0) > 0
        ? `已保存设置，并清理 ${Number(data.deleted)} 条最旧数据`
        : "保留条数设置已保存");
      await Promise.all([loadOpportunities(1), refreshRuntime()]);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "保留条数设置失败");
    } finally {
      setOpportunityMutation(null);
    }
  }

  async function deleteOpportunities(mode: "selected" | "all") {
    if (!taskId) return;
    const ids = [...selectedOpportunityIds];
    if (mode === "selected" && !ids.length) return;
    setOpportunityMutation(mode === "selected" ? "delete" : "clear");
    setError("");
    setOpportunityFeedback("");
    try {
      const response = await fetch(
        mode === "selected"
          ? `${apiBase}/api/tasks/group-engagement/${taskId}/opportunities/bulk-delete`
          : `${apiBase}/api/tasks/group-engagement/${taskId}/opportunities`,
        mode === "selected"
          ? {
              method: "POST",
              headers: { "content-type": "application/json" },
              body: JSON.stringify({ opportunity_ids: ids }),
            }
          : { method: "DELETE" },
      );
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok) throw new Error(String(data.message || "互动机会删除失败"));
      const deleted = Number(data.deleted || 0);
      setSelectedOpportunityIds([]);
      setOpportunityActionDialog(null);
      if (mode === "all") setOpportunityPage(1);
      setOpportunityFeedback(`已删除 ${deleted} 条互动机会`);
      await Promise.all([loadOpportunities(mode === "all" ? 1 : opportunityPage), refreshRuntime()]);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "互动机会删除失败");
    } finally {
      setOpportunityMutation(null);
    }
  }

  async function reviewOpportunity(id: number, action: "approve" | "reject" | "retry") {
    const edit = opportunityEdits[id];
    try {
      const response = await fetch(`${apiBase}/api/tasks/group-engagement/${taskId}/opportunities/${id}/${action}`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: action === "reject" ? undefined : JSON.stringify({
          ...edit,
          account_id: action === "retry" ? Number(edit?.retry_account_id || 0) || null : edit?.account_id,
        }),
      });
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.message || "操作失败");
      await Promise.all([loadOpportunities(opportunityPage), refreshRuntime()]);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "操作失败");
    }
  }

  async function applyRunningTargetAccount(target: Target) {
    const targetId = Number(target.id || 0);
    const accountId = Number(assignments[target.group_link] || 0);
    if (!taskId || !targetId || !accountId || accountId === Number(target.account_id || 0)) return;
    setTargetMutationId(targetId);
    setTargetMutationFeedback((current) => ({ ...current, [targetId]: "" }));
    setError("");
    try {
      const response = await fetch(`${apiBase}/api/tasks/group-engagement/${taskId}/targets/${targetId}/account`, {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ account_id: accountId }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok) throw new Error(String(data.message || "固定客服账号换绑失败"));
      setPreviewTargets((current) => current.map((item) => item.id === targetId
        ? { ...item, ...data.item, id: targetId, account_id: accountId }
        : item));
      await Promise.all([loadPersona(accountId), refreshRuntime()]);
      setTargetMutationFeedback((current) => ({
        ...current,
        [targetId]: data.runtime_refresh?.ok === false ? "已保存，监听刷新失败" : "换绑已生效",
      }));
      if (data.runtime_refresh?.ok === false) setError(String(data.message || "换绑已保存，但监听未能立即刷新"));
    } catch (exc) {
      setAssignments((current) => ({ ...current, [target.group_link]: Number(target.account_id || 0) }));
      setError(exc instanceof Error ? exc.message : "固定客服账号换绑失败");
    } finally {
      setTargetMutationId(null);
    }
  }

  async function removeRunningTarget() {
    const target = targetDeleteTarget;
    const targetId = Number(target?.id || 0);
    if (!taskId || !target || !targetId) return;
    setTargetMutationId(targetId);
    setError("");
    try {
      const response = await fetch(`${apiBase}/api/tasks/group-engagement/${taskId}/targets/${targetId}`, { method: "DELETE" });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok) throw new Error(String(data.message || "目标群移除失败"));
      setTargetDeleteTarget(null);
      await refreshRuntime();
      setPreviewTargets((current) => current.filter((item) => item.id !== targetId));
      setAssignments((current) => {
        const next = { ...current };
        delete next[target.group_link];
        return next;
      });
      if (data.runtime_refresh?.ok === false) setError(String(data.message || "目标群已移除，但监听未能立即刷新"));
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "目标群移除失败");
    } finally {
      setTargetMutationId(null);
    }
  }

  async function submit(action: "draft" | "save" | "running") {
    const targets = Object.entries(assignments)
      .filter(([, accountId]) => accountId > 0)
      .map(([group_link, account_id]) => ({
        group_link,
        account_id,
        persona_preset_id: previewTargets.find((target) => target.group_link === group_link)?.persona_preset_id || null,
      }));
    if (!name.trim()) return setError("请输入任务名称。");
    if (!config.account_group_ids.length) return setError("请选择账号组。");
    if (!targets.length) return setError("请选择至少一个目标群并分配客服账号。");
    if (isTaskRunning && previewTargets.some((target) => (
      Number(target.id || 0) > 0
      && Number(assignments[target.group_link] || 0) !== Number(target.account_id || 0)
    ))) return setError("固定客服账号有尚未生效的换绑，请先点击对应行的保存按钮。");
    if (action === "running") {
      const hasCompletePersona = targets.some((item) => {
        const presetId = Number(item.persona_preset_id || 0);
        if (presetId > 0) {
          const preset = personaPresets.find((candidate) => candidate.id === presetId);
          return Boolean(preset?.nickname.trim() && preset?.speaking_style.trim() && preset?.interaction_principles.trim());
        }
        return Boolean(personas[item.account_id]?.complete);
      });
      if (!hasCompletePersona) return setError("所有目标群的人设均未配置完整，至少需要为一个目标群绑定完整人设。");
    }
    setError("");
    await onSave({
      id: taskId || undefined,
      name: name.trim(),
      description: description.trim(),
      account_group_ids: config.account_group_ids,
      targets,
      target_filters: {},
      group_engagement_config: { ...config, account_group_ids: config.account_group_ids },
      status: taskId ? String(editingTask?.status || "draft") : "draft",
    }, action);
  }

  const currentPersonaTarget = previewTargets.find((target) => target.group_link === personaPreviewTargetLink) || null;
  const currentPersona = personaAccountId && personaPreviewTargetLink
    ? targetPersonaDrafts[personaPreviewTargetLink] || personas[personaAccountId] || { ...EMPTY_PERSONA, account_id: personaAccountId }
    : null;
  const currentTelegramProfile = personaAccountId ? telegramProfiles[personaAccountId] || { ...EMPTY_TELEGRAM_PROFILE } : null;
  const currentTelegramProfileDirty = Boolean(personaAccountId && currentTelegramProfile && telegramProfileSignature(currentTelegramProfile) !== telegramProfileSnapshots[personaAccountId]);
  const currentPersonaAccount = accounts.find((account) => account.id === personaAccountId);
  const selectedPersonaPreset = personaPresets.find((preset) => preset.id === selectedPersonaPresetId);
  const boundPersonaPreset = personaPresets.find((preset) => preset.id === Number(currentPersonaTarget?.persona_preset_id || 0));
  const personaBindingPending = Boolean(selectedPersonaPresetId && selectedPersonaPresetId !== Number(currentPersonaTarget?.persona_preset_id || 0));
  const selectedAccountGroupNames = config.account_group_ids
    .map((groupId) => accountGroups.find((group) => group.id === groupId)?.name)
    .filter((groupName): groupName is string => Boolean(groupName));
  const busy = Boolean(saving || starting || statusChanging);
  const taskStatus = String(editingTask?.status || "draft");
  const isTaskRunning = taskStatus === "running" || taskStatus === "starting";

  return (
    <>
    <Dialog open={open} onOpenChange={(_, data) => !data.open && !busy && onClose()}>
      <DialogSurface className="group-engagement-dialog-surface">
        <DialogBody className="group-engagement-dialog-body">
          <DialogTitle className="group-engagement-dialog-title">{taskId ? "编辑 AI 群组互动" : "创建 AI 群组互动"}</DialogTitle>
          <DialogContent className="group-engagement-dialog-content">
            <TabList className="group-engagement-tab-list" selectedValue={tab} onTabSelect={(_, data) => setTab(String(data.value))}>
              <Tab value="basic">基本设置</Tab>
              <Tab value="targets">目标群</Tab>
              <Tab value="personas">人设检查</Tab>
              <Tab value="opportunities" disabled={!taskId}>互动机会</Tab>
              <Tab value="runtime" disabled={!taskId}>运行状态</Tab>
            </TabList>

            {error ? <div className="task-validation-error" role="alert">{error}</div> : null}

            {tab === "basic" ? (
              <div className="group-engagement-tab-panel group-engagement-basic-panel">
                <section className="group-engagement-form-section" aria-labelledby="engagement-task-info-title">
                  <h3 id="engagement-task-info-title">任务信息</h3>
                  <div className="group-engagement-form-grid">
                    <label className="task-field-group"><span>任务名称 <b className="required-mark">*</b></span><Input value={name} onChange={(_, data) => setName(data.value)} /></label>
                    <label className="task-field-group"><span>说明</span><Input value={description} onChange={(_, data) => setDescription(data.value)} /></label>
                    <label className="task-field-group group-engagement-span-4"><span>账号组 <b className="required-mark">*</b></span>
                      <Dropdown
                        className="group-engagement-compact-control"
                        multiselect
                        placeholder="选择账号组"
                        selectedOptions={config.account_group_ids.map(String)}
                        title={selectedAccountGroupNames.join("、") || undefined}
                        value={config.account_group_ids.length ? `已选 ${config.account_group_ids.length} 个账号组` : ""}
                        onOptionSelect={(_, data) => updateConfig({ account_group_ids: data.selectedOptions.map(Number).filter((groupId) => Number.isFinite(groupId) && groupId > 0) })}
                      >
                        {accountGroups.map((group) => <Option key={group.id} value={String(group.id)} text={group.name}>{group.name}</Option>)}
                      </Dropdown>
                    </label>
                    <label className="task-field-group group-engagement-span-2"><span>互动模式</span><Select className="group-engagement-compact-control" value={config.detection_mode} onChange={(event) => updateConfig({ detection_mode: event.target.value as Config["detection_mode"] })}><option value="hybrid">智能客服</option><option value="keywords">关键词触发</option><option value="semantic">自然互动</option></Select></label>
                  </div>
                </section>

                <section className="group-engagement-form-section" aria-labelledby="engagement-trigger-title">
                  <h3 id="engagement-trigger-title">触发与节奏</h3>
                  {config.detection_mode !== "semantic" ? <div className="group-engagement-form-grid engagement-keyword-row"><label className="task-field-group group-engagement-span-6"><span>触发关键词</span><Input value={config.trigger_keywords} onChange={(_, data) => updateConfig({ trigger_keywords: data.value })} placeholder="可留空，多个关键词用逗号分隔" /></label></div> : null}
                  <div className="engagement-timing-grid">
                    <div className="task-field-group engagement-level-field">
                      <span>介入倾向</span>
                      <div className="engagement-level-control" role="radiogroup" aria-label="介入倾向">
                        {ENGAGEMENT_LEVELS.map((level) => <Button
                          key={level.value}
                          type="button"
                          appearance={config.engagement_level === level.value ? "primary" : "subtle"}
                          aria-pressed={config.engagement_level === level.value}
                          onClick={() => updateConfig({ engagement_level: level.value })}
                        >{level.label}</Button>)}
                      </div>
                      <small>{ENGAGEMENT_LEVELS.find((level) => level.value === config.engagement_level)?.description}</small>
                    </div>
                    <label className="task-field-group"><span>活跃开始</span><Input type="time" value={config.active_window_start} onChange={(_, data) => updateConfig({ active_window_start: data.value })} /></label>
                    <label className="task-field-group"><span>活跃结束</span><Input type="time" value={config.active_window_end} onChange={(_, data) => updateConfig({ active_window_end: data.value })} /></label>
                    <label className="task-field-group"><span>AI 判断间隔（秒）</span><Input type="number" min={30} value={String(config.analysis_interval_seconds)} onChange={(_, data) => updateConfig({ analysis_interval_seconds: Number(data.value) })} /></label>
                    <label className="task-field-group"><span>同群冷却（秒）</span><Input type="number" min={0} value={String(config.group_cooldown_seconds)} onChange={(_, data) => updateConfig({ group_cooldown_seconds: Number(data.value) })} /></label>
                  </div>
                  <div className="group-engagement-form-grid engagement-limits-grid">
                    <label className="task-field-group"><span>每群每日自动回复</span><Input type="number" min={0} value={String(config.daily_auto_reply_limit)} onChange={(_, data) => updateConfig({ daily_auto_reply_limit: Number(data.value) })} /></label>
                    <label className="task-field-group"><span>每日主动建议（0=不限）</span><Input type="number" min={0} value={String(config.daily_proactive_limit)} onChange={(_, data) => updateConfig({ daily_proactive_limit: Number(data.value) })} /></label>
                    <label className="task-field-group"><span>审核有效期（分钟）</span><Input type="number" min={1} value={String(config.review_expiry_minutes)} onChange={(_, data) => updateConfig({ review_expiry_minutes: Number(data.value) })} /></label>
                    <label className="task-field-group"><span>私聊接待</span><Select value={config.dm_reply_mode} onChange={(event) => updateConfig({ dm_reply_mode: event.target.value as "manual" | "ai" })}><option value="manual">人工接待</option><option value="ai">AI 续聊</option></Select></label>
                  </div>
                </section>

                <section className="group-engagement-form-section" aria-labelledby="engagement-response-title">
                  <h3 id="engagement-response-title">回复能力</h3>
                  <div className="group-engagement-switches group-engagement-response-switches">
                    <Checkbox checked={config.allow_reply_reference} onChange={(_, data) => updateConfig({ allow_reply_reference: Boolean(data.checked) })} label="允许引用原消息" />
                    <Checkbox checked={config.allow_user_mention} onChange={(_, data) => updateConfig({ allow_user_mention: Boolean(data.checked) })} label="必要时允许 @ 用户" />
                    <Checkbox checked={config.mandatory_reply_on_mention_or_reply} onChange={(_, data) => updateConfig({ mandatory_reply_on_mention_or_reply: Boolean(data.checked) })} label="被 @ 或引用时必须回复" />
                    <Checkbox checked={config.proactive_enabled} onChange={(_, data) => updateConfig({ proactive_enabled: Boolean(data.checked) })} label="允许主动参与群聊" />
                    <div className="group-engagement-auto-send-control">
                      <Checkbox checked={config.auto_send_enabled} onChange={(_, data) => updateConfig({ auto_send_enabled: Boolean(data.checked) })} label="安全内容自动发送（高风险仍需审核）" />
                      <label className="auto-send-threshold-field">
                        <span>最低置信度</span>
                        <Input
                          aria-label="自动发送最低置信度"
                          contentAfter="%"
                          disabled={!config.auto_send_enabled}
                          min={50}
                          max={100}
                          step={1}
                          type="number"
                          value={String(config.auto_send_confidence_threshold)}
                          onChange={(_, data) => updateConfig({ auto_send_confidence_threshold: Number(data.value) })}
                          onBlur={() => updateConfig({ auto_send_confidence_threshold: Math.max(50, Math.min(100, Number(config.auto_send_confidence_threshold) || 85)) })}
                        />
                      </label>
                    </div>
                  </div>
                  <div className="group-engagement-form-grid">
                    <label className="task-field-group group-engagement-span-4"><span>知识库来源</span><Select value={config.ai_knowledge_base_source} onChange={(event) => updateConfig({ ai_knowledge_base_source: event.target.value as Config["ai_knowledge_base_source"] })}><option value="default">默认知识库</option><option value="select">选择知识库</option><option value="custom">任务内填写</option></Select></label>
                    {config.ai_knowledge_base_source === "select" ? <label className="task-field-group group-engagement-span-4"><span>知识库</span><Select value={String(config.ai_knowledge_base_id || "")} onChange={(event) => updateConfig({ ai_knowledge_base_id: Number(event.target.value) || null })}><option value="">请选择</option>{knowledgeBases.map((base) => <option key={base.id} value={base.id}>{base.name}</option>)}</Select></label> : null}
                    {config.ai_knowledge_base_source === "custom" ? <label className="task-field-group group-engagement-span-8"><span>业务知识</span><Textarea rows={3} resize="vertical" value={config.ai_knowledge_base} onChange={(_, data) => updateConfig({ ai_knowledge_base: data.value })} /></label> : null}
                  </div>
                </section>
              </div>
            ) : null}

            {tab === "targets" ? (
              <div className="group-engagement-tab-panel group-engagement-panel">
                <div className="group-engagement-toolbar">
                  <Button onClick={() => void preview()} disabled={previewLoading}>{previewLoading ? "正在读取群资产..." : "刷新可用群资产"}</Button>
                  <Input
                    className="group-engagement-target-search"
                    aria-label="搜索群组"
                    contentBefore={<SearchRegular aria-hidden="true" />}
                    contentAfter={targetSearch ? <Button appearance="transparent" icon={<DismissRegular />} aria-label="清空群组搜索" onClick={() => setTargetSearch("")} /> : null}
                    placeholder="搜索群名称或链接"
                    value={targetSearch}
                    onChange={(_, data) => setTargetSearch(data.value)}
                  />
                  <span className="group-engagement-target-summary">已分配 {assignedAccountIds.length} 个账号，目标群 {assignedTargetCount} 个</span>
                </div>
                <div className="group-engagement-table">
                  <div className="group-engagement-row group-engagement-header"><span>启用</span><span>群组</span><span>成员</span><span>固定客服账号</span><span>操作</span></div>
                  {visiblePreviewTargets.map((target) => {
                    const selected = Number(assignments[target.group_link] || 0) > 0;
                    const targetId = Number(target.id || 0);
                    const selectedAccountId = Number(assignments[target.group_link] || 0);
                    const accountChanged = isTaskRunning && targetId > 0 && selectedAccountId > 0 && selectedAccountId !== Number(target.account_id || 0);
                    const targetMutating = targetMutationId === targetId;
                    return <div className="group-engagement-row" key={target.group_link}>
                      <Checkbox disabled={isTaskRunning || targetMutating} checked={selected} onChange={(_, data) => toggleTarget(target, Boolean(data.checked))} />
                      <button className="group-engagement-group-preview" type="button" title="查看最近群聊内容" onClick={() => openChatPreview(target)}>
                        <span className="group-engagement-group-name"><ChatRegular aria-hidden="true" /><strong>{target.group_name || target.group_link}</strong></span>
                        <small>{target.display_link || target.group_link}</small>
                      </button>
                      <span>{target.member_count || 0}</span>
                      <Select disabled={!selected || targetMutating} value={String(assignments[target.group_link] || "")} onChange={(event) => {
                        setAssignments((current) => ({ ...current, [target.group_link]: Number(event.target.value) }));
                        if (targetId) setTargetMutationFeedback((current) => ({ ...current, [targetId]: "" }));
                      }}>
                        <option value="">请选择账号</option>
                        {(target.candidate_account_ids || []).map((accountId) => <option key={accountId} value={accountId}>{targetAccountLabel(accounts.find((account) => account.id === accountId), accountId, target, personas[accountId])}</option>)}
                      </Select>
                      <div className="group-engagement-target-actions">
                        {isTaskRunning && targetId ? <>
                          <Tooltip content="应用客服账号换绑" relationship="label"><Button appearance="subtle" icon={<SaveRegular />} aria-label="应用客服账号换绑" disabled={!accountChanged || targetMutating} onClick={() => void applyRunningTargetAccount(target)} /></Tooltip>
                          <Tooltip content={assignedTargetCount <= 1 ? "请先停止任务，再移除最后一个目标群" : "从运行任务中移除目标群"} relationship="label"><Button appearance="subtle" icon={<DeleteRegular />} aria-label="从运行任务中移除目标群" disabled={targetMutating || assignedTargetCount <= 1} onClick={() => { setError(""); setTargetDeleteTarget(target); }} /></Tooltip>
                        </> : null}
                        {targetId && targetMutationFeedback[targetId] ? <span className={targetMutationFeedback[targetId].includes("失败") ? "warning" : ""}><CheckmarkCircleRegular aria-hidden="true" />{targetMutationFeedback[targetId]}</span> : null}
                      </div>
                    </div>;
                  })}
                  {!previewTargets.length ? <div className="group-engagement-empty">选择账号组后读取群资产。</div> : null}
                  {previewTargets.length > 0 && !visiblePreviewTargets.length ? <div className="group-engagement-empty">没有匹配的群组，请调整搜索关键词。</div> : null}
                </div>
              </div>
            ) : null}

            {tab === "personas" ? (
              <div className="group-engagement-tab-panel group-engagement-panel">
                {!assignedAccountIds.length ? <div className="group-engagement-empty">先在“目标群”中分配客服账号。</div> : <>
                  {currentPersona ? <>
                    <div className="persona-control-toolbar">
                      <label className="task-field-group"><span>目标群</span><Select disabled={personaSaving || Boolean(personaPreviewLoading) || !personaPreviewTargets.length} value={personaPreviewTargetLink} onChange={(event) => { setPersonaFeedback(""); setPersonaPreviewTargetLink(event.target.value); setPersonaPreviewResult(null); setPersonaPreviewError(""); }}><option value="">{personaPreviewTargets.length ? "请选择目标群" : "尚未分配目标群"}</option>{personaPreviewTargets.map((target) => <option key={target.group_link} value={target.group_link}>{target.group_name || target.group_link}{target.persona_name ? ` · ${target.persona_name}` : " · 未绑定人设"}</option>)}</Select></label>
                      <label className="task-field-group"><span>固定客服账号</span><Input readOnly value={personaAccountId ? accountLabel(accounts.find((account) => account.id === personaAccountId), personaAccountId) : "-"} /></label>
                      <label className="task-field-group persona-choice-field">
                        <span>选择人设</span>
                        <Select
                          disabled={personaSaving || personaPresetSaving || Boolean(personaPreviewLoading)}
                          value={selectedPersonaChoice}
                          onChange={(event) => applyPersonaChoice(event.target.value)}
                        >
                          <option value="">请选择人设</option>
                          <optgroup label="内置人设">
                            {personaPresets.filter((preset) => Boolean(preset.builtin_key)).map((preset) => <option key={preset.id} value={`saved:${preset.id}`}>{preset.name} · {preset.nickname} · {Number(preset.bound_target_count || 0)} 个群</option>)}
                          </optgroup>
                          {personaPresets.some((preset) => !preset.builtin_key) ? <optgroup label="自建人设">
                            {personaPresets.filter((preset) => !preset.builtin_key).map((preset) => <option key={preset.id} value={`saved:${preset.id}`}>{preset.name} · {preset.nickname} · {Number(preset.bound_target_count || 0)} 个群</option>)}
                          </optgroup> : null}
                        </Select>
                      </label>
                      <div className="persona-control-actions">
                        <Button appearance="primary" icon={<CheckmarkCircleRegular />} disabled={!personaBindingPending || personaSaving || personaPresetSaving || Boolean(personaPreviewLoading)} onClick={() => void bindSelectedPersonaPreset()}>{personaSaving ? "绑定中..." : "绑定"}</Button>
                        <Button icon={<AddRegular />} disabled={personaSaving || personaPresetSaving || Boolean(personaPreviewLoading)} onClick={startNewPersona}>新建人设</Button>
                      </div>
                    </div>
                    <section className={`persona-binding-panel ${personaBindingPending ? "pending" : boundPersonaPreset ? "bound" : "unbound"}`} aria-live="polite">
                      <div>
                        <strong>{personaBindingPending ? `待绑定：${selectedPersonaPreset?.name || "所选人设"}` : boundPersonaPreset ? `已绑定：${boundPersonaPreset.name}` : "尚未绑定人设"}</strong>
                        <span>{personaBindingPending ? `当前只是预览，点击“绑定”后才会应用到“${currentPersonaTarget?.group_name || currentPersonaTarget?.group_link || "当前目标群"}”` : boundPersonaPreset ? `当前群独立使用该人设；该共享人设共绑定 ${Number(boundPersonaPreset.bound_target_count || 0)} 个目标群` : "当前目标群尚未绑定人设，可以选择已有的人设或从空白内容新建"}</span>
                      </div>
                      <label className="persona-binding-name"><span>人设名称</span><Input value={personaPresetName} disabled={!boundPersonaPreset || personaBindingPending || personaSaving || personaPresetSaving} onChange={(_, data) => setPersonaPresetName(data.value)} /></label>
                      <Tooltip content={boundPersonaPreset?.builtin_key ? "内置人设不能删除，但名称和内容可以修改" : boundPersonaPreset ? "删除后，相关目标群解除关联并回退到账号默认人设" : "当前没有可删除的人设"} relationship="label"><Button appearance="subtle" icon={<DeleteRegular />} aria-label="删除当前人设" disabled={!boundPersonaPreset || Boolean(boundPersonaPreset.builtin_key) || personaSaving || personaPresetSaving} onClick={() => { rememberPersonaPresetDialogTrigger(); setError(""); setPersonaPresetDialogMode("delete"); }} /></Tooltip>
                    </section>
                    {personaFeedback ? <div className="persona-binding-feedback"><CheckmarkCircleRegular aria-hidden="true" /><span>{personaFeedback}</span></div> : null}
                    <PersonaEditor
                      key={`${personaPreviewTargetLink}:${personaAccountId}`}
                      accountLabel={accountLabel(accounts.find((account) => account.id === personaAccountId), Number(personaAccountId || 0))}
                      disabled={personaSaving || Boolean(personaPreviewLoading)}
                      showPresetBar={false}
                      telegramProfile={currentTelegramProfile || undefined}
                      telegramProfileLoading={Boolean(personaAccountId && telegramProfileLoading[personaAccountId])}
                      telegramProfileError={personaAccountId ? telegramProfileErrors[personaAccountId] : ""}
                      telegramProfileSaving={telegramProfileSaving}
                      telegramProfileDirty={currentTelegramProfileDirty}
                      telegramAccountOnline={currentPersonaAccount?.status === "online"}
                      telegramAccountOnlineChanging={personaAccountOnlineChanging}
                      value={currentPersona}
                      onChange={(nextPersona) => { setTargetPersonaDrafts((current) => ({ ...current, [personaPreviewTargetLink]: nextPersona })); setPersonaPreviewResult(null); setPersonaPreviewError(""); }}
                      onTelegramProfileChange={(nextProfile) => { setTelegramProfiles((current) => ({ ...current, [personaAccountId!]: nextProfile })); setTelegramProfileErrors((current) => ({ ...current, [personaAccountId!]: "" })); }}
                      onTelegramProfileSave={() => void saveTelegramProfile()}
                      onTelegramAccountOnlineChange={(online) => void togglePersonaAccountOnline(online)}
                    />
                    <div className="persona-editor-inline-actions">
                      <Button icon={<ChatSparkleRegular />} disabled={personaSaving || Boolean(personaPreviewLoading) || !personaPreviewTargetLink} onClick={() => void previewPersonaEffect("reply")}>{personaPreviewLoading === "reply" ? "正在生成回复..." : "预览回复效果"}</Button>
                      <Button icon={<MegaphoneRegular />} disabled={personaSaving || Boolean(personaPreviewLoading) || !personaPreviewTargetLink} onClick={() => void previewPersonaEffect("proactive")}>{personaPreviewLoading === "proactive" ? "正在生成发言..." : "预览主动发言效果"}</Button>
                      <Button icon={<AddRegular />} disabled={personaSaving || personaPresetSaving || telegramProfileSaving || personaAccountOnlineChanging || Boolean(personaPreviewLoading)} onClick={openCreatePersonaPresetDialog}>另存为独立人设</Button>
                      <Button appearance="primary" icon={<SaveRegular />} disabled={personaSaving || personaPresetSaving || telegramProfileSaving || personaAccountOnlineChanging || Boolean(personaPreviewLoading)} onClick={requestSavePersona}>{boundPersonaPreset ? "保存到已绑定人设" : "保存为新人设"}</Button>
                    </div>
                    {personaPreviewError ? <div className="persona-preview-error" role="alert">{personaPreviewError}</div> : null}
                    {personaPreviewResult ? <section className="persona-preview-result" aria-live="polite">
                      <header><div><strong>{personaPreviewResult.preview_type === "reply" ? "回复效果" : "主动发言效果"}</strong><span>{personaPreviewResult.group_name} · 参考 {personaPreviewResult.context_count} 条近期消息</span></div><span className={personaPreviewResult.delivery_status === "blocked" ? "persona-preview-blocked" : "persona-preview-only"}>{personaPreviewResult.delivery_status === "blocked" ? "已拦截，不会发送" : "仅预览，未发送"}</span></header>
                      {personaPreviewResult.source_message?.text ? <blockquote><strong>{personaPreviewResult.source_message.sender_name || "群友"}</strong><span>{personaPreviewResult.source_message.text}</span></blockquote> : null}
                      {personaPreviewResult.delivery_status === "blocked" ? <p className="persona-preview-blocked-message">{personaPreviewResult.status_message || "AI 返回的内容已拦截，正式运行时不会发送。"}</p> : <p>{personaPreviewResult.text}</p>}
                    </section> : null}
                  </> : null}
                </>}
              </div>
            ) : null}

            {tab === "opportunities" ? (
              <div className="group-engagement-tab-panel group-engagement-panel">
                <div className="engagement-opportunity-management" aria-label="互动机会数据管理">
                  <div className="engagement-opportunity-summary">
                    <Tooltip content="刷新当前页" relationship="label"><Button appearance="subtle" icon={<ArrowClockwiseRegular />} aria-label="刷新当前页" disabled={opportunitiesLoading || runtimeLoading} onClick={() => void Promise.all([loadOpportunities(opportunityPage), refreshRuntime()])} /></Tooltip>
                    <span>记录 {opportunityTotal} 条</span>
                    <span>待审核 {progress.pending_review || 0}</span>
                    <span>累计发送 {progress.sent_total ?? progress.sent ?? 0}</span>
                  </div>
                  <div className="engagement-opportunity-selection">
                    <Checkbox
                      label="全选本页"
                      checked={allCurrentOpportunitiesSelected ? true : selectedCurrentOpportunityCount > 0 ? "mixed" : false}
                      disabled={opportunitiesLoading || !opportunities.length || Boolean(opportunityMutation)}
                      onChange={(_, data) => toggleCurrentOpportunityPage(Boolean(data.checked))}
                    />
                    <span aria-live="polite">已选 {selectedOpportunityIds.length} 条</span>
                    <Tooltip content={selectedOpportunityIds.length ? `删除选中的 ${selectedOpportunityIds.length} 条` : "请先选择要删除的数据"} relationship="label"><Button
                      appearance="subtle"
                      size="small"
                      icon={<DeleteRegular />}
                      aria-label="删除选中的互动机会"
                      disabled={!selectedOpportunityIds.length || Boolean(opportunityMutation)}
                      onClick={() => { setError(""); setOpportunityActionDialog("selected"); }}
                    /></Tooltip>
                    <Tooltip content="清空全部互动机会" relationship="label"><Button
                      appearance="subtle"
                      size="small"
                      className="engagement-opportunity-danger-button"
                      icon={<DeleteDismissRegular />}
                      aria-label="清空全部互动机会"
                      disabled={!opportunityTotal || Boolean(opportunityMutation)}
                      onClick={() => { setError(""); setOpportunityActionDialog("all"); }}
                    /></Tooltip>
                  </div>
                  <label className="engagement-opportunity-retention">
                    <span>仅保留最近</span>
                    <Select
                      aria-label="互动机会保留条数"
                      value={String(config.opportunity_retention_limit || 0)}
                      disabled={Boolean(opportunityMutation)}
                      onChange={(event) => setConfig((current) => ({ ...current, opportunity_retention_limit: Number(event.target.value) }))}
                    >
                      <option value="0">全部</option>
                      <option value="50">50 条</option>
                      <option value="100">100 条</option>
                      <option value="200">200 条</option>
                      <option value="500">500 条</option>
                      <option value="1000">1000 条</option>
                      <option value="5000">5000 条</option>
                    </Select>
                    <Button
                      appearance="primary"
                      size="small"
                      disabled={Boolean(opportunityMutation) || Number(config.opportunity_retention_limit || 0) === appliedOpportunityRetentionLimit}
                      onClick={requestOpportunityRetentionUpdate}
                    >{opportunityMutation === "retention" ? "应用中..." : "应用"}</Button>
                  </label>
                  <div className="engagement-opportunity-pager" aria-label="互动机会分页">
                    <span>第 {Math.min(opportunityPage, opportunityTotalPages)} / {opportunityTotalPages} 页 · 每页 {OPPORTUNITY_PAGE_SIZE} 条</span>
                    <Tooltip content="上一页" relationship="label"><Button appearance="subtle" size="small" icon={<ChevronLeftRegular />} aria-label="上一页" disabled={opportunitiesLoading || opportunityPage <= 1} onClick={() => setOpportunityPage((page) => Math.max(1, page - 1))} /></Tooltip>
                    <Tooltip content="下一页" relationship="label"><Button appearance="subtle" size="small" icon={<ChevronRightRegular />} aria-label="下一页" disabled={opportunitiesLoading || opportunityPage >= opportunityTotalPages} onClick={() => setOpportunityPage((page) => Math.min(opportunityTotalPages, page + 1))} /></Tooltip>
                  </div>
                </div>
                {opportunityFeedback ? <div className="engagement-opportunity-management-feedback" role="status" aria-live="polite">{opportunityFeedback}</div> : null}
                <div className="engagement-opportunity-list">
                  {opportunitiesLoading ? <div className="group-engagement-empty engagement-opportunity-loading"><Spinner size="tiny" /><span>正在加载第 {opportunityPage} 页...</span></div> : opportunities.map((item) => {
                    const edit = opportunityEdits[item.id] || item;
                    const groupName = item.group_name || item.display_link || item.group_link || "未知群组";
                    const groupUrl = telegramGroupUrl(item.display_link, item.group_link);
                    const statusMeta = opportunityStatusMeta(item.status);
                    const editable = item.status === "pending_review" || item.status === "failed";
                    const feedback = item.error_message || (item.status === "sent" && !item.message_link ? "消息已发送，但当前群组无法生成可直接打开的消息链接" : statusMeta.delivery);
                    const selected = selectedOpportunityIdSet.has(item.id);
                    return <article className={`engagement-opportunity${selected ? " engagement-opportunity-selected" : ""}`} key={item.id}>
                      <header><div className="engagement-opportunity-header-main"><Checkbox aria-label={`选择 ${groupName}`} checked={selected} disabled={Boolean(opportunityMutation)} onChange={(_, data) => toggleOpportunitySelection(item.id, Boolean(data.checked))} /><div className="engagement-opportunity-heading"><strong title={groupName}>{groupUrl ? <a className="engagement-opportunity-group-link" href={groupUrl} target="_blank" rel="noopener noreferrer" title={`打开 Telegram 群：${groupName}`} aria-label={`打开 Telegram 群：${groupName}`}><span>{groupName}</span><OpenRegular aria-hidden="true" /></a> : groupName}</strong><small><b>{item.status === "sent" ? "实际发送账号" : "发送账号"}</b><span>{item.sending_account_name || `账号 #${item.account_id}`} · {item.sending_account_phone || "未记录手机号"}</span></small>{item.status === "sent" && item.sent_at ? <small><b>发送时间</b><span>{formatRuntimeTime(item.sent_at)}</span></small> : null}</div></div><span className={`engagement-opportunity-status engagement-opportunity-status-${statusMeta.tone}`}>{statusMeta.label} · {Math.round(Number(item.confidence || 0) * 100)}%</span></header>
                      <div className="engagement-source">{item.source_text || item.trigger_reason || "主动内容"}</div>
                      <Textarea resize="vertical" readOnly={!editable} value={edit.draft_text} onChange={(_, data) => setOpportunityEdits((current) => ({ ...current, [item.id]: { ...edit, draft_text: data.value } }))} />
                      <div className="group-engagement-switches">
                        <Checkbox disabled={!editable || !config.allow_reply_reference} checked={edit.use_reply_reference} onChange={(_, data) => setOpportunityEdits((current) => ({ ...current, [item.id]: { ...edit, use_reply_reference: Boolean(data.checked) } }))} label="引用原消息" />
                        <Checkbox disabled={!editable || !config.allow_user_mention || !item.target_username} checked={edit.use_user_mention} onChange={(_, data) => setOpportunityEdits((current) => ({ ...current, [item.id]: { ...edit, use_user_mention: Boolean(data.checked) } }))} label={item.target_username ? `@${item.target_username}` : "无可用 username"} />
                      </div>
                      {item.status === "failed" ? <label className="engagement-retry-account"><span>重试发送账号</span><Select value={String(edit.retry_account_id || "")} onChange={(event) => setOpportunityEdits((current) => ({ ...current, [item.id]: { ...edit, retry_account_id: Number(event.target.value) } }))}><option value="">没有已加入该群的可用账号</option>{(item.retry_candidate_account_ids || []).map((accountId) => <option key={accountId} value={accountId}>{accountLabel(accounts.find((account) => account.id === accountId), accountId)}{accountId === item.account_id ? "（原发送账号）" : ""}</option>)}</Select></label> : null}
                      <footer><span className={`engagement-opportunity-feedback engagement-opportunity-feedback-${statusMeta.tone}`} role={item.status === "failed" ? "alert" : "status"}>{feedback}</span><div>{item.status === "pending_review" ? <><Button appearance="primary" onClick={() => void reviewOpportunity(item.id, "approve")}>批准</Button><Button onClick={() => void reviewOpportunity(item.id, "reject")}>拒绝</Button></> : null}{item.status === "failed" ? <Button disabled={!edit.retry_account_id} onClick={() => void reviewOpportunity(item.id, "retry")}>用所选账号重试</Button> : null}{item.status === "sent" && item.message_link ? <Button as="a" href={item.message_link} target="_blank" rel="noreferrer" icon={<OpenRegular />}>查看消息</Button> : null}</div></footer>
                    </article>;
                  })}
                  {!opportunitiesLoading && !opportunities.length ? <div className="group-engagement-empty">暂无互动机会。</div> : null}
                </div>
              </div>
            ) : null}

            {tab === "runtime" ? (
              <div className="group-engagement-tab-panel group-engagement-panel">
                <div className="engagement-stat-grid">{[["目标群", runtimeVisibleTargets.length], ["监听中", progress.monitoring_count], ["保留记录", progress.total], ["待审核", progress.pending_review], ["累计发送", progress.sent_total ?? progress.sent], ["失败记录", progress.failed]].map(([label, value]) => <div key={String(label)}><span>{label}</span><strong>{Number(value || 0)}</strong></div>)}</div>
                <section className="engagement-runtime-policy" aria-label="当前触发节奏">
                  <div><span>回复检查</span><strong>{config.detection_mode === "keywords" ? "关键词命中后立即判断" : config.detection_mode === "semantic" ? "每轮消息停顿 20 秒后判断" : "关键词立即判断，其他消息停顿 20 秒后判断"}</strong></div>
                  <div><span>介入倾向</span><strong>{ENGAGEMENT_LEVELS.find((level) => level.value === config.engagement_level)?.label || "平衡"} · {ENGAGEMENT_LEVELS.find((level) => level.value === config.engagement_level)?.description}</strong></div>
                  <div><span>AI 调用节奏</span><strong>同群最短间隔 {config.analysis_interval_seconds} 秒；冷却中或已有候选时不调用</strong></div>
                  <div><span>发送方式</span><strong>{config.auto_send_enabled ? `安全且置信度不低于 ${config.auto_send_confidence_threshold}% 的内容自动发送，其他内容待审核` : config.mandatory_reply_on_mention_or_reply ? "普通 AI 内容需人工审核；点名安全回复自动发送" : "所有 AI 内容均需人工审核"}</strong></div>
                  <div><span>点名回应</span><strong>{config.mandatory_reply_on_mention_or_reply ? "被 @ 或引用时必须回复；高风险内容仍需审核" : "按普通互动规则判断"}</strong></div>
                  <div><span>主动内容</span><strong>{config.proactive_enabled ? `仅有新消息时检查，${config.daily_proactive_limit > 0 ? `每群每天最多 ${config.daily_proactive_limit} 条` : "每日不限数量"}` : "未开启"}</strong></div>
                </section>
                <div className="group-engagement-table"><div className="group-engagement-row runtime-row group-engagement-header"><span>群组</span><span>客服账号</span><span>收到消息</span><span>状态</span><span>异常</span></div>{runtimeVisibleTargets.map((target) => <div className="group-engagement-row runtime-row" key={target.group_link}><span>{target.group_name || target.group_link}</span><span>{targetAccountLabel(accounts.find((account) => account.id === target.account_id), Number(target.account_id || 0), target, personas[Number(target.account_id || 0)])}</span><span>{Number(target.inbound_message_count || 0)} 条<small>{formatRuntimeTime(target.last_inbound_at)}</small></span><span>{target.status || "pending"}</span><span>{target.error_message || "-"}</span></div>)}{!runtimeVisibleTargets.length ? <div className="group-engagement-empty">暂无已配置完整人设的目标群。</div> : null}</div>
                <section className="engagement-decision-feed" aria-live="polite">
                  <header><strong>最近判断</strong><Button size="small" icon={<ArrowClockwiseRegular />} onClick={() => void refreshRuntime()} disabled={runtimeLoading}>刷新</Button></header>
                  {recentDecisions.length ? recentDecisions.map((decision, index) => <div className={`engagement-decision-row ${decision.level === "warning" || decision.level === "error" ? "warning" : ""}`} key={`${decision.created_at || ""}-${decision.event_type}-${index}`}><time>{formatRuntimeTime(decision.created_at)}</time><span>{decision.message}</span></div>) : <div className="group-engagement-empty">尚无判断记录；收到新消息并完成首轮分析后会显示原因。</div>}
                </section>
              </div>
            ) : null}
          </DialogContent>
          <DialogActions className="group-engagement-dialog-actions">
            <Button appearance="secondary" disabled={busy} onClick={onClose}>关闭</Button>
            {taskId
              ? <Button disabled={busy} onClick={() => void submit("save")}>{saving && !starting ? "保存中..." : "保存"}</Button>
              : <Button disabled={busy} onClick={() => void submit("draft")}>{saving && !starting ? "保存中..." : "保存草稿"}</Button>}
            {taskId && isTaskRunning && onSetStatus
              ? <Button appearance="primary" disabled={busy} onClick={() => void onSetStatus(taskId, "stopped")}>{statusChanging ? "停止中..." : "停止任务"}</Button>
              : <Button appearance="primary" disabled={busy} onClick={() => void submit("running")}>{starting ? "启动中..." : "保存并启动"}</Button>}
          </DialogActions>
        </DialogBody>
        <OverlayDrawer open={chatDrawerOpen} onOpenChange={(_, data) => !data.open && closeChatPreview()} position="end" size="medium">
      <DrawerHeader className="asset-gmt-chat-drawer-head">
        <DrawerHeaderTitle action={(
          <div className="group-engagement-chat-header-actions">
            <Button
              appearance="subtle"
              aria-label={chatPreviewLoading ? "正在刷新消息" : "刷新消息"}
              disabled={!chatTarget || chatPreviewLoading || chatMessageSending}
              icon={<ArrowClockwiseRegular />}
              onClick={() => chatTarget && void loadChatPreview(chatTarget)}
              title="刷新消息"
            />
            <Button
              appearance="subtle"
              aria-label="关闭群聊预览"
              disabled={chatMessageSending}
              icon={<DismissRegular />}
              onClick={closeChatPreview}
              title="关闭"
            />
          </div>
        )}>
          群聊预览
        </DrawerHeaderTitle>
        <div className="asset-gmt-chat-drawer-meta">
          <strong title={chatPreview?.group_name || chatTarget?.group_name || chatTarget?.group_link}>{chatPreview?.group_name || chatTarget?.group_name || chatTarget?.group_link || "未选择群组"}</strong>
          <span title={chatTarget?.display_link || chatTarget?.group_link}>{chatTarget?.display_link || chatTarget?.group_link || "-"}</span>
          <div className="asset-gmt-chat-drawer-summary">
            <span>成员 <b>{chatPreview?.group_metadata?.member_count ?? chatTarget?.member_count ?? 0}</b></span>
            <span>最近消息 <b>{chatPreview?.total ?? 0}</b></span>
            {chatPreview?.account_id ? <span>读取账号 <b>{accountLabel(accounts.find((account) => account.id === chatPreview.account_id), chatPreview.account_id)}</b></span> : null}
          </div>
        </div>
      </DrawerHeader>
      <DrawerBody className="asset-gmt-chat-drawer-body">
        {chatPreviewLoading ? <div className="asset-gmt-chat-state" role="status" aria-live="polite">正在连接账号并读取最近群聊消息...</div> : null}
        {!chatPreviewLoading && chatPreviewError ? <div className="asset-gmt-chat-state asset-gmt-chat-state-error" role="alert">{chatPreviewError}</div> : null}
        {!chatPreviewLoading && !chatPreviewError && chatPreview && chatPreview.items.length === 0 ? <div className="asset-gmt-chat-state">最近没有可显示的文本消息，或当前候选账号无法读取消息。</div> : null}
        {!chatPreviewLoading && !chatPreviewError && chatPreview && chatPreview.items.length > 0 ? (
          <div className="asset-gmt-chat-message-list" aria-label="最近群聊消息列表">
            {chatPreview.items.map((message, index) => {
              const senderLabel = String(message.sender_name || message.sender_id || "未知成员");
              return <article key={`${String(message.id ?? "message")}-${index}`} className={message.outgoing ? "asset-gmt-chat-message asset-gmt-chat-message-outgoing" : "asset-gmt-chat-message"}>
                <div className="asset-gmt-chat-avatar" style={{ backgroundColor: chatAvatarColor(message) }} aria-hidden="true">
                  {chatAvatarInitials(message)}
                  {message.avatar_url ? <img alt="" loading="lazy" src={message.avatar_url} onError={(event) => { event.currentTarget.style.display = "none"; }} /> : null}
                </div>
                <div className="asset-gmt-chat-bubble">
                  <header><strong title={senderLabel}>{senderLabel}</strong><span>{formatChatPreviewTime(message.date)}</span></header>
                  <p>{message.text || (message.has_media ? "[媒体消息]" : "[空消息]")}</p>
                  {(message.outgoing || message.has_media) ? <footer>{message.outgoing ? "本账号发出" : ""}{message.outgoing && message.has_media ? " · " : ""}{message.has_media ? "包含媒体" : ""}</footer> : null}
                </div>
              </article>;
            })}
          </div>
        ) : null}
      </DrawerBody>
      <DrawerFooter className="asset-gmt-chat-drawer-footer group-engagement-chat-drawer-footer">
        <div className="group-engagement-chat-footer-layout">
          <div className="group-engagement-chat-composer">
            <Textarea
              aria-label="群组消息"
              maxLength={4000}
              placeholder="输入要发送到群组的消息"
              resize="none"
              rows={2}
              value={chatMessageDraft}
              onChange={(_, data) => {
                setChatMessageDraft(data.value);
                if (chatSendFeedback) setChatSendFeedback(null);
              }}
              onKeyDown={(event) => {
                if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
                event.preventDefault();
                void sendChatMessage();
              }}
            />
            <Button
              appearance="primary"
              aria-label={chatMessageSending ? "正在发送消息" : "发送消息"}
              className="group-engagement-chat-send"
              icon={chatMessageSending ? <Spinner size="tiny" /> : <SendRegular />}
              disabled={!chatTarget || chatPreviewLoading || chatMessageSending || !chatMessageDraft.trim()}
              onClick={() => void sendChatMessage()}
              title="发送消息"
            />
          </div>
          {chatSendFeedback ? (
            <div
              className={`group-engagement-chat-feedback group-engagement-chat-feedback-${chatSendFeedback.tone}`}
              role={chatSendFeedback.tone === "success" ? "status" : "alert"}
              aria-live={chatSendFeedback.tone === "success" ? "polite" : "assertive"}
            >
              {chatSendFeedback.tone === "success" ? <CheckmarkCircleRegular aria-hidden="true" /> : chatSendFeedback.tone === "restricted" ? <WarningRegular aria-hidden="true" /> : <ErrorCircleRegular aria-hidden="true" />}
              <span>{chatSendFeedback.message}</span>
            </div>
          ) : null}
        </div>
      </DrawerFooter>
        </OverlayDrawer>
    <Dialog
      open={personaPresetDialogMode !== null}
      onOpenChange={(_, data) => {
        if (!data.open && !personaPresetSaving) {
          closePersonaPresetDialog(personaPresetDialogMode === "update_shared");
        }
      }}
    >
      <DialogSurface className="persona-preset-dialog-surface">
        <DialogBody>
          <DialogTitle>{personaPresetDialogMode === "delete" ? "删除自建人设" : personaPresetDialogMode === "update_shared" ? "保存到已绑定人设" : "另存为独立人设"}</DialogTitle>
          <DialogContent>
            {personaPresetDialogMode === "delete" ? (
              <p className="persona-preset-dialog-message">确定删除“{boundPersonaPreset?.name || "当前人设"}”？使用它的目标群会解除关联，并回退到各自客服账号的默认人设（如有）。</p>
            ) : personaPresetDialogMode === "update_shared" ? (
              <div className="persona-shared-save-warning" role="alert">
                <WarningRegular aria-hidden="true" />
                <div><strong>这会修改共享人设“{personaPresetName || boundPersonaPreset?.name}”</strong><p>名称和当前编辑内容将影响 {Number(boundPersonaPreset?.bound_target_count || 0)} 个目标群及 {Number(boundPersonaPreset?.bound_account_count || 0)} 个默认绑定账号。如只想修改当前群，请取消并选择“另存为独立人设”。</p></div>
              </div>
            ) : (
              <>
                <p className="persona-preset-dialog-message">将当前编辑内容保存为一个新人设，并只绑定到当前目标群，不会影响原人设、其他群或账号默认人设。</p>
                <label className="task-field-group persona-preset-name-field">
                  <span>人设名称</span>
                  <Input autoFocus value={personaPresetName} onChange={(_, data) => setPersonaPresetName(data.value)} placeholder="例如：老码 · 独立版本" />
                </label>
              </>
            )}
            {error ? <div className="task-validation-error" role="alert">{error}</div> : null}
          </DialogContent>
          <DialogActions>
            <Button disabled={personaPresetSaving} onClick={() => closePersonaPresetDialog(personaPresetDialogMode === "update_shared")}>取消</Button>
            {personaPresetDialogMode === "delete"
              ? <Button appearance="primary" disabled={personaPresetSaving} onClick={() => void deleteSelectedPersonaPreset()}>{personaPresetSaving ? "删除中..." : "确认删除"}</Button>
              : personaPresetDialogMode === "update_shared"
                ? <Button appearance="primary" disabled={personaPresetSaving || !personaPresetName.trim()} onClick={() => void savePersonaPreset("update")}>{personaPresetSaving ? "同步中..." : "确认并同步所有绑定账号"}</Button>
                : <Button appearance="primary" disabled={personaPresetSaving || !personaPresetName.trim()} onClick={() => void savePersonaPreset("create")}>{personaPresetSaving ? "保存并绑定中..." : "保存并绑定当前目标群"}</Button>}
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
    <Dialog
      open={opportunityActionDialog !== null}
      onOpenChange={(_, data) => {
        if (!data.open && !opportunityMutation) setOpportunityActionDialog(null);
      }}
    >
      <DialogSurface>
        <DialogBody>
          <DialogTitle>{opportunityActionDialog === "all" ? "清空全部互动机会" : opportunityActionDialog === "retention" ? "应用数据保留上限" : "删除选中的互动机会"}</DialogTitle>
          <DialogContent>
            {opportunityActionDialog === "all"
              ? `确定删除当前任务的全部 ${opportunityTotal} 条互动机会？待审核和等待发送的内容也会一并删除，此操作无法撤销。`
              : opportunityActionDialog === "retention"
                ? `应用后将只保留最近 ${Number(config.opportunity_retention_limit || 0)} 条，并立即删除约 ${Math.max(0, opportunityTotal - Number(config.opportunity_retention_limit || 0))} 条最旧数据。此操作无法撤销。`
                : `确定删除已选中的 ${selectedOpportunityIds.length} 条互动机会？其中待审核或等待发送的内容也会从队列移除，此操作无法撤销。`}
            {error ? <div className="task-validation-error" role="alert">{error}</div> : null}
          </DialogContent>
          <DialogActions>
            <Button disabled={Boolean(opportunityMutation)} onClick={() => setOpportunityActionDialog(null)}>取消</Button>
            <Button
              appearance="primary"
              className="engagement-opportunity-confirm-danger"
              icon={<DeleteRegular />}
              disabled={Boolean(opportunityMutation)}
              onClick={() => opportunityActionDialog === "retention" ? void updateOpportunityRetention() : void deleteOpportunities(opportunityActionDialog === "all" ? "all" : "selected")}
            >{opportunityMutation ? "处理中..." : opportunityActionDialog === "retention" ? "确认应用" : "确认删除"}</Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
    <Dialog
      open={Boolean(targetDeleteTarget)}
      onOpenChange={(_, data) => {
        if (!data.open && targetMutationId !== Number(targetDeleteTarget?.id || 0)) setTargetDeleteTarget(null);
      }}
    >
      <DialogSurface>
        <DialogBody>
          <DialogTitle>移除运行中的目标群</DialogTitle>
          <DialogContent>
            确定从当前任务移除“{targetDeleteTarget?.group_name || targetDeleteTarget?.group_link || "当前目标群"}”？该群会立即停止监听，已有历史消息和处理记录会保留。
            {error ? <div className="task-validation-error" role="alert">{error}</div> : null}
          </DialogContent>
          <DialogActions>
            <Button disabled={targetMutationId === Number(targetDeleteTarget?.id || 0)} onClick={() => setTargetDeleteTarget(null)}>取消</Button>
            <Button appearance="primary" icon={<DeleteRegular />} disabled={targetMutationId === Number(targetDeleteTarget?.id || 0)} onClick={() => void removeRunningTarget()}>{targetMutationId === Number(targetDeleteTarget?.id || 0) ? "移除中..." : "确认移除"}</Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
      </DialogSurface>
    </Dialog>
    </>
  );
}
