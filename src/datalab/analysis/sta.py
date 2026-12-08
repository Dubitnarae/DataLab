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


def _baseline(y: np.ndarray, lam: float, k: float = 1.5, n: int = 20) -> np.ndarray:
    """매끄러운 바탕선(Whittaker 평활 + 양쪽 피크 무게 낮추기). 위·아래 피크를 다 비켜 가서, 흡열 골이 바탕선을 끌어내려
    옆이 가짜 발열 피크로 보이는 일이 없음(한쪽만 보는 ALS 는 그랬음)."""
    from scipy import sparse
    from scipy.sparse.linalg import spsolve

    L = y.size
    D = sparse.diags([1.0, -2.0, 1.0], [0, -1, -2], shape=(L, L - 2))
    DD = lam * D.dot(D.T)
    w = np.ones(L)
    for _ in range(n):
        z = spsolve((sparse.spdiags(w, 0, L, L) + DD).tocsc(), w * y)
        d = y - z
        s = float(np.median(np.abs(d - np.median(d)))) * 1.4826 + 1e-12
        w = 1 / (1 + np.exp(np.clip(2 * (np.abs(d) - k * s) / s, -50, 50)))
    return z


def auto_ranges(T, dsc, exo: int = 1, endo: bool = False) -> list[tuple[float, float]]:
    """피크 구간 후보(°C). 발열(endo=True 면 흡열) 피크만, 승온 구간에서.

    1 °C 간격으로 고른 곡선 − 바탕선(λ 1e5)에서 잡음의 25배 넘게 솟은 피크를 찾고, 구간 = 피크에서 반폭의 2.5배
    (이웃 피크와는 사이 골에서 나눔). 측정 시작 80 °C·끝 30 °C 는 과도라 빼고, 반폭 80 °C 넘는 언덕·면적이 가장 큰 피크의
    1 % 안 되는 것은 버림. 붙은 어깨(골이 작은 피크 높이의 절반 넘음)는 하나로(Proteus Complex Peak).
    실측 31개 파일(Proteus 보고서 피크 64개): 피크 온도로 56개(88 %) 찾음, 헛잡는 것 파일당 약 0.5개, 면적은 분석자가
    정한 구간과 끝이 달라 중앙 15 % 차이 — 사용자가 그래프로 보고 고쳐 쓰는 시작값.
    """
    from scipy.signal import find_peaks, peak_widths

    T, y = np.asarray(T, float), np.asarray(dsc, float) * exo * (-1 if endo else 1)
    up = np.flatnonzero(np.diff(T) > 0)
    if up.size < 50:
        return []
    T, y = T[: int(up[-1]) + 2], y[: int(up[-1]) + 2]
    order = np.argsort(T, kind="stable")
    g = np.arange(np.ceil(T[0]), np.floor(T.max()))
    if g.size < 150:
        return []
    r = np.interp(g, T[order], y[order])
    r = r - _baseline(r, 1e5)
    noise = float(np.median(np.abs(np.diff(r)))) * 1.4826 + 1e-12
    pk, _ = find_peaks(r, prominence=25 * noise, width=2)
    pk = pk[(g[pk] >= g[0] + 80) & (g[pk] <= g[-1] - 30)]
    if not pk.size:
        return []
    _, _, left, right = peak_widths(r, pk, rel_height=0.5)
    keep = right - left <= 80
    pk, left, right = pk[keep], left[keep], right[keep]
    out: list[list[int]] = []
    for i, p in enumerate(pk):
        lo = int(max(0, p - 2.5 * (p - left[i])))
        hi = int(min(r.size - 1, p + 2.5 * (right[i] - p)))
        if i and lo < pk[i - 1]:
            lo = int(pk[i - 1] + np.argmin(r[pk[i - 1]:p]))
        if i + 1 < pk.size and hi > pk[i + 1]:
            hi = int(p + np.argmin(r[p:pk[i + 1]]))
        if out and lo <= out[-1][1] and r[lo] > 0.5 * min(r[p], r[out[-1][2]]):  # 어깨 → 한 피크
            out[-1] = [out[-1][0], hi, p if r[p] > r[out[-1][2]] else out[-1][2]]
        else:
            out.append([lo, hi, int(p)])
    areas = [float(np.trapezoid(r[lo:hi + 1] - np.linspace(r[lo], r[hi], hi - lo + 1))) for lo, hi, _ in out]
    big = max(areas, default=0.0)
    return [(float(g[lo]), float(g[hi])) for (lo, hi, _), a in zip(out, areas) if hi - lo >= 3 and a > 0 and a >= 0.01 * big]

