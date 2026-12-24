import { useState } from "react";
import { Add24Regular, ArrowUpRight24Regular, ChatMultiple24Regular, Clock24Regular } from "@fluentui/react-icons";
import { useI18n } from "../src/i18n";
import type { HomeProps } from "./Home";
import type { Task } from "./fixtures";
import { isContinuous } from "./model";
import { Blank, Mark, displayTime, useTaskInfo } from "./ui";

const lanes = ["ready", "doing", "done"] as const;
type Lane = typeof lanes[number];
const lane: Record<Task["status"], Lane> = {
  running: "doing", paused: "doing", completed: "done", scheduled: "ready", draft: "ready",
};

function BoardCard({ item, open }: { item: Task; open: () => void }) {
  const { t, language } = useI18n();
  const { progress, targetCount } = useTaskInfo();
  const live = item.status === "running";
  const at = item.status === "scheduled" ? item.startAt : item.updatedAt;
  return <button className={"board-card " + (live ? "is-live" : "")} onClick={open} data-task={item.id}>
    <span className="board-kind"><Mark kind={item.kind} />{t("web.kind." + item.kind)}
      <span className={"status " + item.status}>{t("web.status." + item.status)}</span></span>
    <strong>{item.name}</strong>
    {item.content && <span className="board-excerpt">{item.content}</span>}
    {!isContinuous(item.kind) && live && <progress aria-label={progress(item)} value={item.result ?? 0} max={item.targets.length} />}
    <span className="board-stats">
      <span>{item.status === "scheduled" ? targetCount(item) : progress(item)}</span>
      <time dateTime={at}><Clock24Regular aria-hidden />{displayTime(at, language)}</time>
    </span>
  </button>;
}

export function BoardHome({ tasks, pending, openTask, go, create }: HomeProps) {
  const { t } = useI18n();
  const [active, setActive] = useState<Lane>(tasks.some(task => lane[task.status] === "doing")
    ? "doing" : tasks.length > 0 && tasks.every(task => task.status === "completed") ? "done" : "ready");
  const [paused, setPaused] = useState(false);
  const groups = lanes.map(key => ({ key, items: tasks.filter(task => lane[task.status] === key) }));
  const nPaused = tasks.filter(item => item.status === "paused").length;
  return <div className="board">
    <div className="board-header">
      <h2>{t("design.board")} <span>{tasks.length}</span></h2>
      <button className="button primary" data-board-create onClick={create}><Add24Regular aria-hidden />{t("web.new")}</button>
    </div>
    <div className="board-tools">
      <button onClick={() => go("inbox", "pending")}><ChatMultiple24Regular aria-hidden />{t("web.pending")} · {pending.length}</button>
      <button onClick={() => go("tasks")}>{t("web.viewAll")}<ArrowUpRight24Regular aria-hidden /></button>
    </div>
    <div className="board-switch">
      {groups.map(({key,items}) => <button key={key} data-lane={key} aria-pressed={active === key} onClick={() => setActive(key)}>
        {t("design." + key)}<b>{items.length}</b>
      </button>)}
    </div>
    <div className="board-lanes">
      {groups.map(({key,items}) => <section key={key} className={"board-lane " + (active === key ? "is-active" : "")}>
        <h3><i />{t("design." + key)}<b>{items.length}</b></h3>
        {key === "doing" && nPaused > 0 && <button className="board-alert" aria-pressed={paused} onClick={() => setPaused(!paused)}>
          {t("design.paused", { n: nPaused })}<span>{t(paused ? "web.viewAll" : "design.onlyPaused")}</span>
        </button>}
        {items.filter(x => !paused || key !== "doing" || x.status === "paused").map(item =>
          <BoardCard key={item.id} item={item} open={() => openTask(item.id)} />)}
        {!items.length && <Blank text={t("web.empty")} />}
        {key === "ready" && <button className="board-add" onClick={create}><Add24Regular aria-hidden />{t("design.add")}</button>}
      </section>)}
    </div>
  </div>;
}
