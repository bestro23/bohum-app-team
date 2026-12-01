"""고객 리포트 광고 배너 — 여러 개를 올려 자동으로 넘어가게 (관리자 화면에서 교체)"""
import io, os, re, secrets, time

from PIL import Image, ImageOps

from . import db

DIR = os.path.join(db.DATA_DIR, "banner")
MAX_BYTES = 8 * 1024 * 1024
MAX_W = 1200
MAX_ITEMS = 5
DOC_MAX_PAGES = 20
PDF_MAX = 30 * 1024 * 1024
# 배너를 누르면 여는 앱 안 페이지 (계산기 등)
PAGES = {"dollar": "달러로 목돈 키우기 (계산 페이지)", "dental": "치아보험 안내 (할인 안내 페이지)",
         "checkup": "건강검진 안내 (센터 고르고 신청)"}


# ---------- 저장 ----------
def _load():
    """배너 목록. 예전 한 장짜리 설정은 1번 배너로 옮긴다."""
    items = db.get_setting("banners")
    if items is None:
        old = db.get_setting("banner") or {}
        items = []
        if old.get("file"):
            old.pop("show", None)
            old["id"] = secrets.token_hex(4)
            items.append(old)
        db.set_setting("banners", items)
    return items


def _save(items):
    for it in items:
        it.pop("show", None)
    db.set_setting("banners", items)


def _norm(it):
    for k, v in (("on", False), ("file", ""), ("link", ""), ("alt", ""), ("clicks", 0), ("doc_title", ""), ("page", "")):
        it.setdefault(k, v)
    it["doc"] = [p for p in it.get("doc") or [] if os.path.exists(os.path.join(DIR, p["f"]))]
    if it["page"] not in PAGES:
        it["page"] = ""
    it["show"] = bool(it["on"] and it["file"] and os.path.exists(os.path.join(DIR, it["file"])))
    return it


def items():
    return [_norm(dict(it)) for it in _load()]


def visible():
    return [it for it in items() if it["show"]]


def get_item(iid):
    for it in items():
        if it["id"] == iid:
            return it
    return None


def files():
    """지금 쓰이는 배너·자료 파일 이름들"""
    out = set()
    for it in items():
        if it["file"]:
            out.add(it["file"])
        out |= {p["f"] for p in it["doc"]}
    return out


def _rm(names):
    keep = files()
    for f in names:
        if f and f not in keep:
            try:
                os.remove(os.path.join(DIR, f))
            except OSError:
                pass


# ---------- 입력 정리 ----------
def norm_link(s):
    """http(s) 주소 · 전화번호 · 빈칸만 허용"""
    s = (s or "").strip()
    if not s:
        return ""
    d = re.sub(r"[^0-9]", "", s)
    if re.fullmatch(r"[0-9\-\s]+", s) and 8 <= len(d) <= 12:
        return "tel:" + d
    if s.startswith("tel:") and re.fullmatch(r"tel:[0-9]{8,12}", s.replace("-", "")):
        return s.replace("-", "")
    if not re.match(r"https?://", s):
        if re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", s):      # javascript: 등 다른 형식은 막음
            raise ValueError("링크는 https://로 시작하는 주소나 전화번호만 넣을 수 있어요.")
        s = "https://" + s
    if not re.fullmatch(r"https?://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(:[0-9]+)?([/?#][^\s<>\"']*)?", s):
        raise ValueError("링크 주소를 확인해 주세요. 예) https://pf.kakao.com/…")
    return s


def save_image(data, prefix="banner", im=None):
    """올린 이미지를 다시 저장(크기 줄이고 안전하게)하고 파일 이름을 돌려줌"""
    if im is None:
        if len(data) > MAX_BYTES:
            raise ValueError("이미지가 너무 커요. 8MB 이하로 올려 주세요.")
        try:
            im = Image.open(io.BytesIO(data))
            im.load()
            im = ImageOps.exif_transpose(im)
        except Exception:
            raise ValueError("이미지 파일이 아니에요. JPG나 PNG로 올려 주세요.")
    if im.width < 300:
        raise ValueError("이미지가 너무 작아요. 가로 1080px 정도를 권해요.")
    if im.width > MAX_W:
        im = im.resize((MAX_W, round(im.height * MAX_W / im.width)), Image.LANCZOS)
    os.makedirs(DIR, exist_ok=True)
    alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
    name = f"{prefix}-{int(time.time()*1000)}-{secrets.token_hex(3)}.{'png' if alpha else 'jpg'}"
    if alpha:
        im.convert("RGBA").save(os.path.join(DIR, name), "PNG", optimize=True)
    else:
        im.convert("RGB").save(os.path.join(DIR, name), "JPEG", quality=86, optimize=True, progressive=True)
    return name, im.width, im.height


def doc_pages(uploads):
    """눌렀을 때 보여줄 자료: 이미지 여러 장 또는 PDF → 저장된 페이지 목록"""
    pages = []
    for fname, data in uploads:
        if not data:
            continue
        if data[:5] == b"%PDF-" or fname.lower().endswith(".pdf"):
            if len(data) > PDF_MAX:
                raise ValueError("PDF가 너무 커요. 30MB 이하로 올려 주세요.")
            import pypdfium2 as pdfium
            try:
                pdf = pdfium.PdfDocument(data)
            except Exception:
                raise ValueError("PDF를 열 수 없어요. 비밀번호가 걸려 있지 않은지 확인해 주세요.")
            for i in range(len(pdf)):
                if len(pages) >= DOC_MAX_PAGES:
                    break
                pg = pdf[i]
                im = pg.render(scale=1080 / pg.get_width()).to_pil().convert("RGB")
                pages.append(save_image(None, "doc", im))
        else:
            pages.append(save_image(data, "doc"))
        if len(pages) >= DOC_MAX_PAGES:
            break
    return [{"f": n, "w": w, "h": h} for n, w, h in pages]


# ---------- 바꾸기 ----------
def save(iid, on, link, alt, image=None, docs=None, doc_title="", doc_clear=False, page=""):
    """배너 하나 저장. iid가 없으면 새로 추가. 저장된 배너 id를 돌려줌."""
    lst = _load()
    it = next((x for x in lst if x.get("id") == iid), None) if iid else None
    if it is None:
        if len(lst) >= MAX_ITEMS:
            raise ValueError(f"배너는 {MAX_ITEMS}개까지 올릴 수 있어요. 안 쓰는 배너를 지우고 다시 올려 주세요.")
        if not image:
            raise ValueError("새 배너는 이미지를 먼저 올려 주세요.")
        it = {"id": secrets.token_hex(4), "clicks": 0}
        new = True
    else:
        new = False
    link = norm_link(link)
    gone = []
    if image:
        name, w, h = save_image(image)
        if it.get("file"):
            gone.append(it["file"])
        it.update(file=name, w=w, h=h, clicks=0)
    pages = doc_pages(docs) if docs else None
    if pages:
        gone += [p["f"] for p in it.get("doc") or []]
        it["doc"] = pages
    elif doc_clear:
        gone += [p["f"] for p in it.get("doc") or []]
        it["doc"] = []
    it["page"] = page if page in PAGES else ""
    it.update(on=bool(on), link=link, alt=(alt or "").strip()[:60], doc_title=(doc_title or "").strip()[:30], updated=db.now())
    if new:
        lst.append(it)
    _save(lst)
    _rm(gone)
    return it["id"]


def remove(iid):
    lst = _load()
    it = next((x for x in lst if x.get("id") == iid), None)
    if not it:
        return
    lst.remove(it)
    _save(lst)
    _rm([it.get("file")] + [p["f"] for p in it.get("doc") or []])


def move(iid, step):
    lst = _load()
    i = next((k for k, x in enumerate(lst) if x.get("id") == iid), None)
    if i is None:
        return
    j = max(0, min(len(lst) - 1, i + step))
    lst.insert(j, lst.pop(i))
    _save(lst)


def toggle(iid):
    lst = _load()
    for x in lst:
        if x.get("id") == iid:
            x["on"] = not x.get("on")
    _save(lst)


def click(iid):
    lst = _load()
    for x in lst:
        if x.get("id") == iid:
            x["clicks"] = int(x.get("clicks") or 0) + 1
            _save(lst)
            return x.get("link", "")
    return ""


SAMPLE = os.path.join(os.path.dirname(__file__), "static", "banner-sample.png")


def seed_sample(phone=""):
    """배너가 한 번도 설정된 적 없으면 샘플 배너를 넣어 둔다 (한 번만)"""
    if db.get_setting("banner_seeded") or _load() or not os.path.exists(SAMPLE):
        return False
    with open(SAMPLE, "rb") as f:
        name, w, h = save_image(f.read())
    d = re.sub(r"[^0-9]", "", phone or "")
    _save([{"id": secrets.token_hex(4), "on": True, "file": name, "w": w, "h": h, "clicks": 0, "updated": db.now(),
            "link": f"tel:{d}" if 8 <= len(d) <= 12 else "", "alt": "보험 점검, 전화 한 통이면 돼요"}])
    db.set_setting("banner_seeded", True)
    return True


SEEDS = [  # (설정 이름, 이미지, 페이지, 설명)
    ("seed_dollar", "banner-dollar.png", "dollar", "은행 적금으로 치면 연 9.0%짜리 효과, 10년 뒤 150%의 비밀 보기"),
    ("seed_dental", "banner-dental.png", "dental", "치아보험, 지금 가입하면 5만원에서 1만원, 기간 한정 할인"),
    ("seed_checkup", "banner-checkup.png", "checkup", "건강검진, 올해가 가기 전에 위·대장 내시경까지 25만원부터"),
]


def _seed(key, img, page, alt):
    path = os.path.join(os.path.dirname(__file__), "static", img)
    if db.get_setting(key) or not os.path.exists(path):
        return False
    lst = _load()
    if len(lst) >= MAX_ITEMS:
        return False
    with open(path, "rb") as f:
        name, w, h = save_image(f.read())
    lst.append({"id": secrets.token_hex(4), "on": True, "file": name, "w": w, "h": h, "clicks": 0, "updated": db.now(),
                "link": "", "alt": alt, "page": page})
    _save(lst)
    db.set_setting(key, True)
    return True


def seed_dollar():
    return _seed(*SEEDS[0])


def seed_pages():
    """내 앱에 넣어 둔 배너들을 한 번씩만 등록"""
    return [_seed(*x) for x in SEEDS]
