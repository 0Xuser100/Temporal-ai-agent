"""Create real one-page PDF fixtures in an isolated S3-compatible bucket."""
import os
import time

import boto3
import fitz
from botocore.exceptions import EndpointConnectionError

storage = boto3.client("s3", endpoint_url=os.environ["AWS_S3_ENDPOINT_URL"], region_name="us-east-1")
for attempt in range(30):
    try:
        buckets = storage.list_buckets()["Buckets"]
        break
    except EndpointConnectionError:
        if attempt == 29:
            raise
        time.sleep(1)
if not any(item["Name"] == "temporal-dev" for item in buckets):
    storage.create_bucket(Bucket="temporal-dev")
for name, marker in [("one", "CLAUSE491"), ("two", "CLAUSE682")]:
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 100), f"Contract {marker} specifies a payment deadline.")
        storage.put_object(Bucket="temporal-dev", Key=f"alpha/{name}/contract.pdf",
                           Body=doc.tobytes(), ContentType="application/pdf")
