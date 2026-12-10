"""SEM 탭: 사진 목록 | 입자 윤곽을 겹친 사진 | 입자 표·사진별 요약. 계산은 analysis/sem.py, 이 파일은 화면만.

재는 일은 사진당 수 초라 한 장씩 작업 스레드에서 한다. 크기 기준·구형도 정의·찌그러짐 기준은
저장된 픽셀 값으로 요약만 다시 계산한다.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QInputDialog, QLineEdit, QListWidget, QPushButton, QSplitter, QTableWidget, QTabWidget, QVBoxLayout, QWidget)

from datalab import db, updater
from datalab.analysis import link, sem
from datalab.gui import theme
from datalab.gui.tabs import _copy_table, _fill_table

SIZE_BASES = {"ecd": "원 등가 지름", "mean_ab": "(a+b)/2", "a": "장지름 a", "b": "단지름 b"}
SPHERICITY = ("a/b", "b/a")
COLORS = {"정상": "#3182F6", "찌그러짐": "#A234C7", "겹침": "#FE9800", "위성": "#F04452"}
FIND_LIMIT = 100  # 「DB에서 찾기」가 한 번에 여는 사진 수


def load_settings() -> dict:
    """%APPDATA%\\datalab\\sem.json. 없거나 깨졌으면 기본값."""
    try:
        d = json.loads((updater.config_dir() / "sem.json").read_text(encoding="utf-8"))
        out = {"size_basis": d["size_basis"], "sphericity": d["sphericity"], "distorted_ab": float(d["distorted_ab"])}
    except (OSError, ValueError, TypeError, KeyError):
        return {}
    return out if out["size_basis"] in SIZE_BASES and out["sphericity"] in SPHERICITY else {}


def state_of(p: dict, distorted_ab: float) -> str:
    if p["satellite_of"] is not None:
        return "위성"
    if p["overlap"]:
        return "겹침"
    return "찌그러짐" if p["a"] / p["b"] >= distorted_ab else "정상"


class _Measure(QThread):
    done = Signal(object, object, str)  # 사진 dict, 결과(실패면 None), 오류 글

    def __init__(self, photo: dict, parent=None):
        super().__init__(parent)
        self.photo = photo

    def run(self) -> None:
        try:
            self.done.emit(self.photo, sem.analyze(self.photo["path"], kind=self.photo["kind"]), "")
        except Exception as e:  # 한 장이 실패해도 나머지는 계속
            self.done.emit(self.photo, None, str(e) or type(e).__name__)


def source_of(p: dict) -> str | None:
    """원본 사진 경로(NAS 등). DB 사본(originals)을 연 것이면 저장해 둔 경로를 그대로."""
    path = Path(p["path"])
    copy = path.parent.name == "originals" and len(path.stem) == 64
    return p.get("source") if copy else str(path.absolute())


def save_photo(store, p: dict, sample: str, o: dict):
    r = p["result"]
    um = r["scale"]["um_per_px"]
    s = sem.summarize(r["particles"], um, o)
    size = SIZE_BASES[o["size_basis"]]
    shape = s["shape_ok"]
    results = {"사진 종류": (p["kind"], ""), "µm/픽셀": (um, ""), "입자 수": (s["n"], ""),
               f"최소 {size}": (s.get("size_min"), s["unit"]),
               f"중앙 {size}": (s.get("size_median"), s["unit"]),
               f"최대 {size}": (s.get("size_max"), s["unit"]),
               f"평균 구형도 {o['sphericity']}": (s.get("sphericity_mean") if shape else None, ""),
               "찌그러짐": (s.get("distorted_pct") if shape else None, "%"),
               "위성": (s.get("satellite_pct") if shape and p["kind"] != sem.COMPACT else None, "%"),
               "잘린 면 면적": (r.get("face_pct"), "%"),
               "손 수정": ("예" if r.get("edited") else "아니오", "")}
    meta = {"kind": p["kind"], "scale": r["scale"], "face_pct": r.get("face_pct"),
            "edited": bool(r.get("edited")), "um_manual": p.get("um_manual"), "source_path": source_of(p),
            "particles": r["particles"]}
    store.add_measurement(p["path"], "SEM", sample, results, sem.ANALYSIS_VERSION, meta=meta)


class _Batch(QThread):
    """폴더 아래 사진을 모두 재서 DB에 저장. 이미 저장한 원본은 건너뛰고(옛 해석 버전은 다시 잼) 이어 한다."""

    progress = Signal(str)
    done = Signal(str)

    def __init__(self, folder: Path, db_root: Path, opts: dict, parent=None):
        super().__init__(parent)
        self.folder, self.db_root, self.options = Path(folder), Path(db_root), opts
        self.count: dict[str, int] = {}
        self.message = ""

    def run(self) -> None:
        rows, count = [], {"저장": 0, "이미 있음": 0, "재지 않는 종류": 0, "실패": 0}
        self.count = count
        try:
            self._walk(rows, count)
            message = "일괄 처리 끝" if not self.isInterruptionRequested() else "일괄 처리 중지(다시 돌리면 이어 합니다)"
        except Exception as e:  # DB를 못 여는 등 — 그때까지의 기록은 남김
            message = f"일괄 처리 실패: {e}"
        message += " — " + " · ".join(f"{k} {v}" for k, v in count.items())
        if count["저장"] or count["실패"]:  # 새로 잰 것이 없으면 기록 파일을 만들지 않음(밤마다 자동 실행)
            try:
                self.db_root.mkdir(parents=True, exist_ok=True)
                report = self.db_root / f"SEM_일괄처리_{datetime.now():%Y%m%d_%H%M%S}.csv"
                with open(report, "w", newline="", encoding="utf-8-sig") as fh:  # Excel 에서 한글
                    w = csv.writer(fh)
                    w.writerow(["사진", "결과", "종류", "시료", "입자 수", "µm/픽셀", "오류"])
                    w.writerows(rows)
                message += f" · 기록 {report}"
            except OSError as e:
                message += f" · 기록 파일을 못 씀: {e}"
        self.message = message
        self.done.emit(message)

    def _walk(self, rows: list, count: dict) -> None:
        from datalab.gui.main_window import IMAGE_EXT

        self.progress.emit("일괄 처리: 사진 찾는 중...")
        files = sorted(f for f in self.folder.rglob("*") if f.suffix.lower() in IMAGE_EXT)
        store = db.Store(self.db_root)
        try:
            for i, f in enumerate(files):
                if self.isInterruptionRequested():
                    return
                self.progress.emit(f"일괄 처리 {i + 1}/{len(files)}: {f.name} (저장 {count['저장']} · 실패 {count['실패']})")
                # 종류는 고른 폴더 안의 이름으로만 추정(바깥 폴더 이름에 흔들리지 않게)
                kind = sem.guess_kind(Path(self.folder.name) / f.relative_to(self.folder))
                if kind not in sem.MEASURED_KINDS:
                    count["재지 않는 종류"] += 1
                    rows.append([str(f), "재지 않는 종류", kind, "", "", "", ""])
                    continue
                try:
                    digest = db.sha256(f)
                    if store.up_to_date(digest, sem.ANALYSIS_VERSION):
                        store.fill_source(digest, source_of({"path": f}))  # 손으로 고쳐 둔 것을 덮지 않음
                        count["이미 있음"] += 1
                        continue
                    sample = link.sample_name(f)
                    result = sem.analyze(f, kind=kind)
                    save_photo(store, {"path": f, "kind": kind, "result": result}, sample, self.options)
                    store.fill_sample(sample, *link.lot_stage(f, sample))
                    count["저장"] += 1
                    um = result["scale"]["um_per_px"]
                    rows.append([str(f), "저장", kind, sample, sem.summarize(result["particles"], um)["n"],
                                 um or "눈금 못 읽음", ""])
                except Exception as e:  # 한 장이 실패해도 나머지는 계속
                    count["실패"] += 1
                    rows.append([str(f), "실패", kind, "", "", "", str(e) or type(e).__name__])
        finally:
            store.close()


def export_path() -> Path | None:
    """「AI 오피스로 내보내기」로 마지막에 고른 위치(없으면 None)."""
    try:
        return Path((updater.config_dir() / "sem_export.txt").read_text(encoding="utf-8").strip())
    except OSError:
        return None


def auto_run(folder: str | Path, db_root: Path = db.DATA_DIR) -> int:
    """`DataLab.exe --sem-auto <폴더>`(작업 스케줄러): 창 없이 새 사진만 재서 저장하고, 새로 저장한 것이 있거나
    내보낸 파일이 없으면 마지막 위치로 내보낸다. 결과는 SEM_자동처리.log 에 한 줄. 돌려줌: 0 정상, 1 실패."""
    o = {k: sem.DEFAULTS[k] for k in ("size_basis", "sphericity", "distorted_ab")}
    o.update(load_settings())
    b = _Batch(Path(folder), db_root, o)
    b.run()  # 스레드를 띄우지 않고 이 자리에서
    line, ok = b.message, not b.message.startswith("일괄 처리 실패")
    out = export_path()
    if ok and out and (b.count.get("저장") or not out.exists()):
        try:
            store = db.Store(db_root)
            try:
                line += f" · 내보냄 {store.export(out)}줄 {out}"
            finally:
                store.close()
        except (OSError, sqlite3.Error) as e:
            line, ok = line + f" · 내보내기 실패: {e}", False
    elif not out:
        line += " · 내보낼 위치 없음(SEM 탭 「AI 오피스로 내보내기」를 한 번 하세요)"
    try:
        db_root.mkdir(parents=True, exist_ok=True)
        with open(db_root / "SEM_자동처리.log", "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M} {folder} — {line}\n")
    except OSError:
        ok = False
    return 0 if ok else 1


class SemTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.photos: list[dict] = []  # {path, name, sha, kind, result, error}
        self._find: float | None = None  # 찾는 중인 크기(µm)
        self._worker: _Measure | None = None
        self._batch: _Batch | None = None
        self._stopping = False
        self._mark = None
        self._mode = ""  # 사진을 눌러 고치는 중: "add"(입자 추가) | "scale"(눈금 입력)
        self._points: list[tuple[float, float]] = []
        self._pick_line = None
        self._shape = (0, 0)  # 보고 있는 사진의 (높이, 너비)
        opts = {**sem.DEFAULTS, **load_settings()}

        open_b = theme.primary(QPushButton("사진 열기..."))
        open_b.clicked.connect(self.open_dialog)
        folder_b = QPushButton("폴더 열기...")
        folder_b.clicked.connect(self.folder_dialog)
        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.list.setToolTip("Ctrl·Shift 클릭이나 Ctrl+A 로 여러 장을 고르면 사진 종류를 한 번에 바꾸거나 지울 수 있습니다.")
        self.list.currentRowChanged.connect(lambda _: self.show_photo())
        self.kind = QComboBox()
        self.kind.addItems(list(sem.KINDS))
        self.kind.setToolTip("이름으로 추정한 값(바꾸면 고른 사진 모두에 적용). 성형체 단면: 잘린 평평한 입자 면만 잽니다. "
                             "벌크 단면·기타는 아직 재지 않습니다. 단면의 크기는 실제 지름보다 작습니다.")
        self.kind.textActivated.connect(self.set_kind)
        self.basis = QComboBox()
        for k, v in SIZE_BASES.items():
            self.basis.addItem(v, k)
        self.basis.setCurrentIndex(self.basis.findData(opts["size_basis"]))
        self.sph = QComboBox()
        self.sph.addItems(list(SPHERICITY))
        self.sph.setCurrentText(opts["sphericity"])
        self.sph.setToolTip("a/b: 1이 완전한 구, 클수록 찌그러짐. b/a: 1이 완전한 구, 작을수록 찌그러짐.")
        self.dist = QDoubleSpinBox()
        self.dist.setRange(1.01, 3)
        self.dist.setSingleStep(0.05)
        self.dist.setValue(opts["distorted_ab"])
        self.dist.setToolTip("장지름/단지름이 이 값 이상이면 찌그러진 입자(구형도를 b/a로 봐도 같은 기준)")
        self.basis.currentIndexChanged.connect(lambda _: self._option_changed())
        self.sph.currentTextChanged.connect(lambda _: self._option_changed())
        self.dist.valueChanged.connect(lambda _: self._option_changed())
        self.numbers = QCheckBox("입자 번호 표시")
        self.numbers.toggled.connect(lambda _: self.show_photo(keep_view=True))

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setSpacing(10)
        lv.addWidget(theme.section("SEM 사진"))
        lv.addWidget(open_b)
        lv.addWidget(folder_b)
        lv.addWidget(self.list, 1)
        form = QFormLayout()
        form.addRow("사진 종류", self.kind)
        form.addRow("크기 기준", self.basis)
        form.addRow("구형도", self.sph)
        form.addRow("찌그러짐 a/b ≥", self.dist)
        form.addRow(self.numbers)
        lv.addLayout(form)
        self.batch_b = QPushButton("폴더 일괄 처리...")
        self.batch_b.setToolTip("폴더(하위 포함)의 사진을 모두 재서 바로 DB에 저장합니다. 화면 목록에는 올리지 않습니다. "
                                "중지했다가 다시 돌리면 이어 합니다.")
        self.batch_b.clicked.connect(lambda _: self.toggle_batch())
        lv.addWidget(self.batch_b)
        save_b = QPushButton("고른 사진 DB에 저장")
        save_b.setToolTip("원본·입자 윤곽·손 수정을 저장합니다(Ctrl+D). 같은 사진을 다시 열면 저장한 것을 불러옵니다.")
        save_b.clicked.connect(lambda _: self.save_db())
        lv.addWidget(save_b)
        self.find_um = QDoubleSpinBox()
        self.find_um.setRange(0.1, 100000)
        self.find_um.setValue(30)
        self.find_um.setSuffix(" µm")
        self.find_um.setToolTip("크기 기준으로 이 값 ±10 % 인 입자가 있는 사진을 DB에서 찾습니다.")
        find_b = QPushButton("DB에서 찾기")
        find_b.clicked.connect(lambda _: self.find_db())
        find_row = QHBoxLayout()
        find_row.addWidget(self.find_um, 1)
        find_row.addWidget(find_b)
        lv.addLayout(find_row)
        self.find_sections = QCheckBox("단면 사진도 찾기")
        self.find_sections.setToolTip("단면의 크기는 잘린 면이라 실제 지름보다 작습니다.")
        lv.addWidget(self.find_sections)
        psa_b = QPushButton("PSA 겹쳐 보기...")
        psa_b.setToolTip("고른 분말 겉모습 사진의 입자 크기를 PSA 뷰어의 분포 곡선과 겹쳐 봅니다.")
        psa_b.clicked.connect(lambda _: self.show_psa())
        lv.addWidget(psa_b)
        export_b = QPushButton("AI 오피스로 내보내기...")
        export_b.setToolTip("DB에 저장한 SEM 사진 결과 전체를 CSV 한 파일로 씁니다. AI 오피스 분석 대장이 이 파일을 읽어 "
                            "Claude 커넥터에서 검색되게 합니다. 고른 위치는 기억합니다.")
        export_b.clicked.connect(lambda _: self.export_db())
        lv.addWidget(export_b)
        lv.addWidget(theme.hint("파랑 정상 · 보라 찌그러짐 · 주황 겹침(형상 통계 제외) · 빨강 위성. "
                                "사진에서 입자를 누르면 표에서 골라집니다. 사진 가장자리에 걸린 것은 재지 않습니다."))
        theme.card(left)

        self.fig = Figure(layout="constrained")
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.mpl_connect("button_press_event", self._clicked)
        top = QWidget()
        tv = QVBoxLayout(top)
        self.toolbar = theme.ToolBar(self.canvas, top)
        tv.addWidget(self.toolbar)
        bar = QHBoxLayout()
        self.add_b = QPushButton("입자 추가")
        self.add_b.setToolTip("테두리를 따라 3점 이상 누르고 오른쪽 클릭(또는 두 번 누르기)으로 마칩니다. "
                              "분말은 5점 이상이면 타원으로 맞춥니다. 다시 누르면 취소.")
        self.del_b = QPushButton("입자 삭제")
        self.del_b.setToolTip("고른 입자를 뺍니다(Delete 키).")
        self.overlap_b = QPushButton("겹침 바꾸기")
        self.sat_b = QPushButton("위성 바꾸기")
        self.sat_b.setToolTip("위성이면 풀고, 아니면 가장 가까운 입자의 위성으로 표시합니다.")
        self.scale_b = QPushButton("눈금 직접 입력")
        self.scale_b.setToolTip("눈금 막대의 양끝을 한 번씩 누른 뒤 길이(µm)를 넣습니다.")
        for b, mode in ((self.add_b, "add"), (self.scale_b, "scale")):
            b.setCheckable(True)
            b.clicked.connect(lambda on, m=mode: self.set_mode(m if on else ""))
        self.del_b.clicked.connect(lambda _: self.delete_particle())
        self.overlap_b.clicked.connect(lambda _: self.toggle_overlap())
        self.sat_b.clicked.connect(lambda _: self.toggle_satellite())
        for b in (self.add_b, self.del_b, self.overlap_b, self.sat_b, self.scale_b):
            bar.addWidget(b)
        bar.addStretch(1)
        tv.addLayout(bar)
        tv.addWidget(self.canvas, 1)
        theme.card(top, 12)

        self.particle_table, self.summary_table = QTableWidget(), QTableWidget()
        for t in (self.particle_table, self.summary_table):
            t.verticalHeader().setVisible(False)
            t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.particle_table.itemSelectionChanged.connect(self._highlight)
        self.tables = QTabWidget()
        self.tables.setObjectName("segTabs")
        self.tables.addTab(self.particle_table, "입자")
        self.tables.addTab(self.summary_table, "사진별 요약")
        copy = QPushButton("보이는 표 복사(Excel 붙여넣기)")
        copy.clicked.connect(self.copy_table)
        bottom = QWidget()
        bv = QVBoxLayout(bottom)
        bv.addWidget(self.tables, 1)
        bv.addWidget(copy)
        theme.card(bottom)

        right = QSplitter(Qt.Orientation.Vertical)
        right.setHandleWidth(12)
        right.addWidget(top)
        right.addWidget(bottom)
        right.setSizes([520, 260])
        split = QSplitter()
        split.setHandleWidth(12)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([300, 1000])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 8)
        lay.addWidget(split)

    def opts(self) -> dict:
        return {"size_basis": self.basis.currentData(), "sphericity": self.sph.currentText(),
                "distorted_ab": round(self.dist.value(), 2)}

    def current(self) -> dict | None:
        i = self.list.currentRow()
        return self.photos[i] if 0 <= i < len(self.photos) else None

    # ------------------------------------------------------------ 파일
    def open_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "SEM 사진 열기", "",
                                                "사진 (*.jpg *.jpeg *.png *.tif *.tiff *.bmp)")
        self.add_paths(paths)

    def folder_dialog(self):
        from datalab.gui.main_window import IMAGE_EXT

        d = QFileDialog.getExistingDirectory(self, "SEM 사진 폴더(하위 폴더 포함)")
        if d:
            self.add_paths(sorted(f for f in Path(d).rglob("*") if f.suffix.lower() in IMAGE_EXT))

    def add_paths(self, paths):
        have = {p["path"] for p in self.photos}
        new = list(dict.fromkeys(Path(p) for p in paths if Path(p) not in have))
        if not new:
            return
        first = len(self.photos)
        self.photos += [self._new_photo(p) for p in new]
        self.list.blockSignals(True)
        self.list.addItems([""] * len(new))
        self.list.blockSignals(False)
        for i in range(first, len(self.photos)):
            self._label(i)
        self.list.setCurrentRow(first)
        self._fill_summary()
        self._start_next()

    def _db_root(self) -> Path:
        return Path(getattr(self.mw, "db_root", db.DATA_DIR))

    def _new_photo(self, path: Path) -> dict:
        """DB에 저장해 둔 사진(원본 SHA256 같음)이면 다시 재지 않고 저장한 결과·수정을 불러온다."""
        photo = {"path": path, "name": path.name, "sha": None, "kind": sem.guess_kind(path),
                 "result": None, "error": ""}
        if not (self._db_root() / "datalab.sqlite").exists():
            return photo
        try:
            photo["sha"] = db.sha256(path)
            store = db.Store(self._db_root())
            try:
                saved = store.sem_saved(photo["sha"])
            finally:
                store.close()
            if saved:
                meta = saved[0]["meta"]
                photo.update(result=sem.from_saved(meta), kind=meta["kind"], name=saved[0]["file_name"], saved=True,
                             um_manual=meta.get("um_manual"), source=meta.get("source_path"))
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as e:
            self.mw.status.setText(f"SEM 저장본을 못 읽어 다시 잽니다: {path.name} — {e}")
        return photo

    # ------------------------------------------------------------ DB
    def unsaved(self) -> list[dict]:
        """다 쟀는데 DB에 저장하지 않은 사진. shortcut: 저장 뒤 손 수정한 것은 저장한 것으로 봄."""
        return [p for p in self.photos if p["result"] and p["kind"] in sem.MEASURED_KINDS and not p.get("saved")]

    def save_db(self, todo: list | None = None) -> int:
        """고른 사진(todo 를 주면 그 사진) 중 다 잰 것을 저장. 시료 이름은 사진 폴더 이름(한 폴더면 물어봄). 돌려줌: 저장한 수."""
        todo = todo if isinstance(todo, list) else [self.photos[i] for i in self._selected_rows()]
        todo = [p for p in todo if p["result"] and p["kind"] in sem.MEASURED_KINDS]
        if not todo:
            self.mw.status.setText("다 잰 사진을 목록에서 고르세요.")
            return 0
        folders = {p["path"].parent.name for p in todo}
        name = None
        if len(folders) == 1:
            name, ok = QInputDialog.getText(self, "DB에 저장", f"사진 {len(todo)}장을 저장할 시료 이름",
                                            QLineEdit.EchoMode.Normal, folders.pop())
            if not ok or not name.strip():
                return 0
        saved = 0
        try:
            store = db.Store(self._db_root())
            try:
                for p in todo:
                    sample = (name or p["path"].parent.name).strip()
                    save_photo(store, p, sample, self.opts())
                    p["sha"] = db.sha256(p["path"])
                    p["saved"] = True
                    store.fill_sample(sample, *link.lot_stage(p["path"], sample))
                    saved += 1
            finally:
                store.close()
        except (OSError, sqlite3.Error) as e:
            self.mw.status.setText(f"SEM 저장 실패({saved}/{len(todo)}장 저장됨): {e}")
            return saved
        self.mw.status.setText(f"SEM 사진 {saved}장을 DB에 저장했습니다.")
        return saved

    def export_db(self, path: str | None = None) -> int:
        """DB의 SEM 결과 전체를 CSV로(AI 오피스 분석 대장용). 돌려줌: 줄 수(취소·실패 -1)."""
        memo = updater.config_dir() / "sem_export.txt"
        if path is None:
            try:
                last = memo.read_text(encoding="utf-8").strip()
            except OSError:
                last = str(self._db_root() / "SEM_결과.csv")
            path, _ = QFileDialog.getSaveFileName(self, "AI 오피스용 SEM 결과 CSV", last, "CSV (*.csv)")
            if not path:
                return -1
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)  # 사진 수천 장이면 10초쯤 걸림
        try:
            store = db.Store(self._db_root())
            try:
                n = store.export(path)
            finally:
                store.close()
                QApplication.restoreOverrideCursor()
            memo.parent.mkdir(parents=True, exist_ok=True)
            memo.write_text(path, encoding="utf-8")
        except (OSError, sqlite3.Error) as e:
            self.mw.status.setText(f"SEM 결과 내보내기 실패: {e}")
            return -1
        self.mw.status.setText(f"SEM 사진 {n}장 결과를 {path} 에 썼습니다.")
        return n

    def show_psa(self, library: Path = link.PSA_LIBRARY):
        """고른 분말 겉모습 사진(눈금 있는 것)의 입자 크기를 모아 PSA 겹쳐 보기 창을 연다."""
        from datalab.gui.psa_dialog import PsaDialog

        todo = [p for p in (self.photos[i] for i in self._selected_rows())
                if p["result"] and p["kind"] == sem.MEASURED_KINDS[0] and p["result"]["scale"]["um_per_px"]]
        basis = self.opts()["size_basis"]
        sizes = np.array([sem.size_of(q, basis) * p["result"]["scale"]["um_per_px"]
                          for p in todo for q in p["result"]["particles"] if q["satellite_of"] is None])
        if not len(sizes):
            self.mw.status.setText("눈금까지 읽은 분말 겉모습 사진을 목록에서 고르세요(Ctrl+A 로 여러 장).")
            return None
        name = todo[0]["path"].parent.name
        try:  # DB에 저장한 사진이면 그 시료 이름
            if todo[0]["sha"] and (self._db_root() / "datalab.sqlite").exists():
                store = db.Store(self._db_root())
                try:
                    saved = store.sem_saved(todo[0]["sha"])
                finally:
                    store.close()
                name = saved[0]["sample"] if saved else name
        except (OSError, sqlite3.Error, ValueError) as e:
            self.mw.status.setText(f"저장한 시료 이름을 못 읽었습니다: {e}")
        self._psa = PsaDialog(self, self._db_root(), name, [p["path"] for p in todo], sizes, SIZE_BASES[basis], library)
        self._psa.show()
        return self._psa

    def toggle_batch(self, folder: str | None = None):
        if self._batch is not None:
            self._batch.requestInterruption()
            self.batch_b.setEnabled(False)  # 지금 장을 마치면 멈춤
            return
        folder = folder or QFileDialog.getExistingDirectory(self, "일괄 처리할 SEM 사진 폴더(하위 폴더 포함)")
        if not folder:
            return
        self._batch = _Batch(Path(folder), self._db_root(), self.opts(), self)
        self._batch.progress.connect(self.mw.status.setText)
        self._batch.done.connect(self.mw.status.setText)
        self._batch.finished.connect(self._batch_finished)
        self.batch_b.setText("일괄 처리 중지")
        self._batch.start()

    def _batch_finished(self):
        self._batch.deleteLater()
        self._batch = None
        self.batch_b.setText("폴더 일괄 처리...")
        self.batch_b.setEnabled(True)

    def find_db(self) -> int:
        """크기가 비슷한 입자가 있는 저장 사진을 입자 수 순으로 목록에 열고 그 입자를 표시. 돌려줌: 사진 수."""
        size, basis = self.find_um.value(), self.opts()["size_basis"]
        kinds = sem.MEASURED_KINDS if self.find_sections.isChecked() else sem.MEASURED_KINDS[:1]
        found = []
        try:
            if (self._db_root() / "datalab.sqlite").exists():
                store = db.Store(self._db_root())
                try:
                    # shortcut: 저장 사진을 모두 읽어 거름 — 수천 장이 되면(NAS 일괄 처리) 입자 표를 따로 둠
                    for row in store.sem_saved():
                        m = row["meta"]
                        if m["kind"] in kinds:
                            r = sem.from_saved(m)
                            n = len(sem.near_size(r["particles"], r["scale"]["um_per_px"], size, basis))
                            if n:
                                found.append((n, row))
                finally:
                    store.close()
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as e:
            self.mw.status.setText(f"SEM 검색 실패: {e}")
            return 0
        found.sort(key=lambda f: -f[0])
        total, found = len(found), found[:FIND_LIMIT]
        self._find = size if found else None
        have = {p["sha"] for p in self.photos if p["sha"]}
        self.add_paths([row["path"] for _, row in found if row["sha"] not in have and row["path"].exists()])
        for i in range(len(self.photos)):
            self._label(i)
        if found:
            first = next((i for i, p in enumerate(self.photos) if p["sha"] == found[0][1]["sha"]), -1)
            if first >= 0:
                self.list.setCurrentRow(first)
        self.show_photo()
        self.mw.status.setText(f"{size:g} µm ±10 % 입자가 있는 저장 사진 {total}장"
                               + (f" — 입자 많은 {len(found)}장만 엶" if total > len(found) else ""))
        return len(found)

    def _hits(self, p: dict) -> list[int]:
        if self._find is None or not p["result"] or p["kind"] not in sem.MEASURED_KINDS:
            return []
        r = p["result"]
        return sem.near_size(r["particles"], r["scale"]["um_per_px"], self._find, self.opts()["size_basis"])

    def _selected_rows(self) -> list[int]:
        rows = sorted(self.list.row(it) for it in self.list.selectedItems())
        return rows or ([self.list.currentRow()] if self.list.currentRow() >= 0 else [])

    def remove_selected(self):
        # Delete 키: 목록이 아닌 곳에서 입자를 골랐으면 그 입자만. 손으로 고친 사진은 목록에서만 지움
        if not self.list.hasFocus():
            if self._selected_particle() is not None:
                self.delete_particle()
                return
            p = self.current()
            if p and p["result"] and p["result"].get("edited"):
                self.mw.status.setText("손으로 고친 사진은 왼쪽 목록에서 고르고 Delete 를 눌러야 지워집니다.")
                return
        rows = self._selected_rows()
        self.list.blockSignals(True)
        for i in reversed(rows):
            self.photos.pop(i)
            self.list.takeItem(i)
        self.list.blockSignals(False)
        self.show_photo()
        self._fill_summary()

    def set_kind(self, kind: str):
        for i in self._selected_rows():
            p = self.photos[i]
            p["kind"] = kind
            if kind in sem.MEASURED_KINDS and p["result"] and not self._fits(p, p["result"]):
                # 재는 방식이 바뀜 → 다시. 손으로 고친 것이 남도록 앞 결과는 넣어 둠
                p.setdefault("stash", {})[p["result"].get("face_pct") is not None] = p["result"]
                p["result"] = None
            if kind in sem.MEASURED_KINDS and p["result"] is None:
                p["result"] = p.get("stash", {}).get(kind == sem.COMPACT)
            p["error"] = ""
            self._label(i)
        self.show_photo()
        self._fill_summary()
        self._start_next()

    @staticmethod
    def _fits(p: dict, result: dict) -> bool:
        """결과를 낸 방식(입자 / 잘린 면)이 지금 사진 종류와 맞는가."""
        return (result.get("face_pct") is not None) == (p["kind"] == sem.COMPACT)

    def _label(self, i: int):
        p = self.photos[i]
        if p["kind"] not in sem.MEASURED_KINDS:
            state = p["kind"]
        elif p["error"]:
            state = "실패"
        elif p["result"] is None:
            state = "대기"
        else:
            n = sem.summarize(p["result"]["particles"], None)["n"]
            state = (f"{n}개" + ("" if p["result"]["scale"]["um_per_px"] else " · 눈금 못 읽음")
                     + (" · 수정됨" if p["result"].get("edited") else ""))
            if self._hits(p):
                state += f" · {self._find:g}µm 부근 {len(self._hits(p))}개"
        item = self.list.item(i)
        item.setText(f"{p['name']}  —  {state}")
        item.setToolTip(p["error"] or source_of(p) or str(p["path"]))

    # ------------------------------------------------------------ 측정
    def _start_next(self):
        if self._stopping or self._worker is not None:
            return
        todo = [p for p in self.photos
                if p["result"] is None and not p["error"] and p["kind"] in sem.MEASURED_KINDS]
        if not todo:
            return
        cur = self.current()
        photo = cur if any(cur is p for p in todo) else todo[0]  # 보고 있는 사진부터
        self.mw.status.setText(f"SEM 재는 중: {photo['path'].name} (남은 사진 {len(todo)}장)")
        self._worker = _Measure(photo, self)
        self._worker.done.connect(self._measured)
        self._worker.finished.connect(self._worker_finished)
        self._worker.start()

    def _measured(self, photo: dict, result, error: str):
        if result and photo["kind"] in sem.MEASURED_KINDS and not self._fits(photo, result):
            return  # 재는 동안 종류를 바꿈 → 버리고 다시
        photo["result"], photo["error"] = result, error
        if result and photo.get("um_manual"):
            result["scale"]["um_per_px"], result["edited"] = photo["um_manual"], True
        i = next((i for i, p in enumerate(self.photos) if p is photo), None)
        if i is None:  # 재는 동안 지운 사진
            return
        self._label(i)
        if i == self.list.currentRow():
            self.show_photo()
        self._fill_summary()

    def _worker_finished(self):
        self._worker.deleteLater()
        self._worker = None
        self.mw.status.setText("SEM 측정 끝")
        self._start_next()

    def stop(self):
        """창을 닫을 때: 지금 재는 한 장만 마치고 멈춤."""
        self._stopping = True
        if self._batch is not None:
            self._batch.requestInterruption()
            self._batch.wait()
        if self._worker is not None:
            self._worker.wait()

    def _option_changed(self):
        try:
            updater.config_dir().mkdir(parents=True, exist_ok=True)
            (updater.config_dir() / "sem.json").write_text(json.dumps(self.opts()), encoding="utf-8")
        except OSError as e:
            self.mw.status.setText(f"SEM 설정 저장 실패: {e}")
        for i in range(len(self.photos)):  # 크기 기준이 바뀌면 찾은 입자 수도 바뀜
            self._label(i)
        self.show_photo(keep_view=True)
        self._fill_summary()

    # ------------------------------------------------------------ 손으로 고치기
    def set_mode(self, mode: str):
        """사진 누르기의 뜻을 바꿈. 빈 글이면 입자 고르기."""
        p = self.current()
        if mode and not (p and p["result"] and p["kind"] in sem.MEASURED_KINDS):
            mode = ""
            self.mw.status.setText("다 잰 사진에서만 고칠 수 있습니다.")
        self._mode, self._points = mode, []
        self.add_b.setChecked(mode == "add")
        self.scale_b.setChecked(mode == "scale")
        if mode:
            self.mw.status.setText(("입자 테두리를 따라 누르고 오른쪽 클릭으로 마치세요." if mode == "add"
                                    else "눈금 막대의 왼쪽 끝과 오른쪽 끝을 누르세요.")
                                   + " 확대·이동 도구가 켜져 있으면 꺼야 점이 찍힙니다.")
        self._draw_points()

    def _draw_points(self):
        if self._pick_line is not None:
            self._pick_line.remove()
            self._pick_line = None
        if self._points and self.fig.axes:
            x, y = zip(*self._points)
            self._pick_line = self.fig.axes[0].plot(x, y, "o-", color="#00E676", markersize=4, linewidth=1,
                                                    scalex=False, scaley=False)[0]
        self.canvas.draw_idle()

    def _pick(self, e):
        finish = self._mode == "add" and (e.button == 3 or e.dblclick)
        if not finish:
            if e.button != 1:
                return
            self._points.append((float(e.xdata), float(e.ydata)))
            self._draw_points()
            if self._mode == "scale" and len(self._points) == 2:
                self._ask_scale()
            return
        p = self.current()
        r = p["result"]
        shape = self._measured_shape(r)
        new = sem.add_particle(r["particles"], self._points, shape, ellipse=p["kind"] != sem.COMPACT)
        if new is None:
            self.mw.status.setText("점을 3개 이상, 면적이 있게 찍어야 합니다.")
            return
        self._add_face_area(r, new["area"])
        self.set_mode("")
        self._edited()
        self.particle_table.selectRow(new["id"])

    def _measured_shape(self, r: dict) -> tuple[int, int]:
        """정보 띠를 뺀 (높이, 너비)."""
        return r["scale"]["y0"] or self._shape[0], self._shape[1]

    def _add_face_area(self, r: dict, area: int):
        if r.get("face_pct") is not None:
            h, w = self._measured_shape(r)
            r["face_pct"] = min(100.0, max(0.0, r["face_pct"] + 100.0 * area / (h * w)))

    def _ask_scale(self):
        (x1, y1), (x2, y2) = self._points
        px = float(np.hypot(x2 - x1, y2 - y1))
        p = self.current()
        self.set_mode("")
        if px < 5:
            self.mw.status.setText("두 점이 너무 가깝습니다. 막대 양끝을 눌러 주세요.")
            return
        um, ok = QInputDialog.getDouble(self, "눈금 직접 입력", f"누른 두 점({px:.0f}픽셀)의 길이 (µm)",
                                        p["result"]["scale"].get("bar_um") or 50.0, 0.001, 100000.0, 3)
        if not ok:
            return
        p["um_manual"] = um / px
        for r in (p["result"], *p.get("stash", {}).values()):
            r["scale"]["um_per_px"], r["edited"] = um / px, True
        self._edited()

    def _selected_particle(self) -> int | None:
        rows = self.particle_table.selectionModel().selectedRows()
        return rows[0].row() if rows and rows[0].row() < len(self.particles()) else None

    def _target(self) -> int | None:
        i = self._selected_particle()
        if i is None:
            self.mw.status.setText("사진이나 표에서 입자를 먼저 고르세요.")
        return i

    def delete_particle(self):
        i = self._target()
        if i is None:
            return
        r = self.current()["result"]
        gone = sem.delete_particle(r["particles"], i)
        self._add_face_area(r, -gone["area"])
        self._edited()

    def toggle_overlap(self):
        def change(parts, i):
            if parts[i]["satellite_of"] is not None:
                return False
            parts[i]["overlap"] = not parts[i]["overlap"]
            return True
        self._toggle(change, "위성은 겹침으로 바꿀 수 없습니다.")

    def toggle_satellite(self):
        self._toggle(sem.toggle_satellite, "위성을 붙일 다른 입자가 없습니다.")

    def _toggle(self, change, refused: str):
        i = self._target()
        if i is None:
            return
        if self.current()["kind"] == sem.COMPACT:
            self.mw.status.setText("성형체 단면에는 겹침·위성이 없습니다.")
        elif not change(self.particles(), i):
            self.mw.status.setText(refused)
        else:
            self._edited()
            self.particle_table.selectRow(i)

    def _edited(self):
        self.current()["result"]["edited"] = True
        self._label(self.list.currentRow())
        self.show_photo(keep_view=True)
        self._fill_summary()

    # ------------------------------------------------------------ 표시
    def particles(self) -> list[dict]:
        p = self.current()
        if not p or not p["result"] or p["kind"] not in sem.MEASURED_KINDS:
            return []
        return p["result"]["particles"]

    def show_photo(self, keep_view: bool = False):
        p = self.current()
        view = (self.fig.axes[0].get_xlim(), self.fig.axes[0].get_ylim()) if keep_view and self.fig.axes else None
        self.fig.clear()
        self._mark = self._pick_line = None
        if not keep_view:
            self.set_mode("")  # 다른 사진·종류로 바뀜
        if p:
            self.kind.setCurrentText(p["kind"])
            ax = self.fig.add_subplot()
            ax.set_axis_off()
            try:
                gray = sem.load_gray(p["path"])
                self._shape = gray.shape
                ax.imshow(gray, cmap="gray", vmin=0, vmax=255)
            except (OSError, ValueError) as e:
                ax.text(0.5, 0.5, str(e), ha="center", transform=ax.transAxes)
            parts = self.particles()
            if parts:
                d = self.opts()["distorted_ab"]
                closed = [np.vstack([q["contour"], q["contour"][:1]]) for q in parts]
                ax.add_collection(LineCollection(closed, colors=[COLORS[state_of(q, d)] for q in parts],
                                                 linewidths=1.0), autolim=False)
                hits = self._hits(p)
                if hits:  # 찾는 크기의 입자는 굵은 노랑
                    ax.add_collection(LineCollection([closed[i] for i in hits], colors="#FFD600",
                                                     linewidths=3.0), autolim=False)
                if self.numbers.isChecked():
                    for q in parts:
                        ax.text(q["cx"], q["cy"], str(q["id"] + 1), color="yellow", fontsize=7,
                                ha="center", va="center", clip_on=True)
            if view:
                ax.set_xlim(view[0])
                ax.set_ylim(view[1])
        if not view:
            self.toolbar.update()  # 앞 사진의 확대 기록 버림
        self._draw_points()
        self._fill_particles()

    def _fill_particles(self):
        p, parts, o = self.current(), self.particles(), self.opts()
        scale = p["result"]["scale"]["um_per_px"] if parts else None
        s, u = scale or 1.0, "µm" if scale or not parts else "px"
        rows = [[q["id"] + 1, f"{q['ecd'] * s:.2f}", f"{q['a'] * s:.2f}", f"{q['b'] * s:.2f}",
                 f"{sem.sphericity(q, o['sphericity']):.3f}",
                 "-" if p["kind"] == sem.COMPACT else
                 q["satellites"] if q["satellite_of"] is None else f"→ {q['satellite_of'] + 1}번",
                 state_of(q, o["distorted_ab"])] for q in parts]
        self.particle_table.blockSignals(True)
        self.particle_table.clearSelection()
        _fill_table(self.particle_table, ["번호", f"원 등가 지름 ({u})", f"a ({u})", f"b ({u})",
                                          f"구형도 {o['sphericity']}", "위성", "상태"], rows)
        self.particle_table.blockSignals(False)

    def summary_rows(self) -> list[list]:
        """사진마다 한 줄. 형상 통계 입자가 적으면(고배율) 형상 값은 '-'."""
        o, rows = self.opts(), []
        for p in self.photos:
            r = p["result"]
            row = [p["name"], p["kind"] + (" · 수정됨" if r and r.get("edited") else "")]
            if not r or p["kind"] not in sem.MEASURED_KINDS:
                rows.append(row + ["실패" if p["error"] else ""] + [""] * 9)
                continue
            um = r["scale"]["um_per_px"]
            s = sem.summarize(r["particles"], um, o)

            def f(key, digits=2, ok=True):
                return f"{s[key]:.{digits}f}" if ok and key in s else "-"
            shape = s["shape_ok"]
            rows.append(row + [f"{um:.4f}" if um else "-", s["unit"], s["n"], f("size_min"), f("size_median"),
                               f("size_max"), f("sphericity_mean", 3, shape),
                               f("distorted_pct", 1, shape),
                               f("satellite_pct", 1, shape and p["kind"] != sem.COMPACT),
                               f"{r['face_pct']:.1f}" if p["kind"] == sem.COMPACT else "-"])
        return rows

    def _fill_summary(self):
        o = self.opts()
        size = SIZE_BASES[o["size_basis"]]
        _fill_table(self.summary_table, ["사진", "종류", "µm/픽셀", "단위", "입자 수", f"최소 {size}", f"중앙 {size}",
                                         f"최대 {size}", f"평균 구형도 {o['sphericity']}", "찌그러짐 %", "위성 %", "잘린 면 면적 %"],
                    self.summary_rows())

    def copy_table(self):
        _copy_table(self.tables.currentWidget())
        self.mw.status.setText("표를 복사했습니다.")

    def _clicked(self, e):
        if e.inaxes is None or self.toolbar.mode:  # 확대·이동 중에는 고르지 않음
            return
        if self._mode:
            self._pick(e)
            return
        parts = self.particles()
        hits = [i for i, q in enumerate(parts)
                if cv2.pointPolygonTest(q["contour"].astype(np.float32), (e.xdata, e.ydata), False) >= 0]
        if hits:
            self.tables.setCurrentWidget(self.particle_table)
            self.particle_table.selectRow(min(hits, key=lambda i: parts[i]["area"]))

    def _highlight(self):
        if self._mark is not None:
            self._mark.remove()
            self._mark = None
        rows = self.particle_table.selectionModel().selectedRows()
        parts = self.particles()
        if rows and rows[0].row() < len(parts) and self.fig.axes:
            c = parts[rows[0].row()]["contour"]
            c = np.vstack([c, c[:1]])
            self._mark = self.fig.axes[0].plot(c[:, 0], c[:, 1], color="#00E5FF", linewidth=2.5,
                                               scalex=False, scaley=False)[0]
        self.canvas.draw_idle()
