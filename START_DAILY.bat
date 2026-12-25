@echo off
title Khabar Yaha Waha Ki - daily Shorts
cd /d "%~dp0"
echo Getting the latest version...
git pull --ff-only
python -m dub_agent daily %*
pause
