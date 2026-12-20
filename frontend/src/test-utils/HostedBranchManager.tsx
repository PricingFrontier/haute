import { useState, type ComponentProps } from "react"
import BranchManager from "../components/BranchManager"

type HostedProps = Omit<ComponentProps<typeof BranchManager>, "actionError" | "onActionError">

/** The branch manager as the Git panel hosts it: the host holds its error banner's text. */
export default function HostedBranchManager(props: HostedProps) {
  const [actionError, setActionError] = useState<string | null>(null)
  return <BranchManager {...props} actionError={actionError} onActionError={setActionError} />
}
