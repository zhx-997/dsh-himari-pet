@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0"
if exist "updates\Himari-release.json" (
    pwsh -NoProfile -File "scripts\install_windows.ps1" -Launch
    if errorlevel 1 exit /b 1
    goto done
)
if exist "dist\明星日鞠EE\明星日鞠EE.exe" (
    start "" "dist\明星日鞠EE\明星日鞠EE.exe" %*
    goto done
)
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m bapet %*
    goto done
)
echo Build first with: powershell -File scripts\build_windows.ps1
popd
exit /b 1
:done
popd
