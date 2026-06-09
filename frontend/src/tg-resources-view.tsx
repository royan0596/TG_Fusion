import { useEffect, useMemo, useState } from "react";
import {
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogSurface,
  DialogTitle,
  Field,
  Input,
  Select,
  Tab,
  TabList,
  Textarea,
} from "@fluentui/react-components";
import { ArrowSyncRegular, EditRegular, DeleteRegular, DismissRegular, LockClosedRegular } from "@fluentui/react-icons";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { save } from "@tauri-apps/plugin-dialog";
import type { TgResource, TgResourceCategory, TgResourceDraft, TgResourceImportItem } from "./tg-resource-types";

type AccountOption = { id: number; phone: string; display_name: string; status: string };
type FeedbackTone = "success" | "error";
type CategoryDraft = { name: string; sort_order: string };

const EMPTY_RESOURCE_DRAFT: TgResourceDraft = { link: "", title: "", language: "", kind: "group", category_id: "" };
const EMPTY_CATEGORY_DRAFT: CategoryDraft = { name: "", sort_order: "0" };

export function TgResourcesView({ apiBase, accounts, onShowFeedback }: { apiBase: string; accounts: AccountOption[]; onShowFeedback: (tone: FeedbackTone, text: string) => void }) {
  const [items, setItems] = useState<TgResource[]>([]);
  const [categories, setCategories] = useState<TgResourceCategory[]>([]);
  const [loading, setLoading] = useState(false);
  const [search, setSearch] = useState("");
  const [kindFilter, setKindFilter] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [availabilityFilter, setAvailabilityFilter] = useState("");
  const [resourceDialogOpen, setResourceDialogOpen] = useState(false);
  const [resourceDraft, setResourceDraft] = useState<TgResourceDraft>(EMPTY_RESOURCE_DRAFT);
  const [editingResourceId, setEditingResourceId] = useState<number | null>(null);
  const [categoryDialogOpen, setCategoryDialogOpen] = useState(false);
  const [categoryDraft, setCategoryDraft] = useState<CategoryDraft>(EMPTY_CATEGORY_DRAFT);
  const [editingCategoryId, setEditingCategoryId] = useState<number | null>(null);
  const [importDialogOpen, setImportDialogOpen] = useState(false);
  const [importMode, setImportMode] = useState<"text" | "csv" | "json">("text");
  const [importText, setImportText] = useState("");
  const [importPreview, setImportPreview] = useState<TgResourceImportItem[]>([]);
  const [importMessage, setImportMessage] = useState<{ tone: FeedbackTone; text: string } | null>(null);
  const [onConflict, setOnConflict] = useState("skip");
  const [importDefaultCategory, setImportDefaultCategory] = useState<string>("");
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [bulkCategoryDialogOpen, setBulkCategoryDialogOpen] = useState(false);
  const [bulkCategoryTarget, setBulkCategoryTarget] = useState<string>("");
  const [page, setPage] = useState(1);
  const [refreshingIds, setRefreshingIds] = useState<Set<number>>(new Set());
  const [collectingIds, setCollectingIds] = useState<Set<number>>(new Set());
  const [refreshProgress, setRefreshProgress] = useState<{ total: number; done: number; success: number; failed: number; current: string } | null>(null);
  const [collectProgress, setCollectProgress] = useState<{ total: number; done: number; success: number; failed: number; inserted: number; existing: number; current: string } | null>(null);
  const [probeStatus, setProbeStatus] = useState("");
  const [aiClassifying, setAiClassifying] = useState(false);
  const [aiApplying, setAiApplying] = useState(false);
  const [aiCategoryMapping, setAiCategoryMapping] = useState<Map<number, string>>(new Map());
  const PAGE_SIZE = 30;

  const stats = useMemo(() => ({
    total: items.length,
    groups: items.filter((item) => ["group", "supergroup", "gigagroup"].includes(item.kind)).length,
    channels: items.filter((item) => item.kind === "channel").length,
    accessible: items.filter((item) => item.availability === "accessible").length,
  }), [items]);
  const totalPages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const pagedItems = useMemo(() => items.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE), [items, currentPage]);
  const selectedAiSuggestionCount = useMemo(() => items.filter((item) => selectedIds.has(item.id) && (item.ai_suggested_category_name || "").trim()).length, [items, selectedIds]);
  const pageStart = items.length === 0 ? 0 : (currentPage - 1) * PAGE_SIZE + 1;
  const pageEnd = Math.min(items.length, currentPage * PAGE_SIZE);

  async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
    const headers = new Headers(init?.headers);
    if (init?.body && !headers.has("content-type")) headers.set("content-type", "application/json");
    const response = await fetch(`${apiBase}${path}`, init ? { ...init, headers } : undefined);
    if (!response.ok) throw new Error(await response.text() || `Request failed ${path}`);
    return await response.json() as T;
  }

  function preserveResourceOrder(nextItems: TgResource[], previousItems: TgResource[]) {
    const orderById = new Map(previousItems.map((item, index) => [item.id, index]));
    return [...nextItems].sort((left, right) => {
      const leftOrder = orderById.get(left.id);
      const rightOrder = orderById.get(right.id);
      if (leftOrder !== undefined && rightOrder !== undefined) return leftOrder - rightOrder;
      if (leftOrder !== undefined) return -1;
      if (rightOrder !== undefined) return 1;
      return 0;
    });
  }

  async function loadAll(preserveOrder = false) {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (search.trim()) params.set("search", search.trim());
      if (kindFilter) params.set("kind", kindFilter);
      if (categoryFilter) params.set("category_id", categoryFilter);
      if (availabilityFilter) params.set("availability", availabilityFilter);
      const [resourceData, categoryData] = await Promise.all([
        requestJson<{ items: TgResource[] }>(`/api/tg-resources${params.toString() ? `?${params.toString()}` : ""}`),
        requestJson<{ items: TgResourceCategory[] }>("/api/tg-resource-categories"),
      ]);
      if (preserveOrder) {
        setItems((prev) => preserveResourceOrder(resourceData.items, prev));
      } else {
        setItems(resourceData.items);
      }
      setCategories(categoryData.items);
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "群/频道库加载失败");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void loadAll(); }, []);

  useEffect(() => {
    setSelectedIds((prev) => {
      if (prev.size === 0) return prev;
      const ids = new Set(items.map((item) => item.id));
      const next = new Set<number>();
      for (const id of prev) if (ids.has(id)) next.add(id);
      return next.size === prev.size ? prev : next;
    });
    // 不再因 items 引用变化就重置 page，避免每次 loadAll 后跳回第一页（探测后会很烦）
  }, [items]);

  function openAddResource() {
    setEditingResourceId(null);
    setResourceDraft(EMPTY_RESOURCE_DRAFT);
    setResourceDialogOpen(true);
  }

  function openEditResource(item: TgResource) {
    setEditingResourceId(item.id);
    setResourceDraft({ link: item.display_link || item.link, title: item.title || "", language: item.language || "", kind: item.kind === "channel" || item.kind === "other" ? item.kind : "group", category_id: item.category_id ? String(item.category_id) : "" });
    setResourceDialogOpen(true);
  }

  async function saveResource() {
    if (!resourceDraft.link.trim()) {
      onShowFeedback("error", "链接为必填项");
      return;
    }
    const payload = { ...resourceDraft, category_id: resourceDraft.category_id ? Number(resourceDraft.category_id) : null, tags: [], note: "" };
    try {
      const result = await requestJson<{ ok: boolean; message?: string }>(editingResourceId ? `/api/tg-resources/${editingResourceId}` : "/api/tg-resources", { method: editingResourceId ? "PUT" : "POST", body: JSON.stringify(payload) });
      if (!result.ok) throw new Error(result.message || "保存失败");
      setResourceDialogOpen(false);
      await loadAll();
      onShowFeedback("success", "群/频道资源已保存");
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "保存失败");
    }
  }

  async function deleteResource(item: TgResource) {
    if (!window.confirm(`确认删除 ${item.title || item.display_link || item.link}？任务里的链接会保留。`)) return;
    await requestJson(`/api/tg-resources/${item.id}`, { method: "DELETE" });
    await loadAll();
    onShowFeedback("success", "资源已删除，任务里的链接已保留");
  }

  type RefreshApiResult = { ok: boolean; message?: string; source?: string; item?: Partial<TgResource> & { group_name?: string; member_count?: number; title?: string; send_permission_status?: string; send_permission_reason?: string } };
  type CollectApiResult = { ok: boolean; message?: string; already_collected?: boolean; total?: number; processed?: number; failed?: number; candidates?: number; confirmed_groups?: number; inserted?: number; skipped_existing?: number; skipped_non_group?: number };

  function applyRefreshedItem(id: number, patch: Partial<TgResource>) {
    setItems((prev) => prev.map((row) => (row.id === id ? { ...row, ...patch } : row)));
  }

  async function refreshResource(item: TgResource) {
    if (refreshingIds.has(item.id)) return;
    setRefreshingIds((prev) => { const next = new Set(prev); next.add(item.id); return next; });
    setProbeStatus(`正在探测：${item.title || item.display_link || item.link}…`);
    try {
      const result = await requestJson<RefreshApiResult>(`/api/tg-resources/${item.id}/refresh`, { method: "POST", body: JSON.stringify({}) });
      if (!result.ok) throw new Error(result.message || "探测失败");
      const patch: Partial<TgResource> = { availability: result.item?.availability || availabilityFromPermission(result.item?.send_permission_status) };
      if (typeof result.item?.member_count === "number") patch.member_count = result.item.member_count;
      if (result.item?.title) patch.title = result.item.title;
      if (result.item?.kind !== undefined) patch.kind = result.item.kind;
      if (typeof result.item?.can_send_messages === "boolean") patch.can_send_messages = result.item.can_send_messages;
      if (typeof result.item?.slow_mode_seconds === "number") patch.slow_mode_seconds = result.item.slow_mode_seconds;
      applyRefreshedItem(item.id, patch);
      const memberPart = result.item?.member_count ? `，成员数 ${result.item.member_count.toLocaleString()}` : "";
      const kindPart = result.item?.kind ? `，类型 ${renderKind(result.item.kind)}` : "";
      const permissionPart = formatPermissionSuffix(result.item?.send_permission_status, result.item?.slow_mode_seconds);
      const sourcePart = result.source === "telegram_account" ? "（账号探测）" : result.source === "public_preview" ? "（公开预览）" : "";
      const message = `探测完成：${result.item?.title || result.item?.group_name || item.title || item.display_link || item.link}${kindPart}${memberPart}${permissionPart}${sourcePart}`;
      setProbeStatus(message);
      onShowFeedback("success", message);
    } catch (exc) {
      applyRefreshedItem(item.id, { availability: "not_found" });
      const message = `探测失败：${item.display_link || item.link} · ${exc instanceof Error ? exc.message : String(exc)}`;
      setProbeStatus(message);
      onShowFeedback("error", message);
    } finally {
      setRefreshingIds((prev) => { const next = new Set(prev); next.delete(item.id); return next; });
    }
  }

  async function collectChannelLinks(item: TgResource) {
    if (collectingIds.has(item.id)) return;
    const force = Boolean(item.channel_links_collected_at) && window.confirm("该频道已采集过，是否重新采集？");
    if (item.channel_links_collected_at && !force) return;
    setCollectingIds((prev) => { const next = new Set(prev); next.add(item.id); return next; });
    setProbeStatus(`正在采集频道群链接：${item.title || item.display_link || item.link}…`);
    try {
      const result = await requestJson<CollectApiResult>(`/api/tg-resources/${item.id}/collect-preview-group-links`, { method: "POST", body: JSON.stringify({ force }) });
      if (!result.ok) throw new Error(result.message || "采集失败");
      await loadAll(true);
      const message = result.already_collected
        ? "该频道已采集过"
        : `采集完成：候选 ${result.candidates || 0}，确认群 ${result.confirmed_groups || 0}，新增 ${result.inserted || 0}，已存在 ${result.skipped_existing || 0}`;
      setProbeStatus(message);
      onShowFeedback("success", message);
    } catch (exc) {
      const message = `采集失败：${item.display_link || item.link} · ${exc instanceof Error ? exc.message : String(exc)}`;
      setProbeStatus(message);
      onShowFeedback("error", message);
    } finally {
      setCollectingIds((prev) => { const next = new Set(prev); next.delete(item.id); return next; });
    }
  }

  async function bulkCollectChannelLinks() {
    if (collectProgress) return;
    const targets = items.filter((item) => selectedIds.has(item.id) && (item.kind === "channel" || !item.kind));
    if (targets.length === 0) {
      onShowFeedback("error", "请选择频道或未知类型资源");
      return;
    }
    const collectedCount = targets.filter((item) => item.channel_links_collected_at).length;
    const force = collectedCount > 0 && window.confirm(`选中资源中有 ${collectedCount} 个已采集过，是否重新采集这些频道？\n\n确定：全部重新采集；取消：只采集未采集频道。`);
    const ids = (force ? targets : targets.filter((item) => !item.channel_links_collected_at)).map((item) => item.id);
    if (ids.length === 0) return;
    const runTargets = targets.filter((item) => ids.includes(item.id));
    const total = runTargets.length;
    setProbeStatus(`开始批量采集 ${total} 个频道…`);
    setCollectProgress({ total, done: 0, success: 0, failed: 0, inserted: 0, existing: 0, current: runTargets[0]?.display_link || runTargets[0]?.link || "" });
    let cursor = 0;
    let success = 0;
    let failed = 0;
    let inserted = 0;
    let existing = 0;
    const CONCURRENCY = 3;

    async function worker() {
      while (true) {
        const index = cursor++;
        if (index >= total) return;
        const row = runTargets[index];
        setCollectingIds((prev) => { const next = new Set(prev); next.add(row.id); return next; });
        setCollectProgress((prev) => prev ? { ...prev, current: row.display_link || row.link } : prev);
        try {
          const result = await requestJson<CollectApiResult>(`/api/tg-resources/${row.id}/collect-preview-group-links`, { method: "POST", body: JSON.stringify({ force }) });
          if (!result.ok) throw new Error(result.message || "采集失败");
          success += 1;
          inserted += Number(result.inserted || 0);
          existing += Number(result.skipped_existing || 0);
        } catch (exc) {
          failed += 1;
          setProbeStatus(`采集失败：${row.display_link || row.link} · ${exc instanceof Error ? exc.message : String(exc)}`);
        } finally {
          setCollectingIds((prev) => { const next = new Set(prev); next.delete(row.id); return next; });
          setCollectProgress((prev) => prev ? { ...prev, done: prev.done + 1, success, failed, inserted, existing } : prev);
        }
      }
    }

    try {
      await Promise.all(Array.from({ length: Math.min(CONCURRENCY, total) }, () => worker()));
      await loadAll(true);
      const message = `批量采集完成：处理 ${success + failed} 个频道，新增群 ${inserted}，已存在 ${existing}，失败 ${failed} 个`;
      setProbeStatus(message);
      onShowFeedback(failed ? "error" : "success", message);
    } catch (exc) {
      const message = exc instanceof Error ? exc.message : "批量采集失败";
      setProbeStatus(message);
      onShowFeedback("error", message);
    } finally {
      setCollectProgress(null);
    }
  }

  async function bulkRefresh() {
    if (refreshProgress) return;
    // 探测所有已选且仍存在于列表中的行（跨页）
    const idSet = new Set(selectedIds);
    const targets = items.filter((row) => idSet.has(row.id));
    if (targets.length === 0) return;
    const total = targets.length;
    setProbeStatus(`开始批量探测 ${total} 条资源…`);
    setRefreshProgress({ total, done: 0, success: 0, failed: 0, current: targets[0]?.display_link || targets[0]?.link || "" });
    let cursor = 0;
    let success = 0;
    let failed = 0;
    const CONCURRENCY = 3;

    async function worker() {
      while (true) {
        const index = cursor++;
        if (index >= total) return;
        const row = targets[index];
        setRefreshingIds((prev) => { const next = new Set(prev); next.add(row.id); return next; });
        setRefreshProgress((prev) => prev ? { ...prev, current: row.display_link || row.link } : prev);
        try {
          const result = await requestJson<RefreshApiResult>(`/api/tg-resources/${row.id}/refresh`, { method: "POST", body: JSON.stringify({}) });
          if (!result.ok) throw new Error(result.message || "探测失败");
          const patch: Partial<TgResource> = { availability: result.item?.availability || availabilityFromPermission(result.item?.send_permission_status) };
          if (typeof result.item?.member_count === "number") patch.member_count = result.item.member_count;
          if (result.item?.title) patch.title = result.item.title;
          if (result.item?.kind !== undefined) patch.kind = result.item.kind;
          if (typeof result.item?.can_send_messages === "boolean") patch.can_send_messages = result.item.can_send_messages;
          if (typeof result.item?.slow_mode_seconds === "number") patch.slow_mode_seconds = result.item.slow_mode_seconds;
          applyRefreshedItem(row.id, patch);
          success += 1;
        } catch (exc) {
          applyRefreshedItem(row.id, { availability: "not_found" });
          failed += 1;
          // 只在错误时落一条 toast，避免刷屏
          setProbeStatus(`探测失败：${row.display_link || row.link} · ${exc instanceof Error ? exc.message : String(exc)}`);
        } finally {
          setRefreshingIds((prev) => { const next = new Set(prev); next.delete(row.id); return next; });
          setRefreshProgress((prev) => prev ? { ...prev, done: prev.done + 1, success, failed } : prev);
        }
      }
    }

    try {
      await Promise.all(Array.from({ length: Math.min(CONCURRENCY, total) }, () => worker()));
      const message = `批量探测完成：成功 ${success}，失败 ${failed}`;
      setProbeStatus(message);
      onShowFeedback(failed === 0 ? "success" : "error", message);
    } finally {
      setRefreshProgress(null);
    }
  }

  function toggleSelect(id: number) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }

  function togglePageSelectAll() {
    setSelectedIds((prev) => {
      const pageIds = pagedItems.map((item) => item.id);
      const allSelected = pageIds.length > 0 && pageIds.every((id) => prev.has(id));
      const next = new Set(prev);
      if (allSelected) {
        for (const id of pageIds) next.delete(id);
      } else {
        for (const id of pageIds) next.add(id);
      }
      return next;
    });
  }

  function clearSelection() {
    setSelectedIds(new Set());
  }

  async function bulkDelete() {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) return;
    if (!window.confirm(`确认删除选中的 ${ids.length} 条资源？任务里的链接会保留。`)) return;
    try {
      const result = await requestJson<{ ok: boolean; deleted?: number; message?: string }>("/api/tg-resources/bulk-delete", { method: "POST", body: JSON.stringify({ resource_ids: ids }) });
      if (!result.ok) throw new Error(result.message || "批量删除失败");
      clearSelection();
      await loadAll();
      onShowFeedback("success", `已删除 ${result.deleted || ids.length} 条资源`);
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "批量删除失败");
    }
  }

  async function bulkClearProfiles() {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) return;
    const selectedLinks = items.filter(item => selectedIds.has(item.id)).map(item => item.link);
    if (selectedLinks.length === 0) return;
    if (!window.confirm(`确认清空选中的 ${selectedLinks.length} 个群的画像数据？`)) return;
    try {
      const result = await requestJson<{ ok: boolean; cleared?: number; message?: string }>("/api/tg-resources/clear-profiles", { method: "POST", body: JSON.stringify({ group_links: selectedLinks }) });
      if (!result.ok) throw new Error(result.message || "清空画像失败");
      clearSelection();
      await loadAll();
      onShowFeedback("success", `已清空 ${result.cleared || selectedLinks.length} 个群的画像`);
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "清空画像失败");
    }
  }

  function openBulkCategory() {
    if (selectedIds.size === 0) return;
    setBulkCategoryTarget("");
    setBulkCategoryDialogOpen(true);
  }

  async function bulkChangeCategory() {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) return;
    try {
      const result = await requestJson<{ ok: boolean; updated?: number; message?: string }>("/api/tg-resources/bulk-update-category", { method: "POST", body: JSON.stringify({ resource_ids: ids, category_id: bulkCategoryTarget ? Number(bulkCategoryTarget) : null }) });
      if (!result.ok) throw new Error(result.message || "批量变更分类失败");
      setBulkCategoryDialogOpen(false);
      clearSelection();
      await loadAll();
      onShowFeedback("success", `已更新 ${result.updated || ids.length} 条资源的分类`);
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "批量变更分类失败");
    }
  }

  function openAddCategory() {
    setEditingCategoryId(null);
    setCategoryDraft(EMPTY_CATEGORY_DRAFT);
  }

  function openEditCategory(category: TgResourceCategory) {
    setEditingCategoryId(category.id);
    setCategoryDraft({ name: category.name, sort_order: String(category.sort_order || 0) });
  }

  async function saveCategory() {
    if (!categoryDraft.name.trim()) {
      onShowFeedback("error", "分类名称为必填项");
      return;
    }
    const payload = { name: categoryDraft.name.trim(), color: "#0F6CBD", sort_order: Number(categoryDraft.sort_order) || 0, note: "" };
    const result = await requestJson<{ ok: boolean; message?: string }>(editingCategoryId ? `/api/tg-resource-categories/${editingCategoryId}` : "/api/tg-resource-categories", { method: editingCategoryId ? "PUT" : "POST", body: JSON.stringify(payload) });
    if (!result.ok) throw new Error(result.message || "分类保存失败");
    openAddCategory();
    await loadAll();
    onShowFeedback("success", "分类已保存");
  }

  async function deleteCategory(category: TgResourceCategory) {
    if (!window.confirm(`确认删除分类“${category.name}”？该分类下资源会变为未分类。`)) return;
    const result = await requestJson<{ ok: boolean; message?: string }>(`/api/tg-resource-categories/${category.id}`, { method: "DELETE" });
    if (!result.ok) throw new Error(result.message || "分类删除失败");
    if (editingCategoryId === category.id) openAddCategory();
    await loadAll();
    onShowFeedback("success", "分类已删除");
  }

  async function previewImport() {
    setImportMessage(null);
    try {
      const result = await requestJson<{ ok: boolean; items: TgResourceImportItem[]; message?: string }>("/api/tg-resources/bulk-import", { method: "POST", body: JSON.stringify({ format: importMode, payload: importText, on_conflict: onConflict, default_category_id: importDefaultCategory ? Number(importDefaultCategory) : null, commit: false }) });
      if (!result.ok) throw new Error(result.message || "解析失败");
      const parsed = result.items || [];
      setImportPreview(parsed);
      const text = parsed.length === 0 ? "未解析到任何条目，检查输入格式或冲突策略" : `已解析 ${parsed.length} 条`;
      setImportMessage({ tone: parsed.length === 0 ? "error" : "success", text });
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : "解析失败";
      setImportMessage({ tone: "error", text });
      onShowFeedback("error", text);
    }
  }

  async function commitImport() {
    setImportMessage(null);
    try {
      const result = await requestJson<{ ok: boolean; inserted?: number; updated?: number; skipped?: number; message?: string }>("/api/tg-resources/bulk-import", { method: "POST", body: JSON.stringify({ format: importMode, payload: importText, on_conflict: onConflict, default_category_id: importDefaultCategory ? Number(importDefaultCategory) : null, commit: true }) });
      if (!result.ok) throw new Error(result.message || "导入失败");
      setImportDialogOpen(false);
      setImportPreview([]);
      setImportText("");
      setImportDefaultCategory("");
      await loadAll();
      onShowFeedback("success", `导入完成：新增 ${result.inserted || 0}，更新 ${result.updated || 0}，跳过 ${result.skipped || 0}`);
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : "导入失败";
      setImportMessage({ tone: "error", text });
      onShowFeedback("error", text);
    }
  }

  async function exportResources(scope: "current" | "selected") {
    try {
      const selectedIdSet = new Set(selectedIds);
      const [resourceData, categoryData] = scope === "selected"
        ? [{ items: items.filter((item) => selectedIdSet.has(item.id)) }, { items: categories }]
        : [{ items }, { items: categories }];
      const exportItems = resourceData.items || [];
      if (exportItems.length === 0) {
        onShowFeedback("error", scope === "selected" ? "请先选择要导出的资源" : "当前列表没有可导出的群/频道资源");
        return;
      }
      const categoriesById = new Map((categoryData.items || []).map((category) => [category.id, category.name]));
      const payload = exportItems.map((item) => ({
        link: item.display_link || item.link,
        title: item.title || "",
        language: item.language || "",
        kind: item.kind || "",
        category_name: item.category_name || (item.category_id ? categoriesById.get(item.category_id) || "" : ""),
        tags: Array.isArray(item.tags) ? item.tags : [],
        note: item.note || "",
      }));
      const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
      const filename = `tg-resource-library-${scope}-${stamp}.json`;
      const content = JSON.stringify(payload, null, 2);
      if (window.pywebview?.api?.save_json_file) {
        const saved = await window.pywebview.api.save_json_file(filename, content);
        if (!saved) return;
      } else if (isTauri()) {
        const path = await save({
          defaultPath: filename,
          filters: [{ name: "JSON", extensions: ["json"] }],
        });
        if (!path) return;
        await invoke("write_json_file", { path, content });
      } else {
        downloadJsonInBrowser(filename, content);
      }
      onShowFeedback("success", `已导出当前列表 ${exportItems.length} 条群/频道资源`);
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "导出失败");
    }
  }

  async function bulkAiClassify() {
    const ids = Array.from(selectedIds);
    if (ids.length === 0 || aiClassifying) return;
    const currentPageNum = page; // 保存当前页码
    const overwrite = window.confirm(`将选中的 ${ids.length} 条群/频道信息发给AI进行批量分类。\n\n点击"确定"会覆盖已有AI建议；点击"取消"则只分类尚无建议的资源。`);
    setAiClassifying(true);
    try {
      const result = await requestJson<{ ok: boolean; total?: number; classified?: number; message?: string }>("/api/tg-resources/batch-ai-classify", { method: "POST", body: JSON.stringify({ resource_ids: ids, overwrite }) });
      if (!result.ok) throw new Error(result.message || "AI分类失败");
      await loadAll();
      // 确保页码不变
      if (page !== currentPageNum) {
        setPage(currentPageNum);
      }
      onShowFeedback("success", `AI分类完成：处理 ${result.total || 0} 条，生成 ${result.classified || 0} 条建议。请查看分类列的"AI建议"并选中后点击"应用AI建议"按钮。`);
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "AI分类失败");
    } finally {
      setAiClassifying(false);
    }
  }

  function selectedWithAiSuggestion() {
    return items.filter((item) => selectedIds.has(item.id) && (item.ai_suggested_category_name || "").trim());
  }

  async function applySelectedAiClassifications() {
    const targets = selectedWithAiSuggestion();
    if (targets.length === 0 || aiApplying) return;
    if (!window.confirm(`确认应用选中资源中的 ${targets.length} 条AI分类建议？不存在的分类会自动创建。`)) return;
    setAiApplying(true);
    try {
      // Build category_mapping from user selections
      const categoryMapping: Record<number, string> = {};
      for (const item of targets) {
        if (aiCategoryMapping.has(item.id)) {
          categoryMapping[item.id] = aiCategoryMapping.get(item.id)!;
        }
      }
      
      const result = await requestJson<{ ok: boolean; applied?: number; message?: string; created_categories?: string[] }>("/api/tg-resources/apply-ai-classifications", { 
        method: "POST", 
        body: JSON.stringify({ 
          resource_ids: targets.map((item) => item.id),
          category_mapping: Object.keys(categoryMapping).length > 0 ? categoryMapping : undefined
        }) 
      });
      if (!result.ok) throw new Error(result.message || "应用AI分类失败");
      
      // Clear the mapping for applied resources
      const newMapping = new Map(aiCategoryMapping);
      targets.forEach(item => newMapping.delete(item.id));
      setAiCategoryMapping(newMapping);
      
      clearSelection();
      await loadAll();
      const created = result.created_categories?.length ? `，新建分类 ${result.created_categories.join("、")}` : "";
      onShowFeedback("success", `已应用 ${result.applied || targets.length} 条AI分类${created}`);
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "应用AI分类失败");
    } finally {
      setAiApplying(false);
    }
  }

  async function clearSelectedAiClassifications() {
    const targets = selectedWithAiSuggestion();
    if (targets.length === 0) return;
    if (!window.confirm(`确认忽略选中资源中的 ${targets.length} 条AI分类建议？`)) return;
    try {
      const result = await requestJson<{ ok: boolean; updated?: number; message?: string }>("/api/tg-resources/clear-ai-classifications", { method: "POST", body: JSON.stringify({ resource_ids: targets.map((item) => item.id) }) });
      if (!result.ok) throw new Error(result.message || "忽略AI建议失败");
      
      // Clear the mapping for cleared resources
      const newMapping = new Map(aiCategoryMapping);
      targets.forEach(item => newMapping.delete(item.id));
      setAiCategoryMapping(newMapping);
      
      clearSelection();
      await loadAll();
      onShowFeedback("success", `已忽略 ${result.updated || targets.length} 条AI分类建议`);
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "忽略AI建议失败");
    }
  }

  return <div className="tg-resource-page">
    <div className="page-heading">
      <div><span className="eyebrow">RESOURCE LIBRARY</span><h1>群/频道库</h1><p>集中维护群和频道资源，后续任务可直接复用。</p></div>
      <div className="hero-actions"><Button onClick={() => void loadAll()}>刷新</Button><Button onClick={() => { openAddCategory(); setCategoryDialogOpen(true); }}>分类管理</Button><Button onClick={() => setImportDialogOpen(true)}>批量导入</Button><Button onClick={() => void exportResources("current")}>导出当前列表 JSON</Button><Button appearance="primary" onClick={openAddResource}>添加资源</Button></div>
    </div>
    <section className="tg-resource-metrics"><div className="metric-card"><span>总资源</span><strong>{stats.total}</strong></div><div className="metric-card"><span>群</span><strong>{stats.groups}</strong></div><div className="metric-card"><span>频道</span><strong>{stats.channels}</strong></div><div className="metric-card"><span>可访问</span><strong>{stats.accessible}</strong></div></section>
    <section className="panel tg-resource-panel">
      <div className="table-toolbar">
        <div><h2>资源列表</h2><p>{loading ? "正在加载..." : `当前 ${items.length} 条${items.length > 0 ? `，第 ${pageStart}-${pageEnd}` : ""} · 列表文字可拖选复制`}</p></div>
        <div className="tg-resource-filters">
          <Input placeholder="搜索链接/名称/语言" value={search} onChange={(_, data) => setSearch(data.value)} />
          <Select value={kindFilter} onChange={(_, data) => setKindFilter(data.value)}><option value="">全部类型</option><option value="group">群</option><option value="channel">频道</option><option value="other">其它</option></Select>
          <Select value={categoryFilter} onChange={(_, data) => setCategoryFilter(data.value)}><option value="">全部分类</option>{categories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}</Select>
          <Select value={availabilityFilter} onChange={(_, data) => setAvailabilityFilter(data.value)}><option value="">全部状态</option><option value="unknown">未知</option><option value="accessible">可访问</option><option value="can_send">可发言</option><option value="muted">禁言</option><option value="read_only">只读</option><option value="paid_only">付费群</option><option value="not_found">不可访问</option><option value="invalid">链接错误</option></Select>
          <Button onClick={() => void loadAll()}>应用筛选</Button>
        </div>
      </div>
      {selectedIds.size > 0 && <div className="tg-resource-bulk-bar">
         <span>已选 {selectedIds.size} 条</span>
         <div className="tg-resource-bulk-actions">
            <Button size="small" icon={<ArrowSyncRegular />} onClick={() => void bulkRefresh()} disabled={Boolean(refreshProgress)}>批量探测选中（{selectedIds.size}）</Button>
            <Button size="small" onClick={() => void bulkCollectChannelLinks()} disabled={Boolean(collectProgress)}>批量采集频道群链接</Button>
           <Button size="small" onClick={() => void exportResources("selected")}>导出选中</Button>
           <Button size="small" onClick={openBulkCategory}>变更分类</Button>
           <Button size="small" onClick={() => void bulkClearProfiles()}>清空画像</Button>
           <Button size="small" onClick={() => void bulkAiClassify()} disabled={aiClassifying}>AI智能分类</Button>
           {selectedWithAiSuggestion().length > 0 && <>
             <Button size="small" appearance="primary" onClick={() => void applySelectedAiClassifications()} disabled={aiApplying}>应用AI建议（{selectedWithAiSuggestion().length}）</Button>
             <Button size="small" onClick={() => void clearSelectedAiClassifications()}>忽略AI建议</Button>
           </>}
           <Button size="small" appearance="primary" icon={<DeleteRegular />} onClick={() => void bulkDelete()}>批量删除</Button>
           <Button size="small" appearance="subtle" onClick={clearSelection}>取消选择</Button>
         </div>
       </div>}
      {probeStatus && <div className="tg-resource-probe-status" role="status" aria-live="polite">{probeStatus}</div>}
      {refreshProgress && <div className="tg-resource-progress-bar" role="status" aria-live="polite">
        <div className="tg-resource-progress-text">
          <strong>批量探测中</strong>
          <span>{refreshProgress.done}/{refreshProgress.total}</span>
          <span>成功 {refreshProgress.success}</span>
          <span>失败 {refreshProgress.failed}</span>
          {refreshProgress.current && <span className="tg-resource-progress-current" title={refreshProgress.current}>当前：{refreshProgress.current}</span>}
        </div>
        <div className="tg-resource-progress-track"><div className="tg-resource-progress-fill" style={{ width: `${refreshProgress.total ? Math.min(100, Math.round((refreshProgress.done / refreshProgress.total) * 100)) : 0}%` }} /></div>
      </div>}
      {collectProgress && <div className="tg-resource-progress-bar" role="status" aria-live="polite">
        <div className="tg-resource-progress-text">
          <strong>批量采集中</strong>
          <span>{collectProgress.done}/{collectProgress.total}</span>
          <span>成功 {collectProgress.success}</span>
          <span>失败 {collectProgress.failed}</span>
          <span>新增 {collectProgress.inserted}</span>
          <span>已存在 {collectProgress.existing}</span>
          {collectProgress.current && <span className="tg-resource-progress-current" title={collectProgress.current}>当前：{collectProgress.current}</span>}
        </div>
        <div className="tg-resource-progress-track"><div className="tg-resource-progress-fill" style={{ width: `${collectProgress.total ? Math.min(100, Math.round((collectProgress.done / collectProgress.total) * 100)) : 0}%` }} /></div>
      </div>}
      <div className="table-grid-header tg-resource-row-layout">
        <span><Checkbox checked={pagedItems.length > 0 && pagedItems.every((item) => selectedIds.has(item.id)) ? true : (pagedItems.some((item) => selectedIds.has(item.id)) ? "mixed" : false)} onChange={() => togglePageSelectAll()} aria-label="全选当前页" /></span>
        <span>名称</span>
        <span>链接</span>
        <span>类型</span>
        <span>语言</span>
        <span>成员数</span>
        <span>分类</span>
        <span>群画像</span>
        <span>状态</span>
        <span>操作</span>
      </div>
      <div className="tg-resource-grid">
        {items.length === 0 && !loading && <div className="empty-state">没有找到符合条件的资源</div>}
        {pagedItems.map((item) => <div className={`table-grid-row tg-resource-row-layout${selectedIds.has(item.id) ? " is-selected" : ""}${refreshingIds.has(item.id) ? " is-refreshing" : ""}`} key={item.id}>
          <span><Checkbox checked={selectedIds.has(item.id)} onChange={() => toggleSelect(item.id)} aria-label="选择此行" /></span>
          <span className="tg-resource-cell-name tg-resource-cell-copyable" title={item.title || item.username || item.link}>{item.title || item.username || item.link}</span>
          <span className="tg-resource-cell-link tg-resource-cell-copyable" title={item.display_link || item.link}>{item.display_link || item.link}</span>
          <span className="tg-resource-cell-copyable">{renderKind(item.kind)}</span>
          <span className="tg-resource-cell-copyable">{item.language || "-"}</span>
          <span className="tg-resource-cell-copyable">{item.member_count ? item.member_count.toLocaleString() : "-"}</span>
          <span className="tg-resource-cell-copyable" title={item.ai_classification_reason || ""}>
            {item.ai_suggested_category_name ? (
              <Select 
                value={aiCategoryMapping.get(item.id) || item.ai_suggested_category_name}
                onChange={(_, data) => {
                  const newMapping = new Map(aiCategoryMapping);
                  newMapping.set(item.id, data.value);
                  setAiCategoryMapping(newMapping);
                }}
                size="small"
              >
                {categories.map((category) => (
                  <option key={category.id} value={category.name}>{category.name}</option>
                ))}
              </Select>
            ) : (
              item.category_name || "未分类"
            )}
          </span>
          <span className="tg-resource-cell-copyable" title={item.profile_summary || ""}>{item.profile_style || "-"}</span>
          <span className="tg-resource-status-cell">{refreshingIds.has(item.id) ? <span className="availability-pill refreshing">探测中…</span> : <>{renderAvailability(item.availability, item.slow_mode_seconds)}{item.channel_links_collected_at && <span className="availability-pill" title={`上次采集：${item.channel_links_collected_at}${item.channel_links_collect_error ? ` · 错误：${item.channel_links_collect_error}` : ` · 新增：${item.channel_links_collect_count || 0}`}`}>已采集</span>}</>}</span>
          <span className="row-actions">
            <Button size="small" appearance="subtle" icon={<ArrowSyncRegular />} title={refreshingIds.has(item.id) ? "探测中…" : "探测"} aria-label="探测" disabled={refreshingIds.has(item.id)} onClick={() => void refreshResource(item)} />
            {(item.kind === "channel" || !item.kind) && <Button size="small" appearance="subtle" title={collectingIds.has(item.id) ? "采集中…" : "采集群链接"} aria-label="采集群链接" disabled={collectingIds.has(item.id)} onClick={() => void collectChannelLinks(item)}>采集</Button>}
            <Button size="small" appearance="subtle" icon={<EditRegular />} title="编辑" aria-label="编辑" onClick={() => openEditResource(item)} />
            <Button size="small" appearance="subtle" icon={<DeleteRegular />} title="删除" aria-label="删除" onClick={() => void deleteResource(item)} />
          </span>
        </div>)}
      </div>
      {items.length > 0 && <div className="tg-resource-pagination">
        <span>共 {items.length} 条 · 第 {currentPage} / {totalPages} 页</span>
        <div className="tg-resource-pagination-actions">
          <Button size="small" disabled={currentPage <= 1} onClick={() => setPage(1)}>首页</Button>
          <Button size="small" disabled={currentPage <= 1} onClick={() => setPage((value) => Math.max(1, value - 1))}>上一页</Button>
          <Button size="small" disabled={currentPage >= totalPages} onClick={() => setPage((value) => Math.min(totalPages, value + 1))}>下一页</Button>
          <Button size="small" disabled={currentPage >= totalPages} onClick={() => setPage(totalPages)}>末页</Button>
        </div>
      </div>}
    </section>
    <Dialog open={resourceDialogOpen}><DialogSurface><DialogBody><DialogTitle>{editingResourceId ? "编辑群/频道" : "添加群/频道"}</DialogTitle><DialogContent><div className="tg-resource-form"><Field label="链接 *" validationMessage="必填，例如 @username / t.me/xxx / 邀请链接"><Input value={resourceDraft.link} onChange={(_, data) => setResourceDraft({ ...resourceDraft, link: data.value })} /></Field><Field label="名称"><Input value={resourceDraft.title} onChange={(_, data) => setResourceDraft({ ...resourceDraft, title: data.value })} /></Field><div className="tg-resource-form-row"><Field label="类型"><Select value={resourceDraft.kind} onChange={(_, data) => setResourceDraft({ ...resourceDraft, kind: data.value as TgResourceDraft["kind"] })}><option value="group">群</option><option value="channel">频道</option><option value="other">其它</option><option value="">未知</option></Select></Field><Field label="语言"><Input value={resourceDraft.language} onChange={(_, data) => setResourceDraft({ ...resourceDraft, language: data.value })} placeholder="zh / en / ru" /></Field></div><Field label="分类"><Select value={resourceDraft.category_id} onChange={(_, data) => setResourceDraft({ ...resourceDraft, category_id: data.value })}><option value="">未分类</option>{categories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}</Select></Field></div></DialogContent><DialogActions><Button onClick={() => setResourceDialogOpen(false)}>取消</Button><Button appearance="primary" onClick={() => void saveResource()}>保存</Button></DialogActions></DialogBody></DialogSurface></Dialog>
    <Dialog open={categoryDialogOpen}><DialogSurface className="tg-category-dialog"><DialogBody><DialogTitle>分类管理</DialogTitle><DialogContent><div className="tg-category-manager"><section className="tg-category-editor"><div className="tg-category-editor-row"><Field label="分类名称" className="tg-category-field-name"><Input value={categoryDraft.name} onChange={(_, data) => setCategoryDraft({ ...categoryDraft, name: data.value })} /></Field><Field label="排序" className="tg-category-field-sort"><Input type="number" min={0} step={1} value={categoryDraft.sort_order} onChange={(_, data) => setCategoryDraft({ ...categoryDraft, sort_order: data.value })} /></Field><div className="tg-category-editor-actions"><Button appearance="primary" onClick={() => void saveCategory()}>{editingCategoryId ? "保存" : "新增"}</Button>{editingCategoryId && <Button onClick={openAddCategory}>取消</Button>}</div></div></section><section className="tg-category-list"><div className="table-grid-header tg-category-row"><span>分类</span><span>排序</span><span>操作</span></div>{categories.length === 0 && <div className="empty-state compact">暂无分类</div>}{categories.map((category) => {
      const isSystem = Boolean(category.is_system);
      return <div className={`table-grid-row tg-category-row${isSystem ? " is-system" : ""}`} key={category.id}>
        <span className="tg-category-name">{isSystem && <LockClosedRegular className="tg-category-system-icon" aria-label="系统分类" />}{category.name}{isSystem && <span className="tg-category-system-tag">系统</span>}</span>
        <span>{category.sort_order}</span>
        <span className="row-actions">{isSystem ? <span className="tg-category-system-hint" title="系统分类不可编辑或删除">受保护</span> : <>
          <Button size="small" appearance="subtle" icon={<EditRegular />} title="编辑" aria-label="编辑" onClick={() => openEditCategory(category)} />
          <Button size="small" appearance="subtle" icon={<DeleteRegular />} title="删除" aria-label="删除" onClick={() => void deleteCategory(category)} />
        </>}</span>
      </div>;
    })}</section></div></DialogContent><DialogActions><Button onClick={() => setCategoryDialogOpen(false)} icon={<DismissRegular />}>关闭</Button></DialogActions></DialogBody></DialogSurface></Dialog>
    <Dialog open={importDialogOpen}><DialogSurface className="tg-import-dialog"><DialogBody><DialogTitle>批量导入</DialogTitle><DialogContent><TabList selectedValue={importMode} onTabSelect={(_, data) => { setImportMode(data.value as typeof importMode); setImportPreview([]); setImportMessage(null); }}><Tab value="text">纯文本</Tab><Tab value="csv">CSV</Tab><Tab value="json">JSON</Tab></TabList><div className="tg-resource-form import-form"><Textarea rows={8} value={importText} onChange={(_, data) => { setImportText(data.value); setImportMessage(null); }} placeholder={importPlaceholder(importMode)} /><div className="tg-resource-form-row"><Field label="冲突策略"><Select value={onConflict} onChange={(_, data) => setOnConflict(data.value)}><option value="skip">跳过已存在</option><option value="overwrite">覆盖已存在</option><option value="fill_empty">仅补空字段</option></Select></Field><Field label="默认分类（可选）"><Select value={importDefaultCategory} onChange={(_, data) => setImportDefaultCategory(data.value)}><option value="">不指定</option>{categories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}</Select></Field></div><div className="tg-import-actions"><Button onClick={() => void previewImport()}>解析预览</Button><Button appearance="primary" onClick={() => void commitImport()}>确认导入</Button><Button onClick={() => { setImportDialogOpen(false); setImportMessage(null); }}>关闭</Button></div>{importMessage && <div className={`tg-import-banner tg-import-banner-${importMessage.tone}`} role={importMessage.tone === "error" ? "alert" : "status"}>{importMessage.text}</div>}{importPreview.length > 0 && <div className="import-preview"><strong>预览 {importPreview.length} 条</strong>{importPreview.slice(0, 80).map((item, index) => <div key={`${item.link}-${index}`}><span>{item.display_link || item.link}</span><span>{item.title || "-"}</span><span>{item.language || "-"}</span><span>{renderKind(item.kind)}</span><span>{item.status}</span></div>)}</div>}</div></DialogContent></DialogBody></DialogSurface></Dialog>
    <Dialog open={bulkCategoryDialogOpen}><DialogSurface className="tg-bulk-category-dialog"><DialogBody><DialogTitle>批量变更分类</DialogTitle><DialogContent><div className="tg-resource-form"><p>将选中的 {selectedIds.size} 条资源移动到下面的分类。</p><Field label="目标分类"><Select value={bulkCategoryTarget} onChange={(_, data) => setBulkCategoryTarget(data.value)}><option value="">未分类</option>{categories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}</Select></Field></div></DialogContent><DialogActions><Button onClick={() => setBulkCategoryDialogOpen(false)}>取消</Button><Button appearance="primary" onClick={() => void bulkChangeCategory()}>确认变更</Button></DialogActions></DialogBody></DialogSurface></Dialog>
  </div>;
}

function renderKind(kind: string) {
  if (kind === "channel") return "频道";
  if (kind === "other") return "其它";
  if (!kind) return "未知";
  return "群";
}

function availabilityFromPermission(status?: string) {
  if (status === "can_send") return "can_send";
  if (status === "muted") return "muted";
  if (status === "channel") return "read_only";
  return "accessible";
}

function formatPermissionSuffix(status?: string, slowModeSeconds?: number) {
  if (status === "can_send") return slowModeSeconds ? `，可发言，慢速 ${slowModeSeconds}s` : "，可发言";
  if (status === "muted") return "，禁言";
  if (status === "channel") return "，只读";
  return "";
}

function renderAvailability(value: string, slowModeSeconds?: number) {
  const label = value === "can_send" ? (slowModeSeconds ? `可发言 ${slowModeSeconds}s` : "可发言")
    : value === "muted" ? "禁言"
    : value === "read_only" ? "只读"
    : value === "paid_only" ? "付费群"
    : value === "accessible" ? "可访问"
    : value === "not_found" ? "不可访问"
    : value === "invalid" ? "链接错误"
    : value || "未知";
  return <span className={`availability-pill ${value || "unknown"}`}>{label}</span>;
}

function importPlaceholder(mode: string) {
  if (mode === "csv") return "link,title,language,kind\n@durov,Pavel News,en,channel\nt.me/example,示例群,zh,group";
  if (mode === "json") return '[{"link":"@durov","title":"Pavel News","language":"en","kind":"channel","category_name":"资讯"}]';
  return "@durov\nt.me/example\nt.me/+AbCdEf123";
}

function downloadJsonInBrowser(filename: string, content: string) {
  const blob = new Blob([content], { type: "application/json;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}
