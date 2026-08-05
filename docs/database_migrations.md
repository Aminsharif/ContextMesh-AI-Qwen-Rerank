# Database Migration Workflow

This project is migration-driven. Application startup does not create or mutate schema.

## Prerequisites

- Set `DATABASE_URL` to the target environment.
- Ensure all required app settings are present.

## Common Commands

```bash
# Show current revision
alembic current

# Generate a migration from model changes
alembic revision --autogenerate -m "describe_change"

# Apply pending migrations
alembic upgrade head

# Roll back one revision
alembic downgrade -1
```

## CI/CD Recommendation

Run migrations before integration tests and before app startup:

```bash
alembic upgrade head
```

If this step fails, treat deployment as failed and do not start application pods.
