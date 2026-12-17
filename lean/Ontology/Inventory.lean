import Ontology.Library

/-! Kernel check of the concrete host interface. Function bodies are external. -/
namespace Ontology.Mapping
open Library

def unambiguous (modules : List Module) : Bool :=
  decide (modules.map Module.path).Nodup &&
  modules.all fun m =>
    decide (m.declarations.map Declaration.name).Nodup &&
    m.declarations.all fun d => decide (fields d).Nodup

set_option maxRecDepth 50000 in
set_option maxHeartbeats 20000000 in
theorem checked : unambiguous library = true := by decide +kernel

theorem module_names : (library.map Module.path).Nodup := by
  have h := checked
  simp [unambiguous] at h
  exact h.1

theorem class_names (m : Module) (hm : m ∈ library) :
    (m.declarations.map Declaration.name).Nodup := by
  have h := checked
  simp [unambiguous] at h
  exact (h.2 m hm).1

theorem field_names (m : Module) (hm : m ∈ library) (d : Declaration)
    (hd : d ∈ m.declarations) : (fields d).Nodup := by
  have h := checked
  simp [unambiguous] at h
  exact (h.2 m hm).2 d hd

end Ontology.Mapping
