import { useEffect, useState } from "react";
import {
  Button, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface,
  DialogTitle, Field, Input, Select, Textarea,
} from "@fluentui/react-components";
import type { TgResource, TgResourcePolicy } from "./tg-resource-types";
import "./shared-group-policies.css";

export const GROUP_POLICY_OPTIONS: readonly (readonly [string, string])[] = [
  ["content.photo", "禁止图片"],
  ["content.media", "图片或媒体受限"],
  ["content.video", "禁止视频"],
  ["content.document", "禁止文件"],
  ["content.voice", "禁止语音"],
  ["content.audio", "禁止音频"],
  ["content.sticker", "禁止贴纸"],
  ["content.gif", "禁止动图"],
  ["content.poll", "禁止投票"],
  ["content.inline", "禁止内联结果"],
  ["content.text", "禁止文字"],
  ["content.forward", "禁止转发"],
  ["content.external_link", "禁止外链"],
  ["content.link_preview", "禁止链接预览"],
  ["content.advertisement", "禁止广告"],
  ["content.text_length", "字数限制"],
  ["frequency.rate", "频率限制"],
  ["account.new_member", "新成员限制"],
  ["group.read_only", "全员禁言或只读"],
  ["group.paid", "发言需付费"],
  ["other", "其他限制"],
];

const labels = new Map(GROUP_POLICY_OPTIONS);
const actions: Record<string, string> = {
  warn: "仅提示", exclude: "建议排除", cooldown: "建议等待", fallback: "建议使用兼容素材",
};
const fields: Record<string, [string, string, string]> = {
  "content.text_length": ["max_chars", "最大字符数", "字以内"],
  "frequency.rate": ["max_per_hour", "每小时最多发送次数", "次/小时以内"],
  "account.new_member": ["min_join_hours", "入群满多少小时后可发送", "小时后可发言"],
};

type Props = {
  apiBase: string;
  resource: TgResource;
  onChange: (policies: TgResourcePolicy[]) => void;
};
type Draft = {
  rule: string; action: string; note: string; value: string; expiry: string;
  existing?: TgResourcePolicy;
};

function expiryDate(utc: string) {
  return new Date(utc.replace(" ", "T").replace(/Z$/, "") + "Z");
}

function expiryLocal(utc?: string | null) {
  if (!utc) return "";
  const date = expiryDate(utc);
  if (Number.isNaN(date.valueOf())) return "";
  return new Date(date.valueOf() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
}

function groupRules(policies: TgResourcePolicy[] = []) {
  return policies.filter((p) => Number(p.account_id ?? 0) === 0 && p.enabled !== false
    && (!p.expires_at || expiryDate(p.expires_at).getTime() > Date.now()));
}

function describePolicy(p: TgResourcePolicy) {
  const field = fields[p.rule_key];
  const amount = field && Number(p.params?.[field[0]]);
  return (labels.get(p.rule_key) || p.rule_key) + (field && amount > 0 ? " · " + amount + " " + field[2] : "");
}

export function GroupPolicyButton(props: Props) {
  const [open, setOpen] = useState(false);
  const { resource } = props;
  const rules = groupRules(resource.manual_policies);
  const title = resource.title || resource.display_link || resource.link;
  return (
    <>
      <Button
        size="small"
        className="group-policy-trigger"
        appearance={rules.length ? "outline" : "subtle"}
        title={rules.length ? rules.map(describePolicy).join("、") : "管理群限制"}
        aria-label={title + "的群限制"}
        onClick={() => setOpen(true)}
      >
        限制{rules.length || ""}
      </Button>
      {open && <GroupPolicyDialog {...props} onClose={() => setOpen(false)} />}
    </>
  );
}

async function request(url: string, init?: RequestInit) {
  const response = await fetch(url, init);
  const data = await response.json();
  if (!response.ok || data?.ok === false) throw new Error(data?.message || "请求失败，请重新打开群限制。");
  return data;
}

function GroupPolicyDialog({ apiBase, resource, onChange, onClose }: Props & { onClose: () => void }) {
  const url = apiBase + "/api/tg-resources/" + resource.id + "/manual-policies";
  const [policies, setPolicies] = useState<TgResourcePolicy[] | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [removing, setRemoving] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const rules = groupRules(policies ?? []);
  const options = GROUP_POLICY_OPTIONS.filter(([key]) =>
    draft?.existing?.rule_key === key || !rules.some((p) => p.rule_key === key));
  const param = draft && fields[draft.rule];
  const title = resource.title || resource.display_link || resource.link;

  useEffect(() => {
    const controller = new AbortController();
    request(url, { signal: controller.signal }).then((data) => {
      if (!Array.isArray(data.items)) throw new Error("未能加载群限制，请重新打开。");
      if (!controller.signal.aborted) setPolicies(data.items);
    }).catch((exc) => {
      if (!controller.signal.aborted) setError(exc.message || "加载群限制失败。");
    });
    return () => controller.abort();
  }, [url]);

  function edit(existing?: TgResourcePolicy) {
    const rule = existing?.rule_key ?? options[0][0];
    const key = fields[rule]?.[0];
    setError("");
    setRemoving(null);
    setDraft({
      existing, rule, action: existing?.action || "warn", note: existing?.note || "",
      value: String(existing?.params?.[key] ?? ""), expiry: expiryLocal(existing?.expires_at),
    });
  }

  function commit(next: TgResourcePolicy[]) {
    setPolicies(next);
    onChange(next);
    setDraft(null);
    setRemoving(null);
  }

  async function save() {
    if (!draft || !policies || busy) return;
    const expires = draft.expiry ? new Date(draft.expiry) : null;
    if (expires && !(expires.getTime() > Date.now())) return setError("失效时间应晚于当前时间。");
    const amount = Number(draft.value);
    if (param && !(Number.isSafeInteger(amount) && amount > 0)) return setError(param[1] + "必须是正整数。");
    setBusy(true);
    setError("");
    try {
      const data = await request(url, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          account_id: null, rule_key: draft.rule, action: draft.action, note: draft.note.trim(),
          params: { ...draft.existing?.params, ...(param ? { [param[0]]: amount } : {}) },
          expires_at: expires?.toISOString().replace("T", " ").slice(0, 19) ?? null,
        }),
      });
      const saved: TgResourcePolicy = data.policy;
      if (!data.ok || !saved?.id || saved.account_id || saved.rule_key !== draft.rule) {
        throw new Error("保存结果与所选群限制不符，请核对后端版本。");
      }
      commit([saved, ...policies.filter((p) => p.account_id || p.rule_key !== draft.rule)]);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "保存失败。");
    } finally {
      setBusy(false);
    }
  }

  async function remove(p: TgResourcePolicy) {
    if (busy || !policies || p.account_id || removing !== p.id) return;
    setBusy(true);
    setError("");
    try {
      const data = await request(apiBase + "/api/tg-resource-manual-policies/" + p.id, { method: "DELETE" });
      if (!data.ok) throw new Error("解除失败，请重新打开检查。");
      commit(policies.filter((item) => item.id !== p.id));
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "解除失败。");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onOpenChange={(_, data) => { if (!data.open && !busy) onClose(); }}>
      <DialogSurface className="group-policy-dialog">
        <DialogBody>
          <DialogTitle>{draft ? draft.existing ? "编辑群限制" : "新增群限制" : "群限制"}</DialogTitle>
          <DialogContent>
            <div className="group-policy-caption">
              <strong>{title}</strong>
              <span>{resource.display_link || resource.link}</span>
            </div>
            {draft ? (
              <div className="group-policy-fields" onChange={() => setError("")}>
                {draft.existing?.origin === "auto" && <p>保存后，这条自动建议将改为手动标记。</p>}
                <Field label="限制类型">
                  <Select value={draft.rule} disabled={busy || !!draft.existing}
                    onChange={(_, d) => setDraft({ ...draft, rule: d.value, value: "" })}>
                    {options.map(([key, label]) => <option value={key} key={key}>{label}</option>)}
                  </Select>
                </Field>
                <Field label="策略建议">
                  <Select value={draft.action} disabled={busy} onChange={(_, d) => setDraft({ ...draft, action: d.value })}>
                    {Object.entries(actions).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
                  </Select>
                </Field>
                {param && (
                  <Field label={param[1]} required>
                    <Input type="number" min={1} step={1} value={draft.value} disabled={busy}
                      onChange={(_, d) => setDraft({ ...draft, value: d.value })} />
                  </Field>
                )}
                <Field label="失效时间（本地）" hint="留空表示长期有效">
                  <Input type="datetime-local" step={1} value={draft.expiry} disabled={busy}
                    onChange={(_, d) => setDraft({ ...draft, expiry: d.value })} />
                </Field>
                <Field className="group-policy-notes" label="备注">
                  <Textarea rows={3} maxLength={1000} value={draft.note} disabled={busy}
                    placeholder="例如群公告中的具体要求" onChange={(_, d) => setDraft({ ...draft, note: d.value })} />
                </Field>
              </div>
            ) : (
              <>
                <p className="group-policy-info">只管理整个群的标记。自动建议来自发送记录，解除标记不会改变群内权限。</p>
                {!policies && !error && <p role="status">正在获取群限制…</p>}
                {policies && !rules.length && <p className="group-policy-empty">暂无生效中的群限制</p>}
                {rules.map((p) => (
                  <div className="group-policy-item" key={p.id}>
                    <div>
                      <strong>{describePolicy(p)}</strong>
                      <span className={"group-policy-origin " + (p.origin === "auto" ? "auto" : "")}>{p.origin === "auto" ? "自动建议" : "手动"}</span>
                      <div>{actions[p.action] || p.action} · {p.expires_at ? expiryLocal(p.expires_at).replace("T", " ") + " 到期" : "长期有效"}</div>
                      {p.note && <p>{p.note}</p>}
                    </div>
                    <div className="group-policy-actions">
                      {removing === p.id ? (
                        <>
                          <Button size="small" disabled={busy} onClick={() => setRemoving(null)}>取消</Button>
                          <Button size="small" disabled={busy} appearance="primary" onClick={() => void remove(p)}>确认解除</Button>
                        </>
                      ) : (
                        <>
                          <Button size="small" disabled={busy || !labels.has(p.rule_key)} onClick={() => edit(p)}>编辑</Button>
                          <Button size="small" disabled={busy} onClick={() => { setError(""); setRemoving(p.id); }}>解除</Button>
                        </>
                      )}
                    </div>
                  </div>
                ))}
              </>
            )}
            {error && <p role="alert" className="group-policy-error">{error}</p>}
          </DialogContent>
          <DialogActions>
            <Button disabled={busy} onClick={() => { if (!draft) onClose(); else { setDraft(null); setError(""); } }}>
              {draft ? "取消" : "关闭"}
            </Button>
            {draft
              ? <Button appearance="primary" disabled={busy} onClick={() => void save()}>{busy ? "保存中…" : "保存限制"}</Button>
              : <Button appearance="primary" disabled={!policies || !options.length || busy} onClick={() => edit()}>新增限制</Button>}
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}
