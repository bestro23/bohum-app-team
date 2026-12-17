"""실손 예상 청구금액 계산 (세대별 대략 규칙).
정확한 금액은 약관·가입시기·보험사 심사에 따라 달라지므로 화면과 메일에 항상 '예상'으로 표시한다.

통원 1회 한도 (원): (병원비 한도, 약제비 한도). 4·5세대는 급여·비급여 각각 20만원이고 약제비는 급여에 합산.
"""

OUT_LIMITS = {
    "1세대": (250000, 50000),
    "2세대": (250000, 50000),
    "3세대": (250000, 50000),
    "4세대": (200000, None),
    "5세대": (200000, None),
}


def _deduct(level):
    """통원 최소공제: 의원 1만원, 병원 1만5천원, 종합·상급종합 2만원"""
    return {"의원": 10000, "병원": 15000}.get(level, 20000)


def _cap(v, cap):
    return min(max(int(v), 0), cap) if cap else max(int(v), 0)


def estimate(gen, visit, level, covered, noncovered, pharmacy=0):
    """gen: '1세대'~'5세대', visit: '통원'/'입원', level: 의원/병원/종합병원
    covered: 병원 급여 본인부담금, noncovered: 병원 비급여, pharmacy: 약국 약제비 (원)
    반환: (예상금액, [(이름, 금액, 설명)])"""
    cov, non, ph = int(covered or 0), int(noncovered or 0), int(pharmacy or 0)
    gen = gen if gen in OUT_LIMITS else "4세대"
    lines = []
    if visit == "입원":
        cov += ph
        if gen in ("4세대", "5세대"):
            lines.append(("급여 병원비", cov - round(cov * 0.2), f"{cov:,}원에서 본인부담 20% 제외"))
            r = 0.3 if gen == "4세대" else 0.5
            lines.append(("비급여 병원비", non - round(non * r), f"{non:,}원에서 본인부담 {int(r * 100)}% 제외"))
        elif gen == "3세대":
            lines += [("급여 병원비", cov - round(cov * 0.1), f"{cov:,}원에서 본인부담 10% 제외"),
                      ("비급여 병원비", non - round(non * 0.2), f"{non:,}원에서 본인부담 20% 제외")]
        elif gen == "2세대":
            tot = cov + non
            lines.append(("병원비", tot - round(tot * 0.1), f"{tot:,}원에서 본인부담 10% 제외"))
        else:
            tot = cov + non
            lines.append(("병원비", tot, "입원 의료비 전액 보상 (보험사별 차이 있음)"))
        return sum(v for _, v, _ in lines), lines

    hosp_cap, ph_cap = OUT_LIMITS[gen]
    d = _deduct(level)
    if gen in ("4세대", "5세대"):
        # 약제비는 급여에 합산, 급여·비급여 각각 통원 1회 20만원 한도
        g = cov + ph
        gd = max(round(g * 0.2), d)
        a = _cap(g - gd, hosp_cap)
        note = f"{g:,}원에서 본인부담 {gd:,}원 제외 (20%와 {d:,}원 중 큰 금액)"
        if g - gd > hosp_cap:
            note += f", 1회 한도 {hosp_cap // 10000}만원"
        lines.append(("급여 (병원비+약제비)" if ph else "급여 병원비", a, note))
        if non:
            r, mn = (0.3, 30000) if gen == "4세대" else (0.5, 50000)
            nd = max(round(non * r), mn)
            b = _cap(non - nd, hosp_cap)
            note = f"{non:,}원에서 본인부담 {nd:,}원 제외 ({int(r * 100)}%와 {mn // 10000}만원 중 큰 금액)"
            if non - nd > hosp_cap:
                note += f", 1회 한도 {hosp_cap // 10000}만원"
            lines.append(("비급여 병원비", b, note))
    else:
        tot = cov + non
        if gen == "3세대":
            hd = max(round(tot * 0.2), d)
            why = f"본인부담 {hd:,}원 제외 (20%와 {d:,}원 중 큰 금액)"
        elif gen == "2세대":
            hd = d
            why = f"공제금액 {hd:,}원 제외"
        else:
            hd = 5000
            why = "공제금액 5,000원 제외"
        a = _cap(tot - hd, hosp_cap)
        note = f"{tot:,}원에서 {why}"
        if tot - hd > hosp_cap:
            note += f", 통원 1회 한도 {hosp_cap // 10000}만원 적용"
        lines.append(("병원비", a, note))
        if ph:
            pd = max(round(ph * 0.2), 8000) if gen == "3세대" else 8000
            b = _cap(ph - pd, ph_cap)
            note = f"{ph:,}원에서 공제 {pd:,}원 제외"
            if ph - pd > ph_cap:
                note += f", 1회 한도 {ph_cap // 10000}만원 적용"
            lines.append(("약제비", b, note))
    return sum(v for _, v, _ in lines), lines
