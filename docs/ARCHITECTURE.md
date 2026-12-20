# Architecture: Geralt of Rivia, the Ficus

How the project is put together today (2026-12-07). The design and its reasons are in
[the spec](superpowers/specs/2026-12-06-geralt-design.md); this file describes what the
code does now and where each teammate plugs in.

## Two processes, four files

`uv run app` starts two processes. They never import each other's state: they talk
only through files in one session folder.

```text
 ┌──────────── collector: python -m geralt.sim  (sim/collector.py) ───────────┐
 │ every real second (one tick = time_scale = 120 simulated seconds):         │
 │   1. read new lines of commands.jsonl (byte offset; a half line waits)     │
 │   2. model.apply(command) for each one                     sim/model.py    │
 │   3. model.tick(120 s)  ──▶ events.roll_events()           sim/events.py   │
 │                         ──▶ health.assess(conditions)      analysis/health │
 │   4. validate the document (contract v2), then                             │
 │      append the tick to raw.jsonl, replace latest.json atomically          │
 └───────────────────────────────┬───────────────────────────────▲───────────┘
                                 │ reads latest.json (every 1-5 s)│ appends commands
 ┌──────────── dashboard: streamlit run app/dashboard.py ─────────┴───────────┐
 │ contract.read_geralt_snapshot  → persona (mood, picture, line, medallion)  │
 │                                → analysis.stats.analyze → charts.figures   │
 │ care controls → commands.jsonl next to latest.json                         │
 └────────────────────────────────────────────────────────────────────────────┘
```

Session folder `output/sessions/<UTC stamp>_<8 hex>/` (git ignores `output/`):

| File | Written by | What it is |
|------|------------|------------|
| `latest.json` | collector | The bounded snapshot the page reads: last 720 points, last 200 events, `state`, `toggles`, `status`, `last_command_id`. Replaced through a `.tmp` file. |
| `raw.jsonl` | collector | Every tick, append-only: the archive. |
| `commands.jsonl` | dashboard | One command per line (`water_now`, `fertilize`, `banish_pests`, `revive`, `set_toggle`). |
| `session.json` | collector | Run metadata: seed, time scale, ticks, final status. |

`status` is `running` while the collector works, then `completed`, `interrupted`
(Ctrl+C) or `failed` (a bug; the last valid `latest.json` stays). The page treats a
`running` session that has not published for 30 s as dead.

## Packages and owners

```text
src/geralt/
  core/       contract.py   the v2 snapshot: constants, validation, reading      Denys
              commands.py   the command channel: append, read with offset, gate  Denys
              sandbox.py    the demo's care controls (effects on a copy)         Denys
              demo.json     a recorded demo day                                  Denys
  persona/    mood.py, card.py, medallion.py, runes.py, assets/                  Denys
  sim/        collector.py, __main__.py   the loop and the session files         Denys
              model.py      PlantModel: room physics and care                    Valerii
              events.py     roll_events: weather, pests and drafts               Valerii
  analysis/   health.py     assess: mood target, health rate and notices         Michał
              stats.py      analyze: snapshot statistics                         Michał
  charts/     figures.py    fig_* functions (none yet)                           Viktoria
  app/        dashboard.py  the Streamlit page                                   Viktoria
              findings.py   the wording of the Analysis section                  Viktoria
src/tests/<area>/           tests mirror the packages
src/scripts/dev-utils.py    the only two commands: uv run test, uv run app
```

Only the owner edits a file; everyone else opens a pull request for the owner.

## The seams (spec §5.3)

| Interface | Called by |
|-----------|-----------|
| `PlantModel(seed, sim_start)` with `apply`, `tick`, `point`, `state`, `sim_time`, `toggles` | collector, every tick |
| `events.roll_events(rng, state, sim_dt_seconds) -> list[event]` | the model, which stamps events with simulated time before publishing |
| `health.assess(conditions) -> {mood_target, health_per_hour, notices}` | the model every tick |
| `stats.analyze(snapshot) -> dict` | the page |
| `figures.fig_*(snapshot, analysis) -> altair.TopLevelMixin`, listed in `figures.CHARTS` | the page |

A bug in teammate code must not stop the others' work:

- If `roll_events` or `assess` raises, or `assess` returns a non-finite number, the model
  logs it and uses no events or the fallback. The live session keeps running.
- If a chart or `analyze` raises, the page shows a warning in place of that part.
- If the model produces an invalid point, the collector stops with `failed` before it
  writes the point. The page keeps the last valid snapshot.

## The page

- **Source.** The sidebar picks the newest live session, else the demo. Sessions are
  listed as "Live" or "Stopped" with their local start time. Any `latest.json` can be
  opened through Custom path.
- **Refresh.** The page refreshes inside a fragment every 1, 2 or 5 s, and can pause.
- **Geralt's card.**
  - Mood picks one of six photos: happy, fine, grumpy, sad, dying or dead.
  - Health is the only bar. It also sets the photo's size and grey level.
  - Toxicity appears as a warning only above 40, where it starts to do harm.
  - A Witcher-flavoured line comes from `persona/assets/lines.json` and rotates every 8 s
    or when the situation changes.
  - The rune medallion is calm, humming or trembling.
- **Care controls.**
  - On a live session: native switches for automation and buttons for actions.
  - Controls are enabled only while the session is `running` and fresh.
  - "Waiting for the collector…" shows until `last_command_id` matches the last click.
- **Analysis.** A water forecast, the time spent in each comfort range, how mood changed
  around events, and unusual air readings if there are any. The full `analyze` result,
  with correlations and the soil fit, is under "Raw data".
- **Demo.** Clicks go to `output/demo/commands.jsonl`, and `sandbox.apply_commands`
  shows their effect on a copy of the demo day. "Reset the demo" clears them.
- **Debug.** A sidebar switch with one slider overrides mood and health on the card
  only. It writes no commands.

## Windows details that matter

- **Replacing `latest.json`.** Windows refuses to replace a file another process is
  reading, so `write_snapshot` retries for about a second. If the file is still busy, it
  skips that tick's publish.
- **Stopping the collector.** `uv run app` starts the collector in its own process group
  and stops it with CTRL_BREAK, which the collector handles like Ctrl+C. It writes the
  final status and is killed only if it hangs for 10 s. `terminate()` would be a hard
  kill that leaves the session `running`.
- **Restarts.** Streamlit does not reload imported modules. After editing anything
  outside `dashboard.py`, restart `uv run app`.
