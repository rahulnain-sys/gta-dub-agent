"""Load config.yaml (+ .env) and the creator permission ledger."""
from __future__ import annotations

import copy
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS: dict = {
    "output_dir": "output",
    "work_dir": "work",
    "series": {
        "enabled": False,             # False = new characters & genre invented for every video (dynamic)
        "channel_name": "",
        "main_character": {
            "name": "Bunty",
            "gender": "male",
            "persona": "25-year-old over-confident Delhi boy who thinks he is the city's biggest don, "
                       "always has a jugaad plan, but is scared of his mummy and his EMIs",
            "catchphrase": "Tension mat le, Bunty hai na!",
            "voices": {"gemini": "Puck", "sarvam": "shubh", "elevenlabs": "", "dummy": "m1"},
        },
        "recurring_cast": [
            {"name": "Pinky", "gender": "female", "persona": "Bunty's smart, sarcastic girlfriend",
             "voices": {"gemini": "Leda", "sarvam": "ritu", "dummy": "f1"}},
            {"name": "Golu", "gender": "male", "persona": "Bunty's lazy, always-hungry best friend",
             "voices": {"gemini": "Fenrir", "sarvam": "manan", "dummy": "m2"}},
            {"name": "Mummy", "gender": "female", "persona": "strict Punjabi mom, threatens with chappal",
             "voices": {"gemini": "Gacrux", "sarvam": "shreya", "dummy": "f2"}},
            {"name": "Inspector Pandey", "gender": "male", "persona": "corrupt, lazy cop always chasing Bunty",
             "voices": {"gemini": "Algenib", "sarvam": "manan", "dummy": "m3"}},
        ],
        "narrator_voices": {"gemini": "Sadachbia", "sarvam": "shubh", "dummy": "n1"},
    },
    "episode": {
        "target_minutes": 10,
        "part_seconds": 120,          # episode script is written part by part (keeps timing accurate)
        "width": 1920,
        "height": 1080,
        "captions": True,
        "caption_size": 60,
        "caption_bottom": 80,
        "words_per_chunk": 5,
    },
    "performance": {
        "scan_workers": 2,            # parts of a video watched by Gemini at the same time
        "tts_workers": 4,             # voice lines generated at the same time
        "encoder": "auto",            # auto | libx264 | h264_nvenc | h264_qsv | h264_amf
    },
    "discover": {
        "target_game": "auto",        # auto = GTA V until gta6_launch, then GTA VI | or force "gta5" / "gta6"
        "gta6_launch": "2026-11-18",
        "allow_gta5_after_launch": False,
        "max_age_hours": 24,          # your creators: prefer uploads from the last N hours...
        "fallback_max_age_hours": 168,  # ...if none, use their best uploads from the last 7 days
        "per_channel_details": 4,     # detail lookups per creator per run (keeps YouTube happy)
        "cookies_file": "",           # cookies.txt exported from your browser (most reliable on Windows)
        "cookies_from_browser": "",   # or: firefox (read your logged-in YouTube session directly)
        "per_channel_recent": 10,     # newest uploads checked per channel
        "pick_top": 4,                # videos used per autopilot run
        "min_duration_min": 6,
        "max_duration_min": 240,
        "rank_by": "velocity",        # velocity = views per hour (best for fresh uploads) | views
        "auto_add_creators": True,    # trend-radar channels go into creators.yaml as status: pending
        "ai_check": True,             # Gemini checks thumbnail + metadata: real gameplay? faceless? not AI/meme?
        "faceless_only": True,
        "ai_check_max": 40,           # thumbnails checked by AI per list (top by views/hour)
        "min_quality": 5,             # 1-10 story-footage quality from the AI check
        "exclude_terms": [],          # your own extra words to reject (e.g. "minecraft", "fortnite")
        "trend_max_age_hours": 48,
        "trend_search_depth": 20,     # newest results per search
        "trend_max_check": 40,        # max videos inspected in detail per radar run
        "trend_topics": ["gameplay", "funny gameplay", "mission gameplay", "no commentary", "roleplay",
                         "gameplay hindi", "mods gameplay", "online gameplay", "police chase", "free roam"],
        "extra_queries_gta5": ["grand theft auto v gameplay"],
        "extra_queries_gta6": ["grand theft auto vi gameplay"],
    },
    "autopilot": {
        "format": "both",             # episode + shorts each run
        "episode_minutes": 12,
        "shorts": 3,
        "upload": True,
        "use_radar_videos": True,     # also use trend-radar videos (pending channels) in the same run
        "cooldown_seconds": 60,       # pause between searching and downloading (only when no cookies are set)
        "max_queue_days": 2,          # don't make new videos if publish slots are already booked this far ahead
    },
    "news": {                         # python -m dub_agent make  (news & entertainment videos)
        "focus": "gaming",            # gaming = Indian creators + games + esports (proven niche) | entertainment | auto
        "shorts_per_run": 2,          # python -m dub_agent shorts (or: options -> pick)
        # spoken sign-off, used only when the script has none. Keep it SHORT: the last 3 seconds decide whether the
        # Short is watched to the end (the old 10-word line was dead air that viewers swiped away from)
        # the last words of every Short: one of these (the old one was a 7-second advert right after the question)
        "cta": {"lines": [["Comment mein batao, aur subscribe kar lo.", "कमेंट में बताओ, और सब्सक्राइब कर लो।"],
                          ["Aur haan, subscribe kar lena.", "और हाँ, सब्सक्राइब कर लेना।"],
                          ["Subscribe kar lo, kal phir milte hain.", "सब्सक्राइब कर लो, कल फिर मिलते हैं।"]],
                "question_roman": "Aapki kya raay hai?", "question_speak": "आपकी क्या राय है?"},
        "media_keep_days": 3,         # downloaded source clips (work/news_media) older than this are deleted; 0 = keep
        "media_max_gb": 25,           # ...and the oldest ones while the folder is bigger than this; 0 = no limit
        "same_voice": True,           # Shorts: only the channel voice (narrator_voices). At its daily limit the Short waits;
                                      # it is never voiced by another engine. false = the old fallback chain
        "cta_pause": 0.4,             # seconds of silence between the last question and the subscribe line
        "fixed_signoff": True,        # every video ends with the cta line above (the writer's own nudge is removed)
        "max_story_age_days": 7,
        "options_count": 10,          # python -m dub_agent options -> this many checked ideas
        "storyboard": "auto",         # look at the real frames to pick every shot + repair after the review.
                                      # auto = on the Claude plan (--plan); true = also with the paid API; false = off
        "humanizer": True,            # read the script aloud once more and fix what no person would say (--plan)
        "cover_style": "clean",       # --plan / daily: clean = face or action free, two short lines on top | banner = the old big words
        "cover_lab": True,            # several finished covers, the best at phone size wins (--plan)
        "cast_max": 7,                # fetch up to this many extra videos for things the script names (0 = off)
        "storyboard_frames": 144,     # frames looked at (one every ~2 s of the downloaded clips)
        "review_fix_rounds": 5,       # review -> repair -> render again until only 1-2 minor points are left, at most this
                                      # many times (stops earlier when 2 rounds in a row bring nothing)
        "lift_dark": True,            # brighten very dark clips (night, under water)
        "secrets_videos": 3,          # secrets: up to this many different videos per Short (same subject)
        # names our viewers recognise: only these go into titles / hooks, for everyone else the thing leads
        "famous_creators": ["Techno Gamerz", "Total Gaming", "Mythpat", "Live Insaan", "GamerFleet", "The Casetoo",
                            "Triggered Insaan", "CarryMinati", "CarryisLive", "BeastBoyShub", "Fukra Insaan",
                            "Shreeman Legend", "Scout", "MortaL", "Jonathan Gaming", "Snax", "8bit Thug", "8bit Goldy",
                            "JokerKiHaveli", "Neyoo", "Dynamo Gaming", "Payal Gaming", "The RawKnee", "Gyan Gaming", "S8UL",
                            "GodLike", "IShowSpeed", "Kai Cenat", "MrBeast", "Tonde Gamer", "Dattrax"],
        "fresh_hours": 24,            # gta: only videos of the last N hours (48 / 72 only when there are too few)
        "radar_channels": 40,         # radar: read the "normal" of this many newly found channels (free)
        "radar_alert_score": 60,      # radar --every: alert from this score (0-100)
        "gta_moments_per_video": 4,   # gta: most-replayed spots + most exciting caption minutes, watched per video
        "outlier_channels": ["@FlagrantGamingHindi", "@TheGamingKaand"],   # reference channels whose OUTLIER Shorts teach title shapes
        "outlier_x": 2.5,             # an outlier = this many times the channel's median views ...
        "outlier_min_views": 10000,   # ... and at least this many views
        "allow_raw_audio": False,     # NEVER play the creator's own voice / game sound in a Short (raw beats off)
        "original_only": True,        # v16: every option comes from an original upload/stream/broadcast and is SCANNED
                                      # before it is listed; pick uses those clips (never a YouTube search)
        "verify_options": True,       # options: find each creator story in its video's captions (~0.2 cents each)
        "footage_check": True,        # Haiku checks the footage SHOWS the story before the Opus script (~0.2 cents)
        "footage_reuse_days": 10,     # never reuse a video our Shorts used in the last N days      # a Short about something older than this is stopped BEFORE the script is paid for
        "fact_check": True,
        "final_review": True,         # last read before voicing: duplicate lines/questions, contradictions, flow
        "broadcast_standings": True,  # esports: read the standings screen at the end of the organiser's own VOD
        "standings_tail_minutes": 12,
        "standings_download_seconds": 240,     # give up on the broadcast download after 4 min (no hang)           # numbers/ranks/prizes checked on official sites first, then big outlets
        "official_domains": {},       # extra official sites per kind: {"esports": ["..."], "gaming": [...]}
        "trusted_outlets": [],        # extra outlets for the 2nd pass
        "channel_name": "Khabar Yaha Waha Ki",
        "cover_seconds": 1.3,         # cover headline at the start of every Short (on screen from frame 0)
        "endcard_seconds": 2.8,       # LONG videos only: animated SUBSCRIBE end card (Shorts end on moving footage)
        "channel_tagline": "Roz ki gaming + entertainment khabar",
        # ---- Shorts look & pacing (Dec 2026 rebuild) ----
        "short_max_seconds": 50,      # a script longer than this is rewritten / trimmed
        "short_speech_speed": 1.06,   # narration tempo for Shorts (pitch is kept)
        "short_max_shot_seconds": 3.0,  # a new shot / new framing at least this often
        "short_tts_chunk_chars": 1000,  # a 38 s script fits in ONE voice take = one consistent delivery
        "short_tail_seconds": 0.3,    # silence after the last word (short = loops cleanly)
        "min_scene_score": 5,         # footage scenes below this are never chosen automatically
        "crop_black_bars": True,      # remove black bars baked into trailers
        "stack_facecam": True,        # face on top / game below, only when a facecam box was really detected
        "motion": True,               # slow zoom / punch-in on every shot
        "grade": True,                # light contrast + saturation + sharpening
        "progress_bar": True,         # thin line that fills up along the top
        "short_header": "off",        # chip = small tag + 2-4 word label at the top | off
        "section_pills": True,        # dark pill with a yellow 2-4 word label above the captions, one per beat
        "data_cards": True,           # checklist / meter / scoreboard / versus cards at the top
        "short_vary_shots": True,     # a new picture every shot (the benchmark cuts every 2-3 s)
        "cover_ai": "auto",           # AI cover scene (Gemini image model) | off
        "cover_image_model": "",
        "cover_in_video": True,       # designed cover = the first 0.7 s of the Short
        "cover_image_seconds": 0.7,
        "cover_face": True,
        "event_radar": True,          # official esports broadcasters + Indian orgs: live / finished events
        "event_channels": {},         # {} = built-in list (news/events.py)
        "moment_videos": 10,
        # the creators the benchmark's 100K+ Shorts are about: their newest long uploads are ALWAYS mined for
        # moments first (what happens on screen -> the idea), whatever their views per hour
        "star_creators": ["@TechnoGamerzOfficial", "@GamerFleet", "@TotalGaming093", "@Mythpat", "@liveinsaan",
                          "@thecasetoopapa", "@triggeredinsaan", "@CarryisLive", "@BeastBoyShub", "@FukraInsaan",
                          "@shreemanlegendliveofficial",
                          # global GTA VI top 3 (Streams Charts) - only an upload/stream of a GAME counts (below)
                          "@IShowSpeed", "@KaiCenatLive", "@TypicalGamer",
                          # BGMI creators: their streams / watch parties are where esports drama happens on camera
                          "@officialscoutop", "@MortaLyt", "@JONATHANGAMINGYT", "@SnaxGaming", "@8bitGoldygg",
                          "@8bitthug", "@Jokerkihavelii", "@NEYOOGAMINGYT"],
        # BGMI ideas (gta --game bgmi): mined first, in this order - creators, pros, orgs, then official channels
        "bgmi_stars": ["@officialscoutop", "@MortaLyt", "@JONATHANGAMINGYT", "@SnaxGaming", "@8bitthug",
                       "@Jokerkihavelii", "@8bitGoldygg", "@NEYOOGAMINGYT", "@S8ULSID", "@DynamoGaming", "@GodLikeEsportss", "@S8ULGG",
                       "@KRAFTONINDIAESPORTS", "@BattlegroundsMobile_IN", "@NODWINGaming"],
        "bgmi_max_hours": 48,         # BGMI: never older than this, even on a quiet day
        # these stars count only when the upload's title names a game (an IRL / "just chatting" live is skipped)
        "game_only_stars": ["@IShowSpeed", "@KaiCenatLive", "@TypicalGamer"],
        # order = priority: the moment miner takes star uploads in this order, newest upload of each
        "caption_upper": True,
        "short_caption_size": 100,
        "short_caption_bottom": 590,  # px from the bottom (keeps clear of the Shorts title/buttons)
        "short_caption_words": 2,
        "caption_font": "Montserrat Black",   # bundled in assets/fonts
        "cover_font": "Anton",                # bundled in assets/fonts
        "accent": "#FFE600",          # spoken word / cards / progress bar
        "accent2": "#3CFFB4",         # numbers and key words
        "brand_color": "#E61A1A",     # tag badge + subscribe pill
        "twist_pause": 0.28,          # seconds of silence (with a riser) right before the twist line; 0 = off
        "twist_flash": True,
        "take_label": "",             # spoken/shown "HAMARI RAAY" removed (v13.3) - the take is said plainly
        "end_question": True,         # comment question on screen during the last line
        "end_subscribe": True,        # subscribe pill during the last line
        "logo_watermark": True,       # small logo top-left for the whole Short (assets/brand/logo.png)
        "sfx_volume": 0.2,            # built-in whoosh / pop / riser / impact; 0 = off (assets/sfx/<name>.mp3 overrides)
        "word_sync": "auto",          # auto = exact word timing when faster-whisper is installed | off
        "whisper_model": "small",
        "narrator_style_short": "",   # "" = built-in direction (hook fast, drop before the twist, rising question)
        "narrator_voices_by_category": {},   # e.g. {"entertainment": {"gemini": "Laomedeia"}} for a second anchor
        "watch_channels": {},         # {} = built-in list (creators, esports orgs, reality shows); see README
        "channel_handle": "@KhabarYahaWahaKi",        # our channel: its real views teach the topic picker
        "benchmark_channels": ["@FlagrantGamingHindi"],  # channels whose winning titles we learn from
        "discovery_queries": {},      # {} = built-in YouTube searches; the scout also learns new channels by itself
        "discovery_min_views": 20000,
        "learn_min_views": 100000,    # a channel with a video this big in trending joins the watch list
        "learned_watch_max": 40,
        "packaging_review": True,     # second look at title / cover / hook before voicing (~0.5 cent)
        "voice_polish": True,         # clarity EQ + compression on the narration
        "shorts_per_day": 2,
        "long_enabled": False,        # long videos off until you pass --long (a too-short "long" video hurts the channel)
        "long_min_seconds": 360,      # a long video under 6 min is not made
        "extra_hashtags_gaming": ["#gamingnews", "#shorts"],   # "#gta6" is added only when the story is about GTA
        "extra_hashtags_entertainment": ["#bollywood", "#entertainmentnews", "#shorts"],
        "channel_footer": "Khabar Yaha Waha Ki — roz ki gaming khabar, Hindi mein. Subscribe karo!\nInstagram: @KhabarYahaWahaKi",
        "long_minutes": 10,
        "short_seconds": 38,          # target length of a Short (was 50; one sample came out at 77 s)
        "videos_per_long": 3,         # footage videos searched per long video
        "videos_per_short": 4,
        "footage_height": 2160,       # best quality YouTube has, up to 4K (faces and 9:16 crops are blown up from a
                                      # small part of the picture); 1440 = lighter for a slow PC / connection, 1080 = old
        "footage_search_depth": 12,
        "footage_min_seconds": 20,
        "footage_max_hours": 6,
        "scan_full_if_under_min": 25, # longer videos/streams: only the hottest windows are scanned
        "stream_windows": 6,
        "auto_add_creators": True,    # footage channels -> creators.yaml as pending
        "voice_engine": "",           # empty = voice.engine (gemini); fallback chain still applies
        "narrator_voices": {"gemini": "Sadachbia", "edge": "en-IN-PrabhatNeural|+0Hz", "edge_hindi": "hi-IN-MadhurNeural|+0Hz", "sarvam": "shubh"},
        "narrator_gender": "male",
        "narrator_style": "energetic Hindi YouTube storyteller, steady natural pace, excited and clear, no long pauses",  # long videos
        "speech_speed": 1.0,          # 1.0 = as recorded, 1.05 = 5% faster; long pauses are squeezed out automatically
        "tts_chunk_chars": 900,
        "max_shot_seconds": 5.0,      # new shot at least this often (keeps retention high)
        "short_layout": "crop",       # crop = fill 9:16 around the action | blurfill = whole frame on blurred bg
        "long_captions": True,
        "headline_max_age_hours": 48,
        "extra_hashtags": ["#gamingnews", "#hindi", "#shorts"],
    },
    "anthropic": {
        "factcheck_searches": 3,      # per pass (official sites, then big outlets) - about 1-2 cents per video
        "factcheck_task": "fast",
        "review_task_final": "write",          # final review with Sonnet (catches duplicates/contradictions)
        "write_model": "claude-sonnet-5-5",   # topic choice + scripts (quality matters)
        "fast_model": "claude-haiku-5-5",     # research summaries + footage scans (cheap)
        "research_task": "fast",               # "write" = research with Sonnet too (better, ~3x cost)
        "short_script_task": "script",         # script = Opus 5.5 | write = Sonnet | fast = Haiku
        "long_script_task": "script",
        "title_task": "script",                # title + cover check with Opus
        "script_model": "claude-opus-5-5",
        "video_review": "off",                 # Opus watches each finished Short: off (default, cost) | short | all
        "video_review_task": "script",
        "digest_searches": 1,                  # web searches ONCE per run (Haiku digest), shared by every video
        "short_searches": 1,                   # 1 targeted search per Short (~1 cent) - checks the story is real + fresh
        "long_searches": 3,                    # fact-check searches for a long video
        "review_task": "fast",                 # packaging review with Haiku ("write" = Sonnet)
        "frames_per_sheet": 9,
        "max_sheets": 6,
    },
    # Claude Code backend (Pro/Max plan): model per task + limits. sonnet / opus / haiku or a full model id.
    "claude_code": {"write_model": "sonnet", "fast_model": "haiku", "script_model": "opus",
                    "timeout_seconds": 900},
    "daily": {                        # python -m dub_agent daily
        "make": 4,                    # at most this many Shorts per run
        "min_rating": 7.0,            # an idea with this overall rating is made
        "filler_rating": 5.0,         # a thin day is filled up with the best ideas from this rating...
        "fill_to": 3,                 # ...until there are this many
        # one Short of every run is about him, when a story passes the checks. Our own channel, 48 Shorts: Techno Gamerz 3,700
        # typical views, everybody else ~1,100 (28 Dec 2026). {} = off; more names = tried in this order
        "star_slot": {"Techno Gamerz": ["@TechnoGamerzOfficial", "@UjjwalGamer"]},
        "post_times": ["11:30", "17:30"],   # DAILY.html: when to post, the same times every day; more Shorts go to the next day
        "watch_first": 16,            # read the captions of this many new creator videos for events before the meeting
        "stats_gap_days": 4,          # comparisons ("A has more subs", "A vs B"): at most one in this many days
        "max_age_days": 3,            # news, esports and trends: nothing older (stories about people have no limit)
        "subjects": 18,               # ideas discussed in the meeting
        "build_max": 14,              # of those, at most this many get facts + clips - only as many as are needed
    },
    "brain": {
        "provider": "auto",           # auto = the API if ANTHROPIC_API_KEY is set, else Gemini (as before) |
                                      # anthropic | gemini | claude_code (= always --plan: Claude Code on your plan)
        "model": "auto",              # auto = newest Flash model your key can use
        "fallback_models": [],
        "planner_model": "auto",      # auto = newest Pro model your key can use (falls back to Flash)
        "max_shorts_per_video": 6,
        "chunk_minutes": 20,
        "min_scene_score": 3,
        "min_clip_sec": 20,
        "max_clip_sec": 50,
        "language": "Hinglish (Hindi + English mix, written in Roman script)",
        "humour_style": "desi comedy: dramatic overreactions, bhai-giri, filmy dialogues, relatable Indian situations (mummy, traffic, EMI, Sharma ji ka beta)",
        "max_characters": 4,
        "temperature": 0.95,
        "thinking": "low",            # quick jobs (scene logging, thumbnail checks): low = much faster
        "creative_thinking": "medium",  # planning + script writing: more thought = better stories
    },
    "voice": {
        "engine": "gemini",           # gemini | sarvam | elevenlabs | dummy
        "fallback_engine": "sarvam",  # used if the main engine fails / runs out of quota (needs its key)
        "fallback_engines": ["sarvam", "edge"],  # tried in order; engines without a key are skipped; edge is free
        "accent_hint": "natural North-Indian Hinglish accent, casual and conversational like a real person, not a news reader",
        "max_speedup": 1.3,           # how much a line may be sped up to fit its slot
        "gap_between_lines": 0.08,
        "gemini": {
            "models": ["auto"],       # auto = newest Gemini TTS model your key can use
            "male_voices": ["Puck", "Fenrir", "Algenib", "Zubenelgenubi", "Charon", "Sadachbia", "Orus", "Iapetus",
                            "Alnilam", "Rasalgethi", "Schedar", "Achird", "Umbriel", "Enceladus", "Algieba", "Sadaltager"],
            "female_voices": ["Kore", "Leda", "Aoede", "Laomedeia", "Gacrux", "Zephyr", "Sulafat", "Despina",
                              "Achernar", "Vindemiatrix", "Pulcherrima", "Callirhoe", "Autonoe", "Erinome"],
            "narrator_voice": "Sadachbia",
        },
        "sarvam": {
            "model": "bulbul:v3",
            "language_code": "hi-IN",
            "male_voices": ["shubh", "manan"],
            "female_voices": ["ritu", "shreya", "ishita"],
            "narrator_voice": "shubh",
            "pace": 1.05,
        },
        "elevenlabs": {
            "model": "eleven_v3",
            "language_code": "hi",
            # Paste voice IDs from your ElevenLabs Voice Library (Hindi / Indian voices)
            "male_voices": [],
            "female_voices": [],
            "narrator_voice": "",
        },
        "edge": {
            "male_voices": ["en-IN-PrabhatNeural|+0Hz", "hi-IN-MadhurNeural|+0Hz", "en-IN-PrabhatNeural|-12Hz",
                            "hi-IN-MadhurNeural|+12Hz", "en-IN-PrabhatNeural|+14Hz"],
            "female_voices": ["en-IN-NeerjaNeural|+0Hz", "hi-IN-SwaraNeural|+0Hz", "en-IN-NeerjaNeural|+14Hz"],
            "narrator_voice": "hi-IN-MadhurNeural|-6Hz",
        },
        "dummy": {"male_voices": ["m1", "m2", "m3"], "female_voices": ["f1", "f2"], "narrator_voice": "n1"},
    },
    "audio": {
        "game_audio_volume": 0.0,     # 0 = fully mute creator's audio (their voice + game music)
        "music_dir": "assets/music",  # drop royalty-free .mp3/.wav here; one is picked at random
        "music_volume": 0.10,
        "sfx_dir": "assets/sfx",      # optional: boing.mp3, airhorn.mp3, bruh.mp3 ... (names the AI can use)
        "sfx_volume": 0.6,
        "loudness_lufs": -14,
    },
    "video": {
        "width": 1080,
        "height": 1920,
        "fps": 30,
        "layout": "crop",             # crop = cut left/right, keep middle | blurfill = full frame on blurred background
        "crf": 20,
        "preset": "veryfast",
        "blur_facecam": True,         # blur streamer facecam / overlays the AI detects
        "extra_masks": [],            # manual blur boxes [x, y, w, h] normalised 0-1 on the source frame
    },
    "captions": {
        "font": "Arial Black",
        "fonts_dir": "",              # optional folder with .ttf files (e.g. Montserrat/Anton)
        "size": 92,
        "words_per_chunk": 3,
        "position_from_bottom": 560,
        "outline": 7,
        "highlight_colors": ["#FFE600", "#00E5FF", "#FF4FD8", "#7CFF4F", "#FF8A00"],
        "title_seconds": 2.8,
        "title_size": 80,
        "show_credit": True,
    },
    "upload": {
        "client_secret": "client_secret.json",   # OAuth file from Google Cloud (see README)
        "timezone": "Asia/Kolkata",
        "long_slots": ["19:30"],                 # publish times for long videos (local time)
        "short_slots": ["12:30", "16:30", "21:30"],
        "category_id": "20",                     # Gaming
        "language": "hi",
        "made_for_kids": False,
        "set_thumbnail": True,
        "thumbnail_retry_seconds": [0, 30, 60, 120],   # YouTube rejects a thumbnail while it is still processing
        "channel_name": "",
        "extra_hashtags": ["#GTA6", "#GTAVI", "#gta6funny", "#hindicomedy", "#shorts"],
        "disclose_ai_voices": True,
    },
}


def _deep_merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def load_config(path: str | None = None) -> dict:
    load_dotenv(ROOT / ".env")
    cfg_path = Path(path) if path else ROOT / "config.yaml"
    user = {}
    if cfg_path.exists():
        user = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    cfg = _deep_merge(DEFAULTS, user)
    local = ROOT / "config.local.yaml"      # your own settings - never touched by updates (not on GitHub)
    if not path and local.exists():
        cfg = _deep_merge(cfg, yaml.safe_load(local.read_text(encoding="utf-8")) or {})
    for key in ("output_dir", "work_dir"):
        p = Path(cfg[key])
        cfg[key] = str(p if p.is_absolute() else ROOT / p)
    disc = cfg.get("discover", {})
    if disc.get("cookies_from_browser"):
        os.environ["DUB_COOKIES_BROWSER"] = str(disc["cookies_from_browser"])
    cf = disc.get("cookies_file")
    if not cf and (ROOT / "cookies.txt").exists():
        cf = "cookies.txt"          # picked up automatically if you drop cookies.txt in the folder
    if cf:
        cp = Path(cf)
        os.environ["DUB_COOKIES_FILE"] = str(cp if cp.is_absolute() else ROOT / cp)
    for key in ("music_dir", "sfx_dir"):
        p = Path(cfg["audio"][key])
        cfg["audio"][key] = str(p if p.is_absolute() else ROOT / p)
    return cfg


# ------------------------------------------------------------- permissions

def _norm(s: str | None) -> str:
    return (s or "").strip().lower().rstrip("/").replace("https://", "").replace("http://", "").replace("www.", "")


def load_creators(path: str | None = None) -> list[dict]:
    p = Path(path) if path else ROOT / "creators.yaml"
    if not p.exists():
        return []
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return [c for c in data.get("creators", []) if c]


CREATORS_HEADER = """# Creators whose gameplay the agent uses.
#   status: approved -> videos using their footage are uploaded automatically
#   status: pending  -> found automatically by the trend radar; videos are MADE but NOT uploaded until you approve:
#                       python -m dub_agent approve "<channel name or URL>" "WhatsApp 19 Nov - OK, credit + link"
# Entries without a status count as approved (they were added by hand with a permission note).
"""


def creator_status(c: dict | None) -> str:
    """approved / pending / rejected. Accepts what people naturally type: approve, ok, yes, done, true..."""
    if not c:
        return "none"
    raw = c.get("status")
    if raw is True:
        return "approved"
    v = str(raw if raw is not None else "approved").strip().lower()
    if v in ("approved", "approve", "ok", "okay", "yes", "y", "done", "allowed", "true", "permitted", "granted"):
        return "approved"
    if v in ("rejected", "reject", "no", "n", "denied", "false", "blocked"):
        return "rejected"
    return "pending"


def save_creators(creators: list[dict], path: str | None = None) -> None:
    p = Path(path) if path else ROOT / "creators.yaml"
    body = yaml.safe_dump({"creators": creators}, allow_unicode=True, sort_keys=False, width=200)
    p.write_text(CREATORS_HEADER + body, encoding="utf-8")


def _cid(c: dict) -> str:
    import re as _re
    m = _re.search(r"(UC[0-9A-Za-z_-]{22})", str(c.get("channel_id") or "") + " " + str(c.get("channel_url") or ""))
    return m.group(1) if m else ""


def add_pending_creators(found: list[dict]) -> list[dict]:
    """Add channels the trend radar found (not yet listed) as status: pending. Returns the ones added."""
    import datetime as _dt
    creators = load_creators()
    known = {_cid(c) for c in creators if _cid(c)}
    known_urls = {_norm(c.get("channel_url")) for c in creators if c.get("channel_url")}
    added = []
    for f in found:
        cid = _cid(f)
        url = f.get("channel_url") or (f"https://www.youtube.com/channel/{cid}" if cid else "")
        if not (cid or url) or (cid and cid in known) or (_norm(url) in known_urls):
            continue
        entry = {"name": f.get("channel") or f.get("name") or cid, "channel_id": cid, "channel_url": url,
                 "status": "pending", "found": _dt.date.today().isoformat(),
                 "found_video": (f.get("title") or "")[:100], "permission": ""}
        entry = {k: v for k, v in entry.items() if v != "" or k == "permission"}
        creators.append(entry)
        added.append(entry)
        if cid:
            known.add(cid)
        known_urls.add(_norm(url))
    if added:
        save_creators([c for c in creators if c.get("name") != "Example Gamer"])
    return added


def set_creator_status(query: str, status: str, note: str = "") -> dict | None:
    import datetime as _dt
    creators = load_creators()
    q = _norm(query)
    hit = None
    for c in creators:
        fields = [_norm(c.get(k)) for k in ("name", "handle", "channel_id", "channel_url")]
        if q and (q in fields or any(f and (q in f or f in q) for f in fields if len(f) > 3)):
            hit = c
            break
    if not hit:
        return None
    hit["status"] = status
    if note:
        hit["permission"] = note
    hit[f"{status}_on"] = _dt.date.today().isoformat()
    save_creators(creators)
    return hit


def find_creator(meta: dict, creators: list[dict]) -> dict | None:
    """Match a downloaded video's channel against the permission ledger."""
    keys = {
        _norm(meta.get("channel_url")),
        _norm(meta.get("uploader_url")),
        _norm(meta.get("uploader_id")),
        _norm(meta.get("channel_id")),
        _norm(meta.get("channel")),
        _norm(meta.get("uploader")),
    }
    keys.discard("")
    for c in creators:
        for field in ("channel_url", "handle", "channel_id", "name"):
            v = _norm(c.get(field))
            if not v:
                continue
            if v in keys or any(v == k or k.endswith("/" + v.lstrip("@")) or k.endswith("/" + v) for k in keys):
                return c
            handle = v.lstrip("@")
            if any(k.endswith("@" + handle) or k == handle for k in keys):
                return c
    return None
