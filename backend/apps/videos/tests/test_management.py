from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.awards.models import Award, AwardRecord
from apps.competitions.models import Competition, CompetitionYear
from apps.groups.models import Group
from apps.videos.models import Video


class ManagementFlowTests(APITestCase):
    @patch.dict('os.environ', {'MANAGEMENT_KEY': 'local-test-only'})
    @patch('apps.videos.bilibili.requests.get')
    def test_management_login_extract_create_and_query(self, get):
        import requests
        get.side_effect = requests.Timeout('upstream timeout')
        res = self.client.post(reverse('verify-management-key'), {'management_key': 'local-test-only'})
        self.assertEqual(res.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + res.data['token'])
        me = self.client.get('/api/users/me/')
        self.assertEqual(me.status_code, 200)
        self.assertTrue(me.data['is_staff'])
        self.assertFalse(me.data['is_superuser'])
        share = '【演出】https://www.bilibili.com/video/BV1c22wzkEAb/?p=3&share_source=copy'
        lookup = self.client.post('/api/videos/bilibili-metadata/', {'url': share}, format='json')
        self.assertEqual(lookup.status_code, 200, lookup.data)
        new = {key: lookup.data[key] for key in ('bv_number', 'title', 'url')}
        res = self.client.post('/api/videos/', {**new, 'year': 2024, 'event_ids': []}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        detail = self.client.get('/api/videos/' + res.data['id'] + '/')
        self.assertEqual(detail.data['title'], '演出')
        self.assertEqual(detail.data['url'], 'https://www.bilibili.com/video/BV1c22wzkEAb/?p=3')
        self.assertEqual(self.client.post('/api/videos/', new, format='json').status_code, 400)

    def test_role_boundaries(self):
        user = get_user_model().objects.create(username='viewer', email='viewer@example.org')
        self.client.force_authenticate(user)
        for endpoint in ('competitions/events/', 'competitions/competitions/', 'groups/clear_cache/',
                         'tags/', 'awards/', 'awards/records/'):
            with self.subTest(endpoint=endpoint):
                self.assertEqual(self.client.post('/api/' + endpoint, {}, format='json').status_code, 403)
        result = self.client.patch(f'/api/users/{user.pk}/', {
            'role': 'admin', 'is_staff': True, 'is_superuser': True,
        }, format='json')
        self.assertEqual(result.status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.role, 'viewer')
        self.assertFalse(user.is_staff or user.is_superuser)
        user.role = 'editor'
        res = self.client.post('/api/competitions/competitions/', {'name': '新比赛'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get('/api/competitions/competitions/').status_code, 200)
        self.assertIn(self.client.get('/api/groups/managed/').status_code, (401, 403))

    def test_video_lists_and_award_statistics(self):
        group = Group.objects.create(name='社团')
        competition = Competition.objects.create(name='比赛')
        year = CompetitionYear.objects.create(competition=competition, year=2025)
        award = Award.objects.create(name='金奖', competition=competition)
        for n in range(5):
            video = Video.objects.create(
                bv_number=f'BV1c22wzkEA{n}', title=f'节目{n}', group=group, competition=competition,
                year=2025, url=f'https://www.bilibili.com/video/BV1c22wzkEA{n}/',
            )
            AwardRecord.objects.create(award=award, video=video, group=group, competition_year=year)
        with self.assertNumQueries(3):
            response = self.client.get('/api/videos/?page_size=5')
            self.assertEqual(len(response.data['results']), 5)
        base = f'/api/videos/competition/{competition.pk}/'
        stats = self.client.get(base + 'stats/')
        self.assertEqual(stats.status_code, 200, stats.data)
        self.assertEqual(stats.data['award_distribution'], [{'award__name': '金奖', 'count': 5}])
        filtered = self.client.get(base + 'optimized/', {'award': '金奖', 'year': 2025})
        self.assertEqual(filtered.status_code, 200, filtered.data)
        self.assertEqual(filtered.data['count'], 5)
        self.assertEqual(self.client.get('/api/competitions/events/by_month/?year=2025&month=13').status_code, 400)
        self.assertEqual(self.client.get(f'/api/competitions/competitions/{competition.id}/entries/?award=no').status_code, 400)
