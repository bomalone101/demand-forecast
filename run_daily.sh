#!/bin/sh
# Mac or Linux
cd "$(dirname "$0")" || exit 1
python3 forecast.py || exit 1
git add forecasts site/data && git commit -m "Forecast $(date +%F)" && git push
