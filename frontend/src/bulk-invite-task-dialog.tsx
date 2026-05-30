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
  Input,
  Tab,
  TabList,
} from "@fluentui/react-components";

type Account = {
  id: number;
  group_id: number | null;
  phone: string;
  display_name: string;
  group_name: string;
  status?: string;
};
type AccountGroup = { id: number; name: string };
type DialogTab = "basic" | "contacts" | "accounts";
type ContactLibraryRow = {
  id: number;
  source: "customers" | "contacts";
  telegram_user_id: string;
  username: string;
  display_name: string;
  created_at?: string;
};

export type BulkInviteTaskPayload = {
  id?: number;
  name: string;
  category: "bulk_invite";
  behavior_mode: "bulk_invite";
  description: string;
  group_link: string;
  group_name: string;
  member_count: number;
  creator_account_id: number;
  contact_list: string[];
  account_group_id: number;
  account_ids: number[];
  invites_per_account: number;
  invite_interval_seconds: number;
  max_concurrent_accounts: number;
  exclude_in_group: boolean;
  exclude_privacy_restricted: boolean;
  require_username: boolean;
  status: string;
  // 进度相关（仅运行时）
  progress?: number;
  success_count?: number;
  failed_count?: number;
  pending_count?: number;
  skipped_count?: number;
  working_accounts?: number;
  runtime_seconds?: number;
};

type InitialTask = Partial<Omit<BulkInviteTaskPayload, "category" | "behavior_mode">> & {
  id?: number;
  category?: string;
  behavior_mode?: string;
};

type Props = {
  open: boolean;
  apiBase: string;
  accounts: Account[];
  accountGroups: AccountGroup[];
  editingTask?: InitialTask | null;
  saving?: boolean;
  starting?: boolean;
  onClose: () => void;
  onSave: (
    draft: BulkInviteTaskPayload,
    nextStatus: "draft" | "running",
  ) => Promise<{ ok: boolean; id?: number }>;
};

const DEFAULT_PAYLOAD: Omit<BulkInviteTaskPayload, "id"> = {
  name: "",
  category: "bulk_invite",
  behavior_mode: "bulk_invite",
  description: "",
  group_link: "",
  group_name: "",
  member_count: 0,
  creator_account_id: 0,
  contact_list: [],
  account_group_id: 0,
  account_ids: [],
  invites_per_account: 5,
  invite_interval_seconds: 180,
  max_concurrent_accounts: 50,
  exclude_in_group: true,
  exclude_privacy_restricted: true,
  require_username: false,
  status: "draft",
};

const CONTACT_LIBRARY_PAGE_SIZE = 30;

function formatDuration(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m`;
  return `${seconds}s`;
}

function normalizeLibraryText(value: unknown): string {
  const text = String(value ?? "").trim();
  return text && text.toLowerCase() !== "none" && text.toLowerCase() !== "null" ? text : "";
}

function normalizeContactIdentity(value: string): string {
  return value.trim().replace(/^@+/, "").toLowerCase();
}

export function BulkInviteTaskDialog({
  open,
  apiBase,
  accounts,
  accountGroups,
  editingTask,
  saving,
  starting,
  onClose,
  onSave,
}: Props) {
  const [activeTab, setActiveTab] = useState<DialogTab>("basic");
  const [draft, setDraft] = useState<BulkInviteTaskPayload>({
    ...DEFAULT_PAYLOAD,
  });
  const [selectedContactIds, setSelectedContactIds] = useState<Set<number>>(new Set());
  const [contactImportOpen, setContactImportOpen] = useState(false);
  const [contactImportText, setContactImportText] = useState("");
  const [contactLibraryOpen, setContactLibraryOpen] = useState(false);
  const [libraryAllContacts, setLibraryAllContacts] = useState<ContactLibraryRow[]>([]);
  const [libraryContacts, setLibraryContacts] = useState<ContactLibraryRow[]>([]);
  const [selectedLibraryKeys, setSelectedLibraryKeys] = useState<Set<string>>(new Set());
  const [selectedLibraryRows, setSelectedLibraryRows] = useState<Record<string, ContactLibraryRow>>({});
  const [libraryLoading, setLibraryLoading] = useState(false);
  const [librarySearch, setLibrarySearch] = useState("");
  const [librarySource, setLibrarySource] = useState<"customers" | "contacts">("contacts");
  const [libraryPage, setLibraryPage] = useState(1);
  const [libraryTotal, setLibraryTotal] = useState(0);

  // 初始化或编辑时加载数据
  useEffect(() => {
    if (open) {
      if (editingTask?.id) {
        setDraft({
          ...DEFAULT_PAYLOAD,
          ...editingTask,
          category: "bulk_invite",
          behavior_mode: "bulk_invite",
          contact_list: editingTask.contact_list || [],
        } as BulkInviteTaskPayload);
        // 初始化联系人行
        const contacts = editingTask.contact_list || [];
        const rows: ContactRow[] = contacts.map((username, index) => ({
          id: Date.now() + index,
          username,
          status: "pending", // 编辑时默认也是待邀请状态
        }));
        setContactRows(rows);
      } else {
        setDraft({ ...DEFAULT_PAYLOAD });
        setContactRows([]);
      }
      setActiveTab("basic");
      setSelectedContactIds(new Set());
      setContactImportText("");
    }
  }, [open, editingTask]);

  // 更新draft
  const updateDraft = (updates: Partial<BulkInviteTaskPayload>) => {
    setDraft((prev) => ({ ...prev, ...updates }));
  };

  // 解析联系人列表
  const parseContactList = (text: string): string[] => {
    return text
      .split(/[\n,，]+/)
      .map((line) => line.trim())
      .filter(Boolean);
  };

  // 联系人行数据
  type ContactRow = {
    id: number;
    username: string;
    status?: string; // pending, success, failed, skipped
    error_message?: string;
    invited_at?: string;
  };

  const [contactRows, setContactRows] = useState<ContactRow[]>([]);

  // 从文本导入联系人
  const importContactsFromText = () => {
    const contacts = parseContactList(contactImportText);
    const newRows: ContactRow[] = contacts.map((username, index) => ({
      id: Date.now() + index,
      username,
      status: "pending", // 默认状态为待邀请
    }));
    setContactRows([...contactRows, ...newRows]);
    updateDraft({ contact_list: [...contactRows, ...newRows].map(r => r.username) });
    setContactImportText("");
    setContactImportOpen(false);
  };

  // 加载联系人库
  const libraryKey = (row: Pick<ContactLibraryRow, "source" | "id">) => `${row.source}:${row.id}`;

  const showLibraryPage = (items: ContactLibraryRow[], page: number) => {
    const totalPages = Math.max(1, Math.ceil(items.length / CONTACT_LIBRARY_PAGE_SIZE));
    const safePage = Math.min(Math.max(1, page), totalPages);
    const start = (safePage - 1) * CONTACT_LIBRARY_PAGE_SIZE;
    setLibraryContacts(items.slice(start, start + CONTACT_LIBRARY_PAGE_SIZE));
    setLibraryPage(safePage);
    setLibraryTotal(items.length);
  };

  const loadContactLibrary = async (search = librarySearch, source = librarySource, page = 1) => {
    setLibraryLoading(true);
    try {
      const existingIdentities = new Set(
        contactRows
          .map((row) => normalizeContactIdentity(row.username))
          .filter(Boolean),
      );
      const backendPageSize = 1000;
      let backendPage = 1;
      let total = 0;
      let totalPages = 1;
      const allContacts: ContactLibraryRow[] = [];

      // Build client-side pages after excluding already-added contacts. This
      // avoids blank UI pages when a server page is fully filtered out.
      while (backendPage <= totalPages) {
        const params = new URLSearchParams({
          page: String(backendPage),
          page_size: String(backendPageSize),
        });
        if (search.trim()) params.set("search", search.trim());
        const res = await fetch(`${apiBase}/api/${source}?${params}`);
        const data = await res.json();
        total = Number(data.total || 0);
        totalPages = Math.max(1, Math.ceil(total / backendPageSize));
        const pageContacts: ContactLibraryRow[] = ((data.items || []) as Array<Record<string, unknown>>).map((item) => ({
          id: Number(item.id || 0),
          source,
          telegram_user_id: normalizeLibraryText(item.telegram_user_id),
          username: normalizeLibraryText(item.username),
          display_name: normalizeLibraryText(item.display_name),
          created_at: normalizeLibraryText(item.created_at),
        })).filter((c) => {
          if (!c.id || (!c.username && !c.telegram_user_id)) return false;
          const usernameKey = normalizeContactIdentity(c.username);
          const userIdKey = normalizeContactIdentity(c.telegram_user_id);
          return !existingIdentities.has(usernameKey) && !existingIdentities.has(userIdKey);
        });
        allContacts.push(...pageContacts);
        backendPage += 1;
      }

      setLibraryAllContacts(allContacts);
      showLibraryPage(allContacts, page);
    } catch (err) {
      console.error("加载联系人库失败:", err);
      setLibraryAllContacts([]);
      setLibraryContacts([]);
      setLibraryTotal(0);
      setLibraryPage(1);
    }
    setLibraryLoading(false);
  };

  // 打开联系人库选择
  const openContactLibrary = () => {
    setContactLibraryOpen(true);
    setSelectedLibraryKeys(new Set());
    setSelectedLibraryRows({});
    setLibrarySearch("");
    setLibrarySource("contacts");
    setLibraryPage(1);
    void loadContactLibrary("", "contacts", 1);
  };

  // 从联系人库导入选中的联系人
  const importFromLibrary = () => {
    const selected = Object.values(selectedLibraryRows);
    const existing = new Set(contactRows.map((row) => row.username));
    const newRows: ContactRow[] = selected.map((contact, index) => ({
      id: Date.now() + index,
      username: contact.username || contact.telegram_user_id,
      status: "pending",
    })).filter((row) => !existing.has(row.username));
    setContactRows([...contactRows, ...newRows]);
    updateDraft({ contact_list: [...contactRows, ...newRows].map(r => r.username) });
    setContactLibraryOpen(false);
    setSelectedLibraryKeys(new Set());
    setSelectedLibraryRows({});
  };

  const allLibraryContactsSelected = libraryContacts.length > 0 && libraryContacts.every((row) => selectedLibraryKeys.has(libraryKey(row)));
  const libraryTotalPages = Math.max(1, Math.ceil(libraryTotal / CONTACT_LIBRARY_PAGE_SIZE));

  // 切换联系人库选择
  const toggleLibrarySelection = (row: ContactLibraryRow, checked: boolean) => {
    const key = libraryKey(row);
    const newSet = new Set(selectedLibraryKeys);
    const newRows = { ...selectedLibraryRows };
    if (checked) {
      newSet.add(key);
      newRows[key] = row;
    } else {
      newSet.delete(key);
      delete newRows[key];
    }
    setSelectedLibraryKeys(newSet);
    setSelectedLibraryRows(newRows);
  };

  // 全选/取消全选联系人库
  const toggleAllLibraryContacts = (checked: boolean) => {
    const newSet = new Set(selectedLibraryKeys);
    const newRows = { ...selectedLibraryRows };
    if (checked) {
      for (const row of libraryContacts) {
        const key = libraryKey(row);
        newSet.add(key);
        newRows[key] = row;
      }
    } else {
      for (const row of libraryContacts) {
        const key = libraryKey(row);
        newSet.delete(key);
        delete newRows[key];
      }
    }
    setSelectedLibraryKeys(newSet);
    setSelectedLibraryRows(newRows);
  };

  // 删除联系人
  const removeContactRow = (id: number) => {
    const newRows = contactRows.filter(r => r.id !== id);
    setContactRows(newRows);
    updateDraft({ contact_list: newRows.map(r => r.username) });
  };

  // 批量删除联系人
  const removeSelectedContacts = () => {
    const newRows = contactRows.filter(r => !selectedContactIds.has(r.id));
    setContactRows(newRows);
    updateDraft({ contact_list: newRows.map(r => r.username) });
    setSelectedContactIds(new Set());
  };

  // 切换联系人选择
  const toggleContactSelection = (id: number, checked: boolean) => {
    const newSet = new Set(selectedContactIds);
    if (checked) {
      newSet.add(id);
    } else {
      newSet.delete(id);
    }
    setSelectedContactIds(newSet);
  };

  // 全选/取消全选
  const toggleAllContacts = (checked: boolean) => {
    if (checked) {
      setSelectedContactIds(new Set(contactRows.map(r => r.id)));
    } else {
      setSelectedContactIds(new Set());
    }
  };

  // 计算统计信息
  const contactCount = contactRows.length;
  const uniqueContacts = Array.from(new Set(contactRows.map(r => r.username)));
  const uniqueCount = uniqueContacts.length;
  const duplicateCount = contactCount - uniqueCount;
  const selectedContactCount = selectedContactIds.size;
  const allContactsSelected = contactRows.length > 0 && selectedContactIds.size === contactRows.length;

  // 计算需要的账号数
  const neededAccounts = Math.ceil(
    uniqueCount / (draft.invites_per_account || 1),
  );

  // 计算预估时间
  const estimatedMinutes = Math.ceil(
    (uniqueCount * draft.invite_interval_seconds) /
      (draft.max_concurrent_accounts * 60),
  );
  const estimatedHours = (estimatedMinutes / 60).toFixed(1);

  // 获取可用账号数
  const availableAccounts = useMemo(() => {
    if (!draft.account_group_id) return accounts;
    return accounts.filter(
      (acc) =>
        acc.group_id === draft.account_group_id && acc.status === "online",
    );
  }, [accounts, draft.account_group_id]);

  const availableAccountCount = availableAccounts.length;

  // 保存处理
  const handleSave = async (nextStatus: "draft" | "running") => {
    // 基本验证
    if (!draft.name.trim()) {
      alert("请输入任务名称");
      return;
    }
    if (!draft.group_link.trim()) {
      alert("请输入目标群链接");
      return;
    }
    if (!draft.creator_account_id) {
      alert("请选择群主账号");
      return;
    }
    if (uniqueCount === 0) {
      alert("请添加至少1个联系人");
      return;
    }
    if (!draft.account_group_id) {
      alert("请选择账号组");
      return;
    }
    if (neededAccounts > availableAccountCount) {
      alert(
        `可用账号不足！需要${neededAccounts}个账号，但只有${availableAccountCount}个可用账号`,
      );
      return;
    }

    // 使用去重后的联系人列表
    const payload: BulkInviteTaskPayload = {
      ...draft,
      contact_list: uniqueContacts,
      account_ids: availableAccounts.slice(0, neededAccounts).map((a) => a.id),
    };

    await onSave(payload, nextStatus);
  };

  const busy = saving || starting;
  const showAccountsTab = Boolean(editingTask?.id);

  return (
    <>
      <Dialog open={open}>
        <DialogSurface className="group-message-dialog-surface">
          <DialogBody className="group-message-dialog-body">
            <DialogTitle>
              {editingTask?.id ? "编辑批量邀请建群任务" : "批量邀请建群任务"}
            </DialogTitle>

          <DialogContent className="group-message-dialog-content gmt-dialog-content-fixed">
            <TabList
              className="group-message-tab-list"
              selectedValue={activeTab}
              onTabSelect={(_, data) => setActiveTab(data.value as DialogTab)}
            >
              <Tab value="basic">任务配置</Tab>
              <Tab value="contacts">联系人列表（{uniqueCount}）</Tab>
              {showAccountsTab && <Tab value="accounts">执行账号（{neededAccounts}）</Tab>}
            </TabList>

            <div className="gmt-scroll-body">
              {/* Tab 1: 任务配置 */}
              {activeTab === "basic" && (
                <section className="gmt-basic-flat">
                  <div className="gmt-block">
                    <div className="gmt-row gmt-row-3col">
                      <label className="gmt-field">
                        <span className="task-field-label">
                          任务名称 <span className="required-mark">*</span>
                        </span>
                        <Input
                          className="task-field-input"
                          value={draft.name}
                          onChange={(_, data) => updateDraft({ name: data.value })}
                          placeholder="例如：拉10000人进XX群"
                        />
                      </label>

                      <label className="gmt-field">
                        <span className="task-field-label">
                          目标群链接 <span className="required-mark">*</span>
                        </span>
                        <Input
                          className="task-field-input"
                          value={draft.group_link}
                          onChange={(_, data) =>
                            updateDraft({ group_link: data.value })
                          }
                          placeholder="https://t.me/your_group"
                        />
                      </label>

                      <label className="gmt-field">
                        <span className="task-field-label">
                          群主账号 <span className="required-mark">*</span>
                        </span>
                        <select
                          className="task-field-select"
                          value={draft.creator_account_id}
                          onChange={(e) =>
                            updateDraft({
                              creator_account_id: Number(e.target.value),
                            })
                          }
                        >
                          <option value={0}>选择账号</option>
                          {accounts.map((acc) => (
                            <option key={acc.id} value={acc.id}>
                              {acc.display_name} ({acc.phone})
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                  </div>

                  <div className="gmt-block">
                    <div className="gmt-block-head">
                      <h3 className="gmt-block-title">⚙️ 风控策略</h3>
                    </div>
                    <div className="gmt-row gmt-row-3col">
                      <label className="gmt-field">
                        <span className="task-field-label">每个账号邀请人数</span>
                        <Input
                          className="task-field-input"
                          type="number"
                          value={String(draft.invites_per_account)}
                          onChange={(_, data) =>
                            updateDraft({
                              invites_per_account: Number(data.value),
                            })
                          }
                          contentAfter={<span>人</span>}
                        />
                      </label>

                      <label className="gmt-field">
                        <span className="task-field-label">邀请间隔时间</span>
                        <Input
                          className="task-field-input"
                          type="number"
                          value={String(draft.invite_interval_seconds)}
                          onChange={(_, data) =>
                            updateDraft({
                              invite_interval_seconds: Number(data.value),
                            })
                          }
                          contentAfter={<span>秒</span>}
                        />
                      </label>

                      <label className="gmt-field">
                        <span className="task-field-label">最大并发账号数</span>
                        <Input
                          className="task-field-input"
                          type="number"
                          value={String(draft.max_concurrent_accounts)}
                          onChange={(_, data) =>
                            updateDraft({
                              max_concurrent_accounts: Number(data.value),
                            })
                          }
                          contentAfter={<span>个</span>}
                        />
                      </label>
                    </div>

                    <div className="estimate-banner">
                      💡 预估：需要{neededAccounts}个账号，并发
                      {draft.max_concurrent_accounts}个时约{estimatedHours}
                      小时完成
                    </div>
                  </div>

                  <div className="gmt-block">
                    <div className="gmt-block-head">
                      <h3 className="gmt-block-title">🤖 执行账号配置</h3>
                    </div>
                    <div className="gmt-row">
                      <label className="gmt-field">
                        <span className="task-field-label">
                          选择账号组 <span className="required-mark">*</span>
                        </span>
                        <select
                          className="task-field-select"
                          value={draft.account_group_id}
                          onChange={(e) =>
                            updateDraft({ account_group_id: Number(e.target.value) })
                          }
                        >
                          <option value={0}>选择账号组</option>
                          {accountGroups.map((group) => (
                            <option key={group.id} value={group.id}>
                              {group.name}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>

                    <div className="assignment-preview" style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <span>自动分配：每个账号邀请 {draft.invites_per_account} 人</span>
                      <span>需要账号数：<strong>{neededAccounts} 个</strong></span>
                      <span>可用账号数：<strong
                        style={{
                          color:
                            availableAccountCount >= neededAccounts
                              ? "#107c10"
                              : "#d13438",
                        }}
                      >
                        {availableAccountCount} 个{" "}
                        {availableAccountCount >= neededAccounts ? "✅" : "❌"}
                      </strong></span>
                    </div>
                  </div>
                </section>
              )}

              {/* Tab 2: 联系人列表 */}
              {activeTab === "contacts" && (
                <section className="group-message-section group-message-tab-panel group-message-list-panel">
                  <div className="monitor-task-group-toolbar">
                    <Button onClick={() => setContactImportOpen(true)}>
                      外部导入
                    </Button>
                    <Button appearance="secondary" onClick={openContactLibrary}>
                      从联系人库选择
                    </Button>
                    <Button
                      appearance="secondary"
                      disabled={selectedContactCount === 0}
                      onClick={removeSelectedContacts}
                    >
                      批量删除{selectedContactCount ? `（${selectedContactCount}）` : ""}
                    </Button>
                  </div>

                  <div className="customers-table">
                    <div className="customers-table-header gmt-contact-table-header">
                      <span className="customers-cell-check">
                        <input
                          aria-label="全选联系人"
                          checked={allContactsSelected}
                          disabled={contactRows.length === 0}
                          onChange={(e) => toggleAllContacts(e.target.checked)}
                          type="checkbox"
                        />
                      </span>
                      <span>联系人</span>
                      <span>状态</span>
                      <span>操作</span>
                    </div>
                    <div className="customers-table-body">
                      {contactRows.length === 0 ? (
                        <div className="customers-table-empty">
                          暂无联系人，点击"外部导入"或"从联系人库选择"添加。
                        </div>
                      ) : (
                        contactRows.map((item) => (
                          <div
                            className="customers-table-row gmt-contact-table-header"
                            key={item.id}
                          >
                            <span className="customers-cell-check">
                              <input
                                aria-label={`选择联系人 ${item.username}`}
                                checked={selectedContactIds.has(item.id)}
                                onChange={(e) =>
                                  toggleContactSelection(item.id, e.target.checked)
                                }
                                type="checkbox"
                              />
                            </span>
                            <span
                              className="customers-cell-ellipsis"
                              title={item.username}
                            >
                              {item.username}
                            </span>
                            <span>
                              {item.status === "success" && (
                                <span className="status-chip account-status-online">
                                  已邀请
                                </span>
                              )}
                              {item.status === "failed" && (
                                <span className="status-chip account-status-frozen" title={item.error_message}>
                                  失败
                                </span>
                              )}
                              {item.status === "skipped" && (
                                <span className="status-chip account-status-offline">
                                  已跳过
                                </span>
                              )}
                              {item.status === "pending" && (
                                <span className="status-chip account-status-connecting">
                                  待邀请
                                </span>
                              )}
                            </span>
                            <div className="customers-cell-actions">
                              <button
                                className="customers-action-btn delete"
                                onClick={() => removeContactRow(item.id)}
                                title="删除"
                                type="button"
                              >
                                删除
                              </button>
                            </div>
                          </div>
                        ))
                      )}
                    </div>
                  </div>

                  <div className="contact-stats" style={{ marginTop: "12px" }}>
                    <span>
                      总计：<strong>{contactCount}</strong>
                    </span>
                    <span>
                      有效：<strong>{uniqueCount}</strong>
                    </span>
                    <span>
                      重复：<strong>{duplicateCount}</strong>
                    </span>
                  </div>

                  <div className="gmt-block" style={{ marginTop: "16px" }}>
                    <div className="gmt-block-head">
                      <h3 className="gmt-block-title">过滤选项</h3>
                    </div>
                    <div style={{ display: "flex", gap: "20px", flexWrap: "wrap" }}>
                      <Checkbox
                        checked={draft.exclude_in_group}
                        onChange={(_, data) =>
                          updateDraft({ exclude_in_group: data.checked as boolean })
                        }
                        label="排除已在群内的用户"
                      />
                      <Checkbox
                        checked={draft.exclude_privacy_restricted}
                        onChange={(_, data) =>
                          updateDraft({
                            exclude_privacy_restricted: data.checked as boolean,
                          })
                        }
                        label="排除隐私受限的用户"
                      />
                      <Checkbox
                        checked={draft.require_username}
                        onChange={(_, data) =>
                          updateDraft({
                            require_username: data.checked as boolean,
                          })
                        }
                        label="仅邀请有username的用户"
                      />
                    </div>
                  </div>
                </section>
              )}

              {/* Tab 3: 执行账号（仅编辑时显示） */}
              {activeTab === "accounts" && editingTask?.id && (
                <section className="gmt-basic-flat">
                  <div className="gmt-block">
                    <div className="gmt-block-head">
                      <h3 className="gmt-block-title">🤖 执行账号配置</h3>
                    </div>

                    <div className="assignment-preview">
                      <div className="assignment-preview-item">
                        <span>账号组：</span>
                        <strong>
                          {accountGroups.find((g) => g.id === draft.account_group_id)
                            ?.name || "未选择"}
                        </strong>
                      </div>
                      <div className="assignment-preview-item">
                        <span>已分配账号：</span>
                        <strong>{draft.account_ids?.length || 0} 个</strong>
                      </div>
                      <div className="assignment-preview-item">
                        <span>每账号邀请：</span>
                        <strong>{draft.invites_per_account} 人</strong>
                      </div>
                    </div>

                    <div style={{ marginTop: "16px", fontSize: "14px", color: "#605e5c" }}>
                      执行账号详情功能待后端实现后显示
                    </div>
                  </div>
                </section>
              )}
            </div>
          </DialogContent>

          <DialogActions>
            <Button onClick={onClose} disabled={busy}>
              取消
            </Button>
            <Button
              appearance="secondary"
              onClick={() => handleSave("draft")}
              disabled={busy}
            >
              {saving && !starting ? "保存中..." : "保存草稿"}
            </Button>
            <Button
              appearance="primary"
              onClick={() => handleSave("running")}
              disabled={busy}
            >
              {starting ? "启动中..." : "保存并启动"}
            </Button>
          </DialogActions>
          </DialogBody>

          {contactImportOpen && (
            <div className="task-inline-layer" role="presentation">
              <div
                className="task-inline-backdrop"
                onClick={() => setContactImportOpen(false)}
              />
              <section
                aria-label="外部导入联系人"
                className="task-inline-panel task-inline-panel-wide bulk-contact-library-panel"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>外部导入联系人</h3>
                </div>
                <div className="task-inline-panel-body">
                  <textarea
                    className="group-message-textarea group-message-import-textarea"
                    value={contactImportText}
                    onChange={(e) => setContactImportText(e.target.value)}
                    placeholder="每行一个 username 或 user_id"
                  />
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setContactImportOpen(false)}>取消</Button>
                  <Button appearance="secondary" onClick={() => setContactImportText("")}>
                    清空
                  </Button>
                  <Button
                    appearance="primary"
                    onClick={importContactsFromText}
                    disabled={!contactImportText.trim()}
                  >
                    导入
                  </Button>
                </div>
              </section>
            </div>
          )}

          {contactLibraryOpen && (
            <div className="task-inline-layer" role="presentation">
              <div
                className="task-inline-backdrop"
                onClick={() => setContactLibraryOpen(false)}
              />
              <section
                aria-label="从联系人库选择"
                className="task-inline-panel task-inline-panel-wide"
                role="dialog"
              >
                <div className="task-inline-panel-head">
                  <h3>从联系人库选择</h3>
                  <select
                    className="task-field-select task-resource-picker-filter"
                    value={librarySource}
                    onChange={(event) => {
                      const nextSource = event.target.value as "customers" | "contacts";
                      setLibrarySource(nextSource);
                      setLibraryPage(1);
                      void loadContactLibrary(librarySearch, nextSource, 1);
                    }}
                  >
                    <option value="customers">客户</option>
                    <option value="contacts">普通联系人</option>
                  </select>
                  <Input
                    className="task-resource-picker-search"
                    placeholder="搜索用户名、昵称或ID"
                    value={librarySearch}
                    onChange={(_, data) => setLibrarySearch(data.value)}
                  />
                  <Button size="small" onClick={() => { setLibraryPage(1); void loadContactLibrary(librarySearch, librarySource, 1); }}>
                    搜索
                  </Button>
                  <Button size="small" appearance="secondary" onClick={() => { setLibrarySearch(""); setLibraryPage(1); void loadContactLibrary("", librarySource, 1); }}>
                    重置
                  </Button>
                </div>

                <div className="task-inline-panel-body">
                  <div className="task-resource-picker-table bulk-contact-library-picker">
                    <div className="task-resource-picker-header">
                      <span>
                        <input
                          aria-label="全选联系人库"
                          checked={allLibraryContactsSelected}
                          disabled={libraryContacts.length === 0}
                          onChange={(event) => toggleAllLibraryContacts(event.target.checked)}
                          type="checkbox"
                        />
                      </span>
                      <span>用户名 / ID</span>
                      <span>昵称</span>
                      <span>入库时间</span>
                    </div>
                    <div className="task-resource-picker-body bulk-contact-library-body">
                      {libraryLoading ? (
                        <div className="group-message-data-table-empty">正在加载联系人库...</div>
                      ) : libraryContacts.length === 0 ? (
                        <div className="group-message-data-table-empty">联系人库暂无可选联系人。</div>
                      ) : (
                        libraryContacts.map((item) => {
                          const identity = item.username || item.telegram_user_id;
                          return (
                            <label className="task-resource-picker-row" key={item.id}>
                              <span>
                                <input
                                  aria-label={`选择联系人 ${identity}`}
                                  checked={selectedLibraryKeys.has(libraryKey(item))}
                                  onChange={(event) => toggleLibrarySelection(item, event.target.checked)}
                                  type="checkbox"
                                />
                              </span>
                              <span className="group-message-table-cell-ellipsis" title={identity}>{identity}</span>
                              <span className="group-message-table-cell-ellipsis" title={item.display_name}>{item.display_name || "-"}</span>
                              <span className="group-message-table-cell-ellipsis" title={item.created_at}>{item.created_at || "-"}</span>
                            </label>
                          );
                        })
                      )}
                    </div>
                  </div>
                  {libraryTotal > CONTACT_LIBRARY_PAGE_SIZE && (
                    <div className="task-picker-pagination">
                      <span>
                        {libraryTotal} 条 · 第 {libraryPage}/{libraryTotalPages} 页
                      </span>
                      <div className="task-picker-pagination-actions">
                        <button
                          disabled={libraryPage <= 1 || libraryLoading}
                          onClick={() => {
                            const nextPage = Math.max(1, libraryPage - 1);
                            showLibraryPage(libraryAllContacts, nextPage);
                          }}
                          type="button"
                        >
                          上一页
                        </button>
                        <button
                          disabled={libraryPage >= libraryTotalPages || libraryLoading}
                          onClick={() => {
                            const nextPage = Math.min(libraryTotalPages, libraryPage + 1);
                            showLibraryPage(libraryAllContacts, nextPage);
                          }}
                          type="button"
                        >
                          下一页
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="task-inline-panel-actions">
                  <span className="task-inline-panel-note">
                    已选 {selectedLibraryKeys.size} 项
                  </span>
                  <Button onClick={() => setContactLibraryOpen(false)}>取消</Button>
                  <Button
                    appearance="primary"
                    disabled={selectedLibraryKeys.size === 0}
                    onClick={importFromLibrary}
                  >
                    导入选中联系人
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
