"""`DataLab.exe --sta-auto <폴더>`(작업 스케줄러): 창 없이 폴더 아래 NETZSCH STA CSV 를 피크 자동 찾기(발열)로 재서
DB 에 저장하고, 새로 저장한 것이 있거나 내보낸 파일이 없으면 SEM 내보내기 위치 옆 STA_결과.csv 로 내보낸다.
AI 오피스 분석 대장이 '원본 경로'로 STA 건에 붙인다. 이미 지금 해석 버전으로 저장한 원본(SHA256)은 다시 재지 않는다.
"""

from __future__ import annotations

import re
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


def no_csv(folder: Path) -> list[Path]:
    """CSV 로 내보내지 않은 NETZSCH 원본(.ngb-ds5). 원본 값은 Proteus 안에서 보정(바탕 측정 빼기·감도 파일)한 뒤에야
    CSV 와 같아지므로 직접 읽지 않고, 장비 PC 에서 「Export data」로 CSV 를 만들도록 알린다. 같은 폴더에 이름이 같은
    CSV(X2-1.csv) 나 「ExpDat_이름-번호」 CSV(ExpDat_1-1-2.csv ← 1-1) 가 있으면 있는 것. 이름이 정확히 같아야 함 —
    「6」이 ExpDat_1-1-2.csv 속 글자로, 「H 7-1」이 ExpDat_H7-1-2.csv 로 '있음'이 되면 안 됨."""
    out = []
    for f in sorted(folder.rglob("*.ngb-ds5")):
        names = set()
        for c in f.parent.glob("*.csv"):
            s = c.stem.lower()
            names.add(s)
            if s.startswith("expdat_"):
                names |= {s[7:], re.sub(r"-\d+$", "", s[7:])}
        if f.stem.lower() not in names:
            out.append(f)
    return out


DTX_MAX = 250  # °C — 비정질 리본·분말 ΔTx 는 보통 150 °C 안쪽, 넘으면 자동 찾기가 다른 피크를 Tx2 로 잡았을 가능성


def _walk(folder: Path, store: db.Store, count: dict, failed: list, check: list):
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
            dtx = args[3].get("ΔTx = Tx2 − Tx1 (°C)", (0,))[0]
            if dtx > DTX_MAX:
                check.append(f"{f} — ΔTx {dtx:.0f} °C(자동 찾기 구간을 그래프로 확인)")
        except Exception as e:  # 한 파일이 실패해도 나머지는 계속
            count["실패"] += 1
            failed.append(f"{f} — {str(e) or type(e).__name__}")


def auto_run(folder: str | Path, db_root: Path = db.DATA_DIR) -> int:
    """결과는 STA_자동처리.log 에 한 줄(실패한 파일은 그 아래 줄마다). 돌려줌: 0 정상, 1 실패."""
    from datalab.gui.sem_tab import export_path

    count, failed, ok, missing, check = {"저장": 0, "이미 있음": 0, "경로 바꿈": 0, "실패": 0}, [], True, [], []
    try:
        store = db.Store(db_root)
        try:
            _walk(Path(folder), store, count, failed, check)
            missing = no_csv(Path(folder))
            line = ("처리 끝 — " + " · ".join(f"{k} {v}" for k, v in count.items())
                    + f" · CSV 없는 원본 {len(missing)} · 확인 필요 {len(check)}")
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
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M} {folder} — {line}\n" + "".join(f"  실패: {x}\n" for x in failed)
                     + "".join(f"  확인 필요: {x}\n" for x in check)
                     + "".join(f"  CSV 없음(장비 PC 에서 Export data 필요): {x}\n" for x in missing))
    except OSError:
        ok = False
    return 0 if ok else 1
