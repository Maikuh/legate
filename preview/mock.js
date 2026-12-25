// Simulated backend. Mirrors main.py return shapes, including the mode reset a USB rebind can cause.
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const scenario = new URLSearchParams(location.search);
const ACTIONS = "Disabled L3 LS↑ LS↓ LS← LS→ R3 RS↑ RS↓ RS← RS→ Up Down Left Right A B X Y LB LT RB RT View Menu".split(
  " ",
);
// Query parameters: mode=windows, noip (no InputPlumber), noacpi, acpiprofile, fail (reads), changefail, unavailable, nohardware,
// update (a newer version exists), updatefail.
let mode = scenario.get("mode") || "linux";
const prefs = {
  auto_load: false,
  fan_restore: false,
  ring_restore: true,
  ring_sync: false,
  light_controls: true,
  update_check: true,
};
const sys = {
  rumble_intensity: ["Rumble", "high", "off low medium high"],
  "touchpad/enabled": ["Touchpad", "true", "false true"],
  "touchpad/vibration_enabled": ["Touch feedback", "true", "false true"],
  "gamepad/poll_rate": ["Polling rate (Hz)", "500", "125 250 500 1000"],
  enabled: ["Rings", "true", "false true", true],
  effect: ["Effect", "monocolor", "monocolor breathe chroma rainbow", true],
  speed: ["Speed", "40", "0 20 40 60 80 100", true],
  brightness: ["Brightness", "70", "0 10 20 30 40 50 60 70 80 90 100", true],
  color: [
    "Color",
    "Ice",
    "Ice Blue Cyan Teal Mint Green Lime Yellow Amber Red Pink Magenta Violet Purple White Custom",
    true,
  ],
  color_rgb: ["Custom color", "0 180 255", "", true],
  "left_handle/imu_enabled": ["Left gyro", "true", "false true"],
  right_gyro: ["Right gyro", "true", "false true"],
  boost_slow: ["Slow boost (SPPT)", "0", "0 3 5 10"],
  boost_fast: ["Fast boost (FPPT)", "5", "0 3 5 10"],
  auto_sleep: ["Sleep after (minutes)", "10", "5 10 15 30 45 60 0"],
};
let wheelClick = "Off";
const WHEEL_ACTIONS = "Off A B X Y LB RB L3 R3 Up Down Left Right View Menu LT RT Escape Enter Space Tab"
  .split(" ")
  .concat(["Volume up", "Volume down", "Mute"]);
const rear = {
  "Map Y1": "Unassigned",
  "Map Y2": "Unassigned",
  "Map Y3": "Unassigned",
  "Map M2": "Unassigned",
  "Map M3": "Unassigned",
};
const analog = {
  "Left Trigger": [0, 100],
  "Right Trigger": [0, 100],
  "Left Dead zone": [1],
  "Right Dead zone": [1],
  "Button layout": ["Swapped"],
};
let charge = false,
  light = true;
let profile = "Balanced",
  fan = [5, 5, 5, 10, 30, 55, 70, 85, 100, 115],
  customFan = [],
  original = [5, 5, 5, 10, 30, 55, 70, 85, 100, 115],
  relay = "Stopped";
const rec = (name, values) => ({
  values,
  token: name + JSON.stringify(values),
  transport: "usb",
  rear: name in rear || undefined,
});
const panel = () => ({
  ...Object.fromEntries(Object.entries(rear).map(([k, v]) => [k, rec(k, [v])])),
  ...Object.fromEntries(Object.entries(analog).map(([k, v]) => [k, rec(k, v)])),
  "Left Curve": { values: [0, 0, 0, 0], token: "z", transport: "usb", readonly: true },
  "Right Curve": { values: [0, 0, 0, 0], token: "z", transport: "usb", readonly: true },
});
const api = {
  async settings() {
    await wait(150);
    const prefRows = Object.entries(prefs).map(([id, value]) => ({
      id: "pref/" + id,
      label: id,
      value: String(value),
      section: "Prefs",
      options: ["false", "true"],
    }));
    if (scenario.has("nohardware")) return prefRows;
    return [
      ...prefRows,
      ...Object.entries(sys).map(([id, [label, value, opts, isLight]]) => ({
        id,
        label,
        value,
        options: opts.split(" "),
        light: !!isLight,
        ...(id.startsWith("boost_") ? { section: "Boost" } : {}),
      })),
      {
        id: "versions",
        label: "Firmware",
        value: "MCU 260422a · Left 260310a · Right 260310a",
        section: "Info",
        options: [],
      },
      {
        id: "charge_limit",
        label: "Limit charging to 80%",
        value: String(charge),
        section: "Power",
        options: ["false", "true"],
        unavailable: scenario.has("unavailable"),
      },
      {
        id: "power_light",
        label: "Power button light",
        value: String(light),
        section: "Power",
        options: ["false", "true"],
      },
      { id: "sleep_light", label: "Light while asleep", value: "false", section: "Power", options: ["false", "true"] },
      {
        id: "controller_os",
        label: "Controller OS mode",
        value: mode,
        section: "Controller",
        options: ["linux", "windows"],
      },
      { id: "firmware", label: "Controller firmware", value: "", section: "Firmware", options: [], actions: ACTIONS },
      { id: "full_speed", label: "Full fan speed", value: "false", section: "Cooling", options: ["false", "true"] },
      {
        id: "fan",
        label: "Fan curve",
        value: scenario.has("noacpi") ? "Missing" : "Ready",
        section: "Cooling",
        options: ["Quiet", "Balanced", "Performance", "Custom"],
        platform: scenario.has("acpiprofile") ? null : "Custom",
      },
      ...(scenario.has("noip")
        ? []
        : [
            { id: "input_manager", label: "Input manager", value: "InputPlumber", section: "Info", options: [] },
            {
              id: "wheel_click",
              label: "Wheel click",
              value: wheelClick,
              section: "Controller",
              options: WHEEL_ACTIONS,
            },
          ]),
      { id: "relay", label: "Virtual gamepad", value: relay, section: "Input", options: ["Start", "Stop", "Reset"] },
      {
        id: "soft/Left dead zone",
        label: "Left dead zone",
        value: "0",
        section: "Analog",
        options: ["0", "2", "4", "6"],
      },
      { id: "soft/Map A", label: "Map A", value: "A", section: "Buttons", options: ["A", "B", "X", "Y", "Disabled"] },
    ];
  },
  async apply(id, value) {
    await wait(id === "controller_os" ? 1800 : 200);
    if (scenario.has("changefail")) throw new Error("Setting not confirmed by firmware");
    if (id.startsWith("pref/")) {
      prefs[id.slice(5)] = value === "true";
      return "";
    }
    if (id === "wheel_click") {
      wheelClick = value;
      return "";
    }
    if (id === "fan_original") {
      original = [];
      return "";
    }
    if (id === "controller_os") {
      mode = value;
      return "";
    }
    if (id === "charge_limit") {
      charge = value === "true";
      return "";
    }
    if (id === "power_light") {
      light = value === "true";
      return "";
    }
    if (id === "color") {
      sys.color[1] = value;
      return "";
    }
    if (id === "color_rgb") {
      sys.color_rgb[1] = value;
      sys.color[1] = "Custom";
      return "";
    }
    if (id === "relay") {
      relay = value === "Start" ? "Active" : "Stopped";
      return relay;
    }
    if (id.startsWith("soft/")) return relay === "Active" ? "" : "Saved. Applies when the virtual gamepad starts.";
    sys[id][1] = value;
    return "";
  },
  async change(id, value) {
    return { message: await api.apply(id, value), rows: null };
  },
  async firmware_panel() {
    await wait(2500);
    if (scenario.has("fail")) throw new Error("Traceback…\nOSError: Controller did not reattach. Press Refresh.");
    return panel();
  },
  async firmware(name, values, token) {
    await wait(2200);
    if (panel()[name].token !== token) throw new Error("Mapping changed. Refresh before editing.");
    if (name in rear) rear[name] = values[0] === "Clear" ? "Unassigned" : values[0];
    else analog[name] = values;
    return rec(name, name in rear ? [rear[name]] : values);
  },
  async analog(changes) {
    await wait(2200);
    if (changes.some(([name, , token]) => panel()[name].token !== token))
      throw new Error("Setting changed. Read again before applying.");
    for (const [name, values] of changes) analog[name] = values;
    return Object.fromEntries(changes.map(([name, values]) => [name, rec(name, values)]));
  },
  async battery() {
    return { capacity: 19, status: "Charging", power_w: 3.6, health: 88, full_wh: 43.2, design_wh: 49.2, cycles: 289 };
  },
  async telemetry() {
    await wait(80);
    const tdp = 15;
    const [slow, fast] = [sys.boost_slow, sys.boost_fast].map(([, offset]) => tdp + Number(offset));
    const boost =
      fast > tdp || slow > tdp ? { boost: `Now ${tdp} W TDP, ${slow} W SPPT, ${Math.max(slow, fast)} W FPPT.` } : {};
    return { ...boost, cpu: 55 + Math.round(Math.random() * 8), fan: 3000 + 100 * Math.round(Math.random() * 6) };
  },
  async toast_shown() {},
  async update_status(check) {
    await wait(check ? 800 : 50);
    return scenario.has("update") || scenario.has("updatefail") ? "9.0.0" : "";
  },
  async download_update() {
    await wait(800);
    if (scenario.has("updatefail")) throw new Error("Couldn't reach GitHub: timed out");
    return { artifact: "file:///tmp/legate-update/Legate.zip", version: "9.0.0", sha256: "0".repeat(64) };
  },
  async frontend_ready() {
    return [];
  },
  async thermal(target) {
    await wait(300);
    if (target) profile = target;
    return profile;
  },
  async cooling(points) {
    await wait(400);
    if (points) fan = points;
    const presets = {
      "Legion Space default": [44, 48, 55, 60, 71, 79, 87, 87, 100, 100],
      Quietest: [44, 44, 44, 55, 60, 71, 79, 79, 79, 79],
      Maximum: [55, 55, 55, 60, 71, 87, 100, 100, 100, 100],
    };
    if (points && points[0] !== 5 && !Object.values(presets).some((p) => p.join() === points.join()))
      customFan = points;
    return {
      points: fan,
      original,
      custom: customFan,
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
      presets,
    };
  },
};
window.DeckyBackend = { call: async (...args) => alert("Decky would now ask to install:\n" + args.join("\n")) };
window.__DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit = {
  connect: () => ({
    _version: 3,
    callable:
      (name) =>
      (...args) =>
        api[name](...args),
    addEventListener: (_, fn) => fn,
    removeEventListener: () => {},
    toaster: { toast: ({ title, body }) => console.info(title, body) },
  }),
};
