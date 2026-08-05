import sys
from app.core.database import SessionLocal
from sqlalchemy import text

db = SessionLocal()
try:
    res = db.execute(text("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'langchain_pg_embedding'"))
    print('Indexes on langchain_pg_embedding:')
    for row in res:
        print(f'- {row[0]}: {row[1]}')
except Exception as e:
    print(e)
finally:
    db.close()
