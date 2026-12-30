import Ontology.Mapping

/-! Python declarations and host operations. Module-qualified names distinguish
local implementations. Constructor parameters preserve the wire order. -/
namespace Ontology.Mapping.Library
set_option maxRecDepth 8192
set_option maxHeartbeats 8000000

private def m___init__ : Module :=
  ⟨"__init__.py", [

  ], ["__getattr__"]⟩

private def m__array_algebra : Module :=
  ⟨"_array_algebra.py", [

  ], ["elements", "pair", "power", "project", "dot", "reduce"]⟩

private def m__array_formula : Module :=
  ⟨"_array_formula.py", [
    ⟨"_Formula", .representation, [], [
      ⟨"_node", .definition, (.name "tree.Node"), none⟩,
      ⟨"_axis", .constraints, (.either (.name "Axis") (.name "None")), (some "None")⟩
    ], ["__bool__", "_vector", "_aligned", "_combine", "__add__", "__radd__", "__sub__", "__rsub__", "__mul__", "__rmul__", "__truediv__", "__rtruediv__", "__pow__", "__matmul__", "__getitem__", "_reduce", "sum", "prod", "mean", "var", "count", "to_bytes"]⟩
  ], ["_as_formula", "literal", "scalar", "input", "rows"]⟩

private def m__artifact_selection : Module :=
  ⟨"_artifact_selection.py", [

  ], ["select_artifact", "saved_artifact_selection", "artifact_producer"]⟩

private def m__batch_publication : Module :=
  ⟨"_batch_publication.py", [
    ⟨"Publication", .execution, [], [
      ⟨"_records", .storage, (.name "o.Records"), (some "field(repr=False)")⟩,
      ⟨"verification", .evidence, (.name "o.ArtifactRef"), none⟩,
      ⟨"measurements", .fields, (.specialize "tuple" [(.name "o.ArtifactRef"), (.name "...")]), none⟩,
      ⟨"_results", .fields, (.specialize "set" [(.name "o.ArtifactRef")]), (some "field(default_factory=set, init=False, repr=False)")⟩,
      ⟨"_diagnostics", .fields, (.specialize "set" [(.name "o.ArtifactRef")]), (some "field(default_factory=set, init=False, repr=False)")⟩
    ], ["__post_init__", "summaries", "diagnostic", "report"]⟩
  ], ["_start", "issue", "_complete", "_checked", "publish", "read"]⟩

private def m__benchmark_cli : Module :=
  ⟨"_benchmark_cli.py", [], ["configure", "_dispatch", "_render", "run"]⟩

private def m__benchmark_store : Module :=
  ⟨"_benchmark_store.py", [
    ⟨"PromotionDurabilityError", .failure, ["OSError"], [], ["__init__"]⟩,
    ⟨"Settings", .policy, [], [
      ⟨"directory", .storage, (.name "str"), (some "'benchmarks'")⟩,
      ⟨"results", .storage, (.name "str"), (some "'results'")⟩,
      ⟨"current", .storage, (.name "str"), (some "'current.json'")⟩,
      ⟨"name", .selector, (.name "str"), (some "'current'")⟩
    ], ["read"]⟩,
    ⟨"Store", .implementation, [], [], ["__init__", "path", "result", "spec", "head", "event", "locked"]⟩
  ], ["encode", "digest", "valid_key", "component", "_sync", "_create_parents", "write"]⟩

private def m__binaries : Module :=
  ⟨"_binaries.py", [

  ], ["packaged", "checker", "proof_modules", "_stage_library", "result_pair"]⟩

private def m__cli_render : Module :=
  ⟨"_cli_render.py", [
    ⟨"CliFormatter", .implementation, [], [], ["blocks", "fields", "table", "page"]⟩
  ], ["_text", "_experiment_path", "_remote_location", "render_artifacts", "_remote_summary", "_local_summary", "_status_paths", "render_artifact_status", "render_execution", "render_environment", "metric_lines", "render_catalog_page"]⟩

private def m__cloud : Module :=
  ⟨"_cloud.py", [
    ⟨"ViperCloudError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"MissingGcsPayload", .failure, ["ViperCloudError"], [], []⟩,
    ⟨"CloudRateLimitError", .failure, ["ViperCloudError"], [], ["__init__"]⟩,
    ⟨"ViperCloudDestination", .locator, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'viper_cloud'")]), (some "Field(default='viper_cloud', description='Discriminator selecting ViperCloud publication.')")⟩,
      ⟨"owner", .producer, (.name "HumanId"), (some "Field(description='Account owning the logical workspace.')")⟩,
      ⟨"workspace", .storage, (.name "HumanId"), (some "Field(description='Logical workspace receiving the files.')")⟩
    ], []⟩,
    ⟨"GcsRepository", .locator, ["ProtocolModel"], [
      ⟨"provider", .storage, (.specialize "Literal" [(.name "'gcs'")]), (some "'gcs'")⟩,
      ⟨"bucket", .storage, (.name "NonEmptyStr"), none⟩,
      ⟨"prefix", .storage, (.name "RelPath"), (some "'viper'")⟩
    ], []⟩,
    ⟨"HuggingFaceRepository", .locator, ["ProtocolModel"], [
      ⟨"provider", .storage, (.specialize "Literal" [(.name "'huggingface'")]), (some "'huggingface'")⟩,
      ⟨"repository", .storage, (.name "NonEmptyStr"), none⟩,
      ⟨"repo_type", .storage, (.specialize "Literal" [(.name "'model'"), (.name "'dataset'"), (.name "'space'")]), none⟩
    ], []⟩,
    ⟨"RevisionManifest", .representation, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"owner", .producer, (.name "HumanId"), none⟩,
      ⟨"workspace", .storage, (.name "HumanId"), none⟩,
      ⟨"revision", .value, (.name "SHA256"), none⟩,
      ⟨"files", .storage, (.specialize "tuple" [(.name "SnapshotFileRef"), (.name "...")]), none⟩
    ], ["require_revision_identity"]⟩,
    ⟨"SnapshotInventory", .representation, ["ProtocolModel"], [
      ⟨"source", .source, (.either (.name "StageResultSnapshotRef") (.name "GitSource")), (some "Field(description='Original snapshot reference preserved without rewriting.')")⟩,
      ⟨"source_files", .value, (.specialize "tuple" [(.name "SnapshotFileRef"), (.name "...")]), (some "Field(min_length=1, description='Complete original members in unique, sorted path order.')")⟩
    ], ["require_original_inventory"]⟩,
    ⟨"LocalSource", .locator, ["ProtocolModel"], [
      ⟨"path", .storage, (.name "RelPath"), (some "Field(description='Actual file path relative to the registered workspace root.')")⟩,
      ⟨"observed_stat", .storage, (.specialize "tuple" [(.name "int"), (.name "int"), (.name "int"), (.name "int")]), (some "Field(description='Observed device, inode, modification time, and change time.')")⟩,
      ⟨"custody", .storage, (.specialize "Literal" [(.name "'output'"), (.name "'cache'"), (.name "'external'")]), (some "Field(description='Whether this is an owned output, managed cache, or external file.')")⟩,
      ⟨"retired", .storage, (.name "bool"), (some "Field(default=False, description='Whether Viper must stop using this saved location; marking it retired does not authorize deleting the file.')")⟩
    ], ["observation"]⟩,
    ⟨"SnapshotSources", .locator, ["ProtocolModel"], [
      ⟨"inventory", .source, (.name "SnapshotInventory"), (some "Field(description='Validated original snapshot and complete file identities.')")⟩,
      ⟨"locations", .storage, (.specialize "dict" [(.name "RelPath"), (.specialize "tuple" [(.name "LocalSource"), (.name "...")])]), (some "Field(default_factory=dict, description='Local locations grouped by original snapshot member path.')")⟩
    ], ["require_known_members"]⟩,
    ⟨"SnapshotCopy", .locator, ["ProtocolModel"], [
      ⟨"source", .source, (.either (.name "StageResultSnapshotRef") (.name "GitSource")), (some "Field(description='Original snapshot address.')")⟩,
      ⟨"source_files", .storage, (.specialize "tuple" [(.name "SnapshotFileRef"), (.name "...")]), (some "Field(description='Original file paths, sizes, and hashes.')")⟩,
      ⟨"expected", .constraints, (.name "RevisionManifest"), (some "Field(description='Required destination files and their identities.')")⟩,
      ⟨"dependencies_sha256", .storage, (.name "SHA256"), (some "Field(description='Hash of the completed child mappings.')")⟩,
      ⟨"previous_head", .storage, (.either (.name "str") (.name "None")), (some "Field(description='Destination commit observed before copying.')")⟩,
      ⟨"published", .storage, (.either (.name "CloudStageResultSnapshotRef") (.name "None")), (some "Field(default=None, description='Verified destination snapshot, once available.')")⟩
    ], []⟩,
    ⟨"ViperCloudProvider", .implementation, ["ABC"], [
      ⟨"portable_discovery", .behavior, (.name "bool"), (some "False")⟩
    ], ["__init__", "publish", "configure_fetch", "configure_offload", "configure_transfer", "publication_head", "recover_publication", "write_discovery", "read_discovery", "iter_discovery", "publish_revision", "fetch", "fetch_to_path", "read_manifest", "list_files", "file_version", "verify_reusable_file", "verify_file"]⟩
  ], ["gcs_file_key", "restore_path", "discovery_root", "manifest_revision", "validate_snapshot_inventory", "validate_snapshot_copy", "canonical_json_bytes", "copy_version_digest", "resolve_publication_source", "source_file"]⟩

private def m__config____init__ : Module :=
  ⟨"_config/__init__.py", [

  ], []⟩

private def m__config__validation : Module :=
  ⟨"_config/validation.py", [
    ⟨"ConfigValidationError", .failure, ["RuntimeError"], [], []⟩
  ], ["verify_config_type_bytes", "load_config_type", "instantiate_config", "config_type_path", "_installed_config_type"]⟩

private def m__deferred : Module :=
  ⟨"_deferred.py", [], ["_module"]⟩

private def m__diagnostic : Module :=
  ⟨"_diagnostic.py", [
    ⟨"Runtime", .execution, ["ProtocolModel"], [
      ⟨"viper", .context, (.name "str"), none⟩,
      ⟨"python", .context, (.name "str"), none⟩,
      ⟨"numpy", .context, (.name "str"), none⟩,
      ⟨"platform", .context, (.name "str"), none⟩,
      ⟨"numpy_config", .context, (.name "str"), none⟩,
      ⟨"controls", .context, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "str")]), (.name "...")]), none⟩
    ], ["current"]⟩,
    ⟨"Invocation", .application, ["ProtocolModel"], [
      ⟨"field", .arguments, (.name "HumanId"), none⟩,
      ⟨"request", .arguments, (.specialize "tuple" [(.specialize "tuple" [(.name "Symbol"), (.name "Natural")]), (.name "...")]), (some "Field(min_length=1)")⟩
    ], []⟩,
    ⟨"DiagnosticPlan", .definition, ["ProtocolModel"], [
      ⟨"source", .source, (.name "EntitySource"), none⟩,
      ⟨"inventory_sha256", .source, (.name "SHA256"), none⟩,
      ⟨"metric", .definition, (.name "MetricSpec"), none⟩,
      ⟨"checker_sha256", .evidence, (.name "SHA256"), none⟩,
      ⟨"checker_bytes", .evidence, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"runtime", .definition, (.name "Runtime"), none⟩,
      ⟨"policy", .constraints, (.name "Policy"), none⟩,
      ⟨"domain", .definition, (.specialize "Literal" [(.name "'finite'"), (.name "'zero_norm'")]), none⟩,
      ⟨"calls", .arguments, (.specialize "tuple" [(.name "Invocation"), (.name "...")]), (some "Field(min_length=1)")⟩
    ], ["_checker", "validate_profile"]⟩,
    ⟨"Origin", .provenance, ["ProtocolModel"], [
      ⟨"run", .producer, (.name "RunId"), none⟩,
      ⟨"attempt", .producer, (.name "Positive"), none⟩,
      ⟨"stage", .producer, (.name "StageId"), none⟩,
      ⟨"file", .storage, (.name "RelPath"), none⟩
    ], ["owned_path"]⟩,
    ⟨"Authorization", .authorization, ["ProtocolModel"], [
      ⟨"origin", .producer, (.name "Origin"), none⟩,
      ⟨"plan", .definition, (.name "SHA256"), none⟩,
      ⟨"measurement", .evidence, (.name "Token"), none⟩,
      ⟨"verification", .evidence, (.name "Token"), none⟩
    ], ["separate"]⟩,
    ⟨"Outcome", .observation, ["ProtocolModel"], [
      ⟨"value", .fields, (.either (.name "float") (.name "None")), (some "Field(default=None, strict=True, allow_inf_nan=False)")⟩,
      ⟨"reason", .fields, (.either (.specialize "Literal" [(.name "'zero_norm'")]) (.name "None")), (some "None")⟩
    ], ["exclusive"]⟩,
    ⟨"Execution", .execution, ["ProtocolModel"], [
      ⟨"execution", .producer, (.name "Token"), none⟩,
      ⟨"purpose", .context, (.name "Purpose"), none⟩,
      ⟨"origin", .producer, (.name "Origin"), none⟩,
      ⟨"plan", .definition, (.name "SHA256"), none⟩,
      ⟨"runtime", .context, (.name "Runtime"), none⟩,
      ⟨"source", .source, (.name "EntitySource"), none⟩,
      ⟨"observations", .fields, (.specialize "tuple" [(.name "Observation"), (.name "...")]), (some "Field(min_length=1)")⟩
    ], []⟩,
    ⟨"DiagnosticRecord", .result, ["ProtocolModel"], [
      ⟨"plan", .definition, (.name "DiagnosticPlan"), none⟩,
      ⟨"measurement", .evidence, (.name "Execution"), none⟩,
      ⟨"verification", .evidence, (.name "Execution"), none⟩,
      ⟨"citation", .source, (.either (.name "ArtifactRef") (.name "None")), (some "Field(default=None, exclude=True)")⟩
    ], ["select"]⟩,
    ⟨"DiagnosticReceipt", .evidence, ["ProtocolModel"], [
      ⟨"authorization", .evidence, (.name "Authorization"), none⟩,
      ⟨"record_sha256", .evidence, (.name "SHA256"), none⟩,
      ⟨"bitwise_anchor", .evidence, (.either (.specialize "tuple" [(.name "Token"), (.name "SHA256")]) (.name "None")), none⟩
    ], []⟩,
    ⟨"Job", .application, ["ProtocolModel"], [
      ⟨"root", .storage, (.name "Path"), none⟩,
      ⟨"path", .storage, (.name "Path"), none⟩,
      ⟨"binary", .arguments, (.name "Path"), none⟩,
      ⟨"checked_file", .arguments, (.either (.specialize "tuple" [(.name "FileObservation"), (.name "_FileIdentity")]) (.name "None")), (some "None")⟩,
      ⟨"plan", .definition, (.name "DiagnosticPlan"), none⟩,
      ⟨"authorizations", .evidence, (.specialize "tuple" [(.name "Authorization"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"purpose", .arguments, (.name "Purpose"), none⟩
    ], ["check"]⟩,
    ⟨"ZeroNorm", .failure, ["ValueError"], [], []⟩
  ], ["digest", "_metadata_version", "installed_version", "check_authorizations"]⟩

private def m__diagnostic_history : Module :=
  ⟨"_diagnostic_history.py", [

  ], ["_request", "issue", "_history", "seal", "receipt", "check"]⟩

private def m__diagnostic_session : Module :=
  ⟨"_diagnostic_session.py", [
    ⟨"Session", .implementation, [], [], ["__init__"]⟩,
    ⟨"Workers", .implementation, [], [], ["__init__", "reserve", "run", "check", "close"]⟩
  ], ["_request", "_decode", "outcome_digest"]⟩

private def m__discovery : Module :=
  ⟨"_discovery.py", [
    ⟨"MissingDiscoveryBacking", .failure, ["ViperCloudError"], [], ["__init__"]⟩
  ], ["_write", "copy_version_path", "committed_copy_version", "register_copy", "git_proof_backing", "register_discovery", "terminal_type", "_read_record", "read_records", "terminal_records", "file_records"]⟩

private def m__entity_probe : Module :=
  ⟨"_entity_probe.py", [
    ⟨"ResolutionError", .failure, ["ValueError"], [], ["__init__"]⟩,
    ⟨"Probe", .implementation, [], [], ["__init__", "checked_file", "_require_owner", "_guard", "__enter__", "__exit__", "_exchange", "_send", "portable", "packed", "check"]⟩
  ], ["u32", "label", "envelope"]⟩

private def m__entity_resolution : Module :=
  ⟨"_entity_resolution.py", [
    ⟨"EntitySource", .value, ["ProtocolModel"], [
      ⟨"run", .producer, (.name "RunId"), none⟩,
      ⟨"attempt", .producer, (.name "int"), (some "Field(strict=True, gt=0)")⟩,
      ⟨"stage", .producer, (.name "StageId"), none⟩,
      ⟨"output", .value, (.name "OutputName"), none⟩,
      ⟨"artifact_sha256", .evidence, (.name "SHA256"), none⟩,
      ⟨"artifact_bytes", .evidence, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"declaration", .value, (.name "OutputSpec"), none⟩
    ], ["_identity", "scope", "header"]⟩,
    ⟨"MetricInput", .value, [], [
      ⟨"source", .source, (.name "EntitySource"), none⟩,
      ⟨"role", .value, (.name "str"), none⟩,
      ⟨"key", .value, (.name "int"), none⟩,
      ⟨"row", .value, (.name "int"), none⟩,
      ⟨"value", .value, (.name "Any"), none⟩
    ], []⟩,
    ⟨"_Table", .implementation, [], [
      ⟨"genes", .behavior, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"keys", .behavior, (.specialize "tuple" [(.name "int"), (.name "...")]), none⟩,
      ⟨"rows", .behavior, (.specialize "tuple" [(.name "bytes"), (.name "...")]), none⟩
    ], ["packed", "absent"]⟩,
    ⟨"_Index", .implementation, [], [
      ⟨"owner", .producer, (.name "object"), none⟩,
      ⟨"source", .source, (.name "EntitySource"), none⟩,
      ⟨"file", .storage, (.name "_FileObject"), none⟩,
      ⟨"reference", .behavior, (.name "_Table"), none⟩,
      ⟨"positions", .behavior, (.specialize "Mapping" [(.name "int"), (.name "int")]), none⟩,
      ⟨"genes", .behavior, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"rows", .behavior, (.specialize "NDArray" [(.name "np.float32")]), none⟩,
      ⟨"value_type", .behavior, (.specialize "type" [(.name "Any")]), none⟩
    ], ["read_metric_input"]⟩,
    ⟨"EntityWorker", .implementation, [], [], ["__init__", "_index", "resolve", "prepare", "certify", "collect"]⟩
  ], ["_immutable", "_labels", "_axis", "_reference", "selected_rows", "packed_source", "_positions", "_admit", "_observe", "_observations", "_validate_key"]⟩

private def m__file_identity : Module :=
  ⟨"_file_identity.py", [

  ], ["verification_scope", "file_observation", "_reader", "_unchanged", "_identify", "identify_path", "open_file"]⟩

private def m__framework : Module :=
  ⟨"_framework.py", [

  ], ["jax_module", "torch_module", "torch_runtime"]⟩

private def m__gcp_hf_migration : Module :=
  ⟨"_gcp_hf_migration.py", [
    ⟨"Rate", .policy, ["ProtocolModel"], [
      ⟨"as_of", .evidence, (.name "AwareDatetime"), none⟩,
      ⟨"citation", .source, (.name "str"), (some "Field(pattern='^https://cloud\\\\.google\\\\.com/[^\\\\s]+$')")⟩,
      ⟨"sku", .source, (.name "NonEmptyStr"), none⟩,
      ⟨"assumptions", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"low_per_gib", .constraints, (.name "Decimal"), (some "Field(ge=0)")⟩,
      ⟨"high_per_gib", .constraints, (.name "Decimal"), (some "Field(gt=0)")⟩,
      ⟨"high_per_object", .constraints, (.name "Decimal"), (some "Field(ge=0)")⟩
    ], []⟩,
    ⟨"Generation", .observation, ["ProtocolModel"], [
      ⟨"project", .storage, (.name "NonEmptyStr"), none⟩,
      ⟨"bucket", .storage, (.name "NonEmptyStr"), none⟩,
      ⟨"location", .storage, (.name "NonEmptyStr"), none⟩,
      ⟨"name", .storage, (.name "NonEmptyStr"), none⟩,
      ⟨"generation", .source, (.name "int"), (some "Field(gt=0, strict=True)")⟩,
      ⟨"size", .fields, (.name "int"), (some "Field(ge=0, strict=True)")⟩,
      ⟨"state", .fields, (.specialize "Literal" [(.name "'live'"), (.name "'noncurrent'"), (.name "'soft-deleted'")]), none⟩
    ], ["address"]⟩,
    ⟨"Scope", .policy, ["ProtocolModel"], [
      ⟨"projects", .storage, (.specialize "dict" [(.name "str"), (.specialize "tuple" [(.name "str"), (.name "...")])]), (some "Field(min_length=1)")⟩,
      ⟨"workspaces", .storage, (.specialize "tuple" [(.name "Path"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"public_runs", .selector, (.specialize "tuple" [(.name "RunFile"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"exclusions", .constraints, (.specialize "dict" [(.name "str"), (.name "NonEmptyStr")]), none⟩,
      ⟨"repository", .storage, (.name "HuggingFaceRepository"), none⟩,
      ⟨"destination", .storage, (.name "ViperCloudDestination"), none⟩,
      ⟨"rates", .context, (.specialize "dict" [(.name "str"), (.name "Rate")]), none⟩,
      ⟨"parity_runs", .constraints, (.name "int"), (some "Field(gt=0, strict=True)")⟩,
      ⟨"limits", .constraints, (.name "TransferLimits"), none⟩
    ], []⟩,
    ⟨"Graph", .representation, ["ProtocolModel"], [
      ⟨"request", .arguments, (.name "CopyRequest"), none⟩,
      ⟨"snapshots", .source, (.specialize "tuple" [(.name "SnapshotInventory"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Plan", .result, ["ProtocolModel"], [
      ⟨"created", .context, (.name "AwareDatetime"), none⟩,
      ⟨"scope", .constraints, (.name "Scope"), none⟩,
      ⟨"graphs", .source, (.specialize "tuple" [(.name "Graph"), (.name "...")]), none⟩,
      ⟨"generations", .evidence, (.specialize "tuple" [(.name "Generation"), (.name "...")]), none⟩,
      ⟨"excluded", .fields, (.specialize "dict" [(.name "str"), (.name "str")]), none⟩,
      ⟨"objects", .fields, (.name "int"), none⟩,
      ⟨"bytes", .fields, (.name "int"), none⟩,
      ⟨"usd_low", .fields, (.name "Decimal"), none⟩,
      ⟨"usd_high", .fields, (.name "Decimal"), none⟩
    ], []⟩,
    ⟨"ParityRun", .evidence, ["ProtocolModel"], [
      ⟨"run_id", .source, (.name "NonEmptyStr"), none⟩,
      ⟨"rollout", .source, (.name "SHA256"), none⟩,
      ⟨"observed", .evidence, (.name "AwareDatetime"), none⟩,
      ⟨"zone", .evidence, (.name "NonEmptyStr"), none⟩,
      ⟨"mapping", .evidence, (.name "SHA256"), none⟩
    ], []⟩,
    ⟨"Rollout", .result, ["ProtocolModel"], [
      ⟨"plan_digest", .source, (.name "SHA256"), none⟩,
      ⟨"completed", .evidence, (.name "AwareDatetime"), none⟩,
      ⟨"mappings", .storage, (.specialize "tuple" [(.name "SHA256"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"_LocalReader", .implementation, ["RunFetcher"], [], ["snapshot_files", "read", "__call__"]⟩
  ], ["_approve", "inventory", "_graph", "_graphs", "_objects", "plan", "_public_cloud", "_published", "_asia_zone", "_recovery_host", "_restore", "_recheck", "migrate", "check_cutover"]⟩

private def m__gcs_progress : Module :=
  ⟨"_gcs_progress.py", [
    ⟨"GcsProgressEvent", .observation, ["ProtocolModel"], [
      ⟨"phase", .fields, (.name "GcsProgressPhase"), (some "Field(description='GCS operation phase.')")⟩,
      ⟨"bucket", .storage, (.name "str"), (some "Field(description='GCS bucket used by the operation.')")⟩,
      ⟨"key", .selector, (.name "str"), (some "Field(description='GCS object key used by the operation.')")⟩,
      ⟨"owner", .producer, (.either (.name "HumanId") (.name "None")), (some "Field(default=None, description='Logical Viper owner.')")⟩,
      ⟨"workspace", .storage, (.either (.name "HumanId") (.name "None")), (some "Field(default=None, description='Logical Viper workspace.')")⟩,
      ⟨"revision", .fields, (.either (.name "SHA256") (.name "None")), (some "Field(default=None, description='Content-derived Viper revision when known.')")⟩,
      ⟨"path", .storage, (.either (.name "RelPath") (.name "None")), (some "Field(default=None, description='Repository-relative artifact path when known.')")⟩,
      ⟨"bytes", .fields, (.either (.name "int") (.name "None")), (some "Field(default=None, description='Expected object byte count.')")⟩,
      ⟨"file_count", .fields, (.either (.name "int") (.name "None")), (some "Field(default=None, description='Number of manifest members when the operation handles a seal.')")⟩
    ], []⟩
  ], ["format_gcs_progress_event", "stderr_gcs_progress"]⟩

private def m__generation_cache : Module :=
  ⟨"_generation_cache.py", [
    ⟨"GenerationProof", .implementation, [], [], ["__init__", "matches", "save"]⟩
  ], ["private_cache"]⟩

private def m__git_proof : Module :=
  ⟨"_git_proof.py", [
    ⟨"GitFileProof", .evidence, ["ProtocolModel"], [
      ⟨"reference", .evidence, (.specialize "ResolvedFileRef" [(.name "GitFileRef")]), (some "Field(description='Original Git file identity.')")⟩,
      ⟨"commit_object", .evidence, (.name "str"), (some "Field(description='Raw Git commit object, encoded as hex.')")⟩,
      ⟨"tree_objects", .evidence, (.specialize "tuple" [(.name "str"), (.name "...")]), (some "Field(min_length=1, description='Git directory objects in path order, encoded as hex.')")⟩
    ], ["_check_objects"]⟩
  ], ["_object_id", "_tree_entry", "_commit_tree", "_file_object_id", "capture_git_file_proof", "verify_git_file_proof", "proof_member_path"]⟩

private def m__graph : Module :=
  ⟨"_graph.py", [
    ⟨"_ReadBudget", .implementation, ["Protocol"], [], ["prepare_reader", "check"]⟩,
    ⟨"PromotionInventory", .evidence, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "Field(default=1, description='Inventory format version.')")⟩,
      ⟨"roots", .evidence, (.specialize "tuple" [(.name "RunFile"), (.name "...")]), (some "Field(min_length=1, description='Runs to publish.')")⟩,
      ⟨"supporting_roots", .evidence, (.specialize "tuple" [(.specialize "SerializeAsAny" [(.either (.either (.name "StageResultRef") (.name "ResolvedFileRef")) (.name "TerminalFile"))]), (.name "...")]), (some "Field(default=(), description='Additional saved runs, stages, and source files.')")⟩,
      ⟨"required_files", .evidence, (.specialize "dict" [(.name "str"), (.name "ResolvedFileRef")]), (some "Field(description='Expected files, keyed by their role in the application.')")⟩
    ], []⟩,
    ⟨"RunGraphReader", .implementation, [], [], ["__init__", "_record_file", "discover_snapshot", "discover_inventory", "read_document", "document_decoder", "discover_reference", "discover_snapshot_document", "discover_plan_document", "discover_plan_members", "discover_stage_reference", "discover_typed"]⟩
  ], ["register_stage_artifacts", "enroll_run", "enroll_plan_inputs"]⟩

private def m__hf_publication : Module :=
  ⟨"_hf_publication.py", [

  ], ["private_path", "check_target", "check_layout", "check_inventory", "repository_token"]⟩

private def m__jax_runtime : Module :=
  ⟨"_jax_runtime.py", [

  ], ["process_environment", "apply_controls", "observe_controls", "observe_versions", "select_cuda_device", "_nvidia_devices", "observe_cuda"]⟩

private def m__journal_encoder : Module :=
  ⟨"_journal_encoder.py", [

  ], ["_file_identity", "encode", "main"]⟩

private def m__lean_replay : Module :=
  ⟨"_lean_replay.py", [

  ], ["verify"]⟩

private def m__local_scope : Module :=
  ⟨"_local_scope.py", [

  ], ["local_scope_root", "scoped_local_resolution"]⟩

private def m__measurement : Module :=
  ⟨"_measurement.py", [

  ], ["citations", "metric_evidence_path", "metric_evidence", "metric_snapshot", "display", "observations"]⟩

private def m__methods : Module :=
  ⟨"_methods.py", [
    ⟨"Computation", .definition, [], [
      ⟨"name", .definition, (.name "str"), none⟩,
      ⟨"version", .context, (.name "str"), none⟩,
      ⟨"specification", .definition, (.name "str"), none⟩,
      ⟨"sha256", .evidence, (.name "str"), none⟩
    ], ["inputs", "source", "__signature__", "bind", "encode", "execute_packet", "replay", "__call__", "__deepcopy__"]⟩
  ], ["_natural", "_coordinate", "_vector", "_matrix", "_kmeans", "_mse", "_silhouette", "_dump", "_fraction", "lookup", "registered", "check_name"]⟩

private def m__metric_access : Module :=
  ⟨"_metric_access.py", [
    ⟨"MetricAccess", .view, [], [], ["__getitem__", "value", "bits", "assignments", "centers", "inertia", "iterations", "converged", "lower", "upper", "bounds", "_issued_ref", "ref", "status", "metric_id", "epoch", "step", "reason", "operation", "line", "exact", "field"]⟩,
    ⟨"VerificationAccess", .view, [], [], ["subject"]⟩
  ], []⟩

private def m__metric_bank : Module :=
  ⟨"_metric_bank.py", [

  ], ["evaluate"]⟩

private def m__metric_batch : Module :=
  ⟨"_metric_batch.py", [

  ], ["_words", "_content", "_issued", "evidence", "_verified", "_fields", "exact", "selected_fields", "_statistics", "selections"]⟩

private def m__metric_call : Module :=
  ⟨"_metric_call.py", [
    ⟨"NativeObservation", .observation, ["ProtocolModel"], [
      ⟨"route", .context, (.specialize "Literal" [(.name "'native'")]), none⟩,
      ⟨"status", .context, (.specialize "Literal" [(.name "'native'")]), none⟩,
      ⟨"framework", .context, (.name "str"), (some "Field(min_length=1)")⟩,
      ⟨"reason", .behavior, (.either (.name "Reason") (.specialize "Literal" [(.name "'observed'")])), none⟩,
      ⟨"operation", .behavior, (.either (.name "str") (.name "None")), none⟩,
      ⟨"line", .context, (.either (.name "int") (.name "None")), none⟩,
      ⟨"owner", .producer, (.name "str"), (some "Field(min_length=1)")⟩,
      ⟨"plan", .definition, (.name "SHA256"), none⟩,
      ⟨"sources", .source, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"fields", .fields, (.specialize "tuple" [(.name "str"), (.name "...")]), (some "Field(min_length=1)")⟩
    ], ["validate_output"]⟩,
    ⟨"WorkerTrace", .evidence, ["ProtocolModel"], [
      ⟨"job", .producer, (.name "SHA256"), none⟩,
      ⟨"mode", .behavior, (.specialize "Literal" [(.name "'shared'"), (.name "'reference'")]), none⟩,
      ⟨"nodes", .definition, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.specialize "tuple" [(.name "int"), (.name "...")])]), (.name "...")]), none⟩,
      ⟨"occurrences", .arguments, (.specialize "tuple" [(.specialize "tuple" [(.specialize "tuple" [(.name "int"), (.name "...")]), (.name "int")]), (.name "...")]), none⟩,
      ⟨"visits", .evidence, (.specialize "tuple" [(.name "int"), (.name "...")]), none⟩,
      ⟨"plans", .evidence, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "...")]), (.name "...")]), none⟩,
      ⟨"costs", .evidence, (.specialize "tuple" [(.name "int"), (.name "...")]), none⟩,
      ⟨"winner", .evidence, (.name "int"), none⟩
    ], ["validate_counts"]⟩,
    ⟨"Arithmetic", .evidence, ["ProtocolModel"], [
      ⟨"route", .context, (.specialize "Literal" [(.name "'portable'")]), none⟩,
      ⟨"status", .context, (.specialize "Literal" [(.name "'certified'")]), none⟩,
      ⟨"framework", .context, (.specialize "Literal" [(.name "'NumPy'"), (.name "'PyTorch'"), (.name "'JAX'")]), none⟩,
      ⟨"frontend_version", .context, (.either (.name "str") (.name "None")), (some "Field(default=None, exclude_if=lambda x: x is None)")⟩,
      ⟨"backend", .context, (.specialize "Literal" [(.name "'exact-cpu'")]), none⟩,
      ⟨"guarantee", .context, (.specialize "Literal" [(.name "'exact-expression-v2'")]), none⟩,
      ⟨"reason", .behavior, (.name "None"), (some "None")⟩,
      ⟨"operation", .behavior, (.name "None"), (some "None")⟩,
      ⟨"line", .context, (.name "None"), (some "None")⟩,
      ⟨"owner", .producer, (.name "str"), (some "Field(min_length=1)")⟩,
      ⟨"plan", .definition, (.name "SHA256"), none⟩,
      ⟨"sources", .source, (.specialize "tuple" [(.name "str"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"fields", .fields, (.specialize "tuple" [(.name "str"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"source_sha256", .evidence, (.name "SHA256"), none⟩,
      ⟨"numpy_version", .context, (.name "str"), none⟩,
      ⟨"checker_sha256", .evidence, (.name "SHA256"), none⟩,
      ⟨"executions", .evidence, (.specialize "tuple" [(.name "str"), (.name "str")]), none⟩,
      ⟨"traces", .evidence, (.either (.specialize "tuple" [(.name "WorkerTrace"), (.name "WorkerTrace")]) (.name "None")), (some "Field(default=None, exclude_if=lambda x: x is None)")⟩,
      ⟨"exact", .fields, (.name "ExactFields"), none⟩,
      ⟨"words", .fields, (.name "FieldBits"), none⟩
    ], ["checksum"]⟩,
    ⟨"PortableObservation", .observation, ["Arithmetic"], [
      ⟨"receipt", .evidence, (.name "SHA256"), none⟩
    ], ["validate_output", "check_scalar"]⟩,
    ⟨"SpecificationObservation", .observation, ["ProtocolModel"], [
      ⟨"route", .context, (.specialize "Literal" [(.name "'specification'")]), (some "'specification'")⟩,
      ⟨"status", .context, (.specialize "Literal" [(.name "'certified'")]), (some "'certified'")⟩,
      ⟨"kind", .definition, (.specialize "Literal" [(.name "'boolean-rates'"), (.name "'rational'"), (.name "'registered'")]), none⟩,
      ⟨"dependencies", .source, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "str"), (.name "str")]), (.name "...")]), (some "()")⟩,
      ⟨"definition", .definition, (.name "str"), (some "Field(min_length=1)")⟩,
      ⟨"specification_sha256", .definition, (.name "SHA256"), none⟩,
      ⟨"checker_sha256", .evidence, (.name "SHA256"), none⟩,
      ⟨"owner", .producer, (.name "SHA256"), none⟩,
      ⟨"plan", .definition, (.name "SHA256"), none⟩,
      ⟨"receipt", .evidence, (.name "SHA256"), none⟩,
      ⟨"fields", .fields, (.specialize "tuple" [(.name "str"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"exact", .fields, (.name "ExactFields"), none⟩,
      ⟨"words", .fields, (.name "FieldBits"), none⟩,
      ⟨"reason", .behavior, (.name "None"), (some "None")⟩,
      ⟨"operation", .behavior, (.name "None"), (some "None")⟩,
      ⟨"line", .context, (.name "None"), (some "None")⟩
    ], ["validate_output", "check_scalar"]⟩,
    ⟨"Group", .representation, [], [
      ⟨"file", .source, (.either (.name "_FileObject") (.specialize "tuple" [(.name "bytes"), (.name "...")])), none⟩,
      ⟨"columns", .selector, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"rows", .selector, (.specialize "tuple" [(.name "int"), (.name "...")]), none⟩,
      ⟨"value", .value, (.name "Any"), (some "field(repr=False, compare=False)")⟩,
      ⟨"origin", .source, (.either (.name "str") (.name "None")), (some "None")⟩
    ], ["__post_init__", "check", "snapshot"]⟩,
    ⟨"_Rows", .selector, [], [
      ⟨"_group", .source, (.name "Group"), (some "field(repr=False)")⟩
    ], ["__repr__"]⟩,
    ⟨"_Preview", .view, [], [
      ⟨"_plan", .definition, (.name "BoundPlan"), (some "field(repr=False)")⟩
    ], ["fields", "eligible", "frontend", "reason", "operation", "line", "__repr__"]⟩,
    ⟨"BoundPlan", .application, [], [
      ⟨"route", .context, (.specialize "Literal" [(.name "'native'"), (.name "'portable'")]), none⟩,
      ⟨"frontend", .value, (.name "str"), none⟩,
      ⟨"reason", .behavior, (.either (.name "Reason") (.name "None")), none⟩,
      ⟨"operation", .behavior, (.either (.name "str") (.name "None")), none⟩,
      ⟨"line", .context, (.either (.name "int") (.name "None")), none⟩,
      ⟨"expression", .definition, (.either (.name "_metric_numpy.Admission") (.name "None")), (some "field(repr=False)")⟩,
      ⟨"sources", .source, (.specialize "tuple" [(.name "str"), (.name "...")]), (some "field(repr=False)")⟩,
      ⟨"digest", .value, (.name "str"), (some "field(repr=False)")⟩,
      ⟨"_fn", .value, (.specialize "Callable" [(.name "..."), (.name "Any")]), (some "field(repr=False)")⟩,
      ⟨"_args", .value, (.specialize "tuple" [(.name "Any"), (.name "...")]), (some "field(repr=False)")⟩,
      ⟨"_kwargs", .value, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "Any")]), (.name "...")]), (some "field(repr=False)")⟩
    ], ["fields", "eligible", "__repr__", "__reduce__"]⟩,
    ⟨"Result", .result, [], [
      ⟨"fields", .fields, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "float")]), (.name "...")]), none⟩,
      ⟨"evidence", .evidence, (.name "Observation"), none⟩,
      ⟨"named", .definition, (.name "bool"), (some "False")⟩
    ], ["value", "status"]⟩
  ], ["_framework", "_array", "_names", "_cell_guard", "_builtin_class", "_gradient", "_quantization", "_guard_item", "_guard", "_source", "_binding", "_module_members", "_foreign_operation", "_library_function", "_limit", "_unwrap", "_check_option", "_operands", "prepare", "_scalar", "execute_bound", "_failure", "observed_scalar", "stateful_observation", "inspect_metric", "_row_values", "_selected_value", "selected_rows", "snapshot_inputs"]⟩

private def m__metric_numpy : Module :=
  ⟨"_metric_numpy.py", [
    ⟨"_Request", .application, ["ProtocolModel"], [
      ⟨"names", .value, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"scalars", .value, (.specialize "tuple" [(.name "str"), (.name "...")]), (some "()")⟩,
      ⟨"inputs", .arguments, (.name "Projection"), none⟩,
      ⟨"fields", .fields, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "tree.Node")]), (.name "...")]), none⟩,
      ⟨"checker", .evidence, (.name "_FileIdentity"), none⟩
    ], []⟩,
    ⟨"Admission", .authorization, [], [
      ⟨"trace", .evidence, (.name "numpy.Capture"), none⟩,
      ⟨"request", .value, (.name "_Request"), none⟩,
      ⟨"fingerprint", .value, (.name "str"), none⟩
    ], []⟩,
    ⟨"CheckerUnavailable", .failure, ["VerificationError"], [], []⟩,
    ⟨"_Job", .execution, ["ProtocolModel"], [
      ⟨"owner", .producer, (.name "str"), none⟩,
      ⟨"plan", .definition, (.name "SHA256"), none⟩,
      ⟨"execution", .producer, (.name "str"), none⟩,
      ⟨"mode", .behavior, (.name "graph.Mode"), none⟩,
      ⟨"request", .value, (.name "_Request"), none⟩
    ], []⟩,
    ⟨"_Reply", .result, ["ProtocolModel"], [
      ⟨"trace", .evidence, (.name "WorkerTrace"), none⟩,
      ⟨"exact", .fields, (.name "ExactFields"), none⟩
    ], []⟩,
    ⟨"_Call", .application, ["ProtocolModel"], [
      ⟨"starts", .producer, (.either (.specialize "tuple" [(.name "str"), (.name "str")]) (.name "None")), (some "None")⟩,
      ⟨"request", .value, (.name "_Request"), none⟩,
      ⟨"program", .definition, (.name "str"), none⟩,
      ⟨"owner", .producer, (.name "str"), none⟩,
      ⟨"plan", .definition, (.name "SHA256"), none⟩,
      ⟨"sources", .source, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"source_sha256", .evidence, (.name "SHA256"), none⟩,
      ⟨"numpy_version", .context, (.name "str"), none⟩,
      ⟨"framework", .context, (.specialize "Literal" [(.name "'NumPy'"), (.name "'PyTorch'"), (.name "'JAX'")]), none⟩,
      ⟨"frontend_version", .context, (.name "str"), none⟩
    ], []⟩,
    ⟨"_RationalCall", .application, ["ProtocolModel"], [
      ⟨"checker", .evidence, (.name "_FileIdentity"), none⟩,
      ⟨"invocation", .producer, (.name "str"), none⟩,
      ⟨"inputs", .arguments, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"scalar", .definition, (.specialize "dict" [(.name "str"), (.name "Any")]), none⟩,
      ⟨"values", .arguments, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "str")]), (.name "...")]), none⟩
    ], []⟩,
    ⟨"_RationalReply", .result, ["ProtocolModel"], [
      ⟨"job", .producer, (.name "SHA256"), none⟩,
      ⟨"checker", .evidence, (.name "SHA256"), none⟩,
      ⟨"value", .fields, (.either (.specialize "tuple" [(.name "str"), (.name "str"), (.name "str")]) (.name "None")), none⟩
    ], []⟩,
    ⟨"_RegisteredCall", .application, ["ProtocolModel"], [
      ⟨"checker", .evidence, (.name "_FileIdentity"), none⟩,
      ⟨"invocation", .producer, (.name "str"), none⟩,
      ⟨"name", .definition, (.name "str"), none⟩,
      ⟨"packet", .arguments, (.name "str"), none⟩
    ], []⟩,
    ⟨"_RegisteredReply", .result, ["ProtocolModel"], [
      ⟨"job", .producer, (.name "SHA256"), none⟩,
      ⟨"checker", .evidence, (.name "SHA256"), none⟩,
      ⟨"output", .fields, (.name "str"), none⟩
    ], []⟩
  ], ["admit", "run_worker", "_validate_trace", "_dispatch", "_uses", "_verify", "_operand", "_program", "_validate_source", "validate_traces", "_checker_pin", "stage_service", "rational_values", "check_registered_evaluator", "registered_values", "serve", "execute", "replay_call", "execute_call", "_calculate"]⟩

private def m__metric_records : Module :=
  ⟨"_metric_records.py", [

  ], ["require_workspace", "_records", "stage_results", "upstream_result", "_coordinates", "_recording", "issue_stage_batch", "_issued_call", "_verified_run", "verification_session", "_membership", "require_stage_membership", "_specification_record", "selected_parent", "_certificate", "publish_stage_batch", "_native_observation", "validate_recording", "_verdict", "publish", "native", "_check", "_bind", "load", "audit", "read_references", "expression", "checked_fields"]⟩

private def m__metric_signature : Module :=
  ⟨"_metric_signature.py", [
    ⟨"MetricSignature", .signature, ["ProtocolModel"], [
      ⟨"names", .constraints, (.specialize "tuple" [(.name "Symbol"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"positional_only", .constraints, (.name "int"), (some "Field(strict=True, ge=0)")⟩,
      ⟨"value_type", .constraints, (.name "CallableRef"), none⟩,
      ⟨"result", .constraints, (.specialize "Literal" [(.name "'float64'")]), none⟩,
      ⟨"joint", .constraints, (.name "JointRule"), none⟩
    ], ["validate_roles", "wire"]⟩,
    ⟨"SpecificationBinding", .signature, ["ProtocolModel"], [
      ⟨"kind", .constraints, (.specialize "Literal" [(.name "'boolean-rates'"), (.name "'rational'"), (.name "'registered'")]), none⟩,
      ⟨"definition", .definition, (.name "str"), (some "Field(pattern='^[A-Za-z][A-Za-z0-9_]*(\\\\.[A-Za-z][A-Za-z0-9_]*)+$')")⟩,
      ⟨"specification_sha256", .definition, (.name "SHA256"), none⟩,
      ⟨"plan", .definition, (.name "SHA256"), none⟩
    ], []⟩,
    ⟨"ArraySignature", .signature, ["ProtocolModel"], [
      ⟨"version", .context, (.specialize "Literal" [(.name "'metric/array/v1'")]), none⟩,
      ⟨"names", .value, (.specialize "tuple" [(.name "Symbol"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"positional_only", .value, (.name "int"), (some "Field(strict=True, ge=0)")⟩,
      ⟨"keyword_only", .value, (.specialize "tuple" [(.name "Symbol"), (.name "...")]), none⟩,
      ⟨"optional", .value, (.specialize "tuple" [(.name "Symbol"), (.name "...")]), none⟩,
      ⟨"annotated", .value, (.name "bool"), (some "Field(strict=True)")⟩,
      ⟨"specification", .definition, (.either (.name "SpecificationBinding") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩
    ], ["check_layout"]⟩
  ], ["registered_reference", "registered_implementation", "registered_signature", "_array_annotation", "_direct_parameters", "_array_shape", "_annotation", "_function", "_context_role", "_metric_decorator", "check_source", "derive", "check_assignments"]⟩

private def m__modules : Module :=
  ⟨"_modules.py", [
    ⟨"_SourceLoader", .implementation, ["SourceFileLoader"], [], ["get_code"]⟩,
    ⟨"_WorkspaceImports", .implementation, [], [], ["__init__", "find_spec"]⟩
  ], ["verify_artifact_loader_bytes", "execute_source", "load_module"]⟩

private def m__mse : Module :=
  ⟨"_mse.py", [

  ], ["check"]⟩

private def m__occurrence : Module :=
  ⟨"_occurrence.py", [
    ⟨"ObservationModel", .observation, ["ProtocolModel"], [
      ⟨"ordinal", .selector, (.name "Natural"), none⟩,
      ⟨"field", .selector, (.name "HumanId"), none⟩,
      ⟨"binding", .fields, (.specialize "tuple" [(.specialize "tuple" [(.name "Symbol"), (.name "Natural"), (.name "Natural")]), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"outcome", .fields, (.name "Outcome"), none⟩
    ], []⟩
  ], []⟩

private def m__offload : Module :=
  ⟨"_offload.py", [
    ⟨"PublicationError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"PublicationRetryError", .failure, ["PublicationError"], [], []⟩,
    ⟨"PublicationStatus", .view, ["ProtocolModel"], [
      ⟨"operation_path", .fields, (.name "Path"), none⟩,
      ⟨"status", .fields, (.specialize "Literal" [(.name "'pending'"), (.name "'complete'"), (.name "'failed'")]), none⟩,
      ⟨"completed", .fields, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"total", .fields, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"cleaned", .fields, (.name "bool"), (some "False")⟩,
      ⟨"error", .fields, (.either (.name "str") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"Operation", .value, ["ProtocolModel"], [
      ⟨"id", .value, (.name "str"), (some "Field(pattern='^[0-9a-f]{32}$')")⟩,
      ⟨"root", .storage, (.name "AbsolutePath"), none⟩,
      ⟨"store", .value, (.name "RelPath"), none⟩,
      ⟨"targets", .value, (.specialize "tuple" [(.name "PublicationTarget"), (.name "...")]), none⟩,
      ⟨"status", .value, (.specialize "Literal" [(.name "'running'"), (.name "'succeeded'"), (.name "'failed'")]), (some "'running'")⟩,
      ⟨"refs", .value, (.specialize "tuple" [(.name "ResolvedFileRef"), (.name "...")]), (some "()")⟩,
      ⟨"locations", .value, (.specialize "tuple" [(.specialize "tuple" [(.name "ResolvedFileRef"), (.name "LocalSource")]), (.name "...")]), (some "()")⟩,
      ⟨"jobs", .value, (.specialize "tuple" [(.name "SHA256"), (.name "...")]), (some "()")⟩,
      ⟨"terminals", .value, (.specialize "dict" [(.name "RelPath"), (.name "TerminalFile")]), (some "Field(default_factory=dict)")⟩,
      ⟨"published", .value, (.name "bool"), (some "False")⟩,
      ⟨"cleaned", .value, (.name "bool"), (some "False")⟩,
      ⟨"attempts", .evidence, (.name "int"), (some "0")⟩,
      ⟨"ready_at", .value, (.name "float"), (some "0.0")⟩,
      ⟨"error", .value, (.either (.name "str") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"PublicationJob", .execution, ["ProtocolModel"], [
      ⟨"inventory", .source, (.name "SnapshotInventory"), none⟩,
      ⟨"source_copy_digest", .source, (.either (.name "SHA256") (.name "None")), (some "None")⟩,
      ⟨"status", .context, (.specialize "Literal" [(.name "'pending'"), (.name "'complete'"), (.name "'failed'")]), (some "'pending'")⟩,
      ⟨"attempts", .evidence, (.name "int"), (some "0")⟩,
      ⟨"ready_at", .context, (.name "float"), (some "0.0")⟩,
      ⟨"copies", .storage, (.specialize "tuple" [(.name "SnapshotCopy"), (.name "...")]), (some "()")⟩,
      ⟨"error", .context, (.either (.name "str") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"PublicationSession", .execution, [], [], ["__init__", "hold", "_remember", "has_verified_copies", "admit", "record_path", "record_terminal", "note_result", "refs", "close", "_has_backed_selections"]⟩,
    ⟨"_PublicationWait", .implementation, [], [], ["__init__", "pause"]⟩
  ], ["current_session", "bind_session", "_operation_root", "publication_member_path", "_check_operation", "operation_lock", "load_operation", "operations", "terminals", "save_operation", "_job_path", "_check_job", "load_job", "save_job", "source_pin", "cleaned_handoff_jobs", "admit_handoff", "start_publication_worker", "session_scope", "_jobs", "_status", "_wake_if_idle", "_publication_detail", "read_publication_status", "read_publication_copies", "copy_matches_target", "_verify_copy_targets", "completed_copies", "retry_publication"]⟩

private def m__ontology : Module :=
  ⟨"_ontology.py", [
    ⟨"ArtifactRef", .reference, ["ProtocolModel", "Generic[S, T]"], [
      ⟨"digest", .source, (.name "SHA256"), none⟩,
      ⟨"selector", .selector, (.name "Selector"), (some "()")⟩
    ], ["select"]⟩,
    ⟨"Definition", .definition, ["ProtocolModel"], [
      ⟨"purpose", .definition, (.name "Purpose"), none⟩,
      ⟨"implementation", .definition, (.name "SHA256"), none⟩,
      ⟨"inputs", .arguments, (.specialize "tuple" [(.name "NonEmptyStr"), (.name "...")]), none⟩,
      ⟨"outputs", .definition, (.specialize "tuple" [(.name "NonEmptyStr"), (.name "...")]), none⟩,
      ⟨"nullable", .definition, (.specialize "tuple" [(.name "NonEmptyStr"), (.name "...")]), (some "()")⟩
    ], []⟩,
    ⟨"Application", .application, ["ProtocolModel"], [
      ⟨"definition", .definition, (.name "ArtifactRef"), none⟩,
      ⟨"arguments", .arguments, (.specialize "tuple" [(.specialize "tuple" [(.name "NonEmptyStr"), (.name "ArtifactRef")]), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Assignment", .authorization, ["ProtocolModel"], [
      ⟨"scope", .producer, (.name "NonEmptyStr"), none⟩,
      ⟨"calls", .arguments, (.specialize "tuple" [(.name "Application"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Execution", .execution, ["ProtocolModel"], [
      ⟨"assignment", .context, (.name "ArtifactRef"), none⟩,
      ⟨"starts", .context, (.specialize "tuple" [(.name "NonEmptyStr"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Data", .representation, ["ProtocolModel"], [
      ⟨"format", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"content", .value, (.name "bytes"), none⟩
    ], []⟩,
    ⟨"Verdict", .verification, ["ProtocolModel"], [
      ⟨"decision", .evidence, (.name "Decision"), none⟩,
      ⟨"reason", .fields, (.name "NonEmptyStr"), none⟩
    ], []⟩,
    ⟨"Recording", .provenance, ["ProtocolModel"], [
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"attempt_id", .producer, (.name "int"), (some "Field(strict=True, ge=1)")⟩,
      ⟨"stage_id", .producer, (.name "StageId"), none⟩,
      ⟨"measured_at", .producer, (.name "AwareDatetime"), none⟩,
      ⟨"epoch", .producer, (.either (.name "Position") (.name "None")), (some "None")⟩,
      ⟨"step", .producer, (.either (.name "Position") (.name "None")), (some "None")⟩,
      ⟨"evidence", .evidence, (.either (.name "NonEmptyStr") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩
    ], []⟩,
    ⟨"_Result", .result, ["ProtocolModel"], [
      ⟨"producer", .producer, (.name "Producer"), none⟩,
      ⟨"fields", .fields, (.name "Fields"), none⟩
    ], ["validate_recording"]⟩,
    ⟨"Result", .result, ["MetricAccess", "_Result[ArtifactRef[Any, Any], MetricFields]", "Generic[Payload]"], [], ["payload"]⟩,
    ⟨"VerificationResult", .result, ["VerificationAccess", "_Result[ArtifactRef, Verdict]"], [], []⟩,
    ⟨"History", .representation, ["ProtocolModel"], [
      ⟨"scope", .producer, (.name "NonEmptyStr"), none⟩,
      ⟨"observations", .value, (.specialize "tuple" [(.either (.name "Result") (.name "ArtifactRef")), (.name "...")]), none⟩
    ], []⟩
  ], []⟩

private def m__ontology_cloud : Module :=
  ⟨"_ontology_cloud.py", [
    ⟨"Coverage", .evidence, [], [
      ⟨"records", .evidence, (.specialize "set" [(.name "str")]), (some "field(default_factory=set)")⟩,
      ⟨"bindings", .evidence, (.specialize "dict" [(.specialize "tuple" [(.name "str"), (.name "str"), (.name "int")]), (.name "str")]), (some "field(default_factory=dict)")⟩
    ], ["add", "missing"]⟩
  ], ["local_state", "contains", "_index_path", "_read_index", "local_coverage", "_discovered_copies", "discover", "_remote_indexes", "prepare", "capture", "restore"]⟩

private def m__ontology_pack : Module :=
  ⟨"_ontology_pack.py", [
    ⟨"PackIndex", .representation, [], [
      ⟨"payload", .fields, (.name "str"), none⟩,
      ⟨"records", .evidence, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"bindings", .evidence, (.specialize "tuple" [(.name "Binding"), (.name "...")]), none⟩
    ], ["encode", "decode"]⟩
  ], ["encode", "is_digest", "pack_members"]⟩

private def m__packed_diagnostics : Module :=
  ⟨"_packed_diagnostics.py", [
    ⟨"Grouping", .selector, [], [
      ⟨"offsets", .selector, (.name "np.ndarray"), none⟩,
      ⟨"indices", .selector, (.name "np.ndarray"), none⟩,
      ⟨"complement", .selector, (.name "np.ndarray"), none⟩,
      ⟨"lengths", .selector, (.name "np.ndarray"), none⟩
    ], ["__init__"]⟩
  ], ["_load", "frozen", "signed", "words", "_ptr", "_wide", "projection", "_project", "summarize", "resident", "project_shared", "project_values"]⟩

private def m__paper_build : Module :=
  ⟨"_paper_build.py", [

  ], ["_digest", "_paths", "_inputs", "_evidence", "_prepare", "_check_metadata", "_receipt", "_publish", "build", "verify"]⟩

private def m__plan_formulas : Module :=
  ⟨"_plan_formulas.py", [

  ], ["input", "add", "sub", "scale", "vsub", "dot", "mean"]⟩

private def m__portable_bank : Module :=
  ⟨"_portable_bank.py", [
    ⟨"Demand", .authorization, [], [
      ⟨"ordinal", .context, (.name "int"), none⟩,
      ⟨"pin", .context, (.name "Pin"), none⟩,
      ⟨"root", .storage, (.name "bytes"), none⟩,
      ⟨"fields", .context, (.specialize "tuple" [(.name "Formula"), (.name "...")]), none⟩,
      ⟨"bindings", .arguments, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "Selection")]), (.name "...")]), none⟩
    ], []⟩
  ], ["_keys", "_leaf", "_root", "_fold", "issue", "verify"]⟩

private def m__portable_batch : Module :=
  ⟨"_portable_batch.py", [
    ⟨"Call", .application, [], [
      ⟨"ordinal", .arguments, (.name "int"), none⟩,
      ⟨"plan", .definition, (.name "Plan"), none⟩,
      ⟨"artifact", .source, (.name "Path"), none⟩
    ], []⟩,
    ⟨"ProjectedCall", .application, [], [
      ⟨"ordinal", .arguments, (.name "int"), none⟩,
      ⟨"pin", .arguments, (.name "BoundPin"), none⟩,
      ⟨"artifact", .source, (.name "bytes"), none⟩,
      ⟨"fields", .arguments, (.specialize "tuple" [(.name "Formula"), (.name "...")]), none⟩,
      ⟨"bindings", .arguments, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "Selection")]), (.name "...")]), none⟩,
      ⟨"projection", .arguments, (.name "bytes"), none⟩
    ], []⟩
  ], ["_projected_request", "_requests", "_verify", "verify_batch", "evaluate_batch"]⟩

private def m__portable_checker : Module :=
  ⟨"_portable_checker.py", [

  ], ["_run", "replay", "evaluate", "evaluate_scalar", "evaluate_exact", "confirm", "specification"]⟩

private def m__portable_columns : Module :=
  ⟨"_portable_columns.py", [
    ⟨"Column", .representation, [], [
      ⟨"values", .value, (.name "_Array"), none⟩,
      ⟨"denominator", .value, (.name "int"), (some "1")⟩,
      ⟨"axis", .value, (.either (.name "_Axis") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"Exact", .value, [], [
      ⟨"numerators", .value, (.name "_Array"), none⟩,
      ⟨"denominator", .value, (.either (.name "int") (.name "_Array")), none⟩
    ], ["fractions"]⟩,
    ⟨"Program", .definition, [], [
      ⟨"output", .value, (.name "str"), none⟩,
      ⟨"route", .context, (.name "str"), none⟩,
      ⟨"operations", .value, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"guards", .value, (.name "int"), none⟩,
      ⟨"run", .value, (.specialize "Callable" [(.name "[]"), (.either (.name "Exact") (.name "_Array"))]), none⟩
    ], []⟩,
    ⟨"_Node", .definition, [], [
      ⟨"op", .behavior, (.name "str"), none⟩,
      ⟨"args", .arguments, (.specialize "tuple" [(.name "_Term"), (.name "...")]), none⟩,
      ⟨"limit", .constraints, (.name "int"), none⟩,
      ⟨"width", .constraints, (.name "int"), (some "0")⟩
    ], []⟩,
    ⟨"_Ratio", .value, [], [
      ⟨"n", .value, (.name "_Term"), none⟩,
      ⟨"d", .value, (.name "_Term"), (some "1")⟩
    ], []⟩,
    ⟨"_Builder", .implementation, [], [], ["__init__", "node", "leaf", "require", "mul", "add", "normalize", "combine", "_combine", "power", "vector", "dot", "reduce", "lower"]⟩
  ], ["_snapshot", "_integers", "_bound", "_order", "_operation", "_pack_reductions", "_kernel", "_limit", "_integer", "_check", "_round32", "_rounded", "_retry_rows", "_short_product", "_quotient", "_literal_shift", "_planes64", "_native", "_direct", "_finish", "_circuit", "_canonical", "_positive", "_specialized", "_emit", "prepare", "_literal", "_bind_row", "checked_run"]⟩

private def m__portable_energy : Module :=
  ⟨"_portable_energy.py", [
    ⟨"_Job", .application, ["ct.Structure"], [
      ⟨"owners", .arguments, (.specialize "tuple" [(.name "ct.c_void_p"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Energy", .implementation, [], [
      ⟨"count", .behavior, (.name "int"), none⟩,
      ⟨"batch", .behavior, (.name "int"), none⟩,
      ⟨"digit", .behavior, (.name "int"), none⟩,
      ⟨"bound", .behavior, (.name "int"), none⟩,
      ⟨"costs", .behavior, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "int")]), (.name "...")]), none⟩,
      ⟨"run", .producer, (.specialize "Callable" [(.name "[]"), (.name "int")]), none⟩
    ], ["mode"]⟩,
    ⟨"PairMean", .implementation, [], [
      ⟨"costs", .behavior, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "int")]), (.name "...")]), none⟩,
      ⟨"run", .producer, (.specialize "Callable" [(.name "[]"), (.name "Fraction")]), none⟩
    ], ["mode"]⟩
  ], ["_target", "_build", "_load", "_mode", "_ptr", "prepare", "_plan", "difference", "_difference", "_work", "prepare32", "prepare_products"]⟩

private def m__portable_execution : Module :=
  ⟨"_portable_execution.py", [
    ⟨"_Job", .application, ["ProtocolModel"], [
      ⟨"plan", .definition, (.name "Plan"), (some "Field(description='Original metric definition and input identities.')")⟩,
      ⟨"artifact", .source, (.name "Path"), (some "Field(description='Location of the original source for this worker.')")⟩,
      ⟨"checker", .evidence, (.name "Path"), (some "Field(description='Location of the pinned Lean executable.')")⟩,
      ⟨"authorization", .evidence, (.name "Authorization"), (some "Field(description='Owner and distinct execution IDs assigned before dispatch.')")⟩,
      ⟨"purpose", .arguments, (.name "Purpose"), (some "Field(description='Calculation assigned to this worker.')")⟩
    ], []⟩,
    ⟨"_Execution", .execution, ["ProtocolModel"], [
      ⟨"result", .fields, (.name "FieldBits"), (some "Field(min_length=1, description='Binary64 bits for each requested field in order.')")⟩,
      ⟨"exact", .context, (.name "ExactFields"), (some "Field(min_length=1, description='Ordered values before rounding.')")⟩,
      ⟨"trace", .evidence, (.name "tracing.Trace"), (some "Field(description=\"This worker's executed graph and ordered visits.\")")⟩,
      ⟨"trace_sha256", .context, (.name "SHA256"), (some "Field(description='Identity of the trace and its ordered result.')")⟩
    ], ["input_uses"]⟩,
    ⟨"Record", .evidence, ["ProtocolModel"], [
      ⟨"plan", .definition, (.name "Plan"), (some "Field(description='Original metric definition and input identities.')")⟩,
      ⟨"measurement", .evidence, (.name "_Execution"), (some "Field(description='Ordered uses and result from the measurement calculation.')")⟩,
      ⟨"numerical", .value, (.either (.name "independent.Audit") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩,
      ⟨"verification", .evidence, (.name "_Execution"), (some "Field(description='Ordered uses and result from the independent calculation.')")⟩
    ], []⟩
  ], ["fingerprint", "run_worker", "_dispatch", "check_bindings", "check_original", "execute", "compute_verified", "receipt_identity", "_read_record", "load", "audit"]⟩

private def m__portable_expression : Module :=
  ⟨"_portable_expression.py", [
    ⟨"Input", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'input'")]), (some "Field(default='input', description='Node tag.')")⟩,
      ⟨"role", .definition, (.name "NonEmptyStr"), (some "Field(description='Name of the supplied vector.')")⟩,
      ⟨"axis", .definition, (.name "Axis"), (some "Field(description='Coordinate identifiers in their original order.')")⟩
    ], []⟩,
    ⟨"Mean", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'mean'")]), (some "Field(default='mean', description='Node tag.')")⟩,
      ⟨"collection_name", .definition, (.name "NonEmptyStr"), (some "Field(description='Name of the source collection.')")⟩,
      ⟨"axis", .definition, (.name "Axis"), (some "Field(description='Coordinate identifiers in their original order.')")⟩,
      ⟨"expected_positions", .definition, (.name "Positions"), (some "Field(description='Distinct source positions in the required order.')")⟩
    ], []⟩,
    ⟨"VectorSub", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'vsub'")]), (some "Field(default='vsub', description='Node tag.')")⟩,
      ⟨"left", .definition, (.name "VectorExpr"), (some "Field(description='First operand.')")⟩,
      ⟨"right", .definition, (.name "VectorExpr"), (some "Field(description='Second operand.')")⟩
    ], ["_aligned", "axis"]⟩,
    ⟨"Dot", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'dot'")]), (some "Field(default='dot', description='Node tag.')")⟩,
      ⟨"left", .definition, (.name "VectorExpr"), (some "Field(description='First operand.')")⟩,
      ⟨"right", .definition, (.name "VectorExpr"), (some "Field(description='Second operand.')")⟩
    ], ["_aligned"]⟩,
    ⟨"Binary", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'add'"), (.name "'sub'")]), (some "Field(description='Node tag.')")⟩,
      ⟨"left", .definition, (.name "ScalarExpr"), (some "Field(description='First operand.')")⟩,
      ⟨"right", .definition, (.name "ScalarExpr"), (some "Field(description='Second operand.')")⟩
    ], []⟩,
    ⟨"Scale", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'scale'")]), (some "Field(default='scale', description='Node tag.')")⟩,
      ⟨"factor", .definition, (.name "Rational"), (some "Field(description='Exact rational multiplier.')")⟩,
      ⟨"operand", .definition, (.name "ScalarExpr"), (some "Field(description='Scalar expression to multiply.')")⟩
    ], []⟩
  ], []⟩

private def m__portable_gram : Module :=
  ⟨"_portable_gram.py", [
    ⟨"Prices", .implementation, [], [
      ⟨"integer", .behavior, (.name "int"), (some "128")⟩,
      ⟨"native", .behavior, (.name "int"), (some "1")⟩,
      ⟨"gather", .behavior, (.name "int"), (some "4")⟩,
      ⟨"plane", .behavior, (.name "int"), (some "192")⟩,
      ⟨"launch", .behavior, (.name "int"), (some "4096")⟩,
      ⟨"regroup", .behavior, (.name "int"), (some "1")⟩
    ], ["__post_init__"]⟩,
    ⟨"Block", .implementation, [], [
      ⟨"width", .behavior, (.name "int"), none⟩,
      ⟨"removed", .behavior, (.name "int"), none⟩,
      ⟨"shift", .behavior, (.name "int"), none⟩,
      ⟨"planes", .behavior, (.name "int"), none⟩,
      ⟨"bound", .behavior, (.name "int"), none⟩,
      ⟨"wide_total", .behavior, (.name "bool"), none⟩
    ], []⟩,
    ⟨"Moments", .implementation, [], [
      ⟨"count", .behavior, (.name "int"), none⟩,
      ⟨"denominator", .behavior, (.name "int"), none⟩,
      ⟨"first", .behavior, (.name "int"), none⟩,
      ⟨"second", .behavior, (.name "int"), none⟩
    ], ["total", "mean", "population_variance"]⟩,
    ⟨"_Kernel", .implementation, [], [
      ⟨"stream", .behavior, (.specialize "Callable" [(.name "[]"), (.specialize "Iterator" [(.name "int")])]), none⟩,
      ⟨"total", .behavior, (.specialize "Callable" [(.name "[]"), (.name "int")]), none⟩,
      ⟨"decision", .behavior, (.either (.specialize "Decision" [(.specialize "tuple" [(.name "str"), (.specialize "tuple" [(.name "Block"), (.name "...")])])]) (.name "None")), (some "None")⟩,
      ⟨"energies", .behavior, (.either (.specialize "tuple" [(.name "energy.Energy"), (.name "energy.Energy")]) (.name "None")), (some "None")⟩,
      ⟨"reduction_costs", .behavior, (.either (.specialize "tuple" [(.name "int"), (.name "int")]) (.name "None")), (some "None")⟩
    ], ["__call__"]⟩,
    ⟨"Gram", .implementation, [], [
      ⟨"addresses", .behavior, (.specialize "tuple" [(.name "cs.Address"), (.name "...")]), none⟩,
      ⟨"denominator", .behavior, (.name "int"), none⟩,
      ⟨"shift", .behavior, (.either (.name "int") (.name "None")), none⟩,
      ⟨"norm_bound", .behavior, (.either (.name "int") (.name "None")), none⟩,
      ⟨"numerators", .behavior, (.name "_Kernel"), none⟩
    ], ["total", "mean", "moments", "population_variance", "evaluate"]⟩,
    ⟨"Ordered", .implementation, [], [
      ⟨"addresses", .behavior, (.specialize "tuple" [(.name "cs.Address"), (.name "...")]), none⟩,
      ⟨"weights", .behavior, (.specialize "tuple" [(.name "Fraction"), (.name "...")]), none⟩,
      ⟨"batch", .behavior, (.name "radix.Batch"), none⟩
    ], ["evaluate"]⟩
  ], ["_norm", "_native", "_summary", "_pair_total", "_layouts", "_cost", "_compile", "_panel", "_fixed", "_immutable", "_planes", "_match", "_eligible", "prepare", "prepare_bank", "_full", "_words", "prepare_mean", "prepare_dots", "prepare_ordered"]⟩

private def m__portable_independent : Module :=
  ⟨"_portable_independent.py", [

  ], ["block", "_times", "_sum", "_step", "_decision", "audit", "packet"]⟩

private def m__portable_moments : Module :=
  ⟨"_portable_moments.py", [

  ], ["digit_planes", "_restore_planes", "plane_sum", "plane_dot", "_integers", "_radix", "_refine", "_screen", "device_plan", "plan"]⟩

private def m__portable_numpy : Module :=
  ⟨"_portable_numpy.py", [
    ⟨"Unsupported", .failure, ["Exception"], [], []⟩,
    ⟨"Ref", .reference, ["NamedTuple"], [
      ⟨"slot", .value, (.name "int"), none⟩
    ], []⟩,
    ⟨"Call", .application, ["NamedTuple"], [
      ⟨"op", .behavior, (.name "str"), none⟩,
      ⟨"args", .arguments, (.specialize "tuple" [(.name "_Operand"), (.name "...")]), none⟩,
      ⟨"options", .value, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "_Literal")]), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Event", .execution, ["NamedTuple"], [
      ⟨"kind", .value, (.name "str"), none⟩,
      ⟨"call", .value, (.name "Call"), none⟩,
      ⟨"shape", .constraints, (.specialize "tuple" [(.name "int"), (.name "...")]), (some "()")⟩
    ], []⟩,
    ⟨"Observed", .observation, ["NamedTuple"], [
      ⟨"inputs", .arguments, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.specialize "tuple" [(.name "int"), (.name "...")])]), (.name "...")]), none⟩,
      ⟨"named", .value, (.name "bool"), none⟩,
      ⟨"events", .value, (.specialize "tuple" [(.name "Event"), (.name "...")]), none⟩,
      ⟨"outputs", .fields, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "Ref")]), (.name "...")]), none⟩,
      ⟨"specialization", .value, (.name "str"), (some "''")⟩,
      ⟨"eager", .value, (.name "int"), (some "0")⟩
    ], []⟩,
    ⟨"Capture", .evidence, [], [
      ⟨"source_sha256", .evidence, (.name "str"), none⟩,
      ⟨"named", .value, (.name "bool"), none⟩,
      ⟨"numpy_version", .context, (.name "str"), none⟩,
      ⟨"framework", .context, (.specialize "Literal" [(.name "'NumPy'"), (.name "'PyTorch'"), (.name "'JAX'")]), none⟩,
      ⟨"frontend_version", .context, (.name "str"), none⟩,
      ⟨"specialization", .value, (.name "str"), none⟩,
      ⟨"inputs", .arguments, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.specialize "tuple" [(.name "int"), (.name "...")])]), (.name "...")]), none⟩,
      ⟨"axis", .value, (.name "Axis"), none⟩,
      ⟨"operations", .value, (.specialize "tuple" [(.name "Call"), (.name "...")]), none⟩,
      ⟨"outputs", .fields, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "Ref")]), (.name "...")]), none⟩,
      ⟨"fields", .fields, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "tree.Node")]), (.name "...")]), none⟩,
      ⟨"observed", .value, (.name "Observed"), none⟩
    ], []⟩,
    ⟨"_Array", .representation, ["NDArrayOperatorsMixin"], [], ["__init__", "_emit", "_dispatch", "__array_ufunc__", "__array_function__", "__array__", "__getitem__", "mean", "sum", "prod", "var"]⟩
  ], ["operation_name", "_loaded_dependency", "_literal", "same", "_source", "_constant", "_lower", "capture", "_check_numpy", "_vector", "_formula", "plan"]⟩

private def m__portable_plan : Module :=
  ⟨"_portable_plan.py", [
    ⟨"Formula", .definition, ["ProtocolModel"], [
      ⟨"name", .definition, (.name "NonEmptyStr"), (some "Field(description='Unique name in the Lean metric result.')")⟩,
      ⟨"expression", .definition, (.name "expr.ScalarExpr"), (some "Field(description='Full formula before optimization.')")⟩
    ], []⟩,
    ⟨"InputUse", .selector, ["ProtocolModel"], [
      ⟨"field", .selector, (.name "NonEmptyStr"), (some "Field(description='Result that uses the vector.')")⟩,
      ⟨"role", .selector, (.name "NonEmptyStr"), (some "Field(description='Input name or collection name.')")⟩,
      ⟨"key", .selector, (.name "Natural"), (some "Field(description='ID found in the original file.')")⟩,
      ⟨"row", .selector, (.name "Natural"), (some "Field(description='Zero-based row containing that ID.')")⟩
    ], []⟩,
    ⟨"Plan", .definition, ["ProtocolModel"], [
      ⟨"version", .context, (.name "int"), (some "Field(default=expr.EXPRESSION_VERSION, ge=expr.EXPRESSION_VERSION, le=expr.EXPRESSION_VERSION, description='Lean expression language version.')")⟩,
      ⟨"rounding", .definition, (.specialize "Literal" [(.name "'binary64-nearest-even'")]), (some "Field(default='binary64-nearest-even', description='Round each exact result once.')")⟩,
      ⟨"source", .source, (.name "EntitySource"), (some "Field(description='Producer, file identity and column mapping.')")⟩,
      ⟨"inventory", .source, (.name "_FileIdentity"), (some "Field(description='Inventory approved for this producer.')")⟩,
      ⟨"checker", .evidence, (.name "_FileIdentity"), (some "Field(description='Exact verifyPortableOutput executable.')")⟩,
      ⟨"fields", .definition, (.specialize "tuple" [(.name "Formula"), (.name "...")]), (some "Field(min_length=1, description='Ordered named results.')")⟩,
      ⟨"keys", .arguments, (.specialize "tuple" [(.name "Natural"), (.name "...")]), (some "Field(min_length=1, description='Source keys in first-use order, one per required position.')")⟩
    ], ["selections", "check_arguments", "measure", "to_bytes", "restore"]⟩
  ], ["_leaves", "_requirements", "plan", "_request", "resolve", "verify", "_run_checker"]⟩

private def m__portable_planning : Module :=
  ⟨"_portable_planning.py", [
    ⟨"Program", .definition, [], [
      ⟨"nodes", .definition, (.specialize "tuple" [(.name "Node"), (.name "...")]), none⟩,
      ⟨"roots", .definition, (.specialize "tuple" [(.specialize "tuple" [(.name "Address"), (.name "int")]), (.name "...")]), none⟩,
      ⟨"factors", .behavior, (.specialize "tuple" [(.name "int"), (.name "...")]), (some "()")⟩
    ], []⟩,
    ⟨"Prices", .implementation, [], [
      ⟨"dot", .behavior, (.name "int"), (some "2")⟩,
      ⟨"vsub", .behavior, (.name "int"), (some "1")⟩,
      ⟨"scalar", .behavior, (.name "int"), (some "1")⟩
    ], ["__post_init__", "work"]⟩,
    ⟨"Decision", .implementation, [], [
      ⟨"options", .behavior, (.specialize "tuple" [(.name "Option"), (.name "...")]), none⟩,
      ⟨"costs", .behavior, (.specialize "tuple" [(.name "int"), (.name "...")]), none⟩,
      ⟨"winner", .behavior, (.name "int"), none⟩
    ], ["choose", "selected"]⟩
  ], ["_terms", "operands", "_factorable", "discover_factors", "lower", "_build", "candidates", "_cost", "choose"]⟩

private def m__portable_prepared : Module :=
  ⟨"_portable_prepared.py", [
    ⟨"Prepared", .implementation, [], [
      ⟨"decision", .behavior, (.specialize "Decision" [(.name "Program")]), none⟩,
      ⟨"denominator", .behavior, (.name "int"), none⟩,
      ⟨"int64", .behavior, (.name "bool"), none⟩,
      ⟨"evaluate", .behavior, (.specialize "Callable" [(.name "[]"), (.name "Fraction")]), none⟩,
      ⟨"dots", .behavior, (.specialize "tuple" [(.name "Dot"), (.name "...")]), none⟩
    ], []⟩
  ], ["source_rows", "_plans", "_freeze", "prepare"]⟩

private def m__portable_projection : Module :=
  ⟨"_portable_projection.py", [
    ⟨"Pin", .authorization, ["ProtocolModel"], [
      ⟨"run", .producer, (.name "RunId"), none⟩,
      ⟨"attempt", .producer, (.name "Natural"), none⟩,
      ⟨"stage", .producer, (.name "StageId"), none⟩,
      ⟨"output", .context, (.name "OutputName"), none⟩,
      ⟨"artifact", .source, (.name "_FileIdentity"), none⟩,
      ⟨"inventory", .source, (.name "_FileIdentity"), none⟩,
      ⟨"checker", .evidence, (.name "_FileIdentity"), none⟩,
      ⟨"interpretation", .context, (.specialize "Literal" [(.name "'matrix-v1'"), (.name "'tensor-v1'")]), none⟩,
      ⟨"axis_field", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"label_field", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"value_field", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"axis", .context, (.specialize "tuple" [(.name "NonEmptyStr"), (.name "...")]), none⟩,
      ⟨"shape", .context, (.specialize "tuple" [(.name "Natural"), (.name "...")]), none⟩,
      ⟨"label_dtype", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"labels_sha256", .context, (.name "SHA256"), none⟩,
      ⟨"values_sha256", .context, (.name "SHA256"), none⟩,
      ⟨"declaration_sha256", .context, (.name "SHA256"), none⟩
    ], ["from_producer"]⟩,
    ⟨"BoundPin", .authorization, [], [
      ⟨"pin", .context, (.name "Pin"), none⟩,
      ⟨"checker", .evidence, (.name "Path"), none⟩
    ], []⟩,
    ⟨"Selection", .selector, ["ProtocolModel"], [
      ⟨"restart", .selector, (.name "Natural"), none⟩,
      ⟨"keys", .selector, (.specialize "tuple" [(.name "StrictInt"), (.name "...")]), none⟩
    ], ["tensor"]⟩,
    ⟨"Member", .selector, ["ProtocolModel"], [
      ⟨"restart", .selector, (.name "Natural"), none⟩,
      ⟨"column", .selector, (.name "Natural"), none⟩,
      ⟨"label", .selector, (.name "StrictInt"), none⟩,
      ⟨"words", .selector, (.specialize "tuple" [(.name "Natural"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Projection", .evidence, ["ProtocolModel"], [
      ⟨"identity", .source, (.name "SHA256"), none⟩,
      ⟨"axis", .evidence, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"selection", .evidence, (.specialize "tuple" [(.name "Selection"), (.name "...")]), none⟩,
      ⟨"groups", .evidence, (.specialize "tuple" [(.specialize "tuple" [(.name "Member"), (.name "...")]), (.name "...")]), none⟩
    ], ["to_bytes", "read"]⟩,
    ⟨"_Source", .implementation, ["ProtocolModel"], [
      ⟨"identity", .source, (.name "SHA256"), none⟩,
      ⟨"tensor", .behavior, (.name "bool"), none⟩,
      ⟨"axis", .behavior, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"width", .behavior, (.name "Natural"), none⟩,
      ⟨"labels", .behavior, (.specialize "tuple" [(.specialize "tuple" [(.name "StrictInt"), (.name "...")]), (.name "...")]), none⟩,
      ⟨"words", .behavior, (.specialize "tuple" [(.specialize "tuple" [(.specialize "tuple" [(.name "Natural"), (.name "...")]), (.name "...")]), (.name "...")]), none⟩
    ], []⟩
  ], ["_source", "_checked", "checked_source", "project", "verify_projection"]⟩

private def m__portable_radix : Module :=
  ⟨"_portable_radix.py", [
    ⟨"Layout", .representation, [], [
      ⟨"mode", .value, (.name "str"), none⟩,
      ⟨"shift", .value, (.name "int"), (some "0")⟩,
      ⟨"bulk", .value, (.name "int"), (some "0")⟩,
      ⟨"bits", .value, (.name "int"), (some "1")⟩,
      ⟨"digits", .value, (.name "int"), (some "1")⟩,
      ⟨"bound", .value, (.name "int"), (some "0")⟩,
      ⟨"workspace", .storage, (.name "int"), (some "0")⟩,
      ⟨"nnz", .value, (.name "int"), (some "0")⟩,
      ⟨"visits", .value, (.name "int"), (some "0")⟩
    ], ["planes"]⟩,
    ⟨"Batch", .implementation, [], [
      ⟨"decision", .behavior, (.specialize "Decision" [(.name "Layout")]), none⟩,
      ⟨"denominator", .behavior, (.name "int"), none⟩,
      ⟨"run", .producer, (.specialize "Callable" [(.name "[]"), (.name "Results")]), none⟩
    ], ["numerators", "values"]⟩
  ], ["_target", "column_lanes", "_build", "_load", "_digits", "_planes", "_layouts", "_sparse_shift", "_price", "_choose", "_validate", "_reference", "_native", "prepared_panel", "prepare32"]⟩

private def m__portable_rational_graph : Module :=
  ⟨"_portable_rational_graph.py", [
    ⟨"_Row", .representation, [], [
      ⟨"axis", .value, (.name "Axis"), none⟩,
      ⟨"cells", .value, (.specialize "tuple" [(.name "Fraction"), (.name "...")]), (some "()")⟩,
      ⟨"member", .value, (.either (.name "Member") (.name "None")), (some "None")⟩,
      ⟨"scaled", .value, (.specialize "tuple" [(.name "int"), (.name "...")]), (some "()")⟩,
      ⟨"denominator", .value, (.name "int"), (some "1")⟩
    ], ["numerators", "values"]⟩,
    ⟨"_Series", .representation, [], [
      ⟨"axis", .value, (.either (.name "Axis") (.name "None")), none⟩,
      ⟨"items", .value, (.specialize "tuple" [(.name "_Item"), (.name "...")]), none⟩,
      ⟨"coordinates", .value, (.either (.name "_Row") (.name "None")), (some "None")⟩
    ], ["values"]⟩,
    ⟨"Graph", .definition, ["ProtocolModel"], [
      ⟨"mode", .behavior, (.name "Mode"), none⟩,
      ⟨"occurrences", .evidence, (.specialize "tuple" [(.specialize "tuple" [(.name "Path"), (.name "StrictInt")]), (.name "...")]), none⟩,
      ⟨"nodes", .value, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.specialize "tuple" [(.name "StrictInt"), (.name "...")])]), (.name "...")]), none⟩,
      ⟨"visits", .value, (.specialize "tuple" [(.specialize "tuple" [(.name "Path"), (.name "StrictInt")]), (.name "...")]), none⟩
    ], []⟩
  ], ["_scalar", "_row", "_series", "_read", "_column", "_exact", "_geometry", "_select", "_group_sum", "_integer_geometry", "_reduce", "_binary", "_bindings", "expression_children", "_axis", "compute", "compute_bound", "layout", "_length", "_candidates", "plan_fields", "compute_fields", "evaluate_fields"]⟩

private def m__portable_rational_replay : Module :=
  ⟨"_portable_rational_replay.py", [
    ⟨"Request", .application, ["ProtocolModel"], [
      ⟨"plan", .definition, (.name "inputs.ExpressionPlan"), none⟩,
      ⟨"mode", .behavior, (.name "graph.Mode"), (some "'shared'")⟩,
      ⟨"backend", .context, (.specialize "Literal" [(.name "'cpu'"), (.name "'gpu'"), (.name "'gpu-or-host'")]), (some "'cpu'")⟩
    ], ["fingerprint"]⟩,
    ⟨"Files", .locator, ["ProtocolModel"], [
      ⟨"binary", .storage, (.name "Path"), none⟩,
      ⟨"artifact", .source, (.either (.name "Path") (.name "None")), (some "None")⟩,
      ⟨"inventory", .storage, (.either (.name "Path") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"_Job", .execution, ["ProtocolModel"], [
      ⟨"request", .value, (.name "Request"), none⟩,
      ⟨"files", .value, (.name "Files"), none⟩,
      ⟨"authorization", .producer, (.name "Authorization"), none⟩,
      ⟨"purpose", .producer, (.name "Purpose"), none⟩
    ], []⟩,
    ⟨"Result", .result, ["ProtocolModel"], [
      ⟨"route", .context, (.specialize "Literal" [(.name "'exact-cpu'"), (.name "'explicit-host-fallback'")]), none⟩,
      ⟨"projection", .source, (.either (.name "SHA256") (.name "None")), none⟩,
      ⟨"trace", .evidence, (.name "graph.Graph"), none⟩,
      ⟨"value", .value, (.name "Rational"), none⟩,
      ⟨"bits", .value, (.name "Binary64"), none⟩,
      ⟨"negative", .value, (.name "StrictBool"), none⟩
    ], []⟩,
    ⟨"_Reply", .result, ["ProtocolModel"], [
      ⟨"authorization", .producer, (.name "Authorization"), none⟩,
      ⟨"execution", .producer, (.name "Token"), none⟩,
      ⟨"purpose", .producer, (.name "Purpose"), none⟩,
      ⟨"result", .value, (.name "Result"), none⟩
    ], []⟩,
    ⟨"Record", .evidence, ["ProtocolModel"], [
      ⟨"request", .value, (.name "Request"), none⟩,
      ⟨"measurement", .value, (.name "_Reply"), none⟩,
      ⟨"verification", .value, (.name "_Reply"), none⟩
    ], []⟩
  ], ["_reply_tape", "_calculate", "run_worker", "_dispatch", "_bind", "_audit", "execute", "receipt_identity", "load", "audit"]⟩

private def m__portable_resident : Module :=
  ⟨"_portable_resident.py", [
    ⟨"Dot", .implementation, ["NamedTuple"], [
      ⟨"name", .behavior, (.name "str"), none⟩,
      ⟨"left", .behavior, (.name "str"), none⟩,
      ⟨"right", .behavior, (.name "str"), none⟩
    ], []⟩,
    ⟨"Shared", .implementation, ["NamedTuple"], [
      ⟨"numerators", .behavior, (.specialize "tuple" [(.name "int"), (.name "...")]), none⟩,
      ⟨"denominator", .behavior, (.name "int"), none⟩
    ], []⟩,
    ⟨"Program", .definition, ["NamedTuple"], [
      ⟨"values", .definition, (.specialize "Callable" [(.name "[cs.Scope]"), (.name "_Values")]), none⟩,
      ⟨"evaluate", .definition, (.specialize "Callable" [(.name "[cs.Scope]"), (.name "_Answers")]), none⟩,
      ⟨"shared", .definition, (.specialize "Callable" [(.name "[cs.Scope]"), (.name "Shared")]), none⟩,
      ⟨"project", .definition, (.specialize "Callable" [(.name "..."), (.specialize "Callable" [(.name "[cs.Scope]"), (.specialize "tuple" [(.name "int"), (.name "np.ndarray")])])]), none⟩
    ], []⟩
  ], ["_rows", "_compile", "compiler", "session"]⟩

private def m__portable_results : Module :=
  ⟨"_portable_results.py", [
    ⟨"_Session", .implementation, [], [], ["__init__", "expression", "binary", "read", "check", "operands"]⟩
  ], ["_catalog", "_groups", "_definition", "_publish", "_diagnostic", "_presentation", "_project", "report", "project", "diagnose", "_replay", "selections", "_read", "load", "audit", "audit_metric"]⟩

private def m__portable_reuse : Module :=
  ⟨"_portable_reuse.py", [

  ], ["_capture", "session"]⟩

private def m__portable_run : Module :=
  ⟨"_portable_run.py", [
    ⟨"MetricEvidence", .evidence, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "3")]), (some "Field(description='Portable verification format.')")⟩,
      ⟨"path", .storage, (.name "RelPath"), (some "Field(description=\"Owning attempt's registered verification file.\")")⟩,
      ⟨"authorization", .evidence, (.name "Authorization"), (some "Field(description='Producing run, approved formula and two execution IDs.')")⟩,
      ⟨"calculation", .evidence, (.either (.name "execution.Record") (.name "summary.Fields")), (some "Field(description='Worker evidence or independently checked grouped statistics.')")⟩,
      ⟨"source", .source, (.either (.name "ResolvedFileRef") (.name "o.Application")), (some "Field(description='Original file or ordered field selection for an audit.')")⟩,
      ⟨"checker", .evidence, (.name "ResolvedFileRef"), (some "Field(description='Pinned Lean checker for an audit.')")⟩
    ], ["check_evidence", "fields", "exact", "scalar", "__getitem__"]⟩
  ], ["result_path", "_matches", "decode_result", "_read_dependency", "execute", "measure", "_execute", "for_origin", "for_attempt", "_match_output", "_from_pointer", "load", "installed_checker", "_trusted_checker", "trusted_binary", "replay", "fingerprint", "_request", "issue", "_plan", "_result", "_operands", "publish_summary", "summary_evidence", "_publish", "cite", "read_result", "evidence", "exact", "value", "retain_check"]⟩

private def m__portable_scalar_inputs : Module :=
  ⟨"_portable_scalar_inputs.py", [
    ⟨"Binding", .application, ["ProtocolModel"], [
      ⟨"sources", .source, (.specialize "tuple" [(.specialize "tuple" [(.name "NonEmptyStr"), (.name "Selection")]), (.name "...")]), (some "Field(min_length=1, description='Authenticated groups in first-use order.')")⟩,
      ⟨"expression", .definition, (.name "Node"), none⟩
    ], []⟩,
    ⟨"ExpressionPlan", .definition, ["ProtocolModel"], [
      ⟨"version", .context, (.specialize "Literal" [(.name "2")]), (some "Field(description='Scalar language version.')")⟩,
      ⟨"bindings", .arguments, (.specialize "tuple" [(.specialize "tuple" [(.name "NonEmptyStr"), (.either (.name "Selection") (.name "Binding"))]), (.name "...")]), (some "Field(description='Name each source group or eager scalar once in first-use order.')")⟩,
      ⟨"source", .source, (.either (.name "Pin") (.name "None")), (some "Field(description='Producer identity, absent for constants.')")⟩,
      ⟨"checker", .evidence, (.name "_FileIdentity"), (some "Field(description='Executable approved for this plan.')")⟩,
      ⟨"expression", .definition, (.name "Node"), none⟩
    ], []⟩
  ], ["resolve", "evaluate"]⟩

private def m__portable_scheduling : Module :=
  ⟨"_portable_scheduling.py", [
    ⟨"Schedule", .implementation, [], [
      ⟨"graph", .behavior, (.name "cs.Graph"), none⟩,
      ⟨"tiles", .behavior, (.specialize "tuple" [(.name "Tile"), (.name "...")]), none⟩,
      ⟨"factors", .behavior, (.either (.specialize "tuple" [(.name "int"), (.name "...")]) (.name "None")), (some "None")⟩,
      ⟨"prices", .behavior, (.name "Prices"), (some "Prices()")⟩
    ], []⟩,
    ⟨"Attempt", .execution, [], [
      ⟨"tile", .context, (.name "int"), none⟩,
      ⟨"slot", .context, (.name "int"), none⟩,
      ⟨"node", .context, (.name "int"), none⟩,
      ⟨"error", .context, (.either (.name "str") (.name "None")), none⟩
    ], []⟩,
    ⟨"Result", .result, [], [
      ⟨"fields", .fields, (.specialize "tuple" [(.specialize "tuple" [(.name "cs.Address"), (.name "Fraction")]), (.name "...")]), none⟩,
      ⟨"failed", .fields, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"attempts", .evidence, (.specialize "tuple" [(.name "Attempt"), (.name "...")]), none⟩,
      ⟨"evictions", .fields, (.specialize "tuple" [(.specialize "tuple" [(.name "int"), (.specialize "tuple" [(.name "int"), (.name "...")])]), (.name "...")]), none⟩,
      ⟨"decision", .fields, (.either (.specialize "Decision" [(.name "Program")]) (.name "None")), (some "None")⟩
    ], []⟩
  ], ["_compatible", "schedule", "_check", "execute", "execute_single", "_execute_checked", "check_replies"]⟩

private def m__portable_screen : Module :=
  ⟨"_portable_screen.py", [
    ⟨"Attempt", .execution, [], [
      ⟨"owner", .producer, (.name "str"), none⟩,
      ⟨"execution", .producer, (.name "str"), none⟩,
      ⟨"path", .selector, (.name "str"), none⟩,
      ⟨"rows", .selector, (.specialize "tuple" [(.name "int"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Device", .policy, [], [
      ⟨"launch", .value, (.either (.specialize "Callable" [(.name "[bytes]"), (.name "bytes")]) (.name "None")), none⟩,
      ⟨"allow_cpu", .value, (.name "bool"), none⟩,
      ⟨"observe", .value, (.either (.specialize "Callable" [(.name "[Attempt]"), (.name "None")]) (.name "None")), (some "None")⟩
    ], ["__post_init__", "attempt"]⟩,
    ⟨"Witness", .evidence, [], [], ["__init__", "propose", "release"]⟩
  ], ["available", "_verify"]⟩

private def m__portable_sharing : Module :=
  ⟨"_portable_sharing.py", [
    ⟨"Scope", .authorization, [], [
      ⟨"owner", .producer, (.name "str"), none⟩,
      ⟨"workload", .context, (.name "str"), none⟩,
      ⟨"authorization", .evidence, (.name "str"), none⟩,
      ⟨"purpose", .context, (.name "str"), none⟩,
      ⟨"execution", .producer, (.name "str"), none⟩
    ], []⟩,
    ⟨"Request", .application, [], [
      ⟨"scope", .producer, (.name "Scope"), none⟩,
      ⟨"calls", .arguments, (.specialize "tuple" [(.name "ProjectedCall"), (.name "...")]), none⟩,
      ⟨"batches", .arguments, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Source", .implementation, [], [
      ⟨"origin", .source, (.either (.name "str") (.specialize "tuple" [(.name "Pin"), (.name "Selection")])), none⟩,
      ⟨"members", .behavior, (.specialize "tuple" [(.name "Member"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Op", .implementation, [], [
      ⟨"tag", .behavior, (.name "str"), none⟩,
      ⟨"axis", .behavior, (.either (.specialize "tuple" [(.name "str"), (.name "...")]) (.name "None")), none⟩,
      ⟨"source", .source, (.either (.name "Source") (.name "None")), (some "None")⟩,
      ⟨"factor", .behavior, (.either (.name "Fraction") (.name "None")), (some "None")⟩,
      ⟨"positions", .behavior, (.specialize "tuple" [(.name "int"), (.name "...")]), (some "()")⟩
    ], []⟩,
    ⟨"Address", .selector, [], [
      ⟨"scope", .producer, (.name "Scope"), none⟩,
      ⟨"call", .selector, (.name "int"), none⟩,
      ⟨"ordinal", .selector, (.name "int"), none⟩,
      ⟨"batch", .selector, (.name "str"), none⟩,
      ⟨"field", .selector, (.name "int"), none⟩,
      ⟨"name", .selector, (.name "str"), none⟩
    ], []⟩,
    ⟨"Use", .provenance, [], [
      ⟨"address", .evidence, (.name "Address"), none⟩,
      ⟨"path", .storage, (.specialize "tuple" [(.name "int"), (.name "...")]), none⟩,
      ⟨"role", .evidence, (.either (.name "str") (.name "None")), none⟩,
      ⟨"op", .evidence, (.name "Op"), none⟩
    ], ["reads"]⟩,
    ⟨"Node", .implementation, [], [
      ⟨"op", .behavior, (.name "Op"), none⟩,
      ⟨"children", .behavior, (.specialize "tuple" [(.name "int"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Graph", .implementation, [], [
      ⟨"uses", .behavior, (.specialize "tuple" [(.name "Use"), (.name "...")]), none⟩,
      ⟨"links", .behavior, (.specialize "tuple" [(.name "int"), (.name "...")]), none⟩,
      ⟨"nodes", .behavior, (.specialize "tuple" [(.name "Node"), (.name "...")]), none⟩,
      ⟨"sharing", .behavior, (.name "bool"), none⟩
    ], ["roots"]⟩
  ], ["same", "_children", "_check_bindings", "_parameter", "_data", "authenticate", "_uses", "validate_formula", "_field_uses", "keyed_graph", "discover", "discover_bank", "_intern", "expand", "_reconstruct", "units", "_word", "compute", "evaluate", "evaluate_bank", "original_values"]⟩

private def m__portable_summary : Module :=
  ⟨"_portable_summary.py", [

  ], ["classify", "validate", "_definition", "bind", "unbind", "statistics", "summarize"]⟩

private def m__portable_tensors : Module :=
  ⟨"_portable_tensors.py", [
    ⟨"SymbolicOnly", .implementation, ["TorchDispatchMode"], [], ["__torch_dispatch__"]⟩
  ], ["preload", "profile", "normalize", "check_configuration", "check", "_fx", "_jax", "_precision", "_require", "_check_jaxpr", "_physical", "_abstract", "_match_expansion", "_compare_params", "_variance"]⟩

private def m__portable_trace : Module :=
  ⟨"_portable_trace.py", [
    ⟨"Operation", .implementation, ["ProtocolModel"], [
      ⟨"tag", .behavior, (.name "NonEmptyStr"), (some "Field(description='Executed v1 operator after lowering.')")⟩,
      ⟨"children", .behavior, (.specialize "tuple" [(.name "Index"), (.name "...")]), (some "Field(description='Ordered operand node IDs.')")⟩,
      ⟨"axis", .behavior, (.either (.name "SHA256") (.name "None")), (some "Field(description='Identity of the original ordered axis.')")⟩,
      ⟨"rows", .behavior, (.specialize "tuple" [(.specialize "tuple" [(.name "Index"), (.name "Index")]), (.name "...")]), (some "Field(description='Ordered source keys and physical rows for this operand.')")⟩,
      ⟨"factor", .behavior, (.either (.specialize "tuple" [(.name "int"), (.name "int")]) (.name "None")), (some "Field(description='Exact reduced scale, if any.')")⟩
    ], []⟩,
    ⟨"Rewrite", .definition, ["ProtocolModel"], [
      ⟨"node", .value, (.name "Index"), none⟩,
      ⟨"left", .value, (.specialize "tuple" [(.name "Index"), (.name "...")]), none⟩,
      ⟨"right", .value, (.specialize "tuple" [(.name "Index"), (.name "...")]), none⟩,
      ⟨"multiplier", .value, (.specialize "tuple" [(.name "int"), (.name "int")]), none⟩,
      ⟨"checks", .value, (.specialize "tuple" [(.name "Index"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Selection", .evidence, ["ProtocolModel"], [
      ⟨"rule", .behavior, (.specialize "Literal" [(.name "'dot-bilinearity-v1'")]), none⟩,
      ⟨"limit", .constraints, (.name "Index"), none⟩,
      ⟨"prices", .constraints, (.specialize "tuple" [(.name "Index"), (.name "Index"), (.name "Index")]), none⟩,
      ⟨"alternatives", .evidence, (.specialize "tuple" [(.specialize "tuple" [(.name "Rewrite"), (.name "...")]), (.name "...")]), none⟩,
      ⟨"costs", .evidence, (.specialize "tuple" [(.name "Index"), (.name "...")]), none⟩,
      ⟨"winner", .evidence, (.name "Index"), none⟩,
      ⟨"occurrences", .evidence, (.specialize "tuple" [(.specialize "tuple" [(.name "Index"), (.specialize "tuple" [(.name "Index"), (.name "...")]), (.either (.name "str") (.name "None")), (.name "Index")]), (.name "...")]), none⟩,
      ⟨"original_nodes", .evidence, (.specialize "tuple" [(.name "Operation"), (.name "...")]), none⟩,
      ⟨"original_roots", .evidence, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "Index")]), (.name "...")]), none⟩,
      ⟨"signs", .evidence, (.specialize "tuple" [(.specialize "Annotated" [(.name "int"), (.name "Field(strict=True, ge=-1, le=1)")]), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Trace", .evidence, ["ProtocolModel"], [
      ⟨"selection", .value, (.either (.name "Selection") (.name "None")), (some "Field(default=None, exclude_if=lambda v: v is None, description='Original uses and legal alternatives.')")⟩,
      ⟨"route", .evidence, (.specialize "Literal" [(.name "'exact-cpu-v1'")]), (some "Field(description='Checked execution policy.')")⟩,
      ⟨"authorization", .evidence, (.name "SHA256"), (some "Field(description='Owner, complete plan identity and both authorized executions.')")⟩,
      ⟨"purpose", .evidence, (.name "Purpose"), (some "Field(description='Worker responsible for these events.')")⟩,
      ⟨"execution", .producer, (.name "Token"), (some "Field(description='Invocation that owns this graph and cache.')")⟩,
      ⟨"nodes", .evidence, (.specialize "tuple" [(.name "Operation"), (.name "...")]), (some "Field(min_length=1, description='Operations used by this calculation.')")⟩,
      ⟨"uses", .evidence, (.specialize "tuple" [(.specialize "tuple" [(.name "Index"), (.specialize "tuple" [(.name "Index"), (.name "...")]), (.either (.name "str") (.name "None")), (.name "Index")]), (.name "...")]), (some "Field(min_length=1, description='Field index, operand path, role and node for each use.')")⟩,
      ⟨"roots", .evidence, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "Index")]), (.name "...")]), (some "Field(min_length=1, description='Requested field names and their producing nodes.')")⟩,
      ⟨"visits", .evidence, (.specialize "tuple" [(.specialize "tuple" [(.name "Index"), (.name "Index"), (.name "Index")]), (.name "...")]), (some "Field(min_length=1, description='Actual tile, slot and node for every computation.')")⟩
    ], []⟩
  ], ["_selection", "_physical", "scope", "_operation", "_describe", "calculate", "encode_result", "digest", "_check_factor", "inventory_packet", "reconstruct", "check"]⟩

private def m__portable_tree : Module :=
  ⟨"_portable_tree.py", [
    ⟨"Constant", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'literal'")]), (some "Field(default='literal', description='Node tag.')")⟩,
      ⟨"value", .definition, (.name "Rational"), (some "Field(description='Exact rational constant.')")⟩
    ], []⟩,
    ⟨"ScalarInput", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'scalarInput'")]), (some "Field(default='scalarInput', description='Node tag.')")⟩,
      ⟨"binding", .definition, (.name "NonEmptyStr"), (some "Field(description='Name of the scalar in the verified input environment.')")⟩
    ], []⟩,
    ⟨"Binary", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'add'"), (.name "'sub'"), (.name "'mul'"), (.name "'div'"), (.name "'dot'"), (.name "'squaredDistance'")]), (some "Field(description='Node tag.')")⟩,
      ⟨"left", .definition, (.name "Node"), (some "Field(description='First operand.')")⟩,
      ⟨"right", .definition, (.name "Node"), (some "Field(description='Second operand.')")⟩
    ], []⟩,
    ⟨"Power", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'power'")]), (some "Field(default='power', description='Node tag.')")⟩,
      ⟨"base", .definition, (.name "Node"), (some "Field(description='Scalar to exponentiate.')")⟩,
      ⟨"exponent", .definition, (.name "StrictInt"), (some "Field(description='Signed integer power.')")⟩
    ], []⟩,
    ⟨"Select", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'select'")]), (some "Field(default='select', description='Node tag.')")⟩,
      ⟨"binding", .definition, (.name "NonEmptyStr"), (some "Field(description='Source or local name.')")⟩,
      ⟨"positions", .definition, (.specialize "tuple" [(.name "Natural"), (.name "...")]), (some "Field(description='Ordered source positions.')")⟩
    ], []⟩,
    ⟨"Index", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'index'")]), (some "Field(default='index', description='Node tag.')")⟩,
      ⟨"source", .source, (.name "Node"), (some "Field(description='Sequence to consume.')")⟩,
      ⟨"index", .definition, (.name "Natural"), (some "Field(description='Zero-based sequence offset.')")⟩
    ], []⟩,
    ⟨"VectorInput", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'vectorInput'")]), (some "Field(default='vectorInput', description='Node tag.')")⟩,
      ⟨"axis", .definition, (.name "NamedAxis"), (some "Field(description='Coordinate identifiers in their original order.')")⟩,
      ⟨"binding", .definition, (.name "NonEmptyStr"), (some "Field(description='Source or local name.')")⟩
    ], []⟩,
    ⟨"Tabulate", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'tabulate'")]), (some "Field(default='tabulate', description='Node tag.')")⟩,
      ⟨"axis", .definition, (.name "NamedAxis"), (some "Field(description='Coordinate identifiers in their original order.')")⟩,
      ⟨"cells", .definition, (.specialize "tuple" [(.name "Node"), (.name "...")]), (some "Field(description='One scalar expression per coordinate.')")⟩
    ], []⟩,
    ⟨"Coordinate", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'coordinate'")]), (some "Field(default='coordinate', description='Node tag.')")⟩,
      ⟨"vector", .definition, (.name "Node"), (some "Field(description='Vector to inspect.')")⟩,
      ⟨"name", .definition, (.name "str"), (some "Field(description='Coordinate identifier.')")⟩
    ], []⟩,
    ⟨"Coordinates", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'coordinates'")]), (some "Field(default='coordinates', description='Node tag.')")⟩,
      ⟨"vector", .definition, (.name "Node"), (some "Field(description='Vector to inspect.')")⟩
    ], []⟩,
    ⟨"Map", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'map'")]), (some "Field(default='map', description='Node tag.')")⟩,
      ⟨"source", .source, (.name "Node"), (some "Field(description='Sequence to consume.')")⟩,
      ⟨"body", .definition, (.name "Node"), (some "Field(description='Expression in the local scope.')")⟩
    ], []⟩,
    ⟨"ZipWith", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'zipWith'")]), (some "Field(default='zipWith', description='Node tag.')")⟩,
      ⟨"left", .definition, (.name "Node"), (some "Field(description='First operand.')")⟩,
      ⟨"right", .definition, (.name "Node"), (some "Field(description='Second operand.')")⟩,
      ⟨"body", .definition, (.name "Node"), (some "Field(description='Expression in the local scope.')")⟩
    ], []⟩,
    ⟨"Reduce", .definition, ["Expression"], [
      ⟨"op", .definition, (.specialize "Literal" [(.name "'sum'"), (.name "'product'"), (.name "'count'"), (.name "'mean'"), (.name "'populationVariance'")]), (some "Field(description='Node tag.')")⟩,
      ⟨"source", .source, (.name "Node"), (some "Field(description='Sequence to consume.')")⟩
    ], []⟩
  ], []⟩

private def m__portable_types : Module :=
  ⟨"_portable_types.py", [
    ⟨"Rational", .representation, ["ProtocolModel"], [
      ⟨"numerator", .value, (.name "int"), (some "Field(description='Signed numerator of the exact rational.')")⟩,
      ⟨"denominator", .value, (.name "int"), (some "Field(gt=0, description='Positive denominator in lowest terms.')")⟩
    ], ["_reduced"]⟩,
    ⟨"Expression", .definition, ["ProtocolModel"], [], ["__bool__"]⟩
  ], ["_unique", "_distinct"]⟩

private def m__portable_wide : Module :=
  ⟨"_portable_wide.py", [
    ⟨"Dot", .implementation, [], [
      ⟨"span", .behavior, (.name "int"), none⟩,
      ⟨"left", .behavior, (.name "int"), (some "0")⟩,
      ⟨"right", .behavior, (.name "int"), (some "0")⟩,
      ⟨"direct", .behavior, (.name "int"), (some "0")⟩
    ], ["calls", "_block", "run"]⟩
  ], ["_bounds", "plan_dot"]⟩

private def m__progress : Module :=
  ⟨"_progress.py", [
    ⟨"Reporter", .implementation, [], [], ["__init__", "_write", "stage", "update", "tick", "run"]⟩
  ], ["duration", "size", "machine_output", "active", "reporting", "transfer"]⟩

private def m__rate_compiler : Module :=
  ⟨"_rate_compiler.py", [
    ⟨"RatePlan", .definition, [], [
      ⟨"fn", .behavior, (.specialize "Callable" [(.name "..."), (.name "Any")]), none⟩,
      ⟨"spec", .definition, (.name "BooleanRates"), none⟩,
      ⟨"contract", .constraints, (.name "_Contract"), none⟩,
      ⟨"identity", .definition, (.name "str"), none⟩,
      ⟨"checker", .evidence, (.name "str"), none⟩,
      ⟨"columns", .arguments, (.either (.specialize "tuple" [(.name "bytes"), (.name "bytes")]) (.name "None")), (some "None")⟩
    ], ["fields", "eligible", "reason", "_definition", "_scope", "_replay", "_bind", "evaluate", "evaluate_stage", "_evaluate"]⟩
  ], ["_lower", "_snapshot", "_exact", "check"]⟩

private def m__rational_spec : Module :=
  ⟨"_rational_spec.py", [
    ⟨"RationalPlan", .definition, [], [
      ⟨"fn", .behavior, (.specialize "Callable" [(.name "..."), (.name "Any")]), none⟩,
      ⟨"spec", .definition, (.name "RationalSpec"), none⟩,
      ⟨"packet", .definition, (.name "str"), none⟩,
      ⟨"proof", .evidence, (.name "str"), none⟩,
      ⟨"identity", .definition, (.name "str"), none⟩,
      ⟨"checker", .evidence, (.name "str"), none⟩,
      ⟨"source_digest", .source, (.name "str"), none⟩,
      ⟨"bindings", .constraints, (.name "_Bindings"), none⟩,
      ⟨"same_result", .constraints, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"arguments", .arguments, (.either (.specialize "tuple" [(.name "Fraction"), (.name "...")]) (.name "None")), (some "None")⟩
    ], ["parents", "policy", "_bind", "_definition", "_scope", "_exact", "replay", "evaluate", "evaluate_stage", "_evaluate"]⟩
  ], ["_identity", "_selected_scalar", "resolve_inputs", "validate", "_scalar", "_checked_source", "_prove", "check"]⟩

private def m__registered : Module :=
  ⟨"_registered.py", [
    ⟨"RegisteredPlan", .definition, [], [
      ⟨"spec", .definition, (.name "_methods.Computation"), none⟩,
      ⟨"identity", .definition, (.name "str"), none⟩,
      ⟨"checker", .evidence, (.name "str"), none⟩,
      ⟨"source", .source, (.name "str"), none⟩
    ], ["compile", "fields", "_definition", "evaluate_stage", "replay"]⟩
  ], ["_json", "_identity", "summary", "_scope", "_unpack", "restore", "_selected_field", "_inputs", "validate"]⟩

private def m__result : Module :=
  ⟨"_result.py", [
    ⟨"Clustering", .value, [], [
      ⟨"assignments", .fields, (.specialize "tuple" [(.name "int"), (.name "...")]), none⟩,
      ⟨"centers", .fields, (.specialize "tuple" [(.specialize "tuple" [(.name "Fraction"), (.name "...")]), (.name "...")]), none⟩,
      ⟨"inertia", .fields, (.name "Fraction"), none⟩,
      ⟨"iterations", .fields, (.name "int"), none⟩,
      ⟨"converged", .fields, (.name "bool"), none⟩
    ], []⟩,
    ⟨"Bounded", .value, [], [
      ⟨"lower", .fields, (.name "Fraction"), none⟩,
      ⟨"upper", .fields, (.name "Fraction"), none⟩,
      ⟨"bits", .constraints, (.name "int"), none⟩
    ], []⟩,
    ⟨"Selected", .view, ["tuple"], [], ["__new__", "__setattr__", "__delattr__", "ref", "__copy__", "__deepcopy__", "__reduce__"]⟩
  ], ["_fraction", "encode", "decode", "words", "select", "attach", "direct", "payload", "scalar_ref"]⟩

private def m__schema : Module :=
  ⟨"_schema.py", [
    ⟨"ProtocolModel", .representation, ["BaseModel"], [], []⟩
  ], ["validate_repo_rel_path", "validate_python_file_path", "validate_absolute_path", "repo_file_paths_overlap", "validate_disjoint_paths"]⟩

private def m__source : Module :=
  ⟨"_source.py", [
    ⟨"RunFetcher", .implementation, [], [], ["__init__", "close", "__enter__", "__exit__", "_reader_hold", "_cloud_service", "_hold", "_record_path", "_local_git_file", "_actual_git_file", "_git_object", "_restore_git_payload", "_git_file", "read_executable_source", "_route", "__call__", "_access", "read", "path", "observe_path", "open", "remember_path", "read_verified_producer", "remember_verified_producer", "snapshot_files", "list_snapshot_files"]⟩
  ], ["run_git", "run_source_policy", "resolve_git_file"]⟩

private def m__source_closure : Module :=
  ⟨"_source_closure.py", [

  ], ["_source_file", "workspace_dependency_refs"]⟩

private def m__spec_compiler : Module :=
  ⟨"_spec_compiler.py", [

  ], ["source_of", "issue", "publish"]⟩

private def m__storage_locks : Module :=
  ⟨"_storage_locks.py", [
    ⟨"PayloadLocks", .implementation, [], [], ["__init__", "_path", "reader", "exclusive"]⟩,
    ⟨"WorkflowReaders", .implementation, [], [], ["__init__", "__enter__", "hold", "close", "__exit__"]⟩
  ], ["file_lock"]⟩

private def m__storage_registry : Module :=
  ⟨"_storage_registry.py", [
    ⟨"StorageRegistryError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"StorageRegistry", .implementation, [], [], ["__init__", "_transaction", "_require_open", "close_save_epoch", "open_save_epoch", "_location", "_inventory", "inventories", "snapshot", "references_at", "register_frozen_plan", "frozen_plan", "_prepare", "_bind", "register_snapshot", "record_materialization", "register_artifact", "retire_materialization", "_retention", "retention", "artifact_policy", "set_retention", "artifact_files", "_artifact_files", "offload_permitted", "persist_backing", "register_backing", "_proof_bytes", "backings", "pin_source", "unpin_source", "source_is_pending", "binding", "register_verified_file", "register_git_file", "_register_file_proof", "git_file_proof", "git_file_proof_by_key", "file_backings", "locations"]⟩
  ], ["_artifact_key"]⟩

private def m__subprocess : Module :=
  ⟨"_subprocess.py", [
    ⟨"Popen", .implementation, ["_stdlib_subprocess.Popen[Text]"], [], ["__init__"]⟩
  ], ["_use_spawn_bridge", "_command_arguments", "_resolve_executable", "_bridge_command", "run", "__getattr__", "_close_inherited_descriptors", "_exec_bridge"]⟩

private def m__tags : Module :=
  ⟨"_tags.py", [], ["read_tags", "matching_ids", "edit_tags"]⟩

private def m__terminal : Module :=
  ⟨"_terminal.py", [
    ⟨"RestoreError", .failure, ["RuntimeError"], [], []⟩
  ], ["terminal_reference_path", "read_verified_bytes", "_terminal_path", "_terminal_reference", "_terminal_bytes", "_terminal_plan", "local_terminal_fetcher", "_terminal_reader", "read_local_run_terminal", "read_local_benchmark_terminal", "resolve_benchmark_reference", "_cloud_run_reference", "run_key", "resolve_run_reference", "read_run_document"]⟩

private def m__torch_runtime : Module :=
  ⟨"_torch_runtime.py", [
    ⟨"TorchRuntime", .implementation, [], [], ["version", "thread_counts", "thread_pools", "capture_rng", "restore_rng", "save_checkpoint", "load_checkpoint", "observe_controls", "initialize", "observe_cuda", "select_cuda_device", "autocast", "checkpoint_load_context"]⟩
  ], ["_backend_name", "_rng_bytes", "_rng_tensor", "_nvidia_driver_version"]⟩

private def m__verification____init__ : Module :=
  ⟨"_verification/__init__.py", [

  ], []⟩

private def m__verification__attempt : Module :=
  ⟨"_verification/attempt.py", [
    ⟨"_StageSnapshot", .implementation, ["Protocol"], [], ["stage_id", "snapshot"]⟩
  ], ["_verify_effective_env", "_verify_declared_file_access", "_verify_invocations", "verify_download_retrieval", "verify_download_identities", "verify_input_application", "verify_producer_binding", "verify_stage_application", "verify_attempt_stages", "verify_attempt_journal", "interrupted_metric_stage", "stage_metric_records", "_verify_measurement_stream", "require_stage_measurements", "_verify_stage_dependencies", "_read_measurements", "_stage_links", "_verify_completeness", "_verify_logs", "verify_attempt_files", "verify_measurement_stage_times", "verify_external_inputs"]⟩

private def m__verification__diagnostic : Module :=
  ⟨"_verification/diagnostic.py", [

  ], ["_certify_cosine", "_word", "_worker", "verify_record", "verify_records"]⟩

private def m__verification__metrics : Module :=
  ⟨"_verification/metrics.py", [
    ⟨"_BenchmarkMeasurement", .view, [], [
      ⟨"verification", .evidence, (.name "ResolvedFileRef"), none⟩,
      ⟨"citation", .source, (.name "ArtifactRef"), none⟩,
      ⟨"value", .evidence, (.name "float"), none⟩,
      ⟨"comparator", .constraints, (.name "FloatComparator"), none⟩,
      ⟨"passed", .evidence, (.name "bool"), none⟩
    ], []⟩
  ], ["resolve_metric_dependencies", "_portable_evidence", "eval_metric_receipts", "_verify_metric_worker_runtime", "verify_recomputed_metrics", "benchmark_metric_results", "benchmark_status"]⟩

private def m__verification__paths : Module :=
  ⟨"_verification/paths.py", [

  ], ["run_root", "experiment_spec_path", "variant_spec_path", "benchmark_spec_path", "stage_spec_path", "stage_invocation_path", "resolved_stage_spec_path"]⟩

private def m__verification__plan : Module :=
  ⟨"_verification/plan.py", [

  ], ["_source_file", "_config_type_source", "_verify_symbol", "_verify_config_type_reference", "_verify_http_dependencies", "_verify_stage_data_roles", "future_output", "_stage_input_roles", "verify_run_spec", "verify_metric_signature", "verify_experiment_and_variant", "verify_benchmark_spec", "_verify_benchmark_numerics", "verify_run_plan_relationships", "verify_benchmark_inputs", "_benchmark_pointer_matches", "verify_config_type_references", "verify_stage_source", "verify_workspace_sources", "verify_stage_plan", "verify_run_plan"]⟩

private def m__verification__runtime : Module :=
  ⟨"_verification/runtime.py", [

  ], ["verify_runtime_controls", "verify_process_startup"]⟩

private def m__verification__storage : Module :=
  ⟨"_verification/storage.py", [
    ⟨"RecordResolver", .implementation, [], [], ["__init__", "resolve"]⟩,
    ⟨"_FileReader", .implementation, ["Protocol"], [], ["read"]⟩,
    ⟨"_ExecutableSourceReader", .implementation, ["Protocol"], [], ["read_executable_source"]⟩,
    ⟨"_FilePathReader", .implementation, ["Protocol"], [], ["path"]⟩
  ], ["fetch_git_file_bytes", "fetch_local_file_bytes", "fetch_storage_bytes", "list_local_snapshot_files", "list_snapshot_files", "read_resolved_file", "read_attempt_reference", "verify_run_attempt_references", "read_snapshot_file", "snapshot_artifact_files", "verify_snapshot_file", "verify_snapshot_artifact", "load_verified_artifact"]⟩

private def m__verified_cache : Module :=
  ⟨"_verified_cache.py", [
    ⟨"VerifiedObjectCache", .implementation, [], [
      ⟨"root", .storage, (.name "Path"), none⟩
    ], ["read_path", "observe_path", "verify_path", "read", "lookup", "adopt_verified_path", "temporary_path", "path", "write", "_path"]⟩
  ], ["verify_resolved_file_bytes", "install_readonly", "protect_cached_file"]⟩

private def m__workers____init__ : Module :=
  ⟨"_workers/__init__.py", [

  ], []⟩

private def m__workers__artifacts : Module :=
  ⟨"_workers/artifacts.py", [

  ], ["main"]⟩

private def m__workers__diagnostic : Module :=
  ⟨"_workers/diagnostic.py", [
    ⟨"_Call", .application, [], [
      ⟨"function", .arguments, (.specialize "Callable" [(.name "..."), (.name "float")]), none⟩,
      ⟨"args", .arguments, (.specialize "tuple" [(.name "Any"), (.name "...")]), none⟩,
      ⟨"binding", .arguments, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "int"), (.name "int")]), (.name "...")]), none⟩,
      ⟨"zero", .arguments, (.name "bool"), none⟩
    ], ["invoke"]⟩
  ], ["_immutable_value", "_initialize", "execute", "_score", "_serve"]⟩

private def m__workers__file_access : Module :=
  ⟨"_workers/file_access.py", [
    ⟨"StageFileAccessError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"StageFileAccessObserver", .implementation, [], [], ["__init__", "__enter__", "__exit__", "_path", "_is_runtime_path", "_is_null_device", "_location", "_check_read", "_check_write", "observe", "record_successful_open", "require_every_input", "_recorded_locations", "receipt"]⟩
  ], ["_contains", "_access_modes", "_audit", "_install_audit_hook", "_record_successful_open", "_builtin_open", "_io_open", "_os_open", "_thread_start"]⟩

private def m__workers__metrics : Module :=
  ⟨"_workers/metrics.py", [

  ], ["_write_result", "main"]⟩

private def m__workers__objects : Module :=
  ⟨"_workers/objects.py", [
    ⟨"LiveOutputObjects", .implementation, ["Mapping[str, _ArtifactObject]"], [], ["__init__", "__getitem__", "__iter__", "__len__"]⟩
  ], ["local_object", "reference_object"]⟩

private def m__workers__stages : Module :=
  ⟨"_workers/stages.py", [

  ], ["_activate_workspace_modules", "_frozen_python_sources", "_workspace_paths", "_write_result", "_stage_metric_handles", "_load_plan", "_bind_context", "_bind_upstream", "main"]⟩

private def m__workspace_save : Module :=
  ⟨"_workspace_save.py", [
    ⟨"SaveResult", .result, ["ProtocolModel"], [
      ⟨"status", .value, (.specialize "Literal" [(.name "'plan'"), (.name "'complete'"), (.name "'incomplete'")]), none⟩,
      ⟨"resident", .fields, (.name "int"), none⟩,
      ⟨"unsaved", .fields, (.name "int"), none⟩,
      ⟨"queued", .fields, (.name "int"), none⟩,
      ⟨"pending_operations", .fields, (.name "int"), none⟩,
      ⟨"incomplete_operations", .storage, (.specialize "tuple" [(.name "Path"), (.name "...")]), none⟩,
      ⟨"handoff_operation", .storage, (.either (.name "Path") (.name "None")), (some "None")⟩,
      ⟨"ontology_records", .fields, (.name "int"), (some "0")⟩,
      ⟨"ontology_bindings", .fields, (.name "int"), (some "0")⟩
    ], []⟩,
    ⟨"WorkspaceStatus", .observation, ["ProtocolModel"], [
      ⟨"root", .storage, (.name "Path"), none⟩,
      ⟨"destination", .storage, (.name "str"), none⟩,
      ⟨"snapshots", .fields, (.name "int"), none⟩,
      ⟨"resident", .fields, (.name "int"), none⟩,
      ⟨"unsaved", .fields, (.name "int"), none⟩,
      ⟨"active_operations", .fields, (.name "int"), none⟩,
      ⟨"pending_operations", .fields, (.name "int"), none⟩,
      ⟨"failed_operations", .fields, (.name "int"), none⟩,
      ⟨"ontology_records", .fields, (.name "int"), (some "0")⟩,
      ⟨"ontology_bindings", .fields, (.name "int"), (some "0")⟩,
      ⟨"ontology_unsaved_records", .fields, (.name "int"), (some "0")⟩,
      ⟨"ontology_unsaved_bindings", .fields, (.name "int"), (some "0")⟩
    ], []⟩,
    ⟨"_SavePlan", .execution, [], [
      ⟨"resident", .fields, (.name "int"), none⟩,
      ⟨"unsaved", .fields, (.name "int"), none⟩,
      ⟨"snapshots", .fields, (.specialize "tuple" [(.name "SnapshotInventory"), (.name "...")]), none⟩,
      ⟨"pending", .fields, (.specialize "tuple" [(.name "Path"), (.name "...")]), none⟩,
      ⟨"local_terminals", .fields, (.specialize "tuple" [(.name "Operation"), (.name "...")]), none⟩
    ], []⟩
  ], ["workspace_status", "_plan", "_wait", "_hf_target", "_handoff", "save_workspace"]⟩

private def m_api : Module :=
  ⟨"api.py", [
    ⟨"APIModel", .representation, ["BaseModel"], [], []⟩,
    ⟨"ViperFailure", .failure, ["APIModel"], [
      ⟨"status", .value, (.specialize "Literal" [(.name "'error'")]), (some "'error'")⟩,
      ⟨"operation", .definition, (.either (.name "OperationName") (.name "None")), none⟩,
      ⟨"origin", .producer, (.name "FailureOrigin"), none⟩,
      ⟨"code", .value, (.name "ErrorCode"), none⟩,
      ⟨"message", .value, (.name "str"), (some "Field(min_length=1)")⟩,
      ⟨"details", .value, (.specialize "dict" [(.name "str"), (.name "Any")]), (some "Field(default_factory=dict)")⟩,
      ⟨"warnings", .value, (.specialize "tuple" [(.name "str"), (.name "...")]), (some "()")⟩
    ], ["redact_details"]⟩,
    ⟨"ViperError", .failure, ["RuntimeError"], [], ["__init__"]⟩,
    ⟨"SuccessModel", .representation, ["APIModel"], [
      ⟨"status", .value, (.specialize "Literal" [(.name "'ok'")]), (some "'ok'")⟩,
      ⟨"operation", .definition, (.name "OperationName"), none⟩,
      ⟨"warnings", .value, (.specialize "tuple" [(.name "str"), (.name "...")]), (some "()")⟩
    ], []⟩,
    ⟨"Response", .result, ["SuccessModel"], [
      ⟨"operation", .definition, (.name "Op"), none⟩,
      ⟨"result", .fields, (.name "Payload"), none⟩
    ], []⟩,
    ⟨"StageValidation", .result, ["SuccessModel"], [
      ⟨"operation", .definition, (.name "Op"), none⟩,
      ⟨"path", .storage, (.name "Path"), none⟩,
      ⟨"stage_kind", .fields, (.name "str"), none⟩
    ], []⟩,
    ⟨"ValidateRunSpecSuccess", .result, ["SuccessModel"], [
      ⟨"operation", .definition, (.specialize "Literal" [(.name "'validate_run_spec'")]), (some "'validate_run_spec'")⟩,
      ⟨"path", .storage, (.name "Path"), none⟩,
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"stage_ids", .fields, (.specialize "tuple" [(.name "StageId"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"StageInputSelection", .selector, ["APIModel"], [
      ⟨"name", .selector, (.name "InputName"), none⟩,
      ⟨"run_path", .selector, (.name "Path"), none⟩,
      ⟨"stage_id", .producer, (.either (.name "StageId") (.name "None")), (some "None")⟩,
      ⟨"artifact_name", .selector, (.either (.name "OutputName") (.name "None")), (some "None")⟩
    ], ["validate_selection"]⟩,
    ⟨"FreezeStagePlanSuccess", .result, ["SuccessModel"], [
      ⟨"operation", .definition, (.specialize "Literal" [(.name "'freeze_stage_plan'")]), (some "'freeze_stage_plan'")⟩,
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"stage_spec", .fields, (.name "Path"), none⟩,
      ⟨"run_spec", .fields, (.name "Path"), none⟩,
      ⟨"reference", .fields, (.name "PlanFile"), none⟩,
      ⟨"publication_path", .fields, (.either (.name "Path") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"RunCompletion", .result, ["SuccessModel"], [
      ⟨"operation", .definition, (.name "Op"), none⟩,
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"attempt_id", .producer, (.name "int"), (some "Field(ge=1)")⟩,
      ⟨"resolved_run", .value, (.name "Path"), none⟩,
      ⟨"journal", .value, (.name "Path"), none⟩,
      ⟨"reference", .value, (.name "RunFile"), none⟩,
      ⟨"publication_path", .storage, (.either (.name "Path") (.name "None")), (some "None")⟩
    ], ["check_attempt", "resolved_attempt", "from_execution"]⟩,
    ⟨"ExecuteBenchmarkSuccess", .result, ["SuccessModel"], [
      ⟨"operation", .definition, (.specialize "Literal" [(.name "'execute_benchmark'")]), (some "'execute_benchmark'")⟩,
      ⟨"result", .fields, (.name "BenchmarkResult"), none⟩,
      ⟨"result_path", .fields, (.name "Path"), none⟩,
      ⟨"publication_path", .fields, (.either (.name "Path") (.name "None")), (some "Field(default=None, description='Background publication operation, when present.')")⟩
    ], []⟩,
    ⟨"VerifyRunSuccess", .result, ["SuccessModel"], [
      ⟨"operation", .definition, (.specialize "Literal" [(.name "'verify_run'")]), (some "'verify_run'")⟩,
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"run_status", .fields, (.name "str"), none⟩,
      ⟨"successful_attempt_id", .fields, (.either (.name "int") (.name "None")), none⟩,
      ⟨"stage_ids", .fields, (.specialize "tuple" [(.name "StageId"), (.name "...")]), none⟩,
      ⟨"measurement_count", .fields, (.name "int"), none⟩
    ], []⟩,
    ⟨"VerifyBenchmarkSuccess", .result, ["SuccessModel"], [
      ⟨"operation", .definition, (.specialize "Literal" [(.name "'verify_benchmark'")]), (some "'verify_benchmark'")⟩,
      ⟨"benchmark_id", .fields, (.name "str"), none⟩,
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"benchmark_status", .fields, (.name "str"), none⟩,
      ⟨"confirmation_attempt_id", .fields, (.name "int"), none⟩
    ], []⟩,
    ⟨"SchemaSuccess", .result, ["SuccessModel"], [
      ⟨"operation", .definition, (.specialize "Literal" [(.name "'get_schema'")]), (some "'get_schema'")⟩,
      ⟨"name", .selector, (.name "str"), none⟩,
      ⟨"json_schema", .fields, (.specialize "dict" [(.name "str"), (.name "Any")]), none⟩
    ], []⟩,
    ⟨"CapabilitiesSuccess", .result, ["SuccessModel"], [
      ⟨"operation", .definition, (.specialize "Literal" [(.name "'get_capabilities'")]), (some "'get_capabilities'")⟩,
      ⟨"protocol_version", .fields, (.name "int"), none⟩,
      ⟨"operations", .fields, (.specialize "tuple" [(.name "OperationName"), (.name "...")]), none⟩,
      ⟨"schemas", .fields, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"execution_backends", .fields, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"stage_kinds", .fields, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"authoring_vocabulary", .fields, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"InitWorkspaceSuccess", .result, ["SuccessModel"], [
      ⟨"operation", .definition, (.specialize "Literal" [(.name "'init_workspace'")]), (some "'init_workspace'")⟩,
      ⟨"repository_root", .fields, (.name "Path"), none⟩,
      ⟨"files", .storage, (.specialize "tuple" [(.name "Path"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"LocalRunPath", .locator, ["APIModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'local_path'")]), (some "'local_path'")⟩,
      ⟨"path", .storage, (.name "Path"), none⟩
    ], []⟩,
    ⟨"ViperCloudRunReference", .locator, ["APIModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'viper_cloud_uri'")]), (some "'viper_cloud_uri'")⟩,
      ⟨"uri", .storage, (.name "ViperCloudRunUri"), none⟩
    ], []⟩,
    ⟨"IndexedRunReference", .reference, ["APIModel"], [
      ⟨"kind", .selector, (.specialize "Literal" [(.name "'run_id'")]), (some "'run_id'")⟩,
      ⟨"run_id", .selector, (.name "RunId"), none⟩
    ], []⟩,
    ⟨"ArtifactPolicySuccess", .result, ["SuccessModel"], [
      ⟨"operation", .definition, (.specialize "Literal" [(.name "'artifact_policy'")]), (some "'artifact_policy'")⟩,
      ⟨"artifact", .source, (.name "StageArtifactRef"), none⟩,
      ⟨"preference", .fields, (.name "RetentionPreference"), none⟩
    ], []⟩,
    ⟨"_Operation", .signature, ["Protocol"], [], ["__call__", "__call__"]⟩
  ], ["_redact_public_value", "_load_model", "_application_error", "_errors", "requires_git_root", "_root", "_local_fetcher", "_check_selection", "_request_adapter", "_operation", "validate_stage", "validate_resolved_stage", "validate_run_spec", "preflight", "freeze_stage_plan", "execute_stage", "_admission_failure", "_run_failure", "_execution_errors", "_execute_run_request", "run_request", "retry_request", "finalize_run", "execute_benchmark", "plan_diff", "status", "_publication_path", "_public_publication_status", "publication_status", "retry_publication", "workspace_status", "save", "export_run", "_paper", "build_paper", "verify_paper", "_policy", "_verify_document", "_verify_run", "verify_run", "lineage", "compare_runs", "verify_benchmark", "export_pointer", "verify_pointer", "get_schema", "env_doctor", "get_capabilities", "init_workspace", "restore_artifacts", "_indexed_artifact", "artifact_policy", "artifact_status", "run_many", "_catalog_run_source", "catalog_rebuild", "catalog_scan", "catalog_pull", "catalog_tags", "catalog_tag", "search_runs", "search_results", "search_artifacts", "search_measurements", "search_benchmarks", "knowledge_refresh", "publish_run_journal", "search_knowledge", "publish_knowledge", "operation_success_model", "request_failure", "dispatch", "result_json_bytes"]⟩

private def m_artifact_loaders : Module :=
  ⟨"artifact_loaders.py", [
    ⟨"ArtifactLoaderError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"ArtifactLoaderWorkerContext", .execution, ["BaseModel"], [
      ⟨"workspace_root", .context, (.name "Path"), none⟩,
      ⟨"loader", .context, (.name "CallableRef"), none⟩,
      ⟨"loader_path", .context, (.name "Path"), none⟩,
      ⟨"artifact_name", .context, (.name "ArtifactName"), none⟩,
      ⟨"members", .context, (.specialize "tuple" [(.specialize "tuple" [(.name "ReuseFileIdentity"), (.name "ObservedPath")]), (.name "...")]), none⟩,
      ⟨"run", .producer, (.name "RunPlan"), none⟩,
      ⟨"result_path", .context, (.name "Path"), none⟩
    ], ["validate_paths"]⟩
  ], ["_load_artifact_value", "_validate_resume_state", "validate_artifact_context", "execute_artifact_loader"]⟩

private def m_artifact_values : Module :=
  ⟨"artifact_values.py", [
    ⟨"StageArtifactRef", .reference, ["ProtocolModel"], [
      ⟨"stage_id", .producer, (.name "StageId"), (some "Field(description='Stage that produced the artifact.')")⟩,
      ⟨"artifact_name", .selector, (.name "ArtifactName"), (some "Field(description='Name declared by that stage.')")⟩
    ], []⟩,
    ⟨"ArtifactPointer", .reference, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "2")]), (some "2")⟩,
      ⟨"run", .producer, (.name "RunFile"), none⟩,
      ⟨"artifact", .source, (.name "StageArtifactRef"), none⟩,
      ⟨"benchmark_result", .source, (.either (.name "BenchmarkFile") (.name "None")), (some "None")⟩
    ], ["occurrence"]⟩,
    ⟨"ResolvedSingleFileArtifact", .evidence, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'file'")]), (some "'file'")⟩,
      ⟨"relative_path", .evidence, (.name "RelPath"), (some "Field(description='Workspace-relative path declared for artifact materialization.')")⟩,
      ⟨"file", .storage, (.name "SnapshotFileRef"), (some "Field(description='Immutable identity and storage path of the produced file.')")⟩
    ], []⟩,
    ⟨"ResolvedBundleArtifact", .evidence, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'bundle'")]), (some "'bundle'")⟩,
      ⟨"relative_path", .evidence, (.name "RelPath"), (some "Field(description='Workspace-relative root declared for bundle materialization.')")⟩,
      ⟨"members", .evidence, (.specialize "tuple" [(.name "ResolvedSingleFileArtifact"), (.name "...")]), (some "Field(min_length=2, description='Ordered identities of the files beneath the output directory.')")⟩
    ], ["validate_member_paths"]⟩,
    ⟨"Readable", .signature, ["Protocol"], [], ["open", "read_bytes", "read_text"]⟩,
    ⟨"_FileObject", .evidence, [], [
      ⟨"identity", .source, (.name "_FileIdentity"), none⟩,
      ⟨"_opener", .evidence, (.specialize "Callable" [(.name "[]"), (.specialize "AbstractContextManager" [(.name "BinaryIO")])]), (some "field(repr=False, compare=False)")⟩
    ], ["open", "read_bytes", "read_text"]⟩,
    ⟨"Artifact", .view, [], [
      ⟨"_input", .source, (.name "benchmark._SavedInput"), (some "field(repr=False)")⟩,
      ⟨"_run_id", .producer, (.name "RunId"), (some "field(repr=False)")⟩,
      ⟨"_value", .value, (.name "InputValue"), (some "field(repr=False, compare=False)")⟩
    ], ["pointer", "name", "stage_id", "run_id", "data_role", "members", "open", "read_bytes", "read_text", "__repr__"]⟩,
    ⟨"_Reader", .view, [], [
      ⟨"_file", .source, (.name "_FileObject"), (some "field(repr=False)")⟩
    ], ["open", "read_bytes", "read_text"]⟩,
    ⟨"ReadInputs", .view, ["Mapping"], [], ["__init__", "__getitem__", "__iter__", "__len__"]⟩
  ], ["validate_member_paths", "artifact_members", "_reader", "readable", "_artifact_value"]⟩

private def m_artifacts : Module :=
  ⟨"artifacts.py", [
    ⟨"ArtifactLocalCopy", .locator, ["BaseModel"], [
      ⟨"location", .storage, (.name "LocalSource"), none⟩,
      ⟨"state", .storage, (.specialize "Literal" [(.name "'unchanged'"), (.name "'changed'"), (.name "'missing'"), (.name "'unreadable'")]), none⟩
    ], []⟩,
    ⟨"ArtifactMemberStorage", .locator, ["BaseModel"], [
      ⟨"file", .storage, (.name "CatalogFile"), none⟩,
      ⟨"offload_allowed_by_policy", .storage, (.either (.name "bool") (.name "None")), none⟩,
      ⟨"local", .storage, (.specialize "tuple" [(.name "ArtifactLocalCopy"), (.name "...")]), none⟩,
      ⟨"remote", .storage, (.specialize "tuple" [(.name "ResolvedFileRef"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"ArtifactStorageStatus", .view, ["BaseModel"], [
      ⟨"workspace", .storage, (.name "Path"), (some "Field(description='Workspace whose registry supplies local copy paths.')")⟩,
      ⟨"artifact", .source, (.name "CatalogArtifact"), (some "Field(description='Catalog identity whose storage was observed.')")⟩,
      ⟨"preference", .fields, (.either (.name "RetentionPreference") (.name "None")), (some "Field(description='Saved artifact preference, or absent registration.')")⟩,
      ⟨"default_offload", .fields, (.name "bool"), (some "Field(description='Current workspace default used by inherited policy.')")⟩,
      ⟨"members", .fields, (.specialize "tuple" [(.name "ArtifactMemberStorage"), (.name "...")]), (some "Field(description='Policy and observed locations for each artifact member.')")⟩
    ], ["retention_policy", "effective_policy"]⟩
  ], ["_observe_local_copy", "_recorded_remote_copies", "artifact_storage", "artifact_storage_many", "artifact", "artifact_reference", "artifact_path"]⟩

private def m_authoring : Module :=
  ⟨"authoring.py", [
    ⟨"StageDraftOutputRef", .selector, [], [
      ⟨"producer", .producer, (.name "StageDraft"), none⟩,
      ⟨"output_name", .selector, (.name "OutputName"), none⟩
    ], []⟩,
    ⟨"ExternalInputDraft", .definition, ["BaseModel"], [
      ⟨"name", .definition, (.name "InputName"), (some "Field(description='Key used to read this file in context.inputs.')")⟩,
      ⟨"path", .storage, (.name "RelPath"), none⟩,
      ⟨"data_role", .definition, (.name "DataRole"), none⟩
    ], []⟩,
    ⟨"InputBinding", .application, ["BaseModel"], [
      ⟨"name", .arguments, (.name "InputName"), (some "Field(description='Key used to read this input in context.inputs.')")⟩,
      ⟨"source", .source, (.either (.name "_SavedInput") (.name "StageDraftOutputRef")), (some "Field(description='Artifact selected from an earlier stage or completed run.')")⟩
    ], []⟩,
    ⟨"BaseSpecDraft", .definition, ["BaseModel"], [
      ⟨"kind", .context, (.name "str"), none⟩,
      ⟨"outputs", .definition, (.specialize "dict" [(.name "OutputName"), (.name "OutputDraft")]), (some "Field(min_length=1)")⟩,
      ⟨"env", .definition, (.either (.name "EnvSpec") (.name "None")), (some "None")⟩
    ], ["validate_output_names"]⟩,
    ⟨"DownloadSpecDraft", .definition, ["BaseSpecDraft"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'download'")]), (some "'download'")⟩,
      ⟨"inputs", .arguments, (.specialize "dict" [(.name "InputName"), (.name "HttpRequestSpec")]), (some "Field(min_length=1)")⟩,
      ⟨"http", .definition, (.name "HttpDraft"), (some "Field(default_factory=BuiltinHttpImplementationSpec)")⟩,
      ⟨"policy", .constraints, (.name "HttpRetrievalPolicy"), none⟩
    ], ["validate_transport"]⟩,
    ⟨"ComputationDraft", .definition, ["BaseSpecDraft"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'build'"), (.name "'embed'"), (.name "'diagnostic'"), (.name "'train'"), (.name "'eval'")]), none⟩,
      ⟨"implementation", .definition, (.specialize "Callable" [(.name "[StageContext[Any]]"), (.name "None")]), none⟩,
      ⟨"config", .arguments, (.specialize "SerializeAsAny" [(.name "Config")]), none⟩,
      ⟨"metrics", .definition, (.specialize "tuple" [(.specialize "MetricDraft" [(.name "Any")]), (.name "...")]), (some "()")⟩,
      ⟨"reuse", .definition, (.name "StageReuseMode"), (some "Field(default='verified', description='Reuse a fully verified matching stage result by default; never forces computation in a new run.')")⟩,
      ⟨"file_access", .definition, (.name "StageFileAccessMode"), (some "'unrestricted'")⟩,
      ⟨"inputs", .arguments, (.specialize "dict" [(.name "InputName"), (.name "_BoundStageInput")]), (some "Field(default_factory=dict)")⟩,
      ⟨"input_roots", .definition, (.specialize "Literal" [(.name "'any'"), (.name "'download'")]), (some "'any'")⟩,
      ⟨"objective", .definition, (.either (.name "MetricObjectiveDraft") (.name "None")), (some "None")⟩,
      ⟨"eval_id", .definition, (.either (.name "EvalId") (.name "None")), (some "None")⟩,
      ⟨"split_inputs", .definition, (.specialize "tuple" [(.name "InputName"), (.name "...")]), (some "()")⟩
    ], ["validate_config"]⟩,
    ⟨"StageDraft", .definition, ["BaseModel"], [
      ⟨"spec", .definition, (.name "StageSpecDraft"), none⟩,
      ⟨"stage_id", .producer, (.either (.name "StageId") (.name "None")), (some "Field(default=None, description='Name of this stage within a variant.')")⟩
    ], ["outputs"]⟩,
    ⟨"FactorDraft", .definition, ["BaseModel"], [
      ⟨"levels", .definition, (.specialize "tuple" [(.name "LevelId"), (.name "...")]), (some "Field(min_length=2)")⟩,
      ⟨"factor_id", .definition, (.either (.name "FactorId") (.name "None")), (some "Field(default=None, description=\"Name used to select this factor's levels in variants.\")")⟩
    ], ["level"]⟩,
    ⟨"VariantDraft", .definition, ["BaseModel"], [
      ⟨"levels", .definition, (.specialize "dict" [(.name "FactorId"), (.name "LevelId")]), none⟩,
      ⟨"stages", .definition, (.specialize "dict" [(.name "StageId"), (.name "StageDraft")]), (some "Field(min_length=1)")⟩,
      ⟨"estimator", .definition, (.name "StageDraftOutputRef"), none⟩,
      ⟨"variant_id", .definition, (.either (.name "VariantId") (.name "None")), (some "Field(default=None, description='Name used to select this variant in an experiment.')")⟩
    ], []⟩,
    ⟨"ExperimentDraft", .definition, ["BaseModel"], [
      ⟨"experiment_id", .definition, (.name "ExperimentId"), none⟩,
      ⟨"factors", .definition, (.specialize "dict" [(.name "FactorId"), (.name "FactorDraft")]), (some "Field(default_factory=dict)")⟩,
      ⟨"variants", .definition, (.specialize "dict" [(.name "VariantId"), (.name "VariantDraft")]), (some "Field(min_length=1)")⟩,
      ⟨"replicates", .definition, (.specialize "dict" [(.name "ReplicateId"), (.name "RNGSeed")]), (some "Field(min_length=1)")⟩
    ], ["validate_variants"]⟩,
    ⟨"RunPlanDraft", .definition, ["BaseModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "2")]), (some "2")⟩,
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"experiment", .definition, (.name "ExperimentDraft"), none⟩,
      ⟨"variant", .definition, (.name "VariantId"), none⟩,
      ⟨"replicate", .definition, (.name "ReplicateId"), none⟩,
      ⟨"benchmark", .definition, (.either (.name "BenchmarkDraft") (.name "None")), (some "None")⟩,
      ⟨"source", .source, (.name "GitSource"), none⟩,
      ⟨"env", .definition, (.name "EnvSpec"), none⟩,
      ⟨"reproducibility", .definition, (.name "RuntimeSpec"), none⟩,
      ⟨"execution_policy", .definition, (.name "ExecutionMode"), (some "Field(description='Policy selected during authoring')")⟩
    ], []⟩,
    ⟨"Draft", .value, [], [], []⟩,
    ⟨"_Resolved", .value, ["Draft"], [], []⟩,
    ⟨"Factor", .definition, ["BaseModel", "Draft", "Generic[_Value]"], [
      ⟨"factor_id", .definition, (.name "FactorId"), none⟩,
      ⟨"levels", .definition, (.specialize "Annotated" [(.specialize "Mapping" [(.name "LevelId"), (.name "_Value")]), (.name "Field(min_length=2)"), (.name "AfterValidator(MappingProxyType)"), (.name "PlainSerializer(lambda levels: dict(levels))")]), none⟩
    ], ["declaration", "select", "__bool__"]⟩,
    ⟨"_ParamSchema", .implementation, [], [], ["__get_pydantic_core_schema__"]⟩,
    ⟨"Param", .definition, [], [], ["__class_getitem__"]⟩,
    ⟨"FactorConfig", .definition, ["BaseModel", "Generic[Phase]"], [],
      ["__new__", "is_symbolic", "_bindings", "factors", "_selected", "resolve"]⟩,
    ⟨"FrozenPlanFiles", .value, ["BaseModel"], [
      ⟨"run", .producer, (.name "RunPlan"), (some "Field(description='Compiled run specification saved by freezing.')")⟩,
      ⟨"reference", .value, (.name "PlanFile"), (some "Field(description='Immutable reference to the saved run specification.')")⟩,
      ⟨"files", .storage, (.specialize "tuple" [(.name "Path"), (.name "...")]), (some "Field(description='Local files materialized for the plan.')")⟩,
      ⟨"publication_path", .value, (.either (.name "Path") (.name "None")), (some "Field(default=None, description='Durable publication operation for the saved plan.')")⟩
    ], ["stage_path"]⟩,
    ⟨"StageSelectionError", .failure, ["ValueError"], [], []⟩
  ], ["_python_source", "_callable_reference", "_config_reference", "_freeze_http", "_new_run_id", "factor", "factor", "factor", "matrix", "variant", "replicate", "experiment_version_id", "_named_drafts", "experiment", "_resolve_plan_environment", "plan", "_spec_path", "_freeze_input", "_freeze_output", "_freeze_stage", "input", "input", "input", "input", "_stage_inputs", "download", "stage", "_compile_metric", "_compile_metrics", "_compile_variant", "_compile_plan", "_compile_graph", "freeze_run_plan", "_save_compiled_plan", "_stage_output", "freeze_stage_plan", "expand"]⟩

private def m_benchmark : Module :=
  ⟨"benchmark.py", [
    ⟨"MetricCriterion", .definition, ["ProtocolModel"], [
      ⟨"metric_id", .definition, (.name "MetricId"), none⟩,
      ⟨"comparison", .definition, (.specialize "Literal" [(.name "'ge'"), (.name "'le'")]), none⟩,
      ⟨"threshold", .definition, (.name "float"), (some "Field(allow_inf_nan=False)")⟩
    ], []⟩,
    ⟨"_SavedInput", .definition, ["BaseModel"], [
      ⟨"run", .producer, (.name "RunFile"), none⟩,
      ⟨"artifact", .source, (.name "StageArtifactRef"), none⟩,
      ⟨"benchmark_result", .definition, (.either (.name "BenchmarkFile") (.name "None")), (some "None")⟩,
      ⟨"path", .storage, (.name "RelPath"), none⟩,
      ⟨"data_role", .definition, (.name "DataRole"), none⟩
    ], []⟩,
    ⟨"BenchmarkDraft", .definition, ["BaseModel"], [
      ⟨"benchmark_id", .definition, (.name "BenchmarkId"), none⟩,
      ⟨"eval_id", .definition, (.name "EvalId"), none⟩,
      ⟨"test", .definition, (.name "_SavedInput"), none⟩,
      ⟨"splits", .definition, (.specialize "dict" [(.name "InputName"), (.name "_SavedInput")]), (some "Field(min_length=1)")⟩,
      ⟨"metrics", .definition, (.specialize "tuple" [(.specialize "MetricDraft" [(.name "Any")]), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"criteria", .definition, (.specialize "tuple" [(.name "MetricCriterionDraft"), (.name "...")]), (some "()")⟩,
      ⟨"execution_count", .definition, (.specialize "Literal" [(.name "2")]), (some "2")⟩
    ], ["validate_metrics", "check_selections"]⟩,
    ⟨"BenchmarkSpec", .definition, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"benchmark_id", .definition, (.name "BenchmarkId"), none⟩,
      ⟨"eval_id", .definition, (.name "EvalId"), none⟩,
      ⟨"test", .definition, (.name "PointerFile"), none⟩,
      ⟨"splits", .definition, (.specialize "dict" [(.name "InputName"), (.name "PointerFile")]), (some "Field(min_length=1)")⟩,
      ⟨"metric_ids", .definition, (.specialize "tuple" [(.name "MetricId"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"criteria", .definition, (.specialize "tuple" [(.name "MetricCriterion"), (.name "...")]), (some "()")⟩,
      ⟨"execution_count", .definition, (.specialize "Literal" [(.name "2")]), (some "2")⟩
    ], ["validate_unique_metrics"]⟩,
    ⟨"ArtifactComparisonReceipt", .verification, ["ProtocolModel"], [
      ⟨"artifact", .source, (.name "StageArtifactRef"), none⟩,
      ⟨"candidate_stage", .evidence, (.name "StageResultRef"), none⟩,
      ⟨"confirmation_stage", .evidence, (.name "StageResultRef"), none⟩,
      ⟨"candidate_digest", .evidence, (.name "SHA256"), none⟩,
      ⟨"confirmation_digest", .evidence, (.name "SHA256"), none⟩
    ], ["passed"]⟩,
    ⟨"BenchmarkMetricResult", .result, ["ProtocolModel"], [
      ⟨"metric_id", .definition, (.name "MetricId"), none⟩,
      ⟨"candidate_citation", .fields, (.name "ArtifactRef"), none⟩,
      ⟨"confirmation_citation", .fields, (.name "ArtifactRef"), none⟩,
      ⟨"candidate_verification", .fields, (.name "ResolvedFileRef"), none⟩,
      ⟨"confirmation_verification", .fields, (.name "ResolvedFileRef"), none⟩,
      ⟨"candidate_value", .fields, (.name "float"), (some "Field(allow_inf_nan=False)")⟩,
      ⟨"confirmation_value", .fields, (.name "float"), (some "Field(allow_inf_nan=False)")⟩,
      ⟨"matched", .fields, (.name "bool"), none⟩,
      ⟨"criterion", .fields, (.either (.name "MetricCriterion") (.name "None")), (some "None")⟩
    ], ["validate_subject", "meets_criterion"]⟩,
    ⟨"BenchmarkResult", .result, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"benchmark", .fields, (.name "BenchmarkSpecFile"), none⟩,
      ⟨"run", .producer, (.name "RunFile"), none⟩,
      ⟨"confirmation", .fields, (.name "AttemptFile"), none⟩,
      ⟨"artifacts", .fields, (.specialize "tuple" [(.name "ArtifactComparisonReceipt"), (.name "...")]), (some "Field(min_length=2)")⟩,
      ⟨"metrics", .fields, (.specialize "tuple" [(.name "BenchmarkMetricResult"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"status", .fields, (.specialize "Literal" [(.name "'verified'"), (.name "'passed'"), (.name "'failed'")]), none⟩,
      ⟨"completed_at", .producer, (.name "AwareDatetime"), none⟩
    ], ["validate_receipt_sets"]⟩
  ], ["_check_metric_bindings", "at_least", "at_most", "benchmark"]⟩

private def m_benchmarks : Module :=
  ⟨"benchmarks.py", [
    ⟨"Member", .evidence, [], [
      ⟨"run_id", .producer, (.name "str"), none⟩,
      ⟨"seed", .context, (.name "int"), none⟩,
      ⟨"receipt", .storage, (.name "str"), none⟩,
      ⟨"sha256", .evidence, (.name "str"), none⟩,
      ⟨"specification", .definition, (.name "str"), none⟩,
      ⟨"benchmark_id", .selector, (.name "str"), none⟩,
      ⟨"status", .evidence, (.name "str"), none⟩,
      ⟨"scores", .value, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.name "float"), (.name "str")]), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Result", .result, [], [
      ⟨"members", .evidence, (.specialize "tuple" [(.name "Member"), (.name "...")]), none⟩,
      ⟨"metric", .selector, (.either (.name "str") (.name "None")), none⟩,
      ⟨"reduction", .definition, (.either (.specialize "Literal" [(.name "'mean'")]) (.name "None")), none⟩,
      ⟨"exact", .value, (.either (.name "str") (.name "None")), none⟩,
      ⟨"value", .value, (.either (.name "float") (.name "None")), none⟩
    ], ["id"]⟩,
    ⟨"Promotion", .provenance, [], [
      ⟨"name", .selector, (.name "str"), none⟩,
      ⟨"previous", .source, (.either (.name "str") (.name "None")), none⟩,
      ⟨"result", .evidence, (.name "Result"), none⟩
    ], ["id"]⟩,
    ⟨"_Audit", .verification, [], [], ["__init__", "member", "reconstruct", "published", "select", "chain"]⟩
  ], ["_bytes", "_event", "_head", "_document", "_combine", "_audit", "_name", "aggregate", "publish", "pin", "current", "history", "verify"]⟩

private def m_bundles : Module :=
  ⟨"bundles.py", [

  ], []⟩

private def m_catalog : Module :=
  ⟨"catalog.py", [
    ⟨"CatalogRun", .view, ["ProtocolModel"], [
      ⟨"run", .producer, (.name "RunFile"), none⟩,
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"experiment_id", .fields, (.name "ExperimentId"), none⟩,
      ⟨"variant_id", .fields, (.name "VariantId"), none⟩,
      ⟨"replicate_id", .fields, (.name "ReplicateId"), none⟩,
      ⟨"status", .fields, (.name "CatalogRunStatus"), none⟩,
      ⟨"source_commit", .fields, (.name "GitCommit"), none⟩,
      ⟨"env_sha256", .fields, (.name "SHA256"), none⟩,
      ⟨"reproducibility_sha256", .fields, (.name "SHA256"), none⟩,
      ⟨"benchmark_id", .fields, (.either (.name "BenchmarkId") (.name "None")), none⟩,
      ⟨"verification", .evidence, (.specialize "Literal" [(.name "'verified'")]), (some "'verified'")⟩,
      ⟨"completed_at", .producer, (.name "AwareDatetime"), none⟩
    ], []⟩,
    ⟨"CatalogFile", .selector, ["ProtocolModel"], [
      ⟨"snapshot", .source, (.name "StageResultSnapshotRef"), none⟩,
      ⟨"file", .storage, (.name "SnapshotFileRef"), none⟩
    ], []⟩,
    ⟨"CatalogArtifact", .view, ["ProtocolModel"], [
      ⟨"run", .producer, (.name "RunFile"), none⟩,
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"stage_id", .producer, (.name "StageId"), none⟩,
      ⟨"artifact_name", .selector, (.name "ArtifactName"), none⟩,
      ⟨"kind", .context, (.specialize "Literal" [(.name "'file'"), (.name "'bundle'")]), none⟩,
      ⟨"data_role", .fields, (.name "DataRole"), none⟩,
      ⟨"files", .storage, (.specialize "tuple" [(.name "CatalogFile"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"citation", .source, (.name "o.ArtifactRef"), none⟩
    ], []⟩,
    ⟨"CatalogMeasurement", .observation, ["ProtocolModel"], [
      ⟨"run", .producer, (.name "RunFile"), none⟩,
      ⟨"measurement", .evidence, (.name "ResolvedFileRef"), none⟩,
      ⟨"citation", .source, (.name "o.ArtifactRef"), none⟩,
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"attempt_id", .producer, (.name "int"), (some "Field(strict=True, ge=1)")⟩,
      ⟨"stage_id", .producer, (.name "StageId"), none⟩,
      ⟨"metric_id", .definition, (.name "MetricId"), none⟩,
      ⟨"value", .fields, (.either (.name "FiniteFloat") (.specialize "dict" [(.name "str"), (.name "FiniteFloat")])), none⟩,
      ⟨"position", .selector, (.either (.name "int") (.name "None")), (some "Field(default=None, ge=0, strict=True)")⟩,
      ⟨"epoch", .producer, (.either (.name "int") (.name "None")), (some "Field(default=None, ge=0)")⟩,
      ⟨"step", .producer, (.either (.name "int") (.name "None")), (some "Field(default=None, ge=0)")⟩,
      ⟨"origin", .producer, (.name "MeasurementOrigin"), none⟩,
      ⟨"measured_at", .producer, (.name "AwareDatetime"), none⟩,
      ⟨"observation", .evidence, (.either (.name "Observation") (.name "None")), (some "Field(default=None, exclude_if=lambda v: v is None)")⟩
    ], ["model_post_init"]⟩,
    ⟨"CatalogBenchmark", .view, ["ProtocolModel"], [
      ⟨"result", .fields, (.name "BenchmarkFile"), none⟩,
      ⟨"run", .producer, (.name "RunFile"), none⟩,
      ⟨"benchmark_id", .fields, (.name "BenchmarkId"), none⟩,
      ⟨"status", .fields, (.name "CatalogBenchmarkStatus"), none⟩,
      ⟨"metrics", .fields, (.specialize "tuple" [(.name "BenchmarkMetricResult"), (.name "...")]), (some "Field(min_length=1)")⟩
    ], []⟩,
    ⟨"CatalogResult", .view, ["ProtocolModel"], [
      ⟨"run", .source, (.name "CatalogRun"), none⟩,
      ⟨"outputs", .fields, (.specialize "tuple" [(.name "CatalogArtifact"), (.name "...")]), none⟩,
      ⟨"latest_measurements", .fields, (.specialize "tuple" [(.name "CatalogMeasurement"), (.name "...")]), none⟩,
      ⟨"measurement_count", .fields, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"benchmarks", .fields, (.specialize "tuple" [(.name "CatalogBenchmark"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"_RunQueryContext", .execution, ["ProtocolModel"], [
      ⟨"tags", .selector, (.specialize "tuple" [(.name "Tag"), (.name "...")]), (some "Field(default=(), exclude_if=lambda value: not value)")⟩,
      ⟨"experiment_id", .context, (.either (.name "ExperimentId") (.name "None")), (some "None")⟩,
      ⟨"variant_ids", .context, (.specialize "tuple" [(.name "VariantId"), (.name "...")]), (some "()")⟩,
      ⟨"run_ids", .context, (.specialize "tuple" [(.name "RunId"), (.name "...")]), (some "Field(default=(), exclude_if=lambda value: not value)")⟩,
      ⟨"completed_before", .constraints, (.either (.name "AwareDatetime") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩,
      ⟨"completed_after", .constraints, (.either (.name "AwareDatetime") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩,
      ⟨"newest_first", .selector, (.name "bool"), (some "Field(default=False, exclude_if=lambda value: not value)")⟩,
      ⟨"run_path", .fields, (.either (.name "RelPath") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩,
      ⟨"limit", .context, (.name "int"), (some "Field(default=50, ge=1, le=500)")⟩,
      ⟨"cursor", .context, (.either (.name "str") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"RunQuery", .application, ["_RunQueryContext"], [
      ⟨"replicate_ids", .arguments, (.specialize "tuple" [(.name "ReplicateId"), (.name "...")]), (some "()")⟩,
      ⟨"statuses", .arguments, (.specialize "tuple" [(.name "CatalogRunStatus"), (.name "...")]), (some "()")⟩,
      ⟨"source_commit", .arguments, (.either (.name "GitCommit") (.name "None")), (some "None")⟩,
      ⟨"env_sha256", .arguments, (.either (.name "SHA256") (.name "None")), (some "None")⟩,
      ⟨"reproducibility_sha256", .arguments, (.either (.name "SHA256") (.name "None")), (some "None")⟩,
      ⟨"benchmark_id", .arguments, (.either (.name "BenchmarkId") (.name "None")), (some "None")⟩,
      ⟨"input_sha256", .arguments, (.either (.name "SHA256") (.name "None")), (some "None")⟩,
      ⟨"artifact_sha256", .arguments, (.either (.name "SHA256") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"ArtifactQuery", .application, ["_RunQueryContext"], [
      ⟨"stage_ids", .arguments, (.specialize "tuple" [(.name "StageId"), (.name "...")]), (some "()")⟩,
      ⟨"artifact_names", .arguments, (.specialize "tuple" [(.name "ArtifactName"), (.name "...")]), (some "()")⟩,
      ⟨"data_roles", .arguments, (.specialize "tuple" [(.name "DataRole"), (.name "...")]), (some "()")⟩,
      ⟨"sha256", .source, (.either (.name "SHA256") (.name "None")), (some "None")⟩,
      ⟨"path", .fields, (.either (.name "RelPath") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩,
      ⟨"kind", .selector, (.either (.specialize "Literal" [(.name "'file'"), (.name "'bundle'")]) (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩,
      ⟨"source_commit", .arguments, (.either (.name "GitCommit") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"MeasurementQuery", .application, ["_RunQueryContext"], [
      ⟨"run_ids", .arguments, (.specialize "tuple" [(.name "RunId"), (.name "...")]), (some "()")⟩,
      ⟨"stage_ids", .arguments, (.specialize "tuple" [(.name "StageId"), (.name "...")]), (some "()")⟩,
      ⟨"metric_ids", .arguments, (.specialize "tuple" [(.name "MetricId"), (.name "...")]), (some "()")⟩,
      ⟨"input_sha256", .arguments, (.either (.name "SHA256") (.name "None")), (some "None")⟩,
      ⟨"env_sha256", .arguments, (.either (.name "SHA256") (.name "None")), (some "None")⟩,
      ⟨"minimum", .arguments, (.either (.name "float") (.name "None")), (some "Field(default=None, allow_inf_nan=False)")⟩,
      ⟨"maximum", .arguments, (.either (.name "float") (.name "None")), (some "Field(default=None, allow_inf_nan=False)")⟩,
      ⟨"origins", .arguments, (.specialize "tuple" [(.name "MeasurementOrigin"), (.name "...")]), (some "()")⟩
    ], []⟩,
    ⟨"BenchmarkQuery", .application, ["_RunQueryContext"], [
      ⟨"benchmark_ids", .arguments, (.specialize "tuple" [(.name "BenchmarkId"), (.name "...")]), (some "()")⟩,
      ⟨"statuses", .arguments, (.specialize "tuple" [(.name "CatalogBenchmarkStatus"), (.name "...")]), (some "()")⟩,
      ⟨"metric_ids", .arguments, (.specialize "tuple" [(.name "MetricId"), (.name "...")]), (some "()")⟩,
      ⟨"source_commit", .arguments, (.either (.name "GitCommit") (.name "None")), (some "None")⟩,
      ⟨"env_sha256", .arguments, (.either (.name "SHA256") (.name "None")), (some "None")⟩,
      ⟨"input_sha256", .arguments, (.either (.name "SHA256") (.name "None")), (some "None")⟩,
      ⟨"artifact_sha256", .arguments, (.either (.name "SHA256") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"CatalogPage", .view, ["ProtocolModel"], [
      ⟨"items", .fields, (.specialize "tuple" [(.name "ItemT"), (.name "...")]), none⟩,
      ⟨"next_cursor", .fields, (.either (.name "str") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"CatalogRefreshResult", .result, ["ProtocolModel"], [
      ⟨"database", .fields, (.name "Path"), none⟩,
      ⟨"sha256", .source, (.name "SHA256"), (some "Field(description='Observed database bytes; concurrent writes can change the hash.')")⟩,
      ⟨"accepted", .fields, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"rejected", .fields, (.name "int"), (some "Field(ge=0)")⟩
    ], []⟩,
    ⟨"CatalogScanResult", .result, ["CatalogRefreshResult"], [
      ⟨"journal_references", .fields, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"already_indexed", .fields, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"terminal_files", .fields, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"unregistered", .fields, (.specialize "tuple" [(.name "RelPath"), (.name "...")]), none⟩,
      ⟨"unjournaled", .fields, (.specialize "tuple" [(.name "RelPath"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"CatalogRunSource", .view, [], [
      ⟨"reference", .fields, (.name "RunFile"), none⟩,
      ⟨"verified", .fields, (.name "VerifiedRunResult"), none⟩,
      ⟨"reuse_candidates", .fields, (.specialize "tuple" [(.name "StageReuseCandidate"), (.name "...")]), (some "()")⟩
    ], ["from_verified"]⟩,
    ⟨"_InvalidCatalog", .failure, ["sqlite3.DatabaseError"], [], []⟩,
    ⟨"Catalog", .implementation, [], [], ["__init__", "resolve", "rebuild", "_index", "pull", "index_run", "index_benchmark", "refresh_knowledge", "_rebuild", "runs", "_runs", "_select_runs", "results", "artifacts", "measurements", "benchmarks", "lineage", "reuse_candidate", "_knowledge_records", "diagnostics", "assertions", "scan", "similar"]⟩
  ], ["_source_error", "_digests", "_successful_attempt", "_run_row", "_stage_owner", "_artifact_rows", "_measurement_rows", "_query_key", "_cursor_offset", "_validate_reuse_candidate", "catalog_database_path", "_check_catalog_files", "connect_catalog_reader", "_catalog_writer", "_record_source", "_has_run", "_write_run_source", "_knowledge_bytes", "_knowledge_chain", "_write_benchmark_source", "_payloads", "_run_digests", "_matching_runs", "_page", "catalog"]⟩

private def m_cli : Module :=
  ⟨"cli.py", [
    ⟨"CliParseError", .failure, ["ValueError"], [], []⟩,
    ⟨"ViperArgumentParser", .implementation, ["ArgumentParser"], [], ["__init__", "parse_args", "error"]⟩,
    ⟨"_StageInputAction", .implementation, ["argparse.Action"], [], ["__call__"]⟩
  ], ["_command_path", "_command_help", "_help_parser", "add_root", "_add_source_trust", "parse_artifact_selector", "parse_retention_selector", "parse_query", "_compare_runs_summary", "_write_json_sidecar", "_add_catalog_filters", "_add_catalog_dates", "build_parser", "_catalog_day", "_midnight", "_catalog_window", "_catalog_logical_path", "_catalog_dates", "_catalog_command", "_operation_and_payload", "_artifact_completion_times", "_render_lineage", "_next_catalog_page", "_numeric_values", "_covered_metric_receipt", "_result_json_output", "_export_results", "_render", "main"]⟩

private def m_cloud : Module :=
  ⟨"cloud.py", [
    ⟨"PublicationTarget", .locator, ["ProtocolModel"], [
      ⟨"repository", .storage, (.name "ViperCloudRepository"), (some "Field(description='Cloud repository to publish to.')")⟩,
      ⟨"destination", .storage, (.name "ViperCloudDestination"), (some "Field(description='Logical publication workspace.')")⟩,
      ⟨"google_project_id", .storage, (.either (.name "str") (.name "None")), (some "Field(default=None, description='Google Cloud quota identifier.')")⟩,
      ⟨"gcp_service_account", .storage, (.either (.name "str") (.name "None")), (some "Field(default=None, description='Required attached GCP service-account email.')")⟩
    ], ["require_attached_identity_configuration"]⟩,
    ⟨"ViperCloud", .implementation, [], [], ["__init__", "_create_provider", "_repository_for", "for_target", "for_reference", "publish", "fetch", "fetch_to_path", "list_files", "verify_file", "manifest_matches", "matches_copy_version", "verify_copy", "verify_copy_with_versions", "_service_for"]⟩
  ], ["_gcs_type", "_hub_type", "publish", "publish", "publish"]⟩

private def m_compiler : Module :=
  ⟨"compiler.py", [

  ], ["mean_products", "evaluate_groups", "batch_evidence", "exact_batch"]⟩

private def m_computations : Module :=
  ⟨"computations.py", [

  ], []⟩

private def m_config : Module :=
  ⟨"config.py", [
    ⟨"Config", .implementation, ["BaseModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "2")]), (some "2")⟩
    ], ["validate_extra_values"]⟩,
    ⟨"BuildConfig", .policy, ["Config"], [], []⟩,
    ⟨"EmbedConfig", .policy, ["Config"], [], []⟩,
    ⟨"TrainConfig", .policy, ["Config"], [], []⟩,
    ⟨"EvalConfig", .policy, ["Config"], [], ["exclude_shared_fields"]⟩,
    ⟨"MetricConfig", .policy, ["Config"], [], []⟩,
    ⟨"HttpConfig", .policy, ["Config"], [], []⟩,
    ⟨"DiagnosticConfig", .policy, ["Config"], [], []⟩,
    ⟨"ConfigTypeRef", .signature, ["ProtocolModel"], [
      ⟨"owner", .producer, (.name "ConfigOwner"), none⟩,
      ⟨"path", .storage, (.name "PythonPath"), none⟩,
      ⟨"symbol", .constraints, (.name "Symbol"), none⟩,
      ⟨"sha256", .source, (.name "SHA256"), none⟩,
      ⟨"bytes", .constraints, (.name "int"), (some "Field(gt=0)")⟩,
      ⟨"definition_sha256", .constraints, (.either (.name "SHA256") (.name "None")), (some "None")⟩,
      ⟨"schema_sha256", .constraints, (.either (.name "SHA256") (.name "None")), (some "None")⟩
    ], []⟩
  ], ["stage_config_type", "config_definition_sha256", "config_schema_sha256", "type_ref"]⟩

private def m_diagnostics : Module :=
  ⟨"diagnostics.py", [

  ], ["session", "new_origin", "_pin", "source", "plan", "_run_pair", "_worker_bytes", "_dispatch", "_check_inputs", "_authorize", "_reserve", "_publish", "_read_bytes", "receipt", "execute", "execute_many", "reload", "reload_many", "_read_record", "diagnose", "selections", "load", "project_tensor", "issue_batch", "publish_batch", "read_batch"]⟩

private def m_evidence : Module :=
  ⟨"evidence.py", [
    ⟨"VerificationError", .failure, ["ValueError"], [], []⟩,
    ⟨"VerificationPolicy", .verification, [], [
      ⟨"trusted_source_repositories", .evidence, (.specialize "frozenset" [(.name "str")]), none⟩
    ], ["permits_source"]⟩,
    ⟨"MetricExecutionReceipt", .evidence, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"attempt_id", .producer, (.name "int"), (some "Field(ge=1)")⟩,
      ⟨"metric_id", .definition, (.name "MetricId"), none⟩,
      ⟨"stage_id", .producer, (.name "StageId"), none⟩,
      ⟨"purpose", .evidence, (.specialize "Literal" [(.name "'measurement'"), (.name "'verification'")]), none⟩,
      ⟨"implementation", .evidence, (.name "CallableRef"), none⟩,
      ⟨"config_type", .evidence, (.name "ConfigTypeRef"), none⟩,
      ⟨"config", .arguments, (.name "MetricConfig"), none⟩,
      ⟨"dependencies", .arguments, (.specialize "tuple" [(.name "ResolvedMetricDependency"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"startup", .evidence, (.name "ProcessStartupReceipt"), none⟩,
      ⟨"execution_context", .evidence, (.name "ExecutionContext"), none⟩,
      ⟨"python_env", .evidence, (.name "PythonEnvSpec"), none⟩,
      ⟨"value", .evidence, (.name "float"), (some "Field(allow_inf_nan=False)")⟩,
      ⟨"started_at", .producer, (.name "AwareDatetime"), none⟩,
      ⟨"completed_at", .producer, (.name "AwareDatetime"), none⟩,
      ⟨"outcome", .evidence, (.specialize "Literal" [(.name "'succeeded'")]), (some "'succeeded'")⟩
    ], []⟩,
    ⟨"MetricVerificationReceipt", .verification, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"citation", .source, (.name "ArtifactRef"), none⟩,
      ⟨"production", .evidence, (.name "MetricExecutionReceipt"), none⟩,
      ⟨"recomputation", .evidence, (.name "MetricExecutionReceipt"), none⟩,
      ⟨"comparator", .constraints, (.name "FloatComparator"), none⟩,
      ⟨"passed", .evidence, (.name "bool"), none⟩,
      ⟨"completed_at", .producer, (.name "AwareDatetime"), none⟩
    ], ["validate_execution_ownership"]⟩,
    ⟨"VerifiedSnapshotFile", .evidence, [], [
      ⟨"reference", .evidence, (.name "SnapshotFileRef"), none⟩,
      ⟨"local_path", .storage, (.name "Path"), none⟩
    ], []⟩,
    ⟨"VerifiedArtifact", .evidence, [], [
      ⟨"artifact", .source, (.name "ResolvedArtifact"), none⟩,
      ⟨"files", .storage, (.specialize "tuple" [(.name "VerifiedSnapshotFile"), (.name "...")]), none⟩,
      ⟨"data_role", .evidence, (.name "DataRole"), none⟩,
      ⟨"references", .evidence, (.specialize "tuple" [(.name "ResolvedFileRef"), (.name "...")]), (some "()")⟩
    ], []⟩,
    ⟨"VerifiedRunPlan", .evidence, [], [
      ⟨"run", .producer, (.name "RunPlan"), none⟩,
      ⟨"reference", .evidence, (.name "PlanFile"), none⟩,
      ⟨"experiment", .evidence, (.name "ExperimentSpec"), none⟩,
      ⟨"variant", .evidence, (.name "VariantSpec"), none⟩,
      ⟨"benchmark", .evidence, (.either (.name "BenchmarkSpec") (.name "None")), none⟩,
      ⟨"stages", .evidence, (.specialize "dict" [(.name "StageId"), (.name "StageApplication")]), none⟩
    ], []⟩,
    ⟨"VerifiedProducerRun", .evidence, [], [
      ⟨"result", .evidence, (.name "RunResult"), none⟩,
      ⟨"plan", .definition, (.name "VerifiedRunPlan"), none⟩,
      ⟨"attempts", .evidence, (.specialize "tuple" [(.name "RunAttempt"), (.name "...")]), none⟩,
      ⟨"resolved_stages", .evidence, (.specialize "dict" [(.name "StageId"), (.name "StageResult")]), none⟩
    ], []⟩,
    ⟨"VerifiedRunResult", .evidence, ["VerifiedProducerRun"], [
      ⟨"measurements", .evidence, (.specialize "tuple" [(.name "RecordedMetric"), (.name "...")]), none⟩,
      ⟨"measurement_references", .evidence, (.specialize "tuple" [(.name "ResolvedFileRef"), (.name "...")]), (some "()")⟩,
      ⟨"inputs", .arguments, (.specialize "dict" [(.name "StageId"), (.specialize "dict" [(.name "InputName"), (.name "VerifiedArtifact")])]), (some "field(default_factory=dict)")⟩,
      ⟨"reuse", .evidence, (.specialize "dict" [(.name "StageId"), (.name "StageReuseReceipt")]), (some "field(default_factory=dict)")⟩,
      ⟨"attempt_stages", .evidence, (.specialize "dict" [(.name "int"), (.specialize "dict" [(.name "StageId"), (.name "StageResult")])]), (some "field(default_factory=dict)")⟩,
      ⟨"attempt_inputs", .evidence, (.specialize "dict" [(.name "int"), (.specialize "dict" [(.name "StageId"), (.specialize "dict" [(.name "InputName"), (.name "VerifiedArtifact")])])]), (some "field(default_factory=dict)")⟩,
      ⟨"attempt_reuse", .evidence, (.specialize "dict" [(.name "int"), (.specialize "dict" [(.name "StageId"), (.name "StageReuseReceipt")])]), (some "field(default_factory=dict)")⟩
    ], []⟩,
    ⟨"VerifiedBenchmarkResult", .evidence, [], [
      ⟨"result", .evidence, (.name "BenchmarkResult"), none⟩,
      ⟨"run", .producer, (.name "VerifiedRunResult"), none⟩,
      ⟨"confirmation", .evidence, (.name "RunAttempt"), none⟩,
      ⟨"confirmation_stages", .evidence, (.specialize "dict" [(.name "StageId"), (.name "StageResult")]), none⟩,
      ⟨"confirmation_measurements", .evidence, (.specialize "tuple" [(.name "RecordedMetric"), (.name "...")]), none⟩
    ], []⟩
  ], ["_normalized_stage", "result_bindings", "attempt_local_stages", "_normalized_environment", "verified_input_identity", "build_stage_reuse_key", "interrupted_recomputed_stage", "attempt_reuse_candidates", "catalog_reuse_candidates"]⟩

private def m_execution____init__ : Module :=
  ⟨"execution/__init__.py", [

  ], ["run", "stage", "retry", "benchmark", "run_many"]⟩

private def m_execution___attempt : Module :=
  ⟨"execution/_attempt.py", [
    ⟨"_AttemptAllocation", .authorization, [], [
      ⟨"plan", .definition, (.name "PlanFile"), none⟩,
      ⟨"stages", .context, (.specialize "dict" [(.name "StageId"), (.name "StageApplicationUnion")]), none⟩,
      ⟨"previous_reference", .context, (.either (.name "RunFile") (.name "None")), none⟩,
      ⟨"verified_previous", .context, (.either (.name "VerifiedRunResult") (.name "None")), none⟩,
      ⟨"previous_attempts", .context, (.specialize "tuple" [(.name "AttemptFile"), (.name "...")]), none⟩,
      ⟨"established_downloads", .context, (.specialize "dict" [(.name "StageId"), (.name "DownloadResult")]), none⟩,
      ⟨"attempt_id", .producer, (.name "int"), none⟩,
      ⟨"workspace", .storage, (.name "AttemptWorkspace"), none⟩,
      ⟨"journal", .context, (.name "DurableJournal"), none⟩
    ], []⟩
  ], ["_allocate_attempt", "execute_attempt", "execute_attempt", "execute_attempt"]⟩

private def m_execution___batch : Module :=
  ⟨"execution/_batch.py", [

  ], ["_load_run_spec", "_check_batch_plan", "_failed_run", "run_many"]⟩

private def m_execution___benchmark : Module :=
  ⟨"execution/_benchmark.py", [

  ], ["benchmark"]⟩

private def m_execution___export : Module :=
  ⟨"execution/_export.py", [
    ⟨"_RecordingFetcher", .implementation, [], [], ["__init__", "__call__", "read_executable_source", "read", "path", "_retain_local", "read_viper_source", "read_plan_source", "read_external_executable", "read_external_executable_spec", "list_snapshot_files", "observe_snapshot", "metric_records"]⟩,
    ⟨"_BundleFetcher", .implementation, [], [], ["__init__", "__call__", "read", "path", "read_executable_source", "_local_path", "_read_local", "read_viper_source", "read_plan_source", "read_external_executable", "read_external_executable_spec", "list_snapshot_files", "observe_snapshot", "metric_records"]⟩
  ], ["_canonical_json", "_source_key", "_host_source", "_entry", "_manifest_bytes", "_source_repository", "export", "_load_manifest", "verify", "verify_bundle"]⟩

private def m_execution___materialization : Module :=
  ⟨"execution/_materialization.py", [

  ], ["_write_materialized_file", "materialize_verified_artifact", "_bound_members", "resolve_inputs", "verify_captured_inputs", "retrieve_download_inputs", "capture_external_input", "bind_members", "_open_object", "bind_artifact"]⟩

private def m_execution___metric : Module :=
  ⟨"execution/_metric.py", [
    ⟨"MetricExecutionError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"MetricWorkerContext", .execution, ["BaseModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"repository_root", .context, (.name "Path"), none⟩,
      ⟨"run", .producer, (.name "RunPlan"), none⟩,
      ⟨"attempt_id", .producer, (.name "int"), (some "Field(ge=1)")⟩,
      ⟨"stage_id", .producer, (.name "StageId"), none⟩,
      ⟨"stage", .producer, (.name "StageApplication"), none⟩,
      ⟨"metric", .definition, (.name "MetricSpec"), none⟩,
      ⟨"purpose", .context, (.specialize "Literal" [(.name "'measurement'"), (.name "'verification'")]), none⟩,
      ⟨"member_names", .context, (.specialize "tuple" [(.specialize "tuple" [(.either (.name "RelPath") (.name "None")), (.name "...")]), (.name "...")]), none⟩,
      ⟨"targets", .context, (.specialize "tuple" [(.name "PublicationTarget"), (.name "...")]), (some "()")⟩,
      ⟨"dependencies", .arguments, (.specialize "tuple" [(.name "ResolvedMetricDependency"), (.name "...")]), none⟩,
      ⟨"result_path", .context, (.name "Path"), none⟩,
      ⟨"reader_store", .context, (.name "RelPath"), (some "'.viper/store'")⟩
    ], []⟩
  ], ["execute_metric_process", "_resolve_metric_dependencies", "run_after_stage_metrics"]⟩

private def m_execution___offload_worker : Module :=
  ⟨"execution/_offload_worker.py", [

  ], ["_owner_alive", "_recover", "_sources", "_publish_snapshot", "_throttle", "_retry_delay", "_publish_job", "_pending_backing", "_finalize", "_cleanup_published", "drain_once", "_check_regional", "regional_pass", "drain", "main"]⟩

private def m_execution___promotion : Module :=
  ⟨"execution/_promotion.py", [
    ⟨"CopyRequest", .application, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "2")]), (some "Field(default=2, description='Exact-copy request format.')")⟩,
      ⟨"repository_root", .arguments, (.name "AbsolutePath"), (some "Field(description='Workspace used to read the original run and source code.')")⟩,
      ⟨"inventory", .source, (.name "PromotionInventory"), (some "Field(description='Selected runs and required file identities.')")⟩,
      ⟨"hosts", .constraints, (.specialize "tuple" [(.name "ViperCloudRepository"), (.name "...")]), (some "Field(min_length=1, description='Cloud hosts receiving the additional graph.')")⟩,
      ⟨"destination", .storage, (.name "ViperCloudDestination"), (some "Field(description='Owner and workspace used inside each target host.')")⟩,
      ⟨"limits", .arguments, (.name "TransferLimits"), (some "Field(description='Disk and connection budgets for the copy process.')")⟩,
      ⟨"trusted_source_repositories", .arguments, (.specialize "frozenset" [(.name "str")]), (some "Field(default_factory=frozenset, description='Additional code repositories permitted during verification.')")⟩
    ], []⟩
  ], ["publish_exact_graph", "_copy_snapshot", "_register_verified_copy", "_copied_file", "promote_run_to_cloud"]⟩

private def m_execution___promotion_journal : Module :=
  ⟨"execution/_promotion_journal.py", [
    ⟨"_Progress", .implementation, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "Field(default=1, description='Progress file format.')")⟩,
      ⟨"operation_sha256", .behavior, (.name "SHA256"), (some "Field(description='Hash of the inventory, policy, and destination.')")⟩,
      ⟨"copies", .storage, (.specialize "dict" [(.name "str"), (.name "SnapshotCopy")]), (some "Field(default_factory=dict, description='Expected and completed copies, keyed by source snapshot.')")⟩,
      ⟨"versions", .behavior, (.specialize "dict" [(.name "SHA256"), (.specialize "dict" [(.name "RelPath"), (.name "NonEmptyStr")])]), (some "Field(default_factory=dict, description='Verified file versions keyed by completed snapshot copy digest')")⟩
    ], []⟩,
    ⟨"PublicationJournal", .implementation, [], [], ["__init__", "__enter__", "__exit__", "_save", "publish"]⟩
  ], []⟩

private def m_execution___promotion_transfer : Module :=
  ⟨"execution/_promotion_transfer.py", [
    ⟨"TransferSpace", .value, [], [], ["__init__", "check", "configure_cloud", "prepare_reader", "release"]⟩
  ], ["directory_bytes", "_directory_totals"]⟩

private def m_execution___promotion_worker : Module :=
  ⟨"execution/_promotion_worker.py", [

  ], ["publication_id", "copy_graphs", "main"]⟩

private def m_execution___publication : Module :=
  ⟨"execution/_publication.py", [

  ], ["publish_stage", "bind_evidence", "index_completed_run", "terminal_record", "persist_terminal_reference", "publish_attempt_files", "write_attempt_document", "publish_invocation_receipt", "publish_terminal_result"]⟩

private def m_execution___recovery : Module :=
  ⟨"execution/_recovery.py", [
    ⟨"AbandonedAttempt", .execution, [], [
      ⟨"attempt_id", .producer, (.name "int"), none⟩,
      ⟨"path", .storage, (.name "Path"), none⟩,
      ⟨"raw", .context, (.name "bytes"), none⟩,
      ⟨"entries", .context, (.specialize "tuple" [(.name "JournalEntry"), (.name "...")]), none⟩,
      ⟨"purpose", .context, (.name "AttemptPurpose"), none⟩,
      ⟨"plan", .definition, (.name "PlanFile"), none⟩,
      ⟨"attempt", .producer, (.either (.name "RunAttempt") (.name "None")), none⟩
    ], []⟩
  ], ["_allocation", "read_abandoned_attempts", "reconcile_abandoned_attempts", "_attempt_plan", "_existing_terminal", "_provisional_terminal", "finalize"]⟩

private def m_execution___resolution : Module :=
  ⟨"execution/_resolution.py", [

  ], ["resolve_env", "resolve_runner_env", "resolve_stage", "resolve_download_stage"]⟩

private def m_execution___restore : Module :=
  ⟨"execution/_restore.py", [
    ⟨"_PlannedFile", .value, ["BaseModel"], [
      ⟨"selector", .value, (.name "StageArtifactRef"), none⟩,
      ⟨"reference", .value, (.name "ResolvedFileRef"), none⟩,
      ⟨"destination", .storage, (.name "Path"), none⟩
    ], []⟩
  ], ["_successful_attempt", "_stage_artifacts", "_destination", "_plan_files", "_check_destination", "_restore_files", "restore"]⟩

private def m_execution___reuse : Module :=
  ⟨"execution/_reuse.py", [

  ], ["_remap_artifacts", "reuse_stage"]⟩

private def m_execution___stage : Module :=
  ⟨"execution/_stage.py", [
    ⟨"StageExecutionError", .failure, ["RuntimeError"], [], ["__init__"]⟩,
    ⟨"StageProcessInterrupted", .failure, ["RuntimeError"], [], ["__init__"]⟩,
    ⟨"StageWorkerContext", .execution, ["BaseModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"repository_root", .context, (.name "Path"), none⟩,
      ⟨"run_spec_path", .context, (.name "Path"), none⟩,
      ⟨"binding", .context, (.name "StageContextBinding"), none⟩,
      ⟨"implementation", .context, (.name "StageImplementationRef"), none⟩,
      ⟨"plan_identity", .context, (.name "_FileIdentity"), none⟩,
      ⟨"experiment_identity", .context, (.name "_FileIdentity"), none⟩,
      ⟨"result_path", .context, (.name "Path"), none⟩,
      ⟨"physical_inputs", .context, (.specialize "dict" [(.name "str"), (.name "RelPath")]), (some "Field(default_factory=dict)")⟩,
      ⟨"input_identities", .context, (.specialize "tuple" [(.name "ReuseInputIdentity"), (.name "...")]), (some "()")⟩,
      ⟨"result_streams", .context, (.specialize "dict" [(.name "str"), (.specialize "dict" [(.name "str"), (.specialize "tuple" [(.name "SHA256"), (.name "...")])])]), (some "Field(default_factory=dict)")⟩,
      ⟨"producer_inputs", .context, (.specialize "dict" [(.name "str"), (.specialize "tuple" [(.specialize "tuple" [(.name "ResolvedFileRef"), (.either (.name "ObservedPath") (.name "None"))]), (.name "...")])]), (some "Field(default_factory=dict)")⟩,
      ⟨"targets", .context, (.specialize "tuple" [(.name "PublicationTarget"), (.name "...")]), (some "()")⟩,
      ⟨"reader_store", .context, (.name "RelPath"), (some "'.viper/store'")⟩
    ], []⟩,
    ⟨"StageWorkerResult", .result, ["BaseModel"], [
      ⟨"execution_context", .fields, (.either (.name "ExecutionContext") (.name "None")), none⟩,
      ⟨"python_env", .fields, (.either (.name "PythonEnvSpec") (.name "None")), none⟩,
      ⟨"startup", .fields, (.either (.name "ProcessStartupReceipt") (.name "None")), none⟩,
      ⟨"invocation", .producer, (.name "StageInvocationReceipt"), none⟩,
      ⟨"error", .fields, (.either (.name "str") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"StageProcessResult", .result, [], [
      ⟨"command", .fields, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"artifacts", .fields, (.specialize "dict" [(.name "ArtifactName"), (.name "ResolvedArtifact")]), none⟩,
      ⟨"publication_sources", .fields, (.specialize "dict" [(.name "RelPath"), (.name "Path")]), none⟩,
      ⟨"execution_context", .fields, (.name "ExecutionContext"), none⟩,
      ⟨"python_env", .fields, (.name "PythonEnvSpec"), none⟩,
      ⟨"startup", .fields, (.name "ProcessStartupReceipt"), none⟩,
      ⟨"invocation", .producer, (.name "StageInvocationReceipt"), none⟩,
      ⟨"stdout", .fields, (.name "bytes"), none⟩,
      ⟨"stderr", .fields, (.name "bytes"), none⟩
    ], []⟩
  ], ["_stop_process_group", "_snapshot_file", "_resolve_artifact", "_resolved_output_paths", "_artifact_publication_sources", "execute_stage_process"]⟩

private def m_execution__errors : Module :=
  ⟨"execution/errors.py", [
    ⟨"RunError", .failure, ["RuntimeError"], [], ["__init__"]⟩,
    ⟨"RunAdmissionError", .failure, ["RunError"], [], ["__init__"]⟩,
    ⟨"RunPromotionError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"BenchmarkExecutionError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"RunExportError", .failure, ["RuntimeError"], [], []⟩
  ], []⟩

private def m_execution__results : Module :=
  ⟨"execution/results.py", [
    ⟨"RunRegistration", .evidence, [], [
      ⟨"operation_path", .evidence, (.name "Path"), none⟩,
      ⟨"sources", .evidence, (.specialize "tuple" [(.name "StageResultSnapshotRef"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"_RunOutputs", .view, ["Mapping[OutputName, Artifact]"], [
      ⟨"reference", .producer, (.name "RunFile"), none⟩,
      ⟨"root", .storage, (.name "Path"), none⟩,
      ⟨"trusted_source_repositories", .constraints, (.specialize "frozenset" [(.name "str")]), none⟩,
      ⟨"names", .selector, (.specialize "tuple" [(.name "OutputName"), (.name "...")]), none⟩
    ], ["_select", "__getitem__", "__iter__", "__len__"]⟩,
    ⟨"RunExecutionResult", .result, ["BaseModel"], [
      ⟨"record", .fields, (.name "RunResult"), (some "Field(description='Verified terminal record saved by the run.')")⟩,
      ⟨"reference", .fields, (.name "RunFile"), (some "Field(description='Immutable reference to the saved terminal record.')")⟩,
      ⟨"path", .storage, (.name "Path"), (some "Field(description='Local path of the terminal record.')")⟩,
      ⟨"journal_path", .fields, (.name "Path"), (some "Field(description='Local journal for the completed attempt.')")⟩,
      ⟨"latest_attempt", .fields, (.name "RunAttempt"), (some "Field(description='Latest attempt recorded by this terminal run.')")⟩,
      ⟨"publication_path", .fields, (.either (.name "Path") (.name "None")), (some "Field(default=None, description='Durable publication operation, when cloud storage is configured.')")⟩,
      ⟨"_run_id", .fields, (.either (.name "RunId") (.name "None")), (some "PrivateAttr(default=None)")⟩,
      ⟨"_outputs", .context, (.either (.name "_RunOutputs") (.name "None")), (some "PrivateAttr(default=None)")⟩
    ], ["outputs", "output", "run_id", "status", "completed_stage_ids", "failed_stage_id"]⟩,
    ⟨"RunBundleEntry", .representation, ["BaseModel"], [
      ⟨"path", .storage, (.name "RelPath"), none⟩,
      ⟨"bytes", .value, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"sha256", .source, (.name "SHA256"), none⟩,
      ⟨"source", .source, (.specialize "dict" [(.name "str"), (.name "Any")]), none⟩
    ], []⟩,
    ⟨"RunBundleSnapshot", .representation, ["BaseModel"], [
      ⟨"source_sha256", .source, (.name "SHA256"), none⟩,
      ⟨"members", .value, (.specialize "tuple" [(.name "RelPath"), (.name "...")]), (some "Field(min_length=1)")⟩
    ], ["validate_members"]⟩,
    ⟨"RunBundleManifest", .representation, ["BaseModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"root_run", .value, (.name "RelPath"), none⟩,
      ⟨"entries", .value, (.specialize "tuple" [(.name "RunBundleEntry"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"snapshots", .value, (.specialize "tuple" [(.name "RunBundleSnapshot"), (.name "...")]), (some "()")⟩
    ], ["validate_manifest"]⟩,
    ⟨"RunExportResult", .result, ["BaseModel"], [
      ⟨"bundle_path", .fields, (.name "Path"), none⟩,
      ⟨"manifest_sha256", .fields, (.name "SHA256"), none⟩,
      ⟨"file_count", .fields, (.name "int"), (some "Field(ge=1)")⟩,
      ⟨"total_bytes", .fields, (.name "int"), (some "Field(ge=0)")⟩
    ], ["manifest_path"]⟩,
    ⟨"ConfirmationRunResult", .result, ["BaseModel"], [
      ⟨"attempt", .producer, (.name "RunAttempt"), (some "Field(description='Completed benchmark confirmation attempt.')")⟩,
      ⟨"attempt_reference", .fields, (.name "AttemptFile"), (some "Field(description='Immutable reference to the confirmation attempt.')")⟩,
      ⟨"attempt_path", .fields, (.name "Path"), (some "Field(description='Local path of the confirmation attempt.')")⟩,
      ⟨"journal_path", .fields, (.name "Path"), (some "Field(description='Journal of confirmation state changes.')")⟩
    ], []⟩,
    ⟨"BenchmarkExecutionResult", .result, ["BaseModel"], [
      ⟨"record", .fields, (.name "BenchmarkResult"), (some "Field(description='Verified benchmark comparison record.')")⟩,
      ⟨"reference", .fields, (.name "BenchmarkFile"), (some "Field(description='Immutable reference to the benchmark record.')")⟩,
      ⟨"path", .storage, (.name "Path"), (some "Field(description='Local path of the benchmark record.')")⟩,
      ⟨"publication_path", .fields, (.either (.name "Path") (.name "None")), (some "Field(default=None, description='Durable publication operation, when cloud storage is configured.')")⟩
    ], ["status"]⟩,
    ⟨"ExperimentRunFailure", .failure, ["BaseModel"], [
      ⟨"code", .value, (.name "ExperimentRunFailureCode"), (some "Field(description='Category of the run failure.')")⟩,
      ⟨"message", .value, (.name "str"), (some "Field(min_length=1, description='Explanation of the run failure.')")⟩
    ], []⟩,
    ⟨"ExperimentRunResult", .result, ["BaseModel"], [
      ⟨"variant_id", .fields, (.name "VariantId"), (some "Field(description='Variant selected by this batch entry.')")⟩,
      ⟨"replicate_id", .fields, (.name "ReplicateId"), (some "Field(description='Replicate selected by this entry.')")⟩,
      ⟨"run_id", .producer, (.name "RunId"), (some "Field(description='Identity assigned to the selected run.')")⟩,
      ⟨"run_spec_path", .fields, (.name "Path"), (some "Field(description='Frozen plan supplied for this entry.')")⟩,
      ⟨"status", .fields, (.name "ExperimentRunStatus"), (some "Field(description='Execution outcome of this entry.')")⟩,
      ⟨"result", .fields, (.either (.name "RunExecutionResult") (.name "None")), (some "Field(default=None, description='Verified run returned when execution succeeded.')")⟩,
      ⟨"failure", .fields, (.either (.name "ExperimentRunFailure") (.name "None")), (some "Field(default=None, description='Failure details when execution failed.')")⟩,
      ⟨"skip_reason", .fields, (.either (.name "str") (.name "None")), (some "Field(default=None, min_length=1, description='Reason this entry was left unexecuted.')")⟩
    ], ["validate_status"]⟩,
    ⟨"ExperimentExecutionResult", .result, ["BaseModel"], [
      ⟨"runs", .fields, (.specialize "tuple" [(.name "ExperimentRunResult"), (.name "...")]), (some "Field(min_length=1, description='Per-run outcomes in the original input order.')")⟩,
      ⟨"publication_path", .fields, (.either (.name "Path") (.name "None")), (some "Field(default=None, description='Durable publication operation, when cloud storage is configured.')")⟩
    ], []⟩
  ], []⟩

private def m_experiments : Module :=
  ⟨"experiments.py", [
    ⟨"FactorSpec", .definition, ["ProtocolModel"], [
      ⟨"factor_id", .definition, (.name "FactorId"), none⟩,
      ⟨"levels", .definition, (.specialize "tuple" [(.name "LevelId"), (.name "...")]), (some "Field(min_length=2)")⟩
    ], ["validate_unique_levels"]⟩,
    ⟨"ExperimentSpec", .definition, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "2")]), (some "2")⟩,
      ⟨"experiment_id", .definition, (.name "ExperimentId"), none⟩,
      ⟨"factors", .definition, (.specialize "tuple" [(.name "FactorSpec"), (.name "...")]), none⟩,
      ⟨"variant_ids", .definition, (.specialize "tuple" [(.name "VariantId"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"replicates", .definition, (.specialize "tuple" [(.specialize "tuple" [(.name "ReplicateId"), (.name "RNGSeed")]), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"metrics", .definition, (.specialize "tuple" [(.name "MetricSpec"), (.name "...")]), none⟩
    ], ["validate_common_invariants"]⟩,
    ⟨"VariantSpec", .definition, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "3")]), (some "3")⟩,
      ⟨"experiment_id", .definition, (.name "ExperimentId"), none⟩,
      ⟨"variant_id", .definition, (.name "VariantId"), none⟩,
      ⟨"levels", .definition, (.specialize "dict" [(.name "FactorId"), (.name "LevelId")]), none⟩,
      ⟨"config_digests", .definition, (.specialize "dict" [(.name "StageId"), (.name "SHA256")]), (some "Field(description='Expected computation kind and config digest per named stage.')")⟩
    ], []⟩
  ], ["stage_config_sha256"]⟩

private def m_gcs : Module :=
  ⟨"gcs.py", [
    ⟨"_DigestWriter", .implementation, [], [], ["__init__", "write"]⟩,
    ⟨"GcsProvider", .implementation, ["ViperCloudProvider"], [], ["__init__", "for_identity", "configure_transfer", "_emit_progress", "_run_parallel", "_revision_prefix", "_file_key", "_manifest_key", "write_discovery", "read_discovery", "iter_discovery", "_check_source", "_upload_exact", "_matches", "_verified_generation", "_generation_proof", "_load_manifest", "publish_revision", "_member", "_event", "fetch", "fetch_to_path", "_download", "_download_python_to_path", "_download_sliced_to_path", "read_manifest", "delete", "file_version", "verify_reusable_file", "verify_file"]⟩
  ], ["attached_session"]⟩

private def m_http : Module :=
  ⟨"http.py", [
    ⟨"HttpOrigin", .value, ["ProtocolModel"], [
      ⟨"scheme", .value, (.specialize "Literal" [(.name "'http'"), (.name "'https'")]), none⟩,
      ⟨"host", .value, (.name "NonEmptyStr"), none⟩,
      ⟨"port", .value, (.name "int"), (some "Field(ge=1, le=65535)")⟩
    ], ["validate_normalized_host"]⟩,
    ⟨"EnvSecretRef", .locator, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'env'")]), (some "'env'")⟩,
      ⟨"variable", .storage, (.name "NonEmptyStr"), none⟩,
      ⟨"header", .storage, (.name "HttpHeaderName"), none⟩,
      ⟨"prefix", .storage, (.name "str"), (some "''")⟩,
      ⟨"authorized_origins", .storage, (.specialize "frozenset" [(.name "HttpOrigin")]), (some "Field(min_length=1)")⟩
    ], ["validate_variable_name"]⟩,
    ⟨"HttpRequestSpec", .definition, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'http'")]), (some "'http'")⟩,
      ⟨"method", .definition, (.specialize "Literal" [(.name "'GET'")]), (some "'GET'")⟩,
      ⟨"url", .storage, (.name "HttpUrl"), none⟩,
      ⟨"headers", .definition, (.specialize "dict" [(.name "HttpHeaderName"), (.name "NonEmptyStr")]), (some "Field(default_factory=dict)")⟩,
      ⟨"version", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"expected_body_sha256", .definition, (.either (.name "SHA256") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩,
      ⟨"expected_body_bytes", .definition, (.either (.name "int") (.name "None")), (some "Field(default=None, ge=0, exclude_if=lambda value: value is None)")⟩,
      ⟨"credentials", .definition, (.either (.name "EnvSecretRef") (.name "None")), (some "None")⟩
    ], ["validate_public_headers_and_credential_origin"]⟩,
    ⟨"HttpRetrievalPolicy", .policy, ["ProtocolModel"], [
      ⟨"allowed_schemes", .constraints, (.specialize "frozenset" [(.specialize "Literal" [(.name "'http'"), (.name "'https'")])]), (some "Field(min_length=1)")⟩,
      ⟨"allowed_hosts", .constraints, (.specialize "frozenset" [(.name "NonEmptyStr")]), (some "Field(min_length=1)")⟩,
      ⟨"allowed_ports", .constraints, (.specialize "frozenset" [(.specialize "Annotated" [(.name "int"), (.name "Field(ge=1, le=65535)")])]), (some "Field(min_length=1)")⟩,
      ⟨"accepted_statuses", .constraints, (.specialize "frozenset" [(.specialize "Annotated" [(.name "int"), (.name "Field(ge=100, le=599)")])]), (some "frozenset({200})")⟩,
      ⟨"max_redirects", .constraints, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"max_body_bytes", .constraints, (.name "int"), (some "Field(gt=0)")⟩,
      ⟨"timeout_seconds", .constraints, (.name "float"), (some "Field(gt=0, allow_inf_nan=False)")⟩,
      ⟨"request_scope", .constraints, (.specialize "Literal" [(.name "'transfer'"), (.name "'probe'")]), (some "Field(default='transfer', exclude_if=lambda value: value == 'transfer', description='Scope of origin, redirect and status rules (transfer or probe).')")⟩,
      ⟨"allow_https_cross_origin_redirects", .constraints, (.name "bool"), (some "Field(default=False, exclude_if=lambda value: not value)")⟩,
      ⟨"inactivity_timeout_seconds", .constraints, (.either (.name "int") (.name "None")), (some "Field(default=None, ge=1, le=600, exclude_if=lambda value: value is None)")⟩
    ], ["validate_normalized_hosts"]⟩,
    ⟨"ExternalExecutableSpec", .definition, ["ProtocolModel"], [
      ⟨"executable_id", .definition, (.name "HumanId"), none⟩,
      ⟨"command", .definition, (.name "NonEmptyStr"), none⟩,
      ⟨"sha256", .source, (.name "SHA256"), none⟩,
      ⟨"bytes", .definition, (.name "int"), (some "Field(gt=0)")⟩
    ], []⟩,
    ⟨"BuiltinHttpImplementationSpec", .definition, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'builtin'")]), (some "'builtin'")⟩,
      ⟨"id", .definition, (.specialize "Literal" [(.name "'httpx'"), (.name "'aria2'")]), (some "'httpx'")⟩,
      ⟨"executables", .definition, (.specialize "tuple" [(.name "ExternalExecutableSpec"), (.name "...")]), (some "Field(default=(), exclude_if=lambda value: not value)")⟩
    ], ["validate_executables"]⟩,
    ⟨"WorkspaceHttpImplementationSpec", .definition, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'workspace'")]), (some "'workspace'")⟩,
      ⟨"id", .definition, (.name "HumanId"), none⟩,
      ⟨"implementation", .definition, (.name "CallableRef"), none⟩,
      ⟨"config_type", .definition, (.name "ConfigTypeRef"), none⟩,
      ⟨"config", .arguments, (.name "HttpConfig"), none⟩,
      ⟨"executables", .definition, (.specialize "tuple" [(.name "ExternalExecutableSpec"), (.name "...")]), (some "()")⟩
    ], ["validate_unique_executables"]⟩,
    ⟨"ObservedHttpResponse", .observation, ["ProtocolModel"], [
      ⟨"response_url", .fields, (.name "HttpUrl"), none⟩,
      ⟨"status", .fields, (.name "int"), (some "Field(ge=100, le=599)")⟩,
      ⟨"response_headers", .fields, (.specialize "dict" [(.name "HttpHeaderName"), (.name "str")]), none⟩
    ], ["validate_persisted_headers"]⟩,
    ⟨"ResolvedHttpImplementation", .value, ["ProtocolModel"], [
      ⟨"spec", .definition, (.name "HttpImplementationSpec"), none⟩,
      ⟨"executable_paths", .value, (.specialize "tuple" [(.name "Path"), (.name "...")]), (some "()")⟩
    ], ["validate_executable_resolution"]⟩,
    ⟨"ResolvedHttpRetrieval", .value, ["ProtocolModel"], [
      ⟨"input_name", .value, (.name "InputName"), none⟩,
      ⟨"request", .arguments, (.name "HttpRequestSpec"), none⟩,
      ⟨"http", .value, (.name "ResolvedHttpImplementation"), none⟩,
      ⟨"response", .value, (.name "ObservedHttpResponse"), none⟩,
      ⟨"body", .value, (.name "SnapshotFileRef"), none⟩,
      ⟨"started_at", .producer, (.name "AwareDatetime"), none⟩,
      ⟨"completed_at", .producer, (.name "AwareDatetime"), none⟩
    ], ["validate_timing_and_content"]⟩,
    ⟨"HttpRetrievalError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"HttpContext", .execution, [], [
      ⟨"request", .arguments, (.name "HttpRequestSpec"), none⟩,
      ⟨"credential", .context, (.either (.name "str") (.name "None")), (some "field(repr=False)")⟩,
      ⟨"workspace", .storage, (.name "Path"), none⟩,
      ⟨"destination", .storage, (.name "Path"), none⟩,
      ⟨"policy", .constraints, (.name "HttpRetrievalPolicy"), none⟩,
      ⟨"config", .arguments, (.name "HttpConfigT"), none⟩,
      ⟨"executables", .context, (.specialize "Mapping" [(.name "HumanId"), (.name "Path")]), none⟩
    ], []⟩,
    ⟨"HttpResult", .result, [], [
      ⟨"body", .fields, (.name "Path"), none⟩,
      ⟨"response", .fields, (.name "ObservedHttpResponse"), none⟩
    ], []⟩,
    ⟨"CustomHttpDraft", .definition, ["BaseModel"], [
      ⟨"implementation", .definition, (.specialize "Callable" [(.name "[HttpContext[HttpConfigT]]"), (.name "HttpResult")]), none⟩,
      ⟨"config", .arguments, (.name "HttpConfigT"), none⟩,
      ⟨"executables", .definition, (.specialize "tuple" [(.name "ExternalExecutableSpec"), (.name "...")]), (some "()")⟩
    ], []⟩,
    ⟨"HttpDefinition", .definition, [], [
      ⟨"id", .definition, (.name "HumanId"), none⟩,
      ⟨"config_type", .definition, (.specialize "type" [(.name "HttpConfigT")]), none⟩,
      ⟨"executables", .definition, (.specialize "tuple" [(.name "ExternalExecutableSpec"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"HttpCallable", .implementation, ["Protocol"], [], ["__call__"]⟩,
    ⟨"_BorrowedTransport", .implementation, ["httpx.BaseTransport"], [], ["__init__", "handle_request"]⟩
  ], ["http_origin", "http", "_verify_implementation_bytes", "_load_workspace_http", "validate_transport_policy", "validate_request_policy", "_resolve_credential", "_observe_executable", "observe_aria2", "_resolve_executable", "resolve_http", "_credential_headers", "_remaining", "_open_response", "_observed_response", "_httpx_request", "_read_summaries", "_run_aria2", "_aria2_probe", "_aria2_request", "invoke_http", "_invoke_http"]⟩

private def m_huggingface : Module :=
  ⟨"huggingface.py", [
    ⟨"HuggingFaceProvider", .implementation, ["ViperCloudProvider"], [], ["__init__", "configure_fetch", "configure_offload", "configure_transfer", "_api_repo_type", "preflight", "publish_revision", "publication_head", "_head", "_read_discovery_at", "write_discovery", "read_discovery", "iter_discovery", "recover_publication", "_download", "_member", "fetch", "file_version", "verify_file", "_chunks", "_transfer", "fetch_to_path", "read_manifest"]⟩
  ], ["configure_hub_network", "_configure_transfer_network", "_retry_after", "_hub_failure", "_translate_rate_limits", "_hub_call", "_stream_hub_file", "_serialized"]⟩

private def m_ids : Module :=
  ⟨"ids.py", [

  ], []⟩

private def m_inputs : Module :=
  ⟨"inputs.py", [
    ⟨"ExternalInputRef", .locator, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'external'")]), (some "'external'")⟩,
      ⟨"source", .source, (.name "RelPath"), none⟩,
      ⟨"data_role", .storage, (.name "DataRole"), none⟩
    ], []⟩,
    ⟨"ResolvedExternalInputRef", .locator, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'external'")]), (some "'external'")⟩,
      ⟨"source", .source, (.name "RelPath"), none⟩,
      ⟨"file", .storage, (.name "SnapshotFileRef"), none⟩,
      ⟨"data_role", .storage, (.name "DataRole"), none⟩
    ], []⟩,
    ⟨"StoredInputRef", .locator, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'stored'")]), (some "'stored'")⟩,
      ⟨"pointer", .storage, (.name "PointerFile"), none⟩,
      ⟨"path", .storage, (.name "RelPath"), none⟩,
      ⟨"data_role", .storage, (.name "DataRole"), none⟩,
      ⟨"materialization", .storage, (.specialize "Literal" [(.name "'attempt_workspace'")]), (some "'attempt_workspace'")⟩
    ], ["validate_materialization_path"]⟩,
    ⟨"ResolvedProducerInputRef", .reference, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'producer'")]), (some "'producer'")⟩,
      ⟨"producer", .producer, (.name "StageResultRef"), none⟩,
      ⟨"name", .selector, (.name "OutputName"), none⟩,
      ⟨"pointer", .source, (.either (.name "PointerFile") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"VerifiedDownloadSource", .evidence, ["ProtocolModel"], [
      ⟨"run_id", .producer, (.name "RunId"), (some "Field(description='Run that executed the root download stage.')")⟩,
      ⟨"attempt_id", .producer, (.name "int"), (some "Field(ge=1, description='Attempt that executed the root download stage.')")⟩,
      ⟨"stage_id", .producer, (.name "StageId"), (some "Field(description='Download stage that produced the bytes.')")⟩,
      ⟨"stage_receipt", .evidence, (.name "StageResultRef"), (some "Field(description='Exact immutable resolved-stage receipt for the Download root.')")⟩,
      ⟨"input_name", .evidence, (.name "InputName"), (some "Field(description='Named HTTP request and same-named download output.')")⟩,
      ⟨"request", .arguments, (.name "HttpRequestSpec"), (some "Field(description='Frozen HTTP request whose promised body was verified.')")⟩,
      ⟨"body", .evidence, (.name "SnapshotFileRef"), (some "Field(description='Immutable body reference retained by the Download receipt.')")⟩
    ], ["validate_stage_receipt"]⟩,
    ⟨"DownloadSourceNode", .provenance, ["ProtocolModel"], [
      ⟨"node_id", .evidence, (.name "str"), (some "Field(min_length=1, description='Canonical identity of the visited input, output, or receipt.')")⟩,
      ⟨"kind", .context, (.specialize "Literal" [(.name "'stage_input'"), (.name "'stage_output'"), (.name "'pointer'"), (.name "'reuse'")]), (some "Field(description='Protocol role of the visited record.')")⟩
    ], []⟩,
    ⟨"DownloadSourceEdge", .provenance, ["ProtocolModel"], [
      ⟨"source", .source, (.name "str"), (some "Field(min_length=1, description='Canonical identity of the consuming-side record.')")⟩,
      ⟨"target", .evidence, (.name "str"), (some "Field(min_length=1, description='Canonical identity of the source-side record.')")⟩,
      ⟨"relation", .evidence, (.specialize "Literal" [(.name "'future'"), (.name "'stored'"), (.name "'selects'"), (.name "'produced_from'"), (.name "'reuse'")]), (some "Field(description='Relationship followed from source to target.')")⟩
    ], []⟩,
    ⟨"DownloadSourceClosureReceipt", .provenance, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "Field(default=1, description='Schema used to decode this source-closure receipt.')")⟩,
      ⟨"roots", .evidence, (.specialize "dict" [(.name "InputName"), (.specialize "tuple" [(.name "VerifiedDownloadSource"), (.name "...")])]), (some "Field(min_length=1, description='Verified terminal Download roots grouped by consumer input.')")⟩,
      ⟨"nodes", .evidence, (.specialize "tuple" [(.name "DownloadSourceNode"), (.name "...")]), (some "Field(min_length=1, description='Every provenance record visited by the closure walk.')")⟩,
      ⟨"edges", .evidence, (.specialize "tuple" [(.name "DownloadSourceEdge"), (.name "...")]), (some "Field(min_length=1, description='Every provenance relationship followed by the closure walk.')")⟩
    ], ["validate_roots"]⟩
  ], ["validate_stored_input_path"]⟩

private def m_inspection : Module :=
  ⟨"inspection.py", [
    ⟨"InspectionError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"Change", .view, ["BaseModel"], [
      ⟨"path", .storage, (.name "str"), none⟩,
      ⟨"kind", .context, (.specialize "Literal" [(.name "'added'"), (.name "'removed'"), (.name "'changed'")]), none⟩,
      ⟨"left", .fields, (.name "Any"), (some "None")⟩,
      ⟨"right", .fields, (.name "Any"), (some "None")⟩
    ], []⟩,
    ⟨"Comparison", .view, ["BaseModel"], [
      ⟨"left_run_id", .fields, (.name "RunId"), none⟩,
      ⟨"right_run_id", .fields, (.name "RunId"), none⟩,
      ⟨"changes", .fields, (.specialize "tuple" [(.name "Change"), (.name "...")]), none⟩
    ], ["identical"]⟩,
    ⟨"AttemptJournalStatus", .view, ["BaseModel"], [
      ⟨"path", .storage, (.name "Path"), none⟩,
      ⟨"entry_count", .fields, (.name "int"), none⟩,
      ⟨"state", .fields, (.either (.name "AttemptState") (.name "None")), none⟩,
      ⟨"event", .fields, (.either (.name "str") (.name "None")), none⟩,
      ⟨"recorded_at", .fields, (.either (.name "datetime") (.name "None")), none⟩,
      ⟨"details", .fields, (.specialize "dict" [(.name "str"), (.name "Any")]), none⟩
    ], ["next_states", "terminal"]⟩,
    ⟨"LineageNode", .provenance, ["BaseModel"], [
      ⟨"node_id", .evidence, (.name "str"), none⟩,
      ⟨"kind", .context, (.specialize "Literal" [(.name "'stage'"), (.name "'input'"), (.name "'artifact'"), (.name "'metric_result'"), (.name "'promoted_selection'"), (.name "'source_run'")]), none⟩,
      ⟨"data_role", .evidence, (.either (.name "str") (.name "None")), (some "None")⟩,
      ⟨"path", .storage, (.either (.name "str") (.name "None")), (some "None")⟩,
      ⟨"reuse_key_sha256", .evidence, (.either (.name "SHA256") (.name "None")), (some "None")⟩,
      ⟨"metric_id", .definition, (.either (.name "MetricId") (.name "None")), (some "None")⟩,
      ⟨"citation", .source, (.either (.name "ArtifactRef") (.name "None")), (some "None")⟩,
      ⟨"implementation", .fields, (.either (.name "CallableRef") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩
    ], []⟩,
    ⟨"LineageEdge", .provenance, ["BaseModel"], [
      ⟨"source", .source, (.name "str"), none⟩,
      ⟨"target", .evidence, (.name "str"), none⟩,
      ⟨"relation", .evidence, (.specialize "Literal" [(.name "'produces'"), (.name "'selects'"), (.name "'consumes'"), (.name "'reuses'")]), none⟩,
      ⟨"field", .selector, (.either (.name "str") (.name "None")), (some "None")⟩,
      ⟨"argument", .arguments, (.either (.name "str") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"RunLineage", .provenance, ["BaseModel"], [
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"nodes", .evidence, (.specialize "tuple" [(.name "LineageNode"), (.name "...")]), none⟩,
      ⟨"edges", .evidence, (.specialize "tuple" [(.name "LineageEdge"), (.name "...")]), none⟩
    ], []⟩
  ], ["_load_plan", "_flatten", "_compare_leaves", "plan_diff", "attempt_status", "_verified_run_document", "compare_runs", "lineage"]⟩

private def m_journal : Module :=
  ⟨"journal.py", [
    ⟨"JournalEntry", .observation, ["BaseModel"], [
      ⟨"sequence", .fields, (.name "int"), (some "Field(ge=1)")⟩,
      ⟨"state", .fields, (.name "AttemptState"), none⟩,
      ⟨"recorded_at", .fields, (.name "datetime"), none⟩,
      ⟨"event", .fields, (.name "str"), (some "Field(min_length=1)")⟩,
      ⟨"details", .fields, (.specialize "dict" [(.name "str"), (.name "Any")]), (some "Field(default_factory=dict)")⟩
    ], []⟩,
    ⟨"DurableJournal", .implementation, [], [], ["__init__", "read", "append", "latest"]⟩
  ], ["parse_journal_bytes"]⟩

private def m_journals : Module :=
  ⟨"journals.py", [
    ⟨"JournalSettings", .policy, ["ProtocolModel"], [
      ⟨"enabled", .constraints, (.name "bool"), (some "Field(default=True, description='Publish journals after saved runs.')")⟩,
      ⟨"authored_by", .constraints, (.name "NonEmptyStr"), (some "Field(default='workspace journal', description='Attribution without an Author field; not a reviewer identity.')")⟩,
      ⟨"timeout_seconds", .constraints, (.name "float"), (some "Field(default=_DEFAULT_ENCODER_TIMEOUT_SECONDS, gt=0, description='Encoder subprocess limit, including the first model download.')")⟩
    ], []⟩,
    ⟨"JournalPassage", .view, ["ProtocolModel"], [
      ⟨"text", .fields, (.name "NonEmptyStr"), (some "Field(description='Exact UTF-8 passage, preserving whitespace and line endings.')")⟩,
      ⟨"byte_start", .fields, (.name "int"), (some "Field(ge=0, description='Inclusive source byte offset.')")⟩,
      ⟨"section", .fields, (.name "NonEmptyStr"), (some "Field(description='Nearest Markdown heading outside code fences.')")⟩,
      ⟨"fields", .fields, (.specialize "dict" [(.name "str"), (.name "str")]), (some "Field(default_factory=dict, description='Author-written hypothesis, controls, and other scientific labels.')")⟩
    ], ["byte_end", "kind"]⟩,
    ⟨"JournalPublicationResult", .result, ["BaseModel"], [
      ⟨"source", .source, (.either (.name "ResolvedFileRef") (.name "None")), (some "Field(default=None, description='Immutable original Markdown revision, when present.')")⟩,
      ⟨"assertions", .fields, (.specialize "tuple" [(.name "ResolvedFileRef"), (.name "...")]), (some "Field(default=(), description='Published exact-source assertions, all initially proposed.')")⟩,
      ⟨"vectors", .fields, (.specialize "tuple" [(.name "ResolvedFileRef"), (.name "...")]), (some "Field(default=(), description='Vectors produced for the corresponding assertions in order.')")⟩,
      ⟨"skipped", .fields, (.name "bool"), (some "Field(default=False, description='Publication was disabled or no journal file was present.')")⟩
    ], []⟩,
    ⟨"JournalEncodingResult", .result, ["ProtocolModel"], [
      ⟨"encoder", .fields, (.name "JournalEncoderSpec"), (some "Field(description='Pinned model, preprocessing, file hashes, and library versions.')")⟩,
      ⟨"values", .fields, (.specialize "tuple" [(.specialize "tuple" [(.name "float"), (.name "...")]), (.name "...")]), (some "Field(description='Normalized vectors in the exact input passage order.')")⟩,
      ⟨"encodings", .fields, (.specialize "tuple" [(.name "JournalEncoding"), (.name "...")]), (some "Field(description='Input digests and token counts in the same passage order.')")⟩
    ], []⟩
  ], ["load_journal_settings", "_fence_state", "parse_journal", "_has_methods", "validate_journal_document", "encode_journal", "publish_completed_journal", "publish_run_journal", "capture_completed_journal"]⟩

private def m_keys : Module :=
  ⟨"keys.py", [

  ], []⟩

private def m_knowledge : Module :=
  ⟨"knowledge.py", [
    ⟨"DiagnosticSignature", .signature, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "2")]), (some "2")⟩,
      ⟨"run", .producer, (.name "RunFile"), none⟩,
      ⟨"stage_id", .producer, (.name "StageId"), none⟩,
      ⟨"components", .constraints, (.specialize "tuple" [(.name "ArtifactRef"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"created_at", .constraints, (.name "AwareDatetime"), none⟩
    ], ["metric_ids", "validate_components"]⟩,
    ⟨"JournalEvidence", .view, ["ProtocolModel"], [
      ⟨"kind", .context, (.name "JournalEvidenceKind"), none⟩,
      ⟨"reference", .fields, (.name "ResolvedFileRef"), none⟩,
      ⟨"citation", .source, (.either (.name "ArtifactRef") (.name "None")), (some "Field(default=None, exclude_if=lambda x: x is None)")⟩
    ], ["require_occurrence"]⟩,
    ⟨"JournalSource", .view, ["ProtocolModel"], [
      ⟨"document", .fields, (.name "ResolvedFileRef"), (some "Field(description='Retained original UTF-8 Markdown revision.')")⟩,
      ⟨"byte_start", .fields, (.name "int"), (some "Field(ge=0, description='Inclusive byte offset of the exact passage.')")⟩,
      ⟨"byte_end", .fields, (.name "int"), (some "Field(gt=0, description='Exclusive byte offset of the exact passage.')")⟩,
      ⟨"text_sha256", .fields, (.name "SHA256"), (some "Field(description=\"Digest of the passage's UTF-8 bytes without normalization.\")")⟩,
      ⟨"section", .fields, (.name "NonEmptyStr"), (some "Field(description='Author-written Markdown section containing the passage.')")⟩,
      ⟨"fields", .fields, (.specialize "dict" [(.name "str"), (.name "str")]), (some "Field(default_factory=dict, description='Author-written label:value fields, never inferred conclusions.')")⟩
    ], ["validate_span"]⟩,
    ⟨"JournalAssertion", .view, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"assertion_id", .fields, (.name "AssertionId"), none⟩,
      ⟨"kind", .context, (.specialize "Literal" [(.name "'observation'"), (.name "'hypothesis'"), (.name "'decision'"), (.name "'exclusion'"), (.name "'note'")]), none⟩,
      ⟨"text", .fields, (.name "NonEmptyStr"), none⟩,
      ⟨"evidence", .evidence, (.specialize "tuple" [(.name "JournalEvidence"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"status", .fields, (.specialize "Literal" [(.name "'proposed'"), (.name "'reviewed'"), (.name "'rejected'")]), none⟩,
      ⟨"authored_by", .fields, (.name "NonEmptyStr"), none⟩,
      ⟨"created_at", .fields, (.name "AwareDatetime"), none⟩,
      ⟨"reviewed_by", .fields, (.either (.name "NonEmptyStr") (.name "None")), (some "None")⟩,
      ⟨"reviewed_at", .fields, (.either (.name "AwareDatetime") (.name "None")), (some "None")⟩,
      ⟨"source", .source, (.either (.name "JournalSource") (.name "None")), (some "Field(default=None, description='Exact Markdown source; absent for manually authored assertions.')")⟩
    ], ["validate_source_text", "validate_review"]⟩,
    ⟨"DiagnosticVectorView", .view, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'diagnostic'")]), (some "'diagnostic'")⟩,
      ⟨"view_id", .fields, (.name "VectorViewId"), none⟩,
      ⟨"version", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"metric_ids", .fields, (.specialize "tuple" [(.name "MetricId"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"dimensions", .fields, (.name "int"), (some "Field(ge=1)")⟩,
      ⟨"distance", .fields, (.specialize "Literal" [(.name "'cosine'")]), (some "'cosine'")⟩
    ], ["validate_metrics"]⟩,
    ⟨"JournalEncoderSpec", .definition, ["ProtocolModel"], [
      ⟨"model_id", .definition, (.specialize "Literal" [(.name "'Qwen/Qwen3-Embedding-0.6B'")]), (some "Field(default='Qwen/Qwen3-Embedding-0.6B', description='Selected learned document encoder on Hugging Face.')")⟩,
      ⟨"revision", .definition, (.specialize "Literal" [(.name "'97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3'")]), (some "Field(default='97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3', description='Immutable Hub commit used to download model and tokenizer.')")⟩,
      ⟨"pooling", .definition, (.specialize "Literal" [(.name "'last_token'")]), (some "Field(default='last_token', description=\"Select the final token's hidden state.\")")⟩,
      ⟨"normalization", .definition, (.specialize "Literal" [(.name "'l2'")]), (some "Field(default='l2', description='Normalize the pooled vector to unit Euclidean length.')")⟩,
      ⟨"prompt", .definition, (.specialize "Literal" [(.name "''")]), (some "Field(default='', description='No instruction is prepended to journal passages.')")⟩,
      ⟨"truncation", .definition, (.specialize "Literal" [(.name "False")]), (some "Field(default=False, description='Reject overlong passages instead of silently dropping text.')")⟩,
      ⟨"max_tokens", .definition, (.specialize "Literal" [(.name "8192")]), (some "Field(default=8192, description='Maximum tokens accepted for one untruncated passage.')")⟩,
      ⟨"dimensions", .definition, (.specialize "Literal" [(.name "1024")]), (some "Field(default=1024, description='Width of each learned journal vector.')")⟩,
      ⟨"device", .definition, (.specialize "Literal" [(.name "'cpu'")]), (some "Field(default='cpu', description='Encoding device, isolated from experiment hardware.')")⟩,
      ⟨"dtype", .definition, (.specialize "Literal" [(.name "'float32'")]), (some "Field(default='float32', description='Model and pooled-vector numerical precision.')")⟩,
      ⟨"attention", .definition, (.specialize "Literal" [(.name "'eager'")]), (some "Field(default='eager', description='Attention implementation used for repeatable encoding.')")⟩,
      ⟨"threads", .definition, (.specialize "Literal" [(.name "1")]), (some "Field(default=1, description='Intra-op and inter-op CPU thread counts in the encoder process.')")⟩,
      ⟨"transformers_version", .definition, (.name "NonEmptyStr"), (some "Field(description='Observed Transformers distribution version.')")⟩,
      ⟨"torch_version", .definition, (.name "NonEmptyStr"), (some "Field(description='Observed PyTorch distribution version.')")⟩,
      ⟨"python_version", .definition, (.name "NonEmptyStr"), (some "Field(description='Observed Python version in the encoder process.')")⟩,
      ⟨"platform", .definition, (.name "NonEmptyStr"), (some "Field(description='Observed operating-system and hardware platform.')")⟩,
      ⟨"tokenizers_version", .definition, (.name "NonEmptyStr"), (some "Field(description='Observed native tokenizer distribution version.')")⟩,
      ⟨"safetensors_version", .definition, (.name "NonEmptyStr"), (some "Field(description='Observed model-file loader distribution version.')")⟩,
      ⟨"files", .storage, (.specialize "tuple" [(.name "SnapshotFileRef"), (.name "...")]), (some "Field(min_length=1, description='Sorted byte identities of model and tokenizer snapshot files.')")⟩
    ], ["validate_files"]⟩,
    ⟨"JournalEncoding", .view, ["ProtocolModel"], [
      ⟨"text_sha256", .fields, (.name "SHA256"), (some "Field(description='Digest of the exact UTF-8 input passed to the tokenizer.')")⟩,
      ⟨"encoder_sha256", .fields, (.name "SHA256"), (some "Field(description='Digest of the pinned encoder, loaded files, and numerical runtime.')")⟩,
      ⟨"token_count", .fields, (.name "int"), (some "Field(ge=1, le=8192, description='Observed input token count; no truncation is permitted.')")⟩
    ], []⟩,
    ⟨"JournalVectorView", .view, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'journal'")]), (some "'journal'")⟩,
      ⟨"view_id", .fields, (.name "VectorViewId"), none⟩,
      ⟨"version", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"embedder", .fields, (.either (.name "PointerFile") (.name "JournalEncoderSpec")), (some "Field(description='Immutable embedder artifact or pinned learned-encoder settings.')")⟩,
      ⟨"dimensions", .fields, (.name "int"), (some "Field(ge=1)")⟩,
      ⟨"distance", .fields, (.specialize "Literal" [(.name "'cosine'")]), (some "'cosine'")⟩
    ], []⟩,
    ⟨"KnowledgeVector", .view, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"view", .fields, (.name "VectorViewSpec"), none⟩,
      ⟨"source", .source, (.name "ResolvedFileRef"), none⟩,
      ⟨"values", .fields, (.specialize "tuple" [(.name "float"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"created_at", .fields, (.name "AwareDatetime"), none⟩,
      ⟨"encoding", .context, (.either (.name "JournalEncoding") (.name "None")), (some "Field(default=None, description='Exact-input invocation identity for a learned journal vector.')")⟩
    ], ["validate_values"]⟩,
    ⟨"KnowledgeRecordEnvelope", .representation, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"record_kind", .value, (.name "KnowledgeRecordKind"), none⟩,
      ⟨"value", .value, (.name "KnowledgeRecord"), none⟩
    ], ["validate_kind"]⟩,
    ⟨"KnowledgeManifest", .view, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"record", .fields, (.name "ResolvedFileRef"), none⟩,
      ⟨"previous", .fields, (.either (.name "ResolvedFileRef") (.name "None")), (some "None")⟩,
      ⟨"published_at", .fields, (.name "AwareDatetime"), none⟩
    ], []⟩,
    ⟨"KnowledgePublicationResult", .result, ["BaseModel"], [
      ⟨"record", .fields, (.name "ResolvedFileRef"), none⟩,
      ⟨"manifest", .fields, (.name "ResolvedFileRef"), none⟩
    ], []⟩,
    ⟨"DiagnosticQuery", .application, ["BaseModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'diagnostics'")]), (some "'diagnostics'")⟩,
      ⟨"runs", .arguments, (.specialize "tuple" [(.name "RunFile"), (.name "...")]), (some "()")⟩,
      ⟨"stage_ids", .arguments, (.specialize "tuple" [(.name "StageId"), (.name "...")]), (some "()")⟩,
      ⟨"metric_ids", .arguments, (.specialize "tuple" [(.name "MetricId"), (.name "...")]), (some "()")⟩,
      ⟨"limit", .arguments, (.name "int"), (some "Field(default=50, ge=1, le=500)")⟩,
      ⟨"cursor", .arguments, (.either (.name "str") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"AssertionQuery", .application, ["BaseModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'assertions'")]), (some "'assertions'")⟩,
      ⟨"kinds", .arguments, (.specialize "tuple" [(.specialize "Literal" [(.name "'observation'"), (.name "'hypothesis'"), (.name "'decision'"), (.name "'exclusion'"), (.name "'note'")]), (.name "...")]), (some "()")⟩,
      ⟨"statuses", .arguments, (.specialize "tuple" [(.specialize "Literal" [(.name "'proposed'"), (.name "'reviewed'"), (.name "'rejected'")]), (.name "...")]), (some "()")⟩,
      ⟨"evidence_kinds", .arguments, (.specialize "tuple" [(.name "JournalEvidenceKind"), (.name "...")]), (some "()")⟩,
      ⟨"limit", .arguments, (.name "int"), (some "Field(default=50, ge=1, le=500)")⟩,
      ⟨"cursor", .arguments, (.either (.name "str") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"SimilarityQuery", .application, ["BaseModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'similar'")]), (some "'similar'")⟩,
      ⟨"view_id", .arguments, (.name "VectorViewId"), none⟩,
      ⟨"view_version", .arguments, (.name "NonEmptyStr"), none⟩,
      ⟨"values", .arguments, (.specialize "tuple" [(.name "float"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"metric_ids", .arguments, (.specialize "tuple" [(.name "MetricId"), (.name "...")]), (some "()")⟩,
      ⟨"assertion_statuses", .arguments, (.specialize "tuple" [(.specialize "Literal" [(.name "'proposed'"), (.name "'reviewed'"), (.name "'rejected'")]), (.name "...")]), (some "()")⟩,
      ⟨"limit", .arguments, (.name "int"), (some "Field(default=20, ge=1, le=500)")⟩
    ], ["validate_values"]⟩,
    ⟨"CatalogKnowledgeRecord", .view, ["BaseModel"], [
      ⟨"reference", .fields, (.name "ResolvedFileRef"), none⟩,
      ⟨"record", .fields, (.name "KnowledgeRecordEnvelope"), none⟩
    ], []⟩,
    ⟨"SimilarityMatch", .view, ["BaseModel"], [
      ⟨"source", .source, (.name "CatalogKnowledgeRecord"), none⟩,
      ⟨"vector", .fields, (.name "ResolvedFileRef"), none⟩,
      ⟨"distance", .fields, (.name "float"), (some "Field(ge=0.0, allow_inf_nan=False)")⟩
    ], []⟩,
    ⟨"KnowledgeStore", .implementation, [], [], ["__init__", "_previous", "publish"]⟩
  ], ["knowledge"]⟩

private def m_markdown_math : Module :=
  ⟨"markdown_math.py", [

  ], ["_validate_tex_structure", "_mask_literal_code", "_validate_inline_emphasis", "validate_markdown_math", "main"]⟩

private def m_mcp : Module :=
  ⟨"mcp.py", [
    ⟨"MCPAdapter", .implementation, [], [], ["__init__", "list_tools", "call_tool"]⟩
  ], ["_operations", "tool_registry", "_workspace_path", "_check_references", "_bind_request", "call_tool", "build_server", "_run_stdio", "serve_stdio", "main"]⟩

private def m_methods : Module :=
  ⟨"methods.py", [

  ], []⟩

private def m_metrics : Module :=
  ⟨"metrics.py", [
    ⟨"FloatComparator", .verification, ["ProtocolModel"], [
      ⟨"mode", .evidence, (.specialize "Literal" [(.name "'exact'"), (.name "'absolute'"), (.name "'relative'")]), (some "'exact'")⟩,
      ⟨"tolerance", .constraints, (.name "float"), (some "Field(default=0.0, ge=0, allow_inf_nan=False)")⟩
    ], ["validate_tolerance"]⟩,
    ⟨"MetricDependency", .signature, ["ProtocolModel"], [
      ⟨"source", .source, (.specialize "Literal" [(.name "'input'"), (.name "'artifact'")]), none⟩,
      ⟨"name", .constraints, (.name "HumanId"), none⟩,
      ⟨"data_role", .constraints, (.name "DataRole"), (some "Field(description='Data role that the selected input or artifact must have.')")⟩
    ], []⟩,
    ⟨"MetricSpec", .definition, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "2")]), (some "2")⟩,
      ⟨"signature", .definition, (.name "Signature"), none⟩,
      ⟨"metric_id", .definition, (.name "MetricId"), none⟩,
      ⟨"implementation", .definition, (.name "CallableRef"), none⟩,
      ⟨"config_type", .definition, (.name "ConfigTypeRef"), none⟩,
      ⟨"config", .arguments, (.name "MetricConfig"), none⟩,
      ⟨"mode", .definition, (.name "MetricMode"), none⟩,
      ⟨"dependencies", .arguments, (.specialize "tuple" [(.name "MetricDependency"), (.name "...")]), (some "()")⟩,
      ⟨"comparator", .constraints, (.either (.name "FloatComparator") (.name "None")), (some "None")⟩
    ], ["validate_lifecycle"]⟩,
    ⟨"ResolvedMetricDependency", .evidence, ["ProtocolModel"], [
      ⟨"dependency", .evidence, (.name "MetricDependency"), none⟩,
      ⟨"files", .storage, (.specialize "tuple" [(.name "ResolvedFileRef"), (.name "...")]), (some "Field(min_length=1)")⟩
    ], []⟩,
    ⟨"_StageRecording", .evidence, ["ProtocolModel"], [
      ⟨"metric_id", .definition, (.name "MetricId"), none⟩,
      ⟨"ref", .source, (.name "ArtifactRef"), none⟩,
      ⟨"observation", .evidence, (.name "Observation"), none⟩,
      ⟨"position", .selector, (.name "int"), (some "Field(strict=True, ge=0)")⟩,
      ⟨"named", .definition, (.name "bool"), (some "Field(strict=True)")⟩
    ], []⟩,
    ⟨"MetricError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"_MetricInputs", .execution, [], [
      ⟨"config", .arguments, (.name "MetricConfigT"), none⟩,
      ⟨"inputs", .arguments, (.specialize "Mapping" [(.name "str"), (.name "InputValue")]), (some "field(default_factory=dict)")⟩,
      ⟨"artifacts", .fields, (.specialize "Mapping" [(.name "str"), (.name "InputValue")]), (some "field(default_factory=dict)")⟩
    ], ["__post_init__"]⟩,
    ⟨"MetricDefinition", .definition, [], [
      ⟨"metric_id", .definition, (.name "MetricId"), none⟩,
      ⟨"mode", .definition, (.name "MetricMode"), none⟩,
      ⟨"joint", .definition, (.either (.name "JointRule") (.name "None")), none⟩,
      ⟨"specification", .definition, (.either (.either (.either (.name "BooleanRates") (.name "RationalSpec")) (.name "_methods.Computation")) (.name "None")), (some "None")⟩,
      ⟨"requires", .constraints, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.specialize "Callable" [(.name "..."), (.name "Any")]), (.name "str")]), (.name "...")]), (some "()")⟩,
      ⟨"same_result", .constraints, (.specialize "tuple" [(.name "str"), (.name "...")]), (some "()")⟩
    ], []⟩,
    ⟨"StatefulMetric", .implementation, ["ABC"], [], ["__init__", "update", "compute"]⟩,
    ⟨"MetricHandle", .implementation, [], [], ["__init__", "update", "log", "evaluate", "_publish_native"]⟩,
    ⟨"MeasurementSink", .implementation, [], [], ["__init__", "append", "stamp", "coordinates", "append_result", "_write"]⟩,
    ⟨"MetricDraft", .definition, ["BaseModel"], [
      ⟨"implementation", .definition, (.name "DecoratedMetric"), none⟩,
      ⟨"config", .arguments, (.name "MetricConfigT"), none⟩,
      ⟨"dependencies", .arguments, (.specialize "tuple" [(.name "MetricDependency"), (.name "...")]), (some "()")⟩,
      ⟨"comparator", .constraints, (.either (.name "FloatComparator") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"MetricObjectiveDraft", .definition, ["BaseModel"], [
      ⟨"metric", .definition, (.specialize "MetricDraft" [(.name "Any")]), none⟩,
      ⟨"direction", .definition, (.name "ObjectiveDirection"), none⟩
    ], []⟩,
    ⟨"MetricCriterionDraft", .definition, ["BaseModel"], [
      ⟨"metric", .definition, (.specialize "MetricDraft" [(.name "Any")]), none⟩,
      ⟨"comparison", .definition, (.specialize "Literal" [(.name "'ge'"), (.name "'le'")]), none⟩,
      ⟨"threshold", .definition, (.name "float"), (some "Field(allow_inf_nan=False)")⟩
    ], []⟩,
    ⟨"MetricObjectiveSpec", .definition, ["ProtocolModel"], [
      ⟨"metric_id", .definition, (.name "MetricId"), none⟩,
      ⟨"direction", .definition, (.name "ObjectiveDirection"), none⟩
    ], []⟩
  ], ["_validate_metric_lifecycle", "validate_dependencies", "_finite", "stage_recording", "recorded_id", "recorded_value", "recorded_observation", "check_recording", "metric", "metric", "metric", "_declare", "load_metric_object", "_load_metric_source", "load_metric", "metric_definition", "_constructor_kind", "_proof_binding", "_compile_specification", "verify_metric_projects", "freeze_signature", "validate_assignments", "validate_metric_definition", "_stage_declaration", "_validated_metric", "validate_metric_definitions", "_load_declaration", "_with_config", "bind_stage_metric", "bind_stage_metrics", "_bind_validated_metric", "compare_metric_values", "recording_coordinates", "measure", "is_recomputed_metric", "min", "max", "invoke_metric", "compile", "compile_many", "evaluate", "load", "audit", "select_rows"]⟩

private def m_ontology : Module :=
  ⟨"ontology.py", [
    ⟨"PublicationError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"Records", .implementation, [], [], ["__init__", "transaction", "retain", "restore_document", "restore_binding", "validate_restored", "lookup", "_register", "attach", "link_check", "checks", "_owner", "resolve", "read", "_validate_call", "publish", "begin_call", "issue", "start", "_validate", "complete", "seal", "_archive", "_seal"]⟩
  ], ["_digest", "_encode", "_decode", "reference", "_check", "_unique", "_layout", "_shape", "project", "recover"]⟩

private def m_outputs : Module :=
  ⟨"outputs.py", [
    ⟨"EntitySpec", .signature, ["ProtocolModel"], [
      ⟨"profile", .constraints, (.specialize "Literal" [(.name "'control-fit/v1'")]), none⟩,
      ⟨"bank_type", .constraints, (.name "Symbol"), none⟩,
      ⟨"value_type", .constraints, (.name "Symbol"), none⟩,
      ⟨"key_field", .constraints, (.name "Symbol"), none⟩,
      ⟨"shared_field", .constraints, (.name "Symbol"), none⟩,
      ⟨"row_field", .constraints, (.name "Symbol"), none⟩,
      ⟨"dependencies", .arguments, (.specialize "tuple" [(.name "SnapshotFileRef"), (.name "...")]), (some "()")⟩
    ], ["validate_fields"]⟩,
    ⟨"OutputDraft", .signature, ["BaseModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'file'"), (.name "'bundle'")]), (some "'file'")⟩,
      ⟨"path", .storage, (.name "RelPath"), none⟩,
      ⟨"loader", .constraints, (.either (.name "_Loader") (.name "None")), (some "None")⟩,
      ⟨"data_role", .constraints, (.name "DataRole"), none⟩,
      ⟨"entity", .constraints, (.either (.name "EntitySpec") (.name "None")), (some "Field(default=None, exclude_if=lambda x: x is None)")⟩
    ], ["validate_loader"]⟩,
    ⟨"OutputSpec", .signature, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'file'"), (.name "'bundle'")]), (some "'file'")⟩,
      ⟨"path", .storage, (.name "RelPath"), (some "Field(description='Declared output path; StageContext supplies its local write path.')")⟩,
      ⟨"relative_path", .constraints, (.name "RelPath"), (some "Field(description='Output path chosen by the stage author before run namespacing.')")⟩,
      ⟨"loader", .constraints, (.either (.name "CallableRef") (.name "None")), none⟩,
      ⟨"data_role", .constraints, (.name "DataRole"), none⟩,
      ⟨"entity", .constraints, (.either (.name "EntitySpec") (.name "None")), (some "Field(default=None, exclude_if=lambda x: x is None)")⟩
    ], ["validate_storage_path"]⟩
  ], ["output", "run_output_path"]⟩

private def m_preflight : Module :=
  ⟨"preflight.py", [
    ⟨"PreflightCheck", .verification, ["BaseModel"], [
      ⟨"code", .evidence, (.name "PreflightCheckCode"), none⟩,
      ⟨"status", .evidence, (.name "PreflightStatus"), none⟩,
      ⟨"target", .evidence, (.name "str"), none⟩,
      ⟨"message", .evidence, (.name "str"), none⟩
    ], []⟩,
    ⟨"PreflightReport", .view, ["BaseModel"], [
      ⟨"run_id", .producer, (.either (.name "str") (.name "None")), none⟩,
      ⟨"checks", .fields, (.specialize "tuple" [(.name "PreflightCheck"), (.name "...")]), none⟩
    ], ["ready"]⟩
  ], ["_check", "preflight_plan"]⟩

private def m_publication : Module :=
  ⟨"publication.py", [
    ⟨"MetricCitation", .reference, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'metric'")]), (some "'metric'")⟩,
      ⟨"metric_id", .selector, (.name "MetricId"), none⟩,
      ⟨"reference", .evidence, (.name "o.ArtifactRef"), none⟩,
      ⟨"definition", .definition, (.name "o.Definition"), none⟩,
      ⟨"year", .context, (.name "int"), (some "Field(strict=True, ge=1)")⟩
    ], ["check_identity", "key", "verify", "bibtex", "bibitem"]⟩,
    ⟨"ResultCitation", .reference, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'result'")]), (some "'result'")⟩,
      ⟨"metric_id", .selector, (.name "MetricId"), none⟩,
      ⟨"field", .selector, (.name "NonEmptyStr"), none⟩,
      ⟨"reference", .evidence, (.name "o.ArtifactRef"), none⟩,
      ⟨"value", .value, (.name "float"), (some "Field(strict=True, allow_inf_nan=False)")⟩,
      ⟨"definition", .definition, (.name "o.ArtifactRef"), none⟩,
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"source_commit", .source, (.name "GitCommit"), none⟩,
      ⟨"year", .context, (.name "int"), (some "Field(strict=True, ge=1)")⟩,
      ⟨"evidence_status", .evidence, (.specialize "Literal" [(.name "'recorded'"), (.name "'certified'"), (.name "'benchmark'")]), none⟩
    ], ["check_numeric", "check_selection", "key", "definition_key", "verify", "bibtex", "bibitem"]⟩,
    ⟨"_Claim", .view, [], [
      ⟨"plan", .definition, (.either (.either (.name "RatePlan") (.name "RationalPlan")) (.name "RegisteredPlan")), none⟩,
      ⟨"scope", .evidence, (.name "o.Data"), none⟩,
      ⟨"result", .source, (.name "Result"), none⟩,
      ⟨"verification", .evidence, (.name "str"), none⟩,
      ⟨"origin_checker", .evidence, (.name "str"), none⟩,
      ⟨"rows", .fields, (.specialize "tuple" [(.specialize "tuple" [(.name "str"), (.either (.name "Fraction") (.name "str"))]), (.name "...")]), none⟩
    ], []⟩,
    ⟨"Paper", .implementation, [], [], ["__init__", "cite", "bind", "_format", "_render", "compile_citations", "build", "verify"]⟩
  ], ["_bib_text", "_citation_key", "_bib_digest", "_bibtex", "_citation_value", "_citation_fields", "citations", "_load_citations", "_named_citation_refs", "_validate_citation_name", "_named_citations", "_compile_citations", "_claim", "_origin", "_replay", "_title", "_method", "_figure", "figure", "table", "method", "document", "_document", "_record_replay", "verify_result", "verify"]⟩

private def m_randomness : Module :=
  ⟨"randomness.py", [
    ⟨"PythonRNGState", .value, ["ProtocolModel"], [
      ⟨"version", .context, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"internal_state", .value, (.specialize "tuple" [(.name "int"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"gaussian_cache", .value, (.either (.name "float") (.name "None")), none⟩
    ], ["validate_restorable"]⟩,
    ⟨"PCG64GeneratorState", .value, ["ProtocolModel"], [
      ⟨"state", .value, (.name "UInt128"), none⟩,
      ⟨"inc", .value, (.name "UInt128"), none⟩,
      ⟨"has_uint32", .value, (.specialize "Literal" [(.name "0"), (.name "1")]), none⟩,
      ⟨"uinteger", .value, (.name "UInt32"), none⟩
    ], []⟩,
    ⟨"LegacyNumPyRNGState", .value, ["ProtocolModel"], [
      ⟨"keys", .value, (.specialize "tuple" [(.name "UInt32"), (.name "...")]), (some "Field(min_length=624, max_length=624)")⟩,
      ⟨"position", .value, (.name "int"), (some "Field(ge=0, le=624)")⟩,
      ⟨"has_gaussian", .value, (.specialize "Literal" [(.name "0"), (.name "1")]), none⟩,
      ⟨"cached_gaussian", .value, (.name "float"), (some "Field(allow_inf_nan=False)")⟩
    ], []⟩,
    ⟨"JaxKeyState", .value, ["ProtocolModel"], [
      ⟨"implementation", .value, (.name "JaxPRNGImplementation"), none⟩,
      ⟨"words", .value, (.specialize "tuple" [(.name "UInt32"), (.name "...")]), none⟩
    ], ["validate_word_count"]⟩,
    ⟨"MainProcessRNGState", .value, ["ProtocolModel"], [
      ⟨"python", .value, (.name "PythonRNGState"), none⟩,
      ⟨"numpy_generators", .value, (.specialize "dict" [(.name "HumanId"), (.name "PCG64GeneratorState")]), none⟩,
      ⟨"numpy_legacy", .value, (.either (.name "LegacyNumPyRNGState") (.name "None")), none⟩,
      ⟨"torch_cpu", .value, (.either (.name "bytes") (.name "None")), (some "Field(default=None, min_length=1, exclude_if=lambda value: value is None)")⟩,
      ⟨"torch_cuda", .value, (.specialize "tuple" [(.name "bytes"), (.name "...")]), none⟩,
      ⟨"jax_keys", .value, (.specialize "dict" [(.name "HumanId"), (.name "JaxKeyState")]), (some "Field(default_factory=dict, exclude_if=lambda value: not value)")⟩
    ], ["validate_torch_state"]⟩
  ], ["initialize_jax_keys", "capture_jax_key", "restore_jax_key", "capture_pcg64_generator", "restore_pcg64_generator", "capture_legacy_numpy_state", "restore_legacy_numpy_state", "capture_main_process_rng", "restore_main_process_rng"]⟩

private def m_references : Module :=
  ⟨"references.py", [
    ⟨"GitSource", .locator, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'git'")]), (some "'git'")⟩,
      ⟨"repository", .storage, (.name "HttpUrl"), none⟩,
      ⟨"commit", .storage, (.name "GitCommit"), none⟩
    ], ["normalize_ssh_repository"]⟩,
    ⟨"GitFileRef", .locator, ["GitSource"], [
      ⟨"path", .storage, (.name "RelPath"), none⟩
    ], []⟩,
    ⟨"LocalStageResultSnapshotRef", .locator, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'local'")]), (some "Field(default='local', description='Select the repository-local storage backend.')")⟩,
      ⟨"workspace", .storage, (.name "AbsolutePath"), (some "Field(description='Absolute workspace directory beneath which store is located.')")⟩,
      ⟨"store", .storage, (.name "RelPath"), (some "Field(default='.viper/store', description='Store directory relative to workspace.')")⟩,
      ⟨"commit", .storage, (.name "SHA256"), (some "Field(description='Snapshot ID derived from file paths, sizes and hashes.')")⟩
    ], []⟩,
    ⟨"HuggingFaceStageResultSnapshotRef", .locator, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'huggingface'")]), (some "Field(default='huggingface', description='Select the Hugging Face storage backend.')")⟩,
      ⟨"repository", .storage, (.name "NonEmptyStr"), (some "Field(description='Hub repository ID as owner/name.')")⟩,
      ⟨"commit", .storage, (.name "GitCommit"), (some "Field(description='Exact Git commit containing the saved file collection.')")⟩,
      ⟨"repo_type", .storage, (.specialize "Literal" [(.name "'model'"), (.name "'dataset'"), (.name "'space'")]), (some "Field(description='Hub repository category used with repository to locate the files.')")⟩
    ], []⟩,
    ⟨"GcsStageResultSnapshotRef", .locator, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'gcs'")]), (some "Field(default='gcs', description='Select the Google Cloud Storage backend.')")⟩,
      ⟨"bucket", .storage, (.name "NonEmptyStr"), (some "Field(description='GCS bucket containing the collection.')")⟩,
      ⟨"prefix", .storage, (.name "RelPath"), (some "Field(default='viper', description='Object-key prefix preceding owner/workspace.')")⟩,
      ⟨"owner", .producer, (.name "HumanId"), (some "Field(description='Owner namespace beneath prefix.')")⟩,
      ⟨"workspace", .storage, (.name "HumanId"), (some "Field(description='Logical workspace name beneath owner.')")⟩,
      ⟨"revision", .storage, (.name "SHA256"), (some "Field(description='Content-derived revision beneath owner/workspace.')")⟩
    ], []⟩,
    ⟨"StoredFile", .locator, ["ProtocolModel"], [
      ⟨"snapshot", .storage, (.name "Snapshot"), none⟩,
      ⟨"path", .selector, (.name "RelPath"), none⟩
    ], []⟩,
    ⟨"_FileIdentity", .representation, ["ProtocolModel"], [
      ⟨"sha256", .source, (.name "SHA256"), (some "Field(description='SHA-256 digest of the file bytes.')")⟩,
      ⟨"bytes", .value, (.name "int"), (some "Field(ge=0, description='Number of bytes in the file.')")⟩
    ], ["_from_bytes"]⟩,
    ⟨"CallableRef", .reference, ["ProtocolModel"], [
      ⟨"path", .storage, (.name "PythonPath"), none⟩,
      ⟨"symbol", .source, (.name "Symbol"), none⟩,
      ⟨"sha256", .source, (.name "SHA256"), none⟩,
      ⟨"bytes", .source, (.name "int"), (some "Field(gt=0)")⟩
    ], []⟩,
    ⟨"ResolvedFileRef", .locator, ["_FileIdentity", "Generic[_Address]"], [
      ⟨"stored_at", .storage, (.name "_Address"), none⟩
    ], ["snapshot_member"]⟩,
    ⟨"SnapshotFileRef", .locator, ["_FileIdentity"], [
      ⟨"path", .storage, (.name "RelPath"), (some "Field(description='File path within the snapshot.')")⟩
    ], []⟩,
    ⟨"StageResultRef", .reference, ["ProtocolModel"], [
      ⟨"stage_id", .producer, (.name "StageId"), none⟩,
      ⟨"snapshot", .source, (.name "StageResultSnapshotRef"), none⟩,
      ⟨"resolved_spec", .source, (.name "SnapshotFileRef"), none⟩
    ], []⟩,
    ⟨"Document", .locator, ["ResolvedFileRef[StorageRef]"], [
      ⟨"kind", .context, (.name "Role"), none⟩
    ], ["from_file", "at", "bind_role", "check_path"]⟩
  ], ["git_repository_identity", "same_git_repository", "_validate_pointer_path", "output_pointer_path", "is_local_file", "is_cloud_file", "is_gcs_file", "is_huggingface_file", "mismatch", "storage_file", "snapshot_for", "snapshot_for", "snapshot_for", "snapshot_location", "snapshot_location", "snapshot_location", "resolve_snapshot_file_ref"]⟩

private def m_repository : Module :=
  ⟨"repository.py", [
    ⟨"InitError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"InitConflict", .failure, ["InitError"], [], []⟩,
    ⟨"RepositorySettings", .policy, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "2")]), (some "Field(description='Version of the workspace-marker schema.')")⟩
    ], []⟩,
    ⟨"RootError", .failure, ["ValueError"], [], []⟩,
    ⟨"PathError", .failure, ["RootError"], [], []⟩
  ], ["find_root", "_require_git_work_tree", "resolve_root", "resolve_execution_path", "read_source", "require_source_history", "read_local_git_source", "read_local_git_sources", "resolve_path", "validate_package_name", "workspace_package_name", "workspace_files", "_workspace_additions", "_install_workspace_files", "init_workspace"]⟩

private def m_restoration : Module :=
  ⟨"restoration.py", [
    ⟨"RestoredFile", .value, ["ProtocolModel"], [
      ⟨"path", .storage, (.name "Path"), (some "Field(description='Final path of the verified file.')")⟩,
      ⟨"status", .value, (.specialize "Literal" [(.name "'restored'"), (.name "'already_present'")]), (some "Field(description='Whether VIPER wrote the file or found matching bytes.')")⟩
    ], []⟩,
    ⟨"RestoredArtifact", .value, ["ProtocolModel"], [
      ⟨"selector", .value, (.name "StageArtifactRef"), (some "Field(description='Stage artifact selected by the caller.')")⟩,
      ⟨"files", .storage, (.specialize "tuple" [(.name "RestoredFile"), (.name "...")]), (some "Field(min_length=1, description='Verified files belonging to the selected artifact.')")⟩
    ], []⟩,
    ⟨"RestoreResult", .result, ["ProtocolModel"], [
      ⟨"run", .producer, (.name "RunFile"), (some "Field(description='Immutable terminal run followed during restore.')")⟩,
      ⟨"artifacts", .fields, (.specialize "tuple" [(.name "RestoredArtifact"), (.name "...")]), (some "Field(min_length=1, description='Artifacts restored from the successful attempt.')")⟩
    ], []⟩
  ], ["validate_viper_cloud_run_uri"]⟩

private def m_resume : Module :=
  ⟨"resume.py", [
    ⟨"DataLoaderConfiguration", .value, ["ProtocolModel"], [
      ⟨"workers", .value, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"prefetch_factor", .value, (.either (.name "int") (.name "None")), (some "Field(default=None, ge=1)")⟩,
      ⟨"persistent_workers", .value, (.name "bool"), (some "False")⟩,
      ⟨"in_order", .value, (.specialize "Literal" [(.name "True")]), (some "True")⟩
    ], ["validate_worker_configuration"]⟩,
    ⟨"DataLoaderResumeState", .value, ["ProtocolModel"], [
      ⟨"configuration", .value, (.name "DataLoaderConfiguration"), none⟩,
      ⟨"state_dict", .value, (.specialize "dict" [(.name "str"), (.name "object")]), (some "Field(min_length=1)")⟩
    ], []⟩,
    ⟨"ResumeState", .value, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"optimizer_state", .value, (.specialize "dict" [(.name "str"), (.name "object")]), (some "Field(min_length=1)")⟩,
      ⟨"main_process_rng", .value, (.name "MainProcessRNGState"), none⟩,
      ⟨"dataloader", .value, (.either (.name "DataLoaderResumeState") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩,
      ⟨"data_state", .value, (.either (.specialize "dict" [(.name "str"), (.name "object")]) (.name "None")), (some "Field(default=None, min_length=1, exclude_if=lambda value: value is None)")⟩
    ], ["validate_resume_state"]⟩
  ], ["dataloader_configuration", "capture_resume_state", "restore_resume_state", "save_resume_state", "load_resume_state", "resume_state_load_context"]⟩

private def m_retention : Module :=
  ⟨"retention.py", [
    ⟨"RunFileEvictionError", .failure, ["RuntimeError"], [], []⟩
  ], ["_completed", "_backed", "_permitted", "_remove_copy", "_staged_members", "_staging_proof", "validate_staging", "_cleanup_staging", "cleanup_operation", "set_artifact_retention", "set_artifact_policy"]⟩

private def m_reuse : Module :=
  ⟨"reuse.py", [
    ⟨"ReuseFileIdentity", .representation, ["_FileIdentity"], [
      ⟨"relative_path", .value, (.either (.name "RelPath") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"ReuseInputIdentity", .value, ["ProtocolModel"], [
      ⟨"input_name", .value, (.name "InputName"), none⟩,
      ⟨"data_role", .value, (.name "DataRole"), none⟩,
      ⟨"files", .storage, (.specialize "tuple" [(.name "ReuseFileIdentity"), (.name "...")]), (some "Field(min_length=1)")⟩
    ], ["validate_members"]⟩,
    ⟨"StageReuseKey", .value, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "6")]), (some "6")⟩,
      ⟨"stage_id", .producer, (.name "StageId"), none⟩,
      ⟨"stage_sha256", .value, (.name "SHA256"), none⟩,
      ⟨"inputs", .arguments, (.specialize "tuple" [(.name "ReuseInputIdentity"), (.name "...")]), none⟩,
      ⟨"seed", .value, (.name "RNGSeed"), none⟩,
      ⟨"env_sha256", .value, (.name "SHA256"), none⟩,
      ⟨"reproducibility_sha256", .value, (.name "SHA256"), none⟩,
      ⟨"metric_sha256s", .value, (.specialize "tuple" [(.name "SHA256"), (.name "...")]), none⟩
    ], []⟩,
    ⟨"ReusedStageFile", .locator, ["ProtocolModel"], [
      ⟨"artifact_name", .selector, (.name "ArtifactName"), none⟩,
      ⟨"source", .source, (.name "SnapshotFileRef"), none⟩,
      ⟨"target", .storage, (.name "SnapshotFileRef"), none⟩
    ], ["validate_identity"]⟩,
    ⟨"ReusedMetricEvidence", .provenance, ["ProtocolModel"], [
      ⟨"metric_id", .definition, (.name "MetricId"), none⟩,
      ⟨"measurement", .evidence, (.name "ResolvedFileRef"), none⟩,
      ⟨"verification", .evidence, (.either (.name "ResolvedFileRef") (.name "None")), (some "None")⟩
    ], []⟩,
    ⟨"StageReuseReceipt", .provenance, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"key", .selector, (.name "StageReuseKey"), none⟩,
      ⟨"source_run", .evidence, (.name "RunFile"), none⟩,
      ⟨"source_attempt", .evidence, (.name "AttemptFile"), none⟩,
      ⟨"source_stage", .evidence, (.name "StageResultRef"), none⟩,
      ⟨"files", .storage, (.specialize "tuple" [(.name "ReusedStageFile"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"metrics", .evidence, (.specialize "tuple" [(.name "ReusedMetricEvidence"), (.name "...")]), none⟩,
      ⟨"completed_at", .producer, (.name "AwareDatetime"), none⟩
    ], []⟩,
    ⟨"ExecutedStageCompletion", .execution, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'executed'")]), (some "'executed'")⟩,
      ⟨"source", .source, (.specialize "ResolvedFileRef" [(.name "GitFileRef")]), none⟩,
      ⟨"env", .context, (.name "ResolvedEnv"), none⟩,
      ⟨"execution_context", .context, (.name "ExecutionContext"), none⟩,
      ⟨"startup", .context, (.name "ProcessStartupReceipt"), none⟩,
      ⟨"invocation", .producer, (.name "InvocationFile"), none⟩,
      ⟨"command", .context, (.specialize "tuple" [(.name "str"), (.name "...")]), (some "Field(min_length=1)")⟩
    ], []⟩,
    ⟨"ReusedStageCompletion", .provenance, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'reused'")]), (some "'reused'")⟩,
      ⟨"receipt", .evidence, (.name "ReuseFile"), none⟩,
      ⟨"lockfile", .evidence, (.specialize "ResolvedFileRef" [(.name "GitFileRef")]), none⟩
    ], []⟩,
    ⟨"StageReuseCandidate", .provenance, ["ProtocolModel"], [
      ⟨"key", .selector, (.name "StageReuseKey"), none⟩,
      ⟨"source_run", .evidence, (.name "RunFile"), none⟩,
      ⟨"source_attempt", .evidence, (.name "AttemptFile"), none⟩,
      ⟨"attempt_id", .producer, (.name "int"), (some "Field(ge=1)")⟩,
      ⟨"source_stage", .evidence, (.name "StageResultRef"), none⟩,
      ⟨"completed_at", .producer, (.name "AwareDatetime"), none⟩
    ], []⟩
  ], ["reuse_digest", "input_identity", "artifact_input_identity", "member_input_identity", "bound_computation_sha256", "stage_reuse_key_sha256"]⟩

private def m_roles : Module :=
  ⟨"roles.py", [
    ⟨"DataRole", .value, ["StrEnum"], [], []⟩
  ], []⟩

private def m_runs : Module :=
  ⟨"runs.py", [
    ⟨"AttemptFailure", .failure, ["ProtocolModel"], [
      ⟨"code", .value, (.name "AttemptFailureCode"), none⟩,
      ⟨"stage_id", .producer, (.either (.name "StageId") (.name "None")), none⟩,
      ⟨"message", .value, (.name "NonEmptyStr"), none⟩,
      ⟨"occurred_at", .value, (.name "AwareDatetime"), none⟩
    ], []⟩,
    ⟨"RunAttempt", .execution, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "2")]), (some "2")⟩,
      ⟨"attempt_id", .producer, (.name "int"), (some "Field(ge=1)")⟩,
      ⟨"purpose", .context, (.name "AttemptPurpose"), none⟩,
      ⟨"status", .context, (.name "AttemptStatus"), none⟩,
      ⟨"started_at", .producer, (.name "AwareDatetime"), none⟩,
      ⟨"completed_at", .producer, (.name "AwareDatetime"), none⟩,
      ⟨"resolved_stages", .context, (.specialize "tuple" [(.name "StageResultRef"), (.name "...")]), none⟩,
      ⟨"invocations", .context, (.specialize "tuple" [(.name "InvocationFile"), (.name "...")]), none⟩,
      ⟨"journal", .context, (.name "JournalFile"), none⟩,
      ⟨"measurement_files", .context, (.specialize "tuple" [(.name "ResolvedFileRef"), (.name "...")]), none⟩,
      ⟨"metric_verification_files", .context, (.specialize "tuple" [(.name "ResolvedFileRef"), (.name "...")]), (some "()")⟩,
      ⟨"log_files", .context, (.specialize "tuple" [(.name "ResolvedFileRef"), (.name "...")]), none⟩,
      ⟨"failure", .context, (.either (.name "AttemptFailure") (.name "None")), none⟩
    ], ["validate_common_invariants"]⟩,
    ⟨"RunStageRef", .reference, ["ProtocolModel"], [
      ⟨"stage_id", .producer, (.name "StageId"), none⟩,
      ⟨"spec", .definition, (.name "RelPath"), none⟩,
      ⟨"sha256", .source, (.name "SHA256"), none⟩,
      ⟨"bytes", .source, (.name "int"), (some "Field(ge=0)")⟩
    ], ["resolve"]⟩,
    ⟨"RunPlan", .definition, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "2")]), (some "2")⟩,
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"experiment_id", .definition, (.name "ExperimentId"), none⟩,
      ⟨"variant_id", .definition, (.name "VariantId"), none⟩,
      ⟨"replicate_id", .definition, (.name "ReplicateId"), none⟩,
      ⟨"benchmark_id", .definition, (.either (.name "BenchmarkId") (.name "None")), (some "None")⟩,
      ⟨"seed", .definition, (.name "RNGSeed"), none⟩,
      ⟨"source", .source, (.name "GitSource"), none⟩,
      ⟨"env", .definition, (.name "EnvSpec"), none⟩,
      ⟨"reproducibility", .definition, (.name "RuntimeSpec"), none⟩,
      ⟨"execution_policy", .definition, (.name "ExecutionMode"), (some "Field(description='Selected execution policy for the run')")⟩,
      ⟨"stages", .definition, (.specialize "tuple" [(.name "RunStageRef"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"estimator", .definition, (.name "StageArtifactRef"), (some "Field(description='Selected model for a benchmarked run or terminal artifact for an unbenchmarked run.')")⟩
    ], ["validate_common_invariants"]⟩,
    ⟨"RunResult", .result, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "2")]), (some "2")⟩,
      ⟨"spec", .definition, (.name "PlanFile"), none⟩,
      ⟨"status", .fields, (.specialize "Literal" [(.name "'succeeded'"), (.name "'failed'"), (.name "'cancelled'")]), none⟩,
      ⟨"attempts", .evidence, (.specialize "tuple" [(.name "AttemptFile"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"successful_attempt_id", .fields, (.either (.name "int") (.name "None")), none⟩,
      ⟨"completed_at", .producer, (.name "AwareDatetime"), none⟩
    ], ["validate_common_invariants"]⟩,
    ⟨"ExternalRun", .provenance, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "1")⟩,
      ⟨"original_id", .producer, (.name "NonEmptyStr"), none⟩,
      ⟨"source", .source, (.either (.name "GitSource") (.name "None")), (some "None")⟩,
      ⟨"seed", .arguments, (.either (.name "RNGSeed") (.name "None")), (some "None")⟩,
      ⟨"config", .arguments, (.specialize "dict" [(.name "str"), (.name "JsonValue")]), (some "Field(default_factory=dict)")⟩,
      ⟨"status", .context, (.specialize "Literal" [(.name "'succeeded'"), (.name "'failed'"), (.name "'cancelled'"), (.name "'unknown'")]), (some "'unknown'")⟩,
      ⟨"completed_at", .context, (.either (.name "AwareDatetime") (.name "None")), (some "None")⟩,
      ⟨"reported_metrics", .value, (.specialize "dict" [(.name "str"), (.name "FiniteFloat")]), (some "Field(default_factory=dict)")⟩,
      ⟨"evidence", .evidence, (.specialize "tuple" [(.name "SnapshotFileRef"), (.name "...")]), (some "Field(min_length=1)")⟩
    ], ["validate_evidence", "verify_files"]⟩
  ], ["resolve", "register_for_publication"]⟩

private def m_runtime : Module :=
  ⟨"runtime.py", [
    ⟨"GCEProvisioningRef", .reference, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'boot_image'"), (.name "'machine_image'")]), none⟩,
      ⟨"project", .source, (.name "NonEmptyStr"), none⟩,
      ⟨"name", .selector, (.name "NonEmptyStr"), none⟩,
      ⟨"id", .source, (.name "NonEmptyStr"), none⟩
    ], []⟩,
    ⟨"PythonDistributionObservation", .observation, ["ProtocolModel"], [
      ⟨"name", .selector, (.name "NormalizedDistributionName"), none⟩,
      ⟨"version", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"root", .storage, (.name "Path"), none⟩
    ], []⟩,
    ⟨"PythonEnvironmentDiagnosis", .policy, ["ProtocolModel"], [
      ⟨"interpreter", .constraints, (.name "Path"), none⟩,
      ⟨"python_version", .constraints, (.name "NonEmptyStr"), none⟩,
      ⟨"search_paths", .constraints, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"distributions", .constraints, (.specialize "tuple" [(.name "PythonDistributionObservation"), (.name "...")]), none⟩
    ], ["conflicts", "violations", "healthy"]⟩,
    ⟨"PythonEnvironmentError", .failure, ["RuntimeError"], [], ["__init__"]⟩,
    ⟨"CUDAComputeSpec", .definition, ["ProtocolModel"], [
      ⟨"model", .definition, (.name "NonEmptyStr"), none⟩,
      ⟨"count", .definition, (.name "int"), (some "Field(ge=1)")⟩
    ], []⟩,
    ⟨"NumPyRandomnessSpec", .definition, ["ProtocolModel"], [
      ⟨"generators", .definition, (.specialize "dict" [(.name "HumanId"), (.specialize "Literal" [(.name "'PCG64'")])]), (some "Field(default_factory=dict)")⟩,
      ⟨"capture_legacy_global", .definition, (.name "bool"), (some "False")⟩
    ], []⟩,
    ⟨"TorchDeterminismSpec", .definition, ["ProtocolModel"], [
      ⟨"deterministic_algorithms", .definition, (.name "bool"), none⟩,
      ⟨"deterministic_warn_only", .definition, (.name "bool"), none⟩,
      ⟨"cudnn_deterministic", .definition, (.name "bool"), none⟩,
      ⟨"cudnn_benchmark", .definition, (.name "bool"), none⟩,
      ⟨"cublas_workspace_config", .definition, (.either (.specialize "Literal" [(.name "':16:8'"), (.name "':4096:8'")]) (.name "None")), none⟩
    ], []⟩,
    ⟨"TorchPrecisionSpec", .definition, ["ProtocolModel"], [
      ⟨"float32_matmul_precision", .definition, (.specialize "Literal" [(.name "'highest'"), (.name "'high'"), (.name "'medium'")]), none⟩,
      ⟨"cudnn_allow_tf32", .definition, (.name "bool"), none⟩,
      ⟨"autocast_dtype", .definition, (.either (.specialize "Literal" [(.name "'float16'"), (.name "'bfloat16'")]) (.name "None")), none⟩
    ], []⟩,
    ⟨"ParallelismSpec", .definition, ["ProtocolModel"], [
      ⟨"process_count", .definition, (.name "int"), (some "Field(ge=1)")⟩,
      ⟨"torch_intraop_threads", .definition, (.name "int"), (some "Field(ge=1)")⟩,
      ⟨"torch_interop_threads", .definition, (.name "int"), (some "Field(ge=1)")⟩,
      ⟨"dataloader", .definition, (.name "DataLoaderConfiguration"), none⟩
    ], []⟩,
    ⟨"ReproducibilitySpec", .policy, ["ProtocolModel"], [
      ⟨"determinism", .constraints, (.name "TorchDeterminismSpec"), none⟩,
      ⟨"precision", .constraints, (.name "TorchPrecisionSpec"), none⟩,
      ⟨"parallelism", .constraints, (.name "ParallelismSpec"), none⟩,
      ⟨"numpy_randomness", .constraints, (.name "NumPyRandomnessSpec"), none⟩,
      ⟨"jax_keys", .constraints, (.specialize "dict" [(.name "HumanId"), (.name "JaxPRNGImplementation")]), (some "Field(default_factory=dict, exclude_if=lambda value: not value)")⟩,
      ⟨"framework", .constraints, (.specialize "Literal" [(.name "'torch'")]), (some "'torch'")⟩
    ], []⟩,
    ⟨"NumPyReproducibilitySpec", .policy, ["ProtocolModel"], [
      ⟨"framework", .constraints, (.specialize "Literal" [(.name "'numpy'")]), (some "'numpy'")⟩,
      ⟨"threads", .constraints, (.name "int"), (some "Field(default=1, ge=1)")⟩,
      ⟨"numpy_randomness", .constraints, (.name "NumPyRandomnessSpec"), (some "Field(default_factory=lambda: NumPyRandomnessSpec(capture_legacy_global=True))")⟩,
      ⟨"jax_keys", .constraints, (.specialize "dict" [(.name "HumanId"), (.name "JaxPRNGImplementation")]), (some "Field(default_factory=dict, exclude_if=lambda value: not value)")⟩
    ], []⟩,
    ⟨"JaxReproducibilitySpec", .policy, ["ProtocolModel"], [
      ⟨"framework", .constraints, (.specialize "Literal" [(.name "'jax'")]), (some "'jax'")⟩,
      ⟨"deterministic_algorithms", .constraints, (.name "bool"), (some "True")⟩,
      ⟨"matmul_precision", .constraints, (.specialize "Literal" [(.name "'default'"), (.name "'high'"), (.name "'highest'")]), (some "'highest'")⟩,
      ⟨"enable_x64", .constraints, (.name "bool"), (some "False")⟩,
      ⟨"threefry_partitionable", .constraints, (.name "bool"), (some "True")⟩,
      ⟨"threads", .constraints, (.name "int"), (some "Field(default=1, ge=1)")⟩,
      ⟨"numpy_randomness", .constraints, (.name "NumPyRandomnessSpec"), (some "Field(default_factory=lambda: NumPyRandomnessSpec(capture_legacy_global=True))")⟩,
      ⟨"jax_keys", .constraints, (.specialize "dict" [(.name "HumanId"), (.name "JaxPRNGImplementation")]), (some "Field(default_factory=dict, exclude_if=lambda value: not value)")⟩
    ], []⟩,
    ⟨"GeneratorInitializationReceipt", .evidence, ["ProtocolModel"], [
      ⟨"family", .evidence, (.name "GeneratorFamily"), none⟩,
      ⟨"seed", .evidence, (.name "RNGSeed"), none⟩,
      ⟨"name", .evidence, (.either (.name "HumanId") (.name "None")), (some "None")⟩,
      ⟨"device_index", .evidence, (.either (.name "int") (.name "None")), (some "Field(default=None, ge=0)")⟩,
      ⟨"state_sha256", .evidence, (.name "SHA256"), none⟩,
      ⟨"jax_implementation", .evidence, (.either (.name "JaxPRNGImplementation") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩
    ], ["validate_identity_fields"]⟩,
    ⟨"PythonEnvSpec", .definition, ["ProtocolModel"], [
      ⟨"python_version", .definition, (.name "NonEmptyStr"), none⟩,
      ⟨"distributions", .definition, (.specialize "tuple" [(.specialize "tuple" [(.name "NormalizedDistributionName"), (.name "NonEmptyStr")]), (.name "...")]), (some "Field(min_length=1)")⟩
    ], ["validate_distribution_order"]⟩,
    ⟨"GCEEnvironment", .definition, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'gce'")]), (some "'gce'")⟩,
      ⟨"provisioning", .definition, (.name "GCEProvisioningRef"), none⟩,
      ⟨"machine_type", .definition, (.name "NonEmptyStr"), none⟩,
      ⟨"compute", .definition, (.name "ComputeSpec"), none⟩,
      ⟨"lockfile", .definition, (.name "Lock"), none⟩,
      ⟨"python_env", .definition, (.name "PythonEnvSpec"), none⟩
    ], []⟩,
    ⟨"LocalEnvironment", .definition, ["ProtocolModel"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'local'")]), (some "'local'")⟩,
      ⟨"compute", .definition, (.name "ComputeSpec"), (some "'cpu'")⟩,
      ⟨"lockfile", .definition, (.name "Lock"), none⟩,
      ⟨"python_env", .definition, (.name "PythonEnvSpec"), none⟩
    ], []⟩,
    ⟨"TorchCUDAControls", .policy, ["ProtocolModel"], [
      ⟨"linalg_library", .constraints, (.name "NonEmptyStr"), none⟩,
      ⟨"blas_library", .constraints, (.name "NonEmptyStr"), none⟩,
      ⟨"nvidia_tf32_override", .constraints, (.either (.name "str") (.name "None")), none⟩,
      ⟨"torch_allow_tf32_cublas_override", .constraints, (.either (.name "str") (.name "None")), none⟩
    ], []⟩,
    ⟨"RuntimeControlsReceipt", .evidence, ["ProtocolModel"], [
      ⟨"backend", .evidence, (.specialize "Literal" [(.name "'cpu'"), (.name "'cuda'")]), (some "Field(description='Device type used for autocast queries and backend-specific checks.')")⟩,
      ⟨"cuda", .evidence, (.either (.name "TorchCUDAControls") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩,
      ⟨"deterministic_algorithms", .evidence, (.name "bool"), (some "Field(description='Whether PyTorch required deterministic algorithms at invocation.')")⟩,
      ⟨"deterministic_warn_only", .evidence, (.name "bool"), (some "Field(description='Whether unsupported deterministic operations warn at invocation.')")⟩,
      ⟨"cudnn_deterministic", .evidence, (.name "bool"), (some "Field(description='Observed cuDNN determinism setting, checked for CUDA workers.')")⟩,
      ⟨"cudnn_benchmark", .evidence, (.name "bool"), (some "Field(description='Observed cuDNN benchmarking setting, checked for CUDA workers.')")⟩,
      ⟨"cudnn_allow_tf32", .evidence, (.name "bool"), (some "Field(description='Observed cuDNN TF32 permission, checked for CUDA workers.')")⟩,
      ⟨"float32_matmul_precision", .evidence, (.specialize "Literal" [(.name "'highest'"), (.name "'high'"), (.name "'medium'")]), (some "Field(description='Observed internal precision for float32 matrix multiplication.')")⟩,
      ⟨"torch_intraop_threads", .evidence, (.name "int"), (some "Field(ge=1, description='Observed CPU thread count used within a PyTorch operation.')")⟩,
      ⟨"torch_interop_threads", .evidence, (.name "int"), (some "Field(ge=1, description='Observed CPU thread count used across PyTorch operations.')")⟩,
      ⟨"autocast_enabled", .evidence, (.name "bool"), (some "Field(description='Whether autocast was enabled in the user call context.')")⟩,
      ⟨"autocast_dtype", .evidence, (.either (.specialize "Literal" [(.name "'float16'"), (.name "'bfloat16'")]) (.name "None")), (some "Field(description='Autocast dtype at invocation; None when autocast was disabled.')")⟩
    ], []⟩,
    ⟨"JaxRuntimeControlsReceipt", .evidence, ["ProtocolModel"], [
      ⟨"framework", .evidence, (.specialize "Literal" [(.name "'jax'")]), (some "'jax'")⟩,
      ⟨"backend", .evidence, (.specialize "Literal" [(.name "'cpu'"), (.name "'cuda'")]), none⟩,
      ⟨"matmul_precision", .evidence, (.specialize "Literal" [(.name "'default'"), (.name "'high'"), (.name "'highest'")]), none⟩,
      ⟨"enable_x64", .evidence, (.name "bool"), none⟩,
      ⟨"threefry_partitionable", .evidence, (.name "bool"), none⟩,
      ⟨"default_prng_impl", .evidence, (.name "JaxPRNGImplementation"), none⟩,
      ⟨"random_seed_offset", .evidence, (.name "int"), none⟩,
      ⟨"disable_jit", .evidence, (.name "bool"), none⟩,
      ⟨"enable_compilation_cache", .evidence, (.name "bool"), none⟩
    ], []⟩,
    ⟨"ProcessStartupReceipt", .execution, ["ProtocolModel"], [
      ⟨"env", .context, (.specialize "dict" [(.name "StartupVariable"), (.name "str")]), (some "Field(description='Allowlisted process environment read before the user call.')")⟩,
      ⟨"observed_controls", .context, (.name "ObservedRuntimeControls"), (some "Field(description='Framework-specific evidence read at the user call.')")⟩,
      ⟨"reproducibility", .context, (.name "RuntimeSpec"), (some "Field(description='Requested run settings, retained alongside independent readings.')")⟩,
      ⟨"generators", .context, (.specialize "tuple" [(.name "GeneratorInitializationReceipt"), (.name "...")]), (some "Field(description='Seeds and initial-state identities recorded at initialization.')")⟩
    ], []⟩,
    ⟨"GCEHostContext", .execution, ["ProtocolModel"], [
      ⟨"provider", .context, (.specialize "Literal" [(.name "'gce'")]), (some "'gce'")⟩,
      ⟨"project_id", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"provisioning", .context, (.name "GCEProvisioningRef"), none⟩,
      ⟨"machine_type", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"zone", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"guest_os_name", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"guest_os_version", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"kernel_release", .context, (.name "NonEmptyStr"), none⟩
    ], []⟩,
    ⟨"LocalHostContext", .execution, ["ProtocolModel"], [
      ⟨"provider", .context, (.specialize "Literal" [(.name "'local'")]), (some "'local'")⟩,
      ⟨"operating_system", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"release", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"architecture", .context, (.name "NonEmptyStr"), none⟩
    ], []⟩,
    ⟨"CPUContext", .execution, ["ProtocolModel"], [
      ⟨"architecture", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"model", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"instruction_features", .context, (.specialize "tuple" [(.name "NonEmptyStr"), (.name "...")]), (some "Field(min_length=1)")⟩
    ], []⟩,
    ⟨"CUDADeviceContext", .execution, ["ProtocolModel"], [
      ⟨"ordinal", .context, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"model", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"compute_capability_major", .context, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"compute_capability_minor", .context, (.name "int"), (some "Field(ge=0)")⟩,
      ⟨"memory_bytes", .context, (.name "int"), (some "Field(gt=0)")⟩
    ], []⟩,
    ⟨"CUDABackendContext", .execution, ["ProtocolModel"], [
      ⟨"gpu_devices", .context, (.specialize "tuple" [(.name "CUDADeviceContext"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"nvidia_driver_version", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"pytorch_cuda_version", .context, (.either (.name "NonEmptyStr") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩,
      ⟨"cudnn_version", .context, (.either (.name "NonEmptyStr") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩,
      ⟨"jax_platform_version", .context, (.either (.name "NonEmptyStr") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩
    ], ["validate_unique_device_ordinals"]⟩,
    ⟨"NativeLibraryContext", .execution, ["ProtocolModel"], [
      ⟨"implementation", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"version", .context, (.name "NonEmptyStr"), none⟩
    ], []⟩,
    ⟨"NativeThreadPoolContext", .execution, ["NativeLibraryContext"], [
      ⟨"threads", .context, (.name "int"), (some "Field(ge=1)")⟩
    ], []⟩,
    ⟨"NumericalRuntimeContext", .execution, ["ProtocolModel"], [
      ⟨"python_version", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"pytorch_version", .context, (.either (.name "NonEmptyStr") (.name "None")), none⟩,
      ⟨"numpy_version", .context, (.name "NonEmptyStr"), none⟩,
      ⟨"blas", .context, (.name "NativeLibraryContext"), none⟩,
      ⟨"lapack", .context, (.name "NativeLibraryContext"), none⟩,
      ⟨"native_thread_pools", .context, (.specialize "tuple" [(.name "NativeThreadPoolContext"), (.name "...")]), none⟩,
      ⟨"framework", .context, (.specialize "Literal" [(.name "'torch'"), (.name "'numpy'"), (.name "'jax'")]), (some "'torch'")⟩,
      ⟨"jax_version", .context, (.either (.name "NonEmptyStr") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩,
      ⟨"jaxlib_version", .context, (.either (.name "NonEmptyStr") (.name "None")), (some "Field(default=None, exclude_if=lambda value: value is None)")⟩
    ], ["validate_framework"]⟩,
    ⟨"ExecutionContext", .execution, ["ProtocolModel"], [
      ⟨"host", .context, (.name "HostContext"), none⟩,
      ⟨"cpu", .context, (.name "CPUContext"), none⟩,
      ⟨"backend", .context, (.name "ComputeBackendContext"), none⟩,
      ⟨"numerical_runtime", .context, (.name "NumericalRuntimeContext"), none⟩
    ], []⟩,
    ⟨"RuntimeInitialization", .execution, [], [
      ⟨"numpy_generators", .context, (.specialize "dict" [(.name "str"), (.name "np.random.Generator")]), none⟩,
      ⟨"jax_keys", .context, (.specialize "dict" [(.name "str"), (.name "JaxKey")]), none⟩,
      ⟨"generators", .context, (.specialize "tuple" [(.name "GeneratorInitializationReceipt"), (.name "...")]), none⟩
    ], []⟩
  ], ["_preset_settings", "resolve_execution_policy", "resolve_execution_policy", "resolve_execution_policy", "resolve_execution_policy", "resolve_plan_policy", "validate_execution_policy", "observe_runtime_controls", "backend_kind", "validate_execution_backend", "validate_execution_environment", "_gce_metadata", "_gce_provisioning_id", "_gce_resource_name", "observe_gce_provisioning", "process_environment", "child_process_environment", "_sha256", "_numpy_state_bytes", "_startup_environment", "diagnose_python_env", "observe_python_env", "apply_reproducibility", "observe_process_startup", "_numpy_build_dependency", "_instruction_features", "select_cuda_device", "_observe_execution", "observe_local_execution", "observe_gce_execution", "observe_execution", "autocast_context"]⟩

private def m_serialization : Module :=
  ⟨"serialization.py", [
    ⟨"UniqueKeySafeLoader", .representation, ["_SafeBase"], [], []⟩
  ], ["_construct_unique_mapping", "load_stage_document", "synchronize_directory", "ensure_directory_synchronized", "synchronized_writer", "write_synchronized", "replace_synchronized", "serialize_document", "document_digest", "semantic_document_digest", "mapping_digest", "unique_json_object", "parse_yaml_bytes", "_load_yaml", "load_stage_spec", "load_stage_result_document", "load_resolved_stage"]⟩

private def m_specifications : Module :=
  ⟨"specifications.py", [
    ⟨"BooleanRates", .definition, [], [
      ⟨"root", .storage, (.name "Path"), none⟩,
      ⟨"module", .source, (.name "str"), none⟩,
      ⟨"exporter", .behavior, (.name "str"), none⟩,
      ⟨"definition", .definition, (.name "str"), none⟩,
      ⟨"sha256", .evidence, (.name "str"), none⟩
    ], ["fingerprint"]⟩,
    ⟨"_Contract", .signature, [], [
      ⟨"inputs", .arguments, (.specialize "tuple" [(.name "str"), (.name "str")]), none⟩,
      ⟨"fields", .fields, (.specialize "tuple" [(.name "str"), (.name "str")]), none⟩,
      ⟨"tables", .definition, (.specialize "tuple" [(.specialize "tuple" [(.name "bool"), (.name "...")]), (.specialize "tuple" [(.name "bool"), (.name "...")])]), none⟩,
      ⟨"theorem", .evidence, (.name "str"), none⟩
    ], []⟩,
    ⟨"RationalSpec", .definition, [], [
      ⟨"root", .storage, (.name "Path"), none⟩,
      ⟨"module", .source, (.name "str"), none⟩,
      ⟨"definition", .definition, (.name "str"), none⟩,
      ⟨"inputs", .constraints, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"sha256", .evidence, (.name "str"), none⟩,
      ⟨"imports", .source, (.specialize "tuple" [(.name "str"), (.name "...")]), (some "()")⟩
    ], ["fingerprint"]⟩
  ], ["_module_path", "_source_hashes", "_verify_imports", "_fingerprint", "checked_contract", "_check", "_verified", "_observations", "verify_projects"]⟩

private def m_stages : Module :=
  ⟨"stages.py", [
    ⟨"_StageMetrics", .view, ["Mapping[DecoratedMetric, MetricHandle]"], [], ["__init__", "__getitem__", "__iter__", "__len__"]⟩,
    ⟨"StageContext", .execution, [], [
      ⟨"config", .arguments, (.name "ConfigT"), none⟩,
      ⟨"inputs", .arguments, (.specialize "Mapping" [(.name "InputName"), (.either (.name "Readable") (.specialize "Mapping" [(.name "RelPath"), (.name "Readable")]))]), none⟩,
      ⟨"outputs", .fields, (.specialize "Mapping" [(.name "OutputName"), (.name "Path")]), none⟩,
      ⟨"metrics", .context, (.specialize "Mapping" [(.name "DecoratedMetric"), (.name "MetricHandle")]), none⟩,
      ⟨"numpy_generators", .context, (.specialize "Mapping" [(.name "HumanId"), (.name "np.random.Generator")]), none⟩,
      ⟨"jax_keys", .context, (.specialize "Mapping" [(.name "HumanId"), (.name "JaxKey")]), (some "field(default_factory=dict)")⟩
    ], ["__post_init__", "evaluate", "result", "input_file", "input_dir"]⟩,
    ⟨"StageImplementationRef", .reference, ["CallableRef"], [
      ⟨"dependencies", .arguments, (.specialize "tuple" [(.name "SnapshotFileRef"), (.name "...")]), (some "()")⟩
    ], ["validate_dependencies"]⟩,
    ⟨"StageContextBinding", .evidence, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "3")]), (some "3")⟩,
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"attempt_id", .producer, (.name "int"), (some "Field(ge=1)")⟩,
      ⟨"stage_id", .producer, (.name "StageId"), none⟩,
      ⟨"config_type", .evidence, (.name "ConfigTypeRef"), none⟩,
      ⟨"config_digest", .evidence, (.name "SHA256"), none⟩,
      ⟨"inputs", .arguments, (.specialize "dict" [(.name "InputName"), (.name "RelPath")]), none⟩,
      ⟨"outputs", .evidence, (.specialize "dict" [(.name "OutputName"), (.name "RelPath")]), none⟩,
      ⟨"metric_ids", .evidence, (.specialize "tuple" [(.name "MetricId"), (.name "...")]), none⟩,
      ⟨"numpy_generator_names", .evidence, (.specialize "tuple" [(.name "HumanId"), (.name "...")]), none⟩,
      ⟨"jax_key_names", .evidence, (.specialize "tuple" [(.name "HumanId"), (.name "...")]), (some "Field(default=(), exclude_if=lambda value: not value)")⟩
    ], []⟩,
    ⟨"StageFileAccessReceipt", .evidence, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "1")]), (some "Field(default=1, description='Schema used to decode this stage file-access record.')")⟩,
      ⟨"reads", .evidence, (.specialize "tuple" [(.name "RelPath"), (.name "...")]), (some "Field(description='Declared paths of files successfully opened for reading during the stage.')")⟩,
      ⟨"writes", .evidence, (.specialize "tuple" [(.name "RelPath"), (.name "...")]), (some "Field(description='Declared paths of files successfully opened for writing during the stage.')")⟩
    ], ["validate_paths"]⟩,
    ⟨"StageInvocationReceipt", .evidence, ["ProtocolModel"], [
      ⟨"implementation", .evidence, (.name "StageImplementationRef"), none⟩,
      ⟨"context", .evidence, (.name "StageContextBinding"), none⟩,
      ⟨"context_digest", .evidence, (.name "SHA256"), none⟩,
      ⟨"started_at", .producer, (.name "AwareDatetime"), none⟩,
      ⟨"completed_at", .producer, (.name "AwareDatetime"), none⟩,
      ⟨"outcome", .evidence, (.specialize "Literal" [(.name "'succeeded'"), (.name "'failed'"), (.name "'cancelled'"), (.name "'preempted'")]), none⟩,
      ⟨"file_access", .evidence, (.either (.name "StageFileAccessReceipt") (.name "None")), (some "Field(default=None, description='CPython-visible file-open evidence retained for a governed stage.')")⟩
    ], ["validate_timing"]⟩,
    ⟨"StageApplication", .application, ["ProtocolModel"], [
      ⟨"kind", .context, (.name "str"), none⟩,
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "2")]), (some "2")⟩,
      ⟨"env", .arguments, (.either (.name "EnvSpec") (.name "None")), (some "None")⟩,
      ⟨"metric_ids", .arguments, (.specialize "tuple" [(.name "MetricId"), (.name "...")]), (some "()")⟩,
      ⟨"outputs", .arguments, (.specialize "dict" [(.name "OutputName"), (.name "OutputSpec")]), (some "Field(min_length=1)")⟩
    ], ["validate_output_paths"]⟩,
    ⟨"DownloadApplication", .application, ["StageApplication"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'download'")]), (some "'download'")⟩,
      ⟨"inputs", .arguments, (.specialize "dict" [(.name "InputName"), (.name "HttpRequestSpec")]), (some "Field(min_length=1)")⟩,
      ⟨"http", .arguments, (.name "HttpImplementationSpec"), (some "Field(default_factory=BuiltinHttpImplementationSpec)")⟩,
      ⟨"policy", .constraints, (.name "HttpRetrievalPolicy"), none⟩
    ], ["validate_download_outputs"]⟩,
    ⟨"ComputationApplication", .application, ["StageApplication"], [
      ⟨"implementation", .arguments, (.name "StageImplementationRef"), (some "Field(description='Pinned callable and workspace source dependencies.')")⟩,
      ⟨"config_type", .arguments, (.name "ConfigTypeRef"), (some "Field(description='Config class selected by the workspace callable.')")⟩,
      ⟨"reuse", .arguments, (.name "StageReuseMode"), (some "Field(default='verified', description='Reuse a fully verified matching stage result by default; never forces computation in a new run.')")⟩,
      ⟨"file_access", .arguments, (.name "StageFileAccessMode"), (some "Field(default='unrestricted', description=\"Whether the worker checks CPython-visible file opens against the stage's declared paths and records successful Python open calls.\")")⟩,
      ⟨"inputs", .arguments, (.specialize "dict" [(.name "InputName"), (.name "InputRef")]), (some "Field(default_factory=dict, description='Named values required by the computation.')")⟩,
      ⟨"input_roots", .arguments, (.specialize "Literal" [(.name "'any'"), (.name "'download'")]), (some "Field(default='any', description='Required terminal provenance root kind for every transitive stage input.')")⟩
    ], ["validate_local_path_collisions"]⟩,
    ⟨"_BuildOrDiagnosticApplication", .application, ["ComputationApplication"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'build'"), (.name "'diagnostic'")]), none⟩,
      ⟨"config", .arguments, (.either (.name "BuildConfig") (.name "DiagnosticConfig")), none⟩
    ], ["bind_config"]⟩,
    ⟨"EmbedApplication", .application, ["ComputationApplication"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'embed'")]), (some "'embed'")⟩,
      ⟨"objective", .arguments, (.either (.name "MetricObjectiveSpec") (.name "None")), (some "None")⟩,
      ⟨"config", .arguments, (.name "EmbedConfig"), none⟩
    ], ["validate_objective"]⟩,
    ⟨"TrainApplication", .application, ["ComputationApplication"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'train'")]), (some "'train'")⟩,
      ⟨"metric_ids", .arguments, (.specialize "tuple" [(.name "MetricId"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"objective", .arguments, (.name "MetricObjectiveSpec"), none⟩,
      ⟨"config", .arguments, (.name "TrainConfig"), none⟩
    ], ["validate_training_contract"]⟩,
    ⟨"EvalApplication", .application, ["ComputationApplication"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'eval'")]), (some "'eval'")⟩,
      ⟨"eval_id", .arguments, (.name "EvalId"), none⟩,
      ⟨"metric_ids", .arguments, (.specialize "tuple" [(.name "MetricId"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"objective", .arguments, (.name "MetricObjectiveSpec"), none⟩,
      ⟨"split_inputs", .arguments, (.specialize "tuple" [(.name "InputName"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"config", .arguments, (.name "EvalConfig"), none⟩
    ], ["validate_eval_contract"]⟩,
    ⟨"StageResult", .result, ["ProtocolModel"], [
      ⟨"schema_version", .context, (.specialize "Literal" [(.name "4")]), (some "4")⟩,
      ⟨"kind", .context, (.name "str"), none⟩,
      ⟨"application", .arguments, (.name "ResolvedFileRef"), (some "Field(description='Exact frozen stage specification selected by the run plan.')")⟩,
      ⟨"artifacts", .fields, (.specialize "dict" [(.name "ArtifactName"), (.name "ResolvedArtifact")]), (some "Field(min_length=1)")⟩,
      ⟨"completed_at", .producer, (.name "AwareDatetime"), none⟩
    ], []⟩,
    ⟨"DownloadResult", .result, ["StageResult"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'download'")]), (some "'download'")⟩,
      ⟨"env", .fields, (.name "ResolvedEnv"), (some "Field(description='Resolved environment of the download.')")⟩,
      ⟨"execution_context", .fields, (.name "ExecutionContext"), (some "Field(description='Host and backend observed while retrieving the inputs.')")⟩,
      ⟨"retrievals", .fields, (.specialize "dict" [(.name "InputName"), (.name "ResolvedHttpRetrieval")]), (some "Field(description='Retrieval evidence keyed by the declared input name.')")⟩
    ], ["validate_execution_environment", "validate_download_retrievals"]⟩,
    ⟨"ComputationResult", .result, ["StageResult"], [
      ⟨"kind", .context, (.specialize "Literal" [(.name "'build'"), (.name "'embed'"), (.name "'diagnostic'"), (.name "'train'"), (.name "'eval'")]), (some "Field(description='Kind of the workspace stage that produced this result.')")⟩,
      ⟨"completion", .fields, (.name "StageCompletion"), (some "Field(description='Evidence of actual execution or selection of a verified result.')")⟩,
      ⟨"inputs", .arguments, (.specialize "dict" [(.name "InputName"), (.name "ResolvedInputRef")]), (some "Field(description='Resolved producer and captured-file evidence for each input.')")⟩,
      ⟨"download_source_closure", .fields, (.either (.name "DownloadSourceClosureReceipt") (.name "None")), (some "Field(default=None, description='Pre-execution proof that every transitive input terminates at an immutable Download receipt.')")⟩
    ], ["validate_closure_coverage"]⟩,
    ⟨"StageDefinition", .definition, [], [
      ⟨"kind", .context, (.name "str"), none⟩,
      ⟨"config_type", .definition, (.specialize "type" [(.name "ConfigT")]), none⟩
    ], []⟩,
    ⟨"StageDefinitionError", .failure, ["RuntimeError"], [], []⟩
  ], ["validate_required_outputs", "validate_download_outputs", "_validate_objective", "_stage_decorator", "build", "embed", "diagnostic", "train", "eval", "verify_stage_implementation_bytes", "verify_stage_dependency_bytes", "load_stage_callable", "stage_definition", "validate_stage_definition"]⟩

private def m_storage : Module :=
  ⟨"storage.py", [
    ⟨"LocalStoreError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"StorageConfigurationError", .failure, ["ViperCloudError"], [], []⟩,
    ⟨"StorageSettings", .policy, ["ProtocolModel"], [
      ⟨"destination", .storage, (.name "StorageDestination"), (some "Field(description='Destination used for every immutable publication in one run.')")⟩,
      ⟨"repository", .storage, (.either (.name "ViperCloudRepository") (.name "None")), (some "Field(default=None, description='Cloud repository used when destination selects ViperCloud.')")⟩,
      ⟨"offload", .constraints, (.name "bool"), (some "Field(default=False, strict=True, description='Automatically remove managed local copies after successful workflow completion, verified cloud backing, and completion of their readers.')")⟩
    ], ["require_matching_repository"]⟩,
    ⟨"TransferLimits", .policy, ["ProtocolModel"], [
      ⟨"staging_bytes", .constraints, (.name "int"), (some "Field(gt=0, strict=True, description=\"Maximum bytes in the copy's working directory.\")")⟩,
      ⟨"cache_bytes", .constraints, (.name "int"), (some "Field(gt=0, strict=True, description=\"Maximum bytes kept in the copy's download cache.\")")⟩,
      ⟨"connections", .constraints, (.name "int"), (some "Field(gt=0, strict=True, description='Maximum active connections used by a transfer client.')")⟩
    ], []⟩,
    ⟨"ArtifactStore", .implementation, [], [], ["__init__", "transaction", "read_record", "ensure_ontology", "discover_ontology_copies", "restore_ontology", "publish", "discovery_clients", "discover_terminal", "discover_snapshot", "_matches_committed_version", "_discovered_remotes", "_check_remote_member", "discover_git", "write", "_publish", "capture", "hold", "record_path", "adopt_verified_reference", "_observe", "snapshot", "resolved_files", "_local_snapshot", "_register_snapshot", "_snapshot_record", "snapshot_files", "list_snapshot_files", "reference", "resolve", "read", "read_local", "read_resolved", "_check_git_reference", "cache_verified_bytes", "_download", "_resolve", "_target", "_cloud"]⟩
  ], ["content_revision", "storage_root", "local_artifact_store", "_parse_storage_destination", "load_storage_settings", "_check_destination", "workflow", "_publish_git_sources", "_restore_holds", "import_publication_copies", "_import_git_file_proofs", "read_publication_source", "viper_cloud", "_gcs_progress_sink", "bind_run_destination", "snapshot_file"]⟩

private def m_test_impact : Module :=
  ⟨"test_impact.py", [
    ⟨"TestSelection", .value, [], [
      ⟨"tests", .value, (.specialize "tuple" [(.name "TestRef"), (.name "...")]), none⟩,
      ⟨"unresolved", .value, (.specialize "tuple" [(.name "DeclarationId"), (.name "...")]), none⟩
    ], []⟩
  ], ["select_tests", "_reachable_tests"]⟩

private def m_verification : Module :=
  ⟨"verification.py", [
    ⟨"_ProofWalk", .implementation, [], [], ["__init__", "walk"]⟩,
    ⟨"_StageContext", .execution, [], [
      ⟨"run_id", .producer, (.name "RunId"), none⟩,
      ⟨"attempt_id", .producer, (.name "int"), none⟩,
      ⟨"stage", .producer, (.specialize "Callable" [(.name "[StageId]"), (.specialize "tuple" [(.name "StageResultRef"), (.name "StageApplication"), (.name "StageResult")])]), none⟩
    ], []⟩,
    ⟨"_VerifiedProducerCache", .implementation, ["Protocol"], [], ["read_verified_producer", "remember_verified_producer"]⟩,
    ⟨"VerificationSession", .implementation, [], [], ["__init__", "verify_benchmark", "verify_benchmark_reference", "verify_plan", "verify_run", "verify_run_reference", "verify_producer", "_prove_producer"]⟩
  ], ["_roots", "verify_download_source_closure", "_artifact_relative_path", "expected_reused_files", "_metric_references", "executed_reuse_metric_evidence", "_rebuilt_reuse_key", "verify_stage_reuse", "_merge_stage_inputs", "_input_identities", "_verify_reused_stages", "verify_run_result", "verify_promoted_artifact", "_verified_producer_cache", "verify_pointer_producer", "_verify_pointer_producer_structure", "_verify_benchmark_plan_pointers", "bind_producer", "_select_artifact_occurrence", "select_artifact_in_run", "verify_producer_artifact", "verify_stored_input_selections", "_read_stored_pointer", "_verify_producer_inputs", "verify_benchmark_result", "benchmark_artifact_comparisons", "benchmark_comparisons", "_verify_benchmark_fixed_inputs", "verify_benchmark_evidence", "_verify_attempt_evidence", "_verify_run_result"]⟩

private def m_visualization : Module :=
  ⟨"visualization.py", [

  ], ["_rows", "diagnostic_svg", "_plot", "load", "sources", "save_views", "views", "report", "project"]⟩

private def m_worker : Module :=
  ⟨"worker.py", [
    ⟨"WorkerError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"WorkerOutcome", .result, ["BaseModel"], [
      ⟨"value", .fields, (.either (.name "Payload") (.name "None")), (some "None")⟩,
      ⟨"error", .fields, (.either (.name "str") (.name "None")), (some "None")⟩
    ], ["validate_outcome"]⟩,
    ⟨"WorkerRequest", .application, ["BaseModel"], [
      ⟨"workspace_root", .arguments, (.name "Path"), none⟩,
      ⟨"working_directory", .arguments, (.name "Path"), none⟩,
      ⟨"context_path", .arguments, (.name "Path"), none⟩,
      ⟨"command", .arguments, (.specialize "tuple" [(.name "str"), (.name "...")]), (some "Field(min_length=1)")⟩,
      ⟨"environment", .arguments, (.specialize "dict" [(.name "str"), (.name "str")]), (some "Field(default_factory=dict)")⟩,
      ⟨"timeout_seconds", .constraints, (.either (.name "float") (.name "None")), (some "Field(default=None, gt=0)")⟩
    ], ["validate_paths"]⟩,
    ⟨"WorkerResult", .result, ["BaseModel"], [
      ⟨"command", .fields, (.specialize "tuple" [(.name "str"), (.name "...")]), none⟩,
      ⟨"started_at", .producer, (.name "datetime"), none⟩,
      ⟨"completed_at", .producer, (.name "datetime"), none⟩,
      ⟨"returncode", .fields, (.name "int"), none⟩,
      ⟨"stdout", .fields, (.name "bytes"), none⟩,
      ⟨"stderr", .fields, (.name "bytes"), none⟩
    ], []⟩
  ], ["worker_python_path", "execute_worker"]⟩

private def m_workspace : Module :=
  ⟨"workspace.py", [
    ⟨"WorkspaceError", .failure, ["RuntimeError"], [], []⟩,
    ⟨"RunWorkspaceLock", .implementation, [], [
      ⟨"path", .storage, (.name "Path"), none⟩,
      ⟨"_descriptor", .behavior, (.either (.name "int") (.name "None")), (some "None")⟩
    ], ["for_run", "acquire", "held", "__enter__", "__exit__", "release"]⟩,
    ⟨"AttemptWorkspace", .implementation, [], [
      ⟨"root", .storage, (.name "Path"), none⟩
    ], ["control", "source", "inputs", "stages", "measurements", "logs", "terminal", "create", "resolve"]⟩
  ], ["attempt_directories", "workspace_policy", "checked_plan_reference", "checked_stage_document", "checked_plan_stages", "planned_stage_context", "attempt_output_paths", "captured_input_path", "captured_input_snapshot_path", "stored_input_path", "stage_context_binding"]⟩

def library : List Module := [
  m___init__,
  m__array_algebra,
  m__array_formula,
  m__artifact_selection,
  m__batch_publication,
  m__benchmark_cli,
  m__benchmark_store,
  m__binaries,
  m__cli_render,
  m__cloud,
  m__config____init__,
  m__config__validation,
  m__deferred,
  m__diagnostic,
  m__diagnostic_history,
  m__diagnostic_session,
  m__discovery,
  m__entity_probe,
  m__entity_resolution,
  m__file_identity,
  m__framework,
  m__gcp_hf_migration,
  m__gcs_progress,
  m__generation_cache,
  m__git_proof,
  m__graph,
  m__hf_publication,
  m__jax_runtime,
  m__journal_encoder,
  m__lean_replay,
  m__local_scope,
  m__measurement,
  m__methods,
  m__metric_access,
  m__metric_bank,
  m__metric_batch,
  m__metric_call,
  m__metric_numpy,
  m__metric_records,
  m__metric_signature,
  m__modules,
  m__mse,
  m__occurrence,
  m__offload,
  m__ontology,
  m__ontology_cloud,
  m__ontology_pack,
  m__packed_diagnostics,
  m__paper_build,
  m__plan_formulas,
  m__portable_bank,
  m__portable_batch,
  m__portable_checker,
  m__portable_columns,
  m__portable_energy,
  m__portable_execution,
  m__portable_expression,
  m__portable_gram,
  m__portable_independent,
  m__portable_moments,
  m__portable_numpy,
  m__portable_plan,
  m__portable_planning,
  m__portable_prepared,
  m__portable_projection,
  m__portable_radix,
  m__portable_rational_graph,
  m__portable_rational_replay,
  m__portable_resident,
  m__portable_results,
  m__portable_reuse,
  m__portable_run,
  m__portable_scalar_inputs,
  m__portable_scheduling,
  m__portable_screen,
  m__portable_sharing,
  m__portable_summary,
  m__portable_tensors,
  m__portable_trace,
  m__portable_tree,
  m__portable_types,
  m__portable_wide,
  m__progress,
  m__rate_compiler,
  m__rational_spec,
  m__registered,
  m__result,
  m__schema,
  m__source,
  m__source_closure,
  m__spec_compiler,
  m__storage_locks,
  m__storage_registry,
  m__subprocess,
  m__tags,
  m__terminal,
  m__torch_runtime,
  m__verification____init__,
  m__verification__attempt,
  m__verification__diagnostic,
  m__verification__metrics,
  m__verification__paths,
  m__verification__plan,
  m__verification__runtime,
  m__verification__storage,
  m__verified_cache,
  m__workers____init__,
  m__workers__artifacts,
  m__workers__diagnostic,
  m__workers__file_access,
  m__workers__metrics,
  m__workers__objects,
  m__workers__stages,
  m__workspace_save,
  m_api,
  m_artifact_loaders,
  m_artifact_values,
  m_artifacts,
  m_authoring,
  m_benchmark,
  m_benchmarks,
  m_bundles,
  m_catalog,
  m_cli,
  m_cloud,
  m_compiler,
  m_computations,
  m_config,
  m_diagnostics,
  m_evidence,
  m_execution____init__,
  m_execution___attempt,
  m_execution___batch,
  m_execution___benchmark,
  m_execution___export,
  m_execution___materialization,
  m_execution___metric,
  m_execution___offload_worker,
  m_execution___promotion,
  m_execution___promotion_journal,
  m_execution___promotion_transfer,
  m_execution___promotion_worker,
  m_execution___publication,
  m_execution___recovery,
  m_execution___resolution,
  m_execution___restore,
  m_execution___reuse,
  m_execution___stage,
  m_execution__errors,
  m_execution__results,
  m_experiments,
  m_gcs,
  m_http,
  m_huggingface,
  m_ids,
  m_inputs,
  m_inspection,
  m_journal,
  m_journals,
  m_keys,
  m_knowledge,
  m_markdown_math,
  m_mcp,
  m_methods,
  m_metrics,
  m_ontology,
  m_outputs,
  m_preflight,
  m_publication,
  m_randomness,
  m_references,
  m_repository,
  m_restoration,
  m_resume,
  m_retention,
  m_reuse,
  m_roles,
  m_runs,
  m_runtime,
  m_serialization,
  m_specifications,
  m_stages,
  m_storage,
  m_test_impact,
  m_verification,
  m_visualization,
  m_worker,
  m_workspace
]

end Ontology.Mapping.Library
