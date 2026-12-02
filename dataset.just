set positional-arguments

# Fetch and verify the published ModaNet annotations
pull *args:
    uv run --locked coolhunter-vision dataset pull "$@"

# Prepare YOLO segmentation data from images, annotations and frozen splits
prepare *args:
    uv run --locked coolhunter-vision dataset prepare "$@"

# Freeze whole groups into train, validation and test
freeze *args:
    uv run --locked coolhunter-vision dataset freeze "$@"

# Group exact and visually similar ModaNet photos
group *args:
    uv run --locked coolhunter-vision dataset group "$@"

# Rasterize an independently annotated street set
street *args:
    uv run --locked coolhunter-vision dataset street "$@"

# Render ground-truth overlays by class
gallery *args:
    uv run --locked coolhunter-vision dataset gallery "$@"

# Prove the evaluator with copied and deliberately corrupted masks
prove *args:
    uv run --locked coolhunter-vision dataset prove "$@"
