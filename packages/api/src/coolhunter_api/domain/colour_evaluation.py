"""Offline evaluation of the deterministic season rules using region measurements.

Unlabelled cases measure sensitivity only. Labelled cases require independent
reference seasons; the classifier never creates its own ground truth.
"""

from collections import Counter

from pydantic import BaseModel, ConfigDict

from coolhunter_api.domain.colour import (
    RGB,
    RegionSamples,
    StudyAnswers,
    measure,
    season_from,
)
from coolhunter_api.domain.profile import Season

_MODEL = ConfigDict(frozen=True, extra="forbid")


class SampleVariant(BaseModel):
    model_config = _MODEL

    name: str
    samples: RegionSamples
    same_subject: bool = True


class EvaluationCase(BaseModel):
    model_config = _MODEL

    id: str
    samples: RegionSamples
    answers: StudyAnswers = StudyAnswers()
    expected_season: Season | None = None
    variants: tuple[SampleVariant, ...] = ()


class Prediction(BaseModel):
    model_config = _MODEL

    id: str
    expected_season: Season | None
    predicted_season: Season


class Perturbation(BaseModel):
    model_config = _MODEL

    total: int
    changed: int


class EvaluationReport(BaseModel):
    model_config = _MODEL

    cases: int
    labelled_cases: int
    labelled_seasons: int
    confusion: dict[Season, dict[Season, int]]
    macro_f1: float | None
    repeatability: float | None
    perturbations: dict[str, Perturbation]
    predictions: tuple[Prediction, ...]


def evaluate(cases: tuple[EvaluationCase, ...]) -> EvaluationReport:
    confusion = {actual: dict.fromkeys(Season, 0) for actual in Season}
    actual_counts: Counter[Season] = Counter()
    predicted_counts: Counter[Season] = Counter()
    total: Counter[str] = Counter()
    changed: Counter[str] = Counter()
    repeated = stable = 0
    predictions: list[Prediction] = []
    for case in cases:
        predicted = season_from(measure(case.samples), case.answers)
        predictions.append(
            Prediction(
                id=case.id,
                expected_season=case.expected_season,
                predicted_season=predicted,
            )
        )
        if case.expected_season is not None:
            confusion[case.expected_season][predicted] += 1
            actual_counts[case.expected_season] += 1
            predicted_counts[predicted] += 1
        for variant in case.variants:
            same = season_from(measure(variant.samples), case.answers) == predicted
            total[variant.name] += 1
            changed[variant.name] += not same
            if variant.same_subject:
                repeated += 1
                stable += same

    labels = actual_counts.keys() | predicted_counts.keys()
    macro_f1 = (
        sum(
            2
            * confusion[label][label]
            / (actual_counts[label] + predicted_counts[label])
            for label in labels
        )
        / len(labels)
        if labels
        else None
    )
    return EvaluationReport(
        cases=len(cases),
        labelled_cases=sum(actual_counts.values()),
        labelled_seasons=len(actual_counts),
        confusion=confusion,
        macro_f1=macro_f1,
        repeatability=stable / repeated if repeated else None,
        perturbations={
            name: Perturbation(total=count, changed=changed[name])
            for name, count in sorted(total.items())
        },
        predictions=tuple(predictions),
    )


def _tinted(rgb: RGB) -> RGB:
    r, g, b = rgb
    return (min(1.0, r * 1.04), g * 0.91, b * 0.83)


def synthetic_cases() -> tuple[EvaluationCase, ...]:
    """Measurement probes across lightness/hue ranges, without reference labels."""
    probes: tuple[tuple[RGB, RGB, RGB], ...] = (
        ((0.89, 0.76, 0.67), (0.72, 0.58, 0.41), (0.44, 0.60, 0.65)),
        ((0.85, 0.65, 0.55), (0.23, 0.17, 0.12), (0.22, 0.16, 0.10)),
        ((0.69, 0.48, 0.37), (0.13, 0.10, 0.08), (0.20, 0.14, 0.10)),
        ((0.42, 0.29, 0.23), (0.11, 0.10, 0.09), (0.14, 0.11, 0.09)),
        ((0.76, 0.59, 0.53), (0.34, 0.30, 0.29), (0.44, 0.48, 0.42)),
        ((0.59, 0.43, 0.32), (0.13, 0.15, 0.14), (0.34, 0.28, 0.17)),
    )
    cases = []
    for index, (skin, hair, iris) in enumerate(probes):
        samples = RegionSamples(
            skin=skin,
            hair=hair,
            iris=iris,
            paper=(0.93, 0.93, 0.93),
            image_mean=(0.5, 0.5, 0.5),
        )
        tinted = RegionSamples(
            skin=_tinted(skin),
            hair=_tinted(hair),
            iris=_tinted(iris),
            paper=_tinted((0.93, 0.93, 0.93)),
            image_mean=_tinted(samples.image_mean),
        )
        cases.append(
            EvaluationCase(
                id=f"synthetic-{index + 1}",
                samples=samples,
                variants=(
                    SampleVariant(name="repeat", samples=samples),
                    SampleVariant(name="lighting", samples=tinted),
                    SampleVariant(
                        name="gray_world",
                        samples=samples.model_copy(update={"paper": None}),
                    ),
                    SampleVariant(
                        name="iris",
                        samples=samples.model_copy(update={"iris": (0.62, 0.65, 0.67)}),
                        same_subject=False,
                    ),
                    SampleVariant(
                        name="hair",
                        samples=samples.model_copy(update={"hair": (0.65, 0.57, 0.47)}),
                        same_subject=False,
                    ),
                    SampleVariant(
                        name="skin",
                        samples=samples.model_copy(
                            update={
                                "skin": (skin[0], skin[1], min(1.0, skin[2] + 0.035))
                            }
                        ),
                        same_subject=False,
                    ),
                ),
            )
        )
    return tuple(cases)
