import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  apiRequest,
  type AccountItem,
  type CrmItem,
  type CrmListResponse,
  uploadTargetListFile,
} from "./api";
import type { ConfirmDialogOptions } from "./GroupsManagerView";

interface CrmManagerViewProps {
  isMobile: boolean;
  accounts: AccountItem[];
  notify: (msg: string, tone?: "ok" | "warn" | "danger") => void;
  askConfirm: (opts: ConfirmDialogOptions) => void;
  onJumpToChat?: (conversationId?: string) => void;
  onCountsChange?: (customersTotal: number, contactsTotal: number) => void;
}

const CUSTOMER_STATUS_OPTIONS = [
  { value: "new", label: "新线索" },
  { value: "contacted", label: "已联系" },
  { value: "following", label: "跟进中" },
  { value: "converted", label: "已转化" },
  { value: "invalid", label: "无效" },
];

const CONTACT_STATUS_OPTIONS = [
  { value: "active", label: "活跃" },
  { value: "promoted", label: "已提升" },
  { value: "excluded", label: "已排除" },
];

function formatStageLabel(stage: string): string {
  const map: Record<string, string> = {
    new: "新线索",
    contacted: "已联系",
    following: "跟进中",
    converted: "已转化",
    invalid: "无效",
    active: "活跃",
    promoted: "已提升",
    excluded: "已排除",
  };
  return map[stage] || stage || "-";
}

function stageTone(stage: string): string {
  if (stage === "converted" || stage === "promoted" || stage === "active") return "ok";
  if (stage === "following" || stage === "contacted") return "brand";
  if (stage === "new") return "warn";
  if (stage === "invalid" || stage === "excluded") return "danger";
  return "";
}

function formatSourceLabel(src: string): string {
  if (src === "monitor") return "群监控命中";
  if (src === "contact") return "联系人提升";
  if (src === "manual") return "手动录入";
  return src || "-";
}

function triToSelect(v: boolean | null | undefined): string {
  if (v === true) return "true";
  if (v === false) return "false";
  return "unknown";
}

function selectToTri(v: string): boolean | null {
  if (v === "true") return true;
  if (v === "false") return false;
  return null;
}

function csvCell(val: unknown): string {
  const s = String(val ?? "");
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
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

export const CrmManagerView: React.FC<CrmManagerViewProps> = ({
  isMobile,
  accounts,
  notify,
  askConfirm,
  onJumpToChat,
  onCountsChange,
}) => {
  // Tab & Data
  const [kindTab, setKindTab] = useState<"customer" | "contact" | "all">("customer");
  const [loading, setLoading] = useState(false);
  const [items, setItems] = useState<CrmItem[]>([]);
  const [total, setTotal] = useState(0);
  const [customersTotal, setCustomersTotal] = useState(0);
  const [contactsTotal, setContactsTotal] = useState(0);
  const [statusCounts, setStatusCounts] = useState<Record<string, number>>({});
  const [msgBlockedCount, setMsgBlockedCount] = useState(0);
  const [invBlockedCount, setInvBlockedCount] = useState(0);

  // Filters & Pagination
  const [searchText, setSearchText] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [stageFilter, setStageFilter] = useState("all");
  const [sourceFilter, setSourceFilter] = useState("all");
  const [canMsgFilter, setCanMsgFilter] = useState("all");
  const [canInvFilter, setCanInvFilter] = useState("all");
  const [minHitsInput, setMinHitsInput] = useState("");
  const [pageSize, setPageSize] = useState(50);
  const [pageIdx, setPageIdx] = useState(0);

  // Selection & Bulk
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [uploading, setUploading] = useState(false);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkTagOpen, setBulkTagOpen] = useState(false);
  const [bulkTagInput, setBulkTagInput] = useState("");

  // Add modal
  const [addOpen, setAddOpen] = useState(false);
  const [addKind, setAddKind] = useState<"customer" | "contact">("customer");
  const [addName, setAddName] = useState("");
  const [addHandle, setAddHandle] = useState("");
  const [addTgId, setAddTgId] = useState("");
  const [addLang, setAddLang] = useState("");
  const [addTags, setAddTags] = useState("");
  const [addNotes, setAddNotes] = useState("");
  const [addSaving, setAddSaving] = useState(false);

  // Edit modal
  const [editItem, setEditItem] = useState<CrmItem | null>(null);
  const [editName, setEditName] = useState("");
  const [editHandle, setEditHandle] = useState("");
  const [editTgId, setEditTgId] = useState("");
  const [editLang, setEditLang] = useState("");
  const [editStage, setEditStage] = useState("");
  const [editSource, setEditSource] = useState("");
  const [editTags, setEditTags] = useState("");
  const [editNotes, setEditNotes] = useState("");
  const [editCanMsg, setEditCanMsg] = useState("unknown");
  const [editCanMsgReason, setEditCanMsgReason] = useState("");
  const [editCanInv, setEditCanInv] = useState("unknown");
  const [editCanInvReason, setEditCanInvReason] = useState("");
  const [editSaving, setEditSaving] = useState(false);

  // Detail modal (hit records / active groups & sampled messages)
  const [detailItem, setDetailItem] = useState<CrmItem | null>(null);

  // Send message modal
  const [dmItem, setDmItem] = useState<CrmItem | null>(null);
  const [dmAccountId, setDmAccountId] = useState("");
  const [dmMessage, setDmMessage] = useState("");
  const [dmSending, setDmSending] = useState(false);

  // Sorted accounts list (online first for Send DM picker)
  const sortedAccounts = useMemo(() => {
    return [...accounts].sort((a, b) => {
      const aLive = a.live_connected || a.status === "online" ? 1 : 0;
      const bLive = b.live_connected || b.status === "online" ? 1 : 0;
      return bLive - aLive;
    });
  }, [accounts]);

  useEffect(() => {
    const t = window.setTimeout(() => {
      setDebouncedQuery(searchText.trim());
      setPageIdx(0);
    }, 240);
    return () => window.clearTimeout(t);
  }, [searchText]);

  const fetchCrm = useCallback(async () => {
    setLoading(true);
    try {
      const qs = new URLSearchParams();
      qs.set("limit", String(pageSize));
      qs.set("offset", String(pageIdx * pageSize));
      if (kindTab !== "all") qs.set("kind", kindTab);
      if (debouncedQuery) qs.set("q", debouncedQuery);
      if (stageFilter !== "all") qs.set("stage", stageFilter);
      if (sourceFilter !== "all") qs.set("source", sourceFilter);
      if (canMsgFilter !== "all") qs.set("can_message", canMsgFilter);
      if (canInvFilter !== "all") qs.set("can_invite", canInvFilter);
      if (minHitsInput.trim() && Number(minHitsInput) > 0) qs.set("min_hits", minHitsInput.trim());

      const data = await apiRequest<CrmListResponse>(`/api/saas/crm?${qs.toString()}`);
      setItems(data.items || []);
      setTotal(data.total ?? 0);
      setCustomersTotal(data.customers_total ?? 0);
      setContactsTotal(data.contacts_total ?? 0);
      setStatusCounts(data.stats?.status_counts || {});
      setMsgBlockedCount(data.stats?.can_message_blocked ?? 0);
      setInvBlockedCount(data.stats?.can_invite_blocked ?? 0);
      onCountsChange?.(data.customers_total ?? 0, data.contacts_total ?? 0);
    } catch (e) {
      notify((e as Error).message || "加载客户与联系人库失败", "danger");
    } finally {
      setLoading(false);
    }
  }, [
    canInvFilter,
    canMsgFilter,
    debouncedQuery,
    kindTab,
    minHitsInput,
    notify,
    onCountsChange,
    pageIdx,
    pageSize,
    sourceFilter,
    stageFilter,
  ]);

  useEffect(() => {
    void fetchCrm();
  }, [fetchCrm]);

  const switchTab = (next: "customer" | "contact" | "all") => {
    setKindTab(next);
    setStageFilter("all");
    setSourceFilter("all");
    setSelectedIds([]);
    setPageIdx(0);
  };

  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const pageIds = useMemo(() => items.map((i) => i.id), [items]);
  const allPageSelected = pageIds.length > 0 && pageIds.every((id) => selectedSet.has(id));
  const selectedOnPage = useMemo(() => items.filter((i) => selectedSet.has(i.id)), [items, selectedSet]);

  const toggleSelectOne = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const toggleSelectPage = () => {
    if (allPageSelected) {
      const s = new Set(pageIds);
      setSelectedIds((prev) => prev.filter((id) => !s.has(id)));
    } else {
      setSelectedIds((prev) => Array.from(new Set([...prev, ...pageIds])));
    }
  };

  const renderPolicyPill = (val: boolean | null | undefined, reason?: string, allowText = "允许", blockText = "受限") => {
    if (val === true) {
      return (
        <span className="pill ok" style={{ height: 20, fontSize: 11 }} title={reason || allowText}>
          {allowText}
        </span>
      );
    }
    if (val === false) {
      return (
        <span className="pill danger" style={{ height: 20, fontSize: 11 }} title={reason || blockText}>
          {blockText}
        </span>
      );
    }
    return (
      <span className="pill" style={{ height: 20, fontSize: 11, opacity: 0.65 }} title={reason || "尚未探测"}>
        未知
      </span>
    );
  };

  // --- Add ---
  const openAddModal = () => {
    setAddKind(kindTab === "contact" ? "contact" : "customer");
    setAddName("");
    setAddHandle("");
    setAddTgId("");
    setAddLang("");
    setAddTags("");
    setAddNotes("");
    setAddOpen(true);
  };

  const handleCreate = async () => {
    if (!addName.trim() && !addHandle.trim() && !addTgId.trim()) {
      notify("请至少填写昵称、@用户名 或 Telegram ID", "warn");
      return;
    }
    setAddSaving(true);
    try {
      const tags = addTags
        .split(/[,，]/)
        .map((s) => s.trim())
        .filter(Boolean);
      await apiRequest("/api/saas/crm", {
        method: "POST",
        body: JSON.stringify({
          kind: addKind,
          name: addName.trim(),
          handle: addHandle.trim(),
          telegram_user_id: addTgId.trim(),
          language_code: addLang.trim(),
          tags,
          notes: addNotes.trim(),
          source: "manual",
        }),
      });
      setAddOpen(false);
      notify(addKind === "customer" ? "已新增正式客户" : "已新增联系人", "ok");
      await fetchCrm();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setAddSaving(false);
    }
  };

  // --- Edit ---
  const openEditModal = (c: CrmItem) => {
    setEditItem(c);
    setEditName(c.name || "");
    setEditHandle(c.handle || "");
    setEditTgId(c.telegram_user_id || "");
    setEditLang(c.language_code || "");
    setEditStage(c.stage || (c.kind === "customer" ? "new" : "active"));
    setEditSource(c.source || "");
    setEditTags((c.tags || []).join(", "));
    setEditNotes(c.notes || "");
    setEditCanMsg(triToSelect(c.can_message));
    setEditCanMsgReason(c.can_message_reason || "");
    setEditCanInv(triToSelect(c.can_invite));
    setEditCanInvReason(c.can_invite_reason || "");
  };

  const handleSaveEdit = async () => {
    if (!editItem) return;
    setEditSaving(true);
    try {
      const tags = editTags
        .split(/[,，]/)
        .map((s) => s.trim())
        .filter(Boolean);
      await apiRequest(`/api/saas/crm/${editItem.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          name: editName.trim(),
          handle: editHandle.trim(),
          telegram_user_id: editTgId.trim(),
          language_code: editLang.trim(),
          stage: editStage,
          source: editSource.trim(),
          tags,
          notes: editNotes.trim(),
          can_message: selectToTri(editCanMsg),
          can_message_set: true,
          can_message_reason: editCanMsgReason.trim(),
          can_invite: selectToTri(editCanInv),
          can_invite_set: true,
          can_invite_reason: editCanInvReason.trim(),
        }),
      });
      setEditItem(null);
      notify("客户/联系人信息已保存", "ok");
      await fetchCrm();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setEditSaving(false);
    }
  };

  // --- Send Direct Message (选择发信账号) ---
  const openSendDmModal = (c: CrmItem) => {
    const defaultAcc = sortedAccounts.find((a) => a.live_connected || a.status === "online") || sortedAccounts[0];
    const latestHit = [...(c.hit_records || [])].reverse().find((h) => h.keyword);
    const presetText = latestHit?.keyword
      ? `你好，看到你刚才在群里提到「${latestHit.keyword}」，方便聊聊吗？`
      : `你好 ${c.name || ""}，打扰一下，方便沟通吗？`;
    setDmItem(c);
    setDmAccountId(defaultAcc ? defaultAcc.id : "");
    setDmMessage(presetText);
  };

  const handleSendDm = async () => {
    if (!dmItem || !dmMessage.trim()) return;
    setDmSending(true);
    try {
      const res = await apiRequest<{ ok: boolean; conversation?: { id?: string } }>(
        `/api/saas/crm/${dmItem.id}/send-message`,
        {
          method: "POST",
          body: JSON.stringify({
            account_id: dmAccountId || null,
            message: dmMessage.trim(),
          }),
        },
      );
      notify(`已向「${dmItem.name}」发送私信`, "ok");
      setDmItem(null);
      await fetchCrm();
      if (res.conversation?.id && onJumpToChat) {
        onJumpToChat(res.conversation.id);
      }
    } catch (e) {
      notify((e as Error).message, "danger");
      await fetchCrm();
    } finally {
      setDmSending(false);
    }
  };

  // --- Promote / Delete / Bulk ---
  const handlePromote = async (c: CrmItem) => {
    try {
      await apiRequest(`/api/saas/crm/${c.id}/promote`, { method: "POST" });
      notify(`已将「${c.name}」提升为正式客户`, "ok");
      await fetchCrm();
    } catch (e) {
      notify((e as Error).message, "danger");
    }
  };

  const handleDeleteOne = (c: CrmItem) => {
    askConfirm({
      title: "确认删除联系人/客户",
      message: `确定要删除「${c.name}」（${c.handle || c.telegram_user_id}）吗？`,
      detail: "删除后该条 CRM 记录、标签及命中历史将永久移除，无法恢复。",
      confirmLabel: "确认删除",
      onConfirm: async () => {
        await apiRequest(`/api/saas/crm/${c.id}`, { method: "DELETE" });
        setSelectedIds((prev) => prev.filter((id) => id !== c.id));
        notify("已删除记录", "ok");
        await fetchCrm();
      },
    });
  };

  const handleBulkDelete = () => {
    if (!selectedIds.length) return;
    askConfirm({
      title: "确认批量删除",
      message: `确定要永久删除已选中的 ${selectedIds.length} 条客户/联系人记录吗？`,
      detail: "删除后无法恢复。",
      confirmLabel: `删除 ${selectedIds.length} 条`,
      onConfirm: async () => {
        setBulkBusy(true);
        try {
          const res = await apiRequest<{ deleted: number }>("/api/saas/crm/bulk-delete", {
            method: "POST",
            body: JSON.stringify({ ids: selectedIds }),
          });
          setSelectedIds([]);
          notify(`已批量删除 ${res.deleted} 条记录`, "ok");
          await fetchCrm();
        } finally {
          setBulkBusy(false);
        }
      },
    });
  };

  const handleSubmitBulkTags = async () => {
    const tags = bulkTagInput
      .split(/[,，\n]/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (!tags.length || !selectedIds.length) {
      notify("请输入至少 1 个标签", "warn");
      return;
    }
    setBulkBusy(true);
    try {
      const res = await apiRequest<{ updated: number; matched: number }>("/api/saas/crm/bulk-tags", {
        method: "POST",
        body: JSON.stringify({ ids: selectedIds, tags, mode: "add" }),
      });
      setBulkTagOpen(false);
      setBulkTagInput("");
      notify(`已为 ${res.updated}/${res.matched} 条记录添加标签`, "ok");
      await fetchCrm();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setBulkBusy(false);
    }
  };

  const handleExportCsv = () => {
    const rows = selectedOnPage.length ? selectedOnPage : items;
    if (!rows.length) return;
    const header = ["类型", "昵称", "用户名", "Telegram ID", "标签", "语言", "来源", "命中/发言数", "私信限制", "受邀限制", "状态", "备注"];
    const lines = [
      header.map(csvCell).join(","),
      ...rows.map((r) =>
        [
          r.kind === "customer" ? "正式客户" : "联系人",
          r.name,
          r.handle,
          r.telegram_user_id || "",
          (r.tags || []).join(" | "),
          r.language_code || "",
          formatSourceLabel(r.source),
          r.hit_count ?? 0,
          r.can_message === true ? "可私信" : r.can_message === false ? `受限(${r.can_message_reason || ""})` : "未知",
          r.can_invite === true ? "可邀请" : r.can_invite === false ? `受限(${r.can_invite_reason || ""})` : "未知",
          formatStageLabel(r.stage),
          r.notes || "",
        ]
          .map(csvCell)
          .join(","),
      ),
    ];
    downloadBlob(`starcore_crm_${rows.length}.csv`, "\uFEFF" + lines.join("\r\n"), "text/csv;charset=utf-8");
    notify(`已导出 ${rows.length} 条记录 (.csv)`, "ok");
  };

  const handleUploadContacts = async (files: FileList | null) => {
    if (!files?.length) return;
    setUploading(true);
    try {
      const res = await uploadTargetListFile("contacts", files[0]);
      notify(`已上传「${res.filename}」，导入 ${res.imported} 条联系人`, "ok");
      await fetchCrm();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setUploading(false);
    }
  };

  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const statusOptions = kindTab === "contact" ? CONTACT_STATUS_OPTIONS : CUSTOMER_STATUS_OPTIONS;
  const hasActiveFilters = Boolean(
    debouncedQuery || stageFilter !== "all" || sourceFilter !== "all" || canMsgFilter !== "all" || canInvFilter !== "all" || minHitsInput.trim(),
  );

  return (
    <div style={{ display: "grid", gap: 11 }}>
      {/* Top Tabs & Quick Stats */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          <button className={`btn btn-sm ${kindTab === "customer" ? "btn-primary" : ""}`} onClick={() => switchTab("customer")}>
            正式客户 ({customersTotal.toLocaleString()})
          </button>
          <button className={`btn btn-sm ${kindTab === "contact" ? "btn-primary" : ""}`} onClick={() => switchTab("contact")}>
            联系人池 ({contactsTotal.toLocaleString()})
          </button>
          <button className={`btn btn-sm ${kindTab === "all" ? "btn-primary" : ""}`} onClick={() => switchTab("all")}>
            全部 ({(customersTotal + contactsTotal).toLocaleString()})
          </button>
        </div>

        <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
          <button className="btn btn-sm btn-primary" onClick={openAddModal}>
            + 新增{kindTab === "contact" ? "联系人" : "客户"}
          </button>
          <label className="btn btn-sm" style={{ cursor: "pointer" }}>
            {uploading ? "上传中..." : "上传名单"}
            <input
              type="file"
              accept=".csv,.txt"
              hidden
              onChange={(e) => {
                void handleUploadContacts(e.target.files);
                e.target.value = "";
              }}
            />
          </label>
        </div>
      </div>

      {/* Stats Strip */}
      <div style={{ display: "grid", gap: 8, gridTemplateColumns: isMobile ? "repeat(2, minmax(0, 1fr))" : "repeat(5, minmax(0, 1fr))" }}>
        <div className="card" style={{ padding: "9px 12px" }}>
          <div style={{ fontSize: 11, color: "var(--ink-3)" }}>{kindTab === "contact" ? "联系人总数" : "正式客户总数"}</div>
          <div className="mono" style={{ fontSize: 17, fontWeight: 700, marginTop: 2 }}>
            {(kindTab === "contact" ? contactsTotal : kindTab === "customer" ? customersTotal : customersTotal + contactsTotal).toLocaleString()}
          </div>
        </div>
        <div className="card" style={{ padding: "9px 12px" }}>
          <div style={{ fontSize: 11, color: "var(--ink-3)" }}>{kindTab === "contact" ? "活跃中" : "待跟进 / 新线索"}</div>
          <div className="mono" style={{ fontSize: 17, fontWeight: 700, marginTop: 2, color: "var(--brand)" }}>
            {(kindTab === "contact" ? statusCounts.active || 0 : statusCounts.new || 0).toLocaleString()}
          </div>
        </div>
        <div className="card" style={{ padding: "9px 12px" }}>
          <div style={{ fontSize: 11, color: "var(--ink-3)" }}>{kindTab === "contact" ? "已提升为客户" : "已联系 / 跟进中"}</div>
          <div className="mono" style={{ fontSize: 17, fontWeight: 700, marginTop: 2, color: "var(--ok)" }}>
            {(kindTab === "contact"
              ? statusCounts.promoted || 0
              : (statusCounts.contacted || 0) + (statusCounts.following || 0) + (statusCounts.converted || 0)
            ).toLocaleString()}
          </div>
        </div>
        <div className="card" style={{ padding: "9px 12px" }}>
          <div style={{ fontSize: 11, color: "var(--ink-3)" }}>私信受限</div>
          <div className="mono" style={{ fontSize: 17, fontWeight: 700, marginTop: 2, color: msgBlockedCount > 0 ? "var(--danger)" : "var(--ink-2)" }}>
            {msgBlockedCount.toLocaleString()}
          </div>
        </div>
        {!isMobile && (
          <div className="card" style={{ padding: "9px 12px" }}>
            <div style={{ fontSize: 11, color: "var(--ink-3)" }}>受邀受限</div>
            <div className="mono" style={{ fontSize: 17, fontWeight: 700, marginTop: 2, color: invBlockedCount > 0 ? "var(--warn)" : "var(--ink-2)" }}>
              {invBlockedCount.toLocaleString()}
            </div>
          </div>
        )}
      </div>

      {/* Filters Toolbar */}
      <div className="card" style={{ padding: isMobile ? 10 : 11, display: "flex", gap: 7, flexWrap: "wrap", alignItems: "center" }}>
        <input
          className="input input-sm"
          style={{ flex: 1, minWidth: isMobile ? "100%" : 190 }}
          value={searchText}
          onChange={(e) => setSearchText(e.target.value)}
          placeholder="搜索昵称 / @用户名 / Telegram ID / 备注..."
        />
        <select
          className="select select-sm"
          style={{ width: isMobile ? "calc(50% - 4px)" : 108 }}
          value={stageFilter}
          onChange={(e) => {
            setStageFilter(e.target.value);
            setPageIdx(0);
          }}
        >
          <option value="all">全部状态</option>
          {statusOptions.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>

        {kindTab === "customer" ? (
          <select
            className="select select-sm"
            style={{ width: isMobile ? "calc(50% - 4px)" : 114 }}
            value={sourceFilter}
            onChange={(e) => {
              setSourceFilter(e.target.value);
              setPageIdx(0);
            }}
          >
            <option value="all">全部来源</option>
            <option value="monitor">群监控命中</option>
            <option value="contact">联系人提升</option>
            <option value="manual">手动录入</option>
          </select>
        ) : (
          <input
            className="input input-sm mono"
            style={{ width: isMobile ? "calc(50% - 4px)" : 118 }}
            value={minHitsInput}
            onChange={(e) => {
              setMinHitsInput(e.target.value.replace(/\D/g, ""));
              setPageIdx(0);
            }}
            placeholder="最低发言数..."
          />
        )}

        <select
          className="select select-sm"
          style={{ width: isMobile ? "calc(50% - 4px)" : 110 }}
          value={canMsgFilter}
          onChange={(e) => {
            setCanMsgFilter(e.target.value);
            setPageIdx(0);
          }}
        >
          <option value="all">私信限制</option>
          <option value="true">可私信</option>
          <option value="false">私信受限</option>
          <option value="unknown">私信未知</option>
        </select>

        <select
          className="select select-sm"
          style={{ width: isMobile ? "calc(50% - 4px)" : 110 }}
          value={canInvFilter}
          onChange={(e) => {
            setCanInvFilter(e.target.value);
            setPageIdx(0);
          }}
        >
          <option value="all">受邀限制</option>
          <option value="true">可邀请</option>
          <option value="false">受邀受限</option>
          <option value="unknown">受邀未知</option>
        </select>

        {hasActiveFilters && (
          <button
            className="btn btn-sm btn-ghost"
            onClick={() => {
              setSearchText("");
              setDebouncedQuery("");
              setStageFilter("all");
              setSourceFilter("all");
              setCanMsgFilter("all");
              setCanInvFilter("all");
              setMinHitsInput("");
              setPageIdx(0);
            }}
          >
            重置筛选
          </button>
        )}
      </div>

      {/* Contextual Batch Bar */}
      {selectedIds.length > 0 && (
        <div
          className="card"
          style={{
            padding: "9px 12px",
            background: "var(--brand-tint)",
            border: "1px solid var(--brand)",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 8,
            flexWrap: "wrap",
          }}
        >
          <strong style={{ fontSize: 12.5, color: "var(--brand)" }}>已选 {selectedIds.length} 条</strong>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            <button className="btn btn-sm" onClick={() => setBulkTagOpen(true)}>
              批量打标签
            </button>
            <button className="btn btn-sm" onClick={handleExportCsv}>
              导出选中 (.csv)
            </button>
            <button className="btn btn-sm btn-danger" disabled={bulkBusy} onClick={handleBulkDelete}>
              批量删除
            </button>
            <button className="btn btn-sm btn-ghost" onClick={() => setSelectedIds([])}>
              取消选择
            </button>
          </div>
        </div>
      )}

      {/* Select-All & Count Bar */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 12, color: "var(--ink-3)" }}>
        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer", color: "var(--ink-2)" }}>
          <input type="checkbox" checked={allPageSelected} onChange={toggleSelectPage} />
          <span>全选当前页 ({items.length})</span>
        </label>
        <span>{loading ? "加载中..." : `命中 ${total.toLocaleString()} 条 · 第 ${pageIdx + 1}/${totalPages} 页`}</span>
      </div>

      {/* Main List (PC Table / Mobile Cards) */}
      {items.length === 0 && !loading ? (
        <div className="card" style={{ textAlign: "center", padding: 30, color: "var(--ink-3)" }}>
          当前筛选条件下暂无客户或联系人记录
        </div>
      ) : isMobile ? (
        <div className="mb-card-list">
          {items.map((c) => {
            const checked = selectedSet.has(c.id);
            const hits = c.hit_count ?? (c.hit_records?.length || 0);
            return (
              <div key={c.id} className="mb-item-card" style={{ borderColor: checked ? "var(--brand)" : undefined }}>
                <div style={{ display: "flex", alignItems: "flex-start", gap: 8 }}>
                  <input type="checkbox" checked={checked} onChange={() => toggleSelectOne(c.id)} style={{ marginTop: 3 }} />
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <strong>{c.name}</strong>
                      {c.is_premium && <span className="pill ai" style={{ height: 18, fontSize: 10 }}>Premium</span>}
                      <span className={`pill ${stageTone(c.stage)}`} style={{ height: 18, fontSize: 10 }}>
                        {formatStageLabel(c.stage)}
                      </span>
                    </div>
                    <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 2 }}>
                      {c.handle || (c.telegram_user_id ? `ID:${c.telegram_user_id}` : "-")}
                      {c.language_code ? ` · ${c.language_code}` : ""} · {formatSourceLabel(c.source)}
                    </div>
                  </div>
                </div>

                <div style={{ display: "flex", gap: 5, flexWrap: "wrap", alignItems: "center" }}>
                  <button
                    className="pill brand"
                    style={{ cursor: "pointer" }}
                    onClick={() => setDetailItem(c)}
                  >
                    {c.kind === "customer" ? `命中 ${hits} 次` : `发言 ${hits} 条`}
                  </button>
                  <span style={{ fontSize: 11, color: "var(--ink-3)" }}>私信:</span>
                  {renderPolicyPill(c.can_message, c.can_message_reason, "可私信", "受限")}
                  <span style={{ fontSize: 11, color: "var(--ink-3)" }}>受邀:</span>
                  {renderPolicyPill(c.can_invite, c.can_invite_reason, "可邀请", "受限")}
                  {(c.tags || []).map((t) => (
                    <span key={t} className="pill">{t}</span>
                  ))}
                </div>

                {c.notes && <div style={{ fontSize: 11.5, color: "var(--ink-2)" }}>备注：{c.notes}</div>}

                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <button className="btn btn-sm btn-primary" style={{ flex: 1 }} onClick={() => openSendDmModal(c)}>
                    发信息
                  </button>
                  <button className="btn btn-sm" style={{ flex: 1 }} onClick={() => openEditModal(c)}>
                    编辑
                  </button>
                  <button className="btn btn-sm" onClick={() => setDetailItem(c)}>
                    详情
                  </button>
                  {c.kind === "contact" && c.stage !== "promoted" && (
                    <button className="btn btn-sm" onClick={() => void handlePromote(c)}>
                      提客户
                    </button>
                  )}
                  <button className="btn btn-sm btn-danger" onClick={() => handleDeleteOne(c)}>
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
            style={{
              gridTemplateColumns:
                "28px minmax(170px, 1.45fr) minmax(110px, 0.95fr) 54px 86px 64px 72px 72px 72px 195px",
              gap: 8,
            }}
          >
            <span>
              <input type="checkbox" checked={allPageSelected} onChange={toggleSelectPage} />
            </span>
            <span>昵称 / 用户名</span>
            <span>标签</span>
            <span>语言</span>
            <span>{kindTab === "contact" ? "最近活跃" : "来源"}</span>
            <span>{kindTab === "contact" ? "发言数" : "命中数"}</span>
            <span>私信限制</span>
            <span>受邀限制</span>
            <span>状态</span>
            <span style={{ textAlign: "right" }}>操作</span>
          </div>
          {items.map((c) => {
            const checked = selectedSet.has(c.id);
            const hits = c.hit_count ?? (c.hit_records?.length || 0);
            const hasDetail = hits > 0 || (c.hit_records?.length || 0) > 0 || (c.groups_seen?.length || 0) > 0;
            return (
              <div
                key={c.id}
                className="table-row"
                style={{
                  gridTemplateColumns:
                    "28px minmax(170px, 1.45fr) minmax(110px, 0.95fr) 54px 86px 64px 72px 72px 72px 195px",
                  gap: 8,
                  background: checked ? "var(--brand-tint)" : undefined,
                }}
              >
                <div>
                  <input type="checkbox" checked={checked} onChange={() => toggleSelectOne(c.id)} />
                </div>
                <div style={{ minWidth: 0 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 5 }}>
                    <strong
                      style={{ fontSize: 13, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", cursor: "pointer" }}
                      title={c.notes ? `${c.name}\n备注：${c.notes}` : c.name}
                      onClick={() => openEditModal(c)}
                    >
                      {c.name}
                    </strong>
                    {c.is_premium && (
                      <span className="pill ai" style={{ height: 17, fontSize: 9.5, padding: "0 5px", flexShrink: 0 }}>
                        PRO
                      </span>
                    )}
                  </div>
                  <div
                    className="mono"
                    style={{ fontSize: 11.5, color: "var(--ink-3)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}
                    title={c.telegram_user_id ? `TG ID: ${c.telegram_user_id}` : c.handle}
                  >
                    {c.handle || (c.telegram_user_id ? `ID:${c.telegram_user_id}` : "-")}
                  </div>
                </div>
                <div style={{ display: "flex", gap: 4, flexWrap: "wrap", minWidth: 0 }}>
                  {(c.tags || []).length === 0 ? (
                    <span style={{ fontSize: 11.5, color: "var(--ink-3)" }}>-</span>
                  ) : (
                    (c.tags || []).slice(0, 3).map((t) => (
                      <span key={t} className="pill" style={{ height: 19, fontSize: 10.5 }}>
                        {t}
                      </span>
                    ))
                  )}
                  {(c.tags || []).length > 3 && (
                    <span className="pill" style={{ height: 19, fontSize: 10 }}>
                      +{(c.tags || []).length - 3}
                    </span>
                  )}
                </div>
                <div className="mono" style={{ fontSize: 12, color: "var(--ink-2)" }}>
                  {c.language_code || "-"}
                </div>
                <div style={{ fontSize: 11.5, color: "var(--ink-2)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                  {kindTab === "contact"
                    ? (c.last_seen_at ? c.last_seen_at.slice(5, 16).replace("T", " ") : "-")
                    : formatSourceLabel(c.source)}
                </div>
                <div>
                  <button
                    type="button"
                    className="mono"
                    style={{
                      fontSize: 12.5,
                      fontWeight: 600,
                      color: hasDetail ? "var(--brand)" : "var(--ink-3)",
                      textDecoration: hasDetail ? "underline" : "none",
                      cursor: hasDetail ? "pointer" : "default",
                    }}
                    onClick={() => hasDetail && setDetailItem(c)}
                    title={hasDetail ? "点击查看命中记录 / 活跃群与采样消息" : "暂无记录"}
                  >
                    {hits}
                  </button>
                </div>
                <div>{renderPolicyPill(c.can_message, c.can_message_reason, "可私信", "受限")}</div>
                <div>{renderPolicyPill(c.can_invite, c.can_invite_reason, "可邀请", "受限")}</div>
                <div>
                  <span className={`pill ${stageTone(c.stage)}`} style={{ height: 20, fontSize: 11 }}>
                    {formatStageLabel(c.stage)}
                  </span>
                </div>
                <div style={{ display: "flex", justifyContent: "flex-end", gap: 4 }}>
                  <button className="btn btn-sm btn-primary" onClick={() => openSendDmModal(c)}>
                    发信息
                  </button>
                  <button className="btn btn-sm" onClick={() => openEditModal(c)}>
                    编辑
                  </button>
                  {c.kind === "contact" && c.stage !== "promoted" && (
                    <button className="btn btn-sm btn-ghost" title="提升为正式客户" onClick={() => void handlePromote(c)}>
                      提
                    </button>
                  )}
                  <button className="btn btn-sm btn-danger" onClick={() => handleDeleteOne(c)}>
                    删
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Pagination */}
      {total > 0 && (
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", paddingTop: 4 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: "var(--ink-2)" }}>
            <span>每页</span>
            <select
              className="select select-sm"
              style={{ width: 72 }}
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

      {/* MODAL 1: Add Customer / Contact */}
      {addOpen && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 520 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <strong>新增客户 / 联系人</strong>
              <button className="btn btn-sm btn-ghost" onClick={() => setAddOpen(false)}>✕</button>
            </div>
            <div className="modal-body">
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr" }}>
                <div>
                  <label className="field-label">类型</label>
                  <select className="select" value={addKind} onChange={(e) => setAddKind(e.target.value as "customer" | "contact")}>
                    <option value="customer">正式客户</option>
                    <option value="contact">联系人池</option>
                  </select>
                </div>
                <div>
                  <label className="field-label">语言</label>
                  <input className="input" value={addLang} onChange={(e) => setAddLang(e.target.value)} placeholder="zh / en / ru" />
                </div>
              </div>
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr" }}>
                <div>
                  <label className="field-label">昵称</label>
                  <input className="input" value={addName} onChange={(e) => setAddName(e.target.value)} placeholder="客户称呼" />
                </div>
                <div>
                  <label className="field-label">@用户名</label>
                  <input className="input mono" value={addHandle} onChange={(e) => setAddHandle(e.target.value)} placeholder="@username" />
                </div>
              </div>
              <div>
                <label className="field-label">Telegram 数字 ID（可选）</label>
                <input className="input mono" value={addTgId} onChange={(e) => setAddTgId(e.target.value)} placeholder="例如 5401113044" />
              </div>
              <div>
                <label className="field-label">标签（多个用逗号分隔）</label>
                <input className="input" value={addTags} onChange={(e) => setAddTags(e.target.value)} placeholder="例如 高意向, 跨境, VIP" />
              </div>
              <div>
                <label className="field-label">备注</label>
                <textarea className="textarea" rows={2} value={addNotes} onChange={(e) => setAddNotes(e.target.value)} />
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setAddOpen(false)}>取消</button>
              <button className="btn btn-primary" disabled={addSaving} onClick={() => void handleCreate()}>
                {addSaving ? "保存中..." : "确认新增"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 2: Edit Customer / Contact */}
      {editItem && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 580 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <div>
                <strong>编辑{editItem.kind === "customer" ? "客户" : "联系人"}信息</strong>
                <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
                  {editItem.handle || editItem.telegram_user_id}
                </div>
              </div>
              <button className="btn btn-sm btn-ghost" onClick={() => setEditItem(null)}>✕</button>
            </div>
            <div className="modal-body">
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr" }}>
                <div>
                  <label className="field-label">昵称</label>
                  <input className="input" value={editName} onChange={(e) => setEditName(e.target.value)} />
                </div>
                <div>
                  <label className="field-label">@用户名</label>
                  <input className="input mono" value={editHandle} onChange={(e) => setEditHandle(e.target.value)} />
                </div>
              </div>

              <div style={{ display: "grid", gap: 9, gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr 1fr" }}>
                <div>
                  <label className="field-label">状态</label>
                  <select className="select" value={editStage} onChange={(e) => setEditStage(e.target.value)}>
                    {(editItem.kind === "customer" ? CUSTOMER_STATUS_OPTIONS : CONTACT_STATUS_OPTIONS).map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="field-label">语言</label>
                  <input className="input" value={editLang} onChange={(e) => setEditLang(e.target.value)} placeholder="zh / en" />
                </div>
                <div>
                  <label className="field-label">Telegram ID</label>
                  <input className="input mono" value={editTgId} onChange={(e) => setEditTgId(e.target.value)} />
                </div>
              </div>

              <div style={{ display: "grid", gap: 9, gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr" }}>
                <div>
                  <label className="field-label">私信限制</label>
                  <select className="select" value={editCanMsg} onChange={(e) => setEditCanMsg(e.target.value)}>
                    <option value="unknown">未知</option>
                    <option value="true">可私信</option>
                    <option value="false">私信受限</option>
                  </select>
                </div>
                <div>
                  <label className="field-label">私信限制说明</label>
                  <input
                    className="input"
                    value={editCanMsgReason}
                    onChange={(e) => setEditCanMsgReason(e.target.value)}
                    placeholder="例如 仅允许 Premium 会员私信"
                  />
                </div>
              </div>

              <div style={{ display: "grid", gap: 9, gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr" }}>
                <div>
                  <label className="field-label">受邀限制</label>
                  <select className="select" value={editCanInv} onChange={(e) => setEditCanInv(e.target.value)}>
                    <option value="unknown">未知</option>
                    <option value="true">可邀请</option>
                    <option value="false">受邀受限</option>
                  </select>
                </div>
                <div>
                  <label className="field-label">受邀限制说明</label>
                  <input
                    className="input"
                    value={editCanInvReason}
                    onChange={(e) => setEditCanInvReason(e.target.value)}
                    placeholder="例如 用户隐私禁止拉群"
                  />
                </div>
              </div>

              <div>
                <label className="field-label">标签（多个用逗号分隔）</label>
                <input className="input" value={editTags} onChange={(e) => setEditTags(e.target.value)} placeholder="例如 codex, deepseek, 高意向" />
              </div>

              <div>
                <label className="field-label">来源</label>
                <input className="input" value={editSource} onChange={(e) => setEditSource(e.target.value)} />
              </div>

              <div>
                <label className="field-label">备注</label>
                <textarea className="textarea" rows={3} value={editNotes} onChange={(e) => setEditNotes(e.target.value)} />
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setEditItem(null)}>取消</button>
              <button className="btn btn-primary" disabled={editSaving} onClick={() => void handleSaveEdit()}>
                {editSaving ? "保存中..." : "保存修改"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 3: Send Direct Message (Choose Account) */}
      {dmItem && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 540 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <div>
                <strong>向「{dmItem.name}」发送私信</strong>
                <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
                  目标：{dmItem.handle || (dmItem.telegram_user_id ? `ID:${dmItem.telegram_user_id}` : "-")}
                </div>
              </div>
              <button className="btn btn-sm btn-ghost" onClick={() => setDmItem(null)}>✕</button>
            </div>
            <div className="modal-body">
              {dmItem.can_message === false && (
                <div
                  style={{
                    padding: "8px 10px",
                    borderRadius: 8,
                    background: "var(--danger-tint)",
                    color: "var(--danger)",
                    fontSize: 12,
                  }}
                >
                  注意：该用户历史上标记为「私信受限」{dmItem.can_message_reason ? `（${dmItem.can_message_reason}）` : ""}，发送可能失败。
                </div>
              )}
              <div>
                <label className="field-label">选择发送账号（优先展示已在线账号，支持选任意号）</label>
                <select className="select" value={dmAccountId} onChange={(e) => setDmAccountId(e.target.value)}>
                  <option value="">自动选择可用在线账号</option>
                  {sortedAccounts.map((acc) => {
                    const live = acc.live_connected || acc.status === "online";
                    return (
                      <option key={acc.id} value={acc.id}>
                        {live ? "● 在线" : "○ 离线"} · {acc.display_name || acc.phone} ({acc.handle || acc.phone}) · {acc.group_name}
                      </option>
                    );
                  })}
                </select>
              </div>
              <div>
                <label className="field-label">私信内容</label>
                <textarea
                  className="textarea"
                  rows={4}
                  value={dmMessage}
                  onChange={(e) => setDmMessage(e.target.value)}
                  placeholder="输入要发送的真实 Telegram 私信内容..."
                />
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" disabled={dmSending} onClick={() => setDmItem(null)}>取消</button>
              <button
                className="btn btn-primary"
                disabled={dmSending || !dmMessage.trim()}
                onClick={() => void handleSendDm()}
              >
                {dmSending ? "真实发送中..." : "立即发送私信"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 4: Hit Records / Active Groups & Sampled Messages Detail */}
      {detailItem && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 640 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <div>
                <strong>
                  {detailItem.kind === "customer" ? "命中记录详情" : "活跃群与采样发言"} · {detailItem.name}
                </strong>
                <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
                  {detailItem.handle || detailItem.telegram_user_id} · 共 {detailItem.hit_count ?? 0} 次
                </div>
              </div>
              <button className="btn btn-sm btn-ghost" onClick={() => setDetailItem(null)}>✕</button>
            </div>
            <div className="modal-body" style={{ gap: 12 }}>
              {(detailItem.groups_seen || []).length > 0 && (
                <div style={{ display: "grid", gap: 6 }}>
                  <strong style={{ fontSize: 12.5 }}>活跃所在群（{detailItem.groups_seen!.length}）</strong>
                  {detailItem.groups_seen!.map((g, idx) => (
                    <div
                      key={idx}
                      style={{
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: "var(--surface-2)",
                        border: "1px solid var(--border)",
                        display: "flex",
                        justifyContent: "space-between",
                        gap: 8,
                        flexWrap: "wrap",
                        fontSize: 12,
                      }}
                    >
                      <span>
                        <strong>{g.group_name || g.group_link}</strong>{" "}
                        <span className="mono" style={{ color: "var(--ink-3)" }}>{g.group_link}</span>
                      </span>
                      <span className="mono" style={{ color: "var(--brand)" }}>
                        发言 {g.count || 0} 条 · 最近 {g.last_at?.slice(0, 16).replace("T", " ") || "-"}
                      </span>
                    </div>
                  ))}
                </div>
              )}

              <div style={{ display: "grid", gap: 7 }}>
                <strong style={{ fontSize: 12.5 }}>
                  {detailItem.kind === "customer" ? "监控命中历史" : "采样发言记录"}（{(detailItem.hit_records || []).length}）
                </strong>
                {(detailItem.hit_records || []).length === 0 ? (
                  <div style={{ fontSize: 12, color: "var(--ink-3)", padding: 14, textAlign: "center", background: "var(--surface-2)", borderRadius: 8 }}>
                    暂无明细记录
                  </div>
                ) : (
                  (detailItem.hit_records || []).map((h, idx) => (
                    <div
                      key={idx}
                      style={{
                        padding: "9px 11px",
                        borderRadius: 8,
                        background: "var(--surface-2)",
                        border: "1px solid var(--border)",
                        display: "grid",
                        gap: 4,
                      }}
                    >
                      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", fontSize: 11.5, color: "var(--ink-3)" }}>
                        {h.time && <span className="mono">{h.time.slice(0, 19).replace("T", " ")}</span>}
                        {h.keyword && <span className="pill brand" style={{ height: 18, fontSize: 10.5 }}>关键词: {h.keyword}</span>}
                        {h.group_link && <span className="mono">{h.group_link}</span>}
                      </div>
                      <div style={{ fontSize: 12.5, whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
                        {h.message || h.text || "-"}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => { const target = detailItem; setDetailItem(null); openSendDmModal(target); }}>
                给 TA 发信息
              </button>
              <button className="btn btn-primary" onClick={() => setDetailItem(null)}>关闭</button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 5: Batch Add Tags */}
      {bulkTagOpen && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 460 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <strong>批量添加标签（已选 {selectedIds.length} 条）</strong>
              <button className="btn btn-sm btn-ghost" onClick={() => setBulkTagOpen(false)}>✕</button>
            </div>
            <div className="modal-body">
              <div>
                <label className="field-label">标签名称（多个可用逗号或换行分隔）</label>
                <input
                  className="input"
                  value={bulkTagInput}
                  onChange={(e) => setBulkTagInput(e.target.value)}
                  placeholder="例如：高意向, 待二次触达"
                />
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setBulkTagOpen(false)}>取消</button>
              <button className="btn btn-primary" disabled={bulkBusy} onClick={() => void handleSubmitBulkTags()}>
                {bulkBusy ? "处理中..." : "确认添加"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
