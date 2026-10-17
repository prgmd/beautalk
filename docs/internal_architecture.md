# Beautalk 내부 아키텍처 (코드가 작동하는 방식)

> 목적: "요청이 어디서 출발해 어디로 흘러 어떻게 응답이 되는가"를 레이어별로 서술.
> 이 문서를 근거로 아키텍처 다이어그램을 생성할 수 있게 데이터 흐름 중심으로 작성.
> (배포·인프라 구조는 `infrastructure.md` 별도 참고)

---

## 0. 한눈에 — 3계층

```
[브라우저: Vue 3 SPA]  ──REST(JSON)──>  [Django REST Framework]  ──ORM──>  [PostgreSQL + pgvector]
        프레젠테이션 계층                    애플리케이션 계층                     데이터 계층
```

- **프론트(Vue)**: 화면을 그리고, 사용자의 행동을 API 요청으로 바꾼다. **DB에 직접 접근하지 않는다.**
- **백엔드(Django)**: 요청을 받아 비즈니스 로직·검증을 수행하고, ORM으로 DB를 다룬다. **HTML을 그리지 않는다(JSON만 반환).**
- **DB(PostgreSQL)**: 데이터를 저장. pgvector 확장으로 벡터(임베딩) 검색까지 담당.

핵심: **프론트와 백엔드는 완전히 분리(decoupled)** 되어 있고, 둘 사이의 유일한 통로는 `REST API(HTTP + JSON)`다.

---

## 1. 프론트엔드 — Vue 3 SPA

### 1-1. SPA가 뭐고 왜 이렇게 도나

**SPA(Single Page Application)**: 페이지를 이동할 때마다 서버에서 새 HTML을 받아오지 않는다.
최초 1회 `index.html` + JS 번들을 받은 뒤, **이후 화면 전환은 브라우저 안에서 JS가 처리**하고,
데이터가 필요할 때만 API를 호출한다.

```
첫 접속:   브라우저 → (nginx) → index.html + JS 번들 1회 다운로드
화면 전환: 브라우저 안에서 JS가 처리 (서버 왕복 없음)
데이터 필요 시: JS가 /api/v1/... 호출 → JSON만 받아 화면 갱신
```

→ 전통적 MPA(서버가 매번 HTML 렌더)와의 차이: **화면 그리기는 브라우저, 데이터는 API.**

### 1-2. 프론트 내부 4개 역할

| 역할 | 폴더 | 하는 일 | 비유 |
|------|------|---------|------|
| **Views** | `src/views/` (16종) | 실제 화면 컴포넌트. 사용자가 보는 페이지 | 매장의 진열대 |
| **Router** | `src/router/index.js` | URL ↔ View 매핑 + **로그인 가드**(미인증 시 /login으로) | 안내 표지판·검표원 |
| **Stores (Pinia)** | `src/stores/` (15개) | 전역 상태 관리. 인증·찜·채팅·프로필 등을 화면 간 공유 | 공용 메모판 |
| **Services** | `src/services/api.js` | 모든 API 호출 단일 창구. **JWT 자동 첨부·토큰 자동 갱신** | 외부와 통신하는 우체국 |

### 1-3. 요청 한 번의 프론트 내부 흐름

예) 사용자가 "찜하기" 버튼 클릭:

```
[View] 버튼 클릭
   ↓ 액션 호출
[Store] likes.toggle(productId)  — 낙관적 UI 갱신(즉시 하트 표시)
   ↓ API 요청 위임
[Services/api.js] POST /api/v1/likes/
   ├─ Authorization: Bearer <access token> 자동 첨부
   ├─ 401 받으면 → refresh로 새 토큰 받아 자동 재요청
   └─ 429 받으면 → 페이월(프리미엄 안내) 노출
   ↓
[백엔드로 HTTP 전송]
```

**Services 계층의 3대 자동 처리**(`api.js`):
1. **토큰 자동 첨부** — 매 요청에 `Authorization: Bearer` 헤더 부착
2. **토큰 자동 갱신** — access(30분) 만료로 401이 오면, refresh 쿠키로 새 access를 받아 **방금 요청을 자동 재시도**. 동시에 여러 요청이 401을 맞아도 refresh는 **한 번만**(공유 Promise)
3. **횟수 초과 처리** — 429(throttle 초과)면 페이월 모달

---

## 2. 백엔드 — Django REST Framework (MVT의 변형: DRF 패턴)

### 2-1. 전통 Django MVT vs 우리 구조

전통적 Django는 **MVT(Model–View–Template)** 로 서버가 HTML(Template)을 렌더한다.
하지만 우리는 **프론트가 Vue로 분리**돼 있어 **Template을 쓰지 않는다.**
대신 DRF에서 Template 자리를 **Serializer**가 대체한다.

```
전통 MVT:   Model ── View ── Template(HTML)         → 서버가 HTML 그림
우리(DRF):  Model ── View ── Serializer(JSON)       → 서버는 JSON만 반환, HTML은 Vue가 그림
                              ↑
                    URLconf가 요청을 View로 라우팅
```

| MVT 요소 | 우리 구조에서 | 역할 |
|----------|---------------|------|
| **URLconf** | `config/urls.py` → 각 앱 `urls.py` | 요청 경로 → View 라우팅 |
| **View** | 각 앱 `views.py` (DRF APIView/generics) | 요청 처리·비즈니스 로직 |
| **Model** | 각 앱 `models.py` | DB 테이블 정의(ORM) |
| **Template → Serializer** | 각 앱 `serializers.py` | 모델 ↔ JSON 변환·검증 |

### 2-2. 앱(도메인) 4개로 분리

`config/urls.py`가 `/api/v1/` 아래로 4개 앱을 묶는다:

```python
path('api/v1/', include('accounts.urls')),   # 인증·프로필
path('api/v1/', include('products.urls')),   # 제품·찜
path('api/v1/', include('chat.urls')),       # 챗봇·추천(★)
path('api/v1/', include('board.urls')),      # 커뮤니티
```

| 앱 | 책임 | 대표 모델 | 대표 엔드포인트 |
|----|------|-----------|------------------|
| **accounts** | OAuth 로그인·JWT 발급/갱신·피부 프로필 | UserInfo, SkinProfile | `/auth/kakao`, `/auth/token/refresh`, `/profile/` |
| **products** | 제품 조회·찜·제품별 커뮤니티 역참조 | Product, Like | `/products/`, `/likes/` |
| **chat** | 대화·추천 파이프라인(★ 하이라이트) | Recommendation, RecommendedProduct | `/chat/`, `/recommend/`, `/weather/` |
| **board** | 커뮤니티 글·댓글·좋아요·제품 태그 | Post, Comment, PostLike | `/posts/`, `/posts/<id>/comments/` |

### 2-3. 백엔드 요청 한 번의 흐름 (계층 통과)

예) `POST /api/v1/likes/` (찜 추가):

```
[HTTP 요청 도착]
   ↓
① URLconf (config/urls.py → products/urls.py)
   "/likes/ 는 LikeListCreateView로"
   ↓
② Middleware / 인증
   JWTAuthentication이 Bearer 토큰 검증 → request.user 확정
   permission(IsAuthenticated)·throttle(Rate limit) 통과 검사
   ↓
③ View (products/views.py · LikeListCreateView.post)
   비즈니스 로직: get_or_create로 멱등 처리(중복 찜 방지)
   ↓
④ Model / ORM (products/models.py · Like)
   Django ORM → SQL 변환 → DB INSERT
   ↓
⑤ Serializer (products/serializers.py · LikeSerializer)
   저장된 객체 → JSON 직렬화
   ↓
[JSON 응답 반환] → 프론트로
```

**핵심 포인트**: 모든 DB 접근은 **ORM**으로만 한다(직접 SQL 0건) → SQL 인젝션 표면 없음.

---

## 3. 데이터 계층 — PostgreSQL + pgvector

| 데이터 종류 | 저장 방식 | 비고 |
|-------------|-----------|------|
| 회원·제품·게시글 | 관계형 테이블 | 일반 RDBMS |
| 제품 임베딩 | `vector(1536)` 컬럼 (pgvector) | 추천 RAG용 벡터 검색 |

**pgvector의 의미**: 별도 벡터 DB(Pinecone 등) 없이 **PostgreSQL 하나로** 관계형 쿼리(WHERE·JOIN)와
벡터 유사도 검색(코사인 거리)을 **함께** 처리. 추천 파이프라인의 "SQL 필터 + 벡터 정렬" 하이브리드가
한 DB 안에서 가능한 이유.

```sql
-- 코사인 거리순 정렬(pgvector <=> 연산자) — DB가 직접 계산
ORDER BY embedding <=> '<쿼리 벡터>' LIMIT 15
```

---

## 4. 외부 서비스 연동 (백엔드 → 외부)

백엔드가 HTTP로 호출하는 외부 API. **프론트는 외부 API를 직접 부르지 않는다**(키 노출 방지 — 전부 백엔드 경유).

| 외부 | 용도 | 호출하는 앱 |
|------|------|-------------|
| **GMS** (SSAFY, OpenAI 호환 프록시) | LLM(gpt-4o) 대화·추천 + 임베딩(text-embedding-3-small) | chat |
| **카카오 / 구글 OAuth** | 소셜 로그인 본인 확인 | accounts |
| **OpenWeatherMap** | 서울 현재 날씨(대화 맥락·대시보드) | chat |

---

## 5. 전체 요청 흐름 — 종단간(End-to-End) 2가지 예시

### 예시 A) 일반 데이터 요청 — "커뮤니티 글 목록"

```
[브라우저]
  Vue View(CommunityView) 마운트
    → Store(community).fetchPosts()
      → Services(api.js) GET /api/v1/posts/  (+ JWT 자동 첨부)
        ↓ HTTP
[Django]
  URLconf → board/urls.py → PostListCreateView
    → JWTAuthentication(토큰 검증) → IsAuthenticated
    → View(get_queryset): select_related·prefetch로 N+1 방지
    → Model/ORM → PostgreSQL SELECT
    → PostListSerializer → JSON
        ↓ JSON
[브라우저]
  Store에 저장 → View가 반응형으로 목록 렌더
```

### 예시 B) AI 추천 — "대화 기반 제품 추천" (★ 하이라이트)

```
[브라우저]
  ChatView → Store(chat) → api.js POST /api/v1/recommend/  (history 전송)
        ↓
[Django · chat/views.py · RecommendView]
  ① 대화에서 제약 추출(규칙: 가격·제형·카테고리)
  ② SQL 하드 필터 (조건 위반 제품 원천 제외)
  ③ 후보 부족 시 단계적 완화 + 사용자 고지
  ④ 대화 임베딩 → pgvector 코사인 정렬 top-15   ← GMS 임베딩 호출 + DB 벡터 검색
  ⑤ 후보 15개를 프롬프트에 → LLM이 id 3개 선택   ← GMS LLM 호출
  ⑥ LLM 반환 id를 DB 재검증(환각 차단)
  ⑦ Recommendation(배치) + RecommendedProduct 저장
        ↓ JSON(추천 3개 + 이유 + 완화 메타)
[브라우저] 추천 카드 렌더
```

> ④⑤에서만 외부(GMS)를 부르고, 나머지는 전부 우리 DB·로직. 상세는 추천 파이프라인 파트에서 별도 설명.

---

## 6. 다이어그램 생성용 요약(이 문서로 그림 뽑을 때 핵심)

- **3계층 수직 구조**: Vue(브라우저) → Django REST → PostgreSQL+pgvector
- **계층 간 통로**: 프론트↔백엔드 = REST API(JSON), 백엔드↔DB = ORM
- **프론트 4블록**: Views / Router / Stores(Pinia) / Services(axios·JWT)
- **백엔드 = DRF 변형 MVT**: URLconf → View → (Model/ORM ↔ DB) → Serializer(JSON). Template은 없음(Vue가 대체)
- **백엔드 4앱**: accounts / products / chat(★추천) / board
- **외부 서비스는 백엔드만 호출**: GMS(LLM·임베딩) / 카카오·구글 OAuth / OpenWeatherMap
- **강조선 1**: Services의 JWT 자동 갱신(401 → refresh → 재요청)
- **강조선 2**: chat 앱의 추천 파이프라인(SQL 필터 + pgvector + LLM)

---

## 예상 질문 & 답변

**Q1. 왜 프론트(Vue)와 백엔드(Django)를 분리했나? 그냥 Django 템플릿으로 HTML 그리면 안 되나?**
> 분리(decoupled) 구조의 이점: ① 프론트·백엔드 독립 개발·배포 ② 같은 API를 웹·앱 등 여러 클라이언트가 재사용 가능 ③ 화면 전환이 빠른 SPA UX. Django 템플릿(MVT의 T)으로 그리면 매 화면마다 서버 왕복이 필요해 SPA의 즉각적 전환을 못 준다. 대신 서버는 JSON만 반환하고 화면은 Vue가 그린다.

**Q2. MVT라면서 Template이 없으면 그게 MVT인가?**
> 정확히는 **DRF 패턴**이다. 전통 MVT의 Template(HTML 렌더) 자리를 **Serializer(JSON 직렬화)**가 대체한다. Model·View는 그대로 쓰되, 출력이 HTML이 아니라 JSON일 뿐. "API 서버로서의 Django"는 이 형태가 표준.

**Q3. Pinia(Store)는 왜 필요한가? 컴포넌트끼리 props로 넘기면 안 되나?**
> 인증 상태·찜 목록·프로필 같은 데이터는 **여러 화면이 공유**한다. props로 넘기면 부모-자식 사슬을 타고 깊게 전달(prop drilling)해야 해 복잡. Store는 전역 단일 출처(single source of truth)라 어느 컴포넌트에서나 바로 읽고 쓴다. 예: 로그인하면 auth store만 갱신하면 사이드바·대시보드가 동시에 반영.

**Q4. Services(api.js)를 따로 둔 이유? 각 컴포넌트에서 fetch 하면 안 되나?**
> 모든 API 호출에 공통으로 필요한 처리(JWT 첨부, 401 시 토큰 갱신·재요청, 429 페이월)를 **한 곳에 모으기** 위함. 컴포넌트마다 fetch를 쓰면 이 로직이 흩어져 중복·누락이 생긴다. 단일 창구라 토큰 정책이 바뀌어도 한 파일만 고치면 됨.

**Q5. 토큰 자동 갱신에서 "동시 요청이 401을 맞아도 refresh는 한 번"이 왜 중요한가?**
> 페이지 진입 시 여러 API가 동시에 나가는데, access가 막 만료됐다면 전부 401을 맞는다. 각자 refresh를 호출하면 **refresh가 N번 중복** → 토큰 회전(rotation) 정책과 충돌해 일부가 무효 토큰을 받고 잘못 로그아웃될 수 있다. 그래서 첫 refresh의 Promise를 공유해 **딱 한 번만** 갱신하고 모두가 그 결과를 기다린다.

**Q6. 왜 도메인(앱)을 accounts/products/chat/board로 나눴나?**
> 책임 분리(separation of concerns). 각 앱이 자기 도메인의 model·view·serializer·url을 독립적으로 가져, 한 도메인 변경이 다른 도메인에 영향을 덜 준다. 인증 로직은 accounts, 추천 로직은 chat에만 있어 코드 위치가 예측 가능하고 테스트도 도메인별로 격리된다.

**Q7. 프론트가 GMS·카카오 같은 외부 API를 직접 부르면 더 빠르지 않나?**
> 안 된다. ① 외부 API 키가 프론트(브라우저)에 노출되면 누구나 훔쳐 쓸 수 있다 → 비용 폭탄·악용. ② 백엔드를 경유해야 인증·검증·rate limit·캐싱을 걸 수 있다. 그래서 모든 외부 호출은 백엔드가 키를 쥐고 대리 수행한다.

**Q8. 모든 DB 접근을 ORM으로만 한다는데, 성능이 느리지 않나?**
> ORM이 생SQL보다 약간의 오버헤드는 있지만, `select_related`·`prefetch_related`로 N+1 쿼리를 잡고 `annotate`로 집계를 DB에 위임하면 충분히 빠르다. 얻는 것이 더 크다 — SQL 인젝션 표면 0, 코드 가독성, DB 종류 독립성. 정말 무거운 벡터 검색만 pgvector 연산자로 DB에 직접 위임(CosineDistance)한다.

**Q9. SPA라 SEO(검색 노출)에 불리하지 않나?**
> 맞다 — 초기 HTML이 비어 있어 크롤러가 내용을 못 읽는 SPA의 한계가 있다. 단 Beautalk는 로그인 기반 개인화 서비스(추천·찜·프로필)라 검색 노출 우선순위가 낮다. 공개 콘텐츠(커뮤니티) SEO가 중요해지면 SSR(Nuxt) 또는 프리렌더링이 다음 단계.
