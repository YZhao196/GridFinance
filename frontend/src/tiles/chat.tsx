// The AI chat tile. The log scrolls; the composer is always reachable. Controls that do
// not fit at a size move into the log or the options menu rather than being cut.
import { useEffect, useRef, useState } from "preact/hooks";
import { api } from "../api";
import { AI_MODES, Icon, IconButton, Markdown, Menu, ModeSeg, Proposals, Toggle, ask, aiMode, setAiMode } from "../components/ui";
import { boot, errorText, openAssistant, openPop, refresh, run, toast } from "../state";
import type { BodyProps } from "./kit";

interface ChatMsg { id: string; role: "user" | "assistant" | "tool"; content: string; thinking: string; tool_calls: any[] }
type Turn = { role: "user"; m: ChatMsg } | { role: "assistant"; m?: ChatMsg; calls: any[]; thinking: string };

const STARTERS = ["Where did my money go?", "What's due this week?", "Compare to last month", "How are my goals?"];

/** Tool-call rounds are stored as separate empty assistant turns; fold them into the
 *  answer they produced so there is one "Used N tools" line, not empty bubbles. */
function fold(msgs: ChatMsg[]): Turn[] {
  const turns: Turn[] = [];
  let calls: any[] = [], thinking: string[] = [];
  const flush = (m?: ChatMsg) => {
    if (m || calls.length || thinking.length) turns.push({ role: "assistant", m, calls, thinking: thinking.join("\n\n") });
    calls = []; thinking = [];
  };
  for (const m of msgs) {
    if (m.role === "user") { flush(); turns.push({ role: "user", m }); continue; }
    if ((m.tool_calls ?? []).length) calls.push(...m.tool_calls);
    if (m.thinking) thinking.push(m.thinking);
    if (m.content.trim()) flush(m);
  }
  flush();
  return turns;
}
const toolNames = (calls: any[]) => [...new Set(calls.map((c) => c?.name ?? c?.function?.name).filter(Boolean))].join(", ");

export function AIChat({ box }: BodyProps) {
  const b = boot.value!;
  const ready = b.ai.configured;
  const [msgs, setMsgs] = useState<ChatMsg[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  const [modelMenu, setModelMenu] = useState<{ x: number; y: number } | null>(null);
  const [tools, setTools] = useState<{ name: string; description: string; write: boolean; on: boolean }[] | null>(null);
  const [toolsOpen, setToolsOpen] = useState(false);
  const ctrl = useRef<AbortController | null>(null);
  const logRef = useRef<HTMLDivElement>(null);
  const proposals = b.ai.proposals?.length ?? 0;

  const load = () => api.get<{ messages: ChatMsg[] }>("/api/chat?limit=40").then((r) => setMsgs(r.messages)).catch(() => {});
  useEffect(() => { load(); }, []);
  useEffect(() => { const el = logRef.current; if (el) el.scrollTop = el.scrollHeight; }, [msgs.length, busy, proposals, box.h, toolsOpen]);

  const send = async (text: string) => {
    const t = text.trim();
    if (!t || busy || !ready) return;
    setBusy(true); setErr(null); setDraft("");
    const c = new AbortController(); ctrl.current = c;
    setMsgs((m) => [...m, { id: `u-${Date.now()}`, role: "user", content: t, thinking: "", tool_calls: [] }]);
    try {
      const r = await api.post<{ messages: ChatMsg[] }>("/api/chat", { message: t }, c.signal);
      setMsgs(r.messages); refresh();
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") {
        setMsgs((m) => [...m, { id: `s-${Date.now()}`, role: "assistant", content: "Stopped.", thinking: "", tool_calls: [] }]);
      } else { setErr(errorText(e)); setDraft(t); }
    } finally { ctrl.current = null; setBusy(false); }
  };
  const stop = () => ctrl.current?.abort();
  const copy = (t: string) => navigator.clipboard?.writeText(t).then(() => toast("Copied"), () => toast("Could not copy"));
  const openTools = async () => {
    setToolsOpen((o) => !o);
    if (!tools) {
      try { setTools((await api.get<{ tools: typeof tools }>("/api/ai/tools")).tools); } catch (e) { toast(errorText(e), undefined, true); }
    }
  };
  const setTool = async (name: string, on: boolean) => {
    const next = (tools ?? []).map((t) => (t.name === name ? { ...t, on } : t));
    setTools(next);
    await run(() => api.patch("/api/settings", { ai_tools_off: next.filter((t) => !t.on).map((t) => t.name) }));
  };
  const truncate = async (id: string) => {
    try { return (await api.post<{ messages: ChatMsg[] }>("/api/chat/truncate", { from: id })).messages; }
    catch (e) { toast(errorText(e), undefined, true); return null; }
  };
  const removeMessage = async (id: string) => {
    try { setMsgs((await api.del<{ messages: ChatMsg[] }>(`/api/chat/${id}`)).messages); }
    catch (e) { toast(errorText(e), undefined, true); }
  };
  const editMessage = async (m: ChatMsg) => {
    const left = await truncate(m.id);
    if (left) { setMsgs(left); setDraft(m.content); }
  };
  const shown = msgs.filter((m) => m.role !== "tool");
  const retryMessage = async (m: ChatMsg) => {
    let at = shown.findIndex((x) => x.id === m.id) - 1;
    while (at >= 0 && shown[at].role !== "user") at--;
    if (at < 0) return;
    const prompt = shown[at];
    const left = await truncate(prompt.id);
    if (left) { setMsgs(left); send(prompt.content); }
  };
  const lastUser = [...shown].reverse().find((m) => m.role === "user");
  const turns = fold(shown.slice(-40));

  const segInline = box.w >= 440;
  const segBelow = !segInline && box.h >= 300;
  const startersBelow = box.h >= 420;
  const starters = <div class="chat-starters">{STARTERS.map((s) => <button class="suggest" key={s} disabled={!ready || busy} onClick={() => send(s)}>{s}</button>)}</div>;
  const under = (e: MouseEvent, dx = 0) => { const r = (e.currentTarget as HTMLElement).getBoundingClientRect(); return { x: dx ? r.right - dx : r.left, y: r.bottom + 4 }; };

  return (
    <>
      <div class="chat-head">
        <button class="chat-model" data-menu-trigger="1" title={`Model and effort · ${b.ai.provider || "no provider"} · ${b.ai.model || "no model"}`}
          onClick={(e) => { setMenu(null); setModelMenu(modelMenu ? null : under(e)); }}>
          <span class="dot" style={{ background: "var(--purple)" }} /><span class="mono ell">{b.ai.model || "no model"}</span>
        </button>
        {segInline && <ModeSeg />}
        <div class="chat-head-actions">
          <IconButton icon="maximize" label="Open full chat" onClick={() => openAssistant()} />
          <IconButton icon="more" label="Chat options" menuTrigger onClick={(e) => { setModelMenu(null); setMenu(menu ? null : under(e, 200)); }} />
        </div>
      </div>
      {segBelow && <div class="chat-mode"><ModeSeg /></div>}
      {modelMenu && <Menu at={modelMenu} onClose={() => setModelMenu(null)} items={[
        { label: `${b.ai.provider || "No provider"} · ${b.ai.model || "no model"}`, disabled: true },
        { label: "", divider: true },
        ...(["low", "medium", "high"] as const).map((v) => ({
          label: `Effort: ${v[0].toUpperCase()}${v.slice(1)}${(b.settings.ai_effort || "high") === v ? "  ✓" : ""}`,
          onClick: () => { run(() => api.patch("/api/settings", { ai_effort: v }), `Effort set to ${v}`); refresh(); },
        })),
        { label: "", divider: true },
        { label: "Change provider or model…", onClick: () => openPop("settings", { section: "Assistant" }) },
      ]} />}
      {menu && <Menu at={menu} onClose={() => setMenu(null)} items={[
        { label: "Open full chat", onClick: () => openAssistant() },
        { label: "", divider: true },
        ...(segInline || segBelow ? [] : [
          ...AI_MODES.map((m) => ({ label: `${m.label}${aiMode() === m.id ? "  ✓" : ""}`, onClick: () => { setAiMode(m); } })),
          { label: "", divider: true },
        ]),
        { label: "New chat", disabled: !msgs.length, reason: "No conversation yet", onClick: () => ask("Start a new chat?", "Clears this conversation. Changes already applied to your ledger stay.", "New chat", async () => { await api.del("/api/chat"); setMsgs([]); refresh(); toast("New chat"); }, true) },
        { label: "Copy conversation", disabled: !msgs.length, reason: "No conversation yet", onClick: () => copy(msgs.map((m) => `${m.role === "user" ? "You" : "Assistant"}: ${m.content}`).join("\n\n")) },
        { label: toolsOpen ? "Hide tools" : "Manage tools", onClick: openTools },
        { label: "Assistant settings", onClick: () => openPop("settings", { section: "Assistant" }) },
      ]} />}
      {/* The tool list takes the log's place, so it has room at every size. */}
      {toolsOpen ? (
        <div class="chat-tools tk-scroll">
          <div class="chat-tools-head"><span class="label">Tools</span><button class="link-btn" onClick={() => setToolsOpen(false)}>Done</button></div>
          {tools === null ? <span class="label"><span class="spin" /> Loading tools</span> : tools.map((t) => (
            <div class="chat-tool" key={t.name}>
              <div class="col" style={{ gap: 1, minWidth: 0 }}><span class="mono ell" style={{ fontSize: 12 }} title={t.name}>{t.name}</span><span class="tk-sub" title={t.description}>{t.description}</span></div>
              <span class={`tool-badge ${t.write ? "w" : "r"}`}>{t.write ? "Edits" : "Reads"}</span>
              <Toggle checked={t.on} label="" ariaLabel={t.name} onChange={(v) => setTool(t.name, v)} />
            </div>
          ))}
        </div>
      ) : (
      <div ref={logRef} class="tk-scroll chat-log">
        {turns.length === 0 && !busy && <div class="sec">{ready ? "Ask about your money. Answers come from your ledger." : "Connect a provider to start chatting."}</div>}
        {!ready && <button class="link-btn" onClick={() => openPop("settings", { section: "Assistant" })}>Open assistant settings</button>}
        {turns.length === 0 && !busy && ready && !startersBelow && starters}
        {turns.map((t, i) => t.role === "user" ? (
          <div class="chat-user" key={t.m.id}>
            <Markdown text={t.m.content} />
            <div class="chat-acts end">
              <button class="link-btn" disabled={busy} onClick={() => editMessage(t.m)}>Edit</button>
              <button class="link-btn" onClick={() => copy(t.m.content)}>Copy</button>
              <button class="link-btn" disabled={busy} onClick={() => removeMessage(t.m.id)}>Delete</button>
            </div>
          </div>
        ) : (
          <div class="chat-ai" key={t.m?.id ?? `turn-${i}`}>
            {t.calls.length > 0 && (
              <details class="disc">
                <summary>Used {t.calls.length} tool{t.calls.length === 1 ? "" : "s"}{toolNames(t.calls) ? ` · ${toolNames(t.calls)}` : ""}</summary>
                <pre>{JSON.stringify(t.calls, null, 2)}</pre>
              </details>
            )}
            {t.thinking && <details class="disc"><summary>Thinking</summary><pre>{t.thinking}</pre></details>}
            {t.m?.content.trim()
              ? <Markdown text={t.m.content} />
              : !t.m && <span class="label">No reply was saved. <button class="link-btn" onClick={() => openAssistant()}>Open the full chat</button></span>}
            {t.m && (
              <div class="chat-acts">
                <button class="link-btn" onClick={() => t.m && copy(t.m.content)}>Copy</button>
                <button class="link-btn" disabled={busy} onClick={() => t.m && retryMessage(t.m)}>Retry</button>
                <button class="link-btn" disabled={busy} onClick={() => t.m && removeMessage(t.m.id)}>Delete</button>
              </div>
            )}
          </div>
        ))}
        <Proposals />
        {busy && <div class="row"><span class="spin" /><span class="label">Working on it</span><button class="link-btn" onClick={stop}>Stop</button></div>}
        {err && <div class="label" style={{ color: "var(--negative)" }}>{err}</div>}
      </div>
      )}
      {startersBelow && starters}
      {box.h >= 260 && <div class="label" style={{ flex: "none" }}>AI can be wrong; not financial advice.</div>}
      <div class="composer-box">
        <button class="chat-plus" aria-label="Tools" title="Tools" onClick={openTools}>+</button>
        <input value={draft} disabled={!ready} data-chat-input placeholder={!ready ? "No provider yet" : box.w >= 360 ? "Ask, or tell me what to change" : "Ask…"} aria-label="Ask the assistant"
          onInput={(e) => setDraft((e.target as HTMLInputElement).value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(draft); return; }
            if (e.key === "ArrowUp" && !draft && lastUser) { e.preventDefault(); setDraft(lastUser.content); }
            if (e.key === "Escape" && busy) { e.stopPropagation(); stop(); }
          }} />
        {busy ? <button class="send" aria-label="Stop" onClick={stop}><span style={{ fontSize: 11 }}>Stop</span></button>
          : <button class="send" aria-label="Send" disabled={!ready || !draft.trim()} onClick={() => send(draft)}><Icon name="send" size={16} /></button>}
      </div>
    </>
  );
}
