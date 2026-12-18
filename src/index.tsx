import { version } from "../package.json";
import { definePlugin } from "@decky/api";
import { ButtonItem, Field, PanelSection, PanelSectionRow } from "@decky/ui";
import { useEffect } from "react";
import { FaGamepad } from "react-icons/fa";
import { Controller } from "./Controller";
import { Cooling } from "./Cooling";
import { Device } from "./Device";
import { Virtual } from "./Virtual";
import { getState, refreshSettings, run, useStore } from "./store";

function Panel() {
  const { rows, busy, note } = useStore();
  useEffect(() => {
    if (!getState().rows.length) void run("refresh", () => refreshSettings());
  }, []);
  const find = (id: string) => rows.find(r => r.id === id);
  return <>
    <Controller firmware={find("firmware")} mode={find("controller_os")} manager={find("input_manager")}
      autoLoad={find("pref/auto_load")} />
    <Device rows={rows} />
    <Cooling row={find("fan")} full={find("full_speed")} restore={find("pref/fan_restore")} />
    <Virtual rows={rows} />
    <PanelSection>
      {note && <PanelSectionRow><Field description={note} /></PanelSectionRow>}
      {find("versions") && <PanelSectionRow><Field label="Firmware" description={find("versions")!.value} /></PanelSectionRow>}
      <PanelSectionRow><ButtonItem layout="below" disabled={!!busy} onClick={() => run("refresh", () => refreshSettings())}>
        {busy === "refresh" ? "Refreshing…" : "Refresh"}
      </ButtonItem></PanelSectionRow>
      <PanelSectionRow><div style={{ textAlign: "center", opacity: .6, fontSize: 12 }}>Legate v{version}</div></PanelSectionRow>
    </PanelSection>
  </>;
}

export default definePlugin(() => ({ name: "Legate", icon: <FaGamepad />, content: <Panel /> }));
