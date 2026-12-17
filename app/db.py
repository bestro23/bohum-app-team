"""SQLite 저장소. 주민번호와 계좌번호는 암호화해서 저장한다."""
import json, os, sqlite3, datetime, time

os.environ.setdefault("TZ", "Asia/Seoul")   # 서버(Render)는 UTC라 한국 시간으로 맞춤
if hasattr(time, "tzset"):
    time.tzset()
from cryptography.fernet import Fernet

from . import defaults

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("DATA_DIR", os.path.join(BASE, "data"))
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "app.db")


def _fernet():
    key = os.environ.get("ENCRYPTION_KEY")
    if key:
        # 어떤 문자열이 와도 Fernet 키 형식으로 바꿈 (Render의 'Generate' 값도 그대로 사용 가능)
        import base64, hashlib
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))
    if not key:
        kf = os.path.join(DATA_DIR, "encryption.key")
        if not os.path.exists(kf):
            with open(kf, "wb") as f:
                f.write(Fernet.generate_key())
            os.chmod(kf, 0o600)
        key = open(kf, "rb").read().decode()
    return Fernet(key.encode() if isinstance(key, str) else key)


F = _fernet()


def enc(v):
    return F.encrypt(v.encode()).decode() if v else ""


def dec(v):
    try:
        return F.decrypt(v.encode()).decode() if v else ""
    except Exception:
        return ""


def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    return c


SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL, birth TEXT NOT NULL, rrn_enc TEXT DEFAULT '', phone TEXT DEFAULT '',
  address TEXT DEFAULT '', gen TEXT DEFAULT '4세대', note TEXT DEFAULT '',
  bank TEXT DEFAULT '', account_enc TEXT DEFAULT '',
  minor INTEGER DEFAULT 0, c_name TEXT DEFAULT '', c_rrn_enc TEXT DEFAULT '', c_phone TEXT DEFAULT '',
  c_address TEXT DEFAULT '', relation TEXT DEFAULT '',
  silson_date TEXT DEFAULT '', gen_auto INTEGER DEFAULT 1,
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_cust_login ON customers(name, birth);
CREATE TABLE IF NOT EXISTS coverages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
  grp TEXT, item TEXT, amount TEXT DEFAULT '', recommended TEXT DEFAULT '', insurer TEXT DEFAULT '', sort INTEGER DEFAULT 0,
  parts TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS policies (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
  insurer TEXT, product TEXT DEFAULT '', premium TEXT DEFAULT '', is_silson INTEGER DEFAULT 0,
  join_date TEXT DEFAULT '', term TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS push_subs (
  endpoint TEXT, who TEXT, p256dh TEXT, auth TEXT, at TEXT,
  PRIMARY KEY (endpoint, who)
);
CREATE TABLE IF NOT EXISTS asks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER REFERENCES customers(id) ON DELETE CASCADE,
  at TEXT, topic TEXT, detail TEXT, phone TEXT DEFAULT '', done INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS memos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER REFERENCES customers(id) ON DELETE CASCADE, at TEXT, text TEXT
);
CREATE TABLE IF NOT EXISTS claims (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER REFERENCES customers(id) ON DELETE CASCADE,
  created_at TEXT, visit TEXT DEFAULT '', insurers TEXT DEFAULT '', estimate INTEGER, docs INTEGER DEFAULT 0,
  status TEXT DEFAULT '접수', paid INTEGER, admin_note TEXT DEFAULT '', updated_at TEXT
);
CREATE TABLE IF NOT EXISTS family_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER, requester TEXT DEFAULT '', relation TEXT DEFAULT '', name TEXT DEFAULT '',
  rrn_enc TEXT DEFAULT '', rrn_mask TEXT DEFAULT '', consent_at TEXT DEFAULT '', created_at TEXT,
  status TEXT DEFAULT 'new', done_customer_id INTEGER
);
CREATE TABLE IF NOT EXISTS team_codes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  label TEXT DEFAULT '', code TEXT UNIQUE, created_at TEXT,
  used_at TEXT DEFAULT '', used_by TEXT DEFAULT '', revoked INTEGER DEFAULT 0
);
"""


def init():
    with conn() as c:
        c.executescript(SCHEMA)
        cols = {r["name"] for r in c.execute("PRAGMA table_info(customers)")}
        if "silson_date" not in cols:
            c.execute("ALTER TABLE customers ADD COLUMN silson_date TEXT DEFAULT ''")
        if "gen_auto" not in cols:
            c.execute("ALTER TABLE customers ADD COLUMN gen_auto INTEGER DEFAULT 1")
        kcols = {r["name"] for r in c.execute("PRAGMA table_info(claims)")}
        if "mail" not in kcols:
            c.execute("ALTER TABLE claims ADD COLUMN mail TEXT DEFAULT ''")
        if "faxes" not in kcols:
            c.execute("ALTER TABLE claims ADD COLUMN faxes TEXT DEFAULT ''")
        if "last_seen" not in cols:
            c.execute("ALTER TABLE customers ADD COLUMN last_seen TEXT DEFAULT ''")
        if "meet_addr" not in cols:
            c.execute("ALTER TABLE customers ADD COLUMN meet_addr TEXT DEFAULT ''")
        # 2026-12: 개인정보 동의 기록 (동의한 시각, 동의한 안내문 판)
        for col in ("consent_at", "consent_ver"):
            if col not in cols:
                c.execute(f"ALTER TABLE customers ADD COLUMN {col} TEXT DEFAULT ''")
        pcols = {r["name"] for r in c.execute("PRAGMA table_info(policies)")}
        # 2026-12: 면책 일수·감액 개월·감액 비율 (빈칸 = 상품 보고 자동)
        for col in ("join_date", "term", "mj_days", "gm_months", "gm_rate", "wait_off"):
            if col not in pcols:
                c.execute(f"ALTER TABLE policies ADD COLUMN {col} TEXT DEFAULT ''")
        if "parts" not in {r["name"] for r in c.execute("PRAGMA table_info(coverages)")}:
            c.execute("ALTER TABLE coverages ADD COLUMN parts TEXT DEFAULT ''")
        # 2026-11: 골절 진단비 → 치아파절 포함/제외로 나눔
        c.execute("UPDATE coverages SET item='골절 진단비 (치아파절 포함)' WHERE item='골절 진단비'")
        for k, v in (("template", defaults.COVERAGE_TEMPLATE), ("phones", defaults.INSURER_PHONES), ("claimlines", defaults.CLAIM_LINES),
                     ("scenarios", defaults.SCENARIOS)):
            c.execute("INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (k, json.dumps(v, ensure_ascii=False)))
        # 2026-12: 새로 넣은 보험사 접수 연락처(손해보험 팩스 등)는 없는 보험사만 채움 (직접 고친 건 그대로)
        r = c.execute("SELECT value FROM settings WHERE key='claimlines'").fetchone()
        if r:
            cur = json.loads(r["value"] or "{}")
            add = {k: v for k, v in defaults.CLAIM_LINES.items() if k not in cur}
            for k in ("삼성화재", "흥국화재"):          # 2026-12-14: 팩스번호 확인됨 → 비어 있으면 채움
                if k in cur and k in defaults.CLAIM_LINES and not (cur[k].get("fax") or "").strip():
                    add[k] = dict(cur[k], fax=defaults.CLAIM_LINES[k]["fax"], how="")
            if add:
                cur.update(add)
                c.execute("UPDATE settings SET value=? WHERE key='claimlines'", (json.dumps(cur, ensure_ascii=False),))
        r = c.execute("SELECT value FROM settings WHERE key='scenarios'").fetchone()
        if r and '"rows"' not in r["value"] and defaults.SCENARIOS:
            c.execute("UPDATE settings SET value=? WHERE key='scenarios'", (json.dumps(defaults.SCENARIOS, ensure_ascii=False),))
        for key in ("template",):
            r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            if r and '"골절 진단비"' in r["value"]:
                val = json.loads(r["value"])
                if key == "template":
                    out = []
                    for t in val:
                        if t["item"] == "골절 진단비":
                            out += [dict(t, item="골절 진단비 (치아파절 포함)"), dict(t, item="골절 진단비 (치아파절 제외)")]
                        else:
                            out.append(t)
                    val = out
                else:
                    for sc in val:
                        if "골절 진단비" in sc["items"]:
                            i = sc["items"].index("골절 진단비")
                            sc["items"][i:i + 1] = ["골절 진단비 (치아파절 포함)", "골절 진단비 (치아파절 제외)"]
                c.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps(val, ensure_ascii=False), key))


def get_setting(key):
    with conn() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else None


def set_setting(key, value):
    with conn() as c:
        c.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (key, json.dumps(value, ensure_ascii=False)))


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


# ---------- 고객 ----------

def _last4(phone):
    d = "".join(ch for ch in (phone or "") if ch.isdigit())
    return d[-4:] if len(d) >= 4 else ""


def find_login(name, birth, last4=""):
    """(고객id, 상태). 상태: ok / none / need4(동명이인이라 휴대폰 뒤 4자리 필요) / nophone(구분할 번호가 없음)"""
    with conn() as c:
        rows = c.execute("SELECT id, phone FROM customers WHERE replace(name,' ','')=? AND birth=? ORDER BY id",
                         (name.replace(" ", ""), birth)).fetchall()
    if not rows:
        return None, "none"
    if len(rows) == 1:
        return rows[0]["id"], "ok"
    if not last4:
        return None, "need4"
    hit = [r["id"] for r in rows if _last4(r["phone"]) == last4]
    if len(hit) == 1:
        return hit[0], "ok"
    if not any(_last4(r["phone"]) for r in rows):
        return None, "nophone"
    return None, "need4"


def dup_groups():
    """이름·생년월일이 같은 고객 id → 같은 사람 수"""
    with conn() as c:
        rows = c.execute("SELECT id, replace(name,' ','') n, birth FROM customers").fetchall()
    cnt = {}
    for r in rows:
        cnt[(r["n"], r["birth"])] = cnt.get((r["n"], r["birth"]), 0) + 1
    return {r["id"]: cnt[(r["n"], r["birth"])] for r in rows if cnt[(r["n"], r["birth"])] > 1}


def dup_of(cid, name, birth):
    """같은 이름·생년월일인 다른 고객 목록"""
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT id, name, phone FROM customers WHERE replace(name,' ','')=? AND birth=? AND id<>?",
                                           ((name or "").replace(" ", ""), birth or "", cid or 0))]


def touch_seen(cid):
    with conn() as c:
        c.execute("UPDATE customers SET last_seen=? WHERE id=?", (now(), cid))


def set_consent(cid, ver):
    """고객이 개인정보 동의를 누른 시각과 안내문 판을 남김"""
    with conn() as c:
        c.execute("UPDATE customers SET consent_at=?, consent_ver=? WHERE id=?", (now(), ver, cid))


def set_wait_off(pid, off=True):
    """보험 하나의 면책·감액 표시 끄기/켜기"""
    with conn() as c:
        c.execute("UPDATE policies SET wait_off=? WHERE id=?", ("1" if off else "", pid))


def set_meet_addr(cid, addr):
    """미팅 장소 주소만 바꾸기 (최근 수정 시각은 그대로)"""
    with conn() as c:
        c.execute("UPDATE customers SET meet_addr=? WHERE id=?", (addr, cid))


def list_customers(q=""):
    with conn() as c:
        if q:
            rows = c.execute("SELECT * FROM customers WHERE name LIKE ? OR birth LIKE ? OR meet_addr LIKE ? ORDER BY updated_at DESC",
                             (f"%{q}%", f"%{q}%", f"%{q}%")).fetchall()
        else:
            rows = c.execute("SELECT * FROM customers ORDER BY updated_at DESC").fetchall()
    return [dict(r) for r in rows]


def get_customer(cid, secrets=False):
    with conn() as c:
        r = c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["coverages"] = [_cov(dict(x)) for x in c.execute("SELECT * FROM coverages WHERE customer_id=? ORDER BY sort, id", (cid,))]
        d["policies"] = [dict(x) for x in c.execute("SELECT * FROM policies WHERE customer_id=? ORDER BY id", (cid,))]
    # 권장금액은 항상 관리자 설정값을 따름 (설정에 없는 항목만 고객별 값 사용)
    tpl = {t["item"]: (t.get("recommended") or "").strip() for t in (get_setting("template") or [])}
    for cv in d["coverages"]:
        if tpl.get(cv["item"]):
            cv["recommended"] = tpl[cv["item"]]
    acc = dec(d["account_enc"])
    d["account"] = acc if secrets else ""
    d["account_masked"] = mask_account(acc)
    d["has_account"] = bool(acc)
    if secrets:
        d["rrn"] = dec(d["rrn_enc"])
        d["c_rrn"] = dec(d["c_rrn_enc"])
    d["has_rrn"] = bool(d["rrn_enc"])
    return d


def _cov(x):
    try:
        x["parts"] = json.loads(x.get("parts") or "[]")
    except Exception:
        x["parts"] = []
    return x


def sum_parts(parts):
    """보험사별 금액 → (합계 문자열, 주 보험사)"""
    parts = [p for p in parts if (p.get("insurer") or p.get("amount"))]
    if not parts:
        return None, ""
    nums, has_join = 0.0, False
    for p in parts:
        a = str(p.get("amount") or "")
        d = "".join(ch for ch in a if ch.isdigit() or ch == ".")
        if d:
            nums += float(d)
        elif "가입" in a:
            has_join = True
    main = max(parts, key=lambda p: float("".join(ch for ch in str(p.get("amount") or "") if ch.isdigit()) or 0))["insurer"]
    total = (str(int(nums)) if nums == int(nums) else str(nums)) if nums else ("가입" if has_join else "")
    return total, main or parts[0].get("insurer", "")


def mask_account(acc):
    digits = "".join(ch for ch in acc if ch.isdigit())
    if len(digits) <= 6:
        return acc
    return digits[:3] + "-" + "*" * (len(digits) - 6) + "-" + digits[-3:]


def save_customer(cid, f):
    """f: 폼 값 dict. 주민번호·계좌는 값이 들어온 경우에만 바꾼다."""
    cols = ["name", "birth", "phone", "address", "gen", "note", "bank", "minor", "c_name", "c_phone", "c_address", "relation",
            "silson_date", "gen_auto", "meet_addr"]
    vals = [f.get(k, 1 if k == "gen_auto" else ("4세대" if k == "gen" else 0 if k == "minor" else "")) for k in cols]
    with conn() as c:
        if cid:
            c.execute(f"UPDATE customers SET {', '.join(k + '=?' for k in cols)}, updated_at=? WHERE id=?", vals + [now(), cid])
        else:
            cur = c.execute(f"INSERT INTO customers({', '.join(cols)}, updated_at) VALUES({', '.join('?' * len(cols))}, ?)", vals + [now()])
            cid = cur.lastrowid
        if f.get("rrn"):
            c.execute("UPDATE customers SET rrn_enc=? WHERE id=?", (enc(f["rrn"]), cid))
        if f.get("c_rrn"):
            c.execute("UPDATE customers SET c_rrn_enc=? WHERE id=?", (enc(f["c_rrn"]), cid))
        if f.get("account"):
            c.execute("UPDATE customers SET account_enc=? WHERE id=?", (enc(f["account"]), cid))
    return cid


def save_account(cid, bank, account):
    with conn() as c:
        c.execute("UPDATE customers SET bank=?, account_enc=?, updated_at=? WHERE id=?", (bank, enc(account), now(), cid))


def replace_coverages(cid, rows):
    with conn() as c:
        c.execute("DELETE FROM coverages WHERE customer_id=?", (cid,))
        for i, r in enumerate(rows):
            parts = [p for p in (r.get("parts") or []) if p.get("insurer") or p.get("amount")]
            amount, insurer = r.get("amount", ""), r.get("insurer", "")
            if parts:
                amount, insurer = sum_parts(parts)
            c.execute("INSERT INTO coverages(customer_id, grp, item, amount, recommended, insurer, sort, parts) VALUES(?,?,?,?,?,?,?,?)",
                      (cid, r["grp"], r["item"], amount, r.get("recommended", ""), insurer, i,
                       json.dumps(parts, ensure_ascii=False) if len(parts) > 1 else ""))
        c.execute("UPDATE customers SET updated_at=? WHERE id=?", (now(), cid))


def replace_policies(cid, rows):
    WK = ("mj_days", "gm_months", "gm_rate", "wait_off")
    with conn() as c:
        # 엑셀로 다시 채울 때도 직접 고쳐 둔 면책·감액 값은 같은 보험(보험사+상품)이면 그대로 둠
        old = {(r["insurer"], r["product"]): r for r in c.execute("SELECT * FROM policies WHERE customer_id=?", (cid,))}
        c.execute("DELETE FROM policies WHERE customer_id=?", (cid,))
        for r in rows:
            if r.get("insurer"):
                prev = old.get((r["insurer"], r.get("product", "")))
                w = [str(r[k]).strip() if k in r else (prev[k] if prev else "") for k in WK]
                c.execute("INSERT INTO policies(customer_id, insurer, product, premium, is_silson, join_date, term, mj_days, gm_months, gm_rate, wait_off) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                          (cid, r["insurer"], r.get("product", ""), r.get("premium", ""), 1 if r.get("is_silson") else 0,
                           r.get("join_date", ""), r.get("term", ""), *w))


def delete_customer(cid):
    with conn() as c:
        c.execute("DELETE FROM customers WHERE id=?", (cid,))


def merge_coverages(cid, found):
    """증권 자동 입력: 같은 항목은 금액·보험사를 덮어쓰고, 없는 항목은 추가"""
    cur = get_customer(cid)["coverages"]
    by = {r["item"]: r for r in cur}
    for f in found:
        if f["item"] in by:
            by[f["item"]].update(amount=f["amount"], insurer=f.get("insurer") or by[f["item"]]["insurer"], parts=f.get("parts") or [])
        else:
            rec = next((t.get("recommended", "") for t in (get_setting("template") or []) if t["item"] == f["item"]), "")
            cur.append({"grp": f["grp"], "item": f["item"], "amount": f["amount"], "recommended": rec,
                        "insurer": f.get("insurer", ""), "parts": f.get("parts") or []})
    replace_coverages(cid, cur)


# ---------- 실손 세대 자동 판정 (가입일 기준) ----------
GEN_PERIODS = [("1세대", "00000000", "20090930"), ("2세대", "20091001", "20170331"), ("3세대", "20170401", "20210630"),
               ("4세대", "20210701", "20260505"), ("5세대", "20260506", "99991231")]


def gen_from_date(d):
    """'2019.05.21', '2019-05', '201905' → '3세대' (일이 없으면 1일로 봄). 날짜를 못 읽으면 ''"""
    digits = "".join(ch for ch in (d or "") if ch.isdigit())
    if len(digits) < 6:
        return ""
    ymd = (digits + "01")[:8]
    for g, a, b in GEN_PERIODS:
        if a <= ymd <= b:
            return g
    return ""


def set_silson(cid, date):
    g = gen_from_date(date)
    if not g:
        return
    with conn() as c:
        c.execute("UPDATE customers SET silson_date=?, gen=?, gen_auto=1, updated_at=? WHERE id=?", (date, g, now(), cid))


# ---------- 가족 보장확인 요청 ----------
FAMILY_KEEP = "-3 months"   # 요청은 3개월 지나면 자동 삭제


def save_rrn(cid, rrn):
    """고객이 청구 화면에서 넣은 본인 주민번호 저장 (비어 있을 때만, 암호화)"""
    with conn() as c:
        c.execute("UPDATE customers SET rrn_enc=?, updated_at=? WHERE id=? AND (rrn_enc IS NULL OR rrn_enc='')", (enc(rrn), now(), cid))


def birth_from_rrn(rrn):
    """주민번호 13자리 → 생년월일 8자리 (형식이 틀리면 '')"""
    if len(rrn) != 13 or not rrn.isdigit():
        return ""
    cent = {"1": "19", "2": "19", "5": "19", "6": "19", "3": "20", "4": "20", "7": "20", "8": "20", "9": "18", "0": "18"}[rrn[6]]
    b = cent + rrn[:6]
    try:
        datetime.date(int(b[:4]), int(b[4:6]), int(b[6:]))
    except ValueError:
        return ""
    if b > datetime.datetime.now(__import__("zoneinfo").ZoneInfo("Asia/Seoul")).date().strftime("%Y%m%d"):
        return ""
    return b


def purge_family():
    with conn() as c:
        c.execute("DELETE FROM family_requests WHERE created_at < strftime('%Y-%m-%d %H:%M', 'now', 'localtime', ?)", (FAMILY_KEEP,))


def add_family_request(cid, requester, relation, name, rrn):
    t = now()
    with conn() as c:
        c.execute("INSERT INTO family_requests(customer_id, requester, relation, name, rrn_enc, rrn_mask, consent_at, created_at) "
                  "VALUES(?,?,?,?,?,?,?,?)", (cid, requester, relation, name, enc(rrn), f"{rrn[:6]}-{rrn[6]}******", t, t))


def list_family():
    purge_family()
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM family_requests ORDER BY status='done', id DESC")]


def count_family_new():
    try:
        with conn() as c:
            return c.execute("SELECT COUNT(*) n FROM family_requests WHERE status='new'").fetchone()["n"]
    except Exception:
        return 0


def get_family(fid, secrets=False):
    with conn() as c:
        r = c.execute("SELECT * FROM family_requests WHERE id=?", (fid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    if secrets:
        d["rrn"] = dec(d["rrn_enc"])
    return d


def set_family_done(fid, done):
    with conn() as c:
        c.execute("UPDATE family_requests SET status=? WHERE id=?", ("done" if done else "new", fid))


def delete_family(fid):
    with conn() as c:
        c.execute("DELETE FROM family_requests WHERE id=?", (fid,))


def register_family(fid):
    """요청을 고객으로 등록. 같은 이름·생년월일 고객이 있으면 그 고객에 주민번호만 넣는다. 등록 후 요청의 주민번호는 지운다."""
    f = get_family(fid, secrets=True)
    if not f or not f.get("rrn"):
        return None
    birth = birth_from_rrn(f["rrn"])
    with conn() as c:
        ex = c.execute("SELECT id FROM customers WHERE replace(name,' ','')=? AND birth=?", (f["name"].replace(" ", ""), birth)).fetchone()
    cid = ex["id"] if ex else create_customer(f["name"], birth)
    with conn() as c:
        c.execute("UPDATE customers SET rrn_enc=?, updated_at=? WHERE id=?", (enc(f["rrn"]), now(), cid))
        if not ex:
            c.execute("UPDATE customers SET note=? WHERE id=?", (f"{f['requester']} 님의 {f['relation']} (가족 확인 요청으로 등록)", cid))
        c.execute("UPDATE family_requests SET status='done', done_customer_id=?, rrn_enc='', rrn_mask=? WHERE id=?",
                  (cid, f["rrn_mask"][:8] + "******", fid))
    return cid


def create_customer(name, birth):
    tpl = get_setting("template") or []
    cid = save_customer(None, {"name": name, "birth": birth, "gen": "4세대", "gen_auto": 1})
    replace_coverages(cid, [dict(t, amount="", insurer="") for t in tpl])
    return cid


def apply_template(old_tpl, new_tpl):
    """설정의 권장금액을 기존 고객에게도 반영.
    - 모든 고객의 해당 항목 권장금액을 설정값으로 맞춤
    - 설정에 새로 생긴 항목은 모든 고객에게 빈 줄로 추가
    반환: 바뀐 줄 수"""
    changed = 0
    with conn() as c:
        for t in new_tpl:
            item, rec = t["item"], t.get("recommended") or ""
            cur = c.execute("UPDATE coverages SET recommended=? WHERE item=? AND COALESCE(recommended,'')<>?", (rec, item, rec))
            changed += cur.rowcount
        ids = [r["id"] for r in c.execute("SELECT id FROM customers")]
        for cid in ids:
            have = {r["item"] for r in c.execute("SELECT item FROM coverages WHERE customer_id=?", (cid,))}
            mx = c.execute("SELECT COALESCE(MAX(sort),0) m FROM coverages WHERE customer_id=?", (cid,)).fetchone()["m"]
            for t in new_tpl:
                if t["item"] not in have:
                    mx += 1
                    c.execute("INSERT INTO coverages(customer_id, grp, item, amount, recommended, insurer, sort, parts) VALUES(?,?,?,?,?,?,?,'')",
                              (cid, t["grp"], t["item"], "", t.get("recommended") or "", "", mx))
                    changed += 1
    return changed


# ---------- 상담 메모 ----------
def list_memos(cid):
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM memos WHERE customer_id=? ORDER BY at DESC, id DESC", (cid,))]


def add_memo(cid, text, at=""):
    with conn() as c:
        c.execute("INSERT INTO memos(customer_id, at, text) VALUES(?,?,?)", (cid, at or now(), text))


def delete_memo(mid):
    with conn() as c:
        c.execute("DELETE FROM memos WHERE id=?", (mid,))


def last_memos():
    """고객 id → 가장 최근 메모"""
    with conn() as c:
        out = {}
        for r in c.execute("SELECT * FROM memos ORDER BY at, id"):   # 날짜가 가장 늦은 메모가 남음
            out[r["customer_id"]] = dict(r)
        return out


# ---------- 청구 진행 상황 ----------
CLAIM_STATUS = ["접수", "보험사 청구", "서류 보완", "지급 완료", "부지급"]


def add_claim(cid, visit, insurers, estimate, docs):
    t = now()
    with conn() as c:
        cur = c.execute("INSERT INTO claims(customer_id, created_at, visit, insurers, estimate, docs, updated_at) VALUES(?,?,?,?,?,?,?)",
                        (cid, t, visit, insurers, estimate, docs, t))
        return cur.lastrowid


def list_claims(cid=None, status=None):
    q, a = "SELECT k.*, c.name FROM claims k JOIN customers c ON c.id=k.customer_id", []
    w = []
    if cid:
        w.append("k.customer_id=?"); a.append(cid)
    if status:
        w.append("k.status=?"); a.append(status)
    if w:
        q += " WHERE " + " AND ".join(w)
    with conn() as c:
        return [dict(r) for r in c.execute(q + " ORDER BY k.id DESC", a)]


def claim_faxes(k):
    try:
        return json.loads(k.get("faxes") or "{}")
    except ValueError:
        return {}


def set_claim_fax(kid, insurer, fax):
    with conn() as c:
        r = c.execute("SELECT faxes FROM claims WHERE id=?", (kid,)).fetchone()
        d = claim_faxes(dict(r)) if r else {}
        d[insurer] = fax
        c.execute("UPDATE claims SET faxes=?, updated_at=? WHERE id=?", (json.dumps(d, ensure_ascii=False), now(), kid))


def claim_needs(k):
    """이 청구에서 고객이 전화로 팩스번호를 받아야 하는 보험사 목록 [{name, tel, how, got}]"""
    got = claim_faxes(k)
    out = []
    for n in (k.get("insurers") or "").split(","):
        n = n.strip()
        if not n:
            continue
        cc = claim_contact(n)
        if cc["need_call"]:
            out.append(dict(cc, got=got.get(n, "")))
    return out


def set_claim_mail(kid, msg):
    with conn() as c:
        c.execute("UPDATE claims SET mail=? WHERE id=?", (msg, kid))


def set_claim_insurers(kid, insurers):
    """청구에 보험사 추가 (다른 보험사 청구서를 보냈을 때)"""
    with conn() as c:
        c.execute("UPDATE claims SET insurers=?, updated_at=? WHERE id=?", (insurers, now(), kid))


def update_claim(kid, status, paid, note):
    with conn() as c:
        c.execute("UPDATE claims SET status=?, paid=?, admin_note=?, updated_at=? WHERE id=?", (status, paid, note, now(), kid))


def delete_claim(kid):
    """잘못 보낸·테스트 청구 지우기 (그 청구 한 건만)"""
    with conn() as c:
        return c.execute("DELETE FROM claims WHERE id=?", (kid,)).rowcount


def count_claims_new():
    try:
        with conn() as c:
            return c.execute("SELECT COUNT(*) n FROM claims WHERE status='접수'").fetchone()["n"]
    except Exception:
        return 0


def claim_contact(name):
    """보험사 접수 연락처: tel(청구 전화), fax(고정 팩스, 없으면 전화로 발급), how(안내)"""
    lines = get_setting("claimlines") or {}
    d = dict(lines.get(name) or {})
    if not d.get("tel"):
        d["tel"] = (get_setting("phones") or {}).get(name, "")
    d.setdefault("fax", ""); d.setdefault("how", "")
    d["name"] = name
    d["need_call"] = not d["fax"] and name in lines
    return d


# ---------- 고객 앱에서 들어온 상담 요청 ----------
def add_ask(cid, topic, detail, phone=""):
    with conn() as c:
        c.execute("INSERT INTO asks(customer_id, at, topic, detail, phone) VALUES(?,?,?,?,?)", (cid, now(), topic, detail, phone))


def list_asks(days=90):
    since = (datetime.datetime.now() - datetime.timedelta(days=days)).strftime("%Y-%m-%d")
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT a.*, c.name, c.birth, c.phone AS cphone FROM asks a LEFT JOIN customers c ON c.id=a.customer_id "
            "WHERE a.done=0 OR a.at>=? ORDER BY a.done, a.at DESC, a.id DESC", (since,))]


def set_ask_done(aid, done=True):
    with conn() as c:
        c.execute("UPDATE asks SET done=? WHERE id=?", (1 if done else 0, aid))


def count_asks_new():
    with conn() as c:
        return c.execute("SELECT COUNT(*) FROM asks WHERE done=0").fetchone()[0]


# ---------- 폰 알림(웹 푸시) 구독 ----------
def get_claim(kid):
    with conn() as c:
        r = c.execute("SELECT * FROM claims WHERE id=?", (kid,)).fetchone()
        return dict(r) if r else None


def add_sub(who, endpoint, p256dh, auth):
    with conn() as c:
        c.execute("INSERT OR REPLACE INTO push_subs(endpoint, who, p256dh, auth, at) VALUES(?,?,?,?,?)", (endpoint, who, p256dh, auth, now()))


# ---- 팀원 설치 코드 (팀장 앱에서 만들고, 팀원 앱이 확인하러 옴) ----
def add_team_code(label, code):
    with conn() as c:
        c.execute("INSERT INTO team_codes (label, code, created_at) VALUES (?,?,?)", (label, code, now()))


def list_team_codes():
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM team_codes ORDER BY id DESC")]


def get_team_code(code):
    with conn() as c:
        r = c.execute("SELECT * FROM team_codes WHERE code=?", (code,)).fetchone()
        return dict(r) if r else None


def use_team_code(code, install):
    with conn() as c:
        c.execute("UPDATE team_codes SET used_at=?, used_by=? WHERE code=? AND used_by=''", (now(), install, code))


def set_team_code(cid, **kw):
    """revoked=0/1 바꾸기"""
    with conn() as c:
        if "revoked" in kw:
            c.execute("UPDATE team_codes SET revoked=? WHERE id=?", (1 if kw["revoked"] else 0, cid))


def delete_team_code(cid):
    """아직 안 쓴 코드만 지움"""
    with conn() as c:
        c.execute("DELETE FROM team_codes WHERE id=? AND used_by=''", (cid,))


def fill_empty_settings():
    """팀원 앱: 자료 묶음을 받기 전에 빈 값으로 들어간 기본 설정을 채움 (이미 값이 있으면 그대로)"""
    with conn() as c:
        for k, v in (("template", defaults.COVERAGE_TEMPLATE), ("claimlines", defaults.CLAIM_LINES), ("scenarios", defaults.SCENARIOS)):
            if not v:
                continue
            r = c.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone()
            if not r:
                c.execute("INSERT INTO settings(key, value) VALUES(?, ?)", (k, json.dumps(v, ensure_ascii=False)))
            elif (r["value"] or "").strip() in ("", "[]", "{}", "null"):
                c.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps(v, ensure_ascii=False), k))
            elif k == "claimlines":
                cur = json.loads(r["value"])
                add = {n: x for n, x in v.items() if n not in cur}
                if add:
                    cur.update(add)
                    c.execute("UPDATE settings SET value=? WHERE key='claimlines'", (json.dumps(cur, ensure_ascii=False),))


def has_any_data():
    """이미 쓰던 앱인가 (고객이나 청구가 있으면)"""
    with conn() as c:
        return bool(c.execute("SELECT 1 FROM customers LIMIT 1").fetchone() or c.execute("SELECT 1 FROM claims LIMIT 1").fetchone())


def push_whos():
    """알림을 켠 사람 목록 ('admin', 'c12' …)"""
    with conn() as c:
        return {r[0] for r in c.execute("SELECT DISTINCT who FROM push_subs")}


def list_subs(who):
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM push_subs WHERE who=?", (who,))]


def del_sub(endpoint, who=None):
    with conn() as c:
        if who:
            c.execute("DELETE FROM push_subs WHERE endpoint=? AND who=?", (endpoint, who))
        else:
            c.execute("DELETE FROM push_subs WHERE endpoint=?", (endpoint,))
