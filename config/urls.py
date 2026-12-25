from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

from api.health import healthz

urlpatterns = [
    path('', include('web.urls')),                 # HTML: home form, interactive map
    path('api/v1/', include('api.urls')),          # REST API
    # API documentation (OpenAPI 3)
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='api-docs'),
    path('api/redoc/', SpectacularRedocView.as_view(url_name='schema'), name='api-redoc'),
    path('healthz', healthz, name='healthz'),
    path('admin/', admin.site.urls),
]
