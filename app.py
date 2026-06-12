#!/usr/bin/env python3
"""
app.py — HPC Cluster Portal (Flask).

Read-only dashboard for multi-cluster SLURM + BCM health monitoring.
Cluster topology comes from clusters.yaml; live state is cached in SQLite
by collect.py (background poller) and refreshable on demand.

Routes:
  GET  /                        all clusters + health summary
  GET  /cluster/<name>          one cluster detail (overview / nodes / drained tabs)
  POST /cluster/<name>/refresh  live re-collect via SSH
  GET  /healthz                 liveness probe
"""
from __future__ import annotations

import json
import datetime
import threading
import subprocess
from flask import Flask, render_template, request, redirect, url_for, jsonify, flash

import db
import cluster_client as cc

app = Flask(__name__)
app.secret_key = "hpc-portal-local"

PORT = int(__import__("os").environ.get("PORT", 8081))


# ── helpers ───────────────────────────────────────────────────────────────────

def _age(ts: str | None) -> str:
    if not ts:
        return "never"
    try:
        dt = datetime.datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
        secs = (datetime.datetime.now() - dt).total_seconds()
        if secs < 60:
            return f"{int(secs)}s ago"
        if secs < 3600:
            return f"{int(secs/60)}m ago"
        return f"{int(secs/3600)}h ago"
    except Exception:
        return ts


def connection_info(name: str, host: dict) -> dict:
    """Build 'how to connect' steps for one cluster."""
    conn = host.get("connection", "")
    proxy = host.get("teleport_proxy", "")
    label = host.get("teleport_cluster", name)
    user = cc.get_username()

    steps: list[tuple[str, str]] = []
    if conn == "teleport":
        steps.append(("1. Log in to the Teleport proxy (once per session)",
                      f"tsh login --proxy={proxy} --auth=entra {proxy}"))
        steps.append(("2. List cluster nodes",
                      f"tsh ls cluster={label}"))
        steps.append(("3. SSH to a node",
                      f"tsh ssh {user}@cluster={label},hostname=<node>"))
    elif conn == "ssh":
        nodes = host.get("nodes", {})
        head_ip = (nodes.get("head") or [{}])[0].get("ip", "<head-ip>")
        steps.append(("1. SSH directly to head node",
                      f"ssh {user}@{head_ip}"))
        steps.append(("2. Check SLURM state",
                      f"sinfo -R"))

    return {"connection": conn, "steps": steps}


# ── routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    clusters = db.all_clusters()
    summary = {
        "total": len(clusters),
        "healthy": sum(1 for c in clusters if c["status"] == "healthy"),
        "degraded": sum(1 for c in clusters if c["status"] == "degraded"),
        "unreachable": sum(1 for c in clusters if c["status"] == "unreachable"),
    }
    for c in clusters:
        c["age"] = _age(c.get("last_seen"))
    return render_template("index.html", clusters=clusters, summary=summary)


@app.route("/cluster/<name>")
def cluster_detail(name: str):
    c = db.get_cluster(name)
    if not c:
        flash(f"Cluster '{name}' not found.", "error")
        return redirect(url_for("index"))

    hosts = cc.load_hosts()
    host = hosts.get("clusters", {}).get(name, {})
    conn = connection_info(name, host)

    nodes = db.get_nodes(name)
    drained = [n for n in nodes if n.get("drained")]
    down = [n for n in nodes if n.get("down") and not n.get("drained")]

    tab = request.args.get("tab", "overview")
    c["age"] = _age(c.get("last_seen"))
    return render_template("cluster.html", cluster=c, nodes=nodes,
                           drained=drained, down=down, conn=conn,
                           tab=tab, name=name)


@app.route("/cluster/<name>/refresh", methods=["POST"])
def cluster_refresh(name: str):
    hosts = cc.load_hosts()
    cluster = hosts.get("clusters", {}).get(name)
    if not cluster:
        return jsonify({"error": "unknown cluster"}), 404

    def _bg():
        try:
            res = cc.collect_cluster(name, cluster)
            db.save_cluster(res)
        except Exception as e:
            db.log_run(name, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                       False, f"refresh error: {e}")

    threading.Thread(target=_bg, daemon=True).start()
    flash(f"Refresh started for {name}.", "info")
    return redirect(url_for("cluster_detail", name=name))


@app.route("/healthz")
def healthz():
    return jsonify({"status": "ok", "ts": datetime.datetime.now().isoformat()})


if __name__ == "__main__":
    db.init_db()
    print(f"HPC Cluster Portal → http://localhost:{PORT}")
    app.run(host="0.0.0.0", port=PORT, debug=False)
