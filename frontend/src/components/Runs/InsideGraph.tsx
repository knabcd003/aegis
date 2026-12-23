import { useEffect, useMemo } from 'react';
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, useReactFlow, useStore, type Edge, type Node, type NodeProps } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { KIND, place } from '@/components/Runs/layout';
import { show, stepTitle, words, type Inside, type Look, type RunDetail, type RunNode } from '@/components/Runs/runs';

const WIDTH = 380;
const HEIGHT = 250;

type Live = Inside['steps'][string];
type CardNode = Node<{ step: RunNode; title: string; live: Live | undefined; following: boolean; isOutput: boolean }, 'card'>;

/** Names and numbers say more in a small space than ids and time stamps do. */
function columnsToShow(look: Look) {
  const plain = look.columns.filter((c) => !/(_id|_at)$/.test(c.name) && !['season', 'row'].includes(c.name));
  return (plain.length ? plain : look.columns).slice(0, 4);
}

function Card({ data, selected }: NodeProps<CardNode>) {
  const { step, title, live, following, isOutput } = data;
  const far = useStore((s) => s.transform[2] < 0.42);
  const kind = KIND[step.kind];
  const look = live?.outputs[0];
  const waiting = live?.status === 'warmup';
  const untouched = following && look?.matched === 0;
  const columns = look ? columnsToShow(look) : [];
  return (
    <div style={{ width: WIDTH, height: HEIGHT }} className={`relative overflow-hidden rounded-xl border-2 bg-[#1c1c1a] ${selected ? 'border-[#ffb59e]' : 'border-white/15 hover:border-white/40'} ${untouched ? 'opacity-40' : ''}`}>
      <span className={`absolute inset-y-0 left-0 w-1.5 ${kind.stripe}`} />
      {step.kind !== 'source' && <Handle type="target" position={Position.Left} isConnectable={false} />}
      <div className="flex h-full flex-col py-4 pl-6 pr-4">
        <div className={far ? 'text-2xl' : 'text-[13px]'}><span className={kind.text}>{isOutput ? 'Final picks' : kind.label}</span></div>
        <div className={`font-medium leading-tight text-[#e5e2de] ${far ? 'mt-1 line-clamp-3 text-[36px]' : 'truncate text-lg'}`}>{title}</div>
        {far ? (
          <div className={`mt-auto text-[26px] ${waiting ? 'text-[#ffb59e]' : 'text-[#a5a59f]'}`}>{waiting ? 'Waiting' : look && `${(following ? look.matched : look.total).toLocaleString()} rows`}</div>
        ) : (
          <>
            <div className={`text-[13px] ${waiting ? 'text-[#ffb59e]' : 'text-[#a5a59f]'}`}>
              {!live && 'Loading…'}
              {waiting && `Waiting for ${live.detail}`}
              {live && !waiting && look && `${following ? `${look.matched.toLocaleString()} of ` : ''}${look.total.toLocaleString()} ${look.total === 1 ? 'row' : 'rows'}${live.seconds >= 0.001 ? `, took ${Math.round(live.seconds * 1000)} ms` : ''}`}
            </div>
            {look && look.rows.length > 0 && (
              <table className="mt-3 w-full table-fixed text-left text-[13px]">
                <colgroup>{columns.map((c) => <col key={c.name} style={{ width: /name/.test(c.name) ? '40%' : undefined }} />)}</colgroup>
                <thead><tr className="text-[#a5a59f]">{columns.map((c) => <th key={c.name} className={`truncate pb-1 pr-2 font-normal ${c.type === 'number' ? 'text-right' : ''}`}>{words(c.name)}</th>)}</tr></thead>
                <tbody>
                  {look.rows.map((row, i) => (
                    <tr key={i} className="border-t border-white/5">{columns.map((c) => <td key={c.name} className={`truncate py-1.5 pr-2 ${c.type === 'number' ? 'text-right tabular-nums' : ''}`}>{show(row[c.name], c.type)}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            )}
            {untouched && <p className="mt-3 text-[13px] text-[#a5a59f]">Nothing here about this.</p>}
            {look?.note && !waiting && <p className="mt-3 line-clamp-3 text-[13px] text-[#ffdbd0]">{look.note}</p>}
          </>
        )}
      </div>
      {!isOutput && <Handle type="source" position={Position.Right} isConnectable={false} />}
    </div>
  );
}

const nodeTypes = { card: Card };

/** Brings the chosen step into the part of the canvas that the panel leaves free. */
function Focus({ at }: { at: { x: number; y: number } | null }) {
  const { setCenter, fitView } = useReactFlow();
  const width = useStore((s) => s.width);
  const height = useStore((s) => s.height);
  const x = at?.x, y = at?.y;
  useEffect(() => {
    const wait = setTimeout(() => {
      if (x !== undefined && y !== undefined) void setCenter(x + WIDTH / 2, y + HEIGHT / 2, { zoom: 0.8, duration: 400 });
      else void fitView({ padding: 0.05, duration: 300, minZoom: width < 768 ? 0.3 : 0.1 });
    }, 60); // after the canvas has its new size
    return () => clearTimeout(wait);
  }, [x, y, width, height, setCenter, fitView]);
  return null;
}

export function InsideGraph({ run, live, selected, onSelect }: { run: RunDetail; live: Inside | null; selected: string | null; onSelect: (name: string | null) => void }) {
  const places = useMemo(() => place(run, WIDTH + 110, HEIGHT + 46), [run]);
  const nodes: CardNode[] = run.nodes.map((step) => ({
    id: step.name, type: 'card', position: places.get(step.name)!, selected: step.name === selected, ariaLabel: stepTitle(run.nodes, step.name),
    data: { step, title: stepTitle(run.nodes, step.name), live: live?.steps[step.name], following: live?.following != null, isOutput: run.graph.output.split('.')[0] === step.name },
  }));
  const edges: Edge[] = run.graph.edges.map(([from, to]) => {
    const source = from.split('.')[0], target = to.split('.')[0];
    const color = target === selected ? '#accec5' : source === selected ? '#ffb59e' : '#77776f';
    return { id: `${from}>${to}`, source, target, style: { stroke: color, strokeWidth: color === '#77776f' ? 2 : 4 }, markerEnd: { type: MarkerType.ArrowClosed, color } };
  });
  return (
    <ReactFlow
      nodes={nodes} edges={edges} nodeTypes={nodeTypes} colorMode="dark" minZoom={0.1} maxZoom={1.6} style={{ background: 'transparent' }}
      nodesDraggable={false} nodesConnectable={false} edgesFocusable={false} deleteKeyCode={null} onNodeClick={(_, n) => onSelect(n.id)} onPaneClick={() => onSelect(null)}
    >
      <Background color="#33332f" gap={28} />
      <Controls showInteractive={false} />
      <Focus at={selected ? places.get(selected) ?? null : null} />
    </ReactFlow>
  );
}
