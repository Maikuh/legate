// Decky internals that @decky/api has no equivalent for. They can change, so nothing may depend on them being there.
const NAME = "Legate";
type Loaded = { name: string };
declare global {
  interface Window {
    DeckyBackend?: { call: (route: string, ...args: unknown[]) => Promise<unknown> };
    DeckyPluginLoader?: {
      deckyState: {
        eventBus: EventTarget;
        publicState: () => { activePlugin: Loaded | null; plugins: Loaded[] };
        setActivePlugin: (name: string) => void;
      };
    };
  }
}

const INSTALL_TYPE_UPDATE = 2;

export const canInstall = () => !!window.DeckyBackend;

/** Decky asks for confirmation, then replaces and restarts the plugin itself. */
export const requestInstall = (artifact: string, version: string, sha256: string) =>
  window.DeckyBackend!.call("utilities/install_plugin", artifact, NAME, version, sha256, INSTALL_TYPE_UPDATE);

/**
 * After an update Decky keeps showing the old version's panel; this opens the new one once Decky lists it.
 * Run by the version going away and the one coming in, since either may be too old to do it.
 */
export function replaceOpenPanel() {
  try {
    const deckyState = window.DeckyPluginLoader?.deckyState;
    const old = deckyState?.publicState().activePlugin;
    if (!deckyState || old?.name !== NAME) return;
    const swap = () => {
      const { activePlugin, plugins } = deckyState.publicState();
      const open = activePlugin === old;
      if (open && !plugins.some((p) => p.name === NAME && p !== old)) return;
      deckyState.eventBus.removeEventListener("update", swap);
      if (open) deckyState.setActivePlugin(NAME);
    };
    deckyState.eventBus.addEventListener("update", swap);
  } catch (e) {
    console.warn("Legate: could not refresh the open panel", e);
  }
}
