"use client";

import clsx from "clsx";

export interface SelectOption {
  value: string;
  label: string;
}

interface Props {
  value: string;
  onChange: (value: string) => void;
  options: SelectOption[];
  label: string;
  className?: string;
}

/** Native select keeps filters usable with keyboard, touch and screen readers. */
export default function Select({ value, onChange, options, label, className }: Props) {
  return (
    <select
      aria-label={label}
      value={value}
      onChange={event => onChange(event.target.value)}
      className={clsx("min-h-11 min-w-0 rounded-md border border-border bg-surface-2 px-3 text-sm text-text", className)}
    >
      {options.map(option => <option key={option.value || "__all"} value={option.value}>{option.label}</option>)}
    </select>
  );
}
