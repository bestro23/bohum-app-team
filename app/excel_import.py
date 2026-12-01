"""보장분석 엑셀(회사명/상품명/가입시기/보험료 + 담보별 금액표) 읽기.

엑셀 모양 (예시 '김태우님 30세 BEFORE'):
- B열: 큰 분류(사망, 암, 뇌, 심장, 수술비 ...) — 병합 셀이라 아래 줄은 비어 있음
- C~E열: 담보 이름 (하위 담보는 D, E열로 들여쓰기)
- 합계 열(F) 다음부터 보험별 열(G~), 위쪽에 회사명·상품명·가입시기·보험료 줄
- 금액 단위: 만원
"""
import io, re
import openpyxl

from . import db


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


def _num(v):
    if isinstance(v, (int, float)):
        return float(v)
    return None


def _txt(v):
    return re.sub(r"\s+", " ", str(v)).strip() if v not in (None, "") else ""


# 앱 항목 ← (분류, 담보 이름 후보 순서). 앞 후보가 0이면 다음 후보를 쓰고 '확인 필요' 표시
MAP = [
    ("진단비", "암 진단비", [("암", "일반암")]),
    ("진단비", "뇌혈관 진단비", [("뇌", "뇌혈관"), ("뇌", "뇌졸중"), ("뇌", "뇌출혈")]),
    ("진단비", "심혈관 진단비", [("심장", "심혈관"), ("심장", "허혈성"), ("심장", "급성심근경색")]),
    ("진단비", "골절 진단비 (치아파절 포함)", [("상해", "골절(치아포함)")]),
    ("진단비", "골절 진단비 (치아파절 제외)", [("상해", "골절(치아제외)")]),
    ("치료비 (매년 보장)", "암 치료비", [("암", "주요 치료비")]),
    ("치료비 (매년 보장)", "뇌혈관 치료비", [("뇌", "주요 치료비")]),
    ("치료비 (매년 보장)", "심혈관 치료비", [("심장", "주요 치료비")]),
    ("수술비", "상해수술비", [("수술비", "상해수술")]),
    ("수술비", "질병수술비", [("수술비", "질병수술")]),
]


def parse(data, names=()):
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    ws = wb.worksheets[0]
    title = ""
    rows = {}  # 머리 줄 라벨 → 줄 번호
    for r in range(1, min(ws.max_row, 15) + 1):
        b = _txt(ws.cell(r, 2).value)
        if "님" in b and not title:
            title = b
        if b in ("회사명", "상품명", "가입시기", "납기/만기", "보험료"):
            rows[b] = r
    if "회사명" not in rows:
        raise ValueError("엑셀에서 '회사명' 줄을 찾지 못했어요. 보장분석 엑셀 양식이 맞는지 확인해 주세요.")
    hr = rows["회사명"]
    pcols = [c for c in range(3, ws.max_column + 1) if _txt(ws.cell(hr, c).value)]
    total_col = pcols[0] - 1

    def head(label, c):
        return _txt(ws.cell(rows[label], c).value) if label in rows else ""

    policies = []
    for c in pcols:
        prem = ws.cell(rows["보험료"], c).value if "보험료" in rows else None
        policies.append({"col": c, "insurer": norm_insurer(head("회사명", c), names) if names else head("회사명", c), "product": head("상품명", c),
                         "date": head("가입시기", c), "term": head("납기/만기", c),
                         "premium": f"{int(prem):,}" if _num(prem) else "", "is_silson": False})

    # 담보 줄 읽기
    start = max(rows.values()) + 1
    cat, lines = "", []
    for r in range(start, ws.max_row + 1):
        b = _txt(ws.cell(r, 2).value)
        if b:
            cat = b
        label = ""
        for c in (5, 4, 3):  # 가장 안쪽(오른쪽) 이름을 씀
            if _txt(ws.cell(r, c).value):
                label = _txt(ws.cell(r, c).value)
                break
        if not label:
            continue
        tv = ws.cell(r, total_col).value
        per = []
        for p in policies:
            v = ws.cell(r, p["col"]).value
            if v not in (None, "", 0):
                per.append((p, v))
        lines.append({"cat": cat, "label": label, "total": _num(tv), "raw": _txt(tv), "per": per})

    def find(cat_, label_):
        for ln in lines:
            if ln["cat"] == cat_ and ln["label"].replace(" ", "") == label_.replace(" ", ""):
                return ln
        return None

    def parts_of(ln):
        if not ln:
            return []
        out = []
        for p, v in ln["per"]:
            n = _num(v)
            out.append({"insurer": p["insurer"], "amount": str(int(n)) if n is not None else _txt(v)})
        return out

    def main_insurer(ln):
        nums = [(p, _num(v) or 0) for p, v in ln["per"]]
        return max(nums, key=lambda x: x[1])[0]["insurer"] if nums else ""

    used, items = set(), []
    for grp, item, cands in MAP:
        chosen, note = None, ""
        for i, (cg, lb) in enumerate(cands):
            ln = find(cg, lb)
            if ln is not None:
                used.add(id(ln))
                if (ln["total"] or 0) > 0 and chosen is None:
                    chosen = ln
                    if i > 0:
                        note = f"엑셀의 '{lb}' 금액 (범위가 더 좁은 담보)"
        amt = int(chosen["total"]) if chosen else 0
        items.append({"grp": grp, "item": item, "amount": str(amt) if amt else "", "parts": parts_of(chosen),
                      "insurer": main_insurer(chosen) if chosen else "", "uncertain": bool(note), "note": note})

    # 종수술비: 상해·질병 종수술 중 큰 금액
    a, b_ = find("수술비", "상해종수술(최대)"), find("수술비", "질병종수술(최대)")
    for ln in (a, b_):
        if ln is not None:
            used.add(id(ln))
    best = max([x for x in (a, b_) if x and (x["total"] or 0) > 0], key=lambda x: x["total"], default=None)
    note = ""
    if a and b_ and (a["total"] or 0) and (b_["total"] or 0) and a["total"] != b_["total"]:
        note = f"상해 {int(a['total'])}만 / 질병 {int(b_['total'])}만 중 큰 금액"
    items.append({"grp": "수술비", "item": "종수술비 (1~5종 최대)", "amount": str(int(best["total"])) if best else "",
                  "parts": parts_of(best),
                  "insurer": main_insurer(best) if best else "", "uncertain": bool(note), "note": note})

    # 실손: 입원·통원 한도가 있으면 '가입', 그 보험을 실손 보험으로 표시
    sil = [ln for ln in lines if ln["cat"] == "실손의료비"]
    for ln in sil:
        used.add(id(ln))
    sil_pol = None
    if any((ln["total"] or 0) > 0 for ln in sil):
        for ln in sil:
            for p, v in ln["per"]:
                p["is_silson"] = True
                sil_pol = sil_pol or p
    items.append({"grp": "기본 보장", "item": "실손의료비", "amount": "가입" if sil_pol else "",
                  "insurer": sil_pol["insurer"] if sil_pol else "", "uncertain": False, "note": ""})

    ln = find("사망", "일반사망")
    if ln is not None:
        used.add(id(ln))
    items.append({"grp": "기본 보장", "item": "일반 사망", "amount": str(int(ln["total"])) if ln and ln["total"] else "",
                  "parts": parts_of(ln) if ln and ln["total"] else [],
                  "insurer": main_insurer(ln) if ln and ln["total"] else "", "uncertain": False, "note": ""})

    drv = [l for l in lines if l["cat"] == "운전자"]  # 운전자 담보는 상세보기(교통사고)에 쓰이도록 기타 보장 후보로도 남김
    has_drv = any((l["total"] or 0) > 0 for l in drv)
    items.append({"grp": "기본 보장", "item": "운전자 보험", "amount": "가입" if has_drv else "",
                  "insurer": main_insurer(max(drv, key=lambda l: l["total"] or 0)) if has_drv else "",
                  "uncertain": False, "note": ""})

    # 앱 항목에 없는 나머지 담보 (금액이 있는 것만) → 원하면 '기타 보장'으로 추가
    extras = []
    for l in lines:
        if id(l) in used:
            continue
        val = int(l["total"]) if l["total"] else 0
        txt = str(val) if val else (l["per"][0][1] if l["per"] and not _num(l["per"][0][1]) else "")
        if not val and not txt:
            continue
        name = l["label"] if l["cat"] in ("비고",) or l["cat"] in l["label"] else f"{l['cat']} {l['label']}".strip()
        extras.append({"item": name, "amount": str(txt), "parts": parts_of(l) if val else [],
                       "insurer": main_insurer(l) if val else (l["per"][0][0]["insurer"] if l["per"] else "")})

    m = re.match(r"\s*([^\s]+?)님", title)
    silson_date = sil_pol["date"] if sil_pol else ""
    return {"title": title, "name": m.group(1) if m else "", "policies": policies, "items": items, "extras": extras,
            "silson_date": silson_date, "silson_gen": db.gen_from_date(silson_date)}
