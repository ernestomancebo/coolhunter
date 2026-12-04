"""Test support for code that reaches into ml/experiments/embedder_eval (kept out of coolhunter_core.testing)."""


def identity_perturb(test):
    """Make eval_a.perturb return the image unchanged for the duration of the test."""
    import eval_a

    real = eval_a.perturb
    eval_a.perturb = lambda image, seed: image
    test.addCleanup(setattr, eval_a, "perturb", real)
