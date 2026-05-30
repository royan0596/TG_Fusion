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
  Radio,
  RadioGroup,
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

function formatDuration(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m`;
  return `${seconds}s`;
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
  const [contactInput, setContactInput] = useState("");
  const [importMode, setImportMode] = useState<"manual" | "file" | "library">(
    "manual",
  );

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
        setContactInput((editingTask.contact_list || []).join("\n"));
      } else {
        setDraft({ ...DEFAULT_PAYLOAD });
        setContactInput("");
      }
      setActiveTab("basic");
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

  // 更新联系人列表
  const updateContactList = (text: string) => {
    setContactInput(text);
    const contacts = parseContactList(text);
    updateDraft({ contact_list: contacts });
  };

  // 计算统计信息
  const contactCount = draft.contact_list.length;
  const uniqueContacts = Array.from(new Set(draft.contact_list));
  const uniqueCount = uniqueContacts.length;
  const duplicateCount = contactCount - uniqueCount;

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

                    <div className="assignment-preview">
                      <div className="assignment-preview-item">
                        <span>自动分配：</span>
                        <span>每个账号邀请 {draft.invites_per_account} 人</span>
                      </div>
                      <div className="assignment-preview-item">
                        <span>需要账号数：</span>
                        <strong>{neededAccounts} 个</strong>
                      </div>
                      <div className="assignment-preview-item">
                        <span>可用账号数：</span>
                        <strong
                          style={{
                            color:
                              availableAccountCount >= neededAccounts
                                ? "#107c10"
                                : "#d13438",
                          }}
                        >
                          {availableAccountCount} 个{" "}
                          {availableAccountCount >= neededAccounts ? "✅" : "❌"}
                        </strong>
                      </div>
                    </div>

                    <div className="gmt-block-head">
                      <h3 className="gmt-block-title">⚙️ 高级设置</h3>
                    </div>
                    <div style={{ fontSize: "14px", color: "#605e5c", lineHeight: "1.8" }}>
                      <div>✅ 自动设置账号为群管理员（授予邀请权限）</div>
                      <div>✅ 遇到FloodWait自动切换下一个账号</div>
                      <div>✅ 失败的邀请自动分配给备用账号</div>
                    </div>
                  </div>
                </section>
              )}

              {/* Tab 2: 联系人列表 */}
              {activeTab === "contacts" && (
                <section className="gmt-basic-flat">
                  <div className="gmt-block">
                    <div className="gmt-block-head">
                      <h3 className="gmt-block-title">👥 待邀请联系人列表</h3>
                    </div>

                    <div className="gmt-row">
                      <label className="gmt-field">
                        <span className="task-field-label">导入方式</span>
                        <RadioGroup
                          layout="horizontal"
                          value={importMode}
                          onChange={(_, data) =>
                            setImportMode(data.value as typeof importMode)
                          }
                        >
                          <Radio value="manual" label="手动输入列表" />
                          <Radio value="file" label="从文件导入 (.txt, .csv)" />
                          <Radio value="library" label="从联系人库选择" />
                        </RadioGroup>
                      </label>
                    </div>

                    <div className="gmt-row">
                      <label className="gmt-field-full">
                        <span className="task-field-label">
                          联系人列表（每行一个username或user_id）
                        </span>
                        <textarea
                          className="contact-list-textarea"
                          value={contactInput}
                          onChange={(e) => updateContactList(e.target.value)}
                          placeholder="@user1&#10;@user2&#10;123456789&#10;@user3"
                          disabled={importMode !== "manual"}
                        />
                      </label>
                    </div>

                    <div style={{ display: "flex", gap: "8px", marginTop: "8px" }}>
                      <Button appearance="secondary" disabled>
                        从联系人库导入
                      </Button>
                      <Button appearance="secondary" disabled>
                        从文件导入
                      </Button>
                      <Button
                        appearance="secondary"
                        onClick={() => updateContactList("")}
                      >
                        清空
                      </Button>
                    </div>

                    <div className="contact-stats">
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

                    <div className="gmt-block-head">
                      <h3 className="gmt-block-title">过滤选项</h3>
                    </div>
                    <div className="filter-options">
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
      </DialogSurface>
    </Dialog>
  );
}
