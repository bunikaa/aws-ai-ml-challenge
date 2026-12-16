import json
import time

import boto3
from botocore.exceptions import ClientError

s3 = boto3.client("s3")
rek = boto3.client("rekognition")


def read_json(bucket, key):
    try:
        return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    except ClientError:
        return None


def write(bucket, key, body, ctype="application/json"):
    s3.put_object(Bucket=bucket, Key=key, Body=body.encode("utf-8"), ContentType=ctype)


def collect(getter, job_id, field):
    # keep the full Rekognition response (JobStatus, VideoMetadata, model version...) + all pages of results
    result, items, token = None, [], None
    while True:
        kwargs = {"JobId": job_id, "MaxResults": 1000}
        if token:
            kwargs["NextToken"] = token
        r = getter(**kwargs)
        if result is None:
            result = r
        items += r.get(field, [])
        token = r.get("NextToken")
        if not token:
            break
    result.pop("NextToken", None)
    result.pop("ResponseMetadata", None)
    result[field] = items
    result["JobId"] = job_id
    return result


def build_report(bucket):
    labels = texts = transcript = None
    for _ in range(8):  # the other Rekognition job may finish a few seconds later
        labels = read_json(bucket, "output/label_detection.json")
        texts = read_json(bucket, "output/text_detection.json")
        transcript = read_json(bucket, "output/transcript.json")
        if labels and texts and transcript:
            break
        time.sleep(5)

    lines = ["VIDEO CONTENT ANALYSIS REPORT", "=" * 30, ""]

    lines.append("DETECTED OBJECTS (labels):")
    best = {}
    for item in (labels or {}).get("Labels", []):
        lab = item.get("Label", {})
        name, conf = lab.get("Name"), lab.get("Confidence", 0)
        if name:
            best[name] = max(best.get(name, 0), conf)
    for name, conf in sorted(best.items(), key=lambda x: -x[1]):
        lines.append("  - %s (%.1f%%)" % (name, conf))
    if not best:
        lines.append("  (none)")
    lines.append("")

    lines.append("DETECTED TEXT:")
    seen = []
    for item in (texts or {}).get("TextDetections", []):
        td = item.get("TextDetection", {})
        if td.get("Type") == "LINE" and td.get("DetectedText") and td["DetectedText"] not in seen:
            seen.append(td["DetectedText"])
    for t in seen:
        lines.append("  - " + t)
    if not seen:
        lines.append("  (none)")
    lines.append("")

    lines.append("TRANSCRIPT:")
    text = ""
    if transcript:
        parts = transcript.get("results", {}).get("transcripts", [])
        text = " ".join(p.get("transcript", "") for p in parts).strip()
    lines.append("  " + (text or "(no speech detected)"))
    lines.append("")

    write(bucket, "output/report.txt", "\n".join(lines), "text/plain; charset=utf-8")
    print("report.txt written: %d labels, %d text lines, transcript %d chars" % (len(best), len(seen), len(text)))


def lambda_handler(event, context):
    for record in event.get("Records", []):
        msg = json.loads(record["Sns"]["Message"])
        print("Notification:", json.dumps(msg))
        if msg.get("Status") != "SUCCEEDED":
            print("Job did not succeed, skipping")
            continue
        bucket = msg["Video"]["S3Bucket"]
        api, job_id = msg.get("API"), msg["JobId"]
        if api == "StartLabelDetection":
            res = collect(rek.get_label_detection, job_id, "Labels")
            write(bucket, "output/label_detection.json", json.dumps(res, default=str))
            print("label_detection.json saved:", res.get("JobStatus"), len(res["Labels"]), "items")
        elif api == "StartTextDetection":
            res = collect(rek.get_text_detection, job_id, "TextDetections")
            write(bucket, "output/text_detection.json", json.dumps(res, default=str))
            print("text_detection.json saved:", res.get("JobStatus"), len(res["TextDetections"]), "items")
        else:
            print("Unknown API:", api)
            continue
        build_report(bucket)
    return {"statusCode": 200}
