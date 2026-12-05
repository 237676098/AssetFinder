import math
from typing import Sequence


def normalize(vector: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return [0.0 for _ in vector]
    return [value / norm for value in vector]


def combine_vectors(
    image_vector: Sequence[float],
    text_vector: Sequence[float],
    text_weight: float,
) -> list[float]:
    weight = min(1.0, max(0.0, text_weight))
    image = normalize(image_vector)
    text = normalize(text_vector)
    combined = [
        image_value * (1.0 - weight) + text_value * weight
        for image_value, text_value in zip(image, text)
    ]
    return normalize(combined)


def average_vectors(
    vectors: Sequence[Sequence[float]],
    weights: Sequence[float],
) -> list[float]:
    if not vectors:
        return []
    total = sum(weights)
    if total == 0:
        weights = [1.0] * len(vectors)
        total = float(len(vectors))
    result = [0.0] * len(vectors[0])
    for vector, weight in zip(vectors, weights):
        normalized = normalize(vector)
        for index, value in enumerate(normalized):
            result[index] += value * (weight / total)
    return normalize(result)
