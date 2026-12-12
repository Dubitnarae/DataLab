"""시료 묶기(로트 한 번에 지정·묶음 후보·로트 비교표)와 XPS·ICP·인장 DB 저장."""

import openpyxl
import pytest
from PySide6.QtCore import Qt

from datalab import db
from datalab.gui.db_dialog import DbDialog
from datalab.gui.main_window import MainWindow


@pytest.fixture
def store(tmp_path):
    s = db.Store(tmp_path / "db")
    rows = [("VSM", "X1-500 (0101)", {"Hc": (2.0, "Oe")}), ("VSM", "X1-500 (0102)", {"Hc": (4.0, "Oe")}),
            ("XRD", "x1-500 (eml-1)", {"판정": ("비정질", "")}), ("VSM", "#1 (a)", {"Hc": (9.0, "Oe")}),
            ("XRD", "#1 (b)", {"판정": ("결정", "")}), ("VSM", "혼자99 (c)", {"Hc": (7.0, "Oe")})]
    for n, (k, name, res) in enumerate(rows):
        p = tmp_path / f"{n}.csv"
        p.write_text(str(n), encoding="utf-8")
        s.add_measurement(p, k, name, res, "v1")
    yield s
    s.close()


def test_candidates_and_lot_table(store):
    (g,) = store.lot_candidates()  # 「#1」(우연히 같은 짧은 이름)과 종류 하나뿐인 시료는 안 나옴
    assert g["name"].lower() == "x1-500" and sorted(g["kinds"]) == ["VSM", "XRD"] and len(g["ids"]) == 3
    ids = [x["id"] for x in store.samples()]
    assert store.compare_lots(ids)[1] == []
    store.set_lot(g["ids"], " X1 ")
    assert store.lot_candidates() == []
    heads, (row,) = store.compare_lots(ids)
    d = dict(zip(heads, row))
    assert (d["로트"], d["시료 수"], d["VSM 측정 수"], d["XRD 측정 수"]) == ("X1", 3, 2, 1)
    assert d["VSM Hc (Oe)"] == 3.0 and d["VSM Hc (Oe) 최소~최대"] == "2~4" and d["XRD 판정"] == "비정질"
    store.set_lot(g["ids"], "")
    assert len(store.lot_candidates()) == 1  # 되돌리기


def test_dialog(qtbot, store):
    d = DbDialog(None, store.root)
    qtbot.addWidget(d)
    assert d.compare_lots() is None
    c = d.candidates()
    assert c.apply() == 0  # 처음엔 아무것도 체크 안 됨
    c.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
    assert c.apply() == 1
    d.search.setText("#1")
    d.samples.selectAll()
    assert d.meas.rowCount() == 2 and d.set_lot("묶음A") == 2
    d.search.setText("")
    t = d.compare_lots()
    assert t.table.rowCount() == 2 and {r[0].lower() for r in t.rows} == {"x1-500", "묶음a"}
    d.reject()


def icp(p):
    wb = openpyxl.Workbook()
    for r in (["Sample", "Cr", "Fe"], [None, "ppm", "ppm"], ["1", 10, 20], ["2", 30, 40]):
        wb.active.append(r)
    wb.save(p)
    return str(p)


def test_file_kinds(qtbot, tmp_path, monkeypatch):
    """ICP: 파일 안 시료마다 측정 하나, 원본 사본은 하나. DB 에서 고른 시료만 다시 열고, 병합도 됨."""
    w = MainWindow()
    qtbot.addWidget(w)
    w.db_root = tmp_path / "home"
    w.open_paths([icp(tmp_path / "eml-9.xlsx")])
    assert w.save_to_db() == (2, 0) and w.save_to_db() == (0, 2) and w.unsaved() == []
    d = DbDialog(w, w.db_root)
    qtbot.addWidget(d)
    assert [d.samples.item(r, 0).text() for r in range(2)] == ["1 (eml-9)", "2 (eml-9)"]
    assert len(list((w.db_root / "originals").iterdir())) == 1
    w.items.clear()
    d.samples.selectRow(1)
    assert d.open_selected() == 1
    (it,) = w.items
    assert it["data"].summary["Cr (ppm)"] == 30 and it["db_sample"] == "2 (eml-9)"
    assert w.save_to_db() == (0, 1) and d.store.counts() == (2, 2)  # 다시 저장해도 시료가 안 늘고
    assert "eml-9.xlsx" in d.store.compare([1], None)[1][0][7]  # 원래 경로 기록도 그대로
    other = db.Store(tmp_path / "office")
    bak = d.store.backup(tmp_path / "nas")
    assert other.merge(bak) == {"samples": 2, "measurements": 2, "skipped": 0}
    assert other.merge(bak)["skipped"] == 2 and other.measurements(1)[0]["path"].exists()
    other.close()
    d.reject()


def test_xps_to_db(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: said.append(a[-1]))
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name in ("XPS Survey", "O1s Scan"):
        ws = wb.create_sheet(name)
        ws.append(["Binding Energy (E)"])
        for be in range(540, 520, -1):
            ws.append([be, None, 100 + be])
    t = wb.create_sheet("Titles")
    t.append(["survey scan", "Name ", "Peak BE", "Atomic %"])
    t.append([None, "O1s", 531, 20.0])
    t.append([None, "Ag3d", 368, 60.0])
    src = tmp_path / "surface" / "E260812 DOE-1.xlsx"
    src.parent.mkdir()
    wb.save(src)
    w = MainWindow()
    qtbot.addWidget(w)
    w.db_root = tmp_path / "db"
    w.open_paths([str(src)])
    assert len(w.checked()) == 2 and w.save_to_db() == (1, 0) and not said  # 스캔 둘, 파일 하나
    d = DbDialog(w, w.db_root)
    qtbot.addWidget(d)
    assert d.store.samples()[0]["name"] == "E260812 DOE-1 (surface)" and d.store.samples()[0]["lot"] == "E260812"
    heads, (row,) = d.store.compare_lots([1])
    assert dict(zip(heads, row))["XPS Ag (at.%)"] == 75.0
    w.items.clear()
    assert d.open_selected() == 1 and w.items[0]["name"].startswith("E260812 DOE-1 · ")
    d.reject()
