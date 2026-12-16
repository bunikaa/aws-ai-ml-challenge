import boto3

translate = boto3.client("translate")


def pieces(text):
    # Translate accepts up to 10,000 bytes per call: cut the text into chunks by lines
    buf = ""
    for line in text.splitlines(keepends=True):
        for i in range(0, len(line), 2000):
            seg = line[i:i + 2000]
            if buf and len((buf + seg).encode("utf-8")) > 9000:
                yield buf
                buf = ""
            buf += seg
    if buf:
        yield buf


def lambda_handler(event, context):
    if "content" not in event and isinstance(event.get("Payload"), dict):
        event = event["Payload"]
    text = event.get("content") or ""
    src = event.get("source_language_code") or "auto"
    if src == "en":
        translated = text
    else:
        out = []
        for p in pieces(text):
            if p.strip():
                t = translate.translate_text(
                    Text=p, SourceLanguageCode=src, TargetLanguageCode="en"
                )["TranslatedText"]
                out.append(t + ("\n" if p.endswith("\n") else ""))
            else:
                out.append(p)
        translated = "".join(out)
    print(f"Translated {event.get('key')} from {src} to en: {translated[:200]}")
    return {"content": translated, "bucket": event.get("bucket"), "key": event.get("key")}
