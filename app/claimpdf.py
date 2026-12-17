"""보험금 청구서 자동 작성 + 청구 PDF 묶기.

규칙 (2026-11 정리 문서 기준)
- 서명: 고객(또는 관리자 화면)에서 받은 서명 그림이 있으면 손글씨체 서명 칸(KCCAh 글꼴)마다 그려 넣고, 없으면 비운다.
  서명 그림은 청구서를 만드는 동안만 쓰고 저장하지 않는다. 서명자 성명 칸에는 이름만 넣는다.
- 필수 동의는 동의함(원본에 대부분 체크돼 있음, '확인란'은 체크). 선택 동의는 모두 동의하지 않음.
- 사고 내용(질병/상해, 사고일시, 경위, 진단명, 병원명)은 비운다.
- 입력칸은 글자로 굳혀서 저장한다 (입력칸 자체는 지움).
- 칸 양식(숫자를 네모칸에 하나씩)은 forms/cells.json의 칸 위치에 한 글자씩 쓴다.
"""
import io, json, os, datetime
import pypdf
from pypdf.generic import NameObject, ArrayObject
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORMS = os.path.join(BASE, "forms")
FONT_DIR = os.environ.get("FONT_DIR", os.path.join(BASE, "fonts"))

pdfmetrics.registerFont(TTFont("NG", os.path.join(FONT_DIR, "NanumGothic.ttf")))
pdfmetrics.registerFont(TTFont("NGB", os.path.join(FONT_DIR, "NanumGothicBold.ttf")))

INDEX = json.load(open(os.path.join(FORMS, "index.json"), encoding="utf-8"))     # 보험사 이름·파일 목록 (공개)
_CELLS = {"key": None, "v": {}}


class FormsMissing(Exception):
    """팀원 앱이 아직 청구서 양식(팀장 앱에서 받는 자료)을 못 받음"""


def _cells():
    """칸 위치 (팀장 앱은 저장소, 팀원 앱은 내려받은 자료에서). 파일이 바뀌면 다시 읽음"""
    from . import content
    d = content.forms_dir()
    p = os.path.join(d, "cells.json")
    try:
        key = (d, os.path.getmtime(p))
    except OSError:
        raise FormsMissing()
    if _CELLS["key"] != key:
        cells = json.load(open(p, encoding="utf-8"))
        mp = os.path.join(d, "cells_manual.json")
        if os.path.exists(mp):
            for _f, _m in json.load(open(mp, encoding="utf-8")).items():
                if not _f.startswith("_"):
                    cells.setdefault(_f, {}).update(_m)
        _CELLS.update(key=key, v=cells)
    return d, _CELLS["v"]


INSURER_NAMES = [i["name"] for i in INDEX]
# 입력칸이 없는 곳의 보험사별 처리 (쪽번호는 0부터, PDF 좌표)
EXTRA = {
    # 푸본현대: 심사 문자수령(선택)에 '동의함'이 미리 찍혀 있음 → 지우고 '동의하지 않음'에 체크
    "푸본현대생명": {4: [("fill", 521.5, 301.5, 540.5, 321.0, 0.925), ("box", 526.2, 305.0, 535.8, 314.5),
                    ("check", 457.5, 309.8)]},
}
EXPECT_LEN = {"주민앞": 6, "주민뒤": 7, "번호중간": 4, "번호뒤": 4}
# 입력칸 위에 회색 안내문구('상동 기재' 등)가 인쇄된 보험사: 해당 칸을 흰색으로 지우고 쓴다
WHITEOUT = {"메트라이프": ("수", "계좌"), "AIA생명": ("수",), "흥국생명": ("수이름",)}

# 입력칸이 없는 양식(그림 PDF)은 위치로 채운다. 좌표: x, 글자 세로 가운데의 '위에서부터' 거리(pt)
#   ("t", 쪽, 값이름, x, y, 최대폭[, "r"=오른쪽 정렬])  ("v", 쪽, 조건, x0, top0, x1, top1)  ("w", 쪽, x0, top0, x1, top1)=흰색으로 지움
_SL_AGREE = [(1, t) for t in (409.0, 469.9, 553.6)] + [(2, t) for t in (137.6, 196.4, 277.9, 654.2, 735.7)] + [(3, t) for t in (273.6, 319.7, 401.2)]
MANUAL = {
    "삼성생명": (
        [("t", 0, "피이름", 118, 124.9, 60), ("t", 0, "피주민", 232, 124.9, 92), ("t", 0, "휴대폰", 378, 124.9, 88),
         ("t", 0, "수이름", 118, 339.2, 60), ("t", 0, "수주민", 232, 339.2, 92), ("t", 0, "휴대폰", 378, 339.2, 88),
         ("t", 0, "수주소", 118, 373.2, 205), ("t", 0, "은행", 155, 458.2, 82), ("t", 0, "예금주", 278, 458.2, 82),
         ("t", 0, "계좌", 408, 458.2, 150),
         ("v", 0, "always", 525.8, 327.1, 533.8, 335.1), ("v", 0, "always", 489.8, 620.2, 497.8, 628.2),
         ("t", 0, "년4", 301, 724.8, 30, "r"), ("t", 0, "월", 326, 724.8, 20, "r"), ("t", 0, "일", 351, 724.8, 20, "r"),
         ("t", 0, "수이름", 445, 725.3, 75), ("s", 0, 498, 711, 566, 739),
         ("w", 3, 100.5, 666.5, 126, 676.5), ("t", 3, "피이름", 102, 671.3, 110),
         ("w", 3, 100.5, 695, 126, 705), ("t", 3, "수이름", 102, 699.7, 110),
         ("t", 3, "친권자부", 315, 671.3, 100, "", (312.5, 666.5, 339, 676.5)),
         ("t", 3, "친권자모", 457, 671.3, 100, "", (454.5, 666.5, 481, 676.5)),
         ("t", 3, "년4", 297, 750.4, 34, "r"), ("t", 3, "월", 331, 750.4, 20, "r"), ("t", 3, "일", 365, 750.4, 20, "r")]
        + [("v", pg, "always", 413.9, t, 422.9, t + 9) for pg, t in _SL_AGREE]
        + [("v", pg, "minor", 518.8, t, 527.8, t + 9) for pg, t in _SL_AGREE]
    ),
}


def _digits(s):
    return "".join(ch for ch in (s or "") if ch.isdigit())


def _name(o):
    par = o.get("/Parent")
    return str(o.get("/T") or (par.get_object().get("/T") if par else ""))


def _is_signature(o):
    return "KCCAh" in str(o.get("/DA") or "")


def build_values(c, today=None):
    """고객 정보 → 입력칸 이름별 값과 체크할 칸.
    c: name, rrn, phone, address, bank, account, (미성년자면) minor=True, c_name, c_rrn, c_phone, c_address, relation('모'/'부')"""
    today = today or datetime.datetime.now(__import__("zoneinfo").ZoneInfo("Asia/Seoul")).date()
    rrn = _digits(c.get("rrn"))
    # 전화번호 칸: advisor_phone이 오면 (관리자 설정 '내 번호로 받기') 모두 담당자 번호, 아니면 고객 번호
    phone = _digits(c.get("advisor_phone") or c.get("phone"))
    v, checks = {}, {"선동의X", "확인란", "확인란2", "확인란3"}
    if c.get("minor"):
        crrn, cphone = _digits(c.get("c_rrn")), _digits(c.get("advisor_phone") or c.get("c_phone"))
        rel = c.get("relation", "")
        v.update({
            "피이름": c["name"], "피주민앞": rrn[:6], "피주민뒤": rrn[6:],
            "피번호중간": cphone[3:7], "피번호뒤": cphone[7:], "피주소": c.get("c_address", ""),
            "계이름": c.get("c_name", ""), "계주민앞": crrn[:6], "계주민뒤": crrn[6:],
            "계번호중간": cphone[3:7], "계번호뒤": cphone[7:], "계주소": c.get("c_address", ""),
            "수이름": c.get("c_name", ""), "수주민앞": crrn[:6], "수주민뒤": crrn[6:],
            "수번호중간": cphone[3:7], "수번호뒤": cphone[7:],
            "보이름": c.get("c_name", ""), "보번호중간": cphone[3:7], "보번호뒤": cphone[7:],
            "법이름": c.get("c_name", ""), "법관계": rel, "피보관계": rel,
        })
        checks |= {"보계", "법정부" if rel == "부" else "법정모"}
    else:
        v.update({k: c["name"] for k in ("피이름", "계이름", "수이름", "보이름")})
        for p in ("피", "계", "수"):
            v[p + "주민앞"], v[p + "주민뒤"] = rrn[:6], rrn[6:]
        for p in ("피", "계", "수", "보"):
            v[p + "번호중간"], v[p + "번호뒤"] = phone[3:7], phone[7:]
        v["피주소"] = v["계주소"] = c.get("address", "")
        v["피보관계"] = "본인"
        checks |= {"보피"}
    # 이번 청구만 계약자가 다른 경우 (고객이 청구 화면에서 직접 입력) — 계약자 칸만 바꿈
    if c.get("ct_name"):
        trrn = _digits(c.get("ct_rrn"))
        v["계이름"], v["계주민앞"], v["계주민뒤"] = c["ct_name"], trrn[:6], trrn[6:]
    v["은행"] = c.get("bank", "")
    v["계좌"] = c.get("account", "")
    v["년"], v["월"], v["일"] = today.strftime("%y"), str(today.month), str(today.day)
    v["년4"] = str(today.year)
    fmt_rrn = lambda r: f"{r[:6]}-{r[6:]}" if len(r) == 13 else r
    v["피주민"] = fmt_rrn(_digits(v.get("피주민앞", "") + v.get("피주민뒤", "")))
    v["수주민"] = fmt_rrn(_digits(v.get("수주민앞", "") + v.get("수주민뒤", "")))
    v["휴대폰"] = f"{phone[:3]}-{phone[3:7]}-{phone[7:]}" if len(phone) == 11 else phone
    v["수주소"] = c.get("c_address", "") if c.get("minor") else c.get("address", "")
    v["예금주"] = v.get("수이름", "")
    if c.get("minor"):
        v["친권자부" if c.get("relation") == "부" else "친권자모"] = c.get("c_name", "")
    return v, checks


def clean_sign(data):
    """화면에서 받은 서명(data:image/png;base64,… 또는 바이트) → 여백 자른 PNG 바이트. 비었거나 이상하면 None"""
    import base64
    from PIL import Image
    if not data:
        return None
    try:
        if isinstance(data, str):
            if not data.startswith("data:image/png;base64,") or len(data) > 600_000:
                return None
            data = base64.b64decode(data.split(",", 1)[1], validate=True)
        im = Image.open(io.BytesIO(data))
        if im.format != "PNG" or im.width * im.height > 3_000_000:
            return None
        im = im.convert("RGBA")
        alpha = im.getchannel("A")
        box = alpha.point(lambda a: 255 if a > 40 else 0).getbbox()
        if not box or sum(1 for a in alpha.getdata() if a > 40) < 60:      # 점 몇 개는 서명이 아님
            return None
        pad = 6
        box = (max(0, box[0] - pad), max(0, box[1] - pad), min(im.width, box[2] + pad), min(im.height, box[3] + pad))
        im = im.crop(box)
        ink = Image.new("RGBA", im.size, (20, 24, 60, 255)); ink.putalpha(im.getchannel("A"))   # 짙은 남색 펜
        out = io.BytesIO(); ink.save(out, "PNG"); return out.getvalue()
    except Exception:
        return None


def _draw_sign(cv, img, x0, y0, x1, y1):
    """서명 그림을 칸 안에 비율 유지해서 가운데 그리기"""
    iw, ih = img.getSize()
    bw, bh = (x1 - x0) - 4, (y1 - y0) - 2
    k = min(bw / iw, bh / ih)
    w, h = iw * k, ih * k
    cv.drawImage(img, x0 + (x1 - x0 - w) / 2, y0 + (y1 - y0 - h) / 2, w, h, mask="auto")


def _fit(text, font, size, width):
    while size > 5.5 and pdfmetrics.stringWidth(text, font, size) > width:
        size -= 0.5
    return size


def sign_slots(c):
    """서명 그림을 넣을 서명 칸 (칸 이름 기준)
    성인: 피보험자·수익자 칸 / 미성년자: 서명하는 사람은 부모 → 법정대리인(부·모 중 해당)·수익자 칸, 피보험자(자녀) 칸은 비움"""
    if c.get("minor"):
        return {"법이름", "수이름", "수이", "법정부" if c.get("relation") == "부" else "법정모"}
    return {"피이름", "수이름", "수이"}


def _overlay(page, pi, fmeta, insurer, values, checks, sign=None, slots=()):
    w, h = float(page.mediabox.width), float(page.mediabox.height)
    buf = io.BytesIO()
    cv = canvas.Canvas(buf, pagesize=(w, h))
    ann = page.get("/Annots")
    widgets = [a.get_object() for a in (ann.get_object() if ann is not None else [])
               if a.get_object().get("/Subtype") == "/Widget"]
    prefixes = []
    for o in widgets:
        name = _name(o)
        x0, y0, x1, y1 = [float(t) for t in o["/Rect"]]
        if _is_signature(o):
            if sign is not None and name in slots:
                _draw_sign(cv, sign, x0, y0, x1, y1)
            continue
        if str(o.get("/FT") or "") == "/Btn":
            if name in checks:
                cv.setFont("NGB", min(12, (y1 - y0) * 0.9))
                cv.drawCentredString((x0 + x1) / 2, (y0 + y1) / 2 - (y1 - y0) * 0.3, "V")
            continue
        text = values.get(name, "")
        if not text:
            continue
        # 회색 안내문구('상동 기재' 등)가 인쇄된 칸은 흰색으로 가리고 기입
        if any(name.startswith(pfx) for pfx in WHITEOUT.get(insurer, ())):
            cv.setFillColorRGB(1, 1, 1); cv.rect(x0 + 0.5, y0 + 0.5, x1 - x0 - 1, y1 - y0 - 1, stroke=0, fill=1)
            cv.setFillColorRGB(0, 0, 0)
        cell = fmeta.get(f"{pi}:{round(x0)}:{round(y0)}")
        digits = _digits(text)
        suffix = next((s for s in EXPECT_LEN if name.endswith(s)), None)
        if insurer == "동양생명" and name.endswith("주민뒤"):
            digits = text = digits[:2]  # 뒷자리 5칸이 *****로 인쇄된 양식
        use_cells = cell and digits and len(cell["cells"]) >= len(digits) and (
            suffix is None or insurer == "동양생명" or len(cell["cells"]) == EXPECT_LEN[suffix])
        if use_cells:
            cy0, cy1 = cell["y"]
            for a, b in cell.get("whiteout", []):
                cv.setFillColorRGB(1, 1, 1); cv.rect(a + 1.2, cy0 + 1.5, b - a - 2.4, cy1 - cy0 - 3, stroke=0, fill=1)
            cv.setFillColorRGB(0, 0, 0)
            size = min(11, (cy1 - cy0) * 0.7)
            cv.setFont("NG", size)
            for ch, cx in zip(digits, cell["cells"]):
                cv.drawCentredString(cx, (cy0 + cy1) / 2 - size * 0.35, ch)
            if cell.get("prefix"):
                prefixes.append((cell["prefix"], cy0, cy1))
            continue
        size = _fit(text, "NG", min(10, (y1 - y0) * 0.6), (x1 - x0) - 4)
        cv.setFont("NG", size)
        cv.drawString(x0 + 2, (y0 + y1) / 2 - size * 0.35, text)
    for kind, *a in EXTRA.get(insurer, {}).get(pi, []):
        if kind in ("white", "fill"):
            g = a[4] if kind == "fill" else 1
            cv.setFillColorRGB(g, g, g); cv.rect(a[0], a[1], a[2] - a[0], a[3] - a[1], stroke=0, fill=1)
        elif kind == "box":
            cv.setStrokeColorRGB(0.35, 0.35, 0.35); cv.setLineWidth(0.6)
            cv.rect(a[0], a[1], a[2] - a[0], a[3] - a[1], stroke=1, fill=0)
        elif kind == "check":
            cv.setFillColorRGB(0, 0, 0); cv.setFont("NGB", 11); cv.drawCentredString(a[0], a[1] - 4, "V")
    for item in MANUAL.get(insurer, ()):
        if item[1] != pi:
            continue
        kind = item[0]
        if kind == "s":     # 서명 자리 (입력칸 없는 양식)
            if sign is not None:
                _, _, a0, t0, a1, t1 = item
                _draw_sign(cv, sign, a0, h - t1, a1, h - t0)
        elif kind == "w":
            _, _, a0, t0, a1, t1 = item
            cv.setFillColorRGB(1, 1, 1); cv.rect(a0, h - t1, a1 - a0, t1 - t0, stroke=0, fill=1)
        elif kind == "v":
            _, _, cond, a0, t0, a1, t1 = item
            if cond == "always" or (cond == "minor" and "보계" in checks):
                cv.setFillColorRGB(0, 0, 0); cv.setFont("NGB", 10)
                cv.drawCentredString((a0 + a1) / 2, h - (t0 + t1) / 2 - 3.5, "V")
        else:
            _, _, key, x, mid, width, *opt = item
            text = values.get(key, "")
            if not text:
                continue
            size = _fit(text, "NG", 9.5, width)
            if len(opt) > 1:   # 값을 쓸 때만 회색 안내문구를 지움
                a0, t0, a1, t1 = opt[1]
                cv.setFillColorRGB(1, 1, 1); cv.rect(a0, h - t1, a1 - a0, t1 - t0, stroke=0, fill=1)
            cv.setFillColorRGB(0, 0, 0); cv.setFont("NG", size)
            if opt and opt[0] == "r":
                cv.drawRightString(x, h - mid - size * 0.35, text)
            else:
                cv.drawString(x, h - mid - size * 0.35, text)
    cv.setFillColorRGB(0, 0, 0)
    # 칸 양식의 '010': 인쇄된 글자를 지우고 세 칸에 0·1·0을 다시 씀 (한화손해 '-' 인쇄 오류 포함)
    for boxes, cy0, cy1 in prefixes:
        bx0, bx1 = boxes[0][0], boxes[-1][1]
        for (ppi, tx0, ty0, tx1, ty1) in fmeta.get("_010", []):
            if ppi == pi and tx1 > bx0 - 10 and tx0 < bx1 + 10 and ty0 < cy1 + 4 and ty1 > cy0 - 4:
                cv.setFillColorRGB(1, 1, 1); cv.rect(tx0 - 0.5, ty0 + 1, tx1 - tx0 + 1, ty1 - ty0 - 2, stroke=0, fill=1)
        cv.setFillColorRGB(1, 1, 1)
        for a, b in boxes:
            cv.rect(a + 1.2, cy0 + 1.5, b - a - 2.4, cy1 - cy0 - 3, stroke=0, fill=1)
        cv.setFillColorRGB(0, 0, 0)
        size = min(11, (cy1 - cy0) * 0.7)
        cv.setFont("NG", size)
        for ch, (a, b) in zip("010", boxes):
            cv.drawCentredString((a + b) / 2, (cy0 + cy1) / 2 - size * 0.35, ch)
    cv.showPage(); cv.save(); buf.seek(0)
    return pypdf.PdfReader(buf).pages[0]


def _strip_widgets(page):
    ann = page.get("/Annots")
    if ann is None:
        return
    keep = ArrayObject([a for a in ann.get_object() if a.get_object().get("/Subtype") != "/Widget"])
    if keep:
        page[NameObject("/Annots")] = keep
    else:
        del page[NameObject("/Annots")]


def claim_form_pages(insurer, customer, today=None):
    """해당 보험사 청구서+동의서를 채운 페이지 목록"""
    meta = next(i for i in INDEX if i["name"] == insurer)
    values, checks = build_values(customer, today)
    sign = ImageReader(io.BytesIO(customer["sign"])) if customer.get("sign") else None
    fdir, cells = _cells()
    reader = pypdf.PdfReader(os.path.join(fdir, meta["file"]))
    fmeta = cells.get(meta["file"], {})
    pages = []
    for pi, page in enumerate(reader.pages):
        ov = _overlay(page, pi, fmeta, insurer, values, checks, sign, sign_slots(customer))
        _strip_widgets(page)
        page.merge_page(ov)
        pages.append(page)
    return pages


# ---------- 고객 서류 쪽 ----------

def _shrink(data, long_side=1800, quality=80):
    """서류 사진을 읽기 좋은 크기의 JPEG로 줄인다 (A4 한 장에 충분, 메일 용량 줄이기)"""
    from PIL import Image, ImageOps
    try:
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im)          # 휴대폰 사진 회전 정보 반영
        im = im.convert("RGB")
        if max(im.size) > long_side:
            r = long_side / max(im.size)
            im = im.resize((round(im.width * r), round(im.height * r)), Image.LANCZOS)
        out = io.BytesIO(); im.save(out, "JPEG", quality=quality, optimize=True)
        out.seek(0)
        return out
    except Exception:
        return io.BytesIO(data)


def _image_page(data, caption):
    buf = io.BytesIO()
    cv = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    img = ImageReader(_shrink(data)); iw, ih = img.getSize()
    s = min((W - 72) / iw, (H - 110) / ih)
    cv.drawImage(img, (W - iw * s) / 2, H - 60 - ih * s, iw * s, ih * s)
    cv.setFont("NG", 10); cv.setFillColorRGB(0.35, 0.39, 0.47); cv.drawString(36, H - 36, caption)
    cv.showPage(); cv.save(); buf.seek(0)
    return pypdf.PdfReader(buf).pages[0]


def build_claim_pdf(summary, customer, insurers, docs, today=None):
    """보험사별 청구서·동의서 + 고객 서류를 한 PDF로 (요약은 메일 본문에 쓰고 PDF에는 넣지 않음)
    summary: 예전 호환용 (쓰지 않음). docs: [(파일명, 바이트, 설명)] — 이미지 또는 PDF. 쪽이 없으면 None"""
    writer = pypdf.PdfWriter()
    form_pages, doc_pages = [], []
    for ins in insurers:
        try:
            form_pages.append((ins, claim_form_pages(ins, customer, today)))
        except FormsMissing:          # 팀원 앱: 양식을 아직 못 받음 → 고객 서류만
            break
    for fname, data, cap in docs:
        if fname.lower().endswith(".pdf") or data[:4] == b"%PDF":
            for p in pypdf.PdfReader(io.BytesIO(data)).pages:
                doc_pages.append(p)
        else:
            doc_pages.append(_image_page(data, cap))
    # 맨 앞 요약 쪽은 넣지 않음 (요약은 메일 본문에) — 청구서·동의서 다음에 고객 서류
    for _, pages in form_pages:
        for p in pages:
            writer.add_page(p)
    for p in doc_pages:
        writer.add_page(p)
    if not writer.pages:
        return None
    out = io.BytesIO(); writer.write(out)
    return out.getvalue()
