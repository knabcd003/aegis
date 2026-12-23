import { useEffect, useRef, useState } from 'react';
import Markdown from 'react-markdown';
import { Link, matchPath, useLocation } from 'react-router-dom';
import remarkGfm from 'remark-gfm';
import { useApi, when } from '@/components/Runs/runs';
import { DraftCard } from './DraftCard';
import { useChat, type Lookup } from './useChat';

const LOOKED_AT: Record<string, string> = {
  pipelines: 'All pipelines', pipeline: 'The pipeline', accuracy: 'Accuracy against the market', run: 'The run',
  step: 'A step', picks: 'Picks', library: 'The library', draft_change: 'Drafting a change',
};

function usePage(): Record<string, string> {
  const { pathname, search } = useLocation();
  const pipeline = matchPath('/pipelines/:id', pathname)?.params.id;
  const run = matchPath('/runs/:id/*', pathname)?.params.id;
  const q = new URLSearchParams(search);
  const found = { pipeline, run, step: q.get('step'), decision_time: run && q.get('at'), following: q.get('follow') };
  return Object.fromEntries(Object.entries(found).filter((x): x is [string, string] => !!x[1]));
}

function suggestions(page: Record<string, string>) {
  if (page.step) return ['What does this step do?', 'Does anything look wrong with its data?'];
  if (page.run) return ['What happened in this run?', 'Why did it not beat the market?'];
  if (page.pipeline) return ['Where does this pipeline stand?', 'What has been tried, and what did we learn?', 'Suggest one change worth testing'];
  return ['Which pipelines do I have, and is any of them working?', 'What should I look at next?'];
}

/** Only links inside Aegis work, and pictures are dropped, so an answer can never contact another site. */
function Answer({ text }: { text: string }) {
  return (
    <div className="space-y-3 break-words leading-relaxed [&_code]:text-[13px] [&_h1]:font-medium [&_h2]:font-medium [&_h3]:font-medium [&_li]:my-1 [&_ol]:list-decimal [&_ol]:pl-5 [&_td]:border-t [&_td]:border-white/10 [&_td]:py-1.5 [&_td]:pr-4 [&_th]:py-1.5 [&_th]:pr-4 [&_th]:text-left [&_th]:font-normal [&_th]:text-[#a5a59f] [&_ul]:list-disc [&_ul]:pl-5">
      <Markdown remarkPlugins={[remarkGfm]} disallowedElements={['img']} components={{
        a: ({ href, children }) => (href && /^\/(?!\/)/.test(href) ? <Link to={href} className="underline decoration-white/30 underline-offset-4 hover:decoration-white">{children}</Link> : <>{children}</>),
        table: ({ children }) => <div className="overflow-x-auto"><table className="text-[13px]">{children}</table></div>,
        pre: ({ children }) => <pre className="overflow-x-auto rounded-lg bg-[#0e0e0c] p-3">{children}</pre>,
      }}>{text}</Markdown>
    </div>
  );
}

function Sources({ lookups }: { lookups: Lookup[] }) {
  if (!lookups.length) return null;
  return (
    <details className="text-[13px]">
      <summary className="cursor-pointer text-[#a5a59f] hover:text-[#e5e2de]">What it looked at ({lookups.length})</summary>
      <ul className="mt-2 space-y-2">
        {lookups.map((l, i) => (
          <li key={i}>
            <details>
              <summary className="cursor-pointer text-[#c9c7c2]">{LOOKED_AT[l.tool] ?? l.tool}{l.ok ? '' : ' (not found)'} <span className="text-[#a5a59f]">{Object.values(l.args).filter(Boolean).join(', ')}</span></summary>
              <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-[#0e0e0c] p-3 text-[12px] text-[#c9c7c2]">{l.result}</pre>
            </details>
          </li>
        ))}
      </ul>
    </details>
  );
}

function PastChats({ onOpen }: { onOpen: (id: string) => void }) {
  const { data, error } = useApi<{ id: string; title: string; at: string }[]>('/chats');
  if (error) return <p role="alert" className="text-sm text-[#ffb4ab]">{error}</p>;
  if (data?.length === 0) return <p className="text-sm text-[#a5a59f]">No conversations yet.</p>;
  return (
    <ul className="divide-y divide-white/10">
      {data?.map((c) => (
        <li key={c.id}><button onClick={() => onOpen(c.id)} className="w-full py-3 text-left text-sm hover:bg-white/[0.03]">{c.title}<span className="block text-[13px] text-[#a5a59f]">{when(c.at)}</span></button></li>
      ))}
    </ul>
  );
}

const iconButton = 'rounded-lg p-2 hover:bg-white/5';
const icon = 'material-symbols-outlined block text-[20px]';

function Conversation({ onClose }: { onClose: () => void }) {
  const page = usePage();
  const { chat, error, loading, sending, open, send, test } = useChat();
  const [text, setText] = useState('');
  const [fast, setFast] = useState(false);
  const [past, setPast] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const count = chat?.messages.length ?? 0;
  const waiting = sending || !!chat?.doing;
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }); }, [count, chat?.doing, past]);

  const submit = async (words: string) => {
    if (!words.trim() || waiting || loading) return;
    if (await send(words, page, fast)) setText('');
  };

  return (
    <aside aria-label="Ask Aegis" className="fixed inset-y-0 right-0 z-[60] flex w-full flex-col border-l border-white/10 bg-surface font-body text-on-surface sm:w-[420px]">
      <header className="flex items-center justify-between border-b border-white/10 px-4 py-3">
        <h2 className="font-headline text-xl font-light">{past ? 'Past conversations' : 'Ask Aegis'}</h2>
        <div className="flex">
          <button onClick={() => { open(null); setPast(false); }} aria-label="New conversation" title="New conversation" className={iconButton}><span aria-hidden className={icon}>add</span></button>
          <button onClick={() => setPast(!past)} aria-pressed={past} aria-label="Past conversations" title="Past conversations" className={iconButton}><span aria-hidden className={icon}>history</span></button>
          <button onClick={onClose} aria-label="Close" title="Close" className={iconButton}><span aria-hidden className={icon}>close</span></button>
        </div>
      </header>
      {/* On a phone the panel covers the page, so following a link has to close it */}
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5" onClick={(e) => { if (window.innerWidth < 640 && (e.target as Element).closest('a')) onClose(); }}>
        {past ? <PastChats onOpen={(id) => { open(id); setPast(false); }} /> : (
          <div className="space-y-6 text-sm">
            {loading && <p className="text-[#a5a59f]">Loading…</p>}
            {!chat && !loading && (
              <div className="space-y-4">
                <p className="text-[#c9c7c2]">Ask about anything you see, or say what you want to try. It can look things up and draft changes. Only you can start a test.</p>
                <ul className="space-y-2">{suggestions(page).map((s) => <li key={s}><button disabled={waiting} onClick={() => submit(s)} className="w-full rounded-lg border border-white/15 px-3 py-2 text-left hover:border-white/40">{s}</button></li>)}</ul>
              </div>
            )}
            {chat?.messages.map((m, i) => (
              m.role === 'draft' ? <DraftCard key={m.draft.id} draft={m.draft} disabled={waiting} onTest={() => test(m.draft.id)} />
                : m.role === 'user' ? <p key={i} className="ml-8 whitespace-pre-wrap break-words rounded-xl bg-white/[0.06] px-4 py-3">{m.text}</p>
                  : <div key={i} className="space-y-3">{m.failed ? <p role="alert" className="text-[#ffb4ab]">{m.text}</p> : <Answer text={m.text} />}{m.warning && <p role="note" className="rounded-lg border border-[#ffb59e]/40 px-3 py-2 text-[13px] text-[#ffb59e]">{m.warning}</p>}<Sources lookups={m.lookups} /></div>
            ))}
            {chat?.doing && <p role="status" className="animate-pulse text-[#a5a59f] motion-reduce:animate-none">{chat.doing}…</p>}
            <div ref={end} />
          </div>
        )}
      </div>
      {!past && (
        <form className="space-y-2 border-t border-white/10 p-4" onSubmit={(e) => { e.preventDefault(); submit(text); }}>
          {error && <p role="alert" className="text-sm text-[#ffb4ab]">{error}</p>}
          <div className="flex items-end gap-2">
            <textarea value={text} maxLength={4000} rows={2} aria-label="Your message" placeholder="Ask a question or describe an idea" autoFocus onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(text); } }}
              className="min-w-0 flex-1 resize-none rounded-lg border border-white/15 bg-[#0e0e0c] px-3 py-2 text-sm placeholder:text-[#8e8e88] focus:border-[#ffb59e] focus:outline-none" />
            <button disabled={waiting || loading || !text.trim()} aria-label="Send" className="rounded-lg bg-[#ffb59e] p-2.5 text-[#3a1206] hover:bg-[#ffc7b5] disabled:opacity-40"><span aria-hidden className={icon}>arrow_upward</span></button>
          </div>
          <label className="flex items-center gap-2 text-[13px] text-[#a5a59f]"><input type="checkbox" checked={fast} onChange={(e) => setFast(e.target.checked)} className="accent-[#ffb59e]" />Use the paid model, which spends OpenRouter credit</label>
        </form>
      )}
    </aside>
  );
}

/** Wraps every page, so the conversation stays open while you move around. */
export function ChatPanel({ children }: { children: React.ReactNode }) {
  const [shown, setShown] = useState(false);
  return (
    <>
      <div className={shown ? 'xl:pr-[420px]' : ''}>{children}</div>
      {shown ? <Conversation onClose={() => setShown(false)} /> : (
        <button onClick={() => setShown(true)} className="fixed bottom-5 right-5 z-30 flex items-center gap-2 rounded-full bg-[#ffb59e] px-5 py-3 font-body text-sm font-medium text-[#3a1206] shadow-lg hover:bg-[#ffc7b5]">
          <span aria-hidden className={icon}>chat</span>Ask
        </button>
      )}
    </>
  );
}
