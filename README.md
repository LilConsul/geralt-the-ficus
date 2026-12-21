# Geralt of Rivia, the Ficus

A simulated houseplant with a Streamlit dashboard. A collector process simulates
Geralt's environment (soil moisture, light, air temperature and humidity) and his
mood, health and toxicity. The dashboard shows how he feels, why, and lets you
switch his care on and off.

How it fits together (processes, session files, owners, the seams between the
team's parts): **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

## Setup

Install [uv](https://docs.astral.sh/uv/), then from the project folder:

```bash
uv sync
```

## The two commands

```bash
uv run app    # collector + dashboard on http://127.0.0.1:8501 (Ctrl+C stops both)
uv run test   # all pytest tests, in parallel (extra args pass through)
```

## Live and demo

`uv run app` starts a new live session (`output/sessions/<id>/`) and the dashboard
opens it: Geralt is simulated in real time (1 s = 2 simulated minutes), and the care
controls send commands to the simulator. With everything switched off he dies in
about five minutes; **Quen · Revive** brings him back.

For a fixed story without the simulator, pick **Demo** in the sidebar. The care controls work
there: each click is written to `output/demo/commands.jsonl` (the same format the
collector will read) and its effect shows at once. **Reset the demo** forgets
the clicks. To see every mood picture, turn on **Debug → Override Geralt** in the
sidebar and move the Health slider. The wolf medallion trembles when something is wrong.

## Layout

```text
src/geralt/
  core/       data contract and commands between the processes   Denys
  persona/    Geralt's moods, lines, images, medallion           Denys
  sim/        collector loop (Denys); model and random events    Valerii
  analysis/   health rules, notices and statistics               Michał
  charts/     Altair figures                                     Viktoria
  app/        Streamlit dashboard (first version by Denys)       Viktoria
src/tests/<area>/  tests, same layout as src/geralt/
src/scripts/       the two commands (test, app)
```

Design: [docs/superpowers/specs/2026-12-06-geralt-design.md](docs/superpowers/specs/2026-12-06-geralt-design.md) ·
Project summary: [docs/PROJECT_SUMMARY.md](docs/PROJECT_SUMMARY.md) · Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
