"""SEM 탭: 합성 사진을 열어 재고, 표·기준 변경·종류 변경·지우기를 확인."""

import cv2
import numpy as np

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
    tab.set_kind("벌크 단면")
    assert [p["kind"] for p in tab.photos] == ["벌크 단면"] * 2
    w.remove_selected()
    assert not tab.photos and tab.list.count() == 0
