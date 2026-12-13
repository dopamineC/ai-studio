@echo off
setlocal
set "CLAW3D_DIR=D:\Projects\claw3d-demo"
set "UPSTREAM_ALLOWLIST=localhost,127.0.0.1"

netstat -ano | findstr /R ":3000\s :18789\s" | findstr "LISTENING" >nul
if %errorlevel%==0 (
  echo [CANH BAO] Cong 3000 hoac 18789 dang bi chiem. Hay chay stop-all.cmd truoc!
  pause
  exit /b 1
)

echo Khoi dong Office3D Gateway (ws://127.0.0.1:18789)...
start "Office3D Gateway" cmd /k "set CLAW3D_DIR=%CLAW3D_DIR% && node "%~dp0gateway.js" --replay --speed 1.0 --verbose"

echo Khoi dong Claw3D Production (http://localhost:3000)...
start "Claw3D Web" cmd /k "cd /d "%CLAW3D_DIR%" && set UPSTREAM_ALLOWLIST=localhost,127.0.0.1 && npm run start"

timeout /t 4 /nobreak >nul
start "" "http://localhost:3000/office"
echo Da mo trinh duyet toi http://localhost:3000/office
echo De tat he thong, hay chay stop-all.cmd
