# Checks before building the closet

2026-12-25. The licence rows are a reading of published terms, not legal advice.

| Check | Result | Evidence | Decision |
|---|---|---|---|
| ISNet licence | Fail | No licence stated for the weights. Its DIS5K data is [non-commercial](https://github.com/xuebinqin/DIS/blob/main/DIS5K-Dataset-Terms-of-Use.pdf). | Not used |
| U²-Netp licence | Open risk | Code and weights [Apache 2.0](https://github.com/xuebinqin/U-2-Net/issues/208). Trained on [DUTS](http://saliencydetection.net/duts/), whose images come from ImageNet (non-commercial access terms). No source says whether that reaches the weights. | The owner accepted the risk |
| Cutout quality | Below target | 31 of 50 usable (62%), 31 of 37 without hangers. GrabCut 13 to 15. [Experiment](../../ml/experiments/closet_cutout/README.md). | U²-Netp; recommend flat photos; keep the 90% target and retest with the owner's photos |
| `onnxruntime` on Python 3.14 | Pass on paper | [PyPI](https://pypi.org/pypi/onnxruntime/json) has 1.32.0 for cp314 linux x86_64. The container import is proven when the image is built. | Pin 1.32.0 |
| Fit in the shopper container | Not run | On a Mac: 0.3 s per cutout, 514 MB peak for the whole process. Not the container. | Measure when the image is built |
| Vercel Queues | Not run | Needs a trial deployment to staging. | Required before the queue route ships |

## The model

`u2netp.onnx` from the [rembg release](https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx): 4,574,861 bytes, sha256 `309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8`. Input 320 x 320, divided by the image maximum, then ImageNet mean and std. The output is min-max normalised and thresholded at 0.5.
