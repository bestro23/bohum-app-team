"""팀원 설치 코드 (1인 1코드)

- 팀장 앱(원본): 관리자 화면에서 받을 사람 이름으로 코드를 만들어 줌. 코드는 한 번 설치에만 쓰이고, '사용 중지'할 수 있음.
- 팀원 앱(UPDATE_REPO가 있는 앱): 새로 설치한 앱은 처음에 코드를 넣어야 쓸 수 있음.
  하루 한 번 "내 코드가 아직 유효한지"만 팀장 앱에 물어봄. 중지된 코드면 관리자 화면이 잠김 (고객 정보는 그대로).
- 주고받는 것은 코드와 그 앱의 무작위 설치번호뿐. 고객 정보·사용 현황은 보내지 않음.
- 이 기능 전에 이미 고객이나 청구를 넣어 쓰던 앱은 7일 동안 그대로 쓰고(보안 강화 유예), 그 안에 코드를 한 번 넣어야 함.
- 코드가 확인되면 팀장 앱에서 청구서 양식·안내 자료 묶음을 받음 (content.py). 코드가 없으면 묶음을 받을 수 없음.
"""
import json, os, secrets, threading, time, urllib.request

from . import db, update, content

ALPHA = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"      # 헷갈리는 0·O·1·I 빼기
HOME = os.environ.get("TEAM_HOME", "https://bohum-app.onrender.com").rstrip("/")
DAY = 24 * 3600
GRACE = 7 * DAY
_lock = threading.Lock()


def new_code():
    while True:
        c = "JK-" + "".join(secrets.choice(ALPHA) for _ in range(4)) + "-" + "".join(secrets.choice(ALPHA) for _ in range(4))
        if not db.get_team_code(c):
            return c


def norm(code):
    s = "".join(ch for ch in (code or "").upper() if ch.isalnum())
    if s.startswith("JK"):
        s = s[2:]
    return f"JK-{s[:4]}-{s[4:8]}" if len(s) == 8 else ""


# ---------- 팀장 앱: 팀원 앱의 질문에 답하기 ----------
def answer(code, install, redeem):
    """{'ok': True, 'cv': 자료 묶음 번호} / {'ok': False, 'why': 'none'|'used'|'off'}"""
    code, install = norm(code), (install or "")[:64]
    if not code or len(install) < 16:
        return {"ok": False, "why": "none"}
    with _lock:
        r = db.get_team_code(code)
        if not r:
            return {"ok": False, "why": "none"}
        if r["revoked"]:
            return {"ok": False, "why": "off"}
        if r["used_by"] and r["used_by"] != install:
            return {"ok": False, "why": "used"}
        if not r["used_by"]:
            if not redeem:
                return {"ok": False, "why": "none"}
            db.use_team_code(code, install)
    return {"ok": True, "cv": content.version() if content.is_source() else ""}


# ---------- 팀원 앱 ----------
def needed():
    return update.is_team()


def install_id():
    i = db.get_setting("install_id")
    if not i:
        i = secrets.token_urlsafe(18)
        db.set_setting("install_id", i)
    return i


def state():
    """{'ok': bool, 'code': .., 'legacy': bool, 'grace_until': ts, 'off': bool, 'checked': ts}"""
    s = db.get_setting("team_ok") or {}
    if not s and needed() and db.has_any_data():          # 이 기능 전부터 쓰던 앱 → 7일 유예
        s = {"ok": True, "legacy": True, "at": time.time()}
    if needed() and s.get("legacy") and not s.get("code") and not s.get("grace_until"):
        s["grace_until"] = time.time() + GRACE              # 보안 강화 업데이트 뒤 처음 본 때부터 7일
        db.set_setting("team_ok", s)
    return s


def grace():
    """코드 없이 쓰는 기존 앱이면 {'left': 남은 날, 'until': 'M월 D일', 'over': bool}, 아니면 None"""
    if not needed():
        return None
    s = state()
    if s.get("code") or not s.get("legacy"):
        return None
    until = float(s.get("grace_until") or 0)
    left = max(0, int((until - time.time() + DAY - 1) // DAY))
    import datetime as _dt
    t = _dt.datetime.fromtimestamp(until, _dt.timezone(_dt.timedelta(hours=9)))
    return {"left": left, "until": f"{t.month}월 {t.day}일", "over": time.time() >= until}


def _ask(path, code, raw=False):
    body = json.dumps({"code": code, "install": install_id()}).encode()
    req = urllib.request.Request(HOME + path, data=body, method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90 if raw else 10) as r:
        b = r.read()
        return b if raw else json.loads(b.decode() or "{}")


def activate(code):
    """설치 코드 넣기. (성공여부, 이유)"""
    c = norm(code)
    if not c:
        return False, "form"
    try:
        j = _ask("/team/redeem", c)
    except Exception:
        return False, "net"
    if j.get("ok"):
        db.set_setting("team_ok", {"ok": True, "code": c, "at": time.time(), "checked": time.time()})
        ok = content.is_source() or content.fetch(_ask, c)[0]     # 코드 확인되면 바로 양식·자료 받기 (안 되면 뒤에서 다시)
        if not ok:
            _schedule_fetch(c)
        return True, ("" if ok else "later")
    return False, j.get("why", "none")


_fetching = {"busy": False, "at": 0}


def _schedule_fetch(code):
    """자료 묶음을 뒤에서 받기 (10분에 한 번까지)"""
    if _fetching["busy"] or time.time() - _fetching["at"] < 600:
        return
    _fetching.update(busy=True, at=time.time())

    def run():
        try:
            content.fetch(_ask, code)
        finally:
            _fetching["busy"] = False
    threading.Thread(target=run, daemon=True).start()


def blocked():
    """관리자 화면을 잠글까 (팀원 앱에서만). 하루 한 번 몰래 확인 (안 되면 막지 않음)"""
    if not needed():
        return None
    s = state()
    if not s.get("ok"):
        return "need"
    g = grace()
    if g and g["over"]:
        return "expired"                                   # 유예 7일이 지남 → 코드 넣을 때까지 관리자 화면 잠금
    if s.get("code") and not s.get("off") and not content.ready():
        _schedule_fetch(s["code"])                         # 코드는 있는데 자료가 없음 → 뒤에서 받기
    if s.get("code") and time.time() - float(s.get("checked") or 0) > (DAY if not s.get("off") else 600):
        s["checked"] = time.time(); db.set_setting("team_ok", s)          # 중지된 앱은 10분마다 다시 물어봄 (다시 허용되면 풀림)
        threading.Thread(target=_recheck, args=(s["code"],), daemon=True).start()
    return "off" if s.get("off") else None


def _recheck(code):
    try:
        j = _ask("/team/check", code)
    except Exception:
        return                                             # 인터넷 문제면 그냥 둠
    s = db.get_setting("team_ok") or {}
    if s.get("code") != code:
        return
    s["off"] = (not j.get("ok")) and j.get("why") in ("off", "none", "used")
    s["checked"] = time.time()
    db.set_setting("team_ok", s)
    if j.get("ok") and j.get("cv") and j["cv"] != content.version():
        content.fetch(_ask, code)                          # 팀장 앱 자료가 바뀌었으면 새로 받기
