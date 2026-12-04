import os
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Protocol

from PIL import Image

EMBEDDING_VERSION = "clip-cn-vit-b-16:1"

VISION_MODEL_NAME = "ViT-B-16"
TEXT_MODEL_NAME = "RoBERTa-wwm-ext-base-chinese"
INPUT_RESOLUTION = 224


class ModelNotReady(RuntimeError):
    pass


class Embedder(Protocol):
    ready: bool

    def encode_text(self, text: str) -> list[float]: ...

    def encode_image(self, image: Image.Image) -> list[float]: ...


class ClipEmbedder:
    def __init__(self, model_path: Path, device: str = "cpu") -> None:
        self._model_path = Path(model_path)
        self._device = device
        self._load_lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._torch = None
        self._model = None
        self._preprocess = None
        self._text_cache: OrderedDict[str, list[float]] = OrderedDict()

    @property
    def ready(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        with self._load_lock:
            if self.ready:
                return
            if not self._model_path.is_file():
                raise ModelNotReady(f"模型文件不存在：{self._model_path}")
            try:
                import torch
                from cn_clip.clip import load_from_name

                model, preprocess = load_from_name(
                    str(self._model_path),
                    device=self._device,
                    vision_model_name=VISION_MODEL_NAME,
                    text_model_name=TEXT_MODEL_NAME,
                    input_resolution=INPUT_RESOLUTION,
                )
                model.eval()
                torch.set_num_threads(max(1, (os.cpu_count() or 2) // 2))
            except ModelNotReady:
                raise
            except Exception as exc:
                raise ModelNotReady(f"模型加载失败：{exc}") from exc
            self._torch = torch
            self._model = model
            self._preprocess = preprocess

    def _require_model(self):
        if self._model is None or self._torch is None or self._preprocess is None:
            raise ModelNotReady("模型尚未加载")
        return self._torch, self._model, self._preprocess

    def encode_image(self, image: Image.Image) -> list[float]:
        torch, model, preprocess = self._require_model()
        with self._infer_lock:
            tensor = preprocess(image.convert("RGB")).unsqueeze(0).to(self._device)
            with torch.no_grad():
                features = model.encode_image(tensor)
            features = features / features.norm(dim=-1, keepdim=True)
            return features.cpu().numpy()[0].tolist()

    def encode_text(self, text: str) -> list[float]:
        with self._infer_lock:
            if text in self._text_cache:
                self._text_cache.move_to_end(text)
                return list(self._text_cache[text])
            torch, model, _ = self._require_model()
            from cn_clip.clip import tokenize

            tokens = tokenize([text]).to(self._device)
            with torch.no_grad():
                features = model.encode_text(tokens)
            features = features / features.norm(dim=-1, keepdim=True)
            vector = features.cpu().numpy()[0].tolist()
            self._text_cache[text] = vector
            if len(self._text_cache) > 256:
                self._text_cache.popitem(last=False)
            return list(vector)