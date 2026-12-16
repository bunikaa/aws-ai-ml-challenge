import json
import os
import urllib.parse

import boto3

textract = boto3.client("textract")


def get_s3_objects(event):
    """Достаёт (bucket, key) из события S3 - и прямого, и пришедшего через EventBridge."""
    objects = []
    for record in event.get("Records", []):
        if "s3" in record:
            bucket = record["s3"]["bucket"]["name"]
            key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
            objects.append((bucket, key))
    if not objects and "detail" in event:
        detail = event["detail"]
        objects.append((detail["bucket"]["name"], detail["object"]["key"]))
    return objects


def lambda_handler(event, context):
    print("Event:", json.dumps(event))
    job_ids = []
    for bucket, key in get_s3_objects(event):
        if not key.lower().endswith(".pdf"):
            print(f"Skip non-PDF file: {key}")
            continue
        response = textract.start_document_text_detection(
            DocumentLocation={"S3Object": {"Bucket": bucket, "Name": key}},
            NotificationChannel={
                "SNSTopicArn": os.environ["TEXTRACT_SNS_TOPIC"],
                "RoleArn": os.environ["TEXTRACT_PUBLISH_ROLE"],
            },
        )
        print(f"Started Textract job {response['JobId']} for s3://{bucket}/{key}")
        job_ids.append(response["JobId"])
    return {"statusCode": 200, "JobIds": job_ids}


handler = lambda_handler
