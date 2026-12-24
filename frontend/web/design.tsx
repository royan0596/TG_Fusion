import { useEffect, useRef, useState } from "react";
import { ArrowUpRight24Regular, Checkmark24Regular, Color24Regular, Desktop24Regular,
  Heart24Filled, Heart24Regular, Phone24Regular, Grid24Regular } from "@fluentui/react-icons";
import { useI18n } from "../src/i18n";
import brand from "../src/assets/star-core-logo.svg?raw";
import { preview } from "./workspace";
import { Home } from "./Home";
import { Agenda, agendaCopy } from "./Agenda";
import { InboxHome, inboxCopy } from "./InboxHome";
import { ConsoleHome, consoleCopy } from "./ConsoleHome";
import { LibraryHome } from "./LibraryHome";
import { BoardHome } from "./BoardHome";
import { Sheet } from "./ui";

const variants = {
  A: { component: Home, colors: ["#073d2f", "#188059", "#aed5ab"] },
  B: { component: Agenda, colors: ["#ae3410", "#ed6426", "#ffc589"] },
  C: { component: InboxHome, colors: ["#502561", "#9057b9", "#e8c6f7"] },
  D: { component: ConsoleHome, colors: ["#283122", "#94bb38", "#d3fa69"] },
  E: { component: LibraryHome, colors: ["#392b1c", "#9e7743", "#efcf94"] },
  F: { component: BoardHome, colors: ["#982239", "#e83e51", "#ffacac"] },
};
export type Look = keyof typeof variants;
const looks = Object.keys(variants) as Look[];
const url = new URL(location.href);
const requested = url.searchParams.get("look") || document.querySelector<HTMLMetaElement>('meta[name="starcore-view"]')?.content;
const tone = url.searchParams.get("color");
const valid = (key?: string | null): key is Look => looks.includes(key as Look);
export const inGallery = preview && requested === "all";
export const layout: Look = preview && valid(requested) ? requested : "A";
export const color: Look = preview && valid(tone) ? tone : layout;
export const DesignHome = variants[layout].component;
export const thumbnail = preview && url.searchParams.has("thumb") && window.top !== window.self;
const activeDevice = url.searchParams.get("device") === "wide";
document.documentElement.dataset.layout = layout;
document.documentElement.dataset.tone = color;
document.documentElement.classList.toggle("miniature", thumbnail);
document.querySelector('meta[name="theme-color"]')?.setAttribute("content", getComputedStyle(document.documentElement).getPropertyValue("--bg").trim());
const colors = variants[color].colors;
let stop = 0;
const logoSvg = brand.replace(/stop-color="[^"]+"/g, () => 'stop-color="' + colors[stop++] + '"')
  .replace('rx="30" fill="#ffffff"', 'rx="30" fill="none"');
export const logo = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(logoSvg);

const zh = {
  name: { A: "速建台", B: "日程轴", C: "收件箱", D: "运行仪表", E: "素材册", F: "分栏看板" },
  palette: { A: "松林绿", B: "杏橙", C: "紫藤", D: "曜黑青柠", E: "砂金", F: "山茶红" },
  hint: { A: "常用任务，一点就建", B: "按日期看安排和执行时间", C: "先看消息，再处理待办",
    D: "跟踪运行状态与发送进度", E: "复用清单和内容模板", F: "按进度归类，快速找暂停项" },
  headline: "工作台方案对比", use: "点开任一方案即可操作。进入后点「换方案」，可以保留布局，只换颜色。",
  mobile: "手机", desktop: "电脑", pin: "收藏方案", favorites: "只看收藏", all: "全部方案",
  compare: "全部对比", switch: "换方案", change: "切换整套方案", keep: "保留当前布局，只换配色",
  today: "今天想做什么？", library: "我的素材册", catalog: "素材目录", inspect: "看详情",
  blank: "不使用素材，直接新建", previous: "上一份素材", next: "下一份素材",
  board: "任务看板", ready: "未开始", doing: "进行中", done: "已完成", paused: "{{n}} 个任务已暂停",
  onlyPaused: "只看暂停", add: "新建草稿",
};
const en: typeof zh = {
  name: { A: "Launchpad", B: "Planner", C: "Inbox", D: "Live metrics", E: "Library", F: "Board" },
  palette: { A: "Pine", B: "Apricot", C: "Orchid", D: "Lime noir", E: "Sand", F: "Camellia" },
  hint: { A: "Start a frequent task in one tap", B: "See your schedule by date", C: "Triage replies and reviews first",
    D: "Track activity and delivery progress", E: "Use a saved template or list", F: "Find tasks by stage or pause status" },
  headline: "Workspace designs", use: "Open a design to try it. Use “Style” to change a layout or just its colors.",
  mobile: "Mobile", desktop: "Desktop", pin: "Favorite", favorites: "Favorites only", all: "Show all",
  compare: "Compare all", switch: "Style", change: "Switch design", keep: "Keep this layout and change its colors",
  today: "What’s next?", library: "My library", catalog: "Library index", inspect: "Details",
  blank: "Start without a template", previous: "Previous item", next: "Next item",
  board: "Task board", ready: "Planned", doing: "In progress", done: "Completed", paused: "{{n}} paused",
  onlyPaused: "Only paused", add: "New draft",
};
export const designCopy = {
  "zh-CN": { design: zh, agenda: agendaCopy["zh-CN"], inbox: inboxCopy["zh-CN"], console: consoleCopy["zh-CN"] },
  "en-US": { design: en, agenda: agendaCopy["en-US"], inbox: inboxCopy["en-US"], console: consoleCopy["en-US"] },
};

function target(look: Look | "all", palette?: Look, miniature = false, desktop = activeDevice) {
  const next = new URL(location.href);
  next.search = "";
  next.hash = "";
  next.searchParams.set("look", look);
  if (desktop) next.searchParams.set("device", "wide");
  if (palette) {
    next.searchParams.set("color", palette);
    next.hash = location.hash;
  }
  if (miniature) next.searchParams.set("thumb", "1");
  return next.href;
}

function Swatch({ id }: { id: Look }) {
  return <span className="swatch" aria-hidden>{variants[id].colors.map(c =>
    <i key={c} style={{ backgroundColor: c }} />)}</span>;
}

export function DesignPicker({ close }: { close: () => void }) {
  const { t } = useI18n();
  return <Sheet title={t("design.switch")} close={close}
    footer={<button className="button primary" onClick={() => location.replace(target("all"))}>
      <Grid24Regular aria-hidden />{t("design.compare")}</button>}>
    <h3>{t("design.change")}</h3>
    <div className="switch-list">
      {looks.map(id => <button key={id} data-preset={id} aria-pressed={id === layout && id === color}
        onClick={() => location.replace(target(id))}>
        <strong>{id}　{t("design.name." + id)}</strong>
        <Swatch id={id} />
        <small>{t("design.palette." + id)}</small>
        {id === layout && id === color && <Checkmark24Regular aria-hidden />}
      </button>)}
    </div>
    <h3>{t("design.keep")}</h3>
    <div className="tints">
      {looks.map(id => <button key={id} data-paint={id} aria-pressed={id === color}
        onClick={() => location.replace(target(layout, id))}>
        <i style={{ background: variants[id].colors[1] }} />{t("design.palette." + id)}
      </button>)}
    </div>
  </Sheet>;
}

export function SwitchDesign({ open }: { open: () => void }) {
  const { t } = useI18n();
  return <button className="design-toggle" aria-label={t("design.switch")} onClick={open}>
    <Color24Regular aria-hidden /><span>{t("design.switch")}</span><b>{layout}{color !== layout && "·" + color}</b>
  </button>;
}

function Thumbnail({ id, desktop, title }: { id: Look; desktop: boolean; title: string }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const width = desktop ? 1380 : 390;
  const height = desktop ? 930 : 844;
  useEffect(() => {
    const element = frame.current!;
    const observer = new ResizeObserver(([entry]) => {
      element.style.transform = "scale(" + entry.contentRect.width / width + ")";
    });
    observer.observe(element.parentElement!);
    return () => observer.disconnect();
  }, [width]);
  return <span className="thumbnail" style={{ aspectRatio: width + "/" + height }}>
    <iframe ref={frame} title={title} src={target(id, undefined, true)}
      width={width} height={height} tabIndex={-1} aria-hidden />
  </span>;
}

const favoriteKey = "starcore.design.shortlist";
export function Gallery() {
  const { t } = useI18n();
  const [desktop, setDesktop] = useState(activeDevice);
  const [only, setOnly] = useState(false);
  const [saved, setSaved] = useState<Look[]>(() => {
    try { return looks.filter(id => localStorage.getItem(favoriteKey)?.includes(id)); }
    catch { return []; }
  });
  function toggle(id: Look) {
    const next = saved.includes(id) ? saved.filter(x => x !== id) : [...saved, id];
    setSaved(next);
    if (!next.length) setOnly(false);
    try { localStorage.setItem(favoriteKey, next.join("")); } catch { /* Tab-only selection. */ }
  }
  useEffect(() => { document.title = t("design.headline") + " · " + t("web.brand"); }, [t]);
  return <main className="gallery">
    <header>
      <div><div className="review-brand"><img src={logo} alt="" />{t("web.brand")}</div>
        <h1>{t("design.headline")}</h1><p>{t("design.use")}</p>
      </div>
      <div className="review-controls">
        <button className="shortlist" disabled={!saved.length} aria-pressed={only} onClick={() => setOnly(!only)}>
          <Heart24Regular aria-hidden />{t(only ? "design.all" : "design.favorites")} ({saved.length})
        </button>
        <div className="device"><button aria-pressed={!desktop} onClick={() => setDesktop(false)}>
          <Phone24Regular aria-hidden />{t("design.mobile")}</button>
          <button aria-pressed={desktop} onClick={() => setDesktop(true)}>
            <Desktop24Regular aria-hidden />{t("design.desktop")}</button>
        </div>
      </div>
    </header>
    <div className={"design-grid" + (desktop ? " wide-view" : "") + (only ? " selected" : "")}>
      {looks.filter(id => !only || saved.includes(id)).map(id => {
        const title = id + " · " + t("design.name." + id);
        const Heart = saved.includes(id) ? Heart24Filled : Heart24Regular;
        return <article key={id}>
          <div className="review-title">
            <h2><b style={{ background: variants[id].colors[0] }}>{id}</b>{t("design.name." + id)}</h2>
            <button className="icon-button" data-favorite={id} aria-label={t("design.pin") + " " + id}
              aria-pressed={saved.includes(id)} onClick={() => toggle(id)}><Heart /></button>
          </div>
          <a data-look={id} href={target(id, undefined, false, desktop)} aria-label={title}>
            <Thumbnail id={id} desktop={desktop} title={title} />
            <span className="review-caption"><Swatch id={id} />{t("design.palette." + id)}<ArrowUpRight24Regular aria-hidden /></span>
            <span className="review-hint">{t("design.hint." + id)}</span>
          </a>
        </article>;
      })}
    </div>
  </main>;
}
