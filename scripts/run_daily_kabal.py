import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from google import genai
from google.genai import types

ROOT = Path(__file__).resolve().parent.parent
DAYS_DIR = ROOT / "days"
DATA_DIR = ROOT / "data"
MANIFEST_PATH = DAYS_DIR / "manifest.json"
NOTIF_PATH = DATA_DIR / "notifications.json"
KST = ZoneInfo("Asia/Seoul")


def choose_filename(today_iso: str) -> str:
    DAYS_DIR.mkdir(parents=True, exist_ok=True)
    candidate = f"{today_iso}.md"
    seq = 2
    while (DAYS_DIR / candidate).exists():
        candidate = f"{today_iso}-{seq}.md"
        seq += 1
    return candidate


def collect_previous_entries(limit_files: int = 7) -> tuple[list[str], list[str]]:
    titles: list[str] = []
    urls: list[str] = []
    if not DAYS_DIR.exists():
        return titles, urls

    md_files = sorted(DAYS_DIR.glob("*.md"), key=lambda p: p.name, reverse=True)[:limit_files]
    for path in md_files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        titles.extend(m.strip() for m in re.findall(r"^##\s+\d+\.\s+(?:\[[^\]]+\]\s*)?(.+)$", text, re.M))
        urls.extend(m.strip() for m in re.findall(r"^-\s+\*\*링크\*\*:\s*(https?://\S+)", text, re.M))
    return titles, urls


def build_prompt(day_kor: str, today_iso: str, prev_titles: list[str], prev_urls: list[str]) -> str:
    dedup = ""
    if prev_titles:
        t_lines = "\n".join(f"- {t}" for t in prev_titles[:140])
        u_lines = "\n".join(prev_urls[:100])
        dedup = f"\n[중복 절대 제외 목록]\n{t_lines}\n"
        if u_lines:
            dedup += f"[기존 사용 URL 일부]\n{u_lines}\n"

    return f"""당신은 '오늘 까발스(까발뉴스)' IT·AI·Tech 일일 바이럴 큐레이터입니다.
오늘 날짜(KST): {day_kor} ({today_iso})

반드시 Google Search 도구로 최근 24~48시간(어제와 오늘) 전 세계 및 국내에서 실제로 화제가 된 IT, AI, Tech 주제를 조사·검증하고 정확히 20개를 작성하세요.

[선정 기준]
1. GeekNews(news.hada.io), Hacker News, Reddit, X, GitHub, Product Hunt 및 국내 IT 커뮤니티에서 실제 높은 반응(업보트/좋아요/댓글)이 확인된 이슈 우선. 단순 보도자료 지양.
2. 기술적 유용성 & Pain Point 해결, 창의적 발명·특허·가젯, 주가/기업 비하인드 포함.
3. 정치·종교·이념 논쟁 주제 철저히 제외.
{dedup}
[테마 분류]
- 기본 고정 테마: AI·에이전트, 발명·특허·가젯, Geek, 주가·기업비하인드, SNS트렌드
- 신규 영역이면 [신규: 테마명] 형식 사용

[링크 엄격 규칙]
- 추측·조합 절대 금지. Google Search 결과에 실제 반환된 개별 상세 URL(Deep Link)만 작성.
- 홈/목록 URL 금지 (예: news.hada.io/topic?id=..., news.ycombinator.com/item?id=..., reddit.com/r/.../comments/..., github.com/owner/repo).

[출력 규격 — 코드펜스 없이 YAML 프론트매터부터 바로 출력]
---
day: {day_kor}
date: {today_iso}
summary: "안녕하세요 까발스 여러분, ..." (2~3문장 핵심 총평)
---

## 1. [AI·에이전트] 블로그 글감용 매력적 제목
- **요약**: 핵심 요약 (2~3문장)
- **정량근거**: 실제 수치 (예: Hacker News 840포인트 · 댓글 410개)
- **유형**: 고정
- **링크**: https://실존하는_개별_상세_URL

(1번부터 20번까지 정확히 작성하고 그 외 설명문은 쓰지 마세요.)"""


def clean_markdown(raw: str) -> str:
    md = raw.strip()
    md = re.sub(r"^```(?:markdown|md)?\s*\n", "", md, flags=re.I)
    md = re.sub(r"\n```\s*$", "", md)
    return md.strip() + "\n"


def parse_summary_and_count(md: str) -> tuple[str, list[str]]:
    summary = ""
    fm = re.match(r"^---\s*\n(.*?)\n---", md, re.S)
    if fm:
        sm = re.search(r"^summary:\s*(.+)$", fm.group(1), re.M)
        if sm:
            summary = sm.group(1).strip().strip("\"'")
    links = re.findall(r"^-\s+\*\*링크\*\*:\s*(https?://\S+)", md, re.M)
    return summary, links


def check_links(links: list[str]) -> list[str]:
    warnings = []
    for idx, url in enumerate(links, 1):
        p = urlparse(url)
        qs = parse_qs(p.query)
        if p.path in ("", "/"):
            warnings.append(f"#{idx} root URL: {url}")
        elif p.netloc == "news.hada.io" and "id" not in qs:
            warnings.append(f"#{idx} GeekNews list URL: {url}")
        elif p.netloc == "news.ycombinator.com" and "id" not in qs:
            warnings.append(f"#{idx} HN list URL: {url}")
    return warnings


def update_manifest(filename: str, today_iso: str, day_kor: str, summary: str, count: int, now_iso: str) -> None:
    manifest = []
    if MANIFEST_PATH.exists():
        try:
            loaded = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                manifest = loaded
        except json.JSONDecodeError:
            manifest = []

    manifest = [m for m in manifest if m.get("filename") != filename]
    manifest.append({
        "filename": filename,
        "date": today_iso,
        "day": day_kor,
        "summary": summary,
        "count": count,
        "updatedAt": now_iso,
    })
    manifest.sort(key=lambda x: x.get("filename", ""), reverse=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def update_notifications(filename: str, today_iso: str, day_kor: str, summary: str, count: int, now_iso: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    notifs = []
    if NOTIF_PATH.exists():
        try:
            loaded = json.loads(NOTIF_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                notifs = loaded
        except json.JSONDecodeError:
            notifs = []

    day_key = filename.removesuffix(".md")
    entry = {
        "id": f"notif-{day_key}-{int(datetime.now(KST).timestamp())}",
        "date": today_iso,
        "day": day_kor,
        "filename": filename,
        "title": f"오늘까발스 {day_kor} 자동 발행 완료",
        "message": f"매일 오전 6시 에이전트가 신규 주제 {count}건을 days/{filename}에 저장했습니다.",
        "summary": summary,
        "count": count,
        "source": "github-actions",
        "createdAt": now_iso,
        "url": f"./index.html?day={day_key}",
    }
    notifs.insert(0, entry)
    notifs = notifs[:50]
    NOTIF_PATH.write_text(json.dumps(notifs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("ERROR: GEMINI_API_KEY 환경 변수가 설정되어 있지 않습니다.", file=sys.stderr)
        return 1

    model_id = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
    now = datetime.now(KST)
    today_iso = now.strftime("%Y-%m-%d")
    day_kor = now.strftime("%Y년 %m월 %d일")
    now_iso = now.isoformat(timespec="seconds")

    filename = choose_filename(today_iso)
    prev_titles, prev_urls = collect_previous_entries(limit_files=7)
    prompt = build_prompt(day_kor, today_iso, prev_titles, prev_urls)

    print(f"[INFO] model={model_id}, target=days/{filename}, dedup_titles={len(prev_titles)}")
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model_id,
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.55,
        ),
    )

    raw_text = (response.text or "").strip()
    if not raw_text:
        print("ERROR: Gemini 응답이 비어 있습니다.", file=sys.stderr)
        return 1

    md_text = clean_markdown(raw_text)
    count = len(re.findall(r"^##\s+\d+\.", md_text, re.M))
    if count == 0:
        print("ERROR: 마크다운에서 '## 번호.' 항목을 찾지 못했습니다.", file=sys.stderr)
        print(md_text[:800], file=sys.stderr)
        return 1

    summary, links = parse_summary_and_count(md_text)
    link_warnings = check_links(links)
    if link_warnings:
        print(f"[WARN] 의심 URL {len(link_warnings)}건: {link_warnings[:5]}")

    out_path = DAYS_DIR / filename
    out_path.write_text(md_text, encoding="utf-8")
    update_manifest(filename, today_iso, day_kor, summary, count, now_iso)
    update_notifications(filename, today_iso, day_kor, summary, count, now_iso)

    print(f"[OK] Saved days/{filename} ({count} topics) and updated manifest & notifications.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
