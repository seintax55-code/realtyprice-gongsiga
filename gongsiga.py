#!/usr/bin/env python3
"""부동산공시가격알리미(www.realtyprice.kr) 개별공시지가 열람 화면에서 [인쇄]를 눌러 뜨는 창을 그대로 PDF로 저장한다.

사이트를 실제 브라우저(설치된 Chrome, 화면 없이)로 열고, 시도·시군구·읍면동·지번을 넣어 조회한 뒤
[인쇄] 버튼을 눌러 뜨는 인쇄 창을 PDF로 저장한다. 인쇄 대화상자만 건너뛴다.

사용법
    .venv/bin/python gongsiga.py "경기도 하남시 덕풍동 469-8"
    .venv/bin/python gongsiga.py "경기도 하남시 대성로 313-1" --out ~/결과
    .venv/bin/python gongsiga.py --bjd 4145010800 --jibun 469-8     # 주소 검색 없이 법정동코드로
    .venv/bin/python gongsiga.py "덕풍동 469" --pick 2               # 주소 후보가 여러 개일 때
    .venv/bin/python gongsiga.py "…" --show                          # 브라우저 창을 띄워 과정 보기

주소 → 법정동코드 변환은 행정안전부 도로명주소 API(business.juso.go.kr)를 쓴다.
인증키는 저장소에 넣지 않는다. 환경변수 JUSO_API_KEY, 또는 .env 파일에서 읽는다
(GONGSIGA_ENV_FILE, ~/.secrets/gongsiga/.env, ~/.secrets/건물기준시가/.env 순서).

종료코드: 0 저장 완료, 1 오류, 2 주소 후보가 여러 개(--pick 필요), 3 조회 결과 없음.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SITE = "https://www.realtyprice.kr"
SEARCH_PAGE = SITE + "/notice/gsindividual/search.htm"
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

# 브라우저: 기본은 설치된 Google Chrome. GONGSIGA_BROWSER=msedge 또는 chromium(playwright install chromium 필요)
BROWSER_CHANNEL = os.environ.get("GONGSIGA_BROWSER", "chrome")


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


# ---------------- 2. 사이트 지역코드 ----------------

def bjd_list(gubun: str, sido: str = "", sgg: str = "") -> list[dict]:
    j = http_json(BJD_API, {"gbn": "1", "gubun": gubun, "sido": sido, "sgg": sgg}, referer=SEARCH_PAGE)
    return (j.get("model") or {}).get("list") or []


def site_codes(p: dict) -> tuple[str, str, str]:
    """사이트 선택상자에 넣을 (시도, 시군구, 읍면동) 코드. 법정동코드를 먼저 쓰고,
    사이트 코드와 다르면(행정구역 개편 등) 이름으로 다시 찾는다."""
    reg, eub = p["bjd"][:5], p["bjd"][5:]
    sido = reg[:2]
    if any(g["code"] == reg for g in bjd_list("sgg", sido)) and any(e["code"] == eub for e in bjd_list("eub", sido, reg)):
        return sido, reg, eub
    if not p.get("sgg"):
        raise GongsigaError(f"공시가격알리미 지역 목록에 법정동코드 {p['bjd']}가 없습니다. 주소로 다시 조회해 보세요.")
    # 사이트는 '고양시 덕양구'를 '고양덕양구'로 적는다
    w = p["sgg"].split()
    sgg_key = re.sub(r"시$", "", w[0]) + w[1] if len(w) == 2 else p["sgg"]
    emd = p["emd"].split()[0]
    for s in bjd_list(""):
        for g in bjd_list("sgg", s["code"]):
            if g["name"] in (p["sgg"], p["sgg"].replace(" ", ""), sgg_key):
                for e in bjd_list("eub", s["code"], g["code"]):
                    if e["name"] == emd:
                        return s["code"], g["code"], e["code"]
    raise GongsigaError(f"공시가격알리미 지역 목록에서 '{p['sido']} {p['sgg']} {emd}'를 찾지 못했습니다.")


# ---------------- 3. 사이트에서 조회 → [인쇄] 창 → PDF ----------------

# 크롬에서 인쇄할 때 기본으로 붙는 머리글(날짜·제목)과 바닥글(쪽 번호)
HEADER = ('<div style="font-size:8px;width:100%;padding:0 10mm;display:flex;justify-content:space-between;">'
          '<span class="date"></span><span class="title"></span><span></span></div>')
FOOTER = ('<div style="font-size:8px;width:100%;padding:0 10mm;text-align:right;">'
          '<span class="pageNumber"></span>/<span class="totalPages"></span></div>')

# 사이트의 pagePrint()는 새 창에 표를 쓰고 window.print()를 부른다. 인쇄 대화상자만 막는다.
NO_PRINT_DIALOG = """() => {
  if (window.__gsHooked) return; window.__gsHooked = true;
  const open0 = window.open;
  window.open = function () { const w = open0.apply(this, arguments); try { w.print = function () {}; } catch (e) {} return w; };
}"""


def print_from_site(codes: tuple[str, str, str], p: dict, pdf_path: Path, show: bool, header_footer: bool) -> dict:
    try:
        from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
    except ImportError:
        raise GongsigaError("playwright가 없습니다. 저장소 폴더에서 다음을 실행하세요: "
                            "python3 -m venv .venv && .venv/bin/pip install -r requirements.txt")
    sido, reg, eub = codes
    alerts = []
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel=BROWSER_CHANNEL, headless=not show)
        except Exception as e:
            raise GongsigaError(f"브라우저({BROWSER_CHANNEL})를 열지 못했습니다: {str(e).splitlines()[0]}")
        try:
            ctx = browser.new_context(locale="ko-KR", user_agent=UA)
            ctx.set_default_timeout(30000)
            page = ctx.new_page()
            page.on("dialog", lambda d: (alerts.append(d.message), d.accept()))
            page.goto(SEARCH_PAGE, wait_until="domcontentloaded")
            # 접속자가 많으면 대기 화면(넷퍼넬)을 거친다. 조회 화면이 나올 때까지 기다린다.
            page.wait_for_selector(f"#sido_list option[value='{sido}']", state="attached", timeout=120000)
            f = "#bjdForm "
            page.select_option(f + "#sido_list", sido)
            page.wait_for_selector(f"#sgg_list option[value='{reg}']", state="attached")
            page.select_option(f + "#sgg_list", reg)
            page.wait_for_selector(f"#eub_list option[value='{eub}']", state="attached")
            page.select_option(f + "#eub_list", eub)
            page.select_option(f + "select[name=san]", "2" if p["san"] == "1" else "1")   # 사이트: 1 일반, 2 산
            page.fill(f + "input[name=bun1]", str(p["bun"]))
            page.fill(f + "input[name=bun2]", str(p["ji"]) if p["ji"] else "")
            page.click("input[type=image][onclick*='goPage(1)']")
            try:
                page.wait_for_function(r"""() => { const t = document.querySelector('#listTitle');
                    return t && /총 :\s*\d+/.test(t.innerText) && document.querySelector('#dataList tr'); }""")
            except PWTimeout:
                raise GongsigaError("조회 결과가 오지 않았습니다." + (f" 사이트 알림: {alerts[-1]}" if alerts else ""))
            title = page.inner_text("#listTitle")
            total = int(re.search(r"총 :\s*(\d+)", title).group(1))
            area = (re.search(r"열람지역 :[ \t]*([^\n]*)", title) or [None, ""])[1].strip()
            if total == 0:
                return {"total": 0, "area": area, "rows": []}

            page.evaluate(NO_PRINT_DIALOG)
            with ctx.expect_page() as pop_info:
                page.click("#listTitle li.print a")
            pop = pop_info.value
            pop.wait_for_load_state()
            pop.wait_for_selector("table tbody tr", state="attached")
            rows = pop.eval_on_selector_all(
                "table tbody tr", "trs => trs.map(tr => Array.from(tr.cells).map(td => td.innerText.trim()))")
            pop.emulate_media(media="print")
            pop.pdf(path=str(pdf_path), format="A4", print_background=True,
                    display_header_footer=header_footer, header_template=HEADER, footer_template=FOOTER,
                    margin={"top": "12mm", "bottom": "12mm", "left": "10mm", "right": "10mm"})
            return {"total": total, "area": area, "rows": rows}
        finally:
            browser.close()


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
            raise GongsigaError("주소를 넣어 주세요. 예: gongsiga.py \"경기도 하남시 덕풍동 469-8\"")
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

    codes = site_codes(p)
    out_root = Path(args.out or os.environ.get("GONGSIGA_OUT_DIR") or "결과물").expanduser()
    tmp_pdf = out_root / f".gongsiga_tmp_{os.getpid()}.pdf"
    out_root.mkdir(parents=True, exist_ok=True)
    try:
        got = print_from_site(codes, p, tmp_pdf, args.show, not args.no_header_footer)
        if got["total"] == 0:
            print(f"조회 결과가 없습니다: {got['area'] or p['bjd']} {jibun_label(p)}")
            return 3
        folder, stem = names(p, got["area"])
        out_dir = out_root if args.flat else out_root / folder
        out_dir.mkdir(parents=True, exist_ok=True)
        pdf = out_dir / f"{stem}_개별공시지가_{dt.date.today():%Y%m%d}.pdf"
        if pdf.exists() and not args.overwrite:
            raise GongsigaError(f"같은 이름의 파일이 있습니다: {pdf}  (덮어쓰려면 --overwrite)")
        tmp_pdf.replace(pdf)
    finally:
        if tmp_pdf.exists():
            tmp_pdf.unlink()

    rows = got["rows"]
    print(f"열람지역: {got['area']}")
    if p.get("road"):
        print(f"도로명주소: {p['road']}")
    if p.get("note"):
        print(f"참고: {p['note']}")
    print(f"총 {got['total']}건 (인쇄 창 표 {len(rows)}행)")
    if len(rows) < got["total"]:
        print("주의: 사이트 인쇄 창에 일부 행만 나왔습니다. 사이트 화면의 쪽 넘김을 확인하세요.")
    for r in rows[:5]:
        if len(r) >= 6:
            print(f"  {r[0]}  {r[3]}  기준일 {r[4]}  공시일 {r[5]}")
    if len(rows) > 5:
        print(f"  … 외 {len(rows) - 5}건")
    print(f"저장: {pdf}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="부동산공시가격알리미 개별공시지가 [인쇄] 창을 PDF로 저장")
    ap.add_argument("address", nargs="?", help="도로명 또는 지번 주소")
    ap.add_argument("--pick", type=int, help="주소 후보가 여러 개일 때 고를 번호")
    ap.add_argument("--bjd", help="법정동코드 10자리 (주소 검색 없이 조회)")
    ap.add_argument("--jibun", help="--bjd와 함께 쓰는 지번 (예: 469-8, 산12-3)")
    ap.add_argument("--out", help="저장할 상위 폴더 (기본: 환경변수 GONGSIGA_OUT_DIR 또는 ./결과물)")
    ap.add_argument("--flat", action="store_true", help="필지별 하위 폴더를 만들지 않음")
    ap.add_argument("--overwrite", action="store_true", help="같은 이름 파일이 있으면 덮어씀")
    ap.add_argument("--no-header-footer", action="store_true", help="인쇄 머리글(날짜·제목)·쪽 번호를 넣지 않음")
    ap.add_argument("--show", action="store_true", help="브라우저 창을 띄워서 진행 (확인용)")
    args = ap.parse_args(argv)
    try:
        return run(args)
    except GongsigaError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
