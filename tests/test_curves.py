"""그래프 탭 새 종류(XPS·AES·인장·PFA·ICP·TEM)와 VSM 밤 자동 처리. 실측 파일 대신 같은 형식의 가짜 파일을 만든다."""

import struct

import numpy as np
import pytest

from datalab.io import load_any
from datalab.io import aes as aes_io
from datalab.io import dm3 as dm3_io
from datalab.io import utm as utm_io


# ------------------------------------------------------------------ 가짜 파일
def xps_xlsx(tmp_path, name="M1 260304A_narrow"):
    import openpyxl

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for reg, c in (("Fe2p", 710.6), ("O1s", 531.7)):
        ws = wb.create_sheet(f"{reg} Scan")
        for _ in range(6):
            ws.append([None])
        ws.append(["Axis", "Energy", "Elements=", 41])
        ws.append(["Binding Energy (E)", None, None, None, "Backgnd."])
        ws.append(["eV", None, "Counts / s", None, "Counts / s"])
        for be in np.linspace(c + 4, c - 4, 41):
            ws.append([float(be), None, float(1000 + 5000 * np.exp(-((be - c) / 1.2) ** 2)), None, 0])
    pt = wb.create_sheet("Peak Table")
    pt.append(["Peak Table : "])
    pt.append([" ", "Name ", "Start BE", "Peak BE", "End BE", "Height CPS", "FWHM eV", "Area (P) CPS.eV",
               "Area (N) TPP-2M", "Atomic %"])
    pt.append([None, "Fe2p3", 718.2, 710.65, 701.7, 14899.3, 3.66, 76708.8, 150.0, 6.18])
    pt.append([None, "O1s", 538.1, 531.7, 526.0, 68237.8, 3.13, 212031.5, 1230.3, 50.7])
    p = tmp_path / f"{name}.xlsx"
    wb.save(p)
    return p


def aes_csv(tmp_path):
    x = np.arange(-0.2, 5.5, 0.2)
    o = 30 * np.exp(-np.clip(x, 0, None) / 0.3)  # 표면 산화층
    ni = 45 - 30 * np.exp(-np.clip(x, 0, None) / 0.5)
    lines = []
    for el, y in (("O1.ls1", o), ("Ni1", ni)):
        lines += ["unknown area", "no area description", el, str(x.size)] + [f"{a:.4f},{b:.4f}" for a, b in zip(x, y)] + [""]
    lines += ["unknown area", "no area description", ",O1.ls1,Ni1"]  # 끝의 합친 표(읽지 않음)
    p = tmp_path / "1 Ni 20-1 Concentration.csv"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def utm_csv(tmp_path):
    rows = ['"시험명","시험모드","시험종류","시험일"', '"a.xtak","싱글모드","인장","2026-09-01"', "",
            '"이름","직경","표점거리","항복하중","항복강도","인장하중","인장강도","연신율"',
            '"파라미터","","","0.2 %","0.2 %","","",""', '"단위","mm","mm","N","N/mm2","N","N/mm2","%"',
            '"1 _ 1","6.0","24.0","34000","1202.5","39000","1379.4","18.2"',
            '"1 _ 2","6.0","24.0","34500","1220.2","39200","1386.4","19.0"', ""]
    for sp in ("1 _ 1", "1 _ 2"):
        rows += [f'"{sp}",', '"시간","하중","스트로크","신율계1"', '"sec","N","mm","mm"']
        rows += [f'"{t / 10:g}","{t * 300:g}","{t * 0.01:g}","{"-.----" if t > 5 else t * 0.001}"' for t in range(20)]
        rows.append("")
    p = tmp_path / "이엠엘-260901-인장.csv"
    p.write_bytes("\r\n".join(rows).encode("cp949"))
    return p


def pfa_csv(tmp_path, name="SUS321_1"):
    head = ("Sample ID,Comments,Method Settings,Analysis Date,Rotation Rate (rpm),Sample Weight (grams),"
            "Av Energy Med mJ/kg,Av Angle Med (deg),Rest Angle (deg)")
    lines = [head, f"{name},,Flowability,07/08/26,0.3,95.16,27.44,66.05,32.40", "",
             "Avalanche Number,Used,Avalanche Data Time (sec),Avalanche Time (sec),Avalanche Energy  mJ/kg,Avalanche Angle (deg)",
             "1,Yes,85.60,7.80,33.23,77.20", "2,No,104.37,18.80,54.74,69.89", "3,Yes,124.47,19.97,45.05,74.80",
             "29.10,137.90,69.68"]
    p = tmp_path / f"{name}.csv"
    p.write_bytes("\r\n".join(lines).encode("utf-16-le"))  # 장비 파일은 BOM 없는 UTF-16
    return p


def icp_xlsx(tmp_path, name="eml-261127(G2026-17189)1", rows=None):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows or [[None, "Cr", "Fe", "si", "Zr"], [None, "ppm", "ppm", "ppm", "ppm"],
                      ["CuCrZr-E261112", 8423.1, 132.7, 215.0, 1275.9], ["CuCrZr-E261113", 8100.0, 140.0, 200.0, 1200.0],
                      [None], [None, "wt% 단위환산"], ["Sample", "Cr"], ["CuCrZr-E261112", 0.84]]:
        ws.append(r)
    p = tmp_path / f"{name}.xlsx"
    wb.save(p)
    return p


def _dm3_bytes(tags: dict) -> bytes:
    """io/dm3 이 읽는 만큼의 최소 dm3 쓰기(값 작은 끝, 태그 머리 큰 끝). 「#」로 시작하는 키는 이름 없는 태그(실제 dm3 의 목록 칸)."""
    def group(d: dict) -> bytes:
        out = b"\x00\x00" + struct.pack(">I", len(d))
        for k, v in d.items():
            lab = b"" if k.startswith("#") else k.encode("latin1")
            if isinstance(v, dict):
                out += b"\x14" + struct.pack(">H", len(lab)) + lab + group(v)
                continue
            out += b"\x15" + struct.pack(">H", len(lab)) + lab + b"%%%%"
            if isinstance(v, np.ndarray):
                code = {np.dtype("float32"): 6, np.dtype("uint16"): 4}[v.dtype]
                out += struct.pack(">4I", 3, 20, code, v.size) + v.astype("<" + v.dtype.str[1:]).tobytes()
            elif isinstance(v, float):
                out += struct.pack(">2I", 1, 6) + struct.pack("<f", v)
            else:
                out += struct.pack(">2I", 1, 5) + struct.pack("<I", v)
        return out

    return struct.pack(">3I", 3, 0, 1) + group(tags)


def dm3_file(tmp_path, img: np.ndarray, scale: float, units: str = "nm", name="600000X0001.dm3"):
    h, w = img.shape
    data = {"ImageData": {"Data": img.astype(np.float32).ravel(), "Dimensions": {"#0": w, "#1": h},
                          "Calibrations": {"Dimension": {"#0": {"Scale": scale, "Units": np.array([ord(c) for c in units], np.uint16)}}}}}
    # 첫 사진은 미리보기(작음), 둘째가 본 사진 — 실제 dm3 와 같은 순서
    thumb = {"ImageData": {"Data": np.zeros(4, np.float32), "Dimensions": {"#0": 2, "#1": 2}}}
    p = tmp_path / name
    p.write_bytes(_dm3_bytes({"ImageList": {"#0": thumb, "#1": data}, "ImageTags": {"Microscope Info": {"Voltage": 200000.0}}}))
    return p


def amorphous(n=256, scale=0.035, d=0.2, seed=0):
    """d 간격 넓은 고리(비정질 halo)만 있는 사진: 잡음을 고리 모양 띠 필터로 거름."""
    rng = np.random.default_rng(seed)
    f = np.fft.fftshift(np.fft.fft2(rng.normal(size=(n, n))))
    yy, xx = np.indices((n, n))
    r = np.hypot(yy - n // 2, xx - n // 2)
    k = n * scale / d
    img = np.real(np.fft.ifft2(np.fft.ifftshift(f * np.exp(-((r - k) / (0.15 * k)) ** 2))))
    return img + 0.3 * rng.normal(size=(n, n)) * img.std()


# ------------------------------------------------------------------ 읽기
def test_xps(tmp_path):
    kind, cs = load_any(xps_xlsx(tmp_path))
    assert kind == "XPS" and [c.sample_name for c in cs] == ["M1 260304A · Fe2p", "M1 260304A · O1s"]
    fe = cs[0]
    assert fe.invert_x and fe.x[np.argmax(fe.y)] == pytest.approx(710.6, abs=0.3)
    assert fe.summary["원자 %"] == 6.18 and fe.summary["피크 BE (eV)"] == 710.65


def test_xps_depth_profile(tmp_path):
    """「…_depth.xlsx」: 시간만 있는 at.% 시트, wt% 시트보다 깊이(nm) 있는 at.% 시트를 고름. 전부 0 인 원소는 뺌."""
    import openpyxl

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    t = np.arange(10.0)
    o = 20 - 15 / (1 + np.exp(-(t - 4)))  # 표면에 산소가 많은 분포
    for title, axes, unit in (("Atomic % Profile", ["Etch Time (EtchTime)"], "Atomic % (%)"),
                              ("Weight", ["Etch Depth (EtchDepth)", "Etch Time (EtchTime)"], "Atomic Weight Percent (%)"),
                              ("Atomic % Profile (1)", ["Etch Depth (EtchDepth)", "Etch Time (EtchTime)"], "Atomic % (%)")):
        ws = wb.create_sheet(title)
        n = len(axes)
        ws.append(["Axis", "Peaks", "Elements=", 3])
        ws.append([None] * n + ["Peaks (P)\\Peaks", "O1s", "Li1s", "Zr3d5"])
        ws.append(axes)
        ws.append(["nm", "s"][:n] if n == 2 else ["s"])
        ws.cell(ws.max_row, n + 2, unit)
        for i in range(10):
            ws.append(([t[i] * 3.5, t[i] * 5] if n == 2 else [t[i] * 5]) + [None, float(o[i]), float(100 - o[i]), 0])
    p = tmp_path / "LLZO_depth.xlsx"
    wb.save(p)
    kind, cs = load_any(p)
    assert kind == "XPS" and [c.sample_name for c in cs] == ["LLZO · O1s", "LLZO · Li1s"]
    assert cs[0].xlabel == "Etch depth (nm)" and cs[0].x[-1] == pytest.approx(31.5)
    assert cs[0].summary["산화층 반감 위치"] == pytest.approx(4 * 3.5, abs=1)  # 초 단위(≈20)가 아니라 nm


def xps_3d(tmp_path):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "O1s Snap"
    ws.append(["Axis", "Energy", "Elements=", 20])
    ws.append([None, "Etch Time (EtchTime)\\s", 0, 5, 10])
    ws.append([None, "Etch Level (EtchLevel)\\", 0, 1, 2])
    ws.append(["Binding Energy (E)"])
    ws.append(["eV", None, "Counts/s", "Counts/s", "Counts/s"])
    for be in np.linspace(535, 527, 20):
        g = float(np.exp(-((be - 531) / 1.2) ** 2))
        ws.append([float(be), None, 4000 * g, 3000 * g, 2000 * g])
    p = tmp_path / "LLZO_depth_3D.xlsx"
    wb.save(p)
    return p


def test_xps_etch_levels(tmp_path):
    """「…_depth_3D.xlsx」: 시트마다 식각 단계별 스펙트럼 — 곡선 y 는 첫 단계, meta levels 에 전 단계, 그림은 단계 수만큼 선."""
    from matplotlib.figure import Figure

    from datalab.plot import figures

    kind, (c,) = load_any(xps_3d(tmp_path))
    assert kind == "XPS" and c.sample_name == "LLZO · O1s" and c.y.max() == pytest.approx(4000, rel=0.05)
    lv = c.meta["levels"]
    assert lv["values"] == [0, 5, 10] and lv["y"].shape == (20, 3) and lv["unit"] == "s"
    assert c.summary["단계 수"] == 3 and c.summary["끝 Etch Time (s)"] == 10
    ax = figures.draw_xy(Figure(), [(c.sample_name, c.x, c.y, {"levels": lv})], c.xlabel, c.ylabel, invert_x=True)[0]
    assert len(ax.lines) == 3 and ax.get_legend_handles_labels()[1] == ["LLZO · O1s — Etch Time 0 s",
                                                                      "LLZO · O1s — Etch Time 10 s"]


def test_xps_titles_two_blocks(tmp_path):
    """옛 .xls 모양: 피크 표가 Titles 에 survey·narrow 두 덩어리, 전체 스캔 시트는 「XPS Survey」."""
    import openpyxl

    from datalab.io import xps as xps_io

    p = xps_xlsx(tmp_path)
    wb = openpyxl.load_workbook(p)
    del wb["Peak Table"]
    ws = wb.copy_worksheet(wb["O1s Scan"])
    ws.title = "XPS Survey"
    t = wb.create_sheet("Titles")
    for r in (["survey scan", "Name ", "Peak BE", "FWHM eV", "Atomic %"], [None, "Fe2p", 710.0, 3.0, 40.0],
              [None, "O1s", 531.0, 2.0, 60.0], [None],
              ["narrow scan", "Name ", "Peak BE", "FWHM eV", "Atomic %"], [None, "Fe2p3 Scan A", 710.7, 1.5, 2.5]):
        t.append(r)
    wb.save(p)
    cs = {c.sample_name.split(" · ")[1]: c.summary for c in xps_io.read_xps(p)}
    assert cs["Fe2p"]["피크 BE (eV)"] == 710.7 and cs["Fe2p"]["원자 %"] == 2.5  # narrow 줄 먼저
    assert cs["XPS Survey"] == {"Fe2p (at.%)": 40.0, "O1s (at.%)": 60.0, "최대 Counts/s": cs["XPS Survey"]["최대 Counts/s"]}
    sv = next(c for c in xps_io.read_xps(p) if "Survey" in c.sample_name)
    assert sv.meta["marks"] == [(710.0, "Fe2p"), (531.0, "O1s")]  # Survey 그래프 피크 이름(survey 덩어리만)
    from matplotlib.figure import Figure

    from datalab.plot import figures

    ax = figures.draw_xy(Figure(), [("S", sv.x, sv.y, {"marks": sv.meta["marks"] + [(5000.0, "밖")]})], "BE", "I",
                         invert_x=True)[0]
    shown = [t.get_text() for t in ax.texts]
    assert "밖" not in shown and set(shown) <= {"Fe2p", "O1s"}  # 그래프 범위 밖 피크는 안 씀


def test_aes(tmp_path):
    kind, cs = load_any(aes_csv(tmp_path))
    assert kind == "AES" and [c.meta["element"] for c in cs] == ["O1.ls1", "Ni1"]  # 끝의 합친 표는 안 읽음
    o = cs[0].summary
    assert o["표면 (처음 3점, at.%)"] > 25 and o["산화층 반감 위치"] == pytest.approx(0.3 * np.log(2), abs=0.1)
    assert aes_io.element("Cr2.ls1") == "Cr"


def test_utm(tmp_path):
    kind, cs = load_any(utm_csv(tmp_path))
    assert kind == "인장" and len(cs) == 2 and cs[0].sample_name.endswith("· 1_1")
    c = cs[0]
    assert c.summary["인장강도 (MPa)"] == 1379.4 and c.x.size == 20  # 「-.----」 신율계 빈 값이어도 하중·스트로크는 읽음
    assert c.y[-1] == pytest.approx(19 * 300 / (np.pi * 9))  # 하중 / (π d²/4)
    assert c.x[-1] == pytest.approx(0.19 / 24 * 100)
    g = utm_io.group_stats(cs)
    assert len(g) == 1 and g[0]["인장강도 (MPa)"].startswith("1383 ±")


def test_pfa(tmp_path):
    kind, cs = load_any(pfa_csv(tmp_path))
    assert kind == "PFA" and cs[0].sample_name == "SUS321_1"
    assert list(cs[0].y) == [33.23, 45.05]  # Used=No 는 뺌
    assert cs[0].summary["눈사태 각도 중앙값 (°)"] == 66.05 and cs[0].summary["눈사태 수(사용)"] == 2


def test_icp(tmp_path):
    kind, cs = load_any(icp_xlsx(tmp_path))
    assert kind == "ICP" and [c.sample_name for c in cs] == ["CuCrZr-E261112", "CuCrZr-E261113"]  # 아래 wt% 표는 안 읽음
    assert cs[0].bars == ["Cr", "Fe", "Si", "Zr"] and cs[0].summary["Si (ppm)"] == 215.0  # 소문자 si 도
    broken = icp_xlsx(tmp_path, "깨진", [[None, "Al", "B"], [None, "ppm", "ppm"], ["X", "#REF!", "#REF!"]])
    with pytest.raises(ValueError, match="값이 든 시료"):
        load_any(broken)


def test_dm3_and_tem_verdict(tmp_path):
    p = dm3_file(tmp_path, amorphous(), 0.035)
    d = dm3_io.read_dm3(p)
    assert d.image.shape == (256, 256) and d.scale == pytest.approx(0.035) and d.units == "nm"
    assert d.um_per_px == pytest.approx(0.035e-3) and d.meta["가속 전압 (V)"] == 200000
    kind, cs = load_any(p)
    s = cs[0].summary
    assert kind == "TEM" and s["판정"].startswith("비정질") and s["FFT 고리·점 간격 d (nm)"] == pytest.approx(0.2, abs=0.02)
    n = 256
    yy, xx = np.indices((n, n))
    lattice = amorphous(seed=1) + 3 * amorphous(seed=1).std() * np.cos(2 * np.pi * xx * 0.035 / 0.25)  # 0.25 nm 격자 무늬
    s = load_any(dm3_file(tmp_path, lattice, 0.035, name="c.dm3"))[1][0].summary
    assert s["판정"].startswith("결정") and s["FFT 고리·점 간격 d (nm)"] == pytest.approx(0.25, abs=0.01)
    s = load_any(dm3_file(tmp_path, amorphous(), 0.5, name="low.dm3"))[1][0].summary
    assert s["판정"].startswith("저배율")


def test_sem_reads_dm3_scale(tmp_path):
    from datalab.analysis import sem

    img = np.full((200, 200), 200.0)  # 명시야: 밝은 바탕에 어두운 입자 → 뒤집어 입자를 밝게
    yy, xx = np.indices(img.shape)
    img[np.hypot(yy - 100, xx - 100) < 30] = 40
    p = dm3_file(tmp_path, img, 2.0, "nm", "20000X0001.dm3")
    g = sem.load_gray(p)
    assert g[100, 100] > g[5, 5]
    r = sem.analyze(p)
    assert r["scale"]["um_per_px"] == pytest.approx(0.002) and r["scale"]["text"] == "dm3 보정값"


# ------------------------------------------------------------------ 화면
def test_gui_curves(qtbot, tmp_path):
    from datalab.gui.main_window import MainWindow

    w = MainWindow()
    qtbot.addWidget(w)
    w.db_root = tmp_path / "db"
    w.open_paths([str(xps_xlsx(tmp_path))])
    assert w.mode.currentText() == "XPS" and len(w.checked()) == 2
    assert w.fig.axes[0].xaxis_inverted()
    w.open_paths([str(utm_csv(tmp_path))])
    assert w.mode.currentText() == "인장"
    keys = [w.table.verticalHeaderItem(i).text() for i in range(w.table.rowCount())]
    assert "인장강도 (MPa)" in keys and "시료 평균 인장강도 (MPa)" in keys
    assert w.save_to_db() == (2, 0)  # 시편마다 측정 하나(file_db)
    w.open_paths([str(icp_xlsx(tmp_path))])
    ax = w.fig.axes[0]
    assert w.mode.currentText() == "ICP" and len(ax.patches) == 8 and ax.get_yscale() == "linear"  # 132~8423: 100배 안 됨
    w.open_paths([str(dm3_file(tmp_path, amorphous(), 0.035))])
    assert w.mode.currentText() == "TEM" and w.sem_tab.photos[-1]["path"].suffix == ".dm3"  # SEM 탭에도
    assert w.save_to_db() == (0, 0)  # TEM 은 DB 에 넣지 않음
    for kind, f in (("AES", aes_csv(tmp_path)), ("PFA", pfa_csv(tmp_path))):
        w.open_paths([str(f)])
        assert w.mode.currentText() == kind and w.fig.axes[0].get_lines()
    assert not w.unsaved()


# ------------------------------------------------------------------ VSM 밤 자동 처리
def test_vsm_auto_run(tmp_path):
    from datalab import db, vsm_auto
    from tests.test_vsm import lakeshore, loop

    folder = tmp_path / "VSM" / "241030"
    folder.mkdir(parents=True)
    h, m = loop(20.0)
    lakeshore(folder, {"hc": 20, "mr": 1, "ms": 1}, h, m)
    (folder / "메모.txt").write_text("1 2\n3 4\n", encoding="utf-8")  # 장비 형식 아님 → 건너뜀
    data = tmp_path / "data"
    assert vsm_auto.auto_run(folder.parent, data) == 0
    log = (data / "VSM_자동처리.log").read_text(encoding="utf-8")
    assert "저장 1" in log and "VSM 아님 1" in log and "실패 0" in log
    store = db.Store(data)
    try:
        s = store.samples("", "VSM")
        assert len(s) == 1 and s[0]["name"] == "X1 (241030)"
    finally:
        store.close()
    assert vsm_auto.auto_run(folder.parent, data) == 0
    assert "이미 있음 1" in (data / "VSM_자동처리.log").read_text(encoding="utf-8").splitlines()[-1]


def test_gui_xps_levels_processed(qtbot, tmp_path):
    """데이터 처리 탭 설정(구간·평활화)이 겹친 식각 단계 곡선에도 똑같이 걸림."""
    from datalab.gui.main_window import MainWindow

    w = MainWindow()
    qtbot.addWidget(w)
    w.open_paths([str(xps_3d(tmp_path))])
    it = w.checked()[0]
    it["proc"] = {"xmin": 529.0, "xmax": 533.0, "smooth": "aav", "smooth_n": 3}
    x = w.xy(it)[0]
    lv = w._levels(it, it["data"])["levels"]
    assert lv["y"].shape == (x.size, 3) and x.size < 20
    assert np.allclose(lv["y"][:, 0], w.xy(it)[1])  # 첫 단계 = 시료 곡선과 같은 처리


def test_xps_vgd(tmp_path, monkeypatch):
    """Avantage 원본 .VGD: 계수 ÷ (머무는 시간 × 스캔 횟수) = counts/s, 결합 에너지 = 1486.68 − 운동 에너지.
    olefile 은 쓰기를 못 해서 OLE 안 스트림만 가짜로."""
    import olefile

    from datalab.io import xps as xps_io

    n, ke0, step = 5, 941.48, 0.1
    counts = np.array([10.0, 20, 40, 20, 10])
    space = bytes(8) + bytes(18) + struct.pack("<Idd", n, ke0, step) + bytes(5)
    space = space[:4] + struct.pack("<I", 1) + space[8:]
    vals = [(305, 4, struct.pack("<f", 0.05)), (306, 3, struct.pack("<i", 20)), (404, 5, struct.pack("<d", 50.0))]
    so, body, offs = 48, b"", []
    for pid, t, v in vals:
        offs.append((pid, 8 + 8 * len(vals) + len(body)))
        body += struct.pack("<I", t) + v
    sec = struct.pack("<II", 8 + 8 * len(vals) + len(body), len(vals)) + b"".join(struct.pack("<II", *o) for o in offs) + body
    props = bytes(44) + struct.pack("<I", so) + sec
    streams = {"VGData": counts.astype("<f8").tobytes(), "VGSpaceAxes": space, "\x05" + xps_io._PROPS: props}

    class Fake:
        def __init__(self, _):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def exists(self, s):
            return s in streams

        def listdir(self):
            return [[s] for s in streams]

        def openstream(self, s):
            import io

            return io.BytesIO(streams[s[0] if isinstance(s, list) else s])

    d = tmp_path / "after DOE-1-csc-fit.DATA"
    d.mkdir()
    p = d / "O1s Scan_0.VGD"
    p.write_bytes(b"x")
    monkeypatch.setattr(olefile, "isOleFile", lambda _: True)
    monkeypatch.setattr(olefile, "OleFileIO", Fake)
    kind, (c,) = load_any(p)
    assert kind == "XPS" and c.sample_name == "after DOE-1 · O1s #0" and c.invert_x
    assert c.x[0] == pytest.approx(545.2) and c.x[-1] == pytest.approx(544.8)
    assert c.y[2] == pytest.approx(40 / (0.05 * 20), rel=1e-6)
    assert c.summary["스캔 횟수"] == 20 and c.summary["패스 에너지 (eV)"] == 50.0


def test_xps_vgp_peaks(monkeypatch):
    """처리 문서 .vgp 「Fitted Peaks/Contents」: [길이][UTF-16 이름] 뒤 면적·운동 에너지·높이·FWHM·L/G. 원소별 면적 비."""
    import io

    import olefile

    from datalab.io import xps as xps_io

    def rec(name, area, ke, h, fw):
        b = (name + "\0").encode("utf-16-le")
        return b"\x01\x80junk" + struct.pack("<I", len(b)) + b + struct.pack("<5d", area, ke, h, fw, 0.3) + bytes(40)

    data = b"CFittedPeakItem" + rec("O1s Scan A", 300.0, 956.48, 100.0, 1.4) + rec("O1s Scan B", 100.0, 954.8, 50.0, 2.4) \
        + rec("C1s Scan A", 50.0, 1201.88, 30.0, 1.1) + rec("O1s Scan C", 40.0, 951.16, 20.0, 2.6)

    def item(name, ke, h):  # 피크 표 CPeakItem: GUID, u32, [길이]만든 사람, u32, [길이]이름, 54바이트 뒤 운동 에너지·높이
        who, b = "X\0".encode("utf-16-le"), (name + "\0").encode("utf-16-le")
        return (xps_io._PEAK_ITEM + struct.pack("<II", 7, len(who)) + who + struct.pack("<II", 0, len(b)) + b
                + bytes(54) + struct.pack("<2d", ke, h) + bytes(40))

    table = item("O1s Scan A", 956.48, 100.0) + item("Na Augerline", 951.16, 20.0)

    class Fake:
        def __init__(self, _):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def exists(self, s):
            return s in ("Fitted Peaks/Contents", "Peaks/Contents")

        def openstream(self, s):
            return io.BytesIO(data if s.startswith("Fitted") else table)

    monkeypatch.setattr(olefile, "OleFileIO", Fake)
    pk = xps_io.vgp_peaks("x.vgp")
    assert [p["name"] for p in pk] == ["O1s Scan A", "O1s Scan B", "C1s Scan A", "O1s Scan C"]
    assert [p["label"] for p in pk] == ["O1s A", "O1s B", "C1s A", "Na Augerline"]  # 표에서 바꾼 이름(Auger)
    assert pk[0]["BE"] == pytest.approx(530.2) and pk[0]["FWHM"] == 1.4
    row = xps_io._fit_rows(pk, "O1s")
    assert row["O1s A 면적 비 (%)"] == 75.0 and row["O1s B BE (eV)"] == pytest.approx(531.88)
    assert row["Na Augerline BE (eV)"] == pytest.approx(535.52) and "Na Augerline 면적 비 (%)" not in row
    assert [(n, round(be, 2)) for n, be, _ in xps_io.vgp_marks("x.vgp")] == [("O1s Scan A", 530.2),
                                                                           ("Na Augerline", 535.52)]
    assert not any(k.startswith("C1s") for k in row)


def test_xps_fit_curves(monkeypatch):
    """.vgp 배경 구간(「CBackgroundItem」 36바이트 레코드) 읽기 + 성분(GL 합)·배경·envelope 계산."""
    import io

    import olefile
    from matplotlib.figure import Figure

    from datalab.io import xps as xps_io
    from datalab.plot import figures

    def bgrec(be_hi, be_lo, step):
        return struct.pack("<ddIIdI", 1486.68 - be_hi, 1486.68 - be_lo, 1, 2, step, 3)

    data = b"\x01\x00\x00\x00CBackgroundItem" + bgrec(1100, 1000, 1.0) + b"\x01\x80" + bgrec(536.5, 526.8, 0.1) + bytes(4)

    class Fake:
        def __init__(self, _):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def exists(self, s):
            return s == "Backgrounds/Contents"

        def openstream(self, s):
            return io.BytesIO(data)

    monkeypatch.setattr(olefile, "OleFileIO", Fake)
    bgs = xps_io.vgp_backgrounds("x.vgp")
    assert [(round(a, 2), round(b, 2), s) for a, b, s in bgs] == [(1100, 1000, 1.0), (536.5, 526.8, 0.1)]

    x = np.round(np.arange(545.0, 524.95, -0.1), 2)
    peaks = [{"name": "O1s Scan A", "BE": 530.2, "height": 1000.0, "FWHM": 1.4, "LG": 0.3, "area": 1},
             {"name": "O1s Scan B", "BE": 531.9, "height": 800.0, "FWHM": 2.4, "LG": 0.3, "area": 1},
             {"name": "C1s Scan A", "BE": 284.8, "height": 500.0, "FWHM": 1.2, "LG": 0.3, "area": 1}]
    y = 5000 + 10 * (x - 535) + sum(xps_io.gl_sum(x, p) for p in peaks[:2])
    f = xps_io.fit_curves(x, y, {"peaks": peaks, "bgs": bgs}, "O1s")
    (r,) = f["regions"]  # Survey 간격(1.0) 배경 구간은 안 씀, C1s 피크는 안 붙음
    assert r["x"][0] == pytest.approx(536.5) and r["x"][-1] == pytest.approx(526.8)
    assert [n for n, _ in r["comps"]] == ["O1s A", "O1s B"]
    k = (x <= 536.5 + 1e-9) & (x >= 526.8 - 1e-9)
    assert np.max(np.abs(r["env"] - y[k])) < 1.0  # 직선 배경 + 피크 = 데이터
    assert xps_io.fit_curves(x, y, {"peaks": peaks, "bgs": bgs}, "Ag3d") is None
    ax = figures.draw_xy(Figure(), [("O1s", x, y, {"fit": f})], "BE", "I", invert_x=True)[0]
    assert ax.get_legend_handles_labels()[1] == ["O1s", "Background", "O1s A", "O1s B", "Envelope"]


def test_gui_xps_fit_processed(qtbot):
    """데이터 처리 탭(구간·기준 빼기)이 피팅 곡선에도 시료 곡선과 똑같이 걸림."""
    from types import SimpleNamespace

    from datalab.gui.main_window import MainWindow
    from datalab.io import xps as xps_io

    w = MainWindow()
    qtbot.addWidget(w)
    x = np.round(np.arange(545.0, 524.95, -0.1), 2)
    peaks = [{"name": "O1s Scan A", "BE": 530.2, "height": 1000.0, "FWHM": 1.4, "LG": 0.3, "area": 1}]
    y = 5000 + 10 * (x - 535) + xps_io.gl_sum(x, peaks[0])
    fit = xps_io.fit_curves(x, y, {"peaks": peaks, "bgs": [(536.5, 526.8, 0.1)]}, "O1s")
    ref = {"kind": "XPS", "data": SimpleNamespace(x=x, y=np.full(x.size, 4000.0))}
    w.items.append(ref)
    it = {"kind": "XPS", "data": SimpleNamespace(x=x, y=y, meta={"fit": fit}),
          "proc": {"xmin": 528.0, "xmax": 540.0, "ref": ref}}
    (r,) = w._levels(it, it["data"])["fit"]["regions"]
    xp, yp, _ = w.xy(it)
    assert r["x"][0] == pytest.approx(536.5) and r["x"][-1] == pytest.approx(528.0)
    k = (xp <= 536.5 + 1e-9) & (xp >= 528.0 - 1e-9)
    assert np.max(np.abs(r["env"] - yp[k])) < 1.0  # 기준 빼고 잘린 데이터 위에 그대로
    it["proc"] = {"xmin": 540.0}  # 피팅 구간이 다 빠지면 곡선 없음
    assert w._levels(it, it["data"])["fit"]["regions"] == []


def test_place_marks_no_overlap():
    """Survey 피크 이름: 큰 피크 바로 옆 작은 피크도 이름·곡선·범례와 안 겹치고 축 안에 듦. 여러 시료의 같은 피크는 한 번만."""
    from matplotlib.figure import Figure
    from matplotlib.text import Text

    from datalab.plot import figures

    x = np.arange(1350.0, -10.5, -1.0)
    y = 1e5 + 2e6 * np.exp(-((x - 368) / 2) ** 2) + 2e4 * np.exp(-((x - 347) / 2) ** 2)
    marks = [(368.0, "Ag3d"), (347.0, "Ca2p"), (352.0, "Mg KLL")]
    items = [("A", x, y, {"marks": marks}), ("B", x, y * 0.8, {"marks": [(368.5, "Ag3d5")]})]
    for opt in ({}, {"ymax": 1e6}):
        panels = figures.draw_xy(Figure(figsize=(6, 4), layout="constrained"), items, "BE", "I", logx=False, invert_x=True)
        ax = panels[0]
        figures.apply_axes(ax, opt)
        figures.place_marks(panels)
        ax.figure.draw_without_rendering()
        ts = [t for t in ax.dl_marks if t.get_visible()]
        assert [t.get_text() for t in ts] == (["Ca2p", "Mg KLL"] if opt else ["Ag3d", "Ca2p", "Mg KLL"])
        bs = [Text.get_window_extent(t) for t in ts]
        boxes = bs + [ax.get_legend().get_window_extent()]
        assert not any(a.overlaps(b) for i, a in enumerate(boxes) for b in boxes[i + 1:])
        for ln in ax.lines:
            q = ax.transData.transform(ln.get_xydata())
            q = np.vstack([q[:-1] * (1 - f) + q[1:] * f for f in np.linspace(0, 1, 9)])
            assert not any(((q > b.min) & (q < b.max)).all(axis=1).any() for b in bs)
        assert all(b.y1 <= ax.bbox.y1 for b in bs)
        if opt:
            assert ax.get_ylim()[1] == 1e6  # 사용자가 정한 Y 최대는 그대로


def test_utm_fracture():
    """파단 뒤 0으로 떨어지는 점은 빼고, 떨어지던 중간 점도 뺌. 파단이 없거나 조금씩 주는 곡선은 전부 남김."""
    up, neck = np.linspace(0, 100, 50), np.linspace(99.9, 90, 20)
    assert utm_io.fracture_end(np.r_[up, neck, 5, 0, -0.1]) == 70
    assert utm_io.fracture_end(np.r_[up, neck, 70, 0, 0]) == 70
    assert utm_io.fracture_end(np.r_[up, neck]) == 70 and utm_io.fracture_end(up) == 50
    assert utm_io.fracture_end(np.array([np.nan])) == 1


def test_aes_names(tmp_path):
    assert [c.sample_name.split(" · ")[1] for c in load_any(aes_csv(tmp_path))[1]] == ["O", "Ni"]


def test_short_names():
    from datalab.plot import figures

    assert figures.short_names(["f · 1_1", "f · 1_2"]) == ["1_1", "1_2"]
    assert figures.short_names(["f · O1s", "g · O1s"]) == ["f · O1s", "g · O1s"]
    assert figures.short_names(["f · O1s"]) == ["f · O1s"]  # 하나면 무슨 시료인지 남김
    assert figures.short_names(["f", "f"]) == ["f", "f"]


def test_legend_outside_when_covering():
    """자동 범례: 곡선을 가리면 그래프 밖 오른쪽, 빈 곳이 있으면 안쪽 그대로, 위치를 정했으면 그대로."""
    from matplotlib.figure import Figure

    from datalab.plot import figures

    x = np.linspace(0, 10, 200)
    full = [(f"s{k}", x, 5 * np.sin(9 * x + k) + 5, {}) for k in range(14)]  # 빈 곳 없음, 축보다 긴 범례
    empty = [(f"s{k}", x, 0.01 * k + x * 0 + (x > 9.9) * 100, {}) for k in range(2)]
    long = [(f"아주 긴 파일 이름-261026-인장{k} · 열처리기검증_{k}", *it[1:]) for k, it in enumerate(full)]
    for items, opt, outside in ((full, {}, True), (long, {}, True), (empty, {}, False), (full, {"legend": "왼쪽 위"}, False)):
        ps = figures.draw_xy(Figure(figsize=(6, 4), layout="constrained"), items, "x", "y", logx=False)
        figures.apply_axes(ps[0], opt)
        figures.fit_legends(ps)
        ps[0].figure.draw_without_rendering()
        b = ps[0].get_legend().get_window_extent()
        assert (b.x0 >= ps[0].bbox.x1) == outside
        if outside:
            assert ps[0].bbox.width > 0.4 * ps[0].figure.bbox.width and ps[0].bbox.height > 0.6 * ps[0].figure.bbox.height
            assert b.x1 <= ps[0].figure.bbox.x1 + 1 and b.height <= ps[0].bbox.height + 1
    wide = [("이름이 꽤 긴 시료 260131 HA1 600000X0018", *it[1:]) for it in full[:2]]  # 넓고 두 줄: 안쪽 위에 자리를 만듦
    ps = figures.draw_xy(Figure(figsize=(6, 4), layout="constrained"), wide, "x", "y", logx=False)
    figures.apply_axes(ps[0], {})
    figures.fit_legends(ps)
    ps[0].figure.draw_without_rendering()
    assert ps[0].get_legend().get_window_extent().x1 <= ps[0].bbox.x1 and not figures._covers(ps[0], ps[0].get_legend())
