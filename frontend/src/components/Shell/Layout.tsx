import { useState } from 'react';
import { Sidebar } from './Sidebar';

export function Layout({ children }: { children: React.ReactNode }) {
  const [menu, setMenu] = useState(false);
  return (
    <div className="min-h-screen bg-surface font-body text-on-surface selection:bg-primary-container selection:text-on-primary-container">
      <Sidebar open={menu} onClose={() => setMenu(false)} />
      <div className="sticky top-0 z-30 flex items-center gap-3 border-b border-white/5 bg-surface/90 px-4 py-3 backdrop-blur-md lg:hidden">
        <button onClick={() => setMenu(true)} aria-label="Open menu" className="rounded-lg p-2 hover:bg-white/5">
          <span aria-hidden className="material-symbols-outlined block text-[22px]">menu</span>
        </button>
        <span className="font-headline text-lg">Aegis AI</span>
      </div>
      <main className="relative lg:ml-64">
        <div className="mx-auto max-w-[1500px] px-4 py-6 sm:px-8 lg:py-10">{children}</div>
        <div className="pointer-events-none fixed bottom-0 right-0 -z-10 h-1/3 w-1/3 rounded-full bg-primary/[0.03] blur-[120px]" />
      </main>
    </div>
  );
}
