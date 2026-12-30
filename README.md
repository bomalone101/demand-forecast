# Ireland demand forecast

Half-hourly electricity demand for Ireland, one to five days ahead, from public data. Prototype, not for system operation.

## 1. Run it on a computer

Needs Python 3.11 or later.

    pip install -r requirements.txt
    python forecast.py
    python -m http.server 8000 -d site

Open http://localhost:8000. A run takes about two minutes. It stops with a message starting `STOP:` and leaves the last forecast alone if demand or weather data is missing.

## 2. Put it on your phone

1. Create a GitHub repository and push this folder to its `main` branch. GitHub Pages is free for public repositories; a private one needs a paid plan.
2. In the repository: Settings, Pages, Source: **GitHub Actions**.
3. Actions tab: open **Daily forecast** and press **Run workflow**. The run shows the app's address.
4. Open that address on the phone. iPhone: Safari, Share, Add to Home Screen. Android: Chrome, menu, Add to Home screen.

Anyone with the address can open the app.

## 3. Update it every morning

- **GitHub does it (switched on):** the `schedule` line in `.github/workflows/daily.yml` runs it at 07:12 UTC. Delete that line to stop it. A run fails if EirGrid's dashboard or the weather service does not answer; press Run workflow to try again.
- **Your computer does it:** schedule `run_daily.bat` (Windows Task Scheduler) or `run_daily.sh` (cron). It makes the forecast and pushes it, and GitHub republishes the app. The computer must be on.

## Files

- `forecast.py`: the whole model
- `history.npz`: demand 2020 to 28 Dec 2026, archived weather forecasts 2024 to 28 Dec 2026, and the likely-range widths. Later days are fetched on each run.
- `forecasts/`: every forecast made. Files up to 2026-12-28 are back-tests: worked out afterwards from what was known at the time.
- `eirgrid.py`: fetches today's actual demand and EirGrid's own forecast. The app's **Get latest actuals** button runs it on GitHub (workflow **Get actuals**); there is no timer.
- `eirgrid_forecasts/`: EirGrid's forecast as published by about 07:15 each day (SEMO report BM-010)
- `demand_recent.csv`: actual demand since the history file
- `site/`: the app. It reads `site/data/`.

## Power prices app

`site/power/` is a second app, at the same address followed by `power/`: SEM and GB day-ahead prices, the gap, and demand and wind forecasts.

- `prices.py`: fetches the data. No packages needed: `python prices.py`
- `flows.py`: link limits (NTC), scheduled flows and metered flows for Moyle, EWIC and Greenlink, from 1 December 2026
- `estimate.py`: trial estimate of tomorrow's SEM prices, saved only if made before the auction result
- `report.py`, `report_due.py`: the two-page PDF at `power/report.pdf`, remade whenever its figures change
- `save.sh`: used by the workflows to save new data and the PDF

| Workflow | Runs at (UTC) | Does |
|---|---|---|
| SEM price estimate | 10:33, 11:21 | Waits for the GB price, then estimates SEM |
| Power prices | 12:23, 13:17, 17:11 | Prices, forecasts, PDF |
| Interconnectors | 13:52, 15:43, 16:52, 18:08, 18:52, 23:52 | Limits, flows, metered flows, PDF with flows |

Times are the same as Irish time in winter and one hour later on the clock in summer. GitHub often starts a run late. Each of these has its own queue, so one stuck run does not hold up the others.

- `site/power/data/halfhours.csv`: every half hour since 1 December 2026
- SEM prices start hourly and become half-hourly when SEMOpx files the results, about a day and a half after the auction. GB prices are the hourly N2EX auction.

Sources: SEMOpx; NESO data portal (Supported by National Energy SO Open Data); ECB; EirGrid; Nabel7/isem-live-forecasts (CC BY 4.0); Elexon (Contains BMRS data © Elexon Limited copyright and database right 2026).

## Accuracy

Average error, 1 Dec 2025 to 30 Nov 2026, a year not used to choose the model:

| Days ahead | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| This model | 2.1% | 2.3% | 2.5% | 2.7% | 2.9% |
| Same half-hour last week | 3.6% | 3.6% | 3.6% | 3.6% | 3.6% |

## Sources

Demand and EirGrid's forecast: EirGrid system data reports, Smart Grid Dashboard and SEMO. Weather: Open-Meteo.com, CC BY 4.0; its free service is for non-commercial use, so check its terms before using this at work.
