import { when } from '@/components/Runs/runs';

const arrow = 'rounded border border-white/15 px-2.5 py-1.5 hover:border-white/40 disabled:opacity-40';

/** Chooses which decision time of a run is shown. */
export function MomentPicker({ moments, index, onMove }: { moments: string[]; index: number; onMove: (index: number) => void }) {
  if (moments.length === 0) return <p className="text-sm text-[#ffb59e]">This run made no decisions, so its connections are empty.</p>;
  return (
    <div className="flex items-center gap-2 text-sm">
      <label htmlFor="moment" className="hidden text-[#a5a59f] sm:block">Decision time</label>
      <button className={arrow} aria-label="Earlier" disabled={index === 0} onClick={() => onMove(index - 1)}>‹</button>
      <select id="moment" value={index} onChange={(e) => onMove(Number(e.target.value))} className="rounded border border-white/15 bg-[#0e0e0c] px-3 py-1.5">
        {moments.map((m, i) => <option key={m} value={i}>{when(m)}</option>)}
      </select>
      <button className={arrow} aria-label="Later" disabled={index === moments.length - 1} onClick={() => onMove(index + 1)}>›</button>
    </div>
  );
}
