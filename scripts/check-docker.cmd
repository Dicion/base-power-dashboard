@echo off
rem Used by the other scripts: is Docker here, running, and set to Linux containers?
set "DOCKER_OS="
where docker >nul 2>nul
if errorlevel 1 (
  echo Docker was not found. Install Docker Desktop, start it, and try again.
  exit /b 1
)
for /f "delims=" %%A in ('docker info --format "{{.OSType}}" 2^>nul') do set "DOCKER_OS=%%A"
if "%DOCKER_OS%"=="linux" exit /b 0
if "%DOCKER_OS%"=="windows" (
  echo Docker is set to Windows containers. Right-click its icon by the clock and
  echo choose "Switch to Linux containers", then try again.
  exit /b 1
)
echo Docker is not running. Start Docker Desktop, wait until it is ready, and try again.
exit /b 1
