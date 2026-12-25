import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  apiRequest,
  clearStoredTokens,
  formatShortTime,
  loadStoredTokens,
  openTenantSocket,
  restoreAdminReturnTokens,
  saveStoredTokens,
  uploadGeneralFiles,
  uploadKnowledgeFile,
  uploadSessionFiles,
  uploadTargetListFile,
  type AccountGroupItem,
  type AccountItem,
  type AccountJoinedGroupItem,
  type AiConfigResponse,
  type ApiProfileItem,
  type AuthSession,
  type BatchOpResultItem,
  type ConversationItem,
  type CrmItem,
  type EventLogItem,
  type GroupResourceItem,
  type KnowledgeBaseItem,
  type LoginDeviceItem,
  type MeResponse,
  type OverviewResponse,
  type ProxyNodeItem,
  type ProxySubNode,
  type ProxySummary,
  type ProxyTestProgress,
  type RegisterPolicyResponse,
  type RiskTemplateItem,
  type TaskItem,
  type UploadedFileItem,
} from "./api";
import { BrandLogo, Icon } from "./icons";
import { ApiAndRiskPanel } from "./ApiAndRiskPanel";
import { AgentPortalView } from "./AgentPortalView";
import { CrmManagerView } from "./CrmManagerView";
import { GroupsManagerView } from "./GroupsManagerView";
import { PlatformAdminView } from "./PlatformAdminView";
import { TaskStudioModal } from "./TaskStudioModal";
import { describeTaskMeta } from "./taskSchemas";
import { WorkspaceTeamPanel } from "./WorkspaceTeamPanel";

type PageKey = "overview" | "tasks" | "inbox" | "accounts" | "groups" | "proxies" | "kb" | "logs" | "settings" | "admin" | "agent";
type MbTab = "overview" | "tasks" | "inbox" | "matrix" | "me";

const TASK_KINDS = [
  { id: "monitor", name: "群组信息监控", short: "关键词 + AI 判意向", desc: "监听目标群关键词与 AI 意向，命中即推私聊或转发", icon: "radar", continuous: true },
  { id: "asset_group_message", name: "批量群组信息", short: "动态名单定时群发", desc: "按已加入群或动态名单群发，支持云端上传图文附件", icon: "send", continuous: false },
  { id: "group_engagement", name: "AI 群组互动", short: "人设上下文接话", desc: "基于账号人设与知识库智能识别接话机会，避免刷屏", icon: "spark", continuous: true, ai: true },
  { id: "active_user_collect", name: "采集用户", short: "活跃度精准筛选", desc: "按发言活跃度、最近在线与语种沉淀联系人池", icon: "search", continuous: false },
  { id: "bulk_invite", name: "批量邀请", short: "多号轮换邀入群", desc: "从联系人/客户库导入名单受控邀请，逐人核对结果", icon: "userPlus", continuous: false },
  { id: "bulk_join_groups", name: "批量加群", short: "自动入群建资产", desc: "账号池加入目标群，自动写入群资产关系", icon: "groups", continuous: false },
  { id: "account_nurture", name: "账号养号", short: "拟人轮换防风控", desc: "定时轮换在线、浏览频道与拟人活跃维护", icon: "shield", continuous: true },
] as const;

const PALETTES = [
  { id: "blue", name: "星核蓝", color: "#0577ed" },
  { id: "indigo", name: "极光靛紫", color: "#5e6ad2" },
  { id: "emerald", name: "翡翠绿", color: "#10b981" },
  { id: "amber", name: "琥珀金", color: "#d97706" },
  { id: "crimson", name: "朱砂红", color: "#e11d48" },
];

const RISK_POLICIES = [
  { id: "conservative", label: "保守风控", desc: "新号冷启动 · 低频保护", tone: "warn" as const },
  { id: "standard", label: "标准风控", desc: "日常运营 · 均衡安全", tone: "brand" as const },
  { id: "trusted", label: "信任老号", desc: "稳定老号 · 更高并发", tone: "ok" as const },
  { id: "unlimited", label: "无限制", desc: "矩阵高速 · 不做限速", tone: "ai" as const },
];

const API_PRESETS = [
  { id: 4, name: "Android APK 12.7.3", hash: "014b••••••••5103" },
  { id: 21724, name: "Android X", hash: "3e0c••••••••dc16" },
  { id: 10840, name: "iOS", hash: "f6ef••••••••bb4d" },
  { id: 2496, name: "Web Z", hash: "8da8••••••••59c3" },
  { id: 2834, name: "macOS", hash: "fb8d••••••••d661" },
  { id: 2040, name: "Desktop", hash: "b184••••••••e627" },
  { id: 6, name: "Android Official", hash: "eb06••••••••581e" },
];

function apiNameLabel(a: AccountItem) {
  if (a.api_profile_name) return a.api_profile_name;
  const hit = API_PRESETS.find((p) => p.id === a.api_id);
  return hit ? hit.name : a.api_id ? `API #${a.api_id}` : "Desktop";
}

function riskMeta(policy: string) {
  return RISK_POLICIES.find((r) => r.id === policy) || RISK_POLICIES[1];
}

const QUICK_REPLIES = [
  "您好，这是最新的欧美双清报价单，我发您参考",
  "支持 DDP 到门与海外仓一件代发，请问每周货量大概多少？",
  "方便发一下产品清单吗？我马上为您核算最优运费",
];

function kindMeta(kindId: string) {
  return TASK_KINDS.find((k) => k.id === kindId) || TASK_KINDS[0];
}

function useIsMobile() {
  const [mobile, setMobile] = useState(() => window.innerWidth < 960);
  useEffect(() => {
    const onResize = () => setMobile(window.innerWidth < 960);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  return mobile;
}

export function App() {
  const isMobile = useIsMobile();

  // Theme & Palette
  const [theme, setTheme] = useState<"dark" | "light">(() => (localStorage.getItem("sc.theme") === "light" ? "light" : "dark"));
  const [palette, setPalette] = useState<string>(() => localStorage.getItem("sc.palette") || "blue");
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("sc.theme", theme);
  }, [theme]);
  useEffect(() => {
    if (palette === "blue") document.documentElement.removeAttribute("data-palette");
    else document.documentElement.setAttribute("data-palette", palette);
    localStorage.setItem("sc.palette", palette);
  }, [palette]);

  // Auth
  const [authed, setAuthed] = useState<boolean>(() => Boolean(loadStoredTokens()));
  const [authTab, setAuthTab] = useState<"login" | "register">("login");
  const [authEmail, setAuthEmail] = useState("");
  const [authPassword, setAuthPassword] = useState("");
  const [authShowPwd, setAuthShowPwd] = useState(false);
  const [authWsName, setAuthWsName] = useState("星核增长主团队");
  const [authInviteCode, setAuthInviteCode] = useState("");
  const [authRefCode, setAuthRefCode] = useState(() => {
    try {
      return (new URLSearchParams(window.location.search).get("ref") || "").trim();
    } catch {
      return "";
    }
  });
  const [redeemCodeInput, setRedeemCodeInput] = useState("");
  const [redeemBusy, setRedeemBusy] = useState(false);
  const [dismissedAnnIds, setDismissedAnnIds] = useState<string[]>([]);
  const [registerPolicy, setRegisterPolicy] = useState<RegisterPolicyResponse | null>(null);
  const [seedSample, setSeedSample] = useState(false);
  const [authLoading, setAuthLoading] = useState(false);

  useEffect(() => {
    if (authed) return;
    void fetch("/api/saas/auth/register-policy")
      .then((r) => (r.ok ? r.json() : null))
      .then((d: RegisterPolicyResponse | null) => {
        if (!d) return;
        setRegisterPolicy(d);
        if (d.mode === "admin_only") setAuthTab("login");
        else if (authRefCode) setAuthTab("register");
      })
      .catch(() => { });
  }, [authed, authRefCode]);

  // Navigation
  const [page, setPage] = useState<PageKey>("overview");
  const [mbTab, setMbTab] = useState<MbTab>("overview");
  const [matrixSub, setMatrixSub] = useState<"accounts" | "groups" | "proxies" | "kb">("accounts");
  const [inboxSub, setInboxSub] = useState<"chats" | "crm">("chats");
  const [taskFilter, setTaskFilter] = useState("all");
  const [taskQuery, setTaskQuery] = useState("");
  const [logLevel, setLogLevel] = useState("all");

  // Data from PostgreSQL API
  const [me, setMe] = useState<MeResponse | null>(null);
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [crmList, setCrmList] = useState<CrmItem[]>([]);
  const [crmTotal, setCrmTotal] = useState(0);
  const [crmCustomersTotal, setCrmCustomersTotal] = useState(0);
  const [crmContactsTotal, setCrmContactsTotal] = useState(0);
  const [crmKindFilter, setCrmKindFilter] = useState<"all" | "customer" | "contact">("all");
  const [crmSearch, setCrmSearch] = useState("");
  const [accounts, setAccounts] = useState<AccountItem[]>([]);
  const [accountsTotal, setAccountsTotal] = useState(0);
  const [accountGroups, setAccountGroups] = useState<Array<{ name: string; count: number }>>([]);
  const [accountGroupList, setAccountGroupList] = useState<AccountGroupItem[]>([]);
  const [unassignedAccCount, setUnassignedAccCount] = useState(0);
  const [accGroupFilter, setAccGroupFilter] = useState("all");
  const [accStatusFilter, setAccStatusFilter] = useState("all");
  const [accSearch, setAccSearch] = useState("");
  const [dragOverGroupKey, setDragOverGroupKey] = useState<string | null>(null);
  const [selectedAccIds, setSelectedAccIds] = useState<string[]>([]);
  const [batchMenuOpen, setBatchMenuOpen] = useState(false);
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchResultTitle, setBatchResultTitle] = useState("");
  const [batchResults, setBatchResults] = useState<BatchOpResultItem[]>([]);
  // Account Group Editor modal state
  const [editGroupId, setEditGroupId] = useState<string | null>(null);
  const [grpNameInput, setGrpNameInput] = useState("");
  const [grpDescInput, setGrpDescInput] = useState("");
  const [grpRiskInput, setGrpRiskInput] = useState("standard");
  const [grpProxyInput, setGrpProxyInput] = useState("");
  // Batch 2FA / Move Group / Profile modal states
  const [moveTargetGroupId, setMoveTargetGroupId] = useState("");
  const [batch2faNew, setBatch2faNew] = useState("");
  const [batch2faCur, setBatch2faCur] = useState("");
  const [profFirstNames, setProfFirstNames] = useState("");
  const [profLastName, setProfLastName] = useState("");
  const [profBio, setProfBio] = useState("");
  const [profUsernamePrefix, setProfUsernamePrefix] = useState("");
  const [profAvatars, setProfAvatars] = useState<UploadedFileItem[]>([]);
  const [proxySummary, setProxySummary] = useState<ProxySummary | null>(null);
  const [groups, setGroups] = useState<GroupResourceItem[]>([]);
  const [groupsTotal, setGroupsTotal] = useState(0);
  const [groupSearch, setGroupSearch] = useState("");
  const [kbs, setKbs] = useState<KnowledgeBaseItem[]>([]);
  const [apiProfiles, setApiProfiles] = useState<ApiProfileItem[]>([]);
  const [riskTemplates, setRiskTemplates] = useState<RiskTemplateItem[]>([]);
  const [kbModalOpen, setKbModalOpen] = useState(false);
  const [kbEditId, setKbEditId] = useState<string | null>(null);
  const [kbEditName, setKbEditName] = useState("");
  const [kbEditContent, setKbEditContent] = useState("");
  const [kbEditDefault, setKbEditDefault] = useState(false);
  const [kbSaving, setKbSaving] = useState(false);
  const [logs, setLogs] = useState<EventLogItem[]>([]);
  const [aiCfg, setAiCfg] = useState<AiConfigResponse | null>(null);
  const [aiSource, setAiSource] = useState<"system" | "custom">("system");
  const [aiProvider, setAiProvider] = useState("deepseek");
  const [aiBaseUrl, setAiBaseUrl] = useState("");
  const [aiModel, setAiModel] = useState("");
  const [aiApiKey, setAiApiKey] = useState("");
  const [aiPrompt, setAiPrompt] = useState("");
  const [aiBusy, setAiBusy] = useState(false);

  // Active Selections & Modals
  const [selectedConvId, setSelectedConvId] = useState<string>("");
  const [mbOpenChatId, setMbOpenChatId] = useState<string | null>(null);
  const [inboxFilter, setInboxFilter] = useState<"all" | "verification" | "dm">("all");
  const [chatInput, setChatInput] = useState("");
  const [chatUploading, setChatUploading] = useState(false);
  const [chatActionBusy, setChatActionBusy] = useState<string | null>(null);
  const [chatReplyChannel, setChatReplyChannel] = useState<"auto" | "group" | "bot">("auto");
  const [lightboxImg, setLightboxImg] = useState<{ url: string; title: string } | null>(null);
  const [modal, setModal] = useState<
    | null
    | "wizard"
    | "addAccount"
    | "addProxy"
    | "cmdk"
    | "taskDetail"
    | "newDm"
    | "manageGroups"
    | "batchMoveGroup"
    | "batch2fa"
    | "batchProfile"
    | "batchResult"
    | "accActions"
    | "accJoinedGroups"
    | "editAccount"
    | "single2fa"
    | "loginDevices"
    | "editProfile"
    | "editPersona"
  >(null);
  // Single-account context menu (PC right-click + More button) & modal states
  const [ctxMenu, setCtxMenu] = useState<{ account: AccountItem; x: number; y: number } | null>(null);
  const [activeAcc, setActiveAcc] = useState<AccountItem | null>(null);
  const [accModalBusy, setAccModalBusy] = useState(false);
  const [accJoinedGroups, setAccJoinedGroups] = useState<AccountJoinedGroupItem[]>([]);
  const [accJoinedSearch, setAccJoinedSearch] = useState("");
  const [loginDevices, setLoginDevices] = useState<LoginDeviceItem[]>([]);
  // Edit Account form
  const [editAccName, setEditAccName] = useState("");
  const [editAccGroupId, setEditAccGroupId] = useState("");
  const [editAccProxyVal, setEditAccProxyVal] = useState("");
  const [editAccApiProfileId, setEditAccApiProfileId] = useState("");
  const [editAccNotif, setEditAccNotif] = useState(true);
  // Single 2FA form
  const [single2faNew, setSingle2faNew] = useState("");
  const [single2faCur, setSingle2faCur] = useState("");
  // Single Profile form
  const [sProfFirst, setSProfFirst] = useState("");
  const [sProfLast, setSProfLast] = useState("");
  const [sProfUser, setSProfUser] = useState("");
  const [sProfBio, setSProfBio] = useState("");
  const [sProfAvatar, setSProfAvatar] = useState<UploadedFileItem | null>(null);
  // Group Engagement AI Persona form
  const [personaDraft, setPersonaDraft] = useState<Record<string, string>>({});
  const [detailTask, setDetailTask] = useState<TaskItem | null>(null);
  const [studioInitialTab, setStudioInitialTab] = useState<string>("basic");
  const [studioPresetTargets, setStudioPresetTargets] = useState<{ kind: string; name: string; targets: string[] } | null>(null);
  const [proxyBusy, setProxyBusy] = useState<string | null>(null);
  const [expandedProxyId, setExpandedProxyId] = useState<string | null>(null);
  const [proxyTestProgress, setProxyTestProgress] = useState<Record<string, ProxyTestProgress>>({});
  const [testingProxyIds, setTestingProxyIds] = useState<Record<string, boolean>>({});
  const [testingNodeKey, setTestingNodeKey] = useState<string | null>(null);
  const [accBusyMap, setAccBusyMap] = useState<Record<string, string>>({});
  const [batchProgress, setBatchProgress] = useState<{ label: string; done: number; total: number; concurrency: number } | null>(null);
  const setAccBusy = useCallback((id: string, label: string | null) => {
    setAccBusyMap((prev) => {
      if (label === null) {
        if (!(id in prev)) return prev;
        const next = { ...prev };
        delete next[id];
        return next;
      }
      if (prev[id] === label) return prev;
      return { ...prev, [id]: label };
    });
  }, []);
  const [resetBusy, setResetBusy] = useState(false);
  const [newGroupLink, setNewGroupLink] = useState("");
  const [newDmTarget, setNewDmTarget] = useState("");
  const [newDmAccountId, setNewDmAccountId] = useState("");
  const [newDmText, setNewDmText] = useState("");
  const [newDmBusy, setNewDmBusy] = useState(false);
  const [fixedReplyText, setFixedReplyText] = useState("您好，消息已收到，我们将在 5 分钟内回复您。");
  const aiInitializedRef = useRef(false);
  const wsDebounceRef = useRef<number | null>(null);

  // Wizard state (with Cloud Media Upload!)
  const [wizStep, setWizStep] = useState(1);
  const [wizKind, setWizKind] = useState<string | null>(null);
  const [wizName, setWizName] = useState("");
  const [wizGroup, setWizGroup] = useState("默认分组");
  const [wizTargets, setWizTargets] = useState("");
  const [wizKeywords, setWizKeywords] = useState("");
  const [wizMessage, setWizMessage] = useState("");
  const [wizUploads, setWizUploads] = useState<UploadedFileItem[]>([]);
  const [uploading, setUploading] = useState(false);

  // Add Account modal (Upload .session/.zip OR Real Phone OTP/2FA login)
  const [accTab, setAccTab] = useState<"upload" | "phone">("phone");
  const [accPhone, setAccPhone] = useState("");
  const [accName, setAccName] = useState("");
  const [accGroup, setAccGroup] = useState("默认分组");
  const [accProxyId, setAccProxyId] = useState("");
  const [accApiProfileId, setAccApiProfileId] = useState("");
  const [loginStep, setLoginStep] = useState<"phone" | "code" | "password">("phone");
  const [loginId, setLoginId] = useState("");
  const [loginCode, setLoginCode] = useState("");
  const [login2fa, setLogin2fa] = useState("");
  const [loginBusy, setLoginBusy] = useState(false);

  // Add Proxy modal
  const [prxName, setPrxName] = useState("");
  const [prxType, setPrxType] = useState("SOCKS5");
  const [prxEndpoint, setPrxEndpoint] = useState("");
  const [prxUser, setPrxUser] = useState("");
  const [prxPass, setPrxPass] = useState("");

  // Toast
  const [toast, setToast] = useState<{ text: string; tone: "ok" | "warn" | "danger" | "brand" } | null>(null);
  const [confirmDlg, setConfirmDlg] = useState<{
    title: string;
    message: string;
    detail?: string;
    confirmLabel?: string;
    tone?: "danger" | "warn";
    onConfirm: () => Promise<void> | void;
  } | null>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const askConfirm = useCallback(
    (opts: {
      title: string;
      message: string;
      detail?: string;
      confirmLabel?: string;
      tone?: "danger" | "warn";
      onConfirm: () => Promise<void> | void;
    }) => setConfirmDlg(opts),
    [],
  );
  const notify = useCallback((text: string, tone: "ok" | "warn" | "danger" | "brand" = "brand") => {
    setToast({ text, tone });
  }, []);
  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 2800);
    return () => window.clearTimeout(t);
  }, [toast]);

  const chatEndRef = useRef<HTMLDivElement | null>(null);

  const loadAll = useCallback(async () => {
    if (!loadStoredTokens()) return;
    try {
      const accParams = new URLSearchParams({ limit: "120" });
      if (accGroupFilter !== "all") accParams.set("group", accGroupFilter);
      if (accStatusFilter !== "all") accParams.set("status", accStatusFilter);
      if (accSearch.trim()) accParams.set("q", accSearch.trim());
      const grpParams = new URLSearchParams({ limit: "100", exclude_channels: "true" });
      if (groupSearch.trim()) grpParams.set("q", groupSearch.trim());
      const crmParams = new URLSearchParams({ limit: "100" });
      if (crmKindFilter !== "all") crmParams.set("kind", crmKindFilter);
      if (crmSearch.trim()) crmParams.set("q", crmSearch.trim());

      const [meRes, ovRes, tkRes, cvRes, crmRes, accRes, accGrpRes, grpRes, kbRes, logRes, aiRes, apiProfRes, riskTplRes] = await Promise.all([
        apiRequest<MeResponse>("/api/saas/auth/me"),
        apiRequest<OverviewResponse>("/api/saas/overview"),
        apiRequest<{ items: TaskItem[] }>("/api/saas/tasks"),
        apiRequest<{ items: ConversationItem[] }>("/api/saas/conversations"),
        apiRequest<{ items: CrmItem[]; total?: number; customers_total?: number; contacts_total?: number }>(`/api/saas/crm?${crmParams}`),
        apiRequest<{ items: AccountItem[]; total?: number; groups?: Array<{ name: string; count: number }> }>(`/api/saas/accounts?${accParams}`),
        apiRequest<{ items: AccountGroupItem[]; unassigned_count?: number }>("/api/saas/account-groups"),
        apiRequest<{ items: GroupResourceItem[]; total?: number; groups_count?: number }>(`/api/saas/groups?${grpParams}`),
        apiRequest<{ items: KnowledgeBaseItem[] }>("/api/saas/knowledge"),
        apiRequest<{ items: EventLogItem[] }>("/api/saas/logs"),
        apiRequest<AiConfigResponse>("/api/saas/ai/config"),
        apiRequest<{ items: ApiProfileItem[] }>("/api/saas/api-profiles").catch(() => ({ items: [] })),
        apiRequest<{ items: RiskTemplateItem[] }>("/api/saas/risk-templates").catch(() => ({ items: [] })),
      ]);
      setApiProfiles(apiProfRes.items || []);
      setRiskTemplates(riskTplRes.items || []);
      setMe(meRes);
      setOverview(ovRes);
      setProxySummary(ovRes.proxy_summary);
      if (ovRes.fixed_reply_text) setFixedReplyText(ovRes.fixed_reply_text);
      setTasks(tkRes.items);
      setConversations(cvRes.items);
      setSelectedConvId((prev) => (prev && cvRes.items.some((x) => x.id === prev) ? prev : cvRes.items[0]?.id || ""));
      setCrmList(crmRes.items);
      setCrmTotal(crmRes.total ?? crmRes.items.length);
      setCrmCustomersTotal(crmRes.customers_total ?? 0);
      setCrmContactsTotal(crmRes.contacts_total ?? 0);
      setAccounts(accRes.items);
      setAccountsTotal(accRes.total ?? accRes.items.length);
      setAccountGroups(accRes.groups ?? []);
      setAccountGroupList(accGrpRes.items);
      setUnassignedAccCount(accGrpRes.unassigned_count ?? 0);
      setGroups(grpRes.items);
      setGroupsTotal(grpRes.groups_count ?? grpRes.total ?? grpRes.items.length);
      setKbs(kbRes.items);
      setLogs(logRes.items);
      setAiCfg(aiRes);
      if (!aiInitializedRef.current) {
        aiInitializedRef.current = true;
        setAiSource(aiRes.config.source === "custom" ? "custom" : "system");
        setAiProvider(aiRes.config.provider || "deepseek");
        setAiBaseUrl(aiRes.config.base_url || "");
        setAiModel(aiRes.config.model || "");
        setAiPrompt(aiRes.config.system_prompt || "");
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "加载工作空间失败";
      if (msg.includes("401") || msg.includes("登录")) {
        clearStoredTokens();
        setAuthed(false);
      } else {
        notify(msg, "danger");
      }
    }
  }, [notify, accGroupFilter, accStatusFilter, accSearch, groupSearch, crmKindFilter, crmSearch]);

  const applyLiveProxyProgress = useCallback((prog: ProxyTestProgress) => {
    if (!prog?.proxy_id) return;
    setProxyTestProgress((prev) => ({ ...prev, [prog.proxy_id]: prog }));
    if (prog.last_node_key) {
      setProxySummary((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          items: prev.items.map((item) => {
            if (item.id !== prog.proxy_id || !item.sub_nodes?.length) return item;
            const nextSub = item.sub_nodes.map((sn) =>
              sn.node_key === prog.last_node_key
                ? {
                    ...sn,
                    ok: prog.last_ok ?? sn.ok,
                    latency_ms: prog.last_latency_ms ?? sn.latency_ms,
                    handshake_ms: prog.last_handshake_ms ?? sn.handshake_ms,
                    last_error: prog.last_error ?? sn.last_error,
                  }
                : sn,
            );
            return {
              ...item,
              latency_ms: prog.avg_latency_ms > 0 ? prog.avg_latency_ms : item.latency_ms,
              sub_nodes: nextSub,
            };
          }),
        };
      });
    }
  }, []);

  useEffect(() => {
    if (!authed) return;
    void loadAll();
    const closeWs = openTenantSocket((evt) => {
      if (evt.type === "proxy_test_progress" && evt.payload && typeof evt.payload === "object") {
        const prog = evt.payload as ProxyTestProgress;
        applyLiveProxyProgress(prog);
        if (!prog.finished) return;
      }
      if (wsDebounceRef.current) window.clearTimeout(wsDebounceRef.current);
      wsDebounceRef.current = window.setTimeout(() => {
        void loadAll();
      }, 380);
    });
    return () => {
      if (wsDebounceRef.current) window.clearTimeout(wsDebounceRef.current);
      closeWs();
    };
  }, [authed, loadAll, applyLiveProxyProgress]);

  // Fallback polling while any subscription or node speed-test is actively running
  const anySpeedTesting = useMemo(
    () => proxyBusy === "test" || testingNodeKey !== null || Object.values(testingProxyIds).some(Boolean),
    [proxyBusy, testingNodeKey, testingProxyIds],
  );
  useEffect(() => {
    if (!authed || !anySpeedTesting) return;
    const poll = () => {
      void apiRequest<{ items: Record<string, ProxyTestProgress> }>("/api/saas/proxies/test-progress")
        .then((res) => {
          Object.values(res.items || {}).forEach((p) => applyLiveProxyProgress(p));
        })
        .catch(() => { });
    };
    poll();
    const timer = window.setInterval(poll, 800);
    return () => window.clearInterval(timer);
  }, [authed, anySpeedTesting, applyLiveProxyProgress]);

  // Keyboard Cmd+K / Esc
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k" && authed) {
        e.preventDefault();
        setModal((cur) => (cur === "cmdk" ? null : "cmdk"));
      } else if (e.key === "Escape") {
        setConfirmDlg(null);
        setModal(null);
        setCtxMenu(null);
        setBatchMenuOpen(false);
      }
    };
    const onGlobalClick = () => setCtxMenu(null);
    window.addEventListener("keydown", onKey);
    window.addEventListener("click", onGlobalClick);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("click", onGlobalClick);
    };
  }, [authed]);

  const jumpTo = (target: PageKey) => {
    setPage(target);
    if (target === "overview" || target === "tasks" || target === "inbox") setMbTab(target);
    else if (target === "accounts" || target === "groups" || target === "proxies" || target === "kb") {
      setMbTab("matrix");
      setMatrixSub(target);
    } else {
      setMbTab("me");
    }
  };

  const switchMbTab = (t: MbTab) => {
    setMbTab(t);
    setMbOpenChatId(null);
    if (t === "overview" || t === "tasks" || t === "inbox") setPage(t);
    else if (t === "matrix") setPage(matrixSub);
    else setPage("settings");
  };

  // Auth submit
  const handleAuthSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!authEmail.trim() || !authPassword) {
      notify("请填写邮箱与密码", "warn");
      return;
    }
    setAuthLoading(true);
    try {
      const endpoint = authTab === "register" ? "/api/saas/auth/register" : "/api/saas/auth/login";
      const payload =
        authTab === "register"
          ? {
              email: authEmail.trim(),
              password: authPassword,
              workspace_name: authWsName.trim() || "星核团队",
              invite_code: authInviteCode.trim(),
              ref_code: authRefCode.trim(),
              seed_sample: seedSample,
            }
          : { email: authEmail.trim(), password: authPassword };
      const res = await apiRequest<AuthSession>(endpoint, { method: "POST", body: JSON.stringify(payload) }, false);
      saveStoredTokens(res.access_token, res.refresh_token);
      setAuthed(true);
      notify(authTab === "register" ? "注册成功，已进入云端工作空间" : "登录成功", "ok");
    } catch (err) {
      notify(err instanceof Error ? err.message : "认证失败", "danger");
    } finally {
      setAuthLoading(false);
    }
  };

  const handleSwitchWorkspace = async (tenantId: string) => {
    if (!tenantId || tenantId === me?.tenant.id) return;
    try {
      const res = await apiRequest<AuthSession>("/api/saas/auth/switch-tenant", {
        method: "POST",
        body: JSON.stringify({ tenant_id: tenantId }),
      });
      saveStoredTokens(res.access_token, res.refresh_token);
      setPage("overview");
      notify(`已切换至工作空间「${res.tenant.name}」`, "ok");
      await loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "切换工作空间失败", "danger");
    }
  };

  const handleRedeemCard = async () => {
    const code = redeemCodeInput.trim();
    if (!code) {
      notify("请输入有效卡密", "warn");
      return;
    }
    setRedeemBusy(true);
    try {
      const res = await apiRequest<{ message?: string }>("/api/saas/workspace/redeem-card", {
        method: "POST",
        body: JSON.stringify({ code }),
      });
      setRedeemCodeInput("");
      notify(res.message || "卡密核销成功，权益已生效", "ok");
      await loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "卡密核销失败", "danger");
    } finally {
      setRedeemBusy(false);
    }
  };

  const handleExitSupportSession = async () => {
    await apiRequest("/api/saas/admin/support/exit", { method: "POST" }).catch(() => { });
    const restored = restoreAdminReturnTokens();
    if (!restored) {
      clearStoredTokens();
      setAuthed(false);
      return;
    }
    setPage("admin");
    notify("已退出客户排障会话，返回平台管理后台", "ok");
    await loadAll();
  };

  const handleLogout = async () => {
    const tokens = loadStoredTokens();
    if (tokens?.refresh) {
      await apiRequest("/api/saas/auth/logout", { method: "POST", body: JSON.stringify({ refresh_token: tokens.refresh }) }, false).catch(() => { });
    }
    clearStoredTokens();
    setAuthed(false);
    setMe(null);
    setOverview(null);
    setMbOpenChatId(null);
  };

  // Actions
  const openWizard = (preKind?: string) => {
    setDetailTask(null);
    setStudioPresetTargets(null);
    setWizKind(preKind || null);
    setStudioInitialTab("basic");
    setModal("wizard");
  };

  const openTaskEditor = (t: TaskItem, initialTab = "basic") => {
    setDetailTask(t);
    setStudioPresetTargets(null);
    setWizKind(t.kind);
    setStudioInitialTab(initialTab);
    setModal("wizard");
  };

  const handleDeleteTask = (task: TaskItem) => {
    askConfirm({
      title: "确认删除任务",
      message: `确定要删除任务「${task.name}」吗？`,
      detail: task.status === "running" ? "该任务正在云端运行中，删除后会立即停止执行且无法恢复。" : "删除后任务配置与统计将永久移除，无法恢复。",
      confirmLabel: "确认删除",
      onConfirm: async () => {
        try {
          await apiRequest(`/api/saas/tasks/${task.id}`, { method: "DELETE" });
          if (detailTask?.id === task.id) {
            setDetailTask(null);
            setModal(null);
          }
          notify("任务已删除", "ok");
          void loadAll();
        } catch (err) {
          notify(err instanceof Error ? err.message : "删除失败", "danger");
        }
      },
    });
  };

  const handleResetWorkspace = () => {
    askConfirm({
      title: "清空当前工作空间数据",
      message: "确认清空本工作空间中的全部业务数据？",
      detail: "将删除所有账号、代理与订阅、任务、会话、群资源与知识库（此操作不可撤销）；你的账号登录信息与 AI 模型配置会保留。",
      confirmLabel: "确认清空",
      onConfirm: async () => {
        setResetBusy(true);
        try {
          await apiRequest("/api/saas/workspace/reset", { method: "POST" });
          setMbOpenChatId(null);
          setSelectedConvId("");
          notify("已清空演示数据！现在可以开始配置真实代理并登录真实 Telegram 账号", "ok");
          void loadAll();
        } catch (err) {
          notify(err instanceof Error ? err.message : "清空失败", "danger");
        } finally {
          setResetBusy(false);
        }
      },
    });
  };

  const handleSyncAccount = async (accountId: string) => {
    if (accBusyMap[accountId]) return;
    setAccBusy(accountId, "处理中");
    try {
      const res = await apiRequest<{ groups_synced: number; chats_synced: number; joined_group_count: number }>(
        `/api/saas/accounts/${accountId}/sync`,
        { method: "POST" },
      );
      notify(`同步成功：新增 ${res.groups_synced} 个群（共 ${res.joined_group_count} 群）、同步 ${res.chats_synced} 条真实私聊`, "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "同步失败", "danger");
    } finally {
      setAccBusy(accountId, null);
    }
  };

  const handleDeleteAccount = async (accountId: string) => {
    try {
      await apiRequest(`/api/saas/accounts/${accountId}`, { method: "DELETE" });
      setSelectedAccIds((prev) => prev.filter((id) => id !== accountId));
      notify("已删除账号", "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "删除失败", "danger");
    }
  };

  // Per-account Bell Notification Toggle & 8 Single-Account Context Menu Actions
  const handleToggleAccountNotifications = async (a: AccountItem) => {
    const next = !(a.message_notifications_enabled ?? true);
    try {
      await apiRequest(`/api/saas/accounts/${a.id}/message-notifications`, {
        method: "POST",
        body: JSON.stringify({ enabled: next }),
      });
      setAccounts((prev) => prev.map((x) => (x.id === a.id ? { ...x, message_notifications_enabled: next } : x)));
      notify(next ? `${a.display_name} 已开启接收私聊消息` : `${a.display_name} 已静音（不再推送私聊消息）`, next ? "ok" : "warn");
    } catch (err) {
      notify(err instanceof Error ? err.message : "切换消息开关失败", "danger");
    }
  };

  const openAccountContextMenu = (e: React.MouseEvent, a: AccountItem) => {
    e.preventDefault();
    e.stopPropagation();
    if (isMobile) {
      setActiveAcc(a);
      setModal("accActions");
      return;
    }
    const menuW = 205;
    const menuH = 380;
    const x = Math.max(8, Math.min(e.clientX, window.innerWidth - menuW - 8));
    const y = Math.max(8, Math.min(e.clientY, window.innerHeight - menuH - 8));
    setCtxMenu({ account: a, x, y });
  };

  const runSingleAccountAction = async (
    a: AccountItem,
    action: "validate" | "harden" | "joinedGroups" | "edit" | "set2fa" | "devices" | "profile" | "persona" | "delete",
  ) => {
    setCtxMenu(null);
    setActiveAcc(a);
    if (action === "delete") {
      if (modal === "accActions") setModal(null);
      askConfirm({
        title: "确认删除账号",
        message: `确定要删除账号「${a.display_name}」（${a.phone}）吗？`,
        detail: "该账号将立即断开连接并从当前云空间移除其加密 Session 与关联记录，无法恢复。",
        confirmLabel: "删除账号",
        onConfirm: () => handleDeleteAccount(a.id),
      });
      return;
    }
    if (action === "validate") {
      if (modal === "accActions") setModal(null);
      if (accBusyMap[a.id]) return;
      setAccBusy(a.id, "处理中");
      try {
        const res = await apiRequest<{ ok: boolean; message: string; handle?: string }>(`/api/saas/accounts/${a.id}/validate`, { method: "POST" });
        notify(`验证 ${a.phone}：${res.message}`, res.ok ? "ok" : "danger");
        void loadAll();
      } catch (err) {
        notify(err instanceof Error ? err.message : "验证失败", "danger");
      } finally {
        setAccBusy(a.id, null);
      }
      return;
    }
    if (action === "harden") {
      if (modal === "accActions") setModal(null);
      askConfirm({
        title: "确认加固 Session",
        message: `确定要踢出账号「${a.display_name}」（${a.phone}）的其他所有登录设备吗？`,
        detail: "除当前云端会话外，该号在其他手机/电脑上的 Telegram 登录授权都会被立即注销。",
        confirmLabel: "确认踢出其他设备",
        tone: "warn",
        onConfirm: async () => {
          setAccBusy(a.id, "处理中");
          try {
            const res = await apiRequest<{ ok: boolean; message: string }>(`/api/saas/accounts/${a.id}/harden-session`, { method: "POST" });
            notify(`加固 Session（${a.phone}）：${res.message}`, res.ok ? "ok" : "warn");
            void loadAll();
          } catch (err) {
            notify(err instanceof Error ? err.message : "加固失败", "danger");
          } finally {
            setAccBusy(a.id, null);
          }
        },
      });
      return;
    }
    if (action === "joinedGroups") {
      setAccJoinedSearch("");
      setAccJoinedGroups([]);
      setModal("accJoinedGroups");
      setAccModalBusy(true);
      try {
        const res = await apiRequest<{ items: AccountJoinedGroupItem[] }>(`/api/saas/accounts/${a.id}/joined-groups`);
        setAccJoinedGroups(res.items || []);
      } catch (err) {
        notify(err instanceof Error ? err.message : "读取群资产失败", "danger");
      } finally {
        setAccModalBusy(false);
      }
      return;
    }
    if (action === "edit") {
      setEditAccName(a.display_name || "");
      const matchedGrp = accountGroupList.find((g) => g.name === a.group_name);
      setEditAccGroupId(matchedGrp?.id || "");
      setEditAccProxyVal(a.proxy_id ? (a.proxy_node_key ? `${a.proxy_id}::${a.proxy_node_key}` : a.proxy_id) : "");
      const matchedProf =
        apiProfiles.find((p) => p.api_id === a.api_id && (p.api_hash === (a.api_hash || "") || p.is_system)) ||
        apiProfiles.find((p) => p.api_id === a.api_id) ||
        null;
      setEditAccApiProfileId(matchedProf ? matchedProf.id : "");
      setEditAccNotif(a.message_notifications_enabled ?? true);
      setModal("editAccount");
      return;
    }
    if (action === "set2fa") {
      setSingle2faNew("");
      setSingle2faCur("");
      setModal("single2fa");
      return;
    }
    if (action === "devices") {
      setLoginDevices([]);
      setModal("loginDevices");
      setAccModalBusy(true);
      try {
        const res = await apiRequest<{ items: LoginDeviceItem[] }>(`/api/saas/accounts/${a.id}/login-devices`);
        setLoginDevices(res.items || []);
      } catch (err) {
        notify(err instanceof Error ? err.message : "读取登录设备失败", "danger");
      } finally {
        setAccModalBusy(false);
      }
      return;
    }
    if (action === "profile") {
      setSProfFirst(a.display_name || "");
      setSProfLast("");
      setSProfUser((a.handle || "").replace(/^@/, ""));
      setSProfBio("");
      setSProfAvatar(null);
      setModal("editProfile");
      setAccModalBusy(true);
      try {
        const res = await apiRequest<{ first_name: string; last_name: string; username: string; bio: string }>(`/api/saas/accounts/${a.id}/profile`);
        setSProfFirst(res.first_name || "");
        setSProfLast(res.last_name || "");
        setSProfUser(res.username || "");
        setSProfBio(res.bio || "");
      } catch (err) {
        notify(err instanceof Error ? err.message : "读取当前 Telegram 资料失败（可直接填写覆盖）", "warn");
      } finally {
        setAccModalBusy(false);
      }
      return;
    }
    if (action === "persona") {
      setPersonaDraft({});
      setModal("editPersona");
      setAccModalBusy(true);
      try {
        const res = await apiRequest<{ persona: Record<string, unknown> }>(`/api/saas/accounts/${a.id}/persona`);
        const p = res.persona || {};
        const norm: Record<string, string> = {};
        Object.entries(p).forEach(([k, v]) => {
          if (v !== null && v !== undefined) norm[k] = typeof v === "string" ? v : JSON.stringify(v);
        });
        setPersonaDraft(norm);
      } catch (err) {
        notify(err instanceof Error ? err.message : "读取人设失败", "danger");
      } finally {
        setAccModalBusy(false);
      }
    }
  };

  const handleSaveEditAccount = async () => {
    if (!activeAcc) return;
    setAccModalBusy(true);
    const sep = editAccProxyVal.indexOf("::");
    const pid = sep >= 0 ? editAccProxyVal.slice(0, sep) : editAccProxyVal;
    const nk = sep >= 0 ? editAccProxyVal.slice(sep + 2) : "";
    try {
      await apiRequest(`/api/saas/accounts/${activeAcc.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          display_name: editAccName.trim(),
          group_id: editAccGroupId,
          proxy_id: pid,
          proxy_node_key: nk,
          api_profile_id: editAccApiProfileId || undefined,
          message_notifications_enabled: editAccNotif,
        }),
      });
      setModal(null);
      notify("账号信息已更新", "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "保存失败", "danger");
    } finally {
      setAccModalBusy(false);
    }
  };

  const handleSubmitSingle2fa = async () => {
    if (!activeAcc || !single2faNew.trim()) {
      notify("请填写新二级密码", "warn");
      return;
    }
    setAccModalBusy(true);
    try {
      await apiRequest(`/api/saas/accounts/${activeAcc.id}/two-step-password`, {
        method: "POST",
        body: JSON.stringify({ password: single2faNew, current_password: single2faCur }),
      });
      setModal(null);
      notify(`账号 ${activeAcc.phone} 二级密码设置成功`, "ok");
    } catch (err) {
      notify(err instanceof Error ? err.message : "设置二级密码失败", "danger");
    } finally {
      setAccModalBusy(false);
    }
  };

  const handleKickLoginDevice = (device: LoginDeviceItem) => {
    if (!activeAcc) return;
    askConfirm({
      title: "确认踢出登录设备",
      message: `确定要强制注销设备「${device.device_model || device.app_name || "未知设备"}」吗？`,
      detail: `设备信息：${device.platform} ${device.system_version} · IP ${device.ip}（${device.country || "未知地区"}）`,
      confirmLabel: "确认踢出",
      onConfirm: async () => {
        setAccModalBusy(true);
        try {
          await apiRequest(`/api/saas/accounts/${activeAcc.id}/login-devices/${encodeURIComponent(device.hash)}/terminate`, { method: "POST" });
          setLoginDevices((prev) => prev.filter((d) => d.hash !== device.hash));
          notify("已踢出该设备", "ok");
        } catch (err) {
          notify(err instanceof Error ? err.message : "踢出失败", "danger");
        } finally {
          setAccModalBusy(false);
        }
      },
    });
  };

  const handleSaveSingleProfile = async () => {
    if (!activeAcc) return;
    setAccModalBusy(true);
    try {
      const res = await apiRequest<{ message: string }>(`/api/saas/accounts/${activeAcc.id}/profile`, {
        method: "PUT",
        body: JSON.stringify({
          first_name: sProfFirst,
          last_name: sProfLast,
          username: sProfUser.trim() || null,
          bio: sProfBio,
          avatar_file_id: sProfAvatar?.id || null,
        }),
      });
      setModal(null);
      notify(res.message || "资料已同步更新至 Telegram", "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "更新资料失败", "danger");
    } finally {
      setAccModalBusy(false);
    }
  };

  const handleSavePersona = async () => {
    if (!activeAcc) return;
    setAccModalBusy(true);
    try {
      await apiRequest(`/api/saas/accounts/${activeAcc.id}/persona`, {
        method: "PUT",
        body: JSON.stringify({ persona: personaDraft }),
      });
      setModal(null);
      notify(`账号 ${activeAcc.display_name} 的群组互动人设已保存`, "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "保存人设失败", "danger");
    } finally {
      setAccModalBusy(false);
    }
  };

  // Multi-select & Batch Account Operations + Account Group CRUD
  const toggleSelectAccount = (id: string) => {
    setSelectedAccIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };
  const visibleAccIds = accounts.map((a) => a.id);
  const allVisibleSelected = visibleAccIds.length > 0 && visibleAccIds.every((id) => selectedAccIds.includes(id));
  const toggleSelectAllVisible = () => {
    if (allVisibleSelected) {
      setSelectedAccIds((prev) => prev.filter((id) => !visibleAccIds.includes(id)));
    } else {
      setSelectedAccIds((prev) => Array.from(new Set([...prev, ...visibleAccIds])));
    }
  };

  const requireSelectedAccounts = (): string[] | null => {
    if (!selectedAccIds.length) {
      notify("请先勾选至少 1 个账号后再执行批量操作", "warn");
      return null;
    }
    return selectedAccIds;
  };

  const runBatchAction = async (
    action:
      | "delete"
      | "moveGroup"
      | "assignManualProxy"
      | "assignSubProxy"
      | "online"
      | "offline"
      | "validate"
      | "syncGroups"
      | "set2fa"
      | "harden"
      | "profile",
  ) => {
    setBatchMenuOpen(false);
    const ids = requireSelectedAccounts();
    if (!ids) return;

    if (action === "moveGroup") {
      setMoveTargetGroupId(accountGroupList[0]?.id || "");
      setModal("batchMoveGroup");
      return;
    }
    if (action === "set2fa") {
      setBatch2faNew("");
      setBatch2faCur("");
      setModal("batch2fa");
      return;
    }
    if (action === "profile") {
      setProfFirstNames("");
      setProfLastName("");
      setProfBio("");
      setProfUsernamePrefix("");
      setProfAvatars([]);
      setModal("batchProfile");
      return;
    }
    if (action === "delete") {
      askConfirm({
        title: "确认批量删除账号",
        message: `确定要批量删除选中的 ${ids.length} 个账号吗？`,
        detail: "此操作将断开这些账号的连接并从当前云空间永久移除其加密 Session，无法恢复。",
        confirmLabel: `删除 ${ids.length} 个账号`,
        onConfirm: async () => {
          setBatchBusy(true);
          try {
            const res = await apiRequest<{ deleted: number }>("/api/saas/accounts/bulk-delete", {
              method: "POST",
              body: JSON.stringify({ account_ids: ids }),
            });
            setSelectedAccIds([]);
            notify(`已批量删除 ${res.deleted} 个账号`, "ok");
            void loadAll();
          } catch (err) {
            notify(err instanceof Error ? err.message : "批量删除失败", "danger");
          } finally {
            setBatchBusy(false);
          }
        },
      });
      return;
    }
    if (action === "harden") {
      askConfirm({
        title: "确认批量加固 Session",
        message: `确定要为选中的 ${ids.length} 个账号踢出所有其他登录设备吗？`,
        detail: "除本平台当前云端会话外，这批账号在所有其他设备上的 Telegram 授权都会被立即注销。",
        confirmLabel: `批量加固 (${ids.length} 号)`,
        tone: "warn",
        onConfirm: async () => {
          setBatchBusy(true);
          try {
            const res = await apiRequest<{ succeeded: number; failed: number; results: BatchOpResultItem[]; terminated_total?: number }>(
              "/api/saas/accounts/bulk-harden-session",
              {
                method: "POST",
                body: JSON.stringify({ account_ids: ids }),
              },
            );
            setBatchResultTitle(`批量加固 Session 结果（成功 ${res.succeeded} · 失败 ${res.failed}）`);
            setBatchResults(res.results || []);
            setModal("batchResult");
            void loadAll();
          } catch (err) {
            notify(err instanceof Error ? err.message : "批量加固失败", "danger");
          } finally {
            setBatchBusy(false);
          }
        },
      });
      return;
    }
    if (action === "assignManualProxy" || action === "assignSubProxy") {
      setBatchBusy(true);
      try {
        const res = await apiRequest<{ assigned: number; pool_size: number }>("/api/saas/accounts/bulk-assign-proxy", {
          method: "POST",
          body: JSON.stringify({
            account_ids: ids,
            source_type: action === "assignManualProxy" ? "manual" : "subscription",
          }),
        });
        notify(
          `智能分配${action === "assignManualProxy" ? "手工代理" : "机场订阅节点"}完成：已将 ${res.assigned} 个账号均衡分配到 ${res.pool_size} 个独立节点`,
          "ok",
        );
        void loadAll();
      } catch (err) {
        notify(err instanceof Error ? err.message : "智能分配代理失败", "danger");
      } finally {
        setBatchBusy(false);
      }
      return;
    }

    setBatchBusy(true);
    try {
      let title = "";
      let res: { succeeded: number; failed: number; results: BatchOpResultItem[]; terminated_total?: number };
      if (action === "online" || action === "offline" || action === "validate") {
        const isOnline = action === "online";
        const isValidate = action === "validate";
        const opLabel = isValidate ? "批量验证" : isOnline ? "批量上线" : "批量下线";
        title = isValidate ? "批量验证结果" : isOnline ? "批量上线结果" : "批量下线结果";
        const concurrency = Math.max(1, Math.min(5, ids.length));
        const accById = new Map(accounts.map((a) => [a.id, a]));
        const resultsArr: BatchOpResultItem[] = new Array(ids.length);
        let cursor = 0;
        let doneCount = 0;
        setBatchProgress({ label: opLabel, done: 0, total: ids.length, concurrency });

        const runWorker = async () => {
          while (true) {
            const idx = cursor;
            cursor += 1;
            if (idx >= ids.length) return;
            const accId = ids[idx];
            const accObj = accById.get(accId);
            const phone = accObj?.phone || accObj?.display_name || accId;
            setAccBusy(accId, "处理中");
            try {
              if (isValidate) {
                const r = await apiRequest<{ ok: boolean; phone?: string; message?: string }>(
                  `/api/saas/accounts/${accId}/validate`,
                  { method: "POST" },
                );
                resultsArr[idx] = {
                  account_id: accId,
                  phone: r.phone || phone,
                  ok: Boolean(r.ok),
                  message: r.message || (r.ok ? "有效" : "异常"),
                };
              } else {
                const r = await apiRequest<{
                  ok: boolean;
                  phone?: string;
                  status?: string;
                  live_connected?: boolean;
                  joined_group_count?: number;
                  message?: string;
                }>(`/api/saas/accounts/${accId}/online`, {
                  method: "POST",
                  body: JSON.stringify({ online: isOnline }),
                });
                resultsArr[idx] = {
                  account_id: accId,
                  phone: r.phone || phone,
                  ok: Boolean(r.ok),
                  message: r.message || (isOnline ? "已上线" : "已下线"),
                };
                setAccounts((prev) =>
                  prev.map((x) =>
                    x.id === accId
                      ? {
                          ...x,
                          status: isOnline ? "online" : "offline",
                          live_connected: isOnline,
                          joined_group_count: r.joined_group_count ?? x.joined_group_count,
                          ...(isOnline ? { risk_code: "", risk_reason: "" } : {}),
                        }
                      : x,
                  ),
                );
              }
            } catch (err) {
              const msg = err instanceof Error ? err.message : isValidate ? "验证失败" : isOnline ? "上线失败" : "下线失败";
              resultsArr[idx] = { account_id: accId, phone, ok: false, message: msg.slice(0, 140) };
              if (isOnline) {
                const lowMsg = msg.toLowerCase();
                const inferredCode =
                  lowMsg.includes("封禁") || lowMsg.includes("banned")
                    ? "BANNED"
                    : lowMsg.includes("冻结") || lowMsg.includes("frozen")
                      ? "FROZEN"
                      : lowMsg.includes("未授权") || lowMsg.includes("失效") || lowMsg.includes("踢出") || lowMsg.includes("authkey")
                        ? "UNAUTHORIZED"
                        : lowMsg.includes("超时") || lowMsg.includes("timeout")
                          ? "TIMEOUT"
                          : lowMsg.includes("代理") || lowMsg.includes("节点") || lowMsg.includes("proxy") || lowMsg.includes("socks")
                            ? "PROXY_ERROR"
                            : lowMsg.includes("网络") || lowMsg.includes("connection") || lowMsg.includes("断开")
                              ? "NETWORK_ERROR"
                              : "CONNECT_FAILED";
                setAccounts((prev) =>
                  prev.map((x) =>
                    x.id === accId
                      ? { ...x, status: "offline", live_connected: false, risk_code: inferredCode, risk_reason: msg.slice(0, 140) }
                      : x,
                  ),
                );
              }
            } finally {
              setAccBusy(accId, null);
              doneCount += 1;
              setBatchProgress({ label: opLabel, done: doneCount, total: ids.length, concurrency });
            }
          }
        };

        await Promise.all(Array.from({ length: concurrency }, () => runWorker()));
        const succeeded = resultsArr.filter((r) => r?.ok).length;
        const failed = resultsArr.length - succeeded;
        res = { succeeded, failed, results: resultsArr };
      } else if (action === "syncGroups") {
        title = "批量同步群资产结果";
        ids.forEach((id) => setAccBusy(id, "处理中"));
        try {
          res = await apiRequest("/api/saas/accounts/bulk-sync-groups", {
            method: "POST",
            body: JSON.stringify({ account_ids: ids }),
          });
        } finally {
          ids.forEach((id) => setAccBusy(id, null));
        }
      } else {
        title = "批量加固 Session 结果";
        ids.forEach((id) => setAccBusy(id, "处理中"));
        try {
          res = await apiRequest("/api/saas/accounts/bulk-harden-session", {
            method: "POST",
            body: JSON.stringify({ account_ids: ids }),
          });
        } finally {
          ids.forEach((id) => setAccBusy(id, null));
        }
      }
      setBatchResultTitle(`${title}（成功 ${res.succeeded} · 失败 ${res.failed}）`);
      setBatchResults(res.results || []);
      setModal("batchResult");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "批量执行失败", "danger");
    } finally {
      setBatchProgress(null);
      setBatchBusy(false);
    }
  };

  const handleSubmitBatchMoveGroup = async () => {
    const ids = requireSelectedAccounts();
    if (!ids) return;
    setBatchBusy(true);
    try {
      const grp = accountGroupList.find((g) => g.id === moveTargetGroupId);
      const res = await apiRequest<{ moved: number; group_name: string }>("/api/saas/accounts/bulk-move-group", {
        method: "POST",
        body: JSON.stringify({
          account_ids: ids,
          group_id: grp ? grp.id : null,
          group_name: grp ? grp.name : "默认分组",
        }),
      });
      setModal(null);
      notify(`已将 ${res.moved} 个账号移至分组「${res.group_name}」`, "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "移动分组失败", "danger");
    } finally {
      setBatchBusy(false);
    }
  };

  const handleSubmitBatch2fa = async () => {
    const ids = requireSelectedAccounts();
    if (!ids) return;
    if (!batch2faNew.trim()) {
      notify("请输入要设置的新二级密码", "warn");
      return;
    }
    setBatchBusy(true);
    try {
      const res = await apiRequest<{ succeeded: number; failed: number; results: BatchOpResultItem[] }>(
        "/api/saas/accounts/bulk-two-step-password",
        {
          method: "POST",
          body: JSON.stringify({ account_ids: ids, password: batch2faNew, current_password: batch2faCur }),
        },
      );
      setBatchResultTitle(`批量设置二级密码（成功 ${res.succeeded} · 失败 ${res.failed}）`);
      setBatchResults(res.results || []);
      setModal("batchResult");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "批量设置二级密码失败", "danger");
    } finally {
      setBatchBusy(false);
    }
  };

  const handleUploadBatchAvatars = async (files: FileList | null) => {
    if (!files?.length) return;
    setUploading(true);
    try {
      const items = await uploadGeneralFiles("avatar", files);
      setProfAvatars((prev) => [...prev, ...items]);
      notify(`已上传 ${items.length} 张云端头像`, "ok");
    } catch (err) {
      notify(err instanceof Error ? err.message : "上传头像失败", "danger");
    } finally {
      setUploading(false);
    }
  };

  const handleSubmitBatchProfile = async () => {
    const ids = requireSelectedAccounts();
    if (!ids) return;
    const names = profFirstNames.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    if (!names.length && !profLastName.trim() && !profBio.trim() && !profUsernamePrefix.trim() && !profAvatars.length) {
      notify("请至少填写一项要修改的资料或上传头像", "warn");
      return;
    }
    setBatchBusy(true);
    try {
      const res = await apiRequest<{ succeeded: number; failed: number; results: BatchOpResultItem[] }>(
        "/api/saas/accounts/bulk-profile",
        {
          method: "POST",
          body: JSON.stringify({
            account_ids: ids,
            first_names: names,
            last_name: profLastName.trim() ? profLastName.trim() : null,
            bio: profBio.trim() ? profBio.trim() : null,
            username_prefix: profUsernamePrefix.trim(),
            avatar_file_ids: profAvatars.map((a) => a.id),
          }),
        },
      );
      setBatchResultTitle(`批量设置资料（成功 ${res.succeeded} · 失败 ${res.failed}）`);
      setBatchResults(res.results || []);
      setModal("batchResult");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "批量设置资料失败", "danger");
    } finally {
      setBatchBusy(false);
    }
  };

  const openGroupEditorModal = (existing?: AccountGroupItem | null) => {
    if (existing) {
      setEditGroupId(existing.id);
      setGrpNameInput(existing.name);
      setGrpDescInput(existing.description || "");
      setGrpRiskInput(existing.risk_policy || "standard");
      setGrpProxyInput(existing.default_proxy_id || "");
    } else {
      setEditGroupId(null);
      setGrpNameInput("");
      setGrpDescInput("");
      setGrpRiskInput("standard");
      setGrpProxyInput("");
    }
    setModal("manageGroups");
  };

  const handleDropAccountsToGroup = async (targetGroupId: string | null, targetGroupName: string, draggedAccId: string) => {
    setDragOverGroupKey(null);
    const ids = draggedAccId && selectedAccIds.includes(draggedAccId) ? selectedAccIds : [draggedAccId].filter(Boolean);
    if (!ids.length) return;
    try {
      const res = await apiRequest<{ moved: number; group_name: string }>("/api/saas/accounts/bulk-move-group", {
        method: "POST",
        body: JSON.stringify({ account_ids: ids, group_id: targetGroupId, group_name: targetGroupName }),
      });
      notify(`已将 ${res.moved} 个账号拖入分组「${res.group_name}」`, "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "拖拽移动分组失败", "danger");
    }
  };

  const handleSaveAccountGroup = async () => {
    if (!grpNameInput.trim()) {
      notify("请填写分组名称", "warn");
      return;
    }
    try {
      const payload = {
        name: grpNameInput.trim(),
        description: grpDescInput.trim(),
        risk_policy: grpRiskInput,
        default_proxy_id: grpProxyInput || null,
      };
      if (editGroupId) {
        const old = accountGroupList.find((x) => x.id === editGroupId);
        await apiRequest(`/api/saas/account-groups/${editGroupId}`, { method: "PATCH", body: JSON.stringify(payload) });
        if (old && accGroupFilter === old.name) setAccGroupFilter(payload.name);
        notify(`分组「${payload.name}」已保存`, "ok");
      } else {
        await apiRequest("/api/saas/account-groups", { method: "POST", body: JSON.stringify(payload) });
        setAccGroupFilter(payload.name);
        notify(`新分组「${payload.name}」已创建`, "ok");
      }
      setModal(null);
      setEditGroupId(null);
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "保存分组失败", "danger");
    }
  };

  const handleDeleteAccountGroup = (g: AccountGroupItem) => {
    askConfirm({
      title: "确认删除账号分组",
      message: `确定要删除分组「${g.name}」吗？`,
      detail: `原组内 ${g.account_count} 个账号不会被删除，将自动移至「默认分组」。`,
      confirmLabel: "删除分组",
      onConfirm: async () => {
        try {
          await apiRequest(`/api/saas/account-groups/${g.id}`, { method: "DELETE" });
          if (accGroupFilter === g.name) setAccGroupFilter("all");
          if (modal === "manageGroups" && editGroupId === g.id) setModal(null);
          notify(`已删除分组「${g.name}」，组内账号已移至默认分组`, "ok");
          void loadAll();
        } catch (err) {
          notify(err instanceof Error ? err.message : "删除分组失败", "danger");
        }
      },
    });
  };

  const handleRebindAccountProxy = async (accountId: string, encodedVal: string) => {
    const sepIdx = encodedVal.indexOf("::");
    const proxyId = sepIdx >= 0 ? encodedVal.slice(0, sepIdx) : encodedVal;
    const nodeKey = sepIdx >= 0 ? encodedVal.slice(sepIdx + 2) : "";
    try {
      await apiRequest(`/api/saas/accounts/${accountId}`, {
        method: "PATCH",
        body: JSON.stringify({ proxy_id: proxyId, proxy_node_key: nodeKey }),
      });
      notify("已切换账号绑定的代理节点，重新上线生效", "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "改绑代理失败", "danger");
    }
  };

  const handleDeleteProxy = (p: ProxyNodeItem) => {
    const isSub = p.proxy_type === "订阅";
    const boundHint =
      p.bound_accounts > 0
        ? `当前有 ${p.bound_accounts} 个 Telegram 账号绑定在此${isSub ? "订阅" : "代理"}上，删除后这些账号将自动解绑为「直连 / 无代理」。`
        : "当前没有账号绑定到此项，删除后无法恢复。";
    askConfirm({
      title: isSub ? "确认删除机场订阅" : "确认删除代理",
      message: `确定要删除${isSub ? "订阅" : "代理"}「${p.name}」吗？`,
      detail: `${isSub ? `共包含 ${p.nodes_total} 个节点。` : `地址：${p.endpoint}。`}${boundHint}`,
      confirmLabel: isSub ? "确认删除订阅" : "确认删除代理",
      onConfirm: async () => {
        try {
          await apiRequest(`/api/saas/proxies/${p.id}`, { method: "DELETE" });
          if (expandedProxyId === p.id) setExpandedProxyId(null);
          notify(`已删除${isSub ? "订阅" : "代理"}「${p.name}」`, "ok");
          void loadAll();
        } catch (err) {
          notify(err instanceof Error ? err.message : "删除失败", "danger");
        }
      },
    });
  };

  const handleRefreshSingleProxy = async (proxyId: string) => {
    setProxyBusy(proxyId);
    try {
      const res = await apiRequest<{ ok?: boolean; message?: string; parsed?: number; supported?: number }>(`/api/saas/proxies/${proxyId}/refresh`, { method: "POST" });
      notify(res.message || (res.supported !== undefined ? `订阅刷新成功：共 ${res.supported} 个节点` : "代理检测完成"), res.ok === false ? "warn" : "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "刷新失败", "danger");
    } finally {
      setProxyBusy(null);
    }
  };

  const handleTestSingleProxy = async (p: ProxyNodeItem) => {
    if (p.proxy_type === "订阅") {
      setExpandedProxyId(p.id);
    }
    const total = p.proxy_type === "订阅" ? (p.sub_nodes?.length || p.nodes_total || 1) : 1;
    setTestingProxyIds((prev) => ({ ...prev, [p.id]: true }));
    setProxyTestProgress((prev) => ({
      ...prev,
      [p.id]: {
        proxy_id: p.id,
        proxy_name: p.name,
        scope: p.proxy_type === "订阅" ? "subscription" : "node",
        stage: "preparing",
        done: 0,
        total,
        ok_count: 0,
        failed_count: 0,
        avg_latency_ms: 0,
        current_node: p.proxy_type === "订阅" ? "正在初始化云端测速通道..." : `正在测速 ${p.name}...`,
        finished: false,
      },
    }));
    try {
      const res = await apiRequest<{
        ok: boolean;
        latency_ms: number;
        nodes_online: number;
        nodes_total: number;
        message: string;
        summary?: ProxySummary;
      }>(`/api/saas/proxies/${p.id}/test`, { method: "POST" });
      if (res.summary) setProxySummary(res.summary);
      setProxyTestProgress((prev) => ({
        ...prev,
        [p.id]: {
          proxy_id: p.id,
          proxy_name: p.name,
          scope: p.proxy_type === "订阅" ? "subscription" : "node",
          stage: res.ok ? "done" : "error",
          done: res.nodes_total || total,
          total: res.nodes_total || total,
          ok_count: res.nodes_online,
          failed_count: Math.max(0, (res.nodes_total || total) - res.nodes_online),
          avg_latency_ms: res.latency_ms,
          current_node: res.message,
          finished: true,
        },
      }));
      notify(`${p.name}：${res.message}`, res.ok ? "ok" : "warn");
      void loadAll();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "测速失败";
      setProxyTestProgress((prev) => ({
        ...prev,
        [p.id]: {
          proxy_id: p.id,
          proxy_name: p.name,
          scope: p.proxy_type === "订阅" ? "subscription" : "node",
          stage: "error",
          done: 0,
          total,
          ok_count: 0,
          failed_count: total,
          avg_latency_ms: 0,
          current_node: msg,
          finished: true,
        },
      }));
      notify(msg, "danger");
    } finally {
      setTestingProxyIds((prev) => ({ ...prev, [p.id]: false }));
    }
  };

  const handleTestSingleSubNode = async (proxyId: string, sn: ProxySubNode) => {
    const k = `${proxyId}::${sn.node_key}`;
    setTestingNodeKey(k);
    try {
      const res = await apiRequest<{
        ok: boolean;
        latency_ms: number;
        handshake_ms?: number;
        last_error: string;
        message: string;
        proxy_latency_ms: number;
        proxy_handshake_ms?: number;
        nodes_online: number;
        nodes_total: number;
      }>(`/api/saas/proxies/${proxyId}/nodes/test`, {
        method: "POST",
        body: JSON.stringify({ node_key: sn.node_key }),
      });
      setProxySummary((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          items: prev.items.map((item) => {
            if (item.id !== proxyId) return item;
            return {
              ...item,
              latency_ms: res.proxy_latency_ms || item.latency_ms,
              handshake_ms: res.proxy_handshake_ms || item.handshake_ms,
              nodes_online: res.nodes_online,
              sub_nodes: (item.sub_nodes || []).map((n) =>
                n.node_key === sn.node_key
                  ? {
                      ...n,
                      ok: res.ok,
                      latency_ms: res.latency_ms,
                      handshake_ms: res.handshake_ms ?? n.handshake_ms,
                      last_error: res.last_error,
                    }
                  : n,
              ),
            };
          }),
        };
      });
      notify(res.message, res.ok ? "ok" : "warn");
    } catch (err) {
      notify(err instanceof Error ? err.message : "节点测速失败", "danger");
    } finally {
      setTestingNodeKey(null);
    }
  };

  const handleAddGroupManual = async () => {
    if (!newGroupLink.trim()) {
      notify("请输入 @群用户名 或 https://t.me/...", "warn");
      return;
    }
    try {
      await apiRequest("/api/saas/groups", { method: "POST", body: JSON.stringify({ link: newGroupLink.trim() }) });
      setNewGroupLink("");
      notify("已添加群链接，有在线账号时可点「刷新信息」核验人数与发言权限", "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "添加失败", "danger");
    }
  };

  const handleStartNewDm = async () => {
    if (!newDmTarget.trim() || !newDmText.trim()) {
      notify("请填写对方 @用户名/手机号 与首条消息内容", "warn");
      return;
    }
    setNewDmBusy(true);
    try {
      const res = await apiRequest<{ conversation_id: string; peer_name: string }>("/api/saas/conversations/start", {
        method: "POST",
        body: JSON.stringify({ account_id: newDmAccountId || null, target: newDmTarget.trim(), message: newDmText.trim() }),
      });
      setModal(null);
      setNewDmTarget("");
      setNewDmText("");
      setSelectedConvId(res.conversation_id);
      if (isMobile) setMbOpenChatId(res.conversation_id);
      notify(`已向 ${res.peer_name} 发送真实 Telegram 私聊`, "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "发起私聊失败", "danger");
    } finally {
      setNewDmBusy(false);
    }
  };

  const handleSaveFixedReplyText = async () => {
    try {
      await apiRequest("/api/saas/settings/fixed_reply_all", {
        method: "PUT",
        body: JSON.stringify({ value: { enabled: overview?.fixed_reply_all ?? false, text: fixedReplyText } }),
      });
      notify("统一固定回复文案已保存", "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "保存失败", "danger");
    }
  };

  const toggleTask = async (taskId: string) => {
    try {
      const updated = await apiRequest<
        TaskItem & {
          preflight_failed?: boolean;
          preflight_message?: string;
          preflight_errors?: Array<any>;
          preflight_checks?: Array<any>;
        }
      >(`/api/saas/tasks/${taskId}/toggle`, { method: "POST" });
      if (updated.preflight_failed) {
        notify(`启动前置校验未通过（已暂停启动）：${updated.preflight_message || "请检查小号在线状态与权限"}`, "danger");
        if (modal !== "wizard") {
          setDetailTask(updated);
          setStudioInitialTab(updated.kind === "group_engagement" ? "groups" : "accounts");
          setModal("wizard");
        }
      } else {
        notify(`任务「${updated.name}」已${updated.status === "running" ? "启动" : "暂停"}`, updated.status === "running" ? "ok" : "warn");
      }
      if (detailTask?.id === taskId) setDetailTask(updated);
      void loadAll();
      return updated;
    } catch (err) {
      notify(err instanceof Error ? err.message : "操作失败", "danger");
      return null;
    }
  };

  const handleUploadTaskMedia = async (files: FileList | null) => {
    if (!files || !files.length) return;
    setUploading(true);
    try {
      const items = await uploadGeneralFiles("task_media", files);
      setWizUploads((prev) => [...prev, ...items]);
      notify(`已上传 ${items.length} 个云端媒体附件`, "ok");
    } catch (err) {
      notify(err instanceof Error ? err.message : "上传失败", "danger");
    } finally {
      setUploading(false);
    }
  };

  const resolveAddApiProfileId = () =>
    accApiProfileId || apiProfiles.find((p) => p.is_default)?.id || apiProfiles[0]?.id || "";

  const handleUploadSessions = async (files: FileList | null) => {
    if (!files || !files.length) return;
    setUploading(true);
    try {
      const res = await uploadSessionFiles(files, accGroup, accProxyId, resolveAddApiProfileId());
      setModal(null);
      notify(`已加密上传并导入 ${res.imported} 个 Telegram 会话至云端加密仓库`, "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "会话上传失败", "danger");
    } finally {
      setUploading(false);
    }
  };

  const handleStartPhoneLogin = async () => {
    if (!accPhone.trim()) {
      notify("请填写带国际区号的手机号，如 +852...", "warn");
      return;
    }
    setLoginBusy(true);
    try {
      const chosenProfileId = resolveAddApiProfileId();
      const res = await apiRequest<{ login_id: string; message: string }>("/api/saas/accounts/login/start", {
        method: "POST",
        body: JSON.stringify({
          phone: accPhone.trim(),
          display_name: accName.trim(),
          group_name: accGroup,
          proxy_id: accProxyId || null,
          api_profile_id: chosenProfileId || null,
        }),
      });
      setLoginId(res.login_id);
      setLoginStep("code");
      notify(res.message, "ok");
    } catch (err) {
      notify(err instanceof Error ? err.message : "发送验证码失败", "danger");
    } finally {
      setLoginBusy(false);
    }
  };

  const handleSubmitLoginCode = async () => {
    if (!loginCode.trim()) {
      notify("请输入 Telegram 验证码", "warn");
      return;
    }
    setLoginBusy(true);
    try {
      const res = await apiRequest<{ completed?: boolean; needs_password?: boolean; message?: string }>(
        `/api/saas/accounts/login/${loginId}/code`,
        { method: "POST", body: JSON.stringify({ code: loginCode.trim() }) },
      );
      if (res.needs_password) {
        setLoginStep("password");
        notify(res.message || "请输入两步验证密码", "warn");
      } else {
        setModal(null);
        setLoginStep("phone");
        setLoginCode("");
        setLogin2fa("");
        notify("Telegram 账号真实登录成功并已加密上线", "ok");
        void loadAll();
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : "验证码校验失败", "danger");
    } finally {
      setLoginBusy(false);
    }
  };

  const handleSubmitLogin2fa = async () => {
    if (!login2fa) return;
    setLoginBusy(true);
    try {
      await apiRequest(`/api/saas/accounts/login/${loginId}/password`, {
        method: "POST",
        body: JSON.stringify({ password: login2fa }),
      });
      setModal(null);
      setLoginStep("phone");
      setLoginCode("");
      setLogin2fa("");
      notify("2FA 验证通过，账号已加密上线", "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "2FA 验证失败", "danger");
    } finally {
      setLoginBusy(false);
    }
  };

  const handleToggleAccount = async (accountId: string) => {
    if (accBusyMap[accountId]) return;
    setAccBusy(accountId, "处理中");
    try {
      const res = await apiRequest<{ status: string; joined_group_count?: number; sync?: { groups_synced: number; chats_synced: number } }>(`/api/saas/accounts/${accountId}/toggle`, { method: "POST" });
      const nowOnline = res.status === "online";
      setAccounts((prev) =>
        prev.map((x) =>
          x.id === accountId
            ? {
                ...x,
                status: nowOnline ? "online" : "offline",
                live_connected: nowOnline,
                joined_group_count: res.joined_group_count ?? x.joined_group_count,
                ...(nowOnline ? { risk_code: "", risk_reason: "" } : {}),
              }
            : x,
        ),
      );
      notify(
        nowOnline
          ? `真实上线成功 · 共 ${res.joined_group_count ?? 0} 群` + (res.sync ? `（已自动同步 ${res.sync.groups_synced} 群 / ${res.sync.chats_synced} 私聊）` : "")
          : "账号已断开下线",
        "ok",
      );
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "连接失败", "danger");
      void loadAll();
    } finally {
      setAccBusy(accountId, null);
    }
  };

  const handleAddProxy = async () => {
    if (!prxName.trim() || !prxEndpoint.trim()) {
      notify("请填写代理名称与地址/订阅链接", "warn");
      return;
    }
    try {
      await apiRequest("/api/saas/proxies", {
        method: "POST",
        body: JSON.stringify({
          name: prxName,
          proxy_type: prxType,
          endpoint: prxEndpoint,
          username: prxUser,
          password: prxPass,
        }),
      });
      setModal(null);
      setPrxName("");
      setPrxEndpoint("");
      setPrxUser("");
      setPrxPass("");
      notify(prxType === "订阅" ? "订阅已添加并尝试解析真实节点" : "代理已添加，请点击实测验证连通性", "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "添加代理失败", "danger");
    }
  };

  const handleSaveAiConfig = async () => {
    setAiBusy(true);
    try {
      const res = await apiRequest<AiConfigResponse>("/api/saas/ai/config", {
        method: "PUT",
        body: JSON.stringify({
          source: aiSource,
          provider: aiProvider,
          base_url: aiBaseUrl,
          model: aiModel,
          api_key: aiApiKey || null,
          system_prompt: aiPrompt,
        }),
      });
      setAiCfg(res);
      setAiSource(res.config.source === "custom" ? "custom" : "system");
      setAiApiKey("");
      notify(
        res.config.source === "system"
          ? "已切换为系统自带 AI（调用将计入本月套餐 AI Token 配额）"
          : "已保存自定义 AI 模型配置（使用自有 Key，不计入套餐 AI Token 配额）",
        "ok",
      );
    } catch (err) {
      notify(err instanceof Error ? err.message : "保存 AI 配置失败", "danger");
    } finally {
      setAiBusy(false);
    }
  };

  const handleTestAi = async () => {
    setAiBusy(true);
    try {
      const res = await apiRequest<{
        ok: boolean;
        source?: string;
        model: string;
        reply: string;
        tokens?: number;
        billed_to_quota?: boolean;
      }>("/api/saas/ai/test", { method: "POST" });
      const modeTag = res.billed_to_quota ? "系统自带 · 已计入套餐配额" : "自定义 API · 不扣套餐配额";
      notify(`AI 连通成功 (${res.model} · ${modeTag})：${res.reply}`, "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "AI 测试失败", "danger");
    } finally {
      setAiBusy(false);
    }
  };

  const handleAiSuggestReply = async () => {
    if (!activeConv) return;
    setAiBusy(true);
    try {
      const res = await apiRequest<{ suggestion: string }>(`/api/saas/conversations/${activeConv.id}/ai-suggest`, { method: "POST" });
      setChatInput(res.suggestion);
      notify("已基于知识库生成 AI 建议回复，确认后点击发送", "ok");
    } catch (err) {
      notify(err instanceof Error ? err.message : "生成失败", "danger");
    } finally {
      setAiBusy(false);
    }
  };

  const handleProxyAction = async (_kind: "test") => {
    setProxyBusy("test");
    try {
      const next = await apiRequest<ProxySummary>("/api/saas/proxies/test-all", { method: "POST" });
      setProxySummary(next);
      notify(
        `并发实测完成：${next.nodes_online}/${next.nodes_total} 节点可连 Telegram · 均延 ${next.avg_latency_ms}ms`,
        "ok",
      );
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "代理测速失败", "danger");
    } finally {
      setProxyBusy(null);
    }
  };

  const toggleFixedReply = async () => {
    const next = !(overview?.fixed_reply_all ?? false);
    try {
      await apiRequest("/api/saas/settings/fixed_reply_all", {
        method: "PUT",
        body: JSON.stringify({ value: { enabled: next, text: fixedReplyText } }),
      });
      notify(next ? "已开启全员统一固定回复" : "已关闭统一固定回复", "brand");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "切换失败", "danger");
    }
  };

  const activeConv = useMemo(
    () => conversations.find((c) => c.id === (mbOpenChatId || selectedConvId)) || conversations[0] || null,
    [conversations, mbOpenChatId, selectedConvId],
  );

  const sendChatMessage = async (text: string, attachmentId?: string) => {
    if (!activeConv || !text.trim()) return;
    try {
      const qs = chatReplyChannel !== "auto" ? `?reply_channel=${encodeURIComponent(chatReplyChannel)}` : "";
      const res = await apiRequest<{ delivery?: { delivered: boolean; note: string } }>(`/api/saas/conversations/${activeConv.id}/messages${qs}`, {
        method: "POST",
        body: JSON.stringify({ content: text.trim(), attachment_file_id: attachmentId || null }),
      });
      setChatInput("");
      if (res.delivery) notify(res.delivery.note, res.delivery.delivered ? "ok" : "warn");
      void loadAll();
      window.setTimeout(() => {
        if (chatEndRef.current?.parentElement) {
          chatEndRef.current.parentElement.scrollTop = chatEndRef.current.parentElement.scrollHeight;
        }
      }, 80);
    } catch (err) {
      notify(err instanceof Error ? err.message : "发送失败", "danger");
    }
  };

  const handleClickChatButton = async (convId: string, messageId: string, btn: Record<string, any>) => {
    const busyKey = `${messageId}:${String(btn.id || btn.text || "")}`;
    setChatActionBusy(busyKey);
    try {
      const res = await apiRequest<{ ok: boolean; message: string }>(`/api/saas/conversations/${convId}/click-button`, {
        method: "POST",
        body: JSON.stringify({ message_id: messageId, button: btn }),
      });
      notify(res.message || "已执行按钮交互", res.ok ? "ok" : "warn");
      await loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "按钮交互失败", "danger");
    } finally {
      setChatActionBusy(null);
    }
  };

  const handleRefreshChatLive = async (convId: string) => {
    setChatActionBusy("refresh");
    try {
      const res = await apiRequest<{ ok: boolean; message: string }>(`/api/saas/conversations/${convId}/refresh`, { method: "POST" });
      notify(res.message || "已刷新实时消息", "ok");
      await loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "刷新失败", "danger");
    } finally {
      setChatActionBusy(null);
    }
  };

  const handleVerifyChatStatus = async (convId: string) => {
    setChatActionBusy("verify");
    try {
      const res = await apiRequest<{ ok: boolean; verified: boolean; message: string }>(`/api/saas/conversations/${convId}/verify-status`, { method: "POST" });
      notify(res.message, res.verified ? "ok" : "warn");
      await loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "复核状态失败", "danger");
    } finally {
      setChatActionBusy(null);
    }
  };

  const renderVerificationHeaderBar = (conv: ConversationItem) => {
    const cm = (conv.meta || {}) as Record<string, any>;
    if (cm.conv_kind !== "group_verification") return null;
    const isVerified = cm.verification_status === "verified";
    const activeBot = String(cm.active_bot_username || "").trim();
    return (
      <div
        style={{
          padding: "8px 12px",
          background: isVerified ? "rgba(16,185,129,0.08)" : "rgba(124,58,237,0.07)",
          borderBottom: `1px solid ${isVerified ? "rgba(16,185,129,0.28)" : "rgba(124,58,237,0.25)"}`,
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 8,
          flexWrap: "wrap",
          fontSize: 12,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", minWidth: 0 }}>
          <span
            className={`pill ${isVerified ? "ok" : "ai"}`}
            style={{ height: 21, fontWeight: 600 }}
          >
            {isVerified ? "✓ 入群验证已通过" : "● 待人工入群验证"}
          </span>
          {activeBot && (
            <div style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 11.5 }}>
              <span style={{ color: "var(--ink-3)" }}>回复发往：</span>
              <select
                className="select select-sm"
                style={{ height: 24, width: 138, fontSize: 11 }}
                value={chatReplyChannel}
                onChange={(e) => setChatReplyChannel(e.target.value as "auto" | "group" | "bot")}
              >
                <option value="auto">验证Bot @{activeBot}</option>
                <option value="group">目标群内</option>
              </select>
            </div>
          )}
        </div>
        <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
          <button
            type="button"
            className="btn btn-sm"
            disabled={chatActionBusy !== null}
            onClick={() => void handleRefreshChatLive(conv.id)}
          >
            {chatActionBusy === "refresh" ? "刷新中..." : "刷新最新消息"}
          </button>
          {!isVerified && (
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={chatActionBusy !== null}
              onClick={() => void handleVerifyChatStatus(conv.id)}
            >
              {chatActionBusy === "verify" ? "复核中..." : "复核入群状态"}
            </button>
          )}
        </div>
      </div>
    );
  };

  const renderRichChatStream = (conv: ConversationItem) => (
    <div className="chat-stream">
      {conv.messages.map((m) => {
        const mm = (m.meta || {}) as Record<string, any>;
        const mediaList: Array<Record<string, any>> = Array.isArray(mm.media) ? mm.media : [];
        const buttonRows: Array<Array<Record<string, any>>> = Array.isArray(mm.buttons) ? mm.buttons : [];
        const isSystem = m.sender_type === "system";
        if (isSystem) {
          return (
            <div
              key={m.id}
              style={{
                alignSelf: "center",
                maxWidth: "92%",
                padding: "6px 11px",
                borderRadius: 8,
                background: m.content.startsWith("✅") ? "rgba(16,185,129,0.10)" : "rgba(124,58,237,0.08)",
                border: `1px solid ${m.content.startsWith("✅") ? "rgba(16,185,129,0.28)" : "rgba(124,58,237,0.20)"}`,
                color: "var(--ink-1)",
                fontSize: 11.5,
                lineHeight: 1.5,
                textAlign: "left",
                margin: "2px 0",
              }}
            >
              {m.content}
              <span className="mono" style={{ marginLeft: 8, fontSize: 10, color: "var(--ink-3)" }}>{formatShortTime(m.created_at)}</span>
            </div>
          );
        }
        const senderLabel =
          m.direction === "out"
            ? m.sender_type === "ai"
              ? "AI 自动回复"
              : m.sender_type === "fixed"
                ? "固定回复"
                : "人工发送"
            : m.sender_type === "bot" || mm.is_bot
              ? `🤖 ${String(mm.sender_name || "验证机器人")}`
              : String(mm.sender_name || conv.peer_handle);
        return (
          <div key={m.id} className={`bubble-wrap ${m.direction} ${m.sender_type === "ai" ? "ai-msg" : ""}`}>
            <div className="bubble" style={{ display: "grid", gap: 6, whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
              {mediaList.map((med, mi) =>
                med.data_url ? (
                  <img
                    key={mi}
                    src={String(med.data_url)}
                    alt={String(med.filename || "图片")}
                    onClick={() => setLightboxImg({ url: String(med.data_url), title: String(med.filename || "图片预览") })}
                    style={{
                      maxWidth: isMobile ? 220 : 280,
                      maxHeight: 260,
                      borderRadius: 8,
                      cursor: "zoom-in",
                      objectFit: "contain",
                      background: "rgba(15,23,42,0.04)",
                      border: "1px solid rgba(15,23,42,0.1)",
                    }}
                    title="点击查看大图"
                  />
                ) : (
                  <div
                    key={mi}
                    style={{
                      padding: "6px 9px",
                      borderRadius: 7,
                      background: "rgba(15,23,42,0.06)",
                      fontSize: 11.5,
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 6,
                    }}
                  >
                    <span>
                      {med.kind === "voice" ? "🎤" : med.kind === "video" ? "🎬" : med.kind === "audio" ? "🎵" : "📎"}
                    </span>
                    <span>{String(med.filename || "媒体附件")}</span>
                    {Number(med.size_bytes || 0) > 0 && (
                      <span className="mono" style={{ fontSize: 10.5, opacity: 0.7 }}>
                        {Math.max(1, Math.round(Number(med.size_bytes) / 1024))}KB
                      </span>
                    )}
                  </div>
                ),
              )}
              {m.content && <div>{m.content}</div>}
              {mm.delivered === false && mm.delivery_note && (
                <div style={{ fontSize: 10.5, color: "var(--danger)" }}>⚠ {String(mm.delivery_note)}</div>
              )}
            </div>
            {buttonRows.length > 0 && (
              <div style={{ display: "grid", gap: 5, marginTop: 5, maxWidth: isMobile ? "92%" : 360 }}>
                {buttonRows.map((row, ri) => (
                  <div key={ri} style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                    {row.map((btn, bi) => {
                      const bKey = `${m.id}:${String(btn.id || btn.text || bi)}`;
                      const isBusy = chatActionBusy === bKey;
                      const rawUrl = String(btn.url || "").trim();
                      const isTgDeepLink = /^tg:\/\//i.test(rawUrl) || /^https?:\/\/(?:www\.)?(?:t|telegram)\.me\/[^/?#]+\?.*\bstart(?:group)?=/i.test(rawUrl);
                      const bKind = String(btn.kind || "callback") === "url" && isTgDeepLink ? "bot_start" : String(btn.kind || "callback");
                      const isExternalWebUrl = bKind === "url" && rawUrl && /^https?:\/\//i.test(rawUrl) && !isTgDeepLink;
                      if (isExternalWebUrl) {
                        return (
                          <a
                            key={bi}
                            href={rawUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="btn btn-sm"
                            style={{ flex: "1 1 auto", justifyContent: "center", textDecoration: "none", fontSize: 11.5 }}
                          >
                            {String(btn.text)} ↗
                          </a>
                        );
                      }
                      return (
                        <button
                          key={bi}
                          type="button"
                          className={`btn btn-sm ${bKind === "bot_start" || bKind === "join_channel_url" ? "btn-primary" : ""}`}
                          style={{ flex: "1 1 auto", justifyContent: "center", fontSize: 11.5 }}
                          disabled={chatActionBusy !== null}
                          title={bKind === "bot_start" ? `将使用执行号 ${conv.account_handle} 在当前窗口启动验证 Bot（不打开本机 TG）` : undefined}
                          onClick={() => void handleClickChatButton(conv.id, m.id, btn)}
                        >
                          {isBusy
                            ? "处理中..."
                            : bKind === "bot_start"
                              ? `🤖 ${String(btn.text)}（云端执行号）`
                              : bKind === "join_channel_url"
                                ? `➕ ${String(btn.text)}（云端执行号）`
                                : String(btn.text)}
                        </button>
                      );
                    })}
                  </div>
                ))}
              </div>
            )}
            <div className="bubble-meta">
              <span>{senderLabel}</span>
              <span>{formatShortTime(m.created_at)}</span>
            </div>
          </div>
        );
      })}
      <div ref={chatEndRef} />
    </div>
  );

  const handleChatAttachment = async (files: FileList | null) => {
    if (!files?.length || !activeConv) return;
    setChatUploading(true);
    try {
      const [uploaded] = await uploadGeneralFiles("task_media", files);
      await sendChatMessage(`[云端附件] ${uploaded.original_name}`, uploaded.id);
      notify("附件已上传并发送", "ok");
    } catch (err) {
      notify(err instanceof Error ? err.message : "附件上传失败", "danger");
    } finally {
      setChatUploading(false);
    }
  };

  const handleUploadList = async (targetKind: "groups" | "contacts", files: FileList | null) => {
    if (!files?.length) return;
    try {
      const res = await uploadTargetListFile(targetKind, files[0]);
      notify(`从 ${res.filename} 导入 ${res.imported} 条记录`, "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "名单导入失败", "danger");
    }
  };

  const handleUploadKnowledge = async (files: FileList | null) => {
    if (!files?.length) return;
    try {
      const res = await uploadKnowledgeFile(files[0]);
      notify(`已上传知识库「${res.name}」（${res.items_count} 条）`, "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "文档上传失败", "danger");
    }
  };

  // =========================================================================
  // AUTH SCREEN
  // =========================================================================
  if (!authed) {
    const isDark = theme === "dark";
    const lineStroke = isDark ? "rgba(148,163,184,0.14)" : "rgba(15,23,42,0.075)";
    const ringStroke = isDark ? "rgba(148,163,184,0.22)" : "rgba(100,116,139,0.22)";
    const facetStroke = isDark ? "rgba(191,219,254,0.42)" : "rgba(100,116,139,0.34)";
    return (
      <div className="auth-shell">
        <div className="auth-hero">
          {/* Architectural Precision Grid + Faceted AI Crystal Orbital Core */}
          <div className="auth-bg-art" aria-hidden="true">
            <svg
              viewBox="0 0 820 900"
              preserveAspectRatio="xMidYMid slice"
              width="100%"
              height="100%"
              style={{ display: "block" }}
            >
              <defs>
                <radialGradient id="scCrystalCoreGlow" cx="50%" cy="50%" r="50%">
                  <stop offset="0%" stopColor="#3b82f6" stopOpacity={isDark ? "0.75" : "0.52"} />
                  <stop offset="38%" stopColor="#60a5fa" stopOpacity={isDark ? "0.28" : "0.18"} />
                  <stop offset="100%" stopColor="#3b82f6" stopOpacity="0" />
                </radialGradient>
                <radialGradient id="scNodeGlow" cx="50%" cy="50%" r="50%">
                  <stop offset="0%" stopColor="#2563eb" stopOpacity="0.95" />
                  <stop offset="55%" stopColor="#60a5fa" stopOpacity="0.35" />
                  <stop offset="100%" stopColor="#60a5fa" stopOpacity="0" />
                </radialGradient>
                <linearGradient id="scFacetLight" x1="0%" y1="0%" x2="100%" y2="100%">
                  <stop offset="0%" stopColor={isDark ? "#60a5fa" : "#ffffff"} stopOpacity={isDark ? "0.2" : "0.86"} />
                  <stop offset="100%" stopColor={isDark ? "#1e3a8a" : "#dbeafe"} stopOpacity={isDark ? "0.08" : "0.38"} />
                </linearGradient>
                <linearGradient id="scFacetShade" x1="0%" y1="0%" x2="100%" y2="100%">
                  <stop offset="0%" stopColor={isDark ? "#3b82f6" : "#e2e8f0"} stopOpacity={isDark ? "0.14" : "0.52"} />
                  <stop offset="100%" stopColor={isDark ? "#0f172a" : "#cbd5e1"} stopOpacity={isDark ? "0.28" : "0.26"} />
                </linearGradient>
                <linearGradient id="scOrbitBand" x1="0%" y1="0%" x2="100%" y2="100%">
                  <stop offset="0%" stopColor={isDark ? "#60a5fa" : "#94a3b8"} stopOpacity="0.06" />
                  <stop offset="50%" stopColor={isDark ? "#93c5fd" : "#64748b"} stopOpacity={isDark ? "0.35" : "0.28"} />
                  <stop offset="100%" stopColor={isDark ? "#60a5fa" : "#94a3b8"} stopOpacity="0.08" />
                </linearGradient>
              </defs>

              {/* Architectural hairline structural grid */}
              <g stroke={lineStroke} strokeWidth="1" fill="none">
                <line x1="252" y1="0" x2="252" y2="900" />
                <line x1="774" y1="0" x2="774" y2="900" />
                <line x1="0" y1="158" x2="820" y2="158" />
                <line x1="0" y1="744" x2="820" y2="744" />
                {/* Registration L-ticks at architectural intersections */}
                <path d="M242 158 H252 V148 M262 158 H252 V168" stroke={ringStroke} />
                <path d="M764 158 H774 V148 M784 158 H774 V168" stroke={ringStroke} />
                <path d="M242 744 H252 V734 M262 744 H252 V754" stroke={ringStroke} />
                <path d="M764 744 H774 V734 M784 744 H774 V754" stroke={ringStroke} />
              </g>

              {/* Centered Orbital + Faceted AI Crystal Core */}
              <g transform="translate(514 452)">
                {/* Soft ambient blue halo */}
                <circle cx="0" cy="0" r="195" fill="url(#scCrystalCoreGlow)" opacity="0.65" />

                {/* Outer precision compass rings */}
                <circle cx="0" cy="0" r="308" fill="none" stroke={ringStroke} strokeWidth="1" />
                <circle cx="0" cy="0" r="218" fill="none" stroke={ringStroke} strokeWidth="0.9" strokeDasharray="3 6" />
                <circle cx="0" cy="0" r="154" fill="none" stroke={ringStroke} strokeWidth="0.8" opacity="0.7" />

                {/* Precision axis crosshairs & tiny degree ticks */}
                <g stroke={ringStroke} strokeWidth="0.9" opacity="0.8">
                  <line x1="0" y1="-320" x2="0" y2="-296" />
                  <line x1="0" y1="296" x2="0" y2="320" />
                  <line x1="-320" y1="0" x2="-296" y2="0" />
                  <line x1="296" y1="0" x2="320" y2="0" />
                  <rect x="-4" y="-312" width="8" height="8" fill={isDark ? "#0b1220" : "#f7f9fc"} />
                  <rect x="-4" y="304" width="8" height="8" fill={isDark ? "#0b1220" : "#f7f9fc"} />
                  <line x1="-4" y1="-238" x2="4" y2="-230" />
                  <line x1="4" y1="-238" x2="-4" y2="-230" />
                  <line x1="196" y1="-196" x2="208" y2="-208" />
                  <line x1="-206" y1="196" x2="-218" y2="208" />
                </g>

                {/* Tilted 3D elliptical orbit bands */}
                <g transform="rotate(-24)">
                  <ellipse cx="0" cy="0" rx="228" ry="84" fill="none" stroke="url(#scOrbitBand)" strokeWidth="10" opacity="0.5" />
                  <ellipse cx="0" cy="0" rx="228" ry="84" fill="none" stroke={ringStroke} strokeWidth="1.2" />
                  <ellipse cx="0" cy="0" rx="212" ry="74" fill="none" stroke={ringStroke} strokeWidth="0.8" strokeDasharray="4 7" />
                </g>
                <g transform="rotate(28)">
                  <ellipse cx="0" cy="0" rx="188" ry="66" fill="none" stroke={ringStroke} strokeWidth="1" opacity="0.75" />
                </g>

                {/* Central 3D Faceted Icosahedron / Polyhedron Crystal */}
                <g stroke={facetStroke} strokeWidth="1.15" strokeLinejoin="round">
                  {/* Outer hexagon shell facets */}
                  <polygon points="0,-116 100,-58 0,-18" fill="url(#scFacetLight)" />
                  <polygon points="0,-116 -100,-58 0,-18" fill="url(#scFacetLight)" opacity="0.92" />
                  <polygon points="100,-58 100,58 0,-18" fill="url(#scFacetShade)" />
                  <polygon points="-100,-58 -100,58 0,-18" fill="url(#scFacetLight)" opacity="0.78" />
                  <polygon points="100,58 0,116 0,-18" fill="url(#scFacetShade)" opacity="0.92" />
                  <polygon points="-100,58 0,116 0,-18" fill="url(#scFacetShade)" opacity="0.72" />

                  {/* Inner triangular wireframe ribs for crisp geometric depth */}
                  <polygon points="0,-116 62,14 -62,14" fill="none" stroke={facetStroke} strokeWidth="1" opacity="0.85" />
                  <polygon points="0,116 62,14 -62,14" fill="url(#scFacetLight)" opacity="0.55" />
                  <line x1="100" y1="-58" x2="62" y2="14" />
                  <line x1="-100" y1="-58" x2="-62" y2="14" />
                  <line x1="100" y1="58" x2="62" y2="14" />
                  <line x1="-100" y1="58" x2="-62" y2="14" />
                  <line x1="-100" y1="-58" x2="100" y2="-58" strokeDasharray="3 4" opacity="0.45" />
                  <line x1="-100" y1="58" x2="100" y2="58" strokeDasharray="3 4" opacity="0.45" />
                </g>

                {/* Luminous AI Neural Core Glow */}
                <circle cx="0" cy="-18" r="46" fill="url(#scCrystalCoreGlow)" />
                <circle cx="0" cy="-18" r="6" fill="#3b82f6" opacity="0.92" />
                <circle cx="0" cy="-18" r="2.4" fill="#ffffff" />

                {/* Glowing Orbital Nodes */}
                <circle cx="152" cy="146" r="14" fill="url(#scNodeGlow)" />
                <circle cx="152" cy="146" r="3.4" fill="#2563eb" />
                <circle cx="-164" cy="126" r="14" fill="url(#scNodeGlow)" />
                <circle cx="-164" cy="126" r="3.2" fill="#3b82f6" />
                <circle cx="192" cy="-124" r="10" fill="url(#scNodeGlow)" opacity="0.8" />
                <circle cx="192" cy="-124" r="2.5" fill="#60a5fa" />
              </g>
            </svg>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <BrandLogo size={32} />
            <strong style={{ fontSize: 15, letterSpacing: "-0.01em" }}>星核引擎 Cloud</strong>
          </div>

          <div className="auth-hero-copy">
            <span className="auth-hero-pill">
              <Icon name="spark" size={13} />
              <span>AI 驱动 · Telegram 云端自动获客引擎</span>
            </span>
            <h1>
              AI 智能云端获客
              <br />
              隐私与资产绝对可控
            </h1>
            <p>
              7×24h 全自动线索捕获、AI 意向筛选与矩阵转化 · 端到端密文隔离
            </p>
          </div>

          <div className="auth-trust-row">
            <div className="auth-trust-chip">
              <span style={{ color: "var(--brand)", display: "inline-flex" }}><Icon name="lock" size={13} /></span>
              <span>AES-256 密文托管</span>
            </div>
            <div className="auth-trust-chip">
              <span style={{ color: "var(--brand)", display: "inline-flex" }}><Icon name="spark" size={13} /></span>
              <span>AI 自动拓客与转化</span>
            </div>
            <div className="auth-trust-chip">
              <span style={{ color: "var(--brand)", display: "inline-flex" }}><Icon name="shield" size={13} /></span>
              <span>独立沙箱零信任隔离</span>
            </div>
          </div>
        </div>

        <div className="auth-form-wrap">
          <form className="auth-box" onSubmit={handleAuthSubmit}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, marginBottom: 22 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 11 }}>
                <BrandLogo size={38} />
                <div>
                  <div style={{ fontWeight: 700, fontSize: 17, letterSpacing: "-0.015em" }}>星核引擎 Cloud</div>
                  <div style={{ fontSize: 12, color: "var(--ink-3)", marginTop: 1 }}>AI Telegram 云端自动获客工作台</div>
                </div>
              </div>
              <button
                type="button"
                className="auth-mode-pill"
                onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
              >
                <span>{theme === "dark" ? "☀ 浅色" : "☾ 深色"}</span>
              </button>
            </div>

            {registerPolicy?.mode === "admin_only" ? (
              <div style={{ marginBottom: 18, padding: "9px 12px", borderRadius: 10, background: "var(--surface-2)", border: "1px solid var(--border)", fontSize: 12, color: "var(--ink-2)" }}>
                受邀开户模式 · 请使用管理员开通的账号登录
              </div>
            ) : (
              <div className="auth-seg" style={{ marginBottom: 20 }}>
                <button type="button" className={authTab === "login" ? "active" : ""} onClick={() => setAuthTab("login")}>
                  安全登录
                </button>
                <button type="button" className={authTab === "register" ? "active" : ""} onClick={() => setAuthTab("register")}>
                  {registerPolicy?.mode === "invite_only" ? "邀请码注册" : "注册账号"}
                </button>
              </div>
            )}

            <div style={{ display: "grid", gap: 14 }}>
              {authTab === "register" && (
                <>
                  <div>
                    <label className="field-label">
                      {registerPolicy?.mode === "invite_only"
                        ? "邀请码 / 开户卡密 / 推荐码（必填）"
                        : "邀请码 / 开户卡密 / 推荐码（选填）"}
                    </label>
                    <div className="auth-input-wrap">
                      <span className="auth-input-ico"><Icon name="spark" size={14} /></span>
                      <input
                        className="input mono auth-input"
                        required={registerPolicy?.mode === "invite_only" && !authRefCode}
                        value={authInviteCode}
                        onChange={(e) => setAuthInviteCode(e.target.value)}
                        placeholder={authRefCode ? `已绑定推荐码 ${authRefCode}（可叠加卡密）` : "SC-REG-... / 邀请码 / 推荐码"}
                      />
                    </div>
                    {authRefCode && (
                      <div style={{ fontSize: 11.5, color: "var(--ok)", marginTop: 4 }}>
                        ✓ 已识别专属推广码 <strong className="mono">{authRefCode}</strong>
                      </div>
                    )}
                  </div>
                  <div>
                    <label className="field-label">工作空间名称</label>
                    <div className="auth-input-wrap">
                      <span className="auth-input-ico"><Icon name="users" size={14} /></span>
                      <input
                        className="input auth-input"
                        value={authWsName}
                        onChange={(e) => setAuthWsName(e.target.value)}
                        placeholder="例如：出海运营一组"
                      />
                    </div>
                  </div>
                </>
              )}

              <div>
                <label className="field-label">工作邮箱</label>
                <div className="auth-input-wrap">
                  <span className="auth-input-ico">
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                      <rect x="3" y="5" width="18" height="14" rx="2.5" />
                      <path d="m3 7 9 6 9-6" />
                    </svg>
                  </span>
                  <input
                    className="input auth-input"
                    type="email"
                    required
                    value={authEmail}
                    onChange={(e) => setAuthEmail(e.target.value)}
                    placeholder="name@company.com"
                  />
                  {authEmail && (
                    <button
                      type="button"
                      className="auth-input-action"
                      aria-label="清空邮箱"
                      onClick={() => setAuthEmail("")}
                    >
                      ✕
                    </button>
                  )}
                </div>
              </div>

              <div>
                <label className="field-label">安全密码</label>
                <div className="auth-input-wrap">
                  <span className="auth-input-ico"><Icon name="lock" size={14} /></span>
                  <input
                    className="input auth-input"
                    type={authShowPwd ? "text" : "password"}
                    required
                    minLength={8}
                    value={authPassword}
                    onChange={(e) => setAuthPassword(e.target.value)}
                    placeholder="请输入密码（至少 8 位）"
                  />
                  <button
                    type="button"
                    className="auth-input-action"
                    aria-label={authShowPwd ? "隐藏密码" : "显示密码"}
                    onClick={() => setAuthShowPwd((v) => !v)}
                  >
                    {authShowPwd ? (
                      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94" />
                        <path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19" />
                        <line x1="1" y1="1" x2="23" y2="23" />
                      </svg>
                    ) : (
                      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
                        <circle cx="12" cy="12" r="3" />
                      </svg>
                    )}
                  </button>
                </div>
              </div>

              {authTab === "register" && (
                <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, color: "var(--ink-2)", cursor: "pointer" }}>
                  <input type="checkbox" checked={seedSample} onChange={(e) => setSeedSample(e.target.checked)} />
                  预置演示数据
                </label>
              )}

              <button className="btn auth-submit-btn" type="submit" disabled={authLoading}>
                <Icon name="lock" size={14} />
                <span>{authLoading ? "加密验证中..." : authTab === "register" ? "安全注册并进入工作台" : "加密登录"}</span>
              </button>
            </div>

            <div className="auth-footer-trust">
              <span><Icon name="shield" size={12} /> AES-256-GCM</span>
              <span><Icon name="lock" size={12} /> TLS 1.3 加密</span>
              <span><Icon name="spark" size={12} /> 7×24h AI 托管</span>
            </div>
          </form>
        </div>
        {toast && <div className="toast-bar">{toast.text}</div>}
      </div>
    );
  }

  // =========================================================================
  // DERIVED PROXY DISPLAY
  // =========================================================================
  const ps = proxySummary;
  const psOff = ps ? ps.status === "stopped" || ps.status === "error" : false;
  const psLedColor = !ps ? "var(--ink-3)" : ps.status === "error" ? "var(--danger)" : ps.status === "stopped" || ps.status === "degraded" ? "var(--warn)" : "var(--ok)";
  const psShortLabel = !ps ? "读取中" : ps.status === "error" ? "代理异常" : ps.status === "stopped" ? "代理已停" : ps.status === "degraded" ? (ps.nodes_online === 0 ? "无可用节点" : "节点偏慢") : "代理运行中";
  const psFullLabel = !ps ? "代理服务" : ps.status === "error" ? "代理服务异常" : ps.status === "stopped" ? "代理服务维护中" : ps.status === "degraded" ? (ps.nodes_online === 0 ? "运行中 · 暂无可用节点" : "运行中 · 通信偏慢") : "云端代理运行中";
  const psCardCls = !ps ? "" : ps.status === "error" ? "is-error" : ps.status === "stopped" ? "is-warn" : "";

  const unreadCount = overview?.kpis.unread_messages ?? 0;
  const riskCount = overview?.kpis.risk_accounts ?? 0;
  const filteredTasks = tasks.filter((t) => {
    const ms = taskFilter === "all" || t.status === taskFilter;
    const mq = !taskQuery.trim() || t.name.toLowerCase().includes(taskQuery.trim().toLowerCase());
    return ms && mq;
  });
  const filteredLogs = logs.filter((l) => logLevel === "all" || l.level === logLevel);

  const renderTaskProgress = (t: TaskItem) => {
    if (t.kind === "active_user_collect") {
      const covered = Number(t.metrics.covered_groups ?? t.metrics.groups_total ?? 0);
      const collected = Number(t.metrics.done ?? t.metrics.hits ?? 0);
      const skippedCnt = Number(t.metrics.skipped ?? 0);
      const rounds = Number(t.metrics.poll_rounds ?? 0);
      const liveMsg = t.status === "running" ? String(t.metrics.live_message || "").trim() : "";
      return (
        <div style={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 185 }}>
          <span className="mono" style={{ fontSize: 12, color: "var(--ink-1)" }}>
            {covered} 群{rounds > 0 ? ` · 第${rounds}轮` : ""} · 已入池 <strong style={{ color: collected > 0 ? "var(--ok)" : undefined }}>{collected}</strong> 人
            {skippedCnt > 0 ? ` · 过滤 ${skippedCnt}` : ""}
          </span>
          {liveMsg && (
            <span style={{ fontSize: 11, color: "var(--ink-3)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: 260 }} title={liveMsg}>
              {liveMsg}
            </span>
          )}
        </div>
      );
    }
    if (t.continuous) {
      if (t.kind === "monitor") {
        const covered = Number(t.metrics.covered_groups ?? 0);
        const resolved = Number(t.metrics.resolved_groups ?? 0);
        const scanned = Number(t.metrics.scanned_messages ?? 0);
        const hits = Number(t.metrics.hits ?? 0);
        const aiFiltered = Number(t.metrics.ai_filtered ?? 0);
        const isFwd = (t.config as Record<string, any>)?.behavior_mode === "forward";
        const delivered = isFwd ? Number(t.metrics.forward_count ?? 0) : Number(t.metrics.dm_count ?? 0);
        const liveMsg = t.status === "running" ? String(t.metrics.live_message || "").trim() : "";
        return (
          <div style={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 185 }}>
            <span className="mono" style={{ fontSize: 12, color: "var(--ink-1)" }}>
              监听 {resolved > 0 ? `${resolved}/${covered}` : covered} 群 · 已扫 {scanned} 条 · 命中 <strong style={{ color: hits > 0 ? "var(--brand)" : undefined }}>{hits}</strong>
              {aiFiltered > 0 ? ` · 拦截 ${aiFiltered}` : ""} · {isFwd ? "转发" : "私聊"} <strong style={{ color: delivered > 0 ? "var(--ok)" : undefined }}>{delivered}</strong>
            </span>
            {liveMsg && (
              <span style={{ fontSize: 11, color: "var(--ink-3)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: 260 }} title={liveMsg}>
                {liveMsg}
              </span>
            )}
          </div>
        );
      }
      if (t.kind === "account_nurture") {
        const rd = Number(t.metrics.round ?? 0);
        const bi = Number(t.metrics.batch_index ?? 0);
        const bt = Number(t.metrics.batch_total ?? 0);
        const onCnt = Number(t.metrics.online_accounts ?? 0);
        const hits = Number(t.metrics.hits ?? 0);
        const reads = Number(t.metrics.reads ?? 0);
        const reacts = Number(t.metrics.reactions ?? 0);
        const sent = Number(t.metrics.messages_sent ?? 0) + Number(t.metrics.replies_sent ?? 0);
        const joins = Number(t.metrics.joins ?? 0);
        const liveMsg = t.status === "running" ? String(t.metrics.live_message || "").trim() : "";
        return (
          <div style={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 185 }}>
            <span className="mono" style={{ fontSize: 12, color: "var(--ink-1)" }}>
              {rd > 0 ? `第${rd}轮` : "待首轮"}
              {bt > 0 ? ` · 批 ${bi}/${bt}` : ""}
              {t.status === "running" ? ` · 在线 ${onCnt} 号` : ""} · 动作 <strong style={{ color: hits > 0 ? "var(--ok)" : undefined }}>{hits}</strong>
              <span style={{ color: "var(--ink-3)" }}>（读{reads}/赞{reacts}/发{sent}{joins > 0 ? `/加${joins}` : ""}）</span>
            </span>
            {liveMsg && (
              <span style={{ fontSize: 11, color: "var(--ink-3)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: 260 }} title={liveMsg}>
                {liveMsg}
              </span>
            )}
          </div>
        );
      }
      return (
        <span className="mono" style={{ fontSize: 12, color: "var(--ink-2)" }}>
          覆盖 {String(t.metrics.covered_groups ?? 0)} 群 · {String(t.metrics.active_hours ?? "0h")} · 触发 {String(t.metrics.hits ?? 0)} 次
        </span>
      );
    }
    const done = Number(t.metrics.done ?? 0);
    const manualVerify = Number(t.metrics.manual_verify ?? 0);
    const pendingAppr = Number(t.metrics.pending_approval ?? 0);
    const failed = Number(t.metrics.failed ?? 0);
    const skipped = Number(t.metrics.skipped ?? 0);
    const accSw = Number(t.metrics.auto_account_switches ?? 0);
    const netSw = Number(t.metrics.auto_network_switches ?? 0);
    const processed = Math.max(Number(t.metrics.processed ?? 0), done + manualVerify + pendingAppr + failed + skipped);
    const total = Math.max(1, Number(t.metrics.total ?? 1));
    const pct = Math.min(100, Math.round((processed / total) * 100));
    const donePct = Math.min(100, (done / total) * 100);
    const manualPct = t.kind === "bulk_join_groups" ? Math.min(Math.max(0, 100 - donePct), (manualVerify / total) * 100) : 0;
    const warnPct = Math.min(Math.max(0, 100 - donePct - manualPct), ((skipped + (t.kind === "bulk_join_groups" ? pendingAppr : 0)) / total) * 100);
    const failPct = Math.min(Math.max(0, 100 - donePct - manualPct - warnPct), (failed / total) * 100);
    const liveMsg = t.status === "running" ? String(t.metrics.live_message || "").trim() : "";
    const nextRaw = t.status === "running" ? String(t.metrics.next_run_at || "").trim() : "";
    let nextClock = "";
    if (nextRaw) {
      const iso = /[zZ]$|[+-]\d\d:\d\d$/.test(nextRaw) ? nextRaw : `${nextRaw}Z`;
      const ms = Date.parse(iso);
      if (!Number.isNaN(ms) && ms > Date.now()) {
        const d = new Date(ms);
        nextClock = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
      }
    }
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 4, minWidth: 185 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 11.5, gap: 6, flexWrap: "wrap" }}>
          <span className="mono" style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            <span>{processed} / {total}</span>
            <span style={{ color: "var(--ok)", fontWeight: 600 }}>成功 {done}</span>
            {t.kind === "bulk_join_groups" && (
              <span style={{ color: manualVerify > 0 ? "#7c3aed" : "var(--ink-3)", fontWeight: manualVerify > 0 ? 600 : 400 }}>
                待人工 {manualVerify}
              </span>
            )}
            {failed > 0 && <span style={{ color: "var(--danger)" }}>失败 {failed}</span>}
          </span>
          <span className="mono" style={{ color: "var(--ink-3)" }}>{pct}%</span>
        </div>
        <div style={{ height: 6, width: "100%", borderRadius: 999, background: "rgba(148,163,184,0.22)", overflow: "hidden", display: "flex" }}>
          {donePct > 0 && <div style={{ width: `${donePct}%`, background: "#10b981", transition: "width 0.35s ease" }} />}
          {manualPct > 0 && <div style={{ width: `${manualPct}%`, background: "#8b5cf6", transition: "width 0.35s ease" }} />}
          {warnPct > 0 && <div style={{ width: `${warnPct}%`, background: "#f59e0b", transition: "width 0.35s ease" }} />}
          {failPct > 0 && <div style={{ width: `${failPct}%`, background: "#ef4444", transition: "width 0.35s ease" }} />}
        </div>
        {(liveMsg || nextClock || accSw > 0 || netSw > 0) && (
          <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap", fontSize: 10.5 }}>
            {nextClock && <span className="mono" style={{ color: "var(--brand)", fontWeight: 600 }}>下次 {nextClock}</span>}
            {accSw > 0 && <span style={{ color: "var(--brand)" }}>换号{accSw}</span>}
            {netSw > 0 && <span style={{ color: "var(--ok)" }}>换网{netSw}</span>}
            {liveMsg && (
              <span style={{ color: "var(--ink-2)", maxWidth: 210, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={liveMsg}>
                {liveMsg}
              </span>
            )}
          </div>
        )}
      </div>
    );
  };

  const renderStatusPill = (status: string) => {
    if (status === "running") return <span className="pill ok"><i className="dot" />运行中</span>;
    if (status === "paused") return <span className="pill warn"><i className="dot" />已暂停</span>;
    if (status === "completed") return <span className="pill brand"><i className="dot" />已完成</span>;
    return <span className="pill"><i className="dot" />草稿</span>;
  };

  // =========================================================================
  // MAIN VIEWS
  // =========================================================================
  const renderOverviewView = () => {
    const k = overview?.kpis;
    const hasDemo = (k?.demo_accounts ?? 0) > 0;
    const noAccounts = (k?.total_accounts ?? 0) === 0;
    return (
      <>
        {hasDemo ? (
          <div className="card" style={{ marginBottom: 12, borderColor: "rgba(245,158,11,0.45)", background: "rgba(245,158,11,0.08)", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap", padding: "10px 13px" }}>
            <div style={{ fontSize: 12.5 }}>
              <strong>当前空间包含旧版演示数据</strong>（演示账号无真实 Session、示例代理 IP 无法连通）。点击右侧一键清空，即可接入你的真实代理与 Telegram 账号。
            </div>
            <div style={{ display: "flex", gap: 6, flexShrink: 0 }}>
              <button className="btn btn-sm btn-danger" disabled={resetBusy} onClick={() => void handleResetWorkspace()}>
                {resetBusy ? "清空中..." : "一键清空演示数据"}
              </button>
              <button className="btn btn-sm btn-primary" onClick={() => { setAccTab("phone"); setLoginStep("phone"); setModal("addAccount"); }}>
                接入真实账号
              </button>
            </div>
          </div>
        ) : noAccounts ? (
          <div className="card" style={{ marginBottom: 12, borderColor: "var(--brand)", background: "var(--brand-tint)", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap", padding: "10px 13px" }}>
            <div style={{ fontSize: 12.5 }}>
              <strong>快速开始真实运行：</strong>① 添加 Telegram 小号 → ② 从系统群库或自有群库选择群组创建任务。系统线路与 AI 已托管，通常无需额外配置。
            </div>
            <div style={{ display: "flex", gap: 6, flexShrink: 0, flexWrap: "wrap" }}>
              <button className="btn btn-sm btn-primary" onClick={() => { setAccTab("phone"); setLoginStep("phone"); setModal("addAccount"); }}>
                添加 Telegram 小号
              </button>
              <button className="btn btn-sm" onClick={() => jumpTo("groups")}>
                浏览群库
              </button>
            </div>
          </div>
        ) : null}

        <div className="kpi-grid">
          <button className="kpi-card" onClick={() => jumpTo("accounts")}>
            <div className="kpi-top"><span>在线托管账号</span><Icon name="accounts" size={14} /></div>
            <div className="kpi-val num">
              {k?.online_accounts ?? 0}
              <span style={{ fontSize: 13, color: "var(--ink-3)", fontWeight: 500 }}> / {k?.total_accounts ?? 0}</span>
            </div>
            <div className="kpi-sub">
              {riskCount ? <span style={{ color: "var(--danger)" }}>{riskCount} 个触发冷却</span> : "全部连接健康"}
            </div>
          </button>
          <button className="kpi-card" onClick={() => jumpTo("tasks")}>
            <div className="kpi-top"><span>云端运行任务</span><Icon name="tasks" size={14} /></div>
            <div className="kpi-val num">{k?.running_tasks ?? 0}</div>
            <div className="kpi-sub">关网页仍 7×24h 执行</div>
          </button>
          <button className="kpi-card" onClick={() => jumpTo("inbox")}>
            <div className="kpi-top"><span>待接管私聊</span><Icon name="inbox" size={14} /></div>
            <div className="kpi-val num" style={{ color: unreadCount ? "var(--brand)" : "inherit" }}>{unreadCount}</div>
            <div className="kpi-sub">AI 正在自动托管其余会话</div>
          </button>
          <button className="kpi-card" onClick={() => jumpTo("logs")}>
            <div className="kpi-top"><span>今日命中线索</span><Icon name="radar" size={14} /></div>
            <div className="kpi-val num">{k?.today_leads ?? 0}</div>
            <div className="kpi-sub">监控 {k?.monitor_hits ?? 0} · AI 互动 {k?.engage_hits ?? 0}</div>
          </button>
        </div>

        {/* Ultra-compact Proxy & Node Strip (Mobile: 2-line clickable card; PC: crisp 1-line bar) */}
        {ps && (
          isMobile ? (
            <button className={`proxy-mini-strip ${psCardCls}`} onClick={() => jumpTo("proxies")}>
              <div style={{ minWidth: 0, flex: 1 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, flexWrap: "wrap" }}>
                  <span className="p-led" style={{ background: psLedColor }} />
                  <strong>{psShortLabel}</strong>
                  {!psOff && ps.avg_latency_ms > 0 && (
                    <span className={`pill ${ps.avg_latency_ms < 1000 ? "ok" : "warn"} mono`} style={{ height: 20, fontSize: 11 }}>
                      <i className="dot" />通信 {ps.avg_latency_ms}ms
                    </span>
                  )}
                </div>
                <div className="mono" style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 3, display: "flex", gap: 5, flexWrap: "wrap" }}>
                  {psOff ? (
                    <span style={{ color: ps.status === "error" ? "var(--danger)" : "var(--ink-3)" }}>
                      {ps.nodes_total} 节点未就绪 · 点击管理
                    </span>
                  ) : (
                    <span>{ps.nodes_online}/{ps.nodes_total} 可用节点 · {ps.proxy_count} 条线路</span>
                  )}
                </div>
              </div>
              <Icon name="chevronRight" size={14} />
            </button>
          ) : (
            <div className={`proxy-mini-strip ${psCardCls}`} style={{ marginBottom: 14, padding: "9px 14px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", fontSize: 12.5 }}>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
                  <span className="p-led" style={{ background: psLedColor }} />
                  {psFullLabel}
                </span>
                {!psOff && ps.avg_latency_ms > 0 && (
                  <span
                    className={`pill ${ps.avg_latency_ms < 1000 ? "ok" : "warn"} mono`}
                    style={{ height: 22 }}
                    title="与 Telegram 服务器的真实通信均延"
                  >
                    <i className="dot" />通信延时 {ps.avg_latency_ms}ms
                  </span>
                )}
                <span style={{ color: "var(--ink-3)" }}>|</span>
                {psOff ? (
                  <span className="mono" style={{ fontSize: 12, color: "var(--danger)" }}>已停止/异常</span>
                ) : ps.nodes_online === 0 ? (
                  <span className="mono" style={{ fontSize: 12, color: "var(--warn)" }}>暂无可用节点</span>
                ) : (
                  <>
                    <span className="mono" style={{ color: "var(--ink-2)" }}>
                      可用节点 <strong>{ps.nodes_online}</strong>/{ps.nodes_total}
                    </span>
                    <span className="mono" style={{ color: "var(--ink-2)" }}>
                      线路 <strong>{ps.proxy_count}</strong>（手动{ps.manual_count}·订阅{ps.sub_count}）
                    </span>
                  </>
                )}
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
                {!psOff && (
                  <button className="btn btn-sm" disabled={proxyBusy !== null} onClick={() => void handleProxyAction("test")}>
                    <Icon name="zap" size={13} />{proxyBusy === "test" ? "测速中..." : "测速"}
                  </button>
                )}
                <button className="btn btn-sm btn-ghost" onClick={() => jumpTo("proxies")}>管理 <Icon name="chevronRight" size={13} /></button>
              </div>
            </div>
          )
        )}

        {/* 7 Task Types: Horizontal Swipe Rail on Mobile (v2 style), 4-Col Grid on PC */}
        {isMobile ? (
          <div>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
              <strong style={{ fontSize: 12.5, color: "var(--ink-2)" }}>左滑速建 7 类任务</strong>
              <button style={{ fontSize: 12, color: "var(--brand)", fontWeight: 500 }} onClick={() => openWizard()}>全部类型</button>
            </div>
            <div className="mb-rail">
              {TASK_KINDS.map((tk) => (
                <button key={tk.id} className="mb-rail-card" onClick={() => openWizard(tk.id)}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <div className={`kind-icon ${"ai" in tk && tk.ai ? "ai" : ""}`} style={{ width: 28, height: 28 }}>
                      <Icon name={tk.icon} size={14} />
                    </div>
                    <span style={{ fontSize: 11, color: "var(--ink-3)" }}>{tk.continuous ? "持续" : "批处理"}</span>
                  </div>
                  <div>
                    <strong>{tk.name}</strong>
                    <span className="rail-sub">{tk.short}</span>
                  </div>
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div style={{ marginBottom: 16 }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 9 }}>
              <strong style={{ fontSize: 13.5 }}>快速发起 7 类自动化任务</strong>
              <span style={{ fontSize: 11.5, color: "var(--ink-3)" }}>支持云端上传附件与 3 步向导</span>
            </div>
            <div className="task-kind-grid">
              {TASK_KINDS.map((tk) => (
                <button key={tk.id} className="kind-card" onClick={() => openWizard(tk.id)}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <div className={`kind-icon ${"ai" in tk && tk.ai ? "ai" : ""}`}><Icon name={tk.icon} /></div>
                    <span className="pill" style={{ height: 19, fontSize: 10 }}>{tk.continuous ? "持续服务" : "批处理"}</span>
                  </div>
                  <strong style={{ fontSize: 13 }}>{tk.name}</strong>
                  <span style={{ fontSize: 11.5, color: "var(--ink-2)" }}>{tk.desc}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Recent Tasks */}
        <div>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 9 }}>
            <strong style={{ fontSize: 13.5 }}>进行中的云端任务</strong>
            <button className="btn btn-sm btn-ghost" onClick={() => jumpTo("tasks")}>全部任务 <Icon name="chevronRight" size={13} /></button>
          </div>
          {renderTasksList(overview?.recent_tasks ?? tasks.slice(0, 4))}
        </div>
      </>
    );
  };

  const renderTasksList = (list: TaskItem[]) => {
    if (!list.length) return <div className="card" style={{ textAlign: "center", padding: 28, color: "var(--ink-3)" }}>暂无任务，点击「新建任务」开始</div>;
    const defaultMonitorTab = (kind: string) =>
      kind === "group_engagement"
        ? "opportunities"
        : kind === "bulk_invite" || kind === "account_nurture"
          ? "runtime"
          : kind === "bulk_join_groups"
            ? "groups"
            : "records";
    if (isMobile) {
      return (
        <div className="mb-card-list">
          {list.map((t) => (
            <div key={t.id} className="mb-item-card">
              <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                <div style={{ minWidth: 0, cursor: "pointer" }} onClick={() => openTaskEditor(t, "basic")}>
                  <div style={{ fontWeight: 600, fontSize: 14 }}>{t.name}</div>
                  <div style={{ fontSize: 11.5, color: "var(--ink-2)", marginTop: 2 }}>{kindMeta(t.kind).name} · {describeTaskMeta(t)}</div>
                  <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 1 }}>执行组：{t.group_name}</div>
                </div>
                {renderStatusPill(t.status)}
              </div>
              {renderTaskProgress(t)}
              <div style={{ display: "flex", gap: 6 }}>
                {t.status !== "completed" && (
                  <button className="btn" style={{ flex: 1, minHeight: 36, padding: "0 8px", whiteSpace: "nowrap" }} onClick={() => void toggleTask(t.id)}>
                    <Icon name={t.status === "running" ? "pause" : "play"} size={14} />
                    {t.status === "running" ? "暂停" : "启动"}
                  </button>
                )}
                <button className="btn" style={{ flex: 1, minHeight: 36, padding: "0 8px", whiteSpace: "nowrap" }} onClick={() => openTaskEditor(t, "basic")}>
                  编辑参数
                </button>
                <button className="btn" style={{ flex: 1, minHeight: 36, padding: "0 8px", whiteSpace: "nowrap" }} onClick={() => openTaskEditor(t, defaultMonitorTab(t.kind))}>
                  运行数据
                </button>
                <button
                  className="btn btn-danger"
                  style={{ minHeight: 36, padding: "0 11px", flexShrink: 0, whiteSpace: "nowrap" }}
                  onClick={() => handleDeleteTask(t)}
                  title="删除任务"
                >
                  删
                </button>
              </div>
            </div>
          ))}
        </div>
      );
    }
    const cols = { gridTemplateColumns: "minmax(240px, 1.9fr) 92px 116px minmax(150px, 1.05fr) 195px" };
    return (
      <div className="table-box">
        <div className="table-row head" style={cols}>
          <span>任务名称、类型与核心策略</span><span>状态</span><span>执行账号组</span><span>覆盖 / 进度</span><span style={{ textAlign: "right" }}>操作</span>
        </div>
        {list.map((t) => (
          <div key={t.id} className="table-row clickable" style={cols}>
            <div style={{ minWidth: 0, cursor: "pointer" }} onClick={() => openTaskEditor(t, "basic")}>
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <strong style={{ fontSize: 13, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{t.name}</strong>
                <span className="pill" style={{ height: 18, fontSize: 10, flexShrink: 0 }}>{kindMeta(t.kind).name}</span>
              </div>
              <div style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 2, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                {describeTaskMeta(t)}
              </div>
            </div>
            <div>{renderStatusPill(t.status)}</div>
            <div style={{ fontSize: 12.5, color: "var(--ink-2)" }}>{t.group_name}</div>
            <div>{renderTaskProgress(t)}</div>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 5 }}>
              {t.status !== "completed" && (
                <button className="btn btn-sm" onClick={() => void toggleTask(t.id)}>
                  <Icon name={t.status === "running" ? "pause" : "play"} size={13} />
                  {t.status === "running" ? "暂停" : "启动"}
                </button>
              )}
              <button className="btn btn-sm" onClick={() => openTaskEditor(t, "basic")}>编辑</button>
              <button className="btn btn-sm btn-ghost" onClick={() => openTaskEditor(t, defaultMonitorTab(t.kind))}>数据</button>
              <button className="btn btn-sm btn-danger" onClick={() => handleDeleteTask(t)}>删</button>
            </div>
          </div>
        ))}
      </div>
    );
  };

  const renderProxiesView = () => {
    const renderNodeLatencyPill = (sn: ProxySubNode, isTesting: boolean) => {
      if (isTesting) {
        return <span className="pill brand" style={{ height: 22 }}><i className="dot" />测速中...</span>;
      }
      if (!sn.ok) {
        return (
          <span className="pill danger" style={{ height: 22 }} title={sn.last_error || "Telegram 握手失败"}>
            <i className="dot" />异常
          </span>
        );
      }
      if (sn.latency_ms > 0) {
        const tone = sn.latency_ms < 1000 ? "ok" : "warn";
        const hs = sn.handshake_ms ?? 0;
        const tip = hs > 0 ? `Telegram 通信 ${sn.latency_ms}ms · 首次握手 ${hs}ms` : `Telegram 通信延时 ${sn.latency_ms}ms`;
        return (
          <span style={{ display: "inline-flex", alignItems: "center", gap: 5, flexWrap: "wrap", justifyContent: "flex-end" }}>
            <span className={`pill ${tone} mono`} style={{ height: 22 }} title={tip}>
              <i className="dot" />{sn.latency_ms}ms
            </span>
            {hs > 0 && (
              <span className="mono" style={{ fontSize: 10.5, color: "var(--ink-3)", whiteSpace: "nowrap" }} title={tip}>
                握手 {hs}ms
              </span>
            )}
          </span>
        );
      }
      return (
        <span className="pill ok" style={{ height: 22 }} title="尚未实测延时，点击右侧「测速」检测">
          <i className="dot" />可用 · 未测
        </span>
      );
    };

    const renderProgressBanner = (proxyId: string) => {
      const prog = proxyTestProgress[proxyId];
      if (!prog) return null;
      const total = Math.max(1, prog.total || 1);
      const pct = prog.finished && prog.stage !== "error" ? 100 : Math.min(100, Math.round((prog.done / total) * 100));
      const isRunning = !prog.finished;
      return (
        <div
          style={{
            marginBottom: 8,
            padding: "9px 11px",
            borderRadius: 9,
            background: "var(--surface-1)",
            border: `1px solid ${isRunning ? "var(--brand)" : prog.stage === "error" ? "var(--danger)" : "var(--ok)"}`,
            display: "grid",
            gap: 6,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 12 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 7, flexWrap: "wrap" }}>
              <span className={`pill ${isRunning ? "brand" : prog.stage === "error" ? "danger" : "ok"}`} style={{ height: 20 }}>
                <i className="dot" />
                {isRunning ? (prog.stage === "preparing" ? "准备通道" : "测速进行中") : prog.stage === "error" ? "测速异常" : "测速完成"}
              </span>
              <span className="mono" style={{ fontWeight: 600 }}>
                {prog.done} / {prog.total} 节点 ({pct}%)
              </span>
              <span className="mono" style={{ color: "var(--ok)" }}>可用 {prog.ok_count}</span>
              {prog.failed_count > 0 && <span className="mono" style={{ color: "var(--danger)" }}>失败 {prog.failed_count}</span>}
              {prog.avg_latency_ms > 0 && (
                <span className="mono" style={{ color: "var(--brand)", fontWeight: 600 }}>
                  均延 {prog.avg_latency_ms}ms
                </span>
              )}
            </div>
            {prog.finished && (
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                style={{ height: 22, padding: "0 6px", fontSize: 11 }}
                onClick={() =>
                  setProxyTestProgress((prev) => {
                    const next = { ...prev };
                    delete next[proxyId];
                    return next;
                  })
                }
              >
                收起进度
              </button>
            )}
          </div>
          <div className="progress-track" style={{ height: 6 }}>
            <div
              className={`progress-fill ${prog.finished && prog.stage === "done" ? "ok" : ""}`}
              style={{ width: `${Math.max(isRunning ? 4 : 0, pct)}%`, transition: "width 0.25s ease" }}
            />
          </div>
          {prog.current_node && (
            <div style={{ fontSize: 11.5, color: "var(--ink-2)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
              {isRunning ? `当前进度：${prog.current_node}` : prog.current_node}
            </div>
          )}
        </div>
      );
    };

    const activeProgressList = Object.values(proxyTestProgress).filter((p) => !p.finished);

    return (
      <>
        {ps && (
          <div className={`card ${psCardCls}`} style={{ marginBottom: 14, display: "flex", flexDirection: "column", gap: 11 }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 9 }}>
                <div className="kind-icon" style={{ background: psOff ? "var(--danger-tint)" : "var(--ok-tint)", color: psOff ? "var(--danger)" : "var(--ok)" }}>
                  <Icon name="proxy" />
                </div>
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 7, flexWrap: "wrap" }}>
                    <strong>代理与节点工作状态</strong>
                    <span className={`pill ${ps.status === "error" ? "danger" : ps.status === "stopped" ? "warn" : "ok"}`}>
                      <i className="dot" />{psFullLabel}
                    </span>
                    <span className="pill brand" style={{ fontSize: 11 }}>
                      云端加密独立路由
                    </span>
                  </div>
                  <div style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 2 }}>
                    平台统一托管高可用加密代理引擎，自动为每个账号分配独立出口线路并按需调度
                  </div>
                </div>
              </div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                <button className="btn btn-sm" disabled={proxyBusy !== null} onClick={() => void handleProxyAction("test")}>
                  <Icon name="zap" size={13} />{proxyBusy === "test" ? "全量测速中..." : "一键全测"}
                </button>
                <button className="btn btn-sm btn-primary" onClick={() => setModal("addProxy")}><Icon name="plus" size={13} />新增代理/订阅</button>
              </div>
            </div>

            {activeProgressList.length > 0 && proxyBusy === "test" && (
              <div style={{ display: "grid", gap: 6 }}>
                {activeProgressList.map((ap) => (
                  <div key={ap.proxy_id}>
                    <div style={{ fontSize: 11.5, fontWeight: 600, marginBottom: 4 }}>{ap.proxy_name || "订阅测速"}</div>
                    {renderProgressBanner(ap.proxy_id)}
                  </div>
                ))}
              </div>
            )}

            <div className="proxy-metrics-strip">
              <div className="proxy-metric-box">
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>代理与订阅配额</span>
                <div className="num" style={{ fontSize: 15, fontWeight: 700, marginTop: 2 }}>{ps.proxy_count} 项</div>
                <div style={{ fontSize: 11, color: "var(--ink-2)" }}>手动 {ps.manual_count} · 订阅 {ps.sub_count}/{ps.max_proxy_subs ?? 5}</div>
              </div>
              <div className="proxy-metric-box">
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>节点池与配额</span>
                <div className="mono" style={{ fontSize: 15, fontWeight: 700, marginTop: 2 }}>{ps.nodes_online}/{ps.nodes_total}</div>
                <div style={{ fontSize: 11, color: "var(--ink-2)" }}>上限 {ps.max_proxy_nodes ?? 200} 节点 · 均延 {psOff || !ps.avg_latency_ms ? "--" : `${ps.avg_latency_ms}ms`}</div>
              </div>
              <div className="proxy-metric-box">
                <span style={{ fontSize: 11, color: "var(--ink-3)" }}>活跃路由与绑定</span>
                <div style={{ fontSize: 12, fontWeight: 600, marginTop: 3 }}>
                  <span style={{ color: "var(--brand)" }}>活跃 {ps.tenant_active_routes ?? 0} 路由</span>
                  <span> · </span>
                  <span style={{ color: "var(--ok)" }}>{ps.nodes_healthy}可用</span>
                  {ps.nodes_offline > 0 && <> · <span style={{ color: "var(--danger)" }}>{ps.nodes_offline}离线</span></>}
                </div>
                <div style={{ fontSize: 11, color: "var(--ink-2)" }}>绑定 {ps.bound_accounts} 账号 · 按需激活</div>
              </div>
            </div>

            <div className="proxy-node-chips">
              {ps.items.map((n) => (
                <span key={n.id} className={`node-chip ${n.status_cls}`}>
                  <i className="n-dot" />
                  {n.is_system && (
                    <span className="pill brand" style={{ height: 16, padding: "0 5px", fontSize: 10, fontWeight: 600 }}>系统</span>
                  )}
                  <span>{n.short_name}</span>
                  <span className="mono">
                    {n.proxy_type === "订阅"
                      ? `${n.nodes_online}/${n.nodes_total}${n.latency_ms > 0 ? ` · ${n.latency_ms}ms` : ""}`
                      : n.latency_ms > 0 ? `${n.latency_ms}ms` : "--"}
                  </span>
                </span>
              ))}
            </div>
          </div>
        )}

        {/* Unified Block Card Grid for Proxies & Subscriptions + Tile Grid for Nodes */}
        <div
          style={{
            display: "grid",
            gap: 12,
            gridTemplateColumns: isMobile ? "minmax(0, 1fr)" : "repeat(auto-fill, minmax(340px, 1fr))",
            alignItems: "start",
            width: "100%",
            minWidth: 0,
          }}
        >
          {(ps?.items ?? []).map((p) => {
            const isSubTesting = Boolean(testingProxyIds[p.id]);
            const prog = proxyTestProgress[p.id];
            const isExpanded = expandedProxyId === p.id;
            const subNodes = p.sub_nodes ?? [];
            return (
              <div
                key={p.id}
                className="card"
                style={{
                  gridColumn: isExpanded ? "1 / -1" : undefined,
                  display: "grid",
                  gridTemplateColumns: "minmax(0, 1fr)",
                  gap: 10,
                  minWidth: 0,
                  maxWidth: "100%",
                  overflow: "hidden",
                  borderColor: isExpanded ? "var(--brand)" : undefined,
                }}
              >
                {/* Card Header */}
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8, minWidth: 0 }}>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", minWidth: 0 }}>
                      {p.is_system && (
                        <span
                          className="pill brand"
                          style={{ height: 19, padding: "0 7px", fontSize: 10.5, fontWeight: 600, flexShrink: 0 }}
                          title="平台内置系统线路，由超级管理员统一维护"
                        >
                          系统
                        </span>
                      )}
                      <strong style={{ fontSize: 14.5, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: "100%" }}>
                        {p.name}
                      </strong>
                      {!p.is_system && (
                        <span className="pill" style={{ height: 19, fontSize: 10.5, flexShrink: 0 }}>{p.proxy_type}</span>
                      )}
                    </div>
                    <div
                      className={p.is_system ? undefined : "mono"}
                      style={{
                        fontSize: 11.5,
                        color: "var(--ink-3)",
                        marginTop: 4,
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                        maxWidth: "100%",
                      }}
                      title={p.endpoint}
                    >
                      {p.endpoint}
                    </div>
                    {p.last_test_result && (
                      <div
                        style={{
                          fontSize: 11.5,
                          color: "var(--ink-2)",
                          marginTop: 2,
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                          maxWidth: "100%",
                        }}
                        title={p.last_test_result}
                      >
                        {p.last_test_result}
                      </div>
                    )}
                  </div>
                  <span
                    className={`pill ${p.status_cls === "ok" ? "ok" : p.status_cls === "warn" ? "warn" : p.status_cls === "err" ? "danger" : ""}`}
                    style={{ flexShrink: 0 }}
                  >
                    <i className="dot" />{p.status_label}
                  </span>
                </div>

                {/* Compact 3-Metric Strip */}
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(3, minmax(0, 1fr))",
                    gap: 8,
                    padding: "8px 10px",
                    borderRadius: 9,
                    background: "var(--surface-2)",
                    minWidth: 0,
                  }}
                >
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 10.5, color: "var(--ink-3)" }}>在线节点</div>
                    <div className="mono" style={{ fontSize: 13.5, fontWeight: 700, marginTop: 1, whiteSpace: "nowrap" }}>
                      {p.nodes_online} <span style={{ fontWeight: 400, color: "var(--ink-3)", fontSize: 11.5 }}>/ {p.nodes_total}</span>
                    </div>
                  </div>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 10.5, color: "var(--ink-3)" }}>通信延时</div>
                    <div
                      className="mono"
                      style={{
                        fontSize: 13.5,
                        fontWeight: 700,
                        marginTop: 1,
                        whiteSpace: "nowrap",
                        color: psOff || p.latency_ms <= 0 ? "var(--ink-3)" : p.latency_ms < 1000 ? "var(--ok)" : "var(--warn)",
                      }}
                    >
                      {psOff || p.latency_ms <= 0 ? "--" : `${p.latency_ms}ms`}
                    </div>
                    {!psOff && (p.handshake_ms ?? 0) > 0 && (
                      <div className="mono" style={{ fontSize: 10.5, color: "var(--ink-3)", whiteSpace: "nowrap" }}>
                        握手 {p.handshake_ms}ms
                      </div>
                    )}
                  </div>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 10.5, color: "var(--ink-3)" }}>已绑账号</div>
                    <div className="mono" style={{ fontSize: 13.5, fontWeight: 700, marginTop: 1, whiteSpace: "nowrap" }}>
                      {p.bound_accounts} <span style={{ fontWeight: 400, color: "var(--ink-3)", fontSize: 11.5 }}>个</span>
                    </div>
                  </div>
                </div>

                {renderProgressBanner(p.id)}

                {/* Card Footer Actions */}
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, flexWrap: "wrap", minWidth: 0 }}>
                  <div>
                    {subNodes.length > 0 && (
                      <button
                        className={`btn btn-sm ${isExpanded ? "btn-primary" : ""}`}
                        onClick={() => setExpandedProxyId((cur) => (cur === p.id ? null : p.id))}
                      >
                        {isExpanded ? `收起节点 (${subNodes.length})` : `查看节点 (${subNodes.length})`}
                      </button>
                    )}
                  </div>
                  <div style={{ display: "flex", gap: 5, alignItems: "center", flexWrap: "wrap" }}>
                    {p.is_system ? (
                      <span className="pill" style={{ height: 24, fontSize: 11, color: "var(--ink-3)" }} title="系统自带线路开箱即用，由超级管理员统一维护">
                        系统托管
                      </span>
                    ) : (
                      <>
                        <button
                          className="btn btn-sm btn-primary"
                          disabled={isSubTesting || proxyBusy === "test"}
                          title={p.proxy_type === "订阅" ? "对该订阅下所有节点执行真实 Telegram 测速" : "对该手动代理执行测速"}
                          onClick={() => void handleTestSingleProxy(p)}
                        >
                          <Icon name="zap" size={12} />
                          {isSubTesting && prog ? `${prog.done}/${prog.total}` : isSubTesting ? "测速中" : "测速"}
                        </button>
                        {p.proxy_type === "订阅" && (
                          <button
                            className="btn btn-sm"
                            disabled={proxyBusy === p.id || isSubTesting}
                            title="从机场订阅链接拉取最新节点列表"
                            onClick={() => void handleRefreshSingleProxy(p.id)}
                          >
                            {proxyBusy === p.id ? "刷新中" : "刷新"}
                          </button>
                        )}
                        <button className="btn btn-sm btn-danger" onClick={() => handleDeleteProxy(p)}>删</button>
                      </>
                    )}
                  </div>
                </div>

                {/* Expanded Node Tiles Grid */}
                {isExpanded && subNodes.length > 0 && (
                  <div
                    style={{
                      paddingTop: 10,
                      borderTop: "1px solid var(--border)",
                      display: "grid",
                      gridTemplateColumns: "minmax(0, 1fr)",
                      gap: 8,
                      minWidth: 0,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
                        {p.is_system
                          ? "系统加密专线节点 · 开箱即用，底层协议与地址已自动隐藏"
                          : "独立出口节点 · 点击单个节点卡片可单独测速"}
                      </div>
                      {!p.is_system && (
                        <button
                          className="btn btn-sm"
                          disabled={isSubTesting || proxyBusy === "test"}
                          onClick={() => void handleTestSingleProxy(p)}
                        >
                          <Icon name="zap" size={12} />
                          {isSubTesting && prog ? `测速进度 ${prog.done}/${prog.total}` : "测速全部节点"}
                        </button>
                      )}
                    </div>

                    <div
                      style={{
                        maxHeight: isMobile ? 360 : 420,
                        overflowY: "auto",
                        WebkitOverflowScrolling: "touch",
                        paddingRight: 2,
                      }}
                    >
                      <div
                        style={{
                          display: "grid",
                          gap: 8,
                          gridTemplateColumns: isMobile ? "minmax(0, 1fr)" : "repeat(auto-fill, minmax(220px, 1fr))",
                          alignContent: "start",
                          gridAutoRows: "max-content",
                          minWidth: 0,
                        }}
                      >
                      {subNodes.map((sn, idx) => {
                        const nodeTestKey = `${p.id}::${sn.node_key}`;
                        const isThisNodeTesting = testingNodeKey === nodeTestKey;
                        const isSysNode = Boolean(p.is_system || sn.is_system);
                        return (
                          <div
                            key={sn.node_key || idx}
                            title={sn.route_id ? `${sn.name} (${sn.route_id})` : sn.name}
                            style={{
                              padding: "9px 11px",
                              borderRadius: 9,
                              background: "var(--surface-2)",
                              border: `1px solid ${sn.is_active ? "rgba(16,185,129,0.38)" : !sn.ok ? "rgba(239,68,68,0.2)" : "var(--border)"}`,
                              display: "flex",
                              flexDirection: "column",
                              gap: 5,
                              minWidth: 0,
                            }}
                          >
                            {/* Tile Row 1: Node name + Latency badge */}
                            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, minWidth: 0 }}>
                              <div
                                style={{
                                  display: "flex",
                                  alignItems: "center",
                                  gap: 5,
                                  minWidth: 0,
                                  flex: 1,
                                  fontSize: 12.5,
                                  fontWeight: 600,
                                }}
                              >
                                <span style={{ color: sn.ok ? "var(--ok)" : "var(--danger)", fontSize: 10, flexShrink: 0 }}>●</span>
                                <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                  {sn.name}
                                </span>
                              </div>
                              <div style={{ flexShrink: 0 }}>{renderNodeLatencyPill(sn, isThisNodeTesting)}</div>
                            </div>

                            {/* Tile Row 2: Custom shows protocol + server:port; System hides protocol & server */}
                            {!isSysNode && (
                              <div
                                className="mono"
                                style={{
                                  fontSize: 11,
                                  color: "var(--ink-3)",
                                  overflow: "hidden",
                                  textOverflow: "ellipsis",
                                  whiteSpace: "nowrap",
                                  minWidth: 0,
                                }}
                                title={`${sn.protocol} · ${sn.server}:${sn.port}`}
                              >
                                {sn.protocol} · {sn.server}:{sn.port}
                              </div>
                            )}

                            {/* Tile Row 3: Bound count + status / single-node test */}
                            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, fontSize: 11, minWidth: 0 }}>
                              <span style={{ color: "var(--ink-3)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", minWidth: 0 }}>
                                <span className="mono">绑定 {sn.bound_accounts} 号</span>
                                {sn.is_active ? (
                                  <span style={{ color: "var(--ok)", marginLeft: 6 }}>· 运行中</span>
                                ) : !sn.ok && sn.last_error ? (
                                  <span style={{ color: "var(--danger)", marginLeft: 6 }} title={sn.last_error}>
                                    · {isSysNode ? "暂不可用" : sn.last_error}
                                  </span>
                                ) : isSysNode ? (
                                  <span style={{ marginLeft: 6 }}>· 系统加密节点</span>
                                ) : null}
                              </span>
                              {!isSysNode && (
                                <button
                                  className="btn btn-sm"
                                  style={{ height: 22, padding: "0 7px", fontSize: 11, flexShrink: 0 }}
                                  disabled={isThisNodeTesting || isSubTesting}
                                  onClick={() => void handleTestSingleSubNode(p.id, sn)}
                                >
                                  {isThisNodeTesting ? "测中" : "测速"}
                                </button>
                              )}
                            </div>
                          </div>
                        );
                      })}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </>
    );
  };

  const renderAccountsView = () => {
    const renderAccBadge = (a: AccountItem) => {
      if (a.live_connected) {
        return <span className="pill ok" style={{ whiteSpace: "nowrap" }} title="实时在线"><i className="dot" />在线</span>;
      }
      if (!a.has_encrypted_session) {
        return <span className="pill warn" style={{ whiteSpace: "nowrap" }} title="无有效会话文件"><i className="dot" />无会话</span>;
      }
      if (a.risk_code || a.status === "restricted") {
        const code = (a.risk_code || "").toUpperCase();
        const reason = a.risk_reason || "";
        const low = `${code} ${reason}`.toLowerCase();
        let label = "未知异常";
        let tone: "danger" | "warn" = "danger";

        if (code === "BANNED" || low.includes("封禁") || low.includes("deactivated") || low.includes("phone_number_banned")) {
          label = "账号封禁";
          tone = "danger";
        } else if (code === "FROZEN" || low.includes("冻结") || low.includes("frozen")) {
          label = "账号冻结";
          tone = "danger";
        } else if (
          code === "UNAUTHORIZED" ||
          code === "INVALID" ||
          low.includes("授权") ||
          low.includes("失效") ||
          low.includes("踢出") ||
          low.includes("authkey") ||
          low.includes("revoked")
        ) {
          label = "授权失效";
          tone = "danger";
        } else if (code === "FLOOD_WAIT" || code === "PEER_FLOOD" || low.includes("冷却") || low.includes("频控") || low.includes("flood")) {
          label = "频控冷却";
          tone = "warn";
        } else if (code === "PROXY_ERROR" || low.includes("代理") || low.includes("节点") || low.includes("proxy") || low.includes("socks") || low.includes("网关")) {
          label = "代理异常";
          tone = "warn";
        } else if (code === "TIMEOUT" || low.includes("超时") || low.includes("timeout")) {
          label = "连接超时";
          tone = "warn";
        } else if (
          code === "NETWORK_ERROR" ||
          low.includes("网络") ||
          low.includes("connection") ||
          low.includes("reset") ||
          low.includes("断开") ||
          low.includes("eof") ||
          low.includes("ssl") ||
          low.includes("dns")
        ) {
          label = "网络异常";
          tone = "warn";
        } else if (code === "RESTRICTED" || low.includes("禁言") || low.includes("受限")) {
          label = "权限受限";
          tone = "warn";
        } else if (code === "CONNECT_FAILED" || code === "VERIFY_FAIL") {
          label = reason && reason !== "未知异常" ? "连接异常" : "网络异常";
          tone = "warn";
        }

        const tip = reason && reason !== label ? `${label}：${reason}` : `${label}${code ? ` (${code})` : ""}`;
        return (
          <span className={`pill ${tone}`} style={{ whiteSpace: "nowrap" }} title={tip}>
            <i className="dot" />{label}
          </span>
        );
      }
      return <span className="pill" style={{ whiteSpace: "nowrap" }} title="已加密入库，点击上线"><i className="dot" />离线</span>;
    };
    const renderProxyPicker = (a: AccountItem) => {
      const currentVal = a.proxy_id ? (a.proxy_node_key ? `${a.proxy_id}::${a.proxy_node_key}` : a.proxy_id) : "";
      const pd = a.proxy_detail;
      const hasAnyProxy = Boolean(ps && ps.nodes_total > 0);
      return (
        <div style={{ display: "grid", gap: 4, minWidth: 0 }}>
          <select
            className="select select-sm"
            value={currentVal}
            onChange={(e) => void handleRebindAccountProxy(a.id, e.target.value)}
            title={a.proxy_label}
          >
            <option value="">{hasAnyProxy ? "未绑定（需绑定代理后方可上线）" : "直连 / 无代理"}</option>
            {(ps?.items ?? []).map((p) => {
              const sysTag = p.is_system ? "[系统] " : "";
              return p.proxy_type === "订阅" && (p.sub_nodes?.length ?? 0) > 0 ? (
                <optgroup key={p.id} label={`${sysTag}${p.name}（${p.sub_nodes?.length} 节点）`}>
                  <option value={p.id}>{sysTag}{p.short_name} · 自动选健康节点</option>
                  {(p.sub_nodes ?? []).map((sn, idx) => (
                    <option key={sn.node_key || idx} value={`${p.id}::${sn.node_key}`}>
                      {sysTag}{p.short_name} / {sn.name}{p.is_system ? "" : ` · ${sn.server}:${sn.port}`}
                    </option>
                  ))}
                </optgroup>
              ) : (
                <option key={p.id} value={p.id}>
                  {sysTag}{p.name}{p.is_system ? "" : ` · ${p.proxy_type} ${p.endpoint}`}
                </option>
              );
            })}
          </select>
          {pd ? (
            <div className="mono" style={{ fontSize: 11, color: "var(--ink-3)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }} title={a.proxy_label}>
              <span style={{ color: pd.ok ? "var(--ok)" : "var(--danger)", marginRight: 4 }}>●</span>
              {pd.is_system && <span style={{ color: "var(--brand)", fontWeight: 600, marginRight: 4 }}>系统</span>}
              {!pd.is_system && pd.protocol && <span>{pd.protocol}</span>}
              {pd.remote_endpoint && <span>{!pd.is_system && pd.protocol ? " · " : ""}{pd.remote_endpoint}</span>}
              {pd.is_subscription && (
                <span style={{ color: pd.is_active ? "var(--ok)" : "var(--brand)" }}>
                  {pd.is_active ? " · 线路运行中" : pd.latency_ms > 0 ? ` · ${pd.latency_ms}ms` : " · 按需调度"}
                </span>
              )}
            </div>
          ) : (
            <div style={{ fontSize: 11, color: hasAnyProxy ? "var(--warn)" : "var(--ink-3)" }}>
              {hasAnyProxy ? "⚠ 未绑定代理（需先绑定方可上线/执行任务）" : "未绑定代理节点"}
            </div>
          )}
        </div>
      );
    };
    const activeGroupObj = accountGroupList.find((g) => g.name === accGroupFilter) || null;
    const openAddAccInCurrentGroup = () => {
      setAccGroup(accGroupFilter !== "all" ? accGroupFilter : accountGroupList[0]?.name || "默认分组");
      setAccTab("phone");
      setLoginStep("phone");
      setModal("addAccount");
    };

    const renderBatchDropdown = () => (
      <div className="batch-menu-wrap">
        <button
          className={`btn btn-sm ${selectedAccIds.length ? "btn-primary" : ""}`}
          disabled={batchBusy}
          onClick={() => setBatchMenuOpen((v) => !v)}
        >
          {batchBusy
            ? batchProgress
              ? `${batchProgress.label} ${batchProgress.done}/${batchProgress.total} (并发${batchProgress.concurrency})`
              : "批量执行中..."
            : selectedAccIds.length
              ? `批量操作 (${selectedAccIds.length}) ▾`
              : "批量操作 ▾"}
        </button>
        {batchMenuOpen && (
          <div className="batch-menu-pop">
            <button className="batch-menu-item danger" onClick={() => void runBatchAction("delete")}><span>批量删除</span></button>
            <button className="batch-menu-item" onClick={() => void runBatchAction("moveGroup")}><span>批量移动分组</span></button>
            <div className="batch-menu-sep" />
            <button className="batch-menu-item" onClick={() => void runBatchAction("assignManualProxy")}><span>智能分配手工代理</span></button>
            <button className="batch-menu-item" onClick={() => void runBatchAction("assignSubProxy")}><span>智能分配机场订阅代理</span></button>
            <div className="batch-menu-sep" />
            <button className="batch-menu-item" onClick={() => void runBatchAction("online")}><span>批量上线</span></button>
            <button className="batch-menu-item" onClick={() => void runBatchAction("offline")}><span>批量下线</span></button>
            <button className="batch-menu-item" onClick={() => void runBatchAction("validate")}><span>批量验证</span></button>
            <button className="batch-menu-item" onClick={() => void runBatchAction("syncGroups")}><span>批量同步群资产</span></button>
            <div className="batch-menu-sep" />
            <button className="batch-menu-item" onClick={() => void runBatchAction("set2fa")}><span>批量设置二级密码</span></button>
            <button className="batch-menu-item" onClick={() => void runBatchAction("harden")}><span>批量加固 Session</span></button>
            <button className="batch-menu-item" onClick={() => void runBatchAction("profile")}><span>批量设置资料</span></button>
          </div>
        )}
      </div>
    );

    const renderAccountsListBody = () => (
      <div>
        {/* Toolbar inside right panel (PC) or below mobile group bar */}
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10, gap: 8, flexWrap: "wrap" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            {!isMobile && (
              <>
                <strong style={{ fontSize: 15 }}>{accGroupFilter === "all" ? "全部账号" : accGroupFilter}</strong>
                <span className="pill mono">{accountsTotal} 号</span>
                {activeGroupObj && (
                  <>
                    <span className={`pill ${resolveRiskMeta(activeGroupObj.risk_policy).tone}`}>{resolveRiskMeta(activeGroupObj.risk_policy).label}</span>
                    <button className="btn btn-sm btn-ghost" onClick={() => openGroupEditorModal(activeGroupObj)}>
                      <Icon name="edit" size={13} />编辑分组
                    </button>
                  </>
                )}
              </>
            )}
          </div>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center", flex: isMobile ? 1 : undefined }}>
            <select
              className="select select-sm"
              style={{ width: isMobile ? 96 : 108 }}
              value={accStatusFilter}
              onChange={(e) => setAccStatusFilter(e.target.value)}
            >
              <option value="all">全部状态</option>
              <option value="online">实时在线</option>
              <option value="offline">离线</option>
              <option value="risk">风控异常</option>
            </select>
            <input
              className="input input-sm"
              style={{ width: isMobile ? undefined : 165, flex: isMobile ? 1 : undefined, minWidth: 110 }}
              value={accSearch}
              onChange={(e) => setAccSearch(e.target.value)}
              placeholder="搜索手机号 / 备注..."
            />
            {renderBatchDropdown()}
            <button className="btn btn-primary btn-sm" onClick={openAddAccInCurrentGroup}>
              <Icon name="plus" size={14} />新增账号
            </button>
          </div>
        </div>

        {/* Contextual Selection Bar (appears cleanly when >=1 account checked) */}
        {selectedAccIds.length > 0 ? (
          <div className="sel-bar">
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5, flexWrap: "wrap" }}>
              <strong>已选 {selectedAccIds.length} 个账号</strong>
              {batchProgress ? (
                <span className="pill brand mono" style={{ height: 20, fontSize: 11 }}>
                  {batchProgress.label} {batchProgress.done}/{batchProgress.total} · 并发 {batchProgress.concurrency}
                </span>
              ) : (
                !isMobile && <span style={{ fontSize: 11.5, color: "var(--ink-2)" }}>（可直接拖动任意选中行到左侧分组卡片一键移组）</span>
              )}
            </div>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button className="btn btn-sm btn-primary" disabled={batchBusy} onClick={() => void runBatchAction("online")}>批量上线</button>
              <button className="btn btn-sm" onClick={() => void runBatchAction("moveGroup")}>移至分组</button>
              <button className="btn btn-sm" disabled={batchBusy} onClick={() => void runBatchAction("assignSubProxy")}>智能分订阅代理</button>
              <button className="btn btn-sm" disabled={batchBusy} onClick={() => void runBatchAction("syncGroups")}>同步群资产</button>
              <button className="btn btn-sm" disabled={batchBusy} onClick={() => void runBatchAction("validate")}>验证</button>
              <button className="btn btn-sm btn-ghost" onClick={() => setSelectedAccIds([])}>清空</button>
            </div>
          </div>
        ) : (
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 8, fontSize: 11.5, color: "var(--ink-3)" }}>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer", color: "var(--ink-2)" }}>
              <input className="chk" type="checkbox" checked={allVisibleSelected} onChange={toggleSelectAllVisible} />
              全选当前页 ({accounts.length})
            </label>
            {accountsTotal > accounts.length && <span>按已加群数排序显示前 {accounts.length} / {accountsTotal} 号</span>}
          </div>
        )}

        {accounts.length === 0 ? (
          <div className="card" style={{ textAlign: "center", padding: 34, color: "var(--ink-3)", display: "grid", justifyItems: "center", gap: 10 }}>
            <div style={{ fontSize: 15, color: "var(--ink-1)", fontWeight: 650 }}>先添加一个 Telegram 小号，开始使用</div>
            <div style={{ maxWidth: 560, fontSize: 12.5, lineHeight: 1.6 }}>
              目前还没有可执行任务的小号。添加账号后，可从系统托管线路中自动选路；AI 默认使用平台系统配置，无需先导入代理或填写 AI Key。
            </div>
            <button
              className="btn btn-primary"
              onClick={() => { setAccTab("phone"); setLoginStep("phone"); setModal("addAccount"); }}
            >
              + 添加 Telegram 小号
            </button>
            <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
              支持手机号验证码登录，也可使用已有 Telegram Session 文件
            </div>
          </div>
        ) : isMobile ? (
          <div className="mb-card-list">
            {accounts.map((a) => (
              <div key={a.id} className="mb-item-card" style={selectedAccIds.includes(a.id) ? { borderColor: "var(--brand)" } : undefined}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                  <div style={{ display: "flex", alignItems: "flex-start", gap: 8, minWidth: 0 }}>
                    <input className="chk" style={{ marginTop: 3 }} type="checkbox" checked={selectedAccIds.includes(a.id)} onChange={() => toggleSelectAccount(a.id)} />
                    <div style={{ minWidth: 0 }}>
                      <strong>{a.display_name}</strong>
                      <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{a.phone} · {a.handle}</div>
                    </div>
                  </div>
                  {renderAccBadge(a)}
                </div>
                <div style={{ display: "grid", gap: 6, fontSize: 12, color: "var(--ink-2)", background: "var(--surface-2)", padding: "8px 10px", borderRadius: 8 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                    <span>{a.group_name} · <span className="mono" style={{ color: "var(--ink-3)" }}>{apiNameLabel(a)}</span></span>
                    <span className="mono">已加 {a.joined_group_count} 群</span>
                  </div>
                  {renderProxyPicker(a)}
                </div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                  <button
                    type="button"
                    className={`bell-btn ${(a.message_notifications_enabled ?? true) ? "on" : "off"}`}
                    title={(a.message_notifications_enabled ?? true) ? "收消息已开启（点击静音）" : "收消息已关闭（点击开启）"}
                    onClick={() => void handleToggleAccountNotifications(a)}
                  >
                    <Icon name={(a.message_notifications_enabled ?? true) ? "bell" : "bellOff"} size={15} />
                  </button>
                  {a.has_encrypted_session && (
                    <button className="btn btn-sm btn-primary" style={{ flex: 1 }} disabled={Boolean(accBusyMap[a.id])} onClick={() => void handleToggleAccount(a.id)}>
                      {accBusyMap[a.id] ? `${accBusyMap[a.id]}...` : a.live_connected ? "下线" : "连接上线"}
                    </button>
                  )}
                  <button className="btn btn-sm" onClick={(e) => openAccountContextMenu(e, a)}>
                    <Icon name="more" size={14} />更多操作
                  </button>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="table-box">
            <div className="table-row head" style={{ gridTemplateColumns: "44px minmax(150px, 1.05fr) 96px minmax(210px, 1.35fr) 48px 94px 148px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <input className="chk" type="checkbox" checked={allVisibleSelected} onChange={toggleSelectAllVisible} />
              </div>
              <span>账号与分组</span><span>API 接口</span><span>绑定代理（线路 / 节点）</span><span>群数</span><span>状态</span><span style={{ textAlign: "right" }}>控制</span>
            </div>
            {accounts.map((a) => (
              <div
                key={a.id}
                draggable
                onDragStart={(e) => {
                  e.dataTransfer.setData("text/plain", a.id);
                  e.dataTransfer.effectAllowed = "move";
                }}
                onContextMenu={(e) => openAccountContextMenu(e, a)}
                className="table-row"
                style={{
                  gridTemplateColumns: "44px minmax(150px, 1.05fr) 96px minmax(210px, 1.35fr) 48px 94px 148px",
                  background: selectedAccIds.includes(a.id) ? "var(--brand-tint)" : undefined,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
                  <span className="drag-grip" title="按住拖到左侧分组卡片移组"><Icon name="grip" size={14} /></span>
                  <input className="chk" type="checkbox" checked={selectedAccIds.includes(a.id)} onChange={() => toggleSelectAccount(a.id)} />
                </div>
                <div style={{ minWidth: 0 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 5 }}>
                    <strong style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{a.display_name}</strong>
                    {accGroupFilter === "all" && <span className="pill" style={{ height: 18, fontSize: 10 }}>{a.group_name}</span>}
                    {a.has_persona && <span className="pill ai" style={{ height: 18, fontSize: 10 }} title="已配置群组互动人设">人设</span>}
                  </div>
                  <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{a.phone} · {a.handle}</div>
                </div>
                <div style={{ minWidth: 0 }}>
                  <span className="pill" style={{ maxWidth: "100%", overflow: "hidden", textOverflow: "ellipsis" }} title={`API ID: ${a.api_id || 2040}`}>
                    {apiNameLabel(a)}
                  </span>
                </div>
                <div style={{ minWidth: 0 }}>{renderProxyPicker(a)}</div>
                <button
                  type="button"
                  className="mono"
                  style={{ textAlign: "left", color: "var(--brand)", fontWeight: 600 }}
                  title="点击查看该账号群资产"
                  onClick={() => void runSingleAccountAction(a, "joinedGroups")}
                >
                  {a.joined_group_count}
                </button>
                <div>{renderAccBadge(a)}</div>
                <div style={{ display: "flex", justifyContent: "flex-end", alignItems: "center", gap: 5 }}>
                  <button
                    type="button"
                    className={`bell-btn ${(a.message_notifications_enabled ?? true) ? "on" : "off"}`}
                    title={(a.message_notifications_enabled ?? true) ? "正在收消息（点击关闭）" : "已关闭收消息（点击开启）"}
                    onClick={() => void handleToggleAccountNotifications(a)}
                  >
                    <Icon name={(a.message_notifications_enabled ?? true) ? "bell" : "bellOff"} size={15} />
                  </button>
                  {a.has_encrypted_session && (
                    <button className={`btn btn-sm ${a.live_connected ? "" : "btn-primary"}`} disabled={Boolean(accBusyMap[a.id])} onClick={() => void handleToggleAccount(a.id)}>
                      {accBusyMap[a.id] ? accBusyMap[a.id] : a.live_connected ? "下线" : "上线"}
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-sm"
                    style={{ width: 30, padding: 0 }}
                    title="更多操作（或右键点击本行）"
                    onClick={(e) => openAccountContextMenu(e, a)}
                  >
                    <Icon name="more" size={14} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    );

            if (isMobile) {
      return (
            <>
              <div className="mb-grp-rail">
                <button className={`mb-grp-pill ${accGroupFilter === "all" ? "active" : ""}`} onClick={() => setAccGroupFilter("all")}>
                  <span>全部</span>
                  <span className="mono" style={{ opacity: 0.8 }}>{overview?.kpis.total_accounts ?? accountsTotal}</span>
                </button>
                {accountGroupList.map((g) => (
                  <button key={g.id} className={`mb-grp-pill ${accGroupFilter === g.name ? "active" : ""}`} onClick={() => setAccGroupFilter(g.name)}>
                    <span>{g.name}</span>
                    <span className="mono" style={{ opacity: 0.8 }}>{g.account_count}</span>
                  </button>
                ))}
                {unassignedAccCount > 0 && (
                  <button className={`mb-grp-pill ${accGroupFilter === "默认分组" ? "active" : ""}`} onClick={() => setAccGroupFilter("默认分组")}>
                    <span>默认分组</span>
                    <span className="mono" style={{ opacity: 0.8 }}>{unassignedAccCount}</span>
                  </button>
                )}
                <button className="mb-grp-pill" style={{ borderStyle: "dashed", color: "var(--brand)" }} onClick={() => openGroupEditorModal(null)}>
                  <Icon name="plus" size={13} />新建分组
                </button>
              </div>
              {activeGroupObj && (
                <div className="mb-grp-info">
                  <div style={{ minWidth: 0 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <strong style={{ fontSize: 13 }}>{activeGroupObj.name}</strong>
                      <span className={`pill ${resolveRiskMeta(activeGroupObj.risk_policy).tone}`} style={{ height: 19 }}>{resolveRiskMeta(activeGroupObj.risk_policy).label}</span>
                      {activeGroupObj.default_proxy_name && <span className="pill mono" style={{ height: 19 }}>代理:{activeGroupObj.default_proxy_name}</span>}
                    </div>
                    {activeGroupObj.description && <div style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 2 }}>{activeGroupObj.description}</div>}
                  </div>
                  <div style={{ display: "flex", gap: 5, flexShrink: 0 }}>
                    <button className="btn btn-sm" onClick={() => openGroupEditorModal(activeGroupObj)}><Icon name="edit" size={12} />编辑</button>
                    <button className="btn btn-sm btn-danger" onClick={() => void handleDeleteAccountGroup(activeGroupObj)}><Icon name="trash" size={12} /></button>
                  </div>
                </div>
              )}
              {renderAccountsListBody()}
            </>
            );
    }

            return (
            <div className="acc-workspace">
              {/* PC Left Account Group Sidebar (Master Panel with Inline Edit/Delete & Drag-and-Drop) */}
              <aside className="grp-panel">
                <div className="grp-panel-head">
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <Icon name="folder" size={15} />
                    <strong style={{ fontSize: 13 }}>账号分组</strong>
                    <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>({accountGroupList.length})</span>
                  </div>
                  <button className="btn btn-sm btn-primary" style={{ height: 25, padding: "0 8px", fontSize: 11.5 }} onClick={() => openGroupEditorModal(null)}>
                    <Icon name="plus" size={12} />新建
                  </button>
                </div>
                <div className="grp-panel-list">
                  <div
                    role="button"
                    tabIndex={0}
                    className={`grp-card ${accGroupFilter === "all" ? "active" : ""}`}
                    onClick={() => setAccGroupFilter("all")}
                    onKeyDown={(e) => { if (e.key === "Enter") setAccGroupFilter("all"); }}
                  >
                    <div className="grp-card-top">
                      <strong style={{ fontSize: 13 }}>全部账号</strong>
                      <span className="pill brand mono" style={{ height: 20 }}>{overview?.kpis.total_accounts ?? accountsTotal}</span>
                    </div>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11.5, color: "var(--ink-3)" }}>
                      <span>全工作空间账号</span>
                      <span className="mono" style={{ color: (overview?.kpis.online_accounts ?? 0) > 0 ? "var(--ok)" : "var(--ink-3)" }}>
                        {overview?.kpis.online_accounts ?? 0} 实时在线
                      </span>
                    </div>
                  </div>

                  {accountGroupList.map((g) => {
                    const rm = resolveRiskMeta(g.risk_policy);
                    const isDrop = dragOverGroupKey === g.id;
                    return (
                      <div
                        key={g.id}
                        role="button"
                        tabIndex={0}
                        className={`grp-card ${accGroupFilter === g.name ? "active" : ""} ${isDrop ? "drag-over" : ""}`}
                        onClick={() => setAccGroupFilter(g.name)}
                        onKeyDown={(e) => { if (e.key === "Enter") setAccGroupFilter(g.name); }}
                        onDragOver={(e) => { e.preventDefault(); setDragOverGroupKey(g.id); }}
                        onDragLeave={() => setDragOverGroupKey((cur) => (cur === g.id ? null : cur))}
                        onDrop={(e) => {
                          e.preventDefault();
                          const accId = e.dataTransfer.getData("text/plain");
                          void handleDropAccountsToGroup(g.id, g.name, accId);
                        }}
                      >
                        <div className="grp-card-top">
                          <strong style={{ fontSize: 13, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{g.name}</strong>
                          <div style={{ display: "flex", alignItems: "center", gap: 4, flexShrink: 0 }}>
                            <span className="grp-actions">
                              <button
                                type="button"
                                className="icon-btn"
                                title="编辑分组"
                                onClick={(e) => { e.stopPropagation(); openGroupEditorModal(g); }}
                              >
                                <Icon name="edit" size={13} />
                              </button>
                              <button
                                type="button"
                                className="icon-btn danger"
                                title="删除分组"
                                onClick={(e) => { e.stopPropagation(); void handleDeleteAccountGroup(g); }}
                              >
                                <Icon name="trash" size={13} />
                              </button>
                            </span>
                            <span className="pill mono" style={{ height: 20 }}>{g.account_count}</span>
                          </div>
                        </div>
                        <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
                          <span className={`pill ${rm.tone}`} style={{ height: 18, fontSize: 10 }}>{rm.label}</span>
                          {g.default_proxy_name && (
                            <span className="pill mono" style={{ height: 18, fontSize: 10 }} title={`默认代理：${g.default_proxy_name}`}>
                              {g.default_proxy_name}
                            </span>
                          )}
                          {(g.online_count ?? 0) > 0 && (
                            <span className="pill ok mono" style={{ height: 18, fontSize: 10, marginLeft: "auto" }}>
                              {g.online_count} 在线
                            </span>
                          )}
                        </div>
                        {g.description && (
                          <div style={{ fontSize: 11, color: "var(--ink-3)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                            {g.description}
                          </div>
                        )}
                        {isDrop && (
                          <div style={{ fontSize: 11, color: "var(--brand)", fontWeight: 600 }}>松手移入「{g.name}」</div>
                        )}
                      </div>
                    );
                  })}

                  {unassignedAccCount > 0 && (
                    <div
                      role="button"
                      tabIndex={0}
                      className={`grp-card ${accGroupFilter === "默认分组" ? "active" : ""} ${dragOverGroupKey === "__default__" ? "drag-over" : ""}`}
                      onClick={() => setAccGroupFilter("默认分组")}
                      onDragOver={(e) => { e.preventDefault(); setDragOverGroupKey("__default__"); }}
                      onDragLeave={() => setDragOverGroupKey((cur) => (cur === "__default__" ? null : cur))}
                      onDrop={(e) => {
                        e.preventDefault();
                        const accId = e.dataTransfer.getData("text/plain");
                        void handleDropAccountsToGroup(null, "默认分组", accId);
                      }}
                    >
                      <div className="grp-card-top">
                        <strong style={{ fontSize: 13 }}>默认分组</strong>
                        <span className="pill mono" style={{ height: 20 }}>{unassignedAccCount}</span>
                      </div>
                      <div style={{ fontSize: 11, color: "var(--ink-3)" }}>未指定独立分组的账号</div>
                    </div>
                  )}
                </div>
              </aside>

              {/* PC Right Accounts Panel */}
              <div style={{ minWidth: 0 }}>{renderAccountsListBody()}</div>
            </div>
            );
  };

  const renderInboxView = () => {
    if (inboxSub === "crm") {
      return (
        <CrmManagerView
          isMobile={isMobile}
          accounts={accounts}
          notify={notify}
          askConfirm={askConfirm}
          onCountsChange={(cust, cont) => {
            setCrmCustomersTotal(cust);
            setCrmContactsTotal(cont);
            setCrmTotal(cust + cont);
          }}
          onJumpToChat={(convId) => {
            setInboxSub("chats");
            if (convId) {
              setSelectedConvId(convId);
              if (isMobile) setMbOpenChatId(convId);
            }
            void loadAll();
          }}
        />
      );
    }

    const verifyConvsCount = conversations.filter((c) => (c.meta as any)?.conv_kind === "group_verification").length;
    const pendingVerifyCount = conversations.filter(
      (c) => (c.meta as any)?.conv_kind === "group_verification" && (c.meta as any)?.verification_status !== "verified",
    ).length;
    const visibleConversations = conversations.filter((c) => {
      const isVer = (c.meta as any)?.conv_kind === "group_verification";
      if (inboxFilter === "verification") return isVer;
      if (inboxFilter === "dm") return !isVer;
      return true;
    });

    if (isMobile) {
      return (
            <div>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8, gap: 6, flexWrap: "wrap" }}>
                <div style={{ display: "flex", gap: 4 }}>
                  <button className={`btn btn-sm ${inboxFilter === "all" ? "btn-primary" : ""}`} onClick={() => setInboxFilter("all")}>全部 ({conversations.length})</button>
                  <button className={`btn btn-sm ${inboxFilter === "verification" ? "btn-primary" : ""}`} onClick={() => setInboxFilter("verification")}>
                    入群验证 {pendingVerifyCount > 0 ? `(${pendingVerifyCount}待)` : `(${verifyConvsCount})`}
                  </button>
                  <button className={`btn btn-sm ${inboxFilter === "dm" ? "btn-primary" : ""}`} onClick={() => setInboxFilter("dm")}>私聊</button>
                </div>
                <button className="btn btn-sm btn-primary" onClick={() => setModal("newDm")}><Icon name="plus" size={13} />新私聊</button>
              </div>
              {visibleConversations.length === 0 && (
                <div className="card" style={{ textAlign: "center", padding: 28, color: "var(--ink-3)" }}>
                  {inboxFilter === "verification" ? "暂无待处理的入群验证会话" : "暂无私聊，登录真实 Telegram 账号后会自动同步历史私聊与实时来信"}
                </div>
              )}
              {visibleConversations.map((c) => {
                const last = c.messages[c.messages.length - 1];
                const isVer = (c.meta as any)?.conv_kind === "group_verification";
                const isVerified = (c.meta as any)?.verification_status === "verified";
                return (
                  <button
                    key={c.id}
                    className="conv-item"
                    onClick={() => {
                      setSelectedConvId(c.id);
                      setMbOpenChatId(c.id);
                      setChatReplyChannel("auto");
                      void apiRequest(`/api/saas/conversations/${c.id}/read`, { method: "POST" }).then(() => loadAll());
                    }}
                  >
                    <div className={`avatar ${isVer ? "brand" : c.unread_count ? "brand" : ""}`} style={isVer && !isVerified ? { background: "#7c3aed", color: "#fff" } : undefined}>{c.initials}</div>
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                        <strong style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.peer_name}</strong>
                        <span style={{ fontSize: 11, color: "var(--ink-3)", flexShrink: 0 }}>{formatShortTime(c.updated_at)}</span>
                      </div>
                      <div style={{ fontSize: 12.5, color: "var(--ink-2)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", margin: "3px 0 5px" }}>
                        {last?.content || "暂无消息"}
                      </div>
                      <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                        <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>{c.account_handle}</span>
                        {isVer ? (
                          <span className={`pill ${isVerified ? "ok" : "ai"}`} style={{ height: 19 }}>{isVerified ? "已通过" : "待验证"}</span>
                        ) : (
                          <span className={`pill ${c.mode === "ai" ? "ai" : "brand"}`} style={{ height: 19 }}>{c.mode === "ai" ? "AI 托管" : "人工接管"}</span>
                        )}
                        {c.unread_count > 0 && <span className="pill danger" style={{ marginLeft: "auto", height: 19 }}>{c.unread_count} 未读</span>}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
            );
    }

            return (
            <div className="inbox-pc">
              <div className="inbox-col">
                <div style={{ padding: "10px 12px", borderBottom: "1px solid var(--border)", display: "grid", gap: 7 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                    <strong style={{ fontSize: 13 }}>实时会话 ({conversations.length})</strong>
                    <button className="btn btn-sm btn-primary" onClick={() => setModal("newDm")}><Icon name="plus" size={12} />新私聊</button>
                  </div>
                  <div style={{ display: "flex", gap: 4 }}>
                    <button className={`btn btn-sm ${inboxFilter === "all" ? "btn-primary" : ""}`} style={{ height: 24, fontSize: 11, flex: 1 }} onClick={() => setInboxFilter("all")}>全部</button>
                    <button className={`btn btn-sm ${inboxFilter === "verification" ? "btn-primary" : ""}`} style={{ height: 24, fontSize: 11, flex: 1 }} onClick={() => setInboxFilter("verification")}>
                      验证 {pendingVerifyCount > 0 ? `(${pendingVerifyCount})` : ""}
                    </button>
                    <button className={`btn btn-sm ${inboxFilter === "dm" ? "btn-primary" : ""}`} style={{ height: 24, fontSize: 11, flex: 1 }} onClick={() => setInboxFilter("dm")}>私聊</button>
                  </div>
                </div>
                <div style={{ flex: 1, overflowY: "auto" }}>
                  {visibleConversations.map((c) => {
                    const last = c.messages[c.messages.length - 1];
                    const isVer = (c.meta as any)?.conv_kind === "group_verification";
                    const isVerified = (c.meta as any)?.verification_status === "verified";
                    return (
                      <button
                        key={c.id}
                        className={`conv-item ${activeConv?.id === c.id ? "active" : ""}`}
                        onClick={() => {
                          setSelectedConvId(c.id);
                          setChatReplyChannel("auto");
                          if (c.unread_count) void apiRequest(`/api/saas/conversations/${c.id}/read`, { method: "POST" }).then(() => loadAll());
                        }}
                      >
                        <div className={`avatar ${c.unread_count ? "brand" : ""}`} style={isVer && !isVerified ? { background: "#7c3aed", color: "#fff" } : undefined}>{c.initials}</div>
                        <div style={{ minWidth: 0, flex: 1 }}>
                          <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                            <strong style={{ fontSize: 13, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.peer_name}</strong>
                            <span style={{ fontSize: 11, color: "var(--ink-3)", flexShrink: 0 }}>{formatShortTime(c.updated_at)}</span>
                          </div>
                          <div style={{ fontSize: 11.5, color: "var(--ink-2)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", margin: "2px 0 4px" }}>{last?.content}</div>
                          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                            <span className="mono" style={{ fontSize: 10.5, color: "var(--ink-3)" }}>{c.account_handle}</span>
                            {c.unread_count > 0 ? (
                              <span className="pill danger" style={{ height: 18 }}>{c.unread_count}</span>
                            ) : isVer ? (
                              <span className={`pill ${isVerified ? "ok" : "ai"}`} style={{ height: 18 }}>{isVerified ? "已通过" : "待验证"}</span>
                            ) : (
                              <span className={`pill ${c.mode === "ai" ? "ai" : ""}`} style={{ height: 18 }}>{c.mode === "ai" ? "AI" : "人工"}</span>
                            )}
                          </div>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="inbox-col inbox-chat-col">
                {activeConv ? (
                  <>
                    <div style={{ padding: "10px 14px", background: "var(--surface-1)", borderBottom: "1px solid var(--border)", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                      <div style={{ minWidth: 0 }}>
                        <strong>{activeConv.peer_name}</strong> <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{activeConv.peer_handle}</span>
                        <div style={{ fontSize: 11, color: "var(--ink-3)" }}>执行号 {activeConv.account_handle} · 来源 {activeConv.source_group}</div>
                      </div>
                      {(activeConv.meta as any)?.conv_kind !== "group_verification" && (
                        <button
                          className={`btn btn-sm ${activeConv.mode === "human" ? "btn-primary" : ""}`}
                          onClick={() => void apiRequest(`/api/saas/conversations/${activeConv.id}/mode`, { method: "POST", body: JSON.stringify({ mode: activeConv.mode === "ai" ? "human" : "ai" }) }).then(() => loadAll())}
                        >
                          {activeConv.mode === "ai" ? "AI 托管中 · 点此接管" : "人工接管中 · 切回 AI"}
                        </button>
                      )}
                    </div>
                    {renderVerificationHeaderBar(activeConv)}
                    {renderRichChatStream(activeConv)}
                    <div className="chat-composer">
                      {(activeConv.meta as any)?.conv_kind !== "group_verification" && (
                        <div className="quick-chips">
                          <button className="quick-chip" style={{ borderColor: "var(--ai-cyan)", color: "var(--ai-cyan)" }} disabled={aiBusy} onClick={() => void handleAiSuggestReply()}>
                            {aiBusy ? "AI 生成中..." : "AI 知识库建议回复"}
                          </button>
                          {QUICK_REPLIES.map((q, idx) => (
                            <button key={idx} className="quick-chip" onClick={() => void sendChatMessage(q)}>{q.slice(0, 18)}…</button>
                          ))}
                        </div>
                      )}
                      <div style={{ display: "flex", gap: 8 }}>
                        <label className="btn btn-sm" style={{ height: 36, cursor: "pointer" }} title="上传图片或附件">
                          <Icon name="paperclip" size={15} />
                          <input type="file" hidden disabled={chatUploading} onChange={(e) => { void handleChatAttachment(e.target.files); e.target.value = ""; }} />
                        </label>
                        <input
                          className="input"
                          value={chatInput}
                          onChange={(e) => setChatInput(e.target.value)}
                          onKeyDown={(e) => { if (e.key === "Enter") void sendChatMessage(chatInput); }}
                          placeholder={
                            (activeConv.meta as any)?.conv_kind === "group_verification"
                              ? "输入人工验证回复（验证码答案 / 文本回复，Enter 发送）..."
                              : "输入回复消息（Enter 发送并自动切人工接管）..."
                          }
                        />
                        <button className="btn btn-primary" onClick={() => void sendChatMessage(chatInput)}><Icon name="send" size={14} />发送</button>
                      </div>
                    </div>
                  </>
                ) : (
                  <div style={{ padding: 32, color: "var(--ink-3)", textAlign: "center" }}>请选择一个会话</div>
                )}
              </div>

              <div className="inbox-col" style={{ padding: 14, gap: 12 }}>
                {activeConv && (
                  <>
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <div className="avatar brand">{activeConv.initials}</div>
                      <div><strong style={{ display: "block" }}>{activeConv.peer_name}</strong><span className="pill brand">{activeConv.stage}</span></div>
                    </div>
                    <div className="card" style={{ padding: 11, fontSize: 12, display: "grid", gap: 6 }}>
                      <div style={{ display: "flex", justifyContent: "space-between" }}><span style={{ color: "var(--ink-3)" }}>归属号</span><span className="mono">{activeConv.account_handle}</span></div>
                      <div style={{ display: "flex", justifyContent: "space-between" }}><span style={{ color: "var(--ink-3)" }}>来源群</span><span>{activeConv.source_group}</span></div>
                    </div>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      {activeConv.tags.map((tg) => <span key={tg} className="pill">{tg}</span>)}
                    </div>
                    <button
                      className="btn btn-sm btn-danger"
                      style={{ marginTop: "auto" }}
                      onClick={() =>
                        askConfirm({
                          title: "确认删除会话记录",
                          message: `确定要删除与「${activeConv.peer_name}」（${activeConv.peer_handle}）的云端会话记录吗？`,
                          detail: "仅删除本平台保存的会话历史，不会删除 Telegram 对方的聊天记录。",
                          confirmLabel: "删除会话",
                          onConfirm: async () => {
                            await apiRequest(`/api/saas/conversations/${activeConv.id}`, { method: "DELETE" });
                            notify("已删除会话记录", "ok");
                            await loadAll();
                          },
                        })
                      }
                    >
                      删除该会话
                    </button>
                  </>
                )}
              </div>
            </div>
            );
  };

  const renderGroupsView = () => (
    <GroupsManagerView
      isMobile={isMobile}
      isSuperadmin={Boolean(me?.user.is_superadmin) && !me?.support_session}
      notify={notify}
      askConfirm={askConfirm}
      onTotalChange={(n) => setGroupsTotal(n)}
    />
  );

  const openKbEditor = (kb?: KnowledgeBaseItem) => {
    if (kb) {
      setKbEditId(kb.id);
      setKbEditName(kb.name);
      setKbEditContent(kb.content_text || "");
      setKbEditDefault(Boolean(kb.is_default));
    } else {
      setKbEditId(null);
      setKbEditName("");
      setKbEditContent("");
      setKbEditDefault(kbs.length === 0);
    }
    setKbModalOpen(true);
  };

  const handleSaveKb = async () => {
    if (!kbEditName.trim()) {
      notify("请输入知识库名称", "warn");
      return;
    }
    setKbSaving(true);
    try {
      if (kbEditId) {
        await apiRequest(`/api/saas/knowledge/${kbEditId}`, {
          method: "PUT",
          body: JSON.stringify({
            name: kbEditName.trim(),
            content_text: kbEditContent,
            is_default: kbEditDefault,
          }),
        });
        notify("知识库修改已保存", "ok");
      } else {
        await apiRequest("/api/saas/knowledge", {
          method: "POST",
          body: JSON.stringify({
            name: kbEditName.trim(),
            content_text: kbEditContent,
            is_default: kbEditDefault,
          }),
        });
        notify("已新建知识库", "ok");
      }
      setKbModalOpen(false);
      await loadAll();
    } catch (e) {
      notify(e instanceof Error ? e.message : "保存知识库失败", "danger");
    } finally {
      setKbSaving(false);
    }
  };

  const handleAppendFileToKbEditor = async (files: FileList | null) => {
    if (!files?.length) return;
    try {
      const txt = await files[0].text();
      setKbEditContent((prev) => (prev.trim() ? `${prev.trimEnd()}\n\n${txt}` : txt));
      if (!kbEditName.trim()) {
        setKbEditName(files[0].name.replace(/\.[^.]+$/, ""));
      }
      notify(`已将「${files[0].name}」内容载入编辑器`, "ok");
    } catch {
      notify("读取文件失败", "danger");
    }
  };

  const handleExportKbMd = (name: string, content: string) => {
    const blob = new Blob([content], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${(name || "knowledge").replace(/[\\/:*?"<>|]/g, "_")}.md`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    notify("已导出知识库 (.md)", "ok");
  };

  const renderKbView = () => (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12, gap: 8, flexWrap: "wrap" }}>
                <span style={{ fontSize: 12.5, color: "var(--ink-2)" }}>AI 知识库按租户隔离，支持在线新建/编辑正文，或上传 .md / .txt / .json 文档自动建库</span>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <button className="btn btn-sm btn-primary" onClick={() => openKbEditor()}>
                    <Icon name="plus" size={13} />新建知识库
                  </button>
                  <label className="btn btn-sm" style={{ cursor: "pointer" }}>
                    <Icon name="upload" size={13} />上传文档建库
                    <input type="file" accept=".txt,.md,.json,.csv" hidden onChange={(e) => { void handleUploadKnowledge(e.target.files); e.target.value = ""; }} />
                  </label>
                </div>
              </div>
              {kbs.length === 0 ? (
                <div className="card" style={{ textAlign: "center", padding: 30, color: "var(--ink-3)" }}>
                  暂无知识库，点击右上角「新建知识库」或上传文档开始配置 AI 知识库
                </div>
              ) : (
                <div style={{ display: "grid", gap: 11, gridTemplateColumns: isMobile ? "1fr" : "repeat(2, minmax(0, 1fr))" }}>
                  {kbs.map((k) => {
                    const preview = (k.content_text || "").trim();
                    const chars = k.char_count ?? preview.length;
                    return (
                      <div key={k.id} className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                          <strong style={{ cursor: "pointer", fontSize: 14 }} onClick={() => openKbEditor(k)}>{k.name}</strong>
                          {k.is_default && <span className="pill ai" style={{ flexShrink: 0 }}>默认库</span>}
                        </div>
                        <div style={{ fontSize: 12, color: "var(--ink-2)" }}>
                          条目 {k.items_count} 行 · {chars.toLocaleString()} 字符 · {k.model_label}
                        </div>
                        <div
                          onClick={() => openKbEditor(k)}
                          style={{
                            cursor: "pointer",
                            fontSize: 12,
                            color: "var(--ink-2)",
                            background: "var(--surface-2)",
                            border: "1px solid var(--border)",
                            borderRadius: 8,
                            padding: "8px 10px",
                            lineHeight: 1.5,
                            maxHeight: 86,
                            overflow: "hidden",
                            whiteSpace: "pre-wrap",
                            wordBreak: "break-word",
                          }}
                          title="点击进入在线编辑"
                        >
                          {preview ? (preview.length > 220 ? `${preview.slice(0, 220)}…` : preview) : "（内容为空，点击编辑输入话术/问答知识）"}
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, marginTop: "auto", paddingTop: 8, borderTop: "1px solid var(--border)", flexWrap: "wrap" }}>
                          <span style={{ fontSize: 11, color: "var(--ink-3)" }}>更新于 {formatShortTime(k.updated_at)}</span>
                          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                            <button className="btn btn-sm btn-primary" onClick={() => openKbEditor(k)}>
                              编辑内容
                            </button>
                            <button className="btn btn-sm" onClick={() => void apiRequest(`/api/saas/knowledge/${k.id}/default`, { method: "POST" }).then(() => { notify("已设为默认知识库", "ok"); return loadAll(); })}>
                              {k.is_default ? "已默认" : "设为默认"}
                            </button>
                            <button
                              className="btn btn-sm btn-danger"
                              onClick={() =>
                                askConfirm({
                                  title: "确认删除知识库",
                                  message: `确定要删除知识库「${k.name}」吗？`,
                                  detail: `包含 ${k.items_count} 行（${chars.toLocaleString()} 字符）知识内容，删除后 AI 回复将不再引用该库且无法恢复。`,
                                  confirmLabel: "确认删除",
                                  onConfirm: async () => {
                                    await apiRequest(`/api/saas/knowledge/${k.id}`, { method: "DELETE" });
                                    notify("已删除知识库", "ok");
                                    await loadAll();
                                  },
                                })
                              }
                            >
                              删
                            </button>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              {kbModalOpen && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" style={{ maxWidth: 820, maxHeight: "90dvh" }} onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head">
                      <div>
                        <strong>{kbEditId ? "编辑 AI 知识库" : "新建 AI 知识库"}</strong>
                        <div style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 2 }}>
                          当前 {kbEditContent.split(/\r?\n/).filter((l) => l.trim()).length} 有效行 · {kbEditContent.length.toLocaleString()} 字符
                        </div>
                      </div>
                      <button className="btn btn-sm btn-ghost" onClick={() => setKbModalOpen(false)}>✕</button>
                    </div>
                    <div className="modal-body">
                      <div style={{ display: "grid", gap: 10, gridTemplateColumns: isMobile ? "1fr" : "1fr auto", alignItems: "end" }}>
                        <div>
                          <label className="field-label">知识库名称</label>
                          <input
                            className="input"
                            value={kbEditName}
                            onChange={(e) => setKbEditName(e.target.value)}
                            placeholder="例如：产品定价与常见问题 FAQ"
                          />
                        </div>
                        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, height: 36, fontSize: 12.5, cursor: "pointer", userSelect: "none" }}>
                          <input type="checkbox" checked={kbEditDefault} onChange={(e) => setKbEditDefault(e.target.checked)} />
                          <span>设为默认知识库</span>
                        </label>
                      </div>

                      <div>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6, gap: 6, flexWrap: "wrap" }}>
                          <label className="field-label" style={{ marginBottom: 0 }}>知识库正文（支持 Markdown / 问答对 / 话术规范）</label>
                          <div style={{ display: "flex", gap: 6 }}>
                            <label className="btn btn-sm" style={{ cursor: "pointer" }}>
                              从文件导入/追加
                              <input type="file" accept=".txt,.md,.json,.csv" hidden onChange={(e) => { void handleAppendFileToKbEditor(e.target.files); e.target.value = ""; }} />
                            </label>
                            {kbEditContent.trim() && (
                              <button type="button" className="btn btn-sm" onClick={() => handleExportKbMd(kbEditName, kbEditContent)}>
                                导出 .md
                              </button>
                            )}
                          </div>
                        </div>
                        <textarea
                          className="textarea mono"
                          rows={isMobile ? 12 : 18}
                          style={{ minHeight: isMobile ? 240 : 380, lineHeight: 1.6, fontSize: 12.5 }}
                          value={kbEditContent}
                          onChange={(e) => setKbEditContent(e.target.value)}
                          placeholder={"# 产品介绍\n- 核心卖点...\n\n# 常见问答\nQ: 怎么收费？\nA: ..."}
                        />
                      </div>
                    </div>
                    <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
                      <button className="btn" disabled={kbSaving} onClick={() => setKbModalOpen(false)}>取消</button>
                      <button className="btn btn-primary" disabled={kbSaving} onClick={() => void handleSaveKb()}>
                        {kbSaving ? "保存中..." : "保存知识库"}
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </>
            );

  const renderLogsView = () => (
            <>
              <div style={{ display: "flex", gap: 6, marginBottom: 12, flexWrap: "wrap" }}>
                {[["all", "全部"], ["info", "信息"], ["warn", "警告"], ["error", "异常"]].map(([id, label]) => (
                  <button key={id} className={`btn btn-sm ${logLevel === id ? "btn-primary" : ""}`} onClick={() => setLogLevel(id)}>{label}</button>
                ))}
              </div>
              <div className="table-box">
                {filteredLogs.map((l) => (
                  <div key={l.id} style={{ padding: "10px 13px", borderBottom: "1px solid var(--border)", display: "flex", flexDirection: isMobile ? "column" : "row", gap: 8, alignItems: isMobile ? "flex-start" : "center" }}>
                    <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                      <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{formatShortTime(l.created_at)}</span>
                      <span className={`pill ${l.level === "error" ? "danger" : l.level === "warn" ? "warn" : "ok"} mono`}>{l.event_type}</span>
                    </div>
                    <span style={{ fontSize: 12.5 }}>{l.message}</span>
                  </div>
                ))}
              </div>
            </>
            );

  const resolveRiskMeta = (policy: string) => {
    const dyn = riskTemplates.find((r) => r.key === policy || r.id === policy);
    if (dyn) {
      const tone = dyn.key === "conservative" ? "warn" : dyn.key === "trusted" ? "ok" : dyn.key === "unlimited" ? "ai" : "brand";
      return { id: dyn.key, label: dyn.name, desc: dyn.note || `私聊${dyn.dm_hour}/时 · 加群${dyn.join_day}/日`, tone: tone as "warn" | "brand" | "ok" | "ai", color: dyn.color };
    }
    return riskMeta(policy);
  };

  const renderSettingsView = () => {
    const sub = me?.subscription;
            const accPct = sub ? Math.min(100, Math.round(((overview?.kpis.total_accounts ?? 0) / Math.max(1, sub.max_accounts)) * 100)) : 0;
            const taskPct = sub ? Math.min(100, Math.round(((overview?.kpis.running_tasks ?? 0) / Math.max(1, sub.max_running_tasks)) * 100)) : 0;
            return (
            <div style={{ display: "grid", gap: 14 }}>
            <div style={{ display: "grid", gap: 12, gridTemplateColumns: isMobile ? "1fr" : "1.15fr 0.85fr", alignItems: "start" }}>
              <div style={{ display: "grid", gap: 12 }}>
                <div className="card">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12, gap: 8, flexWrap: "wrap" }}>
                    <div>
                      <strong style={{ fontSize: 15 }}>{sub?.plan_name || "PRO 专业版"}</strong>
                      <div style={{ fontSize: 12, color: "var(--ink-3)" }}>
                        工作空间：{me?.tenant.name} · 角色 {me?.tenant.role}
                        {sub?.current_period_end && (
                          <>
                            {" · "}到期 <span className="mono">{sub.current_period_end.slice(0, 10)}</span>
                            {typeof sub.days_left === "number" && (
                              <span style={{ marginLeft: 6, color: sub.expired ? "var(--danger)" : sub.days_left <= 7 ? "var(--warn)" : "var(--ok)" }}>
                                {sub.expired ? "（已到期）" : `（剩 ${sub.days_left} 天）`}
                              </span>
                            )}
                          </>
                        )}
                      </div>
                    </div>
                    <span className={`pill ${sub?.expired ? "danger" : "brand"}`}>
                      {sub?.expired ? "已到期" : sub?.status || "trialing"}
                    </span>
                  </div>
                  {(Number(sub?.extra_accounts || 0) > 0 || Number(sub?.extra_running_tasks || 0) > 0 || Number(sub?.extra_members || 0) > 0) && (
                    <div style={{ marginBottom: 10, padding: "7px 10px", borderRadius: 8, background: "var(--brand-tint)", fontSize: 12, display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                      <strong>已叠加扩容包：</strong>
                      {Number(sub?.extra_accounts || 0) > 0 && <span className="pill brand mono">+{sub?.extra_accounts} 账号</span>}
                      {Number(sub?.extra_running_tasks || 0) > 0 && <span className="pill brand mono">+{sub?.extra_running_tasks} 任务</span>}
                      {Number(sub?.extra_members || 0) > 0 && <span className="pill brand mono">+{sub?.extra_members} 席位</span>}
                      {sub?.addon_expires_at && <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>至 {sub.addon_expires_at.slice(0, 10)}</span>}
                    </div>
                  )}
                  {(me?.workspaces?.length ?? 0) > 1 && !me?.support_session && (
                    <div style={{ marginBottom: 12 }}>
                      <label className="field-label">切换已加入的工作空间（普通用户不可自建额外空间）</label>
                      <select
                        className="select"
                        value={me?.tenant.id || ""}
                        onChange={(e) => void handleSwitchWorkspace(e.target.value)}
                      >
                        {(me?.workspaces || []).map((w) => (
                          <option key={w.id} value={w.id}>
                            {w.name}（{w.role}）
                          </option>
                        ))}
                      </select>
                    </div>
                  )}
                  <div style={{ display: "grid", gap: 10 }}>
                    <div>
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 4 }}>
                        <span style={{ color: "var(--ink-2)" }}>云端托管账号</span>
                        <span className="mono">{overview?.kpis.total_accounts ?? 0} / {sub?.max_accounts ?? 30}</span>
                      </div>
                      <div className="progress-track"><div className="progress-fill" style={{ width: `${accPct}%` }} /></div>
                    </div>
                    <div>
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 4 }}>
                        <span style={{ color: "var(--ink-2)" }}>并行任务槽位</span>
                        <span className="mono">{overview?.kpis.running_tasks ?? 0} / {sub?.max_running_tasks ?? 10}</span>
                      </div>
                      <div className="progress-track"><div className="progress-fill ok" style={{ width: `${taskPct}%` }} /></div>
                    </div>
                    <div>
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 4, gap: 8 }}>
                        <span style={{ color: "var(--ink-2)" }}>
                          月度系统 AI Token
                          <span style={{ marginLeft: 6, fontSize: 11, color: "var(--ink-3)" }}>
                            ({(aiCfg?.config.source || "system") === "system" ? "当前计入配额" : "自有 Key 免扣"})
                          </span>
                        </span>
                        <span className="mono">
                          {(aiCfg?.config.quota?.ai_tokens_used ?? sub?.ai_tokens_used ?? 0).toLocaleString()} / {(aiCfg?.config.quota?.monthly_ai_tokens ?? sub?.monthly_ai_tokens ?? 20000).toLocaleString()}
                        </span>
                      </div>
                      <div className="progress-track">
                        <div
                          className="progress-fill"
                          style={{
                            width: `${Math.min(
                              100,
                              Math.round(
                                ((aiCfg?.config.quota?.ai_tokens_used ?? sub?.ai_tokens_used ?? 0) /
                                  Math.max(1, aiCfg?.config.quota?.monthly_ai_tokens ?? sub?.monthly_ai_tokens ?? 20000)) *
                                  100,
                              ),
                            )}%`,
                            background:
                              (aiCfg?.config.quota?.ai_tokens_used ?? sub?.ai_tokens_used ?? 0) >=
                              (aiCfg?.config.quota?.monthly_ai_tokens ?? sub?.monthly_ai_tokens ?? 20000)
                                ? "var(--danger)"
                                : undefined,
                          }}
                        />
                      </div>
                    </div>
                  </div>
                </div>

                {/* 1-Click License Card Redemption */}
                <div className="card" style={{ display: "grid", gap: 10 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <div>
                      <strong>卡密自助核销（续费 / 升级套餐 / 扩容包）</strong>
                      <div style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 2 }}>
                        输入从官方或渠道代理获取的卡密，立即续期、升级套餐或叠加账号/任务扩容包
                      </div>
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    <input
                      className="input mono"
                      style={{ flex: 1, minWidth: 200 }}
                      value={redeemCodeInput}
                      onChange={(e) => setRedeemCodeInput(e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Enter") void handleRedeemCard(); }}
                      placeholder="输入卡密，例如 SC-RNW-XXXX-XXXX 或 SC-ADD-..."
                    />
                    <button
                      className="btn btn-primary"
                      disabled={redeemBusy || !redeemCodeInput.trim()}
                      onClick={() => void handleRedeemCard()}
                    >
                      {redeemBusy ? "核销中..." : "立即核销"}
                    </button>
                  </div>
                </div>

                {/* Support Contact & Anti-Disconnect Backup Domains */}
                {me?.support_info && (me.support_info.support_contact || (me.support_info.backup_domains?.length ?? 0) > 0) && (
                  <div className="card" style={{ display: "grid", gap: 8, background: "var(--surface-2)" }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <strong>{me.support_info.source === "agent" ? "专属渠道客服与备用入口" : "官方客服与防失联备用入口"}</strong>
                      {me.support_info.source === "agent" && <span className="pill brand">渠道专属服务</span>}
                    </div>
                    {me.support_info.support_contact && (
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, fontSize: 12.5 }}>
                        <span>续费 / 售后客服：<strong className="mono">{me.support_info.support_contact}</strong></span>
                        <button
                          className="btn btn-sm"
                          onClick={() => {
                            void navigator.clipboard?.writeText(me.support_info!.support_contact).catch(() => {});
                            notify("已复制客服联系方式", "ok");
                          }}
                        >
                          复制
                        </button>
                      </div>
                    )}
                    {(me.support_info.backup_domains?.length ?? 0) > 0 && (
                      <div style={{ display: "grid", gap: 4, fontSize: 12 }}>
                        <span style={{ color: "var(--ink-3)" }}>防失联备用访问地址（建议收藏）：</span>
                        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                          {(me.support_info.backup_domains || []).map((dom) => (
                            <span key={dom} className="pill mono">{dom}</span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                <WorkspaceTeamPanel
                  isMobile={isMobile}
                  myUserId={me?.user.id || ""}
                  myRole={me?.tenant.role || "viewer"}
                  canManageMembers={Boolean(me?.permissions?.["members.manage"])}
                  isOwner={me?.tenant.role === "owner"}
                  isSupportSession={Boolean(me?.support_session)}
                  notify={notify}
                  askConfirm={askConfirm}
                  onRefreshMe={loadAll}
                />

                {me?.user.is_agent && !me?.support_session && (
                  <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, borderColor: "var(--ok)" }}>
                    <div>
                      <strong>代理分销工作台</strong>
                      <div style={{ fontSize: 12, color: "var(--ink-3)", marginTop: 2 }}>
                        专属推广链接、自助预存发卡密、名下客户统计与 USDT 佣金提现
                      </div>
                    </div>
                    <button className="btn btn-sm btn-primary" onClick={() => jumpTo("agent")}>
                      进入代理工作台
                    </button>
                  </div>
                )}

                {me?.user.is_superadmin && !me?.support_session && (
                  <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, borderColor: "var(--brand)" }}>
                    <div>
                      <strong>平台超级管理员后台</strong>
                      <div style={{ fontSize: 12, color: "var(--ink-3)", marginTop: 2 }}>
                        全局用户、租户套餐与提额、注册策略、邀请码与客户授权排障
                      </div>
                    </div>
                    <button className="btn btn-sm btn-primary" onClick={() => jumpTo("admin")}>
                      进入平台后台
                    </button>
                  </div>
                )}
              </div>

              <div style={{ display: "grid", gap: 12 }}>
                <div className="card" style={{ display: "grid", gap: 10 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <strong>AI 大模型配置（用于私聊续聊 / 建议 / 群互动 / 监控意向）</strong>
                    {aiSource === "system" ? (
                      <span className={`pill ${aiCfg?.config.system_ai?.available_for_plan ? "brand" : "warn"}`}>
                        {aiCfg?.config.system_ai?.available_for_plan ? "系统自带 AI" : "系统 AI 暂不可用"}
                      </span>
                    ) : (
                      aiCfg?.config.has_api_key && <span className="pill ok mono">{aiCfg.config.api_key_masked}</span>
                    )}
                  </div>

                  {/* Mode switcher: System built-in vs Custom BYOK */}
                  <div style={{ display: "grid", gap: 8, gridTemplateColumns: "1fr 1fr" }}>
                    <button
                      type="button"
                      onClick={() => setAiSource("system")}
                      style={{
                        textAlign: "left",
                        padding: "9px 11px",
                        borderRadius: 10,
                        border: aiSource === "system" ? "1.5px solid var(--brand)" : "1px solid var(--border)",
                        background: aiSource === "system" ? "var(--brand-tint)" : "var(--surface-2)",
                        cursor: "pointer",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 4 }}>
                        <strong style={{ fontSize: 12.5, color: aiSource === "system" ? "var(--brand)" : "var(--ink)" }}>
                          系统自带 AI
                        </strong>
                        <span className="pill brand" style={{ fontSize: 10 }}>计入套餐配额</span>
                      </div>
                      <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 3 }}>
                        免配 Key 开箱即用，按调用 Token 扣减月度配额
                      </div>
                    </button>
                    <button
                      type="button"
                      onClick={() => setAiSource("custom")}
                      style={{
                        textAlign: "left",
                        padding: "9px 11px",
                        borderRadius: 10,
                        border: aiSource === "custom" ? "1.5px solid var(--ok)" : "1px solid var(--border)",
                        background: aiSource === "custom" ? "rgba(16,185,129,0.08)" : "var(--surface-2)",
                        cursor: "pointer",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 4 }}>
                        <strong style={{ fontSize: 12.5, color: aiSource === "custom" ? "var(--ok)" : "var(--ink)" }}>
                          自定义 API Key
                        </strong>
                        <span className="pill ok" style={{ fontSize: 10 }}>不计套餐配额</span>
                      </div>
                      <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 3 }}>
                        使用自有 OpenAI 兼容接口，不消耗平台 Token 配额
                      </div>
                    </button>
                  </div>

                  {aiSource === "system" ? (
                    <div style={{ padding: "10px 12px", borderRadius: 10, background: "var(--surface-2)", border: "1px solid var(--border)", display: "grid", gap: 8 }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                        <div>
                          <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                            当前内置模型：{aiCfg?.config.system_ai?.display_name || "星核云内置 AI"}
                          </div>
                          <div style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 2 }}>
                            由平台统一托管线路与密钥，按自然月（{aiCfg?.config.quota?.usage_month || "本月"}）重置套餐配额
                          </div>
                        </div>
                        <span className={`pill ${aiCfg?.config.system_ai?.available_for_plan ? "ok" : "warn"}`}>
                          {aiCfg?.config.system_ai?.available_for_plan ? "可用" : "未开通"}
                        </span>
                      </div>
                      {!aiCfg?.config.system_ai?.available_for_plan && (
                        <div style={{ padding: "7px 10px", borderRadius: 8, background: "rgba(245,158,11,0.12)", color: "var(--warn)", fontSize: 12 }}>
                          {aiCfg?.config.system_ai?.unavailable_reason || "平台暂未开启系统自带 AI，请切换为自定义 API Key。"}
                        </div>
                      )}
                      <div>
                        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 4 }}>
                          <span style={{ color: "var(--ink-2)" }}>本月已用 / 套餐总额</span>
                          <span className="mono">
                            {(aiCfg?.config.quota?.ai_tokens_used ?? 0).toLocaleString()} / {(aiCfg?.config.quota?.monthly_ai_tokens ?? sub?.monthly_ai_tokens ?? 20000).toLocaleString()} tokens
                          </span>
                        </div>
                        <div className="progress-track">
                          <div
                            className="progress-fill"
                            style={{
                              width: `${Math.min(
                                100,
                                Math.round(
                                  ((aiCfg?.config.quota?.ai_tokens_used ?? 0) /
                                    Math.max(1, aiCfg?.config.quota?.monthly_ai_tokens ?? sub?.monthly_ai_tokens ?? 20000)) *
                                    100,
                                ),
                              )}%`,
                              background:
                                (aiCfg?.config.quota?.remaining_tokens ?? 1) <= 0 ? "var(--danger)" : undefined,
                            }}
                          />
                        </div>
                        <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 4 }}>
                          剩余可用：<strong className="mono">{(aiCfg?.config.quota?.remaining_tokens ?? 0).toLocaleString()}</strong> tokens
                          {(aiCfg?.config.quota?.remaining_tokens ?? 1) <= 0 && "（已耗尽，可升级套餐或切至自定义 API Key）"}
                        </div>
                      </div>
                    </div>
                  ) : (
                    <>
                      <div style={{ padding: "7px 10px", borderRadius: 8, background: "rgba(16,185,129,0.08)", border: "1px solid rgba(16,185,129,0.25)", fontSize: 11.5, color: "var(--ink-2)" }}>
                        自定义模式：所有 AI 调用直连您下方填写的接口与密钥，<strong>不计入且不消耗</strong>平台套餐月度 AI Token 配额。
                      </div>
                      <div>
                        <label className="field-label">服务商</label>
                        <select
                          className="select"
                          value={aiProvider}
                          onChange={(e) => {
                            const pv = e.target.value;
                            setAiProvider(pv);
                            const def = aiCfg?.providers[pv];
                            if (def) {
                              setAiBaseUrl(def.base_url);
                              setAiModel(def.model);
                            }
                          }}
                        >
                          <option value="deepseek">DeepSeek</option>
                          <option value="openai">OpenAI</option>
                          <option value="openrouter">OpenRouter</option>
                          <option value="qwen">通义千问 Qwen</option>
                          <option value="kimi">Kimi (Moonshot)</option>
                          <option value="zhipu">智谱 GLM</option>
                          <option value="doubao">豆包 Doubao</option>
                          <option value="custom">自定义 OpenAI 兼容接口</option>
                        </select>
                      </div>
                      <div>
                        <label className="field-label">Base URL</label>
                        <input className="input mono" value={aiBaseUrl} onChange={(e) => setAiBaseUrl(e.target.value)} placeholder="https://api.deepseek.com/v1" />
                      </div>
                      <div>
                        <label className="field-label">模型 ID</label>
                        <input className="input mono" value={aiModel} onChange={(e) => setAiModel(e.target.value)} placeholder="deepseek-chat" />
                      </div>
                      <div>
                        <label className="field-label">API Key（AES-256 加密存入云端安全库，留空保持现有）</label>
                        <input className="input mono" type="password" value={aiApiKey} onChange={(e) => setAiApiKey(e.target.value)} placeholder={aiCfg?.config.has_api_key ? "已加密保存，重新输入可覆盖" : "sk-..."} />
                      </div>
                    </>
                  )}
                  <div>
                    <label className="field-label">系统人设提示词（两种模式通用）</label>
                    <textarea className="textarea" value={aiPrompt} onChange={(e) => setAiPrompt(e.target.value)} />
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    <button className="btn btn-primary" style={{ flex: 1 }} disabled={aiBusy} onClick={() => void handleSaveAiConfig()}>保存配置</button>
                    <button className="btn" style={{ flex: 1 }} disabled={aiBusy} onClick={() => void handleTestAi()}>测试连通性</button>
                  </div>
                </div>

                <div className="card" style={{ display: "grid", gap: 10 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <strong>全员统一固定回复（5 分钟同人防刷）</strong>
                    <button className={`btn btn-sm ${overview?.fixed_reply_all ? "btn-primary" : ""}`} onClick={() => void toggleFixedReply()}>
                      {overview?.fixed_reply_all ? "已开启" : "已关闭"}
                    </button>
                  </div>
                  <textarea className="textarea" value={fixedReplyText} onChange={(e) => setFixedReplyText(e.target.value)} placeholder="当收到新私聊时自动发送的统一回复文案..." />
                  <button className="btn btn-sm" onClick={() => void handleSaveFixedReplyText()}>保存固定回复文案</button>
                </div>

                <div className="card" style={{ display: "grid", gap: 11 }}>
                  <strong>外观、数据清理与会话</strong>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span style={{ fontSize: 13 }}>主题配色</span>
                    <div className="palette-dots">
                      {PALETTES.map((p) => (
                        <button key={p.id} className={`p-dot ${palette === p.id ? "active" : ""}`} style={{ background: p.color }} title={p.name} onClick={() => setPalette(p.id)} />
                      ))}
                    </div>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span style={{ fontSize: 13 }}>明暗模式</span>
                    <button className="btn btn-sm" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>{theme === "dark" ? "切换浅色" : "切换深色"}</button>
                  </div>
                  <button className="btn" style={{ width: "100%", borderColor: "rgba(245,158,11,0.5)", color: "var(--warn)" }} disabled={resetBusy} onClick={() => void handleResetWorkspace()}>
                    {resetBusy ? "正在清空..." : "清空当前空间演示/业务数据（保留账号与 AI 配置）"}
                  </button>
                  <button className="btn btn-danger" style={{ width: "100%" }} onClick={() => void handleLogout()}>退出当前登录</button>
                </div>
              </div>
            </div>

            <ApiAndRiskPanel
              mode="workspace"
              isMobile={isMobile}
              notify={notify}
              askConfirm={askConfirm}
              onCatalogChanged={() => void loadAll()}
            />
            </div>
            );
  };

            const pageTitles: Record<PageKey, string> = {
              overview: "控制台总览",
            tasks: "任务中心",
            inbox: "实时会话 & 客户库",
            accounts: "账号库",
            groups: "群 / 频道库",
            proxies: "代理与节点",
            kb: "知识库与 AI",
            logs: "运行日志",
            settings: "套餐与工作空间",
            admin: "平台管理后台",
            agent: "代理工作台",
  };

            const isAgentOnly = me?.tenant.role === "agent";
            const isSuperadmin = Boolean(me?.user.is_superadmin) && !me?.support_session;
            const isChannelAgent = Boolean(me?.user.is_agent) && !me?.support_session;
            const myWorkspaces = me?.workspaces || [];

  const renderMainBody = () => {
    if (page === "admin" && isSuperadmin) {
      return (
        <PlatformAdminView
          isMobile={isMobile}
          notify={notify}
          askConfirm={askConfirm}
          onEnterSupportMode={async () => {
            setPage("overview");
            await loadAll();
          }}
        />
      );
    }
    if (page === "agent" && isChannelAgent) {
      return <AgentPortalView isMobile={isMobile} notify={notify} askConfirm={askConfirm} />;
    }
    if (page === "overview") return renderOverviewView();
            if (page === "tasks") {
      return (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {[["all", "全部"], ["running", "运行中"], ["paused", "已暂停"], ["draft", "草稿"], ["completed", "已完成"]].map(([id, label]) => (
                    <button key={id} className={`btn btn-sm ${taskFilter === id ? "btn-primary" : ""}`} onClick={() => setTaskFilter(id)}>{label}</button>
                  ))}
                </div>
                {!isMobile && (
                  <div style={{ width: 220 }}>
                    <input className="input" value={taskQuery} onChange={(e) => setTaskQuery(e.target.value)} placeholder="搜索任务名称..." />
                  </div>
                )}
              </div>
              {renderTasksList(filteredTasks)}
            </>
            );
    }
            if (page === "inbox") return renderInboxView();
            if (page === "accounts") return renderAccountsView();
            if (page === "groups") return renderGroupsView();
            if (page === "proxies") return renderProxiesView();
            if (page === "kb") return renderKbView();
            if (page === "logs") return renderLogsView();
            return renderSettingsView();
  };

            const isInboxFlush = !isMobile && page === "inbox" && inboxSub === "chats";

            return (
            <div className="app-shell">
              {/* PC Sidebar */}
              {!isMobile && (
                <aside className="pc-sidebar pc-only">
                  <button className="ws-switcher" onClick={() => jumpTo("settings")}>
                    <BrandLogo size={28} />
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div style={{ fontSize: 13, fontWeight: 600, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{me?.tenant.name || "星核云"}</div>
                      <div style={{ fontSize: 11, color: "var(--ink-3)" }}>在线 {overview?.kpis.online_accounts ?? 0}/{overview?.kpis.total_accounts ?? 0} 号 · 云端</div>
                    </div>
                  </button>

                  {myWorkspaces.length > 1 && !me?.support_session && (
                    <select
                      className="select select-sm"
                      value={me?.tenant.id || ""}
                      onChange={(e) => void handleSwitchWorkspace(e.target.value)}
                      title="切换我已加入的工作空间"
                    >
                      {myWorkspaces.map((w) => (
                        <option key={w.id} value={w.id}>
                          空间：{w.name} ({w.role})
                        </option>
                      ))}
                    </select>
                  )}

                  <button className="pc-search-btn" onClick={() => setModal("cmdk")}>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}><Icon name="search" size={14} />快速指令</span>
                    <span className="kbd">⌘K</span>
                  </button>

                  <nav className="pc-nav">
                    <div>
                      <div className="nav-group-label">运营执行</div>
                      <button className={`nav-item ${page === "overview" ? "active" : ""}`} onClick={() => jumpTo("overview")}><Icon name="home" /><span>控制台总览</span></button>
                      {!isAgentOnly && <button className={`nav-item ${page === "tasks" ? "active" : ""}`} onClick={() => jumpTo("tasks")}><Icon name="tasks" /><span>任务中心</span><span className="badge">{overview?.kpis.running_tasks ?? 0} 运行</span></button>}
                      <button className={`nav-item ${page === "inbox" ? "active" : ""}`} onClick={() => jumpTo("inbox")}><Icon name="inbox" /><span>实时会话 & CRM</span>{unreadCount > 0 && <span className="badge hot">{unreadCount}</span>}</button>
                    </div>
                    {!isAgentOnly && (
                      <div>
                        <div className="nav-group-label">资产矩阵</div>
                        <button className={`nav-item ${page === "accounts" ? "active" : ""}`} onClick={() => jumpTo("accounts")}><Icon name="accounts" /><span>账号库</span>{riskCount > 0 && <span className="badge hot">{riskCount} 告警</span>}</button>
                        <button className={`nav-item ${page === "groups" ? "active" : ""}`} onClick={() => jumpTo("groups")}><Icon name="groups" /><span>群 / 频道库</span><span className="badge">{groupsTotal}</span></button>
                        <button className={`nav-item ${page === "proxies" ? "active" : ""}`} onClick={() => jumpTo("proxies")}><Icon name="proxy" /><span>代理与节点</span>{ps && <span className={`badge ${psOff ? "hot" : ""}`}>{psOff ? "异常" : `${ps.nodes_online}/${ps.nodes_total}`}</span>}</button>
                      </div>
                    )}
                    <div>
                      <div className="nav-group-label">AI 与系统</div>
                      {!isAgentOnly && <button className={`nav-item ${page === "kb" ? "active" : ""}`} onClick={() => jumpTo("kb")}><Icon name="kb" /><span>知识库与 AI</span></button>}
                      <button className={`nav-item ${page === "logs" ? "active" : ""}`} onClick={() => jumpTo("logs")}><Icon name="logs" /><span>运行日志</span></button>
                      <button className={`nav-item ${page === "settings" ? "active" : ""}`} onClick={() => jumpTo("settings")}><Icon name="settings" /><span>套餐与工作空间</span></button>
                    </div>
                    {(isChannelAgent || isSuperadmin) && (
                      <div>
                        <div className="nav-group-label">{isSuperadmin ? "平台与渠道" : "渠道分销"}</div>
                        {isChannelAgent && (
                          <button className={`nav-item ${page === "agent" ? "active" : ""}`} onClick={() => jumpTo("agent")}>
                            <Icon name="spark" /><span>代理工作台</span><span className="badge">渠道</span>
                          </button>
                        )}
                        {isSuperadmin && (
                          <button className={`nav-item ${page === "admin" ? "active" : ""}`} onClick={() => jumpTo("admin")}>
                            <Icon name="shield" /><span>平台管理后台</span><span className="badge">超管</span>
                          </button>
                        )}
                      </div>
                    )}
                  </nav>

                  <div className="card" style={{ padding: 10, background: "var(--surface-2)" }}>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 6 }}>
                      <strong>{me?.subscription.plan_name || "PRO"}</strong>
                      <span className="mono" style={{ color: "var(--ink-3)" }}>{me?.tenant.role}</span>
                    </div>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <div className="palette-dots">
                        {PALETTES.map((p) => (
                          <button key={p.id} className={`p-dot ${palette === p.id ? "active" : ""}`} style={{ width: 14, height: 14, background: p.color }} title={p.name} onClick={() => setPalette(p.id)} />
                        ))}
                      </div>
                      <button className="btn btn-sm btn-ghost" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>{theme === "dark" ? "浅" : "深"}</button>
                    </div>
                  </div>
                </aside>
              )}

              {/* Main Column */}
              <section className="pc-main">
                {/* Support Session Active Banner */}
                {me?.support_session && (
                  <div
                    style={{
                      padding: "8px 16px",
                      background: "var(--warn)",
                      color: "#111",
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 10,
                      flexWrap: "wrap",
                      fontSize: 12.5,
                      fontWeight: 600,
                    }}
                  >
                    <span>
                      技术支持排障模式 · 目标空间「{me.support_session.tenant_name || me.tenant.name}」 ·{" "}
                      {me.support_session.mode === "readonly" ? "仅只读排障" : "协助操作"} · 到期{" "}
                      {me.support_session.expires_at.slice(0, 16).replace("T", " ")} UTC
                    </span>
                    <button
                      className="btn btn-sm"
                      style={{ background: "#111", color: "#fff", borderColor: "transparent" }}
                      onClick={() => void handleExitSupportSession()}
                    >
                      退出排障返回后台
                    </button>
                  </div>
                )}

                {/* Subscription Expiry / Countdown Banner */}
                {!me?.support_session && me?.subscription && (me.subscription.expired || (typeof me.subscription.days_left === "number" && me.subscription.days_left <= 7)) && (
                  <div
                    style={{
                      padding: "8px 16px",
                      background: me.subscription.expired ? "var(--danger-tint)" : "var(--warn-tint)",
                      color: me.subscription.expired ? "var(--danger)" : "var(--warn)",
                      borderBottom: "1px solid var(--border)",
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 10,
                      flexWrap: "wrap",
                      fontSize: 12.5,
                      fontWeight: 600,
                    }}
                  >
                    <span>
                      {me.subscription.expired
                        ? `当前工作空间订阅已到期，任务启动已受限${me.support_info?.support_contact ? `（续费联系 ${me.support_info.support_contact}）` : ""}，请尽快核销续费卡密恢复运行。`
                        : `订阅将于 ${me.subscription.days_left} 天后到期（${(me.subscription.current_period_end || "").slice(0, 10)}），请提前续费以免任务自动暂停。`}
                    </span>
                    <button className="btn btn-sm btn-primary" onClick={() => jumpTo("settings")}>
                      前往卡密续费
                    </button>
                  </div>
                )}

                {/* Global Announcements List (Banner & Popup) */}
                {!me?.support_session &&
                  (me?.announcements || [])
                    .filter((a) => !dismissedAnnIds.includes(a.id))
                    .map((a) => (
                      <div
                        key={a.id}
                        style={{
                          padding: "7px 16px",
                          background:
                            a.level === "danger"
                              ? "var(--danger-tint)"
                              : a.level === "warn"
                                ? "var(--warn-tint)"
                                : a.level === "ok"
                                  ? "var(--ok-tint)"
                                  : "var(--brand-tint)",
                          color:
                            a.level === "danger"
                              ? "var(--danger)"
                              : a.level === "warn"
                                ? "var(--warn)"
                                : a.level === "ok"
                                  ? "var(--ok)"
                                  : "var(--brand)",
                          borderBottom: "1px solid var(--border)",
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: 10,
                          fontSize: 12.5,
                        }}
                      >
                        <span>
                          <strong>{a.title}：</strong>
                          {a.content}
                        </span>
                        <button
                          className="btn btn-sm btn-ghost"
                          style={{ height: 22, padding: "0 6px" }}
                          onClick={() => setDismissedAnnIds((prev) => [...prev, a.id])}
                        >
                          ✕
                        </button>
                      </div>
                    ))}

                {/* Platform Announcement Banner (Legacy Quick Setting) */}
                {me?.announcement?.enabled && me.announcement.text && !me.support_session && (
                  <div
                    style={{
                      padding: "7px 16px",
                      background:
                        me.announcement.tone === "warn"
                          ? "var(--warn-tint)"
                          : me.announcement.tone === "ok"
                            ? "var(--ok-tint)"
                            : "var(--brand-tint)",
                      color:
                        me.announcement.tone === "warn"
                          ? "var(--warn)"
                          : me.announcement.tone === "ok"
                            ? "var(--ok)"
                            : "var(--brand)",
                      borderBottom: "1px solid var(--border)",
                      fontSize: 12.5,
                      fontWeight: 500,
                    }}
                  >
                    公告：{me.announcement.text}
                  </div>
                )}

                {/* PC Topbar */}
                {!isMobile && (
                  <header className="pc-topbar pc-only">
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <strong style={{ fontSize: 15 }}>{pageTitles[page]}</strong>
                      {page === "inbox" && (
                        <div className="seg-ctrl">
                          <button className={inboxSub === "chats" ? "active" : ""} onClick={() => setInboxSub("chats")}>实时私聊 ({unreadCount})</button>
                          <button className={inboxSub === "crm" ? "active" : ""} onClick={() => setInboxSub("crm")}>客户库</button>
                        </div>
                      )}
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      {ps && (
                        <button className={`proxy-topbar-pill ${ps.status === "error" ? "is-error" : ps.status === "stopped" || ps.status === "degraded" ? "is-warn" : ""}`} onClick={() => jumpTo("proxies")}>
                          <span className="p-led" style={{ background: psLedColor }} />
                          <span>{psShortLabel}</span>
                          <span className="mono" style={{ opacity: 0.8 }}>{ps.proxy_count}代理 · {ps.nodes_online}/{ps.nodes_total}节点</span>
                        </button>
                      )}
                      <button className="btn" onClick={() => void toggleFixedReply()}>
                        <span className="p-led" style={{ background: overview?.fixed_reply_all ? "var(--ok)" : "var(--ink-3)" }} />
                        {overview?.fixed_reply_all ? "固定回复中" : "固定回复"}
                      </button>
                      <button className="btn btn-primary" onClick={() => openWizard()}><Icon name="plus" size={14} />新建任务</button>
                    </div>
                  </header>
                )}

                {/* Mobile Topbar */}
                {isMobile && (
                  <header className="mb-header mb-only">
                    <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, fontSize: 16 }}>
                      {mbTab === "overview" && <BrandLogo size={24} />}
                      <span>{mbTab === "overview" ? "星核云工作台" : pageTitles[page]}</span>
                      {mbTab === "overview" && ps && (
                        <button className={`pill ${ps.status === "error" ? "danger" : ps.status === "stopped" ? "warn" : "ok"}`} style={{ height: 20, fontSize: 10 }} onClick={() => jumpTo("proxies")}>
                          <i className="dot" />{ps.status === "error" ? "代理异常" : ps.status === "stopped" ? "代理已停" : "云端在线"}
                        </button>
                      )}
                    </div>
                    <div style={{ display: "flex", gap: 6 }}>
                      {mbTab === "matrix" && matrixSub === "accounts" ? (
                        <button className="btn btn-sm btn-primary" onClick={() => { setAccTab("upload"); setModal("addAccount"); }}><Icon name="upload" size={13} />传号</button>
                      ) : (
                        <button className="btn btn-sm btn-primary" onClick={() => openWizard()}><Icon name="plus" size={13} />新建</button>
                      )}
                    </div>
                  </header>
                )}

                {/* Mobile Secondary Segmented Tabs */}
                {isMobile && mbTab === "matrix" && (
                  <div className="mb-seg">
                    {(["accounts", "groups", "proxies", "kb"] as const).map((sub) => (
                      <button key={sub} className={matrixSub === sub ? "active" : ""} onClick={() => { setMatrixSub(sub); setPage(sub); }}>
                        {sub === "accounts" ? `账号库 (${overview?.kpis.total_accounts ?? accountsTotal})` : sub === "groups" ? `群/频道 (${groupsTotal})` : sub === "proxies" ? `代理池 (${ps?.proxy_count ?? 0})` : "知识库"}
                      </button>
                    ))}
                  </div>
                )}
                {isMobile && mbTab === "inbox" && (
                  <div className="mb-seg">
                    <button className={inboxSub === "chats" ? "active" : ""} onClick={() => setInboxSub("chats")}>实时私聊 · {unreadCount}未读</button>
                    <button className={inboxSub === "crm" ? "active" : ""} onClick={() => setInboxSub("crm")}>客户与联系人库</button>
                  </div>
                )}

                <div className={`pc-body ${isInboxFlush ? "flush" : ""}`}>{renderMainBody()}</div>
              </section>

              {/* Mobile Bottom 5-Tab Bar */}
              {isMobile && (
                <nav className="mb-tabbar mb-only" aria-label="移动端主导航">
                  {([
                    ["overview", "home", "概览", 0],
                    ["tasks", "tasks", "任务", 0],
                    ["inbox", "inbox", "会话", unreadCount],
                    ["matrix", "accounts", "矩阵", riskCount + (psOff ? 1 : 0)],
                    ["me", "user", "我的", 0],
                  ] as const).map(([id, icon, label, badge]) => (
                    <button key={id} className={`mb-tab ${mbTab === id ? "active" : ""}`} onClick={() => switchMbTab(id)}>
                      <Icon name={icon} size={18} />
                      <span>{label}</span>
                      {badge > 0 && <span className="mb-dot">{badge}</span>}
                    </button>
                  ))}
                </nav>
              )}

              {/* Mobile Fullscreen Push IM Chat View */}
              {isMobile && mbOpenChatId && activeConv && (
                <div className="mb-chat-view">
                  <header className="mb-header">
                    <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                      <button className="btn btn-sm btn-ghost" style={{ minWidth: 36, height: 36 }} onClick={() => setMbOpenChatId(null)}><Icon name="back" /></button>
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontWeight: 700, fontSize: 14.5 }}>{activeConv.peer_name}</div>
                        <div className="mono" style={{ fontSize: 10.5, color: "var(--ink-3)" }}>{activeConv.account_handle} · {activeConv.stage}</div>
                      </div>
                    </div>
                    <button
                      className={`btn btn-sm ${activeConv.mode === "human" ? "btn-primary" : ""}`}
                      onClick={() => void apiRequest(`/api/saas/conversations/${activeConv.id}/mode`, { method: "POST", body: JSON.stringify({ mode: activeConv.mode === "ai" ? "human" : "ai" }) }).then(() => loadAll())}
                    >
                      {activeConv.mode === "ai" ? "AI中·接管" : "人工中"}
                    </button>
                  </header>
                  {renderVerificationHeaderBar(activeConv)}
                  {renderRichChatStream(activeConv)}
                  <div className="chat-composer" style={{ paddingBottom: "calc(12px + env(safe-area-inset-bottom, 0px))" }}>
                    {(activeConv.meta as any)?.conv_kind !== "group_verification" && (
                      <div className="quick-chips">
                        <button className="quick-chip" style={{ borderColor: "var(--ai-cyan)", color: "var(--ai-cyan)" }} disabled={aiBusy} onClick={() => void handleAiSuggestReply()}>
                          {aiBusy ? "生成中..." : "AI 建议"}
                        </button>
                        {QUICK_REPLIES.map((q, idx) => (
                          <button key={idx} className="quick-chip" onClick={() => void sendChatMessage(q)}>{q.slice(0, 15)}…</button>
                        ))}
                      </div>
                    )}
                    <div style={{ display: "flex", gap: 8 }}>
                      <label className="btn" style={{ minWidth: 42, height: 42, cursor: "pointer" }}>
                        <Icon name="paperclip" size={16} />
                        <input type="file" hidden disabled={chatUploading} onChange={(e) => { void handleChatAttachment(e.target.files); e.target.value = ""; }} />
                      </label>
                      <input className="input" value={chatInput} onChange={(e) => setChatInput(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") void sendChatMessage(chatInput); }} placeholder={(activeConv.meta as any)?.conv_kind === "group_verification" ? "输入人工验证回复..." : "输入私聊回复..."} />
                      <button className="btn btn-primary" style={{ minWidth: 66, height: 42 }} onClick={() => void sendChatMessage(chatInput)}>发送</button>
                    </div>
                  </div>
                </div>
              )}

              {/* Image Lightbox Modal for crisp verification/chat photo zoom */}
              {lightboxImg && (
                <div className="overlay-backdrop" style={{ zIndex: 1300 }}>
                  <div className="modal-panel" style={{ maxWidth: isMobile ? "96%" : 720, width: "auto" }} onClick={(e) => e.stopPropagation()}>
                    <div className="modal-head">
                      <strong>{lightboxImg.title}</strong>
                      <button type="button" className="btn btn-sm btn-ghost" onClick={() => setLightboxImg(null)}><Icon name="close" /></button>
                    </div>
                    <div className="modal-body" style={{ display: "flex", justifyContent: "center", alignItems: "center", padding: 14 }}>
                      <img src={lightboxImg.url} alt={lightboxImg.title} style={{ maxWidth: "100%", maxHeight: "74vh", borderRadius: 8, objectFit: "contain" }} />
                    </div>
                  </div>
                </div>
              )}

              {/* MODALS / MOBILE BOTTOM SHEETS */}
              {modal === "wizard" && (
                <TaskStudioModal
                  key={`${detailTask?.id || "new"}-${studioPresetTargets?.name || ""}-${wizKind}`}
                  isMobile={isMobile}
                  taskKinds={TASK_KINDS}
                  initialKind={studioPresetTargets?.kind || wizKind}
                  editTask={
                    detailTask ||
                    (studioPresetTargets
                      ? ({
                          id: "",
                          kind: studioPresetTargets.kind,
                          name: studioPresetTargets.name,
                          status: "draft",
                          group_name: accountGroupList[0]?.name || "默认分组",
                          continuous: false,
                          config: { targets: studioPresetTargets.targets, asset_group_message_config: { execution_mode: "one_pass" } },
                          metrics: {},
                          attachment_file_ids: [],
                          updated_at: "",
                        } as TaskItem)
                      : null)
                  }
                  initialTab={studioInitialTab}
                  accountGroups={accountGroupList}
                  accounts={accounts}
                  knowledgeBases={kbs}
                  onClose={() => { setModal(null); setDetailTask(null); setStudioPresetTargets(null); }}
                  onSaved={(saved, warnMsg) => {
                    const wasEdit = Boolean(detailTask?.id);
                    setStudioPresetTargets(null);
                    setDetailTask(saved);
                    if (!wasEdit && saved.status === "running") {
                      setStudioInitialTab(
                        saved.kind === "bulk_invite"
                          ? "runtime"
                          : saved.kind === "group_engagement"
                            ? "opportunities"
                            : "records",
                      );
                    }
                    if (warnMsg) {
                      notify(warnMsg, "warn");
                    } else {
                      notify(
                        wasEdit
                          ? `任务「${saved.name}」配置保存成功`
                          : saved.status === "running"
                            ? `任务「${saved.name}」已保存并启动`
                            : `任务「${saved.name}」保存成功`,
                        "ok",
                      );
                    }
                    void loadAll();
                  }}
                  onToggleTask={(tid) => toggleTask(tid)}
                  onAccountsChanged={() => void loadAll()}
                  onOpenConversation={(convId) => {
                    setModal(null);
                    setDetailTask(null);
                    setStudioPresetTargets(null);
                    setInboxSub("chats");
                    setInboxFilter("all");
                    jumpTo("inbox");
                    setSelectedConvId(convId);
                    if (isMobile) setMbOpenChatId(convId);
                    setChatReplyChannel("auto");
                    void loadAll();
                  }}
                  onCloneConfirmedTask={(cloneKind, cloneName, confirmedTargets) => {
                    setDetailTask(null);
                    setStudioPresetTargets({ kind: cloneKind, name: cloneName, targets: confirmedTargets });
                    setWizKind(cloneKind);
                    setStudioInitialTab("basic");
                  }}
                  notify={notify}
                  askConfirm={askConfirm}
                />
              )}

              {modal === "addAccount" && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head">
                      <strong>接入云端 Telegram 账号</strong>
                      <button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button>
                    </div>
                    <div className="modal-body">
                      <div className="seg-ctrl" style={{ width: "100%", display: "grid", gridTemplateColumns: "1fr 1fr", padding: 3 }}>
                        <button className={accTab === "upload" ? "active" : ""} style={{ height: 32 }} onClick={() => setAccTab("upload")}>上传 .session / TData.zip</button>
                        <button className={accTab === "phone" ? "active" : ""} style={{ height: 32 }} onClick={() => setAccTab("phone")}>手机号在线登录</button>
                      </div>
                      <div>
                        <label className="field-label">分配账号组</label>
                        <select className="select" value={accGroup} onChange={(e) => setAccGroup(e.target.value)}>
                          <option value="默认分组">默认分组</option>
                          {accountGroupList.map((g) => (
                            <option key={g.id} value={g.name}>{g.name}（现有 {g.account_count} 号）</option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="field-label">绑定云端代理节点</label>
                        <select className="select" value={accProxyId} onChange={(e) => setAccProxyId(e.target.value)}>
                          <option value="">暂不绑定（继承组默认）</option>
                          {(ps?.items ?? []).map((p) => <option key={p.id} value={p.id}>{p.is_system ? "[系统] " : ""}{p.name} ({p.latency_ms}ms)</option>)}
                        </select>
                      </div>
                      <div>
                        <label className="field-label">选择 API 接口</label>
                        <select
                          className="select"
                          value={resolveAddApiProfileId()}
                          onChange={(e) => setAccApiProfileId(e.target.value)}
                        >
                          {apiProfiles.map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.is_system ? "[系统] " : ""}{p.name} (API ID: {p.api_id}){p.is_default ? " · 默认" : ""}
                            </option>
                          ))}
                        </select>
                        <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 4 }}>
                          如需添加自定义 API 接口，请前往「API 与风控」页面新增
                        </div>
                      </div>
                      {accTab === "upload" ? (
                        <label className="upload-zone">
                          <Icon name="upload" size={20} />
                          <strong style={{ fontSize: 13 }}>{uploading ? "正在 AES-256 加密上传..." : "选择或拖拽 .session / TData .zip（支持批量多选）"}</strong>
                          <span style={{ fontSize: 11.5, color: "var(--ink-3)" }}>云端端到端 AES-256 加密托管，不留本地明文文件</span>
                          <input type="file" multiple accept=".session,.zip" hidden disabled={uploading} onChange={(e) => { void handleUploadSessions(e.target.files); e.target.value = ""; }} />
                        </label>
                      ) : (
                        <>
                          {loginStep === "phone" && (
                            <>
                              <div><label className="field-label">Telegram 手机号（含国际区号，如 +852...）</label><input className="input mono" value={accPhone} onChange={(e) => setAccPhone(e.target.value)} placeholder="+85291234567" /></div>
                              <div><label className="field-label">备注名称</label><input className="input" value={accName} onChange={(e) => setAccName(e.target.value)} placeholder="例如：HK 客服号 01" /></div>
                            </>
                          )}
                          {loginStep === "code" && (
                            <div>
                              <label className="field-label">请输入 Telegram 发送到 {accPhone} 的登录验证码</label>
                              <input className="input mono" value={loginCode} onChange={(e) => setLoginCode(e.target.value)} placeholder="5 位数字验证码" />
                            </div>
                          )}
                          {loginStep === "password" && (
                            <div>
                              <label className="field-label">该账号已开启两步验证（2FA），请输入云端密码</label>
                              <input className="input" type="password" value={login2fa} onChange={(e) => setLogin2fa(e.target.value)} placeholder="输入 2FA 密码" />
                            </div>
                          )}
                        </>
                      )}
                    </div>
                    <div className="modal-foot">
                      <button className="btn btn-ghost" onClick={() => { setModal(null); setLoginStep("phone"); }}>关闭</button>
                      {accTab === "phone" && loginStep === "phone" && (
                        <button className="btn btn-primary" disabled={loginBusy} onClick={() => void handleStartPhoneLogin()}>
                          {loginBusy ? "正在连接 Telegram..." : "发送真实验证码"}
                        </button>
                      )}
                      {accTab === "phone" && loginStep === "code" && (
                        <button className="btn btn-primary" disabled={loginBusy} onClick={() => void handleSubmitLoginCode()}>
                          {loginBusy ? "校验中..." : "提交验证码登录"}
                        </button>
                      )}
                      {accTab === "phone" && loginStep === "password" && (
                        <button className="btn btn-primary" disabled={loginBusy} onClick={() => void handleSubmitLogin2fa()}>
                          {loginBusy ? "验证中..." : "完成 2FA 登录"}
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {modal === "addProxy" && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head"><strong>新增代理或订阅节点源</strong><button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button></div>
                    <div className="modal-body">
                      <div><label className="field-label">名称</label><input className="input" value={prxName} onChange={(e) => setPrxName(e.target.value)} placeholder="例如：JP-Res-02 静态住宅" /></div>
                      <div>
                        <label className="field-label">协议类型</label>
                        <select className="select" value={prxType} onChange={(e) => setPrxType(e.target.value)}>
                          <option value="SOCKS5">SOCKS5 手动代理</option>
                          <option value="HTTP">HTTP 代理</option>
                          <option value="订阅">订阅节点池</option>
                        </select>
                      </div>
                      <div><label className="field-label">节点地址 / 订阅 URL</label><input className="input mono" value={prxEndpoint} onChange={(e) => setPrxEndpoint(e.target.value)} placeholder={prxType === "订阅" ? "https://your-airport-sub-url" : "host:port"} /></div>
                      {prxType !== "订阅" && (
                        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                          <div><label className="field-label">用户名（可选）</label><input className="input mono" value={prxUser} onChange={(e) => setPrxUser(e.target.value)} /></div>
                          <div><label className="field-label">密码（加密落库，可选）</label><input className="input mono" type="password" value={prxPass} onChange={(e) => setPrxPass(e.target.value)} /></div>
                        </div>
                      )}
                    </div>
                    <div className="modal-foot"><button className="btn btn-ghost" onClick={() => setModal(null)}>取消</button><button className="btn btn-primary" onClick={() => void handleAddProxy()}>保存</button></div>
                  </div>
                </div>
              )}

              {modal === "taskDetail" && detailTask && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head"><strong>任务详情</strong><button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button></div>
                    <div className="modal-body">
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <strong>{detailTask.name}</strong>{renderStatusPill(detailTask.status)}
                      </div>
                      {renderTaskProgress(detailTask)}
                      <div className="card" style={{ background: "var(--surface-2)", display: "grid", gap: 7, fontSize: 12.5 }}>
                        <div style={{ display: "flex", justifyContent: "space-between" }}><span style={{ color: "var(--ink-3)" }}>任务类型</span><span>{kindMeta(detailTask.kind).name}</span></div>
                        <div style={{ display: "flex", justifyContent: "space-between" }}><span style={{ color: "var(--ink-3)" }}>执行账号组</span><span>{detailTask.group_name}</span></div>
                        <div style={{ display: "flex", justifyContent: "space-between" }}><span style={{ color: "var(--ink-3)" }}>云端附件</span><span className="mono">{detailTask.attachment_file_ids.length} 个</span></div>
                      </div>
                    </div>
                    <div className="modal-foot">
                      <button className="btn btn-danger" onClick={() => handleDeleteTask(detailTask)}>删除任务</button>
                      <button className="btn btn-ghost" onClick={() => setModal(null)}>关闭</button>
                      {detailTask.status !== "completed" && (
                        <button className="btn btn-primary" onClick={() => void toggleTask(detailTask.id)}>{detailTask.status === "running" ? "暂停任务" : "立即启动"}</button>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {modal === "newDm" && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head"><strong>发起真实 Telegram 私聊</strong><button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button></div>
                    <div className="modal-body">
                      <div>
                        <label className="field-label">发送账号（需已实时在线）</label>
                        <select className="select" value={newDmAccountId} onChange={(e) => setNewDmAccountId(e.target.value)}>
                          <option value="">自动选择任一实时在线账号</option>
                          {accounts.filter((a) => a.live_connected).map((a) => (
                            <option key={a.id} value={a.id}>{a.display_name} ({a.handle})</option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="field-label">对方用户名或手机号</label>
                        <input className="input mono" value={newDmTarget} onChange={(e) => setNewDmTarget(e.target.value)} placeholder="@username 或 +852..." />
                      </div>
                      <div>
                        <label className="field-label">首条消息内容</label>
                        <textarea className="textarea" value={newDmText} onChange={(e) => setNewDmText(e.target.value)} placeholder="输入要真实发送给对方的消息..." />
                      </div>
                    </div>
                    <div className="modal-foot">
                      <button className="btn btn-ghost" onClick={() => setModal(null)}>取消</button>
                      <button className="btn btn-primary" disabled={newDmBusy} onClick={() => void handleStartNewDm()}>
                        {newDmBusy ? "发送中..." : "真实发送"}
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {modal === "manageGroups" && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" style={{ maxWidth: 470 }} onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head">
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <Icon name="folder" size={16} />
                        <strong>{editGroupId ? "编辑账号分组" : "新建账号分组"}</strong>
                      </div>
                      <button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button>
                    </div>
                    <div className="modal-body">
                      <div>
                        <label className="field-label">分组名称</label>
                        <input
                          className="input"
                          autoFocus
                          value={grpNameInput}
                          onChange={(e) => setGrpNameInput(e.target.value)}
                          onKeyDown={(e) => { if (e.key === "Enter") void handleSaveAccountGroup(); }}
                          placeholder="例如：欧美养号组 / US(7.8)"
                        />
                      </div>
                      <div>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 4 }}>
                          <label className="field-label" style={{ marginBottom: 0 }}>风控策略模板</label>
                          <button
                            type="button"
                            className="btn btn-sm btn-ghost"
                            style={{ height: 22, padding: "0 6px", fontSize: 11 }}
                            onClick={() => { setModal(null); jumpTo("settings"); }}
                          >
                            管理风控模板 →
                          </button>
                        </div>
                        <div className="risk-grid">
                          {(riskTemplates.length > 0
                            ? riskTemplates.map((rt) => ({
                                id: rt.key,
                                label: rt.name,
                                desc: `私聊${rt.dm_hour}/时·${rt.dm_day}/日 · 加群${rt.join_day}/日 · 群发${rt.gmsg_hour}/时`,
                                is_system: rt.is_system,
                                color: rt.color,
                              }))
                            : RISK_POLICIES.map((rp) => ({
                                id: rp.id,
                                label: rp.label,
                                desc: rp.desc,
                                is_system: true,
                                color: "#0F6CBD",
                              }))
                          ).map((rp) => (
                            <button
                              key={rp.id}
                              type="button"
                              className={`risk-opt ${grpRiskInput === rp.id ? "active" : ""}`}
                              onClick={() => setGrpRiskInput(rp.id)}
                            >
                              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", width: "100%", gap: 6 }}>
                                <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                                  <span style={{ width: 4, height: 14, borderRadius: 99, background: rp.color || "#0F6CBD", flexShrink: 0 }} />
                                  <strong style={{ fontSize: 13 }}>{rp.label}</strong>
                                </div>
                                {rp.is_system && <span className="pill brand" style={{ height: 17, fontSize: 10, padding: "0 5px" }}>系统</span>}
                              </div>
                              <span style={{ fontSize: 11, color: "var(--ink-3)" }}>{rp.desc}</span>
                            </button>
                          ))}
                        </div>
                      </div>
                      <div>
                        <label className="field-label">默认代理 / 订阅源（可选）</label>
                        <select className="select" value={grpProxyInput} onChange={(e) => setGrpProxyInput(e.target.value)}>
                          <option value="">不指定默认代理</option>
                          {(ps?.items ?? []).map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.name}（{p.proxy_type}{p.proxy_type === "订阅" ? ` · ${p.nodes_total}节点` : ` · ${p.endpoint}`}）
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="field-label">分组备注（可选）</label>
                        <input className="input" value={grpDescInput} onChange={(e) => setGrpDescInput(e.target.value)} placeholder="例如：7月购入老号段、主攻欧美群发" />
                      </div>
                    </div>
                    <div className="modal-foot">
                      <div>
                        {editGroupId && (() => {
                          const target = accountGroupList.find((x) => x.id === editGroupId);
                          return target ? (
                            <button className="btn btn-sm btn-danger" onClick={() => void handleDeleteAccountGroup(target)}>
                              <Icon name="trash" size={13} />删除此分组
                            </button>
                          ) : null;
                        })()}
                      </div>
                      <div style={{ display: "flex", gap: 8 }}>
                        <button className="btn btn-ghost" onClick={() => setModal(null)}>取消</button>
                        <button className="btn btn-primary" onClick={() => void handleSaveAccountGroup()}>
                          {editGroupId ? "保存修改" : "创建分组"}
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {modal === "batchMoveGroup" && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" style={{ maxWidth: 420 }} onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head">
                      <strong>批量移动分组（已选 {selectedAccIds.length} 号）</strong>
                      <button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button>
                    </div>
                    <div className="modal-body">
                      <div>
                        <label className="field-label">目标账号分组</label>
                        <select className="select" value={moveTargetGroupId} onChange={(e) => setMoveTargetGroupId(e.target.value)}>
                          <option value="">默认分组</option>
                          {accountGroupList.map((g) => <option key={g.id} value={g.id}>{g.name}（现有 {g.account_count} 号）</option>)}
                        </select>
                      </div>
                    </div>
                    <div className="modal-foot">
                      <button className="btn btn-ghost" onClick={() => setModal(null)}>取消</button>
                      <button className="btn btn-primary" disabled={batchBusy} onClick={() => void handleSubmitBatchMoveGroup()}>
                        {batchBusy ? "移动中..." : "确认移动"}
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {modal === "batch2fa" && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" style={{ maxWidth: 440 }} onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head">
                      <strong>批量设置二级密码 2FA（已选 {selectedAccIds.length} 号）</strong>
                      <button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button>
                    </div>
                    <div className="modal-body">
                      <div style={{ fontSize: 12, color: "var(--ink-2)" }}>
                        将调用真实 Telegram 两步验证接口为选中账号统一设置云端密码。若账号此前未设过二级密码，原密码留空即可。
                      </div>
                      <div>
                        <label className="field-label">新二级密码（必填）</label>
                        <input className="input" type="password" value={batch2faNew} onChange={(e) => setBatch2faNew(e.target.value)} placeholder="输入要设置的新 2FA 密码" />
                      </div>
                      <div>
                        <label className="field-label">当前二级密码（如账号已有 2FA 需修改时填写）</label>
                        <input className="input" type="password" value={batch2faCur} onChange={(e) => setBatch2faCur(e.target.value)} placeholder="首次设置留空即可" />
                      </div>
                    </div>
                    <div className="modal-foot">
                      <button className="btn btn-ghost" onClick={() => setModal(null)}>取消</button>
                      <button className="btn btn-primary" disabled={batchBusy} onClick={() => void handleSubmitBatch2fa()}>
                        {batchBusy ? "正在设置..." : "立即批量设置"}
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {modal === "batchProfile" && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" style={{ maxWidth: 520 }} onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head">
                      <strong>批量设置账号资料（已选 {selectedAccIds.length} 号）</strong>
                      <button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button>
                    </div>
                    <div className="modal-body">
                      <div>
                        <label className="field-label">昵称 / First Name 池（每行一个，自动轮换分配；留空不改）</label>
                        <textarea className="textarea" value={profFirstNames} onChange={(e) => setProfFirstNames(e.target.value)} placeholder={"Alice\nEmma\nLucas"} />
                      </div>
                      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                        <div>
                          <label className="field-label">姓氏 Last Name（可选）</label>
                          <input className="input" value={profLastName} onChange={(e) => setProfLastName(e.target.value)} placeholder="留空不修改" />
                        </div>
                        <div>
                          <label className="field-label">用户名前缀（自动加随机后缀，可选）</label>
                          <input className="input mono" value={profUsernamePrefix} onChange={(e) => setProfUsernamePrefix(e.target.value)} placeholder="如 starcore_bd" />
                        </div>
                      </div>
                      <div>
                        <label className="field-label">个人简介 Bio（可选，最多 70 字）</label>
                        <input className="input" maxLength={70} value={profBio} onChange={(e) => setProfBio(e.target.value)} placeholder="例如：Official support & inquiries" />
                      </div>
                      <div>
                        <label className="field-label">云端上传头像池（支持多选，自动轮换分配给选中账号）</label>
                        <label className="upload-zone">
                          <Icon name="upload" size={18} />
                          <span style={{ fontSize: 12.5, fontWeight: 500 }}>{uploading ? "正在上传头像..." : "点击选择 1 张或多张 PNG / JPG / WEBP 头像"}</span>
                          <input type="file" multiple accept=".png,.jpg,.jpeg,.webp" hidden disabled={uploading} onChange={(e) => { void handleUploadBatchAvatars(e.target.files); e.target.value = ""; }} />
                        </label>
                        {profAvatars.length > 0 && (
                          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 7 }}>
                            {profAvatars.map((u) => <span key={u.id} className="pill brand">{u.original_name}</span>)}
                          </div>
                        )}
                      </div>
                    </div>
                    <div className="modal-foot">
                      <button className="btn btn-ghost" onClick={() => setModal(null)}>取消</button>
                      <button className="btn btn-primary" disabled={batchBusy} onClick={() => void handleSubmitBatchProfile()}>
                        {batchBusy ? "正在修改资料..." : "执行批量修改"}
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {modal === "batchResult" && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" style={{ maxWidth: 540 }} onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head">
                      <strong>{batchResultTitle}</strong>
                      <button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button>
                    </div>
                    <div className="modal-body" style={{ gap: 6 }}>
                      {batchResults.map((r) => (
                        <div key={r.account_id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: "8px 10px", borderRadius: 8, background: "var(--surface-2)", fontSize: 12 }}>
                          <span className="mono" style={{ fontWeight: 600 }}>{r.phone || r.account_id.slice(0, 8)}</span>
                          <span style={{ color: r.ok ? "var(--ok)" : "var(--danger)", textAlign: "right" }}>{r.message}</span>
                        </div>
                      ))}
                    </div>
                    <div className="modal-foot">
                      <span style={{ fontSize: 11.5, color: "var(--ink-3)" }}>详细记录已同步写入运行日志</span>
                      <button className="btn btn-primary" onClick={() => setModal(null)}>知道了</button>
                    </div>
                  </div>
                </div>
              )}

              {/* PC Floating Right-Click Context Menu for Single Account */}
              {ctxMenu && (
                <div
                  className="ctx-menu"
                  style={{ left: ctxMenu.x, top: ctxMenu.y }}
                  onClick={(e) => e.stopPropagation()}
                >
                  <div className="ctx-menu-head">
                    <strong>{ctxMenu.account.display_name}</strong>
                    <span className="mono">{ctxMenu.account.phone}</span>
                  </div>
                  <button className="batch-menu-item" onClick={() => void runSingleAccountAction(ctxMenu.account, "validate")}><span>验证</span><Icon name="shield" size={14} /></button>
                  <button className="batch-menu-item" onClick={() => void runSingleAccountAction(ctxMenu.account, "harden")}><span>加固 Session</span><Icon name="zap" size={14} /></button>
                  <button className="batch-menu-item" onClick={() => void runSingleAccountAction(ctxMenu.account, "joinedGroups")}><span>查看群资产 ({ctxMenu.account.joined_group_count})</span><Icon name="groups" size={14} /></button>
                  <div className="batch-menu-sep" />
                  <button className="batch-menu-item" onClick={() => void runSingleAccountAction(ctxMenu.account, "edit")}><span>编辑</span><Icon name="edit" size={14} /></button>
                  <button className="batch-menu-item" onClick={() => void runSingleAccountAction(ctxMenu.account, "set2fa")}><span>设置二级密码</span><Icon name="key" size={14} /></button>
                  <button className="batch-menu-item" onClick={() => void runSingleAccountAction(ctxMenu.account, "devices")}><span>查看登录设备</span><Icon name="phone" size={14} /></button>
                  <button className="batch-menu-item" onClick={() => void runSingleAccountAction(ctxMenu.account, "profile")}><span>修改资料</span><Icon name="user" size={14} /></button>
                  <button className="batch-menu-item" onClick={() => void runSingleAccountAction(ctxMenu.account, "persona")}><span>群组互动人设</span><Icon name="spark" size={14} /></button>
                  <div className="batch-menu-sep" />
                  <button className="batch-menu-item danger" onClick={() => void runSingleAccountAction(ctxMenu.account, "delete")}><span>删除账号</span><Icon name="trash" size={14} /></button>
                </div>
              )}

              {/* Mobile Native Bottom Action Sheet for Single Account */}
              {modal === "accActions" && activeAcc && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head">
                      <div>
                        <strong>{activeAcc.display_name}</strong>
                        <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{activeAcc.phone} · {activeAcc.group_name}</div>
                      </div>
                      <button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button>
                    </div>
                    <div className="modal-body" style={{ gap: 7 }}>
                      <button className="sheet-action-btn" onClick={() => void runSingleAccountAction(activeAcc, "validate")}><span>验证账号会话</span><Icon name="shield" size={16} /></button>
                      <button className="sheet-action-btn" onClick={() => void runSingleAccountAction(activeAcc, "harden")}><span>加固 Session（踢其他设备）</span><Icon name="zap" size={16} /></button>
                      <button className="sheet-action-btn" onClick={() => void runSingleAccountAction(activeAcc, "joinedGroups")}><span>查看群资产 ({activeAcc.joined_group_count})</span><Icon name="groups" size={16} /></button>
                      <button className="sheet-action-btn" onClick={() => void runSingleAccountAction(activeAcc, "edit")}><span>编辑账号配置</span><Icon name="edit" size={16} /></button>
                      <button className="sheet-action-btn" onClick={() => void runSingleAccountAction(activeAcc, "set2fa")}><span>设置二级密码 (2FA)</span><Icon name="key" size={16} /></button>
                      <button className="sheet-action-btn" onClick={() => void runSingleAccountAction(activeAcc, "devices")}><span>查看登录设备</span><Icon name="phone" size={16} /></button>
                      <button className="sheet-action-btn" onClick={() => void runSingleAccountAction(activeAcc, "profile")}><span>修改 Telegram 资料</span><Icon name="user" size={16} /></button>
                      <button className="sheet-action-btn" onClick={() => void runSingleAccountAction(activeAcc, "persona")}><span>群组互动人设</span><Icon name="spark" size={16} /></button>
                      <button className="sheet-action-btn danger" onClick={() => void runSingleAccountAction(activeAcc, "delete")}><span>删除账号</span><Icon name="trash" size={16} /></button>
                    </div>
                  </div>
                </div>
              )}

              {/* Modal 1: 查看群资产 */}
              {modal === "accJoinedGroups" && activeAcc && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" style={{ maxWidth: 640 }} onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head">
                      <div>
                        <strong>{activeAcc.display_name} · 已加入群资产</strong>
                        <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{activeAcc.phone} · 共 {accJoinedGroups.length} 条记录</div>
                      </div>
                      <div style={{ display: "flex", gap: 6 }}>
                        <button
                          className="btn btn-sm btn-primary"
                          disabled={accModalBusy}
                          onClick={() => {
                            setAccModalBusy(true);
                            void apiRequest(`/api/saas/accounts/${activeAcc.id}/sync`, { method: "POST" })
                              .then(() => apiRequest<{ items: AccountJoinedGroupItem[] }>(`/api/saas/accounts/${activeAcc.id}/joined-groups`))
                              .then((r) => { setAccJoinedGroups(r.items || []); notify("已同步最新群资产", "ok"); void loadAll(); })
                              .catch((e) => notify(e instanceof Error ? e.message : "同步失败（请先上线账号）", "danger"))
                              .finally(() => setAccModalBusy(false));
                          }}
                        >
                          {accModalBusy ? "同步中..." : "同步最新群"}
                        </button>
                        <button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button>
                      </div>
                    </div>
                    <div className="modal-body" style={{ gap: 8 }}>
                      <input className="input input-sm" value={accJoinedSearch} onChange={(e) => setAccJoinedSearch(e.target.value)} placeholder="搜索群名称或链接..." />
                      {accModalBusy && accJoinedGroups.length === 0 ? (
                        <div style={{ padding: 26, textAlign: "center", color: "var(--ink-3)" }}>加载中...</div>
                      ) : accJoinedGroups.length === 0 ? (
                        <div style={{ padding: 26, textAlign: "center", color: "var(--ink-3)" }}>暂无已同步的群资产记录，账号上线后点右上角「同步最新群」即可拉取</div>
                      ) : (
                        <div style={{ display: "grid", gap: 6 }}>
                          {accJoinedGroups
                            .filter((g) => !accJoinedSearch.trim() || g.title.toLowerCase().includes(accJoinedSearch.toLowerCase()) || g.link.toLowerCase().includes(accJoinedSearch.toLowerCase()))
                            .map((g) => (
                              <div key={g.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: "8px 10px", borderRadius: 8, background: "var(--surface-2)" }}>
                                <div style={{ minWidth: 0 }}>
                                  <div style={{ fontWeight: 600, fontSize: 13, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{g.title}</div>
                                  <div className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>{g.link || g.tg_chat_id} · {g.member_count.toLocaleString()} 人</div>
                                </div>
                                <span className={`pill ${g.permission === "可发言" ? "ok" : "warn"}`} style={{ flexShrink: 0 }}>{g.permission}</span>
                              </div>
                            ))}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* Modal 2: 编辑账号 */}
              {modal === "editAccount" && activeAcc && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head"><strong>编辑账号 · {activeAcc.phone}</strong><button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button></div>
                    <div className="modal-body">
                      <div>
                        <label className="field-label">备注名称</label>
                        <input className="input" value={editAccName} onChange={(e) => setEditAccName(e.target.value)} />
                      </div>
                      <div>
                        <label className="field-label">所属分组</label>
                        <select className="select" value={editAccGroupId} onChange={(e) => setEditAccGroupId(e.target.value)}>
                          <option value="">默认分组</option>
                          {accountGroupList.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
                        </select>
                      </div>
                      <div>
                        <label className="field-label">绑定代理节点</label>
                        <select className="select" value={editAccProxyVal} onChange={(e) => setEditAccProxyVal(e.target.value)}>
                          <option value="">{ps && ps.nodes_total > 0 ? "未绑定（需绑定后方可上线）" : "直连 / 无代理"}</option>
                          {(ps?.items ?? []).map((p) => {
                            const sysTag = p.is_system ? "[系统] " : "";
                            return p.proxy_type === "订阅" && (p.sub_nodes?.length ?? 0) > 0 ? (
                              <optgroup key={p.id} label={`${sysTag}${p.name}（${p.sub_nodes?.length} 节点）`}>
                                <option value={p.id}>{sysTag}{p.short_name} · 自动选健康节点</option>
                                {(p.sub_nodes ?? []).map((sn, idx) => (
                                  <option key={sn.node_key || idx} value={`${p.id}::${sn.node_key}`}>
                                    {sysTag}{p.short_name} / {sn.name}{p.is_system ? "" : ` · ${sn.server}:${sn.port}`}
                                  </option>
                                ))}
                              </optgroup>
                            ) : (
                              <option key={p.id} value={p.id}>{sysTag}{p.name}{p.is_system ? "" : ` · ${p.endpoint}`}</option>
                            );
                          })}
                        </select>
                      </div>
                      <div>
                        <label className="field-label">API 接口</label>
                        <select
                          className="select"
                          value={editAccApiProfileId}
                          onChange={(e) => setEditAccApiProfileId(e.target.value)}
                        >
                          {!editAccApiProfileId && (
                            <option value="">当前接口（API ID: {activeAcc.api_id || 2040}）</option>
                          )}
                          {apiProfiles.map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.is_system ? "[系统] " : ""}{p.name} (API ID: {p.api_id}){p.is_default ? " · 默认" : ""}
                            </option>
                          ))}
                        </select>
                        <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 4 }}>
                          如需添加自定义 API 接口，请前往「API 与风控」页面新增
                        </div>
                      </div>
                      <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, cursor: "pointer" }}>
                        <input className="chk" type="checkbox" checked={editAccNotif} onChange={(e) => setEditAccNotif(e.target.checked)} />
                        开启接收私聊消息通知与自动回复（铃铛开关）
                      </label>
                    </div>
                    <div className="modal-foot">
                      <button className="btn btn-ghost" onClick={() => setModal(null)}>取消</button>
                      <button className="btn btn-primary" disabled={accModalBusy} onClick={() => void handleSaveEditAccount()}>{accModalBusy ? "保存中..." : "保存"}</button>
                    </div>
                  </div>
                </div>
              )}

              {/* Modal 3: 单个账号设置二级密码 */}
              {modal === "single2fa" && activeAcc && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" style={{ maxWidth: 430 }} onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head"><strong>设置二级密码 · {activeAcc.phone}</strong><button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button></div>
                    <div className="modal-body">
                      <div><label className="field-label">新二级密码（2FA）</label><input className="input" type="password" value={single2faNew} onChange={(e) => setSingle2faNew(e.target.value)} placeholder="输入新密码" /></div>
                      <div><label className="field-label">当前二级密码（首次设置留空）</label><input className="input" type="password" value={single2faCur} onChange={(e) => setSingle2faCur(e.target.value)} placeholder="留空表示首次开启" /></div>
                    </div>
                    <div className="modal-foot">
                      <button className="btn btn-ghost" onClick={() => setModal(null)}>取消</button>
                      <button className="btn btn-primary" disabled={accModalBusy} onClick={() => void handleSubmitSingle2fa()}>{accModalBusy ? "提交中..." : "立即设置"}</button>
                    </div>
                  </div>
                </div>
              )}

              {/* Modal 4: 查看登录设备（含逐台踢出 & 一键加固） */}
              {modal === "loginDevices" && activeAcc && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" style={{ maxWidth: 600 }} onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head">
                      <div>
                        <strong>登录设备列表 · {activeAcc.phone}</strong>
                        <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>实时拉取 Telegram 活跃授权会话，可单独踢出或一键加固</div>
                      </div>
                      <button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button>
                    </div>
                    <div className="modal-body" style={{ gap: 8 }}>
                      {accModalBusy && loginDevices.length === 0 ? (
                        <div style={{ padding: 28, textAlign: "center", color: "var(--ink-3)" }}>正在通过代理连接 Telegram 读取在线设备...</div>
                      ) : loginDevices.length === 0 ? (
                        <div style={{ padding: 28, textAlign: "center", color: "var(--ink-3)" }}>未获取到设备列表，请确认代理可用且账号会话有效</div>
                      ) : (
                        loginDevices.map((d) => (
                          <div key={d.hash} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, padding: "10px 12px", borderRadius: 10, background: "var(--surface-2)", border: d.current ? "1px solid var(--brand)" : "1px solid var(--border)" }}>
                            <div style={{ minWidth: 0 }}>
                              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                                <strong style={{ fontSize: 13 }}>{d.device_model || d.app_name || "未知设备"}</strong>
                                {d.current && <span className="pill ok">当前云端设备</span>}
                                <span className="pill">{d.app_name} {d.app_version}</span>
                              </div>
                              <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 3 }}>
                                {d.platform} {d.system_version} · IP {d.ip} ({d.country || "未知地区"})
                              </div>
                              {d.date_active && <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 2 }}>最近活跃：{d.date_active.slice(0, 16).replace("T", " ")}</div>}
                            </div>
                            {!d.current && (
                              <button className="btn btn-sm btn-danger" disabled={accModalBusy} onClick={() => handleKickLoginDevice(d)}>踢出</button>
                            )}
                          </div>
                        ))
                      )}
                    </div>
                    <div className="modal-foot">
                      <button className="btn btn-sm btn-danger" disabled={accModalBusy} onClick={() => void runSingleAccountAction(activeAcc, "harden")}>一键踢出全部其他设备</button>
                      <button className="btn" onClick={() => setModal(null)}>关闭</button>
                    </div>
                  </div>
                </div>
              )}

              {/* Modal 5: 修改单个账号资料（实时读取 + 云端上传头像） */}
              {modal === "editProfile" && activeAcc && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head"><strong>修改 Telegram 资料 · {activeAcc.phone}</strong><button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button></div>
                    <div className="modal-body">
                      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                        <div><label className="field-label">名 (First Name)</label><input className="input" value={sProfFirst} onChange={(e) => setSProfFirst(e.target.value)} /></div>
                        <div><label className="field-label">姓 (Last Name)</label><input className="input" value={sProfLast} onChange={(e) => setSProfLast(e.target.value)} /></div>
                      </div>
                      <div><label className="field-label">用户名 (Username，不含 @)</label><input className="input mono" value={sProfUser} onChange={(e) => setSProfUser(e.target.value)} placeholder="留空不修改" /></div>
                      <div><label className="field-label">个人简介 Bio（最多 70 字）</label><textarea className="textarea" maxLength={70} value={sProfBio} onChange={(e) => setSProfBio(e.target.value)} /></div>
                      <div>
                        <label className="field-label">更换头像（云端上传图片）</label>
                        <label className="upload-zone">
                          <Icon name="upload" size={18} />
                          <span style={{ fontSize: 12.5 }}>{sProfAvatar ? `已选头像：${sProfAvatar.original_name}` : "点击上传新头像 (.png / .jpg / .webp)"}</span>
                          <input
                            type="file"
                            accept=".png,.jpg,.jpeg,.webp"
                            hidden
                            onChange={(e) => {
                              const fs = e.target.files;
                              if (fs?.length) {
                                void uploadGeneralFiles("avatar", fs).then(([u]) => { setSProfAvatar(u); notify("头像已上传，点保存同步到 Telegram", "ok"); }).catch((err) => notify(err.message, "danger"));
                              }
                              e.target.value = "";
                            }}
                          />
                        </label>
                      </div>
                    </div>
                    <div className="modal-foot">
                      <button className="btn btn-ghost" onClick={() => setModal(null)}>取消</button>
                      <button className="btn btn-primary" disabled={accModalBusy} onClick={() => void handleSaveSingleProfile()}>{accModalBusy ? "同步中..." : "同步到 Telegram"}</button>
                    </div>
                  </div>
                </div>
              )}

              {/* Modal 6: 群组互动人设编辑器 */}
              {modal === "editPersona" && activeAcc && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" style={{ maxWidth: 580 }} onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head">
                      <div>
                        <strong>群组互动人设 · {activeAcc.display_name}</strong>
                        <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{activeAcc.phone} · 供 AI 群组互动与私聊续聊自动读取</div>
                      </div>
                      <button className="btn btn-sm btn-ghost" onClick={() => setModal(null)}><Icon name="close" /></button>
                    </div>
                    <div className="modal-body">
                      <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr", gap: 8 }}>
                        <div><label className="field-label">人设昵称</label><input className="input" value={personaDraft.nickname || ""} onChange={(e) => setPersonaDraft({ ...personaDraft, nickname: e.target.value })} placeholder="例如：阿凯 / Sophia" /></div>
                        <div><label className="field-label">职业 / 身份角色</label><input className="input" value={personaDraft.occupation || ""} onChange={(e) => setPersonaDraft({ ...personaDraft, occupation: e.target.value })} placeholder="例如：跨境物流顾问" /></div>
                      </div>
                      <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr", gap: 8 }}>
                        <div><label className="field-label">语气风格</label><input className="input" value={personaDraft.tone || ""} onChange={(e) => setPersonaDraft({ ...personaDraft, tone: e.target.value })} placeholder="自然、克制、像真实老群友" /></div>
                        <div><label className="field-label">说话习惯 / 口头禅</label><input className="input" value={personaDraft.speaking_style || ""} onChange={(e) => setPersonaDraft({ ...personaDraft, speaking_style: e.target.value })} placeholder="简短口语化、少用官话" /></div>
                      </div>
                      <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr", gap: 8 }}>
                        <div><label className="field-label">擅长领域</label><input className="input" value={personaDraft.expertise || ""} onChange={(e) => setPersonaDraft({ ...personaDraft, expertise: e.target.value })} placeholder="海外仓、独立站收款、AI 工具" /></div>
                        <div><label className="field-label">回复长度 / Emoji 频率</label><input className="input" value={personaDraft.reply_length || ""} onChange={(e) => setPersonaDraft({ ...personaDraft, reply_length: e.target.value })} placeholder="1-2 句简短回复" /></div>
                      </div>
                      <div><label className="field-label">身份背景与核心定位</label><textarea className="textarea" value={personaDraft.identity_text || ""} onChange={(e) => setPersonaDraft({ ...personaDraft, identity_text: e.target.value })} placeholder="描述该账号在群里的真实背景和人设定位..." /></div>
                      <div><label className="field-label">回复规则与引导方式</label><textarea className="textarea" value={personaDraft.response_rules || ""} onChange={(e) => setPersonaDraft({ ...personaDraft, response_rules: e.target.value })} placeholder="先解答问题再顺带引导私聊，避免硬广..." /></div>
                      <div><label className="field-label">禁止内容 / 避坑红线</label><input className="input" value={personaDraft.prohibited_content || ""} onChange={(e) => setPersonaDraft({ ...personaDraft, prohibited_content: e.target.value })} placeholder="不发外链、不承认自己是机器人" /></div>
                    </div>
                    <div className="modal-foot">
                      <button className="btn btn-ghost" onClick={() => setModal(null)}>取消</button>
                      <button className="btn btn-primary" disabled={accModalBusy} onClick={() => void handleSavePersona()}>{accModalBusy ? "保存中..." : "保存人设"}</button>
                    </div>
                  </div>
                </div>
              )}

              {modal === "cmdk" && (
                <div className="overlay-backdrop">
                  <div className="modal-panel" style={{ maxWidth: 440 }} onClick={(e) => e.stopPropagation()}>
                    <div className="modal-head"><strong>快速命令面板 (⌘K)</strong><span className="kbd">ESC</span></div>
                    <div className="modal-body" style={{ gap: 5, padding: 10 }}>
                      <button className="nav-item" onClick={() => openWizard()}><Icon name="plus" size={14} />新建云端自动化任务</button>
                      <button className="nav-item" onClick={() => { setModal(null); setAccTab("upload"); setModal("addAccount"); }}><Icon name="upload" size={14} />上传 .session / TData 接入账号</button>
                      <button className="nav-item" onClick={() => { setModal(null); jumpTo("proxies"); }}><Icon name="proxy" size={14} />查看代理与节点工作状态</button>
                      <button className="nav-item" onClick={() => { setModal(null); void handleProxyAction("test"); }}><Icon name="zap" size={14} />一键批量测速代理节点</button>
                      <button className="nav-item" onClick={() => { setModal(null); jumpTo("inbox"); }}><Icon name="inbox" size={14} />进入实时私聊接管</button>
                    </div>
                  </div>
                </div>
              )}

              {confirmDlg && (
                <div className="overlay-backdrop" style={{ zIndex: 120 }}>
                  <div className="modal-panel" style={{ maxWidth: 420 }} onClick={(e) => e.stopPropagation()}>
                    <div className="sheet-handle" />
                    <div className="modal-head">
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <span
                          style={{
                            width: 28,
                            height: 28,
                            borderRadius: 8,
                            display: "inline-flex",
                            alignItems: "center",
                            justifyContent: "center",
                            background: confirmDlg.tone === "warn" ? "var(--warn-tint, rgba(245,158,11,0.14))" : "var(--danger-tint)",
                            color: confirmDlg.tone === "warn" ? "var(--warn)" : "var(--danger)",
                          }}
                        >
                          <Icon name="alert" size={16} />
                        </span>
                        <strong>{confirmDlg.title}</strong>
                      </div>
                      <button className="btn btn-sm btn-ghost" disabled={confirmBusy} onClick={() => setConfirmDlg(null)}>
                        <Icon name="close" />
                      </button>
                    </div>
                    <div className="modal-body" style={{ gap: 8 }}>
                      <div style={{ fontSize: 13.5, fontWeight: 500, color: "var(--ink-1)" }}>{confirmDlg.message}</div>
                      {confirmDlg.detail && (
                        <div style={{ fontSize: 12, color: "var(--ink-2)", background: "var(--surface-2)", padding: "9px 11px", borderRadius: 8, lineHeight: 1.55 }}>
                          {confirmDlg.detail}
                        </div>
                      )}
                    </div>
                    <div className="modal-foot">
                      <button className="btn btn-ghost" disabled={confirmBusy} onClick={() => setConfirmDlg(null)}>取消</button>
                      <button
                        className="btn btn-danger"
                        disabled={confirmBusy}
                        onClick={() => {
                          setConfirmBusy(true);
                          void Promise.resolve(confirmDlg.onConfirm())
                            .catch((err) => notify(err instanceof Error ? err.message : "操作失败", "danger"))
                            .finally(() => {
                              setConfirmBusy(false);
                              setConfirmDlg(null);
                            });
                        }}
                      >
                        {confirmBusy ? "执行中..." : confirmDlg.confirmLabel || "确认执行"}
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {toast && <div className="toast-bar">{toast.text}</div>}
            </div>
            );
}
