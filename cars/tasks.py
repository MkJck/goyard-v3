# import boto3
# from celery import shared_task
# from django.conf import settings
# import uuid

# s3_client = boto3.client(
#     "s3",
#     aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
#     aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
#     region_name=settings.AWS_STORAGE_REGION,
# )

# @shared_task(time_limit=10, soft_time_limit=5)
# def upload_photo_to_s3(file_content, content_type):
#     file_key = f"raw_photos/{uuid.uuid4()}.jpg"
#     try:
#         s3_client.put_object(
#             Bucket=settings.AWS_STORAGE_BUCKET_NAME,
#             Key=file_key,
#             Body=file_content,
#             ContentType=content_type
#         )
#     except Exception as e:
#         return {"error": str(e)}

#     file_url = f"https://{settings.AWS_STORAGE_BUCKET_NAME}.s3.{settings.AWS_STORAGE_REGION}.yandexcloud.net/{file_key}"
#     return {"url": file_url}

import json
import logging
import time
import uuid
import requests
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from celery import shared_task
from django.conf import settings

logger = logging.getLogger(__name__)

S3_ENDPOINT = getattr(settings, "S3_ENDPOINT", "https://storage.yandexcloud.net")
s3 = boto3.client(
    "s3",
    aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
    aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
    endpoint_url=S3_ENDPOINT,
    region_name=getattr(settings, "AWS_STORAGE_REGION", None),
    config=Config(connect_timeout=5, read_timeout=60),
)

def _extract_json_from_text(text: str) -> dict:
    import re
    text = text.strip()
    m = re.search(r"```(?:json\s*)?(.*?)```", text, flags=re.S)
    if m:
        try:
            return json.loads(m.group(1).strip())
        except Exception:
            pass
    try:
        return json.loads(text)
    except Exception:
        pass
    start = None
    for i, ch in enumerate(text):
        if ch in "{[":
            start = i
            break
    if start is None:
        raise ValueError("No JSON object found")
    for j in range(len(text) - 1, start, -1):
        try:
            return json.loads(text[start:j + 1])
        except Exception:
            continue
    raise ValueError("Could not parse JSON")

@shared_task(bind=True, time_limit=180, soft_time_limit=170)
def process_and_recognize(self, in_key: str, content_type: str):
    """
    1) Получаем ключ входного файла (уже в S3)
    2) Готовим ключ для результата
    3) Отправляем задачу в BEN2
    4) Ждём окончания обработки
    5) Проверяем выходной ключ
    6) Генерим presigned_url
    7) Достаём prompt
    8) Шлём в OpenAI
    9) Парсим JSON
    """
    bucket = settings.AWS_STORAGE_BUCKET_NAME
    out_key = f"processed_photos/{uuid.uuid4()}.jpg"

    # --- 1. BEN2 ---
    ben2_url = getattr(settings, "BEN2_URL", None)
    if not ben2_url:
        return {"status": "error", "error": "BEN2_URL not set"}
    try:
        r = requests.post(ben2_url, json={"bucket": bucket, "input_path": in_key, "output_path": out_key}, timeout=(5, 300))
    except Exception as e:
        return {"status": "error", "error": f"ben2 request failed: {e}"}
    if r.status_code not in (200, 202):
        return {"status": "error", "error": f"ben2 bad status: {r.status_code}, {r.text}"}
    ben2_json = r.json()
    job_id = ben2_json.get("job_id")
    if job_id:
        status_url = f"{ben2_url.rstrip('/')}/status/{job_id}"
        deadline = time.time() + 300
        while time.time() < deadline:
            s = requests.get(status_url, timeout=(3, 10))
            sj = s.json()
            if sj.get("status") == "done":
                break
            if sj.get("status") == "error":
                return {"status": "error", "error": f"ben2 error: {sj.get('message')}"}
            time.sleep(2)
        else:
            return {"status": "error", "error": "ben2 timeout"}

    # --- 2. Проверяем что файл появился ---
    for _ in range(6):
        try:
            s3.head_object(Bucket=bucket, Key=out_key)
            break
        except ClientError:
            time.sleep(1)
    else:
        return {"status": "error", "error": "processed file not found in s3"}

    # --- 3. Presigned URL ---
    presigned_url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": bucket, "Key": out_key},
        ExpiresIn=3600,
    )

    # --- 4. Prompt ---
    import pathlib
    p = pathlib.Path(settings.BASE_DIR) / "prompts" / "car_identification.txt"
    prompt = p.read_text(encoding="utf-8") if p.exists() else getattr(settings, "OPENAI_PROMPT", "")
    if not prompt:
        return {"status": "error", "error": "no prompt"}

    # --- 5. OpenAI ---
    headers = {"Authorization": f"Bearer {settings.OPENAI_API_KEY}", "Content-Type": "application/json"}
    body = {
        "model": getattr(settings, "OPENAI_MODEL", "gpt-5-mini"),
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": prompt},
                    {"type": "input_image", "image_url": presigned_url},
                ],
            }
        ],
    }
    o = requests.post("https://api.openai.com/v1/responses", headers=headers, json=body, timeout=(5, 60))
    if o.status_code != 200:
        return {"status": "error", "error": f"openai: {o.status_code}, {o.text}"}
    data = o.json()

    # --- 6. JSON ---
    text_out = ""
    def walk(x):
        nonlocal text_out
        if text_out: return
        if isinstance(x, dict):
            for k, v in x.items():
                if k == "text" and isinstance(v, str) and v.strip():
                    text_out = v
                    return
                walk(v)
        elif isinstance(x, list):
            for i in x:
                walk(i)
    walk(data)
    if not text_out:
        text_out = json.dumps(data)
    try:
        car_info = _extract_json_from_text(text_out)
    except Exception as e:
        return {"status": "error", "error": f"parse fail: {e}", "raw_output": text_out}

    return {"status": "done", "car_info": car_info, "photo_url": presigned_url, "s3_keys": {"input": in_key, "output": out_key}}
