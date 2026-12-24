import {
  ButtonItem,
  DropdownItem,
  Field,
  PanelSection,
  PanelSectionRow,
  SliderField,
  TextField,
  ToggleField,
} from "@decky/ui";
import { Fragment } from "react";
import { Message, Unavailable } from "./Message";
import { Setting, changeSetting, pretty, slideSetting, update, useStore } from "./store";

const isToggle = (r: Setting) => r.options.length === 2 && r.options.includes("true") && r.options.includes("false");
const evenSteps = (r: Setting) => {
  const n = r.options.map(Number);
  return n.length > 3 && n.every((v, i) => Number.isInteger(v) && (i < 2 || v - n[i - 1] === n[1] - n[0]));
};

export function hsvToRgb(h: number, s: number) {
  const f = (n: number) => {
    const k = (n + h / 60) % 6;
    return Math.round(255 * (1 - (s / 100) * Math.max(0, Math.min(k, 4 - k, 1))));
  };
  return [f(5), f(3), f(1)];
}

export function rgbToHueSat(rgb: number[]): [number, number] {
  const [r, g, b] = rgb.map((v) => v / 255);
  const max = Math.max(r, g, b),
    d = max - Math.min(r, g, b);
  if (!max || !d) return [0, 0];
  const h = max === r ? ((g - b) / d + 6) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [Math.round(h * 60) % 360, Math.round((d / max) * 100)];
}

// Brightness has its own control, so custom colours are picked at full value.
let colorTimer: ReturnType<typeof setTimeout> | undefined;
function pickColor(hue: number, sat: number) {
  update({ hueSat: [hue, sat] });
  clearTimeout(colorTimer);
  colorTimer = setTimeout(() => void changeSetting("color_rgb", hsvToRgb(hue, sat).join(" ")), 400);
}

const toHex = (rgb: number[]) =>
  "#" +
  rgb
    .map((v) => v.toString(16).padStart(2, "0"))
    .join("")
    .toUpperCase();
const fromHex = (text: string) =>
  /^#?[0-9a-f]{6}$/i.test(text.trim())
    ? (text.trim().replace("#", "").match(/../g) as string[]).map((h) => parseInt(h, 16))
    : undefined;
const css = (rgb: number[]) => `rgb(${rgb.join(",")})`;

let hexTimer: ReturnType<typeof setTimeout> | undefined;
function typeHex(text: string) {
  update({ hexDraft: text, hueSat: undefined });
  clearTimeout(hexTimer);
  const rgb = fromHex(text);
  if (rgb) hexTimer = setTimeout(() => void changeSetting("color_rgb", rgb.join(" ")), 600);
}

/** Decky's slider track cannot be restyled safely, so the hue range is drawn as a strip below it. */
function HueStrip({ hue, sat }: { hue: number; sat: number }) {
  const stops = [0, 60, 120, 180, 240, 300, 360].map((h) => css(hsvToRgb(h % 360, sat))).join(",");
  return (
    <PanelSectionRow>
      <div
        style={{
          position: "relative",
          height: 10,
          borderRadius: 5,
          margin: "0 2px 6px",
          background: `linear-gradient(to right,${stops})`,
        }}
      >
        <div
          style={{
            position: "absolute",
            top: -3,
            left: `calc(${(hue / 359) * 100}% - 8px)`,
            width: 12,
            height: 12,
            borderRadius: "50%",
            border: "2px solid white",
            background: css(hsvToRgb(hue, sat)),
            boxShadow: "0 0 3px #000a",
          }}
        />
      </div>
    </PanelSectionRow>
  );
}

function Swatch({ rgb }: { rgb: number[] }) {
  return (
    <span
      style={{
        display: "inline-block",
        width: 14,
        height: 14,
        borderRadius: 3,
        marginLeft: 8,
        verticalAlign: "middle",
        background: css(rgb),
        border: "1px solid #fff6",
      }}
    />
  );
}

function Color({ row, rgb, busy }: { row: Setting; rgb?: Setting; busy: boolean }) {
  const customColor = useStore((s) => s.customColor);
  const hueSat = useStore((s) => s.hueSat);
  const colorInput = useStore((s) => s.colorInput);
  const hexDraft = useStore((s) => s.hexDraft);
  const custom = customColor || row.value === "Custom";
  const current = (rgb?.value || "0 0 0").split(" ").map(Number);
  const [hue, sat] = hueSat || rgbToHueSat(current);
  const shown = hueSat ? hsvToRgb(hue, sat) : current;
  return (
    <>
      <PanelSectionRow>
        <DropdownItem
          label={
            <>
              {row.label}
              <Swatch rgb={shown} />
            </>
          }
          disabled={busy}
          selectedOption={custom ? "Custom" : row.value}
          rgOptions={row.options.map((data) => ({ data, label: data }))}
          onChange={({ data }) => {
            update({ customColor: data === "Custom", hueSat: undefined, hexDraft: undefined });
            if (data !== "Custom" && data !== row.value) void changeSetting(row.id, data);
          }}
        />
      </PanelSectionRow>
      {custom && rgb && (
        <>
          <PanelSectionRow>
            <DropdownItem
              label="Pick by"
              disabled={busy}
              selectedOption={colorInput}
              rgOptions={[
                { data: "hsv", label: "Hue & saturation" },
                { data: "hex", label: "Hex code" },
              ]}
              onChange={({ data }) => update({ colorInput: data, hexDraft: undefined, hueSat: undefined })}
            />
          </PanelSectionRow>
          {colorInput === "hsv" ? (
            <>
              <PanelSectionRow>
                <SliderField
                  label="Hue"
                  value={hue}
                  min={0}
                  max={359}
                  step={1}
                  showValue
                  disabled={busy}
                  onChange={(h) => pickColor(h, sat)}
                />
              </PanelSectionRow>
              <HueStrip hue={hue} sat={sat} />
              <PanelSectionRow>
                <SliderField
                  label="Saturation"
                  value={sat}
                  min={0}
                  max={100}
                  step={1}
                  showValue
                  valueSuffix="%"
                  disabled={busy}
                  onChange={(v) => pickColor(hue, v)}
                />
              </PanelSectionRow>
            </>
          ) : (
            <PanelSectionRow>
              <TextField
                label="Hex code"
                disabled={busy}
                value={hexDraft ?? toHex(current)}
                description={
                  hexDraft !== undefined && !fromHex(hexDraft) ? "Use six hex digits, like #00B4FF." : undefined
                }
                onChange={(e) => typeHex(e.target.value)}
              />
            </PanelSectionRow>
          )}
        </>
      )}
      <Message id="color" />
      <Message id="color_rgb" />
    </>
  );
}

const optionLabel = (row: Setting, value: string) =>
  row.id === "auto_sleep" && value === "0" ? "Never" : pretty(value);

function Control({ row, busy }: { row: Setting; busy: boolean }) {
  if (isToggle(row)) {
    return (
      <PanelSectionRow>
        <ToggleField
          label={row.label}
          checked={row.value === "true"}
          disabled={busy}
          onChange={(on) => changeSetting(row.id, String(on))}
        />
      </PanelSectionRow>
    );
  }
  if (evenSteps(row)) {
    const n = row.options.map(Number);
    return (
      <PanelSectionRow>
        <SliderField
          label={row.label}
          value={Number(row.value)}
          min={n[0]}
          max={n[n.length - 1]}
          step={n[1] - n[0]}
          showValue
          disabled={busy}
          onChange={(v) => slideSetting(row.id, String(v))}
        />
      </PanelSectionRow>
    );
  }
  return (
    <PanelSectionRow>
      <DropdownItem
        label={row.label}
        disabled={busy}
        selectedOption={row.value}
        strDefaultLabel={optionLabel(row, row.value)}
        rgOptions={row.options.map((data) => ({ data, label: optionLabel(row, data) }))}
        onChange={({ data }) => {
          if (data !== row.value) void changeSetting(row.id, data);
        }}
      />
    </PanelSectionRow>
  );
}

/** Legacy 6182 writes cannot be read back, so each one needs a second press. */
function SendOnly({ row, busy }: { row: Setting; busy: boolean }) {
  const pending = useStore((s) => s.pending);
  const staged = pending?.id === row.id ? pending.value : "";
  return (
    <>
      <PanelSectionRow>
        <DropdownItem
          label={row.label}
          disabled={busy}
          selectedOption={staged || null}
          strDefaultLabel="Choose"
          rgOptions={row.options.map((data) => ({ data, label: data }))}
          onChange={({ data }) => update({ pending: { id: row.id, value: data } })}
        />
      </PanelSectionRow>
      {staged && (
        <>
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={busy}
              onClick={() => {
                update({ pending: undefined });
                void changeSetting(row.id, staged);
              }}
            >
              {row.id === "preset" && staged !== "Off" ? `Overwrite profile 3 with ${staged}` : `Send ${staged}`}
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={() => update({ pending: undefined })}>
              Cancel
            </ButtonItem>
          </PanelSectionRow>
        </>
      )}
    </>
  );
}

export function Device({ rows }: { rows: Setting[] }) {
  const busy = useStore((s) => s.busy);
  // Firmware and mode calls can rebind the HID driver, so its sysfs controls vanish meanwhile.
  const locked = !!busy;
  const driver = rows.filter((r) => !r.section && r.id !== "preset" && r.id !== "layout");
  const effect = rows.find((r) => r.id === "effect")?.value;
  const synced = rows.find((r) => r.id === "pref/ring_sync")?.value === "true";
  const lighting = driver.filter(
    (r) =>
      r.light && r.id !== "color_rgb" && !(r.id === "speed" && effect === "monocolor") && !(r.id === "color" && synced),
  );
  const rgb = rows.find((r) => r.id === "color_rgb");
  const ringPref = (id: string) =>
    lighting.some((r) => r.id === "brightness") ? rows.find((r) => r.id === id) : undefined;
  const ringSync = ringPref("pref/ring_sync");
  const ringRestore = ringPref("pref/ring_restore");
  const lightControls = rows.find((r) => r.id === "pref/light_controls");
  const showLighting = !lightControls || lightControls.value === "true";
  const controller = driver.filter((r) => !r.light);
  const power = rows.filter((r) => r.section === "Power");
  const legacy = rows.filter((r) => r.section === "Hardware" || r.id === "preset" || r.id === "layout");
  return (
    <>
      {lighting.length > 0 && (
        <PanelSection title="Lighting">
          {lightControls && (
            <PanelSectionRow>
              <ToggleField
                label="Change lighting in Legate"
                checked={showLighting}
                disabled={locked}
                description="Steam applies its own ring colour and brightness each time it starts, so set your everyday lighting in Steam. Changes here last until Steam restarts."
                onChange={(on) => changeSetting(lightControls.id, String(on))}
              />
            </PanelSectionRow>
          )}
          <Message id="pref/light_controls" />
          {showLighting &&
            lighting.map((r) =>
              r.id === "color" ? (
                <Color key={r.id} row={r} rgb={rgb} busy={locked} />
              ) : (
                <Fragment key={r.id}>
                  <Control row={r} busy={locked} />
                  <Message id={r.id} />
                </Fragment>
              ),
            )}
          {ringSync && (
            <PanelSectionRow>
              <ToggleField
                label="Match power profile"
                checked={synced}
                disabled={locked}
                description="Rings take the power button light's colour: blue for Quiet, white for Balanced, red for Performance, purple for Custom. Replaces the colour set in Steam."
                onChange={(on) => changeSetting(ringSync.id, String(on))}
              />
            </PanelSectionRow>
          )}
          <Message id="pref/ring_sync" />
          {ringRestore && (
            <PanelSectionRow>
              <ToggleField
                label="Restore brightness after sleep"
                checked={ringRestore.value === "true"}
                disabled={locked}
                description="Steam dims the rings for sleep and can miss turning them back up while the controller reconnects."
                onChange={(on) => changeSetting(ringRestore.id, String(on))}
              />
            </PanelSectionRow>
          )}
          <Message id="pref/ring_restore" />
        </PanelSection>
      )}
      {controller.length > 0 && (
        <PanelSection title="Controller">
          {controller.map((r) => (
            <Fragment key={r.id}>
              <Control row={r} busy={locked} />
              <Message id={r.id} />
            </Fragment>
          ))}
        </PanelSection>
      )}
      {power.length > 0 && (
        <PanelSection title="Power">
          {power.map((r) =>
            r.unavailable ? (
              <Unavailable key={r.id} label={r.label} />
            ) : (
              <Fragment key={r.id}>
                <PanelSectionRow>
                  <ToggleField
                    label={r.label}
                    checked={r.value === "true"}
                    disabled={locked}
                    description={
                      r.id === "charge_limit"
                        ? "Lenovo battery care mode. Helps battery life when often plugged in."
                        : undefined
                    }
                    onChange={(on) => changeSetting(r.id, String(on))}
                  />
                </PanelSectionRow>
                <Message id={r.id} />
              </Fragment>
            ),
          )}
        </PanelSection>
      )}
      {legacy.length > 0 && (
        <PanelSection title="Controller hardware">
          <PanelSectionRow>
            <Field description="This controller cannot report its settings. Note yours before sending changes." />
          </PanelSectionRow>
          {legacy.map((r) => (
            <Fragment key={r.id}>
              <SendOnly row={r} busy={locked} />
              <Message id={r.id} />
            </Fragment>
          ))}
        </PanelSection>
      )}
    </>
  );
}
