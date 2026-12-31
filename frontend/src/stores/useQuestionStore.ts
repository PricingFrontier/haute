/**
 * The one question the page asks at a time (specs/frontend-shared), in a dialog of the
 * page's own (`QuestionDialog`), never the browser's: whether to go on with an action that
 * deletes or discards, a second way on beside it (Skip these, beside Replace), and a
 * reason when one is needed. A question asked while another is open answers that one no,
 * and so does the pipeline's document adopted anew (a branch switched, a change on disk):
 * what the question was asked of may be gone, or another thing under the same id. So does
 * what a question says it is asked of moving under it.
 */
import { create } from "zustand"
import type { Part } from "../utils/answers"
import useDocumentStatusStore from "./useDocumentStatusStore"

export interface QuestionAsked {
  title: string
  /** What follows from the answer, under the title. */
  text?: string
  /** The button that answers yes, named for what it does. */
  confirm: string
  /** The yes in the danger colour: the action deletes or discards. */
  danger?: boolean
  /** A second way on beside the yes, as Skip these beside Replace. */
  other?: string
  /** Names listed under the text, as the files a replace overwrites. */
  list?: readonly string[]
  /** A reason is required unless the question explicitly makes it optional. */
  reason?: { label: string; optional?: boolean }
}

/** How a question was answered: yes, or its other way on, with the reason when one was asked for. */
export interface Answer {
  choice: "confirm" | "other"
  reason: string
}

export interface Question extends QuestionAsked {
  /** Which question this is: each asked is another. */
  id: number
  answer: (answer: Answer | null) => void
}

interface QuestionState {
  question: Question | null
  /** Ask `question`, of what `of` holds while it says so: its answer, or null for no, as it is answered once `of` moves. */
  ask: (question: QuestionAsked, of?: Part) => Promise<Answer | null>
  /** Answer the question open; null for no. */
  answer: (answer: Answer | null) => void
}

let asked = 0

const useQuestionStore = create<QuestionState>()((set, get) => ({
  question: null,
  ask: (question, of) =>
    new Promise((resolve) => {
      get().question?.answer(null)
      asked += 1
      const unsubscribe = of?.subscribe(() => {
        if (!of.holds()) get().answer(null)
      })
      const answered = (answer: Answer | null): void => {
        unsubscribe?.()
        resolve(answer)
      }
      set({ question: { ...question, id: asked, answer: answered } })
    }),
  answer: (answer) => {
    const { question } = get()
    set({ question: null })
    question?.answer(answer)
  },
}))

useDocumentStatusStore.subscribe((state, previous) => {
  if (state.executionGeneration !== previous.executionGeneration) useQuestionStore.getState().answer(null)
})

/** Ask whether to go on; true for yes. */
export async function confirmed(question: Omit<QuestionAsked, "other" | "reason">): Promise<boolean> {
  return (await useQuestionStore.getState().ask(question))?.choice === "confirm"
}

export default useQuestionStore
