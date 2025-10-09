from django.urls import path
from .views import check_s3_connection

urlpatterns = [
    path('check/', check_s3_connection, name='check-s3'),
]
