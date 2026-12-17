"""보장리포트 판정, 상황별 상세 계산, 금액 표기"""
import re


def to_num(v):
    """'3000', '3,000', '3000만' → 3000 (만원). 숫자가 없으면 None"""
    if v is None:
        return None
    s = re.sub(r"[^0-9.]", "", str(v)).strip(".")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:          # '1.000.000' 처럼 점이 여러 개 → 점 빼고 읽기
        return float(s.replace(".", "")) if s.replace(".", "") else None


def won(man):
    """만원 단위 숫자 → '3,000만원', '1억원', '1억 5,000만원'"""
    if man is None:
        return "-"
    man = int(round(man))
    if man >= 10000:
        eok, rest = divmod(man, 10000)
        return f"{eok}억원" if rest == 0 else f"{eok}억 {rest:,}만원"
    return f"{man:,}만원"


def show(v):
    n = to_num(v)
    if n is None:
        return str(v or "").strip() or "-"
    return won(n)


def judge(amount, recommended):
    a = str(amount if amount is not None else "").strip()
    if not a or to_num(a) == 0:
        return "없음"
    if "가입" in a or to_num(a) is None:
        return "충분"
    r = to_num(recommended)
    if r is None:
        return "충분"
    return "충분" if to_num(a) >= r else "부족"


EXTRA_GRP = "기타 보장"


def _key(name):
    return "".join(ch for ch in (name or "") if ch.isalnum())


def build_report(coverages):
    """판정 표(기타 보장 제외)와 개수, 기타 보장 목록"""
    groups, counts, extras = [], {"충분": 0, "부족": 0, "없음": 0}, []
    for c in coverages:
        parts = c.get("parts") or []
        split = ", ".join(f"{p['insurer']} {show(p['amount'])}" for p in parts) if len(parts) > 1 else ""
        if c["grp"] == EXTRA_GRP:
            extras.append(dict(c, amount_txt=show(c["amount"]), split=split))
            continue
        j = judge(c["amount"], c["recommended"])
        counts[j] += 1
        row = dict(c, verdict=j, amount_txt=show(c["amount"]) if j != "없음" else "-", rec_txt=show(c["recommended"]), split=split)
        if not groups or groups[-1]["name"] != c["grp"]:
            groups.append({"name": c["grp"], "rows": []})
        groups[-1]["rows"].append(row)
    return groups, counts, extras


def scenarios(coverages, rules, silson_insurer):
    by = {_key(c["item"]): c for c in coverages}
    cats = []
    for s in rules:
        rows, total, vals = [], 0, []
        for r in s["rows"]:
            label, keys, add = r[0], r[1], r[2]
            mult = r[3] if len(r) > 3 else 1
            found = [by[_key(k)] for k in keys if _key(k) in by]
            nums = [to_num(c["amount"]) for c in found]
            num = sum(n for n in nums if n) if any(nums) else None
            ins = ", ".join(dict.fromkeys((p["insurer"] for c in found for p in (c.get("parts") or [])) if any(c.get("parts") for c in found)
                                          else (c.get("insurer") for c in found if c.get("insurer"))))
            if num:
                v = num * mult
                rows.append({"name": label, "insurer": ins, "value": won(v), "missing": False, "extra": not add})
                vals.append(v)
                if add:
                    total += v
            elif found and any(str(c["amount"] or "").strip() for c in found):
                txt = " · ".join(show(c["amount"]) for c in found if str(c["amount"] or "").strip())
                rows.append({"name": label, "insurer": ins, "value": txt, "missing": False, "extra": not add})
            else:
                rows.append({"name": label, "insurer": "미가입", "value": "없음", "missing": True, "extra": not add})
        if s.get("silson") and silson_insurer:
            rows.append({"name": "실손의료비", "insurer": silson_insurer, "value": "낸 병원비 기준", "missing": False, "extra": False})
        mode, pre = s.get("headline", "sum"), (s.get("prefix", "약") + " ")
        if mode == "text":
            head = s.get("text", "")
        elif mode == "max":
            head = (pre + won(max(vals))) if vals else "보장 없음"
        else:
            head = (pre + won(total)) if total else "보장 없음"
        sub = "+ 병원비는 실손으로 별도" if (s.get("silson") and silson_insurer) else ""
        item = {"title": s["title"], "total": head, "sub": sub, "rows": rows, "note": s.get("note", ""),
                "missing": any(r["missing"] for r in rows), "none": head == "보장 없음"}
        if not cats or cats[-1]["name"] != s.get("cat", ""):
            cats.append({"name": s.get("cat", ""), "items": []})
        cats[-1]["items"].append(item)
    return cats


def pay_end(policy, birth=""):
    """가입일·납기 → 납입이 끝나는 (연, 월). 알 수 없거나 갱신형이면 None"""
    term = (policy.get("term") or "").strip()
    d = "".join(ch for ch in (policy.get("join_date") or "") if ch.isdigit())
    if not term or "갱신" in term:
        return None
    m = re.search(r"(\d+)\s*년\s*납", term)
    if m and len(d) >= 6:
        return (int(d[:4]) + int(m.group(1)), int(d[4:6]))
    m2 = re.search(r"(\d+)\s*세\s*납", term)
    b = "".join(ch for ch in (birth or "") if ch.isdigit())
    if m2 and len(b) >= 6:
        return (int(b[:4]) + int(m2.group(1)), int(b[4:6]))
    return None


def pay_info(policy, birth="", today=None):
    """가입일·납기 → '2041.04까지 납입 · 15년 남음' / '납입 완료' / 납기 문구 그대로"""
    import datetime as _dt
    today = today or today_kst()
    term = (policy.get("term") or "").strip()
    if not term:
        return ""
    end = pay_end(policy, birth)
    if not end:
        return term
    left = (end[0] - today.year) * 12 + (end[1] - today.month)
    if left <= 0:
        return "납입 완료"
    yrs, mos = divmod(left, 12)
    rest = (f"{yrs}년 " if yrs else "") + (f"{mos}개월" if mos else "")
    return f"{end[0]}.{end[1]:02d}까지 납입 · {rest.strip()} 남음"


def _add_months(d, n):
    import datetime as _dt, calendar
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    return _dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def ins_age(birth, today=None):
    """보험나이: 만 나이에서 6개월이 지나면 한 살 올림"""
    import datetime as _dt
    today = today or today_kst()
    b = "".join(ch for ch in (birth or "") if ch.isdigit())
    if len(b) != 8:
        return None
    bd = _dt.date(int(b[:4]), int(b[4:6]), int(b[6:]))
    age = today.year - bd.year - ((today.month, today.day) < (bd.month, bd.day))
    last_bday = _add_months(bd, 12 * age)
    return age + (1 if today >= _add_months(last_bday, 6) else 0)


def next_sangryeong(birth, today=None):
    """다음 상령일(보험나이가 바뀌는 날)과 그때 나이. (날짜, 지금 나이, 바뀔 나이)"""
    import datetime as _dt
    today = today or today_kst()
    b = "".join(ch for ch in (birth or "") if ch.isdigit())
    if len(b) != 8:
        return None
    bd = _dt.date(int(b[:4]), int(b[4:6]), int(b[6:]))
    for k in range(today.year - bd.year - 1, today.year - bd.year + 2):
        d = _add_months(bd, 12 * k + 6)
        if d > today:
            return d, ins_age(birth, today), ins_age(birth, d)
    return None


def today_kst():
    """서버 시계가 한국 시간이 아니어도 한국 날짜로 (자정~오전 9시에 하루 어긋나지 않게)"""
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime.now(ZoneInfo("Asia/Seoul")).date()


# ---------- 면책·감액 ----------
_HEALTH = re.compile(r"건강|암|종합|어린이|자녀|태아|뇌|심장|심혈|ci|3대|간편|유병|통합|보장|질병|케어", re.I)
_NOT = re.compile(r"실손|실비|의료비|운전자|자동차|화재보험|주택|연금|저축|여행|펫|반려|배상|강아지|고양이|puppy|cat&", re.I)
_LIFE = re.compile(r"종신|정기보험|정기특약|변액|유니버셜|간병|상해보험|상해플랜")
_HEALTH_STRONG = re.compile(r"건강|암|종합|어린이|자녀|태아|뇌|심장|ci|3대|간편|유병|질병", re.I)
_DENTAL = re.compile(r"치아|덴탈|dental|덴티|임플란트", re.I)
_MJ_ITEMS = (("암 진단비", "암"), ("뇌혈관 진단비", "뇌"), ("심혈관 진단비", "심장"))


def wait_auto(policy, coverages):
    """상품을 보고 정하는 기본값: 모든 상품 12개월 50% 감액 (실손·운전자·펫·자동차·여행·화재·연금·저축 제외),
    건강보험(암·뇌·심장 진단비가 있는 보험)은 여기에 그 진단비 면책 90일. 관리자가 보험마다 고치거나 표시를 끌 수 있음."""
    prod = policy.get("product") or ""
    if policy.get("is_silson") or re.search(r"실손|실비", prod):
        return {"kind": "none", "mj": 0, "gm": 0, "gr": 50, "what": ""}
    if _DENTAL.search(prod):
        return {"kind": "dental", "mj": 0, "gm": 12, "gr": 50, "what": "치아 치료"}
    if _NOT.search(prod):    # 운전자·자동차·펫·여행·화재·연금·저축 등은 면책·감액 없음
        return {"kind": "none", "mj": 0, "gm": 0, "gr": 50, "what": ""}
    ins = policy.get("insurer")
    has = [short for item, short in _MJ_ITEMS
           if any(c["item"] == item and (to_num(c.get("amount")) or 0) > 0 and
                  (c.get("insurer") == ins or any(x.get("insurer") == ins for x in (c.get("parts") or [])))
                  for c in coverages)]
    # 종신·정기·변액·간병·상해보험은 보통 감액이 없음 (이 보험사에 암·뇌·심장 진단비가 잡혀 있으면 건강 특약으로 봄)
    if not has and _LIFE.search(prod) and not _HEALTH_STRONG.search(prod):
        return {"kind": "none", "mj": 0, "gm": 0, "gr": 50, "what": ""}
    if has or _HEALTH.search(prod):
        if not has:      # 보장 내용이 아직 없으면 상품명으로 면책 대상 짐작 (암보험 → 암 진단비)
            has = [short for short, pat in (("암", "암"), ("뇌", "뇌"), ("심장", "심장|심혈")) if re.search(pat, prod)]
        return {"kind": "health", "mj": 90, "gm": 12, "gr": 50, "what": "·".join(has or [s for _, s in _MJ_ITEMS]) + " 진단비"}
    return {"kind": "other", "mj": 0, "gm": 12, "gr": 50, "what": ""}


def _int(v, default):
    v = "".join(ch for ch in str(v if v is not None else "") if ch.isdigit())
    return int(v) if v else default


def _join(policy):
    import datetime as _dt
    d = "".join(ch for ch in (policy.get("join_date") or "") if ch.isdigit())
    try:
        if len(d) >= 8:
            return _dt.date(int(d[:4]), int(d[4:6]), int(d[6:8]))
        if len(d) == 6:
            return _dt.date(int(d[:4]), int(d[4:6]), 1)
    except ValueError:
        return None
    return None


def wait_dates(policy, coverages):
    """면책이 끝나는 날(보장 시작일)·감액이 끝나는 날(100% 보장일). 표시를 껐거나 해당 없으면 None"""
    import datetime as _dt
    if str(policy.get("wait_off") or "") == "1":
        return None
    auto = wait_auto(policy, coverages)
    mj = _int(policy.get("mj_days"), auto["mj"])
    gm = _int(policy.get("gm_months"), auto["gm"])
    d = _join(policy)
    if not d or (mj <= 0 and gm <= 0):
        return None
    return {"join": d, "mj_end": d + _dt.timedelta(days=mj) if mj > 0 else None, "gm_end": _add_months(d, gm) if gm > 0 else None,
            "gr": _int(policy.get("gm_rate"), auto["gr"]) or 50, "what": auto["what"] or "암·뇌·심장 진단비",
            "name": (policy.get("product") or "").strip() or f"{policy.get('insurer', '')} 보험"}


def wait_info(policy, coverages, today=None):
    """면책·감액 상태. 다 끝났거나 해당 없으면 None.
    면책: 가입일 + N일 되는 날부터 보장. 감액: 가입일 + N개월 되는 날부터 100%."""
    import datetime as _dt
    today = today or today_kst()
    if str(policy.get("wait_off") or "") == "1":     # 관리자가 '표시 안 함'
        return None
    auto = wait_auto(policy, coverages)
    mj = _int(policy.get("mj_days"), auto["mj"])
    gm = _int(policy.get("gm_months"), auto["gm"])
    gr = _int(policy.get("gm_rate"), auto["gr"]) or 50
    d = _join(policy)
    if not d or (mj <= 0 and gm <= 0):
        return None
    mj_end = d + _dt.timedelta(days=mj) if mj > 0 else None
    gm_end = _add_months(d, gm) if gm > 0 else None
    if mj_end and today < mj_end:
        stage, nxt = "면책", mj_end
    elif gm_end and today < gm_end:
        stage, nxt = "감액", gm_end
    else:
        return None
    last = max(x for x in (mj_end, gm_end) if x)
    span = max((last - d).days, 1)
    pct = lambda x: round(min(max((x - d).days / span, 0), 1) * 100, 1)
    fmt = lambda x: f"{x.year}.{x.month:02d}.{x.day:02d}" if x else ""
    prev = lambda x: fmt(x - _dt.timedelta(days=1)) if x else ""
    what = auto["what"] or ("암·뇌·심장 진단비" if mj else "")
    name = (policy.get("product") or "").strip() or f"{policy.get('insurer', '')} 보험"
    return {"stage": stage, "next": fmt(nxt), "next_md": f"{nxt.month}.{nxt.day}", "dday": (nxt - today).days,
            "mj": mj, "gm": gm, "gr": gr, "what": what, "name": name, "insurer": policy.get("insurer", ""),
            "join": fmt(d), "mj_end": fmt(mj_end), "mj_last": prev(mj_end), "gm_end": fmt(gm_end), "gm_last": prev(gm_end),
            "now_pct": pct(today), "mj_pct": pct(mj_end) if mj_end else 0, "kind": auto["kind"]}


# ---------- 실손 재가입 ----------
def silson_rejoin(silson_date, today=None):
    """실손 가입일 → 재가입 주기와 다음·지난 재가입일.
    1세대·2013년 3월 이전 2세대: 재가입 없음(None). 2013.4~2021.6(2세대 후기·3세대): 15년. 2021.7~(4·5세대): 5년."""
    import datetime as _dt
    today = today or today_kst()
    d = _join({"join_date": silson_date})
    if not d:
        return None
    if d < _dt.date(2013, 4, 1):
        return None
    years = 15 if d < _dt.date(2021, 7, 1) else 5
    k = 1
    while _add_months(d, 12 * years * k) <= today:
        k += 1
    nxt = _add_months(d, 12 * years * k)
    last = _add_months(d, 12 * years * (k - 1)) if k > 1 else None
    return {"years": years, "next": nxt, "last": last, "join": d}
