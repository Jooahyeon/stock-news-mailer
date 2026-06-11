# 📈 주식 투자자용 뉴스 메일러 (stock-news-mailer)

경제·금융 뉴스를 매일 아침 자동으로 수집해 카드형 HTML 메일로 발송하는 Python 프로그램입니다.

- 언론사: 연합뉴스 · 한국경제 · 매일경제 (RSS)
- 카테고리: 경제 일반 · 증권/주식 · 환율/금리 · 부동산 · 국제경제
- 각 피드 최신 5건 수집, 중복 제거, 카드형 HTML 메일 발송

```
stock-news-mailer/
├── main.py           # 실행 엔트리포인트
├── scraper.py        # RSS 뉴스 수집
├── mailer.py         # HTML 메일 구성 및 발송
├── .env.example      # 환경변수 예시 (.env는 직접 생성)
└── requirements.txt
```

## 설치

```bash
pip install -r requirements.txt
```

## 설정

**1) Gmail 앱 비밀번호 발급** — 일반 비밀번호로는 발송이 막혀 앱 비밀번호가 필요합니다.
- [2단계 인증](https://myaccount.google.com/security) 활성화 (필수 선행 조건)
- [앱 비밀번호](https://myaccount.google.com/apppasswords)에서 16자리 비밀번호 발급

**2) `.env` 생성** — `.env.example`을 복사해 값을 채웁니다.

```dotenv
GMAIL_ADDRESS=your_email@gmail.com        # 발송 계정
GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx     # 발급받은 앱 비밀번호
RECIPIENT=recipient@gmail.com              # 받는 사람 (여러 명은 쉼표로 구분)
```

## 실행

```bash
python main.py
```

카테고리별 수집 건수와 발송 결과가 콘솔에 출력됩니다.

## 매일 07:00 자동 실행

**macOS / Linux (cron)** — `crontab -e`에 추가:

```cron
0 7 * * * cd /path/to/stock-news-mailer && python main.py >> cron.log 2>&1
```

**Windows (작업 스케줄러)** — PowerShell에서 등록 (경로는 본인 환경에 맞게 수정):

```powershell
$py = "C:\path\to\python.exe"; $proj = "C:\path\to\stock-news-mailer"
$arg = "-NoProfile -WindowStyle Hidden -Command `"Set-Location '$proj'; & '$py' main.py *>> '$proj\send.log'`""
$action  = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg
$trigger = New-ScheduledTaskTrigger -Daily -At 7:00AM
$settings = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "StockNewsMailer" -Action $action -Trigger $trigger -Settings $settings -User $env:USERNAME -Force
```

> 노트북 절전모드에서 깨우려면 전원 설정의 wake timer를 켜야 합니다(`powercfg`). 최대 절전·완전 종료 상태면 그 시각엔 건너뛰고 다음 부팅 시 1회 실행됩니다.

## 주의사항

- 발송 메일은 투자 참고용이며, 투자 책임은 본인에게 있습니다.
- `.env`(앱 비밀번호)는 git에 올리지 마세요 — `.gitignore`로 제외되어 있습니다.
