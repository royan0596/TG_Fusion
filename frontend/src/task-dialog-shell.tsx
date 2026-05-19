import { useMemo, useState } from "react";
import { Button, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface, DialogTitle, Input } from "@fluentui/react-components";

type Account = { id: number; group_id: number | null; phone: string; display_name: string; group_name: string; status?: string };
type AccountGroup = { id: number; name: string };
type TaskGroupDraft = { group_link: string; group_name: string; member_count: number; account_ids: number[] };
type TaskDraft = {
  name: string;
  category: string;
  behavior_mode: string;
  keywords: string;
  first_reply_templates: string;
  ai_prompt_enabled: boolean;
  ai_followup_enabled: boolean;
  ai_intent_enabled: boolean;
  ai_intent_prompt: string;
  forward_append_context: boolean;
  task_groups: TaskGroupDraft[];
  group_links: string[];
  account_ids: number[];
  status: string;
};

type Props = {
  accounts: Account[];
  accountGroups: AccountGroup[];
  draft: TaskDraft;
  editing: boolean;
  onChange: (draft: TaskDraft) => void;
  onClose: () => void;
  onPreviewFirstReplies: () => void;
  refreshingGroupIndex: number | null;
  onRefreshTaskGroupSnapshot: (index: number, groupLink: string, accountIds: number[]) => Promise<void>;
  onSave: (nextStatus?: TaskDraft["status"]) => void;
  open: boolean;
};

function countCommaLines(value: string) {
  return value.split(/[,，\n]+/).map((item) => item.trim()).filter(Boolean).length;
}

function countLines(value: string) {
  return value.split(/\n+/).map((item) => item.trim()).filter(Boolean).length;
}

function inferGroupName(groupLink: string) {
  const cleaned = groupLink.trim().replace(/^https?:\/\/t\.me\//i, "").replace(/^@/, "").replace(/\/$/, "");
  return cleaned || "未命名群";
}

function AccountPickerIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="18" viewBox="0 0 24 24" width="18">
      <path d="M15.5 15.5L21 21" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" />
      <circle cx="10" cy="10" r="5.5" stroke="currentColor" strokeWidth="1.8" />
      <path d="M4.5 21C5.6 18.9 7.6 17.8 10 17.8" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" />
    </svg>
  );
}

function RefreshTaskIcon() {
  return <svg aria-hidden="true" fill="none" height="16" viewBox="0 0 24 24" width="16"><path d="M20 6v5h-5" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" /><path d="M4 18a8 8 0 0 0 13.7-5.7" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /><path d="M4 6v5h5" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" /><path d="M20 18a8 8 0 0 0-13.7-5.7" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /></svg>;
}

function TrashTaskIcon() {
  return <svg aria-hidden="true" fill="none" height="16" viewBox="0 0 24 24" width="16"><path d="M8 7h8" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /><path d="M10 7V5.8h4V7" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /><path d="M6.8 7.4h10.4l-.9 10.1a1 1 0 0 1-1 .9H8.7a1 1 0 0 1-1-.9L6.8 7.4Z" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.8" /></svg>;
}

function EditTaskIcon() {
  return <svg aria-hidden="true" fill="none" height="16" viewBox="0 0 24 24" width="16"><path d="M4 16.5V20h3.5L18.6 8.9l-3.5-3.5L4 16.5Z" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.8" /><path d="M13.2 5.4l3.4 3.4" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" /></svg>;
}

export function TaskDialogShell({ accounts, accountGroups, draft, editing, onChange, onClose, onPreviewFirstReplies, refreshingGroupIndex, onRefreshTaskGroupSnapshot, onSave, open }: Props) {
  const isNurture = draft.category === "nurture";
  const isForward = !isNurture && draft.behavior_mode === "forward";
  const [pendingGroupLink, setPendingGroupLink] = useState("");
  const [pendingAccountIds, setPendingAccountIds] = useState<number[]>([]);
  const [accountPickerOpen, setAccountPickerOpen] = useState(false);
  const [accountFilter, setAccountFilter] = useState("all");
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false);
  const [deleteGroupIndex, setDeleteGroupIndex] = useState<number | null>(null);

  const groupedAccounts = useMemo(
    () => accountGroups.map((group) => ({ group, items: accounts.filter((account) => account.group_id === group.id) })),
    [accountGroups, accounts],
  );

  const filteredAccounts = accounts.filter((account) => {
    if (accountFilter === "all") return true;
    if (accountFilter === "none") return account.group_id == null;
    return String(account.group_id ?? "") === accountFilter;
  });

  function update(patch: Partial<TaskDraft>) {
    onChange({ ...draft, ...patch });
  }

  function toggleAccount(accountId: number, checked: boolean) {
    const next = checked ? Array.from(new Set([...pendingAccountIds, accountId])) : pendingAccountIds.filter((id) => id !== accountId);
    setPendingAccountIds(next);
  }

  function addTaskGroup() {
    const groupLink = pendingGroupLink.trim();
    if (!groupLink) return;
    const nextGroups = [
      ...draft.task_groups,
      { group_link: groupLink, group_name: inferGroupName(groupLink), member_count: 0, account_ids: pendingAccountIds },
    ];
    update({
      task_groups: nextGroups,
      group_links: nextGroups.map((item) => item.group_link),
      account_ids: Array.from(new Set(nextGroups.flatMap((item) => item.account_ids))),
    });
    void onRefreshTaskGroupSnapshot(nextGroups.length - 1, groupLink, pendingAccountIds);
    setPendingGroupLink("");
    setPendingAccountIds([]);
  }

  function removeTaskGroup(index: number) {
    setDeleteGroupIndex(index);
    setDeleteConfirmOpen(true);
  }

  function confirmRemoveTaskGroup() {
    if (deleteGroupIndex == null) return;
    const nextGroups = draft.task_groups.filter((_, itemIndex) => itemIndex !== deleteGroupIndex);
    update({
      task_groups: nextGroups,
      group_links: nextGroups.map((item) => item.group_link),
      account_ids: Array.from(new Set(nextGroups.flatMap((item) => item.account_ids))),
    });
    setDeleteConfirmOpen(false);
    setDeleteGroupIndex(null);
  }

  function formatAccountStatus(status?: string) {
    const value = (status || "offline").trim();
    const labels: Record<string, string> = {
      online: "在线",
      offline: "离线",
      validating: "验证中",
      connecting: "连接中",
      disconnecting: "断开中",
      imported: "已导入",
      valid: "可用",
      session_ok: "正常",
      session_limited: "已登录受限",
      invalid: "不可用",
      authorized: "已授权",
      unauthorized: "未授权",
      session_unauthorized: "未授权",
      exception: "异常",
      frozen: "冻结",
      missing_api_config: "缺API配置",
      missing_api: "缺API",
      missing_session: "缺Session",
      session_not_found: "Session不存在",
      invalid_session: "Session错误",
      ready_for_login: "待登录",
      login_check_failed: "验证失败",
      connect_failed: "连接失败",
      quarantined: "已隔离",
      missing_account: "账号不存在",
    };
    return labels[value] || value || "未知";
  }

  return (
    <>
      <Dialog open={open}>
        <DialogSurface className="task-dialog-surface">
          <DialogBody>
            <DialogTitle>{editing ? "编辑任务" : "新建任务"}</DialogTitle>
            <DialogContent className="task-dialog-content">
              <div className="task-dialog-layout">
                <section className="task-form-card">
                  <div className="task-form-section">
                    <div><h3>任务配置</h3></div>
                    <div className="task-form-grid top">
                      <label><span className="task-field-label">任务分类</span><select className="task-field-select" value={draft.category} onChange={(event) => update({ category: event.target.value, behavior_mode: event.target.value === "nurture" ? "dm" : draft.behavior_mode })}><option value="monitor">监控任务</option><option value="nurture">养号任务</option></select></label>
                      <label><span className="task-field-label">行为模式</span><select className="task-field-select" disabled={isNurture} value={draft.behavior_mode} onChange={(event) => update({ behavior_mode: event.target.value })}><option value="dm">私聊</option><option value="forward">转发</option></select></label>
                      <label><span className="task-field-label">任务名称 <span className="required-mark">*</span></span><Input className="task-field-input" placeholder="任务名称" value={draft.name} onChange={(_, data) => update({ name: data.value })} /></label>
                      <label className="span-2"><span className="task-field-label">关键词</span><Input className="task-field-input" disabled={isNurture} placeholder="多个关键词用换行分隔" value={draft.keywords} onChange={(_, data) => update({ keywords: data.value })} /></label>
                    </div>
                  </div>

                  <div className="task-form-section">
                    <div className="task-section-head inline">
                      <div><h3>{isForward ? <>转发目标 <span className="required-mark">*</span></> : <>首句模板 / AI 提示词 <span className="required-mark">*</span></>}</h3></div>
                      {!isNurture && (
                        <div className="task-toggle-row">
                          {isForward ? <label className="check-row"><input checked={draft.forward_append_context} onChange={(event) => update({ forward_append_context: event.target.checked })} type="checkbox" /> <span>附加群链接、发信用户和关键词</span></label> : <label className="check-row"><input checked={draft.ai_followup_enabled} onChange={(event) => update({ ai_followup_enabled: event.target.checked })} type="checkbox" /> <span>AI续聊</span></label>}
                          <label className="check-row"><input checked={draft.ai_intent_enabled} onChange={(event) => update({ ai_intent_enabled: event.target.checked })} type="checkbox" /> <span>AI意向判断</span></label>
                          {!isForward && <label className="check-row"><input checked={draft.ai_prompt_enabled} onChange={(event) => update({ ai_prompt_enabled: event.target.checked })} type="checkbox" /> <span>AI首句生成</span></label>}
                          {!isForward && draft.ai_prompt_enabled && <Button appearance="secondary" className="task-preview-button" onClick={onPreviewFirstReplies}>预测生成效果</Button>}
                        </div>
                      )}
                    </div>
                    <label><textarea className={draft.ai_intent_enabled ? "task-first-reply-textarea task-first-reply-textarea-compact" : "task-first-reply-textarea"} placeholder={isForward ? "每行一个目标" : "每行一条；可以是固定话术，也可以写成 AI 生成提示词。"} rows={draft.ai_intent_enabled ? 4 : 6} value={draft.first_reply_templates} onChange={(event) => update({ first_reply_templates: event.target.value })} /></label>
                    {draft.ai_intent_enabled && <label><span className="task-field-label">AI意向判断提示词</span><textarea className="task-ai-intent-textarea" placeholder="例如：判断这条群消息是否有明确咨询/购买/合作意向；只输出 yes 或 no。" rows={4} value={draft.ai_intent_prompt} onChange={(event) => update({ ai_intent_prompt: event.target.value })} /></label>}
                  </div>

                  <div className="task-form-section">
                    <div className="task-section-head"><div><h3>监控群与账号</h3></div></div>
                    <div className="task-group-input-row">
                      <Input placeholder="群链接" value={pendingGroupLink} onChange={(_, data) => setPendingGroupLink(data.value)} />
                      <Input className="task-account-input" placeholder="监控账号" value={pendingAccountIds.map((accountId) => accounts.find((account) => account.id === accountId)?.phone || accountId).join("，")} readOnly />
                      <div className="task-account-picker-icon" role="button" tabIndex={0} title="选择账号" onClick={() => setAccountPickerOpen(true)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") setAccountPickerOpen(true); }}>
                        <AccountPickerIcon />
                      </div>
                      <Button appearance="secondary" onClick={addTaskGroup}>确认添加</Button>
                    </div>
                    <div className="task-group-table">
                      <div className="task-group-table-header"><span>群链接</span><span>群名称</span><span>群人数</span><span>已分配监控账号</span><span>操作</span></div>
                      {draft.task_groups.length === 0 ? <div className="task-group-table-empty">暂无监控群，点击“确认添加”添加第一条。</div> : draft.task_groups.map((item, index) => <div className="task-group-table-row" key={`${item.group_link}-${index}`}><span title={item.group_link}>{item.group_link}</span><strong>{item.group_name || inferGroupName(item.group_link)}</strong><span>{item.member_count || 0}</span><span>{item.account_ids.map((accountId) => accounts.find((account) => account.id === accountId)?.phone || accountId).join("，") || "未分配"}</span><div className="row-actions"><button className="task-table-icon refresh" disabled={refreshingGroupIndex === index} onClick={() => void onRefreshTaskGroupSnapshot(index, item.group_link, item.account_ids)} title="刷新群信息" type="button">{refreshingGroupIndex === index ? "..." : <RefreshTaskIcon />}</button><button className="task-table-icon delete" onClick={() => removeTaskGroup(index)} title="删除" type="button"><TrashTaskIcon /></button></div></div>)}
                    </div>
                  </div>
                </section>
              </div>
            </DialogContent>
            <DialogActions>
              <Button onClick={onClose}>取消</Button>
              {editing ? (
                <>
                  <Button appearance="secondary" onClick={() => onSave()}>保存</Button>
                  <Button appearance="primary" onClick={() => onSave("running")}>启动</Button>
                </>
              ) : (
                <>
                  <Button appearance="secondary" onClick={() => onSave("draft")}>保存草稿</Button>
                  <Button appearance="primary" onClick={() => onSave("running")}>保存并启动</Button>
                </>
              )}
            </DialogActions>
          </DialogBody>
          {accountPickerOpen ? (
            <div className="task-inline-layer" role="presentation">
              <div className="task-inline-backdrop" onClick={() => setAccountPickerOpen(false)} />
              <section aria-label="选择监控账号" className="task-inline-panel task-inline-panel-wide" role="dialog">
                <div className="task-inline-panel-head">
                  <h3>选择监控账号</h3>
                </div>
                <div className="task-inline-panel-body">
                  <div className="task-account-picker-body">
                    <div className="task-account-filter-row">
                      <select value={accountFilter} onChange={(event) => setAccountFilter(event.target.value)}>
                        <option value="all">全部目录</option>
                        <option value="none">未分组</option>
                        {accountGroups.map((group) => <option key={group.id} value={String(group.id)}>{group.name}</option>)}
                      </select>
                    </div>
                    <div className="task-account-table">
                      <div className="task-account-table-header"><span>选择</span><span>手机号</span><span>状态</span><span>所在组</span></div>
                      {filteredAccounts.length === 0 ? <div className="task-account-table-empty">该分组下没有账号。</div> : filteredAccounts.map((account) => <label className="task-account-table-row" key={account.id}><span><input checked={pendingAccountIds.includes(account.id)} onChange={(event) => toggleAccount(account.id, event.target.checked)} type="checkbox" /></span><span>{account.phone || "-"}</span><span>{formatAccountStatus(account.status)}</span><span>{account.group_name || "未分组"}</span></label>)}
                    </div>
                  </div>
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setAccountPickerOpen(false)}>取消</Button>
                  <Button appearance="primary" onClick={() => setAccountPickerOpen(false)}>确认选择</Button>
                </div>
              </section>
            </div>
          ) : null}

          {deleteConfirmOpen ? (
            <div className="task-inline-layer" role="presentation">
              <div className="task-inline-backdrop" onClick={() => setDeleteConfirmOpen(false)} />
              <section aria-label="确认删除" className="task-inline-panel" role="dialog">
                <div className="task-inline-panel-head">
                  <h3>确认删除</h3>
                </div>
                <div className="task-inline-panel-body">
                  <p>确认删除这条已添加群记录吗？</p>
                </div>
                <div className="task-inline-panel-actions">
                  <Button onClick={() => setDeleteConfirmOpen(false)}>取消</Button>
                  <Button appearance="primary" onClick={confirmRemoveTaskGroup}>确认删除</Button>
                </div>
              </section>
            </div>
          ) : null}
        </DialogSurface>
      </Dialog>
    </>
  );
}
