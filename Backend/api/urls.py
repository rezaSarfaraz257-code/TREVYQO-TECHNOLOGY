from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from .views import (
    CategoryViewSet,
    EmailTokenObtainPairView,
    HealthView,
    LivenessView,
    ListingViewSet,
    MeView,
    RegisterView,
    SellerProfileView,
)

router = DefaultRouter()
router.register("categories", CategoryViewSet, basename="category")
router.register("listings", ListingViewSet, basename="listing")

urlpatterns = [
    path("health/live/", LivenessView.as_view(), name="api-liveness"),
    path("health/", HealthView.as_view(), name="api-health"),
    path("auth/register/", RegisterView.as_view(), name="auth-register"),
    path("auth/token/", EmailTokenObtainPairView.as_view(), name="token-obtain-pair"),
    path("auth/token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    path("auth/me/", MeView.as_view(), name="auth-me"),
    path("seller/profile/", SellerProfileView.as_view(), name="seller-profile"),
    path("", include(router.urls)),
]
