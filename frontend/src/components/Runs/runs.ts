import { useEffect, useState } from 'react';

const API = 'http://localhost:8000/api/runs';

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

interface Loaded<T> {
  path: string | null;
  data: T | null;
  error: string | null;
}

/** Loads one address. While a new address loads, `data` still holds the previous answer. */
export function useRunsApi<T>(path: string | null) {
  const [state, setState] = useState<Loaded<T>>({ path: null, data: null, error: null });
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
        setState({ path, data: null, error: offline ? 'The Aegis server is not answering on port 8000. Start it, then reload this page.' : e.message });
      });
    return () => stop.abort();
  }, [path]);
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
