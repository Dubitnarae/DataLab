"""SEM 탭: 합성 사진을 열어 재고, 표·기준 변경·손 수정·종류 변경·지우기를 확인."""

import csv
from types import SimpleNamespace

import cv2
import numpy as np
from PySide6.QtWidgets import QInputDialog

from datalab import db
from datalab.analysis import sem


def test_guess_kind():
    assert sem.guess_kind("D:/a/분말/x500_001.jpg") == "분말 겉모습"
    assert sem.guess_kind("D:/a/성형체 단면/1.jpg") == "성형체 단면"
    assert sem.guess_kind("D:/a/Fe 단면/001.jpg") == "분말 단면"
    assert sem.guess_kind("D:/a/sintered/cross_01.jpg") == "벌크 단면"
    assert sem.guess_kind("D:/a/b/EDS_map1.jpg") == "기타"


def test_sem_tab(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from datalab.gui.main_window import MainWindow
    from datalab.gui.sem_tab import load_settings

    img = np.full((600, 800), 40, np.uint8)
    cv2.circle(img, (250, 250), 60, 160, -1)
    cv2.ellipse(img, (550, 300), (80, 40), 0, 0, 360, 160, -1)
    f = tmp_path / "powder.png"
    cv2.imencode(".png", img)[1].tofile(str(f))
    monkeypatch.setattr(sem, "_read_text", lambda crop: "")  # 눈금 없는 그림: OCR 안 씀

    w = MainWindow()
    qtbot.addWidget(w)
    tab = w.sem_tab
    w.open_paths([str(f)])
    assert w.main_tabs.currentWidget() is tab and not w.items
    qtbot.waitUntil(lambda: tab.photos[0]["result"] is not None and tab._worker is None, timeout=30000)
    assert tab.particle_table.rowCount() == 2
    assert tab.particle_table.horizontalHeaderItem(1).text().endswith("(px)")
    assert tab.summary_rows()[0][4] == 2
    tab.particle_table.selectRow(0)
    assert tab._mark is not None
    tab.sph.setCurrentText("b/a")
    assert all(float(tab.particle_table.item(r, 4).text()) <= 1 for r in range(2))
    tab.dist.setValue(2.5)
    assert {tab.particle_table.item(r, 6).text() for r in range(2)} == {"정상"}
    assert load_settings() == {"size_basis": "ecd", "sphericity": "b/a", "distorted_ab": 2.5}
    # 손으로 고치기: 추가 → 위성 → 겹침 → 눈금 → 삭제
    tab.add_b.click()
    for x, y, button in ((100, 100, 1), (140, 100, 1), (140, 140, 1), (100, 140, 1), (0, 0, 3)):
        tab._clicked(SimpleNamespace(inaxes=True, xdata=x, ydata=y, button=button, dblclick=False))
    assert tab.particle_table.rowCount() == 3 and tab._mode == "" and "수정됨" in tab.list.item(0).text()
    tab.toggle_satellite()
    assert tab.summary_rows()[0][4] == 2 and tab.particle_table.item(2, 6).text() == "위성"
    tab.particle_table.selectRow(2)
    tab.toggle_satellite()
    tab.particle_table.selectRow(2)
    tab.toggle_overlap()
    assert tab.particle_table.item(2, 6).text() == "겹침"
    monkeypatch.setattr(QInputDialog, "getDouble", lambda *a, **k: (50.0, True))
    tab.scale_b.click()
    for x in (100, 200):
        tab._clicked(SimpleNamespace(inaxes=True, xdata=x, ydata=500, button=1, dblclick=False))
    assert tab.photos[0]["result"]["scale"]["um_per_px"] == 0.5
    assert tab.particle_table.horizontalHeaderItem(1).text().endswith("(µm)")
    tab.set_kind("성형체 단면")  # 방식을 바꿨다 되돌려도 손으로 고친 것이 남음
    qtbot.waitUntil(lambda: tab.photos[0]["result"] is not None and tab._worker is None, timeout=30000)
    assert tab.photos[0]["result"]["scale"]["um_per_px"] == 0.5
    tab.set_kind("분말 겉모습")
    assert tab.particle_table.rowCount() == 3
    tab.particle_table.selectRow(2)
    w.remove_selected()  # 목록에 초점이 없고 입자를 골랐으면 입자만
    assert tab.particle_table.rowCount() == 2 and len(tab.photos) == 1
    w.remove_selected()  # 고친 사진은 실수로 안 지워짐
    assert len(tab.photos) == 1
    tab.set_kind("성형체 단면")  # 재는 방식이 바뀌면 다시 잼
    qtbot.waitUntil(lambda: tab.photos[0]["result"] is not None and tab._worker is None, timeout=30000)
    assert tab.photos[0]["result"]["face_pct"] is not None
    assert tab.summary_rows()[0][-1] != "-" and len(tab.summary_rows()[0]) == tab.summary_table.columnCount()
    tab.set_kind("기타")
    assert tab.particle_table.rowCount() == 0
    g = tmp_path / "b.png"
    g.write_bytes(f.read_bytes())
    w.open_paths([str(g)])
    tab.list.selectAll()
    tab.particle_table.clearSelection()
    tab.set_kind("벌크 단면")
    assert [p["kind"] for p in tab.photos] == ["벌크 단면"] * 2
    w.remove_selected()
    assert not tab.photos and tab.list.count() == 0


def test_sem_db_save_restore_find(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from datalab.gui.main_window import MainWindow

    img = np.full((600, 800), 40, np.uint8)
    cv2.circle(img, (250, 250), 60, 160, -1)
    folder = tmp_path / "LotA"
    folder.mkdir()
    f = folder / "powder.png"
    cv2.imencode(".png", img)[1].tofile(str(f))
    monkeypatch.setattr(sem, "_read_text", lambda crop: "")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (a[4], True))

    def window():
        w = MainWindow()
        qtbot.addWidget(w)
        w.db_root = tmp_path / "data"
        return w, w.sem_tab

    w, tab = window()
    w.open_paths([str(f)])
    qtbot.waitUntil(lambda: tab.photos[0]["result"] is not None and tab._worker is None, timeout=30000)
    assert tab.find_db() == 0  # 저장 전에는 DB 를 만들지 않음
    assert not (tmp_path / "data").exists()
    tab.photos[0]["um_manual"] = 0.25  # 눈금 없는 합성 사진: 직접 입력한 것처럼
    tab.photos[0]["result"]["scale"]["um_per_px"] = 0.25
    tab.photos[0]["result"]["edited"] = True
    w.save_to_db()  # Ctrl+D 는 SEM 탭이면 사진 저장
    store = db.Store(w.db_root)
    assert store.samples("", "SEM")[0]["name"] == "LotA"
    store.close()

    w, tab = window()
    w.open_paths([str(f)])  # 다시 열면 재지 않고 저장본
    assert tab._worker is None and tab.photos[0]["result"]["edited"]
    assert tab.photos[0]["result"]["scale"]["um_per_px"] == 0.25 and tab.particle_table.rowCount() == 1

    w, tab = window()
    tab.find_um.setValue(30)  # 지름 120픽셀 × 0.25
    assert tab.find_db() == 1
    assert tab.list.item(0).text().startswith("powder.png") and "30µm 부근 1개" in tab.list.item(0).text()
    assert tab.find_db() == 1 and len(tab.photos) == 1  # 다시 찾아도 겹쳐 열지 않음

    out = tmp_path / "SEM_결과.csv"
    assert tab.export_db(str(out)) == 1
    rows = list(csv.DictReader(out.open(encoding="utf-8-sig")))
    assert rows[0]["시료"] == "LotA" and rows[0]["원본 경로"] == str(f) and float(rows[0]["입자 수"]) == 1
    assert (tmp_path / "datalab" / "sem_export.txt").read_text(encoding="utf-8") == str(out)  # 다음엔 이 위치
    tab.find_um.setValue(50)
    assert tab.find_db() == 0 and "부근" not in tab.list.item(0).text()
