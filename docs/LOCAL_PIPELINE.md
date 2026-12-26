# Local Opharma S1–S5 proof

Use a development checkout with Docker Compose and network access to GitHub and the pinned image registries. Choose an unused instance name. The core preview release predates these commands.

```sh
./datacon pipeline example-all
cat .local/instances/example-all/pipeline.json
```

The command creates a fresh workspace and PostgreSQL 17.7 warehouse. It refuses to reuse a name with retained state or volumes. It runs the pinned Opharma tests, initial hydration and replay, then starts the optional Python 3.14 toolchain job. Normal core startup is unchanged.

## What passes

1. The workspace [checks each manifest and ready marker](DELIVERY_WORKSPACES.md#check-delivery-inputs) against the source registry before loading. It compares release, registry, manifest hashes, arrival times and reporting cutoffs against the SQLite audit after initial hydration and replay. The toolchain repeats the checks before staging. Both `summary.json` and `pipeline.json` retain the input receipt under `delivery`. Contract and public fixture hashes and per-table row multisets must match across replay. The evidence lives under `/workspaces/.datacon-evidence/<run>/`.
2. The toolchain checks the [reviewed pins](../platform/reference.json), ODCS consumption contract and each TMDL registry, version, grain, source object and ordered columns. It records the native measure definitions and Git links under `scenarios.<code>.semantic`. Review hashes, counts, scoped rates and business examples together when changing a pin.
3. PostgreSQL loads the five required public CSV sources twice in temporary tables. At each of 14 cutoffs it runs the [reviewed S2/S4 SQL subset](evidence/2026-12-26-semantics.md) and compares all rows with SQLite. The latest S2 and S4 rows come from PostgreSQL. S1, S3 and S5 still come from SQLite. The toolchain stages the latest daily S1–S4 outputs and latest scheduled Monday S5 output. Five GX Checkpoints check ordered columns, counts, required values, compound keys and the S4 duration and version minima. The original delivery runs its own SQL rules. PostgreSQL also checks that every S1 activity resolves to S4 at the same snapshot. The S4 key must be unique.
4. The job compares all typed rows and eight measure values against the reference and pins. It recognises the reviewed SUM, DISTINCTCOUNT, COUNTROWS, filtered count and ratio patterns. The S2 sum and S4 distinct count also require DuckDBScan execution and matching results. It preserves campaign reach as an exact fraction. No native DAX or arbitrary contract SQL runs in this adapter.
5. The job renames all five tables in one transaction. A target collision rolls back all five. Table names follow `workspace.consumption_<object>`. The original hydration and replay still use SQLite.

## Semantic bundle

After PASS or ALERT, give the reader or agent `.local/instances/example-all/semantic-bundle.json`. It contains the same object as `pipeline.json` under `bundle`. It works without a catalogue or model server. Native source links require repository access.

- Read `contracts` and `reference` first. Bundle version 1 describes this JSON format. Each ODCS version and the delivery revision have separate identities.
- For each scenario, read the source mapping, snapshot, cutoff, grain, native expressions, units, nullable fields, observed NULL and zero counts, access intent and worked example. Boolean false counts as zero. Access intent still requires enforcement in the target environment.
- Keep the facts separate. Only use the S1 to S4 join to check activity existence on the same snapshot and activity key. Never count product rows as distinct activities or combine campaign denominators. Follow `quality.scope` and the history guards when calculating a rate.

## Outcomes and evidence

| Result | Exit | Promotion and optional publication |
| --- | --- | --- |
| PASS | 0 | All structural checks and scoped rates pass |
| ALERT | 0 | All structural checks pass and a reviewed domain alert is visible |
| NO_DATA | 1 | Blocked for empty input or a rate without a denominator |
| FAIL | 1 | Blocked for invalid data, inconsistent outcomes or failed checks |
| ERROR | 1 | Blocked for execution errors or changed reference pins |

The pinned example returns **ALERT**. S1 has 18 identity exceptions in 579 records against a 2% limit. S2 has 2 in 579 against 1%. S3 and S4 have no rate. S5 has four campaign scopes. Equality at 1 in 20 against 5% passes. Each comparison uses decimal multiplication within one scope. Snapshot, scope and expected source metrics must match the reviewed pin before evaluation.

Inspect `pipeline.json` for the overall outcome, stage, per-scenario checks, observed measures and rates. A failure before the toolchain starts may leave only workspace evidence or console output. The report format replaces the old top-level S2 fields. The catalogue command still accepts retained S2 success reports.

## Optional private catalogue

For synthetic data only. Add `--catalogue` to a new pipeline run or use the following commands after a PASS or ALERT.

```sh
./datacon --instance example-all catalogue publish
cat .local/instances/example-all/publication.json
./datacon --instance example-all catalogue down
./datacon --instance example-all down
```

The separate `dcmeta-<instance>` Compose project uses an internal network and no published ports. Authentication and authorisation are bypassed inside this isolated trial. Never attach other workloads, expose the API or point it at real data. There is no host UI, scheduler or remote endpoint. See [DEP-002](DEPENDENCIES.md#dep-002).

Publication sends the saved report through stdin without mounting checkouts, database credentials or warehouse data in the publisher. It upserts reference and warehouse tables, links the contract and TMDL, summarises the successful GX run in the description and verifies both assets and five lineage edges by API. Individual GX histories are local. Catalogue updates are separate API calls. After an interruption, repeat `catalogue publish` to reconcile partial updates. A changed receipt fails the retry. This publishes historical evidence and does not revalidate later edits to the warehouse.

Stop each project separately. Both retain volumes. Preserve the instance directory, including credentials, with the corresponding volumes. Use a new name for a new run. Backup/restore qualification and approval are outstanding. See the [S1–S5 record](evidence/2026-12-26-scenarios.md).
