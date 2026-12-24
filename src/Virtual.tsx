import { ButtonItem, DropdownItem, Field, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { Message } from "./Message";
import { Setting, changeSetting, update, useStore } from "./store";

function Option({ row, busy }: { row: Setting; busy: boolean }) {
  return (
    <>
      <PanelSectionRow>
        <DropdownItem
          label={row.label.replace(/^Map (.*)/, "$1 sends")}
          disabled={busy}
          selectedOption={row.value}
          rgOptions={row.options.map((data) => ({ data, label: data }))}
          onChange={({ data }) => {
            if (data !== row.value) void changeSetting(row.id, data);
          }}
        />
      </PanelSectionRow>
      <Message id={row.id} />
    </>
  );
}

export function Virtual({ rows }: { rows: Setting[] }) {
  const busy = useStore((s) => s.busy);
  const virtualOpen = useStore((s) => s.virtualOpen);
  const relay = rows.find((r) => r.id === "relay");
  if (!relay) return null;
  const locked = !!busy;
  const active = relay.value === "Active";
  if (!virtualOpen && !active && !relay.error) {
    return (
      <PanelSection title="Virtual gamepad">
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={locked} onClick={() => update({ virtualOpen: true })}>
            Show software remapping
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    );
  }
  const soft = rows.filter((r) => r.id.startsWith("soft/"));
  const analog = soft.filter((r) => r.section === "Analog");
  const buttons = soft.filter((r) => r.section === "Buttons");
  return (
    <>
      <PanelSection title="Virtual gamepad">
        <PanelSectionRow>
          <ToggleField
            label="Software remapping"
            checked={active}
            disabled={locked}
            description={
              active
                ? "Hold View + Menu for 2 seconds to release the controller."
                : relay.error
                  ? `Stopped: ${relay.error}`
                  : "Experimental. Routes the pad through a virtual gamepad without rumble."
            }
            onChange={(on) => changeSetting("relay", on ? "Start" : "Stop")}
          />
        </PanelSectionRow>
        {!relay.error && <Message id="relay" />}
        {analog.map((r) => (
          <Option key={r.id} row={r} busy={locked} />
        ))}
      </PanelSection>
      {buttons.length > 0 && (
        <PanelSection title="Virtual buttons">
          {buttons.map((r) => (
            <Option key={r.id} row={r} busy={locked} />
          ))}
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={locked} onClick={() => changeSetting("relay", "Reset")}>
              Stop and reset
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <Field description="Triggers mapped to buttons press at 50% travel." />
          </PanelSectionRow>
        </PanelSection>
      )}
      {!active && !relay.error && (
        <PanelSection>
          <PanelSectionRow>
            <ButtonItem layout="below" onClick={() => update({ virtualOpen: false })}>
              Hide software remapping
            </ButtonItem>
          </PanelSectionRow>
        </PanelSection>
      )}
    </>
  );
}
