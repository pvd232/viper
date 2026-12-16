import Portable.Cosine
import FrameCodec

/-!
# Checking portable cosine against a source bank

This is the cosine entry point used by probe mode 5. For each key pair,
a positional witness selects the two rows. Acceptance ties both reported
outcomes to this pair. The arithmetic lives in Portable.Cosine.

The separate expression language starts in Portable.Expression. Its
general report verifier is in Portable.Output and has no probe mode yet.
-/

namespace Portable
open Profiles.ControlFit

/-- Bind the numeric check to both successful VIPER resolutions. -/
def certified (a : Bank) (left right : Nat) (word : Option Nat) : Prop :=
  ∃ x y i j, checker.hit a left x i = true ∧ checker.hit a right y j = true ∧
    check (prepare x.2) (prepare y.2) word = true

/-- The two hosts may use different resolvers, witnesses and arithmetic.
    The admitted table and ordered key pair are the same. -/
theorem certified_parity {a : Bank} {l r : Nat} {w v : Option Nat}
    (hw : certified a l r w) (hv : certified a l r v) : w = v := by
  obtain ⟨x, y, i, j, hx, hy, first⟩ := hw
  obtain ⟨s, t, m, n, hs, ht, second⟩ := hv
  have ex := Option.some.inj (checker.certified_outcome_unique
    (x := some x) (y := some s) hx hs)
  have ey := Option.some.inj (checker.certified_outcome_unique
    (x := some y) (y := some t) hy ht)
  subst s t
  exact parity _ _ _ _ first second

/-- Reuse needs a fresh comparison to this pair's original certified result.
    Equality of two independently proposed words alone supplies no certificate. -/
theorem reuse_iff {a : Bank} {l r : Nat} {first : Option Nat}
    (h : certified a l r first) (next : Option Nat) :
    next = first ↔ certified a l r next :=
  ⟨fun eq => eq.symm ▸ h, fun ok => certified_parity ok h⟩

open PackedFit (Reader Row readList readScope text u32 vector rowView)

/-- Row positions witness the two ordered keys from the plan. The parent
    checks that both worker observations have these bindings before packing. -/
structure Claim where
  left : Nat
  i : Nat
  right : Nat
  j : Nat
  measured : Option Nat
  verified : Option Nat

structure Frame where
  source : Wire.Scope
  ids : List String
  rows : List Row
  claims : List Claim

private def u64 (b : ByteArray) : Reader Nat := do
  let lo ← u32 b
  return lo + 2^32 * (← u32 b)

private def readClaim (b : ByteArray) : Reader Claim := do
  let l ← u32 b
  let i ← u32 b
  let r ← u32 b
  let j ← u32 b
  let flag ← u32 b
  let x ← u64 b
  let y ← u64 b
  if flag == 0 then return ⟨l, i, r, j, some x, some y⟩
  unless flag == 1 && x == 0 && y == 0 do throw "invalid undefined outcome"
  return ⟨l, i, r, j, none, none⟩

/-- The same packed source as resolution, followed by fixed-width claims. -/
def decode (b : ByteArray) : Reader (String × Frame) := do
  let nonce ← text b
  unless nonce.length == 32 && PackedFit.Codec.hex nonce do throw "nonce"
  unless (← text b) == "VIPER-COS-1" do throw "version"
  let src ← readScope b
  let ids ← readList b (text b)
  let width := ids.length
  let rows ← readList b (do return (← u32 b, ← vector b width))
  let claims ← readList b (readClaim b)
  unless (← get) == b.size do throw "trailing data"
  return (nonce, ⟨src,ids,rows,claims⟩)

private def agrees (rows : Array (Nat × Vector)) (c : Claim) : Bool :=
  match rows[c.i]?, rows[c.j]? with
  | some (l,x), some (r,y) =>
    decide (l = c.left ∧ r = c.right ∧ c.measured = c.verified) &&
      check x y c.measured
  | _, _ => false

/-- Keep the fork ahead of the second range, even with short-circuiting. -/
@[noinline] private def joinRanges (left : Task Bool) (right : Bool) : Bool :=
  left.get && right

/-- Check disjoint ranges against the same prepared rows, with a bounded task tree. -/
private def checkRanges (p : Claim → Bool) : Nat → List Claim → Bool
  | 0, xs => xs.all p
  | depth + 1, xs =>
    if xs.length < 32 then xs.all p else
      let n := xs.length / 2
      let left := Task.spawn fun _ => checkRanges p depth (xs.take n)
      let right := checkRanges p depth (xs.drop n)
      joinRanges left right

private theorem checkRanges_eq (p : Claim → Bool) (depth : Nat) (xs : List Claim) :
    checkRanges p depth xs = xs.all p := by
  induction depth generalizing xs with
  | zero => rfl
  | succ depth ih =>
    rw [checkRanges]
    split
    · rfl
    · simp only [joinRanges, Task.spawn, ih]
      rw [← List.all_append, List.take_append_drop]

/-- Admission includes every row. Convert each vector and norm only once. -/
def validate (f : Frame) : Bool :=
  decide (f.ids ≠ []) && PackedFit.distinctFrom ∅ f.ids && decide ("" ∉ f.ids) &&
    decide (f.rows ≠ []) && decide (f.rows.map Prod.fst).Nodup &&
    f.rows.all (PackedFit.validRow f.ids.length) && decide (f.claims ≠ []) &&
    checkRanges (agrees ((f.rows.map (rowView f.ids.length)).map
      (fun r => (r.1, prepare r.2))).toArray) 2 f.claims

def verify (b : ByteArray) : Option String :=
  match (decode b).run 0 with
  | .ok ((nonce,f),_) => if validate f then some nonce else none
  | .error _ => none

/-- Every occurrence is bound to the actual two original rows. The ordered
    claim check includes the exact binary64 word or the zero-norm outcome. -/
def Exact (a : Bank) (c : Claim) : Prop :=
  c.measured = c.verified ∧ ∃ xs ys,
    a.val.rows[c.i]? = some (c.left, xs) ∧ a.val.rows[c.j]? = some (c.right, ys) ∧
    check (prepare xs) (prepare ys) c.measured = true

theorem Exact.certifies {a : Bank} {c : Claim} (h : Exact a c) :
    certified a c.left c.right c.measured := by
  obtain ⟨_,x,y,hx,hy,ok⟩ := h
  exact ⟨(a.val.shared,x), (a.val.shared,y), c.i, c.j,
    decide_eq_true ⟨rfl,hx⟩, decide_eq_true ⟨rfl,hy⟩, ok⟩

private theorem exact_rows (a : Bank) (c : Claim)
    (ok : agrees (a.val.rows.map (fun r => (r.1, prepare r.2))).toArray c = true) :
    Exact a c := by
  simp only [agrees, List.getElem?_toArray, List.getElem?_map] at ok
  cases hx : a.val.rows[c.i]? with
  | none => simp [hx] at ok
  | some x =>
    cases hy : a.val.rows[c.j]? with
    | none => simp [hy,hx] at ok
    | some y =>
      simp only [hx,hy,Option.map_some,Bool.and_eq_true,decide_eq_true_eq] at ok
      obtain ⟨⟨l,r,eq⟩,yes⟩ := ok
      exact ⟨eq,x.2,y.2,by rw [hx,← l],by rw [hy,← r],yes⟩

/-- A successful decode identifies a bank and a nonempty sequence of
claims. Every claim must have a witness in this very bank. The runtime
still owns the link from these bytes to the authenticated artifact. -/
def Accepted (b : ByteArray) (nonce : String) : Prop :=
  ∃ f : Frame, ∃ off, (decode b).run 0 = .ok ((nonce, f), off) ∧
    ∃ a : Bank, admit f.ids (f.rows.map (rowView f.ids.length)) = some a ∧
      f.claims ≠ [] ∧ ∀ (i : Nat) c, f.claims[i]? = some c → Exact a c

theorem sound {b : ByteArray} {nonce : String} (ok : verify b = some nonce) :
    Accepted b nonce := by
  unfold verify at ok
  cases he : (decode b).run 0 with
  | error e => simp [he] at ok
  | ok pair =>
    obtain ⟨⟨n,f⟩,off⟩ := pair
    simp only [he] at ok
    split at ok
    · rename_i hv
      cases Option.some.inj ok
      simp only [validate, checkRanges_eq, Bool.and_eq_true, decide_eq_true_eq, PackedFit.distinctFrom_iff,
        PackedFit.valid_iff, List.all_eq_true, and_assoc] at hv
      obtain ⟨hn,hd,_,he',hr,hu,hv,hc,all⟩ := hv
      -- Reassemble the bank's admission proof from the frame checks.
      -- A successful numeric comparison alone would not justify its keys.
      have valid : Valid f.ids (f.rows.map (rowView f.ids.length)) := by
        refine ⟨hn,hd,he',by simpa using hr,?_⟩
        intro row mem
        obtain ⟨r,hm,rfl⟩ := List.mem_map.mp mem
        obtain ⟨hk,_,hf⟩ := hv r hm
        refine ⟨hk, by simp [rowView, PackedFit.words], ?_⟩
        intro w hw
        obtain ⟨i,hi,rfl⟩ := List.mem_map.mp hw
        exact hf i (List.mem_range.mp hi)
      let a : Bank := ⟨⟨f.ids, f.rows.map (rowView f.ids.length), by
        rw [List.map_map]; exact hu⟩, valid⟩
      refine ⟨f,off,he,a,(admit_iff ..).mpr ⟨valid,rfl,rfl⟩,hc,?_⟩
      exact fun i c h => exact_rows a c (all c (List.mem_iff_getElem?.mpr ⟨i,h⟩))
    · contradiction

end Portable
