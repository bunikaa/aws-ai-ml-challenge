# Код функции my-lab-lambda из задания EPAM AWS Challenge (Text-to-Speech API).
# Код написан организаторами задания, не мной: в задании его нужно было только прочитать.
# Перед публикацией на GitHub решить, выкладывать ли его целиком или только описать.

import boto3
import json
import uuid
from datetime import datetime, timedelta
import os
import base64
from botocore.exceptions import ClientError

# Initialize AWS service clients
polly = boto3.client('polly')
s3 = boto3.client('s3')
dynamodb = boto3.resource('dynamodb')

# Environment variables
BUCKET_NAME = os.environ.get('BUCKET_NAME', 'tts-audio-files-default')
TABLE_NAME = os.environ.get('TABLE_NAME', 'TTSConversionHistory')
REGION = os.environ.get('AWS_REGION', 'us-east-1')
USE_PRESIGNED_URL = os.environ.get('USE_PRESIGNED_URL', 'false').lower() == 'true'
URL_EXPIRATION = int(os.environ.get('URL_EXPIRATION', '3600'))

def generate_audio_url(bucket, key, region):
    """Generate public or presigned URL for audio file"""
    if USE_PRESIGNED_URL:
        try:
            url = s3.generate_presigned_url(
                'get_object',
                Params={'Bucket': bucket, 'Key': key},
                ExpiresIn=URL_EXPIRATION
            )
            return url
        except ClientError as e:
            print(f"Error generating presigned URL: {e}")
            raise
    else:
        return f"https://{bucket}.s3.{region}.amazonaws.com/{key}"

def lambda_handler(event, context):
    """Main handler for text-to-speech conversion"""

    print(f"Received event: {json.dumps(event)}")

    headers = {
        'Content-Type': 'application/json',
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Headers': 'Content-Type,X-Amz-Date,Authorization,X-Api-Key,X-Amz-Security-Token',
        'Access-Control-Allow-Methods': 'POST,GET'
    }

    try:
        # Parse request body
        if event.get('body'):
            if isinstance(event['body'], str):
                try:
                    body = json.loads(event['body'])
                except json.JSONDecodeError:
                    if event.get('isBase64Encoded'):
                        decoded_body = base64.b64decode(event['body']).decode('utf-8')
                        body = json.loads(decoded_body)
                    else:
                        raise ValueError("Invalid JSON in request body")
            else:
                body = event['body']
        else:
            body = {}

        # Extract and validate parameters
        text = body.get('text', '').strip()
        voice_id = body.get('voiceId', '').strip() or None
        output_format = body.get('outputFormat', 'mp3')
        engine = body.get('engine', '').strip() or None
        language_code = body.get('languageCode', 'en-US')
        speech_rate = body.get('speechRate', 'medium')

        # Input validation
        if not text:
            return {
                'statusCode': 400,
                'headers': headers,
                'body': json.dumps({
                    'error': 'Bad Request',
                    'message': 'Text parameter is required and cannot be empty'
                })
            }

        if not voice_id or not engine:
            return {
                'statusCode': 400,
                'headers': headers,
                'body': json.dumps({
                    'error': 'Bad Request',
                    'message': 'The voice_id and engine parameters are required and cannot be empty'
                })
            }

        # Text length validation
        max_length = 3000
        if len(text) > max_length:
            return {
                'statusCode': 400,
                'headers': headers,
                'body': json.dumps({
                    'error': 'Bad Request',
                    'message': f'Text exceeds maximum length of {max_length} characters'
                })
            }

        # Generate unique identifiers
        request_id = str(uuid.uuid4())
        timestamp = datetime.utcnow()
        timestamp_str = timestamp.isoformat() + 'Z'

        # Prepare SSML if speech rate is specified
        if speech_rate != 'medium':
            rate_map = {'slow': '85%', 'medium': '100%', 'fast': '120%'}
            ssml_text = f'<speak><prosody rate="{rate_map.get(speech_rate, "100%")}">{text}</prosody></speak>'
            text_type = 'ssml'
        else:
            ssml_text = text
            text_type = 'text'

        # Call Polly to synthesize speech
        print(f"Calling Polly with voice: {voice_id}, engine: {engine}")

        try:
            polly_params = {
                'OutputFormat': output_format,
                'VoiceId': voice_id,
                'Engine': engine,
                'LanguageCode': language_code
            }

            if text_type == 'ssml':
                polly_params['Text'] = ssml_text
                polly_params['TextType'] = 'ssml'
            else:
                polly_params['Text'] = text
                polly_params['TextType'] = 'text'

            polly_response = polly.synthesize_speech(**polly_params)

        except polly.exceptions.EngineNotSupportedException:
            print(f"Neural engine not supported for voice {voice_id}, falling back to standard")
            engine = 'standard'
            polly_params['Engine'] = 'standard'
            polly_response = polly.synthesize_speech(**polly_params)

        except ClientError as e:
            error_code = e.response['Error']['Code']
            error_message = e.response['Error']['Message']
            print(f"Polly error: {error_code} - {error_message}")

            return {
                'statusCode': 400,
                'headers': headers,
                'body': json.dumps({
                    'error': 'Polly Error',
                    'message': error_message
                })
            }

        # Read audio stream
        audio_stream = polly_response['AudioStream'].read()
        audio_size = len(audio_stream)

        # Prepare S3 object key with folder structure
        date_prefix = timestamp.strftime('%Y/%m/%d')
        file_extension = 'mp3' if output_format == 'mp3' else output_format.replace('_', '.')
        s3_key = f"audio/{date_prefix}/{request_id}.{file_extension}"

        # Determine content type
        content_type_map = {
            'mp3': 'audio/mpeg',
            'ogg_vorbis': 'audio/ogg',
            'pcm': 'audio/pcm'
        }
        content_type = content_type_map.get(output_format, 'audio/mpeg')

        # Upload to S3
        print(f"Uploading to S3: {BUCKET_NAME}/{s3_key}")

        try:
            s3_response = s3.put_object(
                Bucket=BUCKET_NAME,
                Key=s3_key,
                Body=audio_stream,
                ContentType=content_type,
                Metadata={
                    'request-id': request_id,
                    'voice-id': voice_id,
                    'text-length': str(len(text)),
                    'engine': engine,
                    'language-code': language_code,
                    'timestamp': timestamp_str
                },
                CacheControl='public, max-age=3600',
                ContentDisposition=f'inline; filename="{request_id}.{file_extension}"'
            )
        except ClientError as e:
            print(f"S3 upload error: {e}")
            return {
                'statusCode': 500,
                'headers': headers,
                'body': json.dumps({
                    'error': 'Storage Error',
                    'message': 'Failed to save audio file'
                })
            }

        # Generate audio file URL
        audio_url = generate_audio_url(BUCKET_NAME, s3_key, REGION)

        # Calculate additional metadata
        duration_estimate = len(text) * 0.06

        # Log to DynamoDB
        print(f"Logging to DynamoDB table: {TABLE_NAME}")

        try:
            table = dynamodb.Table(TABLE_NAME)

            dynamodb_item = {
                'RequestID': request_id,
                'Timestamp': timestamp_str,
                'InputText': text[:500] if len(text) > 500 else text,
                'FullTextLength': len(text),
                'VoiceID': voice_id,
                'Engine': engine,
                'LanguageCode': language_code,
                'OutputFormat': output_format,
                'AudioFileURL': audio_url,
                'S3Bucket': BUCKET_NAME,
                'S3Key': s3_key,
                'FileSize': audio_size,
                'EstimatedDuration': int(duration_estimate),
                'SpeechRate': speech_rate,
                'RequestMetadata': {
                    'sourceIp': event.get('requestContext', {}).get('identity', {}).get('sourceIp', 'unknown'),
                    'userAgent': event.get('headers', {}).get('User-Agent', 'unknown'),
                    'apiId': event.get('requestContext', {}).get('apiId', 'unknown'),
                    'stage': event.get('requestContext', {}).get('stage', 'unknown')
                },
                'TTL': int((timestamp + timedelta(days=30)).timestamp())
            }

            table.put_item(Item=dynamodb_item)

        except ClientError as e:
            print(f"DynamoDB error (non-fatal): {e}")

        print(f"Audio successfully generated. Voice={voice_id} engine={engine} url={audio_url}")

        # Prepare success response
        response_body = {
            'success': True,
            'requestId': request_id,
            'audioUrl': audio_url,
            'metadata': {
                'voiceId': voice_id,
                'engine': engine,
                'languageCode': language_code,
                'format': output_format,
                'fileSize': audio_size,
                'textLength': len(text),
                'estimatedDuration': round(duration_estimate, 2),
                'timestamp': timestamp_str
            },
            'message': 'Text successfully converted to speech'
        }

        return {
            'statusCode': 200,
            'headers': headers,
            'body': json.dumps(response_body)
        }

    except Exception as e:
        print(f"Unexpected error: {str(e)}")
        import traceback
        traceback.print_exc()

        return {
            'statusCode': 500,
            'headers': headers,
            'body': json.dumps({
                'error': 'Internal Server Error',
                'message': 'An unexpected error occurred',
                'requestId': context.request_id if context else 'unknown'
            })
        }
