from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.cache import cache
from requests import Response, Timeout
from rest_framework.test import APITestCase

from apps.competitions.models import Competition, Event
from apps.groups.models import Group
from apps.videos.bilibili import _cache
from apps.videos.models import Video

BV = 'BV1c22wzkEAb'
LINK = f'https://www.bilibili.com/video/{BV}/'
ENDPOINT = '/api/videos/bilibili-metadata/'


def response(status, body='', location=None):
    resp = Response()
    resp.status_code = status
    resp._content = body.encode()
    resp._content_consumed = True
    if location:
        resp.headers['Location'] = location
    return resp


class VideoManagementTests(APITestCase):
    def setUp(self):
        _cache.clear()
        self.addCleanup(_cache.clear)
        self.user = get_user_model().objects.create(username='uploader', role='admin')
        self.client.force_authenticate(self.user)
        http = patch('apps.videos.bilibili.requests.get')
        self.get = http.start()
        self.addCleanup(http.stop)
        self.get.side_effect = AssertionError('Unexpected network request')
        self.video = {'title': '演出', 'bv_number': BV, 'url': LINK, 'year': 2025}

    def lookup(self, url):
        return self.client.post(ENDPOINT, {'url': url}, format='json')

    def test_api_and_cached_lookup_keep_part_and_shanghai_year(self):
        self.get.side_effect = [response(200, '{"code":0,"data":{"title":"舞台","desc":"简介",'
                                       '"pic":"//i0.hdslb.com/a.jpg","pubdate":1735660800}}')]
        res = self.lookup(f'【舞台】 https://m.bilibili.com/video/bv{BV[2:]}/?share_source=copy&p=3')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['source'], 'api')
        self.assertEqual(res.data['url'], LINK + '?p=3')
        self.assertEqual(res.data['thumbnail'], 'https://i0.hdslb.com/a.jpg')
        self.assertEqual(res.data['year'], 2025)
        video = Video.objects.create(**self.video)
        cached = self.lookup(BV)
        self.assertEqual(cached.data['url'], LINK)
        self.assertEqual(cached.data['existing_id'], str(video.id))
        self.get.assert_called_once()

    def test_api_412_falls_back_to_public_page(self):
        self.get.side_effect = [
            response(412),
            response(200, '<meta property="og:title" content="演出 &amp; 花絮_哔哩哔哩_bilibili">'
                     '<meta property="og:image" content="http://i1.hdslb.com/a.jpg">'
                     '<meta name="description" content="简介">'
                     '<meta itemprop="uploadDate" content="2024-01-02">'),
        ]
        res = self.lookup(LINK)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['source'], 'page')
        self.assertEqual(res.data['title'], '演出 & 花絮')
        self.assertEqual(res.data['year'], 2024)
        self.assertEqual(res.data['description'], '简介')
        self.assertEqual(res.data['thumbnail'], 'https://i1.hdslb.com/a.jpg')

    def test_short_link_and_av_resolve_without_following_redirects(self):
        self.get.side_effect = [
            response(302, location='https://www.bilibili.com/video/av123/?p=2'),
            response(200, '{"code":-352}'),
            response(200, '<script>window.__INITIAL_STATE__={"videoData":{"title":"演出",'
                     '"bvid":"' + BV + '","aid":123}};</script>'),
        ]
        res = self.lookup('分享 https://b23.tv/t3St?share_source=copy')
        self.assertEqual(res.data['url'], LINK + '?p=2')
        self.assertEqual(self.get.call_args_list[0].args[0], 'https://b23.tv/t3St')
        self.assertEqual(self.get.call_args_list[1].kwargs['params'], {'aid': '123'})
        for request in self.get.call_args_list:
            self.assertFalse(request.kwargs['allow_redirects'])

    def test_offline_fallback_then_save_and_retry(self):
        self.get.side_effect = [response(412), Timeout('internal host'), response(200, '{"code":0,"data":{"title":"可用"}}')]
        res = self.lookup('【舞台】 ' + LINK + '?share_source=copy')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['source'], 'link')
        self.assertNotIn('internal host', str(res.data))
        self.assertIn('warning', res.data)
        post = {k: res.data[k] for k in ('url', 'title', 'bv_number')}
        saved = self.client.post('/api/videos/', {**post, 'year': 2024}, format='json')
        self.assertEqual(saved.status_code, 201, saved.data)
        self.assertEqual(saved.data['title'], '舞台')
        self.assertEqual(self.lookup(BV).data['title'], '可用')

    def test_invalid_and_non_video_inputs_do_not_make_requests(self):
        for value in (None, {}, 123, 'BV123', 'BV12345678901', 'x'*2049,
                      'https://example.org/video/' + BV, 'https://b23.tv.example.org/abc'):
            self.assertEqual(self.lookup(value).status_code, 400)
        self.get.assert_not_called()
        self.get.side_effect = [response(302, location='https://example.org/video/' + BV)]
        self.assertEqual(self.lookup('https://b23.tv/AbC').status_code, 400)
        self.get.assert_called_once()

    def test_permissions_and_contributor_group(self):
        self.client.force_authenticate(None)
        self.assertIn(self.lookup(BV).status_code, (401, 403))
        self.client.force_authenticate(self.user)
        self.user.role = 'viewer'
        self.assertEqual(self.lookup(BV).status_code, 403)
        self.user.role = 'contributor'
        self.assertEqual(self.lookup(BV).status_code, 403)
        group = Group.objects.create(name='社团')
        self.user.managed_groups.add(group)
        self.get.side_effect = [response(429)]
        self.assertEqual(self.lookup(BV).status_code, 200)
        video = Video.objects.create(group=group, **self.video)
        res = self.client.patch(f'/api/videos/{video.pk}/', {'group': None}, format='json')
        self.assertEqual(res.status_code, 403)

    def test_event_bindings_are_validated_and_saved_with_video(self):
        event = Event.objects.create(competition=Competition.objects.create(name='比赛'), title='决赛')
        bad = {**self.video, 'event_ids': [str(uuid4())]}
        self.assertEqual(self.client.post('/api/videos/', bad, format='json').status_code, 400)
        self.assertFalse(Video.objects.exists())
        saved = self.client.post('/api/videos/', {**self.video, 'event_ids': [str(event.id)]}, format='json')
        self.assertEqual(saved.status_code, 201, saved.data)
        self.assertEqual(saved.data['events'][0]['id'], str(event.pk))
        detail = '/api/videos/' + saved.data['id'] + '/'
        self.client.patch(detail, {'title': '更新'}, format='json')
        self.assertEqual(event.videos.count(), 1)
        cleared = self.client.patch(detail, {'event_ids': []}, format='json')
        self.assertEqual(cleared.data['events'], [])
        self.assertEqual(event.videos.count(), 0)
        mismatch = self.client.patch(detail, {'bv_number': 'BV1x22wzkEAb'}, format='json')
        self.assertEqual(mismatch.status_code, 400)

    def test_group_counts_and_pagination(self):
        first = Group.objects.create(name='社团一')
        second = Group.objects.create(name='社团二')
        video = Video.objects.create(**self.video, group=first)
        video.group = second
        video.save()
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.video_count, second.video_count), (0, 1))
        self.assertEqual(self.client.get('/api/videos/?page_size=12').data['page_size'], 12)
        for params in ('styleTag=no', 'tags=bad'):
            self.assertEqual(self.client.get('/api/videos/?' + params).status_code, 400)

    def test_import_progress(self):
        url = '/api/videos/import-status/task/'
        self.assertEqual(self.client.get(url).status_code, 404)
        cache.set('import_task_task', {'status': 'processing'})
        self.addCleanup(cache.delete, 'import_task_task')
        self.assertEqual(self.client.get(url).data['status'], 'processing')
