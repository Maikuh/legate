import { Field, PanelSection, PanelSectionRow } from "@decky/ui";
import { useEffect } from "react";
import { getState, rpc, update, useStore } from "./store";

// Reads sysfs only, so it polls without waiting for the backend lock.
function useBattery() {
  useEffect(() => {
    let stopped = false;
    const tick = async () => {
      try {
        const battery = await rpc.battery();
        if (JSON.stringify(battery) !== JSON.stringify(getState().battery)) update({ battery });
      } catch {
        update({ battery: {} });
      }
      if (!stopped) timer = setTimeout(tick, 5000);
    };
    let timer = setTimeout(tick, 0);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, []);
}

export function Battery() {
  useBattery();
  const battery = useStore((s) => s.battery);
  const charge = [
    battery.capacity !== undefined && `${battery.capacity}%`,
    battery.status,
    battery.power_w !== undefined && `${battery.power_w} W`,
  ].filter(Boolean);
  const capacity = battery.full_wh !== undefined && ` · ${battery.full_wh} of ${battery.design_wh} Wh`;
  if (!charge.length && battery.health === undefined) return null;
  return (
    <PanelSection title="Battery">
      {charge.length > 0 && (
        <PanelSectionRow>
          <Field label="Charge">{charge.join(" · ")}</Field>
        </PanelSectionRow>
      )}
      {battery.health !== undefined && (
        <PanelSectionRow>
          <Field label="Health" description="Full charge capacity compared with the battery's design capacity.">
            {`${battery.health}%${capacity || ""}`}
          </Field>
        </PanelSectionRow>
      )}
      {battery.cycles !== undefined && (
        <PanelSectionRow>
          <Field label="Charge cycles">{battery.cycles}</Field>
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
