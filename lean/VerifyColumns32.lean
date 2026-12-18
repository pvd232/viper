import Portable.Certification.ColumnAudit

/-- Accept exactly one complete audit packet from standard input. -/
def main : IO UInt32 := do
  let packet ← (← IO.getStdin).readBinToEnd
  if Portable.Certification.ColumnAudit.verifyColumns packet then
    IO.println "VCA1"
    return 0
  return 1
