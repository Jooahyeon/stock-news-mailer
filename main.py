"""
main.py
뉴스 수집 -> 메일 발송 전체 파이프라인 실행 엔트리포인트.
"""

import io
import sys
import time

# Windows 콘솔(cp949)에서 이모지/한글 출력 시 인코딩 오류 방지
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    # reconfigure 미지원 환경 대비
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")

import scraper
import mailer


def main() -> None:
    start = time.time()

    print("=" * 50)
    print("📈 오늘의 투자 뉴스 브리핑 - 수집 시작")
    print("=" * 50)

    # 1. 뉴스 수집
    news_data = scraper.get_news()

    # 2. 카테고리별 수집 결과 출력
    total = 0
    print("\n[수집 결과]")
    for category, articles in news_data.items():
        count = len(articles)
        total += count
        print(f"  - {category}: {count}건")
    print(f"  => 총 {total}건 수집")

    if total == 0:
        print("\n[경고] 수집된 기사가 없습니다. 메일을 발송하지 않습니다.")
        elapsed = time.time() - start
        print(f"\n전체 실행 시간: {elapsed:.2f}초")
        return

    # 3. 메일 발송
    print("\n[메일 발송 중...]")
    success = mailer.send_mail(news_data)

    # 4. 결과 출력
    if success:
        print("\n✅ 메일 발송에 성공했습니다.")
    else:
        print("\n❌ 메일 발송에 실패했습니다.")

    # 5. 전체 실행 시간 출력
    elapsed = time.time() - start
    print(f"\n전체 실행 시간: {elapsed:.2f}초")


if __name__ == "__main__":
    main()
