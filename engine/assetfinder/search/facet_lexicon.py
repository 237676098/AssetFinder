import re
from dataclasses import dataclass
from pathlib import Path

PLACEMENT_ZH = {
    "floor": ("地面", "落地"),
    "wall": ("墙面", "贴墙", "挂墙"),
    "hanging": ("悬挂", "吊挂"),
    "ceiling": ("天花板",),
    "ui": ("按钮", "图标", "界面"),
    "background": ("背景", "场景"),
}

UI_MARKERS = ("icon", "btn", "button", "ui", "弹窗", "按钮", "图标")
CHARACTER_MARKERS = ("boy", "girl", "man", "woman", "hero", "role", "char", "ren")
BACKGROUND_MARKERS = ("background", "bg", "scene", "背景")
EFFECT_MARKERS = ("ef_", "effect", "fx", "smoke", "fire", "lightning", "flash", "特效")
FURNITURE_MARKERS = ("zhuozi", "yizi", "table", "chair", "desk", "sofa", "bingxiang", "fridge", "dici", "ditan", "carpet")
HANGING_MARKERS = ("deng", "lamp", "chandelier", "hanging", "吊灯", "挂灯")
WALL_MARKERS = ("qiang", "wall", "poster", "haibao", "海报", "挂画")


@dataclass(frozen=True)
class LexicalFacets:
    placement: tuple[str, ...] = ()
    category: tuple[str, ...] = ()
    matched: str | None = None


def _tokens(name: str, path: str, animations: tuple[str, ...]) -> str:
    parts = [name, path, *animations]
    return " ".join(parts).lower()


def lexical_facets(
    display_name: str,
    primary_path: str | Path,
    animations: tuple[str, ...] = (),
) -> LexicalFacets:
    text = _tokens(display_name, str(primary_path), animations)
    if any(marker in text for marker in UI_MARKERS):
        return LexicalFacets(placement=("ui",), category=("UI图标",), matched="ui")
    if any(marker in text for marker in CHARACTER_MARKERS):
        return LexicalFacets(category=("角色",), matched="character")
    if any(marker in text for marker in FURNITURE_MARKERS):
        return LexicalFacets(placement=("floor",), category=("家具",), matched="furniture")
    if any(marker in text for marker in HANGING_MARKERS):
        return LexicalFacets(placement=("hanging",), category=("道具",), matched="hanging")
    if any(marker in text for marker in WALL_MARKERS):
        return LexicalFacets(placement=("wall",), category=("装饰",), matched="wall")
    if any(marker in text for marker in EFFECT_MARKERS):
        return LexicalFacets(category=("特效",), matched="effect")
    if any(marker in text for marker in BACKGROUND_MARKERS):
        return LexicalFacets(placement=("background",), category=("背景",), matched="background")
    return LexicalFacets()


def placement_zh(placements: tuple[str, ...] | list[str]) -> list[str]:
    terms: list[str] = []
    for placement in placements:
        terms.extend(PLACEMENT_ZH.get(placement, ()))
    return list(dict.fromkeys(terms))
