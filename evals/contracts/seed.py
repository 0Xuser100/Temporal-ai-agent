"""Write synthetic fixture clauses to PDFs; gold labels never enter the PDFs."""
import json
import os
from pathlib import Path
import boto3
import fitz

cases = json.loads(Path(__file__).with_name("cases.json").read_text())
store = boto3.client("s3", endpoint_url=os.environ["AWS_S3_ENDPOINT_URL"], region_name="us-east-1")
store.create_bucket(Bucket="temporal-dev")
for case in cases:
    with fitz.open() as pdf:
        page = pdf.new_page()
        text = "\n\n".join(case["clauses"])
        remaining = page.insert_textbox(fitz.Rect(40, 50, 550, 760), text, fontsize=12)
        assert remaining >= 0
        store.put_object(Bucket="temporal-dev", Key=f"alpha/eval/{case['id']}.pdf",
                         Body=pdf.tobytes(), ContentType="application/pdf")
