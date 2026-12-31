@echo off
where libris-reader.exe >nul 2>nul
if errorlevel 1 (
    start "" "%~dp0LibrisReader.html"
) else (
    start "" libris-reader.exe
)
