import pytest
from coolhunter_api.domain.colour import (
    RegionSamples,
    StudyAnswers,
    measure,
    season_from,
)
from coolhunter_api.domain.colour_evaluation import (
    EvaluationCase,
    SampleVariant,
    evaluate,
    synthetic_cases,
)
from coolhunter_api.domain.profile import Season


def _samples():
    return RegionSamples(
        skin=(0.87, 0.70, 0.58),
        hair=(0.25, 0.17, 0.12),
        iris=(0.35, 0.28, 0.20),
        paper=(0.95, 0.95, 0.95),
        image_mean=(0.5, 0.5, 0.5),
    )


def test_unlabelled_cases_report_repeatability_without_claiming_accuracy():
    samples = _samples()
    case = EvaluationCase(
        id="synthetic",
        samples=samples,
        variants=(SampleVariant(name="repeat", samples=samples),),
    )
    report = evaluate((case,))
    assert report.labelled_cases == 0
    assert report.macro_f1 is None
    assert report.repeatability == 1.0
    assert report.perturbations["repeat"].changed == 0


def test_labelled_cases_report_confusion_and_macro_f1():
    samples = _samples()
    predicted = season_from(measure(samples), StudyAnswers())
    other = next(s for s in Season if s != predicted)
    report = evaluate(
        (
            EvaluationCase(id="correct", samples=samples, expected_season=predicted),
            EvaluationCase(id="wrong", samples=samples, expected_season=other),
        )
    )
    assert report.labelled_cases == 2
    assert report.labelled_seasons == 2
    assert report.confusion[predicted][predicted] == 1
    assert report.confusion[other][predicted] == 1
    assert report.macro_f1 == pytest.approx(1 / 3)
    assert report.repeatability is None


def test_synthetic_suite_exercises_all_measurement_dimensions():
    cases = synthetic_cases()
    report = evaluate(cases)
    assert report.labelled_cases == 0
    assert {"repeat", "lighting", "gray_world", "iris", "hair", "skin"} <= set(
        report.perturbations
    )
    assert report.repeatability is not None
