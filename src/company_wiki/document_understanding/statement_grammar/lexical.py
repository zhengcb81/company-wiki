"""Stdlib lexical helper without Jieba weights or 4096-char caps."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import re

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+|[\u3400-\u9fff]|[^\sA-Za-z0-9\u3400-\u9fff]+")


@dataclass(frozen=True, slots=True)
class ChineseWord:
    start: int
    end: int
    tag: str


def chinese_words(text: str) -> tuple[ChineseWord, ...] | None:
    words = []
    for match in _TOKEN_RE.finditer(text):
        token = match.group()
        tag = "eng" if token.isascii() and token.isalpha() else "n" if "\u3400" <= token[0] <= "\u9fff" else "x"
        words.append(ChineseWord(match.start(), match.end(), tag))
    return tuple(words)


def chinese_word_boundaries(text: str) -> frozenset[int] | None:
    words = chinese_words(text)
    if words is None:
        return None
    return frozenset({0, *(word.end for word in words)})


@lru_cache(maxsize=2)
def lexical_identity(*, universal_newlines: bool = False) -> str:
    del universal_newlines
    return sha256(b"statement-grammar/5-stdlib-lexical").hexdigest()


__all__ = ["ChineseWord", "chinese_word_boundaries", "chinese_words", "lexical_identity"]
