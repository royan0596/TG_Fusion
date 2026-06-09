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
  Input,
  Tab,
  TabList,
  Toolbar,
  ToolbarButton,
  Tooltip,
} from "@fluentui/react-components";

type Account = {
  id: number;
  group_id: number | null;
  phone: string;
  display_name: string;
  group_name: string;
  status?: string;
};
type AccountGroup = { id: number; name: string };
type TaskGroupDraft = {
  group_link: string;
  group_name: string;
  member_count: number;
  account_ids: number[];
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
  status: string;
};

type TaskConversation = {
  id: number;
  task_id: number;
  source_group_link: string;
  source_group_name?: string;
  hit_keyword: string;
  target_display_name: string;
  status: string;
  updated_at: string;
};
type ForwardRecord = {
  id: number;
  task_id: number;
  group_name: string;
  group_link: string;
  keyword: string;
  target_name: string;
  status: string;
  error_message: string;
  updated_at: string;
};
type KnowledgeBase = { id: number; name: string; content: string; is_default: boolean | number };

type DialogTab = "basic" | "groups" | "accounts" | "hits";

type Props = {
  accounts: Account[];
  accountGroups: AccountGroup[];
  apiBase: string;
  draft: TaskDraft;
  editing: boolean;
  knowledgeBases?: KnowledgeBase[];
  taskId?: number | null;
  taskConversations?: TaskConversation[];
  forwardRecords?: ForwardRecord[];
  onChange: (draft: TaskDraft) => void;
  onClose: () => void;
  onClosePreview?: () => void;
  onPreviewFirstReplies: () => void;
  previewError?: string;
  previewItems?: string[];
  previewLoading?: boolean;
  previewOpen?: boolean;
  refreshingGroupIndex: number | null;
  onRefreshTaskGroupSnapshot: (
    index: number,
    groupLink: string,
    accountIds: number[],
  ) => Promise<void>;
  onSave: (nextStatus?: TaskDraft["status"]) => void;
  onSetStatus?: (taskId: number, status: "running" | "stopped") => Promise<void>;
  open: boolean;
  saving?: boolean;
  starting?: boolean;
  statusChanging?: boolean;
};

function inferGroupName(groupLink: string) {
  const cleaned = groupLink
    .trim()
    .replace(/^https?:\/\//i, "")
    .replace(/^(?:t\.me|telegram\.me)\//i, "")
    .replace(/^@/, "")
    .replace(/^\//, "")
    .replace(/\/$/, "");
  return cleaned || "未命名群";
}

function formatAccountStatus(status?: string) {
  if (status === "online") return "在线";
  if (status === "validating") return "验证中";
  if (status === "exception") return "异常";
  return "离线";
}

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

function ChevronIcon({ expanded }: { expanded: boolean }) {
  return (
    <svg
      aria-hidden="true"
      className={expanded ? "gmt-chevron gmt-chevron-expanded" : "gmt-chevron"}
      fill="none"
      height="16"
      viewBox="0 0 16 16"
      width="16"
    >
      <path
        d="m6 4 4 4-4 4"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
    </svg>
  );
}

function RefreshTaskIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="16"
      viewBox="0 0 24 24"
      width="16"
    >
      <path
        d="M20 6v5h-5"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
      <path
        d="M4 18a8 8 0 0 0 13.7-5.7"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <path
        d="M4 6v5h5"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
      <path
        d="M20 18a8 8 0 0 0-13.7-5.7"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
    </svg>
  );
}

function TrashTaskIcon() {
  return (
    <svg
      aria-hidden="true"
      fill="none"
      height="16"
      viewBox="0 0 24 24"
      width="16"
    >
      <path
        d="M8 7h8"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <path
        d="M10 7V5.8h4V7"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.8"
      />
      <path
        d="M6.8 7.4h10.4l-.9 10.1a1 1 0 0 1-1 .9H8.7a1 1 0 0 1-1-.9L6.8 7.4Z"
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth="1.8"
      />
    </svg>
  );
}

function sortIdsByAccountOrder(accounts: Account[], ids: number[]) {
  const order = new Map(accounts.map((account, index) => [account.id, index]));
  return Array.from(new Set(ids))
    .filter((id) => accounts.some((account) => account.id === id))
    .sort(
      (left, right) =>
        (order.get(left) ?? Number.MAX_SAFE_INTEGER) -
        (order.get(right) ?? Number.MAX_SAFE_INTEGER),
    );
}

export function TaskDialogShell({
  accounts,
  accountGroups,
  apiBase,
  draft,
  editing,
  knowledgeBases = [],
  taskId,
  taskConversations = [],
  forwardRecords = [],
  onChange,
  onClose,
  onClosePreview,
  onPreviewFirstReplies,
  previewError = "",
  previewItems = [],
  previewLoading = false,
  previewOpen = false,
  refreshingGroupIndex,
  onRefreshTaskGroupSnapshot,
  onSave,
  onSetStatus,
  open,
  saving = false,
  starting = false,
  statusChanging = false,
}: Props) {
  const [activeTab, setActiveTab] = useState<DialogTab>("basic");
  const [pendingGroupLink, setPendingGroupLink] = useState("");
  const [pendingAccountIds, setPendingAccountIds] = useState<number[]>([]);
  const [groupImportOpen, setGroupImportOpen] = useState(false);
  const [groupImportText, setGroupImportText] = useState("");
  const [accountPickerOpen, setAccountPickerOpen] = useState(false);
  const [accountFilter, setAccountFilter] = useState("all");
  const [accountPickerPage, setAccountPickerPage] = useState(1);
  const [draftSelectedAccountIds, setDraftSelectedAccountIds] = useState<
    number[]
  >(draft.account_ids || []);
  const [expandAi, setExpandAi] = useState(
    Boolean(draft.ai_prompt_enabled || draft.ai_intent_enabled),
  );
  const [expandAdvanced, setExpandAdvanced] = useState(false);
  const selectAllRef = useRef<HTMLInputElement | null>(null);
  const [resourcePickerOpen, setResourcePickerOpen] = useState(false);
  const [resourcePickerItems, setResourcePickerItems] = useState<
    {
      id: number;
      link: string;
      display_link: string;
      title: string;
      member_count: number;
      language?: string;
      category_id?: number | null;
      category_name?: string;
    }[]
  >([]);
  const [resourcePickerSearch, setResourcePickerSearch] = useState("");
  const [resourcePickerCategory, setResourcePickerCategory] = useState("");
  const [resourcePickerCategories, setResourcePickerCategories] = useState<
    { id: number; name: string }[]
  >([]);
  const [resourcePickerSelected, setResourcePickerSelected] = useState<
    Set<number>
  >(new Set());
  const [resourcePickerPage, setResourcePickerPage] = useState(1);
  const taskGroupSelectAllRef = useRef<HTMLInputElement | null>(null);
  const [selectedTaskGroupKeys, setSelectedTaskGroupKeys] = useState<
    Set<string>
  >(new Set());

  const selectedAccountIds = useMemo(
    () => sortIdsByAccountOrder(accounts, draft.account_ids || []),
    [accounts, draft.account_ids],
  );
  const selectedAccounts = useMemo(
    () =>
      selectedAccountIds
        .map((id) => accounts.find((account) => account.id === id))
        .filter(Boolean) as Account[],
    [accounts, selectedAccountIds],
  );
  const filteredAccounts = accounts.filter((account) =>
    accountFilter === "all"
      ? true
      : accountFilter === "none"
        ? account.group_id == null
        : String(account.group_id ?? "") === accountFilter,
  );
  const allVisibleSelected =
    filteredAccounts.length > 0 &&
    filteredAccounts.every((account) =>
      draftSelectedAccountIds.includes(account.id),
    );
  const ACCOUNT_PICKER_PAGE_SIZE = 30;
  const accountPickerTotalPages = Math.max(
    1,
    Math.ceil(filteredAccounts.length / ACCOUNT_PICKER_PAGE_SIZE),
  );
  const accountPickerCurrentPage = Math.min(
    accountPickerPage,
    accountPickerTotalPages,
  );
  const pagedFilteredAccounts = useMemo(
    () =>
      filteredAccounts.slice(
        (accountPickerCurrentPage - 1) * ACCOUNT_PICKER_PAGE_SIZE,
        accountPickerCurrentPage * ACCOUNT_PICKER_PAGE_SIZE,
      ),
    [filteredAccounts, accountPickerCurrentPage],
  );
  const monitorHits = [
    ...taskConversations
      .filter((item) => item.task_id === taskId)
      .map((item) => ({
        id: `c-${item.id}`,
        time: item.updated_at,
        group: item.source_group_name || item.source_group_link || "-",
        keyword: item.hit_keyword || "-",
        target: item.target_display_name || "-",
        status: item.status,
        detail: "私聊会话",
      })),
    ...forwardRecords
      .filter((item) => item.task_id === taskId)
      .map((item) => ({
        id: `f-${item.id}`,
        time: item.updated_at,
        group: item.group_name || item.group_link || "-",
        keyword: item.keyword || "-",
        target: item.target_name || "-",
        status: item.status,
        detail: item.error_message || "转发记录",
      })),
  ];
  const taskGroupSelectionKeys = useMemo(
    () =>
      draft.task_groups.map(
        (group, index) =>
          `${normalizeTaskGroupLink(group.group_link)}-${index}`,
      ),
    [draft.task_groups],
  );
  const selectedTaskGroupCount = taskGroupSelectionKeys.filter((key) =>
    selectedTaskGroupKeys.has(key),
  ).length;
  const allTaskGroupsSelected =
    taskGroupSelectionKeys.length > 0 &&
    selectedTaskGroupCount === taskGroupSelectionKeys.length;
  const someTaskGroupsSelected =
    selectedTaskGroupCount > 0 && !allTaskGroupsSelected;

  useEffect(() => {
    if (taskGroupSelectAllRef.current)
      taskGroupSelectAllRef.current.indeterminate = someTaskGroupsSelected;
  }, [someTaskGroupsSelected, taskGroupSelectionKeys.length]);

  function update(patch: Partial<TaskDraft>) {
    onChange({ ...draft, ...patch });
  }

  function applyTaskGroups(nextGroups: TaskGroupDraft[]) {
    update({
      task_groups: nextGroups,
      group_links: nextGroups.map((item) => item.group_link).filter(Boolean),
      account_ids: sortIdsByAccountOrder(
        accounts,
        nextGroups.flatMap((item) => item.account_ids || []),
      ),
    });
  }

  function addTaskGroup() {
    const groupLink = pendingGroupLink.trim();
    if (!groupLink) return;
    const normalized = normalizeTaskGroupLink(groupLink);
    if (
      draft.task_groups.some(
        (item) => normalizeTaskGroupLink(item.group_link) === normalized,
      )
    ) {
      setPendingGroupLink("");
      return;
    }
    const nextGroups = [
      ...draft.task_groups,
      {
        group_link: groupLink,
        group_name: inferGroupName(groupLink),
        member_count: 0,
        account_ids: pendingAccountIds,
      },
    ];
    applyTaskGroups(nextGroups);
    void onRefreshTaskGroupSnapshot(
      nextGroups.length - 1,
      groupLink,
      pendingAccountIds,
    );
    setPendingGroupLink("");
    setPendingAccountIds([]);
  }

  function applyGroupImport() {
    const links = groupImportText
      .split(/[\n,，]+/)
      .map((item) => item.trim())
      .filter(Boolean);
    if (!links.length) return;
    const existing = new Set(
      draft.task_groups.map((item) => normalizeTaskGroupLink(item.group_link)),
    );
    const appended = links
      .filter((link) => !existing.has(normalizeTaskGroupLink(link)))
      .map((link) => ({
        group_link: link,
        group_name: inferGroupName(link),
        member_count: 0,
        account_ids: selectedAccountIds.length ? [selectedAccountIds[0]] : [],
      }));
    applyTaskGroups([...draft.task_groups, ...appended]);
    setGroupImportText("");
    setGroupImportOpen(false);
  }

  function removeTaskGroup(index: number) {
    applyTaskGroups(
      draft.task_groups.filter((_, itemIndex) => itemIndex !== index),
    );
    setSelectedTaskGroupKeys(new Set());
  }

  function toggleAllTaskGroups(checked: boolean) {
    setSelectedTaskGroupKeys(new Set(checked ? taskGroupSelectionKeys : []));
  }

  function toggleTaskGroupSelection(key: string, checked: boolean) {
    setSelectedTaskGroupKeys((current) => {
      const next = new Set(current);
      if (checked) next.add(key);
      else next.delete(key);
      return next;
    });
  }

  function removeSelectedTaskGroups() {
    if (!selectedTaskGroupCount) return;
    applyTaskGroups(
      draft.task_groups.filter(
        (group, index) =>
          !selectedTaskGroupKeys.has(
            `${normalizeTaskGroupLink(group.group_link)}-${index}`,
          ),
      ),
    );
    setSelectedTaskGroupKeys(new Set());
  }

  function updateGroupAccounts(index: number, accountIds: number[]) {
    const nextGroups = draft.task_groups.map((item, itemIndex) =>
      itemIndex === index
        ? { ...item, account_ids: sortIdsByAccountOrder(accounts, accountIds) }
        : item,
    );
    applyTaskGroups(nextGroups);
  }

  function openAccountPicker() {
    setDraftSelectedAccountIds(selectedAccountIds);
    setAccountPickerOpen(true);
  }

  function toggleVisibleAccounts(checked: boolean) {
    const visibleIds = filteredAccounts.map((account) => account.id);
    setDraftSelectedAccountIds((current) =>
      sortIdsByAccountOrder(
        accounts,
        checked
          ? [...current, ...visibleIds]
          : current.filter((id) => !visibleIds.includes(id)),
      ),
    );
  }

  function toggleAccount(accountId: number, checked: boolean) {
    setDraftSelectedAccountIds((current) =>
      sortIdsByAccountOrder(
        accounts,
        checked
          ? [...current, accountId]
          : current.filter((id) => id !== accountId),
      ),
    );
  }

  function confirmAccountPicker() {
    const nextIds = sortIdsByAccountOrder(accounts, draftSelectedAccountIds);
    const nextGroups = draft.task_groups.map((group, index) => ({
      ...group,
      account_ids: nextIds.length ? [nextIds[index % nextIds.length]] : [],
    }));
    update({ account_ids: nextIds, task_groups: nextGroups });
    setAccountPickerOpen(false);
  }

  async function openResourcePicker() {
    setResourcePickerOpen(true);
    setResourcePickerSearch("");
    setResourcePickerCategory("");
    setResourcePickerSelected(new Set());
    setResourcePickerPage(1);
    try {
      const [resResponse, catResponse] = await Promise.all([
        fetch(`${apiBase}/api/tg-resources/for-sending?kind=group`),
        fetch(`${apiBase}/api/tg-resource-categories`),
      ]);
      if (resResponse.ok) {
        const data = (await resResponse.json()) as {
          items: typeof resourcePickerItems;
        };
        const items = data.items || [];
        const existing = new Set(
          draft.task_groups.map((item) => normalizeTaskGroupLink(item.group_link)),
        );
        setResourcePickerItems(items);
        setResourcePickerSelected(
          new Set(
            items
              .filter((item) =>
                existing.has(normalizeTaskGroupLink(item.display_link || item.link)),
              )
              .map((item) => item.id),
          ),
        );
      }
      if (catResponse.ok) {
        const data = (await catResponse.json()) as {
          items: { id: number; name: string }[];
        };
        setResourcePickerCategories(data.items || []);
      }
    } catch {
      /* ignore */
    }
  }

  function confirmResourcePicker() {
    const existing = new Set(
      draft.task_groups.map((item) => normalizeTaskGroupLink(item.group_link)),
    );
    const appended = resourcePickerItems
      .filter(
        (item) =>
          resourcePickerSelected.has(item.id) &&
          !existing.has(normalizeTaskGroupLink(item.display_link || item.link)),
      )
      .map((item) => ({
        group_link: item.display_link || item.link,
        group_name:
          item.title || inferGroupName(item.display_link || item.link),
        member_count: item.member_count || 0,
        account_ids: selectedAccountIds.length ? [selectedAccountIds[0]] : [],
      }));
    if (appended.length) applyTaskGroups([...draft.task_groups, ...appended]);
    setResourcePickerOpen(false);
  }

  const filteredResourcePickerItems = useMemo(() => {
    let list = resourcePickerItems;
    if (resourcePickerCategory)
      list = list.filter(
        (item) =>
          String((item as Record<string, unknown>).category_id ?? "") ===
          resourcePickerCategory,
      );
    const term = resourcePickerSearch.trim().toLowerCase();
    if (term)
      list = list.filter(
        (item) =>
          (item.display_link || item.link || "").toLowerCase().includes(term) ||
          (item.title || "").toLowerCase().includes(term),
      );
    return list;
  }, [resourcePickerItems, resourcePickerSearch, resourcePickerCategory]);
  const PICKER_PAGE_SIZE = 30;
  const resourcePickerTotalPages = Math.max(
    1,
    Math.ceil(filteredResourcePickerItems.length / PICKER_PAGE_SIZE),
  );
  const resourcePickerCurrentPage = Math.min(
    resourcePickerPage,
    resourcePickerTotalPages,
  );
  const pagedResourcePickerItems = useMemo(
    () =>
      filteredResourcePickerItems.slice(
        (resourcePickerCurrentPage - 1) * PICKER_PAGE_SIZE,
        resourcePickerCurrentPage * PICKER_PAGE_SIZE,
      ),
    [filteredResourcePickerItems, resourcePickerCurrentPage],
  );

  const keywordCount = draft.keywords
    .split(/[,，\n]+/)
    .map((item) => item.trim())
    .filter(Boolean).length;
  const templateCount = draft.first_reply_templates
    .split(/\n+/)
    .map((item) => item.trim())
    .filter(Boolean).length;
  const groupCount = draft.task_groups.length;
  const accountCount = selectedAccountIds.length;
  const visibleActiveTab =
    !editing && activeTab === "hits" ? "basic" : activeTab;
  const busy = saving || starting || statusChanging;
  const statusButtonLabel = editing && taskId
    ? draft.status === "running"
      ? statusChanging ? "停止中..." : "停止"
      : statusChanging ? "启动中..." : "启动"
    : starting ? "启动中..." : "启动";

  function handleToggleStatus() {
    if (editing && taskId && onSetStatus) {
      void onSetStatus(taskId, draft.status === "running" ? "stopped" : "running");
      return;
    }
    onSave("running");
  }

  return (
    <>
      <Dialog open={open}>
        <DialogSurface className="monitor-task-dialog-surface">
          <DialogBody className="group-message-dialog-body">
            <DialogTitle>
              {editing ? "编辑群组信息监控" : "新建群组信息监控"}
            </DialogTitle>
            <DialogContent className="group-message-dialog-content gmt-dialog-content-fixed">
              <TabList
                className="group-message-tab-list"
                selectedValue={visibleActiveTab}
                onTabSelect={(_, data) => setActiveTab(data.value as DialogTab)}
              >
                <Tab value="basic">任务基本信息</Tab>
                <Tab value="groups">目标任务群（{groupCount}）</Tab>
                <Tab value="accounts">任务账号（{accountCount}）</Tab>
                {editing && (
                  <Tab value="hits">命中记录（{monitorHits.length}）</Tab>
                )}
              </TabList>
              <div className="gmt-scroll-body">
                {visibleActiveTab === "basic" && (
                  <section className="monitor-task-basic-flat">
                    <div className="monitor-task-block">
                      <div className="monitor-task-block-head">
                        <h3 className="monitor-task-block-title">任务配置</h3>
                      </div>
                      <div className="monitor-task-row monitor-task-row-2col">
                        <label>
                          <span className="task-field-label">行为模式</span>
                          <select
                            className="task-field-select"
                            value={draft.behavior_mode}
                            onChange={(event) =>
                              update({ behavior_mode: event.target.value })
                            }
                          >
                            <option value="dm">私聊</option>
                            <option value="forward">转发</option>
                          </select>
                        </label>
                        <label>
                          <span className="task-field-label">
                            任务名称 <span className="required-mark">*</span>
                          </span>
                          <Input
                            className="task-field-input"
                            placeholder="任务名称"
                            value={draft.name}
                            onChange={(_, data) => update({ name: data.value })}
                          />
                        </label>
                      </div>
                      <label className="monitor-task-row-1col">
                        <span className="task-field-label">关键词</span>
                        <Input
                          className="task-field-input"
                          placeholder="用空格或英文逗号分隔多个关键词"
                          value={draft.keywords}
                          onChange={(_, data) =>
                            update({ keywords: data.value })
                          }
                        />
                      </label>
                      <div className="monitor-task-inline-row">
                        <label className="monitor-task-poll-inline">
                          <span className="task-field-label">
                            同用户每日最多触发
                          </span>
                          <Input
                            className="task-field-input monitor-task-poll-input"
                            min={0}
                            type="number"
                            value={String(draft.daily_user_trigger_limit || 0)}
                            onChange={(_, data) =>
                              update({
                                daily_user_trigger_limit: Math.max(
                                  0,
                                  Number(data.value) || 0,
                                ),
                              })
                            }
                          />
                        </label>
                        <span className="monitor-task-checkbox-help">
                          <Checkbox
                            checked={draft.monitor_collect_group_links}
                            label="监控同时收集群链接"
                            onChange={(_, data) =>
                              update({
                                monitor_collect_group_links: Boolean(
                                  data.checked,
                                ),
                              })
                            }
                          />
                          <button
                            aria-label="监控同时收集群链接说明"
                            className="task-field-help-button"
                            title="监控群消息的同时会收集群链接用来补充群资源库（这里不受关键词约束）"
                            type="button"
                          >
                            <span className="task-field-help-icon">?</span>
                          </button>
                        </span>
                        <Checkbox
                          checked={draft.skip_join_monitor}
                          label="免加入群监听"
                          onChange={(_, data) =>
                            update({ skip_join_monitor: Boolean(data.checked) })
                          }
                        />
                        <Checkbox
                          checked={draft.auto_collect_customers}
                          label="自动收录客户库"
                          onChange={(_, data) =>
                            update({
                              auto_collect_customers: Boolean(data.checked),
                            })
                          }
                        />
                        {draft.skip_join_monitor && (
                          <label className="monitor-task-poll-inline">
                            <span className="task-field-label">
                              轮询间隔（秒）
                            </span>
                            <Input
                              className="task-field-input monitor-task-poll-input"
                              min={3}
                              type="number"
                              value={String(draft.poll_interval_seconds || 5)}
                              onChange={(_, data) =>
                                update({
                                  poll_interval_seconds: Math.max(
                                    3,
                                    Number(data.value) || 5,
                                  ),
                                })
                              }
                            />
                          </label>
                        )}
                      </div>
                    </div>
                    <div className="monitor-task-block">
                      <div className="monitor-task-block-head">
                        <h3 className="monitor-task-block-title">
                          {draft.behavior_mode === "forward"
                            ? "转发目标"
                            : draft.ai_prompt_enabled
                            ? "AI 提示词"
                            : "首句模板"}{" "}
                          <span className="required-mark">*</span>
                        </h3>
                        <Toolbar
                          className="monitor-task-flat-toolbar"
                          aria-label="话术工具栏"
                        >
                          {draft.behavior_mode === "forward" && (
                            <Checkbox
                              checked={draft.forward_as_original}
                              label="原文转发"
                              onChange={(_, data) =>
                                update({
                                  forward_as_original: Boolean(data.checked),
                                })
                              }
                            />
                          )}
                          {draft.behavior_mode === "forward" && (
                            <Checkbox
                              checked={draft.forward_append_context}
                              label="附加群链接、用户名和命中关键词"
                              onChange={(_, data) =>
                                update({
                                  forward_append_context: Boolean(data.checked),
                                })
                              }
                            />
                          )}
                          {draft.behavior_mode !== "forward" && (
                            <Checkbox
                              checked={draft.ai_followup_enabled}
                              label="AI续聊"
                              onChange={(_, data) =>
                                update({
                                  ai_followup_enabled: Boolean(data.checked),
                                })
                              }
                            />
                          )}
                          <Checkbox
                            checked={draft.ai_intent_enabled}
                            label="AI过滤规则"
                            onChange={(_, data) =>
                              update({
                                ai_intent_enabled: Boolean(data.checked),
                              })
                            }
                          />
                          {draft.ai_intent_enabled && (
                            <select
                              className="task-field-select gmt-intent-action-select"
                              value={draft.ai_intent_match_action || "skip"}
                              onChange={(event) =>
                                update({
                                  ai_intent_match_action: event.target.value,
                                })
                              }
                            >
                              <option value="skip">符合时跳过</option>
                              <option value="continue">符合时继续</option>
                            </select>
                          )}
                          {draft.behavior_mode !== "forward" && (
                            <Checkbox
                              checked={draft.ai_prompt_enabled}
                              label="AI首句生成"
                              onChange={(_, data) =>
                                update({
                                  ai_prompt_enabled: Boolean(data.checked),
                                })
                              }
                            />
                          )}
                          {draft.behavior_mode !== "forward" &&
                            draft.ai_prompt_enabled && (
                              <>
                                <Checkbox
                                  checked={draft.enable_group_profile}
                                  label="识别群组画像"
                                  onChange={(_, data) =>
                                    update({
                                      enable_group_profile: Boolean(data.checked),
                                    })
                                  }
                                />
                                <Tooltip
                                  content="AI会先分析群聊天记录，识别群风格（技术讨论/灰产广告/跨境电商等），然后生成更贴合群氛围的话术"
                                  relationship="description"
                                >
                                  <button className="task-field-help-button" type="button">
                                    <span className="task-field-help-icon">?</span>
                                  </button>
                                </Tooltip>
                                <ToolbarButton onClick={onPreviewFirstReplies}>
                                  预览生成效果
                                </ToolbarButton>
                              </>
                            )}
                        </Toolbar>
                      </div>
                      <textarea
                        className="monitor-task-flat-textarea"
                        placeholder={
                          draft.behavior_mode === "forward"
                            ? "填写转发目标，每行一个目标。"
                            : draft.ai_prompt_enabled
                            ? "填写 AI 生成要求，例如：结合群名和关键词写一条自然的开场白。"
                            : "每行一条固定话术，发送时轮换选用。"
                        }
                        value={draft.first_reply_templates}
                        onChange={(event) =>
                          update({ first_reply_templates: event.target.value })
                        }
                      />
                      <span className="monitor-task-helper-text">
                        已填写 {templateCount} 行。
                      </span>
                      {draft.ai_intent_enabled && (
                        <textarea
                          className="monitor-task-flat-textarea monitor-task-flat-textarea-compact"
                          placeholder="填写过滤规则。例如：消息是广告、招聘、引流、无关闲聊"
                          value={draft.ai_intent_prompt}
                          onChange={(event) =>
                            update({ ai_intent_prompt: event.target.value })
                          }
                        />
                      )}
                    </div>
                    {draft.behavior_mode !== "forward" && draft.ai_followup_enabled && (
                      <div className="monitor-task-block">
                        <div className="monitor-task-block-head">
                          <h3 className="monitor-task-block-title">AI 续聊配置</h3>
                        </div>
                        <div className="gmt-row gmt-row-3col">
                          <label className="gmt-field">
                            <span className="task-field-label">知识库来源</span>
                            <select className="task-field-select" value={draft.ai_knowledge_base_source || "default"} onChange={(event) => update({ ai_knowledge_base_source: event.target.value })}>
                              <option value="default">使用默认知识库</option>
                              <option value="select">选择已有知识库</option>
                              <option value="custom">为此任务单独填写</option>
                            </select>
                          </label>
                          {draft.ai_knowledge_base_source === "select" && (
                            <label className="gmt-field">
                              <span className="task-field-label">选择知识库</span>
                              <select className="task-field-select" value={String(draft.ai_knowledge_base_id || "")} onChange={(event) => update({ ai_knowledge_base_id: event.target.value ? Number(event.target.value) : null })}>
                                <option value="">请选择</option>
                                {knowledgeBases.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                              </select>
                            </label>
                          )}
                          <label className="gmt-field">
                            <span className="task-field-label">安全模式</span>
                            <select className="task-field-select" value={draft.ai_followup_safety_mode || "balanced"} onChange={(event) => update({ ai_followup_safety_mode: event.target.value })}>
                              <option value="strict">严格</option>
                              <option value="balanced">平衡</option>
                              <option value="creative">创意</option>
                            </select>
                          </label>
                        </div>
                        {draft.ai_knowledge_base_source === "custom" && (
                          <textarea className="monitor-task-flat-textarea monitor-task-flat-textarea-compact" placeholder="填写本任务专用产品资料、价格规则、联系方式、禁答规则等。" value={draft.ai_knowledge_base || ""} onChange={(event) => update({ ai_knowledge_base: event.target.value })} />
                        )}
                        <Input placeholder="转人工关键词，可用逗号分隔，例如：价格,合同,发票,退款" value={draft.ai_followup_auto_handoff_keywords || ""} onChange={(_, data) => update({ ai_followup_auto_handoff_keywords: data.value })} />
                      </div>
                    )}
                  </section>
                )}
                {activeTab === "groups" && (
                  <section className="group-message-section group-message-tab-panel group-message-list-panel">
                    <div className="monitor-task-group-toolbar">
                      <Button onClick={() => setGroupImportOpen(true)}>
                        外部导入
                      </Button>
                      <Button
                        appearance="secondary"
                        onClick={() => void openResourcePicker()}
                      >
                        从库里选择
                      </Button>
                      <Button
                        appearance="secondary"
                        disabled={!selectedTaskGroupCount}
                        onClick={removeSelectedTaskGroups}
                      >
                        批量删除
                        {selectedTaskGroupCount
                          ? `（${selectedTaskGroupCount}）`
                          : ""}
                      </Button>
                    </div>
                    <div className="group-message-data-table monitor-task-group-table">
                      <div className="group-message-data-table-header">
                        <span className="group-message-selection-cell">
                          <input
                            ref={taskGroupSelectAllRef}
                            aria-label="全选目标任务群"
                            checked={allTaskGroupsSelected}
                            disabled={draft.task_groups.length === 0}
                            onChange={(event) =>
                              toggleAllTaskGroups(event.target.checked)
                            }
                            type="checkbox"
                          />
                        </span>
                        <span>群链接</span>
                        <span>群名称</span>
                        <span>成员数</span>
                        <span>绑定账号</span>
                        <span>操作</span>
                      </div>
                      <div className="group-message-data-table-body">
                        {draft.task_groups.length === 0 ? (
                          <div className="group-message-data-table-empty">
                            暂无目标任务群。
                          </div>
                        ) : (
                          draft.task_groups.map((group, index) => {
                            const groupKey = taskGroupSelectionKeys[index];
                            return (
                              <div
                                className="group-message-data-table-row"
                                key={groupKey}
                              >
                                <span className="group-message-selection-cell">
                                  <input
                                    aria-label={`选择目标任务群 ${group.group_name || group.group_link}`}
                                    checked={selectedTaskGroupKeys.has(
                                      groupKey,
                                    )}
                                    onChange={(event) =>
                                      toggleTaskGroupSelection(
                                        groupKey,
                                        event.target.checked,
                                      )
                                    }
                                    type="checkbox"
                                  />
                                </span>
                                <span
                                  className="group-message-table-cell-ellipsis"
                                  title={group.group_link}
                                >
                                  {group.group_link}
                                </span>
                                <span
                                  className="group-message-table-cell-ellipsis"
                                  title={group.group_name}
                                >
                                  {group.group_name}
                                </span>
                                <span className="monitor-task-stat-cell">
                                  {group.member_count || 0}
                                </span>
                                <span>
                                  <select
                                    className="task-field-select gmt-assign-select"
                                    value={String(group.account_ids[0] || "")}
                                    onChange={(event) =>
                                      updateGroupAccounts(
                                        index,
                                        event.target.value
                                          ? [Number(event.target.value)]
                                          : [],
                                      )
                                    }
                                  >
                                    <option value="">未分配</option>
                                    {selectedAccountIds.map((accountId) => {
                                      const account = accounts.find(
                                        (item) => item.id === accountId,
                                      );
                                      return (
                                        <option
                                          key={accountId}
                                          value={String(accountId)}
                                        >
                                          {account?.phone ||
                                            account?.display_name ||
                                            accountId}
                                        </option>
                                      );
                                    })}
                                  </select>
                                </span>
                                <div className="group-message-row-actions">
                                  <button
                                    className="group-message-table-icon refresh"
                                    disabled={refreshingGroupIndex === index}
                                    onClick={() =>
                                      void onRefreshTaskGroupSnapshot(
                                        index,
                                        group.group_link,
                                        group.account_ids,
                                      )
                                    }
                                    title="刷新"
                                    type="button"
                                  >
                                    <RefreshTaskIcon />
                                  </button>
                                  <button
                                    className="group-message-table-icon delete"
                                    onClick={() => removeTaskGroup(index)}
                                    title="删除"
                                    type="button"
                                  >
                                    <TrashTaskIcon />
                                  </button>
                                </div>
                              </div>
                            );
                          })
                        )}
                      </div>
                    </div>
                  </section>
                )}
                {activeTab === "accounts" && (
                  <section className="group-message-section group-message-tab-panel group-message-list-panel">
                    <div className="group-message-list-actions">
                      <Button
                        appearance="secondary"
                        onClick={openAccountPicker}
                      >
                        选择账号
                      </Button>
                    </div>
                    <div className="group-message-data-table monitor-task-account-table">
                      <div className="group-message-data-table-header">
                        <span>手机号</span>
                        <span>分组</span>
                        <span>状态</span>
                        <span>负责群数</span>
                        <span>操作</span>
                      </div>
                      <div className="group-message-data-table-body">
                        {selectedAccounts.length === 0 ? (
                          <div className="group-message-data-table-empty">
                            暂无任务账号，点击"选择账号"添加。
                          </div>
                        ) : (
                          selectedAccounts.map((account) => (
                            <div
                              className="group-message-data-table-row"
                              key={account.id}
                            >
                              <span className="group-message-table-cell-ellipsis">
                                {account.phone ||
                                  account.display_name ||
                                  account.id}
                              </span>
                              <span>{account.group_name || "未分组"}</span>
                              <span>
                                <span
                                  className={`status-chip account-status-${account.status || "offline"}`}
                                >
                                  {formatAccountStatus(account.status)}
                                </span>
                              </span>
                              <span>
                                {
                                  draft.task_groups.filter((group) =>
                                    group.account_ids.includes(account.id),
                                  ).length
                                }
                              </span>
                              <div className="group-message-row-actions">
                                <button
                                  className="group-message-table-icon delete"
                                  onClick={() =>
                                    update({
                                      account_ids: selectedAccountIds.filter(
                                        (id) => id !== account.id,
                                      ),
                                      task_groups: draft.task_groups.map(
                                        (group) => ({
                                          ...group,
                                          account_ids: group.account_ids.filter(
                                            (id) => id !== account.id,
                                          ),
                                        }),
                                      ),
                                    })
                                  }
                                  title="移除"
                                  type="button"
                                >
                                  <TrashTaskIcon />
                                </button>
                              </div>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  </section>
                )}
                {visibleActiveTab === "hits" && editing && (
                  <section className="group-message-section group-message-tab-panel group-message-list-panel">
                    <div className="monitor-task-hit-summary">
                      展示当前任务已产生的私聊会话与转发记录。
                    </div>
                    <div className="group-message-data-table monitor-task-hit-table">
                      <div className="group-message-data-table-header">
                        <span>时间</span>
                        <span>状态</span>
                        <span>群</span>
                        <span>关键词</span>
                        <span>目标</span>
                        <span>类型</span>
                        <span>详情</span>
                      </div>
                      <div className="group-message-data-table-body">
                        {monitorHits.length === 0 ? (
                          <div className="group-message-data-table-empty">
                            任务运行后将在此展示命中记录。
                          </div>
                        ) : (
                          monitorHits.map((item) => (
                            <div
                              className="group-message-data-table-row"
                              key={item.id}
                            >
                              <span>{item.time || "-"}</span>
                              <span>
                                <span
                                  className={`status-chip monitor-task-hit-status-${item.status}`}
                                >
                                  {item.status}
                                </span>
                              </span>
                              <span className="group-message-table-cell-ellipsis">
                                {item.group}
                              </span>
                              <span>{item.keyword}</span>
                              <span className="group-message-table-cell-ellipsis">
                                {item.target}
                              </span>
                              <span>
                                {String(item.id).startsWith("c-")
                                  ? "私聊"
                                  : "转发"}
                              </span>
                              <span className="group-message-table-cell-ellipsis">
                                {item.detail}
                              </span>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  </section>
                )}
              </div>
            </DialogContent>
            <DialogActions>
              <Button disabled={busy} onClick={onClose}>
                取消
              </Button>
              <Button
                appearance="secondary"
                disabled={busy}
                onClick={() => onSave("draft")}
              >
                {saving && !starting ? "保存中..." : "保存"}
              </Button>
              <Button
                appearance="primary"
                disabled={busy}
                onClick={handleToggleStatus}
              >
                {statusButtonLabel}
              </Button>
            </DialogActions>
          </DialogBody>
          {groupImportOpen && (
            <div className="task-inline-layer" role="presentation">
              <div
                className="task-inline-backdrop"
                onClick={() => setGroupImportOpen(false)}
              />
              <section
                aria-label="批量导入群链接"
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>批量导入群链接</h3>
                </div>
                <div className="task-inline-panel-body">
                  <textarea
                    className="group-message-textarea group-message-import-textarea"
                    placeholder="每行一条群链接"
                    value={groupImportText}
                    onChange={(event) => setGroupImportText(event.target.value)}
                  />
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setGroupImportOpen(false)}>
                    取消
                  </Button>
                  <Button
                    appearance="secondary"
                    onClick={() => setGroupImportText("")}
                  >
                    清空
                  </Button>
                  <Button appearance="primary" onClick={applyGroupImport}>
                    导入
                  </Button>
                </div>
              </section>
            </div>
          )}
          {accountPickerOpen && (
            <div className="task-inline-layer" role="presentation">
              <div
                className="task-inline-backdrop"
                onClick={() => setAccountPickerOpen(false)}
              />
              <section
                aria-label="选择账号"
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>选择账号</h3>
                  <select
                    className="task-field-select task-resource-picker-filter"
                    value={accountFilter}
                    onChange={(event) => {
                      setAccountFilter(event.target.value);
                      setAccountPickerPage(1);
                    }}
                  >
                    <option value="all">全部目录</option>
                    <option value="none">未分组</option>
                    {accountGroups.map((group) => (
                      <option key={group.id} value={String(group.id)}>
                        {group.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="task-inline-panel-body">
                  <div className="task-resource-picker-table">
                    <div className="task-resource-picker-header">
                      <span>
                        <input
                          checked={allVisibleSelected}
                          disabled={filteredAccounts.length === 0}
                          onChange={(event) =>
                            toggleVisibleAccounts(event.target.checked)
                          }
                          type="checkbox"
                        />
                      </span>
                      <span>手机号</span>
                      <span>状态</span>
                      <span>所在组</span>
                    </div>
                    <div className="task-resource-picker-body">
                      {pagedFilteredAccounts.length === 0 ? (
                        <div className="group-message-data-table-empty">
                          该分组下没有账号。
                        </div>
                      ) : (
                        pagedFilteredAccounts.map((account) => (
                          <label
                            className="task-resource-picker-row"
                            key={account.id}
                          >
                            <span>
                              <input
                                checked={draftSelectedAccountIds.includes(
                                  account.id,
                                )}
                                onChange={(event) =>
                                  toggleAccount(
                                    account.id,
                                    event.target.checked,
                                  )
                                }
                                type="checkbox"
                              />
                            </span>
                            <span>
                              {account.phone ||
                                account.display_name ||
                                account.id}
                            </span>
                            <span>{formatAccountStatus(account.status)}</span>
                            <span>{account.group_name || "未分组"}</span>
                          </label>
                        ))
                      )}
                    </div>
                  </div>
                  {filteredAccounts.length > ACCOUNT_PICKER_PAGE_SIZE && (
                    <div className="task-picker-pagination">
                      <span>
                        {filteredAccounts.length} 条 · 第{" "}
                        {accountPickerCurrentPage}/{accountPickerTotalPages} 页
                      </span>
                      <div className="task-picker-pagination-actions">
                        <button
                          disabled={accountPickerCurrentPage <= 1}
                          onClick={() => setAccountPickerPage((v) => v - 1)}
                          type="button"
                        >
                          上一页
                        </button>
                        <button
                          disabled={
                            accountPickerCurrentPage >= accountPickerTotalPages
                          }
                          onClick={() => setAccountPickerPage((v) => v + 1)}
                          type="button"
                        >
                          下一页
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="task-inline-panel-actions">
                  <span className="task-resource-picker-count">
                    已选 {draftSelectedAccountIds.length} 个
                  </span>
                  <Button onClick={() => setAccountPickerOpen(false)}>
                    取消
                  </Button>
                  <Button appearance="primary" onClick={confirmAccountPicker}>
                    确认选择
                  </Button>
                </div>
              </section>
            </div>
          )}
          {previewOpen && (
            <div className="task-inline-layer" role="presentation">
              <div className="task-inline-backdrop" onClick={onClosePreview} />
              <section
                aria-label="预览生成效果"
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>预览生成效果</h3>
                </div>
                <div className="task-inline-panel-body">
                  <div className="group-message-preview-list">
                    {previewLoading ? (
                      <div className="group-message-preview-item">
                        正在生成...
                      </div>
                    ) : previewError ? (
                      <div className="group-message-preview-item">
                        {previewError}
                      </div>
                    ) : previewItems.length ? (
                      previewItems.map((item, index) => (
                        <div
                          className="group-message-preview-item"
                          key={`${index}-${item}`}
                        >
                          {index + 1}. {item}
                        </div>
                      ))
                    ) : (
                      <div className="group-message-preview-item">
                        暂无预览结果
                      </div>
                    )}
                  </div>
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={onClosePreview}>关闭</Button>
                  <Button appearance="primary" onClick={onPreviewFirstReplies}>
                    重新生成
                  </Button>
                </div>
              </section>
            </div>
          )}
          {resourcePickerOpen && (
            <div className="task-inline-layer" role="presentation">
              <div
                className="task-inline-backdrop"
                onClick={() => setResourcePickerOpen(false)}
              />
              <section
                aria-label="从库里选择群"
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>从库里选择群</h3>
                  <select
                    className="task-field-select task-resource-picker-filter"
                    value={resourcePickerCategory}
                    onChange={(event) => {
                      setResourcePickerCategory(event.target.value);
                      setResourcePickerPage(1);
                    }}
                  >
                    <option value="">全部分类</option>
                    {resourcePickerCategories.map((cat) => (
                      <option key={cat.id} value={String(cat.id)}>
                        {cat.name}
                      </option>
                    ))}
                  </select>
                  <Input
                    className="task-resource-picker-search"
                    placeholder="搜索链接/名称"
                    value={resourcePickerSearch}
                    onChange={(_, data) => {
                      setResourcePickerSearch(data.value);
                      setResourcePickerPage(1);
                    }}
                  />
                </div>
                <div className="task-inline-panel-body">
                  <div className="task-resource-picker-table task-resource-picker-table-groups">
                    <div className="task-resource-picker-header">
                      <span>
                        <input
                          checked={
                            pagedResourcePickerItems.length > 0 &&
                            pagedResourcePickerItems.every((item) =>
                              resourcePickerSelected.has(item.id),
                            )
                          }
                          onChange={(event) => {
                            const ids = pagedResourcePickerItems.map(
                              (item) => item.id,
                            );
                            setResourcePickerSelected((prev) => {
                              const next = new Set(prev);
                              if (event.target.checked) {
                                for (const id of ids) next.add(id);
                              } else {
                                for (const id of ids) next.delete(id);
                              }
                              return next;
                            });
                          }}
                          type="checkbox"
                        />
                      </span>
                      <span>链接</span>
                      <span>名称</span>
                      <span>语言</span>
                      <span>成员数</span>
                    </div>
                    <div className="task-resource-picker-body">
                      {pagedResourcePickerItems.length === 0 ? (
                        <div className="group-message-data-table-empty">
                          没有找到群资源
                        </div>
                      ) : (
                        pagedResourcePickerItems.map((item) => (
                          <label
                            className="task-resource-picker-row"
                            key={item.id}
                          >
                            <span>
                              <input
                                checked={resourcePickerSelected.has(item.id)}
                                onChange={(event) =>
                                  setResourcePickerSelected((prev) => {
                                    const next = new Set(prev);
                                    if (event.target.checked) next.add(item.id);
                                    else next.delete(item.id);
                                    return next;
                                  })
                                }
                                type="checkbox"
                              />
                            </span>
                            <span
                              className="group-message-table-cell-ellipsis"
                              title={item.display_link || item.link}
                            >
                              {item.display_link || item.link}
                            </span>
                            <span
                              className="group-message-table-cell-ellipsis"
                              title={item.title}
                            >
                              {item.title || "-"}
                            </span>
                            <span
                              className="group-message-table-cell-ellipsis"
                              title={item.language || ""}
                            >
                              {item.language || "-"}
                            </span>
                            <span>{item.member_count || 0}</span>
                          </label>
                        ))
                      )}
                    </div>
                  </div>
                  {filteredResourcePickerItems.length > PICKER_PAGE_SIZE && (
                    <div className="task-picker-pagination">
                      <span>
                        {filteredResourcePickerItems.length} 条 · 第{" "}
                        {resourcePickerCurrentPage}/{resourcePickerTotalPages}{" "}
                        页
                      </span>
                      <div className="task-picker-pagination-actions">
                        <button
                          disabled={resourcePickerCurrentPage <= 1}
                          onClick={() => setResourcePickerPage((v) => v - 1)}
                          type="button"
                        >
                          上一页
                        </button>
                        <button
                          disabled={
                            resourcePickerCurrentPage >=
                            resourcePickerTotalPages
                          }
                          onClick={() => setResourcePickerPage((v) => v + 1)}
                          type="button"
                        >
                          下一页
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="task-inline-panel-actions">
                  <span className="task-resource-picker-count">
                    已选 {resourcePickerSelected.size} 个
                  </span>
                  <Button onClick={() => setResourcePickerOpen(false)}>
                    取消
                  </Button>
                  <Button appearance="primary" onClick={confirmResourcePicker}>
                    确认添加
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
