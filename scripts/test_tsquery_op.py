import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

def test_operator():
    if not DATABASE_URL:
        print("DATABASE_URL not found")
        return

    engine = create_engine(DATABASE_URL)
    
    # Test |
    print("Testing | operator...")
    with engine.connect() as conn:
        try:
            res = conn.execute(text("SELECT websearch_to_tsquery('simple', 'phone') | plainto_tsquery('simple', 'number')")).scalar()
            print(f"Result with |: {res}")
        except Exception as e:
            print(f"Error with |: {e}")

    # Test ||
    print("\nTesting || operator...")
    with engine.connect() as conn:
        try:
            res = conn.execute(text("SELECT websearch_to_tsquery('simple', 'phone') || plainto_tsquery('simple', 'number')")).scalar()
            print(f"Result with ||: {res}")
        except Exception as e:
            print(f"Error with ||: {e}")

if __name__ == "__main__":
    test_operator()
