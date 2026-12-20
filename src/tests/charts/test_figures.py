from copy import deepcopy

import plotly.graph_objects as go

from geralt.analysis.stats import analyze
from geralt.charts import figures
from geralt.core.contract import read_geralt_snapshot
from geralt.core.make_demo import DEMO_PATH


def test_all_seven_charts_are_registered():
    assert len(figures.CHARTS) == 7
    assert len(set(figures.CHARTS)) == 7


def test_all_charts_render_demo_data():
    snapshot = read_geralt_snapshot(DEMO_PATH)
    analysis = analyze(snapshot)

    for name in figures.CHARTS:
        function = getattr(figures, name)
        figure = function(snapshot, analysis)

        assert isinstance(figure, go.Figure), name
        assert len(figure.data) > 0, name


def test_charts_handle_missing_analysis():
    snapshot = read_geralt_snapshot(DEMO_PATH)

    for name in figures.CHARTS:
        figure = getattr(figures, name)(snapshot)

        assert isinstance(figure, go.Figure), name


def test_charts_handle_empty_readings(make_snapshot):
    snapshot = make_snapshot(points=[], events=[])

    for name in figures.CHARTS:
        figure = getattr(figures, name)(snapshot)

        assert isinstance(figure, go.Figure), name


def test_charts_do_not_modify_snapshot():
    snapshot = read_geralt_snapshot(DEMO_PATH)
    analysis = analyze(snapshot)

    original_snapshot = deepcopy(snapshot)
    original_analysis = deepcopy(analysis)

    for name in figures.CHARTS:
        getattr(figures, name)(snapshot, analysis)

    assert snapshot == original_snapshot
    assert analysis == original_analysis
