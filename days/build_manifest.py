r"""days/ 폴더의 실제 .md 파일을 스캔해 days/manifest.json을 자동 생성합니다.

사용법:
  1) kabalstory 저장소 루트에서 실행: python build_manifest.py
  2) days 폴더 안에서 실행:           python build_manifest.py
  3) 특정 폴더 지정 실행 (Windows 예): python build_manifest.py "C:\Users\LG\Downloads\days"
"""

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))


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


def parse_md_meta(md_path: Path) -> dict:
    raw = md_path.read_text(encoding="utf-8-sig", errors="replace")
    text = raw.replace("\r\n", "\n").replace("\r", "\n").strip()

    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) > 2 and lines[-1].strip() == "```":
            text = "\n".join(lines[1:-1]).strip()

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
        if dm:
            day = f"{dm.group(1)}년 {int(dm.group(2)):02d}월 {int(dm.group(3)):02d}일"
        else:
            day = base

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


def sort_key(entry: dict):
    base = entry["filename"][:-3] if entry["filename"].lower().endswith(".md") else entry["filename"]
    m = re.match(r"^(\d{4}-\d{2}-\d{2})(?:-(\d+))?$", base)
    if m:
        return (1, m.group(1), int(m.group(2)) if m.group(2) else 1, entry["filename"])
    return (0, base, 0, entry["filename"])


def resolve_days_dir() -> Path:
    if len(sys.argv) > 1:
        return Path(sys.argv[1]).expanduser().resolve()
    cwd = Path.cwd()
    if (cwd / "days").is_dir():
        return cwd / "days"
    return cwd


def main() -> int:
    days_dir = resolve_days_dir()
    if not days_dir.is_dir():
        print(f"[오류] 폴더를 찾을 수 없습니다: {days_dir}", file=sys.stderr)
        return 1

    md_files = sorted(
        [p for p in days_dir.iterdir() if p.is_file() and p.suffix.lower() == ".md"],
        key=lambda p: p.name,
    )
    entries = [parse_md_meta(p) for p in md_files]
    entries.sort(key=sort_key, reverse=True)

    out_path = days_dir / "manifest.json"
    out_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[완료] {out_path} 생성됨 (총 {len(entries)}개 .md 파일 반영)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
