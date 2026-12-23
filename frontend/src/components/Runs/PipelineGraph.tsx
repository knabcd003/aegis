import { useMemo } from 'react';
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { stepTitle, type RunDetail, type RunNode } from '@/components/Runs/runs';

const COLUMN = 226;
const ROW = 104;

type Pictured = Pick<RunDetail, 'nodes' | 'graph'>;
type StepNode = Node<{ step: RunNode; title: string; isOutput: boolean }, 'step'>;

const KIND = {
  source: { label: 'Data', stripe: 'bg-[#accec5]', text: 'text-[#accec5]' },
  block: { label: 'Step', stripe: 'bg-[#ffb59e]', text: 'text-[#ffb59e]' },
  model: { label: 'Model', stripe: 'bg-[#b8a9f5]', text: 'text-[#b8a9f5]' },
};

function Step({ data, selected }: NodeProps<StepNode>) {
  const { step, title, isOutput } = data;
  const kind = KIND[step.kind];
  return (
    <div className={`relative w-[186px] overflow-hidden rounded-lg border bg-[#1c1c1a] pl-4 pr-3 py-2.5 ${selected ? 'border-[#e5e2de]' : 'border-white/15 hover:border-white/40'}`}>
      <span className={`absolute inset-y-0 left-0 w-1 ${kind.stripe}`} />
      {step.kind !== 'source' && <Handle type="target" position={Position.Left} isConnectable={false} />}
      <div className={`text-[11px] ${kind.text}`}>{isOutput ? 'Final picks' : kind.label}</div>
      <div className="line-clamp-2 min-h-[2.5em] text-[13px] font-medium leading-tight text-[#e5e2de]" title={step.summary ?? undefined}>{title}</div>
      {!isOutput && <Handle type="source" position={Position.Right} isConnectable={false} />}
    </div>
  );
}

const nodeTypes = { step: Step };

/** Left to right by dependency. Data sits just before the first step that reads it. */
function place(run: Pictured): Map<string, { x: number; y: number }> {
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
  const settle = (names: string[]) => names.forEach((name, i) => y.set(name, (i - (names.length - 1) / 2) * ROW));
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
  return new Map(run.nodes.map((n) => [n.name, { x: depth.get(n.name)! * COLUMN, y: y.get(n.name)! }]));
}

interface Props {
  run: Pictured;
  selectedStep: string | null;
  selectedConnection: string | null;
  onStep: (name: string) => void;
  onConnection: (ref: string) => void;
}

export function PipelineGraph({ run, selectedStep, selectedConnection, onStep, onConnection }: Props) {
  const places = useMemo(() => place(run), [run]);
  const nodes: StepNode[] = run.nodes.map((step) => ({
    id: step.name, type: 'step', position: places.get(step.name)!, selected: step.name === selectedStep,
    data: { step, title: stepTitle(run.nodes, step.name), isOutput: run.graph.output.split('.')[0] === step.name }, ariaLabel: stepTitle(run.nodes, step.name),
  }));
  const edges: Edge[] = run.graph.edges.map(([from, to]) => {
    const on = from === selectedConnection;
    const near = selectedStep !== null && (from.split('.')[0] === selectedStep || to.split('.')[0] === selectedStep);
    const color = on ? '#ffb59e' : near ? '#e5e2de' : '#77776f';
    return {
      id: `${from}>${to}`, source: from.split('.')[0], target: to.split('.')[0], interactionWidth: 28, zIndex: on ? 1 : 0,
      style: { stroke: color, strokeWidth: on ? 3 : 1.5, cursor: 'pointer' }, markerEnd: { type: MarkerType.ArrowClosed, color },
      ariaLabel: `Data from ${stepTitle(run.nodes, from.split('.')[0])} to ${stepTitle(run.nodes, to.split('.')[0])}`,
    };
  });
  return (
    <ReactFlow
      nodes={nodes} edges={edges} nodeTypes={nodeTypes} colorMode="dark" fitView fitViewOptions={{ padding: 0.08, minZoom: 0.7 }} minZoom={0.2}
      nodesDraggable={false} nodesConnectable={false} deleteKeyCode={null} zoomOnScroll={false} preventScrolling={false}
      onNodeClick={(_, n) => onStep(n.id)} onEdgeClick={(_, e) => onConnection(e.id.split('>')[0])}
      style={{ background: 'transparent' }}
    >
      <Background color="#33332f" gap={22} />
      <Controls showInteractive={false} />
    </ReactFlow>
  );
}
