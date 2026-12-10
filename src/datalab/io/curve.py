"""곡선 하나 + 결과 표 행으로 끝나는 분석 종류(XPS·AES·인장·PFA·ICP·TEM)의 공용 자료형과 열기.

파일 하나에 곡선이 여럿이면(AES 원소별, 인장 시편별, XPS 스캔별) 시료 여러 개로 펼친다.
이 종류들은 DB 에 저장하지 않는다(원본 파일 하나에 측정이 여럿이라 SHA 하나 = 측정 하나 구조와 안 맞음 — PSA 와 같음).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

# 그래프 탭 종류 이름 → 설명(종류 칸 풍선 도움말)
KINDS = {
    "XPS": "Avantage 내보내기 엑셀(스캔별 스펙트럼 + Peak Table 원자 %)",
    "AES": "Concentration.csv(원소별 깊이 분포 at.%)",
    "인장": "만능재료시험기 CSV(결과 표 + 시편별 하중 곡선)",
    "PFA": "Powder Flow Analyzer CSV(눈사태 기록 + 요약)",
    "ICP": "ICP-OES 엑셀(시료별 원소 함량)",
    "TEM": "Gatan .dm3(FFT 반지름 분포 — 비정질 halo·격자 간격)",
}


@dataclass
class Curve:
    path: Path
    sample_name: str
    x: np.ndarray
    y: np.ndarray
    xlabel: str
    ylabel: str
    summary: dict = field(default_factory=dict)  # 결과 표 한 줄
    meta: dict = field(default_factory=dict)
    logx: bool = False
    logy: bool = False  # TEM FFT 세기(몇 자릿수에 걸침)
    invert_x: bool = False  # XPS 결합 에너지는 큰 값이 왼쪽
    bars: list[str] | None = None  # ICP: x 자리마다 원소 이름(막대 그래프)


def num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


def load_curves(path: str | Path) -> tuple[str, list[Curve]] | None:
    """위 종류 파일이면 (종류, 곡선들), 아니면 None. 확장자와 머리 몇 줄로만 가려서 빠름."""
    from datalab.io import aes, dm3, icp, pfa, utm, xps

    path = Path(path)
    suf = path.suffix.lower()
    if suf == ".dm3":
        return "TEM", [dm3.tem_curve(path)]
    if suf in (".xlsx", ".xlsm"):
        if xps.is_xps(path):
            return "XPS", xps.read_xps(path)
        if icp.is_icp(path):
            return "ICP", icp.read_icp(path)
        return None
    if suf == ".vgd":
        return "XPS", xps.read_vgd(path)
    if suf == ".vgp":
        return "XPS", xps.read_vgp(path)
    if suf == ".xls":  # 옛 엑셀은 Avantage XPS 만
        return ("XPS", xps.read_xps(path)) if xps.is_xps(path) else None
    if suf == ".csv":
        for kind, is_, read in (("AES", aes.is_aes, aes.read_aes), ("인장", utm.is_utm, utm.read_utm),
                                ("PFA", pfa.is_pfa, pfa.read_pfa)):
            if is_(path):
                return kind, read(path)
    return None
