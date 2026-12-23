import { verdict, type PipelineSummary } from '@/components/Runs/runs';

const TONE = {
  good: 'bg-[#304f48] text-[#c7eae1]', mixed: 'bg-[#4a3a24] text-[#ffdfae]', bad: 'bg-[#55302d] text-[#ffdad6]', plain: 'bg-white/[0.07] text-[#c9c7c2]',
};
const STATE_TONE: Record<PipelineSummary['status']['state'], keyof typeof TONE> = {
  unstudied: 'plain', new: 'plain', searching: 'mixed', ready: 'good', proven: 'good', failed: 'bad',
};
const badge = 'inline-block whitespace-nowrap rounded px-2.5 py-1 text-[13px]';

export function Verdict({ decision }: { decision: string | null | undefined }) {
  const v = verdict(decision);
  return v ? <span className={`${badge} ${TONE[v.tone]}`}>{v.label}</span> : <span className="text-[13px] text-[#a5a59f]">Not a judged attempt</span>;
}

export function Status({ status }: { status: PipelineSummary['status'] }) {
  return <span className={`${badge} ${TONE[STATE_TONE[status.state]]}`}>{status.label}</span>;
}
