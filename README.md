# steal 🕵️

웹페이지 주소를 넣으면 그 페이지가 불러오는 **모든 소스**(HTML · CSS · JS · 이미지 · 폰트 · 아이콘 · 미디어)를 통째로 긁어서 로컬에 저장하는 터미널 CLI.

- **의존성 없음** — 순수 Python 표준 라이브러리만 사용 (pip install 불필요)
- **꼼꼼함** — HTML 태그뿐 아니라 CSS 안의 `url()` / `@import` 까지 파고들어 폰트·배경 이미지까지 수집
- **빠름** — 동시 다운로드
- 단일 페이지만 긁습니다 (링크 타고 크롤링 X)

## 사용법

```bash
python3 steal.py <주소>
```

### 예시

```bash
python3 steal.py python.org
python3 steal.py https://example.com --out ~/디자인참고
python3 steal.py naver.com --sort          # 종류별 폴더로 정리
```

## 옵션

| 옵션 | 설명 | 기본값 |
|------|------|--------|
| `--out <폴더>` | 저장 폴더 | `~/Desktop/assets` |
| `-j, --jobs <n>` | 동시 다운로드 수 | `8` |
| `-s, --sort` | `(타이틀)이미지` / `(타이틀)오디오` / `(타이틀)동영상` 식으로 종류별 폴더에 분류 저장 | off |
| `-p, --photos` | 사진·gif·비디오·오디오 같은 **미디어만** 저장 (CSS·JS·폰트·HTML 제외) | off |
| `-c, --crawl` | 내부 링크를 따라가며 **여러 페이지**를 긁는다 (같은 도메인만) | off |
| `--depth <n>` | 크롤링 깊이 | `2` |
| `--max <n>` | 크롤링 최대 페이지 수 | `50` |
| `--only <확장자>` | 특정 확장자만 긁기 (쉼표로 여러 개: `--only pdf,zip,mp3`) | off |
| `--sitemap`, `-sm` | robots.txt + sitemap.xml 을 읽어 사이트가 공개한 **모든 페이지**를 긁는다 | off |
| `--sw` | 서비스워커(sw.js) precache 목록으로 **PWA 앱 자산 전체**를 긁는다 | off |
| `--data <파일>` | 데이터 JSON 에서 자산 ID 추출 → 폴더 자동탐지 → 전량 다운로드 (로그인은 사용자) | off |
| `--url <템플릿>` | 자산 URL 템플릿(`{id}`·`{folder}`), 여러 번 지정 가능 (`--data` 용) | |
| `--folders <목록>` | `{folder}` 후보 (쉼표 구분, `--data` 용) | |
| `help` | 도움말 | |

`-p`는 CSS를 저장하진 않지만 분석해서 배경 이미지까지 캐냅니다. `-p -s`로 조합하면 미디어만 종류별 폴더에 정리됩니다.

기본 모드는 HTML 태그·CSS가 참조하는 자산뿐 아니라 **`<a href>`로 링크된 파일**(PDF·zip·문서·mp3 등, 같은 도메인)도 함께 받습니다.

## 특정 파일만 (`--only`)

```bash
steal example.com --only pdf          # 이 페이지의 PDF만
steal example.com -c --only pdf       # 사이트 크롤링하며 PDF만 싹
steal example.com --only mp3,wav      # 오디오만
```

## 사이트 전체 (`--sitemap` / `-sm`)

`robots.txt`와 `sitemap.xml`을 읽어 사이트가 공개한 URL을 전부 긁습니다. 링크가 안 걸린 페이지도 sitemap에만 있으면 찾아냅니다. (사이트가 sitemap을 공개해야 작동)

```bash
steal example.com -sm                 # 공개된 모든 페이지
steal example.com -sm --only pdf      # 전 페이지에서 PDF만
steal example.com -sm -c              # sitemap + 링크 크롤링까지
```

## PWA 앱 통째로 (`--sw`)

sitemap이 없는 **PWA(게임/앱류)** 사이트는 서비스워커(`sw.js`)가 캐시하는 파일 목록(precache manifest)에 자산 전체가 들어있습니다. `--sw`는 이 목록을 읽어 UI·이미지·폰트·JS·CSS를 통째로 받습니다.

```bash
steal note.trickcal.com --sw          # 앱 자산 전체
steal note.trickcal.com --sw --only webp   # 이미지(webp)만
```

**실제 예시 — 트릭컬 노트 (`note.trickcal.com`)**

sitemap도 없고 화면에 링크도 거의 없는 PWA 게임 도구지만, `--sw` 한 줄로 서비스워커가 캐시하는 자산 전체를 받았습니다:

```
$ steal note.trickcal.com --sw
🕵  훔치는 중: https://note.trickcal.com (서비스워커 precache)
sw.js precache 에서 164개 발견
...
✔ 완료  성공 194 · 실패 2 · 총 10.4MB + HTML
```

Background·UI·assets·fonts·AppImages 폴더에 총 195개 파일(약 10MB)을 한 번에 수집.

- 사이트가 서비스워커(PWA)를 써야 작동합니다.
- 단, JS가 **런타임에 외부 CDN에서 동적으로** 불러오는 파일(데이터 기반 파일명 등)은 precache에 없으면 잡히지 않습니다. → 그건 아래 `--data` 모드로.

## 로그인 벽 뒤의 자산 (`--data`)

파일명이 **로그인 후 받아오는 데이터(JSON)로 조합**되는 사이트(게임 도구 등)의 자산을 받는 모드. **로그인·데이터 확보는 당신이**, 그 뒤 자동화는 steal이 합니다.

**1. 데이터 확보 (당신):** 로그인된 브라우저에서 개발자도구 콘솔을 열고, 데이터 API를 fetch해 JSON으로 저장 — 주소창 직접 접근은 CORS로 막히므로 콘솔 fetch를 씁니다.

```js
fetch('https://api.site.com/data',{credentials:'include'})
  .then(r=>r.text()).then(t=>{const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([t]));a.download='data.json';a.click();});
```

**2. steal 에 넘기기:** URL 템플릿(`{id}`·`{folder}`)과 폴더 후보를 주면, JSON에서 자산 ID를 뽑아 **필드별로 어느 폴더인지 자동 탐지**하고 전량 다운로드합니다.

```bash
steal --data data.json \
  --url "https://cdn.site.com/{folder}/{id}.webp" \
  --url "https://site.com/{folder}/{id}.webp" \
  --folders EquipIcons,SkillIcons,Materials,Hero
```

- `--url` 은 여러 번 줄 수 있고(도메인 폴백), `{folder}` 는 `--folders` 후보로 치환됩니다.
- **응답이 진짜 파일인지 검증**합니다 — SPA가 아무 경로에나 200(index.html)을 돌려줘도 걸러냅니다.
- 한 필드가 여러 폴더에 흩어져 있어도, 못 받은 건 **다른 후보로 폴백**해 재시도합니다.
- `--id-pattern` 으로 자산 ID로 볼 문자열 패턴을 조정할 수 있습니다(기본: 18자 이상 영숫자 토큰).

## 크롤링 (`-c`)

내부 링크를 따라가며 여러 페이지를 긁습니다. **같은 도메인 안에서만** 움직이고, 페이지 사이에 중복되는 자산(로고·공통 CSS 등)은 한 번만 받습니다.

```bash
steal example.com -c --depth 2 --max 20   # 사이트 크롤링
steal example.com -c -p                    # 사이트 전체에서 이미지만
```

- 외부 도메인 링크는 따라가지 않습니다.
- 이미지·pdf·zip 같은 파일은 "페이지"로 취급하지 않아 크롤링 대상에서 제외됩니다.
- `--max`로 페이지 수 상한을 둬 폭주를 막습니다.

## 저장 방식

기본 모드는 원본 사이트의 경로 구조를 그대로 보존합니다:

```
~/Desktop/assets/www.python.org/static/img/python-logo.png
```

`--sort` 모드는 사이트 타이틀 + 종류별 폴더로 정리합니다:

```
~/Desktop/assets/Welcome to Python.org이미지/
~/Desktop/assets/Welcome to Python.org폰트/
~/Desktop/assets/Welcome to Python.org스크립트/
```

## 별칭 등록 (선택)

```bash
echo "alias steal='python3 \"$PWD/steal.py\"'" >> ~/.zshrc
source ~/.zshrc
# 이제 어디서든:
steal python.org
```
