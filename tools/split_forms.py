"""원본 160쪽 PDF를 보험사별 파일로 나눈다 (GitHub 업로드 용량 제한 대비, 실행 속도 향상)."""
import json, sys, pypdf
from pypdf.generic import NameObject
from insurers import INSURERS
src, outdir = sys.argv[1], sys.argv[2]
r = pypdf.PdfReader(src)
index = []
for i, (name, a, b) in enumerate(INSURERS):
    w = pypdf.PdfWriter()
    for pn in range(a, b + 1):
        page = r.pages[pn - 1]
        # 입력칸 이름(/T)과 종류(/FT)가 부모 필드에만 있으면 자식에 복사 (나눌 때 부모 연결이 끊김)
        for an in (page.get("/Annots") or []):
            o = an.get_object()
            par = o.get("/Parent")
            if par is not None:
                po = par.get_object()
                for k in ("/T", "/FT", "/Ff"):
                    if k not in o and k in po:
                        o[NameObject(k)] = po[k]
        w.add_page(page)
    fn = f"{i+1:02d}.pdf"
    with open(f"{outdir}/{fn}", "wb") as f:
        w.write(f)
    index.append({"name": name, "file": fn, "pages": b - a + 1})
json.dump(index, open(f"{outdir}/index.json", "w"), ensure_ascii=False, indent=1)
print(len(index))
