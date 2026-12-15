"""lotto645.json 검사 — 실패하면 0이 아닌 값으로 끝나 push를 막는다.

1) 형식: 회차·추첨일·번호 6개(1~45, 서로 다름, 오름차순)·보너스(1~45, 번호와 겹치지 않음)
2) 회차가 1부터 빠짐없이 이어지고, 추첨일이 정확히 7일씩 늘어난다
3) 🔴 불변: 직전 커밋(HEAD)의 회차는 한 줄도 바뀌거나 사라지면 안 된다 — 뒤에 붙이기만 허용
"""
import datetime as dt
import json
import subprocess
import sys

DATA = "lotto645.json"


def fail(msg):
    print("❌ " + msg)
    sys.exit(1)


def check(doc):
    draws = doc.get("draws")
    if not isinstance(draws, list) or not draws:
        fail("draws가 비었거나 목록이 아니다")
    prev_date = None
    for i, d in enumerate(draws):
        if not (isinstance(d, list) and len(d) == 9):
            fail(f"{i}번째 줄 형식이 다르다: {d}")
        rnd, date, nums, bonus = d[0], d[1], d[2:8], d[8]
        if rnd != i + 1:
            fail(f"회차가 이어지지 않는다: {i + 1}회 자리에 {rnd}")
        if not all(isinstance(n, int) and 1 <= n <= 45 for n in nums + [bonus]):
            fail(f"{rnd}회 번호 범위 오류: {d}")
        if len(set(nums)) != 6 or nums != sorted(nums):
            fail(f"{rnd}회 번호 중복·정렬 오류: {nums}")
        if bonus in nums:
            fail(f"{rnd}회 보너스가 번호와 겹친다: {d}")
        day = dt.date.fromisoformat(date)
        if day.weekday() != 5:
            fail(f"{rnd}회 추첨일이 토요일이 아니다: {date}")
        if prev_date and (day - prev_date).days != 7:
            fail(f"{rnd}회 추첨일 간격이 7일이 아니다: {prev_date} → {date}")
        prev_date = day
    if doc.get("latestRound") != draws[-1][0] or doc.get("count") != len(draws):
        fail("latestRound/count가 draws와 맞지 않는다")


def check_immutable(doc):
    try:
        old = subprocess.run(["git", "show", f"HEAD:{DATA}"], capture_output=True, text=True,
                             encoding="utf-8", check=True).stdout
    except subprocess.CalledProcessError:
        print("ℹ️ 직전 커밋에 파일이 없다(첫 시드) — 불변 검사 건너뜀")
        return
    before = json.loads(old)["draws"]
    after = doc["draws"]
    if len(after) < len(before):
        fail(f"회차가 줄었다: {len(before)} → {len(after)}")
    for b, a in zip(before, after):
        if b != a:
            fail(f"🚨 이미 저장된 회차가 바뀌었다: {b} → {a}")
    print(f"✅ 불변 확인: 기존 {len(before)}회차 그대로 · 새로 붙은 것 {len(after) - len(before)}개")


def main():
    with open(DATA, encoding="utf-8") as f:
        doc = json.load(f)
    check(doc)
    check_immutable(doc)
    print(f"✅ 검사 통과: 1~{doc['latestRound']}회")


if __name__ == "__main__":
    main()
