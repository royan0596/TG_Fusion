import { useState } from "react";
import {
  Add24Regular, ArrowRight24Regular, CalendarEmpty24Regular, Checkmark24Regular,
  ChevronLeft24Regular, ChevronRight24Regular, Star24Regular,
} from "@fluentui/react-icons";
import { useI18n } from "../src/i18n";
import type { HomeProps } from "./Home";
import { kinds } from "./model";
import { MailRows, Mark, useTaskInfo } from "./ui";
import "./agenda.css";

export const agendaCopy = {
  "zh-CN": {
    today: "今天", prev: "上一周", next: "下一周", todayList: "今日安排", dayList: "当日安排",
    empty: "这一天还没有安排", hasItems: "有任务", ongoing: "跨日", saved: "保存于 {{time}}",
    favorites: "常用任务", reminders: "待办清单",
  },
  "en-US": {
    today: "Today", prev: "Previous week", next: "Next week", todayList: "Today’s agenda", dayList: "Day plan",
    empty: "Nothing planned for this day", hasItems: "Tasks on this date", ongoing: "Ongoing", saved: "Saved at {{time}}",
    favorites: "Shortcuts", reminders: "To-do list",
  },
};

// Keep the week in local calendar days, including when the UTC offset changes.
function day(date: Date, offset = 0) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + offset);
}

export function Agenda({ tasks, pending, pinned, demo, go, openTask, openMail, create, choose, favorites }: HomeProps) {
  const { t, language } = useI18n();
  const { progress, targetCount } = useTaskInfo();
  const today = day(new Date());
  const [picked, setPicked] = useState<Date | null>(null);
  const selected = picked ?? today;
  const monday = day(selected, -((selected.getDay() + 6) % 7));
  const items = tasks.map(task => ({ task, at: new Date(task.startAt || task.updatedAt) }))
    .sort((a, b) => +a.at - +b.at);
  const onDate = (date: Date) => {
    const end = day(date, 1);
    return items.filter(({ task, at }) =>
      (at >= date && at < end) || (task.status === "running" && at < date && +date === +today));
  };
  const events = onDate(selected);
  const quick = [...kinds].sort((a, b) => Number(pinned.includes(b)) - Number(pinned.includes(a))).slice(0, 3);
  const clock = new Intl.DateTimeFormat(language, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const drafts = tasks.filter(item => item.status === "draft").length;

  return <div className="agenda-layout">
    <div className="agenda-notebook">
      <section className="agenda-paper">
        <header className="agenda-cover">
          <div className="agenda-binding" aria-hidden>{Array.from({ length: 8 }, (_, n) => <i key={n} />)}</div>
          <h2 className="agenda-date" aria-live="polite">
            <span>{selected.getDate()}</span>
            <span>{selected.toLocaleDateString(language, { weekday: "long" })}
              <small>{selected.toLocaleDateString(language, { year: "numeric", month: "short" })}</small>
            </span>
          </h2>
          <div className="agenda-controls">
            <button data-week="prev" aria-label={t("agenda.prev")} onClick={() => setPicked(day(selected, -7))}><ChevronLeft24Regular /></button>
            <button data-week="today" onClick={() => setPicked(null)}>{t("agenda.today")}</button>
            <button data-week="next" aria-label={t("agenda.next")} onClick={() => setPicked(day(selected, 7))}><ChevronRight24Regular /></button>
          </div>
        </header>
        <div className="agenda-week">
          {Array.from({ length: 7 }, (_, index) => {
            const date = day(monday, index);
            const hasItems = onDate(date).length > 0;
            return <button key={+date} data-day={date.getDate()} aria-pressed={+date === +selected}
              aria-current={+date === +today ? "date" : undefined} onClick={() => setPicked(date)}
              aria-label={date.toLocaleDateString(language, { dateStyle: "full" }) + (hasItems ? " · " + t("agenda.hasItems") : "")}>
              {date.toLocaleDateString(language, { weekday: language === "zh-CN" ? "narrow" : "short" })}
              <span>{date.getDate()}</span>
              <i className={hasItems ? "agenda-busy" : undefined} />
            </button>;
          })}
        </div>
        <div className="agenda-main">
          <div className="agenda-heading">
            <h2>{t(+today === +selected ? "agenda.todayList" : "agenda.dayList")} <b>{events.length}</b></h2>
            <button data-agenda-create className="agenda-new" onClick={create}>
              <Add24Regular aria-hidden />{t("web.new")}
            </button>
          </div>
          {events.length ? <div className="agenda-timeline">
            {events.map(({ task, at }) => {
              const hour = clock.format(at);
              const detail = task.status === "scheduled" ? targetCount(task) : progress(task);
              return <button key={task.id} className="agenda-entry" data-task={task.id}
                data-status={task.status} onClick={() => openTask(task.id)}>
                <time dateTime={at.toISOString()}>{at < selected ? t("agenda.ongoing") : hour}</time>
                <span className="agenda-knot" aria-hidden>{task.status === "completed" && <Checkmark24Regular />}</span>
                <span className="agenda-record">
                  <strong>{task.name}</strong>
                  <span>{t("web.status." + task.status)}</span>
                  <small>{t("web.kind." + task.kind)} · {detail}
                    {!task.startAt && " · " + t("agenda.saved", { time: hour })}</small>
                </span>
              </button>;
            })}
          </div> : <div className="agenda-empty"><CalendarEmpty24Regular aria-hidden />{t("agenda.empty")}</div>}
          <div className="agenda-footer">
            <button onClick={() => go("tasks", "draft")}>{t("web.draftBox")} · {drafts}</button>
            <button onClick={() => go("tasks")}>{t("web.tasks")} <ArrowRight24Regular aria-hidden /></button>
          </div>
        </div>
      </section>
      <div className="agenda-tools">
        <section className="agenda-memo">
          <div className="agenda-heading">
            <h2>{t("agenda.reminders")} <b>{pending.length}</b></h2>
            <button onClick={() => go("inbox")}>{t("web.viewAll")} <ChevronRight24Regular aria-hidden /></button>
          </div>
          {pending.length ? <MailRows items={pending} handled={[]} open={openMail} /> :
            <p>{t(demo ? "web.noPending" : "web.inboxEmpty")}</p>}
        </section>
        <section className="agenda-shortcuts">
          <div className="agenda-heading">
            <h2>{t("agenda.favorites")}</h2>
            <button onClick={favorites}><Star24Regular aria-hidden />{t("web.favorites")}</button>
          </div>
          {quick.map(kind => <button key={kind} data-kind={kind} onClick={() => choose(kind)}>
            <Mark kind={kind} /><strong>{t("web.kind." + kind)}</strong><Add24Regular aria-hidden />
          </button>)}
        </section>
      </div>
    </div>
  </div>;
}
