import { show, stepTitle, words, type Cell, type RunDetail } from '@/components/Runs/runs';

const link = 'text-left underline decoration-white/30 underline-offset-4 hover:decoration-white';

/** What one step does, how it was set up, and how it behaved in this run. */
export function StepInfo({ run, name, onConnection, bare = false }: { run: Pick<RunDetail, 'nodes' | 'graph'>; name: string; onConnection?: (ref: string) => void; bare?: boolean }) {
  const step = run.nodes.find((n) => n.name === name);
  if (!step) return null;
  const incoming = run.graph.edges.filter(([, b]) => b.split('.')[0] === name);
  const outgoing = [...new Set(run.graph.edges.filter(([a]) => a.split('.')[0] === name).map(([a]) => a))];
  if (run.graph.output.split('.')[0] === name) outgoing.push(run.graph.output);
  const settings = Object.keys({ ...step.param_info, ...step.params });
  const asked = step.ran + step.waited;

  return (
    <section aria-label="Step details" className="space-y-6">
      <div>
        {!bare && <h3 className="font-headline text-2xl font-light">{stepTitle(run.nodes, name)}</h3>}
        <p className="text-sm text-[#a5a59f]">{step.item}{step.visibility && `, ${step.visibility}`}</p>
      </div>
      <div className={`grid gap-x-12 gap-y-6 ${bare ? '' : 'lg:grid-cols-2'}`}>
        <div className="max-w-[65ch] space-y-3 text-sm leading-relaxed">
          {step.summary && <p className="text-base">{step.summary}</p>}
          {step.explanation && <p className="text-[#c9c7c2]">{step.explanation}</p>}
          {step.failure_modes && step.failure_modes.length > 0 && (
            <div>
              <h4 className="mb-1 font-medium">Where it can go wrong</h4>
              <ul className="list-disc space-y-1 pl-5 text-[#c9c7c2]">{step.failure_modes.map((f) => <li key={f}>{f}</li>)}</ul>
            </div>
          )}
        </div>
        <div className="space-y-6 text-sm">
          {asked > 0 && (
            <div>
              <h4 className="mb-1 font-medium">In this run</h4>
              <p className="text-[#c9c7c2]">
                Produced output at {step.ran} of {asked} decision times{step.seconds >= 0.1 ? `, taking ${step.seconds.toFixed(1)} seconds in total` : ''}.
              </p>
              {Object.entries(step.waiting_for).map(([reason, n]) => (
                <p key={reason} className="text-[#ffb59e]">Waited {n} {n === 1 ? 'time' : 'times'}: {reason}</p>
              ))}
            </div>
          )}
          {onConnection && <div>
            <h4 className="mb-1 font-medium">See its data</h4>
            <ul className="space-y-1.5">
              {incoming.map(([a, b]) => (
                <li key={a + b}><button className={link} onClick={() => onConnection(a)}>Received from {stepTitle(run.nodes, a.split('.')[0])}</button></li>
              ))}
              {outgoing.map((a) => (
                <li key={a}><button className={link} onClick={() => onConnection(a)}>{step.kind === 'source' ? 'The data it holds' : 'What it sent on'}</button></li>
              ))}
            </ul>
          </div>}
          {settings.length > 0 && (
            <div>
              <h4 className="mb-1 font-medium">Settings</h4>
              <dl className="divide-y divide-white/5">
                {settings.map((p) => {
                  const changed = p in step.params;
                  return (
                    <div key={p} className="grid grid-cols-[1fr_auto] gap-x-6 py-1.5">
                      <dt>{words(p)}{step.param_info[p]?.description && <span className="block text-[13px] text-[#a5a59f]">{step.param_info[p].description}</span>}</dt>
                      <dd className="text-right tabular-nums">
                        {show((step.params[p] ?? step.param_info[p]?.default ?? null) as Cell)}
                        <span className="block text-[12px] text-[#a5a59f]">{changed ? 'set for this system' : 'default'}</span>
                      </dd>
                    </div>
                  );
                })}
              </dl>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
