"""고객 데이터 백업 · 복원 · 매주 자동 백업 메일

백업 파일은 ENCRYPTION_KEY로 암호화돼 있어서 이 앱(같은 키)으로만 복원할 수 있다.
"""
import datetime, gzip, io, os, shutil, sqlite3, tarfile, tempfile, threading, time

from . import db, mailer

EVERY_DAYS = 7
MAGIC = b"SQLite format 3\x00"


BANNER_DIR = os.path.join(db.DATA_DIR, "banner")


def make_backup():
    """(파일명, 암호화된 바이트) — 고객 데이터(app.db)와 광고 배너 이미지·자료를 한 파일로"""
    with tempfile.TemporaryDirectory() as td:
        tmp = os.path.join(td, "b.db")
        src, dst = sqlite3.connect(db.DB_PATH), sqlite3.connect(tmp)
        with dst:
            src.backup(dst)
        src.close(); dst.close()
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            tar.add(tmp, arcname="app.db")
            if os.path.isdir(BANNER_DIR):
                for n in sorted(os.listdir(BANNER_DIR)):
                    f = os.path.join(BANNER_DIR, n)
                    if os.path.isfile(f):
                        tar.add(f, arcname="banner/" + n)
    data = db._fernet().encrypt(gzip.compress(buf.getvalue()))
    return f"bohum-backup-{datetime.datetime.now():%Y%m%d-%H%M}.bak", data


def restore(data):
    """백업 파일로 되돌림. 지금 데이터는 app.db.before-restore-날짜 로 남겨 둔다. 실패하면 ValueError"""
    try:
        raw = gzip.decompress(db._fernet().decrypt(data))
    except Exception:
        raise ValueError("이 앱에서 만든 백업 파일이 아니거나 파일이 손상됐어요.")
    files = {}
    if not raw.startswith(MAGIC):          # 새 형식: 고객 데이터 + 배너 파일 묶음
        try:
            with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
                for m in tar.getmembers():
                    if not m.isfile():
                        continue
                    if m.name == "app.db":
                        raw_db = tar.extractfile(m).read()
                    elif m.name.startswith("banner/"):
                        fn = os.path.basename(m.name)
                        if fn and not fn.startswith(".") and "/" not in fn and "\\" not in fn:
                            files[fn] = tar.extractfile(m).read()
            raw = raw_db
        except Exception:
            raise ValueError("백업 파일 내용이 올바르지 않아요.")
        if not raw.startswith(MAGIC):
            raise ValueError("백업 파일 내용이 올바르지 않아요.")
    with tempfile.TemporaryDirectory() as td:
        tmp = os.path.join(td, "r.db")
        open(tmp, "wb").write(raw)
        src = sqlite3.connect(tmp)
        n = src.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
        shutil.copy2(db.DB_PATH, f"{db.DB_PATH}.before-restore-{datetime.datetime.now():%Y%m%d-%H%M%S}")
        dst = sqlite3.connect(db.DB_PATH)
        with dst:
            src.backup(dst)
        src.close(); dst.close()
    if files:
        os.makedirs(BANNER_DIR, exist_ok=True)
        for fn, b in files.items():
            with open(os.path.join(BANNER_DIR, fn), "wb") as f:
                f.write(b)
    db.init()
    return n


def email_backup(reason="자동"):
    if not (os.environ.get("GMAIL_ADDRESS") and os.environ.get("GMAIL_APP_PASSWORD")):
        db.set_setting("backup_last", {"at": db.now(), "ok": False, "msg": "메일 설정이 없어 보내지 못했어요"})
        return False
    name, data = make_backup()
    with db.conn() as c:
        n = c.execute("SELECT COUNT(*) n FROM customers").fetchone()["n"]
    try:
        mailer.send(f"[보장관리 백업] {datetime.datetime.now(__import__("zoneinfo").ZoneInfo("Asia/Seoul")).date():%Y.%m.%d} · 고객 {n}명",
                    f"보장관리 앱 고객 데이터 백업이에요 ({reason}).\n\n"
                    "· 첨부 파일은 암호화돼 있어 이 앱에서만 열 수 있어요.\n"
                    "· 문제가 생기면 관리자 화면 > 백업 > '백업 파일로 되돌리기'에 이 파일을 올리면 돼요.\n"
                    "· 이 메일은 지우지 말고 보관해 주세요. 최근 몇 개만 남겨 두면 충분해요.",
                    [(name, data, "application/octet-stream")])
    except Exception as e:
        db.set_setting("backup_last", {"at": db.now(), "ok": False, "msg": f"발송 실패: {type(e).__name__}"})
        return False
    db.set_setting("backup_last", {"at": db.now(), "ok": True, "msg": f"고객 {n}명 · {len(data)//1024 + 1}KB"})
    db.set_setting("backup_auto_at", db.now())
    return True


def _due():
    last = db.get_setting("backup_auto_at") or ""
    if not last:
        return True
    try:
        t = datetime.datetime.strptime(last, "%Y-%m-%d %H:%M")
    except ValueError:
        return True
    return datetime.datetime.now() - t >= datetime.timedelta(days=EVERY_DAYS)


def _loop():
    time.sleep(90)
    while True:
        try:
            if _due():
                email_backup("매주 자동")
        except Exception:
            pass
        time.sleep(1800)


def start_scheduler():
    if os.environ.get("BACKUP_AUTO", "1") != "1":
        return
    threading.Thread(target=_loop, daemon=True, name="weekly-backup").start()
