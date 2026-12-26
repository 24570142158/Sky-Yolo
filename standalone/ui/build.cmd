@echo off
setlocal
set "builder="
set "finder=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if exist "%finder%" for /f "delims=" %%i in ('"%finder%" -latest -products * -requires Microsoft.Component.MSBuild -find MSBuild\**\Bin\MSBuild.exe') do if not defined builder set "builder=%%i"
if not defined builder for %%i in (MSBuild.exe) do set "builder=%%~$PATH:i"
if not defined builder (
    echo Install Visual Studio Build Tools with .NET desktop development and .NET Framework 4.8 targeting pack.
    exit /b 1
)
"%builder%" "%~dp0SkyYolo.csproj" /nologo /verbosity:minimal /p:Configuration=Release /p:UseSharedCompilation=false
exit /b %errorlevel%
