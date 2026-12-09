"""TRIAL ONLY - makes the gta-dub-agent use Claude Code (your Claude subscription) instead of the Anthropic API.

Nothing in the agent's repo is changed: run_cc.py imports the agent and swaps its AI calls at runtime.
Every AI step becomes one `claude -p` call (non-interactive Claude Code), logged in with your Claude plan.
  - ANTHROPIC_API_KEY is REMOVED from the environment of those calls, so they can never bill the API.
  - writing (topic choice, scripts)  -> CC_WRITE_MODEL (default: opus)
  - research / web digest            -> CC_FAST_MODEL  (default: sonnet)
  - footage frame scans              -> CC_SCAN_MODEL  (default: sonnet)
  - web search uses Claude Code's own WebSearch/WebFetch tools; frame sheets are saved as images it reads.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

CALLS = {"n": 0, "secs": 0.0, "notional_usd": 0.0, "by_step": {}}


def claude_exe() -> str:
    for name in ("claude", "claude.cmd", "claude.exe"):
        p = shutil.which(name)
        if p:
            return p
    raise RuntimeError("Claude Code is not installed or not on PATH (see STEPS.txt, step 1)")


def _clean_env() -> dict:
    env = dict(os.environ)
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
        env.pop(k, None)                       # subscription only - never the paid API
    return env


def claude_p(prompt: str, model: str, tools: list[str] | None = None, max_turns: int = 6, timeout: int = 900,
             step: str = "") -> str:
    """One non-interactive Claude Code call. The prompt goes in on stdin (Windows command lines are too short)."""
    cmd = [claude_exe(), "-p", "--output-format", "json", "--model", model, "--max-turns", str(max_turns)]
    if tools:
        cmd += ["--allowedTools", ",".join(tools)]
    cmd += ["--disallowedTools", "Bash,Edit,Write,NotebookEdit,Task"]
    t0 = time.time()
    last = ""
    for attempt in range(3):
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=_clean_env(), timeout=timeout)
        out = (r.stdout or "").strip()
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            last = (r.stderr or out)[:400]
            if "limit" in last.lower():
                raise RuntimeError(f"Claude subscription limit reached: {last}")
            time.sleep(5 * (attempt + 1))
            continue
        if data.get("is_error") or data.get("subtype") not in (None, "success"):
            last = str(data.get("result") or data)[:400]
            if "limit" in last.lower():
                raise RuntimeError(f"Claude subscription limit reached: {last}")
            time.sleep(5 * (attempt + 1))
            continue
        dt = time.time() - t0
        CALLS["n"] += 1
        CALLS["secs"] += dt
        cost = float(data.get("total_cost_usd") or 0)
        CALLS["notional_usd"] += cost
        b = CALLS["by_step"].setdefault(step or "other", {"calls": 0, "secs": 0.0})
        b["calls"] += 1
        b["secs"] += dt
        return str(data.get("result") or "")
    raise RuntimeError(f"claude -p failed 3 times: {last}")


def install(llm_module) -> None:
    """Swap the agent's AI layer for Claude Code calls."""
    from dub_agent.brain import as_obj

    write_m = os.environ.get("CC_WRITE_MODEL", "opus")
    fast_m = os.environ.get("CC_FAST_MODEL", "sonnet")
    scan_m = os.environ.get("CC_SCAN_MODEL", "sonnet")
    tmp = Path(tempfile.mkdtemp(prefix="cc_frames_"))

    def ask_json(cfg, prompt, task="write", web=False, max_searches=4, max_tokens=12000, system="", key="items",
                 images=None, step="", info=None):
        model = write_m if task == "write" else (scan_m if images else fast_m)
        tools, extra = [], ""
        if web:
            tools += ["WebSearch", "WebFetch"]
            extra += (f"\nUse the WebSearch tool (at most {max_searches} searches, WebFetch only if a page is essential) "
                      "to get today's facts before answering.")
        if images:
            paths = []
            for k, img in enumerate(images):
                p = tmp / f"sheet_{int(time.time() * 1000)}_{k}.jpg"
                p.write_bytes(img)
                paths.append(str(p))
            tools.append("Read")
            extra += ("\nFirst use the Read tool to look at these image files (contact sheets), in order:\n"
                      + "\n".join(paths))
        full = ((f"INSTRUCTIONS:\n{system}\n\n" if system else "") + "TASK:\n" + prompt + extra +
                "\n\nFinal answer: reply with the JSON only (no markdown fences, no commentary).")
        text = claude_p(full, model, tools or None, max_turns=4 + (max_searches * 2 if web else 0) + len(images or []),
                        step=step or task)
        data = llm_module._parse_any(text)
        if data is None:
            text = claude_p(full + "\n\nYour previous answer was not valid JSON. Return VALID JSON only.", model,
                            tools or None, step=step or task)
            data = llm_module._parse_any(text)
            if data is None:
                raise RuntimeError(f"{step or task}: Claude Code did not return readable JSON")
        return as_obj(data, key), []

    llm_module.ask_json = ask_json
    llm_module.provider = lambda cfg: "anthropic"     # keeps the agent on its 'Claude' code paths
    orig_report = llm_module.usage_report

    def report():
        lines = [f"Claude Code (subscription) this run: {CALLS['n']} calls, {CALLS['secs'] / 60:.1f} min of AI time, "
                 f"API-equivalent value ~${CALLS['notional_usd']:.2f} (NOT billed - it counts toward your plan limits)"]
        for k, b in sorted(CALLS["by_step"].items(), key=lambda kv: -kv[1]["secs"]):
            lines.append(f"     {k:<18} {b['calls']} calls, {b['secs']:.0f}s")
        return "\n".join(lines)
    llm_module.usage_report = report
    llm_module.save_usage = lambda path: Path(path).write_text(json.dumps(CALLS, indent=2), encoding="utf-8")
