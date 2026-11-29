import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { AnswerOut, ProposalOut } from "../api/types";
import { useAuth } from "../auth/AuthProvider";
import { ProposalCard } from "../components/ProposalCard";

interface Turn {
  question: string;
  answer?: AnswerOut;
  error?: string;
  feedback?: "up" | "down";
}

function citationLink(ref: string): string | null {
  if (ref.startsWith("payout:")) return "/payouts";
  if (ref.startsWith("exception:")) return "/exceptions";
  if (ref.startsWith("order:")) return "/ledger";
  return null;
}

export function Copilot() {
  const { me } = useAuth();
  const suggestions = useQuery({ queryKey: ["suggestions"], queryFn: () => api<string[]>("/copilot/suggestions") });
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [key, setKey] = useState(() => sessionStorage.getItem("kita_claude_key") ?? "");
  const [token, setToken] = useState<string | null>(null);
  // Pending suggestions from earlier visits; ones from this visit show under their answer.
  const pending = useQuery({ queryKey: ["proposals"], queryFn: () => api<ProposalOut[]>("/copilot/proposals") });
  const shownHere = new Set(turns.flatMap((t) => t.answer?.proposals.map((p) => p.id) ?? []));
  const earlier = (pending.data ?? []).filter((p) => !shownHere.has(p.id));

  const ask = useMutation({
    mutationFn: (question: string) => api<AnswerOut>("/copilot/ask", { method: "POST", body: JSON.stringify({ question }) }),
    onMutate: (question) => setTurns((t) => [...t, { question }]),
    onSuccess: (answer) => setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, answer } : x))),
    onError: (e) => setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, error: e instanceof ApiError ? e.detail : "Something went wrong." } : x))),
  });

  async function rate(i: number, value: "up" | "down") {
    const msg = turns[i].answer;
    if (!msg) return;
    await api(`/copilot/messages/${msg.message_id}/feedback`, { method: "POST", body: JSON.stringify({ feedback: value, note: "" }) });
    setTurns((t) => t.map((x, j) => (j === i ? { ...x, feedback: value } : x)));
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    const q = draft.trim();
    if (q.length >= 3) {
      ask.mutate(q);
      setDraft("");
    }
  }

  function saveKey(value: string) {
    setKey(value);
    if (value) sessionStorage.setItem("kita_claude_key", value);
    else sessionStorage.removeItem("kita_claude_key");
  }

  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">
        <h1 className="text-2xl font-semibold">Copilot</h1>
        <p className="text-sm muted">
          Ask about your sales, payouts, fees, deposits and withholding. Every peso amount comes from your ledger through a tool, and answers cite their sources. The copilot can't change anything: it can only suggest a change for you to approve.
        </p>
        {turns.length === 0 && (
          <div className="flex flex-wrap gap-2">
            {suggestions.data?.map((s) => (
              <button key={s} className="btn-ghost py-1 text-left" onClick={() => ask.mutate(s)} disabled={ask.isPending}>
                {s}
              </button>
            ))}
          </div>
        )}
        <ol className="space-y-4">
          {turns.map((t, i) => (
            <li key={i} className="space-y-2">
              <p className="ml-auto w-fit max-w-[85%] rounded-xl bg-kita-600 px-3 py-2 text-sm text-white">{t.question}</p>
              {!t.answer && !t.error && <p className="text-sm muted">Checking your ledger…</p>}
              {t.error && <p role="alert" className="text-sm text-red-700">{t.error}</p>}
              {t.answer && (
                <div className="card space-y-2 text-sm">
                  <p className="whitespace-pre-line">{t.answer.text}</p>
                  {t.answer.proposals.length > 0 && (
                    <div className="space-y-2">
                      {t.answer.proposals.map((p) => (
                        <ProposalCard key={p.id} proposal={p} />
                      ))}
                    </div>
                  )}
                  {t.answer.unsupported_amounts.length > 0 && (
                    <p className="text-xs text-amber-800">
                      Couldn't verify {t.answer.unsupported_amounts.join(", ")} against your ledger. Treat with care.
                    </p>
                  )}
                  {t.answer.citations.length > 0 && (
                    <ul className="flex flex-wrap gap-1.5">
                      {t.answer.citations.map((c) => {
                        const to = citationLink(c.ref);
                        return (
                          <li key={c.ref} className="rounded bg-stone-100 px-2 py-0.5 text-xs">
                            {to ? <Link to={to} className="text-kita-700 hover:underline">{c.label}</Link> : c.label}
                          </li>
                        );
                      })}
                    </ul>
                  )}
                  {t.answer.steps.length > 0 && (
                    <details className="text-xs muted">
                      <summary>How it answered ({t.answer.steps.length} tool calls)</summary>
                      <ul className="mt-1 space-y-1">
                        {t.answer.steps.map((s, j) => (
                          <li key={j}>
                            <code>{s.tool}</code> {s.ok ? "" : "(refused)"} <span className="break-all">{JSON.stringify(s.args)}</span>
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                  <div className="flex items-center gap-2 text-xs muted">
                    <span>{t.answer.cached ? "Saved answer" : t.answer.route}</span>
                    <button aria-label="Good answer" className={t.feedback === "up" ? "text-kita-700" : ""} onClick={() => void rate(i, "up")}>👍</button>
                    <button aria-label="Bad answer" className={t.feedback === "down" ? "text-red-700" : ""} onClick={() => void rate(i, "down")}>👎</button>
                  </div>
                </div>
              )}
            </li>
          ))}
        </ol>
        <form onSubmit={submit} className="flex gap-2">
          <input className="field flex-1" placeholder="Ask about your money…" value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={500} aria-label="Question" />
          <button className="btn-primary" disabled={ask.isPending}>Ask</button>
        </form>
      </div>

      <aside className="space-y-4">
        {earlier.length > 0 && (
          <section className="card space-y-2 text-sm">
            <h2 className="font-medium">Waiting for your approval</h2>
            {earlier.map((p) => (
              <ProposalCard key={p.id} proposal={p} />
            ))}
          </section>
        )}
        <section className="card space-y-2 text-sm">
          <h2 className="font-medium">Which model answers?</h2>
          <p className="muted">
            Kita costs nothing to run: it uses a local model when one is available{me?.is_demo ? ", or a free hosted model on this synthetic demo data" : ""}. Paste your own Claude API key to use Claude for this browser tab only. It's never stored on Kita's servers.
          </p>
          <input className="field w-full" type="password" placeholder="sk-ant-… (optional)" value={key} onChange={(e) => saveKey(e.target.value)} aria-label="Claude API key" autoComplete="off" />
        </section>
        {!me?.is_demo && (
          <section className="card space-y-2 text-sm">
            <h2 className="font-medium">Use Kita from another AI assistant</h2>
            <p className="muted">Kita runs as an MCP server with the same read-only tools. Create a token and set it as KITA_MCP_TOKEN.</p>
            {token ? (
              <code className="block break-all rounded bg-stone-100 p-2 text-xs">{token}</code>
            ) : (
              <button className="btn-ghost py-1" onClick={() => void api<{ token: string }>("/mcp/tokens", { method: "POST" }).then((r) => setToken(r.token))}>
                Create MCP token
              </button>
            )}
          </section>
        )}
      </aside>
    </div>
  );
}
