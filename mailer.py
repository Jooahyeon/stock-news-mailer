"""
mailer.py
수집된 뉴스 데이터를 HTML 메일로 구성해 Gmail SMTP로 발송하는 모듈.
"""

import os
import re
import smtplib
import ssl
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from dotenv import load_dotenv

load_dotenv()

# 카테고리 표시 순서 및 이모지
CATEGORY_ORDER = [
    ("경제 일반", "💰"),
    ("증권/주식", "📊"),
    ("환율/금리", "💱"),
    ("부동산", "🏢"),
    ("국제경제", "🌐"),
    ("해외 마켓", "🌎"),
]

# 감성 분류별 뱃지 (색상, 표시 라벨)
SENTIMENT_BADGE = {
    "긍정": ("#16a34a", "🟢 긍정"),
    "부정": ("#dc2626", "🔴 부정"),
    "중립": ("#9ca3af", "⚪ 중립"),
}

# 카테고리별 강조 색상 (악센트)
CATEGORY_COLORS = {
    "경제 일반": "#2e7d32",
    "증권/주식": "#1565c0",
    "환율/금리": "#6a1b9a",
    "부동산": "#c62828",
    "국제경제": "#00838f",
    "해외 마켓": "#3949ab",
}

# 카테고리 anchor 슬러그 (지원 클라이언트에서 바로가기용)
CATEGORY_SLUG = {
    "경제 일반": "economy",
    "증권/주식": "stock",
    "환율/금리": "fx",
    "부동산": "estate",
    "국제경제": "global",
    "해외 마켓": "world",
}

# 한국어 요일 표기
WEEKDAYS_KO = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]


def _format_today() -> str:
    """오늘 날짜를 'YYYY년 MM월 DD일 요일' 형식으로 반환한다."""
    now = datetime.now()
    weekday = WEEKDAYS_KO[now.weekday()]
    return f"{now.year}년 {now.month:02d}월 {now.day:02d}일 {weekday}"


def _format_now_time() -> str:
    """현재 발행 시각을 'HH:MM' 형식으로 반환한다."""
    return datetime.now().strftime("%H:%M")


def _escape(text: str) -> str:
    """HTML 특수문자를 이스케이프한다."""
    if not text:
        return ""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


FONT_FAMILY = (
    "-apple-system, BlinkMacSystemFont, 'Apple SD Gothic Neo', 'Inter', "
    "'Malgun Gothic', '맑은 고딕', sans-serif"
)


def _truncate(text: str, limit: int = 90) -> str:
    """요약문을 limit 길이로 자르고 말줄임표를 붙인다(메일 클라이언트는 line-clamp 미지원)."""
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


def _render_card(article: dict, accent: str, slug: str) -> str:
    """기사 하나를 카드 HTML(테이블)로 렌더링한다. (이메일 호환)

    제목이 비어 있으면 빈 문자열을 반환해 카드를 만들지 않는다.
    """
    raw_title = (article.get("title") or "").strip()
    if not raw_title:
        return ""

    title = _escape(raw_title)
    summary = _escape(_truncate(article.get("summary", "")))
    link = _escape(article.get("link", "#"))
    source = _escape(article.get("source", ""))
    published = _escape(article.get("published", ""))

    # 감성 뱃지 (긍정/부정/중립)
    badge_color, badge_label = SENTIMENT_BADGE.get(
        article.get("sentiment", "중립"), SENTIMENT_BADGE["중립"]
    )
    badge_html = f'<span class="bd" style="background-color:{badge_color};">{badge_label}</span>'

    # 교차 보도 지표 (여러 매체가 보도한 화제 기사일 때만 표시)
    coverage = article.get("coverage", 1)
    if coverage >= 2:
        badge_html += (
            f' <span class="bd" style="color:#b45309;background-color:#fef3c7;">'
            f'🔥 {coverage}곳 보도</span>'
        )

    summary_html = ""
    if summary:
        summary_html = f'<tr><td class="cs">{summary}</td></tr>'

    return f"""
        <table width="100%" cellpadding="0" cellspacing="0"
               class="card card-{slug}" style="border-top:4px solid {accent};">
          <tr>
            <td style="padding:18px;">
              <table width="100%" cellpadding="0" cellspacing="0">
                <tr><td style="padding:0 0 8px 0;">{badge_html}</td></tr>
                <tr><td><a href="{link}" target="_blank" class="card-title">{title}</a></td></tr>
                {summary_html}
                <tr>
                  <td style="padding:14px 0 0 0;">
                    <table width="100%" cellpadding="0" cellspacing="0">
                      <tr>
                        <td align="left" class="cm">{source}</td>
                        <td align="right" class="cm">{published}</td>
                      </tr>
                    </table>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
        </table>"""


def _render_category(category: str, emoji: str, articles: list) -> str:
    """카테고리 섹션(헤더 + 2열 카드 그리드)을 렌더링한다. (이메일 호환 테이블 2열)

    제목이 있는 기사만 렌더링하며, 기사가 하나도 없으면 섹션 자체를 빼버린다.
    """
    # 제목이 있는 유효한 기사만 추린다
    valid = [a for a in (articles or []) if (a.get("title") or "").strip()]
    if not valid:
        return ""  # 기사가 없는 카테고리는 섹션 자체를 생성하지 않음

    accent = CATEGORY_COLORS.get(category, "#1a2940")
    slug = CATEGORY_SLUG.get(category, "")

    # 카드를 2개씩 묶어 한 행(tr)에 좌/우 td로 배치
    rows = ""
    for i in range(0, len(valid), 2):
        left = _render_card(valid[i], accent, slug)
        if i + 1 < len(valid):
            right = _render_card(valid[i + 1], accent, slug)
        else:
            right = ""  # 홀수 개일 때 마지막 칸은 비움(빈 셀, 카드 아님)
        rows += f"""
            <tr>
              <td class="col" width="50%" valign="top" style="padding:7px;">{left}</td>
              <td class="col" width="50%" valign="top" style="padding:7px;">{right}</td>
            </tr>"""

    return f"""
        <tr>
          <td style="padding:28px 14px 0 14px;">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
              <tr>
                <td style="padding:0 7px 12px 7px;">
                  <span style="font-size:19px; font-weight:800; color:#1e293b;
                               vertical-align:middle;">{emoji} {_escape(category)}</span>
                  <span style="font-size:11px; font-weight:700; color:{accent};
                               background:#ffffff; border:1.5px solid {accent};
                               border-radius:30px; padding:2px 9px; margin-left:6px;
                               vertical-align:middle;">{len(articles)}</span>
                </td>
              </tr>
              {rows}
            </table>
          </td>
        </tr>"""


def _style_block() -> str:
    """Gmail 웹메일 등이 지원하는 <style> 블록.

    Gmail 데스크톱 웹메일은 <head>의 <style>과 :hover/box-shadow/@media를 지원하므로
    여기에 호버 효과·그림자·반응형 규칙을 넣는다. (인라인 스타일은 기본값/폴백 역할)
    참고: 앵커(#) 점프는 Gmail이 id를 제거해 어떤 방법으로도 동작하지 않는다.
    """
    # 카테고리별 호버 색상 규칙 생성 (Gmail은 CSS 변수 var()를 지원하지 않으므로 클래스로 분리)
    hover_rules = ""
    for category, _emoji in CATEGORY_ORDER:
        accent = CATEGORY_COLORS.get(category, "#1a2940")
        slug = CATEGORY_SLUG.get(category, "")
        hover_rules += f".card-{slug}:hover .card-title{{color:{accent}!important;}}"

    return f"""
  <style>
    .card {{ background:#ffffff; border:1px solid #eef2f6; border-radius:14px;
             box-shadow:0 4px 6px rgba(0,0,0,0.03);
             transition: transform .2s ease, box-shadow .2s ease; }}
    .card:hover {{
      transform: translateY(-4px);
      box-shadow: 0 12px 20px rgba(0,0,0,0.10) !important;
    }}
    .card-title {{ font-size:15px; font-weight:700; color:#0f172a;
                   text-decoration:none; line-height:1.45; transition: color .2s ease; }}
    .cs {{ font-size:13px; line-height:1.6; color:#64748b; padding:10px 0 0 0; }}
    .cm {{ font-size:11px; color:#94a3b8; font-weight:500; }}
    .bd {{ display:inline-block; font-size:10px; font-weight:700; color:#ffffff;
           border-radius:20px; padding:2px 9px; }}
    {hover_rules}
    @media (max-width: 600px) {{
      .col {{ display:block !important; width:100% !important; }}
    }}
  </style>"""


def _minify_html(html: str) -> str:
    """태그 사이의 불필요한 공백·개행을 제거해 메일 용량을 줄인다.

    Gmail은 102KB가 넘는 메일을 잘라(클리핑) 하단 푸터가 사라지므로 용량을 줄인다.
    태그 사이 공백만 제거하므로 본문 텍스트(제목·요약)는 영향받지 않는다.
    """
    return re.sub(r">\s+<", "><", html).strip()


def _build_html(news_data: dict) -> str:
    """뉴스 데이터를 전체 HTML 메일 본문으로 구성한다. (이메일 호환)"""
    today = _format_today()
    now_time = _format_now_time()

    sections = ""
    for category, emoji in CATEGORY_ORDER:
        sections += _render_category(category, emoji, news_data.get(category, []))

    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>오늘의 투자 뉴스 브리핑</title>{_style_block()}
</head>
<body style="margin:0; padding:0; background-color:#f8f9fa; font-family:{FONT_FAMILY};">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
         style="background-color:#f8f9fa;">
    <tr>
      <td align="center" style="padding:0 0 40px 0;">
        <table role="presentation" width="760" cellpadding="0" cellspacing="0"
               style="max-width:760px; width:100%;">

          <!-- 헤더 (그라데이션 미지원 클라이언트는 단색 #0f172a로 표시) -->
          <tr>
            <td bgcolor="#0f172a"
                style="background-color:#0f172a;
                       background:linear-gradient(135deg,#1e293b 0%,#0f172a 100%);
                       border-radius:0 0 20px 20px; padding:36px 24px; text-align:center;">
              <h1 style="margin:0; font-size:24px; font-weight:800; color:#ffffff;
                         letter-spacing:-0.5px;">📈 오늘의 투자 뉴스 브리핑</h1>
              <p style="margin:12px 0 0 0; font-size:14px; color:#94a3b8; font-weight:500;">
                {today}</p>
              <p style="margin:4px 0 0 0; font-size:12px; color:#64748b;">
                발행 시각 {now_time}</p>
            </td>
          </tr>

          <!-- 카테고리 섹션 -->
          {sections}

          <!-- 푸터 -->
          <tr>
            <td style="padding:40px 24px 0 24px; text-align:center;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
                <tr><td style="border-top:1px solid #e2e8f0; padding-top:24px;
                               font-size:12px; color:#94a3b8; line-height:1.8;
                               text-align:center;">
                  본 메일은 자동 발송됩니다.<br>
                  투자 판단의 참고 자료이며, 투자에 대한 책임은 본인에게 있습니다.
                </td></tr>
              </table>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""
    return _minify_html(html)


def send_mail(news_data: dict) -> bool:
    """뉴스 데이터를 HTML 메일로 발송한다.

    .env에서 GMAIL_ADDRESS, GMAIL_APP_PASSWORD, RECIPIENT를 읽는다.
    성공 시 True, 실패 시 False를 반환한다.
    """
    gmail_address = os.getenv("GMAIL_ADDRESS")
    gmail_app_password = os.getenv("GMAIL_APP_PASSWORD")
    recipient_raw = os.getenv("RECIPIENT")

    if not all([gmail_address, gmail_app_password, recipient_raw]):
        print("[오류] .env에 GMAIL_ADDRESS, GMAIL_APP_PASSWORD, RECIPIENT를 모두 설정해주세요.")
        return False

    # RECIPIENT는 쉼표로 여러 명 지정 가능: "a@gmail.com, b@gmail.com"
    recipients = [addr.strip() for addr in recipient_raw.split(",") if addr.strip()]
    if not recipients:
        print("[오류] RECIPIENT에 유효한 수신인이 없습니다.")
        return False

    # 앱 비밀번호는 'xxxx xxxx xxxx xxxx' 형태로 공백이 포함될 수 있음 -> 제거
    gmail_app_password = gmail_app_password.replace(" ", "")

    today = _format_today()
    subject = f"📈 오늘의 투자 뉴스 브리핑 ({today})"

    message = MIMEMultipart("alternative")
    message["Subject"] = subject
    message["From"] = gmail_address
    message["To"] = ", ".join(recipients)

    html_body = _build_html(news_data)
    message.attach(MIMEText(html_body, "html", "utf-8"))

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context) as server:
            server.login(gmail_address, gmail_app_password)
            server.sendmail(gmail_address, recipients, message.as_string())
        print(f"[성공] 메일 발송 완료 -> {', '.join(recipients)}")
        return True
    except smtplib.SMTPAuthenticationError:
        print("[오류] Gmail 인증 실패. 앱 비밀번호를 확인해주세요.")
        return False
    except Exception as exc:  # noqa: BLE001
        print(f"[오류] 메일 발송 실패: {exc}")
        return False
