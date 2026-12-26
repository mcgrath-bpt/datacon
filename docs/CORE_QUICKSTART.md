# First core increment

The immutable [v0.1.0-rc.1](https://github.com/mcgrath-bpt/datacon/releases/tag/v0.1.0-rc.1) core preview builds from source at `1aa9d2c`. The ODCS inventory and PostgreSQL DDL commands landed later in [PR #6](https://github.com/mcgrath-bpt/datacon/pull/6) at `a34552c`. The [core locks](evidence/2026-10-29-core-locks.md) passed on ARM64 and AMD64. Fresh-machine, Windows and capped resource acceptance remain open.

New to Datacon? Start with [your first run](ONBOARDING.md).

For a new instance with reference replay and SQL quality checks, follow the [local S1–S5 guide](LOCAL_PIPELINE.md).

## Prerequisites

Use macOS or Linux, including the Linux side of WSL 2. The host needs Git, stable Python 3.12 or later, Docker and a Compose plugin supporting `up --wait`. Start Docker Desktop/the Docker daemon and ensure the terminal can access it. Windows acceptance must separately exercise WSL package 3.0.3.

The container targets Python 3.15.2, the latest stable release verified on 2026-10-29. The shell launcher tries installed `python3.15`, `python3.14`, `python3.13`, `python3.12`, then a qualifying `python3`; it rejects pre-releases and versions below 3.12. Set `DATACON_PYTHON` to an executable path for an explicit choice. Editor initialisation uses this same selector. Use `./datacon doctor --json` to check the selected host interpreter. `.python-version` records the desired development version for compatible version managers.

Allocate two CPUs and 4 GiB to Docker for the intended core measurement. The workspace is capped at 768 MiB and the warehouse at 1536 MiB; these limits leave headroom for the VM and do not establish that the target workload fits. Running additional instances increases total consumption.

### Measuring the core resource envelope (DC-005)

The `core-budget-amd64` CI job runs [the measurement script](../scripts/qualify_budget.py) twice on a dedicated Linux runner with systemd and cgroup v2. Each run puts both core services under a single 200% CPU quota and 4 GiB memory ceiling with swap disabled. It verifies container membership, smoke results, all 14 reference checkpoints, replay, restart and kernel OOM counters. The JSON artifact records startup and replay times, idle and peak bytes, volume sizes and image sizes. Image sizes include shared layers. Fresh startup includes the build and any pulls. The second run can use cached layers.

[AMD64 run 51999956404](https://github.com/mcgrath-bpt/datacon/actions/runs/51999956404) tested PR #15 at head `d6e7811` on 2026-12-26. Both instances completed 14 checkpoints and identical replay with zero OOM events. The [two receipts](evidence/2026-12-26-core-budget.json) record the same runtime fingerprint and Opharma commit. Times are wall-clock seconds. Reference time includes checkout, delivery tests, hydration and replay.

| Instance | Fresh start | Reference | Restart | Fresh idle (MiB) | Shared peak (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| First | 28.37 | 31.46 | 10.84 | 72.2 | 185.8 |
| Second | 10.84 | 31.48 | 10.84 | 71.7 | 185.2 |

This budget covers the running services. It excludes BuildKit, the Docker daemon and host overhead. The separate whole-VM procedure follows.

Use a dedicated native Docker daemon with a two-vCPU, 4 GiB allocation. Record the configured allocation and the daemon's reported resources before starting. On a shared Docker Desktop daemon, arrange downtime before changing the allocation. Keep catalogue services and other workloads out of the measurement.

```sh
docker info --format 'CPUs={{.NCPU}} memory_bytes={{.MemTotal}} architecture={{.Architecture}}'
docker ps --format '{{.Names}} {{.Status}}'
instance="dc005-$(date -u +%Y%m%d%H%M%S)"
time ./datacon fresh "$instance"
./datacon --instance "$instance" doctor --require-ready --json
docker stats --no-stream "datacon-$instance-workspace-1" "datacon-$instance-warehouse-1"
time ./datacon --instance "$instance" smoke
time ./datacon --instance "$instance" reference
for service in workspace warehouse; do
  docker exec "datacon-$instance-$service-1" sh -c 'cat /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.events'
done
docker system df -v
./datacon --instance "$instance" down
time ./datacon --instance "$instance" up
./datacon --instance "$instance" doctor --require-ready --json
./datacon --instance "$instance" down
```

Record whether the first start included image pulls or builds. Sample VM memory before startup and throughout the workload using the VM host's process or hypervisor metrics, recording the metric and sampling interval. Container memory peaks can occur at different times and exclude VM overhead. Use the disk report to identify the instance volumes and image footprint, including shared layers. Retain the reference reports and confirm 14 checkpoints on initial hydration and replay. Repeat on a second fresh instance before setting a regression budget. Record any OOM, restart or incomplete run and retain the named volumes for inspection.

Run commands below from the Datacon checkout. No host Python packages are required for the launcher or its tests.

```sh
./datacon check
./datacon config
./datacon doctor
./datacon up
./datacon smoke
./datacon reference
./datacon shell
```

`check` runs host unit tests. `config` validates Compose without a daemon. `doctor` reports the selected host interpreter, workspace target and Docker status, distinguishing denied access from an unreachable daemon without exposing raw credential-bearing errors. `doctor --require-ready` additionally checks healthy core services and matching image/input identity; see [diagnostics](TOOLCHAIN.md#read-only-diagnosis). `up` creates local credentials once, builds the candidate workspace and waits for workspace/warehouse readiness. Build and reference checkout require network access to package/image registries and GitHub.

Both long-running services use `restart: unless-stopped`, the Compose equivalent of `docker run --restart=unless-stopped`. This applies through `up`, `fresh`, direct Compose and the Dev Container descriptor. Docker restarts these containers after an exit or daemon restart unless they were explicitly stopped. `down` removes the containers, so use `up` to create them again. Future long-running platform services follow the same policy; one-off jobs remain finite. See [Docker's restart policy documentation](https://docs.docker.com/engine/containers/start-containers-automatically/).

`smoke` verifies a non-root workspace, dependency consistency, a non-superuser database role, forced RLS under PostgreSQL and DuckDB execution, and an actual DuckDB query plan. Its test table is rolled back. This is a small acceptance case; concurrent execution, cancellation and the fuller DC-010 access matrix remain work.

`reference` creates a new independent Git checkout under `/workspaces/opharma-<timestamp>-<suffix>` at the reviewed commit. It validates ODCS, requires the recorded 35 tests with one skip, generates a new fixture, [validates the inputs](DELIVERY_WORKSPACES.md#check-delivery-inputs) before loading, runs 14 checkpoints and checks that identical replay preserves every table's row multiset. Different counts fail visibly. It saves evidence under `/workspaces/.datacon-evidence/<checkout-name>/`, including actual test counts, contract/fixture hashes and the reference revision. Failed runs retain their checkout and any evidence already written. This is an evaluator workflow containing expected answers; it is unsuitable as an isolated agent-builder workspace.

## Develop in an independent repository

Inside `./datacon shell`, clone/open your project in `/workspaces`. Configure your own Git identity and credentials for commits/pushes. Datacon does not mount your whole host home or its Docker socket. The reference checkout starts at a detached commit; create a project feature branch before making delivery changes.

The workspace contains Python, Git, SSH client, Make, `psql` and the pinned JSON Schema dependency set. Platform tools and guidance are available under `/opt/datacon`. Personal tools can be installed into user-owned environments. Reproducible delivery dependencies still require the platform/Tech Lead process.

For SQL, use the configured `PGHOST`, `PGDATABASE` and `PGUSER`. The default developer credential is mounted in the workspace; registered project credentials are mounted separately. Supply it to an individual `psql` process when needed:

```sh
PGPASSWORD="$(cat /run/secrets/developer_password)" psql
```

The warehouse exposes no host port. Use [the delivery workspace commands](DELIVERY_WORKSPACES.md) to register host-mounted or volume checkouts, provision a separate database/role for each project, and select its directory and credentials with `project exec` or `project shell`. The original instance-level developer role remains available. Each checkout retains its own Git history and remote.

## Retain work or start fresh

```sh
./datacon down
./datacon up
./datacon fresh delivery-002
./datacon --instance delivery-002 shell
./datacon --instance delivery-002 down
```

`down` removes only the selected instance's containers/network and preserves named volumes. `up` resumes those volumes and credentials. `fresh` requires an unused name and creates separate workspace, home and database volumes; it refuses existing state or Docker resources. It never deletes the retained instance. DC-033 also requires a [verified release pin](RELEASES.md#independent-delivery-pin), a committed delivery revision and evidence that personal packages cannot satisfy the run.

Project checkouts live in the `workspaces` volume; personal home state lives in `developer-home`; database files live in `warehouse-data`. Names are scoped by the Compose project `datacon-<instance>`. The explicit `project reset-db` command resets only one managed project database; no checkout reset or volume prune command is supplied. Never use `docker compose down --volumes` for routine shutdown.

Local passwords are generated under ignored `.local/instances/<instance>/`. Their parent directory is owner-only (`0700`); individual files are read-only (`0444`) so Compose bind-mounted secrets can be read by the non-root container users. Preserve this directory with the instance's volumes. Missing credentials are an error, not an automatic password rotation. If the local state has been lost while Docker volumes remain, restore credentials before resuming; do not recreate arbitrary passwords for an existing database.

To use only the workspace for a new instance:

```sh
./datacon --instance editing up --workspace-only
```

This selects services to start; it does not stop an already-running warehouse. Use `down` first if changing an existing core instance to workspace-only operation.

## Editor entry point

Open Datacon in an editor supporting Dev Containers, then reopen using `.devcontainer/devcontainer.json`. The descriptor initialises local credentials and starts the default instance's workspace and warehouse, opening `/workspaces` as user `developer`. Leave `COMPOSE_PROJECT_NAME`, `DATACON_INSTANCE` and `DATACON_STATE_DIR` unset for this default editor route. For a named instance and delivery, use `./datacon --instance <instance> project editor <project>` and open the printed folder; see [the editor procedure](DELIVERY_WORKSPACES.md#open-the-delivery-in-vs-code). The descriptor deliberately leaves services running when the editor closes; use `./datacon down` to stop them. The installed VS Code Dev Containers CLI exercised the default descriptor on 2026-10-29. Actual graphical attachment, the project terminal identity and saving/reopening a delivery file passed on the existing Mac on 2026-10-30; see [delivery evidence](evidence/2026-10-30-delivery-workspaces.md). Fresh-machine and Windows/WSL acceptance remain outstanding.

## Candidate versions and evidence boundary

| Component | Candidate | Qualification remaining |
| --- | --- | --- |
| Workspace image | `python:3.15.2-slim-bookworm`, digest pinned in Dockerfile | Snapshot repositories and full architecture inventories enforced; two uncached builds passed on ARM64/AMD64 |
| Warehouse image | `pgduckdb/pgduckdb:17-v1.1.1`, digest pinned in Compose. PostgreSQL 17.7, SQL extension 1.1.0 | ARM64 and AMD64 smoke passed. See the [DC-010 matrix and 18.7 evaluation](evidence/2026-12-26-warehouse.md). |
| Python dependency set | Exact versions in `requirements/workspace.txt`, including `jsonschema==4.26.0` and `rpds-py==2026.9.1` | Binary-only, hash-checked installs passed on ARM64/AMD64 with identical repeated inventories |
| Opharma | Commit in `platform/reference.json` | Local reference and identical replay passed; native Snowflake remains separate |

These core inputs now have OS inventories, dated Debian snapshots and wheel hashes. Both external image inputs use immutable digests; Compose's local workspace build tag is not a release identity. Docker builds enforce the OS inventory, binary-only hash-checked installs and `pip check`. See [core locks and qualification](CORE_LOCKS.md) for the shared local/CI command, evidence policy and deliberate lock refresh procedure. GX, Data Contract CLI and SQL drivers are provided by the [optional toolchain](TOOLCHAIN.md), invoked explicitly with `./datacon tools`. Its Python 3.14.8 interpreter is isolated from the Python 3.15.2 workspace. Native Snowflake execution remains a separate acceptance gate.

Python 3.15.2 was released on 2026-10-25. The official image manifest lists the selected tag for ARM64 and AMD64. `rpds-py` was updated from 0.30.0 to 2026.9.1 because that release publishes CPython 3.15 Linux wheels for both target architectures. Registry metadata does not establish installation or runtime compatibility. See [Python downloads](https://www.python.org/downloads/) and [rpds-py 2026.9.1](https://pypi.org/project/rpds-py/2026.9.1/).

Observed runtime checks and remaining limits are recorded in [the core runtime evidence](evidence/2026-10-29-core-runtime.md). The [initial candidate evidence](evidence/2026-10-29-core-candidate.md) preserves the earlier access diagnosis.

Sources: [official Python image manifest](https://github.com/docker-library/official-images/blob/master/library/python), [pg_duckdb image build matrix](https://github.com/duckdb/pg_duckdb/blob/v1.1.1/.github/workflows/docker.yaml), [pg_duckdb settings](https://github.com/duckdb/pg_duckdb/blob/v1.1.1/docs/settings.md), [Compose profile behaviour](https://docs.docker.com/compose/how-tos/profiles/) and [Dev Container reference](https://github.com/devcontainers/spec/blob/main/docs/specs/devcontainerjson-reference.md).
