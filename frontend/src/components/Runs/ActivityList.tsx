import { Link } from 'react-router-dom';
import { when, type Activity } from '@/components/Runs/runs';

export function ActivityList({ items }: { items: Activity[] }) {
  if (!items.length) return <p className="text-sm text-[#a5a59f]">Nothing has happened yet.</p>;
  return (
    <ul className="space-y-4">
      {items.map((a, i) => (
        <li key={i} className="text-sm">
          <div className="text-[13px] text-[#a5a59f]">
            {when(a.at)}{a.pipeline && <>, <Link to={`/pipelines/${a.pipeline}`} className="hover:text-[#e5e2de] hover:underline">{a.title}</Link></>}
          </div>
          <div>{a.text}</div>
          {a.more && <p className="mt-0.5 line-clamp-2 text-[13px] text-[#a5a59f]" title={a.more}>{a.more}</p>}
        </li>
      ))}
    </ul>
  );
}
