@echo off
setlocal
set "ROOT=%~dp0.."
if exist "%ROOT%\.venv\Scripts\python.exe" (
    "%ROOT%\.venv\Scripts\python.exe" -B "%ROOT%\devtools\build_dist.py"
) else (
    py -3 -B "%ROOT%\devtools\build_dist.py"
)
set "BUILD_EXIT=%ERRORLEVEL%"
if not "%BUILD_EXIT%"=="0" echo Build failed. See the error above. The previous ZIP, if any, was not replaced.
pause
exit /b %BUILD_EXIT%
