"""팀장 앱이 관리하는 자료 묶음 (청구서 양식 · 칸 위치 · 기본값 · 안내 페이지)

- 팀장 앱(원본): 저장소 안에 자료가 다 있음. 팀원 앱이 설치 코드로 확인되면 묶음(zip)을 내려줌.
- 팀원 앱: 저장소에 자료가 없고(공개 저장소에서 뺌), 코드 확인 뒤 내려받아 저장공간(DATA_DIR/content)에 보관.
  하루 한 번 코드를 확인할 때 팀장 앱의 묶음 번호가 바뀌었으면 새로 받음.
- 주고받는 것: 팀원 → 코드와 설치번호. 팀장 → 빈 양식과 안내 자료. 고객 정보는 오가지 않음.
"""
import hashlib, io, json, os, shutil, threading, time, zipfile

from . import db

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_FORMS = os.path.join(BASE, "forms")
DIR = os.path.join(db.DATA_DIR, "content")
GATED = ("COVERAGE_TEMPLATE", "SCENARIOS", "DOC_COMMON", "DOC_GUIDE", "CLAIM_LINES")   # defaults.py 중 묶음으로 주는 것
PAGES = ("customer/p_checkup.html", "customer/p_dental.html", "customer/p_dollar.html", "customer/benefits.html", "customer/tax.html")
FORM_FILES = ("cells.json", "cells_manual.json")
_lock = threading.Lock()
_bundle = {"key": None, "zip": b"", "ver": ""}


def is_source():
    """자료를 원래 가진 앱(팀장 앱)인가"""
    return os.path.exists(os.path.join(REPO_FORMS, "cells.json"))


def forms_dir():
    return REPO_FORMS if is_source() else os.path.join(DIR, "forms")


def ready():
    """청구서 양식을 쓸 수 있나"""
    return os.path.exists(os.path.join(forms_dir(), "cells.json"))


def version():
    if is_source():
        return bundle()[1]
    try:
        return open(os.path.join(DIR, "VERSION"), encoding="utf-8").read().strip()
    except OSError:
        return ""


def template_dirs():
    """안내 페이지 템플릿을 찾을 곳 (팀원 앱은 내려받은 폴더도)"""
    return [os.path.join(DIR, "templates")]


# ---------- 팀장 앱: 묶음 만들기 ----------
def _sources():
    from . import defaults
    files = []
    for f in sorted(os.listdir(REPO_FORMS)):
        if f.endswith(".pdf") or f in FORM_FILES:
            files.append(("forms/" + f, os.path.join(REPO_FORMS, f)))
    for t in PAGES:
        files.append(("templates/" + t, os.path.join(BASE, "app", "templates", t)))
    data = json.dumps({k: getattr(defaults, k) for k in GATED}, ensure_ascii=False, sort_keys=True).encode()
    return files, data


def bundle():
    """(zip 바이트, 묶음 번호). 원본 파일이 바뀌면 다시 만듦"""
    files, data = _sources()
    key = (tuple((n, os.path.getmtime(p), os.path.getsize(p)) for n, p in files), hashlib.sha1(data).hexdigest())
    with _lock:
        if _bundle["key"] != key:
            h = hashlib.sha256(data)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for n, p in files:
                    b = open(p, "rb").read()
                    h.update(n.encode()); h.update(hashlib.sha256(b).digest())
                    z.writestr(n, b)
                z.writestr("content.json", data)
            ver = h.hexdigest()[:16]
            with zipfile.ZipFile(buf, "a") as z:
                z.writestr("VERSION", ver)
            _bundle.update(key=key, zip=buf.getvalue(), ver=ver)
        return _bundle["zip"], _bundle["ver"]


# ---------- 팀원 앱: 내려받아 보관 ----------
def install(zbytes):
    """받은 묶음을 풀어 바꿔 끼움. 성공하면 True"""
    try:
        z = zipfile.ZipFile(io.BytesIO(zbytes))
        names = z.namelist()
        if "forms/cells.json" not in names or "content.json" not in names:
            return False
        tmp = DIR + ".new"
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        for n in names:
            if n.startswith("/") or ".." in n.split("/"):
                return False
            z.extract(n, tmp)
        old = DIR + ".old"
        shutil.rmtree(old, ignore_errors=True)
        if os.path.exists(DIR):
            os.rename(DIR, old)
        os.rename(tmp, DIR)
        shutil.rmtree(old, ignore_errors=True)
    except Exception as e:
        print("자료 묶음 풀기 실패:", type(e).__name__)
        return False
    apply()
    return True


def load_json():
    try:
        return json.load(open(os.path.join(DIR, "content.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def apply():
    """내려받은 기본값을 defaults에 채우고(비어 있는 것만), 비어 있던 설정도 채움"""
    if is_source():
        return
    from . import defaults
    d = load_json()
    for k in GATED:
        if d.get(k) and not getattr(defaults, k, None):
            setattr(defaults, k, d[k])
    try:
        db.fill_empty_settings()
    except Exception as e:
        print("기본값 채우기 실패:", type(e).__name__)


def fetch(ask, code):
    """팀장 앱에서 묶음 받기. ask(path, code) → 응답 바이트. (성공, 이유)"""
    try:
        zb = ask("/team/content", code, raw=True)
    except Exception:
        return False, "net"
    if not isinstance(zb, (bytes, bytearray)) or zb[:2] != b"PK":
        return False, "none"
    return (True, "") if install(zb) else (False, "bad")
