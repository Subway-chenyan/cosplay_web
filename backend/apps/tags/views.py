from apps.users.permissions import DataManagerOrReadOnly
from rest_framework import viewsets
from .models import Tag
from .serializers import TagSerializer


class TagViewSet(viewsets.ModelViewSet):
    """
    标签视图集
    """
    queryset = Tag.objects.filter(is_active=True)
    serializer_class = TagSerializer
    
    permission_classes = [DataManagerOrReadOnly]
