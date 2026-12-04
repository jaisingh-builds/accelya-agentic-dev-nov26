@echo off
rem cmd version of env.sh. Run in EVERY new cmd window:   day1\scripts\setenv.bat <your-id>
rem Sets: L, ACCT, AWS_DEFAULT_REGION, PYTHONUTF8, BEDROCK_MODEL_ID, B (bucket), LG (log group)
if "%~1"=="" (
  echo usage: day1\scripts\setenv.bat ^<your-id^>
  exit /b 1
)
set "L=%~1"
set "AWS_DEFAULT_REGION=us-east-1"
set "PYTHONUTF8=1"
if not defined BEDROCK_MODEL_ID set "BEDROCK_MODEL_ID=us.anthropic.claude-sonnet-4-5-20250929-v1:0"
set "ACCT="
for /f %%a in ('aws sts get-caller-identity --profile accelya --query Account --output text 2^>nul') do set "ACCT=%%a"
if not defined ACCT (
  echo NOTE: profile accelya is not working - refresh the standard sandbox keys:  aws configure --profile accelya
  set "ACCT=<acct>"
)
set "B=accelya-m1-%L%-%ACCT%"
set "LG=/aws/lambda/accelya-m1-%L%-ingest"
echo profile=accelya  region=%AWS_DEFAULT_REGION%  L=%L%
echo B=%B%
echo LG=%LG%
