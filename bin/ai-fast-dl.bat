@echo off
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
"%ROOT%\tools\shared_env\Scripts\python.exe" "%ROOT%\tools\fast_download.py" %*
