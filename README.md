# realtyprice-gongsiga

[부동산공시가격알리미](https://www.realtyprice.kr/notice/gsindividual/search.htm) **개별공시지가 열람**에서 주소로 조회한 뒤, **인쇄** 버튼을 눌러 뜨는 인쇄 창을 그대로 PDF로 저장합니다.

사람이 하는 순서를 그대로 따라 해요. 화면 없이 Chrome을 열고, 시도·시군구·읍면동·지번을 넣어 조회한 뒤 **인쇄**를 누르고, 뜬 인쇄 창을 PDF로 저장합니다. 인쇄 대화상자만 건너뜁니다.
PDF 위에는 Chrome 인쇄처럼 날짜와 `www.realtyprice.kr`, 아래에는 쪽 번호가 들어갑니다(`--no-header-footer`로 뺄 수 있음).

## 설치 (처음 한 번)

```bash
git clone https://github.com/seintax55-code/realtyprice-gongsiga.git
cd realtyprice-gongsiga
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

- Python 3.9 이상, **Google Chrome**이 설치되어 있어야 합니다. Edge를 쓰려면 `GONGSIGA_BROWSER=msedge`를 설정하세요.
- 도로명주소 API 인증키([business.juso.go.kr](https://business.juso.go.kr)에서 무료 발급). 주소를 법정동코드로 바꿀 때 씁니다.
  - 환경변수 `JUSO_API_KEY`, 또는 아래 파일 중 하나에 `JUSO_API_KEY=키값` 한 줄을 넣어 두세요.
    `GONGSIGA_ENV_FILE`로 지정한 파일 → `~/.secrets/gongsiga/.env` → `~/.secrets/건물기준시가/.env`
  - **키는 저장소에 넣지 마세요.**
  - 키가 없으면 `--bjd 법정동코드 --jibun 지번`으로 조회할 수 있어요.

## 사용법

```bash
.venv/bin/python gongsiga.py "경기도 하남시 덕풍동 469-8"
.venv/bin/python gongsiga.py "경기도 하남시 대성로 313-1"      # 도로명주소도 됩니다
.venv/bin/python gongsiga.py "영주시 조와동 산 12-3"           # 산 지번
.venv/bin/python gongsiga.py --bjd 4145010800 --jibun 469-8    # 키 없이
.venv/bin/python gongsiga.py "하남시 덕풍동 469-8" --out ~/결과
```

| 옵션 | 뜻 |
|---|---|
| `--pick N` | 주소 후보가 여러 개일 때 N번을 고름 |
| `--out 폴더` | 저장할 상위 폴더 (기본: `GONGSIGA_OUT_DIR` 환경변수, 없으면 `./결과물`) |
| `--flat` | 필지별 하위 폴더를 만들지 않음 |
| `--overwrite` | 같은 이름 파일이 있으면 덮어씀 |
| `--no-header-footer` | 인쇄 머리글(날짜·사이트 이름)과 쪽 번호를 넣지 않음 |
| `--show` | 브라우저 창을 띄워 진행 과정을 보여 줌 |

### 저장 위치와 이름

```
<out>/<시도+시군구_법정동+본번>/<시군구_법정동지번>_개별공시지가_<저장일YYYYMMDD>.pdf
예) 결과물/경기하남_덕풍동469/하남_덕풍동469-8_개별공시지가_20261214.pdf
```

### 종료코드

| 코드 | 뜻 |
|---|---|
| 0 | 저장 완료 |
| 1 | 오류 (메시지 확인) |
| 2 | 주소 후보가 여러 개 → `--pick` 번호를 붙여 다시 실행 |
| 3 | 조회 결과 없음 |

## 참고

- 사이트 인쇄물과 같은 열람 자료입니다. 공적 증명서(개별공시지가 확인서)는 정부24에서 본인인증 후 발급받으세요.
- 도로명주소가 없는 지번(나대지·도로 등)은 같은 동의 법정동코드에 입력한 지번을 붙여 조회합니다.
- 사이트 화면이 바뀌면 동작하지 않을 수 있습니다. 그때는 `.venv/bin/python -m unittest -v`로 확인하세요(실제 사이트에 접속하는 시험 포함).

## 라이선스

MIT
