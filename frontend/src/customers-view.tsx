import { type ReactNode, useCallback, useEffect, useState } from "react";
import { Button, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface, DialogTitle, Input, Select, Tab, TabList } from "@fluentui/react-components";
import { useI18n } from "./i18n";

type Customer = {
  id: number;
  telegram_user_id: string;
  access_hash: string;
  username: string;
  display_name: string;
  language_code: string;
  phone: string;
  bio: string;
  tags: string;
  source: string;
  hit_records: string;
  notes: string;
  can_message: number | null;
  can_message_reason: string;
  can_invite: number | null;
  can_invite_reason: string;
  status: string;
  created_at: string;
  updated_at: string;
};

type HitRecord = { task_id: number; account_id?: number; group_link: string; keyword: string; message: string; time: string };
type Account = { id: number; phone: string; display_name: string; status: string; group_name?: string };
type Stats = { total: number; today_new: number; status_counts: Record<string, number> };
type FeedbackTone = "success" | "error";
type Contact = {
  id: number;
  telegram_user_id: string;
  username: string;
  display_name: string;
  language_code: string;
  is_premium: number;
  message_count: number;
  groups_seen: string;
  sampled_messages: string;
  source_task_ids: string;
  tags: string;
  can_message: number | null;
  can_message_reason: string;
  can_invite: number | null;
  can_invite_reason: string;
  status: string;
  last_seen_at: string;
  created_at: string;
};

const STATUS_OPTIONS = [
  { value: "new", labelKey: "customers.statusNew" },
  { value: "contacted", labelKey: "customers.statusContacted" },
  { value: "following", labelKey: "customers.statusFollowing" },
  { value: "converted", labelKey: "customers.statusConverted" },
  { value: "invalid", labelKey: "customers.statusInvalid" },
];

function formatCustomerStatus(status: string, t: (key: string, params?: Record<string, string | number>) => string) {
  const option = STATUS_OPTIONS.find((item) => item.value === status);
  return option ? t(option.labelKey) : status;
}

function formatContactStatus(status: string, t: (key: string, params?: Record<string, string | number>) => string) {
  if (status === "promoted") return t("customers.statusPromoted");
  if (status === "excluded") return t("customers.statusExcluded");
  return t("customers.statusActive");
}

function IconActionButton({ children, className = "", disabled = false, label, onClick }: { children: ReactNode; className?: string; disabled?: boolean; label: string; onClick: () => void }) {
  return <button aria-label={label} className={`customers-action-btn icon ${className}`.trim()} disabled={disabled} onClick={onClick} title={label} type="button">{children}</button>;
}

function MessageActionIcon() {
  return <svg aria-hidden="true" fill="none" height="16" viewBox="0 0 24 24" width="16"><path d="M5 6.8A3.8 3.8 0 0 1 8.8 3h6.4A3.8 3.8 0 0 1 19 6.8v4.4a3.8 3.8 0 0 1-3.8 3.8H11l-4.2 3.2a.8.8 0 0 1-1.3-.6V15A3.8 3.8 0 0 1 5 11.2V6.8Z" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.8" /><path d="M9 8h6M9 11h4" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /></svg>;
}

function EditActionIcon() {
  return <svg aria-hidden="true" fill="none" height="16" viewBox="0 0 24 24" width="16"><path d="M4 19.5 8.4 18 18 8.4 15.6 6 6 15.6 4.5 20Z" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.8" /><path d="m14.5 7.1 2.4 2.4" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /></svg>;
}

function PromoteActionIcon() {
  return <svg aria-hidden="true" fill="none" height="16" viewBox="0 0 24 24" width="16"><path d="M12 19V5" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /><path d="m6.5 10.5 5.5-5.5 5.5 5.5" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" /><path d="M5 20h14" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /></svg>;
}

function DetailActionIcon() {
  return <svg aria-hidden="true" fill="none" height="16" viewBox="0 0 24 24" width="16"><path d="M12 5.5c5 0 8 6.5 8 6.5s-3 6.5-8 6.5S4 12 4 12s3-6.5 8-6.5Z" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.8" /><circle cx="12" cy="12" r="2.5" stroke="currentColor" strokeWidth="1.8" /></svg>;
}

function DeleteActionIcon() {
  return <svg aria-hidden="true" fill="none" height="16" viewBox="0 0 24 24" width="16"><path d="M6 6 18 18M18 6 6 18" stroke="currentColor" strokeLinecap="round" strokeWidth="2" /></svg>;
}

export function CustomersView({ apiBase, onShowFeedback }: { apiBase: string; onShowFeedback: (tone: FeedbackTone, text: string) => void }) {
  const { t } = useI18n();
  const [activeTab, setActiveTab] = useState<"customers" | "contacts">("customers");
  const [items, setItems] = useState<Customer[]>([]);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [stats, setStats] = useState<Stats>({ total: 0, today_new: 0, status_counts: {} });
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [messageFilter, setMessageFilter] = useState("");
  const [inviteFilter, setInviteFilter] = useState("");
  const [loading, setLoading] = useState(false);
  const [addDialogOpen, setAddDialogOpen] = useState(false);
  const [addDraft, setAddDraft] = useState({ telegram_user_id: "", username: "", display_name: "", language_code: "", notes: "", tags: "" });
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [detailCustomer, setDetailCustomer] = useState<Customer | null>(null);
  const [editingCustomer, setEditingCustomer] = useState<Customer | null>(null);
  const [editDraft, setEditDraft] = useState({ language_code: "", notes: "", status: "", tags: "" });
  const [followCustomer, setFollowCustomer] = useState<Customer | null>(null);
  const [followAccountId, setFollowAccountId] = useState("");
  const [followText, setFollowText] = useState("");
  const [followSending, setFollowSending] = useState(false);
  const pageSize = 50;

  const loadCustomers = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
      if (search) params.set("search", search);
      if (statusFilter) params.set("status", statusFilter);
      if (sourceFilter) params.set("source", sourceFilter);
      if (messageFilter) params.set("can_message", messageFilter);
      if (inviteFilter) params.set("can_invite", inviteFilter);
      const res = await fetch(`${apiBase}/api/customers?${params}`);
      const data = await res.json();
      setItems(data.items || []);
      setTotal(data.total || 0);
    } catch { /* ignore */ }
    setLoading(false);
  }, [apiBase, page, search, statusFilter, sourceFilter, messageFilter, inviteFilter]);

  const loadStats = useCallback(async () => {
    try {
      const res = await fetch(`${apiBase}/api/customers/stats`);
      setStats(await res.json());
    } catch { /* ignore */ }
  }, [apiBase]);

  const loadAccounts = useCallback(async () => {
    try {
      const res = await fetch(`${apiBase}/api/accounts`);
      const data = await res.json();
      setAccounts(data.items || []);
    } catch { /* ignore */ }
  }, [apiBase]);

  useEffect(() => { if (activeTab === "customers") loadCustomers(); }, [activeTab, loadCustomers]);
  useEffect(() => { if (activeTab === "customers") loadStats(); }, [activeTab, loadStats]);
  useEffect(() => { loadAccounts(); }, [loadAccounts]);

  const parseTags = (raw: string): string[] => {
    try { const arr = JSON.parse(raw); return Array.isArray(arr) ? arr : []; } catch { return []; }
  };
  const parseHitRecords = (raw: string): HitRecord[] => {
    try { const arr = JSON.parse(raw); return Array.isArray(arr) ? arr : []; } catch { return []; }
  };
  const renderPolicy = (value: number | null | undefined, reason?: string) => (
    <span className={`customers-policy-chip ${value === 1 ? "allowed" : value === 0 ? "blocked" : "unknown"}`} title={reason || ""}>
      {value === 1 ? t("customers.allowed") : value === 0 ? t("customers.blocked") : "-"}
    </span>
  );

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  const handleAdd = async () => {
    const tags = addDraft.tags.split(/[,，]/).map(t => t.trim()).filter(Boolean);
    await fetch(`${apiBase}/api/customers`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...addDraft, tags }) });
    setAddDialogOpen(false);
    setAddDraft({ telegram_user_id: "", username: "", display_name: "", language_code: "", notes: "", tags: "" });
    onShowFeedback("success", t("customers.customerAdded"));
    loadCustomers(); loadStats();
  };

  const handleDelete = async (id: number) => {
    await fetch(`${apiBase}/api/customers/${id}`, { method: "DELETE" });
    onShowFeedback("success", t("customers.deleted"));
    loadCustomers(); loadStats();
  };

  const handleBatchDelete = async () => {
    if (selectedIds.size === 0) return;
    await fetch(`${apiBase}/api/customers/batch-delete`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ customer_ids: [...selectedIds] }) });
    setSelectedIds(new Set());
    onShowFeedback("success", t("customers.deletedCount", { count: selectedIds.size }));
    loadCustomers(); loadStats();
  };

  const handleEditSave = async () => {
    if (!editingCustomer) return;
    const tags = editDraft.tags.split(/[,，]/).map(t => t.trim()).filter(Boolean);
    await fetch(`${apiBase}/api/customers/${editingCustomer.id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ language_code: editDraft.language_code, notes: editDraft.notes, status: editDraft.status, tags }) });
    setEditingCustomer(null);
    onShowFeedback("success", t("customers.updated"));
    loadCustomers(); loadStats();
  };

  const openEdit = (c: Customer) => {
    setEditingCustomer(c);
    setEditDraft({ language_code: c.language_code || "", notes: c.notes, status: c.status, tags: parseTags(c.tags).join(", ") });
  };

  const openFollow = (c: Customer) => {
    const latestHit = [...parseHitRecords(c.hit_records)].reverse().find(h => h.account_id);
    const fallbackAccount = accounts.find(account => account.status === "online") || accounts[0];
    const prefix = latestHit ? t("customers.followPrefixWithKeyword", { keyword: latestHit.keyword }) : t("customers.followPrefixGeneric");
    setFollowCustomer(c);
    setFollowAccountId(latestHit?.account_id ? String(latestHit.account_id) : fallbackAccount ? String(fallbackAccount.id) : "");
    setFollowText(prefix);
  };

  const handleFollowSend = async () => {
    if (!followCustomer || !followText.trim()) return;
    setFollowSending(true);
    try {
      const res = await fetch(`${apiBase}/api/customers/${followCustomer.id}/send-message`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: followText.trim(), account_id: followAccountId ? Number(followAccountId) : undefined }) });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.message || t("customers.sendFailed"));
      onShowFeedback("success", t("customers.followSent"));
      setFollowCustomer(null);
      setFollowText("");
      loadCustomers(); loadStats();
    } catch (error) {
      onShowFeedback("error", error instanceof Error ? error.message : t("customers.sendFailed"));
    }
    setFollowSending(false);
  };

  const toggleSelect = (id: number) => {
    setSelectedIds(prev => { const next = new Set(prev); next.has(id) ? next.delete(id) : next.add(id); return next; });
  };
  const allSelected = items.length > 0 && items.every(i => selectedIds.has(i.id));
  const toggleAll = () => {
    if (allSelected) setSelectedIds(new Set());
    else setSelectedIds(new Set(items.map(i => i.id)));
  };

  return (
    <div className="customers-page">
      <TabList className="pretty-tabs" selectedValue={activeTab} onTabSelect={(_, data) => setActiveTab(data.value as "customers" | "contacts")}>
        <Tab value="customers">{t("customers.customers")}</Tab>
        <Tab value="contacts">{t("customers.contacts")}</Tab>
      </TabList>
      {activeTab === "contacts" && <ContactsPanel apiBase={apiBase} onShowFeedback={onShowFeedback} parseTags={parseTags} />}
      {activeTab === "customers" && <>
      {/* Stats */}
      <div className="customers-stats-row">
        <span className="customers-stat-card">{t("customers.totalCustomers")} <strong>{stats.total}</strong></span>
        <span className="customers-stat-card">{t("customers.todayNew")} <strong>{stats.today_new}</strong></span>
        <span className="customers-stat-card">{t("customers.pendingFollow")} <strong>{stats.status_counts?.["new"] || 0}</strong></span>
        <span className="customers-stat-card">{t("customers.converted")} <strong>{stats.status_counts?.["converted"] || 0}</strong></span>
      </div>
      {/* Toolbar */}
      <div className="customers-toolbar">
        <Input className="customers-search" placeholder={t("customers.searchPlaceholder")} value={search} onChange={(_, d) => { setSearch(d.value); setPage(1); }} />
        <Select value={statusFilter} onChange={(_, d) => { setStatusFilter(d.value); setPage(1); }}>
          <option value="">{t("customers.allStatus")}</option>
          {STATUS_OPTIONS.map(o => <option key={o.value} value={o.value}>{t(o.labelKey)}</option>)}
        </Select>
        <Select value={sourceFilter} onChange={(_, d) => { setSourceFilter(d.value); setPage(1); }}>
          <option value="">{t("customers.allSources")}</option>
          <option value="manual">{t("customers.sourceManual")}</option>
          <option value="monitor">{t("customers.sourceMonitor")}</option>
          <option value="contact">{t("customers.sourceContact")}</option>
        </Select>
        <Select value={messageFilter} onChange={(_, d) => { setMessageFilter(d.value); setPage(1); }}>
          <option value="">{t("customers.messagePolicy")}</option>
          <option value="true">{t("customers.allowed")}</option>
          <option value="false">{t("customers.blocked")}</option>
        </Select>
        <Select value={inviteFilter} onChange={(_, d) => { setInviteFilter(d.value); setPage(1); }}>
          <option value="">{t("customers.invitePolicy")}</option>
          <option value="true">{t("customers.allowed")}</option>
          <option value="false">{t("customers.blocked")}</option>
        </Select>
        <Button appearance="primary" onClick={() => setAddDialogOpen(true)}>+ {t("customers.add")}</Button>
        {selectedIds.size > 0 && <Button appearance="secondary" onClick={handleBatchDelete}>{t("customers.batchDelete", { count: selectedIds.size })}</Button>}
      </div>
      {/* Table */}
      <div className="customers-table">
        <div className="customers-table-header">
          <span className="customers-cell-check"><input type="checkbox" checked={allSelected} onChange={toggleAll} /></span>
          <span>{t("customers.nickname")}</span><span>{t("customers.username")}</span><span>{t("customers.tags")}</span><span>{t("customers.language")}</span><span>{t("customers.source")}</span><span>{t("customers.hitCount")}</span><span>{t("customers.messagePolicy")}</span><span>{t("customers.invitePolicy")}</span><span>{t("customers.status")}</span><span>{t("customers.updatedAt")}</span><span>{t("customers.actions")}</span>
        </div>
        <div className="customers-table-body">
          {loading && <div className="customers-table-empty">{t("customers.loading")}</div>}
          {!loading && items.length === 0 && <div className="customers-table-empty">{t("customers.noCustomers")}</div>}
          {!loading && items.map(c => {
            const tags = parseTags(c.tags);
            const hitCount = parseHitRecords(c.hit_records).length;
            return (
              <div className="customers-table-row" key={c.id}>
                <span className="customers-cell-check"><input type="checkbox" checked={selectedIds.has(c.id)} onChange={() => toggleSelect(c.id)} /></span>
                <span className="customers-cell-ellipsis">{c.display_name || "-"}</span>
                <span className="customers-cell-ellipsis">{c.username ? `@${c.username}` : c.telegram_user_id ? `ID: ${c.telegram_user_id}` : "-"}</span>
                <span className="customers-cell-tags">{tags.length > 0 ? tags.map(t => <span className="customers-tag" key={t}>{t}</span>) : "-"}</span>
                <span>{c.language_code || "-"}</span>
                <span>{c.source === "monitor" ? t("customers.sourceMonitor") : c.source === "contact" ? t("customers.sourceContact") : t("customers.sourceManual")}</span>
                <span className="customers-cell-hit" onClick={() => setDetailCustomer(c)} style={{ cursor: hitCount > 0 ? "pointer" : "default", textDecoration: hitCount > 0 ? "underline" : "none" }}>{hitCount}</span>
                <span>{renderPolicy(c.can_message, c.can_message_reason)}</span>
                <span>{renderPolicy(c.can_invite, c.can_invite_reason)}</span>
                <span><span className={`status-chip customer-status-${c.status}`}>{formatCustomerStatus(c.status, t)}</span></span>
                <span className="customers-cell-ellipsis">{c.updated_at?.slice(0, 16) || "-"}</span>
                <span className="customers-cell-actions">
                  <IconActionButton label={t("customers.follow")} onClick={() => openFollow(c)}><MessageActionIcon /></IconActionButton>
                  <IconActionButton label={t("customers.edit")} onClick={() => openEdit(c)}><EditActionIcon /></IconActionButton>
                  <IconActionButton className="delete" label={t("customers.delete")} onClick={() => handleDelete(c.id)}><DeleteActionIcon /></IconActionButton>
                </span>
              </div>
            );
          })}
        </div>
      </div>
      {/* Pagination */}
      {totalPages > 1 && (
        <div className="customers-pagination">
          <Button appearance="subtle" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>←</Button>
          <span>{page} / {totalPages}</span>
          <Button appearance="subtle" disabled={page >= totalPages} onClick={() => setPage(p => p + 1)}>→</Button>
        </div>
      )}

      {/* Add Dialog */}
      <Dialog open={addDialogOpen} onOpenChange={(_, d) => setAddDialogOpen(d.open)}>
        <DialogSurface><DialogBody>
          <DialogTitle>{t("customers.addCustomer")}</DialogTitle>
          <DialogContent>
            <div className="customers-dialog-fields">
              <label>{t("customers.telegramUserId")}<Input value={addDraft.telegram_user_id} onChange={(_, d) => setAddDraft(prev => ({ ...prev, telegram_user_id: d.value }))} /></label>
              <label>{t("customers.username")}<Input value={addDraft.username} onChange={(_, d) => setAddDraft(prev => ({ ...prev, username: d.value }))} /></label>
              <label>{t("customers.nickname")}<Input value={addDraft.display_name} onChange={(_, d) => setAddDraft(prev => ({ ...prev, display_name: d.value }))} /></label>
              <label>{t("customers.language")}<Input placeholder="zh, en, ru" value={addDraft.language_code} onChange={(_, d) => setAddDraft(prev => ({ ...prev, language_code: d.value }))} /></label>
              <label>{t("customers.tagsComma")}<Input value={addDraft.tags} onChange={(_, d) => setAddDraft(prev => ({ ...prev, tags: d.value }))} /></label>
              <label>{t("customers.notes")}<Input value={addDraft.notes} onChange={(_, d) => setAddDraft(prev => ({ ...prev, notes: d.value }))} /></label>
            </div>
          </DialogContent>
          <DialogActions><Button appearance="primary" onClick={handleAdd}>{t("customers.confirm")}</Button><Button onClick={() => setAddDialogOpen(false)}>{t("common.cancel")}</Button></DialogActions>
        </DialogBody></DialogSurface>
      </Dialog>

      {/* Edit Dialog */}
      <Dialog open={!!editingCustomer} onOpenChange={(_, d) => { if (!d.open) setEditingCustomer(null); }}>
        <DialogSurface><DialogBody>
          <DialogTitle>{t("customers.editCustomer")}</DialogTitle>
          <DialogContent>
            <div className="customers-dialog-fields">
              <label>{t("customers.status")}<Select value={editDraft.status} onChange={(_, d) => setEditDraft(prev => ({ ...prev, status: d.value }))}>
                {STATUS_OPTIONS.map(o => <option key={o.value} value={o.value}>{t(o.labelKey)}</option>)}
              </Select></label>
              <label>{t("customers.language")}<Input placeholder="zh, en, ru" value={editDraft.language_code} onChange={(_, d) => setEditDraft(prev => ({ ...prev, language_code: d.value }))} /></label>
              <label>{t("customers.tagsComma")}<Input value={editDraft.tags} onChange={(_, d) => setEditDraft(prev => ({ ...prev, tags: d.value }))} /></label>
              <label>{t("customers.notes")}<Input value={editDraft.notes} onChange={(_, d) => setEditDraft(prev => ({ ...prev, notes: d.value }))} /></label>
            </div>
          </DialogContent>
          <DialogActions><Button appearance="primary" onClick={handleEditSave}>{t("customers.save")}</Button><Button onClick={() => setEditingCustomer(null)}>{t("common.cancel")}</Button></DialogActions>
        </DialogBody></DialogSurface>
      </Dialog>

      {/* Detail Panel (hit records) */}
      <Dialog open={!!detailCustomer} onOpenChange={(_, d) => { if (!d.open) setDetailCustomer(null); }}>
        <DialogSurface><DialogBody>
          <DialogTitle>{t("customers.hitRecords", { name: detailCustomer?.display_name || detailCustomer?.username || t("customers.unknown") })}</DialogTitle>
          <DialogContent>
            <div className="customers-hit-list">
              {detailCustomer && parseHitRecords(detailCustomer.hit_records).length === 0 && <p>{t("customers.noHitRecords")}</p>}
              {detailCustomer && parseHitRecords(detailCustomer.hit_records).map((h, i) => (
                <div className="customers-hit-item" key={i}>
                  <span className="customers-hit-time">{h.time}</span>
                  <span className="customers-hit-keyword">{t("customers.keyword")}: {h.keyword}</span>
                  <span className="customers-hit-account">{t("customers.sourceAccountId")}: {h.account_id || t("customers.unknown")}</span>
                  <span className="customers-hit-group">{t("customers.group")}: {h.group_link}</span>
                  <p className="customers-hit-message">{h.message}</p>
                </div>
              ))}
            </div>
          </DialogContent>
          <DialogActions><Button onClick={() => setDetailCustomer(null)}>{t("customers.close")}</Button></DialogActions>
        </DialogBody></DialogSurface>
      </Dialog>

      {/* Follow-up Dialog */}
      <Dialog open={!!followCustomer} onOpenChange={(_, d) => { if (!d.open) setFollowCustomer(null); }}>
        <DialogSurface><DialogBody>
          <DialogTitle>{t("customers.followCustomer", { name: followCustomer?.display_name || followCustomer?.username || followCustomer?.telegram_user_id || t("customers.unknown") })}</DialogTitle>
          <DialogContent>
            <div className="customers-dialog-fields">
              <label>{t("customers.targetUser")}<Input readOnly value={followCustomer?.username ? `@${followCustomer.username}` : `ID: ${followCustomer?.telegram_user_id || "-"}`} /></label>
              <label>{t("customers.sendingAccount")}<Select value={followAccountId} onChange={(_, d) => setFollowAccountId(d.value)}>
                <option value="">{t("customers.chooseSendingAccount")}</option>
                {accounts.map(account => <option key={account.id} value={String(account.id)}>{account.phone || account.display_name || account.id} · {account.status === "online" ? t("customers.online") : account.status || t("customers.offline")}{account.group_name ? ` · ${account.group_name}` : ""}</option>)}
              </Select></label>
              <label>{t("customers.messageContent")}<textarea className="customers-follow-textarea" value={followText} onChange={(event) => setFollowText(event.target.value)} /></label>
            </div>
          </DialogContent>
          <DialogActions><Button appearance="primary" disabled={followSending || !followText.trim() || !followAccountId} onClick={handleFollowSend}>{followSending ? t("customers.sending") : t("customers.send")}</Button><Button disabled={followSending} onClick={() => setFollowCustomer(null)}>{t("common.cancel")}</Button></DialogActions>
        </DialogBody></DialogSurface>
      </Dialog>
      </>}
    </div>
  );
}

function ContactsPanel({ apiBase, onShowFeedback, parseTags }: { apiBase: string; onShowFeedback: (tone: FeedbackTone, text: string) => void; parseTags: (raw: string) => string[] }) {
  const { t } = useI18n();
  const [items, setItems] = useState<Contact[]>([]);
  const [stats, setStats] = useState<Stats>({ total: 0, today_new: 0, status_counts: {} });
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [minMessageCount, setMinMessageCount] = useState("");
  const [messageFilter, setMessageFilter] = useState("");
  const [inviteFilter, setInviteFilter] = useState("");
  const [loading, setLoading] = useState(false);
  const [detailContact, setDetailContact] = useState<Contact | null>(null);
  const pageSize = 50;

  const loadContacts = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
      if (search) params.set("search", search);
      if (statusFilter) params.set("status", statusFilter);
      if (minMessageCount) params.set("min_message_count", minMessageCount);
      if (messageFilter) params.set("can_message", messageFilter);
      if (inviteFilter) params.set("can_invite", inviteFilter);
      const res = await fetch(`${apiBase}/api/contacts?${params}`);
      const data = await res.json();
      setItems(data.items || []);
      setTotal(data.total || 0);
    } catch {
      setItems([]);
      setTotal(0);
    }
    setLoading(false);
  }, [apiBase, page, search, statusFilter, minMessageCount, messageFilter, inviteFilter]);

  const loadStats = useCallback(async () => {
    try {
      const res = await fetch(`${apiBase}/api/contacts/stats`);
      setStats(await res.json());
    } catch { /* ignore */ }
  }, [apiBase]);

  useEffect(() => { loadContacts(); }, [loadContacts]);
  useEffect(() => { loadStats(); }, [loadStats]);

  const promoteContact = async (contact: Contact) => {
    const res = await fetch(`${apiBase}/api/contacts/${contact.id}/promote`, { method: "POST" });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      onShowFeedback("error", data.message || t("customers.promoteFailed"));
      return;
    }
    onShowFeedback("success", t("customers.promotedSuccess"));
    loadContacts();
    loadStats();
  };

  const deleteContact = async (contact: Contact) => {
    await fetch(`${apiBase}/api/contacts/${contact.id}`, { method: "DELETE" });
    onShowFeedback("success", t("customers.contactDeleted"));
    loadContacts();
    loadStats();
  };

  const parseJsonList = (raw: string): any[] => {
    try { const arr = JSON.parse(raw); return Array.isArray(arr) ? arr : []; } catch { return []; }
  };
  const renderPolicy = (value: number | null | undefined, reason?: string) => (
    <span className={`customers-policy-chip ${value === 1 ? "allowed" : value === 0 ? "blocked" : "unknown"}`} title={reason || ""}>
      {value === 1 ? t("customers.allowed") : value === 0 ? t("customers.blocked") : "-"}
    </span>
  );

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <>
      <div className="customers-stats-row">
        <span className="customers-stat-card">{t("customers.totalContacts")} <strong>{stats.total}</strong></span>
        <span className="customers-stat-card">{t("customers.todayNew")} <strong>{stats.today_new}</strong></span>
        <span className="customers-stat-card">{t("customers.activeNow")} <strong>{stats.status_counts?.["active"] || 0}</strong></span>
        <span className="customers-stat-card">{t("customers.promoted")} <strong>{stats.status_counts?.["promoted"] || 0}</strong></span>
      </div>
      <div className="customers-toolbar">
        <Input className="customers-search" placeholder={t("customers.searchPlaceholder")} value={search} onChange={(_, d) => { setSearch(d.value); setPage(1); }} />
        <Select value={statusFilter} onChange={(_, d) => { setStatusFilter(d.value); setPage(1); }}>
          <option value="">{t("customers.allStatus")}</option>
          <option value="active">{t("customers.statusActive")}</option>
          <option value="promoted">{t("customers.promotedCustomers")}</option>
          <option value="excluded">{t("customers.statusExcluded")}</option>
        </Select>
        <Input style={{ width: 150 }} placeholder={t("customers.minMessageCount")} value={minMessageCount} onChange={(_, d) => { setMinMessageCount(d.value.replace(/\D/g, "")); setPage(1); }} />
        <Select value={messageFilter} onChange={(_, d) => { setMessageFilter(d.value); setPage(1); }}>
          <option value="">{t("customers.messagePolicy")}</option>
          <option value="true">{t("customers.allowed")}</option>
          <option value="false">{t("customers.blocked")}</option>
        </Select>
        <Select value={inviteFilter} onChange={(_, d) => { setInviteFilter(d.value); setPage(1); }}>
          <option value="">{t("customers.invitePolicy")}</option>
          <option value="true">{t("customers.allowed")}</option>
          <option value="false">{t("customers.blocked")}</option>
        </Select>
      </div>
      <div className="customers-table">
        <div className="customers-table-header contacts-table-row">
          <span>{t("customers.nickname")}</span><span>{t("customers.username")}</span><span>{t("customers.tags")}</span><span>{t("customers.language")}</span><span>{t("customers.messageCount")}</span><span>{t("customers.messagePolicy")}</span><span>{t("customers.invitePolicy")}</span><span>{t("customers.lastActive")}</span><span>{t("customers.status")}</span><span>{t("customers.actions")}</span>
        </div>
        <div className="customers-table-body">
          {loading && <div className="customers-table-empty">{t("customers.loading")}</div>}
          {!loading && items.length === 0 && <div className="customers-table-empty">{t("customers.noContacts")}</div>}
          {!loading && items.map((item) => {
            const tags = parseTags(item.tags);
            return (
              <div className="customers-table-row contacts-table-row" key={item.id}>
                <span className="customers-cell-ellipsis">{item.display_name || "-"}</span>
                <span className="customers-cell-ellipsis">{item.username ? `@${item.username}` : item.telegram_user_id ? `ID: ${item.telegram_user_id}` : "-"}</span>
                <span className="customers-cell-tags">{tags.length > 0 ? tags.map(t => <span className="customers-tag" key={t}>{t}</span>) : "-"}</span>
                <span>{item.language_code || "-"}</span>
                <span className="customers-cell-hit" onClick={() => setDetailContact(item)} style={{ cursor: "pointer", textDecoration: "underline" }}>{item.message_count}</span>
                <span>{renderPolicy(item.can_message, item.can_message_reason)}</span>
                <span>{renderPolicy(item.can_invite, item.can_invite_reason)}</span>
                <span className="customers-cell-ellipsis">{item.last_seen_at?.slice(0, 16).replace("T", " ") || "-"}</span>
                <span><span className={`status-chip customer-status-${item.status}`}>{formatContactStatus(item.status, t)}</span></span>
                <span className="customers-cell-actions">
                  <IconActionButton disabled={item.status === "promoted"} label={t("customers.promote")} onClick={() => promoteContact(item)}><PromoteActionIcon /></IconActionButton>
                  <IconActionButton label={t("customers.details")} onClick={() => setDetailContact(item)}><DetailActionIcon /></IconActionButton>
                  <IconActionButton className="delete" label={t("customers.delete")} onClick={() => deleteContact(item)}><DeleteActionIcon /></IconActionButton>
                </span>
              </div>
            );
          })}
        </div>
      </div>
      {totalPages > 1 && (
        <div className="customers-pagination">
          <Button appearance="subtle" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>←</Button>
          <span>{page} / {totalPages}</span>
          <Button appearance="subtle" disabled={page >= totalPages} onClick={() => setPage(p => p + 1)}>→</Button>
        </div>
      )}
      <Dialog open={!!detailContact} onOpenChange={(_, d) => { if (!d.open) setDetailContact(null); }}>
        <DialogSurface><DialogBody>
          <DialogTitle>{t("customers.contactDetails", { name: detailContact?.display_name || detailContact?.username || t("customers.unknown") })}</DialogTitle>
          <DialogContent>
            <div className="customers-hit-list">
              <h4>{t("customers.activeGroups")}</h4>
              {detailContact && parseJsonList(detailContact.groups_seen).map((g, i) => (
                <div className="customers-hit-item" key={`g-${i}`}>
                  <span>{g.group_name || g.group_link}</span>
                  <span>{t("customers.messageCount")}: {g.count || 0}</span>
                  <span>{t("customers.recent")}: {g.last_at || "-"}</span>
                </div>
              ))}
              <h4>{t("customers.sampledMessages")}</h4>
              {detailContact && parseJsonList(detailContact.sampled_messages).map((m, i) => (
                <div className="customers-hit-item" key={`m-${i}`}>
                  <span className="customers-hit-time">{m.time}</span>
                  <span className="customers-hit-group">{m.group_link}</span>
                  <p className="customers-hit-message">{m.text || "-"}</p>
                </div>
              ))}
            </div>
          </DialogContent>
          <DialogActions><Button onClick={() => setDetailContact(null)}>{t("customers.close")}</Button></DialogActions>
        </DialogBody></DialogSurface>
      </Dialog>
    </>
  );
}
