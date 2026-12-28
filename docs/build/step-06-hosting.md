# Step 6: host the Growth Analyst for the hackathon judges

**Goal:** judges open one link and ask the Growth Analyst a question. Prepared 2026-12-27. **Nothing is deployed.**
The agents use Google Gemini's free tier, so no question costs money.

`website/hosted.py` serves the analyst page, `POST /api/analyst` and `/healthz`, nothing else. Its menu leads to the
public site. The local website (`make up`) works as before.

## Which host

Facts read on 2026-12-27; check them again before paying.

| | Render (recommended) | Google Cloud Run | Hugging Face Spaces |
| --- | --- | --- | --- |
| Price | Free: 512 MB, 0.1 CPU. $7 a month: 512 MB, 0.5 CPU ([pricing](https://render.com/pricing)) | 180,000 vCPU-seconds and 2 million requests free a month, counted per billing account ([pricing](https://cloud.google.com/run/pricing)) | A Docker Space needs a paid plan ([overview](https://huggingface.co/docs/hub/en/spaces-overview)) |
| Sleeps | Free only: after 15 minutes, then about 1 minute to wake ([free plan](https://render.com/docs/free)) | When unused (wake time not checked) | Yes, on free hardware |
| Longest answer | 100 minutes ([Render article](https://render.com/articles/why-does-my-render-app-time-out-after-30-seconds)) | 5 minutes unless raised, at most 60 ([timeout](https://docs.cloud.google.com/run/docs/configuring/request-timeout)) | Not found |
| Set-up | Connect GitHub, paste the key | Google Cloud project and billing account | Separate repository |

**Recommendation: Render, free plan.** Everything is then free. The first visitor after a quiet quarter of an hour waits
about a minute; tell the judges, or open the link shortly before. If the free plan proves too slow (0.1 CPU, not
tested), the $7 plan is one click and does not sleep. On a Mac the app used 157 MB when idle and at most
265 MB during a real question, which took 83 seconds (2026-12-28).

## Steps for the owner

1. **Gemini key:** in [Google AI Studio](https://aistudio.google.com) create a new project and an API key in it. **Do not
   link a billing account to that project, now or later.** Paying starts with linking one
   ([billing](https://aistudio.google.com/docs/billing)); without it there is nothing to charge and the quota runs out
   instead.
2. **Daily limit:** AI Studio's [rate limit page](https://aistudio.google.com/rate-limit) shows the free requests per
   minute and per day of the model named in `config/ai.yaml`. Set `questions_per_day` there to at most the requests per
   day ÷ 20, because one question takes about 10 to 20 requests. The 10 set now needs up to 200 a day.
3. **Try one question** on your computer with that key (`make ask Q="Where should I grow next?"`). Note how long it
   takes and how many requests AI Studio counted, then correct step 2.
4. Commit and push the branch. On GitHub, run the action **Hosted analyst image**: it builds the image and starts it.
   (The Run button appears once the workflow is on `main`; before that, a pull request runs it.)
5. **Render:** open <https://render.com/deploy?repo=https://github.com/TTrishla/fcae/tree/growth-analyst-agent>
   (after the merge, without `/tree/growth-analyst-agent`). It reads `render.yaml`: Docker, free plan, `/healthz`,
   auto-deploy off. Paste `GEMINI_API_KEY` when asked.
6. **Tell the app how many proxies Render has.** Send an empty question; it is refused and costs nothing:
   `curl -H 'Content-Type: application/json' -d '{"question":" "}' https://<your-app>.onrender.com/api/analyst`.
   The Render log then shows `X-Forwarded-For entries: N`. Add the environment variable `TRUSTED_PROXIES` = N.
   Too low: all visitors share one hourly limit. Too high: a visitor can dodge the hourly limit.
7. Open the link on a phone and ask one real question. Give the judges the link.
8. **After judging:** suspend the Render service and delete the API key.

## Limits

In `config/ai.yaml`, section `hosting`. Over a limit, the visitor gets a readable message (HTTP 429).

| Limit | Now | Covers | Does not cover |
| --- | --- | --- | --- |
| Per visitor per hour | 3 | One person using up the day | Someone with many addresses. Judges on one office network share it |
| Per day, everyone | 10 | The free quota lasting the day | Starts again when the app restarts, wakes or is deployed: counts are only in memory |
| At once | 1 | The free requests per minute | A second visitor is asked to wait |
| Google's free quota | Set by Google | Everything above, and a stolen key | Once it is used up, nobody gets an answer until midnight Pacific |

- **The final guard is the project without billing:** it cannot be charged. The quota belongs to the project, not to the
  key ([rate limits](https://aistudio.google.com/docs/rate-limits)), so a second key does not add any. Your own tests
  use the same quota: do not test on judging days.
- A question counts when it starts, also if it fails or the visitor leaves: its requests are used up.
- The visitor is the address the outermost trusted proxy saw, counted from the right of `X-Forwarded-For`. A visitor can
  add entries only on the left. No address is stored on disk or written to the log.
- The limits work for one running copy of the app. Do not scale to more; on Cloud Run set maximum instances to 1.
- An answer is one long, silent request, and waiting for the free requests per minute makes it longer. Render allows
  100 minutes, but a browser, a phone going to sleep or a network change can cut it off. The answer is then lost.

## Rules of the free tier

From Google's [terms](https://aistudio.google.com/docs/terms):

- Google uses what is sent to improve its products, and people may read it. Our data is synthetic, but **visitors must
  not type private information**; the page should say so.
- For users in the European Economic Area, Switzerland or the UK, only the paid service may be used. If judges may sit
  there, ask the organisers, or show them a video instead.
- The owner must be 18 or older, and the page must not be aimed at under-18s.

## Security

- The key comes only from the environment; the app does not start without it. Replies and the log never contain it.
- Render passes environment variables to the image build ([docs](https://render.com/docs/docker)). The Dockerfile never
  names the key, so it does not end up in the image. Keep it that way.
- `.dockerignore` lets in only the listed folders: no `.env`, private docs, local data or git history.
- The app runs as user 1000 and cannot change its own files. Packages are pinned with checksums (`requirements.lock`;
  `make lock` after changing `requirements.txt`), the base image by digest.

## The image

The build makes the synthetic data (seeded), downloads the public Census files and builds gold, the same steps as
`make foodhub`. If census.gov is down, the build fails; the running app keeps working.

`config/clients/demo_foodhub_operating_radius.csv` is not in git (`*.csv` is ignored), so the hosted answer says the
30 mile radius is "suggested, not yet confirmed" where your computer says "confirmed". The number is the same.

**Checked:** the build steps, in a clean copy of the allowed files with the locked packages (gold needed 910 MB of
memory); the server from that copy; tests in `tests/website/test_hosted.py`. **Not checked:** the Dockerfile itself (no
Docker on this computer), anything on Render.

Try it here: `GEMINI_API_KEY=... make hosted` → http://127.0.0.1:8080 (`HOST` and `PORT` change the address).
