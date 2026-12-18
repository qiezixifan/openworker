// Derives the current plan from the transcript itself.
//
// The live plan used to be separate state fed only by `tool_proposed` socket events.
// That lost the plan on session switch, reconnect or reload, and could never catch up
// on a `todo_write` that happened while the view was away. Replaying the transcript
// already carries every tool call with its arguments, so the latest `todo_write` in
// `items` is the single source of truth for both the PlanDock and the rail.
import type { Item, TodoItem } from "./types";

// Models sometimes pass todo items as bare strings instead of {content, status} objects (the
// backend tool normalizes them the same way; the GUI reads the raw proposal args, so mirror it).
export function normalizeTodos(raw: unknown): TodoItem[] {
  if (!Array.isArray(raw)) return [];
  const statuses = new Set(["pending", "in_progress", "done"]);
  return raw.map((entry: any) => {
    if (entry && typeof entry === "object") {
      const status = entry.status === "completed" ? "done" : entry.status; // common model alias
      return {
        content: String(entry.content ?? ""),
        status: statuses.has(status) ? status : "pending",
      };
    }
    return { content: String(entry ?? ""), status: "pending" as const };
  });
}

/** The current plan: the arguments of the latest `todo_write` tool item in the transcript. */
export function todoFromItems(items: Item[]): TodoItem[] {
  for (let i = items.length - 1; i >= 0; i--) {
    const item = items[i];
    if (item.kind !== "tool" || item.name !== "todo_write") continue;
    const args = item.args && typeof item.args === "object" ? item.args : {};
    const raw = (args as any).todos ?? (args as any).items;
    if (Array.isArray(raw)) return normalizeTodos(raw);
  }
  return [];
}
