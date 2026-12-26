#!/usr/bin/env python3
"""Dependency-free host entry point; stable Python 3.12+ on macOS or Linux/WSL."""

import argparse
import base64
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import subprocess
import sys

# Also support host tests loading this file by absolute path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import acceptance
import diagnostics
import projects
import releases

ROOT = Path(__file__).resolve().parents[1]
INSTANCE_PATTERN = re.compile(r"[a-z][a-z0-9-]{0,39}\Z")


class DataconError(Exception):
    pass


def instance_name(value):
    if not INSTANCE_PATTERN.fullmatch(value):
        raise DataconError("Instance names must start with a lower-case letter and contain at most 40 lower-case letters, digits or hyphens.")
    return value


def state_path(instance, root=ROOT):
    return root / ".local" / "instances" / instance_name(instance)


def write_instance_config(instance, state):
    ids = json.loads((state / "workspace.json").read_text()) if (state / "workspace.json").exists() else {"uid": 1000, "gid": 1000}
    projects.save_json(state / "instance.compose.json", {
        "name": "datacon-" + instance,
        "services": {"workspace": {"build": {"args": {"WORKSPACE_UID": str(ids['uid']), "WORKSPACE_GID": str(ids['gid'])}}}},
        "secrets": {name: {"file": str(state / name).replace('$', '$$')} for name in ('postgres_password', 'developer_password')},
    })
    projects.compose_overlay(state, projects.read_registry(state))


def initialise(instance, root=ROOT, fresh=False):
    state = state_path(instance, root)
    if fresh and state.exists():
        raise DataconError("That instance already has local state. Choose another name; use up to resume it.")
    if state.exists():
        # Never silently rotate a password for an existing database volume.
        for name in ("postgres_password", "developer_password"):
            path = state / name
            if not path.is_file() or not path.read_text().strip():
                raise DataconError("Instance credentials are incomplete. Restore them from your local backup or use a new instance name.")
        write_instance_config(instance, state)
        return state
    state.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name in ("postgres_password", "developer_password"):
        path = state / name
        with path.open("x") as stream:
            # Compose file secrets are bind mounts: the container's non-root
            # users need read access. The containing host directory is 0700.
            os.chmod(path, 0o444)
            stream.write(secrets.token_urlsafe(32) + "\n")
    ids = {"uid": os.getuid(), "gid": os.getgid()} if platform.system() == "Linux" and os.getuid() > 0 and os.getgid() > 0 else {"uid": 1000, "gid": 1000}
    (state / "workspace.json").write_text(json.dumps(ids) + "\n")
    write_instance_config(instance, state)
    return state


def compose(instance, *arguments, root=ROOT):
    instance_name(instance)
    overlays = [state_path(instance, root) / name for name in ("instance.compose.json", "projects.compose.json")]
    return ["docker", "compose", "--project-directory", str(root), "--project-name",
            "datacon-" + instance, "--file", str(root / "compose.yaml"),
            *(part for overlay in overlays if overlay.exists() for part in ("--file", str(overlay))), *arguments]


def environment(instance, root=ROOT):
    env = os.environ.copy()
    # Prevent ambient profile selection from starting unrelated service groups.
    env.pop("COMPOSE_PROFILES", None)
    env["DATACON_INSTANCE"] = instance_name(instance)
    env["DATACON_STATE_DIR"] = str(state_path(instance, root))
    state = state_path(instance, root)
    if (state / "workspace.json").exists():
        ids = json.loads((state / "workspace.json").read_text())
    elif state.exists():
        ids = {"uid": 1000, "gid": 1000} # Retained instances keep their original ownership.
    else:
        ids = {"uid": os.getuid(), "gid": os.getgid()} if platform.system() == "Linux" and os.getuid() > 0 and os.getgid() > 0 else {"uid": 1000, "gid": 1000}
    if any(type(ids.get(key)) is not int or not 0 < ids[key] < 2**31 for key in ("uid", "gid")):
        raise DataconError("Invalid workspace UID/GID configuration; restore the recorded instance settings.")
    env["DATACON_UID"], env["DATACON_GID"] = str(ids['uid']), str(ids['gid'])
    return env


def run(command, env=None, capture=False, timeout=None):
    try:
        return subprocess.run(command, env=env, text=True, capture_output=capture,
                              timeout=timeout, check=True)
    except FileNotFoundError as error:
        raise DataconError("Required command is unavailable: " + command[0]) from error
    except subprocess.TimeoutExpired as error:
        raise DataconError("Command timed out: " + command[0]) from error


def probe(command):
    try:
        result = run(command, capture=True, timeout=10)
        return result.stdout.strip()
    except (DataconError, subprocess.CalledProcessError):
        # Diagnostic output must not expose connection strings or credentials.
        return None


def docker_status():
    """Classify Docker failures without returning raw diagnostics or secrets."""
    try:
        result = run(["docker", "info", "--format", "{{json .}}"], capture=True, timeout=10)
        info = json.loads(result.stdout)
        if not isinstance(info, dict) or not info.get("ServerVersion"):
            return {}, "invalid_response"
        return info, None
    except subprocess.CalledProcessError as error:
        message = (error.stderr or "").lower()
        if "permission denied" in message or "operation not permitted" in message:
            return {}, "access_denied"
        return {}, "unreachable"
    except DataconError as error:
        return {}, "timeout" if "timed out" in str(error) else "cli_unavailable"
    except ValueError:
        return {}, "invalid_response"


def doctor(instance, as_json=False, require_ready=False):
    git_version = probe(["git", "--version"])
    revision = probe(["git", "-C", str(ROOT), "rev-parse", "HEAD"])
    docker_version = probe(["docker", "--version"])
    compose_version = probe(["docker", "compose", "version", "--short"])
    info, docker_error = docker_status()
    report = {"instance": instance, "host": platform.system(), "architecture": platform.machine(),
              "host_python": platform.python_version(), "host_python_executable": sys.executable,
              "workspace_python_target": (ROOT / ".python-version").read_text().strip(), "platform_commit": revision,
              "git_client": git_version, "docker_client": docker_version, "compose": compose_version,
              "daemon_available": bool(info), "docker_error": docker_error,
              "runtime_qualification": "NOT_EXECUTED"}
    if info:
        report.update(docker_server=info.get("ServerVersion"),
                      daemon_architecture=info.get("Architecture"), cpus=info.get("NCPU"),
                      memory_bytes=info.get("MemTotal"))
    report.update(diagnostics.inspect(ROOT, instance, probe, bool(info)))
    host_arch = diagnostics.ARCHITECTURES.get(platform.machine())
    daemon_arch = diagnostics.ARCHITECTURES.get(info.get('Architecture'))
    report['native_architecture_match'] = bool(host_arch and host_arch == daemon_arch)
    report['images_native'] = bool(daemon_arch and len(report['services']) == 2 and all(
        diagnostics.ARCHITECTURES.get(service.get('architecture')) == daemon_arch
        for service in report['services'].values()))
    report['resource_target'] = {'cpus': 2, 'memory_bytes': 4 * 1024**3, 'qualified': False}
    report['resource_target_available'] = bool(info.get('NCPU', 0) >= 2 and info.get('MemTotal', 0) >= 4 * 1024**3)
    if docker_error == "access_denied":
        report["next_step"] = "Docker access is denied to this process. Check session permissions or run from an authorised terminal; restarting Docker will not change a sandbox restriction."
    elif not report["daemon_available"]:
        report["next_step"] = "Start Docker Desktop or your Linux Docker daemon if needed. If it is already running, check the selected Docker context and this session's socket access."
    elif not compose_version:
        report["next_step"] = "Install a supported Docker Compose plugin."
    elif not git_version:
        report['next_step'] = "Install Git and ensure it is available on PATH."
    elif not report['ready']:
        report['next_step'] = "Run up for this instance and inspect status; core services are absent, stopped or unhealthy."
    elif not report.get('baseline_matches'):
        report['next_step'] = "Running core differs from this checkout or has no recorded identity. Run up to rebuild; retained volumes are preserved."
    elif not report['native_architecture_match'] or not report['images_native']:
        report['next_step'] = "Use a supported native ARM64 or AMD64 host, daemon and images; emulation is not native qualification."
    elif not report['paths']['credentials_complete']:
        report['next_step'] = "Restore this instance's missing credential files from backup; do not rotate credentials for retained database volumes."
    else:
        report["next_step"] = "Run up, smoke and reference. Resource and supported-host acceptance remain separate checks."
    if as_json:
        print(json.dumps(report, indent=2))
    else:
        for key, value in report.items():
            print(f"{key}: {value}")
    prerequisites = report['daemon_available'] and compose_version and git_version
    ready = (report['ready'] and report.get('baseline_matches') and report['native_architecture_match']
             and report['images_native'] and report['paths']['credentials_complete'])
    return 0 if prerequisites and (not require_ready or ready) else 1


def assert_unused(instance, env, prefix="datacon-"):
    for kind in ("container", "volume"):
        result = run(["docker", kind, "ls", *(["--all"] if kind == "container" else []),
                      "--filter", "label=com.docker.compose.project=" + prefix + instance,
                      "--format", "{{.Name}}" if kind == "volume" else "{{.Names}}"],
                     env=env, capture=True, timeout=15)
        if result.stdout.strip():
            raise DataconError("Docker already holds resources for this instance. Choose a new name; existing work has been preserved.")
    # Also protect volumes created/restored without Compose labels.
    result = run(["docker", "volume", "ls", "--format", "{{.Name}}"],
                 env=env, capture=True, timeout=15)
    if any(name.startswith(prefix + instance + "_") for name in result.stdout.splitlines()):
        raise DataconError("A named volume already uses this instance's prefix. Choose another name or restore its original credentials.")


def job(command, env, output=None, payload=None):
    result = subprocess.run(command, env=env, text=True, stdout=subprocess.PIPE, input=payload)
    if result.stdout and result.stdout.splitlines()[-1].startswith("{"):
        receipt = json.loads(result.stdout.splitlines()[-1])
        if output:
            projects.save_json(output, receipt)
        result.check_returncode()
        return receipt
    result.check_returncode()
    raise DataconError("Missing job receipt")


def catalogue_keys(instance, state, env):
    names = ("password", "admin", "fernet", "private", "public")
    paths = [state / ("catalogue_" + name) for name in names]
    if any(path.exists() for path in paths):
        if not all(path.is_file() and path.stat().st_size for path in paths):
            raise DataconError("Incomplete or legacy catalogue credentials. Preserve them and use a new instance.")
        return
    assert_unused(instance, env, prefix="dcmeta-")
    if not shutil.which("openssl"):
        raise DataconError("OpenSSL is required for initial catalogue key generation.")
    key = subprocess.check_output(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"],
                                  stderr=subprocess.DEVNULL)
    private = subprocess.check_output(["openssl", "pkcs8", "-topk8", "-nocrypt", "-outform", "DER"], input=key)
    public = subprocess.check_output(["openssl", "pkey", "-pubout", "-outform", "DER"], input=key)
    values = (secrets.token_urlsafe(32).encode(), b"Aa9!" + secrets.token_hex(16).encode(),
              base64.urlsafe_b64encode(secrets.token_bytes(32)), private, public)
    for path, value in zip(paths, values):
        with path.open("xb") as stream:
            os.chmod(path, 0o444)
            stream.write(value)


def catalogue(instance, env, action):
    state = state_path(instance)
    proof = state / "pipeline.json"
    command = ["docker", "compose", "--project-name", "dcmeta-" + instance,
               "--file", str(ROOT / "compose.catalogue.yaml")]
    if action == "down":
        run(command + ["down"], env=env)
        return
    if not state.is_dir():
        raise DataconError("Initialise the instance first.")
    if action in ("publish", "remote") and not proof.exists():
        raise DataconError("No pipeline evidence for this instance.")
    if action == "remote":
        from catalogue_api import remote_origin
        try:
            origin = remote_origin(env.get("DATACON_CATALOGUE_URL", ""))
        except ValueError as error:
            raise DataconError("Set DATACON_CATALOGUE_URL to an HTTPS origin.") from error
        if not (state / "remote_token").is_file():
            raise DataconError("Provision the instance remote_token before remote publication.")
        previous = state / "remote-publication.json"
        if previous.exists() and json.loads(previous.read_text()).get("origin") != origin:
            raise DataconError("Remote catalogue origin changed. Use a separate instance.")
    else:
        catalogue_keys(instance, state, env)
        previous = state / "publication.json"
        healthy = run(command + ["ps", "--status", "running", "--format", "{{.Service}} {{.Health}}"],
                      env=env, capture=True).stdout.splitlines()
        if not all(service + " healthy" in healthy for service in ("openmetadata", "metadata-search", "metadata-db")):
            run(command + ["stop", "openmetadata"], env=env)
            run(command + ["up", "-d", "--wait", "--wait-timeout", "300", "openmetadata"], env=env)
        if action == "up":
            return
        if action == "backup":
            backup = state / ("catalogue-" + secrets.token_hex(6) + ".dump")
            with backup.open("xb") as stream:
                os.chmod(backup, 0o600)
                subprocess.run(command + ["exec", "-T", "metadata-db", "pg_dump", "-U", "catalogue",
                                           "-Fc", "catalogue"], env=env, stdout=stream, check=True)
            print(backup)
            return
    report = json.loads(proof.read_text())
    receipt = job(command + ["run", "--rm", "--no-deps", "-T", action], env, payload=json.dumps(report))
    if action == "remote":
        receipt["origin"] = origin
    if previous.exists() and json.loads(previous.read_text()) != receipt:
        raise DataconError("Catalogue identifiers changed. Inspect the retained publication.")
    projects.save_json(previous, receipt)
    print(json.dumps(receipt))


def pipeline(instance, env, publish):
    assert_unused(instance, env)
    state = initialise(instance, fresh=True)
    run(compose(instance, "up", "--detach", "--build", "--wait", "--wait-timeout", "120",
                "workspace", "warehouse"), env=env)
    receipt = job(compose(instance, "exec", "-T", "workspace", "/opt/datacon/venv/bin/python",
                          "/opt/datacon/scripts/reference.py"), env)
    name = Path(receipt["checkout"]).name
    proof = state / "pipeline.json"
    result = job(compose(instance, "run", "--rm", "--no-deps", "--build", "-T", "toolchain",
                         "python", "/opt/datacon/scripts/local_pipeline.py", name), env, proof)
    projects.save_json(state / "semantic-bundle.json", result["bundle"])
    count = sum(len(c["checks"]) for c in result["scenarios"].values())
    print(f'{result["outcome"]} S1–S5, {count} GX checks. Evidence in {proof}', flush=True)
    if publish:
        catalogue(instance, env, "publish")


def main(argv=None):
    if sys.version_info < (3, 12) or sys.version_info.releaselevel != "final":
        print("datacon: stable Python 3.12 or later is required. Use ./datacon to select an installed interpreter.", file=sys.stderr)
        return 1
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", default="default", help="Isolated workspace/database instance (default: default)")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("init", help="Create local credentials once; preserve existing credentials")
    diagnostic = commands.add_parser("doctor", help="Report prerequisites without exposing secrets")
    diagnostic.add_argument("--json", action="store_true")
    diagnostic.add_argument("--require-ready", action="store_true", help="Fail unless core is healthy and matches this checkout")
    start = commands.add_parser("up", help="Build and start the core; resume persistent volumes")
    start.add_argument("--workspace-only", action="store_true")
    start.add_argument("--full", action="store_true", help="Also start the private catalogue")
    fresh = commands.add_parser("fresh", help="Start a new named instance without altering retained work")
    delivery = commands.add_parser("pipeline", help="Run the local S1–S5 proof on an unused instance")
    delivery.add_argument("name")
    delivery.add_argument("--catalogue", action="store_true")
    metadata = commands.add_parser("catalogue", help="Publish retained scenario evidence or stop its private catalogue")
    metadata.add_argument("operation", choices=("up", "publish", "down", "remote", "backup"))
    fresh.add_argument("name")
    fresh.add_argument("--workspace-only", action="store_true")
    commands.add_parser("config", help="Validate Compose configuration without starting containers")
    commands.add_parser("status", help="Show this instance's containers")
    commands.add_parser("down", help="Remove this instance's containers; preserve all named volumes")
    commands.add_parser("shell", help="Open a shell in the workspace")
    execute = commands.add_parser("exec", help="Execute a command in the workspace, after --")
    execute.add_argument("command", nargs=argparse.REMAINDER)
    commands.add_parser("smoke", help="Check non-root tools, database access, RLS and DuckDB execution")
    commands.add_parser("reference", help="Clone and test the pinned Opharma reference in a new checkout")
    toolchain = commands.add_parser("tools", help="Run a finite command in the isolated toolchain (default: smoke)")
    toolchain.add_argument("command", nargs=argparse.REMAINDER)
    commands.add_parser("check", help="Run host-side unit tests without Docker or network access")
    acceptance.add_parser(commands)
    projects.add_parser(commands)
    releases.add_parser(commands)
    args = parser.parse_args(argv)
    try:
        instance = instance_name(args.name if args.action in ("fresh", "pipeline") else args.instance)
        env = environment(instance)
        if args.action == "pipeline":
            pipeline(instance, env, args.catalogue)
            return 0
        if args.action == "catalogue":
            catalogue(instance, env, args.operation)
            return 0
        if args.action == "accept":
            return acceptance.handle(args)
        if args.action == "release":
            return releases.handle(args, ROOT)
        if args.action == "project":
            return projects.handle(args, instance, ROOT, compose, env)
        if args.action == "doctor":
            return doctor(instance, args.json, args.require_ready)
        if args.action == "tools":
            if not state_path(instance).is_dir():
                raise DataconError("Run init or up for this instance before using tools.")
            command = args.command[1:] if args.command[:1] == ["--"] else args.command
            run(compose(instance, "run", "--rm", "--no-deps", "--build", "-T", "toolchain", *command), env=env)
            return 0
        if args.action == "check":
            run([sys.executable, "-m", "unittest", "discover", "-s", str(ROOT / "tests"), "-v"])
            return 0
        if args.action == "init":
            if not state_path(instance).exists():
                assert_unused(instance, env)
            initialise(instance)
            print("Local credentials ready for " + instance + "; existing values preserved.")
            return 0
        if args.action in ("up", "fresh"):
            if args.action == "fresh" or not state_path(instance).exists():
                assert_unused(instance, env)
            initialise(instance, fresh=args.action == "fresh")
            if args.workspace_only and getattr(args, "full", False):
                raise DataconError("Choose either --workspace-only or --full.")
            services = ["workspace"] if args.workspace_only else ["workspace", "warehouse"]
            run(compose(instance, "up", "--detach", "--build", "--wait", "--wait-timeout", "120", *services), env=env)
            if getattr(args, "full", False):
                catalogue(instance, env, "up")
            return 0
        if args.action == "config":
            run(compose(instance, "--profile", "core", "config", "--quiet"), env=env)
        elif args.action == "status":
            run(compose(instance, "--profile", "core", "ps", "--all"), env=env)
        elif args.action == "down":
            run(compose(instance, "--profile", "*", "down"), env=env)
        else:
            if args.action == "shell":
                command = ["bash"]
            elif args.action == "exec":
                command = args.command[1:] if args.command[:1] == ["--"] else args.command
                if not command:
                    raise DataconError("Provide a command after exec --.")
            else:
                command = ["/opt/datacon/venv/bin/python", "/opt/datacon/scripts/" + args.action + ".py"]
            flags = [] if sys.stdin.isatty() and args.action in ("shell", "exec") else ["-T"]
            run(compose(instance, "exec", *flags, "workspace", *command), env=env)
        return 0
    except (DataconError, projects.ProjectError, releases.ReleaseError) as error:
        print("datacon: " + str(error), file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        print(f"datacon: command failed with exit status {error.returncode}.", file=sys.stderr)
        if error.cmd and error.cmd[0] == "docker":
            print("Run ./datacon doctor to check Docker availability and session access.", file=sys.stderr)
        return error.returncode if 0 < error.returncode < 126 else 1
    except OSError as error:
        print("datacon: filesystem operation failed: " + str(error), file=sys.stderr)
        return 1
    except (ValueError, subprocess.TimeoutExpired) as error:
        print("datacon: invalid configuration or timed-out operation; inspect the selected instance.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
