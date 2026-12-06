#!/bin/bash
# Copies the NAXIS Python code and dashboard into the Android project. GitHub runs this automatically before building.
set -e
cd "$(dirname "$0")"
rm -rf app/src/main/python/app app/src/main/assets/static
mkdir -p app/src/main/python app/src/main/assets
cp -r ../app app/src/main/python/app
cp -r ../static app/src/main/assets/static
find app/src/main/python -name "__pycache__" -type d -prune -exec rm -rf {} +
echo "Synced NAXIS code into the Android project."
