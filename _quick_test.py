import io, time, requests

BASE = "http://localhost:8000"

r = requests.post(f"{BASE}/api/v1/auth/login", json={"email":"admin@example.com","password":"Admin@12345"})
token = r.json()["data"]["tokens"]["access_token"]
headers = {"Authorization": f"Bearer {token}"}

content = b"Test document for UI ingestion verification. Should be auto-processed."
r = requests.post(f"{BASE}/api/v1/ingest/documents", files={"file": ("test.txt", io.BytesIO(content), "text/plain")}, headers=headers)
print("Upload:", r.status_code, "status:", r.json()["data"]["status"])
doc_id = r.json()["data"]["document_id"]

for i in range(15):
    time.sleep(1)
    r = requests.get(f"{BASE}/api/v1/ingest/documents", headers=headers)
    docs = [d for d in r.json()["data"]["items"] if d["id"] == doc_id]
    if docs and docs[0]["status"] in ("completed", "failed"):
        d = docs[0]
        print(f"Done after {i+1}s: status={d['status']}, chunks={d.get('chunk_count',0)}, error={d.get('error_message','')}")
        break
    if i % 5 == 4:
        print(f"... waiting ({i+1}s)")
