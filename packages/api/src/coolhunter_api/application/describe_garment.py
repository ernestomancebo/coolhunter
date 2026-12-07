from coolhunter_api.application.cache_keys import description_key
from coolhunter_api.application.ports import Cache, CropStore, Describer
from coolhunter_api.domain.description import Description, shorten
from coolhunter_api.domain.garment import Garment
from coolhunter_api.platform.errors import (
    CropExpired,
    CropFragmentary,
    DescriberFailed,
)


class DescribeGarment:
    def __init__(
        self,
        describer: Describer,
        cache: Cache,
        crops: CropStore,
        max_chars: int,
        ttl_seconds: int,
        use_class_hint: bool,
        model_id: str,
    ) -> None:
        self._describer = describer
        self._cache = cache
        self._crops = crops
        self._max_chars = max_chars
        self._ttl_seconds = ttl_seconds
        self._use_class_hint = use_class_hint
        self._model_id = model_id

    async def __call__(self, garment: Garment) -> Description:
        if garment.crop_ref is None or garment.crop_hash is None:
            raise CropExpired("the garment has no crop")
        key = description_key(garment.crop_hash, self._use_class_hint, self._model_id)
        cached = await self._cache.get(key)
        if cached is not None:
            return Description(text=cached)
        crop = await self._crops.get(garment.crop_ref)
        if crop is None:
            raise CropExpired("the garment crop is no longer held")
        hint = garment.class_name if self._use_class_hint else None
        described = await self._describer.describe(crop, self._max_chars, hint)
        if described.visibility != "clear":
            raise CropFragmentary("the crop shows too little of the garment")
        text = shorten(described.text, self._max_chars)
        if not text:
            raise DescriberFailed("the describer returned no text")
        await self._cache.set(key, text, self._ttl_seconds)
        return Description(text=text)
