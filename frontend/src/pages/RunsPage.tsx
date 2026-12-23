import { Link } from 'react-router-dom';
import { Verdict } from '@/components/Runs/Verdict';
import { useRunsApi, when, words, type RunSummary } from '@/components/Runs/runs';

export function RunsPage() {
  const { data, error, loading } = useRunsApi<RunSummary[]>('');
  return (
    <div className="space-y-8">
      <div>
        <h2 className="font-headline text-4xl font-light tracking-tight">Runs</h2>
        <p className="mt-2 max-w-2xl text-[#a5a59f]">Every saved test of a system. Open one to see its pipeline and the data that moved through it.</p>
      </div>
      {error && <p role="alert" className="text-[#ffb4ab]">{error}</p>}
      {loading && !data && <p className="text-[#a5a59f]">Loading runs…</p>}
      {data?.length === 0 && (
        <p className="max-w-2xl text-[#a5a59f]">No saved runs yet. If yours are in another folder, add it to AEGIS_WORKSPACES in your .env file and restart the server.</p>
      )}
      <ul className="divide-y divide-white/10 border-y border-white/10">
        {data?.map((r) => (
          <li key={r.id}>
            <Link to={`/runs/${r.id}`} className="grid gap-x-8 gap-y-2 px-2 py-5 hover:bg-white/[0.03] md:grid-cols-[1fr_auto] md:items-center">
              <div>
                <div className="text-lg">{r.description}</div>
                <div className="mt-1 text-sm text-[#a5a59f]">
                  {when(r.saved_at, true)}{r.study && `, ${words(r.study)}, attempt ${r.attempt}`}. {r.nodes} steps, {r.priced.toLocaleString()} contracts priced, {r.recommended.toLocaleString()} recommended.
                </div>
              </div>
              <Verdict decision={r.decision} />
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
