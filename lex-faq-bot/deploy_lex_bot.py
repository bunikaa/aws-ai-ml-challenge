import io, json, time, zipfile, urllib.request, boto3

REG = "eu-west-1"
BOT = "UniversityFAQBot-mylab"
LEXROLE = "LexBotExecutionRole-mylab"
FN = "LexFulfillmentFunction-mylab"
BUCKET = "lex-faq-mylab-1234567890"
KEY = "sample-faq.json"

ACC = boto3.client("sts").get_caller_identity()["Account"]
s3 = boto3.client("s3", region_name=REG)
lam = boto3.client("lambda", region_name=REG)
lex = boto3.client("lexv2-models", region_name=REG)
rt = boto3.client("lexv2-runtime", region_name=REG)

FAQ = {
    "CourseInfo": {"answer": "This course covers cloud computing fundamentals including AWS core services, serverless computing, infrastructure as code, and DevOps practices. Classes meet twice a week for 90 minutes each session."},
    "OfficeHours": {"answer": "Office hours are held Monday and Wednesday from 2:00 PM to 4:00 PM in Building A, Room 205. You can also schedule a virtual appointment via the course portal."},
    "ContactInfo": {"answer": "You can reach the instructor at professor@university.edu. For technical support, contact the IT help desk at helpdesk@university.edu or call 555-0100 during business hours."},
    "Prerequisites": {"answer": "Prerequisites for this course include Introduction to Programming (CS101) and basic familiarity with Linux command line. No prior cloud experience is required."},
    "Grading": {"answer": "Grading breakdown: Weekly Assignments 40%, Midterm Exam 25%, Final Project 25%, Participation 10%. Grades are posted within one week of submission."},
}

UTTS = {
    "CourseInfo": ["What is this course about", "Tell me about the course", "What topics are covered",
                   "When does the course meet", "What is the course format", "Give me the course description"],
    "OfficeHours": ["When are office hours", "What are the office hours", "Where are office hours held",
                    "When can I meet the instructor in person", "Can I schedule a virtual appointment", "Office hours schedule"],
    "ContactInfo": ["How do I contact the professor", "What is the instructor email", "How can I reach the instructor",
                    "Who do I contact for technical support", "What is the help desk phone number", "Contact details"],
    "Prerequisites": ["What are the prerequisites", "Do I need any prior experience", "What should I take before this course",
                      "Are there any requirements for this course", "Do I need cloud experience", "Course prerequisites"],
    "Grading": ["How am I graded", "What is the grading breakdown", "How is the final grade calculated",
                "How much is the final project worth", "When are grades posted", "Grading policy"],
}

QUESTIONS = ["What is this course about?", "When are office hours?", "How do I contact the professor?",
             "What are the prerequisites?", "How am I graded?"]

LAMBDA_CODE = r'''import json
import os

import boto3

s3 = boto3.client("s3")
_faq = None

FALLBACK = ("Sorry, I don't have an answer for that yet. You can ask about the course, "
            "office hours, contact details, prerequisites or grading.")


def load_faq():
    global _faq
    if _faq is None:
        obj = s3.get_object(Bucket=os.environ["FAQ_BUCKET_NAME"], Key=os.environ["FAQ_FILE_KEY"])
        _faq = json.loads(obj["Body"].read().decode("utf-8"))
    return _faq


def lambda_handler(event, context):
    intent = event["sessionState"]["intent"]
    name = intent["name"]
    print(json.dumps({"intent": name, "question": event.get("inputTranscript")}))
    entry = load_faq().get(name)
    answer = entry.get("answer") if isinstance(entry, dict) else entry
    intent["state"] = "Fulfilled"
    return {
        "sessionState": {"dialogAction": {"type": "Close"}, "intent": intent},
        "messages": [{"contentType": "PlainText", "content": answer or FALLBACK}],
    }
'''

print("===== 1. sample-faq.json -> S3")
s3.put_object(Bucket=BUCKET, Key=KEY, Body=json.dumps(FAQ, indent=2).encode("utf-8"), ContentType="application/json")
print("uploaded s3://%s/%s" % (BUCKET, KEY))

print("===== 2. Lambda: code, runtime, handler, env vars")
fn = lam.get_function(FunctionName=FN)
FARN = fn["Configuration"]["FunctionArn"]
orig = urllib.request.urlopen(fn["Code"]["Location"]).read()
buf = io.BytesIO()
with zipfile.ZipFile(io.BytesIO(orig)) as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
    for item in zin.infolist():
        if item.filename != "lambda_function.py":
            zout.writestr(item, zin.read(item.filename))
    zi = zipfile.ZipInfo("lambda_function.py")
    zi.external_attr = 0o644 << 16
    zi.compress_type = zipfile.ZIP_DEFLATED
    zout.writestr(zi, LAMBDA_CODE)
lam.update_function_code(FunctionName=FN, ZipFile=buf.getvalue())
lam.get_waiter("function_updated_v2").wait(FunctionName=FN)
lam.update_function_configuration(FunctionName=FN, Runtime="python3.14", Handler="lambda_function.lambda_handler",
                                  Timeout=15, Environment={"Variables": {"FAQ_BUCKET_NAME": BUCKET, "FAQ_FILE_KEY": KEY}})
lam.get_waiter("function_updated_v2").wait(FunctionName=FN)
c = lam.get_function_configuration(FunctionName=FN)
print(c["Runtime"], c["Handler"], c["Environment"]["Variables"])

print("===== 3. Lex bot")
LEXROLE_ARN = "arn:aws:iam::%s:role/%s" % (ACC, LEXROLE)
found = lex.list_bots(filters=[{"name": "BotName", "values": [BOT], "operator": "EQ"}])["botSummaries"]
if found:
    bot_id = found[0]["botId"]
    print("bot already exists:", bot_id)
else:
    bot_id = lex.create_bot(botName=BOT, roleArn=LEXROLE_ARN, dataPrivacy={"childDirected": False},
                            idleSessionTTLInSeconds=900)["botId"]
    print("bot created:", bot_id)
lex.get_waiter("bot_available").wait(botId=bot_id)
try:
    lex.describe_bot_locale(botId=bot_id, botVersion="DRAFT", localeId="en_US")
    print("locale en_US already exists")
except lex.exceptions.ResourceNotFoundException:
    lex.create_bot_locale(botId=bot_id, botVersion="DRAFT", localeId="en_US", nluIntentConfidenceThreshold=0.40)
    print("locale en_US created (threshold 0.40)")
lex.get_waiter("bot_locale_created").wait(botId=bot_id, botVersion="DRAFT", localeId="en_US")

print("===== 4. intents")
existing = {i["intentName"] for i in lex.list_intents(botId=bot_id, botVersion="DRAFT", localeId="en_US",
                                                        maxResults=100)["intentSummaries"]}
for name, utts in UTTS.items():
    if name in existing:
        print("intent already exists:", name)
        continue
    lex.create_intent(botId=bot_id, botVersion="DRAFT", localeId="en_US", intentName=name,
                      sampleUtterances=[{"utterance": u} for u in utts], fulfillmentCodeHook={"enabled": True})
    print("intent created:", name, len(utts), "utterances")

print("===== 5. build (1-3 min)")
lex.build_bot_locale(botId=bot_id, botVersion="DRAFT", localeId="en_US")
time.sleep(10)
lex.get_waiter("bot_locale_built").wait(botId=bot_id, botVersion="DRAFT", localeId="en_US",
                                        WaiterConfig={"Delay": 10, "MaxAttempts": 60})
print("built")

print("===== 6. version + alias production")
ver = lex.create_bot_version(botId=bot_id, botVersionLocaleSpecification={"en_US": {"sourceBotVersion": "DRAFT"}})["botVersion"]
lex.get_waiter("bot_version_available").wait(botId=bot_id, botVersion=ver, WaiterConfig={"Delay": 10, "MaxAttempts": 60})
print("version:", ver)
locale_settings = {"en_US": {"enabled": True, "codeHookSpecification": {
    "lambdaCodeHook": {"lambdaARN": FARN, "codeHookInterfaceVersion": "1.0"}}}}
logs = {"textLogSettings": [{"enabled": True, "destination": {"cloudWatch": {
    "cloudWatchLogGroupArn": "arn:aws:logs:%s:%s:log-group:/aws/lex/%s" % (REG, ACC, BOT), "logPrefix": "production/"}}}]}
aliases = {a["botAliasName"]: a["botAliasId"] for a in lex.list_bot_aliases(botId=bot_id)["botAliasSummaries"]}


def put_alias(extra):
    if "production" in aliases:
        lex.update_bot_alias(botAliasId=aliases["production"], botAliasName="production", botId=bot_id,
                             botVersion=ver, botAliasLocaleSettings=locale_settings, **extra)
        return aliases["production"]
    return lex.create_bot_alias(botAliasName="production", botId=bot_id, botVersion=ver,
                                botAliasLocaleSettings=locale_settings, **extra)["botAliasId"]


try:
    alias_id = put_alias({"conversationLogSettings": logs})
    print("alias with conversation logs")
except Exception as e:
    print("(conversation logs skipped:", str(e)[:120], ")")
    alias_id = put_alias({})
lex.get_waiter("bot_alias_available").wait(botId=bot_id, botAliasId=alias_id)
ALIAS_ARN = "arn:aws:lex:%s:%s:bot-alias/%s/%s" % (REG, ACC, bot_id, alias_id)
print("alias production:", ALIAS_ARN, "-> version", ver)

print("===== 7. Lambda resource policy for lexv2.amazonaws.com (scoped to alias)")
try:
    lam.remove_permission(FunctionName=FN, StatementId="lex-production-alias")
except lam.exceptions.ResourceNotFoundException:
    pass
lam.add_permission(FunctionName=FN, StatementId="lex-production-alias", Action="lambda:InvokeFunction",
                   Principal="lexv2.amazonaws.com", SourceArn=ALIAS_ARN, SourceAccount=ACC)
print("permission added")
time.sleep(10)

print("===== 8. test the 5 questions through alias production")
for i, q in enumerate(QUESTIONS):
    r = rt.recognize_text(botId=bot_id, botAliasId=alias_id, localeId="en_US",
                          sessionId="check-%d-%d" % (int(time.time()), i), text=q)
    intent = r.get("sessionState", {}).get("intent", {}).get("name")
    msg = (r.get("messages") or [{}])[0].get("content")
    print("Q:", q, "\n   intent:", intent, "\n   A:", msg)
print("===== DONE")
