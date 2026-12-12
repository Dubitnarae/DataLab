"""Thermo Avantage 가 내보낸 XPS 엑셀(「…_survey.xlsx」「…_narrow.xlsx」).

시트마다 스캔 하나(Survey, Fe2p Scan …): 「Binding Energy (E)」 머리줄 아래 [BE, 빈칸, Counts/s, 빈칸, Backgnd.].
「Peak Table」 시트: Name·Start BE·Peak BE·End BE·Height CPS·FWHM eV·Area·Atomic %.
깊이 분포(「…_depth.xlsx」): 「Atomic % Profile」 시트의 「Peaks (P)\\Peaks」 머리줄 오른쪽이 원소, 다음 줄이
가로축 이름(Etch Depth·Etch Time …), 그다음 단위 줄 아래가 값. 원소마다 곡선 하나(깊이 nm 가 있는 시트를 먼저).
식각 단계별 스펙트럼(「…_depth_3D.xlsx」 「O1s Snap」 시트): 「Binding Energy (E)」 위에 「Etch Time (EtchTime)\\s」 줄(단계별 값),
아래 값 줄이 [BE, 빈칸, 단계1, 단계2 …]. 곡선 y 는 첫 단계(표면), meta["levels"] 에 전 단계를 담아 그래프가 겹쳐 그림.
옛 .xls 는 스캔 시트가 같고, 피크 표는 「Titles」 시트에 survey scan·narrow scan 두 덩어리로 있다.
Avantage 원본 .VGD(OLE 복합 파일, 「….DATA」 폴더 안 스캔 하나): VGData = 8바이트 실수, 모든 스캔을 합친 계수,
VGSpaceAxes = 축 하나 [26: 점 수 u32, 30: 시작 운동 에너지 f64, 38: 간격 f64]. 결합 에너지 = hν − 운동 에너지.
속성 스트림(이름 끝 「Q5nw4m3lIjudbfwyAayojlptCa」)의 305 = 머무는 시간(s), 306 = 스캔 횟수, 404 = 패스 에너지(eV).
Counts/s = 계수 / (머무는 시간 × 스캔 횟수) — Avantage 엑셀 내보내기 값과 같음.
피팅 결과는 VGD 가 아니라 「….DATA」 옆 처리 문서 「….vgp」(OLE)의 「Fitted Peaks/Contents」: 피크마다
[u32 바이트 길이][UTF-16 이름\0] 뒤에 f64 면적·위치(운동 에너지)·높이·FWHM·L/G 혼합. 「Data Spaces/Contents」 에 쓴 VGD 목록.
FWHM 은 피팅 매개변수라 Avantage 표 값(그림에서 다시 잰 값)과 1~2 % 다를 수 있음. Auger·수동 피크(「Peaks」)는 읽지 않음.
「Backgrounds/Contents」: 「CBackgroundItem」 뒤 36바이트 레코드[f64 운동 에너지 둘·u32 종류·u32·f64 그 스캔의 에너지 간격·u32]가 「01 80」 으로 이어짐.
그래프용 피팅 곡선: 성분 = GL 합 h·[(1−m)·exp(−4ln2·u²) + m/(1+4u²)], u=(BE−BE0)/FWHM (Avantage 엑셀 성분 열과 0.1 cps 안),
배경 = 상수 + 기울기 + c·(성분 합의 누적 면적, Shirley 항) 을 (데이터 − 성분 합) 에 최소제곱으로 맞춤.
Avantage 「Smart」 배경 규칙은 파일에 없어 그대로는 못 만듦 — NAS 141개 스캔에서 Avantage 배경과 피크 높이의 중앙 1.4 %,
5 % 넘는 건 13개(큰 배경 위 작은 피크: K2p·S2p 등).
같은 폴더의 .xml(차트 모양 정보뿐)은 읽지 않는다.
"""

from __future__ import annotations

import glob
import re
import struct
from pathlib import Path

import numpy as np

from datalab.io.curve import Curve, num

HEAD = "Binding Energy (E)"
PROFILE = "Peaks (P)\\Peaks"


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
        return any(r and (r[0] == HEAD or PROFILE in r) for _, r in zip(range(30), ws.iter_rows(values_only=True)))
    finally:
        wb.close()


def _scan(ws) -> tuple[np.ndarray, np.ndarray, dict | None] | None:
    """(BE, 첫 단계 Counts/s, 단계 정보 또는 None). 단계 정보: {"label": "Etch Time", "unit": "s", "values": [...], "y": (점 수, 단계 수)}."""
    x, ys, on, axis = [], [], False, None
    for r in ws.iter_rows(values_only=True):
        if not r:
            continue
        if r[0] == HEAD:
            on = True
        elif not on and axis is None and len(r) > 3 and isinstance(r[1], str) and "\\" in r[1] \
                and isinstance(r[2], (int, float)):  # 「Etch Time (EtchTime)\s」 줄 하나만(첫 줄) — Etch Level 은 번호뿐
            name, unit = r[1].split("\\", 1)
            vals = [v for v in r[2:] if isinstance(v, (int, float))]
            axis = {"label": name.split(" (")[0], "unit": unit, "values": vals}
        elif on and isinstance(r[0], (int, float)) and len(r) > 2 and isinstance(r[2], (int, float)):
            n = len(axis["values"]) if axis else 1
            x.append(r[0])
            ys.append([v if isinstance(v, (int, float)) else np.nan for v in r[2:2 + n]])
    if len(x) <= 2:
        return None
    y = np.array(ys, float)
    if axis and y.shape[1] > 1:
        axis["y"] = y
        return np.array(x, float), y[:, 0], axis
    return np.array(x, float), y[:, 0], None


def _profile(ws) -> tuple[str, np.ndarray, dict[str, np.ndarray]] | None:
    """at.% 깊이 분포 시트면 (가로축 이름, x, {원소: at.%}), 아니면 None."""
    rows = iter(ws.iter_rows(values_only=True))
    for r in rows:
        if r and PROFILE in r:
            break
    else:
        return None
    k = list(r).index(PROFILE)
    els = [str(c).strip() for c in r[k + 1:] if c]
    axes, units = next(rows, ()), next(rows, ())
    if not any("Atomic %" in str(c) for c in units if c):  # Atomic Weight Percent 시트는 건너뜀
        return None
    names = [str(c).split(" (")[0] for c in axes[:k] if c]
    ax = 0 if "Etch Depth" not in names else names.index("Etch Depth")
    data = []
    for r in rows:
        if not (r and isinstance(r[0], (int, float))):
            break
        data.append([r[ax]] + [c if isinstance(c, (int, float)) else np.nan for c in r[k + 1:k + 1 + len(els)]])
    if len(data) < 3:
        return None
    a = np.array(data, float)
    unit = units[ax] or ""
    return f"{names[ax]} ({unit})" if unit else names[ax], a[:, 0], dict(zip(els, a[:, 1:].T))


def _profiles(path: Path, wb, base: str) -> list[Curve]:
    from datalab.io.aes import depth_summary

    found = [p for p in map(_profile, wb.worksheets) if p]
    if not found:
        return []
    xl, x, cols = max(found, key=lambda p: p[0].startswith("Etch Depth"))
    return [Curve(path, f"{base} · {el}", x, y, xl.capitalize(), "Concentration (at.%)",
                  depth_summary(x, y, el), {"element": el})
            for el, y in cols.items() if np.nanmax(y) > 0]  # 전부 0 인 원소는 뺌


AL_KA = 1486.68  # eV. shortcut: 광원을 Al Kα 로 고정(NAS 파일 전부 Al K Alpha), 다른 광원 원본이 오면 속성에서 읽기


_PROPS = "Q5nw4m3lIjudbfwyAayojlptCa"


def _vgd_props(f) -> dict[int, float]:
    """Avantage 속성 집합에서 숫자(VT_I4·VT_R4·VT_R8)만. olefile.getproperties 는 VT_R4 를 못 읽어 직접 푼다."""
    st = next((s for s in f.listdir() if len(s) == 1 and s[0].endswith(_PROPS)), None)
    if st is None:
        return {}
    d = f.openstream(st).read()
    out = {}
    try:
        so = struct.unpack_from("<I", d, 44)[0]
        for i in range(struct.unpack_from("<I", d, so + 4)[0]):
            pid, o = struct.unpack_from("<II", d, so + 8 + 8 * i)
            fmt = {3: "<i", 4: "<f", 5: "<d"}.get(struct.unpack_from("<H", d, so + o)[0])
            if fmt:
                out[pid] = struct.unpack_from(fmt, d, so + o + 4)[0]
    except struct.error:  # 잘린 속성 — 있는 것만
        pass
    return out


def vgp_peaks(path: str | Path) -> list[dict]:
    """처리 문서 .vgp 의 피팅 피크들(없으면 빈 목록)."""
    import math

    import olefile

    with olefile.OleFileIO(str(path)) as f:
        if not f.exists("Fitted Peaks/Contents"):
            return []
        d = f.openstream("Fitted Peaks/Contents").read()
        table = _peak_table_names(f.openstream("Peaks/Contents").read()) if f.exists("Peaks/Contents") else []
    out = []
    for m in re.finditer(rb"(?s)(.{4})((?:[\x20-\x7e]\x00){2,60})\x00\x00", d):
        if struct.unpack("<I", m.group(1))[0] != len(m.group(2)) + 2 or m.end() + 40 > len(d):
            continue
        area, ke, h, fw, lg = struct.unpack_from("<5d", d, m.end())
        # 이름처럼 보이는 다른 글자와 가리려고 값이 말이 되는지 확인
        if all(map(math.isfinite, (area, ke, h, fw, lg))) and 0 < ke < 2000 and 0 < fw < 30 and 0 <= lg <= 1 and h >= 0:
            name = m.group(2).decode("utf-16-le")
            # 표에서 이름을 바꾼 성분(O1s Scan C → Na Augerline 처럼 Auger·겹친 피크)은 그 이름으로 보여 줌
            label = next((n for n, k, hh, _ in table if abs(k - ke) < 1e-6 and abs(hh - h) <= 1e-6 * max(h, 1)), name)
            out.append({"name": name, "label": re.sub(r"\s*Scan\b", "", label), "BE": AL_KA - ke, "height": h,
                        "FWHM": fw, "area": area, "LG": lg})
    many = {lb for lb in (q["label"] for q in out) if sum(q["label"] == lb for q in out) > 1}
    for p in out:  # 같은 이름이 여럿(Ag4s peak ×4)이면 원래 성분 글자를 붙여 가림
        if p["label"] in many and p["label"] != re.sub(r"\s*Scan\b", "", p["name"]):
            p["label"] += f" ({p['name'].split()[-1]})"
    return out


_PEAK_ITEM = bytes.fromhex("5ae90d01e568d211851a006097c81436")  # 「Peaks/Contents」 CPeakItem 레코드 앞 GUID


def vgp_table(path: str | Path) -> list[dict]:
    """처리 문서 피크 표의 정량 값: name·n(스캔 점 수 − 1)·use(원자 % 에 넣는지, 이중선 약한 쪽은 0)·rsf·ke·area.
    이름 뒤 [16: 점 수 − 1 u32, 36: use u8, 37: RSF f64, 54: 운동 에너지 f64, 78: 면적 f64(엑셀 Area (P) 와 같음)]."""
    import olefile

    with olefile.OleFileIO(str(path)) as f:
        d = f.openstream("Peaks/Contents").read() if f.exists("Peaks/Contents") else b""
    out = []
    for r in d.split(_PEAK_ITEM)[1:]:
        i = 8 + struct.unpack_from("<I", r, 4)[0] + 4
        k = struct.unpack_from("<I", r, i)[0]
        b = r[i + 4 + k:]
        out.append({"name": r[i + 4:i + 4 + k].decode("utf-16-le").rstrip("\0"), "use": b[36],
                    "n": struct.unpack_from("<I", b, 16)[0], "rsf": struct.unpack_from("<d", b, 37)[0],
                    "ke": struct.unpack_from("<d", b, 54)[0], "area": struct.unpack_from("<d", b, 78)[0]})
    return out


def vgd_points(path: str | Path) -> int:
    import olefile

    with olefile.OleFileIO(str(path)) as f:
        return struct.unpack_from("<I", f.openstream("VGSpaceAxes").read(), 26)[0]


def _peak_table_names(d: bytes) -> list[tuple[str, float, float, int]]:
    """처리 문서 피크 표(「Peaks/Contents」)의 (이름, 운동 에너지, 높이, 그 피크가 있는 스캔의 점 수 − 1). 깨진 레코드는 건너뜀."""
    out = []
    for r in d.split(_PEAK_ITEM)[1:]:
        try:
            i = 8 + struct.unpack_from("<I", r, 4)[0] + 4  # 만든 사람 이름 건너뜀
            n = struct.unpack_from("<I", r, i)[0]
            name = r[i + 4:i + 4 + n].decode("utf-16-le").rstrip("\0")
            ke, h = struct.unpack_from("<2d", r, i + 4 + n + 54)
            out.append((name, ke, h, struct.unpack_from("<I", r, i + 4 + n + 16)[0]))
        except (struct.error, UnicodeDecodeError):
            continue
    return out


def vgp_backgrounds(path: str | Path) -> list[tuple[float, float, float]]:
    """배경 구간들 (높은 BE, 낮은 BE, 그 스캔의 에너지 간격 — Survey 1.0·원소 스캔 0.1 처럼 스캔을 가림)."""
    import olefile

    with olefile.OleFileIO(str(path)) as f:
        d = f.openstream("Backgrounds/Contents").read() if f.exists("Backgrounds/Contents") else b""
    o, out = d.find(b"CBackgroundItem"), []
    if o < 0:
        return []
    o += len(b"CBackgroundItem")
    while o + 36 <= len(d):
        k1, k2 = struct.unpack_from("<dd", d, o)
        if not (0 < k1 < k2 < 2000):
            break
        out.append((AL_KA - k1, AL_KA - k2, struct.unpack_from("<d", d, o + 24)[0]))
        o += 36
        if d[o:o + 2] != b"\x01\x80":
            break
        o += 2
    return out


def vgp_fit(path: str | Path | None) -> dict:
    """처리 문서의 피팅 피크와 배경 구간. 없거나 깨졌으면 빈 값."""
    try:
        if path and Path(path).is_file():
            return {"peaks": vgp_peaks(path), "bgs": vgp_backgrounds(path), "marks": vgp_marks(path)}
    except (OSError, struct.error):  # 깨진·잠긴 처리 문서 — 스펙트럼만
        pass
    return {"peaks": [], "bgs": [], "marks": []}


def vgp_marks(path: str | Path) -> list[tuple[str, float, int]]:
    """피크 표의 (이름, 결합 에너지, 스캔 점 수 − 1) — Survey 그래프에 피크 이름을 붙일 때(점 수로 Survey 것만 고름)."""
    import olefile

    with olefile.OleFileIO(str(path)) as f:
        d = f.openstream("Peaks/Contents").read() if f.exists("Peaks/Contents") else b""
    return [(n, AL_KA - ke, npts) for n, ke, _, npts in _peak_table_names(d)]


def gl_sum(x, p: dict) -> np.ndarray:
    u = (np.asarray(x, float) - p["BE"]) / p["FWHM"]
    return p["height"] * ((1 - p["LG"]) * np.exp(-4 * np.log(2) * u ** 2) + p["LG"] / (1 + 4 * u ** 2))


def fit_background(x: np.ndarray, y: np.ndarray, peaks_sum: np.ndarray) -> np.ndarray:
    """상수 + 기울기 + c·Shirley 항(성분 합을 낮은 BE 끝부터 누적, x 는 BE 내림차순)을 y − 성분 합에 최소제곱.
    c 가 음수(높은 BE 쪽이 더 낮아지는 Shirley — 말이 안 됨)면 직선만."""
    p = peaks_sum
    s = np.concatenate([np.cumsum(((p[1:] + p[:-1]) / 2)[::-1])[::-1], [0.0]]) * abs(float(x[1] - x[0]))
    cols = [np.ones_like(x), x - x.mean(), s]
    a = np.column_stack(cols)
    coef, *_ = np.linalg.lstsq(a, y - p, rcond=None)
    if coef[2] < 0:
        a = a[:, :2]
        coef, *_ = np.linalg.lstsq(a, y - p, rcond=None)
    return a @ coef


def fit_curves(x: np.ndarray, y: np.ndarray, fit: dict, reg: str) -> dict | None:
    """그래프에 겹칠 피팅 곡선: 배경 구간마다 x·배경·(성분 이름, 배경+성분)·envelope. 이 스캔에 맞는 게 없으면 None."""
    mine = [p for p in fit["peaks"] if p["name"].lower().startswith(reg.lower())]
    out, step = [], abs(float(x[1] - x[0])) if x.size > 1 else 0.0
    for hi_be, lo_be, bstep in fit["bgs"]:
        if abs(bstep - step) > 1e-6:  # 다른 스캔(Survey 등)의 배경 구간
            continue
        k = np.where((x <= hi_be + 1e-6) & (x >= lo_be - 1e-6))[0]
        inside = [p for p in mine if lo_be <= p["BE"] <= hi_be]
        if k.size < 5 or not inside:
            continue
        xr, yr = x[k[0]:k[-1] + 1], y[k[0]:k[-1] + 1]
        shapes = [gl_sum(xr, p) for p in inside]
        b = fit_background(xr, yr, sum(shapes))
        comps = [(p.get("label") or re.sub(r"\s*Scan\b", "", p["name"]), b + s) for p, s in zip(inside, shapes)]
        out.append({"i0": int(k[0]), "x": xr, "bg": b, "comps": comps, "env": b + sum(shapes)})
    return {"regions": out} if out else None


def vgp_scans(path: str | Path) -> list[Path]:
    """.vgp 가 쓴 VGD 중 지금 있는 파일들."""
    import olefile

    path = Path(path)
    with olefile.OleFileIO(str(path)) as f:
        txt = f.openstream("Data Spaces/Contents").read().decode("utf-16-le", "ignore") \
            if f.exists("Data Spaces/Contents") else ""
    rel = dict.fromkeys(re.findall(r"\.\\[^\x00]*?\.VGD", txt, flags=re.I))
    return [p for p in (path.parent / r[2:].replace("\\", "/") for r in rel) if p.is_file()]


def _fit_rows(peaks: list[dict], reg: str) -> dict:
    """한 원소 스캔에 맞는 피팅 피크(이름이 그 원소로 시작: O1s → O1s Scan A)를 결과 표 열로."""
    mine = sorted((p for p in peaks if p["name"].lower().startswith(reg.lower())), key=lambda p: p["name"])
    labels = [p.get("label") or re.sub(r"\s*Scan\b", "", p["name"]) for p in mine]
    own = [n.lower().startswith(reg.lower()) for n in labels]  # Na Augerline 처럼 다른 이름은 면적 비에서 뺌
    tot = sum(p["area"] for p, o in zip(mine, own) if o) or 1.0
    row = {}
    for p, n, o in zip(mine, labels, own):
        row.update({f"{n} BE (eV)": round(p["BE"], 2), f"{n} FWHM (eV)": round(p["FWHM"], 2),
                    f"{n} 높이 (counts/s)": round(p["height"], 1), f"{n} 면적": round(p["area"], 1)})
        if o:
            row[f"{n} 면적 비 (%)"] = round(100 * p["area"] / tot, 1)
    return row


def read_vgp(path: str | Path) -> list[Curve]:
    """처리 문서를 열면 그 시료의 스캔 VGD 전부(피팅 결과 포함)."""
    path = Path(path)
    scans = vgp_scans(path)
    if not scans:
        raise ValueError(f"이 처리 문서가 쓴 VGD 파일이 옆 「….DATA」 폴더에 없습니다: {path.name}")
    fit = vgp_fit(path)
    return [c for s in scans for c in read_vgd(s, fit)]


def read_vgd(path: str | Path, fit: dict | None = None) -> list[Curve]:
    """Avantage 원본 스캔 하나. 「O1s Scan_0.VGD」처럼 꼬리 번호가 붙은 사본(보정·피팅본)은 이름 끝에 #번호.
    fit: vgp_fit 결과(None 이면 「X.DATA」 옆 「X.vgp」 에서 찾음). 피팅은 전하 보정본(꼬리 번호) 기준이라
    보정본이 따로 있는 원본에는 표만 붙이고 곡선은 겹치지 않음."""
    import olefile

    path = Path(path)
    if not olefile.isOleFile(str(path)):
        raise ValueError(f"Avantage VGD 파일이 아닙니다: {path.name}")
    with olefile.OleFileIO(str(path)) as f:
        if not (f.exists("VGData") and f.exists("VGSpaceAxes")):
            raise ValueError(f"VGD 안에 스펙트럼이 없습니다: {path.name}")
        y = np.frombuffer(f.openstream("VGData").read(), "<f8").astype(float)
        sa = f.openstream("VGSpaceAxes").read()
        pr = _vgd_props(f)
    naxes = struct.unpack_from("<I", sa, 4)[0] if len(sa) >= 8 else 0
    if naxes != 1 or len(sa) < 46:
        raise ValueError(f"다차원(깊이·지도) VGD 는 아직 못 읽습니다: {path.name}")
    n, ke0, step = struct.unpack_from("<Idd", sa, 26)
    if n != y.size:
        raise ValueError(f"VGD 점 수가 맞지 않습니다({n} ≠ {y.size}): {path.name}")
    x = AL_KA - (ke0 + step * np.arange(n))
    m = re.match(r"(.*?)(?:_(\d+))?$", path.stem)
    reg, tail = _region(m.group(1)), m.group(2)
    base = re.sub(r"(-csc-fit)?\.DATA$", "", path.parent.name, flags=re.I)
    dwell, scans = pr.get(305), pr.get(306)
    cps = bool(dwell and scans and dwell > 0 and scans > 0)
    if cps:
        y = y / (float(np.float32(dwell)) * scans)  # 저장값 float32(0.05 → 0.0500000007) 그대로 — 장비 프로그램과 같은 계산
    u = "Counts/s" if cps else "Counts"
    k = int(np.nanargmax(y))
    row = {f"최대 {u}": float(y[k]), "최대 위치 BE (eV)": round(float(x[k]), 2), "점 수": int(n)}
    if cps:
        row.update({"스캔 횟수": int(scans), "머무는 시간 (s)": round(float(dwell), 4)})
    if pr.get(404):
        row["패스 에너지 (eV)"] = round(float(pr[404]), 1)
    if fit is None:
        fit = vgp_fit(path.parent.with_suffix(".vgp") if path.parent.suffix.upper() == ".DATA" else None)
    meta = {"hv": AL_KA}
    if _survey(reg):
        meta["marks"] = [(be, nm) for nm, be, npts in fit.get("marks", []) if npts == n - 1 and " Scan " not in nm]
    else:
        row.update(_fit_rows(fit["peaks"], reg))
        if tail or not any(path.parent.glob(f"{glob.escape(m.group(1))}_*.VGD")):
            fc = fit_curves(x, y, fit, reg)
            if fc:
                meta["fit"] = fc
    return [Curve(path, f"{base} · {reg}" + (f" #{tail}" if tail else ""), x, y, "Binding energy (eV)",
                  f"Intensity ({u.lower()})", row, meta, invert_x=True)]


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
    return re.sub(r"\s*(Scan|Snap)(_\d+)?$", "", sheet).strip()


def read_xps(path: str | Path) -> list[Curve]:
    path = Path(path)
    wb = _book(path)
    try:
        peaks = peak_table(wb)
        base = re.sub(r"_(survey|narrow|depth\w*)$", "", path.stem, flags=re.I)
        out = _profiles(path, wb, base)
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
            levels = xy[2]
            if levels:
                v, u = levels["values"], f" ({levels['unit']})" if levels["unit"] else ""
                row.update({"단계 수": len(v), f"처음 {levels['label']}{u}": v[0], f"끝 {levels['label']}{u}": v[-1],
                            "표면 최대 Counts/s": float(np.nanmax(xy[1])),
                            "안쪽 최대 Counts/s": float(np.nanmax(levels["y"][:, -1]))})
            else:
                row["최대 Counts/s"] = float(np.nanmax(xy[1]))
            out.append(Curve(path, f"{base} · {reg}", xy[0], xy[1], "Binding energy (eV)", "Intensity (counts/s)",
                             {k: v for k, v in row.items() if not (isinstance(v, float) and np.isnan(v))},
                             {"sheet": ws.title, "peaks": peaks, **({"levels": levels} if levels else {}),
                              **({"marks": [(num(p.get("Peak BE")), p["Name"]) for p in peaks if p["_block"] == 0]}
                                 if _survey(reg) else {})},
                             invert_x=True))
        if not out:
            raise ValueError(f"XPS 스캔 시트가 없습니다: {path.name}")
        return out
    finally:
        wb.close()
