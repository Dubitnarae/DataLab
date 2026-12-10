"""TEM 사진의 FFT(또는 회절 사진) 반지름 분포 → 비정질 halo·격자 간격 d.

실공간 사진(nm·µm 눈금): 파워 스펙트럼 |FFT|² 를 반지름마다 평균, 로그-로그 감쇠 추세(직선) 위로 가장 솟은 반지름 k →
q = k / (N·픽셀 크기), d = 1/q. 격자 판정은 고배율(픽셀 ≤ 0.1 nm)만: 5×5 평균한 FFT 에서 d 0.12~0.6 nm 띠의 가장 밝은 점이
같은 반지름 평균의 몇 배인지(점 세기). NAS 고배율 69장: 고리만 보이는 비정질 3.6~7.1, 점이 보이는 결정 17~155 → 8 미만 비정질,
15 이상 결정(그 점의 간격이 d), 그 사이는 「애매」.
회절 사진(1/nm 눈금): 가장 밝은 곳(투과 빔)을 중심으로 반지름 강도, 같은 방식으로 첫 고리 → d = 1/q.
Fe계 비정질의 halo d ≈ 0.20 nm(XRD Cu Kα 2θ ≈ 45° 와 같은 값)로 확인함.
"""

from __future__ import annotations

import numpy as np

ANALYSIS_VERSION = "tem-1"
R_MIN = 20  # 중심 근처(사진 밝기 기울기·투과 빔)는 뺌
AMORPH_MAX, CRYST_MIN = 8.0, 15.0  # 점 세기 기준(위 설명)
HIRES_NM = 0.1  # 픽셀이 이보다 크면 원자 격자가 안 보여 판정하지 않음


def _profile(power: np.ndarray, cy: float, cx: float):
    yy, xx = np.indices(power.shape)
    rr = np.hypot(yy - cy, xx - cx).astype(int)
    tot, cnt = np.bincount(rr.ravel(), power.ravel()), np.bincount(rr.ravel())
    return tot / np.maximum(cnt, 1), rr


def _norm(p: np.ndarray) -> np.ndarray:
    """사진마다 밝기·노출이 달라 중앙값 1 로 맞춤(겹쳐 그려 고리 위치를 비교)."""
    m = np.median(p[p > 0]) if (p > 0).any() else 1.0
    return p / m


def _peak(prof: np.ndarray, hi: int) -> int | None:
    q = np.arange(prof.size)
    lo = R_MIN
    if hi - lo < 10:
        return None
    lp = np.log(prof[lo:hi] + 1e-12)
    trend = np.polyval(np.polyfit(np.log(q[lo:hi]), lp, 1), np.log(q[lo:hi]))
    return lo + int(np.argmax(lp - trend))


def radial(d) -> dict:
    """d: io.dm3.Dm3Image. 돌려줌: q(1/nm 또는 px), profile, d_nm, d_label, verdict, q_unit, y_label, ring_px."""
    img = d.image - d.image.mean()
    n = min(img.shape)
    img = img[:n, :n]
    diffraction = d.units.startswith("1/")
    if diffraction:
        sm = img  # 투과 빔(가장 밝은 곳)을 중심으로
        cy, cx = np.unravel_index(np.argmax(sm), sm.shape)
        prof, rr = _profile(d.image[:n, :n], cy, cx)
        hi = int(min(cy, cx, n - cy, n - cx))
        k = _peak(prof, hi)
        q = np.arange(prof.size) * (d.scale or 1)
        dn = 1 / q[k] if k and d.scale else None
        return {"q": q[R_MIN:hi], "profile": _norm(prof[R_MIN:hi]), "d_nm": dn, "d_label": "첫 회절 고리 d (nm)",
                "verdict": "회절 사진", "q_unit": bool(d.scale), "y_label": "Relative intensity", "ring_px": k}
    win = np.outer(np.hanning(n), np.hanning(n))  # 사진 가장자리 끊김이 십자선을 만들지 않게
    power = np.abs(np.fft.fftshift(np.fft.fft2(img * win))) ** 2
    c = n // 2
    prof, rr = _profile(power, c, c)
    hi = c
    k = _peak(prof, hi)
    q = np.arange(prof.size) / (n * d.scale) if d.scale else np.arange(prof.size, dtype=float)
    if d.scale and d.units == "µm":
        q = q / 1000  # 1/µm → 1/nm
    verdict, dn = "판정 못 함", None
    if k and d.scale:
        dn = 1 / q[k]
    px_nm = d.scale * (1000 if d.units == "µm" else 1) if d.scale else None
    if px_nm and px_nm <= HIRES_NM:
        import cv2

        ps = cv2.blur(power, (5, 5))
        band = (rr > n * px_nm / 0.6) & (rr < min(c - 2, n * px_nm / 0.12))
        rel = np.where(band, ps / np.maximum(prof[rr], 1e-12), 0)
        spot = float(rel.max())
        if spot >= CRYST_MIN:
            # 위치는 실제 밝기 최대(주변 대비 세기 최대는 고리 평균이 낮은 안쪽으로 밀림)
            sy, sx = np.unravel_index(np.argmax(np.where(band, ps, 0)), ps.shape)
            dn = n * px_nm / np.hypot(sy - c, sx - c)
            verdict = f"결정 격자(FFT 점, 세기 {spot:.0f})"
        elif spot < AMORPH_MAX:
            verdict = f"비정질 halo(FFT 고리, 점 세기 {spot:.1f})"
        else:
            verdict = f"애매(점 세기 {spot:.0f} — 일부 결정 가능)"
    elif px_nm:
        verdict = "저배율 — 격자 판정 안 함(d 는 주된 무늬 간격)"
    return {"q": q[R_MIN:hi], "profile": _norm(prof[R_MIN:hi]), "d_nm": dn, "d_label": "FFT 고리·점 간격 d (nm)", "verdict": verdict,
            "q_unit": bool(d.scale), "y_label": "Relative FFT power", "ring_px": k}
