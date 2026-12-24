import { useEffect, useMemo, useState } from "react";
import { Button, Input, Select } from "@fluentui/react-components";
import { ArrowDownloadRegular, CopyRegular } from "@fluentui/react-icons";
import "./asset-message-results.css";

const outcomes = {
  confirmed: "确认成功",
  unconfirmed: "无法确认",
  failed: "未成功",
  pending: "待处理",
};
const scopes = {
  group: "群限制",
  account: "账号",
  membership: "账号与群",
  target: "目标",
  network: "网络",
  unknown: "待核实",
};
const pageSize = 8;
const statusTone = { confirmed: "success", unconfirmed: "skipped", failed: "failed", pending: "pending" };
type Reason = { scope: keyof typeof scopes; code: string; label: string; count: number };
export type AssetMessageResult = {
  target_id: number;
  group_link: string;
  group_name: string;
  outcome: keyof typeof outcomes;
  attempts: number;
  confirmed_count: number;
  fail_count: number;
  last_at: string;
  reasons: Reason[];
};
type Props = {
  rows: AssetMessageResult[];
  busy: boolean;
  onReuse: (links: string[]) => void;
  onSaveList: (mode: "fixed" | "dynamic", name: string, links: string[]) => Promise<void>;
};

function groupLinks(rows: AssetMessageResult[]) {
  return [...new Set(rows.map(row => row.group_link.trim()).filter(Boolean))];
}

function reasonKey(reason: Reason) {
  return `${reason.scope}:${reason.code}`;
}

function reasonText(reason: Reason) {
  return reason.count ? `${reason.label} × ${reason.count}` : `${reason.label}（发送前）`;
}

function csvCell(value: string | number) {
  const text = String(value).replace(/[\r\n\t]/g, " ").replace(/"/g, '""');
  const prefix = /^[\s\x00-\x1f]*[=+@\-＝＋＠－]/.test(text) ? "'" : "";
  return `"${prefix}${text}"`;
}

function exportCsv(rows: AssetMessageResult[]) {
  const data = [
    ["群名", "群链接", "发送结果", "尝试次数", "确认成功次数", "失败及跳过次数", "历史失败原因及次数", "最近记录时间"],
    ...rows.map(row => [
      row.group_name, row.group_link, outcomes[row.outcome], row.attempts, row.confirmed_count, row.fail_count,
      row.reasons.map(reason => `${scopes[reason.scope]} · ${reasonText(reason)}`).join("；"), row.last_at,
    ]),
  ];
  const csv = data.map(row => row.map(csvCell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `群组执行结果-${rows.length}群.csv`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function AssetMessageResults({ rows, busy, onReuse, onSaveList }: Props) {
  const [outcome, setOutcome] = useState("all");
  const [scope, setScope] = useState("");
  const [reason, setReason] = useState("");
  const [page, setPage] = useState(1);
  const [listName, setListName] = useState("");
  const [selection, setSelection] = useState("confirmed");
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const locked = saving || busy;
  const confirmed = useMemo(() => groupLinks(rows.filter(row => row.outcome === "confirmed")), [rows]);
  const counts = useMemo(() => {
    const result = { all: rows.length, confirmed: 0, unconfirmed: 0, failed: 0, pending: 0 };
    for (const row of rows) result[row.outcome] += 1;
    return result;
  }, [rows]);
  const reasons = useMemo(() => {
    const options = new Map<string, string>();
    for (const row of rows) {
      for (const item of row.reasons) {
        if (!scope || scope === item.scope) options.set(reasonKey(item), item.label);
      }
    }
    return options;
  }, [rows, scope]);
  const filtered = useMemo(() => rows.filter(row =>
    (outcome === "all" || row.outcome === outcome)
    && ((!scope && !reason) || row.reasons.some(item =>
      (!scope || scope === item.scope) && (!reason || reason === reasonKey(item)))),
  ), [rows, outcome, scope, reason]);
  const filteredLinks = useMemo(() => groupLinks(filtered), [filtered]);
  const selectionLinks = selection === "filtered" ? filteredLinks : confirmed;
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  const current = Math.min(page, pageCount);
  const start = (current - 1) * pageSize;
  useEffect(() => { setPage(p => Math.min(p, pageCount)); }, [pageCount]);
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 5000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  async function copyConfirmed() {
    try {
      await navigator.clipboard.writeText(confirmed.join("\n"));
      setNotice(`已复制 ${confirmed.length} 个确认成功群的链接。`);
    } catch {
      setNotice("无法写入剪贴板。请筛选确认成功群，再导出 CSV。");
    }
  }

  async function saveList() {
    const name = listName.trim();
    if (locked || !name || !selectionLinks.length) return;
    setSaving(true);
    setNotice("");
    try {
      await onSaveList(selection === "dynamic" ? "dynamic" : "fixed", name, selectionLinks);
      setListName("");
      setNotice(`已保存名单「${name}」。`);
    } catch (error) {
      setNotice(error instanceof Error && error.message ? error.message : "名单保存失败，请重试。");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="asset-gmt-records-panel amr-panel" aria-label="逐群结果">
      <div className="asset-gmt-records-head amr-head">
        <div>
          <h3>确认成功群</h3>
          <p>仅复用确认消息仍在的群。新任务不绑定账号，也不会自动发送。</p>
        </div>
        <div className="amr-actions">
          <Button size="small" icon={<CopyRegular />} disabled={!confirmed.length} onClick={copyConfirmed}>复制确认成功群链接</Button>
          <Button appearance="primary" size="small" disabled={locked || !confirmed.length} onClick={() => onReuse(confirmed)}>
            仅用确认成功群新建任务（{confirmed.length}）
          </Button>
        </div>
      </div>
      <div className="amr-save">
        <div className="amr-controls">
          <Input aria-label="名单名称" placeholder="输入名单名称" value={listName} disabled={locked}
            onChange={(_, data) => setListName(data.value)} />
          <Select aria-label="名单类型和范围" value={selection} disabled={locked}
            onChange={(_, data) => setSelection(data.value)}>
            <option value="confirmed">固定名单 · 全部确认成功群</option>
            <option value="filtered">固定名单 · 当前筛选结果</option>
            <option value="dynamic">动态名单 · 每轮确认成功群</option>
          </Select>
          <Button disabled={locked || !listName.trim() || !selectionLinks.length} onClick={saveList}>
            {saving ? "保存中…" : `保存名单（${selectionLinks.length} 群）`}
          </Button>
        </div>
        <p className="amr-hint">
          {selection === "filtered" ? (
            <>保存下方筛选命中的所有页，包含 {filtered.filter(row => row.outcome !== "confirmed").length} 个未确认成功的群。保存后不会自动更新。</>
          ) : selection === "dynamic" ? (
            "源任务每轮结束后，名单更新为该轮确认成功的群，不受下方筛选影响。"
          ) : (
            "保存当前全部确认成功群，不受下方筛选影响。保存后不会自动更新。"
          )}
        </p>
        {notice && <div role="status" className="amr-notice">{notice}</div>}
      </div>
      <div className="amr-actions" role="group" aria-label="按群筛选结果">
        {Object.entries({ all: "全部", ...outcomes }).map(([key, label]) => (
          <Button key={key} size="small" aria-pressed={outcome === key}
            appearance={outcome === key ? "primary" : "secondary"}
            onClick={() => { setOutcome(key); setPage(1); }}>
            {label} {counts[key as keyof typeof counts]}
          </Button>
        ))}
      </div>
      <div className="amr-controls">
        <Select aria-label="历史失败分类" value={scope} onChange={(_, data) => { setScope(data.value); setReason(""); setPage(1); }}>
          <option value="">全部失败分类</option>
          {Object.entries(scopes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </Select>
        <Select aria-label="具体失败原因" value={reason} onChange={(_, data) => { setReason(data.value); setPage(1); }}>
          <option value="">全部具体原因</option>
          {reason && !reasons.has(reason) && <option value={reason}>原原因已无匹配</option>}
          {[...reasons].map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </Select>
        <Button disabled={!filtered.length} icon={<ArrowDownloadRegular />} onClick={() => exportCsv(filtered)}>
          导出筛选结果 CSV
        </Button>
      </div>
      <p className="amr-hint">每群一行，至少一次确认成功即计入成功群。失败分类包含历史尝试和跳过，同一群可能有多种原因。</p>
      <div className="amr-data" role="region" tabIndex={0} aria-label="逐群执行明细">
        <table aria-label="各群发送结果及历史失败原因">
          <thead><tr>
            <th scope="col">群名与链接</th>
            <th scope="col">发送结果</th>
            <th scope="col">尝试 / 确认 / 失败或跳过</th>
            <th scope="col">历史失败原因及次数</th>
          </tr></thead>
          <tbody>
            {filtered.slice(start, start + pageSize).map(row => (
              <tr key={row.target_id}>
                <th scope="row">
                  <bdi>{row.group_name || `目标群 #${row.target_id}`}</bdi>
                  {row.group_name !== row.group_link && <span dir="ltr">{row.group_link}</span>}
                </th>
                <td><span className={`asset-gmt-record-status asset-gmt-record-status-${statusTone[row.outcome]}`}>{outcomes[row.outcome]}</span></td>
                <td>{row.attempts} / {row.confirmed_count} / {row.fail_count}</td>
                <td>{row.reasons.length ? row.reasons.map(item => (
                  <div key={reasonKey(item)} className="amr-reason">
                    <span>{scopes[item.scope]}</span>{reasonText(item)}
                  </div>
                )) : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!filtered.length && <div className="asset-gmt-record-empty">{rows.length ? "没有符合当前筛选条件的群。" : "暂无目标群。"}</div>}
      </div>
      <div className="asset-gmt-pagination">
        <span aria-live="polite">共 {filtered.length} 个群{filtered.length > 0 && ` · 第 ${current} / ${pageCount} 页`}</span>
        <div className="asset-gmt-pagination-actions">
          <Button size="small" disabled={current === 1} onClick={() => setPage(current - 1)}>上一页</Button>
          <Button size="small" disabled={current >= pageCount} onClick={() => setPage(current + 1)}>下一页</Button>
        </div>
      </div>
    </section>
  );
}
