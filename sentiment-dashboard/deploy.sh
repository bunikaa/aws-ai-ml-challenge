export AWS_PAGER=""
SRC=my-lab-sentiment-source-123456789012
DASH=my-lab-sentiment-dashboard-123456789012
FN=my-lab-analyze-sentiment
ROLE=my-lab-sentiment-lambda-role
REG=eu-west-1
ACC=$(aws sts get-caller-identity --query Account --output text)
mkdir -p ~/dash && cd ~/dash

echo "===== 1. dashboard bucket = public website"
aws s3api head-bucket --bucket $DASH 2>/dev/null || aws s3api create-bucket --bucket $DASH --region $REG --create-bucket-configuration LocationConstraint=$REG
aws s3api put-public-access-block --bucket $DASH --public-access-block-configuration BlockPublicAcls=false,IgnorePublicAcls=false,BlockPublicPolicy=false,RestrictPublicBuckets=false
sleep 3
aws s3api put-bucket-policy --bucket $DASH --policy "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Sid\":\"PublicRead\",\"Effect\":\"Allow\",\"Principal\":\"*\",\"Action\":\"s3:GetObject\",\"Resource\":\"arn:aws:s3:::$DASH/*\"}]}"
aws s3 website s3://$DASH/ --index-document index.html

echo "===== 2. index.html -> dashboard"
aws s3 cp s3://$SRC/index.html ./index.html --only-show-errors
aws s3 cp s3://$SRC/function.py ./function.py --only-show-errors
aws s3 cp ./index.html s3://$DASH/index.html --content-type "text/html; charset=utf-8" --only-show-errors

echo "===== 3. lambda"
rm -f function.zip && zip -q function.zip function.py
if aws lambda get-function --function-name $FN >/dev/null 2>&1; then
  aws lambda update-function-code --function-name $FN --zip-file fileb://function.zip >/dev/null
  aws lambda wait function-updated-v2 --function-name $FN
  aws lambda update-function-configuration --function-name $FN --runtime python3.14 --handler function.lambda_handler --role arn:aws:iam::$ACC:role/$ROLE --timeout 300 --memory-size 256 --environment "Variables={INPUT_BUCKET=$SRC,OUTPUT_BUCKET=$DASH}" >/dev/null
else
  aws lambda create-function --function-name $FN --runtime python3.14 --handler function.lambda_handler --role arn:aws:iam::$ACC:role/$ROLE --zip-file fileb://function.zip --timeout 300 --memory-size 256 --environment "Variables={INPUT_BUCKET=$SRC,OUTPUT_BUCKET=$DASH}" >/dev/null
fi
aws lambda wait function-active-v2 --function-name $FN
aws lambda wait function-updated-v2 --function-name $FN
FARN=$(aws lambda get-function --function-name $FN --query Configuration.FunctionArn --output text)

echo "===== 4. permission for S3 + trigger on .csv"
aws lambda remove-permission --function-name $FN --statement-id s3-invoke-csv >/dev/null 2>&1
aws lambda add-permission --function-name $FN --statement-id s3-invoke-csv --action lambda:InvokeFunction --principal s3.amazonaws.com --source-arn arn:aws:s3:::$SRC --source-account $ACC >/dev/null
sleep 5
aws s3api put-bucket-notification-configuration --bucket $SRC --notification-configuration "{\"LambdaFunctionConfigurations\":[{\"Id\":\"csv-upload\",\"LambdaFunctionArn\":\"$FARN\",\"Events\":[\"s3:ObjectCreated:*\"],\"Filter\":{\"Key\":{\"FilterRules\":[{\"Name\":\"suffix\",\"Value\":\".csv\"}]}}}]}"

echo "===== 5. test: upload csv again, wait for results.json (up to 3 min)"
aws s3 cp s3://$SRC/customer_reviews.csv ./customer_reviews.csv --only-show-errors
aws s3 cp ./customer_reviews.csv s3://$SRC/customer_reviews.csv --only-show-errors
OK=no
for i in $(seq 1 18); do
  sleep 10
  if aws s3api head-object --bucket $DASH --key results.json >/dev/null 2>&1; then OK=yes; echo "results.json READY after $((i*10)) s"; break; fi
  echo "  ...waiting $((i*10)) s"
done
if [ "$OK" = no ]; then
  echo "===== trigger did not produce results.json -> calling the function directly"
  aws lambda invoke --function-name $FN --cli-read-timeout 310 --cli-binary-format raw-in-base64-out --payload "{\"Records\":[{\"s3\":{\"bucket\":{\"name\":\"$SRC\"},\"object\":{\"key\":\"customer_reviews.csv\"}}}]}" --log-type Tail /tmp/out.json > /tmp/meta.json
  python3 -c "import json,base64;m=json.load(open('/tmp/meta.json'));print('FunctionError:',m.get('FunctionError'));print(base64.b64decode(m.get('LogResult','')).decode()[-1500:])"
fi

echo "===== SUMMARY"
echo "--- function:"; aws lambda get-function-configuration --function-name $FN --query "[Runtime,Handler,Timeout,Environment.Variables]" --output json
echo "--- trigger:"; aws s3api get-bucket-notification-configuration --bucket $SRC --query "LambdaFunctionConfigurations[].[Events[0],Filter.Key.FilterRules[0].Value]" --output text
echo "--- dashboard files:"; aws s3 ls s3://$DASH/
echo "--- results.json start:"; aws s3 cp s3://$DASH/results.json - 2>/dev/null | head -c 400; echo
echo "--- logs:"; aws logs tail /aws/lambda/$FN --since 15m 2>&1 | tail -8
echo "SITE: http://$DASH.s3-website-$REG.amazonaws.com"
