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
| `help` | 도움말 | |

`-p`는 CSS를 저장하진 않지만 분석해서 배경 이미지까지 캐냅니다. `-p -s`로 조합하면 미디어만 종류별 폴더에 정리됩니다.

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
