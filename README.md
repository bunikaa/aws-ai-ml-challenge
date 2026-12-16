# EPAM AWS Challenge: AI/ML (December 2026)

**Result: 10 / 10 tasks passed · final score 929.56 / 1000 · 35th place on the leaderboard · certificate received**

Seven-day online challenge by EPAM Campus: 10 hands-on tasks in a temporary AWS sandbox, each auto-checked by the Syndicate platform. The score depended on completeness, time spent and the number of verification attempts.

---

## Українською коротко

Тижневий челендж EPAM Campus з AWS AI/ML: 10 практичних задач у тимчасовому AWS-акаунті, кожну перевіряє автоматична система. Я пройшла всі 10 (фінальний бал 929.56/1000, 35 місце, сертифікат). Більшість інфраструктури розгортала через **AWS CLI / boto3 у CloudShell** однією командою-скриптом, а не кліками в консолі.

---

## Tasks

| # | Task | AWS services | Attempts | Code |
|---|---|---|---|---|
| 1 | Speech-to-text with vocabulary filters | Transcribe | 1 | console |
| 2 | Text-to-Speech REST API | API Gateway, Lambda, Polly, S3 | 1 | [polly-tts-api](polly-tts-api/) |
| 3 | Deploy an open-source LLM (Ollama + LiteLLM + Open WebUI) | ECS Fargate, ALB, Service Connect, Secrets Manager | 1 | CLI |
| 4 | Document → audio | Textract, Polly, S3 | 4 | console |
| 5 | Document intelligence pipeline | Textract, SNS, EventBridge, Comprehend, DynamoDB, Lambda | 2 | [document-intelligence](document-intelligence/) |
| 6 | Language detection & translation workflow | Step Functions, Comprehend, Translate, Lambda, IAM | 1 | [language-translation](language-translation/) |
| 7 | Customer sentiment dashboard (public website) | S3 static hosting, Lambda, Comprehend, Chart.js | 1 | [sentiment-dashboard](sentiment-dashboard/) |
| 8 | Serverless facial recognition | Rekognition (collections), S3, Lambda, DynamoDB | 1 | [face-recognition](face-recognition/) |
| 9 | FAQ chatbot | Lex V2, Lambda, S3 | 1 | [lex-faq-bot](lex-faq-bot/) |
| 10 | Video content analyzer | Rekognition Video, Transcribe, SNS, Lambda, S3 | 2 | [video-analyzer](video-analyzer/) |

## Highlights

- **Event-driven pipelines**: S3 → Lambda, SNS → Lambda, EventBridge rules, Step Functions orchestration.
- **Async AI jobs** (Textract, Transcribe, Rekognition Video) with completion notifications — including controlling the *order* of jobs when one step depends on another's output.
- **IAM done right**: execution roles vs. resource-based policies (who the function may call vs. who may call the function), least-privilege inline policies.
- **Infrastructure from the command line**: idempotent bash / boto3 scripts that create or update resources and then self-verify the result (e.g. the Lex script asks the bot all 5 test questions; the face-recognition script checks a *different* photo against the collection).

## Lessons learned

1. Read the checker's failure details first — twice the code was right, but the checker expected something extra (the full Rekognition response with `JobStatus`; no leftover test records in DynamoDB).
2. Leftover test data can break automated validation: the checker uploads its own files and reads "the first" record.
3. One script with all names inside is more reliable than many small copy-pasted commands that depend on shell variables.
4. In async pipelines, sequencing is enforced by *when* you start the next job, even without an orchestrator.

## Notes

- All account IDs and sandbox resource names are replaced with placeholders (`my-lab`, `123456789012`). The sandbox accounts were temporary and no longer exist.
- Scripts are written for AWS CloudShell (`eu-west-1`).
