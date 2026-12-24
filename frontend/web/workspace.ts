import { useCallback, useEffect, useState } from "react";
import { emptySpace, type Workspace } from "./model";

export const preview = import.meta.env.DEV || import.meta.env.MODE === "demo";
const storeKey = "starcore.web.preview.v1";
const maxBytes = 2 * 1024 * 1024;
export const temporary = preview && (() => {
  try {
    localStorage.getItem(storeKey);
    return false;
  } catch { return true; }
})();
let memorySpace = emptySpace;
type Failure = "tooLarge" | "storageError" | "invalid" | "conflict" | "offline";
class WorkspaceError extends Error {
  constructor(readonly key: Failure) { super(key); }
}

function localSpace(): Workspace {
  if (temporary) return memorySpace;
  const raw = localStorage.getItem(storeKey);
  if (!raw) return emptySpace;
  const value = JSON.parse(raw);
  if (!value || !Array.isArray(value.drafts) || !Array.isArray(value.assets) || !Number.isInteger(value.revision))
    throw new WorkspaceError("invalid");
  return value;
}

// An online build never falls back to example data on an API or sign-in failure.
async function transfer(next?: Workspace): Promise<Workspace> {
  const body = next && JSON.stringify(next);
  if (next && (next.drafts.length > 100 || next.assets.length > 100 || new Blob([body!]).size > maxBytes))
    throw new WorkspaceError("tooLarge");
  if (preview) {
    const current = localSpace();
    if (!next) return current;
    if (next.revision !== current.revision) throw new WorkspaceError("conflict");
    const value = { ...next, revision: next.revision + 1 };
    if (temporary) memorySpace = value;
    else localStorage.setItem(storeKey, JSON.stringify(value));
    return value;
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  try {
    const result = await fetch("/api/web/workspace", {
      method: next ? "PUT" : "GET",
      headers: { "Content-Type": "application/json", "X-Starcore-Workspace": "1" },
      cache: "no-store", redirect: "error", mode: "same-origin", signal: controller.signal, body,
    });
    if (result.status === 409) throw new WorkspaceError("conflict");
    if (result.status === 413) throw new WorkspaceError("tooLarge");
    if (result.status === 422) throw new WorkspaceError("invalid");
    if (!result.ok) throw new WorkspaceError("offline");
    return await result.json();
  } finally {
    clearTimeout(timer);
  }
}

export function useWorkspace() {
  const [space, setSpace] = useState<Workspace | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Failure | "">("");
  const update = useCallback(async (data?: Workspace) => {
    setBusy(true);
    setError("");
    try {
      setSpace(await transfer(data));
      return true;
    } catch (err) {
      setError(err instanceof WorkspaceError ? err.key : preview ? "storageError" : "offline");
      return false;
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => { void update(); }, [update]);
  return { space, update, busy, error, clearError: () => setError("") };
}
