export AWS_PAGER=""
REG=eu-west-1
STAGING=my-lab-staging-1234567890
BUCKET=my-lab-1234567890
TOPIC=my-lab-video-analysis-topic
FN=my-lab-video-report-generator
LROLE=my-lab-lambda-role
RROLE=my-lab-rekognition-role
TJOB=my-lab-transcribe-job
ACC=$(aws sts get-caller-identity --query Account --output text)
mkdir -p ~/video && cd ~/video

echo "===== 1. bucket + copy sample.mp4 -> input/"
aws s3api head-bucket --bucket $BUCKET 2>/dev/null || aws s3api create-bucket --bucket $BUCKET --region $REG --create-bucket-configuration LocationConstraint=$REG >/dev/null
aws s3 cp s3://$STAGING/sample.mp4 s3://$BUCKET/input/sample.mp4 --only-show-errors
aws s3 ls s3://$BUCKET/input/

echo "===== 2. SNS topic"
TOPIC_ARN=$(aws sns create-topic --name $TOPIC --query TopicArn --output text); echo "$TOPIC_ARN"

echo "===== 3. Lambda + SNS subscription"
# lambda_function.py lives next to this script
cp "$(dirname "$0")/lambda_function.py" ./lambda_function.py
rm -f fn.zip && zip -q fn.zip lambda_function.py
if aws lambda get-function --function-name $FN >/dev/null 2>&1; then
  aws lambda update-function-code --function-name $FN --zip-file fileb://fn.zip >/dev/null
  aws lambda wait function-updated-v2 --function-name $FN
else
  aws lambda create-function --function-name $FN --runtime python3.14 --handler lambda_function.lambda_handler --role arn:aws:iam::$ACC:role/$LROLE --zip-file fileb://fn.zip --timeout 300 --memory-size 512 >/dev/null
fi
aws lambda wait function-active-v2 --function-name $FN
FARN=$(aws lambda get-function --function-name $FN --query Configuration.FunctionArn --output text); echo "$FARN"
aws lambda remove-permission --function-name $FN --statement-id sns-invoke >/dev/null 2>&1
aws lambda add-permission --function-name $FN --statement-id sns-invoke --action lambda:InvokeFunction --principal sns.amazonaws.com --source-arn $TOPIC_ARN >/dev/null
aws sns subscribe --topic-arn $TOPIC_ARN --protocol lambda --notification-endpoint $FARN --query SubscriptionArn --output text

echo "===== 4. Transcribe -> output/transcript.json (waiting for COMPLETED)"
ST=$(aws transcribe get-transcription-job --transcription-job-name $TJOB --query TranscriptionJob.TranscriptionJobStatus --output text 2>/dev/null)
if [ -z "$ST" ]; then
  aws transcribe start-transcription-job --transcription-job-name $TJOB --language-code en-US --media-format mp4 --media MediaFileUri=s3://$BUCKET/input/sample.mp4 --output-bucket-name $BUCKET --output-key output/transcript.json --query TranscriptionJob.TranscriptionJobStatus --output text
fi
for i in $(seq 1 60); do
  ST=$(aws transcribe get-transcription-job --transcription-job-name $TJOB --query TranscriptionJob.TranscriptionJobStatus --output text)
  echo "  $((i*10)) s: $ST"
  [ "$ST" = "COMPLETED" ] && break
  if [ "$ST" = "FAILED" ]; then aws transcribe get-transcription-job --transcription-job-name $TJOB --query TranscriptionJob.FailureReason --output text; echo "STOP: transcribe failed"; exit 1; fi
  sleep 10
done
[ "$ST" = "COMPLETED" ] || { echo "STOP: transcribe not completed"; exit 1; }
aws s3 ls s3://$BUCKET/output/

echo "===== 5. Rekognition label + text detection (notify SNS)"
RARN=arn:aws:iam::$ACC:role/$RROLE
aws rekognition start-label-detection --video "S3Object={Bucket=$BUCKET,Name=input/sample.mp4}" --notification-channel "SNSTopicArn=$TOPIC_ARN,RoleArn=$RARN" --query JobId --output text
aws rekognition start-text-detection --video "S3Object={Bucket=$BUCKET,Name=input/sample.mp4}" --notification-channel "SNSTopicArn=$TOPIC_ARN,RoleArn=$RARN" --query JobId --output text

echo "===== 6. waiting for report.txt (up to 10 min)"
for i in $(seq 1 60); do
  sleep 10
  if aws s3api head-object --bucket $BUCKET --key output/label_detection.json >/dev/null 2>&1 && aws s3api head-object --bucket $BUCKET --key output/text_detection.json >/dev/null 2>&1 && aws s3api head-object --bucket $BUCKET --key output/report.txt >/dev/null 2>&1; then
    echo "all files ready after $((i*10)) s"; sleep 15; break
  fi
  echo "  ...$((i*10)) s"
done
echo "===== RESULT"
aws s3 ls s3://$BUCKET/output/
aws s3 cp s3://$BUCKET/output/report.txt - | head -40
echo "--- lambda logs:"; aws logs tail /aws/lambda/$FN --since 20m 2>&1 | grep -vE "START|END|REPORT" | tail -8
