from django.db import models
from django.contrib.auth import get_user_model
from django.db.models.signals import pre_save, post_save, post_delete
from django.dispatch import receiver
import uuid

User = get_user_model()


class Video(models.Model):
    """
    视频模型
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bv_number = models.CharField(max_length=20, unique=True, verbose_name='BV号')
    title = models.CharField(max_length=255, verbose_name='标题')
    description = models.TextField(blank=True, verbose_name='描述')
    url = models.URLField(verbose_name='视频链接')
    thumbnail = models.URLField(blank=True, verbose_name='缩略图')
    
    # 基础属性
    year = models.IntegerField(blank=True, null=True, verbose_name='年份')

    # 关联信息
    uploaded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, 
                                   related_name='uploaded_videos', verbose_name='上传者')
    group = models.ForeignKey('groups.Group', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='videos', verbose_name='所属社团')
    tags = models.ManyToManyField('tags.Tag', through='tags.VideoTag', 
                                 related_name='videos', verbose_name='标签')
    competition = models.ForeignKey('competitions.Competition', on_delete=models.SET_NULL, 
                                   null=True, blank=True, related_name='videos', verbose_name='所属比赛')

    # 时间戳
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='创建时间')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='更新时间')

    class Meta:
        verbose_name = '视频'
        verbose_name_plural = '视频'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['bv_number']),
            models.Index(fields=['group']),
            models.Index(fields=['competition']),
            models.Index(fields=['year']),
            models.Index(fields=['group', 'year']),  # 社团+年份查询
            models.Index(fields=['competition', 'year']),  # 比赛+年份查询
        ]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return self.url


def update_group_video_count(group_id):
    if group_id:
        from apps.groups.models import Group
        Group.objects.filter(pk=group_id).update(
            video_count=Video.objects.filter(group_id=group_id).count()
        )


@receiver(pre_save, sender=Video)
def remember_video_group(sender, instance, raw=False, update_fields=None, **kwargs):
    # After saving, querying the row again only returns the new group.
    if raw or instance._state.adding:
        return
    if update_fields is None or {'group', 'group_id'}.intersection(update_fields):
        instance._previous_group_id = sender.objects.filter(pk=instance.pk).values_list(
            'group_id', flat=True
        ).first()


@receiver(post_save, sender=Video)
def video_saved(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    previous = instance.__dict__.pop('_previous_group_id', instance.group_id)
    if not created and previous != instance.group_id:
        update_group_video_count(previous)
    if created or previous != instance.group_id:
        update_group_video_count(instance.group_id)


@receiver(post_delete, sender=Video)
def video_deleted(sender, instance, **kwargs):
    """视频删除时的信号处理"""
    from apps.tags.models import Tag
    
    # 减少相关标签的使用次数
    # 处理地区标签
    if instance.group and instance.group.location:
        try:
            location_tag = Tag.objects.get(name=instance.group.location, category='地区')
            location_tag.usage_count = max(0, location_tag.usage_count - 1)
            location_tag.save(update_fields=['usage_count'])
        except Tag.DoesNotExist:
            pass
    
    # 处理年份标签
    if instance.year:
        try:
            year_tag = Tag.objects.get(name=str(instance.year), category='年份')
            year_tag.usage_count = max(0, year_tag.usage_count - 1)
            year_tag.save(update_fields=['usage_count'])
        except Tag.DoesNotExist:
            pass
    
    # 更新社团的视频数量
    update_group_video_count(instance.group_id)