@echo off
rem DNS failover test for the presenter PC. Double-click, then choose Yes on the admin prompt.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0failover-test.ps1"
