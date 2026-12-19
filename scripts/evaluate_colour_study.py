"""Evaluate season rules on synthetic probes or a JSON list of labelled samples."""

import argparse
from pathlib import Path

from coolhunter_api.domain.colour_evaluation import (
    EvaluationCase,
    evaluate,
    synthetic_cases,
)
from pydantic import TypeAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", type=Path, help="JSON list of anonymous measurement cases"
    )
    args = parser.parse_args()
    cases = (
        TypeAdapter(tuple[EvaluationCase, ...]).validate_json(args.input.read_bytes())
        if args.input
        else synthetic_cases()
    )
    if len({case.id for case in cases}) != len(cases):
        parser.error("Case IDs must be unique")
    print(evaluate(cases).model_dump_json(indent=2))


if __name__ == "__main__":
    main()
