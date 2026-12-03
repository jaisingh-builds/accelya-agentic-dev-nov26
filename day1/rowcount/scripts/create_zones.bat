@echo off
rem cmd version of create_zones.sh. Run AFTER the rowcount stack is deployed:
rem     day1\rowcount\scripts\create_zones.bat <learner-id>
rem Creates zero-byte markers raw/ validated/ curated/ quarantine/ (idempotent).
setlocal
if "%~1"=="" (
  echo usage: day1\rowcount\scripts\create_zones.bat ^<learner-id^>
  exit /b 1
)
set "ACCT="
for /f %%a in ('aws sts get-caller-identity --profile accelya --query Account --output text 2^>nul') do set "ACCT=%%a"
if not defined ACCT (
  echo Profile accelya is not working - refresh the sandbox keys first.
  exit /b 1
)
set "BUCKET=accelya-m1-%~1-rowcount-%ACCT%"
aws s3api head-bucket --bucket %BUCKET% --region us-east-1 --profile accelya >nul 2>&1 || (
  echo {"level":"ERROR","service":"create-zones","message":"bucket.missing","bucket":"%BUCKET%"}
  echo Deploy the rowcount stack first.
  exit /b 1
)
for %%Z in (raw/ validated/ curated/ quarantine/) do (
  aws s3api put-object --bucket %BUCKET% --key %%Z --server-side-encryption AES256 --region us-east-1 --profile accelya >nul
  echo {"level":"INFO","service":"create-zones","message":"zone.ready","bucket":"%BUCKET%","zone":"%%Z"}
)
echo.
aws s3 ls s3://%BUCKET%/ --region us-east-1 --profile accelya
endlocal
