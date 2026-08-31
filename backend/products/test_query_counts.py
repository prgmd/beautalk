"""제품을 중첩 직렬화하는 경로의 쿼리 수가 제품 수에 비례하지 않는지 검증한다.

`ProductSerializer.get_like_count`는 annotate된 `like_count`가 없으면
`obj.like_set.count()`로 폴백한다. annotate를 태우지 않은 경로에서는
제품 하나당 COUNT 쿼리가 한 번씩 더 나갔다(N+1).

이 테스트는 **제품 수를 1개에서 여러 개로 늘렸을 때 쿼리 수가 같은지**를 본다.
절대 쿼리 수를 못 박으면 무관한 리팩터링에 깨지므로, 증가하지 않는다는 것만 확인한다.
"""

import uuid

from django.contrib.auth.models import User
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.db import connection
from rest_framework.test import APIClient

from accounts.models import UserInfo
from board.models import Post
from chat.models import Recommendation, RecommendedProduct

from .models import Product, Like


def make_products(n, prefix='P'):
    return [
        Product.objects.create(
            brand='브랜드', name=f'{prefix}-{i}', price=10000 + i,
            oliveyoung_url=f'https://oliveyoung.co.kr/p/{prefix}{i}',
            image_url=f'https://img/{prefix}{i}.jpg', category='스킨케어',
        )
        for i in range(n)
    ]


class NoNPlusOneTest(TestCase):
    """N+1 회귀 방지. 제품 수를 늘려도 쿼리 수가 증가하지 않아야 한다."""

    def setUp(self):
        self.user = User.objects.create(username='kakao_np')
        self.user_info = UserInfo.objects.create(
            user=self.user, email='np@kakao.com', auth_provider='kakao',
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _count(self, url):
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.get(url)
        self.assertEqual(res.status_code, 200, res.data)
        return len(ctx.captured_queries)

    # ── 찜 목록 ──────────────────────────────────────────
    def test_like_list_query_count_is_constant(self):
        """찜 1개일 때와 5개일 때의 쿼리 수가 같아야 한다.

        수정 전에는 제품마다 like_count COUNT가 나가 4회 늘었다.
        """
        products = make_products(5, 'LIKE')

        Like.objects.create(user=self.user_info, product=products[0])
        with_one = self._count('/api/v1/likes/')

        for p in products[1:]:
            Like.objects.create(user=self.user_info, product=p)
        with_five = self._count('/api/v1/likes/')

        self.assertEqual(
            with_one, with_five,
            f'찜 목록에서 제품 수에 비례해 쿼리가 늘어난다 (1개 {with_one}회 → 5개 {with_five}회)',
        )

    # ── 추천 히스토리 ────────────────────────────────────
    def test_recommendation_history_query_count_is_constant(self):
        """추천 배치 1건일 때와 3건일 때의 쿼리 수가 같아야 한다.

        수정 전에는 배치 M건 × 제품 3개 = COUNT 3M회가 추가로 나갔다.
        """
        products = make_products(3, 'REC')

        def add_batch(title):
            batch = Recommendation.objects.create(user=self.user_info, title=title)
            for p in products:
                RecommendedProduct.objects.create(
                    recommendation=batch, product=p, reason='이유',
                )

        add_batch('첫 추천')
        with_one = self._count('/api/v1/recommendations/')

        add_batch('둘째 추천')
        add_batch('셋째 추천')
        with_three = self._count('/api/v1/recommendations/')

        self.assertEqual(
            with_one, with_three,
            f'추천 히스토리에서 배치 수에 비례해 쿼리가 늘어난다 '
            f'(1건 {with_one}회 → 3건 {with_three}회)',
        )

    # ── 게시글 상세 ──────────────────────────────────────
    def test_post_detail_query_count_is_constant(self):
        """게시글에 태그된 제품이 1개일 때와 4개일 때의 쿼리 수가 같아야 한다."""
        products = make_products(4, 'POST')

        post_one = Post.objects.create(
            user=self.user_info, title='제품 1개', content='본문', category='리뷰',
        )
        post_one.products.set(products[:1])
        with_one = self._count(f'/api/v1/posts/{post_one.id}/')

        post_four = Post.objects.create(
            user=self.user_info, title='제품 4개', content='본문', category='리뷰',
        )
        post_four.products.set(products)
        with_four = self._count(f'/api/v1/posts/{post_four.id}/')

        self.assertEqual(
            with_one, with_four,
            f'게시글 상세에서 태그된 제품 수에 비례해 쿼리가 늘어난다 '
            f'(1개 {with_one}회 → 4개 {with_four}회)',
        )
