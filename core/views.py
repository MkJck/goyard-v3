from celery.result import AsyncResult
from django.http import JsonResponse

def task_status(request, task_id):
    result = AsyncResult(task_id)
    if result.ready():
        return JsonResponse({"status": "done", "result": result.result})
    else:
        return JsonResponse({"status": "processing"})
    
import boto3
from botocore.config import Config
from django.conf import settings

def check_s3_connection(request):
    try:
        s3 = boto3.client(
            's3',
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            endpoint_url="https://storage.yandexcloud.net",
            region_name=settings.AWS_STORAGE_REGION,
            config=Config(connect_timeout=5, read_timeout=5)
        )

        s3.head_bucket(Bucket=settings.AWS_STORAGE_BUCKET_NAME)
        return JsonResponse({"status": "ok", "message": "S3 connection successful"})

    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)
