export const kinds = ["monitor", "group", "direct", "assistant", "join", "invite"] as const;
export type Kind = typeof kinds[number];
export type Draft = {
  id: string;
  name: string;
  kind: Kind;
  targets: string[];
  content: string;
  destination: string;
  startAt: string;
  hours: number;
  budget: number;
  confirmed: boolean;
  updatedAt: string;
};
export type Asset = {
  id: string;
  kind: "groups" | "people" | "template";
  name: string;
  content: string;
  updatedAt: string;
};
export type Workspace = { revision: number; drafts: Draft[]; assets: Asset[] };
export const emptySpace: Workspace = { revision: 0, drafts: [], assets: [] };

export const isContinuous = (kind: Kind) => kind === "monitor" || kind === "assistant";

export function uniqueTargets(text: string): string[] {
  const result = new Map<string, string>();
  for (const line of text.split(/\r?\n/)) {
    const value = line.trim();
    // Usernames are case-insensitive; do not lowercase private join links.
    const key = /^@?[a-z\d_]+$/i.test(value) ? value.replace(/^@/, "").toLowerCase() : value;
    if (value && !result.has(key)) result.set(key, value);
  }
  return [...result.values()];
}

// These are UI record IDs, not access tokens.
export function recordId(): string {
  return Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8, "0")).join("");
}

export function blankDraft(kind: Kind): Draft {
  return { id: recordId(), kind, name: "", targets: [], content: "", destination: "", startAt: "",
    hours: 24, budget: 20, confirmed: false, updatedAt: new Date().toISOString() };
}

export function withRecord<T extends { id: string; updatedAt: string }>(list: T[], item: T) {
  return [{ ...item, updatedAt: new Date().toISOString() }, ...list.filter(r => r.id !== item.id)];
}
