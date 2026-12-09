"""LCR Logger 복소 투자율 CSV(MU_시료_N턴_날짜.csv) 읽기.

형식(LCR Logger Permeability.CsvLines): 위쪽 「항목,값」 측정 조건 줄, 빈 줄, 그 아래 표
f [Hz], Z [Ω], θ [°], Rs [Ω], Ls [H], μ′, μ″, tanδ, Vmoni [V], Imoni [A], 레벨 경고. UTF-8 BOM.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

HEAD = "f [Hz]"
COLUMNS = ("μ′", "μ″", "tanδ", "Ls [H]", "Z [Ω]", "Rs [Ω]")  # 그래프 세로축으로 고를 수 있는 열


@dataclass
class LcrData:
    path: Path
    sample_name: str
    freq: np.ndarray  # Hz
    cols: dict[str, np.ndarray]  # 열 이름 → 값(빈 칸은 nan)
    meta: dict = field(default_factory=dict)  # 위쪽 「항목,값」


def _rows(path: Path) -> list[list[str]]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.reader(fh))


def is_lcr(path: str | Path) -> bool:
    """CSV 이고 표 머리글이 「f [Hz]」로 시작해 μ′ 열이 있으면 LCR Logger 투자율 파일."""
    path = Path(path)
    if path.suffix.lower() != ".csv":
        return False
    try:
        return any(r and r[0] == HEAD and "μ′" in r for r in _rows(path)[:80])
    except (OSError, UnicodeDecodeError, csv.Error):
        return False


def _num(s: str) -> float:
    try:
        return float(s)
    except ValueError:
        return float("nan")


def read_lcr(path: str | Path) -> LcrData:
    path = Path(path)
    rows = _rows(path)
    i = next((k for k, r in enumerate(rows) if r and r[0] == HEAD), None)
    if i is None:
        raise ValueError(f"LCR Logger 투자율 CSV 가 아닙니다: {path.name}")
    meta = {r[0]: r[1] for r in rows[:i] if len(r) >= 2 and r[0]}
    head = rows[i]
    body = [r for r in rows[i + 1:] if r and r[0].strip()]
    if len(body) < 2:
        raise ValueError(f"측정 점이 부족합니다: {path.name}")
    table = {h: np.array([_num(r[k]) if k < len(r) else np.nan for r in body]) for k, h in enumerate(head)
             if h in (HEAD, *COLUMNS)}
    f = table.pop(HEAD)
    return LcrData(path, meta.get("시료명") or path.stem, f, table, meta)


def summary(d: LcrData) -> dict:
    """결과 표·DB 공용 행: 첫 주파수 μ′(초기 투자율에 가까움), μ″ 최대와 그 주파수(공명 근처)."""
    row = {"측정 일시": d.meta.get("측정 일시", ""), "턴 수 N": d.meta.get("턴 수 N", ""),
           "주파수 범위 (Hz)": f"{np.nanmin(d.freq):g}~{np.nanmax(d.freq):g}"}
    o = np.argsort(d.freq)
    mu1, mu2 = d.cols.get("μ′"), d.cols.get("μ″")
    if mu1 is not None and np.isfinite(mu1).any():
        k = o[np.isfinite(mu1[o])][0]
        row.update({"μ′ 첫 점": float(mu1[k]), "첫 점 주파수 (Hz)": float(d.freq[k])})
    if mu2 is not None and np.isfinite(mu2).any():
        k = int(np.nanargmax(mu2))
        row.update({"μ″ 최대": float(mu2[k]), "μ″ 최대 주파수 (Hz)": float(d.freq[k])})
    row["경고"] = d.meta.get("경고", "")
    return {k: v for k, v in row.items() if v not in (None, "")}
