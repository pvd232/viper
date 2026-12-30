"""Deferred dependencies at process, cycle and optional backend boundaries.

Declare these edges once, at module scope. Python's import machinery resolves
each real module on first use. The companion stub exposes its full static API.
"""

from importlib import import_module
from types import ModuleType


def _module(name: str) -> ModuleType:
    """Resolve a dependency on attribute access without touching sys.modules."""
    binding = ModuleType(name)

    def resolve(attribute: str) -> object:
        return getattr(import_module(name, __package__), attribute)

    vars(binding)["__getattr__"] = resolve
    return binding


_artifact_selection = _module("._artifact_selection")
_batch_publication = _module("._batch_publication")
_diagnostic_history = _module("._diagnostic_history")
_diagnostic_session = _module("._diagnostic_session")
_export = _module(".execution._export")
_graph = _module("._graph")
_hf_publication = _module("._hf_publication")
_materialization = _module(".execution._materialization")
_metric_bank = _module("._metric_bank")
_metric_batch = _module("._metric_batch")
_metric_numpy = _module("._metric_numpy")
_metric_records = _module("._metric_records")
_offload = _module("._offload")
_ontology = _module("._ontology")
_portable_checker = _module("._portable_checker")
_portable_execution = _module("._portable_execution")
_portable_numpy = _module("._portable_numpy")
_portable_projection = _module("._portable_projection")
_portable_radix = _module("._portable_radix")
_portable_rational_replay = _module("._portable_rational_replay")
_portable_results = _module("._portable_results")
_portable_run = _module("._portable_run")
_portable_tensors = _module("._portable_tensors")
_promotion = _module(".execution._promotion")
_registered = _module("._registered")
_result = _module("._result")
_source = _module("._source")
_terminal = _module("._terminal")
_torch_runtime = _module("._torch_runtime")
_verification_diagnostic = _module("._verification.diagnostic")
_verification_plan = _module("._verification.plan")
_verification_storage = _module("._verification.storage")
artifact_loaders = _module(".artifact_loaders")
artifact_values = _module(".artifact_values")
artifacts = _module(".artifacts")
authoring = _module(".authoring")
benchmark = _module(".benchmark")
catalog = _module(".catalog")
diagnostics = _module(".diagnostics")
evidence = _module(".evidence")
execution_errors = _module(".execution.errors")
gcs = _module(".gcs")
huggingface = _module(".huggingface")
jax = _module("jax")
mcp = _module(".mcp")
metrics = _module(".metrics")
ontology = _module(".ontology")
results = _module(".execution.results")
runs = _module(".runs")
storage = _module(".storage")
torch_optim = _module("torch.optim")
torchdata_stateful = _module("torchdata.stateful_dataloader")
verification = _module(".verification")
visualization = _module(".visualization")
