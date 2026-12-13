@echo off
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
if exist "%ROOT%\tools\shared_env\Scripts\python.exe" (
  "%ROOT%\tools\shared_env\Scripts\python.exe" "%ROOT%\tools\toolkit_mcp_server.py" %*
) else (
  "%ROOT%\tools\uv_tools\blender-mcp\Scripts\python.exe" "%ROOT%\tools\toolkit_mcp_server.py" %*
)
