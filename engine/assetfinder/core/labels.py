"""与素材命名无关的文本标签。

caption 只使用素材类型和封闭的标准动作词；文件名、目录名、slot/skin、
自定义动画名都可能来自不规范命名，不进入召回。
"""

KIND_LABELS = {"image": "静态图片", "apng": "动态图", "spine": "Spine 动画"}

STANDARD_ANIMATIONS = {
    "idle", "run", "walk", "fly", "jump", "attack", "open", "close",
    "show", "hide", "appear", "disappear", "die", "default", "loop",
    "start", "end",
}


def standard_animations(meta: dict) -> list[str]:
    return [
        str(name)
        for name in meta.get("animations", []) or []
        if str(name).lower() in STANDARD_ANIMATIONS
    ]


def auto_caption(kind: str, meta: dict) -> str:
    pieces = [KIND_LABELS.get(kind, "素材"), *standard_animations(meta)]
    return " ".join(dict.fromkeys(piece for piece in pieces if piece))