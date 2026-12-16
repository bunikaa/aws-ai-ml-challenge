export AWS_PAGER=""
export REG=eu-west-1
export BUCKET=my-lab-1234567890
export COLL=famouspersons
export FN=my-lab-lambda
export TABLE=face_recognition
ACC=$(aws sts get-caller-identity --query Account --output text)
mkdir -p ~/rek && cd ~/rek

echo "===== 1. S3 bucket + Name tag"
aws s3api head-bucket --bucket $BUCKET 2>/dev/null || aws s3api create-bucket --bucket $BUCKET --region $REG --create-bucket-configuration LocationConstraint=$REG
aws s3api put-bucket-tagging --bucket $BUCKET --tagging "TagSet=[{Key=Name,Value=$BUCKET}]"

echo "===== 2. Rekognition collection + Name tag"
aws rekognition create-collection --collection-id $COLL --tags Name=$COLL --region $REG --query StatusCode --output text || echo "(collection probably exists already)"
aws rekognition list-collections --region $REG --query CollectionIds --output text

echo "===== 3. trigger: index/ -> lambda"
FARN=$(aws lambda get-function --function-name $FN --query Configuration.FunctionArn --output text)
aws lambda remove-permission --function-name $FN --statement-id s3-invoke-index >/dev/null 2>&1
aws lambda add-permission --function-name $FN --statement-id s3-invoke-index --action lambda:InvokeFunction --principal s3.amazonaws.com --source-arn arn:aws:s3:::$BUCKET --source-account $ACC >/dev/null
sleep 5
aws s3api put-bucket-notification-configuration --bucket $BUCKET --notification-configuration "{\"LambdaFunctionConfigurations\":[{\"Id\":\"index-upload\",\"LambdaFunctionArn\":\"$FARN\",\"Events\":[\"s3:ObjectCreated:*\"],\"Filter\":{\"Key\":{\"FilterRules\":[{\"Name\":\"prefix\",\"Value\":\"index/\"}]}}}]}"
aws s3api get-bucket-notification-configuration --bucket $BUCKET --query "LambdaFunctionConfigurations[].[Events[0],Filter.Key.FilterRules[0].Value]" --output text
echo "--- lambda code (metadata / collection / table lines):"
curl -s -o fn.zip "$(aws lambda get-function --function-name $FN --query Code.Location --output text)" && unzip -p fn.zip | grep -nEi "metadata|fullname|collection|table|environ" | head -15
aws lambda get-function-configuration --function-name $FN --query Environment.Variables --output json

echo "===== 4. photos from Wikipedia -> s3://$BUCKET/index/ with FullName metadata"
python3 - <<'PY'
import os, hashlib, urllib.request, urllib.parse, boto3
UA = {"User-Agent": "aws-lab-student/1.0 (educational script)"}
def get(f):
    h = hashlib.md5(f.encode()).hexdigest(); q = urllib.parse.quote(f)
    url = f"https://upload.wikimedia.org/wikipedia/commons/thumb/{h[0]}/{h[:2]}/{q}/960px-{q}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read()
s3 = boto3.client("s3", region_name=os.environ["REG"])
people = [("Robert Oppenheimer", "Oppenheimer_(cropped).jpg"),
          ("Albert Einstein", "Albert_Einstein_Head_cleaned.jpg"),
          ("Marie Curie", "Marie_Curie_c._1920s.jpg")]
for i, (name, f) in enumerate(people, 1):
    data = get(f); key = f"image_{i}.jpg"
    open(key, "wb").write(data)
    s3.put_object(Bucket=os.environ["BUCKET"], Key="index/" + key, Body=data,
                  Metadata={"FullName": name}, ContentType="image/jpeg")
    print("uploaded", key, "=", name, len(data), "bytes")
for out, f in [("check_einstein.jpg", "Einstein_1921_by_F_Schmutzer_-_restoration.jpg"),
               ("check_curie.jpg", "Marie_Curie_1903.jpg")]:
    open(out, "wb").write(get(f)); print("validation photo saved:", out)
PY

echo "===== 5. waiting for DynamoDB entries (up to 2 min)"
for i in $(seq 1 12); do
  sleep 10
  N=$(aws dynamodb scan --table-name $TABLE --select COUNT --query Count --output text)
  echo "  $((i*10)) s: $N items"
  [ "$N" -ge 3 ] 2>/dev/null && break
done
aws dynamodb scan --table-name $TABLE --query "Items[].[RekognitionId.S,FullName.S]" --output text
echo "--- lambda logs:"; aws logs tail /aws/lambda/$FN --since 10m 2>&1 | tail -6

echo "===== 6. validation with DIFFERENT photos"
python3 - <<'PY'
import os, boto3
rek = boto3.client("rekognition", region_name=os.environ["REG"])
ddb = boto3.client("dynamodb", region_name=os.environ["REG"])
for p in ["check_einstein.jpg", "check_curie.jpg"]:
    print("---", p)
    r = rek.search_faces_by_image(CollectionId=os.environ["COLL"], Image={"Bytes": open(p, "rb").read()})
    found = False
    for m in r["FaceMatches"]:
        print(m["Face"]["FaceId"], round(m["Face"]["Confidence"], 2), "similarity", round(m["Similarity"], 2))
        it = ddb.get_item(TableName=os.environ["TABLE"], Key={"RekognitionId": {"S": m["Face"]["FaceId"]}})
        if "Item" in it:
            print("Found Person:", it["Item"]["FullName"]["S"]); found = True
    if not found:
        print("Person cannot be recognized")
PY
