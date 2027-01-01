#!/usr/bin/env python3
"""오늘까발스(kabalstory) 무료 자동 발행 스크립트 — GitHub Actions 전용.

기능:
  1) Google Search 그라운딩(유료) 없이 무료 공개 피드/API에서 최신 IT·AI·Tech 이슈,
     실제 검증된 개별 상세 URL(Deep Link), 정량 지표(포인트/댓글/스타/업보트)를 직접 수집합니다.
     - Hacker News (Algolia API + Show HN)
     - GeekNews (news.hada.io RSS)
     - Hugging Face Daily Papers (JSON API)
     - GitHub Repositories Search API (최근 급상승 신규 저장소)
     - Lobsters (hottest.json)
     - DEV.to (Top Articles API)
     - Product Hunt (Atom RSS)
     - TechCrunch / The Verge / Ars Technica (RSS/Atom)
     - Reddit (주요 서브레딧 RSS — 클라우드 IP 차단 시 자동 건너뜀)
     - 특허뉴스
     - IPDaily (아이피데일리)
     - 대한변리사회 지식재산뉴스
     - 지식재산처 보도자료
     - IP-NAVI (지식재산 분쟁정보 종합포털)
     - 디일렉 (THE ELEC) (thelec.kr)
     - 법률신문 (lawtimes.co.kr)
     - IPWatchdog
     - IAM (Intellectual Asset Management)
     - ip fray
     - JUVE Patent
     - Managing IP
     - World IP Review (WIPR)
     - Patently-O
     - The IPKat (ipkitten.blogspot.com)
     - WIPO Media Center (wipo.int/pressroom/en)
     - USPTO News and updates
     - EPO Events 및 뉴스룸 (epo.org)
  2) days/ 폴더의 기존 .md 파일을 읽어 이미 다룬 URL·제목을 중복 제외합니다.
  3) Gemini 무료 텍스트 모델(REST API, tools 미사용)에 JSON 구조화 선별·한국어 요약을 요청합니다.
     - GEMINI_MODEL(기본: gemini-3.5-flash-lite) 호출 실패(429 한도 0/초과, 404 등) 시
       자동으로 무료 폴백 모델 목록(gemini-3.5-flash-lite → gemini-3.1-flash-lite →
       gemini-3.6-flash → gemini-3.8-flash)을 순서대로 시도합니다.
     - API 키가 없거나 모든 무료 모델이 막혀도 공개 피드 기반 기본 큐레이션으로
       20개 주제를 정상 발행해 06:00 자동 발행 파이프라인이 중단되지 않게 합니다.
     - 모든 링크와 정량근거는 Python이 수집한 원본 값으로 강제 검증·고정해
       환각 URL과 가짜 수치를 원천 차단합니다.
  4) 아래 파일을 생성·갱신합니다 (index.html / kabalstory 아카이브 규격 100% 호환):
     - days/YYYY-MM-DD.md (같은 날 재실행 시 YYYY-MM-DD-2.md, -3.md ...)
     - days/manifest.json (days/ 내 모든 .md 재스캔·최신순 정렬)
     - data/notifications.json (종 아이콘 알람 배지/팝업용 항목 선두 추가)
     

외부 패키지 의존성: 없음 (Python 3.10+ 표준 라이브러리만 사용)

환경 변수:
  GEMINI_API_KEY         (선택/권장) Google AI Studio API 키
  GEMINI_MODEL           (선택) 우선 시도할 무료 텍스트 모델 (기본: gemini-3.5-flash-lite)
  GEMINI_FALLBACK_MODELS (선택) 쉼표 구분 폴백 모델 목록
  GITHUB_TOKEN           (선택) GitHub Search API 호출 한도 확대용 토큰
  KABAL_REPO_ROOT        (선택) 저장소 루트 경로 직접 지정
  KABAL_SITE_URL         (선택) 기본 https://ybcho.github.io/kabalstory
  KABAL_MAX_HISTORY      (선택) 중복 방지 참고할 최근 .md 파일 수 (기본: 14)
  KABAL_TARGET_COUNT     (선택) 발행 주제 개수 (기본: 20)
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

# ---------- 시간대 (KST) ----------
try:
    from zoneinfo import ZoneInfo

    KST = ZoneInfo("Asia/Seoul")
except Exception:
    KST = timezone(timedelta(hours=9))

# ---------- 기본 설정 ----------
SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_REPO_ROOT = SCRIPT_DIR.parent if SCRIPT_DIR.name == "scripts" else SCRIPT_DIR
REPO_ROOT = Path(os.environ.get("KABAL_REPO_ROOT", str(DEFAULT_REPO_ROOT))).resolve()
DAYS_DIR = REPO_ROOT / "days"
DATA_DIR = REPO_ROOT / "data"
MANIFEST_PATH = DAYS_DIR / "manifest.json"
NOTIF_PATH = DATA_DIR / "notifications.json"

SITE_BASE_URL = os.environ.get("KABAL_SITE_URL", "https://ybcho.github.io/kabalstory").rstrip("/")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"

_FALLBACK_ENV = os.environ.get("GEMINI_FALLBACK_MODELS", "").strip()
DEFAULT_FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
]
FALLBACK_MODELS = (
    [m.strip() for m in _FALLBACK_ENV.split(",") if m.strip()]
    if _FALLBACK_ENV
    else DEFAULT_FALLBACK_MODELS
)

GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
MAX_HISTORY_FILES = int(os.environ.get("KABAL_MAX_HISTORY", "14"))
TARGET_COUNT = int(os.environ.get("KABAL_TARGET_COUNT", "20"))
MAX_NOTIFICATIONS = 100
USER_AGENT = "kabalstory-bot/2.0 (+https://ybcho.github.io/kabalstory/)"
HTTP_TIMEOUT = 15

FIXED_THEMES = [
    "AI·에이전트",
    "발명·특허·가젯",
    "Geek",
    "주가·기업비하인드",
    "SNS트렌드",
]

# 명백한 정치·종교·이념 논쟁 사전 필터(소문자 기준)
BLOCKED_KEYWORDS = [
    "election", "senate", "congress", "democrat", "republican", "parliament",
    "president trump", "biden", "white house", "tariff war", "abortion",
    "gaza", "israel-palestine", "ukraine war", "church", "christianity",
    "islam", "buddhism", "bible", "quran", "theology",
    "대선", "총선", "탄핵", "정당", "여당", "야당", "국회의원", "종교 논쟁",
]

# 목록/루트 페이지 URL 방지용 정규식
BAD_URL_PATTERNS = [
    re.compile(r"^https?://[^/]+/?$", re.I),
    re.compile(r"^https?://news\.hada\.io/?$", re.I),
    re.compile(r"^https?://news\.ycombinator\.com/?(news|newest|front|ask|show)?/?$", re.I),
    re.compile(r"^https?://github\.com/(trending|explore|topics|search)/?", re.I),
    re.compile(r"^https?://(www\.)?reddit\.com/r/[^/]+/?(top|hot|new)?/?$", re.I),
    re.compile(r"^https?://(www\.)?producthunt\.com/?$", re.I),
]


# ---------- 공통 유틸 ----------
def log(msg: str) -> None:
    ts = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts} KST] {msg}", flush=True)


def clean_text(text: str, max_len: int = 280) -> str:
    if not text:
        return ""
    s = html.unescape(str(text))
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("\uFEFF", "").replace("\u200B", "").replace("\u00A0", " ")
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > max_len:
        s = s[: max_len - 1].rstrip() + "…"
    return s


def normalize_url(url: str) -> str:
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")):
        return ""
    parsed = urllib.parse.urlsplit(u)
    if not parsed.netloc:
        return ""
    # 추적 파라미터 제거
    drop_params = {
        "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
        "ref", "ref_src", "fbclid", "gclid", "mc_cid", "mc_eid",
    }
    query_pairs = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in drop_params
    ]
    clean_q = urllib.parse.urlencode(query_pairs)
    clean_path = parsed.path.rstrip("/") if parsed.path not in ("", "/") else parsed.path
    return urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), clean_path, clean_q, ""))


def is_valid_deep_link(url: str) -> bool:
    if not url or not url.startswith(("http://", "https://")):
        return False
    for pat in BAD_URL_PATTERNS:
        if pat.match(url):
            return False
    parsed = urllib.parse.urlsplit(url)
    return bool(parsed.netloc and ((parsed.path and parsed.path != "/") or parsed.query))


def is_blocked_topic(title: str, excerpt: str) -> bool:
    hay = f"{title} {excerpt}".lower()
    return any(kw in hay for kw in BLOCKED_KEYWORDS)


def sanitize_single_line(text: str) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    # index.html의 단순 정규식 파서와 YAML 안전성을 모두 보장
    s = s.replace('"', "'")
    return s


def format_korean_date(dt: datetime) -> str:
    return f"{dt.year}년 {dt.month:02d}월 {dt.day:02d}일"


def http_get_text(url: str, headers: dict[str, str] | None = None, timeout: int = HTTP_TIMEOUT) -> str:
    req_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
        try:
            return raw.decode(charset, errors="replace")
        except LookupError:
            return raw.decode("utf-8", errors="replace")


def http_get_json(url: str, headers: dict[str, str] | None = None, timeout: int = HTTP_TIMEOUT) -> Any:
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    text = http_get_text(url, headers=hdrs, timeout=timeout)
    return json.loads(text)


def parse_xml_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    s = value.strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        pass
    try:
        dt = parsedate_to_datetime(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_feed_items(xml_text: str) -> list[dict[str, Any]]:
    """RSS 2.0 및 Atom 피드를 공통 리스트 구조로 파싱합니다."""
    root = ET.fromstring(xml_text.lstrip("\ufeff \r\n\t"))
    items: list[dict[str, Any]] = []

    for elem in root.iter():
        tag = local_tag(elem.tag).lower()
        if tag not in ("item", "entry"):
            continue
        title = ""
        link = ""
        summary = ""
        published = ""

        for child in elem:
            ctag = local_tag(child.tag).lower()
            text = (child.text or "").strip()
            if ctag == "title" and not title:
                title = clean_text(text, 220)
            elif ctag == "link":
                href = (child.attrib.get("href") or "").strip()
                rel = (child.attrib.get("rel") or "alternate").strip().lower()
                if href and (not link or rel == "alternate"):
                    link = href
                elif text and not link:
                    link = text
            elif ctag in ("description", "summary", "content") and not summary:
                summary = clean_text(text, 360)
            elif ctag in ("pubdate", "published", "updated") and not published:
                published = text

        if title and link:
            items.append({
                "title": title,
                "url": link,
                "excerpt": summary,
                "published": published,
            })
    return items


# ---------- 기존 아카이브 중복 수집 ----------
def load_history(days_dir: Path, max_files: int) -> tuple[list[str], set[str]]:
    if not days_dir.is_dir():
        return [], set()

    md_files = sorted(
        [p for p in days_dir.iterdir() if p.is_file() and p.suffix.lower() == ".md"],
        key=lambda p: p.name,
        reverse=True,
    )[:max_files]

    titles: list[str] = []
    urls: set[str] = set()
    title_pat = re.compile(r"^#{2,3}\s+(?:\*\*)?\d+\.(?:\*\*)?\s*(?:\[[^\]]+\])?\s*(.+)$")
    link_pat = re.compile(r"(https?://[^\s)>\"']+)")

    for md_file in md_files:
        try:
            text = md_file.read_text(encoding="utf-8-sig", errors="replace")
        except Exception:
            continue
        for line in text.splitlines():
            stripped = line.strip()
            tm = title_pat.match(stripped)
            if tm:
                t = tm.group(1).replace("**", "").strip()
                if t and t not in titles:
                    titles.append(t)
            if "링크" in stripped:
                lm = link_pat.search(stripped)
                if lm:
                    nu = normalize_url(lm.group(1).rstrip(".,;"))
                    if nu:
                        urls.add(nu)
    return titles, urls


# ---------- 무료 공개 피드 수집기들 ----------
def make_candidate(
    source: str,
    title: str,
    url: str,
    metrics: str,
    score: float,
    excerpt: str = "",
    published_dt: datetime | None = None,
    lang: str = "en",
) -> dict[str, Any] | None:
    norm = normalize_url(url)
    t = clean_text(title, 200)
    ex = clean_text(excerpt, 320)
    if not t or not is_valid_deep_link(norm):
        return None
    if is_blocked_topic(t, ex):
        return None
    pub_str = published_dt.astimezone(KST).strftime("%Y-%m-%d %H:%M") if published_dt else ""
    return {
        "source": source,
        "title": t,
        "url": norm,
        "metrics": clean_text(metrics, 120),
        "score": float(score),
        "excerpt": ex,
        "published": pub_str,
        "lang": lang,
    }


def collect_hacker_news(now_utc: datetime) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    cutoff_48h = int((now_utc - timedelta(hours=48)).timestamp())

    queries = [
        ("Hacker News", f"https://hn.algolia.com/api/v1/search?tags=story&numericFilters=created_at_i>{cutoff_48h},points>40&hitsPerPage=35"),
        ("Show HN", f"https://hn.algolia.com/api/v1/search?tags=show_hn&numericFilters=created_at_i>{cutoff_48h},points>15&hitsPerPage=20"),
    ]
    for label, api_url in queries:
        try:
            data = http_get_json(api_url)
            hits = data.get("hits", []) if isinstance(data, dict) else []
            for h in hits:
                oid = str(h.get("objectID") or "").strip()
                title = h.get("title") or ""
                if not oid or not title:
                    continue
                points = int(h.get("points") or 0)
                comments = int(h.get("num_comments") or 0)
                ext_url = (h.get("url") or "").strip()
                hn_url = f"https://news.ycombinator.com/item?id={oid}"
                excerpt = clean_text(h.get("story_text") or "", 260)
                if ext_url:
                    domain = urllib.parse.urlsplit(ext_url).netloc.replace("www.", "")
                    excerpt = f"원문 도메인: {domain}. {excerpt}".strip()
                dt = parse_xml_datetime(h.get("created_at"))
                metrics = f"{label} {points:,}포인트 · 댓글 {comments:,}개"
                score = min(100.0, (points * 0.22) + (comments * 0.35))
                if label == "Show HN":
                    score += 8.0
                c = make_candidate(label, title, hn_url, metrics, score, excerpt, dt, "en")
                if c:
                    results.append(c)
            log(f"수집 완료 [{label}]: {len(hits)}건 조회")
        except Exception as exc:
            log(f"수집 건너뜀 [{label}]: {exc}")
    return results


def collect_geeknews(now_utc: datetime) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    cutoff = now_utc - timedelta(hours=60)
    url = "https://news.hada.io/rss/news"
    try:
        xml_text = http_get_text(url)
        entries = parse_feed_items(xml_text)
        kept = 0
        for idx, it in enumerate(entries[:30]):
            dt = parse_xml_datetime(it.get("published"))
            if dt and dt < cutoff:
                continue
            pub_tag = dt.astimezone(KST).strftime("%m/%d %H:%M") if dt else "최근"
            metrics = f"GeekNews 공식 RSS 등록 ({pub_tag} KST)"
            score = max(25.0, 62.0 - idx * 1.4)
            c = make_candidate("GeekNews", it["title"], it["url"], metrics, score, it["excerpt"], dt, "ko")
            if c:
                results.append(c)
                kept += 1
        log(f"수집 완료 [GeekNews RSS]: {kept}건")
    except Exception as exc:
        log(f"수집 건너뜀 [GeekNews RSS]: {exc}")
    return results


def collect_huggingface_papers() -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    url = "https://huggingface.co/api/daily_papers?limit=25"
    try:
        data = http_get_json(url)
        if not isinstance(data, list):
            return results
        for entry in data:
            paper = entry.get("paper") if isinstance(entry, dict) else None
            if not isinstance(paper, dict):
                continue
            pid = str(paper.get("id") or "").strip()
            title = paper.get("title") or entry.get("title") or ""
            if not pid or not title:
                continue
            upvotes = int(paper.get("upvotes") or 0)
            comments = int(entry.get("numComments") or 0)
            summary = paper.get("summary") or ""
            dt = parse_xml_datetime(entry.get("publishedAt") or paper.get("publishedAt"))
            metrics = f"Hugging Face Daily Papers 업보트 {upvotes:,} · 댓글 {comments:,}개"
            score = min(95.0, 20.0 + upvotes * 0.65 + comments * 1.2)
            c = make_candidate(
                "HuggingFace",
                title,
                f"https://huggingface.co/papers/{pid}",
                metrics,
                score,
                summary,
                dt,
                "en",
            )
            if c:
                results.append(c)
        log(f"수집 완료 [Hugging Face Daily Papers]: {len(results)}건")
    except Exception as exc:
        log(f"수집 건너뜀 [Hugging Face Daily Papers]: {exc}")
    return results


def collect_github_trending(now_utc: datetime) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    date_7d = (now_utc - timedelta(days=7)).strftime("%Y-%m-%d")
    api_url = (
        f"https://api.github.com/search/repositories"
        f"?q=created:>{date_7d}+stars:>30&sort=stars&order=desc&per_page=18"
    )
    headers = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    try:
        data = http_get_json(api_url, headers=headers)
        items = data.get("items", []) if isinstance(data, dict) else []
        for repo in items:
            full_name = repo.get("full_name") or ""
            html_url = repo.get("html_url") or ""
            desc = repo.get("description") or ""
            stars = int(repo.get("stargazers_count") or 0)
            forks = int(repo.get("forks_count") or 0)
            lang = repo.get("language") or ""
            dt = parse_xml_datetime(repo.get("created_at"))
            title = f"{full_name}: {desc}" if desc else full_name
            extra = f"주 언어: {lang}. {desc}" if lang else desc
            metrics = f"GitHub 스타 {stars:,}개 · 포크 {forks:,}개 (7일 내 신규)"
            score = min(98.0, 22.0 + stars * 0.04 + forks * 0.12)
            c = make_candidate("GitHub", title, html_url, metrics, score, extra, dt, "en")
            if c:
                results.append(c)
        log(f"수집 완료 [GitHub 신규 인기 저장소]: {len(results)}건")
    except Exception as exc:
        log(f"수집 건너뜀 [GitHub API]: {exc}")
    return results


def collect_lobsters() -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    url = "https://lobste.rs/hottest.json"
    try:
        data = http_get_json(url)
        if not isinstance(data, list):
            return results
        for it in data[:20]:
            title = it.get("title") or ""
            link = it.get("comments_url") or it.get("short_id_url") or it.get("url") or ""
            sc = int(it.get("score") or 0)
            cm = int(it.get("comment_count") or 0)
            tags = ", ".join(it.get("tags") or [])
            excerpt = f"태그: {tags}. {it.get('description') or ''}".strip()
            dt = parse_xml_datetime(it.get("created_at"))
            metrics = f"Lobsters {sc:,}포인트 · 댓글 {cm:,}개"
            score = min(90.0, sc * 0.9 + cm * 1.1)
            c = make_candidate("Lobsters", title, link, metrics, score, excerpt, dt, "en")
            if c:
                results.append(c)
        log(f"수집 완료 [Lobsters]: {len(results)}건")
    except Exception as exc:
        log(f"수집 건너뜀 [Lobsters]: {exc}")
    return results


def collect_devto() -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    url = "https://dev.to/api/articles?top=2&per_page=18"
    try:
        data = http_get_json(url)
        if not isinstance(data, list):
            return results
        for it in data:
            title = it.get("title") or ""
            link = it.get("url") or ""
            reactions = int(it.get("positive_reactions_count") or 0)
            comments = int(it.get("comments_count") or 0)
            tags = ", ".join(it.get("tag_list") or [])
            excerpt = f"태그: {tags}. {it.get('description') or ''}".strip()
            dt = parse_xml_datetime(it.get("published_at") or it.get("published_timestamp"))
            metrics = f"DEV.to 반응 {reactions:,}개 · 댓글 {comments:,}개"
            score = min(88.0, reactions * 0.45 + comments * 1.5)
            c = make_candidate("DEV.to", title, link, metrics, score, excerpt, dt, "en")
            if c:
                results.append(c)
        log(f"수집 완료 [DEV.to]: {len(results)}건")
    except Exception as exc:
        log(f"수집 건너뜀 [DEV.to]: {exc}")
    return results


def collect_rss_sources(now_utc: datetime) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    cutoff = now_utc - timedelta(hours=60)
    feeds = [
        ("Product Hunt", "https://www.producthunt.com/feed", 12, 48.0, "en"),
        ("TechCrunch", "https://techcrunch.com/feed/", 10, 44.0, "en"),
        ("The Verge", "https://www.theverge.com/rss/index.xml", 10, 42.0, "en"),
        ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index", 8, 40.0, "en"),
        ("디일렉", "https://www.thelec.kr/rss/allArticle.xml", 12, 50.0, "ko"),
        ("법률신문", "https://news.google.com/rss/search?q=site%3Alawtimes.co.kr&hl=ko&gl=KR&ceid=KR%3Ako", 10, 48.0, "ko"),
        ("특허뉴스", "https://news.google.com/rss/search?q=site%3Apatentnews.kr%20OR%20site%3Ae-patentnews.com&hl=ko&gl=KR&ceid=KR%3Ako", 10, 48.0, "ko"),
        ("IPDaily", "https://news.google.com/rss/search?q=site%3Aipdaily.co.kr&hl=ko&gl=KR&ceid=KR%3Ako", 10, 47.0, "ko"),
        ("대한변리사회", "https://news.google.com/rss/search?q=site%3Akipa.or.kr&hl=ko&gl=KR&ceid=KR%3Ako", 10, 47.0, "ko"),
        ("지식재산처", "https://news.google.com/rss/search?q=site%3Akipo.go.kr&hl=ko&gl=KR&ceid=KR%3Ako", 10, 47.0, "ko"),
        ("IP-NAVI", "https://news.google.com/rss/search?q=site%3Aip-navi.or.kr&hl=ko&gl=KR&ceid=KR%3Ako", 10, 46.0, "ko"),
        ("IPWatchdog", "https://www.ipwatchdog.com/feed/", 10, 48.0, "en"),
        ("IAM", "https://www.iam-media.com/rss", 10, 48.0, "en"),
        ("ip fray", "https://ipfray.com/feed/", 10, 47.0, "en"),
        ("JUVE Patent", "https://www.juve-patent.com/feed/", 10, 47.0, "en"),
        ("Managing IP", "https://www.managingip.com/rssfeeds/ip-strategy", 10, 47.0, "en"),
        ("World IP Review", "https://www.worldipreview.com/rss", 10, 47.0, "en"),
        ("Patently-O", "https://patentlyo.com/feed", 10, 47.0, "en"),
        ("The IPKat", "https://ipkitten.blogspot.com/feeds/posts/default", 10, 46.0, "en"),
        ("WIPO", "https://www.wipo.int/pressroom/en/rss.xml", 10, 46.0, "en"),
        ("USPTO", "https://www.uspto.gov/rss/news.xml", 10, 46.0, "en"),
        ("EPO", "https://www.epo.org/news-events/news.rss", 10, 46.0, "en"),
    ]
    for source_name, feed_url, limit, base_score, lang in feeds:
        try:
            xml_text = http_get_text(feed_url, timeout=12)
            entries = parse_feed_items(xml_text)
            kept = 0
            for idx, it in enumerate(entries[:limit]):
                dt = parse_xml_datetime(it.get("published"))
                if dt and dt < cutoff:
                    continue
                pub_tag = dt.astimezone(KST).strftime("%m/%d %H:%M") if dt else "최근"
                metrics = f"{source_name} 공식 피드 ({pub_tag} KST)"
                c = make_candidate(
                    source_name,
                    it["title"],
                    it["url"],
                    metrics,
                    max(20.0, base_score - idx * 1.5),
                    it["excerpt"],
                    dt,
                    lang,
                )
                if c:
                    results.append(c)
                    kept += 1
            log(f"수집 완료 [{source_name} RSS]: {kept}건")
        except Exception as exc:
            log(f"수집 건너뜀 [{source_name} RSS]: {exc}")
    return results


def collect_reddit_rss(now_utc: datetime) -> list[dict[str, Any]]:
    """Reddit RSS는 GitHub Actions IP에서 403/429가 날 수 있으므로 best-effort로 처리합니다."""
    results: list[dict[str, Any]] = []
    cutoff = now_utc - timedelta(hours=48)
    subreddits = ["LocalLLaMA", "technology", "gadgets", "singularity"]
    for sub in subreddits:
        rss_url = f"https://www.reddit.com/r/{sub}/top/.rss?t=day"
        try:
            xml_text = http_get_text(rss_url, timeout=10)
            entries = parse_feed_items(xml_text)
            kept = 0
            for idx, it in enumerate(entries[:6]):
                dt = parse_xml_datetime(it.get("published"))
                if dt and dt < cutoff:
                    continue
                metrics = f"Reddit r/{sub} 일간 상위 #{idx + 1}"
                c = make_candidate(
                    f"Reddit r/{sub}",
                    it["title"],
                    it["url"],
                    metrics,
                    max(30.0, 60.0 - idx * 3.0),
                    it["excerpt"],
                    dt,
                    "en",
                )
                if c:
                    results.append(c)
                    kept += 1
            log(f"수집 완료 [Reddit r/{sub} RSS]: {kept}건")
        except Exception as exc:
            log(f"수집 건너뜀 [Reddit r/{sub} RSS]: {exc}")
    return results


def gather_candidates(now_utc: datetime, excluded_urls: set[str]) -> list[dict[str, Any]]:
    pool: list[dict[str, Any]] = []
    pool.extend(collect_geeknews(now_utc))
    pool.extend(collect_hacker_news(now_utc))
    pool.extend(collect_github_trending(now_utc))
    pool.extend(collect_huggingface_papers())
    pool.extend(collect_lobsters())
    pool.extend(collect_devto())
    pool.extend(collect_rss_sources(now_utc))
    pool.extend(collect_reddit_rss(now_utc))

    seen_urls = set(excluded_urls)
    seen_titles: set[str] = set()
    deduped: list[dict[str, Any]] = []

    pool.sort(key=lambda x: x["score"], reverse=True)
    for item in pool:
        if item["url"] in seen_urls:
            continue
        tkey = re.sub(r"[^a-z0-9가-힣]+", "", item["title"].lower())
        if len(tkey) >= 12 and tkey in seen_titles:
            continue
        seen_urls.add(item["url"])
        if len(tkey) >= 12:
            seen_titles.add(tkey)
        deduped.append(item)

    # 소스 다양성을 유지하면서 상위 후보 최대 70개 선별
    source_counts: dict[str, int] = {}
    balanced: list[dict[str, Any]] = []
    overflow: list[dict[str, Any]] = []
    max_per_source = {
        "GeekNews": 12,
        "Hacker News": 16,
        "Show HN": 10,
        "GitHub": 10,
        "HuggingFace": 8,
        "Lobsters": 8,
        "DEV.to": 8,
        "Product Hunt": 8,
        "TechCrunch": 6,
        "The Verge": 6,
        "Ars Technica": 5,
        "디일렉": 5,
        "법률신문": 5,
        "특허뉴스": 5,
        "IPDaily": 5,
        "대한변리사회": 5,
        "지식재산처": 5,
        "IP-NAVI": 5,
        "IPWatchdog": 5,
        "IAM": 5,
        "ip fray": 5,
        "JUVE Patent": 5,
        "Managing IP": 5,
        "World IP Review": 5,
        "Patently-O": 5,
        "The IPKat": 5,
        "WIPO": 5,
        "USPTO": 5,
        "EPO": 5,
    }
    for item in deduped:
        src = item["source"]
        cap = max_per_source.get(src, 5)
        cnt = source_counts.get(src, 0)
        if cnt < cap:
            source_counts[src] = cnt + 1
            balanced.append(item)
        else:
            overflow.append(item)

    final_pool = (balanced + overflow)[:70]
    for idx, item in enumerate(final_pool, start=1):
        item["id"] = f"C{idx:03d}"
    log(f"중복 제거 후 최종 후보 풀: {len(final_pool)}건 (원본 수집: {len(pool)}건)")
    return final_pool


# ---------- 테마 휴리스틱 분류 (폴백/보강용) ----------
def classify_theme_heuristic(item: dict[str, Any]) -> tuple[str, str]:
    text = f"{item['title']} {item['excerpt']} {item['source']}".lower()
    if any(k in text for k in ["patent", "특허", "지식재산", "invention", "발명", "gadget", "가젯", "hardware", "device", "robot", "glasses", "product hunt", "ipwatchdog", "iam", "ip fray", "juve", "managing ip", "world ip review", "patently-o", "the ipkat", "wipo", "uspto", "epo"]):
        return "발명·특허·가젯", "고정"
    if any(k in text for k in ["stock", "ipo", "earnings", "valuation", "acquisition", "billion", "funding", "series ", "nvidia", "tsmc", "주가", "투자", "인수", "상장", "매출", "실적", "techcrunch"]):
        return "주가·기업비하인드", "고정"
    if any(k in text for k in ["llm", "ai ", "agent", "에이전트", "gpt", "gemini", "claude", "model", "neural", "transformer", "huggingface", "rag", "mcp", "paper", "인공지능"]):
        return "AI·에이전트", "고정"
    if item["source"].startswith("Reddit") or any(k in text for k in ["viral", "meme", "trend", "x.com", "twitter", "sns", "논란", "화제"]):
        return "SNS트렌드", "고정"
    return "Geek", "고정"


# ---------- Gemini 무료 텍스트 모델 호출 (tools 미사용) ----------
def build_llm_prompt(today_ko: str, today_iso: str, candidates: list[dict[str, Any]], excluded_titles: list[str]) -> str:
    compact_candidates = [
        {
            "id": c["id"],
            "source": c["source"],
            "title": c["title"],
            "excerpt": c["excerpt"][:200],
            "metrics": c["metrics"],
            "published": c["published"],
        }
        for c in candidates
    ]
    excluded_block = (
        "\n".join(f"- {t}" for t in excluded_titles[:120])
        if excluded_titles
        else "(이전 발행 이력 없음)"
    )

    return f"""당신은 IT·AI·Tech 전문 블로그 '까발뉴스(오늘까발스)' 수석 에디터입니다.
오늘은 {today_ko} ({today_iso})입니다.
아래 [수집 후보] JSON 목록은 방금 무료 공개 피드·API에서 직접 수집한 실제 최신 게시글들입니다.
검색 도구를 쓰지 말고, 오직 이 [수집 후보] 안에서만 중복 없고 바이럴/기술 가치가 높은 주제 정확히 {TARGET_COUNT}개를 고르세요.

[선정 기준]
1. 바이럴·논쟁성, 실질적 Pain Point 해결, 창의적 발명·특허·가젯(Show HN, Product Hunt 등), 주가·기업 이슈를 균형 있게 섞으세요.
2. 정치·종교·이념 논쟁 주제는 절대 제외하세요.
3. 아래 [기존 발행 제목]과 같거나 거의 중복되는 주제는 제외하세요.
4. 각 항목의 theme는 가능하면 고정 테마({", ".join(FIXED_THEMES)}) 중 하나를 사용하고, 정말 새로운 영역일 때만 신규 테마명을 만들고 type을 "신규"로 적으세요.
5. title은 한국 독자 시선을 끄는 자연스러운 한국어 블로그 제목으로 작성하세요.
6. summary는 2~3문장 한국어로 핵심 내용·왜 화제인지·기술적 포인트를 명쾌하게 정리하세요. (근거 없는 수치·과장 금지)
7. overview는 반드시 "안녕하세요 까발스 여러분,"으로 시작하는 오늘의 트렌드 2~3문장 총평(한국어)으로 작성하세요.
8. id는 반드시 [수집 후보]에 있는 정확한 "C001" 형식 ID만 사용하고, 같은 id를 두 번 고르지 마세요.

[기존 발행 제목]
{excluded_block}

[수집 후보]
{json.dumps(compact_candidates, ensure_ascii=False)}

[출력 JSON 스키마 — 반드시 JSON 객체 하나만 출력]
{{
  "overview": "안녕하세요 까발스 여러분, ...",
  "items": [
    {{
      "id": "C001",
      "theme": "AI·에이전트",
      "type": "고정",
      "title": "블로그 글감용 한국어 제목",
      "summary": "2~3문장 핵심 요약"
    }}
  ]
}}"""


def parse_retry_delay_seconds(err_body: str) -> float | None:
    try:
        data = json.loads(err_body)
        details = data.get("error", {}).get("details", [])
        for d in details:
            if isinstance(d, dict) and "retryDelay" in d:
                val = str(d["retryDelay"]).strip().rstrip("s")
                return float(val)
    except Exception:
        pass
    return None


def extract_json_object(raw_text: str) -> dict[str, Any]:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


def call_gemini_free(prompt: str) -> tuple[dict[str, Any] | None, str]:
    if not GEMINI_API_KEY:
        log("GEMINI_API_KEY가 비어 있어 무료 LLM 요약을 건너뛰고 피드 기반 기본 모드로 발행합니다.")
        return None, "feed-only"

    models_to_try: list[str] = []
    for m in [GEMINI_MODEL, *FALLBACK_MODELS]:
        if m and m not in models_to_try:
            models_to_try.append(m)

    payload_bytes = json.dumps(
        {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.35,
                "responseMimeType": "application/json",
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": GEMINI_API_KEY,
        "User-Agent": USER_AGENT,
    }

    for model in models_to_try:
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(model, safe='-._')}:generateContent"
        for attempt in range(1, 3):
            req = urllib.request.Request(endpoint, data=payload_bytes, headers=headers, method="POST")
            try:
                log(f"Gemini 무료 텍스트 호출 시도: model={model} (시도 {attempt}/2, tools=없음)")
                with urllib.request.urlopen(req, timeout=90) as resp:
                    resp_text = resp.read().decode("utf-8", errors="replace")
                outer = json.loads(resp_text)
                candidates = outer.get("candidates") or []
                if not candidates:
                    raise ValueError("응답 candidates가 비어 있습니다.")
                parts = candidates[0].get("content", {}).get("parts") or []
                text_out = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                parsed = extract_json_object(text_out)
                if not isinstance(parsed, dict) or not isinstance(parsed.get("items"), list):
                    raise ValueError("JSON 응답에 items 배열이 없습니다.")
                log(f"Gemini 호출 성공: model={model}, 선정 항목 {len(parsed['items'])}건")
                return parsed, model
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                # API 키가 혹시라도 포함될 경우 마스킹
                err_body = err_body.replace(GEMINI_API_KEY, "***")
                short_err = re.sub(r"\s+", " ", err_body)[:300]
                log(f"Gemini HTTP {exc.code} (model={model}): {short_err}")

                if exc.code == 429:
                    delay = parse_retry_delay_seconds(err_body)
                    if delay is not None and 0 < delay <= 20 and attempt == 1:
                        log(f"  ↳ {delay:.1f}초 후 동일 모델 재시도...")
                        time.sleep(delay + 1.0)
                        continue
                    # Limit=0 또는 일일/결제 쿼터 소진 시 즉시 다음 무료 모델로 폴백
                    break
                if exc.code in (500, 502, 503, 504) and attempt == 1:
                    time.sleep(3.0)
                    continue
                break
            except Exception as exc:
                log(f"Gemini 오류 (model={model}, 시도 {attempt}): {exc}")
                if attempt == 1:
                    time.sleep(2.0)
                    continue
                break

    log("사용 가능한 모든 Gemini 무료 모델 호출 실패 → 공개 피드 직접 수집 모드로 전환합니다.")
    return None, "feed-fallback"


# ---------- 최종 20건 조립 (검증된 URL·실제 정량근거 강제 유지) ----------
def build_edition(
    candidates: list[dict[str, Any]],
    llm_result: dict[str, Any] | None,
    mode_label: str,
    now_kst: datetime,
) -> tuple[str, list[dict[str, Any]]]:
    cand_map = {c["id"]: c for c in candidates}
    used_ids: set[str] = set()
    items: list[dict[str, Any]] = []

    if llm_result and isinstance(llm_result.get("items"), list):
        for raw in llm_result["items"]:
            if not isinstance(raw, dict):
                continue
            cid = str(raw.get("id") or "").strip()
            cand = cand_map.get(cid)
            if not cand or cid in used_ids:
                continue
            used_ids.add(cid)

            theme_raw = clean_text(str(raw.get("theme") or ""), 30)
            theme_raw = re.sub(r"^신규:\s*", "", theme_raw).strip()
            if not theme_raw:
                theme_raw, typ = classify_theme_heuristic(cand)
            else:
                typ_raw = str(raw.get("type") or "").strip()
                typ = "신규" if (typ_raw == "신규" or theme_raw not in FIXED_THEMES) else "고정"

            title = clean_text(str(raw.get("title") or cand["title"]), 120)
            summary = clean_text(str(raw.get("summary") or cand["excerpt"] or f"{cand['source']}에서 화제가 된 최신 기술 이슈입니다."), 360)

            items.append({
                "theme": theme_raw,
                "type": typ,
                "title": title,
                "summary": summary,
                "evidence": cand["metrics"],  # 항상 실제 수집 지표 사용
                "link": cand["url"],          # 항상 검증된 원본 Deep Link 사용
            })
            if len(items) >= TARGET_COUNT:
                break

    # 20건 미만이면 미사용 상위 후보로 자동 보충 (무료·무중단 보장)
    for cand in candidates:
        if len(items) >= TARGET_COUNT:
            break
        if cand["id"] in used_ids:
            continue
        used_ids.add(cand["id"])
        theme, typ = classify_theme_heuristic(cand)
        excerpt = cand["excerpt"] or f"{cand['source']} 커뮤니티에서 주목받은 최신 IT·AI 이슈입니다."
        items.append({
            "theme": theme,
            "type": typ,
            "title": cand["title"],
            "summary": clean_text(excerpt, 320),
            "evidence": cand["metrics"],
            "link": cand["url"],
        })

    overview = ""
    if llm_result and isinstance(llm_result.get("overview"), str):
        overview = sanitize_single_line(llm_result["overview"])
    if not overview:
        date_str = format_korean_date(now_kst)
        source_names = sorted({c["source"] for c in candidates if c["id"] in used_ids})
        src_preview = ", ".join(source_names[:5]) if source_names else "공개 IT 커뮤니티"
        if mode_label in ("feed-only", "feed-fallback"):
            overview = (
                f"안녕하세요 까발스 여러분, {date_str} 오늘까발스는 {src_preview} 등 무료 공개 피드에서 "
                f"직접 검증한 최신 화제 {len(items)}건을 모았습니다. (Gemini 무료 할당량 제한으로 원문 피드 큐레이션 모드로 발행되었습니다.)"
            )
        else:
            overview = (
                f"안녕하세요 까발스 여러분, {date_str} 오늘까발스입니다. "
                f"{src_preview} 등에서 확인된 최신 AI·개발·가젯 핵심 이슈 {len(items)}건을 검증된 링크와 실제 지표로 정리했습니다."
            )
    elif not overview.startswith("안녕하세요 까발스 여러분"):
        overview = f"안녕하세요 까발스 여러분, {overview}"

    return overview, items


def render_markdown(today_ko: str, today_iso: str, overview: str, items: list[dict[str, Any]]) -> str:
    lines = [
        "---",
        f"day: {today_ko}",
        f"date: {today_iso}",
        f'summary: "{sanitize_single_line(overview)}"',
        "---",
        "",
    ]
    for idx, it in enumerate(items, start=1):
        theme_label = f"신규: {it['theme']}" if it["type"] == "신규" else it["theme"]
        lines.extend([
            f"## {idx}. [{theme_label}] {sanitize_single_line(it['title'])}",
            f"- **요약**: {sanitize_single_line(it['summary'])}",
            f"- **정량근거**: {sanitize_single_line(it['evidence'])}",
            f"- **유형**: {it['type']}",
            f"- **링크**: {it['link']}",
            "",
        ])
    return "\n".join(lines).rstrip() + "\n"


def choose_output_path(days_dir: Path, today_iso: str) -> Path:
    candidate = days_dir / f"{today_iso}.md"
    if not candidate.exists():
        return candidate
    rev = 2
    while True:
        candidate = days_dir / f"{today_iso}-{rev}.md"
        if not candidate.exists():
            return candidate
        rev += 1


# ---------- manifest.json 재생성 (build_manifest.py 호환) ----------
def extract_yaml_field(yaml_text: str, key: str) -> str:
    lines = yaml_text.splitlines()
    pattern = re.compile(rf"^{re.escape(key)}\s*:\s*(.*)$")
    for i, line in enumerate(lines):
        m = pattern.match(line)
        if not m:
            continue
        val = m.group(1).strip()
        if val in ("|", ">", "|-", ">-", ""):
            buf = []
            for nxt in lines[i + 1:]:
                if re.match(r"^[A-Za-z0-9_-]+\s*:", nxt):
                    break
                if nxt.startswith((" ", "\t")):
                    buf.append(nxt.strip())
                elif nxt.strip() == "":
                    buf.append("")
                else:
                    break
            return re.sub(r"\s+", " ", " ".join(buf)).strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        return val.strip()
    return ""


def parse_md_meta(md_path: Path) -> dict[str, Any]:
    raw = md_path.read_text(encoding="utf-8-sig", errors="replace")
    text = raw.replace("\r\n", "\n").replace("\r", "\n").strip()

    day = ""
    date_val = ""
    summary = ""
    body = text

    fm = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", text, re.S)
    if fm:
        yaml_block = fm.group(1)
        body = text[fm.end():]
        day = extract_yaml_field(yaml_block, "day")
        date_val = extract_yaml_field(yaml_block, "date")
        summary = extract_yaml_field(yaml_block, "summary")

    base = md_path.stem
    if not date_val:
        dm = re.search(r"(\d{4}-\d{2}-\d{2})", base)
        date_val = dm.group(1) if dm else base
    if not day:
        dm = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", date_val)
        day = f"{dm.group(1)}년 {int(dm.group(2)):02d}월 {int(dm.group(3)):02d}일" if dm else base

    count = len(re.findall(r"^#{2,3}\s+(?:\*\*)?\d+\.", body, re.M))
    updated_at = datetime.fromtimestamp(md_path.stat().st_mtime, tz=KST).isoformat(timespec="seconds")

    return {
        "filename": md_path.name,
        "date": date_val,
        "day": day,
        "summary": summary,
        "count": count,
        "updatedAt": updated_at,
    }


def manifest_sort_key(entry: dict[str, Any]) -> tuple[int, str, int, str]:
    base = entry["filename"][:-3] if entry["filename"].lower().endswith(".md") else entry["filename"]
    m = re.match(r"^(\d{4}-\d{2}-\d{2})(?:-(\d+))?$", base)
    if m:
        return (1, m.group(1), int(m.group(2)) if m.group(2) else 1, entry["filename"])
    return (0, base, 0, entry["filename"])


def rebuild_manifest(days_dir: Path, manifest_path: Path) -> int:
    md_files = [p for p in days_dir.iterdir() if p.is_file() and p.suffix.lower() == ".md"]
    entries = [parse_md_meta(p) for p in md_files]
    entries.sort(key=manifest_sort_key, reverse=True)
    manifest_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log(f"manifest.json 갱신 완료: {manifest_path} (총 {len(entries)}개 파일)")
    return len(entries)


# ---------- data/notifications.json 갱신 (index.html 알람 벨 호환) ----------
def update_notifications(
    notif_path: Path,
    filename: str,
    today_iso: str,
    day_label: str,
    overview: str,
    item_count: int,
    mode_label: str,
    now_kst: datetime,
) -> None:
    notif_path.parent.mkdir(parents=True, exist_ok=True)
    existing: list[dict[str, Any]] = []
    if notif_path.exists():
        try:
            loaded = json.loads(notif_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, list):
                existing = loaded
        except Exception as exc:
            log(f"기존 notifications.json 파싱 실패(새 배열로 초기화): {exc}")

    day_key = filename[:-3] if filename.lower().endswith(".md") else filename
    notif_id = f"kabal-{day_key}-{now_kst.strftime('%Y%m%dT%H%M%S')}"
    if mode_label in ("feed-only", "feed-fallback"):
        msg = f"공개 피드 직접 수집으로 {item_count}개 주제가 발행되었습니다. (days/{filename})"
    else:
        msg = f"총 {item_count}개 주제가 days/{filename}에 발행되었습니다. ({mode_label})"

    new_item = {
        "id": notif_id,
        "date": today_iso,
        "day": day_label,
        "filename": filename,
        "title": f"오늘까발스 {day_label} 자동 발행 완료",
        "message": msg,
        "summary": overview[:240],
        "count": item_count,
        "source": "github-actions",
        "createdAt": now_kst.isoformat(timespec="seconds"),
        "url": f"./index.html?day={urllib.parse.quote(day_key)}",
    }

    merged = [new_item] + [
        n for n in existing if isinstance(n, dict) and n.get("id") != notif_id
    ]
    merged = merged[:MAX_NOTIFICATIONS]
    notif_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log(f"notifications.json 갱신 완료: {notif_path} (총 {len(merged)}건)")


def main() -> int:
    now_kst = datetime.now(KST)
    now_utc = now_kst.astimezone(timezone.utc)
    today_iso = now_kst.strftime("%Y-%m-%d")
    today_ko = format_korean_date(now_kst)

    DAYS_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    log(f"오늘까발스 무료 자동 발행 시작 (저장소 루트: {REPO_ROOT})")
    excluded_titles, excluded_urls = load_history(DAYS_DIR, MAX_HISTORY_FILES)
    log(f"중복 방지 이력 로드: 제목 {len(excluded_titles)}건, URL {len(excluded_urls)}건")

    candidates = gather_candidates(now_utc, excluded_urls)
    if not candidates:
        log("[오류] 모든 무료 공개 피드에서 후보를 1건도 수집하지 못했습니다.")
        return 1

    prompt = build_llm_prompt(today_ko, today_iso, candidates, excluded_titles)
    llm_result, mode_label = call_gemini_free(prompt)

    overview, items = build_edition(candidates, llm_result, mode_label, now_kst)
    if not items:
        log("[오류] 최종 발행 항목이 0건입니다.")
        return 1

    out_path = choose_output_path(DAYS_DIR, today_iso)
    day_label = today_ko if out_path.name == f"{today_iso}.md" else f"{today_ko} ({out_path.stem.split('-')[-1]}회차)"
    md_text = render_markdown(day_label, today_iso, overview, items)
    out_path.write_text(md_text, encoding="utf-8")
    log(f"마크다운 저장 완료: {out_path} ({len(items)}개 주제, 모드={mode_label})")

    rebuild_manifest(DAYS_DIR, MANIFEST_PATH)
    update_notifications(NOTIF_PATH, out_path.name, today_iso, day_label, overview, len(items), mode_label, now_kst)

    log(f"완료! 아카이브 직결 링크: {SITE_BASE_URL}/?day={out_path.stem}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
