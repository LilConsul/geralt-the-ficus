# Geralt of Rivia, the Ficus — project summary

Team: Denys Shevchenko, Valerii Matviiv, Michał Rawski, Viktoria Melnyk

## The idea

The baseline application had a sensor producer and a Streamlit consumer with one
plot. We turn the abstract room sensors into a single character: **Geralt**, a real
ficus from a team member's flat, named after Geralt of Rivia.

A simulator produces Geralt's environment: soil moisture, light, air temperature
and air humidity. It also models his **mood**, **health** and fertiliser
**toxicity**. The dashboard shows how he is doing:

- **Geralt's card.** His photo changes with his mood: happy, fine, grumpy,
  sad, dying, dead. As his health falls, the photo shrinks and loses its
  colour. About 100 pre-written lines with a Witcher flavour react to what is
  happening, for example "thirsty", "cold", "just watered" or "the medallion is
  humming" for an anomaly.
- **Care controls.** Auto-watering, auto-ventilation and a grow lamp can be
  switched on and off. Buttons let us water him now, give him fertiliser (the
  "Swallow" potion: more mood, but toxicity builds up), banish pests and revive him.
- **Charts and analysis** explain *why* Geralt feels the way he does.

The demo story: everything works → we switch care off → the charts degrade and
Geralt complains → he slowly dies → we revive him.

## Architecture

We keep the two-process design from the lab: the producer and the consumer
synchronise only through files. We add one channel in the other direction.

```text
collector (plant model + random events) ──► latest.json ──► Streamlit dashboard
          ▲                                                       │
          └──────────────── commands.jsonl ◄──────────────────────┘
```

The dashboard never runs the simulation. Its buttons append commands to
`commands.jsonl`, and the collector applies them on its next step. Simulated time
runs faster than real time, so a simulated day takes about 12 real minutes.

No AI runs during operation. Geralt's images and lines are generated once and stored
with the project.

## Visualisations

- Mood and health timeline, with the background coloured by state and markers
  for events (watering, fertiliser, window, pests).
- Comfort map: a temperature × humidity scatter with the comfort zone. Geralt's
  current position leaves a fading trail.
- Needs radar: water, light, air, temperature and nutrients, compared with the ideal.
- Daily light curve with night shading.
- Soil moisture with a forecast of when he will be thirsty.
- Event-effect bars and a correlation heatmap.
- "Witcher's journal": a table of events and detected anomalies.

## Statistical analysis

- **Forecast:** a linear fit of soil drying, giving "hours until thirsty".
- **Event effect:** mean mood or health before and after each kind of event,
  and the time to recover.
- **Anomaly detection:** z-score outliers, shown as "the medallion is humming".
- **Correlations** between all metrics.
- **Comfort share:** the percentage of time each parameter stays inside its
  comfort range.

## Task distribution

| Member | Responsibility |
|---|---|
| **Denys** | Core: data contract between processes, the collector loop and command channel, Geralt's persona (images, lines, mood → visuals), first version of the dashboard and care controls |
| **Valerii** | Simulator: the room's physics and day/night cycle, applying commands, automations, random events (weather, pests, drafts) |
| **Michał** | Health and statistics: research on ficus needs, health rules with plain-language notices, forecast, event effects, anomalies, correlations, comfort share |
| **Viktoria** | Charts and the dashboard: Altair figures, putting charts, notices and statistics into the page, layout and UI improvements |

Every member works against a shared demo snapshot. This way nobody waits for
anybody else, and an unfinished part does not break the rest of the application.
