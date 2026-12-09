"""PSA(입도) 측정 — PSA 뷰어가 저장한 library.json 기록을 그래프 탭 시료로.

.mea·.ngb 는 다시 해석하지 않는다(해석기는 PSA 뷰어 하나만, analysis/link.py 와 같은 원칙).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

RESULT_KEYS = ("D10", "D50", "D90", "D43", "D32", "Span", "Mode", "Uniformity")


@dataclass
class PsaData:
    sample_name: str
    edges: np.ndarray  # 구간 경계 크기(µm)
    cum: np.ndarray  # 경계까지 누적 부피 %
    record: dict = field(default_factory=dict)  # library.json 기록 그대로(key·sha·D50…)

    @property
    def path(self) -> str:
        """목록 풍선 도움말용(다른 종류는 원본 파일 경로) — PSA 는 .mea 이름·기록 번호."""
        return self.record.get("name") or self.record.get("key", "")

    @property
    def centers(self) -> np.ndarray:
        """구간 가운데(로그 눈금이라 기하 평균)."""
        return np.sqrt(self.edges[:-1] * self.edges[1:])

    @property
    def freq(self) -> np.ndarray:
        """구간별 부피 %."""
        return np.diff(self.cum)


def from_record(r: dict) -> PsaData:
    name = r.get("sample") or r.get("name") or r.get("key", "PSA")
    if r.get("sample") and r.get("record"):
        name += f" #{r['record']}"  # .mea 하나에 같은 시료 기록이 수십 개 — 범례에서 가르려고
    return PsaData(name, np.asarray(r["dist"]["x"], float), np.asarray(r["dist"]["Q"], float), r)


def summary(d: PsaData) -> dict:
    r = d.record
    row = {"기록": r.get("name", ""), "장비": r.get("instrument", ""), "SOP": r.get("sop", ""),
           "분산": r.get("dispersant", ""), "로트": r.get("lot", "")}
    row.update({f"{k} (µm)" if k.startswith("D") or k == "Mode" else k: r[k] for k in RESULT_KEYS if r.get(k) is not None})
    return {k: v for k, v in row.items() if v not in (None, "")}
