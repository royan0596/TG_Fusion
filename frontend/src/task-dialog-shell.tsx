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
import { useI18n } from "./i18n";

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

function inferGroupName(groupLink: string, fallback: string) {
  const cleaned = groupLink
    .trim()
    .replace(/^https?:\/\//i, "")
    .replace(/^(?:t\.me|telegram\.me)\//i, "")
    .replace(/^@/, "")
    .replace(/^\//, "")
    .replace(/\/$/, "");
  return cleaned || fallback;
}

function normalizeAccountStatus(status: string | undefined) {
  if (status === "online" || status === "validating" || status === "exception") {
    return status;
  }
  return "offline";
}

function formatAccountStatus(status: string | undefined, t: (key: string, params?: Record<string, string | number>) => string) {
  const normalizedStatus = normalizeAccountStatus(status);
  if (normalizedStatus === "online") return t("taskDialog.accountOnline");
  if (normalizedStatus === "validating") return t("taskDialog.accountValidating");
  if (normalizedStatus === "exception") return t("taskDialog.accountException");
  return t("taskDialog.accountOffline");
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
  return Array.from(new Set(ids.map(Number).filter((id) => Number.isInteger(id) && id > 0)))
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
  const { t } = useI18n();
  const [activeTab, setActiveTab] = useState<DialogTab>("basic");
  const [pendingGroupLink, setPendingGroupLink] = useState("");
  const [pendingAccountIds, setPendingAccountIds] = useState<number[]>([]);
  const [groupImportOpen, setGroupImportOpen] = useState(false);
  const [groupImportText, setGroupImportText] = useState("");
  const [accountPickerOpen, setAccountPickerOpen] = useState(false);
  const [accountFilter, setAccountFilter] = useState("all");
  const [accountStatusFilter, setAccountStatusFilter] = useState("all");
  const [accountSearch, setAccountSearch] = useState("");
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
      tag_ids?: number[];
      tag_names?: string[];
    }[]
  >([]);
  const [resourcePickerSearch, setResourcePickerSearch] = useState("");
  const [resourcePickerTagFilter, setResourcePickerTagFilter] = useState<string[]>([]);
  const [resourcePickerTags, setResourcePickerTags] = useState<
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
  const normalizedAccountSearch = accountSearch.trim().toLocaleLowerCase();
  const filteredAccounts = accounts.filter((account) => {
    const matchesGroup =
      accountFilter === "all"
        ? true
        : accountFilter === "none"
          ? account.group_id == null
          : String(account.group_id ?? "") === accountFilter;
    const normalizedStatus = normalizeAccountStatus(account.status);
    const matchesStatus =
      accountStatusFilter === "all" || normalizedStatus === accountStatusFilter;
    if (!matchesGroup || !matchesStatus) return false;
    if (!normalizedAccountSearch) return true;

    return [account.phone, account.display_name].some((value) =>
      String(value || "")
        .toLocaleLowerCase()
        .includes(normalizedAccountSearch),
    );
  });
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
        detail: t("taskDialog.directConversation"),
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
        detail: item.error_message || t("taskDialog.forwardRecord"),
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
        group_name: inferGroupName(groupLink, t("taskDialog.unnamedGroup")),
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
        group_name: inferGroupName(link, t("taskDialog.unnamedGroup")),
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
    setAccountStatusFilter("all");
    setAccountSearch("");
    setAccountPickerPage(1);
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
    setResourcePickerTagFilter([]);
    setResourcePickerSelected(new Set());
    setResourcePickerPage(1);
    try {
      const [resResponse, tagResponse] = await Promise.all([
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
      if (tagResponse.ok) {
        const data = (await tagResponse.json()) as {
          items: { id: number; name: string }[];
        };
        setResourcePickerTags(data.items || []);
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
          item.title || inferGroupName(item.display_link || item.link, t("taskDialog.unnamedGroup")),
        member_count: item.member_count || 0,
        account_ids: selectedAccountIds.length ? [selectedAccountIds[0]] : [],
      }));
    if (appended.length) applyTaskGroups([...draft.task_groups, ...appended]);
    setResourcePickerOpen(false);
  }

  const filteredResourcePickerItems = useMemo(() => {
    let list = resourcePickerItems;
    if (resourcePickerTagFilter.length > 0) {
      list = list.filter((item) =>
        item.tag_ids && item.tag_ids.some(id => resourcePickerTagFilter.includes(String(id)))
      );
    }
    const term = resourcePickerSearch.trim().toLowerCase();
    if (term)
      list = list.filter(
        (item) =>
          (item.display_link || item.link || "").toLowerCase().includes(term) ||
          (item.title || "").toLowerCase().includes(term),
      );
    return list;
  }, [resourcePickerItems, resourcePickerSearch, resourcePickerTagFilter]);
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
      ? statusChanging ? t("taskDialog.stopping") : t("common.stop")
      : statusChanging ? t("taskDialog.starting") : t("common.start")
    : starting ? t("taskDialog.starting") : t("common.start");

  function handleToggleStatus() {
    if (editing && taskId && onSetStatus) {
      if (draft.status === "running") {
        void onSetStatus(taskId, "stopped");
      } else {
        onSave("running");
      }
      return;
    }
    onSave("running");
  }

  return (
    <>
      <Dialog open={open} onOpenChange={(_, data) => !data.open && onClose()}>
        <DialogSurface className="monitor-task-dialog-surface">
          <DialogBody className="group-message-dialog-body">
            <DialogTitle>
              {editing ? t("taskDialog.editMonitor") : t("taskDialog.newMonitor")}
            </DialogTitle>
            <DialogContent className="group-message-dialog-content gmt-dialog-content-fixed">
              <TabList
                className="group-message-tab-list"
                selectedValue={visibleActiveTab}
                onTabSelect={(_, data) => setActiveTab(data.value as DialogTab)}
              >
                <Tab value="basic">{t("taskDialog.basicTab")}</Tab>
                <Tab value="groups">{t("taskDialog.groupsTab", { count: groupCount })}</Tab>
                <Tab value="accounts">{t("taskDialog.accountsTab", { count: accountCount })}</Tab>
                {editing && (
                  <Tab value="hits">{t("taskDialog.hitsTab", { count: monitorHits.length })}</Tab>
                )}
              </TabList>
              <div className="gmt-scroll-body">
                {visibleActiveTab === "basic" && (
                  <section className="monitor-task-basic-flat">
                    <div className="monitor-task-block">
                      <div className="monitor-task-block-head">
                        <h3 className="monitor-task-block-title">{t("taskDialog.taskConfig")}</h3>
                      </div>
                      <div className="monitor-task-row monitor-task-row-2col">
                        <label>
                          <span className="task-field-label">{t("taskDialog.behaviorMode")}</span>
                          <select
                            className="task-field-select"
                            value={draft.behavior_mode}
                            onChange={(event) =>
                              update({ behavior_mode: event.target.value })
                            }
                          >
                            <option value="dm">{t("taskDialog.dm")}</option>
                            <option value="forward">{t("taskDialog.forward")}</option>
                          </select>
                        </label>
                        <label>
                          <span className="task-field-label">
                            {t("taskDialog.taskName")} <span className="required-mark">*</span>
                          </span>
                          <Input
                            className="task-field-input"
                            placeholder={t("taskDialog.taskName")}
                            value={draft.name}
                            onChange={(_, data) => update({ name: data.value })}
                          />
                        </label>
                      </div>
                      <label className="monitor-task-row-1col">
                        <span className="task-field-label">{t("taskDialog.keywords")}</span>
                        <Input
                          className="task-field-input"
                          placeholder={t("taskDialog.keywordsPlaceholder")}
                          value={draft.keywords}
                          onChange={(_, data) =>
                            update({ keywords: data.value })
                          }
                        />
                      </label>
                      <div className="monitor-task-inline-row">
                        <label className="monitor-task-poll-inline">
                          <span className="task-field-label">
                              {t("taskDialog.dailyTriggerLimit")}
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
                            label={t("taskDialog.collectGroupLinks")}
                            onChange={(_, data) =>
                              update({
                                monitor_collect_group_links: Boolean(
                                  data.checked,
                                ),
                              })
                            }
                          />
                          <button
                            aria-label={t("taskDialog.collectGroupLinksHelp")}
                            className="task-field-help-button"
                            title={t("taskDialog.collectGroupLinksHelp")}
                            type="button"
                          >
                            <span className="task-field-help-icon">?</span>
                          </button>
                        </span>
                        <Checkbox
                          checked={draft.skip_join_monitor}
                          label={t("taskDialog.skipJoinMonitor")}
                          onChange={(_, data) =>
                            update({ skip_join_monitor: Boolean(data.checked) })
                          }
                        />
                        <Checkbox
                          checked={draft.auto_collect_customers}
                          label={t("taskDialog.autoCollectCustomers")}
                          onChange={(_, data) =>
                            update({
                              auto_collect_customers: Boolean(data.checked),
                            })
                          }
                        />
                        {draft.skip_join_monitor && (
                          <label className="monitor-task-poll-inline">
                            <span className="task-field-label">
                              {t("taskDialog.pollInterval")}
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
                            ? t("taskDialog.forwardTarget")
                            : draft.ai_prompt_enabled
                            ? t("taskDialog.aiPrompt")
                            : t("taskDialog.firstReplyTemplate")}{" "}
                          <span className="required-mark">*</span>
                        </h3>
                        <Toolbar
                          className="monitor-task-flat-toolbar"
                          aria-label={t("taskDialog.scriptToolbar")}
                        >
                          {draft.behavior_mode === "forward" && (
                            <Checkbox
                              checked={draft.forward_as_original}
                              label={t("taskDialog.forwardOriginal")}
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
                              label={t("taskDialog.appendContext")}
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
                              label={t("taskDialog.aiFollowup")}
                              onChange={(_, data) =>
                                update({
                                  ai_followup_enabled: Boolean(data.checked),
                                })
                              }
                            />
                          )}
                          <Checkbox
                            checked={draft.ai_intent_enabled}
                            label={t("taskDialog.aiIntentRule")}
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
                              <option value="skip">{t("taskDialog.intentSkip")}</option>
                              <option value="continue">{t("taskDialog.intentContinue")}</option>
                            </select>
                          )}
                          {draft.behavior_mode !== "forward" && (
                            <Checkbox
                              checked={draft.ai_prompt_enabled}
                              label={t("taskDialog.aiFirstReply")}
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
                                  label={t("taskDialog.groupProfile")}
                                  onChange={(_, data) =>
                                    update({
                                      enable_group_profile: Boolean(data.checked),
                                    })
                                  }
                                />
                                <Tooltip
                                  content={t("taskDialog.groupProfileHelp")}
                                  relationship="description"
                                >
                                  <button className="task-field-help-button" type="button">
                                    <span className="task-field-help-icon">?</span>
                                  </button>
                                </Tooltip>
                                <ToolbarButton onClick={onPreviewFirstReplies}>
                                  {t("taskDialog.previewGenerate")}
                                </ToolbarButton>
                              </>
                            )}
                        </Toolbar>
                      </div>
                      <textarea
                        className="monitor-task-flat-textarea"
                        placeholder={
                          draft.behavior_mode === "forward"
                            ? t("taskDialog.forwardPlaceholder")
                            : draft.ai_prompt_enabled
                            ? t("taskDialog.aiPromptPlaceholder")
                            : t("taskDialog.templatePlaceholder")
                        }
                        value={draft.first_reply_templates}
                        onChange={(event) =>
                          update({ first_reply_templates: event.target.value })
                        }
                      />
                      <span className="monitor-task-helper-text">
                        {t("taskDialog.filledLines", { count: templateCount })}
                      </span>
                      {draft.ai_intent_enabled && (
                        <textarea
                          className="monitor-task-flat-textarea monitor-task-flat-textarea-compact"
                          placeholder={t("taskDialog.intentPlaceholder")}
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
                          <h3 className="monitor-task-block-title">{t("taskDialog.aiFollowupConfig")}</h3>
                        </div>
                        <div className="gmt-row gmt-row-3col">
                          <label className="gmt-field">
                            <span className="task-field-label">{t("taskDialog.knowledgeSource")}</span>
                            <select className="task-field-select" value={draft.ai_knowledge_base_source || "default"} onChange={(event) => update({ ai_knowledge_base_source: event.target.value })}>
                              <option value="default">{t("taskDialog.defaultKnowledge")}</option>
                              <option value="select">{t("taskDialog.selectKnowledge")}</option>
                              <option value="custom">{t("taskDialog.customKnowledge")}</option>
                            </select>
                          </label>
                          {draft.ai_knowledge_base_source === "select" && (
                            <label className="gmt-field">
                              <span className="task-field-label">{t("taskDialog.selectKnowledge")}</span>
                              <select className="task-field-select" value={String(draft.ai_knowledge_base_id || "")} onChange={(event) => update({ ai_knowledge_base_id: event.target.value ? Number(event.target.value) : null })}>
                                <option value="">{t("taskDialog.chooseKnowledge")}</option>
                                {knowledgeBases.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                              </select>
                            </label>
                          )}
                          <label className="gmt-field">
                            <span className="task-field-label">{t("taskDialog.safetyMode")}</span>
                            <select className="task-field-select" value={draft.ai_followup_safety_mode || "balanced"} onChange={(event) => update({ ai_followup_safety_mode: event.target.value })}>
                              <option value="strict">{t("taskDialog.strict")}</option>
                              <option value="balanced">{t("taskDialog.balanced")}</option>
                              <option value="creative">{t("taskDialog.creative")}</option>
                            </select>
                          </label>
                        </div>
                        {draft.ai_knowledge_base_source === "custom" && (
                          <textarea className="monitor-task-flat-textarea monitor-task-flat-textarea-compact" placeholder={t("taskDialog.customKnowledgePlaceholder")} value={draft.ai_knowledge_base || ""} onChange={(event) => update({ ai_knowledge_base: event.target.value })} />
                        )}
                        <Input placeholder={t("taskDialog.handoffKeywordsPlaceholder")} value={draft.ai_followup_auto_handoff_keywords || ""} onChange={(_, data) => update({ ai_followup_auto_handoff_keywords: data.value })} />
                      </div>
                    )}
                  </section>
                )}
                {activeTab === "groups" && (
                  <section className="group-message-section group-message-tab-panel group-message-list-panel">
                    <div className="monitor-task-group-toolbar">
                      <Button onClick={() => setGroupImportOpen(true)}>
                        {t("taskDialog.externalImport")}
                      </Button>
                      <Button
                        appearance="secondary"
                        onClick={() => void openResourcePicker()}
                      >
                        {t("taskDialog.chooseFromLibrary")}
                      </Button>
                      <Button
                        appearance="secondary"
                        disabled={!selectedTaskGroupCount}
                        onClick={removeSelectedTaskGroups}
                      >
                        {t("taskDialog.batchDelete")}
                        {selectedTaskGroupCount
                          ? `(${selectedTaskGroupCount})`
                          : ""}
                      </Button>
                    </div>
                    <div className="group-message-data-table monitor-task-group-table">
                      <div className="group-message-data-table-header">
                        <span className="group-message-selection-cell">
                          <input
                            ref={taskGroupSelectAllRef}
                            aria-label={t("taskDialog.selectAllGroups")}
                            checked={allTaskGroupsSelected}
                            disabled={draft.task_groups.length === 0}
                            onChange={(event) =>
                              toggleAllTaskGroups(event.target.checked)
                            }
                            type="checkbox"
                          />
                        </span>
                        <span>{t("taskDialog.groupLink")}</span>
                        <span>{t("taskDialog.groupName")}</span>
                        <span>{t("taskDialog.members")}</span>
                        <span>{t("taskDialog.boundAccount")}</span>
                        <span>{t("taskDialog.actions")}</span>
                      </div>
                      <div className="group-message-data-table-body">
                        {draft.task_groups.length === 0 ? (
                          <div className="group-message-data-table-empty">
                            {t("taskDialog.noTargetGroups")}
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
                                    aria-label={t("taskDialog.selectTargetGroup", { name: group.group_name || group.group_link })}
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
                                    <option value="">{t("taskDialog.unassigned")}</option>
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
                                    title={t("taskDialog.refresh")}
                                    type="button"
                                  >
                                    <RefreshTaskIcon />
                                  </button>
                                  <button
                                    className="group-message-table-icon delete"
                                    onClick={() => removeTaskGroup(index)}
                                    title={t("common.delete")}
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
                        {t("taskDialog.chooseAccounts")}
                      </Button>
                    </div>
                    <div className="group-message-data-table monitor-task-account-table">
                      <div className="group-message-data-table-header">
                        <span>{t("taskDialog.accountIdentity")}</span>
                        <span>{t("taskDialog.accountId")}</span>
                        <span>{t("taskDialog.group")}</span>
                        <span>{t("taskDialog.status")}</span>
                        <span>{t("taskDialog.responsibleGroups")}</span>
                        <span>{t("taskDialog.actions")}</span>
                      </div>
                      <div className="group-message-data-table-body">
                        {selectedAccounts.length === 0 ? (
                          <div className="group-message-data-table-empty">
                            {t("taskDialog.noTaskAccounts")}
                          </div>
                        ) : (
                          selectedAccounts.map((account) => {
                            const phone = account.phone.trim();
                            const displayName = account.display_name.trim();
                            const primaryIdentity =
                              phone || displayName || String(account.id);
                            const phoneDigits = phone.replace(/\D/g, "");
                            const displayNameIsPhone = Boolean(
                              phoneDigits &&
                                /^[+\d\s()-]+$/.test(displayName) &&
                                displayName.replace(/\D/g, "") === phoneDigits,
                            );
                            const showDisplayName = Boolean(
                              displayName &&
                                displayName !== primaryIdentity &&
                                !displayNameIsPhone,
                            );

                            return (
                              <div
                                className="group-message-data-table-row"
                                key={account.id}
                              >
                                <span
                                  className="monitor-task-account-identity"
                                  title={
                                    showDisplayName
                                      ? `${primaryIdentity} ${displayName}`
                                      : primaryIdentity
                                  }
                                >
                                  <span className="group-message-table-cell-ellipsis">
                                    {primaryIdentity}
                                  </span>
                                  {showDisplayName ? (
                                    <span className="group-message-table-cell-ellipsis monitor-task-account-name">
                                      {displayName}
                                    </span>
                                  ) : null}
                                </span>
                                <span className="monitor-task-account-id">
                                  {account.id}
                                </span>
                                <span>
                                  {account.group_name ||
                                    t("taskDialog.ungrouped")}
                                </span>
                                <span>
                                  <span
                                    className={`status-chip account-status-${account.status || "offline"}`}
                                  >
                                    {formatAccountStatus(account.status, t)}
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
                                            account_ids:
                                              group.account_ids.filter(
                                                (id) => id !== account.id,
                                              ),
                                          })),
                                      })
                                    }
                                    title={t("taskDialog.remove")}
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
                {visibleActiveTab === "hits" && editing && (
                  <section className="group-message-section group-message-tab-panel group-message-list-panel">
                    <div className="monitor-task-hit-summary">
                      {t("taskDialog.hitSummary")}
                    </div>
                    <div className="group-message-data-table monitor-task-hit-table">
                      <div className="group-message-data-table-header">
                        <span>{t("taskDialog.time")}</span>
                        <span>{t("taskDialog.status")}</span>
                        <span>{t("taskDialog.group")}</span>
                        <span>{t("taskDialog.keyword")}</span>
                        <span>{t("taskDialog.target")}</span>
                        <span>{t("taskDialog.type")}</span>
                        <span>{t("taskDialog.details")}</span>
                      </div>
                      <div className="group-message-data-table-body">
                        {monitorHits.length === 0 ? (
                          <div className="group-message-data-table-empty">
                            {t("taskDialog.noHits")}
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
                                  ? t("taskDialog.dm")
                                  : t("taskDialog.forward")}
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
                {t("taskDialog.cancel")}
              </Button>
              <Button
                appearance="secondary"
                disabled={busy}
                onClick={() => onSave("draft")}
              >
                {saving && !starting ? t("taskDialog.saving") : t("taskDialog.save")}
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
                aria-label={t("taskDialog.importGroupLinks")}
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>{t("taskDialog.importGroupLinks")}</h3>
                </div>
                <div className="task-inline-panel-body">
                  <textarea
                    className="group-message-textarea group-message-import-textarea"
                    placeholder={t("taskDialog.importGroupLinksPlaceholder")}
                    value={groupImportText}
                    onChange={(event) => setGroupImportText(event.target.value)}
                  />
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setGroupImportOpen(false)}>
                    {t("taskDialog.cancel")}
                  </Button>
                  <Button
                    appearance="secondary"
                    onClick={() => setGroupImportText("")}
                  >
                    {t("taskDialog.clear")}
                  </Button>
                  <Button appearance="primary" onClick={applyGroupImport}>
                    {t("taskDialog.import")}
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
                aria-label={t("taskDialog.chooseAccounts")}
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>{t("taskDialog.chooseAccounts")}</h3>
                  <select
                    className="task-field-select task-resource-picker-filter"
                    value={accountFilter}
                    onChange={(event) => {
                      setAccountFilter(event.target.value);
                      setAccountPickerPage(1);
                    }}
                  >
                    <option value="all">{t("taskDialog.allFolders")}</option>
                    <option value="none">{t("taskDialog.ungrouped")}</option>
                    {accountGroups.map((group) => (
                      <option key={group.id} value={String(group.id)}>
                        {group.name}
                      </option>
                    ))}
                  </select>
                  <select
                    aria-label={t("taskDialog.status")}
                    className="task-field-select task-resource-picker-filter task-account-status-filter"
                    value={accountStatusFilter}
                    onChange={(event) => {
                      setAccountStatusFilter(event.target.value);
                      setAccountPickerPage(1);
                    }}
                  >
                    <option value="all">{t("taskDialog.allAccountStatuses")}</option>
                    <option value="online">{t("taskDialog.accountOnline")}</option>
                    <option value="offline">{t("taskDialog.accountOffline")}</option>
                    <option value="validating">{t("taskDialog.accountValidating")}</option>
                    <option value="exception">{t("taskDialog.accountException")}</option>
                  </select>
                  <Input
                    className="task-resource-picker-search"
                    placeholder={t("taskDialog.searchAccounts")}
                    value={accountSearch}
                    onChange={(_, data) => {
                      setAccountSearch(data.value);
                      setAccountPickerPage(1);
                    }}
                  />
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
                      <span>{t("taskDialog.phone")}</span>
                      <span>{t("taskDialog.status")}</span>
                      <span>{t("taskDialog.group")}</span>
                    </div>
                    <div className="task-resource-picker-body">
                      {pagedFilteredAccounts.length === 0 ? (
                        <div className="group-message-data-table-empty">
                          {normalizedAccountSearch || accountStatusFilter !== "all"
                            ? t("taskDialog.noAccountSearchResults")
                            : t("taskDialog.noAccountsInGroup")}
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
                            <span>{formatAccountStatus(account.status, t)}</span>
                            <span>{account.group_name || t("taskDialog.ungrouped")}</span>
                          </label>
                        ))
                      )}
                    </div>
                  </div>
                  {filteredAccounts.length > ACCOUNT_PICKER_PAGE_SIZE && (
                    <div className="task-picker-pagination">
                      <span>
                        {t("taskDialog.pagination", { total: filteredAccounts.length, page: accountPickerCurrentPage, totalPages: accountPickerTotalPages })}
                      </span>
                      <div className="task-picker-pagination-actions">
                        <button
                          disabled={accountPickerCurrentPage <= 1}
                          onClick={() => setAccountPickerPage((v) => v - 1)}
                          type="button"
                        >
                          {t("taskDialog.previousPage")}
                        </button>
                        <button
                          disabled={
                            accountPickerCurrentPage >= accountPickerTotalPages
                          }
                          onClick={() => setAccountPickerPage((v) => v + 1)}
                          type="button"
                        >
                          {t("taskDialog.nextPage")}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="task-inline-panel-actions">
                  <span className="task-resource-picker-count">
                    {t("taskDialog.selectedCount", { count: draftSelectedAccountIds.length })}
                  </span>
                  <Button onClick={() => setAccountPickerOpen(false)}>
                    {t("taskDialog.cancel")}
                  </Button>
                  <Button appearance="primary" onClick={confirmAccountPicker}>
                    {t("taskDialog.confirmSelect")}
                  </Button>
                </div>
              </section>
            </div>
          )}
          {previewOpen && (
            <div className="task-inline-layer" role="presentation">
              <div className="task-inline-backdrop" onClick={onClosePreview} />
              <section
                aria-label={t("taskDialog.previewGenerate")}
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>{t("taskDialog.previewGenerate")}</h3>
                </div>
                <div className="task-inline-panel-body">
                  <div className="group-message-preview-list">
                    {previewLoading ? (
                      <div className="group-message-preview-item">
                        {t("taskDialog.generating")}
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
                        {t("taskDialog.noPreview")}
                      </div>
                    )}
                  </div>
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={onClosePreview}>{t("taskDialog.close")}</Button>
                  <Button appearance="primary" onClick={onPreviewFirstReplies}>
                    {t("taskDialog.regenerate")}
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
                aria-label={t("taskDialog.chooseGroupsFromLibrary")}
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>{t("taskDialog.chooseGroupsFromLibrary")}</h3>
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
                      <span>{t("taskDialog.link")}</span>
                      <span>{t("taskDialog.name")}</span>
                      <span>{t("taskDialog.language")}</span>
                      <span>{t("taskDialog.members")}</span>
                    </div>
                    <div className="task-resource-picker-body">
                      {pagedResourcePickerItems.length === 0 ? (
                        <div className="group-message-data-table-empty">
                          {t("taskDialog.noGroupResources")}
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
                        {t("taskDialog.pagination", { total: filteredResourcePickerItems.length, page: resourcePickerCurrentPage, totalPages: resourcePickerTotalPages })}
                      </span>
                      <div className="task-picker-pagination-actions">
                        <button
                          disabled={resourcePickerCurrentPage <= 1}
                          onClick={() => setResourcePickerPage((v) => v - 1)}
                          type="button"
                        >
                          {t("taskDialog.previousPage")}
                        </button>
                        <button
                          disabled={
                            resourcePickerCurrentPage >=
                            resourcePickerTotalPages
                          }
                          onClick={() => setResourcePickerPage((v) => v + 1)}
                          type="button"
                        >
                          {t("taskDialog.nextPage")}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="task-inline-panel-actions">
                  <span className="task-resource-picker-count">
                    {t("taskDialog.selectedCount", { count: resourcePickerSelected.size })}
                  </span>
                  <Button onClick={() => setResourcePickerOpen(false)}>
                    {t("taskDialog.cancel")}
                  </Button>
                  <Button appearance="primary" onClick={confirmResourcePicker}>
                    {t("taskDialog.confirmAdd")}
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
