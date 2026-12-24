import {
  Add24Regular, ArrowUpRight24Regular, CheckmarkCircle24Regular, Clock24Regular,
  DocumentEdit24Regular, PauseCircle24Regular, Pulse24Regular, Star24Regular,
} from "@fluentui/react-icons";
import { useI18n } from "../src/i18n";
import type { HomeProps } from "./Home";
import type { Task } from "./fixtures";
import { isContinuous } from "./model";
import { Blank, InboxEmpty, KindGrid, MailRows, Mark, displayTime, useTaskInfo } from "./ui";
import "./console-home.css";

export const consoleCopy = {
  "zh-CN": {
    overview: "运行看板", queue: "执行队列", active: "共 {{total}} 个任务，{{n}} 个执行中",
    hits: "命中", replies: "草稿", sent: "已发送", joined: "已加入", idle: "暂时没有执行中的任务。",
  },
  "en-US": {
    overview: "Overview", queue: "Active tasks", active: "{{n}} of {{total}} tasks running",
    hits: "Matches", replies: "Drafts", sent: "Sent", joined: "Joined", idle: "No tasks are running.",
  },
};

const states = [
  ["scheduled", Clock24Regular], ["paused", PauseCircle24Regular],
  ["completed", CheckmarkCircle24Regular], ["draft", DocumentEdit24Regular],
] as const;

// This dial shows the share of tasks currently running, not their completion.
function Dial({ n, total, click }: { n: number; total: number; click: () => void }) {
  const { t } = useI18n();
  const ratio = total ? n / total : 0;
  return <button className="console-dial" aria-label={t("console.active", { n, total })} onClick={click}>
    <svg aria-hidden viewBox="0 0 200 174" fill="none">
      <g transform="rotate(135 100 100)">
        <circle cx="100" cy="100" r="73" pathLength="100" stroke="var(--line)" strokeWidth="9" strokeDasharray="75 100" />
        <circle cx="100" cy="100" r="73" pathLength="100" stroke="currentColor" strokeWidth="9" strokeDasharray={ratio * 75 + " 100"} />
        {Array.from({ length: 61 }, (_, i) =>
          <path key={i} d={i % 5 ? "M185 100h6" : "M184 100h13"} strokeWidth={i % 5 ? 1.5 : 2.5}
            stroke={i / 60 <= ratio && n ? "currentColor" : "var(--muted)"} transform={"rotate(" + (4.5 * i) + " 100 100)"} />)}
        {n > 0 && <circle cx="173" cy="100" r="6" fill="currentColor" stroke="var(--surface)" strokeWidth="2"
          transform={"rotate(" + (ratio * 270) + " 100 100)"} />}
      </g>
    </svg>
    <span><strong>{n}</strong> / {total}<small>{t("web.status.running")}</small></span>
  </button>;
}

function Run({ task, open }: { task: Task; open: (id: string) => void }) {
  const { t, language } = useI18n();
  const { targetCount } = useTaskInfo();
  const n = task.targets.length;
  const sent = task.result ?? 0;
  const failed = task.failed ?? 0;
  const continuous = isContinuous(task.kind);
  const metric = { monitor: "hits", assistant: "replies", join: "joined", invite: "joined", group: "sent", direct: "sent" };
  return <button className="console-run" data-task={task.id} onClick={() => open(task.id)}>
    <span className="console-run-name"><Mark kind={task.kind} /><strong>{task.name}</strong>
      <time dateTime={task.updatedAt}>{displayTime(task.updatedAt, language)}</time></span>
    <span className="console-result">
      <span><b>{sent}</b>{!continuous && " / " + n} {t("console." + metric[task.kind])}</span>
      <small>{continuous
        ? targetCount(task) + " · " + t("web.hours", { n: task.hours })
        : t("web.failed", { n: failed }) + " · " + t("web.queued", { n: n - sent - failed })}</small>
    </span>
    {!continuous && n > 0 && <span className="console-bar" aria-hidden style={{ maskSize: 100 / Math.min(40, n) + "% 100%" }}>
      <span style={{ width: 100 * sent / n + "%" }} />
      <span style={{ width: 100 * failed / n + "%" }} />
    </span>}
  </button>;
}

export function ConsoleHome({ tasks, pending, pinned, demo, go, openTask, openMail, choose, favorites, create }: HomeProps) {
  const { t } = useI18n();
  const running = tasks.filter(task => task.status === "running");
  return <div className="console-home"><div className="console-board">
    <section className="console-summary">
      <header><h2><Pulse24Regular aria-hidden />{t("console.overview")}</h2>
        <button className="console-new" onClick={create}><Add24Regular aria-hidden />{t("web.new")}</button>
      </header>
      <div className="console-summary-body">
        <Dial n={running.length} total={tasks.length} click={() => go("tasks", "running")} />
        <div className="console-states">
          {states.map(([state, Icon]) => <button key={state} onClick={() => go("tasks", state)}>
            <Icon aria-hidden />{t("web.status." + state)}<b>{tasks.filter(task => task.status === state).length}</b>
          </button>)}
        </div>
      </div>
    </section>
    <section className="console-active">
      <header><h2>{t("console.queue")}</h2>
        <button onClick={() => go("tasks")}>{t("web.tasks")}<ArrowUpRight24Regular aria-hidden /></button></header>
      {running.length ? running.slice(0, 2).map(task => <Run key={task.id} task={task} open={openTask} />)
        : <Blank text={t(tasks.length ? "console.idle" : "web.newDraft")} />}
    </section>
    <section className="console-mail">
      <header><h2>{t("web.pending")}<b>{pending.length}</b></h2>
        <button onClick={() => go("inbox")}>{t("web.viewAll")}<ArrowUpRight24Regular aria-hidden /></button></header>
      {pending.length ? <MailRows items={pending.slice(0, 3)} handled={[]} open={openMail} /> : <InboxEmpty demo={demo} />}
    </section>
    <section className="console-launch">
      <header><h2>{t("web.quick")}</h2>
        <button onClick={favorites}><Star24Regular aria-hidden />{t("web.favorites")}</button></header>
      <KindGrid choose={choose} pinned={pinned} />
    </section>
  </div></div>;
}
