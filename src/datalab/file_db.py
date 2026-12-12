"""파일 단위 종류(XPS·ICP·인장)의 DB 저장. 이 종류들은 파일 하나가 곧 기록이라 결과 표 값과 원본 사본만 남긴다.

- XPS: 파일 = 시료 하나, 결과 = 원자 %(Survey 합계 100). 성분 면적 비는 시료마다 성분이 달라 「XPS 시료 비교표」에서 봄.
- ICP·인장: 파일 안 시료·시편마다 측정 하나(Store.add_measurement 의 part).
시료 이름은 다른 종류의 자동 저장처럼 「이름 (원본 폴더·파일)」 — 「1」「45」처럼 파일마다 겹치는 이름이 많음.
"""

from __future__ import annotations

from pathlib import Path

from datalab import db
from datalab.analysis import link
from datalab.analysis import xps as xps_an

VERSION = {"XPS": "xps-1", "ICP": "icp-1", "인장": "utm-1"}


def _xps(it: dict, src: Path) -> tuple[str, dict, str | None]:
    if src.suffix.lower() == ".vgd":
        raise ValueError("스캔 하나(.VGD)로는 원자 %를 낼 수 없습니다 — 처리 문서(.vgp)나 엑셀을 열어 저장하세요")
    survey, main, _ = xps_an.read_table(src)
    if not main:
        raise ValueError("원자 %가 든 피크 표가 없습니다")
    # 원소 스캔만 있는 엑셀(_narrow)은 열을 나눔 — 로트 비교표에서 Survey 값과 섞어 평균하지 않게
    unit = "at.%" if survey else "at.%, 원소 스캔"
    name, auto = it["name"].rsplit(" · ", 1)[0], it["data"].sample_name.rsplit(" · ", 1)[0]
    return (f"{name} ({src.parent.name})" if name == auto else name), \
        {f"{el} ({unit})": round(v, 3) for el, v in xps_an.atomic(main).items()}, None


def _icp(it: dict, src: Path) -> tuple[str, dict, str | None]:
    auto = it["name"] == it["data"].sample_name
    return f"{it['name']} ({src.stem})" if auto else it["name"], it["data"].summary, None


def _utm(it: dict, src: Path) -> tuple[str, dict, str | None]:
    d = it["data"]
    auto = it["name"] == d.sample_name  # 시편 「1 _ 3」의 앞쪽이 시료
    group = str(d.meta.get("specimen", "")).split("_")[0].strip()
    return f"{group} ({src.stem})" if auto else it["name"], \
        {k: v for k, v in d.summary.items() if k != "시험일"}, d.summary.get("시험일")


def save(store: db.Store, items: list[dict]) -> tuple[int, int, list[str]]:
    """돌려줌: (새로 넣은 측정, 결과만 바꾼 측정, 저장 못 한 것 안내)."""
    new = upd = 0
    errors, done = [], set()
    for it in items:
        kind, src = it["kind"], Path(it["src"])
        part = None if kind == "XPS" else it["part"]
        if (src, part) in done:  # XPS 는 스캔을 여럿 체크해도 파일 하나
            continue
        done.add((src, part))
        try:
            sample, res, when = {"XPS": _xps, "ICP": _icp, "인장": _utm}[kind](it, src)
            sample = it.get("db_sample") or sample
            # DB 에서 연 사본을 다시 저장할 때는 원래 경로 기록을 사본 경로로 덮지 않음
            meta = None if it.get("db_sample") else {"source_path": str(src)}
            _, is_new = store.add_measurement(src, kind, sample, {k: (v, "") for k, v in res.items()}, VERSION[kind],
                                              when, None, meta, part)
            store.fill_sample(sample, *link.lot_stage(src, sample))
        except Exception as e:  # 깨진 파일·복사 실패 하나가 나머지를 막지 않게
            errors.append(f"{src.name}" + (f" · {it['name']}" if part is not None else "") + f": {e}")
            continue
        new += is_new
        upd += not is_new
    return new, upd, errors
