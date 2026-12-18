import Portable.Certification.Screen

/-! A CUDA proposal carries two binary64 endpoints and both binary32 casts.
Validate the enclosure even on a row that would go to exact refinement.
The ordinary VSC2 checker separately verifies the final words. -/
namespace Portable.Certification.Screen

def boundsOK (n : Int) (d : Nat) (t : Trace) (upper : Nat) : Bool :=
  let x := n.toNat * 2^776
  let l := units64 t.lo * d
  let h := units64 t.hi * d
  let b := d * 2^925
  decide (0 ≤ n ∧ 0 < d ∧ t.lo < 0x7ff0000000000000 ∧ t.hi < 0x7ff0000000000000 ∧
    l ≤ x ∧ x ≤ h) && cell l b t.word && cell h b upper

def Enclosed (n : Int) (d : Nat) (t : Trace) (upper : Nat) : Prop :=
  let l := units64 t.lo * d
  let h := units64 t.hi * d
  let b := d * 2^925
  let x := n.toNat * 2^776
  0 ≤ n ∧ 0 < d ∧ l ≤ x ∧ x ≤ h ∧ NearestEven l b t.word ∧ NearestEven h b upper ∧
  (t.word = upper → NearestEven x b t.word) ∧
  (t.word ≠ upper → ¬ ∃ k, NearestEven l b k ∧ NearestEven h b k)

set_option exponentiation.threshold 1000 in
theorem bounds_sound {n : Int} {d : Nat} {t : Trace} {upper : Nat}
    (ok : boundsOK n d t upper = true) : Enclosed n d t upper := by
  simp only [boundsOK, Bool.and_eq_true, decide_eq_true_eq] at ok
  obtain ⟨⟨⟨hn, hd, _, _, left, right⟩, lo⟩, hi⟩ := ok
  have pos := Nat.mul_pos hd (show 0 < 2^925 from Nat.pow_pos (by decide))
  have l := global_nearest pos lo
  have h := global_nearest pos hi
  refine ⟨hn, hd, left, right, l, h, ?_, ?_⟩
  · intro same
    subst upper
    exact global_nearest pos (cell_between left right lo hi)
  · rintro diff ⟨k, a, b⟩
    exact diff ((unique l a).trans (unique b h))

-- The source header and first three result columns use the VSC2 offsets.
-- The final column is the upper cast instead of a trusted retry flag.
def upperAt (a : ByteArray) (i : Nat) := u32 a (start a + 20 * rows a + 4 * i)

def proposalShape (a : ByteArray) : Prop :=
  a.size ≥ 16 ∧ u32 a 0 = 0x32435356 ∧ u32 a 4 ≤ 1 ∧
  0 < rows a ∧ 0 < width a ∧ a.size = start a + 24 * rows a

instance (a : ByteArray) : Decidable (proposalShape a) := by unfold proposalShape; infer_instance

def proposal (a : ByteArray) : Bool :=
  decide (proposalShape a) && (List.range (rows a)).all fun i =>
    (pairs a i).all (fun p => finite p.1 && finite p.2) &&
    boundsOK (numerator (dist a) (coordinates a i)) (divisor (dist a) (width a))
      (traceAt a i) (upperAt a i)

theorem proposal_sound {a : ByteArray} (ok : proposal a = true) :
    proposalShape a ∧ ∀ i < rows a,
    (∀ p ∈ pairs a i, finite p.1 = true ∧ finite p.2 = true) ∧
    Enclosed (numerator (dist a) (coordinates a i)) (divisor (dist a) (width a))
      (traceAt a i) (upperAt a i) := by
  simp only [proposal, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true, List.mem_range] at ok
  exact ⟨ok.1, fun i hi => ⟨(ok.2 i hi).1, bounds_sound (ok.2 i hi).2⟩⟩

end Portable.Certification.Screen
