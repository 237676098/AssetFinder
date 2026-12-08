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

OBJECT_SYNONYMS = {
    "小鸟": ("niao", "bird"),
    "鸟": ("niao", "bird"),
    "闹钟": ("naozhong", "clock", "alarm"),
    "雪人": ("xueren", "snowman"),
    "冰箱": ("bingxiang", "fridge"),
    "桌子": ("zhuozi", "table", "desk"),
    "椅子": ("yizi", "chair"),
    "地毯": ("dici", "carpet", "rug"),
    "按钮": ("btn", "anniu", "button"),
    "图标": ("icon", "tubiao"),
    "背景": ("bg", "background", "beijing"),
    "海报": ("haibao", "poster", "qiang"),
    "灯": ("deng", "lamp", "light"),
    "蘑菇": ("fun2", "mushroom"),
    "沙发": ("shafa", "sofa"),
    "风扇": ("fengshan", "fan"),
    "窗户": ("chuang", "window"),
    "门": ("door", "men"),
    "树": ("shu", "tree"),
    "山": ("shan", "mountain"),
    "云": ("yun", "cloud"),
    "花": ("hua", "flower"),
    "箱子": ("xiang", "box", "gouwukuang"),
    "厨房": ("chufang", "kitchen"),
    "家电": ("jiadian", "appliance"),
}

COLOR_TERMS = (
    "红色", "蓝色", "绿色", "黄色", "粉色", "紫色", "黑色", "白色", "金色", "银色", "透明",
    "red", "blue", "green", "yellow", "pink", "purple", "black", "white", "gold",
)

WALL_OBJECT_TERMS = (
    "海报", "haibao", "poster", "挂画", "guahua", "相框", "xiangkuang",
    "挂钟", "guazhong", "墙贴", "qiangtie", "装饰画", "zhuangshihua",
    "壁灯", "bideng", "置物架", "zhiwujia", "挂钩", "guagou", "窗帘", "chuanglian",
)


@dataclass(frozen=True)
class QueryPlan:
    original: str
    expansions: tuple[str, ...]
    placements: tuple[str, ...]
    categories: tuple[str, ...]
    colors: tuple[str, ...]
    synonyms: tuple[str, ...]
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
    synonyms = tuple(
        dict.fromkeys(
            synonym
            for term, values in OBJECT_SYNONYMS.items()
            if term in lowered
            for synonym in values
        )
    )

    expansions: list[str] = []
    if "floor" in placements and "wall" in placements:
        expansions.append("可以放在地上或者挂在墙上的东西")
        expansions.append("落地家具 摆件 墙面挂饰 海报")
    elif "floor" in placements:
        expansions.append("放在地面上的东西")
        expansions.append("落地家具 摆件 道具")
    elif "wall" in placements:
        expansions.append("贴在墙上的装饰")
        expansions.append("墙面挂饰 海报 挂画 相框 挂钟 置物架")
        expansions.extend(WALL_OBJECT_TERMS)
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
    location_terms = tuple(
        term
        for key in placements
        for term in LOCATION_TERMS[key]
        if not term.isascii()
    )
    wall_terms = WALL_OBJECT_TERMS if "wall" in placements else ()
    keyword_terms = tuple(
        dict.fromkeys(
            (original, *deduped, *synonyms, *location_terms, *wall_terms)
        )
    )[:28]
    return QueryPlan(
        original=original,
        expansions=deduped[:8],
        placements=placements,
        categories=categories,
        colors=colors,
        synonyms=synonyms,
        keyword_terms=keyword_terms,
    )
