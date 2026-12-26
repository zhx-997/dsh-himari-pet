@echo off
setlocal
pushd "%~dp0"
title Himari Live
if not exist "start.py" goto extract
py -3 -c "import sys;sys.exit(sys.version_info[:2]<(3,9))" >nul 2>&1
if not errorlevel 1 goto pylauncher
python -c "import sys;sys.exit(sys.version_info[:2]<(3,9))" >nul 2>&1
if not errorlevel 1 goto pythonpath
echo Please install Python 3.9 or newer, then open Start.cmd again.
goto failed
:extract
echo Extract the full ZIP before running Start.cmd.
goto failed
:pylauncher
py -3 -B start.py
goto done
:pythonpath
python -B start.py
:done
if not errorlevel 1 goto finish
:failed
pause
:finish
popd
endlocal
