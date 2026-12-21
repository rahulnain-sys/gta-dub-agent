# Setup: make Shorts on your Claude plan (no API credits) - step by step

Nothing here changes the current setup. Every command works exactly as before (your API key / Gemini).
Add `--plan` to a command to run its Claude steps on your Claude plan instead:

```
python -m dub_agent gta                 # as before (API key)
python -m dub_agent --plan gta          # same, but Claude Code on your plan - no API credits
python -m dub_agent --plan pick 1:B
```

If the plan hits its 5-hour limit, the run stops and says so: wait for the reset, or run the same command
without `--plan`.

---

## 1. Claude Code on your PC (needed for `--plan`)

The Claude desktop app and Claude Code are separate logins. `--plan` uses whatever account Claude Code is
logged in with. That can be your personal Pro account, even if the desktop app uses your office account.
For a personal YouTube channel, use your **personal** Pro account: office plans are usually not for personal
projects, and the usage would count against the company.

1. Open **PowerShell** and install Claude Code:
   `irm https://claude.ai/install.ps1 | iex`
   (or with Node.js: `npm install -g @anthropic-ai/claude-code`)
2. Close and reopen PowerShell, then run: `claude`
3. Choose **"Claude account with subscription"** (not "Anthropic Console / API key"). The browser opens:
   log in with the account whose plan should pay (your personal Pro account). Then type `/exit`.
   - Already logged in with the wrong account? Run `claude`, type `/logout`, then `claude` again.
4. Test it:
   `cd C:\clip-agent\gta-dub-agent`
   `python -m dub_agent --plan check`
   It must print: `Claude Code: connected - Claude steps will use your plan (no API credits)`.

Your `.env` can keep `ANTHROPIC_API_KEY`: the agent removes it from the Claude Code calls, so they can't bill
the API.

## 2. YouTube (cookies - needed for every download)

YouTube blocks downloads without a signed-in browser's cookies ("Sign in to confirm you're not a bot").
1. In Chrome (any profile), install the extension **"Get cookies.txt LOCALLY"**.
2. Open a **new Incognito window**, allow the extension in Incognito (Extensions -> Details -> Allow in
   Incognito), log in to youtube.com with any Google account (a spare one is best).
3. On youtube.com click the extension -> **Export** -> save as `C:\clip-agent\gta-dub-agent\cookies.txt`.
4. **Close the Incognito window right away** (otherwise YouTube rotates the cookies and they stop working).
5. `.env` must have: `DUB_COOKIES_FILE=C:\clip-agent\gta-dub-agent\cookies.txt`
6. Update yt-dlp: `python -m pip install -U "yt-dlp[default]" yt-dlp-ejs`
7. Check: `python -m dub_agent check` -> `cookies.txt: OK`.
Redo steps 2-4 whenever you see "cookies are no longer valid" (about every 1-2 weeks).

## 3. ChatGPT ("Something went wrong / hit a snag")

Try in this order and stop when it works:
1. Check https://status.openai.com - if ChatGPT is down, wait.
2. Open chatgpt.com in an **Incognito** window. If it works there, an extension is the cause: disable your
   extensions one by one (ad blockers, VPN, privacy or "dark mode" extensions first) in the normal window.
3. Clear ChatGPT's site data: Chrome -> Settings -> Privacy and security -> Third-party cookies -> See all site
   data -> search `openai` and `chatgpt` -> delete all. Reload and log in again.
4. Allow cookies for it: Settings -> Privacy and security -> Third-party cookies -> "Sites allowed to use
   third-party cookies" -> add `[*.]chatgpt.com` and `[*.]openai.com`.
5. Turn off any VPN / proxy, and update Chrome (Settings -> About Chrome).
6. On an office laptop or office Wi-Fi, ChatGPT may be blocked by the company: try your phone hotspot.
   If it works there, it is the office network - use your personal laptop / network for this.

## 4. Claude in Chrome (so Claude can make the thumbnail in ChatGPT for you) - optional

`pick` already writes `THUMBNAIL_chatgpt.txt` in each Short's folder: you can always paste it into ChatGPT by
hand. For Claude to do it:
1. Use the **same Chrome profile** where you are logged in to chatgpt.com (step 3 must work first).
2. The **Claude** extension in that profile must be signed in to the **same Claude account** as the Claude that
   will drive it. Your extension is on your personal Gmail profile; your desktop app is on the office account -
   that does not match. Either sign the extension in with the account Claude Code uses (step 1), or use it
   from Claude Code: run `claude` in `C:\clip-agent\gta-dub-agent`, type `/chrome`, and follow the prompt.
3. Then ask Claude: "make the thumbnail from output\...\short_01\THUMBNAIL_chatgpt.txt in ChatGPT and save it
   as cover_chatgpt.png in that folder".

## 5. Let the cloud Claude session run things on your PC - optional

A Claude Code session in the cloud cannot download from YouTube (YouTube blocks cloud servers) and has no
access to your cookies, keys or music. To let it run the agent on your PC:
1. Claude desktop app -> **Settings -> Claude Code -> Remote Control**: turn it on and add the folder
   `C:\clip-agent\gta-dub-agent`.
2. Keep the desktop app open and the PC awake while it works.
3. Tell the session "the folder is added" - it will ask to connect, you approve once.
The session and the desktop app must be the same Claude account.
Or simply run Claude Code locally: `cd C:\clip-agent\gta-dub-agent` then `claude`, and ask it to make Shorts.

## 6. Make the first Short

```
cd C:\clip-agent\gta-dub-agent
git pull
python -m dub_agent --plan check
python -m dub_agent --plan gta
python -m dub_agent --plan pick 1          (or 1:B for hook B)
```
Then open the Short's folder: the video, `REVIEW.txt` (8 scores; UPLOAD needs an average of 8+ and nothing
under 7), `upload.txt` (title, description, tags) and `THUMBNAIL_chatgpt.txt`.
