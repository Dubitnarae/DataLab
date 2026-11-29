"""SEM 입자 크기 막대그래프 + PSA 분포 곡선 겹쳐 보기, 연결 저장. 계산은 analysis/link.py."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
from matplotlib import rc_context
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.ticker import LogLocator, NullFormatter
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QSplitter, QVBoxLayout, QWidget)

from datalab import db
from datalab.analysis import link
from datalab.gui import theme

NOTE = "SEM 은 개수 기준, PSA 는 부피 기준이라 PSA 가 큰 쪽으로 치우쳐 보이는 것이 정상입니다."


class PsaDialog(QDialog):
    def __init__(self, parent, root: Path, sample: str, photos: list[Path], sizes: np.ndarray, size_name: str,
                 library: Path = link.PSA_LIBRARY):
        super().__init__(parent)
        self.root, self.sample, self.sizes, self.size_name = Path(root), sample, sizes, size_name
        self.lot, self.stage = link.lot_stage(photos[0], sample)
        self.nearby = link.nearby_psa_files(photos)
        self.saved: dict[str, dict] = {}
        self.records: dict[str, dict] = {}
        self.setWindowTitle(f"PSA 겹쳐 보기 — {sample}")
        self.resize(1100, 640)

        self.search = QLineEdit()
        self.search.setPlaceholderText("PSA 시료·파일 이름 검색")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _: self._filter())
        self.list = QListWidget()
        self.list.setToolTip("체크한 기록을 그래프에 겹칩니다. ★ 는 후보(같은 폴더 파일·같은 로트)일 뿐이니 확인하고 체크하세요.")
        pick = QPushButton("PSA 목록 파일 고르기...")
        pick.setToolTip("PSA 뷰어의 저장 폴더를 옮겼으면 그 안의 library.json 을 고르세요.")
        pick.clicked.connect(lambda _: self.choose_library())
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.addWidget(self.search)
        lv.addWidget(self.list, 1)
        lv.addWidget(pick)

        self.fig = Figure(layout="constrained")
        self.canvas = FigureCanvasQTAgg(self.fig)
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.canvas)
        split.setSizes([380, 720])

        self.info = theme.hint("")
        self.note = theme.hint(NOTE)
        save = theme.primary(QPushButton("이 연결 저장"))
        save.setToolTip("체크한 PSA 기록을 이 시료에 연결해 DataLab DB에 저장합니다(체크를 모두 풀고 저장하면 연결 해제).")
        save.clicked.connect(lambda _: self.save_links())
        bottom = QHBoxLayout()
        bottom.addWidget(self.note, 1)
        bottom.addWidget(save)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"시료 {sample} · 로트 {self.lot or '못 찾음'} · 공정 {self.stage or '못 찾음'}"
                             f" · SEM 입자 {len(sizes)}개"))
        lay.addWidget(self.info)
        lay.addWidget(split, 1)
        lay.addLayout(bottom)
        self.list.itemChanged.connect(lambda _: self.draw())
        self.load(library)

    def load(self, library: Path):
        try:
            if (self.root / "datalab.sqlite").exists():
                store = db.Store(self.root)
                try:
                    self.saved = store.psa_links(self.sample)
                finally:
                    store.close()
        except (OSError, sqlite3.Error, ValueError) as e:
            self.note.setText(f"저장한 연결을 못 읽었습니다: {e}")
        checked = set(self.checked()) if self.records else set(self.saved)
        try:
            rows, problem = link.load_psa(library), ""
        except (OSError, ValueError) as e:
            rows, problem = [], f"PSA 뷰어 목록을 못 읽었습니다({library}): {e}"
        self.records = {**self.saved, **{r["key"]: r for r in rows}}  # 목록에서 지운 기록도 저장본으로 그림
        reason = {k: "연결됨" if k in self.saved else link.psa_reason(r, self.lot, self.nearby)
                  for k, r in self.records.items()}
        order = sorted(self.records, key=lambda k: (reason[k] != "연결됨", not reason[k],
                                                    -(self.records[k].get("measTime") or 0)))
        self.list.blockSignals(True)
        self.list.clear()
        for k in order:
            r = self.records[k]
            d50 = r.get("D50")
            text = f"{r.get('sample') or '(이름 없음)'} · {r.get('name') or ''}" + (f" · D50 {d50:.1f} µm" if d50 else "")
            it = QListWidgetItem(f"★ {reason[k]} — {text}" if reason[k] else text)
            it.setData(Qt.ItemDataRole.UserRole, k)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if k in checked else Qt.CheckState.Unchecked)
            self.list.addItem(it)
        self.list.blockSignals(False)
        have = {r.get("sha") for r in self.records.values()}
        missing = sorted(n for sha, n in self.nearby.items() if sha not in have)
        if missing:
            problem += (f" 사진 폴더의 PSA 파일 {len(missing)}개는 PSA 뷰어 목록에 없습니다"
                        f"(PSA 뷰어로 한 번 열면 나옵니다): {', '.join(missing[:3])}")
        self.info.setText(problem.strip() or f"PSA 기록 {len(self.records)}개 · 후보 {sum(map(bool, reason.values()))}개")
        self._filter()
        self.draw()

    def choose_library(self):
        # shortcut: 고른 위치를 기억하지 않음, PSA 저장 폴더를 옮겨 쓰는 일이 잦으면 sem.json 에 저장
        path, _ = QFileDialog.getOpenFileName(self, "PSA 뷰어 library.json", "", "library.json (*.json)")
        if path:
            self.load(Path(path))

    def _items(self):
        return (self.list.item(i) for i in range(self.list.count()))

    def _filter(self):
        words = self.search.text().casefold().split()
        for it in self._items():
            it.setHidden(not all(w in it.text().casefold() for w in words))

    def checked(self) -> list[str]:
        return [it.data(Qt.ItemDataRole.UserRole) for it in self._items() if it.checkState() == Qt.CheckState.Checked]

    def draw(self):
        keys = self.checked()
        curves = [(self.records[k], *link.psa_frequency(self.records[k])) for k in keys]
        with rc_context(theme.PLOT_RC):
            self.fig.clear()
            ax = self.fig.add_subplot()
            # 막대 구간은 처음 체크한 PSA 기록의 것(그래야 높이를 견줄 수 있음). 없으면 로그 같은 간격
            if curves:
                edges = curves[0][1]
            else:
                edges = np.geomspace(self.sizes.min() / 1.5, self.sizes.max() * 1.5, 25)
            ax.bar(edges[:-1], link.count_percent(self.sizes, edges), np.diff(edges), align="edge",
                   color="#3182F6", alpha=0.35, label=f"SEM {self.size_name} (개수 %, {len(self.sizes)}개)")
            for r, x, freq in curves:
                ax.plot(np.sqrt(x[:-1] * x[1:]), freq, label=f"PSA {r.get('sample') or ''} (부피 %)")
            ax.set_xscale("log")
            used = np.concatenate([self.sizes] + [x[1:][freq > 0.05] for _, x, freq in curves])
            ax.set_xlim(used.min() / 1.5, used.max() * 1.5)
            ax.xaxis.set_major_locator(LogLocator(subs=(1, 2, 5)))
            ax.xaxis.set_major_formatter("{x:g}")
            ax.xaxis.set_minor_formatter(NullFormatter())
            ax.set_xlabel("크기 (µm)")
            ax.set_ylabel("구간별 %")
            ax.legend()
        self.canvas.draw_idle()

    def save_links(self) -> bool:
        records = {k: self.records[k] for k in self.checked()}
        try:
            store = db.Store(self.root)
            try:
                store.set_psa_links(self.sample, records, self.lot, self.stage)
            finally:
                store.close()
        except (OSError, sqlite3.Error) as e:
            self.note.setText(f"저장 실패: {e}")
            return False
        self.saved = records
        self.note.setText(f"저장했습니다: PSA {len(records)}건 연결. {NOTE}")
        return True
