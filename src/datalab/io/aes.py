"""AES 장비가 내보낸 깊이 분포 「… Concentration.csv」.

원소마다 블록: 영역 이름(「unknown area」「Area 1」), 「no area description」, 원소(Nb1·O1.ls1), 점 개수, 그 아래 「x,농도」 줄.
파일 끝에 모든 원소를 옆으로 붙인 표가 한 번 더 있는데 블록과 같은 값이라 읽지 않는다.
가로축은 파일 첫 열 그대로(스퍼터 시간 — 단위는 파일에 없음). depthprofile·Intensity·Survey csv(원시 신호)는 읽지 않는다.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from datalab.io.curve import Curve


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def _blocks(lines: list[str]) -> dict[str, np.ndarray]:
    out, i = {}, 0
    while i + 3 < len(lines):
        n = lines[i + 3].strip().rstrip(",")
        if lines[i + 1].strip().rstrip(",") == "no area description" and n.isdigit():
            el, n = lines[i + 2].strip().rstrip(","), int(n)
            pts = []
            for ln in lines[i + 4:i + 4 + n]:
                f = ln.split(",")
                try:
                    pts.append((float(f[0]), float(f[1])))
                except (ValueError, IndexError):
                    break
            if pts:
                out[el] = np.array(pts)
            i += 4 + n
        else:
            i += 1
    return out


def is_aes(path: str | Path) -> bool:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            head = [fh.readline() for _ in range(4)]
    except OSError:
        return False
    return head[1].strip().rstrip(",") == "no area description" and head[3].strip().rstrip(",").isdigit()


def element(name: str) -> str:
    """「O1.ls1」「Cr2」 → O·Cr(전이 번호·꼬리 뗌)."""
    m = re.match(r"[A-Z][a-z]?", name)
    return m.group(0) if m else name


def oxide_depth(x: np.ndarray, y: np.ndarray) -> float | None:
    """산소 깊이 분포가 최대값과 안쪽(끝 5점) 값의 중간으로 처음 내려가는 x(선형 보간) — 산화층 두께 지표(FWHM 방식)."""
    if y.size < 6:
        return None
    k0 = int(np.argmax(y))
    half = (y[k0] + y[-5:].mean()) / 2
    for k in range(k0, y.size - 1):
        if y[k] >= half > y[k + 1]:
            return float(x[k] + (half - y[k]) * (x[k + 1] - x[k]) / (y[k + 1] - y[k]))
    return None


def depth_summary(x: np.ndarray, y: np.ndarray, el: str, u: str = "at.%") -> dict:
    """깊이 분포 곡선 하나의 요약(AES·XPS 깊이 분포 공용). 산소면 산화층 반감 위치도."""
    row = {f"표면 (처음 3점, {u})": float(y[:3].mean()), f"안쪽 (끝 5점, {u})": float(y[-5:].mean()),
           f"최대 ({u})": float(y.max()), "최대 위치": float(x[int(np.argmax(y))])}
    if u == "at.%" and element(el) == "O":
        d = oxide_depth(x, y)
        if d is not None:
            row["산화층 반감 위치"] = d
    return row


def read_aes(path: str | Path) -> list[Curve]:
    path = Path(path)
    blocks = _blocks(_lines(path))
    if not blocks:
        raise ValueError(f"AES 깊이 분포 블록이 없습니다: {path.name}")
    conc = "intensity" not in path.stem.lower()  # 같은 블록 형식의 Intensity.csv 는 신호 세기(counts)
    u = "at.%" if conc else "counts"
    base = re.sub(r"\s*Concentration$", "", path.stem, flags=re.I)
    names = [element(el) for el in blocks]
    out = []
    for el, a in blocks.items():
        x, y = a[:, 0], a[:, 1]
        # O1.ls1 → O, 한 파일에 같은 원소가 둘이면(전이가 다름) 장비 표기 그대로
        shown = element(el) if names.count(element(el)) == 1 else el
        out.append(Curve(path, f"{base} · {shown}", x, y, "Sputter time",
                         "Concentration (at.%)" if conc else "Intensity (counts)", depth_summary(x, y, el, u),
                         {"element": el}))
    return out
