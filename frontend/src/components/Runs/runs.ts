import { useEffect, useState } from 'react';

export const API = 'http://localhost:8000/api';
export const OFFLINE = 'The Aegis server is not answering on port 8000. Start it, then reload this page.';

export interface RunSummary {
  id: string;
  system_id: string;
  description: string;
  study: string | null;
  decision: string | null;
  attempt: number | null;
  workspace: string;
  saved_at: string;
  nodes: number;
  priced: number;
  recommended: number;
}

export interface PortInfo {
  type?: string;
  description?: string;
}

export interface RunNode {
  name: string;
  title: string | null;
  item: string;
  kind: 'source' | 'block' | 'model';
  params: Record<string, unknown>;
  param_info: Record<string, { description?: string; default?: unknown }>;
  summary: string | null;
  explanation: string | null;
  failure_modes: string[] | null;
  inputs: Record<string, PortInfo> | null;
  outputs: Record<string, PortInfo> | null;
  visibility: string | null;
  ran: number;
  waited: number;
  waiting_for: Record<string, number>;
  seconds: number;
}

export interface Comparison {
  contracts?: number;
  events?: number;
  beats_market?: number;
  pass_mark?: number;
}

export interface RunDetail extends Omit<RunSummary, 'nodes'> {
  study_result: {
    name?: string;
    hypothesis?: string | null;
    edit?: string[] | null;
    reason?: string | null;
    decision?: string | null;
    pass_mark?: number | null;
    open?: Comparison | null;
    reserve?: Comparison | null;
    lessons?: string[];
  };
  graph: { edges: [string, string][]; output: string; lead_minutes: number; schedule: string };
  nodes: RunNode[];
  moments: string[];
  edge_counts: Record<string, { moments: number; rows: number; missing: number }>;
  metrics: { priced?: number; events?: number; recommended?: number; won?: number; win_rate?: number; break_even?: number; roi?: number };
  problems: string[];
}

export interface Attempt {
  system_id: string;
  at: string;
  attempt: number;
  hypothesis: string;
  edit: string[];
  proposer: string;
  pass_mark: number;
  decision: string | null;
  reason: string | null;
  first_test: number | null;
  retest: number | null;
  retest_pass_mark: number | null;
  picks: { recommended?: number; roi?: number };
  lessons: string[];
  run_id: string | null;
}

export interface Progress {
  attempts: number;
  attempts_before_study: number;
  next_pass_mark: number;
  passed_first: number;
  retests: number;
  next_retest_mark: number;
  confirmed: number;
  exam: 'passed' | 'failed' | 'used' | 'none' | 'waiting' | 'locked' | 'unlocked';
  exam_needs: number;
}

export interface PipelineSummary {
  id: string;
  title: string;
  goal: string;
  workspace: string;
  status: { state: 'unstudied' | 'new' | 'searching' | 'ready' | 'proven' | 'failed'; label: string; next: string };
  progress: Progress | null;
  needs_you: string[];
  runs: number;
  systems: number;
  last_activity: string | null;
}

export interface Activity {
  at: string;
  text: string;
  more: string | null;
  pipeline?: string;
  title?: string;
}

export interface Overview {
  pipelines: PipelineSummary[];
  activity: Activity[];
}

export interface Agents {
  free_models: string[];
  paid_model: string | null;
  budget: number;
  spent: number | null;
}

export interface ModelConnection {
  provider: string;
  model: string;
  use: string;
  missing: string[];
}

interface Span {
  start: string;
  end: string;
}

export interface PipelineDetail extends PipelineSummary {
  problems: string[];
  attempts: Attempt[];
  activity: Activity[];
  current: { system_id: string; description: string; graph: RunDetail['graph']; nodes: RunNode[]; run_id: string | null };
  earlier: { name: string; attempts: number; lesson: string }[];
  wanted: { at: string; reason: string; needs: string[] } | null;
  windows: { practice: Span; retest: Span[]; final: Span[] } | null;
  run_list: RunSummary[];
}

export interface DataSource {
  name: string;
  item: string;
  summary: string;
  rows: number;
  newest: string | null;
  problem: string | null;
}

export type Cell = string | number | boolean | null;

export interface Connection {
  ref: string;
  at: string;
  is_source: boolean;
  total: number;
  matched: number;
  offset: number;
  note: string | null;
  columns: { name: string; type: 'number' | 'time' | 'yes_no' | 'text'; missing: number }[];
  rows: Record<string, Cell>[];
}

export interface Picks {
  total: number;
  rows: Record<string, Cell>[];
}

/** A first look at one output of a step. The low, middle, high, bars and common values come only with full details. */
export interface Look {
  ref: string;
  port?: string;
  total: number;
  matched: number;
  note: string | null;
  columns: {
    name: string; type: string; missing?: number; distinct?: number; low?: number; middle?: number; high?: number; bars?: number[];
    first?: string; last?: string; common?: { value: string; count: number }[];
  }[];
  rows: Record<string, Cell>[];
}

export interface Inside {
  at: string;
  following: number | null;
  steps: Record<string, { status: string; detail: string | null; seconds: number; outputs: Look[] }>;
}

export interface StepInside {
  name: string;
  at: string;
  history: { at: string; rows: number; status: string; seconds: number }[];
  code: string | null;
  inputs: Look[];
  outputs: Look[];
}

interface Loaded<T> {
  path: string | null;
  data: T | null;
  error: string | null;
}

const CHANGED = 'aegis-changed';

/** Call after something on the server changed, so every open page loads its data again. */
export const refreshPages = () => window.dispatchEvent(new Event(CHANGED));

/** Loads one address. While a new address loads, `data` still holds the previous answer. */
export function useApi<T>(path: string | null) {
  const [state, setState] = useState<Loaded<T>>({ path: null, data: null, error: null });
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const again = () => setVersion((v) => v + 1);
    window.addEventListener(CHANGED, again);
    return () => window.removeEventListener(CHANGED, again);
  }, []);
  useEffect(() => {
    if (path === null) return;
    const stop = new AbortController();
    fetch(API + path, { signal: stop.signal })
      .then(async (r) => {
        const body = await r.json();
        if (!r.ok) throw new Error(typeof body.detail === 'string' ? body.detail : `The server answered ${r.status}.`);
        setState({ path, data: body, error: null });
      })
      .catch((e: Error) => {
        if (e.name === 'AbortError') return;
        const offline = e instanceof TypeError;
        setState({ path, data: null, error: offline ? OFFLINE : e.message });
      });
    return () => stop.abort();
  }, [path, version]);
  return { data: state.data, error: state.path === path ? state.error : null, loading: path !== null && state.path !== path };
}

const VERDICTS: Record<string, { label: string; tone: 'good' | 'mixed' | 'bad' }> = {
  confirmed: { label: 'Beat the market twice', tone: 'good' },
  improved: { label: 'Better than before, not the market', tone: 'mixed' },
  rejected: { label: 'No improvement', tone: 'bad' },
  failed_retest: { label: 'Failed the retest', tone: 'bad' },
  error: { label: 'Stopped with an error', tone: 'bad' },
};

export const verdict = (decision: string | null | undefined) => (decision ? VERDICTS[decision] ?? { label: decision, tone: 'mixed' as const } : null);

export const words = (name: string) => name.replaceAll('_', ' ');

/** A step is shown by what it is, not by the short name it has inside the system file. */
export function stepTitle(nodes: Pick<RunNode, 'name' | 'item' | 'title'>[], name: string) {
  const id = (n: { item: string }) => n.item.split('@')[0];
  const step = nodes.find((n) => n.name === name);
  if (!step) return words(name);
  const text = step.title ?? words(id(step));
  const title = text[0].toUpperCase() + text.slice(1);
  return nodes.filter((n) => id(n) === id(step)).length > 1 ? `${title} (${words(name)})` : title;
}

/** A calendar date with no time, which must not shift with the time zone. */
export const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });

export const percent = (x: number | null | undefined, digits = 0) => (x === null || x === undefined ? '–' : `${(x * 100).toFixed(digits)}%`);

/** Run times are UTC without a marker; show them in the reader's own time zone. */
export const when = (iso: string, withYear = false) =>
  new Date(/(Z|[+-]\d\d:\d\d)$/.test(iso) ? iso : `${iso}Z`).toLocaleString(undefined, {
    weekday: withYear ? undefined : 'short', month: 'short', day: 'numeric', year: withYear ? 'numeric' : undefined, hour: 'numeric', minute: '2-digit',
  });

export function show(value: Cell, type?: string): string {
  if (value === null || value === undefined) return '–';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (typeof value === 'number') return Number.isInteger(value) ? String(value) : String(Number(value.toPrecision(4)));
  return type === 'time' ? when(value) : value;
}
