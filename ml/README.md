# ml/

Experiments and datasets for the Coolhunter pipeline.

```
ml/
  datasets/     one folder per dataset, each with a README.md card (contents are gitignored)
  experiments/  one folder per experiment: question, setup, results
```

The reusable retrieval and outfit code (index, fusion, embedders, catalog, segmentation, people, association,
person_first, matcher) lives in the `coolhunter_core` package under `packages/core/`; the experiment scripts here
import it.

## Experiments

The research is written up in [docs/experiments.md](../docs/experiments.md).

- `experiments/embedder_eval/`: compares image embedders for catalog retrieval; see its README.md.

## Where things are today

Garment segmentation training predates this folder and still lives at the repo
root: `src/coolhunter_vision/`, `scripts/` (Vast launchers), `tests/`, `data/`,
`runs/`. It stays there until the 100-epoch run in `runs/vast-full-shoes-2/`
finishes, because the running launcher and its checkpoint recovery depend on
those paths. Move it into `ml/` afterwards in a separate change.

## Planned

- `api/` for the service that wraps the trained models.
