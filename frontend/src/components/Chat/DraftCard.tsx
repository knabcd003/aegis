import { Link } from 'react-router-dom';
import { Verdict } from '@/components/Runs/Verdict';
import { percent } from '@/components/Runs/runs';
import type { Draft } from './useChat';

/** A change the agent drafted. Nothing is tested until the owner presses the button. */
export function DraftCard({ draft: d, disabled, onTest }: { draft: Draft; disabled: boolean; onTest: () => void }) {
  return (
    <section aria-label="Drafted change" className="space-y-3 rounded-xl border border-[#ffb59e]/40 p-4 text-sm">
      <div className="text-[13px] text-[#a5a59f]">Drafted change for <Link to={`/pipelines/${d.pipeline}`} className="text-[#e5e2de] underline decoration-white/30 underline-offset-4">{d.title}</Link></div>
      <p className="leading-relaxed">{d.hypothesis}</p>
      <details>
        <summary className="cursor-pointer text-[13px] text-[#a5a59f] hover:text-[#e5e2de]">What would change</summary>
        <ul className="mt-2 list-disc space-y-0.5 break-words pl-5 text-[13px] text-[#c9c7c2]">{d.edit.map((e) => <li key={e}>{e}</li>)}</ul>
      </details>
      {d.state === 'ready' && (
        <>
          <p className="text-[13px] text-[#a5a59f]">This would be attempt {d.attempt}. It needs {percent(d.needs, 1)} confidence that it beats the market, and testing it raises the bar for every later idea.</p>
          <button disabled={disabled} onClick={onTest} className="rounded-lg bg-[#ffb59e] px-4 py-2 font-medium text-[#3a1206] hover:bg-[#ffc7b5] disabled:opacity-50">Test this idea</button>
        </>
      )}
      {d.state === 'testing' && <p role="status" className="text-[#ffb59e]">Testing. This can take a few minutes, and you can leave this page.</p>}
      {d.state === 'outdated' && <p className="text-[13px] text-[#a5a59f]">{d.note}</p>}
      {d.state === 'done' && d.result && (
        <div className="space-y-2">
          <Verdict decision={d.result.decision} />
          <p className="text-[13px] text-[#c9c7c2]">{d.result.reason[0]?.toUpperCase() + d.result.reason.slice(1)}</p>
          {d.result.run_id && <Link to={`/runs/${d.result.run_id}`} className="inline-block underline decoration-white/30 underline-offset-4 hover:decoration-white">Open the full run</Link>}
        </div>
      )}
    </section>
  );
}
