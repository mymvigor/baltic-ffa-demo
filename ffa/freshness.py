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


def valid_day(value):
    try:return date.fromisoformat(str(value)[:10])
    except (ValueError,TypeError):return None


def contract_due(row,expected):
    """Stop monthly TC freshness at its last settlement-index publication."""
    end=valid_day(row.get('delivery_end'))
    if row.get('currency')=='USD' and row.get('unit')=='day' and end:
        while publication_day(end,'Spot') is False:end-=timedelta(days=1)
        return min(expected,end)
    return expected


def history_gaps(payload,vessel,instant=None,lookback=90):
    """Recent internal gaps plus arbitrarily old trailing outages, without price filling.

    A newly listed contract is required only from its first actual observation.
    Expired/replaced sources are not assumed to keep publishing indefinitely.
    """
    rows=[q for q in payload.get('quotes',{}).values() if q.get('vessel')==vessel]
    found={'Spot':set(),'BFA':set()}
    for kind in found:
        expected=expected_date(kind,instant)
        if expected is None:continue
        relevant=[q for q in rows if q.get('kind')==kind and valid_day(q.get('quote_day'))]
        if not relevant:
            found[kind].add(str(expected));continue
        groups={}
        latest=max(str(q['quote_day'])[:10] for q in relevant)
        for q in relevant:
            if kind=='BFA' and (q.get('tenor')!='month' or not valid_day(q.get('delivery_start')) or not valid_day(q.get('delivery_end')) or valid_day(q['delivery_end'])<expected):continue
            key=tuple(str(q.get(k,'')) for k in ('product','currency','unit','delivery_start','delivery_end'))
            groups.setdefault(key,set()).add(str(q['quote_day'])[:10])
        if kind=='BFA':
            selected={}
            for key,days in groups.items():selected.setdefault(key[:3],[]).append((key,days))
            groups={k:d for family in selected.values() for k,d in sorted(family)[:3]}
        for key,days in groups.items():
            last=date.fromisoformat(max(days))
            if kind=='Spot' and last<date.fromisoformat(latest)-timedelta(days=14):continue
            start=max(date.fromisoformat(min(days)),min(expected-timedelta(days=lookback),last))
            end=expected
            # Monthly TC contracts stop when their final settlement index is published.
            if kind=='BFA':end=contract_due(dict(currency=key[1],unit=key[2],delivery_end=key[4]),end)
            while start<=end:
                if publication_day(start,kind) is True and str(start) not in days:found[kind].add(str(start))
                start+=timedelta(days=1)
    return {k:sorted(v) for k,v in found.items()}


def recovery_range(payload,vessel,instant=None):
    gaps=history_gaps(payload,vessel,instant)
    targets=[expected_date(k,instant) for k in gaps];targets=[d for d in targets if d]
    missing=[d for dates in gaps.values() for d in dates]
    if not targets:return None
    end=max(targets)
    # Keep a small overlap for genuine provider revisions; no synthetic prices.
    start=min([date.fromisoformat(d) for d in missing]+[end-timedelta(days=7)])
    if not any(q.get('vessel')==vessel for q in payload.get('quotes',{}).values()):start=end-timedelta(days=35)
    return start,end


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
    result={};gaps=history_gaps(payload,vessel,instant)
    for kind in ('Spot','BFA'):
        expected=expected_date(kind,instant)
        rows=[q for q in quotes if q.get('kind')==kind and valid_day(q.get('quote_day'))]
        latest=max((str(q['quote_day'])[:10] for q in rows),default=None)
        missing=[]
        if expected and kind=='BFA':
            active=[q for q in rows if q.get('tenor')=='month' and valid_day(q.get('delivery_start')) and valid_day(q.get('delivery_end')) and valid_day(q['delivery_end'])>=expected]
            # Require the three nearest active monthly tenors of each benchmark/unit.
            families={}
            due={}
            for q in active:
                key=tuple(q.get(k) for k in ('product','currency','unit','delivery_start'))
                families[key]=max(families.get(key,''),str(q['quote_day'])[:10])
                due[key]=contract_due(q,expected)
            groups={}
            for key,day in families.items():groups.setdefault(key[:3],[]).append((key,day))
            for values in groups.values():
                missing.extend('|'.join(map(str,k)) for k,d in sorted(values)[:3] if d<str(due[k]))
        recovery=payload.get('status',{}).get(vessel,{}).get('recovery',{})
        state=('Unknown calendar' if expected is None else 'Current' if latest and latest>=str(expected) and not missing and not gaps[kind] and not recovery.get('pending_from') else 'Failed' if failed else 'Delayed')
        previous=payload.get('status',{}).get(vessel,{}).get('assessments',{}).get(kind,{})
        result[kind]={'latest_day':latest,'expected_day':str(expected) if expected else None,'status':state,'missing_contracts':missing,'missing_dates':gaps[kind],'calendar_source':SOURCE,'succeeded_at':previous.get('succeeded_at')}
    return result
