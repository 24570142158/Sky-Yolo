@echo off
setlocal DisableDelayedExpansion
rem No-argument launches use UAC. Explicit command lines keep their caller's token.
if not "%~1"=="" goto sky_ready
if not exist "%~dp0standalone\SkyYolo.exe" (
    echo Building SkyYolo.exe from local sources...
    call "%~dp0standalone\ui\build.cmd"
    if errorlevel 1 goto missing_ui
    if not exist "%~dp0standalone\SkyYolo.exe" goto missing_ui
)
set "SKY_LAUNCHER=%~f0"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command "if (([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { exit 42 }; try { $q = [string][char]34; Start-Process -FilePath ([Environment]::SystemDirectory + '\cmd.exe') -ArgumentList ('/d /s /c ' + $q + $q + $env:SKY_LAUNCHER + $q + $q) -WorkingDirectory (Split-Path -LiteralPath $env:SKY_LAUNCHER) -Verb RunAs -ErrorAction Stop; exit 0 } catch { Write-Warning $_.Exception.Message; exit 1 }"
if not "%errorlevel%"=="42" exit /b %errorlevel%
:sky_ready
set "SKY_LAUNCHER="
if /i "%CONDA_DEFAULT_ENV%"=="yolo-sky" if exist "%CONDA_PREFIX%\python.exe" goto run
rem Prefer the registered interpreter even if the caller activated another Conda environment.
if exist "%USERPROFILE%\.conda\environments.txt" (
    for /f "usebackq delims=" %%E in ("%USERPROFILE%\.conda\environments.txt") do (
        if /i "%%~nxE"=="yolo-sky" if exist "%%E\python.exe" (
            set "CONDA_PREFIX=%%E"
            goto run
        )
    )
)
where conda.bat >nul 2>&1
if not errorlevel 1 (
    call conda.bat activate yolo-sky
    if errorlevel 1 goto failed
    goto run
)
echo Cannot find yolo-sky. Run conda env create -f environment.yml in Anaconda Prompt.
goto failed

:run
set "PATH=%CONDA_PREFIX%;%CONDA_PREFIX%\Library\bin;%CONDA_PREFIX%\Scripts;%PATH%"
if "%~1"=="" goto desktop
"%CONDA_PREFIX%\python.exe" -B "%~dp0standalone\realtime.py" %*
if not errorlevel 1 exit /b 0
goto failed

:desktop
set "SKY_YOLO_PYTHON=%CONDA_PREFIX%\python.exe"
start "" /d "%~dp0standalone" "%~dp0standalone\SkyYolo.exe"
if errorlevel 1 goto failed
exit /b %errorlevel%

:missing_ui
echo Restore standalone\SkyYolo.exe from the portable package or run standalone\ui\build.cmd.
echo For the command line, run start.bat --backend directml

:failed
echo Failed to start or run Sky-Yolo. See the error above.
pause
exit /b 1
