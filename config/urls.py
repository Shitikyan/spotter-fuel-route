from django.contrib import admin
from django.urls import include, path

from planner.views import HomeView

urlpatterns = [
    path('', HomeView.as_view(), name='home'),
    path('admin/', admin.site.urls),
    path('api/v1/', include('planner.urls')),
]
