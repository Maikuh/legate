import { addEventListener, definePlugin, removeEventListener, toaster } from "@decky/api";
import { ButtonItem, Field, PanelSection, PanelSectionRow } from "@decky/ui";
import { useEffect } from "react";
import { FaGamepad } from "react-icons/fa";
import { Battery } from "./Battery";
import { Controller } from "./Controller";
import { Cooling } from "./Cooling";
import { Device } from "./Device";
import { Update, checkUpdate } from "./Update";
import { Virtual } from "./Virtual";
import { replaceOpenPanel } from "./decky";
import { getState, isStale, refreshSettings, rpc, run, update, useStore } from "./store";

const refresh = () => {
  update({ messages: {} });
  return run("refresh", () => refreshSettings());
};

function Panel() {
  const rows = useStore((s) => s.rows);
  const busy = useStore((s) => s.busy);
  const note = useStore((s) => s.note) || (!rows.length && busy === "refresh" ? "Reading settings…" : "");
  useEffect(() => {
    if (!getState().rows.length || isStale()) void run("refresh", () => refreshSettings());
    void checkUpdate(false);
  }, []);
  const find = (id: string) => rows.find((r) => r.id === id);
  return (
    <>
      {note && (
        <PanelSection>
          <PanelSectionRow>
            <Field description={note} />
          </PanelSectionRow>
        </PanelSection>
      )}
      <Controller
        firmware={find("firmware")}
        mode={find("controller_os")}
        manager={find("input_manager")}
        autoLoad={find("pref/auto_load")}
        wheel={find("wheel_click")}
      />
      <Device rows={rows} />
      <Battery />
      <Cooling
        row={find("fan")}
        full={find("full_speed")}
        restore={find("pref/fan_restore")}
        slowBoost={find("boost_slow")}
        fastBoost={find("boost_fast")}
      />
      <Virtual rows={rows} />
      <PanelSection>
        {find("versions") && (
          <PanelSectionRow>
            <Field label="Firmware" description={find("versions")!.value} />
          </PanelSectionRow>
        )}
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={!!busy} onClick={refresh}>
            {busy === "refresh" ? "Refreshing…" : "Refresh"}
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
      <Update automatic={find("pref/update_check")} />
    </>
  );
}

const toast = (body: string) => toaster.toast({ title: "Legate", body });

// Registered when Decky loads the plugin, so background events (fan curve restored at boot)
// show as Steam notifications even while the panel is closed.
export default definePlugin(() => {
  replaceOpenPanel();
  const listener = addEventListener<[id: number, body: string]>("toast", (id, body) => {
    toast(body);
    rpc.toastShown(id).catch(() => undefined);
  });
  rpc
    .frontendReady()
    .then((queued) => queued.forEach(toast))
    .catch(() => undefined);
  return {
    name: "Legate",
    icon: <FaGamepad />,
    content: <Panel />,
    onDismount: () => {
      removeEventListener("toast", listener);
      replaceOpenPanel();
    },
  };
});
