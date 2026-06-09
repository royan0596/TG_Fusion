import { useCallback, useEffect, useMemo, useState } from "react";
import { Button, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface, DialogTitle, Input, Select, Tab, TabList } from "@fluentui/react-components";

type Customer = {
  id: number;
  telegram_user_id: string;
  access_hash: string;
  username: string;
  display_name: string;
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
  { value: "new", label: "新客户" },
  { value: "contacted", label: "已联系" },
  { value: "following", label: "跟进中" },
  { value: "converted", label: "已转化" },
  { value: "invalid", label: "无效" },
];

export function CustomersView({ apiBase, onShowFeedback }: { apiBase: string; onShowFeedback: (tone: FeedbackTone, text: string) => void }) {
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
  const [addDraft, setAddDraft] = useState({ telegram_user_id: "", username: "", display_name: "", notes: "", tags: "" });
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [detailCustomer, setDetailCustomer] = useState<Customer | null>(null);
  const [editingCustomer, setEditingCustomer] = useState<Customer | null>(null);
  const [editDraft, setEditDraft] = useState({ notes: "", status: "", tags: "" });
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
      {value === 1 ? "可以" : value === 0 ? "不可以" : "-"}
    </span>
  );

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  const handleAdd = async () => {
    const tags = addDraft.tags.split(/[,，]/).map(t => t.trim()).filter(Boolean);
    await fetch(`${apiBase}/api/customers`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...addDraft, tags }) });
    setAddDialogOpen(false);
    setAddDraft({ telegram_user_id: "", username: "", display_name: "", notes: "", tags: "" });
    onShowFeedback("success", "客户已添加");
    loadCustomers(); loadStats();
  };

  const handleDelete = async (id: number) => {
    await fetch(`${apiBase}/api/customers/${id}`, { method: "DELETE" });
    onShowFeedback("success", "已删除");
    loadCustomers(); loadStats();
  };

  const handleBatchDelete = async () => {
    if (selectedIds.size === 0) return;
    await fetch(`${apiBase}/api/customers/batch-delete`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ customer_ids: [...selectedIds] }) });
    setSelectedIds(new Set());
    onShowFeedback("success", `已删除 ${selectedIds.size} 条`);
    loadCustomers(); loadStats();
  };

  const handleEditSave = async () => {
    if (!editingCustomer) return;
    const tags = editDraft.tags.split(/[,，]/).map(t => t.trim()).filter(Boolean);
    await fetch(`${apiBase}/api/customers/${editingCustomer.id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ notes: editDraft.notes, status: editDraft.status, tags }) });
    setEditingCustomer(null);
    onShowFeedback("success", "已更新");
    loadCustomers(); loadStats();
  };

  const openEdit = (c: Customer) => {
    setEditingCustomer(c);
    setEditDraft({ notes: c.notes, status: c.status, tags: parseTags(c.tags).join(", ") });
  };

  const openFollow = (c: Customer) => {
    const latestHit = [...parseHitRecords(c.hit_records)].reverse().find(h => h.account_id);
    const fallbackAccount = accounts.find(account => account.status === "online") || accounts[0];
    const prefix = latestHit ? `你好，我看到你刚刚在群里提到「${latestHit.keyword}」，想进一步了解一下你的需求。` : "你好，想进一步了解一下你的需求。";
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
      if (!res.ok || !data.ok) throw new Error(data.message || "发送失败");
      onShowFeedback("success", "跟进消息已发送");
      setFollowCustomer(null);
      setFollowText("");
      loadCustomers(); loadStats();
    } catch (error) {
      onShowFeedback("error", error instanceof Error ? error.message : "发送失败");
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
        <Tab value="customers">客户</Tab>
        <Tab value="contacts">联系人</Tab>
      </TabList>
      {activeTab === "contacts" && <ContactsPanel apiBase={apiBase} onShowFeedback={onShowFeedback} parseTags={parseTags} />}
      {activeTab === "customers" && <>
      {/* Stats */}
      <div className="customers-stats-row">
        <span className="customers-stat-card">总客户 <strong>{stats.total}</strong></span>
        <span className="customers-stat-card">今日新增 <strong>{stats.today_new}</strong></span>
        <span className="customers-stat-card">待跟进 <strong>{stats.status_counts?.["new"] || 0}</strong></span>
        <span className="customers-stat-card">已转化 <strong>{stats.status_counts?.["converted"] || 0}</strong></span>
      </div>
      {/* Toolbar */}
      <div className="customers-toolbar">
        <Input className="customers-search" placeholder="搜索用户名/昵称/备注" value={search} onChange={(_, d) => { setSearch(d.value); setPage(1); }} />
        <Select value={statusFilter} onChange={(_, d) => { setStatusFilter(d.value); setPage(1); }}>
          <option value="">全部状态</option>
          {STATUS_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
        </Select>
        <Select value={sourceFilter} onChange={(_, d) => { setSourceFilter(d.value); setPage(1); }}>
          <option value="">全部来源</option>
          <option value="manual">手动</option>
          <option value="monitor">监控</option>
          <option value="contact">联系人</option>
        </Select>
        <Select value={messageFilter} onChange={(_, d) => { setMessageFilter(d.value); setPage(1); }}>
          <option value="">私信策略</option>
          <option value="true">可以</option>
          <option value="false">不可以</option>
        </Select>
        <Select value={inviteFilter} onChange={(_, d) => { setInviteFilter(d.value); setPage(1); }}>
          <option value="">受邀策略</option>
          <option value="true">可以</option>
          <option value="false">不可以</option>
        </Select>
        <Button appearance="primary" onClick={() => setAddDialogOpen(true)}>+ 添加</Button>
        {selectedIds.size > 0 && <Button appearance="secondary" onClick={handleBatchDelete}>批量删除({selectedIds.size})</Button>}
      </div>
      {/* Table */}
      <div className="customers-table">
        <div className="customers-table-header">
          <span className="customers-cell-check"><input type="checkbox" checked={allSelected} onChange={toggleAll} /></span>
          <span>昵称</span><span>用户名</span><span>标签</span><span>来源</span><span>命中次数</span><span>私信策略</span><span>受邀策略</span><span>状态</span><span>更新时间</span><span>操作</span>
        </div>
        <div className="customers-table-body">
          {loading && <div className="customers-table-empty">加载中...</div>}
          {!loading && items.length === 0 && <div className="customers-table-empty">暂无客户数据</div>}
          {!loading && items.map(c => {
            const tags = parseTags(c.tags);
            const hitCount = parseHitRecords(c.hit_records).length;
            return (
              <div className="customers-table-row" key={c.id}>
                <span className="customers-cell-check"><input type="checkbox" checked={selectedIds.has(c.id)} onChange={() => toggleSelect(c.id)} /></span>
                <span className="customers-cell-ellipsis">{c.display_name || "-"}</span>
                <span className="customers-cell-ellipsis">{c.username ? `@${c.username}` : c.telegram_user_id ? `ID: ${c.telegram_user_id}` : "-"}</span>
                <span className="customers-cell-tags">{tags.length > 0 ? tags.map(t => <span className="customers-tag" key={t}>{t}</span>) : "-"}</span>
                <span>{c.source === "monitor" ? "监控" : "手动"}</span>
                <span className="customers-cell-hit" onClick={() => setDetailCustomer(c)} style={{ cursor: hitCount > 0 ? "pointer" : "default", textDecoration: hitCount > 0 ? "underline" : "none" }}>{hitCount}</span>
                <span>{renderPolicy(c.can_message, c.can_message_reason)}</span>
                <span>{renderPolicy(c.can_invite, c.can_invite_reason)}</span>
                <span><span className={`status-chip customer-status-${c.status}`}>{STATUS_OPTIONS.find(o => o.value === c.status)?.label || c.status}</span></span>
                <span className="customers-cell-ellipsis">{c.updated_at?.slice(0, 16) || "-"}</span>
                <span className="customers-cell-actions">
                  <button className="customers-action-btn" onClick={() => openFollow(c)} title="跟进">聊</button>
                  <button className="customers-action-btn" onClick={() => openEdit(c)} title="编辑">✎</button>
                  <button className="customers-action-btn delete" onClick={() => handleDelete(c.id)} title="删除">✕</button>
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
          <DialogTitle>添加客户</DialogTitle>
          <DialogContent>
            <div className="customers-dialog-fields">
              <label>Telegram 用户ID<Input value={addDraft.telegram_user_id} onChange={(_, d) => setAddDraft(prev => ({ ...prev, telegram_user_id: d.value }))} /></label>
              <label>用户名<Input value={addDraft.username} onChange={(_, d) => setAddDraft(prev => ({ ...prev, username: d.value }))} /></label>
              <label>昵称<Input value={addDraft.display_name} onChange={(_, d) => setAddDraft(prev => ({ ...prev, display_name: d.value }))} /></label>
              <label>标签（逗号分隔）<Input value={addDraft.tags} onChange={(_, d) => setAddDraft(prev => ({ ...prev, tags: d.value }))} /></label>
              <label>备注<Input value={addDraft.notes} onChange={(_, d) => setAddDraft(prev => ({ ...prev, notes: d.value }))} /></label>
            </div>
          </DialogContent>
          <DialogActions><Button appearance="primary" onClick={handleAdd}>确定</Button><Button onClick={() => setAddDialogOpen(false)}>取消</Button></DialogActions>
        </DialogBody></DialogSurface>
      </Dialog>

      {/* Edit Dialog */}
      <Dialog open={!!editingCustomer} onOpenChange={(_, d) => { if (!d.open) setEditingCustomer(null); }}>
        <DialogSurface><DialogBody>
          <DialogTitle>编辑客户</DialogTitle>
          <DialogContent>
            <div className="customers-dialog-fields">
              <label>状态<Select value={editDraft.status} onChange={(_, d) => setEditDraft(prev => ({ ...prev, status: d.value }))}>
                {STATUS_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
              </Select></label>
              <label>标签（逗号分隔）<Input value={editDraft.tags} onChange={(_, d) => setEditDraft(prev => ({ ...prev, tags: d.value }))} /></label>
              <label>备注<Input value={editDraft.notes} onChange={(_, d) => setEditDraft(prev => ({ ...prev, notes: d.value }))} /></label>
            </div>
          </DialogContent>
          <DialogActions><Button appearance="primary" onClick={handleEditSave}>保存</Button><Button onClick={() => setEditingCustomer(null)}>取消</Button></DialogActions>
        </DialogBody></DialogSurface>
      </Dialog>

      {/* Detail Panel (hit records) */}
      <Dialog open={!!detailCustomer} onOpenChange={(_, d) => { if (!d.open) setDetailCustomer(null); }}>
        <DialogSurface><DialogBody>
          <DialogTitle>命中记录 - {detailCustomer?.display_name || detailCustomer?.username || "未知"}</DialogTitle>
          <DialogContent>
            <div className="customers-hit-list">
              {detailCustomer && parseHitRecords(detailCustomer.hit_records).length === 0 && <p>暂无命中记录</p>}
              {detailCustomer && parseHitRecords(detailCustomer.hit_records).map((h, i) => (
                <div className="customers-hit-item" key={i}>
                  <span className="customers-hit-time">{h.time}</span>
                  <span className="customers-hit-keyword">关键词: {h.keyword}</span>
                  <span className="customers-hit-account">来源账号ID: {h.account_id || "未知"}</span>
                  <span className="customers-hit-group">群: {h.group_link}</span>
                  <p className="customers-hit-message">{h.message}</p>
                </div>
              ))}
            </div>
          </DialogContent>
          <DialogActions><Button onClick={() => setDetailCustomer(null)}>关闭</Button></DialogActions>
        </DialogBody></DialogSurface>
      </Dialog>

      {/* Follow-up Dialog */}
      <Dialog open={!!followCustomer} onOpenChange={(_, d) => { if (!d.open) setFollowCustomer(null); }}>
        <DialogSurface><DialogBody>
          <DialogTitle>跟进客户 - {followCustomer?.display_name || followCustomer?.username || followCustomer?.telegram_user_id || "未知"}</DialogTitle>
          <DialogContent>
            <div className="customers-dialog-fields">
              <label>目标用户<Input readOnly value={followCustomer?.username ? `@${followCustomer.username}` : `ID: ${followCustomer?.telegram_user_id || "-"}`} /></label>
              <label>发送账号<Select value={followAccountId} onChange={(_, d) => setFollowAccountId(d.value)}>
                <option value="">请选择发送账号</option>
                {accounts.map(account => <option key={account.id} value={String(account.id)}>{account.phone || account.display_name || account.id} · {account.status === "online" ? "在线" : account.status || "离线"}{account.group_name ? ` · ${account.group_name}` : ""}</option>)}
              </Select></label>
              <label>消息内容<textarea className="customers-follow-textarea" value={followText} onChange={(event) => setFollowText(event.target.value)} /></label>
            </div>
          </DialogContent>
          <DialogActions><Button appearance="primary" disabled={followSending || !followText.trim() || !followAccountId} onClick={handleFollowSend}>{followSending ? "发送中..." : "发送"}</Button><Button disabled={followSending} onClick={() => setFollowCustomer(null)}>取消</Button></DialogActions>
        </DialogBody></DialogSurface>
      </Dialog>
      </>}
    </div>
  );
}

function ContactsPanel({ apiBase, onShowFeedback, parseTags }: { apiBase: string; onShowFeedback: (tone: FeedbackTone, text: string) => void; parseTags: (raw: string) => string[] }) {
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
      onShowFeedback("error", data.message || "提升客户失败");
      return;
    }
    onShowFeedback("success", "已提升为客户");
    loadContacts();
    loadStats();
  };

  const deleteContact = async (contact: Contact) => {
    await fetch(`${apiBase}/api/contacts/${contact.id}`, { method: "DELETE" });
    onShowFeedback("success", "联系人已删除");
    loadContacts();
    loadStats();
  };

  const parseJsonList = (raw: string): any[] => {
    try { const arr = JSON.parse(raw); return Array.isArray(arr) ? arr : []; } catch { return []; }
  };
  const renderPolicy = (value: number | null | undefined, reason?: string) => (
    <span className={`customers-policy-chip ${value === 1 ? "allowed" : value === 0 ? "blocked" : "unknown"}`} title={reason || ""}>
      {value === 1 ? "可以" : value === 0 ? "不可以" : "-"}
    </span>
  );

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <>
      <div className="customers-stats-row">
        <span className="customers-stat-card">总联系人 <strong>{stats.total}</strong></span>
        <span className="customers-stat-card">今日新增 <strong>{stats.today_new}</strong></span>
        <span className="customers-stat-card">活跃中 <strong>{stats.status_counts?.["active"] || 0}</strong></span>
        <span className="customers-stat-card">已提升 <strong>{stats.status_counts?.["promoted"] || 0}</strong></span>
      </div>
      <div className="customers-toolbar">
        <Input className="customers-search" placeholder="搜索用户名/昵称/备注" value={search} onChange={(_, d) => { setSearch(d.value); setPage(1); }} />
        <Select value={statusFilter} onChange={(_, d) => { setStatusFilter(d.value); setPage(1); }}>
          <option value="">全部状态</option>
          <option value="active">活跃</option>
          <option value="promoted">已提升客户</option>
          <option value="excluded">已排除</option>
        </Select>
        <Input style={{ width: 150 }} placeholder="最少消息数" value={minMessageCount} onChange={(_, d) => { setMinMessageCount(d.value.replace(/\D/g, "")); setPage(1); }} />
        <Select value={messageFilter} onChange={(_, d) => { setMessageFilter(d.value); setPage(1); }}>
          <option value="">私信策略</option>
          <option value="true">可以</option>
          <option value="false">不可以</option>
        </Select>
        <Select value={inviteFilter} onChange={(_, d) => { setInviteFilter(d.value); setPage(1); }}>
          <option value="">受邀策略</option>
          <option value="true">可以</option>
          <option value="false">不可以</option>
        </Select>
      </div>
      <div className="customers-table">
        <div className="customers-table-header contacts-table-row">
          <span>昵称</span><span>用户名</span><span>标签</span><span>语言</span><span>消息数</span><span>私信策略</span><span>受邀策略</span><span>末次活跃</span><span>状态</span><span>操作</span>
        </div>
        <div className="customers-table-body">
          {loading && <div className="customers-table-empty">加载中...</div>}
          {!loading && items.length === 0 && <div className="customers-table-empty">暂无联系人数据</div>}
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
                <span><span className={`status-chip customer-status-${item.status}`}>{item.status === "promoted" ? "已提升" : item.status === "excluded" ? "已排除" : "活跃"}</span></span>
                <span className="customers-cell-actions">
                  <button className="customers-action-btn" disabled={item.status === "promoted"} onClick={() => promoteContact(item)} title="提升为客户">升</button>
                  <button className="customers-action-btn" onClick={() => setDetailContact(item)} title="详情">详</button>
                  <button className="customers-action-btn delete" onClick={() => deleteContact(item)} title="删除">✕</button>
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
          <DialogTitle>联系人详情 - {detailContact?.display_name || detailContact?.username || "未知"}</DialogTitle>
          <DialogContent>
            <div className="customers-hit-list">
              <h4>活跃群</h4>
              {detailContact && parseJsonList(detailContact.groups_seen).map((g, i) => (
                <div className="customers-hit-item" key={`g-${i}`}>
                  <span>{g.group_name || g.group_link}</span>
                  <span>消息数: {g.count || 0}</span>
                  <span>最近: {g.last_at || "-"}</span>
                </div>
              ))}
              <h4>采样消息</h4>
              {detailContact && parseJsonList(detailContact.sampled_messages).map((m, i) => (
                <div className="customers-hit-item" key={`m-${i}`}>
                  <span className="customers-hit-time">{m.time}</span>
                  <span className="customers-hit-group">{m.group_link}</span>
                  <p className="customers-hit-message">{m.text || "-"}</p>
                </div>
              ))}
            </div>
          </DialogContent>
          <DialogActions><Button onClick={() => setDetailContact(null)}>关闭</Button></DialogActions>
        </DialogBody></DialogSurface>
      </Dialog>
    </>
  );
}
