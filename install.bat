@echo off
rem double-click to install: runs install.ps1, which windows won't run by double-clicking
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
pause
