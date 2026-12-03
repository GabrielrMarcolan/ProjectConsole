@echo off
setlocal EnableExtensions
pushd "%~dp0" || exit /b 1

rem Two build folders only:
rem   dist-dev\        the newest build (build.bat writes here) - for testing
rem   dist-published\  the version the players have
rem Run this when a stable build in dist-dev is ready for the players: it
rem replaces dist-published with dist-dev. Then publish-release.bat puts it on
rem GitHub Releases, and every player's LSH installs it the next time it opens.
rem 11.0.12: the setup is named by version (LSH-Setup_11.0.12.exe); LSH.exe keeps
rem its name (this PC's "LSH host" starts dist-published\LSH.exe with Windows).

if not exist "dist-dev\LSH.exe" (
    echo ERROR: dist-dev\LSH.exe is missing. Run build.bat first.
    goto :failed
)
if not exist "dist-dev\LSH-Setup.exe" (
    echo ERROR: dist-dev\LSH-Setup.exe is missing. Run build.bat first.
    goto :failed
)
set "VERSION=?"
set "CHANNEL=?"
if exist "dist-dev\VERSION.txt" for /f "usebackq tokens=1,2" %%V in ("dist-dev\VERSION.txt") do (
    set "VERSION=%%V"
    set "CHANNEL=%%W"
)
if "%VERSION%"=="?" (
    echo ERROR: dist-dev\VERSION.txt is missing. Run build.bat first.
    goto :failed
)
rem 11.0.0: a dev build never goes to the players.
if /i "%CHANNEL%"=="dev" (
    echo ERROR: dist-dev holds a DEV build ^(%VERSION% dev^). Only a stable build can go to the players.
    goto :failed
)

rem 11.0.13: the GM's LSH host runs from dist-published\LSH.exe (its startup entry starts
rem that file), so it is always open. Windows lets a running exe be renamed: it is moved
rem aside (the host keeps running on it until it restarts) and the next publish deletes it.
if not exist "dist-published" mkdir "dist-published"
for %%F in ("dist-published\LSH-previous-*.exe") do del /f /q "%%~fF" >nul 2>nul
set "MOVED_ASIDE="
if exist "dist-published\LSH.exe" 2>nul (>>"dist-published\LSH.exe" call ) || set "MOVED_ASIDE=LSH-previous-%RANDOM%%RANDOM%.exe"
if defined MOVED_ASIDE (
    ren "dist-published\LSH.exe" "%MOVED_ASIDE%" || (
        echo ERROR: dist-published\LSH.exe is open and can't be moved aside. Close the LSH windows started from dist-published and try again.
        goto :failed
    )
)

echo Copying dist-dev ^(%VERSION%^) to dist-published...
copy /y "dist-dev\LSH.exe" "dist-published\LSH.exe" >nul || goto :failed
copy /y "dist-dev\LSH-Setup.exe" "dist-published\LSH-Setup_%VERSION%.exe" >nul || goto :failed
for %%F in ("dist-published\LSH-Setup*.exe") do if /i not "%%~nxF"=="LSH-Setup_%VERSION%.exe" del /f /q "%%~fF"
> "dist-published\VERSION.txt" echo %VERSION% - the last version given to the players (copied %DATE% %TIME:~0,5%)

echo DONE: dist-published is now %VERSION%. Next: publish-release.bat ^(GitHub Releases^).
if defined MOVED_ASIDE echo NOTE: the LSH running from dist-published ^(your host^) keeps the previous version until it restarts ^(the next Windows start runs %VERSION%^).
popd
pause
exit /b 0

:failed
echo PUBLISH COPY FAILED. dist-published was not changed ^(or only partly: run it again^).
popd
pause
exit /b 1
