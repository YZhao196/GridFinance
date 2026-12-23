// The one place the frontend talks to the backend. Nothing else calls fetch.
export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

/** The launcher puts a fresh token in the URL fragment; keep it in this tab only. */
function readToken(): string {
  try {
    const fromHash = new URLSearchParams(location.hash.replace(/^#/, "")).get("token");
    if (fromHash) {
      sessionStorage.setItem("gridfinance.token", fromHash);
      history.replaceState(null, "", location.pathname + location.search);
      return fromHash;
    }
    return sessionStorage.getItem("gridfinance.token") ?? "";
  } catch {
    return "";
  }
}
const TOKEN = readToken();

async function request<T>(method: string, url: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      headers: {
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(TOKEN ? { "X-GridFinance-Token": TOKEN } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError(0, "The app could not reach its server. Check that GridFinance is still running.");
  }
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    /* a non-JSON body is reported below */
  }
  if (!res.ok) {
    const message = res.status === 401
      ? "This window is not authorised. Open GridFinance from its launcher."
      : (data as { error?: string } | null)?.error ?? `The server answered ${res.status}.`;
    throw new ApiError(res.status, message);
  }
  return data as T;
}

export const api = {
  get: <T>(url: string) => request<T>("GET", url),
  post: <T>(url: string, body: unknown = {}, signal?: AbortSignal) => request<T>("POST", url, body, signal),
  put: <T>(url: string, body: unknown = {}) => request<T>("PUT", url, body),
  patch: <T>(url: string, body: unknown = {}) => request<T>("PATCH", url, body),
  del: <T>(url: string) => request<T>("DELETE", url, {}),
};

export const qs = (params: Record<string, string | number | boolean | null | undefined>) => {
  const out = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") out.set(k, String(v));
  const s = out.toString();
  return s ? `?${s}` : "";
};

// ---- wire types -------------------------------------------------------------

export type Ref = { kind?: string; id?: string; [k: string]: any };
export interface Row {
  label: string;
  value: number | null;
  detail: string;
  sign: number;
  tags: string[];
  target: Record<string, any>;
  reference: Ref;
}
export interface WidgetData {
  value: number | null;
  delta: number | null;
  sign: number;
  note: string | null;
  is_empty: boolean;
  has_series: boolean;
  series: [string, number][] | null;
  rows: Row[] | null;
  extra: Record<string, any>;
}
export interface TileResult {
  data?: WidgetData | null;
  error?: string;
}
export interface Placed {
  widget: string;
  x: number;
  y: number;
  w: number;
  h: number;
  config: Record<string, any>;
}
export interface Canvas {
  id: string;
  name: string;
  widgets: Placed[];
  updated_at?: string;
}
export interface LayoutPeer {
  id: string;
  name: string;
  dns_name: string;
  os: string;
  ip: string;
  online: boolean;
}
export interface LayoutState {
  device: { id: string; name: string };
  tailscale: {
    installed: boolean;
    running: boolean;
    ip: string;
    name: string;
    version: string;
    peers: LayoutPeer[];
    error: string;
  };
  enabled: boolean;
  running: boolean;
  host: string;
  address: string;
  port: number;
  key_present: boolean;
  last: string;
  error: string;
}
export interface Account {
  id: string;
  name: string;
  kind: string;
  balance: number;
  currency: string;
  masked: string;
  provider: string;
  balance_as_of: string | null;
}
export interface Settings {
  lens: string;
  anchor: string | null;
  canvas_active: string;
  animate: boolean;
  currency: string;
  ai_provider: string;
  ai_model: string;
  ai_effort: string;
  ai_base_url: string;
  ai_writes: boolean;
  review_threshold: number;
  enable_bank_sync: boolean;
  feed_provider: string;
  feed_include_pending: boolean;
  inbox_poll_minutes: number;
  inbox_auto_import: boolean;
  feed_poll_minutes: number;
  sheets_enabled: boolean;
  sheets_url: string;
  feed_last_sync: string;
  update_checks: boolean;
  update_dismissed: string;
  ai_sql: boolean;
  onboarded: boolean;
}
export interface Bootstrap {
  app_version: string;
  today: string;
  settings: Settings;
  canvases: Canvas[];
  accounts: Account[];
  has_data: boolean;
  categories: { names: string[]; options: string[]; parents: Record<string, string | null>; top: string[] };
  hooks: string[];
  account_scoped: string[];
  views: Record<string, { id: string; label: string }[]>;
  custom_tiles: { id: string; title: string; kind: string; sql: string; value_column: string; label_column: string; x_column: string; y_column: string; unit: string }[];
  ai: { provider: string; model: string; configured: boolean; reason: string | null; writes: boolean; confirm: boolean; proposals: { id: string; tool: string; args: Record<string, any>; at: string; summary?: string }[] };
  secrets: Record<string, boolean>;
  secrets_broken: string[];
  secrets_plain: string[];
  notes: string[];
  read_only: boolean;
  data_dir: string;
  data_warning: string;
  profile_external_change: boolean;
  afm_found: boolean;
  layout: LayoutState;
  version: number;
}
export interface Period {
  lens: string;
  start: string;
  end: string;
  label: string;
}
export interface Txn {
  id: string;
  date: string | null;
  amount: number;
  description: string;
  account: string;
  category: string | null;
  tags: string[];
  merchant: string | null;
  note: string;
  needs_review: boolean;
  category_source: string;
  category_confidence: number | null;
  status: string;
}
