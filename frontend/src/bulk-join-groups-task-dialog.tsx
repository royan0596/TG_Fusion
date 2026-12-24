import { useEffect, useMemo, useState } from "react";
import {
  Button,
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
  Textarea,
} from "@fluentui/react-components";
import "./bulk-join-groups-task-dialog.css";

type Account = { id: number; group_id: number | null; phone: string; display_name: string; group_name: string; status?: string };
type AccountGroup = { id: number; name: string };
type TgResource = { id: number; link: string; display_link?: string; title?: string; kind?: string; member_count?: number; tag_ids?: number[]; tag_names?: string[]; availability?: string };
type TgResourceTag = { id: number; name: string };
type TargetRow = { id?: number; tg_resource_id?: number; group_link: string; display_link?: string; group_name?: string; status?: string; success_count?: number; restricted_account_count?: number; target_count?: number; error_message?: string };
type DrawerKind = "groups" | "import" | null;

const RESOURCE_PAGE_SIZE = 20;
const SELECTED_TARGET_PAGE_SIZE = 20;

const TARGET_PROGRESS_STATUS_LABELS: Record<string, string> = {
  success: "已完成",
  running: "运行中",
  pending: "待处理",
  partial: "部分完成",
  failed: "失败",
};

export type BulkJoinGroupsTaskPayload = {
  id?: number;
  name: string;
  category: "bulk_join_groups";
  behavior_mode: "bulk_join_groups";
  description: string;
  target_accounts_per_group: number;
  targets: TargetRow[];
  group_links: string[];
  account_group_ids: number[];
  account_ids: number[];
  join_interval_seconds: number;
  max_concurrent_accounts: number;
  enable_account_rotation: boolean;
  account_cooldown_hours: number;
  rotation_check_interval_seconds: number;
  status: string;
};

type Props = {
  open: boolean;
  apiBase: string;
  accounts: Account[];
  accountGroups: AccountGroup[];
  editingTask?: Partial<BulkJoinGroupsTaskPayload> | null;
  saving?: boolean;
  starting?: boolean;
  statusChanging?: boolean;
  resetRuntimeChanging?: boolean;
  onClose: () => void;
  onSave: (payload: BulkJoinGroupsTaskPayload, nextStatus: "draft" | "running") => Promise<{ ok: boolean; id?: number }>;
  onSetStatus?: (taskId: number, status: "running" | "stopped") => Promise<void>;
  onResetRuntime?: (taskId: number) => Promise<{ ok: boolean; message?: string }>;
};

const DEFAULT_PAYLOAD: Omit<BulkJoinGroupsTaskPayload, "id"> = {
  name: "",
  category: "bulk_join_groups",
  behavior_mode: "bulk_join_groups",
  description: "",
  target_accounts_per_group: 3,
  targets: [],
  group_links: [],
  account_group_ids: [],
  account_ids: [],
  join_interval_seconds: 60,
  max_concurrent_accounts: 1,
  enable_account_rotation: true,
  account_cooldown_hours: 6,
  rotation_check_interval_seconds: 1800,
  status: "draft",
};

function parseLinks(text: string): string[] {
  return Array.from(new Set(text.split(/[\n,，\s]+/).map((item) => item.trim()).filter(Boolean)));
}

function positiveInt(value: unknown, fallback: number): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? Math.floor(parsed) : fallback;
}

function normalizeIdList(value: unknown): number[] {
  let rawItems: unknown[] = [];
  if (Array.isArray(value)) {
    rawItems = value;
  } else if (typeof value === "string") {
    try {
      const parsed = JSON.parse(value);
      rawItems = Array.isArray(parsed) ? parsed : parseLinks(value);
    } catch {
      rawItems = parseLinks(value);
    }
  }
  const ids = rawItems
    .map((item) => Number(item))
    .filter((item) => Number.isFinite(item) && item > 0)
    .map((item) => Math.floor(item));
  return Array.from(new Set(ids));
}

function normalizeTargetForSave(target: TargetRow): TargetRow {
  const next: TargetRow = { ...target };
  delete next.restricted_account_count;
  if (target.tg_resource_id !== undefined && target.tg_resource_id !== null) {
    const resourceId = positiveInt(target.tg_resource_id, 0);
    if (resourceId > 0) next.tg_resource_id = resourceId;
    else delete next.tg_resource_id;
  }
  if (target.target_count !== undefined && target.target_count !== null) {
    next.target_count = positiveInt(target.target_count, 1);
  }
  return next;
}

export function BulkJoinGroupsTaskDialog({ open, apiBase, accounts, accountGroups, editingTask, saving, starting, statusChanging, resetRuntimeChanging, onClose, onSave, onSetStatus, onResetRuntime }: Props) {
  const [drawerOpen, setDrawerOpen] = useState<DrawerKind>(null);
  const [draft, setDraft] = useState<BulkJoinGroupsTaskPayload>({ ...DEFAULT_PAYLOAD });
  const [importText, setImportText] = useState("");
  const [resources, setResources] = useState<TgResource[]>([]);
  const [resourceTags, setResourceTags] = useState<TgResourceTag[]>([]);
  const [resourceSearch, setResourceSearch] = useState("");
  const [resourceTagFilter, setResourceTagFilter] = useState<string[]>([]);
  const [coverageFilter, setCoverageFilter] = useState("all");
  const [resourcePage, setResourcePage] = useState(1);
  const [selectedTargetPage, setSelectedTargetPage] = useState(1);
  const [resourceTotal, setResourceTotal] = useState(0);
  const [resourceTagsLoading, setResourceTagsLoading] = useState(false);
  const [resourceTagsError, setResourceTagsError] = useState(false);
  const [resourcesLoading, setResourcesLoading] = useState(false);
  const [progressTargets, setProgressTargets] = useState<TargetRow[]>([]);

  useEffect(() => {
    if (!open) return;
    const savedManualAccountIds = (editingTask as Record<string, unknown> | null | undefined)?.manual_account_ids;
    const accountIds = savedManualAccountIds !== undefined ? normalizeIdList(savedManualAccountIds) : normalizeIdList(editingTask?.account_ids);
    setDrawerOpen(null);
    setDraft({
      ...DEFAULT_PAYLOAD,
      ...editingTask,
      category: "bulk_join_groups",
      behavior_mode: "bulk_join_groups",
      targets: editingTask?.targets || [],
      group_links: editingTask?.group_links || [],
      account_group_ids: normalizeIdList(editingTask?.account_group_ids),
      account_ids: accountIds,
    });
    setImportText("");
    setResourceSearch("");
    setResourceTags([]);
    setResourceTagFilter([]);
    setCoverageFilter("all");
    setResourcePage(1);
    setResourceTagsLoading(false);
    setResourceTagsError(false);
    setSelectedTargetPage(1);
    setProgressTargets(editingTask?.targets?.filter(target => target.restricted_account_count !== undefined) ?? []);
  }, [open, editingTask]);

  useEffect(() => {
    if (!open || drawerOpen !== "groups") return;
    let cancelled = false;
    setResourceTagsLoading(true);
    setResourceTagsError(false);
    void fetch(`${apiBase}/api/tg-resource-categories`).then((res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return res.json();
    }).then((data) => {
      if (!cancelled) {
        setResourceTags(data.items || []);
        setResourceTagsError(false);
      }
    }).catch(() => {
      if (!cancelled) {
        setResourceTags([]);
        setResourceTagsError(true);
      }
    }).finally(() => {
      if (!cancelled) setResourceTagsLoading(false);
    });
    return () => {
      cancelled = true;
      setResourceTagsLoading(false);
    };
  }, [open, drawerOpen, apiBase]);

  useEffect(() => {
    const totalPages = Math.max(1, Math.ceil(draft.targets.length / SELECTED_TARGET_PAGE_SIZE));
    setSelectedTargetPage((page) => Math.min(page, totalPages));
  }, [draft.targets.length]);

  const selectedAccountIds = useMemo(() => {
    const ids = new Set(draft.account_ids);
    for (const groupId of draft.account_group_ids) {
      for (const account of accounts) if (account.group_id === groupId) ids.add(account.id);
    }
    return ids;
  }, [accounts, draft.account_group_ids, draft.account_ids]);
  const selectedAccountIdParam = useMemo(
    () => Array.from(selectedAccountIds).sort((left, right) => left - right).join(","),
    [selectedAccountIds],
  );
  const perGroupTarget = positiveInt(draft.target_accounts_per_group, 1);
  const coverageTarget = !selectedAccountIdParam || coverageFilter === "all" ? 0
    : coverageFilter === "below" ? perGroupTarget : 1;

  useEffect(() => {
    if (!open || drawerOpen !== "groups") return;
    setResourcePage(1);
  }, [open, drawerOpen, resourceSearch, resourceTagFilter, coverageTarget, selectedAccountIdParam]);

  useEffect(() => {
    if (!open || drawerOpen !== "groups") return;
    const params = new URLSearchParams();
    params.set("kind", "group");
    if (resourceSearch.trim()) params.set("search", resourceSearch.trim());
    if (resourceTagFilter.length > 0) params.set("tag_ids", resourceTagFilter.join(","));
    if (coverageTarget > 0) params.set("exclude_joined_by_account_ids", selectedAccountIdParam);
    if (coverageTarget > 1) params.set("joined_coverage_target", String(coverageTarget));
    params.set("limit", String(RESOURCE_PAGE_SIZE));
    params.set("offset", String(Math.max(0, resourcePage - 1) * RESOURCE_PAGE_SIZE));
    let cancelled = false;
    setResourcesLoading(true);
    void fetch(`${apiBase}/api/tg-resources?${params}`).then((res) => res.json()).then((data) => {
      if (!cancelled) {
        setResources(data.items || []);
        setResourceTotal(Number(data.total) || 0);
      }
    }).catch(() => {
      if (!cancelled) {
        setResources([]);
        setResourceTotal(0);
      }
    }).finally(() => {
      if (!cancelled) setResourcesLoading(false);
    });
    return () => { cancelled = true; };
  }, [open, drawerOpen, resourceSearch, resourceTagFilter, resourcePage, coverageTarget, selectedAccountIdParam, apiBase]);

  const loadProgress = async () => {
    if (!editingTask?.id) return;
    try {
      const data = await fetch(`${apiBase}/api/tasks/bulk-join-groups/${editingTask.id}/progress`).then((res) => res.json());
      setProgressTargets(data.targets || []);
    } catch {
      setProgressTargets([]);
    }
  };

  useEffect(() => {
    if (!open || !editingTask?.id) return;
    void loadProgress();
    const timer = window.setInterval(() => void loadProgress(), 5000);
    return () => window.clearInterval(timer);
  }, [open, editingTask?.id, apiBase]);

  const selectedGroupOptions = useMemo(() => draft.account_group_ids.map(String), [draft.account_group_ids]);
  const selectedGroupSummary = useMemo(() => {
    if (!draft.account_group_ids.length) return "请选择账号分组";
    const selectedNames = accountGroups.filter((group) => draft.account_group_ids.includes(group.id)).map((group) => group.name);
    return selectedNames.length <= 2 ? selectedNames.join("、") : `已选择 ${selectedNames.length} 个账号分组`;
  }, [accountGroups, draft.account_group_ids]);
  const hasResourceTags = resourceTags.length > 0;
  const resourceTagPlaceholder = resourceTagsLoading && !hasResourceTags
    ? "正在加载标签…"
    : resourceTagsError && !hasResourceTags
      ? "标签加载失败"
      : "不限标签";
  const resourceTagSummary = resourceTagFilter.length ? `已选择 ${resourceTagFilter.length} 个标签` : undefined;

  const updateDraft = (updates: Partial<BulkJoinGroupsTaskPayload>) => setDraft((current) => ({ ...current, ...updates }));
  const normalizeTargetLink = (link?: string) => {
    let value = (link || "").trim().toLowerCase().replace(/\/+$/, "");
    value = value.replace(/^https?:\/\//, "").replace(/^www\./, "");
    value = value.replace(/^(t\.me|telegram\.me)\//, "");
    value = value.replace(/^@/, "");
    return value;
  };
  const targetKey = (target: TargetRow) => target.tg_resource_id ? `r:${target.tg_resource_id}` : `l:${normalizeTargetLink(target.group_link)}`;
  const selectedResourceIds = useMemo(() => new Set(draft.targets.map((target) => target.tg_resource_id).filter((id): id is number => typeof id === "number")), [draft.targets]);
  const selectedTargetLinks = useMemo(() => new Set(draft.targets.flatMap((target) => [target.group_link, target.display_link].map(normalizeTargetLink)).filter(Boolean)), [draft.targets]);
  const availableResources = useMemo(() => resources.filter((resource) => {
    if (selectedResourceIds.has(resource.id)) return false;
    return ![resource.link, resource.display_link].map(normalizeTargetLink).some((link) => link && selectedTargetLinks.has(link));
  }), [resources, selectedResourceIds, selectedTargetLinks]);
  const totalResourcePages = Math.max(1, Math.ceil(resourceTotal / RESOURCE_PAGE_SIZE));
  const resourcePageLabel = resourcesLoading
    ? "加载中"
    : `第 ${Math.min(resourcePage, totalResourcePages)}/${totalResourcePages} 页 · 共 ${resourceTotal} 个筛选结果 · 本页 ${availableResources.length} 个未选${coverageTarget ? ` · 有效覆盖 < ${coverageTarget}` : ""}`;
  const showingProgressTargets = progressTargets.length > 0;
  const progressTargetByKey = useMemo(() => {
    const next = new Map<string, TargetRow>();
    for (const target of progressTargets) next.set(targetKey(target), target);
    return next;
  }, [progressTargets]);
  const displayedTargets = useMemo(() => {
    if (!progressTargets.length) return draft.targets;
    const selectedKeys = new Set(draft.targets.map(targetKey));
    const progressOnlyTargets = progressTargets.filter((target) => !selectedKeys.has(targetKey(target)));
    return [...draft.targets, ...progressOnlyTargets];
  }, [draft.targets, progressTargets]);
  const progressOnlyTargetCount = Math.max(0, displayedTargets.length - draft.targets.length);
  const totalSelectedTargetPages = Math.max(1, Math.ceil(displayedTargets.length / SELECTED_TARGET_PAGE_SIZE));
  const safeSelectedTargetPage = Math.min(selectedTargetPage, totalSelectedTargetPages);
  const selectedTargetPageStart = (safeSelectedTargetPage - 1) * SELECTED_TARGET_PAGE_SIZE;
  const pagedSelectedTargets = displayedTargets.slice(selectedTargetPageStart, selectedTargetPageStart + SELECTED_TARGET_PAGE_SIZE);
  const selectedTargetPageLabel = `第 ${safeSelectedTargetPage}/${totalSelectedTargetPages} 页 · 共 ${draft.targets.length} 个已选${progressOnlyTargetCount ? ` · ${progressOnlyTargetCount} 个仅进度目标` : ""}`;
  const progressCoverageLabel = showingProgressTargets ? ` · ${progressTargets.length} 个有进度` : "";
  const selectedTargetCountLabel = displayedTargets.length > SELECTED_TARGET_PAGE_SIZE ? `${selectedTargetPageLabel}${progressCoverageLabel}` : `${draft.targets.length} 个已选${progressOnlyTargetCount ? ` · ${progressOnlyTargetCount} 个仅进度目标` : ""}${progressCoverageLabel}`;
  const parsedImportLinks = useMemo(() => parseLinks(importText), [importText]);
  const addTargets = (targets: TargetRow[]) => {
    setDraft((current) => {
      const existing = new Set(current.targets.map(targetKey));
      const next = [...current.targets];
      for (const target of targets) {
        if (!target.group_link || existing.has(targetKey(target))) continue;
        existing.add(targetKey(target));
        next.push(target);
      }
      return { ...current, targets: next, group_links: next.map((item) => item.group_link) };
    });
  };
  const removeTargetsByKey = (keys: Set<string>) => {
    setDraft((current) => {
      const next = current.targets.filter((item) => !keys.has(targetKey(item)));
      return { ...current, targets: next, group_links: next.map((item) => item.group_link) };
    });
  };
  const clearSelectedTargets = () => {
    setDraft((current) => ({ ...current, targets: [], group_links: [] }));
    setSelectedTargetPage(1);
  };
  const addResourceTarget = (resource: TgResource) => addTargets([{ tg_resource_id: resource.id, group_link: resource.link, display_link: resource.display_link || resource.link, group_name: resource.title || "" }]);
  const addAvailableResources = () => addTargets(availableResources.map((resource) => ({ tg_resource_id: resource.id, group_link: resource.link, display_link: resource.display_link || resource.link, group_name: resource.title || "" })));
  const importParsedLinks = () => {
    addTargets(parsedImportLinks.map((link) => ({ group_link: link, display_link: link })));
    setImportText("");
    setDrawerOpen(null);
  };
  const formatMemberCount = (count?: number) => {
    if (!count) return "成员数未知";
    if (count >= 10000) return `${(count / 10000).toFixed(count >= 100000 ? 0 : 1)}万成员`;
    return `${count.toLocaleString()} 成员`;
  };
  const resourceMeta = (resource: TgResource) => {
    const tags = resource.tag_names && resource.tag_names.length > 0 ? resource.tag_names.join(", ") : "";
    return [formatMemberCount(resource.member_count), tags, resource.availability].filter(Boolean).join(" · ");
  };
  const renderTargetProgress = (target: TargetRow) => {
    const rawStatus = (target.status || "pending").trim() || "pending";
    const normalizedStatus = rawStatus.toLowerCase();
    const statusClass = TARGET_PROGRESS_STATUS_LABELS[normalizedStatus] ? normalizedStatus : "unknown";
    const successCount = Math.max(0, Number(target.success_count) || 0);
    const restrictedCount = positiveInt(target.restricted_account_count, 0);
    const targetCount = Math.max(1, Number(target.target_count) || draft.target_accounts_per_group || 1);
    const progressPercent = Math.max(0, Math.min(100, Math.round((successCount / targetCount) * 100)));

    return <span className="bulk-join-target-quota bulk-join-target-progress">
      <span className="bulk-join-target-progress-top">
        <span className={`bulk-join-target-status-chip status-${statusClass}`}>{TARGET_PROGRESS_STATUS_LABELS[normalizedStatus] || rawStatus}</span>
        <span className="bulk-join-target-progress-count">{successCount}/{targetCount}</span>
      </span>
      <span
        className={`bulk-join-target-progress-track status-${statusClass}`}
        role="progressbar"
        aria-label={`${TARGET_PROGRESS_STATUS_LABELS[normalizedStatus] || rawStatus}：${successCount}/${targetCount}`}
        aria-valuemin={0}
        aria-valuemax={targetCount}
        aria-valuenow={Math.min(successCount, targetCount)}
      >
        <span className="bulk-join-target-progress-fill" style={{ width: `${progressPercent}%` }} />
      </span>
      {restrictedCount > 0 && <span>已排除受限账号 {restrictedCount} 个 · {successCount >= targetCount ? "已达标" : `还差 ${targetCount - successCount} 个`}</span>}
    </span>;
  };

  const handleSave = async (nextStatus: "draft" | "running") => {
    if (!draft.name.trim()) return alert("请填写任务名称"), { ok: false };
    if (!draft.targets.length) return alert("请导入或选择目标群"), { ok: false };
    const accountGroupIds = normalizeIdList(draft.account_group_ids);
    const accountIds = normalizeIdList(draft.account_ids);
    if (!accountGroupIds.length && !accountIds.length) return alert("请选择账号分组"), { ok: false };
    const targets = draft.targets.map(normalizeTargetForSave);
    return onSave({
      ...draft,
      target_accounts_per_group: positiveInt(draft.target_accounts_per_group, 1),
      targets,
      group_links: targets.map((item) => item.group_link),
      account_group_ids: accountGroupIds,
      account_ids: accountIds,
      join_interval_seconds: positiveInt(draft.join_interval_seconds, 60),
      max_concurrent_accounts: positiveInt(draft.max_concurrent_accounts, 1),
      account_cooldown_hours: positiveInt(draft.account_cooldown_hours, 6),
      rotation_check_interval_seconds: positiveInt(draft.rotation_check_interval_seconds, 1800),
      status: nextStatus,
    }, nextStatus);
  };

  const handleToggleStatus = async () => {
    if (isTaskRunning) {
      if (existingTaskId && onSetStatus) await onSetStatus(existingTaskId, "stopped");
      return;
    }
    await handleSave("running");
  };

  const handleResetRuntime = async () => {
    if (!editingTask?.id || !onResetRuntime) return;
    const status = String(editingTask.status || draft.status || "").toLowerCase();
    if (status === "running") {
      alert("任务运行中不能重置运行时状态，请先停止任务后再重试。");
      return;
    }
    const confirmed = window.confirm(
      "确认重置该批量加群任务的未成功运行状态吗？\n\n" +
      "已成功加入/已提交审核的覆盖结果会保留；可重试的账号状态、失败/部分完成目标和非成功尝试记录会被清理为可重试状态。\n\n" +
      "链接无效或群不存在等群本身不可加入的失败会保留，不会再次派发账号尝试。\n\n" +
      "请先确认代理和账号问题已修复，重置后可再次启动任务继续补足未完成群覆盖。",
    );
    if (!confirmed) return;
    const result = await onResetRuntime(editingTask.id);
    if (result.ok) await loadProgress();
  };

  const existingTaskId = typeof editingTask?.id === "number" ? editingTask.id : draft.id;
  const taskStatus = String(editingTask?.status || draft.status || "").toLowerCase();
  const isTaskRunning = taskStatus === "running";
  const busy = saving || starting || statusChanging || resetRuntimeChanging;
  const canShowResetRuntime = Boolean(existingTaskId && onResetRuntime);
  return (
    <>
      <Dialog open={open} onOpenChange={(_, data) => !data.open && onClose()}>
        <DialogSurface className="group-message-dialog-surface bulk-join-dialog-surface">
          <DialogBody>
            <DialogTitle>{editingTask?.id ? "编辑批量加群任务" : "新建批量加群任务"}</DialogTitle>
            <DialogContent className="group-message-dialog-content">
              <div className={`bulk-join-dialog-layout${drawerOpen ? " has-drawer" : ""}`}>
                <div className="gmt-scroll-body bulk-join-single-page">
                  <div className="bulk-join-top-section">
                    <div className="bulk-join-form-grid">
                      <label className="gmt-field"><span className="task-field-label">任务名称 *</span><Input value={draft.name} onChange={(_, data) => updateDraft({ name: data.value })} /></label>
                      <label className="gmt-field"><span className="task-field-label">每群目标账号数</span><Input type="number" value={String(draft.target_accounts_per_group)} onChange={(_, data) => updateDraft({ target_accounts_per_group: Math.max(1, Number(data.value) || 1) })} /></label>
                      <label className="gmt-field"><span className="task-field-label">加群间隔（秒）</span><Input type="number" value={String(draft.join_interval_seconds)} onChange={(_, data) => updateDraft({ join_interval_seconds: Math.max(1, Number(data.value) || 60) })} /></label>
                      <label className="gmt-field"><span className="task-field-label">账号并发上限</span><Input type="number" value={String(draft.max_concurrent_accounts)} onChange={(_, data) => updateDraft({ max_concurrent_accounts: Math.max(1, Number(data.value) || 1) })} /></label>
                      <label className="gmt-field bulk-join-group-field"><span className="task-field-label">账号分组 *</span><Dropdown multiselect placeholder="请选择账号分组" selectedOptions={selectedGroupOptions} value={selectedGroupSummary} onOptionSelect={(_, data) => updateDraft({ account_group_ids: data.selectedOptions.map((value) => Number(value)).filter((value) => Number.isFinite(value)) })}>{accountGroups.map((group) => <Option key={group.id} value={String(group.id)}>{group.name}</Option>)}</Dropdown></label>
                    </div>
                    <div className="bulk-join-helper-row">账号池去重后共 {selectedAccountIds.size} 个账号，每群目标 {perGroupTarget} 个。已入群但被禁言或受限的账号不计入该群有效覆盖，也不会重复加群。</div>
                    <label className="gmt-field bulk-join-description-field"><span className="task-field-label">描述</span><Input value={draft.description} onChange={(_, data) => updateDraft({ description: data.value })} /></label>
                  </div>

                  <section className="bulk-join-selected-panel bulk-join-main-selected-panel">
                    <div className="bulk-join-panel-heading bulk-join-selected-heading">
                      <div>
                        <h3>已选群组</h3>
                        <p>{showingProgressTargets ? "按已选群组顺序展示，并在对应行叠加后端返回的群级加群进度。" : "启动前可移除误选群，导入链接和群库选择都会出现在这里。"}</p>
                      </div>
                      <div className="bulk-join-selected-actions">
                        <span className="bulk-join-pane-count">{selectedTargetCountLabel}</span>
                        <Button size="small" disabled={!draft.targets.length} onClick={clearSelectedTargets}>清空已选</Button>
                        <Button size="small" onClick={() => setDrawerOpen("import")}>导入群链接</Button>
                        <Button size="small" appearance="primary" onClick={() => setDrawerOpen("groups")}>选择群组</Button>
                      </div>
                    </div>
                    {!displayedTargets.length ? <div className="bulk-join-empty-state bulk-join-main-empty">请选择群组</div> : <div className="bulk-join-selected-list bulk-join-main-selected-list">
                      {pagedSelectedTargets.map((target, pageIndex) => {
                        const index = selectedTargetPageStart + pageIndex;
                        const title = target.group_name || target.display_link || target.group_link;
                        const removable = draft.targets.some((item) => targetKey(item) === targetKey(target));
                        const progressTarget = progressTargetByKey.get(targetKey(target));
                        const hasProgress = Boolean(progressTarget);
                        return <div key={`${targetKey(target)}:${index}`} className={`bulk-join-selected-row bulk-join-main-selected-row${showingProgressTargets ? " has-progress" : ""}`}>
                          <span className="bulk-join-selected-index">{index + 1}</span>
                          <span className="bulk-join-resource-main">
                            <span className="bulk-join-resource-title" title={title}>{title}</span>
                            <span className="bulk-join-resource-link" title={target.display_link || target.group_link}>{target.display_link || target.group_link}</span>
                          </span>
                          {progressTarget ? renderTargetProgress(progressTarget) : <span className="bulk-join-target-quota">目标 {target.target_count || draft.target_accounts_per_group} 个账号</span>}
                          {showingProgressTargets && <span className="bulk-join-target-error" title={progressTarget?.error_message || ""}>{hasProgress ? progressTarget?.error_message || "-" : "未同步"}</span>}
                          <Button size="small" disabled={!removable} onClick={() => removeTargetsByKey(new Set([targetKey(target)]))}>移除</Button>
                        </div>;
                      })}
                    </div>}
                    {displayedTargets.length > SELECTED_TARGET_PAGE_SIZE && <div className="bulk-join-selected-pagination bulk-join-library-pagination">
                      <Button size="small" disabled={safeSelectedTargetPage <= 1} onClick={() => setSelectedTargetPage((page) => Math.max(1, page - 1))}>上一页</Button>
                      <span>{selectedTargetPageLabel}</span>
                      <Button size="small" disabled={safeSelectedTargetPage >= totalSelectedTargetPages} onClick={() => setSelectedTargetPage((page) => Math.min(totalSelectedTargetPages, page + 1))}>下一页</Button>
                    </div>}
                  </section>
                </div>
              </div>
            </DialogContent>
            <DialogActions>
              {canShowResetRuntime && <Button
                appearance="secondary"
                disabled={busy || isTaskRunning}
                title={isTaskRunning ? "任务运行中不能重置，请先停止任务" : "保留成功覆盖，清理未成功运行状态以便重试"}
                onClick={() => void handleResetRuntime()}
              >{resetRuntimeChanging ? "重置中..." : "重置未成功状态"}</Button>}
              <Button onClick={onClose} disabled={busy}>取消</Button>
              <Button onClick={() => void handleSave("draft")} disabled={busy || isTaskRunning}>{draft.id ? "保存" : "保存草稿"}</Button>
              <Button appearance="primary" onClick={() => void handleToggleStatus()} disabled={busy}>
                {isTaskRunning ? statusChanging ? "停止中..." : "停止" : starting ? "启动中..." : "保存并启动"}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>

      <OverlayDrawer
        open={drawerOpen === "groups"}
        onOpenChange={(_, data) => !data.open && setDrawerOpen(null)}
        position="start"
        size="medium"
      >
        <DrawerHeader className="bulk-join-drawer-head">
          <DrawerHeaderTitle action={<Button appearance="subtle" onClick={() => setDrawerOpen(null)}>关闭</Button>}>
            选择群组
          </DrawerHeaderTitle>
          <div className="bulk-join-drawer-subtitle">
            <span className="bulk-join-pane-count">{resourcePageLabel}</span>
          </div>
        </DrawerHeader>
        <DrawerBody className="bulk-join-drawer-body bulk-join-groups-drawer-body">
          <div className="bulk-join-library-tools">
            <Input placeholder="搜索群名或链接" value={resourceSearch} onChange={(_, data) => setResourceSearch(data.value)} />
            <Dropdown
              multiselect
              aria-label="群库标签筛选"
              disabled={(resourceTagsLoading || resourceTagsError) && !hasResourceTags}
              listbox={{ className: "bulk-join-tag-filter-listbox" }}
              placeholder={resourceTagPlaceholder}
              selectedOptions={resourceTagFilter}
              value={resourceTagSummary}
              onOptionSelect={(_, data) => setResourceTagFilter(hasResourceTags ? data.selectedOptions : [])}
            >
              {resourceTags.map((tag) => <Option key={tag.id} value={String(tag.id)}>{tag.name}</Option>)}
            </Dropdown>
            <Button disabled={resourcesLoading || !availableResources.length} onClick={addAvailableResources}>添加当前结果</Button>
            <Select
              className="bulk-join-owned-filter"
              aria-label="按所选账号的有效覆盖筛选群组"
              value={coverageTarget === 0 ? "all" : coverageTarget === 1 ? "zero" : "below"}
              disabled={!selectedAccountIds.size}
              title={selectedAccountIds.size ? "仅统计所选账号，已入群但被禁言或受限的账号不计入有效覆盖" : "请先选择账号分组"}
              onChange={(_, data) => setCoverageFilter(data.value)}
            >
              <option value="all">全部群组</option>
              <option value="zero">仅显示有效覆盖为 0 的群</option>
              {perGroupTarget > 1 && <option value="below">有效覆盖未达每群目标（{perGroupTarget} 个账号）</option>}
            </Select>
          </div>
          <div className="bulk-join-resource-list" aria-busy={resourcesLoading}>
            {resourcesLoading && <div className="bulk-join-empty-state">正在加载群库资源…</div>}
            {!resourcesLoading && !availableResources.length && <div className="bulk-join-empty-state">{coverageTarget ? "本页没有符合条件的可选群。可以翻页或调整有效覆盖、搜索和标签筛选。" : "没有可选群资源。可以调整搜索/标签，翻页查看其它结果，或点击\"导入群链接\"添加外部链接。"}</div>}
            {!resourcesLoading && availableResources.map((resource) => {
              const title = resource.title || resource.display_link || resource.link;
              return <div key={resource.id} className="bulk-join-resource-card" onClick={() => addResourceTarget(resource)}>
                <span className="bulk-join-resource-main">
                  <span className="bulk-join-resource-title" title={title}>{title}</span>
                  <span className="bulk-join-resource-link" title={resource.display_link || resource.link}>{resource.display_link || resource.link}</span>
                </span>
                <span className="bulk-join-resource-meta">{resourceMeta(resource)}</span>
                <Button size="small" onClick={(event) => { event.stopPropagation(); addResourceTarget(resource); }}>添加</Button>
              </div>;
            })}
          </div>
        </DrawerBody>
        <DrawerFooter className="bulk-join-drawer-footer bulk-join-groups-drawer-footer">
          <div className="bulk-join-library-pagination bulk-join-drawer-pagination">
            <Button size="small" disabled={resourcesLoading || resourcePage <= 1} onClick={() => setResourcePage((page) => Math.max(1, page - 1))}>上一页</Button>
            <span>第 {Math.min(resourcePage, totalResourcePages)}/{totalResourcePages} 页 · 共 {resourceTotal} 群</span>
            <Button size="small" disabled={resourcesLoading || resourcePage >= totalResourcePages} onClick={() => setResourcePage((page) => Math.min(totalResourcePages, page + 1))}>下一页</Button>
          </div>
          <Button onClick={() => setDrawerOpen(null)}>关闭</Button>
        </DrawerFooter>
      </OverlayDrawer>

      <OverlayDrawer
        open={drawerOpen === "import"}
        onOpenChange={(_, data) => !data.open && setDrawerOpen(null)}
        position="start"
        size="medium"
      >
        <DrawerHeader className="bulk-join-drawer-head">
          <DrawerHeaderTitle action={<Button appearance="subtle" onClick={() => setDrawerOpen(null)}>关闭</Button>}>
            导入群链接
          </DrawerHeaderTitle>
        </DrawerHeader>
        <DrawerBody className="bulk-join-import-dialog-body bulk-join-drawer-body">
          <p>粘贴 t.me 链接、公开用户名或 CSV 文本。系统会自动去重，未命中群库的链接会在保存时写入群资源库。</p>
          <Textarea className="bulk-join-import-textarea" placeholder="例如：&#10;https://t.me/example_group&#10;@another_group" value={importText} onChange={(_, data) => setImportText(data.value)} />
          <span className="bulk-join-import-helper">{parsedImportLinks.length ? `识别到 ${parsedImportLinks.length} 条链接` : "每行一个链接，支持逗号、空格或换行分隔"}</span>
        </DrawerBody>
        <DrawerFooter className="bulk-join-drawer-footer">
          <Button onClick={() => setDrawerOpen(null)}>取消</Button>
          <Button appearance="secondary" disabled={!importText} onClick={() => setImportText("")}>清空</Button>
          <Button appearance="primary" disabled={!parsedImportLinks.length} onClick={importParsedLinks}>导入</Button>
        </DrawerFooter>
      </OverlayDrawer>
    </>
  );
}
