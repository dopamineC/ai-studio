@echo off
setlocal EnableDelayedExpansion
echo Dang kiem tra va tat tien trinh giu cong 3000 va 18789...
for %%P in (3000 18789) do (
  for /f "tokens=5" %%A in ('netstat -ano ^| findstr /R ":%%P\s" ^| findstr "LISTENING"') do (
    if not "%%A"=="0" (
      echo Tat PID %%A (cong %%P)...
      taskkill /F /PID %%A >nul 2>&1
    )
  )
)
echo Hoan tat dung Office3D & Claw3D.
