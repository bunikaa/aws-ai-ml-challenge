import boto3

comprehend = boto3.client("comprehend")


def lambda_handler(event, context):
    # if the previous step forgot OutputPath, the data sits inside "Payload"
    if "content" not in event and isinstance(event.get("Payload"), dict):
        event = event["Payload"]
    text = event.get("content") or ""
    # Comprehend accepts up to 100 KB; the first ~5 KB is plenty to detect a language
    sample = text.encode("utf-8")[:4900].decode("utf-8", "ignore")
    if sample.strip():
        langs = comprehend.detect_dominant_language(Text=sample)["Languages"]
        code = max(langs, key=lambda l: l["Score"])["LanguageCode"]
    else:
        code = "en"
    print(f"Detected language {code} for {event.get('key')}")
    result = dict(event)
    result["source_language_code"] = code
    return result
