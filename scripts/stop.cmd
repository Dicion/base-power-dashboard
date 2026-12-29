@echo off
rem Stop the dashboard. History and settings stay in the data and config folders.
setlocal
cd /d "%~dp0.."
call "%~dp0check-docker.cmd"
if errorlevel 1 goto failed

docker compose down
if errorlevel 1 goto failed
echo Stopped. Start it again with start.cmd
pause
exit /b 0

:failed
echo.
echo The dashboard was not stopped.
pause
exit /b 1
