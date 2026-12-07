import pytest
from coolhunter_api.domain.match import MatchReport, Versions
from pydantic import ValidationError


def _versions():
    return Versions(
        segmenter="seg",
        embedders=(("a", "1"), ("b", "2")),
        vlm_model="vlm",
        search_engine="engine",
    )


def test_versions_are_frozen_and_forbid_extras():
    versions = _versions()
    with pytest.raises(ValidationError):
        versions.segmenter = "other"
    with pytest.raises(ValidationError):
        Versions(**versions.model_dump(), extra="x")


def test_report_requires_versions():
    with pytest.raises(ValidationError):
        MatchReport(people=(), unassigned=(), notes=())
    report = MatchReport(people=(), unassigned=(), notes=(), versions=_versions())
    assert report.versions.embedders == (("a", "1"), ("b", "2"))
