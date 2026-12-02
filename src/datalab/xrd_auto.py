"""`DataLab.exe --xrd-auto <폴더>`(작업 스케줄러): 창 없이 폴더 아래 XRD 원본(.xrdml·.rasx)을 xrdcheck 로 판정해
DB 에 저장하고, 새로 저장한 것이 있거나 내보낸 파일이 없으면 SEM 내보내기 위치 옆 XRD_결과.csv 로 내보낸다.
AI 오피스 분석 대장이 '원본 경로'로 XRD 건에 붙인다. 이미 지금 xrdcheck 버전으로 저장한 원본(SHA256)은 다시 재지 않는다.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from datalab import db

EXTS = (".xrdml", ".rasx")  # 장비 원본만(같은 측정을 csv·asc 로 내보낸 사본은 건너뜀)
EXPORT_NAME = "XRD_결과.csv"


def version() -> str:
    import xrdcheck

    return f"xrdcheck-{xrdcheck.__version__}"


def measurement(path, pattern, result) -> tuple:
    """Store.add_measurement 인자(경로, 종류, 시료, 결과, 해석 버전, 측정일, 장비, meta). GUI 저장과 같은 모양."""
    from datalab.analysis import xrd as xrd_an

    res = {k: (v, "") for k, v in xrd_an.summary(result).items()}  # 단위는 열 이름 안에
    source = res.pop("원본 경로", (str(Path(path).absolute()), ""))[0]  # 비교표의 '원본 경로' 열(meta)로
    md = pattern.measurement_date
    name = (getattr(pattern, "sample_id", None) or pattern.sample_name or Path(path).stem).strip()
    return (path, "XRD", name, res, version(), md.isoformat() if md else None, None, {"source_path": source})


def _walk(folder: Path, store: db.Store, count: dict, failed: list):
    from datalab.analysis import link
    from datalab.analysis import xrd as xrd_an
    from datalab.io import load_any

    ver = version()
    for f in sorted(x for x in folder.rglob("*") if x.suffix.lower() in EXTS):
        try:
            digest = db.sha256(f)
            if store.up_to_date(digest, ver):
                # 손으로 저장해 둔 옛 측정, 또는 사본 폴더가 지워져 경로가 끊긴 측정에 경로만 채움
                if store.fill_source(digest, str(f.absolute())):
                    count["경로 바꿈"] += 1
                count["이미 있음"] += 1
                continue
            kind, pat = load_any(f)
            if kind != "XRD":
                raise ValueError("XRD 파일이 아님")
            args = measurement(f, pat, xrd_an.analyze(pat))
            store.add_measurement(*args)
            store.fill_sample(args[2], *link.lot_stage(f, args[2]))
            count["저장"] += 1
        except Exception as e:  # 한 파일이 실패해도 나머지는 계속
            count["실패"] += 1
            failed.append(f"{f} — {str(e) or type(e).__name__}")


def auto_run(folder: str | Path, db_root: Path = db.DATA_DIR) -> int:
    """결과는 XRD_자동처리.log 에 한 줄(실패한 파일은 그 아래 줄마다). 돌려줌: 0 정상, 1 실패."""
    from datalab.gui.sem_tab import export_path

    count, failed, ok = {"저장": 0, "이미 있음": 0, "경로 바꿈": 0, "실패": 0}, [], True
    try:
        store = db.Store(db_root)
        try:
            _walk(Path(folder), store, count, failed)
            line = "판정 끝 — " + " · ".join(f"{k} {v}" for k, v in count.items())
            sem_out = export_path()
            out = sem_out.with_name(EXPORT_NAME) if sem_out else None
            if out and (count["저장"] or count["경로 바꿈"] or not out.exists()):
                line += f" · 내보냄 {store.export(out, 'XRD')}줄 {out}"
            elif not out:
                line += " · 내보낼 위치 없음(SEM 탭 「AI 오피스로 내보내기」를 한 번 하세요 — 같은 폴더에 씀)"
        finally:
            store.close()
    except (OSError, sqlite3.Error) as e:
        line, ok = f"판정 실패: {e} — " + " · ".join(f"{k} {v}" for k, v in count.items()), False
    try:
        Path(db_root).mkdir(parents=True, exist_ok=True)
        with open(Path(db_root) / "XRD_자동처리.log", "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M} {folder} — {line}\n" + "".join(f"  실패: {x}\n" for x in failed))
    except OSError:
        ok = False
    return 0 if ok else 1
