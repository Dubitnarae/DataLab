"""그래프 탭 PSA(library.json 기록)·LCR(LCR Logger 복소 투자율 CSV)."""

import json

import numpy as np
import pytest

from datalab.io import load_any
from datalab.io import lcr as lcr_io
from datalab.io import psa as psa_io


def mu_csv(tmp_path, name="코어A", mu=1000.0):
    f = np.logspace(3, 6, 20)
    mu2 = 50 * np.exp(-((np.log10(f) - 5) ** 2) / 0.1)
    lines = ["측정 일시,2026-12-09 10:00:00", f"시료명,{name}", "턴 수 N,10", "경고,없음", "",
             "f [Hz],Z [Ω],θ [°],Rs [Ω],Ls [H],μ′,μ″,tanδ,Vmoni [V],Imoni [A],레벨 경고"]
    lines += [f"{x:g},1,80,0.1,0.001,{mu - k:g},{y:g},0.01,1,0.01," for k, (x, y) in enumerate(zip(f, mu2))]
    p = tmp_path / f"MU_{name}_N10턴_2026-12-09_10-00-00.csv"
    p.write_text("\n".join(lines), encoding="utf-8-sig")
    return p


def library(tmp_path):
    x = list(np.logspace(0, 3, 30))
    q = list(np.linspace(0, 100, 30))
    rows = [{"key": "a:1", "sha": "a", "name": "1.mea · 기록 1/2", "sample": "AC0802", "measTime": 1732669853000,
             "D10": 5.0, "D50": 31.6, "D90": 200.0, "sop": "Inconel718", "dist": {"x": x, "Q": q}},
            {"key": "b:1", "sample": "빈 기록", "dist": {"x": [], "Q": []}}]
    p = tmp_path / "library.json"
    p.write_text(json.dumps(rows), encoding="utf-8")
    return p


def test_read_lcr(tmp_path):
    p = mu_csv(tmp_path)
    assert lcr_io.is_lcr(p)
    kind, d = load_any(p)
    assert kind == "LCR" and d.sample_name == "코어A" and d.freq.size == 20
    s = lcr_io.summary(d)
    assert s["μ′ 첫 점"] == 1000 and s["첫 점 주파수 (Hz)"] == 1000
    assert s["μ″ 최대 주파수 (Hz)"] == pytest.approx(1e5, rel=0.3)
    other = tmp_path / "x.csv"
    other.write_text("a,b\n1,2\n", encoding="utf-8")
    assert not lcr_io.is_lcr(other)


def test_psa_record(tmp_path):
    from datalab.analysis import link

    recs = link.load_psa(library(tmp_path))
    assert len(recs) == 1  # 분포 없는 기록은 뺌
    d = psa_io.from_record(recs[0])
    assert d.sample_name == "AC0802" and d.centers.size == d.freq.size == 29
    assert d.freq.sum() == pytest.approx(100)
    s = psa_io.summary(d)
    assert s["D50 (µm)"] == 31.6 and s["SOP"] == "Inconel718"


def test_gui_psa_lcr(qtbot, tmp_path):
    from datalab.gui.main_window import MainWindow

    w = MainWindow()
    qtbot.addWidget(w)
    w.db_root = tmp_path / "db"
    w.open_paths([str(mu_csv(tmp_path, "A")), str(mu_csv(tmp_path, "B", 800))])
    assert w.mode.currentText() == "LCR" and len(w.checked()) == 2
    w.lcr_y.setCurrentText("μ″")
    w.redraw()
    assert w.fig.axes[0].get_xscale() == "log"
    keys = [w.table.verticalHeaderItem(i).text() for i in range(w.table.rowCount())]
    assert "μ′ 첫 점" in keys
    assert w.save_to_db() == (2, 0)

    w.add_psa(psa_io.from_record(json.loads(library(tmp_path).read_text(encoding="utf-8"))[0]))
    assert w.mode.currentText() == "PSA" and w.items[-1]["kind"] == "PSA"
    w.redraw()
    ax = w.fig.axes[0]
    assert ax.get_xscale() == "log" and ax.get_lines()[0].get_ydata().sum() == pytest.approx(100)
    w.psa_y.setCurrentText("누적 (%)")
    w.redraw()
    assert w.fig.axes[0].get_lines()[0].get_ydata()[-1] == pytest.approx(100)
    assert w.save_to_db() == (0, 0)  # PSA 는 DB 에 넣지 않음(PSA 뷰어 목록이 DB)


def test_psa_pick_dialog(qtbot, tmp_path):
    from PySide6.QtCore import Qt

    from datalab.gui.psa_pick import PsaPick

    dlg = PsaPick(None, library(tmp_path))
    qtbot.addWidget(dlg)
    assert dlg.list.count() == 1 and "AC0802" in dlg.list.item(0).text()
    dlg.search.setText("없는말")
    assert dlg.list.item(0).isHidden()
    dlg.list.item(0).setCheckState(Qt.CheckState.Checked)
    assert [r["key"] for r in dlg.checked()] == ["a:1"]
    dlg.load(tmp_path / "없음.json")
    assert "못 읽었습니다" in dlg.info.text()
