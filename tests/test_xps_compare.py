"""XPS 시료 비교표: 원자 % 다시 100 맞추기, .vgp 값으로 계산, 결합 에너지로 성분 묶기, 창."""

import io
import struct

import pytest

from datalab.analysis import xps as xa
from datalab.io import xps as xio


def book(tmp_path, name, survey, narrow):
    import openpyxl

    wb = openpyxl.Workbook()
    wb.active.title = "XPS Survey"
    t = wb.create_sheet("Titles")
    head = ["Name ", "Peak BE", "Area (P) CPS.eV", "Atomic %"]
    for title, rows in (("survey scan", survey), ("narrow scan", narrow)):
        t.append([title, *head])
        for r in rows:
            t.append([None, *r])
    p = tmp_path / f"{name}.xlsx"
    wb.save(p)
    return p


@pytest.fixture
def pair(tmp_path):
    a = book(tmp_path, "after DOE-1", [("Ag3d", 368, 1, 60.0), ("O1s ???", 531, 1, 20.0), ("Cu Augerline", 649, 1, 5.0)],
             [("O1s Scan A", 530.2, 300, 1), ("O1s Scan B", 531.9, 100, 1), ("Na Augerline", 535.5, 900, 1)])
    b = book(tmp_path, "before DOE-1", [("Ag3d", 368, 1, 40.0), ("C1s", 285, 1, 40.0)],
             [("O1s Scan A", 531.8, 50, 1), ("O1s Scan B", 532.9, 150, 1)])
    return [a, b]


def test_compare(pair, tmp_path):
    bad = tmp_path / "x.xlsx"
    bad.write_bytes(b"no")
    views, errors = xa.compare([*pair, bad])
    assert len(errors) == 1 and errors[0].startswith("x.xlsx")
    h, (before, after) = views["원자 %"]  # 전·후 순서, Survey 끼리 합 100, Auger 뺌, 없는 원소는 빈칸
    assert before[0] == "before DOE-1" and dict(zip(h, before))["C (at.%)"] == 50.0
    d = dict(zip(h, after))
    assert (d["Ag (at.%)"], d["O (at.%)"], d["C (at.%)"]) == (75.0, 25.0, None) and "O1s" in d["비고"]
    h, (before, after) = views["O1s"]  # 두 시료의 「A」는 다른 상태 → 다른 열
    assert before[1:4] == [None, 25.0, 75.0] and after[1:4] == [75.0, 25.0, None]
    heads, rows = xa.flat(views)
    assert len(heads) == len(set(heads)) == len(rows[0]) == len(rows[1]) and rows[1][0] == "after DOE-1"


def test_states_minor_lines():
    it = [("Cu2p3 Scan A", 932.9, 60), ("Cu2p1 Scan A", 952.7, 30), ("Cu2p Scan D", 943.9, 40), ("Cu2p Scan E", 962.2, 99)]
    s = xa.states([{"name": n, "be": b, "area": a} for n, b, a in it])
    assert s == {"Cu2p": [(932.9, 60.0), (943.9, 40.0)]}  # 2p1 과 그 위성은 뺌


def test_align_shifted_sample():
    centers, cols = xa.align([[367.6, 368.3, 368.9], [367.1, 367.7, 368.3], [368.6], [371.0]])
    assert cols[0] == cols[1] == [0, 1, 2] and cols[3] == [3] and len(centers) == 4


def test_vgp_atomic(monkeypatch, tmp_path):
    """.vgp 피크 표 레코드: 이름 뒤 16 점 수 − 1, 36 정량 포함, 37 RSF, 54 운동 에너지, 78 면적."""
    import olefile

    def item(name, n, use, rsf, ke, area):
        who, nm, b = "X\0".encode("utf-16-le"), (name + "\0").encode("utf-16-le"), bytearray(120)
        struct.pack_into("<I", b, 16, n)
        b[36] = use
        for o, v in ((37, rsf), (54, ke), (78, area)):
            struct.pack_into("<d", b, o, v)
        return xio._PEAK_ITEM + struct.pack("<II", 7, len(who)) + who + struct.pack("<II", 0, len(nm)) + nm + bytes(b)

    data = item("C1s", 1360, 1, 1.0, 1000.0, 100.0) + item("O1s", 1360, 1, 2.0, 1000.0, 600.0) \
        + item("Ag3d", 1360, 0, 22.0, 1000.0, 9e9) + item("C1s Scan A", 200, 1, 1.0, 1000.0, 9e9)

    class Fake:
        def __init__(self, _): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def exists(self, s): return True
        def openstream(self, s): return io.BytesIO(data)

    monkeypatch.setattr(olefile, "OleFileIO", Fake)
    monkeypatch.setattr(xio, "vgp_scans", lambda p: [tmp_path / "XPS Survey.VGD", tmp_path / "C1s Scan.VGD"])
    monkeypatch.setattr(xio, "vgd_points", lambda p: 1361 if "Survey" in p.stem else 201)
    views, errors = xa.compare([tmp_path / "S-csc-fit.vgp"])
    h, (r,) = views["원자 %"]
    assert not errors and r[:3] == ["S", 75.0, 25.0] and h[:3] == ["시료", "O (at.%)", "C (at.%)"]
    # 에너지 보정: 실측 엑셀에서 구한 곡선(낮은 운동 에너지일수록 커짐)
    assert xa.rel_factor(1000) == 1 and xa.rel_factor(415) == pytest.approx(1.89, abs=0.01)


def test_dialog(qtbot, pair, tmp_path):
    import openpyxl

    from datalab.gui.main_window import MainWindow

    w = MainWindow()
    qtbot.addWidget(w)
    d = w.xps_dialog([str(p) for p in pair])
    assert d.table.rowCount() == 2 and d.canvas.figure.axes[0].get_ylabel().startswith("원자 %")
    d.table.sortItems(1)  # 정렬한 뒤 보기를 바꿔도 줄이 안 섞임
    d.view.setCurrentText("O1s")
    assert [d.table.item(r, 0).text() for r in range(2)] == ["before DOE-1", "after DOE-1"]
    assert d.table.item(1, 1).text() == "75" and len(d.canvas.figure.axes[0].containers) >= 3
    assert d.save_xlsx(str(tmp_path / "out.xlsx"))
    ws = openpyxl.load_workbook(tmp_path / "out.xlsx").active
    assert ws.max_row == 3 and ws.max_column == len(d.heads)
