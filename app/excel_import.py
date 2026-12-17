"""보장분석 엑셀 읽기 — 양식이 달라도 최대한 알아보게.

알아보는 표 모양 두 가지:
- 가로형: 위쪽에 회사명·상품명·가입시기·보험료 줄이 있고, 보험마다 한 열씩 금액이 있는 표
  (예: '김태우님 30세 BEFORE' — B열 분류, C~E열 담보, 합계 열 다음부터 보험별 열)
- 목록형: '담보명 | 가입금액 (| 보험사)' 처럼 한 줄에 담보 하나씩 있는 표
  (회사명·상품명·보험료가 가로로 늘어선 가입 보험 표가 따로 있으면 그것도 읽음)
둘 다 아니면, 담보 이름 옆에 숫자가 있는 줄을 모두 찾아 읽는다.

담보 이름은 비슷한 이름도 알아본다 (일반암·암진단비·암진단금 → 암 진단비).
못 알아본 담보는 관리자가 화면에서 한 번 골라 주면 그 이름을 기억해 다음부터 자동으로 연결한다 (learned).
금액은 만원 단위로 맞춘다 (원 단위 엑셀, '3천만원'·'1억' 같은 글자도 바꿈).
"""
import io, re
import openpyxl

from . import db

# ---------- 앱 기본 항목 (보장분석 리포트에 나오는 순서) ----------
ITEMS = [
    ("진단비", "암 진단비"), ("진단비", "뇌혈관 진단비"), ("진단비", "심혈관 진단비"),
    ("진단비", "골절 진단비 (치아파절 포함)"), ("진단비", "골절 진단비 (치아파절 제외)"),
    ("치료비 (매년 보장)", "암 치료비"), ("치료비 (매년 보장)", "뇌혈관 치료비"), ("치료비 (매년 보장)", "심혈관 치료비"),
    ("수술비", "상해수술비"), ("수술비", "질병수술비"), ("수술비", "종수술비 (1~5종 최대)"),
    ("기본 보장", "실손의료비"), ("기본 보장", "일반 사망"), ("기본 보장", "운전자 보험"),
]
ITEM_NAMES = [i for _, i in ITEMS]
SKIP, EXTRA = "_skip", "_extra"    # 기억해 둔 연결: 넣지 않기 / 기타 보장으로

# 상세보기(교통사고·입원 등) 계산이 찾는 이름으로 맞춰 둠 (양식마다 이름이 달라도 상세보기가 계산되게)
CANON = [
    ("유사암", ("유사암", "소액암", "갑상선암", "제자리암", "경계성종양", "기타피부암"), ("치료", "수술", "입원")),
    ("교통상해사망", ("교통상해사망", "교통사고사망"), ()),
    ("상해사망", ("상해사망",), ("교통",)),
    ("처리지원금(6주미만)", ("6주미만",), ()),
    ("운전자 합의금", ("합의금", "처리지원금", "형사합의"), ()),
    ("운전자 변호사", ("변호사",), ()),
    ("대물벌금", ("대물벌금", "벌금(대물)"), ()),
    ("운전자 대인벌금", ("대인벌금", "벌금(대인)", "벌금"), ("대물",)),
    ("운전자 자동차부상치료", ("자동차부상", "자동차사고부상", "자부상", "자부치"), ()),
    ("가족동승 부상치료", ("가족동승",), ()),
    ("5대골절 진단", ("5대골절",), ()),
    ("상해 깁스", ("깁스",), ()),
    ("상해 화상", ("화상",), ("수술",)),
    ("일배책 일상배상책임", ("일상생활배상", "일상배상", "일배책"), ()),
    ("부정맥 진단", ("부정맥",), ()),
    ("중환자실 입원(상해·질병)", ("중환자실",), ()),
    ("입원비 상해입원", ("상해입원",), ("중환자", "1인실", "수술")),
    ("입원비 질병입원", ("질병입원",), ("중환자", "1인실", "수술")),
    ("비급여 MRI", ("mri",), ()),
    ("비급여 도수·체외충격파", ("도수",), ()),
    ("비급여 주사제", ("주사",), ()),
    ("충수염 · 호흡기 · 추간판 수술", ("추간판", "충수염"), ()),
]
DRIVER = {"운전자 합의금", "처리지원금(6주미만)", "운전자 변호사", "대물벌금", "운전자 대인벌금", "운전자 자동차부상치료"}

HEAD = {
    "insurer": {"회사명", "보험사", "보험회사", "보험사명", "회사", "가입회사", "원수사", "보험회사명"},
    "product": {"상품명", "상품", "보험명", "보험상품명", "보험상품", "상품명칭", "계약명"},
    "date": {"가입시기", "가입일", "가입일자", "계약일", "계약일자", "가입연월", "가입년월", "가입년월일", "계약시기"},
    "term": {"납기/만기", "납기만기", "납입/만기", "납입기간/보험기간", "납기", "만기", "보험기간", "납입기간", "납입/보장기간"},
    "premium": {"보험료", "월보험료", "월납보험료", "납입보험료", "월납입보험료", "월납액", "월납입액", "합계보험료"},
}
COV_HEAD = {"담보", "담보명", "보장", "보장명", "보장내용", "보장항목", "항목", "특약", "특약명", "담보내용", "보장종류", "담보항목", "보장담보"}
CAT_HEAD = {"구분", "분류", "대분류", "보장구분", "카테고리", "보장분류", "담보구분"}
AMT_WORDS = ("가입금액", "보장금액", "보유금액", "현재", "가입", "금액", "합계", "보유", "준비", "보험금", "총")
NOT_AMT = ("권장", "필요", "부족", "추천", "목표", "제안", "차이", "변경후", "보완", "after", "적정", "판정", "비율", "보험료", "결과")
NAME_HEAD = {"고객명", "성명", "이름", "피보험자", "고객", "피보험자명"}
# 분류 없이 쓰면 뜻이 모호한 담보 이름 → 기억할 때 분류도 같이 씀
GENERIC = {"주요치료비", "치료비", "진단비", "진단", "수술비", "수술", "입원비", "입원", "통원", "경증", "중증", "일반", "기타"}


def norm(s):
    return re.sub(r"\s+", "", str(s or "")).lower()


def _txt(v):
    return re.sub(r"\s+", " ", str(v)).strip() if v not in (None, "") else ""


def learn_key(cat, label):
    n = norm(label)
    return f"{norm(cat)}|{n}" if n in GENERIC or not n else n


def norm_insurer(name, names):
    """엑셀의 회사명을 앱의 보험사 이름으로 맞춤 (예: '현대해상화재' → '현대해상', 'KB손보' → 'KB손해보험')"""
    n = (name or "").replace(" ", "").replace("(주)", "").replace("주식회사", "")
    if not n:
        return ""
    alias = {"손보": "손해보험", "화재해상": "화재", "해상화재": "해상"}
    for a, b in alias.items():
        n = n.replace(a, b)
    for cand in names:
        if n == cand or n == cand.replace("보험", ""):
            return cand
    for cand in names:
        if cand in n or n in cand:
            return cand
    return name


# ---------- 금액 ----------
_KO = re.compile(r"(?:(\d+(?:\.\d+)?)억)?(?:(\d+(?:\.\d+)?)천)?(?:(\d+(?:\.\d+)?)백)?(\d+(?:\.\d+)?)?(만)?원?")


def _num(v, factor=1.0):
    """칸 값 → 만원 단위 숫자 (못 읽으면 None)"""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) * factor
    s = str(v).replace(",", "").replace(" ", "")
    if not s or not re.search(r"\d", s):
        return None
    m = _KO.fullmatch(s)
    if not m:
        return None
    eok, cheon, baek, rest, man = m.groups()
    if eok or cheon or baek or man:     # '1억5천만원', '3천만', '500만원'
        return (float(eok or 0) * 10000 + float(cheon or 0) * 1000 + float(baek or 0) * 100 + float(rest or 0))
    if s.endswith("원"):                # '100000원'
        return float(rest) / 10000
    return float(rest) * factor


# ---------- 담보 이름 알아보기 ----------
def _has(n, *ws):
    return any(w in n for w in ws)


def classify(cat, label):
    """(앱 항목, 우선순위, 확인 메모) — 우선순위 0이 정확히 맞는 담보, 1·2는 범위가 좁은 대신 쓰는 담보"""
    n = norm(label)
    for q in ("(유사암제외)", "유사암제외", "(소액암제외)", "소액암제외", "(갱신형)", "(비갱신형)", "(최초1회)", "최초1회"):
        n = n.replace(q, "")
    c = norm(cat)
    both = c + n
    if not n:
        return None
    if _has(n, "종수술") or re.search(r"1[~\-]5종", n):
        return ("종수술비 (1~5종 최대)", 0, "")
    if re.search(r"(\d+|n)대", n) or _has(n, "특정", "중대"):
        return None
    if "실손" in both or "실비" in both or ("의료비" in c and not _has(n, "비급여", "mri", "도수", "주사")):
        if not _has(n, "비급여", "mri", "도수", "주사"):
            return ("실손의료비", 0, "")
    # 치료비 (매년 보장)
    if "치료" in n and not _has(n, "부상", "자동차", "통원", "입원", "도수", "비급여", "치아", "간병", "화상", "골절", "유사", "소액", "갑상선"):
        if "암" in n or c in ("암", "암보장"):
            return ("암 치료비", 1 if _has(n, "항암", "표적", "방사선", "약물") else 0, "엑셀의 '%s' 금액 (범위가 다른 치료비)" % label.strip())
        if "뇌" in n or c.startswith("뇌"):
            return ("뇌혈관 치료비", 0, "")
        if "심" in n or c.startswith("심"):
            return ("심혈관 치료비", 0, "")
    # 수술비
    if "수술" in n and not _has(n, "암", "뇌", "심", "관절", "이식", "추간판", "충수", "백내장", "화상", "골절", "치아", "각막", "조혈"):
        if "상해" in both and "질병" not in n:
            return ("상해수술비", 0, "")
        if "질병" in both and "상해" not in n:
            return ("질병수술비", 0, "")
    # 사망
    if "사망" in n and not _has(n, "상해사망", "교통", "재해", "암사망", "뇌", "심"):
        if "질병사망" in n:
            return ("일반 사망", 1, "엑셀의 '%s' 금액 (상해 사망은 빠진 담보)" % label.strip())
        return ("일반 사망", 0, "")
    if n in ("종신", "주계약", "주계약사망", "종신보험"):
        return ("일반 사망", 1, "엑셀의 '%s' 금액 (사망 보장인지 확인)" % label.strip())
    # 골절
    if "골절" in n and not _has(n, "수술", "입원", "5대", "치료"):
        if _has(n, "치아제외", "치아파절제외"):
            return ("골절 진단비 (치아파절 제외)", 0, "")
        if _has(n, "치아포함", "치아파절포함"):
            return ("골절 진단비 (치아파절 포함)", 0, "")
        return ("골절 진단비 (치아파절 포함)", 1, "엑셀의 '%s' — 치아파절 포함인지 확인해 주세요" % label.strip())
    # 뇌·심장 진단
    if not _has(n, "수술", "입원", "치료", "사망", "후유", "장해", "치매", "종양"):
        if "뇌" in n:
            if "뇌혈관" in n:
                return ("뇌혈관 진단비", 0, "")
            if "뇌졸중" in n:
                return ("뇌혈관 진단비", 1, "엑셀의 '%s' 금액 (범위가 더 좁은 담보)" % label.strip())
            if "뇌출혈" in n:
                return ("뇌혈관 진단비", 2, "엑셀의 '%s' 금액 (범위가 더 좁은 담보)" % label.strip())
        if "허혈" in n:
            return ("심혈관 진단비", 1, "엑셀의 '%s' 금액 (범위가 더 좁은 담보)" % label.strip())
        if _has(n, "심혈관", "심장질환"):
            return ("심혈관 진단비", 0, "")
        if "심근경색" in n:
            return ("심혈관 진단비", 2, "엑셀의 '%s' 금액 (범위가 더 좁은 담보)" % label.strip())
    # 암 진단
    if "암" in n and not _has(n, "유사", "소액", "갑상선", "제자리", "경계성", "기타피부", "고액", "재진단", "치료", "수술",
                               "입원", "통원", "항암", "표적", "방사선", "사망", "전이", "생활비", "간병", "요양", "뇌", "심"):
        return ("암 진단비", 0, "")
    if c in ("암", "암보장") and n in ("일반", "진단", "진단비", "진단금"):
        return ("암 진단비", 0, "")
    return None


def canon(cat, label):
    n = norm(label)
    for name, ins, outs in CANON:
        if any(w in n for w in ins) and not any(w in n for w in outs):
            return name
    return None


# ---------- 표 읽기 ----------
def _grid(ws):
    R, C = min(ws.max_row, 400), min(ws.max_column, 60)
    g = [[None] * (C + 2) for _ in range(R + 2)]
    for row in ws.iter_rows(min_row=1, max_row=R, max_col=C):
        for cell in row:
            g[cell.row][cell.column] = cell.value
    return g, R, C


def _kind(v):
    n = re.sub(r"\((원|만원|월|월납|천원)\)", "", norm(v))
    for k, opts in HEAD.items():
        if n in opts:
            return k
    return None


def _unit(g, R, C, vals):
    """원 단위 엑셀이면 만원으로 바꿀 비율"""
    for r in range(1, min(R, 40) + 1):
        for c in range(1, C + 1):
            t = norm(g[r][c]) if isinstance(g[r][c], str) else ""
            if "단위" in t:
                if "만원" in t:
                    return 1.0
                if "천원" in t:
                    return 0.1
                if "원" in t:
                    return 0.0001
    nums = [v for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0]
    return 0.0001 if nums and max(nums) >= 1_000_000 else 1.0


def _title(g, R, C):
    for r in range(1, min(R, 12) + 1):
        for c in range(1, C + 1):
            t = _txt(g[r][c])
            m = re.search(r"([가-힣]{2,4})\s*(?:고객\s*|회원\s*)?님", t) if t and "님" in t else None
            if m and m.group(1) not in ("고객", "회원", "가입자"):
                return t, m.group(1)
    for r in range(1, min(R, 20) + 1):
        for c in range(1, C):
            if norm(g[r][c]) in NAME_HEAD:
                for c2 in range(c + 1, min(C, c + 4) + 1):
                    t = _txt(g[r][c2])
                    if re.fullmatch(r"[가-힣]{2,5}", t or ""):
                        return t, t
    return "", ""


def _layout_wide(g, R, C):
    """가로형: 회사명이 세로로 적힌 칸 오른쪽에 보험별 열"""
    for r in range(1, min(R, 40) + 1):
        for c in range(1, C):
            if _kind(g[r][c]) != "insurer":
                continue
            right = [cc for cc in range(c + 1, C + 1) if _txt(g[r][cc])]
            if not right or any(_kind(g[r][cc]) for cc in right):
                continue          # 오른쪽이 머리말이면 가로형이 아님 (목록형 가입 보험 표)
            rows = {"insurer": r}
            for rr in range(max(1, r - 6), min(R, r + 10) + 1):
                k = _kind(g[rr][c])
                if k and k not in rows:
                    rows[k] = rr
            return {"col": c, "rows": rows, "pcols": right}
    return None


def _read_wide(g, R, C, w, names):
    c0, rows, pcols = w["col"], w["rows"], w["pcols"]
    first = pcols[0]

    def head(k, cc):
        return _txt(g[rows[k]][cc]) if k in rows else ""

    pols = []
    for cc in pcols:
        prem = g[rows["premium"]][cc] if "premium" in rows else None
        pn = _num(prem)
        pols.append({"col": cc, "insurer": norm_insurer(head("insurer", cc), names) if names else head("insurer", cc),
                     "product": head("product", cc), "date": head("date", cc), "term": head("term", cc),
                     "premium": f"{int(pn):,}" if pn else "", "is_silson": False})
    start = max(rows.values()) + 1
    # 합계 열: 보험별 열 바로 왼쪽 열에 숫자가 있으면 그 열
    tcol = first - 1 if first - 1 > c0 and any(_num(g[r][first - 1]) is not None for r in range(start, R + 1)) else None
    lab_end = (tcol or first) - 1
    raw, cat = [], ""
    for r in range(start, R + 1):
        if _txt(g[r][c0]):
            cat = _txt(g[r][c0])
        label = ""
        for cc in range(lab_end, c0, -1):    # 가장 안쪽(오른쪽) 이름
            if _txt(g[r][cc]) and _num(g[r][cc]) is None:
                label = _txt(g[r][cc])
                break
        if not label and _txt(g[r][c0]) and any(g[r][p["col"]] not in (None, "") for p in pols):
            label = _txt(g[r][c0])
        if not label:
            continue
        per = [(p, g[r][p["col"]]) for p in pols if g[r][p["col"]] not in (None, "", 0)]
        tv = g[r][tcol] if tcol else None
        raw.append((cat, label, tv, per))
    return pols, raw


def _layout_list(g, R, C):
    """목록형: 머리 줄에 '담보명'과 '가입금액' 같은 칸이 함께 있는 표"""
    for r in range(1, min(R, 60) + 1):
        lc = next((c for c in range(1, C + 1) if norm(g[r][c]) in COV_HEAD), None)
        if not lc:
            continue
        ac = None
        for c in range(lc + 1, C + 1):
            t = norm(g[r][c])
            if t and any(w in t for w in AMT_WORDS) and not any(w in t for w in NOT_AMT):
                ac = c
                break
        if not ac:
            continue
        cc = next((c for c in range(1, C + 1) if norm(g[r][c]) in CAT_HEAD), None)
        ic = next((c for c in range(1, C + 1) if _kind(g[r][c]) == "insurer"), None)
        return {"row": r, "lc": lc, "ac": ac, "cc": cc, "ic": ic}
    return None


def _read_list(g, R, C, L, names):
    raw, cat = [], ""
    catcol = L["cc"] or (L["lc"] - 1 if L["lc"] > 1 else None)
    for r in range(L["row"] + 1, R + 1):
        if catcol and _txt(g[r][catcol]) and _num(g[r][catcol]) is None:
            cat = _txt(g[r][catcol])
        label = _txt(g[r][L["lc"]])
        if not label or norm(label) in COV_HEAD:
            continue
        v = g[r][L["ac"]]
        ins = _txt(g[r][L["ic"]]) if L["ic"] else ""
        if ins and names:
            ins = norm_insurer(ins, names)
        per = [({"insurer": ins}, v)] if ins and v not in (None, "", 0) else []
        raw.append((cat, label, v, per))
    return raw


def _policy_table(g, R, C, names):
    """목록형 가입 보험 표: 한 줄에 '회사명 | 상품명 | 가입일 | 보험료' 머리말"""
    for r in range(1, min(R, 80) + 1):
        cols = {}
        for c in range(1, C + 1):
            k = _kind(g[r][c])
            if k and k not in cols:
                cols[k] = c
        if "insurer" not in cols or len(cols) < 2:
            continue
        pols = []
        for rr in range(r + 1, R + 1):
            ins = _txt(g[rr][cols["insurer"]])
            if not ins:
                if pols:
                    break
                continue
            if _kind(ins):
                break
            pn = _num(g[rr][cols["premium"]]) if "premium" in cols else None
            pols.append({"insurer": norm_insurer(ins, names) if names else ins,
                         "product": _txt(g[rr][cols["product"]]) if "product" in cols else "",
                         "date": _txt(g[rr][cols["date"]]) if "date" in cols else "",
                         "term": _txt(g[rr][cols["term"]]) if "term" in cols else "",
                         "premium": f"{int(pn):,}" if pn else "", "is_silson": False})
        if pols:
            return pols
    return []


def _read_loose(g, R, C):
    """머리말이 없는 표: 담보 이름 옆에 숫자가 있는 줄"""
    raw = []
    for r in range(1, R + 1):
        for c in range(1, C):
            t = _txt(g[r][c])
            if not t or _num(t) is not None or len(t) > 40:
                continue
            v = next((g[r][cc] for cc in range(c + 1, min(C, c + 3) + 1) if _num(g[r][cc]) is not None), None)
            if v is None:
                continue
            if norm(t) in ("합계", "총계", "계", "소계", "보험료", "월보험료") or _kind(t):
                break
            raw.append(("", t, v, []))
            break
    return raw


def _known(raw):
    return sum(1 for cat, lab, *_ in raw if classify(cat, lab) or canon(cat, lab))


def _open(data):
    """.xlsx/.xlsm 은 바로, 예전 .xls 는 같은 모양으로 옮겨서 읽음"""
    if data[:4] == b"\xd0\xcf\x11\xe0":
        import xlrd
        book = xlrd.open_workbook(file_contents=data)
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        for sh in book.sheets()[:6]:
            ws = wb.create_sheet(sh.name[:30] or "Sheet")
            for r in range(min(sh.nrows, 400)):
                for c in range(min(sh.ncols, 60)):
                    v = sh.cell_value(r, c)
                    if v not in ("", None):
                        ws.cell(r + 1, c + 1, v)
        return wb
    return openpyxl.load_workbook(io.BytesIO(data), data_only=True)


def parse(data, names=(), learned=None):
    learned = learned or {}
    wb = _open(data)
    best = None
    for ws in wb.worksheets[:6]:
        g, R, C = _grid(ws)
        title, name = _title(g, R, C)
        cands = []
        w = _layout_wide(g, R, C)
        if w:
            pols, raw = _read_wide(g, R, C, w, names)
            cands.append(("wide", pols, raw))
        L = _layout_list(g, R, C)
        if L:
            cands.append(("list", _policy_table(g, R, C, names), _read_list(g, R, C, L, names)))
        cands.append(("loose", _policy_table(g, R, C, names), _read_loose(g, R, C)))
        for kind, pols, raw in cands:
            k = _known(raw)
            score = k + (100 if kind != "loose" and k >= 2 else 0)   # 표 머리말이 있는 쪽을 먼저 믿음
            if raw and (best is None or score > best[0]):
                best = (score, kind, pols, raw, g, R, C, title, name)
    if not best or best[0] < 1:
        raise ValueError("엑셀에서 보장 표를 찾지 못했어요. 담보 이름과 금액이 같은 줄에 있는 표인지 확인해 주세요.")
    _, kind, policies, raw, g, R, C, title, name = best

    vals = [tv for _, _, tv, _ in raw] + [v for *_, per in raw for _, v in per]
    factor = _unit(g, R, C, vals)

    # 줄 정리 + 같은 담보(분류+이름)는 합치기 (목록형에서 보험사마다 한 줄씩 있는 경우)
    lines, seen = [], {}
    for cat, label, tv, per in raw:
        t = _num(tv, factor)
        per2 = [(p, v) for p, v in per]
        if t is None and per2:
            ns = [_num(v, factor) for _, v in per2]
            t = sum(x for x in ns if x is not None) if any(x is not None for x in ns) else None
        key = norm(cat) + "|" + norm(label)
        if key in seen:
            ln = seen[key]
            ln["total"] = (ln["total"] or 0) + (t or 0) if (t is not None or ln["total"] is not None) else None
            ln["per"] += per2
            continue
        ln = {"cat": cat, "label": label, "total": t, "raw": _txt(tv), "per": per2, "factor": factor, "guess": kind == "loose"}
        seen[key] = ln
        lines.append(ln)

    def amt_txt(v):
        n = _num(v, factor)
        return (str(int(n)) if n == int(n) else str(round(n, 1))) if n is not None else _txt(v)

    def parts_of(ln):
        return [{"insurer": p["insurer"], "amount": amt_txt(v)} for p, v in ln["per"]] if ln else []

    def main_insurer(ln):
        nums = [(p, _num(v, factor) or 0) for p, v in ln["per"]]
        return max(nums, key=lambda x: x[1])[0]["insurer"] if nums else ""

    # 줄마다 앱 항목 정하기 (기억해 둔 연결 먼저)
    for ln in lines:
        lk = learn_key(ln["cat"], ln["label"])
        ln["key"] = lk
        ln["learned"] = lk in learned
        tgt = learned.get(lk)
        if tgt == SKIP:
            ln["map"] = (SKIP, -1, "")
        elif tgt == EXTRA:
            ln["map"] = None
        elif tgt in ITEM_NAMES:
            ln["map"] = (tgt, -1, "")
        else:
            ln["map"] = classify(ln["cat"], ln["label"])

    NO = ("", "0", "-", "x", "×", "미가입", "없음", "무", "n", "no")

    def joined(ln):   # 금액이 있거나 '가입'·'O' 같은 표시가 있으면 가입
        if (ln["total"] or 0) > 0:
            return True
        return any(norm(v) not in NO and _num(v) is None for _, v in ln["per"]) or (norm(ln["raw"]) not in NO and _num(ln["raw"]) is None)

    used, items = set(), []
    for grp, item in ITEMS:
        cand = [ln for ln in lines if ln["map"] and ln["map"][0] == item]
        for ln in cand:
            used.add(id(ln))
        pos = [ln for ln in cand if (ln["total"] or 0) > 0]
        if item == "실손의료비":
            pos = [ln for ln in cand if joined(ln)]
            sil_pol = None
            sil_ins = {p["insurer"] for ln in pos for p, _ in ln["per"]}
            named = [p for p in policies if re.search(r"실손|실비|의료비", p.get("product", ""))]
            sil_pol = next((p for p in named if p["insurer"] in sil_ins), None) or (named[0] if named else None)
            if not sil_pol:
                for ln in pos:
                    for p, v in ln["per"]:
                        if p in policies:
                            sil_pol = sil_pol or p
            if sil_pol:
                sil_pol["is_silson"] = True
            if pos and not sil_pol:
                ins = main_insurer(pos[0])
                sil_pol = next((p for p in policies if p["insurer"] == ins), None) or {"insurer": ins, "date": ""}
            items.append({"grp": grp, "item": item, "amount": "가입" if (pos or sil_pol) else "",
                          "insurer": (sil_pol or {}).get("insurer", ""), "uncertain": False, "note": "",
                          "src": ", ".join(ln["label"] for ln in pos[:3]), "_sil": sil_pol})
            continue
        if item == "운전자 보험":
            drv = [ln for ln in lines if "운전자" in ln["cat"] or canon(ln["cat"], ln["label"]) in DRIVER or (ln["map"] or ("",))[0] == item]
            drv = [ln for ln in drv if joined(ln)]
            top = max(drv, key=lambda ln: ln["total"] or 0) if drv else None
            items.append({"grp": grp, "item": item, "amount": "가입" if top else "", "insurer": main_insurer(top) if top else "",
                          "uncertain": False, "note": "", "src": top["label"] if top else ""})
            continue
        chosen, note, total, parts = None, "", 0, []
        if pos:
            if item == "종수술비 (1~5종 최대)":
                chosen = max(pos, key=lambda ln: ln["total"])
                diff = sorted({int(ln["total"]) for ln in pos})
                if len(pos) > 1 and len(diff) > 1:
                    if len(pos) == 2 and all(_has(norm(x["label"]), "상해", "질병") for x in pos):
                        a = next(x for x in pos if "상해" in norm(x["label"]))
                        b = next(x for x in pos if "질병" in norm(x["label"]))
                        note = f"상해 {int(a['total'])}만 / 질병 {int(b['total'])}만 중 큰 금액"
                    else:
                        note = " / ".join(f"{x['label']} {int(x['total'])}만" for x in pos) + " 중 큰 금액"
                total, parts = chosen["total"], parts_of(chosen)
            else:
                tier = min(ln["map"][1] for ln in pos)
                top = [ln for ln in pos if ln["map"][1] == tier]
                ins_set = [main_insurer(ln) for ln in top]
                if kind == "list" and len(top) > 1 and all(ins_set) and len(set(ins_set)) == len(ins_set):
                    total = sum(ln["total"] for ln in top)          # 보험사마다 한 줄씩 → 더함
                    parts = [x for ln in top for x in parts_of(ln)]
                    chosen = max(top, key=lambda ln: ln["total"])
                else:
                    chosen = max(top, key=lambda ln: ln["total"])
                    total, parts = chosen["total"], parts_of(chosen)
                if tier > 0:
                    note = chosen["map"][2]
        amt = (str(int(total)) if total == int(total) else str(round(total, 1))) if chosen else ""
        ins = ""
        if chosen:
            byins = {}
            for x in parts:
                byins[x["insurer"]] = byins.get(x["insurer"], 0) + (_num(x["amount"]) or 0)
            ins = max(byins, key=byins.get) if byins else main_insurer(chosen)
        items.append({"grp": grp, "item": item, "amount": amt, "parts": parts, "insurer": ins,
                      "uncertain": bool(note), "note": note, "src": chosen["label"] if chosen else ""})

    sil_pol = next((it.pop("_sil") for it in items if "_sil" in it), None)
    for it in items:
        it.pop("_sil", None)

    # 앱 항목에 없는 나머지 담보 (금액이 있는 것만) → '기타 보장' 후보
    extras, by_name = [], {}
    for ln in lines:
        if id(ln) in used:
            continue
        val = ln["total"] or 0
        txt = (str(int(val)) if val == int(val) else str(round(val, 1))) if val else ""
        if not val:
            first = ln["per"][0][1] if ln["per"] else ln["raw"]
            txt = _txt(first) if first not in (None, "") and _num(first) is None else ""
        if not val and not txt:
            continue
        nm = canon(ln["cat"], ln["label"])
        if not nm:
            cat, lab = ln["cat"], ln["label"]
            nm = lab if not cat or cat in ("비고",) or cat in lab else f"{cat} {lab}".strip()
        e = {"item": nm, "amount": txt, "parts": parts_of(ln) if val else [],
             "insurer": main_insurer(ln) if val else (ln["per"][0][0]["insurer"] if ln["per"] else ""),
             "label": ln["label"], "cat": ln["cat"], "key": ln["key"], "learned": ln["learned"], "total": val,
             "guess": ln["guess"] and not classify(ln["cat"], ln["label"]) and not canon(ln["cat"], ln["label"])}
        if nm in by_name:          # 같은 이름이 또 나오면 큰 금액만
            if val > (by_name[nm]["total"] or 0):
                extras[extras.index(by_name[nm])] = e
                by_name[nm] = e
            continue
        by_name[nm] = e
        extras.append(e)

    silson_date = (sil_pol or {}).get("date", "") if sil_pol else ""
    for p in policies:
        p.pop("col", None)
    known = sum(1 for it in items if it["amount"])
    return {"title": title, "name": name, "birth_found": find_birth(g, R, C, title), "policies": policies, "items": items, "extras": extras,
            "silson_date": silson_date, "silson_gen": db.gen_from_date(silson_date),
            "layout": kind, "won": factor != 1.0, "known": known}


def guess_birth(title, today=None):
    """제목의 '30세(상령일 04.01)'로 생년월일 추정 → (YYYYMMDD, 확실한지, 이유) 또는 None
    - 상령일 = 생일 + 6개월 → 생일 월·일은 상령일에서 6개월 전
    - 보험나이가 엑셀과 같아지는 해를 오늘 날짜 기준으로 찾음
    - 말일 생일(8/29~31, 3/31 등)은 상령일이 같아서 날짜가 하루이틀 다를 수 있음"""
    import datetime as _dt
    from app import report
    t = title or ""
    m_age = re.search(r"(\d{1,3})\s*세", t)
    m_sr = re.search(r"상령일?\s*[:：]?\s*(\d{1,2})\s*[./월-]\s*(\d{1,2})", t)
    if not (m_age and m_sr):
        return None
    age, sm, sd = int(m_age.group(1)), int(m_sr.group(1)), int(m_sr.group(2))
    if not (0 <= age <= 120 and 1 <= sm <= 12 and 1 <= sd <= 31):
        return None
    today = today or report.today_kst()
    found = []
    for y in range(today.year - age - 2, today.year - age + 2):
        for dm in range(1, 13):
            for dd in range(1, 32):
                try:
                    bd = _dt.date(y, dm, dd)
                except ValueError:
                    continue
                s = report._add_months(bd, 6)
                if (s.month, s.day) != (sm, sd) and not (sm == 2 and sd == 29 and (s.month, s.day) == (2, 28)):
                    continue
                if bd <= today and report.ins_age(bd.strftime("%Y%m%d"), today) == age:
                    found.append(bd)
    if not found:
        return None
    pick = max(found)                       # 말일이면 가장 늦은 날(보통 그 달 말일)
    same_day = len({(b.month, b.day) for b in found}) == 1
    years = {b.year for b in found}
    why = "" if same_day and len(years) == 1 else "말일 무렵 생일이라 날짜가 하루이틀 다를 수 있어요"
    return pick.strftime("%Y%m%d"), not why, why


BIRTH_HEAD = ("생년월일", "생일", "주민등록번호", "주민번호", "주민등록", "출생")


def _birth_in(t, bare6=False, rrn_only=False):
    """글자에서 생년월일 찾기 → YYYYMMDD 또는 ''. 주민번호(앞6-뒤1), 1985.03.14, 1985년 3월 14일, (bare6이면) 850314"""
    import datetime as _dt
    t = t or ""
    cands = []
    for m in re.finditer(r"(?<!\d)(\d{2})(\d{2})(\d{2})\s*-\s*([1-8])", t):          # 주민번호
        cent = "19" if m.group(4) in "1256" else "20"
        cands.append(cent + m.group(1) + m.group(2) + m.group(3))
    for m in ([] if rrn_only else re.finditer(r"(?<!\d)((?:19|20)\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})(?!\d)", t)):
        cands.append(f"{m.group(1)}{int(m.group(2)):02d}{int(m.group(3)):02d}")
    if bare6:
        for m in re.finditer(r"(?<!\d)((?:19|20)\d{6}|\d{6})(?!\d)", t):
            d = m.group(1)
            if len(d) == 6:
                yy = int(d[:2]); now = _dt.date.today().year % 100
                d = ("20" if yy <= now else "19") + d
            cands.append(d)
    today = _dt.date.today()
    for b in cands:
        try:
            bd = _dt.date(int(b[:4]), int(b[4:6]), int(b[6:]))
        except ValueError:
            continue
        if _dt.date(1900, 1, 1) <= bd <= today:
            return b
    return ""


def find_birth(g, R, C, title=""):
    """엑셀에 적힌 생년월일·주민번호 앞자리 찾기 (이름 줄, 또는 '생년월일·주민번호' 칸 옆·아래)"""
    b = _birth_in(title, rrn_only=True)        # 이름 줄의 날짜는 '작성일·기준일'일 수 있어서 주민번호 모양만
    if b:
        return b
    for r in range(1, min(R, 30) + 1):
        for c in range(1, C + 1):
            t = _txt(g[r][c])
            if not t or not any(h in t.replace(" ", "") for h in BIRTH_HEAD):
                continue
            b = _birth_in(t, bare6=True)          # 같은 칸에 '생년월일: 850314'
            if b:
                return b
            for rr, cc in [(r, c + k) for k in (1, 2, 3)] + [(r + 1, c)]:
                if rr <= R and cc <= C:
                    b = _birth_in(_txt(g[rr][cc]), bare6=True)
                    if b:
                        return b
    return ""
