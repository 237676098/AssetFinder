"""文本归一化：中文→拼音、字符 n-gram、停用词过滤。

索引侧与查询侧共用同一套规则，替代手写同义词表：
- 中文按拼音（全拼/首字母）归一，让「小鸟」可匹配「niao/hongniao」；
- 字符 bigram/trigram 兜底，让「挂墙上的装饰」可拆词命中任意子串；
- 只保留常用停用词/单字噪声，不维护任何“同义词→新词”的映射。
"""

import re
from functools import lru_cache

from pypinyin import Style, lazy_pinyin

# 极小的停顿词/噪声词表，仅用于过滤，不是同义词表。
STOPWORDS = {
    "的", "了", "和", "与", "及", "或", "在", "是", "有", "就", "都", "而",
    "上", "下", "里", "中", "之", "其", "也", "跟", "把", "被", "让",
    "a", "an", "the", "of", "to", "and", "or", "in", "on", "for", "with",
}


def is_ascii(text: str) -> bool:
    return bool(text) and all(ord(ch) < 128 for ch in text)


def tokenize(text: str) -> list[str]:
    return [
        part
        for part in re.split(r"[\s,，、/|]+", text.strip().lower())
        if part
    ]


def char_ngrams(text: str, sizes: tuple[int, ...] = (2, 3)) -> list[str]:
    chars = [ch for ch in text if not ch.isspace()]
    grams: list[str] = []
    for size in sizes:
        if len(chars) < size:
            continue
        for index in range(len(chars) - size + 1):
            gram = "".join(chars[index : index + size])
            if gram not in STOPWORDS:
                grams.append(gram)
    return grams


def pinyin_syllables(text: str) -> list[str]:
    syllables = lazy_pinyin(text, style=Style.NORMAL, errors="ignore")
    return [s.lower() for s in syllables if s]


def chinese_ngrams(text: str) -> tuple[str, ...]:
    """只生成中文字符 n-gram，用于 caption 关键词召回，不含拼音/位置词扩展。"""
    grams: list[str] = []
    for token in tokenize(text):
        if all(ord(ch) < 128 for ch in token):
            continue
        grams.extend(char_ngrams(token))
    return tuple(dict.fromkeys(grams))


@lru_cache(maxsize=8192)
def query_terms(query: str) -> tuple[str, ...]:
    """把查询词展开为关键词集合（原始词 + 字符 n-gram + 拼音）。"""
    text = (query or "").strip().lower()
    if not text:
        return ()

    terms: list[str] = []
    seen: set[str] = set()

    def add(term: str) -> None:
        if term and term not in seen and term not in STOPWORDS:
            seen.add(term)
            terms.append(term)

    for token in tokenize(text):
        add(token)
        for gram in char_ngrams(token):
            add(gram)

    syllables = pinyin_syllables(text)
    if len(syllables) == 1:
        add(syllables[0])
    else:
        # 多音节查询：整串拼音最可靠；单音节只在足够长时保留，
        # 避免 gua 误命中 guai、ren 淹没 xueren 这类噪声。
        for syllable in syllables:
            if len(syllable) >= 4:
                add(syllable)
        if syllables:
            add("".join(syllables))

    return tuple(terms)