from django.urls import path

from .views import HomeView, RouteMapView

urlpatterns = [
    path('', HomeView.as_view(), name='home'),
    path('map/', RouteMapView.as_view(), name='route-map'),
]
