"""숫자를 네모칸에 한 글자씩 넣는 양식(KB·흥국·롯데·농협·한화손해·하나생명 등)을 찾기 위해
숫자 입력칸 주변의 칸 테두리(점선 포함)를 이미지로 읽어 칸 위치를 forms/cells.json에 저장한다.
앱 실행 중에는 이 파일만 읽는다."""
import json, sys
import numpy as np, pypdf, pypdfium2 as pdfium, pdfplumber

NUMERIC = ("주민앞", "주민뒤", "번호중간", "번호뒤", "계좌", "번호뒤1", "번호뒤2")
S = 4.0  # 렌더링 배율 (1pt = 4px)


def widget_name(o):
    par = o.get("/Parent")
    return str(o.get("/T") or (par.get_object().get("/T") if par else ""))


EXPECT = {"주민앞": 6, "주민뒤": 7, "번호중간": 4, "번호뒤": 4}


def _crop(gray, xa, xb, ya, yb, ph):
    L, R = max(0, int(xa * S)), min(gray.shape[1], int(xb * S))
    T, B = int((ph - yb) * S), int((ph - ya) * S)
    return gray[T:B, L:R], L


def vertical_lines(gray, xa, xb, ya, yb, ph):
    crop, L = _crop(gray, xa, xb, ya, yb, ph)
    if crop.size == 0:
        return []
    dark = (crop < 215).mean(axis=0)
    cols = np.where(dark > 0.3)[0]
    if len(cols) == 0:
        return []
    groups, cur = [], [cols[0]]
    for c in cols[1:]:
        if c - cur[-1] <= 4:
            cur.append(c)
        else:
            groups.append(cur); cur = [c]
    groups.append(cur)
    return [(L + (g[0] + g[-1]) / 2) / S for g in groups]


def box_groups(gray, lines, ya, yb, ph):
    """선 사이가 비어 있고 폭이 고른 칸끼리 묶는다. 하이픈·글자가 든 칸에서 묶음을 끊는다."""
    cand = [(a, b) for a, b in zip(lines, lines[1:]) if 8 <= b - a <= 26]
    if not cand:
        return []
    med = np.median([b - a for a, b in cand])
    groups, cur = [], []
    for a, b in cand:
        inner, _ = _crop(gray, a + 2, b - 2, ya, yb, ph)
        hh = inner.shape[0]
        mid = inner[int(hh * 0.25):int(hh * 0.75)] if hh else inner
        empty = inner.size and (mid < 200).mean() < 0.01
        ok = abs((b - a) - med) <= med * 0.12 and empty
        if ok and cur and a - cur[-1][1] <= 4:
            cur.append((a, b))
        else:
            if cur:
                groups.append(cur)
            cur = [(a, b)] if ok else []
    if cur:
        groups.append(cur)
    return groups


def analyse(gray, o, ph, pw):
    name = widget_name(o)
    x0, y0, x1, y1 = [float(t) for t in o["/Rect"]]
    h = y1 - y0
    ya, yb = y0 + h * 0.2, y1 - h * 0.2
    lines = vertical_lines(gray, max(0, x0 - 200), min(pw, x1 + 120), ya, yb, ph)
    groups = box_groups(gray, lines, ya, yb, ph)
    exp = next((v for k, v in EXPECT.items() if name.endswith(k)), None)
    cx = (x0 + x1) / 2
    if exp:
        pool = [g for g in groups if len(g) == exp]
    else:
        pool = [g for g in groups if len(g) >= 8]
    if not pool and name.endswith("주민뒤"):
        pool = [g for g in groups if len(g) == 2]  # 동양생명: 뒷자리 5칸이 *****로 인쇄된 양식
    if not pool:
        return None
    best = min(pool, key=lambda g: abs((g[0][0] + g[-1][1]) / 2 - cx))
    if abs((best[0][0] + best[-1][1]) / 2 - cx) > 120:
        return None
    return {"cells": [round((a + b) / 2, 2) for a, b in best], "y": [round(y0, 2), round(y1, 2)]}


def main(formdir):
    index = json.load(open(f"{formdir}/index.json"))
    out = {}
    for ins in index:
        fn = f"{formdir}/{ins['file']}"
        r = pypdf.PdfReader(fn)
        doc = pdfium.PdfDocument(fn)
        res = {}
        for pi, page in enumerate(r.pages):
            ann = page.get("/Annots")
            ws = [a.get_object() for a in (ann.get_object() if ann is not None else [])]
            targets = [o for o in ws if o.get("/Subtype") == "/Widget" and widget_name(o).endswith(NUMERIC)]
            if not targets:
                continue
            ph, pw = float(page.mediabox.height), float(page.mediabox.width)
            gray = doc[pi].render(scale=S, may_draw_forms=False).to_numpy()[..., :3].mean(axis=2)
            for o in targets:
                a = analyse(gray, o, ph, pw)
                if a:
                    x0, y0 = float(o["/Rect"][0]), float(o["/Rect"][1])
                    res[f"{pi}:{round(x0)}:{round(y0)}"] = dict(name=widget_name(o), **a)
        # 인쇄된 '010' 글자 위치 (칸 양식에서 지우고 칸에 맞게 다시 쓰기 위함)
        with pdfplumber.open(fn) as pl:
            for pi, pg in enumerate(pl.pages):
                for w in pg.extract_words():
                    if w["text"] == "010":
                        H = float(pg.height)
                        res.setdefault("_010", []).append([pi, round(w["x0"], 2), round(H - w["bottom"], 2), round(w["x1"], 2), round(H - w["top"], 2)])
        out[ins["file"]] = res
        print(ins["name"], len(res), sorted({v["name"] for k, v in res.items() if k != "_010"}))
    json.dump(out, open(f"{formdir}/cells.json", "w"), ensure_ascii=False)


if __name__ == "__main__":
    main(sys.argv[1])
