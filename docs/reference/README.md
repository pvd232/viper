# VIPER reference

Use reference pages to look up an exact interface, command, configuration
setting, or serialized record. Start with the tutorial when you want a guided
workflow.

| Reference | Contains |
| --- | --- |
| [Python API](api.md) | Public constructors, execution operations, typed application operations, and result models. |
| [Agent interface](agents.md) | MCP connection, discovery, access modes, structured results, resources, and prompts. |
| [CLI](cli.md) | Command groups, argument conventions, JSON mode, and discovery commands. |
| [Configuration and schemas](configuration.md) | Workspace root, environment, storage, reproducibility, and schema discovery. |
| [Runtime interfaces](runtime-interfaces.csv) | Look up the fields, decision and counterexample for each execution boundary. |
| [Formal protocol](protocol.md) | Serialized records, identities, state transitions, and verification relationships. |
| [Component index](component-index.md) | Find the code that reads a saved row, calculates a score or checks a report. Includes tests and tools. |
| [Lean and Python](lean-python.md) | Build a squared-distance formula in Python, trace each operation to Lean and interpret the checker's reply. |
| [Versioning](versioning.md) | Package, schema, and compatibility policy. |

The [Python API](api.md) links each interface to its defining module. Use
`viper --json schema NAME` to inspect a record in the installed version.

## Runtime and execution evidence

A request specifies what a worker should do. Startup evidence records what
the worker observed. A CPU request and a CPU reading each carry the literal
`"cpu"`. Their positions remain distinct so verification can detect a mismatch.
CUDA requests carry a model and count. Actual CUDA readings identify each
device and its driver.

A dependency lock needs sorted, unique name and version pairs. The interpreter
can discover several installations at different roots. Diagnosis groups
those observations to find conflicting versions. Two roots containing the
same version still give one valid pin.

A checkpoint stores the state needed for the next draw, including a pending
32-bit PCG64 value and cached Gaussian samples. Startup receipts record
initial seeds and state digests. A digest can identify a state without
supplying the bytes needed to resume it.

A producer check establishes run structure. Full verification extends it
with measurements and checked inputs. Reuse cites the prior occurrence and
its file remapping. Only a fresh execution supplies a new worker invocation.

The [Lean model](../../lean/Ontology/Runtime.lean) checks a decision for
each row of the [interface table](runtime-interfaces.csv). It also checks
that some field query distinguishes every pair, including inherited fields
and exception parameters. The Python tests compare those interfaces with
the live library. These checks justify retaining the distinctions. A different
implementation can preserve them using other representations.
