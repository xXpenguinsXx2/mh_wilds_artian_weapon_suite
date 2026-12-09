@echo off
cd /d "%~dp0\.."
echo Starting GUI...
uv run main.py %*
echo GUI closed.
