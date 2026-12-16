"""Statistical analysis of a snapshot (issue 2, owner: Michał).

Pure functions over snapshot["points"] and snapshot["events"]. A value is None only where it is
mathematically undefined (for example a correlation with a constant metric); judging whether a
short session's numbers mean much is left to the charts.

- soil_forecast: the points are split into drain stretches at waterings (soil rising by more than
  SOIL_JUMP between two points). Each stretch gets a least-squares line weighted towards its
  newest points (half-life HALF_LIFE_HOURS), because soil drains faster as it gets warmer and the
  forecast should follow the current rate. The last stretch gives the slope and the hours until
  soil reaches THIRSTY.
- event_effects: mean mood in the EFFECT_WINDOW_MINUTES before and after each event, per kind.
- anomalies: Hampel identifier on the air readings: a reading is flagged when it is more than
  HAMPEL_K robust standard deviations (1.4826 * MAD) from the rolling median.
- correlations: rank (Spearman) or linear (Pearson) correlation of every pair of metrics.
- comfort_share: the share of points inside contract.COMFORT; light only counts by day.

Sources:
- Hampel identifier: MathWorks Signal Processing Toolbox, `hampel`,
  https://www.mathworks.com/help/signal/ref/hampel.html ; SAS blog, "The Hampel identifier:
  Robust outlier detection in a time series",
  https://blogs.sas.com/content/iml/2021/06/01/hampel-filter-robust-outliers.html
- Exponentially weighted least squares (forgetting factor): Wikipedia, "Recursive least squares
  filter", https://en.wikipedia.org/wiki/Recursive_least_squares_filter
"""

from bisect import bisect_left, bisect_right
from statistics import StatisticsError, correlation, mean, median

from geralt.core.contract import COMFORT, EVENT_KINDS, METRICS, parse_time
from geralt.sim.model import LAMP_HOURS, THIRSTY

HALF_LIFE_HOURS = 0.5
SOIL_JUMP = 5.0
EFFECT_WINDOW_MINUTES = 20.0
HAMPEL_HALF_WINDOW_MINUTES = 30.0
HAMPEL_K = 3.0
# The live model's air readings carry no noise, so a calm hour has MAD = 0; the floor keeps
# the steps from the window opening and closing from being flagged.
HAMPEL_FLOOR = {"air_temperature": 0.75, "air_humidity": 1.5}
CORRELATION_METHOD = "ranked"  # "linear" = Pearson
MAD_TO_SIGMA = 1.4826


def _minutes(points: list[dict]) -> list[float]:
    if not points:
        return []
    start = parse_time(points[0]["time"])
    return [(parse_time(p["time"]) - start).total_seconds() / 60 for p in points]


def _weighted_line(hours: list[float], values: list[float]) -> tuple[float, list[float]]:
    now = hours[-1]
    weights = [0.5 ** ((now - h) / HALF_LIFE_HOURS) for h in hours]
    total = sum(weights)
    h_mean = sum(w * h for w, h in zip(weights, hours)) / total
    v_mean = sum(w * v for w, v in zip(weights, values)) / total
    slope = sum(w * (h - h_mean) * (v - v_mean) for w, h, v in zip(weights, hours, values)) / sum(
        w * (h - h_mean) ** 2 for w, h in zip(weights, hours)
    )
    return slope, [v_mean + slope * (h - h_mean) for h in hours]


def soil_forecast(points: list[dict]) -> dict:
    """Weighted linear fit per drain stretch; slope and hours to THIRSTY from the last one.

    Return {"slope_per_hour": float|None, "hours_to_thirsty": float|None,
            "fitted": [float|None, ...]} with "fitted" aligned with points (None on stretches
    shorter than 3 points). hours_to_thirsty is 0 when the last reading is already below
    THIRSTY and None when the soil is not drying out.
    """
    hours = [m / 60 for m in _minutes(points)]
    soil = [p["soil_moisture"] for p in points]
    fitted: list[float | None] = [None] * len(points)
    slope = None
    start = 0
    for end in range(1, len(points) + 1):
        if end < len(points) and soil[end] - soil[end - 1] <= SOIL_JUMP:
            continue
        slope = None
        if end - start >= 3:
            slope, fitted[start:end] = _weighted_line(hours[start:end], soil[start:end])
        start = end

    if not points:
        hours_to_thirsty = None
    elif soil[-1] < THIRSTY:
        hours_to_thirsty = 0.0
    elif slope is None or slope >= 0:
        hours_to_thirsty = None
    else:
        hours_to_thirsty = max(0.0, (THIRSTY - fitted[-1]) / slope)
    return {"slope_per_hour": slope, "hours_to_thirsty": hours_to_thirsty, "fitted": fitted}


def _mean_or_none(values: list[float]) -> float | None:
    return mean(values) if values else None


def event_effects(points: list[dict], events: list[dict]) -> list[dict]:
    """Mood before and after each kind of event, in contract.EVENT_KINDS order.

    Return [{"kind": str, "count": int, "mood_before": float|None, "mood_after": float|None,
             "recovery_minutes": float|None}]. count covers every event of the kind; the means
    use only events with a full EFFECT_WINDOW_MINUTES of points on both sides, so a fresh
    event's numbers appear once its window has passed. recovery_minutes is the mean time for
    mood to climb back to its before-level, over the events after which mood dropped and did.
    """
    minutes = _minutes(points)
    mood = [p["mood"] for p in points]
    origin = parse_time(points[0]["time"]) if points else None
    window = EFFECT_WINDOW_MINUTES
    effects = []
    for kind in EVENT_KINDS:
        of_kind = [e for e in events if e["kind"] == kind]
        if not of_kind:
            continue
        befores, afters, recoveries = [], [], []
        for event in of_kind:
            if origin is None:
                continue
            at = (parse_time(event["time"]) - origin).total_seconds() / 60
            if at - window < minutes[0] or at + window > minutes[-1]:
                continue
            before = [v for m, v in zip(minutes, mood) if at - window <= m < at]
            after = [v for m, v in zip(minutes, mood) if at < m <= at + window]
            if not before or not after:
                continue
            befores.append(mean(before))
            afters.append(mean(after))
            if afters[-1] < befores[-1]:
                back = next((m for m, v in zip(minutes, mood) if m > at and v >= befores[-1]), None)
                if back is not None:
                    recoveries.append(back - at)
        effects.append(
            {
                "kind": kind,
                "count": len(of_kind),
                "mood_before": _mean_or_none(befores),
                "mood_after": _mean_or_none(afters),
                "recovery_minutes": _mean_or_none(recoveries),
            }
        )
    return effects


def hampel(points: list[dict], metric: str) -> list[tuple[float, float]]:
    """(rolling median, scale) per point for the Hampel identifier on `metric`.

    The window holds the points within HAMPEL_HALF_WINDOW_MINUTES on either side, so it shrinks
    at the ends of the data; scale is 1.4826 * MAD, but never below HAMPEL_FLOOR[metric].
    """
    minutes = _minutes(points)
    values = [p[metric] for p in points]
    half = HAMPEL_HALF_WINDOW_MINUTES
    bands = []
    for m in minutes:
        window = values[bisect_left(minutes, m - half) : bisect_right(minutes, m + half)]
        centre = median(window)
        spread = median(abs(v - centre) for v in window)
        bands.append((centre, max(MAD_TO_SIGMA * spread, HAMPEL_FLOOR[metric])))
    return bands


def anomalies(points: list[dict]) -> list[dict]:
    """Readings flagged by the Hampel identifier, in time order.

    Return [{"time": str, "metric": str, "value": float, "z": float}], one row per flagged
    reading, where z = (value - rolling median) / scale.
    """
    bands = {metric: hampel(points, metric) for metric in HAMPEL_FLOOR}
    found = []
    for i, point in enumerate(points):
        for metric, band in bands.items():
            centre, scale = band[i]
            z = (point[metric] - centre) / scale
            if abs(z) > HAMPEL_K:
                found.append(
                    {"time": point["time"], "metric": metric, "value": point[metric], "z": z}
                )
    return found


def correlations(points: list[dict]) -> dict:
    """Correlation of every pair of contract.METRICS.

    Return {"metrics": [str, ...], "matrix": [[float|None, ...], ...]}; a cell is None when it is
    undefined (fewer than 2 points, or a metric that never changes).
    """
    columns = [[p[metric] for p in points] for metric in METRICS]
    matrix = []
    for x in columns:
        row = []
        for y in columns:
            try:
                row.append(correlation(x, y, method=CORRELATION_METHOD))
            except StatisticsError:
                row.append(None)
        matrix.append(row)
    return {"metrics": list(METRICS), "matrix": matrix}


def comfort_share(points: list[dict]) -> dict:
    """Share of points (0..1) inside contract.COMFORT, per metric there.

    Light counts only points in LAMP_HOURS, the hours the model calls daytime, since the comfort
    range is a daytime one. None when no point counts.
    """
    shares = {}
    for metric, (low, high) in COMFORT.items():
        counted = [
            p[metric]
            for p in points
            if metric != "light" or parse_time(p["time"]).hour in LAMP_HOURS
        ]
        inside = [v for v in counted if v >= low and (high is None or v <= high)]
        shares[metric] = len(inside) / len(counted) if counted else None
    return shares


def analyze(snapshot: dict) -> dict:
    """Return the analysis of one snapshot's points and events.

    Shape (every list aligned with snapshot["points"] where noted):
      "soil_forecast": {"slope_per_hour": float|None, "hours_to_thirsty": float|None,
                        "fitted": [float|None, ...]},          # aligned with points
      "event_effects": [{"kind": str, "count": int, "mood_before": float|None,
                         "mood_after": float|None, "recovery_minutes": float|None}],
      "anomalies": [{"time": str, "metric": str, "value": float, "z": float}],
      "correlations": {"metrics": [str, ...], "matrix": [[float|None, ...], ...]},
      "comfort_share": {"soil_moisture": float|None, "air_temperature": float|None,
                        "air_humidity": float|None, "light": float|None}   # 0..1
    """
    points, events = snapshot["points"], snapshot["events"]
    return {
        "soil_forecast": soil_forecast(points),
        "event_effects": event_effects(points, events),
        "anomalies": anomalies(points),
        "correlations": correlations(points),
        "comfort_share": comfort_share(points),
    }
