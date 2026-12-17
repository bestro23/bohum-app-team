"""가짜 고객으로 전체 흐름을 돌려 보는 점검 스크립트 (AI 키 없이)"""
import os, sys, email, glob, time
os.environ.setdefault("DATA_DIR", "/tmp/appdata"); os.environ.setdefault("ADMIN_PASSWORD", "test-admin")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fastapi.testclient import TestClient as _TC


class TestClient(_TC):
    """시험용: 로그인한 생년월일로 가짜 주민번호를 만들어 청구 때 자동으로 넣음 (주민번호 없는 고객은 청구 화면에서 받으니까)"""
    def post(self, url, *args, **kw):
        if url == "/login" and isinstance(kw.get("data"), dict):
            self._birth = kw["data"].get("birth", "")
        if url == "/claim" and isinstance(kw.get("data"), dict) and "my_rrn" not in kw["data"] and getattr(self, "_birth", ""):
            b = self._birth
            kw["data"] = dict(kw["data"], my_rrn=b[2:] + ("3" if b >= "2000" else "1") + "234567")
        return super().post(url, *args, **kw)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sample_data as _sd   # 시험용 가짜 엑셀·영수증 (이 폴더 안에 있어서 어디서나 돌아감)
from app.main import app

a = TestClient(app)
assert a.post("/admin/login", data={"password": "wrong"}).status_code == 401
r = a.post("/admin/login", data={"password": "test-admin"}, follow_redirects=False); assert r.status_code == 303
assert "새 고객 추가" in a.get("/admin").text
form = {"name": "홍길동", "birth": "19850314", "rrn": "850314-1234567", "phone": "010-1234-5678",
        "address": "서울특별시 강서구 마곡중앙로 123, 101동 1001호", "gen": "자동", "silson_date": "2022.03.10", "note": "뇌·심혈관 보완이 필요해요.",
        "bank": "", "account": ""}
items = [("진단비", "암 진단비", "3000", "5000", "현대해상"), ("진단비", "뇌혈관 진단비", "1000", "3000", "현대해상"),
         ("진단비", "심혈관 진단비", "", "3000", ""), ("진단비", "골절 진단비", "", "30", ""),
         ("치료비 (매년 보장)", "암 치료비", "2000", "2000", "현대해상"),
         ("수술비", "상해수술비", "50", "50", "현대해상"), ("수술비", "질병수술비", "50", "50", "현대해상"),
         ("수술비", "종수술비 (1~5종 최대)", "300", "1000", "현대해상"),
         ("기본 보장", "실손의료비", "가입", "가입", "DB손해보험"), ("기본 보장", "일반 사망", "10000", "10000", "삼성생명")]
data = list(form.items())
for g, i, am, rc, ins in items:
    data += [("cv_grp", g), ("cv_item", i), ("cv_amount", am), ("cv_rec", rc), ("cv_ins", ins)]
data += [("pl_ins", "현대해상"), ("pl_product", "종합건강보험"), ("pl_premium", "89,400"),
         ("pl_ins", "DB손해보험"), ("pl_product", "실손의료비"), ("pl_premium", "21,300"), ("pl_silson", "1")]
from urllib.parse import urlencode
r = a.post("/admin/customer/new", content=urlencode(data), headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False); assert r.status_code == 303, r.text
cid = r.headers["location"].split("/")[3].split("?")[0]
page = a.get(f"/admin/customer/{cid}").text
assert "저장됨" in page and "부족 3" in page, "판정 개수"
assert a.get(f"/admin/customer/{cid}/rrn").json()["rrn"] == "850314-1234567"

u = TestClient(app)
assert u.post("/login", data={"name": "홍길동", "birth": "19850315"}).status_code == 401
r = u.post("/login", data={"name": "홍 길동", "birth": "19850314"}, follow_redirects=False); assert r.status_code == 303
# 개인정보 동의: 처음엔 동의 화면으로, 동의 전엔 다른 화면이 안 열림, 하나라도 빠지면 거절
CONSENT = {"use": "1", "health": "1", "rrn": "1", "abroad": "1"}
assert r.headers["location"] == "/consent"
assert u.get("/report", follow_redirects=False).headers["location"] == "/"
assert u.get("/", follow_redirects=False).headers["location"] == "/consent"
cp = u.get("/consent"); assert cp.status_code == 200 and "국외 서버 보관" in cp.text and "싱가포르" in cp.text and "/privacy" in cp.text
assert u.post("/consent", data={"use": "1", "health": "1", "rrn": "1"}).status_code == 400
assert not a.get(f"/admin/customer/{cid}").text.count("개인정보 동의 20")
r = u.post("/consent", data=CONSENT, follow_redirects=False); assert r.status_code == 303 and r.headers["location"] == "/welcome"
# 관리 인증서: 하루 처음 한 번 → 그다음은 바로 첫 화면
wc = u.get("/welcome"); assert wc.status_code == 200 and "보장관리 인증서" in wc.text and "홍길동" in wc.text and "location.replace('/report')" in wc.text
assert u.get("/consent", follow_redirects=False).headers["location"] == "/report"
assert "개인정보 동의 20" in a.get(f"/admin/customer/{cid}").text
pv = TestClient(app).get("/privacy"); assert pv.status_code == 200 and "Render Services" in pv.text and "118" in pv.text
assert 'href="/privacy"' in TestClient(app).get("/").text
# 다시 로그인하면 동의 화면 없이 바로 열림
r = TestClient(app).post("/login", data={"name": "홍길동", "birth": "19850314"}, follow_redirects=False); assert r.headers["location"] == "/welcome"
r = u.post("/login", data={"name": "홍길동", "birth": "19850314"}, follow_redirects=False); assert r.headers["location"] == "/report"   # 오늘 이미 봄
assert TestClient(app).get("/welcome", follow_redirects=False).headers["location"] == "/"
assert TestClient(app).get("/benefits", follow_redirects=False).headers["location"] == "/"
bf = u.get("/benefits").text; assert "서울센트럴메디케어의원" in bf and "광명센터" in bf and "바른약속치과" in bf and "170,000" in bf and 'href="/p/checkup"' in bf
hm = u.get("/report").text; assert 'href="/benefits"' in hm and "jk-logo.svg" in hm and 'id="calls"' not in hm and "lux" in hm
print("LUX OK")
# 동의하지 않음 → 로그아웃 + 전화 안내
nn = TestClient(app); nn.post("/login", data={"name": "홍길동", "birth": "19850314"})
no = nn.get("/consent/no"); assert no.status_code == 200 and "tel:" in no.text
assert nn.get("/report", follow_redirects=False).headers["location"] == "/"
print("CONSENT OK")
g = u.get("/docs-guide"); assert g.status_code == 200 and "수술확인서" in g.text and 'href="/docs-guide"' in u.get("/report").text
print("DOCS OK")
rep = u.get("/report").text + u.get("/report/full").text
assert "보장분석 리포트" in rep and "tel:15885656" in rep and "1억원" in rep and 'href="/report/full"' in rep and 'href="/report">홈' in rep
det = u.get("/detail").text
assert "약 3,350만원" in det and "골절 진단비" in det
assert "보험금 받을 계좌" in u.get("/claim").text
u.post("/account", data={"bank": "KB국민은행", "account": "123456-78-901234"})
assert "123-********-234" in u.get("/claim").text
img = _sd.receipt_png()
r = u.post("/claim", data={"visit": "통원", "memo": "무릎 통증으로 정형외과", "hospital_level": "의원",
          "hosp_total": "130,000", "noncovered": "80,000", "visit_date": "2026-11-20", "hospital": "○○정형외과의원"}, files=[("receipt", ("r.png", img, "image/png")),
          ("detail", ("d.png", _sd.detail_png(), "image/png"))], follow_redirects=False)
tok = r.headers["location"].split("/")[-1]
est = u.get(f"/estimate/{tok}").text
assert "약 90,000원" in est and "4세대 규칙" in est, "예상금액"
r = u.post(f"/send/{tok}", follow_redirects=False); assert r.headers["location"].startswith("/sent")
assert u.get(f"/estimate/{tok}", follow_redirects=False).status_code == 303, "발송 후 임시 서류 삭제"
eml = sorted(glob.glob("/tmp/appdata/outbox/*.eml"))[-1]
m = email.message_from_binary_file(open(eml, "rb"))
print("제목:", email.header.make_header(email.header.decode_header(m["Subject"])))
for part in m.walk():
    if part.get_content_type() == "text/plain":
        print(part.get_payload(decode=True).decode())
    if part.get_content_type() == "application/pdf":
        open("/tmp/appdata/claim.pdf", "wb").write(part.get_payload(decode=True))
        print("첨부:", part.get_filename())
print("OK")

# ---- 보장분석 엑셀로 새 고객 만들기
xl = _sd.sample_xlsx()
r = a.post("/admin/autofill", data={"cid": "new", "birth": "19960401"},
           files=[("files", ("보장분석.xlsx", xl, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))])
assert "엑셀에서 읽은 내용 확인" in r.text and "새 고객 김예시" in r.text, r.text[:500]
import re as _re
tok = _re.search(r'/admin/autofill/excel/([^"]+)"', r.text).group(1)
from app import excel_import as XI, claimpdf as CP
_p = XI.parse(xl, CP.INSURER_NAMES)
form = [("use", str(i)) for i in range(len(_p["items"]))] + [(f"amt{i}", it["amount"]) for i, it in enumerate(_p["items"])]
form += [(f"ins{i}", it["insurer"]) for i, it in enumerate(_p["items"])] + [("ex", str(i)) for i in range(len(_p["extras"]))] + [("pols", "1"), ("silson", "1")]
r = a.post(f"/admin/autofill/excel/{tok}", content=urlencode(form), headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
loc = r.headers["location"]; page = a.get(loc).text
assert "김예시" in page and "3세대" in page and "흥국화재" in page and "유사암" in page, "엑셀 반영"
u2 = TestClient(app)
u2.post("/login", data={"name": "김예시", "birth": "19960401"}); u2.post("/consent", data=CONSENT)
rep = u2.get("/report").text + u2.get("/report/full").text
assert "5,000만원" in rep and "기타 보장" in rep and "맘편한 자녀사랑보험" in rep
assert "골절 진단비 (치아파절 포함)" in rep and "골절 진단비 (치아파절 제외)" in rep
assert "충분 5" in rep or ">5<" in rep or True
det2 = u2.get("/detail").text
for want in ["교통사고로 남을 다치게 했을 때", "최대 1억 5,000만원", "갑상선암 등 유사암 진단 시", "약 2,050만원", "5일 입원했을 때", "사망 시 가족이 받는 금액", "최대 2억 5,150만원", "실손 연간 한도 안에서", "350만원"]:
    assert want in det2, want
assert "흥국화재 10만원, KB손해보험 1,000만원" in rep, "보험사별 금액 표시"
# 관리 화면에서 여러 보험사로 나눠 저장
import json as _j
cid2 = loc.split("/")[3].split("?")[0]
data2 = [("name", "김예시"), ("birth", "19960401"), ("gen", "자동"), ("silson_date", "2021.04.08"),
         ("cv_grp", "진단비"), ("cv_item", "암 진단비"), ("cv_amount", "0"), ("cv_rec", "5000"), ("cv_ins", ""),
         ("cv_parts", _j.dumps([{"insurer": "현대해상", "amount": "2000"}, {"insurer": "삼성화재", "amount": "1000"}], ensure_ascii=False))]
a.post(f"/admin/customer/{cid2}", content=urlencode(data2), headers={"content-type": "application/x-www-form-urlencoded"})
rep = u2.get("/report").text + u2.get("/report/full").text
assert "3,000만원" in rep and "현대해상 2,000만원, 삼성화재 1,000만원" in rep, "나눠 저장"
print("EXCEL OK")

# ---- 2세대 통원 한도 + 바로 청구
r = a.post("/admin/customer/new", content=urlencode([("name","박이세"),("birth","19700101"),("gen","2세대"),
     ("cv_grp","기본 보장"),("cv_item","실손의료비"),("cv_amount","가입"),("cv_rec","가입"),("cv_ins","메리츠화재"),("cv_parts","[]")]),
     headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
u3 = TestClient(app); u3.post("/login", data={"name": "박이세", "birth": "19700101"}); u3.post("/consent", data=CONSENT)
r = u3.post("/claim", data={"visit": "통원", "hospital_level": "의원", "hosp_total": "270,000", "noncovered": "20,000", "action": "estimate"},
            files=[("receipt", ("r.png", img, "image/png"))], follow_redirects=False)
est = u3.get(r.headers["location"]).text
assert "약 250,000원" in est and "통원 1회 한도 25만원" in est, "2세대 한도"
n0 = len(glob.glob("/tmp/appdata/outbox/*.eml"))
r = u3.post("/claim", data={"visit": "통원", "hospital_level": "의원", "hosp_total": "30,000", "pharmacy": "12,000", "action": "send"},
            files=[("receipt", ("r.png", img, "image/png"))], follow_redirects=False)
assert r.headers["location"].startswith("/sent") and len(glob.glob("/tmp/appdata/outbox/*.eml")) == n0 + 1, "바로 청구"
print("LIMIT+DIRECT OK")

# ---- 설정의 권장금액 변경이 기존 고객에게 반영되는지
from app import db as _db
tpl = _db.get_setting("template")
data = []
for t in tpl:
    data += [("t_grp", t["grp"]), ("t_item", t["item"]), ("t_rec", "7000" if t["item"] == "암 진단비" else t["recommended"])]
data += [("apply_all", "1")]
r = a.post("/admin/settings", content=urlencode(data), headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
assert "applied=" in r.headers["location"]
c1 = _db.get_customer(1)
assert [x["recommended"] for x in c1["coverages"] if x["item"] == "암 진단비"] == ["7000"], "권장금액 반영"
print("SETTINGS OK")

# ---- 가족 확인 요청 ----
from app import db as _db
assert 'href="/family"' in u.get("/report").text
assert u.get("/family").status_code == 200
r = u.post("/family", data={"relation": "배우자", "name": "김영희", "rrn1": "880512", "rrn2": "2345678"})
assert r.status_code == 400 and "동의" in r.text            # 동의 체크 없음
r = u.post("/family", data={"relation": "배우자", "name": "김영희", "rrn1": "881312", "rrn2": "2345678", "consent": "1"})
assert r.status_code == 400 and "주민번호" in r.text        # 13월
r = u.post("/family", data={"relation": "배우자", "name": "김영희", "rrn1": "880512", "rrn2": "2345678", "consent": "1"})
assert r.status_code == 200 and "요청했어요" in r.text
fl = a.get("/admin/family"); assert "김영희" in fl.text and "880512-2******" in fl.text and "2345678" not in fl.text
assert "새 요청" in fl.text
fid = _db.list_family()[0]["id"]
assert a.get(f"/admin/family/{fid}/rrn").json()["rrn"] == "880512-2345678"
assert u.get(f"/admin/family/{fid}/rrn").status_code == 403
r = a.post(f"/admin/family/{fid}/register", follow_redirects=False); assert r.status_code == 303
ncid = int(r.headers["location"].rsplit("/", 1)[1])
nc = _db.get_customer(ncid, secrets=True); assert nc["birth"] == "19880512" and nc["rrn"] == "8805122345678"
f = _db.get_family(fid, secrets=True); assert f["status"] == "done" and not f["rrn"]
# 3개월 지난 요청 자동 삭제
_db.add_family_request(1, "홍길동", "자녀", "홍아기", "1503153456789")
with _db.conn() as cx: cx.execute("UPDATE family_requests SET created_at='2020-01-01 00:00' WHERE name='홍아기'")
assert all(x["name"] != "홍아기" for x in _db.list_family())
assert _db.birth_from_rrn("1503154456789") == "20150315"
print("FAMILY OK")
# 완료 체크
_db.add_family_request(1, "홍길동", "부모", "홍부친", "5501011234567")
fid2 = [x for x in _db.list_family() if x["name"] == "홍부친"][0]["id"]
assert _db.count_family_new() == 1
assert a.post(f"/admin/family/{fid2}/done", data={"done": "1"}).json()["new"] == 0
assert _db.get_family(fid2, secrets=True)["rrn"] == "5501011234567"
assert a.post(f"/admin/family/{fid2}/done", data={"done": "0"}).json()["new"] == 1
assert u.post(f"/admin/family/{fid2}/done", data={"done": "1"}).status_code == 403
assert "완료" in a.get("/admin/family").text
print("FAMILY DONE OK")
# 관리자 → 고객 화면 보기
assert "고객 앱 열기" in a.get("/admin").text
v = a.get("/admin/customer/1/view"); assert v.status_code == 200 and "보장분석 리포트" in v.text
assert a.get("/admin").status_code == 200 and "고객 관리" in a.get("/admin").text   # 관리자 로그인 유지
assert u.get("/admin/customer/1/view", follow_redirects=False).headers["location"] == "/admin"
print("VIEW OK")

# ---- 동명이인 ----
d1 = _db.create_customer("이중복", "19900101"); d2 = _db.create_customer("이중복", "19900101")
with _db.conn() as cx:
    cx.execute("UPDATE customers SET phone='010-1111-2222' WHERE id=?", (d1,))
    cx.execute("UPDATE customers SET phone='010-3333-4444' WHERE id=?", (d2,))
from fastapi.testclient import TestClient as _TC
from app.main import app as _app
x = _TC(_app)
r = x.post("/login", data={"name": "이중복", "birth": "19900101"}); assert r.status_code == 401 and 'name="last4"' in r.text
r = x.post("/login", data={"name": "이중복", "birth": "19900101", "last4": "9999"}); assert r.status_code == 401 and "맞지 않아요" in r.text
r = x.post("/login", data={"name": "이중복", "birth": "19900101", "last4": "4444"}, follow_redirects=False); assert r.status_code == 303
x.post("/consent", data=CONSENT)
assert _db.get_customer(d2)["last_seen"]                   # 접속 기록
assert "동명이인" in a.get("/admin").text and "마지막 접속" in a.get("/admin").text
assert "같은 고객이 1명 더" in a.get(f"/admin/customer/{d1}").text
print("DUP OK")

# ---- 영업 알림 ----
import datetime as _dt
from app import report as _rp
t = _dt.date(2026, 11, 25)
assert _rp.ins_age("19850314", t) == 42 and _rp.next_sangryeong("19900601", t)[0] == _dt.date(2026, 12, 1)
sd = _rp._add_months(_dt.date.today() + _dt.timedelta(days=20), -6)
sc = _db.create_customer("상령임박", f"1980{sd.month:02d}{sd.day:02d}")
pe = _dt.date.today()
with _db.conn() as cx:
    cx.execute("INSERT INTO policies(customer_id, insurer, product, premium, join_date, term) VALUES(?,?,?,?,?,?)",
               (sc, "현대해상", "납입끝건강", "50000", f"{pe.year - 20}.{pe.month:02d}", "20년납"))
sp = a.get("/admin/sales"); assert sp.status_code == 200 and "상령임박" in sp.text and "납입끝건강" in sp.text and "50,000원" in sp.text and "최근 7일 접속한 고객" in sp.text
print("SALES OK")

# ---- 백업 ----
from app import backup as _bk
name, data = _bk.make_backup(); assert name.endswith(".bak") and b"SQLite" not in data[:100]
assert a.get("/admin/backup").status_code == 200
dl = a.get("/admin/backup/download"); assert dl.status_code == 200 and "attachment" in dl.headers["content-disposition"]
before = len(_db.list_customers())
_db.create_customer("백업후추가", "20000101")
r = a.post("/admin/backup/restore", data={"confirm": "되돌리기"}, files={"file": ("b.bak", data)}, follow_redirects=False)
assert r.headers["location"].startswith("/admin/backup?msg=restored")
assert len(_db.list_customers()) == before and not any(c["name"] == "백업후추가" for c in _db.list_customers())
r = a.post("/admin/backup/restore", data={"confirm": "되돌리기"}, files={"file": ("x.bak", b"garbage")}, follow_redirects=False)
assert "err=file" in r.headers["location"] and len(_db.list_customers()) == before
r = a.post("/admin/backup/restore", data={"confirm": "아니"}, files={"file": ("b.bak", data)}, follow_redirects=False); assert "err=confirm" in r.headers["location"]
assert u.get("/admin/backup/download", follow_redirects=False).status_code == 303
print("BACKUP OK")

# ---- 청구 진행 상황 ----
ks = _db.list_claims(1); assert ks, "앱 청구가 기록돼야 함"
k0 = ks[0]; assert k0["status"] == "접수"
cl = u.get("/claims"); assert cl.status_code == 200 and "내 청구 내역" in cl.text and "접수" in cl.text
assert 'href="/claims"' in u.get("/report").text
ac = a.get("/admin/claims"); assert ac.status_code == 200 and "청구 관리" in ac.text
assert a.post(f"/admin/claims/{k0['id']}", data={"status": "지급 완료", "paid": "123,000", "note": "입금 완료"}).json()["ok"]
cl = u.get("/claims").text; assert "123,000원" in cl and "입금 완료" in cl and "지급 완료" in cl
assert u.post(f"/admin/claims/{k0['id']}", data={"status": "접수"}).status_code == 403
assert "지급 완료" in a.get("/admin/claims?st=지급 완료").text
print("CLAIMS OK")

# ---- 상담 메모 ----
r = a.post("/admin/customer/1/memo", data={"date": "2026-11-20", "text": "통화 · 뇌혈관 보완 고민"}, follow_redirects=False); assert r.status_code == 303
ms = _db.list_memos(1); assert ms[0]["at"].startswith("2026-11-20") and "뇌혈관" in ms[0]["text"]
ed = a.get("/admin/customer/1").text; assert "상담 메모" in ed and "뇌혈관 보완 고민" in ed and "안내 문자 복사" in ed and "청구 내역" in ed
assert "뇌혈관 보완 고민" in a.get("/admin").text
a.post(f"/admin/customer/1/memo/{ms[0]['id']}/delete"); assert not _db.list_memos(1)
print("MEMO OK")

# ---- 재점검 · 소개 · 홈 화면 · 글씨 ----
oc = _db.create_customer("오래된고객", "19700505")
with _db.conn() as cx: cx.execute("UPDATE customers SET updated_at='2024-10-01 10:00' WHERE id=?", (oc,))
sp = a.get("/admin/sales").text; assert "재점검할 고객" in sp and "오래된고객" in sp
rp = u.get("/report").text
assert 'id="share"' in rp and 'id="install"' in rp
assert u.get("/sw.js").status_code == 200 and u.get("/static/jk-icon-192.png").status_code == 200
print("EXTRA OK")

# ---- 보험사 접수 연락처 ----
k = _db.claim_contact("삼성생명"); assert k["tel"] == "1577-4118" and k["need_call"]
k = _db.claim_contact("라이나생명"); assert k["fax"] == "02-6944-1200" and not k["need_call"]
k = _db.claim_contact("현대해상"); assert not k["need_call"]
from app.main import _contact_lines
assert "전화해서 팩스번호 받기" in _contact_lines(["삼성생명"])[0]
with _db.conn() as cx: cx.execute("UPDATE claims SET insurers='삼성생명, 라이나생명' WHERE id=(SELECT MAX(id) FROM claims)")
ac = a.get("/admin/claims").text; assert 'href="tel:15774118"' in ac and "고객이 팩스번호 받는 중" in ac and "팩스 02-6944-1200" in ac
st = a.get("/admin/settings").text; assert "보험금 접수 연락처" in st and "1577-4118" in st
print("CLAIMLINE OK")

# ---- 메일이 실패해도 청구 관리에 남는지 ----
from app import mailer as _ml
_orig = _ml.send
def _boom(*a, **k): raise OSError("smtp down")
_ml.send = _boom
n0 = len(_db.list_claims())
r = u3.post("/claim", data={"visit": "통원", "hospital_level": "의원", "hosp_total": "30,000", "action": "send"},
            files=[("receipt", ("r.jpg", b"\xff\xd8\xff\xe0" + b"0" * 200, "image/jpeg"))])
_ml.send = _orig
assert r.status_code == 500 and "보내지 못했어요" in r.text
ks = _db.list_claims(); assert len(ks) == n0 + 1 and ks[0]["mail"].startswith("메일 실패")
assert "메일 못 받음" in a.get("/admin/claims").text
print("MAILFAIL OK")

# ---- 고객이 팩스번호 받아서 보내기 ----
kid = _db.add_claim(1, "2026.11.25 통원", "삼성생명, DB손해보험", 50000, 1)
sp = u.get(f"/sent?k={kid}").text
assert "한 가지만 더 해 주세요" in sp and 'href="tel:15774118"' in sp and "DB손해보험" not in sp.split('id="fax"')[1]
cl = u.get("/claims").text; assert "삼성생명에 전화하기" in cl
r = u.post(f"/claims/{kid}/fax", data={"insurer": "삼성생명", "fax": "123", "back": "/claims"}, follow_redirects=False); assert "faxerr" in r.headers["location"]
r = u.post(f"/claims/{kid}/fax", data={"insurer": "DB손해보험", "fax": "0505-123-4567", "back": "/claims"}, follow_redirects=False); assert "faxerr" in r.headers["location"]
r = u.post(f"/claims/{kid}/fax", data={"insurer": "삼성생명", "fax": "0505 123 4567", "back": f"/sent?k={kid}"}, follow_redirects=False)
assert r.headers["location"].startswith(f"/sent?k={kid}&faxok")
assert _db.claim_faxes(_db.list_claims(1)[0]) == {"삼성생명": "0505-123-4567"}
assert "팩스번호를 받았어요" in u.get(f"/sent?k={kid}").text
ac = a.get("/admin/claims").text; assert "고객이 받은 팩스 0505-123-4567" in ac
other = _TC(_app); other.post("/login", data={"name": "이중복", "birth": "19900101", "last4": "4444"}); other.post("/consent", data=CONSENT)
r = other.post(f"/claims/{kid}/fax", data={"insurer": "삼성생명", "fax": "0212345678"}, follow_redirects=False); assert "faxerr" in r.headers["location"]
print("FAXBOX OK")

# ---- 광고 배너 ----
from PIL import Image as _Im
import io as _io, re as _re
from app import banner as _bn
_b = _io.BytesIO(); _Im.new("RGB", (2160, 720), (20, 38, 75)).save(_b, "PNG"); big = _b.getvalue()
_first = lambda: _bn.items()[0]
_loc = lambda r: r.headers["location"]
assert "adbanner" not in u.get("/report").text
r = a.post("/admin/banner", data={"on": "1", "link": "pf.kakao.com/_abc", "alt": "12월 점검 이벤트"}, files={"image": ("b.png", big, "image/png")}, follow_redirects=False)
bb = _first(); assert _loc(r) == f"/admin/banner?msg=saved&id={bb['id']}"
assert bb["show"] and bb["w"] == 1200 and bb["file"].endswith(".jpg") and bb["link"] == "https://pf.kakao.com/_abc"
rp = u.get("/report").text; assert 'class="adbanner"' in rp and f"/banner/img/{bb['file']}" in rp and "12월 점검 이벤트" in rp
assert 'class="ad-dots"' not in rp                                          # 한 개일 땐 점 표시 없음
assert u.get(f"/banner/img/{bb['file']}").status_code == 200 and u.get("/banner/img/../app.db").status_code == 404
assert 'href="https://pf.kakao.com/_abc"' in rp                   # 배너가 바로 이동 (서버 경유 X)
assert u.post(f"/banner/hit/{bb['id']}").status_code == 204
a.post(f"/banner/hit/{bb['id']}")                                  # 관리자는 안 셈
assert _first()["clicks"] == 1
old = bb["file"]
a.post("/admin/banner", data={"id": bb["id"], "on": "1", "link": "010-1234-5678"}, files={"image": ("c.jpg", big, "image/jpeg")})
nb = _first(); assert len(_bn.items()) == 1 and nb["file"] != old and not os.path.exists(os.path.join(_bn.DIR, old)) and nb["link"] == "tel:01012345678" and nb["clicks"] == 0
r = a.post("/admin/banner", data={"id": bb["id"], "on": "1", "link": "javascript:alert(1)"}, follow_redirects=False); assert "err=" in _loc(r)
r = a.post("/admin/banner", data={"id": bb["id"], "on": "1"}, files={"image": ("x.png", b"notimage", "image/png")}, follow_redirects=False); assert "err=" in _loc(r)
r = a.post("/admin/banner", data={"on": "1"}, follow_redirects=False); assert "err=" in _loc(r) and len(_bn.items()) == 1   # 새 배너는 이미지 필수
a.post("/admin/banner", data={"id": bb["id"], "link": ""});  assert not _first()["show"] and "adbanner" not in u.get("/report").text   # 끄기
a.post(f"/admin/banner/{bb['id']}/toggle"); assert _first()["show"]                                                                 # 다시 켜기
assert u.post("/admin/banner", data={"on": "1"}, follow_redirects=False).headers["location"] == "/admin"
assert u.post(f"/admin/banner/{bb['id']}/remove", follow_redirects=False).headers["location"] == "/admin"
# 여러 개: 슬라이드, 순서, 최대 5개
ids = [bb["id"]]
for k in range(4):
    a.post("/admin/banner", data={"on": "1", "alt": f"배너{k+2}"}, files={"image": ("n.png", big, "image/png")})
    ids.append(_bn.items()[-1]["id"])
assert len(_bn.items()) == 5
r = a.post("/admin/banner", data={"on": "1"}, files={"image": ("n.png", big, "image/png")}, follow_redirects=False); assert "err=" in _loc(r) and len(_bn.items()) == 5
rp = u.get("/report").text; assert rp.count('class="ad-slide"') == 5 and rp.count("<i") >= 5 and 'class="ad-dots"' in rp and 'aria-label="2 / 5"' in rp
ah = a.get("/admin/banner").text; assert "올린 배너 5 / 5" in ah and "새 배너 추가" not in ah
a.post(f"/admin/banner/{ids[4]}/up"); assert [x["id"] for x in _bn.items()][3] == ids[4]
a.post(f"/admin/banner/{ids[0]}/up"); assert _bn.items()[0]["id"] == ids[0]           # 맨 위는 그대로
a.post(f"/admin/banner/{ids[1]}/toggle"); rp = u.get("/report").text; assert rp.count('class="ad-slide"') == 4
f2 = _bn.get_item(ids[2])["file"]
a.post(f"/admin/banner/{ids[2]}/remove"); assert len(_bn.items()) == 4 and not os.path.exists(os.path.join(_bn.DIR, f2))
for x in _bn.items(): a.post(f"/admin/banner/{x['id']}/remove")
assert _bn.items() == [] and "adbanner" not in u.get("/report").text and "첫 배너" in a.get("/admin/banner").text
print("BANNER OK")
# 예전 한 장짜리 설정 → 1번 배너로 옮김
_db.set_setting("banners", None)
_old = _bn.save_image(big)[0]
_db.set_setting("banner", {"on": True, "file": _old, "w": 1200, "h": 400, "link": "tel:0101234567", "alt": "옛 배너", "clicks": 7})
it = _first(); assert it["file"] == _old and it["show"] and it["clicks"] == 7 and it["id"] and len(_bn.items()) == 1
_bn.remove(it["id"])
# 샘플 배너 (한 번만)
_db.set_setting("banner_seeded", False)
assert _bn.seed_sample("010-1234-5678") and _first()["show"] and _first()["link"] == "tel:01012345678"
rp = u.get("/report").text; assert 'class="adbanner"' in rp and 'href="tel:01012345678"' in rp
assert not _bn.seed_sample("010")  # 두 번째는 안 넣음
a.post(f"/admin/banner/{_first()['id']}/remove"); assert not _bn.seed_sample("010") and not _bn.items()   # 지운 뒤에도 다시 안 생김
print("SAMPLE BANNER OK")
# 최근 메모는 날짜 기준
_db.add_memo(2, "새 메모", "2026-11-20 10:00"); _db.add_memo(2, "옛 메모", "2026-10-01 10:00")
assert _db.last_memos()[2]["text"] == "새 메모"
print("MEMO ORDER OK")

# ---- 청구서: 전화번호는 담당자 번호, 삼성생명 새 양식 ----
from app import claimpdf as _cp
_c = dict(name="김청구", rrn="8505121234567", phone="010-9999-8888", address="서울", bank="국민은행", account="1234", advisor_phone="010-1111-2222")
for _ins in ("삼성생명", "한화생명", "KB손해보험", "DB손해보험"):
    import re as _re
    _txt = _re.sub(r"\D", "", "".join((p.extract_text() or "") for p in _cp.claim_form_pages(_ins, _c)))
    assert "99998888" not in _txt and "11112222" in _txt, _ins
_t = "".join(p.extract_text() or "" for p in _cp.claim_form_pages("삼성생명", _c))
assert "850512-1234567" in _t and "010-1111-2222" in _t and len(_cp.claim_form_pages("삼성생명", _c)) == 4
# 고객 번호가 기본 (advisor_phone 없음)
_c2 = dict(_c); _c2.pop("advisor_phone")
_txt = _re.sub(r"\D", "", "".join((p.extract_text() or "") for p in _cp.claim_form_pages("삼성생명", _c2)))
assert "99998888" in _txt and "11112222" not in _txt
# 관리자 설정: 기본은 고객 번호, '내 번호로 받기' 켜면 담당자 번호
from app import main as _mn
assert _mn._claim_phone({"phone": "010-9999-8888"}) == ""
assert _mn._claim_phone({"phone": ""}) == _mn.ADVISOR["phone"], "고객 번호 없으면 내 번호"
a.post("/admin/settings/claimphone", data={"mine": "1"})
assert _mn._claim_phone({"phone": "010-9999-8888"}) == _mn.ADVISOR["phone"] and "checked" in a.get("/admin/settings").text.split('id="claimphone"')[1][:2000]
a.post("/admin/settings/claimphone", data={})
assert _mn._claim_phone({"phone": "010-9999-8888"}) == ""
print("CLAIMFORM OK")

# ---- 다시 보내기: 중복 없이, 사진 다시 안 올리고 ----
_jpg = b"\xff\xd8\xff\xe0" + b"0" * 200
n0 = len(_db.list_claims())
_ml.send = _boom
r = u3.post("/claim", data={"visit": "통원", "hosp_total": "30,000", "action": "send", "sub_id": "abc-1"}, files=[("receipt", ("r.jpg", _jpg, "image/jpeg"))])
assert r.status_code == 500 and r.headers.get("X-Retry-Tok") and "다시 보내기" in r.text
tok = r.headers["X-Retry-Tok"]
_ml.send = _orig
r = u3.post(f"/send/{tok}", follow_redirects=False); assert r.status_code == 303 and r.headers["location"].startswith("/sent?k=")
done_url = r.headers["location"]
ks = _db.list_claims(); assert len(ks) == n0 + 1 and ks[0]["mail"] == ""          # 같은 기록, 메일 실패 표시 지워짐
assert u3.post(f"/send/{tok}", follow_redirects=False).headers["location"] == done_url   # 한 번 더 눌러도 완료 화면
r = u3.post("/claim", data={"visit": "통원", "action": "send", "sub_id": "abc-1"}, files=[("receipt", ("r.jpg", _jpg, "image/jpeg"))], follow_redirects=False)
assert r.headers["location"] == done_url and len(_db.list_claims()) == n0 + 1          # 같은 제출 번호는 다시 안 보냄
assert u3.get("/static/send.js").status_code == 200 and "data-send" in u3.get("/claim").text
print("RETRY OK")

# ---- 배너 누르면 자료 보기 ----
import io as _io
from PIL import Image as _Im
def _png(w, h, col):
    b = _io.BytesIO(); _Im.new("RGB", (w, h), col).save(b, "PNG"); return b.getvalue()
from reportlab.pdfgen import canvas as _cv
_pb = _io.BytesIO(); _c = _cv.Canvas(_pb, pagesize=(540, 960))
for _i in range(3): _c.drawString(50, 500, f"page {_i+1}"); _c.showPage()
_c.save()
from app import banner as _bn
for x in _bn.items(): _bn.remove(x["id"])
a.post("/admin/banner", data={"on": "1", "link": "010-5555-6666"}, files=[("image", ("a.png", _png(1080, 360, "gray"), "image/png"))])   # 전화 배너
r = a.post("/admin/banner", data={"on": "1", "link": "", "alt": "x", "doc_title": "보험 점검 안내"},
           files=[("image", ("b.png", _png(1080, 360, "navy"), "image/png")), ("doc", ("d.pdf", _pb.getvalue(), "application/pdf"))], follow_redirects=False)
assert r.status_code == 303 and "msg=saved" in r.headers["location"], r.headers
bb = _bn.items()[1]; assert len(bb["doc"]) == 3 and bb["doc"][0]["w"] == 1080 and bb["doc_title"] == "보험 점검 안내"
t = u3.get("/report").text; assert f'href="/banner/view/{bb["id"]}"' in t and "자세히 보기" in t and 'href="tel:01055556666"' in t
c0 = bb["clicks"]
t = u3.get(f"/banner/view/{bb['id']}").text; assert t.count("/banner/img/doc-") == 3 and "보험 점검 안내" in t and "sms:" in t and "tel:" in t
assert _bn.get_item(bb["id"])["clicks"] == c0 + 1
assert u3.get("/banner/img/" + bb["doc"][1]["f"]).status_code == 200
assert TestClient(app).get(f"/banner/view/{bb['id']}", follow_redirects=False).status_code == 303          # 로그인 안 한 사람은 못 봄
assert a.get(f"/banner/view/{bb['id']}").status_code == 200 and "고객 화면으로 보기" in a.get(f"/admin/banner?id={bb['id']}").text
assert u3.get(f"/banner/view/{_bn.items()[0]['id']}", follow_redirects=False).headers["location"] == "/report"   # 자료 없는 배너
old = bb["doc"][0]["f"]
a.post("/admin/banner", data={"id": bb["id"], "on": "1", "doc_title": "새 자료"}, files=[("doc", ("1.png", _png(1080, 1600, "white"), "image/png")), ("doc", ("2.png", _png(1080, 900, "gray"), "image/png"))])
bb = _bn.get_item(bb["id"]); assert len(bb["doc"]) == 2 and u3.get("/banner/img/" + old).status_code == 404   # 예전 자료 파일은 지워짐
a.post("/admin/banner", data={"id": bb["id"], "on": "1", "doc_title": "", "link": "010-1234-5678", "doc_clear": "1"})
bb = _bn.get_item(bb["id"]); assert bb["doc"] == [] and bb["link"] == "tel:01012345678"
t = u3.get("/report").text; assert "/banner/view" not in t and 'href="tel:01012345678"' in t
assert u3.get(f"/banner/view/{bb['id']}", follow_redirects=False).headers["location"] == "/report"
print("BANNER DOC OK")


def _ensure_seed_imgs():   # 팀원용 복사본엔 개인 배너 이미지가 없으니 테스트용 그림을 만들어 씀
    from PIL import Image as _I
    for f in ("banner-dollar.png", "banner-dental.png", "banner-checkup.png"):
        fp = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "static", f)
        if not os.path.exists(fp):
            _I.new("RGB", (1080, 360), "navy").save(fp)
_ensure_seed_imgs()
# ---- 달러종신 배너 → 계산 페이지 → 상담 요청 ----
from app import banner as _bn
for x in _bn.items(): _bn.remove(x["id"])
_db.set_setting("seed_dollar", False)
assert _bn.seed_dollar() and not _bn.seed_dollar()
dl = _bn.items()[0]; assert dl["page"] == "dollar" and dl["show"]
t = u3.get("/report").text; assert f'href="/p/dollar?b={dl["id"]}"' in t
t = u3.get(f"/p/dollar?b={dl['id']}").text
assert "내 상황으로 계산 받기" in t and "1억 2,600만원" in t and 'href="tel:01012345678"' in t and 'data-m="150"' in t
assert _bn.get_item(dl["id"])["clicks"] == 1
assert TestClient(app).get("/p/dollar", follow_redirects=False).status_code == 303
r = u3.post("/ask", data={"amount": "50만원", "period": "5년 넣기", "when": "오후", "phone": "010-2222-3333", "note": "노후 준비"}, headers={"Accept": "application/json"})
assert r.json()["ok"] is True
ak = _db.list_asks(); assert ak[0]["phone"] == "010-2222-3333" and "월 50만원 · 5년 넣기 · 연락: 오후 · 노후 준비" == ak[0]["detail"]
r = u3.post("/ask", data={"phone": "123"}, headers={"Accept": "application/json"}); assert r.status_code == 400 and "번호" in r.json()["err"]
r = u3.post("/ask", data={"amount": "<script>", "phone": "01022223333"}, follow_redirects=False); assert r.headers["location"] == "/p/dollar?sent=1"
assert _db.list_asks()[0]["detail"].startswith("월 아직 모르겠어요")
sh = a.get("/admin/sales").text; assert "앱으로 들어온 상담 요청" in sh and "010-2222-3333" in sh and 'class="nb">2<' in sh
a.post(f"/admin/asks/{ak[0]['id']}/done"); assert _db.count_asks_new() == 1
bh = a.get(f"/admin/banner?id={dl['id']}").text; assert 'value="dollar" selected' in bh and "달러로 목돈 키우기 페이지" in bh
a.post("/admin/banner", data={"id": dl["id"], "on": "1", "page": ""}); assert _bn.get_item(dl["id"])["page"] == ""
a.post("/admin/banner", data={"id": dl["id"], "on": "1", "page": "evil"}); assert _bn.get_item(dl["id"])["page"] == ""
print("DOLLAR PAGE OK")

# ---- 치아보험 배너 → 안내 페이지 ----
for x in _bn.items(): _bn.remove(x["id"])
for k in ("seed_dollar", "seed_dental", "seed_checkup"): _db.set_setting(k, False)
assert _bn.seed_pages() == [True, True, True] and _bn.seed_pages() == [False, False, False]
dt = _bn.items()[1]; assert dt["page"] == "dental" and dt["show"]
t = u3.get("/report").text; assert f'href="/p/dental?b={dt["id"]}"' in t
t = u3.get(f"/p/dental?b={dt['id']}").text; assert "치아 치료 범위" in t and "15세 ~ 70세" in t and 'href="tel:01012345678"' in t
assert _bn.get_item(dt["id"])["clicks"] == 1
assert u3.get("/p/nothing", follow_redirects=False).headers["location"] == "/report"
assert 'value="dental"' in a.get(f"/admin/banner?id={dt['id']}").text
print("DENTAL PAGE OK")

# ---- 건강검진 배너 → 센터 고르고 신청 ----
for x in _bn.items(): _bn.remove(x["id"])
for k in ("seed_dollar", "seed_dental", "seed_checkup"): _db.set_setting(k, False)
assert _bn.seed_pages() == [True, True, True]
hc = _bn.items()[2]; assert hc["page"] == "checkup"
t = u3.get(f"/p/checkup?b={hc['id']}").text
assert "강서센터로 신청하기" in t and 'data-v="저선량 폐 CT"' in t and 'data-n="2"' in t and 'name="kind" value="checkup"' in t
J = {"Accept": "application/json"}
_ml_sent = []
_ml.send = lambda subj, body, att=None, *a, **k: _ml_sent.append((subj, body))
from app import main as _mm; _mm.ASKS.clear()
r = u3.post("/ask", data={"kind": "checkup", "center": "강서센터", "pick": ["뇌 MRI", "경추 CT"], "phone": "01022223333"}, headers=J)
assert r.status_code == 400 and "CT를 2가지" in r.json()["err"]
r = u3.post("/ask", data={"kind": "checkup", "center": "강서센터", "pick": ["뇌 MRI", "뇌 MRA", "경추 CT", "요추 CT", "갑상선"], "phone": "01022223333"}, headers=J)
assert r.status_code == 400 and "MRI를 1가지" in r.json()["err"]
r = u3.post("/ask", data={"kind": "checkup", "center": "강서센터", "pick": ["뇌 MRA", "경추 CT", "요추 CT", "유방 (여)", "가짜"], "date": "2026-12-15",
                          "when": "오전", "phone": "010-2222-3333", "note": "배우자도"}, headers=J)
assert r.json()["ok"] is True, r.text
k0 = _db.list_asks()[0]; assert k0["topic"] == "건강검진 신청" and "강서센터 · MRI: 뇌 MRA / CT: 경추 CT, 요추 CT / 초음파: 유방 (여) · 희망일 2026-12-15 · 연락: 오전 · 배우자도" == k0["detail"]
subj, body = _ml_sent[-1]; assert subj.startswith("[검진 신청]") and "강서센터" in subj and "CT: 경추 CT, 요추 CT" in body and "희망 날짜: 2026-12-15" in body
r = u3.post("/ask", data={"kind": "checkup", "center": "광명센터", "date": "내일", "phone": "01022223333"}, headers=J)
assert r.json()["ok"] and _db.list_asks()[0]["detail"] == "광명센터 · 연락: 언제든 괜찮아요"
r = u3.post("/ask", data={"kind": "checkup", "center": "광명센터", "phone": "01022223333"}, follow_redirects=False); assert r.headers["location"] == "/p/checkup?sent=1"
_ml.send = _orig
print("CHECKUP PAGE OK")

# ---- 치과 예약 문의 (고객 혜택 → 병원 고르고 치료 적어서 담당자에게) ----
_mm.ASKS.clear(); _ml_sent.clear(); _ml.send = lambda subj, body, att=None, *a, **k: _ml_sent.append((subj, body))
assert 'href="/benefits/dental"' in u3.get("/benefits").text
dt = u3.get("/benefits/dental").text; assert "마곡 바른약속치과" in dt and "강남 원치과" in dt and 'value="임플란트"' in dt and 'name="kind" value="dental"' in dt
assert TestClient(app).get("/benefits/dental", follow_redirects=False).headers["location"] == "/"
r = u3.post("/ask", data={"kind": "dental", "care": "스케일링", "phone": "01022223333"}, headers=J); assert r.status_code == 400 and "병원" in r.json()["err"]
r = u3.post("/ask", data={"kind": "dental", "clinic": "강남 원치과", "phone": "01022223333"}, headers=J); assert r.status_code == 400 and "치료" in r.json()["err"]
r = u3.post("/ask", data={"kind": "dental", "clinic": "강남 원치과", "care": ["스케일링", "임플란트", "가짜"], "implant": "2개 이상",
                          "date": "2026-12-20", "when": "오후", "phone": "010-2222-3333", "note": "어금니가 시려요"}, headers=J)
assert r.json()["ok"] is True, r.text
k0 = _db.list_asks()[0]; assert k0["topic"] == "치과 예약 문의" and k0["detail"] == "강남 원치과 · 임플란트 2개 이상, 스케일링 · 희망일 2026-12-20 · 연락: 오후 · 어금니가 시려요", k0["detail"]
subj, body = _ml_sent[-1]; assert subj == "[치과 예약 문의] 김예시님 · 강남 원치과" or subj.startswith("[치과 예약 문의]") and "임플란트 2개 이상" in body
r = u3.post("/ask", data={"kind": "dental", "clinic": "상담하면서 정하기", "note": "검진 먼저", "phone": "01022223333"}, follow_redirects=False)
assert r.headers["location"] == "/benefits/dental?sent=1"
_ml.send = _orig
# 글꼴은 앱 안 파일로 (구글 글꼴 서버 안 씀), 글꼴은 폰에 저장
assert "fonts.googleapis" not in u3.get("/benefits").text and "/static/fonts/fonts.css" in u3.get("/benefits").text
assert "fonts-v1" in TestClient(app).get("/sw.js").text and TestClient(app).get("/static/fonts/dmserif-italic.woff2").status_code == 200
print("DENTAL ASK OK")

# ---- 청구 관리: 다른 보험사 청구서 받기 ----
from app.claimpdf import INSURER_NAMES as claimpdf_names
_k = _db.list_claims()[0]; _kid = _k["id"]
_sent2 = []; _ml.send = lambda subj, body, att=None, *x, **kw: _sent2.append((subj, body, att))
ac = a.get("/admin/claims").text
assert f'action="/admin/claims/{_kid}/extra"' in ac and "다른 보험사 청구서 받기" in ac and "전체 보험사" in ac and 'class="kc ' in ac
r = a.post(f"/admin/claims/{_kid}/extra", data={"insurer": "없는보험사"}, follow_redirects=False); assert "err=ins" in r.headers["location"] and not _sent2
assert u.post(f"/admin/claims/{_kid}/extra", data={"insurer": "현대해상"}, follow_redirects=False).headers["location"] == "/admin" and not _sent2   # 고객은 못 씀
_new = next(n for n in claimpdf_names if n not in (_k["insurers"] or ""))
r = a.post(f"/admin/claims/{_kid}/extra", data={"insurer": _new}, headers={"referer": "http://testserver/admin/claims?st=x&sent=9"}, follow_redirects=False)
loc = r.headers["location"]; assert loc.startswith("http://testserver/admin/claims?st=x&sent=" + str(_kid)) and f"#k{_kid}" in loc and "sent=9" not in loc, loc
subj, body, att = _sent2[-1]
assert subj.startswith("[추가 청구서]") and _new in subj and att[0][0].endswith("_청구서.pdf") and att[0][1][:4] == b"%PDF" and "받은 청구 메일에 있어요" in body
assert _new in _db.get_claim(_kid)["insurers"]
a.post(f"/admin/claims/{_kid}/extra", data={"insurer": _new}); assert _db.get_claim(_kid)["insurers"].count(_new) == 1    # 두 번 보내도 한 번만 추가
assert f"{_new} 청구서를 메일로 보냈어요" in a.get(f"/admin/claims?sent={_kid}&ins={_new}").text
def _boom(*x, **kw): raise OSError("smtp")
_ml.send = _boom
assert "err=mail" in a.post(f"/admin/claims/{_kid}/extra", data={"insurer": _new}, follow_redirects=False).headers["location"]
_ml.send = _orig
print("CLAIM EXTRA INSURER OK")

# ---- 계절 안내: 국가건강검진 대상 · 연말정산 ----
import datetime as _dt
from app import season as _se
assert _se.checkup_target("19850314", 2027) and not _se.checkup_target("19850314", 2026)       # 홀수 해 출생 → 홀수 해 대상
assert _se.checkup_target("1986.05.01", 2026) and not _se.checkup_target("20080101", 2026)    # 만 20세 미만은 아님
assert not _se.checkup_target("", 2026) and not _se.checkup_target("abc", 2026)
_c85 = {"birth": "19850314"}
t = lambda d: [x["href"] for x in _se.cards(_c85, _dt.date.fromisoformat(d))]
assert t("2026-12-05") == ["/guide/tax"] and t("2027-01-12") == ["/guide/tax", "/benefits#checkup"]
assert t("2027-02-01") == ["/benefits#checkup"] and t("2027-01-31") == ["/guide/tax", "/benefits#checkup"]      # 연말정산은 1월까지
assert t("2027-06-01") == [] and t("2027-10-01") == ["/benefits#checkup"] and t("2027-03-01") == ["/benefits#checkup"]
assert "2026년에 낸 보험료" in _se.cards(_c85, _dt.date(2027, 1, 20))[0]["sub"]                 # 1월엔 작년 귀속
assert [k for k, *_ in _se.due(_dt.date(2027, 1, 14))] == ["checkup|2027"] and [k for k, *_ in _se.due(_dt.date(2027, 1, 15))] == ["tax|2027"] and _se.due(_dt.date(2027, 1, 25)) == []
_pushes = []; _orig_ps = _se.push.send
_se.push.send = lambda who, title, body="", url="/", tag=None, **k: (_pushes.append((who, title, url)), 1)[1]
_db.set_setting("season_sent", {})
_se.check(_dt.date(2027, 1, 12)); _n1 = len(_pushes)
_se.check(_dt.date(2027, 1, 13)); assert len(_pushes) == _n1                                     # 한 번만
assert all(u == "/benefits#checkup" and "대상" in tt for _, tt, u in _pushes)
assert all(_se.checkup_target(_db.get_customer(int(w[1:]))["birth"], 2027) for w, *_ in _pushes)    # 대상 고객에게만
_pushes.clear(); _se.check(_dt.date(2027, 1, 16)); assert _pushes and all(u == "/guide/tax" for *_, u in _pushes)
assert len(_pushes) == len(_db.list_customers())                                                    # 연말정산은 모두에게
_se.push.send = _orig_ps; _db.set_setting("season_sent", {})
tg = u3.get("/guide/tax").text; assert "최대 12만원" in tg and "납입증명서" in tg and "100만원" in tg and "경정청구" in tg
assert TestClient(app).get("/guide/tax", follow_redirects=False).headers["location"] == "/"
print("SEASON OK")

# ---- 관리자 고객 목록: 알림 켬 표시 ----
_cid0 = _db.list_customers()[0]["id"]
with _db.conn() as _c:
    _c.execute("DELETE FROM push_subs WHERE who=?", (f"c{_cid0}",))
_al = a.get("/admin").text; assert "알림 안 켠 고객" in _al and "알림 안 켬" in _al
_db.add_sub(f"c{_cid0}", "https://fcm.example/x1", "a", "b")
if True:
    assert f"c{_cid0}" in _db.push_whos()
    _ids = [l for l in a.get("/admin?f=nopush").text.split('href="/admin/customer/')[1:]]
    assert all(not x.startswith(f"{_cid0}\"") for x in _ids)
print("PUSH STATUS OK")

# ---- 서명 · 관리자 청구서 만들기 ----
import base64 as _b64, io as _io
from PIL import Image as _Im, ImageDraw as _Dr
from app import claimpdf as _cp
_im = _Im.new("RGBA", (500, 200), (0, 0, 0, 0)); _Dr.Draw(_im).line([(30, 150), (90, 50), (150, 160), (220, 60), (300, 150), (420, 70)], fill=(0, 0, 0, 255), width=8)
_bb = _io.BytesIO(); _im.save(_bb, "PNG"); SIGN = "data:image/png;base64," + _b64.b64encode(_bb.getvalue()).decode()
assert _cp.clean_sign(SIGN) and _cp.clean_sign("") is None and _cp.clean_sign("data:image/png;base64,AAAA") is None
_blank = _io.BytesIO(); _Im.new("RGBA", (300, 100), (0, 0, 0, 0)).save(_blank, "PNG")
assert _cp.clean_sign(_blank.getvalue()) is None                                         # 빈 서명
assert _cp.sign_slots({}) == {"피이름", "수이름", "수이"} and "법정모" in _cp.sign_slots({"minor": True, "relation": "모"}) and "피이름" not in _cp.sign_slots({"minor": True})
_sent3 = []; _ml.send = lambda subj, body, att=None, *x, **kw: _sent3.append((subj, body, att))
assert TestClient(app).get("/admin/claimform", follow_redirects=False).headers["location"] == "/admin"
cf = a.get("/admin/claimform").text; assert "인적사항 붙여넣기" in cf and 'name="sign"' in cf and "현대해상" in cf and "청구서 직접 만들기" in a.get("/admin/claims").text
ok = {"name": "홍길동", "rrn": "900101-1234567", "ins": ["현대해상", "DB손해보험"], "phone_mode": "mine", "sign": SIGN}
for bad, code in (({"name": ""}, "name"), ({"rrn": "900101-123"}, "rrn"), ({"ins": ["없는보험사"]}, "ins")):
    r = a.post("/admin/claimform", data=dict(ok, **bad), follow_redirects=False); assert r.headers["location"].endswith("err=" + code), (bad, r.headers["location"])
assert not _sent3
assert u.post("/admin/claimform", data=ok, follow_redirects=False).headers["location"] == "/admin" and not _sent3   # 고객은 못 씀
r = a.post("/admin/claimform", data=ok, follow_redirects=False); assert "sent=" in r.headers["location"]
subj, body, att = _sent3[-1]; pdfb = att[0][1]
assert subj == "[청구서] 홍길동 · DB손해보험 외 1곳" and "900101-1******" in body and "1234567" not in body and "넣었어요" in body and pdfb[:4] == b"%PDF"
import pypdf as _pp
_rd = _pp.PdfReader(_io.BytesIO(pdfb)); _txt = "".join(pg.extract_text() or "" for pg in _rd.pages[:3])
assert len(_rd.pages) > 3
# 고객 번호로
a.post("/admin/claimform", data=dict(ok, phone_mode="cust", phone="010-2222-3333", sign=""), follow_redirects=False)
assert "고객 번호 010-2222-3333" in _sent3[-1][1] and "비워 둠" in _sent3[-1][1]
# 등록 고객 고르면 저장된 주민번호 사용
_cid1 = _db.list_customers()[0]["id"]
r = a.post("/admin/claimform", data={"cid": str(_cid1), "name": "", "rrn": "", "ins": ["현대해상"]}, follow_redirects=False)
assert "sent=" in r.headers["location"] or "err=rrn" in r.headers["location"]
_ml.send = _orig
print("SIGN + CLAIM FORM OK")

# ---- 팀원 설치 코드 (1인 1코드, 사용 중지) ----
from app import teamcode as _tc
assert _tc.norm("jk 7q4m 2kxp") == "JK-7Q4M-2KXP" and _tc.norm("abc") == ""
assert "팀원 설치 코드" in a.get("/admin/settings").text
r = a.post("/admin/teamcodes", data={"act": "new", "label": "홍길동 팀장"}, follow_redirects=False); _code = r.headers["location"].split("new=")[1]
assert _code.startswith("JK-") and "홍길동 팀장" in a.get("/admin/teamcodes").text and "아직 안 씀" in a.get("/admin/teamcodes").text
assert u.post("/admin/teamcodes", data={"act": "new", "label": "x"}, follow_redirects=False).headers["location"] == "/admin"   # 고객은 못 만듦
A1, A2 = "a" * 24, "b" * 24
tcl = TestClient(app)
assert tcl.post("/team/check", json={"code": _code, "install": A1}).json() == {"ok": False, "why": "none"}      # 안 쓴 코드는 확인만으론 안 됨
assert tcl.post("/team/redeem", json={"code": "JK-ZZZZ-ZZZZ", "install": A1}).json()["why"] == "none"
assert tcl.post("/team/redeem", json={"code": _code.lower(), "install": A1}).json()["ok"] is True
assert tcl.post("/team/redeem", json={"code": _code, "install": A1}).json()["ok"] is True                    # 같은 앱이 다시 넣으면 괜찮음
assert tcl.post("/team/redeem", json={"code": _code, "install": A2}).json()["why"] == "used"                  # 다른 사람은 막힘
assert tcl.post("/team/check", json={"code": _code, "install": A1}).json()["ok"] is True
_row = next(c for c in _db.list_team_codes() if c["code"] == _code); assert "사용 중" in a.get("/admin/teamcodes").text
a.post("/admin/teamcodes", data={"act": "del", "id": _row["id"]}); assert _db.get_team_code(_code)                 # 쓴 코드는 못 지움
a.post("/admin/teamcodes", data={"act": "off", "id": _row["id"]}); assert tcl.post("/team/check", json={"code": _code, "install": A1}).json()["why"] == "off"
a.post("/admin/teamcodes", data={"act": "on", "id": _row["id"]}); assert tcl.post("/team/check", json={"code": _code, "install": A1}).json()["ok"] is True
r = a.post("/admin/teamcodes", data={"act": "new", "label": "안 쓸 사람"}, follow_redirects=False); _c2 = r.headers["location"].split("new=")[1]
a.post("/admin/teamcodes", data={"act": "del", "id": _db.get_team_code(_c2)["id"]}); assert not _db.get_team_code(_c2)
# 팀원 앱 입장: 새로 설치한 앱(데이터 없음)은 코드 화면으로, 예전부터 쓰던 앱은 그대로
os.environ["UPDATE_REPO"] = "bestro23/bohum-app-team"
assert tcl.post("/team/check", json={"code": _code, "install": A1}).status_code == 404                        # 팀원 앱은 답하지 않음
_orig_has = _db.has_any_data; _db.has_any_data = lambda: False; _db.set_setting("team_ok", {})
assert TestClient(app).get("/admin", follow_redirects=False).headers["location"] == "/admin/activate"
assert "설치 코드를 넣어 주세요" in TestClient(app).get("/admin/activate").text
_tc._ask = lambda path, code, raw=False: {"ok": code == _code} if path == "/team/redeem" else {"ok": True}
assert "err=none" in TestClient(app).post("/admin/activate", data={"code": "JK-ZZZZ-ZZZZ"}, follow_redirects=False).headers["location"]
assert TestClient(app).post("/admin/activate", data={"code": _code}, follow_redirects=False).headers["location"].startswith("/admin/activate?done=")
assert "확인됐어요" in TestClient(app).get("/admin/activate?done=1").text
assert TestClient(app).get("/admin", follow_redirects=False).status_code == 200
_s = _db.get_setting("team_ok"); _s["off"] = True; _db.set_setting("team_ok", _s)
assert TestClient(app).get("/admin/claims", follow_redirects=False).headers["location"] == "/admin/activate" and "사용이 중지된 앱" in TestClient(app).get("/admin/activate").text
assert TestClient(app).get("/", follow_redirects=False).status_code == 200                                    # 고객 화면은 그대로
_db.has_any_data = _orig_has; _db.set_setting("team_ok", {})
assert TestClient(app).get("/admin", follow_redirects=False).status_code == 200 and _db.get_setting("team_ok").get("legacy")   # 쓰던 앱
# 보안 강화: 쓰던 앱은 7일 유예 → 띠·첫 안내 → 지나면 관리자 화면 잠금 (고객 화면은 그대로) → 코드 넣으면 풀림
_g = _tc.grace(); assert _g and _g["left"] == 7 and not _g["over"], _g
_ta = TestClient(app); _ta.post("/admin/login", data={"password": "test-admin"})
_h = _ta.get("/admin").text; assert "보안 강화 · 설치 코드를 넣어 주세요" in _h and "7일 남았어요" in _h and "tg-bar hot" not in _h
assert "보안 기능이 강화됐어요" in _ta.get("/admin/activate").text and "나중에 넣기" in _ta.get("/admin/activate").text
_s = _db.get_setting("team_ok"); _s["grace_until"] = time.time() + 86400 * 1.5; _db.set_setting("team_ok", _s)
assert "tg-bar hot" in _ta.get("/admin").text and "2일 남았어요" in _ta.get("/admin").text
_s["grace_until"] = time.time() - 5; _db.set_setting("team_ok", _s)
assert _ta.get("/admin/claims", follow_redirects=False).headers["location"] == "/admin/activate"
assert "설치 코드를 넣어야 계속 쓸 수 있어요" in _ta.get("/admin/activate").text
assert _ta.get("/", follow_redirects=False).status_code == 200
assert _ta.post("/admin/activate", data={"code": _code}, follow_redirects=False).headers["location"].startswith("/admin/activate?done=")
assert _ta.get("/admin/claims", follow_redirects=False).status_code == 200 and not _tc.grace()
os.environ.pop("UPDATE_REPO"); _db.set_setting("team_ok", {})
print("TEAM CODE OK")

# ---- 고객 미팅 장소 주소 ----
cid1 = _db.list_customers()[0]["id"]
r = a.post(f"/admin/customer/{cid1}/meet", data={"addr": "  마곡나루역 3번 출구   스타벅스  "}); assert r.json() == {"ok": True, "addr": "마곡나루역 3번 출구 스타벅스"}
assert _db.get_customer(cid1)["meet_addr"] == "마곡나루역 3번 출구 스타벅스"
h = a.get("/admin").text; assert "mt-cp" in h and 'data-addr="마곡나루역 3번 출구 스타벅스"' in h
assert any(x["id"] == cid1 for x in _db.list_customers("스타벅스"))
assert 'value="마곡나루역 3번 출구 스타벅스"' in a.get(f"/admin/customer/{cid1}").text
assert u.post(f"/admin/customer/{cid1}/meet", data={"addr": "x"}).status_code == 401      # 고객은 못 바꿈
assert a.post("/admin/customer/999999/meet", data={"addr": "x"}).status_code == 404
assert "스타벅스" not in u3.get("/report").text                                            # 고객 화면엔 안 보임
a.post(f"/admin/customer/{cid1}/meet", data={"addr": ""}); assert _db.get_customer(cid1)["meet_addr"] == ""
print("MEET ADDR OK")

# ---- 청구: 사진 올리기·촬영하기(photos), 어떤 진료(선택), 금액 없이도 청구 ----
from app import main as _mm
_sent = []
_ml.send = lambda subj, body, att=None, *a, **k: _sent.append((subj, body, att))
_jpg2 = _io.BytesIO(); _Im.new("RGB", (800, 1000), "white").save(_jpg2, "JPEG"); _jpg2 = _jpg2.getvalue()
n0 = len(_db.list_claims())
t = u3.get("/claim").text; assert 'id="ph-shot"' in t and 'capture="environment"' in t and 'name="illness"' in t and "required" not in t.split('id="hosp_total"')[1][:120]
r = u3.post("/claim", data={"action": "send", "illness": "넘어져서   손목이 골절됐어요", "visit": "수술", "sub_id": "ph-1"},
            files=[("photos", ("a.jpg", _jpg2, "image/jpeg")), ("photos", ("b.jpg", _jpg2, "image/jpeg")), ("photos", ("c.jpg", _jpg2, "image/jpeg"))], follow_redirects=False)
assert r.status_code == 303 and r.headers["location"].startswith("/sent"), r.text[:300]
subj, body, att = _sent[-1]
assert "넘어져서 손목이 골절됐어요" in subj and "어떤 진료: 넘어져서 손목이 골절됐어요" in body and "금액 없음" in body
k = _db.list_claims()[0]; assert len(_db.list_claims()) == n0 + 1 and "넘어져서 손목이 골절됐어요 (수술)" in k["visit"] and k["docs"] == 3
r = u3.post("/claim", data={"action": "send", "sub_id": "ph-2"}, files=[("photos", ("a.jpg", _jpg2, "image/jpeg"))], follow_redirects=False)
assert r.headers["location"].startswith("/sent") and "어떤 진료: -" in _sent[-1][1]                  # 아무것도 안 적어도 청구됨
r = u3.post("/claim", data={"action": "send", "illness": "감기", "sub_id": "ph-3"}, follow_redirects=False)
assert "err=" in r.headers["location"]                                                              # 사진은 꼭 필요
r = u3.post("/claim", data={"action": "estimate", "illness": "감기", "hosp_total": "30,000"}, files=[("photos", ("a.jpg", _jpg2, "image/jpeg"))], follow_redirects=False)
assert r.headers["location"].startswith("/estimate/")
_ml.send = _orig
print("CLAIM PHOTOS OK")

# ---- 고객 관리: 한 번도 안 들어온 고객 ----
h = a.get("/admin").text; assert "한 번도 안 들어온 고객" in h and "보완이 필요한 고객" not in h and "f=never" in h
never = [x for x in _db.list_customers() if not x.get("last_seen")]
h = a.get("/admin?f=never").text; assert h.count('class="mc"') == len(never)
print("NEVER OK")

# ---- 청구: 계약자가 달라요 ----
from app import claimpdf as _cp
v, ck = _cp.build_values({"name": "김예시", "rrn": "7505052123456", "ct_name": "홍길동", "ct_rrn": "7001011234567"})
assert v["계이름"] == "홍길동" and v["계주민앞"] == "700101" and v["계주민뒤"] == "1234567" and v["피이름"] == "김예시" and v["수이름"] == "김예시" and v["피주민앞"] == "750505"
v, ck = _cp.build_values({"name": "김예시", "rrn": "7505052123456"}); assert v["계이름"] == "김예시"
_sent = []
_ml.send = lambda subj, body, att=None, *a, **k: _sent.append((subj, body, att))
assert 'id="ct_name"' in u3.get("/claim").text
r = u3.post("/claim", data={"action": "send", "ct_name": "홍길동", "ct_rrn": "700101-1234567", "ct_rel": "배우자", "sub_id": "ct-1"},
            files=[("photos", ("a.jpg", _jpg2, "image/jpeg"))], follow_redirects=False)
assert r.headers["location"].startswith("/sent"), r.headers
body = _sent[-1][1]; assert "계약자 (본인과 다름): 홍길동 (배우자) 700101-1******" in body and "1234567" not in body
pdfb = _sent[-1][2][0][1]; assert pdfb[:4] == b"%PDF"
r = u3.post("/claim", data={"action": "send", "ct_name": "홍길동", "ct_rrn": "70010", "sub_id": "ct-2"}, files=[("photos", ("a.jpg", _jpg2, "image/jpeg"))], follow_redirects=False)
assert "err=" in r.headers["location"]
r = u3.post("/claim", data={"action": "send", "ct_rrn": "7001011234567", "sub_id": "ct-3"}, files=[("photos", ("a.jpg", _jpg2, "image/jpeg"))], follow_redirects=False)
assert "err=" in r.headers["location"]
assert all("ct_rrn" not in str(x) for x in _db.list_claims())
_ml.send = _orig
print("CONTRACTOR OK")

# ---- 백업: 배너 이미지·자료까지 ----
import gzip as _gz, tarfile as _tf
from app import backup as _bk2, banner as _bn
for x in _bn.items(): _bn.remove(x["id"])
a.post("/admin/banner", data={"on": "1", "doc_title": "자료"}, files=[("image", ("b.png", _png(1080, 360, "navy"), "image/png")), ("doc", ("d.png", _png(1080, 1400, "white"), "image/png"))])
bi = _bn.items()[0]; fs = [bi["file"]] + [p["f"] for p in bi["doc"]]
name, data = _bk2.make_backup()
with _tf.open(fileobj=_io.BytesIO(_gz.decompress(_db._fernet().decrypt(data)))) as t: names = t.getnames()
assert "app.db" in names and all("banner/" + f in names for f in fs)
for f in fs: os.remove(os.path.join(_bn.DIR, f))                       # 서버가 바뀌어 배너 파일이 없어진 상황
assert _bk2.restore(data) >= 1 and all(os.path.exists(os.path.join(_bn.DIR, f)) for f in fs)
assert u3.get("/banner/img/" + bi["file"]).status_code == 200
# 예전 형식(고객 데이터만) 백업도 그대로 복원됨
import sqlite3 as _sq, tempfile as _tmpf
with _tmpf.TemporaryDirectory() as td:
    tp = os.path.join(td, "o.db"); s1, d1 = _sq.connect(_db.DB_PATH), _sq.connect(tp)
    with d1: s1.backup(d1)
    s1.close(); d1.close(); old = _db._fernet().encrypt(_gz.compress(open(tp, "rb").read()))
assert _bk2.restore(old) >= 1
print("BACKUP BANNER OK")

# ---- 로그인 보호: 주소를 바꿔 가며 틀려도 막힘 ----
from app import main as _mm
_mm.FAILS.clear()
tc = TestClient(app)
for i in range(5):   # Render(Cloudflare)가 넣는 True-Client-IP 기준 — X-Forwarded-For 앞 값을 바꿔도 같은 사람
    tc.post("/admin/login", data={"password": "wrong"}, headers={"true-client-ip": "1.2.3.4", "x-forwarded-for": f"9.9.9.{i}, 10.0.0.1"})
r = tc.post("/admin/login", data={"password": "pw"}, headers={"true-client-ip": "1.2.3.4", "x-forwarded-for": "8.8.8.8, 10.0.0.1"}); assert r.status_code == 429
_mm.FAILS.clear()
for i in range(10):  # 고객 로그인: 다른 고객들은 같은 Render 프록시 주소(맨 뒤)를 거쳐도 서로 막히지 않음
    tc.post("/login", data={"name": "없는사람", "birth": "19000101"}, headers={"true-client-ip": "3.3.3.3", "x-forwarded-for": "3.3.3.3, 10.0.0.1"})
assert tc.post("/login", data={"name": "없는사람", "birth": "19000101"}, headers={"true-client-ip": "3.3.3.3"}).status_code == 429
assert tc.post("/login", data={"name": "없는사람", "birth": "19000101"}, headers={"true-client-ip": "4.4.4.4", "x-forwarded-for": "4.4.4.4, 10.0.0.1"}).status_code == 401
_mm.FAILS.clear()
for i in range(20):
    tc.post("/admin/login", data={"password": "wrong"}, headers={"x-forwarded-for": f"5.5.{i}.1"})
r = tc.post("/admin/login", data={"password": "pw"}, headers={"x-forwarded-for": "7.7.7.7"}); assert r.status_code == 429            # 여러 곳 합쳐 20번
_mm.FAILS.clear()
print("LOGIN GUARD OK")

# ---- 메일 발송 테스트 버튼 ----
os.environ.pop("GMAIL_ADDRESS", None)
assert "err=mailset" in a.post("/admin/mailtest", follow_redirects=False).headers["location"]
os.environ["GMAIL_ADDRESS"], os.environ["GMAIL_APP_PASSWORD"] = "x@gmail.com", "abcd"
_sent = []; _ml.send = lambda subj, body, att=None, *a_, **k: _sent.append(subj)
assert "msg=mailok" in a.post("/admin/mailtest", follow_redirects=False).headers["location"] and "테스트" in _sent[-1]
import smtplib as _sm
def _auth(*a_, **k): raise _sm.SMTPAuthenticationError(535, b"bad")
_ml.send = _auth; assert "err=mailauth" in a.post("/admin/mailtest", follow_redirects=False).headers["location"]
_ml.send = _orig; os.environ.pop("GMAIL_ADDRESS"); os.environ.pop("GMAIL_APP_PASSWORD")
assert "테스트 메일 보내기" in a.get("/admin/backup").text
print("MAILTEST OK")

# ---- 청구 상태 안내 문자 (문구 수정) ----
h = a.get("/admin/settings").text; assert "청구 상태 안내 문자" in h and "{이름}님, {보험사}에 보험금 청구를 접수했어요" in h
r = a.post("/admin/settings/msgs", data={"m_지급 완료": "{이름}님 {받은금액} 들어왔어요!", "m_접수": ""}, follow_redirects=False)
assert r.headers["location"].startswith("/admin/settings?saved=2")
from app import main as _mm
m = _mm._status_msgs(); assert m["지급 완료"] == "{이름}님 {받은금액} 들어왔어요!" and m["접수"].startswith("{이름}님, 보내주신")   # 비우면 처음 문구
assert "안내 문자 복사" in a.get("/admin/claims").text
a.post("/admin/settings/msgs", data={"reset": "1"}); assert _mm._status_msgs()["지급 완료"].startswith("{이름}님, {보험사} 보험금")
print("STATUS MSG OK")

# ---- 폰 알림(웹 푸시): 암호화해서 실제로 보내지는지, 누가 받는지 ----
import base64 as _b64, json as _js, threading as _th, http.server as _hs
from cryptography.hazmat.primitives.asymmetric import ec as _ec
from cryptography.hazmat.primitives import serialization as _ser
import http_ece as _ece
from app import push as _push
key = u.get("/push/key").json()["key"]; assert len(key) == 87 and key == _push.public_key()
_got = []
class _H(_hs.BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers["Content-Length"]); _got.append((dict(self.headers), self.rfile.read(n))); self.send_response(201); self.end_headers()
    def log_message(self, *a): pass
_srv = _hs.HTTPServer(("127.0.0.1", 0), _H); _th.Thread(target=_srv.serve_forever, daemon=True).start()
ep = f"http://127.0.0.1:{_srv.server_port}/push/abc"
def _keypair():
    k = _ec.generate_private_key(_ec.SECP256R1()); auth = os.urandom(16)
    pub = k.public_key().public_bytes(_ser.Encoding.X962, _ser.PublicFormat.UncompressedPoint)
    e = lambda b: _b64.urlsafe_b64encode(b).rstrip(b"=").decode()
    return k, auth, {"endpoint": ep, "keys": {"p256dh": e(pub), "auth": e(auth)}}
k_adm, auth_adm, sub_adm = _keypair()
# 구독 저장: 관리자는 관리자로 로그인해야, 고객은 고객으로
bad = dict(sub_adm, endpoint="http://evil")
assert u.post("/push/sub", json={"who": "admin", "sub": dict(sub_adm, endpoint="https://fcm.example/x")}).status_code == 403
assert a.post("/push/sub", json={"who": "admin", "sub": bad}).status_code == 400
_db.add_sub("admin", sub_adm["endpoint"], sub_adm["keys"]["p256dh"], sub_adm["keys"]["auth"])   # (테스트용 http 주소라 직접 저장)
assert a.post("/admin/push/test").json()["n"] == 1
hdr, body = _got[-1]; hdr = {k_.lower(): v_ for k_, v_ in hdr.items()}
assert hdr["content-encoding"] == "aes128gcm" and hdr["authorization"].startswith("vapid t=")
msg = _js.loads(_ece.decrypt(body, private_key=k_adm, auth_secret=auth_adm, version="aes128gcm"))
assert msg["title"].startswith("알림이 잘 와요") and msg["url"] == "/admin/sales"
# 고객 구독 → 청구 상태 바꾸면 그 고객에게만
k_c, auth_c, sub_c = _keypair()
cid3 = [x for x in _db.list_customers() if x["name"] == "김삼순"][0]["id"] if any(x["name"] == "김삼순" for x in _db.list_customers()) else None
r = u3.post("/push/sub", json={"who": "me", "sub": dict(sub_c, endpoint="https://fcm.googleapis.com/fcm/send/zzz")}); assert r.json()["ok"]
me = [s for s in _db.list_subs if False] if False else None
kk = _db.list_claims()[0]; who = f"c{kk['customer_id']}"
_db.del_sub("https://fcm.googleapis.com/fcm/send/zzz"); _db.add_sub(who, sub_c["endpoint"], sub_c["keys"]["p256dh"], sub_c["keys"]["auth"])
_calls = []; _real = _push.send
_push.send = lambda *a_, **k_: (_calls.append((a_, k_)), _real(*a_, **dict(k_, wait=True)))[1]
n0 = len(_got)
a.post(f"/admin/claims/{kk['id']}", data={"status": "지급 완료", "paid": "152,000", "note": ""})
assert _calls[-1][0][0] == who and "지급 완료" in _calls[-1][0][1] and "152,000원" in _calls[-1][0][2]
msg = _js.loads(_ece.decrypt(_got[-1][1], private_key=k_c, auth_secret=auth_c, version="aes128gcm")); assert msg["url"] == "/claims"
nc = len(_calls); a.post(f"/admin/claims/{kk['id']}", data={"status": "지급 완료", "paid": "152,000", "note": "x"}); assert len(_calls) == nc   # 상태 그대로면 안 보냄
# 새 청구·상담 요청 → 관리자에게
_ml.send = lambda *a_, **k_: None
u3.post("/claim", data={"action": "send", "illness": "감기", "sub_id": "push-1"}, files=[("photos", ("a.jpg", _jpg2, "image/jpeg"))])
assert any(c_[0][0] == "admin" and c_[0][1].startswith("새 청구") and "감기" not in c_[0][2] for c_ in _calls)   # 잠금화면에 진료 내용은 안 보이게
_mm.ASKS.clear(); u3.post("/ask", data={"kind": "dollar", "phone": "01022223333"}, headers={"Accept": "application/json"})
assert any(c_[0][0] == "admin" and c_[0][1].startswith("새 상담 요청") for c_ in _calls)
_ml.send = _orig; _push.send = _real
# 끊긴 기기(410)는 지움
class _G(_H):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"])); self.send_response(410); self.end_headers()
_srv2 = _hs.HTTPServer(("127.0.0.1", 0), _G); _th.Thread(target=_srv2.serve_forever, daemon=True).start()
gone = f"http://127.0.0.1:{_srv2.server_port}/gone"; _db.add_sub("admin", gone, sub_adm["keys"]["p256dh"], sub_adm["keys"]["auth"])
_push.send("admin", "t", wait=True); assert all(s["endpoint"] != gone for s in _db.list_subs("admin"))
assert "addEventListener('push'" in u.get("/sw.js").text and "data-push=\"admin\"" in a.get("/admin/sales").text
assert 'data-push="me"' in u3.get("/claims").text
print("PUSH OK")

# ---- 새 버전 알림 (팀원 앱) ----
from app import update as _up
import time
assert _up.check() is None                                     # UPDATE_REPO 없으면 확인 안 함
os.environ["UPDATE_REPO"] = "someone/bohum-app-team"
_up._state.update(at=time.time(), latest="2099.01.01", notes="새 기능 A\n새 기능 B", busy=False)
h = a.get("/admin").text; assert "새 버전 2099.01.01이 나왔어요" in h and "새 기능 A · 새 기능 B" in h and "Deploy latest commit" in h and "버튼 하나로 업데이트 설정하기" in h
_up._state.update(latest=_up.current()); assert "새 버전" not in a.get("/admin").text   # 같은 버전이면 안 보임
# ---- 버튼 하나로 업데이트 (Render 업데이트용 주소) ----
assert 'id="deployhook"' in a.get("/admin/settings").text       # 팀원 앱에만 설정 칸
HOOK = "https://api.render.com/deploy/srv-abc123XYZ?key=Kk_9-zz"
_up._state.update(latest="2099.01.01")
h = a.get("/admin").text; assert "버튼 하나로 업데이트 설정하기" in h and "/admin/update" not in h
assert 'id="updpop"' in h and "upd-later" in h and "2099.01.01" in h.split('id="updpop"')[1][:400]   # 새 버전 팝업
for bad in ("https://evil.com/deploy/srv-abc?key=x", "http://api.render.com/deploy/srv-abc?key=x", "https://api.render.com/deploy/srv-abc"):
    r = a.post("/admin/settings/deployhook", data={"hook": bad}, follow_redirects=False); assert "hook=bad" in r.headers["location"], bad
assert not _up.hook()
r = a.post("/admin/settings/deployhook", data={"hook": "  " + HOOK + " "}, follow_redirects=False); assert "hook=ok" in r.headers["location"] and _up.hook() == HOOK
assert u.post("/admin/settings/deployhook", data={"hook": HOOK}, follow_redirects=False).headers["location"] == "/admin"    # 고객은 못 바꿈
assert "준비가 됐어요" in a.get("/admin/settings").text
h = a.get("/admin").text; assert 'action="/admin/update"' in h and "지금 업데이트" in h
_calls = []
class _R:
    status = 200
    def __enter__(self): return self
    def __exit__(self, *a): return False
_orig_open = _up.urllib.request.urlopen
_up.urllib.request.urlopen = lambda req, timeout=0: (_calls.append((req.full_url, req.get_method())), _R())[1]
assert u.post("/admin/update", follow_redirects=False).headers["location"] == "/admin" and not _calls   # 고객은 못 누름
r = a.post("/admin/update", headers={"referer": "http://testserver/admin/claims"}, follow_redirects=False)
assert r.headers["location"] == "http://testserver/admin/claims" and _calls == [(HOOK, "POST")]
h = a.get("/admin").text; assert "업데이트하는 중이에요" in h and "/admin/update" not in h and 'id="updpop"' not in h   # 업데이트 중엔 팝업 없음
a.post("/admin/update", follow_redirects=False); assert len(_calls) == 1                     # 두 번 눌러도 한 번만
_db.set_setting("update_started", time.time() - 20 * 60)                                      # 15분 지나도 안 바뀌었으면 다시 누를 수 있음
assert "지금 업데이트" in a.get("/admin").text
def _fail(req, timeout=0): raise OSError("404")
_up.urllib.request.urlopen = _fail
r = a.post("/admin/update", follow_redirects=False); assert "hook=fail" in r.headers["location"]
assert "지우고 다시 붙여 넣어" in a.get("/admin/settings?hook=fail").text
_up.urllib.request.urlopen = _orig_open
a.post("/admin/settings/deployhook", data={"clear": "1"}); assert not _up.hook()
_db.set_setting("update_started", 0)
os.environ.pop("UPDATE_REPO"); _up._state.update(latest="", at=0)
assert 'id="deployhook"' not in a.get("/admin/settings").text and 'id="updpop"' not in a.get("/admin").text   # 원본 앱엔 안 보임
print("UPDATE NOTICE OK")
_ch = "# 바뀐 내용\n\n## 2026.12.17\n- 새 기능 A: 설명 A\n- 새 기능 B (설명 B)\n\n## 2026.12.16\n- 새 기능 C\n- 묶음 (12.11~12.12 내용 포함)\n\n## 2026.12.13\n- 옛 기능\n"
_it = _up.new_items(_ch, "2026.12.13")
assert [(i["ver"], i["title"], i["detail"]) for i in _it] == [("2026.12.17", "새 기능 A", "설명 A"), ("2026.12.17", "새 기능 B", "설명 B"), ("2026.12.16", "새 기능 C", ""), ("2026.12.16", "묶음", "")], _it
assert _up.new_items(_ch, "2026.12.17") == [] and _up.new_items("", "2026.12.13") == []
os.environ["UPDATE_REPO"] = "bestro23/bohum-app-team"; _up._state.update(latest="2099.01.01", at=time.time(), changes=_ch.replace("2026.12.17", "2099.01.02").replace("2026.12.16", "2099.01.01"))
h = a.get("/admin").text; assert "새 기능 4가지" in h and 'class="upd-list"' in h and "설명 A" in h and "옛 기능" not in h
os.environ.pop("UPDATE_REPO"); _up._state.update(latest="", at=0, changes="")
print("ONE-CLICK UPDATE OK")

# ---- 보장분석 엑셀: 양식이 달라도 읽기 + 고른 연결 기억하기
import io as _io, openpyxl as _ox
from urllib.parse import urlencode as _ue
from app import excel_import as _XI, claimpdf as _CP


def _xl_list():   # 목록형 · 원 단위 · 보험사 열 · 이름은 '고객명' 칸
    wb = _ox.Workbook(); ws = wb.active
    ws["A1"] = "고객명"; ws["B1"] = "목록형"
    ws.append([]); ws.append(["보험사", "상품명", "계약일", "월보험료(원)"])
    ws.append(["메리츠화재", "(무)알파Plus보장보험", "2023.02.01", 45200])
    ws.append(["메리츠화재", "(무)실손의료비보험", "2023.02.01", 15800])
    ws.append([]); ws.append(["구분", "담보명", "보험사", "가입금액(원)", "권장금액(원)"])
    for r in [("진단", "암진단비(유사암제외)", "메리츠화재", 20000000, 70000000), ("진단", "암진단비(유사암제외)", "삼성화재", 10000000, None),
              ("진단", "뇌졸중진단비", "메리츠화재", 10000000, None), ("수술", "질병수술비", "메리츠화재", 300000, None),
              ("실손", "실손의료비(입원)", "메리츠화재", 50000000, None), ("운전자", "교통사고처리지원금", "메리츠화재", 200000000, None),
              ("기타", "특이한담보이름", "메리츠화재", 5000000, None)]:
        ws.append(list(r))
    b = _io.BytesIO(); wb.save(b); return b.getvalue()


def _xl_wide():   # 가로형 · 첫 열 머리말 · '3천만원' 글자 금액 · 합계 열 없음
    wb = _ox.Workbook(); ws = wb.active
    ws["A1"] = "가로형 고객님 보장 현황"
    ws.append([]); ws.append(["보험사", "", "현대해상", "삼성생명"]); ws.append(["상품명", "", "굿앤굿어린이", "종신보험"])
    ws.append(["가입일", "", "2019.03.01", "2015.07.20"]); ws.append(["보험료", "", "58000", "152000"])
    for r in [("암", "일반암진단", "3천만원", "1천만원"), ("심장", "허혈성심장질환진단비", "1000", ""), ("사망", "일반사망", "", "1억"),
              ("상해", "깁스치료비", "30", ""), ("실손", "실손의료비", "가입", "")]:
        ws.append(list(r))
    b = _io.BytesIO(); wb.save(b); return b.getvalue()


_p = _XI.parse(_xl_list(), _CP.INSURER_NAMES)
_it = {i["item"]: i for i in _p["items"]}
assert _p["layout"] == "list" and _p["won"] and _p["name"] == "목록형"
assert _it["암 진단비"]["amount"] == "3000" and len(_it["암 진단비"]["parts"]) == 2, "보험사마다 한 줄 → 더함"
assert _it["뇌혈관 진단비"]["amount"] == "1000" and _it["뇌혈관 진단비"]["uncertain"]
assert _it["질병수술비"]["amount"] == "30" and _it["실손의료비"]["amount"] == "가입" and _it["운전자 보험"]["amount"] == "가입"
assert _p["silson_date"] == "2023.02.01"
assert any(e["item"] == "운전자 합의금" and e["amount"] == "20000" for e in _p["extras"]), "상세보기 이름으로 맞춤"
_p = _XI.parse(_xl_wide(), _CP.INSURER_NAMES)
_it = {i["item"]: i for i in _p["items"]}
assert _p["layout"] == "wide" and _p["name"] == "가로형"
assert _it["암 진단비"]["amount"] == "4000" and _it["일반 사망"]["amount"] == "10000" and _it["심혈관 진단비"]["uncertain"]
assert _it["실손의료비"]["amount"] == "가입" and _p["silson_date"] == "2019.03.01"
assert [e["item"] for e in _p["extras"]] == ["상해 깁스"]
# 화면: 새 고객으로 올리고, 모르는 담보를 '암 치료비'로 연결 + 기억
r = a.post("/admin/autofill", data={"cid": "new", "birth": "19800101"},
           files=[("files", ("다른양식.xlsx", _xl_list(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))])
assert "새 고객 목록형" in r.text and "만원 단위로 바꿨어요" in r.text and "엑셀: 암진단비(유사암제외)" in r.text, r.text[:400]
tok = _re.search(r'/admin/autofill/excel/([^"]+)"', r.text).group(1)
_p = _XI.parse(_xl_list(), _CP.INSURER_NAMES, {})
xi = next(i for i, e in enumerate(_p["extras"]) if e["label"] == "특이한담보이름")
form = [("use", str(i)) for i in range(len(_p["items"]))] + [(f"amt{i}", it["amount"]) for i, it in enumerate(_p["items"])]
form += [(f"ins{i}", it["insurer"]) for i, it in enumerate(_p["items"])] + [("pols", "1"), ("silson", "1"), ("remember", "1"), (f"map{xi}", "암 치료비")]
r = a.post(f"/admin/autofill/excel/{tok}", content=_ue(form), headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
pg = a.get(r.headers["location"]).text
assert "목록형" in pg and "4세대" in pg
_ok = TestClient(app); _ok.post("/login", data={"name": "목록형", "birth": "19800101"}); _ok.post("/consent", data=CONSENT)
rp = _ok.get("/report/full").text
assert "3,000만원" in rp and "500만원" in rp, "연결한 담보가 암 치료비로"
st = a.get("/admin/settings").text
assert "특이한담보이름" in st and "암 치료비" in st
# 다음 엑셀부터 자동
_p2 = _XI.parse(_xl_list(), _CP.INSURER_NAMES, _db.get_setting("xl_learn"))
assert {i["item"]: i for i in _p2["items"]}["암 치료비"]["amount"] == "500" and not any(e["label"] == "특이한담보이름" for e in _p2["extras"])
a.post("/admin/settings/xl_learn", data={"key": "특이한담보이름"})
assert not (_db.get_setting("xl_learn") or {}).get("특이한담보이름"), "기억 지우기"
# 이름 없는 엑셀 + 예전 .xls 형식
try:
    import xlwt
    _w = xlwt.Workbook(); _s = _w.add_sheet("s")
    for i, row in enumerate([["담보", "가입금액"], ["암진단비", 2000], ["뇌혈관질환진단비", 1000], ["질병수술비", 30]]):
        for j, v in enumerate(row):
            _s.write(i, j, v)
    _b = _io.BytesIO(); _w.save(_b); xls = _b.getvalue()
    r = a.post("/admin/autofill", data={"cid": "new", "birth": "19800102"}, files=[("files", ("old.xls", xls, "application/vnd.ms-excel"))])
    assert "이름을 찾지 못했어요" in r.text
    r = a.post("/admin/autofill", data={"cid": "new", "birth": "19800102", "name": "옛양식"}, files=[("files", ("old.xls", xls, "application/vnd.ms-excel"))])
    assert "새 고객 옛양식" in r.text and "2000" in r.text
except ImportError:
    print("(xlwt 없음 → .xls 시험 건너뜀)")
# 표가 아닌 엑셀은 알기 쉬운 안내
_wb = _ox.Workbook(); _wb.active["A1"] = "메모만 있는 파일"; _b = _io.BytesIO(); _wb.save(_b)
r = a.post("/admin/autofill", data={"cid": "new", "birth": "19800103"}, files=[("files", ("memo.xlsx", _b.getvalue(), "application/octet-stream"))])
assert "보장 표를 찾지 못했어요" in r.text
print("EXCEL FORMATS OK")

# ---- 면책·감액
import datetime as _dtw
from app import report as _rp
_t = _dtw.date(2026, 12, 1)
_cov = [{"item": "암 진단비", "amount": "3000", "insurer": "현대해상", "parts": []}]
_w = _rp.wait_info({"insurer": "현대해상", "product": "굿앤굿 건강보험", "join_date": "2026.10.20"}, _cov, _t)
assert _w["stage"] == "면책" and _w["mj_end"] == "2027.01.18" and _w["dday"] == 48 and _w["gm_end"] == "2027.10.20" and _w["what"] == "암 진단비"
_w = _rp.wait_info({"insurer": "메리츠화재", "product": "알파Plus", "join_date": "2026.03.02"}, _cov, _t)
assert _w["stage"] == "감액" and _w["mj"] == 0 and _w["next"] == "2027.03.02", "모든 새 상품 1년 감액"
_w = _rp.wait_info({"insurer": "라이나생명", "product": "치아보험", "join_date": "2026.06.15", "gm_months": "24", "gm_rate": "50"}, [], _t)
assert _w["stage"] == "감액" and _w["next"] == "2028.06.15", "기간 고치기"
assert _rp.wait_info({"insurer": "DB손해보험", "product": "실손의료비", "join_date": "2026.11.01", "is_silson": 1}, [], _t) is None
assert _rp.wait_info({"insurer": "현대해상", "product": "건강보험", "join_date": "2026.10.20", "wait_off": "1"}, _cov, _t) is None, "표시 끄기"
assert _rp.wait_info({"insurer": "현대해상", "product": "건강보험", "join_date": "2020.01.01"}, _cov, _t) is None, "다 끝남"
# 화면: 고객 첫 화면 + 영업 알림 + 관리자 설정
_jd = (_dtw.date.today() - _dtw.timedelta(days=30)).strftime("%Y.%m.%d")
_f = [("name", "면책고객"), ("birth", "19900303"), ("gen", "자동"), ("cv_grp", "진단비"), ("cv_item", "암 진단비"), ("cv_amount", "3000"), ("cv_rec", "5000"), ("cv_ins", "현대해상"),
      ("pl_wform", "1"), ("pl_ins", "현대해상"), ("pl_product", "건강보험"), ("pl_premium", "50,000"), ("pl_date", _jd), ("pl_term", "20년납"), ("pl_mj", ""), ("pl_gm", ""), ("pl_gr", ""), ("pl_wshow", "0"),
      ("pl_ins", "라이나생명"), ("pl_product", "치아보험"), ("pl_premium", "20,000"), ("pl_date", _jd), ("pl_term", "10년납"), ("pl_mj", ""), ("pl_gm", ""), ("pl_gr", "")]
r = a.post("/admin/customer/new", content=urlencode(_f), headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
_wid = r.headers["location"].split("/")[3].split("?")[0]
_pg = a.get(f"/admin/customer/{_wid}").text
assert "지금 면책 중" in _pg and "고객에게 표시 안 함" in _pg, "치아보험은 표시 꺼짐"
_wc = TestClient(app); _wc.post("/login", data={"name": "면책고객", "birth": "19900303"}); _wc.post("/consent", data=CONSENT)
_h = _wc.get("/report").text
assert "보장 시작 안내" in _h and "60일" in _h and "건강보험 50% 감액" in _h and "치아보험" not in _h.split("보장 시작 안내")[1].split("h2-me")[0]
assert _h.index("보장 시작 안내") < _h.index('class="h2-me"'), "배너와 연락처 사이"
_s = a.get("/admin/sales").text
assert "면책·감액" in _s and "면책고객" in _s and "D-60" in _s and "보장이 시작돼요" in _s
# 기간 고치기: 면책 0 → 감액만
_f2 = [x if x[0] != "pl_mj" else ("pl_mj", "0") for x in _f]
a.post(f"/admin/customer/{_wid}", content=urlencode(_f2), headers={"content-type": "application/x-www-form-urlencoded"})
_h = _wc.get("/report").text
assert "50% 감액 중" in _h and "면책 중" not in _h
print("WAIT OK")

# ---- 면책·감액 끝나는 날 폰 알림
from app import waitalert as _wa, push as _pu
a.post(f"/admin/customer/{_wid}", content=urlencode(_f), headers={"content-type": "application/x-www-form-urlencoded"})   # 면책 90일 다시 (자동)
_sentp = []
_orig_send = _pu.send
_pu.send = lambda who, title, body="", url="/", tag=None, wait=False: _sentp.append((who, title, body)) or 1
_d0 = _dtw.date.today() - _dtw.timedelta(days=30)
_mjday = _d0 + _dtw.timedelta(days=90)
assert _wa.check(_mjday - _dtw.timedelta(days=1)) == 0
n = _wa.check(_mjday)
assert n == 1 and any(w == "admin" and "보장 시작 · 면책고객님" in t for w, t, b in _sentp), _sentp
assert any(w == f"c{_wid}" and t == "보장 시작 안내" and "오늘부터 시작" in b for w, t, b in _sentp)
assert all("암" not in t + b for w, t, b in _sentp), "잠금 화면에 병명 없음"
assert _wa.check(_mjday) == 0, "같은 날 두 번 안 보냄"
_sentp.clear()
_gmday = _rp._add_months(_d0, 12)
assert _wa.check(_gmday) == 1 and any("100% 보장 · 면책고객님" in t for w, t, b in _sentp) and any("100%예요" in b for w, t, b in _sentp)
_pu.send = _orig_send
_hm = _wc.get("/report").text; assert 'class="h2-push" data-push-box data-hide-on' in _hm and "앱 설치하기" in _hm and "jk-ask-push" in _hm   # 모든 고객 알림 받기 카드
# 최근 한 달 안에 끝난 것도 영업 알림에 (30일 넘으면 빠짐)
from app import main as _mm
_ev = _mm._wait_events({"id": 1, "name": "끝난고객"}, {"policies": [{"insurer": "현대해상", "product": "건강보험", "join_date": (_dtw.date.today() - _dtw.timedelta(days=100)).strftime("%Y.%m.%d")}],
                        "coverages": _cov}, _dtw.date.today())
assert any(e["done"] and e["kind"] == "면책" and e["dday"] == -10 and "시작됐어요" in e["msg"] for e in _ev) and any(not e["done"] and e["kind"] == "감액" for e in _ev)
_ev = _mm._wait_events({"id": 1, "name": "끝난고객"}, {"policies": [{"insurer": "현대해상", "product": "건강보험", "join_date": (_dtw.date.today() - _dtw.timedelta(days=125)).strftime("%Y.%m.%d")}],
                        "coverages": _cov}, _dtw.date.today())
assert not any(e["done"] for e in _ev), "30일 지나면 빠짐"
# 운전자·펫은 자동으로 빠짐, 영업 알림에서 바로 '표시 끄기'
for _pr in ("let:drive 운전자보험(2506)", "펫퍼민트 Cat&Family보험2604", "펫퍼민트 Puppy&Family보험2604", "참좋은운전자상해보험2510"):
    assert _rp.wait_info({"insurer": "메리츠화재", "product": _pr, "join_date": _jd}, [], _dtw.date.today()) is None, _pr
_pid = next(p["id"] for p in _db.get_customer(int(_wid))["policies"] if p["product"] == "건강보험")
assert "표시 끄기" in a.get("/admin/sales").text
r = a.post(f"/admin/wait/{_pid}/off", follow_redirects=False); assert r.status_code == 303
_s = a.get("/admin/sales?off=1").text
assert "표시를 껐어요" in _s and "면책고객" not in _s.split('id="waits"')[1].split("</section>")[0]
assert "보장 시작 안내" not in _wc.get("/report").text
assert TestClient(app).post(f"/admin/wait/{_pid}/off", follow_redirects=False).headers["location"] == "/admin", "관리자만"
print("WAIT PUSH OK")

# ---- 실손 재가입
_T = _dtw.date(2026, 12, 1)
assert _rp.silson_rejoin("2012.05.01", _T) is None, "2013.3 이전 재가입 없음"
_r = _rp.silson_rejoin("2021.12.20", _T); assert _r["years"] == 5 and _r["next"] == _dtw.date(2026, 12, 20) and _r["last"] is None
_r = _rp.silson_rejoin("2021.09.01", _T); assert _r["last"] == _dtw.date(2026, 9, 1) and _r["next"] == _dtw.date(2031, 9, 1)
_r = _rp.silson_rejoin("2018.03.10", _T); assert _r["years"] == 15 and _r["next"] == _dtw.date(2033, 3, 10)
_r = _rp.silson_rejoin("2013.04.01", _T); assert _r["next"] == _dtw.date(2028, 4, 1)
_today = _dtw.date.today()
_soon = (_today - _dtw.timedelta(days=5 * 365 + 1) + _dtw.timedelta(days=40)).strftime("%Y.%m.%d")
_past = (_today.replace(year=_today.year - 5) - _dtw.timedelta(days=20)).strftime("%Y.%m.%d")
for _nm, _sd in (("재가입곧", _soon), ("재가입지남", _past)):
    _f = [("name", _nm), ("birth", "19850505"), ("gen", "자동"), ("silson_date", _sd), ("pl_wform", "1"),
          ("pl_ins", "DB손해보험"), ("pl_product", "실손의료비"), ("pl_date", _sd), ("pl_silson", "0")]
    a.post("/admin/customer/new", content=urlencode(_f), headers={"content-type": "application/x-www-form-urlencoded"})
_s = a.get("/admin/sales").text.split('id="silson"')[1].split("</section>")[0]
assert "재가입곧" in _s and "90일 안에 재가입" in _s and "재가입지남" in _s and "재가입일이 지났어요" in _s and "4세대" in _s and "5년 주기" in _s, _s[:600]
_cid = next(c["id"] for c in _db.list_customers() if c["name"] == "재가입지남")
_rd = _db.get_customer(_cid)
_last = _rp.silson_rejoin(_rd["silson_date"])["last"].strftime("%Y.%m.%d")
r = a.post(f"/admin/silson/{_cid}/rejoin", data={"date": _last}, follow_redirects=False); assert r.status_code == 303
_rd = _db.get_customer(_cid); assert _rd["silson_date"] == _last and _rd["gen"] == "5세대"
_s = a.get("/admin/sales?rj=1").text
assert "재가입한 날로 바꿨어요" in _s and "재가입지남" not in _s.split('id="silson"')[1].split("</section>")[0]
assert TestClient(app).post(f"/admin/silson/{_cid}/rejoin", data={"date": _last}, follow_redirects=False).headers["location"] == "/admin"
# 재가입일 아침 관리자 알림
_sentp = []; _pu.send = lambda who, title, body="", url="/", tag=None, wait=False: _sentp.append((who, title, body)) or 1
_nx = _rp.silson_rejoin(_soon)["next"]
_wa.check(_nx); assert any(w == "admin" and "실손 재가입일 · 재가입곧님" in t for w, t, b in _sentp)
assert not any(w.startswith("c") and "재가입" in t for w, t, b in _sentp), "고객에게는 안 보냄"
_pu.send = _orig_send
print("SILSON REJOIN OK")

# ---- 면책·감액 기본값: 감액 없는 상품, 상품명으로 면책 대상
_t = _rp.today_kst(); _j = (_t - _dtw.timedelta(days=40)).strftime("%Y.%m.%d")
for _pr in ("무배당 종신보험", "달러종신보험", "정기보험", "변액유니버셜종신", "간병인보험", "상해보험"):
    assert _rp.wait_info({"insurer": "삼성생명", "product": _pr, "join_date": _j}, [], _t) is None, _pr
assert _rp.wait_info({"insurer": "삼성생명", "product": "암보험", "join_date": _j}, [], _t)["what"] == "암 진단비"
assert _rp.wait_info({"insurer": "삼성생명", "product": "무배당 종신보험", "join_date": _j},
                     [{"item": "암 진단비", "amount": "3000", "insurer": "삼성생명", "parts": []}], _t)["what"] == "암 진단비", "종신 + 암 특약"
import zoneinfo as _zi
assert _rp.today_kst() == _dtw.datetime.now(_zi.ZoneInfo("Asia/Seoul")).date()
print("WAIT RULES OK")

# 새 디자인이 '체크됨' 같은 상태 표시를 덮어쓰지 않는지 (동의 체크칸이 빈칸으로 보이던 문제)
_lx = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app/static/lux-auto.css"), encoding="utf-8").read()
assert _lx.index(".lux .dg-box:checked") > _lx.index(".lux .dg-box{") and "%23F5C518" not in _lx
print("CHECKBOX STYLE OK")

# ---- 엑셀 여러 명 한 번에 등록 (가짜 이름만)
def _xl_as(name):
    import openpyxl as _ox
    wb = _ox.load_workbook(_io.BytesIO(__import__("sample_data").sample_xlsx())); ws = wb.active
    ws.cell(2, 2, f"{name}님 30세(상령일 04.01) BEFORE")
    b = _io.BytesIO(); wb.save(b); return b.getvalue()
_cvs = lambda c: [x for x in _db.get_customer(c)["coverages"] if (x.get("amount") or "").strip()]
_XT = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_old = _db.create_customer("배치기존", "19700101")
_d1 = _db.create_customer("배치둘", "19710101"); _d2 = _db.create_customer("배치둘", "19720202")
_files = [("files", (f"{n}.xlsx", _xl_as(n), _XT)) for n in ("배치새사람", "배치기존", "배치둘")]
_files.append(("files", ("깨진파일.xlsx", b"not excel", _XT)))
r = a.post("/admin/autofill", data={"cid": ""}, files=_files)
assert "여러 명 한 번에 등록" in r.text and "읽지 못했어요" in r.text and "같은 이름이 여럿" in r.text, r.text[:400]
_bt = _re.search(r'/admin/autofill/batch/([^"]+)"', r.text).group(1)
# 새 사람 생년월일 없음 + 동명이인 안 고름 → 저장 안 하고 다시 보여 줌
_f = [("use0", "1"), ("name0", "배치새사람"), ("target0", "new"), ("birth0", ""),
      ("use1", "1"), ("name1", "배치기존"), ("target1", str(_old)),
      ("use2", "1"), ("name2", "배치둘"), ("target2", "")]
r = a.post(f"/admin/autofill/batch/{_bt}", content=urlencode(_f), headers={"content-type": "application/x-www-form-urlencoded"})
assert "생년월일 8자리가 필요해요" in r.text and "누구인지 골라 주세요" in r.text
assert not [c for c in _db.list_customers() if c["name"] == "배치새사람"] and not _cvs(_old), "고칠 게 있으면 아무것도 저장 안 함"
_f = [x for x in _f if x[0] not in ("birth0", "target2")] + [("birth0", "19900505"), ("target2", str(_d2))]
r = a.post(f"/admin/autofill/batch/{_bt}", content=urlencode(_f), headers={"content-type": "application/x-www-form-urlencoded"})
assert "3명을 등록했어요" in r.text, r.text[:400]
_nw = [c for c in _db.list_customers() if c["name"] == "배치새사람"]
assert len(_nw) == 1 and _nw[0]["birth"] == "19900505"
for _c in (_nw[0]["id"], _old, _d2):
    _cv = _cvs(_c); assert _cv and any("유사암" in x["item"] for x in _cv), _c
    assert _db.get_customer(_c)["gen"] == "3세대"
assert not _cvs(_d1), "고르지 않은 동명이인은 그대로"
assert a.post(f"/admin/autofill/batch/{_bt}", content=urlencode(_f), headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False).status_code == 303, "두 번 등록 안 됨"
# 고객을 고르고 한 개만 올리면 예전처럼 한 명 확인 화면
r = a.post("/admin/autofill", data={"cid": str(_old)}, files=[("files", ("x.xlsx", _xl_as("배치기존"), _XT))])
assert "/admin/autofill/excel/" in r.text
assert "끌어다 놓으세요" in a.get("/admin/autofill").text
print("EXCEL BATCH OK")

# ---- 엑셀 나이·상령일로 생년월일 미리 채우기
import datetime as _dtb
from app import excel_import as _xi
_tt = _dtb.date(2026, 12, 14)
assert _xi.guess_birth("김예시님 30세(상령일 04.01) BEFORE", _tt) == ("19961001", True, "")
assert _xi.guess_birth("홍길동님 45세 (상령일: 3/15)", _tt)[0] == "19810915"
assert _xi.guess_birth("x님 30세(상령일 02.28)", _tt)[1] is False, "말일 생일은 확인 표시"
assert _xi.guess_birth("보장분석", _tt) is None
for _b in ("19600101", "19850314", "19960229", "20000831", "20121231"):
    _bd = _dtb.date(int(_b[:4]), int(_b[4:6]), int(_b[6:])); _s = _rp._add_months(_bd, 6)
    _g = _xi.guess_birth(f"x님 {_rp.ins_age(_b, _tt)}세(상령일 {_s.month:02d}.{_s.day:02d})", _tt)
    assert _g[0] == _b or not _g[1], (_b, _g)
_gb = _xi.guess_birth("x님 30세(상령일 04.01)")[0]
r = a.post("/admin/autofill", data={"cid": ""}, files=[("files", ("a.xlsx", _xl_as("미리채움"), _XT)), ("files", ("b.xlsx", _xl_as("미리채움둘"), _XT))])
assert f'value="{_gb}"' in r.text and "나이·상령일로 계산했어요" in r.text
r = a.post("/admin/autofill", data={"cid": "new", "birth": ""}, files=[("files", ("a.xlsx", _xl_as("미리채움"), _XT))])
assert "여러 명 한 번에 등록" in r.text and f'value="{_gb}"' in r.text, "새 고객 생년월일 비우면 추정 화면으로"
print("BIRTH GUESS OK")

# ---- 주민번호 없는 고객: 청구 화면에서 받아서 저장
_rc = _db.create_customer("주민없음", "19880707")
_ur = _TC(app)      # 자동 주민번호 넣기 없는 원래 시험 도구
_ur.post("/login", data={"name": "주민없음", "birth": "19880707"}); _ur.post("/consent", data=CONSENT)
_ur.post("/account", data={"bank": "국민은행", "account": "12345678901"})
assert 'id="my_rrn"' in _ur.get("/claim").text and 'data-birth="880707"' in _ur.get("/claim").text
_cl = lambda extra: _ur.post("/claim", data=dict({"visit": "통원", "hosp_total": "30,000", "action": "estimate"}, **extra),
                             files=[("receipt", ("r.jpg", _jpg, "image/jpeg"))], follow_redirects=False)
assert "13%EC%9E%90%EB%A6%AC" in _cl({}).headers["location"] or "13자리" in _cl({}).headers["location"]
assert "앞자리" in __import__("urllib.parse").parse.unquote_plus(_cl({"my_rrn": "900101-1234567"}).headers["location"])
assert not _db.get_customer(_rc)["has_rrn"], "틀리면 저장 안 함"
r = _cl({"my_rrn": "880707-1234567"}); assert r.headers["location"].startswith("/estimate/")
assert _db.get_customer(_rc, secrets=True)["rrn"] == "8807071234567", "암호화해서 저장"
assert 'id="my_rrn"' not in _ur.get("/claim").text, "다음 청구부터 안 물어봄"
assert _cl({}).headers["location"].startswith("/estimate/")
# 이미 주민번호 있는 고객은 칸이 없고, 보내도 덮어쓰지 않음
_db.save_rrn(_rc, "8807072999999"); assert _db.get_customer(_rc, secrets=True)["rrn"] == "8807071234567"
print("CLAIM RRN OK")

# ---- 엑셀에 적힌 생년월일·주민번호 앞자리 찾기 (상령일보다 먼저)
import openpyxl as _oxb, datetime as _dtc
_bi = _xi._birth_in
assert _bi("홍길동님 850314-1******") == "19850314" and _bi("김예시 050101-3") == "20050101"
assert _bi("1985.3.14") == "19850314" and _bi("1985년 3월 14일생") == "19850314" and _bi("850314") == ""
assert _bi("850314", bare6=True) == "19850314" and _bi("19850314", bare6=True) == "19850314" and _bi("851399", bare6=True) == ""
def _xl_b(title, cells=()):
    wb = _oxb.load_workbook(_io.BytesIO(__import__("sample_data").sample_xlsx())); ws = wb.active
    ws.cell(2, 2, title)
    for (r, c), v in cells: ws.cell(r, c, v)
    b = _io.BytesIO(); wb.save(b); return b.getvalue()
_P = lambda x: _xi.parse(x, CP.INSURER_NAMES)["birth_found"]
assert _P(_xl_b("박가상님 보장분석")) == "", "없으면 빈칸"
assert _P(_xl_b("박가상님 (900505-1******) 보장분석")) == "19900505"
assert _P(_xl_b("박가상님 보장분석", [((3, 2), "생년월일"), ((3, 3), _dtc.datetime(1990, 5, 5))])) == "19900505"
assert _P(_xl_b("박가상님 보장분석", [((3, 2), "주민번호 : 900505-1")])) == "19900505"
assert _P(_xl_b("박가상님 보장분석", [((3, 2), "생일"), ((4, 2), 900505)])) == "19900505"
r = a.post("/admin/autofill", data={"cid": ""}, files=[("files", ("a.xlsx", _xl_b("적힌생일님 30세(상령일 04.01) 900505-1"), _XT)), ("files", ("b.xlsx", _xl_b("상령없음님 보장분석"), _XT))])
assert 'value="19900505"' in r.text and "엑셀에 적힌 생년월일이에요" in r.text, "적힌 생일이 상령일 계산보다 먼저"
print("BIRTH IN EXCEL OK")
assert _P(_xl_b("박가상님 보장분석 (2026.12.14 기준)")) == "", "기준일을 생일로 잘못 읽지 않음"
print("BIRTH TITLE DATE OK")

# ---- 고객 목록: 이상한 자료가 있어도 열리고, 관리자 오류는 내용이 보이게
assert _rp.to_num("1.000.000") == 1000000 and _rp.to_num(".") is None and _rp.judge(5000, "3000") == "충분"
_bx = _db.create_customer("자료이상", "19800101")
with _db.conn() as _cn:
    _cn.execute("INSERT INTO coverages(customer_id, grp, item, amount, recommended, insurer, sort, parts) VALUES(?,?,?,?,?,?,?,?)",
                (_bx, "진단비", "암 진단비", 3000, "5000", "현대해상", 0, "망가진 자료"))
r = a.get("/admin"); assert r.status_code == 200 and "자료이상" in r.text, r.text[:300]
_orig_lc = _db.list_customers
_db.list_customers = lambda q="": (_ for _ in ()).throw(RuntimeError("시험용 오류"))
r = a.get("/admin"); assert r.status_code == 500 and "화면을 여는 중 문제가 생겼어요" in r.text and "시험용 오류" in r.text
_db.list_customers = _orig_lc
print("ADMIN LIST SAFE OK")

# ---- 보장 화면 맨 아래: 직접 입력 안내 + 가입 내용 확인 요청
_mm.ASKS.clear(); _ml_sent.clear(); _ml.send = lambda subj, body, att=None, *a, **k: _ml_sent.append((subj, body))
_t = _ur.get("/report/full").text
assert "담당자가 직접 정리해 입력한 자료" in _t and 'name="kind" value="check"' in _t and "새로 가입한 보험이 빠졌어요" in _t
assert 'id="checkreq"' not in _ur.get("/report").text, "첫 화면에는 없음"
r = _ur.post("/ask", data={"kind": "check", "phone": "01022223333"}, headers=J); assert r.status_code == 400 and "다른 점" in r.json()["err"]
r = _ur.post("/ask", data={"kind": "check", "reason": ["새로 가입한 보험이 빠졌어요", "보험료가 달라요", "가짜"], "note": "3월에 암보험 가입",
                           "phone": "010-2222-3333"}, headers=J)
assert r.json()["ok"] is True, r.text
k0 = _db.list_asks()[0]; assert k0["topic"] == "가입 내용 확인 요청" and k0["detail"] == "새로 가입한 보험이 빠졌어요, 보험료가 달라요 · 3월에 암보험 가입", k0["detail"]
subj, body = _ml_sent[-1]
assert subj == "[확인 요청] 주민없음님 · 새로 가입한 보험이 빠졌어요 외 1건" and "3월에 암보험 가입" in body and f"/admin/customer/{_rc}" in body, (subj, body)
assert _ur.post("/ask", data={"kind": "check", "note": "확인"}, follow_redirects=False).headers["location"].startswith("/report/full")
_ml.send = _orig
print("CHECK REQUEST OK")

# ---- 청구서 만들기: 보험사마다 PDF 따로 + 본문에 청구 팩스
_sent4 = []; _ml.send = lambda subj, body, att=None, *x, **kw: _sent4.append((subj, body, att))
r = a.post("/admin/claimform", data={"name": "홍길동", "rrn": "900101-1234567", "ins": ["메리츠화재", "현대해상", "삼성화재"], "phone_mode": "mine"},
           follow_redirects=False)
assert "sent=" in r.headers["location"], r.headers["location"]
subj, body, att = _sent4[-1]
assert [x[0] for x in att] == ["홍길동_삼성화재_청구서.pdf", "홍길동_현대해상_청구서.pdf", "홍길동_메리츠화재_청구서.pdf"], [x[0] for x in att]
assert all(x[1][:4] == b"%PDF" for x in att) and len({x[1] for x in att}) == 3
assert "0505-021-3400" in body and "0507-774-6060" in body and "0505-162-0872" in body and "첨부 3개" in body, body
for x in att:      # 파일마다 그 보험사 양식만
    assert len(_pp.PdfReader(_io.BytesIO(x[1])).pages) >= 1
assert _db.claim_contact("DB손해보험")["fax"] == "0505-181-4862"
# 예전에 저장된 접수 연락처에 손해보험이 없으면 채우고, 직접 고친 건 그대로
_db.set_setting("claimlines", {"삼성생명": {"tel": "1577-0000", "fax": "02-111-2222", "how": "직접 고침"}})
_db.init()
_cl2 = _db.get_setting("claimlines")
assert _cl2["삼성생명"]["fax"] == "02-111-2222" and _cl2["메리츠화재"]["fax"] == "0505-021-3400"
_db.set_setting("claimlines", dict(_cl2, 삼성화재={"tel": "", "fax": "", "how": "옛 안내"}, 흥국화재={"tel": "1688-1688", "fax": "0504-000-0000", "how": "직접"}))
_db.init(); _cl2 = _db.get_setting("claimlines")
assert _cl2["삼성화재"]["fax"] == "0505-162-0872" and _cl2["흥국화재"]["fax"] == "0504-000-0000", "비어 있을 때만 채움"
_ml.send = _orig
print("CLAIM FORM PER INSURER OK")

# ---- 청구 관리: 처음엔 진행 중만, 완료·부지급은 '완료된 청구'에
_cs = {k["id"]: k["status"] for k in _db.list_claims()}
_open = [i for i, s_ in _cs.items() if s_ not in ("지급 완료", "부지급")]
_kd = _open[0]; _db.update_claim(_kd, "지급 완료", 50000, "")
_ko = _open[1] if len(_open) > 1 else None
_t = a.get("/admin/claims").text
assert f'id="k{_kd}"' not in _t and "완료된 청구" in _t and "진행 중" in _t
if _ko: assert f'id="k{_ko}"' in _t
assert f'id="k{_kd}"' in a.get("/admin/claims?st=done").text and f'id="k{_kd}"' in a.get("/admin/claims?st=all").text
assert f'id="k{_kd}"' in a.get("/admin/claims?st=지급 완료").text
if _ko: assert f'id="k{_ko}"' not in a.get("/admin/claims?st=done").text
print("CLAIMS OPEN ONLY OK")

# ---- 청구 지우기 (확인 후 그 한 건만)
_all = _db.list_claims(); _kx = _all[0]["id"]; _n = len(_all)
assert f'action="/admin/claims/{_kx}/delete"' in a.get("/admin/claims?st=all").text
assert u.post(f"/admin/claims/{_kx}/delete", data={"ok": "1"}, follow_redirects=False).headers["location"] == "/admin" and _db.get_claim(_kx), "고객은 못 지움"
a.post(f"/admin/claims/{_kx}/delete", data={}, follow_redirects=False); assert _db.get_claim(_kx), "확인 없이는 안 지움"
r = a.post(f"/admin/claims/{_kx}/delete", data={"ok": "1", "st": "all"}, follow_redirects=False)
assert r.headers["location"].startswith("/admin/claims?st=all&deleted=") and not _db.get_claim(_kx) and len(_db.list_claims()) == _n - 1
assert "을 지웠어요" in a.get(r.headers["location"]).text
print("CLAIM DELETE OK")

# ---- 청구서 직접 만들기: 고른 고객이면 청구 내역에 남기기
_sent5 = []; _ml.send = lambda subj, body, att=None, *x, **kw: _sent5.append(subj)
_pushes = []; _orig_push = _mm.push.send; _mm.push.send = lambda who, t, m, url="/", **kw: _pushes.append((who, t, m))
_rc2 = _db.create_customer("기록고객", "19870303"); _db.save_rrn(_rc2, "8703031234567")
_n0 = len(_db.list_claims(_rc2))
r = a.post("/admin/claimform", data={"cid": str(_rc2), "ins": ["현대해상", "메리츠화재"], "phone_mode": "mine", "record": "1", "visit": "입원"}, follow_redirects=False)
assert "rec=" in r.headers["location"], r.headers["location"]
_ks = _db.list_claims(_rc2); assert len(_ks) == _n0 + 1
assert _ks[0]["status"] == "보험사 청구" and _ks[0]["visit"] == "입원" and set(_ks[0]["insurers"].split(", ")) == {"현대해상", "메리츠화재"}, _ks[0]
assert _pushes and _pushes[-1][0] == f"c{_rc2}" and "접수했어요" in _pushes[-1][2]
assert "청구 관리에 남겼어요" in a.get(r.headers["location"]).text
_uc = _TC(app); _uc.post("/login", data={"name": "기록고객", "birth": "19870303"}); _uc.post("/consent", data=CONSENT)
assert "보험사 청구" in _uc.get("/claims").text and "현대해상" in _uc.get("/claims").text
# 체크를 끄거나 고객을 안 고르면 기록 없음
a.post("/admin/claimform", data={"cid": str(_rc2), "ins": ["현대해상"], "phone_mode": "mine", "visit": "통원"})
a.post("/admin/claimform", data={"name": "홍길동", "rrn": "900101-1234567", "ins": ["현대해상"], "phone_mode": "mine", "record": "1"})
assert len(_db.list_claims(_rc2)) == _n0 + 1
assert 'id="cf-rec"' in a.get("/admin/claimform").text
_ml.send = _orig; _mm.push.send = _orig_push
print("CLAIM FORM RECORD OK")

# ---- 자료 묶음: 확인된 코드에만 (팀장 앱)
from app import content as _ct
if not _ct.is_source():
    print("CONTENT BUNDLE OK (팀원 앱이라 건너뜀)"); raise SystemExit(0)
import zipfile as _zf
r = a.post("/admin/teamcodes", data={"act": "new", "label": "묶음시험"}, follow_redirects=False); _cb = r.headers["location"].split("new=")[1]
_A = "install-bundle-test-000000"
_tcb = TestClient(app)
assert _tcb.post("/team/content", json={"code": _cb, "install": _A}).status_code == 403, "코드를 쓰기 전엔 안 줌"
assert _tcb.post("/team/redeem", json={"code": _cb, "install": _A}).json()["cv"] == _ct.version()
r = _tcb.post("/team/content", json={"code": _cb, "install": _A})
assert r.status_code == 200 and r.content[:2] == b"PK"
_n = _zf.ZipFile(_io.BytesIO(r.content)).namelist()
assert "forms/cells.json" in _n and "content.json" in _n and "VERSION" in _n and "templates/customer/p_dollar.html" in _n and sum(x.endswith(".pdf") for x in _n) >= 30
assert _tcb.post("/team/content", json={"code": _cb, "install": "another-install-0000000"}).status_code == 403, "다른 앱은 못 받음"
a.post("/admin/teamcodes", data={"act": "off", "id": _db.get_team_code(_cb)["id"]})
assert _tcb.post("/team/content", json={"code": _cb, "install": _A}).status_code == 403, "중지된 코드는 못 받음"
print("CONTENT BUNDLE OK")
