"""폰 알림 (웹 푸시). 관리자: 새 청구·상담·가족 요청 / 고객: 청구 진행 상황.

열쇠(VAPID)는 처음 쓸 때 만들어 설정에 저장한다 (비밀 열쇠는 암호화해서).
알림 보내기는 화면을 기다리게 하지 않도록 뒤에서 처리한다."""
import base64, json, os, threading

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from . import db

_lock = threading.Lock()


def _b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _keys():
    with _lock:
        k = db.get_setting("vapid")
        if not k:
            key = ec.generate_private_key(ec.SECP256R1())
            pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()).decode()
            pub = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
            k = {"priv": db.enc(pem), "pub": _b64u(pub)}
            db.set_setting("vapid", k)
        return db.dec(k["priv"]), k["pub"]


def public_key():
    return _keys()[1]


def _send_one(sub, payload, pem):
    from pywebpush import webpush, WebPushException
    from py_vapid import Vapid
    try:
        webpush({"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}},
                json.dumps(payload, ensure_ascii=False), vapid_private_key=Vapid.from_pem(pem.encode()),
                vapid_claims={"sub": "mailto:" + (os.environ.get("MAIL_TO") or "admin@example.com")}, ttl=86400)
        return True
    except WebPushException as e:
        code = getattr(getattr(e, "response", None), "status_code", None)
        if code in (404, 410):          # 알림을 끈 기기 → 지움
            db.del_sub(sub["endpoint"])
        print("알림 실패:", code, e)
    except Exception as e:
        print("알림 실패:", e)
    return False


def send(who, title, body="", url="/", tag=None, wait=False):
    """who: 'admin' 또는 'c<고객번호>'. 구독한 기기가 없으면 아무 일도 안 함."""
    subs = db.list_subs(who)
    if not subs:
        return 0
    pem = _keys()[0]
    payload = {"title": title, "body": body, "url": url, "tag": tag}
    def run():
        return sum(_send_one(s, payload, pem) for s in subs)
    if wait:
        return run()
    threading.Thread(target=run, daemon=True).start()
    return len(subs)
