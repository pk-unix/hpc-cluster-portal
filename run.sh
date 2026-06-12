#!/bin/bash
# Quick-start script
set -e
[ ! -d venv ] && python3 -m venv venv
venv/bin/pip install -q -r requirements.txt
[ ! -f clusters.yaml ] && cp clusters.example.yaml clusters.yaml && echo "Edit clusters.yaml before proceeding."
venv/bin/python app.py
