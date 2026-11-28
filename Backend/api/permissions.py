from rest_framework.permissions import SAFE_METHODS, BasePermission


class IsListingOwnerOrReadOnly(BasePermission):
    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS and obj.status == obj.Status.PUBLISHED:
            return True
        return bool(
            request.user
            and request.user.is_authenticated
            and obj.seller.user_id == request.user.id
        )
