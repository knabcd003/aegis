import { Link } from 'react-router-dom';
import { ActivityList } from '@/components/Runs/ActivityList';
import { Stages } from '@/components/Runs/Stages';
import { Status } from '@/components/Runs/Verdict';
import { useApi, when, type Agents, type Overview } from '@/components/Runs/runs';

function AgentCosts() {
  const { data } = useApi<Agents>('/pipelines/-/agents');
  if (!data) return null;
  const spent = data.spent;
  return (
    <section className="space-y-2 text-sm">
      <h3 className="font-headline text-xl font-light">AI agents</h3>
      {data.free_models.length > 0
        ? <p className="text-[#c9c7c2]">Running on {data.free_models.length} free {data.free_models.length === 1 ? 'model' : 'models'}.</p>
        : <p className="text-[#ffb59e]">No free model is connected. <Link to="/connections" className="underline">Add one</Link>.</p>}
      {data.paid_model && spent !== null && (
        <>
          <p className="text-[#c9c7c2]">${spent.toFixed(2)} of the ${data.budget.toFixed(2)} spending limit used. Paid models only run when you ask for speed.</p>
          <div className="h-1.5 rounded-full bg-white/10" role="img" aria-label={`$${spent.toFixed(2)} of $${data.budget.toFixed(2)} used`}>
            <div className="h-full rounded-full bg-[#accec5]" style={{ width: `${Math.min(100, (spent / data.budget) * 100)}%` }} />
          </div>
        </>
      )}
      {data.paid_model && spent === null && <p className="text-[#a5a59f]">Spending could not be checked just now.</p>}
    </section>
  );
}

export function DashboardPage() {
  const { data, error, loading } = useApi<Overview>('/pipelines');
  const proven = data?.pipelines.filter((p) => p.status.state === 'proven').length ?? 0;
  const asks = data?.pipelines.flatMap((p) => p.needs_you.map((text) => ({ text, id: p.id, title: p.title }))) ?? [];
  return (
    <div className="space-y-8">
      <div>
        <h2 className="font-headline text-4xl font-light tracking-tight">Pipelines</h2>
        {data && (
          <p className="mt-2 text-[#a5a59f]">
            {data.pipelines.length} {data.pipelines.length === 1 ? 'pipeline' : 'pipelines'}. {proven === 0 ? 'None has a proven edge yet, so none is giving picks.' : `${proven} passed the final test.`}
          </p>
        )}
      </div>
      {error && <p role="alert" className="text-[#ffb4ab]">{error}</p>}
      {loading && !data && <p className="text-[#a5a59f]">Loading pipelines…</p>}
      {data && (
        <div className="grid gap-x-14 gap-y-10 xl:grid-cols-[1fr_300px]">
          <div className="space-y-5">
            {data.pipelines.map((p) => (
              <Link key={p.id} to={`/pipelines/${p.id}`} className="block space-y-5 rounded-xl border border-white/10 bg-surface-container p-6 transition-colors hover:border-white/30">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="max-w-[60ch]">
                    <h3 className="font-headline text-2xl font-light">{p.title}</h3>
                    <p className="mt-1 text-sm text-[#c9c7c2]">{p.goal}</p>
                  </div>
                  <Status status={p.status} />
                </div>
                {p.progress && <Stages progress={p.progress} small />}
                <p className="text-[13px] text-[#a5a59f]">
                  {p.status.next}{p.last_activity && ` Last activity ${when(p.last_activity)}.`}
                </p>
              </Link>
            ))}
          </div>
          <aside className="space-y-10">
            {asks.length > 0 && (
              <section className="space-y-2 text-sm">
                <h3 className="font-headline text-xl font-light text-[#ffb59e]">Needs you</h3>
                {asks.map((a) => <p key={a.id + a.text}><Link to={`/pipelines/${a.id}`} className="underline decoration-white/30 underline-offset-4 hover:decoration-white">{a.title}</Link>: {a.text}</p>)}
              </section>
            )}
            <AgentCosts />
            <section className="space-y-3">
              <h3 className="font-headline text-xl font-light">Latest activity</h3>
              <ActivityList items={data.activity.slice(0, 6)} />
            </section>
          </aside>
        </div>
      )}
    </div>
  );
}
