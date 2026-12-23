// The assistant popout (§11.1): stored history, tool rounds, Thinking, composer.
import { useEffect, useRef, useState } from "preact/hooks";
import { api } from "../api";
import { Banner, Busy, Button, Icon, IconButton, Markdown, Menu, Popout, Proposals, ask } from "../components/ui";
import { boot, errorText, openPop, refresh, toast, closePop, type Pop } from "../state";

interface Msg { id: string; role: "user" | "assistant" | "tool"; content: string; thinking: string; tool_calls: any[]; at: string | null }

const callName = (c: any) => c?.name ?? c?.function?.name ?? "tool";
const callArgs = (c: any) => c?.arguments ?? c?.input ?? c?.function?.arguments ?? {};

function Turn({ m, results }: { m: Msg; results: Msg[] }) {
  const calls = m.tool_calls ?? [];
  return (
    <div class="msg assistant">
      {calls.length > 0 && (
        <details class="disc">
          <summary>Used {calls.length} tool{calls.length === 1 ? "" : "s"} · {[...new Set(calls.map(callName))].join(", ")}</summary>
          {calls.map((c, i) => {
            const res = results.find((r) => r.tool_calls?.[0]?.tool_call_id && r.tool_calls[0].tool_call_id === (c.id ?? c.tool_call_id));
            const isErr = !!res?.tool_calls?.[0]?.is_error;
            return (
              <div key={i} style={{ marginBottom: 6 }}>
                <b>{callName(c)}</b>{isErr && <span class="neg"> · error</span>}
                <pre>{JSON.stringify(callArgs(c), null, 2)}</pre>
                {res && <pre class={isErr ? "neg" : ""}>{res.content.length > 1800 ? res.content.slice(0, 1800) + "…" : res.content}</pre>}
              </div>
            );
          })}
        </details>
      )}
      {m.thinking && <details class="disc"><summary>Thinking</summary><pre>{m.thinking}</pre></details>}
      {m.content.trim() && <Markdown text={m.content} />}
    </div>
  );
}

export function ChatPop({ pop }: { pop: Pop }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [total, setTotal] = useState(0);
  const [limit, setLimit] = useState(60);
  const [draft, setDraft] = useState(pop.props?.autosend ? "" : pop.props?.prompt ?? "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [lastSent, setLastSent] = useState("");
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const sentAuto = useRef(false);
  const stopRef = useRef<AbortController | null>(null);
  const ai = boot.value?.ai;
  const ready = !!ai?.configured;

  const load = async (n = limit) => {
    const r = await api.get<{ total: number; messages: Msg[] }>(`/api/chat?limit=${n}`);
    setMsgs(r.messages); setTotal(r.total);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);
  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [msgs.length, busy]);

  const send = async (text: string) => {
    if (!text.trim() || busy) return;
    setBusy(true); setErr(null); setLastSent(text);
    setMsgs((m) => [...m, { id: "pending", role: "user", content: text, thinking: "", tool_calls: [], at: null }]);
    const ctrl = new AbortController();
    stopRef.current = ctrl;
    try {
      const context = pop.props?.context;
      const r = await api.post<{ total: number; messages: Msg[] }>("/api/chat", { message: text, context }, ctrl.signal);
      setMsgs(r.messages); setTotal(r.total); setDraft(""); refresh();
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") {
        // The mockup's Stop: waiting ends, the question stays, and the draft is clear.
        setMsgs((m) => [...m, { id: `stopped-${Date.now()}`, role: "assistant", content: "Stopped.", thinking: "", tool_calls: [], at: null }]);
      } else {
        setErr(errorText(e)); setDraft(text); await load().catch(() => {});
      }
    } finally { stopRef.current = null; setBusy(false); }
  };
  const stop = () => stopRef.current?.abort();
  const copyAll = () => {
    const text = msgs.map((m) => `${m.role === "user" ? "You" : "Assistant"}: ${m.content}`).join("\n\n");
    navigator.clipboard?.writeText(text).then(() => toast("Copied"), () => toast("Could not copy", undefined, true));
  };
  useEffect(() => {
    if (pop.props?.autosend && pop.props?.prompt && !sentAuto.current && ready) { sentAuto.current = true; send(pop.props.prompt); }
  }, [ready]);

  // Pair each assistant turn with the tool rows that follow it.
  const items: { m: Msg; results: Msg[] }[] = [];
  for (const m of msgs) {
    if (m.role === "tool") items[items.length - 1]?.results.push(m);
    else items.push({ m, results: [] });
  }
  const statusWord = !ai ? "" : ai.configured ? "Configured" : ai.reason?.includes("key") ? "No key" : "Not set up";
  return (
    <Popout title="Assistant" id={pop.id} side="right" width={560}
      actions={<><span class="label ell" style={{ maxWidth: 200 }}>{ai?.provider ? `${ai.provider} · ${ai.model || "no model"}` : "No provider"} · <Chip2 ok={ready}>{statusWord}</Chip2></span>
        <IconButton icon="more" label="Assistant menu" menuTrigger onClick={(e) => { if (menu) { setMenu(null); return; } const r = (e.currentTarget as HTMLElement).getBoundingClientRect(); setMenu({ x: r.right - 200, y: r.bottom + 4 }); }} /></>}>
      {menu && <Menu at={menu} onClose={() => setMenu(null)} items={[
        { label: "New chat", disabled: !msgs.length, reason: "No conversation yet", onClick: () => ask("Start a new chat?", "Clears this conversation. Changes already applied to your ledger stay.", "New chat", async () => { await api.del("/api/chat"); await load(); refresh(); toast("New chat"); }, true) },
        { label: "Copy conversation", disabled: !msgs.length, reason: "No conversation yet", onClick: copyAll },
        { label: "Assistant settings", onClick: () => openPop("settings", { section: "Assistant" }) },
      ]} />}
      <div class="pop-body" style={{ gap: 14 }}>
        {total > msgs.length && <Button small kind="ghost" onClick={() => { const n = limit + 60; setLimit(n); load(n); }}>Load earlier</Button>}
        {items.length === 0 && !busy && <div class="sec">Ask about your money. The assistant can read your ledger, and with ledger edits allowed it can categorise transactions and add notes.</div>}
        {items.map(({ m, results }) => m.role === "user" ? <div class="msg user" key={m.id}><Markdown text={m.content} /></div> : <Turn key={m.id} m={m} results={results} />)}
        {busy && <div class="msg assistant"><Busy>Waiting for the assistant…</Busy></div>}
        <Proposals />
        {err && <Banner kind="err" action={<Button small onClick={() => send(lastSent || draft)}>Retry</Button>}>The provider returned: {err}</Banner>}
        <div class="label">AI can be wrong. Verify figures before acting; this is not financial advice.</div>
        <div ref={endRef} />
      </div>
      <div class="composer">
        <textarea rows={1} data-dirty={(!busy && !!draft.trim() && draft !== pop.props?.prompt) || undefined} value={draft} disabled={!ready || busy} aria-label="Message" placeholder={ready ? "Ask anything. Enter sends, Shift+Enter adds a line." : (ai?.reason ?? "No provider is configured.")}
          onInput={(e) => { const t = e.target as HTMLTextAreaElement; setDraft(t.value); t.style.height = "auto"; t.style.height = Math.min(160, t.scrollHeight) + "px"; }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(draft); return; }
            if (e.key === "ArrowUp" && !draft.trim()) {
              const last = [...msgs].reverse().find((m) => m.role === "user");
              if (last) { e.preventDefault(); setDraft(last.content); }
            }
            if (e.key === "Escape" && busy) { e.stopPropagation(); stop(); }
          }} />
        {busy ? <Button small onClick={stop}>Stop</Button> : <IconButton icon="send" label="Send" disabled={!ready || !draft.trim()} onClick={() => send(draft)} />}
      </div>
      {!ready && <div style={{ padding: "0 20px 12px" }}><button class="link-btn" onClick={() => openPop("settings", { section: "Assistant" })}>Open assistant settings</button></div>}
    </Popout>
  );
}
const Chip2 = ({ ok, children }: { ok: boolean; children: any }) => <span class={ok ? "pos" : "warn"}>{children}</span>;
