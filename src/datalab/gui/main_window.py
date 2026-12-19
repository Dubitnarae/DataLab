"""메인 창: 시료 목록 | 그래프 | 옵션·결과."""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QImage, QKeySequence
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QProgressDialog, QPushButton,
                               QScrollArea, QSplitter, QTableWidget, QTabWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from datalab import __author__, __version__
from datalab import db, updater
from datalab.analysis import process as proc_an
from datalab.analysis import sta as sta_an
from datalab.analysis import vsm as vsm_an
from datalab.analysis import xrd as xrd_an
from datalab.io import curve as curve_io
from datalab.io import lcr as lcr_io
from datalab.io import load_any
from datalab.io import psa as psa_io
from datalab.gui import theme
from datalab.gui.update_worker import UpdateCheckWorker, UpdateDownloadWorker
from datalab.plot import figures

APP_TITLE = "DataLab"
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".dm3"}  # SEM 탭에서 엶(.dm3 은 그래프 탭 TEM 에도)
FILE_DB = {"XPS", "ICP", "인장"}  # 사용자가 Ctrl+D 로 시킬 때만 DB 에 저장(닫을 때 묻지 않음 — 원본 파일이 곧 기록)
NO_DB = {"PSA", *curve_io.KINDS}  # 닫을 때 DB 저장을 묻지 않는 종류. FILE_DB 말고는 DB 에 안 넣음
OPEN_FILTER = ("데이터·SEM·TEM 사진·작업 (*.dlab *.csv *.txt *.dat *.xy *.xrdml *.rasx *.xlsx *.xls *.vgd *.vgp *.dm3 *.jpg *.jpeg *.png *.tif *.tiff *.bmp)"
               ";;모든 파일 (*)")
TEMPLATE_DIR = Path.home() / "Documents" / "DataLab_Data" / "templates"  # CLAUDE.md: 사용자 데이터는 문서\DataLab_Data
SESSION_DIR = Path.home() / "Documents" / "DataLab_Data" / "sessions"
SAVE_FILTER = "PNG 600 dpi (*.png);;SVG 벡터 (*.svg);;PDF 벡터 (*.pdf);;EPS 벡터 (*.eps);;TIFF 600 dpi (*.tif)"
BATCH_EXT = {"PNG 600 dpi": ".png", "SVG 벡터": ".svg", "PDF 벡터": ".pdf", "EPS 벡터": ".eps", "TIFF 600 dpi": ".tif"}


def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.5g}"
    return str(v)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_TITLE} v{__version__} — 개발자 {__author__}")
        self.resize(1400, 820)
        self.setAcceptDrops(True)
        self.items: list[dict] = []  # {kind, name, data, xrd_result}
        self.fig = None

        # 왼쪽: 종류 + 시료 목록(체크한 것만 겹쳐 그림)
        self.mode = QComboBox()
        self.mode.addItems(["VSM", "XRD", "STA", "PSA", "LCR", *curve_io.KINDS])
        for i, tip in enumerate(curve_io.KINDS.values(), 5):
            self.mode.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)
        self.mode.currentTextChanged.connect(self._reset_axes)  # VSM·XRD 축 범위가 전혀 달라 종류를 바꾸면 비운다
        self.mode.currentTextChanged.connect(self._fill_list)
        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.list.setToolTip("체크한 시료만 그림. 두 번 누르면 그래프 표시 이름을 바꿉니다.")
        self.list.itemChanged.connect(self._item_changed)
        self.list.itemSelectionChanged.connect(self._load_line)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setSpacing(10)
        lv.addWidget(theme.section("시료"))
        lv.addWidget(self.mode)
        lv.addWidget(self.list)
        up, down = QPushButton("▲ 위로"), QPushButton("▼ 아래로")
        up.setToolTip("그리는 순서 = 범례 순서 = 색 순서(Origin Layer Contents 순서)")
        up.clicked.connect(lambda: self.move_selected(-1))
        down.clicked.connect(lambda: self.move_selected(1))
        lv.addWidget(self._row(up, down))
        theme.card(left)

        # 가운데: 그래프(프리셋 크기 그대로 — 화면과 저장이 같다)
        self.plot_box = QWidget()
        self.plot_layout = QVBoxLayout(self.plot_box)
        self.plot_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scroll_in = QScrollArea()
        scroll_in.setWidgetResizable(True)
        scroll_in.setWidget(self.plot_box)
        scroll = QWidget()
        QVBoxLayout(scroll).addWidget(scroll_in)
        theme.card(scroll, 8)

        # 오른쪽: 옵션·결과
        self.style = QComboBox()
        self.style.addItems(list(figures.STYLES))
        self.font = QComboBox()
        self.font.addItems(figures.FONTS)
        self.bw = QCheckBox("흑백 출판(검정 + 선 모양으로 구분)")
        self.bw.setToolTip("선 색을 모두 검정으로, 시료마다 실선·파선·점선·일점쇄선. 직접 고른 색은 그대로 둡니다.")
        self.layout_box = QComboBox()
        self.layout_box.addItems(list(figures.LAYOUTS))
        self.layout_box.setToolTip("패널이 여럿이면 체크한 시료를 차례대로 나눠 그림. 그래프 편집 탭에서 시료별 패널을 정할 수 있습니다.")
        self.inset = QCheckBox("원점 확대 인셋")
        self.inset.setChecked(True)
        self.inset_w = self._spin(0, 1e6, 0, "자동", 1)
        self.h_unit = QComboBox()
        self.h_unit.addItems(["Oe", "kA/m"])
        self.offset = self._spin(-1e4, 1e4, 0, "", 0.01)
        self.bg = QCheckBox("고자장 배경 기울기 빼기")
        self.bg.setToolTip("홀더·반자성·상자성 배경(직선 χH)을 빼고 Ms·Hc를 다시 계산합니다. 기울기는 결과 표에 나옵니다.")
        self.bg_frac = self._spin(10, 99, 70, "", 5)
        self.bg_frac.setSuffix(" %")
        self.bg_frac.setToolTip("|H|가 H 최대의 이 비율 이상인 점으로 기울기를 맞춤")
        self.vsm_y = QComboBox()
        self.vsm_y.addItems(["M", "dM/dH"])
        self.vsm_y.setToolTip("dM/dH: 스위칭 자장 분포(SFD). 인셋은 그리지 않습니다.")
        self.smooth = self._spin(0, 101, 0, "없음", 2)
        self.smooth.setDecimals(0)
        self.smooth.setSuffix(" 점")
        self.smooth.setToolTip("dM/dH 평활화: M을 이 점 수로 이동평균한 뒤 미분(잡음이 많아 뾰족할 때). 결과 표 값은 바뀌지 않음")
        self.wf = self._spin(0, 5, 0, "", 0.1)
        self.wf_mode = QComboBox()
        self.wf_mode.addItems(figures.OFFSET_MODES)
        self.wf_mode.setToolTip("일정 간격: 시료마다 같은 높이씩. 누적: 앞 곡선 꼭대기 위로(겹치지 않게, Origin Offset Cumulative)")
        self.norm = QCheckBox("최댓값 1로 정규화")
        self.norm.setChecked(True)
        self.sta_y = QComboBox()
        self.sta_y.addItems(["DSC + TG", "DSC", "TG", "DTG"])
        self.sta_y.setToolTip("DSC + TG: 무게(%)를 같은 색 파선으로 오른쪽 Y축에. DTG: 무게를 시간으로 미분(%/min)")
        self.sta_ranges = QLineEdit()
        self.sta_ranges.setPlaceholderText("예: 400-463, 522-567")
        self.sta_ranges.setToolTip("목록에서 고른 시료의 DSC 피크 적분 구간(°C, 쉼표로 여러 개). 양 끝을 잇는 직선이 기준선"
                                   "(NETZSCH Proteus Complex Peak 과 같음). 그래프 툴바 좌표로 끝 온도를 읽으세요.")
        self.sta_ranges.editingFinished.connect(lambda: self._set_ranges(self._selected_items()))
        sta_all = QPushButton("체크한 시료 모두에")
        sta_all.setToolTip("이 구간을 체크한 시료 모두에 넣음")
        sta_all.clicked.connect(lambda: self._set_ranges(self.checked()))
        self.sta_dir = QComboBox()
        self.sta_dir.addItems(["발열", "흡열"])
        sta_auto = QPushButton("자동 찾기")
        sta_auto.setToolTip("체크한 시료마다 피크 구간 후보를 찾아 넣음(그래프 빗금을 보고 칸에서 고치세요). "
                            "실측 보고서 피크의 약 90 %를 찾고, 헛잡는 것은 파일당 0.5개 안팎. 흡열은 녹음 등")
        sta_auto.clicked.connect(lambda: self.auto_ranges(self.checked()))
        self.sta_ref = QComboBox()
        self.sta_ref.setToolTip("완전 비정질 기준 시료(같은 조성). 고르면 결과 표에 비정질 분율 = 결정화 ΣΔH ÷ 기준 ΣΔH × 100")
        self.sta_ref.currentTextChanged.connect(lambda _: self.redraw())
        self.sta_wf = self._spin(0, 100, 0, "없음", 0.5)
        self.sta_wf.setToolTip("DSC 곡선을 시료 순서대로 이 값(mW/mg)씩 위로 띄워 겹치지 않게")
        self.sta_wf.valueChanged.connect(lambda _: self.redraw())
        self.psa_y = QComboBox()
        self.psa_y.addItems(["빈도 (%)", "누적 (%)"])
        self.psa_y.setToolTip("빈도: 구간별 부피 %(PSA 뷰어 막대와 같은 값을 선으로). 누적: 그 크기까지 부피 %")
        self.lcr_y = QComboBox()
        self.lcr_y.addItems(list(lcr_io.COLUMNS))
        self.lcr_y.setToolTip("LCR Logger 복소 투자율 CSV 의 어느 열을 세로축으로 그릴지")
        self.err =QCheckBox("오차 막대(XRD √counts · VSM 셋째 열)")
        self.err.setToolTip("XRD는 계수 통계 오차 √counts, VSM은 숫자 3열 텍스트의 셋째 열이 있을 때만")
        for w in (self.style, self.font, self.h_unit, self.layout_box, self.vsm_y, self.wf_mode, self.sta_y,
                  self.psa_y, self.lcr_y):
            w.currentTextChanged.connect(lambda _: self.redraw())
        for w in (self.inset, self.norm, self.bw, self.bg, self.err):
            w.toggled.connect(lambda _: self.redraw())
        for w in (self.inset_w, self.offset, self.wf, self.bg_frac, self.smooth):
            w.valueChanged.connect(lambda _: self.redraw())
        form = QFormLayout()
        form.addRow("스타일", self.style)
        form.addRow("글꼴", self.font)
        form.addRow(self.bw)
        form.addRow("배치", self.layout_box)
        form.addRow(self.err)
        start = form.rowCount()
        form.addRow(theme.section("VSM"))
        form.addRow(self.inset)
        form.addRow("인셋 H 반폭", self.inset_w)
        form.addRow("H 표시 단위", self.h_unit)
        form.addRow("자장 오프셋 보정(Oe)", self.offset)
        form.addRow(self.bg)
        form.addRow("배경 맞춤 |H| ≥", self.bg_frac)
        form.addRow("세로축", self._row(self.vsm_y, QLabel("평활화"), self.smooth))
        vsm_end = form.rowCount()
        form.addRow(theme.section("XRD"))
        form.addRow(self.norm)
        form.addRow("세로 띄우기(waterfall)", self._row(self.wf, self.wf_mode))
        xrd_end = form.rowCount()
        form.addRow(theme.section("STA (DSC·TG)"))
        form.addRow("세로축", self.sta_y)
        form.addRow("피크 구간 (°C)", self.sta_ranges)
        form.addRow("", sta_all)
        form.addRow("피크 자동 찾기", self._row(self.sta_dir, sta_auto))
        form.addRow("비정질 기준 시료", self.sta_ref)
        form.addRow("세로 띄우기 (mW/mg)", self.sta_wf)
        from PySide6.QtWidgets import QSpinBox
        self.kis_n = QSpinBox()
        self.kis_n.setRange(1, 9)
        self.kis_n.setPrefix("발열 피크 ")
        self.kis_n.setToolTip("온도 순서로 몇 번째 발열 피크로 계산할지(1 = 1차 결정화)")
        kis = QPushButton("Kissinger 계산")
        kis.setToolTip("체크한 시료(같은 조성, 승온 속도만 다르게 3개 이상)의 피크 온도로 활성화 에너지 Ea")
        kis.clicked.connect(self.kissinger)
        form.addRow("활성화 에너지", self._row(self.kis_n, kis))
        sta_end = form.rowCount()
        form.addRow(theme.section("PSA (입도)"))
        form.addRow("세로축", self.psa_y)
        psa_end = form.rowCount()
        form.addRow(theme.section("LCR (투자율)"))
        form.addRow("세로축", self.lcr_y)
        self._opt_form = form
        self._mode_rows = {"VSM": range(start, vsm_end), "XRD": range(vsm_end, xrd_end),
                           "STA": range(xrd_end, sta_end), "PSA": range(sta_end, psa_end),
                           "LCR": range(psa_end, form.rowCount()), **{k: range(0) for k in curve_io.KINDS}}
        self.mode.currentTextChanged.connect(self._show_mode_rows)
        self._show_mode_rows(self.mode.currentText())
        edit = QFormLayout()
        self._edit_panel(edit)
        self.table = QTableWidget()
        copy = QPushButton("결과 표 복사(Excel 붙여넣기)")
        copy.clicked.connect(self.copy_table)
        opts = QWidget()
        ov = QVBoxLayout(opts)
        tabs = QTabWidget()
        tabs.setObjectName("segTabs")
        for lay, title in ((form, "옵션"), (edit, "그래프 편집")):
            page = QWidget()
            page.setLayout(lay)
            lay.setContentsMargins(2, 12, 16, 4)  # 오른쪽은 세로 스크롤바 자리
            sc = QScrollArea()  # 옵션이 길어 창이 작으면 잘림 → 스크롤
            sc.setWidgetResizable(True)
            sc.setWidget(page)
            tabs.addTab(sc, title)
        ov.addWidget(tabs)
        theme.card(opts)
        res = QWidget()
        resv = QVBoxLayout(res)
        resv.setSpacing(10)
        resv.addWidget(theme.section("결과"))
        resv.addWidget(self.table, 1)
        resv.addWidget(copy)
        theme.card(res)
        right = QSplitter(Qt.Orientation.Vertical)
        right.setHandleWidth(12)
        right.addWidget(opts)
        right.addWidget(res)
        right.setSizes([520, 300])

        split = QSplitter()
        split.setHandleWidth(12)
        for w in (left, scroll, right):
            split.addWidget(w)
        split.setSizes([220, 760, 440])
        self.status = QLabel()
        self.statusBar().addWidget(self.status, 1)
        # 맨 위 탭(LCR Logger 와 같은 구성): 그래프 | Origin 해석 메뉴에 해당하는 탭들
        from datalab.gui.alloy_tab import AlloyTab
        from datalab.gui.sem_tab import SemTab
        from datalab.gui.tabs import PeakFitTab, ProcessTab, SatFitTab, SheetTab

        self.main_tabs = QTabWidget()
        self.main_tabs.setObjectName("mainTabs")
        self.process_tab, self.peak_tab = ProcessTab(self), PeakFitTab(self)
        self.sat_tab, self.sheet_tab = SatFitTab(self), SheetTab(self)
        self.sem_tab, self.alloy_tab = SemTab(self), AlloyTab(self)
        split.setContentsMargins(16, 12, 16, 8)  # 카드가 창 끝에 붙지 않게(다른 탭은 tabs._layout 에서 같은 여백)
        for tab, title in ((split, "그래프"), (self.sem_tab, "SEM"), (self.process_tab, "데이터 처리"), (self.peak_tab, "피크 피팅"),
                           (self.sat_tab, "자기 포화 피팅"), (self.sheet_tab, "워크시트"), (self.alloy_tab, "합금 조성")):
            self.main_tabs.addTab(tab, title)
        self.main_tabs.currentChanged.connect(lambda i: getattr(self.main_tabs.widget(i), "refresh", lambda: None)())
        self.setCentralWidget(self.main_tabs)
        theme.roomy(self)
        self._menus()
        self.redraw()
        self._update_check = self._update_dl = None
        if updater.install_dir():  # exe로 실행할 때만 시작 시 조용히 확인(개발·테스트에서는 네트워크 안 씀)
            QTimer.singleShot(2000, lambda: self.check_updates(silent=True))

    def _edit_panel(self, form: QFormLayout):
        """그래프 편집(Origin Format › Axes·Plot). 빈 칸·0은 자동."""
        form.addRow(QLabel("빈 칸·0 = 자동"))
        # 패널별 축(Origin 레이어마다 Axis 대화 상자): 0 = 모든 패널 기본, i = 패널 i 따로
        self._axes_store: dict[int, dict] = {}
        self.ax_target = QComboBox()
        self.ax_target.addItems(["모든 패널"] + [f"패널 {i} 따로" for i in range(1, 10)])
        self.ax_target.setToolTip("패널을 고르고 값을 바꾸면 그 패널만 바뀝니다. 「따로 설정 지우기」로 모든 패널 값으로 돌아감")
        self.ax_target.currentIndexChanged.connect(self._target_changed)
        clear_t = QPushButton("따로 설정 지우기")
        clear_t.clicked.connect(self._clear_target)
        form.addRow("축 설정 대상", self._row(self.ax_target, clear_t))
        self.ax_w = {}
        for a in "xy":
            w = {"min": QLineEdit(), "max": QLineEdit(), "step": self._spin(0, 1e9, 0, "자동", 1),
                 "log": QCheckBox("로그"), "title": QLineEdit()}
            w["min"].setPlaceholderText("최소")
            w["max"].setPlaceholderText("최대")
            w["title"].setPlaceholderText("기본 (수식: $M_s$, $\\mu_0H$)")
            w["title"].setToolTip("$...$ 안은 수식(위첨자 ^, 아래첨자 _, \\mu 등). 수식과 한글을 함께 쓰면 그 제목은 맑은 고딕으로 나옵니다.")
            for k in ("min", "max", "title"):
                w[k].editingFinished.connect(self.redraw)
            w["step"].valueChanged.connect(lambda _: self.redraw())
            w["log"].toggled.connect(lambda _: self.redraw())
            form.addRow(f"{a.upper()} 범위", self._row(w["min"], QLabel("~"), w["max"]))
            form.addRow(f"{a.upper()} 눈금 간격", self._row(w["step"], w["log"]))
            form.addRow(f"{a.upper()} 축 제목", w["title"])
            self.ax_w[a] = w
        self.y2title = QLineEdit()
        self.y2title.setPlaceholderText("기본(왼쪽과 같음)")
        self.y2title.editingFinished.connect(self.redraw)
        form.addRow("오른쪽 Y 축 제목", self.y2title)
        self.legend = QComboBox()
        self.legend.addItems(list(figures.LEGEND_LOC))
        self.legend.currentTextChanged.connect(lambda _: self.redraw())
        self.legend_rev = QCheckBox("순서 뒤집기")
        self.legend_rev.setToolTip("범례를 아래에서 위로. 시료 순서 자체는 왼쪽 목록 ▲▼로 바꿉니다")
        self.legend_rev.toggled.connect(lambda _: self.redraw())
        form.addRow("범례", self._row(self.legend, self.legend_rev))
        # 주석(Origin Text·Arrow 도구)
        self.notes: list[dict] = []
        self.note_box = QComboBox()
        add_n, del_n = QPushButton("추가..."), QPushButton("지우기")
        add_n.clicked.connect(self.add_note_dialog)
        del_n.clicked.connect(self.remove_note)
        form.addRow("주석·화살표", self._row(self.note_box, add_n, del_n))
        # 선택 시료 선 모양 — 시료 dict의 "style"에 저장
        self.color_btn = QPushButton("색")
        self.color_btn.clicked.connect(self._pick_color)
        self.lw = self._spin(0, 10, 0, "기본", 0.25)
        self.marker = QComboBox()
        self.marker.addItems(list(figures.MARKERS))
        self.lw.valueChanged.connect(lambda v: self._set_line(lw=v))
        self.marker.currentTextChanged.connect(lambda t: self._set_line(marker=figures.MARKERS[t]))
        reset = QPushButton("기본")
        reset.clicked.connect(lambda: self._set_line(color=None, lw=0, marker="", reload=True))
        form.addRow("선택 시료 선", self._row(self.color_btn, self.lw, self.marker, reset))
        self.panel = QComboBox()
        self.panel.addItems(["패널 자동"] + [f"패널 {i}" for i in range(1, 10)])
        self.panel.currentIndexChanged.connect(lambda i: self._set_line(panel=i))
        self.right = QCheckBox("오른쪽 Y축")
        self.right.setToolTip("Double-Y: 눈금이 다른 시료를 같은 패널 오른쪽 축에 그림")
        self.right.toggled.connect(lambda v: self._set_line(right=v))
        form.addRow("선택 시료 위치", self._row(self.panel, self.right))

    @staticmethod
    def _row(*widgets) -> QWidget:
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        for w in widgets:
            h.addWidget(w)
        return box

    def _axes_opts(self) -> dict:
        """편집 칸에 지금 보이는 값(대상 패널 것)."""
        o = {"legend": self.legend.currentText(), "y2title": self.y2title.text(), "legend_rev": self.legend_rev.isChecked()}
        for a, w in self.ax_w.items():
            for k in ("min", "max"):
                try:
                    o[a + k] = float(w[k].text())
                except ValueError:
                    o[a + k] = None
            o.update({a + "step": w["step"].value(), a + "log": w["log"].isChecked(), a + "title": w["title"].text()})
        return o

    @staticmethod
    def _default_opts() -> dict:
        o = {"legend": "자동", "y2title": "", "legend_rev": False}
        for a in "xy":
            o.update({a + "min": None, a + "max": None, a + "step": 0, a + "log": False, a + "title": ""})
        return o

    def _load_axes(self, o: dict):
        """편집 칸에 o 값을 넣는다(다시 그리지 않음)."""
        o = {**self._default_opts(), **o}
        ws = [self.legend, self.y2title, self.legend_rev] + [w[k] for w in self.ax_w.values() for k in w]
        for w in ws:
            w.blockSignals(True)
        try:
            for a, w in self.ax_w.items():
                for k in ("min", "max"):
                    w[k].setText("" if o[a + k] is None else f"{float(o[a + k]):.12g}")
                w["step"].setValue(float(o[a + "step"] or 0))
                w["log"].setChecked(bool(o[a + "log"]))
                w["title"].setText(str(o[a + "title"] or ""))
            self.y2title.setText(str(o["y2title"] or ""))
            self.legend.setCurrentText(o["legend"] if o["legend"] in figures.LEGEND_LOC else "자동")
            self.legend_rev.setChecked(bool(o["legend_rev"]))
        finally:
            for w in ws:
                w.blockSignals(False)

    def _sync_axes(self):
        """칸 값을 대상(모든 패널·패널 i)에 기록. 패널 i는 모든 패널 값과 다를 때만 따로 저장(보기만 해서는 안 생김)."""
        t, cur = self.ax_target.currentIndex(), self._axes_opts()
        base = self._axes_store.get(0) or self._default_opts()
        if t == 0 or cur != (self._axes_store.get(t) or base):
            self._axes_store[t] = cur

    def _target_changed(self, i: int):
        self._load_axes(self._axes_store.get(i) or self._axes_store.get(0) or {})

    def _clear_target(self):
        t = self.ax_target.currentIndex()
        if t:
            self._axes_store.pop(t, None)
            self._target_changed(t)
            self.redraw()

    def axes_for(self, panel: int) -> dict:
        """패널 번호(1부터)에 쓸 축 값."""
        return self._axes_store.get(panel) or self._axes_store.get(0) or self._default_opts()

    # ------------------------------------------------------------ 주석
    def add_note(self, text: str, x: float, y: float, tx=None, ty=None, panel: int = 1):
        self.notes.append({"text": text, "x": x, "y": y, "tx": tx, "ty": ty, "panel": panel})
        self._fill_notes()
        self.redraw()

    def remove_note(self):
        i = self.note_box.currentIndex()
        if 0 <= i < len(self.notes):
            del self.notes[i]
            self._fill_notes()
            self.redraw()

    def _fill_notes(self):
        self.note_box.clear()
        self.note_box.addItems([f"{n['text']} @({n['x']:g}, {n['y']:g})" + (" →" if n.get("tx") is not None else "")
                                for n in self.notes])

    def add_note_dialog(self):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QSpinBox

        dlg = QDialog(self)
        dlg.setWindowTitle("주석 추가")
        f = QFormLayout(dlg)
        text, x, y, tx, ty = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        tx.setPlaceholderText("비우면 화살표 없음")
        ty.setPlaceholderText("비우면 화살표 없음")
        panel = QSpinBox()
        panel.setRange(1, 9)
        f.addRow("글 ($수식$ 가능)", text)
        f.addRow("가리킬 X · Y (데이터 좌표)", self._row(x, y))
        f.addRow("글 놓을 X · Y (화살표)", self._row(tx, ty))
        f.addRow("패널", panel)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            px, py = float(x.text()), float(y.text())
            atx = float(tx.text()) if tx.text().strip() else None
            aty = float(ty.text()) if ty.text().strip() else None
        except ValueError:
            QMessageBox.warning(self, "주석", "X·Y는 숫자로 넣으세요.")
            return
        if text.text().strip():
            self.add_note(text.text(), px, py, atx, aty, panel.value())

    # ------------------------------------------------------------ 그래프 템플릿(Origin Save Template·Copy Format)
    def template(self) -> dict:
        """지금 그래프 모양. 자장 오프셋은 측정 보정값이라 넣지 않는다. lines는 체크한 시료 순서대로."""
        self._sync_axes()
        o = self.axes_for(0)
        return {"datalab_template": 1, "mode": self.mode.currentText(), "style": self.style.currentText(),
                "font": self.font.currentText(), "bw": self.bw.isChecked(), "layout": self.layout_box.currentText(), "inset": self.inset.isChecked(),
                "inset_w": self.inset_w.value(), "h_unit": self.h_unit.currentText(), "vsm_y": self.vsm_y.currentText(), "smooth": self.smooth.value(),
                "sta_y": self.sta_y.currentText(),
                "norm": self.norm.isChecked(), "wf": self.wf.value(), "wf_mode": self.wf_mode.currentText(), "err": self.err.isChecked(),
                "legend": o["legend"], "y2title": o["y2title"], "legend_rev": o["legend_rev"],
                "axes": {a: {k: o[a + k] for k in ("min", "max", "step", "log", "title")} for a in "xy"},
                "panel_axes": {str(i): v for i, v in self._axes_store.items() if i},
                "notes": [dict(n) for n in self.notes],
                "lines": [dict(it.get("style", {})) for it in self.checked()]}

    def apply_template(self, t: dict):
        """template() 값을 화면에 넣고 한 번만 다시 그림. 모르는 값(다른 버전·손으로 고친 파일)은 건너뜀."""
        if not isinstance(t, dict) or t.get("datalab_template") != 1:
            raise ValueError("DataLab 그래프 템플릿 파일이 아닙니다.")
        self._hold = True
        try:
            if t.get("mode") in ("VSM", "XRD", "STA", "PSA", "LCR", *curve_io.KINDS):
                self.mode.setCurrentText(t["mode"])  # 축 값을 비우므로 먼저
            for box, key, opts in ((self.style, "style", figures.STYLES), (self.font, "font", figures.FONTS),
                                   (self.layout_box, "layout", figures.LAYOUTS),
                                   (self.h_unit, "h_unit", ("Oe", "kA/m")), (self.vsm_y, "vsm_y", ("M", "dM/dH")),
                                   (self.sta_y, "sta_y", ("DSC + TG", "DSC", "TG", "DTG")),
                                   (self.wf_mode, "wf_mode", figures.OFFSET_MODES)):
                if t.get(key) in opts:
                    box.setCurrentText(t[key])
            for chk, key in ((self.inset, "inset"), (self.norm, "norm"), (self.bw, "bw"), (self.err, "err")):
                if key in t:
                    chk.setChecked(bool(t[key]))
            for spin, key in ((self.inset_w, "inset_w"), (self.wf, "wf"), (self.smooth, "smooth")):
                if isinstance(t.get(key), (int, float)):
                    spin.setValue(t[key])
            base = {"legend": t.get("legend") if t.get("legend") in figures.LEGEND_LOC else "자동",
                    "y2title": str(t.get("y2title") or ""), "legend_rev": bool(t.get("legend_rev"))}
            for a in "xy":
                v = (t.get("axes") or {}).get(a) or {}
                for k in ("min", "max"):
                    base[a + k] = None if v.get(k) is None else float(v[k])
                base.update({a + "step": float(v.get("step") or 0), a + "log": bool(v.get("log")),
                             a + "title": str(v.get("title") or "")})
            self._axes_store = {0: base}
            for k, v in (t.get("panel_axes") or {}).items():
                if str(k).isdigit() and 1 <= int(k) <= 9 and isinstance(v, dict):
                    self._axes_store[int(k)] = {**self._default_opts(), **{a: b for a, b in v.items()
                                                                           if a in self._default_opts()}}
            self.ax_target.blockSignals(True)
            self.ax_target.setCurrentIndex(0)
            self.ax_target.blockSignals(False)
            self._load_axes(base)
            self.notes = [{k: n.get(k) for k in ("text", "x", "y", "tx", "ty", "panel")} for n in t.get("notes") or []
                          if isinstance(n, dict) and n.get("text") and isinstance(n.get("x"), (int, float))
                          and isinstance(n.get("y"), (int, float))]
            self._fill_notes()
            keys =("color", "lw", "marker", "panel", "right")
            for it, st in zip(self.checked(), t.get("lines") or []):
                if isinstance(st, dict):
                    it["style"] = {k: st[k] for k in keys if k in st}
                    if it["style"].get("marker") not in figures.MARKERS.values():
                        it["style"].pop("marker", None)  # _load_line이 목록에 없는 기호면 멈춤
        finally:
            self._hold = False
        self._load_line()
        self.redraw()

    def save_template(self):
        TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, "그래프 템플릿 저장", str(TEMPLATE_DIR / "그래프.json"),
                                              "그래프 템플릿 (*.json)")
        if path:
            Path(path).write_text(json.dumps(self.template(), ensure_ascii=False, indent=1), encoding="utf-8")
            self.status.setText(f"템플릿 저장: {path}")

    def load_template(self):
        path, _ = QFileDialog.getOpenFileName(self, "그래프 템플릿 불러오기", str(TEMPLATE_DIR), "그래프 템플릿 (*.json)")
        if not path:
            return
        try:
            self.apply_template(json.loads(Path(path).read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError, AttributeError) as e:
            self.redraw()  # 중간까지 들어간 값이라도 화면과 그래프를 맞춤
            QMessageBox.warning(self, "템플릿 불러오기 실패", f"{path}\n{e}")
            return
        self.status.setText(f"템플릿 적용: {Path(path).name}")

    # ------------------------------------------------------------ 작업 저장·이어 하기
    def save_session(self, path: str | None = None) -> bool:
        from datalab.gui import session

        if not self.items:
            self.status.setText("저장할 그래프 시료가 없습니다.")
            return False
        if not isinstance(path, str):  # 메뉴 triggered 는 bool 을 넘김
            SESSION_DIR.mkdir(parents=True, exist_ok=True)
            path, _ = QFileDialog.getSaveFileName(self, "작업 저장", getattr(self, "_session", None)
                                                  or str(SESSION_DIR / "작업.dlab"), "DataLab 작업 (*.dlab)")
            if not path:
                return False
        try:
            session.save(self, path)
        except OSError as e:
            QMessageBox.warning(self, "작업 저장 실패", f"{path}\n{e}")
            return False
        self._session = path
        self.status.setText(f"작업 저장: {path} (원본 데이터는 안 담김 — 원본 파일을 지우거나 옮기지 마세요)")
        return True

    def open_session(self, path: str | None = None) -> bool:
        from datalab.gui import session

        if not isinstance(path, str):
            path, _ = QFileDialog.getOpenFileName(self, "작업 열기", str(SESSION_DIR), "DataLab 작업 (*.dlab)")
            if not path:
                return False
        if self.items and self.isVisible() and QMessageBox.question(
                self, "작업 열기", f"그래프 탭의 지금 시료 {len(self.items)}개를 목록에서 빼고 작업을 엽니다.\n"
                "지금 작업이 필요하면 「아니요」를 누르고 먼저 저장하세요. 계속할까요?") != QMessageBox.StandardButton.Yes:
            return False

        def progress(text: str):
            self.status.setText(text)
            QApplication.processEvents()

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            notes = session.load(self, path, progress)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
            notes = None
            error = f"{path}\n{type(e).__name__}: {e}"
        finally:
            QApplication.restoreOverrideCursor()
        if notes is None:
            self._fill_list()  # 중간까지 들어간 값이라도 화면과 그래프를 맞춤
            QMessageBox.warning(self, "작업 열기 실패", error)
            return False
        self._session = path
        self.main_tabs.setCurrentIndex(0)
        self.status.setText(f"작업 열기: {Path(path).name} — 시료 {len(self.items)}개")
        if notes:
            QMessageBox.warning(self, "작업을 열었지만 확인할 것이 있습니다", "\n".join(notes[:20])
                                + (f"\n… 외 {len(notes) - 20}건" if len(notes) > 20 else "")
                                + "\n\n못 연 시료가 있을 때 같은 이름으로 저장하면 그 시료는 작업 파일에서 없어집니다.")
        return True

    def _reset_axes(self):
        """VSM·XRD 를 바꾸면 축 값·패널별 축·주석(데이터 좌표)을 비운다."""
        self._axes_store = {}
        self.ax_target.blockSignals(True)
        self.ax_target.setCurrentIndex(0)
        self.ax_target.blockSignals(False)
        self._load_axes({})
        self.notes = []
        self._fill_notes()

    def _selected_items(self) -> list[dict]:
        return [self.items[li.data(Qt.ItemDataRole.UserRole)] for li in self.list.selectedItems()]

    def _item_changed(self, li: QListWidgetItem):
        it = self.items[li.data(Qt.ItemDataRole.UserRole)]
        it["name"] = li.text().strip() or it["name"]
        it["checked"] = li.checkState() == Qt.CheckState.Checked  # 순서 바꿔 목록을 다시 채워도 유지
        self.redraw()

    def move_selected(self, step: int):
        """선택한 시료 하나를 같은 종류 안에서 한 칸 위·아래로(그리는 순서·범례·색 순서)."""
        sel = self._selected_items()
        if len(sel) != 1:
            self.status.setText("순서를 바꿀 시료 하나를 고르세요.")
            return
        it = sel[0]
        same = [n for n, x in enumerate(self.items) if x["kind"] == it["kind"]]
        pos = same.index(next(n for n in same if self.items[n] is it))
        if not 0 <= pos + step < len(same):
            return
        a, b = same[pos], same[pos + step]
        self.items[a], self.items[b] = self.items[b], self.items[a]
        self._fill_list()
        for i in range(self.list.count()):
            if self.items[self.list.item(i).data(Qt.ItemDataRole.UserRole)] is it:
                self.list.setCurrentRow(i)

    def _load_line(self):
        sel = self._selected_items()
        st = sel[0].get("style", {}) if sel else {}
        widgets = (self.lw, self.marker, self.panel, self.right)
        for w in widgets:
            w.blockSignals(True)
        self.lw.setValue(st.get("lw") or 0)
        self.marker.setCurrentText(next(k for k, v in figures.MARKERS.items() if v == (st.get("marker") or "")))
        self.panel.setCurrentIndex(st.get("panel") or 0)
        self.right.setChecked(bool(st.get("right")))
        for w in widgets:
            w.blockSignals(False)
        self.color_btn.setStyleSheet(f"background:{st['color']}" if st.get("color") else "")
        self.sta_ranges.setText(sta_an.format_ranges(sel[0].get("sta_ranges", [])) if sel else "")

    def _show_mode_rows(self, mode: str):
        """옵션 탭에는 지금 종류(VSM·XRD·STA) 옵션만 보이게."""
        for m, rows in self._mode_rows.items():
            for r in rows:
                self._opt_form.setRowVisible(r, m == mode)

    def _set_ranges(self, items: list[dict]):
        """피크 구간 칸 값을 시료들에 넣는다(STA 시료만)."""
        items = [it for it in items if it["kind"] == "STA"]
        if not items:
            self.status.setText("피크 구간을 넣을 STA 시료를 목록에서 고르거나 체크하세요.")
            return
        r = sta_an.parse_ranges(self.sta_ranges.text())
        for it in items:
            it["sta_ranges"] = list(r)
        self.redraw()

    def kissinger(self) -> dict | None:
        """체크한 STA 시료의 n번째 발열 피크 온도와 승온 속도로 Kissinger 활성화 에너지. 결과 창 + 클립보드(Excel)."""
        n, pts, skip = self.kis_n.value(), [], []
        for it in (x for x in self.checked() if x["kind"] == "STA"):
            exo = sorted((p for p in self._sta_peaks(it) if "오류" not in p and p["종류"] == "발열"), key=lambda p: p["피크 (°C)"])
            rate = it["data"].meta.get("RATE_K_MIN")
            if len(exo) >= n and rate:
                pts.append((it["name"], float(rate), exo[n - 1]["피크 (°C)"]))
            else:
                skip.append(it["name"])
        try:
            r = sta_an.kissinger([b for _, b, _ in pts], [t for _, _, t in pts])
        except ValueError as e:
            QMessageBox.information(self, "Kissinger", f"{e}.\n지금 쓸 수 있는 측정 {len(pts)}개"
                                    + (f", 피크 구간·승온 속도가 없어 뺀 시료: {', '.join(skip)}" if skip else ""))
            return None
        tab = "\t"
        lines = [tab.join(["시료", "승온 속도 (K/min)", "Tp (°C)", "1/Tp (1/K)", "ln(β/Tp²)"])]
        lines += [tab.join([a, f"{b:g}", f"{t:.1f}", f"{x:.6g}", f"{y:.5g}"])
                  for (a, b, t), x, y in zip(pts, r["1/Tp (1/K)"], r["ln(β/Tp²)"])]
        lines.append(tab.join(["Ea (kJ/mol)", f"{r['Ea (kJ/mol)']:.1f}", "R²", f"{r['R²']:.4f}"]))
        QApplication.clipboard().setText("\n".join(lines))
        QMessageBox.information(self, "Kissinger", f"발열 피크 {n}: Ea = {r['Ea (kJ/mol)']:.1f} kJ/mol (R² {r['R²']:.4f}, 측정 {r['n']}개)"
                                + (f"\n뺀 시료: {', '.join(skip)}" if skip else "") + "\n\n표를 클립보드에 복사했습니다(Excel 붙여넣기).")
        return r

    def auto_ranges(self, items: list[dict]) -> int:
        """시료마다 피크 구간 후보를 찾아 넣는다(데이터 처리 적용 뒤 곡선). 돌려줌: 찾은 구간 수."""
        items = [it for it in items if it["kind"] == "STA" and it["data"].dsc is not None]
        if not items:
            self.status.setText("자동 찾기: 체크한 STA 시료(DSC 있는 것)가 없습니다.")
            return 0
        endo = self.sta_dir.currentText() == "흡열"
        n = 0
        for it in items:
            x, y, _ = self.xy(it, calc=True)
            it["sta_ranges"] = sta_an.auto_ranges(x, y, it["data"].exo, endo)
            n += len(it["sta_ranges"])
        self._load_line()  # 고른 시료의 구간 칸도 새 값으로
        self.redraw()
        self.status.setText(f"자동 찾기({self.sta_dir.currentText()}): {len(items)}개 시료에 구간 {n}개 — "
                            "그래프 빗금을 보고 필요하면 「피크 구간」 칸에서 고치세요")
        return n

    def _pick_color(self):
        sel = self._selected_items()
        if not sel:
            self.status.setText("목록에서 시료를 먼저 고르세요.")
            return
        c = QColorDialog.getColor(QColor(sel[0].get("style", {}).get("color") or "#1f77b4"), self, "선 색")
        if c.isValid():
            self._set_line(color=c.name())

    def _set_line(self, reload: bool = False, **kw):
        sel = self._selected_items()
        if not sel:
            self.status.setText("목록에서 시료를 먼저 고르세요.")
            return
        for it in sel:
            it.setdefault("style", {}).update(kw)
        if reload or "color" in kw:
            self._load_line()
        self.redraw()

    def _spin(self, lo, hi, val, special, step) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(3)
        s.setSingleStep(step)
        s.setValue(val)
        if special:
            s.setSpecialValueText(special)
        return s

    def _menus(self):
        m = self.menuBar().addMenu("파일")
        for text, key, fn in (("열기...", QKeySequence.StandardKey.Open, self.open_dialog),
                              ("그림 저장(PNG·SVG·PDF·EPS)...", QKeySequence.StandardKey.Save, self.save_dialog),
                              ("일괄 내보내기(시료마다 한 장)...", "Ctrl+Shift+S", self.batch_dialog),
                              ("그림 클립보드 복사(PPT 붙여넣기)", "Ctrl+Shift+C", self.copy_figure),
                              ("그래프 템플릿 저장...", "Ctrl+Shift+T", self.save_template),
                              ("그래프 템플릿 불러오기...", "Ctrl+T", self.load_template),
                              ("작업 저장(시료 목록·그래프 설정)...", "Ctrl+Alt+S", self.save_session),
                              ("작업 열기...", "Ctrl+Alt+O", self.open_session),
                              ("체크한 시료 DB에 저장", "Ctrl+D", self.save_to_db),
                              ("DB 목록·태깅...", "Ctrl+L", self.db_dialog),
                              ("PSA 측정 불러오기(PSA 뷰어 목록)...", "Ctrl+Shift+P", self.psa_dialog),
                              ("XPS 시료 비교표...", "Ctrl+Shift+B", self.xps_dialog),
                              ("XRD 열 고르기(2θ·강도) — 선택 시료 다시 읽기...", "Ctrl+Shift+X",
                               self.xrd_columns_dialog),
                              ("선택 시료 지우기", QKeySequence.StandardKey.Delete, self.remove_selected)):
            a = QAction(text, self)
            a.setShortcut(key)
            a.triggered.connect(fn)
            m.addAction(a)
            self.addAction(a)
        h = self.menuBar().addMenu("도움말")
        h.addAction("업데이트 확인...", lambda: self.check_updates(silent=False))
        h.addAction("정보", self.show_about)

    # ------------------------------------------------------------ 파일
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.open_paths([u.toLocalFile() for u in e.mimeData().urls()])

    def open_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "파일 열기", "", OPEN_FILTER)
        self.open_paths(paths)

    def open_paths(self, paths: list[str], names: dict[str, str] | None = None,
                   parts: dict[str, tuple[str, dict]] | None = None):
        """names = {경로: 표시 이름} — DB에서 연 원본 사본(이름이 SHA256)에 시료 이름을 붙일 때.
        parts = {경로: (원래 파일 이름, {파일 안 번호 또는 None(전부): DB 시료})} — 파일 하나에 곡선이 여럿인 종류를 DB에서 열 때."""
        if len(paths) == 1 and Path(paths[0]).suffix.lower() == ".dlab":  # 작업 파일을 끌어다 놓거나 열기로 고름
            self.open_session(paths[0])
            return
        files = []
        for p in map(Path, paths):
            files += sorted(f for f in p.iterdir() if f.is_file()) if p.is_dir() else [p]
        images = [f for f in files if f.suffix.lower() in IMAGE_EXT]
        files = [f for f in files if f not in images or f.suffix.lower() == ".dm3"]  # dm3: SEM 탭(입자) + 그래프 탭(FFT)
        if images:
            self.sem_tab.add_paths(images)
            if not files:
                self.main_tabs.setCurrentWidget(self.sem_tab)
                return
        errors, kind = [], None
        for f in files:
            try:
                kind, data = load_any(f)
            except Exception as e:
                errors.append(str(e))
                continue
            if isinstance(data, list):  # 곡선 여럿(io/curve.py): AES 원소별·인장 시편별·XPS 스캔별
                stem, want = (parts or {}).get(str(f), (f.stem, {}))
                for n, c in enumerate(data):  # src·part: 작업 저장이 같은 곡선을 다시 찾을 때
                    if want and None not in want and n not in want:
                        continue
                    it = {"kind": kind, "name": c.sample_name.replace(f.stem, stem), "data": c,
                          "src": str(f.absolute()), "part": n}
                    if want:
                        it["db_sample"] = want.get(n, want.get(None))
                    self.items.append(it)
                continue
            item = {"kind": kind, "name": (names or {}).get(str(f)) or getattr(data, "sample_id", None)
                    or data.sample_name, "data": data, "src": str(f.absolute()), "saved": str(f) in (names or {})}  # DB 에서 연 사본은 저장된 것
            if kind == "XRD":
                self.status.setText(f"XRD 해석 중: {f.name}")
                QApplication.processEvents()
                # shortcut: 해석을 화면 스레드에서 돌림(파일당 1초 안팎), 수십 개씩 열면 작업 스레드로
                try:
                    item["xrd_result"] = xrd_an.analyze(data)
                except Exception as e:
                    errors.append(f"{f.name}: XRD 해석 실패 ({e})")
                    continue
            self.items.append(item)
        self.status.setText(f"{len(files) - len(errors)}개 열림" + (f", {len(errors)}개 실패" if errors else ""))
        if errors:
            QMessageBox.warning(self, "열지 못한 파일", "\n".join(errors[:20]))
        if kind and self.mode.currentText() != kind:
            self.mode.setCurrentText(kind)  # _fill_list 호출
        else:
            self._fill_list()

    def save_to_db(self, items: list | None = None) -> tuple[int, int]:
        """체크한 시료(items 를 주면 그 시료)의 원본·해석 결과를 DB에 기록한다. VSM 결과는 보정(오프셋·배경)·데이터 처리 전 원본 값.
        워크시트 열 계산으로 만든 시료는 원본 파일이 같아 원래 결과를 덮으므로 뺀다. 돌려줌: (새로, 갱신)."""
        if not isinstance(items, list):  # 메뉴 triggered 는 bool 을 넘김
            items = None
        if items is None and self.main_tabs.currentWidget() is self.sem_tab:  # Ctrl+D
            return self.sem_tab.save_db(), 0
        # 지금 종류가 파일 단위 종류(XPS·ICP·인장)면 따로
        if items is None and self.mode.currentText() in FILE_DB:
            return self._save_file_kinds(self.checked())
        # PSA 는 뺌: PSA 뷰어 library.json 이 PSA 의 DB 이고, .mea 하나에 기록이 여럿이라 원본 SHA 하나 = 측정 하나에 안 맞음
        sel = items if items is not None else \
            [it for it in self.checked() if not it.get("derived") and it["kind"] not in NO_DB]
        if not sel:
            self.status.setText(f"{self.checked()[0]['kind']} 는 DB 에 저장하지 않습니다(원본 파일이 곧 기록)" if self.checked()
                                else "DB에 저장할 시료를 체크하세요")
            return 0, 0
        store = db.Store(getattr(self, "db_root", db.DATA_DIR))
        new = upd = 0
        try:
            for it in sel:
                d = it["data"]
                if it["kind"] == "VSM":
                    r = vsm_an.analyze_loop(d.h, d.m)
                    hu, mu = d.h_unit, d.m_unit
                    units = {"Hc": hu, "Hc_half": hu, "H_bias": hu, "Mr": mu, "Ms": mu, "SQ": "", "H_max": hu}
                    res = {k: (r[k], u) for k, u in units.items()}
                    args = (d.path, "VSM", it["name"], res, vsm_an.ANALYSIS_VERSION, None,
                            d.file_format, {**d.meta, "device": d.device})
                elif it["kind"] == "STA":
                    args = (d.path, "STA", it["name"], self._sta_results(it), sta_an.ANALYSIS_VERSION,
                            d.meta.get("DATE/TIME"), d.meta.get("INSTRUMENT"),
                            {**d.meta, "source_path": str(Path(d.path).absolute())})
                elif it["kind"] == "LCR":
                    res = {k: (v, "") for k, v in lcr_io.summary(d).items()}
                    args = (d.path, "LCR", it["name"], res, "lcr-1", d.meta.get("측정 일시"), d.meta.get("계측기"),
                            {**d.meta, "source_path": str(Path(d.path).absolute())})
                else:
                    from datalab import xrd_auto
                    args = list(xrd_auto.measurement(d.source_path, d, it["xrd_result"]))
                    args[2] = it["name"]  # 화면에서 고친 표시 이름
                _, is_new = store.add_measurement(*args)
                it["saved"] = True
                from datalab.analysis import link
                store.fill_sample(it["name"], *link.lot_stage(args[0], it["name"]))
                new += is_new
                upd += not is_new
            n_s, n_m = store.counts()
        except OSError as e:
            QMessageBox.warning(self, "DB 저장 실패", str(e))
            return new, upd
        finally:
            store.close()
        self.status.setText(f"DB 저장: 새로 {new}개, 결과 갱신 {upd}개 (전체 시료 {n_s}개·측정 {n_m}개)")
        return new, upd

    def _save_file_kinds(self, sel: list[dict]) -> tuple[int, int]:
        """XPS(파일 = 시료 하나, 원자 %)·ICP·인장(파일 안 시료·시편마다)을 DB 에. 돌려줌: (새로, 갱신)."""
        from datalab import file_db

        if not sel:
            self.status.setText("DB에 저장할 시료를 체크하세요")
            return 0, 0
        store = db.Store(getattr(self, "db_root", db.DATA_DIR))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            new, upd, errors = file_db.save(store, sel)
        finally:
            QApplication.restoreOverrideCursor()
            store.close()
        self.status.setText(f"DB 저장: 새로 {new}개, 결과 갱신 {upd}개 — 로트는 파일 > DB 목록에서 여러 개를 한 번에 붙일 수 있습니다")
        if errors:
            QMessageBox.warning(self, "DB에 저장하지 못한 것", "\n".join(errors[:20]))
        return new, upd

    def db_dialog(self):
        from datalab.gui.db_dialog import DbDialog

        self._db_dlg = DbDialog(self, getattr(self, "db_root", db.DATA_DIR))
        self._db_dlg.show()

    def unsaved(self) -> list[dict]:
        """DB에 저장하지 않은 그래프 탭 시료(PSA·워크시트로 만든 시료는 DB에 안 넣으므로 뺌).
        shortcut: 저장 뒤 이름·피크 구간을 고친 것은 저장한 것으로 봄 — 필요하면 고칠 때 saved 를 지움."""
        return [it for it in self.items if not it.get("saved") and not it.get("derived") and it["kind"] not in NO_DB]

    def confirm_close(self) -> bool:
        """저장 안 한 것이 있으면 PSA 뷰어처럼 묻는다(저장/저장 안 함/취소). 닫아도 되면 True."""
        g, s = self.unsaved(), self.sem_tab.unsaved()
        if (g or s) and self.isVisible():
            what = ", ".join(t for t in (f"그래프 시료 {len(g)}개" if g else "", f"SEM 사진 {len(s)}장" if s else "") if t)
            B = QMessageBox.StandardButton
            ans = QMessageBox.question(self, "DataLab 닫기", f"DB에 저장하지 않은 것이 있습니다: {what}\n저장하고 닫을까요?",
                                       B.Save | B.Discard | B.Cancel, B.Save)
            if ans == B.Cancel:
                return False
            if ans == B.Save:
                if g:
                    self.save_to_db(g)
                if s:
                    self.sem_tab.save_db(s)
                if self.unsaved() or self.sem_tab.unsaved():  # 저장 실패·이름 입력 취소 — 닫지 않음
                    return False
        return True

    def closeEvent(self, e):
        if not getattr(self, "_close_ok", False) and not self.confirm_close():
            e.ignore()
            return
        self.sem_tab.stop()  # 재는 중인 스레드가 끝난 뒤 닫기
        super().closeEvent(e)

    def remove_selected(self):
        if self.main_tabs.currentWidget() is self.sem_tab:  # Delete 키는 창 전체에 걸려 있음
            self.sem_tab.remove_selected()
            return
        gone = {i.data(Qt.ItemDataRole.UserRole) for i in self.list.selectedItems()}
        self.items = [it for n, it in enumerate(self.items) if n not in gone]
        self._fill_list()

    def _fill_list(self):
        self.list.blockSignals(True)
        self.list.clear()
        for n, it in enumerate(self.items):
            if it["kind"] == self.mode.currentText():
                li = QListWidgetItem(it["name"])
                li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEditable)
                li.setCheckState(Qt.CheckState.Checked if it.get("checked", True) else Qt.CheckState.Unchecked)
                li.setData(Qt.ItemDataRole.UserRole, n)  # dict는 Qt 변환으로 복사되므로 번호만
                li.setToolTip(str(it["data"].source_path if it["kind"] == "XRD" else it["data"].path))
                self.list.addItem(li)
        self.list.blockSignals(False)
        cur = self.sta_ref.currentText()
        self.sta_ref.blockSignals(True)
        self.sta_ref.clear()
        self.sta_ref.addItems(["없음"] + [it["name"] for it in self.items if it["kind"] == "STA"])
        self.sta_ref.setCurrentText(cur if self.sta_ref.findText(cur) >= 0 else "없음")
        self.sta_ref.blockSignals(False)
        self.redraw()

    def checked(self) -> list[dict]:
        return [self.items[self.list.item(i).data(Qt.ItemDataRole.UserRole)] for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.CheckState.Checked]

    # ------------------------------------------------------------ 그리기·결과
    def redraw(self):
        if getattr(self, "_hold", False):  # 템플릿 적용 중 — 값마다 다시 그리지 않음
            return
        sel = self.checked()
        self.fig, rows = self._figure(sel, self.layout_box.currentText())
        self._show_table(sel, rows)
        while self.plot_layout.count():
            w = self.plot_layout.takeAt(0).widget()
            w.hide()  # deleteLater는 다음 이벤트 때 지워져 그 사이 옛 그래프가 겹쳐 보임
            w.deleteLater()
        canvas = FigureCanvasQTAgg(self.fig)
        w, h = (self.fig.get_size_inches() * self.fig.dpi).astype(int)
        canvas.setFixedSize(int(w), int(h))
        self.plot_layout.addWidget(theme.ToolBar(canvas, self.plot_box))
        self.plot_layout.addWidget(canvas)
        try:
            canvas.draw()
        except ValueError as e:  # 축 제목 $...$ 수식 오류 — 글자 그대로 보이게 바꿔 다시 그림
            for lab in (lb for a in self.fig.axes for lb in (a.xaxis.label, a.yaxis.label)):
                lab.set_text(lab.get_text().replace("$", r"\$"))
            canvas.draw()
            self.status.setText("축 제목 수식 오류: " + str(e).splitlines()[0])

    def _figure(self, sel: list[dict], layout: str):
        """지금 옵션·편집 값으로 새 Figure와 결과 표 행을 만든다(화면·일괄 내보내기 공용)."""
        figures.apply_style(self.style.currentText(), self.font.currentText(), self.bw.isChecked())
        fig = figures.new_figure(self.style.currentText())
        if self.mode.currentText() == "VSM":
            rows, panels = self._draw_vsm(fig, sel, layout)
        elif self.mode.currentText() == "STA":
            rows, panels = self._draw_sta(fig, sel, layout)
        elif self.mode.currentText() in ("PSA", "LCR"):
            psa = self.mode.currentText() == "PSA"
            items = [(it["name"], *self.xy(it)[:2], it.get("style", {})) for it in sel]
            panels = figures.draw_xy(fig, items, *self.xy_labels(self.mode.currentText()), layout)
            rows = [{**(psa_io.summary(it["data"]) if psa else lcr_io.summary(it["data"])),
                     **({"데이터 처리": proc_an.describe(it["proc"])} if it.get("proc") else {})} for it in sel]
        elif self.mode.currentText() in curve_io.KINDS:
            rows, panels = self._draw_curves(fig, sel, layout)
        else:
            items = []
            for it in sel:
                x, y, e = self.xy(it)
                items.append((it["name"], x, y, {**it.get("style", {}), "err": e if self.err.isChecked() else None}))
            panels = figures.draw_xrd(fig, items, self.wf.value(), self.norm.isChecked(), layout,
                                      self.wf_mode.currentText())
            rows = [{**xrd_an.summary(it.get("xrd_proc") or it["xrd_result"]),
                     **({"데이터 처리": proc_an.describe(it["proc"])} if it.get("proc") else {})} for it in sel]
        self._sync_axes()
        for i, ax in enumerate(panels, 1):
            figures.apply_axes(ax, self.axes_for(i))
        figures.place_marks(panels)
        figures.fit_legends(panels)
        figures.annotate(panels, self.notes)
        return fig, rows

    def _draw_curves(self, fig, sel: list[dict], layout: str) -> tuple[list[dict], list]:
        """io/curve.py 종류: 곡선 겹쳐 그리기(ICP 는 원소별 막대), 결과 표 = 파일에서 읽은 요약."""
        cs = [it["data"] for it in sel]
        names = figures.short_names([it["name"] for it in sel])  # 범례만 — 목록·결과 표는 전체 이름
        if self.mode.currentText() == "ICP":
            cats = list(dict.fromkeys(e for c in cs for e in (c.bars or [])))
            items = [(n, np.array([dict(zip(c.bars, c.y)).get(e, np.nan) for e in cats]),
                      it.get("style", {})) for n, it, c in zip(names, sel, cs)]
            panels = figures.draw_bars(fig, items, cats, cs[0].ylabel if cs else "Content")
        else:
            items = [(n, *self.xy(it)[:2], {**it.get("style", {}), **self._levels(it, c)})
                     for n, it, c in zip(names, sel, cs)]
            first = cs[0] if cs else None
            panels = figures.draw_xy(fig, items, first.xlabel if first else "", first.ylabel if first else "", layout,
                                     logx=bool(first and first.logx), invert_x=bool(first and first.invert_x),
                                     logy=bool(first and first.logy))
        rows = [{**it["data"].summary, **({"데이터 처리": proc_an.describe(it["proc"])} if it.get("proc") else {})}
                for it in sel]
        if self.mode.currentText() == "인장":  # 같은 시료(1 _ 1~5)의 평균 ± 표준편차를 시편마다 붙임
            from datalab.io import utm as utm_io

            stats = {r["시료"]: r for r in utm_io.group_stats(cs)}
            for row, c in zip(rows, cs):
                g = next((v for k, v in stats.items()
                          if k.startswith(f"{c.path.stem} · {str(c.meta.get('specimen', '')).split('_')[0].strip()} ")), {})
                row.update({f"시료 평균 {k}": v for k, v in g.items() if k != "시료"})
        return rows, panels

    def _levels(self, it: dict, c) -> dict:
        """XPS 식각 단계별 스펙트럼: 전 단계를 겹쳐 그리게 {"levels": …}, 단계마다 데이터 처리 탭 설정을 같이 적용.
        XPS 피팅이 있으면 {"fit": …}(배경·성분·envelope 를 겹쳐 그림)."""
        out = {"marks": c.meta["marks"]} if c.meta.get("marks") else {}  # XPS Survey 피크 이름
        if c.meta.get("fit"):
            return {**out, "fit": self._fit_processed(it, c.meta["fit"])}
        lv = c.meta.get("levels")
        if not lv:
            return out
        ys = [self.xy(it, y=lv["y"][:, j])[1] for j in range(lv["y"].shape[1])]
        return {**out, "levels": {**lv, "y": np.column_stack(ys)}}

    def _fit_processed(self, it: dict, fit: dict) -> dict:
        """피팅 곡선(배경·성분·envelope)에도 데이터 처리 탭 설정을 시료 곡선과 똑같이: 곡선을 시료 y 자리에 끼워
        같은 처리를 거친 뒤 피팅 구간만 잘라 냄(평활화 가장자리는 이웃 데이터와 섞임 — 시료 곡선과 같은 방식)."""
        if not it.get("proc"):
            return fit
        y0 = np.array(self.raw_xy(it)[1], float)
        xp = self.xy(it)[0]
        regs = []
        for r in fit["regions"]:
            sl = slice(r["i0"], r["i0"] + r["x"].size)
            m = (xp >= r["x"].min() - 1e-9) & (xp <= r["x"].max() + 1e-9)
            if m.sum() < 2:  # 구간 자르기로 피팅 구간이 다 빠짐
                continue

            def f(v, sl=sl, m=m):
                full = y0.copy()
                full[sl] = v
                return self.xy(it, y=full)[1][m]

            regs.append({**r, "x": xp[m], "bg": f(r["bg"]), "comps": [(n, f(v)) for n, v in r["comps"]],
                         "env": f(r["env"])})
        return {"regions": regs}

    def xy_labels(self, kind: str) -> tuple[str, str]:
        """PSA·LCR 축 제목(분석 탭도 씀)."""
        if kind == "PSA":
            return "Particle size (µm)", "Volume (%)" if self.psa_y.currentText() == "빈도 (%)" else "Cumulative volume (%)"
        return "Frequency (Hz)", self.lcr_y.currentText()

    def add_psa(self, *ds) -> None:
        """PSA 뷰어 기록(PsaData)들을 그래프 탭 시료로."""
        self.items += [{"kind": "PSA", "name": d.sample_name, "data": d} for d in ds]
        if self.mode.currentText() != "PSA":
            self.mode.setCurrentText("PSA")  # _fill_list 호출
        else:
            self._fill_list()

    def psa_dialog(self):
        from datalab.gui.psa_pick import PsaPick

        dlg = PsaPick(self)
        if dlg.exec() and dlg.checked():
            self.add_psa(*map(psa_io.from_record, dlg.checked()))

    def xps_dialog(self, paths: list[str] | None = None):
        """고른 Avantage 엑셀·처리 문서들의 원자 %·성분 면적 비를 한 표와 막대그래프로."""
        from datalab.analysis import xps as xps_an
        from datalab.gui.xps_dialog import XpsDialog

        if not isinstance(paths, list):  # 메뉴 triggered 는 bool 을 넘김
            paths, _ = QFileDialog.getOpenFileNames(self, "비교할 XPS 파일 고르기(여러 개)", "",
                                                    "XPS 엑셀·처리 문서 (*.xls *.xlsx *.vgp)")
        if not paths:
            return None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            views, errors = xps_an.compare(paths)
        finally:
            QApplication.restoreOverrideCursor()
        if errors:
            QMessageBox.warning(self, "비교표에 못 넣은 파일", "\n".join(errors[:20]))
        if not views:
            return None
        self._xps_dlg = XpsDialog(self, views)
        self._xps_dlg.show()
        return self._xps_dlg

    def xrd_columns_dialog(self):
        """선택한 XRD 시료(글자 파일 .csv·.xy 등)를 2θ·강도 열을 직접 골라 다시 읽고 다시 해석한다."""
        from xrdcheck.io import load_pattern

        sel = [self.items[i.data(Qt.ItemDataRole.UserRole)] for i in self.list.selectedItems()]
        sel = [it for it in sel if it["kind"] == "XRD" and not it.get("derived") and it["data"].meta.get("column_names")]
        if not sel:
            QMessageBox.information(self, "XRD 열 고르기", "XRD 목록에서 .csv·.xy·.txt 시료를 선택하세요.\n"
                                    "(.xrdml·.rasx 는 열이 정해져 있어 고를 수 없습니다)")
            return
        names = sel[0]["data"].meta["column_names"]
        dlg = QDialog(self)
        dlg.setWindowTitle("XRD 열 고르기")
        form = QFormLayout(dlg)
        form.addRow(QLabel(f"{sel[0]['name']}" + (f" 외 {len(sel) - 1}개" if len(sel) > 1 else "")))
        boxes = []
        for label, cur in zip(("2θ (가로축) 열", "강도 (세로축) 열"), sel[0]["data"].meta["xy_columns"]):
            box = QComboBox()
            box.addItems([f"{i + 1}. {n}" for i, n in enumerate(names)])
            box.setCurrentIndex(cur)
            form.addRow(label, box)
            boxes.append(box)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if not dlg.exec():
            return
        cols = (boxes[0].currentIndex(), boxes[1].currentIndex())
        errors = []
        for it in sel:
            try:
                d = load_pattern(it["data"].source_path, columns=cols)
                it["xrd_result"] = xrd_an.analyze(d)
                it["data"] = d
            except Exception as e:  # 열 수가 다른 파일·해석 실패 — 그 시료는 그대로 둠
                errors.append(f"{it['name']}: {e}")
        self.status.setText(f"XRD 열 {cols[0] + 1}·{cols[1] + 1}번으로 {len(sel) - len(errors)}개 다시 읽음")
        if errors:
            QMessageBox.warning(self, "다시 읽지 못한 시료", "\n".join(errors[:20]))
        self.redraw()

    def raw_xy(self, it: dict):
        """시료 원본 (x, y, y 오차). XRD 오차는 계수 통계 √counts."""
        d = it["data"]
        if it["kind"] == "VSM":
            return d.h, d.m, getattr(d, "m_err", None)
        if it["kind"] == "STA":
            return d.temp, d.dsc if d.dsc is not None else d.mass, None
        if it["kind"] == "PSA":
            return (d.edges, d.cum, None) if self.psa_y.currentText() == "누적 (%)" else (d.centers, d.freq, None)
        if it["kind"] in curve_io.KINDS:
            return d.x, d.y, None
        if it["kind"] == "LCR":
            o = np.argsort(d.freq)
            return d.freq[o], d.cols.get(self.lcr_y.currentText(), np.full(d.freq.size, np.nan))[o], None
        return d.two_theta, d.counts, np.sqrt(np.clip(d.counts, 0, None))

    def xy(self, it: dict, calc: bool = False, y=None):
        """데이터 처리 탭 설정(구간·뺀 점·기준 빼기·평활화)을 적용한 (x, y, 오차). 원본은 그대로.
        calc=True: 해석·계산용 — 평활화가 「그래프에만」이면 평활화는 빼고.
        y: 시료 원본 y 대신 같은 x 위의 다른 y(XPS 식각 단계 곡선)에 같은 처리를."""
        x, y0, e = self.raw_xy(it)
        y, e = (y0, e) if y is None else (y, None)
        p = proc_an.for_calc(it.get("proc")) if calc else it.get("proc")
        if not p:
            return x, y, e
        ref = p.get("ref")
        ref_xy = self.raw_xy(ref)[:2] if ref is not None and any(r is ref for r in self.items) else None
        return proc_an.apply(x, y, e, p, ref_xy)

    def analyze_processed(self, it: dict) -> None:
        """XRD 판정·피크를 처리한 데이터로 다시(xrdcheck) — 「그래프에만」 평활화는 빼고."""
        x, y, _ = self.xy(it, calc=True)
        it["xrd_proc"] = xrd_an.analyze(dataclasses.replace(it["data"], two_theta=x, counts=y))

    def _draw_vsm(self, fig, sel: list[dict], layout: str) -> tuple[list[dict], list]:
        off = self.offset.value()
        ka = self.h_unit.currentText() == "kA/m"
        k = vsm_an.OE_TO_A_PER_M / 1000 if ka else 1.0
        deriv = self.vsm_y.currentText() == "dM/dH"
        data, rows = [], []
        for it in sel:
            d = it["data"]
            h0, m0, e0 = self.xy(it)  # 그래프용(처리 전부 적용)
            hc, mc, _ = self.xy(it, calc=True)  # 해석 값용 — 「그래프에만」 평활화는 빼고
            scale = k if d.h_unit == "Oe" else 1.0
            hu, mu = ("kA/m" if ka and d.h_unit == "Oe" else d.h_unit), d.m_unit
            chi = vsm_an.high_field_slope(hc - off, mc, self.bg_frac.value() / 100) if self.bg.isChecked() else None
            m = m0 - (chi or 0) * (h0 - off)
            hp = (h0 - off) * scale
            kw = {**it.get("style", {}), "err": e0 if self.err.isChecked() and not deriv else None}
            data.append((it["name"], hp, vsm_an.dmdh(hp, m, int(self.smooth.value())) if deriv else m, kw))
            raw = vsm_an.analyze_loop(hc, mc)
            r = vsm_an.analyze_loop(hc, mc, off, chi or 0) if off or chi else raw
            if it.get("proc"):  # 장비 값 대조는 장비가 본 원본 그대로와
                raw_dev = vsm_an.analyze_loop(d.h, d.m)
            else:
                raw_dev = raw
            hs = lambda v: v * scale if v is not None else None  # noqa: E731
            row = {"형식": d.file_format, f"Hc ({hu})": hs(r["Hc"]), f"Hc 반폭 ({hu})": hs(r["Hc_half"]),
                   f"H 치우침 ({hu})": hs(r["H_bias"]), f"Mr ({mu})": r["Mr"], f"Ms ({mu})": r["Ms"],
                   "Mr/Ms": r["SQ"], f"H 최대 ({hu})": hs(r["H_max"])}
            if off or chi:
                row[f"Hc 보정 전 ({hu})"] = hs(raw["Hc"])
            if self.bg.isChecked():
                row[f"배경 기울기 χ ({mu}/{hu})"] = chi / scale if chi is not None else "맞춤 점 부족"
                row[f"Ms 보정 전 ({mu})"] = raw["Ms"]
            row["장비 값 대조"] = ("; ".join(vsm_an.compare_device(raw_dev, d.device)) or "일치") if d.device else "장비 값 없음"
            if it.get("proc"):
                row["데이터 처리"] = proc_an.describe(it["proc"])
            row["해석 버전"] = vsm_an.ANALYSIS_VERSION
            rows.append(row)
        u = sel[0]["data"] if sel else None
        h_label = "H (kA/m)" if ka and (u is None or u.h_unit == "Oe") else f"H ({u.h_unit if u else 'Oe'})"
        mu = u.m_unit if u else "emu/g"
        m_label = f"dM/dH ({mu}/{h_label[3:-1]})" if deriv else f"M ({mu})"
        panels = figures.draw_vsm(fig, data, h_label, m_label, self.inset.isChecked() and not deriv,
                                  self.inset_w.value() * (k if u and u.h_unit == "Oe" else 1) or None, layout)
        return rows, panels

    def _sta_peaks(self, it: dict) -> list[dict]:
        """시료의 피크 구간마다 dsc_peak 결과(데이터 처리 적용 뒤 값). 못 잰 구간은 {"오류": ...}."""
        d = it["data"]
        if d.dsc is None:
            return []
        x, y, _ = self.xy(it, calc=True)
        t = np.interp(x, d.temp, d.time_min) if it.get("proc") else d.time_min  # 처리로 점이 빠지면 시간도 맞춤(승온 구간 기준)
        out = []
        for lo, hi in it.get("sta_ranges", []):
            try:
                out.append(sta_an.dsc_peak(x, t, y, lo, hi, d.exo))
            except ValueError as e:
                out.append({"오류": str(e)})
        return out

    def _sta_results(self, it: dict) -> dict:
        """DB 저장용 {키: (값, "")} — 결과 표 행 그대로(단위는 열 이름 안에, XRD 와 같은 모양)."""
        row = sta_an.summarize(it["data"], self._sta_peaks(it))
        return {k: (v, "") for k, v in row.items() if v not in (None, "")}

    def _draw_sta(self, fig, sel: list[dict], layout: str) -> tuple[list[dict], list]:
        mode = self.sta_y.currentText()
        data, tg, peaks, rows = [], [], [], []
        for it in sel:
            d = it["data"]
            kw = it.get("style", {})
            pk = self._sta_peaks(it)
            if mode == "TG" or d.dsc is None and mode != "DTG":
                data.append((it["name"], d.temp, d.mass if d.mass is not None else d.dsc, kw))
            elif mode == "DTG":
                data.append((it["name"], d.temp, sta_an.dtg(d.time_min, d.mass) if d.mass is not None else d.dsc * 0, kw))
            else:
                x, y, _ = self.xy(it)
                data.append((it["name"], x, y, kw))
            show_pk = mode in ("DSC", "DSC + TG") and d.dsc is not None
            peaks.append([(p["구간 시작 (°C)"], p["구간 끝 (°C)"], p["피크 (°C)"]) for p in pk if "오류" not in p] if show_pk else [])
            tg.append((d.temp, d.mass) if mode == "DSC + TG" and d.mass is not None and d.dsc is not None else None)
            row = sta_an.summarize(d, pk)
            if it.get("proc"):
                row["데이터 처리"] = proc_an.describe(it["proc"])
            rows.append(row)
        ref = next((it for it in self.items if it["kind"] == "STA" and it["name"] == self.sta_ref.currentText()), None)
        if ref is not None:  # 비정질 분율: 기준 시료(완전 비정질) 결정화 ΣΔH 대비
            dh_ref = sta_an.crystallization(self._sta_peaks(ref)).get("결정화 ΣΔH (J/g)")
            for row in rows:
                f = sta_an.amorphous_fraction(row.get("결정화 ΣΔH (J/g)") or 0, dh_ref)
                row["비정질 분율 (%)"] = f if f is not None else "기준 시료 피크 구간 없음"
        wf = self.sta_wf.value()
        if wf and mode in ("DSC", "DSC + TG"):  # 세로 띄우기: 시료 순서대로 wf 씩 위로(빗금·글도 같이)
            data = [(n, x, y + k * wf, kw) for k, (n, x, y, kw) in enumerate(data)]
        ylabel = {"TG": "TG (%)", "DTG": "DTG (%/min)"}.get(mode, "DSC (mW/mg)")
        exo = sel[0]["data"].exo if sel and mode in ("DSC", "DSC + TG") else 0
        panels = figures.draw_sta(fig, data, ylabel, layout, tg, peaks, exo)
        return rows, panels

    def _show_table(self, sel: list[dict], rows: list[dict]):
        keys = list(dict.fromkeys(k for r in rows for k in r))
        self.table.clear()
        self.table.setRowCount(len(keys))
        self.table.setColumnCount(len(sel))
        self.table.setVerticalHeaderLabels(keys)
        self.table.setHorizontalHeaderLabels([it["name"] for it in sel])
        for c, r in enumerate(rows):
            for i, k in enumerate(keys):
                self.table.setItem(i, c, QTableWidgetItem(_fmt(r.get(k))))
        self.table.resizeColumnsToContents()

    # ------------------------------------------------------------ 내보내기
    def save_dialog(self):
        sel = self.checked()
        default = sel[0]["name"] if sel else "graph"
        path, _ = QFileDialog.getSaveFileName(self, "그림 저장", default + ".png", SAVE_FILTER)
        if path:
            figures.save(self.fig, path)
            self.status.setText(f"저장: {path}")

    def batch_export(self, folder: str | Path, ext: str) -> list[Path]:
        """체크한 시료마다 한 장씩 같은 스타일로 저장(Origin Batch Plotting). 한 장에 시료 하나라 배치·오른쪽 Y축은 뺀다."""
        paths = []
        for it, path in zip(self.checked(), self._batch_paths(folder, ext)):
            one = {**it, "style": {k: v for k, v in it.get("style", {}).items() if k not in ("panel", "right")}}
            fig, _ = self._figure([one], "한 그래프")
            paths.append(figures.save(fig, path))
        return paths

    def _batch_paths(self, folder: str | Path, ext: str) -> list[Path]:
        """시료 이름 → 파일 경로. Windows에 못 쓰는 글자는 _, 같은 이름은 _2·_3을 붙여 서로 덮어쓰지 않게."""
        out, used = [], set()
        for it in self.checked():
            stem = re.sub(r'[\\/:*?"<>|]', "_", it["name"]).strip(" .") or "graph"
            name, n = stem, 1
            while name.lower() in used:
                n += 1
                name = f"{stem}_{n}"
            used.add(name.lower())
            out.append(Path(folder) / (name + ext))
        return out

    def batch_dialog(self):
        if not self.checked():
            self.status.setText("체크한 시료가 없습니다.")
            return
        ext, ok = QInputDialog.getItem(self, "일괄 내보내기", "형식 (체크한 시료마다 한 장, 파일 이름 = 시료 이름)",
                                       list(BATCH_EXT), 0, False)
        if not ok:
            return
        folder = QFileDialog.getExistingDirectory(self, "저장할 폴더")
        if not folder:
            return
        ext = BATCH_EXT[ext]
        exist = [p.name for p in self._batch_paths(folder, ext) if p.exists()]
        if exist and QMessageBox.question(self, "덮어쓰기", f"같은 이름 파일이 {len(exist)}개 있습니다. 덮어쓸까요?\n"
                                          + "\n".join(exist[:10])) != QMessageBox.StandardButton.Yes:
            return
        try:
            paths = self.batch_export(folder, ext)
        except OSError as e:
            QMessageBox.warning(self, "일괄 내보내기 실패", str(e))
        else:
            self.status.setText(f"{len(paths)}장 저장: {folder}")
        finally:
            self.redraw()  # 화면 그래프의 전역 스타일 상태를 되돌림

    def copy_figure(self):
        QApplication.clipboard().setImage(QImage.fromData(figures.png_bytes(self.fig)))
        self.status.setText("그림을 클립보드에 복사했습니다(300 dpi).")

    def copy_table(self):
        t = self.table
        heads = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
        lines = ["\t" + "\t".join(heads)]
        for r in range(t.rowCount()):
            cells = [(t.item(r, c).text() if t.item(r, c) else "") for c in range(t.columnCount())]
            lines.append(t.verticalHeaderItem(r).text() + "\t" + "\t".join(cells))
        QApplication.clipboard().setText("\n".join(lines))
        self.status.setText("결과 표를 복사했습니다.")

    # ------------------------------------------------------------ 정보·자동 업데이트(xrdcheck GUI와 같은 흐름)
    def show_about(self):
        cfg = updater.load_config(updater.config_dir())
        QMessageBox.about(self, "정보", f"<b>{APP_TITLE}</b> v{__version__}<br>개발자: {__author__}<br><br>"
                          "VSM·XRD·STA(DSC·TG) 해석과 논문·PPT용 그래프, SEM 입자 측정, 측정 이력 DB"
                          f"<br><br>업데이트 출처: {updater.source_label(cfg)}")

    def check_updates(self, silent: bool = False):
        """silent: 시작할 때 자동 확인 — 실패하거나 최신이면 아무것도 띄우지 않는다."""
        if self._update_check is not None and self._update_check.isRunning():
            return
        w = UpdateCheckWorker(updater.load_config(updater.config_dir()), self)
        w.found.connect(lambda rel: self._on_update_found(rel, silent))
        w.failed.connect(lambda msg: silent or QMessageBox.warning(self, "업데이트", msg))
        self._update_check = w
        if not silent:
            self.status.setText("업데이트 확인 중...")
        w.start()

    def _on_update_found(self, rel, silent: bool):
        if rel is None:
            if not silent:
                self.status.setText(f"최신 버전입니다(v{__version__}).")
                QMessageBox.information(self, "업데이트", f"지금 쓰는 v{__version__}이 최신 버전입니다.")
            return
        self.status.setText(f"새 버전 v{rel.version}이 있습니다 — 도움말 > 업데이트 확인")
        box = QMessageBox(self)
        box.setWindowTitle("업데이트")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(f"새 버전 <b>v{rel.version}</b>이 있습니다(지금 v{__version__}).<br>지금 업데이트할까요?")
        box.setInformativeText("업데이트하면 프로그램을 닫고 새 버전으로 바꾼 뒤 다시 엽니다. DB·설정은 그대로입니다.")
        if rel.notes:
            box.setDetailedText(rel.notes)
        now = box.addButton("지금 업데이트", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("나중에", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is now:
            self.start_update(rel)

    def start_update(self, rel):
        ok, why = updater.can_self_update()
        if not ok:
            if QMessageBox.question(self, "업데이트", why + "\n\n릴리스 위치를 열까요?") == QMessageBox.StandardButton.Yes \
                    and rel.page_url:
                url = rel.page_url
                QDesktopServices.openUrl(QUrl(url) if url.startswith("http") else QUrl.fromLocalFile(url))
            return
        dlg = QProgressDialog(f"v{rel.version} 내려받는 중...", "취소", 0, 0, self)
        dlg.setWindowTitle("업데이트")
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)
        w = UpdateDownloadWorker(rel, self)
        self._update_dl = w
        cancelled = []

        def on_progress(done_kb: int, total_kb: int):
            if total_kb and not cancelled:
                dlg.setMaximum(total_kb)
                dlg.setValue(min(done_kb, total_kb))
                dlg.setLabelText(f"v{rel.version} 내려받는 중... {done_kb / 1024:.0f} / {total_kb / 1024:.0f} MB")

        def finish() -> None:
            dlg.canceled.disconnect()  # 진행 창은 닫힐 때도 canceled를 내보내 '취소'로 잘못 처리됐다
            dlg.close()

        def on_ready(app_dir: str) -> None:
            finish()
            if cancelled:
                return
            QMessageBox.information(self, "업데이트",
                                    f"v{rel.version}을 설치합니다. 프로그램이 잠시 닫혔다가 새 버전으로 다시 열립니다.")
            if not self.confirm_close():  # 설치 스크립트를 띄우기 전에 물어야 '취소'가 안전함
                return
            self._close_ok = True
            updater.launch_apply(Path(app_dir), updater.install_dir())
            self.close()
            QApplication.quit()

        def on_failed(msg: str) -> None:
            finish()
            if not cancelled:
                QMessageBox.warning(self, "업데이트", msg)

        w.progress.connect(on_progress)
        w.ready.connect(on_ready)
        w.failed.connect(on_failed)
        dlg.canceled.connect(lambda: cancelled.append(True))
        w.start()
