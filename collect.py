#!/usr/bin/env python3
"""
collect.py — Background poller for HPC Cluster Portal.

Run by cron or launchd every N minutes. Collects health from all clusters
defined in clusters.yaml and stores results in SQLite.

Usage:
    python collect.py                       # all clusters
    python collect.py --cluster mycluster   # one cluster
    python collect.py --parallel 4          # concurrent collection
"""
from __future__ import annotations

import sys
import time
import argparse
import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

import db
import cluster_client as cc

GREEN, RED, YEL, CYAN, RST = "\033[92m", "\033[91m", "\033[93m", "\033[96m", "\033[0m"


def collect_one(name: str, cluster: dict) -> dict:
    started = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    t0 = time.time()
    try:
        res = cc.collect_cluster(name, cluster)
        db.save_cluster(res)
        ok = res["status"] != "unreachable"
        msg = (f"{res['status']} — {res['total_nodes']} nodes, "
               f"{res['drained_nodes']} drained, {res['down_nodes']} down")
        db.log_run(name, started, ok, msg)
        color = GREEN if ok else RED
        print(f"  {color}{name:<25}{RST} {msg}  [{time.time()-t0:.0f}s]")
        return res
    except Exception as e:
        db.log_run(name, started, False, f"exception: {e}")
        print(f"  {RED}{name:<25}{RST} EXCEPTION: {e}  [{time.time()-t0:.0f}s]")
        return {"cluster": name, "status": "error"}


def main():
    ap = argparse.ArgumentParser(description="Collect HPC cluster state into SQLite")
    ap.add_argument("--cluster", help="Collect a single named cluster")
    ap.add_argument("--parallel", type=int, default=1,
                    help="Number of clusters to collect concurrently (default: 1)")
    args = ap.parse_args()

    db.init_db()
    targets = cc.cluster_list()

    if args.cluster:
        targets = [(n, c) for n, c in targets if n == args.cluster]
        if not targets:
            print(f"{RED}No such cluster: {args.cluster}{RST}")
            sys.exit(1)

    print(f"{CYAN}Collecting {len(targets)} cluster(s) "
          f"with {args.parallel} worker(s)…{RST}\n")

    if args.parallel > 1:
        with ThreadPoolExecutor(max_workers=args.parallel) as ex:
            futs = {ex.submit(collect_one, n, c): n for n, c in targets}
            for f in as_completed(futs):
                f.result()
    else:
        for n, c in targets:
            collect_one(n, c)

    print(f"\n{GREEN}Done.{RST}")


if __name__ == "__main__":
    main()
