import Ontology.Mapping

/-! Storage and query projections. The catalog and registry use separate
databases. The record store supplies the same binding law in both. -/
namespace Ontology.Relations
open Ontology.Mapping

inductive Group where
  | storage | retention | publication | catalog | record
  deriving DecidableEq, Repr

structure Table where
  group : Group
  concept : Concept
  name : String
  body : String
  idempotent : Bool

def tables : List Table := [
  ⟨.storage, .representation, "payloads", "( sha256 TEXT NOT NULL, bytes INTEGER NOT NULL CHECK (bytes >= 0), PRIMARY KEY (sha256, bytes) )", false⟩,
  ⟨.storage, .representation, "snapshots", "( key TEXT PRIMARY KEY NOT NULL, inventory BLOB NOT NULL )", false⟩,
  ⟨.storage, .selector, "snapshot_members", "( snapshot_key TEXT NOT NULL REFERENCES snapshots(key), path TEXT NOT NULL, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, PRIMARY KEY (snapshot_key, path), FOREIGN KEY (sha256, bytes) REFERENCES payloads(sha256, bytes) )", false⟩,
  ⟨.storage, .locator, "local_bindings", "( path TEXT NOT NULL, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, device INTEGER NOT NULL, inode INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, ctime_ns INTEGER NOT NULL, custody TEXT NOT NULL CHECK (custody IN ('output', 'cache', 'external')), retired INTEGER NOT NULL CHECK (retired IN (0, 1)), PRIMARY KEY (path, sha256, bytes), FOREIGN KEY (sha256, bytes) REFERENCES payloads(sha256, bytes) )", false⟩,
  ⟨.retention, .policy, "artifact_versions", "( key TEXT PRIMARY KEY, snapshot_key TEXT NOT NULL, preference TEXT NOT NULL DEFAULT 'inherit' CHECK (preference IN ('inherit', 'keep', 'offload')), UNIQUE (key, snapshot_key), FOREIGN KEY (snapshot_key) REFERENCES snapshots(key) )", true⟩,
  ⟨.retention, .selector, "artifact_members", "( artifact_key TEXT NOT NULL, snapshot_key TEXT NOT NULL, path TEXT NOT NULL, PRIMARY KEY (artifact_key, path), FOREIGN KEY (artifact_key, snapshot_key) REFERENCES artifact_versions(key, snapshot_key), FOREIGN KEY (snapshot_key, path) REFERENCES snapshot_members(snapshot_key, path) )", true⟩,
  ⟨.publication, .locator, "cloud_backings", "( snapshot_key TEXT NOT NULL REFERENCES snapshots(key), copy_key TEXT NOT NULL, proof_path TEXT NOT NULL, proof_sha256 TEXT NOT NULL, PRIMARY KEY (snapshot_key, copy_key) )", true⟩,
  ⟨.publication, .evidence, "verified_files", "( key TEXT PRIMARY KEY, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, proof_path TEXT NOT NULL, proof_sha256 TEXT NOT NULL, FOREIGN KEY (sha256, bytes) REFERENCES payloads(sha256, bytes) )", true⟩,
  ⟨.publication, .evidence, "publication_sources", "( key TEXT PRIMARY KEY, snapshot_key TEXT NOT NULL REFERENCES snapshots(key) )", true⟩,
  ⟨.publication, .definition, "frozen_plans", "( path TEXT PRIMARY KEY NOT NULL, snapshot_key TEXT NOT NULL, FOREIGN KEY (snapshot_key, path) REFERENCES snapshot_members(snapshot_key, path) )", true⟩,
  ⟨.catalog, .evidence, "sources", "( source_key TEXT PRIMARY KEY, reference_json TEXT NOT NULL, accepted INTEGER NOT NULL, error TEXT )", false⟩,
  ⟨.catalog, .view, "runs", "( source_key TEXT PRIMARY KEY, payload_json TEXT NOT NULL, lineage_json TEXT NOT NULL )", false⟩,
  ⟨.catalog, .selector, "inputs", "(source_key TEXT NOT NULL, sha256 TEXT NOT NULL)", false⟩,
  ⟨.catalog, .view, "artifacts", "( source_key TEXT NOT NULL, payload_json TEXT NOT NULL )", false⟩,
  ⟨.catalog, .selector, "files", "( source_key TEXT NOT NULL, artifact_name TEXT NOT NULL, sha256 TEXT NOT NULL )", false⟩,
  ⟨.catalog, .view, "measurements", "( source_key TEXT NOT NULL, payload_json TEXT NOT NULL )", false⟩,
  ⟨.catalog, .view, "benchmarks", "( source_key TEXT NOT NULL, payload_json TEXT NOT NULL )", false⟩,
  ⟨.catalog, .reference, "stage_reuse_keys", "( key_sha256 TEXT NOT NULL, source_key TEXT NOT NULL, completed_at TEXT NOT NULL, run_id TEXT NOT NULL, attempt_id INTEGER NOT NULL, payload_json TEXT NOT NULL, PRIMARY KEY (key_sha256, source_key) )", false⟩,
  ⟨.catalog, .view, "knowledge_records", "( reference_key TEXT PRIMARY KEY, reference_json TEXT NOT NULL, record_kind TEXT NOT NULL, payload_json TEXT NOT NULL )", false⟩,
  ⟨.record, .representation, "records", "( digest TEXT PRIMARY KEY NOT NULL, document BLOB NOT NULL ) WITHOUT ROWID", true⟩,
  ⟨.record, .reference, "bindings", "( relation TEXT NOT NULL, owner TEXT NOT NULL, position INTEGER NOT NULL, digest TEXT NOT NULL REFERENCES records(digest), PRIMARY KEY (relation, owner, position) ) WITHOUT ROWID", true⟩
]

def indexes : List (Group × String) := [
  (.storage, "CREATE INDEX members_by_payload ON snapshot_members(sha256, bytes)"),
  (.storage, "CREATE INDEX bindings_by_payload ON local_bindings(sha256, bytes)"),
  (.storage, "CREATE UNIQUE INDEX active_binding_by_path ON local_bindings(path) WHERE retired = 0"),
  (.retention, "CREATE INDEX IF NOT EXISTS subscribers_by_member ON artifact_members(snapshot_key, path)"),
  (.publication, "CREATE INDEX IF NOT EXISTS verified_files_by_payload ON verified_files(sha256, bytes)")
]

def create (t : Table) : String :=
  "CREATE TABLE " ++ (if t.idempotent then "IF NOT EXISTS " else "") ++ t.name ++ " " ++ t.body

def schema (g : Group) : List String :=
  (tables.filter fun t => decide (t.group = g)).map create ++
  (indexes.filter fun i => decide (i.1 = g)).map Prod.snd

theorem unique_names : (tables.map Table.name).Nodup := by decide +kernel

theorem emitted (t : Table) (h : t ∈ tables) :
    create t ∈ schema t.group := by
  apply List.mem_append_left
  exact List.mem_map.mpr ⟨t, by simp [h], rfl⟩

def exportSchema : List (String × List String) :=
  [("STORAGE", schema .storage), ("RETENTION", schema .retention),
   ("PUBLICATION", schema .publication), ("CATALOG", schema .catalog),
   ("RECORDS", schema .record)]

end Ontology.Relations
