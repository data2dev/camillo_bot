import json
import logging
import re
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

LOG = logging.getLogger(__name__)
MAPPING = "https://api.openfigi.com/v3/mapping"


def cusip_symbols(values):
    """Map public CUSIPs to US symbols without using a provider credential."""
    codes = sorted({code for code in values if re.fullmatch(r"[0-9A-Z*@#]{9}", code)})
    output = {}
    for offset in range(0, len(codes), 10):
        batch = codes[offset:offset + 10]
        payload = [{"idType": "ID_CUSIP", "idValue": code, "exchCode": "US"} for code in batch]
        request = Request(
            MAPPING, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"},
        )
        if offset:
            time.sleep(2.6)
        try:
            with urlopen(request, timeout=30) as response:
                results = json.load(response)
            if not isinstance(results, list) or len(results) != len(batch):
                raise ValueError("Unexpected mapping response")
        except (URLError, TimeoutError, ValueError) as error:
            LOG.warning("CUSIP lookup stopped: %s", error)
            break
        for code, matches in zip(batch, results, strict=True):
            output[code] = {row["ticker"] for row in matches.get("data", []) if row.get("ticker")}
    return output
