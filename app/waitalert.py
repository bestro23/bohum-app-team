"""면책·감액이 끝나는 날 아침에 휴대폰 알림 (관리자 + 알림을 켠 고객).

- 한국 시간 오전 9시가 지나면 그날 끝나는 보험을 찾아 한 번만 보냄 (보낸 기록은 설정 'wait_sent')
- 잠금 화면에 보이는 글에는 병명·진단 내용을 넣지 않음 (상품명과 '보장 시작'만)
"""
import datetime, os, threading, time
from zoneinfo import ZoneInfo

from . import db, push, report

KST = ZoneInfo("Asia/Seoul")


def today_kst():
    return report.today_kst()


def ends_on(day):
    """그날 면책 또는 감액이 끝나는 보험 목록"""
    out = []
    for cu in db.list_customers():
        full = db.get_customer(cu["id"])
        for p in full["policies"]:
            w = report.wait_dates(p, full["coverages"])
            if not w:
                continue
            for kind, end in (("면책", w["mj_end"]), ("감액", w["gm_end"])):
                if end == day:
                    out.append({"c": cu, "p": p, "kind": kind, "w": w,
                                "key": f"{cu['id']}|{p['insurer']}|{p['product']}|{p['join_date']}|{kind}"})
    return out


def check(day=None):
    """오늘 끝나는 보험 알림 보내기. 보낸 개수를 돌려줌"""
    day = day or today_kst()
    sent = db.get_setting("wait_sent") or {}
    cutoff = (day - datetime.timedelta(days=60)).isoformat()
    sent = {k: v for k, v in sent.items() if v >= cutoff}       # 오래된 기록 정리
    n = 0
    for e in ends_on(day):
        if e["key"] in sent:
            continue
        cu, w, nm = e["c"], e["w"], e["w"]["name"]
        if e["kind"] == "면책":
            push.send("admin", f"보장 시작 · {cu['name']}님", f"{e['p']['insurer']} {nm} 면책이 오늘 끝났어요. 안내 문자를 보내 보세요.",
                      "/admin/sales#waits", tag=f"wait{cu['id']}")
            push.send(f"c{cu['id']}", "보장 시작 안내", f"{nm} 보장이 오늘부터 시작돼요.", "/report", tag="wait")
        else:
            push.send("admin", f"100% 보장 · {cu['name']}님", f"{e['p']['insurer']} {nm} 감액 기간이 오늘 끝났어요. 안내 문자를 보내 보세요.",
                      "/admin/sales#waits", tag=f"wait{cu['id']}")
            push.send(f"c{cu['id']}", "보장 안내", f"{nm} 보장이 오늘부터 100%예요.", "/report", tag="wait")
        sent[e["key"]] = day.isoformat()
        n += 1
    for cu in db.list_customers():     # 실손 재가입일 → 관리자에게만
        r = report.silson_rejoin(cu.get("silson_date"), day - datetime.timedelta(days=1))
        if r and r["next"] == day:
            key = f"{cu['id']}|silson|{day.isoformat()}"
            if key not in sent:
                push.send("admin", f"실손 재가입일 · {cu['name']}님", f"오늘이 실손 재가입일이에요 ({r['years']}년 주기). 고객에게 연락해 보세요.",
                          "/admin/sales#silson", tag=f"sil{cu['id']}")
                sent[key] = day.isoformat()
                n += 1
    db.set_setting("wait_sent", sent)
    try:      # 계절 안내 (검진 대상 · 연말정산)
        from . import season
        n += season.check(day)
    except Exception as ex:
        print("계절 알림 실패:", ex)
    return n


def _loop():
    time.sleep(120)
    while True:
        try:
            if datetime.datetime.now(KST).hour >= 9:
                check()
        except Exception as ex:
            print("면책·감액 알림 실패:", ex)
        time.sleep(1800)


def start():
    if os.environ.get("WAIT_ALERT", "1") != "1":
        return
    threading.Thread(target=_loop, daemon=True, name="wait-alert").start()
