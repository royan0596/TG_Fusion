import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  apiRequest,
  formatShortTime,
  uploadGeneralFiles,
  type AccountGroupItem,
  type AccountItem,
  type CrmItem,
  type GroupResourceItem,
  type KnowledgeBaseItem,
  type TaskDetailResponse,
  type TaskItem,
  type TaskRunRecordItem,
  type UploadedFileItem,
} from "./api";
import { Icon } from "./icons";
import {
  EngagementPersonaPanel,
  type EngagementTargetHoldersItem,
  type PersonaTemplateItem,
} from "./EngagementPersonaPanel";
import {
  createDefaultTaskConfig,
  exportGroupResultsCsv,
  mergeWithDefaults,
  NURTURE_PRESETS,
  SPEED_PROFILES,
} from "./taskSchemas";

export interface TaskKindMeta {
  id: string;
  name: string;
  short: string;
  desc: string;
  continuous: boolean;
  icon: Parameters<typeof Icon>[0]["name"];
  ai?: boolean;
}

interface TaskStudioModalProps {
  isMobile: boolean;
  taskKinds: readonly TaskKindMeta[];
  initialKind: string | null;
  editTask: TaskItem | null;
  initialTab?: string;
  accountGroups: AccountGroupItem[];
  accounts: AccountItem[];
  knowledgeBases: KnowledgeBaseItem[];
  onClose: () => void;
  onSaved: (task: TaskItem, warning?: string) => void;
  onToggleTask: (taskId: string) => Promise<any> | void;
  onAccountsChanged?: () => void;
  onCloneConfirmedTask?: (kind: string, name: string, targets: string[]) => void;
  onOpenConversation?: (conversationId: string) => void;
  notify: (text: string, tone?: "ok" | "warn" | "danger" | "brand") => void;
  askConfirm: (opts: {
    title: string;
    message: string;
    detail?: string;
    confirmLabel?: string;
    tone?: "danger" | "warn";
    onConfirm: () => Promise<void> | void;
  }) => void;
}

function parseLines(raw: string): string[] {
  return Array.from(
    new Set(
      raw
        .split(/[\r\n,，]+/)
        .map((s) => s.trim())
        .filter(Boolean),
    ),
  );
}

export const TaskStudioModal: React.FC<TaskStudioModalProps> = ({
  isMobile,
  taskKinds,
  initialKind,
  editTask,
  initialTab,
  accountGroups,
  accounts: initialAccounts,
  knowledgeBases,
  onClose,
  onSaved,
  onToggleTask,
  onAccountsChanged,
  onCloneConfirmedTask,
  onOpenConversation,
  notify,
  askConfirm,
}) => {
  const isEdit = Boolean(editTask?.id);
  const [pickingKind, setPickingKind] = useState<boolean>(!editTask && !initialKind);
  const [kind, setKind] = useState<string>(editTask?.kind || initialKind || "monitor");
  const [name, setName] = useState<string>(editTask?.name || "");
  const [groupName, setGroupName] = useState<string>(editTask?.group_name || accountGroups[0]?.name || "默认分组");
  const [cfg, setCfg] = useState<Record<string, any>>(() =>
    mergeWithDefaults(editTask?.kind || initialKind || "monitor", editTask?.config as Record<string, any>),
  );
  const [monitorKeywordsText, setMonitorKeywordsText] = useState<string>(() => {
    const raw = (editTask?.config as Record<string, any> | undefined)?.keywords;
    return Array.isArray(raw) ? raw.join(", ") : String(raw || "");
  });
  const [attachmentIds, setAttachmentIds] = useState<string[]>(editTask?.attachment_file_ids || []);
  const [uploadedAttachments, setUploadedAttachments] = useState<UploadedFileItem[]>([]);
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedTip, setSavedTip] = useState(false);
  const savedTipTimerRef = useRef<number | null>(null);
  const [togglingTask, setTogglingTask] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);

  // Full unfiltered account catalog for this modal (independent of main Accounts tab filters & 120-item page cap)
  const [accounts, setAllAccounts] = useState<AccountItem[]>(initialAccounts);
  const [accountsLoading, setAccountsLoading] = useState<boolean>(false);

  const loadFullAccounts = useCallback(async () => {
    setAccountsLoading(true);
    try {
      const res = await apiRequest<{ items: AccountItem[]; total?: number }>("/api/saas/accounts?limit=1000");
      if (Array.isArray(res.items)) {
        setAllAccounts(res.items);
        setAccLocalOnline({});
      }
    } catch {
      // Keep fallback accounts on transient error
    } finally {
      setAccountsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadFullAccounts();
  }, [loadFullAccounts]);

  // Execution accounts picker filters & live online/offline controls
  const [accGroupFilter, setAccGroupFilter] = useState<string>("all");
  const [accStatusFilter, setAccStatusFilter] = useState<"all" | "online" | "offline" | "selected">("all");
  const [accSearch, setAccSearch] = useState<string>("");
  const [accBusyIds, setAccBusyIds] = useState<Record<string, boolean>>({});
  const [accBulkConnecting, setAccBulkConnecting] = useState<boolean>(false);
  const [accLocalOnline, setAccLocalOnline] = useState<Record<string, boolean>>({});
  const [accConnectFeedback, setAccConnectFeedback] = useState<Record<string, { ok: boolean; text: string }>>({});
  // Per-account inline actions (+ Contact / + Join Group or Channel) & Monitor Forward Pre-flight
  const [accActionPanel, setAccActionPanel] = useState<{ accId: string; mode: "contact" | "join" } | null>(null);
  const [accActionInput, setAccActionInput] = useState<string>("");
  const [accActionBusyId, setAccActionBusyId] = useState<string | null>(null);

  // Group Engagement: per-target joined-account holders + bound personas + live account health check
  const [engTargetHolders, setEngTargetHolders] = useState<EngagementTargetHoldersItem[]>([]);
  const [engPersonaTemplates, setEngPersonaTemplates] = useState<PersonaTemplateItem[]>([]);
  const [engHoldersLoading, setEngHoldersLoading] = useState<boolean>(false);
  const [engFocusPersonaAccId, setEngFocusPersonaAccId] = useState<string | null>(null);
  const [engSubView, setEngSubView] = useState<"selected" | "pick">(() =>
    (editTask?.config as any)?.targets?.length > 0 ? "selected" : "pick",
  );
  const [engTagsExpanded, setEngTagsExpanded] = useState<boolean>(false);
  const [engHealthBusy, setEngHealthBusy] = useState<boolean>(false);
  const [engCheckingAccId, setEngCheckingAccId] = useState<string | null>(null);
  const [engAccHealth, setEngAccHealth] = useState<
    Record<string, { ok: boolean; live_connected: boolean; risk_code: string; message: string }>
  >({});
  const [preflightBusy, setPreflightBusy] = useState<boolean>(false);
  const [preflightResult, setPreflightResult] = useState<{
    ok: boolean;
    summary: string;
    errors: Array<{
      account_id: string;
      account_handle: string;
      target: string;
      target_title?: string;
      target_type: string;
      fix_hint: string;
      ok: boolean;
      reason: string;
    }>;
    checks: Array<any>;
  } | null>(null);

  // Target paste & library pickers (inline segmented views — zero nested modal!)
  const [targetSubView, setTargetSubView] = useState<"selected" | "library" | "paste">(() =>
    (editTask?.config as any)?.targets?.length > 0 ? "selected" : "library",
  );
  const [libTagBarOpen, setLibTagBarOpen] = useState(true);
  const [pasteGroupsText, setPasteGroupsText] = useState("");
  const [targetSearch, setTargetSearch] = useState("");
  const [targetPage, setTargetPage] = useState(0);
  const [pasteContactsText, setPasteContactsText] = useState("");
  const [creatorPickerOpen, setCreatorPickerOpen] = useState(false);
  const [creatorSearch, setCreatorSearch] = useState("");
  const [creatorGroupFilter, setCreatorGroupFilter] = useState("all");
  const [creatorOnlineOnly, setCreatorOnlineOnly] = useState(false);
  const [libGroups, setLibGroups] = useState<GroupResourceItem[]>([]);
  const [libGroupsTotal, setLibGroupsTotal] = useState(0);
  const [libGroupsAllTotal, setLibGroupsAllTotal] = useState(0);
  const [libSystemTotal, setLibSystemTotal] = useState(0);
  const [libTenantTotal, setLibTenantTotal] = useState(0);
  const [libGroupSource, setLibGroupSource] = useState<"all" | "system" | "tenant">("all");
  const [libGroupsUntaggedCount, setLibGroupsUntaggedCount] = useState(0);
  const [libGroupTagCounts, setLibGroupTagCounts] = useState<Array<{ id: string; name: string; color: string; count: number }>>([]);
  const [libGroupSearch, setLibGroupSearch] = useState("");
  const [libGroupPerm, setLibGroupPerm] = useState<string>("all");
  const [libGroupPolicyMode, setLibGroupPolicyMode] = useState<"all" | "exclude_readonly" | "no_policies" | "has_policies">("all");
  const [libGroupMinMembers, setLibGroupMinMembers] = useState("");
  const [libGroupTags, setLibGroupTags] = useState<string[]>([]);
  const [libGroupUntagged, setLibGroupUntagged] = useState(false);
  const [libGroupPage, setLibGroupPage] = useState(0);
  const [libGroupLoading, setLibGroupLoading] = useState(false);
  const [libGroupBatchBusy, setLibGroupBatchBusy] = useState(false);
  const [libContacts, setLibContacts] = useState<CrmItem[]>([]);
  const [libContactTotal, setLibContactTotal] = useState(0);
  const [libContactKind, setLibContactKind] = useState<"all" | "customer" | "contact">("all");
  const [libContactSearch, setLibContactSearch] = useState("");
  const [libContactTags, setLibContactTags] = useState<string[]>([]);
  const [libContactAvailableTags, setLibContactAvailableTags] = useState<Array<{ name: string; count: number }>>([]);
  const [libContactInvitableOnly, setLibContactInvitableOnly] = useState(true);
  const [libContactRequireUser, setLibContactRequireUser] = useState(false);
  const [libContactPage, setLibContactPage] = useState(0);
  const [libContactLoading, setLibContactLoading] = useState(false);
  const [libContactExporting, setLibContactExporting] = useState(false);
  const [contactSubView, setContactSubView] = useState<"selected" | "crm" | "paste">(() => {
    const initLen = Array.isArray((editTask?.config as Record<string, any> | undefined)?.contact_list)
      ? ((editTask?.config as Record<string, any>).contact_list as unknown[]).length
      : 0;
    return initLen > 0 ? "selected" : "crm";
  });
  const [selectedContactSearch, setSelectedContactSearch] = useState("");
  const [selectedContactPage, setSelectedContactPage] = useState(0);

  // Asset Group Message: real joined-group assets held by selected account groups
  const [assetPreview, setAssetPreview] = useState<{
    selected_account_count: number;
    accounts_with_assets_count: number;
    total_unique_groups: number;
    filtered_total: number;
    sendable_groups: number;
    restricted_groups: number;
    available_tags: Array<{ name: string; count: number }>;
    items: Array<{
      link: string;
      tg_chat_id: string;
      title: string;
      kind: string;
      member_count: number;
      holder_count: number;
      available_holder_count: number;
      restricted_holder_count: number;
      holder_accounts: Array<{
        id: string;
        handle: string;
        display_name: string;
        status: string;
        live_connected?: boolean;
        has_encrypted_session?: boolean;
        risk_code?: string;
        risk_reason?: string;
        can_send: boolean;
        has_persona?: boolean;
        persona_name?: string;
        persona_occupation?: string;
        persona_summary?: string;
      }>;
      permission: string;
      sendable: boolean;
      send_exclusion_reason: string;
      tags: string[];
      manual_policies: Array<{ rule_key: string; action: string; note?: string }>;
      active_policy_count: number;
    }>;
  } | null>(null);
  const [assetLoading, setAssetLoading] = useState(false);
  const [assetSearch, setAssetSearch] = useState("");
  const [assetPermFilter, setAssetPermFilter] = useState<"all" | "sendable" | "restricted">("all");
  const [assetMinMembers, setAssetMinMembers] = useState("");
  const [assetSelectedTags, setAssetSelectedTags] = useState<string[]>([]);
  const [assetOnlyPicked, setAssetOnlyPicked] = useState(false);
  const [assetPage, setAssetPage] = useState(0);
  // Quick batch-tag panel inside Asset Group Target Pool
  const [quickTagOpen, setQuickTagOpen] = useState(false);
  const [quickTagMode, setQuickTagMode] = useState<"add" | "remove">("add");
  const [quickTagCatalog, setQuickTagCatalog] = useState<Array<{ id: string; name: string; color: string; is_system?: boolean }>>([]);
  const [quickTagPicked, setQuickTagPicked] = useState<string[]>([]);
  const [quickTagCustom, setQuickTagCustom] = useState("");
  const [quickTagBusy, setQuickTagBusy] = useState(false);

  // Edit-mode runtime details & records
  const [detail, setDetail] = useState<TaskDetailResponse | null>(null);
  const [records, setRecords] = useState<TaskRunRecordItem[]>([]);
  const [recordsTotal, setRecordsTotal] = useState(0);
  const [recByStatus, setRecByStatus] = useState<Record<string, number>>({});
  const [recStatusFilter, setRecStatusFilter] = useState("all");
  const [recActionFilter, setRecActionFilter] = useState("all");
  const [recLoading, setRecLoading] = useState(false);
  const [oppDrafts, setOppDrafts] = useState<Record<string, string>>({});
  const [nowTs, setNowTs] = useState<number>(() => Date.now());

  const allRecordsCount = useMemo(() => {
    const sum = Object.values(recByStatus).reduce((acc, n) => acc + Number(n || 0), 0);
    return sum > 0 ? sum : recordsTotal;
  }, [recByStatus, recordsTotal]);

  // Tabs tailored to each task kind (full desktop parity!)
  const tabs = useMemo(() => {
    if (kind === "monitor") {
      return [
        { id: "basic", label: "基础与规则" },
        { id: "groups", label: `目标群 (${(cfg.targets || []).length})` },
        { id: "accounts", label: `执行账号 (${(cfg.account_ids || []).length})` },
        ...(isEdit ? [{ id: "records", label: `命中记录 (${allRecordsCount})` }] : []),
      ];
    }
    if (kind === "asset_group_message" || kind === "group_message") {
      return [
        { id: "basic", label: "基础与策略" },
        { id: "content", label: "内容与附件" },
        { id: "groups", label: `目标群池 (${(cfg.targets || []).length})` },
        ...(isEdit
          ? [
              { id: "records", label: `执行记录 (${allRecordsCount})` },
              { id: "results", label: `群组结果 (${detail?.group_results?.length ?? 0})` },
            ]
          : []),
      ];
    }
    if (kind === "group_engagement") {
      return [
        { id: "basic", label: "触发与节奏" },
        { id: "groups", label: `目标群 (${(cfg.targets || []).length})` },
        { id: "persona", label: "AI 知识库与人设" },
        ...(isEdit
          ? [
              { id: "opportunities", label: `互动机会 (${allRecordsCount})` },
              { id: "runtime", label: "运行监控" },
            ]
          : []),
      ];
    }
    if (kind === "active_user_collect") {
      return [
        { id: "basic", label: "采集与筛选" },
        { id: "groups", label: `目标群 (${(cfg.targets || []).length})` },
        { id: "accounts", label: `执行账号 (${(cfg.account_ids || []).length})` },
        ...(isEdit ? [{ id: "records", label: `采集结果 (${allRecordsCount})` }] : []),
      ];
    }
    if (kind === "bulk_invite") {
      return [
        { id: "basic", label: "目标与风控" },
        { id: "contacts", label: `联系人 (${(cfg.contact_list || []).length})` },
        ...(isEdit ? [{ id: "runtime", label: "执行进度" }] : []),
      ];
    }
    if (kind === "bulk_join_groups") {
      return [
        { id: "basic", label: "加群策略" },
        { id: "groups", label: `目标群 (${(cfg.targets || []).length})` },
        ...(isEdit
          ? [
              { id: "records", label: `执行记录 (${allRecordsCount})` },
              { id: "results", label: `群组结果 (${detail?.group_results?.length ?? 0})` },
            ]
          : []),
      ];
    }
    return [
      { id: "basic", label: "养号策略与内容" },
      { id: "groups", label: `目标群 (${(cfg.targets || []).length})` },
      ...(isEdit ? [{ id: "runtime", label: `养号监控 (${allRecordsCount})` }] : []),
    ];
  }, [kind, cfg, isEdit, allRecordsCount, detail?.group_results?.length]);

  const [tab, setTab] = useState<string>(initialTab || "basic");

  // Refresh authoritative live online/offline status whenever entering the accounts tab
  useEffect(() => {
    if (tab === "accounts") {
      void loadFullAccounts();
    }
  }, [tab, loadFullAccounts]);

  const engTargetsKey = useMemo(() => {
    if (kind !== "group_engagement") return "";
    const list = Array.isArray(cfg.targets) ? cfg.targets : [];
    return list.join("\n");
  }, [kind, cfg.targets]);

  const engAccGroupIdsKey = JSON.stringify(Array.isArray(cfg.account_group_ids) ? cfg.account_group_ids : []);

  const loadEngagementHolders = useCallback(async () => {
    if (kind !== "group_engagement") return;
    const links = Array.isArray(cfg.targets) ? cfg.targets : [];
    const gIds: string[] = Array.isArray(cfg.account_group_ids) ? cfg.account_group_ids : [];
    setEngHoldersLoading(true);
    try {
      const res = await apiRequest<{
        items: EngagementTargetHoldersItem[];
        persona_templates: PersonaTemplateItem[];
      }>("/api/saas/tasks/engagement-target-holders", {
        method: "POST",
        body: JSON.stringify({ target_links: links, account_group_ids: gIds }),
      });
      setEngTargetHolders(res.items || []);
      setEngPersonaTemplates(res.persona_templates || []);
    } catch {
      // keep existing state on transient error
    } finally {
      setEngHoldersLoading(false);
    }
  }, [kind, engTargetsKey, engAccGroupIdsKey]);

  useEffect(() => {
    if (kind === "group_engagement") {
      void loadEngagementHolders();
    }
  }, [kind, loadEngagementHolders]);

  const setEngagementGroupAccount = (groupLink: string, accountId: string) => {
    setCfg((prev) => {
      const prevMap = (prev.group_account_map && typeof prev.group_account_map === "object"
        ? { ...prev.group_account_map }
        : {}) as Record<string, string>;
      if (accountId) {
        prevMap[groupLink] = accountId;
      } else {
        delete prevMap[groupLink];
      }
      const uniqueIds = Array.from(new Set(Object.values(prevMap).filter(Boolean)));
      return { ...prev, group_account_map: prevMap, account_ids: uniqueIds };
    });
  };

  const autoAssignEngagementAccounts = () => {
    if (!engTargetHolders.length) return;
    setCfg((prev) => {
      const prevMap = (prev.group_account_map && typeof prev.group_account_map === "object"
        ? { ...prev.group_account_map }
        : {}) as Record<string, string>;
      let assigned = 0;
      for (const item of engTargetHolders) {
        if (prevMap[item.link] || prevMap[item.canonical_link]) continue;
        if (item.holders.length > 0) {
          prevMap[item.link] = item.holders[0].account_id;
          assigned += 1;
        }
      }
      const uniqueIds = Array.from(new Set(Object.values(prevMap).filter(Boolean)));
      notify(assigned > 0 ? `已为 ${assigned} 个目标群自动分配最优互动小号（优先已配人设与在线号）` : "所有可分配群均已选定小号", "ok");
      return { ...prev, group_account_map: prevMap, account_ids: uniqueIds };
    });
  };

  const handleKindChange = (nextKind: string) => {
    setKind(nextKind);
    setCfg(createDefaultTaskConfig(nextKind));
    setMonitorKeywordsText("");
    setTab("basic");
    setShowAdvanced(false);
    setPickingKind(false);
  };

  const liveStatus = detail?.status || editTask?.status || "draft";

  // Load detail & records in edit mode
  const loadRuntimeData = useCallback(
    async (silent = false) => {
      if (!editTask) return;
      if (!silent) setRecLoading(true);
      try {
        const qs = new URLSearchParams({ limit: "150" });
        if (recStatusFilter !== "all") qs.set("status", recStatusFilter);
        const [detRes, recRes] = await Promise.all([
          apiRequest<TaskDetailResponse>(`/api/saas/tasks/${editTask.id}`),
          apiRequest<{ total: number; by_status?: Record<string, number>; items: TaskRunRecordItem[] }>(
            `/api/saas/tasks/${editTask.id}/records?${qs.toString()}`,
          ),
        ]);
        setDetail(detRes);
        setRecords(recRes.items || []);
        setRecordsTotal(recRes.total || 0);
        setRecByStatus(recRes.by_status || {});
      } catch {
        // ignore transient error
      } finally {
        if (!silent) setRecLoading(false);
      }
    },
    [editTask, recStatusFilter],
  );

  useEffect(() => {
    if (isEdit) void loadRuntimeData();
  }, [isEdit, loadRuntimeData]);

  // Auto-poll every 2s while task is running so user sees real-time progress & execution logs
  useEffect(() => {
    if (!isEdit || liveStatus !== "running") return;
    const timer = window.setInterval(() => {
      void loadRuntimeData(true);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [isEdit, liveStatus, loadRuntimeData]);

  // Local 1-second ticker for smooth live countdown to next execution
  useEffect(() => {
    if (!isEdit || liveStatus !== "running") return;
    const tick = window.setInterval(() => setNowTs(Date.now()), 1000);
    return () => window.clearInterval(tick);
  }, [isEdit, liveStatus]);

  // Fetch REAL joined-group assets held by selected account groups (for asset_group_message)
  const selectedAccGroupIdsKey = JSON.stringify(Array.isArray(cfg.account_group_ids) ? cfg.account_group_ids : []);
  const selectedAssetTagsKey = JSON.stringify(assetSelectedTags);
  const excludeUnsendableFlag = Boolean(cfg.asset_group_message_config?.exclude_unsendable);

  const loadAssetGroupPreview = useCallback(async () => {
    if (kind !== "asset_group_message" && kind !== "group_message" && kind !== "group_engagement") return;
    const gIds: string[] = Array.isArray(cfg.account_group_ids) ? cfg.account_group_ids : [];
    if (!gIds.length) {
      setAssetPreview(null);
      setQuickTagOpen(false);
      return;
    }
    const gNames: string[] = accountGroups.filter((g) => gIds.includes(g.id)).map((g) => g.name);
    setAssetLoading(true);
    try {
      const res = await apiRequest<NonNullable<typeof assetPreview>>("/api/saas/tasks/asset-group-preview", {
        method: "POST",
        body: JSON.stringify({
          account_group_ids: gIds,
          account_group_names: gNames,
          exclude_unsendable: false,
          permission: assetPermFilter,
          tags: assetSelectedTags,
          min_member_count: Number(assetMinMembers || 0) || 0,
          q: assetSearch.trim(),
        }),
      });
      setAssetPreview(res);
      setAssetPage(0);
    } catch (e) {
      notify(e instanceof Error ? e.message : "加载所选账号群资产失败", "danger");
    } finally {
      setAssetLoading(false);
    }
  }, [
    accountGroups,
    assetMinMembers,
    assetPermFilter,
    assetSearch,
    assetSelectedTags,
    cfg.account_group_ids,
    kind,
    notify,
  ]);

  useEffect(() => {
    if (kind !== "asset_group_message" && kind !== "group_message" && kind !== "group_engagement") return;
    const timer = window.setTimeout(() => {
      void loadAssetGroupPreview();
    }, 180);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, selectedAccGroupIdsKey, groupName, assetPermFilter, assetMinMembers, assetSearch, selectedAssetTagsKey, excludeUnsendableFlag]);

  useEffect(() => {
    if (!quickTagOpen) return;
    void apiRequest<{ items: Array<{ id: string; name: string; color: string; is_system?: boolean }> }>("/api/saas/group-tags")
      .then((r) => setQuickTagCatalog(r.items || []))
      .catch(() => {});
  }, [quickTagOpen]);

  const libGroupTagsKey = JSON.stringify(libGroupTags);

  const buildLibGroupQuery = useCallback(
    (extra?: Record<string, string>) => {
      const qs = new URLSearchParams();
      if (libGroupSource !== "all") qs.set("source", libGroupSource);
      if (libGroupSearch.trim()) qs.set("q", libGroupSearch.trim());
      qs.set("exclude_channels", "true");
      if (libGroupPerm !== "all") qs.set("permission", libGroupPerm);
      if (libGroupPolicyMode !== "all") qs.set("policy_mode", libGroupPolicyMode);
      if (libGroupTags.length) qs.set("tags", libGroupTags.join(","));
      if (libGroupUntagged) qs.set("untagged", "true");
      const minMem = Number(libGroupMinMembers || 0) || 0;
      if (minMem > 0) qs.set("min_member_count", String(minMem));
      if (extra) {
        for (const [k, v] of Object.entries(extra)) qs.set(k, v);
      }
      return qs;
    },
    [libGroupSource, libGroupSearch, libGroupPerm, libGroupPolicyMode, libGroupTags, libGroupUntagged, libGroupMinMembers],
  );

  // Fetch TG resource library when user is in the inline "library" view (paginated, 30/page)
  const libGroupActive =
    tab === "groups" &&
    targetSubView === "library" &&
    kind !== "asset_group_message" &&
    kind !== "group_message" &&
    kind !== "group_engagement";
  useEffect(() => {
    if (!libGroupActive) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      setLibGroupLoading(true);
      const qs = buildLibGroupQuery({ limit: "30", offset: String(libGroupPage * 30) });
      void apiRequest<{
        total: number;
        all_total: number;
        system_total?: number;
        tenant_total?: number;
        untagged_count: number;
        tag_counts: Array<{ id: string; name: string; color: string; count: number }>;
        items: GroupResourceItem[];
      }>(`/api/saas/groups?${qs.toString()}`)
        .then((r) => {
          if (cancelled) return;
          setLibGroups(r.items || []);
          setLibGroupsTotal(Number(r.total || 0));
          setLibGroupsAllTotal(Number(r.all_total || r.total || 0));
          setLibSystemTotal(Number(r.system_total || 0));
          setLibTenantTotal(Number(r.tenant_total || 0));
          setLibGroupsUntaggedCount(Number(r.untagged_count || 0));
          if (Array.isArray(r.tag_counts)) setLibGroupTagCounts(r.tag_counts);
        })
        .catch(() => {})
        .finally(() => {
          if (!cancelled) setLibGroupLoading(false);
        });
    }, 150);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [libGroupActive, libGroupSource, libGroupSearch, libGroupPerm, libGroupPolicyMode, libGroupTagsKey, libGroupUntagged, libGroupMinMembers, libGroupPage]);

  // Fetch CRM library inline when bulk_invite Contacts -> CRM sub-view is active
  const libContactActive = kind === "bulk_invite" && tab === "contacts" && contactSubView === "crm";
  const libContactTagsKey = libContactTags.join(",");
  useEffect(() => {
    setLibContactPage(0);
  }, [libContactKind, libContactSearch, libContactTagsKey, libContactInvitableOnly, libContactRequireUser]);

  useEffect(() => {
    if (!libContactActive) return;
    let cancelled = false;
    setLibContactLoading(true);
    const timer = window.setTimeout(() => {
      const qs = new URLSearchParams({
        limit: "40",
        offset: String(libContactPage * 40),
      });
      if (libContactKind !== "all") qs.set("kind", libContactKind);
      if (libContactSearch.trim()) qs.set("q", libContactSearch.trim());
      if (libContactTagsKey) qs.set("tag", libContactTagsKey);
      if (libContactInvitableOnly) qs.set("can_invite", "not_blocked");
      if (libContactRequireUser) qs.set("require_username", "true");
      void apiRequest<{
        items: CrmItem[];
        total?: number;
        available_tags?: Array<{ name: string; count: number }>;
      }>(`/api/saas/crm?${qs.toString()}`)
        .then((r) => {
          if (cancelled) return;
          setLibContacts(r.items || []);
          setLibContactTotal(Number(r.total ?? (r.items || []).length));
          if (Array.isArray(r.available_tags)) {
            setLibContactAvailableTags(r.available_tags);
          }
        })
        .catch(() => {})
        .finally(() => {
          if (!cancelled) setLibContactLoading(false);
        });
    }, 150);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [libContactActive, libContactKind, libContactSearch, libContactTagsKey, libContactInvitableOnly, libContactRequireUser, libContactPage]);

  const setField = (k: string, v: unknown) => setCfg((prev) => ({ ...prev, [k]: v }));
  const setNested = (section: string, k: string, v: unknown) =>
    setCfg((prev) => ({ ...prev, [section]: { ...(prev[section] || {}), [k]: v } }));

  const addTargets = (links: string[]) => {
    const cur: string[] = Array.isArray(cfg.targets) ? cfg.targets : [];
    const merged = Array.from(new Set([...cur, ...links.map((x) => x.trim()).filter(Boolean)]));
    setField("targets", merged);
  };
  const removeTarget = (link: string) => {
    setField(
      "targets",
      (cfg.targets || []).filter((x: string) => x !== link),
    );
  };

  const addContacts = (items: string[]) => {
    const cur: string[] = Array.isArray(cfg.contact_list) ? cfg.contact_list : [];
    const merged = Array.from(new Set([...cur, ...items.map((x) => x.trim()).filter(Boolean)]));
    setField("contact_list", merged);
  };
  const removeContact = (handle: string) => {
    setField(
      "contact_list",
      (cfg.contact_list || []).filter((x: string) => x !== handle),
    );
  };

  const toggleAccountGroupId = (gid: string) => {
    const cur: string[] = Array.isArray(cfg.account_group_ids) ? cfg.account_group_ids : [];
    const next = cur.includes(gid) ? cur.filter((x) => x !== gid) : [...cur, gid];
    setField("account_group_ids", next);
    const firstGrp = accountGroups.find((g) => next.includes(g.id));
    if (firstGrp) setGroupName(firstGrp.name);
  };

  const toggleAccountId = (aid: string) => {
    const cur: string[] = Array.isArray(cfg.account_ids) ? cfg.account_ids : [];
    setField("account_ids", cur.includes(aid) ? cur.filter((x) => x !== aid) : [...cur, aid]);
  };

  const handleUploadAttachments = async (files: FileList | null) => {
    if (!files?.length) return;
    setUploading(true);
    try {
      const items = await uploadGeneralFiles("task_media", files);
      setUploadedAttachments((prev) => [...prev, ...items]);
      setAttachmentIds((prev) => [...prev, ...items.map((x) => x.id)]);
      notify(`已上传 ${items.length} 个云端媒体附件`, "ok");
    } catch (err) {
      notify(err instanceof Error ? err.message : "上传附件失败", "danger");
    } finally {
      setUploading(false);
    }
  };

  const handleUploadTextList = async (files: FileList | null, targetField: "targets" | "contact_list") => {
    if (!files?.length) return;
    try {
      const text = await files[0].text();
      const parsed = parseLines(text);
      if (targetField === "targets") addTargets(parsed);
      else addContacts(parsed);
      notify(`从 ${files[0].name} 解析导入 ${parsed.length} 条`, "ok");
    } catch {
      notify("读取文件失败", "danger");
    }
  };

  const handleSave = async (startImmediately: boolean) => {
    const km = taskKinds.find((k) => k.id === kind) || taskKinds[0];
    const cleanName = name.trim() || `${km.name} · 云端任务`;

    // Client-side instant pre-flight for Active User Collect when clicking "创建并立即启动"
    if (!editTask?.id && startImmediately && kind === "active_user_collect") {
      const pickedIds: string[] = Array.isArray(cfg.account_ids) ? cfg.account_ids.filter(Boolean) : [];
      if (pickedIds.length === 0) {
        const msg = "采集任务启动前请至少勾选 1 个执行账号并确保其在线";
        setPreflightResult({
          ok: false,
          summary: msg,
          errors: [
            {
              account_id: "",
              account_handle: "未选择执行账号",
              target: "执行账号",
              target_type: "account",
              ok: false,
              reason: "请至少勾选 1 个执行账号并点击「上线」后再启动",
              fix_hint: "select_account",
            },
          ],
          checks: [],
        });
        setTab("accounts");
        notify(msg, "warn");
        return;
      }
      const accMap = new Map(accounts.map((a) => [a.id, a]));
      const offlineErrors: Array<{
        account_id: string;
        account_handle: string;
        target: string;
        target_type: string;
        ok: boolean;
        reason: string;
        fix_hint: string;
      }> = [];
      for (const id of pickedIds) {
        const acc = accMap.get(id);
        if (!acc || !isAccountOnline(acc)) {
          offlineErrors.push({
            account_id: id,
            account_handle: acc ? acc.handle || acc.phone || acc.display_name : id.slice(0, 8),
            target: "在线状态",
            target_type: "account",
            ok: false,
            reason: acc && !acc.has_encrypted_session ? "账号缺少有效加密会话，无法上线" : "账号当前离线，请先点击「上线」后再启动",
            fix_hint: acc && !acc.has_encrypted_session ? "no_session" : "go_online",
          });
        }
      }
      if (offlineErrors.length > 0) {
        const msg = `所选执行账号中有 ${offlineErrors.length} 个处于离线状态，请先上线后再启动`;
        setPreflightResult({
          ok: false,
          summary: msg,
          errors: offlineErrors,
          checks: [],
        });
        setTab("accounts");
        notify(msg, "warn");
        return;
      }
    }

    setSaving(true);
    try {
      if (editTask?.id) {
        const updated = await apiRequest<TaskItem>(`/api/saas/tasks/${editTask.id}`, {
          method: "PUT",
          body: JSON.stringify({
            name: cleanName,
            group_name: groupName,
            config: cfg,
            attachment_file_ids: attachmentIds,
          }),
        });
        onSaved(updated);
        setSavedTip(true);
        if (savedTipTimerRef.current) window.clearTimeout(savedTipTimerRef.current);
        savedTipTimerRef.current = window.setTimeout(() => setSavedTip(false), 2600);
      } else {
        const created = await apiRequest<
          TaskItem & {
            warning?: string;
            preflight_failed?: boolean;
            preflight_message?: string;
            preflight_errors?: Array<any>;
          }
        >("/api/saas/tasks", {
          method: "POST",
          body: JSON.stringify({
            kind,
            name: cleanName,
            group_name: groupName,
            targets: Array.isArray(cfg.targets) ? cfg.targets : [],
            keywords: Array.isArray(cfg.keywords) ? cfg.keywords : [],
            message_text: String(cfg.first_reply_templates || cfg.message || ""),
            config: cfg,
            attachment_file_ids: attachmentIds,
            start_immediately: startImmediately,
          }),
        });
        onSaved(created, created.warning);
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : "保存任务失败", "danger");
    } finally {
      setSaving(false);
    }
  };

  const handleRecordAction = async (rec: TaskRunRecordItem, action: "approve" | "reject" | "retry" | "delete") => {
    if (!editTask) return;
    try {
      const draftText = oppDrafts[rec.id];
      await apiRequest(`/api/saas/tasks/${editTask.id}/records/${rec.id}/action`, {
        method: "POST",
        body: JSON.stringify({ action, content: draftText !== undefined ? draftText : undefined }),
      });
      notify(
        action === "approve" ? "已批准并真实发送到 Telegram 群" : action === "reject" ? "已拒绝该建议" : action === "retry" ? "已重新发送" : "已删除记录",
        "ok",
      );
      void loadRuntimeData();
    } catch (err) {
      notify(err instanceof Error ? err.message : "操作失败", "danger");
    }
  };

  const handleResetRuntime = () => {
    if (!editTask) return;
    askConfirm({
      title: "确认重置任务运行进度",
      message: `确定要清空任务「${editTask.name}」的全部执行记录并重置进度吗？`,
      detail: "任务配置参数、目标群与名单将完整保留，仅清空运行记录以便从头重新执行。",
      confirmLabel: "确认重置",
      tone: "warn",
      onConfirm: async () => {
        await apiRequest(`/api/saas/tasks/${editTask.id}/reset-runtime`, { method: "POST" });
        notify("任务运行进度已重置", "ok");
        void loadRuntimeData();
      },
    });
  };

  const handleClearRecords = (retentionLimit?: number) => {
    if (!editTask) return;
    askConfirm({
      title: retentionLimit ? `按上限保留最新 ${retentionLimit} 条` : "确认清空全部记录",
      message: retentionLimit ? `将仅保留最近 ${retentionLimit} 条互动机会，其余删除？` : "确定要清空本任务的全部历史记录吗？",
      confirmLabel: "确认清理",
      onConfirm: async () => {
        await apiRequest(`/api/saas/tasks/${editTask.id}/records/clear`, {
          method: "POST",
          body: JSON.stringify({ retention_limit: retentionLimit ?? null }),
        });
        notify("记录已清理", "ok");
        void loadRuntimeData();
      },
    });
  };

  // Shared sub-renders
  const renderAccountGroupsSelector = () => {
    const selectedIds: string[] = Array.isArray(cfg.account_group_ids) ? cfg.account_group_ids : [];
    const totalSelectedAccs = accountGroups
      .filter((g) => selectedIds.includes(g.id))
      .reduce((acc, g) => acc + g.account_count, 0);
    return (
      <div>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
          <label className="field-label" style={{ marginBottom: 0 }}>执行账号分组（支持多选）</label>
          <span className="mono" style={{ fontSize: 11.5, color: "var(--brand)" }}>
            已选 {selectedIds.length} 组 · 合计 {totalSelectedAccs} 个账号
          </span>
        </div>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {accountGroups.map((g) => {
            const on = selectedIds.includes(g.id);
            return (
              <button
                key={g.id}
                type="button"
                className={`btn btn-sm ${on ? "btn-primary" : ""}`}
                onClick={() => toggleAccountGroupId(g.id)}
              >
                {on ? "✓ " : ""}
                {g.name} ({g.account_count})
              </button>
            );
          })}
          {!accountGroups.length && <span style={{ fontSize: 12, color: "var(--ink-3)" }}>暂无分组，将使用默认分组</span>}
        </div>
      </div>
    );
  };

  const renderKnowledgeSelector = (
    srcVal: string,
    idVal: string,
    customVal: string,
    onSrc: (v: string) => void,
    onId: (v: string) => void,
    onCustom: (v: string) => void,
  ) => (
    <div style={{ display: "grid", gap: 8, padding: 10, borderRadius: 9, background: "var(--surface-2)" }}>
      <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr", gap: 8 }}>
        <div>
          <label className="field-label">知识库来源</label>
          <select className="select" value={srcVal || "default"} onChange={(e) => onSrc(e.target.value)}>
            <option value="default">使用租户默认知识库</option>
            <option value="select">选择已有知识库</option>
            <option value="custom">本任务专用知识库</option>
          </select>
        </div>
        {srcVal === "select" && (
          <div>
            <label className="field-label">选择知识库</label>
            <select className="select" value={idVal || ""} onChange={(e) => onId(e.target.value)}>
              <option value="">请选择知识库</option>
              {knowledgeBases.map((kb) => (
                <option key={kb.id} value={kb.id}>{kb.name}（{kb.items_count} 条）</option>
              ))}
            </select>
          </div>
        )}
      </div>
      {srcVal === "custom" && (
        <div>
          <label className="field-label">任务专用知识库内容</label>
          <textarea
            className="textarea"
            value={customVal || ""}
            onChange={(e) => onCustom(e.target.value)}
            placeholder="填写本任务专属的产品说明、价格表、FAQ 或回复规则..."
          />
        </div>
      )}
    </div>
  );

  const renderAssetGroupsTargetTab = () => {
    const targets: string[] = Array.isArray(cfg.targets) ? cfg.targets : [];
    const targetSet = new Set(targets);
    const selectedGIds: string[] = Array.isArray(cfg.account_group_ids) ? cfg.account_group_ids : [];
    const hasSelectedGroup = selectedGIds.length > 0;
    const items = hasSelectedGroup ? assetPreview?.items || [] : [];

    const normKey = (raw: string) =>
      raw
        .trim()
        .toLowerCase()
        .replace(/^https?:\/\/(t\.me|telegram\.me)\//, "")
        .replace(/^@/, "")
        .replace(/\/+$/, "");

    const heldKeyMap = new Map<string, (typeof items)[number]>();
    items.forEach((it) => heldKeyMap.set(normKey(it.link), it));

    // Only compute orphan alignment against unfiltered preview (when no local filter is hiding held groups)
    const localFiltered = Boolean(assetSearch.trim() || assetPermFilter !== "all" || assetMinMembers.trim() || assetSelectedTags.length > 0);
    const orphanTargets =
      !localFiltered && assetPreview && assetPreview.total_unique_groups > 0
        ? targets.filter((t) => !heldKeyMap.has(normKey(t)))
        : [];

    const visibleItems = assetOnlyPicked ? items.filter((it) => targetSet.has(it.link)) : items;
    const pageSize = 30;
    const totalPages = Math.max(1, Math.ceil(visibleItems.length / pageSize));
    const safePage = Math.min(assetPage, totalPages - 1);
    const pageSlice = visibleItems.slice(safePage * pageSize, (safePage + 1) * pageSize);

    const alignToHeldAssets = (onlySendable: boolean) => {
      if (!assetPreview) return;
      const validSet = new Set(
        assetPreview.items
          .filter((it) => (!onlySendable ? true : it.sendable))
          .map((it) => normKey(it.link)),
      );
      const next = targets.filter((t) => validSet.has(normKey(t)));
      const removed = targets.length - next.length;
      setField("targets", next);
      notify(
        removed > 0
          ? `已对齐所选账号群资产：移除 ${removed} 个${onlySendable ? "不可发或未持有" : "未持有"}群，保留 ${next.length} 个`
          : `当前已选 ${next.length} 个目标群均已与所选账号资产完全对齐`,
        "ok",
      );
    };

    const selectAllFiltered = (onlySendable: boolean) => {
      const picks = items.filter((it) => (!onlySendable ? true : it.sendable)).map((it) => it.link);
      if (!picks.length) {
        notify("当前筛选下没有可选的持有群资产", "warn");
        return;
      }
      addTargets(picks);
      notify(`已将筛选命中的 ${picks.length} 个${onlySendable ? "可发言" : "持有"}群纳入目标群池`, "ok");
    };

    const handleQuickTagSubmit = async () => {
      if (!targets.length) {
        notify("请先在下方勾选要打标签的目标群", "warn");
        return;
      }
      const extra = quickTagCustom
        .split(/[,，\n]/)
        .map((s) => s.trim())
        .filter(Boolean);
      const finalTags = Array.from(new Set([...quickTagPicked, ...(quickTagMode === "add" ? extra : [])]));
      if (!finalTags.length) {
        notify("请选择已有标签或输入新标签名称", "warn");
        return;
      }
      setQuickTagBusy(true);
      try {
        const payloadItems = targets.map((lnk) => {
          const matched = heldKeyMap.get(normKey(lnk));
          return {
            link: lnk,
            title: matched?.title || lnk,
            member_count: matched?.member_count || 0,
          };
        });
        const res = await apiRequest<{ updated: number; created: number; tags: string[] }>(
          "/api/saas/groups/bulk-tags-by-links",
          {
            method: "POST",
            body: JSON.stringify({ items: payloadItems, tags: finalTags, mode: quickTagMode }),
          },
        );
        notify(
          `${quickTagMode === "add" ? "已统一添加标签" : "已批量移除标签"}「${res.tags.join("、")}」：更新 ${res.updated} 个群`,
          "ok",
        );
        setQuickTagOpen(false);
        setQuickTagPicked([]);
        setQuickTagCustom("");
        await loadAssetGroupPreview();
      } catch (e) {
        notify(e instanceof Error ? e.message : "批量打标签失败", "danger");
      } finally {
        setQuickTagBusy(false);
      }
    };

    if (!hasSelectedGroup) {
      const firstTabName = kind === "group_engagement" ? "触发与节奏" : "基础与策略";
      return (
        <div
          className="card"
          style={{
            textAlign: "center",
            padding: "32px 20px",
            display: "grid",
            gap: 10,
            justifyItems: "center",
            borderColor: "var(--warn)",
            background: "var(--warn-tint)",
          }}
        >
          <span className="pill warn">请先选择执行账号分组</span>
          <strong style={{ fontSize: 14.5 }}>请先在「{firstTabName}」中选择执行账号分组</strong>
          <div style={{ fontSize: 12.5, color: "var(--ink-2)", maxWidth: 460, lineHeight: 1.6 }}>
            当前尚未选择任何执行账号分组，因此不展示目标群数据。请先返回「{firstTabName}」勾选至少 1 个账号分组，系统会自动加载这些分组内账号实际持有的已加入群资产{kind === "group_engagement" ? "及对应小号的人设状态" : ""}。
          </div>
          <button type="button" className="btn btn-sm btn-primary" onClick={() => setTab("basic")}>
            前往「{firstTabName}」选择账号分组
          </button>
        </div>
      );
    }

    const handleRunEngagementHealthCheck = async (accountIds: string[], singleAccId?: string) => {
      const ids = Array.from(new Set(accountIds.filter(Boolean)));
      if (!ids.length) {
        notify("请先为目标群选择互动小号", "warn");
        return;
      }
      if (singleAccId) setEngCheckingAccId(singleAccId);
      else setEngHealthBusy(true);
      try {
        const res = await apiRequest<{
          ok: boolean;
          checked: number;
          healthy: number;
          failed: number;
          summary: string;
          results: Array<{
            account_id: string;
            ok: boolean;
            live_connected: boolean;
            risk_code: string;
            message: string;
          }>;
        }>("/api/saas/tasks/preflight-engagement-accounts", {
          method: "POST",
          body: JSON.stringify({ account_ids: ids }),
        });
        setEngAccHealth((prev) => {
          const next = { ...prev };
          for (const r of res.results || []) {
            next[r.account_id] = {
              ok: r.ok,
              live_connected: r.live_connected,
              risk_code: r.risk_code || "",
              message: r.message || "",
            };
          }
          return next;
        });
        notify(res.summary, res.ok ? "ok" : "danger");
        void loadAssetGroupPreview();
        void loadEngagementHolders();
        onAccountsChanged?.();
      } catch (e) {
        notify(e instanceof Error ? e.message : "小号上线检测失败", "danger");
      } finally {
        if (singleAccId) setEngCheckingAccId(null);
        else setEngHealthBusy(false);
      }
    };

    if (kind === "group_engagement") {
      const gMap = (cfg.group_account_map && typeof cfg.group_account_map === "object"
        ? cfg.group_account_map
        : {}) as Record<string, string>;
      const pickedAssignedIds = Array.from(
        new Set(targets.map((lnk) => gMap[lnk]).filter(Boolean)),
      );
      const getHolderHealth = (h: {
        id: string;
        live_connected?: boolean;
        has_encrypted_session?: boolean;
        risk_code?: string;
        risk_reason?: string;
      }) => {
        const liveRes = engAccHealth[h.id];
        if (liveRes) return liveRes;
        if (h.has_encrypted_session === false) {
          return { ok: false, live_connected: false, risk_code: "NO_SESSION", message: "缺少会话文件，无法上线" };
        }
        if (h.risk_code) {
          return { ok: false, live_connected: false, risk_code: h.risk_code, message: h.risk_reason || `账号异常 (${h.risk_code})` };
        }
        if (h.live_connected) {
          return { ok: true, live_connected: true, risk_code: "", message: "在线正常" };
        }
        return null; // offline, not yet verified
      };

      const badAssignedCount = pickedAssignedIds.filter((aid) => {
        const st = engAccHealth[aid];
        if (st) return !st.ok;
        const foundHolder = items.flatMap((it) => it.holder_accounts).find((h) => h.id === aid);
        return Boolean(foundHolder && (foundHolder.risk_code || foundHolder.has_encrypted_session === false));
      }).length;
      const onlineAssignedCount = pickedAssignedIds.filter((aid) => {
        const st = engAccHealth[aid];
        if (st) return st.ok && st.live_connected;
        const foundHolder = items.flatMap((it) => it.holder_accounts).find((h) => h.id === aid);
        return Boolean(foundHolder?.live_connected);
      }).length;

      const segBtn = (active: boolean): React.CSSProperties => ({
        height: 28,
        padding: "0 12px",
        borderRadius: 6,
        border: "none",
        fontSize: 12,
        fontWeight: active ? 600 : 500,
        background: active ? "var(--surface-1)" : "transparent",
        color: active ? "var(--ink-1)" : "var(--ink-3)",
        boxShadow: active ? "0 1px 2px rgba(15,23,42,0.08)" : "none",
        cursor: "pointer",
      });

      return (
        <div style={{ display: "grid", gap: 10 }}>
          {/* Clean Top Bar: 2 Segmented Views + Quiet Meta */}
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <div
              style={{
                display: "inline-flex",
                gap: 2,
                padding: 3,
                borderRadius: 8,
                background: "var(--surface-2)",
                border: "1px solid var(--border)",
              }}
            >
              <button type="button" style={segBtn(engSubView === "selected")} onClick={() => setEngSubView("selected")}>
                已选目标群 ({targets.length})
              </button>
              <button type="button" style={segBtn(engSubView === "pick")} onClick={() => setEngSubView("pick")}>
                挑选持有群 ({assetPreview?.total_unique_groups ?? 0})
              </button>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, color: "var(--ink-3)" }}>
              <span>
                分组 <strong className="mono" style={{ color: "var(--ink-1)" }}>{assetPreview?.selected_account_count ?? 0}</strong> 号 · 可发{" "}
                <strong className="mono" style={{ color: "var(--ok)" }}>{assetPreview?.sendable_groups ?? 0}</strong> 群
              </span>
              <button
                type="button"
                className="btn btn-sm"
                style={{ height: 26, padding: "0 9px", fontSize: 11.5 }}
                disabled={assetLoading}
                onClick={() => void loadAssetGroupPreview()}
              >
                {assetLoading ? "刷新中..." : "刷新"}
              </button>
            </div>
          </div>

          {/* VIEW A: Clean Selected Target Groups + Account Assignment & Health Check */}
          {engSubView === "selected" && (
            <div style={{ display: "grid", gap: 9 }}>
              {/* Focused Action Strip */}
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 8,
                  flexWrap: "wrap",
                  padding: "8px 11px",
                  borderRadius: 8,
                  background: badAssignedCount > 0 ? "rgba(239,68,68,0.06)" : "var(--surface-2)",
                  border: badAssignedCount > 0 ? "1px solid rgba(239,68,68,0.28)" : "1px solid var(--border)",
                  fontSize: 12,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", color: "var(--ink-2)" }}>
                  <span>
                    已选 <strong className="mono">{targets.length}</strong> 群 · 使用{" "}
                    <strong className="mono">{pickedAssignedIds.length}</strong> 个小号
                  </span>
                  {onlineAssignedCount > 0 && (
                    <span className="mono" style={{ color: "var(--ok)", fontSize: 11.5, fontWeight: 600 }}>
                      ● {onlineAssignedCount} 在线正常
                    </span>
                  )}
                  {badAssignedCount > 0 && (
                    <span className="mono" style={{ color: "var(--danger)", fontSize: 11.5, fontWeight: 600 }}>
                      ⚠ {badAssignedCount} 个异常/无法上线（请更换小号）
                    </span>
                  )}
                </div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {pickedAssignedIds.length > 0 && (
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={engHealthBusy}
                      onClick={() => void handleRunEngagementHealthCheck(pickedAssignedIds)}
                    >
                      {engHealthBusy ? "正在上线校验..." : "检测小号在线/授权"}
                    </button>
                  )}
                  {targets.length > 0 && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        setQuickTagOpen((v) => !v);
                        setQuickTagMode("add");
                      }}
                    >
                      打标签
                    </button>
                  )}
                  {targets.length > 0 && (
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
                      style={{ color: "var(--danger)" }}
                      onClick={() => {
                        setField("targets", []);
                        setCfg((prev) => ({ ...prev, group_account_map: {}, account_ids: [] }));
                      }}
                    >
                      清空
                    </button>
                  )}
                </div>
              </div>

              {/* Inline Quick Tag Panel */}
              {quickTagOpen && targets.length > 0 && (
                <div
                  className="card"
                  style={{
                    padding: 10,
                    background: "var(--surface-2)",
                    border: "1px solid var(--brand)",
                    display: "grid",
                    gap: 8,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                    <strong style={{ fontSize: 12 }}>为已选 {targets.length} 群统一添加标签</strong>
                    <button type="button" className="btn btn-sm btn-ghost" onClick={() => setQuickTagOpen(false)}>收起</button>
                  </div>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    <input
                      className="input input-sm"
                      style={{ flex: 1, minWidth: 160 }}
                      value={quickTagCustom}
                      onChange={(e) => setQuickTagCustom(e.target.value)}
                      placeholder="输入标签名（多个用逗号分隔）"
                    />
                    <button type="button" className="btn btn-sm btn-primary" disabled={quickTagBusy} onClick={() => void handleQuickTagSubmit()}>
                      {quickTagBusy ? "保存中..." : "应用标签"}
                    </button>
                  </div>
                </div>
              )}

              {/* Selected Groups Cards */}
              {targets.length === 0 ? (
                <div
                  style={{
                    padding: "36px 18px",
                    borderRadius: 10,
                    border: "1px dashed var(--border)",
                    background: "var(--surface-1)",
                    textAlign: "center",
                    display: "grid",
                    gap: 8,
                    justifyItems: "center",
                  }}
                >
                  <strong style={{ fontSize: 13, color: "var(--ink-2)" }}>还没有选择互动目标群</strong>
                  <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
                    去「挑选持有群」勾选要参与互动的群组，系统会自动列出已加入该群的健康小号和人设。
                  </span>
                  <button type="button" className="btn btn-sm btn-primary" onClick={() => setEngSubView("pick")}>
                    去挑选持有群 →
                  </button>
                </div>
              ) : (
                <div style={{ display: "grid", gap: 8, maxHeight: 360, overflowY: "auto" }}>
                  {targets.map((lnk) => {
                    const g = heldKeyMap.get(normKey(lnk));
                    const holders = g?.holder_accounts || [];
                    const pickedAccId = gMap[lnk] || "";
                    const pickedHolder = holders.find((h) => h.id === pickedAccId) || null;
                    const health = pickedHolder ? getHolderHealth(pickedHolder) : null;
                    const isCheckingThis = Boolean(pickedHolder && engCheckingAccId === pickedHolder.id);
                    const healthyAlt = holders.find((h) => {
                      if (h.id === pickedAccId) return false;
                      const hh = getHolderHealth(h);
                      return (!hh || hh.ok) && h.has_encrypted_session !== false && !h.risk_code && h.can_send;
                    });

                    return (
                      <div
                        key={lnk}
                        style={{
                          padding: "10px 12px",
                          borderRadius: 9,
                          border: health && !health.ok ? "1px solid rgba(239,68,68,0.4)" : "1px solid var(--border)",
                          background: health && !health.ok ? "rgba(239,68,68,0.03)" : "var(--surface-1)",
                          display: "grid",
                          gap: 8,
                          fontSize: 12,
                        }}
                      >
                        {/* Row 1: Group Title + Sendability + Remove */}
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                          <div style={{ minWidth: 0, flex: 1 }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                              <strong style={{ fontSize: 13, color: "var(--ink-1)" }}>{g?.title || lnk}</strong>
                              {g && g.member_count > 0 && (
                                <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>
                                  {g.member_count.toLocaleString()} 人
                                </span>
                              )}
                              {g && (
                                <span className={`pill ${g.sendable ? "ok" : "danger"}`} style={{ height: 18, fontSize: 10 }}>
                                  {g.sendable ? "可发言" : "受限"}
                                </span>
                              )}
                            </div>
                            <div className="mono" style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 1 }}>{lnk}</div>
                          </div>
                          <button type="button" className="btn btn-sm btn-ghost" onClick={() => removeTarget(lnk)}>
                            移除
                          </button>
                        </div>

                        {/* Row 2: Account Selector + Live Health + Test/Swap/Persona Actions */}
                        {holders.length === 0 ? (
                          <div style={{ fontSize: 11.5, color: "var(--warn)" }}>
                            所选账号分组中暂无已加入该群的小号
                          </div>
                        ) : (
                          <div style={{ display: "grid", gap: 5 }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                              <span style={{ fontSize: 11.5, color: "var(--ink-3)", flexShrink: 0 }}>
                                互动小号 ({holders.length})：
                              </span>
                              <select
                                className="select select-sm"
                                style={{ flex: 1, minWidth: 210, height: 28, fontSize: 12 }}
                                value={pickedAccId}
                                onChange={(e) => setEngagementGroupAccount(lnk, e.target.value)}
                              >
                                <option value="">选择执行该群互动的小号...</option>
                                {holders.map((h) => {
                                  const hh = getHolderHealth(h);
                                  const stTag =
                                    hh && !hh.ok
                                      ? "⚠ 异常"
                                      : hh && hh.live_connected
                                        ? "● 在线"
                                        : "离线";
                                  return (
                                    <option key={h.id} value={h.id}>
                                      {stTag} · {h.display_name} ({h.handle}) · {h.has_persona ? `人设：${h.persona_name || "已配"}` : "未配人设"}
                                    </option>
                                  );
                                })}
                              </select>

                              {pickedHolder && (
                                <>
                                  {health && !health.ok ? (
                                    <span className="pill danger" style={{ height: 22, fontSize: 11 }} title={health.message}>
                                      ⚠ 不可用
                                    </span>
                                  ) : health && health.live_connected ? (
                                    <span className="pill ok" style={{ height: 22, fontSize: 11 }}>
                                      ● 在线正常
                                    </span>
                                  ) : (
                                    <span className="pill" style={{ height: 22, fontSize: 11 }}>
                                      待检测
                                    </span>
                                  )}

                                  <button
                                    type="button"
                                    className="btn btn-sm"
                                    disabled={isCheckingThis || engHealthBusy}
                                    style={{ height: 26, padding: "0 8px", fontSize: 11 }}
                                    onClick={() => void handleRunEngagementHealthCheck([pickedHolder.id], pickedHolder.id)}
                                  >
                                    {isCheckingThis ? "检测中..." : "测试上线"}
                                  </button>

                                  {health && !health.ok && healthyAlt && (
                                    <button
                                      type="button"
                                      className="btn btn-sm btn-primary"
                                      style={{ height: 26, padding: "0 8px", fontSize: 11 }}
                                      onClick={() => {
                                        setEngagementGroupAccount(lnk, healthyAlt.id);
                                        notify(`已将该群小号切换为 ${healthyAlt.display_name}（${healthyAlt.persona_name || "未配人设"}）`, "ok");
                                      }}
                                    >
                                      换健康号
                                    </button>
                                  )}

                                  <button
                                    type="button"
                                    className="btn btn-sm btn-ghost"
                                    style={{ height: 26, padding: "0 7px", fontSize: 11, color: "var(--brand)" }}
                                    onClick={() => {
                                      setEngFocusPersonaAccId(pickedHolder.id);
                                      setTab("persona");
                                    }}
                                  >
                                    调人设
                                  </button>
                                </>
                              )}
                            </div>

                            {pickedHolder && health && !health.ok && (
                              <div style={{ fontSize: 11.5, color: "var(--danger)", paddingLeft: 2 }}>
                                异常原因：{health.message}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* VIEW B: Calm, Uncluttered Held-Groups Picker (tags collapsed by default!) */}
          {engSubView === "pick" && (
            <div style={{ display: "grid", gap: 8 }}>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                <input
                  className="input input-sm"
                  style={{ flex: 1, minWidth: 180 }}
                  value={assetSearch}
                  onChange={(e) => setAssetSearch(e.target.value)}
                  placeholder="搜索所选分组持有的群名或链接..."
                />
                <select
                  className="select select-sm"
                  style={{ width: 116 }}
                  value={assetPermFilter}
                  onChange={(e) => setAssetPermFilter(e.target.value as "all" | "sendable" | "restricted")}
                >
                  <option value="all">全部持有群</option>
                  <option value="sendable">仅可发言</option>
                  <option value="restricted">仅受限群</option>
                </select>
                {(assetPreview?.available_tags?.length ?? 0) > 0 && (
                  <button
                    type="button"
                    className={`btn btn-sm ${assetSelectedTags.length > 0 ? "btn-primary" : ""}`}
                    style={{ height: 30, fontSize: 11.5 }}
                    onClick={() => setEngTagsExpanded((v) => !v)}
                  >
                    标签筛选{assetSelectedTags.length > 0 ? ` (${assetSelectedTags.length})` : ""} {engTagsExpanded ? "▴" : "▾"}
                  </button>
                )}
              </div>

              {engTagsExpanded && (assetPreview?.available_tags?.length ?? 0) > 0 && (
                <div
                  style={{
                    display: "flex",
                    gap: 5,
                    flexWrap: "wrap",
                    padding: "8px 10px",
                    borderRadius: 8,
                    background: "var(--surface-2)",
                    border: "1px solid var(--border)",
                  }}
                >
                  {assetPreview!.available_tags.slice(0, 24).map((t) => {
                    const active = assetSelectedTags.includes(t.name);
                    return (
                      <button
                        key={t.name}
                        type="button"
                        onClick={() =>
                          setAssetSelectedTags((prev) =>
                            prev.includes(t.name) ? prev.filter((x) => x !== t.name) : [...prev, t.name],
                          )
                        }
                        style={{
                          padding: "2px 8px",
                          borderRadius: 999,
                          fontSize: 11,
                          border: active ? "1px solid var(--brand)" : "1px solid var(--border)",
                          background: active ? "var(--brand)" : "var(--surface-1)",
                          color: active ? "#fff" : "var(--ink-2)",
                          cursor: "pointer",
                        }}
                      >
                        {t.name} ({t.count})
                      </button>
                    );
                  })}
                  {assetSelectedTags.length > 0 && (
                    <button type="button" className="btn btn-sm btn-ghost" style={{ height: 22, fontSize: 11 }} onClick={() => setAssetSelectedTags([])}>
                      清空标签
                    </button>
                  )}
                </div>
              )}

              <div style={{ maxHeight: 330, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 9 }}>
                {assetLoading && items.length === 0 ? (
                  <div style={{ padding: 28, textAlign: "center", color: "var(--ink-3)", fontSize: 12.5 }}>
                    正在加载所选账号分组持有的群资产...
                  </div>
                ) : pageSlice.length === 0 ? (
                  <div style={{ padding: 28, textAlign: "center", color: "var(--ink-3)", fontSize: 12.5 }}>
                    当前筛选条件下没有匹配的持有群
                  </div>
                ) : (
                  pageSlice.map((g) => {
                    const picked = targetSet.has(g.link);
                    const topHolder = g.holder_accounts[0] || null;
                    return (
                      <label
                        key={g.link}
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          gap: 8,
                          padding: "8px 10px",
                          borderBottom: "1px solid var(--border)",
                          cursor: "pointer",
                          background: picked ? "var(--brand-tint)" : undefined,
                          fontSize: 12,
                        }}
                      >
                        <div style={{ display: "flex", alignItems: "flex-start", gap: 8, minWidth: 0, flex: 1 }}>
                          <input
                            className="chk"
                            type="checkbox"
                            style={{ marginTop: 2 }}
                            checked={picked}
                            onChange={() => {
                              if (picked) {
                                removeTarget(g.link);
                              } else {
                                addTargets([g.link]);
                                if (!gMap[g.link] && topHolder) {
                                  setEngagementGroupAccount(g.link, topHolder.id);
                                }
                              }
                            }}
                          />
                          <div style={{ minWidth: 0, flex: 1 }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                              <strong style={{ fontSize: 12.5 }}>{g.title}</strong>
                              {g.member_count > 0 && (
                                <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>
                                  {g.member_count.toLocaleString()} 人
                                </span>
                              )}
                              {(g.tags || []).slice(0, 2).map((t) => (
                                <span key={t} className="pill" style={{ height: 18, fontSize: 10 }}>{t}</span>
                              ))}
                            </div>
                            <div className="mono" style={{ fontSize: 11, color: "var(--ink-3)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                              {g.link}
                            </div>
                          </div>
                        </div>
                        <div style={{ display: "flex", gap: 5, alignItems: "center", flexShrink: 0 }}>
                          <span className="pill brand mono" style={{ height: 20, fontSize: 10.5 }}>
                            {g.holder_count} 号在群
                          </span>
                          <span className={`pill ${g.sendable ? "ok" : "danger"}`} style={{ height: 20, fontSize: 10.5 }}>
                            {g.sendable ? "可发言" : "受限"}
                          </span>
                        </div>
                      </label>
                    );
                  })
                )}
              </div>

              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 12, color: "var(--ink-3)" }}>
                <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  <button type="button" className="btn btn-sm" disabled={safePage <= 0} onClick={() => setAssetPage((p) => Math.max(0, p - 1))}>上一页</button>
                  <span className="mono">{safePage + 1} / {totalPages}</span>
                  <button type="button" className="btn btn-sm" disabled={safePage + 1 >= totalPages} onClick={() => setAssetPage((p) => Math.min(totalPages - 1, p + 1))}>下一页</button>
                </div>
                <button type="button" className="btn btn-sm btn-primary" onClick={() => setEngSubView("selected")}>
                  去配置已选目标群 ({targets.length}) →
                </button>
              </div>
            </div>
          )}
        </div>
      );
    }

    return (
      <div style={{ display: "grid", gap: 10 }}>
        {/* Summary Strip */}
        <div
          className="card"
          style={{
            padding: "9px 12px",
            background: "var(--surface-2)",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 8,
            flexWrap: "wrap",
            fontSize: 12,
          }}
        >
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
            <span>
              所选账号 <strong className="mono">{assetPreview?.selected_account_count ?? 0}</strong> 个
              <span style={{ color: "var(--ink-3)" }}>
                （{assetPreview?.accounts_with_assets_count ?? 0} 号已同步群资产）
              </span>
            </span>
            <span className="pill brand mono" style={{ height: 20 }}>
              持有群 {assetPreview?.total_unique_groups ?? 0}
            </span>
            <span className="pill ok mono" style={{ height: 20 }}>
              可发言 {assetPreview?.sendable_groups ?? 0}
            </span>
            {(assetPreview?.restricted_groups ?? 0) > 0 && (
              <span className="pill danger mono" style={{ height: 20 }}>
                受限 {assetPreview?.restricted_groups ?? 0}
              </span>
            )}
            <span className="pill mono" style={{ height: 20 }}>
              已入选目标 {targets.length}
            </span>
          </div>
          <button type="button" className="btn btn-sm" disabled={assetLoading} onClick={() => void loadAssetGroupPreview()}>
            {assetLoading ? "同步中..." : "刷新持有群"}
          </button>
        </div>

        {/* Dynamic follow notice */}
        {Boolean(cfg.follow_entire_list) && (
          <div style={{ padding: "8px 10px", borderRadius: 8, background: "var(--brand-tint)", color: "var(--brand)", fontSize: 12 }}>
            已开启「每轮跟随整份动态群名单」：即使下方目标群池留空，任务运行时也会自动覆盖所选账号分组的全部最新可发群资产；若下方手动勾选，则仅在所选范围内执行。
          </div>
        )}

        {/* Orphan Alignment Warning Banner */}
        {orphanTargets.length > 0 && (
          <div
            style={{
              padding: "8px 11px",
              borderRadius: 9,
              background: "var(--warn-tint)",
              border: "1px solid var(--warn)",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: 8,
              flexWrap: "wrap",
              fontSize: 12,
            }}
          >
            <span style={{ color: "var(--warn)", fontWeight: 600 }}>
              检测到 {orphanTargets.length} 个已选目标群不在当前所选账号分组的持有资产内（可能切换了分组或账号已退群）
            </span>
            <button type="button" className="btn btn-sm btn-primary" onClick={() => alignToHeldAssets(false)}>
              一键对齐所选账号资产
            </button>
          </div>
        )}

        {/* Filters & Tag Cloud */}
        <div style={{ display: "grid", gap: 8 }}>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
            <input
              className="input input-sm"
              style={{ flex: 1, minWidth: 165 }}
              value={assetSearch}
              onChange={(e) => setAssetSearch(e.target.value)}
              placeholder="搜索所选账号持有的群名或链接..."
            />
            <select
              className="select select-sm"
              style={{ width: 112 }}
              value={assetPermFilter}
              onChange={(e) => setAssetPermFilter(e.target.value as "all" | "sendable" | "restricted")}
            >
              <option value="all">全部持有群</option>
              <option value="sendable">仅可发言</option>
              <option value="restricted">仅受限/禁言</option>
            </select>
            <input
              className="input input-sm mono"
              style={{ width: 98 }}
              value={assetMinMembers}
              onChange={(e) => setAssetMinMembers(e.target.value.replace(/\D/g, ""))}
              placeholder="最低人数"
            />
            <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12, cursor: "pointer" }}>
              <input className="chk" type="checkbox" checked={assetOnlyPicked} onChange={(e) => setAssetOnlyPicked(e.target.checked)} />
              <span>仅看已入选 ({targets.length})</span>
            </label>
          </div>

          {(assetPreview?.available_tags?.length ?? 0) > 0 && (
            <div style={{ display: "flex", gap: 5, flexWrap: "wrap", alignItems: "center" }}>
              <span style={{ fontSize: 11.5, color: "var(--ink-3)" }}>群标签筛选：</span>
              {assetPreview!.available_tags.slice(0, 18).map((tg) => {
                const on = assetSelectedTags.includes(tg.name);
                return (
                  <button
                    key={tg.name}
                    type="button"
                    onClick={() =>
                      setAssetSelectedTags((prev) =>
                        prev.includes(tg.name) ? prev.filter((x) => x !== tg.name) : [...prev, tg.name],
                      )
                    }
                    style={{
                      padding: "2px 8px",
                      borderRadius: 999,
                      fontSize: 11.5,
                      border: on ? "1px solid var(--brand)" : "1px solid var(--border)",
                      background: on ? "var(--brand-tint)" : "var(--surface-2)",
                      color: on ? "var(--brand)" : "var(--ink-2)",
                      fontWeight: on ? 600 : 400,
                    }}
                  >
                    {tg.name} ({tg.count})
                  </button>
                );
              })}
              {assetSelectedTags.length > 0 && (
                <button type="button" className="btn btn-sm btn-ghost" style={{ height: 22 }} onClick={() => setAssetSelectedTags([])}>
                  清标签
                </button>
              )}
            </div>
          )}

          {/* Alignment & Batch Select Action Bar */}
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center", justifyContent: "space-between" }}>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button type="button" className="btn btn-sm btn-primary" onClick={() => selectAllFiltered(true)}>
                全选筛选可发群 ({items.filter((i) => i.sendable).length})
              </button>
              <button type="button" className="btn btn-sm" onClick={() => selectAllFiltered(false)}>
                全选筛选全部 ({items.length})
              </button>
              <button type="button" className="btn btn-sm" onClick={() => alignToHeldAssets(true)}>
                对齐并仅留可发群
              </button>
              {kind === "group_engagement" && targets.length > 0 && (
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  onClick={() => {
                    setCfg((prev) => {
                      const prevMap = (prev.group_account_map && typeof prev.group_account_map === "object"
                        ? { ...prev.group_account_map }
                        : {}) as Record<string, string>;
                      let assigned = 0;
                      for (const lnk of targets) {
                        if (prevMap[lnk]) continue;
                        const matched = heldKeyMap.get(normKey(lnk));
                        if (matched && matched.holder_accounts.length > 0) {
                          prevMap[lnk] = matched.holder_accounts[0].id;
                          assigned += 1;
                        }
                      }
                      const uniqueIds = Array.from(new Set(Object.values(prevMap).filter(Boolean)));
                      notify(
                        assigned > 0
                          ? `已为 ${assigned} 个目标群自动分配最优互动小号（优先已配人设与在线号）`
                          : "所有已选群均已选定互动小号",
                        "ok",
                      );
                      return { ...prev, group_account_map: prevMap, account_ids: uniqueIds };
                    });
                  }}
                >
                  智能分配小号
                </button>
              )}
              {targets.length > 0 && (
                <button
                  type="button"
                  className={`btn btn-sm ${quickTagOpen ? "btn-primary" : ""}`}
                  style={!quickTagOpen ? { borderColor: "var(--brand)", color: "var(--brand)" } : undefined}
                  onClick={() => {
                    setQuickTagOpen((v) => !v);
                    setQuickTagMode("add");
                  }}
                >
                  为已选群打标签 ({targets.length})
                </button>
              )}
            </div>
            {targets.length > 0 && (
              <button type="button" className="btn btn-sm btn-danger" onClick={() => setField("targets", [])}>
                清空已选 ({targets.length})
              </button>
            )}
          </div>

          {/* Inline Quick Batch Tag Panel for Selected Held Groups */}
          {quickTagOpen && targets.length > 0 && (
            <div
              className="card"
              style={{
                padding: 11,
                background: "var(--surface-2)",
                border: "1px solid var(--brand)",
                display: "grid",
                gap: 9,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <strong style={{ fontSize: 12.5 }}>
                  为当前已选的 {targets.length} 个目标群统一{quickTagMode === "add" ? "添加" : "移除"}群标签
                </strong>
                <div style={{ display: "flex", gap: 5, alignItems: "center" }}>
                  <div className="seg-ctrl" style={{ padding: 2 }}>
                    <button
                      type="button"
                      className={quickTagMode === "add" ? "active" : ""}
                      style={{ height: 24, fontSize: 11.5 }}
                      onClick={() => setQuickTagMode("add")}
                    >
                      添加标签
                    </button>
                    <button
                      type="button"
                      className={quickTagMode === "remove" ? "active" : ""}
                      style={{ height: 24, fontSize: 11.5 }}
                      onClick={() => setQuickTagMode("remove")}
                    >
                      移除标签
                    </button>
                  </div>
                  <button type="button" className="btn btn-sm btn-ghost" onClick={() => setQuickTagOpen(false)}>
                    收起
                  </button>
                </div>
              </div>

              {quickTagCatalog.length > 0 && (
                <div style={{ display: "flex", flexWrap: "wrap", gap: 5, maxHeight: 112, overflowY: "auto" }}>
                  {quickTagCatalog.map((t) => {
                    const on = quickTagPicked.includes(t.name);
                    return (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() =>
                          setQuickTagPicked((prev) =>
                            prev.includes(t.name) ? prev.filter((x) => x !== t.name) : [...prev, t.name],
                          )
                        }
                        style={{
                          padding: "3px 9px",
                          borderRadius: 999,
                          fontSize: 11.5,
                          border: on ? "1px solid var(--brand)" : "1px solid var(--border)",
                          background: on ? "var(--brand)" : "var(--surface-1)",
                          color: on ? "#fff" : "var(--ink)",
                        }}
                      >
                        {t.name}
                      </button>
                    );
                  })}
                </div>
              )}

              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                {quickTagMode === "add" && (
                  <input
                    className="input input-sm"
                    style={{ flex: 1, minWidth: 180 }}
                    value={quickTagCustom}
                    onChange={(e) => setQuickTagCustom(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        void handleQuickTagSubmit();
                      }
                    }}
                    placeholder="或直接输入新标签（多个用逗号分隔，自动入标签库）"
                  />
                )}
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  disabled={quickTagBusy}
                  onClick={() => void handleQuickTagSubmit()}
                >
                  {quickTagBusy
                    ? "保存中..."
                    : quickTagMode === "add"
                      ? `应用到已选 ${targets.length} 个群`
                      : `从已选 ${targets.length} 个群移除`}
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Held Group Assets Table / List */}
        <div style={{ maxHeight: 300, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 9 }}>
          {assetLoading && items.length === 0 ? (
            <div style={{ padding: 26, textAlign: "center", color: "var(--ink-3)", fontSize: 12.5 }}>
              正在聚合所选账号分组持有的群资产...
            </div>
          ) : pageSlice.length === 0 ? (
            <div style={{ padding: 26, textAlign: "center", color: "var(--ink-3)", fontSize: 12.5 }}>
              {(assetPreview?.total_unique_groups ?? 0) === 0
                ? "当前所选账号分组尚未同步到已加入群资产，请先在「账号库」对账号执行「批量同步群资产」"
                : "当前筛选条件下没有匹配的持有群"}
            </div>
          ) : (
            pageSlice.map((g) => {
              const picked = targetSet.has(g.link);
              const holdersTip = g.holder_accounts
                .map((h) => `${h.display_name || h.handle}${h.persona_name ? ` [${h.persona_name}]` : ""} (${h.can_send ? "可发" : "受限"})`)
                .join("\n");
              const polTip = (g.manual_policies || [])
                .map((p) => `${p.rule_key} (${p.action})${p.note ? `: ${p.note}` : ""}`)
                .join("\n");
              const isEngage = kind === "group_engagement";
              const gMap = (cfg.group_account_map && typeof cfg.group_account_map === "object"
                ? cfg.group_account_map
                : {}) as Record<string, string>;
              const pickedAccId = gMap[g.link] || "";
              const pickedHolder = g.holder_accounts.find((h) => h.id === pickedAccId) || null;
              return (
                <div
                  key={g.link}
                  style={{
                    borderBottom: "1px solid var(--border)",
                    background: picked ? "var(--brand-tint)" : undefined,
                  }}
                >
                  <label
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 8,
                      padding: "8px 10px",
                      cursor: "pointer",
                      fontSize: 12,
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "flex-start", gap: 8, minWidth: 0, flex: 1 }}>
                      <input
                        className="chk"
                        type="checkbox"
                        style={{ marginTop: 2 }}
                        checked={picked}
                        onChange={() => {
                          if (picked) {
                            removeTarget(g.link);
                          } else {
                            addTargets([g.link]);
                            // Auto-pick best joined holder when checking a group in group_engagement
                            if (isEngage && !pickedAccId && g.holder_accounts.length > 0) {
                              setEngagementGroupAccount(g.link, g.holder_accounts[0].id);
                            }
                          }
                        }}
                      />
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
                          <strong style={{ fontSize: 12.5 }}>{g.title}</strong>
                          {g.member_count > 0 && (
                            <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>
                              {g.member_count.toLocaleString()} 人
                            </span>
                          )}
                          {(g.tags || []).slice(0, 3).map((t) => (
                            <span key={t} className="pill" style={{ height: 18, fontSize: 10 }}>
                              {t}
                            </span>
                          ))}
                        </div>
                        <div className="mono" style={{ fontSize: 11, color: "var(--ink-3)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                          {g.link}
                          {g.send_exclusion_reason ? ` · ${g.send_exclusion_reason}` : ""}
                        </div>
                      </div>
                    </div>
                    <div style={{ display: "flex", gap: 5, alignItems: "center", flexShrink: 0, flexWrap: "wrap", justifyContent: "flex-end" }}>
                      <span className="pill brand mono" style={{ height: 20 }} title={holdersTip || "持有账号"}>
                        持有 {g.available_holder_count}/{g.holder_count} 号
                      </span>
                      <span
                        className={`pill ${g.sendable ? "ok" : "danger"}`}
                        style={{ height: 20 }}
                        title={g.send_exclusion_reason || g.permission}
                      >
                        {g.sendable ? "可发言" : "受限"}
                      </span>
                      {g.active_policy_count > 0 && (
                        <span className="pill warn" style={{ height: 20 }} title={polTip}>
                          限制 {g.active_policy_count}
                        </span>
                      )}
                    </div>
                  </label>

                  {/* Group Engagement: per-group joined-account selector + bound persona badge + 1-click edit */}
                  {isEngage && picked && g.holder_accounts.length > 0 && (
                    <div
                      onClick={(e) => e.stopPropagation()}
                      style={{
                        padding: "0 10px 8px 34px",
                        display: "flex",
                        alignItems: "center",
                        gap: 7,
                        flexWrap: "wrap",
                        fontSize: 12,
                      }}
                    >
                      <span style={{ fontSize: 11.5, color: "var(--ink-3)", flexShrink: 0 }}>
                        互动小号（{g.holder_accounts.length} 可选）：
                      </span>
                      <select
                        className="select select-sm"
                        style={{ flex: 1, minWidth: 200, maxWidth: 360, height: 26, fontSize: 11.5 }}
                        value={pickedAccId}
                        onChange={(e) => setEngagementGroupAccount(g.link, e.target.value)}
                      >
                        <option value="">自动选用该群内最优小号</option>
                        {g.holder_accounts.map((h) => (
                          <option key={h.id} value={h.id}>
                            {h.display_name} ({h.handle}) · {h.has_persona ? `人设：${h.persona_name || "已配置"}` : "未配人设"}
                            {h.live_connected ? " · 在线" : ""}
                          </option>
                        ))}
                      </select>
                      {pickedHolder && (
                        <>
                          <span
                            className={`pill ${pickedHolder.has_persona ? "brand" : "warn"}`}
                            style={{ height: 21, fontSize: 11 }}
                            title={pickedHolder.persona_summary || "尚未配置专属人设，点击右侧调整"}
                          >
                            {pickedHolder.has_persona ? `人设：${pickedHolder.persona_name || "已配置"}` : "未配人设"}
                          </span>
                          <button
                            type="button"
                            className="btn btn-sm"
                            style={{ height: 23, padding: "0 8px", fontSize: 11 }}
                            onClick={() => {
                              setEngFocusPersonaAccId(pickedHolder.id);
                              setTab("persona");
                            }}
                          >
                            调整人设
                          </button>
                        </>
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>

        {/* Pagination */}
        {visibleItems.length > pageSize && (
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 12, color: "var(--ink-3)" }}>
            <span>当前展示 {visibleItems.length} 个持有群 · 第 {safePage + 1}/{totalPages} 页</span>
            <div style={{ display: "flex", gap: 6 }}>
              <button type="button" className="btn btn-sm" disabled={safePage <= 0} onClick={() => setAssetPage((p) => Math.max(0, p - 1))}>
                上一页
              </button>
              <button type="button" className="btn btn-sm" disabled={safePage + 1 >= totalPages} onClick={() => setAssetPage((p) => Math.min(totalPages - 1, p + 1))}>
                下一页
              </button>
            </div>
          </div>
        )}
      </div>
    );
  };

  const POLICY_SHORT_LABELS: Record<string, string> = {
    "group.read_only": "全员禁言/只读",
    "group.paid": "付费发言",
    "content.photo": "禁止图片",
    "content.media": "媒体受限",
    "content.video": "禁止视频",
    "content.document": "禁止文件",
    "content.gif": "禁止动图",
    "content.sticker": "禁止贴纸",
    "content.voice": "禁止语音",
    "content.audio": "禁止音频",
    "content.poll": "禁止投票",
    "content.inline": "禁止内联",
    "content.text": "禁止文字",
    "content.forward": "禁止转发",
    "content.external_link": "禁止外链",
    "content.link_preview": "禁止预览",
    "content.advertisement": "禁止广告",
    "content.text_length": "字数限制",
    "frequency.rate": "频率限制",
    "account.new_member": "新成员限制",
    other: "其他限制",
  };

  const handleAddAllFilteredLibGroups = async () => {
    setLibGroupBatchBusy(true);
    try {
      const qs = buildLibGroupQuery({ links_only: "true" });
      const res = await apiRequest<{ total: number; links: string[] }>(`/api/saas/groups?${qs.toString()}`);
      const links = res.links || [];
      if (!links.length) {
        notify("当前筛选条件无符合的群", "warn");
        return;
      }
      const existingSet = new Set((Array.isArray(cfg.targets) ? cfg.targets : []).map((x: string) => x.toLowerCase()));
      const newlyAdded = links.filter((l) => !existingSet.has(l.toLowerCase())).length;
      addTargets(links);
      notify(`已将筛选命中的 ${links.length} 个群加入目标列表（本次新增 ${newlyAdded} 个）`, "ok");
    } catch (e) {
      notify(e instanceof Error ? e.message : "批量加入失败", "danger");
    } finally {
      setLibGroupBatchBusy(false);
    }
  };

  const renderTargetsManager = () => {
    const targets: string[] = Array.isArray(cfg.targets) ? cfg.targets : [];
    const targetSet = new Set(targets);
    const groupStatsMap = new Map((detail?.group_results || []).map((g) => [g.target_ref, g]));
    const perGroupGoal = Number(cfg.target_accounts_per_group || 1);
    const parsedPaste = parseLines(pasteGroupsText);
    const parsedPasteNew = parsedPaste.filter((l) => !targetSet.has(l)).length;
    const filteredTargets = targetSearch.trim()
      ? targets.filter((t) => t.toLowerCase().includes(targetSearch.trim().toLowerCase()))
      : targets;
    const tgtPageSize = 50;
    const tgtTotalPages = Math.max(1, Math.ceil(filteredTargets.length / tgtPageSize));
    const safeTgtPage = Math.min(targetPage, tgtTotalPages - 1);
    const visibleTargets = filteredTargets.slice(safeTgtPage * tgtPageSize, (safeTgtPage + 1) * tgtPageSize);

    const libTotalPages = Math.max(1, Math.ceil(libGroupsTotal / 30));
    const hasLibFilter = Boolean(
      libGroupSearch.trim() ||
        libGroupPerm !== "all" ||
        libGroupPolicyMode !== "all" ||
        libGroupTags.length ||
        libGroupUntagged ||
        (Number(libGroupMinMembers || 0) || 0) > 0,
    );

    const segBtnStyle = (active: boolean): React.CSSProperties => ({
      flex: isMobile ? 1 : undefined,
      height: 30,
      padding: isMobile ? "0 8px" : "0 13px",
      borderRadius: 7,
      fontSize: 12,
      fontWeight: active ? 600 : 500,
      background: active ? "var(--surface-1)" : "transparent",
      color: active ? "var(--brand)" : "var(--ink-2)",
      boxShadow: active ? "0 1px 2px rgba(15,23,42,0.08)" : "none",
      whiteSpace: "nowrap",
    });

    return (
      <div style={{ display: "grid", gap: 10 }}>
        {/* Clean 3-Mode Segmented Switch (Zero nested modals, native feel on PC & Mobile!) */}
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <div
            style={{
              display: "inline-flex",
              width: isMobile ? "100%" : "auto",
              padding: 3,
              borderRadius: 9,
              background: "var(--surface-2)",
              border: "1px solid var(--border)",
              gap: 3,
            }}
          >
            <button type="button" style={segBtnStyle(targetSubView === "selected")} onClick={() => setTargetSubView("selected")}>
              已选目标 ({targets.length})
            </button>
            <button
              type="button"
              style={segBtnStyle(targetSubView === "library")}
              onClick={() => {
                setLibGroupPage(0);
                setTargetSubView("library");
              }}
            >
              云端群库筛选
            </button>
            <button type="button" style={segBtnStyle(targetSubView === "paste")} onClick={() => setTargetSubView("paste")}>
              粘贴 / 上传导入
            </button>
          </div>

          {targetSubView === "selected" && targets.length > 0 && (
            <button type="button" className="btn btn-sm btn-danger" onClick={() => setField("targets", [])}>
              清空已选 ({targets.length})
            </button>
          )}
        </div>

        {/* VIEW 1: Selected Targets List */}
        {targetSubView === "selected" && (
          <div style={{ display: "grid", gap: 9 }}>
            {kind === "group_engagement" && targets.length > 0 && (() => {
              const gMap = (cfg.group_account_map && typeof cfg.group_account_map === "object"
                ? cfg.group_account_map
                : {}) as Record<string, string>;
              const holderByLink = new Map<string, EngagementTargetHoldersItem>();
              for (const it of engTargetHolders) {
                holderByLink.set(it.link, it);
                holderByLink.set(it.canonical_link, it);
              }
              const assignedCnt = targets.filter((t) => Boolean(gMap[t])).length;
              const assignableCnt = targets.filter((t) => (holderByLink.get(t)?.holders?.length || 0) > 0).length;
              return (
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                    flexWrap: "wrap",
                    padding: "8px 10px",
                    borderRadius: 8,
                    background: "var(--surface-2)",
                    border: "1px solid var(--border)",
                    fontSize: 12,
                  }}
                >
                  <div style={{ color: "var(--ink-2)" }}>
                    已选小号 <strong className="mono">{assignedCnt}/{targets.length}</strong> 群
                    {engHoldersLoading ? (
                      <span style={{ marginLeft: 8, color: "var(--ink-3)" }}>正在加载各群已加入小号与人设...</span>
                    ) : (
                      <span style={{ marginLeft: 8, color: "var(--ink-3)" }}>
                        （{assignableCnt} 群检测到已加入小号；可为每个群指定互动小号并查看绑定人设）
                      </span>
                    )}
                  </div>
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    disabled={engHoldersLoading || assignableCnt === 0}
                    onClick={autoAssignEngagementAccounts}
                  >
                    智能分配小号
                  </button>
                </div>
              );
            })()}
            {targets.length > 8 && (
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <input
                  className="input input-sm"
                  style={{ flex: 1, minWidth: 180 }}
                  value={targetSearch}
                  onChange={(e) => {
                    setTargetSearch(e.target.value);
                    setTargetPage(0);
                  }}
                  placeholder={`在已选的 ${targets.length} 个目标群中搜索...`}
                />
                {targetSearch.trim() && (
                  <span style={{ fontSize: 12, color: "var(--ink-3)" }}>匹配 {filteredTargets.length} 个</span>
                )}
              </div>
            )}

            <div style={{ maxHeight: isMobile ? "44dvh" : 360, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 8 }}>
              {visibleTargets.length === 0 ? (
                <div style={{ padding: 32, textAlign: "center", color: "var(--ink-3)", fontSize: 12.5, display: "grid", gap: 10, justifyItems: "center" }}>
                  <span>{targets.length === 0 ? "暂未选择目标群" : "没有匹配的已选目标群"}</span>
                  {targets.length === 0 && (
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap", justifyContent: "center" }}>
                      <button type="button" className="btn btn-sm btn-primary" onClick={() => setTargetSubView("library")}>
                        去云端群库按标签筛选
                      </button>
                      <button type="button" className="btn btn-sm" onClick={() => setTargetSubView("paste")}>
                        去粘贴 / 上传链接
                      </button>
                    </div>
                  )}
                </div>
              ) : (
                visibleTargets.map((link, idx) => {
                  const st = groupStatsMap.get(link);
                  const absIdx = safeTgtPage * tgtPageSize + idx + 1;
                  if (kind === "group_engagement") {
                    const holderInfo = engTargetHolders.find((x) => x.link === link || x.canonical_link === link);
                    const holders = holderInfo?.holders || [];
                    const gMap = (cfg.group_account_map && typeof cfg.group_account_map === "object"
                      ? cfg.group_account_map
                      : {}) as Record<string, string>;
                    const pickedAccId = gMap[link] || (holderInfo ? gMap[holderInfo.canonical_link] : "") || "";
                    const pickedHolder = holders.find((h) => h.account_id === pickedAccId) || null;
                    return (
                      <div
                        key={link}
                        style={{
                          padding: "9px 11px",
                          borderBottom: "1px solid var(--border)",
                          display: "grid",
                          gap: 7,
                          fontSize: 12,
                        }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                          <div style={{ minWidth: 0, flex: 1 }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                              <span className="mono" style={{ color: "var(--ink-3)", fontSize: 11 }}>#{absIdx}</span>
                              <strong style={{ fontSize: 12.5, color: "var(--ink-1)" }}>
                                {holderInfo?.title || link}
                              </strong>
                              {holderInfo && holderInfo.member_count > 0 && (
                                <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>
                                  {holderInfo.member_count.toLocaleString()} 人
                                </span>
                              )}
                              {holderInfo?.permission && (
                                <span
                                  className={`pill ${holderInfo.permission === "可发言" ? "ok" : holderInfo.permission.includes("禁言") ? "danger" : ""}`}
                                  style={{ height: 18, fontSize: 10 }}
                                >
                                  {holderInfo.permission}
                                </span>
                              )}
                            </div>
                            <div className="mono" style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 1 }}>
                              {holderInfo?.canonical_link || link}
                            </div>
                          </div>
                          <button type="button" className="btn btn-sm btn-ghost" onClick={() => removeTarget(link)}>
                            移除
                          </button>
                        </div>

                        {/* Joined Accounts & Bound Persona Selector */}
                        {holders.length === 0 ? (
                          <div style={{ fontSize: 11.5, color: "var(--warn)", background: "rgba(245,158,11,0.08)", padding: "5px 8px", borderRadius: 6 }}>
                            {engHoldersLoading
                              ? "正在查询已加入该群的小号..."
                              : "暂无小号加入该群（请先在「账号管理」同步已加群资产，或先执行「批量加群」）"}
                          </div>
                        ) : (
                          <div style={{ display: "flex", alignItems: "center", gap: 7, flexWrap: "wrap" }}>
                            <span style={{ fontSize: 11.5, color: "var(--ink-3)", flexShrink: 0 }}>
                              互动小号（{holders.length} 可选）：
                            </span>
                            <select
                              className="select select-sm"
                              style={{ flex: 1, minWidth: 210, maxWidth: 370, height: 28, fontSize: 12 }}
                              value={pickedAccId}
                              onChange={(e) => setEngagementGroupAccount(link, e.target.value)}
                            >
                              <option value="">自动选用该群内最优小号</option>
                              {holders.map((h) => (
                                <option key={h.account_id} value={h.account_id}>
                                  {h.display_name} ({h.handle || h.phone}) · {h.has_persona ? `人设：${h.persona_name || "已配置"}` : "未配人设"}
                                  {h.live_connected ? " · 在线" : ""}
                                </option>
                              ))}
                            </select>
                            {pickedHolder && (
                              <>
                                <span
                                  className={`pill ${pickedHolder.has_persona ? "brand" : "warn"}`}
                                  style={{ height: 22, fontSize: 11 }}
                                  title={pickedHolder.persona_summary || "尚未配置专属人设，点击右侧调整"}
                                >
                                  {pickedHolder.has_persona ? `人设：${pickedHolder.persona_name || "已配置"}` : "未配人设"}
                                </span>
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  style={{ height: 24, padding: "0 8px", fontSize: 11 }}
                                  onClick={() => {
                                    setEngFocusPersonaAccId(pickedHolder.account_id);
                                    setTab("persona");
                                  }}
                                >
                                  调整人设
                                </button>
                              </>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  }
                  return (
                    <div
                      key={link}
                      style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: "7px 10px", borderBottom: "1px solid var(--border)", fontSize: 12 }}
                    >
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <span className="mono" style={{ color: "var(--ink-3)", marginRight: 6 }}>#{absIdx}</span>
                        <span className="mono">{link}</span>
                        {kind === "bulk_join_groups" && st && (
                          <span className="pill ok mono" style={{ marginLeft: 8, height: 19 }}>
                            覆盖 {st.success}/{perGroupGoal}
                          </span>
                        )}
                        {st?.last_error && (
                          <div style={{ fontSize: 11, color: "var(--danger)", marginTop: 2 }}>{st.last_error}</div>
                        )}
                      </div>
                      <button type="button" className="btn btn-sm btn-ghost" onClick={() => removeTarget(link)}>移除</button>
                    </div>
                  );
                })
              )}
            </div>

            {filteredTargets.length > tgtPageSize && (
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 12, color: "var(--ink-3)" }}>
                <span>共 {filteredTargets.length} 个 · 第 {safeTgtPage + 1}/{tgtTotalPages} 页</span>
                <div style={{ display: "flex", gap: 6 }}>
                  <button type="button" className="btn btn-sm" disabled={safeTgtPage <= 0} onClick={() => setTargetPage((p) => Math.max(0, p - 1))}>上一页</button>
                  <button type="button" className="btn btn-sm" disabled={safeTgtPage + 1 >= tgtTotalPages} onClick={() => setTargetPage((p) => Math.min(tgtTotalPages - 1, p + 1))}>下一页</button>
                </div>
              </div>
            )}
          </div>
        )}

        {/* VIEW 2: Inline Full-Width Cloud Group Library Filter (No nested modal, no dark overlay!) */}
        {targetSubView === "library" && (
          <div style={{ display: "grid", gap: 9 }}>
            {/* Source Filter Segmented Bar */}
            <div style={{ display: "flex", gap: 5, flexWrap: "wrap", alignItems: "center" }}>
              {(
                [
                  ["all", `全部群库 (${libGroupsAllTotal.toLocaleString()})`],
                  ["system", `系统群库 (${libSystemTotal.toLocaleString()})`],
                  ["tenant", `我的群库 (${libTenantTotal.toLocaleString()})`],
                ] as const
              ).map(([srcId, label]) => (
                <button
                  key={srcId}
                  type="button"
                  className={`btn btn-sm ${libGroupSource === srcId ? "btn-primary" : ""}`}
                  style={{ height: 25, padding: "0 10px", fontSize: 11.5 }}
                  onClick={() => {
                    setLibGroupSource(srcId);
                    setLibGroupPage(0);
                  }}
                >
                  {label}
                </button>
              ))}
            </div>

            {/* Filter Controls */}
            <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr 1fr" : "2fr 1.05fr 1.35fr 0.9fr", gap: 6 }}>
              <input
                className="input input-sm"
                style={{ gridColumn: isMobile ? "1 / -1" : undefined }}
                value={libGroupSearch}
                onChange={(e) => {
                  setLibGroupSearch(e.target.value);
                  setLibGroupPage(0);
                }}
                placeholder={`搜索可用群组（已自动过滤频道，共 ${libGroupsAllTotal.toLocaleString()} 群）...`}
              />
              <select
                className="select select-sm"
                value={libGroupPerm}
                onChange={(e) => {
                  setLibGroupPerm(e.target.value);
                  setLibGroupPage(0);
                }}
              >
                <option value="all">全部权限</option>
                <option value="可发言">可发言</option>
                <option value="待核验">待核验</option>
                <option value="禁言/仅浏览">禁言/仅浏览</option>
                <option value="禁言/受限">禁言/受限</option>
              </select>
              <select
                className="select select-sm"
                value={libGroupPolicyMode}
                onChange={(e) => {
                  setLibGroupPolicyMode(e.target.value as "all" | "exclude_readonly" | "no_policies" | "has_policies");
                  setLibGroupPage(0);
                }}
              >
                <option value="all">全部限制状态</option>
                <option value="exclude_readonly">排除禁言/付费/受限</option>
                <option value="no_policies">仅无群限制</option>
                <option value="has_policies">仅有群限制</option>
              </select>
              <input
                className="input input-sm mono"
                type="number"
                min={0}
                value={libGroupMinMembers}
                onChange={(e) => {
                  setLibGroupMinMembers(e.target.value);
                  setLibGroupPage(0);
                }}
                placeholder="最低人数"
              />
            </div>

            {/* Collapsible / Mobile-Friendly Tag Filter Bar */}
            <div style={{ borderRadius: 8, border: "1px solid var(--border)", background: "var(--surface-2)", padding: "6px 9px", display: "grid", gap: 6 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                <button
                  type="button"
                  style={{ fontSize: 11.5, color: "var(--ink-2)", fontWeight: 500, display: "inline-flex", alignItems: "center", gap: 5 }}
                  onClick={() => setLibTagBarOpen((v) => !v)}
                >
                  <span>按标签筛选{libGroupTags.length || libGroupUntagged ? `（已选 ${libGroupTags.length + (libGroupUntagged ? 1 : 0)}）` : ""}</span>
                  <span style={{ fontSize: 10.5, color: "var(--ink-3)" }}>{libTagBarOpen ? "▲ 收起" : "▼ 展开"}</span>
                </button>
                {hasLibFilter && (
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    style={{ height: 22, padding: "0 7px", fontSize: 11 }}
                    onClick={() => {
                      setLibGroupSource("all");
                      setLibGroupSearch("");
                      setLibGroupPerm("all");
                      setLibGroupPolicyMode("all");
                      setLibGroupMinMembers("");
                      setLibGroupTags([]);
                      setLibGroupUntagged(false);
                      setLibGroupPage(0);
                    }}
                  >
                    重置筛选
                  </button>
                )}
              </div>
              {libTagBarOpen && (
                <div
                  style={{
                    display: "flex",
                    gap: 5,
                    flexWrap: isMobile ? "nowrap" : "wrap",
                    overflowX: isMobile ? "auto" : "visible",
                    maxHeight: isMobile ? undefined : 78,
                    overflowY: isMobile ? "hidden" : "auto",
                    paddingBottom: isMobile ? 2 : 0,
                    scrollbarWidth: "none",
                  }}
                >
                  <button
                    type="button"
                    className={`btn btn-sm ${libGroupUntagged ? "btn-primary" : ""}`}
                    style={{ height: 23, padding: "0 8px", fontSize: 11, flexShrink: 0 }}
                    onClick={() => {
                      setLibGroupUntagged((v) => !v);
                      setLibGroupPage(0);
                    }}
                  >
                    未打标签 ({libGroupsUntaggedCount})
                  </button>
                  {libGroupTagCounts
                    .filter((t) => t.count > 0)
                    .map((t) => {
                      const active = libGroupTags.includes(t.name);
                      return (
                        <button
                          key={t.id}
                          type="button"
                          className={`btn btn-sm ${active ? "btn-primary" : ""}`}
                          style={{ height: 23, padding: "0 8px", fontSize: 11, flexShrink: 0 }}
                          onClick={() => {
                            setLibGroupTags((prev) =>
                              prev.includes(t.name) ? prev.filter((x) => x !== t.name) : [...prev, t.name],
                            );
                            setLibGroupPage(0);
                          }}
                        >
                          {active ? "✓ " : ""}
                          {t.name} ({t.count})
                        </button>
                      );
                    })}
                </div>
              )}
            </div>

            {/* Batch Select Bar */}
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <span style={{ fontSize: 12, color: "var(--ink-2)" }}>
                {libGroupLoading
                  ? "加载中..."
                  : `命中 ${libGroupsTotal.toLocaleString()} 群 · 第 ${libGroupPage + 1}/${libTotalPages} 页`}
              </span>
              <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!libGroups.length}
                  onClick={() => {
                    const pageLinks = libGroups.map((g) => g.link);
                    const newlyAdded = pageLinks.filter((l) => !targetSet.has(l)).length;
                    addTargets(pageLinks);
                    notify(`已加入本页 ${pageLinks.length} 个群（新增 ${newlyAdded} 个）`, "ok");
                  }}
                >
                  加入本页 ({libGroups.length})
                </button>
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  disabled={libGroupBatchBusy || libGroupsTotal === 0}
                  onClick={() => void handleAddAllFilteredLibGroups()}
                >
                  {libGroupBatchBusy ? "加入中..." : `加入筛选全部 (${Math.min(libGroupsTotal, 5000)})`}
                </button>
                {libGroups.some((g) => targetSet.has(g.link)) && (
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    onClick={() => {
                      const rm = new Set(libGroups.map((g) => g.link));
                      setField("targets", targets.filter((t) => !rm.has(t)));
                    }}
                  >
                    取消本页
                  </button>
                )}
              </div>
            </div>

            {/* Group Results List */}
            <div style={{ border: "1px solid var(--border)", borderRadius: 8, overflowY: "auto", maxHeight: isMobile ? "34dvh" : 270 }}>
              {libGroups.length === 0 ? (
                <div style={{ padding: 28, textAlign: "center", color: "var(--ink-3)", fontSize: 12.5 }}>
                  {libGroupLoading ? "正在筛选云端群库..." : "当前筛选条件下没有符合的群组，请调整标签或限制条件"}
                </div>
              ) : (
                libGroups.map((g) => {
                  const picked = targetSet.has(g.link);
                  const activePols = (g.manual_policies || []).filter((p) => p.enabled !== false);
                  const polNames = activePols.map((p) => POLICY_SHORT_LABELS[p.rule_key] || p.rule_key);
                  return (
                    <label
                      key={g.id}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                        padding: "8px 10px",
                        borderBottom: "1px solid var(--border)",
                        background: picked ? "rgba(37,99,235,0.05)" : undefined,
                        cursor: "pointer",
                        fontSize: 12,
                      }}
                    >
                      <div style={{ display: "flex", alignItems: "flex-start", gap: 8, minWidth: 0, flex: 1 }}>
                        <input
                          type="checkbox"
                          checked={picked}
                          style={{ marginTop: 3, flexShrink: 0 }}
                          onChange={() => (picked ? removeTarget(g.link) : addTargets([g.link]))}
                        />
                        <div style={{ minWidth: 0, flex: 1 }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
                            {(Boolean(g.is_system) || g.source === "system") && (
                              <span className="pill brand" style={{ height: 18, fontSize: 10 }}>系统</span>
                            )}
                            <strong style={{ fontSize: 12.5 }}>{g.title}</strong>
                            <span className="pill" style={{ height: 18, fontSize: 10 }}>{g.kind === "channel" ? "频道" : "群组"}</span>
                            {g.member_count > 0 && (
                              <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>{g.member_count.toLocaleString()} 人</span>
                            )}
                            {(g.tags || []).slice(0, 3).map((tg) => (
                              <span key={tg} className="pill brand" style={{ height: 18, fontSize: 10 }}>{tg}</span>
                            ))}
                          </div>
                          <div className="mono" style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 2, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                            {g.link}
                            {polNames.length > 0 && isMobile ? ` · 限制：${polNames.slice(0, 2).join("/")}` : ""}
                          </div>
                        </div>
                      </div>
                      {!isMobile && (
                        <div style={{ display: "flex", gap: 5, alignItems: "center", flexShrink: 0, flexWrap: "wrap", justifyContent: "flex-end" }}>
                          {polNames.length > 0 && (
                            <span className="pill warn" style={{ height: 20, fontSize: 10.5 }} title={polNames.join("、")}>
                              限制：{polNames.slice(0, 2).join(" / ")}
                              {polNames.length > 2 ? ` +${polNames.length - 2}` : ""}
                            </span>
                          )}
                          <span
                            className={`pill ${g.permission === "可发言" ? "ok" : g.permission.includes("禁言") || g.permission.includes("受限") ? "danger" : ""}`}
                            style={{ height: 20, fontSize: 10.5 }}
                          >
                            {g.permission || "待核验"}
                          </span>
                        </div>
                      )}
                    </label>
                  );
                })
              )}
            </div>

            {/* Inline Pagination */}
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, fontSize: 12, color: "var(--ink-3)" }}>
              <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={libGroupPage <= 0 || libGroupLoading}
                  onClick={() => setLibGroupPage((p) => Math.max(0, p - 1))}
                >
                  上一页
                </button>
                <span className="mono">{libGroupPage + 1} / {libTotalPages}</span>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={libGroupPage + 1 >= libTotalPages || libGroupLoading}
                  onClick={() => setLibGroupPage((p) => Math.min(libTotalPages - 1, p + 1))}
                >
                  下一页
                </button>
              </div>
              <button type="button" className="btn btn-sm" onClick={() => setTargetSubView("selected")}>
                查看已选 ({targets.length}) →
              </button>
            </div>
          </div>
        )}

        {/* VIEW 3: Spacious Paste & File Upload Import */}
        {targetSubView === "paste" && (
          <div style={{ display: "grid", gap: 9 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
              <span style={{ fontSize: 12, color: "var(--ink-2)" }}>
                每行一条 `@username`、`https://t.me/...` 或私有邀请链接，自动去重
              </span>
              <label className="btn btn-sm" style={{ cursor: "pointer" }}>
                <Icon name="upload" size={13} />从 .txt / .csv 文件导入
                <input
                  type="file"
                  accept=".txt,.csv"
                  hidden
                  onChange={(e) => {
                    void handleUploadTextList(e.target.files, "targets");
                    e.target.value = "";
                    setTargetSubView("selected");
                  }}
                />
              </label>
            </div>
            <textarea
              className="textarea mono"
              style={{ minHeight: isMobile ? 190 : 230, width: "100%", resize: "vertical", lineHeight: 1.6, fontSize: 12.5 }}
              value={pasteGroupsText}
              onChange={(e) => setPasteGroupsText(e.target.value)}
              placeholder={"@crossborder_b2b\nhttps://t.me/eu_ddp_logistics\nhttps://t.me/+AbCdEfGhIjKl\n支持直接从 Excel 或文本文件整列粘贴数百条群链接..."}
            />
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
              <span className="mono" style={{ fontSize: 11.5, color: parsedPaste.length ? "var(--brand)" : "var(--ink-3)" }}>
                {parsedPaste.length > 0
                  ? `已识别 ${parsedPaste.length} 条链接（本次新增 ${parsedPasteNew} 条）`
                  : "粘贴后将自动识别并去重"}
              </span>
              <div style={{ display: "flex", gap: 8 }}>
                {pasteGroupsText.trim() && (
                  <button type="button" className="btn btn-sm btn-ghost" onClick={() => setPasteGroupsText("")}>
                    清空输入
                  </button>
                )}
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  disabled={parsedPaste.length === 0}
                  onClick={() => {
                    if (parsedPaste.length) {
                      addTargets(parsedPaste);
                      setPasteGroupsText("");
                      setTargetSubView("selected");
                      notify(`已导入 ${parsedPaste.length} 条链接（新增 ${parsedPasteNew} 个目标群）`, "ok");
                    }
                  }}
                >
                  确认加入目标列表 {parsedPaste.length > 0 ? `(+${parsedPasteNew})` : ""}
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    );
  };

  const isAccountOnline = (a: AccountItem): boolean =>
    accLocalOnline[a.id] !== undefined ? accLocalOnline[a.id] : Boolean(a.live_connected);

  const handleToggleSingleAccountOnline = async (a: AccountItem) => {
    if (!a.has_encrypted_session) {
      notify("该账号暂无加密会话文件，无法上线", "warn");
      return;
    }
    setAccBusyIds((prev) => ({ ...prev, [a.id]: true }));
    setAccConnectFeedback((prev) => {
      const next = { ...prev };
      delete next[a.id];
      return next;
    });
    try {
      const res = await apiRequest<{
        status: string;
        joined_group_count?: number;
        sync?: { groups_synced: number; chats_synced: number };
      }>(`/api/saas/accounts/${a.id}/toggle`, { method: "POST" });
      const nowOnline = res.status === "online";
      setAccLocalOnline((prev) => ({ ...prev, [a.id]: nowOnline }));
      const msg = nowOnline
        ? `已成功上线 · ${res.joined_group_count ?? a.joined_group_count} 群`
        : "已断开下线";
      setAccConnectFeedback((prev) => ({ ...prev, [a.id]: { ok: true, text: msg } }));
      notify(`${a.display_name} ${msg}`, "ok");
      void loadFullAccounts();
      onAccountsChanged?.();
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : "连接失败";
      setAccLocalOnline((prev) => ({ ...prev, [a.id]: false }));
      setAccConnectFeedback((prev) => ({ ...prev, [a.id]: { ok: false, text: errMsg } }));
      notify(`${a.display_name} 上线失败：${errMsg}`, "danger");
      void loadFullAccounts();
      onAccountsChanged?.();
    } finally {
      setAccBusyIds((prev) => ({ ...prev, [a.id]: false }));
    }
  };

  const handleOnlineSelectedAccounts = async (offlineTargets: AccountItem[]) => {
    if (!offlineTargets.length || accBulkConnecting) return;
    setAccBulkConnecting(true);
    const busyPatch: Record<string, boolean> = {};
    offlineTargets.forEach((a) => {
      busyPatch[a.id] = true;
    });
    setAccBusyIds((prev) => ({ ...prev, ...busyPatch }));
    try {
      const res = await apiRequest<{
        ok: boolean;
        succeeded: number;
        failed: number;
        results: Array<{ account_id: string; phone: string; ok: boolean; message: string }>;
      }>("/api/saas/accounts/bulk-online", {
        method: "POST",
        body: JSON.stringify({
          account_ids: offlineTargets.map((a) => a.id),
          online: true,
        }),
      });
      const onlinePatch: Record<string, boolean> = {};
      const fbPatch: Record<string, { ok: boolean; text: string }> = {};
      for (const r of res.results || []) {
        onlinePatch[r.account_id] = Boolean(r.ok);
        fbPatch[r.account_id] = {
          ok: Boolean(r.ok),
          text: r.ok ? "上线验证通过" : r.message || "上线失败",
        };
      }
      setAccLocalOnline((prev) => ({ ...prev, ...onlinePatch }));
      setAccConnectFeedback((prev) => ({ ...prev, ...fbPatch }));
      notify(
        `批量上线完成：成功 ${res.succeeded} 个${res.failed > 0 ? `，失败 ${res.failed} 个` : ""}`,
        res.failed > 0 ? "warn" : "ok",
      );
      void loadFullAccounts();
      onAccountsChanged?.();
    } catch (err) {
      notify(err instanceof Error ? err.message : "批量上线失败", "danger");
    } finally {
      setAccBulkConnecting(false);
      setAccBusyIds((prev) => {
        const next = { ...prev };
        offlineTargets.forEach((a) => {
          next[a.id] = false;
        });
        return next;
      });
    }
  };

  const getMonitorForwardTargets = (): string[] =>
    String(cfg.first_reply_templates || cfg.message || "")
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);

  const handleAccountQuickAction = async (
    accId: string,
    accLabel: string,
    mode: "contact" | "join",
    rawTarget: string,
  ) => {
    const clean = rawTarget.trim();
    if (!clean) {
      notify(mode === "contact" ? "请输入要添加的 @用户名 或手机号" : "请输入要加入的群链接或频道 @用户名", "warn");
      return;
    }
    setAccActionBusyId(accId);
    try {
      const endpoint = mode === "contact" ? `/api/saas/accounts/${accId}/add-contact` : `/api/saas/accounts/${accId}/join-target`;
      const res = await apiRequest<{ ok: boolean; message: string; is_mutual_contact?: boolean; is_admin?: boolean }>(
        endpoint,
        {
          method: "POST",
          body: JSON.stringify({ target: clean }),
        },
      );
      setAccLocalOnline((prev) => ({ ...prev, [accId]: true }));
      setAccConnectFeedback((prev) => ({ ...prev, [accId]: { ok: true, text: res.message } }));
      notify(`${accLabel}：${res.message}`, "ok");
      setAccActionPanel(null);
      void loadFullAccounts();
      onAccountsChanged?.();
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : "操作失败";
      setAccConnectFeedback((prev) => ({ ...prev, [accId]: { ok: false, text: errMsg } }));
      notify(`${accLabel} ${mode === "contact" ? "添加联系人" : "加群/订阅"}失败：${errMsg}`, "danger");
    } finally {
      setAccActionBusyId(null);
    }
  };

  const handleRunForwardPreflight = async () => {
    const fwdTargets = getMonitorForwardTargets();
    if (!fwdTargets.length) {
      notify("请先在「基础与规则」中填写至少一个转发目标", "warn");
      return;
    }
    setPreflightBusy(true);
    try {
      const res = await apiRequest<{
        ok: boolean;
        summary: string;
        errors: Array<any>;
        checks: Array<any>;
      }>("/api/saas/tasks/preflight-forward", {
        method: "POST",
        body: JSON.stringify({
          account_ids: Array.isArray(cfg.account_ids) ? cfg.account_ids : [],
          group_name: groupName,
          forward_targets: fwdTargets,
        }),
      });
      setPreflightResult(res);
      notify(res.summary, res.ok ? "ok" : "warn");
      void loadFullAccounts();
      onAccountsChanged?.();
    } catch (err) {
      notify(err instanceof Error ? err.message : "转发权限校验失败", "danger");
    } finally {
      setPreflightBusy(false);
    }
  };

  const renderAccountsPickerTab = () => {
    const pickedIds: string[] = Array.isArray(cfg.account_ids) ? cfg.account_ids : [];
    const pickedSet = new Set(pickedIds);

    // Group options with exact counts (preserving accountGroups order + any extra group names present on accounts)
    const groupCountMap = new Map<string, number>();
    for (const g of accountGroups) {
      groupCountMap.set(g.name, 0);
    }
    for (const a of accounts) {
      const gn = a.group_name || "默认分组";
      groupCountMap.set(gn, (groupCountMap.get(gn) || 0) + 1);
    }
    const groupOptions = Array.from(groupCountMap.entries()).filter(([, cnt]) => cnt > 0);

    const q = accSearch.trim().toLowerCase();
    const onlineTotal = accounts.filter((a) => isAccountOnline(a)).length;
    const offlineTotal = accounts.length - onlineTotal;

    const pickedAccounts = accounts.filter((a) => pickedSet.has(a.id));
    const pickedOnlineCount = pickedAccounts.filter((a) => isAccountOnline(a)).length;
    const pickedOfflineReady = pickedAccounts.filter((a) => !isAccountOnline(a) && a.has_encrypted_session);

    const filteredAccounts = accounts
      .filter((a) => {
        const gn = a.group_name || "默认分组";
        if (accGroupFilter !== "all" && gn !== accGroupFilter) return false;
        const online = isAccountOnline(a);
        if (accStatusFilter === "online" && !online) return false;
        if (accStatusFilter === "offline" && online) return false;
        if (accStatusFilter === "selected" && !pickedSet.has(a.id)) return false;
        if (q) {
          const hay = `${a.display_name || ""} ${a.handle || ""} ${a.phone || ""} ${gn} ${a.proxy_label || ""}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      })
      .sort((a, b) => {
        // 1) Selected accounts ALWAYS pinned at top
        const aSel = pickedSet.has(a.id) ? 1 : 0;
        const bSel = pickedSet.has(b.id) ? 1 : 0;
        if (aSel !== bSel) return bSel - aSel;
        // 2) Online accounts before offline
        const aOn = isAccountOnline(a) ? 1 : 0;
        const bOn = isAccountOnline(b) ? 1 : 0;
        if (aOn !== bOn) return bOn - aOn;
        return 0;
      });

    const isMonitorFwd = kind === "monitor" && cfg.behavior_mode === "forward";
    const isCollectKind = kind === "active_user_collect";
    const fwdTargetsList = isMonitorFwd ? getMonitorForwardTargets() : [];
    const savedPreflightErrors = Array.isArray((detail?.metrics || editTask?.metrics)?.preflight_errors)
      ? ((detail?.metrics || editTask?.metrics)?.preflight_errors as Array<any>)
      : [];
    const activePreflight =
      preflightResult ||
      (savedPreflightErrors.length > 0
        ? {
            ok: false,
            summary: String(
              (detail?.metrics || editTask?.metrics)?.live_message ||
                (isCollectKind ? "采集启动前置校验未通过（已暂停启动）" : "转发前置校验未通过（已暂停启动）"),
            ),
            errors: savedPreflightErrors,
            checks: [],
          }
        : null);

    return (
      <div style={{ display: "grid", gap: 10 }}>
        {(kind === "monitor" || isCollectKind) && (
          <div
            style={{
              padding: "8px 11px",
              borderRadius: 8,
              background: "var(--surface-2)",
              border: "1px solid var(--border)",
              fontSize: 12,
              color: "var(--ink-2)",
              lineHeight: 1.5,
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: 10,
              flexWrap: "wrap",
            }}
          >
            <span style={{ flex: 1, minWidth: 200 }}>
              {isCollectKind
                ? "采集要求：公开群支持免加群直接采集；启动前必须至少勾选 1 个执行账号并确保处于「在线」状态（可先点右侧「上线」验证）。"
                : isMonitorFwd
                  ? "转发要求：转个人需双方互为联系人，转群需为群成员，转频道需为频道管理员。启动时将自动校验，也可提前点右侧校验或用每行快捷按钮添加。"
                  : "提示：可按分组或关键词快速定位特定监控号，并直接点右侧「上线」提前验证连接是否正常。"}
            </span>
            {isMonitorFwd && (
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={preflightBusy}
                onClick={() => void handleRunForwardPreflight()}
                style={{ flexShrink: 0 }}
              >
                {preflightBusy ? "校验中..." : "校验转发权限"}
              </button>
            )}
          </div>
        )}

        {/* Pre-flight Result Card (monitor forward OR active_user_collect account/online check) */}
        {(isMonitorFwd || isCollectKind) && activePreflight && (
          <div
            style={{
              padding: "10px 12px",
              borderRadius: 9,
              border: activePreflight.ok ? "1px solid rgba(16,185,129,0.32)" : "1px solid rgba(239,68,68,0.32)",
              background: activePreflight.ok ? "rgba(16,185,129,0.06)" : "rgba(239,68,68,0.05)",
              display: "grid",
              gap: 7,
              fontSize: 12,
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <strong style={{ color: activePreflight.ok ? "var(--ok)" : "var(--danger)" }}>
                {activePreflight.ok
                  ? `✓ ${activePreflight.summary}`
                  : isCollectKind
                    ? `⚠ 采集启动前置校验未通过（已暂停启动）`
                    : `⚠ 转发前置校验未通过（已暂停启动）`}
              </strong>
              <div style={{ display: "flex", gap: 6 }}>
                {isMonitorFwd && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    style={{ height: 22, padding: "0 8px", fontSize: 11 }}
                    disabled={preflightBusy}
                    onClick={() => void handleRunForwardPreflight()}
                  >
                    {preflightBusy ? "校验中..." : "重新校验"}
                  </button>
                )}
                {isCollectKind && pickedOfflineReady.length > 0 && (
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    style={{ height: 22, padding: "0 8px", fontSize: 11 }}
                    disabled={accBulkConnecting}
                    onClick={async () => {
                      await handleOnlineSelectedAccounts(pickedOfflineReady);
                      setPreflightResult(null);
                    }}
                  >
                    {accBulkConnecting ? "批量上线中..." : `一键上线离线已选 (${pickedOfflineReady.length})`}
                  </button>
                )}
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  style={{ height: 22, padding: "0 6px", fontSize: 11 }}
                  onClick={() => setPreflightResult(null)}
                >
                  ✕
                </button>
              </div>
            </div>
            {!activePreflight.ok && activePreflight.errors.length > 0 && (
              <div style={{ display: "grid", gap: 6 }}>
                {activePreflight.errors.map((er, idx) => {
                  const canAddContact = Boolean(isMonitorFwd && er.account_id && er.fix_hint === "add_contact");
                  const canJoin = Boolean(isMonitorFwd && er.account_id && (er.fix_hint === "join_group" || er.fix_hint === "join_and_admin"));
                  const canGoOnline = Boolean(isCollectKind && er.account_id && er.fix_hint === "go_online");
                  const canPickOnline = Boolean(isCollectKind && er.fix_hint === "select_account" && onlineTotal > 0);
                  const matchedAcc = er.account_id ? accounts.find((x) => x.id === er.account_id) : undefined;
                  const alreadyOnlineNow = matchedAcc ? isAccountOnline(matchedAcc) : false;
                  const rowBusy = accActionBusyId === er.account_id || Boolean(er.account_id && accBusyIds[er.account_id]);
                  return (
                    <div
                      key={`${er.account_id}-${er.target}-${idx}`}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: 8,
                        flexWrap: "wrap",
                        padding: "6px 8px",
                        borderRadius: 7,
                        background: "var(--surface-1)",
                        border: "1px solid var(--border)",
                      }}
                    >
                      <div style={{ flex: 1, minWidth: 180, color: "var(--ink-1)", lineHeight: 1.45 }}>
                        <span className="mono" style={{ fontWeight: 600, color: "var(--brand)" }}>{er.account_handle}</span>
                        {er.target ? (
                          <>
                            {" → "}
                            <span className="mono" style={{ fontWeight: 600 }}>{er.target}</span>
                          </>
                        ) : null}
                        <div style={{ fontSize: 11.5, color: alreadyOnlineNow ? "var(--ok)" : "var(--danger)", marginTop: 2 }}>
                          {alreadyOnlineNow ? "✓ 该账号现已在线" : er.reason}
                        </div>
                      </div>
                      {(canAddContact || canJoin) && (
                        <button
                          type="button"
                          className="btn btn-sm btn-primary"
                          disabled={rowBusy}
                          style={{ height: 24, padding: "0 9px", fontSize: 11, flexShrink: 0 }}
                          onClick={() =>
                            void handleAccountQuickAction(
                              er.account_id,
                              er.account_handle,
                              canAddContact ? "contact" : "join",
                              er.target,
                            )
                          }
                        >
                          {rowBusy ? "执行中..." : canAddContact ? "立即加联系人" : "立即加群/订阅"}
                        </button>
                      )}
                      {canGoOnline && matchedAcc && !alreadyOnlineNow && (
                        <button
                          type="button"
                          className="btn btn-sm btn-primary"
                          disabled={rowBusy || accBulkConnecting}
                          style={{ height: 24, padding: "0 9px", fontSize: 11, flexShrink: 0 }}
                          onClick={() => void handleToggleSingleAccountOnline(matchedAcc)}
                        >
                          {rowBusy ? "上线中..." : "立即上线"}
                        </button>
                      )}
                      {canPickOnline && (
                        <button
                          type="button"
                          className="btn btn-sm btn-primary"
                          style={{ height: 24, padding: "0 9px", fontSize: 11, flexShrink: 0 }}
                          onClick={() => {
                            setField("account_ids", accounts.filter((a) => isAccountOnline(a)).map((a) => a.id));
                            setPreflightResult(null);
                          }}
                        >
                          一键选在线号 ({onlineTotal})
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* Filter Bar: Group + Search + Status */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: isMobile ? "1fr" : "minmax(180px, 1.4fr) minmax(145px, 1fr) minmax(120px, 0.85fr)",
            gap: 8,
          }}
        >
          <div style={{ position: "relative" }}>
            <input
              className="input"
              value={accSearch}
              onChange={(e) => setAccSearch(e.target.value)}
              placeholder="查找特定账号：昵称 / @用户名 / 手机号 / 代理..."
              style={{ paddingRight: accSearch ? 28 : undefined }}
            />
            {accSearch && (
              <button
                type="button"
                onClick={() => setAccSearch("")}
                title="清除搜索"
                style={{
                  position: "absolute",
                  right: 6,
                  top: "50%",
                  transform: "translateY(-50%)",
                  border: "none",
                  background: "transparent",
                  color: "var(--ink-3)",
                  cursor: "pointer",
                  fontSize: 13,
                  padding: "2px 4px",
                }}
              >
                ✕
              </button>
            )}
          </div>
          <select
            className="select"
            value={accGroupFilter}
            onChange={(e) => setAccGroupFilter(e.target.value)}
          >
            <option value="all">全部账号分组（{accounts.length}）</option>
            {groupOptions.map(([gn, cnt]) => (
              <option key={gn} value={gn}>
                {gn}（{cnt}）
              </option>
            ))}
          </select>
          <select
            className="select"
            value={accStatusFilter}
            onChange={(e) => setAccStatusFilter(e.target.value as "all" | "online" | "offline" | "selected")}
          >
            <option value="all">全部状态（{accounts.length}）</option>
            <option value="online">仅在线（{onlineTotal}）</option>
            <option value="offline">仅离线（{offlineTotal}）</option>
            <option value="selected">仅已选（{pickedIds.length}）</option>
          </select>
        </div>

        {/* Summary & Quick Actions */}
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", fontSize: 12.5, color: "var(--ink-2)" }}>
            <span>
              已选 <strong className="mono">{pickedIds.length}</strong> 个执行账号
            </span>
            {pickedIds.length > 0 ? (
              <span style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
                （已选状态：
                <strong className="mono" style={{ color: pickedOnlineCount > 0 ? "var(--ok)" : "var(--ink-3)" }}>
                  {pickedOnlineCount} 在线
                </strong>
                {pickedIds.length - pickedOnlineCount > 0 && (
                  <>
                    {" · "}
                    <strong className="mono" style={{ color: "var(--ink-2)" }}>
                      {pickedIds.length - pickedOnlineCount} 离线
                    </strong>
                  </>
                )}
                ）
              </span>
            ) : (
              <span style={{ fontSize: 11.5, color: kind === "active_user_collect" ? "var(--warn)" : "var(--ink-3)" }}>
                {kind === "active_user_collect"
                  ? "（必选：启动前需至少勾选 1 个执行账号并确保在线）"
                  : "（不选则自动从所属分组选用实时在线账号）"}
              </span>
            )}
            {(accGroupFilter !== "all" || accStatusFilter !== "all" || q) && (
              <span style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
                · 当前匹配 {filteredAccounts.length} 个
              </span>
            )}
          </div>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {pickedOfflineReady.length > 0 && (
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={accBulkConnecting}
                title="将已选中但当前处于离线状态的账号批量连接上线"
                onClick={() => void handleOnlineSelectedAccounts(pickedOfflineReady)}
              >
                {accBulkConnecting ? "批量上线中..." : `上线离线已选 (${pickedOfflineReady.length})`}
              </button>
            )}
            <button
              type="button"
              className="btn btn-sm"
              disabled={filteredAccounts.length === 0}
              onClick={() => {
                const merged = Array.from(new Set([...pickedIds, ...filteredAccounts.map((a) => a.id)]));
                setField("account_ids", merged);
              }}
            >
              全选当前结果
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setField("account_ids", accounts.filter((a) => isAccountOnline(a)).map((a) => a.id))}
            >
              全选在线号
            </button>
            <button type="button" className="btn btn-sm btn-ghost" onClick={() => setField("account_ids", [])}>
              清空
            </button>
          </div>
        </div>

        {/* Account List */}
        <div style={{ maxHeight: 320, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 8 }}>
          {filteredAccounts.length === 0 ? (
            <div style={{ padding: "28px 14px", textAlign: "center", fontSize: 12.5, color: "var(--ink-3)" }}>
              {accountsLoading ? "正在加载全部账号..." : "没有匹配条件的账号"}
              {(accGroupFilter !== "all" || accStatusFilter !== "all" || q) && (
                <div style={{ marginTop: 8 }}>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      setAccGroupFilter("all");
                      setAccStatusFilter("all");
                      setAccSearch("");
                    }}
                  >
                    重置筛选条件
                  </button>
                </div>
              )}
            </div>
          ) : (
            filteredAccounts.map((a) => {
              const on = pickedSet.has(a.id);
              const online = isAccountOnline(a);
              const busy = Boolean(accBusyIds[a.id]);
              const fb = accConnectFeedback[a.id];
              const handleText = a.handle && a.handle !== a.display_name ? a.handle : "";
              const actionOpen = accActionPanel?.accId === a.id ? accActionPanel.mode : null;
              const actionBusy = accActionBusyId === a.id;
              return (
                <div
                  key={a.id}
                  style={{
                    borderBottom: "1px solid var(--border)",
                    borderLeft: on ? "3px solid var(--brand)" : "3px solid transparent",
                    background: on ? "var(--brand-tint)" : undefined,
                  }}
                >
                  <div
                    onClick={() => toggleAccountId(a.id)}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 8,
                      padding: "8px 10px",
                      cursor: "pointer",
                      fontSize: 12,
                      flexWrap: isMobile ? "wrap" : "nowrap",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "flex-start", gap: 8, minWidth: 0, flex: 1 }}>
                      <input
                        className="chk"
                        type="checkbox"
                        checked={on}
                        onClick={(e) => e.stopPropagation()}
                        onChange={() => toggleAccountId(a.id)}
                        style={{ marginTop: 2 }}
                      />
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                          {on && (
                            <span className="pill brand" style={{ height: 18, fontSize: 10, padding: "0 6px" }}>
                              已选
                            </span>
                          )}
                          <strong style={{ wordBreak: "break-word" }}>{a.display_name}</strong>
                          {handleText && (
                            <span className="mono" style={{ fontSize: 11.5, color: "var(--brand)" }}>
                              {handleText}
                            </span>
                          )}
                          <span className="mono" style={{ color: "var(--ink-3)", fontSize: 11.5 }}>
                            {a.phone}
                          </span>
                          {a.risk_code && (
                            <span className="pill danger" style={{ height: 18, fontSize: 10.5 }} title={a.risk_reason || a.risk_code}>
                              ⚠ {a.risk_code}
                            </span>
                          )}
                        </div>
                        <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 2, display: "flex", gap: 6, flexWrap: "wrap" }}>
                          <span>{a.group_name || "默认分组"}</span>
                          <span>· {a.joined_group_count} 群</span>
                          {a.proxy_label && <span>· {a.proxy_label}</span>}
                        </div>
                        {fb && (
                          <div
                            style={{
                              fontSize: 11,
                              marginTop: 3,
                              color: fb.ok ? "var(--ok)" : "var(--danger)",
                              wordBreak: "break-word",
                            }}
                          >
                            {fb.ok ? "✓ " : "✗ "}
                            {fb.text}
                          </div>
                        )}
                      </div>
                    </div>
                    <div
                      style={{ display: "flex", alignItems: "center", gap: 5, flexShrink: 0, flexWrap: "wrap" }}
                      onClick={(e) => e.stopPropagation()}
                    >
                      <span className={`pill ${online ? "ok" : ""}`} style={{ height: 22, fontSize: 11 }}>
                        {online ? "● 在线" : "离线"}
                      </span>
                      {!a.has_encrypted_session ? (
                        <span className="pill warn" style={{ height: 22, fontSize: 11 }} title="无加密会话文件">
                          无会话
                        </span>
                      ) : (
                        <>
                          {isMonitorFwd && (
                            <>
                              <button
                                type="button"
                                className={`btn btn-sm ${actionOpen === "contact" ? "btn-primary" : ""}`}
                                style={{ height: 26, padding: "0 7px", fontSize: 11 }}
                                title="用该账号添加目标用户为联系人"
                                onClick={() => {
                                  if (actionOpen === "contact") {
                                    setAccActionPanel(null);
                                  } else {
                                    setAccActionPanel({ accId: a.id, mode: "contact" });
                                    setAccActionInput(fwdTargetsList[0] || "");
                                  }
                                }}
                              >
                                + 联系人
                              </button>
                              <button
                                type="button"
                                className={`btn btn-sm ${actionOpen === "join" ? "btn-primary" : ""}`}
                                style={{ height: 26, padding: "0 7px", fontSize: 11 }}
                                title="用该账号加入目标群或订阅频道"
                                onClick={() => {
                                  if (actionOpen === "join") {
                                    setAccActionPanel(null);
                                  } else {
                                    setAccActionPanel({ accId: a.id, mode: "join" });
                                    setAccActionInput(fwdTargetsList[0] || "");
                                  }
                                }}
                              >
                                + 加群/频道
                              </button>
                            </>
                          )}
                          <button
                            type="button"
                            className={`btn btn-sm ${online ? "" : "btn-primary"}`}
                            disabled={busy || accBulkConnecting}
                            style={{ minWidth: 54, height: 26, padding: "0 8px", fontSize: 11.5 }}
                            onClick={() => void handleToggleSingleAccountOnline(a)}
                          >
                            {busy ? (online ? "断开中..." : "上线中...") : online ? "下线" : "上线"}
                          </button>
                        </>
                      )}
                    </div>
                  </div>

                  {/* Inline Quick Action Strip (+ Contact / + Join Group or Channel) — only for monitor forward mode */}
                  {isMonitorFwd && actionOpen && (
                    <div
                      onClick={(e) => e.stopPropagation()}
                      style={{
                        margin: "0 10px 8px 32px",
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: "var(--surface-1)",
                        border: "1px solid var(--border)",
                        display: "grid",
                        gap: 6,
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 11.5 }}>
                        <strong style={{ color: "var(--ink-1)" }}>
                          {actionOpen === "contact"
                            ? `为 ${a.handle || a.display_name} 添加 Telegram 联系人`
                            : `用 ${a.handle || a.display_name} 加入群组 / 订阅频道`}
                        </strong>
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          style={{ height: 20, padding: "0 5px", fontSize: 11 }}
                          onClick={() => setAccActionPanel(null)}
                        >
                          取消
                        </button>
                      </div>
                      {fwdTargetsList.length > 0 && (
                        <div style={{ display: "flex", gap: 5, flexWrap: "wrap", alignItems: "center", fontSize: 11 }}>
                          <span style={{ color: "var(--ink-3)" }}>快速填入转发目标：</span>
                          {fwdTargetsList.map((ft) => (
                            <button
                              key={ft}
                              type="button"
                              className="pill brand mono"
                              style={{ height: 20, fontSize: 10.5, cursor: "pointer", border: "none" }}
                              onClick={() => setAccActionInput(ft)}
                            >
                              {ft}
                            </button>
                          ))}
                        </div>
                      )}
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        <input
                          className="input mono"
                          style={{ flex: 1, minWidth: 180, height: 30, fontSize: 12 }}
                          value={accActionInput}
                          onChange={(e) => setAccActionInput(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              void handleAccountQuickAction(a.id, a.handle || a.display_name, actionOpen, accActionInput);
                            }
                          }}
                          placeholder={
                            actionOpen === "contact"
                              ? "输入 @用户名 / https://t.me/username / +手机号"
                              : "输入 @群或频道名 / https://t.me/... / +邀请链接"
                          }
                        />
                        <button
                          type="button"
                          className="btn btn-sm btn-primary"
                          disabled={actionBusy}
                          style={{ height: 30, padding: "0 12px" }}
                          onClick={() =>
                            void handleAccountQuickAction(a.id, a.handle || a.display_name, actionOpen, accActionInput)
                          }
                        >
                          {actionBusy ? "执行中..." : actionOpen === "contact" ? "确认添加联系人" : "确认加入/订阅"}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>
    );
  };

  const copyText = useCallback(
    async (text: string, label: string) => {
      const val = String(text || "").trim();
      if (!val) return;
      try {
        if (navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(val);
        } else {
          const ta = document.createElement("textarea");
          ta.value = val;
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.select();
          document.execCommand("copy");
          document.body.removeChild(ta);
        }
        notify(`已复制${label}：${val}`, "ok");
      } catch {
        notify(`复制${label}失败，请手动复制`, "warn");
      }
    },
    [notify],
  );

  const buildTelegramMessageUrl = (targetRef: string | undefined, messageId: unknown, metaUrl?: string, tgChatId?: string): string => {
    const direct = String(metaUrl || "").trim();
    if (direct) return direct;
    const mid = String(messageId ?? "").trim();
    if (!mid) return "";
    let ref = String(targetRef || "").trim();
    ref = ref.replace(/^https?:\/\/(?:t|telegram)\.me\//i, "").replace(/^(?:t|telegram)\.me\//i, "");
    ref = ref.replace(/^@+/, "").replace(/\/+$/, "");
    if (ref && !ref.startsWith("+") && !ref.startsWith("joinchat/") && !ref.startsWith("c/") && !ref.startsWith("tg://") && !ref.includes("/") && !/^-?\d+$/.test(ref)) {
      return `https://t.me/${ref}/${encodeURIComponent(mid)}`;
    }
    const cidRaw = String(tgChatId || "").trim();
    if (cidRaw) {
      const internal = cidRaw.startsWith("-100") ? cidRaw.slice(4) : cidRaw.replace(/^-/, "");
      if (/^\d+$/.test(internal)) return `https://t.me/c/${internal}/${encodeURIComponent(mid)}`;
    }
    return "";
  };

  const renderRecordsTab = () => {
    const filtered = records.filter((r) => recActionFilter === "all" || r.keyword_or_action === recActionFilter);
    const metrics = (detail?.metrics || editTask?.metrics || {}) as Record<string, any>;
    const total = Number(metrics.total ?? metrics.groups_total ?? (cfg.targets || []).length ?? 0);
    const done = Number(metrics.done ?? 0);
    const confirmed = Number(metrics.confirmed ?? recByStatus.confirmed ?? 0);
    const failed = Number(metrics.failed ?? recByStatus.failed ?? 0);
    const skipped = Number(metrics.skipped ?? recByStatus.skipped ?? 0);
    const autoAccSwitches = Number(metrics.auto_account_switches ?? 0);
    const autoNetSwitches = Number(metrics.auto_network_switches ?? 0);
    const photoFallbacks = Number(metrics.photo_text_fallbacks ?? 0);
    const activeConcurrency = Number(metrics.active_concurrency ?? 0);
    const cfgBatchSize = Number(metrics.batch_size ?? cfg.asset_group_message_config?.batch_size ?? 0);
    const batchIdx = Number(metrics.batch_index ?? 0);
    const batchTotal = Number(metrics.batch_total ?? 0);
    const runningRecs = Number(recByStatus.running ?? 0);
    const processed = Math.max(Number(metrics.processed ?? 0), done + failed + skipped);
    const pct = total > 0 ? Math.min(100, Math.round((processed / total) * 100)) : 0;
    const liveMessage = String(metrics.live_message || "").trim();
    const isRunning = liveStatus === "running";

    // Parse next_run_at for live second-by-second countdown
    const nextRunRaw = String(metrics.next_run_at || "").trim();
    const nextTargetName = String(metrics.next_target || "").trim();
    const waitReason = String(metrics.wait_reason || "").trim();
    let nextRunRemainSec = 0;
    let nextRunClock = "";
    if (isRunning && nextRunRaw) {
      const normalizedIso = /[zZ]$|[+-]\d\d:\d\d$/.test(nextRunRaw) ? nextRunRaw : `${nextRunRaw}Z`;
      const targetMs = Date.parse(normalizedIso);
      if (!Number.isNaN(targetMs)) {
        nextRunRemainSec = Math.max(0, Math.ceil((targetMs - nowTs) / 1000));
        const d = new Date(targetMs);
        nextRunClock = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
      }
    }
    const fmtCountdown = (sec: number) => {
      const m = Math.floor(sec / 60);
      const s = sec % 60;
      return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
    };

    const isMonitor = kind === "monitor";
    const isBulkJoin = kind === "bulk_join_groups";
    const isBulkInvite = kind === "bulk_invite";
    const isCollect = kind === "active_user_collect";
    const isNurture = kind === "account_nurture";
    const collectScheduleMode = String(cfg.active_user_collect_config?.schedule_mode || "continuous");
    const collectIsContinuous = isCollect && collectScheduleMode !== "once";
    const isMonitorFwd = isMonitor && cfg.behavior_mode === "forward";
    const manualVerifyCnt = Number(metrics.manual_verify ?? recByStatus.manual_verify ?? 0);
    const pendingApproval = Number(metrics.pending_approval ?? recByStatus.pending_review ?? 0);
    const successLabel = isMonitor ? (isMonitorFwd ? "已转发" : "已私聊") : isBulkJoin ? "已加群" : isBulkInvite ? "已邀请" : isCollect ? "已采集" : isNurture ? "动作成功" : "已发送";
    const skippedLabel = isMonitor ? "AI过滤/跳过" : isBulkJoin ? "已在群/跳过" : isBulkInvite ? "隐私跳过" : "已跳过";
    const pendingLabel = isBulkJoin ? "待群主审核" : "待审核";

    const monCovered = Number(metrics.covered_groups ?? (cfg.targets || []).length ?? 0);
    const monResolved = Number(metrics.resolved_groups ?? 0);
    const monUnreachable = Number(metrics.unreachable_groups ?? 0);
    const monScanned = Number(metrics.scanned_messages ?? 0);
    const monRounds = Number(metrics.poll_rounds ?? 0);
    const monHits = Number(metrics.hits ?? 0);
    const monAiFiltered = Number(metrics.ai_filtered ?? 0);
    const monDelivered = isMonitorFwd ? Number(metrics.forward_count ?? 0) : Number(metrics.dm_count ?? 0);
    const monActiveAccs: string[] = Array.isArray(metrics.active_accounts) ? metrics.active_accounts.map(String) : [];
    const monElapsed = String(metrics.active_hours || (isRunning ? "运行中" : "未启动"));

    const statusBadge = (st: string): { label: string; cls: string } => {
      if (st === "running") return { label: isBulkJoin ? "加群中" : "进行中", cls: "brand" };
      if (st === "manual_verify") return { label: "待人工验证", cls: "ai" };
      if (st === "confirmed") return { label: isBulkJoin ? "已加群" : "已确认", cls: "ok" };
      if (st === "success") return { label: successLabel, cls: "ok" };
      if (st === "skipped") return { label: skippedLabel, cls: "warn" };
      if (st === "failed") return { label: isBulkJoin ? "加群失败" : "失败", cls: "danger" };
      if (st === "pending_review") return { label: pendingLabel, cls: "warn" };
      return { label: st, cls: "" };
    };

    const segTotal = Math.max(1, total);
    const donePct = Math.min(100, (done / segTotal) * 100);
    const manualPct = isBulkJoin ? Math.min(Math.max(0, 100 - donePct), (manualVerifyCnt / segTotal) * 100) : 0;
    const warnCnt = skipped + (isBulkJoin ? pendingApproval : 0);
    const warnPct = Math.min(Math.max(0, 100 - donePct - manualPct), (warnCnt / segTotal) * 100);
    const failPct = Math.min(Math.max(0, 100 - donePct - manualPct - warnPct), (failed / segTotal) * 100);
    const runPct = isRunning
      ? Math.min(Math.max(0, 100 - donePct - manualPct - warnPct - failPct), Math.max(runningRecs > 0 ? (runningRecs / segTotal) * 100 : processed === 0 ? 4 : 0, 0))
      : 0;
    const remainCnt = Math.max(0, total - processed);
    const effBatchSize = Number(metrics.batch_size ?? (isBulkJoin || isBulkInvite ? cfg.max_concurrent_accounts : cfg.asset_group_message_config?.batch_size) ?? 0);

    // Unified interactive status chips: serve BOTH as progress-bar legend AND click-to-filter!
    const statusLegend: Array<{ filterKey: string | null; color: string; label: string; count: number; desc: string }> = isMonitor
      ? [
          { filterKey: "all", color: "#0f6cbd", label: "全部命中", count: allRecordsCount, desc: "查看全部关键词命中与拦截记录" },
          { filterKey: "success", color: "#10b981", label: successLabel, count: Number(recByStatus.success ?? monDelivered), desc: isMonitorFwd ? "已成功转发到目标频道/账号（点击筛选）" : "已成功发送私聊（点击筛选）" },
          { filterKey: "skipped", color: "#f59e0b", label: "AI过滤/跳过", count: Number(recByStatus.skipped ?? monAiFiltered), desc: "被 AI 意向过滤规则拦截或按频控跳过（点击筛选）" },
          { filterKey: "failed", color: "#ef4444", label: "执行失败", count: Number(recByStatus.failed ?? 0), desc: "转发目标不可达、AI 调用异常或账号受限（点击筛选）" },
        ]
      : isBulkJoin
      ? [
          { filterKey: "all", color: "#0f6cbd", label: "全部", count: allRecordsCount, desc: "查看全部执行记录" },
          { filterKey: "success", color: "#10b981", label: "已加群", count: done, desc: "新加入成功并自动写入群资产（点击筛选）" },
          { filterKey: "manual_verify", color: "#8b5cf6", label: "待人工验证", count: manualVerifyCnt, desc: "进群后触发验证提示，已推入「实时会话」等你人工处理（点击筛选）" },
          { filterKey: "pending_review", color: "#f59e0b", label: "待群主审核", count: pendingApproval, desc: "已提交入群申请，等待群主通过（点击筛选）" },
          { filterKey: "skipped", color: "#eab308", label: "已在群/跳过", count: skipped, desc: "已达目标覆盖或无更多未入群账号（点击筛选）" },
          { filterKey: "failed", color: "#ef4444", label: "失败", count: failed, desc: "链接失效、频控冷却或账号受限（点击筛选）" },
          ...(runningRecs > 0 || recStatusFilter === "running"
            ? [{ filterKey: "running", color: "#2563eb", label: "进行中", count: runningRecs, desc: "正在调配账号上线并执行加群（点击筛选）" }]
            : []),
          { filterKey: null, color: "#94a3b8", label: "待处理", count: remainCnt, desc: "队列中尚未轮到的目标群" },
        ]
      : isCollect
      ? [
          { filterKey: "all", color: "#0f6cbd", label: "全部", count: allRecordsCount, desc: "查看全部采集与跳过记录" },
          { filterKey: "success", color: "#10b981", label: "已采集", count: Number(recByStatus.success ?? done), desc: "已成功筛选并写入客户/联系人池的用户（点击筛选）" },
          { filterKey: "skipped", color: "#f59e0b", label: "已跳过", count: Number(recByStatus.skipped ?? 0), desc: "广播频道、重复用户或不满足筛选条件的跳过记录（点击筛选）" },
          { filterKey: "failed", color: "#ef4444", label: "失败", count: Number(recByStatus.failed ?? failed), desc: "目标群不可访问或账号拉取失败（点击筛选）" },
        ]
      : isNurture
      ? [
          { filterKey: "all", color: "#0f6cbd", label: "全部", count: allRecordsCount, desc: "查看全部养号行为记录" },
          { filterKey: "success", color: "#10b981", label: "动作成功", count: Number(recByStatus.success ?? metrics.hits ?? 0), desc: "已成功完成的阅读、点赞、发言、回复与加群动作（点击筛选）" },
          { filterKey: "failed", color: "#ef4444", label: "异常/跳过", count: Number(recByStatus.failed ?? metrics.failed ?? 0), desc: "遇禁言群、频控或网络异常的记录（点击筛选）" },
        ]
      : [
          { filterKey: "all", color: "#0f6cbd", label: "全部", count: allRecordsCount, desc: "查看全部执行记录" },
          ...(Number(recByStatus.confirmed ?? 0) > 0 || recStatusFilter === "confirmed"
            ? [{ filterKey: "confirmed", color: "#059669", label: "已确认", count: Number(recByStatus.confirmed ?? 0), desc: "送达后二次核验消息仍在群内（点击筛选）" }]
            : []),
          { filterKey: "success", color: "#10b981", label: successLabel, count: Number(recByStatus.success ?? 0), desc: "已成功投递至目标（点击筛选）" },
          { filterKey: "skipped", color: "#f59e0b", label: skippedLabel, count: Number(recByStatus.skipped ?? skipped), desc: "无可用持有号或按风控规则跳过（点击筛选）" },
          { filterKey: "failed", color: "#ef4444", label: "失败", count: Number(recByStatus.failed ?? failed), desc: "群禁言/受限、账号频控或网络故障（点击筛选）" },
          ...(runningRecs > 0 || recStatusFilter === "running"
            ? [{ filterKey: "running", color: "#2563eb", label: "进行中", count: runningRecs, desc: "正在调配上线、发送或送达核验（点击筛选）" }]
            : []),
          ...(Number(recByStatus.pending_review ?? 0) > 0 || recStatusFilter === "pending_review"
            ? [{ filterKey: "pending_review", color: "#d97706", label: "待审核", count: Number(recByStatus.pending_review ?? 0), desc: "等待审核确认（点击筛选）" }]
            : []),
          { filterKey: null, color: "#94a3b8", label: "待处理", count: remainCnt, desc: "队列中尚未执行的目标" },
        ];

    if (isMonitor) {
      const lenFiltered = Number(metrics.length_filtered ?? 0);
      const monAccLabel = monActiveAccs.length > 0 ? monActiveAccs.join("、") : `已选 ${(cfg.account_ids || []).length} 个执行号`;
      const filterTabs: Array<{ key: string; label: string; count: number }> = [
        { key: "all", label: "全部", count: allRecordsCount },
        { key: "success", label: successLabel, count: Number(recByStatus.success ?? monDelivered) },
        { key: "skipped", label: "已过滤/跳过", count: Number(recByStatus.skipped ?? (monAiFiltered + lenFiltered)) },
        { key: "failed", label: "失败", count: Number(recByStatus.failed ?? 0) },
      ];
      const statCellStyle: React.CSSProperties = {
        padding: "10px 12px",
        borderRadius: 8,
        background: "var(--surface-1)",
        border: "1px solid var(--border)",
        display: "grid",
        gap: 3,
        minWidth: 0,
      };
      return (
        <div style={{ display: "grid", gap: 12 }}>
          {/* Clean Monitor Overview Card (4-col KPI grid, zero pill soup) */}
          <div
            style={{
              padding: "12px 14px",
              borderRadius: 10,
              border: isRunning ? "1px solid rgba(16,185,129,0.32)" : "1px solid var(--border)",
              background: isRunning ? "rgba(16,185,129,0.035)" : "var(--surface-2)",
              display: "grid",
              gap: 10,
            }}
          >
            {/* Header row */}
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flex: 1 }}>
                <span
                  style={{
                    width: 8,
                    height: 8,
                    borderRadius: 99,
                    background: isRunning ? "#10b981" : liveStatus === "paused" ? "#f59e0b" : "#94a3b8",
                    boxShadow: isRunning ? "0 0 0 3px rgba(16,185,129,0.18)" : undefined,
                    flexShrink: 0,
                  }}
                />
                <strong style={{ fontSize: 13, color: "var(--ink-1)", flexShrink: 0 }}>
                  {isRunning ? "持续监听中" : liveStatus === "paused" ? "监控已暂停" : "草稿未启动"}
                </strong>
                <span
                  style={{
                    fontSize: 12,
                    color: "var(--ink-2)",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}
                  title={liveMessage || undefined}
                >
                  {liveMessage ||
                    (isRunning
                      ? `正在持续监控 ${monCovered} 个目标群，触发关键词后自动${isMonitorFwd ? "转发" : "私聊"}`
                      : "点击右上角「启动任务」开启持续监控")}
                </span>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 11.5, color: "var(--ink-3)", flexShrink: 0 }}>
                {isRunning && nextRunRemainSec > 0 && (
                  <span className="mono" style={{ color: "var(--brand)", fontWeight: 600 }}>
                    下轮 {fmtCountdown(nextRunRemainSec)}
                  </span>
                )}
                {isRunning && <span style={{ color: "var(--brand)" }}>● 实时同步</span>}
                <span className="mono">运行 {monElapsed}</span>
              </div>
            </div>

            {/* 4-column structured KPI stat grid */}
            <div
              style={{
                display: "grid",
                gridTemplateColumns: isMobile ? "repeat(2, minmax(0, 1fr))" : "repeat(4, minmax(0, 1fr))",
                gap: 8,
              }}
            >
              <div style={statCellStyle} title={monUnreachable > 0 ? `${monUnreachable} 个群不可访问或未加入` : "可访问群 / 目标群总数"}>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>覆盖监听群</span>
                <div className="mono" style={{ fontSize: 18, fontWeight: 700, color: "var(--ink-1)", lineHeight: 1.2 }}>
                  {monResolved > 0 ? monResolved : monCovered}
                  {monResolved > 0 && (
                    <span style={{ fontSize: 12, fontWeight: 500, color: "var(--ink-3)" }}> / {monCovered}</span>
                  )}
                </div>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>
                  {monRounds > 0 ? `免加群第 ${monRounds} 轮` : "免加群持续轮询"}
                </span>
              </div>

              <div style={statCellStyle}>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>已扫描消息</span>
                <div className="mono" style={{ fontSize: 18, fontWeight: 700, color: "var(--ink-1)", lineHeight: 1.2 }}>
                  {monScanned}
                </div>
                <span style={{ fontSize: 11, color: lenFiltered > 0 ? "var(--ink-2)" : "var(--ink-3)" }}>
                  {lenFiltered > 0 ? `字数过滤 ${lenFiltered} 条广告` : `字数上限 ${Number(cfg.max_message_length || 0) > 0 ? `≤${Number(cfg.max_message_length)}字` : "不限"}`}
                </span>
              </div>

              <div style={statCellStyle}>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>关键词命中</span>
                <div
                  className="mono"
                  style={{ fontSize: 18, fontWeight: 700, color: monHits > 0 ? "var(--brand)" : "var(--ink-1)", lineHeight: 1.2 }}
                >
                  {monHits}
                </div>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>
                  {cfg.ai_intent_enabled ? `AI 意向拦截 ${monAiFiltered} 条` : "未开启 AI 过滤"}
                </span>
              </div>

              <div style={statCellStyle} title={monAccLabel}>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>{isMonitorFwd ? "已转发消息" : "已触达私聊"}</span>
                <div
                  className="mono"
                  style={{ fontSize: 18, fontWeight: 700, color: monDelivered > 0 ? "var(--ok)" : "var(--ink-1)", lineHeight: 1.2 }}
                >
                  {monDelivered}
                </div>
                <span
                  style={{
                    fontSize: 11,
                    color: "var(--ink-3)",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}
                >
                  {monAccLabel}
                </span>
              </div>
            </div>
          </div>

          {/* Clean Segmented Filter Bar + Actions */}
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <div
              style={{
                display: "inline-flex",
                gap: 2,
                padding: 3,
                borderRadius: 8,
                background: "var(--surface-2)",
                border: "1px solid var(--border)",
              }}
            >
              {filterTabs.map((ft) => {
                const active = recStatusFilter === ft.key;
                return (
                  <button
                    key={ft.key}
                    type="button"
                    onClick={() => setRecStatusFilter(ft.key)}
                    style={{
                      height: 26,
                      padding: "0 10px",
                      borderRadius: 6,
                      border: "none",
                      fontSize: 12,
                      fontWeight: active ? 600 : 500,
                      background: active ? "var(--surface-1)" : "transparent",
                      color: active ? "var(--ink-1)" : "var(--ink-3)",
                      boxShadow: active ? "0 1px 2px rgba(15,23,42,0.08)" : "none",
                      cursor: "pointer",
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 5,
                    }}
                  >
                    <span>{ft.label}</span>
                    <span className="mono" style={{ fontSize: 11, opacity: active ? 0.85 : 0.7 }}>
                      {ft.count}
                    </span>
                  </button>
                );
              })}
            </div>
            <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
              <button
                type="button"
                className="btn btn-sm"
                style={{ height: 28, padding: "0 10px", fontSize: 12 }}
                onClick={() => void loadRuntimeData(false)}
              >
                {recLoading ? "刷新中..." : "刷新"}
              </button>
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                style={{ height: 28, padding: "0 10px", fontSize: 12, color: "var(--danger)" }}
                onClick={() => handleClearRecords()}
              >
                清空记录
              </button>
            </div>
          </div>

          {/* Records List */}
          <div style={{ maxHeight: 360, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 10, background: "var(--surface-1)" }}>
            {filtered.length === 0 ? (
              <div style={{ padding: "40px 18px", textAlign: "center", display: "grid", gap: 6, justifyItems: "center" }}>
                <div style={{ width: 34, height: 34, borderRadius: 10, background: "var(--surface-2)", display: "grid", placeItems: "center", color: "var(--ink-3)" }}>
                  <Icon name="radar" size={16} />
                </div>
                <div style={{ fontSize: 13, fontWeight: 500, color: "var(--ink-2)" }}>
                  {isRunning ? "正在持续监听中，等待关键词命中" : "暂无命中记录"}
                </div>
                <div style={{ fontSize: 12, color: "var(--ink-3)" }}>
                  {isRunning
                    ? `已扫描 ${monScanned} 条消息${lenFiltered > 0 ? `，已自动过滤 ${lenFiltered} 条超长广告` : ""}，触发关键词后将实时展示在此`
                    : "启动监控后，命中关键词与被 AI 拦截的消息将按时间倒序展示在此"}
                </div>
              </div>
            ) : (
              filtered.map((r) => {
                const sb = statusBadge(r.status);
                const recMeta = (r.meta || {}) as Record<string, any>;
                const followupTag = String(recMeta.followup || "").trim();
                const msgId = recMeta.message_id != null && String(recMeta.message_id).trim() ? String(recMeta.message_id).trim() : "";
                const msgUrl = buildTelegramMessageUrl(r.target_ref, msgId, String(recMeta.message_url || ""), String(recMeta.tg_chat_id || ""));
                return (
                  <div
                    key={r.id}
                    style={{
                      padding: "10px 13px",
                      borderBottom: "1px solid var(--border)",
                      display: "grid",
                      gap: 5,
                      fontSize: 12,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0, flex: 1 }}>
                        <span className={`pill ${sb.cls}`} style={{ height: 20, fontSize: 11, flexShrink: 0 }}>{sb.label}</span>
                        <strong style={{ color: "var(--ink-1)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                          {r.target_name || r.target_ref}
                        </strong>
                        {r.keyword_or_action && (
                          <span className="pill brand" style={{ height: 19, fontSize: 10.5, flexShrink: 0 }}>
                            {r.keyword_or_action}
                          </span>
                        )}
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
                        {msgUrl && (
                          <a
                            href={msgUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="btn btn-sm btn-ghost"
                            style={{ height: 21, padding: "0 6px", fontSize: 11 }}
                          >
                            查看原消息
                          </a>
                        )}
                        <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>{formatShortTime(r.created_at)}</span>
                      </div>
                    </div>
                    {r.content && (
                      <div style={{ fontSize: 12, color: "var(--ink-2)", lineHeight: 1.5, wordBreak: "break-word" }}>
                        {r.content}
                      </div>
                    )}
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 11, color: "var(--ink-3)" }}>
                      {r.account_handle && <span className="mono">执行号 {r.account_handle}</span>}
                      {followupTag && <span>· {followupTag}</span>}
                      {r.error_message && <span style={{ color: r.status === "failed" ? "var(--danger)" : "var(--warn)" }}>· {r.error_message}</span>}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      );
    }

    return (
      <div style={{ display: "grid", gap: 10 }}>
        {/* Live Progress Monitor Card */}
        <div
          style={{
            padding: "11px 13px",
            borderRadius: 10,
            border: isRunning ? "1px solid rgba(37,99,235,0.28)" : "1px solid var(--border)",
            background: isRunning ? "rgba(37,99,235,0.04)" : "var(--surface-2)",
            display: "grid",
            gap: 8,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flex: 1 }}>
              <span className={`pill ${isRunning ? "ok" : liveStatus === "completed" ? "brand" : liveStatus === "paused" ? "warn" : ""}`} style={{ height: 22, flexShrink: 0 }}>
                <i className="dot" />
                {isMonitor
                  ? isRunning ? "持续监听中" : liveStatus === "paused" ? "监控已暂停" : "草稿"
                  : isCollect
                    ? isRunning ? (collectIsContinuous ? "持续采集中" : "采集中") : liveStatus === "completed" ? "已完成" : liveStatus === "paused" ? "采集已暂停" : "草稿"
                    : isRunning ? "执行中" : liveStatus === "completed" ? "已完成" : liveStatus === "paused" ? "已暂停" : "草稿"}
              </span>
              <span style={{ fontSize: 12.5, fontWeight: 500, color: "var(--ink-1)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={liveMessage || undefined}>
                {liveMessage ||
                  (isMonitor
                    ? isRunning
                      ? `正在持续监控 ${monCovered} 个目标群，命中关键词后将自动${isMonitorFwd ? "转发" : "私聊"}...`
                      : "点击右上角「启动任务」开启 7×24h 持续监控"
                    : isCollect
                      ? isRunning
                        ? `正在从 ${(cfg.targets || []).length} 个目标群持续采集活跃用户...`
                        : "点击右上角「启动任务」开启采集"
                      : isRunning
                        ? "正在初始化任务并按需调配账号上线..."
                        : "点击右上角「启动任务」开始执行并实时查看进度")}
              </span>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0, fontSize: 11.5 }}>
              {isRunning && (
                <span className="mono" style={{ color: "var(--brand)", fontWeight: 500 }}>
                  ● 实时同步 (2s)
                </span>
              )}
              {isMonitor || isCollect ? (
                <span className="pill" style={{ height: 20, fontSize: 11 }}>
                  已运行 {monElapsed}
                </span>
              ) : (
                total > 0 && (
                  <span className="mono" style={{ fontWeight: 600, color: "var(--ink-1)" }}>
                    {processed} / {total} ({pct}%)
                  </span>
                )
              )}
            </div>
          </div>

          {/* Continuous Telemetry Strip (NO fake progress bar for monitor / active_user_collect) vs Batch Multi-segment Progress Bar */}
          {isMonitor ? (
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", fontSize: 11.5, color: "var(--ink-2)" }}>
              <span className="pill" style={{ height: 22, fontSize: 11 }} title={monUnreachable > 0 ? `${monUnreachable} 个群不可访问或未加入` : "监控覆盖群数"}>
                监听群 <strong className="mono" style={{ marginLeft: 3 }}>{monResolved > 0 ? `${monResolved}/${monCovered}` : monCovered}</strong>
              </span>
              <span className="pill ok" style={{ height: 22, fontSize: 11 }} title={monActiveAccs.length ? `在线监控号：${monActiveAccs.join(", ")}` : undefined}>
                执行号 <strong className="mono" style={{ marginLeft: 3 }}>{monActiveAccs.length || (cfg.account_ids || []).length}</strong>
                {monActiveAccs.length > 0 ? <span style={{ marginLeft: 4, opacity: 0.85 }}>{monActiveAccs.slice(0, 2).join(", ")}{monActiveAccs.length > 2 ? "…" : ""}</span> : null}
              </span>
              {Boolean(cfg.skip_join_monitor) && (
                <span className="pill brand" style={{ height: 22, fontSize: 11 }}>
                  轮询 <strong className="mono" style={{ marginLeft: 3 }}>第 {monRounds} 轮</strong>
                </span>
              )}
              <span className="pill" style={{ height: 22, fontSize: 11 }}>
                已扫消息 <strong className="mono" style={{ marginLeft: 3 }}>{monScanned}</strong>
              </span>
              <span className="pill" style={{ height: 22, fontSize: 11 }}>
                关键词命中 <strong className="mono" style={{ marginLeft: 3, color: monHits > 0 ? "var(--brand)" : undefined }}>{monHits}</strong>
              </span>
              {Number(metrics.length_filtered ?? 0) > 0 && (
                <span className="pill" style={{ height: 22, fontSize: 11 }} title="超过最大字数限制的长文广告已直接跳过，不消耗 AI">
                  字数过滤 <strong className="mono" style={{ marginLeft: 3 }}>{Number(metrics.length_filtered)}</strong>
                </span>
              )}
              {Boolean(cfg.ai_intent_enabled) && (
                <span className="pill warn" style={{ height: 22, fontSize: 11 }}>
                  AI 拦截 <strong className="mono" style={{ marginLeft: 3 }}>{monAiFiltered}</strong>
                </span>
              )}
              <span className="pill ok" style={{ height: 22, fontSize: 11 }}>
                {isMonitorFwd ? "已转发" : "已私聊"} <strong className="mono" style={{ marginLeft: 3 }}>{monDelivered}</strong>
              </span>
            </div>
          ) : isCollect ? (
            <div
              style={{
                display: "grid",
                gridTemplateColumns: isMobile ? "repeat(2, minmax(0, 1fr))" : "repeat(4, minmax(0, 1fr))",
                gap: 8,
              }}
            >
              <div style={{ padding: "8px 10px", borderRadius: 8, background: "var(--surface-1)", border: "1px solid var(--border)", display: "grid", gap: 2 }}>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>目标群 / 轮次</span>
                <div className="mono" style={{ fontSize: 16, fontWeight: 700, color: "var(--ink-1)" }}>
                  {Number(metrics.groups_total ?? (cfg.targets || []).length)} <span style={{ fontSize: 11.5, fontWeight: 500, color: "var(--ink-3)" }}>群</span>
                </div>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>
                  {monRounds > 0 ? `已完成第 ${monRounds} 轮` : collectScheduleMode === "once" ? "单次采集" : "持续增量轮询"}
                </span>
              </div>
              <div style={{ padding: "8px 10px", borderRadius: 8, background: "var(--surface-1)", border: "1px solid var(--border)", display: "grid", gap: 2 }}>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>累计入池用户</span>
                <div className="mono" style={{ fontSize: 16, fontWeight: 700, color: done > 0 ? "var(--ok)" : "var(--ink-1)" }}>
                  {done} <span style={{ fontSize: 11.5, fontWeight: 500, color: "var(--ink-3)" }}>人</span>
                </div>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>
                  {Number(cfg.active_user_collect_config?.max_users_total || 0) > 0
                    ? `任务上限 ${Number(cfg.active_user_collect_config?.max_users_total)} 人`
                    : `单群单轮 ≤${Number(cfg.active_user_collect_config?.max_users_per_group_per_run || 200)} 人`}
                </span>
              </div>
              <div style={{ padding: "8px 10px", borderRadius: 8, background: "var(--surface-1)", border: "1px solid var(--border)", display: "grid", gap: 2 }}>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>过滤 / 跳过</span>
                <div className="mono" style={{ fontSize: 16, fontWeight: 700, color: "var(--ink-1)" }}>
                  {Math.max(skipped, Number(recByStatus.skipped ?? 0))}
                </div>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>去重、条件不符或频道</span>
              </div>
              <div
                style={{ padding: "8px 10px", borderRadius: 8, background: "var(--surface-1)", border: "1px solid var(--border)", display: "grid", gap: 2, minWidth: 0 }}
                title={monActiveAccs.join("、") || undefined}
              >
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>执行账号</span>
                <div className="mono" style={{ fontSize: 16, fontWeight: 700, color: "var(--ink-1)" }}>
                  {monActiveAccs.length || (cfg.account_ids || []).length} <span style={{ fontSize: 11.5, fontWeight: 500, color: "var(--ink-3)" }}>个</span>
                </div>
                <span style={{ fontSize: 11, color: "var(--ink-3)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {monActiveAccs.length > 0 ? monActiveAccs.join("、") : "按已选在线号轮换"}
                </span>
              </div>
            </div>
          ) : isNurture ? (
            <div
              style={{
                display: "grid",
                gridTemplateColumns: isMobile ? "repeat(2, minmax(0, 1fr))" : "repeat(4, minmax(0, 1fr))",
                gap: 8,
              }}
            >
              <div style={{ padding: "8px 10px", borderRadius: 8, background: "var(--surface-1)", border: "1px solid var(--border)", display: "grid", gap: 2 }}>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>轮次 / 当前批次</span>
                <div className="mono" style={{ fontSize: 15, fontWeight: 700, color: "var(--ink-1)" }}>
                  第 {Number(metrics.round ?? 0)} 轮 · {Number(metrics.batch_index ?? 0)}/{Number(metrics.batch_total ?? 0)} 批
                </div>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>
                  已运行 {String(metrics.active_hours || (isRunning ? "运行中" : "未启动"))}
                </span>
              </div>
              <div style={{ padding: "8px 10px", borderRadius: 8, background: "var(--surface-1)", border: "1px solid var(--border)", display: "grid", gap: 2 }}>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>当前在线 / 号池</span>
                <div className="mono" style={{ fontSize: 15, fontWeight: 700, color: Number(metrics.online_accounts ?? 0) > 0 ? "var(--ok)" : "var(--ink-1)" }}>
                  {Number(metrics.online_accounts ?? 0)} / {Number(metrics.pool_total ?? 0)} <span style={{ fontSize: 11, fontWeight: 500, color: "var(--ink-3)" }}>号</span>
                </div>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>
                  已养 {Number(metrics.nurtured_accounts ?? 0)} 号 · 跳过 {Number(metrics.skipped_accounts ?? 0)} 异常
                </span>
              </div>
              <div style={{ padding: "8px 10px", borderRadius: 8, background: "var(--surface-1)", border: "1px solid var(--border)", display: "grid", gap: 2 }}>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>阅读 / 表情点赞</span>
                <div className="mono" style={{ fontSize: 15, fontWeight: 700, color: "var(--brand)" }}>
                  {Number(metrics.reads ?? 0)} / {Number(metrics.reactions ?? 0)}
                </div>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>
                  累计互动总动作 {Number(metrics.hits ?? 0)} 次
                </span>
              </div>
              <div style={{ padding: "8px 10px", borderRadius: 8, background: "var(--surface-1)", border: "1px solid var(--border)", display: "grid", gap: 2 }}>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>发言 / 回复 / 加群</span>
                <div className="mono" style={{ fontSize: 15, fontWeight: 700, color: "var(--ink-1)" }}>
                  {Number(metrics.messages_sent ?? 0)} / {Number(metrics.replies_sent ?? 0)} / {Number(metrics.joins ?? 0)}
                </div>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>
                  自动换网 {Number(metrics.auto_network_switches ?? 0)} 次
                </span>
              </div>
            </div>
          ) : (
            total > 0 && (
              <div
                style={{
                  height: 8,
                  width: "100%",
                  borderRadius: 999,
                  background: "rgba(148,163,184,0.22)",
                  overflow: "hidden",
                  display: "flex",
                }}
                title={`进度 ${processed}/${total} (${pct}%)`}
              >
                {donePct > 0 && <div style={{ width: `${donePct}%`, background: "#10b981", transition: "width 0.35s ease" }} />}
                {manualPct > 0 && <div style={{ width: `${manualPct}%`, background: "#8b5cf6", transition: "width 0.35s ease" }} />}
                {warnPct > 0 && <div style={{ width: `${warnPct}%`, background: "#f59e0b", transition: "width 0.35s ease" }} />}
                {failPct > 0 && <div style={{ width: `${failPct}%`, background: "#ef4444", transition: "width 0.35s ease" }} />}
                {runPct > 0 && <div style={{ width: `${runPct}%`, background: "#2563eb", transition: "width 0.35s ease" }} />}
              </div>
            )
          )}

          {/* Interactive Status Legend & Filter Bar (1 unified row — click any status to filter!) */}
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center", fontSize: 11.5 }}>
            {statusLegend.map((item) => {
              const clickable = item.filterKey !== null;
              const active = clickable && recStatusFilter === item.filterKey;
              if (!clickable) {
                return (
                  <span
                    key={item.label}
                    title={item.desc}
                    style={{ display: "inline-flex", alignItems: "center", gap: 4, padding: "2px 6px", color: "var(--ink-3)", cursor: "help" }}
                  >
                    <span style={{ width: 7, height: 7, borderRadius: 99, background: item.color, flexShrink: 0 }} />
                    <span>{item.label}</span>
                    <strong className="mono">{item.count}</strong>
                  </span>
                );
              }
              return (
                <button
                  key={item.label}
                  type="button"
                  title={item.desc}
                  onClick={() => setRecStatusFilter(active && item.filterKey !== "all" ? "all" : item.filterKey!)}
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 4,
                    height: 24,
                    padding: "0 8px",
                    borderRadius: 999,
                    fontSize: 11.5,
                    fontWeight: active ? 600 : 500,
                    background: active ? "var(--brand)" : "var(--surface-1)",
                    color: active ? "#fff" : "var(--ink-2)",
                    border: active ? "1px solid var(--brand)" : "1px solid var(--border)",
                    cursor: "pointer",
                  }}
                >
                  <span style={{ width: 7, height: 7, borderRadius: 99, background: active ? "#fff" : item.color, flexShrink: 0 }} />
                  <span>{item.label}</span>
                  <strong className="mono" style={{ color: active ? "#fff" : "var(--ink-1)" }}>{item.count}</strong>
                </button>
              );
            })}
          </div>

          {isRunning && nextRunRemainSec > 0 && (
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 8,
                flexWrap: "wrap",
                padding: "6px 10px",
                borderRadius: 7,
                background: "rgba(37,99,235,0.08)",
                border: "1px dashed rgba(37,99,235,0.28)",
                fontSize: 11.5,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <span style={{ color: "var(--brand)", fontWeight: 600 }}>
                  {isCollect ? "下轮采集倒计时" : isNurture ? "下批轮换倒计时" : "下次执行倒计时"}
                </span>
                <span className="mono" style={{ fontWeight: 700, color: "var(--brand)", fontSize: 12.5 }}>
                  {fmtCountdown(nextRunRemainSec)}
                </span>
                {nextRunClock && <span className="mono" style={{ color: "var(--ink-3)" }}>（预计 {nextRunClock}）</span>}
                {waitReason && <span className="pill" style={{ height: 19, fontSize: 10.5 }}>{waitReason}</span>}
              </div>
              {nextTargetName && (
                <span style={{ color: "var(--ink-2)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: 260 }}>
                  下一目标：<strong>{nextTargetName}</strong>
                </span>
              )}
            </div>
          )}

          {/* Compact Runtime Meta + Actions on a single clean line */}
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 11, color: "var(--ink-3)" }}>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
              {isRunning && effBatchSize > 0 && activeConcurrency > 0 && (
                <span className="pill brand" style={{ height: 19, fontSize: 10.5 }}>
                  并发 {activeConcurrency}/{effBatchSize} 群
                  {batchIdx > 0 && batchTotal > 0 ? ` · 第 ${batchIdx}/${batchTotal} 批` : ""}
                </span>
              )}
              {autoAccSwitches > 0 && (
                <span className="pill brand" style={{ height: 19, fontSize: 10.5 }}>自动换号 {autoAccSwitches} 次</span>
              )}
              {autoNetSwitches > 0 && (
                <span className="pill ok" style={{ height: 19, fontSize: 10.5 }}>自动换网 {autoNetSwitches} 次</span>
              )}
              {photoFallbacks > 0 && (
                <span className="pill warn" style={{ height: 19, fontSize: 10.5 }}>禁图改纯文 {photoFallbacks} 次</span>
              )}
              {kind === "account_nurture" && (
                <select className="select select-sm" style={{ width: 118, height: 22, fontSize: 11 }} value={recActionFilter} onChange={(e) => setRecActionFilter(e.target.value)}>
                  <option value="all">全部动作</option>
                  <option value="send_message_to_group">群发消息</option>
                  <option value="read_messages">阅读消息</option>
                  <option value="react_to_messages">点赞表情</option>
                  <option value="reply_to_group_messages">回复消息</option>
                  <option value="join_group">加入群组</option>
                </select>
              )}
              {metrics.current_account && isRunning && (
                <span className="mono" style={{ color: "var(--ink-3)" }}>调度号：{String(metrics.current_account)}</span>
              )}
            </div>
            <div style={{ display: "flex", gap: 5, alignItems: "center" }}>
              <button type="button" className="btn btn-sm" style={{ height: 22, padding: "0 8px", fontSize: 11 }} onClick={() => void loadRuntimeData(false)}>
                {recLoading ? "刷新中..." : "刷新"}
              </button>
              <button type="button" className="btn btn-sm btn-danger" style={{ height: 22, padding: "0 8px", fontSize: 11 }} onClick={() => handleClearRecords()}>清空</button>
              {!isMonitor && (
                <button type="button" className="btn btn-sm" style={{ height: 22, padding: "0 8px", fontSize: 11 }} onClick={handleResetRuntime}>重置进度</button>
              )}
            </div>
          </div>
        </div>

        {/* Structured Records List */}
        <div style={{ maxHeight: 390, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 8 }}>
          {filtered.length === 0 ? (
            <div style={{ padding: 28, textAlign: "center", color: "var(--ink-3)", fontSize: 12.5 }}>
              {isMonitor
                ? isRunning
                  ? `持续监听中（已扫描 ${monScanned} 条消息${monRounds > 0 ? ` · 第 ${monRounds} 轮` : ""}），命中关键词后将在此实时显示`
                  : "暂无命中记录（启动监控后，触发关键词或被 AI 过滤的消息将在此实时展示）"
                : isRunning
                  ? "任务正在按需调配账号上线并准备发送，首条执行进度即将在此实时出现..."
                  : "暂无执行记录（启动任务后将实时记录每个目标群的调度、发送与核验结果）"}
            </div>
          ) : (
            filtered.map((r) => {
              const sb = statusBadge(r.status);
              const isInFlight = r.status === "running";
              const showRef = r.target_ref && r.target_ref !== r.target_name;
              const recMeta = (r.meta || {}) as Record<string, any>;
              const followupTag = String(recMeta.followup || "").trim();
              const syncedPolicyTag = String(recMeta.synced_group_policy || "").trim();
              const rawErr = String(recMeta.raw_error || "").trim();
              const switchedNode = String(recMeta.switched_node || "").trim();
              const msgId = recMeta.message_id != null && String(recMeta.message_id).trim() ? String(recMeta.message_id).trim() : "";
              const msgUrl = buildTelegramMessageUrl(r.target_ref, msgId, String(recMeta.message_url || ""), String(recMeta.tg_chat_id || ""));
              const isSentSuccess = r.status === "confirmed" || r.status === "success" || r.status === "approved";
              return (
                <div
                  key={r.id}
                  style={{
                    padding: "9px 11px",
                    borderBottom: "1px solid var(--border)",
                    borderLeft: isInFlight ? "3px solid var(--brand)" : "3px solid transparent",
                    background: isInFlight ? "rgba(37,99,235,0.04)" : undefined,
                    display: "grid",
                    gridTemplateColumns: "minmax(0, 1fr)",
                    gap: 4,
                    fontSize: 12,
                  }}
                >
                  {/* Row 1: Status + Group Name + Inline Message ID / Copy / Open + Time */}
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: isMobile ? "wrap" : "nowrap" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0, flex: 1, overflow: "hidden" }}>
                      <span className={`pill ${sb.cls}`} style={{ height: 20, flexShrink: 0 }}>
                        {isInFlight && <i className="dot" />}
                        {sb.label}
                      </span>
                      <strong
                        title={r.target_name || r.target_ref}
                        style={{ fontSize: 12.5, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
                      >
                        {r.target_name || r.target_ref}
                      </strong>
                      {showRef && (
                        <span
                          className="mono"
                          title={r.target_ref}
                          style={{ fontSize: 11, color: "var(--ink-3)", flexShrink: 0, maxWidth: 135, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
                        >
                          {r.target_ref}
                        </span>
                      )}
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 4, flexShrink: 0 }}>
                      {isSentSuccess && msgId && (
                        <>
                          <span
                            className="pill ok mono"
                            style={{ height: 20, padding: "0 6px", fontSize: 11, cursor: "pointer" }}
                            title={msgUrl ? `点击复制消息链接：${msgUrl}` : `点击复制消息ID：${msgId}`}
                            onClick={() => void copyText(msgUrl || msgId, msgUrl ? "消息链接" : "消息ID")}
                          >
                            #{msgId}
                          </span>
                          {msgUrl && (
                            <>
                              <button
                                type="button"
                                className="btn btn-sm"
                                style={{ height: 20, padding: "0 6px", fontSize: 10.5 }}
                                title={msgUrl}
                                onClick={() => void copyText(msgUrl, "消息链接")}
                              >
                                复制
                              </button>
                              <a
                                href={msgUrl}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="btn btn-sm btn-ghost"
                                style={{ height: 20, padding: "0 5px", fontSize: 10.5, textDecoration: "none" }}
                                title={`在 Telegram 中验证：${msgUrl}`}
                              >
                                打开
                              </a>
                            </>
                          )}
                        </>
                      )}
                      <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)", marginLeft: 2 }}>{formatShortTime(r.created_at)}</span>
                      {r.status === "manual_verify" && String(recMeta.conversation_id || "") && onOpenConversation && (
                        <button
                          type="button"
                          className="btn btn-sm btn-primary"
                          style={{ height: 22, padding: "0 8px", fontSize: 10.5, background: "#7c3aed", borderColor: "#7c3aed" }}
                          onClick={() => onOpenConversation(String(recMeta.conversation_id))}
                        >
                          去实时会话验证 →
                        </button>
                      )}
                      {r.status === "failed" && r.content && (
                        <button type="button" className="btn btn-sm" style={{ height: 20, padding: "0 6px", fontSize: 10.5 }} onClick={() => void handleRecordAction(r, "retry")}>重试</button>
                      )}
                    </div>
                  </div>
                  {/* Row 2: Account + Compact Stage/Followup + Message/Error inline */}
                  <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0, flexWrap: r.error_message ? "wrap" : "nowrap", fontSize: 11.5 }}>
                    {r.account_handle && <span className="mono" style={{ fontSize: 11, color: "var(--brand)", flexShrink: 0 }}>{r.account_handle}</span>}
                    {(() => {
                      const stageRawOrig = String(r.keyword_or_action || "").trim();
                      const nurtureActionLabels: Record<string, string> = {
                        read_messages: "阅读消息",
                        react_to_messages: "表情点赞",
                        send_message_to_group: "群内发言",
                        reply_to_group_messages: "回复消息",
                        join_group: "加入新群",
                      };
                      const stageRaw = nurtureActionLabels[stageRawOrig] || stageRawOrig;
                      const hideRedundantStage =
                        (r.status === "confirmed" && stageRaw === "已确认送达") ||
                        (r.status === "success" && (stageRaw === "已发送" || stageRaw === "已加群入库")) ||
                        (r.status === "failed" && (stageRaw === "发送失败" || stageRaw === "加群失败")) ||
                        (r.status === "pending_review" && stageRaw === "待群主审核") ||
                        (r.status === "manual_verify" && stageRaw === "待人工验证") ||
                        (followupTag && stageRaw.includes("禁图改纯文") && followupTag.includes("禁图改纯文"));
                      const showStage = stageRaw && !hideRedundantStage;
                      const showFollow =
                        followupTag &&
                        followupTag !== stageRaw &&
                        !(r.status === "confirmed" && followupTag === "已确认") &&
                        !(r.status === "success" && followupTag === "已完成") &&
                        !(r.status === "pending_review" && followupTag === "等待群主审批") &&
                        !(r.status === "running" && (followupTag === "加群中" || followupTag === "执行中"));
                      return (
                        <>
                          {showStage && <span className="pill" style={{ height: 18, fontSize: 10.5, flexShrink: 0 }}>{stageRaw}</span>}
                          {showFollow && (
                            <span
                              className={`pill ${followupTag.includes("换网") || followupTag.includes("换号") ? "brand" : followupTag.includes("改纯文") ? "warn" : ""}`}
                              style={{ height: 18, fontSize: 10.5, flexShrink: 0 }}
                              title={switchedNode ? `切换节点：${switchedNode}` : undefined}
                            >
                              {followupTag}
                            </span>
                          )}
                          {syncedPolicyTag && (
                            <span
                              className="pill warn"
                              style={{ height: 18, fontSize: 10.5, flexShrink: 0 }}
                              title="已自动写入群库「群限制」规则"
                            >
                              群库已记：{syncedPolicyTag}
                            </span>
                          )}
                        </>
                      );
                    })()}
                    {r.error_message ? (
                      <span style={{ color: "var(--danger)", display: "inline-flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
                        <span>{r.error_message}</span>
                        {rawErr && rawErr !== r.error_message && (
                          <span
                            title={rawErr}
                            style={{ fontSize: 10.5, color: "var(--ink-3)", borderBottom: "1px dotted var(--ink-3)", cursor: "help" }}
                          >
                            原始详情
                          </span>
                        )}
                      </span>
                    ) : r.content ? (
                      <span style={{ color: "var(--ink-2)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", minWidth: 0, flex: 1 }}>
                        {r.content}
                      </span>
                    ) : null}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    );
  };

  const renderGroupResultsTab = () => {
    const rows = detail?.group_results || [];
    const confirmedLinks = rows.filter((r) => r.confirmed > 0 || r.success > 0).map((r) => r.target_ref);
    return (
      <div style={{ display: "grid", gap: 10 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
          <span style={{ fontSize: 12.5, color: "var(--ink-2)" }}>
            共汇总 <strong>{rows.length}</strong> 个群 · 成功/确认 <strong>{confirmedLinks.length}</strong> 个
          </span>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {confirmedLinks.length > 0 && onCloneConfirmedTask && (
              <button
                type="button"
                className="btn btn-sm btn-primary"
                onClick={() => onCloneConfirmedTask("asset_group_message", `${name || "群发"} (仅确认成功群)`, confirmedLinks)}
              >
                用成功群新建任务 ({confirmedLinks.length})
              </button>
            )}
            <button type="button" className="btn btn-sm" disabled={!rows.length} onClick={() => exportGroupResultsCsv(name, rows)}>
              导出结果 CSV
            </button>
          </div>
        </div>
        <div style={{ maxHeight: 340, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 8 }}>
          {rows.length === 0 ? (
            <div style={{ padding: 28, textAlign: "center", color: "var(--ink-3)", fontSize: 12.5 }}>暂无按群汇总结果</div>
          ) : (
            rows.map((r) => {
              const gMsgId = r.last_message_id != null && String(r.last_message_id).trim() ? String(r.last_message_id).trim() : "";
              const gMsgUrl = buildTelegramMessageUrl(r.target_ref, gMsgId, r.last_message_url);
              return (
                <div key={r.target_ref} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: "8px 11px", borderBottom: "1px solid var(--border)", fontSize: 12, flexWrap: "wrap" }}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600 }}>{r.target_name}</div>
                    <div className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>{r.target_ref}</div>
                    {r.last_error && <div style={{ fontSize: 11, color: "var(--danger)", marginTop: 2 }}>{r.last_error}</div>}
                  </div>
                  <div style={{ display: "flex", gap: 5, flexShrink: 0, alignItems: "center", flexWrap: "wrap" }}>
                    {gMsgId && (
                      <>
                        <span
                          className="pill ok mono"
                          style={{ height: 21, fontSize: 11, cursor: "pointer" }}
                          title={gMsgUrl || `消息ID #${gMsgId}`}
                          onClick={() => void copyText(gMsgUrl || gMsgId, gMsgUrl ? "消息链接" : "消息ID")}
                        >
                          消息ID #{gMsgId}
                        </span>
                        {gMsgUrl && (
                          <button
                            type="button"
                            className="btn btn-sm"
                            style={{ height: 22, padding: "0 7px", fontSize: 11 }}
                            onClick={() => void copyText(gMsgUrl, "消息链接")}
                          >
                            复制链接
                          </button>
                        )}
                      </>
                    )}
                    <span className="pill ok mono">成功 {r.success}</span>
                    {r.confirmed > 0 && <span className="pill brand mono">确认 {r.confirmed}</span>}
                    {r.failed > 0 && <span className="pill danger mono">失败 {r.failed}</span>}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    );
  };

  const renderOpportunitiesTab = () => {
    const ge = cfg.group_engagement_config || {};
    return (
      <div style={{ display: "grid", gap: 10 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
          <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
            <button type="button" className="btn btn-sm" onClick={() => void loadRuntimeData()}>刷新</button>
            <select
              className="select select-sm"
              style={{ width: 130 }}
              value={String(ge.opportunity_retention_limit ?? 200)}
              onChange={(e) => setNested("group_engagement_config", "opportunity_retention_limit", Number(e.target.value))}
            >
              {[0, 50, 100, 200, 500, 1000].map((v) => (
                <option key={v} value={String(v)}>{v === 0 ? "保留不限" : `保留 ${v} 条`}</option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => handleClearRecords(Number(ge.opportunity_retention_limit || 200))}
            >
              应用裁剪
            </button>
          </div>
          <button type="button" className="btn btn-sm btn-danger" onClick={() => handleClearRecords()}>清空全部</button>
        </div>

        <div style={{ maxHeight: 350, overflowY: "auto", display: "grid", gap: 8 }}>
          {records.length === 0 ? (
            <div style={{ padding: 28, textAlign: "center", color: "var(--ink-3)", fontSize: 12.5 }}>
              暂无 AI 互动机会（开启任务后，待审核与已发送建议都会在此展示）
            </div>
          ) : (
            records.map((r) => {
              const draft = oppDrafts[r.id] !== undefined ? oppDrafts[r.id] : r.content;
              const conf = Number((r.meta as any)?.confidence || 0);
              const srcTxt = String((r.meta as any)?.source_text || "");
              return (
                <div key={r.id} className="card" style={{ padding: 11, display: "grid", gap: 7, background: "var(--surface-2)" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, flexWrap: "wrap", fontSize: 12 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <strong>{r.target_name || r.target_ref}</strong>
                      <span className="mono" style={{ color: "var(--ink-3)" }}>{r.account_handle}</span>
                      <span className={`pill ${r.status === "pending_review" ? "warn" : r.status === "failed" ? "danger" : "ok"}`}>{r.status}</span>
                      {conf > 0 && <span className="pill brand mono">置信度 {conf}%</span>}
                    </div>
                    <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>{formatShortTime(r.created_at)}</span>
                  </div>
                  {srcTxt && <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>触发消息：{srcTxt}</div>}
                  <textarea
                    className="textarea"
                    style={{ minHeight: 56 }}
                    value={draft}
                    onChange={(e) => setOppDrafts((prev) => ({ ...prev, [r.id]: e.target.value }))}
                  />
                  {r.error_message && <div style={{ fontSize: 11.5, color: "var(--danger)" }}>{r.error_message}</div>}
                  <div style={{ display: "flex", gap: 6, justifyContent: "flex-end" }}>
                    {r.status === "pending_review" && (
                      <>
                        <button type="button" className="btn btn-sm btn-primary" onClick={() => void handleRecordAction(r, "approve")}>批准并发送</button>
                        <button type="button" className="btn btn-sm" onClick={() => void handleRecordAction(r, "reject")}>拒绝</button>
                      </>
                    )}
                    {r.status === "failed" && (
                      <button type="button" className="btn btn-sm btn-primary" onClick={() => void handleRecordAction(r, "retry")}>重试发送</button>
                    )}
                    <button type="button" className="btn btn-sm btn-danger" onClick={() => void handleRecordAction(r, "delete")}>删</button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    );
  };

  // =========================================================================
  // BODY RENDER BY KIND & TAB
  // =========================================================================
  const renderBody = () => {
    const grid2 = { display: "grid", gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr", gap: 10 };
    const grid3 = { display: "grid", gridTemplateColumns: isMobile ? "1fr" : "repeat(3, minmax(0, 1fr))", gap: 8 };

    // Shared tabs
    if (tab === "groups") {
      return kind === "asset_group_message" || kind === "group_message" || kind === "group_engagement"
        ? renderAssetGroupsTargetTab()
        : renderTargetsManager();
    }
    if (tab === "accounts") return renderAccountsPickerTab();
    if (tab === "records") return renderRecordsTab();
    if (tab === "results") return renderGroupResultsTab();
    if (tab === "opportunities") return renderOpportunitiesTab();

    // 1. MONITOR
    if (kind === "monitor") {
      const isFwd = cfg.behavior_mode === "forward";
      return (
        <div style={{ display: "grid", gap: 12 }}>
          <div style={grid2}>
            <div>
              <label className="field-label">任务名称</label>
              <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：欧美独立站询盘监控" />
            </div>
            <div>
              <label className="field-label">行为模式</label>
              <select className="select" value={cfg.behavior_mode || "dm"} onChange={(e) => setField("behavior_mode", e.target.value)}>
                <option value="dm">自动私聊触达 (DM)</option>
                <option value="forward">命中消息转发 (Forward)</option>
              </select>
            </div>
          </div>

          <div style={grid2}>
            <div>
              <label className="field-label">
                监控关键词（逗号分隔
                {Array.isArray(cfg.keywords) && cfg.keywords.length > 0 ? ` · 已识别 ${cfg.keywords.length} 个` : ""}）
              </label>
              <input
                className="input"
                value={monitorKeywordsText}
                onChange={(e) => {
                  const val = e.target.value;
                  setMonitorKeywordsText(val);
                  setField("keywords", parseLines(val));
                }}
                placeholder="例如：seedance, 即梦, 可灵"
              />
            </div>
            <div>
              <label className="field-label">同用户每日最多触发（0 = 不限）</label>
              <input
                className="input mono"
                type="number"
                min={0}
                value={cfg.daily_user_trigger_limit ?? 1}
                onChange={(e) => setField("daily_user_trigger_limit", Math.max(0, Number(e.target.value)))}
              />
            </div>
          </div>

          <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: 12.5 }}>
            <label
              style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "not-allowed", opacity: 0.78 }}
              title="群监控固定开启免加群监听，无需加群即可持续轮询并兼容已加群实时推送"
            >
              <input className="chk" type="checkbox" checked={true} disabled />
              免加入群监听
              <span className="pill" style={{ height: 18, fontSize: 10 }}>默认开启</span>
            </label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
              <input className="chk" type="checkbox" checked={Boolean(cfg.monitor_collect_group_links)} onChange={(e) => setField("monitor_collect_group_links", e.target.checked)} />
              同时收集群内链接入群库
            </label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
              <input className="chk" type="checkbox" checked={Boolean(cfg.auto_collect_customers)} onChange={(e) => setField("auto_collect_customers", e.target.checked)} />
              命中自动收录客户库
            </label>
          </div>

          <div style={grid2}>
            <div>
              <label className="field-label">免加群轮询间隔（秒，最小 3）</label>
              <input
                className="input mono"
                type="number"
                min={3}
                value={cfg.poll_interval_seconds ?? 15}
                onChange={(e) => setField("poll_interval_seconds", Math.max(3, Number(e.target.value)))}
              />
            </div>
            <div>
              <label className="field-label">仅监听字数不超过（0 = 不限）</label>
              <input
                className="input mono"
                type="number"
                min={0}
                value={cfg.max_message_length ?? 35}
                onChange={(e) => setField("max_message_length", Math.max(0, Math.floor(Number(e.target.value) || 0)))}
                placeholder="35"
              />
              <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 3 }}>
                过滤长文广告（真实咨询通常 ≤ 35 字，超过直接跳过且不消耗 AI）
              </div>
            </div>
          </div>

          {isFwd ? (
            <div style={{ display: "grid", gap: 8, padding: 10, borderRadius: 9, background: "var(--surface-2)" }}>
              <div>
                <label className="field-label">转发目标（每行一个 `@用户名` / 群链接 / 频道）</label>
                <textarea className="textarea mono" value={cfg.first_reply_templates || ""} onChange={(e) => setField("first_reply_templates", e.target.value)} placeholder={"@my_leads_channel\n@sales_boss"} />
              </div>
              <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: 12.5 }}>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                  <input className="chk" type="checkbox" checked={Boolean(cfg.forward_as_original)} onChange={(e) => setField("forward_as_original", e.target.checked)} />
                  原文转发
                </label>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                  <input className="chk" type="checkbox" checked={Boolean(cfg.forward_append_context)} onChange={(e) => setField("forward_append_context", e.target.checked)} />
                  附加来源群、用户名与命中关键词
                </label>
              </div>
            </div>
          ) : (
            <div style={{ display: "grid", gap: 10 }}>
              <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: 12.5 }}>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                  <input className="chk" type="checkbox" checked={Boolean(cfg.ai_prompt_enabled)} onChange={(e) => setField("ai_prompt_enabled", e.target.checked)} />
                  AI 首句生成
                </label>
                {cfg.ai_prompt_enabled && (
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                    <input className="chk" type="checkbox" checked={Boolean(cfg.enable_group_profile)} onChange={(e) => setField("enable_group_profile", e.target.checked)} />
                    识别群组画像
                  </label>
                )}
                <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                  <input className="chk" type="checkbox" checked={Boolean(cfg.ai_followup_enabled)} onChange={(e) => setField("ai_followup_enabled", e.target.checked)} />
                  开启 AI 自动续聊
                </label>
              </div>

              <div>
                <label className="field-label">
                  {cfg.ai_prompt_enabled ? "AI 首句生成提示词" : "私聊首句模板（每行一条自动轮换）"}
                </label>
                <textarea
                  className="textarea"
                  value={cfg.first_reply_templates || ""}
                  onChange={(e) => setField("first_reply_templates", e.target.value)}
                  placeholder={cfg.ai_prompt_enabled ? "例如：结合对方在群里的提问，以专业顾问口吻自然打招呼并询问具体需求" : "您好，刚看到您在群里咨询海外仓，方便发您一份最新报价吗？"}
                />
              </div>

              {cfg.ai_followup_enabled && (
                <>
                  {renderKnowledgeSelector(
                    cfg.ai_knowledge_base_source,
                    cfg.ai_knowledge_base_id,
                    cfg.ai_knowledge_base,
                    (v) => setField("ai_knowledge_base_source", v),
                    (v) => setField("ai_knowledge_base_id", v),
                    (v) => setField("ai_knowledge_base", v),
                  )}
                  <div style={grid2}>
                    <div>
                      <label className="field-label">AI 续聊安全模式</label>
                      <select className="select" value={cfg.ai_followup_safety_mode || "balanced"} onChange={(e) => setField("ai_followup_safety_mode", e.target.value)}>
                        <option value="strict">严格（仅基于知识库事实回答）</option>
                        <option value="balanced">平衡（自然沟通 + 遵循知识库）</option>
                        <option value="creative">创意（更主动发散引导成交）</option>
                      </select>
                    </div>
                    <div>
                      <label className="field-label">自动转人工关键词（逗号分隔）</label>
                      <input className="input" value={cfg.ai_followup_auto_handoff_keywords || ""} onChange={(e) => setField("ai_followup_auto_handoff_keywords", e.target.value)} placeholder="投诉, 退款, 定制大单" />
                    </div>
                  </div>
                </>
              )}
            </div>
          )}

          {/* AI 意向过滤规则：私聊与转发模式均支持 */}
          <div style={{ display: "grid", gap: 8, padding: 10, borderRadius: 9, background: "var(--surface-2)", border: "1px solid var(--border)" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer", fontSize: 12.5, fontWeight: 600 }}>
                <input className="chk" type="checkbox" checked={Boolean(cfg.ai_intent_enabled)} onChange={(e) => setField("ai_intent_enabled", e.target.checked)} />
                AI 意向过滤规则
              </label>
              <span style={{ fontSize: 11.5, color: "var(--text-3)" }}>
                {isFwd ? "命中关键词后先经 AI 判别意向，再决定是否转发" : "命中关键词后先经 AI 判别意向，再决定是否私聊"}
              </span>
            </div>
            {cfg.ai_intent_enabled && (
              <div style={{ display: "grid", gap: 8 }}>
                <div>
                  <label className="field-label">命中过滤规则动作</label>
                  <select className="select" value={cfg.ai_intent_match_action || "skip"} onChange={(e) => setField("ai_intent_match_action", e.target.value)}>
                    <option value="skip">符合条件时跳过（过滤广告/同行）</option>
                    <option value="continue">仅符合条件时继续（精准意向）</option>
                  </select>
                </div>
                <div>
                  <label className="field-label">过滤规则描述</label>
                  <textarea
                    className="textarea"
                    rows={2}
                    style={{ minHeight: 58 }}
                    value={cfg.ai_intent_prompt || ""}
                    onChange={(e) => setField("ai_intent_prompt", e.target.value)}
                    placeholder="例如：排除同行广告、招代理与发链接机器人；仅保留明确咨询或有真实需求的消息"
                  />
                </div>
              </div>
            )}
          </div>
        </div>
      );
    }

    // 2. ASSET GROUP MESSAGE
    if (kind === "asset_group_message" || kind === "group_message") {
      const agm = cfg.asset_group_message_config || {};
      const gmc = cfg.group_message_config || {};
      if (tab === "content") {
        const tpls: string[] = Array.isArray(gmc.templates) ? gmc.templates : [];
        return (
          <div style={{ display: "grid", gap: 12 }}>
            <div style={grid2}>
              <div>
                <label className="field-label">发送方式</label>
                <select className="select" value={gmc.delivery_mode || "direct"} onChange={(e) => setNested("group_message_config", "delivery_mode", e.target.value)}>
                  <option value="direct">直接发送消息</option>
                  <option value="forward">转发频道消息</option>
                  <option value="inline">Inline Bot 发送</option>
                </select>
              </div>
              {gmc.delivery_mode === "direct" && (
                <div>
                  <label className="field-label">内容模式</label>
                  <select className="select" value={gmc.template_mode || "rotation"} onChange={(e) => setNested("group_message_config", "template_mode", e.target.value)}>
                    <option value="rotation">多条模板轮换</option>
                    <option value="ai">AI 动态生成文案</option>
                  </select>
                </div>
              )}
            </div>

            {gmc.delivery_mode === "forward" && (
              <div>
                <label className="field-label">频道消息链接（支持公开或 t.me/c/...）</label>
                <input className="input mono" value={gmc.forward_message_url || ""} onChange={(e) => setNested("group_message_config", "forward_message_url", e.target.value)} placeholder="https://t.me/your_channel/123" />
              </div>
            )}

            {gmc.delivery_mode === "inline" && (
              <div style={grid3}>
                <div>
                  <label className="field-label">Inline Bot 用户名</label>
                  <input className="input mono" value={gmc.inline_bot_username || ""} onChange={(e) => setNested("group_message_config", "inline_bot_username", e.target.value)} placeholder="@postbot" />
                </div>
                <div>
                  <label className="field-label">Inline 查询词</label>
                  <input className="input" value={gmc.inline_query || ""} onChange={(e) => setNested("group_message_config", "inline_query", e.target.value)} placeholder="支持 {group_name}" />
                </div>
                <div>
                  <label className="field-label">结果序号 (1-100)</label>
                  <input className="input mono" type="number" min={1} max={100} value={gmc.inline_result_index ?? 1} onChange={(e) => setNested("group_message_config", "inline_result_index", Number(e.target.value))} />
                </div>
              </div>
            )}

            {gmc.delivery_mode === "direct" && (
              <>
                <div style={{ padding: 10, borderRadius: 9, background: "var(--surface-2)", display: "grid", gap: 8 }}>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
                    <input className="chk" type="checkbox" checked={Boolean(gmc.greeting_enabled)} onChange={(e) => setNested("group_message_config", "greeting_enabled", e.target.checked)} />
                    先发问候语再自动编辑替换为正文（防群管机器人秒删广告）
                  </label>
                  {gmc.greeting_enabled && (
                    <div style={grid2}>
                      <div>
                        <label className="field-label">问候语内容</label>
                        <input className="input" value={gmc.greeting_text || ""} onChange={(e) => setNested("group_message_config", "greeting_text", e.target.value)} placeholder="大家好，刚进群报个到~" />
                      </div>
                      <div>
                        <label className="field-label">等待秒数后编辑替换</label>
                        <input className="input mono" type="number" min={1} max={3600} value={gmc.greeting_delay_seconds ?? 5} onChange={(e) => setNested("group_message_config", "greeting_delay_seconds", Number(e.target.value))} />
                      </div>
                    </div>
                  )}
                </div>

                {gmc.template_mode === "ai" ? (
                  <div style={{ display: "grid", gap: 8 }}>
                    <label className="field-label" style={{ marginBottom: 0 }}>AI 文案生成提示词</label>
                    <textarea className="textarea" value={gmc.ai_prompt || ""} onChange={(e) => setNested("group_message_config", "ai_prompt", e.target.value)} />
                    <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
                      <input className="chk" type="checkbox" checked={Boolean(gmc.enable_group_profile)} onChange={(e) => setNested("group_message_config", "enable_group_profile", e.target.checked)} />
                      启用群画像判断（自动适配不同主题群的话术风格）
                    </label>
                  </div>
                ) : (
                  <div style={{ display: "grid", gap: 6 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <label className="field-label" style={{ marginBottom: 0 }}>轮换消息模板（支持 `{`{group_name}`}` `{`{task_name}`}`）</label>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => setNested("group_message_config", "templates", [...tpls, ""])}
                      >
                        + 添加一条模板
                      </button>
                    </div>
                    {tpls.map((tpl, idx) => (
                      <div key={idx} style={{ display: "flex", gap: 6 }}>
                        <textarea
                          className="textarea"
                          style={{ minHeight: 50, flex: 1 }}
                          value={tpl}
                          onChange={(e) => {
                            const next = [...tpls];
                            next[idx] = e.target.value;
                            setNested("group_message_config", "templates", next);
                          }}
                          placeholder={`模板 #${idx + 1}`}
                        />
                        {tpls.length > 1 && (
                          <button
                            type="button"
                            className="btn btn-sm btn-ghost"
                            onClick={() => setNested("group_message_config", "templates", tpls.filter((_, i) => i !== idx))}
                          >
                            删
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}

                <div>
                  <label className="field-label">云端上传媒体附件（图片 / 视频 / PDF，最大 25MB，替代桌面本地路径）</label>
                  <label className="upload-zone">
                    <Icon name="upload" size={18} />
                    <span style={{ fontSize: 12.5 }}>{uploading ? "正在上传至云存储..." : "点击上传图片、视频或文档附件"}</span>
                    <input type="file" multiple accept=".png,.jpg,.jpeg,.webp,.gif,.mp4,.pdf,.zip" hidden disabled={uploading} onChange={(e) => { void handleUploadAttachments(e.target.files); e.target.value = ""; }} />
                  </label>
                  {(uploadedAttachments.length > 0 || attachmentIds.length > 0) && (
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6 }}>
                      {uploadedAttachments.map((u) => <span key={u.id} className="pill brand">{u.original_name}</span>)}
                      {uploadedAttachments.length === 0 && attachmentIds.length > 0 && (
                        <span className="pill brand">已关联 {attachmentIds.length} 个云端附件</span>
                      )}
                      <button type="button" className="btn btn-sm btn-ghost" onClick={() => { setAttachmentIds([]); setUploadedAttachments([]); }}>清空附件</button>
                    </div>
                  )}
                </div>
              </>
            )}

            <div style={{ padding: 10, borderRadius: 9, background: "var(--surface-2)", display: "grid", gap: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
                  <input className="chk" type="checkbox" checked={Boolean(gmc.enable_dm_reply)} onChange={(e) => setNested("group_message_config", "enable_dm_reply", e.target.checked)} />
                  启用群发后的私聊回复监控
                </label>
                {gmc.enable_dm_reply && (
                  <select className="select select-sm" style={{ width: 130 }} value={gmc.dm_reply_mode || "manual"} onChange={(e) => setNested("group_message_config", "dm_reply_mode", e.target.value)}>
                    <option value="manual">人工接待</option>
                    <option value="ai">AI 自动续聊</option>
                  </select>
                )}
              </div>
              {gmc.enable_dm_reply && gmc.dm_reply_mode === "ai" &&
                renderKnowledgeSelector(
                  gmc.ai_knowledge_base_source,
                  gmc.ai_knowledge_base_id,
                  gmc.ai_knowledge_base,
                  (v) => setNested("group_message_config", "ai_knowledge_base_source", v),
                  (v) => setNested("group_message_config", "ai_knowledge_base_id", v),
                  (v) => setNested("group_message_config", "ai_knowledge_base", v),
                )}
            </div>
          </div>
        );
      }

      // Basic + Strategy tab for asset_group_message
      return (
        <div style={{ display: "grid", gap: 12 }}>
          <div style={grid2}>
            <div>
              <label className="field-label">任务名称</label>
              <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：春季海外仓折扣群发" />
            </div>
            <div>
              <label className="field-label">启动调度方式</label>
              <select className="select" value={gmc.schedule_mode || "immediate"} onChange={(e) => setNested("group_message_config", "schedule_mode", e.target.value)}>
                <option value="immediate">立即启动</option>
                <option value="scheduled">定时启动</option>
                <option value="recurring">循环周期执行</option>
              </select>
            </div>
          </div>

          {gmc.schedule_mode === "scheduled" && (
            <div style={{ maxWidth: 260 }}>
              <label className="field-label">定时启动时间</label>
              <input className="input" type="datetime-local" value={gmc.scheduled_at || ""} onChange={(e) => setNested("group_message_config", "scheduled_at", e.target.value)} />
            </div>
          )}
          {gmc.schedule_mode === "recurring" && (
            <div style={grid3}>
              <div><label className="field-label">循环间隔（分钟）</label><input className="input mono" type="number" min={1} value={gmc.recurring_minutes ?? 60} onChange={(e) => setNested("group_message_config", "recurring_minutes", Number(e.target.value))} /></div>
              <div><label className="field-label">活跃开始</label><input className="input mono" type="time" value={gmc.active_window_start || "09:00"} onChange={(e) => setNested("group_message_config", "active_window_start", e.target.value)} /></div>
              <div><label className="field-label">活跃结束</label><input className="input mono" type="time" value={gmc.active_window_end || "22:00"} onChange={(e) => setNested("group_message_config", "active_window_end", e.target.value)} /></div>
            </div>
          )}

          {renderAccountGroupsSelector()}

          <div style={grid3}>
            <div>
              <label className="field-label">执行模式</label>
              <select className="select" value={agm.execution_mode || "goal"} onChange={(e) => setNested("asset_group_message_config", "execution_mode", e.target.value)}>
                <option value="goal">按成功目标·有限重试</option>
                <option value="one_pass">执行一轮·每群最多一次</option>
              </select>
            </div>
            <div>
              <label className="field-label">目标达成方式</label>
              <select className="select" value={agm.end_condition || "success_total"} onChange={(e) => setNested("asset_group_message_config", "end_condition", e.target.value)}>
                <option value="success_total">按总成功条数</option>
                <option value="per_group_complete">按每群成功条数</option>
              </select>
            </div>
            <div>
              <label className="field-label">
                {agm.end_condition === "per_group_complete" ? "每群成功条数" : "总目标成功条数"}
              </label>
              <input
                className="input mono"
                type="number"
                min={1}
                value={agm.end_condition === "per_group_complete" ? (agm.per_group_send_limit ?? 1) : (agm.total_success_target ?? 100)}
                onChange={(e) =>
                  setNested(
                    "asset_group_message_config",
                    agm.end_condition === "per_group_complete" ? "per_group_send_limit" : "total_success_target",
                    Math.max(1, Number(e.target.value)),
                  )
                }
              />
            </div>
          </div>

          <div>
            <label className="field-label">速度档位（自动填充安全间隔参数）</label>
            <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(4, 1fr)", gap: 6 }}>
              {Object.entries(SPEED_PROFILES).map(([pid, p]) => (
                <button
                  key={pid}
                  type="button"
                  className={`risk-opt ${(agm.speed_profile || "safe") === pid ? "active" : ""}`}
                  style={{ padding: "8px 10px" }}
                  onClick={() => {
                    setCfg((prev) => ({
                      ...prev,
                      asset_group_message_config: {
                        ...(prev.asset_group_message_config || {}),
                        speed_profile: pid,
                        ...(pid !== "custom"
                          ? {
                              batch_size: p.batch_size,
                              batch_interval_seconds: p.batch_interval_seconds,
                              account_interval_seconds: p.account_interval_seconds,
                              repeat_interval_seconds: p.repeat_interval_seconds,
                            }
                          : {}),
                      },
                    }));
                    if (pid === "custom") setShowAdvanced(true);
                  }}
                >
                  <strong style={{ fontSize: 12.5 }}>{p.label}</strong>
                  <span style={{ fontSize: 11, color: "var(--ink-3)" }}>{p.desc}</span>
                </button>
              ))}
            </div>
          </div>

          <div style={{ display: "flex", gap: 14, flexWrap: "wrap", alignItems: "center", fontSize: 12.5 }}>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
              <input className="chk" type="checkbox" checked={Boolean(agm.exclude_unsendable)} onChange={(e) => setNested("asset_group_message_config", "exclude_unsendable", e.target.checked)} />
              排除明确不可发群（只读/禁言/付费）
            </label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
              <input className="chk" type="checkbox" checked={Boolean(cfg.follow_entire_list)} onChange={(e) => setField("follow_entire_list", e.target.checked)} />
              每轮跟随整份动态群名单
            </label>
            <button type="button" className="btn btn-sm btn-ghost" style={{ marginLeft: "auto" }} onClick={() => setShowAdvanced((v) => !v)}>
              {showAdvanced ? "收起高级风控参数 ▴" : "展开高级风控与重试参数 ▾"}
            </button>
          </div>

          {showAdvanced && (
            <div className="card" style={{ background: "var(--surface-2)", padding: 11, display: "grid", gap: 9 }}>
              <div style={grid3}>
                <div><label className="field-label">并发处理群数</label><input className="input mono" type="number" min={1} value={agm.batch_size ?? 5} onChange={(e) => setNested("asset_group_message_config", "batch_size", Number(e.target.value))} /></div>
                <div><label className="field-label">批次间隔（秒）</label><input className="input mono" type="number" min={1} value={agm.batch_interval_seconds ?? 120} onChange={(e) => setNested("asset_group_message_config", "batch_interval_seconds", Number(e.target.value))} /></div>
                <div><label className="field-label">同账号发送间隔（秒）</label><input className="input mono" type="number" min={1} value={agm.account_interval_seconds ?? 120} onChange={(e) => setNested("asset_group_message_config", "account_interval_seconds", Number(e.target.value))} /></div>
              </div>
              <div style={grid3}>
                <div><label className="field-label">同群再次发送间隔（秒）</label><input className="input mono" type="number" min={1} value={agm.repeat_interval_seconds ?? 3600} onChange={(e) => setNested("asset_group_message_config", "repeat_interval_seconds", Number(e.target.value))} /></div>
                <div><label className="field-label">二次确认防删间隔（秒）</label><input className="input mono" type="number" min={0} value={agm.delivery_check_delay_seconds ?? 5} onChange={(e) => setNested("asset_group_message_config", "delivery_check_delay_seconds", Number(e.target.value))} /></div>
                <div><label className="field-label">每账号成功上限（0不限）</label><input className="input mono" type="number" min={0} value={agm.per_account_send_limit ?? 0} onChange={(e) => setNested("asset_group_message_config", "per_account_send_limit", Number(e.target.value))} /></div>
              </div>
              <div style={grid3}>
                <div>
                  <label className="field-label">网络故障策略</label>
                  <select className="select" value={agm.network_failure_strategy || "rotate_known_healthy"} onChange={(e) => setNested("asset_group_message_config", "network_failure_strategy", e.target.value)}>
                    <option value="rotate_known_healthy">自动切换健康节点</option>
                    <option value="cooldown">仅冷却后重试</option>
                  </select>
                </div>
                <div><label className="field-label">发送前最多重试次数</label><input className="input mono" type="number" min={1} max={10} value={agm.transient_retry_limit ?? 3} onChange={(e) => setNested("asset_group_message_config", "transient_retry_limit", Number(e.target.value))} /></div>
                <div><label className="field-label">最多自动换网次数</label><input className="input mono" type="number" min={1} max={10} value={agm.network_switch_limit ?? 3} onChange={(e) => setNested("asset_group_message_config", "network_switch_limit", Number(e.target.value))} /></div>
              </div>
            </div>
          )}
        </div>
      );
    }

    // 3. GROUP ENGAGEMENT (AI 群组互动)
    if (kind === "group_engagement") {
      const ge = cfg.group_engagement_config || {};
      if (tab === "persona") {
        return (
          <EngagementPersonaPanel
            isMobile={isMobile}
            targetItems={engTargetHolders}
            groupAccountMap={(cfg.group_account_map || {}) as Record<string, string>}
            personaTemplates={engPersonaTemplates}
            initialAccountId={engFocusPersonaAccId}
            fallbackPersona={cfg.persona || ""}
            onChangeFallbackPersona={(val) => setField("persona", val)}
            renderKnowledgeBlock={() =>
              renderKnowledgeSelector(
                ge.ai_knowledge_base_source,
                ge.ai_knowledge_base_id,
                ge.ai_knowledge_base,
                (v) => setNested("group_engagement_config", "ai_knowledge_base_source", v),
                (v) => setNested("group_engagement_config", "ai_knowledge_base_id", v),
                (v) => setNested("group_engagement_config", "ai_knowledge_base", v),
              )
            }
            onPersonaSaved={async () => {
              await Promise.all([loadEngagementHolders(), loadAssetGroupPreview()]);
              onAccountsChanged?.();
            }}
            notify={notify}
          />
        );
      }
      if (tab === "runtime") {
        const m = (detail?.metrics || editTask?.metrics || {}) as Record<string, any>;
        return (
          <div style={{ display: "grid", gap: 12 }}>
            <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(3, 1fr)", gap: 8 }}>
              <div className="proxy-metric-box"><span style={{ fontSize: 11, color: "var(--ink-3)" }}>覆盖目标群</span><div className="num" style={{ fontSize: 18, fontWeight: 700 }}>{(cfg.targets || []).length}</div></div>
              <div className="proxy-metric-box"><span style={{ fontSize: 11, color: "var(--ink-3)" }}>待审核机会</span><div className="num" style={{ fontSize: 18, fontWeight: 700, color: "var(--warn)" }}>{m.pending_review ?? detail?.records_by_status?.pending_review ?? 0}</div></div>
              <div className="proxy-metric-box"><span style={{ fontSize: 11, color: "var(--ink-3)" }}>累计已发送</span><div className="num" style={{ fontSize: 18, fontWeight: 700, color: "var(--ok)" }}>{m.sent_total ?? detail?.records_by_status?.approved ?? 0}</div></div>
            </div>
            <div className="card" style={{ background: "var(--surface-2)", fontSize: 12.5, display: "grid", gap: 6 }}>
              <div>互动模式：<strong>{ge.detection_mode}</strong> · 介入倾向：<strong>{ge.engagement_level}</strong> · 活跃窗：<strong>{ge.active_window_start}~{ge.active_window_end}</strong></div>
              <div>自动发送：<strong>{ge.auto_send_enabled ? `开启（置信度 ≥ ${ge.auto_send_confidence_threshold}%）` : "关闭（需人工审核）"}</strong> · 判断间隔：<strong>{ge.analysis_interval_seconds}s</strong></div>
            </div>
          </div>
        );
      }
      return (
        <div style={{ display: "grid", gap: 12 }}>
          <div style={grid2}>
            <div><label className="field-label">任务名称</label><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：Web3 社群助手答疑互动" /></div>
            <div>
              <label className="field-label">互动检测模式</label>
              <select className="select" value={ge.detection_mode || "hybrid"} onChange={(e) => setNested("group_engagement_config", "detection_mode", e.target.value)}>
                <option value="hybrid">智能客服（关键词 + AI 语义）</option>
                <option value="keywords">仅关键词触发</option>
                <option value="semantic">自然语境互动（纯 AI）</option>
              </select>
            </div>
          </div>

          {renderAccountGroupsSelector()}

          <div style={grid3}>
            <div>
              <label className="field-label">介入倾向</label>
              <select className="select" value={ge.engagement_level || "balanced"} onChange={(e) => setNested("group_engagement_config", "engagement_level", e.target.value)}>
                <option value="conservative">克制（高把握才插话）</option>
                <option value="balanced">平衡（推荐）</option>
                <option value="active">活跃（积极参与讨论）</option>
              </select>
            </div>
            <div><label className="field-label">活跃开始</label><input className="input mono" type="time" value={ge.active_window_start || "09:00"} onChange={(e) => setNested("group_engagement_config", "active_window_start", e.target.value)} /></div>
            <div><label className="field-label">活跃结束</label><input className="input mono" type="time" value={ge.active_window_end || "22:00"} onChange={(e) => setNested("group_engagement_config", "active_window_end", e.target.value)} /></div>
          </div>

          {ge.detection_mode !== "semantic" && (
            <div>
              <label className="field-label">触发关键词（逗号分隔）</label>
              <input className="input" value={ge.trigger_keywords || ""} onChange={(e) => setNested("group_engagement_config", "trigger_keywords", e.target.value)} placeholder="怎么买, 价格, 推荐, 求靠谱" />
            </div>
          )}

          <div style={grid3}>
            <div><label className="field-label">AI 判断间隔（秒 ≥30）</label><input className="input mono" type="number" min={30} value={ge.analysis_interval_seconds ?? 300} onChange={(e) => setNested("group_engagement_config", "analysis_interval_seconds", Number(e.target.value))} /></div>
            <div><label className="field-label">同群冷却（秒）</label><input className="input mono" type="number" min={0} value={ge.group_cooldown_seconds ?? 900} onChange={(e) => setNested("group_engagement_config", "group_cooldown_seconds", Number(e.target.value))} /></div>
            <div><label className="field-label">每群每日自动回复上限</label><input className="input mono" type="number" min={0} value={ge.daily_auto_reply_limit ?? 6} onChange={(e) => setNested("group_engagement_config", "daily_auto_reply_limit", Number(e.target.value))} /></div>
          </div>

          <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: 12.5 }}>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(ge.allow_reply_reference)} onChange={(e) => setNested("group_engagement_config", "allow_reply_reference", e.target.checked)} />允许引用原消息</label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(ge.allow_user_mention)} onChange={(e) => setNested("group_engagement_config", "allow_user_mention", e.target.checked)} />必要时允许 @ 用户</label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(ge.mandatory_reply_on_mention_or_reply)} onChange={(e) => setNested("group_engagement_config", "mandatory_reply_on_mention_or_reply", e.target.checked)} />被 @/引用时必须回复</label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(ge.proactive_enabled)} onChange={(e) => setNested("group_engagement_config", "proactive_enabled", e.target.checked)} />允许主动参与群聊</label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(ge.auto_send_enabled)} onChange={(e) => setNested("group_engagement_config", "auto_send_enabled", e.target.checked)} />安全内容自动发送</label>
          </div>

          <div style={grid3}>
            {ge.auto_send_enabled && (
              <div><label className="field-label">自动发送最低置信度 (%)</label><input className="input mono" type="number" min={50} max={100} value={ge.auto_send_confidence_threshold ?? 85} onChange={(e) => setNested("group_engagement_config", "auto_send_confidence_threshold", Number(e.target.value))} /></div>
            )}
            <div><label className="field-label">每日主动建议上限 (0不限)</label><input className="input mono" type="number" min={0} value={ge.daily_proactive_limit ?? 6} onChange={(e) => setNested("group_engagement_config", "daily_proactive_limit", Number(e.target.value))} /></div>
            <div>
              <label className="field-label">私聊接待方式</label>
              <select className="select" value={ge.dm_reply_mode || "manual"} onChange={(e) => setNested("group_engagement_config", "dm_reply_mode", e.target.value)}>
                <option value="manual">人工接待</option>
                <option value="ai">AI 自动续聊</option>
              </select>
            </div>
          </div>
        </div>
      );
    }

    // 4. ACTIVE USER COLLECT
    if (kind === "active_user_collect") {
      const auc = cfg.active_user_collect_config || {};
      return (
        <div style={{ display: "grid", gap: 12 }}>
          <div style={grid2}>
            <div><label className="field-label">任务名称</label><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：跨境卖家群活跃用户采集" /></div>
            <div>
              <label className="field-label">采集模式</label>
              <select className="select" value={auc.collection_mode || "activity"} onChange={(e) => setNested("active_user_collect_config", "collection_mode", e.target.value)}>
                <option value="activity">按群内发言活跃度</option>
                <option value="last_seen">按最近上线时间</option>
              </select>
            </div>
          </div>

          {auc.collection_mode === "last_seen" ? (
            <div style={{ maxWidth: 260 }}>
              <label className="field-label">最近上线时间窗口</label>
              <select className="select" value={String(auc.last_seen_within_hours ?? 24)} onChange={(e) => setNested("active_user_collect_config", "last_seen_within_hours", Number(e.target.value))}>
                <option value="24">1 天内上线 (24h)</option>
                <option value="72">3 天内上线 (72h)</option>
                <option value="168">7 天内上线 (1周)</option>
                <option value="720">30 天内上线 (1月)</option>
                <option value="2160">90 天内上线 (3月)</option>
              </select>
            </div>
          ) : (
            <div style={grid3}>
              <div><label className="field-label">观测窗口（小时）</label><input className="input mono" type="number" min={1} value={auc.lookback_hours ?? 24} onChange={(e) => setNested("active_user_collect_config", "lookback_hours", Number(e.target.value))} /></div>
              <div><label className="field-label">最少发言条数</label><input className="input mono" type="number" min={1} value={auc.min_messages ?? 3} onChange={(e) => setNested("active_user_collect_config", "min_messages", Number(e.target.value))} /></div>
              <div><label className="field-label">每人采样消息数</label><input className="input mono" type="number" min={1} value={auc.sampled_messages_per_user ?? 3} onChange={(e) => setNested("active_user_collect_config", "sampled_messages_per_user", Number(e.target.value))} /></div>
            </div>
          )}

          <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: 12.5 }}>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(auc.exclude_bots)} onChange={(e) => setNested("active_user_collect_config", "exclude_bots", e.target.checked ? 1 : 0)} />排除机器人</label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(auc.require_username)} onChange={(e) => setNested("active_user_collect_config", "require_username", e.target.checked ? 1 : 0)} />仅采集有 @username</label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(auc.only_premium)} onChange={(e) => { setNested("active_user_collect_config", "only_premium", e.target.checked ? 1 : 0); if (e.target.checked) setNested("active_user_collect_config", "exclude_premium", 0); }} />仅 Premium 会员</label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(auc.exclude_premium)} onChange={(e) => { setNested("active_user_collect_config", "exclude_premium", e.target.checked ? 1 : 0); if (e.target.checked) setNested("active_user_collect_config", "only_premium", 0); }} />排除 Premium</label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(auc.exclude_existing_customers)} onChange={(e) => setNested("active_user_collect_config", "exclude_existing_customers", e.target.checked ? 1 : 0)} />排除已在客户库</label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(auc.dedupe_pool)} onChange={(e) => setNested("active_user_collect_config", "dedupe_pool", e.target.checked ? 1 : 0)} />池内自动去重</label>
          </div>

          <div style={grid2}>
            <div><label className="field-label">语言白名单（如 zh,en,ru，留空不限）</label><input className="input mono" value={auc.language_whitelist || ""} onChange={(e) => setNested("active_user_collect_config", "language_whitelist", e.target.value)} placeholder="留空表示不限语言" /></div>
            <div><label className="field-label">入池标签（逗号分隔）</label><input className="input" value={auc.pool_tag || ""} onChange={(e) => setNested("active_user_collect_config", "pool_tag", e.target.value)} placeholder="欧美卖家, 高活跃" /></div>
          </div>

          <div style={grid3}>
            <div>
              <label className="field-label">单群单轮最多采集（人数）</label>
              <input
                className="input mono"
                type="number"
                min={1}
                value={auc.max_users_per_group_per_run ?? 200}
                onChange={(e) => setNested("active_user_collect_config", "max_users_per_group_per_run", Math.max(1, Number(e.target.value) || 1))}
              />
              <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 3 }}>
                每个群每轮最多采集的用户数（单位：人）
              </div>
            </div>
            <div>
              <label className="field-label">全任务累计上限（人数，0=不限）</label>
              <input
                className="input mono"
                type="number"
                min={0}
                value={auc.max_users_total ?? 0}
                onChange={(e) => setNested("active_user_collect_config", "max_users_total", Math.max(0, Number(e.target.value) || 0))}
              />
              <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 3 }}>
                所有群合计采满该用户数后停止，0 表示不限人数
              </div>
            </div>
            <div>
              <label className="field-label">调度模式</label>
              <select className="select" value={auc.schedule_mode || "continuous"} onChange={(e) => setNested("active_user_collect_config", "schedule_mode", e.target.value)}>
                <option value="continuous">持续监听采集</option>
                <option value="once">扫描一次</option>
                <option value="recurring">周期定时扫描</option>
              </select>
            </div>
          </div>
          {auc.schedule_mode === "recurring" && (
            <div style={{ maxWidth: 220 }}>
              <label className="field-label">周期扫描间隔（分钟）</label>
              <input className="input mono" type="number" min={5} value={auc.recurring_minutes ?? 360} onChange={(e) => setNested("active_user_collect_config", "recurring_minutes", Number(e.target.value))} />
            </div>
          )}
        </div>
      );
    }

    // 5. BULK INVITE
    if (kind === "bulk_invite") {
      const contacts: string[] = Array.isArray(cfg.contact_list) ? cfg.contact_list : [];
      const contactSet = new Set(contacts.map((x) => x.toLowerCase()));

      if (tab === "contacts") {
        const crmPageSize = 40;
        const crmTotalPages = Math.max(1, Math.ceil(libContactTotal / crmPageSize));
        const filteredSelected = selectedContactSearch.trim()
          ? contacts.filter((c) => c.toLowerCase().includes(selectedContactSearch.trim().toLowerCase()))
          : contacts;
        const selPageSize = 40;
        const selTotalPages = Math.max(1, Math.ceil(filteredSelected.length / selPageSize));
        const safeSelPage = Math.min(selectedContactPage, selTotalPages - 1);
        const selSlice = filteredSelected.slice(safeSelPage * selPageSize, (safeSelPage + 1) * selPageSize);
        const pastePreview = parseLines(pasteContactsText);

        const handleBatchImportFromCrm = async (batchLimit: number) => {
          setLibContactExporting(true);
          try {
            const res = await apiRequest<{ total_matched: number; handles: string[] }>(
              "/api/saas/tasks/bulk-invite-crm-export",
              {
                method: "POST",
                body: JSON.stringify({
                  kind: libContactKind,
                  tags: libContactTags,
                  can_invite_only: libContactInvitableOnly,
                  require_username: libContactRequireUser,
                  q: libContactSearch.trim(),
                  limit: batchLimit,
                }),
              },
            );
            const incoming = res.handles || [];
            if (!incoming.length) {
              notify("当前筛选条件下没有可导入的联系人（缺少 @username 或 UID）", "warn");
              return;
            }
            const before = contacts.length;
            const merged = Array.from(new Set([...contacts, ...incoming]));
            setField("contact_list", merged);
            const added = merged.length - before;
            notify(`已按筛选导入 ${added} 人（去重跳过 ${incoming.length - added} 人，当前共 ${merged.length} 人）`, "ok");
          } catch (err) {
            notify(err instanceof Error ? err.message : "批量导入失败", "danger");
          } finally {
            setLibContactExporting(false);
          }
        };

        return (
          <div style={{ display: "grid", gap: 10 }}>
            {/* Clean 3-Sub-Tab Switcher (zero stacked mini scrollboxes, zero dark overlay!) */}
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <div className="seg-ctrl" style={{ padding: 3 }}>
                <button
                  type="button"
                  className={contactSubView === "selected" ? "active" : ""}
                  onClick={() => setContactSubView("selected")}
                >
                  已选名单 ({contacts.length})
                </button>
                <button
                  type="button"
                  className={contactSubView === "crm" ? "active" : ""}
                  onClick={() => setContactSubView("crm")}
                >
                  从客户/联系人库筛选
                </button>
                <button
                  type="button"
                  className={contactSubView === "paste" ? "active" : ""}
                  onClick={() => setContactSubView("paste")}
                >
                  粘贴 / 文件导入
                </button>
              </div>
              {contacts.length > 0 && (
                <button
                  type="button"
                  className="btn btn-sm btn-danger"
                  onClick={() => setField("contact_list", [])}
                >
                  清空名单 ({contacts.length})
                </button>
              )}
            </div>

            {/* SUB-VIEW 1: SELECTED INVITEES */}
            {contactSubView === "selected" && (
              <div style={{ display: "grid", gap: 9 }}>
                <div
                  style={{
                    display: "flex",
                    gap: 12,
                    flexWrap: "wrap",
                    fontSize: 12,
                    padding: "8px 10px",
                    borderRadius: 8,
                    background: "var(--surface-2)",
                    border: "1px solid var(--border)",
                  }}
                >
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                    <input className="chk" type="checkbox" checked={Boolean(cfg.exclude_in_group)} onChange={(e) => setField("exclude_in_group", e.target.checked)} />
                    排除已在目标群内用户
                  </label>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                    <input className="chk" type="checkbox" checked={Boolean(cfg.exclude_privacy_restricted)} onChange={(e) => setField("exclude_privacy_restricted", e.target.checked)} />
                    自动排除 CRM 已标隐私受限用户
                  </label>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                    <input className="chk" type="checkbox" checked={Boolean(cfg.require_username)} onChange={(e) => setField("require_username", e.target.checked)} />
                    仅邀请有 @username
                  </label>
                </div>

                {contacts.length > 0 && (
                  <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                    <input
                      className="input input-sm"
                      style={{ flex: 1 }}
                      value={selectedContactSearch}
                      onChange={(e) => {
                        setSelectedContactSearch(e.target.value);
                        setSelectedContactPage(0);
                      }}
                      placeholder={`在已选的 ${contacts.length} 名联系人中搜索 @username 或 ID...`}
                    />
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        const deduped: string[] = [];
                        const seen = new Set<string>();
                        for (const x of contacts) {
                          const k = x.trim().toLowerCase();
                          if (k && !seen.has(k)) {
                            seen.add(k);
                            deduped.push(x.trim());
                          }
                        }
                        setField("contact_list", deduped);
                        notify(`去重完成：保留 ${deduped.length} 人`, "ok");
                      }}
                    >
                      去重
                    </button>
                  </div>
                )}

                <div style={{ maxHeight: 310, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 8, background: "var(--surface-1)" }}>
                  {filteredSelected.length === 0 ? (
                    <div style={{ padding: "32px 16px", textAlign: "center", color: "var(--ink-3)", fontSize: 12.5, display: "grid", gap: 8, justifyItems: "center" }}>
                      <span>{contacts.length === 0 ? "尚未添加待邀请联系人" : "没有匹配搜索条件的联系人"}</span>
                      {contacts.length === 0 && (
                        <div style={{ display: "flex", gap: 8 }}>
                          <button type="button" className="btn btn-sm btn-primary" onClick={() => setContactSubView("crm")}>
                            去客户/联系人库筛选
                          </button>
                          <button type="button" className="btn btn-sm" onClick={() => setContactSubView("paste")}>
                            粘贴 / 上传名单
                          </button>
                        </div>
                      )}
                    </div>
                  ) : (
                    selSlice.map((h, idx) => (
                      <div
                        key={`${h}-${idx}`}
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          padding: "6px 11px",
                          borderBottom: "1px solid var(--border)",
                          fontSize: 12.5,
                        }}
                      >
                        <span className="mono">
                          <span style={{ color: "var(--ink-3)", marginRight: 8 }}>#{safeSelPage * selPageSize + idx + 1}</span>
                          {h}
                        </span>
                        <button type="button" className="btn btn-sm btn-ghost" style={{ height: 22, padding: "0 7px", fontSize: 11.5 }} onClick={() => removeContact(h)}>
                          移除
                        </button>
                      </div>
                    ))
                  )}
                </div>

                {selTotalPages > 1 && (
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 12, color: "var(--ink-3)" }}>
                    <span>共 {filteredSelected.length} 人 · 第 {safeSelPage + 1} / {selTotalPages} 页</span>
                    <div style={{ display: "flex", gap: 6 }}>
                      <button type="button" className="btn btn-sm" disabled={safeSelPage <= 0} onClick={() => setSelectedContactPage((p) => Math.max(0, p - 1))}>
                        上一页
                      </button>
                      <button type="button" className="btn btn-sm" disabled={safeSelPage >= selTotalPages - 1} onClick={() => setSelectedContactPage((p) => Math.min(selTotalPages - 1, p + 1))}>
                        下一页
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* SUB-VIEW 2: INLINE CRM / CONTACTS BROWSER WITH TAGS + INVITABLE FILTER + BATCH IMPORT */}
            {contactSubView === "crm" && (
              <div style={{ display: "grid", gap: 9 }}>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                  <select className="select select-sm" style={{ width: 112 }} value={libContactKind} onChange={(e) => setLibContactKind(e.target.value as any)}>
                    <option value="all">全部库</option>
                    <option value="customer">正式客户</option>
                    <option value="contact">采集联系人</option>
                  </select>
                  <input
                    className="input input-sm"
                    style={{ flex: 1, minWidth: 160 }}
                    value={libContactSearch}
                    onChange={(e) => setLibContactSearch(e.target.value)}
                    placeholder="搜索 @username / 昵称 / 来源群 / UID..."
                  />
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12, cursor: "pointer", whiteSpace: "nowrap" }}>
                    <input className="chk" type="checkbox" checked={libContactInvitableOnly} onChange={(e) => setLibContactInvitableOnly(e.target.checked)} />
                    仅看可邀请
                  </label>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12, cursor: "pointer", whiteSpace: "nowrap" }}>
                    <input className="chk" type="checkbox" checked={libContactRequireUser} onChange={(e) => setLibContactRequireUser(e.target.checked)} />
                    仅有 @用户名
                  </label>
                </div>

                {/* Clickable CRM Tag Pills */}
                {libContactAvailableTags.length > 0 && (
                  <div style={{ display: "flex", gap: 5, flexWrap: "wrap", alignItems: "center" }}>
                    <span style={{ fontSize: 11.5, color: "var(--ink-3)" }}>标签筛选：</span>
                    {libContactAvailableTags.slice(0, 16).map((tg) => {
                      const on = libContactTags.includes(tg.name);
                      return (
                        <button
                          key={tg.name}
                          type="button"
                          onClick={() =>
                            setLibContactTags((prev) =>
                              prev.includes(tg.name) ? prev.filter((x) => x !== tg.name) : [...prev, tg.name],
                            )
                          }
                          style={{
                            padding: "2px 8px",
                            borderRadius: 999,
                            fontSize: 11.5,
                            border: on ? "1px solid var(--brand)" : "1px solid var(--border)",
                            background: on ? "var(--brand-tint)" : "var(--surface-2)",
                            color: on ? "var(--brand)" : "var(--ink-2)",
                            fontWeight: on ? 600 : 400,
                            cursor: "pointer",
                          }}
                        >
                          {tg.name} ({tg.count})
                        </button>
                      );
                    })}
                    {libContactTags.length > 0 && (
                      <button type="button" className="btn btn-sm btn-ghost" style={{ height: 22, fontSize: 11 }} onClick={() => setLibContactTags([])}>
                        清除标签
                      </button>
                    )}
                  </div>
                )}

                {/* Batch Action Strip */}
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, flexWrap: "wrap", fontSize: 12 }}>
                  <span style={{ color: "var(--ink-2)" }}>
                    当前筛选匹配 <strong className="mono">{libContactTotal.toLocaleString()}</strong> 人
                    {libContactLoading && <span style={{ marginLeft: 6, color: "var(--ink-3)" }}>加载中...</span>}
                  </span>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={libContacts.length === 0}
                      onClick={() => {
                        const pageRefs = libContacts
                          .map((c) => (c.handle && c.handle !== "-" ? c.handle : c.telegram_user_id || ""))
                          .filter(Boolean);
                        addContacts(pageRefs);
                        notify(`已加入本页 ${pageRefs.length} 名联系人`, "ok");
                      }}
                    >
                      导入本页 ({libContacts.length})
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={libContactExporting || libContactTotal === 0}
                      onClick={() => void handleBatchImportFromCrm(Math.min(500, Math.max(200, libContactTotal)))}
                    >
                      {libContactExporting ? "导入中..." : `按筛选一键导入${libContactTotal > 500 ? "前 500 人" : `全部 (${libContactTotal})`}`}
                    </button>
                    {libContactTotal > 500 && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={libContactExporting}
                        onClick={() => void handleBatchImportFromCrm(1500)}
                      >
                        导入前 1500 人
                      </button>
                    )}
                  </div>
                </div>

                {/* CRM Contact List */}
                <div style={{ maxHeight: 270, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 8, background: "var(--surface-1)" }}>
                  {libContacts.length === 0 ? (
                    <div style={{ padding: "28px 14px", textAlign: "center", fontSize: 12, color: "var(--ink-3)" }}>
                      {libContactLoading ? "正在检索客户/联系人库..." : "当前筛选条件下暂无联系人"}
                    </div>
                  ) : (
                    libContacts.map((c) => {
                      const ref = c.handle && c.handle !== "-" ? c.handle : c.telegram_user_id || "";
                      const picked = Boolean(ref && contactSet.has(ref.toLowerCase()));
                      const blocked = c.can_invite === false;
                      return (
                        <div
                          key={c.id}
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            gap: 8,
                            padding: "6px 10px",
                            borderBottom: "1px solid var(--border)",
                            fontSize: 12,
                            background: picked ? "rgba(37,99,235,0.045)" : undefined,
                          }}
                        >
                          <div style={{ minWidth: 0, flex: 1 }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                              <strong style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: 160 }}>
                                {c.name || ref || "未命名"}
                              </strong>
                              {ref && <span className="mono" style={{ color: "var(--brand)", fontSize: 11.5 }}>{ref}</span>}
                              {blocked ? (
                                <span className="pill danger" style={{ height: 17, fontSize: 10 }} title={c.can_invite_reason || "不可邀请"}>受限</span>
                              ) : c.can_invite === true ? (
                                <span className="pill ok" style={{ height: 17, fontSize: 10 }}>可邀请</span>
                              ) : null}
                              {(c.tags || []).slice(0, 3).map((t) => (
                                <span key={t} className="pill" style={{ height: 17, fontSize: 10 }}>{t}</span>
                              ))}
                            </div>
                            {c.source && (
                              <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                来源：{c.source}
                              </div>
                            )}
                          </div>
                          <button
                            type="button"
                            className={`btn btn-sm ${picked ? "" : "btn-primary"}`}
                            disabled={!ref}
                            style={{ height: 24, padding: "0 9px", fontSize: 11, flexShrink: 0 }}
                            onClick={() => (picked ? removeContact(ref) : addContacts([ref]))}
                          >
                            {picked ? "✓ 已选" : "+ 添加"}
                          </button>
                        </div>
                      );
                    })
                  )}
                </div>

                {/* Pagination */}
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 12, color: "var(--ink-3)" }}>
                  <span>第 {libContactPage + 1} / {crmTotalPages} 页</span>
                  <div style={{ display: "flex", gap: 6 }}>
                    <button type="button" className="btn btn-sm" disabled={libContactPage <= 0 || libContactLoading} onClick={() => setLibContactPage((p) => Math.max(0, p - 1))}>
                      上一页
                    </button>
                    <button type="button" className="btn btn-sm" disabled={libContactPage >= crmTotalPages - 1 || libContactLoading} onClick={() => setLibContactPage((p) => Math.min(crmTotalPages - 1, p + 1))}>
                      下一页
                    </button>
                  </div>
                </div>
              </div>
            )}

            {/* SUB-VIEW 3: GENEROUS PASTE + FILE UPLOAD */}
            {contactSubView === "paste" && (
              <div style={{ display: "grid", gap: 10 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <span style={{ fontSize: 12, color: "var(--ink-2)" }}>
                    每行一个 <span className="mono">@username</span> 或数字 <span className="mono">user_id</span>（也支持逗号分隔）
                  </span>
                  <label className="btn btn-sm" style={{ cursor: "pointer" }}>
                    <Icon name="upload" size={13} /> 上传 .txt / .csv 名单
                    <input type="file" accept=".txt,.csv" hidden onChange={(e) => { void handleUploadTextList(e.target.files, "contact_list"); e.target.value = ""; }} />
                  </label>
                </div>
                <textarea
                  className="textarea mono"
                  style={{ minHeight: 180 }}
                  value={pasteContactsText}
                  onChange={(e) => setPasteContactsText(e.target.value)}
                  placeholder={"@alice_web3\n@bob_seller\n1234567890"}
                />
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
                    已识别 <strong className="mono">{pastePreview.length}</strong> 个待导入联系人
                  </span>
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    disabled={pastePreview.length === 0}
                    onClick={() => {
                      const before = contacts.length;
                      const merged = Array.from(new Set([...contacts, ...pastePreview]));
                      setField("contact_list", merged);
                      setPasteContactsText("");
                      notify(`已导入 ${merged.length - before} 人（当前名单共 ${merged.length} 人）`, "ok");
                      setContactSubView("selected");
                    }}
                  >
                    确认加入待邀请名单 ({pastePreview.length})
                  </button>
                </div>
              </div>
            )}
          </div>
        );
      }

      if (tab === "runtime") {
        return renderRecordsTab();
      }

      const selGrp =
        accountGroups.find((g) => g.id === cfg.account_group_id) ||
        (groupName ? accountGroups.find((g) => g.name === groupName) : undefined);
      const effAccGroupId = cfg.account_group_id || selGrp?.id || "";
      const isChannelTarget = (cfg.target_kind || "group") === "channel";
      const rawStrat = String(cfg.account_prepare_strategy || "smart_direct_join");
      const effStrat = isChannelTarget
        ? "sliding_admin_pool"
        : rawStrat === "auto_join_admin" || rawStrat === "rotating_invite" || rawStrat === "hierarchical_admin"
          ? "sliding_admin_pool"
          : rawStrat;
      const needsCreator = isChannelTarget || effStrat === "sliding_admin_pool";
      const showOptionalCreator = effStrat === "smart_direct_join";
      const poolCnt = selGrp?.account_count || 0;
      const roundCap = Math.max(1, poolCnt || 1) * Number(cfg.invites_per_account || 15);
      const strategyDesc =
        effStrat === "smart_direct_join"
          ? "优先复用已在群内的号，未入群小号按间隔自动入群后直接以普通成员身份拉人（零主控提权风险、不受 50 管理员上限限制）；仅遇禁拉群且配置了主控号时自动临时提权。"
          : effStrat === "existing_members_only"
            ? "仅调度已在目标群内的持有号拉人，零入群动作、零管理员授权动作，启动最快、最稳。"
            : "主控号按小型滑动窗口（≤10 席）临时授予最小拉人权限，每号拉满配额或触发限速后自动撤销管理员并补位下一号，避免触达 50 管理员上限。";

      return (
        <div style={{ display: "grid", gap: 12 }}>
          <div style={grid3}>
            <div><label className="field-label">任务名称</label><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：跨境大群批量拉新" /></div>
            <div>
              <label className="field-label">目标类型</label>
              <select
                className="select"
                value={cfg.target_kind || "group"}
                onChange={(e) => {
                  const nextKind = e.target.value;
                  setField("target_kind", nextKind);
                  if (nextKind === "channel") {
                    setField("account_prepare_strategy", "sliding_admin_pool");
                  } else if (nextKind === "group" && effStrat === "sliding_admin_pool") {
                    setField("account_prepare_strategy", "smart_direct_join");
                  }
                }}
              >
                <option value="group">群组 (Supergroup)</option>
                <option value="channel">频道 (Channel · 限前200人)</option>
              </select>
            </div>
            <div><label className="field-label">目标群 / 频道链接</label><input className="input mono" value={cfg.group_link || ""} onChange={(e) => setField("group_link", e.target.value)} placeholder="@target_group 或 https://t.me/..." /></div>
          </div>

          {isChannelTarget && (
            <div
              style={{
                padding: "8px 11px",
                borderRadius: 8,
                background: "rgba(245,158,11,0.09)",
                border: "1px solid rgba(245,158,11,0.3)",
                fontSize: 12,
                color: "var(--warn)",
              }}
            >
              提示：Telegram 广播频道仅允许管理员拉取前 <strong>200 名</strong>订阅者，超过 200 人后接口将无法继续邀请；必须指定拥有授权权限的主控账号。
            </div>
          )}

          <div style={grid2}>
            <div>
              <label className="field-label" style={{ display: "inline-flex", alignItems: "center" }}>
                执行账号分组 / 邀请号池
                <span className="help-tip">
                  <button type="button" className="help-tip-btn" aria-label="执行账号分组说明">?</button>
                  <div className="help-tip-pop">
                    <strong>执行账号分组（干活拉人号池）</strong>
                    <p><strong>作用：</strong>实际负责「进群 + 执行邀请」的账号池，建议放入普通拉人小号（勿放重要主号）。</p>
                    <p><strong>如何运作：</strong>系统按「并发账号上限」自动调配组内账号上线并优先复用已在群的号；每号按设定间隔拉人，拉满配额或遇限速自动冷却，由组内下一号无缝补位，名单不丢失。</p>
                  </div>
                </span>
              </label>
              <select
                className="select"
                value={effAccGroupId}
                onChange={(e) => {
                  setField("account_group_id", e.target.value);
                  const hit = accountGroups.find((g) => g.id === e.target.value);
                  if (hit) setGroupName(hit.name);
                }}
              >
                <option value="">选择执行账号组</option>
                {accountGroups.map((g) => <option key={g.id} value={g.id}>{g.name}（{g.account_count} 号）</option>)}
              </select>
            </div>
            {(needsCreator || showOptionalCreator) && (() => {
              const selectedCreator = accounts.find((a) => a.id === cfg.creator_account_id) || null;
              const qLow = creatorSearch.trim().toLowerCase();
              const creatorCandidates = accounts
                .filter((a) => {
                  if (creatorGroupFilter !== "all" && a.group_name !== creatorGroupFilter) return false;
                  if (creatorOnlineOnly && !a.live_connected) return false;
                  if (qLow) {
                    const hay = `${a.display_name || ""} ${a.handle || ""} ${a.phone || ""} ${a.group_name || ""}`.toLowerCase();
                    if (!hay.includes(qLow)) return false;
                  }
                  return true;
                })
                .sort((a, b) => {
                  if (a.id === cfg.creator_account_id) return -1;
                  if (b.id === cfg.creator_account_id) return 1;
                  if (a.live_connected !== b.live_connected) return a.live_connected ? -1 : 1;
                  return (b.joined_group_count || 0) - (a.joined_group_count || 0);
                });
              const shownCreators = creatorCandidates.slice(0, 60);
              return (
                <div style={{ position: "relative" }}>
                  <label className="field-label" style={{ display: "inline-flex", alignItems: "center" }}>
                    {needsCreator ? "主控账号（必填 · 用于临时授拉人权）" : "备用主控账号（可选 · 遇禁拉群时自动提权）"}
                    <span className="help-tip">
                      <button type="button" className="help-tip-btn" aria-label="主控账号说明">?</button>
                      <div className="help-tip-pop align-right">
                        <strong>主控账号（群主 / 授权管理员）</strong>
                        <p><strong>作用：</strong>仅负责给执行小号「临时授予 / 撤销拉人管理员权限」，主控号本身不直接高频拉人，避免主号被风控。</p>
                        <p><strong>何时需要：</strong>① 普通允许成员拉人的群无需填写；② 群关闭普通成员拉人时，填上后可自动临时提权继续拉；③ 广播频道（限前 200 人）或滑动提权模式必填。系统每次最多同时授 ≤10 个临时拉人席位，用完或限速即自动撤权。</p>
                      </div>
                    </span>
                  </label>

                  {/* Searchable Creator Trigger Box */}
                  <div
                    role="button"
                    tabIndex={0}
                    onClick={() => setCreatorPickerOpen((v) => !v)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setCreatorPickerOpen((v) => !v);
                      }
                    }}
                    className="input"
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 8,
                      cursor: "pointer",
                      borderColor: creatorPickerOpen ? "var(--brand)" : undefined,
                    }}
                  >
                    <div style={{ minWidth: 0, flex: 1, display: "flex", alignItems: "center", gap: 6, overflow: "hidden" }}>
                      {selectedCreator ? (
                        <>
                          <span
                            style={{
                              width: 7,
                              height: 7,
                              borderRadius: 99,
                              flexShrink: 0,
                              background: selectedCreator.live_connected ? "var(--ok)" : "var(--ink-3)",
                            }}
                          />
                          <strong style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", fontSize: 13 }}>
                            {selectedCreator.display_name}
                          </strong>
                          <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                            {selectedCreator.handle && selectedCreator.handle !== "-" ? selectedCreator.handle : selectedCreator.phone}
                          </span>
                          <span className="pill" style={{ height: 18, fontSize: 10, flexShrink: 0 }}>
                            {selectedCreator.group_name}
                          </span>
                        </>
                      ) : (
                        <span style={{ color: "var(--ink-3)", fontSize: 12.5, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                          {needsCreator ? "点击按手机号 / 昵称 / 分组搜索主控号..." : "不配置（点击可搜索选择备用主控号）"}
                        </span>
                      )}
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 4, flexShrink: 0 }}>
                      {selectedCreator && (
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          style={{ height: 22, padding: "0 6px", fontSize: 11 }}
                          title="清除已选主控账号"
                          onClick={(e) => {
                            e.stopPropagation();
                            setField("creator_account_id", "");
                          }}
                        >
                          清除
                        </button>
                      )}
                      <span style={{ fontSize: 11, color: "var(--ink-3)" }}>{creatorPickerOpen ? "▲" : "▼"}</span>
                    </div>
                  </div>

                  {/* Inline Searchable Popover Panel */}
                  {creatorPickerOpen && (
                    <div
                      style={{
                        position: "absolute",
                        top: "calc(100% + 5px)",
                        right: 0,
                        left: isMobile ? 0 : undefined,
                        width: isMobile ? "100%" : "max(100%, 420px)",
                        zIndex: 85,
                        background: "var(--surface-1)",
                        border: "1px solid var(--border-strong)",
                        borderRadius: 10,
                        boxShadow: "var(--shadow-lg)",
                        padding: 10,
                        display: "grid",
                        gap: 8,
                      }}
                    >
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                        <input
                          className="input input-sm"
                          style={{ flex: 1, minWidth: 140 }}
                          autoFocus
                          value={creatorSearch}
                          onChange={(e) => setCreatorSearch(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Escape") setCreatorPickerOpen(false);
                          }}
                          placeholder="输入手机号 / @用户名 / 备注名搜索..."
                        />
                        <select
                          className="select select-sm"
                          style={{ width: 120 }}
                          value={creatorGroupFilter}
                          onChange={(e) => setCreatorGroupFilter(e.target.value)}
                        >
                          <option value="all">全部分组</option>
                          {accountGroups.map((g) => (
                            <option key={g.id} value={g.name}>{g.name} ({g.account_count})</option>
                          ))}
                        </select>
                      </div>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 11.5, color: "var(--ink-3)" }}>
                        <label style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer", color: "var(--ink-2)" }}>
                          <input className="chk" type="checkbox" checked={creatorOnlineOnly} onChange={(e) => setCreatorOnlineOnly(e.target.checked)} />
                          仅看当前在线
                        </label>
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          <span>匹配 <strong className="mono">{creatorCandidates.length}</strong> / {accounts.length} 号</span>
                          <button type="button" className="btn btn-sm btn-ghost" style={{ height: 20, padding: "0 6px", fontSize: 11 }} onClick={() => setCreatorPickerOpen(false)}>
                            收起
                          </button>
                        </div>
                      </div>
                      <div style={{ maxHeight: 220, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 8 }}>
                        {!needsCreator && (
                          <button
                            type="button"
                            onClick={() => {
                              setField("creator_account_id", "");
                              setCreatorPickerOpen(false);
                            }}
                            style={{
                              width: "100%",
                              textAlign: "left",
                              padding: "7px 10px",
                              borderBottom: "1px solid var(--border)",
                              background: !cfg.creator_account_id ? "var(--brand-tint)" : "transparent",
                              fontSize: 12,
                              color: "var(--ink-2)",
                            }}
                          >
                            不配置主控账号（默认普通成员免提权直拉）
                          </button>
                        )}
                        {shownCreators.length === 0 ? (
                          <div style={{ padding: "18px 10px", textAlign: "center", fontSize: 12, color: "var(--ink-3)" }}>
                            没有匹配的账号，请换个手机号、用户名或切换分组
                          </div>
                        ) : (
                          shownCreators.map((a) => {
                            const isPicked = a.id === cfg.creator_account_id;
                            return (
                              <button
                                key={a.id}
                                type="button"
                                onClick={() => {
                                  setField("creator_account_id", a.id);
                                  setCreatorPickerOpen(false);
                                }}
                                style={{
                                  width: "100%",
                                  textAlign: "left",
                                  padding: "7px 10px",
                                  borderBottom: "1px solid var(--border)",
                                  background: isPicked ? "var(--brand-tint)" : "transparent",
                                  display: "flex",
                                  justifyContent: "space-between",
                                  alignItems: "center",
                                  gap: 8,
                                }}
                              >
                                <div style={{ minWidth: 0, flex: 1 }}>
                                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                                    <span
                                      style={{
                                        width: 7,
                                        height: 7,
                                        borderRadius: 99,
                                        flexShrink: 0,
                                        background: a.live_connected ? "var(--ok)" : "var(--ink-3)",
                                      }}
                                    />
                                    <strong style={{ fontSize: 12.5, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                                      {a.display_name}
                                    </strong>
                                    <span className="pill" style={{ height: 17, fontSize: 10, flexShrink: 0 }}>
                                      {a.group_name}
                                    </span>
                                  </div>
                                  <div className="mono" style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 2 }}>
                                    {a.phone}{a.handle && a.handle !== "-" ? ` · ${a.handle}` : ""} · {a.joined_group_count || 0} 群
                                  </div>
                                </div>
                                <span style={{ fontSize: 11, color: isPicked ? "var(--brand)" : a.live_connected ? "var(--ok)" : "var(--ink-3)", flexShrink: 0, fontWeight: isPicked ? 600 : 400 }}>
                                  {isPicked ? "已选 ✓" : a.live_connected ? "在线" : "离线"}
                                </span>
                              </button>
                            );
                          })
                        )}
                      </div>
                      {creatorCandidates.length > shownCreators.length && (
                        <div style={{ fontSize: 11, color: "var(--ink-3)", textAlign: "center" }}>
                          仅显示前 {shownCreators.length} / {creatorCandidates.length} 个账号，输入手机号或备注名可精准定位
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })()}
          </div>

          <div style={{ padding: "8px 11px", borderRadius: 8, background: "var(--brand-tint)", fontSize: 12, display: "flex", gap: 14, flexWrap: "wrap" }}>
            <span>号池规模：<strong className="mono">{poolCnt} 号</strong></span>
            <span>单轮预计容量：<strong className="mono">{roundCap} 人</strong></span>
            <span>待邀请名单：<strong className="mono">{contacts.length} 人</strong></span>
            <span>预计轮次：<strong className="mono">{Math.max(1, Math.ceil(contacts.length / Math.max(1, roundCap)))} 轮</strong></span>
          </div>

          <div style={{ display: "grid", gap: 6 }}>
            <div style={grid2}>
              <div>
                <label className="field-label">执行策略</label>
                <select
                  className="select"
                  disabled={isChannelTarget}
                  value={effStrat}
                  onChange={(e) => setField("account_prepare_strategy", e.target.value)}
                >
                  <option value="smart_direct_join">智能免提权模式（推荐 · 直接入群拉人，受限再临时提权）</option>
                  <option value="existing_members_only">已有成员直拉模式（最稳 · 仅用已在目标群的号）</option>
                  <option value="sliding_admin_pool">滑动窗口主控提权模式（频道 / 禁拉群专用 · 用完自动降权）</option>
                </select>
              </div>
              <div style={{ display: "flex", alignItems: "flex-end", paddingBottom: 6 }}>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
                  <input className="chk" type="checkbox" checked={Boolean(cfg.enable_account_rotation)} onChange={(e) => setField("enable_account_rotation", e.target.checked)} />
                  启用账号冷却轮换 / 遇限速自动补位（不丢联系人）
                </label>
              </div>
            </div>
            <div style={{ fontSize: 11.5, color: "var(--ink-3)", lineHeight: 1.5 }}>{strategyDesc}</div>
          </div>

          <div style={grid3}>
            <div>
              <label className="field-label">每号邀请人数</label>
              <input className="input mono" type="number" min={1} value={cfg.invites_per_account ?? 15} onChange={(e) => setField("invites_per_account", Math.max(1, Number(e.target.value) || 1))} />
            </div>
            <div>
              <label className="field-label">邀请间隔（秒 · 自动 ±25% 抖动）</label>
              <input className="input mono" type="number" min={3} value={cfg.invite_interval_seconds ?? 45} onChange={(e) => setField("invite_interval_seconds", Math.max(3, Number(e.target.value) || 3))} />
            </div>
            <div>
              <label className="field-label">并发账号上限（建议 3~8）</label>
              <input className="input mono" type="number" min={1} max={15} value={cfg.max_concurrent_accounts ?? 5} onChange={(e) => setField("max_concurrent_accounts", Math.max(1, Math.min(15, Number(e.target.value) || 1)))} />
            </div>
          </div>

          <div style={grid3}>
            <div>
              <label className="field-label">限速冷却时间（小时）</label>
              <input className="input mono" type="number" min={1} value={cfg.account_cooldown_hours ?? 6} onChange={(e) => setField("account_cooldown_hours", Math.max(1, Number(e.target.value) || 1))} />
            </div>
            {effStrat !== "existing_members_only" && (
              <div>
                <label className="field-label">自动加入间隔（秒）</label>
                <input className="input mono" type="number" min={1} value={cfg.join_interval_seconds ?? 5} onChange={(e) => setField("join_interval_seconds", Math.max(1, Number(e.target.value) || 1))} />
              </div>
            )}
            {needsCreator && (
              <div>
                <label className="field-label">临时提权间隔（秒）</label>
                <input className="input mono" type="number" min={1} value={cfg.admin_setup_interval_seconds ?? 3} onChange={(e) => setField("admin_setup_interval_seconds", Math.max(1, Number(e.target.value) || 1))} />
              </div>
            )}
          </div>
        </div>
      );
    }

    // 6. BULK JOIN GROUPS
    if (kind === "bulk_join_groups") {
      return (
        <div style={{ display: "grid", gap: 12 }}>
          <div style={grid2}>
            <div><label className="field-label">任务名称</label><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：中东外贸新群批量入群" /></div>
            <div><label className="field-label">任务说明（可选）</label><input className="input" value={cfg.description || ""} onChange={(e) => setField("description", e.target.value)} placeholder="备注用途" /></div>
          </div>
          {renderAccountGroupsSelector()}
          <div style={grid3}>
            <div><label className="field-label">每群目标账号数</label><input className="input mono" type="number" min={1} value={cfg.target_accounts_per_group ?? 3} onChange={(e) => setField("target_accounts_per_group", Math.max(1, Number(e.target.value)))} /></div>
            <div><label className="field-label">加群间隔（秒）</label><input className="input mono" type="number" min={1} value={cfg.join_interval_seconds ?? 60} onChange={(e) => setField("join_interval_seconds", Math.max(1, Number(e.target.value)))} /></div>
            <div><label className="field-label">账号并发上限</label><input className="input mono" type="number" min={1} value={cfg.max_concurrent_accounts ?? 3} onChange={(e) => setField("max_concurrent_accounts", Math.max(1, Number(e.target.value)))} /></div>
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
              <input className="chk" type="checkbox" checked={Boolean(cfg.enable_account_rotation)} onChange={(e) => setField("enable_account_rotation", e.target.checked)} />
              启用账号冷却轮换（防批量加群触发 FLOOD_WAIT）
            </label>
            {isEdit && <button type="button" className="btn btn-sm" onClick={handleResetRuntime}>重置未成功状态</button>}
          </div>
        </div>
      );
    }

    // 7. ACCOUNT NURTURE (定时轮换拟人养号)
    const na = cfg.nurture_actions_config || {};
    if (tab === "runtime") {
      return renderRecordsTab();
    }

    const nurtureSelGroupIds: string[] = Array.isArray(cfg.account_group_ids) ? cfg.account_group_ids : [];
    const nurturePoolCount = accountGroups
      .filter((g) => nurtureSelGroupIds.includes(g.id))
      .reduce((acc, g) => acc + (g.account_count || 0), 0);
    const nurtureBatchSize = Math.max(1, Number(cfg.nurture_online_batch_size || 15));
    const nurtureDurationMin = Math.max(5, Number(cfg.nurture_online_duration_minutes || cfg.nurture_rotation_interval_minutes || 45));
    const nurtureBatchCount = nurturePoolCount > 0 ? Math.max(1, Math.ceil(nurturePoolCount / nurtureBatchSize)) : 0;
    const nurtureRoundMins = nurtureBatchCount * nurtureDurationMin;
    const needsSpeechConfig = Boolean(na.send_message_to_group) || Boolean(na.reply_to_group_messages);

    return (
      <div style={{ display: "grid", gap: 12 }}>
        <div>
          <label className="field-label">任务名称</label>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：欧美新号每日拟人养号" />
        </div>

        <div>
          <label className="field-label">养号策略预设（点击一键联动节奏与动作）</label>
          <div style={grid3}>
            {Object.entries(NURTURE_PRESETS).map(([sid, p]) => (
              <button
                key={sid}
                type="button"
                className={`risk-opt ${(cfg.nurture_strategy || "moderate") === sid ? "active" : ""}`}
                style={{ padding: "8px 10px" }}
                onClick={() =>
                  setCfg((prev) => ({
                    ...prev,
                    nurture_strategy: sid,
                    nurture_online_batch_size: p.batch,
                    nurture_online_duration_minutes: p.duration,
                    nurture_rotation_interval_minutes: p.duration,
                    nurture_actions_config: {
                      ...(prev.nurture_actions_config || {}),
                      ...p.actions,
                      action_interval_seconds: p.actionInterval,
                      max_actions_per_batch: p.maxActions,
                    },
                  }))
                }
              >
                <strong style={{ fontSize: 12.5 }}>{p.label}</strong>
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>{p.desc}</span>
              </button>
            ))}
          </div>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(4, minmax(0, 1fr))", gap: 8 }}>
          <div>
            <label className="field-label" style={{ display: "inline-flex", alignItems: "center" }}>
              每批并发在线数
              <span className="help-tip">
                <button type="button" className="help-tip-btn" aria-label="每批并发在线数说明">?</button>
                <div className="help-tip-pop">
                  <strong>分批轮换上线机制</strong>
                  <p>从所选分组号池中每次只上线该数量的账号（建议 8~25 号），避免同时上线过多导致资源拥挤或风控集中；养完本批后自动下线并切换下一批。</p>
                </div>
              </span>
            </label>
            <input
              className="input mono"
              type="number"
              min={1}
              max={50}
              value={cfg.nurture_online_batch_size ?? 15}
              onChange={(e) => setField("nurture_online_batch_size", Math.max(1, Math.min(50, Number(e.target.value) || 1)))}
            />
          </div>
          <div>
            <label className="field-label" style={{ display: "inline-flex", alignItems: "center" }}>
              每批轮换时长（分）
              <span className="help-tip">
                <button type="button" className="help-tip-btn" aria-label="每批轮换时长说明">?</button>
                <div className="help-tip-pop">
                  <strong>每批在线保持时间</strong>
                  <p>每批账号上线后保持在线并执行拟人互动的时长，到点后自动将本批临时上线的小号干净下线，并无缝切换下一批账号。</p>
                </div>
              </span>
            </label>
            <input
              className="input mono"
              type="number"
              min={5}
              max={240}
              value={nurtureDurationMin}
              onChange={(e) => {
                const v = Math.max(5, Math.min(240, Number(e.target.value) || 30));
                setCfg((prev) => ({
                  ...prev,
                  nurture_online_duration_minutes: v,
                  nurture_rotation_interval_minutes: v,
                }));
              }}
            />
          </div>
          <div>
            <label className="field-label" style={{ display: "inline-flex", alignItems: "center" }}>
              单号动作间隔（秒）
              <span className="help-tip">
                <button type="button" className="help-tip-btn" aria-label="动作间隔说明">?</button>
                <div className="help-tip-pop align-right">
                  <strong>拟人动作间隔（自动 ±30% 抖动）</strong>
                  <p>单个账号连续两次互动（如阅读→点赞→发言）之间的平均等待秒数，实际执行会自动叠加随机抖动模拟真人节奏。</p>
                </div>
              </span>
            </label>
            <input
              className="input mono"
              type="number"
              min={15}
              max={3600}
              value={na.action_interval_seconds ?? 90}
              onChange={(e) => setNested("nurture_actions_config", "action_interval_seconds", Math.max(15, Number(e.target.value) || 60))}
            />
          </div>
          <div>
            <label className="field-label" style={{ display: "inline-flex", alignItems: "center" }}>
              单号单批动作上限
              <span className="help-tip">
                <button type="button" className="help-tip-btn" aria-label="动作上限说明">?</button>
                <div className="help-tip-pop align-right">
                  <strong>单批防过度互动上限</strong>
                  <p>每个账号在单批次在线期间最多执行的互动次数（含读消息/点赞/发言/回复），做满后静默挂机直到本批轮换结束。</p>
                </div>
              </span>
            </label>
            <input
              className="input mono"
              type="number"
              min={1}
              max={30}
              value={na.max_actions_per_batch ?? 5}
              onChange={(e) => setNested("nurture_actions_config", "max_actions_per_batch", Math.max(1, Math.min(30, Number(e.target.value) || 5)))}
            />
          </div>
        </div>

        {renderAccountGroupsSelector()}

        {nurturePoolCount > 0 && (
          <div style={{ padding: "8px 11px", borderRadius: 8, background: "var(--brand-tint)", fontSize: 12, display: "flex", gap: 14, flexWrap: "wrap" }}>
            <span>养号池规模：<strong className="mono">{nurturePoolCount}</strong> 号</span>
            <span>轮换批数：<strong className="mono">{nurtureBatchCount}</strong> 批</span>
            <span>完整一轮预计：<strong className="mono">{nurtureRoundMins >= 60 ? `${(nurtureRoundMins / 60).toFixed(1)} 小时` : `${nurtureRoundMins} 分钟`}</strong></span>
            <span style={{ color: "var(--ink-2)" }}>自动避让运行中的业务任务与失效号</span>
          </div>
        )}

        <div style={grid2}>
          <div>
            <label className="field-label" style={{ display: "inline-flex", alignItems: "center" }}>
              互动群来源模式
              <span className="help-tip">
                <button type="button" className="help-tip-btn" aria-label="互动群来源说明">?</button>
                <div className="help-tip-pop">
                  <strong>免配目标群也能养号</strong>
                  <p><strong>智能优先（默认）：</strong>配置了「目标群」就优先在目标群互动；未配置时自动使用每个账号自身已加入的群资产进行养号。</p>
                  <p><strong>仅养自身已加群：</strong>零加群风险，完全免配目标群，只在账号已加入的群内浏览/点赞/发言。</p>
                  <p><strong>仅使用目标群池：</strong>严格只在「目标群」标签指定的公共养号群池内互动。</p>
                </div>
              </span>
            </label>
            <select
              className="select"
              value={cfg.nurture_group_source || "auto"}
              onChange={(e) => setField("nurture_group_source", e.target.value)}
            >
              <option value="auto">智能优先（有目标群用目标群，无则养账号已加群）</option>
              <option value="own_groups">仅养账号自身已加群（免配目标群 · 最安全）</option>
              <option value="target_pool">仅使用「目标群」列表内的养号群池</option>
            </select>
          </div>
          {needsSpeechConfig && (
            <div>
              <label className="field-label">发言 / 回复内容生成方式</label>
              <select
                className="select"
                value={na.message_generation_mode || "ai"}
                onChange={(e) => setNested("nurture_actions_config", "message_generation_mode", e.target.value)}
              >
                <option value="ai">AI 结合群聊上下文自然生成（推荐）</option>
                <option value="template">随机选用消息模板</option>
              </select>
            </div>
          )}
        </div>

        <div style={{ display: "grid", gap: 6 }}>
          <label className="field-label" style={{ marginBottom: 0 }}>拟人互动动作类型（全部已接通真实执行）</label>
          <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: 12.5 }}>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(na.read_messages)} onChange={(e) => setNested("nurture_actions_config", "read_messages", e.target.checked)} />阅读群消息</label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(na.react_to_messages)} onChange={(e) => setNested("nurture_actions_config", "react_to_messages", e.target.checked)} />随机表情点赞</label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(na.send_message_to_group)} onChange={(e) => setNested("nurture_actions_config", "send_message_to_group", e.target.checked)} />在群里发言</label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}><input className="chk" type="checkbox" checked={Boolean(na.reply_to_group_messages)} onChange={(e) => setNested("nurture_actions_config", "reply_to_group_messages", e.target.checked)} />回复群消息</label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }} title="开启后每号每批最多错峰加入 1 个目标群，防新号加群过猛">
              <input className="chk" type="checkbox" checked={Boolean(na.join_group)} onChange={(e) => setNested("nurture_actions_config", "join_group", e.target.checked)} />
              加入新群组 <span style={{ fontSize: 11, color: "var(--ink-3)" }}>(每批≤1群)</span>
            </label>
          </div>
          {!na.join_group && (cfg.targets || []).some((t: string) => /\/\+|\bjoinchat\//i.test(String(t || ""))) && (
            <div style={{ fontSize: 11.5, color: "var(--warn)", padding: "6px 9px", borderRadius: 7, background: "rgba(245,158,11,0.08)", border: "1px solid rgba(245,158,11,0.28)" }}>
              提示：目标群中包含私有邀请链接（`t.me/+...`）。如果小号尚未加入该私有群，请勾选上方「加入新群组」以便自动错峰进群，或先完成加群后再开始养号。
            </div>
          )}
        </div>

        {needsSpeechConfig && (
          na.message_generation_mode === "ai" ? (
            <div>
              <label className="field-label">养号 AI 提示词（自动附带群内近期聊天上下文）</label>
              <textarea
                className="textarea"
                value={na.ai_prompt || ""}
                onChange={(e) => setNested("nurture_actions_config", "ai_prompt", e.target.value)}
                placeholder="例如：你是一个对该话题感兴趣的普通群友，用简短自然的口语附和讨论，不发广告。"
              />
            </div>
          ) : (
            <div>
              <label className="field-label">养号消息模板（每行一条随机发送，发送前自动模拟打字）</label>
              <textarea
                className="textarea"
                value={na.message_templates || ""}
                onChange={(e) => setNested("nurture_actions_config", "message_templates", e.target.value)}
              />
            </div>
          )
        )}
      </div>
    );
  };

  const km = taskKinds.find((k) => k.id === kind) || taskKinds[0];

  if (pickingKind) {
    return (
      <div className="overlay-backdrop">
        <div
          className="modal-panel"
          style={{ maxWidth: isMobile ? "100%" : 640, width: "100%" }}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="sheet-handle" />
          <div className="modal-head">
            <div>
              <strong>选择要新建的任务类型</strong>
              <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>点击任一类型进入对应的专属配置面板</div>
            </div>
            <button type="button" className="btn btn-sm btn-ghost" onClick={onClose}><Icon name="close" /></button>
          </div>
          <div className="modal-body" style={{ overflowY: "auto", maxHeight: isMobile ? "72dvh" : "68vh" }}>
            <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr", gap: 9 }}>
              {taskKinds.map((tk) => (
                <button key={tk.id} type="button" className="kind-card" onClick={() => handleKindChange(tk.id)}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <div className={`kind-icon ${tk.ai ? "ai" : ""}`}><Icon name={tk.icon} size={15} /></div>
                    <span className="pill" style={{ height: 19, fontSize: 10 }}>{tk.continuous ? "持续服务" : "批处理"}</span>
                  </div>
                  <strong style={{ fontSize: 13.5 }}>{tk.name}</strong>
                  <span style={{ fontSize: 11.5, color: "var(--ink-2)" }}>{tk.desc}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    );
  }

  const topMetrics = (detail?.metrics || editTask?.metrics || {}) as Record<string, any>;
  const topIsRunning = liveStatus === "running";
  const topDone = Number(topMetrics.done ?? 0);
  const topConfirmed = Number(topMetrics.confirmed ?? recByStatus.confirmed ?? 0);
  const topManualVerify = Number(topMetrics.manual_verify ?? recByStatus.manual_verify ?? 0);
  const topPendingAppr = Number(topMetrics.pending_approval ?? recByStatus.pending_review ?? 0);
  const topFailed = Number(topMetrics.failed ?? recByStatus.failed ?? 0);
  const topSkipped = Number(topMetrics.skipped ?? recByStatus.skipped ?? 0);
  const topProcessed = Math.max(Number(topMetrics.processed ?? 0), topDone + topManualVerify + topPendingAppr + topFailed + topSkipped);
  const topTotal = Number(topMetrics.total ?? topMetrics.groups_total ?? (cfg.targets || []).length ?? 0);
  const topPct = topTotal > 0 ? Math.min(100, Math.round((topProcessed / topTotal) * 100)) : 0;
  const topRunningRecs = Number(recByStatus.running ?? 0);
  const topActiveConc = Number(topMetrics.active_concurrency ?? 0);
  const topBatchSize = Number(
    topMetrics.batch_size ??
      (kind === "bulk_join_groups" || kind === "bulk_invite"
        ? cfg.max_concurrent_accounts
        : cfg.asset_group_message_config?.batch_size) ??
      0,
  );
  const topSegTotal = Math.max(1, topTotal);
  const topDonePct = Math.min(100, (topDone / topSegTotal) * 100);
  const topManualPct = kind === "bulk_join_groups" ? Math.min(Math.max(0, 100 - topDonePct), (topManualVerify / topSegTotal) * 100) : 0;
  const topWarnPct = Math.min(Math.max(0, 100 - topDonePct - topManualPct), ((topSkipped + (kind === "bulk_join_groups" ? topPendingAppr : 0)) / topSegTotal) * 100);
  const topFailPct = Math.min(Math.max(0, 100 - topDonePct - topManualPct - topWarnPct), (topFailed / topSegTotal) * 100);
  const topRunPct = topIsRunning ? Math.min(Math.max(0, 100 - topDonePct - topManualPct - topWarnPct - topFailPct), topRunningRecs > 0 ? (topRunningRecs / topSegTotal) * 100 : topProcessed === 0 ? 4 : 0) : 0;
  const topLiveMsg = String(topMetrics.live_message || "").trim();
  const topNextRaw = topIsRunning ? String(topMetrics.next_run_at || "").trim() : "";
  let topNextRemainSec = 0;
  if (topNextRaw) {
    const iso = /[zZ]$|[+-]\d\d:\d\d$/.test(topNextRaw) ? topNextRaw : `${topNextRaw}Z`;
    const ms = Date.parse(iso);
    if (!Number.isNaN(ms)) topNextRemainSec = Math.max(0, Math.ceil((ms - nowTs) / 1000));
  }
  const topCountdownText =
    topNextRemainSec > 0
      ? `${String(Math.floor(topNextRemainSec / 60)).padStart(2, "0")}:${String(topNextRemainSec % 60).padStart(2, "0")}`
      : "";
  const topStatusMeta =
    liveStatus === "running"
      ? { label: "运行中", cls: "ok", bg: "rgba(16,185,129,0.08)", border: "rgba(16,185,129,0.28)", accent: "var(--ok)" }
      : liveStatus === "paused"
        ? { label: "已暂停", cls: "warn", bg: "rgba(245,158,11,0.08)", border: "rgba(245,158,11,0.28)", accent: "var(--warn)" }
        : liveStatus === "completed"
          ? { label: "已完成", cls: "brand", bg: "rgba(37,99,235,0.07)", border: "rgba(37,99,235,0.25)", accent: "var(--brand)" }
          : { label: "草稿未启动", cls: "", bg: "var(--surface-2)", border: "var(--border)", accent: "var(--ink-2)" };

  return (
    <div className="overlay-backdrop">
      <div
        className="modal-panel"
        style={{ maxWidth: isMobile ? "100%" : 860, width: "100%", maxHeight: isMobile ? "92dvh" : "88vh" }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sheet-handle" />
        <div className="modal-head" style={{ flexWrap: "wrap", gap: 8 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 9, minWidth: 0 }}>
            <div className={`kind-icon ${km.ai ? "ai" : ""}`} style={{ width: 28, height: 28, flexShrink: 0 }}>
              <Icon name={km.icon} size={14} />
            </div>
            <div style={{ minWidth: 0 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 7, flexWrap: "wrap" }}>
                <strong>{isEdit ? `编辑与监控 · ${editTask?.name}` : `新建任务 · ${km.name}`}</strong>
                {isEdit && (
                  <span className={`pill ${topStatusMeta.cls}`} style={{ height: 22, fontWeight: 600 }}>
                    <i className="dot" />
                    {topStatusMeta.label}
                  </span>
                )}
              </div>
              <div style={{ fontSize: 11, color: "var(--ink-3)" }}>{km.desc}</div>
            </div>
          </div>
          <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
            {isEdit && editTask && liveStatus !== "completed" && (
              <button
                type="button"
                className={`btn btn-sm ${topIsRunning ? "btn-danger" : "btn-primary"}`}
                disabled={togglingTask}
                onClick={async () => {
                  const willStart = liveStatus !== "running";
                  setTogglingTask(true);
                  try {
                    // Auto-save any unsaved form edits (e.g. newly added keywords) before starting!
                    if (willStart) {
                      try {
                        const cleanName = name.trim() || editTask.name;
                        await apiRequest<TaskItem>(`/api/saas/tasks/${editTask.id}`, {
                          method: "PUT",
                          body: JSON.stringify({
                            name: cleanName,
                            group_name: groupName,
                            config: cfg,
                            attachment_file_ids: attachmentIds,
                          }),
                        });
                      } catch {
                        // proceed with toggle even if save had transient error
                      }
                    }
                    const toggleRes = await onToggleTask(editTask.id);
                    if (toggleRes && toggleRes.preflight_failed) {
                      if (kind === "group_engagement") {
                        const errList = (toggleRes.preflight_errors || []) as Array<any>;
                        setEngAccHealth((prev) => {
                          const next = { ...prev };
                          for (const e of errList) {
                            if (e.account_id) {
                              next[e.account_id] = {
                                ok: false,
                                live_connected: false,
                                risk_code: e.risk_code || "FAILED",
                                message: e.message || e.reason || "上线校验失败",
                              };
                            }
                          }
                          return next;
                        });
                        setTab("groups");
                        setEngSubView("selected");
                      } else if (kind === "bulk_invite") {
                        const errList = (toggleRes.preflight_errors || []) as Array<any>;
                        setPreflightResult({
                          ok: false,
                          summary: toggleRes.preflight_message || "批量邀请启动前校验未通过（已暂停启动）",
                          errors: errList,
                          checks: toggleRes.preflight_checks || [],
                        });
                        const needContacts = errList.some((e) => e?.fix_hint === "pick_contacts");
                        setTab(needContacts ? "contacts" : "basic");
                      } else if (kind === "account_nurture") {
                        const errList = (toggleRes.preflight_errors || []) as Array<any>;
                        setPreflightResult({
                          ok: false,
                          summary: toggleRes.preflight_message || "养号启动前校验未通过（已暂停启动）",
                          errors: errList,
                          checks: toggleRes.preflight_checks || [],
                        });
                        const needTargets = errList.some((e) => e?.fix_hint === "pick_targets");
                        setTab(needTargets ? "groups" : "basic");
                      } else {
                        setPreflightResult({
                          ok: false,
                          summary: toggleRes.preflight_message || "转发前置校验未通过（已暂停启动）",
                          errors: toggleRes.preflight_errors || [],
                          checks: toggleRes.preflight_checks || [],
                        });
                        if (tabs.some((t) => t.id === "accounts")) {
                          setTab("accounts");
                        }
                      }
                    } else if (willStart) {
                      setPreflightResult(null);
                      if (tabs.some((t) => t.id === "records")) {
                        setTab("records");
                      } else if (tabs.some((t) => t.id === "runtime")) {
                        setTab("runtime");
                      }
                    }
                    window.setTimeout(() => {
                      void loadRuntimeData(true);
                      void loadFullAccounts();
                    }, 650);
                  } finally {
                    setTogglingTask(false);
                  }
                }}
              >
                <Icon name={liveStatus === "running" ? "pause" : "play"} size={13} />
                {togglingTask
                  ? liveStatus === "running"
                    ? "暂停中..."
                    : (kind === "monitor" && cfg.behavior_mode === "forward") ||
                        kind === "group_engagement" ||
                        kind === "active_user_collect" ||
                        kind === "bulk_invite" ||
                        kind === "account_nurture"
                      ? "校验并启动中..."
                      : "启动中..."
                  : liveStatus === "running"
                    ? "暂停任务"
                    : liveStatus === "paused" && topProcessed > 0
                      ? "继续执行"
                      : "启动任务"}
              </button>
            )}
            <button type="button" className="btn btn-sm btn-ghost" onClick={onClose}><Icon name="close" /></button>
          </div>
        </div>

        {/* Prominent Global Live Status Banner (shown on config/target/results tabs; hidden on records/runtime tab to avoid duplication) */}
        {isEdit && tab !== "records" && tab !== "runtime" && (
          <div
            style={{
              margin: "8px 16px 0",
              padding: "8px 12px",
              borderRadius: 9,
              background: topStatusMeta.bg,
              border: `1px solid ${topStatusMeta.border}`,
              display: "grid",
              gap: 6,
              fontSize: 12,
            }}
          >
            {kind === "group_engagement" ? (
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flex: 1 }}>
                  <strong style={{ color: topStatusMeta.accent, flexShrink: 0 }}>
                    {topIsRunning ? "● 持续互动中" : liveStatus === "paused" ? "❚❚ 互动已暂停" : "○ 草稿未启动"}
                  </strong>
                  <span style={{ color: "var(--ink-1)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={topLiveMsg || undefined}>
                    {topLiveMsg || `已选 ${(cfg.targets || []).length} 个目标群 · 待审核 ${Number(topMetrics.pending_review ?? 0)} · 已发送 ${Number(topMetrics.sent_total ?? 0)}`}
                  </span>
                </div>
                {tabs.some((t) => t.id === "opportunities") && tab !== "opportunities" && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    style={{ height: 22, padding: "0 8px", fontSize: 11, flexShrink: 0 }}
                    onClick={() => setTab("opportunities")}
                  >
                    查看互动机会
                  </button>
                )}
              </div>
            ) : kind === "active_user_collect" ? (
              <>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flex: 1 }}>
                    <strong style={{ color: topStatusMeta.accent, flexShrink: 0 }}>
                      {topIsRunning
                        ? (cfg.active_user_collect_config?.schedule_mode || "continuous") === "once"
                          ? "● 正在采集"
                          : "● 持续采集中"
                        : liveStatus === "paused"
                          ? "❚❚ 采集已暂停"
                          : liveStatus === "completed"
                            ? "✓ 采集已完成"
                            : "○ 草稿未启动"}
                    </strong>
                    {topCountdownText && (
                      <span className="pill brand mono" style={{ height: 20, fontSize: 11, fontWeight: 700, flexShrink: 0 }}>
                        下轮采集 {topCountdownText}
                      </span>
                    )}
                    <span
                      style={{ color: "var(--ink-1)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
                      title={topLiveMsg || undefined}
                    >
                      {topLiveMsg ||
                        (topIsRunning
                          ? `正在从 ${(cfg.targets || []).length} 个目标群采集活跃用户...`
                          : liveStatus === "paused"
                            ? `已入池 ${Number(topMetrics.done ?? topMetrics.hits ?? 0)} 人 · 过滤/去重 ${Number(topMetrics.skipped ?? 0)}，点击右上角「启动任务」继续`
                            : liveStatus === "completed"
                              ? `本轮采集已完成 · 共入池 ${Number(topMetrics.done ?? topMetrics.hits ?? 0)} 人`
                              : `已配置 ${(cfg.targets || []).length} 个目标群，点击右上角「启动任务」开始采集`)}
                    </span>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
                    {topMetrics.active_hours && (
                      <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-2)" }}>
                        已运行 {String(topMetrics.active_hours)}
                      </span>
                    )}
                    {tab !== "records" && tabs.some((t) => t.id === "records") && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        style={{ height: 22, padding: "0 8px", fontSize: 11 }}
                        onClick={() => setTab("records")}
                      >
                        查看采集结果
                      </button>
                    )}
                  </div>
                </div>
                <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", fontSize: 11.5, color: "var(--ink-2)" }}>
                  <span>
                    目标群 <strong className="mono">{Number(topMetrics.groups_total ?? (cfg.targets || []).length)}</strong>
                  </span>
                  <span>
                    已扫描 <strong className="mono">{Number(topMetrics.scanned_groups ?? 0)}</strong>
                  </span>
                  {Number(topMetrics.poll_rounds ?? 0) > 0 && (
                    <span>
                      轮次 <strong className="mono">第 {Number(topMetrics.poll_rounds)} 轮</strong>
                    </span>
                  )}
                  <span>
                    执行号{" "}
                    <strong className="mono">
                      {Array.isArray(topMetrics.active_accounts) && topMetrics.active_accounts.length > 0
                        ? topMetrics.active_accounts.length
                        : (cfg.account_ids || []).length || "自动"}
                    </strong>
                  </span>
                  <span>
                    已入池{" "}
                    <strong className="mono" style={{ color: "var(--ok)" }}>
                      {Number(topMetrics.done ?? topMetrics.hits ?? 0)} 人
                    </strong>
                  </span>
                  <span>
                    过滤/去重 <strong className="mono">{Number(topMetrics.skipped ?? 0)}</strong>
                  </span>
                  {Number(topMetrics.failed ?? 0) > 0 && (
                    <span>
                      失败群 <strong className="mono" style={{ color: "var(--danger)" }}>{Number(topMetrics.failed)}</strong>
                    </span>
                  )}
                </div>
              </>
            ) : kind === "account_nurture" ? (
              <>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flex: 1 }}>
                    <strong style={{ color: topStatusMeta.accent, flexShrink: 0 }}>
                      {topIsRunning ? "● 持续轮换养号中" : liveStatus === "paused" ? "❚❚ 养号已暂停" : "○ 草稿未启动"}
                    </strong>
                    {topCountdownText && (
                      <span className="pill brand mono" style={{ height: 20, fontSize: 11, fontWeight: 700, flexShrink: 0 }}>
                        下批轮换 {topCountdownText}
                      </span>
                    )}
                    <span
                      style={{ color: "var(--ink-1)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
                      title={topLiveMsg || undefined}
                    >
                      {topLiveMsg ||
                        (topIsRunning
                          ? `第 ${Number(topMetrics.round ?? 1)} 轮 · 第 ${Number(topMetrics.batch_index ?? 1)}/${Number(topMetrics.batch_total ?? 1)} 批拟人养号进行中...`
                          : liveStatus === "paused"
                            ? `已累计完成 ${Number(topMetrics.hits ?? 0)} 次养号互动，点击右上角「启动任务」继续轮换`
                            : "配置养号分组与互动策略后，点击右上角「启动任务」开始分批轮换养号")}
                    </span>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
                    {tab !== "runtime" && tabs.some((t) => t.id === "runtime") && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        style={{ height: 22, padding: "0 8px", fontSize: 11 }}
                        onClick={() => setTab("runtime")}
                      >
                        查看养号监控
                      </button>
                    )}
                  </div>
                </div>
                <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", fontSize: 11.5, color: "var(--ink-2)" }}>
                  <span>轮次 <strong className="mono">第 {Number(topMetrics.round ?? 0)} 轮</strong></span>
                  {Number(topMetrics.batch_total ?? 0) > 0 && (
                    <span>批次 <strong className="mono">{Number(topMetrics.batch_index ?? 0)}/{Number(topMetrics.batch_total)}</strong></span>
                  )}
                  <span>当前在线 <strong className="mono" style={{ color: Number(topMetrics.online_accounts ?? 0) > 0 ? "var(--ok)" : undefined }}>{Number(topMetrics.online_accounts ?? 0)} 号</strong></span>
                  <span>总动作 <strong className="mono" style={{ color: "var(--brand)" }}>{Number(topMetrics.hits ?? 0)}</strong></span>
                  <span>读 <strong className="mono">{Number(topMetrics.reads ?? 0)}</strong> · 赞 <strong className="mono">{Number(topMetrics.reactions ?? 0)}</strong> · 发 <strong className="mono">{Number(topMetrics.messages_sent ?? 0)}</strong> · 回 <strong className="mono">{Number(topMetrics.replies_sent ?? 0)}</strong>{Number(topMetrics.joins ?? 0) > 0 ? <> · 加群 <strong className="mono">{Number(topMetrics.joins)}</strong></> : null}</span>
                </div>
              </>
            ) : (
            <>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flex: 1 }}>
                <strong style={{ color: topStatusMeta.accent, flexShrink: 0 }}>
                  {kind === "monitor"
                    ? topIsRunning ? "● 持续监控中" : liveStatus === "paused" ? "❚❚ 监控已暂停" : "○ 草稿未启动"
                    : topIsRunning ? "● 正在执行" : liveStatus === "paused" ? "❚❚ 任务已暂停" : liveStatus === "completed" ? "✓ 任务已完成" : "○ 草稿未启动"}
                </strong>
                {topCountdownText && (
                  <span className="pill brand mono" style={{ height: 20, fontSize: 11, fontWeight: 700, flexShrink: 0 }}>
                    {kind === "monitor" ? "下轮扫描" : "下次执行"} {topCountdownText}
                  </span>
                )}
                <span
                  style={{ color: "var(--ink-1)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
                  title={topLiveMsg || undefined}
                >
                  {topLiveMsg ||
                    (kind === "monitor"
                      ? topIsRunning
                        ? `正在持续监控 ${Number(topMetrics.covered_groups ?? (cfg.targets || []).length ?? 0)} 个目标群，触发关键词后将自动执行`
                        : liveStatus === "paused"
                          ? `监控已暂停 · 累计已扫 ${Number(topMetrics.scanned_messages ?? 0)} 条 · 命中 ${Number(topMetrics.hits ?? 0)} 次`
                          : `已配置 ${Number(topMetrics.covered_groups ?? (cfg.targets || []).length ?? 0)} 个监听群，点击右上角「启动任务」开始持续监控`
                      : topIsRunning
                        ? "正在按需调配账号并推进目标任务..."
                        : liveStatus === "paused"
                          ? `当前已处理 ${topProcessed}/${topTotal}（成功 ${topDone} · 失败 ${topFailed}），点击右上角「继续执行」可续传`
                          : liveStatus === "completed"
                            ? `共处理 ${topProcessed}/${topTotal} · 成功 ${topDone} · 失败 ${topFailed} · 跳过 ${topSkipped}`
                            : `已配置 ${topTotal} 个目标，点击右上角「启动任务」开始执行`)}
                </span>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0, flexWrap: "wrap" }}>
                {kind === "monitor" ? (
                  <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-2)" }}>
                    持续运行 {String(topMetrics.active_hours || (topIsRunning ? "运行中" : "未启动"))}
                  </span>
                ) : (
                  topTotal > 0 && (
                    <span className="mono" style={{ fontSize: 11.5, fontWeight: 600, color: "var(--ink-1)" }}>
                      {topProcessed}/{topTotal} ({topPct}%)
                    </span>
                  )
                )}
                {kind !== "monitor" && topIsRunning && topBatchSize > 0 && (
                  <span className="pill brand mono" style={{ height: 19, fontSize: 10.5 }}>
                    并发 {topActiveConc}/{topBatchSize}
                  </span>
                )}
                {tab !== "records" && tab !== "runtime" && tabs.some((t) => t.id === "records" || t.id === "runtime") && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    style={{ height: 22, padding: "0 8px", fontSize: 11 }}
                    onClick={() => setTab(tabs.some((t) => t.id === "records") ? "records" : "runtime")}
                  >
                    {kind === "monitor" ? "查看命中记录" : "查看进度明细"}
                  </button>
                )}
              </div>
            </div>
            {kind === "monitor" ? (
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", fontSize: 11.5, color: "var(--ink-2)" }}>
                <span>
                  监听群 <strong className="mono">{Number(topMetrics.resolved_groups ?? 0) > 0 ? `${Number(topMetrics.resolved_groups)}/${Number(topMetrics.covered_groups ?? (cfg.targets || []).length ?? 0)}` : Number(topMetrics.covered_groups ?? (cfg.targets || []).length ?? 0)}</strong>
                </span>
                <span>
                  执行号 <strong className="mono">{Array.isArray(topMetrics.active_accounts) && topMetrics.active_accounts.length > 0 ? topMetrics.active_accounts.length : (cfg.account_ids || []).length}</strong>
                </span>
                {Boolean(cfg.skip_join_monitor) && (
                  <span>
                    轮询 <strong className="mono">第 {Number(topMetrics.poll_rounds ?? 0)} 轮</strong>
                  </span>
                )}
                <span>
                  已扫消息 <strong className="mono">{Number(topMetrics.scanned_messages ?? 0)}</strong>
                </span>
                <span>
                  关键词命中 <strong className="mono" style={{ color: Number(topMetrics.hits ?? 0) > 0 ? "var(--brand)" : undefined }}>{Number(topMetrics.hits ?? 0)}</strong>
                </span>
                {Number(topMetrics.length_filtered ?? 0) > 0 && (
                  <span>
                    字数过滤 <strong className="mono">{Number(topMetrics.length_filtered)}</strong>
                  </span>
                )}
                {Boolean(cfg.ai_intent_enabled) && (
                  <span>
                    AI 拦截 <strong className="mono">{Number(topMetrics.ai_filtered ?? 0)}</strong>
                  </span>
                )}
                <span>
                  {cfg.behavior_mode === "forward" ? "已转发" : "已私聊"}{" "}
                  <strong className="mono" style={{ color: "var(--ok)" }}>
                    {cfg.behavior_mode === "forward" ? Number(topMetrics.forward_count ?? 0) : Number(topMetrics.dm_count ?? 0)}
                  </strong>
                </span>
              </div>
            ) : (
              topTotal > 0 && (
                <div style={{ display: "grid", gap: 4 }}>
                  <div style={{ height: 6, width: "100%", borderRadius: 999, background: "rgba(148,163,184,0.22)", overflow: "hidden", display: "flex" }}>
                    {topDonePct > 0 && <div style={{ width: `${topDonePct}%`, background: "#10b981", transition: "width 0.35s ease" }} />}
                    {topManualPct > 0 && <div style={{ width: `${topManualPct}%`, background: "#8b5cf6", transition: "width 0.35s ease" }} />}
                    {topWarnPct > 0 && <div style={{ width: `${topWarnPct}%`, background: "#f59e0b", transition: "width 0.35s ease" }} />}
                    {topFailPct > 0 && <div style={{ width: `${topFailPct}%`, background: "#ef4444", transition: "width 0.35s ease" }} />}
                    {topRunPct > 0 && <div style={{ width: `${topRunPct}%`, background: "#2563eb", transition: "width 0.35s ease" }} />}
                  </div>
                  <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", fontSize: 11, color: "var(--ink-2)" }}>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                      <span style={{ width: 7, height: 7, borderRadius: 99, background: "#10b981" }} />
                      {kind === "bulk_join_groups" ? "已加群" : "成功"} <strong className="mono">{topDone}</strong>
                      {kind !== "bulk_join_groups" && topConfirmed > 0 ? <span style={{ color: "var(--ink-3)" }}>(确认 {topConfirmed})</span> : null}
                    </span>
                    {kind === "bulk_join_groups" && (
                      <>
                        <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                          <span style={{ width: 7, height: 7, borderRadius: 99, background: "#8b5cf6" }} />
                          待人工验证 <strong className="mono" style={{ color: topManualVerify > 0 ? "#7c3aed" : undefined }}>{topManualVerify}</strong>
                        </span>
                        <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                          <span style={{ width: 7, height: 7, borderRadius: 99, background: "#f59e0b" }} />
                          待审核 <strong className="mono">{topPendingAppr}</strong>
                        </span>
                      </>
                    )}
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                      <span style={{ width: 7, height: 7, borderRadius: 99, background: "#eab308" }} />
                      {kind === "bulk_join_groups" ? "已在群/跳过" : "跳过"} <strong className="mono">{topSkipped}</strong>
                    </span>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                      <span style={{ width: 7, height: 7, borderRadius: 99, background: "#ef4444" }} />
                      失败 <strong className="mono" style={{ color: topFailed > 0 ? "var(--danger)" : undefined }}>{topFailed}</strong>
                    </span>
                    {topRunningRecs > 0 && (
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                        <span style={{ width: 7, height: 7, borderRadius: 99, background: "#2563eb" }} />
                        进行中 <strong className="mono">{topRunningRecs}</strong>
                      </span>
                    )}
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 4, color: "var(--ink-3)" }}>
                      <span style={{ width: 7, height: 7, borderRadius: 99, background: "#94a3b8" }} />
                      待处理 <strong className="mono">{Math.max(0, topTotal - topProcessed)}</strong>
                    </span>
                  </div>
                </div>
              )
            )}
            </>
            )}
          </div>
        )}

        {/* Section Tabs */}
        <div style={{ padding: "10px 16px 0", borderBottom: "1px solid var(--border)", display: "flex", gap: 6, overflowX: "auto", scrollbarWidth: "none" }}>
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              style={{
                padding: "7px 11px",
                fontSize: 12.5,
                fontWeight: tab === t.id ? 600 : 500,
                color: tab === t.id ? "var(--brand)" : "var(--ink-2)",
                borderBottom: tab === t.id ? "2px solid var(--brand)" : "2px solid transparent",
                flexShrink: 0,
              }}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="modal-body" style={{ overflowY: "auto", maxHeight: isMobile ? "62dvh" : "58vh" }}>
          {(kind === "bulk_invite" || kind === "account_nurture") && preflightResult && !preflightResult.ok && (
            <div
              style={{
                marginBottom: 12,
                padding: "9px 12px",
                borderRadius: 9,
                border: "1px solid rgba(239,68,68,0.32)",
                background: "rgba(239,68,68,0.06)",
                fontSize: 12,
                display: "grid",
                gap: 4,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <strong style={{ color: "var(--danger)" }}>启动前校验未通过：{preflightResult.summary}</strong>
                <button type="button" className="btn btn-sm btn-ghost" style={{ height: 20, padding: "0 6px", fontSize: 11 }} onClick={() => setPreflightResult(null)}>
                  关闭
                </button>
              </div>
              {(preflightResult.errors || []).map((err: any, i: number) => (
                <div key={i} style={{ color: "var(--ink-1)" }}>
                  • {err?.message || err?.reason || String(err)}
                </div>
              ))}
            </div>
          )}
          {renderBody()}
        </div>

        <div className="modal-foot" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
          <span style={{ fontSize: 11.5, color: savedTip ? "var(--ok)" : "var(--ink-3)", fontWeight: savedTip ? 600 : 400 }}>
            {savedTip ? "✓ 配置已保存" : "完整参数加密持久化 · 云端 7×24h 隔离执行"}
          </span>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <button type="button" className="btn btn-ghost" onClick={onClose}>{isEdit ? "关闭" : "取消"}</button>
            {isEdit ? (
              <button type="button" className="btn btn-primary" disabled={saving} onClick={() => void handleSave(false)}>
                {saving ? "保存中..." : "保存全部配置"}
              </button>
            ) : (
              <>
                <button type="button" className="btn" disabled={saving} onClick={() => void handleSave(false)}>存为草稿</button>
                <button type="button" className="btn btn-primary" disabled={saving} onClick={() => void handleSave(true)}>
                  {saving ? "创建中..." : "创建并立即启动"}
                </button>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
