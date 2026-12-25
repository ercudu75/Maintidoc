"""Small-corpus BM25 with explicit exact-code handling and inspectable scores."""
import math
import re
import unicodedata
from collections import Counter


def normalize(text):
    value=unicodedata.normalize('NFKD',text.casefold())
    return ''.join(c for c in value if not unicodedata.combining(c)).replace('–','-').replace('‑','-')


def tokens(text):
    return re.findall(r'[a-z0-9]+(?:[-_][a-z0-9]+)*',normalize(text))


def exact_codes(text):
    return set(re.findall(r'\b(?:al-\d+|inc-\d+|diag-fc-\d+|disc-\d+|proc-san-\d+|fig-\d+|b\d{2}|vol-[a-z0-9]+)\b',normalize(text)))


def bm25(question, elements, limit=20):
    """Filtered records are supplied by Store, never ranked then permission-filtered."""
    records=[e for e in elements if e['type']!='image' and e.get('text','').strip()]
    if not records:
        return []
    query=set(tokens(question)) - {'le','la','les','un','une','de','des','du','et','est','dans','quel','quelle','que','ce','sur'}
    documents=[Counter(tokens(e['text'])) for e in records]
    average=sum(sum(doc.values()) for doc in documents)/len(documents)
    df=Counter(term for doc in documents for term in doc)
    codes=exact_codes(question)
    scored=[]
    for record,doc in zip(records,documents):
        length=sum(doc.values())
        score=sum(math.log(1+(len(records)-df[t]+.5)/(df[t]+.5))*doc[t]*2.5/(doc[t]+1.5*(.25+.75*length/average)) for t in query if doc[t])
        matches=codes & exact_codes(record['text'])
        if codes and not matches:
            continue
        if score > 0:
            scored.append({**record,'score':score+8*len(matches),'score_type':'bm25+exact-code','exact_matches':sorted(matches)})
    scored.sort(key=lambda e:(-e['score'],e['id']))
    return [{**e,'rank':i} for i,e in enumerate(scored[:limit],1)]


def table_context(element, question):
    """Keep the header and complete matching rows, never slice a supporting alarm row."""
    if element['type']!='table':
        return element.get('text','')
    rows=element['rows']
    header=element.get('header') or rows[0]
    data=rows if element.get('header_external') else rows[1:]
    codes=exact_codes(question)
    matched=[r for r in data if codes & exact_codes(' '.join(r))] if codes else []
    if not matched and not codes:
        query_tokens=set(tokens(question))
        matched=[row for row in data if row and set(tokens(row[0])) and set(tokens(row[0])) <= query_tokens]
    if not matched:
        return element['text']
    return ' | '.join(header)+'\n'+'\n'.join(' | '.join(row) for row in matched)


def question_reference(element):
    """Question catalogs point to sources but do not establish their answers."""
    if element['type']=='table':
        return any('question' in normalize(v) for v in element.get('header',[]))
    text=element.get('text','')
    return bool(re.match(r'^Q\d+\s',text)) or (text.strip().endswith('?') and len(text)<220)
