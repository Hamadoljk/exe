"""Forward-only paper research. No broker orders or account transactions."""
import math
import os
import sqlite3
import time
from contextlib import closing

VERSION="closed-candle-v2"
FRAMES=(5,15,30,60,120,180,300,600,900)

class Journal:
    def __init__(self,path=None):
        self.path=path or os.getenv("RESEARCH_DB_PATH","/tmp/eo-research.sqlite3")

    def connect(self):
        db=sqlite3.connect(self.path,timeout=5)
        db.row_factory=sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS observations (
            asset INTEGER NOT NULL, frame INTEGER NOT NULL,
            target INTEGER NOT NULL, recorded REAL NOT NULL,
            version TEXT NOT NULL, direction TEXT NOT NULL,
            payout REAL, outcome TEXT NOT NULL DEFAULT 'pending',
            opening REAL, closing REAL, settled REAL,
            PRIMARY KEY(asset,frame,target,version))""")
        return db

    def observe(self,asset,frame,rows,technical,payout=None,now=None):
        now=time.time() if now is None else now
        if frame not in FRAMES:return
        # Only broker history with completed, finite, valid OHLC bars.
        closed={}
        for r in rows:
            try:
                t=int(r["time"])
                o,h,l,c=(float(r[k]) for k in ("open","high","low","close"))
                if t%frame or t+frame>now or not all(math.isfinite(v) for v in (o,h,l,c)):continue
                if l<=min(o,c)<=max(o,c)<=h:closed[t]=(o,c)
            except (ValueError,TypeError,KeyError,OverflowError):continue
        with closing(self.connect()) as db, db:
            pending=db.execute("SELECT target,direction FROM observations WHERE asset=? AND frame=? AND version=? AND outcome='pending' AND target+frame<=?",(asset,frame,VERSION,now)).fetchall()
            for item in pending:
                target=item["target"]
                if target not in closed:continue
                o,c=closed[target]
                outcome="tie" if o==c else ("match" if (c>o)==(item["direction"]=="CALL") else "miss")
                db.execute("UPDATE observations SET outcome=?,opening=?,closing=?,settled=? WHERE asset=? AND frame=? AND target=? AND version=? AND outcome='pending'",(outcome,o,c,now,asset,frame,target,VERSION))
            db.execute("UPDATE observations SET outcome='missing',settled=? WHERE asset=? AND frame=? AND outcome='pending' AND target<?",(now,asset,frame,now-86400))
            if not closed:return
            latest=max(closed)
            # Target a future full candle, never a candle already underway.
            target=(int(now)//frame+1)*frame
            if latest+2*frame<now:return
            # Require a contiguous input tail, avoid crossing market breaks.
            if any(latest-i*frame not in closed for i in range(30)):return
            # Independent paper baseline using only contiguous completed bars.
            recent=[closed[latest-i*frame] for i in range(12)]
            moves=[c-o for o,c in recent]
            total=sum(abs(x) for x in moves)
            if not total or abs(sum(moves))/total<0.6:return
            direction="CALL" if sum(moves)>0 else "PUT"
            try:p=float(payout);p=p if math.isfinite(p) and 0<p<=100 else None
            except (ValueError,TypeError):p=None
            db.execute("INSERT OR IGNORE INTO observations(asset,frame,target,recorded,version,direction,payout) VALUES (?,?,?,?,?,?,?)",(asset,frame,target,now,VERSION,direction,p))
            db.execute("DELETE FROM observations WHERE rowid IN (SELECT rowid FROM observations WHERE outcome!='pending' ORDER BY target DESC LIMIT -1 OFFSET 30000)")

    def summary(self,asset=None):
        where="WHERE version=?"
        args=[VERSION]
        if asset is not None:where+=" AND asset=?";args.append(int(asset))
        with closing(self.connect()) as db:
            counts={r["outcome"]:r["n"] for r in db.execute("SELECT outcome,COUNT(*) n FROM observations "+where+" GROUP BY outcome",args)}
            frames=[dict(r) for r in db.execute("""SELECT frame, SUM(outcome='match') matches,SUM(outcome='miss') misses,
                       SUM(outcome='tie') ties,SUM(outcome='pending') pending,SUM(outcome='missing') missing
                       FROM observations """+where+" GROUP BY frame ORDER BY frame",args)]
            groups=[dict(r) for r in db.execute("SELECT asset,frame, SUM(outcome=\'match\') matches, SUM(outcome=\'miss\') misses, SUM(outcome=\'tie\') ties FROM observations "+where+" GROUP BY asset,frame ORDER BY asset,frame",args)]
            recent=[dict(r) for r in db.execute("SELECT asset,frame,target,recorded,outcome,opening,closing,settled,CASE WHEN outcome IN ('match','miss','tie') THEN direction ELSE NULL END direction FROM observations "+where+" ORDER BY target DESC LIMIT 25",args)]
        n=counts.get("match",0)+counts.get("miss",0)
        return {"version":VERSION,"matches":counts.get("match",0),"misses":counts.get("miss",0),
                "ties":counts.get("tie",0),"pending":counts.get("pending",0),"missing":counts.get("missing",0),
                "resolved":n,"match_rate":counts.get("match",0)/n if n else None,
                "frames":frames,"groups":groups,"recent":recent,"validated":False,
                "storage":"local_container","method":"Future full candle open-to-close; research only; not broker settlement."}
