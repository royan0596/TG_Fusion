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
  Dropdown,
  Field,
  Input,
  Option,
  Select,
  Tab,
  TabList,
  Textarea,
} from "@fluentui/react-components";
import {
  ArrowSyncRegular,
  EditRegular,
  DeleteRegular,
  DismissRegular,
  LockClosedRegular,
} from "@fluentui/react-icons";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { save } from "@tauri-apps/plugin-dialog";
import { useI18n } from "./i18n";
import { AssetListManager } from "./asset-list-manager";
import { GroupPolicyButton } from "./shared-group-policies";
import type {
  TgResource,
  TgResourceCategory,
  TgResourceDraft,
  TgResourceImportItem,
} from "./tg-resource-types";

type AccountOption = {
  id: number;
  phone: string;
  display_name: string;
  status: string;
};
type FeedbackTone = "success" | "error";
type CategoryDraft = { name: string; sort_order: string };

const EMPTY_RESOURCE_DRAFT: TgResourceDraft = {
  link: "",
  title: "",
  language: "",
  kind: "group",
  tag_ids: [],
};
const EMPTY_CATEGORY_DRAFT: CategoryDraft = { name: "", sort_order: "0" };
const isGroup = (item: TgResource) => ["group", "supergroup", "gigagroup"].includes(item.kind);

export function TgResourcesView({
  apiBase,
  accounts,
  onShowFeedback,
}: {
  apiBase: string;
  accounts: AccountOption[];
  onShowFeedback: (tone: FeedbackTone, text: string) => void;
}) {
  const { t } = useI18n();
  const [items, setItems] = useState<TgResource[]>([]);
  const [categories, setCategories] = useState<TgResourceCategory[]>([]);
  const [loading, setLoading] = useState(false);
  const [search, setSearch] = useState("");
  const [kindFilter, setKindFilter] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [appliedKindFilter, setAppliedKindFilter] = useState("");
  const [tagFilter, setTagFilter] = useState<string[]>([]);
  const [showUntagged, setShowUntagged] = useState(false);
  const [availabilityFilter, setAvailabilityFilter] = useState("");
  const [appliedAvailabilityFilter, setAppliedAvailabilityFilter] =
    useState("");
  const [resourceDialogOpen, setResourceDialogOpen] = useState(false);
  const [resourceDraft, setResourceDraft] =
    useState<TgResourceDraft>(EMPTY_RESOURCE_DRAFT);
  const [editingResourceId, setEditingResourceId] = useState<number | null>(
    null,
  );
  const [categoryDialogOpen, setCategoryDialogOpen] = useState(false);
  const [categoryDraft, setCategoryDraft] =
    useState<CategoryDraft>(EMPTY_CATEGORY_DRAFT);
  const [editingCategoryId, setEditingCategoryId] = useState<number | null>(
    null,
  );
  const [importDialogOpen, setImportDialogOpen] = useState(false);
  const [importMode, setImportMode] = useState<"text" | "csv" | "json">("text");
  const [importText, setImportText] = useState("");
  const [importPreview, setImportPreview] = useState<TgResourceImportItem[]>(
    [],
  );
  const [importMessage, setImportMessage] = useState<{
    tone: FeedbackTone;
    text: string;
  } | null>(null);
  const [onConflict, setOnConflict] = useState("skip");
  const [importDefaultTags, setImportDefaultTags] = useState<string[]>([]);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [bulkAddTagsDialogOpen, setBulkAddTagsDialogOpen] = useState(false);
  const [bulkAddTagsTarget, setBulkAddTagsTarget] = useState<string[]>([]);
  const [bulkRemoveTagsDialogOpen, setBulkRemoveTagsDialogOpen] = useState(false);
  const [bulkRemoveTagsTarget, setBulkRemoveTagsTarget] = useState<string[]>([]);
  const [page, setPage] = useState(1);
  const [refreshingIds, setRefreshingIds] = useState<Set<number>>(new Set());
  const [collectingIds, setCollectingIds] = useState<Set<number>>(new Set());
  const [refreshProgress, setRefreshProgress] = useState<{
    total: number;
    done: number;
    success: number;
    failed: number;
    current: string;
  } | null>(null);
  const [collectProgress, setCollectProgress] = useState<{
    total: number;
    done: number;
    success: number;
    failed: number;
    inserted: number;
    existing: number;
    current: string;
  } | null>(null);
  const [probeStatus, setProbeStatus] = useState("");
  const [aiClassifying, setAiClassifying] = useState(false);
  const [aiApplying, setAiApplying] = useState(false);
  const [aiCategoryMapping, setAiCategoryMapping] = useState<
    Map<number, string>
  >(new Map());
  const PAGE_SIZE = 30;

  const stats = useMemo(
    () => ({
      total: items.length,
      groups: items.filter(isGroup).length,
      channels: items.filter((item) => item.kind === "channel").length,
      accessible: items.filter((item) => item.availability === "accessible")
        .length,
    }),
    [items],
  );
  const totalPages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const pagedItems = useMemo(
    () => items.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE),
    [items, currentPage],
  );
  const selectedAiSuggestionCount = useMemo(
    () =>
      items.filter(
        (item) =>
          selectedIds.has(item.id) &&
          (item.ai_suggested_category_name || "").trim(),
      ).length,
    [items, selectedIds],
  );
  const selectedResourceIds = useMemo(
    () => items.filter((item) => isGroup(item) && selectedIds.has(item.id)).map((item) => item.id),
    [items, selectedIds],
  );
  const pageStart = items.length === 0 ? 0 : (currentPage - 1) * PAGE_SIZE + 1;
  const pageEnd = Math.min(items.length, currentPage * PAGE_SIZE);
  const importDefaultTagSet = useMemo(
    () => new Set(importDefaultTags),
    [importDefaultTags],
  );
  const selectedImportTags = useMemo(
    () => categories.filter((category) => importDefaultTagSet.has(String(category.id))),
    [categories, importDefaultTagSet],
  );
  const selectedImportTagNames = selectedImportTags.map((category) => category.name);

  async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
    const headers = new Headers(init?.headers);
    if (init?.body && !headers.has("content-type"))
      headers.set("content-type", "application/json");
    const response = await fetch(
      `${apiBase}${path}`,
      init ? { ...init, headers } : undefined,
    );
    if (!response.ok)
      throw new Error((await response.text()) || `Request failed ${path}`);
    return (await response.json()) as T;
  }

  function preserveResourceOrder(
    nextItems: TgResource[],
    previousItems: TgResource[],
  ) {
    const orderById = new Map(
      previousItems.map((item, index) => [item.id, index]),
    );
    return [...nextItems].sort((left, right) => {
      const leftOrder = orderById.get(left.id);
      const rightOrder = orderById.get(right.id);
      if (leftOrder !== undefined && rightOrder !== undefined)
        return leftOrder - rightOrder;
      if (leftOrder !== undefined) return -1;
      if (rightOrder !== undefined) return 1;
      return 0;
    });
  }

  async function loadAll(preserveOrder = false, showLoading = true) {
    if (showLoading) setLoading(true);
    try {
      const params = new URLSearchParams();
      if (appliedSearch.trim()) params.set("search", appliedSearch.trim());
      if (appliedKindFilter) params.set("kind", appliedKindFilter);
      if (tagFilter.length > 0) params.set("tag_ids", tagFilter.join(","));
      if (showUntagged) params.set("untagged", "1");
      if (appliedAvailabilityFilter)
        params.set("availability", appliedAvailabilityFilter);
      const [resourceData, categoryData] = await Promise.all([
        requestJson<{ items: TgResource[] }>(
          `/api/tg-resources${params.toString() ? `?${params.toString()}` : ""}`,
        ),
        requestJson<{ items: TgResourceCategory[] }>(
          "/api/tg-resource-categories",
        ),
      ]);
      if (preserveOrder) {
        setItems((prev) => preserveResourceOrder(resourceData.items, prev));
      } else {
        setItems(resourceData.items);
      }
      setCategories(categoryData.items);
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("tgResources.loadFailed"),
      );
    } finally {
      if (showLoading) setLoading(false);
    }
  }

  useEffect(() => {
    void loadAll();
  }, [
    appliedSearch,
    appliedKindFilter,
    appliedAvailabilityFilter,
    tagFilter,
    showUntagged,
  ]);

  useEffect(() => {
    setSelectedIds((prev) => {
      if (prev.size === 0) return prev;
      const ids = new Set(items.map((item) => item.id));
      const next = new Set<number>();
      for (const id of prev) if (ids.has(id)) next.add(id);
      return next.size === prev.size ? prev : next;
    });
    // Keep the current page after probing refreshes the item list.
  }, [items]);

  function openAddResource() {
    setEditingResourceId(null);
    setResourceDraft(EMPTY_RESOURCE_DRAFT);
    setResourceDialogOpen(true);
  }

  function applyFilters() {
    const nextSearch = search;
    const nextKindFilter = kindFilter;
    const nextAvailabilityFilter = availabilityFilter;
    const filtersUnchanged =
      nextSearch === appliedSearch &&
      nextKindFilter === appliedKindFilter &&
      nextAvailabilityFilter === appliedAvailabilityFilter;

    setAppliedSearch(nextSearch);
    setAppliedKindFilter(nextKindFilter);
    setAppliedAvailabilityFilter(nextAvailabilityFilter);

    if (filtersUnchanged) void loadAll();
  }

  function openEditResource(item: TgResource) {
    setEditingResourceId(item.id);
    setResourceDraft({
      link: item.display_link || item.link,
      title: item.title || "",
      language: item.language || "",
      kind:
        item.kind === "channel" || item.kind === "other" ? item.kind : "group",
      tag_ids: item.tag_ids ? item.tag_ids.map(String) : [],
    });
    setResourceDialogOpen(true);
  }

  async function saveResource() {
    if (!resourceDraft.link.trim()) {
      onShowFeedback("error", t("tgResources.linkRequired"));
      return;
    }
    const payload = {
      ...resourceDraft,
      tag_ids: resourceDraft.tag_ids.map(Number),
      tags: [],
      note: "",
    };
    try {
      const result = await requestJson<{ ok: boolean; message?: string }>(
        editingResourceId
          ? `/api/tg-resources/${editingResourceId}`
          : "/api/tg-resources",
        {
          method: editingResourceId ? "PUT" : "POST",
          body: JSON.stringify(payload),
        },
      );
      if (!result.ok)
        throw new Error(result.message || t("tgResources.saveFailed"));
      setResourceDialogOpen(false);
      await loadAll();
      onShowFeedback("success", t("tgResources.saved"));
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("tgResources.saveFailed"),
      );
    }
  }

  async function deleteResource(item: TgResource) {
    if (
      !window.confirm(
        t("tgResources.confirmDelete", {
          name: item.title || item.display_link || item.link,
        }),
      )
    )
      return;
    await requestJson(`/api/tg-resources/${item.id}`, { method: "DELETE" });
    await loadAll();
    onShowFeedback("success", t("tgResources.deletedKeepTasks"));
  }

  type RefreshApiResult = {
    ok: boolean;
    message?: string;
    source?: string;
    item?: Partial<TgResource> & {
      group_name?: string;
      member_count?: number;
      title?: string;
      send_permission_status?: string;
      send_permission_reason?: string;
    };
  };
  type CollectApiResult = {
    ok: boolean;
    message?: string;
    already_collected?: boolean;
    total?: number;
    processed?: number;
    failed?: number;
    candidates?: number;
    confirmed_groups?: number;
    inserted?: number;
    skipped_existing?: number;
    skipped_non_group?: number;
  };

  function applyRefreshedItem(id: number, patch: Partial<TgResource>) {
    setItems((prev) =>
      prev.map((row) => (row.id === id ? { ...row, ...patch } : row)),
    );
  }

  function buildRefreshPatch(item: RefreshApiResult["item"]) {
    const kind = item?.kind;
    const patch: Partial<TgResource> = {
      availability: normalizeRefreshedAvailability(
        item?.availability,
        item?.send_permission_status,
        kind,
      ),
    };
    if (typeof item?.member_count === "number")
      patch.member_count = item.member_count;
    if (item?.title) patch.title = item.title;
    if (kind !== undefined) patch.kind = kind;
    if (typeof item?.can_send_messages === "boolean")
      patch.can_send_messages = item.can_send_messages;
    if (typeof item?.slow_mode_seconds === "number")
      patch.slow_mode_seconds = item.slow_mode_seconds;
    return patch;
  }

  async function refreshResource(item: TgResource) {
    if (refreshingIds.has(item.id)) return;
    setRefreshingIds((prev) => {
      const next = new Set(prev);
      next.add(item.id);
      return next;
    });
    setProbeStatus(
      t("tgResources.probeStarting", {
        name: item.title || item.display_link || item.link,
      }),
    );
    try {
      const result = await requestJson<RefreshApiResult>(
        `/api/tg-resources/${item.id}/refresh`,
        { method: "POST", body: JSON.stringify({}) },
      );
      if (!result.ok) throw new Error(result.message || t("tgResources.probe"));
      applyRefreshedItem(item.id, buildRefreshPatch(result.item));
      const memberPart = result.item?.member_count
        ? t("tgResources.probeMembers", {
            count: result.item.member_count.toLocaleString(),
          })
        : "";
      const kindPart = result.item?.kind
        ? t("tgResources.probeKind", { kind: renderKind(result.item.kind, t) })
        : "";
      const permissionPart = formatPermissionSuffix(
        result.item?.send_permission_status,
        result.item?.slow_mode_seconds,
        t,
      );
      const sourcePart =
        result.source === "telegram_account"
          ? t("tgResources.probeByAccount")
          : result.source === "public_preview"
            ? t("tgResources.probeByPreview")
            : "";
      const message = t("tgResources.probeDone", {
        name:
          result.item?.title ||
          result.item?.group_name ||
          item.title ||
          item.display_link ||
          item.link,
        kind: kindPart,
        members: memberPart,
        permission: permissionPart,
        source: sourcePart,
      });
      setProbeStatus(message);
      onShowFeedback("success", message);
    } catch (exc) {
      applyRefreshedItem(item.id, { availability: "not_found" });
      const message = t("tgResources.probeFailed", {
        link: item.display_link || item.link,
        error: exc instanceof Error ? exc.message : String(exc),
      });
      setProbeStatus(message);
      onShowFeedback("error", message);
    } finally {
      setRefreshingIds((prev) => {
        const next = new Set(prev);
        next.delete(item.id);
        return next;
      });
    }
  }

  async function collectChannelLinks(item: TgResource) {
    if (collectingIds.has(item.id)) return;
    const force =
      Boolean(item.channel_links_collected_at) &&
      window.confirm(t("tgResources.collectAgainConfirm"));
    if (item.channel_links_collected_at && !force) return;
    setCollectingIds((prev) => {
      const next = new Set(prev);
      next.add(item.id);
      return next;
    });
    setProbeStatus(
      t("tgResources.collectStarting", {
        name: item.title || item.display_link || item.link,
      }),
    );
    try {
      const result = await requestJson<CollectApiResult>(
        `/api/tg-resources/${item.id}/collect-preview-group-links`,
        { method: "POST", body: JSON.stringify({ force }) },
      );
      if (!result.ok)
        throw new Error(result.message || t("tgResources.collectFailedShort"));
      await loadAll(true);
      const message = result.already_collected
        ? t("tgResources.alreadyCollected")
        : t("tgResources.collectDone", {
            candidates: result.candidates || 0,
            groups: result.confirmed_groups || 0,
            inserted: result.inserted || 0,
            existing: result.skipped_existing || 0,
          });
      setProbeStatus(message);
      onShowFeedback("success", message);
    } catch (exc) {
      const message = t("tgResources.collectFailed", {
        link: item.display_link || item.link,
        error: exc instanceof Error ? exc.message : String(exc),
      });
      setProbeStatus(message);
      onShowFeedback("error", message);
    } finally {
      setCollectingIds((prev) => {
        const next = new Set(prev);
        next.delete(item.id);
        return next;
      });
    }
  }

  async function bulkCollectChannelLinks() {
    if (collectProgress) return;
    const targets = items.filter(
      (item) =>
        selectedIds.has(item.id) && (item.kind === "channel" || !item.kind),
    );
    if (targets.length === 0) {
      onShowFeedback("error", t("tgResources.chooseChannelResources"));
      return;
    }
    const collectedCount = targets.filter(
      (item) => item.channel_links_collected_at,
    ).length;
    const force =
      collectedCount > 0 &&
      window.confirm(
        t("tgResources.bulkCollectAgainConfirm", { count: collectedCount }),
      );
    const ids = (
      force
        ? targets
        : targets.filter((item) => !item.channel_links_collected_at)
    ).map((item) => item.id);
    if (ids.length === 0) return;
    const runTargets = targets.filter((item) => ids.includes(item.id));
    const total = runTargets.length;
    setProbeStatus(t("tgResources.bulkCollectStarting", { count: total }));
    setCollectProgress({
      total,
      done: 0,
      success: 0,
      failed: 0,
      inserted: 0,
      existing: 0,
      current: runTargets[0]?.display_link || runTargets[0]?.link || "",
    });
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
        setCollectingIds((prev) => {
          const next = new Set(prev);
          next.add(row.id);
          return next;
        });
        setCollectProgress((prev) =>
          prev ? { ...prev, current: row.display_link || row.link } : prev,
        );
        try {
          const result = await requestJson<CollectApiResult>(
            `/api/tg-resources/${row.id}/collect-preview-group-links`,
            { method: "POST", body: JSON.stringify({ force }) },
          );
          if (!result.ok)
            throw new Error(
              result.message || t("tgResources.collectFailedShort"),
            );
          success += 1;
          inserted += Number(result.inserted || 0);
          existing += Number(result.skipped_existing || 0);
        } catch (exc) {
          failed += 1;
          setProbeStatus(
            t("tgResources.collectFailed", {
              link: row.display_link || row.link,
              error: exc instanceof Error ? exc.message : String(exc),
            }),
          );
        } finally {
          setCollectingIds((prev) => {
            const next = new Set(prev);
            next.delete(row.id);
            return next;
          });
          setCollectProgress((prev) =>
            prev
              ? {
                  ...prev,
                  done: prev.done + 1,
                  success,
                  failed,
                  inserted,
                  existing,
                }
              : prev,
          );
          await loadAll(true, false);
        }
      }
    }

    try {
      await Promise.all(
        Array.from({ length: Math.min(CONCURRENCY, total) }, () => worker()),
      );
      await loadAll(true, false);
      clearSelection();
      const message = t("tgResources.bulkCollectDone", {
        processed: success + failed,
        inserted,
        existing,
        failed,
      });
      setProbeStatus(message);
      onShowFeedback(failed ? "error" : "success", message);
    } catch (exc) {
      const message =
        exc instanceof Error ? exc.message : t("tgResources.bulkCollectFailed");
      setProbeStatus(message);
      onShowFeedback("error", message);
    } finally {
      setCollectProgress(null);
    }
  }

  async function bulkRefresh() {
    if (refreshProgress) return;
    // Probe selected rows that still exist in the current list.
    const idSet = new Set(selectedIds);
    const targets = items.filter((row) => idSet.has(row.id));
    if (targets.length === 0) return;
    const total = targets.length;
    setProbeStatus(t("tgResources.bulkProbeStarting", { count: total }));
    setRefreshProgress({
      total,
      done: 0,
      success: 0,
      failed: 0,
      current: targets[0]?.display_link || targets[0]?.link || "",
    });
    let cursor = 0;
    let success = 0;
    let failed = 0;
    const CONCURRENCY = 3;

    async function worker() {
      while (true) {
        const index = cursor++;
        if (index >= total) return;
        const row = targets[index];
        setRefreshingIds((prev) => {
          const next = new Set(prev);
          next.add(row.id);
          return next;
        });
        setRefreshProgress((prev) =>
          prev ? { ...prev, current: row.display_link || row.link } : prev,
        );
        try {
          const result = await requestJson<RefreshApiResult>(
            `/api/tg-resources/${row.id}/refresh`,
            { method: "POST", body: JSON.stringify({}) },
          );
          if (!result.ok)
            throw new Error(
              result.message || t("tgResources.probeFailedShort"),
            );
          applyRefreshedItem(row.id, buildRefreshPatch(result.item));
          success += 1;
        } catch (exc) {
          applyRefreshedItem(row.id, { availability: "not_found" });
          failed += 1;
          // Only show failures to avoid flooding toasts.
          setProbeStatus(
            t("tgResources.probeFailed", {
              link: row.display_link || row.link,
              error: exc instanceof Error ? exc.message : String(exc),
            }),
          );
        } finally {
          setRefreshingIds((prev) => {
            const next = new Set(prev);
            next.delete(row.id);
            return next;
          });
          setRefreshProgress((prev) =>
            prev ? { ...prev, done: prev.done + 1, success, failed } : prev,
          );
          await loadAll(true, false);
        }
      }
    }

    try {
      await Promise.all(
        Array.from({ length: Math.min(CONCURRENCY, total) }, () => worker()),
      );
      await loadAll(true, false);
      clearSelection();
      const message = t("tgResources.bulkProbeDone", { success, failed });
      setProbeStatus(message);
      onShowFeedback(failed === 0 ? "success" : "error", message);
    } finally {
      setRefreshProgress(null);
    }
  }

  function toggleSelect(id: number) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function togglePageSelectAll() {
    setSelectedIds((prev) => {
      const pageIds = pagedItems.map((item) => item.id);
      const allSelected =
        pageIds.length > 0 && pageIds.every((id) => prev.has(id));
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
    if (
      !window.confirm(t("tgResources.confirmBulkDelete", { count: ids.length }))
    )
      return;
    try {
      const result = await requestJson<{
        ok: boolean;
        deleted?: number;
        message?: string;
      }>("/api/tg-resources/bulk-delete", {
        method: "POST",
        body: JSON.stringify({ resource_ids: ids }),
      });
      if (!result.ok)
        throw new Error(result.message || t("tgResources.bulkDeleteFailed"));
      clearSelection();
      await loadAll();
      onShowFeedback(
        "success",
        t("tgResources.bulkDeleted", { count: result.deleted || ids.length }),
      );
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("tgResources.bulkDeleteFailed"),
      );
    }
  }

  async function bulkClearProfiles() {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) return;
    const selectedLinks = items
      .filter((item) => selectedIds.has(item.id))
      .map((item) => item.link);
    if (selectedLinks.length === 0) return;
    if (
      !window.confirm(
        t("tgResources.confirmClearProfiles", { count: selectedLinks.length }),
      )
    )
      return;
    try {
      const result = await requestJson<{
        ok: boolean;
        cleared?: number;
        message?: string;
      }>("/api/tg-resources/clear-profiles", {
        method: "POST",
        body: JSON.stringify({ group_links: selectedLinks }),
      });
      if (!result.ok)
        throw new Error(result.message || t("tgResources.clearProfilesFailed"));
      clearSelection();
      await loadAll();
      onShowFeedback(
        "success",
        t("tgResources.profilesCleared", {
          count: result.cleared || selectedLinks.length,
        }),
      );
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error
          ? exc.message
          : t("tgResources.clearProfilesFailed"),
      );
    }
  }

  function openBulkAddTags() {
    if (selectedIds.size === 0) return;
    setBulkAddTagsTarget([]);
    setBulkAddTagsDialogOpen(true);
  }

  async function bulkAddTags() {
    const ids = Array.from(selectedIds);
    if (ids.length === 0 || bulkAddTagsTarget.length === 0) return;
    try {
      const result = await requestJson<{
        ok: boolean;
        updated?: number;
        message?: string;
      }>("/api/tg-resources/bulk-add-tags", {
        method: "POST",
        body: JSON.stringify({
          resource_ids: ids,
          tag_ids: bulkAddTagsTarget.map(Number),
        }),
      });
      if (!result.ok)
        throw new Error(result.message || t("tgResources.bulkAddTagsFailed"));
      setBulkAddTagsDialogOpen(false);
      clearSelection();
      await loadAll();
      onShowFeedback(
        "success",
        t("tgResources.bulkTagsAdded", { count: result.updated || ids.length }),
      );
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("tgResources.bulkAddTagsFailed"),
      );
    }
  }

  function openBulkRemoveTags() {
    if (selectedIds.size === 0) return;
    setBulkRemoveTagsTarget([]);
    setBulkRemoveTagsDialogOpen(true);
  }

  async function bulkRemoveTags() {
    const ids = Array.from(selectedIds);
    if (ids.length === 0 || bulkRemoveTagsTarget.length === 0) return;
    
    // Check if any system tags are selected
    const systemTagIds = categories
      .filter(cat => cat.source_type === 'system')
      .map(cat => cat.id);
    const hasSystemTags = bulkRemoveTagsTarget.some(tagId => 
      systemTagIds.includes(Number(tagId))
    );
    
    if (hasSystemTags) {
      onShowFeedback("error", t("tgResources.cannotRemoveSystemTags"));
      return;
    }
    
    try {
      const result = await requestJson<{
        ok: boolean;
        updated?: number;
        message?: string;
      }>("/api/tg-resources/bulk-remove-tags", {
        method: "POST",
        body: JSON.stringify({
          resource_ids: ids,
          tag_ids: bulkRemoveTagsTarget.map(Number),
        }),
      });
      if (!result.ok)
        throw new Error(result.message || t("tgResources.bulkRemoveTagsFailed"));
      setBulkRemoveTagsDialogOpen(false);
      clearSelection();
      await loadAll();
      onShowFeedback(
        "success",
        t("tgResources.bulkTagsRemoved", { count: result.updated || ids.length }),
      );
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("tgResources.bulkRemoveTagsFailed"),
      );
    }
  }

  function openAddCategory() {
    setEditingCategoryId(null);
    setCategoryDraft(EMPTY_CATEGORY_DRAFT);
  }

  function openEditCategory(category: TgResourceCategory) {
    setEditingCategoryId(category.id);
    setCategoryDraft({
      name: category.name,
      sort_order: String(category.sort_order || 0),
    });
  }

  async function saveCategory() {
    if (!categoryDraft.name.trim()) {
      onShowFeedback("error", t("tgResources.categoryNameRequired"));
      return;
    }
    const payload = {
      name: categoryDraft.name.trim(),
      color: "#0F6CBD",
      sort_order: Number(categoryDraft.sort_order) || 0,
      note: "",
    };
    const result = await requestJson<{ ok: boolean; message?: string }>(
      editingCategoryId
        ? `/api/tg-resource-categories/${editingCategoryId}`
        : "/api/tg-resource-categories",
      {
        method: editingCategoryId ? "PUT" : "POST",
        body: JSON.stringify(payload),
      },
    );
    if (!result.ok) throw new Error(result.message || t("tgResources.categorySaveFailed"));
    openAddCategory();
    await loadAll();
    onShowFeedback("success", t("tgResources.categorySaved"));
  }

  async function deleteCategory(category: TgResourceCategory) {
    if (
      !window.confirm(
        t("tgResources.confirmDeleteCategory", { name: category.name }),
      )
    )
      return;
    const result = await requestJson<{ ok: boolean; message?: string }>(
      `/api/tg-resource-categories/${category.id}`,
      { method: "DELETE" },
    );
    if (!result.ok) throw new Error(result.message || t("tgResources.categoryDeleteFailed"));
    if (editingCategoryId === category.id) openAddCategory();
    await loadAll();
    onShowFeedback("success", t("tgResources.categoryDeleted"));
  }

  async function previewImport() {
    setImportMessage(null);
    try {
      const result = await requestJson<{
        ok: boolean;
        items: TgResourceImportItem[];
        message?: string;
      }>("/api/tg-resources/bulk-import", {
        method: "POST",
        body: JSON.stringify({
          format: importMode,
          payload: importText,
          on_conflict: onConflict,
          default_tag_ids: importDefaultTags.map(Number),
          commit: false,
        }),
      });
      if (!result.ok) throw new Error(result.message || t("tgResources.parseFailed"));
      const parsed = result.items || [];
      setImportPreview(parsed);
      const text =
        parsed.length === 0
          ? t("tgResources.importParsedEmpty")
          : t("tgResources.importParsedCount", { count: parsed.length });
      setImportMessage({
        tone: parsed.length === 0 ? "error" : "success",
        text,
      });
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : t("tgResources.parseFailed");
      setImportMessage({ tone: "error", text });
      onShowFeedback("error", text);
    }
  }

  async function commitImport() {
    setImportMessage(null);
    try {
      const result = await requestJson<{
        ok: boolean;
        inserted?: number;
        updated?: number;
        skipped?: number;
        message?: string;
      }>("/api/tg-resources/bulk-import", {
        method: "POST",
        body: JSON.stringify({
          format: importMode,
          payload: importText,
          on_conflict: onConflict,
          default_tag_ids: importDefaultTags.map(Number),
          commit: true,
        }),
      });
      if (!result.ok) throw new Error(result.message || t("tgResources.importFailed"));
      setImportDialogOpen(false);
      setImportPreview([]);
      setImportText("");
      setImportDefaultTags([]);
      await loadAll();
      onShowFeedback(
        "success",
        t("tgResources.importDone", { inserted: result.inserted || 0, updated: result.updated || 0, skipped: result.skipped || 0 }),
      );
    } catch (exc) {
      const text = exc instanceof Error ? exc.message : t("tgResources.importFailed");
      setImportMessage({ tone: "error", text });
      onShowFeedback("error", text);
    }
  }

  async function exportResources(scope: "current" | "selected") {
    try {
      const selectedIdSet = new Set(selectedIds);
      const [resourceData, categoryData] =
        scope === "selected"
          ? [
              { items: items.filter((item) => selectedIdSet.has(item.id)) },
              { items: categories },
            ]
          : [{ items }, { items: categories }];
      const exportItems = resourceData.items || [];
      if (exportItems.length === 0) {
        onShowFeedback(
          "error",
          scope === "selected"
            ? t("tgResources.exportSelectFirst")
            : t("tgResources.exportEmpty"),
        );
        return;
      }
      const categoriesById = new Map(
        (categoryData.items || []).map((category) => [
          category.id,
          category.name,
        ]),
      );
      const payload = exportItems.map((item) => ({
        link: item.display_link || item.link,
        title: item.title || "",
        language: item.language || "",
        kind: item.kind || "",
        category_name: item.category_name || "",
        tags: item.tag_ids
          ? item.tag_ids.map((tagId) => categoriesById.get(tagId) || "").filter(Boolean)
          : [],
        note: item.note || "",
      }));
      const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
      const filename = `tg-resource-library-${scope}-${stamp}.json`;
      const content = JSON.stringify(payload, null, 2);
      if (window.pywebview?.api?.save_json_file) {
        const saved = await window.pywebview.api.save_json_file(
          filename,
          content,
        );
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
      onShowFeedback(
        "success",
        t("tgResources.exportDone", { count: exportItems.length }),
      );
      if (scope === "selected") clearSelection();
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : t("tgResources.exportFailed"));
    }
  }

  async function exportSelectedLinks() {
    try {
      const selectedIdSet = new Set(selectedIds);
      const selectedItems = items.filter((item) => selectedIdSet.has(item.id));

      if (selectedItems.length === 0) {
        onShowFeedback("error", t("tgResources.exportSelectFirst"));
        return;
      }

      const links = selectedItems
        .map((item) => item.display_link || item.link)
        .filter(Boolean)
        .join("\n");

      if (!links) {
        onShowFeedback("error", t("tgResources.exportNoLinks"));
        return;
      }

      const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
      const filename = `tg-resource-links-${stamp}.txt`;

      if (window.pywebview?.api?.save_text_file) {
        const saved = await window.pywebview.api.save_text_file(
          filename,
          links,
        );
        if (!saved) return;
      } else if (isTauri()) {
        const path = await save({
          defaultPath: filename,
          filters: [{ name: "Text", extensions: ["txt"] }],
        });
        if (!path) return;
        await invoke("write_json_file", { path, content: links });
      } else {
        downloadTextInBrowser(filename, links);
      }

      onShowFeedback(
        "success",
        t("tgResources.exportLinksDone", { count: selectedItems.length }),
      );
      clearSelection();
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : t("tgResources.exportFailed"));
    }
  }

  async function bulkAiClassify() {
    const ids = Array.from(selectedIds);
    if (ids.length === 0 || aiClassifying) return;
    const currentPageNum = page; // 保存当前页码
    const overwrite = window.confirm(
      t("tgResources.confirmAiClassify", { count: ids.length }),
    );
    setAiClassifying(true);
    try {
      const result = await requestJson<{
        ok: boolean;
        total?: number;
        classified?: number;
        message?: string;
      }>("/api/tg-resources/batch-ai-classify", {
        method: "POST",
        body: JSON.stringify({ resource_ids: ids, overwrite }),
      });
      if (!result.ok) throw new Error(result.message || t("tgResources.aiClassifyFailed"));
      await loadAll();
      // 确保页码不变
      if (page !== currentPageNum) {
        setPage(currentPageNum);
      }
      clearSelection();
      onShowFeedback(
        "success",
        t("tgResources.aiClassifyDone", { total: result.total || 0, classified: result.classified || 0 }),
      );
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("tgResources.aiClassifyFailed"),
      );
    } finally {
      setAiClassifying(false);
    }
  }

  function selectedWithAiSuggestion() {
    return items.filter(
      (item) =>
        selectedIds.has(item.id) &&
        (item.ai_suggested_category_name || "").trim(),
    );
  }

  async function applySelectedAiClassifications() {
    const targets = selectedWithAiSuggestion();
    if (targets.length === 0 || aiApplying) return;
    if (
      !window.confirm(
        t("tgResources.confirmApplyAi", { count: targets.length }),
      )
    )
      return;
    setAiApplying(true);
    try {
      // Build category_mapping from user selections
      const categoryMapping: Record<number, string> = {};
      for (const item of targets) {
        if (aiCategoryMapping.has(item.id)) {
          categoryMapping[item.id] = aiCategoryMapping.get(item.id)!;
        }
      }

      const result = await requestJson<{
        ok: boolean;
        applied?: number;
        message?: string;
        created_categories?: string[];
      }>("/api/tg-resources/apply-ai-classifications", {
        method: "POST",
        body: JSON.stringify({
          resource_ids: targets.map((item) => item.id),
          category_mapping:
            Object.keys(categoryMapping).length > 0
              ? categoryMapping
              : undefined,
        }),
      });
      if (!result.ok) throw new Error(result.message || t("tgResources.applyAiFailed"));

      // Clear the mapping for applied resources
      const newMapping = new Map(aiCategoryMapping);
      targets.forEach((item) => newMapping.delete(item.id));
      setAiCategoryMapping(newMapping);

      clearSelection();
      await loadAll();
      const created = result.created_categories?.length
        ? t("tgResources.aiCreatedCategories", { names: result.created_categories.join(", ") })
        : "";
      onShowFeedback(
        "success",
        t("tgResources.applyAiDone", { count: result.applied || targets.length, created }),
      );
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("tgResources.applyAiFailed"),
      );
    } finally {
      setAiApplying(false);
    }
  }

  async function clearSelectedAiClassifications() {
    const targets = selectedWithAiSuggestion();
    if (targets.length === 0) return;
    if (
      !window.confirm(t("tgResources.confirmIgnoreAi", { count: targets.length }))
    )
      return;
    try {
      const result = await requestJson<{
        ok: boolean;
        updated?: number;
        message?: string;
      }>("/api/tg-resources/clear-ai-classifications", {
        method: "POST",
        body: JSON.stringify({ resource_ids: targets.map((item) => item.id) }),
      });
      if (!result.ok) throw new Error(result.message || t("tgResources.ignoreAiFailed"));

      // Clear the mapping for cleared resources
      const newMapping = new Map(aiCategoryMapping);
      targets.forEach((item) => newMapping.delete(item.id));
      setAiCategoryMapping(newMapping);

      clearSelection();
      await loadAll();
      onShowFeedback(
        "success",
        t("tgResources.ignoreAiDone", { count: result.updated || targets.length }),
      );
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("tgResources.ignoreAiFailed"),
      );
    }
  }

  return (
    <div className="tg-resource-page">
      <div className="page-heading">
        <div>
          <span className="eyebrow">{t("tgResources.eyebrow")}</span>
          <h1>{t("tgResources.title")}</h1>
          <p>{t("tgResources.subtitle")}</p>
        </div>
        <div className="hero-actions">
          <AssetListManager apiBase={apiBase} selectedResourceIds={selectedResourceIds} />
          <Button onClick={() => void loadAll()}>
            {t("tgResources.refresh")}
          </Button>
          <Button
            onClick={() => {
              openAddCategory();
              setCategoryDialogOpen(true);
            }}
          >
            {t("tgResources.categoryManage")}
          </Button>
          <Button onClick={() => setImportDialogOpen(true)}>
            {t("tgResources.importBulk")}
          </Button>
          <Button onClick={() => void exportResources("current")}>
            {t("tgResources.exportCurrentJson")}
          </Button>
          <Button appearance="primary" onClick={openAddResource}>
            {t("tgResources.addResource")}
          </Button>
        </div>
      </div>
      <section className="tg-resource-metrics">
        <div className="metric-card">
          <span>{t("tgResources.totalResources")}</span>
          <strong>{stats.total}</strong>
        </div>
        <div className="metric-card">
          <span>{t("tgResources.groups")}</span>
          <strong>{stats.groups}</strong>
        </div>
        <div className="metric-card">
          <span>{t("tgResources.channels")}</span>
          <strong>{stats.channels}</strong>
        </div>
        <div className="metric-card">
          <span>{t("tgResources.accessible")}</span>
          <strong>{stats.accessible}</strong>
        </div>
      </section>
      <section className="panel tg-resource-panel">
        <div className="table-toolbar">
          <div>
            <h2>{t("tgResources.resourceList")}</h2>
            <p>
              {loading
                ? t("tgResources.loading")
                : t("tgResources.listSummary", {
                    count: items.length,
                    range:
                      items.length > 0
                        ? t("tgResources.pageRange", {
                            start: pageStart,
                            end: pageEnd,
                          })
                        : "",
                  })}
            </p>
          </div>
          <div className="tg-resource-filters">
            <Input
              placeholder={t("tgResources.searchPlaceholder")}
              value={search}
              onChange={(_, data) => setSearch(data.value)}
            />
            <Select
              value={kindFilter}
              onChange={(_, data) => setKindFilter(data.value)}
            >
              <option value="">{t("tgResources.allKinds")}</option>
              <option value="group">{t("tgResources.kindGroup")}</option>
              <option value="channel">{t("tgResources.kindChannel")}</option>
              <option value="other">{t("tgResources.kindOther")}</option>
            </Select>
            <Select
              value={availabilityFilter}
              onChange={(_, data) => setAvailabilityFilter(data.value)}
            >
              <option value="">{t("tgResources.allStatus")}</option>
              <option value="unknown">
                {t("tgResources.availabilityUnknown")}
              </option>
              <option value="accessible">{t("tgResources.accessible")}</option>
              <option value="can_send">{t("tgResources.canSend")}</option>
              <option value="muted">{t("tgResources.muted")}</option>
              <option value="read_only">{t("tgResources.readOnly")}</option>
              <option value="paid_only">{t("tgResources.paidOnly")}</option>
              <option value="not_found">{t("tgResources.notFound")}</option>
              <option value="invalid">{t("tgResources.invalid")}</option>
            </Select>
            <Button onClick={applyFilters}>
              {t("tgResources.applyFilter")}
            </Button>
          </div>
        </div>
        <div className="tg-resource-tag-filter-section">
          <div className="tg-resource-tag-filter-actions">
            <Checkbox
              label={t("tgResources.showUntagged")}
              checked={showUntagged}
              onChange={(_, data) => setShowUntagged(Boolean(data.checked))}
            />
            {tagFilter.length > 0 && (
              <Button size="small" onClick={() => setTagFilter([])}>
                {t("tgResources.clearSelection")}
              </Button>
            )}
          </div>
          <div className="tg-resource-tag-chips">
            {categories.map((category) => {
              const idStr = String(category.id);
              const isSelected = tagFilter.includes(idStr);
              const isSystem =
                category.is_system || category.source_type === "system";

              return (
                <button
                  key={category.id}
                  type="button"
                  className={`tg-resource-tag-chip${
                    isSelected ? " is-selected" : ""
                  }`}
                  aria-pressed={isSelected}
                  onClick={() => {
                    if (isSelected) {
                      setTagFilter(tagFilter.filter((id) => id !== idStr));
                    } else {
                      setTagFilter([...tagFilter, idStr]);
                    }
                  }}
                >
                  {isSystem && (
                    <LockClosedRegular className="tg-resource-tag-chip-icon" />
                  )}
                  {category.name}
                  {category.resource_count !== undefined &&
                    ` (${category.resource_count})`}
                </button>
              );
            })}
          </div>
        </div>
        {selectedIds.size > 0 && (
          <div className="tg-resource-bulk-bar">
            <span>
              {t("tgResources.selected", { count: selectedIds.size })}
            </span>
            <div className="tg-resource-bulk-actions">
              <Button
                size="small"
                icon={<ArrowSyncRegular />}
                onClick={() => void bulkRefresh()}
                disabled={Boolean(refreshProgress)}
              >
                {t("tgResources.bulkProbe", { count: selectedIds.size })}
              </Button>
              <Button
                size="small"
                onClick={() => void bulkCollectChannelLinks()}
                disabled={Boolean(collectProgress)}
              >
                {t("tgResources.bulkCollect")}
              </Button>
              <Button
                size="small"
                onClick={() => void exportSelectedLinks()}
              >
                {t("tgResources.exportSelectedLinks")}
              </Button>
              <Button
                size="small"
                onClick={() => void exportResources("selected")}
              >
                {t("tgResources.exportSelected")}
              </Button>
              <Button size="small" onClick={openBulkAddTags}>
                {t("tgResources.bulkAddTags")}
              </Button>
              <Button size="small" onClick={openBulkRemoveTags}>
                {t("tgResources.bulkRemoveTags")}
              </Button>
              <Button size="small" onClick={() => void bulkClearProfiles()}>
                {t("tgResources.clearProfiles")}
              </Button>
              <Button
                size="small"
                onClick={() => void bulkAiClassify()}
                disabled={aiClassifying}
              >
                {t("tgResources.aiClassify")}
              </Button>
              {selectedWithAiSuggestion().length > 0 && (
                <>
                  <Button
                    size="small"
                    appearance="primary"
                    onClick={() => void applySelectedAiClassifications()}
                    disabled={aiApplying}
                  >
                    {t("tgResources.applyAi", {
                      count: selectedWithAiSuggestion().length,
                    })}
                  </Button>
                  <Button
                    size="small"
                    onClick={() => void clearSelectedAiClassifications()}
                  >
                    {t("tgResources.ignoreAi")}
                  </Button>
                </>
              )}
              <Button
                size="small"
                appearance="primary"
                icon={<DeleteRegular />}
                onClick={() => void bulkDelete()}
              >
                {t("tgResources.bulkDelete")}
              </Button>
              <Button size="small" appearance="subtle" onClick={clearSelection}>
                {t("tgResources.cancelSelect")}
              </Button>
            </div>
          </div>
        )}
        {probeStatus && (
          <div
            className="tg-resource-probe-status"
            role="status"
            aria-live="polite"
          >
            {probeStatus}
          </div>
        )}
        {refreshProgress && (
          <div
            className="tg-resource-progress-bar"
            role="status"
            aria-live="polite"
          >
            <div className="tg-resource-progress-text">
              <strong>{t("tgResources.probing")}</strong>
              <span>
                {refreshProgress.done}/{refreshProgress.total}
              </span>
              <span>
                {t("tgResources.success")} {refreshProgress.success}
              </span>
              <span>
                {t("tgResources.failed")} {refreshProgress.failed}
              </span>
              {refreshProgress.current && (
                <span
                  className="tg-resource-progress-current"
                  title={refreshProgress.current}
                >
                  {t("tgResources.current", { value: refreshProgress.current })}
                </span>
              )}
            </div>
            <div className="tg-resource-progress-track">
              <div
                className="tg-resource-progress-fill"
                style={{
                  width: `${refreshProgress.total ? Math.min(100, Math.round((refreshProgress.done / refreshProgress.total) * 100)) : 0}%`,
                }}
              />
            </div>
          </div>
        )}
        {collectProgress && (
          <div
            className="tg-resource-progress-bar"
            role="status"
            aria-live="polite"
          >
            <div className="tg-resource-progress-text">
              <strong>{t("tgResources.collecting")}</strong>
              <span>
                {collectProgress.done}/{collectProgress.total}
              </span>
              <span>
                {t("tgResources.success")} {collectProgress.success}
              </span>
              <span>
                {t("tgResources.failed")} {collectProgress.failed}
              </span>
              <span>
                {t("tgResources.inserted")} {collectProgress.inserted}
              </span>
              <span>
                {t("tgResources.existing")} {collectProgress.existing}
              </span>
              {collectProgress.current && (
                <span
                  className="tg-resource-progress-current"
                  title={collectProgress.current}
                >
                  {t("tgResources.current", { value: collectProgress.current })}
                </span>
              )}
            </div>
            <div className="tg-resource-progress-track">
              <div
                className="tg-resource-progress-fill"
                style={{
                  width: `${collectProgress.total ? Math.min(100, Math.round((collectProgress.done / collectProgress.total) * 100)) : 0}%`,
                }}
              />
            </div>
          </div>
        )}
        <div className="table-grid-header tg-resource-row-layout">
          <span>
            <Checkbox
              checked={
                pagedItems.length > 0 &&
                pagedItems.every((item) => selectedIds.has(item.id))
                  ? true
                  : pagedItems.some((item) => selectedIds.has(item.id))
                    ? "mixed"
                    : false
              }
              onChange={() => togglePageSelectAll()}
              aria-label={t("tgResources.selectPage")}
            />
          </span>
          <span>{t("tgResources.name")}</span>
          <span>{t("tgResources.link")}</span>
          <span>{t("tgResources.kind")}</span>
          <span>{t("tgResources.language")}</span>
          <span>{t("tgResources.members")}</span>
          <span>{t("tgResources.category")}</span>
          <span>{t("tgResources.profile")}</span>
          <span>{t("tgResources.status")}</span>
          <span>{t("tgResources.actions")}</span>
        </div>
        <div className="tg-resource-grid">
          {items.length === 0 && !loading && (
            <div className="empty-state">{t("tgResources.empty")}</div>
          )}
          {pagedItems.map((item) => (
            <div
              className={`table-grid-row tg-resource-row-layout${selectedIds.has(item.id) ? " is-selected" : ""}${refreshingIds.has(item.id) ? " is-refreshing" : ""}`}
              key={item.id}
            >
              <span>
                <Checkbox
                  checked={selectedIds.has(item.id)}
                  onChange={() => toggleSelect(item.id)}
                  aria-label={t("tgResources.selectRow")}
                />
              </span>
              <span
                className="tg-resource-cell-name tg-resource-cell-copyable"
                title={item.title || item.username || item.link}
              >
                {item.title || item.username || item.link}
              </span>
              <span
                className="tg-resource-cell-link tg-resource-cell-copyable"
                title={item.display_link || item.link}
              >
                {item.display_link || item.link}
              </span>
              <span className="tg-resource-cell-copyable">
                {renderKind(item.kind, t)}
              </span>
              <span className="tg-resource-cell-copyable">
                {item.language || "-"}
              </span>
              <span className="tg-resource-cell-copyable">
                {item.member_count ? item.member_count.toLocaleString() : "-"}
              </span>
              <span
                className="tg-resource-cell-copyable"
                title={item.ai_classification_reason || ""}
                style={{ display: "flex", flexWrap: "wrap", gap: "4px", alignItems: "center" }}
              >
                {item.ai_suggested_category_name ? (
                  <Select
                    value={
                      aiCategoryMapping.get(item.id) ||
                      item.ai_suggested_category_name
                    }
                    onChange={(_, data) => {
                      const newMapping = new Map(aiCategoryMapping);
                      newMapping.set(item.id, data.value);
                      setAiCategoryMapping(newMapping);
                    }}
                    size="small"
                  >
                    {categories.map((category) => (
                      <option key={category.id} value={category.name}>
                        {category.name}
                      </option>
                    ))}
                  </Select>
                ) : item.tag_ids && item.tag_ids.length > 0 ? (
                  item.tag_ids.map((tagId) => {
                    const tag = categories.find((cat) => cat.id === tagId);
                    return tag ? (
                      <span
                        key={tagId}
                        className="tag-chip"
                        style={{
                          display: "inline-block",
                          padding: "2px 8px",
                          fontSize: "12px",
                          borderRadius: "4px",
                          backgroundColor: tag.color || "#0F6CBD",
                          color: "#fff",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {tag.source_type === "system" && (
                          <LockClosedRegular
                            style={{ fontSize: "10px", marginRight: "2px" }}
                          />
                        )}
                        {tag.name}
                      </span>
                    ) : null;
                  })
                ) : (
                  <span style={{ color: "#999" }}>{t("tgResources.uncategorized")}</span>
                )}
              </span>
              <span
                className="tg-resource-cell-copyable"
                title={item.profile_summary || ""}
              >
                {item.profile_style || "-"}
              </span>
              <span className="tg-resource-status-cell">
                {refreshingIds.has(item.id) ? (
                  <span className="availability-pill refreshing">
                    {t("tgResources.probingShort")}
                  </span>
                ) : (
                  <>
                    {renderAvailability(
                      item.availability,
                      item.slow_mode_seconds,
                      t,
                    )}
                    {item.channel_links_collected_at && (
                      <span
                        className="availability-pill"
                        title={t("tgResources.collectedTitle", {
                          time: item.channel_links_collected_at,
                          detail: item.channel_links_collect_error
                            ? t("tgResources.collectedError", {
                                error: item.channel_links_collect_error,
                              })
                            : t("tgResources.collectedCount", {
                                count: item.channel_links_collect_count || 0,
                              }),
                        })}
                      >
                        {t("tgResources.collected")}
                      </span>
                    )}
                  </>
                )}
              </span>
              <span className="row-actions">
                <Button
                  size="small"
                  appearance="subtle"
                  icon={<ArrowSyncRegular />}
                  title={
                    refreshingIds.has(item.id)
                      ? t("tgResources.probingShort")
                      : t("tgResources.probe")
                  }
                  aria-label={t("tgResources.probe")}
                  disabled={refreshingIds.has(item.id)}
                  onClick={() => void refreshResource(item)}
                />
                {(item.kind === "channel" || !item.kind) && (
                  <Button
                    size="small"
                    appearance="subtle"
                    title={
                      collectingIds.has(item.id)
                        ? t("tgResources.collectingShort")
                        : t("tgResources.collectGroupLinks")
                    }
                    aria-label={t("tgResources.collectGroupLinks")}
                    disabled={collectingIds.has(item.id)}
                    onClick={() => void collectChannelLinks(item)}
                  >
                    {t("tgResources.collect")}
                  </Button>
                )}
                {isGroup(item) && (
                  <GroupPolicyButton
                    apiBase={apiBase}
                    resource={item}
                    onChange={(policies) => setItems((existing) => existing.map((resource) =>
                      resource.id === item.id ? { ...resource, manual_policies: policies } : resource,
                    ))}
                  />
                )}
                <Button
                  size="small"
                  appearance="subtle"
                  icon={<EditRegular />}
                  title={t("tgResources.edit")}
                  aria-label={t("tgResources.edit")}
                  onClick={() => openEditResource(item)}
                />
                <Button
                  size="small"
                  appearance="subtle"
                  icon={<DeleteRegular />}
                  title={t("tgResources.delete")}
                  aria-label={t("tgResources.delete")}
                  onClick={() => void deleteResource(item)}
                />
              </span>
            </div>
          ))}
        </div>
        {items.length > 0 && (
          <div className="tg-resource-pagination">
            <span>
              {t("tgResources.pagination", {
                count: items.length,
                page: currentPage,
                total: totalPages,
              })}
            </span>
            <div className="tg-resource-pagination-actions">
              <Button
                size="small"
                disabled={currentPage <= 1}
                onClick={() => setPage(1)}
              >
                {t("tgResources.firstPage")}
              </Button>
              <Button
                size="small"
                disabled={currentPage <= 1}
                onClick={() => setPage((value) => Math.max(1, value - 1))}
              >
                {t("tgResources.previousPage")}
              </Button>
              <Button
                size="small"
                disabled={currentPage >= totalPages}
                onClick={() =>
                  setPage((value) => Math.min(totalPages, value + 1))
                }
              >
                {t("tgResources.nextPage")}
              </Button>
              <Button
                size="small"
                disabled={currentPage >= totalPages}
                onClick={() => setPage(totalPages)}
              >
                {t("tgResources.lastPage")}
              </Button>
            </div>
          </div>
        )}
      </section>
      <Dialog open={resourceDialogOpen} onOpenChange={(_, data) => !data.open && setResourceDialogOpen(false)}>
        <DialogSurface>
          <DialogBody>
            <DialogTitle>
              {editingResourceId
                ? t("tgResources.editGroupChannel")
                : t("tgResources.addGroupChannel")}
            </DialogTitle>
            <DialogContent>
              <div className="tg-resource-form">
                <Field
                  label={t("tgResources.linkRequiredLabel")}
                  validationMessage={t("tgResources.requiredLinkHint")}
                >
                  <Input
                    value={resourceDraft.link}
                    onChange={(_, data) =>
                      setResourceDraft({ ...resourceDraft, link: data.value })
                    }
                  />
                </Field>
                <Field label={t("tgResources.titleLabel")}>
                  <Input
                    value={resourceDraft.title}
                    onChange={(_, data) =>
                      setResourceDraft({ ...resourceDraft, title: data.value })
                    }
                  />
                </Field>
                <div className="tg-resource-form-row">
                  <Field label={t("tgResources.typeLabel")}>
                    <Select
                      value={resourceDraft.kind}
                      onChange={(_, data) =>
                        setResourceDraft({
                          ...resourceDraft,
                          kind: data.value as TgResourceDraft["kind"],
                        })
                      }
                    >
                      <option value="group">{t("tgResources.kindGroup")}</option>
                      <option value="channel">{t("tgResources.kindChannel")}</option>
                      <option value="other">{t("tgResources.kindOther")}</option>
                      <option value="">{t("tgResources.kindUnknown")}</option>
                    </Select>
                  </Field>
                  <Field label={t("tgResources.languageLabel")}>
                    <Input
                      value={resourceDraft.language}
                      onChange={(_, data) =>
                        setResourceDraft({
                          ...resourceDraft,
                          language: data.value,
                        })
                      }
                      placeholder="zh / en / ru"
                    />
                  </Field>
                </div>
                <Field label={t("tgResources.categoryLabel")}>
                  <select
                    multiple
                    value={resourceDraft.tag_ids}
                    onChange={(e) => {
                      const selected = Array.from(e.target.selectedOptions).map(
                        (opt) => opt.value
                      );
                      setResourceDraft({
                        ...resourceDraft,
                        tag_ids: selected,
                      });
                    }}
                    style={{
                      minHeight: `${Math.min(8, Math.max(3, categories.length)) * 24}px`,
                      padding: "4px",
                      borderRadius: "4px",
                      border: "1px solid #ccc",
                      width: "100%",
                    }}
                  >
                    {categories.map((category) => (
                      <option key={category.id} value={String(category.id)}>
                        {category.source_type === "system" ? "🔒 " : ""}
                        {category.name}
                      </option>
                    ))}
                  </select>
                </Field>
              </div>
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setResourceDialogOpen(false)}>{t("tgResources.cancel")}</Button>
              <Button appearance="primary" onClick={() => void saveResource()}>
                {t("tgResources.save")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={categoryDialogOpen} onOpenChange={(_, data) => !data.open && setCategoryDialogOpen(false)}>
        <DialogSurface className="tg-category-dialog">
          <DialogBody>
            <DialogTitle>{t("tgResources.categoryManager")}</DialogTitle>
            <DialogContent>
              <div className="tg-category-manager">
                <section className="tg-category-editor">
                  <div className="tg-category-editor-row">
                    <Field label={t("tgResources.categoryName")} className="tg-category-field-name">
                      <Input
                        value={categoryDraft.name}
                        onChange={(_, data) =>
                          setCategoryDraft({
                            ...categoryDraft,
                            name: data.value,
                          })
                        }
                      />
                    </Field>
                    <Field label={t("tgResources.sortOrder")} className="tg-category-field-sort">
                      <Input
                        type="number"
                        min={0}
                        step={1}
                        value={categoryDraft.sort_order}
                        onChange={(_, data) =>
                          setCategoryDraft({
                            ...categoryDraft,
                            sort_order: data.value,
                          })
                        }
                      />
                    </Field>
                    <div className="tg-category-editor-actions">
                      <Button
                        appearance="primary"
                        onClick={() => void saveCategory()}
                      >
                        {editingCategoryId ? t("tgResources.save") : t("tgResources.add")}
                      </Button>
                      {editingCategoryId && (
                        <Button onClick={openAddCategory}>{t("tgResources.cancel")}</Button>
                      )}
                    </div>
                  </div>
                </section>
                <section className="tg-category-list">
                  <div className="table-grid-header tg-category-row">
                    <span>{t("tgResources.category")}</span>
                    <span>{t("tgResources.sortOrder")}</span>
                    <span>{t("tgResources.resourceCount")}</span>
                    <span>{t("tgResources.actions")}</span>
                  </div>
                  {categories.length === 0 && (
                    <div className="empty-state compact">{t("tgResources.noCategories")}</div>
                  )}
                  {categories.map((category) => {
                    const isSystem = Boolean(category.is_system || category.source_type === "system");
                    return (
                      <div
                        className={`table-grid-row tg-category-row${isSystem ? " is-system" : ""}`}
                        key={category.id}
                      >
                        <span className="tg-category-name">
                          {isSystem && (
                            <LockClosedRegular
                              className="tg-category-system-icon"
                              aria-label={t("tgResources.systemCategory")}
                            />
                          )}
                          {category.name}
                          {isSystem && (
                            <span className="tg-category-system-tag">{t("tgResources.systemTag")}</span>
                          )}
                        </span>
                        <span>{category.sort_order}</span>
                        <span>{category.resource_count !== undefined ? category.resource_count : "-"}</span>
                        <span className="row-actions">
                          {isSystem ? (
                            <span
                              className="tg-category-system-hint"
                              title={t("tgResources.systemCategoryLocked")}
                            >
                              {t("tgResources.protected")}
                            </span>
                          ) : (
                            <>
                              <Button
                                size="small"
                                appearance="subtle"
                                icon={<EditRegular />}
                                title={t("tgResources.edit")}
                                aria-label={t("tgResources.edit")}
                                onClick={() => openEditCategory(category)}
                              />
                              <Button
                                size="small"
                                appearance="subtle"
                                icon={<DeleteRegular />}
                                title={t("tgResources.delete")}
                                aria-label={t("tgResources.delete")}
                                onClick={() => void deleteCategory(category)}
                              />
                            </>
                          )}
                        </span>
                      </div>
                    );
                  })}
                </section>
              </div>
            </DialogContent>
            <DialogActions>
              <Button
                onClick={() => setCategoryDialogOpen(false)}
                icon={<DismissRegular />}
              >
                {t("tgResources.close")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={importDialogOpen} onOpenChange={(_, data) => {
        if (!data.open) {
          setImportDialogOpen(false);
          setImportMessage(null);
        }
      }}>
        <DialogSurface className="tg-import-dialog">
          <DialogBody>
            <DialogTitle>{t("tgResources.importBulk")}</DialogTitle>
            <DialogContent>
              <TabList
                selectedValue={importMode}
                onTabSelect={(_, data) => {
                  setImportMode(data.value as typeof importMode);
                  setImportPreview([]);
                  setImportMessage(null);
                }}
              >
                <Tab value="text">{t("tgResources.importText")}</Tab>
                <Tab value="csv">CSV</Tab>
                <Tab value="json">JSON</Tab>
              </TabList>
              <div className="tg-resource-form import-form">
                <Textarea
                  rows={14}
                  value={importText}
                  onChange={(_, data) => {
                    setImportText(data.value);
                    setImportMessage(null);
                  }}
                  placeholder={importPlaceholder(importMode)}
                />
                <div className="tg-resource-form-row tg-import-options-row">
                  <Field
                    className="tg-import-conflict-field"
                    label={t("tgResources.conflictStrategy")}
                  >
                    <Select
                      className="tg-import-conflict-select"
                      value={onConflict}
                      onChange={(_, data) => setOnConflict(data.value)}
                    >
                      <option value="skip">{t("tgResources.skipExisting")}</option>
                      <option value="overwrite">{t("tgResources.overwriteExisting")}</option>
                      <option value="fill_empty">{t("tgResources.fillEmptyOnly")}</option>
                    </Select>
                  </Field>
                  <Field
                    className="tg-import-default-tags-field"
                    label={t("tgResources.defaultTagsOptional")}
                  >
                    <Dropdown
                      multiselect
                      className="tg-import-default-tags-dropdown"
                      placeholder={t("tgResources.chooseDefaultTags")}
                      selectedOptions={importDefaultTags}
                      value={
                        selectedImportTagNames.length > 0
                          ? selectedImportTagNames.join(", ")
                          : undefined
                      }
                      onOptionSelect={(_, data) => {
                        setImportDefaultTags(data.selectedOptions);
                        setImportMessage(null);
                      }}
                    >
                      {categories.length === 0 ? (
                        <Option disabled value="__empty__">
                          {t("tgResources.noCategories")}
                        </Option>
                      ) : (
                        categories.map((category) => (
                          <Option
                            key={category.id}
                            text={category.name}
                            value={String(category.id)}
                          >
                            {category.name}
                          </Option>
                        ))
                      )}
                    </Dropdown>
                  </Field>
                </div>
                <div className="tg-import-actions">
                  <Button onClick={() => void previewImport()}>{t("tgResources.previewImport")}</Button>
                  <Button
                    appearance="primary"
                    onClick={() => void commitImport()}
                  >
                    {t("tgResources.confirmImport")}
                  </Button>
                  <Button
                    onClick={() => {
                      setImportDialogOpen(false);
                      setImportMessage(null);
                    }}
                  >
                    {t("tgResources.close")}
                  </Button>
                </div>
                {importMessage && (
                  <div
                    className={`tg-import-banner tg-import-banner-${importMessage.tone}`}
                    role={importMessage.tone === "error" ? "alert" : "status"}
                  >
                    {importMessage.text}
                  </div>
                )}
                {importPreview.length > 0 && (
                  <div className="import-preview">
                    <strong>{t("tgResources.importPreview", { count: importPreview.length })}</strong>
                    {importPreview.slice(0, 80).map((item, index) => (
                      <div key={`${item.link}-${index}`}>
                        <span>{item.display_link || item.link}</span>
                        <span>{item.title || "-"}</span>
                        <span>{item.language || "-"}</span>
                        <span>{renderKind(item.kind, t)}</span>
                        <span>{item.status}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </DialogContent>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={bulkAddTagsDialogOpen} onOpenChange={(_, data) => !data.open && setBulkAddTagsDialogOpen(false)}>
        <DialogSurface className="tg-bulk-tags-dialog">
          <DialogBody>
            <DialogTitle>{t("tgResources.bulkAddTags")}</DialogTitle>
            <DialogContent>
              <div className="tg-resource-form">
                <p>{t("tgResources.bulkAddTagsHelp", { count: selectedIds.size })}</p>
                <Field label={t("tgResources.selectTags")}>
                  <select
                    multiple
                    value={bulkAddTagsTarget}
                    onChange={(e) => {
                      const selected = Array.from(e.target.selectedOptions).map(
                        (opt) => opt.value
                      );
                      setBulkAddTagsTarget(selected);
                    }}
                    style={{
                      minHeight: `${Math.min(8, Math.max(3, categories.length)) * 24}px`,
                      padding: "4px",
                      borderRadius: "4px",
                      border: "1px solid #ccc",
                      width: "100%",
                    }}
                  >
                    {categories.map((category) => (
                      <option key={category.id} value={String(category.id)}>
                        {category.source_type === "system" ? "🔒 " : ""}
                        {category.name}
                      </option>
                    ))}
                  </select>
                </Field>
              </div>
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setBulkAddTagsDialogOpen(false)}>
                {t("tgResources.cancel")}
              </Button>
              <Button
                appearance="primary"
                onClick={() => void bulkAddTags()}
                disabled={bulkAddTagsTarget.length === 0}
              >
                {t("tgResources.confirmAdd")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
      <Dialog open={bulkRemoveTagsDialogOpen} onOpenChange={(_, data) => !data.open && setBulkRemoveTagsDialogOpen(false)}>
        <DialogSurface className="tg-bulk-tags-dialog">
          <DialogBody>
            <DialogTitle>{t("tgResources.bulkRemoveTags")}</DialogTitle>
            <DialogContent>
              <div className="tg-resource-form">
                <p>{t("tgResources.bulkRemoveTagsHelp", { count: selectedIds.size })}</p>
                <Field label={t("tgResources.selectTags")}>
                  <select
                    multiple
                    value={bulkRemoveTagsTarget}
                    onChange={(e) => {
                      const selected = Array.from(e.target.selectedOptions).map(
                        (opt) => opt.value
                      );
                      setBulkRemoveTagsTarget(selected);
                    }}
                    style={{
                      minHeight: `${Math.min(8, Math.max(3, categories.length)) * 24}px`,
                      padding: "4px",
                      borderRadius: "4px",
                      border: "1px solid #ccc",
                      width: "100%",
                    }}
                  >
                    {categories
                      .filter((cat) => cat.source_type !== "system")
                      .map((category) => (
                        <option key={category.id} value={String(category.id)}>
                          {category.name}
                        </option>
                      ))}
                  </select>
                </Field>
                <p style={{ fontSize: "12px", color: "#666", marginTop: "8px" }}>
                  {t("tgResources.systemTagsCannotRemove")}
                </p>
              </div>
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setBulkRemoveTagsDialogOpen(false)}>
                {t("tgResources.cancel")}
              </Button>
              <Button
                appearance="primary"
                onClick={() => void bulkRemoveTags()}
                disabled={bulkRemoveTagsTarget.length === 0}
              >
                {t("tgResources.confirmRemove")}
              </Button>
            </DialogActions>
          </DialogBody>
        </DialogSurface>
      </Dialog>
    </div>
  );
}

function renderKind(
  kind: string,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  if (kind === "channel") return t("tgResources.kindChannel");
  if (kind === "other") return t("tgResources.kindOther");
  if (!kind) return t("tgResources.kindUnknown");
  return t("tgResources.kindGroup");
}

function normalizeRefreshedAvailability(
  availability?: string,
  permissionStatus?: string,
  kind?: string,
) {
  if (availability && availability !== "unknown") return availability;
  return availabilityFromPermission(permissionStatus, kind);
}

function availabilityFromPermission(status?: string, kind?: string) {
  if (status === "can_send") return "can_send";
  if (status === "muted") return "muted";
  if (status === "channel") return "read_only";
  if (kind === "channel") return "read_only";
  return "accessible";
}

function formatPermissionSuffix(
  status: string | undefined,
  slowModeSeconds: number | undefined,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  if (status === "can_send")
    return slowModeSeconds
      ? t("tgResources.permissionCanSendSlow", { seconds: slowModeSeconds })
      : t("tgResources.permissionCanSend");
  if (status === "muted") return t("tgResources.permissionMuted");
  if (status === "channel") return t("tgResources.permissionReadOnly");
  return "";
}

function renderAvailability(
  value: string,
  slowModeSeconds: number | undefined,
  t: (key: string, params?: Record<string, string | number>) => string,
) {
  const label =
    value === "can_send"
      ? slowModeSeconds
        ? t("tgResources.canSendSlow", { seconds: slowModeSeconds })
        : t("tgResources.canSend")
      : value === "muted"
        ? t("tgResources.muted")
        : value === "read_only"
          ? t("tgResources.readOnly")
          : value === "paid_only"
            ? t("tgResources.paidOnly")
            : value === "accessible"
              ? t("tgResources.accessible")
              : value === "not_found"
                ? t("tgResources.notFound")
                : value === "invalid"
                  ? t("tgResources.invalid")
                  : value || t("tgResources.availabilityUnknown");
  return (
    <span className={`availability-pill ${value || "unknown"}`}>{label}</span>
  );
}

function importPlaceholder(mode: string) {
  if (mode === "csv")
    return "link,title,language,kind\n@durov,Pavel News,en,channel\nt.me/example,Example Group,en,group";
  if (mode === "json")
    return '[{"link":"@durov","title":"Pavel News","language":"en","kind":"channel","category_name":"News"}]';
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

function downloadTextInBrowser(filename: string, content: string) {
  const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}
