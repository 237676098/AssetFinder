import base64
import io
import json
import logging
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from ..config import Settings
from ..core.assets_store import AssetRecord

logger = logging.getLogger(__name__)

VLM_VERSION = "qwen2.5-vl-3b-q4km:1"
MAX_IMAGE_SIZE = 896
PLACEMENTS = {"floor", "wall", "ceiling", "hanging", "ui", "background", "unknown"}
PROMPT = """你是素材库的视觉标注器。输入是一张游戏素材渲染图，不是纹理集合。
结合文件名、目录、动画名等弱证据，只根据图片中能看到的证据输出 JSON：
{{
  "subject": "主体对象的简短中文描述",
  "category": ["家具","道具","装饰","角色","特效","UI图标","背景" 中的一项或多项],
  "placement": ["floor","wall","ceiling","hanging","ui","background","unknown" 中的一项或多项],
  "affordance": ["可摆放","可悬挂","可粘贴","可点击","可交互","装饰" 等],
  "style": ["卡通","写实","低多边形","扁平" 等],
  "colors": ["主要颜色"],
  "scene": ["适用场景"],
  "view": ["front","side","back","top","perspective","unknown"],
  "caption_zh": "一句完整中文描述，包含主体、外观、视角和可推断的摆放方式",
  "tags": ["用于检索的中文关键词"],
  "confidence": 0.0
}}
无法从图片判断的字段填 "unknown" 或空数组，禁止臆测。只输出 JSON，不要输出其他文字。
已知弱证据：{hints}"""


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
                    frames = int(getattr(image, "n_frames", 1))
                    if frames > 1:
                        image.seek(frames // 2)
                image.load()
                image = image.convert("RGBA")
                background = Image.new("RGBA", image.size, (255, 255, 255, 255))
                image = Image.alpha_composite(background, image).convert("RGB")
                image.thumbnail((MAX_IMAGE_SIZE, MAX_IMAGE_SIZE))
                buffer = io.BytesIO()
                image.save(buffer, "PNG")
                return buffer.getvalue()
        except Exception:
            logger.exception("VLM 读取图片失败：%s", path)
    if record.thumbnail_key:
        thumb = settings.thumbnails_dir / record.thumbnail_key
        if thumb.is_file():
            try:
                with Image.open(thumb) as image:
                    image = image.convert("RGBA")
                    background = Image.new(
                        "RGBA", image.size, (255, 255, 255, 255)
                    )
                    image = Image.alpha_composite(background, image).convert("RGB")
                    buffer = io.BytesIO()
                    image.save(buffer, "PNG")
                    return buffer.getvalue()
            except Exception:
                logger.exception("VLM 读取缩略图失败：%s", thumb)
    return None


def _hints(record: AssetRecord) -> str:
    meta = record.meta if isinstance(record.meta, dict) else {}
    parts = [
        Path(record.primary_path).name,
        str(Path(record.primary_path).parent.name),
        *[str(name) for name in meta.get("animations", [])][:6],
    ]
    return " | ".join(part for part in parts if part)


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
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def normalize_annotation(data: dict) -> dict:
    placements = [item for item in _strings(data.get("placement")) if item in PLACEMENTS]
    confidence = data.get("confidence", 0.0)
    try:
        confidence = max(0.0, min(1.0, float(confidence)))
    except (TypeError, ValueError):
        confidence = 0.0
    return {
        "subject": str(data.get("subject", "")).strip(),
        "category": _strings(data.get("category")),
        "placement": placements,
        "affordance": _strings(data.get("affordance")),
        "style": _strings(data.get("style")),
        "colors": _strings(data.get("colors")),
        "scene": _strings(data.get("scene")),
        "view": _strings(data.get("view")),
        "caption_zh": str(data.get("caption_zh", "")).strip(),
        "tags": _strings(data.get("tags")),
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