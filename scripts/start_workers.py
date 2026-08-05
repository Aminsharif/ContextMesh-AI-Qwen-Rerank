import os
import sys
from pathlib import Path
import multiprocessing
import logging
from redis import Redis
from rq import SimpleWorker, Queue, Connection

# Add the project root to sys.path to resolve the 'app' module
project_root = str(Path(__file__).parent.parent.absolute())
if project_root not in sys.path:
    sys.path.append(project_root)

from app.core.config import get_settings

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("worker_orchestrator")

import rq.timeouts

class WindowsDeathPenalty:
    def __init__(self, timeout, exception, **kwargs):
        pass
    def __enter__(self):
        pass
    def __exit__(self, type, value, traceback):
        pass

# Globally monkeypatch RQ's death penalty to bypass Unix-only signal logic on Windows
if os.name == 'nt':
    rq.timeouts.UnixSignalDeathPenalty = WindowsDeathPenalty
    logger.info("Windows detected: Applied SIGALRM bypass patch to RQ.")

import uuid

def start_worker(redis_uri: str, queues: list[str], worker_id: int):
    """Function to boot a single RQ worker targeting the ingestion queues."""
    worker_name = f"worker-{worker_id}-{str(uuid.uuid4())[:8]}"
    logger.info(f"Starting {worker_name} listening to queues: {queues}")
    redis_conn = Redis.from_url(redis_uri)
    
    with Connection(redis_conn):
        worker = SimpleWorker(list(map(Queue, queues)), name=worker_name)
        
        # Windows doesn't support SIGALRM, which crashes RQ's default timeout handler
        if os.name == 'nt':
            worker.death_penalty_class = WindowsDeathPenalty
            
        # Run worker, blocking the process
        worker.work(with_scheduler=True)

def main():
    settings = get_settings()
    if not settings.REDIS_URI:
        logger.error("REDIS_URI is not set in environment or configuration. Cannot start queues.")
        sys.exit(1)
        
    # We prioritize realtime UI uploads over batch jobs mathematically.
    target_queues = [
        str(getattr(settings, "INDEXING_QUEUE_DOCUMENT_REALTIME", "indexing:document:realtime")),
        str(getattr(settings, "INDEXING_QUEUE_DOCUMENT_BATCH", "indexing:document:batch")),
        str(getattr(settings, "INDEXING_QUEUE_URL", "indexing:url")),
    ]
    
    # Scale workers appropriately to machine limit, keeping 1 logical processor free for DB/API.
    # Minimum of 2 workers to ensure both real-time streams and bulk ops can theoretically overlap.
    cpu_cores = multiprocessing.cpu_count()
    num_workers = max(2, cpu_cores - 1)
    
    logger.info(f"=== Starting Enterprise Ingestion Cluster ===")
    logger.info(f"Targeting {num_workers} parallel workers on Redis.")
    
    processes = []
    try:
        for i in range(num_workers):
            p = multiprocessing.Process(
                target=start_worker, 
                args=(settings.REDIS_URI, target_queues, i + 1),
                daemon=False
            )
            processes.append(p)
            p.start()
            
        # The orchestrator hangs waiting for workers to return (which they don't, unless stopped)
        for p in processes:
            p.join()
            
    except KeyboardInterrupt:
        logger.info("Graceful shutdown received. Terminating ingestion cluster.")
        for p in processes:
            p.terminate()
            p.join()

if __name__ == "__main__":
    main()
