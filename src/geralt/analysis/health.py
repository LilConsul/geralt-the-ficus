"""Geralt's health rules and notices (issue 2, owner: Michał).

Every factor gets a desirability d in 0..1 (1 = fine, 0 = unacceptable), and the overall
desirability D is their weighted geometric mean. Each d is floored at FACTOR_FLOOR first, so a
factor at 0 pulls D down by its weight instead of zeroing it, and several bad factors add up. The
factors are:
- one Derringer-Suich curve per sensor, plus one for the vapour pressure deficit (VPD), which
  joins air temperature and humidity: hot and dry air is worse than either alone;
- pests: a score that worsens with infestation pressure;
- pairs that only hurt together (cold + wet soil, hot + dry soil, salts + dry soil):
  d = 1 - a*b, where a and b are how bad each side is.

Health changes by k * (logit D - logit NEUTRAL) per hour: zero at NEUTRAL, steeper the closer D
gets to 0 or 1, with separate k for decline and recovery.

Sources:
- Desirability functions: NIST/SEMATECH e-Handbook of Statistical Methods, 5.5.3.2.2,
  https://itl.nist.gov/div898/handbook/pri/section5/pri5322.htm
- Weighted geometric mean of desirabilities: JMP 14 docs, "Construction of Desirability
  Functions", https://www.jmp.com/support/help/14/construction-of-desirability-functions.shtml
- Ficus benjamina care (temperature, water, light, leaf drop): Clemson HGIC 1514,
  https://hgic.clemson.edu/factsheet/weeping-ficus/ ; NC State Extension Plant Toolbox,
  https://plants.ces.ncsu.edu/plants/ficus-benjamina/common-name/benjamin-tree
- Ficus chilling limit (keep above 60 °F / 16 °C; 65-80 °F best): UF/IFAS EP136,
  https://edis.ifas.ufl.edu/publication/EP136
- Saturation vapour pressure (Tetens form): FAO Irrigation and Drainage Paper 56, eq. 11.

The sensor targets come from those care sources. The limits, exponents, pest score, weights,
NEUTRAL and the rates were fitted with CMA-ES to expected health curves of scripted scenarios on
the simulator's clock (tools/fit_health/, chosen fit in fit_chosen.json). The dry-soil limit is
calibrated against the live simulator. Rates are per simulated hour.
"""

from math import exp, isfinite, log

# (kind, L, T, U, weight, ideal text); "max" ignores U, "min" ignores L.
LIMITS = {
    "soil_moisture": (
        "target",
        20.0,
        55.0,
        89.96043883604993,
        0.010434277633741287,
        "40-70 %",
    ),
    "air_temperature": ("target", 11.558322638894483, 20.0, 50.0, 0.35, "18-27 °C"),
    "air_humidity": ("target", 10.0, 60.0, 98.0, 0.0570924598983307, "40-80 %"),
    "light": ("max", 4.890087915710393, 5000.0, None, 0.6025146764703108, "≥ 5000 lux by day"),
    "toxicity": ("min", None, 40.0, 94.77097652884433, 1.0548554915811494, "≤ 40"),
    "vpd": ("target", 0.2, 1.2, 1.9752413513277167, 0.016443462147725556, "about 1 kPa"),
}
SENSORS = ("soil_moisture", "air_temperature", "air_humidity", "light", "toxicity")
NAMES = {
    "soil_moisture": "Soil moisture",
    "air_temperature": "Air temperature",
    "air_humidity": "Air humidity",
    "light": "Light",
    "toxicity": "Toxicity",
    "vpd": "Air dryness (VPD)",
}
UNITS = {
    "soil_moisture": "%",
    "air_temperature": "°C",
    "air_humidity": "%",
    "light": " lux",
    "toxicity": "",
    "vpd": " kPa",
}
PEST_SCORE = 0.16252073702025008
PEST_WEIGHT = 0.5401667150840789
# name: ((metric, side of its T that counts as bad), (metric, side), weight, notice text)
PAIRS = {
    "cold_wet": (
        ("air_temperature", "below"),
        ("soil_moisture", "above"),
        0.0920034754314036,
        "Cold air and wet soil together invite root rot.",
    ),
    "hot_dry": (
        ("air_temperature", "above"),
        ("soil_moisture", "below"),
        0.04714423657256044,
        "Warm air on dry soil makes him wilt.",
    ),
    "salty_dry": (
        ("toxicity", "above"),
        ("soil_moisture", "below"),
        0.09160025479550654,
        "Fertiliser salts concentrate in the dry soil.",
    ),
}
EXPONENT_LOW = 3.196853532703556
EXPONENT_HIGH = 1.678181972026722
NEUTRAL = 0.901152522803735
# The fit's shape is per simulated hour; SPEEDUP makes all-care-off death land in the spec's 3-5 real minutes.
SPEEDUP = 5.0
K_DOWN = 0.7487596314553063 * SPEEDUP
K_UP = 0.9252164821627086 * SPEEDUP
# The constants were fitted with this floor; changing it changes how hard a factor at 0 bites.
FACTOR_FLOOR = 1e-300
# logit(0) is -inf, so a single factor at 0 would kill within the hour without this floor.
D_FLOOR = 0.001
NOTICE_BELOW = 0.8
BAD_BELOW = 0.4

for _metric, (_kind, _low, _target, _high, _w, _) in LIMITS.items():
    if (_kind != "max" and not _target < _high) or (_kind != "min" and not _low < _target):
        raise ValueError(f"Desirability limits for {_metric} must satisfy L < T < U.")
WEIGHTS = {
    **{metric: limits[4] for metric, limits in LIMITS.items()},
    "pests": PEST_WEIGHT,
    **{name: pair[2] for name, pair in PAIRS.items()},
}
WEIGHT_SUM = sum(WEIGHTS.values())


def desirability(metric: str, value: float) -> float:
    """Derringer-Suich desirability of one reading (NIST 5.5.3.2.2), in 0..1."""
    kind, low, target, high, _, _ = LIMITS[metric]
    if kind == "max":
        if value >= target:
            return 1.0
        return 0.0 if value <= low else ((value - low) / (target - low)) ** EXPONENT_LOW
    if kind == "min":
        if value <= target:
            return 1.0
        return 0.0 if value >= high else ((value - high) / (target - high)) ** EXPONENT_HIGH
    if value <= low or value >= high:
        return 0.0
    if value <= target:
        return ((value - low) / (target - low)) ** EXPONENT_LOW
    return ((value - high) / (target - high)) ** EXPONENT_HIGH


def vapour_pressure_deficit(temperature: float, humidity: float) -> float:
    """kPa of drying power of the air: saturation vapour pressure (FAO-56 eq. 11) minus actual."""
    saturation = 0.6108 * exp(17.27 * temperature / (temperature + 237.3))
    return saturation * (1 - min(100.0, max(0.0, humidity)) / 100)


def badness(metric: str, value: float, side: str) -> float:
    """1 - d when `value` is on `side` ("below"/"above") of the metric's target, else 0."""
    if not isfinite(value):
        return 1.0
    target = LIMITS[metric][2]
    on_side = value < target if side == "below" else value > target
    return 1.0 - desirability(metric, value) if on_side else 0.0


def overall(scores: dict) -> float:
    """Weighted geometric mean D = Π max(dᵢ, FACTOR_FLOOR)^(wᵢ/Σw) of the factor desirabilities."""
    result = 1.0
    for name, score in scores.items():
        result *= max(score, FACTOR_FLOOR) ** (WEIGHTS[name] / WEIGHT_SUM)
    return result


def health_rate(wellbeing: float) -> float:
    """Health change per simulated hour for overall desirability D (logit slope, zero at NEUTRAL)."""
    clamped = min(1 - D_FLOOR, max(D_FLOOR, wellbeing))
    gap = log(clamped / (1 - clamped)) - log(NEUTRAL / (1 - NEUTRAL))
    return (K_DOWN if gap < 0 else K_UP) * gap


def _shown(metric: str, value: float) -> str:
    return f"{value:.1f}{UNITS[metric]}" if metric == "vpd" else f"{value:.0f}{UNITS[metric]}"


def assess(conditions: dict) -> dict:
    """Turn the current conditions into Geralt's reaction.

    Called by the plant model (geralt/sim/model.py) on every tick, and by the
    dashboard on the latest point to show the notices.

    conditions = {"soil_moisture": %, "light": lux, "air_temperature": C,
                  "air_humidity": %, "toxicity": 0..100, "pests": str | None,
                  "daytime": bool}
    Return {
      "mood_target": float,         # 0..100; the model moves mood towards it
      "health_per_hour": float,     # > 0 recovers, < 0 declines (per simulated hour)
      "notices": [{"metric": str, "value": float | None, "ideal": str,
                   "severity": "ok" | "warn" | "bad", "text": str}]
    }
    Light counts only while `daytime` is true; at night its desirability is 1.
    Optional `pest_pressure` scales the fitted pest penalty from 0 to 1.
    """
    values = {metric: float(conditions[metric]) for metric in SENSORS}
    values["vpd"] = vapour_pressure_deficit(values["air_temperature"], values["air_humidity"])
    scores = {}
    for metric in LIMITS:
        value = values[metric]
        if metric == "light" and not conditions["daytime"]:
            scores[metric] = 1.0
        elif not isfinite(value):
            scores[metric] = 0.0
        else:
            scores[metric] = desirability(metric, value)
    pests = conditions.get("pests")
    pressure = min(1.0, max(0.0, conditions.get("pest_pressure", 1.0))) if pests else 0.0
    scores["pests"] = 1.0 - (1.0 - PEST_SCORE) * pressure
    for name, ((metric_a, side_a), (metric_b, side_b), _, _) in PAIRS.items():
        scores[name] = 1.0 - badness(metric_a, values[metric_a], side_a) * badness(
            metric_b, values[metric_b], side_b
        )

    wellbeing = overall(scores)

    notices = []
    for metric in LIMITS:
        score = scores[metric]
        if score >= NOTICE_BELOW:
            continue
        value = values[metric]
        ideal = LIMITS[metric][5]
        notices.append(
            {
                "metric": metric,
                "value": round(value, 1) if isfinite(value) else None,
                "ideal": ideal,
                "severity": "bad" if score < BAD_BELOW else "warn",
                "text": f"{NAMES[metric]} is {_shown(metric, value)}; a ficus wants {ideal}.",
            }
        )
    if pests:
        notices.append(
            {
                "metric": "pests",
                "value": None,
                "ideal": "none",
                "severity": "bad" if pressure >= 0.5 else "warn",
                "text": f"{str(pests).replace('_', ' ')} on the leaves.",
            }
        )
    for name, (_, _, _, text) in PAIRS.items():
        if scores[name] < NOTICE_BELOW:
            notices.append(
                {
                    "metric": name,
                    "value": None,
                    "ideal": "not both at once",
                    "severity": "bad" if scores[name] < BAD_BELOW else "warn",
                    "text": text,
                }
            )
    return {
        "mood_target": 100.0 * wellbeing,
        "health_per_hour": health_rate(wellbeing),
        "notices": notices,
    }
