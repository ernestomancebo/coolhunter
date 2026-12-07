"""Image embedders (FashionCLIP, DINOv2, OpenCLIP) returning unit-norm float32 vectors."""

import numpy as np
from PIL import Image

# Snapshot of patrickjohncyh/fashion-clip the evaluation was run with.
FASHIONCLIP_REVISION = "7e3ba62ce16b379a1ab479346b66f192e76f51b7"
# Snapshot of timm/vit_base_patch14_dinov2.lvd142m the evaluation was run with.
DINOV2_REVISION = "4685c99dabffe5affac90bd99dbffd25801ae58d"
_DINOV2_REPO = "timm/vit_base_patch14_dinov2.lvd142m"
NAMES = ("fashionclip", "dinov2", "openclip")


def to_rgb(image):
    """Convert any PIL image to RGB, compositing transparency on white."""
    if image.mode in ("RGBA", "LA") or (
        image.mode == "P" and "transparency" in image.info
    ):
        rgba = image.convert("RGBA")
        background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(background, rgba).convert("RGB")
    return image.convert("RGB")


def normalise(vectors):
    """Return float32 vectors with unit-length rows; reject NaN and inf."""
    array = np.asarray(vectors, dtype=np.float32)
    if not np.isfinite(array).all():
        raise ValueError("embeddings contain NaN or inf")
    norms = np.linalg.norm(array, axis=1, keepdims=True)
    return (array / np.maximum(norms, 1e-12)).astype(np.float32)


class Embedder:
    """Wraps a model: `encode` maps a list of RGB images to a raw (n, d) array."""

    def __init__(self, name, encode):
        self.name = name
        self._encode = encode

    def embed(self, images):
        rgb = [to_rgb(image) for image in images]
        return normalise(self._encode(rgb))


def _resolve_device(device):
    import torch

    if device == "mps" and not torch.backends.mps.is_available():
        return "cpu"
    return device


def _load_fashionclip(device):
    import torch
    from transformers import CLIPModel, CLIPProcessor

    repo = "patrickjohncyh/fashion-clip"
    model = (
        CLIPModel.from_pretrained(repo, revision=FASHIONCLIP_REVISION).to(device).eval()
    )
    processor = CLIPProcessor.from_pretrained(repo, revision=FASHIONCLIP_REVISION)

    def encode(images):
        inputs = processor(images=images, return_tensors="pt").to(device)
        with torch.no_grad():
            features = model.get_image_features(**inputs)
        if not isinstance(features, torch.Tensor):
            features = features.pooler_output
        return features.float().cpu().numpy()

    return encode


def _load_dinov2(device, revision=DINOV2_REVISION):
    import timm
    import torch

    # timm splits "repo@revision" in hf_hub_id (timm.models._hub.hf_split) and
    # downloads that snapshot from the hub.
    model = timm.create_model(
        "vit_base_patch14_dinov2.lvd142m",
        pretrained=True,
        num_classes=0,
        pretrained_cfg_overlay={"hf_hub_id": f"{_DINOV2_REPO}@{revision}"},
    )
    model = model.to(device).eval()
    transform = timm.data.create_transform(
        **timm.data.resolve_data_config({}, model=model)
    )

    def encode(images):
        batch = torch.stack([transform(image) for image in images]).to(device)
        with torch.no_grad():
            features = model(batch)
        return features.float().cpu().numpy()

    return encode


def _load_openclip(device):
    import open_clip
    import torch

    model, _, preprocess = open_clip.create_model_and_transforms(
        "ViT-B-32", pretrained="laion2b_s34b_b79k"
    )
    model = model.to(device).eval()

    def encode(images):
        batch = torch.stack([preprocess(image) for image in images]).to(device)
        with torch.no_grad():
            features = model.encode_image(batch)
        return features.float().cpu().numpy()

    return encode


_LOADERS = {
    "fashionclip": _load_fashionclip,
    "dinov2": _load_dinov2,
    "openclip": _load_openclip,
}


def load_embedder(name, device="mps", revision=None):
    """Load one of the evaluated embedders; falls back to cpu when mps is unavailable.

    `revision` pins the dinov2 weights snapshot (default `DINOV2_REVISION`); other
    embedders ignore it.
    """
    if name not in _LOADERS:
        raise ValueError(f"unknown embedder {name!r}; expected one of {NAMES}")
    device = _resolve_device(device)
    if name == "dinov2" and revision is not None:
        return Embedder(name, _LOADERS[name](device, revision=revision))
    return Embedder(name, _LOADERS[name](device))
