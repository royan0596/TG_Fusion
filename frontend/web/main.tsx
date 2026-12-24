import "./styles.css";
import "./themes.css";
import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Add24Regular, ChatMultiple24Regular, CheckmarkCircle24Regular, ChevronRight24Regular, ClipboardTaskListLtr24Regular,
  FolderOpen24Regular, Grid24Regular, Info24Regular, Search24Regular, Translate24Regular, Wallet24Regular,
} from "@fluentui/react-icons";
import { I18nProvider, useI18n } from "../src/i18n";
import { ErrorBoundary } from "../src/error-boundary";
import { webCopy } from "./copy";
import { DesignHome, DesignPicker, Gallery, SwitchDesign, designCopy, inGallery, logo, thumbnail } from "./design";
import { blankDraft, uniqueTargets, withRecord, type Asset, type Draft, type Kind, type Workspace } from "./model";
import { samples, type Task } from "./fixtures";
import { preview, temporary, useWorkspace } from "./workspace";
import { PhonePreview } from "./PhonePreview";
import { pages, type Page } from "./Home";
import "./layouts.css";
import "./gallery.css";
import { AssetDetail, AssetEditor, Favorites, Search, TaskDetail } from "./panels";
import { AssetRows, Billing, Blank, InboxEmpty, KindGrid, MailRows, Sheet, Tabs, TaskRows } from "./ui";
import { Wizard } from "./Wizard";

const navigation = { home: Grid24Regular, tasks: ClipboardTaskListLtr24Regular, assets: FolderOpen24Regular,
  inbox: ChatMultiple24Regular, billing: Wallet24Regular };

const filters = {
  tasks: { all: "status.all", draft: "status.draft", running: "status.running", scheduled: "status.scheduled", paused: "status.paused", completed: "status.completed" },
  assets: { all: "status.all", groups: "asset.groups", people: "asset.people", template: "asset.template" },
  inbox: { all: "status.all", pending: "pending", handled: "handled" },
};
type Panel =
  | { type: "search" | "favorite" | "about" | "design" }
  | { type: "choose" | "editor"; asset?: Asset }
  | { type: "task" | "mail" | "asset"; id: string }
  | { type: "wizard"; draft: Draft };

function activePage() {
  return pages.find(p => location.hash === "#" + p) ?? "home";
}

function usePreference(key: string) {
  const name = "starcore.web." + key;
  const [items, setItems] = useState<string[]>(() => {
    try {
      const stored = JSON.parse(localStorage.getItem(name) ?? "[]");
      return Array.isArray(stored) ? stored : [];
    } catch { return []; }
  });
  return [items, (id: string) => {
    const next = items.includes(id) ? items.filter(x => x !== id) : [...items, id];
    setItems(next);
    try { localStorage.setItem(name, JSON.stringify(next)); } catch { /* Preference is still valid for this tab. */ }
  }] as const;
}

function WorkspaceApp() {
  const { t, language, setLanguage } = useI18n();
  const { space, error, busy, update, clearError } = useWorkspace();
  const [page, setPage] = useState<Page>(activePage);
  const [filter, setFilter] = useState("all");
  const [panel, setPanel] = useState<Panel | null>(null);
  const guard = useRef<(() => boolean) | null>(null);
  const [pinned, togglePin] = usePreference("favorites");
  const [handled, toggleMail] = usePreference("demo-handled");
  const [notice, setNotice] = useState("");
  const [now] = useState(Date.now);
  const errorText = error ? t("web." + error) : "";
  const w = (key: string) => t("web." + key);

  useEffect(() => {
    document.title = w(page) + " · " + w("brand");
  }, [page, t]);
  useEffect(() => {
    const timer = window.setTimeout(() => setNotice(""), 2400);
    return () => clearTimeout(timer);
  }, [notice]);
  useEffect(() => {
    // Use the same history entry for all sheets. No draft data goes in the URL or history.
    function back() {
      if (panel && (busy || guard.current?.())) {
        history.pushState({ overlay: true }, "");
        return;
      }
      setPanel(null);
      clearError();
      if (activePage() !== page) {
        setPage(activePage());
        setFilter("all");
      }
    }
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, [page, panel, busy, t]);

  function go(next: Page, status = "all") {
    if (busy) return;
    if (panel || next !== page) {
      history[panel ? "replaceState" : "pushState"](null, "", "#" + next);
    }
    setPage(next);
    setFilter(status);
    setPanel(null);
    clearError();
    window.scrollTo(0, 0);
  }

  function show(next: Panel) {
    if (!panel) history.pushState({ overlay: true }, "");
    clearError();
    setPanel(next);
    if (next.type === "wizard") window.scrollTo(0, 0);
  }

  function close() {
    if (history.state?.overlay) history.back();
    setPanel(null);
    clearError();
  }

  function choose(kind: Kind, item?: Asset) {
    const draft = blankDraft(kind);
    if (item?.kind === "template") draft.content = item.content;
    else if (item) draft.targets = uniqueTargets(item.content);
    show({ type: "wizard", draft });
  }

  const openTask = (id: string) => show({ type: "task", id });
  const openAsset = (id: string) => show({ type: "asset", id });
  const openMail = (id: string) => show({ type: "mail", id });
  async function commit(data: Workspace, dest: Page, message: string) {
    if (busy || !(await update(data))) return;
    setNotice(w(message));
    go(dest);
  }

  if (!space) return <main className="loading" role="status">{errorText || w("loading")}
    {error && <button className="button" onClick={() => void update()} disabled={busy}>{w("retry")}</button>}</main>;

  const example = preview ? samples(t, now) : { tasks: [], assets: [], messages: [] };
  const assets = [...space.assets, ...example.assets];
  const tasks: Task[] = [...space.drafts.map(d => ({ ...d, status: "draft" as const })), ...example.tasks];
  const pending = example.messages.filter(m => !handled.includes(m.id));
  const mail = panel?.type === "mail" && example.messages.find(m => m.id === panel.id);
  const task = panel?.type === "task" && tasks.find(x => x.id === panel.id);
  const asset = panel?.type === "asset" && assets.find(x => x.id === panel.id);

  function remove(item: Draft | Asset, dest: "tasks" | "assets") {
    if (!space || !window.confirm(t("web.removeConfirm", { name: item.name }))) return;
    const change = dest === "tasks" ? { drafts: space.drafts.filter(d => d.id !== item.id) }
      : { assets: space.assets.filter(a => a.id !== item.id) };
    void commit({ ...space, ...change }, dest, "removed");
  }

  if (panel?.type === "wizard") {
    return <Wizard key={panel.draft.id} initial={panel.draft} assets={assets} onClose={close} busy={busy} guard={guard}
      error={errorText} onSave={draft => void commit({ ...space, drafts: withRecord(space.drafts, draft) }, "tasks", "added")} />;
  }

  const visibleTasks = tasks.filter(x => filter === "all" || x.status === filter);
  const visibleAssets = assets.filter(x => filter === "all" || x.kind === filter);
  const visibleMail = example.messages.filter(x => filter === "all" || handled.includes(x.id) === (filter === "handled"));
  const options = { close, busy, error: errorText };
  const badge = <button className="badge" onClick={() => show({ type: "about" })}>{w(preview ? "preview" : "private")}</button>;
  const plus = <button className="button primary" onClick={() => show({ type: page === "assets" ? "editor" : "choose" })}>
    <Add24Regular aria-hidden />{w(page === "assets" ? "created" : "new")}</button>;

  return <div className="workspace">
    <aside className="side">
      <div className="brand"><img src={logo} alt="" />{w("brand")}{badge}</div>
      <button className="button primary" onClick={() => show({ type: "choose" })}><Add24Regular aria-hidden />{w("new")}</button>
      <nav aria-label={t("nav.label")}>
        {pages.map(key => {
          const Icon = navigation[key];
          return <button key={key} data-page={key} aria-current={page === key ? "page" : undefined} onClick={() => go(key)}>
            <span className="nav-icon"><Icon aria-hidden />{key === "inbox" && pending.length > 0 && <b>{pending.length}</b>}</span>
            <span className="wide">{w(key)}</span><span className="short">{w("tab." + key)}</span>
          </button>;
        })}
      </nav>
      <button className="space-info" onClick={() => show({ type: "about" })}>
        <Info24Regular aria-hidden /><span>{w(temporary ? "preview" : preview ? "local" : "remote")}</span><ChevronRight24Regular aria-hidden />
      </button>
    </aside>
    <main className="content">
      <header className="mast">
        {page === "home" && <img className="mobile-logo" src={logo} alt="" />}
        <h1>{w(page)}</h1>{badge}
        <div className="utilities">
          {preview && !thumbnail && <SwitchDesign open={() => show({ type: "design" })} />}
          {preview && !thumbnail && window.self === window.top && <PhonePreview />}
          <button className="search-trigger" aria-label={w("search")} onClick={() => show({ type: "search" })}>
            <Search24Regular aria-hidden /><span>{w("search")}</span>
          </button>
          <button className="locale" aria-label={t("language.label") + " · " + (language === "zh-CN" ? "English" : "简体中文")}
            onClick={() => setLanguage(language === "zh-CN" ? "en-US" : "zh-CN")}>
            <Translate24Regular aria-hidden /><span>{language === "zh-CN" ? "EN" : "中文"}</span>
          </button>
        </div>
      </header>
      {temporary && <p className="error-text" role="alert">{w("temporary")}</p>}
      {page === "home" && <DesignHome tasks={tasks} pending={pending} pinned={pinned}
        assets={assets} messages={example.messages} handled={handled} openAsset={openAsset}
        create={() => show({ type: "choose" })} addAsset={() => show({ type: "editor" })}
        useAsset={item => show({ type: "choose", asset: item })}
        demo={preview} go={go} openTask={openTask} openMail={openMail} choose={choose}
        favorites={() => show({ type: "favorite" })} />}
      {page !== "home" && page !== "billing" && <>
        <div className="list-bar">
          <Tabs active={filter} choices={filters[page]} onChange={setFilter} />
          {(page === "tasks" || page === "assets") && plus}
        </div>
        <section className="surface list-box" aria-label={w(page)}>
          {page === "tasks" && (visibleTasks.length > 0
            ? <TaskRows tasks={visibleTasks} open={openTask} /> : <Blank text={w(tasks.length ? "empty" : "newDraft")} />)}
          {page === "assets" && (visibleAssets.length > 0
            ? <AssetRows assets={visibleAssets} open={openAsset} /> : <Blank text={w("assetHint")} />)}
          {page === "inbox" && (visibleMail.length > 0
            ? <MailRows items={visibleMail} handled={handled} open={openMail} /> : filter === "handled"
              ? <Blank text={w("empty")} /> : <InboxEmpty demo={preview} />)}
        </section>
      </>}
      {page === "billing" && <Billing demo={preview} />}
      <p className="footnote">{w(preview ? "demoNote" : "serverNote")}</p>
    </main>
    {notice && <div className="toast" role="status"><CheckmarkCircle24Regular />{notice}</div>}
    {preview && panel?.type === "design" && <DesignPicker close={close} />}
    {panel?.type === "choose" && <Sheet title={w("choose")} close={close}>
      {panel.asset && <p className="note">{panel.asset.name}</p>}
      <KindGrid pinned={pinned} asset={panel.asset} choose={kind => choose(kind, panel.asset)} />
      <p className="muted">{w("note")}</p>
    </Sheet>}
    {panel?.type === "about" && <Sheet title={w("settings")} close={close}>
      <h3>{w(temporary ? "temporary" : preview ? "local" : "remote")}</h3>
      <p>{w(preview ? "demoNote" : "serverNote")}</p><p className="note">{w("note")}</p>
      <button className="button" onClick={() => window.location.reload()}>{w("refresh")}</button>
    </Sheet>}
    {panel?.type === "favorite" && <Favorites pinned={pinned} toggle={togglePin} close={close} />}
    {panel?.type === "search" && <Search tasks={tasks} assets={assets} showTask={openTask} showAsset={openAsset} close={close} />}
    {panel?.type === "editor" && <AssetEditor {...options} guard={guard} source={panel.asset}
      save={item => void commit({ ...space, assets: withRecord(space.assets, item) }, "assets", "saved")} />}
    {asset && <AssetDetail {...options} asset={asset} remove={() => remove(asset, "assets")}
      edit={() => show({ type: "editor", asset })} use={() => show({ type: "choose", asset })} />}
    {task && <TaskDetail {...options} task={task} remove={() => remove(task, "tasks")}
      edit={copy => {
        const { status, result, failed, ...draft } = task;
        show({ type: "wizard", draft: copy ? {
          ...draft, id: blankDraft(task.kind).id, startAt: "", confirmed: false,
        } : draft });
      }} />}
    {mail && <Sheet title={w("message")} close={close}
      footer={<button className="button primary" onClick={() => { toggleMail(mail.id); close(); }}>
        {w(handled.includes(mail.id) ? "undo" : "mark")}</button>}>
      <small>{w("mail." + mail.id)} · {w("demo")}</small>
      <h3>{mail.title}</h3><p className="verbatim">{mail.body}</p>
      <button className="action" onClick={() => openTask("example-" + mail.kind)}>{w("linked")}<ChevronRight24Regular /></button>
      <p className="muted">{w("localOnly")}</p>
    </Sheet>}
  </div>;
}

const copy = {
  "zh-CN": { ...webCopy["zh-CN"], ...designCopy["zh-CN"] },
  "en-US": { ...webCopy["en-US"], ...designCopy["en-US"] },
};
createRoot(document.getElementById("root")!).render(
  <ErrorBoundary><I18nProvider extra={copy}>{inGallery ? <Gallery /> : <WorkspaceApp />}</I18nProvider></ErrorBoundary>,
);
