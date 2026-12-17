import Portable.Certification.Screen

/-- Only a successful check emits the protocol token. No floating arithmetic. -/
def main : IO UInt32 := do
  let packet ← (← IO.getStdin).readBinToEnd
  if Portable.Certification.Screen.verify packet then
    IO.println "VSC2"
    return 0
  return 1
