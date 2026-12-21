import { callable } from "@decky/api";
import { useSyncExternalStore } from "react";

export type Setting = {
  id: string;
  label: string;
  value: string;
  options: string[];
  light?: boolean;
  section?: string;
  actions?: string[];
  platform?: string | null;
  error?: string;
};
export type Values = (string | number)[];
export type FirmwareRecord = { values: Values; token: string; transport: string; readonly?: boolean; rear?: boolean };
export type Telemetry = {
  cpu?: number;
  fan?: number;
  profile?: string;
  kernel?: string;
  restore?: string;
  boost?: string;
};
export type Battery = {
  capacity?: number;
  status?: string;
  health?: number;
  full_wh?: number;
  design_wh?: number;
  cycles?: number;
  power_w?: number;
};
export type Fan = {
  points: number[];
  original: number[];
  custom: number[];
  presets: Record<string, number[]>;
  choices: number[][];
  labels: number[];
  rpm: number;
};

export const rpc = {
  settings: callable<[], Setting[]>("settings"),
  change: callable<[string, string], string>("change"),
  firmwarePanel: callable<[string], Record<string, FirmwareRecord>>("firmware_panel"),
  firmware: callable<[string, Values | null, string, string], FirmwareRecord>("firmware"),
  analog: callable<[[string, Values, string][], string], Record<string, FirmwareRecord>>("analog"),
  thermal: callable<[string | null, string], string>("thermal"),
  cooling: callable<[number[] | null, number[]], Fan>("cooling"),
  telemetry: callable<[], Telemetry>("telemetry"),
  battery: callable<[], Battery>("battery"),
  toastShown: callable<[number], void>("toast_shown"),
  frontendReady: callable<[], string[]>("frontend_ready"),
};

// Decky Loader drops the Python message (it reads `error` where the backend sends `message`),
// so the text survives only as the traceback's last line.
export const errorText = (e: unknown) => {
  const traceback = (e as { pythonTraceback?: string } | null)?.pythonTraceback;
  const last =
    (traceback || String(e))
      .split("\n")
      .map((l) => l.trim())
      .filter(Boolean)
      .pop() || "";
  return last.replace(/^(\w+\.)*\w*(Error|Exception):\s*/, "") || "Request failed. See the Legate log in Decky.";
};

// Decky remounts the Quick Access content when a dropdown closes, so all UI
// state lives at module scope instead of in component state.
const initial = {
  rows: [] as Setting[],
  loaded: false,
  busy: "" as string,
  note: "",
  records: {} as Record<string, FirmwareRecord>,
  original: {} as Record<string, FirmwareRecord>,
  drafts: {} as Record<string, Values>,
  firmwareNote: "",
  coolingOpen: false,
  profile: "",
  fan: undefined as Fan | undefined,
  fanDraft: [] as number[],
  coolingNote: "",
  virtualOpen: false,
  pending: undefined as { id: string; value: string } | undefined,
  customColor: false,
  colorInput: "hsv" as "hsv" | "hex",
  hexDraft: undefined as string | undefined,
  telemetry: {} as Telemetry,
  battery: {} as Battery,
  hueSat: undefined as [number, number] | undefined,
};
export type State = typeof initial;
let state: State = initial;
const listeners = new Set<() => void>();

export function update(patch: Partial<State>) {
  state = { ...state, ...patch };
  listeners.forEach((fn) => fn());
}
export const getState = () => state;
export function useStore() {
  return useSyncExternalStore(
    (fn) => {
      listeners.add(fn);
      return () => {
        listeners.delete(fn);
      };
    },
    () => state,
  );
}

/** Runs one backend call at a time and keeps the panel disabled meanwhile. */
export async function run<T>(label: string, task: () => Promise<T>): Promise<T | undefined> {
  if (state.busy) return undefined;
  update({ busy: label });
  try {
    return await task();
  } finally {
    update({ busy: "" });
  }
}

// Values can change while the panel is closed (Steam lighting, sleep), so reopening rereads them.
const STALE_MS = 30_000;
let refreshedAt = 0;
export const isStale = () => Date.now() - refreshedAt > STALE_MS;

export async function refreshSettings(message = "") {
  try {
    const rows = await rpc.settings();
    refreshedAt = Date.now();
    update({
      rows,
      note: rows.length
        ? message
        : "No Legion controller found. Connect both controllers and check the hid-lenovo-go driver.",
    });
  } catch (e) {
    update({ note: errorText(e) });
  }
}

// Quick driver changes queue up instead of being dropped while another runs.
let queue = Promise.resolve();
export function changeSetting(id: string, value: string) {
  queue = queue.then(async () => {
    try {
      const message = await rpc.change(id, value);
      await refreshSettings(message);
    } catch (e) {
      await refreshSettings(errorText(e));
    }
  });
  return queue;
}

export const pretty = (s: string) =>
  s === "true" ? "On" : s === "false" ? "Off" : s ? s[0].toUpperCase() + s.slice(1) : "—";
