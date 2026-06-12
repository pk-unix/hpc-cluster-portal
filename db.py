#!/usr/bin/env python3
"""db.py — SQLite cache for HPC Cluster Portal."""
from __future__ import annotations

import json
import sqlite3
import datetime
from pathlib import Path

ROOT = Path(__file__).parent
DB_PATH = ROOT / "portal.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS clusters (
  name           TEXT PRIMARY KEY,
  display_name   TEXT,
  support_level  TEXT,
  location       TEXT,
  connection     TEXT,
  status         TEXT,
  total_nodes    INTEGER DEFAULT 0,
  drained_nodes  INTEGER DEFAULT 0,
  down_nodes     INTEGER DEFAULT 0,
  healthy_nodes  INTEGER DEFAULT 0,
  bcm_up         INTEGER DEFAULT 0,
  bcm_down       INTEGER DEFAULT 0,
  cmsh_status    TEXT,
  cmsh_via       TEXT,
  slurm_status   TEXT,
  slurm_via      TEXT,
  slurm_summary  TEXT,
  last_seen      TEXT
);

CREATE TABLE IF NOT EXISTS nodes (
  cluster       TEXT NOT NULL,
  name          TEXT NOT NULL,
  type          TEXT,
  ip            TEXT,
  bcm_state     TEXT,
  slurm_state   TEXT,
  partitions    TEXT,
  drained       INTEGER DEFAULT 0,
  down          INTEGER DEFAULT 0,
  reason        TEXT,
  reason_time   TEXT,
  PRIMARY KEY (cluster, name)
);
CREATE INDEX IF NOT EXISTS idx_nodes_cluster ON nodes(cluster);

CREATE TABLE IF NOT EXISTS run_log (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  cluster   TEXT,
  started   TEXT,
  ok        INTEGER,
  message   TEXT
);
"""


def _conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    with _conn() as c:
        c.executescript(SCHEMA)


def save_cluster(data: dict):
    nodes = data.pop("nodes", [])
    with _conn() as c:
        c.execute("""
            INSERT OR REPLACE INTO clusters
              (name,display_name,support_level,location,connection,status,
               total_nodes,drained_nodes,down_nodes,healthy_nodes,
               bcm_up,bcm_down,cmsh_status,cmsh_via,slurm_status,slurm_via,
               slurm_summary,last_seen)
            VALUES
              (:name,:display_name,:support_level,:location,:connection,:status,
               :total_nodes,:drained_nodes,:down_nodes,:healthy_nodes,
               :bcm_up,:bcm_down,:cmsh_status,:cmsh_via,:slurm_status,:slurm_via,
               :slurm_summary,:last_seen)
        """, {**{k: None for k in ["display_name","support_level","location",
                                    "connection","status","total_nodes","drained_nodes",
                                    "down_nodes","healthy_nodes","bcm_up","bcm_down",
                                    "cmsh_status","cmsh_via","slurm_status","slurm_via",
                                    "slurm_summary","last_seen"]}, **data})
        c.execute("DELETE FROM nodes WHERE cluster=?", (data["name"],))
        for n in nodes:
            c.execute("""
                INSERT OR REPLACE INTO nodes
                  (cluster,name,type,ip,bcm_state,slurm_state,partitions,drained,down,reason,reason_time)
                VALUES
                  (:cluster,:name,:type,:ip,:bcm_state,:slurm_state,:partitions,:drained,:down,:reason,:reason_time)
            """, {**{"cluster":data["name"],"type":None,"ip":None,"bcm_state":None,
                     "slurm_state":None,"partitions":None,"drained":0,"down":0,
                     "reason":None,"reason_time":None}, **n})


def all_clusters() -> list[dict]:
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM clusters ORDER BY name")]


def get_cluster(name: str) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM clusters WHERE name=?", (name,)).fetchone()
        return dict(r) if r else None


def get_nodes(cluster: str) -> list[dict]:
    with _conn() as c:
        return [dict(r) for r in
                c.execute("SELECT * FROM nodes WHERE cluster=? ORDER BY name", (cluster,))]


def log_run(cluster: str, started: str, ok: bool, msg: str):
    with _conn() as c:
        c.execute("INSERT INTO run_log (cluster,started,ok,message) VALUES (?,?,?,?)",
                  (cluster, started, int(ok), msg))
