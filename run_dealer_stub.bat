@echo off
REM Launches the dealer marketplace stub on port 8090.
REM Replace this with the real dealer_k hothouse-api when Postgres + Vertex
REM are reachable.

cd /d "%~dp0"
python scripts\dealer_market_stub.py
