"""STA(DSC·TG): NETZSCH CSV 읽기, Proteus 방식 피크 면적·개시, 그래프 탭 STA 모드."""

import json
from pathlib import Path

import numpy as np
import pytest

from datalab.analysis import sta as sta_an
from datalab.io import load_any
from datalab.io.sta import read_sta

REAL = Path(__file__).parent.parent / "samples" / "sta"


def netzsch(tmp_path, name="s1", dsc_unit="(mW/mg)", mass_col="Mass/%", exo="+1", mass_mg=10.0):
    """합성 NETZSCH CSV: 20 K/min, 300~700 °C, 520 °C 가우스 발열 피크(면적 50 J/g) + 기울어진 바탕, 무게 2 % 감소."""
    T = np.arange(300, 700, 0.2)
    t = (T - 300) / 20  # min
    sig = 8.0  # °C
    peak = 50 / (sig / 20 * 60 * np.sqrt(2 * np.pi)) * np.exp(-0.5 * ((T - 520) / sig) ** 2)  # ∫ dt[s] = 50
    dsc = (0.5 + 0.001 * (T - 300) + peak) * (1 if exo == "+1" else -1)
    if dsc_unit == "mW":
        dsc = dsc * mass_mg
    mass = 100 - 2 * (T - 300) / 400
    if mass_col.endswith("mg"):
        mass = (mass - 100) / 100 * mass_mg
    head = (f"#EXPORTTYPE:,DATA ALL\n#FORMAT:,NETZSCH5\n#DECIMAL:,POINT\n#SEPARATOR:,COMMA\n#MTYPE:,DSC\n"
            f"#INSTRUMENT:,NETZSCH STA 449F5\n#SAMPLE:,{name}\n#SAMPLE MASS /mg:,{mass_mg}\n#EXO:,{exo}\n"
            f"#RANGE:,300°C/20.0(K/min)/700°C\n\n##Temp./°C,Time/min,DSC/{dsc_unit},{mass_col},Sensit./(uV/mW)\n")
    p = tmp_path / f"ExpDat_{name}.csv"
    p.write_bytes((head + "\n".join(f"{a:.4f},{b:.5f},{c:.6e},{d:.5f},1.0" for a, b, c, d in zip(T, t, dsc, mass)))
                  .encode("cp949"))
    return p


def test_read_and_detect(tmp_path):
    p = netzsch(tmp_path)
    kind, d = load_any(p)  # XRD 숫자 열로 잘못 읽히면 안 됨
    assert kind == "STA" and d.sample_id == "s1" and d.sample_mass_mg == 10.0 and d.meta["RATE_K_MIN"] == "20.0"
    assert d.temp[0] == 300 and d.mass[0] == pytest.approx(100)


@pytest.mark.parametrize("unit,col", [("mW", "Mass/%"), ("(mW/mg)", "Mass loss/mg")])
def test_units_normalized(tmp_path, unit, col):
    a, b = read_sta(netzsch(tmp_path, "a")), read_sta(netzsch(tmp_path, "b", unit, col))
    assert np.allclose(a.dsc, b.dsc, rtol=1e-5) and np.allclose(a.mass, b.mass, atol=1e-4)


@pytest.mark.parametrize("exo", ["+1", "-1"])
def test_peak_area_onset(tmp_path, exo):
    d = read_sta(netzsch(tmp_path, exo=exo))
    r = sta_an.dsc_peak(d.temp, d.time_min, d.dsc, 470, 570, d.exo)
    assert r["피크 (°C)"] == pytest.approx(520, abs=0.3)
    assert r["면적 (J/g)"] == pytest.approx(50, rel=0.01) and r["종류"] == "발열"  # EXO -1 이면 곡선은 아래로지만 발열
    assert r["개시 (°C)"] == pytest.approx(520 - 2 * 8, abs=1.5)  # 가우스 변곡점(중심 − σ) 접선이 바닥과 만나는 곳 = 중심 − 2σ


def test_ranges_and_mass():
    assert sta_an.parse_ranges("400-463, 522~567 ,x") == [(400, 463), (522, 567)]
    assert sta_an.format_ranges([(400, 463.5)]) == "400-463.5"
    T = np.linspace(0, 100, 101)
    assert sta_an.mass_change(T, 100 - T / 10)["무게 변화 (%)"] == pytest.approx(-9.6)  # 끝 5점 평균
    with pytest.raises(ValueError):
        sta_an.dsc_peak(T, T, T, 200, 300)


@pytest.mark.skipif(not (REAL / "ref.json").exists(), reason="실측 STA 파일 없음(samples/sta, 커밋 안 함)")
def test_real_vs_proteus():
    """실측 CSV 를 Proteus 보고서(PDF)와 같은 구간(그림에서 읽은 값)으로 재서 비교."""
    for ref in json.loads((REAL / "ref.json").read_text(encoding="utf-8")):
        d = read_sta(REAL / ref["file"])
        for lo, hi, peak, onset, area in ref["peaks"]:
            r = sta_an.dsc_peak(d.temp, d.time_min, d.dsc, lo, hi, d.exo)
            assert r["피크 (°C)"] == pytest.approx(peak, abs=0.5), ref["file"]
            assert r["개시 (°C)"] == pytest.approx(onset, abs=2), ref["file"]
            assert r["면적 (J/g)"] == pytest.approx(area, rel=0.03), ref["file"]


def test_gui_sta(qtbot, tmp_path):
    from datalab.gui.main_window import MainWindow

    w = MainWindow()
    qtbot.addWidget(w)
    w.db_root = tmp_path / "db"
    w.open_paths([str(netzsch(tmp_path, "a")), str(netzsch(tmp_path, "b", exo="-1"))])
    assert w.mode.currentText() == "STA" and w.list.count() == 2
    f, rows = w._opt_form, w._mode_rows  # 옵션 탭은 STA 옵션만
    assert f.isRowVisible(rows["STA"][0]) and not f.isRowVisible(rows["VSM"][0]) and not f.isRowVisible(rows["XRD"][0])
    w.sta_ranges.setText("470-570")
    w._set_ranges(w.checked())
    keys = [w.table.verticalHeaderItem(i).text() for i in range(w.table.rowCount())]
    vals = {k: (w.table.item(i, 0).text(), w.table.item(i, 1).text()) for i, k in enumerate(keys)}
    assert float(vals["피크1 면적 (J/g)"][0]) == pytest.approx(50, rel=0.01)
    assert float(vals["피크1 면적 (J/g)"][1]) == pytest.approx(50, rel=0.01)
    assert float(vals["무게 변화 (%)"][0]) == pytest.approx(-2, abs=0.05)
    for mode in ("DSC", "TG", "DTG", "DSC + TG"):
        w.sta_y.setCurrentText(mode)
        assert w.fig.axes
    w.list.setCurrentRow(0)
    assert w.sta_ranges.text() == "470-570"
    assert w.save_to_db() == (2, 0)
    w.sheet_tab.refresh()  # 다른 탭도 STA 시료를 고를 수 있음
    assert w.sheet_tab.target.count() == 2


def test_peak_labels_staggered():
    """가까운 피크 온도 글은 겹치지 않게 위로 엇갈림."""
    from matplotlib.figure import Figure

    from datalab.plot import figures

    x = np.linspace(300, 700, 2001)
    y = np.exp(-((x - 537) / 3) ** 2) + np.exp(-((x - 545) / 3) ** 2) + np.exp(-((x - 650) / 3) ** 2)
    fig = Figure()
    ax = figures.draw_sta(fig, [("a", x, y, {})], "DSC", peaks=[[(530, 541, 537), (541, 552, 545), (640, 660, 650)]])[0]
    offs = sorted(t.xyann[1] for t in ax.texts if t.get_text().endswith("°C"))
    assert offs == [4, 4, 15]


def _curve():
    """휘어진 바탕 + 시작 과도 + 발열 피크 2개(420·600 °C) + 흡열 1개(680 °C), 잡음."""
    rng = np.random.default_rng(1)
    T = np.arange(200, 800, 0.25)
    g = lambda c, s, a: a * np.exp(-0.5 * ((T - c) / s) ** 2)  # noqa: E731
    y = (0.5 + 4e-6 * (T - 200) ** 2 + 0.8 * (1 - np.exp(-(T - 200) / 15)) + g(420, 6, 0.6) + g(600, 10, 1.0)
         - g(680, 5, 0.5) + rng.normal(0, 0.002, T.size))
    return T, y


def test_auto_ranges_synthetic():
    T, y = _curve()
    exo = sta_an.auto_ranges(T, y, 1)
    assert len(exo) == 2
    for (lo, hi), c in zip(exo, (420, 600)):
        assert lo < c - 10 and hi > c + 10
        assert sta_an.dsc_peak(T, (T - 200) / 20, y, lo, hi)["피크 (°C)"] == pytest.approx(c, abs=1)
    endo = sta_an.auto_ranges(T, y, 1, endo=True)
    assert len(endo) == 1 and endo[0][0] < 670 < 690 < endo[0][1]
    assert sta_an.auto_ranges(T, -y, -1) == exo  # EXO -1 파일(발열이 아래)도 같은 구간
    assert sta_an.auto_ranges(T[:100], y[:100]) == []  # 너무 짧으면 안 찾음


@pytest.mark.skipif(not (REAL / "ref_auto.json").exists(), reason="실측 STA 파일 없음(samples/sta, 커밋 안 함)")
def test_auto_ranges_vs_proteus():
    """실측 파일: Proteus 보고서 피크(온도 ±4 °C)를 88 % 넘게 찾고, 헛잡는 것은 파일당 평균 0.8개 이하,
    찾은 피크의 면적은 보고서와 중앙 10 % 안(구간 끝은 분석자마다 다름)."""
    refs = json.loads((REAL / "ref_auto.json").read_text(encoding="utf-8"))
    hit = total = extra = 0
    errs = []
    for ref in refs:
        d = read_sta(REAL / ref["file"])
        got = [sta_an.dsc_peak(d.temp, d.time_min, d.dsc, lo, hi, d.exo)
               for lo, hi in sta_an.auto_ranges(d.temp, d.dsc, d.exo)]
        for w, a in zip(ref["peaks"], ref["areas"]):
            m = [g for g in got if abs(w - g["피크 (°C)"]) <= 4]
            if m:
                hit += 1
                errs.append(abs(m[0]["면적 (J/g)"] - a) / abs(a))
        total += len(ref["peaks"])
        extra += sum(not any(abs(w - g["피크 (°C)"]) <= 4 for w in ref["peaks"]) for g in got)
    assert hit / total > 0.88 and extra / len(refs) <= 0.8, (hit, total, extra)
    assert np.median(errs) < 0.10, np.median(errs)


def test_gui_auto_ranges(qtbot, tmp_path):
    from datalab.gui.main_window import MainWindow

    w = MainWindow()
    qtbot.addWidget(w)
    w.open_paths([str(netzsch(tmp_path, "a"))])
    assert w.auto_ranges(w.checked()) == 1
    lo, hi = w.items[0]["sta_ranges"][0]
    assert lo < 510 and hi > 530
    w.list.setCurrentRow(0)
    assert w.sta_ranges.text() == sta_an.format_ranges(w.items[0]["sta_ranges"])
    keys = [w.table.verticalHeaderItem(i).text() for i in range(w.table.rowCount())]
    assert float(w.table.item(keys.index("피크1 면적 (J/g)"), 0).text()) == pytest.approx(50, rel=0.05)  # 자동 구간(반폭 2.5배) 끝의 꼬리만큼 조금 작음


def test_crystallization_and_fraction():
    pk = [{"피크 (°C)": 600, "개시 (°C)": 580, "면적 (J/g)": 30, "종류": "발열"},
          {"피크 (°C)": 420, "개시 (°C)": 410, "면적 (J/g)": 50, "종류": "발열"},
          {"피크 (°C)": 700, "개시 (°C)": 690, "면적 (J/g)": -20, "종류": "흡열"}, {"오류": "x"}]
    c = sta_an.crystallization(pk)
    assert (c["Tx1 (°C)"], c["Tp2 (°C)"], c["ΔTx = Tx2 − Tx1 (°C)"], c["결정화 ΣΔH (J/g)"]) == (410, 600, 170, 80)
    assert sta_an.crystallization([]) == {} and "Tx2 (°C)" not in sta_an.crystallization(pk[:1])
    assert sta_an.amorphous_fraction(40, 80) == 50 and sta_an.amorphous_fraction(40, 0) is None


def test_gui_reference_offset_lot(qtbot, tmp_path):
    from datalab.gui.main_window import MainWindow

    w = MainWindow()
    qtbot.addWidget(w)
    w.db_root = tmp_path / "db"
    full, half = netzsch(tmp_path, "M1 260304A ref"), netzsch(tmp_path, "half")
    w.open_paths([str(full), str(half)])
    w.items[1]["data"].dsc = w.items[1]["data"].dsc * 0.5 + 0.25  # 결정화 열이 절반인 시료(바탕 높이도 맞춤)
    w.sta_ranges.setText("470-570")
    w._set_ranges(w.checked())
    w.sta_ref.setCurrentText("M1 260304A ref")
    keys = [w.table.verticalHeaderItem(i).text() for i in range(w.table.rowCount())]
    col = lambda k, c: w.table.item(keys.index(k), c).text()  # noqa: E731
    assert float(col("비정질 분율 (%)", 0)) == pytest.approx(100) and float(col("비정질 분율 (%)", 1)) == pytest.approx(50, abs=1)
    assert col("로트", 0) == "M1-260304A" and col("Tx1 (°C)", 0)
    y0 = w.fig.axes[0].lines[0].get_ydata().copy()
    w.sta_wf.setValue(2)
    assert np.allclose(w.fig.axes[0].lines[0].get_ydata(), y0)  # 첫 시료는 그대로, 둘째부터 위로
    assert w.save_to_db() == (2, 0)
    from datalab import db
    store = db.Store(w.db_root)
    assert {s["name"]: s["lot"] for s in store.samples()}["M1 260304A ref"] == "M1-260304A"
    store.close()


def test_sta_auto_run(tmp_path, monkeypatch):
    """작업 스케줄러용: 새 STA CSV 만 자동 찾기로 재서 저장, SEM 내보내기 옆 STA_결과.csv 로 내보냄."""
    import csv

    from datalab import sta_auto

    monkeypatch.setenv("APPDATA", str(tmp_path))
    folder = tmp_path / "STA" / "eml-260304-sta"
    folder.mkdir(parents=True)
    netzsch(folder, "M1 260304A")
    (folder / "다른.csv").write_text("a,b\n1,2\n")  # STA 가 아닌 CSV 는 건너뜀
    (folder / "M1 260304A.ngb-ds5").write_bytes(b"PK")  # CSV(ExpDat_M1 260304A.csv)가 있는 원본
    (folder / "HX 9.ngb-ds5").write_bytes(b"PK")  # CSV 로 내보내지 않은 원본 → 기록에 알림
    out =tmp_path / "AI" / "SEM_결과.csv"
    out.parent.mkdir()
    (tmp_path / "datalab").mkdir(exist_ok=True)
    (tmp_path / "datalab" / "sem_export.txt").write_text(str(out), encoding="utf-8")
    data = tmp_path / "data"
    assert sta_auto.auto_run(folder.parent, data) == 0
    rows = list(csv.DictReader((out.parent / "STA_결과.csv").open(encoding="utf-8-sig")))
    assert len(rows) == 1 and rows[0]["시료"] == "M1 260304A (eml-260304-sta)"
    r = rows[0]
    assert float(r["피크1 온도 (°C)"]) == pytest.approx(520, abs=1) and float(r["Tx1 (°C)"]) < 520
    assert r["로트"] == "M1-260304A" and r["피크 구간"] == "자동 찾기(발열)" and r["원본 경로"].endswith(".csv")
    log = (data / "STA_자동처리.log").read_text(encoding="utf-8")
    assert "CSV 없는 원본 1 · 확인 필요 0" in log and "HX 9.ngb-ds5" in log and "M1 260304A.ngb-ds5" not in log
    assert sta_auto.auto_run(folder.parent, data) == 0
    assert "이미 있음 1" in (data / "STA_자동처리.log").read_text(encoding="utf-8").splitlines()[-2]


def test_no_csv_exact_names(tmp_path):
    """CSV 없는 원본: 이름이 정확히 같아야 '있음'(짧은 이름이 다른 CSV 속 글자로, 빈칸 다른 이름이 맞으면 안 됨)."""
    from datalab import sta_auto

    for n in ["ExpDat_1-1-2.csv", "ExpDat_3-2.csv", "ExpDat_H7-1-2.csv", "X2-1.csv", "ExpDat_HA.csv"]:
        (tmp_path / n).write_text("")
    for n in ["1-1", "3", "6", "H7-1", "H 7-1", "X2-1", "HA", "1"]:
        (tmp_path / f"{n}.ngb-ds5").write_bytes(b"PK")
    assert sorted(f.stem for f in sta_auto.no_csv(tmp_path)) == ["1", "6", "H 7-1"]


def test_kissinger():
    from scipy.optimize import brentq

    ea, c = 300e3, 30.0  # J/mol, 절편
    rates = [5, 10, 20, 40]
    tp = [brentq(lambda T: np.log(b / T**2) + ea / (sta_an.R_GAS * T) - c, 400, 2000) - 273.15 for b in rates]
    r = sta_an.kissinger(rates, tp)
    assert r["Ea (kJ/mol)"] == pytest.approx(300, rel=1e-6) and r["R²"] == pytest.approx(1) and r["n"] == 4
    with pytest.raises(ValueError):
        sta_an.kissinger([10, 10, 20], [500, 501, 510])  # 승온 속도 종류가 3개 미만


def test_gui_kissinger(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox

    from datalab.gui.main_window import MainWindow

    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: shown.append(a[2]))
    w = MainWindow()
    qtbot.addWidget(w)
    w.open_paths([str(netzsch(tmp_path, n)) for n in ("a", "b", "c")])
    for it, rate, shift in zip(w.items, ("5.0", "10.0", "20.0"), (0, 8, 16)):
        it["data"].meta["RATE_K_MIN"] = rate
        it["data"].temp = it["data"].temp + shift  # 빠를수록 피크가 높은 온도로
    assert w.kissinger() is None and "3개 이상" in shown[-1]  # 피크 구간이 아직 없음
    w.auto_ranges(w.checked())
    r = w.kissinger()
    assert r["n"] == 3 and "Ea =" in shown[-1]
    assert QApplication.clipboard().text().splitlines()[0].startswith("시료\t승온 속도")
