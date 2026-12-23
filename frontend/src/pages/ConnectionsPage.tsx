import { useApi, type ModelConnection } from '@/components/Runs/runs';

const NAMES: Record<string, string> = { groq: 'Groq', cloudflare: 'Cloudflare', openrouter: 'OpenRouter', nvidia: 'NVIDIA' };

export function ConnectionsPage() {
  const { data, error } = useApi<ModelConnection[]>('/pipelines/-/connections');
  return (
    <div className="max-w-4xl space-y-8">
      <div>
        <h2 className="font-headline text-4xl font-light tracking-tight">Connections</h2>
        <p className="mt-2 max-w-[70ch] text-[#a5a59f]">The AI models your agents can use. To connect one, add its key to the .env file in the Aegis_AI folder and restart the server. Keys stay on this computer.</p>
      </div>
      {error && <p role="alert" className="text-[#ffb4ab]">{error}</p>}
      <ul className="divide-y divide-white/10 border-y border-white/10">
        {data?.map((m) => (
          <li key={m.provider + m.model} className="flex flex-wrap items-center justify-between gap-x-8 gap-y-1 py-4">
            <div>
              <div>{NAMES[m.provider] ?? m.provider} <span className="text-[#a5a59f]">{m.model}</span></div>
              <div className="text-[13px] text-[#a5a59f]">{m.use}</div>
            </div>
            {m.missing.length === 0
              ? <span className="text-sm text-[#accec5]">Key added</span>
              : <span className="text-sm text-[#ffb59e]">Needs {m.missing.join(' and ')}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}
