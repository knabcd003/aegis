import { useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { InsideGraph } from '@/components/Runs/InsideGraph';
import { InsideStep, type Tab } from '@/components/Runs/InsideStep';
import { MomentPicker } from '@/components/Runs/MomentPicker';
import { useApi, type Inside, type RunDetail } from '@/components/Runs/runs';

/** The whole screen for one run: live data on every step, and everything about the step you pick. */
export function InsidePage() {
  const { runId } = useParams();
  const [params, setParams] = useSearchParams();
  const { data: run, error } = useApi<RunDetail>(`/runs/${runId}`);
  const asked = run ? run.moments.indexOf(params.get('at') ?? '') : -1;
  const index = asked >= 0 ? asked : (run?.moments.length ?? 0) - 1;
  const at = run?.moments[index];
  const follow = params.get('follow') ?? '';
  const [typed, setTyped] = useState(follow);
  const { data: live, error: liveError } = useApi<Inside>(run && at ? `/runs/${run.id}/inside?${new URLSearchParams({ at, follow })}` : null);
  const change = (key: string, value: string | null) => setParams((p) => { if (value) p.set(key, value); else p.delete(key); return p; }, { replace: key !== 'step' });

  if (error || !run) return <div className="min-h-dvh bg-surface p-8 font-body text-on-surface">{error ? <p role="alert" className="text-[#ffb4ab]">{error} <Link to="/runs" className="underline">Back to runs</Link></p> : <p className="text-[#a5a59f]">Loading run…</p>}</div>;
  const step = run.nodes.some((n) => n.name === params.get('step')) ? params.get('step') : null;
  const kind = run.nodes.find((n) => n.name === step)?.kind;
  const tab = (params.get('tab') ?? 'about') as Tab;

  return (
    <div className="flex h-dvh flex-col bg-surface font-body text-on-surface">
      <header className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 border-b border-white/10 px-4 py-3 sm:px-6">
        <div className="flex min-w-0 flex-1 basis-64 items-center gap-3">
          <Link to={`/runs/${run.id}`} aria-label="Back to the run" className="rounded-lg p-1.5 hover:bg-white/5"><span aria-hidden className="material-symbols-outlined block">arrow_back</span></Link>
          <h1 className="truncate font-headline text-xl font-light" title={run.description}>{run.description}</h1>
        </div>
        <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); change('follow', typed.trim()); }}>
          <input type="search" value={typed} onChange={(e) => { setTyped(e.target.value); if (!e.target.value) change('follow', null); }} placeholder="Follow a player or team" aria-label="Follow a player or team through every step"
            className="w-56 rounded-lg border border-white/15 bg-[#0e0e0c] px-3 py-1.5 text-sm placeholder:text-[#8e8e88] focus:border-[#ffb59e] focus:outline-none" />
          <button className="rounded-lg border border-white/15 px-3 py-1.5 text-sm hover:border-white/40">Follow</button>
        </form>
        <MomentPicker moments={run.moments} index={index} onMove={(i) => change('at', run.moments[i])} />
      </header>
      {liveError && <p role="alert" className="px-6 py-2 text-sm text-[#ffb4ab]">{liveError}</p>}
      {follow && live?.following === 0 && <p role="status" className="px-6 py-2 text-sm text-[#ffb59e]">Nothing at this decision time matches “{follow}”. Try another time or another name.</p>}
      <div className="flex min-h-0 flex-1">
        <div className="min-w-0 flex-1 bg-[#0e0e0c]"><InsideGraph run={run} live={live} selected={step} onSelect={(n) => change('step', n)} /></div>
        {step && at && (
          <div className="fixed inset-0 z-10 md:static md:w-[46%] md:max-w-[760px] md:border-l md:border-white/10">
            <InsideStep key={step} run={run} name={step} at={at} follow={follow} tab={tab === 'in' && kind === 'source' ? 'out' : tab} onTab={(t) => change('tab', t)} onStep={(n) => change('step', n)} onMove={(t) => change('at', t)} />
          </div>
        )}
      </div>
    </div>
  );
}
