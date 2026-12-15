"""GitHub Actions 컴퓨터(해외 IP)에서 당첨번호 출처에 닿는지 실측한다.

일회성 시험용이다. 결과는 표준 출력과 Actions 요약(GITHUB_STEP_SUMMARY)에 표로 남긴다.
어떤 출처도 데이터를 쓰지 않는다 — 읽기(GET)만 한다.
"""
import json
import os
import re
import socket
import time
import urllib.error
import urllib.request

UA_MOBILE = ("Mozilla/5.0 (Linux; Android 15; SM-S928N) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36")
UA_DESKTOP = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

ROUND = 1254
EXPECTED = ([24, 33, 36, 39, 41, 43], 23)  # 2026-12-13 추첨 — 사용자 폰 DB·네이버와 대조해 확인한 값


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def get(url, ua=UA_MOBILE, follow=True, timeout=20):
    """(상태, 최종 URL 또는 Location, 본문 문자열, 걸린 초, 오류) 를 돌려준다."""
    opener = urllib.request.build_opener() if follow else urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Language": "ko-KR,ko;q=0.9"})
    t0 = time.time()
    try:
        with opener.open(req, timeout=timeout) as r:
            body = r.read(2_000_000).decode("utf-8", "replace")
            return r.status, r.geturl(), body, time.time() - t0, ""
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location", "") if e.headers else ""
        return e.code, loc, "", time.time() - t0, ""
    except Exception as e:  # 타임아웃·연결 거부·DNS 등
        return None, "", "", time.time() - t0, f"{type(e).__name__}: {e}"[:120]


def balls_from_html(body):
    """동행복권 옛 결과 페이지·네이버 위젯에서 공 숫자를 긁는다(앱 셀렉터와 같은 클래스 이름 기준)."""
    for pat in (r'class="ball_645[^"]*"[^>]*>\s*(\d{1,2})\s*<',
                r'class="(?:ball|num)[^"]*"[^>]*>\s*(\d{1,2})\s*<'):
        nums = [int(x) for x in re.findall(pat, body)]
        if len(nums) >= 7:
            return nums[:7]
    return []


def verdict(nums):
    if len(nums) < 7:
        return "번호 못 찾음"
    main, bonus = nums[:6], nums[6]
    return "✅ 번호 일치" if (sorted(main), bonus) == (EXPECTED[0], EXPECTED[1]) else f"⚠️ 다름 {nums}"


rows = []


def probe(name, url, ua=UA_MOBILE, follow=True, parse=None):
    st, final, body, sec, err = get(url, ua=ua, follow=follow)
    note = err
    if not err:
        if parse == "balls":
            note = verdict(balls_from_html(body))
        elif parse == "balls_any":
            nums = balls_from_html(body)
            note = f"번호 찾음 {nums}" if nums else "번호 못 찾음"
        elif parse == "json":
            try:
                j = json.loads(body)
                nums = [j.get(f"drwtNo{i}") for i in range(1, 7)] + [j.get("bnusNo")]
                note = verdict(nums) if all(nums) else f"JSON이지만 번호 없음(returnValue={j.get('returnValue')})"
            except Exception:
                note = "JSON 아님"
        elif parse == "title":
            m = re.search(r"<title>(.*?)</title>", body, re.S)
            note = (m.group(1).strip()[:60] if m else "") + f" · {len(body)}자"
    rows.append((name, st, final[:90], f"{sec:.1f}s", note))
    print(f"[{name}] status={st} final={final[:120]} {sec:.1f}s {note}", flush=True)
    time.sleep(1.5)  # 상대 서버에 부담을 주지 않게 천천히


def main():
    # 이 컴퓨터가 어디 있는지(해외 IP인지) 기록 — 출처가 막혔을 때 이유를 가르기 위해서
    st, _, body, _, err = get("https://ipinfo.io/json", ua=UA_DESKTOP)
    try:
        info = json.loads(body)
        where = f"{info.get('country')} · {info.get('org')}"
    except Exception:
        where = err or f"status {st}"
    print("러너 위치:", where)

    try:
        print("DNS www.dhlottery.co.kr →", socket.gethostbyname("www.dhlottery.co.kr"))
    except Exception as e:
        print("DNS 실패:", e)

    dh = "https://www.dhlottery.co.kr"
    probe("동행복권 홈", dh + "/", ua=UA_DESKTOP, parse="title")
    probe("동행복권 옛 HTML(앱 1순위)", f"{dh}/gameResult.do?method=byWin&drwNo={ROUND}", follow=False)
    probe("동행복권 옛 JSON(앱 2순위)", f"{dh}/common.do?method=getLottoNumber&drwNo={ROUND}", follow=False)
    probe("동행복권 새 결과 페이지", f"{dh}/lt645/result", ua=UA_DESKTOP, parse="title")
    probe("동행복권 새 결과 페이지(회차)", f"{dh}/lt645/result?drwNo={ROUND}", ua=UA_DESKTOP, parse="title")

    nv = "https://search.naver.com/search.naver?query="
    q = urllib.request.quote
    probe("네이버(앱 3순위·최신)", nv + q(f"{ROUND}회로또당첨번호"), parse="balls")
    probe("네이버(데스크톱 UA)", nv + q(f"로또 {ROUND}회 당첨번호"), ua=UA_DESKTOP, parse="balls")
    probe("네이버(옛 회차 1000)", nv + q("1000회로또당첨번호"), parse="balls_any")

    # 2차: 홈은 열리므로 홈 HTML에 최신 회차·번호가 있는지, 새 페이지가 부르는 데이터 주소가 있는지 본다
    st, _, home, sec, err = get(dh + "/", ua=UA_DESKTOP)
    if home:
        rnd = sorted(set(re.findall(r"(\d{4})\s*회", home)))[-5:]
        nums = [int(x) for x in re.findall(r'class="[^"]*(?:ball|num)[^"]*"[^>]*>\s*(\d{1,2})\s*<', home)][:14]
        rows.append(("홈 안의 회차·숫자", st, f"회차후보 {rnd}", f"{sec:.1f}s", f"숫자 {nums}"))
        js = sorted(set(re.findall(r'src="([^"]+\.js)[^"]*"', home)))
        rows.append(("홈의 스크립트", st, " ".join(j.rsplit('/', 1)[-1] for j in js)[:300], "", ""))
        eps = sorted(set(re.findall(r'["\'](/[A-Za-z0-9_/]*(?:lt645|Lt645|wn|Wn|drw|Drw|epsd|Epsd)[A-Za-z0-9_/.]*)["\']', home)))
        rows.append(("홈의 데이터 주소 후보", st, " ".join(eps)[:400], "", ""))
        # 스크립트 파일 안의 주소도 훑는다(새 결과 페이지의 데이터 호출을 찾기 위해)
        found = set()
        for j in js[:15]:
            u = j if j.startswith("http") else dh + j
            s2, _, body, _, _ = get(u, ua=UA_DESKTOP, timeout=15)
            for m in re.findall(r'["\'](/[A-Za-z0-9_/]*(?:lt645|wn|Wn|drw|Drw|epsd|Epsd|Rslt|rslt)[A-Za-z0-9_/.]*)["\']', body or ""):
                found.add(m)
            time.sleep(0.5)
        rows.append(("스크립트 안 데이터 주소", "", " ".join(sorted(found))[:600], "", ""))

    # 3차: 새 결과 페이지가 번호를 불러오는 데이터 주소(.do / url:)를 찾고, 찾으면 1254회로 불러 본다
    st, _, res, sec, err = get(dh + "/lt645/result", ua=UA_DESKTOP)
    if res:
        has = [k for k in ("1254", "24", "drwNo", "ltEpsd", "wnNo") if k in res]
        eps = sorted(set(re.findall(r'["\'](/[A-Za-z0-9_/]+\.do)["\']', res)))
        urls = sorted(set(re.findall(r'url\s*:\s*["\']([^"\']+)["\']', res)))
        rows.append(("결과페이지 .do 주소", st, " ".join(eps)[:700], f"{sec:.1f}s", f"포함 키워드 {has}"))
        rows.append(("결과페이지 url: 호출", st, " ".join(urls)[:700], "", ""))
        # 결과 페이지 안 ajax 근처 문맥(파라미터 이름을 알기 위해)
        for m in list(re.finditer(r'url\s*:\s*["\'][^"\']*(?:lt645|Wn|wn|Epsd|epsd|Rslt|rslt)[^"\']*["\']', res))[:3]:
            ctx = re.sub(r"\s+", " ", res[max(0, m.start() - 150): m.end() + 250])
            rows.append(("ajax 문맥", "", ctx[:400], "", ""))
        for u in [x for x in urls + eps if re.search(r"lt645|Wn|wn|Epsd|epsd|Rslt|rslt", x)][:4]:
            full = u if u.startswith("http") else dh + u
            sep = "&" if "?" in full else "?"
            s3, f3, b3, t3, e3 = get(f"{full}{sep}srchLtEpsd={ROUND}&drwNo={ROUND}", ua=UA_DESKTOP)
            rows.append(("호출 시험", s3, full[:90], f"{t3:.1f}s", (e3 or re.sub(r"\s+", " ", b3)[:300])))
            time.sleep(1)

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    lines = [f"## 출처 접속 실측 — 러너 위치: {where}", "",
             "| 출처 | 상태 | 최종 URL / Location | 시간 | 판정 |", "|---|---|---|---|---|"]
    lines += [f"| {a} | {b} | {c} | {d} | {e} |" for a, b, c, d, e in rows]
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    # 실행 요약·로그는 로그인해야 API로 읽히지만, 주석(annotation)은 공개 저장소에서 누구나 읽힌다.
    # 그래서 같은 결과를 notice로도 남긴다(실행 화면 상단에도 보인다).
    # ⚠️ 주석은 단계당 10개 남짓만 남는다 → 전체를 주석 **하나**에 여러 줄(%0A)로 담는다
    body = "%0A".join([f"러너 위치: {where}"] + [f"[{a}] status={b} | {c} | {d} | {e}" for a, b, c, d, e in rows])
    print(f"::notice title=출처 접속 실측 결과::{body}")


if __name__ == "__main__":
    main()
