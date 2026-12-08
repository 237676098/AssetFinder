from typing import Mapping, Sequence

from .query_planner import QueryPlan

FACET_VERSION = "clip-facets-v2"

PLACEMENT_ZH = {
    "floor": ("地面", "落地"),
    "wall": ("墙面", "贴墙", "挂墙"),
    "hanging": ("悬挂", "吊挂"),
    "ceiling": ("天花板",),
    "ui": ("按钮", "图标", "界面"),
    "background": ("背景", "场景"),
}

FACET_PROMPTS: dict[str, dict[str, tuple[str, ...]]] = {
    "placement": {
        "floor": ("放在地面上的家具或道具", "落地摆放的物品"),
        "wall": ("贴在墙上的海报或装饰", "挂在墙上的画"),
        "ceiling": ("悬挂在天花板上的物品",),
        "hanging": ("悬挂着的装饰物",),
        "ui": ("界面里的按钮或图标",),
        "background": ("游戏场景的背景图",),
    },
    "category": {
        "家具": ("一件家具",),
        "道具": ("游戏里的道具",),
        "装饰": ("装饰摆件",),
        "角色": ("一个卡通角色",),
        "特效": ("发光或爆炸的特效",),
        "UI图标": ("手机界面图标",),
        "背景": ("场景背景",),
    },
    "color": {
        "红色": ("红色的东西",),
        "蓝色": ("蓝色的东西",),
        "绿色": ("绿色的东西",),
        "黄色": ("黄色的东西",),
        "粉色": ("粉色的东西",),
        "紫色": ("紫色的东西",),
        "黑色": ("黑色的东西",),
        "白色": ("白色的东西",),
        "金色": ("金色的东西",),
        "透明": ("透明的发光效果",),
    },
    "style": {
        "卡通": ("卡通风格",),
        "写实": ("写实风格",),
        "低多边形": ("低多边形风格",),
        "扁平": ("扁平化风格",),
    },
}

MIN_SCORE = 0.22
MARGIN = 0.015
TOP_K = 2

PLACEMENT_BOOST = 0.05
CATEGORY_BOOST = 0.02
COLOR_BOOST = 0.02


def prompt_texts() -> dict[str, dict[str, tuple[str, ...]]]:
    return FACET_PROMPTS


def select_labels(
    image_vector: Sequence[float],
    label_vectors: Mapping[str, Sequence[float]],
) -> tuple[list[str], dict[str, float]]:
    scores = {
        label: sum(a * b for a, b in zip(image_vector, vector))
        for label, vector in label_vectors.items()
    }
    if not scores:
        return [], {}
    ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    best_label, best = ordered[0]
    if best < MIN_SCORE:
        return [], scores
    if len(ordered) > 1 and best - ordered[1][1] < MARGIN:
        return [], scores
    return [best_label][:TOP_K], scores


def classify_facets(
    image_vector: Sequence[float],
    vectors: Mapping[str, Mapping[str, Sequence[float]]],
) -> dict:
    """只用图像向量做零样本分类，不使用文件名/路径词法先验。"""
    facets: dict = {"version": FACET_VERSION}
    for group, label_vectors in vectors.items():
        labels, scores = select_labels(image_vector, label_vectors)
        if labels:
            facets[group] = labels
            facets[f"{group}_scores"] = {
                label: round(score, 4) for label, score in scores.items()
            }
    placements = tuple(facets.get("placement", []))
    if placements:
        facets["placement_zh"] = placement_zh(placements)
    return facets


def placement_zh(placements: Sequence[str]) -> list[str]:
    terms: list[str] = []
    for placement in placements:
        terms.extend(PLACEMENT_ZH.get(placement, ()))
    return list(dict.fromkeys(terms))


def facet_boost(meta: Mapping, plan: QueryPlan | None) -> float:
    if plan is None:
        return 0.0
    facets = meta.get("facets") if isinstance(meta, Mapping) else None
    if not isinstance(facets, Mapping):
        return 0.0
    # 旧版 facet 由文件名/路径词法先验生成，属于不可信来源，直接忽略。
    if facets.get("source") == "lexicon":
        return 0.0
    boost = 0.0
    placements = set(facets.get("placement", []))
    categories = set(facets.get("category", []))
    colors = set(facets.get("color", []))
    object_categories = {"家具", "道具", "装饰", "摆件", "UI图标", "背景"}
    blocked_categories = {"角色", "特效"}
    if (
        plan.placements
        and placements
        and not (categories & blocked_categories)
        and (categories & object_categories)
        and any(placement in placements for placement in plan.placements)
    ):
        boost += PLACEMENT_BOOST
    if any(category in categories for category in plan.categories):
        boost += CATEGORY_BOOST
    if any(color in colors for color in plan.colors):
        boost += COLOR_BOOST
    return min(0.05, boost)
