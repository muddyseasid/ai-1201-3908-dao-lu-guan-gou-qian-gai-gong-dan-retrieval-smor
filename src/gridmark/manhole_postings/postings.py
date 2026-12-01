from collections import Counter, defaultdict
from math import log1p
import re

from ..model import Candidate, fingerprint
from .contracts import normalized


def lex(value):
    parts = re.findall(r'[a-z0-9]+|[\u3400-\u9fff]+|[^\W\d_]+', normalized(value))
    found = []
    for part in parts:
        if re.fullmatch(r'[\u3400-\u9fff]+', part):
            found.extend(part[i:i+2] for i in range(len(part)-1))
            if len(part) == 1:
                found.append(part)
        else:
            found.append(part)
    return found


def frequencies(row):
    title = lex(row['title'])
    tags = [token for tag in row['tags'] for token in lex(tag)]
    description = lex(row['body'])[:350]
    return Counter(title * 2 + tags * 2 + description)


def build(rows, policy, previous, changed):
    settings = fingerprint([policy.aliases, policy.term_cap])
    if previous.get('settings') == settings:
        affected = changed
        lengths = previous['lengths'].copy()
        terms = previous['terms'].copy()
        old_postings = previous['postings']
    else:
        affected = rows.keys()
        lengths, terms, old_postings = {}, {}, {}
    rebuilt = {}
    for key in sorted(affected):
        old_terms = terms.pop(key, [])
        lengths.pop(key, None)
        for token in old_terms:
            matches = rebuilt.setdefault(token, old_postings[token].copy())
            matches.pop(key, None)
        if key not in rows:
            continue
        counts = frequencies(rows[key])
        for token, count in counts.items():
            rebuilt.setdefault(token, old_postings.get(token, {}).copy())[key] = count
        terms[key] = sorted(counts)
        lengths[key] = sum(counts.values()) or 1
    postings = old_postings.copy()
    for token, index in rebuilt.items():
        if index:
            postings[token] = index
        else:
            postings.pop(token, None)
    return {'settings': settings, 'postings': postings, 'terms': terms, 'lengths': lengths,
            'aliases': policy.aliases, 'cap': policy.term_cap}


def passages_for_key(terms, rows, key):
    source = rows[key]
    title = set(lex(source['title']))
    hit = title.intersection(terms)
    missing = sorted(set(terms)-hit)
    return {'type':'title_alignment','title_terms':sorted(hit),'not_in_title':missing,
            'boost': .08*len(hit)/len(terms)}


def query(index, rows, request):
    keyword = normalized(request.query)
    terms = list(dict.fromkeys(lex(index['aliases'].get(keyword, keyword))))[:index['cap']]
    if not terms or not rows:
        return []
    by_key, traced = defaultdict(float), defaultdict(list)
    count = len(rows)
    mean = sum(index['lengths'][key] for key in rows) / count
    for token in terms:
        candidates = {key: hits for key, hits in index['postings'].get(token, {}).items() if key in rows}
        rarity = log1p((count - len(candidates) + .5) / (len(candidates) + .5))
        for key, hits in candidates.items():
            norm = 1.2 * (.25 + .75 * index['lengths'][key] / mean)
            by_key[key] += rarity * (hits * 2.2) / (hits + norm)
            traced[key].append(token)
    minimum = max(1, (len(terms)+1)//2)
    shortlist = []
    for document, strength in by_key.items():
        evidence = traced[document]
        if len(evidence) < minimum:
            continue
        detail = passages_for_key(terms, rows, document)
        sources = ({'type':'posting','terms':evidence,'covered':len(evidence),'wanted':len(terms)}, detail)
        shortlist.append(Candidate(document,rows[document],strength*(1+detail['boost']),sources,source='postings'))
    return shortlist
