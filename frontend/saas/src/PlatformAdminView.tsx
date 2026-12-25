import React, { useCallback, useEffect, useState } from "react";
import {
  apiRequest,
  enterSupportSessionTokens,
  type AdminAuditItem,
  type AdminInviteItem,
  type AdminOverviewResponse,
  type AdminPlanItem,
  type AdminSystemAiConfigResponse,
  type AdminSystemProxyItem,
  type AdminTenantItem,
  type AdminUserItem,
} from "./api";
import type { ConfirmDialogOptions } from "./GroupsManagerView";
import { ApiAndRiskPanel } from "./ApiAndRiskPanel";
import { AdminSystemGroupsPanel } from "./AdminSystemGroupsPanel";
import {
  AdminAgentsTab,
  AdminCommerceTab,
  AdminHealthMonitorBlock,
  AdminOpsTab,
} from "./AdminCommercePanels";

interface PlatformAdminViewProps {
  isMobile: boolean;
  notify: (msg: string, tone?: "ok" | "warn" | "danger") => void;
  askConfirm: (opts: ConfirmDialogOptions) => void;
  onEnterSupportMode: () => Promise<void>;
}

type AdminTab =
  | "overview"
  | "commerce"
  | "agents"
  | "users"
  | "tenants"
  | "proxies"
  | "ai"
  | "groups"
  | "api_risk"
  | "plans"
  | "ops"
  | "audit";

export const PlatformAdminView: React.FC<PlatformAdminViewProps> = ({
  isMobile,
  notify,
  askConfirm,
  onEnterSupportMode,
}) => {
  const [tab, setTab] = useState<AdminTab>("overview");
  const [loading, setLoading] = useState(false);

  // Data
  const [overview, setOverview] = useState<AdminOverviewResponse | null>(null);
  const [users, setUsers] = useState<AdminUserItem[]>([]);
  const [userSearch, setUserSearch] = useState("");
  const [userStatus, setUserStatus] = useState("all");
  const [tenants, setTenants] = useState<AdminTenantItem[]>([]);
  const [tenantSearch, setTenantSearch] = useState("");
  const [tenantPlanFilter, setTenantPlanFilter] = useState("all");
  const [plans, setPlans] = useState<AdminPlanItem[]>([]);
  const [invites, setInvites] = useState<AdminInviteItem[]>([]);
  const [audits, setAudits] = useState<AdminAuditItem[]>([]);
  const [sysProxies, setSysProxies] = useState<AdminSystemProxyItem[]>([]);
  const [tenantProxies, setTenantProxies] = useState<AdminSystemProxyItem[]>([]);
  const [expandedSysProxyId, setExpandedSysProxyId] = useState<string | null>(null);
  const [sysProxyBusyId, setSysProxyBusyId] = useState<string | null>(null);
  const [sysNodeBusyKey, setSysNodeBusyKey] = useState<string | null>(null);
  const [sysProxyModalOpen, setSysProxyModalOpen] = useState(false);
  const [editingSysProxy, setEditingSysProxy] = useState<AdminSystemProxyItem | null>(null);
  const [spName, setSpName] = useState("");
  const [spType, setSpType] = useState<"订阅" | "SOCKS5" | "HTTP">("订阅");
  const [spEndpoint, setSpEndpoint] = useState("");
  const [spUser, setSpUser] = useState("");
  const [spPass, setSpPass] = useState("");
  const [spEnabled, setSpEnabled] = useState(true);
  const [spAllowedPlans, setSpAllowedPlans] = useState<string[]>([]);
  const [spSaving, setSpSaving] = useState(false);

  // System proxy background auto-probe config & live status
  const [probeEnabled, setProbeEnabled] = useState(true);
  const [probeIntervalMin, setProbeIntervalMin] = useState(30);
  const [probeSaving, setProbeSaving] = useState(false);
  const [probeTriggering, setProbeTriggering] = useState(false);
  const [probeStatus, setProbeStatus] = useState<{
    in_progress: boolean;
    last_run_at: string;
    next_run_at: string;
    last_summary: string;
    last_error: string;
    last_tested_count: number;
  } | null>(null);

  // Platform Settings state
  const [regMode, setRegMode] = useState<"open" | "invite_only" | "admin_only">("open");
  const [defPlan, setDefPlan] = useState("pro");
  const [trialDays, setTrialDays] = useState(14);
  const [annEnabled, setAnnEnabled] = useState(false);
  const [annText, setAnnText] = useState("");
  const [annTone, setAnnTone] = useState<"info" | "warn" | "ok">("info");
  const [settingsSaving, setSettingsSaving] = useState(false);

  // Modals
  const [createUserOpen, setCreateUserOpen] = useState(false);
  const [cuEmail, setCuEmail] = useState("");
  const [cuPwd, setCuPwd] = useState("");
  const [cuName, setCuName] = useState("");
  const [cuWsName, setCuWsName] = useState("");
  const [cuPlan, setCuPlan] = useState("pro");
  const [cuDays, setCuDays] = useState(30);
  const [cuSuper, setCuSuper] = useState(false);

  const [resetPwdUser, setResetPwdUser] = useState<AdminUserItem | null>(null);
  const [resetPwdVal, setResetPwdVal] = useState("");

  const [createWsOpen, setCreateWsOpen] = useState(false);
  const [cwName, setCwName] = useState("");
  const [cwOwnerEmail, setCwOwnerEmail] = useState("");
  const [cwPlan, setCwPlan] = useState("team");
  const [cwDays, setCwDays] = useState(30);

  const [editTenant, setEditTenant] = useState<AdminTenantItem | null>(null);
  const [etPlan, setEtPlan] = useState("pro");
  const [etSubStatus, setEtSubStatus] = useState("active");
  const [etExtendDays, setEtExtendDays] = useState(0);
  const [etOvAccounts, setEtOvAccounts] = useState("");
  const [etOvMembers, setEtOvMembers] = useState("");
  const [etOvTasks, setEtOvTasks] = useState("");
  const [etOvSubs, setEtOvSubs] = useState("");
  const [etOvNodes, setEtOvNodes] = useState("");
  const [etOvTokens, setEtOvTokens] = useState("");
  const [etResetAiTokens, setEtResetAiTokens] = useState(false);

  // System Built-in AI Config state
  const [sysAiData, setSysAiData] = useState<AdminSystemAiConfigResponse | null>(null);
  const [sysAiEnabled, setSysAiEnabled] = useState(false);
  const [sysAiDisplayName, setSysAiDisplayName] = useState("星核云内置 AI");
  const [sysAiProvider, setSysAiProvider] = useState("deepseek");
  const [sysAiBaseUrl, setSysAiBaseUrl] = useState("https://api.deepseek.com/v1");
  const [sysAiModel, setSysAiModel] = useState("deepseek-chat");
  const [sysAiKey, setSysAiKey] = useState("");
  const [sysAiAllowedPlans, setSysAiAllowedPlans] = useState<string[]>([]);
  const [sysAiSaving, setSysAiSaving] = useState(false);
  const [sysAiTesting, setSysAiTesting] = useState(false);

  const [editPlan, setEditPlan] = useState<AdminPlanItem | null>(null);

  const [genInvOpen, setGenInvOpen] = useState(false);
  const [giPlan, setGiPlan] = useState("pro");
  const [giDays, setGiDays] = useState(30);
  const [giMaxUses, setGiMaxUses] = useState(1);
  const [giExpDays, setGiExpDays] = useState(30);
  const [giCount, setGiCount] = useState(1);
  const [giNote, setGiNote] = useState("");

  const loadTab = useCallback(async () => {
    setLoading(true);
    try {
      if (tab === "overview") {
        const res = await apiRequest<AdminOverviewResponse>("/api/saas/admin/overview");
        setOverview(res);
      } else if (tab === "commerce") {
        const [pRes, tRes] = await Promise.all([
          apiRequest<{ items: AdminPlanItem[] }>("/api/saas/admin/plans"),
          apiRequest<{ items: AdminTenantItem[] }>("/api/saas/admin/tenants"),
        ]);
        setPlans(pRes.items || []);
        setTenants(tRes.items || []);
      } else if (tab === "users") {
        const qs = new URLSearchParams();
        if (userSearch.trim()) qs.set("q", userSearch.trim());
        if (userStatus !== "all") qs.set("status", userStatus);
        const res = await apiRequest<{ items: AdminUserItem[] }>(`/api/saas/admin/users?${qs.toString()}`);
        setUsers(res.items || []);
      } else if (tab === "tenants") {
        const qs = new URLSearchParams();
        if (tenantSearch.trim()) qs.set("q", tenantSearch.trim());
        if (tenantPlanFilter !== "all") qs.set("plan_code", tenantPlanFilter);
        const res = await apiRequest<{ items: AdminTenantItem[] }>(`/api/saas/admin/tenants?${qs.toString()}`);
        setTenants(res.items || []);
      } else if (tab === "proxies") {
        const res = await apiRequest<{
          items: AdminSystemProxyItem[];
          tenant_proxies: AdminSystemProxyItem[];
          probe_config?: { enabled: boolean; interval_minutes: number };
          probe_status?: {
            in_progress: boolean;
            last_run_at: string;
            next_run_at: string;
            last_summary: string;
            last_error: string;
            last_tested_count: number;
          };
        }>("/api/saas/admin/system-proxies");
        setSysProxies(res.items || []);
        setTenantProxies(res.tenant_proxies || []);
        if (res.probe_config) {
          setProbeEnabled(Boolean(res.probe_config.enabled));
          setProbeIntervalMin(Number(res.probe_config.interval_minutes) || 30);
        }
        if (res.probe_status) {
          setProbeStatus(res.probe_status);
        }
      } else if (tab === "ai") {
        const res = await apiRequest<AdminSystemAiConfigResponse>("/api/saas/admin/ai/config");
        setSysAiData(res);
        setSysAiEnabled(Boolean(res.config.enabled));
        setSysAiDisplayName(res.config.display_name || "星核云内置 AI");
        setSysAiProvider(res.config.provider || "deepseek");
        setSysAiBaseUrl(res.config.base_url || "");
        setSysAiModel(res.config.model || "");
        setSysAiAllowedPlans(Array.isArray(res.config.allowed_plans) ? res.config.allowed_plans : []);
        setSysAiKey("");
      } else if (tab === "plans") {
        const [pRes, sRes, iRes] = await Promise.all([
          apiRequest<{ items: AdminPlanItem[] }>("/api/saas/admin/plans"),
          apiRequest<{
            registration: { mode: "open" | "invite_only" | "admin_only"; default_plan_code: string; trial_days: number };
            announcement: { enabled: boolean; text: string; tone: "info" | "warn" | "ok" };
          }>("/api/saas/admin/settings"),
          apiRequest<{ items: AdminInviteItem[] }>("/api/saas/admin/invites"),
        ]);
        setPlans(pRes.items || []);
        setInvites(iRes.items || []);
        setRegMode(sRes.registration?.mode || "open");
        setDefPlan(sRes.registration?.default_plan_code || "pro");
        setTrialDays(sRes.registration?.trial_days || 14);
        setAnnEnabled(Boolean(sRes.announcement?.enabled));
        setAnnText(sRes.announcement?.text || "");
        setAnnTone(sRes.announcement?.tone || "info");
      } else if (tab === "audit") {
        const res = await apiRequest<{ items: AdminAuditItem[] }>("/api/saas/admin/audit-logs?limit=150");
        setAudits(res.items || []);
      }
    } catch (e) {
      notify((e as Error).message || "加载平台管理数据失败", "danger");
    } finally {
      setLoading(false);
    }
  }, [notify, tab, tenantPlanFilter, tenantSearch, userSearch, userStatus]);

  useEffect(() => {
    void loadTab();
  }, [loadTab]);

  // Auto-refresh while background system proxy probe is in progress
  useEffect(() => {
    if (tab !== "proxies" || !probeStatus?.in_progress) return;
    const t = window.setInterval(() => {
      void loadTab();
    }, 4000);
    return () => window.clearInterval(t);
  }, [tab, probeStatus?.in_progress, loadTab]);

  const copyText = (txt: string, msg = "已复制") => {
    void navigator.clipboard?.writeText(txt).then(() => notify(`${msg}：${txt}`, "ok")).catch(() => notify(txt, "ok"));
  };

  // --- User Actions ---
  const handleCreateUser = async () => {
    if (!cuEmail.trim() || cuPwd.length < 8) {
      notify("请填写有效邮箱及至少 8 位密码", "warn");
      return;
    }
    try {
      await apiRequest("/api/saas/admin/users", {
        method: "POST",
        body: JSON.stringify({
          email: cuEmail.trim(),
          password: cuPwd,
          display_name: cuName.trim(),
          workspace_name: cuWsName.trim(),
          plan_code: cuPlan,
          trial_days: cuDays,
          is_superadmin: cuSuper,
        }),
      });
      setCreateUserOpen(false);
      setCuEmail("");
      setCuPwd("");
      setCuName("");
      setCuWsName("");
      setCuSuper(false);
      notify("已成功开户并创建工作空间", "ok");
      await loadTab();
    } catch (e) {
      notify((e as Error).message, "danger");
    }
  };

  const handleToggleUserActive = (u: AdminUserItem) => {
    const banning = u.is_active;
    askConfirm({
      title: banning ? "确认封禁该用户账号" : "确认恢复启用该用户",
      message: banning
        ? `确定封禁用户「${u.email}」吗？封禁后将立即吊销其登录凭证并禁止访问。`
        : `确定恢复启用用户「${u.email}」吗？`,
      confirmLabel: banning ? "确认封禁" : "恢复启用",
      tone: banning ? "danger" : "warn",
      onConfirm: async () => {
        await apiRequest(`/api/saas/admin/users/${u.id}`, {
          method: "PATCH",
          body: JSON.stringify({ is_active: !u.is_active, disabled_reason: banning ? "管理员后台封禁" : "" }),
        });
        notify(banning ? `已封禁 ${u.email}` : `已恢复 ${u.email}`, "ok");
        await loadTab();
      },
    });
  };

  const handleToggleSuperadmin = (u: AdminUserItem) => {
    askConfirm({
      title: u.is_superadmin ? "确认撤销平台超管权限" : "确认授予平台超管权限",
      message: u.is_superadmin
        ? `确定撤销「${u.email}」的平台超级管理员权限吗？`
        : `确定授予「${u.email}」平台超级管理员权限？授予后其将拥有全局管理权限。`,
      confirmLabel: u.is_superadmin ? "撤销超管" : "授予超管",
      onConfirm: async () => {
        await apiRequest(`/api/saas/admin/users/${u.id}`, {
          method: "PATCH",
          body: JSON.stringify({ is_superadmin: !u.is_superadmin }),
        });
        notify("已更新超管权限", "ok");
        await loadTab();
      },
    });
  };

  const handleResetPassword = async () => {
    if (!resetPwdUser || resetPwdVal.length < 8) {
      notify("新密码至少 8 位", "warn");
      return;
    }
    try {
      await apiRequest(`/api/saas/admin/users/${resetPwdUser.id}`, {
        method: "PATCH",
        body: JSON.stringify({ new_password: resetPwdVal }),
      });
      setResetPwdUser(null);
      setResetPwdVal("");
      notify("已重置密码并吊销旧登录态", "ok");
    } catch (e) {
      notify((e as Error).message, "danger");
    }
  };

  // --- Tenant Actions ---
  const openEditTenant = (t: AdminTenantItem) => {
    setEditTenant(t);
    setEtPlan(t.plan_code);
    setEtSubStatus(t.sub_status || "active");
    setEtExtendDays(0);
    setEtOvAccounts(t.quota_overrides?.max_accounts ? String(t.quota_overrides.max_accounts) : "");
    setEtOvMembers(t.quota_overrides?.max_members ? String(t.quota_overrides.max_members) : "");
    setEtOvTasks(t.quota_overrides?.max_running_tasks ? String(t.quota_overrides.max_running_tasks) : "");
    setEtOvSubs(t.quota_overrides?.max_proxy_subs ? String(t.quota_overrides.max_proxy_subs) : "");
    setEtOvNodes(t.quota_overrides?.max_proxy_nodes ? String(t.quota_overrides.max_proxy_nodes) : "");
    setEtOvTokens(t.quota_overrides?.monthly_ai_tokens ? String(t.quota_overrides.monthly_ai_tokens) : "");
    setEtResetAiTokens(false);
  };

  const handleSaveTenant = async () => {
    if (!editTenant) return;
    const ov: Record<string, number> = {};
    if (etOvAccounts.trim()) ov.max_accounts = Number(etOvAccounts);
    if (etOvMembers.trim()) ov.max_members = Number(etOvMembers);
    if (etOvTasks.trim()) ov.max_running_tasks = Number(etOvTasks);
    if (etOvSubs.trim()) ov.max_proxy_subs = Number(etOvSubs);
    if (etOvNodes.trim()) ov.max_proxy_nodes = Number(etOvNodes);
    if (etOvTokens.trim()) ov.monthly_ai_tokens = Number(etOvTokens);
    try {
      await apiRequest(`/api/saas/admin/tenants/${editTenant.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          plan_code: etPlan,
          sub_status: etSubStatus,
          extend_days: etExtendDays || 0,
          quota_overrides: ov,
          reset_ai_tokens: etResetAiTokens || undefined,
        }),
      });
      setEditTenant(null);
      notify("租户套餐与配额覆盖已生效", "ok");
      await loadTab();
    } catch (e) {
      notify((e as Error).message, "danger");
    }
  };

  const handleToggleTenantSuspend = (t: AdminTenantItem) => {
    const suspending = t.status !== "suspended";
    askConfirm({
      title: suspending ? "确认冻结工作空间" : "确认解冻工作空间",
      message: suspending
        ? `确定冻结「${t.name}」吗？冻结后将立刻停止该空间全部任务与代理，成员无法登录使用。`
        : `确定解冻并恢复「${t.name}」的正常使用吗？`,
      confirmLabel: suspending ? "确认冻结" : "确认解冻",
      tone: suspending ? "danger" : "warn",
      onConfirm: async () => {
        await apiRequest(`/api/saas/admin/tenants/${t.id}`, {
          method: "PATCH",
          body: JSON.stringify({ status: suspending ? "suspended" : "active", suspended_reason: suspending ? "平台后台冻结" : "" }),
        });
        notify(suspending ? "已冻结工作空间" : "已恢复工作空间", "ok");
        await loadTab();
      },
    });
  };

  const handleEmergencyStop = (t: AdminTenantItem) => {
    askConfirm({
      title: "确认紧急停止租户任务",
      message: `确定紧急停止「${t.name}」的所有运行中任务、在线 Telegram 连接和代理路由吗？`,
      detail: "不会删除客户数据，但会向该客户的运行日志写入通知。",
      confirmLabel: "立即急停",
      onConfirm: async () => {
        const res = await apiRequest<{ message: string }>(`/api/saas/admin/tenants/${t.id}/emergency-stop`, { method: "POST" });
        notify(res.message || "已执行急停", "ok");
        await loadTab();
      },
    });
  };

  const handleEnterSupport = async (t: AdminTenantItem) => {
    if (!t.active_support_grant) {
      notify("客户尚未开启临时技术支持授权，无法进入", "warn");
      return;
    }
    try {
      const res = await apiRequest<{ support_access_token: string; tenant_name: string; mode: string }>(
        "/api/saas/admin/support/enter",
        { method: "POST", body: JSON.stringify({ tenant_id: t.id }) },
      );
      enterSupportSessionTokens(res.support_access_token);
      notify(`已凭客户授权进入「${res.tenant_name}」（${res.mode === "readonly" ? "只读排障" : "协助模式"}）`, "ok");
      await onEnterSupportMode();
    } catch (e) {
      notify((e as Error).message, "danger");
    }
  };

  const handleCreateTenantForVip = async () => {
    if (!cwName.trim() || !cwOwnerEmail.trim()) {
      notify("请填写空间名称与已注册拥有者邮箱", "warn");
      return;
    }
    try {
      await apiRequest("/api/saas/admin/tenants", {
        method: "POST",
        body: JSON.stringify({ name: cwName.trim(), owner_email: cwOwnerEmail.trim(), plan_code: cwPlan, trial_days: cwDays }),
      });
      setCreateWsOpen(false);
      setCwName("");
      setCwOwnerEmail("");
      notify("已为该客户新开独立工作空间", "ok");
      await loadTab();
    } catch (e) {
      notify((e as Error).message, "danger");
    }
  };

  // --- Platform Settings, Plans & Invites ---
  const handleSavePlatformSettings = async () => {
    setSettingsSaving(true);
    try {
      await apiRequest("/api/saas/admin/settings", {
        method: "PUT",
        body: JSON.stringify({
          registration_mode: regMode,
          default_plan_code: defPlan,
          trial_days: trialDays,
          announcement_enabled: annEnabled,
          announcement_text: annText,
          announcement_tone: annTone,
        }),
      });
      notify("平台注册策略与全局公告已保存并立即生效", "ok");
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setSettingsSaving(false);
    }
  };

  const handleSavePlan = async () => {
    if (!editPlan) return;
    try {
      await apiRequest(`/api/saas/admin/plans/${editPlan.code}`, {
        method: "PUT",
        body: JSON.stringify(editPlan),
      });
      setEditPlan(null);
      notify("套餐配额模板已更新", "ok");
      await loadTab();
    } catch (e) {
      notify((e as Error).message, "danger");
    }
  };

  const handleGenerateInvites = async () => {
    try {
      const res = await apiRequest<{ items: Array<{ code: string }> }>("/api/saas/admin/invites", {
        method: "POST",
        body: JSON.stringify({
          plan_code: giPlan,
          grant_days: giDays,
          max_uses: giMaxUses,
          expire_days: giExpDays,
          count: giCount,
          note: giNote.trim(),
        }),
      });
      setGenInvOpen(false);
      setGiNote("");
      const codes = (res.items || []).map((x) => x.code).join("\n");
      copyText(codes, `已生成 ${res.items?.length || 0} 枚平台邀请码并复制`);
      await loadTab();
    } catch (e) {
      notify((e as Error).message, "danger");
    }
  };

  const handleRevokeAdminInvite = (inv: AdminInviteItem) => {
    askConfirm({
      title: "确认作废平台邀请码",
      message: `确定作废邀请码 ${inv.code} 吗？`,
      confirmLabel: "作废",
      onConfirm: async () => {
        await apiRequest(`/api/saas/admin/invites/${inv.id}`, { method: "DELETE" });
        notify("已作废邀请码", "ok");
        await loadTab();
      },
    });
  };

  // --- System Proxies CRUD ---
  const openCreateSysProxy = () => {
    setEditingSysProxy(null);
    setSpName("");
    setSpType("订阅");
    setSpEndpoint("");
    setSpUser("");
    setSpPass("");
    setSpEnabled(true);
    setSpAllowedPlans([]);
    setSysProxyModalOpen(true);
  };

  const openEditSysProxy = (p: AdminSystemProxyItem) => {
    setEditingSysProxy(p);
    setSpName(p.name);
    setSpType((p.proxy_type === "SOCKS5" || p.proxy_type === "HTTP" ? p.proxy_type : "订阅") as "订阅" | "SOCKS5" | "HTTP");
    setSpEndpoint(p.endpoint);
    setSpUser(p.username || "");
    setSpPass("");
    setSpEnabled(p.enabled);
    setSpAllowedPlans(Array.isArray(p.allowed_plans) ? [...p.allowed_plans] : []);
    setSysProxyModalOpen(true);
  };

  const handleSaveSysProxy = async () => {
    if (!spName.trim() || !spEndpoint.trim()) {
      notify("请填写名称和订阅链接 / 代理地址", "warn");
      return;
    }
    setSpSaving(true);
    try {
      if (editingSysProxy) {
        const payload: Record<string, unknown> = {
          name: spName.trim(),
          proxy_type: spType,
          endpoint: spEndpoint.trim(),
          username: spUser.trim(),
          enabled: spEnabled,
          allowed_plans: spAllowedPlans,
        };
        if (spPass) payload.password = spPass;
        await apiRequest(`/api/saas/admin/system-proxies/${editingSysProxy.id}`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        });
        notify("系统代理/订阅配置已更新", "ok");
      } else {
        await apiRequest("/api/saas/admin/system-proxies", {
          method: "POST",
          body: JSON.stringify({
            name: spName.trim(),
            proxy_type: spType,
            endpoint: spEndpoint.trim(),
            username: spUser.trim(),
            password: spPass,
            enabled: spEnabled,
            allowed_plans: spAllowedPlans,
          }),
        });
        notify("已添加系统自带代理/订阅，所有租户可直接使用", "ok");
      }
      setSysProxyModalOpen(false);
      await loadTab();
    } catch (e) {
      notify((e as Error).message || "保存失败", "danger");
    } finally {
      setSpSaving(false);
    }
  };

  const handleToggleSysProxyFlag = async (p: AdminSystemProxyItem, patch: { enabled?: boolean; is_system?: boolean }, okMsg: string) => {
    setSysProxyBusyId(p.id);
    try {
      await apiRequest(`/api/saas/admin/system-proxies/${p.id}`, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      notify(okMsg, "ok");
      await loadTab();
    } catch (e) {
      notify((e as Error).message || "操作失败", "danger");
    } finally {
      setSysProxyBusyId(null);
    }
  };

  const handleRefreshSysProxy = async (p: AdminSystemProxyItem) => {
    setSysProxyBusyId(`refresh:${p.id}`);
    try {
      await apiRequest(`/api/saas/admin/system-proxies/${p.id}/refresh`, { method: "POST" });
      notify(`系统订阅「${p.name}」节点已刷新`, "ok");
      await loadTab();
    } catch (e) {
      notify((e as Error).message || "刷新失败", "danger");
    } finally {
      setSysProxyBusyId(null);
    }
  };

  const handleTestSysProxy = async (p: AdminSystemProxyItem) => {
    setSysProxyBusyId(`test:${p.id}`);
    try {
      const res = await apiRequest<{ message?: string; nodes_online?: number; nodes_total?: number }>(
        `/api/saas/admin/system-proxies/${p.id}/test`,
        { method: "POST" },
      );
      notify(res.message || `测速完成：${res.nodes_online ?? 0}/${res.nodes_total ?? 0} 在线`, "ok");
      await loadTab();
    } catch (e) {
      notify((e as Error).message || "测速失败", "danger");
    } finally {
      setSysProxyBusyId(null);
    }
  };

  const handleTestSysProxyNode = async (proxyId: string, nodeKey: string) => {
    const k = `${proxyId}::${nodeKey}`;
    setSysNodeBusyKey(k);
    try {
      const res = await apiRequest<{ ok?: boolean; latency_ms?: number; handshake_ms?: number; message?: string }>(
        `/api/saas/admin/system-proxies/${proxyId}/nodes/test`,
        { method: "POST", body: JSON.stringify({ node_key: nodeKey }) },
      );
      const hsTxt = (res.handshake_ms ?? 0) > 0 ? `（握手 ${res.handshake_ms}ms）` : "";
      notify(res.ok ? `节点测速成功：通信 ${res.latency_ms}ms${hsTxt}` : `节点不可用：${res.message || "超时"}`, res.ok ? "ok" : "warn");
      await loadTab();
    } catch (e) {
      notify((e as Error).message || "节点测速失败", "danger");
    } finally {
      setSysNodeBusyKey(null);
    }
  };

  const handleDeleteSysProxy = (p: AdminSystemProxyItem) => {
    askConfirm({
      title: "确认删除系统自带代理 / 订阅",
      message: `确定永久删除系统代理「${p.name}」吗？`,
      detail: p.bound_accounts > 0 ? `当前全站共有 ${p.bound_accounts} 个账号绑定了此代理，删除后这些账号将被解绑。` : "删除后所有租户将无法继续使用此线路。",
      confirmLabel: "确认删除",
      tone: "danger",
      onConfirm: async () => {
        await apiRequest(`/api/saas/admin/system-proxies/${p.id}`, { method: "DELETE" });
        notify(`已删除系统代理「${p.name}」`, "ok");
        await loadTab();
      },
    });
  };

  const handleSaveProbeConfig = async (nextEnabled = probeEnabled, nextInterval = probeIntervalMin) => {
    const cleanMin = Math.max(5, Math.min(1440, Math.trunc(Number(nextInterval) || 30)));
    setProbeSaving(true);
    try {
      const res = await apiRequest<{
        probe_config: { enabled: boolean; interval_minutes: number };
        probe_status: {
          in_progress: boolean;
          last_run_at: string;
          next_run_at: string;
          last_summary: string;
          last_error: string;
          last_tested_count: number;
        };
      }>("/api/saas/admin/system-proxies/probe-config", {
        method: "PUT",
        body: JSON.stringify({ enabled: nextEnabled, interval_minutes: cleanMin }),
      });
      setProbeEnabled(Boolean(res.probe_config.enabled));
      setProbeIntervalMin(Number(res.probe_config.interval_minutes));
      setProbeStatus(res.probe_status);
      notify(
        res.probe_config.enabled
          ? `已开启系统节点后台轮询测速（每 ${res.probe_config.interval_minutes} 分钟一轮）`
          : "已关闭系统节点后台自动轮询测速",
        "ok",
      );
    } catch (e) {
      notify((e as Error).message || "保存轮询策略失败", "danger");
    } finally {
      setProbeSaving(false);
    }
  };

  const handleTriggerProbeNow = async () => {
    setProbeTriggering(true);
    try {
      const res = await apiRequest<{
        started: boolean;
        message: string;
        status: {
          in_progress: boolean;
          last_run_at: string;
          next_run_at: string;
          last_summary: string;
          last_error: string;
          last_tested_count: number;
        };
      }>("/api/saas/admin/system-proxies/probe-now", { method: "POST" });
      if (res.status) setProbeStatus({ ...res.status, in_progress: res.started ? true : res.status.in_progress });
      notify(res.message || "已触发后台全量测速", res.started ? "ok" : "warn");
      window.setTimeout(() => void loadTab(), 1500);
    } catch (e) {
      notify((e as Error).message || "触发测速失败", "danger");
    } finally {
      setProbeTriggering(false);
    }
  };

  const handleSaveSysAi = async (clearKey = false) => {
    setSysAiSaving(true);
    try {
      await apiRequest("/api/saas/admin/ai/config", {
        method: "PUT",
        body: JSON.stringify({
          enabled: sysAiEnabled,
          display_name: sysAiDisplayName.trim() || "星核云内置 AI",
          provider: sysAiProvider,
          base_url: sysAiBaseUrl.trim(),
          model: sysAiModel.trim(),
          api_key: clearKey ? null : (sysAiKey.trim() || null),
          clear_api_key: clearKey,
          allowed_plans: sysAiAllowedPlans,
        }),
      });
      setSysAiKey("");
      notify(clearKey ? "已清空系统自带 AI 密钥" : "系统自带 AI 配置已保存并生效", "ok");
      await loadTab();
    } catch (e) {
      notify((e as Error).message || "保存系统 AI 配置失败", "danger");
    } finally {
      setSysAiSaving(false);
    }
  };

  const handleTestSysAi = async () => {
    setSysAiTesting(true);
    try {
      const res = await apiRequest<{ ok: boolean; model: string; reply: string; tokens: number }>(
        "/api/saas/admin/ai/test",
        { method: "POST" },
      );
      notify(`系统 AI 连通成功 (${res.model} · ${res.tokens} tokens)：${res.reply}`, "ok");
    } catch (e) {
      notify((e as Error).message || "系统 AI 连通测试失败", "danger");
    } finally {
      setSysAiTesting(false);
    }
  };

  const fmtIsoLocal = (iso: string) => {
    if (!iso) return "--";
    const d = new Date(/[zZ]$|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);
    if (Number.isNaN(d.getTime())) return iso.slice(0, 19).replace("T", " ");
    return `${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
  };

  return (
    <div style={{ display: "grid", gap: 12 }}>
      {/* Top Admin Sub-Navigation */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 8,
          flexWrap: isMobile ? "nowrap" : "wrap",
          minWidth: 0,
          maxWidth: "100%",
        }}
      >
        <div
          className={isMobile ? "admin-tab-rail" : undefined}
          style={
            isMobile
              ? { display: "flex", gap: 6, flexWrap: "nowrap", overflowX: "auto", flex: 1, minWidth: 0, paddingBottom: 2 }
              : { display: "flex", gap: 6, flexWrap: "wrap", minWidth: 0 }
          }
        >
          {([
            ["overview", "全局大盘"],
            ["commerce", "卡密与订单"],
            ["agents", "代理与提现"],
            ["users", "用户管理"],
            ["tenants", "租户与配额"],
            ["proxies", "系统代理与节点"],
            ["ai", "系统 AI 模型"],
            ["groups", "系统群库"],
            ["api_risk", "API 与风控模板"],
            ["plans", "套餐与注册策略"],
            ["ops", "公告与运维"],
            ["audit", "审计日志"],
          ] as const).map(([id, label]) => (
            <button
              key={id}
              className={`btn btn-sm ${tab === id ? "btn-primary" : ""}`}
              style={isMobile ? { flexShrink: 0, whiteSpace: "nowrap" } : undefined}
              onClick={(e) => {
                setTab(id);
                if (isMobile) {
                  e.currentTarget.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
                }
              }}
            >
              {label}
            </button>
          ))}
        </div>
        <button
          className="btn btn-sm"
          style={{ flexShrink: 0, whiteSpace: "nowrap" }}
          disabled={loading}
          onClick={() => void loadTab()}
        >
          {loading ? "刷新中..." : isMobile ? "刷新" : "刷新数据"}
        </button>
      </div>

      {/* TAB 1: OVERVIEW */}
      {tab === "overview" && overview && (
        <div style={{ display: "grid", gap: 12 }}>
          <div style={{ display: "grid", gap: 10, gridTemplateColumns: isMobile ? "repeat(2, 1fr)" : "repeat(4, 1fr)" }}>
            <div className="kpi-card">
              <div className="kpi-top"><span>平台注册用户</span><span className="pill ok">活跃 {overview.kpis.active_users}</span></div>
              <div className="kpi-val mono">{overview.kpis.users_total}</div>
              <div className="kpi-sub">超级管理员 {overview.kpis.superadmins_total} 人</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-top"><span>工作空间 / 租户</span>{overview.kpis.suspended_tenants > 0 && <span className="pill danger">冻结 {overview.kpis.suspended_tenants}</span>}</div>
              <div className="kpi-val mono">{overview.kpis.tenants_total}</div>
              <div className="kpi-sub">有效排障授权：{overview.kpis.active_support_grants} 个</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-top"><span>全站 TG 账号 / 任务</span><span className="pill brand">在线 {overview.kpis.live_tg_accounts}</span></div>
              <div className="kpi-val mono">{overview.kpis.accounts_total}</div>
              <div className="kpi-sub">运行中任务 {overview.kpis.running_tasks} · 活跃代理路由 {overview.kpis.active_proxy_routes}</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-top"><span>累计 AI Token 消耗</span></div>
              <div className="kpi-val mono">{overview.kpis.ai_tokens_total.toLocaleString()}</div>
              <div className="kpi-sub">全站多租户汇总</div>
            </div>
          </div>

          <div className="card" style={{ display: "grid", gap: 8 }}>
            <strong>套餐分布</strong>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              {Object.entries(overview.plan_distribution || {}).map(([code, cnt]) => (
                <div key={code} style={{ padding: "8px 14px", borderRadius: 8, background: "var(--surface-2)", border: "1px solid var(--border)" }}>
                  <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{code.toUpperCase()}</div>
                  <div className="mono" style={{ fontSize: 18, fontWeight: 700 }}>{cnt} 空间</div>
                </div>
              ))}
            </div>
          </div>

          <AdminHealthMonitorBlock
            isMobile={isMobile}
            notify={notify}
            onEmergencyStop={(tenantId, tenantName) => {
              askConfirm({
                title: "一键急停大户任务（熔断保护）",
                message: `确定立即暂停「${tenantName}」下的全部运行中任务吗？`,
                confirmLabel: "立即急停",
                tone: "danger",
                onConfirm: async () => {
                  const res = await apiRequest<{ stopped_tasks: number }>(`/api/saas/admin/tenants/${tenantId}/emergency-stop`, { method: "POST" });
                  notify(`已急停「${tenantName}」共 ${res.stopped_tasks} 个任务`, "ok");
                  await loadTab();
                },
              });
            }}
          />
        </div>
      )}

      {/* TAB: COMMERCE (LICENSE CARDS & FINANCE ORDERS) */}
      {tab === "commerce" && (
        <AdminCommerceTab isMobile={isMobile} plans={plans} tenants={tenants} notify={notify} />
      )}

      {/* TAB: DUAL-MODE AGENTS & WITHDRAWALS */}
      {tab === "agents" && (
        <AdminAgentsTab isMobile={isMobile} notify={notify} />
      )}

      {/* TAB: OPS (ANNOUNCEMENTS, SUPPORT CONTACT, EXPIRY SWEEP) */}
      {tab === "ops" && (
        <AdminOpsTab isMobile={isMobile} notify={notify} />
      )}

      {/* TAB 2: USERS */}
      {tab === "users" && (
        <div style={{ display: "grid", gap: 10 }}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
            <div style={{ display: "flex", gap: 6, flex: 1, minWidth: 220, flexWrap: "wrap" }}>
              <input className="input input-sm" style={{ flex: 1, minWidth: 180 }} value={userSearch} onChange={(e) => setUserSearch(e.target.value)} placeholder="搜索邮箱或昵称..." />
              <select className="select select-sm" style={{ width: 116 }} value={userStatus} onChange={(e) => setUserStatus(e.target.value)}>
                <option value="all">全部用户</option>
                <option value="active">正常启用</option>
                <option value="disabled">已封禁</option>
                <option value="superadmin">仅超管</option>
              </select>
            </div>
            <button className="btn btn-sm btn-primary" onClick={() => setCreateUserOpen(true)}>+ 手动开户</button>
          </div>

          <div className="mb-card-list">
            {users.map((u) => (
              <div key={u.id} className="mb-item-card" style={{ flexDirection: isMobile ? "column" : "row", alignItems: isMobile ? "stretch" : "center", justifyContent: "space-between", gap: 10 }}>
                <div style={{ minWidth: 0 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    <strong>{u.display_name}</strong>
                    <span className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>{u.email}</span>
                    {u.is_superadmin && <span className="pill brand" style={{ height: 19 }}>平台超管</span>}
                    <span className={`pill ${u.is_active ? "ok" : "danger"}`} style={{ height: 19 }}>
                      {u.is_active ? "正常" : "已封禁"}
                    </span>
                  </div>
                  <div style={{ fontSize: 11.5, color: "var(--ink-2)", marginTop: 4, display: "flex", gap: 6, flexWrap: "wrap" }}>
                    {u.workspaces.map((w) => (
                      <span key={w.tenant_id} className="pill" style={{ height: 19, fontSize: 10.5 }}>
                        {w.tenant_name} ({w.role})
                      </span>
                    ))}
                    <span className="mono" style={{ color: "var(--ink-3)" }}>
                      最近登录：{u.last_login_at ? u.last_login_at.slice(0, 16).replace("T", " ") : "从未"}
                    </span>
                  </div>
                </div>
                <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                  <button className="btn btn-sm" onClick={() => { setResetPwdUser(u); setResetPwdVal(""); }}>重置密码</button>
                  <button className="btn btn-sm" onClick={() => handleToggleSuperadmin(u)}>
                    {u.is_superadmin ? "撤销超管" : "设为超管"}
                  </button>
                  <button className={`btn btn-sm ${u.is_active ? "btn-danger" : "btn-primary"}`} onClick={() => handleToggleUserActive(u)}>
                    {u.is_active ? "封禁" : "启用"}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* TAB 3: TENANTS & QUOTAS & CONSENTED SUPPORT ACCESS */}
      {tab === "tenants" && (
        <div style={{ display: "grid", gap: 10 }}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
            <div style={{ display: "flex", gap: 6, flex: 1, minWidth: 220, flexWrap: "wrap" }}>
              <input className="input input-sm" style={{ flex: 1, minWidth: 180 }} value={tenantSearch} onChange={(e) => setTenantSearch(e.target.value)} placeholder="搜索工作空间名称..." />
              <select className="select select-sm" style={{ width: 116 }} value={tenantPlanFilter} onChange={(e) => setTenantPlanFilter(e.target.value)}>
                <option value="all">全部套餐</option>
                <option value="free">体验版</option>
                <option value="pro">PRO 专业版</option>
                <option value="team">TEAM 团队版</option>
              </select>
            </div>
            <button className="btn btn-sm btn-primary" onClick={() => setCreateWsOpen(true)}>+ 为大客户新开空间</button>
          </div>

          <div className="mb-card-list">
            {tenants.map((t) => {
              const hasGrant = Boolean(t.active_support_grant);
              const hasOverrides = Object.keys(t.quota_overrides || {}).length > 0;
              return (
                <div key={t.id} className="mb-item-card" style={{ gap: 9 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8, flexWrap: "wrap" }}>
                    <div>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                        <strong style={{ fontSize: 14 }}>{t.name}</strong>
                        <span className="pill brand" style={{ height: 19 }}>{t.plan_name}</span>
                        <span className={`pill ${t.status === "suspended" ? "danger" : "ok"}`} style={{ height: 19 }}>
                          {t.status === "suspended" ? "已冻结" : "正常"}
                        </span>
                        {hasOverrides && <span className="pill ai" style={{ height: 19 }}>自定义提额</span>}
                        {hasGrant && (
                          <span className="pill warn" style={{ height: 19 }}>
                            已授权排障 ({t.active_support_grant?.mode === "readonly" ? "只读" : "协助"})
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: 12, color: "var(--ink-3)", marginTop: 3 }}>
                        拥有者：<span className="mono">{t.owner_email}</span> · 到期：{t.current_period_end ? t.current_period_end.slice(0, 10) : "-"}
                      </div>
                    </div>

                    <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                      <button className="btn btn-sm btn-primary" onClick={() => openEditTenant(t)}>
                        改套餐 / 提额
                      </button>
                      <button
                        className={`btn btn-sm ${hasGrant ? "" : "btn-ghost"}`}
                        disabled={!hasGrant}
                        style={hasGrant ? { borderColor: "var(--warn)", color: "var(--warn)" } : undefined}
                        title={
                          hasGrant
                            ? `客户已授权（${t.active_support_grant?.reason || "点击进入排障"}）`
                            : "客户未开启技术支持临时授权，不可进入"
                        }
                        onClick={() => void handleEnterSupport(t)}
                      >
                        {hasGrant ? "进入排障" : "🔒 未授权排障"}
                      </button>
                      <button className="btn btn-sm" onClick={() => handleEmergencyStop(t)}>急停任务</button>
                      <button className={`btn btn-sm ${t.status === "suspended" ? "" : "btn-danger"}`} onClick={() => handleToggleTenantSuspend(t)}>
                        {t.status === "suspended" ? "解冻" : "冻结"}
                      </button>
                    </div>
                  </div>

                  <div style={{ display: "flex", gap: 10, flexWrap: "wrap", fontSize: 11.5, color: "var(--ink-2)", padding: "7px 10px", borderRadius: 8, background: "var(--surface-2)" }}>
                    <span className="mono">账号 {t.usage.accounts}/{t.quotas.max_accounts}</span>
                    <span className="mono">成员席位 {t.usage.members}/{t.quotas.max_members}</span>
                    <span className="mono">运行任务 {t.usage.running_tasks}/{t.quotas.max_running_tasks}</span>
                    <span className="mono">订阅 {t.usage.proxy_subs}/{t.quotas.max_proxy_subs}</span>
                    <span className="mono">节点 {t.usage.proxy_nodes}/{t.quotas.max_proxy_nodes}</span>
                    <span className="mono">AI {t.ai_tokens_used.toLocaleString()}/{t.quotas.monthly_ai_tokens.toLocaleString()}</span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* TAB 4: PLANS, REGISTRATION POLICY & PLATFORM INVITES */}
      {tab === "plans" && (
        <div style={{ display: "grid", gap: 14 }}>
          {/* Registration Mode & Announcement */}
          <div className="card" style={{ display: "grid", gap: 11 }}>
            <strong>用户注册模式与全站公告（保存即刻生效）</strong>
            <div style={{ display: "grid", gap: 8, gridTemplateColumns: isMobile ? "1fr" : "repeat(3, 1fr)" }}>
              {([
                ["open", "开放自由注册", "任何用户可自主注册并获得默认体验套餐；也兼容填写邀请码"],
                ["invite_only", "仅邀请码注册", "注册页强制校验有效平台邀请码或团队邀请码"],
                ["admin_only", "关闭公开注册", "隐藏自主注册，仅支持平台超管在后台手动开户"],
              ] as const).map(([m, title, desc]) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => setRegMode(m)}
                  style={{
                    textAlign: "left",
                    padding: "10px 12px",
                    borderRadius: 10,
                    border: regMode === m ? "1.5px solid var(--brand)" : "1px solid var(--border)",
                    background: regMode === m ? "var(--brand-tint)" : "var(--surface-2)",
                  }}
                >
                  <strong style={{ fontSize: 13, color: regMode === m ? "var(--brand)" : "var(--ink)" }}>{title}</strong>
                  <div style={{ fontSize: 11.5, color: "var(--ink-2)", marginTop: 3 }}>{desc}</div>
                </button>
              ))}
            </div>

            <div style={{ display: "grid", gap: 9, gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr" }}>
              <div>
                <label className="field-label">自由注册默认赠送套餐</label>
                <select className="select" value={defPlan} onChange={(e) => setDefPlan(e.target.value)}>
                  {plans.map((p) => (
                    <option key={p.code} value={p.code}>{p.name} ({p.code})</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="field-label">默认试用有效天数</label>
                <input className="input mono" type="number" min={1} max={365} value={trialDays} onChange={(e) => setTrialDays(Number(e.target.value) || 14)} />
              </div>
            </div>

            <div style={{ paddingTop: 8, borderTop: "1px solid var(--border)", display: "grid", gap: 8 }}>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 7, fontSize: 13, cursor: "pointer" }}>
                <input type="checkbox" checked={annEnabled} onChange={(e) => setAnnEnabled(e.target.checked)} />
                <strong>开启全站顶部公告横幅</strong>
              </label>
              <div style={{ display: "grid", gap: 8, gridTemplateColumns: isMobile ? "1fr" : "1fr 120px" }}>
                <input className="input" value={annText} onChange={(e) => setAnnText(e.target.value)} placeholder="例如：今晚 23:00 进行例行维护升级，预计 5 分钟..." />
                <select className="select" value={annTone} onChange={(e) => setAnnTone(e.target.value as "info" | "warn" | "ok")}>
                  <option value="info">蓝色通知</option>
                  <option value="warn">橙色预警</option>
                  <option value="ok">绿色喜讯</option>
                </select>
              </div>
            </div>

            <div style={{ display: "flex", justifyContent: "flex-end" }}>
              <button className="btn btn-primary" disabled={settingsSaving} onClick={() => void handleSavePlatformSettings()}>
                {settingsSaving ? "保存中..." : "保存平台策略"}
              </button>
            </div>
          </div>

          {/* Plans Quota Templates */}
          <div className="card" style={{ display: "grid", gap: 10 }}>
            <strong>套餐模板配额管理（含成员席位上限 `max_members`）</strong>
            <div style={{ display: "grid", gap: 10, gridTemplateColumns: isMobile ? "1fr" : "repeat(4, 1fr)" }}>
              {plans.map((p) => (
                <div key={p.code} style={{ padding: 12, borderRadius: 10, background: "var(--surface-2)", border: "1px solid var(--border)", display: "grid", gap: 6 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 4 }}>
                    <strong>{p.name}</strong>
                    <span className="pill brand mono">{Number(p.price_usdt || 0) > 0 ? `${Number(p.price_usdt).toFixed(0)} U/月` : `¥${(p.price_cents / 100).toFixed(0)}/月`}</span>
                  </div>
                  <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-2)", display: "grid", gap: 3 }}>
                    <span>参考价：{Number(p.price_usdt || 0).toFixed(1)} USDT / ¥{(p.price_cents / 100).toFixed(0)}</span>
                    <span>账号上限：{p.max_accounts}</span>
                    <span>团队席位：{p.max_members} 人</span>
                    <span>并行任务：{p.max_running_tasks}</span>
                    <span>代理订阅：{p.max_proxy_subs} · 节点：{p.max_proxy_nodes}</span>
                    <span>月度 AI Token：{p.monthly_ai_tokens.toLocaleString()}</span>
                  </div>
                  <button className="btn btn-sm" style={{ marginTop: 4 }} onClick={() => setEditPlan({ ...p })}>
                    编辑套餐配额
                  </button>
                </div>
              ))}
            </div>
          </div>

          {/* Platform Registration Invite Codes */}
          <div className="card" style={{ display: "grid", gap: 10 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
              <strong>平台开户邀请码（卡密）</strong>
              <button className="btn btn-sm btn-primary" onClick={() => setGenInvOpen(true)}>+ 生成平台邀请码</button>
            </div>
            {invites.length === 0 ? (
              <div style={{ fontSize: 12, color: "var(--ink-3)" }}>暂无平台邀请码，点击右上角生成</div>
            ) : (
              <div style={{ display: "grid", gap: 6 }}>
                {invites.map((inv) => {
                  const dead = inv.revoked || inv.expired || inv.used_count >= inv.max_uses;
                  return (
                    <div
                      key={inv.id}
                      style={{
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: "var(--surface-2)",
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: 8,
                        flexWrap: "wrap",
                        opacity: dead ? 0.55 : 1,
                        fontSize: 12,
                      }}
                    >
                      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                        <code className="mono" style={{ fontWeight: 700, color: "var(--brand)" }}>{inv.code}</code>
                        <span className="pill brand">{inv.plan_code.toUpperCase()} · {inv.grant_days}天</span>
                        <span className="mono">已用 {inv.used_count}/{inv.max_uses}</span>
                        {inv.note && <span style={{ color: "var(--ink-3)" }}>{inv.note}</span>}
                        {inv.revoked && <span className="pill danger">已作废</span>}
                      </div>
                      {!dead && (
                        <div style={{ display: "flex", gap: 5 }}>
                          <button className="btn btn-sm" onClick={() => copyText(inv.code, "已复制邀请码")}>复制</button>
                          <button className="btn btn-sm btn-danger" onClick={() => handleRevokeAdminInvite(inv)}>作废</button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 5: AUDIT LOGS */}
      {tab === "audit" && (
        <div className="table-box">
          {audits.length === 0 ? (
            <div style={{ padding: 24, textAlign: "center", color: "var(--ink-3)" }}>暂无平台审计记录</div>
          ) : (
            audits.map((a) => (
              <div key={a.id} style={{ padding: "10px 13px", borderBottom: "1px solid var(--border)", display: "flex", flexDirection: isMobile ? "column" : "row", justifyContent: "space-between", gap: 6 }}>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{a.created_at.slice(0, 19).replace("T", " ")}</span>
                  <span className="pill brand mono">{a.action}</span>
                  <strong style={{ fontSize: 12.5 }}>{a.actor_email}</strong>
                  <span style={{ fontSize: 12.5, color: "var(--ink-2)" }}>→ {a.target_label || a.target_id}</span>
                </div>
                {Object.keys(a.details || {}).length > 0 && (
                  <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>
                    {JSON.stringify(a.details).slice(0, 120)}
                  </span>
                )}
              </div>
            ))
          )}
        </div>
      )}

      {/* TAB: SYSTEM GROUP CATALOG */}
      {tab === "groups" && (
        <AdminSystemGroupsPanel isMobile={isMobile} notify={notify} askConfirm={askConfirm} />
      )}

      {tab === "ai" && (
        <div style={{ display: "grid", gap: 12 }}>
          <div style={{ display: "grid", gap: 10, gridTemplateColumns: isMobile ? "1fr" : "repeat(3, 1fr)" }}>
            <div className="kpi-card">
              <div className="kpi-label">系统自带 AI 状态</div>
              <div className="kpi-val" style={{ fontSize: 18 }}>
                {sysAiData?.config.enabled && sysAiData?.config.configured ? "已开启 · 运行中" : sysAiData?.config.enabled ? "已开启 · 待填密钥" : "未开启"}
              </div>
              <div className="kpi-sub">对外名称：{sysAiData?.config.display_name || "星核云内置 AI"}</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">本月全站系统 AI 消耗（{sysAiData?.stats?.usage_month || "本月"}）</div>
              <div className="kpi-val mono">{(sysAiData?.stats?.total_month_tokens ?? 0).toLocaleString()}</div>
              <div className="kpi-sub">仅统计使用「系统自带 AI」扣除的套餐 Token</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">本月产生消耗的租户</div>
              <div className="kpi-val mono">{sysAiData?.stats?.active_billed_tenants ?? 0}</div>
              <div className="kpi-sub">自有 API Key 租户完全不计入平台配额</div>
            </div>
          </div>

          <div className="card" style={{ display: "grid", gap: 11 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <div>
                <strong style={{ fontSize: 14 }}>平台系统自带 AI 大模型配置</strong>
                <div style={{ fontSize: 12, color: "var(--ink-3)", marginTop: 2 }}>
                  开启后，选择「系统自带 AI」的租户可直接调用此模型，并按实际 Token 自动扣减其套餐月度 AI 配额；普通租户不会看到底层 Base URL 与 API Key。
                </div>
              </div>
              {sysAiData?.config.has_api_key && (
                <span className="pill ok mono">{sysAiData.config.api_key_masked}</span>
              )}
            </div>

            <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 13, cursor: "pointer" }}>
              <input type="checkbox" checked={sysAiEnabled} onChange={(e) => setSysAiEnabled(e.target.checked)} />
              <strong>向租户开放系统自带 AI（计入套餐月度 Token 配额）</strong>
            </label>

            <div style={{ display: "grid", gap: 10, gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr" }}>
              <div>
                <label className="field-label">租户端展示名称（隐藏真实模型/接口）</label>
                <input
                  className="input"
                  value={sysAiDisplayName}
                  onChange={(e) => setSysAiDisplayName(e.target.value)}
                  placeholder="例如：星核云内置 AI · 标准版"
                />
              </div>
              <div>
                <label className="field-label">底层服务商</label>
                <select
                  className="select"
                  value={sysAiProvider}
                  onChange={(e) => {
                    const pv = e.target.value;
                    setSysAiProvider(pv);
                    const def = sysAiData?.providers?.[pv];
                    if (def) {
                      setSysAiBaseUrl(def.base_url);
                      setSysAiModel(def.model);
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
                <input
                  className="input mono"
                  value={sysAiBaseUrl}
                  onChange={(e) => setSysAiBaseUrl(e.target.value)}
                  placeholder="https://api.deepseek.com/v1"
                />
              </div>
              <div>
                <label className="field-label">模型 ID</label>
                <input
                  className="input mono"
                  value={sysAiModel}
                  onChange={(e) => setSysAiModel(e.target.value)}
                  placeholder="deepseek-chat"
                />
              </div>
            </div>

            <div>
              <label className="field-label">平台 API Key（AES-256 加密存储，留空保持现有密钥）</label>
              <input
                className="input mono"
                type="password"
                value={sysAiKey}
                onChange={(e) => setSysAiKey(e.target.value)}
                placeholder={sysAiData?.config.has_api_key ? "已加密保存，重新输入可覆盖" : "sk-..."}
              />
            </div>

            <div>
              <label className="field-label">开放使用的套餐范围（全部不勾选 = 所有套餐均可使用）</label>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 4 }}>
                {(sysAiData?.plans || [
                  { code: "free", name: "体验版", monthly_ai_tokens: 20000 },
                  { code: "pro", name: "专业版", monthly_ai_tokens: 100000 },
                  { code: "team", name: "团队版", monthly_ai_tokens: 500000 },
                  { code: "enterprise", name: "企业版", monthly_ai_tokens: 2000000 },
                ]).map((p) => {
                  const checked = sysAiAllowedPlans.includes(p.code);
                  return (
                    <label
                      key={p.code}
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 6,
                        padding: "6px 10px",
                        borderRadius: 8,
                        border: checked ? "1.5px solid var(--brand)" : "1px solid var(--border)",
                        background: checked ? "var(--brand-tint)" : "var(--surface-2)",
                        fontSize: 12,
                        cursor: "pointer",
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={(e) => {
                          if (e.target.checked) {
                            setSysAiAllowedPlans([...sysAiAllowedPlans, p.code]);
                          } else {
                            setSysAiAllowedPlans(sysAiAllowedPlans.filter((x) => x !== p.code));
                          }
                        }}
                      />
                      <span>{p.name}</span>
                      <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>
                        ({p.monthly_ai_tokens.toLocaleString()} tok/月)
                      </span>
                    </label>
                  );
                })}
              </div>
            </div>

            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", paddingTop: 4 }}>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <button className="btn btn-primary" disabled={sysAiSaving || sysAiTesting} onClick={() => void handleSaveSysAi(false)}>
                  {sysAiSaving ? "保存中..." : "保存系统 AI 配置"}
                </button>
                <button className="btn" disabled={sysAiSaving || sysAiTesting} onClick={() => void handleTestSysAi()}>
                  {sysAiTesting ? "测试中..." : "测试系统 AI 连通性"}
                </button>
                {sysAiData?.config.has_api_key && (
                  <button
                    className="btn btn-danger"
                    disabled={sysAiSaving || sysAiTesting}
                    onClick={() =>
                      askConfirm({
                        title: "清空系统 AI 密钥",
                        message: "确定要清空当前保存的平台系统 AI API Key 吗？",
                        detail: "清空后，使用「系统自带 AI」的租户将暂时无法调用 AI，直到您重新填写密钥。",
                        confirmLabel: "确认清空",
                        tone: "danger",
                        onConfirm: async () => {
                          await handleSaveSysAi(true);
                        },
                      })
                    }
                  >
                    清空密钥
                  </button>
                )}
              </div>
              <button className="btn btn-sm" onClick={() => setTab("plans")}>
                调整各套餐 AI Token 额度 →
              </button>
            </div>
          </div>
        </div>
      )}

      {/* TAB: SYSTEM PROXIES & NODES (SUPERADMIN ONLY) */}
      {tab === "proxies" && (
        <div style={{ display: "grid", gap: 12 }}>
          <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <div style={{ display: "grid", gap: 2 }}>
              <strong style={{ fontSize: 13.5 }}>系统自带代理与机场订阅池</strong>
              <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
                在此配置的系统代理/订阅将自动向全站租户开放（开箱即用）；普通租户端会自动隐藏真实订阅链接、节点 IP 和端口，仅展示「系统」标识。
              </span>
            </div>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button
                className="btn btn-sm"
                disabled={sysProxyBusyId === "gw_restart"}
                onClick={() =>
                  askConfirm({
                    title: "确认重启平台代理网关",
                    message: "确定要重启全局共享代理网关吗？",
                    detail: "重启会短暂刷新平台代理路由表，建议仅在排查全站代理异常时执行。",
                    confirmLabel: "确认重启",
                    tone: "warn",
                    onConfirm: async () => {
                      setSysProxyBusyId("gw_restart");
                      try {
                        await apiRequest("/api/saas/proxies/runtime/restart", { method: "POST" });
                        notify("平台代理网关已重启恢复", "ok");
                        await loadTab();
                      } finally {
                        setSysProxyBusyId(null);
                      }
                    },
                  })
                }
              >
                {sysProxyBusyId === "gw_restart" ? "重启中..." : "重启代理网关"}
              </button>
              <button className="btn btn-sm btn-primary" onClick={openCreateSysProxy}>
                + 添加系统代理 / 订阅
              </button>
            </div>
          </div>

          {/* Background Auto-Probe Scheduler Control Card */}
          <div
            className="card"
            style={{
              display: "grid",
              gap: 10,
              background: probeEnabled ? "rgba(15,108,189,0.03)" : "var(--surface-2)",
              borderColor: probeStatus?.in_progress ? "var(--brand)" : undefined,
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <strong style={{ fontSize: 13 }}>后台自动轮询测速</strong>
                <span className={`pill ${probeStatus?.in_progress ? "brand" : probeEnabled ? "ok" : ""}`} style={{ height: 20, fontSize: 11 }}>
                  <i className="dot" />
                  {probeStatus?.in_progress ? "正在测速中..." : probeEnabled ? `每 ${probeIntervalMin} 分钟自动检测` : "已关闭"}
                </span>
                <button
                  type="button"
                  role="switch"
                  aria-checked={probeEnabled}
                  disabled={probeSaving}
                  title={probeEnabled ? "点击关闭后台自动轮询" : "点击开启后台自动轮询"}
                  onClick={() => {
                    const next = !probeEnabled;
                    setProbeEnabled(next);
                    void handleSaveProbeConfig(next, probeIntervalMin);
                  }}
                  style={{
                    width: 40,
                    height: 22,
                    borderRadius: 999,
                    border: "none",
                    padding: 2,
                    cursor: "pointer",
                    background: probeEnabled ? "var(--brand)" : "rgba(148,163,184,0.45)",
                    display: "inline-flex",
                    alignItems: "center",
                    justifyContent: probeEnabled ? "flex-end" : "flex-start",
                    transition: "background 0.18s ease",
                  }}
                >
                  <span style={{ width: 18, height: 18, borderRadius: 999, background: "#fff", boxShadow: "0 1px 2px rgba(0,0,0,0.22)" }} />
                </button>
              </div>

              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <span style={{ fontSize: 12, color: "var(--ink-2)" }}>轮询间隔</span>
                <input
                  className="input mono"
                  type="number"
                  min={5}
                  max={1440}
                  value={probeIntervalMin}
                  onChange={(e) => setProbeIntervalMin(Math.max(5, Math.min(1440, Number(e.target.value) || 5)))}
                  style={{ width: 76, height: 28, padding: "0 8px", fontSize: 12 }}
                />
                <span style={{ fontSize: 12, color: "var(--ink-3)" }}>分钟</span>
                {[15, 30, 60, 180].map((m) => (
                  <button
                    key={m}
                    type="button"
                    className={`btn btn-sm ${probeIntervalMin === m ? "btn-primary" : ""}`}
                    style={{ height: 26, padding: "0 7px", fontSize: 11 }}
                    onClick={() => setProbeIntervalMin(m)}
                  >
                    {m >= 60 ? `${m / 60}小时` : `${m}分`}
                  </button>
                ))}
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  style={{ height: 28 }}
                  disabled={probeSaving}
                  onClick={() => void handleSaveProbeConfig(probeEnabled, probeIntervalMin)}
                >
                  {probeSaving ? "保存中..." : "保存策略"}
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  style={{ height: 28 }}
                  disabled={probeTriggering || Boolean(probeStatus?.in_progress)}
                  onClick={() => void handleTriggerProbeNow()}
                >
                  {probeTriggering || probeStatus?.in_progress ? "轮询测速中..." : "立即轮询测速"}
                </button>
              </div>
            </div>

            <div style={{ display: "flex", gap: 14, flexWrap: "wrap", alignItems: "center", fontSize: 11.5, color: "var(--ink-3)" }}>
              <span>上次检测：<strong className="mono" style={{ color: "var(--ink-2)" }}>{fmtIsoLocal(probeStatus?.last_run_at || "")}</strong></span>
              <span>下次轮询：<strong className="mono" style={{ color: probeEnabled ? "var(--brand)" : "var(--ink-3)" }}>{probeEnabled ? fmtIsoLocal(probeStatus?.next_run_at || "") : "未开启"}</strong></span>
              {probeStatus?.last_summary && (
                <span style={{ color: "var(--ink-2)" }}>回执：{probeStatus.last_summary}</span>
              )}
              {probeStatus?.last_error && (
                <span style={{ color: "var(--danger)" }}>异常：{probeStatus.last_error}</span>
              )}
            </div>
          </div>

          {isMobile ? (
            <div className="mb-card-list">
              {sysProxies.length === 0 ? (
                <div className="card" style={{ padding: "24px 14px", textAlign: "center", fontSize: 12.5, color: "var(--ink-3)" }}>
                  暂无系统自带代理/订阅，可点击上方「+ 添加系统代理 / 订阅」或从下方现有订阅一键转换
                </div>
              ) : (
                sysProxies.map((p) => {
                  const isExp = expandedSysProxyId === p.id;
                  const refreshing = sysProxyBusyId === `refresh:${p.id}`;
                  const testing = sysProxyBusyId === `test:${p.id}`;
                  const busy = sysProxyBusyId === p.id || refreshing || testing;
                  const hs = p.handshake_ms ?? 0;
                  const latColor = p.latency_ms < 1000 ? "var(--ok)" : "var(--warn)";
                  return (
                    <div key={p.id} className="mb-item-card" style={{ gap: 8 }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", minWidth: 0 }}>
                          <span className="pill brand" style={{ height: 18, fontSize: 10.5, flexShrink: 0 }}>系统</span>
                          <strong style={{ fontSize: 13.5, wordBreak: "break-word" }}>{p.name}</strong>
                          <span className="pill" style={{ height: 18, fontSize: 10.5 }}>{p.proxy_type}</span>
                          {Array.isArray(p.allowed_plans) && p.allowed_plans.length > 0 ? (
                            <span className="pill ai mono" style={{ height: 18, fontSize: 10 }}>
                              仅 {p.allowed_plans.map((x) => x.toUpperCase()).join("/")}
                            </span>
                          ) : (
                            <span className="pill" style={{ height: 18, fontSize: 10 }}>全套餐开放</span>
                          )}
                        </div>
                        <span className={`pill ${p.enabled ? "ok" : "warn"}`} style={{ flexShrink: 0 }}>
                          {p.enabled ? "已启用" : "已停用"}
                        </span>
                      </div>

                      <div className="mono" style={{ fontSize: 11, color: "var(--ink-2)", wordBreak: "break-all" }}>
                        {p.endpoint}
                      </div>

                      <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 6, padding: "7px 9px", borderRadius: 8, background: "var(--surface-2)" }}>
                        <div style={{ display: "grid", gap: 1 }}>
                          <span style={{ fontSize: 10.5, color: "var(--ink-3)" }}>在线节点</span>
                          <span className="mono" style={{ fontSize: 12.5, fontWeight: 600 }}>{p.nodes_online}/{p.nodes_total}</span>
                        </div>
                        <div style={{ display: "grid", gap: 1 }}>
                          <span style={{ fontSize: 10.5, color: "var(--ink-3)" }}>通信 / 握手</span>
                          {p.latency_ms > 0 ? (
                            <div style={{ display: "grid", gap: 1 }}>
                              <span className="mono" style={{ fontSize: 12.5, fontWeight: 600, color: latColor }}>{p.latency_ms}ms</span>
                              <span className="mono" style={{ fontSize: 10, color: "var(--ink-3)" }}>
                                {hs > 0 ? `握手 ${hs}ms` : "旧数据·点测速"}
                              </span>
                            </div>
                          ) : (
                            <span className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>未测</span>
                          )}
                        </div>
                        <div style={{ display: "grid", gap: 1 }}>
                          <span style={{ fontSize: 10.5, color: "var(--ink-3)" }}>全站绑定</span>
                          <span className="mono" style={{ fontSize: 12.5, fontWeight: 600 }}>{p.bound_accounts} 号</span>
                        </div>
                      </div>

                      {p.last_test_result && (
                        <div style={{ fontSize: 11, color: "var(--ink-3)" }}>{p.last_test_result}</div>
                      )}

                      <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                        {p.sub_nodes.length > 0 && (
                          <button className="btn btn-sm" onClick={() => setExpandedSysProxyId(isExp ? null : p.id)}>
                            {isExp ? "收起节点" : `节点(${p.sub_nodes.length})`}
                          </button>
                        )}
                        <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => void handleTestSysProxy(p)}>
                          {testing ? "测速中" : "测速"}
                        </button>
                        {p.proxy_type === "订阅" && (
                          <button className="btn btn-sm" disabled={busy} onClick={() => void handleRefreshSysProxy(p)}>
                            {refreshing ? "刷新中" : "刷新"}
                          </button>
                        )}
                        <button className="btn btn-sm" disabled={busy} onClick={() => openEditSysProxy(p)}>编辑</button>
                        <button
                          className="btn btn-sm"
                          disabled={busy}
                          onClick={() => void handleToggleSysProxyFlag(p, { enabled: !p.enabled }, p.enabled ? "已停用该系统代理" : "已启用该系统代理")}
                        >
                          {p.enabled ? "停用" : "启用"}
                        </button>
                        <button className="btn btn-sm btn-danger" disabled={busy} onClick={() => handleDeleteSysProxy(p)}>删</button>
                      </div>

                      {isExp && p.sub_nodes.length > 0 && (
                        <div style={{ display: "grid", gap: 6, paddingTop: 6, borderTop: "1px solid var(--border)" }}>
                          <div style={{ fontSize: 11, color: "var(--ink-3)" }}>
                            节点明细（真实地址仅超管可见）
                          </div>
                          <div style={{ maxHeight: 320, overflowY: "auto", display: "grid", gap: 6 }}>
                            {p.sub_nodes.map((sn, idx) => {
                              const nk = `${p.id}::${sn.node_key}`;
                              const nBusy = sysNodeBusyKey === nk;
                              const snHs = sn.handshake_ms ?? 0;
                              const snTone = sn.latency_ms < 1000 ? "ok" : "warn";
                              return (
                                <div
                                  key={sn.node_key || idx}
                                  style={{
                                    display: "grid",
                                    gap: 5,
                                    padding: "8px 9px",
                                    borderRadius: 8,
                                    background: "var(--surface-2)",
                                    border: "1px solid var(--border)",
                                    fontSize: 12,
                                  }}
                                >
                                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                                    <strong style={{ fontSize: 12, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{sn.name}</strong>
                                    <span className="pill mono" style={{ height: 18, fontSize: 10, flexShrink: 0 }}>{sn.protocol}</span>
                                  </div>
                                  <div className="mono" style={{ fontSize: 11, color: "var(--ink-3)", wordBreak: "break-all" }}>
                                    {sn.server}:{sn.port} · 绑定 {sn.bound_accounts} 号
                                  </div>
                                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                                    {sn.ok ? (
                                      sn.latency_ms > 0 ? (
                                        <span style={{ display: "inline-flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
                                          <span className={`pill ${snTone} mono`} style={{ height: 21, fontSize: 11 }}>
                                            <i className="dot" />{sn.latency_ms}ms
                                          </span>
                                          <span className="mono" style={{ fontSize: 10.5, color: "var(--ink-3)" }}>
                                            {snHs > 0 ? `握手 ${snHs}ms` : "旧数据"}
                                          </span>
                                        </span>
                                      ) : (
                                        <span className="pill ok" style={{ height: 21, fontSize: 11 }}>
                                          <i className="dot" />可用 · 未测
                                        </span>
                                      )
                                    ) : (
                                      <span className="pill danger" style={{ height: 21, fontSize: 11 }}>
                                        <i className="dot" />异常
                                      </span>
                                    )}
                                    <button className="btn btn-sm" style={{ height: 24, padding: "0 9px", fontSize: 11 }} disabled={nBusy} onClick={() => void handleTestSysProxyNode(p.id, sn.node_key)}>
                                      {nBusy ? "测中" : "测速"}
                                    </button>
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          ) : (
          <div className="table-box">
            <div className="table-row head" style={{ gridTemplateColumns: "1fr 1.15fr 58px 66px 118px 66px 66px 248px" }}>
              <span>系统代理 / 订阅</span>
              <span>真实地址 / 订阅链接（仅超管可见）</span>
              <span>协议</span>
              <span>节点在线</span>
              <span>通信 / 握手</span>
              <span>全站绑定</span>
              <span>状态</span>
              <span style={{ textAlign: "right" }}>管理操作</span>
            </div>
            {sysProxies.length === 0 ? (
              <div style={{ padding: "26px 14px", textAlign: "center", fontSize: 12.5, color: "var(--ink-3)" }}>
                暂无系统自带代理/订阅，可点击右上角「+ 添加系统代理 / 订阅」或从下方现有订阅一键转换
              </div>
            ) : (
              sysProxies.map((p) => {
                const isExp = expandedSysProxyId === p.id;
                const refreshing = sysProxyBusyId === `refresh:${p.id}`;
                const testing = sysProxyBusyId === `test:${p.id}`;
                const busy = sysProxyBusyId === p.id || refreshing || testing;
                const hs = p.handshake_ms ?? 0;
                const latColor = p.latency_ms < 1000 ? "var(--ok)" : "var(--warn)";
                return (
                  <React.Fragment key={p.id}>
                    <div className="table-row" style={{ gridTemplateColumns: "1fr 1.15fr 58px 66px 118px 66px 66px 248px" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0, flexWrap: "wrap" }}>
                        <span className="pill brand" style={{ height: 18, fontSize: 10.5, flexShrink: 0 }}>系统</span>
                        <strong style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{p.name}</strong>
                        {Array.isArray(p.allowed_plans) && p.allowed_plans.length > 0 ? (
                          <span className="pill ai mono" style={{ height: 18, fontSize: 10 }}>
                            仅 {p.allowed_plans.map((x) => x.toUpperCase()).join("/")}
                          </span>
                        ) : (
                          <span className="pill" style={{ height: 18, fontSize: 10 }}>全套餐开放</span>
                        )}
                      </div>
                      <div style={{ minWidth: 0 }}>
                        <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-2)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={p.endpoint}>
                          {p.endpoint}
                        </div>
                        {p.last_test_result && (
                          <div style={{ fontSize: 11, color: "var(--ink-3)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                            {p.last_test_result}
                          </div>
                        )}
                      </div>
                      <span className="pill">{p.proxy_type}</span>
                      <div className="mono">{p.nodes_online}/{p.nodes_total}</div>
                      <div style={{ display: "grid", gap: 1, minWidth: 0 }}>
                        {p.latency_ms > 0 ? (
                          <>
                            <span className="mono" style={{ fontSize: 12, fontWeight: 600, color: latColor, whiteSpace: "nowrap" }}>
                              {p.latency_ms}ms
                            </span>
                            <span className="mono" style={{ fontSize: 10.5, color: "var(--ink-3)", whiteSpace: "nowrap" }}>
                              {hs > 0 ? `握手 ${hs}ms` : "旧数据·点测速"}
                            </span>
                          </>
                        ) : (
                          <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>未测</span>
                        )}
                      </div>
                      <span className="mono">{p.bound_accounts} 号</span>
                      <div>
                        <span className={`pill ${p.enabled ? "ok" : "warn"}`}>
                          {p.enabled ? "已启用" : "已停用"}
                        </span>
                      </div>
                      <div style={{ display: "flex", justifyContent: "flex-end", gap: 4, flexWrap: "wrap" }}>
                        {p.sub_nodes.length > 0 && (
                          <button className="btn btn-sm" onClick={() => setExpandedSysProxyId(isExp ? null : p.id)}>
                            {isExp ? "收起" : `节点(${p.sub_nodes.length})`}
                          </button>
                        )}
                        <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => void handleTestSysProxy(p)}>
                          {testing ? "测速中" : "测速"}
                        </button>
                        {p.proxy_type === "订阅" && (
                          <button className="btn btn-sm" disabled={busy} onClick={() => void handleRefreshSysProxy(p)}>
                            {refreshing ? "刷新中" : "刷新"}
                          </button>
                        )}
                        <button className="btn btn-sm" disabled={busy} onClick={() => openEditSysProxy(p)}>编辑</button>
                        <button
                          className="btn btn-sm"
                          disabled={busy}
                          onClick={() => void handleToggleSysProxyFlag(p, { enabled: !p.enabled }, p.enabled ? "已停用该系统代理" : "已启用该系统代理")}
                        >
                          {p.enabled ? "停用" : "启用"}
                        </button>
                        <button className="btn btn-sm btn-danger" disabled={busy} onClick={() => handleDeleteSysProxy(p)}>删</button>
                      </div>
                    </div>
                    {isExp && p.sub_nodes.length > 0 && (
                      <div style={{ background: "var(--surface-2)", borderBottom: "1px solid var(--border)", padding: "8px 14px 12px" }}>
                        <div style={{ fontSize: 11.5, color: "var(--ink-3)", marginBottom: 6 }}>
                          <strong>{p.name}</strong> 节点明细（真实地址仅超管可见；租户端已自动隐去域名/IP/端口）
                        </div>
                        <div style={{ maxHeight: 300, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 8, background: "var(--surface-1)" }}>
                          <div className="table-row head" style={{ gridTemplateColumns: "1.1fr 60px 1.05fr 66px 155px 62px", fontSize: 11 }}>
                            <span>节点名称</span><span>协议</span><span>真实服务器 : 端口</span><span>全站绑定</span><span>通信 / 握手</span><span style={{ textAlign: "right" }}>单测</span>
                          </div>
                          {p.sub_nodes.map((sn, idx) => {
                            const nk = `${p.id}::${sn.node_key}`;
                            const nBusy = sysNodeBusyKey === nk;
                            const snHs = sn.handshake_ms ?? 0;
                            const snTone = sn.latency_ms < 1000 ? "ok" : "warn";
                            const snTip = sn.ok && snHs > 0
                              ? `Telegram 通信 ${sn.latency_ms}ms · 首次握手 ${snHs}ms`
                              : sn.ok && sn.latency_ms > 0
                                ? `Telegram 通信延时 ${sn.latency_ms}ms`
                                : undefined;
                            return (
                              <div key={sn.node_key || idx} className="table-row" style={{ gridTemplateColumns: "1.1fr 60px 1.05fr 66px 155px 62px", padding: "6px 12px", fontSize: 12 }}>
                                <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={sn.name}>{sn.name}</span>
                                <span className="pill mono">{sn.protocol}</span>
                                <span className="mono" style={{ color: "var(--ink-2)" }}>{sn.server}:{sn.port}</span>
                                <span className="mono">{sn.bound_accounts} 号</span>
                                <div style={{ display: "inline-flex", alignItems: "center", gap: 5, flexWrap: "wrap", minWidth: 0 }}>
                                  {sn.ok ? (
                                    sn.latency_ms > 0 ? (
                                      <>
                                        <span className={`pill ${snTone} mono`} style={{ height: 22 }} title={snTip}>
                                          <i className="dot" />{sn.latency_ms}ms
                                        </span>
                                        {snHs > 0 && (
                                          <span className="mono" style={{ fontSize: 10.5, color: "var(--ink-3)", whiteSpace: "nowrap" }} title={snTip}>
                                            握手 {snHs}ms
                                          </span>
                                        )}
                                      </>
                                    ) : (
                                      <span className="pill ok" style={{ height: 22 }}>
                                        <i className="dot" />可用 · 未测
                                      </span>
                                    )
                                  ) : (
                                    <span className="pill danger" style={{ height: 22 }}>
                                      <i className="dot" />异常
                                    </span>
                                  )}
                                </div>
                                <div style={{ display: "flex", justifyContent: "flex-end" }}>
                                  <button className="btn btn-sm" style={{ height: 22, padding: "0 7px", fontSize: 11 }} disabled={nBusy} onClick={() => void handleTestSysProxyNode(p.id, sn.node_key)}>
                                    {nBusy ? "测中" : "测速"}
                                  </button>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </React.Fragment>
                );
              })
            )}
          </div>
          )}

          {tenantProxies.length > 0 && (
            <div className="card" style={{ display: "grid", gap: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong style={{ fontSize: 13 }}>租户自建代理 / 订阅（可一键转为系统自带）</strong>
                <span style={{ fontSize: 11.5, color: "var(--ink-3)" }}>共 {tenantProxies.length} 项</span>
              </div>
              <div style={{ display: "grid", gap: 6 }}>
                {tenantProxies.map((tp) => (
                  <div
                    key={tp.id}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 10,
                      flexWrap: "wrap",
                      padding: "8px 10px",
                      borderRadius: 8,
                      background: "var(--surface-2)",
                      border: "1px solid var(--border)",
                      fontSize: 12,
                    }}
                  >
                    <div style={{ display: "grid", gap: 2, minWidth: 0, flex: 1 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                        <strong>{tp.name}</strong>
                        <span className="pill">{tp.proxy_type}</span>
                        <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>{tp.nodes_online}/{tp.nodes_total} 节点</span>
                        {tp.latency_ms > 0 && (
                          <span className="mono" style={{ fontSize: 11, color: tp.latency_ms < 1000 ? "var(--ok)" : "var(--warn)" }}>
                            通信 {tp.latency_ms}ms{(tp.handshake_ms ?? 0) > 0 ? ` · 握手 ${tp.handshake_ms}ms` : ""}
                          </span>
                        )}
                        {tp.tenant_name && <span style={{ fontSize: 11, color: "var(--ink-3)" }}>归属：{tp.tenant_name}</span>}
                      </div>
                      <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {tp.endpoint}
                      </span>
                    </div>
                    <button
                      className="btn btn-sm"
                      disabled={sysProxyBusyId === tp.id}
                      onClick={() =>
                        askConfirm({
                          title: "转为系统自带代理 / 订阅",
                          message: `确定将「${tp.name}」转为全站共享的系统自带线路吗？`,
                          detail: "转换后所有租户均可开箱使用，普通租户界面将自动隐去真实订阅链接与节点 IP/端口。",
                          confirmLabel: "确认转换",
                          onConfirm: async () => {
                            await handleToggleSysProxyFlag(tp, { is_system: true, enabled: true }, `已将「${tp.name}」转为系统自带线路`);
                          },
                        })
                      }
                    >
                      转为系统自带
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB: SYSTEM API PROFILES & RISK TEMPLATES (SUPERADMIN ONLY) */}
      {tab === "api_risk" && (
        <ApiAndRiskPanel mode="superadmin" isMobile={isMobile} notify={notify} askConfirm={askConfirm} />
      )}

      {/* MODAL: Admin Create / Edit System Proxy */}
      {sysProxyModalOpen && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 520 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <strong>{editingSysProxy ? `编辑系统代理：${editingSysProxy.name}` : "添加系统自带代理 / 订阅"}</strong>
              <button className="btn btn-sm btn-ghost" onClick={() => setSysProxyModalOpen(false)}>✕</button>
            </div>
            <div className="modal-body">
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 140px" }}>
                <div>
                  <label className="field-label">显示名称</label>
                  <input className="input" value={spName} onChange={(e) => setSpName(e.target.value)} placeholder="如：星核官方专线" />
                </div>
                <div>
                  <label className="field-label">类型</label>
                  <select className="select" value={spType} onChange={(e) => setSpType(e.target.value as "订阅" | "SOCKS5" | "HTTP")}>
                    <option value="订阅">机场订阅</option>
                    <option value="SOCKS5">SOCKS5</option>
                    <option value="HTTP">HTTP</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="field-label">{spType === "订阅" ? "订阅 URL（仅超管可见，租户端自动隐藏）" : "代理地址 host:port（仅超管可见）"}</label>
                <input
                  className="input mono"
                  value={spEndpoint}
                  onChange={(e) => setSpEndpoint(e.target.value)}
                  placeholder={spType === "订阅" ? "https://example.com/sub?token=..." : "1.2.3.4:1080"}
                />
              </div>
              {spType !== "订阅" && (
                <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr" }}>
                  <div>
                    <label className="field-label">用户名（可选）</label>
                    <input className="input mono" value={spUser} onChange={(e) => setSpUser(e.target.value)} />
                  </div>
                  <div>
                    <label className="field-label">密码（{editingSysProxy?.has_password ? "留空保持不变" : "可选"}）</label>
                    <input className="input mono" type="password" value={spPass} onChange={(e) => setSpPass(e.target.value)} />
                  </div>
                </div>
              )}
              <label style={{ display: "inline-flex", alignItems: "center", gap: 7, fontSize: 12.5 }}>
                <input type="checkbox" checked={spEnabled} onChange={(e) => setSpEnabled(e.target.checked)} />
                <span>启用并向满足下方套餐条件的租户开放（开箱直接可用）</span>
              </label>
              <div style={{ display: "grid", gap: 6, padding: "9px 10px", borderRadius: 8, background: "var(--surface-2)", border: "1px solid var(--border)" }}>
                <div style={{ fontSize: 12, fontWeight: 600 }}>套餐可见分级（全部不勾选 = 全套餐开放）</div>
                <div style={{ display: "flex", gap: 12, flexWrap: "wrap", fontSize: 12 }}>
                  {(["free", "pro", "team", "enterprise"] as const).map((code) => {
                    const checked = spAllowedPlans.includes(code);
                    return (
                      <label key={code} style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer" }}>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={(e) => {
                            if (e.target.checked) setSpAllowedPlans((prev) => Array.from(new Set([...prev, code])));
                            else setSpAllowedPlans((prev) => prev.filter((x) => x !== code));
                          }}
                        />
                        <span className="mono">{code.toUpperCase()}</span>
                      </label>
                    );
                  })}
                </div>
                <div style={{ fontSize: 11, color: "var(--ink-3)" }}>
                  例如：只勾选 PRO / TEAM / ENTERPRISE 可将高速专线留给付费客户，避免免费体验号挤占带宽。
                </div>
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setSysProxyModalOpen(false)}>取消</button>
              <button className="btn btn-primary" disabled={spSaving} onClick={() => void handleSaveSysProxy()}>
                {spSaving ? "保存中..." : editingSysProxy ? "保存修改" : "添加并解析"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Admin Manual Create User */}
      {createUserOpen && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 500 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head"><strong>手动开通新用户与工作空间</strong><button className="btn btn-sm btn-ghost" onClick={() => setCreateUserOpen(false)}>✕</button></div>
            <div className="modal-body">
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr" }}>
                <div><label className="field-label">邮箱</label><input className="input" type="email" value={cuEmail} onChange={(e) => setCuEmail(e.target.value)} /></div>
                <div><label className="field-label">初始密码（≥8位）</label><input className="input" type="password" value={cuPwd} onChange={(e) => setCuPwd(e.target.value)} /></div>
              </div>
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr" }}>
                <div><label className="field-label">用户昵称</label><input className="input" value={cuName} onChange={(e) => setCuName(e.target.value)} /></div>
                <div><label className="field-label">工作空间名称</label><input className="input" value={cuWsName} onChange={(e) => setCuWsName(e.target.value)} /></div>
              </div>
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr" }}>
                <div>
                  <label className="field-label">开通套餐</label>
                  <select className="select" value={cuPlan} onChange={(e) => setCuPlan(e.target.value)}>
                    <option value="free">体验版 (free)</option>
                    <option value="pro">PRO 专业版 (pro)</option>
                    <option value="team">TEAM 团队版 (team)</option>
                  </select>
                </div>
                <div><label className="field-label">有效天数</label><input className="input mono" type="number" min={1} value={cuDays} onChange={(e) => setCuDays(Number(e.target.value) || 30)} /></div>
              </div>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 7, fontSize: 12.5 }}>
                <input type="checkbox" checked={cuSuper} onChange={(e) => setCuSuper(e.target.checked)} />
                <span>同时授予平台超级管理员权限</span>
              </label>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setCreateUserOpen(false)}>取消</button>
              <button className="btn btn-primary" onClick={() => void handleCreateUser()}>确认开户</button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Reset Password */}
      {resetPwdUser && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 420 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head"><strong>重置用户密码</strong><button className="btn btn-sm btn-ghost" onClick={() => setResetPwdUser(null)}>✕</button></div>
            <div className="modal-body">
              <div style={{ fontSize: 12.5 }}>目标用户：<strong className="mono">{resetPwdUser.email}</strong></div>
              <div>
                <label className="field-label">新密码（至少 8 位）</label>
                <input className="input" type="password" value={resetPwdVal} onChange={(e) => setResetPwdVal(e.target.value)} />
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setResetPwdUser(null)}>取消</button>
              <button className="btn btn-primary" onClick={() => void handleResetPassword()}>确认重置</button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Create Extra Workspace for VIP */}
      {createWsOpen && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 460 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head"><strong>为大客户新开独立工作空间</strong><button className="btn btn-sm btn-ghost" onClick={() => setCreateWsOpen(false)}>✕</button></div>
            <div className="modal-body">
              <div><label className="field-label">新空间名称</label><input className="input" value={cwName} onChange={(e) => setCwName(e.target.value)} placeholder="例如：跨境二部矩阵" /></div>
              <div><label className="field-label">拥有者邮箱（需已注册）</label><input className="input" type="email" value={cwOwnerEmail} onChange={(e) => setCwOwnerEmail(e.target.value)} /></div>
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr" }}>
                <div>
                  <label className="field-label">套餐</label>
                  <select className="select" value={cwPlan} onChange={(e) => setCwPlan(e.target.value)}>
                    <option value="free">体验版</option>
                    <option value="pro">PRO 专业版</option>
                    <option value="team">TEAM 团队版</option>
                  </select>
                </div>
                <div><label className="field-label">有效天数</label><input className="input mono" type="number" min={1} value={cwDays} onChange={(e) => setCwDays(Number(e.target.value) || 30)} /></div>
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setCreateWsOpen(false)}>取消</button>
              <button className="btn btn-primary" onClick={() => void handleCreateTenantForVip()}>确认开立</button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Edit Tenant Plan & Quota Overrides */}
      {editTenant && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 580 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <div><strong>调整套餐与单独提额</strong><div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{editTenant.name} ({editTenant.owner_email})</div></div>
              <button className="btn btn-sm btn-ghost" onClick={() => setEditTenant(null)}>✕</button>
            </div>
            <div className="modal-body">
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr 1fr" }}>
                <div>
                  <label className="field-label">所属套餐</label>
                  <select className="select" value={etPlan} onChange={(e) => setEtPlan(e.target.value)}>
                    <option value="free">体验版 (free)</option>
                    <option value="pro">PRO 专业版 (pro)</option>
                    <option value="team">TEAM 团队版 (team)</option>
                  </select>
                </div>
                <div>
                  <label className="field-label">订阅状态</label>
                  <select className="select" value={etSubStatus} onChange={(e) => setEtSubStatus(e.target.value)}>
                    <option value="active">正式生效</option>
                    <option value="trialing">试用中</option>
                    <option value="past_due">已逾期</option>
                    <option value="canceled">已取消</option>
                  </select>
                </div>
                <div>
                  <label className="field-label">续期天数（+/-）</label>
                  <input className="input mono" type="number" value={etExtendDays} onChange={(e) => setEtExtendDays(Number(e.target.value) || 0)} placeholder="0 表示不变" />
                </div>
              </div>
              <div style={{ fontSize: 12, fontWeight: 600, marginTop: 4 }}>单租户配额覆盖（留空则沿用套餐默认值）</div>
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(3, 1fr)" }}>
                <div><label className="field-label">最大账号数</label><input className="input mono" type="number" value={etOvAccounts} onChange={(e) => setEtOvAccounts(e.target.value)} placeholder={String(editTenant.quotas.max_accounts)} /></div>
                <div><label className="field-label">最大成员席位</label><input className="input mono" type="number" value={etOvMembers} onChange={(e) => setEtOvMembers(e.target.value)} placeholder={String(editTenant.quotas.max_members)} /></div>
                <div><label className="field-label">最大并行任务</label><input className="input mono" type="number" value={etOvTasks} onChange={(e) => setEtOvTasks(e.target.value)} placeholder={String(editTenant.quotas.max_running_tasks)} /></div>
                <div><label className="field-label">最大代理订阅</label><input className="input mono" type="number" value={etOvSubs} onChange={(e) => setEtOvSubs(e.target.value)} placeholder={String(editTenant.quotas.max_proxy_subs)} /></div>
                <div><label className="field-label">最大代理节点</label><input className="input mono" type="number" value={etOvNodes} onChange={(e) => setEtOvNodes(e.target.value)} placeholder={String(editTenant.quotas.max_proxy_nodes)} /></div>
                <div><label className="field-label">月度 AI Token</label><input className="input mono" type="number" value={etOvTokens} onChange={(e) => setEtOvTokens(e.target.value)} placeholder={String(editTenant.quotas.monthly_ai_tokens)} /></div>
              </div>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 7, fontSize: 12.5, marginTop: 6, cursor: "pointer" }}>
                <input type="checkbox" checked={etResetAiTokens} onChange={(e) => setEtResetAiTokens(e.target.checked)} />
                <span>同时清零该租户本月已用 AI Token（当前已用 <strong className="mono">{editTenant.ai_tokens_used.toLocaleString()}</strong>）</span>
              </label>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setEditTenant(null)}>取消</button>
              <button className="btn btn-primary" onClick={() => void handleSaveTenant()}>保存配额</button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Edit Plan Template */}
      {editPlan && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 520 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head"><strong>编辑套餐模板：{editPlan.code.toUpperCase()}</strong><button className="btn btn-sm btn-ghost" onClick={() => setEditPlan(null)}>✕</button></div>
            <div className="modal-body">
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr" }}>
                <div><label className="field-label">套餐名称</label><input className="input" value={editPlan.name} onChange={(e) => setEditPlan({ ...editPlan, name: e.target.value })} /></div>
                <div><label className="field-label">月费 USDT（卡密与分佣基准）</label><input className="input mono" type="number" step="0.1" min={0} value={editPlan.price_usdt ?? 0} onChange={(e) => setEditPlan({ ...editPlan, price_usdt: Number(e.target.value) || 0 })} /></div>
                <div><label className="field-label">人民币参考价（分，39900=¥399）</label><input className="input mono" type="number" value={editPlan.price_cents} onChange={(e) => setEditPlan({ ...editPlan, price_cents: Number(e.target.value) || 0 })} /></div>
                <div><label className="field-label">最大账号数</label><input className="input mono" type="number" value={editPlan.max_accounts} onChange={(e) => setEditPlan({ ...editPlan, max_accounts: Number(e.target.value) || 1 })} /></div>
                <div><label className="field-label">最大成员席位</label><input className="input mono" type="number" value={editPlan.max_members} onChange={(e) => setEditPlan({ ...editPlan, max_members: Number(e.target.value) || 1 })} /></div>
                <div><label className="field-label">最大并行任务</label><input className="input mono" type="number" value={editPlan.max_running_tasks} onChange={(e) => setEditPlan({ ...editPlan, max_running_tasks: Number(e.target.value) || 1 })} /></div>
                <div><label className="field-label">月度 AI Token</label><input className="input mono" type="number" value={editPlan.monthly_ai_tokens} onChange={(e) => setEditPlan({ ...editPlan, monthly_ai_tokens: Number(e.target.value) || 10000 })} /></div>
                <div><label className="field-label">最大代理订阅数</label><input className="input mono" type="number" value={editPlan.max_proxy_subs} onChange={(e) => setEditPlan({ ...editPlan, max_proxy_subs: Number(e.target.value) || 1 })} /></div>
                <div><label className="field-label">最大代理节点数</label><input className="input mono" type="number" value={editPlan.max_proxy_nodes} onChange={(e) => setEditPlan({ ...editPlan, max_proxy_nodes: Number(e.target.value) || 10 })} /></div>
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setEditPlan(null)}>取消</button>
              <button className="btn btn-primary" onClick={() => void handleSavePlan()}>保存套餐</button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Generate Platform Invite Codes */}
      {genInvOpen && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 460 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head"><strong>生成平台注册邀请码</strong><button className="btn btn-sm btn-ghost" onClick={() => setGenInvOpen(false)}>✕</button></div>
            <div className="modal-body">
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr" }}>
                <div>
                  <label className="field-label">绑定套餐</label>
                  <select className="select" value={giPlan} onChange={(e) => setGiPlan(e.target.value)}>
                    <option value="free">体验版</option>
                    <option value="pro">PRO 专业版</option>
                    <option value="team">TEAM 团队版</option>
                  </select>
                </div>
                <div><label className="field-label">赠送有效天数</label><input className="input mono" type="number" min={1} value={giDays} onChange={(e) => setGiDays(Number(e.target.value) || 30)} /></div>
                <div><label className="field-label">每码可用次数</label><input className="input mono" type="number" min={1} value={giMaxUses} onChange={(e) => setGiMaxUses(Number(e.target.value) || 1)} /></div>
                <div><label className="field-label">生成数量（1-20）</label><input className="input mono" type="number" min={1} max={20} value={giCount} onChange={(e) => setGiCount(Number(e.target.value) || 1)} /></div>
              </div>
              <div><label className="field-label">邀请码自身过期天数</label><input className="input mono" type="number" min={1} value={giExpDays} onChange={(e) => setGiExpDays(Number(e.target.value) || 30)} /></div>
              <div><label className="field-label">备注</label><input className="input" value={giNote} onChange={(e) => setGiNote(e.target.value)} placeholder="例如：12月内测VIP码" /></div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setGenInvOpen(false)}>取消</button>
              <button className="btn btn-primary" onClick={() => void handleGenerateInvites()}>生成并复制</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
