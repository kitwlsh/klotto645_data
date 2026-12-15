"""로또 6/45 당첨번호를 lotto645.json 에 이어 붙이는 로봇.

출처
  ① 동행복권 공식 JSON  /lt645/selectPstLt645InfoNew.do  (2026-12 개편 후 결과 페이지가 쓰는 주소, 한 번에 10회차)
  ② 네이버 검색   ③ 다음 검색  — 교차 확인용

저장 규칙 (🔴 잘못된 번호는 모든 사용자에게 퍼지므로 «두 출처 일치»일 때만 저장한다)
  - ①이 준 회차는 ②·③ 중 **하나 이상과 번호가 같아야** 저장한다.
  - ①이 응답하지 않으면 ②와 ③이 **서로 같을 때만** 저장한다.
  - 출처끼리 번호가 **다르면 저장하지 않고 실패**로 끝낸다(이슈가 열린다).
  - 아직 아무 출처에도 없으면(추첨 직후 등) 실패가 아니다 — 다음 실행이 다시 본다.
  - 이미 저장된 회차는 절대 고치지 않는다(validate.py가 한 번 더 막는다).

lotto645.json 이 없으면 ①에서 1회부터 전부 받아 만든다(시드). 시드는 ①만 쓰므로 사람이 따로 대조한다.

생존 신호: last_run.json — 상태·처음 확인 시각(firstSeenKst)을 남겨 «추첨 후 몇 분 만에 올라오는지»를 잰다.
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DATA = "lotto645.json"
HEARTBEAT = "last_run.json"
KST = dt.timezone(dt.timedelta(hours=9))
ROUND1_DRAW = dt.datetime(2002, 12, 7, 20, 35, tzinfo=KST)  # 1회 추첨(토) — 매주 토요일 20:35경 추첨

DH = "https://www.dhlottery.co.kr"
DH_API = DH + "/lt645/selectPstLt645InfoNew.do"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# 추첨 뒤 이 시간이 지나도 새 회차를 아무 데서도 못 받으면 «늦음»으로 실패 처리한다(이슈로 알림).
LATE_AFTER = dt.timedelta(hours=14)  # 토 20:35 + 14h = 일 10:35


def now_kst():
    return dt.datetime.now(KST)


def expected_latest(at):
    """그 시각까지 추첨이 끝났어야 하는 마지막 회차(시각 기준 계산)."""
    return (at - ROUND1_DRAW) // dt.timedelta(weeks=1) + 1


def draw_time(rnd):
    return ROUND1_DRAW + dt.timedelta(weeks=rnd - 1)


def http_get(url, headers=None, timeout=20, tries=3):
    h = {"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"}
    h.update(headers or {})
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(3_000_000).decode("utf-8", "replace")
        except Exception as e:  # 동행복권은 요청 3번에 1번꼴로 끊긴다(12-15 실측) → 잠깐 쉬고 다시
            last = e
            time.sleep(3 * (i + 1))
    raise last


# ───────────────────────── 출처 ① 동행복권 공식 JSON ─────────────────────────

def dh_query(**params):
    url = DH_API + "?" + urllib.parse.urlencode(params)
    body = http_get(url, headers={"X-Requested-With": "XMLHttpRequest",
                                  "Referer": DH + "/lt645/result",
                                  "Accept": "application/json"})
    lst = json.loads(body)["data"]["list"]
    out = {}
    for x in lst:
        nums = sorted(int(x[f"tm{i}WnNo"]) for i in range(1, 7))
        ymd = str(x["ltRflYmd"])
        out[int(x["ltEpsd"])] = {"date": f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}",
                                 "numbers": nums, "bonus": int(x["bnsWnNo"])}
    return out


def dh_newer_than(cursor):
    """cursor 회차보다 새 회차들(없으면 빈 dict). 'latest'는 한 번에 최대 10개까지 준다."""
    got = {}
    while True:
        part = {r: v for r, v in dh_query(srchDir="latest", srchCursorLtEpsd=cursor).items() if r > cursor}
        if not part:
            return got
        got.update(part)
        cursor = max(part)
        time.sleep(1)


def dh_all():
    """1회부터 최신까지 전부(시드용). 최신 10개 → older 커서로 거슬러 내려간다."""
    got = dh_query(srchDir="center", srchLtEpsd=expected_latest(now_kst()))
    while min(got) > 1:
        time.sleep(1.2)  # 상대 서버에 부담을 주지 않게
        part = dh_query(srchDir="older", srchCursorLtEpsd=min(got))
        if not part or min(part) >= min(got):
            raise RuntimeError(f"older 페이지가 줄지 않음(min={min(got)})")
        got.update(part)
        print(f"  시드 진행: {min(got)}회까지", flush=True) if min(got) % 100 < 10 else None
    return got


# ───────────────────────── 출처 ②③ 검색 결과 ─────────────────────────

BALL = re.compile(r'class="[^"]*(?:ball|num)[^"]*"[^>]*>\s*(\d{1,2})\s*<')
# 위젯이 «지금 보여 주는 회차» 표시(2026-12-15 실측). 공 앞에는 회차 선택 목록(1~최신 전부)이 있어서
# 가장 가까운 'N회'를 읽으면 늘 '1회'가 잡힌다 → 출처마다 정확한 자리를 읽는다.
NAVER_SHOWN = re.compile(r'_select_trigger[^>]*>\s*(\d{1,4})회차')
DAUM_SHOWN = re.compile(r'class="f_red">\s*(\d{1,4})회</span>\s*당첨번호')


def balls_for_round(html, rnd, shown_re):
    """검색 결과의 로또 위젯에서 공 7개를 읽는다. 위젯이 보여 주는 회차가 요청 회차와 같을 때만 믿는다
    (추첨 직후엔 위젯이 **지난 회차**를 보여 주므로, 이 확인이 없으면 지난 번호를 새 회차로 저장하게 된다).
    표시를 못 찾으면(페이지 구조 변경) 믿지 않는다 — 다른 출처와의 일치 규칙이 저장 여부를 정한다."""
    s = shown_re.search(html)
    if not s or int(s.group(1)) != rnd:
        return None
    m = BALL.search(html, s.end())
    if not m:
        return None
    nums = [int(x) for x in BALL.findall(html[m.start():m.start() + 6000])[:7]]
    if len(nums) < 7:
        return None
    return {"numbers": sorted(nums[:6]), "bonus": nums[6]}


def naver(rnd):
    q = urllib.parse.quote(f"로또 {rnd}회 당첨번호")
    return balls_for_round(http_get(f"https://search.naver.com/search.naver?query={q}"), rnd, NAVER_SHOWN)


def daum(rnd):
    q = urllib.parse.quote(f"로또 {rnd}회 당첨번호")
    return balls_for_round(http_get(f"https://search.daum.net/search?w=tot&q={q}"), rnd, DAUM_SHOWN)


def safe(fn, *a):
    try:
        return fn(*a), ""
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"[:160]


def same(a, b):
    return a and b and a["numbers"] == b["numbers"] and a["bonus"] == b["bonus"]


# ───────────────────────── 본체 ─────────────────────────

def load():
    if not os.path.exists(DATA):
        return None
    with open(DATA, encoding="utf-8") as f:
        return json.load(f)


def save(draws):
    rounds = sorted(draws)
    doc = {
        "schema": 1,
        "note": "로또 6/45 당첨번호. draws 한 줄 = [회차, 추첨일, 번호1~6(오름차순), 보너스]. "
                "이미 있는 줄은 바뀌지 않고 새 회차만 뒤에 붙는다.",
        "updatedAt": now_kst().isoformat(timespec="seconds"),
        "latestRound": rounds[-1],
        "count": len(rounds),
        "draws": [[r, draws[r]["date"], *draws[r]["numbers"], draws[r]["bonus"]] for r in rounds],
    }
    # 한 회차 한 줄로 쓴다 — git diff가 «새 줄 추가»로만 보여서 사람이 검토하기 쉽다
    lines = [f"    {json.dumps(d, ensure_ascii=False)}" for d in doc["draws"]]
    head = {k: v for k, v in doc.items() if k != "draws"}
    text = json.dumps(head, ensure_ascii=False, indent=2)[:-2] + ',\n  "draws": [\n' + ",\n".join(lines) + "\n  ]\n}\n"
    with open(DATA, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def main():
    t = now_kst()
    hb = {"status": "ok", "ranAtKst": t.isoformat(timespec="seconds"), "expectedLatest": expected_latest(t),
          "added": [], "firstSeenKst": {}, "notes": []}
    try:
        with open(HEARTBEAT, encoding="utf-8") as f:
            hb["firstSeenKst"] = json.load(f).get("firstSeenKst", {})
    except Exception:
        pass

    doc = load()
    if doc is None:
        print("lotto645.json 없음 → 동행복권에서 1회부터 전부 받는다(시드)")
        draws = dh_all()
        save(draws)
        hb["added"] = [min(draws), max(draws)]
        hb["notes"].append("seed from dhlottery only — 사람이 따로 대조할 것")
        write_hb(hb)
        print(f"시드 완료: {len(draws)}개 회차")
        return 0

    draws = {d[0]: {"date": d[1], "numbers": list(d[2:8]), "bonus": d[8]} for d in doc["draws"]}
    have = max(draws)
    want = expected_latest(t)
    if have >= want:
        print(f"최신이다(보유 {have} · 기대 {want}) — 할 일 없음")
        if os.environ.get("CHECK_SOURCES") == "1":
            return check_sources(have, draws[have])
        hb["notes"].append("up to date")
        write_hb(hb)
        return 0

    official, err = safe(dh_newer_than, have)
    if err:
        hb["notes"].append(f"동행복권 실패: {err}")
        official = {}
    print(f"보유 {have} · 기대 {want} · 동행복권 새 회차 {sorted(official)}")

    failed = False
    for rnd in range(have + 1, want + 1):
        a = official.get(rnd)
        b, eb = safe(naver, rnd)
        time.sleep(1)
        c, ec = safe(daum, rnd)
        time.sleep(1)
        tag = f"{rnd}회: 동행복권={a and a['numbers']}+{a and a['bonus']} 네이버={b and b['numbers']} 다음={c and c['numbers']}"
        print(tag, eb, ec)
        if a and (same(a, b) or same(a, c)):
            pick = a
        elif not a and same(b, c):
            pick = {"date": draw_time(rnd).date().isoformat(), **b}
            hb["notes"].append(f"{rnd}회는 동행복권 없이 네이버=다음 일치로 저장")
        elif (a and b and not same(a, b)) or (a and c and not same(a, c)) or (b and c and not same(b, c)):
            hb["notes"].append("🚨 출처끼리 번호가 다름 — 저장 안 함: " + tag)
            failed = True
            break
        else:
            # 아직 어디에도 없거나 한 곳에만 있다 → 기다린다. 추첨 뒤 오래 지났으면 «늦음»으로 알린다.
            if t - draw_time(rnd) > LATE_AFTER:
                hb["notes"].append(f"🚨 {rnd}회가 추첨 {LATE_AFTER} 뒤에도 두 출처에서 확인되지 않음: " + tag)
                failed = True
            else:
                hb["notes"].append(f"{rnd}회 아직 확인 안 됨(대기): " + tag)
            break
        draws[rnd] = pick
        hb["added"].append(rnd)
        hb["firstSeenKst"].setdefault(str(rnd), t.isoformat(timespec="seconds"))
        # «추첨 후 몇 분 만에 받았나» — 로봇 실행 간격만큼 늦게 잡히므로 상한값이다
        mins = int((t - draw_time(rnd)).total_seconds() // 60)
        hb["notes"].append(f"{rnd}회 저장 — 추첨(20:35) 뒤 {mins}분 이내에 두 출처 확인")

    # 최근 10회차 기록만 남긴다
    hb["firstSeenKst"] = dict(sorted(hb["firstSeenKst"].items(), key=lambda kv: int(kv[0]))[-10:])
    if hb["added"]:
        save(draws)
    if failed:
        hb["status"] = "error"
    write_hb(hb)
    print(json.dumps(hb, ensure_ascii=False, indent=2))
    return 1 if failed else 0


def check_sources(rnd, saved):
    """출처 점검(코드 변경·수동 실행 때): 저장된 최신 회차를 세 출처에서 다시 받아 비교한다. 파일은 건드리지 않는다.
    결과는 notice 주석으로 남긴다 — 로그는 로그인해야 API로 읽히지만 주석은 공개된다."""
    got = {"동행복권": safe(lambda: dh_query(srchDir="center", srchLtEpsd=rnd).get(rnd)),
           "네이버": safe(naver, rnd), "다음": safe(daum, rnd)}
    marks = {k: ("일치" if same(v, saved) else "다름!" if v else f"못 받음 {e}") for k, (v, e) in got.items()}
    print(f"::notice title=출처 점검 {rnd}회::" + " / ".join(f"{k}: {m}" for k, m in marks.items()))
    bad = any(m == "다름!" for m in marks.values())
    return 1 if bad or sum(m == "일치" for m in marks.values()) < 2 else 0


def write_hb(hb):
    with open(HEARTBEAT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(hb, f, ensure_ascii=False, indent=2)
        f.write("\n")


if __name__ == "__main__":
    sys.exit(main())
