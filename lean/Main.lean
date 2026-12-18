import Probe

/-!
# Production checker entry point

The long-lived mode reads length-prefixed requests. One-shot calls consume
standard input to the end. In either mode, the caller needs a successful
verdict for its own nonce before it may use the result.
-/

/-- Serve framed checks or verify one request from standard input. -/
def main (args : List String) : IO UInt32 := do
  if args == ["--serve"] then return ← Probe.serve
  let some msg := String.fromUTF8? (← (← IO.getStdin).readBinToEnd) | return 1
  match Probe.check args msg with
  | .error _ => return 1
  | .ok nonce =>
    IO.println s!"ACCEPT {nonce}"
    return 0
