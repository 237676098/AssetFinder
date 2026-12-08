import base64
import io
import json
import logging
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageStat

from ..config import Settings
from ..core.assets_store import AssetRecord
from ..core.labels import standard_animations

logger = logging.getLogger(__name__)

VLM_VERSION = "qwen2.5-vl-3b-q4km:2"
MAX_IMAGE_SIZE = 896
BACKGROUND = (245, 245, 245)
PLACEMENTS = {"floor", "wall", "ceiling", "hanging", "ui", "background", "unknown"}
CATEGORIES = {"家具", "道具", "装饰", "角色", "特效", "UI图标", "背景"}
STYLES = {"卡通", "写实", "低多边形", "扁平"}
TEXT_NOISE = {"unknown", "未知", "无", "none", "n/a"}
PROMPT = """你是素材库的视觉标注器。输入是一张游戏素材渲染图，不是纹理集合。
只根据图片中能看到的证据输出 JSON：
{{
  "subject": "主体对象的简短中文描述",
  "category": ["家具","道具","装饰","角色","特效","UI图标","背景" 中的一项或多项],
  "placement": ["floor","wall","ceiling","hanging","ui","background","unknown" 中的一项或多项],
  "affordance": ["可摆放","可悬挂","可粘贴","可点击","可交互","装饰" 等],
  "style": ["卡通","写实","低多边形","扁平" 等],
  "colors": ["主要颜色"],
  "scene": ["适用场景"],
  "view": ["front","side","back","top","perspective","unknown"],
  "caption_zh": "一句完整中文描述，包含主体、外观、视角和可推断的摆放方式，不超过 50 字",
  "tags": ["用于检索的中文关键词"],
  "confidence": 0.0
}}
无法从图片判断的字段填 "unknown" 或空数组，禁止臆测；不要输出文件名或目录名。
只输出 JSON，不要输出其他文字。
已知结构信息（仅供参考，不得据此编造画面内容）：{hints}"""


def _prepare_image(image: Image.Image) -> Image.Image:
    """裁掉透明边、铺中性底、放进正方形画布；小图放大，避免 VLM 只看到几十像素。"""
    image = image.convert("RGBA")
    bbox = image.getbbox()
    if bbox:
        image = image.crop(bbox)
    background = Image.new("RGBA", image.size, (*BACKGROUND, 255))
    image = Image.alpha_composite(background, image).convert("RGB")
    side = max(image.width, image.height, 1)
    padding = max(16, round(MAX_IMAGE_SIZE * 0.05))
    target = MAX_IMAGE_SIZE - padding * 2
    scale = target / side
    resized = image.resize(
        (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
        Image.Resampling.LANCZOS,
    )
    canvas = Image.new("RGB", (MAX_IMAGE_SIZE, MAX_IMAGE_SIZE), BACKGROUND)
    canvas.paste(
        resized,
        ((MAX_IMAGE_SIZE - resized.width) // 2, (MAX_IMAGE_SIZE - resized.height) // 2),
    )
    return canvas


def _best_apng_frame(image: Image.Image) -> Image.Image:
    """动态图取不透明像素最多的帧，而不是固定中间帧。"""
    frames = int(getattr(image, "n_frames", 1))
    if frames <= 1:
        return image
    best: Image.Image | None = None
    best_score = -1.0
    for index in range(min(frames, 24)):
        image.seek(index)
        frame = image.convert("RGBA")
        score = float(ImageStat.Stat(frame.getchannel("A")).sum[0])
        if score > best_score:
            best, best_score = frame, score
    return best if best is not None else image


def _to_png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    _prepare_image(image).save(buffer, "PNG")
    return buffer.getvalue()


def _image_bytes(record: AssetRecord, settings: Settings) -> bytes | None:
    meta = record.meta if isinstance(record.meta, dict) else {}
    path = None
    if record.kind == "spine":
        render_path = meta.get("render_path")
        if render_path:
            path = Path(str(render_path))
        elif record.primary_path:
            path = None
    elif record.primary_path:
        path = Path(record.primary_path)
    if path is not None and path.is_file():
        try:
            with Image.open(path) as image:
                if record.kind == "apng":
                    image = _best_apng_frame(image)
                image.load()
                return _to_png_bytes(image)
        except Exception:
            logger.exception("VLM 读取图片失败：%s", path)
    if record.thumbnail_key:
        thumb = settings.thumbnails_dir / record.thumbnail_key
        if thumb.is_file():
            try:
                with Image.open(thumb) as image:
                    image.load()
                    return _to_png_bytes(image)
            except Exception:
                logger.exception("VLM 读取缩略图失败：%s", thumb)
    return None


def _hints(record: AssetRecord) -> str:
    """只提供标准动作名；文件名/目录名/自定义 slot 名不参与标注。"""
    meta = record.meta if isinstance(record.meta, dict) else {}
    return " | ".join(standard_animations(meta)[:6])


def _extract_json(text: str) -> dict:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("VLM 未返回 JSON")
    data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("VLM 返回的不是对象")
    return data


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        items = [value.strip()]
    elif isinstance(value, list):
        items = [str(item).strip() for item in value]
    else:
        items = []
    cleaned = [
        item for item in items if item and item.lower() not in TEXT_NOISE
    ]
    return list(dict.fromkeys(cleaned))


def normalize_annotation(data: dict) -> dict:
    placements = [item for item in _strings(data.get("placement")) if item in PLACEMENTS]
    categories = [item for item in _strings(data.get("category")) if item in CATEGORIES]
    styles = [item for item in _strings(data.get("style")) if item in STYLES]
    tags = _strings(data.get("tags"))[:8]
    confidence = data.get("confidence", 0.0)
    try:
        confidence = max(0.0, min(1.0, float(confidence)))
    except (TypeError, ValueError):
        confidence = 0.0
    return {
        "subject": str(data.get("subject", "")).strip(),
        "category": categories,
        "placement": placements,
        "affordance": _strings(data.get("affordance"))[:6],
        "style": styles,
        "colors": _strings(data.get("colors"))[:4],
        "scene": _strings(data.get("scene"))[:4],
        "view": _strings(data.get("view"))[:2],
        "caption_zh": str(data.get("caption_zh", "")).strip()[:120],
        "tags": tags,
        "confidence": confidence,
    }


def annotate(
    base_url: str,
    api_key: str,
    record: AssetRecord,
    settings: Settings,
    timeout: float = 180.0,
) -> tuple[dict, str]:
    image = _image_bytes(record, settings)
    if image is None:
        raise RuntimeError("资产没有可用的预览图")
    url = f"{base_url}/v1/chat/completions"
    payload = {
        "model": "qwen2.5-vl",
        "temperature": 0,
        "max_tokens": 700,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT.format(hints=_hints(record))},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:image/png;base64,"
                            + base64.b64encode(image).decode("ascii")
                        },
                    },
                ],
            }
        ],
    }
    response = httpx.post(
        url,
        json=payload,
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=timeout,
    )
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    annotation = normalize_annotation(_extract_json(content))
    caption_parts = [annotation["caption_zh"] or annotation["subject"]]
    caption_parts.extend(annotation["tags"])
    caption = " ".join(part for part in caption_parts if part)
    return annotation, caption


def merge_annotation(meta: dict, annotation: dict) -> dict:
    updated = dict(meta)
    updated["vlm"] = annotation
    updated["vlm_version"] = VLM_VERSION
    facets = dict(updated.get("facets") or {})
    if annotation["confidence"] >= 0.45:
        placements = [item for item in annotation["placement"] if item != "unknown"]
        if placements:
            facets["placement"] = placements
        if annotation["category"]:
            facets["category"] = annotation["category"]
        if annotation["colors"]:
            facets["color"] = annotation["colors"]
        if annotation["style"]:
            facets["style"] = annotation["style"]
        facets["source"] = "vlm"
        facets["vlm_version"] = VLM_VERSION
    updated["facets"] = facets
    return updated