"""테스트 창이 사용자 화면에 뜨지 않게 Qt 를 화면 밖(offscreen)으로 — Qt 를 부르기 전에 정해야 함."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
