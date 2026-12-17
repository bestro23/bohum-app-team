"""고객용 보험 앱 (담당자 정보는 Render 환경변수 ADVISOR_* 로 설정)
- 고객: 이름+생년월일 로그인 → 보장분석 리포트, 상황별 상세, 청구서류 보내기
- 관리자(PC): 고객·보장 입력, 증권으로 자동 입력, 설정
"""
import urllib.parse
import os, re, secrets, smtplib, time, datetime, io
from collections import defaultdict
from fastapi import FastAPI, Request, Form, UploadFile, File
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import db, report, estimate as est, ai, mailer, claimpdf, excel_import, defaults, backup, banner, push, update, waitalert, season, teamcode, content

BASE = os.path.dirname(os.path.abspath(__file__))
_e = lambda k, d="": (os.environ.get(k, "").strip() if os.environ.get(k, "").strip() not in ("", "-") else d)
ADVISOR = {"name": _e("ADVISOR_NAME", "담당자"), "title": _e("ADVISOR_TITLE", "팀장"),
           "team": _e("ADVISOR_TEAM"), "company": _e("ADVISOR_COMPANY"), "phone": _e("ADVISOR_PHONE")}


def _secret_key():
    k = os.environ.get("SECRET_KEY")
    if k:
        return k
    f = os.path.join(db.DATA_DIR, "session.key")
    if not os.path.exists(f):
        open(f, "w").write(secrets.token_hex(32))
    return open(f).read().strip()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=_secret_key(), max_age=60 * 60 * 24 * 14,
                   https_only=os.environ.get("HTTPS_ONLY", "0") == "1", same_site="lax")
_OPEN = ("/static/", "/sw.js", "/healthz", "/favicon", "/team/", "/admin/activate", "/admin/logout")


@app.middleware("http")
async def _team_gate(req, call_next):
    """팀원 앱: 설치 코드를 안 넣었으면 코드 화면으로, 사용 중지된 앱이면 관리자 화면 잠금"""
    p = req.url.path
    if not p.startswith(_OPEN):
        try:
            b = teamcode.blocked()
        except Exception:
            b = None
        if b == "need":
            return RedirectResponse("/admin/activate", 303)
        if b in ("off", "expired") and p.startswith("/admin"):
            return RedirectResponse("/admin/activate", 303)
    return await call_next(req)


@app.middleware("http")
async def _admin_errors(req, call_next):
    """관리자 화면에서 오류가 나면 빈 'Internal Server Error' 대신 무엇이 잘못됐는지 보여 줌 (고객 화면은 그대로)"""
    try:
        return await call_next(req)
    except Exception as e:
        if not req.url.path.startswith("/admin"):
            raise
        import traceback, html as _h
        tb = traceback.extract_tb(e.__traceback__)
        mine = [f for f in tb if "/app/" in f.filename.replace("\\", "/")] or tb
        where = f"{os.path.basename(mine[-1].filename)} {mine[-1].lineno}줄" if mine else ""
        traceback.print_exc()
        msg = _h.escape(f"{type(e).__name__}: {str(e)[:300]}")
        return HTMLResponse(f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width">
<body style="font-family:sans-serif;padding:28px;max-width:640px;line-height:1.6;color:#1F1B16;background:#F5F0E6">
<h1 style="font-size:20px">화면을 여는 중 문제가 생겼어요</h1>
<p>이 화면을 캡처해서 보내 주시면 바로 고칠 수 있어요.</p>
<pre style="white-space:pre-wrap;background:#fff;padding:14px;border-radius:10px;font-size:13px">{msg}\n{_h.escape(req.url.path)} · {_h.escape(where)}</pre>
<p><a href="/admin/claims">청구 관리로 가기</a></p></body>""", status_code=500)


@app.middleware("http")
async def _static_cache(req, call_next):
    r = await call_next(req)
    if req.url.path.startswith("/static/"):
        r.headers["Cache-Control"] = "public, max-age=31536000, immutable" if req.query_params.get("v") else "no-cache"
    return r


app.mount("/static", StaticFiles(directory=os.path.join(BASE, "static")), name="static")
T = Jinja2Templates(directory=os.path.join(BASE, "templates"))
import jinja2 as _j2
T.env.loader = _j2.ChoiceLoader([_j2.FileSystemLoader(os.path.join(BASE, "templates")),
                                 _j2.FileSystemLoader(content.template_dirs())])   # 팀원 앱: 안내 페이지는 내려받은 자료에서
import hashlib as _hl
def _asset_v():
    h = _hl.md5()
    for f in ("app.css", "lux-auto.css", "lux.css", "fonts/fonts.css", "send.js", "push.js", "sign.js"):
        try:
            h.update(open(os.path.join(BASE, "static", f), "rb").read())
        except OSError:
            pass
    return h.hexdigest()[:8]
T.env.globals["v"] = _asset_v()
T.env.globals["team_grace"] = teamcode.grace   # 기존 팀원 앱: 보안 강화 유예 띠
T.env.globals["new_version"] = update.notice   # 팀원 앱: 새 버전 알림   # 앱이 바뀔 때마다 디자인 파일을 새로 받게
T.env.globals.update(ask_new=lambda: db.count_asks_new(), fam_new=lambda: db.count_family_new(), claim_new=lambda: db.count_claims_new(), advisor=ADVISOR, won=report.won, show=report.show)
def _page(req, name, ctx):
    """팀장 앱이 주는 안내 페이지: 팀원 앱이 아직 자료를 못 받았으면 '준비 중' 화면"""
    try:
        T.env.get_template(name)
    except _j2.TemplateNotFound:
        return T.TemplateResponse(req, "customer/not_ready.html", dict(ctx, back=ctx.get("back", "/report")))
    return T.TemplateResponse(req, name, ctx)


db.init()
content.apply()          # 팀원 앱: 내려받은 기본값 채우기


@app.on_event("startup")
def _start_backup():
    try:
        banner.seed_sample(ADVISOR.get("phone", ""))
        banner.seed_pages()
    except Exception as e:
        print("샘플 배너 넣기 실패:", e)
    backup.start_scheduler()
    waitalert.start()

# ---------- 임시 보관 (청구서류·증권은 서버 메모리에만 잠깐 두고 발송/반영 후 지움) ----------
TEMP, TTL = {}, 30 * 60
DONE = {}   # 보낸 청구: 제출 번호/토큰 → 완료 화면 주소 (다시 보내기를 눌러도 중복 발송 안 되게)


def _done_get(key):
    now = time.time()
    for k in [k for k, (_, t0) in DONE.items() if now - t0 > 3600]:
        DONE.pop(k, None)
    return DONE.get(key, (None,))[0] if key else None


def temp_put(data):
    _sweep()
    tok = secrets.token_urlsafe(16)
    TEMP[tok] = dict(data, t=time.time())
    return tok


def temp_get(tok):
    _sweep()
    return TEMP.get(tok)


def _sweep():
    for k in [k for k, v in TEMP.items() if time.time() - v["t"] > TTL]:
        TEMP.pop(k, None)


# ---------- 로그인 시도 제한 ----------
FAILS = defaultdict(list)


def _blocked(key, limit=10, window=600):
    FAILS[key] = [t for t in FAILS[key] if time.time() - t < window]
    return len(FAILS[key]) >= limit


def _ip(req):
    """접속한 곳 주소.
    Render 앞단(Cloudflare)이 넣어 주는 True-Client-IP를 먼저 씀 — 접속자가 지어낼 수 없음.
    X-Forwarded-For 는 접속자가 앞에 값을 붙일 수 있고, Render가 맨 뒤에 자기 프록시 주소를 붙여서
    맨 뒤 값은 모든 고객이 같아질 수 있음 → 없을 때만 맨 앞 값을 씀 (관리자 쪽은 전체 20회 잠금이 따로 막아 줌)."""
    for h in ("true-client-ip", "cf-connecting-ip"):
        v = req.headers.get(h, "").strip()
        if v:
            return v
    xff = [x.strip() for x in req.headers.get("x-forwarded-for", "").split(",") if x.strip()]
    return xff[0] if xff else (req.client.host if req.client else "")


def _digits(s):
    return "".join(ch for ch in (s or "") if ch.isdigit())


# =================== 고객 화면 ===================

def _cid(req):
    return req.session.get("cid")


# 개인정보 동의 안내문 판 — 안내문 내용을 크게 바꾸면 이 값을 올려요 (모든 고객이 다음 접속 때 다시 동의)
CONSENT_VER = "2026-12"


def _consented(req, c):
    """동의를 마친 고객인지 (관리자가 '고객 화면 보기'로 연 경우는 통과)"""
    return bool(c) and (c.get("consent_ver") == CONSENT_VER or req.session.get("admin") is True)


@app.get("/", response_class=HTMLResponse)
def home(req: Request):
    c = db.get_customer(_cid(req)) if _cid(req) else None
    if c:
        return RedirectResponse("/report" if _consented(req, c) else "/consent", 303)
    return T.TemplateResponse(req, "customer/login.html", {"error": None})


@app.post("/login")
def login(req: Request, name: str = Form(""), birth: str = Form(""), last4: str = Form("")):
    ip = _ip(req)
    if _blocked(ip):
        return T.TemplateResponse(req, "customer/login.html", {"error": "로그인 시도가 많아 10분 뒤에 다시 시도해 주세요."}, status_code=429)
    last4 = _digits(last4)[:4]
    cid, st = db.find_login(name.strip(), _digits(birth), last4)
    if not cid:
        keep = {"name": name, "birth": birth}
        if st in ("need4", "nophone"):
            if last4:
                FAILS[ip].append(time.time())
            msg = ("같은 이름·생년월일 고객이 있어 확인이 한 번 더 필요해요. 담당자에게 등록된 휴대폰 번호 뒤 4자리를 넣어 주세요."
                   if st == "need4" else "같은 이름·생년월일 고객이 있어요. 담당자에게 전화해 주시면 바로 열어 드릴게요.")
            if last4 and st == "need4":
                msg = "휴대폰 번호 뒤 4자리가 맞지 않아요. 다시 확인해 주세요."
            return T.TemplateResponse(req, "customer/login.html", dict(keep, error=msg, ask4=st == "need4"), status_code=401)
        FAILS[ip].append(time.time())
        return T.TemplateResponse(req, "customer/login.html",
                                  dict(keep, error="등록된 정보와 맞지 않아요. 이름과 생년월일 8자리를 확인하거나 담당자에게 문의해 주세요."),
                                  status_code=401)
    seen = req.session.get("cf_day") if req.session.get("cid") == cid else None
    req.session.clear()
    req.session["cid"] = cid
    if seen:
        req.session["cf_day"] = seen   # 오늘 인증서를 이미 봤으면 다시 안 띄움
    db.touch_seen(cid)
    return RedirectResponse(_after_login(req) if _consented(req, db.get_customer(cid)) else "/consent", 303)


@app.get("/logout")
def logout(req: Request):
    req.session.pop("cid", None)
    return RedirectResponse("/", 303)


def _need_customer(req):
    """로그인했고 개인정보 동의까지 마친 고객만 돌려줌 (아니면 None → 첫 화면으로 보내면 동의 화면이 떠요)"""
    cid = _cid(req)
    c = db.get_customer(cid) if cid else None
    return c if _consented(req, c) else None


CONSENT_ITEMS = ("use", "health", "rrn", "abroad")


@app.get("/consent", response_class=HTMLResponse)
def consent_page(req: Request):
    c = db.get_customer(_cid(req)) if _cid(req) else None
    if not c:
        return RedirectResponse("/", 303)
    if _consented(req, c):
        return RedirectResponse("/report", 303)
    return T.TemplateResponse(req, "customer/consent.html", {"c": c, "err": None})


@app.post("/consent")
async def consent_save(req: Request):
    c = db.get_customer(_cid(req)) if _cid(req) else None
    if not c:
        return RedirectResponse("/", 303)
    f = await req.form()
    if not all(f.get(k) == "1" for k in CONSENT_ITEMS):
        return T.TemplateResponse(req, "customer/consent.html",
                                  {"c": c, "err": "필수 항목 4개에 모두 동의해 주셔야 시작할 수 있어요."}, status_code=400)
    db.set_consent(c["id"], CONSENT_VER)
    return RedirectResponse(_after_login(req), 303)


@app.get("/consent/no", response_class=HTMLResponse)
def consent_no(req: Request):
    """동의하지 않음 → 로그아웃하고 전화 상담 안내"""
    req.session.pop("cid", None)
    return T.TemplateResponse(req, "customer/consent_no.html", {})


@app.get("/privacy", response_class=HTMLResponse)
def privacy(req: Request):
    """개인정보 처리방침 (로그인 없이 누구나 볼 수 있음)"""
    return T.TemplateResponse(req, "customer/privacy.html", {"ver": CONSENT_VER})


def _silson_insurer(c):
    for p in c["policies"]:
        if p["is_silson"]:
            return p["insurer"]
    for cv in c["coverages"]:
        if cv["item"] == "실손의료비" and cv["insurer"] and report.judge(cv["amount"], "") != "없음":
            return cv["insurer"]
    return ""


def _after_login(req):
    """로그인 직후: 오늘 처음이면 관리 인증서(/welcome), 아니면 바로 첫 화면"""
    return "/report" if req.session.get("cf_day") == report.today_kst().isoformat() else "/welcome"


@app.get("/welcome", response_class=HTMLResponse)
def page_welcome(req: Request):
    """관리 인증서가 펼쳐지는 화면 (하루 한 번) → 3초 뒤 첫 화면"""
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    req.session["cf_day"] = report.today_kst().isoformat()
    groups, counts, _ = report.build_report(c["coverages"])
    upd = (c.get("updated_at") or "")[:10].replace("-", ".")
    return T.TemplateResponse(req, "customer/welcome.html", {
        "c": c, "n_pol": len(c["policies"]), "n_ok": counts.get("충분", 0),
        "n_all": sum(counts.values()), "checked": upd})


@app.get("/benefits", response_class=HTMLResponse)
def page_benefits(req: Request):
    """고객 혜택 (건강검진 · 치과 · 가다실 9)"""
    if not _need_customer(req):
        return RedirectResponse("/", 303)
    return _page(req, "customer/benefits.html", {})


@app.get("/report", response_class=HTMLResponse)
def page_report(req: Request):
    return _report(req, "customer/home.html")


@app.get("/report/full", response_class=HTMLResponse)
def page_report_full(req: Request):
    return _report(req, "customer/report.html")


def _report(req, tpl):
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    if not req.session.get("admin"):
        db.touch_seen(c["id"])
    groups, counts, extras = report.build_report(c["coverages"])
    phones = db.get_setting("phones") or {}
    pols = [dict(p, phone=phones.get(p["insurer"], ""), pay=report.pay_info(p, c["birth"])) for p in c["policies"]]
    prem_total = sum(int(report.to_num(p["premium"]) or 0) for p in c["policies"])
    by_ins = {}
    for p in c["policies"]:
        v = int(report.to_num(p["premium"]) or 0)
        if v:
            g = by_ins.setdefault(p["insurer"], {"insurer": p["insurer"], "total": 0, "items": []})
            g["total"] += v
            g["items"].append({"product": p["product"], "premium": v})
    prem_by = sorted(by_ins.values(), key=lambda x: -x["total"])
    # 가입 보험 목록이 비어 있어도 보장 내용에 적힌 보험사는 전화 버튼이 나오게 함
    seen = {p["insurer"] for p in pols}
    cnt = {}
    for cv in c["coverages"]:
        for ins in ([x.get("insurer") for x in cv.get("parts") or []] or [cv.get("insurer")]):
            if ins and report.judge(cv["amount"], "") != "없음":
                cnt[ins] = cnt.get(ins, 0) + 1
    for ins, n in cnt.items():
        if ins not in seen:
            pols.append({"insurer": ins, "product": f"가입 담보 {n}개", "premium": "", "phone": phones.get(ins, "")})
            seen.add(ins)
    claim_open = sum(1 for k in db.list_claims(c["id"]) if k["status"] in ("접수", "보험사 청구", "서류 보완"))
    waits = [w for w in (report.wait_info(p, c["coverages"]) for p in c["policies"]) if w]
    waits.sort(key=lambda w: w["dday"])
    return T.TemplateResponse(req, tpl, {"waits": waits, "check_reasons": CHECK_REASONS, "claim_open": claim_open, "banners": banner.visible(), "c": c, "groups": groups, "counts": counts, "pols": pols, "extras": extras, "prem_total": prem_total, "prem_by": prem_by,
                                                             "today": report.today_kst(), "season": season.cards(c, report.today_kst())})


@app.get("/guide/tax", response_class=HTMLResponse)
def page_tax_guide(req: Request):
    """연말정산 보험료 공제 안내 (내 보험료와 보험사 바로 전화 포함)"""
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    phones = db.get_setting("phones") or {}
    pols, seen = [], set()
    for p in c["policies"]:
        if p.get("insurer") and p["insurer"] not in seen:
            seen.add(p["insurer"])
            pols.append({"insurer": p["insurer"], "phone": phones.get(p["insurer"], "")})
    monthly = sum(int(report.to_num(p["premium"]) or 0) for p in c["policies"])
    d = report.today_kst()
    return _page(req, "customer/tax.html", {"c": c, "pols": pols, "monthly": monthly, "yearly": monthly * 12,
                                                         "year": d.year if d.month >= 7 else d.year - 1})


@app.get("/detail", response_class=HTMLResponse)
def page_detail(req: Request):
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    cats = report.scenarios(c["coverages"], db.get_setting("scenarios") or [], _silson_insurer(c))
    return T.TemplateResponse(req, "customer/detail.html", {"c": c, "cats": cats})


@app.get("/docs-guide", response_class=HTMLResponse)
def page_docs_guide(req: Request):
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    if not defaults.DOC_GUIDE:
        return T.TemplateResponse(req, "customer/not_ready.html", {"c": c, "back": "/claim"})
    return T.TemplateResponse(req, "customer/docs.html", {"c": c, "cats": defaults.DOC_GUIDE, "common": defaults.DOC_COMMON})


FAMILY_REL = ["배우자", "자녀", "부모", "형제·자매", "기타"]


@app.get("/family", response_class=HTMLResponse)
def page_family(req: Request, err: str = ""):
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    return T.TemplateResponse(req, "customer/family.html", {"c": c, "rels": FAMILY_REL, "err": err, "f": {}})


@app.post("/family", response_class=HTMLResponse)
def submit_family(req: Request, relation: str = Form(""), name: str = Form(""), rrn1: str = Form(""), rrn2: str = Form(""),
                  consent: str = Form("")):
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    name = " ".join(name.split())[:20]
    rrn = _digits(rrn1) + _digits(rrn2)
    f = {"relation": relation, "name": name, "rrn1": _digits(rrn1)[:6]}
    err = ""
    key = f"fam:{c['id']}"
    if _blocked(key, limit=5, window=3600):
        err = "요청이 너무 많아요. 잠시 뒤 다시 시도하거나 담당자에게 전화해 주세요."
    elif relation not in FAMILY_REL:
        err = "가족 관계를 선택해 주세요."
    elif len(name) < 2:
        err = "가족 이름을 입력해 주세요."
    elif not db.birth_from_rrn(rrn):
        err = "주민번호를 다시 확인해 주세요. 앞 6자리와 뒤 7자리를 모두 넣어 주세요."
    elif consent != "1":
        err = "가족 본인에게 동의를 받았는지 체크해 주세요."
    if err:
        return T.TemplateResponse(req, "customer/family.html", {"c": c, "rels": FAMILY_REL, "err": err, "f": f}, status_code=400)
    FAILS[key].append(time.time())
    db.add_family_request(c["id"], c["name"], relation, name, rrn)
    push.send("admin", "가족 보장확인 요청 1건", "관리자 화면에서 확인해 주세요.", "/admin/family")
    try:
        mailer.send("[가족 보장확인] 새 요청 1건",
                    "고객 앱에서 가족 보장확인 요청이 들어왔어요.\n"
                    f"관리자 화면 > 가족 확인 요청에서 확인해 주세요.\n{str(req.base_url).rstrip('/')}/admin/family\n\n"
                    "(개인정보 보호를 위해 메일에는 이름·주민번호를 넣지 않았어요.)", [])
    except Exception:
        pass
    return T.TemplateResponse(req, "customer/family_sent.html", {"c": c, "rel": relation, "name": name})


@app.get("/claim", response_class=HTMLResponse)
def page_claim(req: Request, edit: int = 0, err: str = ""):
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    return T.TemplateResponse(req, "customer/claim.html", {"c": c, "edit": edit or not c["has_account"], "err": err,
                                                            "banks": BANKS, "ai_on": ai.available()})


BANKS = ["KB국민은행", "신한은행", "우리은행", "하나은행", "NH농협은행", "IBK기업은행", "카카오뱅크", "토스뱅크", "케이뱅크",
         "SC제일은행", "씨티은행", "부산은행", "iM뱅크(대구)", "경남은행", "광주은행", "전북은행", "제주은행", "수협은행",
         "우체국", "새마을금고", "신협", "산업은행"]


@app.post("/account")
def save_account(req: Request, bank: str = Form(""), account: str = Form("")):
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    acc = "".join(ch for ch in account if ch.isdigit() or ch == "-").strip("-")
    if not bank or len(_digits(acc)) < 8:
        return RedirectResponse("/claim?edit=1&err=계좌번호를+확인해+주세요", 303)
    db.save_account(c["id"], bank, acc)
    return RedirectResponse("/claim", 303)


DOC_LABELS = {"photos": "서류 사진", "detail": "진료비 세부내역서", "receipt": "진료비 영수증", "pharm": "약국 영수증(약봉투)", "etc": "기타 서류"}


@app.post("/claim")
async def submit_claim(req: Request, visit: str = Form("통원"), memo: str = Form(""),
                       hospital: str = Form(""), visit_date: str = Form(""), hospital_level: str = Form("의원"),
                       hosp_total: str = Form(""), noncovered: str = Form(""), pharmacy: str = Form(""),
                       action: str = Form("estimate"), sub_id: str = Form(""),
                       receipt: list[UploadFile] = File(default=[]), detail: list[UploadFile] = File(default=[]),
                       pharm: list[UploadFile] = File(default=[]), etc: list[UploadFile] = File(default=[]),
                       photos: list[UploadFile] = File(default=[]), illness: str = Form(""),
                       ct_name: str = Form(""), ct_rrn: str = Form(""), ct_rel: str = Form(""), sign: str = Form(""),
                       my_rrn: str = Form("")):
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    if not c.get("has_rrn"):          # 관리 화면에 주민번호가 없는 고객 → 청구 화면에서 받아서 저장
        mr = _digits(my_rrn)
        if len(mr) != 13:
            return RedirectResponse("/claim?err=청구서에+들어갈+본인+주민등록번호+13자리를+넣어+주세요", 303)
        if db.birth_from_rrn(mr) != c["birth"]:
            return RedirectResponse("/claim?err=주민등록번호+앞자리가+생년월일과+달라요.+다시+확인해+주세요", 303)
    sub_id = sub_id[:64]
    if action == "send" and _done_get(sub_id):      # 이미 보낸 청구를 다시 보내기로 누른 경우
        return RedirectResponse(_done_get(sub_id), 303)
    docs = []
    for key, ups in (("photos", photos), ("detail", detail), ("receipt", receipt), ("pharm", pharm), ("etc", etc)):
        for i, u in enumerate(ups):
            if u and u.filename:
                data = await u.read()
                if data:
                    docs.append((u.filename, data, f"{DOC_LABELS[key]} {i + 1}"))
    if not docs:
        return RedirectResponse("/claim?err=서류+사진을+한+장+이상+올려+주세요", 303)
    if sum(len(d[1]) for d in docs) > 40 * 1024 * 1024:
        return RedirectResponse("/claim?err=사진+용량이+너무+커요.+장수를+줄여+주세요", 303)
    tot, non = int(_digits(hosp_total) or 0), int(_digits(noncovered) or 0)
    non = min(non, tot) if tot else non
    typed = {"hospital": hospital.strip(), "visit_date": visit_date.strip(), "hospital_level": hospital_level,
             "covered": max(tot - non, 0), "noncovered": non, "pharmacy": int(_digits(pharmacy) or 0), "edited": True}
    if typed["covered"] or typed["noncovered"] or typed["pharmacy"] or not ai.available():
        read = typed  # 고객이 영수증 금액을 직접 넣은 경우 (AI 키가 없으면 항상 이 방식)
    else:
        read = ai.read_medical([(n, d) for n, d, _ in docs]) or typed
        read["edited"] = False
    ct = None
    ct_name, ct_d = " ".join(ct_name.split())[:20], _digits(ct_rrn)
    if ct_name or ct_d:
        if not ct_name or len(ct_d) != 13:
            return RedirectResponse("/claim?err=계약자+이름과+주민등록번호+13자리를+확인해+주세요", 303)
        ct = {"name": ct_name, "rrn": ct_d, "rel": ct_rel if ct_rel in ("배우자", "부모", "자녀", "형제자매", "기타") else ""}
    visit = visit if visit in ("통원", "입원", "수술") else "통원"
    if not c.get("has_rrn"):
        db.save_rrn(c["id"], _digits(my_rrn))
    tok = temp_put({"cid": c["id"], "sign": claimpdf.clean_sign(sign), "visit": visit, "illness": " ".join(illness.split())[:200], "memo": memo.strip()[:500], "ct": ct,
                    "docs": docs, "read": read, "sub": sub_id})
    if action == "send":  # 예상 금액 확인 없이 바로 청구
        return _do_send(req, c, tok)
    return RedirectResponse(f"/estimate/{tok}", 303)


def _claim_insurers(c, visit):
    names = []
    s = _silson_insurer(c)
    if s:
        names.append(s)
    if visit == "수술":
        for cv in c["coverages"]:
            if cv["item"] in ("상해수술비", "질병수술비", "종수술비 (1~5종 최대)") and report.to_num(cv["amount"]):
                if cv.get("parts"):
                    names += [p["insurer"] for p in cv["parts"] if report.to_num(p.get("amount"))]
                elif cv["insurer"]:
                    names.append(cv["insurer"])
    out = []
    for n in names:
        if n in claimpdf.INSURER_NAMES and n not in out:
            out.append(n)
    return out


def _calc(c, t):
    r = t["read"]
    covered, non, ph = int(r.get("covered") or 0), int(r.get("noncovered") or 0), int(r.get("pharmacy") or 0)
    if not (covered or non or ph):
        return None, []
    visit = "입원" if (t["visit"] == "입원" or r.get("visit_type") == "입원") else "통원"
    level = r.get("hospital_level") or "의원"
    if level == "상급종합병원":
        level = "종합병원"
    return est.estimate(c["gen"], visit, level, covered, non, ph)


@app.get("/estimate/{tok}", response_class=HTMLResponse)
def page_estimate(req: Request, tok: str):
    c = _need_customer(req)
    t = temp_get(tok)
    if not c or not t or t["cid"] != c["id"]:
        return RedirectResponse("/claim?err=시간이+지나+다시+올려+주세요", 303)
    total, lines = _calc(c, t)
    extra = []
    if t["visit"] == "수술":
        for cv in c["coverages"]:
            if cv["item"] in ("질병수술비", "상해수술비") and report.to_num(cv["amount"]):
                ins = ", ".join(p["insurer"] for p in cv["parts"]) if cv.get("parts") else cv["insurer"]
                extra.append((cv["item"], report.show(cv["amount"]), ins))
    ins = t.get("insurers") or _claim_insurers(c, t["visit"])
    return T.TemplateResponse(req, "customer/estimate.html", {
        "c": c, "t": t, "tok": tok, "r": t["read"], "total": total, "lines": lines, "extra": extra,
        "insurers": ins, "silson": _silson_insurer(c), "ai_on": ai.available()})


@app.post("/estimate/{tok}")
def fix_estimate(req: Request, tok: str, hospital: str = Form(""), visit_date: str = Form(""),
                 hospital_level: str = Form("의원"), hosp_total: str = Form("0"), noncovered: str = Form("0"),
                 pharmacy: str = Form("0")):
    c = _need_customer(req)
    t = temp_get(tok)
    if not c or not t or t["cid"] != c["id"]:
        return RedirectResponse("/claim", 303)
    tot, non = int(_digits(hosp_total) or 0), int(_digits(noncovered) or 0)
    non = min(non, tot) if tot else non
    t["read"].update(hospital=hospital, visit_date=visit_date, hospital_level=hospital_level,
                     covered=max(tot - non, 0), noncovered=non,
                     pharmacy=int(_digits(pharmacy) or 0), edited=True)
    return RedirectResponse(f"/estimate/{tok}#result", 303)


@app.post("/send/{tok}")
def send_claim(req: Request, tok: str):
    c = _need_customer(req)
    if c and _done_get(tok):
        return RedirectResponse(_done_get(tok), 303)
    t = temp_get(tok)
    if not c or not t or t["cid"] != c["id"]:
        return RedirectResponse("/claim?err=시간이+지나+다시+올려+주세요", 303)
    return _do_send(req, c, tok)


def _contact_lines(insurers):
    out = []
    for n in insurers:
        k = db.claim_contact(n)
        tel = k["tel"] or "번호 없음"
        if k["fax"]:
            out.append(f"· {n}: 팩스 {k['fax']} 로 바로 접수 (문의 ☎ {tel})")
        elif k["need_call"]:
            out.append(f"· {n}: ☎ {tel} 전화해서 팩스번호 받기" + (f" ({k['how']})" if k["how"] else ""))
        else:
            out.append(f"· {n}: ☎ {tel}")
    return out or ["· 청구할 보험사 없음"]


def _fax_lines(insurers, name=""):
    """메일 본문: 보험사마다 첨부 파일 이름 + 청구 팩스 (없으면 받는 방법)"""
    out = []
    for n in insurers:
        k = db.claim_contact(n)
        tel = k["tel"] or "번호 없음"
        if k["fax"]:
            how = f"팩스 {k['fax']}" + (f" ({k['how']})" if k["how"] else "") + f" · 문의 ☎ {tel}"
        elif k["how"]:
            how = f"팩스번호 받기: ☎ {tel} · {k['how']}"
        else:
            how = f"팩스번호 없음 · ☎ {tel} 로 확인"
        out.append(f"· {n}" + (f" ({name}_{n}_청구서.pdf)" if name else "") + f"\n    {how}")
    return out


def _claim_phone(full):
    """청구서 전화번호 칸: 기본은 고객 번호. 관리자 설정에서 '내 번호로 받기'를 켜면 담당자 번호.
    고객 번호가 등록돼 있지 않으면 빈칸 대신 담당자 번호를 넣음."""
    mine = bool(db.get_setting("claim_phone_mine"))
    if mine or not _digits(full.get("c_phone") if full.get("minor") else full.get("phone")):
        return ADVISOR.get("phone", "")
    return ""


def _claim_cust(full):
    """청구서에 채울 고객 정보"""
    return dict(name=full["name"], rrn=full["rrn"], phone=full["phone"], address=full["address"],
                bank=full["bank"], account=full["account"], minor=bool(full["minor"]), c_name=full["c_name"],
                c_rrn=full["c_rrn"], c_phone=full["c_phone"], c_address=full["c_address"], relation=full["relation"],
                advisor_phone=_claim_phone(full))


def _do_send(req, c, tok):
    t = temp_get(tok)
    full = db.get_customer(c["id"], secrets=True)
    total, lines = _calc(c, t)
    r = t["read"]
    insurers = _claim_insurers(c, t["visit"])
    cust = _claim_cust(full)
    cust["sign"] = t.get("sign")      # 고객이 청구 화면에서 한 서명 (저장 안 함)

    ct = t.get("ct")
    if ct:   # 이번 청구만 계약자가 다름 → 청구서 계약자 칸
        cust.update(ct_name=ct["name"], ct_rrn=ct["rrn"])
    ct_txt = (f"{ct['name']}" + (f" ({ct['rel']})" if ct.get("rel") else "") + f" {ct['rrn'][:6]}-{ct['rrn'][6]}******") if ct else ""
    rrn = full["rrn"]
    rrn_mask = f"{rrn[:6]}-{rrn[6]}******" if len(rrn) >= 7 else "(관리 화면에 주민번호 없음)"
    visit_txt = " ".join(x for x in [r.get("visit_date") or "", r.get("hospital") or "", t["visit"]] if x)
    src = "고객 입력" if r.get("edited") else "AI가 읽음"
    _cv, _nc, _ph = int(r.get("covered") or 0), int(r.get("noncovered") or 0), int(r.get("pharmacy") or 0)
    amt_txt = (f"({src}) 병원비 {_cv + _nc:,}원 (비급여 {_nc:,}원) / 약제비 {_ph:,}원" if (_cv or _nc or _ph)
               else "금액 없음 (서류 확인 필요)")
    gen_src = f"가입일 {full['silson_date']} 기준" if full.get("gen_auto") and full.get("silson_date") else "직접 지정"
    est_txt = f"약 {total:,}원 ({full['gen']} 실손, {gen_src})" if total is not None else "계산 못함"
    acc_txt = f"{full['bank']} {full['account']} (예금주 {full['name']})" if full["account"] else "미등록"
    received = datetime.datetime.now().strftime("%Y.%m.%d %H:%M")
    summary = {"name": full["name"], "received": received, "rows": [
        ("고객", f"{full['name']} ({rrn_mask})"), ("연락처", full["phone"] or "-"), ("입금 계좌", acc_txt),
        ("청구 보험사", ", ".join(insurers) or "가입보험 정보 없음"), *([("계약자 (본인과 다름)", ct_txt)] if ct else []), ("어떤 진료", t.get("illness") or "-"), ("진료", visit_txt or "-"),
        ("영수증 금액", amt_txt), ("예상 청구금액", est_txt), ("고객 메모", t["memo"] or "-")]}
    warn = []
    if not rrn:
        warn.append("주민번호가 관리 화면에 없어 청구서 주민번호 칸이 비어 있습니다.")
    if not insurers:
        warn.append("청구할 보험사를 찾지 못해 청구서 없이 서류만 묶었습니다. 관리 화면에서 가입보험(실손 여부)을 확인해 주세요.")
    if insurers and not content.ready():
        warn.append("이 앱이 아직 청구서 양식을 받지 못해 보험사 청구서 없이 서류만 묶었습니다. 관리자 화면에서 설치 코드를 넣으면 양식을 받고, 청구 관리의 '다른 보험사 청구서 받기'로 청구서를 다시 받을 수 있어요.")
    try:
        pdf = claimpdf.build_claim_pdf(summary, cust, insurers, t["docs"])
    except Exception as e:
        print("PDF 만들기 실패:", e)
        warn.append(f"청구서 PDF를 만들지 못해 원본 사진만 첨부했습니다 ({e}).")
        pdf = None
    ill = t.get("illness") or ""
    subject = (f"[보험금 청구] {full['name']} · {'실손 ' if insurers else ''}{t['visit']}" + (f" · {ill[:20]}" if ill else "") + " · " +
               (f"예상 {total:,}원" if total is not None else "금액 확인 필요"))
    body = "\n".join([
        f"고객: {full['name']} ({rrn_mask})",
        f"연락처: {full['phone'] or '-'}",
        f"입금 계좌: {acc_txt}",
        *([f"계약자 (본인과 다름): {ct_txt}"] if ct else []),
        f"어떤 진료: {ill or '-'}",
        f"진료: {visit_txt or '-'}",
        f"영수증 금액: {amt_txt}",
        f"예상 청구금액: {est_txt}",
        f"청구 보험사: {', '.join(insurers) or '-'}",
        f"고객 메모: {t['memo'] or '-'}",
        "", *(["확인 필요: " + w for w in warn]),
        "", "[보험사 접수]", *_contact_lines(insurers),
        "", "첨부 PDF: 보험사별 청구서·동의서 + 고객이 올린 서류",
        ("서명란에는 고객이 앱에서 한 서명을 넣었고, " if cust.get("sign") else "서명란과 ") + "사고 내용(질병/상해, 사고일시, 경위, 진단명, 병원명)은 비워 두었습니다.",
        "예상 금액은 영수증 금액과 실손 세대로 계산한 값으로, 실제 지급액과 다를 수 있습니다.",
    ])
    if pdf:
        atts = [(f"{full['name']}_청구서류.pdf", pdf, "application/pdf")]
    else:
        atts = [(n, d, "application/pdf" if n.lower().endswith(".pdf") else "image/jpeg") for n, d, _ in t["docs"]]
    kid = t.get("kid")
    if not kid:
        try:   # 메일 성공 여부와 상관없이 청구 관리에 먼저 남김 (다시 보내기 땐 같은 기록을 씀)
            vlab = f"{ill[:40]} ({t['visit']})" if ill else t["visit"]
            kid = db.add_claim(c["id"], " ".join(x for x in [r.get("visit_date") or "", vlab] if x), ", ".join(insurers),
                               total, len(t["docs"]))
            t["kid"] = kid
        except Exception as e:
            print("청구 기록 실패:", e)
    try:
        mailer.send(subject, body, atts)
    except Exception as e:
        print("메일 발송 실패:", e)
        if kid:
            db.set_claim_mail(kid, f"메일 실패 ({type(e).__name__})")
        resp = T.TemplateResponse(req, "customer/sent.html", {"c": c, "ok": False, "tok": tok}, status_code=500)
        resp.headers["X-Retry-Tok"] = tok
        return resp
    if kid:
        db.set_claim_mail(kid, "")
    push.send("admin", f"새 청구 · {full['name']}", (", ".join(insurers) or "보험사 확인 필요") + f" · 서류 {len(t['docs'])}장",
              "/admin/claims", tag=f"claim{kid}")
    TEMP.pop(tok, None)  # 발송 후 서류 즉시 삭제
    url = f"/sent?k={kid}" if kid else "/sent"
    DONE[tok] = (url, time.time())
    if t.get("sub"):
        DONE[t["sub"]] = (url, time.time())
    return RedirectResponse(url, 303)


@app.get("/sent", response_class=HTMLResponse)
def page_sent(req: Request, k: int = 0):
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    kk = next((x for x in db.list_claims(c["id"]) if x["id"] == k), None)
    return T.TemplateResponse(req, "customer/sent.html", {"c": c, "ok": True, "k": kk, "needs": db.claim_needs(kk) if kk else []})


@app.post("/claims/{kid}/fax")
def claim_fax(req: Request, kid: int, insurer: str = Form(""), fax: str = Form(""), back: str = Form("/claims")):
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    kk = next((x for x in db.list_claims(c["id"]) if x["id"] == kid), None)
    d = _digits(fax)
    dest = back if back in ("/claims", f"/sent?k={kid}") else "/claims"
    if not kk or insurer not in [n["name"] for n in db.claim_needs(kk)] or not (8 <= len(d) <= 12):
        return RedirectResponse(dest + ("&" if "?" in dest else "?") + "faxerr=1#fax", 303)
    pretty = f"{d[:4]}-{d[4:7]}-{d[7:]}" if d.startswith("0505") and len(d) == 11 else (
        f"{d[:2]}-{d[2:-4]}-{d[-4:]}" if d.startswith("02") else f"{d[:3]}-{d[3:-4]}-{d[-4:]}")
    db.set_claim_fax(kid, insurer, pretty)
    try:
        mailer.send(f"[청구 팩스번호] {c['name']} · {insurer} {pretty}",
                    f"{c['name']} 님이 {insurer}에서 받은 팩스번호를 보냈어요.\n\n{insurer} 팩스: {pretty}\n"
                    f"청구일: {kk['created_at']}\n\n관리자 화면 > 청구 관리에서도 볼 수 있어요.\n{str(req.base_url).rstrip('/')}/admin/claims", [])
    except Exception as e:
        print("팩스번호 알림 메일 실패:", e)
    return RedirectResponse(dest + ("&" if "?" in dest else "?") + "faxok=1#fax", 303)


@app.get("/claims", response_class=HTMLResponse)
def page_claims(req: Request):
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    ks = db.list_claims(c["id"])
    for x in ks:
        x["needs"] = db.claim_needs(x) if x["status"] in ("접수", "서류 보완") else []
    return T.TemplateResponse(req, "customer/claims.html", {"c": c, "claims": ks, "steps": ["접수", "보험사 청구", "지급 완료"],
                                                             "faxok": req.query_params.get("faxok"), "faxerr": req.query_params.get("faxerr")})


@app.get("/sw.js")
def service_worker():
    js = ("self.addEventListener('install',e=>self.skipWaiting());"
          "self.addEventListener('activate',e=>self.clients.claim());"
          # 글꼴 파일은 한 번 받으면 폰에 저장해 두고 바로 씀 (글씨가 늦게 바뀌지 않게)
          "self.addEventListener('fetch',e=>{const u=new URL(e.request.url);"
          "if(e.request.method!=='GET'||u.origin!==location.origin||!u.pathname.startsWith('/static/fonts/')||!u.pathname.endsWith('.woff2'))return;"
          "e.respondWith(caches.open('fonts-v1').then(c=>c.match(e.request).then(hit=>hit||fetch(e.request).then(r=>{if(r.ok)c.put(e.request,r.clone());return r}))))});"
          # 폰 알림 받기 · 누르면 해당 화면 열기
          "self.addEventListener('push',e=>{let d={};try{d=e.data.json()}catch(_){d={title:'알림',body:e.data?e.data.text():''}}"
          "e.waitUntil(self.registration.showNotification(d.title||'내 보험',{body:d.body||'',icon:'/static/jk-icon-192.png',"
          "badge:'/static/jk-icon-192.png',tag:d.tag||undefined,renotify:!!d.tag,data:{url:d.url||'/'}}))});"
          "self.addEventListener('notificationclick',e=>{e.notification.close();const u=(e.notification.data&&e.notification.data.url)||'/';"
          "e.waitUntil(clients.matchAll({type:'window',includeUncontrolled:true}).then(ws=>{for(const w of ws){"
          "if(new URL(w.url).pathname===u.split('#')[0].split('?')[0]&&'focus' in w)return w.focus()}return clients.openWindow(u)}))});")
    return Response(js, media_type="application/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/push/key")
def push_key():
    return {"key": push.public_key()}


@app.post("/push/sub")
async def push_sub(req: Request):
    try:
        j = await req.json()
        sub, who = j["sub"], j.get("who")
        ep, p256, auth = sub["endpoint"], sub["keys"]["p256dh"], sub["keys"]["auth"]
    except Exception:
        return Response('{"ok":false}', 400, media_type="application/json")
    if not (isinstance(ep, str) and ep.startswith("https://") and len(ep) < 1000 and isinstance(p256, str) and isinstance(auth, str)):
        return Response('{"ok":false}', 400, media_type="application/json")
    if who == "admin":
        if not _admin(req):
            return Response('{"ok":false}', 403, media_type="application/json")
        tag = "admin"
    else:
        c = _need_customer(req)
        if not c:
            return Response('{"ok":false}', 403, media_type="application/json")
        tag = f"c{c['id']}"
    db.add_sub(tag, ep, p256[:200], auth[:100])
    return {"ok": True}


@app.post("/push/unsub")
async def push_unsub(req: Request):
    try:
        j = await req.json(); ep, who = j["endpoint"], j.get("who")
    except Exception:
        return Response('{"ok":false}', 400, media_type="application/json")
    if who == "admin" and _admin(req):
        db.del_sub(ep, "admin")
    elif _need_customer(req):
        db.del_sub(ep, f"c{_need_customer(req)['id']}")
    return {"ok": True}


@app.post("/admin/push/test")
def admin_push_test(req: Request):
    if not _admin(req):
        return Response(status_code=403)
    n = push.send("admin", "알림이 잘 와요 👍", "새 청구·상담 요청이 들어오면 이렇게 알려 드려요.", "/admin/sales", wait=True)
    return {"ok": True, "n": n}


# =================== 관리 화면 ===================

def _admin(req):
    return req.session.get("admin") is True


@app.get("/admin", response_class=HTMLResponse)
def admin_home(req: Request, q: str = "", f: str = ""):
    if not _admin(req):
        return T.TemplateResponse(req, "admin/login.html", {"error": None})
    rows = []
    dups = db.dup_groups()
    memos = db.last_memos()
    pushed = db.push_whos()
    for cu in db.list_customers(q):
        cu = dict(cu, name=cu.get("name") or "(이름 없음)", birth=str(cu.get("birth") or ""), gen=cu.get("gen") or "")
        try:
            full = db.get_customer(cu["id"])
            g, counts, _ = report.build_report(full["coverages"])
            acc, rrn, bad = full["has_account"], full["has_rrn"], ""
        except Exception as e:      # 한 고객 자료가 이상해도 목록은 열리게
            print("고객 목록 오류", cu["id"], repr(e))
            counts, acc, rrn, bad = {"충분": 0, "부족": 0, "없음": 0}, False, False, f"{type(e).__name__}: {str(e)[:80]}"
        rows.append(dict(cu, counts=counts, has_account=acc, has_rrn=rrn, bad=bad,
                         need=counts["부족"] + counts["없음"] > 0, dup=dups.get(cu["id"], 0), memo=memos.get(cu["id"]),
                         push=f"c{cu['id']}" in pushed))
    stats = {"all": len(rows), "never": sum(not r.get("last_seen") for r in rows), "noacc": sum(not r["has_account"] for r in rows),
             "nopush": sum(not r["push"] for r in rows)}
    if f == "never":
        rows = [r for r in rows if not r.get("last_seen")]
    elif f == "noacc":
        rows = [r for r in rows if not r["has_account"]]
    elif f == "nopush":
        rows = [r for r in rows if not r["push"]]
    return T.TemplateResponse(req, "admin/customers.html", {"rows": rows, "q": q, "f": f, "stats": stats, "nav": "customers"})


@app.post("/admin/login")
def admin_login(req: Request, password: str = Form("")):
    ip = "admin:" + _ip(req)
    real = os.environ.get("ADMIN_PASSWORD", "")
    if _blocked(ip, 5) or _blocked("admin:*", 20):   # 한 곳에서 5번, 여러 곳 합쳐 20번 틀리면 10분 잠금
        return T.TemplateResponse(req, "admin/login.html", {"error": "시도가 많아 10분 뒤에 다시 해 주세요."}, status_code=429)
    if not real or not secrets.compare_digest(password, real):
        FAILS[ip].append(time.time())
        FAILS["admin:*"].append(time.time())
        msg = "비밀번호가 맞지 않아요." if real else "서버에 ADMIN_PASSWORD가 설정되지 않았어요. 배포 안내서를 확인해 주세요."
        return T.TemplateResponse(req, "admin/login.html", {"error": msg}, status_code=401)
    req.session.clear()
    req.session["admin"] = True
    return RedirectResponse("/admin", 303)


@app.get("/admin/logout")
def admin_logout(req: Request):
    req.session.pop("admin", None)
    return RedirectResponse("/admin", 303)


def _edit_ctx(c):
    groups, counts, extras = report.build_report(c["coverages"])
    if extras:
        groups.append({"name": report.EXTRA_GRP, "rows": [dict(x, verdict="기타", rec_txt="") for x in extras]})
    return {"c": c, "groups": groups, "counts": counts, "insurers": claimpdf.INSURER_NAMES, "nav": "customers",
            "gens": ["1세대", "2세대", "3세대", "4세대", "5세대"], "periods": db.GEN_PERIODS}


@app.get("/admin/customer/{cid}", response_class=HTMLResponse)
def admin_customer(req: Request, cid: str, saved: int = 0):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    if cid == "new":
        tpl = db.get_setting("template") or []
        c = {"id": "new", "name": "", "birth": "", "phone": "", "address": "", "gen": "4세대", "note": "", "bank": "",
             "minor": 0, "silson_date": "", "gen_auto": 1, "c_name": "", "c_phone": "", "c_address": "", "relation": "", "has_rrn": False,
             "has_account": False, "account_masked": "", "updated_at": "",
             "coverages": [dict(t, amount="", insurer="") for t in tpl], "policies": []}
    else:
        c = db.get_customer(int(cid))
        if not c:
            return RedirectResponse("/admin", 303)
    ctx = _edit_ctx(c)
    ctx["saved"] = saved
    ctx["waits"] = [(report.wait_auto(p, c["coverages"]), report.wait_info(p, c["coverages"])) for p in c["policies"]]
    ctx["today"] = report.today_kst().isoformat()
    ctx["memos"] = db.list_memos(c["id"]) if c["id"] != "new" else []
    ctx["claims"] = db.list_claims(c["id"]) if c["id"] != "new" else []
    ctx["dups"] = db.dup_of(c["id"] if c["id"] != "new" else 0, c["name"], c["birth"]) if c["name"] else []
    return T.TemplateResponse(req, "admin/edit.html", ctx)


@app.get("/admin/customer/{cid}/view")
def admin_view_as(req: Request, cid: int):
    """관리자가 그 고객의 앱 화면을 바로 열어 봄 (새 탭)"""
    if not _admin(req) or not db.get_customer(cid):
        return RedirectResponse("/admin", 303)
    req.session["cid"] = cid
    return RedirectResponse("/report", 303)


@app.get("/admin/customer/{cid}/rrn")
def admin_rrn(req: Request, cid: int):
    if not _admin(req):
        return Response(status_code=403)
    c = db.get_customer(cid, secrets=True)
    r = c["rrn"] if c else ""
    return {"rrn": f"{r[:6]}-{r[6:]}" if r else ""}


@app.post("/admin/customer/{cid}/meet")
def admin_meet(req: Request, cid: int, addr: str = Form("")):
    if not _admin(req):
        return Response('{"ok":false}', 401, media_type="application/json")
    if not db.get_customer(cid):
        return Response('{"ok":false}', 404, media_type="application/json")
    addr = " ".join(addr.split())[:200]
    db.set_meet_addr(cid, addr)
    import json as _j
    return Response(_j.dumps({"ok": True, "addr": addr}, ensure_ascii=False), media_type="application/json")


@app.post("/admin/customer/{cid}")
async def admin_save(req: Request, cid: str):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    form = await req.form()
    g = lambda k: (form.get(k) or "").strip()
    f = {k: g(k) for k in ("name", "birth", "phone", "address", "gen", "note", "bank", "c_name", "c_phone", "c_address", "relation", "silson_date", "meet_addr")}
    f["meet_addr"] = f["meet_addr"][:200]
    # 실손 세대: '자동'이면 가입일로 판정 (4세대→5세대 재가입처럼 예외는 직접 고르면 됨)
    if f["gen"] == "자동":
        f["gen_auto"] = 1
        f["gen"] = db.gen_from_date(f["silson_date"]) or "4세대"
    else:
        f["gen_auto"] = 0
    f["birth"] = _digits(f["birth"])[:8]
    f["minor"] = 1 if form.get("minor") else 0
    f["rrn"] = _digits(g("rrn"))[:13]
    f["c_rrn"] = _digits(g("c_rrn"))[:13]
    f["account"] = "".join(ch for ch in g("account") if ch.isdigit() or ch == "-").strip("-")
    if not f["name"] or len(f["birth"]) != 8:
        c = db.get_customer(int(cid)) if cid != "new" else None
        return RedirectResponse(f"/admin/customer/{cid}?saved=0", 303)
    new_id = db.save_customer(None if cid == "new" else int(cid), f)
    import json as _json
    covs = []
    n_rows = len(form.getlist("cv_item"))
    pad = lambda xs: list(xs) + [""] * (n_rows - len(xs))
    for grp, item, amt, rec, ins, pj in zip(pad(form.getlist("cv_grp")), form.getlist("cv_item"), pad(form.getlist("cv_amount")),
                                            pad(form.getlist("cv_rec")), pad(form.getlist("cv_ins")), pad(form.getlist("cv_parts"))):
        if item.strip():
            try:
                parts = [x for x in _json.loads(pj or "[]") if x.get("insurer") or x.get("amount")]
            except Exception:
                parts = []
            covs.append({"grp": grp.strip() or "기타", "item": item.strip(), "amount": amt.strip(), "recommended": rec.strip(),
                         "insurer": ins, "parts": parts})
    db.replace_coverages(new_id, covs)
    pols = []
    sil = set(form.getlist("pl_silson"))
    wshow = set(form.getlist("pl_wshow"))
    n_pl = len(form.getlist("pl_ins"))
    padp = lambda xs: list(xs) + [""] * (n_pl - len(xs))
    for i, (ins, prod, prem, jd, tm, mj, gm, gr) in enumerate(zip(form.getlist("pl_ins"), padp(form.getlist("pl_product")), padp(form.getlist("pl_premium")),
                                                      padp(form.getlist("pl_date")), padp(form.getlist("pl_term")),
                                                      padp(form.getlist("pl_mj")), padp(form.getlist("pl_gm")), padp(form.getlist("pl_gr")))):
        dg = lambda v: "".join(ch for ch in v if ch.isdigit())[:4]
        pols.append({"insurer": ins, "product": prod.strip(), "premium": prem.strip(), "is_silson": str(i) in sil,
                     "join_date": jd.strip(), "term": tm.strip(), "mj_days": dg(mj), "gm_months": dg(gm), "gm_rate": dg(gr),
                     **({"wait_off": "" if str(i) in wshow else "1"} if form.get("pl_wform") else {})})
    db.replace_policies(new_id, pols)
    return RedirectResponse(f"/admin/customer/{new_id}?saved=1", 303)


@app.post("/admin/customer/{cid}/delete")
def admin_delete(req: Request, cid: int):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    db.delete_customer(cid)
    return RedirectResponse("/admin", 303)


def _wait_events(cu, full, today):
    """영업 알림용: 보험마다 다가오는 끝나는 날 1건 + 최근 30일 안에 끝난 날"""
    out = []
    for p in full["policies"]:
        w = report.wait_dates(p, full["coverages"])
        if not w:
            continue
        ins = p.get("insurer", "")
        base = {"c": cu, "insurer": ins, "name": w["name"], "gr": w["gr"], "what": w["what"], "pid": p.get("id")}
        ends = [("면책", w["mj_end"]), ("감액", w["gm_end"])]
        nxt = next(((k, e) for k, e in ends if e and today < e), None)
        if nxt:
            later = w["gm_end"] if nxt[0] == "면책" and w["gm_end"] and w["gm_end"] > nxt[1] else None
            out.append(dict(base, kind=nxt[0], date=nxt[1], dday=(nxt[1] - today).days, done=False, later=later))
        for k, e in ends:
            if e and today - datetime.timedelta(days=30) <= e <= today:
                out.append(dict(base, kind=k, date=e, dday=(e - today).days, done=True, later=None))
    for x in out:
        x["msg"] = _wait_msg(cu, x)
        x["md"] = f"{x['date'].month}월 {x['date'].day}일"
    return out


def _wait_msg(cu, x):
    """면책·감액이 끝날 때(또는 끝난 뒤) 고객에게 보낼 안내 문자"""
    who = f"{cu['name']}님, 담당 {ADVISOR['name']} {ADVISOR['title']}입니다."
    d = x["date"]
    when = f"{d.month}월 {d.day}일"
    if x["kind"] == "면책":
        t = f"{who}\n{when}부터 {x['name']}의 {x['what']} 보장이 {'시작됐어요' if x['done'] else '시작돼요'}."
        if x.get("later"):
            last = x["later"] - datetime.timedelta(days=1)
            t += f"\n{last.year}년 {last.month}월 {last.day}일까지는 {x['gr']}%만 나오니 참고해 주세요."
        return t + "\n궁금한 점은 언제든 연락 주세요."
    return f"{who}\n{when}부터 {x['name']} 보장이 100%로 {'올라갔어요' if x['done'] else '올라가요'}.\n궁금한 점은 언제든 연락 주세요."


def _silson_events(cu, full, today):
    """영업 알림용 실손 재가입: 90일 안에 돌아옴 / 지났는데 실손 가입일이 그대로(최근 6개월)"""
    r = report.silson_rejoin(full.get("silson_date"), today)
    if not r:
        return []
    ins = next((p["insurer"] for p in full["policies"] if p.get("is_silson")), "")
    base = {"c": cu, "insurer": ins, "gen": full.get("gen") or db.gen_from_date(full.get("silson_date")), "years": r["years"]}
    who = f"{cu['name']}님, 담당 {ADVISOR['name']} {ADVISOR['title']}입니다."
    ins_t = f"{ins} 실손보험" if ins else "실손보험"
    out = []
    if (r["next"] - today).days <= 90:
        d = r["next"]
        out.append(dict(base, date=d, dday=(d - today).days, done=False,
                        msg=f"{who}\n가입하신 {ins_t}이 {d.month}월 {d.day}일에 재가입 시기가 돌아와요.\n"
                            f"재가입하면 그때 판매 중인 실손으로 바뀌어 보장 내용과 보험료가 달라져요. 미리 한번 같이 살펴봐요."))
    if r["last"] and (today - r["last"]).days <= 183:
        d = r["last"]
        out.append(dict(base, date=d, dday=(d - today).days, done=True,
                        msg=f"{who}\n{d.month}월 {d.day}일에 {ins_t} 재가입 시기가 지났어요.\n"
                            f"새 실손으로 바뀌면서 달라진 보장 내용을 한번 같이 확인해 봐요."))
    for x in out:
        x["md"] = f"{x['date'].year}년 {x['date'].month}월 {x['date'].day}일"
        x["iso"] = x["date"].strftime("%Y.%m.%d")
    return out


@app.post("/admin/silson/{cid}/rejoin")
async def admin_silson_rejoin(req: Request, cid: int):
    """재가입일이 지난 고객: 실손 가입일을 재가입한 날로 바꿔 새 세대 기준으로 계산"""
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    f = await req.form()
    d = (f.get("date") or "").strip()
    if db.get_customer(cid) and db.gen_from_date(d):
        db.set_silson(cid, d)
    return RedirectResponse("/admin/sales?rj=1#silson", 303)


@app.post("/admin/wait/{pid}/off")
def admin_wait_off(req: Request, pid: int):
    """영업 알림에서 바로 '면책·감액 표시 끄기' (고객 보장 화면에서 다시 켤 수 있음)"""
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    db.set_wait_off(pid, True)
    return RedirectResponse("/admin/sales?off=1#waits", 303)


@app.get("/admin/sales", response_class=HTMLResponse)
def admin_sales(req: Request, off: int = 0, rj: int = 0):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    import datetime as _dt
    today = report.today_kst()
    sang, pay, seen, old, waits, sil = [], [], [], [], [], []
    year_ago = (today - _dt.timedelta(days=365)).strftime("%Y-%m-%d")
    week_ago = (today - _dt.timedelta(days=7)).strftime("%Y-%m-%d")
    for cu in db.list_customers():
        full = db.get_customer(cu["id"])
        ns = report.next_sangryeong(cu["birth"], today)
        if ns and (ns[0] - today).days <= 60:
            sang.append(dict(c=cu, date=ns[0], dday=(ns[0] - today).days, now=ns[1], next=ns[2]))
        waits += _wait_events(cu, full, waitalert.today_kst())
        sil += _silson_events(cu, full, waitalert.today_kst())
        for p in full["policies"]:
            end = report.pay_end(p, cu["birth"])
            if not end:
                continue
            left = (end[0] - today.year) * 12 + (end[1] - today.month)
            if -3 <= left <= 6:
                v = int(report.to_num(p["premium"]) or 0)
                pay.append(dict(c=cu, p=p, end=f"{end[0]}.{end[1]:02d}", left=left, prem=f"{v:,}원" if v else "-"))
        if cu.get("updated_at") and cu["updated_at"] < year_ago:
            old.append(dict(cu, days=(today - _dt.date.fromisoformat(cu["updated_at"][:10])).days))
        if (cu.get("last_seen") or "") >= week_ago:
            seen.append(cu)
    sang.sort(key=lambda x: x["dday"])
    w_soon = sorted([x for x in waits if not x["done"] and x["dday"] <= 7], key=lambda x: x["dday"])
    w_later = sorted([x for x in waits if not x["done"] and x["dday"] > 7], key=lambda x: x["dday"])
    w_done = sorted([x for x in waits if x["done"]], key=lambda x: -x["dday"])
    waits = {"soon": w_soon, "later": w_later, "done": w_done, "n": len(waits)}
    sil = {"soon": sorted([x for x in sil if not x["done"]], key=lambda x: x["dday"]),
           "done": sorted([x for x in sil if x["done"]], key=lambda x: -x["dday"]), "n": len(sil)}
    pay.sort(key=lambda x: x["left"])
    seen.sort(key=lambda x: x["last_seen"], reverse=True)
    old.sort(key=lambda x: x["updated_at"])
    return T.TemplateResponse(req, "admin/sales.html", {"asks": db.list_asks(), "sang": sang, "pay": pay, "seen": seen, "old": old, "waits": waits, "off": off, "sil": sil, "rj": rj, "nav": "sales"})


@app.get("/admin/claims", response_class=HTMLResponse)
def admin_claims(req: Request, st: str = ""):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    every = db.list_claims()
    DONE = ("지급 완료", "부지급")
    counts = {"open": sum(1 for k in every if k["status"] not in DONE), "done": sum(1 for k in every if k["status"] in DONE),
              "all": len(every), **{x: sum(1 for k in every if k["status"] == x) for x in db.CLAIM_STATUS}}
    if st == "all":
        rows = every
    elif st == "done":
        rows = [k for k in every if k["status"] in DONE]
    elif st in db.CLAIM_STATUS:
        rows = [k for k in every if k["status"] == st]
    else:                                      # 처음엔 진행 중인 것만 (완료·부지급은 숨김)
        st, rows = "", [k for k in every if k["status"] not in DONE]
    mine = {}
    for k in rows:
        cid = k["customer_id"]
        if cid not in mine:
            cu = db.get_customer(cid) or {"policies": []}
            mine[cid] = [n for n in dict.fromkeys(p["insurer"] for p in cu["policies"] if p.get("insurer")) if n in claimpdf.INSURER_NAMES]
        done = [n.strip() for n in (k["insurers"] or "").split(",") if n.strip()]
        k["mine"] = [n for n in mine[cid] if n not in done]
        k["contacts"] = [db.claim_contact(n) for n in done]
        got = db.claim_faxes(k)
        for x in k["contacts"]:
            x["got"] = got.get(x["name"], "")
    return T.TemplateResponse(req, "admin/claims.html", {"nav": "claims", "rows": rows, "st": st, "counts": counts, "all_ins": claimpdf.INSURER_NAMES,
                                                         "sent": req.query_params.get("sent", ""), "sent_ins": req.query_params.get("ins", ""),
                                                         "sent_err": req.query_params.get("err", ""), "deleted": req.query_params.get("deleted", "")[:60],
                                                         "statuses": db.CLAIM_STATUS, "msgs": _status_msgs()})


@app.post("/admin/claims/{kid}")
async def admin_claim_update(req: Request, kid: int):
    if not _admin(req):
        return Response(status_code=403)
    f = await req.form()
    st = f.get("status") if f.get("status") in db.CLAIM_STATUS else "접수"
    paid = _digits(f.get("paid") or "")
    before = db.get_claim(kid)
    note = (f.get("note") or "").strip()[:200]
    db.update_claim(kid, st, int(paid) if paid else None, note)
    if before and before["status"] != st:      # 상태가 바뀌면 고객 폰에 알림
        ins = before.get("insurers") or "보험금"
        msg = {"보험사 청구": f"{ins} 청구를 접수했어요. 결과가 나오면 알려 드릴게요.",
               "서류 보완": f"{ins}에서 서류 보완을 요청했어요." + (f" {note}" if note else ""),
               "지급 완료": f"{ins} 보험금" + (f" {int(paid):,}원이" if paid else "이") + " 지급됐어요.",
               "부지급": f"{ins} 심사 결과가 나왔어요. 담당자가 자세히 안내해 드릴게요.",
               "접수": "청구서류를 확인하고 있어요."}.get(st, "")
        push.send(f"c{before['customer_id']}", f"청구 진행 상황 · {st}", msg, "/claims", tag=f"claim{kid}")
    return {"ok": True, "new": db.count_claims_new()}


# ---------- 팀원 설치 코드 ----------
_TEAM_HITS = {}


def _team_slow(req):
    """같은 곳에서 너무 자주 물어보면 막기 (코드 맞히기 방지)"""
    ip = (req.headers.get("x-forwarded-for") or (req.client.host if req.client else "")).split(",")[0].strip()
    now_t = time.time()
    hits = [t for t in _TEAM_HITS.get(ip, []) if now_t - t < 3600]
    hits.append(now_t); _TEAM_HITS[ip] = hits
    return len(hits) > 30


@app.post("/team/redeem")
@app.post("/team/check")
async def team_answer(req: Request):
    """팀원 앱이 묻는 곳 (팀장 앱에서만 답함)"""
    if update.is_team():
        return JSONResponse({"ok": False, "why": "none"}, status_code=404)
    if _team_slow(req):
        return JSONResponse({"ok": False, "why": "slow"}, status_code=429)
    try:
        j = await req.json()
    except Exception:
        j = {}
    return JSONResponse(teamcode.answer(j.get("code"), j.get("install"), req.url.path.endswith("redeem")))


@app.post("/team/content")
async def team_content(req: Request):
    """팀원 앱이 설치 코드로 확인받고 청구서 양식·안내 자료 묶음을 받아 가는 곳 (팀장 앱에서만)"""
    if update.is_team() or not content.is_source():
        return JSONResponse({"ok": False, "why": "none"}, status_code=404)
    if _team_slow(req):
        return JSONResponse({"ok": False, "why": "slow"}, status_code=429)
    try:
        j = await req.json()
    except Exception:
        j = {}
    a = teamcode.answer(j.get("code"), j.get("install"), False)
    if not a.get("ok"):
        return JSONResponse(a, status_code=403)
    zb, ver = content.bundle()
    return Response(zb, media_type="application/zip", headers={"X-Content-Version": ver})


@app.get("/admin/teamcodes", response_class=HTMLResponse)
def admin_teamcodes(req: Request):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    if update.is_team():
        return RedirectResponse("/admin/settings", 303)
    return T.TemplateResponse(req, "admin/teamcodes.html", {"nav": "settings", "codes": db.list_team_codes(),
                                                            "new": req.query_params.get("new", "")})


@app.post("/admin/teamcodes")
async def admin_teamcodes_do(req: Request):
    if not _admin(req) or update.is_team():
        return RedirectResponse("/admin", 303)
    f = await req.form()
    act, cid = f.get("act"), int(f.get("id") or 0)
    if act == "new":
        label = " ".join((f.get("label") or "").split())[:20]
        if not label:
            return RedirectResponse("/admin/teamcodes", 303)
        code = teamcode.new_code(); db.add_team_code(label, code)
        return RedirectResponse(f"/admin/teamcodes?new={code}", 303)
    if act == "off":
        db.set_team_code(cid, revoked=1)
    elif act == "on":
        db.set_team_code(cid, revoked=0)
    elif act == "del":
        db.delete_team_code(cid)
    return RedirectResponse("/admin/teamcodes", 303)


@app.get("/admin/activate", response_class=HTMLResponse)
def admin_activate(req: Request):
    """팀원 앱: 설치 코드 넣기 / 보안 강화 유예 중 코드 넣기 / 유예 끝 / 사용 중지 안내"""
    if not teamcode.needed():
        return RedirectResponse("/admin", 303)
    b = teamcode.blocked()
    g = teamcode.grace()
    if req.query_params.get("done"):
        return T.TemplateResponse(req, "admin/activate.html", {"state": "done", "later": req.query_params.get("done") == "later", "err": ""})
    if not b and not g:
        return RedirectResponse("/admin", 303)
    return T.TemplateResponse(req, "admin/activate.html", {"state": b or "grace", "grace": g, "err": req.query_params.get("err", "")})


@app.post("/admin/activate")
async def admin_activate_do(req: Request):
    if not teamcode.needed():
        return RedirectResponse("/admin", 303)
    b = teamcode.blocked()
    if b not in ("need", "expired") and not teamcode.grace():
        return RedirectResponse("/admin", 303)
    f = await req.form()
    ok, why = teamcode.activate(f.get("code") or "")
    if ok:
        return RedirectResponse("/admin/activate?done=" + ("later" if why == "later" else "1"), 303)
    return RedirectResponse(f"/admin/activate?err={why}", 303)


@app.get("/admin/claimform", response_class=HTMLResponse)
def admin_claimform(req: Request):
    """청구서 직접 만들기: 인적사항 붙여넣기 → 보험사 고르기 → 서명(선택) → 내 메일로 (아무것도 저장 안 함)"""
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    custs = [{"id": c["id"], "name": c["name"], "birth": c["birth"]} for c in db.list_customers()]
    return T.TemplateResponse(req, "admin/claimform.html", {"nav": "claims", "all_ins": claimpdf.INSURER_NAMES, "custs": custs,
                                                            "sent": req.query_params.get("sent", ""), "err": req.query_params.get("err", ""),
                                                            "rec": _digits(req.query_params.get("rec", ""))})


@app.post("/admin/claimform")
async def admin_claimform_send(req: Request):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    f = await req.form()
    name = " ".join((f.get("name") or "").split())[:20]
    rrn = _digits(f.get("rrn") or "")
    insurers = [n for n in claimpdf.INSURER_NAMES if n in f.getlist("ins")]
    full = db.get_customer(int(f.get("cid")), secrets=True) if (f.get("cid") or "").isdigit() else None
    if full and not rrn:
        rrn = _digits(full["rrn"] or "")
    if full and not name:
        name = full["name"]

    def bad(code):
        return RedirectResponse(f"/admin/claimform?err={code}", 303)
    if not content.ready():
        return bad("forms")
    if not name:
        return bad("name")
    if len(rrn) != 13 or rrn[6] not in "12345678":
        return bad("rrn")
    if not insurers:
        return bad("ins")
    phone = _digits(f.get("phone") or "") or (_digits(full["phone"] or "") if full else "")
    mine = (f.get("phone_mode") or "mine") != "cust" or len(phone) < 10
    bank = " ".join((f.get("bank") or "").split())[:20] or (full["bank"] if full else "")
    account = re.sub(r"[^0-9-]", "", f.get("account") or "")[:30] or (full["account"] if full else "")
    sign = claimpdf.clean_sign(f.get("sign") or "")
    cust = dict(name=name, rrn=rrn, phone=phone, address="", bank=bank, account=account, minor=False, c_name="", c_rrn="",
                c_phone="", c_address="", relation="", advisor_phone=_digits(ADVISOR.get("phone", "")) if mine else "", sign=sign)
    rrn_mask = f"{rrn[:6]}-{rrn[6]}******"
    acc_txt = f"{bank} {account} (예금주 {name})" if account else "비워 둠"
    phone_txt = "내 번호 " + ADVISOR.get("phone", "") if mine else f"고객 번호 {phone[:3]}-{phone[3:7]}-{phone[7:]}"
    summary = {"name": name, "received": datetime.datetime.now(__import__("zoneinfo").ZoneInfo("Asia/Seoul")).strftime("%Y.%m.%d %H:%M"), "rows": [
        ("고객", f"{name} ({rrn_mask})"), ("전화번호 칸", phone_txt), ("입금 계좌", acc_txt), ("청구 보험사", ", ".join(insurers)),
        ("서명", "받은 서명을 넣었어요" if sign else "비워 둠 (직접 서명)"), ("만든 곳", "관리자 화면에서 직접 만든 청구서")]}
    files, made, skipped = [], [], []          # 보험사마다 PDF 따로
    for ins in insurers:
        try:
            pdf = claimpdf.build_claim_pdf(dict(summary, rows=[r if r[0] != "청구 보험사" else ("청구 보험사", ins) for r in summary["rows"]]),
                                           cust, [ins], [])
        except Exception as e:
            print("청구서 만들기 실패:", ins, type(e).__name__)
            pdf = None
        if pdf:
            files.append((f"{name}_{ins}_청구서.pdf", pdf, "application/pdf")); made.append(ins)
        else:
            skipped.append(ins)
    if not files:
        return bad("pdf")
    memo = (f.get("memo") or "").strip()[:500]
    body = "\n".join([f"고객: {name} ({rrn_mask})", f"전화번호 칸: {phone_txt}", f"입금 계좌: {acc_txt}",
                      f"서명: {'넣었어요' if sign else '비워 둠'}", "",
                      f"[보험사별 청구서 · 접수 팩스] 첨부 {len(files)}개", *_fax_lines(made, name)] +
                     ([f"· {n}: 청구서 양식이 없어 만들지 못했어요" for n in skipped]) +
                     (["", "[메모]", memo] if memo else []) +
                     ["", "사고 내용(질병/상해, 사고일시, 경위, 진단명, 병원명)은 비워 두었습니다.",
                      "팩스번호는 인터넷 자료 기준이라 바뀌었을 수 있어요. 관리자 화면 '권장금액 · 보험사 번호'에서 고칠 수 있어요.",
                      "이 청구서는 앱에 저장되지 않아요."])
    ins_txt = made[0] + (f" 외 {len(made) - 1}곳" if len(made) > 1 else "")
    try:
        mailer.send(f"[청구서] {name} · {ins_txt}", body, files)
    except Exception as e:
        print("청구서 메일 실패:", type(e).__name__)
        return bad("mail")
    rec = ""
    if full and f.get("record") == "1":        # 고른 고객이면 청구 내역에 남김 → 고객 앱 "내 청구 내역" + 상태 알림
        visit = f.get("visit") if f.get("visit") in ("통원", "입원", "수술") else "통원"
        kid = db.add_claim(full["id"], visit, ", ".join(made), None, 0)
        db.update_claim(kid, "보험사 청구", None, "")
        push.send(f"c{full['id']}", "청구 진행 상황 · 보험사 청구", f"{', '.join(made)} 청구를 접수했어요. 결과가 나오면 알려 드릴게요.", "/claims", tag=f"claim{kid}")
        rec = f"&rec={kid}"
    return RedirectResponse(f"/admin/claimform?sent={urllib.parse.quote(name + ' · ' + ins_txt)}{rec}", 303)


@app.post("/admin/claims/{kid}/delete")
async def admin_claim_delete(req: Request, kid: int):
    """잘못 보냈거나 테스트로 보낸 청구 지우기 (확인 후)"""
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    f = await req.form()
    k = db.get_claim(kid)
    st = f.get("st") or ""
    st = st if st in ("done", "all") or st in db.CLAIM_STATUS else ""
    q = {"st": st} if st else {}
    if k and f.get("ok") == "1":
        db.delete_claim(kid)
        cu = db.get_customer(k["customer_id"]) or {}
        q["deleted"] = f"{cu.get('name') or '고객'}님 {(k.get('created_at') or '')[:10]} 청구"
    return RedirectResponse("/admin/claims" + ("?" + urllib.parse.urlencode(q) if q else ""), 303)


@app.post("/admin/claims/{kid}/extra")
async def admin_claim_extra(req: Request, kid: int):
    """다른 보험사 청구서: 고른 보험사 청구서·동의서를 고객 정보로 채워 담당자 메일로 (서류 사진은 저장하지 않아서 처음 청구 메일에 있음)"""
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    f = await req.form()
    ins = (f.get("insurer") or "").strip()
    k = db.get_claim(kid)
    back = (req.headers.get("referer") or "/admin/claims").split("#")[0]
    if not back.startswith(str(req.base_url)):
        back = "/admin/claims"
    back = re.sub(r"[?&](sent|ins|err)=[^&]*", "", back)
    join = "&" if "?" in back else "?"
    if not k or ins not in claimpdf.INSURER_NAMES:
        return RedirectResponse(f"{back}{join}sent={kid}&err=ins#k{kid}", 303)
    if not content.ready():
        return RedirectResponse(f"{back}{join}sent={kid}&err=forms#k{kid}", 303)
    full = db.get_customer(k["customer_id"], secrets=True)
    if not full:
        return RedirectResponse(f"{back}{join}sent={kid}&err=ins#k{kid}", 303)
    rrn = full["rrn"] or ""
    rrn_mask = f"{rrn[:6]}-{rrn[6]}******" if len(rrn) >= 7 else "(관리 화면에 주민번호 없음)"
    acc_txt = f"{full['bank']} {full['account']} (예금주 {full['name']})" if full["account"] else "미등록"
    first = (k["created_at"] or "")[:16].replace("-", ".")
    summary = {"name": full["name"], "received": datetime.datetime.now().strftime("%Y.%m.%d %H:%M"), "rows": [
        ("고객", f"{full['name']} ({rrn_mask})"), ("연락처", full["phone"] or "-"), ("입금 계좌", acc_txt),
        ("청구 보험사", ins), ("진료", k["visit"] or "-"),
        ("처음 청구", f"{first} · {k['insurers'] or '-'}"),
        ("서류 사진", f"{first}에 받은 청구 메일에 있어요 (사진은 서버에 저장하지 않아요)")]}
    try:
        pdf = claimpdf.build_claim_pdf(summary, _claim_cust(full), [ins], [])
    except Exception as e:
        print("추가 청구서 만들기 실패:", e)
        return RedirectResponse(f"{back}{join}sent={kid}&err=pdf#k{kid}", 303)
    body = "\n".join([f"고객: {full['name']} ({rrn_mask})", f"연락처: {full['phone'] or '-'}", f"입금 계좌: {acc_txt}",
                      f"진료: {k['visit'] or '-'}", f"추가로 청구할 보험사: {ins}", "",
                      "[보험사 접수]", *_contact_lines([ins]), "",
                      f"영수증·진단서 사진은 {first}에 받은 청구 메일에 있어요. 함께 보내 주세요.",
                      "서명란과 사고 내용(질병/상해, 사고일시, 경위, 진단명, 병원명)은 비워 두었습니다."])
    try:
        mailer.send(f"[추가 청구서] {full['name']} · {ins} · {(k['visit'] or '')[:30]}", body,
                    [(f"{full['name']}_{ins}_청구서.pdf", pdf, "application/pdf")])
    except Exception as e:
        print("추가 청구서 메일 실패:", e)
        return RedirectResponse(f"{back}{join}sent={kid}&err=mail#k{kid}", 303)
    names = [n.strip() for n in (k["insurers"] or "").split(",") if n.strip()]
    if ins not in names:
        db.set_claim_insurers(kid, ", ".join(names + [ins]))
    return RedirectResponse(f"{back}{join}sent={kid}&ins={urllib.parse.quote(ins)}#k{kid}", 303)


@app.post("/admin/customer/{cid}/memo")
async def admin_memo_add(req: Request, cid: int):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    f = await req.form()
    text = (f.get("text") or "").strip()[:1000]
    d = _digits(f.get("date") or "")
    at = f"{d[:4]}-{d[4:6]}-{d[6:8]} {datetime.datetime.now():%H:%M}" if len(d) == 8 else ""
    if text:
        db.add_memo(cid, text, at)
    return RedirectResponse(f"/admin/customer/{cid}#memo", 303)


@app.post("/admin/customer/{cid}/memo/{mid}/delete")
def admin_memo_delete(req: Request, cid: int, mid: int):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    db.delete_memo(mid)
    return RedirectResponse(f"/admin/customer/{cid}#memo", 303)


@app.get("/banner/img/{name}")
def banner_img(name: str):
    if name not in banner.files():
        return Response(status_code=404)
    return FileResponse(os.path.join(banner.DIR, name), headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/banner/view/{iid}", response_class=HTMLResponse)
def banner_view(req: Request, iid: str):
    c = _need_customer(req)
    adm = _admin(req)
    if not c and not adm:
        return RedirectResponse("/", 303)
    b = banner.get_item(iid)
    if not b or not b["doc"] or (not b["show"] and not adm):
        return RedirectResponse("/admin/banner" if adm and not c else "/report", 303)
    if not adm and req.headers.get("sec-purpose", "") != "prefetch":
        banner.click(iid)
    sms = re.sub(r"[^0-9]", "", ADVISOR.get("phone", ""))
    return T.TemplateResponse(req, "customer/banner_view.html", {"b": b, "c": c, "sms": sms})


ASK_AMOUNTS = ["30만원", "50만원", "100만원", "150만원", "아직 모르겠어요"]
ASK_PERIODS = ["7년 넣고 10년 뒤 찾기", "5년 넣기", "10년 넣기", "상담하면서 정하기"]
CHECK_REASONS = ["새로 가입한 보험이 빠졌어요", "금액이나 보험사가 달라요", "해지했거나 없는 보험이 있어요", "보험료가 달라요"]
ASK_WHEN = ["언제든 괜찮아요", "오전", "오후", "저녁"]


@app.get("/p/{name}", response_class=HTMLResponse)
def page_banner(req: Request, name: str, b: str = "", sent: str = "", err: str = ""):
    if name not in banner.PAGES:
        return RedirectResponse("/report", 303)
    c = _need_customer(req)
    adm = _admin(req)
    if not c and not adm:
        return RedirectResponse("/", 303)
    it = banner.get_item(b) if b else None
    if it and it["page"] == name and it["show"] and not adm and req.headers.get("sec-purpose", "") != "prefetch":
        banner.click(b)
    return _page(req, f"customer/p_{name}.html", {"c": c or {}, "sent": bool(sent), "err": err[:80], "amounts": ASK_AMOUNTS,
                                                              "periods": ASK_PERIODS, "whens": ASK_WHEN, "picks": CHECKUP_PICKS, "centers": CHECKUP_CENTERS,
                                                              "tel": re.sub(r"[^0-9]", "", ADVISOR.get("phone", ""))})


ASKS = defaultdict(list)


# 건강검진: 강서센터 선택 검사 (그룹, 고를 개수, 항목)
CHECKUP_PICKS = [("MRI", 1, ["뇌 MRI", "뇌 MRA"]),
                 ("CT", 2, ["저선량 폐 CT", "심장석회화 CT", "경추 CT", "요추 CT", "복부비만 CT"]),
                 ("초음파", 1, ["갑상선", "하복부 (남·여)", "경동맥", "유방 (여)"])]
CHECKUP_CENTERS = ["강서센터", "광명센터", "상담하면서 정하기"]

# 치과 할인 예약 문의: 병원, 받고 싶은 치료
DENTAL_CLINICS = ["마곡 바른약속치과", "강남 원치과", "상담하면서 정하기"]
DENTAL_CARE = ["임플란트", "충치 치료", "신경 치료", "크라운·인레이", "스케일링", "잇몸 치료", "교정", "미백", "검진만 받고 싶어요"]
DENTAL_IMPLANT = ["1개", "2개 이상", "아직 몰라요"]


@app.get("/benefits/dental", response_class=HTMLResponse)
def page_dental_ask(req: Request):
    """치과 할인 예약 문의 (병원 고르고 받을 치료 적어서 담당자에게)"""
    c = _need_customer(req)
    if not c:
        return RedirectResponse("/", 303)
    return T.TemplateResponse(req, "customer/dental_ask.html", {"c": c, "clinics": DENTAL_CLINICS, "cares": DENTAL_CARE,
                                                                "implants": DENTAL_IMPLANT, "whens": ASK_WHEN,
                                                                "tel": re.sub(r"[^0-9]", "", ADVISOR.get("phone", ""))})


@app.post("/ask")
async def post_ask(req: Request):
    f = await req.form()
    g = lambda k: (f.get(k) or "").strip() if isinstance(f.get(k) or "", str) else ""
    kind = g("kind") or "dollar"
    back = {"checkup": "/p/checkup", "dental": "/benefits/dental", "check": "/report/full"}.get(kind, "/p/dollar")
    c = _need_customer(req)
    js = "application/json" in req.headers.get("accept", "")
    if not c:
        return Response('{"ok":false,"err":"다시 로그인해 주세요."}', 401, media_type="application/json") if js else RedirectResponse("/", 303)
    def bad(msg):
        if js:
            import json as _j
            return Response(_j.dumps({"ok": False, "err": msg}, ensure_ascii=False), 400, media_type="application/json")
        return RedirectResponse(back + "?err=" + urllib.parse.quote(msg), 303)
    d = re.sub(r"[^0-9]", "", g("phone")) or re.sub(r"[^0-9]", "", c.get("phone") or "")
    if not re.fullmatch(r"01[0-9]{8,9}", d):
        return bad("연락받을 휴대폰 번호를 확인해 주세요.")
    when = g("when") if g("when") in ASK_WHEN else "언제든 괜찮아요"
    pretty = f"{d[:3]}-{d[3:-4]}-{d[-4:]}"
    note = g("note")[:300]
    base = str(req.base_url).rstrip("/")
    if kind == "checkup":
        center = g("center") if g("center") in CHECKUP_CENTERS else "상담하면서 정하기"
        picks = [x for x in f.getlist("pick") if isinstance(x, str)]
        lines = []
        if center == "강서센터":
            for grp, n, opts in CHECKUP_PICKS:
                got = [x for x in opts if x in picks]
                if len(got) != n:
                    return bad(f"강서센터는 {grp}를 {n}가지 골라 주세요.")
                lines.append(f"{grp}: {', '.join(got)}")
        date = g("date")[:10]
        if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            date = ""
        topic, subj = "건강검진 신청", f"[검진 신청] {c['name']}님 · {center}"
        detail = center + (" · " + " / ".join(lines) if lines else "") + (f" · 희망일 {date}" if date else "") + f" · 연락: {when}" + (f" · {note}" if note else "")
        body = (f"고객 앱에서 건강검진 신청이 들어왔어요.\n\n고객: {c['name']} ({c.get('birth', '')})\n연락처: {pretty}\n센터: {center}\n" +
                ("".join(f"  - {x}\n" for x in lines)) + (f"희망 날짜: {date}\n" if date else "") + f"편한 시간: {when}\n" +
                (f"남긴 말: {note}\n" if note else ""))
    elif kind == "dental":
        clinic = g("clinic") if g("clinic") in DENTAL_CLINICS else ""
        if not clinic:
            return bad("병원을 골라 주세요.")
        cares = [x for x in DENTAL_CARE if x in f.getlist("care")]
        if not cares and not note:
            return bad("받고 싶은 치료를 고르거나 불편한 곳을 적어 주세요.")
        imp = g("implant") if "임플란트" in cares and g("implant") in DENTAL_IMPLANT else ""
        date = g("date")[:10]
        if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            date = ""
        care_txt = ", ".join(x + (f" {imp}" if x == "임플란트" and imp else "") for x in cares)
        topic, subj = "치과 예약 문의", f"[치과 예약 문의] {c['name']}님 · {clinic}"
        detail = clinic + (f" · {care_txt}" if care_txt else "") + (f" · 희망일 {date}" if date else "") + f" · 연락: {when}" + (f" · {note}" if note else "")
        body = (f"고객 앱에서 치과 할인 예약 문의가 들어왔어요.\n\n고객: {c['name']} ({c.get('birth', '')})\n연락처: {pretty}\n병원: {clinic}\n" +
                (f"받고 싶은 치료: {care_txt}\n" if care_txt else "") + (f"희망 날짜: {date}\n" if date else "") + f"편한 시간: {when}\n" +
                (f"불편한 곳·남긴 말: {note}\n" if note else ""))
    elif kind == "check":
        reasons = [x for x in CHECK_REASONS if x in f.getlist("reason")]
        if not reasons and not note:
            return bad("다른 점을 고르거나 적어 주세요.")
        topic = "가입 내용 확인 요청"
        subj = f"[확인 요청] {c['name']}님 · " + (reasons[0] if reasons else "가입 내용") + (f" 외 {len(reasons) - 1}건" if len(reasons) > 1 else "")
        detail = ", ".join(reasons) + (" · " if reasons and note else "") + note
        body = (f"고객 앱에서 가입 내용 확인 요청이 들어왔어요.\n\n고객: {c['name']} ({c.get('birth', '')})\n연락처: {pretty}\n" +
                ("".join(f"  - {x}\n" for x in reasons)) + (f"고객이 적은 내용: {note}\n" if note else "") +
                f"\n고객 보장 화면 고치기: {str(req.base_url).rstrip('/')}/admin/customer/{c['id']}\n")
    else:
        amount = g("amount") if g("amount") in ASK_AMOUNTS else "아직 모르겠어요"
        period = g("period") if g("period") in ASK_PERIODS else "상담하면서 정하기"
        topic, subj = "달러종신 계산 요청", f"[상담 요청] {c['name']}님 · 달러종신 계산"
        detail = f"월 {amount} · {period} · 연락: {when}" + (f" · {note}" if note else "")
        body = (f"고객 앱에서 '내 상황으로 계산 받기' 요청이 들어왔어요.\n\n고객: {c['name']}\n연락처: {pretty}\n"
                f"한 달 금액: {amount}\n기간: {period}\n편한 시간: {when}\n" + (f"남긴 말: {note}\n" if note else ""))
    now_t = time.time()
    ASKS[c["id"]] = [t for t in ASKS[c["id"]] if now_t - t < 3600]
    if len(ASKS[c["id"]]) >= 5:
        return bad("요청이 이미 전달됐어요. 곧 연락드릴게요.")
    ASKS[c["id"]].append(now_t)
    db.add_ask(c["id"], topic, detail, pretty)
    push.send("admin", f"새 상담 요청 · {c['name']}", topic, "/admin/sales#asks")
    try:
        mailer.send(subj, body + f"\n관리자 화면 > 영업 알림에서도 볼 수 있어요.\n{base}/admin/sales", [])
    except Exception:
        pass
    if js:
        return Response('{"ok":true}', media_type="application/json")
    return RedirectResponse(back + "?sent=1", 303)


@app.post("/admin/asks/{aid}/done")
def admin_ask_done(req: Request, aid: int, undo: str = Form("")):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    db.set_ask_done(aid, not undo)
    return RedirectResponse("/admin/sales#asks", 303)


@app.post("/banner/hit/{iid}")
def banner_hit(req: Request, iid: str):
    b = banner.get_item(iid)
    if _need_customer(req) and not _admin(req) and b and b["show"]:
        banner.click(iid)
    return Response(status_code=204)


def _bn_back(msg="", err="", iid=""):
    q = {k: v for k, v in (("msg", msg), ("err", err), ("id", iid)) if v}
    return RedirectResponse("/admin/banner?" + urllib.parse.urlencode(q), 303)


@app.get("/admin/banner", response_class=HTMLResponse)
def admin_banner(req: Request, msg: str = "", err: str = "", id: str = ""):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    lst = banner.items()
    if id == "new" and len(lst) < banner.MAX_ITEMS:
        cur = None
    else:
        cur = next((x for x in lst if x["id"] == id), None) or (lst[0] if lst else None)
    if cur is None:
        cur = {"id": "", "on": True, "file": "", "link": "", "alt": "", "doc": [], "doc_title": "", "clicks": 0, "show": False, "page": ""}
    return T.TemplateResponse(req, "admin/banner.html", {"nav": "banner", "lst": lst, "b": cur, "max": banner.MAX_ITEMS, "pages": banner.PAGES,
                                                         "nshow": sum(1 for x in lst if x["show"]), "msg": msg, "err": err})


@app.post("/admin/banner")
async def admin_banner_save(req: Request):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    f = await req.form()
    iid = f.get("id") or ""
    up = f.get("image")
    data = await up.read() if up is not None and hasattr(up, "read") else b""
    docs = []
    for u in f.getlist("doc"):
        if hasattr(u, "read"):
            d = await u.read()
            if d:
                docs.append((u.filename or "", d))
    try:
        iid = banner.save(iid, f.get("on"), f.get("link"), f.get("alt"), data or None, docs, f.get("doc_title"), bool(f.get("doc_clear")), f.get("page") or "")
    except ValueError as e:
        return _bn_back(err=str(e), iid=iid or "new")
    return _bn_back("saved", iid=iid)


@app.post("/admin/banner/{iid}/{act}")
def admin_banner_act(req: Request, iid: str, act: str):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    if act == "remove":
        banner.remove(iid)
        return _bn_back("removed")
    if act in ("up", "down"):
        banner.move(iid, -1 if act == "up" else 1)
    elif act == "toggle":
        banner.toggle(iid)
    return _bn_back(iid=iid)


@app.get("/admin/backup", response_class=HTMLResponse)
def admin_backup(req: Request, msg: str = "", err: str = "", why: str = ""):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    return T.TemplateResponse(req, "admin/backup.html", {"nav": "backup", "last": db.get_setting("backup_last") or {},
                              "auto_at": db.get_setting("backup_auto_at") or "", "msg": msg, "err": err, "why": why[:40], "mail_to": mailer.MAIL_TO,
                              "mail_on": bool(os.environ.get("GMAIL_ADDRESS") and os.environ.get("GMAIL_APP_PASSWORD"))})


@app.get("/admin/backup/download")
def admin_backup_download(req: Request):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    name, data = backup.make_backup()
    return Response(data, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/admin/backup/email")
def admin_backup_email(req: Request):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    ok = backup.email_backup("직접 요청")
    return RedirectResponse("/admin/backup?" + ("msg=sent" if ok else "err=mail"), 303)


@app.post("/admin/mailtest")
def admin_mailtest(req: Request):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    if not (os.environ.get("GMAIL_ADDRESS") and os.environ.get("GMAIL_APP_PASSWORD")):
        return RedirectResponse("/admin/backup?err=mailset", 303)
    try:
        mailer.send("[보장관리] 메일 발송 테스트",
                    f"이 메일이 보이면 고객 청구·상담 요청 메일이 정상으로 와요.\n\n보낸 시각: {db.now()}\n받는 주소: {mailer.MAIL_TO}", [])
    except smtplib.SMTPAuthenticationError:
        return RedirectResponse("/admin/backup?err=mailauth", 303)
    except Exception as e:
        return RedirectResponse("/admin/backup?err=mailfail&why=" + urllib.parse.quote(type(e).__name__), 303)
    return RedirectResponse("/admin/backup?msg=mailok", 303)


@app.post("/admin/backup/restore")
async def admin_backup_restore(req: Request):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    form = await req.form()
    f = form.get("file")
    if form.get("confirm") != "되돌리기" or not f or not hasattr(f, "read"):
        return RedirectResponse("/admin/backup?err=confirm", 303)
    try:
        n = backup.restore(await f.read())
    except ValueError:
        return RedirectResponse("/admin/backup?err=file", 303)
    return RedirectResponse(f"/admin/backup?msg=restored{n}", 303)


@app.get("/admin/family", response_class=HTMLResponse)
def admin_family(req: Request):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    return T.TemplateResponse(req, "admin/family.html", {"rows": db.list_family(), "nav": "family"})


@app.get("/admin/family/{fid}/rrn")
def admin_family_rrn(req: Request, fid: int):
    if not _admin(req):
        return Response(status_code=403)
    f = db.get_family(fid, secrets=True)
    r = (f or {}).get("rrn") or ""
    return {"rrn": f"{r[:6]}-{r[6:]}" if r else ""}


@app.post("/admin/family/{fid}/register")
def admin_family_register(req: Request, fid: int):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    cid = db.register_family(fid)
    return RedirectResponse(f"/admin/customer/{cid}" if cid else "/admin/family", 303)


@app.post("/admin/family/{fid}/done")
async def admin_family_done(req: Request, fid: int):
    if not _admin(req):
        return Response(status_code=403)
    form = await req.form()
    db.set_family_done(fid, form.get("done") == "1")
    return {"ok": True, "new": db.count_family_new()}


@app.post("/admin/family/{fid}/delete")
def admin_family_delete(req: Request, fid: int):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    db.delete_family(fid)
    return RedirectResponse("/admin/family", 303)


@app.get("/admin/autofill", response_class=HTMLResponse)
def admin_autofill(req: Request, cid: int = 0):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    return T.TemplateResponse(req, "admin/autofill.html", {"customers": db.list_customers(), "cid": cid, "nav": "autofill",
                                                           "found": None, "ai_on": ai.available(), "error": None})


@app.post("/admin/autofill", response_class=HTMLResponse)
async def admin_autofill_run(req: Request, cid: str = Form(""), birth: str = Form(""), name: str = Form(""),
                             files: list[UploadFile] = File(default=[])):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    data = [(u.filename, await u.read()) for u in files if u and u.filename]
    base = {"customers": db.list_customers(), "nav": "autofill", "ai_on": ai.available(), "insurers": claimpdf.INSURER_NAMES}
    xl = [(n, d) for n, d in data if n.lower().endswith((".xlsx", ".xlsm", ".xls"))]
    if xl and (len(xl) > 1 or not cid):          # 여러 명(또는 고객을 안 고름) → 파일마다 이름을 읽어 한 번에 등록
        return _xl_batch_page(req, base, _xl_batch_read(xl))
    if xl:
        try:
            parsed = excel_import.parse(xl[0][1], claimpdf.INSURER_NAMES, db.get_setting("xl_learn") or {})
        except Exception as e:
            return T.TemplateResponse(req, "admin/autofill.html", dict(base, cid=0, found=None, error=f"엑셀을 읽지 못했어요: {e}"))
        for it in parsed["items"]:
            it["insurer"] = excel_import.norm_insurer(it["insurer"], claimpdf.INSURER_NAMES)
        for it in parsed["extras"]:
            it["insurer"] = excel_import.norm_insurer(it["insurer"], claimpdf.INSURER_NAMES)
        if cid == "new":
            name = name.strip() or parsed["name"]
            if not name:
                return T.TemplateResponse(req, "admin/autofill.html", dict(base, cid=0, found=None,
                                          error="엑셀에서 고객 이름을 찾지 못했어요. '새 고객 이름' 칸에 이름을 넣어 주세요."))
            if not _digits(birth):                 # 생년월일을 안 넣었으면 엑셀로 추정해서 확인 화면으로
                return _xl_batch_page(req, base, _xl_batch_read(xl))
            if len(_digits(birth)) != 8:
                return T.TemplateResponse(req, "admin/autofill.html", dict(base, cid=0, found=None,
                                          error="새 고객으로 만들려면 생년월일 8자리를 넣어 주세요."))
            target = {"new": True, "name": name, "birth": _digits(birth)}
        else:
            c = db.get_customer(int(cid or 0)) if (cid or "").isdigit() else None
            if not c:
                return T.TemplateResponse(req, "admin/autofill.html", dict(base, cid=0, found=None, error="고객을 골라 주세요."))
            target = {"new": False, "id": c["id"], "name": c["name"]}
        tok = temp_put({"kind": "excel", "parsed": parsed, "target": target})
        return T.TemplateResponse(req, "admin/autofill_excel.html", dict(base, p=parsed, tok=tok, target=target, fname=xl[0][0],
                                                                          item_names=excel_import.ITEM_NAMES))
    # 엑셀이 아니면 AI로 읽기 (API 키가 있을 때만)
    cid_i = int(cid) if (cid or "").isdigit() else 0
    tpl = db.get_setting("template") or []
    items = [t["item"] for t in tpl]
    grp_of = {t["item"]: t["grp"] for t in tpl}
    found = ai.read_policy(data, items) if data else None
    rows = []
    for f in found or []:
        if f.get("item") in grp_of:
            rows.append({"grp": grp_of[f["item"]], "item": f["item"], "amount": str(f.get("amount") or ""),
                         "insurer": excel_import.norm_insurer(f.get("insurer") or "", claimpdf.INSURER_NAMES),
                         "uncertain": bool(f.get("uncertain"))})
    tok = temp_put({"cid": cid_i, "rows": rows})
    return T.TemplateResponse(req, "admin/autofill.html", dict(base, cid=cid_i, found=rows, tok=tok, fnames=[n for n, _ in data]))


XL_BATCH_MAX = 30


def _xl_batch_read(xl):
    """엑셀 여러 개 읽기 → [{fname, p, err, name, target, birth}]"""
    custs = db.list_customers()
    rows = []
    for fname, data in xl[:XL_BATCH_MAX]:
        r = {"fname": fname, "p": None, "err": "", "name": "", "target": "", "birth": ""}
        try:
            p = excel_import.parse(data, claimpdf.INSURER_NAMES, db.get_setting("xl_learn") or {})
            for it in p["items"] + p["extras"]:
                it["insurer"] = excel_import.norm_insurer(it["insurer"], claimpdf.INSURER_NAMES)
            r["p"] = p
            r["name"] = (p.get("name") or "").strip()[:20]
            same = [c for c in custs if c["name"] == r["name"]] if r["name"] else []
            r["target"] = str(same[0]["id"]) if len(same) == 1 else ("new" if not same else "")
            g = excel_import.guess_birth(p.get("title"))
            if p.get("birth_found"):
                r["birth"] = r["bguess_val"] = p["birth_found"]
                r["bguess"], r["bsure"] = "엑셀에 적힌 생년월일이에요.", True
            elif g:
                r["birth"] = r["bguess_val"] = g[0]
                r["bguess"], r["bsure"] = (g[2] or "엑셀의 나이·상령일로 계산했어요. 맞는지 한 번 봐 주세요."), g[1]
        except Exception as e:
            r["err"] = f"읽지 못했어요 ({str(e)[:60]})"
        rows.append(r)
    return rows


def _xl_batch_page(req, base, rows, errs=None, tok=None):
    custs = db.list_customers()
    if tok is None:
        tok = temp_put({"kind": "xlbatch", "rows": rows})
    view = []
    for i, r in enumerate(rows):
        p = r["p"]
        same = [c for c in custs if r["name"] and c["name"] == r["name"]]
        view.append(dict(r, i=i, same=same, n_items=sum(1 for it in p["items"] if it["amount"]) if p else 0,
                         n_pols=len(p["policies"]) if p else 0, silson=p["silson_gen"] if p and p["silson_date"] else "",
                         n_extra=sum(1 for e in p["extras"] if not e.get("guess")) if p else 0))
    return T.TemplateResponse(req, "admin/autofill_batch.html", dict(base, rows=view, tok=tok, custs=custs, errs=errs or {},
                                                                    over=XL_BATCH_MAX))


@app.post("/admin/autofill/batch/{tok}", response_class=HTMLResponse)
async def admin_autofill_batch_apply(req: Request, tok: str):
    """여러 명 한 번에 등록: 고른 사람만, 한 명씩 화면의 기본 선택대로 저장"""
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    t = temp_get(tok)
    if not t or t.get("kind") != "xlbatch":
        return RedirectResponse("/admin/autofill", 303)
    form = await req.form()
    rows, errs, todo = t["rows"], {}, []
    custs = {c["id"]: c for c in db.list_customers()}
    for i, r in enumerate(rows):
        r["name"] = " ".join((form.get(f"name{i}") or "").split())[:20]
        r["target"] = form.get(f"target{i}") or ""
        r["birth"] = _digits(form.get(f"birth{i}") or "")[:8]
        r["use"] = bool(form.get(f"use{i}")) and r["p"] is not None
        if not r["use"]:
            continue
        if r["target"] == "new":
            if not r["name"]:
                errs[i] = "이름을 넣어 주세요."
            elif len(r["birth"]) != 8 or not ("1900" <= r["birth"][:4] <= "2100"):
                errs[i] = "새 고객은 생년월일 8자리가 필요해요."
        elif not (r["target"].isdigit() and int(r["target"]) in custs):
            errs[i] = "같은 이름 고객이 여럿이에요. 누구인지 골라 주세요." if r["target"] == "" else "고객을 골라 주세요."
        todo.append(i)
    base = {"customers": db.list_customers(), "nav": "autofill", "ai_on": ai.available(), "insurers": claimpdf.INSURER_NAMES}
    if errs or not todo:
        return _xl_batch_page(req, base, rows, errs or {"_": "등록할 사람을 하나 이상 골라 주세요."}, tok=tok)
    done, made = [], {}
    for i in todo:
        r = rows[i]
        if r["target"] == "new":
            key = (r["name"], r["birth"])
            old = made.get(key) or next((c["id"] for c in custs.values() if c["name"] == r["name"] and c["birth"] == r["birth"]), None)
            cid = old or db.create_customer(r["name"], r["birth"])
            made[key] = cid
            new = not old
        else:
            cid, new = int(r["target"]), False
        _apply_excel(cid, r["p"], _XlDefaults(r["p"]))
        done.append({"cid": cid, "name": r["name"] or custs.get(cid, {}).get("name", ""), "new": new, "fname": r["fname"],
                     "n": sum(1 for it in r["p"]["items"] if it["amount"])})
    TEMP.pop(tok, None)
    return T.TemplateResponse(req, "admin/autofill_batch.html", dict(base, done=done))


def _apply_excel(cid, p, form):
    """읽은 보장분석 엑셀(p)을 고객(cid)에 넣기. form: 화면에서 고른 값 (get/getlist)"""
    use = set(form.getlist("use"))
    chosen = []
    for i, it in enumerate(p["items"]):
        if str(i) in use:
            amt = (form.get(f"amt{i}") or "").strip()
            keep_parts = amt == it["amount"] and len(it.get("parts") or []) > 1  # 금액을 고치면 보험사별 금액은 버림
            chosen.append(dict(it, amount=amt, insurer=form.get(f"ins{i}") or it["insurer"],
                               parts=it["parts"] if keep_parts else []))
    ex = set(form.getlist("ex"))
    grp_of = dict((i, g) for g, i in excel_import.ITEMS)
    learn = db.get_setting("xl_learn") or {}
    remember = form.get("remember") == "1"
    for i, e in enumerate(p["extras"]):
        to = form.get(f"map{i}") or ""
        if remember and e.get("key") and (to or e.get("learned")):
            learn[e["key"]] = to or excel_import.EXTRA      # 고른 연결 기억 (기억해 둔 걸 '기타'로 되돌린 것도)
        if to == excel_import.SKIP:
            continue
        if to in grp_of:     # 앱 항목으로 연결 → 그 항목 금액을 이 담보로 채움
            amt = "가입" if to in ("실손의료비", "운전자 보험") else e["amount"]
            row = {"grp": grp_of[to], "item": to, "amount": amt, "insurer": e["insurer"],
                   "parts": e.get("parts") if len(e.get("parts") or []) > 1 and amt != "가입" else []}
            old = next((x for x in chosen if x["item"] == to), None)
            if old is None:
                chosen.append(row)
            elif old.get("_from_extra") is None or (report.to_num(amt) or 0) > (report.to_num(old["amount"]) or 0):
                old.update(row)
            next(x for x in chosen if x["item"] == to)["_from_extra"] = True
            continue
        if str(i) in ex:
            chosen.append({"grp": "기타 보장", "item": e["item"], "amount": e["amount"], "insurer": e["insurer"],
                           "parts": e.get("parts") if len(e.get("parts") or []) > 1 else []})
    for x in chosen:
        x.pop("_from_extra", None)
    if remember:
        db.set_setting("xl_learn", learn)
    db.merge_coverages(cid, chosen)
    if form.get("pols"):
        db.replace_policies(cid, [{"insurer": x["insurer"], "product": x["product"], "premium": x["premium"],
                                   "is_silson": x["is_silson"], "join_date": x.get("date", ""), "term": x.get("term", "")}
                                  for x in p["policies"]])
    if form.get("silson") and p["silson_date"]:
        db.set_silson(cid, p["silson_date"])


class _XlDefaults:
    """여러 명 한 번에 등록할 때: 한 명씩 화면의 기본 선택 그대로 (모든 항목 넣기, 확실한 기타 담보 넣기, 가입 보험·실손 가입일 반영)"""
    def __init__(self, p):
        self.v = {"pols": "1" if p["policies"] else "", "silson": "1" if p["silson_date"] else "", "remember": ""}
        for i, it in enumerate(p["items"]):
            self.v[f"amt{i}"] = it["amount"]; self.v[f"ins{i}"] = it["insurer"]
        self.l = {"use": [str(i) for i in range(len(p["items"]))],
                  "ex": [str(i) for i, e in enumerate(p["extras"]) if not e.get("guess")]}

    def get(self, k, d=None):
        return self.v.get(k, d)

    def getlist(self, k):
        return self.l.get(k, [])


@app.post("/admin/autofill/excel/{tok}")
async def admin_autofill_excel_apply(req: Request, tok: str):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    t = temp_get(tok)
    if not t or t.get("kind") != "excel":
        return RedirectResponse("/admin/autofill", 303)
    form = await req.form()
    p, tg = t["parsed"], t["target"]
    cid = db.create_customer(tg["name"], tg["birth"]) if tg["new"] else tg["id"]
    _apply_excel(cid, p, form)
    TEMP.pop(tok, None)
    return RedirectResponse(f"/admin/customer/{cid}?saved=1", 303)


@app.get("/admin/settings", response_class=HTMLResponse)
def admin_settings(req: Request, saved: int = 0, applied: int = -1):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    return T.TemplateResponse(req, "admin/settings.html", {"tpl": db.get_setting("template"), "phones": db.get_setting("phones"),
                                                           "nav": "settings", "saved": saved, "applied": applied,
                                                           "insurers": claimpdf.INSURER_NAMES, "lines": db.get_setting("claimlines") or {},
                                                           "msgs": _status_msgs(), "claim_mine": bool(db.get_setting("claim_phone_mine")),
                                                           "xl_learn": sorted((db.get_setting("xl_learn") or {}).items()),
                                                           "team": update.is_team(), "hook_set": bool(update.hook()),
                                                           "hook_msg": req.query_params.get("hook", ""), "app_ver": update.current()})


def _status_msgs():
    saved = db.get_setting("status_msgs") or {}
    return {k: (saved.get(k) or v) for k, v in defaults.STATUS_MSGS.items()}


@app.post("/admin/settings/claimphone")
async def admin_claim_phone(req: Request):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    f = await req.form()
    db.set_setting("claim_phone_mine", f.get("mine") == "1")
    return RedirectResponse("/admin/settings?saved=3#claimphone", 303)


@app.post("/admin/settings/deployhook")
async def admin_deploy_hook(req: Request):
    """팀원 앱: Render '업데이트용 주소' 저장 / 지우기"""
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    f = await req.form()
    if f.get("clear"):
        db.set_setting("deploy_hook", "")
        return RedirectResponse("/admin/settings?hook=off#deployhook", 303)
    h = update.clean_hook(f.get("hook", ""))
    if not h:
        return RedirectResponse("/admin/settings?hook=bad#deployhook", 303)
    db.set_setting("deploy_hook", h)
    return RedirectResponse("/admin/settings?hook=ok#deployhook", 303)


@app.post("/admin/update")
async def admin_update_now(req: Request):
    """팀원 앱: '지금 업데이트' → Render가 최신 버전을 받아 다시 켬 (3~5분)"""
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    back = req.headers.get("referer") or "/admin"
    if not back.startswith(str(req.base_url)):
        back = "/admin"
    if update.started_ago() is None:
        if not update.trigger():
            return RedirectResponse("/admin/settings?hook=fail#deployhook", 303)
    return RedirectResponse(back, 303)


@app.post("/admin/settings/xl_learn")
async def admin_xl_learn(req: Request):
    """기억해 둔 엑셀 담보 연결 지우기 (하나 또는 전부)"""
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    f = await req.form()
    learn = db.get_setting("xl_learn") or {}
    if f.get("all"):
        learn = {}
    else:
        learn.pop(f.get("key") or "", None)
    db.set_setting("xl_learn", learn)
    return RedirectResponse("/admin/settings#xllearn", 303)


@app.post("/admin/settings/msgs")
async def admin_status_msgs(req: Request):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    f = await req.form()
    if f.get("reset"):
        db.set_setting("status_msgs", {})
    else:
        db.set_setting("status_msgs", {k: (f.get("m_" + k) or "").replace("\r\n", "\n").strip()[:600] for k in defaults.STATUS_MSGS})
    return RedirectResponse("/admin/settings?saved=2#msgs", 303)


@app.post("/admin/settings")
async def admin_settings_save(req: Request):
    if not _admin(req):
        return RedirectResponse("/admin", 303)
    form = await req.form()
    tpl = [{"grp": g.strip(), "item": i.strip(), "recommended": r.strip()}
           for g, i, r in zip(form.getlist("t_grp"), form.getlist("t_item"), form.getlist("t_rec")) if i.strip()]
    old = db.get_setting("template") or []
    db.set_setting("template", tpl)
    db.set_setting("phones", {n: (form.get("ph_" + n) or "").strip() for n in claimpdf.INSURER_NAMES})
    lines = {}
    for nm in claimpdf.INSURER_NAMES:
        v = {k: (form.get(f"cl_{k}_{nm}") or "").strip() for k in ("tel", "fax", "how")}
        if any(v.values()):
            lines[nm] = v
    if any(k.startswith("cl_") for k in form.keys()):
        db.set_setting("claimlines", lines)
    n = db.apply_template(old, tpl) if form.get("apply_all") else 0
    return RedirectResponse(f"/admin/settings?saved=1&applied={n}", 303)


@app.get("/healthz")
def health():
    return {"ok": True}
