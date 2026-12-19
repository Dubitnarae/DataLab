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
