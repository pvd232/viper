/-!
# One scale for both numerical paths

For each finite binary32 input, count signed steps of size 2^(-149).
The exact evaluator keeps the denominator. In cosine, the same factor
appears in the dot product and norm product, so it cancels.

The caller of `units32` must already have admitted a finite 32-bit word.
`Exact.decodeWord` makes that check for raw expression inputs.
-/

namespace Portable

/-- Recover the signed integer coefficient of a finite binary32 value. -/
def units32 (word : Nat) : Int :=
  let fraction := word % 2^23
  let exponent := (word / 2^23) % 256

  -- Subnormals have no implicit leading one. Normal values include it,
  -- then shift by the distance from the smallest normal exponent.
  let magnitude : Nat :=
    if exponent = 0 then
      fraction
    else
      (2^23 + fraction) * 2^(exponent - 1)

  if word < 2^31 then
    (magnitude : Int)
  else
    -(magnitude : Int)

namespace Exact

/-- Reject out-of-range words, infinities and NaNs before conversion. -/
def decodeWord (word : Nat) : Option Rat := do
  guard (word < 2^32)
  guard ((word / 2^23) % 256 ≠ 255)
  return Rat.divInt (units32 word) (2^149)

-- The two zero encodings denote one rational. The least positive
-- subnormal is one step, and the first normal is exactly 2^23 steps.
#guard decodeWord 0x80000000 == some 0
#guard decodeWord 0x00000001 == some (Rat.divInt 1 (2^149))
#guard decodeWord 0x00800000 == some (Rat.divInt 1 (2^126))
#guard decodeWord 0x3f800000 == some 1
#guard decodeWord 0xbf800000 == some (-1)

-- Infinity and NaN share the reserved exponent. A 33rd bit is invalid.
#guard (decodeWord 0x7f800000).isNone
#guard (decodeWord 0x7fc00000).isNone
#guard (decodeWord 0x7fc00001).isNone
#guard (decodeWord (2^32)).isNone

end Exact
end Portable