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
  Radio,
  RadioGroup,
  Tab,
  TabList,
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
type TaskGroup = {
  group_link: string;
  group_name: string;
  member_count: number;
  account_ids: number[];
  assigned_account_id?: number | null;
};
type ResourceItem = {
  id: number;
  link: string;
  display_link: string;
  title: string;
  member_count: number;
  language?: string;
  tag_ids?: number[];
  tag_names?: string[];
};
type ScheduleMode = "continuous" | "once" | "recurring";
type EndCondition = "never" | "until_count" | "until_time";
type DialogTab = "basic" | "groups" | "accounts" | "results";

export type ActiveUserCollectConfig = {
  collection_mode: "activity" | "last_seen";
  lookback_hours: number;
  min_messages: number;
  sampled_messages_per_user: number;
  last_seen_within_hours: number;
  exclude_bots: number;
  require_username: number;
  exclude_premium: number;
  only_premium: number;
  language_whitelist: string;
  exclude_existing_customers: number;
  dedupe_pool: number;
  pool_tag: string;
  max_users_per_group_per_run: number;
  max_users_total: number;
  schedule_mode: ScheduleMode;
  recurring_minutes: number;
  active_window_start: string;
  active_window_end: string;
  end_condition: EndCondition;
  end_until: string;
  end_target_count: number;
  note: string;
};

export type ActiveUserCollectTaskPayload = {
  id?: number;
  name: string;
  category: "active_user_collect";
  behavior_mode: string;
  description: string;
  task_groups: TaskGroup[];
  group_links: string[];
  account_ids: number[];
  active_user_collect_config: ActiveUserCollectConfig;
  status: string;
  poll_interval_seconds: number;
  skip_join_monitor: boolean;
};

type InitialTask = Partial<
  Omit<ActiveUserCollectTaskPayload, "category" | "active_user_collect_config">
> & {
  id?: number;
  category?: string;
  active_user_collect_config?:
    | Partial<ActiveUserCollectConfig>
    | Record<string, unknown>;
};

type Props = {
  open: boolean;
  apiBase: string;
  accounts: Account[];
  accountGroups: AccountGroup[];
  editingTask?: InitialTask | null;
  saving?: boolean;
  starting?: boolean;
  statusChanging?: boolean;
  onClose: () => void;
  onRefreshTaskGroupSnapshot?: (
    index: number,
    groupLink: string,
    accountIds: number[],
  ) => Promise<{ group_name: string; member_count: number } | null>;
  onSave: (
    payload: ActiveUserCollectTaskPayload,
  ) => Promise<{ ok: boolean; id?: number }>;
  onSaveAndStart?: (payload: ActiveUserCollectTaskPayload) => Promise<void>;
  onSetStatus?: (
    taskId: number,
    status: "running" | "stopped",
  ) => Promise<void>;
};

const DEFAULT_CONFIG: ActiveUserCollectConfig = {
  collection_mode: "activity",
  lookback_hours: 24,
  min_messages: 3,
  sampled_messages_per_user: 3,
  last_seen_within_hours: 24,
  exclude_bots: 1,
  require_username: 0,
  exclude_premium: 0,
  only_premium: 0,
  language_whitelist: "",
  exclude_existing_customers: 1,
  dedupe_pool: 1,
  pool_tag: "",
  max_users_per_group_per_run: 200,
  max_users_total: 0,
  schedule_mode: "continuous",
  recurring_minutes: 360,
  active_window_start: "",
  active_window_end: "",
  end_condition: "never",
  end_until: "",
  end_target_count: 0,
  note: "",
};

const PICKER_PAGE_SIZE = 30;

function normalizeTaskGroupLink(value: string) {
  return value
    .trim()
    .replace(/^https?:\/\//i, "")
    .replace(/\/+$/, "")
    .toLowerCase();
}

function inferGroupName(link: string, fallback: string) {
  const cleaned = link
    .trim()
    .replace(/^https?:\/\//i, "")
    .replace(/\/+$/, "");
  const segment = cleaned.split("/").filter(Boolean).pop() || cleaned;
  return segment ? segment.replace(/^@+/, "@") : fallback;
}

function sortIdsByAccountOrder(accounts: Account[], ids: number[]) {
  const uniqueIds = Array.from(
    new Set(ids.map(Number).filter((id) => Number.isInteger(id) && id > 0)),
  );
  const order = new Map(accounts.map((account, index) => [account.id, index]));
  return uniqueIds.sort(
    (a, b) => (order.get(a) ?? 999999) - (order.get(b) ?? 999999),
  );
}

function formatAccountStatus(
  status: string | undefined,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  return (
    {
      online: t("taskDialog.accountOnline"),
      offline: t("taskDialog.accountOffline"),
      connecting: t("accounts.statusConnecting"),
      validating: t("taskDialog.accountValidating"),
      frozen: t("accounts.statusFrozen"),
      unauthorized: t("accounts.statusUnauthorized"),
      error: t("taskDialog.accountException"),
    }[status || ""] ||
    status ||
    t("taskDialog.accountUnknown")
  );
}

export function ActiveUserCollectTaskDialog({
  open,
  apiBase,
  accounts,
  accountGroups,
  editingTask,
  saving,
  starting,
  onClose,
  onRefreshTaskGroupSnapshot,
  onSave,
  onSaveAndStart,
}: Props) {
  const { t } = useI18n();
  const [activeTab, setActiveTab] = useState<DialogTab>("basic");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [config, setConfig] = useState<ActiveUserCollectConfig>(DEFAULT_CONFIG);
  const [taskGroups, setTaskGroups] = useState<TaskGroup[]>([]);
  const [accountIds, setAccountIds] = useState<number[]>([]);
  const [groupImportOpen, setGroupImportOpen] = useState(false);
  const [groupImportText, setGroupImportText] = useState("");
  const [selectedTaskGroupKeys, setSelectedTaskGroupKeys] = useState<
    Set<string>
  >(new Set());
  const taskGroupSelectAllRef = useRef<HTMLInputElement | null>(null);
  const [accountPickerOpen, setAccountPickerOpen] = useState(false);
  const [accountFilter, setAccountFilter] = useState("all");
  const [accountPickerPage, setAccountPickerPage] = useState(1);
  const [draftSelectedAccountIds, setDraftSelectedAccountIds] = useState<
    number[]
  >([]);
  const [resourcePickerOpen, setResourcePickerOpen] = useState(false);
  const [resourcePickerItems, setResourcePickerItems] = useState<
    ResourceItem[]
  >([]);
  const [resourcePickerSearch, setResourcePickerSearch] = useState("");
  const [resourcePickerTagFilter, setResourcePickerTagFilter] = useState<string[]>([]);
  const [resourcePickerLanguage, setResourcePickerLanguage] = useState("");
  const [resourcePickerTags, setResourcePickerTags] = useState<
    { id: number; name: string }[]
  >([]);
  const [resourcePickerSelected, setResourcePickerSelected] = useState<
    Set<number>
  >(new Set());
  const [resourcePickerPage, setResourcePickerPage] = useState(1);

  useEffect(() => {
    if (open && editingTask) {
      setName(editingTask.name || "");
      setDescription(editingTask.description || "");
      setConfig({
        ...DEFAULT_CONFIG,
        ...(editingTask.active_user_collect_config || {}),
      });
      setTaskGroups(editingTask.task_groups || []);
      setAccountIds(
        sortIdsByAccountOrder(accounts, editingTask.account_ids || []),
      );
    } else if (open) {
      setName("");
      setDescription("");
      setConfig(DEFAULT_CONFIG);
      setTaskGroups([]);
      setAccountIds([]);
    }
    setActiveTab("basic");
    setSelectedTaskGroupKeys(new Set());
  }, [open, editingTask?.id]);

  const selectedAccounts = useMemo(
    () =>
      accountIds
        .map((id) => accounts.find((account) => account.id === id))
        .filter(Boolean) as Account[],
    [accounts, accountIds],
  );
  const filteredAccounts = accounts.filter((account) =>
    accountFilter === "all"
      ? true
      : accountFilter === "none"
        ? account.group_id == null
        : String(account.group_id ?? "") === accountFilter,
  );
  const accountPickerTotalPages = Math.max(
    1,
    Math.ceil(filteredAccounts.length / PICKER_PAGE_SIZE),
  );
  const accountPickerCurrentPage = Math.min(
    accountPickerPage,
    accountPickerTotalPages,
  );
  const pagedFilteredAccounts = filteredAccounts.slice(
    (accountPickerCurrentPage - 1) * PICKER_PAGE_SIZE,
    accountPickerCurrentPage * PICKER_PAGE_SIZE,
  );
  const allVisibleSelected =
    filteredAccounts.length > 0 &&
    filteredAccounts.every((account) =>
      draftSelectedAccountIds.includes(account.id),
    );

  const taskGroupSelectionKeys = useMemo(
    () =>
      taskGroups.map(
        (group, index) =>
          `${normalizeTaskGroupLink(group.group_link)}-${index}`,
      ),
    [taskGroups],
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
  }, [someTaskGroupsSelected]);

  const updateConfig = <K extends keyof ActiveUserCollectConfig>(
    key: K,
    value: ActiveUserCollectConfig[K],
  ) => setConfig((prev) => ({ ...prev, [key]: value }));
  const applyTaskGroups = (nextGroups: TaskGroup[]) => {
    setTaskGroups(nextGroups);
    setAccountIds(
      sortIdsByAccountOrder(accounts, [
        ...accountIds,
        ...nextGroups.flatMap((item) => item.account_ids || []),
      ]),
    );
  };
  const updateGroupAccounts = (index: number, ids: number[]) =>
    applyTaskGroups(
      taskGroups.map((item, itemIndex) =>
        itemIndex === index
          ? {
              ...item,
              account_ids: sortIdsByAccountOrder(accounts, ids),
              assigned_account_id: ids[0] || null,
            }
          : item,
      ),
    );
  const removeTaskGroup = (index: number) => {
    applyTaskGroups(taskGroups.filter((_, itemIndex) => itemIndex !== index));
    setSelectedTaskGroupKeys(new Set());
  };
  const toggleTaskGroupSelection = (key: string, checked: boolean) =>
    setSelectedTaskGroupKeys((current) => {
      const next = new Set(current);
      checked ? next.add(key) : next.delete(key);
      return next;
    });
  const toggleAllTaskGroups = (checked: boolean) =>
    setSelectedTaskGroupKeys(new Set(checked ? taskGroupSelectionKeys : []));
  const removeSelectedTaskGroups = () => {
    applyTaskGroups(
      taskGroups.filter(
        (_, index) => !selectedTaskGroupKeys.has(taskGroupSelectionKeys[index]),
      ),
    );
    setSelectedTaskGroupKeys(new Set());
  };

  const applyGroupImport = () => {
    const links = groupImportText
      .split(/[\n,，]+/)
      .map((item) => item.trim())
      .filter(Boolean);
    if (!links.length) return;
    const existing = new Set(
      taskGroups.map((item) => normalizeTaskGroupLink(item.group_link)),
    );
    const appended = links
      .filter((link) => !existing.has(normalizeTaskGroupLink(link)))
      .map((link) => ({
        group_link: link,
        group_name: inferGroupName(link, t("taskDialog.unnamedGroup")),
        member_count: 0,
        account_ids: accountIds.length ? [accountIds[0]] : [],
      }));
    applyTaskGroups([...taskGroups, ...appended]);
    setGroupImportText("");
    setGroupImportOpen(false);
  };

  const openAccountPicker = () => {
    setDraftSelectedAccountIds(accountIds);
    setAccountPickerOpen(true);
  };
  const toggleVisibleAccounts = (checked: boolean) => {
    const visibleIds = filteredAccounts.map((account) => account.id);
    setDraftSelectedAccountIds((current) =>
      sortIdsByAccountOrder(
        accounts,
        checked
          ? [...current, ...visibleIds]
          : current.filter((id) => !visibleIds.includes(id)),
      ),
    );
  };
  const toggleAccount = (accountId: number, checked: boolean) =>
    setDraftSelectedAccountIds((current) =>
      sortIdsByAccountOrder(
        accounts,
        checked
          ? [...current, accountId]
          : current.filter((id) => id !== accountId),
      ),
    );
  const confirmAccountPicker = () => {
    const nextIds = sortIdsByAccountOrder(accounts, draftSelectedAccountIds);
    const nextGroups = taskGroups.map((group, index) => ({
      ...group,
      account_ids: nextIds.length ? [nextIds[index % nextIds.length]] : [],
      assigned_account_id: nextIds.length
        ? nextIds[index % nextIds.length]
        : null,
    }));
    setAccountIds(nextIds);
    setTaskGroups(nextGroups);
    setAccountPickerOpen(false);
  };

  async function openResourcePicker() {
    setResourcePickerOpen(true);
    setResourcePickerSearch("");
    setResourcePickerTagFilter([]);
    setResourcePickerLanguage("");
    setResourcePickerSelected(new Set());
    setResourcePickerPage(1);
    try {
      const [resResponse, tagResponse] = await Promise.all([
        fetch(`${apiBase}/api/tg-resources/for-sending?kind=group`),
        fetch(`${apiBase}/api/tg-resource-categories`),
      ]);
      if (resResponse.ok) {
        const data = (await resResponse.json()) as { items: ResourceItem[] };
        const items = data.items || [];
        const existing = new Set(
          taskGroups.map((item) => normalizeTaskGroupLink(item.group_link)),
        );
        setResourcePickerItems(items);
        setResourcePickerSelected(
          new Set(
            items
              .filter((item) =>
                existing.has(
                  normalizeTaskGroupLink(item.display_link || item.link),
                ),
              )
              .map((item) => item.id),
          ),
        );
      }
      if (tagResponse.ok)
        setResourcePickerTags(
          (
            (await tagResponse.json()) as {
              items: { id: number; name: string }[];
            }
          ).items || [],
        );
    } catch {
      /* ignore */
    }
  }

  const filteredResourcePickerItems = useMemo(() => {
    let list = resourcePickerItems;
    if (resourcePickerTagFilter.length > 0)
      list = list.filter(
        (item) => item.tag_ids && item.tag_ids.some(id => resourcePickerTagFilter.includes(String(id)))
      );
    if (resourcePickerLanguage)
      list = list.filter(
        (item) =>
          (item.language || "").toLowerCase() ===
          resourcePickerLanguage.toLowerCase(),
      );
    const term = resourcePickerSearch.trim().toLowerCase();
    if (term)
      list = list.filter(
        (item) =>
          (item.display_link || item.link || "").toLowerCase().includes(term) ||
          (item.title || "").toLowerCase().includes(term),
      );
    return list;
  }, [
    resourcePickerItems,
    resourcePickerSearch,
    resourcePickerTagFilter,
    resourcePickerLanguage,
  ]);
  const resourcePickerTotalPages = Math.max(
    1,
    Math.ceil(filteredResourcePickerItems.length / PICKER_PAGE_SIZE),
  );
  const resourcePickerCurrentPage = Math.min(
    resourcePickerPage,
    resourcePickerTotalPages,
  );
  const pagedResourcePickerItems = filteredResourcePickerItems.slice(
    (resourcePickerCurrentPage - 1) * PICKER_PAGE_SIZE,
    resourcePickerCurrentPage * PICKER_PAGE_SIZE,
  );
  const confirmResourcePicker = () => {
    const existing = new Set(
      taskGroups.map((item) => normalizeTaskGroupLink(item.group_link)),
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
        account_ids: accountIds.length ? [accountIds[0]] : [],
      }));
    if (appended.length) applyTaskGroups([...taskGroups, ...appended]);
    setResourcePickerOpen(false);
  };

  const buildPayload = (): ActiveUserCollectTaskPayload => ({
    id: editingTask?.id,
    name: name.trim(),
    category: "active_user_collect",
    behavior_mode: "collect",
    description: description.trim(),
    task_groups: taskGroups,
    group_links: taskGroups.map((g) => g.group_link),
    account_ids: accountIds,
    active_user_collect_config: config,
    status: editingTask?.status || "draft",
    poll_interval_seconds: 60,
    skip_join_monitor: true,
  });

  const validateAndSubmit = async (
    runner: (payload: ActiveUserCollectTaskPayload) => Promise<unknown>,
    strictValidation: boolean = true,
  ) => {
    if (!name.trim()) return alert(t("activeCollectDialog.nameRequired"));
    if (strictValidation) {
      if (!taskGroups.length)
        return alert(t("activeCollectDialog.groupRequired"));
      if (!accountIds.length)
        return alert(t("activeCollectDialog.accountRequired"));
      if (taskGroups.some((group) => !group.account_ids.length))
        return alert(t("activeCollectDialog.assignmentRequired"));
    }
    await runner(buildPayload());
  };

  return (
    <>
      <Dialog open={open} onOpenChange={(_, data) => !data.open && onClose()}>
        <DialogSurface className="monitor-task-dialog-surface active-user-collect-dialog-surface">
          <DialogBody className="group-message-dialog-body">
            <DialogTitle>
              {editingTask?.id
                ? t("activeCollectDialog.editTitle")
                : t("activeCollectDialog.newTitle")}
            </DialogTitle>
            <DialogContent className="group-message-dialog-content gmt-dialog-content-fixed">
              <TabList
                className="group-message-tab-list"
                selectedValue={activeTab}
                onTabSelect={(_, data) => setActiveTab(data.value as DialogTab)}
              >
                <Tab value="basic">{t("activeCollectDialog.basic")}</Tab>
                <Tab value="groups">
                  {t("taskDialog.groupsTab", { count: taskGroups.length })}
                </Tab>
                <Tab value="accounts">
                  {t("taskDialog.accountsTab", { count: accountIds.length })}
                </Tab>
                {editingTask?.id && (
                  <Tab value="results">
                    {t("activeCollectDialog.resultsTab")}
                  </Tab>
                )}
              </TabList>
              <div className="group-message-tab-scroll active-user-collect-tab-scroll">
                {activeTab === "basic" && (
                  <BasicTab
                    config={config}
                    description={description}
                    name={name}
                    setDescription={setDescription}
                    setName={setName}
                    updateConfig={updateConfig}
                  />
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
                            disabled={!taskGroups.length}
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
                        {taskGroups.length === 0 ? (
                          <div className="group-message-data-table-empty">
                            {t("taskDialog.noTargetGroups")}
                          </div>
                        ) : (
                          taskGroups.map((group, index) => {
                            const groupKey = taskGroupSelectionKeys[index];
                            return (
                              <div
                                className="group-message-data-table-row"
                                key={groupKey}
                              >
                                <span className="group-message-selection-cell">
                                  <input
                                    aria-label={t(
                                      "taskDialog.selectTargetGroup",
                                      {
                                        name:
                                          group.group_name || group.group_link,
                                      },
                                    )}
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
                                    <option value="">
                                      {t("taskDialog.unassigned")}
                                    </option>
                                    {accountIds.map((accountId) => {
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
                                    onClick={() =>
                                      void onRefreshTaskGroupSnapshot?.(
                                        index,
                                        group.group_link,
                                        group.account_ids,
                                      ).then((snapshot) => {
                                        if (snapshot)
                                          setTaskGroups((current) =>
                                            current.map((item, itemIndex) =>
                                              itemIndex === index
                                                ? {
                                                    ...item,
                                                    group_name:
                                                      snapshot.group_name ||
                                                      item.group_name,
                                                    member_count: Number(
                                                      snapshot.member_count ||
                                                        0,
                                                    ),
                                                  }
                                                : item,
                                            ),
                                          );
                                      })
                                    }
                                    title={t("taskDialog.refresh")}
                                    type="button"
                                  >
                                    ↻
                                  </button>
                                  <button
                                    className="group-message-table-icon delete"
                                    onClick={() => removeTaskGroup(index)}
                                    title={t("common.delete")}
                                    type="button"
                                  >
                                    ×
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
                        <span>{t("taskDialog.phone")}</span>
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
                                  taskGroups.filter((group) =>
                                    group.account_ids.includes(account.id),
                                  ).length
                                }
                              </span>
                              <div className="group-message-row-actions">
                                <button
                                  className="group-message-table-icon delete"
                                  onClick={() => {
                                    const nextIds = accountIds.filter(
                                      (id) => id !== account.id,
                                    );
                                    setAccountIds(nextIds);
                                    setTaskGroups(
                                      taskGroups.map((group) => ({
                                        ...group,
                                        account_ids: group.account_ids.filter(
                                          (id) => id !== account.id,
                                        ),
                                      })),
                                    );
                                  }}
                                  title={t("taskDialog.remove")}
                                  type="button"
                                >
                                  ×
                                </button>
                              </div>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  </section>
                )}
                {activeTab === "results" && editingTask?.id && (
                  <ResultsTab apiBase={apiBase} taskId={editingTask.id} />
                )}
              </div>
            </DialogContent>
            <DialogActions>
              <Button appearance="secondary" onClick={onClose}>
                {t("taskDialog.cancel")}
              </Button>
              <Button
                appearance="secondary"
                onClick={() => void validateAndSubmit(onSave, false)}
                disabled={saving}
              >
                {saving && !starting
                  ? t("taskDialog.saving")
                  : t("activeCollectDialog.saveDraft")}
              </Button>
              {onSaveAndStart && (
                <Button
                  appearance="primary"
                  onClick={() => void validateAndSubmit(onSaveAndStart, true)}
                  disabled={saving}
                >
                  {starting
                    ? t("taskDialog.starting")
                    : t("activeCollectDialog.saveAndStart")}
                </Button>
              )}
            </DialogActions>
          </DialogBody>
          {groupImportOpen && (
            <InlineImportPanel
              groupImportText={groupImportText}
              setGroupImportText={setGroupImportText}
              onApply={applyGroupImport}
              onClose={() => setGroupImportOpen(false)}
            />
          )}
          {accountPickerOpen && (
            <AccountPicker
              accountFilter={accountFilter}
              accountGroups={accountGroups}
              allVisibleSelected={allVisibleSelected}
              draftSelectedAccountIds={draftSelectedAccountIds}
              filteredAccounts={filteredAccounts}
              page={accountPickerCurrentPage}
              pagedAccounts={pagedFilteredAccounts}
              totalPages={accountPickerTotalPages}
              onClose={() => setAccountPickerOpen(false)}
              onConfirm={confirmAccountPicker}
              onFilterChange={(value) => {
                setAccountFilter(value);
                setAccountPickerPage(1);
              }}
              onPageChange={setAccountPickerPage}
              onToggleAccount={toggleAccount}
              onToggleVisible={toggleVisibleAccounts}
            />
          )}
          {resourcePickerOpen && (
            <ResourcePicker
              tags={resourcePickerTags}
              tagFilter={resourcePickerTagFilter}
              currentPage={resourcePickerCurrentPage}
              items={pagedResourcePickerItems}
              selected={resourcePickerSelected}
              search={resourcePickerSearch}
              language={resourcePickerLanguage}
              languages={Array.from(
                new Set(
                  resourcePickerItems
                    .map((item) => item.language)
                    .filter((lang): lang is string => Boolean(lang)),
                ),
              )}
              totalItems={filteredResourcePickerItems.length}
              totalPages={resourcePickerTotalPages}
              onTagFilterChange={(value) => {
                setResourcePickerTagFilter(value);
                setResourcePickerPage(1);
              }}
              onLanguageChange={(value) => {
                setResourcePickerLanguage(value);
                setResourcePickerPage(1);
              }}
              onClose={() => setResourcePickerOpen(false)}
              onConfirm={confirmResourcePicker}
              onPageChange={setResourcePickerPage}
              onSearchChange={(value) => {
                setResourcePickerSearch(value);
                setResourcePickerPage(1);
              }}
              onSelectedChange={setResourcePickerSelected}
            />
          )}
        </DialogSurface>
      </Dialog>
    </>
  );
}

function BasicTab({
  config,
  description,
  name,
  setDescription,
  setName,
  updateConfig,
}: {
  config: ActiveUserCollectConfig;
  description: string;
  name: string;
  setDescription: (value: string) => void;
  setName: (value: string) => void;
  updateConfig: <K extends keyof ActiveUserCollectConfig>(
    key: K,
    value: ActiveUserCollectConfig[K],
  ) => void;
}) {
  const { t } = useI18n();
  return (
    <section className="active-user-basic-panel">
      {/* 1. 基础信息 —— 任务身份 */}
      <div className="active-user-basic-section">
        <div className="active-user-basic-section-head">
          <h3>{t("activeCollectDialog.basicInfo")}</h3>
          <span className="active-user-basic-section-hint">
            {t("activeCollectDialog.basicHint")}
          </span>
        </div>
        <div className="active-user-basic-grid active-user-basic-grid-2">
          <label className="gmt-field">
            <span className="task-field-label">{t("taskDialog.taskName")}</span>
            <Input
              className="task-field-input"
              placeholder={t("activeCollectDialog.taskNamePlaceholder")}
              value={name}
              onChange={(_, data) => setName(data.value)}
            />
          </label>
          <label className="gmt-field">
            <span className="task-field-label">
              {t("activeCollectDialog.description")}
            </span>
            <Input
              className="task-field-input"
              placeholder={t("activeCollectDialog.descriptionPlaceholder")}
              value={description}
              onChange={(_, data) => setDescription(data.value)}
            />
          </label>
        </div>
      </div>

      {/* 2. 采什么用户 —— 活跃判定 + 用户筛选（左右关联） */}
      <div className="active-user-basic-grid active-user-basic-grid-layout">
        <div className="active-user-basic-section">
          <div className="active-user-basic-section-head">
            <h3>{t("activeCollectDialog.activeRule")}</h3>
            <span className="active-user-basic-section-hint">
              {config.collection_mode === "activity"
                ? t("activeCollectDialog.activeHint")
                : t("activeCollectDialog.lastSeenHint")}
            </span>
          </div>
          <div
            className="active-user-schedule-row"
            style={{
              marginBottom: "12px",
              display: "flex",
              gap: "16px",
              flexWrap: "nowrap",
            }}
          >
            <RadioGroup
              className="active-user-schedule-radio"
              layout="horizontal"
              value={config.collection_mode}
              onChange={(_, data) =>
                updateConfig(
                  "collection_mode",
                  data.value as "activity" | "last_seen",
                )
              }
            >
              <Radio
                value="activity"
                label={t("activeCollectDialog.byActivity")}
              />
              <Radio
                value="last_seen"
                label={t("activeCollectDialog.byLastSeen")}
              />
            </RadioGroup>
          </div>
          {config.collection_mode === "activity" ? (
            <div className="active-user-basic-grid active-user-basic-grid-3 active-user-metric-grid">
              <label className="gmt-field">
                <span className="task-field-label">
                  {t("activeCollectDialog.lookbackHours")}
                </span>
                <Input
                  className="task-field-input"
                  type="number"
                  value={String(config.lookback_hours)}
                  onChange={(_, data) =>
                    updateConfig("lookback_hours", Number(data.value) || 24)
                  }
                />
              </label>
              <label className="gmt-field">
                <span className="task-field-label">
                  {t("activeCollectDialog.minMessages")}
                </span>
                <Input
                  className="task-field-input"
                  type="number"
                  value={String(config.min_messages)}
                  onChange={(_, data) =>
                    updateConfig("min_messages", Number(data.value) || 1)
                  }
                />
              </label>
              <label className="gmt-field">
                <span className="task-field-label">
                  {t("activeCollectDialog.sampledMessages")}
                </span>
                <Input
                  className="task-field-input"
                  type="number"
                  value={String(config.sampled_messages_per_user)}
                  onChange={(_, data) =>
                    updateConfig(
                      "sampled_messages_per_user",
                      Number(data.value) || 1,
                    )
                  }
                />
              </label>
            </div>
          ) : (
            <div className="active-user-basic-grid active-user-basic-grid-3 active-user-metric-grid">
              <label className="gmt-field">
                <span className="task-field-label">
                  {t("activeCollectDialog.lastSeenWithin")}
                </span>
                <select
                  className="task-field-select"
                  value={String(config.last_seen_within_hours)}
                  onChange={(event) =>
                    updateConfig(
                      "last_seen_within_hours",
                      Number(event.target.value),
                    )
                  }
                >
                  <option value="24">
                    {t("activeCollectDialog.within24h")}
                  </option>
                  <option value="72">
                    {t("activeCollectDialog.within72h")}
                  </option>
                  <option value="168">
                    {t("activeCollectDialog.within168h")}
                  </option>
                  <option value="720">
                    {t("activeCollectDialog.within720h")}
                  </option>
                  <option value="2160">
                    {t("activeCollectDialog.within2160h")}
                  </option>
                </select>
              </label>
              <div className="active-user-last-seen-note">
                {t("activeCollectDialog.hiddenMembersFallbackHint")}
              </div>
            </div>
          )}
        </div>

        <div className="active-user-basic-section">
          <div className="active-user-basic-section-head">
            <h3>{t("activeCollectDialog.userFilters")}</h3>
            <span className="active-user-basic-section-hint">
              {t("activeCollectDialog.userFiltersHint")}
            </span>
          </div>
          <div className="active-user-option-grid">
            <Checkbox
              checked={!!config.exclude_bots}
              label={t("activeCollectDialog.excludeBots")}
              onChange={(_, data) =>
                updateConfig("exclude_bots", data.checked ? 1 : 0)
              }
            />
            <Checkbox
              checked={!!config.require_username}
              label={t("activeCollectDialog.requireUsername")}
              onChange={(_, data) =>
                updateConfig("require_username", data.checked ? 1 : 0)
              }
            />
            <Checkbox
              checked={!!config.only_premium}
              disabled={!!config.exclude_premium}
              label={t("activeCollectDialog.onlyPremium")}
              onChange={(_, data) =>
                updateConfig("only_premium", data.checked ? 1 : 0)
              }
            />
            <Checkbox
              checked={!!config.exclude_premium}
              disabled={!!config.only_premium}
              label={t("activeCollectDialog.excludePremium")}
              onChange={(_, data) =>
                updateConfig("exclude_premium", data.checked ? 1 : 0)
              }
            />
          </div>
          <label className="gmt-field">
            <span className="task-field-label">
              {t("activeCollectDialog.languageWhitelist")}
            </span>
            <Input
              className="task-field-input"
              placeholder={t(
                "activeCollectDialog.languageWhitelistPlaceholder",
              )}
              value={config.language_whitelist}
              onChange={(_, data) =>
                updateConfig("language_whitelist", data.value)
              }
            />
          </label>
        </div>
      </div>

      {/* 3. 配额与去重 —— 整行展开 */}
      <div className="active-user-basic-section">
        <div className="active-user-basic-section-head">
          <h3>{t("activeCollectDialog.quotaDedupe")}</h3>
          <span className="active-user-basic-section-hint">
            {t("activeCollectDialog.quotaDedupeHint")}
          </span>
        </div>
        <div className="active-user-checkbox-row">
          <Checkbox
            checked={!!config.exclude_existing_customers}
            label={t("activeCollectDialog.excludeExistingCustomers")}
            onChange={(_, data) =>
              updateConfig("exclude_existing_customers", data.checked ? 1 : 0)
            }
          />
          <Checkbox
            checked={!!config.dedupe_pool}
            label={t("activeCollectDialog.dedupePool")}
            onChange={(_, data) =>
              updateConfig("dedupe_pool", data.checked ? 1 : 0)
            }
          />
        </div>
        <div className="active-user-basic-grid active-user-basic-grid-3">
          <label className="gmt-field">
            <span className="task-field-label">
              {t("activeCollectDialog.poolTag")}
            </span>
            <Input
              className="task-field-input"
              placeholder={t("activeCollectDialog.poolTagPlaceholder")}
              value={config.pool_tag}
              onChange={(_, data) => updateConfig("pool_tag", data.value)}
            />
          </label>
          <label className="gmt-field">
            <span className="task-field-label">
              {t("activeCollectDialog.maxPerGroup")}
            </span>
            <Input
              className="task-field-input"
              type="number"
              value={String(config.max_users_per_group_per_run)}
              onChange={(_, data) =>
                updateConfig(
                  "max_users_per_group_per_run",
                  Number(data.value) || 200,
                )
              }
            />
          </label>
          <label className="gmt-field">
            <span className="task-field-label">
              {t("activeCollectDialog.maxTotal")}
            </span>
            <Input
              className="task-field-input"
              type="number"
              value={String(config.max_users_total)}
              onChange={(_, data) =>
                updateConfig("max_users_total", Number(data.value) || 0)
              }
            />
          </label>
        </div>
      </div>

      {/* 4. 调度 —— 何时执行 */}
      <div className="active-user-basic-section">
        <div className="active-user-basic-section-head">
          <h3>{t("activeCollectDialog.schedule")}</h3>
          <span className="active-user-basic-section-hint">
            {t("activeCollectDialog.scheduleHint")}
          </span>
        </div>
        <div className="active-user-schedule-row">
          <RadioGroup
            className="active-user-schedule-radio"
            layout="horizontal"
            value={config.schedule_mode}
            onChange={(_, data) =>
              updateConfig("schedule_mode", data.value as ScheduleMode)
            }
          >
            <Radio
              value="continuous"
              label={t("activeCollectDialog.continuous")}
            />
            <Radio value="once" label={t("activeCollectDialog.once")} />
            <Radio
              value="recurring"
              label={t("activeCollectDialog.recurring")}
            />
          </RadioGroup>
          {config.schedule_mode === "recurring" && (
            <label className="gmt-field active-user-recurring-field">
              <span className="task-field-label">
                {t("activeCollectDialog.recurringMinutes")}
              </span>
              <Input
                className="task-field-input"
                type="number"
                value={String(config.recurring_minutes)}
                onChange={(_, data) =>
                  updateConfig("recurring_minutes", Number(data.value) || 60)
                }
              />
            </label>
          )}
        </div>
      </div>
    </section>
  );
}

function InlineImportPanel({
  groupImportText,
  setGroupImportText,
  onApply,
  onClose,
}: {
  groupImportText: string;
  setGroupImportText: (value: string) => void;
  onApply: () => void;
  onClose: () => void;
}) {
  const { t } = useI18n();
  return (
    <div className="task-inline-layer" role="presentation">
      <div className="task-inline-backdrop" onClick={onClose} />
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
          <Button onClick={onClose}>{t("taskDialog.cancel")}</Button>
          <Button appearance="secondary" onClick={() => setGroupImportText("")}>
            {t("taskDialog.clear")}
          </Button>
          <Button appearance="primary" onClick={onApply}>
            {t("taskDialog.import")}
          </Button>
        </div>
      </section>
    </div>
  );
}

function AccountPicker({
  accountFilter,
  accountGroups,
  allVisibleSelected,
  draftSelectedAccountIds,
  filteredAccounts,
  page,
  pagedAccounts,
  totalPages,
  onClose,
  onConfirm,
  onFilterChange,
  onPageChange,
  onToggleAccount,
  onToggleVisible,
}: {
  accountFilter: string;
  accountGroups: AccountGroup[];
  allVisibleSelected: boolean;
  draftSelectedAccountIds: number[];
  filteredAccounts: Account[];
  page: number;
  pagedAccounts: Account[];
  totalPages: number;
  onClose: () => void;
  onConfirm: () => void;
  onFilterChange: (value: string) => void;
  onPageChange: (fn: (value: number) => number) => void;
  onToggleAccount: (id: number, checked: boolean) => void;
  onToggleVisible: (checked: boolean) => void;
}) {
  const { t } = useI18n();
  return (
    <div className="task-inline-layer" role="presentation">
      <div className="task-inline-backdrop" onClick={onClose} />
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
            onChange={(event) => onFilterChange(event.target.value)}
          >
            <option value="all">{t("taskDialog.allFolders")}</option>
            <option value="none">{t("taskDialog.ungrouped")}</option>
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
                  disabled={!filteredAccounts.length}
                  onChange={(event) => onToggleVisible(event.target.checked)}
                  type="checkbox"
                />
              </span>
              <span>{t("taskDialog.phone")}</span>
              <span>{t("taskDialog.status")}</span>
              <span>{t("taskDialog.group")}</span>
            </div>
            <div className="task-resource-picker-body">
              {pagedAccounts.length === 0 ? (
                <div className="group-message-data-table-empty">
                  {t("taskDialog.noAccountsInGroup")}
                </div>
              ) : (
                pagedAccounts.map((account) => (
                  <label className="task-resource-picker-row" key={account.id}>
                    <span>
                      <input
                        checked={draftSelectedAccountIds.includes(account.id)}
                        onChange={(event) =>
                          onToggleAccount(account.id, event.target.checked)
                        }
                        type="checkbox"
                      />
                    </span>
                    <span>
                      {account.phone || account.display_name || account.id}
                    </span>
                    <span>{formatAccountStatus(account.status, t)}</span>
                    <span>
                      {account.group_name || t("taskDialog.ungrouped")}
                    </span>
                  </label>
                ))
              )}
            </div>
          </div>
          {filteredAccounts.length > PICKER_PAGE_SIZE && (
            <div className="task-picker-pagination">
              <span>
                {t("taskDialog.pagination", {
                  total: filteredAccounts.length,
                  page,
                  totalPages,
                })}
              </span>
              <div className="task-picker-pagination-actions">
                <button
                  disabled={page <= 1}
                  onClick={() => onPageChange((v) => v - 1)}
                  type="button"
                >
                  {t("taskDialog.previousPage")}
                </button>
                <button
                  disabled={page >= totalPages}
                  onClick={() => onPageChange((v) => v + 1)}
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
            {t("taskDialog.selectedCount", {
              count: draftSelectedAccountIds.length,
            })}
          </span>
          <Button onClick={onClose}>{t("taskDialog.cancel")}</Button>
          <Button appearance="primary" onClick={onConfirm}>
            {t("taskDialog.confirmSelect")}
          </Button>
        </div>
      </section>
    </div>
  );
}

function ResourcePicker({
  tags,
  tagFilter,
  currentPage,
  items,
  selected,
  search,
  language,
  languages,
  totalItems,
  totalPages,
  onTagFilterChange,
  onLanguageChange,
  onClose,
  onConfirm,
  onPageChange,
  onSearchChange,
  onSelectedChange,
}: {
  tags: { id: number; name: string }[];
  tagFilter: string[];
  currentPage: number;
  items: ResourceItem[];
  selected: Set<number>;
  search: string;
  language: string;
  languages: string[];
  totalItems: number;
  totalPages: number;
  onTagFilterChange: (value: string[]) => void;
  onLanguageChange: (value: string) => void;
  onClose: () => void;
  onConfirm: () => void;
  onPageChange: (fn: (value: number) => number) => void;
  onSearchChange: (value: string) => void;
  onSelectedChange: (value: Set<number>) => void;
}) {
  const { t } = useI18n();
  return (
    <div className="task-inline-layer" role="presentation">
      <div className="task-inline-backdrop" onClick={onClose} />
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
            value={tagFilter}
            onChange={(event) => {
              const selected = Array.from(event.target.selectedOptions).map(opt => opt.value);
              onTagFilterChange(selected);
            }}
            style={{ minWidth: "150px" }}
          >
            {tags.map((tag) => (
              <option key={tag.id} value={String(tag.id)}>
                {tag.name}
              </option>
            ))}
          </select>
          <select
            className="task-field-select task-resource-picker-filter"
            value={language}
            onChange={(event) => onLanguageChange(event.target.value)}
          >
            <option value="">{t("activeCollectDialog.allLanguages")}</option>
            {languages.sort().map((lang) => (
              <option key={lang} value={lang}>
                {lang}
              </option>
            ))}
          </select>
          <Input
            className="task-resource-picker-search"
            placeholder={t("taskDialog.searchLinkName")}
            value={search}
            onChange={(_, data) => onSearchChange(data.value)}
          />
        </div>
        <div className="task-inline-panel-body">
          <div className="task-resource-picker-table task-resource-picker-table-groups">
            <div className="task-resource-picker-header">
              <span>
                <input
                  checked={
                    items.length > 0 &&
                    items.every((item) => selected.has(item.id))
                  }
                  onChange={(event) => {
                    const next = new Set(selected);
                    for (const item of items)
                      event.target.checked
                        ? next.add(item.id)
                        : next.delete(item.id);
                    onSelectedChange(next);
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
              {items.length === 0 ? (
                <div className="group-message-data-table-empty">
                  {t("taskDialog.noGroupResources")}
                </div>
              ) : (
                items.map((item) => (
                  <label className="task-resource-picker-row" key={item.id}>
                    <span>
                      <input
                        checked={selected.has(item.id)}
                        onChange={(event) => {
                          const next = new Set(selected);
                          event.target.checked
                            ? next.add(item.id)
                            : next.delete(item.id);
                          onSelectedChange(next);
                        }}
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
                    <span>{item.language || "-"}</span>
                    <span>{item.member_count || 0}</span>
                  </label>
                ))
              )}
            </div>
          </div>
          {totalItems > PICKER_PAGE_SIZE && (
            <div className="task-picker-pagination">
              <span>
                {t("taskDialog.pagination", { total: totalItems, page: currentPage, totalPages })}
              </span>
              <div className="task-picker-pagination-actions">
                <button
                  disabled={currentPage <= 1}
                  onClick={() => onPageChange((v) => v - 1)}
                  type="button"
                >
                  {t("taskDialog.previousPage")}
                </button>
                <button
                  disabled={currentPage >= totalPages}
                  onClick={() => onPageChange((v) => v + 1)}
                  type="button"
                >
                  {t("taskDialog.nextPage")}
                </button>
              </div>
            </div>
          )}
        </div>
        <div className="task-inline-panel-actions">
          <Button appearance="secondary" onClick={onClose}>
            {t("taskDialog.cancel")}
          </Button>
          <Button appearance="primary" onClick={onConfirm}>
            {t("taskDialog.confirmAdd")}
          </Button>
        </div>
      </section>
    </div>
  );
}

function ResultsTab({ apiBase, taskId }: { apiBase: string; taskId: number }) {
  const { t } = useI18n();
  const [contacts, setContacts] = useState<any[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const pageSize = 10;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  useEffect(() => {
    setLoading(true);
    fetch(
      `${apiBase}/api/contacts?source_task_id=${taskId}&page=${page}&page_size=${pageSize}`,
    )
      .then((r) => r.json())
      .then((data) => {
        setContacts(data.items || []);
        setTotal(data.total || 0);
        setLoading(false);
      })
      .catch(() => setLoading(false));
  }, [apiBase, taskId, page]);

  return (
    <section className="group-message-section group-message-tab-panel group-message-list-panel">
      <div className="monitor-task-hit-summary">
        {t("activeCollectDialog.collectedSummary", { count: total })}
      </div>
      <div className="customers-table">
        <div className="customers-table-header collect-results-table-row">
          <span>{t("activeCollectDialog.nickname")}</span>
          <span>{t("activeCollectDialog.username")}</span>
          <span>{t("customers.language")}</span>
          <span>{t("activeCollectDialog.messageCount")}</span>
          <span>{t("activeCollectDialog.lastActive")}</span>
          <span>{t("taskDialog.status")}</span>
        </div>
        <div className="customers-table-body">
          {loading && (
            <div className="customers-table-empty">
              {t("activeCollectDialog.loading")}
            </div>
          )}
          {!loading && contacts.length === 0 && (
            <div className="customers-table-empty">
              {t("activeCollectDialog.noResults")}
            </div>
          )}
          {!loading &&
            contacts.map((c) => (
              <div
                className="customers-table-row collect-results-table-row"
                key={c.id}
              >
                <span className="customers-cell-ellipsis">
                  {c.display_name || "-"}
                </span>
                <span className="customers-cell-ellipsis">
                  {c.username
                    ? `@${c.username}`
                    : c.telegram_user_id
                      ? `ID:${c.telegram_user_id}`
                      : "-"}
                </span>
                <span>{c.language_code || "-"}</span>
                <span>{c.message_count}</span>
                <span>
                  {c.last_seen_at?.slice(0, 16).replace("T", " ") || "-"}
                </span>
                <span>
                  {c.status === "promoted"
                    ? t("activeCollectDialog.promoted")
                    : c.status === "excluded"
                      ? t("activeCollectDialog.excluded")
                      : t("activeCollectDialog.active")}
                </span>
              </div>
            ))}
        </div>
      </div>
      {total > pageSize && (
        <div className="task-picker-pagination" style={{ marginTop: "16px" }}>
          <span>{t("taskDialog.pagination", { total, page, totalPages })}</span>
          <div className="task-picker-pagination-actions">
            <button
              disabled={page <= 1}
              onClick={() => setPage((v) => v - 1)}
              type="button"
            >
              {t("taskDialog.previousPage")}
            </button>
            <button
              disabled={page >= totalPages}
              onClick={() => setPage((v) => v + 1)}
              type="button"
            >
              {t("taskDialog.nextPage")}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
