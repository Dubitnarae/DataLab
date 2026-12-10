"""Gatan DigitalMicrograph .dm3(TEM 사진·회절) 읽기 — 의존성 없이 태그 구조만 따라간다.

머리: 판 번호(3)·길이·바이트 순서(1 = 작은 끝), 태그 머리는 큰 끝. 태그 묶음(20)·자료(21): 「%%%%」, 정보 개수, 정보(형식 번호 …).
ImageList 의 가장 큰 ImageData.Data 가 본 사진(첫째는 미리보기), Calibrations.Dimension.0 의 Scale·Units 가 픽셀 크기.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

SIMPLE = {2: "h", 3: "i", 4: "H", 5: "I", 6: "f", 7: "d", 8: "?", 9: "b", 10: "B", 11: "q", 12: "Q"}


@dataclass
class Dm3Image:
    path: Path
    image: np.ndarray = field(repr=False)
    scale: float | None  # 픽셀 하나 크기(units)
    units: str  # nm, µm, 1/nm(회절)
    meta: dict = field(default_factory=dict)  # 배율·가속 전압 등

    @property
    def um_per_px(self) -> float | None:
        """SEM 탭과 같은 µm/픽셀(실공간 사진만)."""
        k = {"nm": 1e-3, "µm": 1.0, "um": 1.0, "mm": 1e3}.get(self.units)
        return self.scale * k if self.scale and k else None


def _tags(f, E: str) -> dict:
    tags: dict = {}

    def group(pre: str):
        f.read(2)  # sorted, open
        n, = struct.unpack(">I", f.read(4))
        for i in range(n):
            t = f.read(1)[0]
            ln, = struct.unpack(">H", f.read(2))
            p = pre + "." + (f.read(ln).decode("latin1") or str(i))
            if t == 20:
                group(p)
            elif t == 21:
                f.read(4)  # %%%%
                ni, = struct.unpack(">I", f.read(4))
                data(p, struct.unpack(f">{ni}I", f.read(4 * ni)))
            else:
                raise ValueError(f"dm3 태그 형식을 모름({t})")

    def data(p: str, info: tuple):
        t = info[0]
        if t in SIMPLE:
            c = SIMPLE[t]
            tags[p] = struct.unpack(E + c, f.read(struct.calcsize(c)))[0]
        elif t == 18:  # 문자열
            f.seek(info[1], 1)
        elif t == 15:  # 구조체: [15, 이름 길이, 칸 수, (칸 이름 길이, 형식)…]
            types = info[4::2][:info[2]]
            tags[p] = [struct.unpack(E + SIMPLE[k], f.read(struct.calcsize(SIMPLE[k])))[0] for k in types]
        elif t == 20:  # 배열: [20, 원소 형식, 개수] 또는 구조체 배열 [20, 15, 이름 길이, 칸 수, (…)…, 개수]
            if info[1] == 15:
                types = info[5:5 + 2 * info[3]:2]
                f.seek(sum(struct.calcsize(SIMPLE[k]) for k in types) * info[-1], 1)
            else:
                c = SIMPLE[info[1]]
                tags[p] = ("array", f.tell(), info[2], c)  # 큰 사진은 위치만 기억
                f.seek(struct.calcsize(c) * info[2], 1)

    group("")
    return tags


def read_dm3(path: str | Path) -> Dm3Image:
    path = Path(path)
    with open(path, "rb") as f:
        ver, _, order = struct.unpack(">3I", f.read(12))
        if ver != 3:
            raise ValueError(f"dm3 판 번호가 3이 아닙니다({ver}): {path.name}")
        E = "<" if order == 1 else ">"
        tags = _tags(f, E)

        def arr(key: str) -> np.ndarray:
            _, off, n, c = tags[key]
            f.seek(off)
            return np.frombuffer(f.read(struct.calcsize(c) * n), dtype=np.dtype(E + c))

        data_keys = [k for k, v in tags.items() if k.endswith("ImageData.Data") and isinstance(v, tuple)]
        if not data_keys:
            raise ValueError(f"dm3 안에 사진이 없습니다: {path.name}")
        key = max(data_keys, key=lambda k: tags[k][2])
        pre = key[:-len(".Data")]
        w, h = tags.get(pre + ".Dimensions.0"), tags.get(pre + ".Dimensions.1")
        if not w or not h or w * h != tags[key][2]:
            raise ValueError(f"dm3 사진 크기를 읽지 못함(3차원·RGB 등): {path.name}")
        img = arr(key).astype(float).reshape(h, w)
        uk = pre + ".Calibrations.Dimension.0.Units"
        units = "".join(map(chr, arr(uk))) if isinstance(tags.get(uk), tuple) else ""
        scale = tags.get(pre + ".Calibrations.Dimension.0.Scale")
    pick = {"배율": "Indicated Magnification", "가속 전압 (V)": "Microscope Info.Voltage",
            "카메라 길이": "Indicated Camera Length"}
    meta = {}
    for name, end in pick.items():
        v = next((v for k, v in tags.items() if k.endswith(end) and isinstance(v, (int, float))), None)
        if v is not None:
            meta[name] = v
    return Dm3Image(path, img, float(scale) if scale else None, units.replace("u", "µ") if units == "um" else units, meta)


def tem_curve(path: str | Path):
    """그래프 탭 TEM 시료: 실공간 사진은 FFT 반지름 분포(가로 1/nm), 회절 사진(1/nm)은 중심에서의 반지름 강도."""
    from datalab.analysis import tem
    from datalab.io.curve import Curve

    d = read_dm3(path)
    r = tem.radial(d)
    row = {"크기 (px)": f"{d.image.shape[1]}×{d.image.shape[0]}",
           "픽셀 크기": f"{d.scale:.4g} {d.units}" if d.scale else "눈금 없음", **d.meta}
    if r["d_nm"] is not None:
        row[r["d_label"]] = round(float(r["d_nm"]), 4)
    row["판정"] = r["verdict"]
    p = Path(path)
    return Curve(p, f"{p.parent.name} · {p.stem}" if p.parent.name else p.stem, r["q"], r["profile"], "Spatial frequency q (1/nm)" if r["q_unit"] else "Radius (px)",
                 r["y_label"], row, {"dm3": d, **r}, logy=True)
