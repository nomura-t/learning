#!/usr/bin/env python3
# ETL minimal sample: Extract -> Transform -> Load
# Standard library only

import csv
import json
import os
from datetime import datetime
from typing import Dict, List, Any, Tuple

DATA_DIR = os.path.join(os.path.dirname(__file__), 'data')
OUT_DIR = os.path.join(os.path.dirname(__file__), 'outputs')
LEADS_CSV = os.path.join(DATA_DIR, 'leads.csv')
ACTS_JSON = os.path.join(DATA_DIR, 'activities.json')
OUT_COMBINED_CSV = os.path.join(OUT_DIR, 'combined.csv')
OUT_QUALITY_MD = os.path.join(OUT_DIR, 'quality_report.md')


def ensure_dirs() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)


def read_csv(path: str) -> List[Dict[str, str]]:
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def read_json(path: str) -> Any:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def parse_dt(s: str) -> Tuple[datetime, bool]:
    """Return (dt, ok). Accepts multiple simple formats; empty -> (None, False)."""
    if s is None:
        return None, False
    s = s.strip()
    if not s:
        return None, False
    for fmt in (
        '%Y-%m-%d', '%Y/%m/%d', '%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%dT%H:%M:%SZ'
    ):
        try:
            return datetime.strptime(s, fmt), True
        except ValueError:
            continue
    return None, False


def normalize_leads(rows: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    out = []
    for r in rows:
        lead_id = (r.get('lead_id') or '').strip()
        company = (r.get('company') or '').strip()
        email = (r.get('email') or '').strip().lower()
        created_raw = r.get('created_at')
        created_at, created_ok = parse_dt(created_raw)
        out.append({
            'lead_id': lead_id,
            'company': company,
            'email': email,
            'created_at': created_at.isoformat() if created_ok else '',
            '_created_ok': created_ok,
        })
    return out


def normalize_activities(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for it in items:
        lead_id = str(it.get('lead_id') or '').strip()
        typ = (it.get('type') or '').strip().lower()
        ts_raw = it.get('timestamp')
        ts, ts_ok = parse_dt(ts_raw)
        out.append({
            'lead_id': lead_id,
            'type': typ,
            'timestamp': ts.isoformat() if ts_ok else '',
            '_timestamp_ok': ts_ok,
        })
    return out


def dedupe_by_key(rows: List[Dict[str, Any]], key: str) -> Tuple[List[Dict[str, Any]], int]:
    seen = set()
    out = []
    dup = 0
    for r in rows:
        k = r.get(key)
        if k in seen:
            dup += 1
            continue
        seen.add(k)
        out.append(r)
    return out, dup


def compute_activity_score(acts: List[Dict[str, Any]]) -> Dict[str, int]:
    """Simple heuristic score per lead_id."""
    score = {}
    weights = {'email': 1, 'call': 2, 'meeting': 3, 'demo': 4}
    for a in acts:
        lid = a.get('lead_id')
        typ = a.get('type')
        w = weights.get(typ, 1)
        score[lid] = score.get(lid, 0) + w
    return score


def join_lead_activity(leads: List[Dict[str, Any]], acts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    score = compute_activity_score(acts)
    out = []
    for l in leads:
        lid = l.get('lead_id')
        out.append({
            **l,
            'activity_score': score.get(lid, 0),
        })
    return out


def quality_checks(leads: List[Dict[str, Any]], acts: List[Dict[str, Any]], final: List[Dict[str, Any]]) -> Dict[str, Any]:
    # Missing/empty
    miss_lead_id = sum(1 for r in leads if not r['lead_id'])
    miss_email = sum(1 for r in leads if not r['email'])
    miss_company = sum(1 for r in leads if not r['company'])
    bad_created = sum(1 for r in leads if not r['_created_ok'])

    miss_act_lead = sum(1 for a in acts if not a['lead_id'])
    bad_ts = sum(1 for a in acts if not a['_timestamp_ok'])

    # Duplicates by lead_id (pre-dedupe measurement requires dedupe_by_key feedback)
    _, dup_leads = dedupe_by_key(leads, 'lead_id')

    return {
        'counts': {
            'leads': len(leads),
            'activities': len(acts),
            'final': len(final),
        },
        'missing': {
            'lead_id': miss_lead_id,
            'email': miss_email,
            'company': miss_company,
            'activity_lead_id': miss_act_lead,
        },
        'invalid': {
            'created_at': bad_created,
            'activity_timestamp': bad_ts,
        },
        'duplicates': {
            'lead_id': dup_leads,
        },
    }


def write_csv(path: str, rows: List[Dict[str, Any]]) -> None:
    if not rows:
        with open(path, 'w', newline='', encoding='utf-8') as f:
            f.write('')
        return
    fields = list(rows[0].keys())
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def write_quality_report(path: str, q: Dict[str, Any]) -> None:
    lines = []
    lines.append('# Quality Report')
    lines.append('')
    lines.append('## Counts')
    for k, v in q['counts'].items():
        lines.append(f'- **{k}**: {v}')
    lines.append('')
    lines.append('## Missing')
    for k, v in q['missing'].items():
        lines.append(f'- **{k}**: {v}')
    lines.append('')
    lines.append('## Invalid')
    for k, v in q['invalid'].items():
        lines.append(f'- **{k}**: {v}')
    lines.append('')
    lines.append('## Duplicates')
    for k, v in q['duplicates'].items():
        lines.append(f'- **{k}**: {v}')
    lines.append('')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))


def main() -> None:
    ensure_dirs()

    # Extract
    leads_raw = read_csv(LEADS_CSV)
    acts_raw = read_json(ACTS_JSON)

    # Transform
    leads = normalize_leads(leads_raw)
    acts = normalize_activities(acts_raw)

    # Deduplicate leads by lead_id
    leads_dedup, _ = dedupe_by_key(leads, 'lead_id')

    # Join & simple feature
    final = join_lead_activity(leads_dedup, acts)

    # Load
    write_csv(OUT_COMBINED_CSV, final)

    # Quality
    q = quality_checks(leads, acts, final)
    write_quality_report(OUT_QUALITY_MD, q)

    print(f"Wrote: {OUT_COMBINED_CSV}")
    print(f"Wrote: {OUT_QUALITY_MD}")


if __name__ == '__main__':
    main()
