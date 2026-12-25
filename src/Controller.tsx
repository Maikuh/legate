import { ButtonItem, DropdownItem, Field, PanelSection, PanelSectionRow, SliderField, ToggleField } from "@decky/ui";
import { useEffect, type ReactElement } from "react";
import { Message } from "./Message";
import {
  FirmwareRecord,
  Setting,
  Values,
  changeSetting,
  errorText,
  getState,
  refreshSettings,
  rpc,
  run,
  update,
  useStore,
} from "./store";

const REAR = ["Y1", "Y2", "Y3", "M2", "M3"];
const ANALOG = ["Left Trigger", "Right Trigger", "Left Dead zone", "Right Dead zone", "Left Curve", "Right Curve"];
const ORDER = [
  "A",
  "B",
  "X",
  "Y",
  "LB",
  "RB",
  "LT",
  "RT",
  "Up",
  "Down",
  "Left",
  "Right",
  "L3",
  "R3",
  "LS↑",
  "LS↓",
  "LS←",
  "LS→",
  "RS↑",
  "RS↓",
  "RS←",
  "RS→",
  "View",
  "Menu",
];
const NAMES: Record<string, string> = {
  Up: "D-pad up",
  Down: "D-pad down",
  Left: "D-pad left",
  Right: "D-pad right",
  L3: "Left stick click",
  R3: "Right stick click",
  "LS↑": "Left stick up",
  "LS↓": "Left stick down",
  "LS←": "Left stick left",
  "LS→": "Left stick right",
  "RS↑": "Right stick up",
  "RS↓": "Right stick down",
  "RS←": "Right stick left",
  "RS→": "Right stick right",
};
const UNASSIGNED = "Unassigned";

const same = (a: Values = [], b: Values = []) => a.length === b.length && a.every((v, i) => v === b[i]);
const changed = () => {
  const { records, drafts } = getState();
  return ANALOG.filter((n) => records[n] && !records[n].readonly && !same(records[n].values, drafts[n]));
};

async function load() {
  await run("load", async () => {
    update({ firmwareNote: "" });
    try {
      const result = await rpc.firmwarePanel("auto");
      const { original } = getState();
      update({
        records: result,
        loaded: Object.keys(result).length > 0,
        original: { ...result, ...original },
        drafts: Object.fromEntries(Object.entries(result).map(([k, r]) => [k, r.values])),
        firmwareNote: Object.keys(result).length ? "" : "The controller did not answer. Reconnect it and try again.",
      });
    } catch (e) {
      update({ records: {}, loaded: false, firmwareNote: errorText(e) });
    }
    // A USB read rebinds the HID driver, which can reset the controller mode.
    await refreshSettings();
  });
}

async function save(task: () => Promise<Record<string, FirmwareRecord>>) {
  try {
    const saved = await task();
    const { records, drafts } = getState();
    const values = Object.fromEntries(Object.entries(saved).map(([k, r]) => [k, r.values]));
    update({ records: { ...records, ...saved }, drafts: { ...drafts, ...values } });
  } catch (e) {
    // Never keep editing on top of an unverified write.
    update({ records: {}, drafts: {}, loaded: false, firmwareNote: errorText(e) });
  }
}

const write = (name: string, values: Values) => {
  const { token, transport } = getState().records[name];
  return save(async () => ({ [name]: await rpc.firmware(name, values, token, transport) }));
};

async function assign(key: string, target: string) {
  await run("Map " + key, async () => {
    update({ firmwareNote: "" });
    await write("Map " + key, target === UNASSIGNED ? ["Clear"] : [target]);
    await refreshSettings();
  });
}

const LAYOUT = "Button layout";

async function setLayout(swapped: boolean) {
  await run(LAYOUT, async () => {
    update({ firmwareNote: "" });
    await write(LAYOUT, [swapped ? "Swapped" : "Standard"]);
    await refreshSettings();
  });
}

async function applyAnalog() {
  await run("analog", async () => {
    update({ firmwareNote: "" });
    const { records, drafts } = getState();
    const names = changed();
    await save(() =>
      rpc.analog(
        names.map((n) => [n, drafts[n], records[n].token]),
        records[names[0]].transport,
      ),
    );
    await refreshSettings();
  });
}

function setDraft(name: string, values: Values) {
  update({ drafts: { ...getState().drafts, [name]: values } });
}

function ModeToggle({ row, busy }: { row: Setting; busy: boolean }) {
  const windows = row.value === "windows";
  const description =
    getState().busy === "mode"
      ? "Switching…"
      : windows
        ? "Back-button mappings are active."
        : "Mappings only fire in Windows mode. Steam or a reconnect can switch back to Linux.";
  return (
    <PanelSectionRow>
      <ToggleField
        label="Windows mode"
        checked={windows}
        disabled={busy}
        description={description}
        onChange={(on) => run("mode", () => changeSetting("controller_os", on ? "windows" : "linux"))}
      />
    </PanelSectionRow>
  );
}

function BackButton({
  name,
  record,
  actions,
  busy,
  saving,
}: {
  name: string;
  record?: FirmwareRecord;
  actions: string[];
  busy: boolean;
  saving: boolean;
}) {
  const value = String(record?.values[0] ?? "");
  if (!record?.rear) {
    return (
      <PanelSectionRow>
        <Field label={name} description={record ? "Read only: not verified on this controller firmware" : "No reading"}>
          {NAMES[value] || value || "—"}
        </Field>
      </PanelSectionRow>
    );
  }
  const options = [UNASSIGNED, ...ORDER.filter((a) => actions.includes(a))];
  return (
    <PanelSectionRow>
      <DropdownItem
        label={name}
        description={saving ? "Saving…" : undefined}
        disabled={busy}
        selectedOption={value}
        rgOptions={options.map((data) => ({ data, label: NAMES[data] || data }))}
        onChange={({ data }) => {
          if (data !== value) void assign(name, data);
        }}
      />
    </PanelSectionRow>
  );
}

function Slider({
  label,
  value,
  min,
  max,
  onChange,
  busy,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  onChange: (v: number) => void;
  busy: boolean;
}) {
  return (
    <PanelSectionRow>
      <SliderField
        label={label}
        value={value}
        min={min}
        max={max}
        step={1}
        showValue
        valueSuffix="%"
        disabled={busy}
        onChange={onChange}
      />
    </PanelSectionRow>
  );
}

function Analog({ busy }: { busy: boolean }) {
  const records = useStore((s) => s.records);
  const drafts = useStore((s) => s.drafts);
  const original = useStore((s) => s.original);
  const num = (name: string) => (drafts[name] || []).map(Number);
  const rows: ReactElement[] = [];
  for (const side of ["Left", "Right"]) {
    const trigger = side + " Trigger";
    if (!records[trigger]) continue;
    const [start, full] = num(trigger);
    rows.push(
      <Slider
        key={trigger + "s"}
        label={side + " trigger starts at"}
        value={start}
        min={0}
        max={99}
        busy={busy}
        onChange={(v) => setDraft(trigger, [v, Math.max(full, v + 1)])}
      />,
      <Slider
        key={trigger + "f"}
        label={side + " trigger full at"}
        value={full}
        min={1}
        max={100}
        busy={busy}
        onChange={(v) => setDraft(trigger, [Math.min(start, v - 1), v])}
      />,
    );
  }
  for (const side of ["Left", "Right"]) {
    const zone = side + " Dead zone";
    if (records[zone]) {
      const [dz] = num(zone);
      rows.push(
        <Slider
          key={zone}
          label={side + " stick dead zone"}
          value={dz}
          min={1}
          max={Math.max(30, dz)}
          busy={busy}
          onChange={(v) => setDraft(zone, [v])}
        />,
      );
    }
    const curve = side + " Curve";
    if (records[curve]?.readonly) {
      // The all-zero curve has no known exact restore path, so it stays read only.
      rows.push(
        <PanelSectionRow key={curve}>
          <Field label={side + " stick curve"}>Stock</Field>
        </PanelSectionRow>,
      );
    } else if (records[curve]) {
      const [x1, y1, x2, y2] = num(curve);
      const set = (p: number[]) => setDraft(curve, p);
      rows.push(
        <Slider
          key={curve + 0}
          label={side + " curve point 1 in"}
          value={x1}
          min={0}
          max={99}
          busy={busy}
          onChange={(v) => set([v, y1, Math.max(x2, v + 1), y2])}
        />,
        <Slider
          key={curve + 1}
          label={side + " curve point 1 out"}
          value={y1}
          min={0}
          max={100}
          busy={busy}
          onChange={(v) => set([x1, v, x2, Math.max(y2, v)])}
        />,
        <Slider
          key={curve + 2}
          label={side + " curve point 2 in"}
          value={x2}
          min={1}
          max={100}
          busy={busy}
          onChange={(v) => set([Math.min(x1, v - 1), y1, v, y2])}
        />,
        <Slider
          key={curve + 3}
          label={side + " curve point 2 out"}
          value={y2}
          min={0}
          max={100}
          busy={busy}
          onChange={(v) => set([x1, Math.min(y1, v), x2, v])}
        />,
      );
    }
  }
  const layout = records[LAYOUT];
  if (layout) {
    rows.unshift(
      <PanelSectionRow key={LAYOUT}>
        <ToggleField
          label="Switch button layout"
          disabled={busy}
          checked={layout.values[0] === "Swapped"}
          description={
            getState().busy === LAYOUT
              ? "Saving…"
              : "Swaps View with Legion L and Menu with Legion R. Stored in the controller."
          }
          onChange={setLayout}
        />
      </PanelSectionRow>,
    );
  }
  if (!rows.length) return null;
  const pending = changed();
  const editable = ANALOG.filter((n) => records[n] && !records[n].readonly && original[n]);
  const restorable = !pending.length && editable.some((n) => !same(records[n].values, original[n].values));
  return (
    <PanelSection title={layout ? "Layout, triggers & sticks" : "Triggers & sticks"}>
      {rows}
      {pending.length > 0 && (
        <>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={applyAnalog}>
              {getState().busy === "analog"
                ? "Saving…"
                : pending.length === 1
                  ? "Save change"
                  : `Save ${pending.length} changes`}
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={busy}
              onClick={() =>
                update({ drafts: { ...drafts, ...Object.fromEntries(pending.map((n) => [n, records[n].values])) } })
              }
            >
              Discard
            </ButtonItem>
          </PanelSectionRow>
        </>
      )}
      {restorable && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={busy}
            onClick={() =>
              update({ drafts: { ...drafts, ...Object.fromEntries(editable.map((n) => [n, original[n].values])) } })
            }
          >
            Restore first reading
          </ButtonItem>
        </PanelSectionRow>
      )}
      {!pending.length && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={busy}
            onClick={load}
            description="Only needed after changing settings elsewhere, such as Legion Space."
          >
            {getState().busy === "load" ? "Reading controller…" : "Reload from controller"}
          </ButtonItem>
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}

const WHEEL_NAMES: Record<string, string> = {
  ...NAMES,
  Off: "Middle click (off)",
  Escape: "Escape key",
  Enter: "Enter key",
  Space: "Space key",
  Tab: "Tab key",
};

function WheelClick({ row, busy }: { row: Setting; busy: boolean }) {
  return (
    <PanelSection title="Wheel">
      <PanelSectionRow>
        <DropdownItem
          label={row.label}
          description="What pressing the right controller's wheel sends. Scrolling is not changed."
          disabled={busy}
          selectedOption={row.value}
          rgOptions={row.options.map((data) => ({ data, label: WHEEL_NAMES[data] || data }))}
          onChange={({ data }) => {
            if (data !== row.value) void changeSetting(row.id, data);
          }}
        />
      </PanelSectionRow>
      <Message id={row.id} />
    </PanelSection>
  );
}

function LoadButton({ locked, busy, what }: { locked: boolean; busy: string; what: string }) {
  return (
    <PanelSectionRow>
      <ButtonItem
        layout="below"
        disabled={locked}
        onClick={load}
        description={`Reads ${what}. The controller reconnects for a moment.`}
      >
        {busy === "load" ? "Reading controller…" : "Load controller settings"}
      </ButtonItem>
    </PanelSectionRow>
  );
}

// Reading rebinds the vendor interface (InputPlumber's source), so it is opt-in and runs
// at most once per plugin session. Writes refresh their own record; Reload covers the rest.
let autoLoaded = false;

function AutoLoad({ row, busy }: { row: Setting; busy: boolean }) {
  return (
    <PanelSection>
      <PanelSectionRow>
        <ToggleField
          label="Read when panel opens"
          checked={row.value === "true"}
          disabled={busy}
          description="Once per session. Controller input can pause for about a second while it reads."
          onChange={(on) => changeSetting(row.id, String(on))}
        />
      </PanelSectionRow>
      <Message id={row.id} />
    </PanelSection>
  );
}

export function Controller({
  firmware,
  mode,
  manager,
  autoLoad,
  wheel,
}: {
  firmware?: Setting;
  mode?: Setting;
  manager?: Setting;
  autoLoad?: Setting;
  wheel?: Setting;
}) {
  const loaded = useStore((s) => s.loaded);
  const busy = useStore((s) => s.busy);
  const records = useStore((s) => s.records);
  const firmwareNote = useStore((s) => s.firmwareNote);
  const idle = !busy;
  const wanted = autoLoad?.value === "true";
  const hasFirmware = !!firmware;
  useEffect(() => {
    if (hasFirmware && wanted && idle && !autoLoaded && !getState().loaded) {
      autoLoaded = true;
      void load();
    }
  }, [hasFirmware, wanted, idle]);
  if (!firmware && !mode) return null;
  const autoLoadToggle = firmware && autoLoad && <AutoLoad row={autoLoad} busy={!!busy} />;
  const locked = !!busy;
  const note = firmwareNote && (
    <PanelSectionRow>
      <Field description={firmwareNote} />
    </PanelSectionRow>
  );
  // With InputPlumber the firmware mappings fire on a pad Steam never sees, so only analog settings stay.
  if (manager) {
    return (
      <>
        <PanelSection title="Back buttons">
          <PanelSectionRow>
            <Field
              description={`${manager.value} passes Y1–M3 to Steam as back paddles. Remap them in Steam's controller settings.`}
            />
          </PanelSectionRow>
        </PanelSection>
        {wheel && <WheelClick row={wheel} busy={locked} />}
        {firmware &&
          (loaded ? (
            <Analog busy={locked} />
          ) : (
            <PanelSection title="Layout, triggers & sticks">
              <LoadButton locked={locked} busy={busy} what="button layout, triggers and sticks" />
              {note}
            </PanelSection>
          ))}
        {loaded && note && <PanelSection>{note}</PanelSection>}
        {autoLoadToggle}
      </>
    );
  }
  return (
    <>
      <PanelSection title="Back buttons">
        {mode && <ModeToggle row={mode} busy={locked} />}
        <Message id="controller_os" />
        {firmware &&
          loaded &&
          REAR.map((key) => (
            <BackButton
              key={key}
              name={key}
              record={records["Map " + key]}
              actions={firmware.actions || []}
              busy={locked}
              saving={busy === "Map " + key}
            />
          ))}
        {firmware && !loaded && (
          <LoadButton locked={locked} busy={busy} what="back buttons, button layout, triggers and sticks" />
        )}
        {note}
      </PanelSection>
      {loaded && <Analog busy={locked} />}
      {autoLoadToggle}
    </>
  );
}
