from django.urls import path
from django.views.generic import RedirectView

from .views import RoutePlanView

urlpatterns = [
    path('route/', RoutePlanView.as_view(), name='route-plan'),
    # The map page moved to /map/; keep old links working.
    path('route/map/', RedirectView.as_view(pattern_name='route-map', query_string=True, permanent=True)),
]
