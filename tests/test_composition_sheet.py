"""조성표 가져오기: 적힌 것만, 시료별이 묶음보다 먼저, 넣기 전 백업. 조성은 공개된 것만 쓴다."""

import sqlite3

import openpyxl
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from datalab import composition_sheet, db
from datalab.gui.db_dialog import DbDialog

NAMES = ["가1", "가2", "가3", "나1", "다1", "라1", "마1"]


@pytest.fixture
def store(tmp_path):
    s = db.Store(tmp_path / "db")
    for n in NAMES:
        p = tmp_path / f"{n}.csv"
        p.write_text(n, encoding="utf-8")
        s.add_measurement(p, "XRD", n, {"판정": ("비정질", "")}, "v1")
    yield s
    s.close()


def sheet(path, groups, samples):
    wb = openpyxl.Workbook()
    g = wb.active
    g.title = "묶음"
    g.append(["묶음(이름 앞부분)", "시료 수", "조성", "모두 같은가", "메모"])
    for k, comp, same in groups:
        g.append([k, 1, comp, same])
    s = wb.create_sheet("시료별")
    s.append(["DB 번호", "시료 이름", "묶음", "조성(묶음과 다를 때)"])
    for n, k, comp in samples:
        s.append([999, n, k, comp])
    wb.save(path)
    return str(path)


def full(tmp_path):
    return sheet(tmp_path / "t.xlsx",
                 [("가", "Fe78Si9B13", "예"), ("나", "Fe80B20", "아니요"), ("다", "Qq5", "예"), ("라", None, "예")],
                 [("가1", "가", None), ("가2", "가", " Fe-6.5Si "), ("가3", "가", "모름"), ("나1", "나", None),
                  ("다1", "다", None), ("라1", "라", None), ("마1", "마", "Fe78Si9B14"), ("없음", "마", "Fe80B20"),
                  ("가1", "가", "Fe80B20")])


def test_read(store, tmp_path):
    store.update_sample(1, "composition", "Fe80B20")
    changes, problems, same = composition_sheet.read(full(tmp_path), store.samples())
    got = {c["name"]: (c["old"], c["new"], c["source"], c["note"]) for c in changes}
    assert got == {"가1": ("Fe80B20", "Fe78Si9B13", "묶음 가", "지금 적힌 조성을 바꿈"),
                   "가2": ("", "Fe-6.5Si", "시료별", ""),
                   "마1": ("", "Fe78Si9B14", "시료별", "적은 합계 101")}
    assert [p.split(":")[0] for p in problems] == ["묶음 나", "묶음 다", "없음", "가1"] and same == 0


def test_import(qtbot, store, tmp_path):
    path = full(tmp_path)
    store.update_sample(1, "composition", "Fe80B20")
    d = DbDialog(None, store.root)
    qtbot.addWidget(d)
    c = d.import_compositions(path)
    assert c.apply() == 1  # 확인할 것이 있는 줄은 처음에 체크가 빠져 있음
    comps = lambda con: dict(con.execute("SELECT name, composition FROM samples WHERE composition IS NOT NULL"))  # noqa: E731
    assert comps(store.con) == {"가1": "Fe80B20", "가2": "Fe-6.5Si"}
    (bak,) = (store.root / "DB백업").iterdir()
    con = sqlite3.connect(bak)
    assert comps(con) == {"가1": "Fe80B20"}  # 넣기 전 값
    con.close()
    c = d.import_compositions(path)
    assert "이미 같은 조성인 시료 1개" in composition_hint(c) and c.table.rowCount() == 2
    for r in range(2):
        c.table.item(r, 0).setCheckState(Qt.CheckState.Checked)
    assert c.apply() == 2 and comps(store.con)["가1"] == "Fe78Si9B13"
    out = tmp_path / "out.csv"
    assert store.export(out, "XRD") == len(NAMES)
    assert "조성" in out.read_text("utf-8-sig") and "Fe78" not in out.read_text("utf-8-sig")  # NAS 로는 안 나감
    d.reject()


def composition_hint(dialog):
    from PySide6.QtWidgets import QLabel

    return " ".join(w.text() for w in dialog.findChildren(QLabel))


def test_failures_change_nothing(qtbot, store, tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: said.append(a[-1]))
    d = DbDialog(None, store.root)
    qtbot.addWidget(d)
    bad = tmp_path / "bad.xlsx"
    bad.write_text("x")
    assert d.import_compositions(str(bad)) is None
    openpyxl.Workbook().save(bad)
    assert d.import_compositions(str(bad)) is None and "「묶음」 시트가 없습니다" in said[-1]
    c = d.import_compositions(full(tmp_path))

    def fail(target):
        raise sqlite3.OperationalError("disk full")
    monkeypatch.setattr(d.store, "_snapshot", fail)
    assert c.apply() == 0 and len(said) == 3
    assert not any(s["composition"] for s in store.samples())
    d.reject()
