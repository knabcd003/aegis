import { percent, type Progress } from '@/components/Runs/runs';

const EXAM: Record<Progress['exam'], string> = {
  passed: 'Passed', failed: 'Failed, and it can only be used once', used: 'Used', none: 'None set up', waiting: 'Waiting for its events to finish',
  locked: 'Locked away, unused', unlocked: 'Unused, but not locked away yet',
};

/** How far any idea in this pipeline has got. Each stage only opens after the one before it. */
export function Stages({ progress: p, small = false }: { progress: Progress; small?: boolean }) {
  const stages = [
    { name: 'First test', reached: p.attempts > 0, passed: p.passed_first > 0 || p.retests > 0, note: p.attempts === 0 ? `Needs ${percent(p.next_pass_mark)}` : `${p.attempts} ${p.attempts === 1 ? 'idea' : 'ideas'} tried, ${Math.max(p.passed_first, p.retests)} passed` },
    { name: 'Retest on unused data', reached: p.retests > 0, passed: p.confirmed > 0, note: p.retests === 0 ? 'Not reached' : `${p.retests} tried, ${p.confirmed} passed` },
    { name: 'Final test', reached: ['passed', 'failed', 'used'].includes(p.exam), passed: p.exam === 'passed', note: EXAM[p.exam] },
  ];
  return (
    <ol className="grid grid-cols-3 gap-2">
      {stages.map((s) => (
        <li key={s.name}>
          <div className={`h-1.5 rounded-full ${s.passed ? 'bg-[#accec5]' : s.reached ? 'bg-[#d97757]' : 'bg-white/10'}`} />
          <div className={`mt-2 ${small ? 'text-[13px]' : 'text-sm font-medium'} ${s.reached ? '' : 'text-[#a5a59f]'}`}>{s.name}</div>
          <div className="text-[13px] leading-snug text-[#a5a59f]">{s.note}</div>
        </li>
      ))}
    </ol>
  );
}
