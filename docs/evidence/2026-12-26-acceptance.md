# Clean delivery rehearsal, 2026-12-26

A disposable independent clone of Opharma `f1d68d0` received only the ARM64 example lock from [v0.1.0-rc.1](https://github.com/mcgrath-bpt/datacon/releases/tag/v0.1.0-rc.1). The candidate commit is local. It does not establish adoption on Opharma main. See the [clean-run guide](../CLEAN_ACCEPTANCE.md).

On macOS ARM64 with Docker Desktop, the retained project imported a local-only module. Its checkout also contained an unfinished README edit, a virtual environment directory and a `node_modules` directory.

Two [acceptance receipts](2026-12-26-acceptance.json) record the same committed delivery revision and verified runtime fingerprint. Each run had a separate project database, workspace, home volume and platform checkout.

1. The release verifier checked the immutable asset, attestation, tag commit and native target. SQL smoke and toolchain checks passed. The delivery suite ran 35 tests with one expected workbook skip.
2. A clean run of `python -c 'import personal_only'` failed with `ModuleNotFoundError`. It returned a non-zero status and recorded failure at the delivery stage.
3. Resuming the original instance restored the local import. The unfinished README change and both dependency directories remained in place. All rehearsal containers were stopped.

The workload exercises local PostgreSQL and synthetic data. It provides no native Snowflake acceptance, timed human onboarding or Windows evidence.
