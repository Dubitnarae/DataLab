"""XRD 해석 — xrdcheck 결과를 그대로 쓴다(판정·피크·Scherrer 재구현 금지, CLAUDE.md).

xrdcheck 내부 모듈을 부르는 곳은 이 파일 하나뿐이다. xrdcheck에 공개 API(api.py)가 생기면(M3) 여기만 바꾼다.
"""

from __future__ import annotations


def analyze(pattern):
    """xrdcheck AnalysisResult."""
    from xrdcheck.analysis.pipeline import analyze as _analyze

    return _analyze(pattern)


def summary(result) -> dict:
    """결과 표에 보여 줄 값(xrdcheck Excel 요약 행과 같은 열)."""
    from xrdcheck.report.excel import summary_row

    return {k: v for k, v in summary_row(result, []).items() if v not in (None, "")}


def scherrer_text(two_theta: float, fwhm: float, fwhm_err: float | None, wavelength_A: float) -> str:
    """피크 피팅 탭에서 맞춘 피크(2θ·FWHM, °)의 Scherrer 결정 크기 글 — xrdcheck 식·기기 폭 보정·적용 범위 그대로."""
    from xrdcheck.analysis.nano import format_size, scherrer
    from xrdcheck.model import Peak
    from xrdcheck.settings import load_settings

    pk = Peak(two_theta=two_theta, z=0.0, height=0.0, fwhm=fwhm, area=0.0, level="검출", fwhm_err=fwhm_err)
    return format_size(scherrer(pk, wavelength_A, load_settings()))
