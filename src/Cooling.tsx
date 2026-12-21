import { ButtonItem, DropdownItem, Field, PanelSection, PanelSectionRow, SliderField, ToggleField } from "@decky/ui";
import { Fragment, useEffect } from "react";
import { Message, Unavailable } from "./Message";
import { Setting, changeSetting, errorText, getState, rpc, run, update, useStore } from "./store";

async function readProfile() {
  await run("cooling", async () => {
    try {
      update({ profile: await rpc.thermal(null, ""), coolingNote: "" });
    } catch (e) {
      update({ profile: "", coolingNote: errorText(e) });
    }
  });
}

async function switchProfile(target: string) {
  await run("cooling", async () => {
    const previous = getState().profile;
    update({ fan: undefined });
    try {
      update({ profile: await rpc.thermal(target, previous), coolingNote: `Switched from ${previous}.` });
    } catch (e) {
      update({ profile: "", coolingNote: errorText(e) });
    }
  });
}

async function fanTable(points: number[] | null) {
  await run("fan", async () => {
    try {
      const fan = await rpc.cooling(points, getState().fan?.points || []);
      update({ fan, fanDraft: fan.points, coolingNote: points ? "Fan curve saved and verified." : "" });
    } catch (e) {
      update({ fan: undefined, fanDraft: [], coolingNote: errorText(e) });
    }
  });
}

const same = (a: number[], b: number[]) => a.length === b.length && a.every((v, i) => v === b[i]);

/** Nearest allowed speed to `value`, staying at or above `floor` (or at or below `ceiling`). */
const nearest = (options: number[], value: number, floor = -Infinity, ceiling = Infinity) => {
  const allowed = options.filter((o) => o >= floor && o <= ceiling);
  const pool = allowed.length ? allowed : options;
  return pool.reduce((best, o) => (Math.abs(o - value) < Math.abs(best - value) ? o : best), pool[0]);
};

// Firmware default levels fall outside Legion Space's choices; its slider sits on the closest one.
export const nearestIndex = (options: number[], value: number) => options.indexOf(nearest(options, value));

/** Sets one of the nine points and moves the others onto their choices so the curve keeps rising. */
export function setPoint(draft: number[], choices: number[][], index: number, value: number) {
  const next = draft.slice(0, 9);
  next[index] = value;
  for (let i = index + 1; i < 9; i++) next[i] = nearest(choices[i], next[i], next[i - 1]);
  for (let i = index - 1; i >= 0; i--) next[i] = nearest(choices[i], next[i], -Infinity, next[i + 1]);
  return [...next, next[8]];
}

const forgetDefault = () =>
  run("fan", async () => {
    await changeSetting("fan_original", "forget");
    if (!getState().messages.fan_original) update({ fan: undefined });
  });

function FanCurve({ busy }: { busy: boolean }) {
  const fan = useStore((s) => s.fan);
  const fanDraft = useStore((s) => s.fanDraft);
  if (!fan) return null;
  // Firmware levels read as percent: 100 is Legion Space's top speed, the firmware's own table reaches 115.
  const speed = (level: number) => `${level}% · ${level * fan.rpm} rpm`;
  const presets: Record<string, number[]> = {
    ...fan.presets,
    ...(fan.custom.length ? { "My curve": fan.custom } : {}),
    ...(fan.original.length ? { "Firmware default": fan.original } : {}),
  };
  const preset = Object.keys(presets).find((k) => same(presets[k], fanDraft));
  const dirty = !same(fanDraft, fan.points);
  return (
    <>
      <PanelSectionRow>
        <DropdownItem
          label="Curve"
          disabled={busy}
          selectedOption={preset ?? null}
          strDefaultLabel="Custom"
          rgOptions={Object.keys(presets).map((data) => ({ data, label: data }))}
          onChange={({ data }) => update({ fanDraft: [...presets[data]] })}
        />
      </PanelSectionRow>
      {fan.labels.map((temp, i) => (
        <PanelSectionRow key={i}>
          <SliderField
            label={`${temp} °C · ${speed(fanDraft[i])}`}
            disabled={busy}
            value={nearestIndex(fan.choices[i], fanDraft[i])}
            min={0}
            max={fan.choices[i].length - 1}
            step={1}
            validValues="steps"
            notchCount={fan.choices[i].length}
            notchLabels={fan.choices[i].map((level, notchIndex) => ({
              notchIndex,
              label: `${level}%`,
              value: notchIndex,
            }))}
            notchTicksVisible
            onChange={(index) => {
              const level = fan.choices[i][index];
              if (level !== fanDraft[i]) update({ fanDraft: setPoint(fanDraft, fan.choices, i, level) });
            }}
          />
        </PanelSectionRow>
      ))}
      <PanelSectionRow>
        <Field
          description={`Above ${fan.labels[8]} °C: ${speed(fanDraft[9])}. Speeds and temperatures follow Legion Space, where 100% is its top speed. My curve is your last saved edit. ${
            fan.original.length
              ? "Firmware default is the first curve Legate read that was not one of Legion Space's."
              : "Legate has not seen the firmware's own curve yet: turn off Restore my curve at startup, reboot and open this editor again."
          }`}
        />
      </PanelSectionRow>
      {dirty ? (
        <>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={() => fanTable(fanDraft)}>
              Save fan curve
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={() => update({ fanDraft: fan.points })}>
              Discard
            </ButtonItem>
          </PanelSectionRow>
        </>
      ) : (
        <>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={() => update({ fan: undefined })}>
              Done
            </ButtonItem>
          </PanelSectionRow>
          {fan.original.length > 0 && (
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={busy}
                description="Only if another fan tool had set that curve. Legate records it again the next time you open the editor, so reboot first."
                onClick={forgetDefault}
              >
                Forget firmware default
              </ButtonItem>
            </PanelSectionRow>
          )}
        </>
      )}
      <Message id="fan_original" />
    </>
  );
}

// Polls only while the section is open; skips ticks while another call holds the backend.
function useTelemetry(active: boolean) {
  useEffect(() => {
    if (!active) return;
    let stopped = false;
    const tick = async () => {
      if (!getState().busy) {
        try {
          const telemetry = await rpc.telemetry();
          // Leaving Custom (Steam, a hardware shortcut) invalidates an open fan editor.
          const left = telemetry.profile && telemetry.profile !== "Custom" && getState().fan;
          update({
            telemetry,
            ...(telemetry.profile ? { profile: telemetry.profile } : {}),
            ...(left ? { fan: undefined } : {}),
          });
        } catch {
          update({ telemetry: {} });
        }
      }
      if (!stopped) timer = setTimeout(tick, 2000);
    };
    let timer = setTimeout(tick, 0);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [active]);
}

function Readout() {
  const telemetry = useStore((s) => s.telemetry);
  const parts = [
    telemetry.cpu !== undefined && `CPU ${telemetry.cpu} °C`,
    telemetry.fan !== undefined && `Fan ${telemetry.fan} rpm`,
  ].filter(Boolean);
  return parts.length ? (
    <PanelSectionRow>
      <Field label="Now">{parts.join(" · ")}</Field>
    </PanelSectionRow>
  ) : null;
}

function FullSpeed({ row, busy }: { row?: Setting; busy: boolean }) {
  if (!row) return null;
  if (row.unavailable) return <Unavailable label={row.label} />;
  return (
    <>
      <PanelSectionRow>
        <ToggleField
          label="Full fan speed"
          checked={row.value === "true"}
          disabled={busy}
          description={
            row.value === "true"
              ? "The fan runs at maximum. Turn off to return to the profile and curve."
              : "Runs the fan at maximum, like Legion Space's Full speed mode."
          }
          onChange={(on) => changeSetting(row.id, String(on))}
        />
      </PanelSectionRow>
      <Message id={row.id} />
    </>
  );
}

function Restore({ row, busy }: { row?: Setting; busy: boolean }) {
  const note = useStore((s) => s.telemetry.restore);
  if (!row) return null;
  const on = row.value === "true";
  return (
    <>
      <PanelSectionRow>
        <ToggleField
          label="Restore my curve at startup"
          checked={on}
          disabled={busy}
          description={
            on
              ? "After a reboot, re-applies the curve you last saved once Custom is active."
              : "The firmware returns to its default curve after every reboot."
          }
          onChange={(value) => changeSetting(row.id, String(value))}
        />
      </PanelSectionRow>
      {on && note && (
        <PanelSectionRow>
          <Field description={note} />
        </PanelSectionRow>
      )}
      <Message id={row.id} />
    </>
  );
}

const BOOST_HELP: Record<string, string> = {
  boost_slow: "Works like a higher TDP: power can stay above Steam's limit for minutes. More heat and battery use.",
  boost_fast: "Lets short bursts go above Steam's TDP. Never lower than slow boost.",
};

function Boost({ slow, fast, busy }: { slow?: Setting; fast?: Setting; busy: boolean }) {
  const note = useStore((s) => s.telemetry.boost);
  const rows = [slow, fast].filter((r): r is Setting => !!r);
  if (!rows.length) return null;
  return (
    <>
      {rows.map((row) => (
        <Fragment key={row.id}>
          <PanelSectionRow>
            <DropdownItem
              label={row.label}
              disabled={busy}
              description={BOOST_HELP[row.id]}
              selectedOption={row.value}
              rgOptions={row.options.map((data) => ({ data, label: data === "0" ? "Off" : `TDP + ${data} W` }))}
              onChange={({ data }) => {
                if (data !== row.value) void changeSetting(row.id, data);
              }}
            />
          </PanelSectionRow>
          <Message id={row.id} />
        </Fragment>
      ))}
      {note && (
        <PanelSectionRow>
          <Field description={note} />
        </PanelSectionRow>
      )}
    </>
  );
}

// The system names Lenovo's Quiet mode low-power.
const named = (p: string) => (p === "Quiet" ? "Low power" : p);

export function Cooling({
  row,
  full,
  restore,
  slowBoost,
  fastBoost,
}: {
  row?: Setting;
  full?: Setting;
  restore?: Setting;
  slowBoost?: Setting;
  fastBoost?: Setting;
}) {
  const busy = useStore((s) => s.busy);
  const coolingOpen = useStore((s) => s.coolingOpen);
  const profile = useStore((s) => s.profile);
  const fan = useStore((s) => s.fan);
  const coolingNote = useStore((s) => s.coolingNote);
  const kernelNow = useStore((s) => s.telemetry.kernel);
  useTelemetry(!!row && coolingOpen);
  if (!row) return null;
  const locked = !!busy;
  const managed = row.platform ?? undefined;
  const boost = <Boost slow={slowBoost} fast={fastBoost} busy={locked} />;
  const open = () => {
    update({ coolingOpen: true });
    if (row.value !== "Missing") void readProfile();
  };
  if (!coolingOpen) {
    return (
      <PanelSection title="Cooling">
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={locked} onClick={open}>
            Show power and fan settings
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    );
  }
  const hide = (
    <PanelSectionRow>
      <ButtonItem layout="below" onClick={() => update({ coolingOpen: false })}>
        Hide power and fan settings
      </ButtonItem>
    </PanelSectionRow>
  );
  if (row.value === "Missing") {
    return (
      <PanelSection title="Cooling">
        <Readout />
        {boost}
        <PanelSectionRow>
          <Field description="Fan controls need the acpi_call kernel module (/proc/acpi/call). See FAN.md. No BIOS change required." />
        </PanelSectionRow>
        {hide}
      </PanelSection>
    );
  }
  if (managed) {
    // The firmware's mode drives the fan; the kernel value is only a fallback until it is read.
    const live = profile || managed;
    const kernel = kernelNow || managed;
    const differs = !!profile && !!kernelNow && profile !== kernelNow;
    const hint = live === "Custom" ? "" : "Fan curves only apply in Custom. Switch the profile to Custom to edit one. ";
    return (
      <PanelSection title="Cooling">
        <Readout />
        <FullSpeed row={full} busy={locked} />
        <PanelSectionRow>
          <Field
            label="Power profile"
            description={
              hint +
              (differs ? `The kernel reports ${named(kernel)}. ` : "") +
              "Managed by the system. Change it in Steam's Performance settings."
            }
          >
            {named(live)}
          </Field>
        </PanelSectionRow>
        {boost}
        {live === "Custom" && !fan && (
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={locked} onClick={() => fanTable(null)}>
              {busy === "fan" ? "Reading…" : "Edit fan curve"}
            </ButtonItem>
          </PanelSectionRow>
        )}
        {live === "Custom" && <FanCurve busy={locked} />}
        <Restore row={restore} busy={locked} />
        {coolingNote && (
          <PanelSectionRow>
            <Field description={coolingNote} />
          </PanelSectionRow>
        )}
        {hide}
      </PanelSection>
    );
  }
  return (
    <PanelSection title="Cooling">
      <Readout />
      <FullSpeed row={full} busy={locked} />
      {profile && (
        <PanelSectionRow>
          <DropdownItem
            label="Power profile"
            disabled={locked}
            selectedOption={profile}
            description="Changes power limits too. Close other power managers first."
            rgOptions={row.options.map((data) => ({ data, label: data }))}
            onChange={({ data }) => {
              if (data !== profile) void switchProfile(data);
            }}
          />
        </PanelSectionRow>
      )}
      {boost}
      {profile === "Custom" && !fan && (
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={locked} onClick={() => fanTable(null)}>
            {busy === "fan" ? "Reading…" : "Edit fan curve"}
          </ButtonItem>
        </PanelSectionRow>
      )}
      {profile === "Custom" && <FanCurve busy={locked} />}
      <Restore row={restore} busy={locked} />
      {!profile && (
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={locked} onClick={readProfile}>
            Read power profile
          </ButtonItem>
        </PanelSectionRow>
      )}
      {coolingNote && (
        <PanelSectionRow>
          <Field description={coolingNote} />
        </PanelSectionRow>
      )}
      {hide}
    </PanelSection>
  );
}
