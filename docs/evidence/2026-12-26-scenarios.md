# S1–S5 local acceptance, 2026-12-26

Development checkout based on [PR #9](https://github.com/mcgrath-bpt/datacon/pull/9). Native ARM64 Docker Desktop on macOS, PostgreSQL 17.7, Python 3.15.2 workspace, Python 3.14.8 toolchain and Great Expectations 1.24.1. See the [run guide](../LOCAL_PIPELINE.md) and [machine-readable results](2026-12-26-scenarios/pipeline.json).

Two fresh instances reproduced the same five snapshots and measures from Opharma `f1d68d0`. The workspace ran 35 tests with one expected skip and replayed all 14 batches. The second run also checked the pinned rate inputs and compared PostgreSQL numeric results with the delivery statuses.

| Scenario | Snapshot | Rows | GX passes | Measure examples |
| --- | --- | ---: | ---: | --- |
| S1 engagement | b014 | 549 | 9 | 549 distinct activities, zero missing S4 links |
| S2 product | b014 | 576 | 11 | 578 interactions |
| S3 territory | b014 | 99 | 7 | 99 distinct customers |
| S4 interaction | b014 | 586 | 14 | 586 distinct activities |
| S5 campaign | b012 | 79 | 10 | 79 pairs, 21 contacted, reach 21/79, 33 qualifying interactions |

All 51 GX checks passed. S1 returned ALERT at 18/579 against 2%. S2 and all four S5 scopes passed. S3 and S4 define no rate. The daily cutoff was 2026-10-14 06:00:00 UTC. S5 used Monday 2026-10-12 06:00:00 UTC.

## Failure and retry checks

- `qualify_snapshot.py` blocked empty input, incorrect column order, mixed snapshots, duplicate keys, a NULL brand, a short batch, an orphan engagement, a negative duration and an incorrect campaign total. A simulated unavailable validator returned ERROR and a non-zero exit.
- A real collision on the fifth destination rolled back the first four renames. All published rows matched the original reference. No staging tables remained. Repeated validation initially exhausted the warehouse connection slots. Explicit GX connection disposal fixed the failure with the unchanged 12-connection limit.
- Private OpenMetadata publication checked five upstream edges, ten assets and descriptions including the S1 alert. Repeating publication preserved the identifiers. See the [receipt](2026-12-26-scenarios/publication.json).

This covers the DC-011 local rule subset. It does not establish a general DAX interpreter, a full PostgreSQL transformation pipeline, catalogue test history, native Snowflake, Power BI, Windows or capped-resource acceptance.
