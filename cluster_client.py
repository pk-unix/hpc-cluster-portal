#!/usr/bin/env python3
"""
cluster_client.py — SSH-based cluster health collector.

Supports two connection modes (set per-cluster in clusters.yaml):
  teleport  — routes via `tsh` ProxyCommand in SSH config
  ssh       — direct SSH with key or password auth

Collects:
  * Node names + BCM state  via  cmsh device list  (head node)
  * SLURM node state        via  sinfo -R           (login / slurm-ctl node)
  * Drained node reasons    via  sinfo -R -o        (login node)
"""
from __future__ import annotations

import os
import re
import subprocess
import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).parent
HOSTS_FILE = ROOT / "clusters.yaml"
TELEPORT_SSH_CONFIG = ROOT / "auth" / "teleport_ssh.config"

SSH_TIMEOUT = 30
CMD_TIMEOUT = 90

_SSH_BASE = [
    "ssh",
    "-o", "StrictHostKeyChecking=no",
    "-o", "BatchMode=yes",
    "-o", "UserKnownHostsFile=/dev/null",
    "-o", "LogLevel=ERROR",
    "-o", f"ConnectTimeout={SSH_TIMEOUT}",
]


def load_hosts() -> dict:
    with open(HOSTS_FILE) as f:
        return yaml.safe_load(f)


def cluster_list() -> list[tuple[str, dict]]:
    data = load_hosts()
    return [(n, c) for n, c in data.get("clusters", {}).items()
            if not c.get("ignore")]


def get_username() -> str:
    return load_hosts().get("username", os.environ.get("USER", "hpcadmin"))


def _ssh(host: str, cmd: str, use_teleport_config: bool = False) -> str:
    args = list(_SSH_BASE)
    if use_teleport_config and TELEPORT_SSH_CONFIG.exists():
        args += ["-F", str(TELEPORT_SSH_CONFIG)]
    args += [host, cmd]
    result = subprocess.run(args, capture_output=True, text=True, timeout=CMD_TIMEOUT)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip()[:300] or f"exit {result.returncode}")
    return result.stdout


def _pick_node(host: dict, *types: str) -> dict:
    nodes = host.get("nodes") or {}
    for t in types:
        for n in nodes.get(t, []) or []:
            if n.get("hostname") or n.get("ip"):
                return n
    return {}


def _collect_bcm(name: str, host: dict, user: str, teleport: bool) -> tuple[list[dict], str, str]:
    """Run `cmsh device list` on the head node. Returns (node_list, status, via)."""
    head = _pick_node(host, "head")
    addr = head.get("hostname") or head.get("ip")
    if not addr:
        return [], "no-head", ""
    target = f"{user}@{name}-head" if teleport else f"{user}@{addr}"
    try:
        out = _ssh(target, "echo cmsh device list | cmsh -q 2>/dev/null || true",
                   use_teleport_config=teleport)
        nodes = _parse_cmsh(out)
        return nodes, "ok", addr
    except Exception as e:
        return [], f"error: {e}", addr


def _parse_cmsh(output: str) -> list[dict]:
    nodes = []
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            nodes.append({"name": parts[0], "bcm_state": parts[1].upper()})
    return nodes


def _collect_slurm(name: str, host: dict, user: str, teleport: bool) -> tuple[dict, str, str]:
    """Run `sinfo -R` on a login/slurm-ctl node. Returns (node_map, status, via)."""
    login = _pick_node(host, "login", "slurm_ctl")
    addr = login.get("hostname") or login.get("ip")
    if not addr:
        return {}, "no-login", ""
    target = f"{user}@{name}-login" if teleport else f"{user}@{addr}"
    try:
        out = _ssh(target, "sinfo -R --noheader -o '%N|%T|%E' 2>/dev/null",
                   use_teleport_config=teleport)
        node_map = _parse_sinfo(out)
        return node_map, "ok", addr
    except Exception as e:
        return {}, f"error: {e}", addr


def _parse_sinfo(output: str) -> dict[str, dict]:
    node_map = {}
    for line in output.splitlines():
        parts = line.strip().split("|")
        if len(parts) < 2:
            continue
        nodelist, state = parts[0], parts[1]
        reason = parts[2] if len(parts) > 2 else ""
        drained = "drain" in state.lower()
        down = state.lower() in ("down", "down*", "fail")
        node_map[nodelist] = {
            "slurm_state": state,
            "drained": drained,
            "down": down,
            "reason": reason,
        }
    return node_map


def collect_cluster(name: str, host: dict) -> dict:
    """Collect full health snapshot for one cluster."""
    user = get_username()
    teleport = host.get("connection") == "teleport"
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    bcm_nodes, cmsh_status, cmsh_via = _collect_bcm(name, host, user, teleport)
    slurm_map, slurm_status, slurm_via = _collect_slurm(name, host, user, teleport)

    # Merge BCM + SLURM node state
    merged: dict[str, dict] = {}
    for n in bcm_nodes:
        merged[n["name"]] = {
            "cluster": name, "name": n["name"],
            "bcm_state": n["bcm_state"],
            "slurm_state": None, "drained": False, "down": False,
            "reason": None, "reason_time": None,
        }
    for nodelist, s in slurm_map.items():
        for node in _expand_nodelist(nodelist):
            if node not in merged:
                merged[node] = {"cluster": name, "name": node, "bcm_state": None}
            merged[node].update({
                "slurm_state": s["slurm_state"],
                "drained": s["drained"],
                "down": s["down"],
                "reason": s["reason"],
                "reason_time": None,
            })

    nodes = list(merged.values())
    drained = sum(1 for n in nodes if n.get("drained"))
    down = sum(1 for n in nodes if n.get("down"))
    bcm_up = sum(1 for n in nodes if n.get("bcm_state") == "UP")
    bcm_down = sum(1 for n in nodes if n.get("bcm_state") == "DOWN")

    reachable = cmsh_status == "ok" or slurm_status == "ok"
    status = "unreachable" if not reachable else (
        "degraded" if drained > 0 or down > 0 else "healthy"
    )

    return {
        "name": name,
        "display_name": host.get("display_name", name),
        "support_level": host.get("support_level", ""),
        "location": host.get("location", ""),
        "connection": host.get("connection", ""),
        "status": status,
        "total_nodes": len(nodes),
        "drained_nodes": drained,
        "down_nodes": down,
        "healthy_nodes": len(nodes) - drained - down,
        "bcm_up": bcm_up,
        "bcm_down": bcm_down,
        "cmsh_status": cmsh_status,
        "cmsh_via": cmsh_via,
        "slurm_status": slurm_status,
        "slurm_via": slurm_via,
        "slurm_summary": f"{len(nodes)} nodes, {drained} drained, {down} down",
        "last_seen": now,
        "nodes": nodes,
    }


def _expand_nodelist(nodelist: str) -> list[str]:
    """Expand SLURM nodelist like node[01-03] → ['node01','node02','node03']."""
    m = re.match(r"^(.+?)\[(.+)\]$", nodelist)
    if not m:
        return [nodelist]
    prefix, spec = m.group(1), m.group(2)
    result = []
    for part in spec.split(","):
        if "-" in part:
            lo, hi = part.split("-", 1)
            w = len(lo)
            result += [f"{prefix}{i:0{w}d}" for i in range(int(lo), int(hi) + 1)]
        else:
            result.append(f"{prefix}{part}")
    return result
