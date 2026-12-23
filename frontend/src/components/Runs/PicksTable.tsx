import { useState } from 'react';
import { percent, show, useRunsApi, when, words, type Picks, type RunDetail } from '@/components/Runs/runs';

const PAGE = 50;
const SHOWN = new Set(['as_of', 'contract_id', 'event_id', 'side', 'prob', 'market_prob', 'cost', 'edge', 'recommend', 'won', 'pnl']);

/** Recommended picks and how they turned out. */
export function PicksTable({ run }: { run: RunDetail }) {
  const [everything, setEverything] = useState(false);
  const [page, setPage] = useState(0);
  const { data, error } = useRunsApi<Picks>(`/${run.id}/picks?everything=${everything}&offset=${page * PAGE}&limit=${PAGE}`);
  const extra = data?.rows.length ? Object.keys(data.rows[0]).filter((k) => !SHOWN.has(k)) : [];
  const cell = 'whitespace-nowrap px-3 py-1.5';
  const num = `${cell} text-right tabular-nums`;

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h3 className="font-headline text-2xl font-light">Picks</h3>
        <label className="flex cursor-pointer items-center gap-2 text-sm">
          <input type="checkbox" checked={everything} onChange={(e) => { setEverything(e.target.checked); setPage(0); }} className="accent-[#ffb59e]" />
          Include the ones it passed on
        </label>
      </div>
      {error && <p role="alert" className="text-sm text-[#ffb4ab]">{error}</p>}
      {data && data.total === 0 && <p className="text-sm text-[#a5a59f]">This system recommended nothing in this run.</p>}
      {data && data.total > 0 && (
        <>
          <div className="max-h-[520px] overflow-auto rounded-lg border border-white/10">
            <table className="w-full text-left text-[13px]">
              <thead className="sticky top-0 bg-[#2a2a28]">
                <tr className="[&>th]:whitespace-nowrap [&>th]:px-3 [&>th]:py-2 [&>th]:font-medium">
                  <th>Decided</th>
                  {extra.length ? extra.map((k) => <th key={k}>{words(k)}</th>) : <th>Contract</th>}
                  <th>Event</th><th>Side</th><th className="text-right">System’s chance</th><th className="text-right">Market’s chance</th>
                  <th className="text-right">Cost per $1</th><th className="text-right">Expected gain</th><th>Result</th><th className="text-right">Gain or loss</th>
                </tr>
              </thead>
              <tbody>
                {data.rows.map((r, i) => (
                  <tr key={i} className={`border-t border-white/5 ${r.recommend ? '' : 'text-[#a5a59f]'}`}>
                    <td className={cell}>{when(String(r.as_of))}</td>
                    {extra.length ? extra.map((k) => <td key={k} className={cell}>{show(r[k])}</td>) : <td className={cell}>{show(r.contract_id)}</td>}
                    <td className={cell}>{words(show(r.event_id))}</td>
                    <td className={cell}>{show(r.side)}</td>
                    <td className={num}>{percent(r.prob as number, 1)}</td>
                    <td className={num}>{percent(r.market_prob as number, 1)}</td>
                    <td className={num}>${(r.cost as number).toFixed(3)}</td>
                    <td className={num}>{(r.edge as number) < 0 ? '−' : '+'}${Math.abs(r.edge as number).toFixed(3)}</td>
                    <td className={cell}>{r.won ? 'Won' : 'Lost'}</td>
                    <td className={`${num} ${r.pnl === null ? '' : (r.pnl as number) > 0 ? 'text-[#accec5]' : 'text-[#ffb4ab]'}`}>
                      {r.pnl === null ? 'Not picked' : `${(r.pnl as number) < 0 ? '−' : '+'}$${Math.abs(r.pnl as number).toFixed(2)}`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.total > PAGE && (
            <div className="flex items-center gap-4 text-sm">
              <button disabled={page === 0} onClick={() => setPage(page - 1)} className="rounded border border-white/15 px-3 py-1.5 hover:border-white/40 disabled:opacity-40">Previous</button>
              <span className="tabular-nums text-[#a5a59f]">{(page * PAGE + 1).toLocaleString()}–{Math.min((page + 1) * PAGE, data.total).toLocaleString()} of {data.total.toLocaleString()}</span>
              <button disabled={(page + 1) * PAGE >= data.total} onClick={() => setPage(page + 1)} className="rounded border border-white/15 px-3 py-1.5 hover:border-white/40 disabled:opacity-40">Next</button>
            </div>
          )}
        </>
      )}
    </section>
  );
}
