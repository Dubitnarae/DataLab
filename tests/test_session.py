"""작업 저장·이어 하기: 저장하고 새 창에서 열면 같은 그래프·결과 표가 나오는지, 원본이 없거나 바뀌었을 때."""

import json

import numpy as np
import pytest
from PySide6.QtWidgets import QMessageBox

from datalab.gui.main_window import MainWindow


@pytest.fixture
def win(qtbot, monkeypatch):
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: said.append(a[-1]))

    def make():
        w = MainWindow()
        qtbot.addWidget(w)
        w.said = said
        return w
    return make


def loop(p, ms):
    h = np.concatenate([np.linspace(1e4, -1e4, 101), np.linspace(-1e4, 1e4, 101)])
    s = np.r_[np.full(101, 50.0), np.full(101, -50.0)]
    p.write_text("\n".join(f"{a:.6g} {ms * np.tanh((a + c) / 800):.8g}" for a, c in zip(h, s)), encoding="utf-8")
    return str(p)


def xps_xlsx(p):
    import openpyxl

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for reg, c in (("Fe2p", 710), ("O1s", 531)):
        ws = wb.create_sheet(f"{reg} Scan")
        ws.append(["Binding Energy (E)"])
        for be in range(c + 5, c - 6, -1):
            ws.append([be, None, 1000 - abs(be - c)])
    wb.save(p)
    return str(p)


def drawn(w):
    """화면에 그린 선 전부와 결과 표."""
    lines = [(ln.get_label(), ln.get_color(), ln.get_linewidth(), np.asarray(ln.get_xydata(), float))
             for ax in w.fig.axes for ln in ax.get_lines()]
    t = w.table
    return lines, [(ax.get_xlim(), ax.get_ylim(), ax.get_xlabel()) for ax in w.fig.axes], \
        [[t.item(r, c).text() for c in range(t.columnCount())] for r in range(t.rowCount())]


def same(a, b):
    assert a[1:] == b[1:] and len(a[0]) == len(b[0])
    for p, q in zip(a[0], b[0]):
        assert p[:3] == q[:3]
        np.testing.assert_array_equal(p[3], q[3])


def test_vsm_round_trip(win, tmp_path):
    w = win()
    w.open_paths([loop(tmp_path / f"{n}.txt", ms) for n, ms in (("a", 100), ("b", 60), ("c", 30))])
    a, b, c = w.items
    a["name"], c["checked"] = "이름 바꿈", False
    a["style"] = {"color": "#123456", "lw": 2.5, "marker": "o"}
    a["proc"] = {"xmin": -8000.0, "drop": [3, 4], "ref": b, "common_only": True, "smooth": "aav", "smooth_n": 5,
                 "smooth_order": 2, "smooth_view_only": False}
    w.sheet_tab.refresh()
    w.sheet_tab.target.setCurrentIndex(1)
    w.sheet_tab.formula.setText("y * 2")
    w.sheet_tab.make_sample()
    w.offset.setValue(12.5)
    w.bg.setChecked(True)
    w.ax_w["x"]["max"].setText("7654.3219")
    w.add_note("메모", 100, 5)
    w._fill_list()
    f = str(tmp_path / "작업.dlab")
    assert w.save_session(f) and not list(tmp_path.glob("*.tmp"))
    v = win()
    v.open_paths([f])  # 끌어다 놓기와 같은 길
    assert not v.said and [i["name"] for i in v.items] == ["이름 바꿈", "b", "c", "b [y * 2]"]
    assert len(v.checked()) == 3 and v.items[0]["proc"]["ref"] is v.items[1]
    same(drawn(w), drawn(v))
    assert v.save_session(str(tmp_path / "2.dlab"))  # 다시 저장해도 같은 내용
    assert (tmp_path / "2.dlab").read_text("utf-8") == (tmp_path / "작업.dlab").read_text("utf-8")


def test_xps_xrd_psa(win, tmp_path):
    """파일 하나에 곡선 여럿(일부만 남김), XRD 처리 뒤 해석, PSA 기록."""
    from datalab.io import psa

    w = win()
    tt = np.arange(20, 80, 0.05)
    xy = tmp_path / "x.xy"
    xy.write_text("\n".join(f"{t:.3f} {200 + 3000 * np.exp(-((t - 44.6) / 0.3) ** 2):.2f}" for t in tt), encoding="utf-8")
    w.open_paths([str(xy)])
    w.items[0]["proc"] = {"xmin": 30.0, "xmax": 60.0}
    w.analyze_processed(w.items[0])
    w.add_psa(psa.from_record({"key": "k", "sample": "P", "D50": 5.0, "dist": {"x": [1, 2, 4, 8], "Q": [0, 20, 70, 100]}}))
    w.open_paths([xps_xlsx(tmp_path / "S_narrow.xlsx")])
    del w.items[2]  # Fe2p 를 지우고 O1s 만
    w._fill_list()
    f = str(tmp_path / "s.dlab")
    w.save_session(f)
    v = win()
    v.open_session(f)
    assert not v.said and v.mode.currentText() == "XPS" and [i["kind"] for i in v.items] == ["XRD", "PSA", "XPS"]
    assert v.items[2]["name"].endswith("O1s")
    for m in ("XPS", "XRD", "PSA"):
        w.mode.setCurrentText(m)
        v.mode.setCurrentText(m)
        same(drawn(w), drawn(v))


def test_missing_changed_and_bad(win, tmp_path):
    w = win()
    w.open_paths([loop(tmp_path / f"{n}.txt", ms) for n, ms in (("a", 100), ("b", 60))])
    w.items[0]["proc"] = {"ref": w.items[1]}
    f = tmp_path / "s.dlab"
    w.save_session(str(f))
    loop(tmp_path / "a.txt", 90)
    (tmp_path / "b.txt").unlink()
    v = win()
    assert v.open_session(str(f)) and [i["name"] for i in v.items] == ["a"]
    assert "못 엶 — b" in v.said[-1] and "원본 값이 바뀜 — a" in v.said[-1] and "기준 빼기가 빠짐" in v.said[-1]
    bad = tmp_path / "bad.dlab"
    for text in ("{", json.dumps({"datalab_session": 2}), "[]"):  # 못 여는 작업 파일이면 지금 목록 그대로
        bad.write_text(text, encoding="utf-8")
        assert not v.open_session(str(bad)) and len(v.items) == 1
