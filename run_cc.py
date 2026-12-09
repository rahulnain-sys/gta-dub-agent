"""TRIAL: run the normal gta-dub-agent, but with every AI step done by Claude Code on your Claude subscription.

    python run_cc.py shorts --count 3
    python run_cc.py ask "Techno Gamerz GTA 6 robbery" --count 2
    python run_cc.py rerender "<output folder of one Short>"

The agent folder is found next to this one (..\\gta-dub-agent) or via the GTA_AGENT_DIR environment variable.
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
AGENT = Path(os.environ.get("GTA_AGENT_DIR") or (HERE.parent / "gta-dub-agent")).resolve()
if not (AGENT / "dub_agent").exists():
    sys.exit(f"Can't find the agent at {AGENT} - set GTA_AGENT_DIR to its folder")
sys.path.insert(0, str(AGENT))
sys.path.insert(0, str(HERE))
os.chdir(AGENT)                                   # outputs land in the agent's own output\ folder, as usual

from dub_agent import llm  # noqa: E402
import cc_brain  # noqa: E402

cc_brain.claude_exe()                             # fail early with a clear message if Claude Code is missing
cc_brain.install(llm)

from dub_agent.cli import main  # noqa: E402

main(sys.argv[1:])
