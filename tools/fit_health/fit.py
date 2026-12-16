"""Fit health.py's constants to the expected curves in expected.py with CMA-ES, on the app's clock.

  uv run --with cma --with plotly python tools/fit_health/fit.py [restarts]   # writes output/scenarios/fit.html, opens it

Sensor traces come from the unmodified PlantModel ticked every 2 simulated minutes, as the app does,
driven by the same stories as expected.py. Health does not feed back into the sensors, so the traces
are fixed data and every candidate set of constants is just a replay of them, vectorised over the
population. Rates are fitted per simulated hour, as health.py uses them.
"""

import json
import os
import sys
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import expected  # noqa: E402 -- tools/fit_health/ is not a package; the path insert above makes it importable
from scenarios import ALL_OFF, ALL_ON, _apply, cmd, draft, pests, toggle, weather  # noqa: E402 -- same

from geralt.analysis import health  # noqa: E402
from geralt.sim.model import PlantModel  # noqa: E402

START = datetime(2026, 1, 5, 6, tzinfo=timezone.utc)
SEED = 7
START_HEALTH = np.array([expected.START_HEALTH[name] for name in expected.SCENARIOS])
HOURS = expected.HOURS
TICK_S = 120  # DEFAULT_TIME_SCALE: one real second = 2 simulated minutes
PER_HOUR = 3600 // TICK_S
HOLD_OUT = ("workday",)
RESTARTS = int(sys.argv[1]) if len(sys.argv) > 1 else 24
FIRST = (
    int(sys.argv[2]) if len(sys.argv) > 2 else 0
)  # restart index to start from, for single reruns
TOP = 100  # candidates shown in the report; every restart by default
DELTA_WEIGHT = 10.0  # hourly changes, compared as if reset to the expected point each hour
FLAT_WEIGHT = 0.3  # "~" hours: either way is fine, so they pull less
PRIOR_WEIGHT = 0.02  # mild pull toward health.py's current values (in the search coordinates)
MIN_SPREAD = 10.0  # point errors are divided by each scenario's spread, at least this, squared

WATER = cmd("water_now")
CARE = ALL_ON
FERTILISE = cmd("fertilize")


def _story(name):
    if name == "baseline":
        return {0: CARE}
    if name == "workday":
        return {
            0: CARE,
            22.5: [toggle("auto_water", False)],
            36: [WATER, toggle("auto_water", True)],
        }
    if name == "neglect":
        return {0: ALL_OFF}
    if name == "drought":
        return {0: [*CARE, toggle("auto_water", False)]}
    if name == "vacation":
        return {0: ALL_OFF, 12: [WATER, *ALL_ON]}
    if name == "overfeed":
        return {0: CARE, **{3 + k / 2: [FERTILISE] for k in range(6)}}
    if name == "heatwave":
        return {
            0: CARE,
            24: [weather("heatwave"), toggle("auto_window", False)],
            72: [weather("sunny"), toggle("auto_window", True)],
        }
    if name == "winter":
        return {0: [*CARE, weather("cloudy"), toggle("grow_lamp", False)]}
    if name == "draft":
        return {0: CARE, 32: [draft(-12.0, 12)]}
    if name == "pests":
        return {0: CARE, 28: [pests("spider_mite")], 76: [cmd("banish_pests")]}
    raise KeyError(name)


def trace(name):
    """Per-tick conditions that PlantModel hands to assess(), with health frozen so nothing dies."""
    captured = []
    real = health.assess
    health.assess = lambda c: (
        captured.append(dict(c)),
        {"mood_target": 50.0, "health_per_hour": 0.0, "notices": []},
    )[1]
    try:
        model = PlantModel(seed=SEED, sim_start=START)
        pending = _story(name)
        for k in range(HOURS * PER_HOUR):
            hour = k / PER_HOUR
            for due in sorted(t for t in pending if hour >= t):
                for step in pending.pop(due):
                    _apply(model, step)
            model.tick(TICK_S)
    finally:
        health.assess = real
    assert len(captured) == HOURS * PER_HOUR, (name, len(captured))
    return captured


# --- data --------------------------------------------------------------------------------------


def load():
    names = list(expected.SCENARIOS)
    data = []
    for name in names:
        story, events, notes = expected.SCENARIOS[name]
        data.append(
            {
                "name": name,
                "story": story,
                "events": events,
                "rows": expected.expand(name),
                "cond": trace(name),
            }
        )
    n_s, n_t = len(data), HOURS * PER_HOUR
    X = {
        k: np.zeros((n_s, n_t))
        for k in ("soil", "temp", "hum", "light", "tox", "vpd", "pests", "day")
    }
    E = {
        "health": np.zeros((n_s, HOURS + 1)),
        "w": np.zeros((n_s, HOURS + 1)),
        "dw": np.zeros((n_s, HOURS)),
        "scale": np.zeros(n_s),
    }
    for i, d in enumerate(data):
        for h, c in enumerate(d["cond"]):
            X["soil"][i, h] = c["soil_moisture"]
            X["temp"][i, h] = c["air_temperature"]
            X["hum"][i, h] = c["air_humidity"]
            X["light"][i, h] = c["light"]
            X["tox"][i, h] = c["toxicity"]
            X["vpd"][i, h] = health.vapour_pressure_deficit(c["air_temperature"], c["air_humidity"])
            X["pests"][i, h] = 1.0 if c["pests"] else 0.0
            X["day"][i, h] = 1.0 if c["daytime"] else 0.0
        for j, (_, value, sign) in enumerate(d["rows"]):
            E["health"][i, j] = value
            E["w"][i, j] = FLAT_WEIGHT if sign == "~" else 1.0
            if j < HOURS and value > 0:
                E["dw"][i, j] = E["w"][i, j]
        E["scale"][i] = max(np.ptp(E["health"][i]), MIN_SPREAD) ** 2
    return data, X, E


# --- vectorised assess() -------------------------------------------------------------------------
# p: dict of natural constants, each an array of shape (P,); returns hourly rate (P, S, T)


def _target(x, low, t, high, s, tt):
    below = np.clip((x - low) / (t - low), 0, 1) ** s
    above = np.clip((x - high) / (t - high), 0, 1) ** tt
    return np.where(x <= t, below, above)


def rates(p, X, per_tick=False):
    c = {k: v[:, None, None] for k, v in p.items()}
    s, tt = c["s"], c["t"]
    d = {
        "soil_moisture": _target(X["soil"], c["soil_L"], 55.0, c["soil_U"], s, tt),
        "air_temperature": _target(X["temp"], c["temp_L"], 20.0, c["temp_U"], s, tt),
        "air_humidity": _target(X["hum"], c["hum_L"], 60.0, c["hum_U"], s, tt),
        "vpd": _target(X["vpd"], c["vpd_L"], 1.2, c["vpd_U"], s, tt),
    }
    light = np.where(
        X["light"] >= 5000.0,
        1.0,
        np.clip((X["light"] - c["light_L"]) / (5000.0 - c["light_L"]), 0, 1) ** s,
    )
    d["light"] = np.where(X["day"] > 0, light, 1.0)
    d["toxicity"] = np.where(
        X["tox"] <= 40.0, 1.0, np.clip((X["tox"] - c["tox_U"]) / (40.0 - c["tox_U"]), 0, 1) ** tt
    )
    d["pests"] = np.where(X["pests"] > 0, c["pest_score"], 1.0)
    cold = np.where(X["temp"] < 20.0, 1 - d["air_temperature"], 0.0)
    hot = np.where(X["temp"] > 20.0, 1 - d["air_temperature"], 0.0)
    wet = np.where(X["soil"] > 55.0, 1 - d["soil_moisture"], 0.0)
    dry = np.where(X["soil"] < 55.0, 1 - d["soil_moisture"], 0.0)
    salty = np.where(X["tox"] > 40.0, 1 - d["toxicity"], 0.0)
    d["cold_wet"] = 1 - cold * wet
    d["hot_dry"] = 1 - hot * dry
    d["salty_dry"] = 1 - salty * dry
    weights = {k: c["w_" + k] for k in WEIGHT_NAMES}
    total = sum(weights.values())
    log_d = sum(weights[k] * np.log(np.maximum(d[k], health.FACTOR_FLOOR)) for k in weights) / total
    wellbeing = np.clip(np.exp(log_d), health.D_FLOOR, 1 - health.D_FLOOR)
    gap = np.log(wellbeing / (1 - wellbeing)) - np.log(c["neutral"] / (1 - c["neutral"]))
    rate = np.where(gap < 0, c["k_down"], c["k_up"]) * gap
    if per_tick:
        return rate / PER_HOUR, wellbeing
    n_p, n_s, n_t = rate.shape
    return rate.reshape(n_p, n_s, n_t // PER_HOUR, PER_HOUR).sum(-1) / PER_HOUR, wellbeing


def replay(rate, every=1):
    """Health at every `every`-th step from per-step changes; per-tick steps clamp like PlantModel."""
    n_p, n_s, n_t = rate.shape
    out = np.empty((n_p, n_s, n_t + 1))
    h = np.broadcast_to(START_HEALTH, (n_p, n_s)).astype(float)
    alive = np.ones((n_p, n_s), dtype=bool)
    out[:, :, 0] = h
    for k in range(n_t):
        h = np.where(alive, np.clip(h + rate[:, :, k], 0, 100), 0.0)
        alive &= h > 0
        out[:, :, k + 1] = h
    return out[:, :, ::every]


WEIGHT_NAMES = (
    "soil_moisture",
    "air_temperature",
    "air_humidity",
    "light",
    "toxicity",
    "vpd",
    "pests",
    "cold_wet",
    "hot_dry",
    "salty_dry",
)


def current():
    """health.py's constants in the natural form rates() takes."""
    lim = health.LIMITS
    p = {
        "soil_L": lim["soil_moisture"][1],
        "soil_U": lim["soil_moisture"][3],
        "temp_L": lim["air_temperature"][1],
        "temp_U": lim["air_temperature"][3],
        "hum_L": lim["air_humidity"][1],
        "hum_U": lim["air_humidity"][3],
        "vpd_L": lim["vpd"][1],
        "vpd_U": lim["vpd"][3],
        "light_L": lim["light"][1],
        "tox_U": lim["toxicity"][3],
        "s": health.EXPONENT_LOW,
        "t": health.EXPONENT_HIGH,
        "pest_score": health.PEST_SCORE,
        "neutral": health.NEUTRAL,
        "k_down": health.K_DOWN,
        "k_up": health.K_UP,
    }
    p.update({"w_" + k: v for k, v in health.WEIGHTS.items()})
    return {k: np.array([float(v)]) for k, v in p.items()}


# --- search coordinates ------------------------------------------------------------------------
# Every z maps to a valid set: gaps are exp(z) so L < T < U, probabilities are sigmoid(z), and the
# exponents stay in 1..4. The air-temperature weight stays fixed: D depends only on weight ratios.
# Constants no scenario reaches stay at health.py's values: FIXED.

sig = lambda z: 1 / (1 + np.exp(-z))  # noqa: E731
logit = lambda p: np.log(p / (1 - p))  # noqa: E731
FREE_WEIGHTS = tuple(k for k in WEIGHT_NAMES if k != "air_temperature")
FIXED = ("w_air_temperature", "hum_L", "hum_U", "temp_U", "vpd_L")
COORDS = [
    ("soil_L", lambda z: 55.0 - np.exp(z), lambda v: np.log(55.0 - v)),
    ("soil_U", lambda z: 55.0 + np.exp(z), lambda v: np.log(v - 55.0)),
    ("temp_L", lambda z: 20.0 - np.exp(z), lambda v: np.log(20.0 - v)),
    ("vpd_U", lambda z: 1.2 + np.exp(z), lambda v: np.log(v - 1.2)),
    ("light_L", lambda z: 5000.0 * sig(z), lambda v: logit(np.clip(v / 5000.0, 1e-3, 1 - 1e-3))),
    ("tox_U", lambda z: 40.0 + np.exp(z), lambda v: np.log(v - 40.0)),
    ("s", lambda z: 1 + 3 * sig(z), lambda v: logit((v - 1) / 3)),
    ("t", lambda z: 1 + 3 * sig(z), lambda v: logit((v - 1) / 3)),
    ("pest_score", sig, logit),
    ("neutral", sig, logit),
    ("k_down", np.exp, np.log),
    ("k_up", np.exp, np.log),
    *[("w_" + k, np.exp, np.log) for k in FREE_WEIGHTS],
]


def to_params(Z):
    Z = np.atleast_2d(Z)
    p = {name: fwd(Z[:, i]) for i, (name, fwd, _) in enumerate(COORDS)}
    cur = current()
    for name in FIXED:
        p[name] = np.full(len(Z), cur[name][0])
    return p


def z0():
    cur = current()
    return np.array([inv(cur[name][0]) for name, _, inv in COORDS], dtype=float)


# --- objective ---------------------------------------------------------------------------------


def score_parts(p, X, E):
    tick_rate, wellbeing = rates(p, X, per_tick=True)
    sim = replay(tick_rate, PER_HOUR)
    rate = tick_rate.reshape(*tick_rate.shape[:2], -1, PER_HOUR).sum(-1)
    want_delta = np.diff(E["health"], axis=1)
    point_err = (E["w"] * (sim - E["health"]) ** 2).sum(-1) / E["w"].sum(-1) / E["scale"] * 100
    delta_err = (E["dw"] * (rate - want_delta) ** 2).sum(-1) / np.maximum(E["dw"].sum(-1), 1e-9)
    return point_err, delta_err, sim, rate, wellbeing


def objective(Z, X, E, train, zref):
    point_err, delta_err, *_ = score_parts(to_params(Z), X, E)
    fit = (point_err + DELTA_WEIGHT * delta_err)[:, train].mean(-1)
    return fit + PRIOR_WEIGHT * ((np.atleast_2d(Z) - zref) ** 2).sum(-1)


# --- checks ------------------------------------------------------------------------------------


def check_against_python(data, X):
    """The vectorised replay must match health.assess() + PlantModel's per-tick accumulation."""
    sim = replay(rates(current(), X, per_tick=True)[0], PER_HOUR)[0]
    worst = 0.0
    for i, d in enumerate(data):
        h, alive = START_HEALTH[i], True
        for k, c in enumerate(d["cond"]):
            if alive:
                h = min(100.0, max(0.0, h + health.assess(c)["health_per_hour"] * TICK_S / 3600))
                alive = h > 0
            if (k + 1) % PER_HOUR == 0:
                worst = max(worst, abs(h - sim[i, (k + 1) // PER_HOUR]))
    return worst


def signs_ok(rows, window):
    ok = total = 0
    for j, (_, value, sign) in enumerate(rows[:-1]):
        if sign == "~" or value <= 0:
            continue
        delta = window[j]
        good = {"+": delta > 0, "−": delta < 0, "≥": delta > -0.05, "†": delta < 0}[sign]
        ok += good
        total += 1
    return ok, total


# --- run ---------------------------------------------------------------------------------------


def main():
    import cma

    t0 = time.time()
    data, X, E = load()
    names = [d["name"] for d in data]
    worst = check_against_python(data, X)
    print(
        f"traces ready in {time.time() - t0:.0f} s; vectorised replay vs health.assess: max |Δhealth| = {worst:.2e}"
    )
    assert worst < 1e-6, "vectorised replay disagrees with health.py"
    train = np.array([n not in HOLD_OUT for n in names])
    zref = z0()

    runs = []
    for r in range(FIRST, FIRST + RESTARTS):
        start = zref if r == 0 else zref + np.random.default_rng(r).normal(0, 0.7, len(zref))
        popsize = 16 if r % 2 == 0 else 32
        es = cma.CMAEvolutionStrategy(
            start, 0.5, {"seed": r + 1, "popsize": popsize, "maxiter": 700, "verbose": -9}
        )
        while not es.stop():
            Z = np.array(es.ask())
            es.tell(list(Z), list(objective(Z, X, E, train, zref)))
        runs.append((float(es.result.fbest), np.array(es.result.xbest)))
        print(
            f"restart {r + 1:2d}: score {es.result.fbest:8.3f}  ({time.time() - t0:.0f} s)",
            flush=True,
        )

    runs.sort(key=lambda x: x[0])
    report(data, X, E, names, train, runs[:TOP], runs, zref)
    print(f"done in {time.time() - t0:.0f} s")


def _fmt(v):
    return f"{v:.3g}" if abs(v) < 1000 else f"{v:.0f}"


PALETTE = [
    "#d9480f",
    "#1971c2",
    "#2f9e44",
    "#9c36b5",
    "#e8590c",
    "#0c8599",
    "#c2255c",
    "#5c940d",
    "#364fc7",
    "#a61e4d",
    "#087f5b",
    "#862e9c",
    "#e67700",
    "#1864ab",
    "#2b8a3e",
    "#5f3dc4",
    "#d6336c",
    "#0b7285",
    "#a0522d",
    "#495057",
]


def report(data, X, E, names, train, top, runs, zref):
    import plotly.graph_objects as go
    import plotly.io as pio

    cands = [to_params(z) for _, z in top]
    parts = [score_parts(c, X, E) for c in cands]
    cur = current()
    _, _, sim_c, win_c, _ = score_parts(cur, X, E)
    labels = [f"#{n + 1}" for n in range(len(top))]

    head = "".join(
        f"<th style='color:{PALETTE[n % len(PALETTE)]}'>{labels[n]}</th>" for n in range(len(top))
    )
    param_rows = []
    for name in [c[0] for c in COORDS] + list(FIXED):
        tag = " <i>(fixed)</i>" if name in FIXED else ""
        cells = "".join(f"<td>{_fmt(float(c[name][0]))}</td>" for c in cands)
        param_rows.append(
            f"<tr><td>{name}{tag}</td><td>{_fmt(float(cur[name][0]))}</td>{cells}</tr>"
        )

    scen_rows, charts = [], []
    for i, d in enumerate(data):
        role = "held out" if not train[i] else "fitted"
        cells = []
        for n, (pe, de, sim, win, _) in enumerate(parts):
            ok, tot = signs_ok(d["rows"], win[0, i])
            rmse = float(np.sqrt(((sim[0, i] - E["health"][i]) ** 2).mean()))
            cells.append(f"<td>{rmse:.1f} · {100 * ok / max(tot, 1):.0f}%</td>")
        ok_c, tot = signs_ok(d["rows"], win_c[0, i])
        rmse_c = float(np.sqrt(((sim_c[0, i] - E["health"][i]) ** 2).mean()))
        scen_rows.append(
            f"<tr><td>{d['name']}</td><td>{role}</td><td>{rmse_c:.1f} · {100 * ok_c / max(tot, 1):.0f}%</td>{''.join(cells)}</tr>"
        )

        hours = [r[0] for r in d["rows"]]
        fig = go.Figure()
        fig.add_scatter(
            x=hours,
            y=E["health"][i],
            mode="markers",
            marker={"color": "#222", "size": 4},
            name="expected",
        )
        fig.add_scatter(
            x=hours,
            y=sim_c[0, i],
            name="health.py now",
            line={"color": "#999", "width": 1, "dash": "dot"},
            visible="legendonly",
        )
        for n, (_, _, sim, _, _) in enumerate(parts):
            fig.add_scatter(
                x=hours,
                y=sim[0, i],
                name=labels[n],
                line={"color": PALETTE[n % len(PALETTE)], "width": 3 if n == 0 else 1.5},
            )
        for n in range(-1, HOURS // 24 + 1):
            x0, x1 = 24 * n + 14, 24 * n + 25
            if x1 > 0 and x0 < HOURS:
                fig.add_vrect(
                    x0=max(x0, 0),
                    x1=min(x1, HOURS),
                    fillcolor="#3b4a6b",
                    opacity=0.08,
                    line_width=0,
                )
        for hour, label in d["events"]:
            fig.add_vline(x=hour, line={"color": "#4c6ef5", "width": 1, "dash": "dot"})
            fig.add_annotation(
                x=hour,
                y=99,
                text=label,
                showarrow=False,
                xanchor="left",
                yanchor="top",
                textangle=-90,
                font={"size": 10, "color": "#4c6ef5"},
            )
        fig.update_layout(
            title=f"<b>{d['name']}</b> ({role}) — {d['story']}",
            yaxis={"range": [0, 101], "title": "health"},
            xaxis={
                "title": "simulated hours since start (06:00)",
                "range": [0, HOURS],
                "dtick": 12,
            },
            height=360,
            margin={"t": 50, "b": 40, "l": 50, "r": 10},
            legend={"orientation": "h", "y": -0.22},
            plot_bgcolor="#fafbfc",
        )
        charts.append(
            pio.to_html(fig, include_plotlyjs="cdn" if i == 0 else False, full_html=False)
        )

    scores = ", ".join(f"{sc:.2f}" for sc, _ in runs)
    top_scores = "".join(f"<td>{sc:.2f}</td>" for sc, _ in top)
    page = f"""<!doctype html><html><head><meta charset="utf-8"><title>Constant fit</title>
<style>body{{font-family:system-ui,sans-serif;max-width:1150px;margin:20px auto;padding:0 16px;color:#222}}
table{{border-collapse:collapse;font-size:12px;margin:8px 0 18px;display:block;overflow-x:auto}}td,th{{border:1px solid #e3e6ea;padding:3px 8px;text-align:left}}
section{{border:1px solid #e3e6ea;border-radius:8px;padding:6px 10px;margin:12px 0}}p{{font-size:14px}}</style></head><body>
<h1>Top {len(top)} candidates for health.py's constants (app clock)</h1>
<p>{RESTARTS} CMA-ES restarts from different starting points; the {len(top)} best are shown. Score = mean over fitted scenarios of
(squared distance to the expected points, relative to the scenario's spread + {DELTA_WEIGHT:g} × squared error of each hourly change)
+ a mild pull toward health.py's values. Lower is better. Held out (not fitted, only checked): {", ".join(HOLD_OUT)}.
All restart scores: {scores}. Click legend entries to hide/show candidates.</p>
<h2>Per scenario: RMSE (health points) · hourly directions right</h2>
<table><tr><th>scenario</th><th></th><th>health.py now</th>{head}</tr>{"".join(scen_rows)}
<tr><td><b>score</b></td><td></td><td></td>{top_scores}</tr></table>
<h2>Constants (k per simulated hour)</h2>
<table><tr><th>constant</th><th>health.py now</th>{head}</tr>{"".join(param_rows)}</table>
<h2>Curves</h2>
{"".join(f"<section>{c}</section>" for c in charts)}</body></html>"""
    target = Path(f"output/scenarios/fit{os.environ.get('SPEEDUP', '')}.html")
    target.write_text(page, encoding="utf-8")
    Path(f"output/scenarios/fit_candidates{os.environ.get('SPEEDUP', '')}.json").write_text(
        json.dumps(
            [
                {"score": sc, **{k: float(v[0]) for k, v in c.items()}}
                for (sc, _), c in zip(top, cands)
            ],
            indent=1,
        )
    )
    print(f"wrote {target.resolve()}")
    webbrowser.open(target.resolve().as_uri())


if __name__ == "__main__":
    main()
