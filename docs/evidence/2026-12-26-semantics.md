# Portable semantics and PostgreSQL replay, 2026-12-26

DC-013 and the local part of DC-017. Development checkout based on `09a9cc2`, macOS ARM64 with Docker Desktop, PostgreSQL 17.7, workspace Python 3.15.2 and toolchain Python 3.14.8. The [checkpoint results](2026-12-26-semantics.json) identify the delivery commit and registry. The [manifest receipt](2026-12-26-replay/receipt.json) records the fixture and cutoffs.

## Reproduce

Use a fresh name as described in the [pipeline guide](../LOCAL_PIPELINE.md).

```sh
./datacon check
./datacon pipeline semantic-b
run=$(jq -er .run .local/instances/semantic-b/pipeline.json)
./datacon --instance semantic-b tools -- python /opt/datacon/scripts/qualify_snapshot.py "$run"
./datacon --instance semantic-b down
```

The delivery ran 35 tests with one expected missing-workbook skip. Each of two PostgreSQL runs loaded five public sources and matched every S2 and S4 row against SQLite at all 14 cutoffs. The second run reproduced the first run's sorted row hashes. The b014 S2 sum was 578 across 576 rows. S4 had 586 distinct activities across 586 rows. Both matched plain PostgreSQL and required a DuckDBScan in EXPLAIN ANALYZE. Each accelerated query starts a separate transaction because a subsequent scan in one transaction fell back to PostgreSQL.

All 51 GX checks passed. S1 retained its expected ALERT at 18/579 against 2%. The exported bundle matched the embedded object. S3 preserved one NULL territory. S5 retained 58 pairs with zero interactions and reach of 21/79 on b012. Unit fixtures rejected undeclared and cross-cutoff joins, duplicate keys, mixed rate scopes and changes to the pinned SQL or cutoff. The [adverse checks](2026-12-26-scenarios.md#failure-and-retry-checks) again blocked invalid inputs and confirmed all five tables survived a final rename collision.

## Scope and dialect

The [adapter](../../scripts/pg_reference.py) verifies each SQL file against a reviewed template hash after checking and normalising its cutoff. It extracts only the eleven named temporary projections for S2 and S4. Delivery validation and manifest checks still run independently. The adapter skips unrelated statements and native gates.

Blank CSV cells become NULL. PostgreSQL uses UTC timestamps and calendar-day differences, numeric casts and guarded parsing, anchored regular expressions, conditional counts and DISTINCT ON with the delivery's partition and ordering for latest versions. These mappings cover the pinned fixture. They establish no general equivalence for other inputs. DuckDB covers the two measures only. S1, S3 and S5 still use SQLite outputs.

No Snowflake session, native Power BI execution, access-policy enforcement or catalogue was required or tested here. DC-017 still needs native comparison against this same revision and fixture.
