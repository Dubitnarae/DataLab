"""`DataLab.exe --sta-auto <폴더>`(작업 스케줄러): 창 없이 폴더 아래 NETZSCH STA CSV 를 피크 자동 찾기(발열)로 재서
DB 에 저장하고, 새로 저장한 것이 있거나 내보낸 파일이 없으면 SEM 내보내기 위치 옆 STA_결과.csv 로 내보낸다.
AI 오피스 분석 대장이 '원본 경로'로 STA 건에 붙인다. 이미 지금 해석 버전으로 저장한 원본(SHA256)은 다시 재지 않는다.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from datalab import db

EXPORT_NAME = "STA_결과.csv"


def measurement(path: Path, d) -> tuple:
    """Store.add_measurement 인자. 시료 이름 = 파일 속 SAMPLE (폴더) — 「1」「Sample 1」처럼 폴더마다 겹치는 이름이 많음."""
    from datalab.analysis import sta as sta_an

    peaks = [sta_an.dsc_peak(d.temp, d.time_min, d.dsc, lo, hi, d.exo)
             for lo, hi in (sta_an.auto_ranges(d.temp, d.dsc, d.exo) if d.dsc is not None else [])]
    row = sta_an.summarize(d, peaks)
    row["피크 구간"] = "자동 찾기(발열)"
    res = {k: (v, "") for k, v in row.items() if v not in (None, "")}
    name = f"{d.sample_id} ({path.parent.name})"
    return (path, "STA", name, res, sta_an.ANALYSIS_VERSION, d.meta.get("DATE/TIME"), d.meta.get("INSTRUMENT"),
            {**d.meta, "source_path": str(path.absolute())})


def _walk(folder: Path, store: db.Store, count: dict, failed: list):
    from datalab.analysis import link
    from datalab.analysis import sta as sta_an
    from datalab.io.sta import is_sta, read_sta

    for f in sorted(folder.rglob("*.csv")):
        try:
            if not is_sta(f):
                continue
            digest = db.sha256(f)
            if store.up_to_date(digest, sta_an.ANALYSIS_VERSION):
                if store.fill_source(digest, str(f.absolute())):
                    count["경로 바꿈"] += 1
                count["이미 있음"] += 1
                continue
            args = measurement(f, read_sta(f))
            store.add_measurement(*args)
            store.fill_sample(args[2], *link.lot_stage(f, args[2]))
            count["저장"] += 1
        except Exception as e:  # 한 파일이 실패해도 나머지는 계속
            count["실패"] += 1
            failed.append(f"{f} — {str(e) or type(e).__name__}")


def auto_run(folder: str | Path, db_root: Path = db.DATA_DIR) -> int:
    """결과는 STA_자동처리.log 에 한 줄(실패한 파일은 그 아래 줄마다). 돌려줌: 0 정상, 1 실패."""
    from datalab.gui.sem_tab import export_path

    count, failed, ok = {"저장": 0, "이미 있음": 0, "경로 바꿈": 0, "실패": 0}, [], True
    try:
        store = db.Store(db_root)
        try:
            _walk(Path(folder), store, count, failed)
            line = "처리 끝 — " + " · ".join(f"{k} {v}" for k, v in count.items())
            sem_out = export_path()
            out = sem_out.with_name(EXPORT_NAME) if sem_out else None
            if out and (count["저장"] or count["경로 바꿈"] or not out.exists()):
                line += f" · 내보냄 {store.export(out, 'STA')}줄 {out}"
            elif not out:
                line += " · 내보낼 위치 없음(SEM 탭 「AI 오피스로 내보내기」를 한 번 하세요 — 같은 폴더에 씀)"
        finally:
            store.close()
    except (OSError, sqlite3.Error) as e:
        line, ok = f"처리 실패: {e} — " + " · ".join(f"{k} {v}" for k, v in count.items()), False
    try:
        Path(db_root).mkdir(parents=True, exist_ok=True)
        with open(Path(db_root) / "STA_자동처리.log", "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M} {folder} — {line}\n" + "".join(f"  실패: {x}\n" for x in failed))
    except OSError:
        ok = False
    return 0 if ok else 1
