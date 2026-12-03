@echo off
setlocal EnableExtensions
pushd "%~dp0" || exit /b 1

rem 11.0.12: puts dist-published on GitHub Releases. Every player's LSH (a
rem published one) looks there when it opens and installs a newer version by
rem itself. Run publish-dist.bat first; push your commits first too (the
rem release's tag is made on the repo's main branch).
rem Optional: release-notes.txt next to this file becomes the release's text.
rem Needs the GitHub CLI (https://cli.github.com), logged in: gh auth login

set "REPO=GabrielrMarcolan/ProjectConsole"
set "VERSION="
set "CHANNEL="
if exist "dist-published\VERSION.txt" for /f "usebackq tokens=1,2" %%V in ("dist-published\VERSION.txt") do (
    set "VERSION=%%V"
    set "CHANNEL=%%W"
)
if not defined VERSION (
    echo ERROR: dist-published\VERSION.txt is missing. Run publish-dist.bat first.
    goto :failed
)
if /i "%CHANNEL%"=="dev" (
    echo ERROR: dist-published holds a DEV build ^(%VERSION%^). Only a stable build goes to the players.
    goto :failed
)
set "SETUP=dist-published\LSH-Setup_%VERSION%.exe"
set "PROGRAM_NAME=LSH_%VERSION%.exe"
if not exist "%SETUP%" (
    echo ERROR: %SETUP% is missing. Run publish-dist.bat first.
    goto :failed
)
if not exist "dist-published\LSH.exe" (
    echo ERROR: dist-published\LSH.exe is missing. Run publish-dist.bat first.
    goto :failed
)

if defined LSH_RELEASE_DRY_RUN goto :ready
where gh >nul 2>nul || (
    echo ERROR: the GitHub CLI ^(gh^) is not installed: https://cli.github.com
    goto :failed
)
gh auth status >nul 2>nul || (
    echo ERROR: log in to GitHub first: gh auth login
    goto :failed
)
gh release view "v%VERSION%" --repo "%REPO%" >nul 2>nul && (
    echo ERROR: the release v%VERSION% already exists: https://github.com/%REPO%/releases/tag/v%VERSION%
    goto :failed
)

:ready
echo.
echo LSH %VERSION% goes to https://github.com/%REPO%/releases
echo   %SETUP%
echo   %PROGRAM_NAME% ^(a copy of dist-published\LSH.exe^)
echo Every player's LSH installs it by itself the next time it opens.
choice /c YN /m "Publish it"
if errorlevel 2 (
    echo Not published.
    popd
    exit /b 1
)

set "STAGE=%TEMP%\LSH-release-%VERSION%"
if exist "%STAGE%" rd /s /q "%STAGE%"
mkdir "%STAGE%" || goto :failed
copy /y "dist-published\LSH.exe" "%STAGE%\%PROGRAM_NAME%" >nul || goto :failed
set "GH=gh"
if defined LSH_RELEASE_DRY_RUN set "GH=echo gh"
if exist "release-notes.txt" (
    %GH% release create "v%VERSION%" "%SETUP%" "%STAGE%\%PROGRAM_NAME%" --repo "%REPO%" --target main --title "LSH %VERSION%" --latest --notes-file "release-notes.txt" || goto :cleanup_failed
) else (
    %GH% release create "v%VERSION%" "%SETUP%" "%STAGE%\%PROGRAM_NAME%" --repo "%REPO%" --target main --title "LSH %VERSION%" --latest --notes "LSH %VERSION%. Install with LSH-Setup_%VERSION%.exe; an installed LSH updates itself." || goto :cleanup_failed
)
rd /s /q "%STAGE%"
echo DONE: LSH %VERSION% is on GitHub Releases.
popd
exit /b 0

:cleanup_failed
rd /s /q "%STAGE%" 2>nul
:failed
echo RELEASE NOT PUBLISHED.
popd
exit /b 1
