"""만능재료시험기(인장) 내보내기 CSV(CP949).

위쪽: 시험 정보 → 시편 형상(이름·직경·표점거리) → 결과 표(이름·직경·표점거리·항복하중·항복강도·인장하중·인장강도·연신율).
그 아래 시편마다: 「"1 _ 1",」 한 줄, 「시간,하중,스트로크,신율계1」 머리줄, 단위 줄, 측정 줄(빈 값은 「-.----」).
응력 = 하중 / 단면적(환봉 πd²/4), 변형률 = 스트로크 / 표점거리 — 신율계는 중간에 떼어 끝까지 없으므로 스트로크로 그림
(기계 처짐이 들어가 장비 연신율보다 큼). 결과 값은 장비 값을 그대로 쓴다.
곡선은 파단 직전까지만(끊어진 뒤 하중이 0으로 떨어지는 점은 뺌).
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

import numpy as np

from datalab.io.curve import Curve, num

NUMBER = re.compile(r"^-?\d*\.?\d+(e[-+]?\d+)?$", re.I)


def _rows(path: Path) -> list[list[str]]:
    text = path.read_bytes().decode("cp949", errors="replace")
    return list(csv.reader(text.splitlines()))


def is_utm(path: str | Path) -> bool:
    try:
        with open(path, "rb") as fh:
            head = fh.read(600).decode("cp949", errors="replace")
    except OSError:
        return False
    return "시험모드" in head and "시험종류" in head


def fracture_end(load: np.ndarray) -> int:
    """파단 직전까지의 점 수. 최대 하중 뒤 한 점 사이에 최대 하중의 30 % 넘게 떨어지면 파단, 그런 곳이 없으면 전부."""
    if load.size < 2 or not np.isfinite(load).all() or load.max() <= 0:
        return load.size
    k = int(np.argmax(load))
    d = -np.diff(load[k:]) / load[k]
    if not d.size or d.max() <= 0.3:
        return load.size
    j = int(np.argmax(d))
    for _ in range(3):  # 떨어지기 시작한 점(중간 값)이 먼저 찍혔으면 그 앞에서 끝냄
        if j > 0 and d[j - 1] > 0.01:
            j -= 1
    return k + j + 1


def read_utm(path: str | Path) -> list[Curve]:
    path = Path(path)
    rows = _rows(path)
    info = {}
    if len(rows) > 1:
        info = {h: v for h, v in zip(rows[0], rows[1]) if h and v}
    res: dict[str, dict] = {}
    curves: dict[str, list] = {}
    cur = None
    for i, r in enumerate(rows):
        if r[:1] == ["이름"] and "항복강도" in r:
            head = r
            j = i + 3  # 파라미터·단위 줄 건너뜀
            while j < len(rows) and rows[j] and rows[j][0].strip():
                res[rows[j][0]] = dict(zip(head, rows[j]))
                j += 1
        elif r and r[0] in res and (len(r) == 1 or not r[1].strip()):
            cur = r[0]
            curves[cur] = []
        elif cur and len(r) >= 3 and all(NUMBER.match(v.strip()) for v in r[:3]):
            curves[cur].append((float(r[1]), float(r[2])))
    if not res:
        raise ValueError(f"인장 결과 표가 없습니다: {path.name}")
    out = []
    for name, d in res.items():
        dia, gauge = num(d.get("직경")), num(d.get("표점거리"))
        c = np.array(curves.get(name) or [(np.nan, np.nan)])
        c = c[:fracture_end(c[:, 0])]
        area = np.pi * dia * dia / 4
        row = {"직경 (mm)": dia, "표점거리 (mm)": gauge, "항복강도 0.2% (MPa)": num(d.get("항복강도")),
               "인장강도 (MPa)": num(d.get("인장강도")), "연신율 (%)": num(d.get("연신율")),
               "시험일": info.get("시험일", "")}
        out.append(Curve(path, f"{path.stem} · {name.replace(' ', '')}", c[:, 1] / gauge * 100, c[:, 0] / area,
                         "Strain (%, stroke/gauge)", "Stress (MPa)",
                         {k: v for k, v in row.items() if v not in ("",) and not (isinstance(v, float) and np.isnan(v))},
                         {**info, "specimen": name}))
    return out


def group_stats(curves: list[Curve]) -> list[dict]:
    """시료(「1 _ 3」의 앞 번호)별 평균 ± 표준편차 — 결과 표 아래 줄."""
    by: dict[str, list[Curve]] = {}
    for c in curves:
        by.setdefault(str(c.meta.get("specimen", "")).split("_")[0].strip(), []).append(c)
    out = []
    for g, cs in by.items():
        row = {"시료": f"{cs[0].path.stem} · {g} 평균±표준편차 ({len(cs)}개)"}
        for k in ("항복강도 0.2% (MPa)", "인장강도 (MPa)", "연신율 (%)"):
            v = np.array([c.summary.get(k, np.nan) for c in cs], float)
            v = v[np.isfinite(v)]
            if v.size:
                row[k] = f"{v.mean():.4g} ± {v.std(ddof=1):.2g}" if v.size > 1 else f"{v[0]:.4g}"
        out.append(row)
    return out
