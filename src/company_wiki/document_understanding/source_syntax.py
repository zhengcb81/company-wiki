"""Source phrasing shared by discourse, clause syntax and relation recognition.

These immutable markers describe text, without classifying an operating event,
resolving an issuer or inferring any source truth.
"""

from __future__ import annotations

import re


# Noun-compound heads: 生产/认证 immediately followed by these is a noun
# modifier ("不是生产瓶颈"), never an operating predicate.
COMPOUND_HEAD = (
    r"瓶颈|问题|难题|线|车间|基地|模式|工艺|流程|成本|效率|设备|能力|规模|"
    r"厂商|企业|环节|要素|大国|强国|机构|体系|标准|费用|周期|进度|地区|地域|"
    r"mechanism|bottleneck|issue|problem|line|site|facility|process|cost|"
    r"efficiency|capability|scale|plant|sector|industry|body|scheme"
)


ISSUER_WORD = re.compile(
    r"公司|本公司|本集团|本集團|本企业|本企業|我们|我們|"
    r"(?:the|our|this)\s+company|our\s+company|\bwe\b|\bour\b",
    re.IGNORECASE,
)


COURTESY = re.compile(
    r"^\s*(?:谢谢|謝謝|thanks|thank\s+you)[。.!！\s]*$|"
    r"(?:感谢|感謝|谢谢|謝謝)[^。！？!?]{0,20}(?:关注|關注|支持|厚爱|阅读)|"
    r"thank\s+you\s+for\s+your\s+(?:[a-z]+\s+){0,3}(?:interest|attention|support|time)",
    re.IGNORECASE,
)


__all__ = ["COMPOUND_HEAD", "COURTESY", "ISSUER_WORD"]
