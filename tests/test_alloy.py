"""합금 조성 지표: 논문·손 계산 기준값, 조성식 읽기, 탭. 공개 조성만 쓴다."""

import math

import pytest

from datalab.analysis import alloy


def test_reference_values():
    r = alloy.indicators(dict.fromkeys(("Co", "Cr", "Fe", "Mn", "Ni"), 1))  # 논문에 잘 알려진 값
    assert r["dH"] == pytest.approx(-4.16) and r["dS"] == pytest.approx(8.314 * math.log(5))
    r = alloy.indicators({"Fe": 78, "Si": 9, "B": 13})
    assert r["dH"] == pytest.approx(-21.0288)  # 4·(−35·.78·.09 − 26·.78·.13 − 14·.09·.13)
    assert r["delta"] == pytest.approx(10.65, abs=0.01) and r["omega"] == pytest.approx(0.50, abs=0.01)


def test_every_pair_of_common_elements():
    need = "Fe Si B P C Cu Nb Cr Mo Co Ni Al Mn Zr Hf Ti V W Ta Sn Ga Ge Y Nd".split()
    assert alloy.indicators(dict.fromkeys(need, 1))["omega"] is None  # P·C 가 있으면 Ω 안 씀


def test_parse():
    at, wt, total = alloy.parse("Fe78 Si9 B13")
    assert at == pytest.approx({"Fe": 78, "Si": 9, "B": 13}) and total == 100
    assert wt["B"] == pytest.approx(100 * 13 * 10.81 / (78 * 55.845 + 9 * 28.085 + 13 * 10.81), abs=1e-3)
    at2, wt2, _ = alloy.parse("Fe-18Cr-8Ni")  # 잔부
    assert wt2 == pytest.approx({"Fe": 74, "Cr": 18, "Ni": 8}) and sum(at2.values()) == pytest.approx(100)
    back = alloy.parse("-".join(f"{v:.9f}{e}" for e, v in wt.items()))[0]  # at → wt → at
    assert back == pytest.approx(at)
    assert alloy.parse("CoCrFeMnNi")[0]["Co"] == pytest.approx(20)
    assert alloy.parse("Fe78Si9B12")[2] == 99  # 합계가 100 이 아님을 화면이 알릴 수 있게


@pytest.mark.parametrize("text, part", [
    ("Fe80Xx20", "Xx"), ("Xx-18Cr", "Xx"), ("fe80b20", "읽을 수 없습니다"), ("(Fe0.5Co0.5)80B20", "읽을 수 없습니다"),
    ("Fe--8Ni", "읽을 수 없습니다"), ("Fe-Cr-8Ni", "하나만"), ("Fe-60Cr-50Ni", "넘습니다"), ("Fe-8Fe", "두 번"), ("Fe0", "0입니다")])
def test_parse_errors(text, part):
    with pytest.raises(ValueError, match=part):
        alloy.parse(text)


def test_missing_pair_named():
    with pytest.raises(ValueError, match="Fe–O"):
        alloy.indicators({"Fe": 99, "O": 1})
    assert alloy.indicators({"Fe": 1}) == {"dH": 0, "dS": 0, "delta": 0, "omega": None}


def test_tab(qtbot):
    from PySide6.QtCore import Qt

    from datalab.gui.main_window import MainWindow

    w = MainWindow()
    qtbot.addWidget(w)
    t = w.alloy_tab
    w.main_tabs.setCurrentWidget(t)
    t.edit.setPlainText("Fe78Si9B13\n\nFe80P13C7\nFe80Xx20\nFe78Si9B12")
    cell = lambda r, c: t.table.item(r, c).text()
    assert t.table.rowCount() == 4  # 빈 줄은 건너뜀
    assert cell(0, 1) == "-21.03" and cell(0, 5) == ""
    assert cell(1, 4) == "참고 안 함"
    assert cell(2, 1) == "" and "Xx" in cell(2, 5)
    assert "99" in cell(3, 5)
    w.show()
    t.edit.setFocus()
    w.remove_selected = lambda: pytest.fail("글 칸의 Delete 가 시료를 지움")
    qtbot.keyClick(t.edit, Qt.Key.Key_Delete)
    assert t.edit.toPlainText().startswith("e78")


def test_color_map():
    base = alloy.parse("Fe73.5Si13.5B9Nb3Cu1")[0]
    at = alloy.on_map(base, "Si", "B", "Fe", 10, 12)
    assert at == pytest.approx({"Fe": 74, "Si": 10, "B": 12, "Nb": 3, "Cu": 1})  # Nb·Cu 는 고정
    z = alloy.color_map(base, "Si", "B", "Fe", [10, 13.5, 90], [9, 12], "dH")
    assert z[1][0] == pytest.approx(alloy.indicators(at)["dH"])  # [세로][가로]
    assert z[0][1] == pytest.approx(alloy.indicators(base)["dH"])
    assert math.isnan(z[0][2])  # 합계가 100 을 넘음
    assert alloy.on_map({"Fe": 78, "Si": 9, "B": 13}, "Si", "B", "Fe", 40, 60)["Fe"] == 0  # 딱 100 은 됨


def test_map_panel(qtbot):
    from datalab.gui.alloy_tab import AlloyTab

    t = AlloyTab(None)
    qtbot.addWidget(t)
    m = t.map
    names = lambda: [c.currentText() for c in m.axes]
    omega = lambda: m.key.model().item(3).isEnabled()
    assert names() == ["B", "Si", "Fe"] and [s.value() for s in m.spins] == [3, 23, 0, 19]
    m.draw()
    ax = m.canvas.figure.axes[0]
    assert ax.get_xlabel() == "B (at.%)" and "Fe78 Si9 B13 → ΔHmix -21.03" == ax.format_coord(13, 9)
    assert ax.format_coord(60, 60) == ""
    px, py = ax.transData.transform((13, 9))
    from matplotlib.backend_bases import MouseEvent
    m.canvas.callbacks.process("motion_notify_event", MouseEvent("motion_notify_event", m.canvas, px, py))
    assert "ΔHmix -21.0" in m.where.text()
    m.axes[0].setCurrentText("Si")  # 세로에서 쓰던 원소 → 맞바꿈
    assert names() == ["Si", "B", "Fe"] and [s.value() for s in m.spins] == [0, 19, 3, 23]
    m.key.setCurrentIndex(3)
    m.base.setCurrentIndex(2)  # P·C 가 든 조성은 Ω 못 고름
    assert not omega() and m.key.currentIndex() == 0
    m.base.setCurrentIndex(1)
    assert omega()
    m.draw()
    assert "고정" in m.canvas.figure.axes[0].get_title()
    m.spins[0].setValue(50)
    m.draw()
    assert "최소" in m.hint.text()
    for s, v in zip(m.spins, (60, 70, 60, 70)):
        s.setValue(v)
    m.draw()
    assert "100" in m.hint.text() and not m.canvas.figure.axes
    t.edit.setPlainText("CoCrFeMnNi\nFe80B20")  # 원소 2개는 지도를 못 그림
    assert m.base.count() == 1 and set(names()) <= {"Co", "Cr", "Fe", "Mn", "Ni"}
    m.key.setCurrentIndex(3)
    m.draw()
    t.edit.setPlainText("")
    m.draw()
    assert "3개 이상" in m.hint.text()


@pytest.mark.parametrize("name, heated", [
    ("X1 #1 thermal treat", True), ("M250101B after therma treat", True), ("X1RM22H500", True), ("HT-500", True),
    ("X1-500-1h-", True), ("X1 60min 500degree", True), ("A1_열처리", True), ("A1-heat", True),
    ("HA before thermal treat", False), ("X1 heat treatment before", False), ("A1-15under", False),
    ("HA21 #1 Step 1 Hysteresis Measurement", False), ("X1RM22", False)])
def test_heat_treated(name, heated):
    from datalab.analysis.link import heat_treated

    assert heat_treated(name) is heated


def test_measured_points(qtbot, tmp_path):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QLabel

    from datalab.db import Store
    from datalab.gui.alloy_tab import AlloyTab

    store = Store(tmp_path)
    for i, (name, comp, ms, verdict) in enumerate((
            ("a", "Fe78Si9B13", 150, "비정질"), ("b", "Fe78Si9B13", 170, "결정상 검출"), ("c", "Fe80Si9B11", 180, "비정질"),
            ("d heat treat", "Fe78Si9B13", 999, "결정상 검출"), ("e", "Fe73.5Si13.5B9Nb3Cu1", 130, "비정질"),
            ("f", "", 1, "비정질"), ("g", "Fe50Si25B25", 90, "비정질"), ("h", "??", 5, "비정질"),
            ("i", "Fe76Si9B15", 7, "비정질"))):
        for kind, res in (("VSM", {"Ms": (float(ms), "emu/g"), "H_max": (125.0 if name == "i" else 15000.0, "Oe")}), ("XRD", {"판정": (verdict, "")})):
            f = tmp_path / f"{kind}{i}.csv"
            f.write_text(f"{kind}{i}")
            store.add_measurement(f, kind, name, res, "1")
        store.con.execute("UPDATE samples SET composition = ? WHERE name = ?", (comp, name))
    store.con.commit()
    store.close()
    t = AlloyTab(SimpleNamespace(db_root=tmp_path, status=QLabel()))
    qtbot.addWidget(t)
    m = t.map
    m.real.setCurrentText("VSM Ms")
    m.draw()
    ax = m.canvas.figure.axes[0]
    labels = lambda: sorted(a.get_text() for a in m.canvas.figure.axes[0].texts if "(" in a.get_text() or "/" in a.get_text())
    assert labels() == ["160 (2)", "180 (1)"]  # 열처리·빈 조성·다른 원소계는 빠짐
    assert "150~170" in ax.format_coord(13, 9) and "ΔHmix" in ax.format_coord(13, 9)
    assert "VSM" not in ax.format_coord(20, 2)
    for s in ("측정 1개는 뺐습니다", "범위 밖에 1곳", "놓을 수 없는 측정 1개", "읽을 수 없는 측정 1개", "포화되지 않은 측정 1개"):
        assert s in m.hint.text()
    m.real.setCurrentText("XRD 판정")
    m.draw()
    assert labels() == ["비정질 1/1", "비정질 1/1", "비정질 1/2"]
    m.real.setCurrentText("STA Tx1")
    m.draw()
    assert "없습니다" in m.hint.text() and not labels()
    t.add_from_db()
    t.add_from_db()  # 두 번 눌러도 겹치지 않음
    assert t.edit.toPlainText().splitlines().count("Fe78Si9B13") == 1 and "Fe50Si25B25" in t.edit.toPlainText()
