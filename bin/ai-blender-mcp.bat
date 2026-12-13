@echo off
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "UV_TOOL_DIR=%ROOT%\tools\uv_tools"
set "UV_PYTHON_INSTALL_DIR=%ROOT%\tools\python"
"%ROOT%\bin\blender-mcp.exe" %*
