import { version } from "../package.json";
import { ButtonItem, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { Message } from "./Message";
import { canInstall, requestInstall } from "./decky";
import { Setting, changeSetting, errorText, getState, rpc, setMessage, update, useStore } from "./store";

async function exclusive(kind: "check" | "download", task: () => Promise<void>) {
  if (getState().updateBusy) return;
  update({ updateBusy: kind });
  setMessage("update", "");
  try {
    await task();
  } catch (e) {
    setMessage("update", errorText(e));
  } finally {
    update({ updateBusy: "" });
  }
}

/** Without `ask` this only reads what the backend's own check found. */
export async function checkUpdate(ask: boolean) {
  if (!ask) {
    const newVersion = await rpc.updateStatus(false).catch(() => "");
    update({ newVersion });
    return;
  }
  await exclusive("check", async () => {
    const newVersion = await rpc.updateStatus(true);
    update({ newVersion });
    if (!newVersion) setMessage("update", "You have the latest version.");
  });
}

const install = () =>
  exclusive("download", async () => {
    if (!canInstall()) throw new Error("This Decky version can't update Legate. Install the ZIP from GitHub.");
    const { artifact, version: next, sha256 } = await rpc.downloadUpdate();
    await requestInstall(artifact, next, sha256);
  });

export function Update({ automatic }: { automatic?: Setting }) {
  const busy = useStore((s) => s.busy);
  const updateBusy = useStore((s) => s.updateBusy);
  const newVersion = useStore((s) => s.newVersion);
  return (
    <PanelSection>
      {automatic && (
        <PanelSectionRow>
          <ToggleField
            label="Check for updates"
            checked={automatic.value === "true"}
            disabled={!!busy}
            description="Asks GitHub for a newer version when Legate starts and every 6 hours. Nothing is installed until you confirm."
            onChange={(on) => changeSetting(automatic.id, String(on))}
          />
        </PanelSectionRow>
      )}
      <Message id="pref/update_check" />
      <PanelSectionRow>
        {newVersion ? (
          <ButtonItem layout="below" disabled={!!busy || !!updateBusy} onClick={install}>
            {updateBusy === "download" ? "Downloading…" : `Update to v${newVersion}`}
          </ButtonItem>
        ) : (
          <ButtonItem layout="below" disabled={!!updateBusy} onClick={() => checkUpdate(true)}>
            {updateBusy === "check" ? "Checking…" : "Check now"}
          </ButtonItem>
        )}
      </PanelSectionRow>
      <Message id="update" />
      <PanelSectionRow>
        <div style={{ textAlign: "center", opacity: 0.6, fontSize: 12 }}>Legate v{version}</div>
      </PanelSectionRow>
    </PanelSection>
  );
}
