"""Thermo Avantage 가 내보낸 XPS 엑셀(「…_survey.xlsx」「…_narrow.xlsx」).

시트마다 스캔 하나(Survey, Fe2p Scan …): 「Binding Energy (E)」 머리줄 아래 [BE, 빈칸, Counts/s, 빈칸, Backgnd.].
「Peak Table」 시트: Name·Start BE·Peak BE·End BE·Height CPS·FWHM eV·Area·Atomic %.
Avantage 원본(.VGD, OLE)과 같은 폴더의 .xml(차트 모양 정보뿐)은 읽지 않는다.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from datalab.io.curve import Curve, num

HEAD = "Binding Energy (E)"


def _book(path: Path):
    import openpyxl

    return openpyxl.load_workbook(path, read_only=True, data_only=True)


def is_xps(path: str | Path) -> bool:
    try:
        wb = _book(Path(path))
    except Exception:  # 깨진·암호 걸린 엑셀
        return False
    try:
        if "Peak Table" in wb.sheetnames:
            return True
        ws = wb.worksheets[0]
        return any(r and r[0] == HEAD for _, r in zip(range(30), ws.iter_rows(values_only=True)))
    finally:
        wb.close()


def _scan(ws) -> tuple[np.ndarray, np.ndarray] | None:
    x, y, on = [], [], False
    for r in ws.iter_rows(values_only=True):
        if r and r[0] == HEAD:
            on = True
        elif on and r and isinstance(r[0], (int, float)) and len(r) > 2 and isinstance(r[2], (int, float)):
            x.append(r[0])
            y.append(r[2])
    return (np.array(x, float), np.array(y, float)) if len(x) > 2 else None


def peak_table(wb) -> list[dict]:
    if "Peak Table" not in wb.sheetnames:
        return []
    rows = list(wb["Peak Table"].iter_rows(values_only=True))
    hi = next((i for i, r in enumerate(rows) if r and any(str(c).strip() == "Atomic %" for c in r if c)), None)
    if hi is None:
        return []
    head = [str(c).strip() if c else "" for c in rows[hi]]
    out = []
    for r in rows[hi + 1:]:
        d = {h: v for h, v in zip(head, r) if h}
        if d.get("Name") and str(d["Name"]).strip():
            d["Name"] = str(d["Name"]).strip()
            out.append(d)
    return out


def _region(sheet: str) -> str:
    return re.sub(r"\s*Scan(_\d+)?$", "", sheet).strip()


def read_xps(path: str | Path) -> list[Curve]:
    path = Path(path)
    wb = _book(path)
    try:
        peaks = peak_table(wb)
        base = re.sub(r"_(survey|narrow|depth\w*)$", "", path.stem, flags=re.I)
        out = []
        for ws in wb.worksheets:
            if ws.title in ("Peak Table", "Experiment", "Titles"):
                continue
            xy = _scan(ws)
            if xy is None:
                continue
            reg = _region(ws.title)
            # Survey 는 표 전체(원소별 원자 %), 원소 스캔은 이름이 그 원소로 시작하는 줄(Fe2p → Fe2p3)
            mine = peaks if reg.lower() == "survey" else [p for p in peaks if p["Name"].lower().startswith(reg.lower())]
            row: dict = {}
            if reg.lower() == "survey":
                row.update({f"{p['Name']} (at.%)": num(p.get("Atomic %")) for p in peaks})
            elif mine:
                p = mine[0]
                row.update({"피크 BE (eV)": num(p.get("Peak BE")), "FWHM (eV)": num(p.get("FWHM eV")),
                            "원자 %": num(p.get("Atomic %"))})
            row["최대 Counts/s"] = float(np.nanmax(xy[1]))
            out.append(Curve(path, f"{base} · {reg}", xy[0], xy[1], "Binding energy (eV)", "Intensity (counts/s)",
                             {k: v for k, v in row.items() if not (isinstance(v, float) and np.isnan(v))},
                             {"sheet": ws.title, "peaks": peaks}, invert_x=True))
        if not out:
            raise ValueError(f"XPS 스캔 시트가 없습니다: {path.name}")
        return out
    finally:
        wb.close()
