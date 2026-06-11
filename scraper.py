"""
scraper.py
RSS 피드에서 경제/금융 뉴스 기사를 수집하는 모듈.

주의: 일부 언론사 RSS는 아래 사정으로 원 요구사항의 URL을 사용할 수 없어
유효한 현재 주소로 교체했다. (2026-06 기준 동작 확인)
  - 연합뉴스: yonhapnews.co.kr -> yna.co.kr 로 도메인 이전, 부동산 전용 피드 없음
  - 한국경제: /feed/<카테고리> 형식, 증권(stock) 전용 피드 없음
  - 매일경제: 부동산 코드 30000041 -> 50300009 로 변경
"""

import re
import ssl
import html
import socket
import urllib.error
import urllib.request
from datetime import datetime

import feedparser


# 일부 언론사(한국경제 등)는 브라우저 User-Agent가 없으면 403을 반환한다.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

# 네트워크 타임아웃(초)
REQUEST_TIMEOUT = 20

# 각 피드에서 수집할 최신 기사 수
ARTICLES_PER_FEED = 5

# 카테고리별 RSS 피드 목록: (언론사명, RSS URL)
RSS_FEEDS = {
    "경제 일반": [
        ("연합뉴스", "https://www.yna.co.kr/rss/economy.xml"),
        ("매일경제", "https://www.mk.co.kr/rss/30100041/"),
    ],
    "증권/주식": [
        ("연합뉴스", "https://www.yna.co.kr/rss/market.xml"),
        # 한국경제에는 증권 전용 피드가 없어 매일경제 증권 피드로 대체
        ("매일경제", "https://www.mk.co.kr/rss/50200011/"),
    ],
    "환율/금리": [
        ("한국경제", "https://www.hankyung.com/feed/finance"),
    ],
    "부동산": [
        ("매일경제", "https://www.mk.co.kr/rss/50300009/"),
        # 연합뉴스에는 부동산 전용 피드가 없어 한국경제 부동산 피드로 대체
        ("한국경제", "https://www.hankyung.com/feed/realestate"),
    ],
    "국제경제": [
        ("연합뉴스", "https://www.yna.co.kr/rss/international.xml"),
        ("한국경제", "https://www.hankyung.com/feed/international"),
    ],
}


def _build_ssl_context() -> ssl.SSLContext:
    """레거시 SSL 재협상을 허용하는 SSL 컨텍스트를 생성한다.

    연합뉴스(yna.co.kr) 등 일부 서버는 OpenSSL 3.x 기본 설정에서
    'UNSAFE_LEGACY_RENEGOTIATION_DISABLED' 오류를 일으키므로 예외적으로 허용한다.
    """
    ctx = ssl.create_default_context()
    if hasattr(ssl, "OP_LEGACY_SERVER_CONNECT"):
        ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
    return ctx


def _fetch_url(url: str) -> bytes:
    """User-Agent 헤더와 레거시 SSL 컨텍스트로 URL 본문을 가져온다."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    ctx = _build_ssl_context()
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT, context=ctx) as resp:
        return resp.read()


def _strip_html(text: str) -> str:
    """HTML 태그를 제거하고 순수 텍스트만 반환한다."""
    if not text:
        return ""
    no_tags = re.sub(r"<[^>]+>", "", text)        # 태그 제거
    decoded = html.unescape(no_tags)              # HTML 엔티티 디코딩
    cleaned = re.sub(r"\s+", " ", decoded).strip()  # 공백/개행 정리
    return cleaned


def _parse_published(entry) -> str:
    """발행일시를 'YYYY-MM-DD HH:MM' 형식으로 반환한다. 실패 시 오늘 날짜."""
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        try:
            return datetime(*parsed[:6]).strftime("%Y-%m-%d %H:%M")
        except (ValueError, TypeError):
            pass
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _fetch_feed(source: str, url: str) -> list:
    """단일 RSS 피드를 파싱해 기사 리스트를 반환한다.

    실패 시 빈 리스트를 반환한다(호출 측에서 스킵 처리).
    """
    articles = []
    try:
        raw = _fetch_url(url)
    except (urllib.error.URLError, socket.timeout, ssl.SSLError, OSError) as exc:
        print(f"  [스킵] {source} 피드 요청 실패: {url} ({exc})")
        return articles

    feed = feedparser.parse(raw)
    if not getattr(feed, "entries", None):
        print(f"  [스킵] {source} 피드에 기사가 없습니다: {url}")
        return articles

    for entry in feed.entries[:ARTICLES_PER_FEED]:
        title = _strip_html(entry.get("title", "")).strip()
        if not title:
            continue

        articles.append(
            {
                "title": title,
                "summary": _strip_html(entry.get("summary", entry.get("description", ""))),
                "link": entry.get("link", "").strip(),
                "published": _parse_published(entry),
                "source": source,
            }
        )

    return articles


def get_news() -> dict:
    """모든 카테고리의 RSS 피드에서 뉴스를 수집해 딕셔너리로 반환한다.

    반환 형식:
        {"경제 일반": [{title, summary, link, published, source}, ...], ...}
    같은 title을 가진 기사는 카테고리 내에서 중복 제거된다.
    """
    news_data = {}

    for category, feeds in RSS_FEEDS.items():
        collected = []
        seen_titles = set()

        for source, url in feeds:
            for article in _fetch_feed(source, url):
                if article["title"] in seen_titles:
                    continue  # 중복 기사 제거
                seen_titles.add(article["title"])
                collected.append(article)

        news_data[category] = collected

    return news_data


if __name__ == "__main__":
    # 단독 실행 시 수집 결과를 콘솔에 출력 (디버그용)
    import sys

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

    data = get_news()
    for cat, items in data.items():
        print(f"\n[{cat}] {len(items)}건")
        for it in items:
            print(f"  - ({it['source']}) {it['title']}")
