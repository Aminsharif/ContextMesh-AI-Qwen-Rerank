import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

def migrate():
    if not DATABASE_URL:
        print("DATABASE_URL not found in environment")
        return

    print(f"Connecting to {DATABASE_URL}")
    engine = create_engine(DATABASE_URL)
    
    # Use independent connections/transactions for each addition
    print("Adding lexical_score...")
    with engine.connect() as conn:
        try:
            conn.execute(text("ALTER TABLE retrieval_log_hits ADD COLUMN lexical_score FLOAT;"))
            conn.commit()
            print("  Successfully added lexical_score")
        except Exception as e:
            print(f"  Note: {e}")

    print("Adding vector_score...")
    with engine.connect() as conn:
        try:
            conn.execute(text("ALTER TABLE retrieval_log_hits ADD COLUMN vector_score FLOAT;"))
            conn.commit()
            print("  Successfully added vector_score")
        except Exception as e:
            print(f"  Note: {e}")

    print("Adding score_explanation...")
    with engine.connect() as conn:
        try:
            conn.execute(text("ALTER TABLE retrieval_log_hits ADD COLUMN score_explanation TEXT;"))
            conn.commit()
            print("  Successfully added score_explanation")
        except Exception as e:
            print(f"  Note: {e}")

    print("Migration complete.")

if __name__ == "__main__":
    migrate()
