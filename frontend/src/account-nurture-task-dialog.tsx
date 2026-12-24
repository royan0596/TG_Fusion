import { useEffect, useMemo, useState } from "react";
import {
  Button,
  Checkbox,
  Combobox,
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogSurface,
  DialogTitle,
  Input,
  Option,
  Tab,
  TabList,
  Textarea,
  Toolbar,
} from "@fluentui/react-components";
import { useI18n, type AppLanguage } from "./i18n";

type Account = {
  id: number;
  group_id: number | null;
  phone: string;
  display_name: string;
  group_name: string;
  status?: string;
};

type AccountGroup = { 
  id: number; 
  name: string; 
  account_count: number;
};

type TgResource = {
  id: number;
  link: string;
  display_link: string;
  title: string;
  kind: string;
  member_count?: number;
  tag_ids?: number[];
};

type GroupRow = {
  id: number;
  link: string;
  title: string;
  kind: string;
  member_count: number;
};

type NurtureStats = {
  total_accounts: number;
  online_accounts: number;
  completed_accounts: number;
  current_round: number;
  total_rounds: number;
  total_actions: number;
  messages_sent: number;
  reactions_made: number;
  groups_joined: number;
  errors: number;
  next_rotation_at: string | null;
};

type OnlineAccount = {
  account_id: number;
  phone: string;
  status: string;
  actions_performed: number;
  last_action_at: string;
  last_action_type?: string;
  last_action_success?: number;
  last_action_error?: string;
  group_name?: string;
  online_at?: string;
  next_rotation_at?: string;
};

type NurtureAction = {
  id: number;
  account_id: number;
  phone: string;
  group_link: string;
  action_type: string;
  action_detail: string;
  success: number;
  error_message: string;
  created_at: string;
};

export type AccountNurtureTaskPayload = {
  id?: number;
  name: string;
  category: "account_nurture";
  behavior_mode: "account_nurture";
  description: string;
  account_group_ids: number[];
  group_links: string[];
  nurture_strategy: string;
  nurture_online_batch_size: number;
  nurture_rotation_interval_minutes: number;
  nurture_online_duration_minutes: number;
  nurture_actions_config: {
    send_message_to_group: boolean;
    react_to_messages: boolean;
    read_messages: boolean;
    reply_to_group_messages: boolean;
    join_group: boolean;
    message_generation_mode: "ai" | "template";
    ai_prompt: string;
    message_templates: string;
  };
  status: string;
};

type NurtureTaskRow = {
  id: number;
  name: string;
  category: string;
  behavior_mode: string;
  description?: string;
  account_group_ids?: string;
  group_links?: string | string[];
  nurture_strategy?: string;
  nurture_online_batch_size?: number;
  nurture_rotation_interval_minutes?: number;
  nurture_online_duration_minutes?: number;
  nurture_actions_config?: string;
  status: string;
};

type Props = {
  open: boolean;
  apiBase: string;
  accounts: Account[];
  accountGroups: AccountGroup[];
  tgResources: TgResource[];
  editingTask?: NurtureTaskRow | null;
  saving?: boolean;
  starting?: boolean;
  statusChanging?: boolean;
  onClose: () => void;
  onSave: (payload: AccountNurtureTaskPayload) => Promise<{ ok: boolean; id?: number | null } | void>;
  onSaveAndStart: (payload: AccountNurtureTaskPayload) => Promise<{ ok: boolean; id?: number | null } | void>;
  onSetStatus?: (taskId: number, status: "running" | "stopped") => Promise<void>;
};

type DialogTab = "basic" | "groups" | "status" | "actions";
const RESOURCE_PICKER_PAGE_SIZE = 30;
const ACTION_LOG_PAGE_SIZE = 20;
const ACTION_LOG_GRID_COLUMNS = "132px 128px minmax(170px, 0.8fr) 88px 72px minmax(0, 2.4fr)";
const NURTURE_ACTION_TYPE_KEYS: Record<string, string> = {
  send_message_to_group: "accountNurtureDialog.sendMessage",
  react: "accountNurtureDialog.reactMessages",
  read_messages: "accountNurtureDialog.readMessages",
  reply_to_group_messages: "accountNurtureDialog.replyMessages",
  join_group: "accountNurtureDialog.joinGroups",
};

function formatNurtureActionType(actionType: string, t: (key: string, params?: Record<string, string | number>) => string) {
  const key = NURTURE_ACTION_TYPE_KEYS[actionType];
  return key ? t(key) : actionType;
}

function renderNurtureLastAction(account: OnlineAccount, t: (key: string, params?: Record<string, string | number>) => string) {
  if (!account.last_action_type) {
    return account.actions_performed > 0 ? t("accountNurtureDialog.actionTimes", { count: account.actions_performed }) : "-";
  }
  const label = formatNurtureActionType(account.last_action_type, t);
  const status = account.last_action_success === 0 ? t("accountNurtureDialog.failed") : t("accountNurtureDialog.success");
  return `${label} · ${status}`;
}

function formatNurtureTime(value: string | null | undefined, language: AppLanguage) {
  if (!value) return "-";
  const normalized = value.includes("T") ? value : value.replace(" ", "T");
  const hasTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/.test(normalized);
  const date = new Date(hasTimezone ? normalized : `${normalized}Z`);
  return Number.isNaN(date.getTime()) ? "-" : date.toLocaleString(language);
}

function TrashMiniIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="16" viewBox="0 0 24 24" width="16">
      <path d="M8 7h8" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" />
      <path d="M10 7V5.8h4V7" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" />
      <path d="M6.8 7.4h10.4l-.9 10.1a1 1 0 0 1-1 .9H8.7a1 1 0 0 1-1-.9L6.8 7.4Z" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.8" />
    </svg>
  );
}

export function AccountNurtureTaskDialog({
  open,
  apiBase,
  accounts,
  accountGroups,
  tgResources,
  editingTask,
  saving: externalSaving,
  starting: externalStarting,
  statusChanging = false,
  onClose,
  onSave,
  onSaveAndStart,
  onSetStatus,
}: Props) {
  const { language, t } = useI18n();
  const [activeTab, setActiveTab] = useState<DialogTab>("basic");
  const [taskName, setTaskName] = useState("");
  const [strategy, setStrategy] = useState("moderate");
  const [batchSize, setBatchSize] = useState(15);
  const [rotationInterval, setRotationInterval] = useState(60);
  const [onlineDuration, setOnlineDuration] = useState(45);
  const [selectedGroupIds, setSelectedGroupIds] = useState<number[]>([]);
  const [selectedGroupOptions, setSelectedGroupOptions] = useState<string[]>([]);
  const [groupRows, setGroupRows] = useState<GroupRow[]>([]);
  const [sendMessage, setSendMessage] = useState(true);
  const [readMessages, setReadMessages] = useState(true);
  const [reactToMessages, setReactToMessages] = useState(true);
  const [replyToMessages, setReplyToMessages] = useState(false);
  const [joinGroup, setJoinGroup] = useState(false);
  const [messageMode, setMessageMode] = useState<"ai" | "template">("ai");
  const [aiPrompt, setAiPrompt] = useState(t("accountNurtureDialog.defaultAiPrompt"));
  const [messageTemplates, setMessageTemplates] = useState(t("accountNurtureDialog.defaultTemplates"));
  const [validationError, setValidationError] = useState("");
  const [groupImportOpen, setGroupImportOpen] = useState(false);
  const [groupImportText, setGroupImportText] = useState("");
  const [resourcePickerOpen, setResourcePickerOpen] = useState(false);
  const [resourcePickerItems, setResourcePickerItems] = useState<TgResource[]>([]);
  const [resourcePickerSearch, setResourcePickerSearch] = useState("");
  const [resourcePickerTagFilter, setResourcePickerTagFilter] = useState<string[]>([]);
  const [resourcePickerTags, setResourcePickerTags] = useState<Array<{ id: number; name: string }>>([]);
  const [resourcePickerSelected, setResourcePickerSelected] = useState<Set<number>>(new Set());
  const [resourcePickerPage, setResourcePickerPage] = useState(1);
  
  // 运行时数据状态
  const [nurtureStats, setNurtureStats] = useState<NurtureStats | null>(null);
  const [onlineAccounts, setOnlineAccounts] = useState<OnlineAccount[]>([]);
  const [nurtureActions, setNurtureActions] = useState<NurtureAction[]>([]);
  const [actionsFilter, setActionsFilter] = useState<"all" | "success" | "failed">("all");
  const [actionTypeFilter, setActionTypeFilter] = useState<string>("all");
  const [actionLogPage, setActionLogPage] = useState(1);
  const [statsLoading, setStatsLoading] = useState(false);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [refreshInterval, setRefreshInterval] = useState<number | null>(null);

  // 重置表单或加载编辑数据
  useEffect(() => {
    if (open) {
      setActiveTab("basic");
      setValidationError("");
      setGroupImportOpen(false);
      setGroupImportText("");
      setResourcePickerOpen(false);
      setResourcePickerItems([]);
      setResourcePickerSearch("");
      setResourcePickerTagFilter([]);
      setResourcePickerTags([]);
      setResourcePickerSelected(new Set());
      setResourcePickerPage(1);
      setActionsFilter("all");
      setActionTypeFilter("all");
      setActionLogPage(1);

      if (editingTask) {
        // 编辑模式：加载现有数据
        setTaskName(editingTask.name || "");
        setStrategy(editingTask.nurture_strategy || "moderate");
        setBatchSize(editingTask.nurture_online_batch_size || 15);
        setRotationInterval(editingTask.nurture_rotation_interval_minutes || 60);
        setOnlineDuration(editingTask.nurture_online_duration_minutes || 45);

        // 解析账号组
        try {
          let groupIds: number[] = [];
          if (typeof editingTask.account_group_ids === 'string') {
            groupIds = JSON.parse(editingTask.account_group_ids);
          } else if (Array.isArray(editingTask.account_group_ids)) {
            groupIds = editingTask.account_group_ids;
          }

          if (Array.isArray(groupIds) && groupIds.length > 0) {
            setSelectedGroupIds(groupIds);
            setSelectedGroupOptions(groupIds.map(String));
          } else {
            setSelectedGroupIds([]);
            setSelectedGroupOptions([]);
          }
        } catch {
          setSelectedGroupIds([]);
          setSelectedGroupOptions([]);
        }

        // 解析群组链接
        try {
          let links: string[] = [];
          if (Array.isArray(editingTask.group_links)) {
            links = editingTask.group_links;
          } else if (typeof editingTask.group_links === 'string') {
            links = JSON.parse(editingTask.group_links);
          }
          if (Array.isArray(links)) {
            const resourceByLink = new Map<string, TgResource>();
            for (const resource of tgResources) {
              const linkKey = String(resource.link || "").trim();
              const displayLinkKey = String(resource.display_link || "").trim();
              if (linkKey) resourceByLink.set(linkKey, resource);
              if (displayLinkKey) resourceByLink.set(displayLinkKey, resource);
            }
            setGroupRows(links.map((rawLink, idx) => {
              const link = String(rawLink || "").trim();
              const resource = resourceByLink.get(link);
              return {
                id: idx + 1,
                link,
                title: resource?.title || "-",
                kind: resource?.kind || "group",
                member_count: resource?.member_count || 0,
              };
            }));
          } else {
            setGroupRows([]);
          }
        } catch {
          setGroupRows([]);
        }

        // 解析养号动作配置
        try {
          const config = editingTask.nurture_actions_config ? JSON.parse(editingTask.nurture_actions_config) : {};
          setSendMessage(config.send_message_to_group ?? true);
          setReadMessages(config.read_messages ?? true);
          setReactToMessages(config.react_to_messages ?? true);
          setReplyToMessages(config.reply_to_group_messages ?? false);
          setJoinGroup(config.join_group ?? false);
          setMessageMode(config.message_generation_mode || "ai");
          setAiPrompt(config.ai_prompt || t("accountNurtureDialog.defaultAiPrompt"));
          setMessageTemplates(config.message_templates || t("accountNurtureDialog.defaultTemplates"));
        } catch {
          setSendMessage(true);
          setReadMessages(true);
          setReactToMessages(true);
          setReplyToMessages(false);
          setJoinGroup(false);
          setMessageMode("ai");
          setAiPrompt(t("accountNurtureDialog.defaultAiPrompt"));
          setMessageTemplates(t("accountNurtureDialog.defaultTemplates"));
        }
      } else {
        // 新建模式：重置为默认值
        setTaskName("");
        setStrategy("moderate");
        setBatchSize(15);
        setRotationInterval(60);
        setOnlineDuration(45);
        setSelectedGroupIds([]);
        setSelectedGroupOptions([]);
        setGroupRows([]);
        setSendMessage(true);
        setReadMessages(true);
        setReactToMessages(true);
        setReplyToMessages(false);
        setJoinGroup(false);
        setMessageMode("ai");
        setAiPrompt(t("accountNurtureDialog.defaultAiPrompt"));
        setMessageTemplates(t("accountNurtureDialog.defaultTemplates"));
      }
    }
  }, [open, editingTask?.id]);

  // 计算选中的账号总数
  const selectedAccountCount = useMemo(() => {
    return accountGroups
      .filter(g => selectedGroupIds.includes(g.id))
      .reduce((sum, g) => sum + g.account_count, 0);
  }, [accountGroups, selectedGroupIds]);

  const filteredResourcePickerItems = useMemo(() => {
    let list = resourcePickerItems;
    if (resourcePickerTagFilter.length > 0) {
      list = list.filter(
        (item) => item.tag_ids && item.tag_ids.some(id => resourcePickerTagFilter.includes(String(id)))
      );
    }
    const term = resourcePickerSearch.trim().toLowerCase();
    if (term) {
      list = list.filter(
        (item) =>
          (item.display_link || item.link || "").toLowerCase().includes(term) ||
          (item.title || "").toLowerCase().includes(term),
      );
    }
    return list;
  }, [resourcePickerItems, resourcePickerTagFilter, resourcePickerSearch]);

  const resourcePickerTotalPages = Math.max(
    1,
    Math.ceil(filteredResourcePickerItems.length / RESOURCE_PICKER_PAGE_SIZE),
  );
  const resourcePickerCurrentPage = Math.min(
    resourcePickerPage,
    resourcePickerTotalPages,
  );
  const pagedResourcePickerItems = useMemo(
    () =>
      filteredResourcePickerItems.slice(
        (resourcePickerCurrentPage - 1) * RESOURCE_PICKER_PAGE_SIZE,
        resourcePickerCurrentPage * RESOURCE_PICKER_PAGE_SIZE,
      ),
    [filteredResourcePickerItems, resourcePickerCurrentPage],
  );

  const filteredNurtureActions = useMemo(
    () =>
      nurtureActions.filter((action) => {
        if (actionsFilter === "success" && !action.success) return false;
        if (actionsFilter === "failed" && action.success) return false;
        if (actionTypeFilter !== "all" && action.action_type !== actionTypeFilter) return false;
        return true;
      }),
    [nurtureActions, actionsFilter, actionTypeFilter],
  );
  const actionLogTotalPages = Math.max(1, Math.ceil(filteredNurtureActions.length / ACTION_LOG_PAGE_SIZE));
  const actionLogCurrentPage = Math.min(actionLogPage, actionLogTotalPages);
  const pagedNurtureActions = useMemo(
    () =>
      filteredNurtureActions.slice(
        (actionLogCurrentPage - 1) * ACTION_LOG_PAGE_SIZE,
        actionLogCurrentPage * ACTION_LOG_PAGE_SIZE,
      ),
    [filteredNurtureActions, actionLogCurrentPage],
  );



  // 验证表单
  const validateForm = (): string => {
    if (!taskName.trim()) return t("accountNurtureDialog.taskNameRequired");
    if (selectedGroupIds.length === 0) return t("accountNurtureDialog.groupRequired");
    if (groupRows.length === 0) return t("accountNurtureDialog.targetGroupRequired");
    if (!sendMessage && !readMessages && !reactToMessages && !replyToMessages && !joinGroup) {
      return t("accountNurtureDialog.actionRequired");
    }
    if (batchSize < 10 || batchSize > 50) return t("accountNurtureDialog.batchSizeInvalid");
    if (rotationInterval < 30 || rotationInterval > 120) return t("accountNurtureDialog.rotationIntervalInvalid");
    if (messageMode === "ai" && !aiPrompt.trim()) return t("accountNurtureDialog.aiPromptRequired");
    if (messageMode === "template" && !messageTemplates.trim()) return t("accountNurtureDialog.templateRequired");
    return "";
  };

  // 保存任务
  const handleSave = async (nextStatus: "draft" | "running") => {
    const error = validateForm();
    if (error) {
      setValidationError(error);
      return;
    }

    setValidationError("");

    try {
      const payload: AccountNurtureTaskPayload = {
        id: editingTask?.id,
        name: taskName.trim(),
        category: "account_nurture",
        behavior_mode: "account_nurture",
        description: "",
        account_group_ids: selectedGroupIds,
        group_links: groupRows.map(r => r.link),
        nurture_strategy: strategy,
        nurture_online_batch_size: batchSize,
        nurture_rotation_interval_minutes: rotationInterval,
        nurture_online_duration_minutes: onlineDuration,
        nurture_actions_config: {
          send_message_to_group: sendMessage,
          react_to_messages: reactToMessages,
          read_messages: readMessages,
          reply_to_group_messages: replyToMessages,
          join_group: joinGroup,
          message_generation_mode: messageMode,
          ai_prompt: aiPrompt.trim(),
          message_templates: messageTemplates.trim(),
        },
        status: nextStatus,
      };

      if (nextStatus === "running") {
        await onSaveAndStart(payload);
      } else {
        await onSave(payload);
      }
    } catch (error) {
      console.error("保存养号任务失败:", error);
      setValidationError(error instanceof Error ? error.message : t("accountNurtureDialog.saveFailed"));
    }
  };

  const handleToggleStatus = async () => {
    if (editingTask?.id && onSetStatus) {
      await onSetStatus(editingTask.id, editingTask.status === "running" ? "stopped" : "running");
      return;
    }
    await handleSave("running");
  };

  // 加载养号任务运行时数据
  async function loadNurtureStats() {
    if (!editingTask?.id) return;
    setStatsLoading(true);
    try {
      const [statusRes, actionsRes] = await Promise.all([
        fetch(`${apiBase}/api/tasks/nurture/${editingTask.id}/status`),
        fetch(`${apiBase}/api/tasks/nurture/${editingTask.id}/actions?limit=100`)
      ]);
      
      if (statusRes.ok) {
        const statusData = await statusRes.json();
        if (statusData.ok) {
          setNurtureStats(statusData.stats);
          setOnlineAccounts(statusData.online_accounts || []);
        }
      }
      
      if (actionsRes.ok) {
        const actionsData = await actionsRes.json();
        if (actionsData.ok) {
          setNurtureActions(actionsData.items || []);
        }
      }
    } catch (error) {
      console.error("加载养号统计失败:", error);
    } finally {
      setStatsLoading(false);
    }
  }

  // 当切换到运行状态或行为日志 Tab 时加载数据
  useEffect(() => {
    if (open && editingTask?.id && (activeTab === "status" || activeTab === "actions")) {
      void loadNurtureStats();
    }
  }, [open, editingTask?.id, activeTab]);

  useEffect(() => {
    setActionLogPage(1);
  }, [actionsFilter, actionTypeFilter]);

  // 自动刷新
  useEffect(() => {
    if (open && editingTask?.id && autoRefresh && (activeTab === "status" || activeTab === "actions")) {
      const interval = setInterval(() => {
        void loadNurtureStats();
      }, 30000); // 30秒
      setRefreshInterval(interval);
      return () => {
        clearInterval(interval);
        setRefreshInterval(null);
      };
    } else {
      if (refreshInterval) {
        clearInterval(refreshInterval);
        setRefreshInterval(null);
      }
    }
  }, [open, editingTask?.id, autoRefresh, activeTab]);

  // 账号组选择变化
  const handleGroupSelectionChange = (selectedOptions: string[]) => {
    setSelectedGroupOptions(selectedOptions);
    const ids = selectedOptions
      .map(opt => {
        const group = accountGroups.find(g => `${g.id}` === opt);
        return group?.id;
      })
      .filter((id): id is number => id !== undefined);
    setSelectedGroupIds(ids);
  };

  // 打开资源选择器
  async function openResourcePicker() {
    setResourcePickerOpen(true);
    setResourcePickerSearch("");
    setResourcePickerTagFilter([]);
    setResourcePickerSelected(new Set());
    setResourcePickerPage(1);
    try {
      const [resourceResponse, tagResponse] = await Promise.all([
        fetch(`${apiBase}/api/tg-resources/for-sending?kind=group`),
        fetch(`${apiBase}/api/tg-resource-categories`),
      ]);
      if (resourceResponse.ok) {
        const data = await resourceResponse.json();
        setResourcePickerItems(data.items || []);
      }
      if (tagResponse.ok) {
        const data = await tagResponse.json();
        setResourcePickerTags(data.items || []);
      }
    } catch (error) {
      console.error("加载群组资源失败:", error);
      setResourcePickerItems([]);
      setResourcePickerTags([]);
    }
  }

  // 确认选择资源
  function confirmResourcePicker() {
    const selected = resourcePickerItems.filter(item => resourcePickerSelected.has(item.id));
    const newRows: GroupRow[] = selected.map(item => ({
      id: Date.now() + Math.random(),
      link: item.display_link || item.link,
      title: item.title || item.display_link,
      kind: item.kind,
      member_count: Number(item.member_count || 0),
    }));
    
    // 去重
    const existingLinks = new Set(groupRows.map(r => r.link));
    const uniqueRows = newRows.filter(r => !existingLinks.has(r.link));
    
    setGroupRows([...groupRows, ...uniqueRows]);
    setResourcePickerOpen(false);
  }

  function applyGroupImport() {
    const links = groupImportText
      .split(/[\n,，]+/)
      .map((line) => line.trim())
      .filter(Boolean);
    if (!links.length) return;
    const existingLinks = new Set(groupRows.map((r) => r.link));
    const newRows: GroupRow[] = links
      .filter((link) => !existingLinks.has(link))
      .map((link, index) => ({
        id: Date.now() + index,
        link,
        title: link.replace(/^https?:\/\//i, "").replace(/^t\.me\//i, "") || t("accountNurtureDialog.unnamedGroup"),
        kind: "group",
        member_count: 0,
      }));
    if (newRows.length) setGroupRows([...groupRows, ...newRows]);
    setGroupImportText("");
    setGroupImportOpen(false);
  }

  // 删除群组行
  function removeGroupRow(id: number) {
    setGroupRows(groupRows.filter(r => r.id !== id));
  }

  // 切换资源选择
  function toggleResourceSelection(id: number) {
    const newSet = new Set(resourcePickerSelected);
    if (newSet.has(id)) {
      newSet.delete(id);
    } else {
      newSet.add(id);
    }
    setResourcePickerSelected(newSet);
  }

  const busy = Boolean(externalSaving || externalStarting || statusChanging);
  const statusButtonLabel = editingTask?.id
    ? editingTask.status === "running"
      ? statusChanging ? t("taskDialog.stopping") : t("common.stop")
      : statusChanging ? t("taskDialog.starting") : t("common.start")
    : externalStarting ? t("taskDialog.starting") : t("common.start");

  return (
    <>
      <Dialog open={open} modalType="modal" onOpenChange={(_, data) => !data.open && onClose()}>
        <DialogSurface className="account-nurture-dialog-surface">
          <DialogBody>
            <DialogTitle>{editingTask ? t("accountNurtureDialog.editTitle") : t("accountNurtureDialog.newTitle")}</DialogTitle>
            <DialogContent className="account-nurture-dialog-content">
              <TabList className="group-message-tab-list" selectedValue={activeTab} onTabSelect={(_, data) => setActiveTab(data.value as DialogTab)}>
                <Tab value="basic">{t("accountNurtureDialog.basicTab")}</Tab>
                <Tab value="groups">{t("accountNurtureDialog.groupsTab", { count: groupRows.length })}</Tab>
                {editingTask?.id && <Tab value="status">{t("accountNurtureDialog.statusTab")}</Tab>}
                {editingTask?.id && <Tab value="actions">{t("accountNurtureDialog.actionsTab", { count: nurtureActions.length })}</Tab>}
              </TabList>

              <div className="account-nurture-tab-content">
                {validationError && (
                  <div style={{ marginBottom: "12px", padding: "8px 12px", background: "#fff4f4", border: "1px solid #ffcccc", borderRadius: "4px", color: "#cc0000", fontSize: "13px" }}>
                    {validationError}
                  </div>
                )}
                {activeTab === "basic" && (
                  <section className="gmt-basic-flat">
                    <div className="gmt-block">
                      <label className="gmt-field-full">
                        <span className="task-field-label">{t("taskDialog.taskName")} <span className="required-mark">*</span></span>
                        <Input
                          className="task-field-input"
                          placeholder={t("accountNurtureDialog.taskNamePlaceholder")}
                          value={taskName}
                          onChange={(_, d) => setTaskName(d.value)}
                        />
                      </label>
                    </div>

                    <div className="gmt-block">
                      <div className="gmt-block-head">
                        <h3 className="gmt-block-title">{t("accountNurtureDialog.configTitle")}</h3>
                      </div>
                      <div className="gmt-row" style={{ display: "grid", gridTemplateColumns: "repeat(4, minmax(0, 1fr))", gap: "12px" }}>
                        <label className="gmt-field">
                          <span className="task-field-label">{t("accountNurtureDialog.strategy")} <span className="required-mark">*</span></span>
                          <select
                            className="task-field-select"
                            value={strategy}
                            onChange={(e) => setStrategy(e.target.value)}
                          >
                            <option value="conservative">{t("accountNurtureDialog.conservativeOption")}</option>
                            <option value="moderate">{t("accountNurtureDialog.moderateOption")}</option>
                            <option value="aggressive">{t("accountNurtureDialog.aggressiveOption")}</option>
                          </select>
                        </label>

                        <label className="gmt-field">
                          <span className="task-field-label">{t("accountNurtureDialog.batchSize")} <span className="required-mark">*</span></span>
                          <Input
                            className="task-field-input"
                            type="number"
                            min={10}
                            max={50}
                            value={String(batchSize)}
                            onChange={(_, d) => setBatchSize(Math.max(10, Number(d.value) || 15))}
                          />
                        </label>

                        <label className="gmt-field">
                          <span className="task-field-label">{t("accountNurtureDialog.rotationInterval")} <span className="required-mark">*</span></span>
                          <Input
                            className="task-field-input"
                            type="number"
                            min={30}
                            max={120}
                            value={String(rotationInterval)}
                            onChange={(_, d) => setRotationInterval(Math.max(30, Number(d.value) || 60))}
                          />
                        </label>

                      </div>
                    </div>

                    <div className="gmt-block">
                      <div className="gmt-block-head">
                        <h3 className="gmt-block-title">{t("accountNurtureDialog.accountGroups")} <span className="required-mark">*</span></h3>
                      </div>
                      <div className="gmt-row">
                        <label className="gmt-field-full">
                          <Combobox
                            multiselect
                            placeholder={t("accountNurtureDialog.selectAccountGroups")}
                            value={selectedGroupIds.length > 0 ? t("accountNurtureDialog.selectedGroups", { groups: selectedGroupIds.length, accounts: selectedAccountCount }) : ""}
                            selectedOptions={selectedGroupOptions}
                            onOptionSelect={(_, data) => handleGroupSelectionChange(data.selectedOptions)}
                          >
                            {accountGroups.map((group) => (
                              <Option key={group.id} value={`${group.id}`} text={t("accountNurtureDialog.groupAccountCount", { name: group.name, count: group.account_count })}>
                                {t("accountNurtureDialog.groupAccountCount", { name: group.name, count: group.account_count })}
                              </Option>
                            ))}
                          </Combobox>
                        </label>
                      </div>
                    </div>

                    <div className="gmt-block">
                      <div className="gmt-block-head">
                        <h3 className="gmt-block-title">{t("accountNurtureDialog.interactionTypes")} <span className="required-mark">*</span></h3>
                      </div>
                      <div className="gmt-row">
                        <div style={{ display: "flex", gap: "16px", flexWrap: "wrap" }}>
                          <Checkbox
                            checked={sendMessage}
                            onChange={(_, d) => setSendMessage(d.checked === true)}
                            label={t("accountNurtureDialog.sendMessage")}
                          />
                          <Checkbox
                            checked={readMessages}
                            onChange={(_, d) => setReadMessages(d.checked === true)}
                            label={t("accountNurtureDialog.readMessages")}
                          />
                          <Checkbox
                            checked={reactToMessages}
                            onChange={(_, d) => setReactToMessages(d.checked === true)}
                            label={t("accountNurtureDialog.reactMessages")}
                          />
                          <Checkbox
                            checked={replyToMessages}
                            onChange={(_, d) => setReplyToMessages(d.checked === true)}
                            label={t("accountNurtureDialog.replyMessages")}
                          />
                          <Checkbox
                            checked={joinGroup}
                            onChange={(_, d) => setJoinGroup(d.checked === true)}
                            label={t("accountNurtureDialog.joinGroups")}
                          />
                        </div>
                      </div>
                    </div>

                    <div className="gmt-block">
                      <div className="gmt-block-head">
                        <h3 className="gmt-block-title">
                          {t("accountNurtureDialog.messageGeneration", { mode: messageMode === "ai" ? t("accountNurtureDialog.aiPromptMode") : t("accountNurtureDialog.templateMode") })}{" "}
                          <span className="required-mark">*</span>
                        </h3>
                        <Toolbar
                          className="monitor-task-flat-toolbar"
                          aria-label={t("accountNurtureDialog.messageModeLabel")}
                        >
                          <Checkbox
                            checked={messageMode === "ai"}
                            label={t("accountNurtureDialog.aiGenerate")}
                            onChange={(_, d) => {
                              if (d.checked) setMessageMode("ai");
                            }}
                          />
                          <Checkbox
                            checked={messageMode === "template"}
                            label={t("accountNurtureDialog.useTemplate")}
                            onChange={(_, d) => {
                              if (d.checked) setMessageMode("template");
                            }}
                          />
                        </Toolbar>
                      </div>
                      {messageMode === "ai" ? (
                        <div className="gmt-row">
                          <label className="gmt-field-full">
                            <Textarea
                              className="monitor-task-flat-textarea"
                              placeholder={t("accountNurtureDialog.aiPromptPlaceholder")}
                              rows={4}
                              value={aiPrompt}
                              onChange={(_, d) => setAiPrompt(d.value)}
                            />
                          </label>
                        </div>
                      ) : (
                        <div className="gmt-row">
                          <label className="gmt-field-full">
                            <Textarea
                              className="monitor-task-flat-textarea"
                              placeholder={t("accountNurtureDialog.templatePlaceholder")}
                              rows={6}
                              value={messageTemplates}
                              onChange={(_, d) => setMessageTemplates(d.value)}
                            />
                          </label>
                        </div>
                      )}
                    </div>
                  </section>
                )}

                {activeTab === "groups" && (
                  <section className="group-message-section group-message-tab-panel group-message-list-panel account-nurture-group-panel">
                    <div className="monitor-task-group-toolbar">
                      <Button onClick={() => setGroupImportOpen(true)}>
                        {t("accountNurtureDialog.externalImport")}
                      </Button>
                      <Button appearance="secondary" onClick={() => void openResourcePicker()}>
                        {t("accountNurtureDialog.chooseFromLibrary")}
                      </Button>
                    </div>
                    <div className="customers-table account-nurture-group-table">
                      <div className="customers-table-header account-nurture-group-table-row">
                        <span>{t("taskDialog.groupLink")}</span>
                        <span>{t("taskDialog.groupName")}</span>
                        <span>{t("accountNurtureDialog.memberCount")}</span>
                        <span>{t("taskDialog.actions")}</span>
                      </div>
                      <div className="customers-table-body">
                        {groupRows.length === 0 ? (
                          <div className="customers-table-empty">
                            {t("accountNurtureDialog.noGroups")}
                          </div>
                        ) : (
                          groupRows.map((item) => (
                            <div className="customers-table-row account-nurture-group-table-row" key={item.id}>
                              <span className="customers-cell-ellipsis" title={item.link}>{item.link}</span>
                              <span className="customers-cell-ellipsis" title={item.title}>{item.title}</span>
                              <span>{item.member_count || 0}</span>
                              <span className="customers-cell-actions">
                                <button
                                  className="group-message-table-icon delete"
                                  onClick={() => removeGroupRow(item.id)}
                                  title={t("common.delete")}
                                  type="button"
                                >
                                  <TrashMiniIcon />
                                </button>
                              </span>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  </section>
                )}

                {activeTab === "status" && editingTask?.id && (
                  <section className="group-message-section group-message-tab-panel account-nurture-runtime-panel">
                    <div className="group-message-list-actions account-nurture-runtime-toolbar">
                      <div className="account-nurture-refresh-toggle">
                        <input
                          type="checkbox"
                          checked={autoRefresh}
                          onChange={(e) => setAutoRefresh(e.target.checked)}
                        />
                        <span>{t("accountNurtureDialog.autoRefresh30")}</span>
                      </div>
                      <Button
                        appearance="secondary"
                        disabled={statsLoading}
                        onClick={() => void loadNurtureStats()}
                      >
                        {statsLoading ? t("accountNurtureDialog.refreshing") : t("accountNurtureDialog.refresh")}
                      </Button>
                    </div>

                    {statsLoading && !nurtureStats ? (
                      <div className="customers-table-empty">{t("accountNurtureDialog.loading")}</div>
                    ) : !nurtureStats ? (
                      <div className="customers-table-empty">{t("accountNurtureDialog.noRuntimeData")}</div>
                    ) : (
                      <>
                        <div className="nurture-stats-grid">
                          <div className="nurture-stat-card">
                            <div className="nurture-stat-label">{t("accountNurtureDialog.accountProgress")}</div>
                            <div className="nurture-stat-value">{nurtureStats.completed_accounts || 0}/{nurtureStats.total_accounts}</div>
                            <div className="nurture-stat-detail">{t("accountNurtureDialog.onlineRound", { online: nurtureStats.online_accounts || 0, current: nurtureStats.current_round || 0, total: nurtureStats.total_rounds || 0 })}</div>
                          </div>
                          <div className="nurture-stat-card">
                            <div className="nurture-stat-label">{t("accountNurtureDialog.totalActions")}</div>
                            <div className="nurture-stat-value">{t("accountNurtureDialog.actionTimes", { count: nurtureStats.total_actions })}</div>
                          </div>
                          <div className="nurture-stat-card">
                            <div className="nurture-stat-label">{t("accountNurtureDialog.actionDistribution")}</div>
                            <div className="nurture-stat-detail">
                              {t("accountNurtureDialog.actionDistributionDetail", { messages: nurtureStats.messages_sent, reactions: nurtureStats.reactions_made, joins: nurtureStats.groups_joined })}
                            </div>
                          </div>
                          <div className="nurture-stat-card">
                            <div className="nurture-stat-label">{t("accountNurtureDialog.nextRotation")}</div>
                            <div className="nurture-stat-value">
                              {formatNurtureTime(nurtureStats.next_rotation_at, language)}
                            </div>
                          </div>
                        </div>

                        <div className="customers-table account-nurture-runtime-table">
                          <div className="customers-table-header account-nurture-runtime-table-row">
                            <span>{t("accountNurtureDialog.account")}</span>
                            <span>{t("taskDialog.status")}</span>
                            <span>{t("accountNurtureDialog.latestAction")}</span>
                            <span>{t("accountNurtureDialog.onlineAt")}</span>
                            <span>{t("accountNurtureDialog.lastActionAt")}</span>
                          </div>
                          <div className="customers-table-body">
                            {onlineAccounts.length === 0 ? (
                              <div className="customers-table-empty">{t("accountNurtureDialog.noOnlineAccounts")}</div>
                            ) : (
                              onlineAccounts.map((account) => (
                                <div className="customers-table-row account-nurture-runtime-table-row" key={account.account_id}>
                                  <span className="customers-cell-ellipsis" title={String(account.phone || account.account_id)}>{account.phone || account.account_id}</span>
                                  <span className="customers-cell-ellipsis" title={account.status}>{account.status}</span>
                                  <span className="customers-cell-ellipsis" title={account.last_action_error || renderNurtureLastAction(account, t)}>{renderNurtureLastAction(account, t)}</span>
                                  <span>{formatNurtureTime(account.online_at, language)}</span>
                                  <span>{formatNurtureTime(account.last_action_at, language)}</span>
                                </div>
                              ))
                            )}
                          </div>
                        </div>
                      </>
                    )}
                  </section>
                )}

                {activeTab === "actions" && editingTask?.id && (
                  <section className="group-message-section group-message-tab-panel">
                    <div className="group-message-list-actions account-nurture-runtime-toolbar">
                      <select
                        className="task-field-select account-nurture-action-select"
                        value={actionsFilter}
                        onChange={(e) => {
                          setActionsFilter(e.target.value as "all" | "success" | "failed");
                          setActionLogPage(1);
                        }}
                      >
                        <option value="all">{t("accountNurtureDialog.all")}</option>
                        <option value="success">{t("accountNurtureDialog.success")}</option>
                        <option value="failed">{t("accountNurtureDialog.failed")}</option>
                      </select>
                      <select
                        className="task-field-select account-nurture-action-select"
                        value={actionTypeFilter}
                        onChange={(e) => {
                          setActionTypeFilter(e.target.value);
                          setActionLogPage(1);
                        }}
                      >
                        <option value="all">{t("accountNurtureDialog.allActions")}</option>
                        <option value="send_message_to_group">{t("accountNurtureDialog.sendMessage")}</option>
                        <option value="react">{t("accountNurtureDialog.reactMessages")}</option>
                        <option value="read_messages">{t("accountNurtureDialog.readMessages")}</option>
                        <option value="reply_to_group_messages">{t("accountNurtureDialog.replyMessages")}</option>
                        <option value="join_group">{t("accountNurtureDialog.joinGroups")}</option>
                      </select>
                      <div className="account-nurture-refresh-toggle">
                        <input
                          type="checkbox"
                          checked={autoRefresh}
                          onChange={(e) => setAutoRefresh(e.target.checked)}
                        />
                        <span>{t("accountNurtureDialog.autoRefresh30")}</span>
                      </div>
                      <Button
                        appearance="secondary"
                        disabled={statsLoading}
                        onClick={() => void loadNurtureStats()}
                      >
                        {statsLoading ? t("accountNurtureDialog.refreshing") : t("accountNurtureDialog.refresh")}
                      </Button>
                    </div>

                    <div className="customers-table account-nurture-action-table">
                      <div className="account-nurture-action-table-header account-nurture-action-table-row" style={{ gridTemplateColumns: ACTION_LOG_GRID_COLUMNS }}>
                        <span>{t("accountNurtureDialog.time")}</span>
                        <span>{t("accountNurtureDialog.account")}</span>
                        <span>{t("taskDialog.groupLink")}</span>
                        <span>{t("accountNurtureDialog.actionType")}</span>
                        <span>{t("taskDialog.status")}</span>
                        <span>{t("accountNurtureDialog.detailOrError")}</span>
                      </div>
                      <div className="customers-table-body">
                        {filteredNurtureActions.length === 0 ? (
                          <div className="customers-table-empty">
                            {t("accountNurtureDialog.noActionLogs")}
                          </div>
                        ) : (
                          pagedNurtureActions.map((action) => (
                            <div className="account-nurture-action-table-data-row account-nurture-action-table-row" key={action.id} style={{ gridTemplateColumns: ACTION_LOG_GRID_COLUMNS }}>
                              <span className="customers-cell-ellipsis" title={action.created_at || ""}>{formatNurtureTime(action.created_at, language)}</span>
                              <span className="customers-cell-ellipsis" title={String(action.phone || action.account_id)}>{action.phone || action.account_id}</span>
                              <span className="customers-cell-ellipsis" title={action.group_link}>{action.group_link}</span>
                              <span>{formatNurtureActionType(action.action_type, t)}</span>
                              <span>
                                <span className={`status-chip gmt-record-${action.success ? 'success' : 'failed'}`}>
                                  {action.success ? t("accountNurtureDialog.success") : t("accountNurtureDialog.failed")}
                                </span>
                              </span>
                              <span
                                className="customers-cell-ellipsis account-nurture-copy-cell"
                                title={action.error_message || action.action_detail || ''}
                                onClick={() => {
                                  const text = action.error_message || action.action_detail || '';
                                  if (text) {
                                    navigator.clipboard.writeText(text).catch(() => {});
                                  }
                                }}
                              >
                                {action.error_message || action.action_detail || '-'}
                              </span>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                    {filteredNurtureActions.length > ACTION_LOG_PAGE_SIZE && (
                      <div className="task-picker-pagination account-nurture-action-pagination">
                        <span>{t("taskDialog.pagination", { total: filteredNurtureActions.length, page: actionLogCurrentPage, totalPages: actionLogTotalPages })}</span>
                        <div className="task-picker-pagination-actions">
                          <button disabled={actionLogCurrentPage <= 1} onClick={() => setActionLogPage((page) => page - 1)} type="button">{t("taskDialog.previousPage")}</button>
                          <button disabled={actionLogCurrentPage >= actionLogTotalPages} onClick={() => setActionLogPage((page) => page + 1)} type="button">{t("taskDialog.nextPage")}</button>
                        </div>
                      </div>
                    )}
                  </section>
                )}
              </div>
            </DialogContent>
            <DialogActions>
              <Button appearance="secondary" onClick={onClose} disabled={busy}>
                {t("taskDialog.cancel")}
              </Button>
              <Button appearance="secondary" onClick={() => void handleSave("draft")} disabled={busy}>
                {externalSaving && !externalStarting ? t("taskDialog.saving") : t("taskDialog.save")}
              </Button>
              <Button appearance="primary" onClick={() => void handleToggleStatus()} disabled={busy}>
                {statusButtonLabel}
              </Button>
            </DialogActions>
          </DialogBody>
          {groupImportOpen && (
            <div className="task-inline-layer" role="presentation">
              <div className="task-inline-backdrop" onClick={() => setGroupImportOpen(false)} />
              <section
                aria-label={t("accountNurtureDialog.importGroupLinks")}
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>{t("accountNurtureDialog.importGroupLinks")}</h3>
                </div>
                <div className="task-inline-panel-body">
                  <textarea
                    className="group-message-textarea group-message-import-textarea"
                    placeholder={t("accountNurtureDialog.importGroupLinksPlaceholder")}
                    value={groupImportText}
                    onChange={(event) => setGroupImportText(event.target.value)}
                  />
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setGroupImportOpen(false)}>{t("taskDialog.cancel")}</Button>
                  <Button appearance="secondary" onClick={() => setGroupImportText("")}>{t("taskDialog.clear")}</Button>
                  <Button appearance="primary" onClick={applyGroupImport}>{t("taskDialog.import")}</Button>
                </div>
              </section>
            </div>
          )}
          {resourcePickerOpen && (
            <div className="task-inline-layer" role="presentation">
              <div className="task-inline-backdrop" onClick={() => setResourcePickerOpen(false)} />
              <section className="task-inline-panel task-inline-panel-wide" role="dialog">
                <div className="task-inline-panel-head">
                  <h3>{t("accountNurtureDialog.chooseGroupsTitle")}</h3>
                  <select
                    multiple
                    size={1}
                    className="task-field-select task-resource-picker-filter"
                    value={resourcePickerTagFilter}
                    onChange={(event) => {
                      const selected = Array.from(event.target.selectedOptions).map(opt => opt.value);
                      setResourcePickerTagFilter(selected);
                      setResourcePickerPage(1);
                    }}
                    style={{ minWidth: "150px" }}
                  >
                    {resourcePickerTags.map((tag) => (
                      <option key={tag.id} value={String(tag.id)}>
                        {tag.name}
                      </option>
                    ))}
                  </select>
                  <Input
                    className="task-resource-picker-search"
                    placeholder={t("taskDialog.searchLinkName")}
                    value={resourcePickerSearch}
                    onChange={(_, data) => {
                      setResourcePickerSearch(data.value);
                      setResourcePickerPage(1);
                    }}
                  />
                </div>
                <div className="task-inline-panel-body">
                  <div className="task-resource-picker-table task-resource-picker-table-groups account-nurture-resource-picker-table">
                    <div className="task-resource-picker-header">
                      <span>
                        <input
                          type="checkbox"
                          checked={
                            pagedResourcePickerItems.length > 0 &&
                            pagedResourcePickerItems.every((item) => resourcePickerSelected.has(item.id))
                          }
                          onChange={(e) => {
                            const ids = pagedResourcePickerItems.map((item) => item.id);
                            setResourcePickerSelected((prev) => {
                              const next = new Set(prev);
                              if (e.target.checked) {
                                for (const id of ids) next.add(id);
                              } else {
                                for (const id of ids) next.delete(id);
                              }
                              return next;
                            });
                          }}
                        />
                      </span>
                      <span>{t("taskDialog.groupLink")}</span>
                      <span>{t("taskDialog.groupName")}</span>
                      <span>{t("accountNurtureDialog.memberCount")}</span>
                    </div>
                    <div className="task-resource-picker-body">
                      {pagedResourcePickerItems.length === 0 ? (
                        <div className="task-resource-picker-empty">{t("accountNurtureDialog.noGroupResources")}</div>
                      ) : (
                        pagedResourcePickerItems.map((item) => (
                          <div className="task-resource-picker-row" key={item.id}>
                            <span>
                              <input
                                type="checkbox"
                                checked={resourcePickerSelected.has(item.id)}
                                onChange={() => toggleResourceSelection(item.id)}
                              />
                            </span>
                            <span className="group-message-table-cell-ellipsis" title={item.display_link || item.link}>{item.display_link || item.link}</span>
                            <span className="group-message-table-cell-ellipsis" title={item.title}>{item.title || "-"}</span>
                            <span>{item.member_count || 0}</span>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                  {filteredResourcePickerItems.length > RESOURCE_PICKER_PAGE_SIZE && (
                    <div className="task-picker-pagination">
                      <span>
                        {t("taskDialog.pagination", { total: filteredResourcePickerItems.length, page: resourcePickerCurrentPage, totalPages: resourcePickerTotalPages })}
                      </span>
                      <div className="task-picker-pagination-actions">
                        <button
                          disabled={resourcePickerCurrentPage <= 1}
                          onClick={() => setResourcePickerPage((page) => page - 1)}
                          type="button"
                        >
                          {t("taskDialog.previousPage")}
                        </button>
                        <button
                          disabled={resourcePickerCurrentPage >= resourcePickerTotalPages}
                          onClick={() => setResourcePickerPage((page) => page + 1)}
                          type="button"
                        >
                          {t("taskDialog.nextPage")}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setResourcePickerOpen(false)}>{t("taskDialog.cancel")}</Button>
                  <Button appearance="primary" onClick={confirmResourcePicker}>
                    {t("accountNurtureDialog.confirmSelected", { count: resourcePickerSelected.size })}
                  </Button>
                </div>
              </section>
            </div>
          )}
        </DialogSurface>
      </Dialog>
    </>
  );
}
