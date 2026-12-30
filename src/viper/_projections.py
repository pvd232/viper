"""Generated from the Lean library and relation declarations."""

from typing import Literal

# fmt: off
SummaryField = Literal['denominator', 'ties', 'mean', 'reversal_fraction']  # noqa: E501
SUMMARY_FIELDS = ('denominator', 'ties', 'mean', 'reversal_fraction')  # noqa: E501
SUMMARY_NULLABLE = ('mean', 'reversal_fraction')  # noqa: E501
OUTPUT_KIND: dict[str, str] = {'metric': 'metric', 'stage': 'references', 'verification': 'verification', 'diagnostic': 'references', 'report': 'references'}  # noqa: E501
WIRE_NAMES: dict[str, dict[str, str]] = {'export_run': {'run': 'resolved_run'}, 'restore': {'run': 'run_reference', 'root': 'repository_root'}, 'lineage': {'run': 'path'}, 'compare_runs': {'left': 'left_path', 'right': 'right_path'}, 'verify_run': {'run': 'path'}}  # noqa: E501
WIRE_SHAPES: dict[str, str] = {'ArtifactRef': 'reference', 'Definition': 'definition', 'Application': 'application', 'Assignment': 'authorization', 'Execution': 'execution', 'Data': 'representation', 'Verdict': 'verification', 'Recording': 'provenance', '_Result': 'result', 'Result': 'result', 'VerificationResult': 'result', 'History': 'representation'}  # noqa: E501
STORAGE = ('CREATE TABLE payloads ( sha256 TEXT NOT NULL, bytes INTEGER NOT NULL CHECK (bytes >= 0), PRIMARY KEY (sha256, bytes) )', 'CREATE TABLE snapshots ( key TEXT PRIMARY KEY NOT NULL, inventory BLOB NOT NULL )', 'CREATE TABLE snapshot_members ( snapshot_key TEXT NOT NULL REFERENCES snapshots(key), path TEXT NOT NULL, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, PRIMARY KEY (snapshot_key, path), FOREIGN KEY (sha256, bytes) REFERENCES payloads(sha256, bytes) )', "CREATE TABLE local_bindings ( path TEXT NOT NULL, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, device INTEGER NOT NULL, inode INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, ctime_ns INTEGER NOT NULL, custody TEXT NOT NULL CHECK (custody IN ('output', 'cache', 'external')), retired INTEGER NOT NULL CHECK (retired IN (0, 1)), PRIMARY KEY (path, sha256, bytes), FOREIGN KEY (sha256, bytes) REFERENCES payloads(sha256, bytes) )", 'CREATE INDEX members_by_payload ON snapshot_members(sha256, bytes)', 'CREATE INDEX bindings_by_payload ON local_bindings(sha256, bytes)', 'CREATE UNIQUE INDEX active_binding_by_path ON local_bindings(path) WHERE retired = 0')  # noqa: E501
RETENTION = ("CREATE TABLE IF NOT EXISTS artifact_versions ( key TEXT PRIMARY KEY, snapshot_key TEXT NOT NULL, preference TEXT NOT NULL DEFAULT 'inherit' CHECK (preference IN ('inherit', 'keep', 'offload')), UNIQUE (key, snapshot_key), FOREIGN KEY (snapshot_key) REFERENCES snapshots(key) )", 'CREATE TABLE IF NOT EXISTS artifact_members ( artifact_key TEXT NOT NULL, snapshot_key TEXT NOT NULL, path TEXT NOT NULL, PRIMARY KEY (artifact_key, path), FOREIGN KEY (artifact_key, snapshot_key) REFERENCES artifact_versions(key, snapshot_key), FOREIGN KEY (snapshot_key, path) REFERENCES snapshot_members(snapshot_key, path) )', 'CREATE INDEX IF NOT EXISTS subscribers_by_member ON artifact_members(snapshot_key, path)')  # noqa: E501
PUBLICATION = ('CREATE TABLE IF NOT EXISTS cloud_backings ( snapshot_key TEXT NOT NULL REFERENCES snapshots(key), copy_key TEXT NOT NULL, proof_path TEXT NOT NULL, proof_sha256 TEXT NOT NULL, PRIMARY KEY (snapshot_key, copy_key) )', 'CREATE TABLE IF NOT EXISTS verified_files ( key TEXT PRIMARY KEY, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, proof_path TEXT NOT NULL, proof_sha256 TEXT NOT NULL, FOREIGN KEY (sha256, bytes) REFERENCES payloads(sha256, bytes) )', 'CREATE TABLE IF NOT EXISTS publication_sources ( key TEXT PRIMARY KEY, snapshot_key TEXT NOT NULL REFERENCES snapshots(key) )', 'CREATE TABLE IF NOT EXISTS frozen_plans ( path TEXT PRIMARY KEY NOT NULL, snapshot_key TEXT NOT NULL, FOREIGN KEY (snapshot_key, path) REFERENCES snapshot_members(snapshot_key, path) )', 'CREATE INDEX IF NOT EXISTS verified_files_by_payload ON verified_files(sha256, bytes)')  # noqa: E501
CATALOG = ('CREATE TABLE sources ( source_key TEXT PRIMARY KEY, reference_json TEXT NOT NULL, accepted INTEGER NOT NULL, error TEXT )', 'CREATE TABLE runs ( source_key TEXT PRIMARY KEY, payload_json TEXT NOT NULL, lineage_json TEXT NOT NULL )', 'CREATE TABLE inputs (source_key TEXT NOT NULL, sha256 TEXT NOT NULL)', 'CREATE TABLE artifacts ( source_key TEXT NOT NULL, payload_json TEXT NOT NULL )', 'CREATE TABLE files ( source_key TEXT NOT NULL, artifact_name TEXT NOT NULL, sha256 TEXT NOT NULL )', 'CREATE TABLE measurements ( source_key TEXT NOT NULL, payload_json TEXT NOT NULL )', 'CREATE TABLE benchmarks ( source_key TEXT NOT NULL, payload_json TEXT NOT NULL )', 'CREATE TABLE stage_reuse_keys ( key_sha256 TEXT NOT NULL, source_key TEXT NOT NULL, completed_at TEXT NOT NULL, run_id TEXT NOT NULL, attempt_id INTEGER NOT NULL, payload_json TEXT NOT NULL, PRIMARY KEY (key_sha256, source_key) )', 'CREATE TABLE knowledge_records ( reference_key TEXT PRIMARY KEY, reference_json TEXT NOT NULL, record_kind TEXT NOT NULL, payload_json TEXT NOT NULL )')  # noqa: E501
RECORDS = ('CREATE TABLE IF NOT EXISTS records ( digest TEXT PRIMARY KEY NOT NULL, document BLOB NOT NULL ) WITHOUT ROWID', 'CREATE TABLE IF NOT EXISTS bindings ( relation TEXT NOT NULL, owner TEXT NOT NULL, position INTEGER NOT NULL, digest TEXT NOT NULL REFERENCES records(digest), PRIMARY KEY (relation, owner, position) ) WITHOUT ROWID')  # noqa: E501

PROJECTIONS: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    'viper._array_formula._Formula': ('representation', (('definition', '_node'), ('constraints', '_axis'))),  # noqa: E501
    'viper._batch_publication.Publication': ('execution', (('storage', '_records'), ('evidence', 'verification'), ('fields', 'measurements'), ('fields', '_results'), ('fields', '_diagnostics'))),  # noqa: E501
    'viper._benchmark_store.PromotionDurabilityError': ('failure', ()),  # noqa: E501
    'viper._benchmark_store.Settings': ('policy', (('storage', 'directory'), ('storage', 'results'), ('storage', 'current'), ('selector', 'name'))),  # noqa: E501
    'viper._benchmark_store.Store': ('implementation', ()),  # noqa: E501
    'viper._cli_render.CliFormatter': ('implementation', ()),  # noqa: E501
    'viper._cloud.ViperCloudError': ('failure', ()),  # noqa: E501
    'viper._cloud.MissingGcsPayload': ('failure', ()),  # noqa: E501
    'viper._cloud.CloudRateLimitError': ('failure', ()),  # noqa: E501
    'viper._cloud.ViperCloudDestination': ('locator', (('context', 'kind'), ('producer', 'owner'), ('storage', 'workspace'))),  # noqa: E501
    'viper._cloud.GcsRepository': ('locator', (('storage', 'provider'), ('storage', 'bucket'), ('storage', 'prefix'))),  # noqa: E501
    'viper._cloud.HuggingFaceRepository': ('locator', (('storage', 'provider'), ('storage', 'repository'), ('storage', 'repo_type'))),  # noqa: E501
    'viper._cloud.RevisionManifest': ('representation', (('context', 'schema_version'), ('producer', 'owner'), ('storage', 'workspace'), ('value', 'revision'), ('storage', 'files'))),  # noqa: E501
    'viper._cloud.SnapshotInventory': ('representation', (('source', 'source'), ('value', 'source_files'))),  # noqa: E501
    'viper._cloud.LocalSource': ('locator', (('storage', 'path'), ('storage', 'observed_stat'), ('storage', 'custody'), ('storage', 'retired'))),  # noqa: E501
    'viper._cloud.SnapshotSources': ('locator', (('source', 'inventory'), ('storage', 'locations'))),  # noqa: E501
    'viper._cloud.SnapshotCopy': ('locator', (('source', 'source'), ('storage', 'source_files'), ('constraints', 'expected'), ('storage', 'dependencies_sha256'), ('storage', 'previous_head'), ('storage', 'published'))),  # noqa: E501
    'viper._cloud.ViperCloudProvider': ('implementation', (('behavior', 'portable_discovery'),)),  # noqa: E501
    'viper._config.validation.ConfigValidationError': ('failure', ()),  # noqa: E501
    'viper._diagnostic.Runtime': ('execution', (('context', 'viper'), ('context', 'python'), ('context', 'numpy'), ('context', 'platform'), ('context', 'numpy_config'), ('context', 'controls'))),  # noqa: E501
    'viper._diagnostic.Invocation': ('application', (('arguments', 'field'), ('arguments', 'request'))),  # noqa: E501
    'viper._diagnostic.DiagnosticPlan': ('definition', (('source', 'source'), ('source', 'inventory_sha256'), ('definition', 'metric'), ('evidence', 'checker_sha256'), ('evidence', 'checker_bytes'), ('definition', 'runtime'), ('constraints', 'policy'), ('definition', 'domain'), ('arguments', 'calls'))),  # noqa: E501
    'viper._diagnostic.Origin': ('provenance', (('producer', 'run'), ('producer', 'attempt'), ('producer', 'stage'), ('storage', 'file'))),  # noqa: E501
    'viper._diagnostic.Authorization': ('authorization', (('producer', 'origin'), ('definition', 'plan'), ('evidence', 'measurement'), ('evidence', 'verification'))),  # noqa: E501
    'viper._diagnostic.Outcome': ('observation', (('fields', 'value'), ('fields', 'reason'))),  # noqa: E501
    'viper._diagnostic.Execution': ('execution', (('producer', 'execution'), ('context', 'purpose'), ('producer', 'origin'), ('definition', 'plan'), ('context', 'runtime'), ('source', 'source'), ('fields', 'observations'))),  # noqa: E501
    'viper._diagnostic.DiagnosticRecord': ('result', (('definition', 'plan'), ('evidence', 'measurement'), ('evidence', 'verification'), ('source', 'citation'))),  # noqa: E501
    'viper._diagnostic.DiagnosticReceipt': ('evidence', (('evidence', 'authorization'), ('evidence', 'record_sha256'), ('evidence', 'bitwise_anchor'))),  # noqa: E501
    'viper._diagnostic.Job': ('application', (('storage', 'root'), ('storage', 'path'), ('arguments', 'binary'), ('arguments', 'checked_file'), ('definition', 'plan'), ('evidence', 'authorizations'), ('arguments', 'purpose'))),  # noqa: E501
    'viper._diagnostic.ZeroNorm': ('failure', ()),  # noqa: E501
    'viper._diagnostic_session.Session': ('implementation', ()),  # noqa: E501
    'viper._diagnostic_session.Workers': ('implementation', ()),  # noqa: E501
    'viper._discovery.MissingDiscoveryBacking': ('failure', ()),  # noqa: E501
    'viper._entity_probe.ResolutionError': ('failure', ()),  # noqa: E501
    'viper._entity_probe.Probe': ('implementation', ()),  # noqa: E501
    'viper._entity_resolution.EntitySource': ('value', (('producer', 'run'), ('producer', 'attempt'), ('producer', 'stage'), ('value', 'output'), ('evidence', 'artifact_sha256'), ('evidence', 'artifact_bytes'), ('value', 'declaration'))),  # noqa: E501
    'viper._entity_resolution.MetricInput': ('value', (('source', 'source'), ('value', 'role'), ('value', 'key'), ('value', 'row'), ('value', 'value'))),  # noqa: E501
    'viper._entity_resolution._Table': ('implementation', (('behavior', 'genes'), ('behavior', 'keys'), ('behavior', 'rows'))),  # noqa: E501
    'viper._entity_resolution._Index': ('implementation', (('producer', 'owner'), ('source', 'source'), ('storage', 'file'), ('behavior', 'reference'), ('behavior', 'positions'), ('behavior', 'genes'), ('behavior', 'rows'), ('behavior', 'value_type'))),  # noqa: E501
    'viper._entity_resolution.EntityWorker': ('implementation', ()),  # noqa: E501
    'viper._gcp_hf_migration.Rate': ('policy', (('evidence', 'as_of'), ('source', 'citation'), ('source', 'sku'), ('context', 'assumptions'), ('constraints', 'low_per_gib'), ('constraints', 'high_per_gib'), ('constraints', 'high_per_object'))),  # noqa: E501
    'viper._gcp_hf_migration.Generation': ('observation', (('storage', 'project'), ('storage', 'bucket'), ('storage', 'location'), ('storage', 'name'), ('source', 'generation'), ('fields', 'size'), ('fields', 'state'))),  # noqa: E501
    'viper._gcp_hf_migration.Scope': ('policy', (('storage', 'projects'), ('storage', 'workspaces'), ('selector', 'public_runs'), ('constraints', 'exclusions'), ('storage', 'repository'), ('storage', 'destination'), ('context', 'rates'), ('constraints', 'parity_runs'), ('constraints', 'limits'))),  # noqa: E501
    'viper._gcp_hf_migration.Graph': ('representation', (('arguments', 'request'), ('source', 'snapshots'))),  # noqa: E501
    'viper._gcp_hf_migration.Plan': ('result', (('context', 'created'), ('constraints', 'scope'), ('source', 'graphs'), ('evidence', 'generations'), ('fields', 'excluded'), ('fields', 'objects'), ('fields', 'bytes'), ('fields', 'usd_low'), ('fields', 'usd_high'))),  # noqa: E501
    'viper._gcp_hf_migration.ParityRun': ('evidence', (('source', 'run_id'), ('source', 'rollout'), ('evidence', 'observed'), ('evidence', 'zone'), ('evidence', 'mapping'))),  # noqa: E501
    'viper._gcp_hf_migration.Rollout': ('result', (('source', 'plan_digest'), ('evidence', 'completed'), ('storage', 'mappings'))),  # noqa: E501
    'viper._gcp_hf_migration._LocalReader': ('implementation', ()),  # noqa: E501
    'viper._gcs_progress.GcsProgressEvent': ('observation', (('fields', 'phase'), ('storage', 'bucket'), ('selector', 'key'), ('producer', 'owner'), ('storage', 'workspace'), ('fields', 'revision'), ('storage', 'path'), ('fields', 'bytes'), ('fields', 'file_count'))),  # noqa: E501
    'viper._generation_cache.GenerationProof': ('implementation', ()),  # noqa: E501
    'viper._git_proof.GitFileProof': ('evidence', (('evidence', 'reference'), ('evidence', 'commit_object'), ('evidence', 'tree_objects'))),  # noqa: E501
    'viper._graph._ReadBudget': ('implementation', ()),  # noqa: E501
    'viper._graph.PromotionInventory': ('evidence', (('context', 'schema_version'), ('evidence', 'roots'), ('evidence', 'supporting_roots'), ('evidence', 'required_files'))),  # noqa: E501
    'viper._graph.RunGraphReader': ('implementation', ()),  # noqa: E501
    'viper._methods.Computation': ('definition', (('definition', 'name'), ('context', 'version'), ('definition', 'specification'), ('evidence', 'sha256'))),  # noqa: E501
    'viper._metric_access.MetricAccess': ('view', ()),  # noqa: E501
    'viper._metric_access.VerificationAccess': ('view', ()),  # noqa: E501
    'viper._metric_call.NativeObservation': ('observation', (('context', 'route'), ('context', 'status'), ('context', 'framework'), ('behavior', 'reason'), ('behavior', 'operation'), ('context', 'line'), ('producer', 'owner'), ('definition', 'plan'), ('source', 'sources'), ('fields', 'fields'))),  # noqa: E501
    'viper._metric_call.WorkerTrace': ('evidence', (('producer', 'job'), ('behavior', 'mode'), ('definition', 'nodes'), ('arguments', 'occurrences'), ('evidence', 'visits'), ('evidence', 'plans'), ('evidence', 'costs'), ('evidence', 'winner'))),  # noqa: E501
    'viper._metric_call.Arithmetic': ('evidence', (('context', 'route'), ('context', 'status'), ('context', 'framework'), ('context', 'frontend_version'), ('context', 'backend'), ('context', 'guarantee'), ('behavior', 'reason'), ('behavior', 'operation'), ('context', 'line'), ('producer', 'owner'), ('definition', 'plan'), ('source', 'sources'), ('fields', 'fields'), ('evidence', 'source_sha256'), ('context', 'numpy_version'), ('evidence', 'checker_sha256'), ('evidence', 'executions'), ('evidence', 'traces'), ('fields', 'exact'), ('fields', 'words'))),  # noqa: E501
    'viper._metric_call.PortableObservation': ('observation', (('evidence', 'receipt'),)),  # noqa: E501
    'viper._metric_call.SpecificationObservation': ('observation', (('context', 'route'), ('context', 'status'), ('definition', 'kind'), ('source', 'dependencies'), ('definition', 'definition'), ('definition', 'specification_sha256'), ('evidence', 'checker_sha256'), ('producer', 'owner'), ('definition', 'plan'), ('evidence', 'receipt'), ('fields', 'fields'), ('fields', 'exact'), ('fields', 'words'), ('behavior', 'reason'), ('behavior', 'operation'), ('context', 'line'))),  # noqa: E501
    'viper._metric_call.Group': ('representation', (('source', 'file'), ('selector', 'columns'), ('selector', 'rows'), ('value', 'value'), ('source', 'origin'))),  # noqa: E501
    'viper._metric_call._Rows': ('selector', (('source', '_group'),)),  # noqa: E501
    'viper._metric_call._Preview': ('view', (('definition', '_plan'),)),  # noqa: E501
    'viper._metric_call.BoundPlan': ('application', (('context', 'route'), ('value', 'frontend'), ('behavior', 'reason'), ('behavior', 'operation'), ('context', 'line'), ('definition', 'expression'), ('source', 'sources'), ('value', 'digest'), ('value', '_fn'), ('value', '_args'), ('value', '_kwargs'))),  # noqa: E501
    'viper._metric_call.Result': ('result', (('fields', 'fields'), ('evidence', 'evidence'), ('definition', 'named'))),  # noqa: E501
    'viper._metric_numpy._Request': ('application', (('value', 'names'), ('value', 'scalars'), ('arguments', 'inputs'), ('fields', 'fields'), ('evidence', 'checker'))),  # noqa: E501
    'viper._metric_numpy.Admission': ('authorization', (('evidence', 'trace'), ('value', 'request'), ('value', 'fingerprint'))),  # noqa: E501
    'viper._metric_numpy.CheckerUnavailable': ('failure', ()),  # noqa: E501
    'viper._metric_numpy._Job': ('execution', (('producer', 'owner'), ('definition', 'plan'), ('producer', 'execution'), ('behavior', 'mode'), ('value', 'request'))),  # noqa: E501
    'viper._metric_numpy._Reply': ('result', (('evidence', 'trace'), ('fields', 'exact'))),  # noqa: E501
    'viper._metric_numpy._Call': ('application', (('producer', 'starts'), ('value', 'request'), ('definition', 'program'), ('producer', 'owner'), ('definition', 'plan'), ('source', 'sources'), ('evidence', 'source_sha256'), ('context', 'numpy_version'), ('context', 'framework'), ('context', 'frontend_version'))),  # noqa: E501
    'viper._metric_numpy._RationalCall': ('application', (('evidence', 'checker'), ('producer', 'invocation'), ('arguments', 'inputs'), ('definition', 'scalar'), ('arguments', 'values'))),  # noqa: E501
    'viper._metric_numpy._RationalReply': ('result', (('producer', 'job'), ('evidence', 'checker'), ('fields', 'value'))),  # noqa: E501
    'viper._metric_numpy._RegisteredCall': ('application', (('evidence', 'checker'), ('producer', 'invocation'), ('definition', 'name'), ('arguments', 'packet'))),  # noqa: E501
    'viper._metric_numpy._RegisteredReply': ('result', (('producer', 'job'), ('evidence', 'checker'), ('fields', 'output'))),  # noqa: E501
    'viper._metric_signature.MetricSignature': ('signature', (('constraints', 'names'), ('constraints', 'positional_only'), ('constraints', 'value_type'), ('constraints', 'result'), ('constraints', 'joint'))),  # noqa: E501
    'viper._metric_signature.SpecificationBinding': ('signature', (('constraints', 'kind'), ('definition', 'definition'), ('definition', 'specification_sha256'), ('definition', 'plan'))),  # noqa: E501
    'viper._metric_signature.ArraySignature': ('signature', (('context', 'version'), ('value', 'names'), ('value', 'positional_only'), ('value', 'keyword_only'), ('value', 'optional'), ('value', 'annotated'), ('definition', 'specification'))),  # noqa: E501
    'viper._modules._SourceLoader': ('implementation', ()),  # noqa: E501
    'viper._modules._WorkspaceImports': ('implementation', ()),  # noqa: E501
    'viper._occurrence.ObservationModel': ('observation', (('selector', 'ordinal'), ('selector', 'field'), ('fields', 'binding'), ('fields', 'outcome'))),  # noqa: E501
    'viper._offload.PublicationError': ('failure', ()),  # noqa: E501
    'viper._offload.PublicationRetryError': ('failure', ()),  # noqa: E501
    'viper._offload.PublicationStatus': ('view', (('fields', 'operation_path'), ('fields', 'status'), ('fields', 'completed'), ('fields', 'total'), ('fields', 'cleaned'), ('fields', 'error'))),  # noqa: E501
    'viper._offload.Operation': ('value', (('value', 'id'), ('storage', 'root'), ('value', 'store'), ('value', 'targets'), ('value', 'status'), ('value', 'refs'), ('value', 'locations'), ('value', 'jobs'), ('value', 'terminals'), ('value', 'published'), ('value', 'cleaned'), ('evidence', 'attempts'), ('value', 'ready_at'), ('value', 'error'))),  # noqa: E501
    'viper._offload.PublicationJob': ('execution', (('source', 'inventory'), ('source', 'source_copy_digest'), ('context', 'status'), ('evidence', 'attempts'), ('context', 'ready_at'), ('storage', 'copies'), ('context', 'error'))),  # noqa: E501
    'viper._offload.PublicationSession': ('execution', ()),  # noqa: E501
    'viper._offload._PublicationWait': ('implementation', ()),  # noqa: E501
    'viper._ontology.ArtifactRef': ('reference', (('source', 'digest'), ('selector', 'selector'))),  # noqa: E501
    'viper._ontology.Definition': ('definition', (('definition', 'purpose'), ('definition', 'implementation'), ('arguments', 'inputs'), ('definition', 'outputs'), ('definition', 'nullable'))),  # noqa: E501
    'viper._ontology.Application': ('application', (('definition', 'definition'), ('arguments', 'arguments'))),  # noqa: E501
    'viper._ontology.Assignment': ('authorization', (('producer', 'scope'), ('arguments', 'calls'))),  # noqa: E501
    'viper._ontology.Execution': ('execution', (('context', 'assignment'), ('context', 'starts'))),  # noqa: E501
    'viper._ontology.Data': ('representation', (('context', 'format'), ('value', 'content'))),  # noqa: E501
    'viper._ontology.Verdict': ('verification', (('evidence', 'decision'), ('fields', 'reason'))),  # noqa: E501
    'viper._ontology.Recording': ('provenance', (('producer', 'run_id'), ('producer', 'attempt_id'), ('producer', 'stage_id'), ('producer', 'measured_at'), ('producer', 'epoch'), ('producer', 'step'), ('evidence', 'evidence'))),  # noqa: E501
    'viper._ontology._Result': ('result', (('producer', 'producer'), ('fields', 'fields'))),  # noqa: E501
    'viper._ontology.Result': ('result', ()),  # noqa: E501
    'viper._ontology.VerificationResult': ('result', ()),  # noqa: E501
    'viper._ontology.History': ('representation', (('producer', 'scope'), ('value', 'observations'))),  # noqa: E501
    'viper._ontology_cloud.Coverage': ('evidence', (('evidence', 'records'), ('evidence', 'bindings'))),  # noqa: E501
    'viper._ontology_pack.PackIndex': ('representation', (('fields', 'payload'), ('evidence', 'records'), ('evidence', 'bindings'))),  # noqa: E501
    'viper._packed_diagnostics.Grouping': ('selector', (('selector', 'offsets'), ('selector', 'indices'), ('selector', 'complement'), ('selector', 'lengths'))),  # noqa: E501
    'viper._portable_bank.Demand': ('authorization', (('context', 'ordinal'), ('context', 'pin'), ('storage', 'root'), ('context', 'fields'), ('arguments', 'bindings'))),  # noqa: E501
    'viper._portable_batch.Call': ('application', (('arguments', 'ordinal'), ('definition', 'plan'), ('source', 'artifact'))),  # noqa: E501
    'viper._portable_batch.ProjectedCall': ('application', (('arguments', 'ordinal'), ('arguments', 'pin'), ('source', 'artifact'), ('arguments', 'fields'), ('arguments', 'bindings'), ('arguments', 'projection'))),  # noqa: E501
    'viper._portable_columns.Column': ('representation', (('value', 'values'), ('value', 'denominator'), ('value', 'axis'))),  # noqa: E501
    'viper._portable_columns.Exact': ('value', (('value', 'numerators'), ('value', 'denominator'))),  # noqa: E501
    'viper._portable_columns.Program': ('definition', (('value', 'output'), ('context', 'route'), ('value', 'operations'), ('value', 'guards'), ('value', 'run'))),  # noqa: E501
    'viper._portable_columns._Node': ('definition', (('behavior', 'op'), ('arguments', 'args'), ('constraints', 'limit'), ('constraints', 'width'))),  # noqa: E501
    'viper._portable_columns._Ratio': ('value', (('value', 'n'), ('value', 'd'))),  # noqa: E501
    'viper._portable_columns._Builder': ('implementation', ()),  # noqa: E501
    'viper._portable_energy._Job': ('application', (('arguments', 'owners'),)),  # noqa: E501
    'viper._portable_energy.Energy': ('implementation', (('behavior', 'count'), ('behavior', 'batch'), ('behavior', 'digit'), ('behavior', 'bound'), ('behavior', 'costs'), ('producer', 'run'))),  # noqa: E501
    'viper._portable_energy.PairMean': ('implementation', (('behavior', 'costs'), ('producer', 'run'))),  # noqa: E501
    'viper._portable_execution._Job': ('application', (('definition', 'plan'), ('source', 'artifact'), ('evidence', 'checker'), ('evidence', 'authorization'), ('arguments', 'purpose'))),  # noqa: E501
    'viper._portable_execution._Execution': ('execution', (('fields', 'result'), ('context', 'exact'), ('evidence', 'trace'), ('context', 'trace_sha256'))),  # noqa: E501
    'viper._portable_execution.Record': ('evidence', (('definition', 'plan'), ('evidence', 'measurement'), ('value', 'numerical'), ('evidence', 'verification'))),  # noqa: E501
    'viper._portable_expression.Input': ('definition', (('definition', 'op'), ('definition', 'role'), ('definition', 'axis'))),  # noqa: E501
    'viper._portable_expression.Mean': ('definition', (('definition', 'op'), ('definition', 'collection_name'), ('definition', 'axis'), ('definition', 'expected_positions'))),  # noqa: E501
    'viper._portable_expression.VectorSub': ('definition', (('definition', 'op'), ('definition', 'left'), ('definition', 'right'))),  # noqa: E501
    'viper._portable_expression.Dot': ('definition', (('definition', 'op'), ('definition', 'left'), ('definition', 'right'))),  # noqa: E501
    'viper._portable_expression.Binary': ('definition', (('definition', 'op'), ('definition', 'left'), ('definition', 'right'))),  # noqa: E501
    'viper._portable_expression.Scale': ('definition', (('definition', 'op'), ('definition', 'factor'), ('definition', 'operand'))),  # noqa: E501
    'viper._portable_gram.Prices': ('implementation', (('behavior', 'integer'), ('behavior', 'native'), ('behavior', 'gather'), ('behavior', 'plane'), ('behavior', 'launch'), ('behavior', 'regroup'))),  # noqa: E501
    'viper._portable_gram.Block': ('implementation', (('behavior', 'width'), ('behavior', 'removed'), ('behavior', 'shift'), ('behavior', 'planes'), ('behavior', 'bound'), ('behavior', 'wide_total'))),  # noqa: E501
    'viper._portable_gram.Moments': ('implementation', (('behavior', 'count'), ('behavior', 'denominator'), ('behavior', 'first'), ('behavior', 'second'))),  # noqa: E501
    'viper._portable_gram._Kernel': ('implementation', (('behavior', 'stream'), ('behavior', 'total'), ('behavior', 'decision'), ('behavior', 'energies'), ('behavior', 'reduction_costs'))),  # noqa: E501
    'viper._portable_gram.Gram': ('implementation', (('behavior', 'addresses'), ('behavior', 'denominator'), ('behavior', 'shift'), ('behavior', 'norm_bound'), ('behavior', 'numerators'))),  # noqa: E501
    'viper._portable_gram.Ordered': ('implementation', (('behavior', 'addresses'), ('behavior', 'weights'), ('behavior', 'batch'))),  # noqa: E501
    'viper._portable_numpy.Unsupported': ('failure', ()),  # noqa: E501
    'viper._portable_numpy.Ref': ('reference', (('value', 'slot'),)),  # noqa: E501
    'viper._portable_numpy.Call': ('application', (('behavior', 'op'), ('arguments', 'args'), ('value', 'options'))),  # noqa: E501
    'viper._portable_numpy.Event': ('execution', (('value', 'kind'), ('value', 'call'), ('constraints', 'shape'))),  # noqa: E501
    'viper._portable_numpy.Observed': ('observation', (('arguments', 'inputs'), ('value', 'named'), ('value', 'events'), ('fields', 'outputs'), ('value', 'specialization'), ('value', 'eager'))),  # noqa: E501
    'viper._portable_numpy.Capture': ('evidence', (('evidence', 'source_sha256'), ('value', 'named'), ('context', 'numpy_version'), ('context', 'framework'), ('context', 'frontend_version'), ('value', 'specialization'), ('arguments', 'inputs'), ('value', 'axis'), ('value', 'operations'), ('fields', 'outputs'), ('fields', 'fields'), ('value', 'observed'))),  # noqa: E501
    'viper._portable_numpy._Array': ('representation', ()),  # noqa: E501
    'viper._portable_plan.Formula': ('definition', (('definition', 'name'), ('definition', 'expression'))),  # noqa: E501
    'viper._portable_plan.InputUse': ('selector', (('selector', 'field'), ('selector', 'role'), ('selector', 'key'), ('selector', 'row'))),  # noqa: E501
    'viper._portable_plan.Plan': ('definition', (('context', 'version'), ('definition', 'rounding'), ('source', 'source'), ('source', 'inventory'), ('evidence', 'checker'), ('definition', 'fields'), ('arguments', 'keys'))),  # noqa: E501
    'viper._portable_planning.Program': ('definition', (('definition', 'nodes'), ('definition', 'roots'), ('behavior', 'factors'))),  # noqa: E501
    'viper._portable_planning.Prices': ('implementation', (('behavior', 'dot'), ('behavior', 'vsub'), ('behavior', 'scalar'))),  # noqa: E501
    'viper._portable_planning.Decision': ('implementation', (('behavior', 'options'), ('behavior', 'costs'), ('behavior', 'winner'))),  # noqa: E501
    'viper._portable_prepared.Prepared': ('implementation', (('behavior', 'decision'), ('behavior', 'denominator'), ('behavior', 'int64'), ('behavior', 'evaluate'), ('behavior', 'dots'))),  # noqa: E501
    'viper._portable_projection.Pin': ('authorization', (('producer', 'run'), ('producer', 'attempt'), ('producer', 'stage'), ('context', 'output'), ('source', 'artifact'), ('source', 'inventory'), ('evidence', 'checker'), ('context', 'interpretation'), ('context', 'axis_field'), ('context', 'label_field'), ('context', 'value_field'), ('context', 'axis'), ('context', 'shape'), ('context', 'label_dtype'), ('context', 'labels_sha256'), ('context', 'values_sha256'), ('context', 'declaration_sha256'))),  # noqa: E501
    'viper._portable_projection.BoundPin': ('authorization', (('context', 'pin'), ('evidence', 'checker'))),  # noqa: E501
    'viper._portable_projection.Selection': ('selector', (('selector', 'restart'), ('selector', 'keys'))),  # noqa: E501
    'viper._portable_projection.Member': ('selector', (('selector', 'restart'), ('selector', 'column'), ('selector', 'label'), ('selector', 'words'))),  # noqa: E501
    'viper._portable_projection.Projection': ('evidence', (('source', 'identity'), ('evidence', 'axis'), ('evidence', 'selection'), ('evidence', 'groups'))),  # noqa: E501
    'viper._portable_projection._Source': ('implementation', (('source', 'identity'), ('behavior', 'tensor'), ('behavior', 'axis'), ('behavior', 'width'), ('behavior', 'labels'), ('behavior', 'words'))),  # noqa: E501
    'viper._portable_radix.Layout': ('representation', (('value', 'mode'), ('value', 'shift'), ('value', 'bulk'), ('value', 'bits'), ('value', 'digits'), ('value', 'bound'), ('storage', 'workspace'), ('value', 'nnz'), ('value', 'visits'))),  # noqa: E501
    'viper._portable_radix.Batch': ('implementation', (('behavior', 'decision'), ('behavior', 'denominator'), ('producer', 'run'))),  # noqa: E501
    'viper._portable_rational_graph._Row': ('representation', (('value', 'axis'), ('value', 'cells'), ('value', 'member'), ('value', 'scaled'), ('value', 'denominator'))),  # noqa: E501
    'viper._portable_rational_graph._Series': ('representation', (('value', 'axis'), ('value', 'items'), ('value', 'coordinates'))),  # noqa: E501
    'viper._portable_rational_graph.Graph': ('definition', (('behavior', 'mode'), ('evidence', 'occurrences'), ('value', 'nodes'), ('value', 'visits'))),  # noqa: E501
    'viper._portable_rational_replay.Request': ('application', (('definition', 'plan'), ('behavior', 'mode'), ('context', 'backend'))),  # noqa: E501
    'viper._portable_rational_replay.Files': ('locator', (('storage', 'binary'), ('source', 'artifact'), ('storage', 'inventory'))),  # noqa: E501
    'viper._portable_rational_replay._Job': ('execution', (('value', 'request'), ('value', 'files'), ('producer', 'authorization'), ('producer', 'purpose'))),  # noqa: E501
    'viper._portable_rational_replay.Result': ('result', (('context', 'route'), ('source', 'projection'), ('evidence', 'trace'), ('value', 'value'), ('value', 'bits'), ('value', 'negative'))),  # noqa: E501
    'viper._portable_rational_replay._Reply': ('result', (('producer', 'authorization'), ('producer', 'execution'), ('producer', 'purpose'), ('value', 'result'))),  # noqa: E501
    'viper._portable_rational_replay.Record': ('evidence', (('value', 'request'), ('value', 'measurement'), ('value', 'verification'))),  # noqa: E501
    'viper._portable_resident.Dot': ('implementation', (('behavior', 'name'), ('behavior', 'left'), ('behavior', 'right'))),  # noqa: E501
    'viper._portable_resident.Shared': ('implementation', (('behavior', 'numerators'), ('behavior', 'denominator'))),  # noqa: E501
    'viper._portable_resident.Program': ('definition', (('definition', 'values'), ('definition', 'evaluate'), ('definition', 'shared'), ('definition', 'project'))),  # noqa: E501
    'viper._portable_results._Session': ('implementation', ()),  # noqa: E501
    'viper._portable_run.MetricEvidence': ('evidence', (('context', 'schema_version'), ('storage', 'path'), ('evidence', 'authorization'), ('evidence', 'calculation'), ('source', 'source'), ('evidence', 'checker'))),  # noqa: E501
    'viper._portable_scalar_inputs.Binding': ('application', (('source', 'sources'), ('definition', 'expression'))),  # noqa: E501
    'viper._portable_scalar_inputs.ExpressionPlan': ('definition', (('context', 'version'), ('arguments', 'bindings'), ('source', 'source'), ('evidence', 'checker'), ('definition', 'expression'))),  # noqa: E501
    'viper._portable_scheduling.Schedule': ('implementation', (('behavior', 'graph'), ('behavior', 'tiles'), ('behavior', 'factors'), ('behavior', 'prices'))),  # noqa: E501
    'viper._portable_scheduling.Attempt': ('execution', (('context', 'tile'), ('context', 'slot'), ('context', 'node'), ('context', 'error'))),  # noqa: E501
    'viper._portable_scheduling.Result': ('result', (('fields', 'fields'), ('fields', 'failed'), ('evidence', 'attempts'), ('fields', 'evictions'), ('fields', 'decision'))),  # noqa: E501
    'viper._portable_screen.Attempt': ('execution', (('producer', 'owner'), ('producer', 'execution'), ('selector', 'path'), ('selector', 'rows'))),  # noqa: E501
    'viper._portable_screen.Device': ('policy', (('value', 'launch'), ('value', 'allow_cpu'), ('value', 'observe'))),  # noqa: E501
    'viper._portable_screen.Witness': ('evidence', ()),  # noqa: E501
    'viper._portable_sharing.Scope': ('authorization', (('producer', 'owner'), ('context', 'workload'), ('evidence', 'authorization'), ('context', 'purpose'), ('producer', 'execution'))),  # noqa: E501
    'viper._portable_sharing.Request': ('application', (('producer', 'scope'), ('arguments', 'calls'), ('arguments', 'batches'))),  # noqa: E501
    'viper._portable_sharing.Source': ('implementation', (('source', 'origin'), ('behavior', 'members'))),  # noqa: E501
    'viper._portable_sharing.Op': ('implementation', (('behavior', 'tag'), ('behavior', 'axis'), ('source', 'source'), ('behavior', 'factor'), ('behavior', 'positions'))),  # noqa: E501
    'viper._portable_sharing.Address': ('selector', (('producer', 'scope'), ('selector', 'call'), ('selector', 'ordinal'), ('selector', 'batch'), ('selector', 'field'), ('selector', 'name'))),  # noqa: E501
    'viper._portable_sharing.Use': ('provenance', (('evidence', 'address'), ('storage', 'path'), ('evidence', 'role'), ('evidence', 'op'))),  # noqa: E501
    'viper._portable_sharing.Node': ('implementation', (('behavior', 'op'), ('behavior', 'children'))),  # noqa: E501
    'viper._portable_sharing.Graph': ('implementation', (('behavior', 'uses'), ('behavior', 'links'), ('behavior', 'nodes'), ('behavior', 'sharing'))),  # noqa: E501
    'viper._portable_tensors.SymbolicOnly': ('implementation', ()),  # noqa: E501
    'viper._portable_trace.Operation': ('implementation', (('behavior', 'tag'), ('behavior', 'children'), ('behavior', 'axis'), ('behavior', 'rows'), ('behavior', 'factor'))),  # noqa: E501
    'viper._portable_trace.Rewrite': ('definition', (('value', 'node'), ('value', 'left'), ('value', 'right'), ('value', 'multiplier'), ('value', 'checks'))),  # noqa: E501
    'viper._portable_trace.Selection': ('evidence', (('behavior', 'rule'), ('constraints', 'limit'), ('constraints', 'prices'), ('evidence', 'alternatives'), ('evidence', 'costs'), ('evidence', 'winner'), ('evidence', 'occurrences'), ('evidence', 'original_nodes'), ('evidence', 'original_roots'), ('evidence', 'signs'))),  # noqa: E501
    'viper._portable_trace.Trace': ('evidence', (('value', 'selection'), ('evidence', 'route'), ('evidence', 'authorization'), ('evidence', 'purpose'), ('producer', 'execution'), ('evidence', 'nodes'), ('evidence', 'uses'), ('evidence', 'roots'), ('evidence', 'visits'))),  # noqa: E501
    'viper._portable_tree.Constant': ('definition', (('definition', 'op'), ('definition', 'value'))),  # noqa: E501
    'viper._portable_tree.ScalarInput': ('definition', (('definition', 'op'), ('definition', 'binding'))),  # noqa: E501
    'viper._portable_tree.Binary': ('definition', (('definition', 'op'), ('definition', 'left'), ('definition', 'right'))),  # noqa: E501
    'viper._portable_tree.Power': ('definition', (('definition', 'op'), ('definition', 'base'), ('definition', 'exponent'))),  # noqa: E501
    'viper._portable_tree.Select': ('definition', (('definition', 'op'), ('definition', 'binding'), ('definition', 'positions'))),  # noqa: E501
    'viper._portable_tree.Index': ('definition', (('definition', 'op'), ('source', 'source'), ('definition', 'index'))),  # noqa: E501
    'viper._portable_tree.VectorInput': ('definition', (('definition', 'op'), ('definition', 'axis'), ('definition', 'binding'))),  # noqa: E501
    'viper._portable_tree.Tabulate': ('definition', (('definition', 'op'), ('definition', 'axis'), ('definition', 'cells'))),  # noqa: E501
    'viper._portable_tree.Coordinate': ('definition', (('definition', 'op'), ('definition', 'vector'), ('definition', 'name'))),  # noqa: E501
    'viper._portable_tree.Coordinates': ('definition', (('definition', 'op'), ('definition', 'vector'))),  # noqa: E501
    'viper._portable_tree.Map': ('definition', (('definition', 'op'), ('source', 'source'), ('definition', 'body'))),  # noqa: E501
    'viper._portable_tree.ZipWith': ('definition', (('definition', 'op'), ('definition', 'left'), ('definition', 'right'), ('definition', 'body'))),  # noqa: E501
    'viper._portable_tree.Reduce': ('definition', (('definition', 'op'), ('source', 'source'))),  # noqa: E501
    'viper._portable_types.Rational': ('representation', (('value', 'numerator'), ('value', 'denominator'))),  # noqa: E501
    'viper._portable_types.Expression': ('definition', ()),  # noqa: E501
    'viper._portable_wide.Dot': ('implementation', (('behavior', 'span'), ('behavior', 'left'), ('behavior', 'right'), ('behavior', 'direct'))),  # noqa: E501
    'viper._progress.Reporter': ('implementation', ()),  # noqa: E501
    'viper._rate_compiler.RatePlan': ('definition', (('behavior', 'fn'), ('definition', 'spec'), ('constraints', 'contract'), ('definition', 'identity'), ('evidence', 'checker'), ('arguments', 'columns'))),  # noqa: E501
    'viper._rational_spec.RationalPlan': ('definition', (('behavior', 'fn'), ('definition', 'spec'), ('definition', 'packet'), ('evidence', 'proof'), ('definition', 'identity'), ('evidence', 'checker'), ('source', 'source_digest'), ('constraints', 'bindings'), ('constraints', 'same_result'), ('arguments', 'arguments'))),  # noqa: E501
    'viper._registered.RegisteredPlan': ('definition', (('definition', 'spec'), ('definition', 'identity'), ('evidence', 'checker'), ('source', 'source'))),  # noqa: E501
    'viper._result.Clustering': ('value', (('fields', 'assignments'), ('fields', 'centers'), ('fields', 'inertia'), ('fields', 'iterations'), ('fields', 'converged'))),  # noqa: E501
    'viper._result.Bounded': ('value', (('fields', 'lower'), ('fields', 'upper'), ('constraints', 'bits'))),  # noqa: E501
    'viper._result.Selected': ('view', ()),  # noqa: E501
    'viper._schema.ProtocolModel': ('representation', ()),  # noqa: E501
    'viper._source.RunFetcher': ('implementation', ()),  # noqa: E501
    'viper._storage_locks.PayloadLocks': ('implementation', ()),  # noqa: E501
    'viper._storage_locks.WorkflowReaders': ('implementation', ()),  # noqa: E501
    'viper._storage_registry.StorageRegistryError': ('failure', ()),  # noqa: E501
    'viper._storage_registry.StorageRegistry': ('implementation', ()),  # noqa: E501
    'viper._subprocess.Popen': ('implementation', ()),  # noqa: E501
    'viper._terminal.RestoreError': ('failure', ()),  # noqa: E501
    'viper._torch_runtime.TorchRuntime': ('implementation', ()),  # noqa: E501
    'viper._verification.attempt._StageSnapshot': ('implementation', ()),  # noqa: E501
    'viper._verification.metrics._BenchmarkMeasurement': ('view', (('evidence', 'verification'), ('source', 'citation'), ('evidence', 'value'), ('constraints', 'comparator'), ('evidence', 'passed'))),  # noqa: E501
    'viper._verification.storage.RecordResolver': ('implementation', ()),  # noqa: E501
    'viper._verification.storage._FileReader': ('implementation', ()),  # noqa: E501
    'viper._verification.storage._ExecutableSourceReader': ('implementation', ()),  # noqa: E501
    'viper._verification.storage._FilePathReader': ('implementation', ()),  # noqa: E501
    'viper._verified_cache.VerifiedObjectCache': ('implementation', (('storage', 'root'),)),  # noqa: E501
    'viper._workers.diagnostic._Call': ('application', (('arguments', 'function'), ('arguments', 'args'), ('arguments', 'binding'), ('arguments', 'zero'))),  # noqa: E501
    'viper._workers.file_access.StageFileAccessError': ('failure', ()),  # noqa: E501
    'viper._workers.file_access.StageFileAccessObserver': ('implementation', ()),  # noqa: E501
    'viper._workers.objects.LiveOutputObjects': ('implementation', ()),  # noqa: E501
    'viper._workspace_save.SaveResult': ('result', (('value', 'status'), ('fields', 'resident'), ('fields', 'unsaved'), ('fields', 'queued'), ('fields', 'pending_operations'), ('storage', 'incomplete_operations'), ('storage', 'handoff_operation'), ('fields', 'ontology_records'), ('fields', 'ontology_bindings'))),  # noqa: E501
    'viper._workspace_save.WorkspaceStatus': ('observation', (('storage', 'root'), ('storage', 'destination'), ('fields', 'snapshots'), ('fields', 'resident'), ('fields', 'unsaved'), ('fields', 'active_operations'), ('fields', 'pending_operations'), ('fields', 'failed_operations'), ('fields', 'ontology_records'), ('fields', 'ontology_bindings'), ('fields', 'ontology_unsaved_records'), ('fields', 'ontology_unsaved_bindings'))),  # noqa: E501
    'viper._workspace_save._SavePlan': ('execution', (('fields', 'resident'), ('fields', 'unsaved'), ('fields', 'snapshots'), ('fields', 'pending'), ('fields', 'local_terminals'))),  # noqa: E501
    'viper.api.APIModel': ('representation', ()),  # noqa: E501
    'viper.api.ViperFailure': ('failure', (('value', 'status'), ('definition', 'operation'), ('producer', 'origin'), ('value', 'code'), ('value', 'message'), ('value', 'details'), ('value', 'warnings'))),  # noqa: E501
    'viper.api.ViperError': ('failure', ()),  # noqa: E501
    'viper.api.SuccessModel': ('representation', (('value', 'status'), ('definition', 'operation'), ('value', 'warnings'))),  # noqa: E501
    'viper.api.Response': ('result', (('definition', 'operation'), ('fields', 'result'))),  # noqa: E501
    'viper.api.StageValidation': ('result', (('definition', 'operation'), ('storage', 'path'), ('fields', 'stage_kind'))),  # noqa: E501
    'viper.api.ValidateRunSpecSuccess': ('result', (('definition', 'operation'), ('storage', 'path'), ('producer', 'run_id'), ('fields', 'stage_ids'))),  # noqa: E501
    'viper.api.StageInputSelection': ('selector', (('selector', 'name'), ('selector', 'run_path'), ('producer', 'stage_id'), ('selector', 'artifact_name'))),  # noqa: E501
    'viper.api.FreezeStagePlanSuccess': ('result', (('definition', 'operation'), ('producer', 'run_id'), ('fields', 'stage_spec'), ('fields', 'run_spec'), ('fields', 'reference'), ('fields', 'publication_path'))),  # noqa: E501
    'viper.api.RunCompletion': ('result', (('definition', 'operation'), ('producer', 'run_id'), ('producer', 'attempt_id'), ('value', 'resolved_run'), ('value', 'journal'), ('value', 'reference'), ('storage', 'publication_path'))),  # noqa: E501
    'viper.api.ExecuteBenchmarkSuccess': ('result', (('definition', 'operation'), ('fields', 'result'), ('fields', 'result_path'), ('fields', 'publication_path'))),  # noqa: E501
    'viper.api.VerifyRunSuccess': ('result', (('definition', 'operation'), ('producer', 'run_id'), ('fields', 'run_status'), ('fields', 'successful_attempt_id'), ('fields', 'stage_ids'), ('fields', 'measurement_count'))),  # noqa: E501
    'viper.api.VerifyBenchmarkSuccess': ('result', (('definition', 'operation'), ('fields', 'benchmark_id'), ('producer', 'run_id'), ('fields', 'benchmark_status'), ('fields', 'confirmation_attempt_id'))),  # noqa: E501
    'viper.api.SchemaSuccess': ('result', (('definition', 'operation'), ('selector', 'name'), ('fields', 'json_schema'))),  # noqa: E501
    'viper.api.CapabilitiesSuccess': ('result', (('definition', 'operation'), ('fields', 'protocol_version'), ('fields', 'operations'), ('fields', 'schemas'), ('fields', 'execution_backends'), ('fields', 'stage_kinds'), ('fields', 'authoring_vocabulary'))),  # noqa: E501
    'viper.api.InitWorkspaceSuccess': ('result', (('definition', 'operation'), ('fields', 'repository_root'), ('storage', 'files'))),  # noqa: E501
    'viper.api.LocalRunPath': ('locator', (('context', 'kind'), ('storage', 'path'))),  # noqa: E501
    'viper.api.ViperCloudRunReference': ('locator', (('context', 'kind'), ('storage', 'uri'))),  # noqa: E501
    'viper.api.IndexedRunReference': ('reference', (('selector', 'kind'), ('selector', 'run_id'))),  # noqa: E501
    'viper.api.ArtifactPolicySuccess': ('result', (('definition', 'operation'), ('source', 'artifact'), ('fields', 'preference'))),  # noqa: E501
    'viper.api._Operation': ('signature', ()),  # noqa: E501
    'viper.artifact_loaders.ArtifactLoaderError': ('failure', ()),  # noqa: E501
    'viper.artifact_loaders.ArtifactLoaderWorkerContext': ('execution', (('context', 'workspace_root'), ('context', 'loader'), ('context', 'loader_path'), ('context', 'artifact_name'), ('context', 'members'), ('producer', 'run'), ('context', 'result_path'))),  # noqa: E501
    'viper.artifact_values.StageArtifactRef': ('reference', (('producer', 'stage_id'), ('selector', 'artifact_name'))),  # noqa: E501
    'viper.artifact_values.ArtifactPointer': ('reference', (('context', 'schema_version'), ('producer', 'run'), ('source', 'artifact'), ('source', 'benchmark_result'))),  # noqa: E501
    'viper.artifact_values.ResolvedSingleFileArtifact': ('evidence', (('context', 'kind'), ('evidence', 'relative_path'), ('storage', 'file'))),  # noqa: E501
    'viper.artifact_values.ResolvedBundleArtifact': ('evidence', (('context', 'kind'), ('evidence', 'relative_path'), ('evidence', 'members'))),  # noqa: E501
    'viper.artifact_values.Readable': ('signature', ()),  # noqa: E501
    'viper.artifact_values._FileObject': ('evidence', (('source', 'identity'), ('evidence', '_opener'))),  # noqa: E501
    'viper.artifact_values.Artifact': ('view', (('source', '_input'), ('producer', '_run_id'), ('value', '_value'))),  # noqa: E501
    'viper.artifact_values._Reader': ('view', (('source', '_file'),)),  # noqa: E501
    'viper.artifact_values.ReadInputs': ('view', ()),  # noqa: E501
    'viper.artifacts.ArtifactLocalCopy': ('locator', (('storage', 'location'), ('storage', 'state'))),  # noqa: E501
    'viper.artifacts.ArtifactMemberStorage': ('locator', (('storage', 'file'), ('storage', 'offload_allowed_by_policy'), ('storage', 'local'), ('storage', 'remote'))),  # noqa: E501
    'viper.artifacts.ArtifactStorageStatus': ('view', (('storage', 'workspace'), ('source', 'artifact'), ('fields', 'preference'), ('fields', 'default_offload'), ('fields', 'members'))),  # noqa: E501
    'viper.authoring.StageDraftOutputRef': ('selector', (('producer', 'producer'), ('selector', 'output_name'))),  # noqa: E501
    'viper.authoring.ExternalInputDraft': ('definition', (('definition', 'name'), ('storage', 'path'), ('definition', 'data_role'))),  # noqa: E501
    'viper.authoring.InputBinding': ('application', (('arguments', 'name'), ('source', 'source'))),  # noqa: E501
    'viper.authoring.BaseSpecDraft': ('definition', (('context', 'kind'), ('definition', 'outputs'), ('definition', 'env'))),  # noqa: E501
    'viper.authoring.DownloadSpecDraft': ('definition', (('context', 'kind'), ('arguments', 'inputs'), ('definition', 'http'), ('constraints', 'policy'))),  # noqa: E501
    'viper.authoring.ComputationDraft': ('definition', (('context', 'kind'), ('definition', 'implementation'), ('arguments', 'config'), ('definition', 'metrics'), ('definition', 'reuse'), ('definition', 'file_access'), ('arguments', 'inputs'), ('definition', 'input_roots'), ('definition', 'objective'), ('definition', 'eval_id'), ('definition', 'split_inputs'))),  # noqa: E501
    'viper.authoring.StageDraft': ('definition', (('definition', 'spec'), ('producer', 'stage_id'))),  # noqa: E501
    'viper.authoring.FactorDraft': ('definition', (('definition', 'levels'), ('definition', 'factor_id'))),  # noqa: E501
    'viper.authoring.VariantDraft': ('definition', (('definition', 'levels'), ('definition', 'stages'), ('definition', 'estimator'), ('definition', 'variant_id'))),  # noqa: E501
    'viper.authoring.ExperimentDraft': ('definition', (('definition', 'experiment_id'), ('definition', 'factors'), ('definition', 'variants'), ('definition', 'replicates'))),  # noqa: E501
    'viper.authoring.RunPlanDraft': ('definition', (('context', 'schema_version'), ('producer', 'run_id'), ('definition', 'experiment'), ('definition', 'variant'), ('definition', 'replicate'), ('definition', 'benchmark'), ('source', 'source'), ('definition', 'env'), ('definition', 'reproducibility'), ('definition', 'execution_policy'))),  # noqa: E501
    'viper.authoring.Draft': ('value', ()),  # noqa: E501
    'viper.authoring._Resolved': ('value', ()),  # noqa: E501
    'viper.authoring.Factor': ('definition', (('definition', 'factor_id'), ('definition', 'levels'))),  # noqa: E501
    'viper.authoring._ParamSchema': ('implementation', ()),  # noqa: E501
    'viper.authoring.Param': ('definition', ()),  # noqa: E501
    'viper.authoring.FactorConfig': ('definition', ()),  # noqa: E501
    'viper.authoring.FrozenPlanFiles': ('value', (('producer', 'run'), ('value', 'reference'), ('storage', 'files'), ('value', 'publication_path'))),  # noqa: E501
    'viper.authoring.StageSelectionError': ('failure', ()),  # noqa: E501
    'viper.benchmark.MetricCriterion': ('definition', (('definition', 'metric_id'), ('definition', 'comparison'), ('definition', 'threshold'))),  # noqa: E501
    'viper.benchmark._SavedInput': ('definition', (('producer', 'run'), ('source', 'artifact'), ('definition', 'benchmark_result'), ('storage', 'path'), ('definition', 'data_role'))),  # noqa: E501
    'viper.benchmark.BenchmarkDraft': ('definition', (('definition', 'benchmark_id'), ('definition', 'eval_id'), ('definition', 'test'), ('definition', 'splits'), ('definition', 'metrics'), ('definition', 'criteria'), ('definition', 'execution_count'))),  # noqa: E501
    'viper.benchmark.BenchmarkSpec': ('definition', (('context', 'schema_version'), ('definition', 'benchmark_id'), ('definition', 'eval_id'), ('definition', 'test'), ('definition', 'splits'), ('definition', 'metric_ids'), ('definition', 'criteria'), ('definition', 'execution_count'))),  # noqa: E501
    'viper.benchmark.ArtifactComparisonReceipt': ('verification', (('source', 'artifact'), ('evidence', 'candidate_stage'), ('evidence', 'confirmation_stage'), ('evidence', 'candidate_digest'), ('evidence', 'confirmation_digest'))),  # noqa: E501
    'viper.benchmark.BenchmarkMetricResult': ('result', (('definition', 'metric_id'), ('fields', 'candidate_citation'), ('fields', 'confirmation_citation'), ('fields', 'candidate_verification'), ('fields', 'confirmation_verification'), ('fields', 'candidate_value'), ('fields', 'confirmation_value'), ('fields', 'matched'), ('fields', 'criterion'))),  # noqa: E501
    'viper.benchmark.BenchmarkResult': ('result', (('context', 'schema_version'), ('fields', 'benchmark'), ('producer', 'run'), ('fields', 'confirmation'), ('fields', 'artifacts'), ('fields', 'metrics'), ('fields', 'status'), ('producer', 'completed_at'))),  # noqa: E501
    'viper.benchmarks.Member': ('evidence', (('producer', 'run_id'), ('context', 'seed'), ('storage', 'receipt'), ('evidence', 'sha256'), ('definition', 'specification'), ('selector', 'benchmark_id'), ('evidence', 'status'), ('value', 'scores'))),  # noqa: E501
    'viper.benchmarks.Result': ('result', (('evidence', 'members'), ('selector', 'metric'), ('definition', 'reduction'), ('value', 'exact'), ('value', 'value'))),  # noqa: E501
    'viper.benchmarks.Promotion': ('provenance', (('selector', 'name'), ('source', 'previous'), ('evidence', 'result'))),  # noqa: E501
    'viper.benchmarks._Audit': ('verification', ()),  # noqa: E501
    'viper.catalog.CatalogRun': ('view', (('producer', 'run'), ('producer', 'run_id'), ('fields', 'experiment_id'), ('fields', 'variant_id'), ('fields', 'replicate_id'), ('fields', 'status'), ('fields', 'source_commit'), ('fields', 'env_sha256'), ('fields', 'reproducibility_sha256'), ('fields', 'benchmark_id'), ('evidence', 'verification'), ('producer', 'completed_at'))),  # noqa: E501
    'viper.catalog.CatalogFile': ('selector', (('source', 'snapshot'), ('storage', 'file'))),  # noqa: E501
    'viper.catalog.CatalogArtifact': ('view', (('producer', 'run'), ('producer', 'run_id'), ('producer', 'stage_id'), ('selector', 'artifact_name'), ('context', 'kind'), ('fields', 'data_role'), ('storage', 'files'), ('source', 'citation'))),  # noqa: E501
    'viper.catalog.CatalogMeasurement': ('observation', (('producer', 'run'), ('evidence', 'measurement'), ('source', 'citation'), ('producer', 'run_id'), ('producer', 'attempt_id'), ('producer', 'stage_id'), ('definition', 'metric_id'), ('fields', 'value'), ('selector', 'position'), ('producer', 'epoch'), ('producer', 'step'), ('producer', 'origin'), ('producer', 'measured_at'), ('evidence', 'observation'))),  # noqa: E501
    'viper.catalog.CatalogBenchmark': ('view', (('fields', 'result'), ('producer', 'run'), ('fields', 'benchmark_id'), ('fields', 'status'), ('fields', 'metrics'))),  # noqa: E501
    'viper.catalog.CatalogResult': ('view', (('source', 'run'), ('fields', 'outputs'), ('fields', 'latest_measurements'), ('fields', 'measurement_count'), ('fields', 'benchmarks'))),  # noqa: E501
    'viper.catalog._RunQueryContext': ('execution', (('selector', 'tags'), ('context', 'experiment_id'), ('context', 'variant_ids'), ('context', 'run_ids'), ('constraints', 'completed_before'), ('constraints', 'completed_after'), ('selector', 'newest_first'), ('fields', 'run_path'), ('context', 'limit'), ('context', 'cursor'))),  # noqa: E501
    'viper.catalog.RunQuery': ('application', (('arguments', 'replicate_ids'), ('arguments', 'statuses'), ('arguments', 'source_commit'), ('arguments', 'env_sha256'), ('arguments', 'reproducibility_sha256'), ('arguments', 'benchmark_id'), ('arguments', 'input_sha256'), ('arguments', 'artifact_sha256'))),  # noqa: E501
    'viper.catalog.ArtifactQuery': ('application', (('arguments', 'stage_ids'), ('arguments', 'artifact_names'), ('arguments', 'data_roles'), ('source', 'sha256'), ('fields', 'path'), ('selector', 'kind'), ('arguments', 'source_commit'))),  # noqa: E501
    'viper.catalog.MeasurementQuery': ('application', (('arguments', 'run_ids'), ('arguments', 'stage_ids'), ('arguments', 'metric_ids'), ('arguments', 'input_sha256'), ('arguments', 'env_sha256'), ('arguments', 'minimum'), ('arguments', 'maximum'), ('arguments', 'origins'))),  # noqa: E501
    'viper.catalog.BenchmarkQuery': ('application', (('arguments', 'benchmark_ids'), ('arguments', 'statuses'), ('arguments', 'metric_ids'), ('arguments', 'source_commit'), ('arguments', 'env_sha256'), ('arguments', 'input_sha256'), ('arguments', 'artifact_sha256'))),  # noqa: E501
    'viper.catalog.CatalogPage': ('view', (('fields', 'items'), ('fields', 'next_cursor'))),  # noqa: E501
    'viper.catalog.CatalogRefreshResult': ('result', (('fields', 'database'), ('source', 'sha256'), ('fields', 'accepted'), ('fields', 'rejected'))),  # noqa: E501
    'viper.catalog.CatalogScanResult': ('result', (('fields', 'journal_references'), ('fields', 'already_indexed'), ('fields', 'terminal_files'), ('fields', 'unregistered'), ('fields', 'unjournaled'))),  # noqa: E501
    'viper.catalog.CatalogRunSource': ('view', (('fields', 'reference'), ('fields', 'verified'), ('fields', 'reuse_candidates'))),  # noqa: E501
    'viper.catalog._InvalidCatalog': ('failure', ()),  # noqa: E501
    'viper.catalog.Catalog': ('implementation', ()),  # noqa: E501
    'viper.cli.CliParseError': ('failure', ()),  # noqa: E501
    'viper.cli.ViperArgumentParser': ('implementation', ()),  # noqa: E501
    'viper.cli._StageInputAction': ('implementation', ()),  # noqa: E501
    'viper.cloud.PublicationTarget': ('locator', (('storage', 'repository'), ('storage', 'destination'), ('storage', 'google_project_id'), ('storage', 'gcp_service_account'))),  # noqa: E501
    'viper.cloud.ViperCloud': ('implementation', ()),  # noqa: E501
    'viper.config.Config': ('implementation', (('context', 'schema_version'),)),  # noqa: E501
    'viper.config.BuildConfig': ('policy', ()),  # noqa: E501
    'viper.config.EmbedConfig': ('policy', ()),  # noqa: E501
    'viper.config.TrainConfig': ('policy', ()),  # noqa: E501
    'viper.config.EvalConfig': ('policy', ()),  # noqa: E501
    'viper.config.MetricConfig': ('policy', ()),  # noqa: E501
    'viper.config.HttpConfig': ('policy', ()),  # noqa: E501
    'viper.config.DiagnosticConfig': ('policy', ()),  # noqa: E501
    'viper.config.ConfigTypeRef': ('signature', (('producer', 'owner'), ('storage', 'path'), ('constraints', 'symbol'), ('source', 'sha256'), ('constraints', 'bytes'), ('constraints', 'definition_sha256'), ('constraints', 'schema_sha256'))),  # noqa: E501
    'viper.evidence.VerificationError': ('failure', ()),  # noqa: E501
    'viper.evidence.VerificationPolicy': ('verification', (('evidence', 'trusted_source_repositories'),)),  # noqa: E501
    'viper.evidence.MetricExecutionReceipt': ('evidence', (('context', 'schema_version'), ('producer', 'run_id'), ('producer', 'attempt_id'), ('definition', 'metric_id'), ('producer', 'stage_id'), ('evidence', 'purpose'), ('evidence', 'implementation'), ('evidence', 'config_type'), ('arguments', 'config'), ('arguments', 'dependencies'), ('evidence', 'startup'), ('evidence', 'execution_context'), ('evidence', 'python_env'), ('evidence', 'value'), ('producer', 'started_at'), ('producer', 'completed_at'), ('evidence', 'outcome'))),  # noqa: E501
    'viper.evidence.MetricVerificationReceipt': ('verification', (('context', 'schema_version'), ('source', 'citation'), ('evidence', 'production'), ('evidence', 'recomputation'), ('constraints', 'comparator'), ('evidence', 'passed'), ('producer', 'completed_at'))),  # noqa: E501
    'viper.evidence.VerifiedSnapshotFile': ('evidence', (('evidence', 'reference'), ('storage', 'local_path'))),  # noqa: E501
    'viper.evidence.VerifiedArtifact': ('evidence', (('source', 'artifact'), ('storage', 'files'), ('evidence', 'data_role'), ('evidence', 'references'))),  # noqa: E501
    'viper.evidence.VerifiedRunPlan': ('evidence', (('producer', 'run'), ('evidence', 'reference'), ('evidence', 'experiment'), ('evidence', 'variant'), ('evidence', 'benchmark'), ('evidence', 'stages'))),  # noqa: E501
    'viper.evidence.VerifiedProducerRun': ('evidence', (('evidence', 'result'), ('definition', 'plan'), ('evidence', 'attempts'), ('evidence', 'resolved_stages'))),  # noqa: E501
    'viper.evidence.VerifiedRunResult': ('evidence', (('evidence', 'measurements'), ('evidence', 'measurement_references'), ('arguments', 'inputs'), ('evidence', 'reuse'), ('evidence', 'attempt_stages'), ('evidence', 'attempt_inputs'), ('evidence', 'attempt_reuse'))),  # noqa: E501
    'viper.evidence.VerifiedBenchmarkResult': ('evidence', (('evidence', 'result'), ('producer', 'run'), ('evidence', 'confirmation'), ('evidence', 'confirmation_stages'), ('evidence', 'confirmation_measurements'))),  # noqa: E501
    'viper.execution._attempt._AttemptAllocation': ('authorization', (('definition', 'plan'), ('context', 'stages'), ('context', 'previous_reference'), ('context', 'verified_previous'), ('context', 'previous_attempts'), ('context', 'established_downloads'), ('producer', 'attempt_id'), ('storage', 'workspace'), ('context', 'journal'))),  # noqa: E501
    'viper.execution._export._RecordingFetcher': ('implementation', ()),  # noqa: E501
    'viper.execution._export._BundleFetcher': ('implementation', ()),  # noqa: E501
    'viper.execution._metric.MetricExecutionError': ('failure', ()),  # noqa: E501
    'viper.execution._metric.MetricWorkerContext': ('execution', (('context', 'schema_version'), ('context', 'repository_root'), ('producer', 'run'), ('producer', 'attempt_id'), ('producer', 'stage_id'), ('producer', 'stage'), ('definition', 'metric'), ('context', 'purpose'), ('context', 'member_names'), ('context', 'targets'), ('arguments', 'dependencies'), ('context', 'result_path'), ('context', 'reader_store'))),  # noqa: E501
    'viper.execution._promotion.CopyRequest': ('application', (('context', 'schema_version'), ('arguments', 'repository_root'), ('source', 'inventory'), ('constraints', 'hosts'), ('storage', 'destination'), ('arguments', 'limits'), ('arguments', 'trusted_source_repositories'))),  # noqa: E501
    'viper.execution._promotion_journal._Progress': ('implementation', (('context', 'schema_version'), ('behavior', 'operation_sha256'), ('storage', 'copies'), ('behavior', 'versions'))),  # noqa: E501
    'viper.execution._promotion_journal.PublicationJournal': ('implementation', ()),  # noqa: E501
    'viper.execution._promotion_transfer.TransferSpace': ('value', ()),  # noqa: E501
    'viper.execution._recovery.AbandonedAttempt': ('execution', (('producer', 'attempt_id'), ('storage', 'path'), ('context', 'raw'), ('context', 'entries'), ('context', 'purpose'), ('definition', 'plan'), ('producer', 'attempt'))),  # noqa: E501
    'viper.execution._restore._PlannedFile': ('value', (('value', 'selector'), ('value', 'reference'), ('storage', 'destination'))),  # noqa: E501
    'viper.execution._stage.StageExecutionError': ('failure', ()),  # noqa: E501
    'viper.execution._stage.StageProcessInterrupted': ('failure', ()),  # noqa: E501
    'viper.execution._stage.StageWorkerContext': ('execution', (('context', 'schema_version'), ('context', 'repository_root'), ('context', 'run_spec_path'), ('context', 'binding'), ('context', 'implementation'), ('context', 'plan_identity'), ('context', 'experiment_identity'), ('context', 'result_path'), ('context', 'physical_inputs'), ('context', 'input_identities'), ('context', 'result_streams'), ('context', 'producer_inputs'), ('context', 'targets'), ('context', 'reader_store'))),  # noqa: E501
    'viper.execution._stage.StageWorkerResult': ('result', (('fields', 'execution_context'), ('fields', 'python_env'), ('fields', 'startup'), ('producer', 'invocation'), ('fields', 'error'))),  # noqa: E501
    'viper.execution._stage.StageProcessResult': ('result', (('fields', 'command'), ('fields', 'artifacts'), ('fields', 'publication_sources'), ('fields', 'execution_context'), ('fields', 'python_env'), ('fields', 'startup'), ('producer', 'invocation'), ('fields', 'stdout'), ('fields', 'stderr'))),  # noqa: E501
    'viper.execution.errors.RunError': ('failure', ()),  # noqa: E501
    'viper.execution.errors.RunAdmissionError': ('failure', ()),  # noqa: E501
    'viper.execution.errors.RunPromotionError': ('failure', ()),  # noqa: E501
    'viper.execution.errors.BenchmarkExecutionError': ('failure', ()),  # noqa: E501
    'viper.execution.errors.RunExportError': ('failure', ()),  # noqa: E501
    'viper.execution.results.RunRegistration': ('evidence', (('evidence', 'operation_path'), ('evidence', 'sources'))),  # noqa: E501
    'viper.execution.results._RunOutputs': ('view', (('producer', 'reference'), ('storage', 'root'), ('constraints', 'trusted_source_repositories'), ('selector', 'names'))),  # noqa: E501
    'viper.execution.results.RunExecutionResult': ('result', (('fields', 'record'), ('fields', 'reference'), ('storage', 'path'), ('fields', 'journal_path'), ('fields', 'latest_attempt'), ('fields', 'publication_path'), ('fields', '_run_id'), ('context', '_outputs'))),  # noqa: E501
    'viper.execution.results.RunBundleEntry': ('representation', (('storage', 'path'), ('value', 'bytes'), ('source', 'sha256'), ('source', 'source'))),  # noqa: E501
    'viper.execution.results.RunBundleSnapshot': ('representation', (('source', 'source_sha256'), ('value', 'members'))),  # noqa: E501
    'viper.execution.results.RunBundleManifest': ('representation', (('context', 'schema_version'), ('value', 'root_run'), ('value', 'entries'), ('value', 'snapshots'))),  # noqa: E501
    'viper.execution.results.RunExportResult': ('result', (('fields', 'bundle_path'), ('fields', 'manifest_sha256'), ('fields', 'file_count'), ('fields', 'total_bytes'))),  # noqa: E501
    'viper.execution.results.ConfirmationRunResult': ('result', (('producer', 'attempt'), ('fields', 'attempt_reference'), ('fields', 'attempt_path'), ('fields', 'journal_path'))),  # noqa: E501
    'viper.execution.results.BenchmarkExecutionResult': ('result', (('fields', 'record'), ('fields', 'reference'), ('storage', 'path'), ('fields', 'publication_path'))),  # noqa: E501
    'viper.execution.results.ExperimentRunFailure': ('failure', (('value', 'code'), ('value', 'message'))),  # noqa: E501
    'viper.execution.results.ExperimentRunResult': ('result', (('fields', 'variant_id'), ('fields', 'replicate_id'), ('producer', 'run_id'), ('fields', 'run_spec_path'), ('fields', 'status'), ('fields', 'result'), ('fields', 'failure'), ('fields', 'skip_reason'))),  # noqa: E501
    'viper.execution.results.ExperimentExecutionResult': ('result', (('fields', 'runs'), ('fields', 'publication_path'))),  # noqa: E501
    'viper.experiments.FactorSpec': ('definition', (('definition', 'factor_id'), ('definition', 'levels'))),  # noqa: E501
    'viper.experiments.ExperimentSpec': ('definition', (('context', 'schema_version'), ('definition', 'experiment_id'), ('definition', 'factors'), ('definition', 'variant_ids'), ('definition', 'replicates'), ('definition', 'metrics'))),  # noqa: E501
    'viper.experiments.VariantSpec': ('definition', (('context', 'schema_version'), ('definition', 'experiment_id'), ('definition', 'variant_id'), ('definition', 'levels'), ('definition', 'config_digests'))),  # noqa: E501
    'viper.gcs._DigestWriter': ('implementation', ()),  # noqa: E501
    'viper.gcs.GcsProvider': ('implementation', ()),  # noqa: E501
    'viper.http.HttpOrigin': ('value', (('value', 'scheme'), ('value', 'host'), ('value', 'port'))),  # noqa: E501
    'viper.http.EnvSecretRef': ('locator', (('context', 'kind'), ('storage', 'variable'), ('storage', 'header'), ('storage', 'prefix'), ('storage', 'authorized_origins'))),  # noqa: E501
    'viper.http.HttpRequestSpec': ('definition', (('context', 'kind'), ('definition', 'method'), ('storage', 'url'), ('definition', 'headers'), ('context', 'version'), ('definition', 'expected_body_sha256'), ('definition', 'expected_body_bytes'), ('definition', 'credentials'))),  # noqa: E501
    'viper.http.HttpRetrievalPolicy': ('policy', (('constraints', 'allowed_schemes'), ('constraints', 'allowed_hosts'), ('constraints', 'allowed_ports'), ('constraints', 'accepted_statuses'), ('constraints', 'max_redirects'), ('constraints', 'max_body_bytes'), ('constraints', 'timeout_seconds'), ('constraints', 'request_scope'), ('constraints', 'allow_https_cross_origin_redirects'), ('constraints', 'inactivity_timeout_seconds'))),  # noqa: E501
    'viper.http.ExternalExecutableSpec': ('definition', (('definition', 'executable_id'), ('definition', 'command'), ('source', 'sha256'), ('definition', 'bytes'))),  # noqa: E501
    'viper.http.BuiltinHttpImplementationSpec': ('definition', (('context', 'kind'), ('definition', 'id'), ('definition', 'executables'))),  # noqa: E501
    'viper.http.WorkspaceHttpImplementationSpec': ('definition', (('context', 'kind'), ('definition', 'id'), ('definition', 'implementation'), ('definition', 'config_type'), ('arguments', 'config'), ('definition', 'executables'))),  # noqa: E501
    'viper.http.ObservedHttpResponse': ('observation', (('fields', 'response_url'), ('fields', 'status'), ('fields', 'response_headers'))),  # noqa: E501
    'viper.http.ResolvedHttpImplementation': ('value', (('definition', 'spec'), ('value', 'executable_paths'))),  # noqa: E501
    'viper.http.ResolvedHttpRetrieval': ('value', (('value', 'input_name'), ('arguments', 'request'), ('value', 'http'), ('value', 'response'), ('value', 'body'), ('producer', 'started_at'), ('producer', 'completed_at'))),  # noqa: E501
    'viper.http.HttpRetrievalError': ('failure', ()),  # noqa: E501
    'viper.http.HttpContext': ('execution', (('arguments', 'request'), ('context', 'credential'), ('storage', 'workspace'), ('storage', 'destination'), ('constraints', 'policy'), ('arguments', 'config'), ('context', 'executables'))),  # noqa: E501
    'viper.http.HttpResult': ('result', (('fields', 'body'), ('fields', 'response'))),  # noqa: E501
    'viper.http.CustomHttpDraft': ('definition', (('definition', 'implementation'), ('arguments', 'config'), ('definition', 'executables'))),  # noqa: E501
    'viper.http.HttpDefinition': ('definition', (('definition', 'id'), ('definition', 'config_type'), ('definition', 'executables'))),  # noqa: E501
    'viper.http.HttpCallable': ('implementation', ()),  # noqa: E501
    'viper.http._BorrowedTransport': ('implementation', ()),  # noqa: E501
    'viper.huggingface.HuggingFaceProvider': ('implementation', ()),  # noqa: E501
    'viper.inputs.ExternalInputRef': ('locator', (('context', 'kind'), ('source', 'source'), ('storage', 'data_role'))),  # noqa: E501
    'viper.inputs.ResolvedExternalInputRef': ('locator', (('context', 'kind'), ('source', 'source'), ('storage', 'file'), ('storage', 'data_role'))),  # noqa: E501
    'viper.inputs.StoredInputRef': ('locator', (('context', 'kind'), ('storage', 'pointer'), ('storage', 'path'), ('storage', 'data_role'), ('storage', 'materialization'))),  # noqa: E501
    'viper.inputs.ResolvedProducerInputRef': ('reference', (('context', 'kind'), ('producer', 'producer'), ('selector', 'name'), ('source', 'pointer'))),  # noqa: E501
    'viper.inputs.VerifiedDownloadSource': ('evidence', (('producer', 'run_id'), ('producer', 'attempt_id'), ('producer', 'stage_id'), ('evidence', 'stage_receipt'), ('evidence', 'input_name'), ('arguments', 'request'), ('evidence', 'body'))),  # noqa: E501
    'viper.inputs.DownloadSourceNode': ('provenance', (('evidence', 'node_id'), ('context', 'kind'))),  # noqa: E501
    'viper.inputs.DownloadSourceEdge': ('provenance', (('source', 'source'), ('evidence', 'target'), ('evidence', 'relation'))),  # noqa: E501
    'viper.inputs.DownloadSourceClosureReceipt': ('provenance', (('context', 'schema_version'), ('evidence', 'roots'), ('evidence', 'nodes'), ('evidence', 'edges'))),  # noqa: E501
    'viper.inspection.InspectionError': ('failure', ()),  # noqa: E501
    'viper.inspection.Change': ('view', (('storage', 'path'), ('context', 'kind'), ('fields', 'left'), ('fields', 'right'))),  # noqa: E501
    'viper.inspection.Comparison': ('view', (('fields', 'left_run_id'), ('fields', 'right_run_id'), ('fields', 'changes'))),  # noqa: E501
    'viper.inspection.AttemptJournalStatus': ('view', (('storage', 'path'), ('fields', 'entry_count'), ('fields', 'state'), ('fields', 'event'), ('fields', 'recorded_at'), ('fields', 'details'))),  # noqa: E501
    'viper.inspection.LineageNode': ('provenance', (('evidence', 'node_id'), ('context', 'kind'), ('evidence', 'data_role'), ('storage', 'path'), ('evidence', 'reuse_key_sha256'), ('definition', 'metric_id'), ('source', 'citation'), ('fields', 'implementation'))),  # noqa: E501
    'viper.inspection.LineageEdge': ('provenance', (('source', 'source'), ('evidence', 'target'), ('evidence', 'relation'), ('selector', 'field'), ('arguments', 'argument'))),  # noqa: E501
    'viper.inspection.RunLineage': ('provenance', (('producer', 'run_id'), ('evidence', 'nodes'), ('evidence', 'edges'))),  # noqa: E501
    'viper.journal.JournalEntry': ('observation', (('fields', 'sequence'), ('fields', 'state'), ('fields', 'recorded_at'), ('fields', 'event'), ('fields', 'details'))),  # noqa: E501
    'viper.journal.DurableJournal': ('implementation', ()),  # noqa: E501
    'viper.journals.JournalSettings': ('policy', (('constraints', 'enabled'), ('constraints', 'authored_by'), ('constraints', 'timeout_seconds'))),  # noqa: E501
    'viper.journals.JournalPassage': ('view', (('fields', 'text'), ('fields', 'byte_start'), ('fields', 'section'), ('fields', 'fields'))),  # noqa: E501
    'viper.journals.JournalPublicationResult': ('result', (('source', 'source'), ('fields', 'assertions'), ('fields', 'vectors'), ('fields', 'skipped'))),  # noqa: E501
    'viper.journals.JournalEncodingResult': ('result', (('fields', 'encoder'), ('fields', 'values'), ('fields', 'encodings'))),  # noqa: E501
    'viper.knowledge.DiagnosticSignature': ('signature', (('context', 'schema_version'), ('producer', 'run'), ('producer', 'stage_id'), ('constraints', 'components'), ('constraints', 'created_at'))),  # noqa: E501
    'viper.knowledge.JournalEvidence': ('view', (('context', 'kind'), ('fields', 'reference'), ('source', 'citation'))),  # noqa: E501
    'viper.knowledge.JournalSource': ('view', (('fields', 'document'), ('fields', 'byte_start'), ('fields', 'byte_end'), ('fields', 'text_sha256'), ('fields', 'section'), ('fields', 'fields'))),  # noqa: E501
    'viper.knowledge.JournalAssertion': ('view', (('context', 'schema_version'), ('fields', 'assertion_id'), ('context', 'kind'), ('fields', 'text'), ('evidence', 'evidence'), ('fields', 'status'), ('fields', 'authored_by'), ('fields', 'created_at'), ('fields', 'reviewed_by'), ('fields', 'reviewed_at'), ('source', 'source'))),  # noqa: E501
    'viper.knowledge.DiagnosticVectorView': ('view', (('context', 'kind'), ('fields', 'view_id'), ('context', 'version'), ('fields', 'metric_ids'), ('fields', 'dimensions'), ('fields', 'distance'))),  # noqa: E501
    'viper.knowledge.JournalEncoderSpec': ('definition', (('definition', 'model_id'), ('definition', 'revision'), ('definition', 'pooling'), ('definition', 'normalization'), ('definition', 'prompt'), ('definition', 'truncation'), ('definition', 'max_tokens'), ('definition', 'dimensions'), ('definition', 'device'), ('definition', 'dtype'), ('definition', 'attention'), ('definition', 'threads'), ('definition', 'transformers_version'), ('definition', 'torch_version'), ('definition', 'python_version'), ('definition', 'platform'), ('definition', 'tokenizers_version'), ('definition', 'safetensors_version'), ('storage', 'files'))),  # noqa: E501
    'viper.knowledge.JournalEncoding': ('view', (('fields', 'text_sha256'), ('fields', 'encoder_sha256'), ('fields', 'token_count'))),  # noqa: E501
    'viper.knowledge.JournalVectorView': ('view', (('context', 'kind'), ('fields', 'view_id'), ('context', 'version'), ('fields', 'embedder'), ('fields', 'dimensions'), ('fields', 'distance'))),  # noqa: E501
    'viper.knowledge.KnowledgeVector': ('view', (('context', 'schema_version'), ('fields', 'view'), ('source', 'source'), ('fields', 'values'), ('fields', 'created_at'), ('context', 'encoding'))),  # noqa: E501
    'viper.knowledge.KnowledgeRecordEnvelope': ('representation', (('context', 'schema_version'), ('value', 'record_kind'), ('value', 'value'))),  # noqa: E501
    'viper.knowledge.KnowledgeManifest': ('view', (('context', 'schema_version'), ('fields', 'record'), ('fields', 'previous'), ('fields', 'published_at'))),  # noqa: E501
    'viper.knowledge.KnowledgePublicationResult': ('result', (('fields', 'record'), ('fields', 'manifest'))),  # noqa: E501
    'viper.knowledge.DiagnosticQuery': ('application', (('context', 'kind'), ('arguments', 'runs'), ('arguments', 'stage_ids'), ('arguments', 'metric_ids'), ('arguments', 'limit'), ('arguments', 'cursor'))),  # noqa: E501
    'viper.knowledge.AssertionQuery': ('application', (('context', 'kind'), ('arguments', 'kinds'), ('arguments', 'statuses'), ('arguments', 'evidence_kinds'), ('arguments', 'limit'), ('arguments', 'cursor'))),  # noqa: E501
    'viper.knowledge.SimilarityQuery': ('application', (('context', 'kind'), ('arguments', 'view_id'), ('arguments', 'view_version'), ('arguments', 'values'), ('arguments', 'metric_ids'), ('arguments', 'assertion_statuses'), ('arguments', 'limit'))),  # noqa: E501
    'viper.knowledge.CatalogKnowledgeRecord': ('view', (('fields', 'reference'), ('fields', 'record'))),  # noqa: E501
    'viper.knowledge.SimilarityMatch': ('view', (('source', 'source'), ('fields', 'vector'), ('fields', 'distance'))),  # noqa: E501
    'viper.knowledge.KnowledgeStore': ('implementation', ()),  # noqa: E501
    'viper.mcp.MCPAdapter': ('implementation', ()),  # noqa: E501
    'viper.metrics.FloatComparator': ('verification', (('evidence', 'mode'), ('constraints', 'tolerance'))),  # noqa: E501
    'viper.metrics.MetricDependency': ('signature', (('source', 'source'), ('constraints', 'name'), ('constraints', 'data_role'))),  # noqa: E501
    'viper.metrics.MetricSpec': ('definition', (('context', 'schema_version'), ('definition', 'signature'), ('definition', 'metric_id'), ('definition', 'implementation'), ('definition', 'config_type'), ('arguments', 'config'), ('definition', 'mode'), ('arguments', 'dependencies'), ('constraints', 'comparator'))),  # noqa: E501
    'viper.metrics.ResolvedMetricDependency': ('evidence', (('evidence', 'dependency'), ('storage', 'files'))),  # noqa: E501
    'viper.metrics._StageRecording': ('evidence', (('definition', 'metric_id'), ('source', 'ref'), ('evidence', 'observation'), ('selector', 'position'), ('definition', 'named'))),  # noqa: E501
    'viper.metrics.MetricError': ('failure', ()),  # noqa: E501
    'viper.metrics._MetricInputs': ('execution', (('arguments', 'config'), ('arguments', 'inputs'), ('fields', 'artifacts'))),  # noqa: E501
    'viper.metrics.MetricDefinition': ('definition', (('definition', 'metric_id'), ('definition', 'mode'), ('definition', 'joint'), ('definition', 'specification'), ('constraints', 'requires'), ('constraints', 'same_result'))),  # noqa: E501
    'viper.metrics.StatefulMetric': ('implementation', ()),  # noqa: E501
    'viper.metrics.MetricHandle': ('implementation', ()),  # noqa: E501
    'viper.metrics.MeasurementSink': ('implementation', ()),  # noqa: E501
    'viper.metrics.MetricDraft': ('definition', (('definition', 'implementation'), ('arguments', 'config'), ('arguments', 'dependencies'), ('constraints', 'comparator'))),  # noqa: E501
    'viper.metrics.MetricObjectiveDraft': ('definition', (('definition', 'metric'), ('definition', 'direction'))),  # noqa: E501
    'viper.metrics.MetricCriterionDraft': ('definition', (('definition', 'metric'), ('definition', 'comparison'), ('definition', 'threshold'))),  # noqa: E501
    'viper.metrics.MetricObjectiveSpec': ('definition', (('definition', 'metric_id'), ('definition', 'direction'))),  # noqa: E501
    'viper.ontology.PublicationError': ('failure', ()),  # noqa: E501
    'viper.ontology.Records': ('implementation', ()),  # noqa: E501
    'viper.outputs.EntitySpec': ('signature', (('constraints', 'profile'), ('constraints', 'bank_type'), ('constraints', 'value_type'), ('constraints', 'key_field'), ('constraints', 'shared_field'), ('constraints', 'row_field'), ('arguments', 'dependencies'))),  # noqa: E501
    'viper.outputs.OutputDraft': ('signature', (('context', 'kind'), ('storage', 'path'), ('constraints', 'loader'), ('constraints', 'data_role'), ('constraints', 'entity'))),  # noqa: E501
    'viper.outputs.OutputSpec': ('signature', (('context', 'kind'), ('storage', 'path'), ('constraints', 'relative_path'), ('constraints', 'loader'), ('constraints', 'data_role'), ('constraints', 'entity'))),  # noqa: E501
    'viper.preflight.PreflightCheck': ('verification', (('evidence', 'code'), ('evidence', 'status'), ('evidence', 'target'), ('evidence', 'message'))),  # noqa: E501
    'viper.preflight.PreflightReport': ('view', (('producer', 'run_id'), ('fields', 'checks'))),  # noqa: E501
    'viper.publication.MetricCitation': ('reference', (('context', 'kind'), ('selector', 'metric_id'), ('evidence', 'reference'), ('definition', 'definition'), ('context', 'year'))),  # noqa: E501
    'viper.publication.ResultCitation': ('reference', (('context', 'kind'), ('selector', 'metric_id'), ('selector', 'field'), ('evidence', 'reference'), ('value', 'value'), ('definition', 'definition'), ('producer', 'run_id'), ('source', 'source_commit'), ('context', 'year'), ('evidence', 'evidence_status'))),  # noqa: E501
    'viper.publication._Claim': ('view', (('definition', 'plan'), ('evidence', 'scope'), ('source', 'result'), ('evidence', 'verification'), ('evidence', 'origin_checker'), ('fields', 'rows'))),  # noqa: E501
    'viper.publication.Paper': ('implementation', ()),  # noqa: E501
    'viper.randomness.PythonRNGState': ('value', (('context', 'version'), ('value', 'internal_state'), ('value', 'gaussian_cache'))),  # noqa: E501
    'viper.randomness.PCG64GeneratorState': ('value', (('value', 'state'), ('value', 'inc'), ('value', 'has_uint32'), ('value', 'uinteger'))),  # noqa: E501
    'viper.randomness.LegacyNumPyRNGState': ('value', (('value', 'keys'), ('value', 'position'), ('value', 'has_gaussian'), ('value', 'cached_gaussian'))),  # noqa: E501
    'viper.randomness.JaxKeyState': ('value', (('value', 'implementation'), ('value', 'words'))),  # noqa: E501
    'viper.randomness.MainProcessRNGState': ('value', (('value', 'python'), ('value', 'numpy_generators'), ('value', 'numpy_legacy'), ('value', 'torch_cpu'), ('value', 'torch_cuda'), ('value', 'jax_keys'))),  # noqa: E501
    'viper.references.GitSource': ('locator', (('context', 'kind'), ('storage', 'repository'), ('storage', 'commit'))),  # noqa: E501
    'viper.references.GitFileRef': ('locator', (('storage', 'path'),)),  # noqa: E501
    'viper.references.LocalStageResultSnapshotRef': ('locator', (('context', 'kind'), ('storage', 'workspace'), ('storage', 'store'), ('storage', 'commit'))),  # noqa: E501
    'viper.references.HuggingFaceStageResultSnapshotRef': ('locator', (('context', 'kind'), ('storage', 'repository'), ('storage', 'commit'), ('storage', 'repo_type'))),  # noqa: E501
    'viper.references.GcsStageResultSnapshotRef': ('locator', (('context', 'kind'), ('storage', 'bucket'), ('storage', 'prefix'), ('producer', 'owner'), ('storage', 'workspace'), ('storage', 'revision'))),  # noqa: E501
    'viper.references.StoredFile': ('locator', (('storage', 'snapshot'), ('selector', 'path'))),  # noqa: E501
    'viper.references._FileIdentity': ('representation', (('source', 'sha256'), ('value', 'bytes'))),  # noqa: E501
    'viper.references.CallableRef': ('reference', (('storage', 'path'), ('source', 'symbol'), ('source', 'sha256'), ('source', 'bytes'))),  # noqa: E501
    'viper.references.ResolvedFileRef': ('locator', (('storage', 'stored_at'),)),  # noqa: E501
    'viper.references.SnapshotFileRef': ('locator', (('storage', 'path'),)),  # noqa: E501
    'viper.references.StageResultRef': ('reference', (('producer', 'stage_id'), ('source', 'snapshot'), ('source', 'resolved_spec'))),  # noqa: E501
    'viper.references.Document': ('locator', (('context', 'kind'),)),  # noqa: E501
    'viper.repository.InitError': ('failure', ()),  # noqa: E501
    'viper.repository.InitConflict': ('failure', ()),  # noqa: E501
    'viper.repository.RepositorySettings': ('policy', (('context', 'schema_version'),)),  # noqa: E501
    'viper.repository.RootError': ('failure', ()),  # noqa: E501
    'viper.repository.PathError': ('failure', ()),  # noqa: E501
    'viper.restoration.RestoredFile': ('value', (('storage', 'path'), ('value', 'status'))),  # noqa: E501
    'viper.restoration.RestoredArtifact': ('value', (('value', 'selector'), ('storage', 'files'))),  # noqa: E501
    'viper.restoration.RestoreResult': ('result', (('producer', 'run'), ('fields', 'artifacts'))),  # noqa: E501
    'viper.resume.DataLoaderConfiguration': ('value', (('value', 'workers'), ('value', 'prefetch_factor'), ('value', 'persistent_workers'), ('value', 'in_order'))),  # noqa: E501
    'viper.resume.DataLoaderResumeState': ('value', (('value', 'configuration'), ('value', 'state_dict'))),  # noqa: E501
    'viper.resume.ResumeState': ('value', (('context', 'schema_version'), ('value', 'optimizer_state'), ('value', 'main_process_rng'), ('value', 'dataloader'), ('value', 'data_state'))),  # noqa: E501
    'viper.retention.RunFileEvictionError': ('failure', ()),  # noqa: E501
    'viper.reuse.ReuseFileIdentity': ('representation', (('value', 'relative_path'),)),  # noqa: E501
    'viper.reuse.ReuseInputIdentity': ('value', (('value', 'input_name'), ('value', 'data_role'), ('storage', 'files'))),  # noqa: E501
    'viper.reuse.StageReuseKey': ('value', (('context', 'schema_version'), ('producer', 'stage_id'), ('value', 'stage_sha256'), ('arguments', 'inputs'), ('value', 'seed'), ('value', 'env_sha256'), ('value', 'reproducibility_sha256'), ('value', 'metric_sha256s'))),  # noqa: E501
    'viper.reuse.ReusedStageFile': ('locator', (('selector', 'artifact_name'), ('source', 'source'), ('storage', 'target'))),  # noqa: E501
    'viper.reuse.ReusedMetricEvidence': ('provenance', (('definition', 'metric_id'), ('evidence', 'measurement'), ('evidence', 'verification'))),  # noqa: E501
    'viper.reuse.StageReuseReceipt': ('provenance', (('context', 'schema_version'), ('selector', 'key'), ('evidence', 'source_run'), ('evidence', 'source_attempt'), ('evidence', 'source_stage'), ('storage', 'files'), ('evidence', 'metrics'), ('producer', 'completed_at'))),  # noqa: E501
    'viper.reuse.ExecutedStageCompletion': ('execution', (('context', 'kind'), ('source', 'source'), ('context', 'env'), ('context', 'execution_context'), ('context', 'startup'), ('producer', 'invocation'), ('context', 'command'))),  # noqa: E501
    'viper.reuse.ReusedStageCompletion': ('provenance', (('context', 'kind'), ('evidence', 'receipt'), ('evidence', 'lockfile'))),  # noqa: E501
    'viper.reuse.StageReuseCandidate': ('provenance', (('selector', 'key'), ('evidence', 'source_run'), ('evidence', 'source_attempt'), ('producer', 'attempt_id'), ('evidence', 'source_stage'), ('producer', 'completed_at'))),  # noqa: E501
    'viper.roles.DataRole': ('value', ()),  # noqa: E501
    'viper.runs.AttemptFailure': ('failure', (('value', 'code'), ('producer', 'stage_id'), ('value', 'message'), ('value', 'occurred_at'))),  # noqa: E501
    'viper.runs.RunAttempt': ('execution', (('context', 'schema_version'), ('producer', 'attempt_id'), ('context', 'purpose'), ('context', 'status'), ('producer', 'started_at'), ('producer', 'completed_at'), ('context', 'resolved_stages'), ('context', 'invocations'), ('context', 'journal'), ('context', 'measurement_files'), ('context', 'metric_verification_files'), ('context', 'log_files'), ('context', 'failure'))),  # noqa: E501
    'viper.runs.RunStageRef': ('reference', (('producer', 'stage_id'), ('definition', 'spec'), ('source', 'sha256'), ('source', 'bytes'))),  # noqa: E501
    'viper.runs.RunPlan': ('definition', (('context', 'schema_version'), ('producer', 'run_id'), ('definition', 'experiment_id'), ('definition', 'variant_id'), ('definition', 'replicate_id'), ('definition', 'benchmark_id'), ('definition', 'seed'), ('source', 'source'), ('definition', 'env'), ('definition', 'reproducibility'), ('definition', 'execution_policy'), ('definition', 'stages'), ('definition', 'estimator'))),  # noqa: E501
    'viper.runs.RunResult': ('result', (('context', 'schema_version'), ('definition', 'spec'), ('fields', 'status'), ('evidence', 'attempts'), ('fields', 'successful_attempt_id'), ('producer', 'completed_at'))),  # noqa: E501
    'viper.runs.ExternalRun': ('provenance', (('context', 'schema_version'), ('producer', 'original_id'), ('source', 'source'), ('arguments', 'seed'), ('arguments', 'config'), ('context', 'status'), ('context', 'completed_at'), ('value', 'reported_metrics'), ('evidence', 'evidence'))),  # noqa: E501
    'viper.runtime.GCEProvisioningRef': ('reference', (('context', 'kind'), ('source', 'project'), ('selector', 'name'), ('source', 'id'))),  # noqa: E501
    'viper.runtime.PythonDistributionObservation': ('observation', (('selector', 'name'), ('context', 'version'), ('storage', 'root'))),  # noqa: E501
    'viper.runtime.PythonEnvironmentDiagnosis': ('policy', (('constraints', 'interpreter'), ('constraints', 'python_version'), ('constraints', 'search_paths'), ('constraints', 'distributions'))),  # noqa: E501
    'viper.runtime.PythonEnvironmentError': ('failure', ()),  # noqa: E501
    'viper.runtime.CUDAComputeSpec': ('definition', (('definition', 'model'), ('definition', 'count'))),  # noqa: E501
    'viper.runtime.NumPyRandomnessSpec': ('definition', (('definition', 'generators'), ('definition', 'capture_legacy_global'))),  # noqa: E501
    'viper.runtime.TorchDeterminismSpec': ('definition', (('definition', 'deterministic_algorithms'), ('definition', 'deterministic_warn_only'), ('definition', 'cudnn_deterministic'), ('definition', 'cudnn_benchmark'), ('definition', 'cublas_workspace_config'))),  # noqa: E501
    'viper.runtime.TorchPrecisionSpec': ('definition', (('definition', 'float32_matmul_precision'), ('definition', 'cudnn_allow_tf32'), ('definition', 'autocast_dtype'))),  # noqa: E501
    'viper.runtime.ParallelismSpec': ('definition', (('definition', 'process_count'), ('definition', 'torch_intraop_threads'), ('definition', 'torch_interop_threads'), ('definition', 'dataloader'))),  # noqa: E501
    'viper.runtime.ReproducibilitySpec': ('policy', (('constraints', 'determinism'), ('constraints', 'precision'), ('constraints', 'parallelism'), ('constraints', 'numpy_randomness'), ('constraints', 'jax_keys'), ('constraints', 'framework'))),  # noqa: E501
    'viper.runtime.NumPyReproducibilitySpec': ('policy', (('constraints', 'framework'), ('constraints', 'threads'), ('constraints', 'numpy_randomness'), ('constraints', 'jax_keys'))),  # noqa: E501
    'viper.runtime.JaxReproducibilitySpec': ('policy', (('constraints', 'framework'), ('constraints', 'deterministic_algorithms'), ('constraints', 'matmul_precision'), ('constraints', 'enable_x64'), ('constraints', 'threefry_partitionable'), ('constraints', 'threads'), ('constraints', 'numpy_randomness'), ('constraints', 'jax_keys'))),  # noqa: E501
    'viper.runtime.GeneratorInitializationReceipt': ('evidence', (('evidence', 'family'), ('evidence', 'seed'), ('evidence', 'name'), ('evidence', 'device_index'), ('evidence', 'state_sha256'), ('evidence', 'jax_implementation'))),  # noqa: E501
    'viper.runtime.PythonEnvSpec': ('definition', (('definition', 'python_version'), ('definition', 'distributions'))),  # noqa: E501
    'viper.runtime.GCEEnvironment': ('definition', (('context', 'kind'), ('definition', 'provisioning'), ('definition', 'machine_type'), ('definition', 'compute'), ('definition', 'lockfile'), ('definition', 'python_env'))),  # noqa: E501
    'viper.runtime.LocalEnvironment': ('definition', (('context', 'kind'), ('definition', 'compute'), ('definition', 'lockfile'), ('definition', 'python_env'))),  # noqa: E501
    'viper.runtime.TorchCUDAControls': ('policy', (('constraints', 'linalg_library'), ('constraints', 'blas_library'), ('constraints', 'nvidia_tf32_override'), ('constraints', 'torch_allow_tf32_cublas_override'))),  # noqa: E501
    'viper.runtime.RuntimeControlsReceipt': ('evidence', (('evidence', 'backend'), ('evidence', 'cuda'), ('evidence', 'deterministic_algorithms'), ('evidence', 'deterministic_warn_only'), ('evidence', 'cudnn_deterministic'), ('evidence', 'cudnn_benchmark'), ('evidence', 'cudnn_allow_tf32'), ('evidence', 'float32_matmul_precision'), ('evidence', 'torch_intraop_threads'), ('evidence', 'torch_interop_threads'), ('evidence', 'autocast_enabled'), ('evidence', 'autocast_dtype'))),  # noqa: E501
    'viper.runtime.JaxRuntimeControlsReceipt': ('evidence', (('evidence', 'framework'), ('evidence', 'backend'), ('evidence', 'matmul_precision'), ('evidence', 'enable_x64'), ('evidence', 'threefry_partitionable'), ('evidence', 'default_prng_impl'), ('evidence', 'random_seed_offset'), ('evidence', 'disable_jit'), ('evidence', 'enable_compilation_cache'))),  # noqa: E501
    'viper.runtime.ProcessStartupReceipt': ('execution', (('context', 'env'), ('context', 'observed_controls'), ('context', 'reproducibility'), ('context', 'generators'))),  # noqa: E501
    'viper.runtime.GCEHostContext': ('execution', (('context', 'provider'), ('context', 'project_id'), ('context', 'provisioning'), ('context', 'machine_type'), ('context', 'zone'), ('context', 'guest_os_name'), ('context', 'guest_os_version'), ('context', 'kernel_release'))),  # noqa: E501
    'viper.runtime.LocalHostContext': ('execution', (('context', 'provider'), ('context', 'operating_system'), ('context', 'release'), ('context', 'architecture'))),  # noqa: E501
    'viper.runtime.CPUContext': ('execution', (('context', 'architecture'), ('context', 'model'), ('context', 'instruction_features'))),  # noqa: E501
    'viper.runtime.CUDADeviceContext': ('execution', (('context', 'ordinal'), ('context', 'model'), ('context', 'compute_capability_major'), ('context', 'compute_capability_minor'), ('context', 'memory_bytes'))),  # noqa: E501
    'viper.runtime.CUDABackendContext': ('execution', (('context', 'gpu_devices'), ('context', 'nvidia_driver_version'), ('context', 'pytorch_cuda_version'), ('context', 'cudnn_version'), ('context', 'jax_platform_version'))),  # noqa: E501
    'viper.runtime.NativeLibraryContext': ('execution', (('context', 'implementation'), ('context', 'version'))),  # noqa: E501
    'viper.runtime.NativeThreadPoolContext': ('execution', (('context', 'threads'),)),  # noqa: E501
    'viper.runtime.NumericalRuntimeContext': ('execution', (('context', 'python_version'), ('context', 'pytorch_version'), ('context', 'numpy_version'), ('context', 'blas'), ('context', 'lapack'), ('context', 'native_thread_pools'), ('context', 'framework'), ('context', 'jax_version'), ('context', 'jaxlib_version'))),  # noqa: E501
    'viper.runtime.ExecutionContext': ('execution', (('context', 'host'), ('context', 'cpu'), ('context', 'backend'), ('context', 'numerical_runtime'))),  # noqa: E501
    'viper.runtime.RuntimeInitialization': ('execution', (('context', 'numpy_generators'), ('context', 'jax_keys'), ('context', 'generators'))),  # noqa: E501
    'viper.serialization.UniqueKeySafeLoader': ('representation', ()),  # noqa: E501
    'viper.specifications.BooleanRates': ('definition', (('storage', 'root'), ('source', 'module'), ('behavior', 'exporter'), ('definition', 'definition'), ('evidence', 'sha256'))),  # noqa: E501
    'viper.specifications._Contract': ('signature', (('arguments', 'inputs'), ('fields', 'fields'), ('definition', 'tables'), ('evidence', 'theorem'))),  # noqa: E501
    'viper.specifications.RationalSpec': ('definition', (('storage', 'root'), ('source', 'module'), ('definition', 'definition'), ('constraints', 'inputs'), ('evidence', 'sha256'), ('source', 'imports'))),  # noqa: E501
    'viper.stages._StageMetrics': ('view', ()),  # noqa: E501
    'viper.stages.StageContext': ('execution', (('arguments', 'config'), ('arguments', 'inputs'), ('fields', 'outputs'), ('context', 'metrics'), ('context', 'numpy_generators'), ('context', 'jax_keys'))),  # noqa: E501
    'viper.stages.StageImplementationRef': ('reference', (('arguments', 'dependencies'),)),  # noqa: E501
    'viper.stages.StageContextBinding': ('evidence', (('context', 'schema_version'), ('producer', 'run_id'), ('producer', 'attempt_id'), ('producer', 'stage_id'), ('evidence', 'config_type'), ('evidence', 'config_digest'), ('arguments', 'inputs'), ('evidence', 'outputs'), ('evidence', 'metric_ids'), ('evidence', 'numpy_generator_names'), ('evidence', 'jax_key_names'))),  # noqa: E501
    'viper.stages.StageFileAccessReceipt': ('evidence', (('context', 'schema_version'), ('evidence', 'reads'), ('evidence', 'writes'))),  # noqa: E501
    'viper.stages.StageInvocationReceipt': ('evidence', (('evidence', 'implementation'), ('evidence', 'context'), ('evidence', 'context_digest'), ('producer', 'started_at'), ('producer', 'completed_at'), ('evidence', 'outcome'), ('evidence', 'file_access'))),  # noqa: E501
    'viper.stages.StageApplication': ('application', (('context', 'kind'), ('context', 'schema_version'), ('arguments', 'env'), ('arguments', 'metric_ids'), ('arguments', 'outputs'))),  # noqa: E501
    'viper.stages.DownloadApplication': ('application', (('context', 'kind'), ('arguments', 'inputs'), ('arguments', 'http'), ('constraints', 'policy'))),  # noqa: E501
    'viper.stages.ComputationApplication': ('application', (('arguments', 'implementation'), ('arguments', 'config_type'), ('arguments', 'reuse'), ('arguments', 'file_access'), ('arguments', 'inputs'), ('arguments', 'input_roots'))),  # noqa: E501
    'viper.stages._BuildOrDiagnosticApplication': ('application', (('context', 'kind'), ('arguments', 'config'))),  # noqa: E501
    'viper.stages.EmbedApplication': ('application', (('context', 'kind'), ('arguments', 'objective'), ('arguments', 'config'))),  # noqa: E501
    'viper.stages.TrainApplication': ('application', (('context', 'kind'), ('arguments', 'metric_ids'), ('arguments', 'objective'), ('arguments', 'config'))),  # noqa: E501
    'viper.stages.EvalApplication': ('application', (('context', 'kind'), ('arguments', 'eval_id'), ('arguments', 'metric_ids'), ('arguments', 'objective'), ('arguments', 'split_inputs'), ('arguments', 'config'))),  # noqa: E501
    'viper.stages.StageResult': ('result', (('context', 'schema_version'), ('context', 'kind'), ('arguments', 'application'), ('fields', 'artifacts'), ('producer', 'completed_at'))),  # noqa: E501
    'viper.stages.DownloadResult': ('result', (('context', 'kind'), ('fields', 'env'), ('fields', 'execution_context'), ('fields', 'retrievals'))),  # noqa: E501
    'viper.stages.ComputationResult': ('result', (('context', 'kind'), ('fields', 'completion'), ('arguments', 'inputs'), ('fields', 'download_source_closure'))),  # noqa: E501
    'viper.stages.StageDefinition': ('definition', (('context', 'kind'), ('definition', 'config_type'))),  # noqa: E501
    'viper.stages.StageDefinitionError': ('failure', ()),  # noqa: E501
    'viper.storage.LocalStoreError': ('failure', ()),  # noqa: E501
    'viper.storage.StorageConfigurationError': ('failure', ()),  # noqa: E501
    'viper.storage.StorageSettings': ('policy', (('storage', 'destination'), ('storage', 'repository'), ('constraints', 'offload'))),  # noqa: E501
    'viper.storage.TransferLimits': ('policy', (('constraints', 'staging_bytes'), ('constraints', 'cache_bytes'), ('constraints', 'connections'))),  # noqa: E501
    'viper.storage.ArtifactStore': ('implementation', ()),  # noqa: E501
    'viper.test_impact.TestSelection': ('value', (('value', 'tests'), ('value', 'unresolved'))),  # noqa: E501
    'viper.verification._ProofWalk': ('implementation', ()),  # noqa: E501
    'viper.verification._StageContext': ('execution', (('producer', 'run_id'), ('producer', 'attempt_id'), ('producer', 'stage'))),  # noqa: E501
    'viper.verification._VerifiedProducerCache': ('implementation', ()),  # noqa: E501
    'viper.verification.VerificationSession': ('implementation', ()),  # noqa: E501
    'viper.worker.WorkerError': ('failure', ()),  # noqa: E501
    'viper.worker.WorkerOutcome': ('result', (('fields', 'value'), ('fields', 'error'))),  # noqa: E501
    'viper.worker.WorkerRequest': ('application', (('arguments', 'workspace_root'), ('arguments', 'working_directory'), ('arguments', 'context_path'), ('arguments', 'command'), ('arguments', 'environment'), ('constraints', 'timeout_seconds'))),  # noqa: E501
    'viper.worker.WorkerResult': ('result', (('fields', 'command'), ('producer', 'started_at'), ('producer', 'completed_at'), ('fields', 'returncode'), ('fields', 'stdout'), ('fields', 'stderr'))),  # noqa: E501
    'viper.workspace.WorkspaceError': ('failure', ()),  # noqa: E501
    'viper.workspace.RunWorkspaceLock': ('implementation', (('storage', 'path'), ('behavior', '_descriptor'))),  # noqa: E501
    'viper.workspace.AttemptWorkspace': ('implementation', (('storage', 'root'),)),  # noqa: E501
}

PRODUCTS = frozenset((
    'viper._cloud.GcsRepository',
    'viper._cloud.HuggingFaceRepository',
    'viper._cloud.SnapshotCopy',
    'viper._cloud.ViperCloudDestination',
    'viper._diagnostic.DiagnosticReceipt',
    'viper._diagnostic.Execution',
    'viper._diagnostic.Invocation',
    'viper._entity_resolution.MetricInput',
    'viper._gcs_progress.GcsProgressEvent',
    'viper._graph.PromotionInventory',
    'viper._occurrence.ObservationModel',
    'viper._offload.Operation',
    'viper._offload.PublicationJob',
    'viper._offload.PublicationStatus',
    'viper._ontology.Application',
    'viper._ontology.ArtifactRef',
    'viper._ontology.Assignment',
    'viper._ontology.Definition',
    'viper._ontology.Execution',
    'viper._ontology.History',
    'viper._ontology.Recording',
    'viper._ontology.Verdict',
    'viper._ontology._Result',
    'viper._portable_bank.Demand',
    'viper._portable_batch.Call',
    'viper._portable_batch.ProjectedCall',
    'viper._portable_energy.Energy',
    'viper._portable_energy.PairMean',
    'viper._portable_execution.Record',
    'viper._portable_execution._Execution',
    'viper._portable_execution._Job',
    'viper._portable_expression.Binary',
    'viper._portable_expression.Input',
    'viper._portable_expression.Mean',
    'viper._portable_expression.Scale',
    'viper._portable_gram.Block',
    'viper._portable_plan.Formula',
    'viper._portable_plan.InputUse',
    'viper._portable_plan.Plan',
    'viper._portable_planning.Decision',
    'viper._portable_planning.Program',
    'viper._portable_prepared.Prepared',
    'viper._portable_projection.BoundPin',
    'viper._portable_projection.Member',
    'viper._portable_projection._Source',
    'viper._portable_radix.Layout',
    'viper._portable_resident.Dot',
    'viper._portable_resident.Program',
    'viper._portable_resident.Shared',
    'viper._portable_scalar_inputs.Binding',
    'viper._portable_scalar_inputs.ExpressionPlan',
    'viper._portable_scheduling.Attempt',
    'viper._portable_scheduling.Result',
    'viper._portable_scheduling.Schedule',
    'viper._portable_sharing.Address',
    'viper._portable_sharing.Graph',
    'viper._portable_sharing.Node',
    'viper._portable_sharing.Op',
    'viper._portable_sharing.Request',
    'viper._portable_sharing.Scope',
    'viper._portable_sharing.Source',
    'viper._portable_sharing.Use',
    'viper._portable_tree.Binary',
    'viper._portable_tree.Constant',
    'viper._portable_tree.Coordinate',
    'viper._portable_tree.Coordinates',
    'viper._portable_tree.Index',
    'viper._portable_tree.Map',
    'viper._portable_tree.Power',
    'viper._portable_tree.Reduce',
    'viper._portable_tree.ScalarInput',
    'viper._portable_tree.Select',
    'viper._portable_tree.Tabulate',
    'viper._portable_tree.VectorInput',
    'viper._portable_tree.ZipWith',
    'viper._storage_registry.StorageRegistry',
    'viper.api.ArtifactPolicySuccess',
    'viper.api.CapabilitiesSuccess',
    'viper.api.ExecuteBenchmarkSuccess',
    'viper.api.FreezeStagePlanSuccess',
    'viper.api.InitWorkspaceSuccess',
    'viper.api.LocalRunPath',
    'viper.api.Response',
    'viper.api.RunCompletion',
    'viper.api.SchemaSuccess',
    'viper.api.StageValidation',
    'viper.api.SuccessModel',
    'viper.api.ValidateRunSpecSuccess',
    'viper.api.VerifyBenchmarkSuccess',
    'viper.api.VerifyRunSuccess',
    'viper.api.ViperCloudRunReference',
    'viper.artifact_values.ArtifactPointer',
    'viper.artifact_values.ResolvedSingleFileArtifact',
    'viper.artifact_values.StageArtifactRef',
    'viper.authoring.StageDraftOutputRef',
    'viper.benchmark.BenchmarkMetricResult',
    'viper.benchmark.MetricCriterion',
    'viper.catalog.ArtifactQuery',
    'viper.catalog.BenchmarkQuery',
    'viper.catalog.CatalogBenchmark',
    'viper.catalog.MeasurementQuery',
    'viper.catalog.RunQuery',
    'viper.config.ConfigTypeRef',
    'viper.evidence.MetricExecutionReceipt',
    'viper.evidence.VerifiedArtifact',
    'viper.evidence.VerifiedBenchmarkResult',
    'viper.evidence.VerifiedProducerRun',
    'viper.evidence.VerifiedRunPlan',
    'viper.evidence.VerifiedRunResult',
    'viper.execution._attempt._AttemptAllocation',
    'viper.execution._promotion.CopyRequest',
    'viper.execution._promotion_journal._Progress',
    'viper.execution._recovery.AbandonedAttempt',
    'viper.execution._stage.StageProcessResult',
    'viper.execution.results.RunRegistration',
    'viper.experiments.ExperimentSpec',
    'viper.experiments.VariantSpec',
    'viper.http.ExternalExecutableSpec',
    'viper.http.HttpContext',
    'viper.http.HttpDefinition',
    'viper.http.HttpResult',
    'viper.http.ResolvedHttpImplementation',
    'viper.inputs.DownloadSourceEdge',
    'viper.inputs.DownloadSourceNode',
    'viper.inputs.ExternalInputRef',
    'viper.inputs.ResolvedExternalInputRef',
    'viper.inputs.ResolvedProducerInputRef',
    'viper.journals.JournalEncodingResult',
    'viper.journals.JournalPassage',
    'viper.journals.JournalSettings',
    'viper.knowledge.JournalEncoderSpec',
    'viper.knowledge.JournalEncoding',
    'viper.knowledge.JournalVectorView',
    'viper.knowledge.KnowledgeManifest',
    'viper.metrics.MetricDefinition',
    'viper.metrics.MetricDependency',
    'viper.metrics.MetricObjectiveSpec',
    'viper.metrics.ResolvedMetricDependency',
    'viper.metrics._MetricInputs',
    'viper.randomness.LegacyNumPyRNGState',
    'viper.randomness.MainProcessRNGState',
    'viper.randomness.PCG64GeneratorState',
    'viper.references.CallableRef',
    'viper.references.GcsStageResultSnapshotRef',
    'viper.references.HuggingFaceStageResultSnapshotRef',
    'viper.references.LocalStageResultSnapshotRef',
    'viper.references.ResolvedFileRef',
    'viper.references.SnapshotFileRef',
    'viper.references.StageResultRef',
    'viper.references.StoredFile',
    'viper.repository.RepositorySettings',
    'viper.restoration.RestoreResult',
    'viper.restoration.RestoredArtifact',
    'viper.restoration.RestoredFile',
    'viper.resume.DataLoaderResumeState',
    'viper.reuse.ExecutedStageCompletion',
    'viper.reuse.ReuseFileIdentity',
    'viper.reuse.ReusedMetricEvidence',
    'viper.reuse.ReusedStageCompletion',
    'viper.reuse.StageReuseCandidate',
    'viper.reuse.StageReuseKey',
    'viper.reuse.StageReuseReceipt',
    'viper.runs.AttemptFailure',
    'viper.runtime.CPUContext',
    'viper.runtime.CUDAComputeSpec',
    'viper.runtime.CUDADeviceContext',
    'viper.runtime.ExecutionContext',
    'viper.runtime.GCEEnvironment',
    'viper.runtime.GCEHostContext',
    'viper.runtime.GCEProvisioningRef',
    'viper.runtime.JaxReproducibilitySpec',
    'viper.runtime.JaxRuntimeControlsReceipt',
    'viper.runtime.LocalEnvironment',
    'viper.runtime.LocalHostContext',
    'viper.runtime.NativeLibraryContext',
    'viper.runtime.NativeThreadPoolContext',
    'viper.runtime.NumPyRandomnessSpec',
    'viper.runtime.NumPyReproducibilitySpec',
    'viper.runtime.ParallelismSpec',
    'viper.runtime.ProcessStartupReceipt',
    'viper.runtime.PythonDistributionObservation',
    'viper.runtime.PythonEnvSpec',
    'viper.runtime.PythonEnvironmentDiagnosis',
    'viper.runtime.ReproducibilitySpec',
    'viper.runtime.RuntimeControlsReceipt',
    'viper.runtime.RuntimeInitialization',
    'viper.runtime.TorchCUDAControls',
    'viper.runtime.TorchDeterminismSpec',
    'viper.stages.ComputationResult',
    'viper.stages.EvalApplication',
    'viper.stages.StageContextBinding',
    'viper.stages.StageDefinition',
    'viper.stages.StageImplementationRef',
    'viper.stages.StageResult',
    'viper.stages.TrainApplication',
    'viper.stages._BuildOrDiagnosticApplication',
    'viper.storage.StorageSettings',
    'viper.storage.TransferLimits',
    'viper.test_impact.TestSelection',
    'viper.verification._StageContext',
))
# fmt: on
