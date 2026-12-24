import { useState } from "react";
import {
  CheckmarkCircle24Regular, ChevronRight24Regular, Compose24Regular, DocumentEdit24Regular,
  DocumentText24Regular, MailRead24Filled, PersonChat24Filled, Sparkle24Filled, TargetArrow24Filled,
} from "@fluentui/react-icons";
import { useI18n } from "../src/i18n";
import type { HomeProps } from "./Home";
import type { Kind } from "./model";
import { Blank, displayTime, InboxEmpty, TaskRows } from "./ui";
import "./inbox-home.css";

export const inboxCopy = {
  "zh-CN": {
    title: "收件箱", waiting: "{{n}} 条消息待处理", filter: "按消息类型筛选待办",
    all: "全部", monitor: "监控", assistant: "AI 审核", direct: "回复", empty: "这类消息已处理完",
    history: "查看已处理消息", drafts: "任务草稿",
  },
  "en-US": {
    title: "Inbox", waiting: "{{n}} pending", filter: "Filter pending messages",
    all: "All", monitor: "Matches", assistant: "AI review", direct: "Replies", empty: "No pending items of this type",
    history: "View resolved messages", drafts: "Task drafts",
  },
};

const categories = ["all", "monitor", "assistant", "direct"] as const;
const symbols: Partial<Record<Kind, typeof MailRead24Filled>> = {
  monitor: TargetArrow24Filled, assistant: Sparkle24Filled, direct: PersonChat24Filled,
};

export function InboxHome({ tasks, pending, messages, assets, demo, create, openMail, openTask, go }: HomeProps) {
  const { t, language } = useI18n();
  const [category, setCategory] = useState<typeof categories[number]>("all");
  const items = pending.filter(item => category === "all" || category === item.kind);
  const done = messages.length - pending.length;
  const drafts = tasks.filter(task => task.status === "draft").length;
  const templates = assets.filter(asset => asset.kind === "template").length;

  return <div className="inbox-home-layout">
    <section className="inbox-home-folder" aria-label={t("inbox.title")}>
      <div className="inbox-home-head">
        <span className="inbox-home-stamp" aria-hidden><MailRead24Filled /><Sparkle24Filled /></span>
        <div>
          <h2>{t("inbox.title")}</h2>
          <p>{pending.length ? t("inbox.waiting", { n: pending.length }) : t(demo ? "web.noPending" : "web.private")}</p>
        </div>
        <button className="inbox-home-compose" onClick={create}><Compose24Regular aria-hidden />{t("web.new")}</button>
      </div>
      <div className="inbox-home-tray">
        <div className="inbox-home-tabs" role="group" aria-label={t("inbox.filter")}>
          {categories.map(key => <button key={key} aria-pressed={category === key} onClick={() => setCategory(key)}>
            {t("inbox." + key)}
          </button>)}
        </div>
        <div aria-live="polite">
          {items.map(item => {
            const Icon = symbols[item.kind] ?? MailRead24Filled;
            return <button className="inbox-home-item" data-mail={item.id} key={item.id} onClick={() => openMail(item.id)}>
              <span aria-hidden className={"inbox-home-icon inbox-home-" + item.kind}><Icon /></span>
              <span className="inbox-home-message">
                <span className="inbox-home-meta">
                  <span>{t("web.mail." + item.id)}</span>
                  <time dateTime={item.at}>{displayTime(item.at, language)}</time>
                </span>
                <strong>{item.title}</strong>
                <span className="inbox-home-snippet">{item.body}</span>
              </span>
            </button>;
          })}
          {!items.length && (!pending.length ? <InboxEmpty demo={demo} /> :
            <div className="inbox-home-empty">
              {t("inbox.empty")}
              <button className="action" onClick={() => setCategory("all")}>{t("web.viewAll")}</button>
            </div>)}
        </div>
        <button className="inbox-home-history" onClick={() => go("inbox", done ? "handled" : "all")}>
          <CheckmarkCircle24Regular aria-hidden />
          {done ? t("inbox.history") + " · " + done : t("web.inbox")}<ChevronRight24Regular aria-hidden />
        </button>
      </div>
    </section>
    <div className="inbox-home-tools">
      <div className="inbox-home-shortcuts">
        <button onClick={() => go("tasks", "draft")}>
          <DocumentEdit24Regular aria-hidden />{t("inbox.drafts")}<strong>{drafts}</strong>
        </button>
        <button onClick={() => go("assets", "template")}>
          <DocumentText24Regular aria-hidden />{t("web.asset.template")}<strong>{templates}</strong>
        </button>
      </div>
      <section className="inbox-home-recent">
        <div className="section-title">
          <h2>{t("web.recent")}</h2>
          <button className="action" onClick={() => go("tasks")}>{t("web.viewAll")}<ChevronRight24Regular aria-hidden /></button>
        </div>
        {tasks.length ? <TaskRows tasks={tasks.slice(0, 5)} open={openTask} /> : <Blank text={t("web.newDraft")} />}
      </section>
    </div>
  </div>;
}
