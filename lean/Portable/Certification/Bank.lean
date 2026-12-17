import Portable.Certification.Reuse

/-! Authenticated openings. The trusted issuer commits to one leaf per complete
restart and label group. The verifier compares this tree with a partial opening. -/
namespace Portable.Certification.Bank

/-- The branches carry the two child digests in order. -/
inductive Message (A H : Type) where
  | data (a : A)
  | node (left right : H)

inductive Tree (A : Type) where
  | leaf (a : A)
  | pair (l r : Tree A)

inductive Opening (A H : Type) where
  | hidden (d : H)
  | reveal (a : A)
  | pair (l r : Opening A H)

variable {A H : Type} (hash : Message A H → H)

def input : Tree A → Message A H
  | .leaf a => .data a
  | .pair l r => .node (hash (input l)) (hash (input r))

def digest : Opening A H → H
  | .hidden d => d
  | .reveal a => hash (.data a)
  | .pair l r => hash (.node (digest l) (digest r))

def originals : Tree A → List (Message A H)
  | .leaf a => [.data a]
  | .pair l r => input hash (.pair l r) :: (originals l ++ originals r)

def supplied : Opening A H → List (Message A H)
  | .hidden _ => []
  | .reveal a => [.data a]
  | .pair l r => .node (digest hash l) (digest hash r) :: (supplied l ++ supplied r)

/-- Only compare the finite messages encountered in this verification.
No global injectivity assumption about a fixed-width hash. -/
def Separate (t : Tree A) (p : Opening A H) : Prop :=
  ∀ m ∈ originals hash t, ∀ n ∈ supplied hash p, hash m = hash n → m = n

def Agrees : Tree A → Opening A H → Prop
  | t, .hidden d => hash (input hash t) = d
  | .leaf a, .reveal b => a = b
  | .pair l r, .pair x y => Agrees l x ∧ Agrees r y
  | _, _ => False

/-- Equality at the root authenticates every revealed payload at its position. -/
theorem root_sound (t : Tree A) (p : Opening A H)
    (sep : Separate hash t p) (eq : hash (input hash t) = digest hash p) :
    Agrees hash t p := by
  induction p generalizing t with
  | hidden d => cases t <;> exact eq
  | reveal a =>
    have h := sep (input hash t) (by cases t <;> simp [originals,input])
      (.data a) (by simp [supplied]) eq
    cases t <;> simp_all only [input,Message.data.injEq,Agrees,reduceCtorEq]
  | pair x y ix iy =>
    have h := sep (input hash t) (by cases t <;> simp [originals,input])
      (.node (digest hash x) (digest hash y)) (by simp [supplied]) eq
    cases t with
    | leaf a => cases h
    | pair l r =>
      obtain ⟨hl,hr⟩ := Message.node.inj h
      constructor
      · apply ix l _ hl
        intro m hm n hn
        exact sep m (by simp [originals,hm]) n (by simp [supplied,hn])
      · apply iy r _ hr
        intro m hm n hn
        exact sep m (by simp [originals,hm]) n (by simp [supplied,hn])

/-- A mask identifies precisely the demanded leaves in an arbitrary binary tree. -/
inductive Mask where
  | leaf (needed : Bool)
  | pair (l r : Mask)

def active : Mask → Bool
  | .leaf b => b
  | .pair l r => active l || active r

def frontier : Mask → Nat
  | .leaf b => if b then 0 else 1
  | .pair l r => if active l || active r then frontier l + frontier r else 1

/-- Cost counts opaque subtree digests only. Unrequested leaves may never
be sent as plaintext. The receiver begins without cached child digests. -/
inductive Cut : Mask → Nat → Prop where
  | data : Cut (.leaf true) 0
  | skip (t) : active t = false → Cut t 1
  | join {l r i j} : Cut l i → Cut r j → Cut (.pair l r) (i+j)

theorem achievable (t : Mask) : Cut t (frontier t) := by
  induction t with
  | leaf b => cases b
              · exact Cut.skip _ rfl
              · exact Cut.data
  | pair l r a b =>
    simp only [frontier]
    split
    · exact Cut.join a b
    · apply Cut.skip
      simp_all [active]

theorem minimum (t : Mask) (n : Nat) (proof : Cut t n) : frontier t ≤ n := by
  induction proof with
  | data => exact Nat.le_refl 0
  | skip t h => cases t <;> simp_all [frontier,active]
  | @join l r i j _ _ il ir =>
    simp only [frontier]
    split
    · exact Nat.add_le_add il ir
    · rename_i h
      have off : active l = false := by simp_all
      have one : frontier l = 1 := by cases l <;> simp_all [frontier,active]
      omega

/-- Including the s selected leaves, the pruned tree has exactly s + f - 1
internal nodes. This counts binary digest combinations, excluding the outer pin. -/
def selected : Mask → Nat
  | .leaf b => if b then 1 else 0
  | .pair l r => selected l + selected r

def joins : Mask → Nat
  | .leaf _ => 0
  | .pair l r => if active l || active r then joins l + joins r + 1 else 0

theorem join_count (t : Mask) :
    joins t + 1 = selected t + frontier t := by
  have empty (x : Mask) (h : active x = false) : selected x = 0 := by
    induction x with
    | leaf b => simp_all [active,selected]
    | pair a b ha hb => simp_all [active,selected]
  induction t with
  | leaf b => cases b <;> rfl
  | pair l r a b =>
    by_cases h : (active l || active r) = true
    · simp [joins,selected,frontier,h]
      omega
    · have e := empty (.pair l r) (by simpa [active] using h)
      simp [joins,frontier,h,e]


open Projection

/-- The issuer buckets by restart and label before any requests are known. -/
def keyed (s : Source) (q : Selection) : List Member :=
  q.keys.flatMap fun k => members s ⟨q.restart, [k]⟩

private theorem regroup (ms : List Member) (unique : (ms.map Member.label).Nodup) :
    (ms.map Member.label).flatMap (fun k => ms.filter (fun x => x.label == k)) = ms := by
  induction ms with
  | nil => rfl
  | cons a xs ih =>
    simp only [List.map_cons, List.nodup_cons] at unique
    have head : xs.filter (fun x => x.label == a.label) = [] := by
      apply List.filter_eq_nil_iff.mpr
      intro x hx he
      exact unique.1 (List.mem_map.mpr ⟨x,hx,beq_iff_eq.mp he⟩)
    have tail : (xs.map Member.label).flatMap (fun k =>
        (a :: xs).filter (fun x => x.label == k)) = xs := by
      refine Eq.trans ?_ (ih unique.2)
      simp only [List.flatMap_def]
      apply congrArg List.flatten
      apply List.map_congr_left
      intro k hk
      have neq : a.label ≠ k := by
        intro e
        exact unique.1 (e.symm ▸ hk)
      simp [neq]
    rw [List.map_cons, List.flatMap_cons, tail]
    simp [head]

/-- A tensor returns all members of one label. Matrix keys are unique and
already in the order of the source scan by the authorization predicate. -/
theorem keyed_eq (s : Source) (q : Selection) (ok : Authorized s q) :
    keyed s q = members s q := by
  have h := ok.2
  split at h
  · obtain ⟨k,hk⟩ := List.length_eq_one_iff.mp h.1
    cases q with
    | mk r ks =>
      change ks = [k] at hk
      subst ks
      simp [keyed]
  · obtain ⟨_,unique,labels⟩ := h
    have group (k : Int) (hk : k ∈ q.keys) :
        members s ⟨q.restart, [k]⟩ = (members s q).filter (fun x => x.label == k) := by
      unfold members
      simp only [List.filter_map, List.filter_filter, Function.comp_def]
      congr 2
      funext p
      by_cases hp : p.1.1 = k <;> simp [hp,hk]
    have same := List.map_congr_left group
    unfold keyed
    rw [List.flatMap_def, same, ← List.flatMap_def, ← labels]
    exact regroup _ (by rwa [labels])

/-- Keyed lookup preserves the entire checked reply for every valid use list. -/
theorem keyed_accepted (s : Source) (qs : List Selection) (ok : Valid s qs) :
    accept s qs ⟨s.identity, s.axis, qs, qs.map (keyed s)⟩ = true := by
  have groups := List.map_congr_left (fun q h => keyed_eq s q (ok.2 q h))
  simp only [accept, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq, groups]
  exact ⟨ok,True.intro⟩

end Portable.Certification.Bank
