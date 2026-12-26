# DC-010 warehouse qualification

On 2026-12-26, two native ARM64 runs per image passed on Docker Engine 29.9.2. Each pair produced byte-identical JSON. The reports contain the image digest, server and extension versions, query plans, file denial and cancellation diagnostics.

| Warehouse | pg_duckdb image / SQL extension | Result |
| --- | --- | --- |
| [PostgreSQL 17.7](2026-12-26-warehouse/dc010-17.json) | 1.1.1 / 1.1.0 | Supported core. Accelerated cancellation returned XX000 with the pg_duckdb query cancellation message. |
| [PostgreSQL 18.7](2026-12-26-warehouse/dc010-18.json) | 1.2.3 / 1.2.3 | Candidate. Native and accelerated timeouts both returned SQLSTATE 57014. |

## Reproduce

From the repository root with Docker running, use a stable host Python 3.12 or later.

```sh
uv run --no-project python scripts/qualify_warehouse.py
uv run --no-project python scripts/qualify_warehouse.py --pg18
```

Each invocation creates a disposable cluster with networking disabled, a temporary data directory and no retained mounts. The test inherits the warehouse command and resource limits from Compose. These include one CPU, 1536 MiB of memory, 12 PostgreSQL connections and one DuckDB thread. This measures correctness under service limits. DC-005 covers total VM consumption.

## What passed

- Two non-owner logins with SELECT grants saw only their own rows. A third tenant remained hidden. Both execution modes rejected reads of an ungranted table and deletion from the protected table.
- Ordered joins, security-invoker views and parameterised prepared statements returned the expected values. Each accelerated plan contained `DuckDBScan`. Native plans used PostgreSQL.
- Two synchronised sessions each executed five accelerated joins. A 250 ms statement timeout cancelled a separate cross join in each mode. A fresh query then returned the expected rows.
- DuckDB rejected a read of an existing local CSV because `LocalFileSystem` was disabled. Remote storage was outside the test.

For query shapes outside this matrix, use native PostgreSQL until the result and plan have been verified. The test covers statement timeouts and subsequent queries in fresh sessions. It does not measure throughput or prove that arbitrary workloads are free of hangs.

## Upgrade decision

Recommend a separate migration trial for [PostgreSQL 18.7](https://www.postgresql.org/docs/18/release-18-7.html) with [pg_duckdb 1.2.3](https://github.com/duckdb/pg_duckdb/releases/tag/v1.2.3). The image exposes ARM64 and AMD64 builds. Both the database and extension change, so the cancellation difference cannot be attributed to PostgreSQL alone.

The candidate uses `/var/lib/postgresql/18/docker`. Compose currently mounts the 17 cluster at `/var/lib/postgresql/data`. A tag change alone could start an empty database alongside retained data. Before adoption, obtain Tech Lead agreement, qualify both architectures and rehearse a [major-version upgrade](https://www.postgresql.org/docs/18/upgrading.html) to a separate volume. Verify project roles, grants, RLS, row parity, application checks and persistence across recreation. Keep the 17 volume and credentials available for rollback. Update the image digest, data mount, extension assertion and readiness checks together.
