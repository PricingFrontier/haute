/** Plain-language actions for a field's current database comparison (specs/workbench). */
import type { SchemaColumn, SchemaTable, WorkbenchCatalogueTable, WorkbenchStoreCompareResponse, WorkbenchStoreDifference } from "../api/types"
import { keptWhole } from "../utils/entryTyping"
import { isQuoteKey, QUOTE_OPTION, tableReference } from "../utils/quoteIdentity"
import { COLUMN_TYPES } from "./columnTypes"

interface FieldDatabaseIssue {
  title: string
  description: string
  action: string
}

const DATABASE_TYPES: Record<string, string> = {
  string: "Text", integer: "Integer", float: "Decimal", boolean: "True/false", date: "Date", datetime: "Date and time",
}

/**
 * What a field's comparison with the database asks of the analyst, each said with what
 * resolves it. `reference` is the form's name for the quote's reference; the database's own
 * column for it in each table is the comparison's (`answer.references`, read from the
 * database's catalogue), and the form's name where the database names none.
 */
export function fieldDatabaseIssues(
  table: SchemaTable,
  column: SchemaColumn,
  differences: WorkbenchStoreDifference[],
  answer: WorkbenchStoreCompareResponse,
  stored: WorkbenchCatalogueTable | undefined,
  reference: string,
): FieldDatabaseIssue[] {
  const renamed = differences.some((each) => each.kind === "renamed")
  const identity = isQuoteKey(table, column)
  const key = column.index !== null || identity
  const expectedType = COLUMN_TYPES[column.type].label
  const storedReference = Object.hasOwn(answer.references, table.name) ? answer.references[table.name] : reference
  const isReference = identity && column.name === tableReference(table)
  const databaseColumn = () => {
    const quoteKey = new Set([storedReference, QUOTE_OPTION])
    const rowKey = stored?.primary_key.filter((name) => !quoteKey.has(name))
    const source = isReference ? storedReference
      : !renamed ? column.name : column.index !== null && rowKey?.length === 1 ? rowKey[0]
        : answer.renames.find((each) => each.table === table.name && each.column === column.name)?.was
    const found = stored?.columns.find((each) => each.name === source)
    if (found === undefined) throw new Error(`Database comparison refers to an absent column for ${table.name}.${column.name}`)
    return found
  }
  const sides = () => {
    const found = databaseColumn()
    return `Haute: ${column.name} (${expectedType}). Database: ${found.name} (${DATABASE_TYPES[found.kind] ?? found.type}).`
  }
  const addition = answer.changes.find((each) => each.table === table.name &&
    (each.kind === "create table" || (each.kind === "add column" && each.column === column.name)))
  const issues: FieldDatabaseIssue[] = []
  // The quote's reference the export renames in every table of the store: the column keeps
  // its values and the keys, so its other name is all that differs.
  const referenceMove = answer.changes.find((each) => each.kind === "rename reference" &&
    each.table === table.name && each.column === column.name)
  const retainedRequiredSource = renamed && referenceMove === undefined && !databaseColumn().nullable
  if (addition !== undefined) {
    if (addition.disposition !== "sql") {
      issues.push({ title: "Cannot add this field yet", description: addition.description,
        action: "Correct the field or table name, then export SQL again." })
    } else if (addition.kind === "create table") {
      issues.push({ title: "Table missing", description: `${table.name} is not in this database.`,
        action: `Run Export SQL on this database to create ${table.name}.` })
    } else {
      let action = `Export SQL adds ${column.name}. Run the query on this database.`
      if (renamed) action += ` Copy any existing values from ${databaseColumn().name} manually; the old column stays unchanged.`
      if (key) action += ` Fill every row, make ${column.name} required (NOT NULL), and update the table's primary key to use it.`
      issues.push({ title: "New column needed", description: renamed ? sides() : `${column.name} is not in this database.`, action })
    }
  }
  // A many-row table's key the export moves to its index: renamed for it, or the table keyed
  // by the index's own column. Its name, type, text comparison and blanks come with it.
  const keyMove = answer.changes.find((each) => (each.kind === "rename key" || each.kind === "rekey table") &&
    each.table === table.name && each.column === column.name)
  if (keyMove !== undefined) {
    const was = databaseColumn().name
    if (keyMove.kind === "rename key") {
      issues.push({ title: "Different column name", description: sides(),
        action: `Export SQL renames ${was} to ${column.name}, keeping its values and the table's key. Run the query on this database.` })
    } else {
      const filled = column.index === "numbered" ? `, taking ${was}'s row number where ${column.name} is empty` : ""
      issues.push({ title: "Different row key", description: `The database keys these rows by ${was}; Haute keys them by ${column.name}.`,
        action: keyMove.disposition === "sql"
          ? `Export SQL makes ${column.name} the key in place of ${was}${filled}. Run the query on this database; a value missing or held twice stops it, changing nothing. ${was} stays, allowing blanks.`
          : keyMove.description })
    }
  }
  if (referenceMove !== undefined) {
    issues.push({ title: "Different column name", description: sides(),
      action: `Export SQL renames ${databaseColumn().name} to ${column.name} in every table, keeping its values and the keys. Run the query on this database.` })
  }
  const coveredByKey = new Set(["renamed", "type", "collation", "null"])
  // A new definition supplies the name, type and text comparison together. The old
  // column is untouched; presenting each diagnostic as another repair would mislead.
  const coveredByAddition = new Set(["missing", "renamed", "type", "collation", "null"])
  for (const difference of differences) {
    if (keyMove !== undefined && coveredByKey.has(difference.kind)) continue
    // The rename answers the other name; what else differs of the column is still said.
    if (referenceMove !== undefined && difference.kind === "renamed") continue
    if (addition !== undefined && coveredByAddition.has(difference.kind) &&
      !(difference.kind === "null" && retainedRequiredSource)) continue
    switch (difference.kind) {
      case "missing":
        issues.push({ title: difference.column === null ? "Table missing" : "Column missing",
          description: `${difference.column === null ? table.name : column.name} is missing from this database.`,
          action: "Check the database name in SQL details; Export SQL has no addition for it." })
        break
      case "renamed":
        issues.push({ title: "Different column name", description: sides(),
          action: key
            ? `Fill ${column.name}, make it required (NOT NULL), and update the primary key manually.`
            : `Copy values to ${column.name} manually; Export SQL leaves the old column unchanged.` })
        break
      case "type": {
        const found = databaseColumn()
        // Of the field's type but holding less than Haute keeps there (a REAL for a Decimal).
        const narrow = DATABASE_TYPES[found.kind] === expectedType
        const retype = answer.changes.find((each) => each.kind === "retype column" && each.table === table.name && each.column === column.name)
        const action = retype?.disposition === "sql"
          ? `Export SQL ${narrow ? "widens" : "converts"} this column. Run the query on this database; a value that cannot convert stops it, changing nothing.`
          : retype !== undefined ? "SQLite cannot change a column's type in place: rebuild the column and copy its values manually."
            : narrow ? "Widen the database column as SQL details shows. Export SQL leaves its type unchanged."
              : identity || keptWhole(table, column)
                ? `Convert this database column to ${expectedType} manually after checking its values; Haute has a fixed type.`
                : "Change the type in Haute to match, or convert the data manually. Export SQL leaves its type unchanged."
        issues.push(narrow
          ? { title: "Database type too narrow", action,
            description: `Haute: ${column.name} (${expectedType}). Database: ${found.name} (${found.type}), which holds less than ${expectedType} needs.` }
          : { title: "Different data type", description: sides(), action })
        break
      }
      case "collation":
        issues.push({ title: "Different text comparison", description: "This field needs exact text matching, including case.",
          action: "Apply the collation in SQL details. Export SQL does not change existing columns." })
        break
      case "null":
        if (retainedRequiredSource) {
          const source = databaseColumn().name
          issues.push({ title: "Old column still requires a value",
            description: `Haute writes ${column.name}, leaving ${source} empty.`,
            action: `Allow NULL in ${source}; Export SQL leaves its NOT NULL constraint unchanged.` })
          break
        }
        issues.push({ title: "Different blank-value rules",
          description: key ? "This key needs a value in every row." : "The database requires a value; Haute allows blanks.",
          action: key ? "Fill any missing values, then make the database column required (NOT NULL)."
            : "Allow NULL in this column so blank values can be saved." })
        break
      case "key":
        issues.push({ title: "Different row identifier", description: "The database uses a different primary key.",
          action: "Check existing rows and update the primary key manually to match Haute." })
        break
      case "rows":
        issues.push({ title: "Different row layout", description: "The number of rows per quote differs.",
          action: "Match the Rows setting in Haute, or migrate the table's existing rows and key." })
        break
      case "refers":
        issues.push({ title: "Missing quote link", description: "The link to quote_details is missing.",
          action: "Check existing quotes and add the foreign key in SQL details." })
        break
      case "store":
        issues.push({ title: "Internal database field needs repair", description: "A Haute-managed field has the wrong definition.",
          action: "Repair its definition as shown in SQL details." })
        break
    }
  }
  return issues
}
