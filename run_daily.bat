@echo off
cd /d "%~dp0"
python forecast.py || exit /b 1
git add forecasts eirgrid_forecasts demand_recent.csv site/data
git commit -m "Forecast %date%"
git push
