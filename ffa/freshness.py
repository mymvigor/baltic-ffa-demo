"""Verified dry-index/BFA publication dates, separate from collection success.

Source: Baltic Exchange Non-publication dates 2026 (3 July revision) / 2027.
Unknown years deliberately return Unknown; never infer a calendar from weekdays.
"""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HOLIDAYS={2026:('01-01','04-03','04-06','05-04','05-25','08-31'),
          2027:('01-01','03-26','03-29','05-03','05-31','08-30')}
BFA_XMAS={2026:('12-25','12-28'),2027:('12-27','12-28')}
SOURCE='https://www.balticexchange.com/en/data-services/market-information0/holidays---non-publications.html'


def publication_day(day,kind):
    if day.year not in HOLIDAYS:return None
    closed=set(HOLIDAYS[day.year])
    closed.update(BFA_XMAS[day.year] if kind=='BFA' else (f'12-{n}' for n in range(25,32)))
    return day.weekday()<5 and day.strftime('%m-%d') not in closed


def expected_date(kind,instant=None):
    instant=instant or datetime.now(timezone.utc)
    if instant.tzinfo is None:raise ValueError('An aware timestamp is required.')
    london=instant.astimezone(ZoneInfo('Europe/London'))
    # Conservative publication cutoff: dry indices 13:00, forward close 17:00.
    day=london.date()
    if london.hour<(17 if kind=='BFA' else 13):day-=timedelta(days=1)
    for _ in range(14):
        valid=publication_day(day,kind)
        if valid is None:return None
        if valid:return day
        day-=timedelta(days=1)
    return None


def audit(payload,vessel,instant=None,failed=False):
    """Check each previously observed active monthly family, not job exit codes."""
    quotes=[q for q in payload.get('quotes',{}).values() if q.get('vessel')==vessel]
    result={}
    for kind in ('Spot','BFA'):
        expected=expected_date(kind,instant)
        rows=[q for q in quotes if q.get('kind')==kind]
        latest=max((str(q['quote_day'])[:10] for q in rows),default=None)
        missing=[]
        if expected and kind=='BFA':
            active=[q for q in rows if q.get('tenor')=='month' and q.get('delivery_end') and str(q['delivery_end'])[:10]>=str(expected)]
            # Require the three nearest active monthly tenors of each benchmark/unit.
            families={}
            for q in active:
                key=tuple(q.get(k) for k in ('product','currency','unit','delivery_start'))
                families[key]=max(families.get(key,''),str(q['quote_day'])[:10])
            groups={}
            for key,day in families.items():groups.setdefault(key[:3],[]).append((key,day))
            for values in groups.values():
                missing.extend('|'.join(map(str,k)) for k,d in sorted(values)[:3] if d<str(expected))
        state=('Unknown calendar' if expected is None else 'Current' if latest and latest>=str(expected) and not missing else 'Failed' if failed else 'Delayed')
        previous=payload.get('status',{}).get(vessel,{}).get('assessments',{}).get(kind,{})
        result[kind]={'latest_day':latest,'expected_day':str(expected) if expected else None,'status':state,'missing_contracts':missing,'calendar_source':SOURCE,'succeeded_at':previous.get('succeeded_at')}
    return result
