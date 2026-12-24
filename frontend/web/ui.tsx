import { useEffect, useRef, type ReactNode } from "react";
import {
  BotSparkle24Filled, ChannelAdd24Filled, CheckmarkCircle24Regular, ChevronRight24Regular,
  ClipboardTaskListLtr24Regular, Dismiss24Regular, DocumentText24Filled, MailInbox24Regular,
  Megaphone24Filled, People24Filled, PeopleAdd24Filled, PeopleTeam24Filled, Send24Filled,
  Star24Filled, TargetArrow24Filled,
} from "@fluentui/react-icons";
import { useI18n } from "../src/i18n";
import { isContinuous, kinds, uniqueTargets, type Asset, type Kind, type Draft } from "./model";
import type { Mail, Task } from "./fixtures";

const icons = {
  monitor: TargetArrow24Filled, group: Megaphone24Filled, direct: Send24Filled,
  assistant: BotSparkle24Filled, join: ChannelAdd24Filled, invite: PeopleAdd24Filled,
  groups: PeopleTeam24Filled, people: People24Filled, template: DocumentText24Filled,
};

export function Mark({ kind }: { kind: keyof typeof icons }) {
  const Icon = icons[kind];
  return <span className={"mark " + kind}><Icon aria-hidden /></span>;
}

export function KindGrid({ pinned = [], choose, asset }: {
  pinned?: string[]; choose: (kind: Kind) => void; asset?: Asset;
}) {
  const { t } = useI18n();
  const compatible = (kind: Kind) => {
    if (!asset) return true;
    if (asset.kind === "template") return kind !== "invite" && kind !== "join";
    return (asset.kind === "people") === (kind === "direct" || kind === "invite");
  };
  const ordered = kinds.filter(compatible).sort((a, b) => Number(pinned.includes(b)) - Number(pinned.includes(a)));
  return <div className="kind-grid">
    {ordered.map(kind => <button key={kind} className="kind-tile surface" data-kind={kind} onClick={() => choose(kind)}>
      <Mark kind={kind} />
      <span className="tile-label">
        <strong>{t("web.kind." + kind)}</strong>
        <small>{t("web.hint." + kind)}</small>
      </span>
      {pinned.includes(kind) ? <Star24Filled aria-label={t("web.pinned")} className="favorite" /> : <ChevronRight24Regular aria-hidden className="chevron" />}
    </button>)}
  </div>;
}

export function Sheet({ title, close, children, footer, busy }: {
  title: string; close: () => void; children: ReactNode; footer?: ReactNode; busy?: boolean;
}) {
  const { t } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = dialog.current!;
    d.showModal();
    d.querySelector<HTMLInputElement>("[data-focus]")?.focus();
    return () => d.close();
  }, []);
  return <dialog ref={dialog} className="sheet" aria-labelledby="sheet-heading"
    onCancel={e => { e.preventDefault(); if (!busy) close(); }}
    onClick={e => { if (e.target === dialog.current && !busy) close(); }}>
    <div className="sheet-frame">
      <header><h2 id="sheet-heading">{title}</h2>
        <button className="icon-button" onClick={close} disabled={busy} aria-label={t("web.close")}><Dismiss24Regular /></button>
      </header>
      <div className="sheet-body">{children}</div>
      {footer && <footer>{footer}</footer>}
    </div>
  </dialog>;
}

export function Tabs({ choices, active, onChange }: {
  choices: Record<string, string>; active: string; onChange: (key: string) => void;
}) {
  const { t } = useI18n();
  return <div className="filters">
    {Object.entries(choices).map(([value, key]) =>
      <button key={value} data-filter={value} aria-pressed={active === value} onClick={() => onChange(value)}>
        {t("web." + key)}
      </button>)}
  </div>;
}

export function Blank({ text, children }: { text: string; children?: ReactNode }) {
  return <div className="blank"><ClipboardTaskListLtr24Regular aria-hidden /><p>{text}</p>{children}</div>;
}

export function displayTime(iso: string, language: string, full = false) {
  const date = new Date(iso);
  const simple = !full && date.toDateString() === new Date().toDateString();
  return date.toLocaleString(language, {
    ...(!simple && { month: "short", day: "numeric" }),
    ...(full && { year: "numeric" }),
    ...((full || simple) && { hour: "2-digit", minute: "2-digit", hour12: false }),
  });
}

export function useTaskInfo() {
  const { t, language } = useI18n();
  function targetCount(task: Draft) {
    return t(task.kind === "direct" || task.kind === "invite" ? "web.people" : "web.groups", { n: task.targets.length });
  }
  function progress(task: Task) {
    if (task.status === "draft") return targetCount(task);
    if (task.status === "scheduled") return displayTime(task.startAt, language, true);
    if (isContinuous(task.kind)) {
      return targetCount(task) + " · " + t(task.kind === "monitor" ? "web.hits" : "web.reviewed", { n: task.result ?? 0 });
    }
    return t(task.kind === "join" ? "web.joined" : "web.sent", { done: task.result ?? 0, total: task.targets.length });
  }
  return { targetCount, progress };
}

export function TaskRows({ tasks, open }: { tasks: Task[]; open: (id: string) => void }) {
  const { t, language } = useI18n();
  const { progress } = useTaskInfo();
  return <div className="rows">
    {tasks.map(task => <button className="row task-row" key={task.id} data-task={task.id} onClick={() => open(task.id)}>
      <Mark kind={task.kind} />
      <span className="info">
        <strong>{task.name}</strong>
        <small>{t("web.kind." + task.kind)} · {progress(task)}</small>
      </span>
      <span className="row-meta">
        <span className={"status " + task.status}>{t("web.status." + task.status)}</span>
        <time dateTime={task.updatedAt}>{displayTime(task.updatedAt, language)}</time>
      </span>
      <ChevronRight24Regular aria-hidden className="chevron" />
    </button>)}
  </div>;
}

export function AssetRows({ assets, open }: { assets: Asset[]; open: (id: string) => void }) {
  const { t } = useI18n();
  return <div className="rows">
    {assets.map(item => <button className="row" key={item.id} data-asset={item.id} onClick={() => open(item.id)}>
      <Mark kind={item.kind} />
      <span className="info"><strong>{item.name}</strong>
        <small>{t("web.asset." + item.kind)} · {item.kind === "template" ? item.content
          : t("web." + item.kind, { n: uniqueTargets(item.content).length })}</small>
      </span>
      {item.id.startsWith("example-") && <small>{t("web.demo")}</small>}
      <ChevronRight24Regular aria-hidden className="chevron" />
    </button>)}
  </div>;
}

export function MailRows({ items, handled, open }: { items: Mail[]; handled: string[]; open: (id: string) => void }) {
  const { t, language } = useI18n();
  return <div className="rows">
    {items.map(item => {
      const done = handled.includes(item.id);
      return <button className="row mail-row" key={item.id} data-mail={item.id} onClick={() => open(item.id)}>
        <span className="info">
          <small>{done ? <CheckmarkCircle24Regular aria-hidden /> : <span className={"dot " + item.id} />}
            {t("web.mail." + item.id)}{done && " · " + t("web.handled")}</small>
          <strong>{item.title}</strong>
        </span>
        <time dateTime={item.at}>{displayTime(item.at, language)}</time>
        <ChevronRight24Regular aria-hidden className="chevron" />
      </button>;
    })}
  </div>;
}

export function InboxEmpty({ demo }: { demo: boolean }) {
  const { t } = useI18n();
  return <div className="blank"><MailInbox24Regular aria-hidden /><p>{t(demo ? "web.noPending" : "web.inboxEmpty")}</p></div>;
}

const exampleQuotas: [Kind, number, number, string][] = [
  ["monitor", 124, 300, "groupHours"], ["group", 68, 200, "messages"], ["direct", 15, 100, "messages"],
  ["assistant", 42, 150, "groupHours"], ["join", 3, 20, "times"], ["invite", 8, 50, "members"],
];

export function Billing({ demo }: { demo: boolean }) {
  const { t } = useI18n();
  if (!demo) return <div className="surface"><Blank text={t("web.noBilling")} /></div>;
  return <section className="surface quota">
    <div className="section-title"><h2>{t("web.plan")}</h2><small>{t("web.counts")}</small></div>
    {exampleQuotas.map(([kind, used, total, unit]) =>
      <div className="row" key={kind}><Mark kind={kind} />
        <div className="info">
          <div className="quota-line"><strong>{t("web.kind." + kind)}</strong>
            <span>{used} / {total} {t("web." + unit)}</span></div>
          <progress aria-label={t("web.kind." + kind)} value={used} max={total} />
        </div>
      </div>)}
    <p className="note">{t("web.planDescription")}</p>
  </section>;
}
