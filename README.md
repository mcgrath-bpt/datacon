# Datacon

A versioned development environment and working method for building governed data pipelines in independent delivery repositories.

**[Start your first run](docs/ONBOARDING.md)** · [Watch the 12-second release note](docs/WHATS_NEW.md)

The immutable [v0.1.0-rc.1](https://github.com/mcgrath-bpt/datacon/releases/tag/v0.1.0-rc.1) core preview builds from source at `1aa9d2c`. The ODCS inventory and PostgreSQL DDL commands landed later in [PR #6](https://github.com/mcgrath-bpt/datacon/pull/6) at `a34552c`. See the [toolchain guide](docs/TOOLCHAIN.md#export-coverage) for the supported contract subset.

Independent deliveries can now share an instance with host/volume checkouts, separate SQL identities and scoped database reset. The [delivery workspace guide](docs/DELIVERY_WORKSPACES.md) explains the commands; [acceptance evidence](docs/evidence/2026-10-30-delivery-workspaces.md) records native ARM64/AMD64 two-project checks and actual Mac graphical attachment.

Use the [core quick-start](docs/CORE_QUICKSTART.md) for commands, persistence behaviour and the current evidence boundary. Start with `./datacon check`, `./datacon config` and `./datacon doctor`. Use [the optional toolchain](docs/TOOLCHAIN.md) for `./datacon tools`, offline ODCS validation and GX checks.

[Release preparation and adoption](docs/RELEASES.md) define immutable manifest/commit pins and upgrade support. [Dependency requests](docs/DEPENDENCIES.md) define the route from personal experiment to delivery capability. `./datacon release catalogue` lists qualified capabilities; Opharma adoption and independent owner review remain open.

For the next session, read [HANDOVER.md](HANDOVER.md) first. The workspace targets Python 3.15.2; host commands require stable Python 3.12 or later. Git, Docker and GitHub access succeeded with session approval; recheck access when resuming.

## Run all five Opharma scenarios

Run `./datacon pipeline example-all` with an unused name. The [local pipeline guide](docs/LOCAL_PIPELINE.md) covers replay, PostgreSQL, GX evidence and optional private OpenMetadata publication. The reviewed S1 identity rate triggers an expected ALERT. These commands require the development checkout.

The [authenticated catalogue](docs/CATALOGUE.md) publishes ownership, glossary terms, lineage and 58 quality cases. Start all five services with `./datacon --instance example-full up --full`.

Use [clean acceptance](docs/CLEAN_ACCEPTANCE.md) to test a committed delivery against its verified release in a new instance.

Independent projects can [check delivery inputs](docs/DELIVERY_WORKSPACES.md#check-delivery-inputs) before loading and compare later runs with the original receipt.

## Start here

1. Read [how we intend to work](docs/WORKING_GUIDE.md).
2. Read [the architecture and delivery plan](PLAN.md).
3. Use [the prioritised backlog](BACKLOG.md) to select work and record evidence.
4. Inspect [the Opharma reference](docs/OPHARMA_REFERENCE.md) for the first real delivery case.

The [operating model](docs/OPERATING_MODEL.md) defines Tech Lead ownership, personal experimentation, approved dependencies and clean versus retained workspaces.

The initial direction is local development with PostgreSQL/pg_duckdb, ODCS contracts, Great Expectations Core and versioned semantics. Native Snowflake checks await development credentials. **OpenMetadata is included in Datacon v1**, with a dedicated PostgreSQL database, Elasticsearch and ingestion tooling. The [v1 service inventory](docs/V1_SERVICES.md) defines five long-running containers for the full local platform and a two-container core mode for lighter daily work.

The target core envelope is 4 GiB and two vCPUs; the [baseline run](BACKLOG.md#dc-005--enforce-a-modest-resource-envelope) used four CPUs and 13.6 GiB. Supported-host acceptance will cover macOS ARM64 and Windows/WSL package 3.0.3 with a WSL 2 Linux distribution, alongside Linux AMD64 CI.

The Tech Lead owns Datacon's shared tooling and standards baseline. Developers can experiment locally, but delivery dependencies must be agreed and reproducibly provided through the platform repository. Project repositories own their business contracts, code, semantic models, fixtures and deployment artefacts; they retain independent histories and may depend on each other through explicit interfaces. One Datacon workspace can hold several projects. Clean acceptance uses an approved release without personal additions.

Snowflake Semantic Views and the existing Opharma Power BI TMDL model are distinct native targets. Their shared business meaning will supply context and tests for supervised agent-built pipelines.

The [portable bundle](docs/LOCAL_PIPELINE.md#semantic-bundle) covers S1–S5. PostgreSQL reproduces S2 and S4 from public files. See the [semantic and PostgreSQL evidence](docs/evidence/2026-12-26-semantics.md).

## Next implementation batch

1. **DEP-002**. Review [catalogue acceptance](docs/evidence/2026-12-26-catalogue.md) before adoption. The [S1–S5 run](docs/evidence/2026-12-26-scenarios.md) covers the pinned local delivery. DC-010 passed on ARM64 for PostgreSQL 17.7 and the 18.7 candidate. See the [warehouse evidence](docs/evidence/2026-12-26-warehouse.md) for the upgrade decision.
2. **DC-001 and DC-032**. Review the independent delivery pin and dependency decisions. DEP-001 awaits a Tech Lead decision.
3. **DC-002 to DC-006**. Verify fresh-machine onboarding, Windows with WSL 3.0.3 and the capped core workload.
4. **DC-014 to DC-017**. Run S2, S4 and one Semantic View when Snowflake access is available. Catalogue adoption still requires DEP-002 approval.
