@echo off
REM Launches T1 agent + Factory agent in two separate consoles.
REM Adjust the T1 path below if your shadow_net repo lives elsewhere.

set T1_DIR=Y:\Hackathon\Hyderabad\shadow_net\t1\t1
set AGENT2_DIR=%~dp0

echo Starting T1 agent on port 9001...
start "T1 Agent (port 9001)" cmd /k "cd /d %T1_DIR% && python -m uvicorn tml_agentic_os.server:app --host 127.0.0.1 --port 9001 --log-level info"

REM Give T1 a head start so the Factory's first poll sees it online
timeout /t 3 /nobreak >nul

echo Starting Factory agent on port 8000...
start "Factory (port 8000)" cmd /k "cd /d %AGENT2_DIR% && python -m uvicorn src.main:app --host 127.0.0.1 --port 8000 --log-level info"

echo.
echo Both services launching. Open http://localhost:8000 once the Factory is ready.
echo Close the spawned windows to stop them.
