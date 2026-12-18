import Portable.Certification.Projection
import Portable.Correctness

/-! Ordered uses, full-key interning and partial DAG evaluation.
    The caller supplies authorized source tables and role selections. -/
namespace Portable.Certification.Sharing

inductive Tree (K : Type) where
  | leaf (k : K)
  | unary (k : K) (x : Tree K)
  | binary (k : K) (x y : Tree K)
  deriving DecidableEq, Repr

variable {K V : Type}

abbrev Path := List Bool
abbrev Use (K : Type) := Path × K

def under (b : Bool) (u : Use K) : Use K := (b :: u.1,u.2)

def trace : Tree K → List (Use K)
  | .leaf k => [([],k)]
  | .unary k x => ([],k) :: (trace x).map (under false)
  | .binary k x y => ([],k) :: ((trace x).map (under false) ++ (trace y).map (under true))

def paths : Tree K → List Path
  | .leaf _ => [[]]
  | .unary _ x => [] :: (paths x).map (false :: ·)
  | .binary _ x y => [] :: ((paths x).map (false :: ·) ++ (paths y).map (true :: ·))

theorem path_order (x : Tree K) : (trace x).map Prod.fst = paths x := by
  induction x with
  | leaf => rfl
  | unary k x ih => simp [trace,paths,← ih,Function.comp_def,under]
  | binary k x y ih jh => simp [trace,paths,← ih,← jh,Function.comp_def,under]

theorem unique_paths (x : Tree K) : (paths x).Nodup := by
  have step (b : Bool) (ps : List Path) (h : ps.Nodup) :
      (ps.map (b :: ·)).Nodup := h.map (b :: ·) (by intro a c ne eq; exact ne (List.cons.inj eq).2)
  induction x with
  | leaf => simp [paths]
  | unary k x ih => simp [paths,step false _ ih]
  | binary k x y ih jh =>
    simp [paths,List.nodup_append,step false _ ih,step true _ jh]

def authenticate (check : Use K → Bool) (x : Tree K) :=
  if (trace x).all check then some (trace x) else none

theorem trace_iff (check : Use K → Bool) (x : Tree K) (us : List (Use K)) :
    authenticate check x = some us ↔ us = trace x ∧ us.map Prod.fst = paths x ∧
      (us.map Prod.fst).Nodup ∧ ∀ u ∈ us, check u = true := by
  unfold authenticate
  split
  · rename_i h
    constructor
    · intro e
      cases e
      exact ⟨rfl,path_order x,by rw [path_order]; exact unique_paths x,List.all_eq_true.mp h⟩
    · rintro ⟨rfl,_⟩
      rfl
  · rename_i h
    simp only [reduceCtorEq,false_iff]
    rintro ⟨rfl,_,_,good⟩
    exact h (List.all_eq_true.mpr good)

theorem bad_use (check : Use K → Bool) (x : Tree K) (u : Use K)
    (hu : u ∈ trace x) (bad : check u = false) : authenticate check x = none := by
  unfold authenticate
  split
  · rename_i h
    have := List.all_eq_true.mp h u hu
    simp_all
  · rfl

section Intern
variable [DecidableEq K]

/-- Each bucket is searched using full resolved equality even for a constant hash. -/
def bucket (hash : K → Nat) (xs : List K) (x : K) :=
  xs.filter fun y => decide (hash y = hash x)

def intern {S : Type} (hash : K → Nat) (xs : List K) (scope : S) (x : K) :=
  (scope, hash x, (bucket hash xs x).idxOf x)

theorem bucket_iff {S : Type} (hash : K → Nat) (xs : List K) (s t : S) (x y : K)
    (hx : x ∈ xs) (hy : y ∈ xs) :
    intern hash xs s x = intern hash xs t y ↔ s = t ∧ x = y := by
  constructor
  · intro e
    simp only [intern,Prod.mk.injEq] at e
    rcases e with ⟨hst,hhash,hidx⟩
    have ex : x ∈ bucket hash xs y := by simp [bucket,hx,hhash]
    have ey : y ∈ bucket hash xs y := by simp [bucket,hy]
    have hb : bucket hash xs x = bucket hash xs y := by simp [bucket,hhash]
    rw [hb] at hidx
    have a := List.getElem_idxOf (List.idxOf_lt_length_iff.mpr ex)
    have b := List.getElem_idxOf (List.idxOf_lt_length_iff.mpr ey)
    have e := congrArg (fun i => (bucket hash xs y)[i]?) hidx
    simp only [List.getElem?_eq_getElem (List.idxOf_lt_length_iff.mpr ex),
      List.getElem?_eq_getElem (List.idxOf_lt_length_iff.mpr ey),a,b,Option.some.injEq] at e
    exact ⟨hst,e⟩
  · rintro ⟨rfl,rfl⟩
    rfl

end Intern

/-- Undefined operands propagate, even under a zero multiplier. -/
structure Algebra (K V : Type) where
  leaf : K → Option V
  unary : K → V → Option V
  binary : K → V → V → Option V

def eval (a : Algebra K V) : Tree K → Option V
  | .leaf k => a.leaf k
  | .unary k x => (eval a x).bind (a.unary k)
  | .binary k x y => (eval a x).bind fun l => (eval a y).bind (a.binary k l)

inductive Instr (K : Type) where
  | leaf (k : K)
  | unary (k : K) (i : Nat)
  | binary (k : K) (i j : Nat)

/-- Only the current prefix is visible. Missing or forward edges reject. -/
def build (ts : List (Tree K)) : Instr K → Option (Tree K)
  | .leaf k => some (.leaf k)
  | .unary k i => ts[i]?.map (.unary k)
  | .binary k i j => ts[i]?.bind fun x => ts[j]?.map (.binary k x)

def step (a : Algebra K V) (vs : List (Option V)) : Instr K → Option (Option V)
  | .leaf k => some (a.leaf k)
  | .unary k i => vs[i]?.map fun x => x.bind (a.unary k)
  | .binary k i j => vs[i]?.bind fun x => vs[j]?.map fun y =>
      x.bind fun l => y.bind (a.binary k l)

theorem step_ok (a : Algebra K V) (ts : List (Tree K)) (n : Instr K) :
    step a (ts.map (eval a)) n = (build ts n).map (eval a) := by
  cases n with
  | leaf => rfl
  | unary k i => cases h : ts[i]? <;> simp [step,build,h,eval]
  | binary k i j => cases hi : ts[i]? <;> cases hj : ts[j]? <;> simp [step,build,hi,hj,eval]

def run {A : Type} (f : List A → Instr K → Option A) (acc : List A) :
    List (Instr K) → Option (List A)
  | [] => some acc
  | n :: ns => (f acc n).bind fun x => run f (acc ++ [x]) ns

theorem run_ok (a : Algebra K V) (code : List (Instr K)) (ts : List (Tree K)) :
    run (step a) (ts.map (eval a)) code = (run build ts code).map (List.map (eval a)) := by
  induction code generalizing ts with
  | nil => rfl
  | cons n ns ih =>
    rw [run,run,step_ok]
    cases h : build ts n with
    | none => rfl
    | some x => simpa using ih (ts ++ [x])

def gather {A : Type} (xs : List A) : List Nat → Option (List A)
  | [] => some []
  | i :: is => xs[i]?.bind fun x => (gather xs is).map (x :: ·)

theorem gather_ok {A B : Type} (f : A → B) (xs : List A) (ids : List Nat) :
    gather (xs.map f) ids = (gather xs ids).map (List.map f) := by
  induction ids with
  | nil => rfl
  | cons i is ih =>
    simp only [gather,List.getElem?_map,ih]
    cases xs[i]? <;> cases gather xs is <;> rfl

def decode (code : List (Instr K)) (ids : List Nat) :=
  (run build [] code).bind fun ts => gather ts ids

def execute (a : Algebra K V) (code : List (Instr K)) (ids : List Nat) :=
  (run (step a) [] code).bind fun vs => gather vs ids

theorem execution_eq (a : Algebra K V) (code : List (Instr K)) (ids : List Nat) :
    execute a code ids = (decode code ids).map (List.map (eval a)) := by
  unfold execute decode
  have h := run_ok a code []
  simp only [List.map_nil] at h
  rw [h]
  cases run build [] code with
  | none => rfl
  | some ts => exact gather_ok (eval a) ts ids

def check [DecidableEq K] (code : List (Instr K)) (ids : List Nat) (req : List (Tree K)) :=
  decide (decode code ids = some req)

theorem decode_iff [DecidableEq K] (a : Algebra K V)
    (code : List (Instr K)) (ids : List Nat) (req : List (Tree K)) :
    check code ids req = true ↔ decode code ids = some req ∧
      execute a code ids = some (req.map (eval a)) := by
  simp only [check,decide_eq_true_eq,execution_eq]
  exact ⟨fun h => ⟨h,by rw [h]; rfl⟩,And.left⟩


private def arithmetic : Algebra Nat Rat where
  leaf k := if k = 0 then none else some (k : Rat)
  unary k x := if k = 0 then none else some (x / (k : Rat))
  binary _ x y := some (x * y)

private def repeated : Tree Nat := .binary 3 (.leaf 2) (.leaf 2)

theorem graph_witnesses :
    authenticate (fun _ => true) repeated = some [([],3),([false],2),([true],2)] ∧
    authenticate (fun u => decide (u.1 ≠ [true])) repeated = none ∧
    intern (fun _ => 0) [2,3,2] 1 2 ≠ intern (fun _ => 0) [2,3,2] 1 3 ∧
    check [.leaf 2,.binary 3 0 0] [1] [repeated] = true ∧
    execute arithmetic [.leaf 2,.binary 3 0 0,.unary 3 1] [2,1,2] =
      some [some (4/3),some 4,some (4/3)] ∧
    execute arithmetic [.leaf 0,.binary 3 0 0] [1] = some [none] ∧
    execute arithmetic [.binary 3 0 0] [0] = none ∧
    execute arithmetic [.leaf 1] [1] = none := by
  decide +kernel

namespace P
open Portable.Certification.Projection

/-- The pin is the full canonical producer record, separate from the digest.
Each leaf retains its own role, selection and original member sequence. -/
structure Origin where
  pin : String
  selection : Selection
  group : List Member
  deriving DecidableEq

inductive Op where
  | input (axis : List String) (origin : Origin)
  | mean (axis : List String) (positions : List Nat) (origin : Origin)
  | vsub (axis : List String)
  | dot (axis : List String)
  | add | sub | scale (factor : Rat)
  deriving DecidableEq

structure Key where
  schema : Nat
  policy : String
  op : Op
  deriving DecidableEq

structure Address where
  owner : String
  workload : String
  authorization : String
  purpose : String
  execution : String
  call : Nat
  ordinal : Nat
  batch : String
  field : Nat
  name : String
  deriving DecidableEq

abbrev Label := Option String × Key
/-- None declares a vector. Some ps declares a collection, even for [0]. -/
abbrev Env := List (String × Option (List Nat) × String × Source × Selection)

def matchesSource (env : Env) (role : Option String) (axis : List String)
    (o : Origin) (positions : Option (List Nat)) : Bool :=
  match role.bind (fun n => env.lookup n) with
  | none => false
  | some (declared,pin,s,q) =>
    decide (declared = positions ∧ ValidSource s ∧ Authorized s q ∧ pin = o.pin ∧ q = o.selection ∧
      axis = s.axis ∧ o.group = members s q ∧ role ≠ some "") &&
      match positions with
      | none => o.group.length == 1
      | some ps => ps == List.range o.group.length

def bound (env : Env) (u : Use Label) : Bool :=
  let (role,k) := u.2
  k.schema == 1 && k.policy == "exact/binary64-nearest-even" &&
    match k.op with
    | .input a o => matchesSource env role a o none
    | .mean a ps o => matchesSource env role a o (some ps)
    | _ => role.isNone

theorem member_origin (env : Env) (role : Option String) (axis : List String)
    (o : Origin) (ps : Option (List Nat)) (h : matchesSource env role axis o ps = true) :
    ∃ pin s q, role.bind (fun n => env.lookup n) = some (ps,pin,s,q) ∧ ValidSource s ∧ Authorized s q ∧
      pin = o.pin ∧ q = o.selection ∧ axis = s.axis ∧ o.group = members s q ∧
      ∀ m ∈ o.group, m.restart = q.restart ∧ m.label ∈ q.keys ∧
        (s.labels[m.restart]?.getD [])[m.column]? = some m.label ∧
        (s.words[m.restart]?.getD [])[m.column]? = some m.words := by
  unfold matchesSource at h
  split at h
  · contradiction
  · rename_i declared pin s q he
    simp only [Bool.and_eq_true, decide_eq_true_eq] at h
    obtain ⟨⟨rfl,valid,auth,hp,hq,ha,hg,_⟩,_⟩ := h
    exact ⟨pin,s,q,he,valid,auth,hp,hq,ha,hg,fun m hm =>
      original_index s q m (hg ▸ hm)⟩

end P
open P

def erase : Tree Label → Tree Key
  | .leaf k => .leaf k.2
  | .unary k x => .unary k.2 (erase x)
  | .binary k x y => .binary k.2 (erase x) (erase y)

/-- A missing role has no environment entry, even if another role has equal bits. -/
theorem uses_preserved (env : Env) (x : Tree Label) (us : List (Use Label)) :
    authenticate (bound env) x = some us ↔ us = trace x ∧
      us.map Prod.fst = paths x ∧ (us.map Prod.fst).Nodup ∧
      ∀ u ∈ us, bound env u = true :=
  trace_iff _ _ _

def scope (a : Address) := (a.owner,a.workload,a.authorization,a.purpose,a.execution)

abbrev Fields := List (Address × Tree Label)
abbrev Roots := List (Address × Nat)
abbrev Record := Address × Use Label
abbrev Envs := Nat → Env

def records (fs : Fields) : List Record :=
  fs.flatMap fun f => (trace f.2).map (f.1, ·)

/-- All fields in the same call share one ordered declaration list. -/
def ordered (env : Envs) (fs : Fields) (i : Nat) : Bool :=
  let names := (env i).map Prod.fst
  let required := (records fs).filterMap fun r =>
    if r.1.call = i then r.2.2.1 else none
  decide (names.Nodup ∧ names = required.eraseDups)

def typed : Tree Label → Shape → Bool
  | .leaf (some _,⟨_,_,.input a _⟩), .vector b
  | .leaf (some _,⟨_,_,.mean a _ _⟩), .vector b => decide (a = b)
  | .unary (none,⟨_,_,.scale _⟩) x, .scalar => typed x .scalar
  | .binary (none,⟨_,_,.add⟩) x y, .scalar
  | .binary (none,⟨_,_,.sub⟩) x y, .scalar => typed x .scalar && typed y .scalar
  | .binary (none,⟨_,_,.dot a⟩) x y, .scalar => typed x (.vector a) && typed y (.vector a)
  | .binary (none,⟨_,_,.vsub a⟩) x y, .vector b =>
      decide (a = b) && typed x (.vector a) && typed y (.vector a)
  | _, _ => false

/-- Positions distinguish uses. Names must still be unique within each call. -/
def distinctNames (fs : Fields) : Prop :=
  (fs.map fun f => (f.1.call, f.1.name)).Nodup

instance (fs : Fields) : Decidable (distinctNames fs) := by
  unfold distinctNames
  infer_instance

/-- Within a worker scope, each call has one ordinal and each ordinal identifies one call. -/
def ordinalsAgree (fs : Fields) : Prop :=
  ∀ a ∈ fs, ∀ b ∈ fs, scope a.1 = scope b.1 →
    (a.1.call = b.1.call ↔ a.1.ordinal = b.1.ordinal)

instance (fs : Fields) : Decidable (ordinalsAgree fs) := by
  unfold ordinalsAgree
  infer_instance

def ready (env : Envs) (fs : Fields) : Bool :=
  fs.all (fun f => ordered env fs f.1.call) &&
    (records fs).all (fun r => bound (env r.1.call) r.2) &&
    decide (ordinalsAgree fs ∧ distinctNames fs) && fs.all (fun f => typed f.2 .scalar)

/-- The label at each path is replaced by the full subtree rooted there. -/
def annotate (x : Tree Label) : Tree (Tree Label) :=
  match x with
  | .leaf _ => .leaf x
  | .unary _ a => .unary x (annotate a)
  | .binary _ a b => .binary x (annotate a) (annotate b)

def headLabel : Tree Label → Label
  | .leaf k | .unary k _ | .binary k _ _ => k

theorem annotated_trace (x : Tree Label) :
    (trace (annotate x)).map (fun u => (u.1, headLabel u.2)) = trace x := by
  induction x with
  | leaf => rfl
  | unary k x ih =>
    simp [annotate,trace,headLabel,← ih,Function.comp_def,under]
  | binary k x y ih jh =>
    simp [annotate,trace,headLabel,← ih,← jh,Function.comp_def,under]

abbrev Occ := Address × Use (Tree Label)

def occurrences (fs : Fields) : List Occ :=
  fs.flatMap fun f => (trace (annotate f.2)).map (f.1, ·)

theorem occurrence_order (fs : Fields) :
    (occurrences fs).map (fun r => (r.1,r.2.1,headLabel r.2.2)) = records fs := by
  induction fs with
  | nil => rfl
  | cons f fs ih =>
    simp only [occurrences,records,List.flatMap_cons,List.map_append] at *
    rw [ih,← annotated_trace f.2]
    simp [Function.comp_def]

def table (fs : Fields) :=
  ((occurrences fs).map fun r => erase r.2.2).eraseDups

def assign (hash : Tree Key → Nat) (fs : Fields) (r : Occ) :=
  intern hash (table fs) (scope r.1) (erase r.2.2)

def discover (hash : Tree Key → Nat) (env : Envs) (fs : Fields) :=
  if ready env fs then
    some ((occurrences fs).map fun r => (r,assign hash fs r))
  else none

theorem discovery_complete (hash : Tree Key → Nat) (env : Envs) (fs : Fields) :
    (discover hash env fs).map (List.map Prod.fst) =
      if ready env fs then some (occurrences fs) else none := by
  unfold discover
  split <;> simp [Function.comp_def]

theorem table_exact (fs : Fields) (t : Tree Key) :
    t ∈ table fs ↔ ∃ r ∈ occurrences fs, erase r.2.2 = t := by
  simp [table]

/-- No caller-supplied key inventory. Both occurrences must actually be emitted. -/
theorem interning_iff (hash : Tree Key → Nat) (env : Envs) (fs : Fields) (x y : Occ) :
    (∃ out i, discover hash env fs = some out ∧ (x,i) ∈ out ∧ (y,i) ∈ out) ↔
      (∀ f ∈ fs, ordered env fs f.1.call = true) ∧
      (∀ r ∈ records fs, bound (env r.1.call) r.2 = true) ∧
      ordinalsAgree fs ∧ distinctNames fs ∧ (∀ f ∈ fs, typed f.2 .scalar = true) ∧
        x ∈ occurrences fs ∧ y ∈ occurrences fs ∧
      scope x.1 = scope y.1 ∧ erase x.2.2 = erase y.2.2 := by
  have ok : ready env fs = true ↔
      (∀ f ∈ fs, ordered env fs f.1.call = true) ∧
      (∀ r ∈ records fs, bound (env r.1.call) r.2 = true) ∧
      ordinalsAgree fs ∧ distinctNames fs ∧ (∀ f ∈ fs, typed f.2 .scalar = true) := by
    simp only [ready, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq, and_assoc]
  have eq (hx : x ∈ occurrences fs) (hy : y ∈ occurrences fs) :
      assign hash fs x = assign hash fs y ↔
      scope x.1 = scope y.1 ∧ erase x.2.2 = erase y.2.2 :=
    bucket_iff _ _ _ _ _ _ ((table_exact _ _).mpr ⟨x,hx,rfl⟩)
      ((table_exact _ _).mpr ⟨y,hy,rfl⟩)
  unfold discover
  split
  · rename_i good
    obtain ⟨ord,auth,ids,nd,ty⟩ := ok.mp good
    constructor
    · rintro ⟨out,i,e,hx,hy⟩
      cases e
      obtain ⟨a,ha,ea⟩ := List.mem_map.mp hx
      obtain ⟨b,hb,eb⟩ := List.mem_map.mp hy
      cases ea
      obtain ⟨rfl,he⟩ := Prod.mk.inj eb
      exact ⟨ord,auth,ids,nd,ty,ha,hb,(eq ha hb).mp he.symm⟩
    · rintro ⟨_,_,_,_,_,hx,hy,h⟩
      exact ⟨_,_,rfl,List.mem_map.mpr ⟨x,hx,rfl⟩,
        List.mem_map.mpr ⟨y,hy,Prod.ext rfl ((eq hx hy).mpr h).symm⟩⟩
  · rename_i bad
    exact ⟨by simp,fun h => False.elim (bad (ok.mpr ⟨h.1,h.2.1,h.2.2.1,h.2.2.2.1,h.2.2.2.2.1⟩))⟩

/-- Two uses in one call cannot assign different kinds to one name.
This includes conflicts between different fields and either traversal order. -/
theorem conflicting_declarations (hash : Tree Key → Nat) (env : Envs) (fs : Fields)
    (a b : Address) (p q : Path) (n : String) (ax ay : List String)
    (o v : Origin) (ps : List Nat) (sameCall : a.call = b.call)
    (hx : (a,p,some n,⟨1,"exact/binary64-nearest-even",.input ax o⟩) ∈ records fs)
    (hy : (b,q,some n,⟨1,"exact/binary64-nearest-even",.mean ay ps v⟩) ∈ records fs) :
    discover hash env fs = none := by
  unfold discover
  split
  · rename_i h
    simp only [ready, Bool.and_eq_true, List.all_eq_true] at h
    have all := h.1.1.2
    have x := all _ hx
    have y := all _ hy
    change bound (env a.call) _ = true at x
    rw [sameCall] at x
    simp only [bound, Bool.and_eq_true] at x y
    obtain ⟨_,_,_,h₁,_⟩ := member_origin _ _ _ _ _ x.2
    obtain ⟨_,_,_,h₂,_⟩ := member_origin _ _ _ _ _ y.2
    rw [h₁] at h₂
    cases h₂
  · rfl

/-- Follow a recorded path through the actual serialized child indices. -/
def follow (code : List (Instr K)) (i : Nat) : Path → Option Nat
  | [] => if i < code.length then some i else none
  | b :: rest => do
    let n ← code[i]?
    match n with
    | .leaf _ => none
    | .unary _ j => if b then none else follow code j rest
    | .binary _ j k => follow code (if b then k else j) rest

def references (code : List (Instr Key)) (roots : Roots) (fs : Fields) :=
  (roots.zip fs).flatMap fun (r,f) => (paths f.2).map (follow code r.2)

/-- Each instruction must be reached, and each expanded ordered key has one slot. -/
def classes (code : List (Instr Key)) (links : List Nat) : Bool :=
  (List.range code.length).all (links.contains ·) &&
    match run build [] code with
    | none => false
    | some ts => decide ts.Nodup


/-- Consume roles from the original preorder. No role comes from the shared node. -/
def restore : Tree Key → List (Option String) → Option (Tree Label × List (Option String))
  | _, [] => none
  | .leaf k, r :: rs => some (.leaf (r,k),rs)
  | .unary k x, r :: rs => do
    let (a,rest) ← restore x rs
    return (.unary (r,k) a,rest)
  | .binary k x y, r :: rs => do
    let (a,rest) ← restore x rs
    let (b,last) ← restore y rest
    return (.binary (r,k) a b,last)

def roles (x : Tree Label) := (trace x).map fun u => u.2.1

theorem restore_roles (x : Tree Label) (tail : List (Option String)) :
    restore (erase x) (roles x ++ tail) = some (x,tail) := by
  induction x generalizing tail with
  | leaf k => rfl
  | unary k x ih => simp [roles,trace,erase,restore,under,Function.comp_def] at ih ⊢; rw [ih]; rfl
  | binary k x y ih jh =>
    simp [roles,trace,erase,restore,under,Function.comp_def] at ih jh ⊢
    rw [ih]
    simp [jh]

def restoreAll : List (Tree Key) → List (Option String) → Option (List (Tree Label))
  | [], rs => if rs.isEmpty then some [] else none
  | t :: ts, rs => do
    let (x,rest) ← restore t rs
    return x :: (← restoreAll ts rest)

theorem restore_fields (fs : Fields) :
    restoreAll (fs.map fun f => erase f.2) ((records fs).map fun r => r.2.2.1) =
      some (fs.map Prod.snd) := by
  induction fs with
  | nil => rfl
  | cons f fs ih =>
    have h : (records (f :: fs)).map (fun r => r.2.2.1) =
        roles f.2 ++ (records fs).map (fun r => r.2.2.1) := by
      simp [records,roles,Function.comp_def]
    rw [h,List.map_cons,restoreAll,restore_roles]
    simp [ih]

def reconstruct (code : List (Instr Key)) (roots : Roots) (us : List Record) :=
  (decode code (roots.map Prod.snd)).bind fun ts =>
    restoreAll ts (us.map fun r => r.2.2.1)


def key (op : Op) : Key := ⟨1,"exact/binary64-nearest-even",op⟩

/-- Lower all seven typed constructors without simplifying any operation. -/
def lower (origin : String → Origin) : {s : Shape} → Expr s → Tree Label
  | _, .input n a => .leaf (some n,key (.input a (origin n)))
  | _, .mean n a ps => .leaf (some n,key (.mean a ps (origin n)))
  | _, .vsub (axis := a) x y => .binary (none,key (.vsub a)) (lower origin x) (lower origin y)
  | _, .dot (axis := a) x y => .binary (none,key (.dot a)) (lower origin x) (lower origin y)
  | _, .add x y => .binary (none,key .add) (lower origin x) (lower origin y)
  | _, .sub x y => .binary (none,key .sub) (lower origin x) (lower origin y)
  | _, .scale k x => .unary (none,key (.scale k)) (lower origin x)


open Portable.Exact

/-- Decode every original word before taking a mean, including repeated rows. -/
def vectorAt (axis : List String) (m : Projection.Member) : Option (Coords axis.length) := do
  let xs ← m.words.mapM decodeWord
  if h : xs.size = axis.length then some ⟨xs,h⟩ else none

def single (axis : List String) (o : Origin) : Option (Coords axis.length) :=
  match o.group with
  | [m] => vectorAt axis m
  | _ => none

def average (axis : List String) (ps : List Nat) (o : Origin) :
    Option (Coords axis.length) := do
  let ms ← o.group.zipIdx.mapM fun (m,i) => do
    return (⟨i, ← vectorAt axis m⟩ : Collection.Member axis)
  meanSpec ps ms

inductive Answer where
  | vector (axis : List String) (v : Coords axis.length)
  | scalar (v : Rat)

def pack : (s : Shape) → Value s → Answer
  | .scalar => .scalar
  | .vector a => .vector a

def asVector (a : List String) : Answer → Option (Coords a.length)
  | .vector b v => if h : b = a then some (h ▸ v) else none
  | _ => none

def exactOps : Algebra Key Answer where
  leaf k := match k.op with
    | .input a o => (single a o).map (.vector a)
    | .mean a ps o => (average a ps o).map (.vector a)
    | _ => none
  unary k v := match k.op,v with
    | .scale q,.scalar x => some (.scalar (q*x))
    | _,_ => none
  binary k u v := match k.op,u,v with
    | .add,.scalar x,.scalar y => some (.scalar (x+y))
    | .sub,.scalar x,.scalar y => some (.scalar (x-y))
    | .dot a,x,y => do return .scalar (dotSpec (← asVector a x) (← asVector a y))
    | .vsub a,x,y => do return .vector a (subSpec (← asVector a x) (← asVector a y))
    | _,_,_ => none

/-- Direct interpretation of projected expressions, without graph IDs. -/
def meaning (o : String → Origin) : {s : Shape} → Expr s → Option (Value s)
  | _, .input n a => single a (o n)
  | _, .mean n a ps => average a ps (o n)
  | _, .vsub x y => both subSpec (meaning o x) (meaning o y)
  | _, .dot x y => both dotSpec (meaning o x) (meaning o y)
  | _, .add x y => both (· + ·) (meaning o x) (meaning o y)
  | _, .sub x y => both (· - ·) (meaning o x) (meaning o y)
  | _, .scale q x => (meaning o x).map (q * ·)

theorem lower_exact (o : String → Origin) {s : Shape} (x : Expr s) :
    eval exactOps (erase (lower o x)) = (meaning o x).map (pack s) := by
  induction x with
  | input | mean => rfl
  | scale q x ih =>
    rw [lower,erase,eval,ih,meaning]
    cases meaning o x <;> rfl
  | vsub x y ih jh | dot x y ih jh | add x y ih jh | sub x y ih jh =>
    rw [lower,erase,eval,ih,jh,meaning]
    cases meaning o x <;> cases meaning o y <;> simp [both,exactOps,key,pack,asVector]

/-- No prefix survives an undefined field. -/
def results (a : Algebra Key V) (code : List (Instr Key)) (ids : List Nat) :=
  (execute a code ids).bind (List.mapM id)

theorem complete_results (a : Algebra Key V) (code : List (Instr Key)) (ids : List Nat)
    (ts : List (Tree Key)) (h : check code ids ts = true) :
    results a code ids = ts.mapM (eval a) := by
  obtain ⟨_,e⟩ := (decode_iff a _ _ _).mp h
  rw [results,e]
  simp

/-- Structural typing is independent of the graph, environment and evaluator.
The source check separately authenticates schema, policy, positions and origins. -/
inductive HasShape : Tree Label → Shape → Prop where
  | input : HasShape (.leaf (some n,⟨v,p,.input a o⟩)) (.vector a)
  | mean : HasShape (.leaf (some n,⟨v,p,.mean a ps o⟩)) (.vector a)
  | scale : HasShape x .scalar → HasShape (.unary (none,⟨v,p,.scale q⟩) x) .scalar
  | add : HasShape x .scalar → HasShape y .scalar →
      HasShape (.binary (none,⟨v,p,.add⟩) x y) .scalar
  | sub : HasShape x .scalar → HasShape y .scalar →
      HasShape (.binary (none,⟨v,p,.sub⟩) x y) .scalar
  | dot : HasShape x (.vector a) → HasShape y (.vector a) →
      HasShape (.binary (none,⟨v,p,.dot a⟩) x y) .scalar
  | vsub : HasShape x (.vector a) → HasShape y (.vector a) →
      HasShape (.binary (none,⟨v,p,.vsub a⟩) x y) (.vector a)

theorem typed_iff (x : Tree Label) (s : Shape) : typed x s = true ↔ HasShape x s := by
  constructor
  · induction x generalizing s with
    | leaf k =>
      obtain ⟨r,v,p,op⟩ := k
      cases r <;> cases op <;> cases s <;> simp [typed] <;>
        rintro rfl <;> constructor
    | unary k x ih =>
      obtain ⟨r,v,p,op⟩ := k
      cases r <;> cases op <;> cases s <;> simp [typed] <;>
        exact fun h => .scale (ih _ h)
    | binary k x y ih jh =>
      obtain ⟨r,v,p,op⟩ := k
      cases r <;> cases op <;> cases s <;> simp [typed]
      · rintro rfl h g
        exact .vsub (ih _ h) (jh _ g)
      · exact fun h g => .dot (ih _ h) (jh _ g)
      · exact fun h g => .add (ih _ h) (jh _ g)
      · exact fun h g => .sub (ih _ h) (jh _ g)
  · intro h
    induction h <;> simp_all [typed]

theorem lower_typed (o : String → Origin) {s : Shape} (x : Expr s) :
    HasShape (lower o x) s := by
  induction x <;> simp only [lower,key] <;> constructor <;> assumption

def audit (env : Envs) (fs : Fields) (code : List (Instr Key))
    (roots : Roots) (us : List Record) (links : List Nat) : Bool :=
  !fs.isEmpty && decide (fs.map Prod.fst).Nodup &&
  decide ((fs.map fun f => scope f.1).Pairwise Eq) &&
  ready env fs &&
  decide (us = records fs) && decide (roots.map Prod.fst = fs.map Prod.fst) &&
  decide (references code roots fs = links.map some) &&
  classes code links && check code (roots.map Prod.snd) (fs.map fun f => erase f.2)

/-- Conflicting call IDs prevent both initial interning and replay of any supplied graph. -/
theorem ordinal_conflict (hash : Tree Key → Nat) (env : Envs) (fs : Fields)
    (code : List (Instr Key)) (roots : Roots) (us : List Record) (links : List Nat)
    (bad : ¬ ordinalsAgree fs) :
    discover hash env fs = none ∧ audit env fs code roots us links = false := by
  have reject : ready env fs = false := by simp [ready, bad]
  simp [discover, audit, reject]

theorem classes_iff (code : List (Instr Key)) (links : List Nat) :
    classes code links = true ↔ (∀ i < code.length, i ∈ links) ∧
      ∃ ts, run build [] code = some ts ∧ ts.Nodup := by
  unfold classes
  cases run build [] code <;> simp [List.all_eq_true]

theorem expansion_preserves_request {V : Type} (a : Algebra Key V)
    (env : Envs) (fs : Fields) (code : List (Instr Key))
    (roots : Roots) (us : List Record) (links : List Nat) :
    audit env fs code roots us links = true ↔
      fs ≠ [] ∧ (fs.map Prod.fst).Nodup ∧
      (fs.map fun f => scope f.1).Pairwise Eq ∧
      (∀ f ∈ fs, ordered env fs f.1.call = true) ∧
      (∀ r ∈ records fs, bound (env r.1.call) r.2 = true) ∧
      ordinalsAgree fs ∧ distinctNames fs ∧ (∀ f ∈ fs, HasShape f.2 .scalar) ∧
      us = records fs ∧ roots.map Prod.fst = fs.map Prod.fst ∧
      references code roots fs = links.map some ∧
      (∀ i < code.length, i ∈ links) ∧
      (∃ ts, run build [] code = some ts ∧ ts.Nodup) ∧
      decode code (roots.map Prod.snd) = some (fs.map fun f => erase f.2) ∧
      reconstruct code roots us = some (fs.map Prod.snd) ∧
      execute a code (roots.map Prod.snd) =
        some (fs.map fun f => eval a (erase f.2)) := by
  simp only [audit, ready, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true, classes_iff, typed_iff,
    decode_iff a, and_assoc, List.map_map, Function.comp_def, Bool.not_eq_true',
    List.isEmpty_eq_false_iff]
  constructor
  · rintro ⟨ne,nd,sc,ord,ok,ids,names,ty,rfl,ra,ref,cov,uniq,dec,ev⟩
    refine ⟨ne,nd,sc,ord,ok,ids,names,ty,rfl,ra,ref,cov,uniq,dec,?_,ev⟩
    rw [reconstruct,dec]
    exact restore_fields fs
  · rintro ⟨ne,nd,sc,ord,ok,ids,names,ty,u,ra,ref,cov,uniq,dec,_,ev⟩
    exact ⟨ne,nd,sc,ord,ok,ids,names,ty,u,ra,ref,cov,uniq,dec,ev⟩


/-- The serialized IDs need not be the bucket offsets. The same equivalence
holds for any accepted numbering of the expanded table. -/
theorem index_iff (code : List (Instr Key)) (links : List Nat)
    (h : classes code links = true) (ts : List (Tree Key))
    (ht : run build [] code = some ts) (i j : Nat) (x y : Tree Key)
    (hi : ts[i]? = some x) (hj : ts[j]? = some y) :
    i = j ↔ x = y := by
  obtain ⟨_,_,he,nd⟩ := (classes_iff _ _).mp h
  rw [ht] at he
  cases he
  obtain ⟨a,rfl⟩ := List.getElem?_eq_some_iff.mp hi
  obtain ⟨b,rfl⟩ := List.getElem?_eq_some_iff.mp hj
  have diff := List.pairwise_iff_getElem.mp nd
  constructor
  · rintro rfl; rfl
  · intro eq
    rcases Nat.lt_trichotomy i j with lt | eq' | gt
    · exact False.elim (diff i j a b lt eq)
    · exact eq'
    · exact False.elim (diff j i b a gt eq.symm)

private def sampleSource : Projection.Source :=
  ⟨"id",false,["x"],2,[[4,9]],[[#[0],#[0]]]⟩
private def sampleEnv : Env := [("a",some [0],"pin",sampleSource,⟨0,[4]⟩),
    ("b",some [0],"pin",sampleSource,⟨0,[4]⟩)]
private def sampleOrigin : Origin := ⟨"pin",⟨0,[4]⟩,[⟨0,0,4,#[0]⟩]⟩
private def sampleLeaf := key (.mean ["x"] [0] sampleOrigin)
private def sampleDot := key (.dot ["x"])
private def addr : Address := ⟨"o","w","grant","p","id",0,9,"b",0,"d"⟩
private def sampleTree := lower (fun _ => sampleOrigin)
  (.dot (.mean "a" ["x"] [0]) (.mean "b" ["x"] [0]))
private def sampleCode : List (Instr Key) := [.leaf sampleLeaf,.binary sampleDot 0 0]
private def sampleFields : Fields := [(addr,sampleTree)]
private def sampleCheck := audit (fun _ => sampleEnv) sampleFields

set_option maxRecDepth 8192 in
set_option maxHeartbeats 4000000 in
theorem field_witnesses :
    let env := fun _ : Nat => sampleEnv
    let hash := fun _ : Tree Key => 0
    let fields := fun a : Address => [(addr,sampleTree),(a,sampleTree)]
    let accepted := fun a : Address =>
      audit env (fields a) sampleCode [(addr,1),(a,1)] (records (fields a)) [1,0,0,1,0,0]
    let dup := { addr with field := 1 }
    let other := { addr with call := 1, ordinal := 10 }
    let collision := { addr with call := 1, batch := "B" }
    let split := { dup with name := "second", ordinal := 10 }
    discover hash env (fields collision) = none ∧ accepted collision = false ∧
    discover hash env (fields split) = none ∧ accepted split = false ∧
    discover hash env (fields dup) = none ∧ accepted dup = false ∧
    (discover hash env (fields other)).isSome = true ∧ accepted other = true ∧
    accepted { dup with name := "second" } = true ∧
    discover hash (fun _ => []) [(addr,.leaf (none,key .add))] = none := by
  decide +kernel

set_option maxRecDepth 8192 in
set_option maxHeartbeats 4000000 in
theorem audit_witnesses :
    let us := records sampleFields
    let roots := [(addr,1)]
    sampleCheck sampleCode roots us [1,0,0] = true ∧
    sampleCheck sampleCode roots us [1,0] = false ∧
    sampleCheck sampleCode roots us [1,0,1] = false ∧
    sampleCheck sampleCode roots us.reverse [1,0,0] = false ∧
    sampleCheck sampleCode (roots ++ roots) us [1,0,0] = false ∧
    sampleCheck (sampleCode ++ [.leaf sampleLeaf]) roots us [1,0,0] = false ∧
    sampleCheck [.leaf sampleLeaf,.binary sampleDot 0 1] roots us [1,0,0] = false ∧
    audit (fun _ => sampleEnv.take 1)
      sampleFields sampleCode roots us [1,0,0] = false ∧
    matchesSource sampleEnv (some "a") ["x"]
      { sampleOrigin with group := [⟨0,1,9,#[0]⟩] } (some [0]) = false ∧
    (results exactOps sampleCode [1]).bind (List.mapM fun v => match v with
      | .scalar q => some q | _ => none) = some [0] := by
  decide +kernel

private def mixed : Fields := [(addr,lower (fun _ => sampleOrigin)
  (.dot (.input "a" ["x"]) (.mean "a" ["x"] [0])))]

set_option maxRecDepth 8192 in
set_option maxHeartbeats 4000000 in
theorem discovery_witnesses :
    let hash := fun _ : Tree Key => 0
    let meanEnv := fun _ : Nat => sampleEnv.take 1
    let inputEnv : Envs := fun _ => [("a",none,"pin",sampleSource,⟨0,[4]⟩)]
    let code := [Instr.leaf (key (.input ["x"] sampleOrigin)),.leaf sampleLeaf,
      .binary sampleDot 0 1]
    let roots := [(addr,2)]
    discover hash meanEnv mixed = none ∧ discover hash inputEnv mixed = none ∧
    audit meanEnv mixed code roots (records mixed) [2,0,1] = false ∧
    audit inputEnv mixed code roots (records mixed) [2,0,1] = false ∧
    discover hash (fun _ => sampleEnv.reverse) sampleFields = none ∧
    discover hash (fun _ => sampleEnv ++ sampleEnv) sampleFields = none ∧
    (discover hash (fun _ => sampleEnv) sampleFields).map
      (List.map fun item => item.2.2.2) = some [0,1,1] := by
  decide +kernel

/- Even matching code, uses and links cannot legitimize an ill-typed field. -/
set_option maxRecDepth 8192 in
set_option maxHeartbeats 4000000 in
theorem malformed_witnesses :
    let bad : Fields := [(addr,.leaf (none,key .add))]
    let leaf := Tree.leaf (some "a",sampleLeaf)
    let wrong := key (.dot ["y"])
    let checkRoot := fun (t : Tree Label) (k : Key) =>
      audit (fun _ => sampleEnv.take 1) [(addr,t)] [.leaf sampleLeaf,.binary k 0 0]
        [(addr,1)] (records [(addr,t)]) [1,0,0]
    audit (fun _ => []) bad [.leaf (key .add)] [(addr,0)] (records bad) [0] = false ∧
    results exactOps [.leaf (key .add)] [0] = none ∧
    audit (fun _ => sampleEnv.take 1) [(addr,leaf)] [.leaf sampleLeaf] [(addr,0)]
      (records [(addr,leaf)]) [0] = false ∧
    checkRoot (.binary (none,sampleDot) leaf leaf) sampleDot = true ∧
    checkRoot (.binary (none,wrong) leaf leaf) wrong = false ∧
    checkRoot (.binary (none,key .add) leaf leaf) (key .add) = false ∧
    checkRoot (.binary (none,key (.scale 2)) leaf leaf) (key (.scale 2)) = false ∧
    checkRoot (.binary (some "a",sampleDot) leaf leaf) sampleDot = false ∧
    matchesSource [("",some [0],"pin",sampleSource,⟨0,[4]⟩)] (some "") ["x"]
      sampleOrigin (some [0]) = false ∧
    typed (.leaf (none,sampleLeaf)) (.vector ["x"]) = false ∧
    typed (.unary (none,key (.scale 2)) leaf) .scalar = false ∧
    typed (.unary (none,key .sub) sampleTree) .scalar = false ∧
    typed (.binary (none,sampleDot) sampleTree sampleTree) .scalar = false := by
  decide +kernel

/-- One authenticated source and its decoded reply in original call order.
The caller supplies the pin and the ordered roles independently of the reply. -/
structure CallProjection where
  source : Projection.Source
  pin : String
  roles : List (String × Option (List Nat) × Projection.Selection)
  reply : Projection.Reply

/-- Use the same role selections for source replay and field binding. -/
def CallProjection.accept (p : CallProjection) :=
  Projection.accept p.source (p.roles.map fun r => r.2.2) p.reply

def projectedEnv (ps : List CallProjection) : Envs := fun i =>
  match ps[i]? with
  | none => []
  | some p => p.roles.map fun r => (r.1,r.2.1,p.pin,p.source,r.2.2)

/-- Operate on a nonempty, single-scope workload with one projection per call. -/
def sourcesReady (ps : List CallProjection) (fs : Fields) : Bool :=
  !ps.isEmpty && ps.all CallProjection.accept &&
  decide ((fs.map fun f => f.1.call).eraseDups = List.range ps.length) &&
  decide ((fs.map fun f => scope f.1).Pairwise Eq) &&
  fs.all (fun f => ordered (projectedEnv ps) fs f.1.call) &&
  (records fs).all (fun r => bound (projectedEnv ps r.1.call) r.2)

/-- Authenticate each original projection and binding before any ordinal or key lookup. -/
def discoverProjected (hash : Tree Key → Nat) (ps : List CallProjection) (fs : Fields) :=
  if sourcesReady ps fs then
    match discover hash (projectedEnv ps) fs with
    | some graph => Except.ok graph
    | none => Except.error "VR-USE"
  else Except.error "VR-MAP"

/-- A corrupt projection wins over a simultaneous use error for every hash function. -/
theorem projection_first (hash : Tree Key → Nat) (ps : List CallProjection) (fs : Fields)
    (p : CallProjection) (hp : p ∈ ps) (bad : p.accept = false) :
    discoverProjected hash ps fs = .error "VR-MAP" := by
  have failed : ps.all CallProjection.accept = false := by
    apply Bool.eq_false_iff.mpr
    intro h
    exact Bool.noConfusion (bad.symm.trans (List.all_eq_true.mp h p hp))
  simp [discoverProjected, sourcesReady, failed]

/-- Source success exposes the original discovery result and its rejection boundary. -/
theorem projected_success_iff (hash : Tree Key → Nat) (ps : List CallProjection)
    (fs : Fields) (out) :
    discoverProjected hash ps fs = .ok out ↔
      sourcesReady ps fs = true ∧ discover hash (projectedEnv ps) fs = some out := by
  unfold discoverProjected
  cases h : sourcesReady ps fs <;> cases g : discover hash (projectedEnv ps) fs <;> simp

/-- Once projections pass, conflicting ordinals reject before a graph can be returned. -/
theorem ordinal_after_projection (hash : Tree Key → Nat) (ps : List CallProjection)
    (fs : Fields) (good : sourcesReady ps fs = true) (bad : ¬ ordinalsAgree fs) :
    discoverProjected hash ps fs = .error "VR-USE" := by
  have h := (ordinal_conflict hash (projectedEnv ps) fs [] [] [] [] bad).1
  simp [discoverProjected, good, h]

set_option maxRecDepth 8192 in
set_option maxHeartbeats 4000000 in
theorem projected_witnesses :
    let q : Projection.Selection := ⟨0,[4]⟩
    let group := Projection.members sampleSource q
    let p : CallProjection := ⟨sampleSource,"pin",[("a",some [0],q),("b",some [0],q)],
      ⟨"id",["x"],[q,q],[group,group]⟩⟩
    let bad := { p with reply := { p.reply with groups := [group,[]] } }
    let run := fun r n => discoverProjected (fun _ => 0) [p,r]
      [(addr,sampleTree),({ addr with call := 1, batch := "B", ordinal := n },sampleTree)]
    let verdict := fun r n => match run r n with
      | .ok _ => "ok"
      | .error msg => msg
    verdict bad 9 = "VR-MAP" ∧ verdict bad 4 = "VR-MAP" ∧
    verdict p 9 = "VR-USE" ∧ verdict p 4 = "ok" := by
  decide +kernel
/-- Two emitted uses share a node exactly when scope and resolved trees agree. -/
theorem projected_key_iff (hash : Tree Key → Nat) (ps : List CallProjection)
    (fs : Fields) (out) (ok : discoverProjected hash ps fs = .ok out)
    (x y : Occ) (i j) (hx : (x,i) ∈ out) (hy : (y,j) ∈ out) :
    i = j ↔ scope x.1 = scope y.1 ∧ erase x.2.2 = erase y.2.2 := by
  have h := ((projected_success_iff hash ps fs out).mp ok).2
  unfold discover at h
  split at h
  · cases h
    obtain ⟨a,ha,ea⟩ := List.mem_map.mp hx
    obtain ⟨b,hb,eb⟩ := List.mem_map.mp hy
    cases ea
    cases eb
    exact bucket_iff _ _ _ _ _ _ ((table_exact _ _).mpr ⟨_,ha,rfl⟩)
      ((table_exact _ _).mpr ⟨_,hb,rfl⟩)
  · contradiction

/-- The ordered uses from authenticated discovery reconstruct every audited field
and preserve its value or failure before any algebraic rewrite. -/
theorem projected_expansion (a : Algebra Key V) (hash : Tree Key → Nat)
    (ps : List CallProjection) (fs : Fields) (out)
    (ok : discoverProjected hash ps fs = .ok out)
    (code : List (Instr Key)) (roots : Roots) (us : List Record) (links : List Nat)
    (checked : audit (projectedEnv ps) fs code roots us links = true) :
    let emitted := out.map fun x => (x.1.1, x.1.2.1, headLabel x.1.2.2)
    emitted = us ∧
    reconstruct code roots emitted = some (fs.map Prod.snd) ∧
    execute a code (roots.map Prod.snd) =
      some (fs.map fun f => eval a (erase f.2)) := by
  intro emitted
  obtain ⟨_, _, _, _, _, _, _, _, uses, _, _, _, _, _, recover, values⟩ :=
    (expansion_preserves_request a (projectedEnv ps) fs code roots us links).mp checked
  have same : emitted = us := by
    rw [uses]
    have h := ((projected_success_iff hash ps fs out).mp ok).2
    unfold discover at h
    split at h
    · cases h
      simpa [emitted, Function.comp_def] using occurrence_order fs
    · contradiction
  exact ⟨same, same.symm ▸ recover, values⟩
end Portable.Certification.Sharing
