#!/bin/sh
# Collection Reconciliation System - start the app (open http://SERVER:8501)
cd "$(dirname "$0")"
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip install -r requirements.txt; }
.venv/bin/streamlit run app.py --server.port 8501 --server.address 0.0.0.0
