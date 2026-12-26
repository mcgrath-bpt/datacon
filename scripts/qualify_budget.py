"""Measure two fresh core workloads under a shared, independently verified Linux cgroup v2 limit."""

import json
from pathlib import Path
import subprocess
import time
import uuid

import datacon
import projects

ROOT = datacon.ROOT
LIMIT = 4 * 1024**3
SERVICES = ("workspace", "warehouse")


def validate_limits(group):
    quota, period = (group / "cpu.max").read_text().split()
    if (quota == "max" or int(quota) != 2 * int(period)
            or int((group / "memory.max").read_text()) != LIMIT
            or int((group / "memory.swap.max").read_text()) != 0):
        raise ValueError("Expected two CPUs of quota, 4 GiB total memory and no swap")


def counters(group):
    events = dict(line.split() for line in (group / "memory.events").read_text().splitlines())
    peak = int((group / "memory.peak").read_text())
    if peak <= 0 or peak > LIMIT or any(int(events[k]) for k in ("oom", "oom_kill")):
        raise ValueError("Missing memory accounting, over budget or OOM")
    return {"peak_bytes": peak, "oom": int(events["oom"]), "oom_kill": int(events["oom_kill"])}


def qualify():
    token = uuid.uuid4().hex[:10]
    instance = "budget-" + token
    slice_name = "dc" + token + ".slice"
    unit = "keep" + token + ".service"
    group = Path("/sys/fs/cgroup") / slice_name
    env = datacon.environment(instance)
    cli = [str(ROOT / "datacon"), "--instance", instance]
    result = {"instance": instance, "seconds": {}}

    def run(*cmd, capture=False):
        return subprocess.run(cmd, cwd=ROOT, env=env, text=True, check=True, timeout=900,
                              stdout=subprocess.PIPE if capture else None).stdout

    def timed(key, *cmd, capture=False):
        start = time.monotonic()
        output = run(*cmd, capture=capture)
        result["seconds"][key] = round(time.monotonic() - start, 2)
        return output

    run(*cli, "init")
    overlay = datacon.state_path(instance) / "budget.json"
    projects.save_json(overlay, {"services": {s: {"cgroup_parent": slice_name} for s in SERVICES}})
    compose = datacon.compose(instance, "-f", str(overlay))
    run("sudo", "-n", "systemd-run", "--unit=" + unit, "--slice=" + slice_name, "sleep", "1800")
    try:
        run("sudo", "-n", "systemctl", "set-property", "--runtime", slice_name, "CPUQuota=200%",
            "MemoryMax=4G", "MemorySwapMax=0")
        validate_limits(group)
        for phase in ("fresh", "resume"):
            if phase == "resume":
                run(*cli, "down")
            timed(phase, *compose, "up", "-d", "--build", "--wait", "--wait-timeout", "150", *SERVICES)
            ready = json.loads(run(*cli, "doctor", "--require-ready", "--json", capture=True))
            if set(run(*compose, "ps", "--services", capture=True).split()) != set(SERVICES):
                raise ValueError("Unexpected default services")
            for service in SERVICES:
                cid = run(*compose, "ps", "-q", service, capture=True).strip()
                pid = run("docker", "inspect", "--format", "{{.State.Pid}}", cid, capture=True).strip()
                if not Path("/proc", pid, "cgroup").read_text().startswith("0::/" + slice_name + "/"):
                    raise ValueError("Container outside measured slice")
            result[phase + "_idle_bytes"] = int((group / "memory.current").read_text())
            result["baseline"] = ready["baseline"]["runtime_inputs_sha256"]
            timed(phase + "_smoke", *cli, "smoke")
            if phase == "fresh":
                receipt = json.loads(timed("reference", *cli, "reference", capture=True).splitlines()[-1])
            proof = json.loads(run(*cli, "exec", "--", "cat", receipt["evidence"] + "/summary.json", capture=True))
            if not (proof["passed"] and proof["identical_replay"] and proof["checkpoints"] == 14):
                raise ValueError("Reference or replay incomplete")
            result.update(checkpoints=proof["checkpoints"], reference=proof["reference_commit"])
            result[phase + "_memory"] = counters(group)
        result["storage"] = {}
        for service, path in (("workspace", "/workspaces"), ("warehouse", "/var/lib/postgresql/data")):
            result["storage"][service + "_KiB"] = int(run(*compose, "exec", "-T", service, "du", "-sk", path,
                                                          capture=True).split()[0])
            image = ready["services"][service]["image"]
            result["storage"][service + "_image_bytes"] = int(run("docker", "image", "inspect", "--format",
                                                                  "{{.Size}}", image, capture=True))
        validate_limits(group)
        result["final"] = counters(group)
        return result
    finally:
        try:
            run(*cli, "down")
        finally:
            run("sudo", "-n", "systemctl", "stop", unit)


if __name__ == "__main__":
    if subprocess.check_output(["docker", "info", "--format", "{{.CgroupDriver}} {{.CgroupVersion}}"],
                               text=True).strip() != "systemd 2":
        raise SystemExit("Requires a dedicated Linux systemd cgroup v2 runner")
    results = [qualify() for _ in range(2)]
    projects.save_json(ROOT / ".local/core-budget.json", results)
    print(json.dumps(results, indent=2))
