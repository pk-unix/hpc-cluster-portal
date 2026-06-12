# HPC Cluster Portal

A lightweight, self-hosted Flask dashboard for monitoring multi-cluster HPC environments — SLURM node state, BCM health, drained nodes, and Teleport SSH access — backed by SQLite and a background poller.

![Python](https://img.shields.io/badge/python-3.10+-blue) ![Flask](https://img.shields.io/badge/flask-3.0-green) ![SQLite](https://img.shields.io/badge/db-sqlite-lightgrey)

---

## What it does

- **Multi-cluster overview** — see all clusters at a glance: healthy / degraded / unreachable
- **Per-cluster detail** — total nodes, drained count, down count, BCM + SLURM state per node
- **Drained node audit** — reason strings and timestamps for every drained node
- **Live refresh** — re-collect a cluster on demand from the UI (or via cron)
- **Teleport SSH integration** — generates a dedicated `ssh -F` config from your cluster YAML so the portal's SSH layer never touches `~/.ssh/config`
- **Connection guide** — per-cluster copy-pasteable `tsh` / `ssh` commands in the UI

## Architecture

```
clusters.yaml          ← topology: hostnames, IPs, connection type
     │
     ▼
collect.py  (cron / launchd)
     │  SSH → cmsh device list  (BCM node state)
     │  SSH → sinfo -R          (SLURM drain/down state)
     ▼
portal.db   (SQLite — one snapshot per cluster)
     │
     ▼
app.py  (Flask — port 8081)
```

## Quick start

```bash
git clone https://github.com/pk-unix/hpc-cluster-portal
cd hpc-cluster-portal

# 1. Configure your clusters
cp clusters.example.yaml clusters.yaml
$EDITOR clusters.yaml

# 2. (Teleport clusters only) generate the SSH routing config
python gen_ssh_config.py --proxy your-proxy.example.com --user yourusername

# 3. Run an initial collection
python collect.py --parallel 4

# 4. Start the portal
./run.sh
# → http://localhost:8081
```

## Cron / launchd example

```bash
# /etc/cron.d/hpc-portal  — collect every 5 minutes
*/5 * * * * hpcadmin /opt/hpc-portal/venv/bin/python /opt/hpc-portal/collect.py --parallel 4
```

## clusters.yaml format

```yaml
username: your-username

clusters:
  my-gpu-cluster:
    display_name: "GPU Cluster (US-East)"
    support_level: P1
    location: "Ashburn, VA"
    connection: teleport          # or: ssh
    teleport_proxy: proxy.example.com
    teleport_cluster: my-gpu-cluster
    nodes:
      head:
        - hostname: head01.my-gpu-cluster.example.com
      login:
        - hostname: login01.my-gpu-cluster.example.com
```

## Requirements

- Python 3.10+
- `ssh` + optionally `tsh` (Teleport CLI) for Teleport-connected clusters
- SLURM (`sinfo`) on login nodes
- BCM / `cmsh` on head nodes (optional — portal works without it)

## Stack

| Layer | Tech |
|---|---|
| Backend | Python 3, Flask 3 |
| Storage | SQLite (via stdlib `sqlite3`) |
| SSH | subprocess + system `ssh` / `tsh` ProxyCommand |
| Frontend | Vanilla HTML/CSS (no JS framework) |
| Scheduling | cron / launchd |
