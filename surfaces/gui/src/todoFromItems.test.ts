import { describe, expect, it } from "vitest";
import { normalizeTodos, todoFromItems } from "./todoFromItems";
import type { Item } from "./types";

const tool = (args: any, name = "todo_write"): Item =>
  ({ kind: "tool", id: "t", name, args, status: "ok" }) as any;

describe("todoFromItems", () => {
  it("returns nothing without a todo_write", () => {
    expect(todoFromItems([])).toEqual([]);
    expect(todoFromItems([tool({ path: "x" }, "read_file")])).toEqual([]);
  });

  it("uses the latest todo_write, including a replayed history", () => {
    const items: Item[] = [
      tool({ todos: [{ content: "a", status: "pending" }] }),
      { kind: "assistant", text: "working" } as any,
      tool({ todos: [{ content: "a", status: "done" }, { content: "b", status: "in_progress" }] }),
    ];
    expect(todoFromItems(items)).toEqual([
      { content: "a", status: "done" },
      { content: "b", status: "in_progress" },
    ]);
  });

  it("accepts legacy `items` and the completed alias; normalizes bare strings", () => {
    expect(todoFromItems([tool({ items: [{ content: "x", status: "completed" }] })])).toEqual([
      { content: "x", status: "done" },
    ]);
    expect(normalizeTodos(["plain", { content: "y", status: "bogus" }])).toEqual([
      { content: "plain", status: "pending" },
      { content: "y", status: "pending" },
    ]);
  });

  it("an empty replacement clears the plan", () => {
    const items: Item[] = [
      tool({ todos: [{ content: "a", status: "done" }] }),
      tool({ todos: [] }),
    ];
    expect(todoFromItems(items)).toEqual([]);
  });
});
