# Catalogue acceptance, 2026-12-26

DC-018 through DC-020 on macOS ARM64 with Docker Desktop. Development checkout based on `8f1b73a`, Opharma `f1d68d0`. [Compose](../../compose.catalogue.yaml) pins OpenMetadata 2.0.5, ingestion SDK 2.0.5.1, PostgreSQL 17.7 Alpine and Elasticsearch 9.3.0. See [samples and import losses](2026-12-26-catalogue.json) and the [operator guide](../CATALOGUE.md).

## Reproduce on an unused instance

```sh
./datacon pipeline catproof
uv run --no-project --offline --python 3.14 scripts/qualify_catalogue.py --disposable-instance catproof
./datacon --instance catproof catalogue backup
./datacon --instance catproof catalogue down
./datacon --instance catproof down
```

The qualification script deliberately stops the selected catalogue, injects two test events and simulates migration failure. Use a disposable instance. Additional manual probes below used the same authenticated API and the database recovery commands in the guide.

## Observed

- All five services became healthy. Anonymous table reads were denied. Login succeeded with instance credentials. The publisher populated the catalogue and verified identifiers after restart. The core smoke test passed while the catalogue was down. Direct publication during the outage failed. Overriding the migration entry point with a non-zero exit prevented server startup. Normal startup recovered against retained volumes.
- The publisher checked 22 declared input edges and three SQLite-to-warehouse edges. Search returned the qualified S2 target. A manually appended UI description survived republication with two labels and one owner. The proposed team still requires real stewardship approval. The PostgreSQL archive restored into a new database with 20 table records. The live database was untouched.
- Native history contained 58 cases after repeated synchronisation, including the expected S1 warning. The publisher read back every stored result. Injected FAIL and ERROR events on the run case each survived retry without creating new cases. The original pipeline evidence was unchanged. The adverse snapshot suite also passed with the catalogue running.
- Two idle Docker stats sums were 2,810 and 2,811 MiB. Sampled maxima were 2,850 MiB during publication and 2,884 MiB during validation. Sums include only this instance's containers, including finite jobs when observed. Samples can miss transient peaks. They exclude VM overhead and establish no minimum allocation. The daemon had four CPUs and approximately 13.6 GiB.

The local checks cover the internal API. External endpoint acceptance, disaster recovery cutover, Windows/WSL and approval of DEP-002 remain separate. No release or delivery pin changed.
