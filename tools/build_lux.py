"""고객 화면 '아이보리 & 골드' 디자인 층 만들기.

app.css 에서 색·글씨체가 들어간 규칙만 골라, 앞에 `.lux ` 를 붙이고 색을 바꿔
app/static/lux-auto.css 로 저장해요. 고객 화면(base_m.html)과 관리자 화면(base_a.html)의 <body class="lux"> 에 적용돼요. app.css 를 고친 뒤에는 이 파일을 다시 돌려 주세요:
    python3 tools/build_lux.py
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "app", "static", "app.css")
OUT = os.path.join(ROOT, "app", "static", "lux-auto.css")

# 차가운 남색·회색 → 따뜻한 먹색·아이보리·금색
COLORS = {
    "#14264B": "#2B2418", "#13284D": "#2B2418", "#1F3563": "#3A3025", "#10211D": "#241D15",
    "#F5C518": "#C9A15A", "#E2B866": "#C9A15A",
    "#E9EDF4": "#F4EFE6", "#D5DBE6": "#E3D6BC", "#C9D3E6": "#D9C9A8", "#A9B6D3": "#BFAE8C",
    "#3A4458": "#4A3F33", "#4A5468": "#5A4E40", "#5A6478": "#6B5E4C", "#1A2233": "#1F1B16",
    "#F3F5F9": "#F6F0E4", "#E3E8F0": "#E8DDC8", "#EEF1F7": "#F3ECDD", "#EEF2F9": "#F3ECDD",
    "#EEF1F6": "#F1EADC", "#F4F6FA": "#F7F2E8", "#F0F2F6": "#F2ECE0", "#E6EAF1": "#E6DAC4",
    "#D5DCE8": "#E3D6BC", "#B9C4DA": "#CDBB98", "#B7C0D1": "#C9B89A", "#8A94A6": "#756856",
    "#E4E8F0": "#E8DDC8", "#C9D0DC": "#D6C7AA", "#E7ECF6": "#EFE6D3", "#EDF0F5": "#EEE8DD",
    "#E3E9F5": "#EFE6D3",
    # 검진·치아보험·달러보험 안내 화면의 민트색·빨강
    "#0E8F78": "#7A5D27", "#0B7462": "#6E5223", "#7FE0C4": "#E8C98A", "#F2F8F6": "#F7F2E8",
    "#F1FAF7": "#F7F2E8", "#ECF7F3": "#F4EDE0", "#E7F6F1": "#F4EDE0", "#F3F6F5": "#F7F2E8",
    "#DDF2EB": "#EFE6D3", "#DCEDE7": "#EFE6D3", "#CFE3DC": "#E6DAC4", "#2A4A43": "#3A3025",
    "#3E5A53": "#4A3D2C", "#24433C": "#2B2418", "#1F3B35": "#2B2418", "#0B2A24": "#1F1810",
    "#E5432F": "#A63A3A", "#A97B22": "#7A5D27", "#9A3D0A": "#8E2F3A", "#FDEEE3": "#F6E6E3",
    # 관리자 화면에서 쓰는 남색·푸른 회색
    "#2C4275": "#4A3D2C", "#2B4478": "#4A3D2C", "#2A3346": "#3A3025", "#C5CDDB": "#D6C7AA",
    "#CBD3E1": "#D6C7AA", "#CBD3E0": "#D6C7AA", "#C9D1DE": "#D6C7AA", "#9FB0CC": "#BFAE8C",
    "#9AA8BF": "#B5A68A", "#8A96B3": "#756856", "#7A8599": "#756856", "#FAFBFD": "#FBF8F2",
    "#F6F8FB": "#F7F2E8", "#F4F7FC": "#F6F0E4", "#F1F4F9": "#F3ECDD", "#E8F1FC": "#F3ECDD",
    "#E6EFFB": "#EFE6D3", "#2F6FE4": "#7A5D27", "#E5483B": "#A63A3A",
}
FONTS = {"'Hahmlet'": "'Noto Serif KR'", "'IBM Plex Sans KR'": "'Noto Sans KR'"}


def swap(body):
    out = body
    for a, b in COLORS.items():
        out = re.sub(re.escape(a) + r"(?![0-9A-Fa-f])", b, out, flags=re.I)
        out = re.sub(re.escape("%23" + a[1:]) + r"(?![0-9A-Fa-f])", "%23" + b[1:], out, flags=re.I)   # 그림(svg) 안의 색
    out = re.sub(r"rgba\(\s*20\s*,\s*38\s*,\s*75\s*,", "rgba(70,50,20,", out)
    for a, b in FONTS.items():
        out = out.replace(a, b)
    # 굵은 각진 제목 글씨(BHS) → 명조 굵게
    if "'BHS'" in out:
        out = re.sub(r"font-family\s*:\s*'BHS'[^;}]*", "font-family:'Noto Serif KR',serif;font-weight:700", out)
    # 12px보다 작은 글씨는 12px로 (어르신도 읽기 쉽게)
    out = re.sub(r"font-size\s*:\s*(?:10|10\.5|11|11\.5)px", "font-size:12px", out)
    # 흰 카드 → 아이보리 종이 (글자색 #fff 는 그대로)
    out = re.sub(r"(background(?:-color)?\s*:\s*)#fff(?:fff)?\b", r"\1#FFFDF8", out, flags=re.I)
    return out


def prefix(sel):
    parts = []
    for s in sel.split(","):
        s = s.strip()
        if not s:
            continue
        if s in (":root", "html"):
            parts.append(".lux")
        elif s.startswith("body"):
            parts.append("body.lux" + s[4:])
        else:
            parts.append(".lux " + s)
    return ",".join(parts)


def walk(css):
    """{} 짝을 맞춰 규칙을 하나씩 꺼냄 (@media 안쪽도)"""
    out, i, n = [], 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j < 0:
            break
        head = css[i:j].strip()
        depth, k = 1, j + 1
        while k < n and depth:
            if css[k] == "{":
                depth += 1
            elif css[k] == "}":
                depth -= 1
            k += 1
        body = css[j + 1:k - 1]
        i = k
        head = re.sub(r"/\*.*?\*/", "", head, flags=re.S).strip()
        if head.startswith("@media") or head.startswith("@supports"):
            inner = walk(body)
            if inner:
                out.append(head + "{" + "".join(inner) + "}")
        elif head.startswith("@"):
            continue          # @font-face, @keyframes, @import 은 그대로 둠
        else:
            # 색이 없는 규칙도 모두 옮겨야 순서(체크됨·선택됨 같은 상태)가 그대로 지켜져요
            out.append(prefix(head) + "{" + swap(body) + "}")
    return out


def main():
    css = open(SRC, encoding="utf-8").read()
    css = re.sub(r"@import\s+url\([^)]*\)\s*;", "", css)
    rules = walk(css)
    head = "/* tools/build_lux.py 로 만든 파일이에요. 직접 고치지 말고 app.css 를 고친 뒤 다시 만들어 주세요. */\n"
    open(OUT, "w", encoding="utf-8").write(head + "\n".join(rules) + "\n")
    print(f"lux-auto.css: 규칙 {len(rules)}개")


if __name__ == "__main__":
    main()
