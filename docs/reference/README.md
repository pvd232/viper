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
| [Formal protocol](protocol.md) | Serialized records, identities, state transitions, and verification relationships. |
| [Component index](component-index.md) | Find the code that reads a saved row, calculates a score or checks a report. Includes tests and tools. |
| [Lean and Python](lean-python.md) | Build a squared-distance formula in Python, trace each operation to Lean and interpret the checker's reply. |
| [Versioning](versioning.md) | Package, schema, and compatibility policy. |

The [Python API](api.md) links each interface to its defining module. Use
`viper --json schema NAME` to inspect a record in the installed version.
