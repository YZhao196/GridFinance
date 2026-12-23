// The assistant (§11.1), one component for the dashboard tile and the side drawer:
// chat with a visible activity list, tasks, undoable changes and tool switches.
import { useEffect, useRef, useState } from "preact/hooks";
import { api } from "../api";
import { AI_MODES, Banner, Button, Icon, IconButton, Markdown, Menu, Toggle, aiMode, ask, setAiMode, type MenuItem } from "../components/ui";
import { longDate, money, plural, when } from "../format";
import { boot, errorText, openPop, refresh, run, toast } from "../state";
import { ASK, STARTERS, TASKS, TOOL_HINTS, conversationText, fold, toolTitle, type AiTurn, type Task } from "./parts";
import * as chat from "./store";
import "./assistant.css";

type Tab = "chat" | "tasks" | "changes" | "tools";
const TABS: [Tab, string][] = [["chat", "Chat"], ["tasks", "Tasks"], ["changes", "Changes"], ["tools", "Tools"]];
const MODE_NOTES = { ro: "changes nothing", ask: "you apply each change", auto: "applies, you can undo" };

const copy = (text: string) => navigator.clipboard?.writeText(text).then(() => toast("Copied"), () => toast("Could not copy", undefined, true));

export function Assistant({ variant, initial = "", autosend, context, height }: { variant: "tile" | "pop"; initial?: string; autosend?: boolean; context?: string; height?: number }) {
  const b = boot.value!;
  const ready = b.ai.configured;
  const proposals = b.ai.proposals ?? [];
  const mode = aiMode();
  const [tab, setTab] = useState<Tab>("chat");
  const [draft, setDraft] = useState(autosend ? "" : initial);
  const [menu, setMenu] = useState<{ x: number; y: number; items: MenuItem[] } | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const autoSent = useRef(false);
  const msgs = chat.msgs.value, busy = chat.busy.value, failed = chat.failed.value;
  const turns = fold(msgs);
  const lastUser = [...turns].reverse().find((t) => t.role === "user");

  useEffect(() => { chat.load(); }, []);
  useEffect(() => { chat.loadSide(); }, [b.version]);
  useEffect(() => {
    if (!autosend || !initial || autoSent.current || !ready) return;
    autoSent.current = true;
    if (chat.busy.value) setDraft(initial);
    else chat.load().then(() => chat.send(initial, context));
  }, [ready]);
  useEffect(() => { if (variant === "pop") setTimeout(() => input.current?.focus({ preventScroll: true }), 0); }, []);
  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = tab === "chat" && (turns.length || proposals.length) ? el.scrollHeight : 0;
  }, [tab, msgs.length, busy, proposals.length, failed, height]);
  useEffect(() => {
    const el = input.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(96, el.scrollHeight)}px`;
  }, [draft]);

  const submit = (text = draft) => {
    if (!ready || busy || !text.trim()) return;
    setDraft(""); setTab("chat");
    chat.send(text, context);
  };
  const runTask = (t: Task) => {
    if (!t.fill) { submit(t.prompt); return; }
    setTab("chat"); setDraft(t.prompt);
    setTimeout(() => { input.current?.focus(); input.current?.setSelectionRange(t.prompt.length, t.prompt.length); }, 0);
  };
  const retry = (turn: AiTurn) => {
    const at = turns.indexOf(turn);
    const asked = turns.slice(0, at).reverse().find((t) => t.role === "user");
    if (asked?.role !== "user") return;
    const again = async () => { if (await chat.truncate(asked.id)) chat.send(asked.text, context); };
    if (turn.steps.some((s) => s.note === "done" || s.state === "wait"))
      ask("Retry this request?", "It starts again from your question. Changes already made or waiting stay, so they could be made twice.", "Retry", again, true);
    else again();
  };
  const edit = async (id: string, text: string) => {
    if (await chat.truncate(id)) { setDraft(text); input.current?.focus(); }
  };

  const openMenu = (e: MouseEvent, items: MenuItem[]) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    setMenu(menu ? null : { x: r.left, y: r.bottom + 4, items });
  };
  const moreItems: MenuItem[] = [
    ...(variant === "tile" ? [{ label: "Open full chat", onClick: () => openPop("chat", {}) }] : []),
    { label: "New chat", disabled: !msgs.length || busy, reason: busy ? "Stop the reply first" : "No conversation yet", onClick: () => ask("Start a new chat?", "Clears this conversation. Changes already applied to your ledger stay.", "New chat", chat.newChat, true) },
    { label: "Copy conversation", disabled: !msgs.length, reason: "No conversation yet", onClick: () => copy(conversationText(msgs)) },
    { label: "Assistant settings", onClick: () => openPop("settings", { section: "Assistant" }) },
  ];
  const modeItems: MenuItem[] = [
    ...AI_MODES.map((m) => ({ label: `${m.label}: ${MODE_NOTES[m.id]}${mode === m.id ? "  ✓" : ""}`, onClick: () => { setAiMode(m); } })),
    { label: "", divider: true },
    { label: "Imported statement data always asks", disabled: true },
  ];
  const modelItems: MenuItem[] = [
    { label: `${b.ai.provider || "No provider"} · ${b.ai.model || "no model"}`, disabled: true },
    { label: "", divider: true },
    ...(["low", "medium", "high"] as const).map((v) => ({
      label: `Effort: ${toolTitle(v)}${(b.settings.ai_effort || "high") === v ? "  ✓" : ""}`,
      onClick: () => { run(() => api.patch("/api/settings", { ai_effort: v }), `Effort set to ${v}`); refresh(); },
    })),
    { label: "", divider: true },
    { label: "Change provider or model…", onClick: () => openPop("settings", { section: "Assistant" }) },
  ];

  return (
    <>
      <div class="asst">
        <div class="asst-main">
          <div class="asst-tabs">
            <div role="tablist" aria-label="Assistant">
              {TABS.map(([id, label]) => (
                <button key={id} role="tab" aria-selected={tab === id} class={tab === id ? "on" : ""} onClick={() => setTab(id)}>
                  {label}{id === "chat" && proposals.length > 0 && <b class="asst-count" title={`${proposals.length} waiting for you`}>{proposals.length}</b>}
                </button>
              ))}
            </div>
            <IconButton icon="more" label="Chat options" menuTrigger onClick={(e) => openMenu(e, moreItems)} />
          </div>

          <div class="asst-scroll" ref={scroller} role="tabpanel">
            {tab === "chat" && (
              <>
                {chat.total.value > msgs.length && <button class="link-btn" onClick={chat.loadEarlier}>Load earlier messages</button>}
                {turns.length === 0 && !busy && ready && (
                  <>
                    <div class="asst-note">Ask about your money, or hand it a job.</div>
                    <div class="asst-narrow"><Glance onAsk={submit} /></div>
                    <div class="asst-starters">{STARTERS.map((t) => <button class="asst-suggest" key={t.label} onClick={() => runTask(t)}>{t.label}</button>)}</div>
                  </>
                )}
                {turns.map((t, i) => t.role === "user" ? (
                  <div class="asst-turn" key={t.id}>
                    <div class="asst-user"><Markdown text={t.text} /></div>
                    <div class="asst-acts end">
                      <button class="link-btn" disabled={busy || !ready} onClick={() => edit(t.id, t.text)}>Edit</button>
                      <button class="link-btn" onClick={() => copy(t.text)}>Copy</button>
                      <button class="link-btn" disabled={busy} onClick={() => chat.remove([t.id])}>Delete</button>
                    </div>
                  </div>
                ) : (
                  <Answer key={t.id} turn={t} live={busy && i === turns.length - 1} busy={busy} ready={ready} onRetry={() => retry(t)} />
                ))}
                {proposals.length > 0 && <Approvals />}
                {busy && <div class="asst-working" role="status"><span class="spin" aria-hidden="true" />{chat.stopping.value ? "Stopping" : "Working"}<button class="link-btn" disabled={chat.stopping.value} onClick={chat.stop}>Stop</button></div>}
                {failed && <Banner kind="err" action={<Button small onClick={chat.retryFailed}>Retry</Button>}>{failed.error}</Banner>}
                {turns.length > 0 && <div class="asst-fine">AI can be wrong. Check figures before acting; this is not financial advice.</div>}
              </>
            )}
            {tab === "tasks" && (
              <>
                {TASKS.map((g) => (
                  <section class="asst-group" key={g.group}>
                    <span class="label">{g.group}</span>
                    {g.tasks.map((t) => (
                      <button class="asst-task" key={t.label} disabled={!ready || busy} onClick={() => runTask(t)}>
                        <span>{t.label}</span>
                        <small>{t.hint}{t.writes && mode === "ro" ? " · read-only, so it can only suggest" : ""}</small>
                      </button>
                    ))}
                  </section>
                ))}
                <div class="asst-narrow"><Glance onAsk={submit} disabled={!ready || busy} /></div>
              </>
            )}
            {tab === "changes" && <Changes />}
            {tab === "tools" && <><div class="asst-narrow"><Scope /></div><Tools /></>}
          </div>

          {!ready && <div class="asst-note asst-blocked">{b.ai.reason ?? "No provider is configured."} <button class="link-btn" onClick={() => openPop("settings", { section: "Assistant" })}>Open assistant settings</button></div>}

          <div class="asst-composer">
            <textarea ref={input} rows={1} data-chat-input value={draft} disabled={!ready} aria-label="Ask the assistant"
              data-dirty={(variant === "pop" && !!draft.trim() && draft !== initial) || undefined}
              placeholder={ready ? "Ask, or tell me what to do" : "No provider yet"}
              onInput={(e) => setDraft((e.target as HTMLTextAreaElement).value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); return; }
                if (e.key === "ArrowUp" && !draft && lastUser?.role === "user") { e.preventDefault(); setDraft(lastUser.text); }
                if (e.key === "Escape" && busy) { e.stopPropagation(); chat.stop(); }
              }} />
            <div class="asst-composer-row">
              <button class="asst-chip" data-menu-trigger="1" title="What the assistant may change" onClick={(e) => openMenu(e, modeItems)}>{AI_MODES.find((m) => m.id === mode)!.label} ▾</button>
              <button class="asst-chip model" data-menu-trigger="1" title={`Model and effort · ${b.ai.provider || "no provider"} · ${b.ai.model || "no model"}`} onClick={(e) => openMenu(e, modelItems)}>{b.ai.model || "no model"}</button>
              {busy
                ? <button class="asst-send" aria-label="Stop" disabled={chat.stopping.value} onClick={chat.stop}>Stop</button>
                : <button class="asst-send" aria-label="Send" title="Send" disabled={!ready || !draft.trim()} onClick={() => submit()}><Icon name="send" size={16} /></button>}
            </div>
          </div>
        </div>

        <aside class="asst-side" aria-label="At a glance">
          <span class="label">At a glance</span>
          <Glance onAsk={submit} disabled={!ready || busy} />
          <Scope />
        </aside>
      </div>
      {/* Outside .asst: a size container would become the menu's positioning parent. */}
      {menu && <Menu at={menu} items={menu.items} onClose={() => setMenu(null)} />}
    </>
  );
}

function Answer({ turn, live, busy, ready, onRetry }: { turn: AiTurn; live: boolean; busy: boolean; ready: boolean; onRetry: () => void }) {
  const waiting = turn.steps.filter((s) => s.state === "wait").length;
  const said = turn.text && turn.text !== "Stopped."; // the server's marker is not a reply worth keeping
  const notable = turn.steps.some((s) => s.state !== "ok" || s.note === "done");
  return (
    <div class="asst-ai">
      {turn.steps.length > 0 && (
        <details class="asst-steps" open={live || notable || undefined}>
          <summary>{plural(turn.steps.length, "step")}{waiting > 0 && ` · ${waiting} needed your approval`}</summary>
          <ul>
            {turn.steps.map((s) => {
              const state = s.state === "running" && !live ? "fail" : s.state;
              const note = state === "wait" ? "needed your approval" : s.state === "running" && !live ? "did not finish" : s.note;
              return <li key={s.id} class={state}><span>{s.label}{note && <small> · {note}</small>}</span></li>;
            })}
          </ul>
          <details class="disc">
            <summary>Raw data</summary>
            <pre>{turn.steps.map((s) => `${s.name} ${JSON.stringify(s.args)}\n${(s.result ?? "").slice(0, 1800)}`).join("\n\n")}</pre>
          </details>
        </details>
      )}
      {turn.thinking && <details class="disc"><summary>Thinking</summary><pre>{turn.thinking}</pre></details>}
      {turn.text ? <Markdown text={turn.text} /> : !live && <span class="asst-note">No reply was saved.</span>}
      {!live && (
        <div class="asst-acts">
          {said && <button class="link-btn" onClick={() => copy(turn.text)}>Copy</button>}
          {said && <button class="link-btn" onClick={() => chat.saveToNotes(turn.text)}>Save to notes</button>}
          <button class="link-btn" disabled={busy || !ready} onClick={onRetry}>Retry</button>
          <button class="link-btn" disabled={busy} onClick={() => chat.remove(turn.ids)}>Delete</button>
        </div>
      )}
    </div>
  );
}

/** Changes the assistant proposed, waiting for a decision. */
function Approvals() {
  const list = boot.value?.ai.proposals ?? [];
  const [deciding, setDeciding] = useState(false);
  const decide = async (ids: string[], verb: "approve" | "reject") => {
    setDeciding(true);
    try { await chat.decide(ids, verb); } finally { setDeciding(false); }
  };
  const all = list.map((p) => p.id);
  return (
    <div class="asst-approve">
      <div class="asst-approve-head">
        <span class="label">{plural(list.length, "change")} waiting for you</span>
        {list.length > 1 && (
          <span class="asst-btns">
            <Button small kind="primary" disabled={deciding} onClick={() => decide(all, "approve")}>Apply all</Button>
            <Button small kind="ghost" disabled={deciding} onClick={() => decide(all, "reject")}>Dismiss all</Button>
          </span>
        )}
      </div>
      {list.map((p) => (
        <div class="asst-card" key={p.id}>
          <span>{p.summary || toolTitle(p.tool)}</span>
          <span class="asst-btns">
            <Button small disabled={deciding} onClick={() => decide([p.id], "approve")}>Apply</Button>
            <Button small kind="ghost" disabled={deciding} onClick={() => decide([p.id], "reject")}>Dismiss</Button>
          </span>
          {/* The line above is shortened; nothing is approved without the whole of it on hand. */}
          <details class="disc asst-args" open={Object.values(p.args).some((v) => typeof v === "string" && (v.length > 40 || v.includes("\n"))) || undefined}>
            <summary>Exactly what it will write</summary>
            <pre>{Object.entries(p.args).map(([k, v]) => `${k.replace(/_/g, " ")}: ${typeof v === "string" ? v : JSON.stringify(v)}`).join("\n")}</pre>
          </details>
        </div>
      ))}
    </div>
  );
}

function Glance({ onAsk, disabled }: { onAsk: (q: string) => void; disabled?: boolean }) {
  const o = chat.overview.value;
  if (!o) return null;
  const short = (v: number) => money(v, { compact: Math.abs(v) >= 1e5, decimals: Math.abs(v) >= 1000 ? 0 : 2 });
  const change = o.spent - o.spent_before;
  const figures = [
    { label: "Net worth", value: short(o.net_worth), note: plural(o.accounts, "account"), ask: ASK.worth },
    { label: "Spent", value: short(o.spent), note: o.spent_before ? `${money(change, { sign: true, compact: Math.abs(change) >= 1e4, decimals: 0 })} vs last` : "this month", ask: ASK.spent },
    { label: "Due this week", value: short(o.due.total), note: plural(o.due.count, "bill"), ask: ASK.due },
    { label: "Overdue", value: short(o.overdue.total), note: plural(o.overdue.count, "bill"), ask: ASK.overdue, bad: o.overdue.count > 0 },
    { label: "To categorise", value: String(o.uncategorised), note: o.uncategorised === 1 ? "payment" : "payments", ask: ASK.uncategorised },
  ];
  return (
    <div class="asst-glance">
      {figures.map((f) => (
        <button class="asst-fig" key={f.label} disabled={disabled || !boot.value!.ai.configured} title={f.ask} onClick={() => onAsk(f.ask)}>
          <span class="label">{f.label}</span>
          <small>{f.note}</small>
          <b class={f.bad ? "neg" : ""}>{f.value}</b>
        </button>
      ))}
    </div>
  );
}

function Scope() {
  const o = chat.overview.value;
  const ai = boot.value!.ai;
  if (!o) return null;
  return (
    <div class="asst-scope">
      <span class="label">What it can see</span>
      <span>{plural(o.accounts, "account")}, {plural(o.transactions, "transaction")}{o.since ? ` since ${longDate(o.since)}` : ""}, your plan and goals.</span>
      <span>{o.profile ? "Your profile notes are included." : "No profile notes yet."} <button class="link-btn" onClick={() => openPop("profile", {})}>Edit profile</button></span>
      {ai.configured && <span class={o.local ? "pos" : "warn"}>{o.local ? "Answered on this computer. Nothing is sent out." : `Your questions, a snapshot of your money and anything it looks up are sent to ${ai.provider}.`}</span>}
    </div>
  );
}

function Changes() {
  const list = chat.changes.value;
  if (!list.length) return <div class="asst-note">The assistant has changed nothing in the last 24 hours.</div>;
  return (
    <>
      <span class="label">Made by the assistant · undo for 24 hours</span>
      {list.map((c) => (
        <div class="asst-card" key={c.id}>
          <span>{c.label}{c.at && <small>{when(c.at)}</small>}</span>
          <span class="asst-btns"><Button small kind="ghost" onClick={() => chat.undoChange(c.id)}>Undo</Button></span>
        </div>
      ))}
    </>
  );
}

interface Tool { name: string; description: string; write: boolean; on: boolean }
function Tools() {
  const [tools, setTools] = useState<Tool[] | null>(null);
  useEffect(() => { api.get<{ tools: Tool[] }>("/api/ai/tools").then((r) => setTools(r.tools)).catch((e) => toast(errorText(e), undefined, true)); }, []);
  const set = async (name: string, on: boolean) => {
    const next = (tools ?? []).map((t) => (t.name === name ? { ...t, on } : t));
    setTools(next);
    await run(() => api.patch("/api/settings", { ai_tools_off: next.filter((t) => !t.on).map((t) => t.name) }));
  };
  if (!tools) return <span class="asst-note"><span class="spin" /> Loading tools</span>;
  return (
    <>
      {[false, true].map((write) => (
        <section class="asst-group" key={String(write)}>
          <span class="label">{write ? "Can change" : "Can read"}</span>
          {tools.filter((t) => t.write === write).map((t) => (
            <div class="asst-tool" key={t.name}>
              <span>{toolTitle(t.name)}<small>{TOOL_HINTS[t.name] ?? t.description}</small></span>
              <Toggle checked={t.on} label="" ariaLabel={toolTitle(t.name)} onChange={(v) => set(t.name, v)} />
            </div>
          ))}
        </section>
      ))}
    </>
  );
}
