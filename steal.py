#!/usr/bin/env python3
"""
steal — 웹페이지 주소를 넣으면 그 페이지가 불러오는 모든 소스를
(HTML·CSS·JS·이미지·폰트 등) 통째로 긁어서 ~/Desktop/assets 에 저장한다.

의존성 없음(순수 표준 라이브러리). 단일 페이지만 긁는다(크롤링 X).

사용법:
    python3 steal.py https://example.com
    python3 steal.py https://example.com --out ~/내폴더
"""

import argparse
import gzip
import os
import re
import sys
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse, unquote
from urllib.request import Request, urlopen

# ── 터미널 색 ──────────────────────────────────────────────
class C:
    R = "\033[0m"; B = "\033[1m"; DIM = "\033[2m"
    GRN = "\033[32m"; YEL = "\033[33m"; RED = "\033[31m"
    CYN = "\033[36m"; MAG = "\033[35m"

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/126.0 Safari/537.36")

# 소스로 취급할 태그/속성
ASSET_ATTRS = {
    "link":   ["href"],
    "script": ["src"],
    "img":    ["src", "data-src"],
    "source": ["src"],
    "video":  ["src", "poster"],
    "audio":  ["src"],
    "embed":  ["src"],
    "object": ["data"],
    "iframe": ["src"],
    "track":  ["src"],
    "input":  ["src"],
}
CSS_URL_RE = re.compile(r"""url\(\s*['"]?([^'")]+?)['"]?\s*\)""", re.I)
IMPORT_RE  = re.compile(r"""@import\s+['"]([^'"]+)['"]""", re.I)


class AssetParser(HTMLParser):
    """HTML에서 소스 URL과 <base href>, 인라인 CSS를 뽑아낸다."""
    def __init__(self):
        super().__init__()
        self.urls = set()
        self.links = set()      # <a href> — 크롤링용 페이지 링크
        self.base = None
        self._in_style = False
        self._in_title = False
        self.title = ""
        self.style_blobs = []

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == "base" and d.get("href"):
            self.base = d["href"]
        if tag == "a" and d.get("href"):
            self.links.add(d["href"])
        if tag == "style":
            self._in_style = True
        if tag == "title":
            self._in_title = True
        # srcset 처리 (img/source)
        for key in ("srcset", "data-srcset"):
            if key in d and d[key]:
                for part in d[key].split(","):
                    u = part.strip().split(" ")[0]
                    if u:
                        self.urls.add(u)
        # 일반 속성
        for attr in ASSET_ATTRS.get(tag, []):
            if d.get(attr):
                self.urls.add(d[attr])
        # 인라인 style 속성
        if d.get("style"):
            self.style_blobs.append(d["style"])

    def handle_endtag(self, tag):
        if tag == "style":
            self._in_style = False
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_style:
            self.style_blobs.append(data)
        if self._in_title:
            self.title += data


def fetch(url, timeout=25):
    """URL을 바이트로 가져온다. gzip/deflate 자동 해제."""
    req = Request(url, headers={
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Encoding": "gzip, deflate",
    })
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        ctype = resp.headers.get("Content-Type") or ""
        if enc == "gzip":
            raw = gzip.decompress(raw)
        elif enc == "deflate":
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                raw = zlib.decompress(raw, -zlib.MAX_WBITS)
        return raw, ctype


def local_path(out_dir, url):
    """URL을 로컬 저장 경로로 변환. 도메인 폴더 밑에 경로 구조 보존."""
    p = urlparse(url)
    path = unquote(p.path)
    if not path or path.endswith("/"):
        path += "index.html"
    # 쿼리스트링이 있으면 파일명에 살짝 반영(충돌 방지)
    if p.query:
        root, ext = os.path.splitext(path)
        safe_q = re.sub(r"[^a-zA-Z0-9_-]", "_", p.query)[:40]
        path = f"{root}__{safe_q}{ext}"
    parts = [seg for seg in path.split("/") if seg not in ("", ".", "..")]
    return os.path.join(out_dir, p.netloc, *parts)


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


# 확장자·Content-Type → 한글 카테고리
CATEGORIES = {
    "이미지": {"png", "jpg", "jpeg", "gif", "webp", "svg", "ico", "bmp",
             "avif", "apng", "tiff"},
    "오디오": {"mp3", "wav", "ogg", "oga", "m4a", "aac", "flac", "opus", "weba"},
    "동영상": {"mp4", "webm", "mov", "avi", "mkv", "m4v", "flv", " mpg", "mpeg"},
    "폰트":  {"woff", "woff2", "ttf", "otf", "eot"},
    "스타일": {"css"},
    "스크립트": {"js", "mjs"},
}
_CTYPE_MAP = [("image/", "이미지"), ("audio/", "오디오"), ("video/", "동영상"),
              ("font/", "폰트"), ("text/css", "스타일"),
              ("javascript", "스크립트")]


def categorize(url, ctype=""):
    """자산을 한글 카테고리로 분류. (이미지/오디오/동영상/폰트/스타일/스크립트/기타)"""
    ext = os.path.splitext(urlparse(url).path)[1].lower().lstrip(".").strip()
    for cat, exts in CATEGORIES.items():
        if ext in exts:
            return cat
    ct = (ctype or "").lower()
    for needle, cat in _CTYPE_MAP:
        if needle in ct:
            return cat
    return "기타"


def safe_name(text, fallback="site"):
    """사이트 타이틀을 폴더명으로 쓸 수 있게 정리."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    text = re.sub(r'[/\\:*?"<>|]', "", text)   # 파일명 금지문자 제거
    text = text[:50].strip().rstrip(".")
    return text or fallback


def unique_path(path):
    """이름 충돌 시 뒤에 -1, -2 를 붙여 겹치지 않게."""
    if not os.path.exists(path):
        return path
    root, ext = os.path.splitext(path)
    i = 1
    while os.path.exists(f"{root}-{i}{ext}"):
        i += 1
    return f"{root}-{i}{ext}"


def sorted_path(out_dir, title, url, ctype):
    """--sort 모드: (타이틀)카테고리 폴더 안에 파일명만으로 저장."""
    cat = categorize(url, ctype)
    fname = os.path.basename(urlparse(url).path) or "index"
    fname = unquote(fname.split("?")[0]) or "index"
    folder = os.path.join(out_dir, f"{title}{cat}")
    return unique_path(os.path.join(folder, fname))


# 크롤링 때 페이지로 취급하지 않을(따라가지 않을) 확장자
NON_PAGE_EXT = {
    "png", "jpg", "jpeg", "gif", "webp", "svg", "ico", "bmp", "avif",
    "mp3", "wav", "ogg", "m4a", "aac", "flac", "mp4", "webm", "mov", "mkv",
    "css", "js", "mjs", "json", "xml", "rss", "pdf", "zip", "gz", "tar",
    "woff", "woff2", "ttf", "otf", "eot", "dmg", "exe", "csv", "txt",
}


def is_page_link(link_url, start_netloc):
    """크롤링해서 따라갈 만한 '같은 도메인의 HTML 페이지' 링크인지."""
    p = urlparse(link_url)
    if p.scheme not in ("http", "https"):
        return False
    if p.netloc != start_netloc:          # 외부 도메인으로 안 나감
        return False
    ext = os.path.splitext(p.path)[1].lower().lstrip(".")
    if ext in NON_PAGE_EXT:               # 이미지·pdf 등은 페이지 아님
        return False
    return True


def strip_frag(u):
    """#앵커 제거 — 같은 페이지 중복 크롤링 방지."""
    return u.split("#", 1)[0]


SITEMAP_LOC_RE = re.compile(r"<loc>\s*(.*?)\s*</loc>", re.I | re.S)


def discover_sitemap(start_url, netloc, limit=1000):
    """robots.txt + sitemap.xml 을 읽어 같은 도메인의 모든 페이지 URL을 모은다.
    사이트가 스스로 공개한 목록만 사용 (추측·스캔 안 함)."""
    scheme = urlparse(start_url).scheme or "https"
    root = f"{scheme}://{netloc}"
    sitemaps = []

    # 1) robots.txt 안의 Sitemap: 줄
    try:
        raw, _ = fetch(root + "/robots.txt", timeout=15)
        for line in raw.decode("utf-8", "replace").splitlines():
            if line.lower().startswith("sitemap:"):
                sitemaps.append(line.split(":", 1)[1].strip())
    except Exception:
        pass
    # 2) 기본 위치도 시도
    sitemaps.append(root + "/sitemap.xml")

    pages = []
    done = set()
    def walk(sm_url, depth=0):
        if depth > 3 or sm_url in done or len(pages) >= limit:
            return
        done.add(sm_url)
        try:
            raw, _ = fetch(sm_url, timeout=20)
        except Exception:
            return
        for loc in SITEMAP_LOC_RE.findall(raw.decode("utf-8", "replace")):
            loc = loc.strip()
            if not loc:
                continue
            if loc.split("?")[0].lower().endswith(".xml"):
                walk(loc, depth + 1)          # sitemap 인덱스 → 하위 sitemap
            elif urlparse(loc).netloc == netloc and len(pages) < limit:
                pages.append(loc)
    for sm in sitemaps:
        walk(sm)

    # 중복 제거(순서 유지)
    seen_p, uniq = set(), []
    for p in pages:
        if p not in seen_p:
            seen_p.add(p); uniq.append(p)
    return uniq


# sw.js precache 항목의 url 값 (Workbox/Vite-PWA 형태)
SW_URL_RE = re.compile(r'(?:\burl|"url")\s*:\s*"([^"]+)"')
SW_EXT_RE = re.compile(
    r'"([A-Za-z0-9_\-./%]+\.(?:webp|png|jpe?g|gif|svg|ico|avif|otf|ttf|'
    r'woff2?|eot|json|js|css|mp3|wav|webmanifest|html|htm))"', re.I)


def discover_sw(start_url, netloc, limit=3000):
    """서비스워커(sw.js)의 precache manifest 를 읽어 캐시 대상 URL을 전부 모은다.
    PWA 앱은 sitemap 이 없어도 이 목록에 자산 전체가 들어있다."""
    scheme = urlparse(start_url).scheme or "https"
    root = f"{scheme}://{netloc}"

    # registerSW.js 에서 실제 sw 경로 찾기 (없으면 /sw.js 기본)
    sw_paths = []
    try:
        raw, _ = fetch(root + "/registerSW.js", timeout=15)
        m = re.search(r'register\(\s*[\'"]([^\'"]+)[\'"]',
                      raw.decode("utf-8", "replace"))
        if m:
            sw_paths.append(m.group(1))
    except Exception:
        pass
    for cand in ("/sw.js", "/service-worker.js"):
        if cand not in sw_paths:
            sw_paths.append(cand)

    found, done = [], set()
    for sp in sw_paths:
        sw_url = urljoin(root + "/", sp)
        if sw_url in done:
            continue
        done.add(sw_url)
        try:
            raw, _ = fetch(sw_url, timeout=20)
        except Exception:
            continue
        text = raw.decode("utf-8", "replace")
        for rel in SW_URL_RE.findall(text):
            found.append(rel)
        for rel in SW_EXT_RE.findall(text):
            found.append(rel)

    # 절대경로화 + 같은 도메인만 + 중복 제거
    seen_u, uniq = set(), []
    for rel in found:
        absu = urljoin(root + "/", rel)
        if urlparse(absu).netloc != netloc:
            continue
        if absu not in seen_u and len(uniq) < limit:
            seen_u.add(absu); uniq.append(absu)
    return uniq


def collect_from_css(css_text, css_url, seen, add):
    """CSS 안의 url()·@import 를 따라가 폰트/이미지/서브 CSS까지 수집."""
    for m in CSS_URL_RE.findall(css_text):
        if m.startswith("data:"):
            continue
        add(urljoin(css_url, m))
    for m in IMPORT_RE.findall(css_text):
        add(urljoin(css_url, m))


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


def print_help():
    print(f"""
{C.B}{C.MAG}🕵  steal{C.R} {C.DIM}— 웹페이지의 모든 소스를 훔쳐 로컬에 저장{C.R}

{C.B}쓰는 법{C.R}
  {C.CYN}steal <주소>{C.R}                    그 페이지의 모든 소스를 긁는다
  {C.CYN}steal <주소> --out <폴더>{C.R}       저장 폴더 지정
  {C.CYN}steal <주소> -j <숫자>{C.R}          동시 다운로드 수 조절

{C.B}옵션{C.R}
  {C.YEL}--out{C.R}       저장 폴더            {C.DIM}(기본: ~/Desktop/assets){C.R}
  {C.YEL}-j, --jobs{C.R}  동시 다운로드 수      {C.DIM}(기본: 8){C.R}
  {C.YEL}-s, --sort{C.R}  종류별 폴더로 나눠 저장 {C.DIM}((타이틀)이미지/오디오/동영상 …){C.R}
  {C.YEL}-p, --photos{C.R} 미디어만 가져오기      {C.DIM}(사진·gif·비디오·오디오, CSS·JS·폰트 제외){C.R}
  {C.YEL}-c, --crawl{C.R} 내부 링크 따라 여러 페이지 {C.DIM}(같은 도메인만){C.R}
  {C.YEL}--depth{C.R}     크롤링 깊이            {C.DIM}(기본: 2){C.R}
  {C.YEL}--max{C.R}       크롤링 최대 페이지 수   {C.DIM}(기본: 50){C.R}
  {C.YEL}--only{C.R}      특정 확장자만 긁기      {C.DIM}(예: --only pdf,zip,mp3){C.R}
  {C.YEL}--sitemap, -sm{C.R} 사이트의 모든 페이지 긁기 {C.DIM}(robots.txt+sitemap.xml 활용){C.R}
  {C.YEL}--sw{C.R}        PWA 앱 자산 전체 긁기   {C.DIM}(서비스워커 sw.js precache 활용){C.R}
  {C.YEL}help{C.R}        이 도움말 보기

{C.B}예시{C.R}
  {C.DIM}$ steal python.org{C.R}
  {C.DIM}$ steal https://naver.com --out ~/디자인참고{C.R}
  {C.DIM}$ steal example.com -j 16{C.R}
  {C.DIM}$ steal naver.com --sort        # 종류별 폴더로 정리{C.R}
  {C.DIM}$ steal example.com -c --depth 2 --max 20   # 사이트 크롤링{C.R}
  {C.DIM}$ steal example.com -c -p       # 사이트 전체 이미지만{C.R}
  {C.DIM}$ steal example.com --only pdf  # PDF만{C.R}
  {C.DIM}$ steal example.com -c --only pdf   # 사이트 전체 PDF만 싹{C.R}
  {C.DIM}$ steal example.com --sitemap       # 공개된 모든 페이지{C.R}
  {C.DIM}$ steal example.com --sitemap --only pdf   # 전 페이지 PDF 싹{C.R}

{C.B}훔치는 것{C.R}
  HTML · CSS · JS · 이미지 · 폰트 · 아이콘 · 미디어
  {C.DIM}+ CSS 안의 url()/@import 까지 파고들어 폰트·배경까지 챙김{C.R}
  {C.DIM}+ <a href>로 링크된 파일(PDF·zip·문서·mp3 등)도 기본으로 수집{C.R}
  {C.DIM}+ 원본 경로 구조를 그대로 보존해서 저장{C.R}

{C.DIM}단일 페이지만 긁습니다 (링크 타고 크롤링 X).{C.R}
""")


def main():
    # 인자 없음 · help · 도움말 → 전용 도움말 화면
    argv = sys.argv[1:]
    if not argv or argv[0] in ("help", "도움말", "-h", "--help"):
        print_help()
        return

    ap = argparse.ArgumentParser(
        prog="steal",
        description="웹페이지의 모든 소스를 긁어 로컬에 저장한다 (단일 페이지).",
        add_help=False)
    ap.add_argument("url", help="긁을 페이지 주소")
    ap.add_argument("--out", default="~/Desktop/assets",
                    help="저장 폴더 (기본: ~/Desktop/assets)")
    ap.add_argument("-j", "--jobs", type=int, default=8, help="동시 다운로드 수")
    ap.add_argument("-s", "--sort", action="store_true",
                    help="(타이틀)이미지/(타이틀)오디오/(타이틀)동영상 식으로 종류별 폴더에 저장")
    ap.add_argument("-p", "--photos", action="store_true",
                    help="사진·gif·비디오·오디오 같은 미디어만 골라 저장 (CSS·JS·폰트·HTML 제외)")
    ap.add_argument("-c", "--crawl", action="store_true",
                    help="내부 링크를 따라가며 여러 페이지를 긁는다 (같은 도메인만)")
    ap.add_argument("--depth", type=int, default=2,
                    help="크롤링 깊이 (기본: 2, -c 일 때만)")
    ap.add_argument("--max", type=int, default=50, dest="max_pages",
                    help="크롤링 최대 페이지 수 (기본: 50)")
    ap.add_argument("--only", default=None, metavar="확장자",
                    help="특정 확장자만 긁기 (쉼표로 여러 개: --only pdf,zip,mp3)")
    ap.add_argument("--sitemap", action="store_true",
                    help="robots.txt + sitemap.xml 을 읽어 사이트가 공개한 모든 페이지를 긁는다")
    ap.add_argument("--sw", action="store_true",
                    help="서비스워커(sw.js) precache 목록으로 PWA 앱 자산 전체를 긁는다")
    # argparse 는 -sm 을 -s -m 으로 오해하니, 파싱 전에 -sm → --sitemap 으로 바꿔준다
    argv2 = ["--sitemap" if a == "-sm" else a for a in sys.argv[1:]]
    args = ap.parse_args(argv2)

    start_url = args.url
    if not urlparse(start_url).scheme:
        start_url = "https://" + start_url
    out_dir = os.path.expanduser(args.out)
    start_netloc = urlparse(start_url).netloc

    MEDIA = {"이미지", "오디오", "동영상"}
    def is_css_url(u):
        return u.split("?")[0].lower().endswith(".css")
    def ext_of(u):
        return os.path.splitext(urlparse(u).path)[1].lower().lstrip(".")

    # --only: 원하는 확장자 집합
    only_exts = None
    if args.only:
        only_exts = {e.strip().lstrip("*.").lower()
                     for e in args.only.split(",") if e.strip()}

    def wanted(u):
        """이 URL을 실제로 저장할지 (필터 통과 여부)."""
        if only_exts is not None:
            return ext_of(u) in only_exts
        if args.photos:
            return categorize(u) in MEDIA
        return True

    # HTML 페이지 저장은 아무 필터도 없을 때만
    save_html = not args.photos and only_exts is None

    # 페이지 사이에 공유되는 상태 (크롤링 시 중복 다운로드 방지)
    seen = set()
    stats = {"ok": 0, "fail": 0, "bytes": 0, "pages": 0}
    lock = threading.Lock()
    tail = " + HTML" if save_html else ""

    def grab(u, title):
        data, ctype = fetch(u)
        is_css = "css" in ctype.lower() or u.split("?")[0].endswith(".css")
        saved = wanted(u)      # 필터 미통과(예: 분석용 CSS)면 저장 안 함
        if saved:
            path = sorted_path(out_dir, title, u, ctype) if args.sort \
                else local_path(out_dir, u)
            save(path, data)
        return u, len(data), (data if is_css else None), saved

    def run_batch(urls, title, css_pending):
        with ThreadPoolExecutor(max_workers=args.jobs) as ex:
            futs = {ex.submit(grab, u, title): u for u in urls}
            for fut in as_completed(futs):
                u = futs[fut]
                short = u if len(u) <= 66 else u[:63] + "..."
                try:
                    _, size, css, saved = fut.result()
                    if css is not None:
                        css_pending.append((u, css.decode("utf-8", "replace")))
                    if saved:
                        with lock:
                            stats["ok"] += 1; stats["bytes"] += size
                        print(f"  {C.GRN}✓{C.R} {short} {C.DIM}({human(size)}){C.R}")
                    else:
                        print(f"  {C.DIM}·{C.R} {short} {C.DIM}(CSS 분석){C.R}")
                except Exception as e:
                    with lock:
                        stats["fail"] += 1
                    print(f"  {C.RED}✗{C.R} {short} {C.DIM}({e}){C.R}")

    def process_page(page_url):
        """한 페이지를 긁고, 발견한 내부 링크(같은 도메인 HTML)를 돌려준다."""
        try:
            html_bytes, _ = fetch(page_url)
        except Exception as e:
            print(f"{C.RED}✗ 페이지 실패:{C.R} {page_url} {C.DIM}({e}){C.R}")
            return []
        html_text = html_bytes.decode("utf-8", "replace")
        parser = AssetParser()
        parser.feed(html_text)
        base = urljoin(page_url, parser.base) if parser.base else page_url
        title = safe_name(parser.title, fallback=start_netloc)

        local_q = []
        def add(u):
            if not u or u.startswith(("data:", "javascript:", "mailto:",
                                      "#", "about:", "tel:")):
                return
            absu = urljoin(base, u)
            if urlparse(absu).scheme not in ("http", "https"):
                return
            with lock:
                if absu in seen:
                    return
                seen.add(absu)
            local_q.append(absu)
        for u in parser.urls:
            add(u)
        for blob in parser.style_blobs:
            collect_from_css(blob, base, seen, add)
        # <a href> 로 걸린 파일들(PDF·zip·문서·mp3 등)도 기본으로 수집 (같은 도메인)
        for l in parser.links:
            absu = strip_frag(urljoin(base, l))
            p = urlparse(absu)
            if p.netloc != start_netloc:
                continue
            ext = os.path.splitext(p.path)[1].lower().lstrip(".")
            if ext and ext in NON_PAGE_EXT:   # 확장자 있는 '파일' 링크만 (HTML 페이지 제외)
                add(absu)

        # 필터링: 원하는 것만 남김. CSS는 (안의 자산 캐내려고) 항상 가져와 분석.
        local_q = [u for u in local_q if wanted(u) or is_css_url(u)]

        # HTML 저장 (필터 없을 때만)
        if save_html:
            if args.sort:
                slug = urlparse(page_url).path.strip("/").replace("/", "_")
                name = f"{title}__{safe_name(slug)}.html" if slug else f"{title}.html"
                html_path = os.path.join(out_dir, name)
            else:
                html_path = local_path(out_dir, page_url)
                if os.path.isdir(html_path):
                    html_path = os.path.join(html_path, "index.html")
            save(html_path, html_bytes)

        print(f"\n{C.B}{C.MAG}🕵 {C.R}{C.CYN}{page_url}{C.R} "
              f"{C.DIM}· 소스 {len(local_q)}개{C.R}")

        css_pending = []
        run_batch(local_q, title, css_pending)

        # CSS 내부 2차 수집
        css_new = []
        def add2(u):
            absu = urljoin(base, u)
            if not absu.startswith(("http://", "https://")):
                return
            with lock:
                if absu in seen:
                    return
                seen.add(absu)
            css_new.append(absu)
        for css_url, text in css_pending:
            collect_from_css(text, css_url, seen, add2)
        css_new = [u for u in css_new if wanted(u)]
        if css_new:
            run_batch(css_new, title, [])

        with lock:
            stats["pages"] += 1

        # 크롤링용 내부 링크
        links = []
        for l in parser.links:
            absu = strip_frag(urljoin(base, l))
            if is_page_link(absu, start_netloc):
                links.append(absu)
        return links

    # sitemap/sw 모드도 여러 페이지를 도니까 크롤링 루프를 탄다.
    # -c 없이 주면 그 목록만 긁고 링크는 더 안 따라감(깊이 0).
    crawl_mode = args.crawl or args.sitemap or args.sw
    eff_depth = args.depth if args.crawl else 0

    def is_html_url(u):
        return ext_of(u) in ("", "html", "htm")

    banner = f"\n{C.B}{C.MAG}🕵  훔치는 중:{C.R} {C.CYN}{start_url}{C.R}"
    if args.crawl:
        banner += f" {C.DIM}(크롤링 깊이 {args.depth} · 최대 {args.max_pages}p){C.R}"
    elif args.sitemap:
        banner += f" {C.DIM}(sitemap · 최대 {args.max_pages}p){C.R}"
    elif args.sw:
        banner += f" {C.DIM}(서비스워커 precache){C.R}"
    print(banner)

    if crawl_mode:
        visited = {strip_frag(start_url)}
        frontier = [(start_url, 0)]
        # sitemap/robots 에서 공개된 URL 을 프런티어에 미리 채운다
        if args.sitemap:
            sm_pages = discover_sitemap(start_url, start_netloc, args.max_pages)
            print(f"{C.DIM}sitemap/robots 에서 {len(sm_pages)}개 URL 발견{C.R}")
            for u in sm_pages:
                su = strip_frag(u)
                if su not in visited and len(visited) < args.max_pages:
                    visited.add(su); frontier.append((su, 0))
        # 서비스워커 precache: 자산은 바로 받고, HTML 페이지는 프런티어에 넣는다
        if args.sw:
            sw_urls = discover_sw(start_url, start_netloc)
            print(f"{C.DIM}sw.js precache 에서 {len(sw_urls)}개 발견{C.R}")
            sw_assets = [u for u in sw_urls if not is_html_url(u)]
            sw_pages = [u for u in sw_urls if is_html_url(u)]
            dl = []
            for u in sw_assets:
                if u not in seen and (wanted(u) or is_css_url(u)):
                    seen.add(u); dl.append(u)
            if dl:
                print(f"\n{C.B}{C.MAG}🕵 {C.R}{C.DIM}precache 자산 {len(dl)}개 받는 중{C.R}")
                _cssp = []
                run_batch(dl, start_netloc, _cssp)
                css_new = []
                def sw_add2(u, _base):
                    absu = urljoin(_base, u)
                    if absu.startswith(("http://", "https://")) and absu not in seen:
                        seen.add(absu); css_new.append(absu)
                for cu, txt in _cssp:
                    collect_from_css(txt, cu, seen, lambda u, b=cu: sw_add2(u, b))
                css_new = [u for u in css_new if wanted(u)]
                if css_new:
                    run_batch(css_new, start_netloc, [])
            for u in sw_pages:
                su = strip_frag(u)
                if su not in visited and len(visited) < args.max_pages:
                    visited.add(su); frontier.append((su, 0))
        while frontier and stats["pages"] < args.max_pages:
            page_url, depth = frontier.pop(0)
            links = process_page(page_url)
            if depth < eff_depth:
                for l in links:
                    if l not in visited and \
                            len(visited) < args.max_pages:
                        visited.add(l)
                        frontier.append((l, depth + 1))
    else:
        process_page(start_url)

    # 요약
    pages_note = f"{C.MAG}{stats['pages']}페이지{C.R} · " if crawl_mode else ""
    print(f"\n{C.B}{C.GRN}✔ 완료{C.R}  {pages_note}"
          f"성공 {C.GRN}{stats['ok']}{C.R} · 실패 {C.RED}{stats['fail']}{C.R} · "
          f"총 {C.CYN}{human(stats['bytes'])}{C.R}{tail}")
    final = out_dir if args.sort else os.path.join(out_dir, start_netloc)
    print(f"{C.DIM}→ {final}{C.R}\n")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n{C.YEL}중단됨{C.R}")
        sys.exit(130)
