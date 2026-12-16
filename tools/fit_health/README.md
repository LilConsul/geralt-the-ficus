# fit_health: dev tooling, not app code

Fits the constants in `src/geralt/analysis/health.py` with CMA-ES to hand-drawn expected health curves.
Each scenario is run through the app's own `PlantModel` clock. Run these from the repo root:

- `uv run --with plotly python tools/fit_health/expected.py`: the drawn curves, written to `output/scenarios/expected.html`
- `uv run --with cma --with plotly python tools/fit_health/fit.py 20`: 20 restarts, written to `output/scenarios/fit.html` and `fit_candidates.json`
- `uv run --with plotly python tools/fit_health/try_fit.py`: the chosen constants on everyday situations

`fit_chosen.json` is the fit now in health.py, and `reports/` holds its saved report pages.
