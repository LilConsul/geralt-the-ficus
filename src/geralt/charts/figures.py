"""Interactive Plotly visualisations for Geralt's dashboard."""

from datetime import timedelta
from html import escape

import plotly.graph_objects as go

from geralt.analysis.health import desirability
from geralt.analysis.stats import SOIL_JUMP
from geralt.core.contract import COMFORT, parse_time
from geralt.persona.mood import mood_state
from geralt.sim.model import LAMP_HOURS, THIRSTY

CHARTS = [
    "fig_timeline",
    "fig_comfort_map",
    "fig_needs_radar",
    "fig_daily_light",
    "fig_soil",
]
COLORS = {
    "background": "#192825",
    "plot": "#14211F",
    "text": "#E8F0E9",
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


def create_figure(title, x_title="", y_title="", height=370):
    """Apply consistent styling to all dashboard charts."""
    fig = go.Figure()

    fig.update_layout(
        title=title,
        template="plotly_dark",
        paper_bgcolor=COLORS["background"],
        plot_bgcolor=COLORS["plot"],
        font=dict(
            family="Arial",
            color=COLORS["text"],
            size=12,
        ),
        height=height,
        xaxis_title=x_title,
        yaxis_title=y_title,
        margin=dict(l=55, r=25, t=80, b=55),
        legend=dict(
            orientation="h",
            x=0,
            y=1.02,
        ),
    )

    fig.update_xaxes(gridcolor=COLORS["grid"])
    fig.update_yaxes(gridcolor=COLORS["grid"])

    return fig


def empty_figure(fig, message):
    """Display a message when there is not enough data."""
    fig.add_annotation(
        text=message,
        x=0.5,
        y=0.5,
        xref="paper",
        yref="paper",
        showarrow=False,
    )

    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)

    return fig


def fig_timeline(snapshot, analysis=None):
    """Display mood, health and events over simulated time."""
    fig = create_figure(
        "Mood & Health Timeline",
        "Simulated time",
        "Score (0–100)",
        height=420,
    )

    points = snapshot["points"]

    if not points:
        return empty_figure(fig, "Waiting for measurements")

    times = [parse_time(p["time"]) for p in points]
    mood = [p["mood"] for p in points]
    health = [p["health"] for p in points]

    states = [
        mood_state(p["mood"], p["health"] > 0)
        for p in points
    ]

    # Highlight periods with the same mood state.
    start = times[0]
    state = states[0]

    for index in range(1, len(points)):
        if states[index] != state:
            fig.add_vrect(
                x0=start,
                x1=times[index],
                fillcolor=STATE_COLORS[state],
                opacity=0.12,
                line_width=0,
                layer="below",
            )

            start = times[index]
            state = states[index]

    fig.add_vrect(
        x0=start,
        x1=times[-1],
        fillcolor=STATE_COLORS[state],
        opacity=0.12,
        line_width=0,
        layer="below",
    )

    # Health history.
    fig.add_trace(go.Scatter(
        x=times,
        y=health,
        name="Health",
        mode="lines" if len(points) > 1 else "markers",
        line=dict(color=COLORS["green"], width=3),
        hovertemplate="%{y:.1f} pts<extra>Health</extra>",
    ))

    # Mood history.
    fig.add_trace(go.Scatter(
        x=times,
        y=mood,
        name="Mood",
        mode="lines" if len(points) > 1 else "markers",
        line=dict(color=COLORS["gold"], width=3),
        customdata=states,
        hovertemplate=(
            "%{y:.1f} pts · %{customdata}"
            "<extra>Mood</extra>"
        ),
    ))

    # Group events that occurred at the same time.
    events = {}

    for event in snapshot["events"]:
        event_time = parse_time(event["time"])

        if times[0] <= event_time <= times[-1]:
            kind = event["kind"].replace("_", " ").title()
            detail = escape(str(event.get("detail", "")))

            events.setdefault(event_time, []).append(
                f"{kind}: {detail}"
            )

    if events:
        fig.add_trace(go.Scatter(
            x=list(events),
            y=[105] * len(events),
            mode="markers",
            name="Events",
            marker=dict(
                color=COLORS["purple"],
                size=10,
                symbol="diamond",
            ),
            text=[
                "<br>".join(details)
                for details in events.values()
            ],
            hovertemplate="%{text}<extra>Event</extra>",
        ))

    fig.update_yaxes(
        range=[0, 112],
        tickvals=[0, 25, 50, 75, 100],
    )

    fig.update_xaxes(tickformat="%d %b %H:%M")
    fig.update_layout(hovermode="x unified")

    return fig


# Adding needs radar
def fig_comfort_map(snapshot, analysis=None):
    """Visualise temperature and humidity with a fading trail."""
    fig = create_figure(
        "Climate Comfort Map",
        "Temperature (°C)",
        "Humidity (%)",
    )

    points = snapshot["points"]

    if not points:
        return empty_figure(fig, "Waiting for climate readings")

    trail = points[-120:]

    temperatures = [p["air_temperature"] for p in trail]
    humidity = [p["air_humidity"] for p in trail]

    temp_min, temp_max = COMFORT["air_temperature"]
    hum_min, hum_max = COMFORT["air_humidity"]

    # Highlight the ideal climate conditions.
    fig.add_shape(
        type="rect",
        x0=temp_min,
        x1=temp_max,
        y0=hum_min,
        y1=hum_max,
        fillcolor=COLORS["green"],
        opacity=0.15,
        line=dict(
            color=COLORS["green"],
            dash="dot",
        ),
        layer="below",
    )

    fig.add_annotation(
        x=(temp_min + temp_max) / 2,
        y=hum_max,
        text="Comfort zone",
        showarrow=False,
        yanchor="bottom",
        font=dict(color=COLORS["green"]),
    )

    # Older readings are darker than recent readings.
    fig.add_trace(go.Scatter(
        x=temperatures,
        y=humidity,
        mode="lines+markers",
        name="Recent readings",
        line=dict(
            color="rgba(100,213,209,0.35)",
            width=1.5,
        ),
        marker=dict(
            size=6,
            color=list(range(len(trail))),
            colorscale=[
                [0, COLORS["grid"]],
                [1, COLORS["teal"]],
            ],
            showscale=False,
        ),
        text=[
            parse_time(p["time"]).strftime("%d %b %H:%M")
            for p in trail
        ],
        hovertemplate=(
            "%{text}<br>"
            "%{x:.1f} °C<br>"
            "%{y:.1f}% humidity"
            "<extra>Reading</extra>"
        ),
    ))

    # Highlight Geralt's current position.
    fig.add_trace(go.Scatter(
        x=[temperatures[-1]],
        y=[humidity[-1]],
        mode="markers",
        name="Current position",
        marker=dict(
            color=COLORS["gold"],
            size=14,
            line=dict(
                color=COLORS["text"],
                width=2,
            ),
        ),
        hovertemplate=(
            "%{x:.1f} °C<br>"
            "%{y:.1f}% humidity"
            "<extra>Current</extra>"
        ),
    ))

    fig.update_xaxes(
        range=[
            min(temp_min, min(temperatures)) - 2,
            max(temp_max, max(temperatures)) + 2,
        ],
    )

    fig.update_yaxes(
        range=[
            max(0, min(hum_min, min(humidity)) - 5),
            min(100, max(hum_max, max(humidity)) + 7),
        ],
    )

    return fig

# Adding lightning graph


def fig_daily_light(snapshot, analysis=None):
    """Display daylight, night periods and the ideal light level."""
    fig = create_figure(
        "Daily Light Cycle",
        "Simulated time",
        "Light (lux)",
    )

    points = snapshot["points"]

    if not points:
        return empty_figure(fig, "Waiting for light readings")

    times = [parse_time(p["time"]) for p in points]
    light = [p["light"] for p in points]

    start = times[0]
    end = times[-1]

    day = start.replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )

    # Highlight night periods and daytime light requirements.
    while day <= end:
        dawn = day + timedelta(hours=min(LAMP_HOURS))
        dusk = day + timedelta(hours=max(LAMP_HOURS) + 1)

        night_periods = [
            (day, dawn),
            (dusk, day + timedelta(days=1)),
        ]

        for night_start, night_end in night_periods:
            left = max(night_start, start)
            right = min(night_end, end)

            if left < right:
                fig.add_vrect(
                    x0=left,
                    x1=right,
                    fillcolor=COLORS["blue"],
                    opacity=0.12,
                    line_width=0,
                    layer="below",
                )

        # Ideal light level applies only during daylight.
        if max(dawn, start) < min(dusk, end):
            fig.add_shape(
                type="line",
                x0=max(dawn, start),
                x1=min(dusk, end),
                y0=COMFORT["light"][0],
                y1=COMFORT["light"][0],
                line=dict(
                    color=COLORS["green"],
                    dash="dash",
                    width=2,
                ),
            )

        day += timedelta(days=1)

    fig.add_trace(go.Scatter(
        x=times,
        y=light,
        name="Light intensity",
        mode="lines" if len(points) > 1 else "markers",
        fill="tozeroy",
        fillcolor="rgba(229,188,113,0.18)",
        line=dict(
            color=COLORS["gold"],
            width=3,
        ),
        hovertemplate="%{y:,.0f} lux<extra>Light</extra>",
    ))

    fig.update_xaxes(tickformat="%d %b %H:%M")
    fig.update_yaxes(rangemode="tozero")

    return fig


#adding soil moisture forecast
def fig_soil(snapshot, analysis=None):
    """Display soil moisture, comfort range and drying forecast."""
    fig = create_figure(
        "Soil Moisture & Water Forecast",
        "Simulated time",
        "Soil moisture (%)",
    )

    points = snapshot["points"]

    if not points:
        return empty_figure(fig, "Waiting for soil readings")

    times = [parse_time(p["time"]) for p in points]
    moisture = [p["soil_moisture"] for p in points]

    low, high = COMFORT["soil_moisture"]

    # Ideal soil moisture range.
    fig.add_hrect(
        y0=low,
        y1=high,
        fillcolor=COLORS["green"],
        opacity=0.15,
        line_width=0,
        layer="below",
    )

    # Critical moisture threshold.
    fig.add_hline(
        y=THIRSTY,
        line_color=COLORS["red"],
        line_dash="dot",
        annotation_text="Thirsty threshold",
        annotation_position="bottom left",
    )

    # Actual sensor readings.
    fig.add_trace(go.Scatter(
        x=times,
        y=moisture,
        name="Soil moisture",
        mode="lines" if len(points) > 1 else "markers",
        line=dict(
            color=COLORS["teal"],
            width=3,
        ),
        hovertemplate="%{y:.1f}%<extra>Soil moisture</extra>",
    ))

    forecast = (analysis or {}).get("soil_forecast", {})
    fitted = forecast.get("fitted", [])

    # Historical linear fits calculated by the analysis module.
    if len(fitted) == len(points) and any(
        value is not None for value in fitted
    ):
        fit_times = []
        fit_values = []

        for i, value in enumerate(fitted):
            # Do not connect separate drying periods.
            if i > 0 and moisture[i] - moisture[i - 1] > SOIL_JUMP:
                fit_times.append(times[i])
                fit_values.append(None)

            fit_times.append(times[i])
            fit_values.append(value)

        fig.add_trace(go.Scatter(
            x=fit_times,
            y=fit_values,
            name="Linear drying fit",
            mode="lines",
            connectgaps=False,
            line=dict(
                color=COLORS["blue"],
                dash="dash",
                width=2,
            ),
        ))

    hours = forecast.get("hours_to_thirsty")
    slope = forecast.get("slope_per_hour")

    # Project future moisture, assuming no additional watering.
    if (
        hours is not None
        and hours > 0
        and slope is not None
        and slope < 0
        and fitted
        and fitted[-1] is not None
    ):
        horizon = min(hours, 24)
        future_time = times[-1] + timedelta(hours=horizon)
        future_moisture = fitted[-1] + slope * horizon

        fig.add_trace(go.Scatter(
            x=[times[-1], future_time],
            y=[fitted[-1], future_moisture],
            name="Forecast (up to 24h)",
            mode="lines+markers",
            line=dict(
                color=COLORS["gold"],
                dash="dot",
                width=3,
            ),
        ))

    fig.update_xaxes(tickformat="%d %b %H:%M")
    fig.update_yaxes(range=[0, 100])
    fig.update_layout(hovermode="x unified")

    return fig
