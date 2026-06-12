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
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

import feedparser

import translate
import sentiment


# 한국 표준시(KST, UTC+9). feedparser는 발행시각을 UTC로 주므로 KST로 변환해 비교/표시한다.
KST = timezone(timedelta(hours=9))


# 일부 언론사(한국경제 등)는 브라우저 User-Agent가 없으면 403을 반환한다.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

# 네트워크 타임아웃(초)
REQUEST_TIMEOUT = 20

# 각 피드에서 수집할 최신 기사 수 (교차 보도 감지를 위해 넉넉히 모은다)
ARTICLES_PER_FEED = 12

# 카테고리별로 메일에 표시할 최대 기사 수
CATEGORY_LIMIT = 10

# 한 매체가 카테고리를 독식하지 않도록 매체당 우선 선정 개수 제한
# (부족하면 이 제한을 넘겨 채운다)
MAX_PER_SOURCE = 3

# 제목 바이그램(2글자 단위) 자카드 유사도가 이 값 이상이면 같은 사건으로 묶는다 (0~1).
# 매체마다 표현이 달라도 핵심 단어가 겹치면 같은 기사로 인식하기 위해 글자 단위로 비교한다.
CLUSTER_SIMILARITY = 0.45

# 카테고리별 RSS 피드 목록: (언론사명, RSS URL)
# 교차 보도(여러 매체가 같은 기사 보도) 신호를 얻기 위해 카테고리별로 여러 매체를 묶었다.
RSS_FEEDS = {
    "경제 일반": [
        ("연합뉴스", "https://www.yna.co.kr/rss/economy.xml"),
        ("매일경제", "https://www.mk.co.kr/rss/30100041/"),
        ("파이낸셜뉴스", "https://www.fnnews.com/rss/r20/fn_realnews_economy.xml"),
        ("이데일리", "http://rss.edaily.co.kr/economy_news.xml"),
        ("아시아경제", "https://www.asiae.co.kr/rss/economy.htm"),
        ("머니투데이", "https://rss.mt.co.kr/mt_news.xml"),
    ],
    "증권/주식": [
        ("연합뉴스", "https://www.yna.co.kr/rss/market.xml"),
        ("매일경제", "https://www.mk.co.kr/rss/50200011/"),
        ("파이낸셜뉴스", "https://www.fnnews.com/rss/r20/fn_realnews_stock.xml"),
        ("이데일리", "http://rss.edaily.co.kr/stock_news.xml"),
        ("조선비즈", "https://biz.chosun.com/arc/outboundfeeds/rss/category/stock/?outputType=xml"),
        ("아시아경제", "https://www.asiae.co.kr/rss/stock.htm"),
    ],
    "환율/금리": [
        ("한국경제", "https://www.hankyung.com/feed/finance"),
        ("파이낸셜뉴스", "https://www.fnnews.com/rss/r20/fn_realnews_finance.xml"),
    ],
    "부동산": [
        ("매일경제", "https://www.mk.co.kr/rss/50300009/"),
        ("한국경제", "https://www.hankyung.com/feed/realestate"),
        ("파이낸셜뉴스", "https://www.fnnews.com/rss/r20/fn_realnews_realestate.xml"),
        ("이데일리", "http://rss.edaily.co.kr/realestate_news.xml"),
        ("조선비즈", "https://biz.chosun.com/arc/outboundfeeds/rss/category/real_estate/?outputType=xml"),
        ("아시아경제", "https://www.asiae.co.kr/rss/realestate.htm"),
    ],
    "국제경제": [
        ("연합뉴스", "https://www.yna.co.kr/rss/international.xml"),
        ("한국경제", "https://www.hankyung.com/feed/international"),
        ("파이낸셜뉴스", "https://www.fnnews.com/rss/r20/fn_realnews_international.xml"),
        ("조선비즈", "https://biz.chosun.com/arc/outboundfeeds/rss/category/international/?outputType=xml"),
        ("아시아경제", "https://www.asiae.co.kr/rss/world.htm"),
        ("한겨레", "https://www.hani.co.kr/rss/international/"),
    ],
    # 해외(영문) 피드 — 수집 후 한국어로 자동 번역된다. (Reuters는 공개 RSS 폐지로 제외)
    "해외 마켓": [
        ("Investing.com", "https://www.investing.com/rss/news_25.rss"),
        ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114"),
        ("Yahoo Finance", "https://finance.yahoo.com/news/rssindex"),
    ],
}

# 해외(영문) 카테고리: 당일 필터를 적용하지 않고(시차 때문) 최신 기사를 그대로 쓴다.
FOREIGN_CATEGORIES = {"해외 마켓"}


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


def _published_kst(entry):
    """기사 발행시각을 KST datetime으로 반환한다. 시각 정보가 없으면 None.

    feedparser의 *_parsed 필드는 항상 UTC 기준이므로 KST(UTC+9)로 변환한다.
    """
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        try:
            return datetime(*parsed[:6], tzinfo=timezone.utc).astimezone(KST)
        except (ValueError, TypeError):
            pass

    # 폴백: 원문 날짜 문자열 직접 파싱
    # (예: 파이낸셜뉴스 'Fri,12 Jun 2026 08:56:08 +0900' — 콤마 뒤 공백 누락으로 feedparser 실패)
    raw = entry.get("published") or entry.get("updated") or ""
    if raw:
        fixed = re.sub(r",(\S)", r", \1", raw, count=1)  # 콤마 뒤 공백 보정
        try:
            dt = parsedate_to_datetime(fixed)
            if dt is not None:
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(KST)
        except (ValueError, TypeError):
            pass
    return None


def _fetch_feed(source: str, url: str, today_only: bool = True) -> list:
    """단일 RSS 피드를 파싱해 기사 리스트를 반환한다.

    today_only=True면 '오늘(KST) 발행' 기사만, False면 최신 기사를 그대로
    최대 ARTICLES_PER_FEED개까지 수집한다(해외 피드는 시차 때문에 False).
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

    today = datetime.now(KST).date()

    # 피드 전체를 최신순으로 훑으며 '오늘 발행' 기사만 추린다.
    for entry in feed.entries:
        title = _strip_html(entry.get("title", "")).strip()
        if not title:
            continue

        dt = _published_kst(entry)
        if dt is not None:
            if today_only and dt.date() != today:
                continue  # 당일 기사가 아니면 스킵
            published = dt.strftime("%Y-%m-%d %H:%M")
        else:
            # 발행시각 정보가 없으면 오늘 기사로 간주
            published = datetime.now(KST).strftime("%Y-%m-%d %H:%M")

        articles.append(
            {
                "title": title,
                "summary": _strip_html(entry.get("summary", entry.get("description", ""))),
                "link": entry.get("link", "").strip(),
                "published": published,
                "source": source,
            }
        )

        if len(articles) >= ARTICLES_PER_FEED:
            break

    return articles


def _normalize_title(title: str) -> str:
    """제목을 중복 비교용으로 정규화한다.

    '(종합)', '[속보]', '[표]...-1/-2' 같은 괄호 묶음과 공백·문장부호를 제거해
    같은 기사의 변형(종합/속보/표 분할)이 같은 형태가 되도록 만든다.
    """
    # 대괄호/소괄호/꺾쇠/중괄호로 묶인 부분 제거
    s = re.sub(r"[\[\(\<\{][^\]\)\>\}]*[\]\)\>\}]", "", title)
    # 한글/영문/숫자만 남기고 나머지(공백·기호) 제거
    s = re.sub(r"[^0-9A-Za-z가-힣]", "", s)
    return s.lower()


def _title_bigrams(title: str) -> frozenset:
    """제목을 정규화한 뒤 글자 2-gram(바이그램) 집합으로 만든다(유사도 비교용)."""
    norm = _normalize_title(title)
    if len(norm) < 2:
        return frozenset([norm]) if norm else frozenset()
    return frozenset(norm[i:i + 2] for i in range(len(norm) - 1))


def _jaccard(a: frozenset, b: frozenset) -> float:
    """두 집합의 자카드 유사도(교집합/합집합)."""
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _cluster_and_rank(articles: list) -> list:
    """유사 제목 기사를 묶고 '보도 매체 수(클러스터 크기)' 순으로 대표 기사를 정렬한다.

    여러 매체가 같은 사건을 보도할수록 위로 올라간다(조회수 대체 인기 지표).
    각 클러스터의 대표는 가장 최신 기사이며, 대표에 'coverage'(보도 매체 수)를 기록한다.
    동률이면 최신순으로 정렬한다.
    """
    clusters = []  # 각 원소: {"sig": frozenset, "rep": article, "size": int}

    for art in articles:
        sig = _title_bigrams(art["title"])
        placed = False
        if sig:
            for c in clusters:
                if _jaccard(sig, c["sig"]) >= CLUSTER_SIMILARITY:
                    c["size"] += 1
                    if art["published"] > c["rep"]["published"]:
                        c["rep"] = art  # 대표는 최신 기사로 갱신
                    placed = True
                    break
        if not placed:
            clusters.append({"sig": sig, "rep": art, "size": 1})

    # 보도 매체 수 내림차순, 동률이면 최신순
    clusters.sort(key=lambda c: (c["size"], c["rep"]["published"]), reverse=True)

    ranked = []
    for c in clusters:
        rep = c["rep"]
        rep["coverage"] = c["size"]
        ranked.append(rep)
    return ranked


def _select_diverse(ranked: list, limit: int, max_per_source: int) -> list:
    """매체 다양성을 위해 매체당 max_per_source개까지 우선 선정한다.

    상위 순위부터 담되 한 매체가 max_per_source개를 채우면 잠시 건너뛰고,
    limit을 못 채우면 남은 기사로 순위대로 채운다.
    """
    final, counts, leftover = [], {}, []
    for art in ranked:
        if len(final) >= limit:
            break
        src = art["source"]
        if counts.get(src, 0) < max_per_source:
            final.append(art)
            counts[src] = counts.get(src, 0) + 1
        else:
            leftover.append(art)
    # 제한 때문에 부족하면 남은 기사로 채운다
    for art in leftover:
        if len(final) >= limit:
            break
        final.append(art)
    return final


def get_news() -> dict:
    """모든 카테고리의 RSS 피드에서 뉴스를 수집해 딕셔너리로 반환한다.

    반환 형식:
        {"경제 일반": [{title, summary, link, published, source, sentiment, coverage}, ...], ...}
    - 유사 제목 기사를 묶어 '여러 매체가 보도한 순(coverage)'으로 정렬한다(인기 지표).
    - 카테고리당 CATEGORY_LIMIT개까지만 담는다.
    - 비한국어 기사는 한국어로 번역하고, 각 기사에 'sentiment'(긍정/부정/중립)를 매긴다.
    """
    news_data = {}

    for category, feeds in RSS_FEEDS.items():
        today_only = category not in FOREIGN_CATEGORIES

        # 1) 카테고리의 모든 피드에서 기사 수집
        pool = []
        for source, url in feeds:
            pool.extend(_fetch_feed(source, url, today_only=today_only))

        # 2) 교차 보도 순으로 묶고 정렬 → 매체 다양성 고려해 상위 CATEGORY_LIMIT개 선정
        ranked = _cluster_and_rank(pool)
        final = _select_diverse(ranked, CATEGORY_LIMIT, MAX_PER_SOURCE)

        # 3) 최종 기사만 번역/감성분석 (불필요한 번역 호출 최소화)
        for article in final:
            article["title"] = translate.to_korean(article["title"])
            article["summary"] = translate.to_korean(article["summary"])
            article["sentiment"] = sentiment.classify(
                article["title"] + " " + article["summary"]
            )

        news_data[category] = final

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
