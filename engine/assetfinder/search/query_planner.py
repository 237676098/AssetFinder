from dataclasses import dataclass

LOCATION_TERMS = {
    "floor": ("地上", "地面", "落地", "摆在地上", "floor", "ground"),
    "wall": ("墙上", "贴墙", "挂墙", "墙面", "壁挂", "wall-mounted", "wall"),
    "hanging": ("悬挂", "吊挂", "挂饰", "hanging"),
    "ui": ("按钮", "图标", "界面", "弹窗", "提示", "ui", "icon", "button"),
    "background": ("背景", "底图", "场景", "background", "bg"),
}

CATEGORY_TERMS = (
    "家具", "道具", "装饰", "摆件", "挂饰", "角色", "特效", "动画", "图标", "按钮", "背景", "场景"
)

COLOR_TERMS = (
    "红色", "蓝色", "绿色", "黄色", "粉色", "紫色", "黑色", "白色", "金色", "银色", "透明",
    "red", "blue", "green", "yellow", "pink", "purple", "black", "white", "gold",
)


@dataclass(frozen=True)
class QueryPlan:
    original: str
    expansions: tuple[str, ...]
    placements: tuple[str, ...]
    categories: tuple[str, ...]
    colors: tuple[str, ...]
    keyword_terms: tuple[str, ...]


def plan_query(query: str) -> QueryPlan:
    original = query.strip()
    lowered = original.lower()

    placements = tuple(
        key
        for key, terms in LOCATION_TERMS.items()
        if any(term in lowered for term in terms)
    )
    categories = tuple(term for term in CATEGORY_TERMS if term in lowered)
    colors = tuple(term for term in COLOR_TERMS if term in lowered)

    expansions: list[str] = []
    if "floor" in placements and "wall" in placements:
        expansions.append("可以放在地上或者挂在墙上的东西")
        expansions.append("落地家具 摆件 墙面挂饰 海报")
    elif "floor" in placements:
        expansions.append("放在地面上的东西")
        expansions.append("落地家具 摆件 道具")
    elif "wall" in placements:
        expansions.append("贴在墙上的装饰")
        expansions.append("墙面挂饰 海报 壁挂")
    if "hanging" in placements:
        expansions.append("悬挂装饰 吊挂物件")
    if "ui" in placements:
        expansions.append("界面按钮 图标 弹窗")
    if "background" in placements:
        expansions.append("背景 场景 底图")
    for category in categories:
        expansions.append(f"{category} 素材 道具")
    for color in colors:
        expansions.append(f"{color} 的素材")

    deduped = tuple(dict.fromkeys(item for item in expansions if item and item != original))
    keyword_terms = tuple(dict.fromkeys((original, *deduped)))[:8]
    return QueryPlan(
        original=original,
        expansions=deduped[:8],
        placements=placements,
        categories=categories,
        colors=colors,
        keyword_terms=keyword_terms,
    )
