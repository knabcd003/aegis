import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ActivityList } from '@/components/Runs/ActivityList';
import { PipelineGraph } from '@/components/Runs/PipelineGraph';
import { Stages } from '@/components/Runs/Stages';
import { StepInfo } from '@/components/Runs/StepInfo';
import { Status, Verdict } from '@/components/Runs/Verdict';
import { day, percent, stepTitle, useApi, when, type Attempt, type DataSource, type PipelineDetail } from '@/components/Runs/runs';

const link = 'underline decoration-white/30 underline-offset-4 hover:decoration-white';
const heading = 'font-headline text-2xl font-light';

function Meter({ label, value, needed }: { label: string; value: number | null; needed: number | null }) {
  if (value === null || needed === null) return null;
  const passed = value >= needed;
  return (
    <div className="grid grid-cols-[88px_1fr_auto] items-center gap-3 text-[13px]">
      <span className="text-[#a5a59f]">{label}</span>
      <div className="relative h-2 rounded-full bg-white/10">
        <div className={`h-full rounded-full ${passed ? 'bg-[#accec5]' : 'bg-[#d97757]'}`} style={{ width: `${value * 100}%` }} />
        <span className="absolute -inset-y-1 w-0.5 bg-[#e5e2de]" style={{ left: `${needed * 100}%` }} />
      </div>
      <span className="tabular-nums">{percent(value, value < 0.1 ? 1 : 0)} <span className="text-[#a5a59f]">of {percent(needed, needed > 0.95 ? 1 : 0)} needed</span></span>
    </div>
  );
}

function AttemptRow({ a }: { a: Attempt }) {
  return (
    <li className="space-y-3 py-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="text-sm text-[#a5a59f]">Attempt {a.attempt}, {when(a.at)}, {a.proposer === 'user' || a.proposer.startsWith('chat') ? 'suggested in chat' : 'suggested by an agent'}</div>
        <Verdict decision={a.decision} />
      </div>
      <p className="max-w-[75ch] leading-relaxed">{a.hypothesis}</p>
      <div className="max-w-xl space-y-2">
        <Meter label="First test" value={a.first_test} needed={a.pass_mark} />
        <Meter label="Retest" value={a.retest} needed={a.retest_pass_mark} />
      </div>
      {a.lessons.map((l) => <p key={l} className="max-w-[75ch] text-sm text-[#c9c7c2]"><span className="text-[#a5a59f]">What we learned: </span>{l}</p>)}
      <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
        {a.run_id && <Link to={`/runs/${a.run_id}`} className={link}>Open the full run</Link>}
        <details><summary className="cursor-pointer text-[#a5a59f] hover:text-[#e5e2de]">What changed in the pipeline</summary>
          <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[13px] text-[#c9c7c2]">{a.edit.map((e) => <li key={e}>{e}</li>)}</ul>
        </details>
      </div>
    </li>
  );
}

function DataSources({ pipeline }: { pipeline: PipelineDetail }) {
  const { data, error } = useApi<DataSource[]>(`/pipelines/${pipeline.id}/data`);
  if (error) return <p role="alert" className="text-sm text-[#ffb4ab]">{error}</p>;
  if (!data) return <p className="text-sm text-[#a5a59f]">Checking the data…</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-[13px] text-[#a5a59f]"><tr><th className="py-2 pr-6 font-normal">Data</th><th className="py-2 pr-6 text-right font-normal">Rows</th><th className="whitespace-nowrap py-2 text-right font-normal">Newest entry</th></tr></thead>
        <tbody>
          {data.map((s) => (
            <tr key={s.name} className="border-t border-white/5 align-top">
              <td className="py-2 pr-6">{stepTitle(pipeline.current.nodes, s.name)}<span className="block text-[13px] text-[#a5a59f]">{s.problem ?? s.summary}</span></td>
              <td className="py-2 pr-6 text-right tabular-nums">{s.rows.toLocaleString()}</td>
              <td className="whitespace-nowrap py-2 text-right tabular-nums">{s.newest ? when(s.newest) : '–'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function PipelinePage() {
  const { pipelineId } = useParams();
  const navigate = useNavigate();
  const { data: p, error, loading } = useApi<PipelineDetail>(`/pipelines/${pipelineId}`);
  const [open, setOpen] = useState<{ pipeline: string; step: string } | null>(null);
  if (error) return <p role="alert" className="text-[#ffb4ab]">{error} <Link to="/" className="underline">Back to pipelines</Link></p>;
  if (!p || loading) return <p className="text-[#a5a59f]">Loading pipeline…</p>;

  const run = p.current.run_id;
  const step = open?.pipeline === p.id ? open.step : null;
  const seeData = run ? (ref: string) => navigate(`/runs/${run}?data=${ref}`) : undefined;
  const span = (w: { start: string; end: string }) => `${day(w.start)} to ${day(w.end)}`;

  return (
    <div className="space-y-12">
      <header className="space-y-3">
        <Link to="/" className="text-sm text-[#a5a59f] hover:text-[#e5e2de]">All pipelines</Link>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
          <h2 className="font-headline text-4xl font-light tracking-tight">{p.title}</h2>
          <Status status={p.status} />
        </div>
        <p className="max-w-[70ch] text-[#c9c7c2]">{p.goal}</p>
      </header>
      {p.problems.map((x) => <p key={x} role="alert" className="text-sm text-[#ffb4ab]">{x}</p>)}
      {p.needs_you.map((x) => <p key={x} className="max-w-[75ch] rounded-lg border border-[#ffb59e]/40 px-4 py-3 text-sm"><span className="text-[#ffb59e]">Needs you: </span>{x}</p>)}

      <section className="max-w-4xl space-y-4">
        <h3 className={heading}>Progress</h3>
        {p.progress && <Stages progress={p.progress} />}
        <p className="text-sm text-[#a5a59f]">{p.status.next}{p.progress && p.progress.attempts > 0 && ' The bar rises with every attempt, so luck cannot pass for skill.'}</p>
      </section>

      <section className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h3 className={heading}>{p.progress ? 'Current version' : 'How it works'}</h3>
            <p className="max-w-[75ch] text-sm text-[#a5a59f]">
              {p.progress && `${p.current.description} New ideas have to beat this. `}Click a box to see what it does{run ? ', or a line to see its data' : ''}.
            </p>
          </div>
          {run && (
            <div className="flex items-center gap-5 text-sm">
              <Link to={`/runs/${run}`} className={link}>Open its latest run</Link>
              <Link to={`/runs/${run}/inside`} className="rounded-lg bg-[#ffb59e] px-4 py-2 font-medium text-[#3a1206] hover:bg-[#ffc7b5]">Look inside</Link>
            </div>
          )}
        </div>
        <div className="h-[420px] rounded-xl border border-white/10 bg-[#0e0e0c]">
          <PipelineGraph run={p.current} selectedStep={step} selectedConnection={null} onStep={(name) => setOpen({ pipeline: p.id, step: name })} onConnection={(ref) => seeData?.(ref)} />
        </div>
        {step && <div className="pt-4"><StepInfo run={p.current} name={step} onConnection={seeData} /></div>}
      </section>

      {p.progress && (
        <section>
          <h3 className={heading}>Ideas tried</h3>
          <ul className="divide-y divide-white/10">
            {p.attempts.map((a) => <AttemptRow key={a.system_id} a={a} />)}
            {p.earlier.map((e) => (
              <li key={e.name} className="space-y-1 py-5">
                <div className="text-sm text-[#a5a59f]">Before this record began: {e.name}{e.attempts > 0 && `, ${e.attempts} attempts`}</div>
                <p className="max-w-[75ch] text-sm leading-relaxed text-[#c9c7c2]">{e.lesson}</p>
              </li>
            ))}
            {!p.attempts.length && !p.earlier.length && <li className="py-5 text-sm text-[#a5a59f]">None yet.</li>}
          </ul>
        </section>
      )}

      {p.wanted && (
        <section className="space-y-3">
          <h3 className={heading}>What the agent asked for</h3>
          <p className="max-w-[75ch] text-sm text-[#a5a59f]">It stopped on {when(p.wanted.at)} because it saw nothing worth trying with the data it has.</p>
          <ul className="max-w-[75ch] list-disc space-y-1.5 pl-5 text-sm">{p.wanted.needs.map((n) => <li key={n}>{n}</li>)}</ul>
        </section>
      )}

      {p.windows && (
        <div className="grid gap-x-16 gap-y-12 xl:grid-cols-[1.4fr_1fr]">
          <section className="space-y-2"><h3 className={heading}>Data it uses</h3><DataSources pipeline={p} /></section>
          <section className="space-y-3">
            <h3 className={heading}>Which dates are used for what</h3>
            <dl className="divide-y divide-white/5 text-sm">
              {[['First test', [p.windows.practice], 'Every idea is tried here.'],
                ['Retest', p.windows.retest, 'Only opened for ideas that pass the first test.'],
                ['Final test', p.windows.final, 'Can be used once, ever.']].map(([name, spans, note]) => (
                <div key={name as string} className="py-2.5">
                  <dt>{name as string}</dt>
                  <dd className="text-[#c9c7c2]">{(spans as { start: string; end: string }[]).map(span).join(', ') || 'None set'}</dd>
                  <dd className="text-[13px] text-[#a5a59f]">{note as string}</dd>
                </div>
              ))}
            </dl>
          </section>
        </div>
      )}

      <div className="grid gap-x-16 gap-y-12 xl:grid-cols-[1.4fr_1fr]">
        <section>
          <h3 className={heading}>Runs</h3>
          {p.run_list.length === 0 && <p className="mt-2 text-sm text-[#a5a59f]">No saved runs yet.</p>}
          <ul className="divide-y divide-white/10">
            {p.run_list.map((r) => (
              <li key={r.id}>
                <Link to={`/runs/${r.id}`} className="flex flex-wrap items-center justify-between gap-3 py-3.5 text-sm hover:bg-white/[0.03]">
                  <span className="max-w-[60ch]">{r.description}<span className="block text-[13px] text-[#a5a59f]">{when(r.saved_at)}, {r.recommended.toLocaleString()} picks from {r.priced.toLocaleString()} contracts</span></span>
                  {r.decision && <Verdict decision={r.decision} />}
                </Link>
              </li>
            ))}
          </ul>
        </section>
        <section className="space-y-4"><h3 className={heading}>History</h3><ActivityList items={p.activity} /></section>
      </div>
    </div>
  );
}
