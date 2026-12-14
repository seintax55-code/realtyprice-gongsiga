#!/usr/bin/env python3
"""부동산공시가격알리미(www.realtyprice.kr) 개별공시지가 열람 결과를 PDF로 저장한다.

사용법
    python3 gongsiga.py "경기도 하남시 덕풍동 469-8"
    python3 gongsiga.py "하남시 덕풍동 469-8" --out "~/결과"
    python3 gongsiga.py --bjd 4145010800 --jibun 469-8        # 주소 검색 없이 법정동코드로
    python3 gongsiga.py "덕풍동 469" --pick 2                  # 주소 후보가 여러 개일 때

주소 → 법정동코드 변환은 행정안전부 도로명주소 API(business.juso.go.kr)를 쓴다.
인증키는 저장소에 넣지 않는다. 환경변수 JUSO_API_KEY, 또는 .env 파일에서 읽는다
(GONGSIGA_ENV_FILE, ~/.secrets/gongsiga/.env, ~/.secrets/건물기준시가/.env 순서).

종료코드: 0 저장 완료, 1 오류, 2 주소 후보가 여러 개(--pick 필요), 3 조회 결과 없음.

이 PDF는 열람 화면을 옮긴 것이다. 공적 증명이 필요하면 정부24 개별공시지가 확인서를 발급받는다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SITE = "https://www.realtyprice.kr"
SEARCH_PAGE = SITE + "/notice/gsindividual/search.htm"
PRICE_API = SITE + "/notice/search/gsiSearchListApi.search"
BJD_API = SITE + "/notice/bjd/searchBjdApi.bjd"
JUSO_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"

ENV_FILES = [
    os.environ.get("GONGSIGA_ENV_FILE", ""),
    "~/.secrets/gongsiga/.env",
    "~/.secrets/건물기준시가/.env",
]

# 법정동코드 앞 두 자리 → 폴더 이름용 시도 약칭
SIDO_SHORT = {
    "11": "서울", "26": "부산", "27": "대구", "28": "인천", "29": "광주", "30": "대전",
    "31": "울산", "36": "세종", "41": "경기", "42": "강원", "51": "강원", "43": "충북",
    "44": "충남", "45": "전북", "52": "전북", "46": "전남", "47": "경북", "48": "경남",
    "50": "제주",
}

CHROME_CANDIDATES = [
    os.environ.get("CHROME_PATH", ""),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome", "chromium", "chromium-browser", "msedge",
]


class GongsigaError(RuntimeError):
    pass


# ---------------- 공통 ----------------

def http_json(url: str, params: dict, method: str = "GET", referer: str | None = None, tries: int = 3) -> dict:
    data = urllib.parse.urlencode(params)
    headers = {"User-Agent": UA, "Accept": "application/json, text/javascript, */*"}
    if referer:
        headers["Referer"] = referer
    last = ""
    for attempt in range(tries):
        if method == "POST":
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            req = urllib.request.Request(url, data=data.encode("utf-8"), headers=headers, method="POST")
        else:
            req = urllib.request.Request(url + "?" + data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read().decode("utf-8")
            return json.loads(body)
        except urllib.error.HTTPError as e:
            last = f"서버 오류 {e.code} {e.reason}"
        except (urllib.error.URLError, TimeoutError) as e:
            last = f"연결 실패: {e}"
        except json.JSONDecodeError:
            last = "JSON이 아닌 응답(사이트 점검 중이거나 접속 대기 중일 수 있음)"
        time.sleep(1.5 * (attempt + 1))
    host = urllib.parse.urlsplit(url).netloc
    raise GongsigaError(f"{host}: {last} ({tries}번 시도)")


def load_juso_key() -> str:
    key = os.environ.get("JUSO_API_KEY", "").strip()
    if key:
        return key
    for f in ENV_FILES:
        if not f:
            continue
        p = Path(f).expanduser()
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("JUSO_API_KEY=") and line.split("=", 1)[1].strip():
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise GongsigaError("도로명주소 API 인증키(JUSO_API_KEY)가 없습니다. 환경변수나 ~/.secrets/gongsiga/.env에 넣어 주세요. "
                        "키 없이 쓰려면 --bjd 법정동코드 --jibun 지번 으로 조회하세요.")


def parse_jibun(text: str):
    """'... 덕풍동 469-8', '... 산 12-3번지' → (동리명, 산여부 '0'|'1', 본번, 부번). 지번 주소가 아니면 None."""
    m = re.search(r"([가-힣0-9]+(?:동|리|가|로\d*가))\s*(산\s*)?(\d+)(?:\s*-\s*(\d+))?\s*(?:번지)?\s*$", text.strip())
    if not m:
        return None
    return m.group(1), ("1" if m.group(2) else "0"), int(m.group(3)), int(m.group(4) or 0)


def split_jibun(s: str):
    """'469-8' / '산12-3' → (산여부, 본번, 부번)"""
    m = re.fullmatch(r"\s*(산\s*)?(\d+)(?:\s*-\s*(\d+))?\s*(?:번지)?\s*", s)
    if not m:
        raise GongsigaError(f"지번 형식이 이상합니다: {s!r} (예: 469-8, 산12-3)")
    return ("1" if m.group(1) else "0"), int(m.group(2)), int(m.group(3) or 0)


# ---------------- 1. 주소 → 필지 ----------------

def search_juso(keyword: str, key: str) -> list[dict]:
    j = http_json(JUSO_URL, {"confmKey": key, "currentPage": 1, "countPerPage": 100,
                             "keyword": keyword, "resultType": "json"}, method="POST")
    common = j["results"]["common"]
    if common.get("errorCode") != "0":
        raise GongsigaError(f"도로명주소 API 오류 {common.get('errorCode')}: {common.get('errorMessage')}")
    return j["results"].get("juso") or []


def to_parcel(a: dict) -> dict:
    ri = (" " + a["liNm"]) if a.get("liNm") else ""
    return {
        "bjd": a["admCd"], "san": a.get("mtYn") or "0",
        "bun": int(a.get("lnbrMnnm") or 0), "ji": int(a.get("lnbrSlno") or 0),
        "sido": a.get("siNm", ""), "sgg": a.get("sggNm", ""), "emd": (a.get("emdNm", "") + ri).strip(),
        "road": a.get("roadAddr", ""),
    }


def resolve(address: str, pick: int | None) -> dict:
    found = search_juso(address, load_juso_key())
    jb = parse_jibun(address)
    if jb:
        dong, mt, bun, ji = jb
        same_dong = [a for a in found if dong in f"{a.get('emdNm', '')} {a.get('liNm', '')}"]
        exact = [a for a in same_dong if (a.get("mtYn") or "0") == mt
                 and int(a.get("lnbrMnnm") or -1) == bun and int(a.get("lnbrSlno") or 0) == ji]
        if exact:
            found = exact
        else:
            # 도로명주소가 없는 지번(나대지·도로 등): 같은 동의 법정동코드 + 입력 지번으로 직접 조회
            adms = {a["admCd"] for a in same_dong}
            if len(adms) == 1:
                p = to_parcel(same_dong[0])
                p.update({"san": mt, "bun": bun, "ji": ji, "road": "",
                          "note": "도로명주소 검색에 이 지번이 없어 같은 동의 법정동코드로 직접 조회했습니다."})
                return {"status": "ok", "parcel": p}
            return {"status": "error", "error": "주소 검색 결과에 입력한 지번이 없습니다. 검색 결과: "
                    + (", ".join(a["jibunAddr"] for a in found[:5]) or "없음")}
    # 같은 필지를 가리키는 도로명주소가 여러 개면 하나로 묶는다
    uniq = {}
    for a in found:
        p = to_parcel(a)
        uniq.setdefault((p["bjd"], p["san"], p["bun"], p["ji"]), (p, a))
    cands = list(uniq.values())
    if not cands:
        return {"status": "error", "error": "주소 검색 결과가 없습니다."}
    if len(cands) > 1 and not pick:
        return {"status": "need_pick", "candidates": [a for _, a in cands]}
    idx = (pick or 1) - 1
    if not 0 <= idx < len(cands):
        return {"status": "error", "error": f"--pick 번호는 1~{len(cands)} 사이여야 합니다."}
    p = cands[idx][0]
    p["note"] = ""
    return {"status": "ok", "parcel": p}


def parcel_from_bjd(bjd: str, jibun: str) -> dict:
    if not re.fullmatch(r"\d{10}", bjd):
        raise GongsigaError("법정동코드는 숫자 10자리입니다 (예: 4145010800).")
    san, bun, ji = split_jibun(jibun)
    return {"bjd": bjd, "san": san, "bun": bun, "ji": ji, "sido": "", "sgg": "", "emd": "", "road": "", "note": ""}


# ---------------- 2. 공시가격알리미 조회 ----------------

def bjd_list(gubun: str, sido: str = "", sgg: str = "") -> list[dict]:
    j = http_json(BJD_API, {"gbn": "1", "gubun": gubun, "sido": sido, "sgg": sgg}, referer=SEARCH_PAGE)
    return (j.get("model") or {}).get("list") or []


def fetch_prices(reg: str, eub: str, san: str, bun: int, ji: int) -> list[dict]:
    params = {"page_no": 1, "gbn": "1", "year": "", "reg": reg, "eub": eub,
              "san": "2" if san == "1" else "1",          # 사이트 구분: 1 일반, 2 산
              "bun1": f"{bun:04d}", "bun2": f"{ji:04d}",
              "road_code": "", "p_initialword": "", "build_bun1": "", "build_bun2": "", "tabGbn": "Text"}
    rows, page = [], 1
    while True:
        params["page_no"] = page
        model = http_json(PRICE_API, params, referer=SEARCH_PAGE).get("model") or {}
        got = model.get("list") or []
        rows.extend(got)
        total = int(model.get("totalCnt") or 0)
        if not got or len(rows) >= total or page >= 20:
            break
        page += 1
    return rows


def site_codes(p: dict) -> tuple[str, str]:
    """법정동코드를 사이트 지역코드로 쓴다. 코드가 사이트와 다르면(행정구역 개편 등) 이름으로 다시 찾는다."""
    reg, eub = p["bjd"][:5], p["bjd"][5:]
    sido_code = reg[:2]
    if any(e["code"] == eub for e in bjd_list("eub", sido_code, reg)):
        return reg, eub
    if not p.get("sgg"):
        raise GongsigaError(f"공시가격알리미에 법정동코드 {p['bjd']}가 없습니다.")
    # 사이트는 '고양시 덕양구'를 '고양덕양구'로 적는다
    w = p["sgg"].split()
    sgg_key = re.sub(r"시$", "", w[0]) + w[1] if len(w) == 2 else p["sgg"]
    emd = p["emd"].split()[0]
    for s in bjd_list(""):
        if s["name"] != p["sido"]:
            continue
        for g in bjd_list("sgg", s["code"]):
            if g["name"] in (p["sgg"], p["sgg"].replace(" ", ""), sgg_key):
                for e in bjd_list("eub", s["code"], g["code"]):
                    if e["name"] == emd:
                        return g["code"], e["code"]
    raise GongsigaError(f"공시가격알리미 지역 목록에서 '{p['sido']} {p['sgg']} {emd}'를 찾지 못했습니다.")


# ---------------- 3. PDF ----------------

PRINT_CSS = """
@page { size: A4; margin: 15mm 12mm; }
body { font-family: 'Apple SD Gothic Neo', 'Malgun Gothic', Dotum, sans-serif; color:#424242; }
h1 { font-size:18px; margin:0 0 6px; }
.meta { font-size:11px; color:#666; margin:0 0 12px; line-height:1.6; }
ul.area { list-style:none; margin:0; padding:0 0 8px; overflow:hidden; font-size:12px; }
ul.area li { float:left; padding:0 20px 6px 0; }
table { clear:both; width:100%; text-align:center; border-spacing:0; border-collapse:collapse; font-size:12px; }
thead tr th { background:#f1f4f8; font-weight:bold; }
td, th { border:1px solid #777; padding:3px 2px; line-height:18px; }
tr { page-break-inside: avoid; }
.foot { font-size:10px; color:#888; margin-top:10px; }
"""


def build_html(rows: list[dict], area: str, p: dict, fetched_at: str) -> str:
    e = html.escape
    body = "".join(
        "<tr>" + "".join(f"<td>{e(str(v))}</td>" for v in (
            r.get("base_year", ""), r.get("addr", ""), r.get("jibun", ""),
            f"{r.get('gakuka_w', '')} 원/㎡", r.get("base_md", ""), r.get("notice_ymd", ""),
            r.get("etc_cntn") or "")) + "</tr>"
        for r in rows)
    road = f"도로명주소: {e(p['road'])}<br>" if p.get("road") else ""
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<title>개별공시지가 열람 - {e(area)}</title><style>{PRINT_CSS}</style></head><body>
<h1>개별공시지가 열람</h1>
<p class="meta">{road}법정동코드: {e(p['bjd'])}<br>
출처: 부동산공시가격알리미 ({SEARCH_PAGE})<br>조회일시: {e(fetched_at)}</p>
<ul class="area"><li>개별공시지가</li><li>총 : {len(rows)}개</li><li>열람지역 : {e(area)}</li></ul>
<table><colgroup><col width="85"><col><col width="110"><col width="120"><col width="60"><col width="80"><col width="70"></colgroup>
<thead><tr><th colspan="3">신청대상 토지</th><th colspan="4">확인내용</th></tr>
<tr><th>가격기준년도</th><th>토지소재지</th><th>지번</th><th>개별공시지가</th><th>기준일자</th><th>공시일자</th><th>비고</th></tr></thead>
<tbody>{body}</tbody></table>
<p class="foot">부동산공시가격알리미 열람 화면을 옮긴 자료이며 공적 증명서가 아닙니다.</p>
</body></html>"""


def find_chrome() -> str:
    for c in CHROME_CANDIDATES:
        if c and (Path(c).exists() or shutil.which(c)):
            return c if Path(c).exists() else shutil.which(c)
    raise GongsigaError("PDF를 만들 Chrome/Edge를 찾지 못했습니다. CHROME_PATH 환경변수로 경로를 알려 주세요.")


def html_to_pdf(html_path: Path, pdf_path: Path) -> None:
    with tempfile.TemporaryDirectory() as prof:
        cmd = [find_chrome(), "--headless", "--disable-gpu", "--no-pdf-header-footer",
               f"--user-data-dir={prof}", f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if not pdf_path.exists() or pdf_path.stat().st_size == 0:
        raise GongsigaError(f"PDF 만들기 실패: {r.stderr.strip()[:300]}")


# ---------------- 4. 이름 짓기 ----------------

def jibun_label(p: dict) -> str:
    return ("산" if p["san"] == "1" else "") + str(p["bun"]) + (f"-{p['ji']}" if p["ji"] else "")


def names(p: dict, area: str) -> tuple[str, str]:
    """폴더: 시도+시군구_법정동+본번 (예: 경기하남_덕풍동469) / 파일 앞부분: 시군구_법정동지번 (예: 하남_덕풍동469-8)"""
    parts = area.split()
    sido = SIDO_SHORT.get(p["bjd"][:2]) or (p.get("sido") or (parts[0] if parts else ""))[:2]
    sgg = p.get("sgg") or (parts[1] if len(parts) > 1 else "")
    sgg = re.sub(r"(시|군|구)$", "", sgg.split()[0]) if sgg else ""
    emd = (p.get("emd") or "").split()
    if not emd:  # --bjd로 조회해 주소 이름이 없을 때: 사이트 열람지역에서 지번 앞 단어
        emd = [w for w in parts[:-1] if re.search(r"(동|리|가)$", w)][-1:] or ["필지"]
    emd = emd[-1]
    folder = f"{sido}{sgg}_{emd}{'산' if p['san'] == '1' else ''}{p['bun']}"
    stem = f"{sgg}_{emd}{jibun_label(p)}"
    return folder, stem


# ---------------- 실행 ----------------

def run(args) -> int:
    if args.bjd:
        if not args.jibun:
            raise GongsigaError("--bjd를 쓸 때는 --jibun도 넣어 주세요 (예: --jibun 469-8).")
        p = parcel_from_bjd(args.bjd, args.jibun)
    else:
        if not args.address:
            raise GongsigaError("주소를 넣어 주세요. 예: python3 gongsiga.py \"경기도 하남시 덕풍동 469-8\"")
        res = resolve(args.address, args.pick)
        if res["status"] == "need_pick":
            print("주소 후보가 여러 개입니다. --pick 번호를 붙여 다시 실행하세요.")
            cands = res["candidates"]
            for i, a in enumerate(cands[:20], 1):
                print(f"  {i}. {a.get('jibunAddr')}  ({a.get('roadAddr')})")
            if len(cands) > 20:
                print(f"  … 외 {len(cands) - 20}개. 번지까지 넣어 다시 검색하세요.")
            return 2
        if res["status"] == "error":
            raise GongsigaError(res["error"])
        p = res["parcel"]

    reg, eub = site_codes(p) if not args.bjd else (p["bjd"][:5], p["bjd"][5:])
    rows = fetch_prices(reg, eub, p["san"], p["bun"], p["ji"])
    if args.years:
        y1, _, y2 = args.years.partition("-")
        y2 = y2 or y1
        rows = [r for r in rows if y1 <= str(r.get("base_year", "")).strip() <= y2]
    if not rows:
        print(f"조회 결과가 없습니다: 법정동코드 {p['bjd']} {jibun_label(p)}")
        return 3

    area = rows[0].get("full_addr_name") or rows[0].get("addr") or ""
    fetched_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    folder, stem = names(p, area)
    out_root = Path(args.out or os.environ.get("GONGSIGA_OUT_DIR") or "결과물").expanduser()
    out_dir = out_root / folder if not args.flat else out_root
    out_dir.mkdir(parents=True, exist_ok=True)
    base = out_dir / f"{stem}_개별공시지가_{dt.date.today():%Y%m%d}"
    pdf = base.with_suffix(".pdf")
    if pdf.exists() and not args.overwrite:
        raise GongsigaError(f"같은 이름의 파일이 있습니다: {pdf}  (덮어쓰려면 --overwrite)")

    html_path = base.with_suffix(".html")
    html_path.write_text(build_html(rows, area, p, fetched_at), encoding="utf-8")
    html_to_pdf(html_path, pdf)
    if not args.keep_html:
        html_path.unlink()
    if args.json:
        base.with_suffix(".json").write_text(json.dumps(
            {"parcel": p, "area": area, "fetched_at": fetched_at, "source": SEARCH_PAGE, "rows": rows},
            ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"열람지역: {area}")
    if p.get("road"):
        print(f"도로명주소: {p['road']}")
    if p.get("note"):
        print(f"참고: {p['note']}")
    print(f"총 {len(rows)}건")
    for r in rows[:5]:
        print(f"  {r.get('base_year')}  {r.get('gakuka_w')} 원/㎡  기준일 {r.get('base_md')}  공시일 {r.get('notice_ymd')}")
    if len(rows) > 5:
        print(f"  … 외 {len(rows) - 5}건")
    print(f"저장: {pdf}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="부동산공시가격알리미 개별공시지가 열람 결과를 PDF로 저장")
    ap.add_argument("address", nargs="?", help="도로명 또는 지번 주소")
    ap.add_argument("--pick", type=int, help="주소 후보가 여러 개일 때 고를 번호")
    ap.add_argument("--bjd", help="법정동코드 10자리 (주소 검색 없이 조회)")
    ap.add_argument("--jibun", help="--bjd와 함께 쓰는 지번 (예: 469-8, 산12-3)")
    ap.add_argument("--years", help="연도 범위 (예: 2020-2026, 2026)")
    ap.add_argument("--out", help="저장할 상위 폴더 (기본: 환경변수 GONGSIGA_OUT_DIR 또는 ./결과물)")
    ap.add_argument("--flat", action="store_true", help="필지별 하위 폴더를 만들지 않음")
    ap.add_argument("--json", action="store_true", help="조회 원자료 JSON도 저장")
    ap.add_argument("--keep-html", action="store_true", help="PDF를 만든 HTML도 남김")
    ap.add_argument("--overwrite", action="store_true", help="같은 이름 파일이 있으면 덮어씀")
    args = ap.parse_args(argv)
    try:
        return run(args)
    except GongsigaError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
