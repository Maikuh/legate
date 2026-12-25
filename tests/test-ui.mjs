// Drives the compiled panel against a simulated backend. No Steam, Decky or device required.
import assert from "node:assert/strict";
import fs from "node:fs";

const ACTIONS = "Disabled L3 LS↑ LS↓ LS← LS→ R3 RS↑ RS↓ RS← RS→ Up Down Left Right A B X Y LB LT RB RT View Menu".split(
  " ",
);
const REAR = ["Y1", "Y2", "Y3", "M2", "M3"];
let mode = "linux",
  fail = "",
  inputPlumber = false,
  autoLoad = false,
  wheelClick = "Off";
let fanRestore = false,
  effect = "monocolor",
  ringSync = false,
  lightControls;
let fanCustom = [],
  fanPoints = [5, 5, 5, 10, 30, 55, 70, 85, 100, 115],
  firmwareProfile = "Custom",
  kernelProfile = "Custom";
const rear = Object.fromEntries(REAR.map((k) => ["Map " + k, "Unassigned"]));
const analog = {
  "Left Trigger": [0, 100],
  "Right Trigger": [0, 100],
  "Left Dead zone": [1],
  "Right Dead zone": [1],
  "Button layout": ["Swapped"],
};
const token = (name, v) => name + ":" + JSON.stringify(v);
const record = (name) =>
  name in rear
    ? { values: [rear[name]], token: token(name, [rear[name]]), transport: "usb", rear: true }
    : { values: analog[name], token: token(name, analog[name]), transport: "usb" };
const calls = [];
let boostFast = "0",
  brightness = "50",
  speed = "40",
  color = "Ice",
  colorRgb = "0 180 255",
  changeError = "",
  fanOriginal = [5, 5, 5, 10, 30, 55, 70, 85, 100, 115],
  newVersion = "",
  updateError = "";
const api = {
  frontend_ready: () => ["Restored your saved fan curve."],
  toast_shown: () => null,
  update_status: () => newVersion,
  download_update: () => {
    if (updateError) {
      const err = new Error();
      err.pythonTraceback = "Traceback\nException: " + updateError + "\n";
      throw err;
    }
    return { artifact: "file:///tmp/legate-update-x/Legate.zip", version: newVersion, sha256: "ab12" };
  },
  settings: () => [
    { id: "rumble_intensity", label: "Rumble", value: "high", options: ["off", "low", "medium", "high"] },
    { id: "enabled", label: "Rings", value: "true", options: ["false", "true"], light: true },
    {
      id: "effect",
      label: "Effect",
      value: effect,
      options: ["monocolor", "breathe", "chroma", "rainbow"],
      light: true,
    },
    { id: "speed", label: "Speed", value: speed, options: ["0", "20", "40", "60", "80", "100"], light: true },
    {
      id: "brightness",
      label: "Brightness",
      value: brightness,
      options: ["0", "10", "20", "30", "40", "50"],
      light: true,
    },
    { id: "left_handle/imu_enabled", label: "Left gyro", value: "true", options: ["false", "true"] },
    { id: "right_gyro", label: "Right gyro", value: "true", options: ["false", "true"] },
    {
      id: "auto_sleep",
      label: "Sleep after (minutes)",
      value: "10",
      options: ["5", "10", "15", "30", "45", "60", "0"],
    },
    { id: "color", label: "Color", value: color, options: ["Ice", "Red", "Custom"], light: true },
    { id: "color_rgb", label: "Custom color", value: colorRgb, options: [], light: true },
    {
      id: "charge_limit",
      label: "Limit charging to 80%",
      value: "false",
      section: "Power",
      options: ["false", "true"],
    },
    { id: "sleep_light", label: "Light while asleep", value: "false", section: "Power", options: ["false", "true"] },
    { id: "versions", label: "Firmware", value: "MCU 260422a · Left 260310a", section: "Info", options: [] },
    {
      id: "controller_os",
      label: "Controller OS mode",
      value: mode,
      section: "Controller",
      options: ["linux", "windows"],
    },
    { id: "firmware", label: "Controller firmware", value: "", section: "Firmware", options: [], actions: ACTIONS },
    { id: "full_speed", label: "Full fan speed", value: "false", section: "Cooling", options: ["false", "true"] },
    { id: "boost_slow", label: "Slow boost (SPPT)", value: "0", section: "Boost", options: ["0", "3", "5", "10"] },
    {
      id: "boost_fast",
      label: "Fast boost (FPPT)",
      value: boostFast,
      section: "Boost",
      options: ["0", "3", "5", "10"],
    },
    {
      id: "fan",
      label: "Fan curve",
      value: "Ready",
      section: "Cooling",
      options: ["Quiet", "Balanced", "Performance", "Custom"],
      platform: "Custom",
    },
    { id: "pref/auto_load", label: "auto_load", value: String(autoLoad), section: "Prefs", options: ["false", "true"] },
    {
      id: "pref/fan_restore",
      label: "fan_restore",
      value: String(fanRestore),
      section: "Prefs",
      options: ["false", "true"],
    },
    { id: "pref/ring_restore", label: "ring_restore", value: "true", section: "Prefs", options: ["false", "true"] },
    { id: "pref/ring_sync", label: "ring_sync", value: String(ringSync), section: "Prefs", options: ["false", "true"] },
    { id: "pref/update_check", label: "update_check", value: "true", section: "Prefs", options: ["false", "true"] },
    ...(lightControls === undefined
      ? []
      : [
          {
            id: "pref/light_controls",
            label: "light_controls",
            value: String(lightControls),
            section: "Prefs",
            options: ["false", "true"],
          },
        ]),
    ...(inputPlumber
      ? [
          { id: "input_manager", label: "Input manager", value: "InputPlumber", section: "Info", options: [] },
          {
            id: "wheel_click",
            label: "Wheel click",
            value: wheelClick,
            section: "Controller",
            options: ["Off", "A", "Up", "Escape"],
          },
        ]
      : []),
  ],
  change: (id, value) => {
    if (changeError) {
      const err = new Error();
      err.pythonTraceback = "Traceback\nOSError: " + changeError + "\n";
      throw err;
    }
    if (id === "brightness") brightness = value;
    if (id === "speed") speed = value;
    if (id === "effect") effect = value;
    if (id === "boost_fast") boostFast = value;
    if (id === "controller_os") mode = value;
    if (id === "wheel_click") wheelClick = value;
    if (id === "pref/auto_load") autoLoad = value === "true";
    if (id === "pref/fan_restore") fanRestore = value === "true";
    if (id === "pref/ring_sync") ringSync = value === "true";
    if (id === "pref/light_controls") lightControls = value === "true";
    if (id === "fan_original") fanOriginal = [];
    const only = { brightness: ["brightness"], speed: ["speed"] }[id];
    return { message: "", rows: only ? api.settings().filter((r) => only.includes(r.id)) : null };
  },
  thermal: () => firmwareProfile,
  battery: () => ({
    capacity: 19,
    status: "Charging",
    power_w: 3.6,
    health: 88,
    full_wh: 43.2,
    design_wh: 49.2,
    cycles: 289,
  }),
  telemetry: () => ({
    cpu: 55,
    fan: 3300,
    profile: firmwareProfile,
    kernel: kernelProfile,
    ...(boostFast === "0" ? {} : { boost: "Now 15 W TDP, 15 W SPPT, 20 W FPPT." }),
    ...(fanRestore ? { restore: "Restored your saved fan curve." } : {}),
  }),
  cooling: (points) => (
    (fanPoints = points || fanPoints),
    points && points[0] === 44 && points[1] === 44 && (fanCustom = points),
    {
      points: fanPoints,
      original: fanOriginal,
      custom: fanCustom,
      rpm: 75,
      labels: [45, 50, 55, 63, 69, 72, 75, 80, 83],
      choices: [
        [44, 48, 55],
        [44, 48, 55],
        [44, 48, 55],
        [55, 60],
        [60, 71],
        [71, 79, 87],
        [79, 87, 100],
        [79, 87, 100],
        [79, 87, 100],
      ],
      presets: { "Legion Space default": [44, 48, 55, 60, 71, 79, 87, 87, 100, 100] },
    }
  ),
  firmware_panel: () => ({
    ...Object.fromEntries([...Object.keys(rear), ...Object.keys(analog)].map((n) => [n, record(n)])),
    "Left Curve": { values: [0, 0, 0, 0], token: "z", transport: "usb", readonly: true },
  }),
  analog: (changes, transport) => {
    assert.equal(transport, "usb");
    return Object.fromEntries(
      changes.map(([name, values, expected]) => {
        assert.equal(expected, record(name).token, "stale token sent for " + name);
        analog[name] = values;
        return [name, record(name)];
      }),
    );
  },
  firmware: (name, values, expected, transport) => {
    assert.equal(transport, "usb");
    assert.equal(expected, record(name).token, "stale token sent for " + name);
    if (fail) {
      // Decky Loader's PyError: empty message, text only in the traceback's last line.
      const err = new Error();
      err.name = "Python Exception";
      err.pythonTraceback = 'Traceback (most recent call last):\n  File "main.py"\nException: ' + fail + "\n";
      throw err;
    }
    if (name in rear) rear[name] = values[0] === "Clear" ? "Unassigned" : values[0];
    else analog[name] = values;
    return record(name);
  },
};
const listeners = {},
  toasts = [];
globalThis.window = {
  __DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit: {
    connect: () => ({
      _version: 3,
      callable:
        (name) =>
        async (...args) => {
          calls.push([name, ...args]);
          return api[name](...args);
        },
      addEventListener: (event, fn) => (listeners[event] = fn),
      removeEventListener: (event) => delete listeners[event],
      toaster: { toast: (data) => toasts.push(data) },
    }),
  },
};
const effects = [];
globalThis.SP_REACT = {
  useSyncExternalStore: (_, get) => get(),
  useEffect: (fn) => effects.push(fn),
  createContext: undefined,
  createElement: () => null,
};
globalThis.SP_JSX = {
  jsx: (type, props) => ({ type, props }),
  jsxs: (type, props) => ({ type, props }),
  Fragment: "fragment",
};
globalThis.DFL = Object.fromEntries(
  [
    "PanelSection",
    "PanelSectionRow",
    "ButtonItem",
    "DropdownItem",
    "ToggleField",
    "SliderField",
    "Field",
    "TextField",
  ].map((n) => [n, n]),
);

const { default: load } = await import(
  "data:text/javascript;base64," + Buffer.from(fs.readFileSync("dist/index.js")).toString("base64")
);
const plugin = load();
const settle = () => new Promise((r) => setTimeout(r, 0));
await settle();
assert.deepEqual(
  toasts.map((t) => [t.title, t.body]),
  [["Legate", "Restored your saved fan curve."]],
  "toast queued before load is shown",
);
listeners.toast(7, "Re-applied your saved curve after the firmware reset it.");
assert.equal(
  toasts.at(-1).body,
  "Re-applied your saved curve after the firmware reset it.",
  "emitted toast is shown while the panel is closed",
);
assert.deepEqual(calls.at(-1), ["toast_shown", 7], "a shown toast is confirmed to the backend");
plugin.onDismount();
assert.equal(listeners.toast, undefined, "listener removed on unload");

function render() {
  const out = [];
  (function walk(node) {
    if (node == null || typeof node !== "object") return;
    if (Array.isArray(node)) return node.forEach(walk);
    if (typeof node.type === "function") return walk(node.type(node.props));
    if (typeof node.type === "string" && node.type !== "fragment") out.push(node);
    walk(node.props?.children);
  })(plugin.content);
  return out;
}
const colorRow = () =>
  render().find((e) => e.type === "DropdownItem" && e.props.rgOptions.some((o) => o.data === "Ice"));
const getDraft = () =>
  render()
    .filter((e) => e.type === "SliderField" && / °C · /.test(e.props.label))
    .map((e) => Number(e.props.label.match(/ · (\d+)%/)[1]))
    .concat(
      Number(
        render()
          .find((e) => e.type === "Field" && (e.props.description || "").startsWith("Above"))
          .props.description.match(/: (\d+)%/)[1],
      ),
    );
const byLabel = (label) => render().find((e) => e.props.label === label);
const button = (text) => render().find((e) => e.type === "ButtonItem" && e.props.children === text);
const titles = () =>
  render()
    .filter((e) => e.type === "PanelSection" && e.props.title)
    .map((e) => e.props.title);
const flush = async () => {
  for (let i = 0; i < 5; i++) await settle();
};

render();
effects.splice(0).forEach((fn) => fn());
await flush();
assert.deepEqual(titles(), ["Back buttons", "Lighting", "Controller", "Power", "Battery", "Cooling"]);
assert.equal(byLabel("Charge").props.children, "19% · Charging · 3.6 W");
assert.equal(byLabel("Health").props.children, "88% · 43.2 of 49.2 Wh");
assert.equal(byLabel("Charge cycles").props.children, 289);
assert.ok(!byLabel("Custom color"), "raw RGB row is not a control");
assert.ok(!byLabel("Speed"), "speed hidden for a static colour");
byLabel("Effect").props.onChange({ data: "breathe" });
await flush();
assert.ok(byLabel("Speed"), "speed shown for an animated effect");
colorRow().props.onChange({ data: "Custom" });
byLabel("Pick by").props.onChange({ data: "hex" });
const hex = render().find((e) => e.type === "TextField");
assert.equal(hex.props.value, "#00B4FF", "hex shows the current colour");
hex.props.onChange({ target: { value: "#12" } });
assert.match(render().find((e) => e.type === "TextField").props.description, /six hex digits/);
render()
  .find((e) => e.type === "TextField")
  .props.onChange({ target: { value: "#FF8000" } });
await new Promise((r) => setTimeout(r, 650));
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "color_rgb", "255 128 0"]);
byLabel("Pick by").props.onChange({ data: "hsv" });
colorRow().props.onChange({ data: "Ice" });
await flush();
assert.ok(!byLabel("Hue"));
colorRow().props.onChange({ data: "Custom" });
assert.equal(colorRow().props.selectedOption, "Custom");
assert.equal(byLabel("Hue").props.value, 198, "hue derived from current colour");
const rgbWrites = calls.filter((c) => c[1] === "color_rgb").length;
byLabel("Hue").props.onChange(0);
byLabel("Saturation").props.onChange(100);
await new Promise((r) => setTimeout(r, 450));
await flush();
assert.deepEqual(
  calls.filter((c) => c[0] === "change").at(-1),
  ["change", "color_rgb", "255 0 0"],
  "one debounced write",
);
assert.equal(calls.filter((c) => c[1] === "color_rgb").length, rgbWrites + 1, "slider moves debounce to one write");
await byLabel("Limit charging to 80%").props.onChange(true);
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "charge_limit", "true"]);
await byLabel("Light while asleep").props.onChange(true);
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "sleep_light", "true"]);
assert.equal(byLabel("Windows mode").props.checked, false);
assert.equal(byLabel("Brightness").type, "SliderField");
assert.ok(!render().some((e) => e.props.label === "Connection"), "transport picker is gone");
assert.equal(byLabel("Left gyro").type, "ToggleField");
assert.equal(byLabel("Right gyro").type, "ToggleField");
assert.equal(byLabel("Sleep after (minutes)").type, "DropdownItem", "uneven minute steps use a dropdown");
assert.deepEqual(byLabel("Sleep after (minutes)").props.rgOptions.at(-1), { data: "0", label: "Never" });
assert.equal(byLabel("Firmware").props.description, "MCU 260422a · Left 260310a");
assert.ok(!titles().includes("Info"), "version row is not a settings section");
if (!byLabel("Show power and fan settings")) {
  render()
    .find((e) => e.props.children === "Show power and fan settings")
    .props.onClick();
}
await flush();
assert.equal(byLabel("Power profile").type, "Field", "kernel-managed profile is read only");
await byLabel("Full fan speed").props.onChange(true);
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "full_speed", "true"]);
assert.equal(byLabel("Restore my curve at startup").props.checked, false);
await byLabel("Restore my curve at startup").props.onChange(true);
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "pref/fan_restore", "true"]);
assert.equal(byLabel("Power profile").props.children, "Custom");
assert.deepEqual(
  byLabel("Slow boost (SPPT)").props.rgOptions.map((o) => o.label),
  ["Off", "TDP + 3 W", "TDP + 5 W", "TDP + 10 W"],
);
assert.equal(byLabel("Fast boost (FPPT)").props.selectedOption, "0", "boost is off by default");
byLabel("Fast boost (FPPT)").props.onChange({ data: "5" });
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "boost_fast", "5"]);
assert.equal(byLabel("Fast boost (FPPT)").props.selectedOption, "5");
assert.deepEqual(
  calls.filter((c) => c[0] === "thermal").at(-1),
  ["thermal", null, ""],
  "read-only firmware profile read",
);
assert.ok(render().some((e) => e.props.children === "Edit fan curve"));
await render()
  .find((e) => e.props.children === "Edit fan curve")
  .props.onClick();
await flush();
const curve = () => render().find((e) => e.type === "DropdownItem" && e.props.label === "Curve");
const points = () => render().filter((e) => e.type === "SliderField" && / °C · /.test(e.props.label));
const pick = (i, level) =>
  points()[i].props.onChange(points()[i].props.notchLabels.find((n) => n.label === `${level}%`).notchIndex);
assert.equal(curve().props.selectedOption, "Firmware default", "the firmware's own curve opens as-is");
assert.equal(points().length, 9);
assert.equal(points()[0].props.label, "45 °C · 5% · 375 rpm", "levels are shown as percent and rpm (x75)");
assert.equal(points()[0].props.value, 0, "an off-choice firmware level sits on the closest notch");
assert.deepEqual(
  points()[8].props.notchLabels.map((n) => n.label),
  ["79%", "87%", "100%"],
);
assert.equal(points()[3].props.notchCount, 2);
assert.ok(!curve().props.rgOptions.some((o) => o.data === "My curve"), "no My curve before an edit is saved");
pick(0, 44);
assert.deepEqual(
  getDraft(),
  [44, 44, 44, 55, 60, 71, 79, 87, 100, 100],
  "editing moves every point onto allowed, rising speeds",
);
pick(4, 71);
assert.deepEqual(getDraft(), [44, 44, 44, 55, 71, 71, 79, 87, 100, 100]);
pick(4, 60);
pick(8, 79);
assert.deepEqual(getDraft(), [44, 44, 44, 55, 60, 71, 79, 79, 79, 79], "lowering pulls earlier points down");
await button("Save fan curve").props.onClick();
await flush();
assert.equal(curve().props.selectedOption, "My curve", "a saved edit becomes My curve");
curve().props.onChange({ data: "Legion Space default" });
await button("Save fan curve").props.onClick();
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "cooling").at(-1)[1], [44, 48, 55, 60, 71, 79, 87, 87, 100, 100]);
curve().props.onChange({ data: "Firmware default" });
await button("Save fan curve").props.onClick();
await flush();
assert.deepEqual(
  calls.filter((c) => c[0] === "cooling").at(-1)[1],
  [5, 5, 5, 10, 30, 55, 70, 85, 100, 115],
  "restore sends the original table",
);
curve().props.onChange({ data: "My curve" });
assert.deepEqual(getDraft(), [44, 44, 44, 55, 60, 71, 79, 79, 79, 79], "My curve survives saving presets");
button("Discard").props.onClick();
button("Done").props.onClick();
// The firmware's live mode wins over the kernel's platform_profile, and leaving Custom closes the editor.
await render()
  .find((e) => e.props.children === "Edit fan curve")
  .props.onClick();
await flush();
firmwareProfile = "Quiet";
kernelProfile = "Quiet";
effects.length = 0;
render();
effects.splice(0).forEach((fn) => fn());
await new Promise((r) => setTimeout(r, 20));
await flush();
assert.equal(byLabel("Power profile").props.children, "Low power", "system vocabulary for Lenovo's Quiet");
assert.doesNotMatch(byLabel("Power profile").props.description, /kernel reports/, "no note when the live values agree");
assert.match(byLabel("Power profile").props.description, /only apply in Custom/);
assert.ok(!render().some((e) => e.props.children === "Edit fan curve"), "no editor outside Custom");
assert.ok(!byLabel("Curve"), "open editor closed when the firmware left Custom");
firmwareProfile = "Custom";
kernelProfile = "Balanced";
await new Promise((r) => setTimeout(r, 2100));
await flush();
assert.equal(byLabel("Power profile").props.children, "Custom");
assert.match(
  byLabel("Power profile").props.description,
  /kernel reports Balanced/,
  "a real, live disagreement is shown",
);
assert.doesNotMatch(byLabel("Power profile").props.description, /only apply in Custom/);
kernelProfile = "Custom";
await byLabel("Left gyro").props.onChange(false);
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "left_handle/imu_enabled", "false"]);
await byLabel("Right gyro").props.onChange(false);
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "right_gyro", "false"]);

// One read fills back buttons and analog settings.
// Reading on open is opt-in, then happens once per plugin session.
effects.length = 0;
render();
effects.splice(0).forEach((fn) => fn());
await flush();
assert.equal(calls.filter((c) => c[0] === "firmware_panel").length, 0, "no automatic read while the preference is off");
assert.equal(byLabel("Read when panel opens").props.checked, false);
await byLabel("Read when panel opens").props.onChange(true);
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "pref/auto_load", "true"]);
effects.length = 0;
render();
effects.splice(0).forEach((fn) => fn());
await flush();
assert.equal(calls.filter((c) => c[0] === "firmware_panel").length, 1);
render();
effects.splice(0).forEach((fn) => fn());
await flush();
assert.equal(calls.filter((c) => c[0] === "firmware_panel").length, 1, "auto-load happens only once");
assert.ok(button("Reload from controller"));
assert.deepEqual(
  calls.filter((c) => !["telemetry", "battery", "update_status"].includes(c[0])).at(-1),
  ["settings"],
  "settings re-read after a rebinding read",
);
for (const key of REAR) assert.equal(byLabel(key).props.selectedOption, "Unassigned");
assert.ok(titles().includes("Layout, triggers & sticks"));
assert.equal(byLabel("Left stick curve").props.children, "Stock");
assert.equal(byLabel("Switch button layout").props.checked, true, "swapped layout reads as on");
await byLabel("Switch button layout").props.onChange(false);
await flush();
assert.deepEqual(
  calls
    .filter((c) => c[0] === "firmware")
    .at(-1)
    .slice(1, 3),
  ["Button layout", ["Standard"]],
);
assert.equal(byLabel("Switch button layout").props.checked, false);
await byLabel("Switch button layout").props.onChange(true);
await flush();
assert.equal(byLabel("Switch button layout").props.checked, true);
calls.length = 0;

// The five concurrent pairs from the hardware run, then reverse clearing.
const plan = [
  ["Y1", "A"],
  ["Y2", "B"],
  ["Y3", "X"],
  ["M2", "Y"],
  ["M3", "LB"],
];
for (const [key, target] of plan) {
  const before = calls.length;
  byLabel(key).props.onChange({ data: target });
  await flush();
  const writes = calls.slice(before).filter((c) => c[0] === "firmware");
  assert.deepEqual(
    writes.map((c) => c.slice(1, 3)),
    [["Map " + key, [target]]],
  );
}
for (const [key, target] of plan) assert.equal(byLabel(key).props.selectedOption, target);
for (const [key] of plan.toReversed()) {
  byLabel(key).props.onChange({ data: "Unassigned" });
  await flush();
  assert.deepEqual(
    calls
      .filter((c) => c[0] === "firmware")
      .at(-1)
      .slice(1, 3),
    ["Map " + key, ["Clear"]],
  );
}
assert.equal(calls.filter((c) => c[0] === "firmware").length, 10);
byLabel("Y1").props.onChange({ data: "Unassigned" });
await flush();
assert.equal(calls.filter((c) => c[0] === "firmware").length, 10, "same value does not write");

// Analog edits are staged, clamped and saved together.
byLabel("Left trigger full at").props.onChange(30);
byLabel("Left trigger starts at").props.onChange(40);
assert.deepEqual(
  [byLabel("Left trigger starts at").props.value, byLabel("Left trigger full at").props.value],
  [40, 41],
);
byLabel("Right stick dead zone").props.onChange(5);
assert.equal(button("Save 2 changes").type, "ButtonItem");
await button("Save 2 changes").props.onClick();
await flush();
assert.equal(calls.filter((c) => c[0] === "analog").length, 1, "one call saves every change");
assert.deepEqual(analog["Left Trigger"], [40, 41]);
assert.deepEqual(analog["Right Dead zone"], [5]);
assert.ok(button("Restore first reading"));
button("Restore first reading").props.onClick();
assert.deepEqual(byLabel("Left trigger starts at").props.value, 0);

// Mode toggle.
await byLabel("Windows mode").props.onChange(true);
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "controller_os", "windows"]);
assert.equal(byLabel("Windows mode").props.checked, true);

// A failed write drops every cached reading and shows the reason.
fail = "Unexpected mapping readback. Refresh before retrying.";
byLabel("Y1").props.onChange({ data: "B" });
await flush();
assert.ok(button("Load controller settings"));
assert.ok(render().some((e) => e.type === "Field" && e.props.description === fail));
assert.ok(!byLabel("Y1"));
// InputPlumber hides the Xbox pad, so the firmware back-button editor and mode toggle go away.
assert.ok(!byLabel("Wheel click"), "wheel click needs InputPlumber");
inputPlumber = true;
fail = "";
await button("Refresh").props.onClick();
await flush();
assert.ok(!byLabel("Windows mode"), "mode toggle hidden");
assert.ok(render().some((e) => e.type === "Field" && /back paddles/.test(e.props.description || "")));
await button("Load controller settings").props.onClick();
await flush();
for (const key of REAR) assert.ok(!byLabel(key), key + " editor hidden");
assert.ok(byLabel("Left trigger starts at"), "analog settings remain");
// The wheel click is mapped through InputPlumber, off until an action is chosen.
assert.equal(byLabel("Wheel click").props.selectedOption, "Off");
assert.deepEqual(
  byLabel("Wheel click").props.rgOptions.map((o) => o.label),
  ["Middle click (off)", "A", "D-pad up", "Escape key"],
);
byLabel("Wheel click").props.onChange({ data: "A" });
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "wheel_click", "A"]);
assert.equal(byLabel("Wheel click").props.selectedOption, "A");
changeError = "InputPlumber did not answer";
byLabel("Wheel click").props.onChange({ data: "Off" });
await flush();
assert.ok(render().some((e) => e.type === "Field" && e.props.description === changeError));
assert.equal(byLabel("Wheel click").props.selectedOption, "A", "a failed change is not shown as applied");
changeError = "";
// Steam re-applies its own lighting, so Legate's lighting controls stay behind a toggle until asked for.
lightControls = false;
await button("Refresh").props.onClick();
await flush();
assert.ok(!byLabel("Brightness"), "lighting controls hidden");
assert.ok(byLabel("Restore brightness after sleep"), "restore stays available");
byLabel("Change lighting in Legate").props.onChange(true);
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "pref/light_controls", "true"]);
assert.ok(byLabel("Brightness"), "lighting controls shown");
// Matching the power profile takes over the colour, and nothing else.
const colorShown = () =>
  render().some((e) => e.type === "DropdownItem" && e.props.rgOptions.some((o) => o.data === "Ice"));
assert.ok(colorShown());
byLabel("Match power profile").props.onChange(true);
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "pref/ring_sync", "true"]);
assert.ok(!colorShown(), "colour picker hidden while matched");
assert.ok(byLabel("Brightness") && byLabel("Effect"), "brightness and effect stay");
byLabel("Match power profile").props.onChange(false);
await flush();
assert.ok(colorShown(), "colour picker back");
// Two sliders moved within one debounce window both reach the backend, each once.
effect = "breathe";
await button("Refresh").props.onClick();
await flush();
calls.length = 0;
byLabel("Brightness").props.onChange(20);
byLabel("Brightness").props.onChange(10);
byLabel("Speed").props.onChange(80);
await button("Refresh").props.onClick();
assert.equal(byLabel("Brightness").props.value, 10, "a refresh does not undo a slider being moved");
await new Promise((r) => setTimeout(r, 450));
await flush();
assert.deepEqual(
  calls.filter((c) => c[0] === "change"),
  [
    ["change", "brightness", "10"],
    ["change", "speed", "80"],
  ],
);
assert.equal(calls.filter((c) => c[0] === "settings").length, 1, "a change that returns its rows needs no full read");
assert.deepEqual([byLabel("Brightness").props.value, byLabel("Speed").props.value], [10, 80]);

// The picker's draft gives way when another program changes the colour.
color = "Custom";
colorRgb = "10 20 30";
await button("Refresh").props.onClick();
await flush();
byLabel("Hue").props.onChange(300);
await new Promise((r) => setTimeout(r, 450));
await flush();
assert.equal(byLabel("Hue").props.value, 300, "kept after its own write");
color = "Red";
colorRgb = "255 0 0";
await button("Refresh").props.onClick();
await flush();
assert.equal(colorRow().props.selectedOption, "Red");
assert.ok(!byLabel("Hue"));

// A failure is shown right under its setting and goes away on Refresh.
changeError = "Full fan speed not confirmed by firmware";
await byLabel("Full fan speed").props.onChange(true);
await flush();
const shown = render().filter((e) => e.type === "ToggleField" || e.props.description === changeError);
assert.equal(shown[shown.findIndex((e) => e.props.label === "Full fan speed") + 1].props.description, changeError);
changeError = "";
await button("Refresh").props.onClick();
await flush();
assert.ok(!render().some((e) => /not confirmed/.test(e.props.description || "")));

// Without a known firmware table there is no empty curve to pick.
await button("Edit fan curve").props.onClick();
await flush();
await button("Forget firmware default").props.onClick();
await flush();
assert.deepEqual(calls.filter((c) => c[0] === "change").at(-1), ["change", "fan_original", "forget"]);
await button("Edit fan curve").props.onClick();
await flush();
assert.ok(!curve().props.rgOptions.some((o) => o.data === "Firmware default"));
assert.ok(!button("Forget firmware default"));

// Updates: Legate downloads and verifies, then Decky's own dialog installs.
const installs = [];
globalThis.window.DeckyBackend = { call: async (...args) => installs.push(args) };
const updateButton = () => button("Update to v9.0.0");
const describes = (text) => render().some((e) => e.type === "Field" && e.props.description === text);
assert.ok(!updateButton(), "no update offered without a newer version");
await button("Check now").props.onClick();
assert.deepEqual(calls.at(-1), ["update_status", true], "asking contacts GitHub");
assert.ok(describes("You have the latest version."));
newVersion = "9.0.0";
render();
effects.splice(0).forEach((fn) => fn());
await flush();
assert.ok(
  calls.some((c) => c[0] === "update_status" && c[1] === false),
  "opening the panel only reads the last check",
);
assert.ok(updateButton());
assert.ok(!button("Check now"), "the update takes the place of the check");
updateError = "The download does not match the release's checksum. Nothing was installed.";
await updateButton().props.onClick();
assert.ok(describes(updateError));
assert.deepEqual(installs, [], "a failed download never reaches Decky");
updateError = "";
await updateButton().props.onClick();
assert.deepEqual(installs, [
  ["utilities/install_plugin", "file:///tmp/legate-update-x/Legate.zip", "Legate", "9.0.0", "ab12", 2],
]);
delete globalThis.window.DeckyBackend;
const downloads = calls.filter((c) => c[0] === "download_update").length;
await updateButton().props.onClick();
assert.ok(render().some((e) => /Install the ZIP from GitHub/.test(e.props.description || "")));
assert.equal(calls.filter((c) => c[0] === "download_update").length, downloads);
await button("Refresh").props.onClick();
await flush();

// After an update Decky still shows the old version's panel, until either version opens the new one.
function decky(activePlugin) {
  const state = { activePlugin, plugins: [activePlugin] };
  const eventBus = new EventTarget();
  const notify = () => eventBus.dispatchEvent(new Event("update"));
  const setActivePlugin = (name) => {
    state.activePlugin = state.plugins.find((p) => p.name === name);
    notify();
  };
  globalThis.window.DeckyPluginLoader = { deckyState: { eventBus, publicState: () => state, setActivePlugin } };
  return { state, notify };
}
const [oldPanel, newPanel, other] = [{ name: "Legate" }, { name: "Legate" }, { name: "Other" }];
let { state: shell, notify } = decky(oldPanel);
load();
notify();
assert.equal(shell.activePlugin, oldPanel, "waits while Decky only lists the old version");
shell.plugins = [newPanel];
notify();
assert.equal(shell.activePlugin, newPanel, "the open panel becomes the new version");
({ state: shell, notify } = decky(oldPanel));
load();
shell.activePlugin = null;
notify();
shell.plugins = [newPanel];
notify();
assert.equal(shell.activePlugin, null, "a panel the user closed stays closed");
({ state: shell, notify } = decky(other));
load();
shell.plugins = [other, newPanel];
notify();
assert.equal(shell.activePlugin, other, "another plugin's panel is left alone");
// 0.5.0 and older do not replace the panel when they load, so the version going away has to.
globalThis.window.DeckyPluginLoader = undefined;
const outgoing = load();
({ state: shell, notify } = decky(oldPanel));
outgoing.onDismount();
shell.plugins = [];
notify();
assert.equal(shell.activePlugin, oldPanel);
shell.plugins = [newPanel];
notify();
assert.equal(shell.activePlugin, newPanel, "the outgoing version opens the new one");
globalThis.window.DeckyPluginLoader = {};
load();

// Failed firmware reads are visible, Cooling can be closed again, and missing hardware is explained.
const everything = api.settings;
api.settings = () =>
  everything().map((r) => (["charge_limit", "full_speed"].includes(r.id) ? { ...r, unavailable: true } : r));
await button("Refresh").props.onClick();
await flush();
for (const label of ["Limit charging to 80%", "Full fan speed"])
  assert.equal(byLabel(label).props.children, "Unavailable");
button("Hide power and fan settings").props.onClick();
assert.ok(button("Show power and fan settings"));
api.settings = () => everything().filter((r) => r.section === "Prefs" || r.section === "Power");
await button("Refresh").props.onClick();
await flush();
assert.match(render().find((e) => e.type === "Field").props.description, /No Legion controller found/);
console.log(
  "UI flow passed: auto-load once, colour/hex, five pairs, clears, analog save, mode toggle, failure reset, InputPlumber hides back buttons, wheel click, lighting toggle, separate sliders, inline errors, updates, empty states",
);
process.exit(0); // the Cooling readout and Battery section keep polling while open
