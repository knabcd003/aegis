import { verdict } from '@/components/Runs/runs';

const TONE = { good: 'bg-[#304f48] text-[#c7eae1]', mixed: 'bg-[#4a3a24] text-[#ffdfae]', bad: 'bg-[#55302d] text-[#ffdad6]' };

export function Verdict({ decision }: { decision: string | null | undefined }) {
  const v = verdict(decision);
  return v
    ? <span className={`inline-block whitespace-nowrap rounded px-2.5 py-1 text-[13px] ${TONE[v.tone]}`}>{v.label}</span>
    : <span className="text-[13px] text-[#a5a59f]">Not part of a study</span>;
}
