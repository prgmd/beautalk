# Beautalk 인프라 (배포 구조)

> 목적: "코드를 어떻게 인터넷에 올려 누구나 접속하게 했는가"를 서술.
> (코드가 작동하는 방식은 `internal_architecture.md` 별도 참고)

---

## 0. 한눈에

```
                     인터넷 사용자
                         │  https://beautalk.site (443/HTTPS)
                         ▼
┌──────────────────────────────────────────────────────────┐
│            AWS EC2 한 대 (t3.micro · 메모리 1GB)           │
│  ┌──────────────── Docker Compose ──────────────────────┐ │
│  │                                                       │ │
│  │  ① nginx (64MB)                                       │ │
│  │     ├─ "/"              → Vue 정적파일(dist) 직접 서빙 │ │
│  │     └─ "/api","/admin"  → ② backend 프록시            │ │
│  │              │                                        │ │
│  │              ▼                                        │ │
│  │  ② backend (Gunicorn + Django, 450MB)                 │ │
│  │              │  외부 직접 노출 X, nginx만 접근          │ │
│  │              ▼                                        │ │
│  │  ③ db (PostgreSQL 16 + pgvector, 256MB)               │ │
│  └───────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────┘
        ▲                              │
   GitHub Actions(CI/CD)         외부 API(GMS·OAuth·날씨)
   SSH 배포 + dist 빌드 전달
```

핵심: **서버 한 대(EC2)** 안에 **Docker 컨테이너 3개**(nginx·backend·db)를 띄우고, **nginx가 교통정리.**

---

## 1. 컨테이너 3개의 역할

| 컨테이너 | 이미지 | 메모리 | 하는 일 |
|----------|--------|:------:|---------|
| **nginx** | `nginx:alpine` | 64MB | 안내데스크. `/` 는 Vue 정적파일 직접 서빙, `/api`·`/admin`·`/static` 은 backend로 프록시. HTTPS(SSL) 종료 |
| **backend** | `python:3.11-slim` + Gunicorn(worker 2, timeout 120s) | 450MB | Django 두뇌. 포트 8000, **외부 비공개** — nginx를 통해서만 접근 |
| **db** | `pgvector/pgvector:pg16` | 256MB | 데이터 창고 + 벡터 검색(pgvector) |

> Vue는 **별도 컨테이너가 아니다.** GitHub Actions가 빌드한 정적 산출물(`frontend/dist`)을 nginx가 직접 서빙.

---

## 2. 요청이 들어와 처리되는 흐름

```
사용자 → https://beautalk.site
  │
  [nginx:443] SSL 복호화 후 경로로 분기
  │
  ├─ "/" 또는 SPA 경로 → dist/index.html 직접 반환 (백엔드 안 거침)
  │                       이후 화면 전환은 브라우저 JS가 처리
  │
  └─ "/api/v1/..."     → backend:8000 (Gunicorn) 프록시
                          → Django 처리 → ORM → db:5432
                          → JSON 응답
```

- **페이지 요청**과 **API 요청**의 경로가 다르다: 페이지는 nginx가 정적파일로 끝내고, 데이터만 backend로 간다.
- nginx가 `X-Forwarded-Proto` 헤더를 넘겨 Django가 원요청이 HTTPS였음을 인식(secure 쿠키 처리).

---

## 3. Gunicorn — Django와 nginx 사이

```
[nginx] ──> [Gunicorn] ──> [Django 앱]
리버스프록시   WSGI 서버      앱 로직
```

- Django는 Python 앱 로직일 뿐, HTTP를 직접 받지 못한다. **Gunicorn이 WSGI 서버**로 HTTP 요청을 받아 Django에 전달.
- Gunicorn은 worker 프로세스 여러 개로 동시 요청 처리(우리는 worker 2 — 1GB 메모리에 맞춤).
- Django 기본 `runserver`는 단일 스레드라 운영 불가 → Gunicorn 필수.

---

## 4. CI/CD — GitHub Actions

```
develop 브랜치 push
  │
  ① test job: pytest 63개 실행 (실패 시 배포 중단)
  │
  ② build job: frontend npm run build → dist 생성
  │
  ③ deploy job:
     ├─ dist.tar.gz 를 EC2로 전송(scp)
     └─ EC2에 SSH → docker compose up -d --build
```

- **프론트 빌드를 EC2에서 안 하는 이유**: 빌드는 메모리를 크게 쓴다. 1GB 서버에서 빌드하면 멈출 위험 → **Actions에서 빌드해 결과물만 전달.** 서버 메모리는 backend·db가 쓰게 아낌.

---

## 5. HTTPS — Let's Encrypt

- **certbot**으로 무료 인증서 발급·자동 갱신.
- **80 → 443 리다이렉트**: http로 들어와도 자동으로 https로. 80포트는 인증서 갱신용(ACME 챌린지)과 리다이렉트만, 실서비스는 443.
- 이유: 카카오·구글 로그인과 JWT 토큰 같은 민감 정보가 암호화 없이 오가면 가로채질 수 있음.

---

## 6. 1GB 제약에 맞춘 설계 결정

| 결정 | 이유 |
|------|------|
| 단일 EC2 + Docker Compose | 데이터 ~300건·저트래픽 → 분리형(여러 대)·PaaS는 과함. 비용·학습·규모에 최적 |
| 컨테이너별 메모리 한도(64+450+256) | 1GB 안에서 OOM 방지 |
| PostgreSQL 튜닝(`shared_buffers=128MB`, `max_connections=20`) | 작은 메모리에 맞춰 축소 |
| 프론트 빌드는 외부(Actions) | 서버 메모리 절약 |
| migrate/loaddata/backfill 수동 | 자동화하면 사고 위험 → 사람이 확인 후 실행 |

---

## 7. 시크릿 관리

- 모든 비밀값은 `.env`로 주입, **git 커밋 0건**(`git ls-files | grep env` → 공개 가능 API URL 한 줄뿐).
- compose 변수치환용 `./.env` + Django 런타임용 `./backend/.env` 2개 분리.

---

## 예상 질문 & 답변

**Q1. 서버가 한 대인데 죽으면 전체가 멈추는 것 아닌가? 왜 분리/이중화 안 했나?**
> 맞다 — 단일 장애점(SPOF)이다. 의도된 트레이드오프. 데이터 ~300건·저트래픽 규모에서 이중화는 비용·관리 복잡도가 과하다. 발표·평가용 서비스 규모엔 단일 EC2가 합리적. 확장이 필요해지면 db를 RDS로 분리하고 backend를 여러 대로 늘리는 게 다음 단계.

**Q2. Vue도 컨테이너로 띄워야 하지 않나? 왜 nginx가 직접 서빙?**
> Vue는 빌드하면 **정적파일(HTML·JS·CSS)** 일 뿐 실행 프로세스가 아니다. 정적파일은 nginx가 서빙하는 게 표준이고 가장 가볍다. 별도 Node 컨테이너를 띄우면 메모리만 낭비. SSR(서버 렌더)이 필요했다면 달랐겠지만, 우리는 SPA라 불필요.

**Q3. nginx 없이 Gunicorn만으로 서비스하면 안 되나?**
> 가능하지만 권장 안 됨. Gunicorn은 앱 서버라 정적파일 서빙·SSL 종료·다수 동시연결 처리에 약하다. nginx가 앞단에서 정적파일·HTTPS·버퍼링을 처리하고, 동적 요청만 Gunicorn에 넘기는 게 표준 구성. 역할 분리로 각자 잘하는 일만.

**Q4. Gunicorn worker가 2개뿐이면 동시 처리량이 너무 적지 않나?**
> 1GB 메모리 제약 때문. worker 공식(`2×CPU+1`)은 메모리가 충분할 때 얘기. t3.micro에선 worker를 늘리면 OOM 위험. 저트래픽이라 2개로 충분하고, 트래픽이 늘면 서버 스펙업 + worker 증설이 정석.

**Q5. Docker를 왜 썼나? 그냥 서버에 직접 설치하면?**
> "내 컴퓨터에선 되는데 서버에선 안 돼" 문제 제거. 환경(파이썬 버전·라이브러리·pgvector 확장)을 이미지에 고정해 로컬=서버 동일 보장. `docker compose up` 한 줄로 3개 서비스 재현. 학습 가치도 고려.

**Q6. pgvector를 왜 별도 벡터 DB(Pinecone 등) 대신 썼나?**
> 별도 벡터 DB는 인프라 1개 추가 = 비용·관리·네트워크 홉 증가. pgvector는 기존 PostgreSQL에 확장만 얹으면 끝. 관계형 쿼리(WHERE·JOIN)와 벡터 검색을 **한 DB·한 트랜잭션**에서 처리. 카탈로그 ~300건 규모엔 성능도 충분.

**Q7. 배포가 자동인데 DB 마이그레이션도 자동인가?**
> 아니다. 코드 배포(`docker compose up`)는 Actions가 자동화하지만, `migrate`·`loaddata`·`backfill_embeddings`는 **수동**. DB 구조 변경·데이터 적재는 되돌리기 어려워 사람이 확인 후 실행하는 게 안전.

**Q8. HTTPS 인증서는 만료되면 어떻게 되나?**
> Let's Encrypt는 90일 만료지만 certbot이 자동 갱신. 80포트의 ACME 챌린지 통로로 갱신하고, nginx가 갱신된 인증서를 사용.

**Q9. EC2 메모리 1GB면 LLM 추천이 무겁지 않나?**
> LLM 추론은 **우리 서버가 아니라 GMS(외부)**에서 돈다. 우리 backend는 GMS에 HTTP 요청만 보내고 결과를 받는다. 즉 무거운 연산은 외부 위임이라 1GB로도 충분. 벡터 검색도 ~300건이라 가볍다.
