import type { FormSpec } from "../api/types"
import type { TransactionType } from "./quoteIdentity"
import { startingValue } from "./sheetValues"
import { isTransaction } from "./transactionDetails"
import type { SampleRow, SampleValue } from "./workbenchForm"

/** What a quote already made is changed to. */
export type PolicyChange = Exclude<TransactionType, "quote">

/** The `transaction_details` cells a `change` of `form`'s starts with: its fee's default and those of the project's own columns; none without a form. */
export function startingTransaction(form: Pick<FormSpec, "schema"> | null, change: PolicyChange): SampleRow {
  const table = form?.schema.tables.find(isTransaction)
  if (!table) return {}
  const starts = table.inputs.map((column) => [column.name, startingValue(table, column, change)] as const)
  return Object.fromEntries(starts.filter((start): start is [string, SampleValue] => start[1] !== null))
}
