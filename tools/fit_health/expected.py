"""Expected health curves per scenario (Michał's targets for the constant fit), on the APP's clock.

  uv run --with plotly python tools/fit_health/expected.py   # writes output/scenarios/expected.html, opens it

Every scenario is 120 simulated hours: five times the app's chart, which shows the last 720 points
at 2 simulated minutes each = 24 h (docs/superpowers/specs/2026-12-06-geralt-design.md). The plant
model runs unmodified, so soil dries ~9 %/h and auto-water fires every ~4.5 h. Points are hourly
because a watering cycle is shorter than the 3-h step used before.

Each scenario is a health change per hour, built from smooth pieces: the daily rhythm, a bump after
each watering, and the scenario's stress and recovery. "~" marks hours where it barely moves. Depth and speed are
exaggerated for the demo (UNVERIFIED); directions and order follow the care sources.
"""

import os
import webbrowser
from math import pi, sin
from pathlib import Path

START_HOUR = 6
# Per scenario, chosen so the action sits mid-chart: the curve's unclamped range is centred on 50.
# Baseline climbs ~105 in 120 h, more than the scale, so it starts near 0 and reaches 100 at the very
# end; neglect starts high because it is meant to hit 0.
START_HEALTH = {
    "baseline": 5.0,
    "workday": 60.0,
    "neglect": 80.0,
    "drought": 80.0,
    "vacation": 70.0,
    "overfeed": 61.0,
    "heatwave": 48.0,
    "winter": 74.0,
    "draft": 29.0,
    "pests": 56.0,
}
HOURS = 120
# Health reacts SPEEDUP times faster than drawn (env var), so all-care-off death meets the spec.
SPEEDUP = float(os.environ.get("SPEEDUP", "1"))
NIGHT = (20, 7)  # sim/model.py LAMP_HOURS = range(7, 20)

# When the app's auto-water (+40 below 25 %) fires under routine care, from PlantModel(seed=7)
# started at 06:00; it keeps soil between ~25 and ~65.
WATERINGS = [
    4,
    8,
    13,
    17,
    22,
    26,
    31,
    35,
    40,
    44,
    49,
    53,
    58,
    62,
    67,
    71,
    76,
    80,
    85,
    89,
    94,
    98,
    103,
    107,
    112,
    116,
]


def _daylight(hour):
    """sim/model.py's daylight curve (0 at night, 1 at 13:00), at the middle of the hour."""
    clock = (START_HOUR + hour + 0.5) % 24
    return max(0.0, sin(pi * (clock - 6) / 14)) if 6 <= clock <= 20 else 0.0


def _lit(hour):
    return 7 <= (START_HOUR + hour) % 24 < 20


def normal(hour):
    """Good care: clearly positive, more by day (photosynthesis) than at night. About +20 a day."""
    return 1.2 if _lit(hour) else 0.5


def ramp(hour, start, end=None):
    """1 between start and end, easing in over the first hour."""
    if hour < start or (end is not None and hour >= end):
        return 0.0
    return 0.5 if hour == start else 1.0


DRY = -3.3  # per hour once the pot is empty and only the soil is wrong
HOT = -4.5  # extra per hour once the shut room has fully heated up (~30 °C, VPD ~2.9)


def thirst(hour, empty, until=None):
    """0..1: how far the pot has dried. Model soil falls ~9 %/h, so it ramps over the 3 h before `empty`."""
    if until is not None and hour >= until:
        return 0.0
    return min(1.0, max(0.0, (hour - empty + 3) / 3))


def heat(hour, start, until=None):
    """0..1: room heat with the window shut; model stuffiness builds over ~7 h from `start`, then holds."""
    if hour < start or (until is not None and hour >= until):
        return 0.0
    return min(1.0, (hour - start) / 7)


def no_water(hour, empty, until=None):
    """Good care fading into a constant drought loss as the pot empties: the sensors stop changing at 0 %."""
    dry = thirst(hour, empty, until)
    return (1 - dry) * normal(hour) + dry * DRY


def salts(hour):
    """Root burn from 6x fertiliser at hours 3-5.5: toxicity 100 fading 2.5/h (model.py), hurting above 40."""
    if hour < 3:
        return 0.0
    toxicity = (
        min(100.0, 20.0 * (int(2 * (hour - 3)) + 1))
        if hour < 6
        else max(0.0, 100 - 2.5 * (hour - 5.5))
    )
    return -7.0 * max(0.0, (toxicity - 40) / 60) ** 1.5


def scenario(name, hour):
    """Health change in this hour of the scenario. Normal hours always get `normal`, so every
    recovery is just good care resuming; health then rests at the 100 cap."""
    if name == "baseline":
        return normal(hour)
    if name == "workday":
        return no_water(hour, 29, 36)
    if name == "neglect":
        return no_water(hour, 6) + HOT * heat(hour, 2)
    if name == "drought":
        return no_water(hour, 6)
    if name == "vacation":
        return no_water(hour, 6, 12) + HOT * heat(hour, 2, 12)
    if name == "overfeed":
        return normal(hour) + salts(hour)
    if name == "heatwave":
        return normal(hour) - ramp(hour, 24, 72) * (0.8 + 2.5 * _daylight(hour))
    if name == "winter":
        # by day the light is too low to gain and the plant drops leaves; at night light doesn't count
        return -(0.4 + 1.0 * _daylight(hour)) if _lit(hour) else normal(hour)
    if name == "draft":
        return -3.5 if 32 <= hour < 44 else normal(hour)
    if name == "pests":
        return normal(hour) - 2.2 * ramp(hour, 28, 76)
    raise KeyError(name)


# name: (story, [(hour, event label)], notes)
SCENARIOS = {
    "baseline": (
        "All care on (auto-water fires every ~4.5 h), nothing happens",
        [],
        "Good care is clearly positive (+1.2/h by day, +0.5/h at night), about +20 a day: a steady "
        "climb from near 0 to 100, steeper by day.",
    ),
    "workday": (
        "Auto-water off after hour 22, watered by hand at 36 and auto-water back on",
        [(22, "last water"), (36, "water again")],
        "Like drought: the pot empties over hours 26-29, a straight loss until watered at 36, then good "
        "care brings it back.",
    ),
    "neglect": (
        "All care off from the start, nobody comes back",
        [(0, "all care off")],
        "Pot empty by hour 6 and the shut room heats up over hours 2-9 (~30 °C, very dry air): the fall "
        "keeps steepening until the heat peaks, then runs straight and steep. Faster than drought. "
        "Issue #1 asks for death in 3-5 h; see the note at the top.",
    ),
    "drought": (
        "Auto-water off from the start, window and lamp still on, nobody waters",
        [(0, "auto-water off")],
        "Only the soil goes wrong: the pot empties over hours 3-6, then nothing changes any more, so the "
        "loss is a straight line until he dies. Air stays normal because the window automation works.",
    ),
    "vacation": (
        "Away for 12 h, all care off; back: water, all care on",
        [(0, "all care off"), (12, "back: water, all on")],
        "Same as neglect until hour 12, then good care brings it back.",
    ),
    "overfeed": (
        "Fertilised 6x at hours 3-5.5 (toxicity to 100), routine watering",
        [(3, "fertilise x6")],
        "Root burn is worst right away and eases as salts fade (model: -2.5 per hour, below 40 after "
        "~24 h); recovery picks up gradually as the burn gets weaker than good care.",
    ),
    "heatwave": (
        "Hours 24-72 heatwave, window automation off, routine watering",
        [(24, "heatwave, window off"), (72, "sunny, window on")],
        "Heat stress follows the sun: steep in the afternoon, slight at night. Two days of it, then good care.",
    ),
    "winter": (
        "Cloudy, grow lamp off, routine watering",
        [(0, "cloudy, lamp off")],
        "By day too little light: it loses, most around midday. At night light doesn't count, so it gains "
        "like any well-cared-for night. Stair-step slide.",
    ),
    "draft": (
        "Hour 32 (14:00 day 1): window left open, -12 °C for 12 h, half day, half night",
        [(32, "window open, -12 °C"), (44, "window closed")],
        "Far below the 16 °C chilling limit (UF/IFAS EP136): steep fall while open, then good care. Real "
        "leaf drop shows days later; our function has no delay.",
    ),
    "pests": (
        "Spider mites from hour 28 until removed at hour 76",
        [(28, "spider mites"), (76, "pests removed")],
        "Mites outweigh good care for 2 days, then good care. Real damage would speed up as mites "
        "multiply; the model only says present/absent, so constant for now.",
    ),
}
COLORS = {"+": "#2f9e44", "−": "#d9480f", "~": "#9aa0a6", "≥": "#8bd19b", "†": "#000000"}
LEGEND = {"+": "up", "−": "down", "~": "flat / either", "≥": "up or flat", "†": "death"}


def expand(name):
    """Return [(hour, health, sign of the next hour)] for every hour, plus the end point."""
    health, rows = START_HEALTH[name], []
    for hour in range(HOURS):
        change = scenario(name, hour) * SPEEDUP
        new = 0.0 if health <= 0 else max(0.0, min(100.0, health + change))
        if health > 0 and new == 0:
            sign = "†"
        elif health <= 0 or abs(new - health) < 0.05:
            sign = "~"
        else:
            sign = "+" if new > health else "−"
        rows.append((hour, health, sign))
        health = new
    rows.append((HOURS, health, " "))
    return rows


def watered_hours(name):
    """Scripted manual waterings in this scenario (the fit drives the model with the same list)."""
    if name in ("neglect", "vacation"):
        return []
    if name == "workday":
        return [h for h in WATERINGS if h <= 22 or h >= 36]
    return [h for h in WATERINGS if h < HOURS]


def _clock(hour):
    return f"day {hour // 24}, {(START_HOUR + hour) % 24:02d}:00"


def figure(name, story, rows, events, watered):
    import plotly.graph_objects as go

    fig = go.Figure()
    fig.add_scatter(
        x=[h for h, _, _ in rows],
        y=[v for _, v, _ in rows],
        mode="lines",
        line={"color": "#bbb", "width": 2},
        hoverinfo="skip",
        showlegend=False,
    )
    for sign, colour in COLORS.items():
        pts = [(h, v) for h, v, s in rows if s == sign]
        if pts:
            fig.add_scatter(
                x=[h for h, _ in pts],
                y=[v for _, v in pts],
                text=[_clock(h) for h, _ in pts],
                mode="markers",
                marker={"color": colour, "size": 5},
                name=LEGEND[sign],
                hovertemplate="%{text}<br>health %{y:.1f}<extra></extra>",
            )
    for n in range(-1, HOURS // 24 + 1):
        x0 = 24 * n + NIGHT[0] - START_HOUR
        x1 = 24 * (n + 1) + NIGHT[1] - START_HOUR
        if x1 > 0 and x0 < HOURS:
            fig.add_vrect(
                x0=max(x0, 0), x1=min(x1, HOURS), fillcolor="#3b4a6b", opacity=0.09, line_width=0
            )
    if watered:
        fig.add_scatter(
            x=watered,
            y=[1.5] * len(watered),
            mode="markers",
            marker={"symbol": "triangle-up", "color": "#4dabf7", "size": 7},
            name="watering",
            hoverinfo="skip",
        )
    for hour, label in events:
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
        title=f"<b>{name}</b> — {story}",
        yaxis={"range": [0, 101], "title": "health"},
        xaxis={
            "title": "simulated hours since start (06:00); one app chart = 24 h",
            "dtick": 12,
            "range": [0, HOURS],
        },
        height=340,
        margin={"t": 50, "b": 40, "l": 50, "r": 10},
        legend={"orientation": "h", "y": -0.25},
        plot_bgcolor="#fafbfc",
    )
    return fig


def main():
    import plotly.io as pio

    parts = []
    for i, (name, (story, events, notes)) in enumerate(SCENARIOS.items()):
        rows = expand(name)
        low = min(v for _, v, _ in rows)
        html = pio.to_html(
            figure(name, story, rows, events, watered_hours(name)),
            include_plotlyjs="cdn" if i == 0 else False,
            full_html=False,
        )
        parts.append(
            f"<section>{html}<p><b>Assumption:</b> {notes} <i>min {low:.0f}, end {rows[-1][1]:.0f}.</i></p></section>"
        )
    page = f"""<!doctype html><html><head><meta charset="utf-8"><title>Expected health curves</title>
<style>body{{font-family:system-ui,sans-serif;max-width:1100px;margin:20px auto;padding:0 16px;color:#222}}
section{{border:1px solid #e3e6ea;border-radius:8px;padding:8px 12px;margin:14px 0}}p{{margin:4px 0 6px;font-size:14px}}</style></head><body>
<h1>Expected health curves, app clock (targets for the fit)</h1>
<p>Each chart is 120 simulated hours = 5 app charts (the app shows the last 24 h). Start at 06:00, at a health chosen so the curve stays mid-chart; one point per hour,
coloured by where health should go in the next hour. Shaded = night (lamp off 20:00-07:00). Blue triangles = waterings,
dotted lines = events. Depth and speed are exaggerated for the demo (UNVERIFIED); directions and order of events follow
Clemson HGIC 1514 and UF/IFAS EP136.</p>
<p><b>Open question:</b> issue #1 asks that with all care off Geralt dies in 3-5 real minutes at time_scale 120, i.e. 3-5
simulated hours. The pot only runs dry after ~7 h, so dying by hour 5 means dying while the soil is still around the
auto-water threshold. Drawn here: death around hour 19.</p>
{"".join(parts)}</body></html>"""
    target = Path("output/scenarios/expected.html")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(page, encoding="utf-8")
    print(f"wrote {target.resolve()}")
    webbrowser.open(target.resolve().as_uri())


if __name__ == "__main__":
    main()
