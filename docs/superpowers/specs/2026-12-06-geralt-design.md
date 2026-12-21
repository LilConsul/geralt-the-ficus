# Geralt of Rivia, the Ficus: design

Date: 2026-12-06 · Status: approved; work split revised 2026-12-07 (§9)

## 1. Intent

The lab's final step asks us to extend the baseline (one plot plus simple
statistics) into a richer view with statistical analysis. We turn the abstract
"room sensors" into one character the audience can care about: **Geralt**, a
real ficus that belongs to a team member, named after Geralt of Rivia.

A simulator produces Geralt's environment: soil, light, air temperature and
humidity. The dashboard shows how he is doing. His **photo and lines react to
his mood**, and **charts and analysis explain why**. A small control panel lets
us switch his care systems on and off. The demo story is: everything works →
we switch care off → the charts degrade and Geralt complains → he slowly dies →
we revive him.

Why this shape:
- It gives the presentation a story, so the statistics have something to explain.
- It keeps the teacher's architecture: a producer and a consumer as two
  processes, synchronised only through files. We add one channel in the
  opposite direction (commands).
- It splits into four nearly independent parts for four people.

## 2. Goals, non-goals, anti-goals

**Goals**
- Geralt's picture, size, colour and lines visibly follow his mood and health.
- Toggles and buttons in the dashboard change the simulation within a few seconds.
- With all care switched off, Geralt dies in a few real minutes. Revive restores him.
- Rich charts and analysis: forecast, event effects, anomalies, correlations,
  and time in the comfort zone.
- The team works in parallel against a fixed data contract and a demo snapshot.

**Non-goals**
- Real hardware sensors, authentication, multiple plants.
- Runtime AI. Images and lines are generated **once** and committed.
- Plant-biology accuracy. The model only needs to be plausible and fun.

**Anti-goals** (failure even if it technically works)
- The dashboard owns or runs the simulation. Streamlit reruns must never drive acquisition.
- One teammate's unfinished work breaks the demo. Every part must degrade gracefully.
- More than two project commands. Everything runs through `uv run test` and `uv run app`.
- Official Witcher art, logos, music or quoted lines. Witcher references are our
  own parody: our own photo, our own wording.

## 3. Approaches considered

How the dashboard sends control actions to the producer:

| Approach | Trade-off | Decision |
|---|---|---|
| **Append-only `commands.jsonl` in the session folder** (dashboard writes, collector reads new complete lines) | Keeps two processes and file-only sync; no click is lost; easy to inspect and test | **Chosen** |
| Run the simulation inside Streamlit (`session_state`) | Simplest, but breaks the producer/consumer split and the baseline rule "never call the simulator from the page" | Rejected |
| HTTP/socket between the processes | More moving parts than a lab project needs | Rejected |

Where the analysis is computed: the baseline computes statistics in the
collector. For Geralt, **analysis functions are pure functions called by the
dashboard on the snapshot's points**. This keeps the analytics work independent
of the simulator work (team independence beats the baseline convention here).
Charts receive the analysis results as arguments and never compute them.

## 4. Architecture

```text
 ┌────────────── collector process (python -m geralt.sim)──────────┐
 │ collector loop (core): clock, files, command reader            │
 │   └─▶ plant model (issue 1) ◀── events.py (random, issue 1)    │
 │          └─▶ health.assess() (issue 2): mood/health + notices  │
 │     │  ▲                                                       │
 │     │  └── reads new lines of commands.jsonl ◀─────────────┐    │
 │     ▼                                                      │    │
 │ raw.jsonl (archive) + latest.json (bounded snapshot, v2)   │    │
 └──────────────────────────────┬─────────────────────────────┼────┘
                                │ read                        │ append
 ┌──────────── dashboard process (streamlit) ─────────────────┴────┐
 │ geralt_contract (validate) → analytics (pure) → charts (Altair)  │
 │ geralt_persona: mood → image + line; health → size/colour        │
 │ control panel → commands.jsonl · debug sliders (display only)    │
 └──────────────────────────────────────────────────────────────────┘
```

Files live in the existing session folder `output/sessions/<id>/`:
`raw.jsonl`, `latest.json`, `commands.jsonl`, `session.json`.

## 4a. Project layout

The project was restarted from scratch after the baseline: one package in `src/`, one
subpackage per area of ownership, and exactly two commands.

```text
src/geralt/
  core/       contract.py, commands.py, sandbox.py, demo.json      Denys
  persona/    mood.py, card.py, medallion.py, runes.py, assets/    Denys
  sim/        collector.py, __main__.py (collector loop)           Denys
  sim/        model.py, events.py                                  Valerii
  analysis/   health.py, stats.py                                  Michał
  charts/     figures.py (Altair)                                  Viktoria
  app/        dashboard.py (Streamlit): first version Denys, then  Viktoria
src/tests/<area>/test_*.py  tests mirror src/geralt/<area>/      each owner
src/tests/test_commands.py  project-level tests (the two commands)
src/scripts/                the two commands: uv run test, uv run app
```

- `uv run test` runs pytest over `src/tests/` in parallel (`-n auto`, pytest-xdist).
- The project root holds only `src/`, docs and config files.
- `uv run app` starts the collector (when `geralt/sim/__main__.py` exists) and the
  dashboard; Ctrl+C stops both.
- Session files go to `output/sessions/<id>/`, which git ignores.

## 5. Data contract (owned by core, fixed before the issues are opened)

### 5.1 Snapshot `latest.json` (schema v2)

```json
{
  "schema_version": 2,
  "kind": "geralt",
  "status": "running",                // running | completed | interrupted | failed
  "source_mode": "simulation",        // simulation | demo
  "started_at": "2026-12-06T16:00:00+00:00",   // real UTC
  "published_at": "2026-12-06T16:05:00+00:00", // real UTC
  "time_scale": 120,                  // simulated seconds per real second
  "sim_time": "2026-12-07T02:00:00+00:00",     // simulated clock, now
  "units": {"soil_moisture": "%", "light": "lux", "air_temperature": "C",
            "air_humidity": "%", "mood": "pt", "health": "pt", "toxicity": "pt"},
  "points": [                         // ordered by time, at most 720 entries
    {"time": "<sim ISO>", "soil_moisture": 52.1, "light": 8400.0,
     "air_temperature": 21.3, "air_humidity": 47.0,
     "mood": 78.0, "health": 96.0, "toxicity": 5.0}
  ],
  "state": {
    "mood": 78.0, "health": 96.0, "toxicity": 5.0,   // all 0..100
    "alive": true,
    "window_open": false,
    "weather": "sunny",              // sunny | cloudy | heatwave
    "pests": null                    // null | "spider_mite" | "aphids"
  },
  "toggles": {"auto_water": true, "auto_window": true, "grow_lamp": true},
  "events": [                         // ordered by time, at most 200 newest
    {"time": "<sim ISO>", "kind": "water", "source": "automation",
     "detail": "Soil 24% < 25%: watered"}
  ],
  "last_command_id": "6f1c…"          // id of the last applied command, or null
}
```

- `points[i].time` and `events[i].time` use the **simulated** clock.
  `published_at` uses the real clock and is used for freshness.
- All values are finite numbers. Mood, health and toxicity are clamped to 0..100.
- Event `kind` values: `water`, `fertilize`, `window_open`, `window_close`,
  `toggle`, `weather_change`, `pests_appeared`, `pests_banished`, `anomaly`,
  `death`, `revive`. Event `source` values: `user`, `automation`, `random`.
- Extra keys are allowed. Readers ignore what they do not know.
- *(Call made by Claude.)* The collector ticks **once per real second**. Each
  tick advances the simulated clock by `time_scale` seconds (default 120 =
  2 simulated minutes) and appends one point. So 720 points = 12 real minutes =
  24 simulated hours. That fits a full day for the light chart, and a whole
  "switch off → die → revive" demo.

### 5.2 Commands `commands.jsonl` (append-only, one JSON object per line)

```json
{"id": "<uuid4>", "issued_at": "<real ISO>", "action": "set_toggle", "toggle": "auto_water", "enabled": false}
{"id": "<uuid4>", "issued_at": "<real ISO>", "action": "water_now"}
{"id": "<uuid4>", "issued_at": "<real ISO>", "action": "fertilize"}
{"id": "<uuid4>", "issued_at": "<real ISO>", "action": "banish_pests"}
{"id": "<uuid4>", "issued_at": "<real ISO>", "action": "revive"}
```

- `toggle` ∈ {`auto_water`, `auto_window`, `grow_lamp`}.
- Writer (dashboard): open in append mode and write one full line ending in `\n` per command.
- Reader (collector): remember a byte offset. Read only complete lines.
  Log and skip malformed or unknown lines. Apply valid commands in order and
  record each one as an event with `source: "user"`. Set `last_command_id`.
- The dashboard marks a command as "pending" until `last_command_id` in the
  snapshot reaches it.
- *(Call made by Claude.)* Which session receives commands: the dashboard picks
  a snapshot like the baseline does (a sidebar list of `output/sessions/*/latest.json`
  with `kind: "geralt"`, newest first; a path argument on the command line; or
  the demo). Commands go to `commands.jsonl` **next to the selected
  `latest.json`**. Controls are enabled only when the snapshot is
  `source_mode: "simulation"`, `status: "running"` and `published_at` is less
  than 10 s old. A restarted collector creates a new session folder (baseline
  behaviour) and starts with an empty command file, offset 0.
- The snapshot's `toggles` are the source of truth. The UI shows toggle
  state from the snapshot, not from widget state.

### 5.3 Interfaces between the teammates' parts (owned by core, stubbed by core)

Core commits these signatures as stubs with docstrings before opening the
issues, so all three issues integrate the same way.

```python
# geralt/sim/model.py (issue 1), driven by the collector loop (core) every tick
class PlantModel:
    def __init__(self, seed: int, sim_start: datetime): ...

    sim_time: datetime  # the simulated clock
    toggles: dict  # {"auto_water": bool, "auto_window": bool, "grow_lamp": bool}

    def apply(self, command: dict) -> list[dict]:
        """Apply one valid §5.2 command; return the contract events it caused (source "user")."""

    def tick(self, sim_dt_seconds: float) -> list[dict]:
        """Advance the clock; return new events (automation and random)."""

    def point(self) -> dict:
        """The current measurement, shaped like a §5.1 point."""

    def state(self) -> dict:
        """The §5.1 "state" object (mood, health, toxicity, alive, window_open, weather, pests)."""


# The collector owns everything else: session folder, raw.jsonl, latest.json (window of
# points and events, status, timestamps, last_command_id), reading commands.jsonl.


# geralt/sim/events.py (issue 1; the stub moves here from analysis/), called by the model
def roll_events(rng: random.Random, state: dict, sim_dt_seconds: float) -> list[dict]:
    """Return event dictionaries without mutating `state`.
    The model stamps `time` and `source` before publishing each event.
    Callers can supply `sim_time` in state to get timestamps directly.
    Each event may carry an "effect" dict that the plant model applies:
      weather_change  -> {"weather": "cloudy"}
      pests_appeared  -> {"pests": "spider_mite"}
      anomaly         -> {"metric": "air_temperature", "delta": -4.0, "duration_s": 600}
    """


# geralt/analysis/health.py (issue 2), called by the model every tick and by the page
def assess(conditions: dict) -> dict:
    """conditions = {"soil_moisture", "light", "air_temperature", "air_humidity",
                     "toxicity", "pests", "daytime": bool}
    Return {
      "mood_target": float,                 # 0..100; the model moves mood towards it
      "health_per_hour": float,             # > 0 recovers, < 0 declines (per simulated hour)
      "notices": [{"metric": str, "value": float | None, "ideal": str,
                   "severity": "ok" | "warn" | "bad", "text": str}]
    }  # e.g. {"metric": "soil_moisture", "value": 22.0, "ideal": "40-70 %",
       #       "severity": "bad", "text": "Soil is 22%; a ficus wants 40-70%. Water him."}"""


# geralt/analysis/stats.py (issue 2), called by the dashboard
def analyze(snapshot: dict) -> dict:
    """Return {
      "soil_forecast": {"slope_per_hour": float|None, "hours_to_thirsty": float|None,
                        "fitted": [float|None, ...]},          # aligned with points
      "event_effects": [{"kind": str, "count": int, "mood_before": float|None,
                         "mood_after": float|None, "recovery_minutes": float|None}],
      "anomalies": [{"time": str, "metric": str, "value": float, "z": float}],
      "correlations": {"metrics": [str, ...], "matrix": [[float|None, ...], ...]},
      "comfort_share": {"soil_moisture": float, "air_temperature": float,
                        "air_humidity": float, "light": float}   # 0..1
    }"""


# geralt/charts/figures.py (issue 3): every function is fig_*(snapshot, analysis=None) -> altair.TopLevelMixin,
# where `analysis` is exactly the dict returned by analyze().
```

### 5.4 Demo snapshot

`src/geralt/core/demo.json` is a valid v2 snapshot with `source_mode: "demo"`. It
covers one simulated day with: automatic watering, a cloudy afternoon, care
switched off, a pest, rising toxicity after fertiliser, falling health, and at
least one anomaly. Every teammate develops against it. It is produced by a
committed script, so it can be regenerated.

## 6. Mood, health and states

- **Mood** reacts quickly to current conditions. It drives the **image** and the **line**.
- **Health** accumulates slowly: it falls while conditions are bad and recovers
  while they are good. It drives **size and colour**. At 0, Geralt is dead
  (`alive: false`) until revived.
- **Toxicity** rises with each fertiliser dose and decays over time. Above 60,
  mood suffers.

Mood states (an image for each lives in `src/geralt/persona/assets/<state>.<png|jpg|webp|svg>`):

| State | Condition | Placeholder line style |
|---|---|---|
| `happy` | mood ≥ 85 | smug, satisfied |
| `fine` | 60 ≤ mood < 85 | "Hmm." |
| `grumpy` | 35 ≤ mood < 60 | irritated |
| `sad` | 15 ≤ mood < 35 | asks for help, dramatically |
| `dying` | mood < 15 and alive | farewell monologue |
| `dead` | `alive` is false | tombstone |

Visual degradation by health h (0..100), applied with CSS on the image:
scale = 0.85 + 0.15·h/100; grayscale = 0.5·(1 − h/100); when h < 30, a slight
droop (−2°). When dead: scale 0.85, grayscale 0.5, opacity 0.9, and an epitaph
caption. *(Softened 2026-12-07: the real mood photos already show the decay, and
the stronger effects made the dead photo too small and dark to read.)*

Comfort ranges (used by the model, analytics and charts; one shared constant):
soil 40–70 %, air temperature 18–27 °C, air humidity 40–80 %,
daytime light ≥ 5 000 lux.

## 7. Persona: lines

`src/geralt/persona/assets/lines.json`, about 100 original English lines with a Witcher
flavour (own wording, no quotes from the games or books):

```json
{
  "by_state":     {"happy": [...], "fine": [...], "grumpy": [...],
                   "sad": [...], "dying": [...], "dead": [...]},
  "by_situation": {"thirsty": [...], "cold": [...], "hot": [...], "dark": [...],
                   "toxic": [...], "pests": [...], "just_watered": [...],
                   "just_fertilized": [...], "medallion": [...], "revived": [...]}
}
```

Situations are detected from the snapshot. Thresholds: thirsty is soil < 25;
cold is air temperature < 18; hot is air temperature > 27; dark is daytime and
light < 2 000; toxic is toxicity > 60; pests is `state.pests` not null. Recent
events in the last 30 simulated minutes give `just_watered`,
`just_fertilized`, `medallion` (an `anomaly` event) and `revived`.

Selection rule: an active situation wins over the mood state. *(Call made by
Claude.)* When several are active, reactions to what the user just did come
first, then the most dangerous problem:
`revived` > `just_watered` > `just_fertilized` > `medallion` > `pests` >
`toxic` > `thirsty` > `cold` > `hot` > `dark` > mood state.
Dead overrides everything. The same line is never shown twice in a row, and
lines rotate every ~8 real seconds.

Fallbacks: a missing image falls back to any available image, then to an emoji.
A missing or invalid `lines.json` falls back to one built-in line per state.

## 8. Dashboard page `src/geralt/app/dashboard.py`

`uv run app` starts it, together with the collector once issue 1 exists.
Denys built the first version; from issue 3 on, Viktoria owns this file and
improves the layout (see §9).

```text
┌ Sidebar ───────────────┐ ┌ Main ─────────────────────────────────────────┐
│ Snapshot source        │ │ [ Geralt card: photo · state · line ]          │
│ Refresh / pause        │ │ [ Health bar · Toxicity bar · mood number ]    │
│ ── Care controls ──    │ │ [ Charts area (issue 3) ]                      │
│ auto-water   [on/off]  │ │ [ Analysis area (issue 2) ]                    │
│ auto-window  [on/off]  │ │ [ Witcher's journal: event table ]             │
│ grow lamp    [on/off]  │ └────────────────────────────────────────────────┘
│ 💧 Water now           │
│ 🧪 Swallow (fertilise) │
│ 🕷 Banish pests        │
│ ✨ Revive              │
│ ── Debug ──            │
│ override       [on/off]│
│ health         [0–100] │
└────────────────────────┘
```

- Controls are enabled for a live, fresh session snapshot (§5.2) and on the
  demo. *(Changed 2026-12-07 at Denys's request.)* On the demo the page is a
  **sandbox**: clicks are appended to `output/demo/commands.jsonl` in the §5.2
  format, and `geralt/core/sandbox.py` applies them to a copy of the demo
  snapshot (toggle flips, water raises soil and mood, Swallow adds toxicity,
  pests are banished, a dead Geralt is revived), each logged as a `user` event.
  "Reset the demo" deletes that file. This toy reaction is not the issue 1 model.
- **Medallion.** A wolf medallion ringed with runes sits above the card
  (`geralt/persona/medallion.py`). It is still when all is well, hums for one
  problem (pests, toxic, thirsty, cold, hot, dark) and trembles for an anomaly,
  two or more problems, or when Geralt is dying or dead. A caption names the
  reasons. Motion stops under `prefers-reduced-motion`.
- Sign names decorate the controls: Aard (auto-window), Igni (grow lamp),
  Yrden (banish pests), Quen (revive); section headers carry runes.
- Debug lives in one place, the sidebar: an "Override Geralt" toggle and one
  Health slider. When on, it sets mood and health together for the card only, so
  every picture (happy to dead) can be shown. It writes no commands.
  *(Changed 2026-12-07: the separate demo slider and mood slider were merged
  into this one control.)*
- Charts and analysis areas call issue 2/3 functions when they exist. If a
  function is missing or raises an error, that area shows a neutral note and the
  rest of the page still works.
- It refreshes with an `st.fragment` timer, like the baseline. A failed read
  keeps the last good snapshot with a warning.

## 9. Work split

*(Revised 2026-12-07. Changes from the first version: the collector loop moved
from issue 1 to core; random events moved from issue 2 to issue 1; health rules
and notices moved from issue 1 to issue 2; dashboard integration moved from core
to issue 3.)*

### Core: Denys + Claude

Done:
1. `geralt/core/contract.py`, `commands.py`: the v2 contract, validation, the
   command channel and its reader.
2. `geralt/core/demo.json`, `make_demo.py`: the demo day; `sandbox.py`: care
   controls that work on the demo.
3. `geralt/persona/`: moods, lines, images, the card, the rune medallion.
4. `geralt/app/dashboard.py`: the first version of the page (card, controls,
   debug, journal, empty areas for charts and analysis).
5. Pytest tests in `src/tests/<area>/`.

Still to do:
6. `geralt/sim/__main__.py`, the collector loop, like the baseline lab: a new
   session folder per run, the simulated clock (`time_scale`), reading new
   commands with an offset, calling the model, archiving every tick to
   `raw.jsonl`, writing a bounded `latest.json` atomically, setting
   `last_command_id`, `status` and timestamps. Until issue 1 lands it drives a
   stub model, so the page runs live from day one.
7. Stubs and docstrings for every §5.3 interface, then the text of the three issues.
8. Reviewing pull requests; changes to `core/` (for example new comfort ranges
   from issue 2) go through Denys.

### Issue 1: the simulator (Valerii)
`geralt/sim/model.py`, the `PlantModel` from §5.3: the room's physics over the
simulated clock. Daily light cycle (sun plus the grow lamp), soil drying faster
when warm, air temperature and humidity, the window (open when auto-window is
on and the air is stuffy or hot). It applies every §5.2 command and runs the
automations when their toggles are on (auto-water below 25 %, auto-window,
grow lamp in the daytime). Each tick it asks `health.assess()` (issue 2) for
`mood_target` and `health_per_hour`, moves mood and health with them, and
handles death at health 0 and revive. `geralt/sim/events.py`:
`roll_events()` for weather changes, pests and anomalies (a cold draft).
Targets: mood reacts within about 10–20 real seconds. With all care off, death
comes in about 3–5 real minutes at the default `time_scale`. Runs are
reproducible with a seed. Until issue 2 lands, a simple built-in comfort check
stands in for `assess()`.

### Issue 2: health and statistics (Michał)
- A short research on *Ficus benjamina*: ideal soil moisture, light,
  temperature and humidity, and what harms it (drought, cold drafts, low light,
  over-fertilising, pests). Sources listed in the module docstring. Proposed
  comfort ranges go into `contract.COMFORT` through a pull request.
- `geralt/analysis/health.py`: `assess(conditions)` from §5.3. It turns the
  current conditions into `mood_target`, `health_per_hour` and plain-language
  notices that explain why Geralt feels as he does.
- `geralt/analysis/stats.py`: `analyze(snapshot)` from §5.3, pure functions
  with tests: soil-moisture forecast (linear fit, hours until 25 %), event
  effects (mean before and after, per event kind), anomalies (z-score),
  correlation matrix, and the share of time inside the comfort ranges.

### Issue 3: charts and the dashboard (Viktoria)
- `geralt/charts/figures.py`: independent
  `fig_*(snapshot, analysis=None) -> altair.TopLevelMixin` functions,
  each developed against the demo snapshot. She picks the charts that tell the
  story best. Ideas: mood and health timeline with state colours and event
  markers; temperature × humidity comfort map; daily light with night shading;
  soil moisture with the forecast line; event-effect bars; correlation heatmap.
  Adds `altair` and `pandas` as dependencies.
- `geralt/app/dashboard.py`: she owns the page from now on. She puts in the
  charts, Michał's notices (`assess()` on the latest point) and statistics
  (`analyze()`), and improves the layout and UI. She keeps the existing
  behaviour working: the card, care controls, debug, the demo sandbox, and the
  rule that a failing chart or analysis never takes the page down. Persona
  code stays in `geralt/persona/`; she calls it rather than copying it.
  The page tests in `src/tests/app/` move with the file.

To avoid editing conflicts, only the owner of a file changes it; anyone else
asks or opens a pull request for the owner to review.

## 10. Left to the builder
- The exact physics equations and constants (issue 1), within the targets above.
- The probabilities of random events (issue 1).
- The exact health rules and notice wording (issue 2), based on the research.
- Chart choice and styling, and the page layout (issue 3), as long as the comfort
  ranges and state colours come from the shared constants.
- The exact line format of `raw.jsonl` (core), as long as every tick is archived.
