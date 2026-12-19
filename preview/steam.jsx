// Steam-like stand-ins for @decky/ui so the compiled panel renders in a normal browser.
import React, { useState } from "react";
import * as jsx from "react/jsx-runtime";

const Row = ({ label, description, children, disabled, below }) => (
  <div className={"field" + (disabled ? " off" : "")}>
    {(label || (!below && children)) && (
      <div className="line">
        {label && <div className="label">{label}</div>}
        {!below && children != null && <div className="ctl">{children}</div>}
      </div>
    )}
    {below && children != null && <div className="ctl below">{children}</div>}
    {description && <div className="desc">{description}</div>}
  </div>
);

function DropdownItem({ label, description, rgOptions, selectedOption, onChange, disabled, strDefaultLabel }) {
  const [open, setOpen] = useState(false);
  const current = rgOptions.find((o) => o.data === selectedOption);
  return (
    <Row label={label} description={description} disabled={disabled}>
      <button className="dd" disabled={disabled} onClick={() => setOpen(!open)}>
        {current ? current.label : strDefaultLabel || "—"} ▾
      </button>
      {open && (
        <div className="menu">
          {rgOptions.map((o) => (
            <div
              key={String(o.data)}
              className={"opt" + (o.data === selectedOption ? " sel" : "")}
              onClick={() => {
                setOpen(false);
                onChange?.(o);
              }}
            >
              {o.label}
            </div>
          ))}
        </div>
      )}
    </Row>
  );
}

const ToggleField = ({ label, description, checked, onChange, disabled }) => (
  <Row label={label} description={description} disabled={disabled}>
    <button className={"tog" + (checked ? " on" : "")} disabled={disabled} onClick={() => onChange?.(!checked)}>
      <span />
    </button>
  </Row>
);

const SliderField = ({
  label,
  description,
  value,
  min = 0,
  max = 100,
  step = 1,
  onChange,
  disabled,
  valueSuffix = "",
  showValue,
  notchLabels,
}) => (
  <Row
    label={
      <>
        {label}
        {showValue && (
          <span className="val">
            {value}
            {valueSuffix}
          </span>
        )}
      </>
    }
    description={description}
    disabled={disabled}
    below
  >
    <input
      type="range"
      min={min}
      max={max}
      step={step}
      value={value}
      disabled={disabled}
      onChange={(e) => onChange?.(Number(e.target.value))}
    />
    {notchLabels && (
      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, opacity: 0.7 }}>
        {notchLabels.map((n) => (
          <span key={n.notchIndex}>{n.label}</span>
        ))}
      </div>
    )}
  </Row>
);

const ButtonItem = ({ children, onClick, disabled, description, label }) => (
  <Row label={label} description={description} disabled={disabled} below>
    <button className="btn" disabled={disabled} onClick={onClick}>
      {children}
    </button>
  </Row>
);

const TextField = ({ label, description, value, onChange, disabled }) => (
  <Row label={label} description={description} disabled={disabled}>
    <input className="txt" value={value} disabled={disabled} onChange={onChange} />
  </Row>
);

const Field = ({ label, description, children }) => (
  <Row label={label} description={description}>
    {children}
  </Row>
);
const PanelSection = ({ title, children }) => (
  <section>
    {title && <h4>{title}</h4>}
    {children}
  </section>
);
const PanelSectionRow = ({ children }) => <div className="row">{children}</div>;

globalThis.SP_REACT = React;
globalThis.SP_JSX = jsx;
globalThis.DFL = {
  DropdownItem,
  ToggleField,
  SliderField,
  ButtonItem,
  Field,
  TextField,
  PanelSection,
  PanelSectionRow,
};
