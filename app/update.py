"""새 버전 알림 — 팀원 앱에서 공개 저장소(UPDATE_REPO)의 VERSION을 가끔 확인해 관리자 화면에 알려 줌.
UPDATE_REPO 가 없으면(원본 앱) 아무것도 안 함. 확인은 6시간에 한 번, 뒤에서."""
import os, threading, time, urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_state = {"at": 0, "latest": "", "notes": "", "busy": False}


def current():
    try:
        return open(os.path.join(HERE, "VERSION"), encoding="utf-8").read().strip()
    except OSError:
        return ""


def _fetch(repo):
    base = f"https://raw.githubusercontent.com/{repo}/main/"
    try:
        v = urllib.request.urlopen(base + "VERSION", timeout=6).read().decode().strip()
        notes = ""
        try:
            ch = urllib.request.urlopen(base + "CHANGES.md", timeout=6).read().decode()
            sec = ch.split("\n## ")[1] if "\n## " in ch else ""
            notes = "\n".join(l[2:].strip() for l in sec.splitlines()[1:] if l.startswith("- "))[:600]
        except Exception:
            pass
        if len(v) <= 20:
            _state.update(latest=v, notes=notes)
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
        return {"version": new, "notes": _state["notes"]}
    return None
