@echo off
setlocal
cd /d "%~dp0"
if not exist build mkdir build
set "TEMP=%CD%\build"
set "TMP=%TEMP%"
if not defined VCVARS if exist "%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" for /f "tokens=*" %%i in ('"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath') do set "VCVARS=%%i\VC\Auxiliary\Build\vcvars64.bat"
if defined VCVARS (
    call "%VCVARS%" >nul || exit /b 1
) else (
    where cl.exe >nul 2>&1 || (
        echo Install MSVC x64 and Windows SDK 10.0.26100 or run from an x64 Native Tools Command Prompt.
        exit /b 1
    )
)
cd build
cl /nologo /std:c++20 /utf-8 /EHsc /O2 /MT /LD /DUNICODE /D_UNICODE /DNOMINMAX ..\capture.cpp /link /OUT:..\capture.dll /IMPLIB:capture.lib windowsapp.lib user32.lib dwmapi.lib d3d11.lib dxgi.lib
exit /b %errorlevel%
