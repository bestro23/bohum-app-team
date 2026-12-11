"""계절 안내: 국가건강검진 대상 알림, 연말정산 안내.

- 국가건강검진: 짝수 해에는 짝수 해 출생, 홀수 해에는 홀수 해 출생 (만 20세 이상)이 일반건강검진 대상
  (비사무직 직장가입자는 매년 대상이라 앱은 '2년마다' 기준으로만 안내)
- 연말정산: 보장성 보험료 연 100만원 한도 12% 세액공제, 간소화 서비스는 보통 1월 15일쯤 열림
- 폰 알림은 해마다 정해진 날 한 번만 (보낸 기록은 설정 'season_sent'), 잠금 화면 글에는 개인 건강 내용 없음
"""
import datetime

from . import db, push

CHECKUP_MONTHS = (1, 2, 3, 9, 10, 11, 12)   # 첫 화면 검진 카드: 연초 + 연말 전
TAX_MONTHS = (12, 1)                          # 첫 화면 연말정산 카드 (12~1월)
WINDOW = 5                                    # 서버가 쉬던 날이 있어도 며칠 안에는 보냄

# (월, 일, 이름, 누구, 제목, 내용, 열 화면)
PUSHES = [
    (1, 10, "checkup", "target", "올해 무료 건강검진 대상이에요", "{year}년 국가건강검진 대상이에요. 검진 혜택도 함께 확인해 보세요.", "/benefits#checkup"),
    (10, 15, "checkup2", "target", "건강검진, 연말 전에 받으세요", "연말에는 검진 예약이 몰려요. 미리 예약해 두세요.", "/benefits#checkup"),
    (1, 15, "tax", "all", "연말정산 간소화가 열렸어요", "보험료 세액공제 받는 방법을 확인해 보세요.", "/guide/tax"),
]


def birth_year(birth):
    s = "".join(ch for ch in str(birth or "") if ch.isdigit())
    return int(s[:4]) if len(s) >= 4 and 1900 <= int(s[:4]) <= 2100 else None


def checkup_target(birth, year):
    """그해 국가건강검진(2년마다) 대상인가: 출생연도 짝·홀이 같고 만 20세 이상"""
    by = birth_year(birth)
    return bool(by and (year - by) >= 20 and by % 2 == year % 2)


def cards(c, day):
    """고객 첫 화면에 보일 계절 카드 목록"""
    out = []
    if day.month in TAX_MONTHS:
        y = day.year if day.month == 12 else day.year - 1          # 연말정산 하는 해(귀속 연도)
        out.append({"href": "/guide/tax", "icon": "tax", "title": "연말정산, 보험료도 돌려받으세요",
                    "sub": f"{y}년에 낸 보험료로 최대 12만원 세액공제"})
    if day.month in CHECKUP_MONTHS and checkup_target(c.get("birth"), day.year):
        out.append({"href": "/benefits#checkup", "icon": "checkup", "title": f"{day.year}년 무료 건강검진 대상이에요",
                    "sub": "연말엔 예약이 몰려요 · 검진 혜택 보기" if day.month >= 9 else "국가건강검진 · 검진 혜택도 함께 보기"})
    return out


def due(day):
    """오늘 보낼 계절 알림 (정한 날부터 WINDOW일 안)"""
    out = []
    for m, d, name, who, title, body, url in PUSHES:
        start = datetime.date(day.year, m, d)
        if start <= day < start + datetime.timedelta(days=WINDOW):
            out.append((f"{name}|{day.year}", who, title, body.format(year=day.year), url))
    return out


def check(day):
    """오늘 보낼 계절 알림을 보냄. 보낸 개수"""
    todo = due(day)
    if not todo:
        return 0
    sent = db.get_setting("season_sent") or {}
    n = 0
    for key, who, title, body, url in todo:
        if key in sent:
            continue
        for cu in db.list_customers():
            if who == "target" and not checkup_target(cu.get("birth"), day.year):
                continue
            n += push.send(f"c{cu['id']}", title, body, url, tag=key.split("|")[0]) or 0
        sent[key] = day.isoformat()
    db.set_setting("season_sent", sent)
    return n
