# Closet photos pass through private Blob and are deleted once read, and cutouts are kept only with consent

The closet needs a structured record of each garment a person owns, made from a photo they upload. Reading happens in the background, because the API container stops when idle and the person should not have to wait, so the photo has to be stored somewhere until then. This narrows [ADR 0004](0004-only-masked-crops-leave-the-machine.md), which said the original upload is never stored anywhere. Its other promise holds: the hosted model gets a masked cutout, never the photo.

There are three stores, each with its own life:

| Store | Where | How long it lives |
| --- | --- | --- |
| Upload: the photo as the device sent it, metadata included | private Blob, `closet-uploads/{user_key}/{garment_id}` | Until it is read, refused or has failed for good. The daily sweep deletes any that is a day old, so within about two days. |
| Cutout: the masked garment, encoded from bare pixels | private Blob, `closet/{user_key}/{garment_id}` | With consent, until the person turns pictures off, deletes or retakes the garment, or says "forget me". A "no" deletes them at once. Unanswered, the sweep deletes a cutout once it is a day old. |
| Record: type, colours, pattern, details, material, the person's answers and corrections, plus their pictures answer and role choices | Postgres, `closet_garments` and `closet_settings`, under `user_key` | A garment until it is deleted or the person says "forget me". The settings until "forget me". A reservation that never got a photo is removed by the sweep after a day. |

The server builds every path from `user_key`, the anonymised account id, and a garment id it made, so no request chooses a path: the upload check receives one and accepts it only if it is this person's own reservation; where any other request names a file, it does so only by garment id. The account id is not stored. A cutout is saved before the person has answered the pictures question, so that answering yes later does not mean photographing the closet again.

The cutout is made on our CPU by U2-Netp, and colours are measured from its pixels. The model that names it (`closet_reader_model`, through AI Gateway with zero data retention) sees the cutout on plain grey and returns values from closed lists. Verdicts and gaps are fixed rules, worked out on each read.

Before cutting, a face finder and a skin segmenter refuse a photo that shows a person. **This is a strong filter, not a guarantee**: it can miss someone, a mask can take in a hand or a hanger, and a person who says the refused face is a print gets a new upload with the check off, which stays off for any later retake of that garment. So a picture of a person can reach Blob and, through the cutout, the hosted model. The privacy page says so.

The queue message holds only a garment id and our signature of it. The route that reads it, `/internal/closet/read`, has its own secret (`CLOSET_READ_SECRET`), separate from the cron secret, so that the holder of one cannot start the other's work. It ignores the closet's feature flag, since only someone who had the closet could have made a garment.

We rejected:

- **Our YOLO segmenter alone.** It knows 12 classes, so a white shirt and a tee look the same, and it was trained on photos of people.
- **A hosted model alone,** given the whole photo and writing the verdict. It sends the person's room to a third party, against ADR 0004, and verdicts could not be repeated or explained.
- **Reading in a background task inside the API.** Jobs are lost when the container stops. A workflow engine is made for long jobs with many steps, and the daily cron is too slow. We chose a queue.

The costs we accept:

- A whole photo, with its EXIF and whatever is in the room, sits in our Blob store while it waits.
- "Forget me" leaves the day's upload count under `user_key`, so that it cannot be used to reset the daily limit. The sweep removes it after that day.
- Closing an account deletes nothing in the closet: there is no hook for it yet.
- Garment ids appear in URLs, and so can appear in request logs.
- A sweep that fails is only logged, and tries again the next day.
