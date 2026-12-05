from assetfinder.search.facet_lexicon import lexical_facets, placement_zh


def test_furniture_wins_over_background_directory():
    facets = lexical_facets(
        "zhuozi-6", "D:/library/Lesson6/BG/zhuozi-6.png"
    )
    assert facets.category == ("家具",)
    assert facets.placement == ("floor",)


def test_character_has_no_placement():
    facets = lexical_facets("L9REN", "D:/library/L9/L9REN.json")
    assert facets.category == ("角色",)
    assert facets.placement == ()


def test_icons_and_ui_terms():
    facets = lexical_facets("icon9", "D:/library/icon/icon9.json")
    assert facets.category == ("UI图标",)
    assert facets.placement == ("ui",)


def test_placement_chinese_aliases():
    assert "落地" in placement_zh(("floor",))
    assert "墙面" in placement_zh(("wall",))
