import { Field, PanelSectionRow } from "@decky/ui";
import { useStore } from "./store";

/** What the last change to a setting reported, shown right under it. */
export function Message({ id }: { id: string }) {
  const text = useStore((s) => s.messages[id]);
  return text ? (
    <PanelSectionRow>
      <Field description={text} />
    </PanelSectionRow>
  ) : null;
}

export function Unavailable({ label }: { label: string }) {
  return (
    <PanelSectionRow>
      <Field label={label} description="The firmware did not answer. Press Refresh to try again.">
        Unavailable
      </Field>
    </PanelSectionRow>
  );
}
