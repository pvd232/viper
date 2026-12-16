import PackedFit
import Init.Data.Range.Lemmas

/-! Exact left inverse for the full VIPER-PACK-1 body consumed by the
    production decoder. The operation header is checked separately in
    `Probe`. Python encoding and transport remain external premises.
    No validity of row claims is assumed. -/
namespace PackedFit.Codec
open Artifact

def label (s : String) := put32 s.toUTF8.size ++ s.toUTF8
def Label (s : String) := s.toUTF8.size ≠ 0 ∧ s.toUTF8.size < 2^32

/-! ## Build the round trip from field readers

A field can start anywhere in a larger message. Each proof recovers both
the value and the position of the next unread byte. That second result
lets the following reader start exactly where the previous one stopped.
Only the final reader must establish that no bytes remain.
-/

/-- The same reader works at every offset with arbitrary surrounding bytes. -/
def Reads {α : Type} (parse : ByteArray → Reader α) (data : ByteArray) (v : α) :=
  ∀ a b : ByteArray, (parse (a ++ (data ++ b))).run a.size =
    .ok (v, (a ++ data).size)

theorem number {x : Nat} (h : x < 2^32) : Reads u32 (put32 x) x := by
  intro a b
  rw [u32_roundtrip a b x h, ByteArray.size_append, put32_size]

theorem string {s : String} (h : Label s) : Reads text (label s) s := by
  intro a b
  unfold label
  rw [ByteArray.append_assoc, label_roundtrip a b s h.1 h.2]
  simp only [ByteArray.size_append,put32_size,Nat.add_assoc]

theorem vec {x : ByteArray} {n : Nat} (h : x.size = 4*n) :
    Reads (fun b => vector b n) x x := by
  intro a b
  rw [vector_roundtrip a x b n h, ByteArray.size_append,h]

private theorem step {α β : Type} (x : α) (k : α → Except String β) :
    (Except.ok x >>= k) = k x := rfl

theorem Reads.bind {α β : Type} {p : ByteArray → Reader α} {data : ByteArray} {v : α}
    (h : Reads p data v) {k : ByteArray → α → Reader β} {rest : ByteArray} {w : β}
    (next : Reads (fun buf => k buf v) rest w) :
    Reads (fun buf => p buf >>= k buf) (data ++ rest) w := by
  intro a b
  rw [ByteArray.append_assoc, StateT.run_bind, h, step]
  exact (by simpa only [ByteArray.append_assoc] using next (a ++ data) b)

theorem done {α : Type} (v : α) : Reads (fun _ => pure v) ByteArray.empty v := by
  intro a b
  rw [ByteArray.append_empty]
  rfl

def concat {α : Type} (enc : α → ByteArray) : List α → ByteArray
  | [] => ByteArray.empty
  | x :: xs => enc x ++ concat enc xs

def counted {α : Type} (enc : α → ByteArray) (xs : List α) :=
  put32 xs.length ++ concat enc xs

private theorem loop {α : Type} (p : ByteArray → Reader α) (enc : α → ByteArray)
    (vs : List α) (ok : ∀ x ∈ vs, Reads p (enc x) x)
    (is : List Nat) (n : is.length = vs.length) (acc : List α) :
    Reads (fun buf => forIn is acc fun _ xs => do
      let x ← p buf
      pure (.yield (x :: xs))) (concat enc vs) (vs.reverse ++ acc) := by
  induction vs generalizing is acc with
  | nil =>
    have hi : is = [] := by simpa using n
    subst is
    simp only [List.forIn_nil,concat,List.reverse_nil,List.nil_append]
    exact done _
  | cons v vs ih =>
    cases is with
    | nil => simp at n
    | cons i is =>
      simp only [List.forIn_cons,bind_assoc,pure_bind,concat,List.reverse_cons,
        List.append_assoc,List.singleton_append]
      apply Reads.bind (ok v List.mem_cons_self)
      exact ih (fun x hx => ok x (List.mem_cons_of_mem _ hx)) is
        (by simpa using n) (v :: acc)

def Fits {α : Type} (good : α → Prop) (xs : List α) :=
  xs.length < 2^32 ∧ ∀ x ∈ xs, good x

theorem counted_reads {α : Type} (p : ByteArray → Reader α) (enc : α → ByteArray)
    (vs : List α) (bound : vs.length < 2^32)
    (ok : ∀ x ∈ vs, Reads p (enc x) x) (width : ∀ x ∈ vs, 4 ≤ (enc x).size) :
    Reads (fun buf => readList buf (p buf)) (counted enc vs) vs := by
  have minSize : 4 * vs.length ≤ (concat enc vs).size := by
    clear ok bound
    induction vs with
    | nil => simp
    | cons x xs ih =>
      have first := width x List.mem_cons_self
      have tail := ih (fun y hy => width y (List.mem_cons_of_mem _ hy))
      rw [concat, ByteArray.size_append,List.length_cons]
      omega
  intro a b
  have fits : ¬vs.length > ((a ++ (put32 vs.length ++ (concat enc vs ++ b))).size -
      (a.size + 4)) / 4 := by
    simp only [ByteArray.size_append,put32_size]
    omega
  simp only [ByteArray.size_append, put32_size] at fits
  have proof := loop p enc vs ok (List.range' 0 vs.length) (by simp) [] (a ++ put32 vs.length) b
  simp only [List.append_nil,ByteArray.append_assoc,ByteArray.size_append,put32_size] at proof
  simp only [counted,ByteArray.append_assoc,readList,StateT.run_bind,u32_roundtrip a _ _ bound,
    step,StateT.run_get,pure_bind,ite_eq_right fits,Std.Legacy.Range.forIn_eq_forIn_range',
    Std.Legacy.Range.size,Nat.sub_zero,Nat.add_sub_cancel,Nat.div_one,proof,
    List.reverse_reverse,ByteArray.size_append,put32_size]
  rfl

def row (x : Row) := put32 x.1 ++ x.2
def want (x : String × Nat) := label x.1 ++ put32 x.2
def hit (x : Hit) := label x.1.role ++ (put32 x.1.key ++ (put32 x.2 ++ x.1.value))

def RowOK (n : Nat) (x : Row) := x.1 < 2^32 ∧ x.2.size = 4*n
def WantOK (x : String × Nat) := Label x.1 ∧ x.2 < 2^32
def HitOK (n : Nat) (x : Hit) :=
  Label x.1.role ∧ x.1.key < 2^32 ∧ x.2 < 2^32 ∧ x.1.value.size = 4*n

theorem Reads.last {α β : Type} {p : ByteArray → Reader α} {data : ByteArray} {v : α}
    (h : Reads p data v) (k : α → β) :
    Reads (fun buf => do let a ← p buf; pure (k a)) data (k v) := by
  intro a b
  rw [StateT.run_bind,h,step]
  rfl

theorem rows {n : Nat} {x : Row} (h : RowOK n x) :
    Reads (fun b => do return (← u32 b, ← vector b n)) (row x) x := by
  unfold row
  apply Reads.bind (number h.1)
  exact (vec h.2).last (fun v => (x.1,v))

theorem request {x : String × Nat} (h : WantOK x) :
    Reads (fun b => do return (← text b, ← u32 b)) (want x) x := by
  unfold want
  apply Reads.bind (string h.1)
  exact (number h.2).last (fun k => (x.1,k))

theorem observed {n : Nat} {x : Hit} (h : HitOK n x) :
    Reads (fun b => do
      let r ← text b
      let k ← u32 b
      let i ← u32 b
      let v ← vector b n
      return (⟨r,k,v⟩,i)) (hit x) x := by
  unfold hit
  apply Reads.bind (string h.1)
  apply Reads.bind (number h.2.1)
  apply Reads.bind (number h.2.2.1)
  exact (vec h.2.2.2).last (fun v => ((⟨x.1.role,x.1.key,v⟩,x.2) : Hit))

def scope (s : Wire.Scope) :=
  label s.profile ++ (label s.run ++ (put32 s.attempt ++ (label s.stage ++
    (label s.output ++ (label s.digest ++ (label s.interpretation ++ ByteArray.empty))))))

def hex (s : String) :=
  s.toList.all (fun c => c.isDigit || ('a' ≤ c && c ≤ 'f'))

structure ScopeOK (s : Wire.Scope) : Prop where
  profile : Label s.profile
  run : Label s.run
  attempt : s.attempt < 2^32
  stage : Label s.stage
  output : Label s.output
  sha : Label s.digest
  interp : Label s.interpretation
  valid : (s.profile == "control-fit/v1" && s.attempt > 0 &&
    s.digest.length == 64 && hex s.digest) = true

theorem header {s : Wire.Scope} (h : ScopeOK s) : Reads readScope (scope s) s := by
  unfold scope readScope
  apply Reads.bind (string h.profile)
  apply Reads.bind (string h.run)
  apply Reads.bind (number h.attempt)
  apply Reads.bind (string h.stage)
  apply Reads.bind (string h.output)
  apply Reads.bind (string h.sha)
  apply Reads.bind (string h.interp)
  have valid := h.valid
  unfold hex at valid
  simp only [valid, ite_true]
  exact done s

theorem labels {xs : List String} (h : Fits Label xs) :
    Reads (fun b => readList b (text b)) (counted label xs) xs := by
  apply counted_reads _ _ _ h.1 (fun x hx => string (h.2 x hx))
  intros
  simp [label, put32_size]

/-- Fields must fit the wire widths. False evidence can still be encoded. -/
structure Encodable (nonce : String) (f : Frame) : Prop where
  nonceLabel : Label nonce
  nonceOK : (nonce.length == 32 && hex nonce) = true
  src : ScopeOK f.src
  ids : Fits Label f.ids
  rows : Fits (RowOK f.ids.length) f.rows
  req : ScopeOK f.req
  wanted : Fits WantOK f.want
  obs : ScopeOK f.obs
  axis : Fits Label f.axis
  hits : Fits (HitOK f.axis.length) f.got

def encode (nonce : String) (f : Frame) :=
  label nonce ++ (label "VIPER-PACK-1" ++ (scope f.src ++
  (counted label f.ids ++ (counted row f.rows ++ (scope f.req ++
  (counted want f.want ++ (scope f.obs ++ (counted label f.axis ++
  (counted hit f.got ++ ByteArray.empty)))))))))

def Finishes {α : Type} (p : ByteArray → Reader α) (bs : ByteArray) (v : α) :=
  ∀ a : ByteArray, (p (a ++ bs)).run a.size = .ok (v,(a ++ bs).size)

theorem Reads.finish {α β : Type} {p : ByteArray → Reader α} {data : ByteArray} {v : α}
    (h : Reads p data v) {k : ByteArray → α → Reader β} {rest : ByteArray} {w : β}
    (next : Finishes (fun buf => k buf v) rest w) :
    Finishes (fun buf => p buf >>= k buf) (data ++ rest) w := by
  intro a
  rw [StateT.run_bind,h,step]
  simpa only [ByteArray.append_assoc] using next (a ++ data)


theorem table {n : Nat} {xs : List Row} (h : Fits (RowOK n) xs) :
    Reads (fun b => readList b (do return (← u32 b, ← vector b n))) (counted row xs) xs := by
  apply counted_reads _ _ _ h.1 (fun x hx => rows (h.2 x hx))
  intros
  simp [row, put32_size]

theorem requests {xs : List (String × Nat)} (h : Fits WantOK xs) :
    Reads (fun b => readList b (do return (← text b, ← u32 b))) (counted want xs) xs := by
  apply counted_reads _ _ _ h.1 (fun x hx => request (h.2 x hx))
  intros
  simp [want, label, put32_size]

theorem hits {n : Nat} {xs : List Hit} (h : Fits (HitOK n) xs) :
    Reads (fun b => readList (α := Hit) b (do
      let r ← text b
      let k ← u32 b
      let i ← u32 b
      let v ← vector b n
      return (⟨r,k,v⟩,i))) (counted hit xs) xs := by
  apply counted_reads _ _ _ h.1 (fun x hx => observed (h.2 x hx))
  intros
  simp [hit, label, put32_size]
  omega

set_option maxHeartbeats 1000000 in
theorem finish {nonce : String} {f : Frame} (h : Encodable nonce f) :
    Finishes decode (encode nonce f) (nonce,f) := by
  unfold decode encode
  apply Reads.finish (string h.nonceLabel)
  have ok := h.nonceOK
  unfold hex at ok
  simp only [ok, ite_true]
  apply Reads.finish (string (s := "VIPER-PACK-1") (by unfold Label; decide))
  simp only [beq_self_eq_true, ite_true]
  apply Reads.finish (header h.src)
  apply Reads.finish (labels h.ids)
  apply Reads.finish (table h.rows)
  apply Reads.finish (header h.req)
  apply Reads.finish (requests h.wanted)
  apply Reads.finish (header h.obs)
  apply Reads.finish (labels h.axis)
  apply Reads.finish (hits h.hits)
  intro a
  simp only [ByteArray.append_empty,StateT.run_bind,StateT.run_get,pure_bind,beq_self_eq_true,ite_true]
  rfl

/-- Parsing consumes the entire body and recovers every field in order. -/
theorem frame_roundtrip {nonce : String} {f : Frame} (h : Encodable nonce f) :
    (decode (encode nonce f)).run 0 = .ok ((nonce,f),(encode nonce f).size) := by
  simpa using finish h ByteArray.empty

/-- Distinct encodable frames or nonces cannot share a body. -/
theorem encode_injective {m n : String} {f g : Frame}
    (a : Encodable m f) (b : Encodable n g) (same : encode m f = encode n g) :
    m = n ∧ f = g := by
  have eq := frame_roundtrip a
  rw [same, frame_roundtrip b] at eq
  exact Prod.mk.inj (Prod.mk.inj (Except.ok.inj eq.symm)).1

/-- Serialization preserves acceptance and rejection in either coverage mode. -/
theorem check_encode {nonce : String} {f : Frame} (h : Encodable nonce f) (full : Bool) :
    check (encode nonce f) full = some nonce ↔ Exact f full := by
  unfold check
  rw [frame_roundtrip h]
  simp [checked_iff]

open Profiles.ControlFit

/-- ER-01 holds for the input to the encoder itself after a full check. -/
theorem encoded_ER01 {nonce : String} {f : Frame} (h : Encodable nonce f)
    (ok : check (encode nonce f) true = some nonce) :
    ∃ a : Bank, admit f.ids (f.rows.map (rowView f.ids.length)) = some a ∧
      checker.batch a f.src f.req f.obs f.want (f.got.map (obsView f.axis)) = true ∧
      ViperResolution.Contract (checker.spec a) (Checker.collected (f.got.map (obsView f.axis))) := by
  obtain ⟨g, _, parsed, certified⟩ := full_ER01 _ _ ok
  rw [frame_roundtrip h] at parsed
  have eq : f = g := (Prod.mk.inj (Prod.mk.inj (Except.ok.inj parsed)).1).2
  subst g
  exact certified

end PackedFit.Codec
