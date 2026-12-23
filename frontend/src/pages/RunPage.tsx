import { useEffect, useRef } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { ConnectionData } from '@/components/Runs/ConnectionData';
import { PicksTable } from '@/components/Runs/PicksTable';
import { PipelineGraph } from '@/components/Runs/PipelineGraph';
import { StepInfo } from '@/components/Runs/StepInfo';
import { Verdict } from '@/components/Runs/Verdict';
import { percent, useRunsApi, when, type RunDetail } from '@/components/Runs/runs';

function Result({ run }: { run: RunDetail }) {
  const s = run.study_result;
  const m = run.metrics;
  const facts: [string, string, string][] = [];
  if (s.open?.beats_market !== undefined)
    facts.push(['First test', percent(s.open.beats_market), `confidence it beats the market; needed ${percent(s.pass_mark)}`]);
  if (s.reserve?.beats_market !== undefined)
    facts.push(['Retest on unused data', percent(s.reserve.beats_market, 1), `needed ${percent(s.reserve.pass_mark)}`]);
  if (m.recommended !== undefined)
    facts.push(['Picks', m.recommended.toLocaleString(), `from ${m.priced?.toLocaleString()} contracts it priced`]);
  if (m.win_rate !== undefined)
    facts.push(['Picks won', percent(m.win_rate, 1), `needed ${percent(m.break_even, 1)} to break even${(m.recommended ?? 0) < 100 ? '; too few picks to judge' : ''}`]);
  if (m.roi !== undefined && (m.recommended ?? 0) >= 100) facts.push(['Return', percent(m.roi, 1), 'on the money it would have staked']);
  return (
    <div className="space-y-6">
      {s.hypothesis && <p className="max-w-[70ch] leading-relaxed"><span className="text-[#a5a59f]">The idea: </span>{s.hypothesis}</p>}
      <dl className="flex flex-wrap gap-x-12 gap-y-6">
        {facts.map(([label, value, note]) => (
          <div key={label} className="max-w-[210px]">
            <dt className="text-sm text-[#a5a59f]">{label}</dt>
            <dd className="font-headline text-3xl font-light tabular-nums">{value}</dd>
            <dd className="text-[13px] leading-snug text-[#a5a59f]">{note}</dd>
          </div>
        ))}
      </dl>
      {s.lessons?.map((l) => <p key={l} className="max-w-[70ch] leading-relaxed"><span className="text-[#a5a59f]">What we learned: </span>{l}</p>)}
    </div>
  );
}

export function RunPage() {
  const { runId } = useParams();
  const [params, setParams] = useSearchParams();
  const { data: run, error, loading } = useRunsApi<RunDetail>(`/${runId}`);
  const details = useRef<HTMLDivElement>(null);
  const step = params.get('step');
  const connection = params.get('data');

  useEffect(() => {
    if (step || connection) details.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [step, connection, run?.id]);

  if (error) return <p role="alert" className="text-[#ffb4ab]">{error} <Link to="/runs" className="underline">Back to runs</Link></p>;
  if (!run || loading) return <p className="text-[#a5a59f]">Loading run…</p>;

  // The address holds what is open, so Back works and a view can be bookmarked
  const open = (key: 'step' | 'data', value: string) => setParams((p) => {
    p.delete('step');
    p.delete('data');
    p.set(key, value);
    return p;
  });
  const asked = run.moments.indexOf(params.get('at') ?? '');
  const index = asked >= 0 ? asked : run.moments.length - 1;
  const at = run.moments[index];
  const move = (i: number) => setParams((p) => { p.set('at', run.moments[i]); return p; }, { replace: true });
  const arrow = 'rounded border border-white/15 px-2.5 py-1.5 hover:border-white/40 disabled:opacity-40';

  return (
    <div className="space-y-10">
      <header className="space-y-3">
        <Link to="/runs" className="text-sm text-[#a5a59f] hover:text-[#e5e2de]">All runs</Link>
        <h2 className="max-w-4xl text-balance font-headline text-3xl font-light tracking-tight">{run.description}</h2>
        <div className="flex flex-wrap items-center gap-4 text-sm text-[#a5a59f]"><Verdict decision={run.decision} /><span>{when(run.saved_at, true)}</span></div>
      </header>
      {run.problems.map((p) => <p key={p} role="alert" className="text-sm text-[#ffb4ab]">{p}</p>)}
      <Result run={run} />
      <section className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h3 className="font-headline text-2xl font-light">Pipeline</h3>
            <p className="text-sm text-[#a5a59f]">Click a line to see the data that passed along it, or a box to see what that step does. Drag to move around.</p>
          </div>
          {run.moments.length === 0 ? <p className="text-sm text-[#ffb59e]">This run made no decisions, so its connections are empty.</p> : <div className="flex items-center gap-2 text-sm">
            <label htmlFor="moment" className="text-[#a5a59f]">Decision time</label>
            <button className={arrow} aria-label="Earlier" disabled={index === 0} onClick={() => move(index - 1)}>‹</button>
            <select id="moment" value={index} onChange={(e) => move(Number(e.target.value))} className="rounded border border-white/15 bg-[#0e0e0c] px-3 py-1.5">
              {run.moments.map((m, i) => <option key={m} value={i}>{when(m)}</option>)}
            </select>
            <button className={arrow} aria-label="Later" disabled={index === run.moments.length - 1} onClick={() => move(index + 1)}>›</button>
          </div>}
        </div>
        <div className="h-[460px] rounded-xl border border-white/10 bg-[#0e0e0c]">
          <PipelineGraph run={run} selectedStep={step} selectedConnection={connection} onStep={(n) => open('step', n)} onConnection={(r) => open('data', r)} />
        </div>
      </section>
      <div ref={details} className={step || connection ? 'min-h-[380px]' : 'hidden'}>
        {connection && at && <ConnectionData key={connection} run={run} from={connection} at={at} onStep={(n) => open('step', n)} />}
        {step && <StepInfo run={run} name={step} onConnection={(r) => open('data', r)} />}
      </div>
      {run.metrics.priced !== undefined && <PicksTable run={run} />}
    </div>
  );
}
