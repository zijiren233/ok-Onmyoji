@echo off
chcp 65001 >nul
call "%~dp0deploy.bat" --auto --launch %*
