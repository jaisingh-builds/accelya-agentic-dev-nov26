@echo off
rem cmd version of verify_setup.sh. Usage: day1\scripts\verify_setup.bat
rem Prints PASS/FAIL per item. Costs nothing, uses no Bedrock quota.
setlocal
set FAILS=0
echo Accelya M1 - environment check

where git >nul 2>&1 && (echo   PASS  git) || (echo   FAIL  git   -^> install Git & set /a FAILS+=1)

py -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" >nul 2>&1 && (echo   PASS  python 3.11+ via py) || (echo   FAIL  python 3.11+   -^> install Python, use the py launcher & set /a FAILS+=1)

py -c "import boto3" >nul 2>&1 && (echo   PASS  boto3) || (echo   FAIL  boto3   -^> py -m pip install -U boto3 & set /a FAILS+=1)

where aws >nul 2>&1 && (echo   PASS  aws cli) || (echo   FAIL  aws cli v2   -^> install AWS CLI v2 & set /a FAILS+=1)

where sam >nul 2>&1 && (echo   PASS  sam cli) || (echo   FAIL  sam cli   -^> install AWS SAM CLI & set /a FAILS+=1)

set "REGION=%AWS_DEFAULT_REGION%"
if not defined REGION for /f %%r in ('aws configure get region --profile accelya 2^>nul') do set "REGION=%%r"
if /i "%REGION%"=="us-east-1" (echo   PASS  region %REGION%) else if /i "%REGION%"=="us-west-2" (echo   PASS  region %REGION%) else (echo   FAIL  region is '%REGION%'   -^> day1\scripts\setenv.bat ^<id^> & set /a FAILS+=1)

aws sts get-caller-identity --profile accelya-ai >nul 2>&1 && (echo   PASS  Bedrock profile accelya-ai) || (echo   INFO  profile accelya-ai not working - needed for Bedrock labs only)

aws sts get-caller-identity --profile accelya >nul 2>&1 && (echo   PASS  standard sandbox profile accelya) || (echo   FAIL  profile accelya   -^> aws configure --profile accelya  ^(current sandbox keys^) & set /a FAILS+=1)

where docker >nul 2>&1 && (echo   PASS  docker ^(needed on Day 5^)) || (echo   INFO  docker not found - needed on Day 5 only)

echo.
if %FAILS%==0 (echo All required checks passed.) else (echo %FAILS% required check^(s^) failed - fix before the lab.)
endlocal
