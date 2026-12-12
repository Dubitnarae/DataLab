"""작업 저장·이어 하기(.dlab, JSON): 시료 목록(원본 위치·이름·선·피크 구간·데이터 처리)과 그래프 설정.

원본 데이터는 넣지 않고 위치만 — 열 때 원본을 다시 읽는다. 파일로 다시 만들 수 없는 것만 값을 담는다:
PSA 기록(PSA 뷰어 library.json 한 건)과 워크시트에서 식으로 만든 시료. SEM 탭·피크 피팅 결과는 담지 않음.
"""

from __future__ import annotations

import json
import os
import zlib
from pathlib import Path

import numpy as np

from datalab import __version__
from datalab.analysis import xrd as xrd_an
from datalab.io import load_any
from datalab.io import psa as psa_io

SUFFIX = ".dlab"
# 템플릿(그래프 모양)에 없는 화면 값: 측정 보정값과 종류별 세로축
_SPINS, _COMBOS = ("offset", "bg_frac", "sta_wf"), ("psa_y", "lcr_y", "sta_ref")


def _arrays(it: dict) -> list:
    d = it["data"]
    if it["kind"] == "VSM":
        return [d.h, d.m]
    if it["kind"] == "STA":
        return [d.temp, d.dsc if d.dsc is not None else d.mass]
    if it["kind"] == "LCR":
        return [d.freq, *d.cols.values()]
    if it["kind"] == "XRD":
        return [d.two_theta, d.counts]
    return [d.x, d.y]


def _crc(it: dict) -> int:
    """읽은 값의 지문 — 저장한 뒤 원본이 바뀌었는지(뺀 점 번호·피크 구간이 어긋남) 알려고."""
    c = 0
    for a in _arrays(it):
        c = zlib.crc32(np.ascontiguousarray(a, dtype="<f8").tobytes(), c)
    return c


def dump(mw) -> dict:
    items = []
    for it in mw.items:
        r = {k: it[k] for k in ("kind", "name", "checked", "saved", "style", "sta_ranges", "src", "part", "db_sample",
                               "derived")
             if k in it}
        if it["kind"] == "PSA":
            r["record"] = it["data"].record
        elif it.get("derived"):
            r["x"], r["y"] = (np.asarray(a, float).tolist() for a in _arrays(it))
        else:
            r["crc"] = _crc(it)
            if it["kind"] == "XRD" and it["data"].meta.get("column_names"):
                r["columns"] = list(it["data"].meta["xy_columns"])
        if it.get("proc"):
            p = dict(it["proc"])
            ref = p.pop("ref", None)  # 기준 시료는 목록 번호로(지운 시료면 이미 안 쓰이므로 뺌)
            n = next((i for i, q in enumerate(mw.items) if q is ref), None)
            r["proc"] = {**p, **({"ref": n} if n is not None else {})}
        items.append(r)
    t = mw.template()
    del t["lines"]  # 선 모양은 시료마다 style 로
    return {"datalab_session": 1, "version": __version__, "items": items, "template": t,
            "bg": mw.bg.isChecked(), **{k: getattr(mw, k).value() for k in _SPINS},
            **{k: getattr(mw, k).currentText() for k in _COMBOS}}


def save(mw, path: str | Path) -> None:
    path = Path(path)
    text = json.dumps(dump(mw), ensure_ascii=False, default=lambda v: v.item())  # numpy 숫자 → 파이썬 숫자
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)  # 쓰다 멈춰도 예전 작업 파일이 안 깨지게


def _item(r: dict, opened: dict) -> dict:
    """저장한 한 줄 → 시료. 못 만들면 예외."""
    from datalab.gui.tabs import derived_data

    it = {k: r[k] for k in ("kind", "name", "checked", "saved", "style", "src", "part", "db_sample", "derived") if k in r}
    if "sta_ranges" in r:
        it["sta_ranges"] = [tuple(v) for v in r["sta_ranges"]]
    if r["kind"] == "PSA":
        it["data"] = psa_io.from_record(r["record"])
        return it
    src = r["src"]
    if src not in opened:
        if not Path(src).is_file():
            raise FileNotFoundError("원본 파일이 없습니다")
        opened[src] = load_any(src)
    kind, data = opened[src]
    if kind != r["kind"]:
        raise ValueError(f"파일 종류가 {r['kind']} 에서 {kind} 로 바뀌었습니다")
    if isinstance(data, list):
        if r["part"] >= len(data):
            raise ValueError("파일 안에 그 곡선이 없습니다")
        data = data[r["part"]]
    if r.get("derived"):
        data = derived_data(kind, data, np.array(r["x"], float), np.array(r["y"], float), r["name"])
    elif r.get("columns") and list(data.meta["xy_columns"]) != r["columns"]:
        from xrdcheck.io import load_pattern

        data = load_pattern(src, columns=tuple(r["columns"]))
    it["data"] = data
    if kind == "XRD":
        it["xrd_result"] = xrd_an.analyze(data)
    return it


def load(mw, path: str | Path, progress=lambda text: None) -> list[str]:
    """작업 파일을 열어 지금 시료 목록을 바꾼다. 돌려줌: 안내할 것(못 연 시료·바뀐 원본). 작업 파일이 아니면 ValueError
    (이때 지금 목록은 그대로)."""
    s = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(s, dict) or "datalab_session" not in s:
        raise ValueError("DataLab 작업 파일이 아닙니다.")
    if s["datalab_session"] != 1:
        raise ValueError("더 새 버전 DataLab 에서 저장한 작업입니다. 프로그램을 업데이트한 뒤 여세요.")
    notes, made, opened = [], [], {}
    for n, r in enumerate(s["items"], 1):
        progress(f"작업 여는 중 {n}/{len(s['items'])}: {r['name']}")
        try:
            it = _item(r, opened)
        except Exception as e:  # 한 시료가 안 열려도 나머지는 열기
            notes.append(f"못 엶 — {r.get('name')}: {e}\n    {r.get('src', '')}")
            made.append(None)
            continue
        if "crc" in r and _crc(it) != r["crc"]:
            notes.append(f"저장한 뒤 원본 값이 바뀜 — {r['name']}: 뺀 점·피크 구간을 확인하세요\n    {r['src']}")
        made.append(it)
    for r, it in zip(s["items"], made):
        if it is not None and r.get("proc"):
            it["proc"] = dict(r["proc"])
            if "ref" in r["proc"]:
                it["proc"]["ref"] = made[r["proc"]["ref"]]
                if it["proc"]["ref"] is None:
                    notes.append(f"기준 시료를 못 열어 기준 빼기가 빠짐 — {it['name']}")
    t = s["template"]
    mw._hold = True  # 다 넣은 뒤 apply_template 에서 한 번만 그림
    try:
        mw.items = [it for it in made if it is not None]
        for it in mw.items:
            if it["kind"] == "XRD" and it.get("proc"):
                try:
                    mw.analyze_processed(it)
                except Exception as e:
                    notes.append(f"처리한 데이터의 XRD 해석 실패(결과 표는 원본 해석) — {it['name']}: {e}")
        mw.mode.setCurrentText(t["mode"])
        mw._fill_list()
        mw.bg.setChecked(bool(s["bg"]))
        for k in _SPINS:
            getattr(mw, k).setValue(s[k])
        for k in _COMBOS:
            getattr(mw, k).setCurrentText(s[k])
    finally:
        mw._hold = False
    mw.apply_template(t)
    return notes
