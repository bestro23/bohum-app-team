# 내 보험 — 고객 보장관리 앱 (팀원용)

고객은 휴대폰으로 **보장분석 리포트를 보고, 보험금 청구서류를 사진으로 보내요.**
담당자는 관리자 화면에서 고객·청구·상담 요청을 관리해요. 내 고객 정보는 **내 서버에만** 저장돼요.

## 1. 내 앱 만들기 (처음 한 번, 10분)

아래 버튼을 누르고, 화면에 나오는 칸을 채운 뒤 **Deploy Blueprint**를 누르면 끝이에요.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/bestro23/bohum-app-team)

| 칸 이름 | 넣을 내용 |
|---|---|
| `ADVISOR_NAME` | 내 이름 (예: 홍길동) |
| `ADVISOR_PHONE` | 고객에게 보일 휴대폰 번호 (예: 010-1234-5678) |
| `ADVISOR_TEAM` | 내 팀 이름 (예: T.O.P 2팀). 없으면 `-` |
| `ADMIN_PASSWORD` | 관리자 화면 비밀번호 (나만 아는 것으로) |
| `GMAIL_ADDRESS` | 청구서류를 받을 내 Gmail 주소 |
| `GMAIL_APP_PASSWORD` | Gmail **앱 비밀번호** 16자리 (일반 비밀번호 아님) |

준비물: Gmail(2단계 인증 켜기), 결제 카드 (Render 요금 월 약 7달러 + 저장공간)

자세한 그림 안내: **[팀원용 매뉴얼](https://claude.ai/artifact/QW5FX9E9fuHDW9MNw97umK)**

## 2. 업데이트

새 버전이 나오면 **관리자 화면 맨 위에 알림**이 떠요.

- **처음 한 번만:** 관리자 화면 → 설정 → **앱 업데이트** 칸에 Render의 업데이트용 주소(Deploy Hook)를 붙여 넣어요. 방법은 그 칸에 그대로 적혀 있어요.
- **그다음부터:** 알림의 **지금 업데이트** 버튼만 누르면 3~5분 뒤 새 버전으로 바뀌어요.
- 설정 전에는 Render 대시보드 → 내 앱(bohum-app) → **Manual Deploy → Deploy latest commit** 으로도 할 수 있어요.

고객 정보·배너·설정은 그대로 남아요.

## 꼭 지켜 주세요

- Render 설정의 `ENCRYPTION_KEY`, `SECRET_KEY` 는 **절대 바꾸거나 지우지 마세요.** 바꾸면 저장된 주민번호·계좌·백업을 열 수 없어요.
- 관리자 비밀번호는 다른 사람과 같이 쓰지 마세요.
