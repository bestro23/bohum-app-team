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
    "#D5DCE8": "#E3D6BC", "#B9C4DA": "#CDBB98", "#B7C0D1": "#C9B89A", "#8A94A6": "#9A8C76",
    "#E4E8F0": "#E8DDC8", "#C9D0DC": "#D6C7AA", "#E7ECF6": "#EFE6D3", "#EDF0F5": "#EEE8DD",
    "#E3E9F5": "#EFE6D3",
    # 관리자 화면에서 쓰는 남색·푸른 회색
    "#2C4275": "#4A3D2C", "#2B4478": "#4A3D2C", "#2A3346": "#3A3025", "#C5CDDB": "#D6C7AA",
    "#CBD3E1": "#D6C7AA", "#CBD3E0": "#D6C7AA", "#C9D1DE": "#D6C7AA", "#9FB0CC": "#BFAE8C",
    "#9AA8BF": "#B5A68A", "#8A96B3": "#9A8C76", "#7A8599": "#857862", "#FAFBFD": "#FBF8F2",
    "#F6F8FB": "#F7F2E8", "#F4F7FC": "#F6F0E4", "#F1F4F9": "#F3ECDD", "#E8F1FC": "#F3ECDD",
    "#E6EFFB": "#EFE6D3", "#2F6FE4": "#8A6A2F", "#E5483B": "#A63A3A",
}
FONTS = {"'Hahmlet'": "'Noto Serif KR'", "'IBM Plex Sans KR'": "'Noto Sans KR'"}


def swap(body):
    out = body
    for a, b in COLORS.items():
        out = re.sub(re.escape(a) + r"(?![0-9A-Fa-f])", b, out, flags=re.I)
    out = re.sub(r"rgba\(\s*20\s*,\s*38\s*,\s*75\s*,", "rgba(70,50,20,", out)
    for a, b in FONTS.items():
        out = out.replace(a, b)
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
            new = swap(body)
            if new != body:
                out.append(prefix(head) + "{" + new + "}")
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
