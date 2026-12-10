"""Mercury Scientific Powder Flow Analyzer(Revolution) 내보내기 CSV — BOM 없는 UTF-16LE.

1줄: 요약 머리글(Sample ID, …, Avalanche Energy, Avalanche Angle, Rest Angle …), 2줄: 그 값.
4줄부터: 눈사태 기록(Avalanche Number, Used(Yes/No), Avalanche Data Time (sec), Avalanche Time, Avalanche Energy mJ/kg,
Avalanche Angle (deg) …), 그 아래는 회전 각도별 원시 신호(읽지 않음).
"""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

from datalab.io.curve import Curve

# 결과 표에 낼 요약 칸(장비 이름 그대로 → 표 이름)
SUMMARY = {
    "Sample Weight (grams)": "시료 무게 (g)",
    "Av Energy Med mJ/kg": "눈사태 에너지 중앙값 (mJ/kg)",
    "Av Angle Med (deg)": "눈사태 각도 중앙값 (°)",
    "Avalanche Time (sec)": "눈사태 시간 (s)",
    "Break Energy  mJ/kg": "붕괴 에너지 (mJ/kg)",
    "Rest Angle (deg)": "정지 각도 (°)",
    "Flow Speed (mm/s)": "흐름 속도 (mm/s)",
    "Surface Fractal": "표면 프랙탈",
}


def _text(path: Path) -> str:
    b = path.read_bytes()
    t = b.decode("utf-16-le" if b[1:2] == b"\x00" else "utf-8", errors="replace")
    return t.lstrip("\ufeff")


def is_pfa(path: str | Path) -> bool:
    try:
        with open(path, "rb") as fh:
            b = fh.read(2000)
    except OSError:
        return False
    t = b.decode("utf-16-le" if b[1:2] == b"\x00" else "utf-8", errors="replace")
    return t.lstrip("\ufeff").startswith("Sample ID,") and "Avalanche" in t


def read_pfa(path: str | Path) -> list[Curve]:
    path = Path(path)
    lines = _text(path).splitlines()
    head = [h.strip() for h in next(csv.reader([lines[0]]))]
    vals = [v.strip() for v in next(csv.reader([lines[1]]))]
    s = dict(zip(head, vals))
    k0 = next((i for i, ln in enumerate(lines) if ln.startswith("Avalanche Number")), None)
    if k0 is None:
        raise ValueError(f"눈사태 기록이 없습니다: {path.name}")
    cols = [h.strip() for h in next(csv.reader([lines[k0]]))]
    t, e = cols.index("Avalanche Data Time (sec)"), next(i for i, c in enumerate(cols) if c.startswith("Avalanche Energy"))
    rec = []
    for ln in lines[k0 + 1:]:
        f = next(csv.reader([ln]), [])
        if len(f) <= e or not f[0].strip().isdigit():
            break
        if f[1].strip() == "Yes":  # 장비가 계산에 쓴 눈사태만(No = 처음·튀는 것)
            rec.append((float(f[t]), float(f[e])))
    a = np.array(rec or [(np.nan, np.nan)])
    row = {}
    for k, name in SUMMARY.items():
        try:
            row[name] = float(s[k])
        except (KeyError, ValueError):
            pass
    row["눈사태 수(사용)"] = len(rec)
    name = s.get("Sample ID") or path.stem
    return [Curve(path, name, a[:, 0], a[:, 1], "Time (s)", "Avalanche energy (mJ/kg)", row,
                  {"분석일": s.get("Analysis Date", ""), "방법": s.get("Method Settings", "")})]
