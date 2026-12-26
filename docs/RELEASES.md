# Platform releases and delivery adoption

The immutable [v0.1.0-rc.1](https://github.com/mcgrath-bpt/datacon/releases/tag/v0.1.0-rc.1) core preview builds from source at `1aa9d2c`. The ODCS inventory and PostgreSQL DDL commands landed later in [PR #6](https://github.com/mcgrath-bpt/datacon/pull/6) at `a34552c`. The preview includes a manifest, an example Linux ARM64 delivery pin and qualification evidence. Each delivery reviews its own pin.

## Identity and support

A release comprises an exact `vMAJOR.MINOR.PATCH` (or `-rc.N`) tag, its 40-character Git commit, and a `datacon-release.json` asset. The asset binds the commit/tree, runtime-input SHA-256, exact input hashes, capability catalogue, host evidence and limitations. Version names and moving branches alone are insufficient adoption pins. GitHub release immutability must be enabled before publication: its signed attestation binds the assets and tag, which become immutable when published. See [GitHub's immutable-release behaviour](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases).

The first release uses reproducible source builds from the pinned commit and existing digest/hash locks. It does not claim published Datacon OCI images. Base/warehouse image digests and complete dependency locks remain in the source manifest. Record the actual built image IDs in acceptance evidence; do not present those local image IDs as registry digests. If registry images are introduced, publish multi-platform images by digest and qualify them before adding them to the release manifest.

Before 1.0, a minor release may change interfaces. A patch preserves documented commands, project bindings and retained data. From 1.0, breaking changes require a major version. Every release states supported capabilities and targets, dependency changes, migration and recovery steps, and remaining limitations.

## Adoption deadlines

The Tech Lead supports the latest approved minor line. Each delivery team owns its [reviewed pin](#independent-delivery-pin) and must complete adoption before support for its current line ends.

| Release | Adoption policy |
| --- | --- |
| Major | The Tech Lead and affected teams agree an explicit migration plan and deadline. |
| Minor | Teams on the preceding minor line have **45 calendar days** from publication of the approved successor to adopt the new minor line. Support for the preceding line ends at that deadline. |
| Routine patch | Adopt at the next convenient opportunity. A patch does not restart the minor release window. |
| Critical security fix | Adoption is mandatory by the accelerated deadline in the release notes. This overrides the normal schedule. |
| Release candidate | Evaluation is optional. A newer candidate or the corresponding final release supersedes it immediately. Candidates carry no production support commitment and do not start a minor release window. |

The Tech Lead records the affected versions, replacement and applicable deadline in the release notes, including the reason for any accelerated deadline. Use UTC for publication and deadline timestamps. For example, publication on 2027-01-01 at 12:00:00 UTC ends support for the preceding minor line on 2027-02-15 at 12:00:00 UTC.

End of support leaves existing pins and published artefacts intact. No unattended upgrade or data migration is permitted. `release verify` checks release identity and publication. Delivery teams check the support deadline separately.

Current evidence is from an existing macOS ARM64/Docker Desktop host and native Linux AMD64 CI. Actual Windows/WSL, fresh-machine onboarding, the 4-GiB/two-vCPU allocation, and native Snowflake remain unqualified. The [local catalogue](evidence/2026-12-26-catalogue.md) awaits DEP-002 approval before release. Local Snowflake connector imports/SQL compilation do not qualify packages inside Snowflake.

## Prepare and publish

1. Obtain Tech Lead review of dependency decisions, the capability catalogue, compatibility notes and qualification evidence. Merge through the normal PR route. The deferred reviewer configuration below must be resolved before claiming enforced review.
2. Use a clean checkout of the exact release commit. Run host tests and appropriate native qualification on ARM64 and AMD64; retain sanitised evidence tied to that commit/runtime fingerprint. Do not reuse old runtime evidence after runtime inputs change. Write final release notes with the scope and explicit unsupported targets.
3. Set `NEXT_VERSION` to an unused candidate version without the leading `v`. Prepare the asset outside the checkout or under ignored local state:

   ```sh
   ./datacon release catalogue
   ./datacon release candidate --version "$NEXT_VERSION" --output /tmp/datacon-release.json
   ```

   Candidate generation refuses dirty source, untracked files and ignored runtime overlays. It is deterministic and refuses to overwrite an existing file. It does not execute native qualification, attest the result or grant approval.
4. Audit the remote with `python3 scripts/repository_rules.py`. Inspect the audit before publication. Under the user-approved interim administrator arrangement, the deferred owner-review result is not a blocker; record that exception explicitly in the release decision. Confirm the two required native jobs and governance check succeeded for the release revision. Create a draft GitHub release at that exact commit, attach the manifest and sanitised qualification evidence, and inspect the complete draft. Keep credentials, database files and delivery checkouts out of release assets.
5. The Tech Lead approves the concrete draft and publishes it. GitHub creates the immutable release attestation. Verify the published asset with `gh release verify-asset <tag> /tmp/datacon-release.json --repo mcgrath-bpt/datacon`, and inspect the immutable flag and tag commit. Publication is a separate action; no Datacon command performs it implicitly. Corrections require a new release/version. Titles and release notes can still change, so security/compatibility decisions belong in the pinned manifest/source too.

Administrative release verification currently uses GitHub CLI 2.102.0, observed on this host; a CLI supporting `release verify-asset` is required. It is not a delivery-container prerequisite. The [GitHub CLI manual](https://cli.github.com/manual/gh_release_verify-asset) describes asset verification.

## Independent delivery pin

A delivery commits a small `datacon.lock.json` through its own reviewed PR. It stores identity and requested capabilities only; it does not copy Datacon source or add a competing toolchain. The following example uses the published preview commit and manifest digest. Review the target and capabilities for your delivery.

```json
{
  "schema_version": 1,
  "repository": "mcgrath-bpt/datacon",
  "release": "v0.1.0-rc.1",
  "commit": "1aa9d2cadd48fdc0b50accf8b26f05d6a2198a61",
  "manifest_sha256": "9d3a2bc18f295083dd2e23a946ca8f2ef38bfe07686ec2262f854d68e4e99629",
  "target": "local-linux-arm64",
  "capabilities": ["workspace-python", "postgres-duckdb", "quality-contracts"]
}
```

Use `local-linux-amd64` for the native AMD64 container runtime. The host evidence remains separate. Retrieve the manifest from the named immutable release, check out Datacon at the pinned commit in its own checkout, then run:

```sh
./datacon release verify --manifest /tmp/datacon-release.json --pin /path/to/delivery/datacon.lock.json
```

The command checks the reviewed digest, exact checkout identity, catalogue/policy, requested capabilities and target, then verifies immutable publication, the signed asset attestation and remote tag commit. Any failed gate exits non-zero. `--offline` runs only the content checks and returns `CONTENT_ONLY`; it cannot satisfy release publication or delivery approval. A malicious or unreviewed delivery pin is not a trust root: protect the delivery's pin, lockfiles, CI and dependency manifests with Tech Lead ownership and required review.

`doctor` reports a static development label for the local build. Use `release verify` to check publication and the delivery pin. Readiness and a matching runtime fingerprint are not release approval. Release verification does not execute the delivery, exclude personal package overlays from its runtime or certify its business outputs; the full clean-execution boundary remains DC-033.

For upgrades, review the release notes and pin diff, select the new commit in a separate platform checkout, and run the project's committed revision in a uniquely named acceptance instance. Preserve the retained instance and its credentials. Promote the delivery pin only after its tests, capability/target checks and migration evidence pass. Roll back by selecting the previous reviewed pin and matching retained state. If a migration changes data incompatibly, restore a tested backup into a new scoped instance; never point older code at incompatible data or reset another project.

## Repository controls and deferred reviewer

[The required-check rules](../governance/github-main.json) require PRs, resolved review threads and up-to-date `core-amd64`, `toolchain-amd64` and `governance` checks from the observed GitHub Actions application ID **15368**. They deny branch deletion and force pushes for ordinary contributors. On 2026-10-30 the user added repository administrators (role ID 5) with `always` bypass; this accepted interim exception also permits bypassing PR and CI requirements. Continue using tested PRs for routine changes. Apply and read back this configuration with:

```sh
python3 scripts/repository_rules.py --apply
```

This also enables immutability for future releases. The command intentionally exits non-zero until **both** rulesets and release immutability match. Under the user-approved interim administrator arrangement, a missing owner-review rule is a reported limitation, not an operational blocker; other mismatches still require investigation. It does not delete unrelated rulesets.

The user deferred creating a second account on 2026-10-30 and subsequently accepted administrator bypass so work can proceed without that account. Required approvals are therefore **not active**. The current account `mcgrath-bpt` is the only collaborator and cannot approve its own PRs. [CODEOWNERS](../.github/CODEOWNERS) names the platform owner; this is routing, not enforcement. CI gates cannot prove Tech Lead approval and a policy-changing PR could still be merged by its author. Do not mark DC-032 complete on this basis.

After the second account has write permission, add both authorised reviewers to CODEOWNERS on the default branch, check the scope, then run:

```sh
python3 scripts/repository_rules.py --apply --activate-review
```

[The additional review rules](../governance/github-review.json) require one code-owner approval, dismiss stale approvals and require approval of the latest reviewable push, with no bypass actors. A repository administrator can still change policy through settings; review controls protect ordinary merges, not against an administrator deliberately removing controls. GitHub documents [code ownership](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners) and [rulesets](https://docs.github.com/en/rest/repos/rules).

Activation acceptance must use a disposable PR: show an unapproved baseline/dependency change blocked, a changed commit invalidating approval, a missing/failed required check blocking merge, and the approved/current checks allowing merge. Inspect the remote rule evaluation and PR state; local JSON/tests alone do not prove enforcement. Repeat the applicable ownership/review controls in Opharma before claiming delivery dependency enforcement. Do not make unauthorised business-code changes there.
