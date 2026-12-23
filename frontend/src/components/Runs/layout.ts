import type { RunDetail } from '@/components/Runs/runs';

export type Pictured = Pick<RunDetail, 'nodes' | 'graph'>;

export const KIND = {
  source: { label: 'Data', stripe: 'bg-[#accec5]', text: 'text-[#accec5]' },
  block: { label: 'Step', stripe: 'bg-[#ffb59e]', text: 'text-[#ffb59e]' },
  model: { label: 'Model', stripe: 'bg-[#b8a9f5]', text: 'text-[#b8a9f5]' },
};

/** Left to right by dependency. Data sits just before the first step that reads it. */
export function place(run: Pictured, width: number, height: number): Map<string, { x: number; y: number }> {
  const links = run.graph.edges.map(([a, b]) => [a.split('.')[0], b.split('.')[0]] as const);
  const depth = new Map(run.nodes.map((n) => [n.name, 0]));
  for (let pass = 0; pass < run.nodes.length; pass++)
    for (const [a, b] of links) depth.set(b, Math.max(depth.get(b)!, depth.get(a)! + 1));
  for (const n of run.nodes) {
    const readers = links.filter(([a]) => a === n.name).map(([, b]) => depth.get(b)!);
    if (n.kind === 'source' && readers.length) depth.set(n.name, Math.min(...readers) - 1);
  }
  const columns: string[][] = [];
  for (const n of run.nodes) (columns[depth.get(n.name)!] ??= []).push(n.name);
  const y = new Map<string, number>();
  const settle = (names: string[]) => names.forEach((name, i) => y.set(name, (i - (names.length - 1) / 2) * height));
  columns.forEach(settle);
  // Repeatedly move each step level with what it connects to, which removes most crossings
  for (let pass = 0; pass < 12; pass++) {
    for (const names of pass % 2 ? [...columns].reverse() : columns) {
      const pull = new Map(names.map((name) => {
        const near = links.flatMap(([a, b]) => (a === name ? [y.get(b)!] : b === name ? [y.get(a)!] : []));
        return [name, near.length ? near.reduce((s, v) => s + v, 0) / near.length : y.get(name)!];
      }));
      settle(names.sort((a, b) => pull.get(a)! - pull.get(b)!));
    }
  }
  return new Map(run.nodes.map((n) => [n.name, { x: depth.get(n.name)! * width, y: y.get(n.name)! }]));
}
