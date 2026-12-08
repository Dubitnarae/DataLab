"""STA(DSC·TG) 파일 읽기 — NETZSCH Proteus 「Export data」 CSV(#머리 + ##열 이름 줄).

실측 131개(STA 449F5, 2024~2026) 형식: 열은 Temp./°C, Time/min, DSC/(mW/mg) 또는 DSC/mW, Mass/% 또는 Mass loss/mg, ...
DSC 는 mW/mg, 무게는 % 로 맞춰 둔다(시료 질량으로 나눔/바꿈). 글자 인코딩은 CP949(장비 PC 한글 Windows).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


class UnsupportedStaFile(ValueError):
    pass


@dataclass
class StaData:
    path: Path
    sample_id: str
    temp: np.ndarray  # °C
    time_min: np.ndarray
    dsc: np.ndarray | None  # mW/mg
    mass: np.ndarray | None  # %
    exo: int = 1  # +1: 발열이 위(+), -1: 발열이 아래
    meta: dict = field(default_factory=dict)
    file_format: str = "netzsch_csv"

    @property
    def sample_mass_mg(self) -> float | None:
        try:
            return float(self.meta.get("SAMPLE MASS /mg", ""))
        except ValueError:
            return None


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


def is_sta(path: str | Path) -> bool:
    try:
        with open(path, "rb") as f:
            head = f.read(400)
    except OSError:
        return False
    return head.lstrip(b"\xef\xbb\xbf").startswith(b"#") and b"NETZSCH" in head


def read_sta(path: str | Path) -> StaData:
    path = Path(path)
    if not is_sta(path):
        raise UnsupportedStaFile(f"NETZSCH STA 파일이 아닙니다: {path.name}")
    lines = _read_text(path).splitlines()
    meta, cols, rows = {}, None, []
    for ln in lines:
        if ln.startswith("##"):
            cols = [c.strip() for c in ln[2:].split(",")]
        elif ln.startswith("#"):
            k, _, v = ln[1:].partition(",")
            meta[k.strip().rstrip(":").strip()] = v.strip()
        elif cols and ln.strip():
            try:
                rows.append([float(v) for v in ln.split(",")])
            except ValueError:
                continue
    if meta.get("DECIMAL", "POINT") != "POINT" or meta.get("SEPARATOR", "COMMA") != "COMMA":
        raise UnsupportedStaFile(f"소수점·구분자가 POINT·COMMA 가 아닙니다: {path.name}")
    if not cols or len(rows) < 10:
        raise UnsupportedStaFile(f"측정점이 10개 미만입니다: {path.name}")
    a = np.array([r for r in rows if len(r) == len(cols)], float)

    def col(prefix: str):
        i = next((n for n, c in enumerate(cols) if c.lower().startswith(prefix.lower())), None)
        return (a[:, i], cols[i]) if i is not None else (None, "")

    temp, _ = col("Temp")
    time, _ = col("Time")
    if temp is None or time is None:
        raise UnsupportedStaFile(f"온도·시간 열이 없습니다: {path.name}")
    d = StaData(path, meta.get("SAMPLE") or meta.get("IDENTITY") or path.stem, temp, time, None, None,
                -1 if meta.get("EXO", "+1").startswith("-") else 1, meta)
    m0 = d.sample_mass_mg
    dsc, name = col("DSC")
    if dsc is not None:
        if "mg" in name.split("/", 1)[-1]:
            d.dsc = dsc
        elif m0:  # DSC/mW → mW/mg
            d.dsc = dsc / m0
    mass, name = col("Mass")
    if mass is not None:
        if name.endswith("%"):
            d.mass = mass
        elif m0:  # Mass loss/mg(처음 대비 변화 mg) → %
            d.mass = 100 + mass / m0 * 100
    if d.dsc is None and d.mass is None:
        raise UnsupportedStaFile(f"DSC·무게 열이 없습니다: {path.name}")
    d.meta["RATE_K_MIN"] = (re.search(r"([\d.]+)\s*\(K/min\)", meta.get("RANGE", "")) or [None, None])[1]
    return d
