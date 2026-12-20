"""Tests for the interactive Altair dashboard charts."""

import json
import re
from copy import deepcopy

import altair as alt

from geralt.analysis.stats import analyze
from geralt.charts import figures
from geralt.core.contract import read_geralt_snapshot
from geralt.core.make_demo import DEMO_PATH


def test_all_charts_render_demo_data():
    snapshot = read_geralt_snapshot(DEMO_PATH)
    analysis = analyze(snapshot)

    assert len(figures.CHARTS) == 7

    for name in figures.CHARTS:
        function = getattr(figures, name)
        figure = function(snapshot, analysis)

        assert isinstance(figure, alt.TopLevelMixin), name
        assert figure.to_dict(), name


def test_charts_handle_missing_analysis():
    snapshot = read_geralt_snapshot(DEMO_PATH)

    for name in figures.CHARTS:
        figure = getattr(figures, name)(snapshot)

        assert isinstance(figure, alt.TopLevelMixin), name
        assert figure.to_dict(), name


def test_charts_handle_empty_readings(make_snapshot):
    snapshot = make_snapshot(points=[], events=[])

    for name in figures.CHARTS:
        figure = getattr(figures, name)(snapshot)

        assert isinstance(figure, alt.TopLevelMixin), name
        assert figure.to_dict(), name


def test_charts_do_not_modify_snapshot():
    snapshot = read_geralt_snapshot(DEMO_PATH)
    analysis = analyze(snapshot)

    original_snapshot = deepcopy(snapshot)
    original_analysis = deepcopy(analysis)

    for name in figures.CHARTS:
        getattr(figures, name)(snapshot, analysis)

    assert snapshot == original_snapshot
    assert analysis == original_analysis


def _spec_without_data(chart) -> str:
    """Return the chart specification without changing datasets."""
    spec = chart.to_dict()
    spec.pop("datasets", None)

    return re.sub(
        r"data-[0-9a-f]+",
        "data",
        json.dumps(spec, sort_keys=True),
    )


def test_chart_specs_do_not_change_when_data_grows():
    """Chart specifications must remain stable during live updates."""
    snapshot = read_geralt_snapshot(DEMO_PATH)

    shorter = deepcopy(snapshot)
    shorter["points"] = shorter["points"][:-30]

    for name in figures.CHARTS:
        function = getattr(figures, name)

        before = _spec_without_data(function(shorter, analyze(shorter)))

        after = _spec_without_data(function(snapshot, analyze(snapshot)))

        assert before == after, name
