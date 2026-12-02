# Media production runbook

The JSON briefs under `content/posts` and `content/reels` are the renderer inputs. Start from an existing brief of the matching format and use `editorial_version: 8` for a new edition. Read [the editorial policy](../ATLAS_WEEKLY.md) for the source and factual review required before rendering. Keep rejected concepts and superseded briefs in the archive.

## Local setup

Use Linux with Python 3.12, FFmpeg with libx264 and drawtext, and DejaVu fonts. Ubuntu provides the system dependencies as `ffmpeg` and `fonts-dejavu-core`.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests
python scripts/test_editorial_renderer.py
```

## Reproduce the three test posts

Run from the repository root. These use two existing carousel briefs, one thematic and one destination-led, and one licensed filmed Reel brief. Their isolated output is for engineering and visual review.

```sh
evidence="$(mktemp -d)"
ATLAS_OUTPUT_DIR="$evidence/carousels" python scripts/render.py \
  010-mountain-views-without-summit-hikes 013-indonesia-beyond-bali-flores-komodo
ATLAS_OUTPUT_DIR="$evidence/reels" python scripts/render_reel.py \
  014-cappadocia-beyond-balloons
video="$evidence/reels/014-cappadocia-beyond-balloons/reel.mp4"
ffprobe -v error -show_streams -show_format -of json "$video"
ffmpeg -v error -xerror -i "$video" -f null -
```

Use the same commands with `ATLAS_OFFLINE=1` to exercise the verified original-source cache. Set `ATLAS_CACHE_DIR` to share a dedicated local directory across checkouts. Cache entries hold the original bytes keyed by exact URL and SHA-256. Hits are checksum-checked and decoded or probed again. A missing or invalid entry is fetched again online. Remove a cached entry and its checksum when intentionally refreshing the bytes behind the same URL. Licence, subject identity and rights remain editorial checks even on a cache hit.

## Output and recovery

- Production batch commands are `python scripts/render.py` and `python scripts/render_reel.py`. They write to `media/` and `media/reels/` respectively. A slug argument requests regeneration. Use a separate output directory for test renders of booked or historical editions.
- A carousel is complete when all numbered files match the brief count, decode as 1080×1350 JPEGs and match the manifest. Review all slides at phone scale for reading order, contrast, crop and subject. For current production the cover kicker and ending are required.
- A Reel must have verified changing frames in every source segment before overlays, and export as silent 1080×1920 H.264 at 30 fps. Inspect the cover and storyboard, decode the full export, and watch the video through shot transitions. Frame variation alone cannot distinguish filmed footage from a pre-animated still.
- Nonzero status indicates a blocked brief. Look for the slug and slide or shot in the console and `review/render-errors.json` or `review/reel-errors.json`. Isolated renders put the report under their output directory. The renderer stages complete editions before replacement and continues with independent briefs. After interruption, rerun the affected slug to recover any prior directory left during promotion.
- For 429, temporary connection failures and server errors, wait for the provider and rerun. The downloader honors short Retry-After delays and defers longer ones to a later run. For permanent URL, permission or media errors, verify the exact source. If editorial replacement is necessary, update the source, credit and evidence together. Never repurpose a cached asset from a different URL.
- Run `python scripts/build_review.py` for the carousel review. Keep `review/` and `media/` together when opening `review/index.html`. The index references the verified JPEGs and omits stale or incomplete runs.

## GitHub Actions

The pull-request check runs offline with read-only repository access. The main-branch render workflows can also be dispatched manually from main. They restore cached sources, report per-brief failures and commit completed renders. A run with blocked briefs remains red even if it committed independent successes. Check the diagnostic artifact for the actual failures. If main advances during rendering, the normal non-force push rejects stale work. Dispatch the workflow again against current main. These workflows generate GitHub files and perform no Metricool actions.
