import { useDeferredValue, useState } from 'react';
import { show, stepTitle, useApi, when, words, type Connection, type RunDetail } from '@/components/Runs/runs';

const PAGE = 50;

/** The rows that passed along one connection at one decision time. */
export function ConnectionData({ run, from, at, onStep, follow = '' }: { run: RunDetail; from: string; at: string; onStep: (name: string) => void; follow?: string }) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const text = useDeferredValue(search);
  const query = new URLSearchParams({ at, search: text, offset: String(page * PAGE), limit: String(PAGE), follow });
  const { data, error, loading } = useApi<Connection>(`/runs/${run.id}/connections/${from}?${query}`);
  const step = from.split('.')[0];
  const readers = [...new Set(run.graph.edges.filter(([a]) => a === from).map(([, b]) => b.split('.')[0]))];
  const link = 'underline decoration-white/30 underline-offset-4 hover:decoration-white';

  return (
    <section aria-label="Connection data" className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h3 className="font-headline text-2xl font-light">
            <button className={link} onClick={() => onStep(step)}>{stepTitle(run.nodes, step)}</button>
            {readers.length > 0 && <span className="text-[#a5a59f]"> to </span>}
            {readers.map((r, i) => (
              <span key={r}>{i > 0 && ', '}<button className={link} onClick={() => onStep(r)}>{stepTitle(run.nodes, r)}</button></span>
            ))}
          </h3>
          <p className="mt-1 text-sm text-[#a5a59f]">
            {data?.is_source ? `Everything available by ${when(at)}, newest first.` : `What this step sent on ${when(at)}.`}
            {data && ` ${data.total.toLocaleString()} ${data.total === 1 ? 'row' : 'rows'}.`}
          </p>
        </div>
        <input
          type="search" value={search} onChange={(e) => { setSearch(e.target.value); setPage(0); }}
          placeholder="Search these rows" aria-label="Search these rows"
          className="w-64 max-w-full rounded-lg border border-white/15 bg-[#0e0e0c] px-3 py-2 text-sm placeholder:text-[#8e8e88] focus:border-[#ffb59e] focus:outline-none"
        />
      </div>
      {error && <p role="alert" className="text-sm text-[#ffb4ab]">{error}</p>}
      {data?.note && <p className="text-sm text-[#ffdbd0]">{data.note}</p>}
      {data && data.columns.length > 0 && (
        <>
          <div className={`max-h-[520px] overflow-auto rounded-lg border border-white/10 transition-opacity ${loading ? 'opacity-50' : ''}`}>
            <table className="w-full text-left text-[13px]">
              <thead className="sticky top-0 bg-[#2a2a28]">
                <tr>
                  {data.columns.map((c) => (
                    <th key={c.name} scope="col" className={`whitespace-nowrap px-3 py-2 font-medium ${c.type === 'number' ? 'text-right' : ''}`}>
                      {words(c.name)}
                      {c.missing > 0 && <span className="block text-[11px] font-normal text-[#ffb59e]">{c.missing.toLocaleString()} empty</span>}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.rows.map((row, i) => (
                  <tr key={i} className="border-t border-white/5 hover:bg-white/[0.03]">
                    {data.columns.map((c) => (
                      <td key={c.name} className={`max-w-[280px] truncate whitespace-nowrap px-3 py-1.5 ${c.type === 'number' ? 'text-right tabular-nums' : ''}`} title={String(row[c.name] ?? '')}>
                        {show(row[c.name], c.type)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            {data.matched === 0 && <p className="px-3 py-6 text-sm text-[#a5a59f]">{text ? `No rows match “${text}”.` : 'No rows.'}</p>}
          </div>
          {data.matched > PAGE && (
            <div className="flex items-center gap-4 text-sm">
              <button disabled={page === 0} onClick={() => setPage(page - 1)} className="rounded border border-white/15 px-3 py-1.5 hover:border-white/40 disabled:opacity-40">Previous</button>
              <span className="tabular-nums text-[#a5a59f]">
                {(data.offset + 1).toLocaleString()}–{Math.min(data.offset + PAGE, data.matched).toLocaleString()} of {data.matched.toLocaleString()}
              </span>
              <button disabled={(page + 1) * PAGE >= data.matched} onClick={() => setPage(page + 1)} className="rounded border border-white/15 px-3 py-1.5 hover:border-white/40 disabled:opacity-40">Next</button>
            </div>
          )}
        </>
      )}
    </section>
  );
}
