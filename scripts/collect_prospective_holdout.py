#!/usr/bin/env python3
"""Append-only collector for the isolated prospective Toobit holdout."""
from __future__ import annotations
import hashlib, json, os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from samer.exchange.toobit import ToobitReadOnlyClient
from samer.market.historical_data import INTERVAL_MS, validate_klines

ROOT = Path(__file__).resolve().parents[1]
TABLE = "toobit_shadow_holdout_candles"
MANIFEST = "toobit_shadow_holdout_manifest"
CONFIG_PATH = ROOT / "config/prospective_holdout.json"

class DB:
    def __init__(self, url, key):
        self.base=url.rstrip("/")+"/rest/v1/"
        self.key=key
    def request(self, table, method="GET", query="", payload=None, prefer=None):
        url=self.base+table+("?" + query if query else "")
        data=None if payload is None else json.dumps(payload,separators=(",",":")).encode()
        headers={"apikey":self.key,"Authorization":"Bearer "+self.key,"Content-Type":"application/json","Accept":"application/json"}
        if prefer: headers["Prefer"]=prefer
        req=Request(url,data=data,method=method,headers=headers)
        try:
            with urlopen(req,timeout=30) as r:
                body=r.read()
                return json.loads(body.decode()) if body else None
        except HTTPError as e:
            raise RuntimeError(f"holdout database request failed HTTP {e.code}") from None
        except (URLError,TimeoutError,json.JSONDecodeError):
            raise RuntimeError("holdout database request failed") from None

def main():
    url=os.environ.get("SUPABASE_URL","").strip()
    key=os.environ.get("SUPABASE_SERVICE_ROLE_KEY","").strip()
    commit=os.environ.get("GITHUB_SHA","").strip()
    if not url.startswith("https://") or not key or len(commit)!=40:
        raise SystemExit("Missing Supabase configuration or exact GitHub commit SHA")
    raw=CONFIG_PATH.read_bytes()
    cfg=json.loads(raw)
    config_hash=hashlib.sha256(raw).hexdigest()
    now=datetime.now(timezone.utc)
    step=INTERVAL_MS["15m"]
    start_open=((int(now.timestamp()*1000)+step-1)//step)*step
    db=DB(url,key)
    manifest=db.request(MANIFEST,query="select=*&singleton=eq.true")
    if not manifest:
        if os.environ.get("HOLDOUT_INITIALIZE","").lower() != "true":
            raise RuntimeError("holdout not initialized; run workflow_dispatch once to freeze the experiment")
        db.request(MANIFEST,"POST",payload={"singleton":True,"freeze_commit_sha":commit,"config_sha256":config_hash,
           "started_at":now.isoformat(),"start_open_time_ms":start_open,"assets":["TRX","XAU"],"interval":"15m","minimum_candles":672},
           prefer="resolution=ignore-duplicates,return=minimal")
        manifest=db.request(MANIFEST,query="select=*&singleton=eq.true")
    if not isinstance(manifest,list) or len(manifest)!=1:
        raise RuntimeError("holdout manifest missing or ambiguous")
    m=manifest[0]
    if m["freeze_commit_sha"]!=commit or m["config_sha256"]!=config_hash:
        raise RuntimeError("FROZEN VERSION MISMATCH: collector halted; do not mix code/config versions")
    start=int(m["start_open_time_ms"])
    client=ToobitReadOnlyClient(timeout=20)
    server_time=client.server_time()
    last_closed=(server_time//step)*step-step
    contracts=client.eligible_contracts()
    out={"status":"passed","freeze_commit_sha":commit,"config_sha256":config_hash,"start_open_time_ms":start,"assets":{},"database_modified":True,"orders_submitted":False}
    for asset in cfg["assets"]:
        c=contracts.get(asset) if isinstance(contracts,dict) else None
        symbol=c.get("symbol") if isinstance(c,dict) else None
        if not isinstance(symbol,str) or not symbol.endswith("-SWAP-USDT"):
            raise RuntimeError(f"{asset}: active linear contract metadata missing")
        q=urlencode({"select":"open_time_ms","asset":f"eq.{asset}","interval":"eq.15m","order":"open_time_ms.desc","limit":"1"})
        latest=db.request(TABLE,query=q)
        cursor=start if not latest else int(latest[0]["open_time_ms"])+step
        if cursor<start: cursor=start
        if cursor<=last_closed:
            rows=client.klines(asset,"15m",start_time=cursor,end_time=last_closed,limit=1000)
            rows=[r for r in rows if isinstance(r,(list,tuple)) and r and cursor<=int(r[0])<=last_closed]
            rows.sort(key=lambda r:int(r[0]))
            report=validate_klines(rows,asset=asset,symbol=symbol,interval="15m")
            expected=(last_closed-cursor)//step+1
            if report.gaps or report.first_open_time_ms!=cursor or report.last_open_time_ms!=last_closed or len(report.candles)!=expected:
                raise RuntimeError(f"{asset}: incomplete candle sequence; refusing to fabricate or skip data")
            payload=[{"asset":x.asset,"symbol":x.symbol,"interval":"15m","open_time_ms":x.open_time_ms,
                "open":str(x.open),"high":str(x.high),"low":str(x.low),"close":str(x.close),"volume":str(x.volume),
                "quote_volume":str(x.quote_volume) if x.quote_volume is not None else None,"trades":x.trades,
                "fetched_at":now.isoformat()} for x in report.candles]
            db.request(TABLE,"POST","on_conflict=asset,interval,open_time_ms",payload,"resolution=ignore-duplicates,return=minimal")
        q=urlencode({"select":"open_time_ms","asset":f"eq.{asset}","interval":"eq.15m","open_time_ms":f"gte.{start}","order":"open_time_ms.asc"})
        saved=db.request(TABLE,query=q)
        times=[int(x["open_time_ms"]) for x in saved]
        contiguous=all(times[i]==times[0]+i*step for i in range(len(times))) if times else True
        out["assets"][asset]={"stored_candles":len(times),"contiguous":contiguous,"first_open_time_ms":times[0] if times else None,"last_open_time_ms":times[-1] if times else None,"ready":len(times)>=672 and contiguous}
        if not contiguous: out["status"]="failed"
    print(json.dumps(out,indent=2,sort_keys=True))
    return 0 if out["status"]=="passed" else 1

if __name__=="__main__":
    raise SystemExit(main())
