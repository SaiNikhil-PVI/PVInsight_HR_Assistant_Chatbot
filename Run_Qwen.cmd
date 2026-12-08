@echo off
setlocal
set "OLLAMA_MODEL=qwen3.5:9b"
call "%~dp0Run_Chatbot.cmd" %*
exit /b %errorlevel%
