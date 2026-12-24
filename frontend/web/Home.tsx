import { useState } from "react";
import { Add24Regular, ChevronRight24Regular, Star24Regular } from "@fluentui/react-icons";
import { useI18n } from "../src/i18n";
import type { Asset, Kind } from "./model";
import type { Mail, Task } from "./fixtures";
import { Blank, InboxEmpty, KindGrid, MailRows, TaskRows } from "./ui";

export const pages = ["home", "tasks", "assets", "inbox", "billing"] as const;
export type Page = typeof pages[number];
export type HomeProps = {
  tasks: Task[]; pending: Mail[]; pinned: string[]; demo: boolean;
  go: (page: Page, filter?: string) => void; openTask: (id: string) => void;
  openMail: (id: string) => void; choose: (kind: Kind) => void; favorites: () => void;
  messages: Mail[]; handled: string[]; create: () => void; assets: Asset[];
  openAsset: (id: string) => void; useAsset: (asset: Asset) => void; addAsset: () => void;
};

// Overlapping ridgelines and tree silhouettes use the selected palette.
function Landscape() {
  return <svg className="forest-view" viewBox="0 0 720 208" aria-hidden preserveAspectRatio="xMaxYMid slice">
    <defs>
      <linearGradient id="mist">
        <stop stopColor="var(--hero)" />
        <stop offset=".53" stopColor="var(--hero)" stopOpacity=".25" />
        <stop offset="1" stopColor="var(--hero)" stopOpacity="0" />
      </linearGradient>
      <linearGradient id="sky" x2="0" y2="1">
        <stop stopColor="var(--ridge)" /><stop offset="0.78" stopColor="var(--sun)" />
      </linearGradient>
      <path id="fir" d="M0 0l-4 13 2-1-5 10 3-1-6 11 4-1-7 12 5-1-7 12h13v6h4v-6h13L8 42l5 1-7-12 4 1-6-11 3 1-5-10 2 1Z"/>
    </defs>
    <path fill="url(#sky)" d="M0 0h720v208H0z" />
    <circle cx="564" cy="73" r="38" fill="var(--sun)" />
    <circle cx="564" cy="73" r="46" fill="none" stroke="var(--sun)" opacity=".5"/>
    <path fill="var(--ridge)" opacity=".64" d="M70 147L358 78l34 18 56-30 17 5 32 24 39 13 41 2 16-15 34-10 31-24 15 3 47-31V208H70z" />
    <path fill="var(--ridge)" d="M90 160L280 98l81-2 29 8 54-8 43 18 49 4 40 19 144-63v134H90Z"/>
    <path fill="var(--hero)" opacity=".36" d="M0 150Q233 57 356 117T611 108L720 65v143H0Z"/>
    <path fill="var(--hero)" opacity=".72" d="M0 120Q295 93 457 165Q581 143 607 122T720 84V208H0Z"/>
    <g fill="var(--hero)" opacity=".72">
      {Array.from({ length: 55 }, (_, i) => {
        const x = 487 + i * 4.6, size = .15 + (Math.cos(4.3 * i) + 1) * (.1 + i * .002);
        return <use key={i} href="#fir" transform={"translate(" + x + " " + (170 - i * 1.55 - size * 55) + ") scale(" + size + ")"} />;
      })}
    </g>
    <path fill="var(--hero)" d="M0 130Q220 102 384 162T631 153Q690 123 720 118v90H0Z"/>
    <g fill="var(--hero)">
      {[[600,132,.8],[623,139,.56],[650,92,1.28],[674,110,.9],[696,55,1.78],[713,102,.92],[357,127,.55],[372,100,1.14],[393,126,.82]].map(([x,y,s]) =>
        <use key={x} href="#fir" transform={"translate(" + x + " " + y + ") scale(" + s + ")"} />)}
    </g>
    <path d="M460 44q8-2 13 4 2-7 12-10M494 61q5-2 9 2 1-5 7-7" stroke="var(--hero)" strokeWidth="2.2" fill="none" strokeLinecap="round" />
    <path fill="url(#mist)" d="M0 0h720v208H0z"/>
  </svg>;
}

export function Home({ tasks, pending, pinned, demo, go, openTask, openMail, choose, favorites, create }: HomeProps) {
  const { t, language } = useI18n();
  const [inbox, setInbox] = useState(false);
  const metrics = [
    { label: "status.running", n: tasks.filter(x => x.status === "running").length, click: () => go("tasks", "running") },
    { label: "pending", n: pending.length, click: () => go("inbox", "pending") },
    { label: "draftBox", n: tasks.filter(x => x.status === "draft").length, click: () => go("tasks", "draft") },
  ];
  return <div className="forest">
    <section className="forest-banner">
      <div className="forest-scene">
        <Landscape />
        <div className="forest-copy">
          <span>{new Date().toLocaleDateString(language, { weekday: "long", month: "long", day: "numeric" })}</span>
          <h2>{t("design.today")}</h2>
          <button onClick={create}><Add24Regular aria-hidden />{t("web.new")}</button>
        </div>
      </div>
      <div className="forest-metrics">
        {metrics.map(item => <button key={item.label} onClick={item.click}>
          <strong>{item.n}</strong><span>{t("web." + item.label)}<ChevronRight24Regular aria-hidden /></span>
        </button>)}
      </div>
    </section>
    <section className="forest-actions">
      <div className="section-title"><h2>{t("web.quick")}</h2>
        <button className="action" onClick={favorites}><Star24Regular aria-hidden />{t("web.favorites")}</button>
      </div>
      <KindGrid pinned={pinned} choose={choose} />
    </section>
    <section className="forest-list surface home-list">
      <div className="section-title">
        <div className="forest-tabs">{[false, true].map(m => <button key={String(m)} onClick={() => setInbox(m)} aria-pressed={m === inbox}>
          {t(m ? "web.pending" : "web.recent")}{m && <b className="count">{pending.length}</b>}
        </button>)}</div>
        <button className="action" onClick={() => inbox ? go("inbox", "pending") : go("tasks")}>
          {t("web.viewAll")}<ChevronRight24Regular aria-hidden /></button>
      </div>
      {inbox
        ? pending.length ? <MailRows items={pending} open={openMail} handled={[]} /> : <InboxEmpty demo={demo} />
        : tasks.length ? <TaskRows tasks={tasks.slice(0, 4)} open={openTask} /> : <Blank text={t("web.newDraft")} />}
    </section>
  </div>;
}
