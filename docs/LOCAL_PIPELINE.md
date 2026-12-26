# Local Opharma S2 proof

Use a development checkout with Docker Compose and network access to GitHub and the pinned image registries. Choose an unused instance name. The core preview release predates these commands.

```sh
./datacon pipeline example-s2
cat .local/instances/example-s2/pipeline.json
```

The command creates a fresh workspace and PostgreSQL 17.7 warehouse. It refuses to reuse a name with retained state or volumes. It runs the pinned Opharma tests, initial hydration and replay, then starts the optional Python 3.14 toolchain job. Normal core startup is unchanged.

## What passes

1. The workspace records the ordered batch identities, cutoff times and reconciliation results. Contract and public fixture hashes and per-table row multisets must match across replay. The evidence lives under `/workspaces/.datacon-evidence/<run>/`.
2. The toolchain checks the [reviewed pins](../platform/reference.json), ODCS consumption contract and S2 TMDL registry, version, grain, source object and columns. It accepts the pinned single-table SUM only. The semantic object in the JSON report links back to both Git sources. Review changes to the hashes, expected counts and business example together.
3. The toolchain loads only the last reporting snapshot into a random staging table. A GX Checkpoint checks ordered columns, row count, each required field and the compound key. Opharma runs the original SQL rule. GX checks the equivalent zero-duplicate condition on this snapshot. No delivery SQL or DAX is evaluated by the adapter.
4. The job compares all typed rows and the sum with the reference before renaming the table to `workspace.consumption_s02_product_activity` in a transaction. It will not replace an existing target. The warehouse holds one reporting snapshot, not an incremental PostgreSQL port.

Only `PASS` permits publication. `NO_DATA`, `FAIL` and `ERROR` exit non-zero. Inspect the JSON and the failing stage. A failure before the toolchain starts may leave only workspace evidence or console output. The S2 checks are blocking. General alert thresholds, cross-table rules, other scenarios, native Power BI and Snowflake remain outside this proof.

## Optional private catalogue

For synthetic data only. Add `--catalogue` to a new pipeline run or use the following commands after a pass.

```sh
./datacon --instance example-s2 catalogue publish
cat .local/instances/example-s2/publication.json
./datacon --instance example-s2 catalogue down
./datacon --instance example-s2 down
```

The separate `dcmeta-<instance>` Compose project uses an internal network and no published ports. Authentication and authorisation are bypassed inside this isolated trial. Never attach other workloads, expose the API or point it at real data. There is no host UI, scheduler or remote endpoint. See [DEP-002](DEPENDENCIES.md#dep-002).

Publication sends the saved report through stdin without mounting checkouts, database credentials or warehouse data in the publisher. It upserts reference and warehouse tables, links the contract and TMDL, summarises the successful GX run in the description and verifies both assets and the lineage edge by API. Individual GX histories are local. Catalogue updates are separate API calls. After an interruption, repeat `catalogue publish` to reconcile partial updates. A changed receipt fails the retry. This publishes historical evidence and does not revalidate later edits to the warehouse.

Stop each project separately. Both retain volumes. Preserve the instance directory, including credentials, with the corresponding volumes. Use a new name for a new run. Backup/restore qualification and approval are outstanding. See the [ARM64 record](evidence/2026-12-26-s2.md).
