import Portable.Certification.DeviceBounds

/-- Check device enclosures before retry and final words before release. -/
def main (args : List String) : IO UInt32 := do
  let packet ← (← IO.getStdin).readBinToEnd
  if args == ["--proposal"] && Portable.Certification.Screen.proposal packet then
    IO.println "bounds"
    return 0
  if args.isEmpty && Portable.Certification.Screen.verify packet then
    IO.println "VSC2"
    return 0
  return 1
