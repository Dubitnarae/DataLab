"""Thermo Avantage 가 내보낸 XPS 엑셀(「…_survey.xlsx」「…_narrow.xlsx」).

시트마다 스캔 하나(Survey, Fe2p Scan …): 「Binding Energy (E)」 머리줄 아래 [BE, 빈칸, Counts/s, 빈칸, Backgnd.].
「Peak Table」 시트: Name·Start BE·Peak BE·End BE·Height CPS·FWHM eV·Area·Atomic %.
옛 .xls 는 스캔 시트가 같고, 피크 표는 「Titles」 시트에 survey scan·narrow scan 두 덩어리로 있다.
Avantage 원본(.VGD, OLE)과 같은 폴더의 .xml(차트 모양 정보뿐)은 읽지 않는다.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from datalab.io.curve import Curve, num

HEAD = "Binding Energy (E)"


class _Xls:
    """xlrd 책을 openpyxl 읽기 전용 책처럼(sheetnames·worksheets·[이름]·iter_rows·close) 보이게."""

    def __init__(self, path: Path):
        import xlrd

        self.book = xlrd.open_workbook(path)
        self.worksheets = [_XlsSheet(s) for s in self.book.sheets()]
        self.sheetnames = [w.title for w in self.worksheets]

    def __getitem__(self, name):
        return self.worksheets[self.sheetnames.index(name)]

    def close(self):
        self.book.release_resources()


class _XlsSheet:
    def __init__(self, sh):
        self.sh, self.title = sh, sh.name

    def iter_rows(self, values_only=True):
        return (self.sh.row_values(i) for i in range(self.sh.nrows))


def _book(path: Path):
    if path.suffix.lower() == ".xls":
        return _Xls(path)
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
    """피크 줄들. 머리줄(「Atomic %」 든 줄)마다 덩어리 번호 "_block" 을 0, 1 … 로 붙인다."""
    sheet = next((n for n in ("Peak Table", "Titles") if n in wb.sheetnames), None)
    if sheet is None:
        return []
    out, head, block = [], None, -1
    for r in wb[sheet].iter_rows(values_only=True):
        if r and any(str(c).strip() == "Atomic %" for c in r if c):
            head, block = [str(c).strip() if c else "" for c in r], block + 1
        elif head:
            d = {h: v for h, v in zip(head, r) if h}
            if d.get("Name") and str(d["Name"]).strip():
                d["Name"], d["_block"] = str(d["Name"]).strip(), block
                out.append(d)
    return out


def _survey(reg: str) -> bool:
    return "survey" in reg.lower()  # xlsx 「Survey」, xls 「XPS Survey」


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
            # Survey 는 첫 덩어리 전체(원소별 원자 %), 원소 스캔은 이름이 그 원소로 시작하는 줄(Fe2p → Fe2p3),
            # 덩어리가 둘이면(xls) 뒤쪽 narrow 줄을 먼저
            mine = sorted((p for p in peaks if p["Name"].lower().startswith(reg.lower())), key=lambda p: -p["_block"])
            row: dict = {}
            if _survey(reg):
                row.update({f"{p['Name']} (at.%)": num(p.get("Atomic %")) for p in peaks if p["_block"] == 0})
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
