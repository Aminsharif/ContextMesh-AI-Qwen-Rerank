from sqlalchemy import create_engine, text

from app.core.config import get_settings


def main() -> None:
    settings = get_settings()
    connection_string = settings.PGVECTOR_CONNECTION_STRING
    collection_name = settings.PGVECTOR_COLLECTION_NAME
    if not connection_string:
        raise ValueError("PGVECTOR_CONNECTION_STRING is not set")
    if not collection_name:
        raise ValueError("PGVECTOR_COLLECTION_NAME is not set")

    engine = create_engine(connection_string)
    try:
        with engine.begin() as connection:
            result = connection.execute(
                text(
                    """
                    DELETE FROM langchain_pg_embedding AS e
                    USING langchain_pg_collection AS c
                    WHERE e.collection_id = c.uuid
                      AND c.name = :collection_name
                    """
                ),
                {"collection_name": collection_name},
            )
            deleted_rows = int(result.rowcount or 0)
    finally:
        engine.dispose()
    print(f"Deleted {deleted_rows} pgvector chunks from collection '{collection_name}'.")


if __name__ == "__main__":
    main()
