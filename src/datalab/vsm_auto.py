"""`DataLab.exe --vsm-auto <폴더>`(작업 스케줄러): 창 없이 폴더 아래 VSM 원본(Lake Shore csv·IDEAS txt)을 재서 DB 에 저장한다.

값은 그래프 탭 「DB에 저장」과 같다(보정 전 원본 Hc·Mr·Ms·SQ). 이미 지금 해석 버전으로 저장한 원본(SHA256)은 다시 재지 않는다.
AI 오피스 분석 대장은 VSM 원본을 직접 읽으므로(vsm.ts) 내보내기 CSV 는 만들지 않는다 — DataLab DB 의 찾기·비교표용.
장비 형식이 아닌 파일(숫자 열만 있는 txt 등)은 건너뛴다: 폴더에 VSM 아닌 숫자 파일이 섞여 있어 짐작으로 읽으면 틀린 값이 쌓임.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from datalab import db


def measurement(path: Path, d) -> tuple:
    """Store.add_measurement 인자. 시료 이름 = 파일 속 ID (폴더) — 「A1#1」「1」처럼 폴더마다 겹치는 이름이 많음."""
    from datalab.analysis import vsm as vsm_an

    r = vsm_an.analyze_loop(d.h, d.m)
    hu, mu = d.h_unit, d.m_unit
    units = {"Hc": hu, "Hc_half": hu, "H_bias": hu, "Mr": mu, "Ms": mu, "SQ": "", "H_max": hu}
    res = {k: (r[k], u) for k, u in units.items() if r[k] is not None}
    name = f"{d.sample_id or path.stem} ({path.parent.name})"
    return (path, "VSM", name, res, vsm_an.ANALYSIS_VERSION, d.meta.get("START TIME"), d.file_format,
            {**d.meta, "device": d.device, "source_path": str(path.absolute())})


def _walk(folder: Path, store: db.Store, count: dict, failed: list):
    from datalab.analysis import link
    from datalab.analysis import vsm as vsm_an
    from datalab.io.vsm import UnsupportedVsmFile, read_vsm

    for f in sorted(p for p in folder.rglob("*") if p.suffix.lower() in (".csv", ".txt") and p.is_file()):
        try:
            try:
                d = read_vsm(f, allow_generic=False)
            except UnsupportedVsmFile:
                count["VSM 아님"] += 1
                continue
            digest = db.sha256(f)
            if store.up_to_date(digest, vsm_an.ANALYSIS_VERSION):
                if store.fill_source(digest, str(f.absolute())):
                    count["경로 바꿈"] += 1
                count["이미 있음"] += 1
                continue
            args = measurement(f, d)
            store.add_measurement(*args)
            store.fill_sample(args[2], *link.lot_stage(f, args[2]))
            count["저장"] += 1
        except Exception as e:  # 한 파일이 실패해도 나머지는 계속
            count["실패"] += 1
            failed.append(f"{f} — {str(e) or type(e).__name__}")


def auto_run(folder: str | Path, db_root: Path = db.DATA_DIR) -> int:
    """결과는 VSM_자동처리.log 에 한 줄(실패한 파일은 그 아래 줄마다). 돌려줌: 0 정상, 1 실패."""
    count, failed, ok = {"저장": 0, "이미 있음": 0, "경로 바꿈": 0, "VSM 아님": 0, "실패": 0}, [], True
    try:
        store = db.Store(db_root)
        try:
            _walk(Path(folder), store, count, failed)
        finally:
            store.close()
        line = "처리 끝 — " + " · ".join(f"{k} {v}" for k, v in count.items())
    except (OSError, sqlite3.Error) as e:
        line, ok = f"처리 실패: {e} — " + " · ".join(f"{k} {v}" for k, v in count.items()), False
    try:
        Path(db_root).mkdir(parents=True, exist_ok=True)
        with open(Path(db_root) / "VSM_자동처리.log", "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M} {folder} — {line}\n" + "".join(f"  실패: {x}\n" for x in failed))
    except OSError:
        ok = False
    return 0 if ok else 1
