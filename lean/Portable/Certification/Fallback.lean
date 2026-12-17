import Portable.Certification.Routing

/-! Once admitted, the original callable can never serve as an arithmetic retry.
Model an execution at the boundary where the runtime has classified capability,
authenticated a response and checked the enclosure or exact answer. -/
namespace Portable.Certification.Routing

inductive Path where
  | cpuExact | deviceExact | deviceScreen | native
  deriving DecidableEq, Repr

structure Authority where
  cpu : Bool
  device : Bool
  screen : Bool
  deriving DecidableEq

inductive Fault where
  | authentication | signature | stale | domain | overflow | conflict
  | malformed | execution | verification
  deriving DecidableEq, Repr

inductive Ambiguity where
  | rounding | sign
  deriving DecidableEq, Repr

inductive Signal where
  | capable | unavailable | inconclusive (reason : Ambiguity)
  | checked | failed (fault : Fault) | requestNative
  deriving DecidableEq, Repr

inductive Phase where
  | ready | running (path : Path) | published (path : Path) | stopped
  deriving DecidableEq, Repr

def authorized (a : Authority) : Path → Bool
  | .cpuExact => a.cpu
  | .deviceExact => a.device
  | .deviceScreen => a.screen
  | .native => false

def allowed (a : Authority) : Phase → Bool
  | .running p | .published p => authorized a p
  | _ => true

def exactRetry (a : Authority) : Phase :=
  if a.device then .running .deviceExact
  else if a.cpu then .running .cpuExact else .stopped

/-- A miss is meaningful only before launch. An inconclusive result is a valid
enclosure requiring refinement. Faults, invalid enclosures and out-of-order
messages stop the invocation. A terminal phase cannot launch another attempt. -/
def transition (a : Authority) : Phase → Signal → Phase
  | .ready, .capable => if a.screen then .running .deviceScreen else exactRetry a
  | .ready, .unavailable => if a.cpu then .running .cpuExact else .stopped
  | .running .deviceScreen, .inconclusive _ => exactRetry a
  | .running p, .checked => if authorized a p then .published p else .stopped
  | _, _ => .stopped

theorem retry_authorized (a : Authority) :
    allowed a (exactRetry a) = true ∧
    (exactRetry a = .stopped ↔ a.device = false ∧ a.cpu = false) ∧
    (exactRetry a = .running .cpuExact ↔ a.device = false ∧ a.cpu = true) ∧
    (exactRetry a = .running .deviceExact ↔ a.device = true) := by
  cases a with | mk c d s =>
    cases c <;> cases d <;> simp [exactRetry, allowed, authorized]

theorem safe_step (a : Authority) (s : Phase) (event : Signal) :
    allowed a (transition a s event) = true := by
  unfold transition
  split
  · split
    · simp_all [allowed, authorized]
    · exact (retry_authorized a).1
  · split <;> simp_all [allowed, authorized]
  · exact (retry_authorized a).1
  · split <;> simp_all [allowed]
  · rfl

def advances (a : Authority) : Phase → List Signal → List Phase
  | _, [] => []
  | s, e :: rest =>
    let next := transition a s e
    next :: advances a next rest

/-- All prefixes, including retries and faults after an attempted launch.
The alphabet includes an explicit request for native execution. -/
theorem no_downgrade (a : Authority) (s : Phase) (events : List Signal)
    (q : Phase) (reached : q ∈ advances a s events) :
    allowed a q = true ∧ q ≠ .running .native ∧ q ≠ .published .native := by
  have safe : allowed a q = true := by
    induction events generalizing s with
    | nil => simp [advances] at reached
    | cons e rest ih =>
      simp only [advances, List.mem_cons] at reached
      rcases reached with rfl | h
      · exact safe_step ..
      · exact ih _ h
  exact ⟨safe, by rintro rfl; contradiction, by rintro rfl; contradiction⟩

theorem fail_closed (a : Authority) (s : Phase) (fault : Fault)
    (events : List Signal) :
    advances a s (.failed fault :: events) =
      List.replicate (events.length + 1) .stopped := by
  have reject : transition a s (.failed fault) = .stopped := by cases s <;> simp [transition]
  have terminal : advances a .stopped events = List.replicate events.length .stopped := by
    induction events with
    | nil => rfl
    | cons e rest ih =>
      change .stopped :: advances a .stopped rest = _
      rw [ih, List.length_cons, List.replicate_succ]
  simp only [advances, reject, terminal, List.replicate_succ]

theorem fallback_only_before_launch (a : Authority) (s : Phase) :
    (transition a s .unavailable = .running .cpuExact ↔
      s = .ready ∧ a.cpu = true) ∧
    (s ≠ .ready → transition a s .unavailable = .stopped) ∧
    transition a s .requestNative = .stopped := by
  cases s <;> cases h : a.cpu <;> simp [transition, h]

theorem ambiguous_requires_exact (a : Authority) (why : Ambiguity) :
    transition a (.running .deviceScreen) (.inconclusive why) = exactRetry a ∧
    (a.device = true → transition a (.running .deviceScreen) (.inconclusive why) =
      .running .deviceExact) ∧
    (a.device = false → a.cpu = true →
      transition a (.running .deviceScreen) (.inconclusive why) = .running .cpuExact) ∧
    (a.device = false → a.cpu = false →
      transition a (.running .deviceScreen) (.inconclusive why) = .stopped) := by
  simp [transition, exactRetry]
  grind

theorem only_checked (a : Authority) (s : Phase) (e : Signal) (p : Path) :
    transition a s e = .published p ↔
      s = .running p ∧ e = .checked ∧ authorized a p = true := by
  cases s <;> cases e <;> simp [transition, exactRetry] <;> split <;> simp_all <;> grind

/-- Link the existing once-only native scheduler to the post-admission path. -/
theorem zero_native_events (runtime : Runtime) (state : Nat) (call : Call)
    (admitted : classify call = .portable) (a : Authority) (events : List Signal) :
    dispatch runtime state call = (state, []) ∧
      ∀ q ∈ advances a .ready events, q ≠ .running .native ∧ q ≠ .published .native := by
  exact ⟨by simp [dispatch, admitted], fun q h => (no_downgrade a _ events q h).2⟩

end Portable.Certification.Routing
