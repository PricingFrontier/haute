/**
 * The files a Quote Input reads: JSON and XML, and no other. The one frontend
 * definition, the backend's being `_STRUCTURED_API_INPUT_SUFFIXES` in
 * `haute._api_input_schema`, which refuses any other path when the node's
 * settings are validated.
 */
export const QUOTE_INPUT_FILE_SUFFIXES = [".json", ".jsonl", ".ndjson", ".xml"] as const

/** The suffixes as the file picker names them: ".json, .jsonl, .ndjson, or .xml". */
export const QUOTE_INPUT_FILE_SUBLABEL = `${QUOTE_INPUT_FILE_SUFFIXES.slice(0, -1).join(", ")}, or ${
  QUOTE_INPUT_FILE_SUFFIXES[QUOTE_INPUT_FILE_SUFFIXES.length - 1]
}`

/** Whether *path* is a file a Quote Input reads; an empty path is none chosen yet. */
export function isQuoteInputFile(path: unknown): path is string {
  if (typeof path !== "string") return false
  const lower = path.toLowerCase()
  return QUOTE_INPUT_FILE_SUFFIXES.some((suffix) => lower.endsWith(suffix))
}
