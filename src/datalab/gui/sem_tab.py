"""SEM 탭: 사진 목록 | 입자 윤곽을 겹친 사진 | 입자 표·사진별 요약. 계산은 analysis/sem.py, 이 파일은 화면만.

재는 일은 사진당 수 초라 한 장씩 작업 스레드에서 한다. 크기 기준·구형도 정의·찌그러짐 기준은
저장된 픽셀 값으로 요약만 다시 계산한다.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QListWidget, QPushButton, QSplitter, QTableWidget, QTabWidget, QVBoxLayout, QWidget)

from datalab import updater
from datalab.analysis import sem
from datalab.gui import theme
from datalab.gui.tabs import _copy_table, _fill_table

SIZE_BASES = {"ecd": "원 등가 지름", "mean_ab": "(a+b)/2", "a": "장지름 a", "b": "단지름 b"}
SPHERICITY = ("a/b", "b/a")
COLORS = {"정상": "#3182F6", "찌그러짐": "#A234C7", "겹침": "#FE9800", "위성": "#F04452"}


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


class SemTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.photos: list[dict] = []  # {path, kind, result, error}
        self._worker: _Measure | None = None
        self._stopping = False
        self._mark = None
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
        new = [Path(p) for p in paths if Path(p) not in have]
        if not new:
            return
        first = len(self.photos)
        self.photos += [{"path": p, "kind": sem.guess_kind(p), "result": None, "error": ""} for p in new]
        self.list.blockSignals(True)
        self.list.addItems([""] * len(new))
        self.list.blockSignals(False)
        for i in range(first, len(self.photos)):
            self._label(i)
        self.list.setCurrentRow(first)
        self._fill_summary()
        self._start_next()

    def _selected_rows(self) -> list[int]:
        rows = sorted(self.list.row(it) for it in self.list.selectedItems())
        return rows or ([self.list.currentRow()] if self.list.currentRow() >= 0 else [])

    def remove_selected(self):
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
                p["result"] = None  # 재는 방식이 바뀜 → 다시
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
            state = f"{n}개" + ("" if p["result"]["scale"]["um_per_px"] else " · 눈금 못 읽음")
        item = self.list.item(i)
        item.setText(f"{p['path'].name}  —  {state}")
        item.setToolTip(p["error"] or str(p["path"]))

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
        if self._worker is not None:
            self._worker.wait()

    def _option_changed(self):
        try:
            updater.config_dir().mkdir(parents=True, exist_ok=True)
            (updater.config_dir() / "sem.json").write_text(json.dumps(self.opts()), encoding="utf-8")
        except OSError as e:
            self.mw.status.setText(f"SEM 설정 저장 실패: {e}")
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
        self._mark = None
        if p:
            self.kind.setCurrentText(p["kind"])
            ax = self.fig.add_subplot()
            ax.set_axis_off()
            try:
                ax.imshow(sem.load_gray(p["path"]), cmap="gray", vmin=0, vmax=255)
            except (OSError, ValueError) as e:
                ax.text(0.5, 0.5, str(e), ha="center", transform=ax.transAxes)
            parts = self.particles()
            if parts:
                d = self.opts()["distorted_ab"]
                closed = [np.vstack([q["contour"], q["contour"][:1]]) for q in parts]
                ax.add_collection(LineCollection(closed, colors=[COLORS[state_of(q, d)] for q in parts],
                                                 linewidths=1.0), autolim=False)
                if self.numbers.isChecked():
                    for q in parts:
                        ax.text(q["cx"], q["cy"], str(q["id"] + 1), color="yellow", fontsize=7,
                                ha="center", va="center", clip_on=True)
            if view:
                ax.set_xlim(view[0])
                ax.set_ylim(view[1])
        if not view:
            self.toolbar.update()  # 앞 사진의 확대 기록 버림
        self.canvas.draw_idle()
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
            row = [p["path"].name, p["kind"]]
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
