@echo off
rem cmd version of cleanup_day1.sh. Usage: day1\scripts\cleanup_day1.bat <learner-id>
rem Empties the Day 1 buckets (all object versions) and deletes the Day 1 stacks. Asks before deleting.
setlocal
if "%~1"=="" (
  echo usage: day1\scripts\cleanup_day1.bat ^<learner-id^>
  exit /b 1
)
set "L=%~1"
set "AWS_DEFAULT_REGION=us-east-1"
set "ACCT="
for /f %%a in ('aws sts get-caller-identity --profile accelya --query Account --output text 2^>nul') do set "ACCT=%%a"
if not defined ACCT (
  echo Profile accelya is not working - refresh the sandbox keys first.
  exit /b 1
)

echo Buckets and stacks for learner %L% in this account:
aws s3 ls --profile accelya | findstr /c:"accelya-m1-%L%"
echo.
echo This PERMANENTLY deletes every object version in those buckets and deletes the Day 1 stacks.
set "OK="
set /p "OK=Type YES to continue: "
if /i not "%OK%"=="YES" (
  echo Cancelled. Nothing deleted.
  exit /b 0
)

for %%B in (accelya-m1-%L%-%ACCT% accelya-m1-%L%-rowcount-%ACCT% accelya-m1-%L%-data-%ACCT%) do (
  aws s3api head-bucket --bucket %%B --profile accelya >nul 2>&1 && (
    echo Emptying s3://%%B ...
    py -c "import boto3,sys; boto3.Session(profile_name='accelya').resource('s3').Bucket(sys.argv[1]).object_versions.delete()" %%B
  )
)

for %%S in (accelya-m1-%L% accelya-m1-%L%-dup accelya-m1-%L%-rowcount accelya-m1-%L%-s3bucket) do (
  aws cloudformation describe-stacks --stack-name %%S --profile accelya >nul 2>&1 && (
    echo Deleting stack %%S ...
    call sam delete --stack-name %%S --no-prompts --region us-east-1 --profile accelya
  )
)

echo.
echo Left-overs check (should print nothing):
aws lambda list-functions --profile accelya --query "Functions[?starts_with(FunctionName,'accelya-m1-%L%')].FunctionName" --output text
aws s3 ls --profile accelya | findstr /c:"accelya-m1-%L%"
echo Done.
endlocal
