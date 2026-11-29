"""SEM 사진 해석(analysis/sem.py) 시험.

합성 그림 시험은 항상 돈다. 실제 사진 시험은 samples/sem 에 시험 사진과
ref.json(둘 다 커밋 금지)이 있을 때만 돈다.
"""

import json
import re
from pathlib import Path

import cv2
import numpy as np
import pytest

from datalab.analysis import sem

ROOT = Path(__file__).resolve().parents[1] / "samples" / "sem"


def canvas(h=600, w=800):
    rng = np.random.default_rng(0)
    return np.clip(rng.normal(40, 4, (h, w)), 0, 255).astype(np.uint8)


def blob(img, center, axes, angle=0):
    cv2.ellipse(img, center, axes, angle, 0, 360, 160, -1)


def test_feret_rectangle():
    pts = np.array([[0, 0], [39, 0], [39, 9], [0, 9]])
    a, b, _ = sem.feret(pts)
    assert a == pytest.approx(np.hypot(39, 9) + 1, abs=0.01)
    assert b == pytest.approx(10, abs=0.01)


@pytest.mark.parametrize("texts, um", [
    (["100μm-"], 100), (["50%m"], 50), (["5um"], 5), (["500 nm"], 0.5), (["50mm"], 50), (["1mm"], 1000),  # 50mm 는 50µm 를 잘못 읽은 것
    (["101 um", "10μm"], 10),  # µ 를 1 로 읽은 값은 버리고 다음 시도
    (["wng", "", ""], None),
])
def test_scale_text(monkeypatch, texts, um):
    img = canvas(960, 1280)
    img[940:948, 880:980] = 255  # 눈금 막대 100 픽셀
    seq = iter(texts)
    monkeypatch.setattr(sem, "_read_text", lambda crop: next(seq, ""))
    sc = sem.read_scale(img)
    assert sc["bar_px"] == 100 and sc["bar_um"] == um


def compact():
    """거친 바탕 위 밝은 테두리의 고른 잘린 면(원 두 개) + 음영 있는 안 잘린 입자 하나."""
    rng = np.random.default_rng(3)
    img = np.clip(rng.normal(120, 35, (600, 800)), 0, 255).astype(np.uint8)
    for c, r in (((200, 200), 80), ((520, 300), 50)):
        cv2.circle(img, c, r + 4, 200, -1)
        cv2.circle(img, c, r, 85, -1)
    yy, xx = np.mgrid[:600, :800]
    dist = np.hypot(xx - 250, yy - 450)
    dome = dist < 70
    img[dome] = np.clip(200 - 1.8 * dist[dome] + rng.normal(0, 12, dome.sum()), 0, 255)
    return img


def test_cut_faces():
    parts, pct = sem.find_cut_faces(compact())
    assert len(parts) == 2
    big, small = sorted(parts, key=lambda p: -p["ecd"])
    assert big["ecd"] == pytest.approx(160, rel=0.05)
    assert small["ecd"] == pytest.approx(100, rel=0.06)
    assert big["a"] / big["b"] < 1.08 and big["satellite_of"] is None
    assert pct == pytest.approx(100 * (big["area"] + small["area"]) / 480000)


def test_circles_and_ellipse():
    img = canvas()
    blob(img, (150, 150), (50, 50))
    blob(img, (400, 300), (40, 40))
    blob(img, (620, 420), (60, 30), 30)
    parts, _ = sem.find_particles(img)
    assert len(parts) == 3
    by_x = sorted(parts, key=lambda p: p["cx"])
    for p, d in zip(by_x[:2], (100, 80)):
        assert p["ecd"] == pytest.approx(d, rel=0.03)
        assert p["a"] / p["b"] < 1.05
    e = by_x[2]
    assert e["a"] / e["b"] == pytest.approx(2.0, rel=0.06)
    assert e["angle"] == pytest.approx(30, abs=3)
    assert not any(p["overlap"] or p["satellite_of"] is not None for p in parts)


def test_touching_pair_split():
    img = canvas()
    blob(img, (300, 300), (80, 80))
    blob(img, (300 + 80 + 50, 300), (50, 50))  # 맞닿은 두 입자
    parts, _ = sem.find_particles(img)
    assert len(parts) == 2
    big, small = sorted(parts, key=lambda p: -p["ecd"])
    assert big["ecd"] == pytest.approx(160, rel=0.04)
    assert small["ecd"] == pytest.approx(100, rel=0.06)
    assert small["satellite_of"] is None  # 지름 비 0.62 > 1/4


def test_satellite():
    img = canvas()
    blob(img, (300, 300), (100, 100))
    blob(img, (300 + 100 + 12, 300), (16, 16))  # 지름 32 ≤ 200/4, 큰 입자에 살짝 묻힘
    blob(img, (650, 300), (60, 60))  # 따로 떨어진 입자
    parts, _ = sem.find_particles(img)
    main = [p for p in parts if p["satellite_of"] is None]
    sats = [p for p in parts if p["satellite_of"] is not None]
    assert len(main) == 2 and len(sats) == 1
    big = max(main, key=lambda p: p["ecd"])
    assert sats[0]["satellite_of"] == big["id"] and big["satellites"] == 1
    assert big["a"] / big["b"] < 1.06  # 위성을 떼어 내서 찌그러짐으로 세지 않음
    s = sem.summarize(parts, 0.5)
    assert s["n"] == 2 and s["n_satellite"] == 1
    assert s["satellite_pct"] == pytest.approx(50)
    assert s["size_max"] == pytest.approx(100, rel=0.04)  # 200 px × 0.5 µm
    assert s["min_satellite"] == pytest.approx(sem.MIN_SAT_PX * 0.5)


def test_edge_particles_excluded():
    img = canvas()
    blob(img, (20, 300), (60, 60))  # 왼쪽 가장자리에 걸림
    blob(img, (400, 300), (60, 60))
    parts, _ = sem.find_particles(img)
    assert len(parts) == 1 and parts[0]["cx"] == pytest.approx(400, abs=2)


def test_surface_only_photo_has_no_particles():
    """입자 표면만 찍은 고배율 사진(어두운 배경 없음)은 무늬를 입자로 세지 않는다."""
    rng = np.random.default_rng(1)
    img = cv2.GaussianBlur(rng.normal(140, 25, (600, 800)).astype(np.float32), (0, 0), 3)
    img = np.clip(img, 0, 255).astype(np.uint8)
    parts, _ = sem.find_particles(img)
    assert parts == []


def test_summary_options():
    parts = [{"satellite_of": None, "overlap": False, "satellites": 0, "weight": 1.0,
              "ecd": 10.0, "a": 12.0, "b": 10.0},
             {"satellite_of": None, "overlap": False, "satellites": 0, "weight": 1.0,
              "ecd": 20.0, "a": 26.0, "b": 20.0}]
    s = sem.summarize(parts, None, {"sphericity": "b/a", "size_basis": "a", "min_particles": 2})
    assert s["unit"] == "px" and s["shape_ok"]
    assert s["size_min"] == 12 and s["size_max"] == 26
    assert s["sphericity_mean"] == pytest.approx((10 / 12 + 20 / 26) / 2)
    assert s["distorted_pct"] == pytest.approx(100)  # 1.2, 1.3 모두 ≥ 1.2
    assert sem.summarize(parts, None, {"distorted_ab": 1.25})["distorted_pct"] == pytest.approx(50)


# --- 실제 사진(커밋 안 함) ---
# ref.json: {시료: [PSA D50 µm, 이 엔진의 '입자 15개 이상 사진을 합친 원 등가 지름 중앙값' 기준값]}
# 개수 중앙값과 부피 D50 은 기준이 달라 PSA 대체는 아님 — 굵기 구분용.


def _group(f: Path) -> str:
    return "D2" if f.parent.name == "d2" else "Fe-" + re.search(r"#(\d)", f.name).group(1)


@pytest.mark.skipif(not (ROOT / "ref.json").exists(), reason="시험 사진 없음(samples/sem)")
def test_real_photos_against_reference():
    refs = json.loads((ROOT / "ref.json").read_text(encoding="utf-8"))
    pool = {k: ([], []) for k in refs}
    files = sorted((ROOT / "fe").glob("*.jpg")) + sorted((ROOT / "d2").glob("*.jpg"))
    read = 0
    for f in files:
        r = sem.analyze(f)
        read += r["scale"]["um_per_px"] is not None
        main = [p for p in r["particles"] if p["satellite_of"] is None]
        if r["scale"]["um_per_px"] and len(main) >= 15:
            pool[_group(f)][0].extend(sem.size_of(p) * r["scale"]["um_per_px"] for p in main)
            pool[_group(f)][1].extend(p["weight"] for p in main)
    assert read >= len(files) - 1  # 눈금 59/60 이상
    for k, (psa, ref) in refs.items():
        med = sem._wmedian(np.array(pool[k][0]), np.array(pool[k][1]))
        assert med == pytest.approx(ref, rel=0.05), k  # 엔진이 바뀌면 알림
        assert med == pytest.approx(psa, rel=0.35), k  # PSA 와 크게 어긋나지 않음


def test_manual_edits():
    parts = []
    square = [(10, 10), (50, 10), (50, 50), (10, 50)]
    big = sem.add_particle(parts, square, (200, 200))
    assert 44 <= big["ecd"] <= 48 and big["id"] == 0
    a = np.linspace(0, 2 * np.pi, 8, endpoint=False)
    ring = np.stack([100 + 30 * np.cos(a), 100 + 30 * np.sin(a)], 1)
    assert abs(sem.add_particle(parts, ring, (200, 200), ellipse=True)["ecd"] - 60) < 2
    assert sem.add_particle(parts, [(1, 1), (2, 2)], (200, 200)) is None
    assert sem.add_particle(parts, [(i, i) for i in range(6)], (200, 200), ellipse=True) is None
    sem.add_particle(parts, [(55, 10), (65, 10), (65, 20), (55, 20)], (200, 200))
    assert sem.toggle_satellite(parts, 2) and parts[2]["satellite_of"] == 0 and parts[0]["satellites"] == 1
    sem.delete_particle(parts, 1)
    assert [p["id"] for p in parts] == [0, 1] and parts[1]["satellite_of"] == 0
    sem.delete_particle(parts, 0)
    assert parts[0]["satellite_of"] is None and not sem.toggle_satellite(parts, 0)


def test_touching_cluster_keeps_gap_and_neighbours():
    """붙은 입자들이 둘러싼 검은 빈틈은 배경이고, 원 검출이 놓쳐도 이웃이 큰 입자를 삼키지 않는다."""
    img = canvas()
    centers = [(300, 230), (430, 230), (300, 360), (430, 360)]  # 가운데에 오목한 빈틈
    for c in centers:
        blob(img, c, (68, 68))
    assert not sem.foreground(img)[295, 365]
    parts, _ = sem.find_particles(img)
    assert len(parts) == 4
    ring = canvas()
    cv2.circle(ring, (300, 300), 80, 160, -1)
    cv2.circle(ring, (300, 300), 25, 40, -1)  # 둥근 구멍(기공)은 메움
    assert sem.foreground(ring)[300, 300]


def test_drop_fragments():
    lab = np.zeros((40, 60), np.int32)
    lab[5:20, 5:20] = 1
    lab[5:20, 30:45] = 2
    lab[8:12, 45:48] = 1  # 2번에 붙은 1번의 조각
    lab[30:33, 5:8] = 1   # 혼자 떨어진 조각
    sem._drop_fragments(lab)
    assert (lab[8:12, 45:48] == 2).all() and (lab[30:33, 5:8] == 0).all()
    assert (lab[5:20, 5:20] == 1).all()
