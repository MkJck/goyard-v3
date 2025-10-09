from django.contrib import admin
from django.urls import path, include
from core.views import task_status

urlpatterns = [
    path('admin/', admin.site.urls),
    path('cars/', include('cars.urls')),
    path('status/<str:task_id>/', task_status, name='task-status'),
    path('core/', include('core.urls')),
]