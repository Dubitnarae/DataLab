"""`DataLab.exe --xps-auto|--icp-auto|--utm-auto <폴더>`(작업 스케줄러): 창 없이 폴더 아래 XPS·ICP·인장 파일을 DB 에 저장한다.

값·시료 이름은 그래프 탭 「DB에 저장」과 같다(file_db.py). 이미 지금 해석 버전으로 저장한 원본(SHA256)은 다시 읽지 않는다.
XPS 는 한 시료에 엑셀(_survey·_narrow)·처리 문서(.vgp·-csc-fit.vgp)가 여럿이라 하나만 넣는다: 비교표(xps.compare)처럼 엑셀 먼저,
그중 하나라도 이미 DB 에 있으면(사용자가 골라 저장한 것) 다른 것을 더 넣지 않는다.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from datalab import db, file_db
from datalab.analysis import xps as xps_an

EXTS = {"XPS": (".xlsx", ".xlsm", ".xls", ".vgp"), "ICP": (".xlsx", ".xlsm"), "인장": (".csv",)}


def _rank(p: Path) -> tuple:
    """XPS 한 시료 안 순서: 엑셀 → .vgp, Survey → 원소 스캔만(_narrow) → 깊이 분포, 피팅한 .vgp 먼저."""
    s = p.stem.lower()
    return p.suffix.lower() == ".vgp", "_depth" in s, "_narrow" in s, "-csc-fit" not in s, p.name


def _groups(folder: Path, kind: str) -> list[list[Path]]:
    """저장 단위마다 후보 파일들(앞이 먼저). XPS 만 여럿."""
    files = sorted(f for f in folder.rglob("*")  # 「~$」 = 엑셀이 열어 둔 동안 생기는 잠금 파일
                   if f.suffix.lower() in EXTS[kind] and not f.name.startswith("~$") and f.is_file())
    if kind != "XPS":
        return [[f] for f in files]
    by: dict[tuple, list[Path]] = {}
    for f in files:
        by.setdefault(xps_an.sample_key(f), []).append(f)
    return [sorted(g, key=_rank) for g in by.values()]


def _save(store: db.Store, f: Path, kind: str) -> tuple[int, list[str]] | None:
    """(저장한 측정 수, 오류). 이 종류 파일이 아니거나 XPS 원자 % 표가 없으면 None."""
    from datalab.io.curve import load_curves

    if kind == "XPS" and not xps_an.read_table(f)[1]:
        return None
    got = load_curves(f)
    if got is None or got[0] != kind:
        return None
    items = [{"kind": kind, "name": c.sample_name, "data": c, "src": str(f.absolute()), "part": n}
             for n, c in enumerate(got[1])]
    if kind == "XPS":
        items = items[:1]
    n = 0
    for it in reversed(items):  # 0번을 맨 나중에 — 도중에 끊기면 0번이 없어 다음 밤에 다시 함(_walk 의 key)
        new, upd, errors = file_db.save(store, [it])
        if errors:
            return n, errors
        n += new + upd
    return n, []


def _walk(folder: Path, kind: str, store: db.Store, count: dict, failed: list):
    for group in _groups(folder, kind):
        f = group[0]
        try:
            todo = group
            for f in group:
                digest = db.sha256(f)
                key = digest if kind == "XPS" else f"{digest}#0"
                if store.up_to_date(key, file_db.VERSION[kind]):
                    todo = []
                    count["이미 있음"] += 1
                    moved = [store.fill_source(k, str(f.absolute())) for k in store.file_keys(digest)]
                    count["경로 바꿈"] += any(moved)
                    break
            for f in todo:
                got = _save(store, f, kind)
                if got is None:
                    continue
                count["저장"] += got[0]
                if got[1]:
                    count["실패"] += 1
                    failed += [f"{f} — {e}" for e in got[1]]
                break
            else:
                count["값 표 없음"] += bool(todo)
        except Exception as e:  # 한 파일이 실패해도 나머지는 계속
            count["실패"] += 1
            failed.append(f"{f} — {str(e) or type(e).__name__}")


def auto_run(kind: str, folder: str | Path, db_root: Path = db.DATA_DIR) -> int:
    """결과는 <종류>_자동처리.log 에 한 줄(실패한 파일은 그 아래 줄마다). 돌려줌: 0 정상, 1 실패."""
    count, failed, ok = {"저장": 0, "이미 있음": 0, "경로 바꿈": 0, "값 표 없음": 0, "실패": 0}, [], True
    try:
        store = db.Store(db_root)
        try:
            _walk(Path(folder), kind, store, count, failed)
        finally:
            store.close()
        line = "처리 끝 — " + " · ".join(f"{k} {v}" for k, v in count.items())
    except (OSError, sqlite3.Error) as e:
        line, ok = f"처리 실패: {e} — " + " · ".join(f"{k} {v}" for k, v in count.items()), False
    try:
        Path(db_root).mkdir(parents=True, exist_ok=True)
        with open(Path(db_root) / f"{kind}_자동처리.log", "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M} {folder} — {line}\n" + "".join(f"  실패: {x}\n" for x in failed))
    except OSError:
        ok = False
    return 0 if ok else 1
