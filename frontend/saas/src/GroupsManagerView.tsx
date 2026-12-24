import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  apiRequest,
  type GroupPolicyItem,
  type GroupResourceItem,
  type GroupsListResponse,
  type GroupTagItem,
  uploadTargetListFile,
} from "./api";

export interface ConfirmDialogOptions {
  title: string;
  message: string;
  detail?: string;
  confirmLabel?: string;
  tone?: "danger" | "warn";
  onConfirm: () => Promise<void> | void;
}

interface GroupsManagerViewProps {
  isMobile: boolean;
  notify: (msg: string, tone?: "ok" | "warn" | "danger") => void;
  askConfirm: (opts: ConfirmDialogOptions) => void;
  onTotalChange?: (total: number) => void;
}

export interface GroupPolicyOption {
  value: string;
  label: string;
  category: "内容" | "频率与成员" | "群组性质";
  paramField?: {
    key: "max_chars" | "max_per_hour" | "min_join_hours";
    label: string;
    placeholder: string;
    unit: string;
  };
}

export const GROUP_POLICY_OPTIONS: GroupPolicyOption[] = [
  { value: "content.photo", label: "禁止图片", category: "内容" },
  { value: "content.media", label: "图片或媒体受限", category: "内容" },
  { value: "content.video", label: "禁止视频", category: "内容" },
  { value: "content.document", label: "禁止文件", category: "内容" },
  { value: "content.voice", label: "禁止语音", category: "内容" },
  { value: "content.audio", label: "禁止音频", category: "内容" },
  { value: "content.sticker", label: "禁止贴纸", category: "内容" },
  { value: "content.gif", label: "禁止动图", category: "内容" },
  { value: "content.poll", label: "禁止投票", category: "内容" },
  { value: "content.inline", label: "禁止内联结果", category: "内容" },
  { value: "content.text", label: "禁止文字", category: "内容" },
  { value: "content.forward", label: "禁止转发", category: "内容" },
  { value: "content.external_link", label: "禁止外链", category: "内容" },
  { value: "content.link_preview", label: "禁止链接预览", category: "内容" },
  { value: "content.advertisement", label: "禁止广告", category: "内容" },
  {
    value: "content.text_length",
    label: "字数限制",
    category: "内容",
    paramField: { key: "max_chars", label: "最大字数", placeholder: "例如 120", unit: "字" },
  },
  {
    value: "frequency.rate",
    label: "频率限制",
    category: "频率与成员",
    paramField: { key: "max_per_hour", label: "每小时最多发言", placeholder: "例如 1", unit: "条/小时" },
  },
  {
    value: "account.new_member",
    label: "新成员限制",
    category: "频率与成员",
    paramField: { key: "min_join_hours", label: "需入群满", placeholder: "例如 24", unit: "小时" },
  },
  { value: "group.read_only", label: "全员禁言或只读", category: "群组性质" },
  { value: "group.paid", label: "发言需付费", category: "群组性质" },
  { value: "other", label: "其他限制", category: "群组性质" },
];

const POLICY_OPTION_MAP = new Map(GROUP_POLICY_OPTIONS.map((o) => [o.value, o]));

const POLICY_ACTION_LABELS: Record<string, string> = {
  warn: "仅提示",
  exclude: "建议排除",
  cooldown: "建议等待",
  fallback: "建议兼容素材",
};

const TAG_SWATCHES = [
  "#0F6CBD",
  "#2563EB",
  "#7C3AED",
  "#EC4899",
  "#EF4444",
  "#F59E0B",
  "#10B981",
  "#06B6D4",
  "#14B8A6",
  "#6B7280",
];

function formatPolicySummary(p: GroupPolicyItem): string {
  const opt = POLICY_OPTION_MAP.get(p.rule_key);
  let label = opt?.label || p.rule_key;
  if (opt?.paramField && p.params?.[opt.paramField.key]) {
    label += ` (${p.params[opt.paramField.key]}${opt.paramField.unit})`;
  }
  const act = POLICY_ACTION_LABELS[p.action] || p.action;
  return `${label} · ${act}`;
}

function downloadBlob(filename: string, content: string, mime: string): void {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function csvCell(val: unknown): string {
  const s = String(val ?? "");
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export const GroupsManagerView: React.FC<GroupsManagerViewProps> = ({
  isMobile,
  notify,
  askConfirm,
  onTotalChange,
}) => {
  // List & server metadata
  const [loading, setLoading] = useState(false);
  const [items, setItems] = useState<GroupResourceItem[]>([]);
  const [total, setTotal] = useState(0);
  const [allTotal, setAllTotal] = useState(0);
  const [untaggedCount, setUntaggedCount] = useState(0);
  const [withPoliciesCount, setWithPoliciesCount] = useState(0);
  const [tagCounts, setTagCounts] = useState<GroupTagItem[]>([]);

  // Filters & pagination
  const [searchText, setSearchText] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [kindFilter, setKindFilter] = useState("all");
  const [permFilter, setPermFilter] = useState("all");
  const [selectedTags, setSelectedTags] = useState<string[]>([]);
  const [showUntagged, setShowUntagged] = useState(false);
  const [onlyWithPolicies, setOnlyWithPolicies] = useState(false);
  const [mobileTagsExpanded, setMobileTagsExpanded] = useState(false);
  const [pageSize, setPageSize] = useState(50);
  const [pageIdx, setPageIdx] = useState(0);

  // Quick add
  const [newGroupLink, setNewGroupLink] = useState("");
  const [uploading, setUploading] = useState(false);

  // Row multi-selection
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [bulkBusy, setBulkBusy] = useState<string | null>(null);
  const [refreshingId, setRefreshingId] = useState<string | null>(null);

  // Modals
  const [editItem, setEditItem] = useState<GroupResourceItem | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [editLink, setEditLink] = useState("");
  const [editKind, setEditKind] = useState("group");
  const [editLang, setEditLang] = useState("");
  const [editPerm, setEditPerm] = useState("可发言");
  const [editListType, setEditListType] = useState("");
  const [editNote, setEditNote] = useState("");
  const [editTags, setEditTags] = useState<string[]>([]);
  const [editNewTagInput, setEditNewTagInput] = useState("");
  const [editSaving, setEditSaving] = useState(false);

  // Policies modal
  const [policyGroup, setPolicyGroup] = useState<GroupResourceItem | null>(null);
  const [polEditId, setPolEditId] = useState<string | null>(null);
  const [polRuleKey, setPolRuleKey] = useState("content.photo");
  const [polAction, setPolAction] = useState<"warn" | "exclude" | "cooldown" | "fallback">("warn");
  const [polParamVal, setPolParamVal] = useState("");
  const [polExpiresAt, setPolExpiresAt] = useState("");
  const [polNote, setPolNote] = useState("");
  const [polSaving, setPolSaving] = useState(false);

  // Bulk tag modal
  const [bulkTagMode, setBulkTagMode] = useState<"add" | "remove" | null>(null);
  const [bulkTagPicked, setBulkTagPicked] = useState<string[]>([]);
  const [bulkTagCustom, setBulkTagCustom] = useState("");

  // Tag catalog manager modal
  const [tagMgrOpen, setTagMgrOpen] = useState(false);
  const [newTagName, setNewTagName] = useState("");
  const [newTagColor, setNewTagColor] = useState("#0F6CBD");
  const [editingTagId, setEditingTagId] = useState<string | null>(null);
  const [editingTagName, setEditingTagName] = useState("");
  const [editingTagColor, setEditingTagColor] = useState("#0F6CBD");

  useEffect(() => {
    const t = window.setTimeout(() => {
      setDebouncedQuery(searchText.trim());
      setPageIdx(0);
    }, 240);
    return () => window.clearTimeout(t);
  }, [searchText]);

  const fetchGroups = useCallback(async () => {
    setLoading(true);
    try {
      const qs = new URLSearchParams();
      qs.set("limit", String(pageSize));
      qs.set("offset", String(pageIdx * pageSize));
      if (debouncedQuery) qs.set("q", debouncedQuery);
      if (kindFilter !== "all") qs.set("kind", kindFilter);
      if (permFilter !== "all") qs.set("permission", permFilter);
      if (selectedTags.length > 0) qs.set("tags", selectedTags.join(","));
      if (showUntagged) qs.set("untagged", "true");
      if (onlyWithPolicies) qs.set("has_policies", "true");

      const data = await apiRequest<GroupsListResponse>(`/api/saas/groups?${qs.toString()}`);
      setItems(data.items || []);
      setTotal(data.total ?? 0);
      setAllTotal(data.all_total ?? data.total ?? 0);
      setUntaggedCount(data.untagged_count ?? 0);
      setWithPoliciesCount(data.with_policies_count ?? 0);
      setTagCounts(data.tag_counts || []);
      onTotalChange?.(data.all_total ?? data.total ?? 0);
    } catch (e) {
      notify((e as Error).message || "加载群/频道库失败", "danger");
    } finally {
      setLoading(false);
    }
  }, [debouncedQuery, kindFilter, notify, onTotalChange, onlyWithPolicies, pageIdx, pageSize, permFilter, selectedTags, showUntagged]);

  useEffect(() => {
    void fetchGroups();
  }, [fetchGroups]);

  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const pageIds = useMemo(() => items.map((i) => i.id), [items]);
  const allPageSelected = pageIds.length > 0 && pageIds.every((id) => selectedSet.has(id));
  const selectedItemsOnPage = useMemo(() => items.filter((i) => selectedSet.has(i.id)), [items, selectedSet]);
  const tagColorMap = useMemo(() => new Map(tagCounts.map((t) => [t.name, t.color || "#0F6CBD"])), [tagCounts]);

  const toggleSelectOne = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const toggleSelectPage = () => {
    if (allPageSelected) {
      const pageSet = new Set(pageIds);
      setSelectedIds((prev) => prev.filter((id) => !pageSet.has(id)));
    } else {
      setSelectedIds((prev) => Array.from(new Set([...prev, ...pageIds])));
    }
  };

  const toggleFilterTag = (name: string) => {
    setPageIdx(0);
    setSelectedTags((prev) => (prev.includes(name) ? prev.filter((t) => t !== name) : [...prev, name]));
  };

  const handleAddGroupManual = async () => {
    const link = newGroupLink.trim();
    if (!link) return;
    try {
      await apiRequest("/api/saas/groups", {
        method: "POST",
        body: JSON.stringify({ link, list_type: "手动添加", tags: selectedTags }),
      });
      setNewGroupLink("");
      notify("已添加到群/频道库", "ok");
      await fetchGroups();
    } catch (e) {
      notify((e as Error).message, "danger");
    }
  };

  const handleUploadList = async (files: FileList | null) => {
    if (!files || !files.length) return;
    setUploading(true);
    try {
      const res = await uploadTargetListFile("groups", files[0]);
      notify(`已上传「${res.filename}」，导入 ${res.imported} 条群/频道`, "ok");
      await fetchGroups();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setUploading(false);
    }
  };

  const handleRefreshOne = async (g: GroupResourceItem) => {
    setRefreshingId(g.id);
    try {
      const r = await apiRequest<{ title?: string; member_count?: number; permission?: string }>(
        `/api/saas/groups/${g.id}/refresh`,
        { method: "POST" },
      );
      notify(`已探测「${r.title || g.title}」· ${r.member_count ?? g.member_count} 人 · ${r.permission || g.permission}`, "ok");
      await fetchGroups();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setRefreshingId(null);
    }
  };

  // --- Single Item Edit ---
  const openEditModal = (g: GroupResourceItem) => {
    setEditItem(g);
    setEditTitle(g.title || "");
    setEditLink(g.link || "");
    setEditKind(g.kind || "group");
    setEditLang(g.language || "");
    setEditPerm(g.permission || "可发言");
    setEditListType(g.list_type || "");
    setEditNote(g.note || "");
    setEditTags(Array.isArray(g.tags) ? [...g.tags] : []);
    setEditNewTagInput("");
  };

  const handleSaveEdit = async () => {
    if (!editItem) return;
    setEditSaving(true);
    try {
      await apiRequest(`/api/saas/groups/${editItem.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          title: editTitle.trim(),
          link: editLink.trim(),
          kind: editKind,
          language: editLang.trim(),
          permission: editPerm,
          list_type: editListType.trim(),
          note: editNote.trim(),
          tags: editTags,
        }),
      });
      notify("群/频道信息已保存", "ok");
      setEditItem(null);
      await fetchGroups();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setEditSaving(false);
    }
  };

  // --- Group Restriction Policies ---
  const openPoliciesModal = (g: GroupResourceItem) => {
    setPolicyGroup(g);
    setPolEditId(null);
    setPolRuleKey("content.photo");
    setPolAction("warn");
    setPolParamVal("");
    setPolExpiresAt("");
    setPolNote("");
  };

  const startEditPolicy = (p: GroupPolicyItem) => {
    setPolEditId(p.id);
    setPolRuleKey(p.rule_key || "other");
    setPolAction((p.action as "warn" | "exclude" | "cooldown" | "fallback") || "warn");
    const opt = POLICY_OPTION_MAP.get(p.rule_key);
    setPolParamVal(opt?.paramField && p.params?.[opt.paramField.key] ? String(p.params[opt.paramField.key]) : "");
    setPolExpiresAt(p.expires_at ? p.expires_at.slice(0, 16) : "");
    setPolNote(p.note || "");
  };

  const handleSavePolicy = async () => {
    if (!policyGroup) return;
    setPolSaving(true);
    try {
      const opt = POLICY_OPTION_MAP.get(polRuleKey);
      const params: Record<string, number> = {};
      if (opt?.paramField && polParamVal.trim()) {
        const n = Number(polParamVal.trim());
        if (Number.isFinite(n) && n > 0) params[opt.paramField.key] = Math.round(n);
      }
      const updated = await apiRequest<GroupResourceItem>(`/api/saas/groups/${policyGroup.id}/policies`, {
        method: "POST",
        body: JSON.stringify({
          id: polEditId || undefined,
          rule_key: polRuleKey,
          action: polAction,
          params,
          note: polNote.trim(),
          expires_at: polExpiresAt.trim() ? new Date(polExpiresAt).toISOString() : null,
          enabled: true,
        }),
      });
      setPolicyGroup(updated);
      setPolEditId(null);
      setPolParamVal("");
      setPolExpiresAt("");
      setPolNote("");
      notify("群限制标签已保存", "ok");
      await fetchGroups();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setPolSaving(false);
    }
  };

  const handleDeletePolicy = (p: GroupPolicyItem) => {
    if (!policyGroup) return;
    askConfirm({
      title: "确认移除群限制标签",
      message: `确定移除「${policyGroup.title}」的限制规则「${formatPolicySummary(p)}」吗？`,
      confirmLabel: "移除限制",
      onConfirm: async () => {
        const updated = await apiRequest<GroupResourceItem>(
          `/api/saas/groups/${policyGroup.id}/policies/${encodeURIComponent(p.id)}`,
          { method: "DELETE" },
        );
        setPolicyGroup(updated);
        notify("已移除该群限制标签", "ok");
        await fetchGroups();
      },
    });
  };

  // --- Batch Actions ---
  const handleBulkRefresh = async () => {
    if (!selectedIds.length) return;
    setBulkBusy("refresh");
    try {
      const res = await apiRequest<{ ok_count: number; failed_count: number }>("/api/saas/groups/bulk-refresh", {
        method: "POST",
        body: JSON.stringify({ group_ids: selectedIds }),
      });
      notify(`批量探测完成：成功 ${res.ok_count} 条，失败 ${res.failed_count} 条`, res.failed_count > 0 ? "warn" : "ok");
      await fetchGroups();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setBulkBusy(null);
    }
  };

  const handleBulkCollectLinks = async () => {
    if (!selectedIds.length) return;
    setBulkBusy("collect");
    try {
      const res = await apiRequest<{ ok_count: number; failed_count: number; found_total: number; created_total: number }>(
        "/api/saas/groups/bulk-collect-links",
        {
          method: "POST",
          body: JSON.stringify({ group_ids: selectedIds, max_messages: 60 }),
        },
      );
      notify(
        `批量采集完成：扫描 ${res.ok_count} 个源，发现 ${res.found_total} 条链接，新入库 ${res.created_total} 条`,
        res.failed_count > 0 ? "warn" : "ok",
      );
      await fetchGroups();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setBulkBusy(null);
    }
  };

  const handleExportSelectedLinks = () => {
    const rows = selectedItemsOnPage.length ? selectedItemsOnPage : items;
    if (!rows.length) return;
    const content = rows.map((r) => r.link).filter(Boolean).join("\n");
    downloadBlob(`tg_group_links_${rows.length}.txt`, content, "text/plain;charset=utf-8");
    notify(`已导出 ${rows.length} 条群链接 (.txt)`, "ok");
  };

  const handleExportSelectedCsv = () => {
    const rows = selectedItemsOnPage.length ? selectedItemsOnPage : items;
    if (!rows.length) return;
    const header = ["名称", "链接", "类型", "语言", "成员数", "发言权限", "来源", "标签", "限制标签", "备注"];
    const lines = [
      header.map(csvCell).join(","),
      ...rows.map((r) =>
        [
          r.title,
          r.link,
          r.kind === "channel" ? "频道" : "群组",
          r.language || "",
          r.member_count,
          r.permission,
          r.list_type,
          (r.tags || []).join(" | "),
          (r.manual_policies || []).map(formatPolicySummary).join(" ; "),
          r.note || "",
        ]
          .map(csvCell)
          .join(","),
      ),
    ];
    downloadBlob(`tg_groups_export_${rows.length}.csv`, "\uFEFF" + lines.join("\r\n"), "text/csv;charset=utf-8");
    notify(`已导出 ${rows.length} 条群/频道数据 (.csv)`, "ok");
  };

  const handleSubmitBulkTags = async () => {
    if (!bulkTagMode || !selectedIds.length) return;
    const extra = bulkTagCustom
      .split(/[,，\n]/)
      .map((s) => s.trim())
      .filter(Boolean);
    const finalTags = Array.from(new Set([...bulkTagPicked, ...(bulkTagMode === "add" ? extra : [])]));
    if (!finalTags.length) {
      notify("请至少选择或输入 1 个标签", "warn");
      return;
    }
    setBulkBusy("tags");
    try {
      const res = await apiRequest<{ updated: number; matched: number }>("/api/saas/groups/bulk-tags", {
        method: "POST",
        body: JSON.stringify({ group_ids: selectedIds, tags: finalTags, mode: bulkTagMode }),
      });
      notify(
        `${bulkTagMode === "add" ? "批量添加标签" : "批量移除标签"}完成：更新 ${res.updated}/${res.matched} 条`,
        "ok",
      );
      setBulkTagMode(null);
      setBulkTagPicked([]);
      setBulkTagCustom("");
      await fetchGroups();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setBulkBusy(null);
    }
  };

  const handleBulkClearProfile = () => {
    if (!selectedIds.length) return;
    askConfirm({
      title: "确认清空群画像",
      message: `确定清空已选 ${selectedIds.length} 条群/频道的 AI 画像与智能分类记录吗？`,
      detail: "不会删除群资源或已有手动标签。",
      confirmLabel: "确认清空",
      tone: "warn",
      onConfirm: async () => {
        setBulkBusy("clearProfile");
        try {
          const res = await apiRequest<{ cleared: number }>("/api/saas/groups/bulk-clear-profile", {
            method: "POST",
            body: JSON.stringify({ group_ids: selectedIds }),
          });
          notify(`已清空 ${res.cleared} 条群画像`, "ok");
          await fetchGroups();
        } finally {
          setBulkBusy(null);
        }
      },
    });
  };

  const handleBulkAiTag = async () => {
    if (!selectedIds.length) return;
    setBulkBusy("aiTag");
    try {
      const res = await apiRequest<{ tagged: number; tokens?: number }>("/api/saas/groups/bulk-ai-tag", {
        method: "POST",
        body: JSON.stringify({ group_ids: selectedIds.slice(0, 40) }),
      });
      notify(`AI 智能标签完成：成功打标 ${res.tagged} 条${res.tokens ? `（消耗 ${res.tokens} tokens）` : ""}`, "ok");
      await fetchGroups();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setBulkBusy(null);
    }
  };

  const handleBulkDelete = () => {
    if (!selectedIds.length) return;
    askConfirm({
      title: "确认批量删除群/频道",
      message: `确定要永久删除已选中的 ${selectedIds.length} 条群/频道资源吗？`,
      detail: "删除后将无法恢复（不会退出 Telegram 账号已加入的实际群组）。",
      confirmLabel: `删除 ${selectedIds.length} 条`,
      onConfirm: async () => {
        setBulkBusy("delete");
        try {
          const res = await apiRequest<{ deleted: number }>("/api/saas/groups/bulk-delete", {
            method: "POST",
            body: JSON.stringify({ group_ids: selectedIds }),
          });
          setSelectedIds([]);
          notify(`已批量删除 ${res.deleted} 条群/频道`, "ok");
          await fetchGroups();
        } finally {
          setBulkBusy(null);
        }
      },
    });
  };

  // --- Tag Catalog CRUD ---
  const handleCreateTag = async () => {
    const name = newTagName.trim();
    if (!name) return;
    try {
      await apiRequest("/api/saas/group-tags", {
        method: "POST",
        body: JSON.stringify({ name, color: newTagColor }),
      });
      setNewTagName("");
      notify(`已创建标签「${name}」`, "ok");
      await fetchGroups();
    } catch (e) {
      notify((e as Error).message, "danger");
    }
  };

  const handleSaveTagRename = async (tagId: string) => {
    if (!editingTagName.trim()) return;
    try {
      await apiRequest(`/api/saas/group-tags/${encodeURIComponent(tagId)}`, {
        method: "PATCH",
        body: JSON.stringify({ name: editingTagName.trim(), color: editingTagColor }),
      });
      setEditingTagId(null);
      notify("标签已更新并同步至关联群资源", "ok");
      await fetchGroups();
    } catch (e) {
      notify((e as Error).message, "danger");
    }
  };

  const handleDeleteTag = (tag: GroupTagItem) => {
    askConfirm({
      title: "确认删除标签",
      message: `确定删除标签「${tag.name}」吗？`,
      detail: `当前有 ${tag.count} 条群/频道使用了该标签，删除后会同步从这些群中移除该标签。`,
      confirmLabel: "确认删除",
      onConfirm: async () => {
        await apiRequest(`/api/saas/group-tags/${encodeURIComponent(tag.id)}`, { method: "DELETE" });
        setSelectedTags((prev) => prev.filter((x) => x !== tag.name));
        notify(`已删除标签「${tag.name}」`, "ok");
        await fetchGroups();
      },
    });
  };

  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const activePolicyOpt = POLICY_OPTION_MAP.get(polRuleKey);
  const hasActiveFilters = Boolean(
    debouncedQuery || kindFilter !== "all" || permFilter !== "all" || selectedTags.length || showUntagged || onlyWithPolicies,
  );

  return (
    <div style={{ display: "grid", gap: 11 }}>
      {/* Row 1: Top Action & Search Bar */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <div style={{ display: "flex", gap: 6, flex: 1, minWidth: isMobile ? "100%" : 260 }}>
          <input
            className="input mono"
            value={newGroupLink}
            onChange={(e) => setNewGroupLink(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void handleAddGroupManual();
            }}
            placeholder="添加 @群用户名 或 https://t.me/... 回车"
          />
          <button className="btn btn-sm btn-primary" onClick={() => void handleAddGroupManual()}>
            添加群
          </button>
          <label className="btn btn-sm" style={{ cursor: "pointer", whiteSpace: "nowrap" }}>
            {uploading ? "上传中..." : "批量上传"}
            <input
              type="file"
              accept=".txt,.csv"
              hidden
              onChange={(e) => {
                void handleUploadList(e.target.files);
                e.target.value = "";
              }}
            />
          </label>
        </div>

        <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap", width: isMobile ? "100%" : "auto" }}>
          <input
            className="input input-sm"
            style={{ width: isMobile ? "100%" : 195 }}
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder={`搜索 ${allTotal.toLocaleString()} 条群/频道...`}
          />
          <select
            className="select"
            style={{ width: isMobile ? "calc(50% - 3px)" : 98, height: 32, fontSize: 12 }}
            value={kindFilter}
            onChange={(e) => {
              setKindFilter(e.target.value);
              setPageIdx(0);
            }}
          >
            <option value="all">全部类型</option>
            <option value="group">群组</option>
            <option value="channel">频道</option>
            <option value="other">其他</option>
          </select>
          <select
            className="select"
            style={{ width: isMobile ? "calc(50% - 3px)" : 108, height: 32, fontSize: 12 }}
            value={permFilter}
            onChange={(e) => {
              setPermFilter(e.target.value);
              setPageIdx(0);
            }}
          >
            <option value="all">全部权限</option>
            <option value="可发言">可发言</option>
            <option value="禁言/受限">禁言/受限</option>
            <option value="禁言/仅浏览">禁言/仅浏览</option>
            <option value="待核验">待核验</option>
          </select>
          <button className="btn btn-sm" onClick={() => setTagMgrOpen(true)}>
            管理标签 ({tagCounts.length})
          </button>
        </div>
      </div>

      {/* Row 2: Tag Cloud & Filter Panel (matching desktop screenshot) */}
      <div className="card" style={{ padding: isMobile ? 10 : 12, display: "grid", gap: 9 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap", fontSize: 12.5 }}>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer", userSelect: "none" }}>
              <input
                type="checkbox"
                checked={showUntagged}
                onChange={(e) => {
                  setShowUntagged(e.target.checked);
                  setPageIdx(0);
                }}
              />
              <span>显示未打标签</span>
              <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>
                ({untaggedCount.toLocaleString()})
              </span>
            </label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer", userSelect: "none" }}>
              <input
                type="checkbox"
                checked={onlyWithPolicies}
                onChange={(e) => {
                  setOnlyWithPolicies(e.target.checked);
                  setPageIdx(0);
                }}
              />
              <span>仅看有限制标签</span>
              <span className="mono" style={{ fontSize: 11, color: "var(--warn)" }}>
                ({withPoliciesCount})
              </span>
            </label>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            {hasActiveFilters && (
              <button
                className="btn btn-sm btn-ghost"
                onClick={() => {
                  setSearchText("");
                  setDebouncedQuery("");
                  setKindFilter("all");
                  setPermFilter("all");
                  setSelectedTags([]);
                  setShowUntagged(false);
                  setOnlyWithPolicies(false);
                  setPageIdx(0);
                }}
              >
                清空筛选
              </button>
            )}
            {isMobile && tagCounts.length > 0 && (
              <button className="btn btn-sm" onClick={() => setMobileTagsExpanded((v) => !v)}>
                {mobileTagsExpanded ? "收起标签" : `标签筛选 (${tagCounts.length})`}
              </button>
            )}
          </div>
        </div>

        {(!isMobile || mobileTagsExpanded || selectedTags.length > 0) && tagCounts.length > 0 && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {tagCounts.map((tag) => {
              const active = selectedTags.includes(tag.name);
              return (
                <button
                  key={tag.id}
                  type="button"
                  onClick={() => toggleFilterTag(tag.name)}
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 5,
                    padding: "4px 10px",
                    borderRadius: 999,
                    fontSize: 12,
                    cursor: "pointer",
                    border: active ? "1px solid var(--brand)" : "1px solid var(--border)",
                    background: active ? "var(--brand-tint)" : "var(--surface-1)",
                    color: active ? "var(--brand)" : "var(--ink)",
                    fontWeight: active ? 600 : 400,
                    transition: "all 0.14s ease",
                  }}
                >
                  {tag.is_system ? (
                    <span style={{ fontSize: 10.5, opacity: 0.7 }} title="系统内置标签">
                      🔒
                    </span>
                  ) : (
                    <span
                      style={{
                        width: 7,
                        height: 7,
                        borderRadius: "50%",
                        background: tag.color || "#0F6CBD",
                        flexShrink: 0,
                      }}
                    />
                  )}
                  <span>{tag.name}</span>
                  <span className="mono" style={{ fontSize: 11, opacity: 0.72 }}>
                    ({tag.count})
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Row 3: Contextual Batch Operations Bar (matching desktop screenshot!) */}
      {selectedIds.length > 0 && (
        <div
          className="card"
          style={{
            padding: "9px 12px",
            background: "var(--brand-tint)",
            border: "1px solid var(--brand)",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
            flexWrap: "wrap",
          }}
        >
          <strong style={{ fontSize: 12.5, color: "var(--brand)", whiteSpace: "nowrap" }}>
            已选 {selectedIds.length} 条
          </strong>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
            <button className="btn btn-sm" disabled={bulkBusy !== null} onClick={() => void handleBulkRefresh()}>
              {bulkBusy === "refresh" ? "探测中..." : `批量探测选中 (${selectedIds.length})`}
            </button>
            <button className="btn btn-sm" disabled={bulkBusy !== null} onClick={() => void handleBulkCollectLinks()}>
              {bulkBusy === "collect" ? "采集中..." : "批量采集频道群链接"}
            </button>
            <button className="btn btn-sm" onClick={handleExportSelectedLinks}>
              仅导出选中群链接
            </button>
            <button className="btn btn-sm" onClick={handleExportSelectedCsv}>
              导出选中
            </button>
            <button
              className="btn btn-sm"
              disabled={bulkBusy !== null}
              onClick={() => {
                setBulkTagPicked([]);
                setBulkTagCustom("");
                setBulkTagMode("add");
              }}
            >
              批量添加标签
            </button>
            <button
              className="btn btn-sm"
              disabled={bulkBusy !== null}
              onClick={() => {
                setBulkTagPicked([]);
                setBulkTagCustom("");
                setBulkTagMode("remove");
              }}
            >
              批量移除标签
            </button>
            <button className="btn btn-sm" disabled={bulkBusy !== null} onClick={handleBulkClearProfile}>
              清空画像
            </button>
            <button
              className="btn btn-sm"
              style={{ borderColor: "var(--ai-cyan)", color: "var(--ai-cyan)" }}
              disabled={bulkBusy !== null}
              onClick={() => void handleBulkAiTag()}
            >
              {bulkBusy === "aiTag" ? "AI 分析中..." : "AI 智能标签"}
            </button>
            <button className="btn btn-sm btn-danger" disabled={bulkBusy !== null} onClick={handleBulkDelete}>
              批量删除
            </button>
            <button className="btn btn-sm btn-ghost" onClick={() => setSelectedIds([])}>
              取消选择
            </button>
          </div>
        </div>
      )}

      {/* Row 4: Summary & Select-All Bar */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 12, color: "var(--ink-3)" }}>
        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer", color: "var(--ink-2)" }}>
          <input type="checkbox" checked={allPageSelected} onChange={toggleSelectPage} />
          <span>全选当前页 ({items.length})</span>
        </label>
        <div>
          {loading ? "加载中..." : `筛选命中 ${total.toLocaleString()} 条 · 第 ${pageIdx + 1}/${totalPages} 页`}
        </div>
      </div>

      {/* Row 5: Resource List (PC Table / Mobile Cards) */}
      {items.length === 0 && !loading ? (
        <div className="card" style={{ textAlign: "center", padding: 30, color: "var(--ink-3)" }}>
          {hasActiveFilters
            ? "当前筛选条件下没有匹配的群/频道，试试放宽筛选或清空标签"
            : "暂无群资产，可手动添加链接、批量上传，或在账号库上线账号后同步已加入的群"}
        </div>
      ) : isMobile ? (
        <div className="mb-card-list">
          {items.map((g) => {
            const checked = selectedSet.has(g.id);
            const polCount = g.active_policy_count ?? (g.manual_policies?.length || 0);
            const polTip = (g.manual_policies || []).map(formatPolicySummary).join("\n");
            return (
              <div
                key={g.id}
                className="mb-item-card"
                style={{ borderColor: checked ? "var(--brand)" : undefined, gap: 8 }}
              >
                <div style={{ display: "flex", alignItems: "flex-start", gap: 8 }}>
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggleSelectOne(g.id)}
                    style={{ marginTop: 3 }}
                  />
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
                      <strong style={{ fontSize: 13.5, wordBreak: "break-word" }}>{g.title}</strong>
                      <span className="pill" style={{ height: 18, fontSize: 10 }}>
                        {g.kind === "channel" ? "频道" : "群组"}
                      </span>
                      {g.language && (
                        <span className="pill mono" style={{ height: 18, fontSize: 10 }}>
                          {g.language}
                        </span>
                      )}
                    </div>
                    <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 2, wordBreak: "break-all" }}>
                      {g.link} · {g.member_count.toLocaleString()} 人
                    </div>
                    {g.note && (
                      <div style={{ fontSize: 11.5, color: "var(--ink-2)", marginTop: 3 }}>{g.note}</div>
                    )}
                  </div>
                </div>

                <div style={{ display: "flex", gap: 5, flexWrap: "wrap", alignItems: "center" }}>
                  <span className={`pill ${g.permission === "可发言" ? "ok" : "warn"}`}>{g.permission}</span>
                  {(g.tags || []).map((t) => (
                    <span
                      key={t}
                      className="pill"
                      style={{
                        borderColor: tagColorMap.get(t) || "var(--border)",
                        color: tagColorMap.get(t) || "var(--ink)",
                      }}
                    >
                      {t}
                    </span>
                  ))}
                  {polCount > 0 && (
                    <span className="pill warn" title={polTip} onClick={() => openPoliciesModal(g)} style={{ cursor: "pointer" }}>
                      限制 {polCount}
                    </span>
                  )}
                </div>

                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <button className="btn btn-sm" style={{ flex: 1 }} onClick={() => openPoliciesModal(g)}>
                    群限制{polCount > 0 ? ` (${polCount})` : ""}
                  </button>
                  <button className="btn btn-sm" style={{ flex: 1 }} onClick={() => openEditModal(g)}>
                    编辑
                  </button>
                  <button
                    className="btn btn-sm"
                    disabled={refreshingId === g.id}
                    onClick={() => void handleRefreshOne(g)}
                  >
                    {refreshingId === g.id ? "..." : "探测"}
                  </button>
                  <button
                    className="btn btn-sm btn-danger"
                    onClick={() =>
                      askConfirm({
                        title: "确认删除群资源",
                        message: `确定要从群库移除「${g.title}」吗？`,
                        detail: `链接：${g.link}。移除后无法恢复，不会退出账号在 Telegram 中已加入的群。`,
                        confirmLabel: "确认删除",
                        onConfirm: async () => {
                          await apiRequest(`/api/saas/groups/${g.id}`, { method: "DELETE" });
                          notify("已删除群资源", "ok");
                          await fetchGroups();
                        },
                      })
                    }
                  >
                    删
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="table-box">
          <div
            className="table-row head"
            style={{ gridTemplateColumns: "32px minmax(220px, 1.8fr) 82px 92px minmax(140px, 1.1fr) 86px 175px" }}
          >
            <span>
              <input type="checkbox" checked={allPageSelected} onChange={toggleSelectPage} />
            </span>
            <span>群/频道名称与链接</span>
            <span>成员数</span>
            <span>发言权限</span>
            <span>标签</span>
            <span>群限制</span>
            <span style={{ textAlign: "right" }}>操作</span>
          </div>
          {items.map((g) => {
            const checked = selectedSet.has(g.id);
            const polCount = g.active_policy_count ?? (g.manual_policies?.length || 0);
            const polTip =
              polCount > 0
                ? (g.manual_policies || []).map(formatPolicySummary).join("\n")
                : "点击为该群添加发言/内容/频率等限制标签";
            const aiSug = (g.ai_profile as Record<string, string> | undefined)?.suggested_tag;
            return (
              <div
                key={g.id}
                className="table-row"
                style={{
                  gridTemplateColumns: "32px minmax(220px, 1.8fr) 82px 92px minmax(140px, 1.1fr) 86px 175px",
                  background: checked ? "var(--brand-tint)" : undefined,
                }}
              >
                <div>
                  <input type="checkbox" checked={checked} onChange={() => toggleSelectOne(g.id)} />
                </div>
                <div style={{ minWidth: 0 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <span
                      className={`pill ${g.kind === "channel" ? "brand" : ""}`}
                      style={{ height: 18, fontSize: 10, padding: "0 6px", flexShrink: 0 }}
                    >
                      {g.kind === "channel" ? "频道" : "群"}
                    </span>
                    <strong
                      style={{
                        fontSize: 13,
                        whiteSpace: "nowrap",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        cursor: "pointer",
                      }}
                      title={g.title}
                      onClick={() => openEditModal(g)}
                    >
                      {g.title}
                    </strong>
                    {g.language && (
                      <span className="mono" style={{ fontSize: 10.5, color: "var(--ink-3)", flexShrink: 0 }}>
                        {g.language}
                      </span>
                    )}
                    {aiSug && (
                      <span className="pill ai" style={{ height: 18, fontSize: 10, flexShrink: 0 }} title="AI 画像建议标签">
                        AI:{aiSug}
                      </span>
                    )}
                  </div>
                  <div
                    className="mono"
                    style={{
                      fontSize: 11.5,
                      color: "var(--ink-3)",
                      marginTop: 2,
                      whiteSpace: "nowrap",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                    }}
                    title={g.note ? `${g.link} | 备注：${g.note}` : g.link}
                  >
                    {g.link}
                    {g.note ? ` · ${g.note}` : ""}
                  </div>
                </div>
                <div className="mono" style={{ fontSize: 12.5 }}>
                  {g.member_count.toLocaleString()}
                </div>
                <div>
                  <span className={`pill ${g.permission === "可发言" ? "ok" : "warn"}`} style={{ fontSize: 11 }}>
                    {g.permission}
                  </span>
                </div>
                <div style={{ display: "flex", gap: 4, flexWrap: "wrap", minWidth: 0 }}>
                  {(g.tags || []).length === 0 ? (
                    <span style={{ fontSize: 11.5, color: "var(--ink-3)" }}>未打标签</span>
                  ) : (
                    (g.tags || []).slice(0, 4).map((t) => (
                      <span
                        key={t}
                        className="pill"
                        style={{
                          height: 20,
                          fontSize: 11,
                          borderColor: tagColorMap.get(t) || "var(--border)",
                          color: tagColorMap.get(t) || "var(--ink)",
                        }}
                      >
                        {t}
                      </span>
                    ))
                  )}
                  {(g.tags || []).length > 4 && (
                    <span className="pill" style={{ height: 20, fontSize: 10.5 }}>
                      +{(g.tags || []).length - 4}
                    </span>
                  )}
                </div>
                <div>
                  <button
                    className={`btn btn-sm ${polCount > 0 ? "" : "btn-ghost"}`}
                    style={
                      polCount > 0
                        ? {
                            borderColor: "var(--warn)",
                            color: "var(--warn)",
                            background: "var(--warn-tint)",
                            fontWeight: 600,
                          }
                        : undefined
                    }
                    title={polTip}
                    onClick={() => openPoliciesModal(g)}
                  >
                    {polCount > 0 ? `限制 ${polCount}` : "+ 限制"}
                  </button>
                </div>
                <div style={{ display: "flex", justifyContent: "flex-end", gap: 4 }}>
                  <button className="btn btn-sm" onClick={() => openEditModal(g)}>
                    编辑
                  </button>
                  <button
                    className="btn btn-sm btn-ghost"
                    disabled={refreshingId === g.id}
                    onClick={() => void handleRefreshOne(g)}
                  >
                    {refreshingId === g.id ? "..." : "探测"}
                  </button>
                  <button
                    className="btn btn-sm btn-danger"
                    onClick={() =>
                      askConfirm({
                        title: "确认删除群资源",
                        message: `确定要从群库移除「${g.title}」吗？`,
                        detail: `链接：${g.link}。移除后无法恢复，但不会退出账号在 Telegram 中已加入的群。`,
                        confirmLabel: "确认删除",
                        onConfirm: async () => {
                          await apiRequest(`/api/saas/groups/${g.id}`, { method: "DELETE" });
                          notify("已删除群资源", "ok");
                          await fetchGroups();
                        },
                      })
                    }
                  >
                    删
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Row 6: Pagination Bar */}
      {total > 0 && (
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", paddingTop: 4 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: "var(--ink-2)" }}>
            <span>每页</span>
            <select
              className="select"
              style={{ width: 72, height: 28, fontSize: 12 }}
              value={pageSize}
              onChange={(e) => {
                setPageSize(Number(e.target.value));
                setPageIdx(0);
              }}
            >
              <option value={50}>50</option>
              <option value={100}>100</option>
              <option value={200}>200</option>
            </select>
            <span>条 · 共 {total.toLocaleString()} 条</span>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <button className="btn btn-sm" disabled={pageIdx <= 0} onClick={() => setPageIdx((p) => Math.max(0, p - 1))}>
              上一页
            </button>
            <span className="mono" style={{ fontSize: 12 }}>
              {pageIdx + 1} / {totalPages}
            </span>
            <button
              className="btn btn-sm"
              disabled={pageIdx + 1 >= totalPages}
              onClick={() => setPageIdx((p) => Math.min(totalPages - 1, p + 1))}
            >
              下一页
            </button>
          </div>
        </div>
      )}

      {/* MODAL 1: Single Group Edit Modal */}
      {editItem && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 600 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <div>
                <strong>编辑群 / 频道信息</strong>
                <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
                  {editItem.link}
                </div>
              </div>
              <button className="btn btn-sm btn-ghost" onClick={() => setEditItem(null)}>
                ✕
              </button>
            </div>
            <div className="modal-body" style={{ display: "grid", gap: 11 }}>
              <div>
                <label className="field-label">群 / 频道名称</label>
                <input className="input" value={editTitle} onChange={(e) => setEditTitle(e.target.value)} />
              </div>
              <div>
                <label className="field-label">链接或 @用户名</label>
                <input className="input mono" value={editLink} onChange={(e) => setEditLink(e.target.value)} />
              </div>
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr 1fr" }}>
                <div>
                  <label className="field-label">类型</label>
                  <select className="select" value={editKind} onChange={(e) => setEditKind(e.target.value)}>
                    <option value="group">群组</option>
                    <option value="channel">频道</option>
                    <option value="other">其他</option>
                  </select>
                </div>
                <div>
                  <label className="field-label">发言权限</label>
                  <select className="select" value={editPerm} onChange={(e) => setEditPerm(e.target.value)}>
                    <option value="可发言">可发言</option>
                    <option value="禁言/受限">禁言/受限</option>
                    <option value="禁言/仅浏览">禁言/仅浏览</option>
                    <option value="待核验">待核验</option>
                  </select>
                </div>
                <div>
                  <label className="field-label">语言</label>
                  <input className="input" value={editLang} onChange={(e) => setEditLang(e.target.value)} placeholder="例如 zh / en" />
                </div>
              </div>
              <div>
                <label className="field-label">来源分组</label>
                <input className="input" value={editListType} onChange={(e) => setEditListType(e.target.value)} />
              </div>
              <div>
                <label className="field-label">所属标签（点击勾选，已选 {editTags.length} 个）</label>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6, maxHeight: 150, overflowY: "auto", padding: 8, borderRadius: 8, border: "1px solid var(--border)", background: "var(--surface-2)" }}>
                  {tagCounts.map((t) => {
                    const on = editTags.includes(t.name);
                    return (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() =>
                          setEditTags((prev) => (prev.includes(t.name) ? prev.filter((x) => x !== t.name) : [...prev, t.name]))
                        }
                        style={{
                          padding: "3px 9px",
                          borderRadius: 999,
                          fontSize: 12,
                          cursor: "pointer",
                          border: on ? "1px solid var(--brand)" : "1px solid var(--border)",
                          background: on ? "var(--brand)" : "var(--surface-1)",
                          color: on ? "#fff" : "var(--ink)",
                        }}
                      >
                        {t.name}
                      </button>
                    );
                  })}
                </div>
                <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
                  <input
                    className="input input-sm"
                    value={editNewTagInput}
                    onChange={(e) => setEditNewTagInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && editNewTagInput.trim()) {
                        const tn = editNewTagInput.trim();
                        if (!editTags.includes(tn)) setEditTags((p) => [...p, tn]);
                        setEditNewTagInput("");
                      }
                    }}
                    placeholder="输入新标签名后回车或点击添加..."
                  />
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      const tn = editNewTagInput.trim();
                      if (tn && !editTags.includes(tn)) setEditTags((p) => [...p, tn]);
                      setEditNewTagInput("");
                    }}
                  >
                    + 加标签
                  </button>
                </div>
              </div>
              <div>
                <label className="field-label">备注</label>
                <textarea className="textarea" rows={2} value={editNote} onChange={(e) => setEditNote(e.target.value)} placeholder="记录群特征、管理员规则、推广效果等..." />
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setEditItem(null)}>
                取消
              </button>
              <button className="btn btn-primary" disabled={editSaving} onClick={() => void handleSaveEdit()}>
                {editSaving ? "保存中..." : "保存修改"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 2: Group Restriction Policies Modal (21 desktop rules) */}
      {policyGroup && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 660 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <div>
                <strong>群限制标签管理</strong>
                <div style={{ fontSize: 12, color: "var(--ink-3)", marginTop: 2 }}>
                  {policyGroup.title} · <span className="mono">{policyGroup.link}</span>
                </div>
              </div>
              <button className="btn btn-sm btn-ghost" onClick={() => setPolicyGroup(null)}>
                ✕
              </button>
            </div>
            <div className="modal-body" style={{ display: "grid", gap: 14 }}>
              {/* Existing policies list */}
              <div style={{ display: "grid", gap: 7 }}>
                <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                  当前已配置限制（{(policyGroup.manual_policies || []).length} 条）
                </div>
                {(policyGroup.manual_policies || []).length === 0 ? (
                  <div style={{ fontSize: 12, color: "var(--ink-3)", padding: 12, borderRadius: 8, background: "var(--surface-2)", textAlign: "center" }}>
                    暂未配置群限制标签，可在下方添加（支持 21 种内容 / 频率 / 群组性质规则）
                  </div>
                ) : (
                  <div style={{ display: "grid", gap: 6, maxHeight: 220, overflowY: "auto" }}>
                    {(policyGroup.manual_policies || []).map((p) => (
                      <div
                        key={p.id}
                        style={{
                          padding: "8px 10px",
                          borderRadius: 8,
                          border: polEditId === p.id ? "1px solid var(--brand)" : "1px solid var(--border)",
                          background: "var(--surface-2)",
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: 8,
                          flexWrap: "wrap",
                        }}
                      >
                        <div style={{ minWidth: 0, flex: 1 }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                            <span className="pill warn">{formatPolicySummary(p)}</span>
                            <span className="pill" style={{ height: 19, fontSize: 10.5 }}>
                              {p.origin === "auto" ? "系统自动识别" : "人工标记"}
                            </span>
                            {p.expires_at && (
                              <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>
                                到期 {p.expires_at.slice(0, 16).replace("T", " ")}
                              </span>
                            )}
                          </div>
                          {p.note && <div style={{ fontSize: 11.5, color: "var(--ink-2)", marginTop: 4 }}>{p.note}</div>}
                        </div>
                        <div style={{ display: "flex", gap: 5 }}>
                          <button className="btn btn-sm" onClick={() => startEditPolicy(p)}>
                            编辑
                          </button>
                          <button className="btn btn-sm btn-danger" onClick={() => handleDeletePolicy(p)}>
                            移除
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Add / Edit Policy Form */}
              <div style={{ padding: 12, borderRadius: 10, border: "1px solid var(--border)", background: "var(--surface-1)", display: "grid", gap: 10 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong style={{ fontSize: 12.5 }}>{polEditId ? "编辑限制规则" : "新增限制规则"}</strong>
                  {polEditId && (
                    <button
                      className="btn btn-sm btn-ghost"
                      onClick={() => {
                        setPolEditId(null);
                        setPolNote("");
                        setPolParamVal("");
                        setPolExpiresAt("");
                      }}
                    >
                      切换为新增
                    </button>
                  )}
                </div>
                <div style={{ display: "grid", gap: 9, gridTemplateColumns: isMobile ? "1fr" : "1.3fr 1fr" }}>
                  <div>
                    <label className="field-label">限制规则类型（21 项全量支持）</label>
                    <select className="select" value={polRuleKey} onChange={(e) => setPolRuleKey(e.target.value)}>
                      {(["内容", "频率与成员", "群组性质"] as const).map((cat) => (
                        <optgroup key={cat} label={cat}>
                          {GROUP_POLICY_OPTIONS.filter((o) => o.category === cat).map((o) => (
                            <option key={o.value} value={o.value}>
                              {o.label}
                            </option>
                          ))}
                        </optgroup>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="field-label">执行动作策略</label>
                    <select
                      className="select"
                      value={polAction}
                      onChange={(e) => setPolAction(e.target.value as "warn" | "exclude" | "cooldown" | "fallback")}
                    >
                      <option value="warn">仅提示（warn）</option>
                      <option value="exclude">建议排除该群（exclude）</option>
                      <option value="cooldown">建议等待冷却（cooldown）</option>
                      <option value="fallback">建议使用兼容素材（fallback）</option>
                    </select>
                  </div>
                </div>

                <div style={{ display: "grid", gap: 9, gridTemplateColumns: isMobile ? "1fr" : activePolicyOpt?.paramField ? "1fr 1fr" : "1fr" }}>
                  {activePolicyOpt?.paramField && (
                    <div>
                      <label className="field-label">
                        {activePolicyOpt.paramField.label}（{activePolicyOpt.paramField.unit}）
                      </label>
                      <input
                        className="input mono"
                        type="number"
                        min={1}
                        value={polParamVal}
                        onChange={(e) => setPolParamVal(e.target.value)}
                        placeholder={activePolicyOpt.paramField.placeholder}
                      />
                    </div>
                  )}
                  <div>
                    <label className="field-label">有效期至（可选，留空表示长期有效）</label>
                    <input
                      className="input mono"
                      type="datetime-local"
                      value={polExpiresAt}
                      onChange={(e) => setPolExpiresAt(e.target.value)}
                    />
                  </div>
                </div>

                <div>
                  <label className="field-label">说明 / 备注</label>
                  <input
                    className="input"
                    value={polNote}
                    onChange={(e) => setPolNote(e.target.value)}
                    placeholder="例如：发图会被管理员秒删，请改为纯文本文案"
                  />
                </div>

                <div style={{ display: "flex", justifyContent: "flex-end" }}>
                  <button className="btn btn-sm btn-primary" disabled={polSaving} onClick={() => void handleSavePolicy()}>
                    {polSaving ? "保存中..." : polEditId ? "更新该条限制" : "+ 添加限制标签"}
                  </button>
                </div>
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn btn-primary" onClick={() => setPolicyGroup(null)}>
                完成
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 3: Batch Add / Remove Tags Modal */}
      {bulkTagMode && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 540 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <strong>
                {bulkTagMode === "add" ? "批量添加标签" : "批量移除标签"}（已选 {selectedIds.length} 条）
              </strong>
              <button className="btn btn-sm btn-ghost" onClick={() => setBulkTagMode(null)}>
                ✕
              </button>
            </div>
            <div className="modal-body" style={{ display: "grid", gap: 11 }}>
              <div>
                <label className="field-label">选择标签（支持多选）</label>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6, maxHeight: 210, overflowY: "auto", padding: 8, borderRadius: 8, border: "1px solid var(--border)", background: "var(--surface-2)" }}>
                  {tagCounts.map((t) => {
                    const on = bulkTagPicked.includes(t.name);
                    return (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() =>
                          setBulkTagPicked((prev) => (prev.includes(t.name) ? prev.filter((x) => x !== t.name) : [...prev, t.name]))
                        }
                        style={{
                          padding: "4px 10px",
                          borderRadius: 999,
                          fontSize: 12,
                          cursor: "pointer",
                          border: on ? "1px solid var(--brand)" : "1px solid var(--border)",
                          background: on ? "var(--brand)" : "var(--surface-1)",
                          color: on ? "#fff" : "var(--ink)",
                        }}
                      >
                        {t.name} ({t.count})
                      </button>
                    );
                  })}
                </div>
              </div>
              {bulkTagMode === "add" && (
                <div>
                  <label className="field-label">或输入新标签（多个可用逗号分隔，将自动建标）</label>
                  <input
                    className="input"
                    value={bulkTagCustom}
                    onChange={(e) => setBulkTagCustom(e.target.value)}
                    placeholder="例如：高活跃, 重点推广群"
                  />
                </div>
              )}
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setBulkTagMode(null)}>
                取消
              </button>
              <button className="btn btn-primary" disabled={bulkBusy !== null} onClick={() => void handleSubmitBulkTags()}>
                {bulkBusy === "tags" ? "处理中..." : bulkTagMode === "add" ? "确认批量添加" : "确认批量移除"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 4: Tag Catalog Manager Modal */}
      {tagMgrOpen && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 580 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <strong>群 / 频道标签管理（{tagCounts.length} 个）</strong>
              <button className="btn btn-sm btn-ghost" onClick={() => setTagMgrOpen(false)}>
                ✕
              </button>
            </div>
            <div className="modal-body" style={{ display: "grid", gap: 12 }}>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                <input
                  className="input"
                  style={{ flex: 1, minWidth: 160 }}
                  value={newTagName}
                  onChange={(e) => setNewTagName(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") void handleCreateTag();
                  }}
                  placeholder="新建标签名称..."
                />
                <div style={{ display: "flex", gap: 4 }}>
                  {TAG_SWATCHES.slice(0, 6).map((c) => (
                    <button
                      key={c}
                      type="button"
                      onClick={() => setNewTagColor(c)}
                      style={{
                        width: 20,
                        height: 20,
                        borderRadius: "50%",
                        background: c,
                        border: newTagColor === c ? "2px solid var(--ink)" : "2px solid transparent",
                        cursor: "pointer",
                      }}
                    />
                  ))}
                </div>
                <button className="btn btn-sm btn-primary" onClick={() => void handleCreateTag()}>
                  + 新建
                </button>
              </div>

              <div style={{ display: "grid", gap: 6, maxHeight: 340, overflowY: "auto" }}>
                {tagCounts.map((t) => {
                  const isEditing = editingTagId === t.id;
                  return (
                    <div
                      key={t.id}
                      style={{
                        padding: "7px 10px",
                        borderRadius: 8,
                        border: "1px solid var(--border)",
                        background: "var(--surface-2)",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                      }}
                    >
                      {isEditing ? (
                        <div style={{ display: "flex", gap: 6, flex: 1, alignItems: "center" }}>
                          <input
                            className="input input-sm"
                            style={{ flex: 1 }}
                            value={editingTagName}
                            onChange={(e) => setEditingTagName(e.target.value)}
                          />
                          <input
                            type="color"
                            value={editingTagColor}
                            onChange={(e) => setEditingTagColor(e.target.value)}
                            style={{ width: 28, height: 28, border: "none", background: "transparent", cursor: "pointer" }}
                          />
                          <button className="btn btn-sm btn-primary" onClick={() => void handleSaveTagRename(t.id)}>
                            保存
                          </button>
                          <button className="btn btn-sm" onClick={() => setEditingTagId(null)}>
                            取消
                          </button>
                        </div>
                      ) : (
                        <>
                          <div style={{ display: "flex", alignItems: "center", gap: 7, minWidth: 0 }}>
                            <span
                              style={{
                                width: 10,
                                height: 10,
                                borderRadius: "50%",
                                background: t.color || "#0F6CBD",
                                flexShrink: 0,
                              }}
                            />
                            <strong style={{ fontSize: 13 }}>{t.name}</strong>
                            {t.is_system && (
                              <span className="pill" style={{ height: 18, fontSize: 10 }}>
                                🔒 系统
                              </span>
                            )}
                            <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
                              {t.count} 群
                            </span>
                          </div>
                          {!t.is_system && (
                            <div style={{ display: "flex", gap: 5 }}>
                              <button
                                className="btn btn-sm"
                                onClick={() => {
                                  setEditingTagId(t.id);
                                  setEditingTagName(t.name);
                                  setEditingTagColor(t.color || "#0F6CBD");
                                }}
                              >
                                重命名
                              </button>
                              <button className="btn btn-sm btn-danger" onClick={() => handleDeleteTag(t)}>
                                删
                              </button>
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn btn-primary" onClick={() => setTagMgrOpen(false)}>
                关闭
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
