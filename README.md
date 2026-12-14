# realtyprice-gongsiga

[부동산공시가격알리미](https://www.realtyprice.kr/notice/gsindividual/search.htm)의 **개별공시지가 열람** 결과를 주소 하나로 조회해서 PDF로 저장합니다.
사이트의 **인쇄** 버튼으로 나오는 표(가격기준년도·토지소재지·지번·개별공시지가·기준일자·공시일자)와 같은 형식이에요.

> 열람 화면을 옮긴 자료이고 공적 증명서가 아닙니다. 증명서가 필요하면 정부24에서 개별공시지가 확인서를 발급받으세요.

## 준비

- Python 3.9 이상(추가 패키지 없음)
- Google Chrome 또는 Microsoft Edge(PDF 만들기용). 다른 위치에 있으면 `CHROME_PATH` 환경변수로 경로를 알려 주세요.
- 도로명주소 API 인증키([business.juso.go.kr](https://business.juso.go.kr)에서 무료 발급). 주소를 법정동코드로 바꿀 때 씁니다.
  - 환경변수 `JUSO_API_KEY`, 또는 아래 파일 중 하나에 `JUSO_API_KEY=키값` 한 줄을 넣어 두세요.
    `GONGSIGA_ENV_FILE`로 지정한 파일 → `~/.secrets/gongsiga/.env` → `~/.secrets/건물기준시가/.env`
  - **키는 저장소에 넣지 마세요.**
  - 키가 없으면 `--bjd 법정동코드 --jibun 지번`으로 조회할 수 있어요.

## 사용법

```bash
python3 gongsiga.py "경기도 하남시 덕풍동 469-8"
python3 gongsiga.py "경기도 하남시 대성로 313-1"            # 도로명주소도 됩니다
python3 gongsiga.py "영주시 조와동 산 12-3"                 # 산 지번
python3 gongsiga.py --bjd 4145010800 --jibun 469-8          # 키 없이
python3 gongsiga.py "하남시 덕풍동 469-8" --years 2020-2026 # 연도 범위
python3 gongsiga.py "하남시 덕풍동 469-8" --out ~/결과 --json
```

| 옵션 | 뜻 |
|---|---|
| `--pick N` | 주소 후보가 여러 개일 때 N번을 고름 |
| `--years 2020-2026` | 해당 연도만 |
| `--out 폴더` | 저장할 상위 폴더 (기본: `GONGSIGA_OUT_DIR` 환경변수, 없으면 `./결과물`) |
| `--flat` | 필지별 하위 폴더를 만들지 않음 |
| `--json` | 조회 원자료 JSON도 저장 |
| `--keep-html` | PDF를 만든 HTML도 남김 |
| `--overwrite` | 같은 이름 파일이 있으면 덮어씀 |

### 저장 위치와 이름

```
<out>/<시도+시군구_법정동+본번>/<시군구_법정동지번>_개별공시지가_<조회일YYYYMMDD>.pdf
예) 결과물/경기하남_덕풍동469/하남_덕풍동469-8_개별공시지가_20261214.pdf
```

### 종료코드

| 코드 | 뜻 |
|---|---|
| 0 | 저장 완료 |
| 1 | 오류 (메시지 확인) |
| 2 | 주소 후보가 여러 개 → `--pick` 번호를 붙여 다시 실행 |
| 3 | 조회 결과 없음 |

## 동작 방식

1. 도로명주소 API로 주소를 법정동코드(10자리)와 지번으로 바꿉니다. 도로명주소가 없는 지번(나대지·도로 등)은 같은 동의 법정동코드에 입력한 지번을 붙여 조회합니다.
2. 공시가격알리미 열람 화면이 쓰는 조회 주소(`/notice/search/gsiSearchListApi.search`)로 연도별 개별공시지가를 받습니다. 법정동코드가 사이트 지역코드와 다르면 사이트 지역 목록에서 이름으로 다시 찾습니다.
3. 인쇄 화면과 같은 표를 HTML로 만들고 Chrome headless로 PDF를 만듭니다.

사이트가 바뀌면 동작하지 않을 수 있습니다. 그때는 `python3 -m unittest`로 확인하세요(인터넷 연결 필요한 시험 포함).

## 라이선스

MIT
