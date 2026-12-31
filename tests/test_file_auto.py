"""XPS·ICP·인장 밤 자동 저장(--xps-auto·--icp-auto·--utm-auto)."""

import shutil

import pytest

from datalab import db, file_auto, file_db
from tests.test_curves import icp_xlsx, utm_csv, xps_xlsx


def run(kind, folder, data):
    assert file_auto.auto_run(kind, folder, data) == 0
    lines = (data / f"{kind}_자동처리.log").read_text(encoding="utf-8").splitlines()
    return next(x for x in reversed(lines) if "처리 끝" in x)


def rows(data):
    s = db.Store(data)
    try:
        return sorted((x["name"], x["n"]) for x in s.samples())
    finally:
        s.close()


@pytest.mark.parametrize("kind, make, name", [("ICP", icp_xlsx, "CuCrZr-E261112"), ("인장", utm_csv, "1")])
def test_parts(tmp_path, monkeypatch, kind, make, name):
    nas, data = tmp_path / "nas", tmp_path / "data"
    (nas / "old").mkdir(parents=True)
    f = make(nas / "old")
    (nas / f"~${f.name}").write_bytes(b"lock")  # 엑셀 잠금 파일
    (nas / f"다른 것{f.suffix}").write_bytes(b"a,b\n1,2\n" if kind == "인장" else xps_xlsx(tmp_path).read_bytes())

    real, calls = file_db.save, []  # 시료 하나 저장하고 끊김 → 다음 밤에 나머지까지

    def cut(store, items):
        calls.append(items)
        return real(store, items) if len(calls) == 1 else (0, 0, ["끊김"])
    monkeypatch.setattr(file_db, "save", cut)
    assert "저장 1 " in run(kind, nas, data) and "실패: " in (data / f"{kind}_자동처리.log").read_text(encoding="utf-8")
    monkeypatch.setattr(file_db, "save", real)
    line = run(kind, nas, data)
    assert "저장 2 " in line and "값 표 없음 1" in line and line.endswith("실패 0")
    s = db.Store(data)
    assert s.counts()[1] == 2 and any(x["name"] == f"{name} ({f.stem})" for x in s.samples())
    s.close()

    (nas / "new").mkdir()
    shutil.move(f, nas / "new" / f.name)
    line = run(kind, nas, data)
    assert "저장 0 · 이미 있음 1 · 경로 바꿈 1" in line
    s = db.Store(data)
    heads, got = s.compare([x["id"] for x in s.samples()])
    assert {r[heads.index("원본 경로")] for r in got} == {str(nas / "new" / f.name)}  # 파일 안 시료 전부
    s.close()


def test_xps_one_file_per_sample(tmp_path):
    nas, data = tmp_path / "nas", tmp_path / "data"
    folder = nas / "G1"
    folder.mkdir(parents=True)
    narrow = xps_xlsx(folder, "S1_narrow")
    (folder / "S1.vgp").write_bytes(b"not read")  # 엑셀이 있으면 열지 않음
    assert "저장 1 " in run("XPS", nas, data) and rows(data) == [("S1 (G1)", 1)]
    # 이미 저장한 파일이 있는 시료에 다른 파일을 더 넣지 않음
    survey = folder / "S1_survey.xlsx"
    survey.write_bytes(xps_xlsx(tmp_path, "x").read_bytes() + b"\0")
    assert db.sha256(survey) != db.sha256(narrow)
    assert "저장 0 · 이미 있음 1" in run("XPS", nas, data) and rows(data) == [("S1 (G1)", 1)]
    # 처음부터 둘 다 있으면 Survey
    assert file_auto._groups(nas, "XPS") == [[survey, narrow, folder / "S1.vgp"]]
