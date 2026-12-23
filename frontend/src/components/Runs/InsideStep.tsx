import { ConnectionData } from '@/components/Runs/ConnectionData';
import { StepInfo } from '@/components/Runs/StepInfo';
import { KIND } from '@/components/Runs/layout';
import { show, stepTitle, useApi, when, words, type Look, type RunDetail, type StepInside } from '@/components/Runs/runs';

const TABS = { about: 'What it does', in: 'What came in', out: 'What came out', time: 'Over time', code: 'Code' };
export type Tab = keyof typeof TABS;

/** One line per column: how its values are spread, or which are most common. */
function Columns({ look }: { look: Look }) {
  return (
    <dl className="divide-y divide-white/5 text-[13px]">
      {look.columns.map((c) => {
        const top = Math.max(...(c.bars ?? [1]));
        return (
          <div key={c.name} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)] items-center gap-4 py-2">
            <dt className="truncate" title={c.name}>{words(c.name)}{!!c.missing && <span className="block text-[12px] text-[#ffb59e]">{c.missing.toLocaleString()} empty</span>}</dt>
            <dd className="text-[#c9c7c2]">
              {c.bars && c.low !== c.high && (
                <div className="flex h-7 items-end gap-px" aria-hidden>
                  {c.bars.map((n, i) => <span key={i} className="flex-1 bg-[#accec5]" style={{ height: n ? `${Math.max(6, (n / top) * 100)}%` : 0 }} />)}
                </div>
              )}
              {c.low !== undefined && (c.low === c.high ? `Always ${show(c.low)}` : (
                <div className="flex justify-between tabular-nums"><span>{show(c.low)}</span><span className="text-[#a5a59f]">middle {show(c.middle!)}</span><span>{show(c.high!)}</span></div>
              ))}
              {c.first && `${when(c.first)} to ${when(c.last!)}`}
              {c.low === undefined && !c.first && (c.common
                ? <span className="line-clamp-2">{c.common.map((v) => `${v.value} (${v.count.toLocaleString()})`).join(', ')}{c.distinct! > c.common.length && ` and ${(c.distinct! - c.common.length).toLocaleString()} more`}</span>
                : c.distinct ? `${c.distinct.toLocaleString()} different values` : 'Empty')}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

function History({ step, at, onMove }: { step: StepInside; at: string; onMove: (at: string) => void }) {
  if (!step.history.length) return <p className="text-sm text-[#a5a59f]">There is no record of this step over time.</p>;
  const top = Math.max(1, ...step.history.map((h) => h.rows));
  const here = step.history.find((h) => h.at === at);
  const waited = step.history.filter((h) => h.status === 'warmup').length;
  return (
    <div className="space-y-3 text-sm">
      <p className="text-[#a5a59f]">Rows at each decision time, from 0 to {top.toLocaleString()}. Click a bar to go to that time.</p>
      <div className="flex h-44 items-end gap-px border-b border-white/15">
        {step.history.map((h) => (
          <button key={h.at} onClick={() => onMove(h.at)} title={`${when(h.at)}: ${h.rows.toLocaleString()} rows`} aria-label={`${when(h.at)}: ${h.rows.toLocaleString()} rows`} className="group flex h-full flex-1 items-end">
            <span className={`w-full ${h.at === at ? 'bg-[#ffb59e]' : 'bg-[#5f7a73] group-hover:bg-[#accec5]'}`} style={{ height: `${Math.max(h.rows ? 1.5 : 0, (h.rows / top) * 100)}%` }} />
          </button>
        ))}
      </div>
      <div className="flex justify-between text-[13px] text-[#a5a59f]"><span>{when(step.history[0].at)}</span><span>{when(step.history[step.history.length - 1].at)}</span></div>
      {here && <p>{when(at)}: {here.rows.toLocaleString()} rows{here.seconds > 0 && `, took ${Math.max(1, Math.round(here.seconds * 1000))} ms`}.</p>}
      {waited > 0 && <p className="text-[#ffb59e]">It was still waiting for input at {waited} of {step.history.length} times.</p>}
    </div>
  );
}

interface Props {
  run: RunDetail;
  name: string;
  at: string;
  follow: string;
  tab: Tab;
  onTab: (tab: Tab) => void;
  onStep: (name: string | null) => void;
  onMove: (at: string) => void;
}

/** Everything about one step at one decision time. */
export function InsideStep({ run, name, at, follow, tab, onTab, onStep, onMove }: Props) {
  const { data, error, loading } = useApi<StepInside>(`/runs/${run.id}/inside/${name}?${new URLSearchParams({ at, follow })}`);
  const node = run.nodes.find((n) => n.name === name)!;
  const near = (side: 0 | 1) => [...new Set(run.graph.edges.filter((e) => e[1 - side].split('.')[0] === name).map((e) => e[side].split('.')[0]))];
  const step = data?.name === name ? data : null;
  const tables = (looks: Look[]) => looks.map((look) => (
    <section key={look.ref} className="space-y-5">
      <ConnectionData key={look.ref} run={run} from={look.ref} at={at} follow={follow} onStep={onStep} />
      {look.matched > 0 && <details open={looks.length === 1}><summary className="mb-1 cursor-pointer text-sm font-medium">What is in each column</summary><Columns look={look} /></details>}
    </section>
  ));
  const jump = (label: string, names: string[]) => names.length > 0 && (
    <p>{label} {names.map((n, i) => <span key={n}>{i > 0 && ', '}<button onClick={() => onStep(n)} className="underline decoration-white/30 underline-offset-4 hover:decoration-white">{stepTitle(run.nodes, n)}</button></span>)}</p>
  );
  return (
    <aside aria-label="Step details" className="flex h-full flex-col bg-surface">
      <header className="space-y-3 border-b border-white/10 px-6 pt-5">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className={`text-[13px] ${KIND[node.kind].text}`}>{KIND[node.kind].label}</p>
            <h2 className="font-headline text-2xl font-light">{stepTitle(run.nodes, name)}</h2>
          </div>
          <button onClick={() => onStep(null)} aria-label="Close details" className="rounded-lg p-1.5 hover:bg-white/5"><span aria-hidden className="material-symbols-outlined block">close</span></button>
        </div>
        <div className="space-y-1 text-[13px] text-[#a5a59f]">{jump('Gets data from', near(0))}{jump('Sends data to', near(1))}</div>
        <div role="tablist" className="-mb-px flex gap-5 overflow-x-auto text-sm">
          {(Object.keys(TABS) as Tab[]).filter((t) => t !== 'in' || node.kind !== 'source').map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => onTab(t)} className={`whitespace-nowrap border-b-2 pb-2.5 ${tab === t ? 'border-[#ffb59e]' : 'border-transparent text-[#a5a59f] hover:text-[#e5e2de]'}`}>{TABS[t]}</button>
          ))}
        </div>
      </header>
      <div className={`flex-1 space-y-10 overflow-y-auto px-6 py-6 ${loading ? 'opacity-60' : ''}`}>
        {error && <p role="alert" className="text-sm text-[#ffb4ab]">{error}</p>}
        {tab === 'about' && <StepInfo run={run} name={name} bare />}
        {step && tab === 'in' && tables(step.inputs)}
        {step && tab === 'out' && tables(step.outputs)}
        {step && tab === 'time' && <History step={step} at={at} onMove={onMove} />}
        {step && tab === 'code' && (step.code
          ? <pre className="overflow-x-auto rounded-lg border border-white/10 bg-[#0e0e0c] p-4 font-mono text-[12.5px] leading-relaxed">{step.code}</pre>
          : <p className="text-sm text-[#a5a59f]">This version is no longer in the library, so its code cannot be shown.</p>)}
      </div>
    </aside>
  );
}
