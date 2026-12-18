// UX-015 (§33): tool calls render as one-liners. The model does NOT emit a purpose
// per call — the stream is name+args+result — so the sentence is synthesized here from
// per-tool templates (localized through i18n). `run_shell` is the exception: its
// optional `description` argument is model-written intent and is preferred when present.
// Fallback: "Used <tool> — <short args>".

import { getI18n } from "react-i18next";
import { shortArgs } from "./components/ApprovalCard";

// A one-line sentence in three segments so the UI can emphasize the object:
// "Read " + <b>runbook.md</b> + " from the shared folder".
export interface HumanLine {
  pre: string;
  obj?: string;
  post?: string;
}

function tr(key: string, vars?: Record<string, unknown>): string {
  const i18n = getI18n();
  if (!i18n || !i18n.isInitialized) return key;
  return String((i18n as any).t(key, vars) ?? key);
}

const trunc = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + "…" : s);
const baseName = (p: string) => p.replace(/\/+$/, "").split("/").pop() || p;

// send_message targets are "platform:chat" or "platform:chat:thread" — show the platform
// by name and the last human-ish segment of the chat id.
function messageTarget(target: string): { platform: string; tail: string } {
  const [platform, ...rest] = String(target).split(":");
  const chat = rest[0] || "";
  const tail = chat.includes("/") ? chat.split("/").pop() || chat : chat;
  const names: Record<string, string> = { slack: "Slack", telegram: "Telegram" };
  return { platform: names[platform] || platform, tail };
}

export function humanizeTool(name: string, args: any): HumanLine {
  const a = args && typeof args === "object" ? args : {};
  switch (name) {
    case "run_shell": {
      const cmd = trunc(String(a.command ?? ""), 60);
      const desc = typeof a.description === "string" && a.description.trim() ? a.description.trim() : "";
      const pre = a.run_in_background ? tr("humanize.started_background") : tr("humanize.ran");
      return {
        pre,
        obj: cmd,
        ...(desc ? { post: ` — ${desc.charAt(0).toLowerCase()}${desc.slice(1)}` } : {}),
      };
    }
    case "shell_task_output":
      return { pre: tr("humanize.checked_background") };
    case "shell_task_kill":
      return { pre: tr("humanize.stopped_background") };
    case "read_file":
      return { pre: tr("humanize.read"), obj: baseName(String(a.path ?? tr("humanize.a_file"))) };
    case "write_file":
      return { pre: tr("humanize.wrote"), obj: baseName(String(a.path ?? tr("humanize.a_file"))) };
    case "replace_in_file":
    case "apply_patch":
    case "apply_unified_diff":
      return {
        pre: tr("humanize.edited"),
        obj: a.path ? baseName(String(a.path)) : tr("humanize.files"),
      };
    case "grep":
      return { pre: tr("humanize.searched_code"), obj: `“${trunc(String(a.pattern ?? ""), 40)}”` };
    case "git_log":
      return { pre: tr("humanize.git_log") };
    case "todo_write": {
      // `todos` is current; `items` renders histories from before the rename (the old
      // key breaks Together's GLM-5.2 chat template — see coworker/tools/todo.py).
      const items = Array.isArray(a.todos) ? a.todos : Array.isArray(a.items) ? a.items : [];
      if (items.length === 1) {
        const it = items[0] || {};
        const rawStatus = String(it.status || "");
        const status = rawStatus
          ? tr(`humanize.status_${rawStatus}`, { defaultValue: rawStatus.replace(/_/g, " ") })
          : "";
        return {
          pre: tr("humanize.plan_updated"),
          obj: `“${trunc(String(it.content ?? ""), 70)}”`,
          ...(status ? { post: ` → ${status}` } : {}),
        };
      }
      return { pre: tr("humanize.plan_updated_count", { count: items.length }) };
    }
    case "send_message": {
      const { platform, tail } = messageTarget(String(a.target ?? ""));
      if (!tail) return { pre: tr("humanize.sent_message") };
      return { pre: tr("humanize.sent_platform_message", { platform }), obj: tail };
    }
    case "web_search":
      return {
        pre: tr("humanize.searched_web_dash"),
        obj: `“${trunc(String(a.query ?? ""), 60)}”`,
      };
    case "web_fetch": {
      let host = String(a.url ?? "");
      try {
        host = new URL(host).host || host;
      } catch {
        /* keep raw */
      }
      return { pre: tr("humanize.read_web_page"), obj: trunc(host, 50) };
    }
    case "explore":
      return {
        pre: tr("humanize.explored"),
        obj: `“${trunc(String(a.task ?? a.prompt ?? ""), 60)}”`,
      };
    case "load_skill":
      // SKILLS-SPEC §4.1 #4 — the trust line: the transcript always shows the moment a
      // skill's instructions were picked up, model-invoked or forced via /skill.
      return { pre: tr("humanize.used_skill"), obj: String(a.name ?? "") };
    case "ask_user":
      return { pre: tr("humanize.asked_question") };
    case "propose_plan":
      return { pre: tr("humanize.proposed_plan") };
    case "request_directory":
      return { pre: tr("humanize.requested_folder"), obj: String(a.path ?? "") };
    default: {
      const rest = trunc(shortArgs(a), 80);
      return {
        pre: tr("humanize.used_tool", { name }),
        ...(rest ? { post: ` — ${rest}` } : {}),
      };
    }
  }
}

// The approval card's headline (§35): the ask, phrased as the action being decided.
// run_shell leads with the model's own description ("Run a command — fetch stock data").
export function humanizeApprovalTitle(name: string, args: any): HumanLine {
  const a = args && typeof args === "object" ? args : {};
  switch (name) {
    case "write_file":
      return { pre: tr("humanize.write"), obj: baseName(String(a.path ?? tr("humanize.a_file"))) };
    case "replace_in_file":
    case "apply_patch":
    case "apply_unified_diff":
      return {
        pre: tr("humanize.edit"),
        obj: a.path ? baseName(String(a.path)) : tr("humanize.files"),
      };
    case "run_shell": {
      const desc = typeof a.description === "string" && a.description.trim() ? a.description.trim() : "";
      return {
        pre: tr("humanize.run_command"),
        ...(desc ? { post: ` — ${desc.charAt(0).toLowerCase()}${desc.slice(1)}` } : {}),
      };
    }
    case "send_message": {
      const { tail } = messageTarget(String(a.target ?? ""));
      return tail
        ? { pre: tr("humanize.send_message_to"), obj: tail }
        : { pre: tr("humanize.send_message") };
    }
    case "send_file": {
      const { tail } = messageTarget(String(a.target ?? ""));
      return tail
        ? { pre: tr("humanize.send_file_to"), obj: tail }
        : { pre: tr("humanize.send_file") };
    }
    case "create_scheduled_task":
      return a.title
        ? { pre: tr("humanize.create_automation_named"), obj: `“${trunc(String(a.title), 60)}”` }
        : { pre: tr("humanize.create_automation") };
    case "save_skill":
      // SKILLS-SPEC §5.2/§7: "Add", never "install"; destination is "your skills".
      return a.name
        ? {
            pre: tr("humanize.add_skill"),
            obj: String(a.name),
            post: tr("humanize.add_skill_post"),
          }
        : { pre: tr("humanize.add_skill_generic") };
    // Egress cards (OPE-136 finding 5): name the destination in the headline; the full
    // URL/query renders in the card's expandable preview.
    case "web_fetch": {
      let host = "";
      try {
        host = new URL(String(a.url ?? "")).host;
      } catch {
        /* unparseable url → generic title; the preview still shows the raw string */
      }
      return host
        ? { pre: tr("humanize.fetch_from"), obj: host }
        : { pre: tr("humanize.fetch_web") };
    }
    case "web_search":
      return { pre: tr("humanize.search_web") };
    // OPE-219: the agent asks for sites its sandboxed commands cannot reach.
    case "request_network_access": {
      const raw = Array.isArray(a.hosts) ? a.hosts : a.hosts ? [a.hosts] : [];
      const hosts = raw.map((h: unknown) => String(h).replace(/:443$/, "")).filter(Boolean);
      if (!hosts.length) return { pre: tr("humanize.let_commands_site") };
      return {
        pre: tr("humanize.let_commands_reach"),
        obj:
          hosts.length > 2
            ? tr("humanize.hosts_more", { first: hosts[0], count: hosts.length - 1 })
            : hosts.join(tr("humanize.and")),
      };
    }
    default:
      return { pre: tr("humanize.use_tool", { name }) };
  }
}

// Approvals with no executed tool call (typically declined): the ask, phrased as intent.
export function humanizeAsk(name: string, args: any): HumanLine {
  const a = args && typeof args === "object" ? args : {};
  switch (name) {
    case "run_shell":
      return { pre: tr("humanize.wanted_run"), obj: trunc(String(a.command ?? ""), 60) };
    case "write_file":
      return {
        pre: tr("humanize.wanted_write"),
        obj: baseName(String(a.path ?? tr("humanize.a_file"))),
      };
    case "replace_in_file":
    case "apply_patch":
    case "apply_unified_diff":
      return {
        pre: tr("humanize.wanted_edit"),
        obj: a.path ? baseName(String(a.path)) : tr("humanize.files"),
      };
    case "send_message": {
      const { platform, tail } = messageTarget(String(a.target ?? ""));
      if (!tail) return { pre: tr("humanize.wanted_send_message") };
      return {
        pre: tr("humanize.wanted_message"),
        obj: tail,
        post: tr("humanize.on_platform", { platform }),
      };
    }
    default:
      return { pre: tr("humanize.wanted_use_tool", { name }) };
  }
}
