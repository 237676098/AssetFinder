from assetfinder.search.query_planner import plan_query


def test_ground_and_wall_query_is_expanded():
    plan = plan_query("能放到地上和贴到墙上的东西")
    assert plan.placements == ("floor", "wall")
    assert any("放在地上" in item or "挂在墙上" in item for item in plan.expansions)
    assert "落地" in " ".join(plan.expansions)


def test_ui_and_color_terms_are_recognized():
    plan = plan_query("蓝色的按钮")
    assert "ui" in plan.placements
    assert "蓝色" in plan.colors
    assert "按钮" in plan.categories
    assert plan.keyword_terms[0] == "蓝色的按钮"
