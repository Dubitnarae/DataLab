"""PyInstaller 진입점: exe를 실행하면 GUI를 띄운다. exe에 파일·폴더를 끌어다 놓으면 그것을 연다.

`--apply-update <설치 폴더> <PID>`로 실행되면 화면 없이 업데이트 설치만 한다(datalab.updater 참고).
"""

import sys

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--apply-update":
        from datalab.updater import apply_update_main

        sys.exit(apply_update_main(sys.argv[2:]))
    if len(sys.argv) == 3 and sys.argv[1] == "--sem-auto":  # 작업 스케줄러: 창 없이 SEM 새 사진 처리·내보내기
        from datalab.gui.sem_tab import auto_run

        sys.exit(auto_run(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "--xrd-auto":  # 작업 스케줄러: 창 없이 XRD 새 원본 판정·내보내기
        from datalab.xrd_auto import auto_run as xrd_auto_run

        sys.exit(xrd_auto_run(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "--sta-auto":  # 작업 스케줄러: 창 없이 STA 새 CSV 피크 찾기·내보내기
        from datalab.sta_auto import auto_run as sta_auto_run

        sys.exit(sta_auto_run(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "--vsm-auto":  # 작업 스케줄러: 창 없이 VSM 새 원본 재서 DB 저장
        from datalab.vsm_auto import auto_run as vsm_auto_run

        sys.exit(vsm_auto_run(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] in ("--xps-auto", "--icp-auto", "--utm-auto"):  # 작업 스케줄러: 창 없이 DB 저장
        from datalab.file_auto import auto_run as file_auto_run

        sys.exit(file_auto_run({"--xps-auto": "XPS", "--icp-auto": "ICP", "--utm-auto": "인장"}[sys.argv[1]], sys.argv[2]))
    from datalab.gui.app import run

    sys.exit(run(sys.argv[1:]))
