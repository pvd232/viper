# VIPER documentation

Run your first experiment with the tutorial, or choose a guide for a specific task.

## Tutorial

[Build your first experiment](tutorials/getting-started.md) runs the CPU
example, shows what VIPER writes, and explains how to modify the experiment.

Continue with [a pipeline of stages](tutorials/stages.md) or
[inspection and catalog queries](tutorials/inspect-results.md). Both tutorials
provide complete Python programs.

[Measured knowledge and vector search](tutorials/knowledge-search.md) publishes
actual measurements and retrieves their diagnostic vectors while retaining indexed runs.

## How-to guides

| Task | Guide |
| --- | --- |
| Choose and connect stage kinds | [Compose stages](how-to/stages.md) |
| Execute a saved plan and handle outcomes | [Execute a plan and read its result](how-to/execution.md) |
| Supply files or download data | [Load local and HTTP inputs](how-to/inputs.md) |
| Record measurements and acceptance criteria | [Define metrics and benchmarks](how-to/metrics-and-benchmarks.md) |
| Pin a verified result or mean across runs | [Publish and select benchmark results](how-to/benchmark-selections.md) |
| Generate and execute several runs | [Run variants and replicates](how-to/variants-and-replicates.md) |
| Recover or inspect completed work | [Retry, restore, and compare runs](how-to/retry-restore-compare.md) |
| Search evidence and publish observations | [Search runs and publish observations](how-to/catalog-knowledge-mcp.md) |
| Capture structured scientific notes and search learned vectors | [Experiment journals](how-to/journals.md) |
| Train, publish, retrieve models for inference, and offload local copies | [Cloud storage](how-to/cloud-storage.md) |
| Select tests from known declaration relationships | [Test selection](how-to/test-selection.md) |
| Diagnose a failed command or run | [Troubleshoot VIPER](how-to/troubleshooting.md) |

## Explanation

- [How VIPER checks a metric result](explanation/architecture.md) follows
  two gene programs from their rows in a saved file to a cosine score.
  Each row gives one program's weight for each gene.
- [Repeating a metric](explanation/lean-provenance.md) explains why two
  workers can prepare the inputs once and still run all 171 comparisons
  eight times apiece.
- [Getting the same score on two computers](explanation/portable-metrics.md)
  works out a score of one third by hand and shows how both computers
  choose the same 64-bit number.
- [How VIPER works](explanation/how-viper-works.md) follows the CPU
  example from its training function to the saved result.
- [What VIPER guarantees](explanation/guarantees.md) explains which checks
  VIPER performs and what a successful result means.

## Reference

Use the [Python and Lean reference](reference/lean-python.md) to build
a formula in Python and see how Lean checks the result. Use the
[component index](reference/component-index.md) to find the source file
or test for a particular step.

The [reference index](reference/README.md) routes to the Python API, CLI,
configuration, formal protocol, and versioning policy.

## Agent integration

[Connect an agent](reference/agents.md) explains MCP setup, discovery, and
request handling. The [machine-readable navigation index](../llms.txt) links
public interfaces and distinguishes contributor instructions.

## Release notes

[0.7.5](releases/0.7.5.md) adds compute inference, portable run recovery, and numerical startup evidence.

[0.7.4](releases/0.7.4.md) expands CLI help, runnable artifact-policy examples, and synchronous/background storage guidance.

[0.7.3](releases/0.7.3.md) adds artifact storage inspection, readable discovery, and shared run-ID selection for inspection and retention.

[0.7.1](releases/0.7.1.md) fixes starter data selection, benchmark admission and checkpoint validation.

[0.7.0](releases/0.7.0.md) consolidates acquisition identities, benchmark admission and output mappings.

[0.6.1](releases/0.6.1.md) adds independent JAX execution and scientific HTTP retrieval defaults.

[0.6.0](releases/0.6.0.md) isolates optional dependencies and simplifies local authoring.

[0.5.0](releases/0.5.0.md) adds cross-workspace discovery, independent stage execution, and simpler storage calls.

[0.5.0b5 beta](releases/0.5.0b5.md) runs the complete numerical starter and unifies benchmark and variant specification paths.

[0.5.0b4 beta](releases/0.5.0b4.md) generates module-level experiment declarations and a direct saved-run reader.

[0.5.0b3 beta](releases/0.5.0b3.md) initializes the current directory and preserves existing project files.

[0.5.0b2 beta](releases/0.5.0b2.md) infers the starter import package from the workspace directory.

[0.5.0b1 beta](releases/0.5.0b1.md) adds a runnable starter workspace, managed artifact selection, and canonical data roles.

[0.4.0](releases/0.4.0.md) consolidates the scientific execution protocol.

[0.3.0](releases/0.3.0.md) adds background publication of original outputs, shared
local resolution and optional automatic offload with per-artifact preferences.

[0.2.0](releases/0.2.0.md) adds complete graph publication, bounded verification
reuse, and the autocast training repair. Local references and snapshot imports
have incompatible changes described in the release notes.

[0.1.2](releases/0.1.2.md) increases the journal encoder's default time limit,
checks learned semantic search through MCP, and repairs package-description
links while retaining relative repository links.

[0.1.1](releases/0.1.1.md) is the first stable PyPI release. It declares the
Google Cloud client required by the public API and ships the
[0.1.0 candidate's features](releases/0.1.0.md): default verified stage reuse, automatic scientific
journal capture, pinned learned vectors, and preserving knowledge rebuild.

[0.1.0a5](releases/0.1.0a5.md) unifies file identity and makes VIPER's
graph-based test selection available to other Python repositories.

[0.1.0a4](releases/0.1.0a4.md) adds cross-workspace inputs, attempt-owned
materialization, verified remote-object caching, and declared multi-artifact
restoration.

[0.1.0a3](releases/0.1.0a3.md) describes the release and its validation.

## Contributing and internal engineering

- [Contributing](../CONTRIBUTING.md) covers repository setup and change delivery.
- [Testing VIPER](https://github.com/pvd232/viper/blob/main/docs/development/testing.md) defines the validation tiers and domains.
- [Internal engineering index](https://github.com/pvd232/viper/blob/main/docs/internal/README.md) is the single entry point for
  maintainer guides and release evidence.

## Documentation checks

See the [workflow coverage map](https://github.com/pvd232/viper/blob/main/docs/development/documentation-review.md).
From the repository root, with `.venv` active:

```bash
python -m pytest tests/test_documentation.py -q
python -m pytest tests -q -m documentation
```
