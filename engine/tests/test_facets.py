from assetfinder.search.facets import (
    FACET_VERSION,
    classify_facets,
    facet_boost,
    select_labels,
)
from assetfinder.search.query_planner import plan_query


def test_select_labels_prefers_closest_vector():
    labels, scores = select_labels(
        [1.0, 0.0],
        {"floor": [1.0, 0.0], "wall": [0.0, 1.0]},
    )
    assert labels == ["floor"]
    assert scores["floor"] > scores["wall"]


def test_classify_facets_records_version_and_groups():
    facets = classify_facets(
        [1.0, 0.0],
        {
            "placement": {"floor": [1.0, 0.0], "wall": [0.0, 1.0]},
            "category": {"家具": [1.0, 0.0]},
        },
    )
    assert facets["version"] == FACET_VERSION
    assert facets["placement"] == ["floor"]
    assert facets["category"] == ["家具"]


def test_facet_boost_matches_plan():
    plan = plan_query("地上的家具")
    meta = {"facets": {"placement": ["floor"], "category": ["家具"]}}
    assert facet_boost(meta, plan) >= 0.05
