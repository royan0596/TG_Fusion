import { useEffect, useState } from "react";
import {
  Button, Checkbox, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface, DialogTitle, DialogTrigger, Input, Select,
} from "@fluentui/react-components";
import { ArrowDownloadRegular, ArrowSyncRegular, CopyRegular, DeleteRegular } from "@fluentui/react-icons";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { save } from "@tauri-apps/plugin-dialog";
import "./asset-list-manager.css";

type ListSummary = {
  id: number;
  name: string;
  mode: "fixed" | "dynamic";
  source_task_id: number | null;
  updated_at: string;
  total: number;
};
type Member = { group_link: string; group_name: string; tg_chat_id?: string };
type GroupList = ListSummary & { members: Member[] };
type Props = { apiBase: string; selectedResourceIds?: number[] };

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  const data = await response.json();
  if (!response.ok || !data.ok) {
    throw new Error(data.message || (typeof data.detail === "string" && data.detail) || "群组名单请求失败，请重试。");
  }
  return data;
}

function describe(list: ListSummary) {
  return `${list.name} · ${list.mode === "fixed" ? "固定" : "动态"} · ${list.total} 群`;
}

async function exportLinks(id: number, content: string) {
  const filename = `group-list-${id}.txt`;
  const desktop = (window as Window & { pywebview?: { api?: { save_text_file?: (file: string, content: string) => Promise<boolean> } } }).pywebview;
  if (desktop?.api?.save_text_file) {
    await desktop.api.save_text_file(filename, content);
  } else if (isTauri()) {
    const path = await save({ defaultPath: filename, filters: [{ name: "Text", extensions: ["txt"] }] });
    if (path) await invoke("write_json_file", { path, content });
  } else {
    const url = URL.createObjectURL(new Blob([content], { type: "text/plain;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

export function AssetListManager({ apiBase, selectedResourceIds = [] }: Props) {
  const url = `${apiBase}/api/asset-group-lists`;
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState<number>();
  const [refresh, setRefresh] = useState(0);
  const [lists, setLists] = useState<ListSummary[]>([]);
  const [item, setItem] = useState<GroupList>();
  const [name, setName] = useState("");
  const [mergeId, setMergeId] = useState("");
  const [addSelected, setAddSelected] = useState(false);
  const [removed, setRemoved] = useState<Set<string>>(() => new Set());
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const fixed = item?.mode === "fixed";
  const dirty = !!item && (name.trim() !== item.name || (fixed && !!(removed.size || mergeId || addSelected)));
  const busy = loading || saving;
  const resourceIds = [...new Set(selectedResourceIds.filter(id => id > 0))];
  const members = item?.members || [];
  const query = search.trim().toLowerCase();
  const visible = query ? members.filter(m => [m.group_name, m.group_link, m.tg_chat_id].some(v => String(v ?? "").toLowerCase().includes(query))) : members;

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    const { signal } = controller;
    async function load() {
      setLoading(true);
      setError("");
      setItem(undefined);
      setRemoved(new Set());
      setSearch("");
      setMergeId("");
      setAddSelected(false);
      try {
        const { items } = await request<{ items: ListSummary[] }>(url, { signal });
        if (signal.aborted) return;
        setLists(items);
        const target = items.find(list => list.id === selected) || items[0];
        if (target) {
          const { item: detail } = await request<{ item: GroupList }>(`${url}/${target.id}`, { signal });
          if (signal.aborted) return;
          setItem(detail);
          setName(detail.name);
        }
      } catch (cause) {
        if (!signal.aborted) setError(cause instanceof Error ? cause.message : "无法加载群组名单。");
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => controller.abort();
  }, [open, url, selected, refresh]);

  function canLeave() {
    return !saving && (!dirty || window.confirm("放弃对当前名单的未保存更改？"));
  }

  async function update(deleting: boolean) {
    if (!item || busy) return;
    if (deleting && !window.confirm(`确认删除名单「${item.name}」？这不会删除资源库中的群。`)) return;
    if (!deleting && removed.size && !window.confirm(`确认从「${item.name}」移除 ${removed.size} 个群并保存更改？`)) return;
    const body = {
      name: name.trim(),
      ...(fixed && removed.size > 0 && { group_links: members.map(m => m.group_link).filter(link => !removed.has(link)) }),
      ...(fixed && mergeId && { merge_list_id: Number(mergeId) }),
      ...(fixed && addSelected && { resource_ids: resourceIds }),
    };
    setSaving(true);
    setMessage("");
    setError("");
    try {
      await request(`${url}/${item.id}`, deleting ? { method: "DELETE" } : {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      setSelected(deleting ? undefined : item.id);
      setMessage(deleting ? "已删除名单。" : "已保存更改。");
      setRefresh(n => n + 1);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "名单操作失败，请重试。");
    } finally {
      setSaving(false);
    }
  }

  async function output(copy: boolean) {
    if (!item) return;
    const links = [...new Set(members.map(m => m.group_link.trim()).filter(Boolean))];
    setError("");
    setMessage("");
    try {
      if (copy) {
        await navigator.clipboard.writeText(links.join("\n"));
        setMessage(`已复制全部 ${links.length} 个群链接。`);
      } else {
        await exportLinks(item.id, links.join("\n"));
      }
    } catch (cause) {
      setError(copy ? "复制失败，请尝试导出链接。" : cause instanceof Error ? cause.message : "导出失败，请重试。");
    }
  }

  return (
    <Dialog open={open} onOpenChange={(_, data) => {
      if (data.open) { setOpen(true); setMessage(""); }
      else if (canLeave()) setOpen(false);
    }}>
      <DialogTrigger disableButtonEnhancement><Button>群组名单</Button></DialogTrigger>
      <DialogSurface className="asset-lists-dialog">
        <DialogBody>
          <DialogTitle>群组名单</DialogTitle>
          <DialogContent>
            <div className="asset-lists-content">
              <div className="asset-lists-row">
                <Select aria-label="选择群组名单" value={String(item?.id ?? selected ?? "")}
                  disabled={busy || !lists.length} onChange={(_, data) => {
                    if (canLeave()) { setMessage(""); setSelected(Number(data.value)); }
                  }}>
                  {!lists.length && <option value="">暂无名单</option>}
                  {lists.map(list => <option key={list.id} value={list.id}>{describe(list)}</option>)}
                </Select>
                <Button icon={<ArrowSyncRegular />} disabled={busy} onClick={() => {
                  if (canLeave()) { setSelected(item?.id); setRefresh(n => n + 1); setMessage(""); }
                }}>刷新</Button>
              </div>
              {error && <div role="alert" className="asset-lists-error">{error}</div>}
              {message && <div role="status">{message}</div>}
              {loading && <p>正在读取群组名单…</p>}
              {!loading && !lists.length && !error && <p>打开批量群组信息任务，在逐群结果页保存名单后，可在这里管理。</p>}
              {item && (
                <>
                  <div className="asset-lists-block">
                    <div className="asset-lists-row">
                      <span>{fixed ? "固定名单" : "动态名单"}</span>
                      <Input aria-label="名单名称" value={name} disabled={busy} onChange={(_, data) => setName(data.value)} />
                    </div>
                    <p>{item.source_task_id ? `来源任务 #${item.source_task_id}　` : ""}最近更新 {item.updated_at} UTC</p>
                    {fixed ? (
                      <>
                        <div className="asset-lists-row">
                          <Select aria-label="合并来源名单" value={mergeId} disabled={busy}
                            onChange={(_, data) => setMergeId(data.value)}>
                            <option value="">选择要合并到此名单的群组名单</option>
                            {lists.filter(list => list.id !== item.id).map(list => <option key={list.id} value={list.id}>{describe(list)}</option>)}
                          </Select>
                          <Checkbox label={resourceIds.length ? `加入资源库选中的 ${resourceIds.length} 个群` : "可先在资源库勾选群"}
                            checked={addSelected} disabled={busy || !resourceIds.length}
                            onChange={(_, data) => setAddSelected(!!data.checked)} />
                        </div>
                        {mergeId && <p>只合并来源名单的现有成员，保留原名单。</p>}
                      </>
                    ) : <p>来源任务每轮结束后会用该轮确认成功的群覆盖成员。可修改名称，或将当前成员合并到固定名单。</p>}
                  </div>
                  <div className="asset-lists-row">
                    <Input placeholder="搜索群名、链接或群 ID" aria-label="搜索名单成员" value={search} onChange={(_, data) => setSearch(data.value)} />
                    <Button icon={<CopyRegular />} disabled={!members.length || dirty || busy} onClick={() => output(true)}>复制全部链接</Button>
                    <Button icon={<ArrowDownloadRegular />} disabled={!members.length || dirty || busy} onClick={() => output(false)}>导出链接 TXT</Button>
                  </div>
                  <p>显示 {visible.length} / {members.length} 群{removed.size > 0 && `，待移除 ${removed.size} 群`}{dirty && "。保存更改后可复制或导出。"}</p>
                  <ul className="asset-list-members" aria-label="名单成员">
                    {visible.map(member => (
                      <li key={member.group_link}>
                        <div>
                          <strong><bdi>{member.group_name || member.group_link}</bdi></strong>
                          <p dir="ltr">{member.group_link}{member.tg_chat_id ? ` · ID ${member.tg_chat_id}` : ""}</p>
                        </div>
                        {fixed && <Checkbox label="移除" aria-label={`移除 ${member.group_name || member.group_link}`}
                          checked={removed.has(member.group_link)} disabled={busy} onChange={(_, data) => {
                            const next = new Set(removed);
                            if (data.checked) next.add(member.group_link);
                            else next.delete(member.group_link);
                            setRemoved(next);
                          }} />}
                      </li>
                    ))}
                    {!visible.length && <li>{query ? "没有符合搜索条件的群。" : "当前名单暂无成员。"}</li>}
                  </ul>
                </>
              )}
            </div>
          </DialogContent>
          <DialogActions className="asset-lists-actions">
            <Button icon={<DeleteRegular />} disabled={busy || !item || dirty} onClick={() => update(true)}>删除名单</Button>
            <Button disabled={saving} onClick={() => { if (canLeave()) setOpen(false); }}>关闭</Button>
            <Button appearance="primary" disabled={busy || !dirty || !name.trim()} onClick={() => update(false)}>保存更改</Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}
