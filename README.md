# KnowledgeAI FastAPI Starter

Production-ready FastAPI project with JWT authentication, role-based access control, logging, and clean architecture.

## Features
- JWT access tokens (30 min) and refresh tokens (7 days)
- Email verification and password reset flows
- Role-based access control (admin, user)
- SQLAlchemy ORM with Alembic migrations
- Request/response logging with file rotation
- Consistent API response structure
- Docker support

## Project Structure
```
app/
  api/v1/
    auth.py
    user.py
  core/
  middleware/
  models/
  repositories/
  schemas/
  services/
  utils/
  main.py
tests/
alembic/
```

## Setup
1. Copy environment file
```
cp .env.example .env
```
2. Install dependencies
```
pip install -r requirements.txt
```
3. Run the app
```
python -m uvicorn app.main:app --reload
```

### Windows Note (RQ)
`rq` 2.x imports a `fork` scheduler context that is unavailable on Windows. This project pins:
- `rq==1.16.2` on Windows
- `rq==2.7.0` on non-Windows

If dependencies are already installed, refresh them:

```bash
pip install -r requirements.txt
```

## Migrations
Use migration-driven schema management only. App startup does not create tables.

```bash
# create a migration from model changes
alembic revision --autogenerate -m "describe_change"

# apply all pending migrations
alembic upgrade head

# show current DB revision
alembic current
```

### CI Migration Check
Run this in CI before tests:

```bash
alembic upgrade head
```

## Docker
```
docker-compose up --build
```

## API Endpoints
Auth
- POST /api/v1/auth/register
- POST /api/v1/auth/login
- POST /api/v1/auth/refresh
- POST /api/v1/auth/logout
- GET /api/v1/auth/verify-email/{token}
- POST /api/v1/auth/password-reset
- POST /api/v1/auth/password-reset/confirm

User
- GET /api/v1/user/me
- PUT /api/v1/user/me
- GET /api/v1/user/{user_id}
- GET /api/v1/user

Ingest
- POST /api/v1/ingest/files
- POST /api/v1/ingest/website

## Ingest Environment
- WEAVIATE_URL
- WEAVIATE_API_KEY
- RECORD_MANAGER_DB_URL
- FORCE_UPDATE
- HF_TOKEN
