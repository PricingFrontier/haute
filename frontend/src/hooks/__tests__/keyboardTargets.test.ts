import { afterEach, describe, expect, it, vi } from "vitest"
import { openEdit } from "../../components/form/useCommittedDraft"
import { hasModifier, inModalDialog, isFormControl, isTextField, isTypingTarget, saveCommittingField } from "../keyboardTargets"

function element(html: string): HTMLElement {
  document.body.innerHTML = html
  const target = document.body.querySelector<HTMLElement>("[data-target]")
  if (target === null) throw new Error("no target")
  return target
}

describe("keyboardTargets", () => {
  afterEach(() => {
    document.body.innerHTML = ""
    vi.useRealTimers()
  })

  it("reads Ctrl, or Cmd on a Mac, as the modifier", () => {
    expect(hasModifier(new KeyboardEvent("keydown", { key: "s", ctrlKey: true }))).toBe(true)
    expect(hasModifier(new KeyboardEvent("keydown", { key: "s", metaKey: true }))).toBe(true)
    expect(hasModifier(new KeyboardEvent("keydown", { key: "s", shiftKey: true }))).toBe(false)
  })

  it("tells a keystroke in a modal dialog, in a text field and in a code editor apart", () => {
    expect(inModalDialog(element('<div role="dialog" aria-modal="true"><button data-target /></div>'))).toBe(true)
    expect(inModalDialog(element('<div role="dialog"><button data-target /></div>'))).toBe(false)
    expect(inModalDialog(null)).toBe(false)

    expect(isTextField(element("<input data-target />"))).toBe(true)
    expect(isTextField(element("<textarea data-target></textarea>"))).toBe(true)
    expect(isTextField(element("<button data-target />"))).toBe(false)
    // An input typed into is a text field; a checkbox, a radio or a range takes no typing.
    expect(isTextField(element('<input type="number" data-target />'))).toBe(true)
    expect(isTextField(element('<input type="date" data-target />'))).toBe(true)
    expect(isTextField(element('<input type="checkbox" data-target />'))).toBe(false)
    expect(isTextField(element('<input type="radio" data-target />'))).toBe(false)
    expect(isTextField(element('<input type="range" data-target />'))).toBe(false)

    expect(isTypingTarget(element('<div class="cm-editor"><div data-target contenteditable="true"></div></div>'))).toBe(true)
    expect(isTypingTarget(element("<input data-target />"))).toBe(true)
    expect(isTypingTarget(element("<button data-target />"))).toBe(false)
    expect(isTypingTarget(window)).toBe(false)
    // A select is not typed into, so document-wide keys act from it, but its own keys pick
    // an option: keys that act on a selection leave it alone.
    const select = element("<select data-target><option>a</option></select>")
    expect(isTypingTarget(select)).toBe(false)
    expect(isTextField(select)).toBe(false)
    expect(isFormControl(select)).toBe(true)
    expect(isFormControl(element("<textarea data-target></textarea>"))).toBe(true)
    expect(isFormControl(element("<button data-target />"))).toBe(false)
  })

  it("saves at once from anywhere but a text field, which it blurs first and saves after", () => {
    vi.useFakeTimers()
    const save = vi.fn()

    saveCommittingField(element("<button data-target />"), save)
    expect(save).toHaveBeenCalledTimes(1)

    const field = element("<input data-target />")
    field.focus()
    saveCommittingField(field, save)
    expect(document.activeElement).not.toBe(field)
    expect(save).toHaveBeenCalledTimes(1)
    vi.runAllTimers()
    expect(save).toHaveBeenCalledTimes(2)
  })

  it("commits what a blur leaves typed, a date box's while its own calendar button has the focus, and saves after", () => {
    vi.useFakeTimers()
    const done: string[] = []
    const committed = () => {
      done.push("committed")
      return true
    }
    const field = element('<input type="date" data-target />')
    // As Chromium's does from there: the focus stays and the page is told nothing.
    field.blur = () => undefined
    openEdit(committed)
    saveCommittingField(field, () => done.push("saved"))
    expect(done).toEqual(["committed"])
    vi.runAllTimers()
    expect(done).toEqual(["committed", "saved"])

    // From a control that takes no typing too, an edit still open is committed first.
    openEdit(committed)
    saveCommittingField(element("<button data-target />"), () => done.push("saved"))
    expect(done).toEqual(["committed", "saved", "committed"])
    vi.runAllTimers()
    expect(done).toEqual(["committed", "saved", "committed", "saved"])
  })

  it("blurs a code editor's focused content first and saves after, as it commits on blur", () => {
    vi.useFakeTimers()
    const save = vi.fn()
    const content = element('<div class="cm-editor"><div class="cm-content" data-target contenteditable="true" tabindex="0"></div></div>')
    content.focus()
    expect(document.activeElement).toBe(content)

    saveCommittingField(content, save)
    expect(document.activeElement).not.toBe(content)
    expect(save).not.toHaveBeenCalled()
    vi.runAllTimers()
    expect(save).toHaveBeenCalledTimes(1)
  })
})
