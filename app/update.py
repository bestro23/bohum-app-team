"""새 버전 알림 — 팀원 앱에서 공개 저장소(UPDATE_REPO)의 VERSION을 가끔 확인해 관리자 화면에 알려 줌.
UPDATE_REPO 가 없으면(원본 앱) 아무것도 안 함. 확인은 6시간에 한 번, 뒤에서."""
import os, threading, time, urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_state = {"at": 0, "latest": "", "notes": "", "changes": "", "busy": False}


def current():
    try:
        return open(os.path.join(HERE, "VERSION"), encoding="utf-8").read().strip()
    except OSError:
        return ""


def _fetch(repo):
    base = f"https://raw.githubusercontent.com/{repo}/main/"
    try:
        v = urllib.request.urlopen(base + "VERSION", timeout=6).read().decode().strip()
        notes, ch = "", ""
        try:
            ch = urllib.request.urlopen(base + "CHANGES.md", timeout=6).read().decode()[:40000]
            sec = ch.split("\n## ")[1] if "\n## " in ch else ""
            notes = "\n".join(l[2:].strip() for l in sec.splitlines()[1:] if l.startswith("- "))[:600]
        except Exception:
            pass
        if len(v) <= 20:
            _state.update(latest=v, notes=notes, changes=ch)
    except Exception as e:
        print("새 버전 확인 실패:", e)
    finally:
        _state.update(at=time.time(), busy=False)


def check():
    """관리자 화면에서 부름. 새 버전이 있으면 {"version", "notes"}, 없으면 None (기다리지 않음)."""
    repo = os.environ.get("UPDATE_REPO", "").strip()
    if not repo or "/" not in repo:
        return None
    if not _state["busy"] and time.time() - _state["at"] > 6 * 3600:
        _state["busy"] = True
        threading.Thread(target=_fetch, args=(repo,), daemon=True).start()
    cur, new = current(), _state["latest"]
    if new and cur and new > cur:
        items = new_items(_state.get("changes", ""), cur)
        notes = "\n".join(i["title"] for i in items) or _state["notes"]
        return {"version": new, "notes": notes, "feats": items, "since": cur}
    return None


def _split(line):
    """'제목: 설명' / '제목 (설명)' → (제목, 설명)"""
    t = line.strip()
    if ":" in t[:40]:
        a, b = t.split(":", 1)
        return a.strip(), b.strip()
    if " (" in t and t.endswith(")"):
        a, b = t.split(" (", 1)
        return a.strip(), b[:-1].strip()
    return t, ""


def new_items(changes, cur):
    """바뀐 내용(CHANGES.md)에서 지금 버전보다 새 버전의 항목만 (최신 버전부터)"""
    out, seen = [], set()
    for sec in (changes or "").split("\n## ")[1:]:
        lines = sec.splitlines()
        ver = lines[0].strip() if lines else ""
        if not ver or not cur or ver <= cur:
            continue
        for l in lines[1:]:
            if not l.startswith("- "):
                continue
            title, detail = _split(l[2:])
            if "내용 포함" in detail or title in seen:     # '(12.11~12.12 내용 포함)' 같은 묶음 표시는 빼기
                detail = "" if "내용 포함" in detail else detail
                if title in seen:
                    continue
            seen.add(title)
            out.append({"ver": ver, "title": title[:60], "detail": detail[:140]})
    return out[:30]


# ---- 버튼 하나로 업데이트 (Render '업데이트용 주소' = Deploy Hook) ----
import re as _re
HOOK_RE = _re.compile(r"^https://api\.render\.com/deploy/srv-[A-Za-z0-9]+\?key=[A-Za-z0-9_-]+$")
WAIT = 15 * 60   # 업데이트를 누른 뒤 이만큼은 '업데이트 중'으로 보여 줌


def is_team():
    """팀원 앱인가 (원본 앱은 GitHub에 올리면 저절로 바뀌어서 이 기능이 필요 없어요)"""
    r = os.environ.get("UPDATE_REPO", "").strip()
    return bool(r and "/" in r)


def clean_hook(url):
    """붙여 넣은 주소를 정리하고 Render 업데이트 주소가 맞는지 확인 (아니면 빈 문자열)"""
    u = (url or "").strip().strip('"').strip("'").replace(" ", "")
    return u if HOOK_RE.match(u) else ""


def _db():
    from . import db
    return db


def hook():
    return clean_hook(_db().get_setting("deploy_hook") or "")


def started_ago():
    """'지금 업데이트'를 누른 지 몇 초 지났는지 (안 눌렀거나 오래됐으면 None)"""
    t = _db().get_setting("update_started") or 0
    try:
        t = float(t)
    except (TypeError, ValueError):
        return None
    d = time.time() - t
    return d if 0 <= d < WAIT else None


def trigger():
    """Render에 '최신 버전으로 다시 만들어 줘'라고 요청. 성공하면 True"""
    h = hook()
    if not h:
        return False
    try:
        req = urllib.request.Request(h, method="POST", data=b"")
        with urllib.request.urlopen(req, timeout=12) as r:
            ok = 200 <= r.status < 300
    except Exception as e:
        print("업데이트 요청 실패:", e)
        ok = False
    if ok:
        _db().set_setting("update_started", time.time())
    return ok


def notice():
    """관리자 화면 맨 위 알림에 쓸 정보 (새 버전이 없으면 None)"""
    nv = check()
    if not nv:
        return None
    return dict(nv, hook=bool(hook()), busy=started_ago() is not None)
