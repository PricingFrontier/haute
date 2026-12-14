/**
 * Rows of one editor that hold the same name: a Constant's values, Banding's factors, a
 * Rating Step's tables and combined outputs. Execution refuses two rows writing one name,
 * so every such editor marks the rows that share one and refuses a rename that would make
 * another. Both answers come from here, so an editor cannot mark what it lets through or
 * refuse what it does not mark.
 */

/**
 * For each row whose name other rows also hold, those rows' indices. A blank name is no
 * name: a row without one writes nothing, so it shares with nothing. Nor is a name a
 * hand-written settings file left out, which reaches here as no string at all.
 */
export function rowsSharingName(names: readonly string[]): Map<number, number[]> {
  const holders = new Map<string, number[]>()
  names.forEach((name, index) => {
    if (!name) return
    holders.set(name, [...(holders.get(name) ?? []), index])
  })
  const sharing = new Map<number, number[]>()
  for (const indices of holders.values()) {
    if (indices.length < 2) continue
    for (const index of indices) sharing.set(index, indices.filter((other) => other !== index))
  }
  return sharing
}

/** What is wrong with a name other rows also hold: each of them, as `labelOf` calls it, then the name. */
export function sharedNameMessage(
  labelOf: (row: number) => string,
  others: readonly number[],
  name: string,
): string {
  return others.map((other) => `${labelOf(other)} also writes ${name}`).join("; ")
}

/**
 * Why the row at `index` cannot take the name `candidate`: the rows that hold it already,
 * as `labelOf` calls them, or null when none does. `names` are the rows' names as they stand.
 */
export function sharedNameRefusal(
  names: readonly string[],
  labelOf: (row: number) => string,
  index: number,
  candidate: string,
): string | null {
  const others = rowsSharingName(names.map((name, at) => (at === index ? candidate : name))).get(index)
  return others ? sharedNameMessage(labelOf, others, candidate) : null
}
