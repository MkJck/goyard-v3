import uuid
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from .tasks import process_and_recognize

# --- S3 клиент ---
S3_ENDPOINT = getattr(settings, "S3_ENDPOINT", "https://storage.yandexcloud.net")
s3 = boto3.client(
    "s3",
    aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
    aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
    endpoint_url=S3_ENDPOINT,
    region_name=getattr(settings, "AWS_STORAGE_REGION", None),
    config=Config(connect_timeout=5, read_timeout=30),
)


@csrf_exempt
def upload_photo(request):
    """
    1. Получает файл через multipart/form-data
    2. Грузит файл в S3 (raw_photos/)
    3. Запускает Celery таску process_and_recognize с ключом и content_type
    4. Возвращает task_id
    """
    if request.method != "POST":
        return JsonResponse({"error": "only POST allowed"}, status=405)

    file = request.FILES.get("photo")
    if not file:
        return JsonResponse({"error": "no file provided"}, status=400)

    content_type = file.content_type
    bucket = settings.AWS_STORAGE_BUCKET_NAME
    s3_key = f"raw_photos/{uuid.uuid4()}_{file.name}"

    try:
        s3.put_object(
            Bucket=bucket,
            Key=s3_key,
            Body=file.read(),
            ContentType=content_type,
        )
    except ClientError as e:
        return JsonResponse({"error": f"s3 upload failed: {str(e)}"}, status=500)

    # Запускаем таску Celery
    task = process_and_recognize.delay(s3_key, content_type)

    return JsonResponse({"task_id": task.id, "s3_key": s3_key})








# from django.http import JsonResponse
# from .tasks import upload_photo_to_s3 
# from django.views.decorators.csrf import csrf_exempt

# @csrf_exempt
# def upload_photo(request):
#     if request.method != "POST":
#         return JsonResponse({"error": "Only POST allowed"}, status=405)

#     file = request.FILES.get("photo")
#     if not file:
#         return JsonResponse({"error": "No photo provided"}, status=400)

#     # Читаем содержимое файла в байты
#     file_bytes = file.read()
#     content_type = file.content_type

#     # Отправляем таску в Celery
#     task = upload_photo_to_s3.delay(file_bytes, content_type)

#     # Возвращаем клиенту task_id
#     return JsonResponse({"task_id": task.id, "status": "processing"})