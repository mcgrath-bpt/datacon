"""Run a committed delivery against its published Datacon pin in a new instance."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import uuid

import projects
import releases


def add_parser(commands):
    parser = commands.add_parser("accept", help="Test a committed delivery on its immutable core release")
    parser.add_argument("--delivery", required=True, type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--workdir", default=".")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)


def environment():
    # The Docker client and GitHub CLI still need their normal host configuration.
    return {k: v for k, v in os.environ.items() if not k.startswith(
        ("COMPOSE_", "PYTHON", "NODE_", "DATACON_", "GIT_", "PG", "VIRTUAL_ENV", "CONDA_"))
        and k not in {"DOCKER_DEFAULT_PLATFORM", "BUILDX_BUILDER", "DATABASE_URL"}} | {
            "COMPOSE_DISABLE_ENV_FILE": "1", "PYTHONNOUSERSITE": "1"}


def checkout(source, revision, target, env):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Specify the full delivery commit, not a branch.")
    subprocess.run(["git", "clone", "--no-local", "--no-checkout", "--", str(source), str(target)],
                   env=env, check=True)
    subprocess.run(["git", "checkout", "--detach", revision], cwd=target, env=env, check=True)
    if releases.git(target, "rev-parse", "HEAD") != revision:
        raise ValueError("Delivery revision mismatch")
    for entry in releases.git(target, "ls-files", "--stage", "-z").split("\0"):
        if not entry:
            continue
        mode, path = entry.split("\t", 1)
        if (mode.startswith("160000") or set(Path(path).parts) & {"node_modules", ".venv", "venv", "__pycache__"}
                or path.endswith((".pyc", ".pyo"))):
            raise ValueError("Clean acceptance excludes submodules and dependency overlays")
    if releases.git(target, "status", "--porcelain", "--ignored"):
        raise ValueError("Unexpected files in clean checkout")
    pin = target / "datacon.lock.json"
    if pin.is_symlink() or not pin.is_file():
        raise ValueError("Commit a regular datacon.lock.json at the delivery root")
    return pin


def platform_checkout(pin, output, env):
    lock = json.loads(pin.read_bytes())
    tag = lock["release"]
    if not isinstance(tag, str) or not tag.startswith("v") or not releases.VERSION.fullmatch(tag[1:]):
        raise ValueError("Invalid release tag")
    platform = output / "platform"
    subprocess.run(["git", "clone", "--depth", "1", "--branch", tag,
                    "https://github.com/" + releases.REPOSITORY + ".git", str(platform)], env=env, check=True)
    manifest = output / "datacon-release.json"
    subprocess.run(["gh", "release", "download", tag, "--repo", releases.REPOSITORY, "--pattern",
                    manifest.name, "--dir", str(output)], env=env, check=True)
    verified = releases.verify(platform, manifest, pin)
    if not {"workspace-python", "postgres-duckdb"}.issubset(verified["capabilities"]):
        raise ValueError("The acceptance workload requires workspace-python and postgres-duckdb")
    return platform, verified, json.loads(manifest.read_bytes())["source"]["runtime_inputs_sha256"]


def execute(args, output, evidence):
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        raise ValueError("Provide a delivery test command after --")
    workdir = projects.workdir(args.workdir)
    env = environment()
    delivery = output / "delivery"
    pin = checkout(args.delivery.resolve(strict=True), args.revision, delivery, env)
    evidence.update(revision=args.revision, workdir=workdir, stage="release")
    platform, verified, digest = platform_checkout(pin, output, env)
    evidence.update(platform=verified, runtime_inputs_sha256=digest, stage="target")
    instance = evidence["instance"]

    def cli(*argv, capture=False):
        result = subprocess.run([str(platform / "datacon"), "--instance", instance, *argv], cwd=platform,
                                env=env, check=True, text=True, stdout=subprocess.PIPE if capture else None)
        return result.stdout

    info = json.loads(cli("doctor", "--json", capture=True))
    target = {"aarch64": "arm64", "arm64": "arm64", "x86_64": "amd64", "amd64": "amd64"}
    if not info["native_architecture_match"] or verified["target"] != "local-linux-" + target[info["daemon_architecture"]]:
        raise ValueError("Delivery target must match the native host and Docker architecture")
    evidence["stage"] = "initialise"
    cli("init")
    try:
        cli("project", "add", "delivery", "--host-path", str(delivery), "--workdir", workdir)
        cli("up")
        evidence["stage"] = "baseline"
        ready = json.loads(cli("doctor", "--require-ready", "--json", capture=True))
        if ready["services"]["workspace"]["runtime_inputs_sha256"] != digest:
            raise ValueError("Workspace differs from the published baseline")
        evidence["images"] = {k: v["image"] for k, v in ready["services"].items()}
        cli("project", "provision", "delivery")
        project = ("project", "exec", "delivery", "--")
        cli(*project, "python", "/opt/datacon/scripts/smoke.py")
        if "quality-contracts" in verified["capabilities"] or "snowflake-client" in verified["capabilities"]:
            evidence["stage"] = "toolchain"
            cli("tools")
        evidence["stage"] = "delivery"
        cli(*project, *command)
        evidence["stage"] = "shutdown"
    finally:
        cli("down")


def handle(args):
    output = args.output.resolve()
    if output.is_relative_to(args.delivery.resolve()):
        raise releases.ReleaseError("Choose a new output directory outside the retained delivery.")
    try:
        output.mkdir(mode=0o700, exist_ok=False)
    except OSError as error:
        raise releases.ReleaseError("Choose a new output directory under a writable parent.") from error
    evidence = {"instance": "accept-" + uuid.uuid4().hex[:16], "stage": "checkout", "passed": False}
    try:
        execute(args, output, evidence)
        evidence.update(stage="complete", passed=True)
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as error:
        evidence["error"] = type(error).__name__
        message = str(error) if type(error) in (ValueError, releases.ReleaseError) else type(error).__name__
        raise releases.ReleaseError(f"Acceptance failed at {evidence['stage']}: {message}") from error
    finally:
        evidence["finished"] = datetime.now(timezone.utc).isoformat()
        projects.save_json(output / "acceptance.json", evidence)
        print("Acceptance evidence:", output / "acceptance.json")
    return 0
