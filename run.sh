#!/bin/bash
# Starts NAXIS. Stop it with Ctrl+C.
cd "$(dirname "$0")"
python3 -m app.cli run
