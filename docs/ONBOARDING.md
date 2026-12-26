# Your first Datacon run

Run the five Opharma scenarios on synthetic data, explain an alert, then add a test in your own practice copy. You need no Snowflake credentials or catalogue. [Watch the 12-second preview](WHATS_NEW.md).

## 1. Check your machine

Use a macOS or Linux terminal with Git, stable Python 3.12 or later, `jq`, and Docker with Compose support for `up --wait`. Start Docker. Allow access to GitHub and container registries. On Windows, work inside the WSL 2 Linux filesystem. Windows acceptance is still pending.

Use a new directory and keep the same host terminal open throughout. This exercise uses the development branch. The published core preview predates the pipeline command.

```sh
git --version
docker compose version
git clone https://github.com/mcgrath-bpt/datacon.git
cd datacon
git status -sb
./datacon doctor
```

Look for `daemon_available: True`. Before startup, `ready: False` is normal. If the daemon is unavailable, check [Docker access](CORE_QUICKSTART.md#prerequisites) before continuing.

## 2. Replay the public data

Choose an unused instance name. If `first-run` is taken, replace it throughout the guide. The pipeline creates the instance itself.

```sh
./datacon pipeline first-run
```

The first build can take several minutes. You should see **ALERT S1–S5, 51 GX checks**. If the command exits unsuccessfully, stop here. Check the last failed stage in [the pipeline guide](LOCAL_PIPELINE.md#outcomes-and-evidence). Preserve the instance and use a new name for another run.

Save the instance and evidence locations for the rest of the exercise.

```sh
first_run() { ./datacon --instance first-run "$@"; }
proof=.local/instances/first-run/pipeline.json
run=$(jq -er '.run' "$proof")
first_run doctor --require-ready
first_run smoke
```

Both checks should exit successfully. Keep the private instance directory with its Docker volumes. Never commit it or paste credentials into a support request.

## 3. Explain the alert

```sh
jq '[.scenarios[].checks[] | select(.outcome == "PASS")] | length' "$proof"
jq '.scenarios.S01.rates[0]' "$proof"
jq '.scenarios.S02 | {snapshot, expected, observed}' "$proof"
```

- All **51** Great Expectations checks passed. They cover table structure, keys, counts and required values.
- S1 found **18 identity exceptions out of 579**. That is 3.11%, above the 2% limit. The business rule raised an alert and the pipeline published the local tables.
- S2 has **576 rows and 578 interactions** at `b014`. A row groups activity by customer, product and date. One row can contain several interactions.

Trace S1 back to the delivery files.

```sh
jq '.bundle.scenarios.S01 | {key, contract, model, sql:.sql.url}' "$proof"
```

Open the links and compare the consumption contract, model and SQL. The key combines `snapshot_id` and `activity_key`. This run verifies local results. Native Snowflake and Power BI execution remain unverified.

## 4. See a bad batch rejected

Run this exercise only on your disposable instance. It injects faulty data into staging and checks the published tables afterwards.

```sh
first_run tools -- python /opt/datacon/scripts/qualify_snapshot.py "$run"
```

Look for `duplicate FAIL` and `validator ERROR`. The first means a duplicate row broke a rule. The second simulates an unavailable validator. The exercise succeeds when it ends with `late collision rolled back, five published tables unchanged`. If it stops early, keep the log and report the failing check.

## 5. Create a practice branch

Copy the pinned delivery inside the workspace. Keep the reference checkout unchanged. Run these commands once.

```sh
first_run exec -- git clone --no-hardlinks "/workspaces/$run" /workspaces/practice
first_run exec -- git -C /workspaces/practice switch -c practice/s1-alert
first_run project add practice --container-path /workspaces/practice --workdir pharma-commercial-lab
first_run up
first_run project provision practice
first_run project list
practice() { first_run project exec practice -- "$@"; }
practice pwd
practice git status -sb
```

Expect `/workspaces/practice/pharma-commercial-lab` and branch `practice/s1-alert`. The project has its own database, `dc_practice`.

For VS Code, run `first_run project editor practice`. Open the folder it prints and select **Dev Containers: Reopen in Container**. Review the configuration before trusting it. Keep running the commands below in the original host terminal.

## 6. Add a regression test

Capture the S1 result from step 3. The Python helper takes a percentage, so pass `2` for the JSON threshold `0.02`.

Run this once to insert an assertion at the start of the existing threshold test. The container runs the edit inside the practice copy.

```sh
practice sed -i '/def test_exact_thresholds_empty_and_over_boundary(self):/a\        self.assertEqual(rate_status(18, 579, 2), "ALERT")' tests/test_lab.py
practice git diff -- tests/test_lab.py
practice git diff --check
practice python -m unittest discover -s tests -k exact_thresholds -v
practice python -m unittest discover -s tests -v
```

Check for exactly one added assertion. The focused test should pass. The pinned suite runs 35 tests with one expected skip for the absent static workbook. If you see warnings, keep them in your notes and check the final test summary.

## 7. Prepare a review

Draft a pull request summary using your evidence. For example,

> **Cover the S1 identity alert.** The new test checks that 18 exceptions in 579 records exceed the 2% threshold. The contract and production logic are unchanged. The focused test passed. The local suite ran 35 tests with one workbook skip. Snowflake was unavailable.

Keep this exercise local. The practice remote points at the reference checkout. **Do not push to it.** For real work, [register your delivery repository](DELIVERY_WORKSPACES.md#register-existing-checkouts), branch from its agreed revision and open the PR there. Link the requirement and test evidence. If a key, threshold or grain changes, review the contract and migration impact with its owner first. See [the working guide](WORKING_GUIDE.md#daily-delivery-method).

## 8. Prove you can resume

```sh
first_run down
first_run up
practice git status -sb
first_run down
```

Your branch and modified test should still be there after restart. The final command stops the containers. Use `./datacon --instance first-run up` to resume later. A database reset deletes project data. Review [reset and recovery](DELIVERY_WORKSPACES.md#reset-only-one-projects-database) before using it.

For the onboarding review, record elapsed time, operating system, whether images were cached, and the first step where you needed help.
