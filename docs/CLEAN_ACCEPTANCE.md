# Test a committed delivery on its pinned release

Use `./datacon accept` from a current Datacon checkout when a delivery has a committed [release pin](RELEASES.md#independent-delivery-pin). This command can check the published core preview even though that older launcher predates the command.

## Before you start

- Use a trusted, reviewed delivery checkout. The command executes its tests. A passing result does not grant approval to the delivery or its dependencies.
- Install the [core prerequisites](CORE_QUICKSTART.md#prerequisites) and a signed-in GitHub CLI with `release verify-asset`. Allow access to GitHub and the image registries.
- Commit a regular `datacon.lock.json` at the delivery root on a review branch. Select the native Linux container target for this machine. The core exercise needs `workspace-python` and `postgres-duckdb`. Follow your delivery's review process before adopting the pin.
- Choose a new private output directory outside both source repositories. Allow Docker to bind mount it. Treat this directory as sensitive. It will hold a platform checkout with generated database credentials.

## Run the suite

From Datacon, set `delivery` to the independent checkout. This example uses the Opharma layout. The selected commit must already contain the pin.

```sh
delivery=../opharma
revision=$(git -C "$delivery" rev-parse HEAD)
output="../accept-$(date -u +%Y%m%d%H%M%S)"
./datacon accept --delivery "$delivery" --revision "$revision" \
  --workdir pharma-commercial-lab --output "$output" -- \
  python -m unittest discover -s tests -v
```

The runner checks out the requested commit in a new clone. Uncommitted edits and ignored files stay in the original checkout. It rejects committed virtual environments, `node_modules`, Python bytecode and submodules. Commit the work on a local branch before testing it. A detached revision that the clone cannot reach will fail checkout.

The runner verifies the manifest, GitHub attestation and tag against the delivery pin. It checks the native architecture, starts a unique workspace and warehouse, compares the runtime fingerprint, provisions a fresh project database and runs the SQL smoke test. Pins selecting quality contracts or Snowflake clients also trigger the separate toolchain smoke job. Your command runs in the workspace with the project identity.

## Read the result

Require exit status zero and `passed: true` in `$output/acceptance.json`. The receipt identifies the delivery revision, release, verification status, runtime fingerprint and core image IDs. Keep a sanitised summary of the test output with the review. The receipt omits arbitrary command arguments and output.

If the command fails, inspect the stage and terminal output. A delivery failure leaves `passed: false`. Preserve that evidence and choose a new output path for the next attempt. The runner stops its own containers and retains volumes. If interrupted, read the instance name from the terminal and run `./datacon --instance <name> down` from the generated platform checkout.

Use `up` on your original instance to resume work. Keep its checkout, volumes and private state together. Never use a global prune to clean up an acceptance run.

[Read the isolation rehearsal](evidence/2026-12-26-acceptance.md).
