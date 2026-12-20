"""Interactive, data-driven Altair visualisations for Geralt's dashboard."""

from datetime import timedelta, timezone

import altair as alt
import pandas as pd

from geralt.analysis.health import desirability
from geralt.analysis.stats import CORRELATION_METHOD, EFFECT_WINDOW_MINUTES, SOIL_JUMP
from geralt.app.findings import EVENT_NAMES
from geralt.core.contract import COMFORT, METRICS, parse_time
from geralt.persona.mood import mood_state
from geralt.sim.model import LAMP_HOURS, THIRSTY

CHARTS = [
    "fig_timeline",
    "fig_comfort_map",
    "fig_care_needs",
    "fig_daily_light",
    "fig_soil",
    "fig_event_effects",
    "fig_correlations",
]

COLORS = {
    "plot": "#14211F",
    "text": "#E8F0E9",
    "muted": "#A6BBB1",
    "grid": "#30433D",
    "green": "#81C9A3",
    "gold": "#E5BC71",
    "blue": "#8CB8F2",
    "red": "#F17E79",
    "teal": "#64D5D1",
    "purple": "#C4A0EC",
}

STATE_COLORS = {
    "happy": "#78D6A0",
    "fine": "#86BDA0",
    "grumpy": "#D6B668",
    "sad": "#E59362",
    "dying": "#E66D73",
    "dead": "#84908E",
}

LABELS = {
    "soil_moisture": "Soil moisture",
    "light": "Light",
    "air_temperature": "Temperature",
    "air_humidity": "Humidity",
    "mood": "Mood",
    "health": "Health",
    "toxicity": "Toxicity",
}

FONT = '"Source Sans", "Source Sans Pro", sans-serif'
TIME = alt.Scale(type="utc")

TIME_AXIS = alt.Axis(
    title="Simulated time (UTC)",
    tickCount=6,
    labelOverlap="greedy",
    labelExpr=(
        "utchours(datum.value) == 0 && utcminutes(datum.value) == 0"
        " ? utcFormat(datum.value, '%d %b') : utcFormat(datum.value, '%H:%M')"
    ),
)

SCORE = alt.Scale(domain=[0, 100])


def _table(rows, columns):
    return pd.DataFrame(rows, columns=columns)


def _time(value):
    return parse_time(value).astimezone(timezone.utc)


def _when(value):
    return _time(value).strftime("%d %b %H:%M UTC")


def _style(chart, title, subtitle="", height=300):
    return (
        chart.properties(
            title=alt.TitleParams(
                title,
                subtitle=[subtitle] if subtitle else [],
                anchor="start",
            ),
            height=height,
            background="transparent",
        )
        .configure_view(fill=COLORS["plot"], stroke=None)
        .configure_title(
            font=FONT,
            fontSize=16,
            color=COLORS["text"],
            subtitleFont=FONT,
            subtitleColor=COLORS["muted"],
            offset=12,
        )
        .configure_axis(
            labelFont=FONT,
            titleFont=FONT,
            labelColor=COLORS["muted"],
            titleColor=COLORS["text"],
            gridColor=COLORS["grid"],
            domainColor=COLORS["grid"],
            tickColor=COLORS["grid"],
        )
        .configure_legend(
            orient="top",
            direction="horizontal",
            title=None,
            labelFont=FONT,
            labelColor=COLORS["text"],
        )
    )


def _message(show, message):
    data = _table(
        [{"message": message}] if show else [],
        ["message"],
    )
    return (
        alt.Chart(data)
        .mark_text(
            color=COLORS["muted"],
            fontSize=13,
        )
        .encode(text="message:N")
    )


def _time_x(field="time"):
    return alt.X(f"{field}:T", scale=TIME, axis=TIME_AXIS)


def _state(point):
    return mood_state(point["mood"], point["health"] > 0)


def fig_timeline(snapshot, analysis=None):
    points = snapshot["points"]
    bands, rows = [], []

    start = _time(points[0]["time"]) if points else None
    state = _state(points[0]) if points else None

    for p in points:
        at = _time(p["time"])

        if _state(p) != state:
            bands.append(
                {
                    "start": start,
                    "end": at,
                    "state": state,
                }
            )
            start, state = at, _state(p)

        for metric in ("health", "mood"):
            rows.append(
                {
                    "time": at,
                    "when": _when(p["time"]),
                    "series": LABELS[metric],
                    "score": p[metric],
                    "state": _state(p).title(),
                }
            )

    if points:
        bands.append(
            {
                "start": start,
                "end": _time(points[-1]["time"]),
                "state": state,
            }
        )

    band_layer = (
        alt.Chart(_table(bands, ["start", "end", "state"]))
        .mark_rect(opacity=0.12)
        .encode(
            x=_time_x("start"),
            x2="end:T",
            color=alt.Color(
                "state:N",
                scale=alt.Scale(
                    domain=list(STATE_COLORS),
                    range=list(STATE_COLORS.values()),
                ),
                legend=None,
            ),
        )
    )

    base = alt.Chart(_table(rows, ["time", "when", "series", "score", "state"])).encode(
        x=_time_x(),
        y=alt.Y(
            "score:Q",
            title="Score (0–100)",
            scale=alt.Scale(domain=[0, 112]),
        ),
        color=alt.Color(
            "series:N",
            scale=alt.Scale(
                domain=["Health", "Mood"],
                range=[COLORS["green"], COLORS["gold"]],
            ),
        ),
        tooltip=[
            "when:N",
            "series:N",
            alt.Tooltip("score:Q", format=".1f"),
            "state:N",
        ],
    )

    events = {}

    if points:
        first = _time(points[0]["time"])
        last = _time(points[-1]["time"])

        for event in snapshot["events"]:
            at = _time(event["time"])

            if first <= at <= last:
                label = EVENT_NAMES.get(event["kind"], event["kind"])
                events.setdefault(at, []).append(f"{label}: {event.get('detail', '')}")

    markers = [
        {
            "time": at,
            "when": at.strftime("%d %b %H:%M UTC"),
            "event": " · ".join(labels),
            "score": 105,
        }
        for at, labels in events.items()
    ]

    event_layer = (
        alt.Chart(_table(markers, ["time", "when", "event", "score"]))
        .mark_point(
            shape="diamond",
            filled=True,
            size=75,
            color=COLORS["purple"],
        )
        .encode(
            x=_time_x(),
            y=alt.Y("score:Q", scale=alt.Scale(domain=[0, 112])),
            tooltip=["when:N", "event:N"],
        )
    )

    chart = alt.layer(
        band_layer,
        base.mark_line(strokeWidth=2.5, point=True),
        base.mark_point(opacity=0, size=100).encode(
            color=alt.Color(
                "series:N",
                scale=alt.Scale(
                    domain=["Health", "Mood"],
                    range=[COLORS["green"], COLORS["gold"]],
                ),
                legend=None,
            )
        ),
        event_layer,
        _message(not points, "Waiting for measurements"),
    ).resolve_scale(color="independent")

    return _style(
        chart,
        "Mood & Health Timeline",
        "Purple diamonds mark events",
        330,
    )


def fig_comfort_map(snapshot, analysis=None):
    trail = snapshot["points"][-120:]

    rows = [
        {
            "temperature": p["air_temperature"],
            "humidity": p["air_humidity"],
            "when": _when(p["time"]),
            "order": i,
            "recency": (i + 1) / len(trail),
        }
        for i, p in enumerate(trail)
    ]

    columns = ["temperature", "humidity", "when", "order", "recency"]

    t_low, t_high = COMFORT["air_temperature"]
    h_low, h_high = COMFORT["air_humidity"]

    zone = _table(
        [
            {
                "t0": t_low,
                "t1": t_high,
                "h0": h_low,
                "h1": h_high,
            }
        ],
        ["t0", "t1", "h0", "h1"],
    )

    x = alt.X(
        "temperature:Q",
        title="Temperature (°C)",
        scale=alt.Scale(zero=False),
    )
    y = alt.Y("humidity:Q", title="Humidity (%)", scale=SCORE)

    box = (
        alt.Chart(zone)
        .mark_rect(
            color=COLORS["green"],
            opacity=0.16,
        )
        .encode(
            x=alt.X("t0:Q", scale=alt.Scale(zero=False)),
            x2="t1:Q",
            y=alt.Y("h0:Q", scale=SCORE),
            y2="h1:Q",
        )
    )

    base = alt.Chart(_table(rows, columns)).encode(x=x, y=y, order="order:Q")

    path = base.mark_line(color=COLORS["teal"], opacity=0.35)

    dots = base.mark_circle(color=COLORS["teal"], size=45).encode(
        opacity=alt.Opacity(
            "recency:Q",
            scale=alt.Scale(domain=[0, 1], range=[0.1, 0.9]),
            legend=None,
        ),
        tooltip=[
            "when:N",
            alt.Tooltip("temperature:Q", format=".1f"),
            alt.Tooltip("humidity:Q", format=".1f"),
        ],
    )

    latest = (
        alt.Chart(_table(rows[-1:], columns))
        .mark_circle(
            color=COLORS["gold"],
            size=140,
            stroke=COLORS["text"],
            strokeWidth=1.5,
        )
        .encode(
            x=x,
            y=y,
            tooltip=["when:N", "temperature:Q", "humidity:Q"],
        )
    )

    return _style(
        alt.layer(
            box,
            path,
            dots,
            latest,
            _message(not trail, "Waiting for climate readings"),
        ),
        "Climate Comfort Map",
        "Green zone = comfort · gold dot = latest reading",
    )


def fig_care_needs(snapshot, analysis=None):
    points = snapshot["points"]

    metrics = [
        "soil_moisture",
        "light",
        "air_humidity",
        "air_temperature",
        "toxicity",
    ]

    labels = [
        "Water",
        "Light",
        "Air humidity",
        "Temperature",
        "Fertiliser safety",
    ]

    rows = []

    if points:
        p = points[-1]
        daytime = parse_time(p["time"]).hour in LAMP_HOURS

        for metric, label in zip(metrics, labels):
            score = (
                100 if metric == "light" and not daytime else 100 * desirability(metric, p[metric])
            )
            band = "Poor" if score < 40 else "Fair" if score < 80 else "Good"
            rows.append(
                {
                    "need": label,
                    "score": round(score, 1),
                    "rating": band,
                    "reading": p[metric],
                }
            )

    bars = (
        alt.Chart(_table(rows, ["need", "score", "rating", "reading"]))
        .mark_bar(
            cornerRadiusEnd=4,
            size=22,
        )
        .encode(
            y=alt.Y("need:N", sort=labels, title=None),
            x=alt.X(
                "score:Q",
                scale=SCORE,
                title="Model desirability (0–100)",
            ),
            color=alt.Color(
                "rating:N",
                scale=alt.Scale(
                    domain=["Poor", "Fair", "Good"],
                    range=[
                        COLORS["red"],
                        COLORS["gold"],
                        COLORS["green"],
                    ],
                ),
            ),
            tooltip=[
                "need:N",
                alt.Tooltip("score:Q", format=".1f"),
                "rating:N",
                "reading:Q",
            ],
        )
    )

    return _style(
        alt.layer(bars, _message(not points, "Waiting for readings")),
        "Geralt's Care Needs",
        "100 = ideal · light has no penalty at night",
    )


def fig_daily_light(snapshot, analysis=None):
    points = snapshot["points"]

    rows = [
        {
            "time": _time(p["time"]),
            "when": _when(p["time"]),
            "light": p["light"],
        }
        for p in points
    ]

    nights, targets = [], []

    if points:
        start, end = rows[0]["time"], rows[-1]["time"]
        day = start.replace(hour=0, minute=0, second=0, microsecond=0)

        while day <= end:
            dawn = day + timedelta(hours=min(LAMP_HOURS))
            dusk = day + timedelta(hours=max(LAMP_HOURS) + 1)

            for a, b in (
                (day, dawn),
                (dusk, day + timedelta(days=1)),
            ):
                if max(a, start) < min(b, end):
                    nights.append(
                        {
                            "start": max(a, start),
                            "end": min(b, end),
                        }
                    )

            if max(dawn, start) < min(dusk, end):
                targets.append(
                    {
                        "start": max(dawn, start),
                        "end": min(dusk, end),
                        "lux": COMFORT["light"][0],
                    }
                )

            day += timedelta(days=1)

    shade = (
        alt.Chart(_table(nights, ["start", "end"]))
        .mark_rect(color=COLORS["blue"], opacity=0.12)
        .encode(x=_time_x("start"), x2="end:T")
    )

    scale = alt.Scale(
        zero=True,
        domain={"unionWith": [0, COMFORT["light"][0]]},
    )

    target = (
        alt.Chart(_table(targets, ["start", "end", "lux"]))
        .mark_rule(
            color=COLORS["green"],
            strokeDash=[5, 4],
            strokeWidth=2,
        )
        .encode(
            x=_time_x("start"),
            x2="end:T",
            y=alt.Y("lux:Q", scale=scale),
        )
    )

    base = alt.Chart(_table(rows, ["time", "when", "light"])).encode(
        x=_time_x(),
        y=alt.Y("light:Q", scale=scale, title="Light (lux)"),
        tooltip=["when:N", alt.Tooltip("light:Q", format=",.0f")],
    )

    chart = alt.layer(
        shade,
        target,
        base.mark_area(color=COLORS["gold"], opacity=0.15),
        base.mark_line(color=COLORS["gold"], strokeWidth=2.5, point=True),
        base.mark_point(opacity=0, size=80),
        _message(not points, "Waiting for light readings"),
    )

    return _style(
        chart,
        "Daily Light Cycle",
        "Blue shading = night · dashed line = daytime target",
    )


def fig_soil(snapshot, analysis=None):
    points = snapshot["points"]
    low, high = COMFORT["soil_moisture"]

    forecast = (analysis or {}).get("soil_forecast", {})
    fitted = forecast.get("fitted", [])

    rows = []
    segment = 0

    for i, p in enumerate(points):
        if i and p["soil_moisture"] - points[i - 1]["soil_moisture"] > SOIL_JUMP:
            segment += 1

        common = {
            "time": _time(p["time"]),
            "when": _when(p["time"]),
        }

        rows.append(
            {
                **common,
                "value": p["soil_moisture"],
                "series": "Soil moisture",
                "segment": "actual",
            }
        )

        if len(fitted) == len(points) and fitted[i] is not None:
            rows.append(
                {
                    **common,
                    "value": fitted[i],
                    "series": "Drain fit",
                    "segment": f"fit-{segment}",
                }
            )

    hours = forecast.get("hours_to_thirsty")
    slope = forecast.get("slope_per_hour")

    if (
        points
        and hours is not None
        and hours > 0
        and slope is not None
        and slope < 0
        and fitted
        and fitted[-1] is not None
    ):
        start = _time(points[-1]["time"])
        horizon = min(hours, 24)

        for offset in (0, horizon):
            at = start + timedelta(hours=offset)

            rows.append(
                {
                    "time": at,
                    "when": at.strftime("%d %b %H:%M UTC"),
                    "value": fitted[-1] + slope * offset,
                    "series": "Forecast",
                    "segment": "future",
                }
            )

    band = (
        alt.Chart(_table([{"low": low, "high": high}], ["low", "high"]))
        .mark_rect(color=COLORS["green"], opacity=0.12)
        .encode(y=alt.Y("low:Q", scale=SCORE), y2="high:Q")
    )

    threshold = (
        alt.Chart(_table([{"threshold": THIRSTY}], ["threshold"]))
        .mark_rule(
            color=COLORS["red"],
            strokeDash=[3, 4],
            strokeWidth=2,
        )
        .encode(y=alt.Y("threshold:Q", scale=SCORE))
    )

    series = ["Soil moisture", "Drain fit", "Forecast"]

    base = alt.Chart(_table(rows, ["time", "when", "value", "series", "segment"])).encode(
        x=_time_x(),
        y=alt.Y("value:Q", title="Moisture (%)", scale=SCORE),
        color=alt.Color(
            "series:N",
            scale=alt.Scale(
                domain=series,
                range=[
                    COLORS["teal"],
                    COLORS["blue"],
                    COLORS["gold"],
                ],
            ),
        ),
        strokeDash=alt.StrokeDash(
            "series:N",
            scale=alt.Scale(
                domain=series,
                range=[[1, 0], [5, 4], [2, 4]],
            ),
            legend=None,
        ),
        detail="segment:N",
        tooltip=[
            "when:N",
            "series:N",
            alt.Tooltip("value:Q", format=".1f"),
        ],
    )

    chart = alt.layer(
        band,
        threshold,
        base.mark_line(strokeWidth=2.5, point=True),
        base.mark_point(size=80, opacity=0),
        _message(not points, "Waiting for soil readings"),
    )

    return _style(
        chart,
        "Soil Moisture & Water Forecast",
        "Green = comfort · red = thirsty · forecast up to 24h",
    )


def fig_event_effects(snapshot, analysis=None):
    rows = []

    for event in (analysis or {}).get("event_effects", []):
        before = event["mood_before"]
        after = event["mood_after"]

        if before is None or after is None:
            continue

        for phase, score in (("Before", before), ("After", after)):
            rows.append(
                {
                    "event": EVENT_NAMES.get(event["kind"], event["kind"]),
                    "phase": phase,
                    "score": score,
                    "change": after - before,
                    "magnitude": abs(after - before),
                }
            )

    data = _table(rows, ["event", "phase", "score", "change", "magnitude"])

    bars = (
        alt.Chart(data)
        .mark_bar(cornerRadiusEnd=3)
        .encode(
            y=alt.Y(
                "event:N",
                title=None,
                sort=alt.SortField(field="magnitude", order="descending"),
            ),
            yOffset=alt.YOffset("phase:N", sort=["Before", "After"]),
            x=alt.X(
                "score:Q",
                title="Average mood (0–100)",
                scale=SCORE,
            ),
            color=alt.Color(
                "phase:N",
                scale=alt.Scale(
                    domain=["Before", "After"],
                    range=[COLORS["blue"], COLORS["green"]],
                ),
            ),
            tooltip=[
                "event:N",
                "phase:N",
                alt.Tooltip("score:Q", format=".1f"),
                alt.Tooltip("change:Q", format="+.1f"),
            ],
        )
    )

    return _style(
        alt.layer(
            bars,
            _message(not rows, "Waiting for complete event windows"),
        ),
        "Mood Before & After Events",
        f"{EFFECT_WINDOW_MINUTES:g}-minute windows · association, not causation",
    )


def fig_correlations(snapshot, analysis=None):
    result = (analysis or {}).get("correlations", {})
    matrix = result.get("matrix", [])
    metrics = result.get("metrics", [])

    values = {(a, b): matrix[i][j] for i, a in enumerate(metrics) for j, b in enumerate(metrics)}

    labels = [LABELS[m] for m in METRICS]
    rows = []

    for a in METRICS:
        for b in METRICS:
            value = values.get((a, b))

            rows.append(
                {
                    "row": LABELS[a],
                    "column": LABELS[b],
                    "defined": value is not None,
                    "value": value if value is not None else 0,
                    "label": f"{value:.2f}" if value is not None else "N/A",
                }
            )

    base = alt.Chart(_table(rows, ["row", "column", "defined", "value", "label"])).encode(
        x=alt.X(
            "column:N",
            title=None,
            sort=labels,
            axis=alt.Axis(labelAngle=-35),
        ),
        y=alt.Y("row:N", title=None, sort=labels),
        tooltip=["row:N", "column:N", "label:N"],
    )

    cells = base.mark_rect(
        stroke=COLORS["plot"],
        strokeWidth=2,
    ).encode(
        color=alt.condition(
            "datum.defined",
            alt.Color(
                "value:Q",
                title="r",
                scale=alt.Scale(
                    domain=[-1, 0, 1],
                    range=["#CB736B", "#273A37", "#409B83"],
                ),
            ),
            alt.value(COLORS["grid"]),
        ),
    )

    text = base.mark_text(
        color=COLORS["text"],
        fontSize=11,
    ).encode(text="label:N")

    method = "Spearman" if CORRELATION_METHOD == "ranked" else "Pearson"

    return _style(
        alt.layer(cells, text),
        f"{method} Correlation Matrix",
        "N/A = undefined correlation",
        310,
    )
