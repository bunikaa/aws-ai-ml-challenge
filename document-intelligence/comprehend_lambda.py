import json
import os
import time

import boto3

comprehend = boto3.client("comprehend")
dynamodb = boto3.resource("dynamodb")

# Языки, которые Comprehend понимает для тональности, сущностей и ключевых фраз
SUPPORTED_LANGUAGES = {"en", "es", "fr", "de", "it", "pt", "ar", "hi", "ja", "ko", "zh", "zh-TW"}


def find_table_name():
    for name in ("DYNAMODB_TABLE", "DYNAMODB_TABLE_NAME", "TABLE_NAME", "OUTPUT_TABLE", "DDB_TABLE"):
        if os.environ.get(name):
            return os.environ[name]
    raise RuntimeError("Table name env variable not found: " + ", ".join(sorted(os.environ)))


def cut(text, max_bytes):
    """Обрезает текст до лимита Comprehend в байтах, не ломая буквы."""
    return text.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")


def lambda_handler(event, context):
    print("Event:", json.dumps(event)[:2000])
    detail = event.get("detail", {})
    if isinstance(detail, str):
        detail = json.loads(detail)
    job_id = detail["JobId"]
    text = detail.get("Text", "")
    if not text.strip():
        print(f"Job {job_id}: empty text, nothing to analyze")
        return {"statusCode": 200}

    short_text = cut(text, 4900)  # detect_sentiment принимает не больше 5000 байт
    long_text = cut(text, 99000)  # остальные методы - до 100 КБ

    language = comprehend.detect_dominant_language(Text=long_text)
    languages = language["Languages"]
    top = max(languages, key=lambda item: item["Score"])
    language_code = top["LanguageCode"]
    if language_code not in SUPPORTED_LANGUAGES:
        print(f"Language {language_code} is not supported for analysis, using en")
        language_code = "en"

    sentiment = comprehend.detect_sentiment(Text=short_text, LanguageCode=language_code)
    entities = comprehend.detect_entities(Text=long_text, LanguageCode=language_code)
    key_phrases = comprehend.detect_key_phrases(Text=long_text, LanguageCode=language_code)

    item = {
        "Id": job_id,
        "CreatedAt": int(time.time()),
        "Language": json.dumps({"Languages": languages}),
        "Sentiment": json.dumps({
            "Sentiment": sentiment["Sentiment"],
            "SentimentScore": sentiment["SentimentScore"],
        }),
        "Entities": json.dumps({"Entities": entities["Entities"]}),
        "KeyPhrases": json.dumps({"KeyPhrases": key_phrases["KeyPhrases"]}),
    }
    dynamodb.Table(find_table_name()).put_item(Item=item)
    print(f"Saved results for job {job_id}: language={language_code}, sentiment={sentiment['Sentiment']}")
    return {"statusCode": 200}


handler = lambda_handler
