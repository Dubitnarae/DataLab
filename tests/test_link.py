"""로트·공정 규칙, PSA 후보·겹쳐 보기·연결 저장·병합."""

import json

import cv2
import numpy as np
from PySide6.QtCore import Qt

from datalab import db
from datalab.analysis import link, sem


def test_lot_stage():
    assert link.lot_of("E260812AC0813") == "E260812"
    assert link.lot_of("AE250701 15-53") == "E250701"
    assert link.lot_of("E260608A") == "E260608A"
    assert link.lot_of("eml-261123-kyd") == ""
    assert link.lot_of("1 (M1 260304A)") == "M1-260304A" and link.lot_of("M2-260311B 15-53") == "M2-260311B"
    assert link.lot_of("M1260906") == "M1-260906" and link.lot_of("M2-600906") == ""  # 날짜 오타는 로트 아님
    assert link.same_lot("M1-260304", "M1-260304A") and not link.same_lot("M1-260304A", "M2-260304A")
    for name, stage in (("E260812", "미분급"), ("E260812 #1", "미분급"), ("E260812AC0813", "기류분급"),
                        ("V250101 15-53", "체분급 15-53"), ("V250101 53over", "체분급 53 초과"),
                        ("E250101 싸이클론 체분급", "체분급"), ("M250101 블렌딩 전", "기타")):
        assert link.stage_of(name) == stage, name
    assert link.lot_stage("D:/x/E260812/x500_001.jpg") == ("E260812", "미분급")
    assert link.lot_stage("D:/x/powder/x500.jpg", "V250101 수집부") == ("V250101", "수집부")
    assert link.lot_stage("D:/x/powder/20-53.jpg") == ("", "")
    assert link.same_lot("E260608", "E260608A") and not link.same_lot("E260608B", "E260608A")
    assert not link.same_lot("", "")


def _record(key, sample, sha="0" * 64):
    return {"key": key, "sha": sha, "sample": sample, "name": "a.mea", "D50": 30.0,
            "dist": {"x": [10, 20, 40, 80], "Q": [0, 20, 90, 100]}}


def test_psa_overlay_and_links(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from datalab.gui.main_window import MainWindow

    folder = tmp_path / "E260812"
    folder.mkdir()
    (folder / "near.mea").write_bytes(b"psa")
    lib = tmp_path / "library.json"
    lib.write_text(json.dumps([_record("other:1", "Ni"), _record("lot:1", "E260812 15-53"),
                               _record("file:1", "x", db.sha256(folder / "near.mea")), {"key": "nodist"}]),
                   encoding="utf-8")
    records = link.load_psa(lib)
    assert [r["key"] for r in records] == ["other:1", "lot:1", "file:1"]
    edges, freq = link.psa_frequency(records[0])
    assert list(freq) == [20, 70, 10]
    assert list(link.count_percent([15, 30, 30, 500], edges)) == [25, 50, 0]

    img = np.full((600, 800), 40, np.uint8)
    cv2.circle(img, (250, 250), 60, 160, -1)
    f = folder / "powder.png"
    cv2.imencode(".png", img)[1].tofile(str(f))
    monkeypatch.setattr(sem, "_read_text", lambda crop: "")
    w = MainWindow()
    qtbot.addWidget(w)
    w.db_root = tmp_path / "data"
    tab = w.sem_tab
    w.open_paths([str(f)])
    qtbot.waitUntil(lambda: tab.photos[0]["result"] is not None and tab._worker is None, timeout=30000)
    assert tab.show_psa(lib) is None  # 눈금이 없으면 안 엶
    tab.photos[0]["result"]["scale"]["um_per_px"] = 0.25
    dlg = tab.show_psa(lib)
    qtbot.addWidget(dlg)  # 테스트가 끝나면 닫음(남아 있으면 마지막까지 화면에 뜸)
    texts = [dlg.list.item(i).text() for i in range(dlg.list.count())]
    assert sum(t.startswith("★") for t in texts) == 2 and texts[2].startswith("Ni")
    assert dlg.checked() == []  # 후보는 제안만
    dlg.list.item(0).setCheckState(Qt.CheckState.Checked)
    assert dlg.save_links() and len(dlg.fig.axes[0].lines) == 1
    store = db.Store(w.db_root)
    assert (store.samples()[0]["lot"], store.samples()[0]["process"]) == ("E260812", "미분급")
    saved = store.psa_links("E260812")
    assert len(saved) == 1
    backup = store.backup(tmp_path / "bak")
    store.close()
    other = db.Store(tmp_path / "data2")
    other.merge(backup)
    assert other.psa_links("E260812") == saved
    other.close()
    again = tab.show_psa(tmp_path / "gone.json")  # PSA 목록이 없어도 저장해 둔 연결은 그림
    qtbot.addWidget(again)
    assert again.checked() == list(saved) and "못 읽었습니다" in again.info.text()
