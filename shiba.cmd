@echo off
setlocal
python.exe -I -B -X utf8 "%~dp0.agents\desk\bin\desk_cli.py" %*
exit /b %errorlevel%
