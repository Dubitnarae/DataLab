"""합금 조성 → 비정질 형성 지표(ΔHmix·ΔSmix·δ·Ω). 화면은 gui/alloy_tab.py.

데이터: data/pair_enthalpies.tsv(Miedema 액상 혼합 엔탈피)·elements.csv 의 반지름(Miracle)·녹는점은
matminer(BSD-3, data/LICENSE.matminer.txt)에서 옴. 반지름은 자료마다 달라 다른 논문의 δ 와 바로 비교하지 않는다.
"""

from __future__ import annotations

import csv
import math
import re
from functools import lru_cache
from importlib import resources
from itertools import combinations

R = 8.314  # J/(mol·K)
NO_OMEGA = {"C", "N", "P"}  # 녹는점이 승화·기체·백린 값이라 합금의 Tm 계산에 맞지 않음
_ATOMIC = re.compile(r"([A-Z][a-z]?)(\d+\.?\d*|\.\d+)?")
_DASH_PART = re.compile(r"(\d+\.?\d*|\.\d+)?([A-Z][a-z]?)(\d+\.?\d*|\.\d+)?")


@lru_cache
def _tables() -> tuple[dict, dict]:
    data = resources.files("datalab").joinpath("data")
    el = {r["symbol"]: {k: float(r[k]) for k in ("mass", "radius_pm", "melting_K")}
          for r in csv.DictReader(data.joinpath("elements.csv").read_text(encoding="utf-8").splitlines())}
    pairs = {}
    for line in data.joinpath("pair_enthalpies.tsv").read_text(encoding="utf-8").splitlines()[1:]:
        a, b, h = line.split()
        pairs[frozenset((a, b))] = float(h)
    return el, pairs


def _scaled(d: dict) -> dict:
    total = sum(d.values())
    return {e: v / total * 100 for e, v in d.items()}


def parse(text: str) -> tuple[dict, dict, float]:
    """조성식 → (at%, wt%, 적은 숫자의 합계). Fe78Si9B13 은 at%, 하이픈이 있는 Fe-18Cr-8Ni 는 wt%(숫자 없는 원소 = 잔부)."""
    s = "".join(text.split())
    bad = ValueError(f"'{text}'을(를) 읽을 수 없습니다. 예: Fe78Si9B13(at%), Fe-18Cr-8Ni(wt%)")
    is_wt = "-" in s
    items, balance = [], None
    if is_wt:
        for part in s.split("-"):
            m = _DASH_PART.fullmatch(part)
            if not m or (m[1] and m[3]):
                raise bad
            number = m[1] or m[3]
            if number:
                items.append((m[2], float(number)))
            elif balance:
                raise ValueError("숫자가 없는(잔부) 원소는 하나만 쓸 수 있습니다.")
            else:
                balance = m[2]
    else:
        if not re.fullmatch(f"(?:{_ATOMIC.pattern})+", s):
            raise bad
        items = [(m[1], float(m[2] or 1)) for m in _ATOMIC.finditer(s)]
    el, _ = _tables()
    unknown = sorted({e for e in [*(e for e, _ in items), *([balance] if balance else [])] if e not in el})
    if unknown:
        raise ValueError(f"원소 표에 없음: {', '.join(unknown)}")
    amounts: dict[str, float] = {balance: 0.0} if balance else {}  # 잔부 원소를 맨 앞에
    for e, v in items:
        if e == balance:
            raise ValueError(f"{e}을(를) 두 번 적었습니다.")
        amounts[e] = amounts.get(e, 0.0) + v
    if balance:
        amounts[balance] = 100 - sum(amounts.values())
        if amounts[balance] < -1e-9:
            raise ValueError("잔부를 뺀 합계가 100 %를 넘습니다.")
    amounts = {e: v for e, v in amounts.items() if v > 1e-9}
    if not amounts:
        raise ValueError("함량 합계가 0입니다.")
    given = _scaled(amounts)
    if is_wt:
        at, wt = _scaled({e: v / el[e]["mass"] for e, v in given.items()}), given
    else:
        at, wt = given, _scaled({e: v * el[e]["mass"] for e, v in given.items()})
    return at, wt, sum(amounts.values())


def indicators(at: dict) -> dict:
    """원자비 → dH(kJ/mol)·dS(J/mol·K)·delta(%)·omega. omega 는 계산할 수 없거나 뜻이 없으면 None."""
    el, pairs = _tables()
    total = sum(at.values())
    c = {e: v / total for e, v in at.items() if v > 0}
    missing = [f"{a}–{b}" for a, b in combinations(c, 2) if frozenset((a, b)) not in pairs]
    if missing:
        raise ValueError(f"혼합 엔탈피 표에 없는 원소 쌍: {', '.join(missing)}")
    dh = sum(4 * pairs[frozenset((a, b))] * c[a] * c[b] for a, b in combinations(c, 2))
    ds = -R * sum(x * math.log(x) for x in c.values())
    mean = sum(x * el[e]["radius_pm"] for e, x in c.items())
    delta = 100 * math.sqrt(sum(x * (1 - el[e]["radius_pm"] / mean) ** 2 for e, x in c.items()))
    tm = sum(x * el[e]["melting_K"] for e, x in c.items())
    omega = None if not dh or NO_OMEGA & set(c) else tm * ds / abs(dh) / 1000
    return {"dH": dh, "dS": ds, "delta": delta, "omega": omega}


def on_map(base: dict, x: str, y: str, rest: str, vx: float, vy: float) -> dict | None:
    """기준 조성(at%)에서 x·y 원소만 vx·vy 로 바꾸고 rest 원소로 합계 100 을 맞춘 조성. 100 을 넘으면 None."""
    at = {**base, x: vx, y: vy, rest: 0.0}
    at[rest] = 100 - sum(at.values())
    if at[rest] < -1e-9:
        return None
    at[rest] = max(at[rest], 0.0)
    return at


def color_map(base: dict, x: str, y: str, rest: str, xs, ys, key: str) -> list[list[float]]:
    """조성 범위의 지표 key 값 [y 줄][x 칸]. 만들 수 없는 조성·계산할 수 없는 값은 nan."""
    def value(vx, vy):
        at = on_map(base, x, y, rest, vx, vy)
        v = None if at is None else indicators(at)[key]
        return math.nan if v is None else v
    return [[value(vx, vy) for vx in xs] for vy in ys]


def same_map(base: dict, at: dict, free: tuple[str, ...], tol: float = 0.5) -> bool:
    """at 이 base 에서 free 원소(가로·세로·나머지)만 다른 조성인가 — 그 밖의 원소 차이가 tol at.% 안."""
    return all(abs(base.get(e, 0) - at.get(e, 0)) <= tol for e in {*base, *at} - {*free})


def text_of(amounts: dict) -> str:
    """{'Fe': 78, 'B': 22} → 'Fe78 B22'(소수 둘째 자리까지)."""
    return " ".join(f"{e}{round(v, 2):g}" for e, v in amounts.items())
