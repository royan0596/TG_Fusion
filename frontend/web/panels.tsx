import { useEffect, useState, type FormEvent } from "react";
import { Checkmark24Regular, Delete24Regular, Search24Regular, Star24Filled, Star24Regular } from "@fluentui/react-icons";
import { useI18n } from "../src/i18n";
import { kinds, uniqueTargets, isContinuous, recordId, type Asset } from "./model";
import type { Task } from "./fixtures";
import { AssetRows, Blank, displayTime, Mark, Sheet, TaskRows, useTaskInfo } from "./ui";

type PanelProps = { close: () => void; busy: boolean; error: string };

export function TaskDetail({ task, edit, remove, ...props }: PanelProps & {
  task: Task; edit: (copy: boolean) => void; remove: () => void;
}) {
  const { t, language } = useI18n();
  const { progress, targetCount } = useTaskInfo();
  const draft = task.status === "draft";
  const batch = !isContinuous(task.kind) && !draft && task.status !== "scheduled";
  return <Sheet title={t("web.taskDetails")} {...props} footer={<>
    {draft && <button className="icon-button error-text" disabled={props.busy} aria-label={t("web.remove")} onClick={remove}><Delete24Regular /></button>}
    {draft && <button className="button" disabled={props.busy} onClick={() => edit(true)}>{t("web.copyEdit")}</button>}
    <button className="button primary" disabled={props.busy} onClick={() => edit(!draft)}>
      {t(draft ? "web.edit" : "web.copyEdit")}</button>
  </>}>
    <div className="detail-title"><Mark kind={task.kind} />
      <div><small>{t("web.kind." + task.kind)} · {t("web.status." + task.status)}</small><h3>{task.name}</h3></div>
    </div>
    {!draft && <div className="note">
      <strong>{progress(task)}</strong>
      {batch && <>
        <progress aria-label={progress(task)} max={task.targets.length} value={(task.result ?? 0) + (task.failed ?? 0)} />
        {t("web.failed", { n: task.failed ?? 0 })} · {t("web.queued", { n: task.targets.length - (task.result ?? 0) - (task.failed ?? 0) })}
      </>}
    </div>}
    <dl className="details">
      <dt>{t("web.when")}</dt><dd>{task.startAt ? displayTime(task.startAt, language, true) : t("web.now")}</dd>
      {isContinuous(task.kind) && <><dt>{t("web.duration")}</dt><dd>{t("web.hours", { n: task.hours })}</dd></>}
      {task.kind === "assistant" && <><dt>{t("wizard.budget")}</dt><dd>{task.budget}</dd></>}
      {task.destination && <><dt>{t("wizard.destination")}</dt><dd>{task.destination}</dd></>}
      <dt>{t("web.targets")}</dt>
      <dd><details><summary>{targetCount(task)}</summary><p className="verbatim">{task.targets.join("\n")}</p></details></dd>
      <dt>{t("web.updated")}</dt><dd>{displayTime(task.updatedAt, language, true)}</dd>
    </dl>
    {task.content && <><h3>{t("wizard.content." + task.kind)}</h3><p className="verbatim">{task.content}</p></>}
    <p className="muted">{t(draft ? "web.note" : "web.readOnly")}</p>
    {props.error && <p role="alert" className="error-text">{props.error}</p>}
  </Sheet>;
}

export function AssetEditor({ source, save, guard, ...props }: PanelProps & {
  source?: Asset; save: (item: Asset) => void; guard: { current: (() => boolean) | null };
}) {
  const { t } = useI18n();
  const [kind, setKind] = useState<Asset["kind"]>(source?.kind ?? "groups");
  const [name, setName] = useState(source?.name ?? "");
  const [body, setBody] = useState(source?.content ?? "");
  const [invalid, setInvalid] = useState(false);
  const dirty = name !== (source?.name ?? "") || body !== (source?.content ?? "") || kind !== (source?.kind ?? "groups");
  useEffect(() => {
    guard.current = () => dirty && !window.confirm(t("wizard.discard"));
    return () => { guard.current = null; };
  }, [dirty, t, guard]);
  const lines = uniqueTargets(body);
  function submit(event: FormEvent) {
    event.preventDefault();
    const content = kind === "template" ? body.trim() : lines.join("\n");
    if (!name.trim() || !content || (kind !== "template" && (lines.length > 200 || lines.some(line => line.length > 200)))) {
      setInvalid(true);
      return;
    }
    save({
      name: name.trim(), kind, content, updatedAt: new Date().toISOString(),
      id: source && !source.id.startsWith("example-") ? source.id : recordId(),
    });
  }
  return <Sheet {...props} close={() => { if (!guard.current?.()) props.close(); }}
    title={t(!source ? "web.created" : source.id.startsWith("example-") ? "web.copyEdit" : "web.edit")}
    footer={<button className="button primary" form="asset-editor" disabled={props.busy}>{t("web.save")}</button>}>
    <form id="asset-editor" onSubmit={submit} onInput={() => setInvalid(false)}>
      <label>{t("web.assetKind")}<select className="field" value={kind} onChange={e => setKind(e.target.value as Asset["kind"])}>
        {["groups", "people", "template"].map(k => <option key={k} value={k}>{t("web.asset." + k)}</option>)}
      </select></label>
      <label>{t("web.assetName")}<input className="field" required maxLength={80} value={name} onChange={e => setName(e.target.value)} /></label>
      <label>{t(kind === "template" ? "web.assetContent" : "web.targets")}
        <textarea className="field" rows={7} required maxLength={8000} value={body}
          placeholder={kind === "template" ? "" : t("wizard.lines")} onChange={e => setBody(e.target.value)} /></label>
      {kind !== "template" && <small>{t("wizard.count", { n: lines.length })}</small>}
      {(invalid || props.error) && <p className="error-text" role="alert">{invalid ? t("web.validAsset") : props.error}</p>}
    </form>
  </Sheet>;
}

export function AssetDetail({ asset, edit, remove, use, ...props }: PanelProps & {
  asset: Asset; edit: () => void; remove: () => void; use: () => void;
}) {
  const { t } = useI18n();
  const sample = asset.id.startsWith("example-");
  return <Sheet {...props} title={t("web.assetTitle")} footer={<>
    {!sample && <button className="icon-button error-text" disabled={props.busy} aria-label={t("web.remove")} onClick={remove}><Delete24Regular /></button>}
    <button className="button" disabled={props.busy} onClick={edit}>{t(sample ? "web.copyEdit" : "web.edit")}</button>
    <button className="button primary" disabled={props.busy} onClick={use}>{t("web.useAsset")}</button>
  </>}>
    <div className="detail-title"><Mark kind={asset.kind} /><div>
      <small>{t("web.asset." + asset.kind)}</small><h3>{asset.name}</h3></div></div>
    <p className="verbatim">{asset.content}</p>
    {props.error && <p role="alert" className="error-text">{props.error}</p>}
  </Sheet>;
}

export function Search({ tasks, assets, showTask, showAsset, close }: {
  tasks: Task[]; assets: Asset[]; showTask: (id: string) => void; showAsset: (id: string) => void; close: () => void;
}) {
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  const key = query.trim().toLocaleLowerCase();
  const foundTasks = tasks.filter(x => (x.name + " " + t("web.kind." + x.kind)).toLocaleLowerCase().includes(key));
  const foundAssets = assets.filter(x => (x.name + " " + x.content).toLocaleLowerCase().includes(key));
  return <Sheet title={t("web.find")} close={close}>
    <label className="search-field"><Search24Regular aria-hidden />
      <input data-focus type="search" aria-label={t("web.search")} placeholder={t("web.search")} value={query} onChange={e => setQuery(e.target.value)} /></label>
    {foundTasks.length > 0 && <><h3>{t("web.tasks")}</h3><TaskRows tasks={foundTasks} open={showTask} /></>}
    {foundAssets.length > 0 && <><h3>{t("web.assets")}</h3><AssetRows assets={foundAssets} open={showAsset} /></>}
    {!foundAssets.length && !foundTasks.length && <Blank text={t("web.noResult")} />}
  </Sheet>;
}

export function Favorites({ pinned, toggle, close }: { pinned: string[]; toggle: (id: string) => void; close: () => void }) {
  const { t } = useI18n();
  return <Sheet title={t("web.favorites")} close={close}
    footer={<button className="button primary" onClick={close}><Checkmark24Regular />{t("web.done")}</button>}>
    <p className="muted">{t("web.pick")}</p>
    <div className="rows">{kinds.map(kind =>
      <button className="row" key={kind} aria-pressed={pinned.includes(kind)} onClick={() => toggle(kind)}>
        <Mark kind={kind} /><strong className="info">{t("web.kind." + kind)}</strong>
        {pinned.includes(kind) ? <Star24Filled className="favorite" /> : <Star24Regular className="muted" />}
      </button>)}</div>
  </Sheet>;
}
