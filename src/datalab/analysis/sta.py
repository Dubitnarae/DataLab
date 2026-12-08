"""STA(DSC·TG) 해석 — GUI와 분리된 순수 함수.

DSC 피크는 NETZSCH Proteus 「Complex Peak」과 같은 방식: 사용자가 정한 온도 구간 양 끝을 잇는 직선 기준선,
면적 = ∫(DSC − 기준선) dt [mW/mg·s = J/g], 발열이 + (EXO 방향 반영). 피크 = 기준선에서 가장 먼 점,
개시(onset) = 피크 앞쪽 가장 가파른 점의 접선이 기준선과 만나는 온도.
"""

from __future__ import annotations

import re

import numpy as np

ANALYSIS_VERSION = "sta-1"


def _span(T: np.ndarray, lo: float, hi: float) -> slice:
    """lo~hi 안에 드는 첫 연속 구간(승온 뒤 냉각 구간이 이어 붙은 파일도 첫 번째만)."""
    lo, hi = min(lo, hi), max(lo, hi)
    i = np.flatnonzero((T >= lo) & (T <= hi))
    if i.size < 5:
        raise ValueError(f"{lo:g}~{hi:g} °C 구간에 측정점이 부족합니다")
    brk = np.flatnonzero(np.diff(i) > 1)
    if brk.size:
        i = i[:brk[0] + 1]
    return slice(int(i[0]), int(i[-1]) + 1)


def _smooth(y: np.ndarray, n: int) -> np.ndarray:
    if n < 3 or y.size < n:
        return y
    k = np.ones(n) / n
    pad = np.pad(y, n // 2, mode="edge")
    return np.convolve(pad, k, mode="valid")[: y.size]


def dsc_peak(T, t_min, dsc, lo: float, hi: float, exo: int = 1) -> dict:
    """구간 lo~hi(°C)의 피크 하나. 돌려줌: 구간·피크·개시 온도(°C), 높이(mW/mg), 면적(J/g, 발열 +), 종류."""
    s = _span(np.asarray(T, float), lo, hi)
    x, tt, y = np.asarray(T, float)[s], np.asarray(t_min, float)[s] * 60, np.asarray(dsc, float)[s]
    base = y[0] + (y[-1] - y[0]) * (tt - tt[0]) / (tt[-1] - tt[0])
    d = y - base
    k = int(np.argmax(np.abs(d)))
    sign = 1.0 if d[k] > 0 else -1.0
    area = float(np.trapezoid(d, tt)) * exo
    onset = None
    if k >= 3:
        ds = _smooth(sign * d, max(3, x.size // 100))
        g = np.gradient(ds, x)[: k + 1]
        j = int(np.argmax(g))
        if g[j] > 0:
            onset = float(x[j] - ds[j] / g[j])
    return {"구간 시작 (°C)": float(x[0]), "구간 끝 (°C)": float(x[-1]), "피크 (°C)": float(x[k]),
            "개시 (°C)": onset, "높이 (mW/mg)": float(abs(d[k])), "면적 (J/g)": area,
            "종류": "발열" if sign * exo > 0 else "흡열"}


def parse_ranges(text: str) -> list[tuple[float, float]]:
    """'400-463, 522-567' → [(400, 463), (522, 567)]. 빈 칸·못 읽는 조각은 건너뜀."""
    out = []
    for a, b in re.findall(r"(-?\d+(?:\.\d+)?)\s*[-~]\s*(-?\d+(?:\.\d+)?)", text or ""):
        lo, hi = sorted((float(a), float(b)))
        if hi > lo:
            out.append((lo, hi))
    return out


def format_ranges(ranges: list[tuple[float, float]]) -> str:
    return ", ".join(f"{lo:g}-{hi:g}" for lo, hi in ranges)


def mass_change(T, mass, lo: float | None = None, hi: float | None = None) -> dict:
    """구간(없으면 전체)의 무게 변화. 시작·끝은 이웃 5점 평균(잡음)."""
    T, m = np.asarray(T, float), np.asarray(mass, float)
    s = _span(T, lo, hi) if lo is not None and hi is not None else slice(0, T.size)
    mm = m[s]
    a, b = float(mm[:5].mean()), float(mm[-5:].mean())
    return {"무게 시작 (%)": a, "무게 끝 (%)": b, "무게 변화 (%)": b - a}


def dtg(t_min, mass, n: int = 15) -> np.ndarray:
    """DTG(%/min): 무게를 n점 이동평균한 뒤 시간으로 미분."""
    return np.gradient(_smooth(np.asarray(mass, float), n), np.asarray(t_min, float))

