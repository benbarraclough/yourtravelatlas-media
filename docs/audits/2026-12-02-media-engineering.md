# Media engineering audit · 2 December 2026

Baseline `6218761710b9a455df664d8669e5e60351c6b11d`. The two active pipelines take reviewed JSON briefs through Pillow carousel composition or FFmpeg filmed-Reel assembly. Generated files and provenance live under `media/`. Carousel review indexes come from `scripts/build_review.py`. Candidate-source inspection is a separate research workflow. Metricool is the downstream booking authority and was outside this engineering run.

## Findings and changes

| Priority | Finding | Change |
| --- | --- | --- |
| High | A recorded Wikimedia 429 left rainforest source acquisition blocked. The prior runner could exit successfully with blocked editions. Video fetches did not reuse originals. | Both renderers use bounded requests, checked HTTPS redirects, limited retries and an exact-URL cache with SHA-256 and decode or probe on reuse. The batch advances independently and reports a nonzero status for blocked editions. |
| High | Carousel slide files were overwritten during rendering. Shorter remakes removed previous pages even if a later slide failed. A Reel could replace the video before its storyboard completed. | Stage each complete edition before replacing previous output. Keep old output when download, composition or validation fails. Serialize replacement per output slug. |
| High | A current carousel check trusted manifest dimensions. The Reel pipeline could use a segment beyond source EOF and had no motion gate. | Decode and check the exact JPEG sequence and verify its hashes. Test motion on each original selected video segment, check duration bounds, and verify MP4 container, H.264, square-pixel 1080×1920, 30 fps, silence and duration. |
| High | Main-branch workflows repeatedly re-rendered or rebased generated files after concurrent commits. There was no dependable read-only PR check. | Use one non-force push based on the revision actually rendered. Publish diagnostic artifacts and preserve completed editions even when other briefs block. Add a read-only PR workflow for offline checks. |
| Medium | Historical CTA rules conflicted with the scenic ending. Single long words could slip past a line breaker. A settlement brief's short internal review notes broke the all-brief test. | Reuse the existing templates with explicit scenic-ending and geographic-cover rules for v8. Measure unbroken words, preflight layouts before fetching, and repair the settlement review notes. Public copy stays the same. |
| Medium | A retired zooming-still renderer remained directly callable. The carousel review duplicated originals in a roughly 56 MiB HTML file at baseline. | Remove the retired executable while preserving its historical artifacts and source history. Generate relative JPEG links in future review indexes. |

Recent Actions history showed six failures around rainforest and São Miguel work and a [failed settlements run](https://github.com/benbarraclough/yourtravelatlas-media/actions/runs/46993282102). The [successful rainforest retry run](https://github.com/benbarraclough/yourtravelatlas-media/actions/runs/46993133715) still left a 429 in the tracked renderer diagnostics. The all-brief test independently reproduced the settlements metadata failure.

## Verification

| Test post | Output inspected |
| --- | --- |
| 7 Mountain Views Without the Summit Hike | [All eight slides](media-render-samples/010-mountain-views-without-summit-hikes-contact.jpg) |
| Dragons, Pink Sand & Volcano Lakes | [All eight slides](media-render-samples/013-indonesia-beyond-bali-flores-komodo-contact.jpg) |
| 5 Cappadocia Experiences Worth the Journey | [Eight-shot storyboard](media-render-samples/014-reel-contact.jpg) |

Both carousels produced sequential, decodable 1080×1350 JPEGs; each had a readable cover kicker, supporting text inside the canvas and a scenic final slide. The Reel produced a 25.10-second silent H.264 MP4 at 1080×1920 and 30 fps. FFmpeg decoded all 753 frames without error. The sampled source frames changed in every shot. All three used existing briefs and original sources, with online acquisition and a separate offline cache replay. Review copies were rendered outside `media/`.

A live retry also completed the previously blocked rainforest carousel. The settlements carousel progressed past the review validation failure and exposed a Giethoorn source served as multi-picture JPEG. Pillow extracted the primary photograph and the retry completed all eight slides. Both recovery tests used isolated directories and still require editorial approval.

Local checks included the complete unit suite, editorial renderer smoke checks, Bash syntax and whitespace validation. No production media, booking records or Metricool state were changed.

## Remaining limits

Provider throttling and removals can still delay cold-cache renders. GitHub's cache can be evicted. Human source and rights verification remains required and the automated motion check alone cannot distinguish filmed footage from a pre-animated image. The engineering samples reuse prior editorial source approvals. The rainforest and settlements recovery renders have no new publication approval. Older render packages and the historical review index stay in Git history. Candidate-source audit tools remain a separate research path. Main-branch rendering and its bot push require a run from main after review and merge.
