/**
 * What a field's database details say of the quote's reference (specs/workbench): the
 * database's own column for it is read from the comparison's answer, never from the form's
 * name, so a store that holds it under another name is a rename the SQL makes in every
 * table, and a many-row table's key is told from the identity under the database's names.
 */
import { describe, expect, it } from "vitest"
import type { SchemaTable, WorkbenchCatalogueTable, WorkbenchStoreCompareResponse, WorkbenchStoreDifference } from "../../api/types"
import { fieldDatabaseIssues } from "../fieldDatabaseIssues"
import { transactionTable, column, detailsTable, indexColumn, table } from "./fixtures"

type WorkbenchCatalogueColumn = WorkbenchCatalogueTable["columns"][number]

const CAPACITY = { bits: null, length: null, every_character: true, unpadded: true, zoneless: true }
const held = (name: string, kind = "string", type = "TEXT", nullable = false): WorkbenchCatalogueColumn =>
  ({ name, kind, type, nullable, capacity: CAPACITY, numbered: false, collation: null, quotes: 3 })
const answered = (answer: Partial<WorkbenchStoreCompareResponse>): WorkbenchStoreCompareResponse =>
  ({ differences: [], extras: [], renames: [], matches: false, sql: "", changes: [], manual: [], blocked: [], references: {}, ...answer })
const renamed = (name: string, column: string): WorkbenchStoreDifference => ({ table: name, column, kind: "renamed", message: "the database names it quote_reference" })
const renameReference = (name: string) => ({
  kind: "rename reference" as const,
  table: name,
  column: "policy_number",
  disposition: "sql" as const,
  description: "Rename quote_reference to policy_number, the quote's reference, keeping its values, the key and the table's reference to its quote.",
})

/** A form's tables naming the reference policy_number, and a store's holding it as quote_reference. */
const details = detailsTable({}, "policy_number")
const identity = () => [column("policy_number"), column("quote_option", { type: "int" })]
const policy: SchemaTable = table("policy", { inputs: [...identity(), column("state")] })
const equipment: SchemaTable = table("equipment", { rows: "many", inputs: [...identity(), indexColumn("item"), column("value", { type: "float" })] })
const stored = (name: string, ...own: WorkbenchCatalogueColumn[]): WorkbenchCatalogueTable => ({
  name,
  columns: [held("quote_reference"), held("quote_option", "integer", "BIGINT"), ...own],
  primary_key: ["quote_reference", "quote_option", ...own.filter((each) => !each.nullable).map((each) => each.name)],
  unique: [],
  references: [],
  quotes: 3,
})
const RENAME = "Export SQL renames quote_reference to policy_number in every table, keeping its values and the keys. Run the query on this database."

describe("fieldDatabaseIssues on the quote's reference", () => {
  it.each([["quote_details", details], ["policy", policy]] as const)("says the rename the SQL makes of it in %s, naming both columns, and no other repair", (name, form) => {
    const answer = answered({ references: { [name]: "quote_reference" }, changes: [renameReference(name)] })

    expect(fieldDatabaseIssues(form, form.inputs[0], [renamed(name, "policy_number")], answer, stored(name), "policy_number")).toEqual([
      { title: "Different column name", description: "Haute: policy_number (Text). Database: quote_reference (Text).", action: RENAME },
    ])
  })

  it("still says what else differs of the column the rename keeps", () => {
    const answer = answered({ references: { policy: "quote_reference" }, changes: [renameReference("policy")] })
    const differences: WorkbenchStoreDifference[] = [renamed("policy", "policy_number"), { table: "policy", column: "policy_number", kind: "collation", message: "compares under another collation" }]

    expect(fieldDatabaseIssues(policy, policy.inputs[0], differences, answer, stored("policy"), "policy_number").map((issue) => issue.title)).toEqual([
      "Different column name",
      "Different text comparison",
    ])
  })

  it("reads the database's column from the answer where no rename is written, and never from the form's name", () => {
    // A rename the plan refuses is in no change: the difference stands, both columns named.
    const answer = answered({ references: { policy: "quote_reference" } })

    const [issue] = fieldDatabaseIssues(policy, policy.inputs[0], [renamed("policy", "policy_number")], answer, stored("policy"), "policy_number")
    expect(issue.description).toBe("Haute: policy_number (Text). Database: quote_reference (Text).")
  })

  it("tells a many-row table's key from the identity by the database's names for it", () => {
    // equipment is keyed by quote_row in a store holding the reference as quote_reference.
    const answer = answered({
      references: { equipment: "quote_reference" },
      changes: [{ kind: "rename key", table: "equipment", column: "item", disposition: "sql", description: "Rename quote_row to item, keeping its values and the key." }],
    })
    const differences: WorkbenchStoreDifference[] = [{ table: "equipment", column: "item", kind: "renamed", message: "the database names it quote_row" }]

    expect(fieldDatabaseIssues(equipment, equipment.inputs[2], differences, answer, stored("equipment", held("quote_row", "integer", "BIGINT")), "policy_number")).toEqual([
      {
        title: "Different column name",
        description: "Haute: item (Integer). Database: quote_row (Integer).",
        action: "Export SQL renames quote_row to item, keeping its values and the table's key. Run the query on this database.",
      },
    ])
  })

  it("sends a type that differs to the database alone where Haute fixes the field's, as it does an amount's", () => {
    const actionOn = (form: SchemaTable, name: string) => {
      const mistyped = stored(form.name, held(name, "string", "TEXT", true))
      return fieldDatabaseIssues(form, form.inputs.find((each) => each.name === name)!, [{ table: form.name, column: name, kind: "type", message: "the database holds it as TEXT" }], answered({}), mistyped, "policy_number")[0].action
    }
    expect(actionOn(transactionTable(), "fee")).toBe("Convert this database column to Decimal manually after checking its values; Haute has a fixed type.")
    expect(actionOn(table("policy", { inputs: [...identity(), column("limit", { type: "float" })] }), "limit")).toBe("Change the type in Haute to match, or convert the data manually. Export SQL leaves its type unchanged.")
  })

  it("takes the form's name for the reference where the database names none", () => {
    // A database whose quote_details is keyed otherwise names no reference: its tables are compared under the form's names.
    const fits: WorkbenchCatalogueTable = { ...stored("equipment", held("quote_row", "integer", "BIGINT")), columns: [held("policy_number"), held("quote_option", "integer", "BIGINT"), held("quote_row", "integer", "BIGINT")], primary_key: ["policy_number", "quote_option", "quote_row"] }
    const answer = answered({ changes: [{ kind: "rename key", table: "equipment", column: "item", disposition: "sql", description: "Rename quote_row to item, keeping its values and the key." }] })
    const differences: WorkbenchStoreDifference[] = [{ table: "equipment", column: "item", kind: "renamed", message: "the database names it quote_row" }]

    expect(fieldDatabaseIssues(equipment, equipment.inputs[2], differences, answer, fits, "policy_number")[0].description).toBe("Haute: item (Integer). Database: quote_row (Integer).")
    const typed: WorkbenchStoreDifference[] = [{ table: "equipment", column: "policy_number", kind: "type", message: "the database holds it as BIGINT" }]
    const mistyped: WorkbenchCatalogueTable = { ...fits, columns: [held("policy_number", "integer", "BIGINT"), ...fits.columns.slice(1)] }
    expect(fieldDatabaseIssues(equipment, equipment.inputs[0], typed, answered({}), mistyped, "policy_number")[0]).toMatchObject({
      title: "Different data type",
      description: "Haute: policy_number (Text). Database: policy_number (Integer).",
    })
  })
})
