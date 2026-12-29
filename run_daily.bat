@echo off
cd /d "%~dp0"
python forecast.py || exit /b 1
git add forecasts site/data
git commit -m "Forecast %date%"
git push
