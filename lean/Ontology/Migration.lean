import Ontology.Mapping

/-! Compare the ordered declarations recovered from a Git archive with the
compiled library. Each old position must be recoverable by name in its owner. -/
namespace Ontology.Mapping

abbrev Layout := Qualified × List String

def layouts (modules : List Module) : List Layout :=
  modules.flatMap fun m => m.declarations.map fun d =>
    ((m.path, d.name), fields d)

def restrict (original target : List String) :=
  target.filter fun name => original.contains name

def matchesLayout (original target : Layout) : Bool :=
  decide (translate renames original.1 = target.1 ∧
    restrict original.2 target.2 = original.2)

def covers (original target : List Layout) : Bool :=
  decide (original.map Prod.fst).Nodup &&
    original.all fun d => target.any (matchesLayout d)

/-- Reject ambiguity in the archive, dropped classes, lost or reordered fields.
New columns in the destination do not affect old selections. -/
theorem covers_iff (original target : List Layout) :
    covers original target = true ↔ (original.map Prod.fst).Nodup ∧
      ∀ prior ∈ original, ∃ current ∈ target,
        translate renames prior.1 = current.1 ∧
        restrict prior.2 current.2 = prior.2 := by
  simp [covers, matchesLayout]

theorem total (original : List Layout) (modules : List Module)
    (checked : covers original (layouts modules) = true)
    (prior : Layout) (included : prior ∈ original) :
    ∃ m ∈ modules, ∃ d ∈ m.declarations,
      translate renames prior.1 = (m.path, d.name) ∧
      restrict prior.2 (fields d) = prior.2 := by
  obtain ⟨_, h, names, ordered⟩ := (covers_iff _ _).mp checked |>.2 prior included
  obtain ⟨m, hm, rest⟩ := List.mem_flatMap.mp h
  obtain ⟨d, hd, eq⟩ := List.mem_map.mp rest
  subst_vars
  exact ⟨m, hm, d, hd, names, ordered⟩

/-- Reconstruction on an old layout commutes with projection. The equality
covers every choice of field values, including equal values at distinct keys. -/
theorem restore {α : Type} (prior : List String) (d : Declaration)
    (read : String → α) (aligned : restrict prior (fields d) = prior) :
    (recover (project d read)).filter (fun x => prior.contains x.1) =
      prior.map (fun name => (name, read name)) := by
  rw [recover_projection, List.filter_map]
  exact congrArg (List.map fun name => (name, read name)) aligned

end Ontology.Mapping
