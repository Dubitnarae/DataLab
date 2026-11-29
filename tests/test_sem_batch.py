"""SEM 폴더 일괄 처리: 저장·건너뛰기·실패 기록·이어 하기."""

import csv

import cv2
import numpy as np

from datalab import db
from datalab.analysis import link, sem


def test_names_and_kind():
    assert link.sample_name("d/eml-1/CuCrZr-E260525_001.jpg") == "CuCrZr-E260525 (eml-1)"
    assert link.sample_name("d/eml-1/X1RV22NN_1_002.jpg") == "X1RV22NN_1 (eml-1)"
    assert link.sample_name("d/eml-1/new45_001.jpg") == "new45 (eml-1)"
    assert link.sample_name("d/E260812/001.jpg") == "E260812"
    assert link.sample_name("d/E260812/x500_001.jpg") == "E260812"
    assert link.sample_name("d/eml-1/Fe-E260812.jpg") == "Fe-E260812 (eml-1)"
    assert sem.guess_kind("n/SEM(EDS)/eml-1/a.jpg") == "분말 겉모습"
    assert sem.guess_kind("n/SEM(EDS)/2025년/a.jpg") == "분말 겉모습"
    assert sem.guess_kind("n/SEM(EDS)/eml-1/EDS_map1.jpg") == "기타"


def test_batch(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from datalab.gui.main_window import MainWindow

    folder = tmp_path / "SEM(EDS)" / "eml-1"
    folder.mkdir(parents=True)
    img = np.full((600, 800), 40, np.uint8)
    cv2.circle(img, (250, 250), 60, 160, -1)
    cv2.imencode(".png", img)[1].tofile(str(folder / "E260812_001.png"))
    (folder / "broken_001.jpg").write_bytes(b"x")
    (folder / "EDS_001.jpg").write_bytes(b"y")
    monkeypatch.setattr(sem, "_read_text", lambda crop: "")

    w = MainWindow()
    qtbot.addWidget(w)
    w.db_root = tmp_path / "data"
    tab = w.sem_tab

    def run():
        tab.toggle_batch(str(folder.parent))
        assert tab.batch_b.text() == "일괄 처리 중지"
        qtbot.waitUntil(lambda: tab._batch is None, timeout=30000)
        return w.status.text()

    first = run()
    assert "저장 1 · 이미 있음 0 · 재지 않는 종류 1 · 실패 1" in first and tab.batch_b.text() == "폴더 일괄 처리..."
    report = next((tmp_path / "data").glob("SEM_*.csv"))
    rows = list(csv.reader(report.open(encoding="utf-8-sig")))
    assert sorted(r[1] for r in rows[1:]) == ["실패", "재지 않는 종류", "저장"]
    store = db.Store(w.db_root)
    sample = store.samples()[0]
    assert (sample["name"], sample["lot"]) == ("E260812 (eml-1)", "E260812")
    assert len(store.sem_saved()) == 1 and not tab.photos  # 화면 목록에는 올리지 않음
    store.close()
    assert "저장 0 · 이미 있음 1" in run()
    monkeypatch.setattr(sem, "ANALYSIS_VERSION", "sem-next")
    assert "저장 1 · 이미 있음 0" in run()  # 옛 해석 버전은 다시 잼
