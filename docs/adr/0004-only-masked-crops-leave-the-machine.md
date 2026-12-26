# Only masked garment crops leave the machine

The API calls a hosted vision-language model, which breaks the earlier promise that nothing from an uploaded photo leaves the service. We narrowed it instead of dropping it: the model receives one garment cutout on a neutral background, and nothing else (the segmenter's predicted class is added as a hint only when the `describe_with_class_hint` setting is on, which it is not by default). It never sees the whole photo, so faces, the street, other people, EXIF and file names stay local, and the original upload is never stored anywhere. We rejected sending the whole photo (it would let the model pick garments and people itself, discarding the trained segmenter and association, and it exposes every bystander) and rejecting hosted models outright (the real use needs one). The cost is that the model has less context to ground a description, which the class hint partly restores at the risk of anchoring on a wrong label, so the spike compares both. The endpoint, model and key are settings, so the OCEANS evaluation photos only ever go to a local OpenAI-compatible server, and a fake describer keeps tests offline.

Narrowed by ADR 0005: this governs what our service sends to the vision-language model and to the shopping search. Photos a person chooses to send through the Keiki channel are received by Keiki, outside this decision.

Narrowed by ADR 0006: a person crop, which is not masked, may be sent only to a describer on this machine.

Narrowed by ADR 0007: Descriptions and Listing text, but never an image, may go to a hosted chat model when the conversation is on.

Narrowed by [ADR 0008](0008-selfie-passes-through-private-blob.md): the colour study's selfie may sit in our private Blob store for seconds, and never goes to a model.

Narrowed by [ADR 0010](0010-person-crops-in-blob-and-hosted-vision.md), which supersedes ADR 0006: a person crop may go to a hosted vision model with zero data retention.

Narrowed by [ADR 0022](0022-closet-photos-are-read-then-deleted.md): a closet photo may sit in our private Blob store until it is read, normally no more than about two days, and its cutout may be kept there the same way, or longer with the person's consent.
