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

type Account = { id: number; group_id: number | null; phone: string; display_name: string; group_name: string; status?: string };
type AccountGroup = { id: number; name: string };
type TaskGroup = { group_link: string; group_name: string; member_count: number; account_ids: number[]; assigned_account_id?: number | null };
type ResourceItem = { id: number; link: string; display_link: string; title: string; member_count: number; language?: string; category_id?: number | null; category_name?: string };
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

type InitialTask = Partial<Omit<ActiveUserCollectTaskPayload, "category" | "active_user_collect_config">> & {
  id?: number;
  category?: string;
  active_user_collect_config?: Partial<ActiveUserCollectConfig> | Record<string, unknown>;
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
  onRefreshTaskGroupSnapshot?: (index: number, groupLink: string, accountIds: number[]) => Promise<{ group_name: string; member_count: number } | null>;
  onSave: (payload: ActiveUserCollectTaskPayload) => Promise<{ ok: boolean; id?: number }>;
  onSaveAndStart?: (payload: ActiveUserCollectTaskPayload) => Promise<void>;
  onSetStatus?: (taskId: number, status: "running" | "stopped") => Promise<void>;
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
  return value.trim().replace(/^https?:\/\//i, "").replace(/\/+$/, "").toLowerCase();
}

function inferGroupName(link: string) {
  const cleaned = link.trim().replace(/^https?:\/\//i, "").replace(/\/+$/, "");
  const segment = cleaned.split("/").filter(Boolean).pop() || cleaned;
  return segment ? segment.replace(/^@+/, "@") : "未命名群";
}

function sortIdsByAccountOrder(accounts: Account[], ids: number[]) {
  const uniqueIds = Array.from(new Set(ids.map(Number).filter((id) => Number.isInteger(id) && id > 0)));
  const order = new Map(accounts.map((account, index) => [account.id, index]));
  return uniqueIds.sort((a, b) => (order.get(a) ?? 999999) - (order.get(b) ?? 999999));
}

function formatAccountStatus(status?: string) {
  return { online: "在线", offline: "离线", connecting: "连接中", validating: "验证中", frozen: "冻结", unauthorized: "未授权", error: "异常" }[status || ""] || status || "未知";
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
  const [activeTab, setActiveTab] = useState<DialogTab>("basic");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [config, setConfig] = useState<ActiveUserCollectConfig>(DEFAULT_CONFIG);
  const [taskGroups, setTaskGroups] = useState<TaskGroup[]>([]);
  const [accountIds, setAccountIds] = useState<number[]>([]);
  const [groupImportOpen, setGroupImportOpen] = useState(false);
  const [groupImportText, setGroupImportText] = useState("");
  const [selectedTaskGroupKeys, setSelectedTaskGroupKeys] = useState<Set<string>>(new Set());
  const taskGroupSelectAllRef = useRef<HTMLInputElement | null>(null);
  const [accountPickerOpen, setAccountPickerOpen] = useState(false);
  const [accountFilter, setAccountFilter] = useState("all");
  const [accountPickerPage, setAccountPickerPage] = useState(1);
  const [draftSelectedAccountIds, setDraftSelectedAccountIds] = useState<number[]>([]);
  const [resourcePickerOpen, setResourcePickerOpen] = useState(false);
  const [resourcePickerItems, setResourcePickerItems] = useState<ResourceItem[]>([]);
  const [resourcePickerSearch, setResourcePickerSearch] = useState("");
  const [resourcePickerCategory, setResourcePickerCategory] = useState("");
  const [resourcePickerLanguage, setResourcePickerLanguage] = useState("");
  const [resourcePickerCategories, setResourcePickerCategories] = useState<{ id: number; name: string }[]>([]);
  const [resourcePickerSelected, setResourcePickerSelected] = useState<Set<number>>(new Set());
  const [resourcePickerPage, setResourcePickerPage] = useState(1);

  useEffect(() => {
    if (open && editingTask) {
      setName(editingTask.name || "");
      setDescription(editingTask.description || "");
      setConfig({ ...DEFAULT_CONFIG, ...(editingTask.active_user_collect_config || {}) });
      setTaskGroups(editingTask.task_groups || []);
      setAccountIds(sortIdsByAccountOrder(accounts, editingTask.account_ids || []));
    } else if (open) {
      setName("");
      setDescription("");
      setConfig(DEFAULT_CONFIG);
      setTaskGroups([]);
      setAccountIds([]);
    }
    setActiveTab("basic");
    setSelectedTaskGroupKeys(new Set());
  }, [open, editingTask, accounts]);

  const selectedAccounts = useMemo(() => accountIds.map((id) => accounts.find((account) => account.id === id)).filter(Boolean) as Account[], [accounts, accountIds]);
  const filteredAccounts = accounts.filter((account) => accountFilter === "all" ? true : accountFilter === "none" ? account.group_id == null : String(account.group_id ?? "") === accountFilter);
  const accountPickerTotalPages = Math.max(1, Math.ceil(filteredAccounts.length / PICKER_PAGE_SIZE));
  const accountPickerCurrentPage = Math.min(accountPickerPage, accountPickerTotalPages);
  const pagedFilteredAccounts = filteredAccounts.slice((accountPickerCurrentPage - 1) * PICKER_PAGE_SIZE, accountPickerCurrentPage * PICKER_PAGE_SIZE);
  const allVisibleSelected = filteredAccounts.length > 0 && filteredAccounts.every((account) => draftSelectedAccountIds.includes(account.id));

  const taskGroupSelectionKeys = useMemo(() => taskGroups.map((group, index) => `${normalizeTaskGroupLink(group.group_link)}-${index}`), [taskGroups]);
  const selectedTaskGroupCount = taskGroupSelectionKeys.filter((key) => selectedTaskGroupKeys.has(key)).length;
  const allTaskGroupsSelected = taskGroupSelectionKeys.length > 0 && selectedTaskGroupCount === taskGroupSelectionKeys.length;
  const someTaskGroupsSelected = selectedTaskGroupCount > 0 && !allTaskGroupsSelected;

  useEffect(() => {
    if (taskGroupSelectAllRef.current) taskGroupSelectAllRef.current.indeterminate = someTaskGroupsSelected;
  }, [someTaskGroupsSelected]);

  const updateConfig = <K extends keyof ActiveUserCollectConfig>(key: K, value: ActiveUserCollectConfig[K]) => setConfig((prev) => ({ ...prev, [key]: value }));
  const applyTaskGroups = (nextGroups: TaskGroup[]) => {
    setTaskGroups(nextGroups);
    setAccountIds(sortIdsByAccountOrder(accounts, [...accountIds, ...nextGroups.flatMap((item) => item.account_ids || [])]));
  };
  const updateGroupAccounts = (index: number, ids: number[]) => applyTaskGroups(taskGroups.map((item, itemIndex) => itemIndex === index ? { ...item, account_ids: sortIdsByAccountOrder(accounts, ids), assigned_account_id: ids[0] || null } : item));
  const removeTaskGroup = (index: number) => { applyTaskGroups(taskGroups.filter((_, itemIndex) => itemIndex !== index)); setSelectedTaskGroupKeys(new Set()); };
  const toggleTaskGroupSelection = (key: string, checked: boolean) => setSelectedTaskGroupKeys((current) => { const next = new Set(current); checked ? next.add(key) : next.delete(key); return next; });
  const toggleAllTaskGroups = (checked: boolean) => setSelectedTaskGroupKeys(new Set(checked ? taskGroupSelectionKeys : []));
  const removeSelectedTaskGroups = () => { applyTaskGroups(taskGroups.filter((_, index) => !selectedTaskGroupKeys.has(taskGroupSelectionKeys[index]))); setSelectedTaskGroupKeys(new Set()); };

  const applyGroupImport = () => {
    const links = groupImportText.split(/[\n,，]+/).map((item) => item.trim()).filter(Boolean);
    if (!links.length) return;
    const existing = new Set(taskGroups.map((item) => normalizeTaskGroupLink(item.group_link)));
    const appended = links.filter((link) => !existing.has(normalizeTaskGroupLink(link))).map((link) => ({ group_link: link, group_name: inferGroupName(link), member_count: 0, account_ids: accountIds.length ? [accountIds[0]] : [] }));
    applyTaskGroups([...taskGroups, ...appended]);
    setGroupImportText("");
    setGroupImportOpen(false);
  };

  const openAccountPicker = () => { setDraftSelectedAccountIds(accountIds); setAccountPickerOpen(true); };
  const toggleVisibleAccounts = (checked: boolean) => {
    const visibleIds = filteredAccounts.map((account) => account.id);
    setDraftSelectedAccountIds((current) => sortIdsByAccountOrder(accounts, checked ? [...current, ...visibleIds] : current.filter((id) => !visibleIds.includes(id))));
  };
  const toggleAccount = (accountId: number, checked: boolean) => setDraftSelectedAccountIds((current) => sortIdsByAccountOrder(accounts, checked ? [...current, accountId] : current.filter((id) => id !== accountId)));
  const confirmAccountPicker = () => {
    const nextIds = sortIdsByAccountOrder(accounts, draftSelectedAccountIds);
    const nextGroups = taskGroups.map((group, index) => ({ ...group, account_ids: nextIds.length ? [nextIds[index % nextIds.length]] : [], assigned_account_id: nextIds.length ? nextIds[index % nextIds.length] : null }));
    setAccountIds(nextIds);
    setTaskGroups(nextGroups);
    setAccountPickerOpen(false);
  };

  async function openResourcePicker() {
    setResourcePickerOpen(true);
    setResourcePickerSearch("");
    setResourcePickerCategory("");
    setResourcePickerLanguage("");
    setResourcePickerSelected(new Set());
    setResourcePickerPage(1);
    try {
      const [resResponse, catResponse] = await Promise.all([fetch(`${apiBase}/api/tg-resources/for-sending?kind=group`), fetch(`${apiBase}/api/tg-resource-categories`)]);
      if (resResponse.ok) {
        const data = (await resResponse.json()) as { items: ResourceItem[] };
        const items = data.items || [];
        const existing = new Set(taskGroups.map((item) => normalizeTaskGroupLink(item.group_link)));
        setResourcePickerItems(items);
        setResourcePickerSelected(new Set(items.filter((item) => existing.has(normalizeTaskGroupLink(item.display_link || item.link))).map((item) => item.id)));
      }
      if (catResponse.ok) setResourcePickerCategories(((await catResponse.json()) as { items: { id: number; name: string }[] }).items || []);
    } catch { /* ignore */ }
  }

  const filteredResourcePickerItems = useMemo(() => {
    let list = resourcePickerItems;
    if (resourcePickerCategory) list = list.filter((item) => String(item.category_id ?? "") === resourcePickerCategory);
    if (resourcePickerLanguage) list = list.filter((item) => (item.language || "").toLowerCase() === resourcePickerLanguage.toLowerCase());
    const term = resourcePickerSearch.trim().toLowerCase();
    if (term) list = list.filter((item) => (item.display_link || item.link || "").toLowerCase().includes(term) || (item.title || "").toLowerCase().includes(term));
    return list;
  }, [resourcePickerItems, resourcePickerSearch, resourcePickerCategory, resourcePickerLanguage]);
  const resourcePickerTotalPages = Math.max(1, Math.ceil(filteredResourcePickerItems.length / PICKER_PAGE_SIZE));
  const resourcePickerCurrentPage = Math.min(resourcePickerPage, resourcePickerTotalPages);
  const pagedResourcePickerItems = filteredResourcePickerItems.slice((resourcePickerCurrentPage - 1) * PICKER_PAGE_SIZE, resourcePickerCurrentPage * PICKER_PAGE_SIZE);
  const confirmResourcePicker = () => {
    const existing = new Set(taskGroups.map((item) => normalizeTaskGroupLink(item.group_link)));
    const appended = resourcePickerItems.filter((item) => resourcePickerSelected.has(item.id) && !existing.has(normalizeTaskGroupLink(item.display_link || item.link))).map((item) => ({ group_link: item.display_link || item.link, group_name: item.title || inferGroupName(item.display_link || item.link), member_count: item.member_count || 0, account_ids: accountIds.length ? [accountIds[0]] : [] }));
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

  const validateAndSubmit = async (runner: (payload: ActiveUserCollectTaskPayload) => Promise<unknown>, strictValidation: boolean = true) => {
    if (!name.trim()) return alert("请输入任务名称");
    if (strictValidation) {
      if (!taskGroups.length) return alert("请至少添加一个目标群");
      if (!accountIds.length) return alert("请至少选择一个账号");
      if (taskGroups.some((group) => !group.account_ids.length)) return alert("目标任务群未完成账号分配");
    }
    await runner(buildPayload());
  };

  return (
    <>
      <Dialog open={open} onOpenChange={(_, data) => !data.open && onClose()}>
        <DialogSurface className="monitor-task-dialog-surface active-user-collect-dialog-surface">
          <DialogBody className="group-message-dialog-body">
            <DialogTitle>{editingTask?.id ? "编辑联系人采集任务" : "新建联系人采集任务"}</DialogTitle>
            <DialogContent className="group-message-dialog-content gmt-dialog-content-fixed">
              <TabList className="group-message-tab-list" selectedValue={activeTab} onTabSelect={(_, data) => setActiveTab(data.value as DialogTab)}>
                <Tab value="basic">基础</Tab>
                <Tab value="groups">目标任务群（{taskGroups.length}）</Tab>
                <Tab value="accounts">任务账号（{accountIds.length}）</Tab>
                {editingTask?.id && <Tab value="results">采集结果</Tab>}
              </TabList>
              <div className="group-message-tab-scroll active-user-collect-tab-scroll">
                {activeTab === "basic" && <BasicTab config={config} description={description} name={name} setDescription={setDescription} setName={setName} updateConfig={updateConfig} />}
                {activeTab === "groups" && (
                  <section className="group-message-section group-message-tab-panel group-message-list-panel">
                    <div className="monitor-task-group-toolbar">
                      <Button onClick={() => setGroupImportOpen(true)}>外部导入</Button>
                      <Button appearance="secondary" onClick={() => void openResourcePicker()}>从库里选择</Button>
                      <Button appearance="secondary" disabled={!selectedTaskGroupCount} onClick={removeSelectedTaskGroups}>批量删除{selectedTaskGroupCount ? `（${selectedTaskGroupCount}）` : ""}</Button>
                    </div>
                    <div className="group-message-data-table monitor-task-group-table">
                      <div className="group-message-data-table-header">
                        <span className="group-message-selection-cell"><input ref={taskGroupSelectAllRef} aria-label="全选目标任务群" checked={allTaskGroupsSelected} disabled={!taskGroups.length} onChange={(event) => toggleAllTaskGroups(event.target.checked)} type="checkbox" /></span>
                        <span>群链接</span><span>群名称</span><span>成员数</span><span>绑定账号</span><span>操作</span>
                      </div>
                      <div className="group-message-data-table-body">
                        {taskGroups.length === 0 ? <div className="group-message-data-table-empty">暂无目标任务群。</div> : taskGroups.map((group, index) => {
                          const groupKey = taskGroupSelectionKeys[index];
                          return <div className="group-message-data-table-row" key={groupKey}>
                            <span className="group-message-selection-cell"><input aria-label={`选择目标任务群 ${group.group_name || group.group_link}`} checked={selectedTaskGroupKeys.has(groupKey)} onChange={(event) => toggleTaskGroupSelection(groupKey, event.target.checked)} type="checkbox" /></span>
                            <span className="group-message-table-cell-ellipsis" title={group.group_link}>{group.group_link}</span>
                            <span className="group-message-table-cell-ellipsis" title={group.group_name}>{group.group_name}</span>
                            <span className="monitor-task-stat-cell">{group.member_count || 0}</span>
                            <span><select className="task-field-select gmt-assign-select" value={String(group.account_ids[0] || "")} onChange={(event) => updateGroupAccounts(index, event.target.value ? [Number(event.target.value)] : [])}><option value="">未分配</option>{accountIds.map((accountId) => { const account = accounts.find((item) => item.id === accountId); return <option key={accountId} value={String(accountId)}>{account?.phone || account?.display_name || accountId}</option>; })}</select></span>
                            <div className="group-message-row-actions">
                              <button className="group-message-table-icon refresh" onClick={() => void onRefreshTaskGroupSnapshot?.(index, group.group_link, group.account_ids).then((snapshot) => { if (snapshot) setTaskGroups((current) => current.map((item, itemIndex) => itemIndex === index ? { ...item, group_name: snapshot.group_name || item.group_name, member_count: Number(snapshot.member_count || 0) } : item)); })} title="刷新" type="button">↻</button>
                              <button className="group-message-table-icon delete" onClick={() => removeTaskGroup(index)} title="删除" type="button">×</button>
                            </div>
                          </div>;
                        })}
                      </div>
                    </div>
                  </section>
                )}
                {activeTab === "accounts" && (
                  <section className="group-message-section group-message-tab-panel group-message-list-panel">
                    <div className="group-message-list-actions"><Button appearance="secondary" onClick={openAccountPicker}>选择账号</Button></div>
                    <div className="group-message-data-table monitor-task-account-table">
                      <div className="group-message-data-table-header"><span>手机号</span><span>分组</span><span>状态</span><span>负责群数</span><span>操作</span></div>
                      <div className="group-message-data-table-body">
                        {selectedAccounts.length === 0 ? <div className="group-message-data-table-empty">暂无任务账号，点击"选择账号"添加。</div> : selectedAccounts.map((account) => <div className="group-message-data-table-row" key={account.id}>
                          <span className="group-message-table-cell-ellipsis">{account.phone || account.display_name || account.id}</span>
                          <span>{account.group_name || "未分组"}</span>
                          <span><span className={`status-chip account-status-${account.status || "offline"}`}>{formatAccountStatus(account.status)}</span></span>
                          <span>{taskGroups.filter((group) => group.account_ids.includes(account.id)).length}</span>
                          <div className="group-message-row-actions"><button className="group-message-table-icon delete" onClick={() => { const nextIds = accountIds.filter((id) => id !== account.id); setAccountIds(nextIds); setTaskGroups(taskGroups.map((group) => ({ ...group, account_ids: group.account_ids.filter((id) => id !== account.id) }))); }} title="移除" type="button">×</button></div>
                        </div>)}
                      </div>
                    </div>
                  </section>
                )}
                {activeTab === "results" && editingTask?.id && <ResultsTab apiBase={apiBase} taskId={editingTask.id} />}
              </div>
            </DialogContent>
            <DialogActions>
              <Button appearance="secondary" onClick={onClose}>取消</Button>
              <Button appearance="secondary" onClick={() => void validateAndSubmit(onSave, false)} disabled={saving}>{saving && !starting ? "保存中..." : "保存草稿"}</Button>
              {onSaveAndStart && <Button appearance="primary" onClick={() => void validateAndSubmit(onSaveAndStart, true)} disabled={saving}>{starting ? "正在启动..." : "保存并启动"}</Button>}
            </DialogActions>
          </DialogBody>
          {groupImportOpen && <InlineImportPanel groupImportText={groupImportText} setGroupImportText={setGroupImportText} onApply={applyGroupImport} onClose={() => setGroupImportOpen(false)} />}
          {accountPickerOpen && <AccountPicker accountFilter={accountFilter} accountGroups={accountGroups} allVisibleSelected={allVisibleSelected} draftSelectedAccountIds={draftSelectedAccountIds} filteredAccounts={filteredAccounts} page={accountPickerCurrentPage} pagedAccounts={pagedFilteredAccounts} totalPages={accountPickerTotalPages} onClose={() => setAccountPickerOpen(false)} onConfirm={confirmAccountPicker} onFilterChange={(value) => { setAccountFilter(value); setAccountPickerPage(1); }} onPageChange={setAccountPickerPage} onToggleAccount={toggleAccount} onToggleVisible={toggleVisibleAccounts} />}
          {resourcePickerOpen && <ResourcePicker categories={resourcePickerCategories} category={resourcePickerCategory} currentPage={resourcePickerCurrentPage} items={pagedResourcePickerItems} selected={resourcePickerSelected} search={resourcePickerSearch} language={resourcePickerLanguage} languages={Array.from(new Set(resourcePickerItems.map((item) => item.language).filter((lang): lang is string => Boolean(lang))))} totalItems={filteredResourcePickerItems.length} totalPages={resourcePickerTotalPages} onCategoryChange={(value) => { setResourcePickerCategory(value); setResourcePickerPage(1); }} onLanguageChange={(value) => { setResourcePickerLanguage(value); setResourcePickerPage(1); }} onClose={() => setResourcePickerOpen(false)} onConfirm={confirmResourcePicker} onPageChange={setResourcePickerPage} onSearchChange={(value) => { setResourcePickerSearch(value); setResourcePickerPage(1); }} onSelectedChange={setResourcePickerSelected} />}
        </DialogSurface>
      </Dialog>
    </>
  );
}

function BasicTab({ config, description, name, setDescription, setName, updateConfig }: { config: ActiveUserCollectConfig; description: string; name: string; setDescription: (value: string) => void; setName: (value: string) => void; updateConfig: <K extends keyof ActiveUserCollectConfig>(key: K, value: ActiveUserCollectConfig[K]) => void }) {
  return (
    <section className="active-user-basic-panel">
      {/* 1. 基础信息 —— 任务身份 */}
      <div className="active-user-basic-section">
        <div className="active-user-basic-section-head">
          <h3>基础信息</h3>
          <span className="active-user-basic-section-hint">给任务起个名字，方便后续识别</span>
        </div>
        <div className="active-user-basic-grid active-user-basic-grid-2">
          <label className="gmt-field">
            <span className="task-field-label">任务名称</span>
            <Input className="task-field-input" placeholder="例如 加密群-活跃用户采集" value={name} onChange={(_, data) => setName(data.value)} />
          </label>
          <label className="gmt-field">
            <span className="task-field-label">描述</span>
            <Input className="task-field-input" placeholder="选填，便于团队协作" value={description} onChange={(_, data) => setDescription(data.value)} />
          </label>
        </div>
      </div>

      {/* 2. 采什么用户 —— 活跃判定 + 用户筛选（左右关联） */}
      <div className="active-user-basic-grid active-user-basic-grid-layout">
        <div className="active-user-basic-section">
          <div className="active-user-basic-section-head">
            <h3>活跃判定</h3>
            <span className="active-user-basic-section-hint">{config.collection_mode === "activity" ? "在最近时间窗内发言达到阈值才入选" : "采集最近上线过的用户"}</span>
          </div>
          <div className="active-user-schedule-row" style={{ marginBottom: "12px", display: "flex", gap: "16px", flexWrap: "nowrap" }}>
            <RadioGroup className="active-user-schedule-radio" layout="horizontal" value={config.collection_mode} onChange={(_, data) => updateConfig("collection_mode", data.value as "activity" | "last_seen")}>
              <Radio value="activity" label="按活跃度" />
              <Radio value="last_seen" label="按最近上线时间" />
            </RadioGroup>
          </div>
          {config.collection_mode === "activity" ? (
            <div className="active-user-basic-grid active-user-basic-grid-3 active-user-metric-grid">
              <label className="gmt-field">
                <span className="task-field-label">观测窗口（小时）</span>
                <Input className="task-field-input" type="number" value={String(config.lookback_hours)} onChange={(_, data) => updateConfig("lookback_hours", Number(data.value) || 24)} />
              </label>
              <label className="gmt-field">
                <span className="task-field-label">最少发言数</span>
                <Input className="task-field-input" type="number" value={String(config.min_messages)} onChange={(_, data) => updateConfig("min_messages", Number(data.value) || 1)} />
              </label>
              <label className="gmt-field">
                <span className="task-field-label">采样消息数</span>
                <Input className="task-field-input" type="number" value={String(config.sampled_messages_per_user)} onChange={(_, data) => updateConfig("sampled_messages_per_user", Number(data.value) || 1)} />
              </label>
            </div>
          ) : (
            <div className="active-user-basic-grid active-user-basic-grid-3 active-user-metric-grid">
              <label className="gmt-field">
                <span className="task-field-label">最近上线时间</span>
                <select className="task-field-select" value={String(config.last_seen_within_hours)} onChange={(event) => updateConfig("last_seen_within_hours", Number(event.target.value))}>
                  <option value="24">一天内（24小时）</option>
                  <option value="72">三天内（72小时）</option>
                  <option value="168">一周内（168小时）</option>
                  <option value="720">一个月内（720小时）</option>
                  <option value="2160">三个月内（2160小时）</option>
                </select>
              </label>
            </div>
          )}
        </div>

        <div className="active-user-basic-section">
          <div className="active-user-basic-section-head">
            <h3>用户筛选</h3>
            <span className="active-user-basic-section-hint">叠加身份与语言条件</span>
          </div>
          <div className="active-user-option-grid">
            <Checkbox checked={!!config.exclude_bots} label="排除机器人" onChange={(_, data) => updateConfig("exclude_bots", data.checked ? 1 : 0)} />
            <Checkbox checked={!!config.require_username} label="仅采集有 @username 的用户" onChange={(_, data) => updateConfig("require_username", data.checked ? 1 : 0)} />
            <Checkbox checked={!!config.only_premium} disabled={!!config.exclude_premium} label="仅 Premium" onChange={(_, data) => updateConfig("only_premium", data.checked ? 1 : 0)} />
            <Checkbox checked={!!config.exclude_premium} disabled={!!config.only_premium} label="排除 Premium" onChange={(_, data) => updateConfig("exclude_premium", data.checked ? 1 : 0)} />
          </div>
          <label className="gmt-field">
            <span className="task-field-label">语言白名单</span>
            <Input className="task-field-input" placeholder="zh,en,ru（留空=不限）" value={config.language_whitelist} onChange={(_, data) => updateConfig("language_whitelist", data.value)} />
          </label>
        </div>
      </div>

      {/* 3. 配额与去重 —— 整行展开 */}
      <div className="active-user-basic-section">
        <div className="active-user-basic-section-head">
          <h3>去重与配额</h3>
          <span className="active-user-basic-section-hint">控制采集规模，避免重复入库</span>
        </div>
        <div className="active-user-checkbox-row">
          <Checkbox checked={!!config.exclude_existing_customers} label="排除已在客户库的用户" onChange={(_, data) => updateConfig("exclude_existing_customers", data.checked ? 1 : 0)} />
          <Checkbox checked={!!config.dedupe_pool} label="池内去重（同一池中已存在的用户跳过）" onChange={(_, data) => updateConfig("dedupe_pool", data.checked ? 1 : 0)} />
        </div>
        <div className="active-user-basic-grid active-user-basic-grid-3">
          <label className="gmt-field">
            <span className="task-field-label">入池标签</span>
            <Input className="task-field-input" placeholder="例如 crypto-active,高价值,telegram （多个标签用逗号分隔）" value={config.pool_tag} onChange={(_, data) => updateConfig("pool_tag", data.value)} />
          </label>
          <label className="gmt-field">
            <span className="task-field-label">单群单轮上限</span>
            <Input className="task-field-input" type="number" value={String(config.max_users_per_group_per_run)} onChange={(_, data) => updateConfig("max_users_per_group_per_run", Number(data.value) || 200)} />
          </label>
          <label className="gmt-field">
            <span className="task-field-label">全任务上限（0=不限）</span>
            <Input className="task-field-input" type="number" value={String(config.max_users_total)} onChange={(_, data) => updateConfig("max_users_total", Number(data.value) || 0)} />
          </label>
        </div>
      </div>

      {/* 4. 调度 —— 何时执行 */}
      <div className="active-user-basic-section">
        <div className="active-user-basic-section-head">
          <h3>调度</h3>
          <span className="active-user-basic-section-hint">决定任务的执行节奏</span>
        </div>
        <div className="active-user-schedule-row">
          <RadioGroup className="active-user-schedule-radio" layout="horizontal" value={config.schedule_mode} onChange={(_, data) => updateConfig("schedule_mode", data.value as ScheduleMode)}>
            <Radio value="continuous" label="持续监听" />
            <Radio value="once" label="扫描一次" />
            <Radio value="recurring" label="周期扫描" />
          </RadioGroup>
          {config.schedule_mode === "recurring" && (
            <label className="gmt-field active-user-recurring-field">
              <span className="task-field-label">扫描间隔（分钟）</span>
              <Input className="task-field-input" type="number" value={String(config.recurring_minutes)} onChange={(_, data) => updateConfig("recurring_minutes", Number(data.value) || 60)} />
            </label>
          )}
        </div>
      </div>
    </section>
  );
}

function InlineImportPanel({ groupImportText, setGroupImportText, onApply, onClose }: { groupImportText: string; setGroupImportText: (value: string) => void; onApply: () => void; onClose: () => void }) {
  return <div className="task-inline-layer" role="presentation"><div className="task-inline-backdrop" onClick={onClose} /><section aria-label="批量导入群链接" className="task-inline-panel task-inline-panel-wide" role="dialog"><div className="task-inline-panel-head"><h3>批量导入群链接</h3></div><div className="task-inline-panel-body"><textarea className="group-message-textarea group-message-import-textarea" placeholder="每行一条群链接" value={groupImportText} onChange={(event) => setGroupImportText(event.target.value)} /></div><div className="task-inline-panel-actions"><Button onClick={onClose}>取消</Button><Button appearance="secondary" onClick={() => setGroupImportText("")}>清空</Button><Button appearance="primary" onClick={onApply}>导入</Button></div></section></div>;
}

function AccountPicker({ accountFilter, accountGroups, allVisibleSelected, draftSelectedAccountIds, filteredAccounts, page, pagedAccounts, totalPages, onClose, onConfirm, onFilterChange, onPageChange, onToggleAccount, onToggleVisible }: { accountFilter: string; accountGroups: AccountGroup[]; allVisibleSelected: boolean; draftSelectedAccountIds: number[]; filteredAccounts: Account[]; page: number; pagedAccounts: Account[]; totalPages: number; onClose: () => void; onConfirm: () => void; onFilterChange: (value: string) => void; onPageChange: (fn: (value: number) => number) => void; onToggleAccount: (id: number, checked: boolean) => void; onToggleVisible: (checked: boolean) => void }) {
  return <div className="task-inline-layer" role="presentation"><div className="task-inline-backdrop" onClick={onClose} /><section aria-label="选择账号" className="task-inline-panel task-inline-panel-wide" role="dialog"><div className="task-inline-panel-head"><h3>选择账号</h3><select className="task-field-select task-resource-picker-filter" value={accountFilter} onChange={(event) => onFilterChange(event.target.value)}><option value="all">全部目录</option><option value="none">未分组</option>{accountGroups.map((group) => <option key={group.id} value={String(group.id)}>{group.name}</option>)}</select></div><div className="task-inline-panel-body"><div className="task-resource-picker-table"><div className="task-resource-picker-header"><span><input checked={allVisibleSelected} disabled={!filteredAccounts.length} onChange={(event) => onToggleVisible(event.target.checked)} type="checkbox" /></span><span>手机号</span><span>状态</span><span>所在组</span></div><div className="task-resource-picker-body">{pagedAccounts.length === 0 ? <div className="group-message-data-table-empty">该分组下没有账号。</div> : pagedAccounts.map((account) => <label className="task-resource-picker-row" key={account.id}><span><input checked={draftSelectedAccountIds.includes(account.id)} onChange={(event) => onToggleAccount(account.id, event.target.checked)} type="checkbox" /></span><span>{account.phone || account.display_name || account.id}</span><span>{formatAccountStatus(account.status)}</span><span>{account.group_name || "未分组"}</span></label>)}</div></div>{filteredAccounts.length > PICKER_PAGE_SIZE && <div className="task-picker-pagination"><span>{filteredAccounts.length} 条 · 第 {page}/{totalPages} 页</span><div className="task-picker-pagination-actions"><button disabled={page <= 1} onClick={() => onPageChange((v) => v - 1)} type="button">上一页</button><button disabled={page >= totalPages} onClick={() => onPageChange((v) => v + 1)} type="button">下一页</button></div></div>}</div><div className="task-inline-panel-actions"><span className="task-resource-picker-count">已选 {draftSelectedAccountIds.length} 个</span><Button onClick={onClose}>取消</Button><Button appearance="primary" onClick={onConfirm}>确认选择</Button></div></section></div>;
}

function ResourcePicker({ categories, category, currentPage, items, selected, search, language, languages, totalItems, totalPages, onCategoryChange, onLanguageChange, onClose, onConfirm, onPageChange, onSearchChange, onSelectedChange }: { categories: { id: number; name: string }[]; category: string; currentPage: number; items: ResourceItem[]; selected: Set<number>; search: string; language: string; languages: string[]; totalItems: number; totalPages: number; onCategoryChange: (value: string) => void; onLanguageChange: (value: string) => void; onClose: () => void; onConfirm: () => void; onPageChange: (fn: (value: number) => number) => void; onSearchChange: (value: string) => void; onSelectedChange: (value: Set<number>) => void }) {
  return <div className="task-inline-layer" role="presentation"><div className="task-inline-backdrop" onClick={onClose} /><section aria-label="从库里选择群" className="task-inline-panel task-inline-panel-wide" role="dialog"><div className="task-inline-panel-head"><h3>从库里选择群</h3><select className="task-field-select task-resource-picker-filter" value={category} onChange={(event) => onCategoryChange(event.target.value)}><option value="">全部分类</option>{categories.map((cat) => <option key={cat.id} value={String(cat.id)}>{cat.name}</option>)}</select><select className="task-field-select task-resource-picker-filter" value={language} onChange={(event) => onLanguageChange(event.target.value)}><option value="">全部语言</option>{languages.sort().map((lang) => <option key={lang} value={lang}>{lang}</option>)}</select><Input className="task-resource-picker-search" placeholder="搜索链接/名称" value={search} onChange={(_, data) => onSearchChange(data.value)} /></div><div className="task-inline-panel-body"><div className="task-resource-picker-table task-resource-picker-table-groups"><div className="task-resource-picker-header"><span><input checked={items.length > 0 && items.every((item) => selected.has(item.id))} onChange={(event) => { const next = new Set(selected); for (const item of items) event.target.checked ? next.add(item.id) : next.delete(item.id); onSelectedChange(next); }} type="checkbox" /></span><span>链接</span><span>名称</span><span>语言</span><span>成员数</span></div><div className="task-resource-picker-body">{items.length === 0 ? <div className="group-message-data-table-empty">没有找到群资源</div> : items.map((item) => <label className="task-resource-picker-row" key={item.id}><span><input checked={selected.has(item.id)} onChange={(event) => { const next = new Set(selected); event.target.checked ? next.add(item.id) : next.delete(item.id); onSelectedChange(next); }} type="checkbox" /></span><span className="group-message-table-cell-ellipsis" title={item.display_link || item.link}>{item.display_link || item.link}</span><span className="group-message-table-cell-ellipsis" title={item.title}>{item.title || "-"}</span><span>{item.language || "-"}</span><span>{item.member_count || 0}</span></label>)}</div></div>{totalItems > PICKER_PAGE_SIZE && <div className="task-picker-pagination"><span>{totalItems} 条 · 第 {currentPage}/{totalPages} 页</span><div className="task-picker-pagination-actions"><button disabled={currentPage <= 1} onClick={() => onPageChange((v) => v - 1)} type="button">上一页</button><button disabled={currentPage >= totalPages} onClick={() => onPageChange((v) => v + 1)} type="button">下一页</button></div></div>}</div><div className="task-inline-panel-actions"><Button appearance="secondary" onClick={onClose}>取消</Button><Button appearance="primary" onClick={onConfirm}>确认添加</Button></div></section></div>;
}

function ResultsTab({ apiBase, taskId }: { apiBase: string; taskId: number }) {
  const [contacts, setContacts] = useState<any[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const pageSize = 10;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  useEffect(() => {
    setLoading(true);
    fetch(`${apiBase}/api/contacts?source_task_id=${taskId}&page=${page}&page_size=${pageSize}`)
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
      <div className="monitor-task-hit-summary">本任务已采集 {total} 个联系人</div>
      <div className="customers-table">
        <div className="customers-table-header collect-results-table-row">
          <span>昵称</span>
          <span>用户名</span>
          <span>消息数</span>
          <span>末次活跃</span>
          <span>状态</span>
        </div>
        <div className="customers-table-body">
          {loading && <div className="customers-table-empty">加载中...</div>}
          {!loading && contacts.length === 0 && <div className="customers-table-empty">暂无采集结果。</div>}
          {!loading && contacts.map((c) => (
            <div className="customers-table-row collect-results-table-row" key={c.id}>
              <span className="customers-cell-ellipsis">{c.display_name || "-"}</span>
              <span className="customers-cell-ellipsis">{c.username ? `@${c.username}` : c.telegram_user_id ? `ID:${c.telegram_user_id}` : "-"}</span>
              <span>{c.message_count}</span>
              <span>{c.last_seen_at?.slice(0, 16).replace("T", " ") || "-"}</span>
              <span>{c.status === "promoted" ? "已提升" : c.status === "excluded" ? "已排除" : "活跃"}</span>
            </div>
          ))}
        </div>
      </div>
      {total > pageSize && (
        <div className="task-picker-pagination" style={{ marginTop: "16px" }}>
          <span>{total} 条 · 第 {page}/{totalPages} 页</span>
          <div className="task-picker-pagination-actions">
            <button disabled={page <= 1} onClick={() => setPage((v) => v - 1)} type="button">上一页</button>
            <button disabled={page >= totalPages} onClick={() => setPage((v) => v + 1)} type="button">下一页</button>
          </div>
        </div>
      )}
    </section>
  );
}
