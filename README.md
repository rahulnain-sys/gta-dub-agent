# GTA Story-Dub Agent 🎮🎙️ (v4: autopilot)

Every run, the agent:
1. **Finds fresh GTA uploads** (GTA VI, or GTA V until VI is out) from your creators on YouTube and Kick, and ranks them by **views per hour** so it catches what's taking off.
2. **Watches the top 3–4 videos completely.** Parts are watched in parallel. Whatever is in the original audio, someone's voiceover included, is ignored, and every usable scene is logged.
3. **Plans a 10–15 minute story episode** built from scenes across all those videos:
   - It picks the genre that fits the footage: gangster drama, desi comedy, classy gentleman, heist, romance and so on.
   - It invents fresh characters, each with a matching voice: a gruff don, a nervous sidekick, a posh gentleman.
   - It opens with a **cold-open hook**: the most dramatic moment as a flash-forward, with narration, so the first 30–50 seconds keep people watching.
4. **Plans 2–3 Shorts**, each with a hook in the first 1–2 seconds and a payoff at the end.
5. **Writes and voices everything** in natural Hinglish, then mixes, captions and renders it. Episodes are 1920×1080; Shorts are 1080×1920.
6. **Schedules the uploads on your YouTube channel** at peak times: the long video at 7:30 pm and Shorts at 12:30, 4:30 and 9:30 (Indian time).
7. It also runs a **trend radar** (today's most-viewed GTA videos), which gives the writers fresh angles, and fills **`outreach.csv`** with channels to ask for permission, each with a ready-made message.

---

## 1. One-time setup (Windows, Command Prompt)

```cmd
winget install Gyan.FFmpeg --source winget
winget install DenoLand.Deno --source winget
cd /d C:\clip-agent\gta-dub-agent
pip install -r requirements.txt
pip install pip-system-certs
copy .env.example .env
notepad .env
```
In `.env`, paste your `GEMINI_API_KEY` (free from https://aistudio.google.com/apikey) and a `SARVAM_API_KEY` as the backup voice engine (https://dashboard.sarvam.ai).

Put 5–10 royalty-free music tracks in `assets\music` (the YouTube Audio Library is free). Then check the setup:
```cmd
python -m dub_agent check
```

## 2. Add your creators (the autopilot only takes footage from these channels)

```cmd
python -m dub_agent add-creator "https://www.youtube.com/@theirhandle" "WhatsApp 16 Nov - OK, credit + link"
python -m dub_agent add-creator "https://kick.com/theirname" "Kick DM 16 Nov - OK"
```
The agent looks up the channel ID itself. To grow your list, open `outreach.csv` after a run. It lists today's hottest GTA channels with a permission message ready to copy and send. Add each one with `add-creator` when they say yes.

### New channels are added automatically (status: pending)

Every gameplay channel the trend radar confirms gets added to `creators.yaml` as `status: pending`, and its fresh videos are used in the **same run**. Videos that use a pending channel's footage are **made but held**: each held folder gets an `AWAITING_PERMISSION.txt`. Once you approve the channel, the next autopilot run uploads them at the next free slot.

```cmd
python -m dub_agent pending                                   (who is waiting, their link, a ready WhatsApp message)
python -m dub_agent approve "Grand Mini" "WhatsApp 19 Nov - OK"   (held videos upload on the next run)
python -m dub_agent approve "Grand Mini" "WhatsApp 19 Nov - OK" --upload-now
python -m dub_agent reject "Some Channel"                     (said no: never used again)
```
To turn this off, set `discover.auto_add_creators: false` or `autopilot.use_radar_videos: false` in `config.yaml`.

## 3. Connect your YouTube channel (one time, about 10 minutes)

1. Go to https://console.cloud.google.com, create a project, then go to **APIs & Services → Library** and enable **YouTube Data API v3**.
2. Under **OAuth consent screen**, choose "External", fill in the app name and your email, and add your Google account as a **Test user**.
3. Under **Credentials → Create credentials → OAuth client ID**, choose "Desktop app", then **Download JSON**. Save the file as `client_secret.json` in the agent folder.
4. Run:
   ```cmd
   python -m dub_agent auth
   ```
   A browser window opens. Pick your channel and allow access. You should then see "Connected to YouTube channel: …".

To use custom thumbnails, verify your channel with a phone number at https://www.youtube.com/verify.

## 4. Run it

```cmd
python -m dub_agent discover              (preview: trending today + fresh uploads it would pick)
python -m dub_agent autopilot --dry-run   (shows the picks, makes nothing)
python -m dub_agent autopilot --no-upload (makes the videos so you can watch them first)
python -m dub_agent autopilot             (makes + schedules uploads)
```

**Fully automatic:** this runs the autopilot every 2 hours, even when you're not there:
```cmd
python -m dub_agent schedule --every 2
```
Check `output\autopilot_log.txt` to see what it made and scheduled. To stop it, run `schtasks /delete /tn "GTA Dub Autopilot" /f`.

### Manual mode (any video links you choose)
```cmd
python -m dub_agent run "URL1" "URL2" "URL3" --format both --minutes 12 --shorts 3
python -m dub_agent run "URL" --format episode
python -m dub_agent upload "output\20261120_1930_autopilot\episode"          (next free slot)
python -m dub_agent upload "output\...\short_01" --at "2026-11-21 12:30"
```

## How discovery filters videos (precise mode)

Every video, whether from your creators or from the trend radar, goes through this funnel:

1. **Newest-first search**, using the real upload time of each video (not YouTube's "today" filter, which is unreliable).
2. **Right game:** GTA V until 19 Nov 2026, then GTA VI automatically (`discover.target_game`). "GTA 6 news" titles are rejected while GTA V is the target. San Andreas, BeamNG, Minecraft and other games are rejected.
3. **Junk words rejected:** trailer, leak, news, theory, reaction, unboxing, "downloaded", gaming room, vlog, review, top 10, memes, best moments, compilation, AI/animation, Shinchan/Doraemon/McQueen mashups, #shorts, and more. Add your own in `exclude_terms`.
4. **Fresh and full-length:** uploaded within 24 h for your creators (48 h for the radar), 6 minutes to 4 hours long, not live or upcoming, and in the Gaming category.
5. **AI check:** Gemini looks at the **thumbnail** plus the title, description and tags, and confirms all of these:
   - it's real gameplay of the right game
   - it's **faceless** (a small corner facecam is OK)
   - it's not AI or memes, and not a vlog or news
   - it rates at least 5/10 as story footage

   Results are cached, so a video is only checked once.
6. **Ranked by views per hour.**

**`discover_report.csv`** lists every video it looked at, with **KEEP/REJECT and the reason**, e.g. "REJECT AI: face-cam/creator on screen" or "REJECT too old (200 days)". If a good video gets rejected, add a word to `exclude_terms` or adjust `min_quality`.

Kick: footage from your Kick creators is checked the same way. Kick has no public search for past broadcasts, so the trend radar covers YouTube only. Add Kick streamers you find yourself with `add-creator`.

## How the fresh-content strategy works

| Setting | Default | Why |
|---|---|---|
| Check every | 2 hours | GTA uploads peak in the evening (Indian time), and launch week moves fast |
| `max_age_hours` | 24 | Only footage from the last day, so your stories stay on what people are watching now |
| `rank_by` | velocity (views per hour) | A 1-hour-old video with 20k views beats a 2-day-old one with 100k: it's the next big thing |
| `pick_top` | 4 videos | Enough variety for a 12-minute episode plus 3 Shorts |
| Publishing | 1 long + 3 Shorts a day | Long video at 19:30 for the evening peak; Shorts spread across the day |
| `max_queue_days` | 2 | If upload slots are already booked 2 days ahead, the run skips making more (saves API quota) |
| Trend radar | today's most-viewed GTA videos | The writers see what's hot (characters, missions, memes) and build fresh stories around it |

The YouTube API allows about **6 uploads a day** on the default quota, and the schedule above uses 4. Change `upload.long_slots` and `upload.short_slots` in `config.yaml` to change the times.

## Editing before it goes public

Every upload is **private and scheduled**, so you can review it in YouTube Studio first. To fix a line, edit `script.json` in that folder and re-render:
```cmd
python -m dub_agent rerender "output\FOLDER\episode"
```
If you re-render something that was already uploaded, delete the old upload in YouTube Studio, delete `uploaded.json` in the folder, then run `upload` again.

## Speed

- **The AI watches a small 360p copy** that's downloaded directly. The full-quality download runs in the background at the same time.
- **Parts of each video are watched in parallel**, and voice lines are generated 4 at a time.
- **GPU encoding** is detected automatically (NVIDIA, Intel or AMD), which renders 3–10× faster. The log line "Video encoder: …" shows which one is in use.
- **Everything is cached**: scene logs, episode scripts and voice lines. A rerun only redoes what changed.
- On Gemini's paid tier, raise `performance.scan_workers` to 3–4.

## YouTube bot check ("Sign in to confirm you're not a bot")

YouTube blocks anything that makes lots of requests without being logged in. Give the agent your YouTube login once:

**Option A: cookies.txt (recommended on Windows)**
1. In Chrome or Edge, install the extension **"Get cookies.txt LOCALLY"** from the Chrome Web Store.
2. Open https://www.youtube.com while logged in. Using a spare Google account is a good idea.
3. Click the extension and choose **Export**, then save the file as **`cookies.txt`** in the agent folder (next to `config.yaml`).
4. That's it. The agent picks up `cookies.txt` automatically.

Re-export the file if the bot error comes back. Cookies expire after a few weeks, or sooner if you log out of that browser.

**Option B: Firefox.** Log in to YouTube in Firefox, then set `discover.cookies_from_browser: firefox` in `config.yaml`. Chrome and Edge are not supported here because their newer cookie encryption blocks this on Windows.

Without cookies, the agent waits 60 seconds between searching and downloading, retries a blocked video once, and skips videos it still can't open. It no longer crashes the whole run.

## Troubleshooting

| Problem | Fix |
|---|---|
| Certificate errors | `pip install pip-system-certs`, or run on your home network |
| "No supported JavaScript runtime" | `winget install DenoLand.Deno --source winget`, then open a new Command Prompt |
| "YouTube refused N requests … not a bot" | Too many requests from your connection. Wait 30–60 min, or set `discover.cookies_from_browser: firefox` (or `edge` / `chrome`) in `config.yaml`, using a browser where you're logged in to YouTube. Chrome must be fully closed for this to work |
| "No fresh GTA uploads" | Your creators haven't posted GTA videos in the last 24 h. Add more creators, or raise `discover.max_age_hours` |
| Kick list unavailable | Kick sometimes blocks automated requests. YouTube still works; try again later |
| "YouTube login expired" | Run `python -m dub_agent auth` once by hand |
| Upload quota reached | The agent uploads the remaining videos automatically on the next run |
| Gemini 429 / quota | It waits and retries, and voices switch to Sarvam automatically |

## Testing without any API keys
```cmd
python -m dub_agent run video.mp4 --allow-unlisted --moments "10-35" --engine dummy --script examples\sample_script.json
```


## News mode (v6) — one command, daily videos

```
python -m dub_agent make
```
Finds today's hot gaming + entertainment topics, researches facts with Google Search (Gemini free key),
finds matching footage on YouTube, writes a Hindi script, voices it (Gemini → Edge fallback), cuts the video
to the narration and writes `upload.txt` for manual upload.  Output: `output/<date>_daily/long_01`, `short_01..03`.

Options: `--topic "..."`, `--shorts 2`, `--no-long`, `--minutes 8`, `--focus gaming|entertainment`, `--footage URL ...`, `--engine edge`.
Fix a script: edit `script.json` in the folder, then `python -m dub_agent rerender <folder>`.
New footage channels are added to creators.yaml as `pending`; mark `status: approved` and those videos become uploadable.


## v7 - Claude brain + three commands (Khabar Yaha Waha Ki)

Put your Claude key in `.env`:  `ANTHROPIC_API_KEY=sk-ant-...`  (Gemini key stays for the free natural voice).

| Command | What it makes |
|---|---|
| `python -m dub_agent shorts` | Researches today's gaming, esports (BGMI, PUBG, Valorant, EWC, PMGC...), creator and entertainment news, makes **4 Shorts** (`--count 3` for 3). If one fails, a spare topic is used so you still get the number you asked for. |
| `python -m dub_agent long` | **1 long video** (about 10 min): a deep dive or a weekly roundup, whichever is hottest. `--minutes 8`, `--focus gaming` |
| `python -m dub_agent ask "your topic or question"` | Researches YOUR subject on the web, finds footage, makes Shorts (default) - `--format long` or `--format both` |

Every run ends with an estimate of what it cost on your Claude credits.
Claude: topics + scripts (Sonnet), research + footage frame scans (Haiku), live web search for facts.
Change models/limits in `config.yaml` under `anthropic:`. Without a Claude key the agent falls back to Gemini.


## v8 - cheaper, hype scan, animated covers, subscribe reminders

- **Cost:** one research pass per run (Haiku + 3 web searches) is shared by every video; Sonnet only writes,
  with its instructions cached; 1 extra fact-check search per Short. About 6-8 cents per Short.
  Cheapest: `short_script_task: fast` under `anthropic:` in config.yaml.
- **Hype scan (free):** newest videos + streams of Indian creators, esports orgs and reality-show channels,
  ranked by views per hour. A hyped video is used as that Short's footage. Edit the list in config.yaml:
  ```
  news:
    watch_channels:
      gaming: ["@S8ULGG", "@GodLikeEsportss", "@officialscoutop"]
      entertainment: ["@jiohotstarreality", "@MTVIndiaa"]
  ```
- **Every Short:** animated cover (badge + big headline with yellow key words + logo) in the first 1.6 s,
  a SUBSCRIBE KARO reminder halfway, an end card (logo, channel name, SUBSCRIBE -> SUBSCRIBED), a spoken
  subscribe line at the end, 1080p footage, and a ready-to-pin comment in upload.txt.
  Logo: assets/brand/logo.png


## v9 - the agent finds, decides and learns by itself

- **Trend scout (free):** every run searches YouTube for what is blowing up today (BGMI, esports, streamers,
  vlogs, GTA 6, trailers, Bigg Boss, Roadies, Splitsvilla, Shark Tank, Bollywood...) from ANY channel. Channels that
  keep showing up with 100K+ views join the watch list automatically (up to 40, forgotten after 30 days quiet).
- **Strict editor:** every candidate is scored on hype, freshness, visual, India relevance, novelty and clarity;
  only strong ones are made, rejected ideas are printed with the reason.
- **Memory:** the agent remembers what it made (14 days) and won't repeat a story without a new development.
- **Learns from real views:** reads your channel's public view counts + benchmark channels (Flagrant) each run,
  and the topic picker does more of what worked and less of what flopped. See it any time: `python -m dub_agent learn`
- **Packaging review:** a second pass scores title / cover / hook and rewrites anything under 8/10 before voicing.
- **Clearer voice:** rumble cut, gentle compression and presence boost on the narration (`voice_polish`).
- Memory lives in work/memory/ on your laptop (not uploaded).


## v10 - one proven niche + moment mining

Data (Dec 2026): our 26 Shorts mixed 6 topics (best 2.8K, Hollywood/OTT trailers 85-570 views); the benchmark's
last 30 are ~all "Indian creator did X in GTA 6" (8K-842K). So:
- **Default focus = gaming:** Indian gaming creators + the games they play + Indian esports. (`--focus entertainment`
  still works - better on a second channel.)
- **Moment mining:** for the hottest Indian creator videos/streams, the agent reads YouTube's "most replayed" graph,
  downloads only those spots, and Claude describes what happens - each one becomes a Short with guaranteed footage.
  Settings: `news: moment_videos: 5, moments_per_video: 2`.
- **Watch list:** 29 Indian creators/orgs (Techno Gamerz, Total Gaming, Mythpat, Live Insaan, GamerFleet, BeastBoyShub,
  Triggered Insaan, RawKnee, Desi Gamers, Rachitroo, Fukra Insaan, Antaryami, Chapati Hindustani Gamer, ShreeMan,
  Joker Ki Haveli, RON Gaming, CarryMinati, Scout, Mortal, Jonathan, Payal, Gyan, Dynamo, Snax, 8bit Thug, S8UL,
  GodLike, Team Apex) + whatever the scout learns.
- **Titles:** English, creator name first, specific action, short twist ("...It Was a Robbery 🎮").

## v13 - you choose, it follows live events, Flagrant-style covers + graphics (12 Dec 2026)
Built from a side-by-side of Flagrant Gaming's "GTA 6 Won Game of the Year" Short and ours on the same story.

**New way to run (recommended):**
```
python -m dub_agent options            10 rated Short ideas (research only, ~4-5 cents, nothing rendered)
python -m dub_agent pick 2 5           make the two you chose (numbers from the list)
python -m dub_agent options "PMGC 2026"   ideas only about your subject
python -m dub_agent shorts             no questions: the 2 strongest ideas, made straight away
```
The list is also saved as `output/<date>_options/OPTIONS.txt`. [EVENT] = a live/just-played esports event,
[MOMENT] = a creator's most-replayed moment (footage guaranteed).

**What changed**
- Event radar: every run checks the official broadcasters (PUBG MOBILE Esports, PUBG Esports, Krafton India Esports,
  BGMI, Free Fire, VCT, EWC, NODWIN) and the big Indian orgs (S8UL, GodLike, Scout, Jonathan, Mortal, Team Insane...)
  for streams that are LIVE or finished in the last 48 h. A live major event (PMGC/PGC/BGIS/EWC...) always gets
  an option (and a slot in `shorts`), the digest searches its latest result, and the broadcast's most-replayed
  spots are mined as footage. Edit the list in config.yaml -> news: event_channels.
- Covers like the benchmark: a dramatic AI scene (your GEMINI_API_KEY, newest "Nano Banana" image model, ~4 cents,
  grounded on a real frame of our footage) + the subject in giant white Anton letters + a yellow hook banner + the
  creator's facecam. No image access -> the sharpest real frame is used. `cover_ai: off` to turn it off.
  For a clean face cut-out: `python -m pip install rembg onnxruntime` (optional).
- On-screen graphics: one dark section pill per beat above the captions ("GTA 6 WINS GOTY", "MY TAKE", "+ FOLLOW"),
  data cards at the top when the story has numbers (checklist that ticks, meter, scoreboard, versus poll at the end).
  The old top chip is off.
- Footage: 4 source videos per Short and a new picture on every cut (our GOTY Short sat on one podium shot for 30 s).
  The log shows "shots: N cuts from K source video(s)"; one-source Shorts get a QA note.
- Scripts: title = cover = hook = first shot (same promise); conflicting numbers are settled from the official source
  and never shown as doubt ("10 ya 8?"); our take labelled MY TAKE; the last line is an either/or poll.
- Fonts ship with the agent (assets/fonts: Anton, Montserrat - free OFL licence). Nothing to install.
- Default is 2 Shorts per run.

### v13.1 - official fact check + the channel's own sign-off
- Every number, rank, score, prize and count in the narration, labels, data cards, title and cover is checked
  after the script is written: first ONLY on official sites (Liquipedia, pubgmobile.com, pubg.com, Krafton/BGMI,
  EWC, VCT, Rockstar, The Game Awards, Wikipedia...), then on big outlets (AFK Gaming, Sportskeeda, Dexerto, IGN...)
  plus what the creator says in the source video. Wrong ones are corrected, unverifiable ones are taken out, the
  log shows "FIXED: 11th -> 9th", and facts.json -> fact_check lists every check with its source (~2-3 cents).
  Add sites in config: news.official_domains / news.trusted_outlets.
- Every video now ends with: "Gaming aur entertainment ki khabar sabse pehle? Subscribe karo Khabar Yaha Waha Ki!"
  (change it in config: news.cta). The writer only asks the either/or question before it.

### v13.2 - official standings from the broadcast + a final review before voicing
- Esports: the agent downloads the last 20 minutes of the organiser's own broadcast VOD (e.g. PUBG MOBILE Esports
  "PMGC Grand Finals Day 1"), finds the overall standings screen and reads it. That table beats every website.
  Why: on 12 Dec the sites disagreed (9th / 10th / 11th - three teams were tied on 28 points), and the checker
  took one outlet's 11th. Now a rank needs the official table, an official site, or two outlets that agree;
  disagreeing sources = the rank is not said at all.
- Final review (last step before the voice): rule checks for a question asked twice, repeated lines and a double
  sign-off, then an editor-in-chief read (Sonnet, ~1-2 cents) that fixes duplicates, contradictions between
  narration / labels / cards / cover / title, and broken flow. Log lines: "review fixed: ...".
- Bug fixed: v13.1 appended a second question line when the writer's own question had no "subscribe" in it.

### v13.3 - pictures match the words, no "Hamari raay", smart last question (14 Dec 2026)
- Footage: a Short cuts only between the scenes the writer picked for that line ("scene" + "scenes"), whose
  descriptions match what is said. v13 filled cuts with "any other video" -> a GTA trailer under Techno's wall jump.
  The final review now sees what each line SHOWS and swaps scenes that don't match.
- The take is said plainly - "Hamari raay / Meri raay / Seedhi baat / My take" are removed from voice, captions
  and labels (and the HAMARI RAAY label is off).
- The last question must be about this story's open stake, use its names, be answerable in one word and not be
  answered in the video already; the final review rewrites generic ones. No "comment karo" filler.
- New sign-off: "Gaming aur entertainment ki har badi khabar ke liye, subscribe karo Khabar Yaha Waha Ki!"
- Topic picker rejects routine uploads ("X Explored Vice City, Episode 11") - only something specific that happened.

### v13.4 - Opus 5.5 writes, Opus 5.5 watches
- Script + title/cover check now use Claude Opus 5.5 (config: anthropic.script_model, short_script_task,
  long_script_task, title_task - set back to "write" for Sonnet). Everything else is unchanged.
- New last step: Opus watches every finished Short (2 frames per line + the cover, with captions/cards as viewers
  see them), scores how well each picture matches its line, and gives UPLOAD / FIX FIRST / SKIP with concrete fixes.
  It is written at the top of upload.txt and in REVIEW.txt / review.json. Rate any older video by hand:
  `python -m dub_agent review "output\...\short_01"`. Turn off: anthropic.video_review: off.
- Every video's upload.txt starts with what it cost and how much of that is the Opus extra.
- v13.5: the automatic Opus video review is OFF by default (cost). Opus still writes the script + title.
  Review a video only when you want: `python -m dub_agent review "output\...\short_01"` (~7 cents).

### v13.6 - no more hangs, no more stale stories (15 Dec 2026)
- Hang fix: ffmpeg runs with its output in temp files and a hard time limit; on a time-out the whole process
  tree is killed (taskkill /T /F). Before, Windows could leave ffmpeg stuck in the Intel GPU driver while Python
  waited on its output pipe forever - the 1-hour "stuck" runs. Ctrl+C now stops ffmpeg too.
- GPU encoder: tested with a real 1080x1920 render at start; if h264_qsv fails or hangs once, the agent uses
  libx264 (CPU) for 7 days (work/memory/encoder_bad.json - delete it to try the GPU again). Shots switch to libx264
  instead of turning into text cards.
- Broadcast standings download is limited to 4 minutes (12 min of the VOD) and runs in its own process.
- Stale stories: every Short gets one targeted search (~1 cent) that returns the date of the newest event and
  whether the title's event really happened. Older than 7 days or not found -> the Short is stopped BEFORE the
  Opus script is paid for, with the reason in FAILED.txt. The digest only takes last-7-day developments, the
  picker must not title one event on another event's facts, and the writer/final review keep old background to one
  dated line ("June mein...").

### v13.7 - downloads can't hang the run
- YouTube changed its player around 14 Dec; the old yt-dlp could not solve its "n challenge"
  ("a.addOnDisposeCallback is not a function"), so downloads crawled forever. Update:
  `python -m pip install -U "yt-dlp[default]" yt-dlp-ejs` (requirements now ask for yt-dlp 2026.12.12+).
- Every yt-dlp download now runs in its own process with a time limit (moments 2 min, HD 5-6 min, broadcast
  standings 4 min) and re-extracts when throttled. A stuck download is skipped, never the whole run.
- The agent warns at start when yt-dlp is more than 10 days old.
- Word sync / transcripts run on the CPU by default (the GPU path needed CUDA's cublas64_12.dll).
- v13.8: creator stories (a stream, an upload) are proven by the creator's own fresh upload - research gets it as
  primary evidence and the freshness gate accepts it. Before, "Live Insaan finished GTA 6" was stopped because no
  news site had written about the stream. Re-run `pick` on a Short stopped as STALE and it researches again.

### v14 - footage that shows the story, finished events only (15 Dec 2026)
Built from two bad Shorts: "Revenant XSpark 43 points in 3 games" (a mid-day table, told over Google Play ads)
and "Techno rented a $500K Lamborghini" (Episode 11 footage, narration about the video's title and views).
- Esports: an event day that is still LIVE is never an option. A result Short needs the FINAL standings of a
  finished day (read from the organiser's own broadcast, or web results marked final) - otherwise it stops before
  the script. The event is named as the organiser names it ("Google Play Arena BGMI Pro Grand Finals").
- Esports footage comes from that finished official broadcast: its most-replayed moments (or samples of the match
  part when there is no graph yet); ads, promos, countdowns and the caster desk are thrown out. Search adds only
  videos whose title names the event and are not trailers/promos.
- Creator stories use ONLY the upload the story is about (matched by title words, newest first - not the
  creator's most-viewed older episode): its most-replayed spots or samples, with transcripts.
- Footage check (Haiku, ~0.2 cents): before the Opus script is paid for, it checks the footage really shows the
  story (the Lamborghini, the match). If not, the Short stops with the reason in FAILED.txt.
- No video reuse: clips from videos our Shorts used in the last 10 days are excluded.
- Scripts tell what happens on screen; narrating a video's title, upload time, views or "episode N" is banned,
  caught by a rule check and fixed by the final review.

### v14.1 - options are checked against the video itself (16 Dec 2026)
- `options` now reads each creator idea's video captions (text only, ~0.2 cents each) and finds the minute where
  the story happens. The list shows [FOUND IN VIDEO at 20:00], [NOT IN THE VIDEO - skip] or
  [BLOCKED: age-restricted - refresh cookies]; good ones are listed first.
- `pick` cuts its footage from exactly those minutes (not random samples of a 10-hour stream), and stops
  immediately - before research spend on scans - when the video is blocked or the story isn't in it.
- cookies.txt lines that were turned into markdown links ("[meet.google.com](http://...)") are repaired.

#### Cookies (needed for age-restricted GTA 6 videos)
YouTube marks many GTA 6 streams 18+. Without fresh cookies from an adult, signed-in account they can't be downloaded.
1. Open a private/incognito window in Chrome/Edge, sign in to YouTube (an adult account).
2. In that same window open https://www.youtube.com/robots.txt
3. Click the "Get cookies.txt LOCALLY" extension (allow it in incognito) -> Export -> save as
   C:\clip-agent\gta-dub-agent\cookies.txt  (do not open/paste it anywhere else)
4. Close the private window right away (otherwise YouTube rotates the cookies and they stop working).
5. In .env:  DUB_COOKIES_FILE=C:\clip-agent\gta-dub-agent\cookies.txt

### v15 - what the numbers say (17 Dec 2026)
Benchmark Shorts (1-2 weeks old): creator moments in GTA 6 102-186K, GTA 6 secrets/glitches/cheats 25-38K, viral
player stunts ~27K. Ours: Techno Episode 11 17.6K, Techno's house 3.2K, every esports standings Short 0.8-1.5K,
Bigg Boss 1-2.7K, movies/OTT under 1.3K.
- Topic picker scores "format" by lane from that data; no forced esports slot any more; at most one event idea,
  only with a dramatic moment, never a points table.
- Trend scout searches the lanes that get views: GTA 6 hindi/gameplay/live, secrets, easter eggs, glitches,
  cheat codes, funny moments, stunts, big Indian creators.
- `options` shows the 5 best CHECKED ideas (asks for 7-8, checks each against its video, drops the failures).
- Covers like the benchmark: "GTA 6" big + a 1-3 word curiosity hook ("STOLEN = MINE?", "BREAKFAST?", "6 STAR?"),
  the background is the frame that SHOWS the story (from the footage check), and the creator's face is the
  sharpest HD facecam frame, much bigger. Install rembg for a clean cut-out:  python -m pip install rembg onnxruntime

### v35 - one surprising moment of a known person, and covers that show the picture (2 Jan 2027)
Compared with The Gaming Kaand, a channel three days younger than ours (public view counts, 2 Jan): typical Short of the last 14
9.8K there, 1.8K here. Same creators, other stories: Jonathan 128K / 2K, GamerFleet 75K / 2K, CarryMinati 35K / 2.5K, Techno Gamerz about
equal - and Techno was 71% of our views.
- **Moments first:** at least half of the meeting's subjects are one surprising thing one known person did, with its end. Between ideas
  with about the same rating the moment is built and made first. Comparisons ("A vs B", subs against views): one in `stats_gap_days`.
- **Two people a day:** one good Short per person and day while somebody else is left; the captions of 16 new videos are read, at most
  two per creator. New on the watch list: Tonde Gamer, Dattrax.
- **Names first:** the known name opens the title and, unless another hook is clearly better, the first line. "Ujjwal" becomes Techno
  Gamerz. "A GTA 6 Player ..." is gone (36-418 views): without a known name the thing leads, and it never fills a thin day.
- **Title + cover step:** after the hook is chosen, titles and cover words are written once more about the story's main event and must be
  understood by somebody who knows nothing: "Poori burger shop looti / SIRF $142?!" instead of "Staff ke baad / PUBLIC BHI?!".
- **Main scene:** the scene a video is named after is looked at first; others covering it is no reason to skip it.
- **Covers** (`news: cover_style: clean`, --plan and daily only): two short lines at the top, the face or action free below. Back to the
  big words: `cover_style: banner`. Without --plan nothing changes.
- **Posting:** DAILY.html gives the same two times every day (`daily: post_times`), a third Short goes to the next day.
- Sexual titles that trend around GTA 6 are never a topic or a source.
- Fixed: a news story about a person was dropped as "told already" because of an unrelated old Short with the same words.

### v34 - one Short from the minutes you choose, Kick included (31 Dec 2026)
```
python -m dub_agent --plan gta --game bgmi --url "<link>@5:10:02-5:10:42" "<link>@28:35-29:20" --story "who is who and what happens"
```
- `--url` takes several links (YouTube or Kick), each with the minutes you want (`@from-to`, more pieces with a comma) and makes ONE
  Short from exactly those pieces, in that order. `--story` = what happens in them: the AI looks at small pictures and cannot
  read the kill feed, so names and results come from you - only write what you have seen yourself. If a clip cannot be loaded,
  nothing is made (no story with a hole in it).
- Comparison cards can say "VS" (two sides) instead of "or" (a question to the viewer).
- **Kick recordings** (dub_agent/kick.py): only the 10-second pieces inside the range are loaded; yt-dlp + ffmpeg fail on a 6-hour stream.

### v33 - the clip cache cleans itself (30 Dec 2026)
`work/news_media` had grown to 100 GB. `daily` now deletes, before and after a run, source clips older than 3 days
(`news: media_keep_days`) and the oldest ones while the folder is over 25 GB (`media_max_gb`), never those of the last 12 hours. Only
video files directly in that folder; `output`, `work/memory` and `work/moments` are never touched. By hand: `python -m dub_agent
clean`. With less than 10 GB free the log says so.

### v32 - events instead of tables (29 Dec 2026)
Five of our last seven Shorts were "A has more subs, B has more views". Reasons: we measure those numbers ourselves, so such ideas passed
every fact check while better ones fell out; a comparison about him could take the Techno slot; and the meeting judged videos by
their titles only. The Shorts that break out are events ("Techno Gamerz Stole a Car in GTA 6, Then Registered It in His Name" 314K).
- **Watch first** (news/watch.py): before the meeting the agent reads the captions + most replayed seconds of ~14 new creator videos
  (nothing is downloaded, every video once) and takes out real events: what he did -> the turn -> the end, with the seconds. The
  Short is cut from exactly those seconds. `daily: watch_first`.
- **Tables:** at most one in `stats_gap_days` (4), never in the star's slot, whatever lane they are filed under.
- The meeting sees what broke out on channels like ours (real view counts), and the jury is calibrated with those.
- **Cards** are bigger and never cut a label; words, cards and button go under the chin by themselves when a face fills the picture; no
  screenshots of profiles, tweets or menus as filler.

### v31 - the Techno Gamerz slot (29 Dec 2026)
Our own last 48 Shorts: Techno Gamerz 3,700 typical views (4 of our top 4), esports 1,200, other famous creators 1,100, GTA 6 with
unknown players 406. So `daily` always looks for one story about him and makes it first:
- reads both his channels (Techno Gamerz + Ujjwal), a month back, without videos we already used;
- six ideas of his own, written with our earlier Shorts about him and their views in mind, rated by the same strict jury;
- his best idea (5+) is Short 1, also before a 7+ about somebody else. Same checks as always (facts, answer, clips, review);
- no idea passes, or two of his Shorts fail: the day goes on with the others.
Settings: `daily: star_slot: {"Techno Gamerz": ["@TechnoGamerzOfficial", "@UjjwalGamer"]}`; `{}` = off.

### v30 - early or not at all (28 Dec 2026)
The BGMI 4.7 Short came 40 days after the release; a Short about it had 1.3M views a month before. For news, esports and trends:
- **Told already?** Two free searches per idea: 4+ Shorts with 10K+ views older than 3 days, or one with 300K+, = the idea is dropped
  before the jury (`too late: ...` in the log).
- **When did it happen?** The fact check returns the date of the event or release. Older than `daily: max_age_days` (3) = dropped.
  Officially announced things that are still to come are welcome.
Stories, comparisons and moments about creators have no such limit.

### v29 - what the run of 28 Dec showed (28 Dec 2026)
Five Shorts were tried, one was finished (5.9). Why, and what changed:
- **Internet.** The connection dropped at ~19:29; four Shorts "failed" within 15 minutes. Now every step waits for the internet (up
  to an hour) and goes on; an idea is never marked as failed for it. Runs of the last 48 h that lost Shorts this way are reopened:
  `python -m dub_agent daily` makes them from the clips that are already there.
- **Our own proof was deleted.** "3x the views" came from our channel measurement, but v26 dropped that line as "a website's number", so
  the fact check rewrote title, hook and script. Measurements ("MEASURED ON YOUTUBE (latest uploads)") now stay, and comparisons that
  follow from them count as proven.
- **Repairs that could not work.** A card with "25.7 crore" was refused because the fact says 257M; clips found in a rejected round were
  thrown away. Both fixed. Almost black / white / one-colour pictures are now found by code.
- **Webcam.** Its position is read per shot from the real frame (98 % overlap in a test); one box per scene cut faces in half.
- **Thin days.** 5-7 with correct facts = FILLER: may be posted when there is nothing better. Below 5 or wrong facts = HOLD. Two postable
  Shorts and no 7+ idea left = the day is done.
- **Time.** Ideas took 88 minutes for ten; now it starts making Shorts after a few good ones and builds more only when needed. One
  numbers comparison ("versus") a day. The question on the end panel is never cut off.

### v28 - one channel voice, a person's words, and hours less waiting (27 Dec 2026)
**Voice.** The Shorts of 26 Dec had another voice: a speaker check gives 0.93-0.96 between our earlier Shorts, 0.99 between the
new ones, 0.76-0.83 across. When the Gemini voice fails or reaches its daily limit, the old code continued with a free robot voice
- and every repair round recorded a new take. Now Shorts use only the channel voice (Sadachbia) on one Gemini model, recorded ONCE
per Short after all repairs. At the limit the Short waits (`STOPPED: today's limit of the gemini voice ...`) and the same command
finishes it later (within 36 h). `news: same_voice: false` brings the old fallback back.
**Time.** The daily run took ~5 h because every repair round downloaded, cut and rendered in 4K. Repairs now run on drafts from the
small preview clips (measured: 8 s instead of 95 s for a 16 s Short); the 4K download, render and voice happen once, plus at most
one picture repair. Videos download side by side; ideas without an answer are dropped before their clips are downloaded. The log
ends with "Where the time went".
**Words.** The humanizer rewrites tables into talk: at most ~3 numbers per Short, one per line, Indian counting (10.1 million ->
1 crore, 2.78 million -> 28 lakh, also done by code), the rest as comparisons.
**Ending.** The 7-second advert after the question is gone: a short pause, then one of three short lines (`news: cta: lines`), one
clean panel with the question and the button, no captions on top of it.
Also: no second Short about the same person on a day while there are others. `--plan fix <folder>` gives an older Short all of this:
the channel voice, the new words and the new ending.

### v27 - what the first real daily run taught us (26 Dec 2026)
That run ended with 0 ready Shorts: one HOLD (6.5), one failed render, and no backups.
- **Only original channels.** "END OF AN ERA" was an edit by the fan page "Techno Gamerz Exclusive" and was told as his words. An
  unverified channel with a video about a known creator is never used; the writer is told whose video each clip is.
- **A story needs an answer.** After the facts are in, a check asks what the viewer learns. "Not confirmed" / "nobody knows", or a
  claim the facts do not carry = the idea is dropped before any video work.
- **Backups.** A Short that fails or stays below 7 is replaced: the next idea is made, and if none is left the next subjects of
  the meeting are built (`daily: build_max`). A technical failure is tried once more first.
- **Render watchdog.** A render is stopped after 120 s without a new frame (was: 20+ minutes by the clock) and tried in up to
  three ways. The computer no longer goes to sleep by itself during a run (closing the lid still stops it).
- **Nothing over the face.** With the webcam on top, cards, the poll and the subscribe button sit on the game half; on a full-screen
  face they go under the chin. The webcam no longer shows up a second time in the game half.
- Look-alike pictures that are still there after the second choice are removed. Court cases are no longer made.

### v26 - repairs until only small points are left; numbers from YouTube itself (26 Dec 2026)
**Repair.** The Live Insaan Short ended at 6.1/10 because the repair step could not do what the review asked for (move words off
a face, add a number card, fetch Akai Onna) and gave up after 2 rounds. Now:
- it can change pictures, words, labels, cards (numbers only from the facts) and caption position, cut a line (one per round),
  and download new footage in every round;
- every round starts from the best version so far; a repair that made it worse is thrown away and not repeated;
- the review sorts its points into MAJOR (a viewer notices) and minor, and first checks whether its last points were fixed;
- done = 8+ average, nothing under 7, no line under 6, no MAJOR point, at most 2 minor ones. At most 5 rounds
  (`news: review_fix_rounds`), or until 2 rounds in a row bring nothing: then the footage or the story is the problem, and the
  Short is marked HOLD / "still not a pass".

**Numbers.** "13 million views" for his Granny videos came from a wiki; YouTube shows 65M. Views and subscribers now come only from
the creator's own channel: subscribers + the COMPLETE list of videos and streams (read once a day per channel, free). What a
website says about them is dropped, and code compares every "X million views / subs" in script, title and cards with YouTube.
`--plan` / `daily` only. Creators are found through `CHANNELS` in news/desk.py; add more under `news: desk_channels:`.

### v25 - ONE COMMAND A DAY (25 Dec 2026)
```
python -m dub_agent daily            # or double-click START_DAILY.bat (it also gets the latest version first)
python -m dub_agent daily --ideas    # only the rated list, makes nothing
python -m dub_agent daily --count 2  # at most 2 Shorts        --new = do not continue an unfinished run
```
Uses the Claude plan by itself (never the paid API unless you add `--api`). All older commands work as before.
1. **News desk** (free, ~20 s): creator heat, ~30 channels' uploads, GTA 6 + BGMI radar, tournaments, community channels
   (Kiwos YT, TalkEsport... as leads, never as facts or footage), trending games, and every creator's subscribers + normal
   views, remembered daily - after some days it can say who gained how much, measured by us.
2. **Meeting**: ~18 ideas in six lanes (news, story, versus, moment, esports, trend), then a second draft that answers the jury.
3. **Rating /10**: fans, curiosity, payoff, comments, can it be shown (strict jury) + heat, freshness, how our own viewers
   reacted to that name (measured) + hook and proof once the idea is built. 7+ is made (max 4); a thin day is filled to 3
   with 5-7 ideas, marked "Filler". Settings: `daily:` in config.yaml. A rating is an estimate, not a promise of views.
4. **Hook lab**: ~14 hooks in eight shapes, four strict "viewers" vote, their complaints go back for a second try.
5. **Making**: script -> humanizer -> casting -> storyboard -> voice -> render -> review -> repair.
6. **DAILY.html** opens: watch, copy title / description / tags / comment, posting time, why every idea won or lost.
Plan limit reached? Nothing is lost: the same command continues where it stopped (within 14 hours).

Clips that repeat / don't match (Triggered Insaan Short): clips were fetched for the person only, so "Granny" and
"Minecraft" were told over one night-drive game. **Casting** now fetches footage for every game / person / team the script
names (`news: cast_max`), and code compares the pictures: the same or a look-alike picture in two lines is sent back.
Repair an old Short: `python -m dub_agent --plan fix "output\<run>\short_01"`.
**Covers**: up to 6 finished versions, the best at phone size wins; the headline goes below the face on real frames.
Never made: relationships, family, health, religion, police cases, leaks, a person's death.

### v24 - creator stories: the new main lane (25 Dec 2026)
```
python -m dub_agent heat                              # FREE, ~5 s: which creators / trends get the views today
python -m dub_agent --plan stories                    # 6 news / story / moment ideas about hot Indian creators
python -m dub_agent --plan stories --about "Jonathan"
python -m dub_agent --plan pick 1
```
What YouTube showed on 25 Dec 2026 (public view counts):
- GTA 6 fades for the Hindi audience: 6 of 9 creators we could compare get 1.5-2.3x more views on their other
  games (small samples; Techno Gamerz is the big exception: GTA 6 does twice as well for him); today's top 20
  "GTA 6 hindi" videos: 0.5M views, "Sheru Bhai": 16M, BGMI: 6.7M. Flagrant: median 19.5K over 48 Shorts, 5.9K newest 15.
- The PERSON wins: @MinX-Plainer (~108 subs) 67K and 60K, @UnseenTheorist (~191 subs) 76K and 59K, all with why / how /
  rivalry stories about Techno Gamerz, Scout and Jonathan. Their other Shorts did 50-2,700: the subject decides.
- Ours: median ~600 on the newest 15; best 21K = Techno Gamerz.
How it works: heat of ~40 names from this week's Shorts (views + age) -> Claude picks subjects with evidence -> web
research: under 2 sourced facts = no Short; a false viral claim is replaced by what IS confirmed -> clips from the
creators' own channels first, never TV / film footage -> storyboard, voice, review and repair as before.
Real people: no rumours as facts, no private life, both sides of a dispute.
Add names: news: people: {"Name": "regex as written in titles"}. `gta`, `secrets`, `radar` still work.
Also fixed: outlier learning now reads the views of the last ~48 Shorts of narrator channels (news: outlier_channels).

### v23 - the agent looks at the pictures, reviews and repairs the Short by itself (24 Dec 2026)
- Before the voice: Opus sees real frames of every downloaded clip and picks the exact seconds for every line (and the
  cover). A moment the script needs but no clip shows is looked up in the source video and fetched; if it isn't there,
  the line is rewritten to what the pictures show. The editor uses exactly these shots, never "the next best scene".
- After the render: review -> repair -> render again (news: review_fix_rounds; see v26). It passes at 8+ average
  with nothing under 7; the best version is kept. REVIEW.txt starts with e.g. "AUTO-REPAIR: 5.8 -> 7.4 -> 8.2 /10".
- Repair a Short you already made:  python -m dub_agent --plan fix "output\<run>_options\short_02"
- Fixed: info cards stayed on through the next line; dark clips jumped up to 3 s ahead (wrong picture under water / at
  night); black bars with subtitles inside were not cropped; two subscribe labels; very dark clips are brightened
  (news: lift_dark); the reviewer saw only half of the checked facts; its title suggestions are in English now.
- Runs on the Claude plan (--plan). With the paid API it stays off (news: storyboard: true turns it on, ~5-10 cents a
  look). A Short takes longer: up to 3 renders and about 5-8 extra Opus calls of the plan's limit.

### v22 - sharper picture: 4K sources (24 Dec 2026)
- Why Shorts looked soft (faces most): a Short uses only a small part of the wide video, so a 1080p source was blown
  up 1.8x for a full-screen shot and 2.5-3x for a facecam. Clips cut from videos over 15 min were also re-compressed
  at ffmpeg's default quality before editing. The final file itself (1080x1920, 7-11 Mbps) was fine.
- Now: the best quality YouTube has, up to 4K (news: footage_height: 2160), for exactly the seconds the edit uses,
  cut near-lossless, scaled with lanczos. If the 4K download fails, the same seconds are fetched in 1080p.
- The log prints "source picture quality: 2160p". 1080p there = the creator uploaded nothing better, or 4K failed.
- Slower downloads and more disk in work/news_media. Slow PC or connection: footage_height: 1440 (or 1080 = before).
- Re-rendering an older Short fetches the better picture too.

### v21 - secrets list: surprising things in GTA 6 from ANY date + new title rule (23 Dec 2026)
```
python -m dub_agent --plan secrets            # 6 ideas: easter eggs, hidden places, strange creatures, "can you do this?"
python -m dub_agent --plan secrets --count 10
python -m dub_agent --plan pick 2             # same pick as before
```
- Why: Flagrant's four biggest recent Shorts (23-45K) are about ONE strange thing in the game, up to weeks old, cut
  from several clips. Our 24-hour list (`gta`, unchanged) can't find those; this second list can.
- Subjects: 14 YouTube searches over the last month + the CHAPTERS of "50 secrets" videos (one secret each, with its
  exact time) + headlines + r/GTA6. Claude picks visual, single subjects; never what Flagrant or we already made,
  nor what the last 7 days' lists offered.
- Clips: up to 3 different videos of the same subject, only the minutes that show it. A video that turns out not to
  show it is dropped, and the scene numbers are translated so the Short still cuts the right clips.
- Facts: one web search per subject; only facts with a source URL reach the script, rumours are marked as rumours.
- Title rule (gta + secrets + script): a YouTuber's name goes into title / hooks / cover only if our viewers know it
  (news: famous_creators). Others: the thing itself (v35). The credit in the description stays.

### v20 - early radar: what is going viral in the last 24 h, before everyone has it (22 Dec 2026)
```
python -m dub_agent radar                         # FREE, ~10 s: GTA 6 breakouts + rising topics (no Claude calls)
python -m dub_agent radar --game bgmi --hours 6   # only the last 6 hours
python -m dub_agent radar --every 30              # keep scanning, beep on a NEW breakout
python -m dub_agent --plan gta                    # ideas from what is breaking out now (last 24 h)
python -m dub_agent --plan gta --hours 6          # only the last 6 hours
python -m dub_agent --plan gta --url "<video>"    # ideas from one video the radar found
```
- Before: videos up to 72 h old, sorted by creator priority - a 60 h old star video beat a breakout of today.
- Now: YouTube search "uploaded today / last hour" for ANY channel (real, hour-accurate upload ages) + the watch
  list, ranked 0-100 by: views against that channel's OWN normal at the same age, views per hour (really measured
  from the 2nd scan on), freshness, rising phrases, star/Hindi bonus. Minus: plain "rank push live" streams, other
  scripts, under 10K views, topics a reference channel already posted.
- `gta` uses the last 24 h (news: fresh_hours); 48 / 72 h only on a day with too few videos, and says so.
- Very fresh videos have no replay graph and often no captions: their moments are now found by LOUDNESS (shouts,
  crashes, crowd) from the smallest audio track. Streams still running are skipped.
- Ideas are ordered by moment quality (60 %) + radar score (40 %) and show a NOW: line.
- Channel handles checked with YouTube search: 19 were dead, abandoned or wrong (@TGG was a school choir) -> replaced or removed (TGG,
  Kai Cenat Live, Goldy, Neyoo, BGMI official, Nought, IlloJuan, SPower, Goblin, ClutchGod...); Sid, Regaltos and
  Hastar added.
- "x normal" is an estimate from a simple age curve: read it as weak / normal / strong.

### v19 - BGMI too: `gta --game bgmi` / `--game all` (22 Dec 2026)
```
python -m dub_agent --plan gta --game bgmi     # BGMI ideas only
python -m dub_agent --plan gta --game all      # GTA 6 + BGMI ideas in one list (each tagged [GTA 6] / [BGMI])
python -m dub_agent --plan gta                 # GTA 6 as before
```
- BGMI candidates: the newest BGMI uploads/streams (last 48 h) of the watch list + the FINISHED official tournament
  broadcasts and org watch parties from the event radar (KRAFTON India Esports, BGMI, NODWIN, S8UL, GodLike...).
  Live streams are skipped (not finished, can't be cut yet).
- Order: news: bgmi_stars (Scout, Mortal, Jonathan, Snax, Thug, Joker, Dynamo, GodLike, S8UL, Team Insane, then the
  official channels), one video per channel.
- Moments: most-replayed spots + the clutch / 1vN / chicken dinner / final circle / rage / celebration found in the
  captions. On a tournament broadcast, ads, the caster desk and countdowns are marked junk.
- Ideas are built on ONE decisive on-screen moment - creator moments and dramatic Indian-team moments, never a
  points table (our standings Shorts got 0.8-1.5K views), only numbers readable on screen.
- Add another game: one entry in dub_agent/news/gta.py GAMES + its creators in config.

### v18.2 - fix: pictures did not match the voice-over (22 Dec 2026)
- Bug: a scene number like "v1#5" meant the 5th of the best 14 scenes to the script writer, but the 5th of the
  best 40 to the video editor (and the 5th of 30 to the gta idea writer). With 14 or fewer scenes per video they
  agreed; gta now watches 4 moments (~25-30 scenes), so the editor cut different clips than the script described
  (Total Gaming seaplane Short: a wardrobe and a kitchen under "dirt bike" and "seaplane").
- Now every scene has ONE number per video, by time, used by the idea writer, script writer, fact check and editor.
  The script writer also sees all scenes of a gta idea (30, not 14), so the idea's key scenes are available.
- Shorts made before this fix: just re-render them - the editor reads an old script with the numbering it was
  written with:  python -m dub_agent rerender "output\<run>_options\short_01"

### v18 - opt-in: Claude Code on your Claude plan (no API credits) + smarter ideas, hooks and review (21 Dec 2026)
**Nothing changes unless you add `--plan`**: every command still uses your API key / Gemini as before.
`python -m dub_agent --plan gta` runs every Claude step through Claude Code (`claude -p`, logged in with your
Claude account) on your Pro/Max plan - no API credits. ANTHROPIC_API_KEY is removed from those calls on purpose
(with it, Claude Code would bill the API). Plan limit reached -> the run stops and says so; run again after the
reset or without --plan. Always-on: `DUB_BRAIN=plan` in .env. Full step-by-step setup: **SETUP_PLAN.md**.

`gta` ideas (footage first, now deeper):
- watches up to 4 hyped moments per video: YouTube's most-replayed spots AND the most exciting minutes in its captions
- writes up to 2 ideas per video, each with 3 hooks (A curiosity / B stakes / C creator + surprise) and why, the
  recommended one marked *, 3 cover lines, a viral score + reason and a ready ChatGPT thumbnail prompt
- learns from our winners/flops, the benchmark's best titles and OUTLIER Shorts (2.5x+ a reference channel's median
  views: news: outlier_channels) - their title shape, never their topic
- `gta --wide` adds GTA 6 videos trending on YouTube search (viral player clips)
- pick writes THUMBNAIL_chatgpt.txt in the Short's folder (paste it into ChatGPT, attach a facecam frame if wanted)
Script: the chosen hook is the first line; a "humanized" voice rule (friend telling it, lekin/toh chains, no filler,
never "is clip mein dikh raha hai").
Review (free on the plan, so it runs on every Short): 8 scores - hook, readability, motion, variety, composition,
accuracy, sound sync, scene match. UPLOAD only with an average of 8+ and nothing under 7, else FIX FIRST + fixes.

### v17.1 - never the creator's own voice (18 Dec 2026)
- A Short played 2-3 s of the creator's real voice: the script writer could mark a beat "raw" (play the original
  audio, no narration). Raw beats are now OFF: the writer is told never to use them, they are removed when the
  script is read, and the renderer drops any left in an older script.json (a raw beat that also has narration is
  simply voiced). Only our voice-over + music + sound effects are heard. (Opt back in: news: allow_raw_audio: true.)

### v17 - `gta`: footage first, the simple way (18 Dec 2026)
```
python -m dub_agent gta          # newest GTA 6 videos -> their best moments -> Short ideas (~1 cent per video)
python -m dub_agent pick 1 3     # make them (same pick as before)
```
- Takes the newest GTA 6 uploads/streams (last 72 h, title names GTA) of the watch list - star creators first, one
  video per channel, never a video a Short used in the last 10 days. IRL / BGMI / non-GTA videos are skipped.
- Downloads only its best 40-60 s spots (YouTube's most-replayed graph; for a fresh video, the most exciting
  minutes found in its captions), watches them, and THEN writes the idea from what is on screen. A clip with no
  story (menus, driving around) is skipped. So the footage check can't fail at pick - the idea IS the footage.
- No news feeds, Google News, Reddit, event radar, trend scout, research digest or topic-picker call (that one
  alone was ~17 cents). No web research at pick either: the facts are the clips + what the creator says.
- Settings: news: gta_videos (8), gta_max_hours (72). `options` still exists for news / BGMI / events.

### v16.4 - GTA 6 first, then BGMI; global stars only when they play a game (17 Dec 2026)
- Moment miner order: every star's GTA 6 upload first, then BGMI and the rest; inside each group the
  star_creators order (Indian GTA stars, Shreeman Legend, IShowSpeed / Kai Cenat / Typical Gamer, then the BGMI
  creators). One upload per creator.
- IShowSpeed, Kai Cenat and Typical Gamer count only when the title names a game (GTA, Minecraft, Fortnite,
  gameplay, mission, ending...) - an IRL / just-chatting live is skipped. Config: news: game_only_stars.
- Topic picker is told the same priority.

### v16.3 - BGMI creators, teams and official channels (17 Dec 2026)
- Watch list + event radar: 8bit Goldy, Neyoo, Revenant, Team SouL, Orangutan, Team XSpark, the BGMI official
  channel (already in: KRAFTON India Esports, NODWIN, Scout, Mortal, Jonathan, Snax, 8bit Thug, Joker, Dynamo,
  GodLike, S8UL...). Event radar now also checks 8bit Thug, Goldy, Joker, Neyoo, Dynamo and the teams for watch
  parties / finals streams.
- star_creators: Scout, Mortal, Jonathan, Snax, Goldy, Thug, Joker, Neyoo after the GTA stars, before the global ones.
- New handles are best guesses; the run lists any it can't read ("could not be read") - send them over to fix.

### v16.2 - GTA VI's top creators worldwide on the watch list (17 Dec 2026)
- Added (Streams Charts launch ranking + biggest GTA channels): IShowSpeed, Typical Gamer, Kai Cenat, Windah
  Basudara, LOUD Coringa, DjMaRiiO, IlloJuan, Nought, SpeirsTheAmazingHD, GTA Series Videos, OneSpot Gaming,
  DarkViperAU, TGG, Shirrako, BenGun, Dimucc. (CarryMinati, Techno Gamerz, Mythpat, Shreeman Legend were already in.)
- star_creators (mined for moments first, in this order): the Indian stars, then Shreeman Legend, then IShowSpeed,
  Kai Cenat, Typical Gamer.
- A handle YouTube can't find is now reported once per run ("could not be read") - fix it in config.yaml.
  If your config.yaml has its own news: watch_channels, add the new handles there (the built-in list is not used).

### v16.1 - fixes from the first v16 run + star-creator moments (17 Dec 2026)
- Free Fire lore / patch-show ideas were dropped for "no FINAL standings": anything from an esports broadcaster's
  channel was treated as a match result. Only a result story needs standings now; the rest use the broadcast as a
  normal source video.
- An idea that names a creator (Techno Gamerz...) must use THAT creator's upload; it was paired with another
  channel's video and only the scan caught it (wasted ~1 cent). Now dropped before any scan.
- Footage check is stricter: the moment the TITLE promises must be visible in a named scene (key_moment_visible).
  Before, "shows the story" passed while saying "the actual moment is not shown" (1-in-a-billion, Indian Theft Auto).
  Options now also print `ON SCREEN:` - what the scanned clip really shows.
- `[MOMENT]` tag was on every scanned idea; it now marks only real most-replayed moments.
- Fact check 400 "The following domains are not accessible": those sites are dropped and the search retried.
- Credits empty: the run STOPS (no Short with no research and a Roman-text voice, no further picks).
- Story locator / footage check token limits raised (every call was being made twice).
- Moment miner now mines the newest long upload of each STAR creator first (news: star_creators, 10 videos) - the
  benchmark's 100K+ Shorts are all one on-screen moment from these creators. Their uploads always reach the picker.

### v16 - options come only from original videos, scanned BEFORE they are listed (17 Dec 2026)
- Bug: uploads from the watch-list channels (GamerFleet, Techno Gamerz...) had no channel name, so a creator story
  could never be tied to the creator's own video - it was treated as news, searched for random footage, and failed
  at pick (GamerFleet Lilyville: "STALE"). The channel name is now read from the channel feed.
- Every option must be built on ONE original upload: a creator's/channel's own video or stream, a most-replayed
  moment, or a finished official broadcast. News-only stories (website guides, sales data, "players found...")
  are rejected by the topic picker and never listed.
- options now does exactly what pick used to do after you paid for it: finds the story's minutes in the original
  video, downloads and scans them, and checks the story is ON SCREEN. Only passes are listed, shown as
  `[SCANNED: channel: video @ mm:ss]`. Events also need the final standings read from the official broadcast.
- pick reuses those scanned clips and never searches YouTube for other footage, so a listed idea can no longer
  fail on "footage does not show the story" or "stale". Expect fewer than 10 ideas on a slow day - that is the point.
- Cost moves from pick to options: ~1-2 cents per idea scanned (~20-35 cents for a full list). Turn off with
  `news: original_only: false` in config.yaml (old behaviour).

### v15.1 - options only show ideas that passed a check (17 Dec 2026)
- Bug: a news story (Beebom: register a tank in your garage) got a random GTA 6 stream as its "source video",
  because the topic name "GTA 6" matched every GTA 6 video. Only a CREATOR story (the creator's own channel, 2+ title
  words in common) gets a source video now.
- News / secret / glitch ideas are checked by searching YouTube for footage of exactly that story (titles only,
  free); no matching video = not shown.
- Creator ideas: the caption check now also reads the description and chapters, judges by meaning (Hindi auto
  captions are poor), says "not sure" instead of "not found" when the transcript is too weak, and a video whose own
  title clearly matches the story is never rejected on its transcript alone.
- Ideas that fail a check are never listed - you may see fewer than 5 on a slow day.
