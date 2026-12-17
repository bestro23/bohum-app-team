"""Claude API로 서류 읽기. API 키가 없으면 None을 돌려주고 화면에서 직접 입력하게 한다."""
import base64, json, os, re

MODEL = os.environ.get("AI_MODEL", "claude-sonnet-5-5")


def available():
    # 'none'처럼 진짜 키가 아닌 값이면 AI 없이 동작
    return os.environ.get("ANTHROPIC_API_KEY", "").startswith("sk-ant-")


def _blocks(files):
    out = []
    for name, data in files:
        b64 = base64.standard_b64encode(data).decode()
        if name.lower().endswith(".pdf") or data[:4] == b"%PDF":
            out.append({"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": b64}})
        else:
            mt = "image/png" if data[:8].startswith(b"\x89PNG") else "image/jpeg"
            out.append({"type": "image", "source": {"type": "base64", "media_type": mt, "data": b64}})
    return out


def _ask(files, prompt):
    import anthropic
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=MODEL, max_tokens=2000,
        messages=[{"role": "user", "content": _blocks(files) + [{"type": "text", "text": prompt}]}],
    )
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    m = re.search(r"\{.*\}|\[.*\]", text, re.S)
    return json.loads(m.group(0)) if m else None


MEDICAL_PROMPT = """첨부한 것은 한국 병원·약국의 진료비 서류(진료비 계산서·영수증, 세부내역서, 약제비 영수증, 진단서 등) 사진입니다.
여러 장이면 같은 진료 건으로 보고 합쳐서 읽어 주세요. 아래 JSON 하나만 답하세요. 모르는 값은 null.
{
 "hospital": "병원 이름",
 "hospital_level": "의원" | "병원" | "종합병원" | "상급종합병원",
 "visit_date": "YYYY-MM-DD",
 "visit_type": "통원" | "입원",
 "covered": 급여 항목 중 환자가 낸 본인부담금 합계(원, 숫자),
 "noncovered": 비급여 합계(원, 숫자),
 "pharmacy": 약국 약제비 본인부담 합계(원, 숫자, 없으면 0),
 "diagnosis": "진단명 또는 질병분류코드",
 "surgery": "수술명(있으면)",
 "unclear": ["읽기 어려웠던 항목 이름"]
}"""


def read_medical(files):
    if not available() or not files:
        return None
    try:
        return _ask(files, MEDICAL_PROMPT)
    except Exception as e:
        print("AI 읽기 실패:", e)
        return None


def read_policy(files, items):
    if not available() or not files:
        return None
    prompt = f"""첨부한 것은 한국 보험증권 또는 보장분석표입니다. 담보별 가입금액을 찾아 아래 항목 이름 중 하나로 맞춰 주세요.
항목 목록: {json.dumps(items, ensure_ascii=False)}
목록에 정확히 맞는 항목이 없는 담보는 넣지 마세요. 금액은 만원 단위 숫자(예: 3000), 가입 여부만 의미 있는 항목(실손의료비, 운전자 보험)은 "가입".
같은 항목이 여러 담보로 나뉘어 있으면 더한 금액을 쓰세요.
JSON 배열 하나만 답하세요: [{{"item": "항목 이름", "amount": "3000", "insurer": "보험사 이름", "uncertain": true/false}}]
uncertain은 글자가 흐리거나 담보 이름이 애매해서 사람이 확인해야 할 때 true."""
    try:
        r = _ask(files, prompt)
        return r if isinstance(r, list) else None
    except Exception as e:
        print("AI 증권 읽기 실패:", e)
        return None
