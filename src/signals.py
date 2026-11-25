import time
import pandas as pd

def analyze(rows, now=None, timeframe=60):
    now = time.time() if now is None else now
    rows = [r for r in rows if r['time'] + timeframe <= now]
    out = {'signal': 'WAIT', 'score': None,
           'reason': 'بيانات غير كافية أو قديمة', 'indicators': {}}
    if len(rows) < 60 or now - rows[-1]['time'] > timeframe*3:
        return out
    s = pd.Series([r['close'] for r in rows], dtype=float)
    e9 = s.ewm(span=9, adjust=False).mean()
    e21 = s.ewm(span=21, adjust=False).mean()
    m = s.ewm(span=12, adjust=False).mean() - s.ewm(span=26, adjust=False).mean()
    ms = m.ewm(span=9, adjust=False).mean()
    d = s.diff()
    g = d.clip(lower=0).ewm(alpha=1/14, adjust=False, min_periods=14).mean().iloc[-1]
    l = (-d.clip(upper=0)).ewm(alpha=1/14, adjust=False, min_periods=14).mean().iloc[-1]
    rsi = 50 if g == l == 0 else 100 if l == 0 else 100 - 100/(1 + g/l)
    out['indicators'] = {
        'RSI': round(float(rsi), 2), 'EMA9': float(e9.iloc[-1]),
        'EMA21': float(e21.iloc[-1]), 'MACD': float(m.iloc[-1]),
        'MACD signal': float(ms.iloc[-1])}
    votes = [
        1 if e9.iloc[-1] > e21.iloc[-1] else -1 if e9.iloc[-1] < e21.iloc[-1] else 0,
        1 if m.iloc[-1] > ms.iloc[-1] else -1 if m.iloc[-1] < ms.iloc[-1] else 0,
        1 if 50 < rsi < 70 else -1 if 30 < rsi < 50 else 0,
    ]
    v = sum(votes)
    out.update(signal='CALL' if v == 3 else 'PUT' if v == -3 else 'WAIT',
               score=abs(v), reason='توافق مؤشرات فنية، وليس احتمال نجاح')
    return out
