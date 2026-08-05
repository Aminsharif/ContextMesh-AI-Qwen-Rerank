import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

def check_ops():
    if not DATABASE_URL:
        print("DATABASE_URL not found")
        return

    engine = create_engine(DATABASE_URL)
    
    with engine.connect() as conn:
        print("Checking operators for tsquery...")
        sql = text("""
            SELECT oprname, oprleft::regtype, oprright::regtype, oprresult::regtype
            FROM pg_operator
            WHERE oprleft = 'tsquery'::regtype OR oprright = 'tsquery'::regtype
        """)
        results = conn.execute(sql).all()
        for r in results:
            print(f"Op: {r.oprname}, Left: {r.oprleft}, Right: {r.oprright}, Result: {r.oprresult}")

if __name__ == "__main__":
    check_ops()
