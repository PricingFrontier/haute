import { describe, expect, it } from "vitest"

import {
  QUOTE_INPUT_FILE_SUBLABEL,
  QUOTE_INPUT_FILE_SUFFIXES,
  isQuoteInputFile,
} from "../quoteInputFile"

describe("the files a Quote Input reads", () => {
  it("are JSON and XML, the suffixes the backend holds", () => {
    expect(QUOTE_INPUT_FILE_SUFFIXES).toEqual([".json", ".jsonl", ".ndjson", ".xml"])
    expect(QUOTE_INPUT_FILE_SUBLABEL).toBe(".json, .jsonl, .ndjson, or .xml")
  })

  it.each(["data/quotes.json", "quotes.jsonl", "quotes.ndjson", "quotes.xml", "QUOTES.XML"])(
    "include %s",
    (path) => {
      expect(isQuoteInputFile(path)).toBe(true)
    },
  )

  it.each(["", "data/quotes.csv", "data/quotes.parquet", "quotes.json.gz", "quotes", null, 7])(
    "exclude %j",
    (path) => {
      expect(isQuoteInputFile(path)).toBe(false)
    },
  )
})
