# Datacon session handover

Updated 2026-12-26. Preserve retained Docker volumes, matching credentials and dirty delivery checkouts. Recheck Git and Docker access on resumption.

## Current outcome

[PR #14](https://github.com/mcgrath-bpt/datacon/pull/14) merged at `be36592`. The [acceptance rehearsal](docs/evidence/2026-12-26-acceptance.md) verified the published preview against a candidate Opharma pin, rejected a local-only dependency and preserved retained edits.

[PR #13](https://github.com/mcgrath-bpt/datacon/pull/13) merged at `657a208`. The [first-run guide](docs/ONBOARDING.md) and [animated release note](docs/WHATS_NEW.md) cover the development checkout. For DC-006, observe a new joiner following the guide unaided and record elapsed time and blockers.

[PR #12](https://github.com/mcgrath-bpt/datacon/pull/12) merged at `8f1b73a`. DC-018–020 have [local catalogue evidence](docs/evidence/2026-12-26-catalogue.md). Follow the [operator guide](docs/CATALOGUE.md). Keep pre-authentication instances separate.

[PR #11](https://github.com/mcgrath-bpt/datacon/pull/11) merged at `09a9cc2`. DC-013 now exports the S1–S5 bundle. DC-017 passed local S2/S4 comparison and awaits Snowflake. See the [semantic and PostgreSQL evidence](docs/evidence/2026-12-26-semantics.md).

[PR #10](https://github.com/mcgrath-bpt/datacon/pull/10) merged at `bcf3d26`. The workspace now checks [manifest receipts](docs/DELIVERY_WORKSPACES.md#check-delivery-inputs) before loading. See [DC-012 evidence](docs/evidence/2026-12-26-replay.md). The [local pipeline](docs/LOCAL_PIPELINE.md) now covers S1–S5 and reports the expected S1 alert. See [acceptance evidence](docs/evidence/2026-12-26-scenarios.md). DEP-002 covers the private catalogue trial.

The immutable [v0.1.0-rc.1](https://github.com/mcgrath-bpt/datacon/releases/tag/v0.1.0-rc.1) core preview builds from source at `1aa9d2c`. The ODCS inventory and PostgreSQL DDL commands landed later in [PR #6](https://github.com/mcgrath-bpt/datacon/pull/6) at `a34552c`.

PR #6 merged at `a34552c` and [PR #7](https://github.com/mcgrath-bpt/datacon/pull/7) merged at `f9abe30`. Both passed core, toolchain and governance checks. DC-007 through DC-013 have local acceptance evidence. The [toolchain guide](docs/TOOLCHAIN.md#export-coverage) defines the supported export subset.

The preview includes a manifest, an example ARM64 pin and qualification evidence. Opharma main has no reviewed Datacon pin. The [release guide](docs/RELEASES.md) covers verification. Required checks are active. The accepted administrator bypass and deferred second reviewer remain in effect. DEP-001 awaits a Tech Lead decision.

## Next work

1. Review DEP-002 and plan independent adoption. DC-010 passed twice per image on ARM64. Review the [warehouse evidence](docs/evidence/2026-12-26-warehouse.md) before planning an upgrade. PostgreSQL 17.7 remains the default. The 18.7 candidate needs a separate volume, migration rehearsal and Tech Lead agreement.
2. Review and adopt a delivery pin under DC-001. Keep the separate ownership decision under DC-032.
3. Both [Linux container runs](docs/evidence/2026-12-26-core-budget.json) passed. Run [whole-VM DC-005 measurements](docs/CORE_QUICKSTART.md#measuring-the-core-resource-envelope-dc-005) on a dedicated two-vCPU, 4 GiB daemon or arrange downtime first. The 2026-12-25 baseline used four CPUs and 13.6 GiB. Arrange fresh-machine and Windows WSL 3.0.3 acceptance.
4. Defer native Snowflake checks until credentials are available. Catalogue adoption still requires DEP-002 approval.

## Decisions to preserve

- Datacon is the Tech Lead-owned platform/tooling/standards repository. Pipeline projects, starting with Opharma, retain independent Git histories/releases in a persistent development workspace.
- Developers may experiment locally. Delivery dependencies require Tech Lead agreement and reproducible provision through Datacon. Fresh instances must not erase retained work.
- Long-running Docker services use `restart: unless-stopped` (equivalent to `--restart=unless-stopped`). Preserve this for future platform services. Explicitly stopped containers stay stopped; `down` removes them until a later `up`. One-off jobs remain finite.
- OpenMetadata is required in v1. The full inventory is workspace, PostgreSQL/pg_duckdb warehouse, OpenMetadata server, separate metadata PostgreSQL and Elasticsearch. Ingestion/validation are jobs. Core starts two services. Optional private publication adds three services plus finite migration and publication jobs.
- Prefer GX Core, ODCS contracts and versioned semantics. Early Snowflake S2/S4 and a Semantic View precede completion of catalogue integration. Do not silently introduce project-owned toolchains.
- Aim for a measured 4-GiB/two-vCPU core. This target remains unqualified. Test macOS ARM64, Linux AMD64 and an actual Windows host with WSL package 3.0.3 and a WSL 2 distribution.
- Prefer the latest stable Python, pinned exactly; workspace target **3.15.2**, host minimum stable **3.12**. The isolated Python 3.14.8 job passed local GX checks and Snowflake connector imports.
- Use `YYYY-MM-dd` dates with an explicit timezone where needed. “Test yourself, before you wreck yourself.”

## Runtime state to preserve

- The DC-005 instance `dc005-baseline-20261225-4ca9a37a` retains volumes and credentials after shutdown. The release governance fixtures are under `.local/release-governance/`. The October qualification instances `qual-20261030191508-d2279406` and `tools-20261030191704-20ec01` also retain their volumes and credentials.
- `datacon-default`: workspace and warehouse were stopped on inspection on 2026-12-26. Separate OpenMetadata server and PostgreSQL containers were healthy. They do not establish Datacon catalogue acceptance. The earlier baseline used Docker Engine 29.9.2, Desktop 4.97.0, Compose 5.6.1; ARM64 daemon with four CPUs and about 13.6 GiB memory.
- Workspace image observed during acceptance: `sha256:9dbfb558c35f2859e8c1a759e10ef08c353df41a08dc976838f9fd742e306a0e`. Later documentation-only rebuilds can change the image ID; consult the recorded runtime evidence and current image inspection.
- `qual-20261029223211-e63f2e99`: qualification containers removed after success; volumes and matching credentials retained. Sanitised raw output is in `.local/qualification/core-locks-arm64/`. The default containers and dirty Opharma probe were rechecked unchanged afterwards.
- `acceptance-20261029-core`: stopped after successful fresh-instance checks; its volumes and `.local/instances/acceptance-20261029-core/` credentials are retained. Do not reuse this name with `fresh`.
- Opharma checkout: `/workspaces/opharma-2026-10-29T17-33-23Z-4729fa81`, detached at `b43c6897f6bdda2adcf60fc468fe8aaff31f52eb`. Create a delivery feature branch before changing its business code.
- Reference evidence/database: `/workspaces/.datacon-evidence/opharma-2026-10-29T17-33-23Z-4729fa81/`. Only reports and hashes were copied into Datacon; runtime databases remain in the volume.
- A deliberate uncommitted `.datacon-retention-20261029.txt` probe remains in that checkout and the developer home. The database probe is `workspace.datacon_retention_20261029`. Both are acceptance artefacts; their survival is recorded. No original project file was modified.
- Local lifecycle harness/log: ignored `.local/acceptance/`. Credentials: ignored `.local/instances/`. Preserve them with their volumes; never commit them or rotate passwords for existing databases.

The 2026-10-30 qualification instances `projects-20261029230440-d2e0ed`, `qual-20261029230640-b21be4b9` and graphical instance `projects-20261029230140-2e22c5` have had only their containers/network removed; all volumes, credentials and dirty source checkouts remain. Raw evidence lives in ignored `.local/project-qualification/` and `.local/qualification/2026-10-30-core-projects/`. The graphical instance retains `editor-acceptance.txt` as an uncommitted probe. The default instance was rechecked running/healthy with its original dirty Opharma probe intact.

## Earlier acceptance

See [runtime](docs/evidence/2026-10-29-core-runtime.md), [project isolation](docs/evidence/2026-10-30-delivery-workspaces.md), [toolchain](docs/evidence/2026-10-30-toolchain.md) and [release governance](docs/evidence/2026-10-30-release-governance.md) for the original runs. The [backlog](BACKLOG.md) records later evidence.
