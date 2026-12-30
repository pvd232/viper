"""Static types of the module bindings declared in _deferred.py."""

import jax as jax
from torch import optim as torch_optim
from torchdata import stateful_dataloader as torchdata_stateful

from . import _artifact_selection as _artifact_selection
from . import _batch_publication as _batch_publication
from . import _diagnostic_history as _diagnostic_history
from . import _diagnostic_session as _diagnostic_session
from . import _graph as _graph
from . import _hf_publication as _hf_publication
from . import _metric_bank as _metric_bank
from . import _metric_batch as _metric_batch
from . import _metric_numpy as _metric_numpy
from . import _metric_records as _metric_records
from . import _offload as _offload
from . import _ontology as _ontology
from . import _portable_checker as _portable_checker
from . import _portable_execution as _portable_execution
from . import _portable_numpy as _portable_numpy
from . import _portable_projection as _portable_projection
from . import _portable_radix as _portable_radix
from . import _portable_rational_replay as _portable_rational_replay
from . import _portable_results as _portable_results
from . import _portable_run as _portable_run
from . import _portable_tensors as _portable_tensors
from . import _registered as _registered
from . import _result as _result
from . import _source as _source
from . import _terminal as _terminal
from . import _torch_runtime as _torch_runtime
from . import artifact_loaders as artifact_loaders
from . import artifact_values as artifact_values
from . import artifacts as artifacts
from . import authoring as authoring
from . import benchmark as benchmark
from . import catalog as catalog
from . import diagnostics as diagnostics
from . import evidence as evidence
from . import gcs as gcs
from . import huggingface as huggingface
from . import mcp as mcp
from . import metrics as metrics
from . import ontology as ontology
from . import runs as runs
from . import storage as storage
from . import verification as verification
from . import visualization as visualization
from ._verification import diagnostic as _verification_diagnostic
from ._verification import plan as _verification_plan
from ._verification import storage as _verification_storage
from .execution import _export as _export
from .execution import _materialization as _materialization
from .execution import _promotion as _promotion
from .execution import errors as execution_errors
from .execution import results as results

__all__ = [
    "_artifact_selection",
    "_batch_publication",
    "_diagnostic_history",
    "_diagnostic_session",
    "_export",
    "_graph",
    "_materialization",
    "_metric_bank",
    "_metric_batch",
    "_metric_numpy",
    "_metric_records",
    "_hf_publication",
    "_offload",
    "_ontology",
    "_portable_checker",
    "_portable_execution",
    "_portable_numpy",
    "_portable_projection",
    "_portable_radix",
    "_portable_rational_replay",
    "_portable_results",
    "_portable_run",
    "_portable_tensors",
    "_promotion",
    "_registered",
    "_result",
    "_source",
    "_terminal",
    "_torch_runtime",
    "_verification_diagnostic",
    "_verification_plan",
    "_verification_storage",
    "artifact_loaders",
    "artifact_values",
    "artifacts",
    "authoring",
    "benchmark",
    "catalog",
    "diagnostics",
    "evidence",
    "execution_errors",
    "gcs",
    "huggingface",
    "jax",
    "mcp",
    "metrics",
    "ontology",
    "results",
    "runs",
    "storage",
    "torch_optim",
    "torchdata_stateful",
    "verification",
    "visualization",
]
