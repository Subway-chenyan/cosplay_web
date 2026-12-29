from rest_framework.permissions import BasePermission, SAFE_METHODS


class DataManager(BasePermission):
    """Allow site-wide changes only for editors and administrators."""
    message = '需要编辑或管理员权限。'

    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.can_manage_data()


class DataManagerOrReadOnly(DataManager):
    def has_permission(self, request, view):
        return request.method in SAFE_METHODS or super().has_permission(request, view)
