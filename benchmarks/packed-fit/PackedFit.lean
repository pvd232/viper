import Profiles.ControlFit
import Artifact.Coverage
import Std.Data.HashSet.Lemmas

/- The canonical model remains Profiles.ControlFit. This alternative admission
   path uses a hash set for the large gene axis and the original key admission. -/
namespace PackedFit
open Artifact Profiles.ControlFit

def distinctFrom (seen : Std.HashSet String) : List String → Bool
  | [] => true
  | x :: xs => if seen.contains x then false else distinctFrom (seen.insert x) xs

theorem distinctFrom_iff (s : Std.HashSet String) (xs : List String) :
    distinctFrom s xs = true ↔ xs.Nodup ∧ ∀ y ∈ xs, y ∉ s := by
  induction xs generalizing s with
  | nil => simp [distinctFrom]
  | cons x xs ih =>
    simp only [distinctFrom, Bool.ite_eq_true_distrib, Bool.false_eq_true,
      ih, Std.HashSet.contains_iff_mem, List.nodup_cons, List.forall_mem_cons,
      Std.HashSet.mem_insert, beq_iff_eq]
    grind

structure Scope where
  profile : String
  run : String
  attempt : Nat
  stage : String
  output : String
  sha : String
  interp : String
  deriving DecidableEq

@[inline] def word (a b c d : UInt8) : Nat :=
  a.toNat + 256*b.toNat + 65536*c.toNat + 16777216*d.toNat

theorem word_exact (a b c d e f g h : UInt8) :
    word a b c d = word e f g h ↔ a = e ∧ b = f ∧ c = g ∧ d = h := by
  have step (u v : UInt8) (m n : Nat) :
      u.toNat + 256*m = v.toNat + 256*n ↔ u = v ∧ m = n := by
    have hu := u.toNat_lt
    have hv := v.toNat_lt
    simp only [← UInt8.toNat_inj]
    omega
  have nested (p q r s : UInt8) :
      word p q r s = p.toNat + 256*(q.toNat + 256*(r.toNat + 256*s.toNat)) := by
    unfold word
    omega
  rw [nested, nested, step, step, step, UInt8.toNat_inj]

abbrev Row := Nat × ByteArray
abbrev Hit := Observation Nat ByteArray × Nat
structure Frame where
  src : Scope
  req : Scope
  obs : Scope
  ids : List String
  rows : List Row
  want : List (String × Nat)
  axis : List String
  got : List Hit

theorem all_iff (n : Nat) (p : Nat → Bool) :
    (n.all fun i _ => p i) = true ↔ ∀ i < n, p i = true := by
  induction n with
  | zero => simp
  | succ n ih => rw [Nat.all_succ, Bool.and_eq_true, Nat.forall_lt_succ_right, ih]

def same (a b : ByteArray) : Bool :=
  decide (a.size = b.size) && a.size.all fun i _ => a[i]! == b[i]!

theorem same_iff (a b : ByteArray) : same a b = true ↔ a = b := by
  unfold same
  rw [Bool.and_eq_true, decide_eq_true_eq, all_iff _ (fun i => a[i]! == b[i]!)]
  constructor
  · rintro ⟨h,eq⟩
    apply ByteArray.ext
    apply Array.ext h
    intro i hi hj
    have e := eq i hi
    have ai : i < a.size := hi
    have bi : i < b.size := hj
    simpa [getElem!_pos a i ai, getElem!_pos b i bi, ByteArray.getElem_eq_getElem_data] using e
  · rintro rfl
    simp

@[inline] def finite (v : ByteArray) (i : Nat) : Bool :=
  decide (v[4*i+2]!.toNat < 128) || decide (v[4*i+3]!.toNat % 128 ≠ 127)

theorem finite_iff (v : ByteArray) (i : Nat) :
    finite v i = true ↔ finiteWord
      (word v[4*i]! v[4*i+1]! v[4*i+2]! v[4*i+3]!) := by
  have ha := (v[4*i]!).toNat_lt
  have hb := (v[4*i+1]!).toNat_lt
  have hc := (v[4*i+2]!).toNat_lt
  have hd := (v[4*i+3]!).toNat_lt
  simp only [finite, word, finiteWord, Bool.or_eq_true, decide_eq_true_eq]
  omega

def validRow (n : Nat) (r : Row) :=
  decide (r.1 < 2^31) && decide (r.2.size = 4*n) && n.all fun i _ => finite r.2 i

def hitAt (xs : List Row) (p : Hit) : Bool :=
  match xs[p.2]? with
  | none => false
  | some (k,v) => decide (k = p.1.key) && same v p.1.value

theorem hitAt_iff (xs : List Row) (p : Hit) :
    hitAt xs p = true ↔ xs[p.2]? = some (p.1.key, p.1.value) := by
  unfold hitAt
  cases h : xs[p.2]? with
  | none => simp
  | some a => cases a; simp [same_iff]

def checked (f : Frame) (full : Bool) : Bool :=
  decide (f.ids ≠ []) && distinctFrom ∅ f.ids && decide ("" ∉ f.ids) &&
  decide (f.axis = f.ids) && decide (f.rows ≠ []) &&
  decide (f.rows.map Prod.fst).Nodup &&
  f.rows.all (validRow f.ids.length) &&
  Checker.bindings f.src f.req f.obs f.want (f.got.map Prod.fst) &&
  f.got.all (hitAt f.rows) &&
  (!full || f.rows.all (fun r => f.got.any fun p => p.1.key == r.1))

def Exact (f : Frame) (full : Bool) : Prop :=
  f.ids ≠ [] ∧ f.ids.Nodup ∧ "" ∉ f.ids ∧ f.axis = f.ids ∧
  f.rows ≠ [] ∧ (f.rows.map Prod.fst).Nodup ∧
  (∀ r ∈ f.rows, r.1 < 2^31 ∧ r.2.size = 4*f.ids.length ∧
      ∀ i < f.ids.length, finiteWord (word r.2[4*i]! r.2[4*i+1]! r.2[4*i+2]! r.2[4*i+3]!)) ∧
  Checker.Bound f.src f.req f.obs f.want (f.got.map Prod.fst) ∧
  (∀ p ∈ f.got, f.rows[p.2]? = some (p.1.key,p.1.value)) ∧
  (full = true → ∀ r ∈ f.rows, ∃ p ∈ f.got, p.1.key = r.1)

theorem valid_iff (n : Nat) (r : Row) :
    validRow n r = true ↔ r.1 < 2^31 ∧ r.2.size = 4*n ∧
    ∀ i < n, finiteWord (word r.2[4*i]! r.2[4*i+1]! r.2[4*i+2]! r.2[4*i+3]!) := by
  unfold validRow
  rw [Bool.and_eq_true, all_iff _ (finite r.2)]
  simp [finite_iff,and_assoc]

theorem checked_iff (f : Frame) (full : Bool) :
    checked f full = true ↔ Exact f full := by
  cases full <;> simp [checked, Exact, distinctFrom_iff, valid_iff, Checker.bindings,
    Checker.Bound, hitAt_iff, List.all_eq_true, List.any_eq_true, and_assoc]

end PackedFit

namespace PackedFit
abbrev Reader := StateT Nat (Except String)
def take (buf : ByteArray) (n : Nat) : Reader Nat := do
  let off ← get
  if off + n > buf.size then throw "truncated"
  set (off + n)
  return off

@[inline] def getWord (buf : ByteArray) (i : Nat) : Nat :=
  word buf[i]! buf[i+1]! buf[i+2]! buf[i+3]!

def u32 (buf : ByteArray) : Reader Nat := do
  let off ← take buf 4
  return getWord buf off

def text (buf : ByteArray) : Reader String := do
  let n ← u32 buf
  if n == 0 then throw "empty label"
  let start ← take buf n
  let some s := String.fromUTF8? (buf.extract start (start+n)) | throw "bad UTF8"
  return s

def readScope (buf : ByteArray) : Reader Scope := do
  let s : Scope := ⟨← text buf, ← text buf, ← u32 buf, ← text buf, ← text buf,
    ← text buf, ← text buf⟩
  unless s.profile == "control-fit/v1" && s.attempt > 0 && s.sha.length == 64 &&
      s.sha.toList.all (fun c => c.isDigit || ('a' ≤ c && c ≤ 'f')) do
    throw "bad scope"
  return s

def readList {α : Type} (buf : ByteArray) (parse : Reader α) : Reader (List α) := do
  let n ← u32 buf
  if n > (buf.size - (← get)) / 4 then throw "bad item count"
  let mut xs := []
  for _ in [:n] do xs := (← parse) :: xs
  return xs.reverse

def vector (buf : ByteArray) (width : Nat) : Reader ByteArray := do
  let start ← take buf (4*width)
  return buf.extract start (start+4*width)

def decode (buf : ByteArray) : Reader (String × Frame) := do
  let nonce ← text buf
  unless nonce.length == 32 && nonce.toList.all
    (fun c => c.isDigit || ('a' ≤ c && c ≤ 'f')) do throw "nonce"
  unless (← text buf) == "VIPER-PACK-1" do throw "version"
  let src ← readScope buf
  let ids ← readList buf (text buf)
  let width := ids.length
  let rows ← readList buf (do return (← u32 buf, ← vector buf width))
  let req ← readScope buf
  let want ← readList buf (do return (← text buf, ← u32 buf))
  let obs ← readScope buf
  let observed ← readList buf (text buf)
  let actual := observed.length
  let got ← readList (α := Hit) buf (do
    let role ← text buf
    let key ← u32 buf
    let idx ← u32 buf
    let ws ← vector buf actual
    return (⟨role, key, ws⟩, idx))
  unless (← get) == buf.size do throw "trailing data"
  return (nonce, ⟨src,req,obs,ids,rows,want,observed,got⟩)

def check (buf : ByteArray) (full : Bool) : Option String :=
  match (decode buf).run 0 with
  | .error _ => none
  | .ok ((nonce,frame),_) =>
    if checked frame full then some nonce else none
end PackedFit

namespace PackedFit
open Artifact Profiles.ControlFit
def words (n : Nat) (b : ByteArray) :=
  (List.range n).map fun i => getWord b (4*i)
def rowView (n : Nat) (r : Row) := (r.1, words n r.2)
def obsView (axis : List String) (p : Hit) :
    Observation Nat (List String × List Nat) × Nat :=
  (⟨p.1.role, p.1.key, (axis, words axis.length p.1.value)⟩, p.2)

theorem original (f : Frame) (full : Bool) (ok : checked f full = true) :
    ∃ a : Bank, admit f.ids (f.rows.map (rowView f.ids.length)) = some a ∧
      checker.batch a f.src f.req f.obs f.want (f.got.map (obsView f.axis)) = true ∧
      (full = true → a.val.domain.covers (f.got.map (obsView f.axis)) = true) := by
  obtain ⟨hn,hd,he,ha,hr,hu,hv,hb,hh,hc⟩ := (checked_iff f full).mp ok
  have valid : Valid f.ids (f.rows.map (rowView f.ids.length)) := by
    refine ⟨hn,hd,he,by simpa using hr,?_⟩
    intro row mem
    obtain ⟨r,hm,rfl⟩ := List.mem_map.mp mem
    obtain ⟨hk,_,hf⟩ := hv r hm
    refine ⟨hk, by simp [rowView, words], ?_⟩
    intro w hw
    obtain ⟨i,hi,rfl⟩ := List.mem_map.mp hw
    exact hf i (List.mem_range.mp hi)
  let a : Bank := ⟨⟨f.ids, f.rows.map (rowView f.ids.length), by
    rw [List.map_map]
    exact hu⟩, valid⟩
  refine ⟨a, (admit_iff _ _ _).mpr ⟨valid,rfl,rfl⟩, ?_, ?_⟩
  · apply Bool.and_eq_true_iff.mpr
    constructor
    · simp only [Checker.bindings,Bool.and_eq_true,decide_eq_true_eq,and_assoc,List.map_map]
      simp only [Checker.Bound,List.map_map] at hb
      exact hb
    · apply List.all_eq_true.mpr
      intro p mem
      obtain ⟨r,hm,rfl⟩ := List.mem_map.mp mem
      change decide (f.axis = f.ids ∧
        (f.rows.map (rowView f.ids.length))[r.2]? =
          some (r.1.key, words f.axis.length r.1.value)) = true
      rw [ha,List.getElem?_map,hh r hm]
      simp [rowView]
  · intro h
    change (List.all ((f.rows.map (rowView f.ids.length)).map Prod.fst)
      fun k => decide (k ∈ (f.got.map (obsView f.axis)).map (fun p => p.1.key))) = true
    simp only [List.all_map, Function.comp_apply, List.all_eq_true, decide_eq_true_eq,List.map_map,List.mem_map]
    exact hc h
end PackedFit

namespace PackedFit
open Artifact Profiles.ControlFit
theorem full_ER01 (b : ByteArray) (n : String) (ok : check b true = some n) :
    ∃ f : Frame, ∃ off, (decode b).run 0 = .ok ((n,f),off) ∧
    ∃ a : Bank, admit f.ids (f.rows.map (rowView f.ids.length)) = some a ∧
      checker.batch a f.src f.req f.obs f.want (f.got.map (obsView f.axis)) = true ∧
      ViperResolution.Contract (checker.spec a) (Checker.collected (f.got.map (obsView f.axis))) := by
  unfold check at ok
  cases he : (decode b).run 0 with
  | error e => simp [he] at ok
  | ok pair =>
    obtain ⟨⟨nonce,f⟩,off⟩ := pair
    cases hc : checked f true with
    | false => simp [he,hc] at ok
    | true =>
      have hn : nonce = n := by simpa [he,hc] using ok
      subst nonce
      obtain ⟨a,ha,hb,hcov⟩ := original f true hc
      refine ⟨f,off,rfl,a,ha,hb,?_⟩
      exact (checker.covers_iff_contract (a := a) a.val.domain _ (Bool.and_eq_true_iff.mp hb).2).mp (hcov rfl)
end PackedFit

namespace PackedFit

def readExact (s : IO.FS.Stream) (n : Nat) : IO ByteArray := do
  let mut a := ByteArray.emptyWithCapacity n
  while a.size < n do
    let part ← s.read (n-a.size).toUSize
    if part.size == 0 then break
    a := a ++ part
  return a

def serve (shared : Option IO.FS.Handle) : IO UInt32 := do
  let sin ← IO.getStdin
  let sout ← IO.getStdout
  sout.putStr "READY\n"
  sout.flush
  repeat
    let h ← readExact sin 5
    if h.size == 0 then return 0
    if h.size != 5 || h[4]! > 1 then return 2
    let n := getWord h 0
    if n > 8388608 then return 2
    let msg ← match shared with
      | none => readExact sin n
      | some fd => do
        fd.rewind
        fd.read n.toUSize
    if msg.size != n then return 2
    match check msg (h[4]! == 1) with
      | none => sout.putStr "REJECT\n"
      | some nonce => sout.putStr s!"ACCEPT {nonce}\n"
    sout.flush
  return 0
end PackedFit

def main (args : List String) : IO UInt32 := do
  if args == ["--serve"] then return ← PackedFit.serve none
  if let ["--shared", fd] := args then
    let some i := fd.toNat? | return 2
    let h ← IO.FS.Handle.mk s!"/proc/self/fd/{i}" .read
    return ← PackedFit.serve (some h)
  unless args == ["--full"] || args == [] do return 1
  let payload ← (← IO.getStdin).readBinToEnd
  let some nonce := PackedFit.check payload (args == ["--full"]) | return 1
  IO.println s!"ACCEPT {nonce}"
  return 0

namespace PackedFit
def put32 (x : Nat) : ByteArray :=
  ⟨#[x.toUInt8, (x/256).toUInt8, (x/65536).toUInt8, (x/16777216).toUInt8]⟩

theorem put32_size (x : Nat) : (put32 x).size = 4 := rfl

theorem word_roundtrip (x : Nat) (h : x < 2^32) :
    getWord (put32 x) 0 = x := by
  change word x.toUInt8 (x/256).toUInt8 (x/65536).toUInt8 (x/16777216).toUInt8 = x
  simp [word]
  omega

theorem slice_roundtrip (pre data post : ByteArray) :
    (pre ++ (data ++ post)).extract pre.size (pre.size+data.size) = data := by
  have eq := ByteArray.extract_append_size_add (a := pre) (b := data ++ post)
    (i := 0) (j := data.size)
  simpa only [Nat.add_zero, ByteArray.extract_append_eq_left rfl] using eq

theorem take_done (buf : ByteArray) (off n : Nat) (hle : ¬off+n > buf.size) :
    (take buf n).run off = .ok (off,off+n) := by
  simp only [take, StateT.run_bind, StateT.run_get, pure_bind, if_neg hle]
  rfl

theorem vector_roundtrip (pre data post : ByteArray) (n : Nat) (h : data.size = 4*n) :
    (vector (pre ++ (data ++ post)) n).run pre.size = .ok (data,pre.size + 4*n) := by
  have le : ¬ pre.size + 4*n > (pre ++ (data ++ post)).size := by
    simp only [ByteArray.size_append]
    omega
  simp only [vector,StateT.run_bind,take_done _ _ _ le]
  change Except.ok ((pre ++ (data ++ post)).extract pre.size (pre.size+4*n),pre.size+4*n) = _
  rw [← h,slice_roundtrip]
end PackedFit

namespace PackedFit
theorem at_byte (a b c : ByteArray) (i : Nat) (hi : i < b.size) :
    (a ++ (b ++ c))[a.size + i]! = b[i]! := by
  have h : a.size + i < (a ++ (b ++ c)).size := by simp only [ByteArray.size_append]; omega
  rw [getElem!_pos (a ++ (b ++ c)) _ h, getElem!_pos b i hi, ByteArray.getElem_append_right (by omega),
    ByteArray.getElem_append_left (by omega)]
  simp

theorem in_word (a c : ByteArray) (x : Nat) (h : x < 2^32) :
    getWord (a ++ (put32 x ++ c)) a.size = x := by
  have first := at_byte a (put32 x) c 0 (by rw [put32_size]; decide)
  rw [Nat.add_zero] at first
  unfold getWord
  rw [first, at_byte _ _ _ _ (by rw [put32_size]; decide),
    at_byte _ _ _ _ (by rw [put32_size]; decide),
    at_byte _ _ _ _ (by rw [put32_size]; decide)]
  exact word_roundtrip x h

theorem u32_roundtrip (pre post : ByteArray) (x : Nat) (h : x < 2^32) :
    (u32 (pre ++ (put32 x ++ post))).run pre.size = .ok (x,pre.size + 4) := by
  have le : ¬ pre.size + 4 > (pre ++ (put32 x ++ post)).size := by
    simp only [ByteArray.size_append,put32_size]; omega
  simp only [u32,StateT.run_bind,take_done _ _ _ le]
  change Except.ok (getWord (pre ++ (put32 x ++ post)) pre.size,pre.size+4) = _
  rw [in_word _ _ _ h]

theorem utf8_roundtrip (s : String) : String.fromUTF8? s.toUTF8 = some s := by
  change String.fromUTF8? s.toByteArray = _
  rw [String.fromUTF8?, dif_pos s.isValidUTF8]
  rfl
end PackedFit

namespace PackedFit
theorem label_roundtrip (pre post : ByteArray) (s : String)
    (hn : s.toUTF8.size ≠ 0) (hs : s.toUTF8.size < 2^32) :
    (text (pre ++ (put32 s.toUTF8.size ++ (s.toUTF8 ++ post)))).run pre.size =
      .ok (s,pre.size + 4 + s.toUTF8.size) := by
  let n := s.toUTF8.size
  let buf := pre ++ (put32 n ++ (s.toUTF8 ++ post))
  have le : ¬pre.size+4+n > buf.size := by
    simp only [buf,n,ByteArray.size_append, put32_size]; omega
  have sl : buf.extract (pre.size+4) (pre.size+4+n) = s.toUTF8 := by
    have hx := slice_roundtrip (pre ++ put32 n) s.toUTF8 post
    rw [ByteArray.size_append,put32_size,ByteArray.append_assoc] at hx
    exact hx
  simp only [text,StateT.run_bind,u32_roundtrip _ _ _ hs]
  have step {α β : Type} (v : α) (g : α → Except String β) :
      (Except.ok v >>= g) = g v := rfl
  dsimp [buf,n] at sl le
  simp only [step,beq_iff_eq,if_neg hn,pure_bind,StateT.run_bind,take_done _ _ _ le, sl,utf8_roundtrip]
  rfl
end PackedFit
