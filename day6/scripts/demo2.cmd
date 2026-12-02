@echo off
rem Demo 2 from Windows cmd or PowerShell:  day6\scripts\demo2.cmd <learner-id> [run-id]
rem Runs day6/scripts/demo2.sh through Git Bash (env.sh needs bash).
"C:\Program Files\Git\bin\bash.exe" "%~dp0demo2.sh" %*
