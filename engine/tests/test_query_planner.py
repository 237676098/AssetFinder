from assetfinder.search.query_planner import plan_query


def test_ground_and_wall_query_is_expanded():
    plan = plan_query("能放到地上和贴到墙上的东西")
    assert plan.placements == ("floor", "wall")
    text = " ".join(plan.expansions)
    assert "放在地上" in text or "挂在墙上" in text
    # 关键词来自拼音/字符 n-gram 归一化，而不是手写对象词表。
    assert "qiang" in plan.keyword_terms
    assert "海报" not in text


def test_object_terms_are_generated_by_pinyin():
    assert "niao" in plan_query("小鸟").keyword_terms
    assert "xueren" in plan_query("雪人").keyword_terms
    assert "naozhong" in plan_query("闹钟").keyword_terms


def test_ui_and_color_terms_are_recognized():
    plan = plan_query("蓝色的按钮")
    assert "ui" in plan.placements
    assert "蓝色" in plan.colors
    assert "按钮" in plan.categories
    assert plan.keyword_terms[0] == "蓝色的按钮"
