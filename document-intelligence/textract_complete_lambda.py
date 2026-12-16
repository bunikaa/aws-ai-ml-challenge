import json
import os

import boto3

textract = boto3.client("textract")
events = boto3.client("events")


def get_full_text(job_id):
    """Собирает текст со всех страниц результата Textract (ответ приходит частями)."""
    lines = []
    kwargs = {"JobId": job_id}
    while True:
        response = textract.get_document_text_detection(**kwargs)
        for block in response.get("Blocks", []):
            if block["BlockType"] == "LINE":
                lines.append(block["Text"])
        next_token = response.get("NextToken")
        if not next_token:
            break
        kwargs["NextToken"] = next_token
    return "\n".join(lines)


def lambda_handler(event, context):
    print("Event:", json.dumps(event))
    for record in event.get("Records", []):
        message = json.loads(record["Sns"]["Message"])
        job_id = message["JobId"]
        status = message.get("Status")
        if status != "SUCCEEDED":
            print(f"Textract job {job_id} finished with status {status}, skipping")
            continue

        text = get_full_text(job_id)
        print(f"Job {job_id}: extracted {len(text)} characters")

        entry = {
            "Source": "custom.textract",
            "DetailType": "TextractTextReady",
            "Detail": json.dumps({"JobId": job_id, "Text": text}),
        }
        bus_name = os.environ.get("EVENT_BUS_NAME") or os.environ.get("EVENT_BUS")
        if bus_name:
            entry["EventBusName"] = bus_name

        result = events.put_events(Entries=[entry])
        if result.get("FailedEntryCount", 0) > 0:
            raise RuntimeError(f"EventBridge put_events failed: {result['Entries']}")
        print(f"Sent TextractTextReady event for job {job_id}")
    return {"statusCode": 200}


handler = lambda_handler
