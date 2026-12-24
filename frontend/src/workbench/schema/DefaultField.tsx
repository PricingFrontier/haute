/** A one-row input column's default (specs/workbench). */
import { useState } from "react"
import type { SchemaColumn } from "../../api/types"
import { COMPACT_FIELD_CLASS, CommittedTextField, ConfigCheckbox, INPUT_STYLE } from "../../components/form"
import { formattedNumber } from "../../utils/sheetValues"

/**
 * What a quote starts a one-row input column with, held in its `setting` and called `name` on
 * screen (`columnDefaults`), as its cells take a value: ticked
 * or not, one of the allowed values while it has some (one no longer allowed kept in view,
 * for its problem to name), a date, or typed. Blank or unticked, it has none. A number
 * column's format shows its values as a cell shows them, the text as typed while it is
 * being typed in.
 */
export function DefaultField({ column, setting, name, set }: { column: SchemaColumn; setting: "default_value" | "cancellation_default"; name: string; set: (patch: Partial<SchemaColumn>) => void }) {
  const [typing, setTyping] = useState(false)
  if (column.type === "bool") {
    return (
      <ConfigCheckbox
        label={`${column.name} starts ticked`}
        checked={column[setting] === true}
        onChange={(ticked) => set({ [setting]: ticked ? true : "" })}
      />
    )
  }
  const held = column[setting]
  const text = typeof held === "string" ? held : ""
  const label = `${name} of ${column.name}`
  if (column.options.length > 0) {
    return (
      <select
        aria-label={label}
        value={text}
        onChange={(e) => set({ [setting]: e.target.value })}
        className={`${COMPACT_FIELD_CLASS} w-full`}
        style={INPUT_STYLE}
      >
        <option value="" />
        {[...column.options, ...(text === "" || column.options.includes(text) ? [] : [text])].map((option) => (
          <option key={option} value={option}>
            {formattedNumber(column, option) ?? option}
          </option>
        ))}
      </select>
    )
  }
  return (
    <CommittedTextField
      aria-label={label}
      type={column.type === "date" ? "date" : "text"}
      value={typing ? text : (formattedNumber(column, text) ?? text)}
      onCommit={(value) => set({ [setting]: value.trim() })}
      onFocus={() => setTyping(true)}
      onBlur={() => setTyping(false)}
      className={`${COMPACT_FIELD_CLASS} w-full`}
      style={INPUT_STYLE}
    />
  )
}
