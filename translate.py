"""
translate.py
무료 번역(deep-translator/Google)으로 비한국어 텍스트를 한국어로 번역한다.

- 외부 AI API 키 불필요 (구글 무료 엔드포인트 사용)
- 네트워크를 사용하며, 실패하거나 라이브러리가 없으면 원문을 그대로 반환한다.
- 이미 한국어인 텍스트는 번역하지 않는다.
"""

import re

try:
    from deep_translator import GoogleTranslator
    _AVAILABLE = True
except ImportError:
    _AVAILABLE = False

_HANGUL = re.compile(r"[가-힣]")
_LATIN = re.compile(r"[A-Za-z]")


def _needs_translation(text: str) -> bool:
    """한글이 거의 없고 영문이 포함되어 있으면 번역 대상으로 본다."""
    if not text:
        return False
    latin = len(_LATIN.findall(text))
    if latin == 0:
        return False  # 영문이 없으면 번역할 필요 없음
    hangul = len(_HANGUL.findall(text))
    # 한글 비중이 충분하면 이미 한국어로 간주
    return hangul < 3 or hangul < latin * 0.2


def to_korean(text: str) -> str:
    """필요 시 한국어로 번역한다. 이미 한국어거나 실패하면 원문을 반환한다."""
    if not _AVAILABLE or not _needs_translation(text):
        return text
    try:
        result = GoogleTranslator(source="auto", target="ko").translate(text)
        return result or text
    except Exception:  # noqa: BLE001 - 번역 실패 시 원문 유지
        return text
