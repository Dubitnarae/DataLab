"""ICP-OES 결과 엑셀: 머리줄 원소 기호(Cr, Fe …), 다음 줄 단위(ppm·%), 그 아래 「시료 이름, 값 …」.

NAS 242개 중 236개가 첫 줄이 머리줄, 나머지는 위에 빈 줄·제목이 몇 줄 있어 처음 원소 기호가 2개 이상인 줄을 머리줄로 본다.
ICP-MS 「Sample Id, Acquisition Time, Al 27 (ppm) …」 처럼 단위가 머리글에 붙은 것도 읽는다.
시료 하나 = 곡선 하나(가로 = 원소 순서, 막대 그래프).
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from datalab.io.curve import Curve

EL = re.compile(r"^([A-Za-z][a-z]?)(?:\s+\d+(?:\.\d+)?)?(?:\s|\(|$)")  # 「cr」처럼 소문자로 적은 파일도 있음
UNIT = re.compile(r"\((ppm|ppb|wt\s*%|%|mg/kg)\)", re.I)


def _rows(path: Path, n: int | None = None) -> list[tuple]:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb.worksheets[0]
        return [r for _, r in zip(range(n) if n else iter(int, 1), ws.iter_rows(values_only=True))]
    finally:
        wb.close()


def _els(r) -> list[tuple[int, str]]:
    return [(i, EL.match(str(c).strip()).group(1).capitalize()) for i, c in enumerate(r)
            if i and isinstance(c, str) and EL.match(c.strip())]


def _head(rows) -> int | None:
    return next((i for i, r in enumerate(rows[:15]) if len(_els(r)) >= 2 or (len(_els(r)) == 1 and len(r) <= 3)), None)


def is_icp(path: str | Path) -> bool:
    try:
        rows = _rows(Path(path), 15)
    except Exception:  # 깨진 엑셀
        return False
    return _head(rows) is not None


def read_icp(path: str | Path) -> list[Curve]:
    path = Path(path)
    rows = _rows(path)
    hi = _head(rows)
    if hi is None:
        raise ValueError(f"ICP 원소 머리줄이 없습니다: {path.name}")
    els = _els(rows[hi])
    units = {}
    for i, c in enumerate(rows[hi]):
        m = UNIT.search(str(c or ""))
        if m:
            units[i] = m.group(1)
    start = hi + 1
    if hi + 1 < len(rows) and any(re.fullmatch(r"\s*(ppm|ppb|wt\s*%|%|mg/kg)\s*", str(c or ""), re.I) for c in rows[hi + 1]):
        units.update({i: str(c).strip() for i, c in enumerate(rows[hi + 1]) if c})
        start += 1
    out = []
    for r in rows[start:]:
        if out and not any(c not in (None, "") for c in r):
            break  # 아래 두 번째 표(「wt% 단위환산」 등)는 열 자리가 달라 읽지 않음
        name = r[0] if r else None
        vals = [r[i] if i < len(r) else None for i, _ in els]
        if not name or not any(isinstance(v, (int, float)) for v in vals):
            continue
        y = np.array([float(v) if isinstance(v, (int, float)) else np.nan for v in vals])
        unit = {units.get(i, "") for i, _ in els} - {""}
        ylab = f"Content ({unit.pop()})" if len(unit) == 1 else "Content"
        row = {f"{e} ({units.get(i, '')})".replace(" ()", ""): float(v) for (i, e), v in zip(els, y) if np.isfinite(v)}
        out.append(Curve(path, str(name).strip(), np.arange(len(els), dtype=float), y, "Element", ylab, row,
                         {"file": path.name}, bars=[e for _, e in els]))
    if not out:
        raise ValueError(f"ICP 값이 든 시료 줄이 없습니다: {path.name}")
    return out
