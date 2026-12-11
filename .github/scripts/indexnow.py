#!/usr/bin/env python3
"""IndexNow 자동 제출 (Bing·네이버·얀덱스 등 IndexNow 참여 검색엔진).

main에 머지되면 GitHub Pages 배포가 끝날 때까지 기다린 뒤,
sitemap.xml에서 새로 생긴 주소와 lastmod가 바뀐 주소만 골라 IndexNow로 보낸다.
(구글은 IndexNow를 받지 않으므로 사이트맵으로 계속 간다.)

환경 변수
  SITE_HOST     예: salimdict.com
  INDEXNOW_KEY  사이트 루트의 {key}.txt 와 같은 값
  SITEMAP_PATH  저장소 안 sitemap.xml 경로 (docs/sitemap.xml 또는 sitemap.xml)
  SITE_ROOT     저장소 안 사이트 루트 ("docs" 또는 "") — HTML 변경 감지용
  WATCH_HTML    "1"이면 바뀐 .html 파일 중 사이트맵에 있는 주소도 보냄 (빌드 없는 사이트용)
  BEFORE, AFTER 비교할 커밋 (push 이벤트의 before / sha)
  SUBMIT_ALL    "1"이면 사이트맵의 모든 주소를 보냄 (수동 실행용)
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

HOST = os.environ["SITE_HOST"]
KEY = os.environ["INDEXNOW_KEY"]
SITEMAP = os.environ["SITEMAP_PATH"]
ROOT = os.environ.get("SITE_ROOT", "").strip("/")
WATCH_HTML = os.environ.get("WATCH_HTML") == "1"
BEFORE = os.environ.get("BEFORE", "")
AFTER = os.environ.get("AFTER", "HEAD")
SUBMIT_ALL = os.environ.get("SUBMIT_ALL") == "1"
BASE = f"https://{HOST}"
KEY_URL = f"{BASE}/{KEY}.txt"


def git(*args):
    r = subprocess.run(["git", *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def sitemap_at(rev):
    text = git("show", f"{rev}:{SITEMAP}")
    return None if text is None else parse_sitemap(text)


def file_to_url(path):
    if ROOT:
        if not path.startswith(ROOT + "/"):
            return None
        path = path[len(ROOT) + 1:]
    if path == "index.html":
        return BASE + "/"
    if path.endswith("/index.html"):
        return f"{BASE}/{path[:-len('index.html')]}"
    return f"{BASE}/{path}"


def is_valid_before():
    return BEFORE and not re.fullmatch(r"0+", BEFORE) and git("cat-file", "-e", BEFORE + "^{commit}") is not None


def pick_urls():
    after = sitemap_at(AFTER) or {}
    if SUBMIT_ALL:
        return sorted(after)
    if not is_valid_before():
        print("비교할 이전 커밋이 없어 이번에는 보내지 않습니다.")
        return []
    before = sitemap_at(BEFORE) or {}
    urls = {u for u, m in after.items() if u not in before or before[u] != m}
    if WATCH_HTML:
        changed = git("diff", "--name-only", "--diff-filter=AM", BEFORE, AFTER) or ""
        for f in changed.splitlines():
            if f.endswith(".html"):
                u = file_to_url(f)
                if u in after:
                    urls.add(u)
    return sorted(urls)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "indexnow-ping", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace").strip()


def parse_sitemap(text):
    entries = {}
    for block in re.findall(r"<url>(.*?)</url>", text, re.S):
        loc = re.search(r"<loc>\s*(.*?)\s*</loc>", block, re.S)
        mod = re.search(r"<lastmod>\s*(.*?)\s*</lastmod>", block, re.S)
        if loc:
            entries[loc.group(1).replace("&amp;", "&")] = mod.group(1) if mod else ""
    return entries


def wait_for_deploy():
    """배포된 사이트의 키 파일과 sitemap.xml이 이번 커밋과 같아질 때까지 최대 15분 기다린다."""
    want = sitemap_at(AFTER) or {}
    sitemap_changed = SUBMIT_ALL or not is_valid_before() or (sitemap_at(BEFORE) or {}) != want
    if not sitemap_changed:
        time.sleep(180)  # 사이트맵이 그대로면 Pages 배포 시간만큼 기다린다
    deadline = time.time() + 15 * 60
    while time.time() < deadline:
        try:
            t = int(time.time())
            if fetch(f"{KEY_URL}?t={t}") == KEY and (
                    not sitemap_changed or parse_sitemap(fetch(f"{BASE}/sitemap.xml?t={t}")) == want):
                return True
            print("  배포 대기 중… (사이트맵이 아직 예전 것)")
        except Exception as e:  # 아직 배포 전이면 키 파일이 404
            print(f"  배포 대기 중… ({e})")
        time.sleep(30)
    return False


def main():
    urls = pick_urls()
    if not urls:
        print("새로 생기거나 바뀐 주소가 없습니다.")
        return
    print(f"보낼 주소 {len(urls)}개:")
    for u in urls:
        print("  " + u)
    if not wait_for_deploy():
        print("::warning::15분 안에 배포된 사이트에서 키 파일을 확인하지 못해 보내지 않았습니다.")
        return
    time.sleep(30)  # CDN 반영 여유
    for i in range(0, len(urls), 10000):
        body = json.dumps({"host": HOST, "key": KEY, "keyLocation": KEY_URL, "urlList": urls[i:i + 10000]}).encode()
        req = urllib.request.Request("https://api.indexnow.org/indexnow", data=body,
                                     headers={"Content-Type": "application/json; charset=utf-8"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                print(f"IndexNow 응답 {r.status} (200·202면 접수됨)")
        except urllib.error.HTTPError as e:
            print(f"::error::IndexNow 응답 {e.code}: {e.read().decode('utf-8', 'replace')[:300]}")
            sys.exit(1)


if __name__ == "__main__":
    main()
