# Nepal Canvas pipeline

Makes and schedules original Nepali news Reels for the **Nepal Canvas** Facebook Page: 8 fixed slots a day
(07, 09, 15, 16, 17, 18, 19, 20 h Nepal time) plus at most one breaking Reel. Runs only on GitHub Actions
(public repo, standard runners). No cloud account, no database: `posted.json` and `stats.json` in this repo are the state.

```
RSS + Google News + trends -> Gemini (score, Nepali script, scene plan, picture check) -> Gemini TTS voice
-> Pixabay / Wikipedia / Openverse / Wikimedia Commons visuals + Devanagari cards -> ffmpeg 1080x1920 -> Facebook Reels API (scheduled)
```

## How a run works

1. **Trigger**: cron-job.org dispatches `post-reel` at :05 and :35 Nepal time; GitHub's own cron (:05/:35 too) is the backup.
2. **Gate** (`pipeline/schedule.py`): is a slot due in the next ~1 h (or up to 40 min late)? Otherwise exit in seconds.
3. **Claim** (`scripts/claim.py`): the slot is marked `CLAIMED` and pushed before any work, so a retry cannot post it twice.
4. **Make** (`pipeline/main.py`): pick a story, write, voice, plan scenes, fetch and check pictures, render.
5. **Publish** (`pipeline/facebook.py`): upload, then schedule for the exact slot minute. AI-voice Reels carry Meta's
   AI-info self-disclosure (`is_ai_generated`, switch: repo variable `FB_AI_LABEL`, default on).
6. **Record** (`scripts/save_state.py`): the slot's row in `posted.json` becomes the Reel's row (one row per slot).

## When something fails

- Any real failure (voice, length, render, publish) **exits 1**: the run is red, GitHub notifies, and the job files a
  comment on the open issue **"Pipeline failure alert"** (run link only, no logs). Optional email: secrets
  `ALERT_EMAIL` + `GMAIL_APP_PASSWORD`.
- Failed **before** anything reached Facebook: the slot is released and the next :05/:35 attempt retries it. This
  includes a setup step (ffmpeg install, pip) that fails or hangs before the pipeline starts (`scripts/release.py`).
- Failed **after** the upload finished: the row is kept as `FAILED` with the video id and phase, and is never retried
  automatically (no duplicate Reels). Check it with *fb-admin -> status*.
- "No story scored high enough" is not a failure: the slot is skipped and the run is green.

## Workflows

| Workflow | What | Trigger |
| --- | --- | --- |
| `post-reel` (`post.yml`) | the hourly Reel job | cron-job.org + GitHub cron, manual |
| `post-link` | paste any news link -> Reel | manual |
| `fb-admin` | `delete`, `stats`, `list`, `status` (what Facebook says about each recorded Reel) | daily 23:25 NPT stats, manual |
| `sources-check` | feed health; red when a Nepali feed is empty or older than 24 h | daily 05:55 NPT, manual |
| `tests` | unit tests (`tests/`), no secrets | every push to a branch, PRs |
| `voice-test` | voice comparison samples (draft upload only if asked) | manual |

## Testing changes safely

- Work on a branch. On any branch other than `main`: `MODE` is forced to `dry` (`pipeline/config.py`), slots are never
  claimed (`scripts/claim.py`) and state is never pushed (`scripts/save_state.py`). So *Run workflow* on a branch
  builds a full Reel as an artifact and publishes nothing.
- `python -m unittest discover -s tests` runs the unit tests locally.
- `make dry-run` builds `out/<time>/reel.mp4` locally without publishing.

## Secrets and settings

Secrets: `GEMINI_API_KEY`, `PIXABAY_API_KEY`, `FB_PAGE_ID`, `FB_PAGE_TOKEN`, `FB_APP_ID`, `FB_APP_SECRET`
(optional: `FB_PAGE_TOKEN_NEW`, `PEXELS_API_KEY`, `ALERT_EMAIL`, `GMAIL_APP_PASSWORD`). Repo variables (optional): `FB_AI_LABEL` (`1`/`0`),
`GRAPH_VERSION` (default `v23.0`).

The Page token needs `pages_show_list`, `pages_read_engagement` and `pages_manage_posts` to publish Reels
(`POST /{page-id}/video_reels`), plus `read_insights` for plays and watch time
(`GET /{video-id}/video_insights`). `publish_video` and `pages_manage_engagement` are not needed: a live test
(6 Dec 2026) read Reel insights without the latter, which would only allow editing Page comments. Without `read_insights` only likes,
comments and length are saved.

Token rules: the token lives only in GitHub Secrets; nothing refreshes, stores, prints or commits it.
To replace it safely, save the new one as `FB_PAGE_TOKEN_NEW`: each run uses it only if Meta confirms it is valid,
for our app and Page, with all four permissions; otherwise the run uses `FB_PAGE_TOKEN`. Deleting that
secret rolls back. Once the new token has published and read insights, paste it into
`FB_PAGE_TOKEN` and delete `FB_PAGE_TOKEN_NEW`. The `token-check` workflow (daily, and by hand) reports validity,
permissions, expiry and an insights test without printing the token, and fails 14 days before expiry.
On a branch, run the same report with `fb-admin` (cmd `check-token`, args `all`, `new` or `selection`).

Gemini: one key, one project. Google's API terms forbid working around documented limits, so there is no
second-project key rotation; each run prints how many Gemini requests it used (`[llm] Gemini requests this run`).

## Content rules

- Scripts use only the fetched article; the outlet is credited on screen and in the caption.
- Pictures: free licences only (Pixabay licence, Wikimedia Commons and Openverse PD/CC0/CC BY/CC BY-SA, credited);
  no logos of other channels. The only real person shown is the named public figure the story is about (the lead
  photo of their own Wikipedia article), never in a story about an arrest, allegation, crime or court case.
- No picture is shown again within ~10 days (`media` keys in `posted.json`, `scenes.RECENT_REELS`).
- `ANIMATIONS=1` (repository variable, or the post-reel `animations` input for one test run) adds animated scenes
  (`pipeline/motion.py`, Pillow frames piped to ffmpeg, free): the headline appearing word by word, a story-progress
  chip, the key number counting up, a district map with a dropping pin, a quote card and a keyword pop. On-screen
  quotes and keywords must be words the voice-over says (`main._said`). Off by default.
- `ARTICLE_PHOTOS=1` (repository variable) puts the outlet's own story photo first. It is off by default: those
  photos are the outlet's copyright, so a takedown or a strike on the Page is possible.
- Background music: Pixabay Content License tracks not marked "Content ID Registered" (`render.MUSIC`), a tense bed
  for breaking/serious stories and a lighter one for the rest, downloaded per run (never stored here), set
  14 dB under the voice and ducked further while the presenter speaks.
- No downloading other creators' videos, no engagement bots.

## Files

| Path | What |
| --- | --- |
| `pipeline/sources.py`, `trending.py` | feeds, Google News fallback, trend signals, feed health check |
| `pipeline/score.py`, `write.py`, `llm.py` | Gemini story choice and script; prompts in `prompts/*.txt`; request counter |
| `pipeline/tts.py` | Gemini TTS (voice Sulafat), edge-tts fallback |
| `pipeline/scenes.py`, `visuals.py`, `infocards.py` | scene plan, picture search, one batched picture check per scene, map/number cards |
| `pipeline/render.py` | ffmpeg assembly, subtitles, branding |
| `pipeline/facebook.py` | Reels API with retries, final status, AI label |
| `pipeline/analytics.py` | per-Reel insights into `stats.json` |
| `scripts/claim.py`, `release.py`, `save_state.py` | slot claims, release after a failed setup, safe state merge (one row per slot) |
| `scripts/fb_admin.py` | delete / stats / list / status |
| `tests/` | unit tests |
