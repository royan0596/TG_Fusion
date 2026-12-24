import type { useI18n } from "../src/i18n";
import type { Draft, Asset, Kind } from "./model";

type T = ReturnType<typeof useI18n>["t"];
export type Task = Draft & {
  status: "draft" | "running" | "paused" | "scheduled" | "completed";
  result?: number;
  failed?: number;
};
export type Mail = { id: string; kind: Kind; title: string; body: string; at: string };

// Illustrations for the offline build only. They are never mixed into a saved workspace.
export function samples(t: T, now: number) {
  const text = (key: string, n = 0) => t("web.sample." + key, { n });
  const time = (minutes: number) => new Date(now - minutes * 60000).toISOString();
  const list = (count: number, who = "channel") => Array.from({ length: count }, (_, i) => text(who, i + 1));
  function example(kind: Kind, status: Task["status"], n: number, age: number, content: string, result = 0, failed = 0): Task {
    return { kind, id: "example-" + kind, name: text(kind), targets: list(n, kind === "direct" ? "person" : "channel"),
      status, result, failed, content, destination: "", startAt: time(status === "scheduled" ? -120 : age + 30),
      hours: 24, budget: 20, confirmed: false, updatedAt: time(age) };
  }
  const tasks = [
    example("monitor", "running", 4, 2, text("criteria"), 16),
    example("group", "running", 12, 8, text("event"), 8, 1),
    example("assistant", "paused", 2, 35, text("prompt"), 6),
    example("direct", "completed", 5, 83, text("reminder"), 5),
    example("join", "scheduled", 3, 155, ""),
  ];
  function mail(id: string, kind: Kind, age: number): Mail {
    return { id, kind, title: text(id), body: text(id + "Text"), at: time(age) };
  }
  const messages = [mail("match", "monitor", 2), mail("review", "assistant", 35), mail("reply", "direct", 45)];
  const asset = (kind: Asset["kind"], content: string): Asset =>
    ({ kind, name: text(kind), content, id: "example-" + kind, updatedAt: time(155) });
  const assets = [asset("groups", list(4).join("\n")), asset("template", text("event")), asset("people", list(5, "person").join("\n"))];
  return { tasks, messages, assets };
}
