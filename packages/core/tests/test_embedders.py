"""The DINOv2 loader pins the weights snapshot through timm."""

import sys
import types
import unittest
from unittest import mock

from coolhunter_core import embedders


class _Model:
    def to(self, device):
        return self

    def eval(self):
        return self


class Dinov2RevisionTests(unittest.TestCase):
    def _load(self, **kwargs):
        timm = types.ModuleType("timm")
        timm.create_model = mock.Mock(return_value=_Model())
        timm.data = types.SimpleNamespace(
            create_transform=mock.Mock(),
            resolve_data_config=mock.Mock(return_value={}),
        )
        with mock.patch.dict(sys.modules, {"timm": timm}):
            embedders._load_dinov2("cpu", **kwargs)
        return timm.create_model

    def test_dinov2_loader_passes_revision(self):
        create = self._load(revision="abc123")
        _, kwargs = create.call_args
        self.assertTrue(kwargs["pretrained"])
        self.assertEqual(
            kwargs["pretrained_cfg_overlay"],
            {"hf_hub_id": "timm/vit_base_patch14_dinov2.lvd142m@abc123"},
        )

    def test_default_revision_is_the_pinned_snapshot(self):
        create = self._load()
        overlay = create.call_args.kwargs["pretrained_cfg_overlay"]
        self.assertTrue(overlay["hf_hub_id"].endswith("@" + embedders.DINOV2_REVISION))
        self.assertEqual(
            embedders.DINOV2_REVISION, "4685c99dabffe5affac90bd99dbffd25801ae58d"
        )

    def test_load_embedder_forwards_revision(self):
        with mock.patch.dict(
            embedders._LOADERS, {"dinov2": mock.Mock(return_value=lambda images: [])}
        ):
            embedders.load_embedder("dinov2", "cpu", revision="r9")
            embedders._LOADERS["dinov2"].assert_called_once_with("cpu", revision="r9")
