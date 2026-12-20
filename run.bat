@echo off
rem Kolam exam station. Extra arguments are passed on, e.g.  run.bat --source serial
"%~dp0.venv\Scripts\python.exe" "%~dp0app\run.py" %*
