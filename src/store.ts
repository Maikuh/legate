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
  unavailable?: boolean;
};
type Change = { message: string; rows: Setting[] | null };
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
  change: callable<[string, string], Change>("change"),
  firmwarePanel: callable<[string], Record<string, FirmwareRecord>>("firmware_panel"),
  firmware: callable<[string, Values | null, string, string], FirmwareRecord>("firmware"),
  analog: callable<[[string, Values, string][], string], Record<string, FirmwareRecord>>("analog"),
  thermal: callable<[string | null, string], string>("thermal"),
  cooling: callable<[number[] | null, number[]], Fan>("cooling"),
  telemetry: callable<[], Telemetry>("telemetry"),
  battery: callable<[], Battery>("battery"),
  toastShown: callable<[number], void>("toast_shown"),
  frontendReady: callable<[], string[]>("frontend_ready"),
  updateStatus: callable<[boolean], string>("update_status"),
  downloadUpdate: callable<[], { artifact: string; version: string; sha256: string }>("download_update"),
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
  messages: {} as Record<string, string>,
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
  newVersion: "",
  updateBusy: "" as "" | "check" | "download",
};
export type State = typeof initial;
let state: State = initial;
const listeners = new Set<() => void>();

export function update(patch: Partial<State>) {
  state = { ...state, ...patch };
  listeners.forEach((fn) => fn());
}
export const getState = () => state;
/** Rerenders only when the selected value changes, so select existing values rather than build new ones. */
export function useStore<T>(select: (state: State) => T): T {
  return useSyncExternalStore(
    (fn) => {
      listeners.add(fn);
      return () => {
        listeners.delete(fn);
      };
    },
    () => select(state),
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

const CONTROLLER = [undefined, "Controller", "Firmware", "Hardware"];
const NO_CONTROLLER = "No Legion controller found. Connect both controllers and check the hid-lenovo-go driver.";

// Values the user is still moving a slider to; rows read meanwhile must not undo them.
const sliding = new Map<string, { value: string; timer: ReturnType<typeof setTimeout> }>();
const COLOR = ["color", "color_rgb"];
const PICKER = { customColor: false, hueSat: undefined, hexDraft: undefined };

function showRows(fresh: Setting[], changedId = "") {
  const colorOf = (rows: Setting[]) => rows.find((r) => r.id === "color_rgb")?.value;
  const [before, after] = [colorOf(state.rows), colorOf(fresh)];
  const recolored = !!before && !!after && before !== after && !COLOR.includes(changedId);
  update({
    rows: fresh.map((r) => (sliding.has(r.id) ? { ...r, value: sliding.get(r.id)!.value } : r)),
    // Another program changed the colour, so the picker's own draft no longer describes it.
    ...(recolored ? PICKER : {}),
  });
}

export async function refreshSettings() {
  try {
    const rows = await rpc.settings();
    refreshedAt = Date.now();
    showRows(rows);
    update({ note: rows.some((r) => CONTROLLER.includes(r.section)) ? "" : NO_CONTROLLER });
  } catch (e) {
    update({ note: errorText(e) });
  }
}

export const setMessage = (id: string, text: string) => update({ messages: { ...state.messages, [id]: text } });

// Quick driver changes queue up instead of being dropped while another runs.
let queue = Promise.resolve();
export function changeSetting(id: string, value: string) {
  queue = queue.then(async () => {
    try {
      const { message, rows } = await rpc.change(id, value);
      if (rows) {
        const read = new Map(rows.map((r) => [r.id, r]));
        showRows(
          state.rows.map((r) => read.get(r.id) ?? r),
          id,
        );
      } else {
        await refreshSettings();
      }
      setMessage(id, message);
    } catch (e) {
      await refreshSettings();
      if (COLOR.includes(id)) update({ hueSat: undefined, hexDraft: undefined });
      setMessage(id, errorText(e));
    }
  });
  return queue;
}

/** Sliders emit every step while held; write only the value the user settles on, per setting. */
export function slideSetting(id: string, value: string) {
  clearTimeout(sliding.get(id)?.timer);
  const timer = setTimeout(() => {
    sliding.delete(id);
    void changeSetting(id, value);
  }, 400);
  sliding.set(id, { value, timer });
  update({ rows: state.rows.map((r) => (r.id === id ? { ...r, value } : r)) });
}

export const pretty = (s: string) =>
  s === "true" ? "On" : s === "false" ? "Off" : s ? s[0].toUpperCase() + s.slice(1) : "—";
