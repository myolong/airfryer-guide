#!/usr/bin/env python3
"""src/ 의 메뉴(섹션)와 글을 읽어 docs/ 에 정적 사이트를 만든다.

사용법: python3 build.py
GitHub Pages 설정에서 main 브랜치의 /docs 폴더를 배포 대상으로 지정한다.

메뉴 하나 = src/sections/<id>/ 폴더 하나
  section.json  메뉴 제목·설명·표 컬럼·분류
  items.json    검색표 데이터 (name, cat, 컬럼 key들, guide=가이드 slug)
  guides/*.html 가이드 글 (맨 위 --- 사이에 title·description·order)
"""
import html
import json
import re
import shutil
from urllib.parse import quote
from datetime import date
from pathlib import Path

# ── 사이트 설정 (도메인·애드센스가 정해지면 여기만 바꾸고 다시 빌드) ──────────
SITE_URL = "https://salimdict.com"
CUSTOM_DOMAIN = "salimdict.com"
SITE_NAME = "살림컨닝"
SITE_TAGLINE = "신혼·자취 초보를 위한 살림 컨닝페이퍼"
CONTACT_EMAIL = "salimdict.help@gmail.com"  # 문의용 이메일 (본업과 분리된 주소)
ADSENSE_CLIENT = "ca-pub-5781805498180631"  # 예: "ca-pub-1234567890123456" → 광고 스크립트·ads.txt 생성
GOOGLE_VERIFICATION = ""  # 구글 서치 콘솔 HTML 태그의 content 값
NAVER_VERIFICATION = "b2c61341fb7e3eb907cd3b209bbc58fc0f7cee6e"  # 네이버 서치어드바이저 HTML 태그의 content 값
DAUM_VERIFICATION = "#DaumWebMasterTool:6892b89c5d12781fac611bab3bcf991a17a4f750f0c6a2658fc4033e5014fa44:LJPampnqaffzNtkuALZiYQ=="  # 다음 웹마스터도구 PIN 코드 (robots.txt 맨 아래에 들어감)
UPDATED = date.today().isoformat()
PRIVACY_FROM = "2026-12-23"  # 개인정보처리방침 시행일 (방침을 바꿀 때만 고침)
# ───────────────────────────────────────────────────────────────────────

ROOT = Path(__file__).parent
SRC = ROOT / "src"
OUT = ROOT / "docs"
BASE_PATH = re.sub(r"^https?://[^/]+", "", SITE_URL).rstrip("/")


def url(path):
    """사이트 내부 경로 (GitHub Pages 하위 경로 대응)."""
    return BASE_PATH + path


def esc(text):
    return html.escape(str(text), quote=True)



LASTMOD = {}  # 경로 → 수정일 (사이트맵 lastmod)


def date_line(pub, mod):
    if pub == mod:
        return f'<p class="meta">작성 <time datetime="{pub}">{pub}</time></p>'
    return f'<p class="meta">작성 <time datetime="{pub}">{pub}</time> · 최종 수정 <time datetime="{mod}">{mod}</time></p>'


# ── 글별 날짜 (src/dates.json) ─────────────────────────────────────────
# 원본 파일 내용이 바뀐 날만 '수정일'이 바뀐다. 빌드할 때마다 모든 글이 오늘 날짜가 되지 않게 하려는 것.
# 처음 보는 파일은 git 기록(처음 커밋한 날 / 마지막 커밋한 날)으로 채운다.
DATES_FILE = SRC / "dates.json"
_dates = json.loads(DATES_FILE.read_text(encoding="utf-8")) if DATES_FILE.exists() else {}


def _git_dates(rel):
    import subprocess
    try:
        out = subprocess.run(["git", "log", "--follow", "--format=%cs", "--", rel], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout.split()
        dirty = subprocess.run(["git", "diff", "--quiet", "HEAD", "--", rel], cwd=ROOT).returncode != 0
    except Exception:
        return UPDATED, UPDATED
    if not out:
        return UPDATED, UPDATED
    return out[-1], (UPDATED if dirty else out[0])


def page_dates(*files):
    """원본 파일들의 (작성일, 수정일). 여러 파일이면 가장 이른 작성일, 가장 늦은 수정일."""
    import hashlib
    pubs, mods = [], []
    for f in files:
        f = Path(f)
        if not f.exists():
            continue
        rel = f.relative_to(ROOT).as_posix()
        h = hashlib.md5(f.read_bytes()).hexdigest()
        rec = _dates.get(rel)
        if rec is None:
            pub, mod = _git_dates(rel)
            rec = _dates[rel] = {"published": pub, "modified": mod, "hash": h}
        elif rec["hash"] != h:
            rec.update(modified=UPDATED, hash=h)
        pubs.append(rec["published"])
        mods.append(rec["modified"])
    if not mods:
        return UPDATED, UPDATED
    return min(pubs), max(mods)


def save_dates():
    DATES_FILE.write_text(json.dumps(dict(sorted(_dates.items())), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ── 자주 묻는 질문 → FAQPage 구조화 데이터 ────────────────────────────────
def faq_ld(body):
    """본문의 <h2>자주 묻는 질문</h2> 아래 h3(질문)·다음 내용(답)을 FAQPage로 만든다."""
    m = re.search(r"<h2[^>]*>\s*자주 묻는 질문\s*</h2>(.*?)(?=<h2|\Z)", body, re.S)
    if not m:
        return None
    pairs = re.findall(r"<h3[^>]*>(.*?)</h3>(.*?)(?=<h3|\Z)", m.group(1), re.S)

    def text(s):
        return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()

    qa = [{"@type": "Question", "name": text(q), "acceptedAnswer": {"@type": "Answer", "text": text(a)}}
          for q, a in pairs if text(q) and text(a)]
    return {"@type": "FAQPage", "mainEntity": qa} if qa else None


# ── 관련 공식 자료 (출처 링크) ─────────────────────────────────────────────────────
def sources_html(sources):
    """sources: [(이름, 주소), ...] → 출처 목록 HTML."""
    if not sources:
        return ""
    lis = "".join(
        f'<li><a href="{esc(u)}" target="_blank" rel="noopener">{esc(n)}</a></li>' for n, u in sources
    )
    return f'<section class="sources"><h2>관련 공식 자료</h2><ul>{lis}</ul></section>'


def parse_sources(value):
    """앞머리 한 줄 'sources: 이름 | 주소 ; 이름 | 주소' 를 목록으로."""
    out = []
    for part in (value or "").split(";"):
        if "|" in part:
            n, u = part.split("|", 1)
            out.append((n.strip(), u.strip()))
    return out


# 컨닝 시리즈 (푸터 한 줄)
SERIES = [
    ("살림컨닝", "https://salimdict.com"),
    ("첫직장컨닝", "https://firstjobdict.co.kr"),
    ("양식컨닝", "https://formcunning.co.kr"),
]


# 컨닝 시리즈 바로가기 (로고 줄 오른쪽 카드 버튼, 다른 시리즈 사이트로 이동)
SERIES_BAR = [
    ("살림컨닝", "https://salimdict.com", "살림 꿀팁", "#2f8a4f", "salim"),
    ("첫직장컨닝", "https://firstjobdict.co.kr", "월급·회사생활", "#7a44c2", "firstjob"),
    ("양식컨닝", "https://formcunning.co.kr", "A4 업무 양식", "#e2543b", "form"),
]


def series_bar():
    items = []
    for name, href, desc, color, icon in SERIES_BAR:
        if name == SITE_NAME:
            continue
        img = f'<img src="{url("/assets/series/" + icon + ".svg")}" alt="" width="22" height="22">'
        items.append(f'<a class="sb-item" style="--c:{color}" href="{href}/">{img}<b>{esc(name)}</b>'
                     f'<small>{esc(desc)}</small><i aria-hidden="true">→</i></a>')
    return ('<nav class="series-bar" aria-label="컨닝 시리즈">'
            '<span class="sb-label">컨닝 시리즈</span>' + "".join(items) + '</nav>')

# 쉬는 시간 쪽지: 푸터 바로 위, 운영 중인 미니게임 연결. 본문 안에는 넣지 않음. 인쇄 시 숨김.
# 게임이 늘면 GAMES에 (이름, 주소, 한 줄 설명, 아이콘 파일명) 추가. 아이콘은 src/assets/series/에.
GAMES = [
    ("냥이 꼬리기차", "https://nyangtrain.com/", "아기냥이를 모아 가장 긴 기차 만들기", "nyangtrain"),
    ("붕어빵 사장님", "https://myolong.github.io/haru/", "반죽 붓고, 팥 넣고, 뒤집어서 가게 키우기", "bungeo"),
    ("주차의 신", "https://myolong.github.io/parking/", "지하주차장 남은 한 칸에 한 번에 쏙 넣기", "parking"),
]

def game_note():
    cards = []
    for name, href, desc, icon in GAMES:
        img = f'<img src="{url("/assets/series/" + icon + ".svg")}" alt="" width="52" height="52">'
        cards.append(f'<a class="nt-game" href="{href}" target="_blank" rel="noopener">{img}'
                     f'<span class="t"><strong>{esc(name)}</strong><small>{esc(desc)}</small></span>'
                     '<span class="go">놀러 가기 →</span></a>')
    return ('<aside class="nt-note" aria-label="쉬는 시간 미니게임"><div class="wrap"><div class="nt-paper">'
            '<p class="nt-head"><span class="k">쉬는 시간 쪽지</span><strong>머리 식힐 땐 게임 한 판</strong>'
            '<small>무료 · 설치·가입 없이 휴대폰과 PC에서 바로</small></p>'
            '<div class="nt-games">' + "".join(cards) + '</div></div></div></aside>')

def series_line():
    parts = []
    for name, href in SERIES:
        if name == SITE_NAME:
            parts.append(f'<strong class="current" aria-current="page">{esc(name)}</strong>')
        else:
            parts.append(f'<a href="{href}/">{esc(name)}</a>')
    return '<p class="series-links">컨닝 시리즈: ' + " · ".join(parts) + "</p>"

def read_guides(folder, section_id):
    guides = []
    for f in sorted(folder.glob("*.html")):
        raw = f.read_text(encoding="utf-8")
        _, front, body = raw.split("---", 2)
        meta = {}
        for line in front.strip().splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        guides.append({
            "slug": f.stem,
            "file": f,
            "sources": parse_sources(meta.get("sources")),
            "section": section_id,
            "path": f"/{section_id}/{f.stem}/",
            "title": meta["title"],
            "description": meta["description"],
            "answer": meta.get("answer", ""),
            "order": int(meta.get("order", 99)),
            "body": body.strip().replace('href="/', f'href="{BASE_PATH}/'),
        })
    return sorted(guides, key=lambda g: g["order"])


def read_sections():
    sections = []
    for d in sorted((SRC / "sections").iterdir()):
        if not (d / "section.json").exists():
            continue
        s = json.loads((d / "section.json").read_text(encoding="utf-8"))
        s["id"] = d.name
        s["path"] = f"/{d.name}/"
        s["items"] = json.loads((d / "items.json").read_text(encoding="utf-8"))
        s["guides"] = read_guides(d / "guides", d.name) if (d / "guides").exists() else []
        sections.append(s)
    return sorted(sections, key=lambda s: s["order"])


# 첫 화면·전체 메뉴 묶음 순서. 새 메뉴는 section.json "sub"에 이 중 하나를 넣는다.
SUBGROUPS = [
    ("요리·음식", "cook", ["조리 시간표", "비율·계량", "재료 고르기·보관", "제철·명절"]),
    ("생활·살림", "life", ["정리·수납", "청소·세탁", "쓰레기 버리기", "집 관리·이사"]),
]


def grouped(sections):
    """[(대분류, 앵커, [(소분류, [메뉴…])…])…] — 소분류 안은 section order 순."""
    known = {sub for _, _, subs in SUBGROUPS for sub in subs}
    for s in sections:
        if s.get("sub") not in known:
            raise SystemExit(f"section.json sub 값 확인 필요: {s['path']} → {s.get('sub')}")
    return [
        (g, anchor, [(sub, [s for s in sections if s["sub"] == sub]) for sub in subs])
        for g, anchor, subs in SUBGROUPS
    ]


def layout(*, title, description, path, body, sections, json_ld=None, page_title=None, noindex=False):
    canonical = SITE_URL + path
    full_title = page_title or f"{title} | {SITE_NAME}"
    head_extra = []
    if noindex:
        head_extra.append('<meta name="robots" content="noindex">')
    if GOOGLE_VERIFICATION:
        head_extra.append(f'<meta name="google-site-verification" content="{esc(GOOGLE_VERIFICATION)}">')
    if NAVER_VERIFICATION:
        head_extra.append(f'<meta name="naver-site-verification" content="{esc(NAVER_VERIFICATION)}">')
    if ADSENSE_CLIENT:
        head_extra.append(
            f'<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={esc(ADSENSE_CLIENT)}" crossorigin="anonymous"></script>'
        )
    if json_ld:
        head_extra.append(
            '<script type="application/ld+json">' + json.dumps(json_ld, ensure_ascii=False) + "</script>"
        )
    panel = "".join(
        f'<div class="am-group"><p class="am-title">{esc(g)}</p>'
        + "".join(
            f'<p class="am-sub">{esc(sub)}</p><ul>'
            + "".join(
                f'<li><a href="{url(s["path"])}"{" aria-current=\"page\"" if path.startswith(s["path"]) else ""}>'
                f'<span aria-hidden="true">{esc(s["icon"])}</span>{esc(s["short"])}</a></li>'
                for s in items
            )
            + "</ul>"
            for sub, items in subs
        )
        + "</div>"
        for g, _, subs in grouped(sections)
    )
    nav = (
        f'<details class="allmenu"><summary>☰ 전체 메뉴</summary><div class="am-panel">{panel}</div></details>'
        + "".join(f'<a class="grp-link" href="{url("/")}#{a}">{esc(g)}</a>' for g, a, _ in SUBGROUPS)
    )
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(full_title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{esc(canonical)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{esc(SITE_NAME)}">
<meta property="og:title" content="{esc(full_title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{esc(canonical)}">
<meta property="og:locale" content="ko_KR">
<meta property="og:image" content="{SITE_URL}/assets/og.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{esc(SITE_NAME)} - {esc(SITE_TAGLINE)}">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#eef2ec">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Gowun+Batang:wght@400;700&family=Gowun+Dodum&family=Nanum+Pen+Script&display=swap">
<link rel="icon" href="{url('/favicon.ico') + '?v=2'}" sizes="48x48">
<link rel="icon" href="{url('/assets/favicon.svg') + '?v=2'}" type="image/svg+xml">
<link rel="apple-touch-icon" href="{url('/assets/apple-touch-icon.png') + '?v=2'}">
<link rel="stylesheet" href="{url('/assets/style.css')}">
<link rel="alternate" type="application/rss+xml" title="{esc(SITE_NAME)}" href="{url('/rss.xml')}">
{chr(10).join(head_extra)}
</head>
<body>
<header class="site-header">
  <div class="wrap">
    <a class="logo" href="{url('/')}"><img src="{url('/assets/favicon.svg') + '?v=2'}" alt="" width="30" height="30">{esc(SITE_NAME)}</a>
    <div class="head-side"><span class="tagline">{esc(SITE_TAGLINE)}</span>{series_bar()}</div>
  </div>
  <nav class="menu" aria-label="메뉴"><div class="wrap">{nav}</div></nav>
</header>
<main class="wrap">
{body}
</main>
{game_note()}
<footer class="site-footer">
  <div class="wrap">
    <p>이 사이트의 정보는 일반적인 상황을 기준으로 한 참고용입니다. 제품 설명서와 지자체 안내 등 공식 정보가 있다면 그쪽을 우선해 주세요.</p>
    <p class="footer-links">
      <a href="{url('/about/')}">사이트 소개</a> ·
      <a href="{url('/privacy/')}">개인정보처리방침</a> ·
      <a href="{url('/contact/')}">문의</a>
    </p>
    {series_line()}
    <p>© {date.today().year} {esc(SITE_NAME)}</p>
  </div>
</footer>
</body>
</html>
"""


def write(path, content):
    target = OUT / path.lstrip("/")
    if path.endswith("/"):
        target = target / "index.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def guide_cards(guides):
    return "\n".join(
        f'<li><a href="{url(g["path"])}"><strong>{esc(g["title"])}</strong>'
        f'<span>{esc(g["description"])}</span></a></li>'
        for g in guides
    )


def section_cards(sections):
    return "\n".join(
        f'<li><a href="{url(s["path"])}"><strong><span class="icon" aria-hidden="true">{esc(s["icon"])}</span>{esc(s["title"])}</strong>'
        f'<span>{esc(s["card"])}</span></a></li>'
        for s in sections
    )


def item_rows(section):
    guides = {g["slug"] for g in section["guides"]}
    rows = []
    for item in section["items"]:
        cells = []
        for col in section["columns"]:
            value = esc(item.get(col["key"], ""))
            if col["key"] == "name":
                if item.get("guide") in guides:
                    value = f'<a href="{url("/" + section["id"] + "/" + item["guide"] + "/")}">{value}</a>'
                if item.get("cat"):
                    value += f'<span class="cat-tag">{esc(item["cat"])}</span>'
                if item.get("photo"):
                    # 사진은 바로 보이지 않게 접어 두고, 눌러야 펼쳐진다 (출처 표기 포함)
                    value += (
                        f'<details class="photo"><summary>사진 보기</summary>'
                        f'<img src="{url("/" + section["id"] + "/photos/" + item["photo"])}" alt="{esc(item["name"])} 사진" loading="lazy">'
                        f'<small>{esc(item.get("credit", ""))}</small></details>'
                    )
                cells.append(f'<td class="food">{value}</td>')
            else:
                cls = "num" if col.get("num") else "tip" if col.get("tip") else "text"
                cells.append(f'<td class="{cls}" data-label="{esc(col["label"])}">{value}</td>')
        search = "|".join([item.get("name", "")] + item.get("aka", []))
        rows.append(f'<tr data-cat="{esc(item.get("cat", ""))}" data-name="{esc(search)}">' + "".join(cells) + "</tr>")
    return "\n".join(rows)


def month_data(sections):
    """홈 '이달의 살림' 칸에 쓸 월별 제철 품목과 할 일."""
    seasonal = next((s for s in sections if s["id"] == "seasonal"), None)
    crops = {str(m): [] for m in range(1, 13)}
    if seasonal:
        for item in seasonal["items"]:
            for a in item.get("aka", []):
                if re.fullmatch(r"\d{1,2}월", a):
                    crops[a[:-1]].append(item["name"])
    todo = json.loads((SRC / "monthly.json").read_text(encoding="utf-8"))
    todo = {m: [[t, text, url(path) if path else ""] for t, text, path in rows] for m, rows in todo.items()}
    return {"crops": crops, "todo": todo, "seasonal": url("/seasonal/")}


def month_html(data, m):
    crops = "".join(f"<li>{esc(c)}</li>" for c in data["crops"][str(m)])
    todo = "".join(
        f'<li><b>{esc(t)}</b>' + (f'<a href="{esc(link)}">{esc(text)}</a>' if link else f"<span>{esc(text)}</span>") + "</li>"
        for t, text, link in data["todo"][str(m)]
    )
    return f"""
<div class="month-grid" id="month" data-month="{m}">
  <section class="month-card">
    <p class="month-num"><span id="m-num">{m}</span><small>월</small></p>
    <h2>지금 맛있는 제철</h2>
    <ul class="crops" id="m-crops">{crops}</ul>
    <a class="more" id="m-more" href="{data['seasonal']}?q={m}월">{m}월 제철 전체 보기</a>
  </section>
  <section class="todo-card">
    <h2>이번 달에 해 두면 좋은 살림</h2>
    <ul id="m-todo">{todo}</ul>
  </section>
</div>"""


def search_index(sections):
    """홈 통합 검색용 인덱스: 모든 메뉴의 표 항목."""
    rows = []
    for s in sections:
        guides = {g["slug"] for g in s["guides"]}
        cols = [c for c in s["columns"] if c["key"] != "name"][:2]
        for item in s["items"]:
            summary = " · ".join(f'{c["label"]} {item[c["key"]]}' for c in cols if item.get(c["key"]))
            link = s["path"] + item["guide"] + "/" if item.get("guide") in guides else s["path"] + "?q=" + item["name"]
            rows.append({"n": item["name"], "k": item.get("aka", []), "s": s["short"], "d": summary, "u": url(link)})
    return rows


def build_home(sections):
    data = month_data(sections)
    blocks = "\n".join(
        f'<section class="tile-group" id="{anchor}"><h2>{esc(g)}</h2>'
        + "".join(
            f'<h3 class="tile-sub">{esc(sub)}</h3><ul class="tiles">'
            + "".join(
                f'<li><a href="{url(s["path"])}" title="{esc(s["title"])}"><span class="ti" aria-hidden="true">{esc(s["icon"])}</span>'
                f'<b>{esc(s["short"])}</b></a></li>'
                for s in items
            )
            + "</ul>"
            for sub, items in subs
        )
        + "</section>"
        for g, anchor, subs in grouped(sections)
    )
    # 메뉴마다 돌아가며 하나씩 골라 홈 가이드 목록이 한 메뉴에 쏠리지 않게 한다.
    picked, depth = [], 0
    while len(picked) < 12 and any(len(s["guides"]) > depth for s in sections):
        picked += [s["guides"][depth] for s in sections if len(s["guides"]) > depth]
        depth += 1
    all_guides = picked[:12]
    body = f"""
<section class="home-search">
  <h1>살림하다 막힐 때 꺼내 보는 컨닝페이퍼</h1>
  <label class="gsearch">
    <span class="sr-only">전체 메뉴에서 찾기</span>
    <input id="gq" type="search" placeholder="음식, 얼룩, 쓰레기 이름으로 찾기" autocomplete="off" data-index="{url('/search.json')}">
  </label>
  <ul class="gresults" id="gresults" hidden></ul>
  <p class="gempty" id="gempty" hidden>찾는 항목이 없어요. 짧게 한 단어로 검색해 보세요.</p>
</section>
{month_html(data, date.today().month)}
<div class="tile-cols">
{blocks}
</div>
{tip_box()}
<section class="menu-list guides-list">
  <h2>살림 가이드</h2>
  <ul>
{"".join(f'<li><a href="{url(g["path"])}"><strong>{esc(g["title"])}</strong></a></li>' for g in all_guides)}
  </ul>
</section>
<script type="application/json" id="month-data">{json.dumps(data, ensure_ascii=False)}</script>
<script src="{url('/assets/home.js')}" defer></script>
"""
    json_ld = {"@context": "https://schema.org", "@graph": [
        {"@type": "WebSite", "@id": SITE_URL + "/#site", "name": SITE_NAME, "url": SITE_URL + "/", "inLanguage": "ko",
         "description": SITE_TAGLINE, "publisher": {"@id": SITE_URL + "/#org"}},
        org_ld(),
    ]}
    write("/", layout(
        title=SITE_NAME, page_title=f"{SITE_NAME} - {SITE_TAGLINE}",
        description=f"{SITE_TAGLINE}. " + ", ".join(s["short"] for s in sections) + " 정보를 검색표와 가이드로 한눈에 정리했습니다.",
        path="/", body=body, sections=sections, json_ld=json_ld,
    ))
    (OUT / "search.json").write_text(json.dumps(search_index(sections), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def build_section(section, sections):
    chips = "".join(
        f'<button type="button" class="chip" data-cat="{esc(c)}">{esc(c)}</button>' for c in section.get("categories", [])
    )
    chip_row = (
        f'<div class="chips" role="group" aria-label="분류"><button type="button" class="chip is-on" data-cat="">전체</button>{chips}</div>'
        if chips else ""
    )
    head = "".join(f"<th>{esc(c['label'])}</th>" for c in section["columns"])
    guides_html = (
        f'<section class="guides-block"><h2>{esc(section["short"])} 가이드</h2><ul class="cards">\n{guide_cards(section["guides"])}\n</ul></section>'
        if section["guides"] else ""
    )
    body = f"""
<nav class="crumbs" aria-label="위치"><a href="{url('/')}">홈</a> › {esc(section['group'])}</nav>
<section class="hero">
  <h1>{esc(section['title'])}</h1>
  <p>{esc(section['intro'])}</p>
  <label class="search">
    <span class="sr-only">검색</span>
    <input id="q" type="search" placeholder="{esc(section['placeholder'])}" autocomplete="off">
  </label>
  {chip_row}
</section>

<section aria-label="{esc(section['title'])}">
  <div class="table-wrap">
    <table class="food-table" id="food-table">
      <thead><tr>{head}</tr></thead>
      <tbody>
{item_rows(section)}
      </tbody>
    </table>
  </div>
  <p class="empty" id="empty" hidden>찾는 항목이 없어요. 다른 이름으로 검색해 보세요.</p>
  <p class="note">{esc(section.get('note', ''))}</p>
  <p class="disclaimer">{esc(section['disclaimer'])}</p>
</section>
{guides_html}
<script src="{url('/assets/app.js')}" defer></script>
"""
    sdir = SRC / "sections" / section["id"]
    LASTMOD[section["path"]] = page_dates(sdir / "section.json", sdir / "items.json", *[g["file"] for g in section["guides"]])[1]
    write(section["path"], layout(
        title=section["title"], page_title=f"{section['page_title']} | {SITE_NAME}",
        description=section["description"], path=section["path"], body=body, sections=sections,
        json_ld=breadcrumbs([("홈", "/"), (section["title"], section["path"])]),
    ))

    guides = section["guides"]
    for i, g in enumerate(guides):
        pub, mod = page_dates(g["file"])
        LASTMOD[g["path"]] = mod
        related = [guides[(i + k) % len(guides)] for k in (1, 2, 3) if len(guides) > k]
        related_html = (
            f'<h2>함께 보면 좋은 가이드</h2><ul class="cards">\n{guide_cards(related)}\n</ul>' if related else ""
        )
        body = f"""
<nav class="crumbs" aria-label="위치"><a href="{url('/')}">홈</a> › <a href="{url(section['path'])}">{esc(section['title'])}</a></nav>
<article class="article">
  <h1>{esc(g['title'])}</h1>
  {date_line(pub, mod)}
  {answer_box(g.get('answer'))}
  {g['body']}
  {sources_html(g['sources'])}
  <p class="disclaimer">{esc(section['disclaimer'])}</p>
</article>
<aside class="related">
  {related_html}
  <p><a class="btn" href="{url(section['path'])}">{esc(section['title'])} 전체 보기</a></p>
</aside>
"""
        ld = breadcrumbs([("홈", "/"), (section["title"], section["path"]), (g["title"], g["path"])])
        ld = {"@context": "https://schema.org", "@graph": [
            {
                "@type": "Article", "headline": g["title"], "description": g["description"],
                **({"abstract": g["answer"]} if g.get("answer") else {}),
                "datePublished": pub, "dateModified": mod, "inLanguage": "ko", "mainEntityOfPage": SITE_URL + g["path"],
                "author": {"@type": "Organization", "name": SITE_NAME, "url": SITE_URL + "/"},
                "publisher": {"@type": "Organization", "name": SITE_NAME, "url": SITE_URL + "/"},
            },
            ld,
        ]}
        faq = faq_ld(g["body"])
        if faq:
            ld["@graph"].append(faq)
        write(g["path"], layout(title=g["title"], description=g["description"], path=g["path"], body=body, sections=sections, json_ld=ld))


def answer_box(text):
    """글 맨 위 '핵심 답' 상자. AI 답변·검색 요약이 첫 문단을 가장 많이 인용하므로 숫자가 든 답을 먼저 보여 준다."""
    if not text:
        return ""
    return f'<p class="answer"><span class="answer-tag">핵심 답</span> {esc(text)}</p>'


TIP_SUBJECT = "[살림 꿀팁] "
TIP_BODY = """분야(요리·청소·빨래·정리 등):

꿀팁 내용:

해 보니 어땠는지(언제, 어떤 상황에서):

사이트에 실릴 때 쓸 닉네임(안 적으면 '독자'로 표시):

※ 사진을 붙이신다면 직접 찍은 사진만 보내 주세요.
"""


def tip_mailto():
    """꿀팁 보내기 메일 링크. 제목과 본문 양식을 미리 채워 둔다."""
    return f"mailto:{CONTACT_EMAIL}?subject={quote(TIP_SUBJECT)}&body={quote(TIP_BODY)}"


def tip_box():
    return f"""<section class="tip-box" id="send-tip">
  <h2>내 살림 꿀팁 보내기</h2>
  <p>직접 해 보고 효과를 본 살림 요령이 있나요? 메일로 보내 주시면 읽어 보고, 확인된 꿀팁은 모아서 '독자 꿀팁'으로 소개할게요.</p>
  <p class="tip-actions"><a class="btn" href="{esc(tip_mailto())}">메일로 꿀팁 보내기</a> <a href="{url('/tips/')}">보내는 법과 싣는 기준</a></p>
  <p class="tip-mail">메일 앱이 안 열리면 <b>{esc(CONTACT_EMAIL)}</b> 로 보내 주세요.</p>
</section>"""


def org_ld():
    return {
        "@type": "Organization", "@id": SITE_URL + "/#org", "name": SITE_NAME, "url": SITE_URL + "/",
        "logo": SITE_URL + "/assets/icon-512.png", "email": CONTACT_EMAIL, "description": SITE_TAGLINE,
    }


def breadcrumbs(trail):
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": name, "item": SITE_URL + path}
            for i, (name, path) in enumerate(trail)
        ],
    }


def build_static_pages(sections):
    contact_line = (
        f'<p>이메일: <a href="mailto:{esc(CONTACT_EMAIL)}">{esc(CONTACT_EMAIL)}</a></p>'
        if CONTACT_EMAIL else "<p>이메일: 준비 중입니다.</p>"
    )
    menu_list = "".join(f'<li><a href="{url(s["path"])}">{esc(s["title"])}</a></li>' for s in sections)
    pages = {
        "/about/": ("사이트 소개", f"{SITE_NAME}은 신혼·자취를 시작한 살림 초보가 매번 검색하던 정보를 검색표와 가이드로 정리한 생활 정보 사이트입니다.", f"""
<h1>사이트 소개</h1>
<p>살림을 처음 시작하면 "고구마는 에어프라이어에 몇 분이었지?", "잡곡밥은 물을 얼마나 넣지?" 같은 걸 매번 검색하게 됩니다. {esc(SITE_NAME)}은 그런 정보를 한곳에 모아, 항목 이름만 입력하면 바로 확인할 수 있도록 만든 사이트입니다.</p>
<h2>제공하는 메뉴</h2>
<ul>{menu_list}</ul>
<p>메뉴는 하나씩 깊이를 더해 가며 늘리고 있습니다.</p>
<h2>콘텐츠를 만드는 기준</h2>
<ul>
  <li><strong>바로 쓸 수 있는 숫자부터.</strong> 온도·시간·비율·보관 기간처럼 살림하다 막히는 순간에 필요한 답을 표 맨 앞에 둡니다.</li>
  <li><strong>공식 자료 우선.</strong> 법령, 정부·공공기관 안내(환경부, 식품의약품안전처, 지자체 등), 제조사 설명서를 먼저 확인하고, 가이드 아래에 참고한 공식 자료를 링크합니다.</li>
  <li><strong>일반 가정 기준.</strong> 가정용 기기와 흔한 집 구조를 기준으로 정리하고, 제품·지역마다 달라지는 부분은 본문에 따로 표시합니다.</li>
  <li><strong>안전이 먼저.</strong> 세제 혼합, 불·전기, 식중독처럼 위험이 있는 내용은 주의할 점을 함께 적습니다.</li>
  <li><strong>상품 추천 없음.</strong> 특정 상품이나 브랜드를 추천하지 않고, 필요한 물건은 종류와 규격으로만 안내합니다.</li>
</ul>
<h2>검수와 업데이트</h2>
<p>모든 가이드에는 처음 올린 날짜와 마지막으로 고친 날짜를 표시합니다. 제철 정보는 달마다, 분리배출·공과금처럼 제도가 바뀌는 내용은 바뀐 사실을 확인하는 대로 고칩니다. 독자 제보로 고친 내용도 같은 방식으로 반영합니다.</p>
<h2>누가, 어떻게 만드나요</h2>
<p>{esc(SITE_NAME)}은 살림을 직접 하면서 막혔던 질문을 모아 개인이 운영하는 사이트입니다. 글 하나를 올릴 때는 다음 순서를 거칩니다.</p>
<ol>
  <li>사람들이 실제로 검색하는 질문(예: "냉동만두 에어프라이어 몇 분")을 고릅니다.</li>
  <li>정부·공공기관 안내, 법령, 제조사 설명서에서 기준이 되는 숫자와 방법을 확인합니다.</li>
  <li>글 맨 위에 질문에 대한 <strong>핵심 답</strong>을 숫자와 함께 먼저 적고, 아래에 표·순서·주의할 점·자주 묻는 질문을 붙입니다.</li>
  <li>참고한 공식 자료를 글 아래 '관련 공식 자료'에 링크하고, 작성일과 수정일을 표시합니다.</li>
</ol>
<h2>인용과 출처 표기</h2>
<p>{esc(SITE_NAME)}의 표와 가이드는 블로그, 커뮤니티, AI 답변 등에서 자유롭게 인용해도 됩니다. 인용할 때는 해당 페이지 주소를 출처로 남겨 주세요. 사이트 전체 목록은 <a href="{url('/llms.txt')}">llms.txt</a>에서 한 번에 볼 수 있습니다.</p>
<h2>정보 이용 시 참고사항</h2>
<p>표와 가이드의 내용은 일반적인 가정 환경을 기준으로 한 참고값입니다. 제품마다, 지역마다 다를 수 있으니 제조사 설명서나 지자체 안내 같은 공식 정보가 있다면 그 내용을 우선해 주세요. 음식은 속까지 충분히 익었는지 꼭 확인해 주세요.</p>
<h2>오류 제보</h2>
<p>잘못된 정보나 추가했으면 하는 항목이 있다면 <a href="{url('/contact/')}">문의 페이지</a>로 알려 주세요. 확인 후 반영하겠습니다.</p>
"""),
        "/privacy/": ("개인정보처리방침", f"{SITE_NAME}의 개인정보처리방침입니다. 수집하는 정보, 쿠키와 광고, 이용자의 권리를 안내합니다.", f"""
<h1>개인정보처리방침</h1>
<p>{esc(SITE_NAME)}(이하 '사이트')는 이용자의 개인정보를 중요하게 생각하며, 관련 법령을 준수합니다. 이 방침은 {PRIVACY_FROM}부터 적용됩니다.</p>
<h2>1. 수집하는 개인정보</h2>
<p>사이트는 회원가입 기능이 없으며, 이용자가 직접 입력하는 개인정보를 수집하지 않습니다. 이메일로 문의하시는 경우 답변을 위해 보내 주신 이메일 주소와 문의 내용만을 이용하며, 답변 완료 후 지체 없이 파기합니다.</p>
<p>'내 살림 꿀팁 보내기'로 꿀팁을 보내시는 경우 이메일 주소, 꿀팁 내용, 적어 주신 닉네임과 사진을 받습니다. 꿀팁이 사이트에 실릴 때는 닉네임과 꿀팁 내용(사진을 보내신 경우 사진 포함)만 공개되며, 이메일 주소는 공개하지 않습니다. 싣지 않기로 한 꿀팁은 검토가 끝나면 지체 없이 파기하고, 실린 꿀팁은 삭제를 요청하시면 바로 내립니다.</p>
<h2>2. 자동으로 수집되는 정보</h2>
<p>사이트 이용 과정에서 접속 기록, 브라우저 종류, 방문 페이지 등의 정보가 웹 서버 또는 분석·광고 도구에 의해 자동으로 생성·수집될 수 있습니다. 이 정보는 개인을 식별하지 않는 통계 목적으로만 이용됩니다.</p>
<h2>3. 쿠키와 광고</h2>
<p>사이트는 Google 애드센스를 포함한 제3자 광고 서비스를 이용할 수 있습니다. Google을 비롯한 제3자 공급업체는 쿠키를 사용하여 이용자의 이 사이트 또는 다른 웹사이트 방문 기록을 바탕으로 광고를 게재합니다. Google은 광고 쿠키를 사용하여 이용자가 이 사이트나 다른 사이트를 방문한 기록에 따라 맞춤 광고를 제공할 수 있습니다.</p>
<p>이용자는 <a href="https://adssettings.google.com" rel="nofollow noopener" target="_blank">Google 광고 설정</a>에서 맞춤 광고를 해제할 수 있으며, <a href="https://www.aboutads.info" rel="nofollow noopener" target="_blank">www.aboutads.info</a>에서 제3자 공급업체의 맞춤 광고용 쿠키 사용을 해제할 수 있습니다. 또한 브라우저 설정에서 쿠키 저장을 거부할 수 있으나, 이 경우 일부 기능 이용에 제한이 있을 수 있습니다.</p>
<h2>4. 개인정보의 제3자 제공</h2>
<p>사이트는 이용자의 개인정보를 제3자에게 제공하지 않습니다. 다만 법령에 따라 요구되는 경우는 예외로 합니다.</p>
<h2>5. 이용자의 권리</h2>
<p>이용자는 언제든지 문의 시 제공한 개인정보의 열람, 정정, 삭제를 요청할 수 있으며, <a href="{url('/contact/')}">문의 페이지</a>의 연락처로 요청하시면 지체 없이 처리합니다.</p>
<h2>6. 방침의 변경</h2>
<p>이 방침이 변경되는 경우 사이트에 게시하여 알립니다.</p>
"""),
        "/tips/": ("내 살림 꿀팁 보내기", f"{SITE_NAME}에 직접 해 본 살림 꿀팁을 보내는 방법과, 받은 꿀팁을 사이트에 싣는 기준을 안내합니다.", f"""
<h1>내 살림 꿀팁 보내기</h1>
<p>{esc(SITE_NAME)}의 표와 가이드는 공식 자료를 기준으로 만들지만, 살림을 오래 한 분들이 몸으로 익힌 요령은 공식 자료에 잘 나오지 않습니다. 그런 꿀팁을 메일로 받아, 확인을 거쳐 '독자 꿀팁'으로 모아 소개하려고 합니다.</p>
<p><a class="btn" href="{esc(tip_mailto())}">메일로 꿀팁 보내기</a></p>
<p>메일 앱이 열리지 않으면 <b>{esc(CONTACT_EMAIL)}</b> 로 제목에 [살림 꿀팁]을 붙여 보내 주세요.</p>
<h2>이렇게 적어 주세요</h2>
<ul>
  <li>분야: 요리, 청소, 빨래, 정리, 보관, 분리배출 등</li>
  <li>꿀팁 내용: 무엇을, 어떻게 하는지 순서대로</li>
  <li>해 보니 어땠는지: 어떤 상황에서 써 봤고, 무엇이 달라졌는지</li>
  <li>닉네임: 사이트에 실릴 때 쓸 이름. 적지 않으면 '독자'로 표시합니다.</li>
</ul>
<p>사진이 있으면 이해가 훨씬 쉽습니다. 다만 직접 찍은 사진만 보내 주세요. 다른 사이트나 SNS에서 가져온 사진은 실을 수 없습니다.</p>
<h2>싣는 기준</h2>
<ul>
  <li>집에서 따라 할 수 있고, 다른 분이 해 봐도 같은 결과가 나올 만한 것</li>
  <li>안전한 것: 세제를 섞거나 불·전기를 위험하게 쓰는 방법, 음식을 덜 익히는 방법은 싣지 않습니다.</li>
  <li>특정 상품이나 가게를 홍보하는 내용은 싣지 않습니다.</li>
  <li>공식 안내와 다른 내용이라면 공식 기준을 함께 적거나 싣지 않을 수 있습니다.</li>
</ul>
<p>읽기 쉽게 문장을 조금 다듬을 수 있고, 모든 꿀팁이 실리지는 않습니다. 꿀팁이 어느 정도 모이면 '독자 꿀팁' 메뉴를 따로 열 예정입니다.</p>
<h2>개인정보</h2>
<p>보내 주신 이메일 주소는 사이트에 공개하지 않고, 꿀팁 확인과 답장에만 씁니다. 실린 꿀팁을 내리고 싶으시면 같은 메일로 알려 주세요. 자세한 내용은 <a href="{url('/privacy/')}">개인정보처리방침</a>에 있습니다.</p>
"""),
        "/contact/": ("문의", f"{SITE_NAME}에 오류 제보, 항목 추가 요청, 기타 문의를 보내는 방법을 안내합니다.", f"""
<h1>문의</h1>
<p>정보 오류 제보, 추가했으면 하는 항목, 기타 문의는 아래 이메일로 보내 주세요. 보통 2~3일 안에 답변드립니다.</p>
<h2>오류를 제보하실 때</h2>
<ul>
  <li>해당 페이지 주소나 메뉴 이름</li>
  <li>잘못된 부분과 바른 내용(근거가 되는 공식 안내나 설명서가 있다면 함께)</li>
  <li>사용하신 기기 종류나 사는 지역(지역·제품마다 달라지는 내용인 경우)</li>
</ul>
<p>확인된 오류는 바로 고치고, 페이지의 수정 날짜를 바꿔 반영 여부를 알 수 있게 합니다.</p>
<h2>이런 문의는 답변이 어려워요</h2>
<p>특정 상품 추천, 광고·제휴 제안에 대한 개별 답변은 하지 않을 수 있습니다.</p>
<p>직접 해 본 살림 요령을 나누고 싶으시면 <a href="{url('/tips/')}">내 살림 꿀팁 보내기</a>를 이용해 주세요.</p>
{contact_line}
<p>문의 시 받은 이메일 주소는 답변에만 사용하며, 자세한 내용은 <a href="{url('/privacy/')}">개인정보처리방침</a>을 참고해 주세요.</p>
"""),
    }
    for path, (title, desc, body) in pages.items():
        ld = None
        if path == "/about/":
            ld = {"@context": "https://schema.org", "@graph": [
                {"@type": "AboutPage", "name": title, "url": SITE_URL + path, "description": desc, "inLanguage": "ko",
                 "about": {"@id": SITE_URL + "/#org"}},
                org_ld(),
            ]}
        write(path, layout(title=title, description=desc, path=path, body=body, sections=sections, json_ld=ld))

    write("/404.html", layout(
        title="페이지를 찾을 수 없습니다", description="요청하신 페이지를 찾을 수 없습니다.", path="/404.html",
        body=f'<h1>페이지를 찾을 수 없습니다</h1><p>주소가 바뀌었거나 삭제된 페이지입니다.</p><p><a class="btn" href="{url("/")}">홈으로 가기</a></p>',
        sections=sections, noindex=True,
    ))


# AI 검색·답변 서비스 크롤러. 모두 허용한다는 것을 이름으로 적어 둔다.
AI_BOTS = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User",
           "PerplexityBot", "Perplexity-User", "Google-Extended", "Applebot-Extended", "Bingbot", "Yeti"]


def llms_txt(sections):
    """AI가 사이트 구성을 한 번에 파악하도록 돕는 /llms.txt (llmstxt.org 형식)."""
    out = [f"# {SITE_NAME}", "", f"> {SITE_TAGLINE}. 살림 초보가 매번 검색하는 온도·시간·비율·보관 기간·버리는 법을 검색표와 가이드로 정리한 한국어 생활 정보 사이트입니다.", ""]
    out += [
        "- 모든 가이드는 첫 문단에 숫자가 든 '핵심 답'을 두고, 아래에 표·순서·자주 묻는 질문·참고한 공식 자료(정부·공공기관·제조사)를 붙입니다.",
        "- 특정 상품이나 브랜드를 추천하지 않습니다. 각 글에 작성일과 최종 수정일을 표시합니다.",
        f"- 인용할 때는 해당 페이지 주소를 출처로 남겨 주세요. 오류 제보: {CONTACT_EMAIL}",
        "",
    ]
    for s in sections:
        out.append(f"## {s['title']}")
        out.append("")
        out.append(f"- [{s['title']}]({SITE_URL}{s['path']}): {s['description']}")
        for g in s["guides"]:
            out.append(f"- [{g['title']}]({SITE_URL}{g['path']}): {g.get('answer') or g['description']}")
        out.append("")
    out += ["## 사이트 정보", "", f"- [사이트 소개]({SITE_URL}/about/): 운영 원칙, 검수와 업데이트 방식", f"- [문의]({SITE_URL}/contact/)", f"- [내 살림 꿀팁 보내기]({SITE_URL}/tips/): 독자 꿀팁을 받는 방법과 싣는 기준", ""]
    return "\n".join(out)


def build_meta_files(sections):
    guides = [g for s in sections for g in s["guides"]]
    paths = ["/"] + [s["path"] for s in sections] + [g["path"] for g in guides] + ["/about/", "/privacy/", "/contact/", "/tips/"]
    entries = "\n".join(f"  <url><loc>{SITE_URL}{p}</loc><lastmod>{LASTMOD.get(p, max(LASTMOD.values(), default=UPDATED))}</lastmod></url>" for p in paths)
    (OUT / "sitemap.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{entries}\n</urlset>\n',
        encoding="utf-8",
    )
    items = "\n".join(
        f"<item><title>{esc(x['title'])}</title><link>{SITE_URL}{x['path']}</link>"
        f"<guid>{SITE_URL}{x['path']}</guid><description>{esc(x['description'])}</description></item>"
        for x in sections + guides
    )
    (OUT / "rss.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel><title>{esc(SITE_NAME)}</title>'
        f"<link>{SITE_URL}/</link><description>{esc(SITE_TAGLINE)}</description><language>ko</language>\n"
        f"{items}\n</channel></rss>\n",
        encoding="utf-8",
    )
    robots = "".join(f"User-agent: {b}\n" for b in AI_BOTS) + "Allow: /\n\nUser-agent: *\nAllow: /\n\n"
    robots += f"Sitemap: {SITE_URL}/sitemap.xml\n"
    if DAUM_VERIFICATION:
        robots += f"\n{DAUM_VERIFICATION}\n"
    (OUT / "robots.txt").write_text(robots, encoding="utf-8")
    (OUT / "llms.txt").write_text(llms_txt(sections), encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    if CUSTOM_DOMAIN:
        (OUT / "CNAME").write_text(CUSTOM_DOMAIN + "\n", encoding="utf-8")
    if ADSENSE_CLIENT:
        pub = ADSENSE_CLIENT.replace("ca-", "")
        (OUT / "ads.txt").write_text(f"google.com, {pub}, DIRECT, f08c47fec0942fa0\n", encoding="utf-8")


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    shutil.copytree(SRC / "assets", OUT / "assets")
    shutil.copy(SRC / "assets" / "favicon.ico", OUT / "favicon.ico")  # 검색엔진이 찾는 기본 위치
    # 검색엔진 인증 파일처럼 사이트 루트에 그대로 둘 파일
    for f in (SRC / "root").glob("*"):
        shutil.copy(f, OUT / f.name)
    sections = read_sections()
    build_home(sections)
    for s in sections:
        build_section(s, sections)
        photos = SRC / "sections" / s["id"] / "photos"
        if photos.exists():
            shutil.copytree(photos, OUT / s["id"] / "photos")
    build_static_pages(sections)
    build_meta_files(sections)
    save_dates()
    total = sum(len(s["guides"]) for s in sections)
    print(f"built {len(sections)} sections, {total} guides → {OUT}")


if __name__ == "__main__":
    main()
