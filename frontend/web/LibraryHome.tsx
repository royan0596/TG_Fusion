import { useState } from "react";
import {
  Add24Regular, ArrowRight24Regular, ArrowUpRight24Regular, ChevronLeft24Regular,
  ChevronRight24Regular, DocumentText24Regular, FolderOpen24Regular, People24Regular,
} from "@fluentui/react-icons";
import { useI18n } from "../src/i18n";
import type { HomeProps } from "./Home";
import { uniqueTargets } from "./model";
import { Blank, TaskRows } from "./ui";

export function LibraryHome({ tasks, assets, useAsset, openAsset, openTask, create, addAsset, go }: HomeProps) {
  const { t } = useI18n();
  const [index, setIndex] = useState(0);
  const ordered = assets.filter(a => a.kind === "template").concat(assets.filter(a => a.kind !== "template"));
  const position = index < ordered.length ? index : 0;
  const selected = ordered[position];
  const w = (key: string) => t("web." + key);
  const label = (n: number) => String(n).padStart(2, "0");
  const nav = (step: number) => setIndex((position + step + ordered.length) % ordered.length);
  const Item = selected?.kind === "groups" ? FolderOpen24Regular : selected?.kind === "people" ? People24Regular : DocumentText24Regular;
  return <div className="folio">
    <div className="folio-title">
      <h2>{t("design.library")}</h2>
      <button onClick={addAsset}><Add24Regular aria-hidden />{w("created")}</button>
    </div>
    <div className="folio-shelf">
      {selected ? <section className="folio-page">
        <div className="folio-index">
          <Item aria-hidden />{w("asset." + selected.kind)}
          <span>{label(position + 1)} <i>/</i> {label(ordered.length)}</span>
          <button aria-label={t("design.previous")} disabled={ordered.length === 1} onClick={() => nav(-1)}><ChevronLeft24Regular /></button>
          <button aria-label={t("design.next")} disabled={ordered.length === 1} onClick={() => nav(1)}><ChevronRight24Regular /></button>
        </div>
        <button className="folio-body" aria-live="polite" onClick={() => openAsset(selected.id)}>
          <strong>{selected.name}</strong>
          <span>{selected.kind === "template" ? selected.content : uniqueTargets(selected.content).join("　/　")}</span>
        </button>
        <div className="folio-actions">
          <button className="button primary" data-use-asset onClick={() => useAsset(selected)}>{w("useAsset")}<ArrowRight24Regular aria-hidden /></button>
          <button className="action" onClick={() => openAsset(selected.id)}>{t("design.inspect")}<ArrowUpRight24Regular aria-hidden /></button>
        </div>
      </section> : <section className="folio-page"><Blank text={w("assetHint")}>
        <button className="button primary" onClick={addAsset}>{w("created")}</button>
      </Blank></section>}
      <section className="folio-list">
        <div className="section-title"><h3>{t("design.catalog")}</h3>
          <button className="action" onClick={() => go("assets")}>{w("viewAll")}<ChevronRight24Regular aria-hidden /></button></div>
        {ordered.slice(0, 4).map((item, i) => <button key={item.id} data-asset={item.id} className="folio-entry" aria-pressed={i === position}
          onClick={() => i === position ? openAsset(item.id) : setIndex(i)}>
          <i>{label(i+1)}</i><strong>{item.name}</strong>
          <small>{w("asset." + item.kind)}</small><ArrowUpRight24Regular aria-hidden />
        </button>)}
        <button className="action folio-blank" onClick={create}><Add24Regular aria-hidden />{t("design.blank")}</button>
      </section>
    </div>
    <section className="folio-recents">
      <div className="section-title"><h3>{w("recent")}</h3>
        <button className="action" onClick={() => go("tasks")}>{w("viewAll")}<ChevronRight24Regular aria-hidden /></button></div>
      {tasks.length ? <TaskRows tasks={tasks.slice(0, 3)} open={openTask} /> : <Blank text={w("newDraft")} />}
    </section>
  </div>;
}
