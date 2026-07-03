import { type ReactNode, useEffect, useMemo, useState } from "react";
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
  Input,
  Option,
  Select,
  Textarea,
} from "@fluentui/react-components";

type AccountGroup = { id: number; name: string };
type KnowledgeBase = { id: number; name: string; is_default?: boolean | number };
type PreviewTarget = { group_link: string; display_link?: string; group_name?: string; member_count?: number; availability?: string; candidate_account_ids?: number[] };

export type AssetGroupMessageTaskPayload = {
  id?: number;
  name: string;
  description: string;
  account_group_ids: number[];
  asset_group_message_config: {
    account_group_ids: number[];
    target_statuses: string[];
    tag_ids: number[];
    min_member_count: number;
    max_member_count: number;
    synced_within_days: number;
    batch_size: number;
    batch_interval_seconds: number;
    total_success_target: number;
    per_group_send_limit: number;
    unlimited_per_group: boolean;
    repeat_interval_seconds: number;
    account_interval_seconds: number;
    per_account_send_limit: number;
    end_condition: "success_total" | "per_group_complete";
    recurring_target_strategy: "repeat_interval" | "prefer_unseen";
  };
  group_message_config: {
    template_mode: "rotation" | "ai";
    templates: string[];
    ai_prompt: string;
    schedule_mode: "immediate" | "scheduled" | "recurring";
    scheduled_at: string;
    recurring_minutes: number;
    active_window_start: string;
    active_window_end: string;
    enable_dm_reply: boolean;
    dm_reply_mode: "manual" | "ai";
    ai_knowledge_base_source: string;
    ai_knowledge_base_id: number | null;
    ai_knowledge_base: string;
  };
  status: string;
};

type Props = {
  open: boolean;
  apiBase: string;
  accountGroups: AccountGroup[];
  knowledgeBases: KnowledgeBase[];
  editingTask?: Partial<AssetGroupMessageTaskPayload> | null;
  saving?: boolean;
  starting?: boolean;
  statusChanging?: boolean;
  onClose: () => void;
  onSave: (payload: AssetGroupMessageTaskPayload, nextStatus: "draft" | "running") => Promise<{ ok: boolean; id?: number }>;
  onSetStatus?: (taskId: number, status: "running" | "stopped") => Promise<void>;
};

const DEFAULT_PAYLOAD: AssetGroupMessageTaskPayload = {
  name: "",
  description: "",
  account_group_ids: [],
  asset_group_message_config: {
    account_group_ids: [],
    target_statuses: [],
    tag_ids: [],
    min_member_count: 0,
    max_member_count: 0,
    synced_within_days: 0,
    batch_size: 10,
    batch_interval_seconds: 60,
    total_success_target: 100,
    per_group_send_limit: 1,
    unlimited_per_group: false,
    repeat_interval_seconds: 3600,
    account_interval_seconds: 60,
    per_account_send_limit: 0,
    end_condition: "success_total",
    recurring_target_strategy: "repeat_interval",
  },
  group_message_config: {
    template_mode: "rotation",
    templates: ["大家好，欢迎了解 {task_name}"],
    ai_prompt: "请生成一条适合发送到 Telegram 群的自然营销消息。",
    schedule_mode: "immediate",
    scheduled_at: "",
    recurring_minutes: 60,
    active_window_start: "09:00",
    active_window_end: "22:00",
    enable_dm_reply: false,
    dm_reply_mode: "manual",
    ai_knowledge_base_source: "default",
    ai_knowledge_base_id: null,
    ai_knowledge_base: "",
  },
  status: "draft",
};

function positiveInt(value: unknown, fallback: number): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed >= 0 ? Math.floor(parsed) : fallback;
}

function idList(value: unknown): number[] {
  const raw = Array.isArray(value) ? value : [];
  return Array.from(new Set(raw.map((item) => Number(item)).filter((item) => Number.isFinite(item) && item > 0).map((item) => Math.floor(item))));
}

function templateText(value: unknown): string {
  return Array.isArray(value) ? value.join("\n") : String(value || "");
}

function feedbackText(value: unknown, fallback: string): string {
  if (typeof value === "string" && value.trim()) return value;
  if (value == null) return fallback;
  try {
    const serialized = JSON.stringify(value);
    return serialized && serialized !== "{}" ? serialized : fallback;
  } catch {
    return fallback;
  }
}

function SectionCard({ title, description, actions, children }: { title: string; description: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="asset-gmt-section-card">
      <div className="asset-gmt-section-head">
        <div>
          <h3>{title}</h3>
          <p>{description}</p>
        </div>
        {actions && <div className="asset-gmt-section-actions">{actions}</div>}
      </div>
      <div className="asset-gmt-section-body">{children}</div>
    </section>
  );
}

function Field({ label, hint, full, children }: { label: string; hint?: string; full?: boolean; children: ReactNode }) {
  return (
    <label className={full ? "asset-gmt-field asset-gmt-field-full" : "asset-gmt-field"}>
      <span>{label}</span>
      {children}
      {hint && <em>{hint}</em>}
    </label>
  );
}

function CheckboxRow({ label, description, checked, onChange }: { label: string; description: string; checked: boolean; onChange: (checked: boolean) => void }) {
  return (
    <label className="asset-gmt-check-row">
      <Checkbox aria-label={label} checked={checked} onChange={(_, data) => onChange(Boolean(data.checked))} />
      <span>
        <strong>{label}</strong>
        <em>{description}</em>
      </span>
    </label>
  );
}

export function AssetGroupMessageTaskDialog({ open, apiBase, accountGroups, knowledgeBases, editingTask, saving, starting, statusChanging, onClose, onSave, onSetStatus }: Props) {
  const [draft, setDraft] = useState<AssetGroupMessageTaskPayload>(DEFAULT_PAYLOAD);
  const [templatesText, setTemplatesText] = useState(DEFAULT_PAYLOAD.group_message_config.templates.join("\n"));
  const [tagText, setTagText] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [preview, setPreview] = useState<{ total: number; account_count: number; items: PreviewTarget[] } | null>(null);
  const [feedback, setFeedback] = useState("");

  useEffect(() => {
    if (!open) return;
    const assetConfig = { ...DEFAULT_PAYLOAD.asset_group_message_config, ...(editingTask?.asset_group_message_config || {}) };
    const accountGroupIds = idList(editingTask?.account_group_ids || assetConfig.account_group_ids);
    assetConfig.account_group_ids = accountGroupIds;
    assetConfig.tag_ids = idList(assetConfig.tag_ids);
    assetConfig.unlimited_per_group = Boolean(assetConfig.unlimited_per_group);
    const groupConfig = { ...DEFAULT_PAYLOAD.group_message_config, ...(editingTask?.group_message_config || {}) };
    setDraft({ ...DEFAULT_PAYLOAD, ...editingTask, account_group_ids: accountGroupIds, asset_group_message_config: assetConfig, group_message_config: groupConfig } as AssetGroupMessageTaskPayload);
    setTemplatesText(templateText(groupConfig.templates));
    setTagText(assetConfig.tag_ids.join(","));
    setPreview(null);
    setFeedback("");
  }, [open, editingTask]);

  const selectedGroupNames = useMemo(() => {
    const selected = new Set(draft.account_group_ids);
    return accountGroups.filter((group) => selected.has(group.id)).map((group) => group.name);
  }, [accountGroups, draft.account_group_ids]);

  function updateAssetConfig(patch: Partial<AssetGroupMessageTaskPayload["asset_group_message_config"]>) {
    setDraft((current) => {
      const assetConfig = { ...current.asset_group_message_config, ...patch };
      return { ...current, account_group_ids: assetConfig.account_group_ids, asset_group_message_config: assetConfig };
    });
  }

  function updateGroupConfig(patch: Partial<AssetGroupMessageTaskPayload["group_message_config"]>) {
    setDraft((current) => ({ ...current, group_message_config: { ...current.group_message_config, ...patch } }));
  }

  function payloadForSave(): AssetGroupMessageTaskPayload {
    const tagIds = idList(tagText.split(/[,，\s]+/));
    const templates = templatesText.split(/\n+/).map((item) => item.trim()).filter(Boolean);
    return {
      ...draft,
      asset_group_message_config: { ...draft.asset_group_message_config, account_group_ids: draft.account_group_ids, tag_ids: tagIds },
      group_message_config: { ...draft.group_message_config, templates },
    };
  }

  async function previewTargets() {
    setPreviewLoading(true);
    setFeedback("");
    try {
      const response = await fetch(`${apiBase}/api/tasks/asset-group-message/preview-targets`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payloadForSave()),
      });
      const data = await response.json();
      if (!data?.ok) throw new Error(feedbackText(data?.message, "预览失败"));
      setPreview({ total: Number(data.total) || 0, account_count: Number(data.account_count) || 0, items: data.items || [] });
    } catch (exc) {
      setFeedback(feedbackText(exc instanceof Error ? exc.message : exc, "预览失败"));
    } finally {
      setPreviewLoading(false);
    }
  }

  const isRunning = editingTask?.status === "running";
  const busy = saving || starting;
  return (
    <Dialog open={open} onOpenChange={(_, data) => { if (!data.open) onClose(); }}>
      <DialogSurface className="wide-dialog asset-gmt-dialog-surface">
        <DialogBody className="asset-gmt-dialog-body">
          <DialogTitle>{editingTask?.id ? "编辑批量群组信息任务" : "新建批量群组信息任务"}</DialogTitle>
          <DialogContent className="asset-gmt-dialog-content">
            <SectionCard title="基本信息" description="给任务一个清晰名称，方便在任务列表中识别。">
              <div className="asset-gmt-form-grid">
                <Field label="任务名称" hint="建议包含目标人群或活动名称。">
                  <Input value={draft.name} placeholder="例如：7月群资产触达" onChange={(_, data) => setDraft((current) => ({ ...current, name: data.value }))} />
                </Field>
                <Field label="描述" hint="可选，仅用于内部备注。">
                  <Input value={draft.description} placeholder="补充任务目的、投放策略等" onChange={(_, data) => setDraft((current) => ({ ...current, description: data.value }))} />
                </Field>
              </div>
            </SectionCard>

            <SectionCard
              title="账号组与目标过滤"
              description="从所选账号组持有的群资产中生成目标池，可按状态、人数、标签和最近同步时间过滤。"
              actions={<Button onClick={previewTargets} disabled={previewLoading}>{previewLoading ? "预览中..." : "预览目标池"}</Button>}
            >
              <div className="asset-gmt-form-grid">
                <Field label="账号组" full hint="可多选；目标池会合并这些账号组内账号持有的群资产。">
                  <Dropdown
                    multiselect
                    value={selectedGroupNames.join(", ")}
                    selectedOptions={draft.account_group_ids.map(String)}
                    placeholder="选择一个或多个账号组"
                    onOptionSelect={(_, data) => {
                      const ids = data.selectedOptions.map(Number).filter((item) => Number.isFinite(item) && item > 0);
                      updateAssetConfig({ account_group_ids: ids });
                    }}
                  >
                    {accountGroups.map((group) => <Option key={group.id} value={String(group.id)}>{group.name}</Option>)}
                  </Dropdown>
                </Field>
                <div className="asset-gmt-check-grid asset-gmt-field-full">
                  <CheckboxRow label="只看资源可发送" description="过滤为当前判断可发送的群资源。" checked={draft.asset_group_message_config.target_statuses.includes("can_send")} onChange={(checked) => {
                    const set = new Set(draft.asset_group_message_config.target_statuses);
                    if (checked) set.add("can_send"); else set.delete("can_send");
                    updateAssetConfig({ target_statuses: Array.from(set) });
                  }} />
                  <CheckboxRow label="只看 active 状态" description="过滤为后端资产状态为 active 的群。" checked={draft.asset_group_message_config.target_statuses.includes("active")} onChange={(checked) => {
                    const set = new Set(draft.asset_group_message_config.target_statuses);
                    if (checked) set.add("active"); else set.delete("active");
                    updateAssetConfig({ target_statuses: Array.from(set) });
                  }} />
                </div>
                <Field label="最小人数" hint="0 表示不限。">
                  <Input type="number" min={0} value={String(draft.asset_group_message_config.min_member_count)} onChange={(_, data) => updateAssetConfig({ min_member_count: positiveInt(data.value, 0) })} />
                </Field>
                <Field label="最大人数" hint="0 表示不限上限。">
                  <Input type="number" min={0} value={String(draft.asset_group_message_config.max_member_count)} onChange={(_, data) => updateAssetConfig({ max_member_count: positiveInt(data.value, 0) })} />
                </Field>
                <Field label="最近同步" hint="单位：天；0 表示不限。">
                  <Input type="number" min={0} value={String(draft.asset_group_message_config.synced_within_days)} onChange={(_, data) => updateAssetConfig({ synced_within_days: positiveInt(data.value, 0) })} />
                </Field>
                <Field label="资源标签 ID" hint="多个标签用逗号、空格或换行分隔。">
                  <Input value={tagText} placeholder="例如：12, 18, 25" onChange={(_, data) => setTagText(data.value)} />
                </Field>
              </div>
            </SectionCard>

            <SectionCard title="目标预览结果" description="预览仅用于确认范围；启动任务时会重新刷新并冻结本次运行快照。">
              {preview ? (
                <div className="asset-gmt-preview">
                  <div className="asset-gmt-preview-summary">
                    <div><span>匹配目标</span><strong>{preview.total}</strong></div>
                    <div><span>候选账号</span><strong>{preview.account_count}</strong></div>
                    <div><span>当前展示</span><strong>{Math.min(preview.items.length, 8)}</strong></div>
                  </div>
                  <div className="asset-gmt-preview-list">
                    {preview.items.slice(0, 8).map((item) => (
                      <div key={item.group_link} className="asset-gmt-target-row">
                        <div>
                          <strong>{item.group_name || item.display_link || item.group_link}</strong>
                          <span>{item.display_link || item.group_link}</span>
                        </div>
                        <em>{item.member_count || 0} 人</em>
                        <em>候选账号 {(item.candidate_account_ids || []).length}</em>
                      </div>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="asset-gmt-empty-preview">设置账号组和过滤条件后，点击“预览目标池”查看匹配群资产。</div>
              )}
            </SectionCard>

            <SectionCard title="发送批次与重复" description="固定批量发送；成功发送才计入完成数量，同群重复受任务内间隔限制。">
              <div className="asset-gmt-form-grid asset-gmt-form-grid-3">
                <Field label="每批数量" hint="每个批次派发的发送动作数。"><Input type="number" min={0} value={String(draft.asset_group_message_config.batch_size)} onChange={(_, data) => updateAssetConfig({ batch_size: positiveInt(data.value, 10) })} /></Field>
                <Field label="批次间隔" hint="单位：秒。"><Input type="number" min={0} value={String(draft.asset_group_message_config.batch_interval_seconds)} onChange={(_, data) => updateAssetConfig({ batch_interval_seconds: positiveInt(data.value, 60) })} /></Field>
                <Field label="账号间隔" hint="单位：秒。"><Input type="number" min={0} value={String(draft.asset_group_message_config.account_interval_seconds)} onChange={(_, data) => updateAssetConfig({ account_interval_seconds: positiveInt(data.value, 60) })} /></Field>
                <Field label="总成功目标" hint="结束条件为总成功数时使用。"><Input type="number" min={0} value={String(draft.asset_group_message_config.total_success_target)} onChange={(_, data) => updateAssetConfig({ total_success_target: positiveInt(data.value, 100) })} /></Field>
                <Field label="每群发送次数" hint="默认 1 次，可设置为 N 次。"><Input type="number" min={0} disabled={draft.asset_group_message_config.unlimited_per_group} value={String(draft.asset_group_message_config.per_group_send_limit)} onChange={(_, data) => updateAssetConfig({ per_group_send_limit: positiveInt(data.value, 1) })} /></Field>
                <Field label="同群重复间隔" hint="单位：秒。"><Input type="number" min={0} value={String(draft.asset_group_message_config.repeat_interval_seconds)} onChange={(_, data) => updateAssetConfig({ repeat_interval_seconds: positiveInt(data.value, 3600) })} /></Field>
                <Field label="每账号发送上限" hint="0 表示不限。"><Input type="number" min={0} value={String(draft.asset_group_message_config.per_account_send_limit)} onChange={(_, data) => updateAssetConfig({ per_account_send_limit: positiveInt(data.value, 0) })} /></Field>
                <Field label="结束条件" hint="默认按总成功发送数完成。"><Select value={draft.asset_group_message_config.end_condition} onChange={(_, data) => updateAssetConfig({ end_condition: data.value as "success_total" | "per_group_complete" })}><option value="success_total">总成功数</option><option value="per_group_complete">每群完成</option></Select></Field>
                <Field label="循环目标策略" hint="循环任务每期刷新目标时使用。"><Select value={draft.asset_group_message_config.recurring_target_strategy} onChange={(_, data) => updateAssetConfig({ recurring_target_strategy: data.value as "repeat_interval" | "prefer_unseen" })}><option value="repeat_interval">按重复间隔</option><option value="prefer_unseen">优先未触达</option></Select></Field>
                <div className="asset-gmt-field-full"><CheckboxRow label="每群无限重复" description="忽略每群发送次数上限，仅受总成功目标和重复间隔约束。" checked={draft.asset_group_message_config.unlimited_per_group} onChange={(checked) => updateAssetConfig({ unlimited_per_group: checked })} /></div>
              </div>
            </SectionCard>

            <SectionCard title="计划与发送窗口" description="支持立即、定时和循环发送；活跃窗口用于限制每天可发送的时间段。">
              <div className="asset-gmt-form-grid">
                <Field label="发送模式"><Select value={draft.group_message_config.schedule_mode} onChange={(_, data) => updateGroupConfig({ schedule_mode: data.value as "immediate" | "scheduled" | "recurring" })}><option value="immediate">立即</option><option value="scheduled">定时</option><option value="recurring">循环</option></Select></Field>
                <Field label="定时时间" hint="发送模式为定时时使用。"><Input type="datetime-local" value={draft.group_message_config.scheduled_at} onChange={(_, data) => updateGroupConfig({ scheduled_at: data.value })} /></Field>
                <Field label="循环间隔" hint="单位：分钟。"><Input type="number" min={0} value={String(draft.group_message_config.recurring_minutes)} onChange={(_, data) => updateGroupConfig({ recurring_minutes: positiveInt(data.value, 60) })} /></Field>
                <div className="asset-gmt-time-pair asset-gmt-field-full">
                  <Field label="活跃开始"><Input type="time" value={draft.group_message_config.active_window_start} onChange={(_, data) => updateGroupConfig({ active_window_start: data.value })} /></Field>
                  <Field label="活跃结束"><Input type="time" value={draft.group_message_config.active_window_end} onChange={(_, data) => updateGroupConfig({ active_window_end: data.value })} /></Field>
                </div>
              </div>
            </SectionCard>

            <SectionCard title="内容与私聊承接" description="复用群组信息任务的内容模板和 AI 生成能力，并可启用私聊回复监控。">
              <div className="asset-gmt-form-grid">
                <Field label="内容模式"><Select value={draft.group_message_config.template_mode} onChange={(_, data) => updateGroupConfig({ template_mode: data.value as "rotation" | "ai" })}><option value="rotation">模板轮换</option><option value="ai">AI 生成</option></Select></Field>
                {draft.group_message_config.template_mode === "ai" ? (
                  <Field label="AI 提示词" full hint="描述目标群体、语气、产品卖点和约束。"><Textarea rows={5} value={draft.group_message_config.ai_prompt} onChange={(_, data) => updateGroupConfig({ ai_prompt: data.value })} /></Field>
                ) : (
                  <Field label="消息模板" full hint="每行一条模板；发送时轮换使用。"><Textarea rows={7} value={templatesText} onChange={(_, data) => setTemplatesText(data.value)} /></Field>
                )}
                <div className="asset-gmt-field-full"><CheckboxRow label="启用私聊回复监控" description="记录群消息引发的私聊，并支持人工或 AI 接管。" checked={draft.group_message_config.enable_dm_reply} onChange={(checked) => updateGroupConfig({ enable_dm_reply: checked })} /></div>
                <Field label="回复模式"><Select value={draft.group_message_config.dm_reply_mode} onChange={(_, data) => updateGroupConfig({ dm_reply_mode: data.value as "manual" | "ai" })}><option value="manual">人工</option><option value="ai">AI 接管</option></Select></Field>
                <Field label="知识库"><Select value={String(draft.group_message_config.ai_knowledge_base_id || "")} onChange={(_, data) => updateGroupConfig({ ai_knowledge_base_id: data.value ? Number(data.value) : null })}><option value="">默认知识库</option>{knowledgeBases.map((kb) => <option key={kb.id} value={kb.id}>{kb.name}</option>)}</Select></Field>
              </div>
            </SectionCard>
            {feedback && <div className="form-error">{feedback}</div>}
          </DialogContent>
          <DialogActions className="asset-gmt-dialog-actions">
            {editingTask?.id && <Button disabled={statusChanging} onClick={() => onSetStatus?.(editingTask.id!, isRunning ? "stopped" : "running")}>{isRunning ? "停止" : "启动"}</Button>}
            <Button appearance="secondary" onClick={onClose}>取消</Button>
            <Button disabled={busy} onClick={() => void onSave(payloadForSave(), "draft")}>{saving ? "保存中..." : "保存草稿"}</Button>
            <Button appearance="primary" disabled={busy} onClick={() => void onSave(payloadForSave(), "running")}>{starting ? "启动中..." : "保存并启动"}</Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}
