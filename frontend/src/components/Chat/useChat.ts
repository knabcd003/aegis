import { useCallback, useEffect, useState } from 'react';
import { API, OFFLINE, refreshPages } from '@/components/Runs/runs';

export interface Lookup {
  tool: string;
  args: Record<string, unknown>;
  ok: boolean;
  result: string;
}

export interface Draft {
  id: string;
  pipeline: string;
  title: string;
  hypothesis: string;
  edit: string[];
  state: 'ready' | 'testing' | 'done' | 'outdated';
  needs?: number;
  attempt?: number;
  note?: string;
  result: { decision: string; reason: string; run_id: string | null } | null;
}

export type ChatMessage =
  | { role: 'user'; at: string; text: string }
  | { role: 'assistant'; at: string; text: string; failed: boolean; model: string | null; warning: string | null; lookups: Lookup[] }
  | { role: 'draft'; at: string; draft: Draft };

export interface Chat {
  id: string;
  title: string;
  doing: string | null;
  messages: ChatMessage[];
}

const testing = (c: Chat | null) => !!c?.messages.some((m) => m.role === 'draft' && m.draft.state === 'testing');

const SAVED = 'aegis-chat';

async function call<T>(path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(API + path, body === undefined ? undefined : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  } catch {
    throw new Error(OFFLINE);
  }
  const answer = await r.json();
  if (!r.ok) throw Object.assign(new Error(typeof answer.detail === 'string' ? answer.detail : `The server answered ${r.status}.`), { status: r.status });
  return answer;
}

/** One conversation. It is saved on the server, so it carries on after a reload. */
export function useChat() {
  const [id, setId] = useState(() => localStorage.getItem(SAVED));
  const [chat, setChat] = useState<Chat | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const current = chat?.id === id ? chat : null;
  const busy = !!current && (current.doing !== null || testing(current));

  const open = useCallback((next: string | null) => {
    if (next) localStorage.setItem(SAVED, next); else localStorage.removeItem(SAVED);
    setId(next);
    setError(null);
  }, []);

  useEffect(() => {
    if (!id || (current && !busy)) return;
    let stopped = false;
    const load = () => call<Chat>(`/chats/${id}`)
      .then((c) => { if (stopped) return; if (testing(current) && !testing(c)) refreshPages(); setChat(c); setError(null); })
      .catch((e: Error & { status?: number }) => { if (!stopped) { if (e.status === 404) open(null); else setError(e.message); } });
    if (!current) load();
    const timer = setInterval(load, 1500);
    return () => { stopped = true; clearInterval(timer); };
  }, [id, current, busy, open]);

  const post = async (path: string, body: unknown) => {
    setSending(true);
    setError(null);
    try {
      const c = await call<Chat>(path, body);
      setChat(c);
      open(c.id);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setSending(false);
    }
  };

  return {
    chat: current, error, open, loading: !!id && !current && !error, sending,
    send: (text: string, page: Record<string, string>, fast: boolean) => post(id ? `/chats/${id}/messages` : '/chats', { text, page, fast }),
    test: (draft: string) => post(`/chats/${id}/drafts/${draft}/test`, {}),
  };
}
