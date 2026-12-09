"""STA(DSC·TG) 해석 — GUI와 분리된 순수 함수.

DSC 피크는 NETZSCH Proteus 「Complex Peak」과 같은 방식: 사용자가 정한 온도 구간 양 끝을 잇는 직선 기준선,
면적 = ∫(DSC − 기준선) dt [mW/mg·s = J/g], 발열이 + (EXO 방향 반영). 피크 = 기준선에서 가장 먼 점,
개시(onset) = 피크 앞쪽 가장 가파른 점의 접선이 기준선과 만나는 온도.
"""

from __future__ import annotations

import re

import numpy as np

ANALYSIS_VERSION = "sta-3"  # sta-3: 시작 과도에 걸친 구간 버림(ΔTx 465 °C 튐)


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

    1 °C 간격으로 고른 곡선 − 바탕선(λ 1e5)에서 잡음의 25배 넘게 솟은 피크(반폭 15 °C 이하로 좁으면 12배)를 찾고,
    구간 = 피크에서 반폭의 2.5배(이웃 피크와는 사이 골에서 나눔). 측정 시작 80 °C·끝 30 °C 는 과도라 빼고, 반폭 80 °C 넘는
    언덕·면적이 가장 큰 피크의 1 % 안 되는 것은 버림. 붙은 어깨(골이 작은 피크 높이의 절반 넘음)는 하나로(Proteus Complex
    Peak). 마지막에 구간 끝을 폭의 20 %씩 바깥으로(이웃 구간과 겹치지 않게) — 반폭 2.5배는 꼬리를 잘라 면적이 10 % 작았음.
    실측 31개 파일(Proteus 보고서 피크 64개): 피크 온도로 58개(91 %) 찾음, 헛잡는 것 파일당 약 0.6개, 면적은 분석자가
    정한 구간과 중앙 7 % 차이 — 사용자가 그래프로 보고 고쳐 쓰는 시작값.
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
    pk, pp = find_peaks(r, prominence=12 * noise, width=2)
    pk = pk[(pp["prominences"] >= 25 * noise) | (pp["widths"] <= 15)]  # 좁고 작은 결정화 피크(0.6 J/g 짜리도 보고서에 있음)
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
    for j, (lo, hi, p) in enumerate(out):  # 끝을 폭의 20 %씩 바깥으로(앞 구간은 이미 넓혔으니 그 끝까지만)
        w = int(0.2 * (hi - lo))
        out[j] = [max(0, lo - w, out[j - 1][1] if j else 0),
                  min(r.size - 1, hi + w, out[j + 1][0] if j + 1 < len(out) else r.size - 1), p]
    areas = [float(np.trapezoid(r[lo:hi + 1] - np.linspace(r[lo], r[hi], hi - lo + 1))) for lo, hi, _ in out]
    big = max(areas, default=0.0)
    # 구간이 시작 과도(80 °C)에 걸치면 버림 — 57 °C 부터 잰 파일에서 66~227 °C 언덕이 1차 결정화로 잡혀 ΔTx 465 °C 였음
    return [(float(g[lo]), float(g[hi])) for (lo, hi, _), a in zip(out, areas)
            if hi - lo >= 3 and a > 0 and a >= 0.01 * big and g[lo] >= g[0] + 80]



def crystallization(peaks: list[dict]) -> dict:
    """결정화(발열) 피크들에서 비정질 지표: Tx1·Tp1(1차 결정화 개시·피크), Tx2·Tp2(2차), ΔTx = Tx2 − Tx1
    (나노결정 열처리 온도 창), ΣΔH(발열 면적 합, J/g). peaks = dsc_peak 결과 목록(못 잰 것은 건너뜀)."""
    exo = sorted((p for p in peaks if "오류" not in p and p["종류"] == "발열"), key=lambda p: p["피크 (°C)"])
    if not exo:
        return {}
    out = {"Tx1 (°C)": exo[0]["개시 (°C)"], "Tp1 (°C)": exo[0]["피크 (°C)"]}
    if len(exo) > 1:
        out.update({"Tx2 (°C)": exo[1]["개시 (°C)"], "Tp2 (°C)": exo[1]["피크 (°C)"]})
        if out["Tx1 (°C)"] is not None and out["Tx2 (°C)"] is not None:
            out["ΔTx = Tx2 − Tx1 (°C)"] = out["Tx2 (°C)"] - out["Tx1 (°C)"]
    out["결정화 ΣΔH (J/g)"] = float(sum(p["면적 (J/g)"] for p in exo))
    return out


def amorphous_fraction(dh: float, dh_ref: float) -> float | None:
    """비정질 분율(%) = 시료 결정화 ΣΔH ÷ 완전 비정질 기준 시료 ΣΔH × 100(같은 조성일 때만 뜻이 있음)."""
    return dh / dh_ref * 100 if dh_ref and dh_ref > 0 else None


def summarize(d, peaks: list[dict]) -> dict:
    """시료 하나의 결과 행(결과 표·DB·자동 처리 CSV 공용). d = StaData, peaks = dsc_peak 결과 목록."""
    from datalab.analysis import link

    lot, stage = link.lot_stage(d.path, d.sample_id)
    row = {"장비": d.meta.get("INSTRUMENT", ""), "측정 시각": d.meta.get("DATE/TIME", ""), "로트": lot, "공정": stage,
           "시료 질량 (mg)": d.sample_mass_mg, "승온 속도 (K/min)": d.meta.get("RATE_K_MIN"),
           "구간 (Proteus)": d.meta.get("RANGE", ""), "발열 방향": "위(+)" if d.exo > 0 else "아래(−)"}
    for n, p in enumerate(peaks, 1):
        if "오류" in p:
            row[f"피크{n}"] = p["오류"]
            continue
        row.update({f"피크{n} 구간 (°C)": f"{p['구간 시작 (°C)']:.1f}~{p['구간 끝 (°C)']:.1f}",
                    f"피크{n} 온도 (°C)": p["피크 (°C)"], f"피크{n} 개시 (°C)": p["개시 (°C)"],
                    f"피크{n} 면적 (J/g)": p["면적 (J/g)"], f"피크{n} 높이 (mW/mg)": p["높이 (mW/mg)"],
                    f"피크{n} 종류": p["종류"]})
    row.update(crystallization(peaks))
    if d.mass is not None:
        mc = mass_change(d.temp, d.mass)
        row.update({"무게 변화 (%)": mc["무게 변화 (%)"], "무게 끝 (%)": mc["무게 끝 (%)"]})
    row["해석 버전"] = ANALYSIS_VERSION
    return row


R_GAS = 8.314462618  # J/(mol·K)


def kissinger(rates, tp_celsius) -> dict:
    """Kissinger: ln(β/Tp²) = −Ea/(R·Tp) + C 직선 맞춤 → 활성화 에너지 Ea(kJ/mol). rates = 승온 속도 β(K/min),
    tp = 같은 피크의 온도(°C). 서로 다른 승온 속도 3개 이상이 있어야 함(없으면 ValueError)."""
    b = np.asarray(rates, float)
    tp = np.asarray(tp_celsius, float) + 273.15
    if b.size != tp.size or np.unique(b).size < 3:
        raise ValueError("승온 속도가 서로 다른 측정이 3개 이상 있어야 합니다")
    if np.ptp(tp) == 0:
        raise ValueError("피크 온도가 모두 같아 직선을 맞출 수 없습니다")
    x, y = 1 / tp, np.log(b / tp ** 2)
    slope, icpt = np.polyfit(x, y, 1)
    fit = slope * x + icpt
    r2 = 1 - float(np.sum((y - fit) ** 2)) / float(np.sum((y - y.mean()) ** 2) or 1)
    return {"Ea (kJ/mol)": -slope * R_GAS / 1000, "R²": r2, "n": int(b.size), "1/Tp (1/K)": x, "ln(β/Tp²)": y}
