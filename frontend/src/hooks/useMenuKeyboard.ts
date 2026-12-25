import { useEffect, useLayoutEffect, type RefObject } from "react"

/** The items the arrows move through: one off that says why (`aria-disabled`) takes the focus, so its reason is read; one plainly `disabled` does not. */
function getMenuItems(container: HTMLElement | null): HTMLElement[] {
  if (!container) return []
  return Array.from(container.querySelectorAll<HTMLElement>('[role="menuitem"]:not(:disabled)'))
}

function setMenuFocus(items: HTMLElement[], targetIndex: number): void {
  items.forEach((item, index) => {
    item.setAttribute("tabindex", index === targetIndex ? "0" : "-1")
  })
  items[targetIndex]?.focus()
}

export function useMenuKeyboard(
  ref: RefObject<HTMLElement | null>,
  onClose: () => void,
  active = true,
): void {
  useLayoutEffect(() => {
    if (!active) return
    const items = getMenuItems(ref.current)
    if (items.length > 0) {
      // On the first that can be pressed, where any can.
      setMenuFocus(items, Math.max(0, items.findIndex((item) => item.getAttribute("aria-disabled") !== "true")))
    }
  }, [active, ref])

  useEffect(() => {
    if (!active) return
    const handleKeyDown = (event: KeyboardEvent) => {
      // A key something else consumed (a field clearing on Escape) is not the menu's.
      if (event.defaultPrevented) return
      if (event.key === "Escape") {
        event.preventDefault()
        onClose()
        return
      }
      if (
        event.key !== "ArrowDown" &&
        event.key !== "ArrowUp" &&
        event.key !== "Home" &&
        event.key !== "End"
      ) {
        return
      }
      // Escape closes the menu from anywhere; moving through it is for keys pressed in it,
      // so a control focused outside keeps its own arrows, Home and End.
      if (!(event.target instanceof Node) || !ref.current?.contains(event.target)) return
      const items = getMenuItems(ref.current)
      if (items.length === 0) return
      event.preventDefault()
      const activeElement = document.activeElement instanceof HTMLElement ? document.activeElement : null
      const currentIndex = activeElement ? items.indexOf(activeElement) : -1
      let nextIndex = 0
      if (event.key === "ArrowDown") {
        nextIndex = currentIndex < 0 ? 0 : (currentIndex + 1) % items.length
      } else if (event.key === "ArrowUp") {
        nextIndex = currentIndex < 0 ? items.length - 1 : (currentIndex - 1 + items.length) % items.length
      } else if (event.key === "Home") {
        nextIndex = 0
      } else if (event.key === "End") {
        nextIndex = items.length - 1
      }
      setMenuFocus(items, nextIndex)
    }
    document.addEventListener("keydown", handleKeyDown)
    return () => document.removeEventListener("keydown", handleKeyDown)
  }, [active, onClose, ref])
}
