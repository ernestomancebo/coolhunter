"""The Refiner port: cosine similarity per embedder, fused with reciprocal rank fusion."""

from collections.abc import Mapping, Sequence
from fractions import Fraction

import numpy as np

from coolhunter_api.application.ports import Vector
from coolhunter_api.domain.listing import Listing
from coolhunter_api.domain.match import Match

# RRF constant copied from coolhunter_core.fusion (this module imports nothing from core).
_RRF_K = 60


class NumpyRefiner:
    async def rank(
        self,
        crop: Mapping[str, Vector],
        candidates: Sequence[tuple[Listing, Mapping[str, Vector]]],
        top_n: int,
    ) -> tuple[Match, ...]:
        # Exact fractions, as in core: near-equal totals are never lost to float rounding.
        fused = [Fraction(0)] * len(candidates)
        for name, crop_vector in crop.items():
            holders = [
                i for i, (_, vectors) in enumerate(candidates) if name in vectors
            ]
            if not holders:
                continue
            matrix = np.array(
                [candidates[i][1][name] for i in holders], dtype=np.float64
            )
            similarity = matrix @ np.asarray(crop_vector, dtype=np.float64)
            order = sorted(
                range(len(holders)),
                key=lambda j: (-similarity[j], candidates[holders[j]][0].position),
            )
            for rank, j in enumerate(order, start=1):
                fused[holders[j]] += Fraction(1, _RRF_K + rank)
        best_first = sorted(
            range(len(candidates)),
            key=lambda i: (-fused[i], candidates[i][0].position),
        )[: max(top_n, 0)]
        return tuple(
            Match(listing=candidates[i][0], score=float(fused[i]), rank=rank)
            for rank, i in enumerate(best_first, start=1)
        )
