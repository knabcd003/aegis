import { NavLink, useLocation } from 'react-router-dom';
import { useApi, type Overview } from '@/components/Runs/runs';

const PAGES = [
  { label: 'Pipelines', icon: 'account_tree', path: '/' },
  { label: 'All runs', icon: 'history', path: '/runs' },
  { label: 'Connections', icon: 'settings', path: '/connections' },
];

const item = (active: boolean) =>
  `relative flex items-center gap-3 rounded-lg px-4 py-2.5 text-sm transition-colors ${active ? 'bg-[#1c1c1b] text-[#ffb59e]' : 'text-[#a5a59f] hover:bg-[#1a1a19] hover:text-on-surface'}`;

export function Sidebar({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { pathname } = useLocation();
  const { data } = useApi<Overview>('/pipelines');
  return (
    <>
      {open && <div className="fixed inset-0 z-40 bg-black/60 lg:hidden" onClick={onClose} />}
      <aside className={`fixed left-0 top-0 z-50 flex h-dvh w-64 flex-col border-r border-white/5 bg-surface transition-transform lg:visible lg:translate-x-0 ${open ? 'translate-x-0' : 'invisible -translate-x-full'}`}>
        <NavLink to="/" onClick={onClose} className="px-6 pb-6 pt-8 font-headline text-2xl font-light tracking-tight">Aegis AI</NavLink>
        <nav className="flex-1 space-y-1 overflow-y-auto px-2" onClick={onClose}>
          {PAGES.map((p) => {
            const active = p.path === '/' ? pathname === '/' : pathname.startsWith(p.path);
            return (
              <div key={p.path}>
                <NavLink to={p.path} className={item(active)}>
                  <span aria-hidden className="material-symbols-outlined text-[20px]" style={{ fontVariationSettings: "'wght' 300" }}>{p.icon}</span>
                  {p.label}
                </NavLink>
                {p.path === '/' && (
                  <div className="mb-3 ml-[26px] mt-1 border-l border-white/10 pl-2">
                    {data?.pipelines.map((x) => (
                      <NavLink key={x.id} to={`/pipelines/${x.id}`} className={({ isActive }) => `block truncate rounded px-3 py-1.5 text-[13px] ${isActive ? 'text-[#ffb59e]' : 'text-[#a5a59f] hover:text-on-surface'}`}>
                        {x.title}
                      </NavLink>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </nav>
      </aside>
    </>
  );
}
