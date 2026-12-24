"""Congress Trades: posts new stock trades disclosed by members of the U.S. House (STOCK Act Periodic Transaction
Reports) to Discord. Source: the House Clerk's free daily-updated disclosure index and the filings' PDFs.
Research only, not investment advice."""
import datetime as dt, io, json, os, re, subprocess, sys, tempfile, time, urllib.error, urllib.request, zipfile
from pathlib import Path

INDEX='https://disclosures-clerk.house.gov/public_disc/financial-pdfs/%dFD.zip'
PDF='https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/%d/%s.pdf'
LEGISLATORS='https://unitedstates.github.io/congress-legislators/legislators-current.json'
STATE_PATH=Path(os.environ.get('STATE_PATH','.state/congress.json'))
MIN_AMOUNT=int(os.environ.get('MIN_AMOUNT','15001') or 15001)   # post a filing if any trade is at least this size
LOOKBACK_DAYS=int(os.environ.get('LOOKBACK_DAYS','4') or 4)      # only filings received this recently
UA='Mozilla/5.0 (compatible; CongressTradeAlerts/1.0; +https://github.com/WhiskeyGinger/congress-trades)'
PARTY={'Democrat':'D','Republican':'R','Independent':'I'}
FRESH_DAYS=int(os.environ.get('FRESH_DAYS','45') or 45)  # track record: only buys made this close to the filing (the law's 45 days)


def _who(name=None):
    """House-style webhook identity (Odds & Ends cast avatar + name)."""
    import cardkit
    return cardkit.identity('capitol', name)

def fetch_bytes(url, timeout=60):
    req=urllib.request.Request(url,headers={'User-Agent':UA,'Accept':'*/*'})
    with urllib.request.urlopen(req,timeout=timeout) as r: return r.read()

# --- index -------------------------------------------------------------------------------------------------------------
def parse_index(zip_bytes):
    """Rows of the yearly tab-separated index; keeps Periodic Transaction Reports (FilingType P)."""
    z=zipfile.ZipFile(io.BytesIO(zip_bytes)); name=next(n for n in z.namelist() if n.lower().endswith('.txt'))
    lines=z.read(name).decode('utf-8-sig','replace').splitlines(); head=[h.strip() for h in lines[0].split('\t')]; out=[]
    for ln in lines[1:]:
        r=dict(zip(head,[c.strip() for c in ln.split('\t')]))
        if r.get('FilingType')!='P' or not r.get('DocID'): continue
        try: r['filed']=dt.datetime.strptime(r['FilingDate'],'%m/%d/%Y').date()
        except (KeyError,ValueError): continue
        out.append(r)
    return out

def is_efiled(doc_id): return len(doc_id)==8 and doc_id.startswith('2')   # 7-digit IDs are scanned paper forms

# --- PDF text -----------------------------------------------------------------------------------------------------------
def pdf_text(data):
    try:
        import pypdf
        return '\n'.join((p.extract_text() or '') for p in pypdf.PdfReader(io.BytesIO(data)).pages)
    except ImportError:
        with tempfile.NamedTemporaryFile(suffix='.pdf') as f:
            f.write(data); f.flush(); return subprocess.run(['pdftotext',f.name,'-'],capture_output=True,text=True,timeout=60).stdout

AMOUNT=r'(?:\$[\d,]+\s*-\s*\$[\d,]+|Over \$[\d,]+|\$[\d,]+)'
TRADE_RX=re.compile(r'(?:\b(SP|JT|DC)\s+)?(?P<asset>[^\n$]{2,160}?)\((?P<ticker>[A-Z][A-Z0-9.$\-]{0,7})\)\s*(?:\[(?P<kind>[A-Z]{2})\]\s*)?'
                    r'(?P<tx>P|S \(partial\)|S|E)\s+(?P<date>\d{2}/\d{2}/\d{4})\s*(?P<notified>\d{2}/\d{2}/\d{4})\s*(?P<amount>'+AMOUNT+')')
OWNER={'SP':'Spouse','JT':'Joint','DC':'Child'}
TX={'P':'Bought','S':'Sold','S (partial)':'Sold some','E':'Exchanged'}

def low_amount(s):
    m=re.search(r'\$([\d,]+)',s or ''); return int(m.group(1).replace(',','')) if m else 0

def parse_trades(text):
    """Stock and option trades from an e-filed PTR's text. Line breaks inside a row are flattened first."""
    t=(text or '').replace('\x00','').replace('–','-').replace('—','-')
    t=re.sub(r'[ \t\r\f\v]+',' ',t); t=re.sub(r'\s*\n\s*',' ',t)
    t=re.sub(r'(\$[\d,]+)\s*-\s*(?=\$)',r'\1 - ',t)
    out=[]
    for m in TRADE_RX.finditer(t):
        asset=m.group('asset'); owner=m.group(1) or ''
        if not owner:   # the row's owner code can sit after the previous row's notes (filing status, account, description)
            last=None
            for last in re.finditer(r'(?:^|\s)(SP|JT|DC)\s+',asset): pass
            if last: owner=last.group(1); asset=asset[last.end():]
        asset=re.split(r'\s(?:F S|S O|D)\s?:\s',asset)[-1].strip(' -:')
        kind=m.group('kind')
        if kind and kind not in ('ST','OP','EF','OT'): continue
        try: d=dt.datetime.strptime(m.group('date'),'%m/%d/%Y').date(); n=dt.datetime.strptime(m.group('notified'),'%m/%d/%Y').date()
        except ValueError: continue
        amt=re.sub(r'\s*-\s*',' - ',m.group('amount'))
        out.append({'owner':OWNER.get(owner,'Self'),'asset':asset[-80:],'ticker':m.group('ticker'),'kind':kind or '','tx':TX[m.group('tx')],
                    'date':d.isoformat(),'notified':n.isoformat(),'amount':amt,'low':low_amount(amt)})
    return out

# --- legislators ------------------------------------------------------------------------------------------------------------
def legislator_map(raw):
    """(last name lower, state) -> {'party','name'} for current House members."""
    m={}
    for p in json.loads(raw):
        t=(p.get('terms') or [{}])[-1]
        if t.get('type')!='rep': continue
        key=(p['name']['last'].lower(),t.get('state'))
        m[key]={'party':PARTY.get(t.get('party'),''),'name':p['name'].get('official_full') or '%s %s'%(p['name']['first'],p['name']['last'])}
    return m

def member(row, legis):
    st=row.get('StateDst','')[:2]; info=legis.get((row.get('Last','').lower(),st)) or {}
    name=info.get('name') or ' '.join(x for x in (row.get('First'),row.get('Last')) if x)
    party=info.get('party'); dist=row.get('StateDst','')
    tag='%s-%s'%(party,dist) if party else dist
    return name, tag, party

# --- message ------------------------------------------------------------------------------------------------------------------
def money(s):
    def short(v):
        v=int(v.replace(',',''))
        return '$%gM'%(v/1e6) if v>=1e6 else '$%gK'%round(v/1e3) if v>=1e3 else '$%d'%v
    nums=re.findall(r'\$([\d,]+)',s)
    if s.startswith('Over'): return 'over '+short(nums[0])
    return '–'.join(short(n) for n in nums)

def nice_date(iso): d=dt.date.fromisoformat(iso); return d.strftime('%b ')+str(d.day)

COLORS={'D':3447003,'R':15548997,'I':10181046}
def why_line(late):
    """💡 Why it matters: one plain-English sentence for beginners (2026-12-07). Wording only."""
    lag=('only %d day%s late, so it\'s still fairly fresh'%(late,'' if late==1 else 's')) if late<=7 else \
        ('%d days after the trade, so the price may already have moved'%late)
    return ('💡 **Why it matters:** lawmakers sit close to new laws and contracts, so their trades are worth a look. This one '
            'was disclosed %s. Research, not a signal to copy.')%lag

def embed(row, trades, name, tag, party, url, max_rows=8):
    trades=sorted(trades,key=lambda t:-t['low']); lines=[]
    for t in trades[:max_rows]:
        dot='🟢' if t['tx']=='Bought' else '🔴' if t['tx'].startswith('Sold') else '🔁'
        who='' if t['owner']=='Self' else ' (%s)'%t['owner']
        opt=' option' if t['kind']=='OP' else ''
        lines.append('%s **%s %s**%s — %s · traded %s%s'%(dot,t['tx'],t['ticker'],opt,money(t['amount']),nice_date(t['date']),who))
    if len(trades)>max_rows: lines.append('…and %d more in the filing'%(len(trades)-max_rows))
    filed=row['filed']; late=max((filed-dt.date.fromisoformat(t['date'])).days for t in trades)
    big=[t for t in trades if t['low']>=250001]
    if big: lines.append('🔥 Includes a trade of **%s** or more'%money('$%s'%f"{max(t['low'] for t in big)-1:,}"))
    lines.append('⏱️ Disclosed %d day%s after the trade%s'%(late,'' if late==1 else 's',' (late — the limit is 45)' if late>45 else ''))
    lines.append(why_line(late))
    lines.append('👉 [View the filing](%s)'%url)
    return {'title':'🏛️ CONGRESS TRADE · %s (%s)'%(name,tag),'description':'\n'.join(lines),'color':COLORS.get(party,9807270),
            'footer':{'text':'House disclosure filed %s · research only, not investment advice'%nice_date(filed.isoformat())}}

HOW_TO_READ=('**How to read this**\n'
             '• Members of Congress must report stock trades within 45 days. These came from official House filings.\n'
             '• 🟢 bought · 🔴 sold. Amounts are ranges because that is all the law requires them to report.\n'
             '• Trades are often weeks old by the time they are public, so the price may already have moved. Not financial advice.')

PARTY_COLOR={'D':'#1d4ed8','R':'#b91c1c','I':'#7c3aed'}
def card_height(n): return 330+124*min(n,3)

def card_html(row, trades, name, tag, party):
    """Odds & Ends picture card for one filing (cardkit): tinted by party, biggest trades first (up to 3)."""
    import cardkit as K
    e=K.esc; trades=sorted(trades,key=lambda t:-t['low']); top=trades[0]
    late=max((row['filed']-dt.date.fromisoformat(t['date'])).days for t in trades)
    c=PARTY_COLOR.get(party,'#0b3d0b')
    bg='linear-gradient(112deg,%s 0%%,%s 46%%,%s 54%%,#0a0d08 100%%)'%(K.shade(c,.55),K.shade(c,.35),K.shade(c,.22))
    rows=''
    for t in trades[:3]:
        tx=t['tx'].upper(); col='grn' if t['tx']=='Bought' else 'red' if t['tx'].startswith('Sold') else 'gold'
        what='%s %s%s'%(tx,t['ticker'],' OPTION' if t['kind']=='OP' else '')
        asset=re.sub(r'\s*-\s*Common Stock.*$','',t.get('asset') or '',flags=re.I).upper()
        src=('' if t['owner']=='Self' else 'BY %s · '%t['owner'].upper())+asset
        rows+=('<div class="box" style="padding:18px 30px"><div style="min-width:0"><div class="big" style="font-size:32px">%s</div><div class="src m">%s</div></div>'
               '<div><div class="num %s m" style="font-size:34px">%s</div><div class="note m">traded %s</div></div></div>')%(e(what),e(src),col,e(money(t['amount'])),e(nice_date(t['date'])))
    more=len(trades)-3
    body=('<div class="ghost">%s</div>'%e(top['ticker'])+
          '<div class="row"><div class="badge m">%s</div><div class="kind">%s</div></div>'%(e(money(top['amount'])),e(name))+
          '<div class="sub">U.S. House · %d trade%s in this filing%s</div>'%(len(trades),'' if len(trades)==1 else 's',(' · %d more not shown'%more) if more>0 else '')+rows)
    foot='Disclosed %d day%s after the trade%s'%(late,'' if late==1 else 's',' (late, the limit is 45)' if late>45 else '')
    return K.page(body,'CONGRESS TRADES',tag,bg=bg,height=card_height(len(trades)),foot_left=foot)

def message(embeds, cards=None):
    """Up to 9 filing embeds plus the how-to-read note. `cards` [(html, height)] ride along as '_cards'; deliver()
    renders and attaches them when DISCORD_PICK_IMAGES=on and strips them otherwise."""
    es=embeds[:9]; es.append({'description':HOW_TO_READ,'color':9807270})
    m={**_who(),'allowed_mentions':{'parse':[]},'embeds':es}
    if cards: m['_cards']=list(cards[:9])
    return m


PING_ROLE_ID=os.environ.get('PING_ROLE_ID','').strip()   # 🔔 role members pick in onboarding; pinged on each post

def with_ping(payload):
    if PING_ROLE_ID.isdigit() and '<@&' not in (payload.get('content') or ''):
        payload=dict(payload,content=('<@&%s> '%PING_ROLE_ID)+(payload.get('content') or ''),allowed_mentions={'parse':[],'roles':[PING_ROLE_ID]})
    return payload

def deliver(hook, payload, opener=urllib.request.urlopen, sleep=time.sleep, attempts=3, render=None):
    """Post one message. With picture cards on, each filing embed gets its card attached; if rendering or the upload
    fails, the same message goes out as plain text (role ping kept)."""
    payload=with_ping(payload); cards=payload.get('_cards'); payload={k:v for k,v in payload.items() if k!='_cards'}
    import cardkit
    if cards and cardkit.enabled():
        files=[]; es=[dict(x) for x in payload['embeds']]
        for n,card in enumerate(cards):
            if n>=len(es)-1 or not card: continue
            page,height=card; name='congress-%d.png'%n; path=(render or cardkit.render)(page,name,height)
            if path: files.append((name,path)); es[n]['image']={'url':'attachment://'+name}
        if files and cardkit.post_files(hook,dict(payload,embeds=es),files,opener,sleep,attempts,'CongressTradeAlerts/1.0'): return True
    url=hook+('&' if '?' in hook else '?')+'wait=true'
    for a in range(attempts):
        try:
            req=urllib.request.Request(url,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json','User-Agent':'CongressTradeAlerts/1.0'},method='POST')
            with opener(req,timeout=30) as r: return 200<=r.status<300
        except urllib.error.HTTPError as e:
            if e.code==429: sleep(2); continue
            if e.code<500: return False
        except (urllib.error.URLError,TimeoutError): pass
        if a<attempts-1: sleep(2**(a+1))
    return False

# --- run --------------------------------------------------------------------------------------------------------------------------
def load_state(path=STATE_PATH):
    try: d=json.loads(Path(path).read_text())
    except (OSError,ValueError): d={}
    if 'seen' not in d: d={'seen':d,'posted':[]}     # older state was just {DocID: filed date}
    d.setdefault('posted',[]); return d

def recap_data(state, today, days=120):
    """Trades from filings posted in the last `days` days, for the weekly recap (published to the `data` branch)."""
    since=(today-dt.timedelta(days=days)).isoformat()
    return {'kind':'congress-trades','trades':sorted([t for t in state['posted'] if t['filed']>=since],key=lambda t:-t['low'])}

def run(hook, today=None, fetch=fetch_bytes, send=deliver, state_path=STATE_PATH, max_pdfs=60, pause=0.5, sleep=time.sleep):
    today=today or dt.datetime.now(dt.timezone(dt.timedelta(hours=-5))).date()
    st=load_state(state_path); seen=st['seen']
    rep={'filings':0,'new':0,'scanned_paper':0,'read':0,'no_trades':0,'below_min':0,'posted':0,'errors':[]}
    years=[today.year]+([today.year-1] if today.month==1 and today.day<=LOOKBACK_DAYS+1 else [])
    rows=[]
    for y in years:
        try: rows+=[dict(r,year=y) for r in parse_index(fetch(INDEX%y))]
        except Exception as e: rep['errors'].append('index %d: %s'%(y,type(e).__name__))
    try: legis=legislator_map(fetch(LEGISLATORS).decode())
    except Exception as e: legis={}; rep['errors'].append('legislators: %s'%type(e).__name__)
    cutoff=today-dt.timedelta(days=LOOKBACK_DAYS)
    rows=[r for r in rows if r['filed']>=cutoff]; rep['filings']=len(rows)
    new=[r for r in sorted(rows,key=lambda r:(r['filed'],r['DocID'])) if r['DocID'] not in seen]; rep['new']=len(new)
    embeds=[]; done=[]; pending=[]; cards=[]
    import cardkit; pictures=cardkit.enabled()
    for r in new[:max_pdfs]:
        if not is_efiled(r['DocID']): rep['scanned_paper']+=1; done.append(r); continue
        url=PDF%(r['year'],r['DocID'])
        try: trades=parse_trades(pdf_text(fetch(url))); rep['read']+=1
        except Exception as e: rep['errors'].append('%s: %s'%(r['DocID'],type(e).__name__)); continue
        done.append(r)
        if not trades: rep['no_trades']+=1; continue
        if max(t['low'] for t in trades)<MIN_AMOUNT: rep['below_min']+=1; continue
        name,tag,party=member(r,legis); embeds.append(embed(r,trades,name,tag,party,url))
        cards.append((card_html(r,trades,name,tag,party),card_height(len(trades))) if pictures else None)
        pending+=[{'doc':r['DocID'],'filed':r['filed'].isoformat(),'member':name,'tag':tag,'party':party,'url':url,
                   'ticker':t['ticker'],'tx':t['tx'],'amount':t['amount'],'low':t['low'],'date':t['date'],'owner':t['owner'],'kind':t['kind']} for t in trades]
        if pause: sleep(pause)
    ok=True
    for i in range(0,len(embeds),9):
        ok=send(hook,message(embeds[i:i+9],cards[i:i+9] if pictures else None)) and ok
    if ok:
        rep['posted']=len(embeds)
        for r in done: seen[r['DocID']]=r['filed'].isoformat()
        st['posted']+=pending
        rep['tracked']=[{'id':'%s|%s|%s|%s'%(t['doc'],t['ticker'],t['date'],t['owner']),'ticker':t['ticker'],'posted':today.isoformat(),
                         'who':'%s (%s)'%(t['member'],t['tag']),'detail':t['amount'],'url':t['url']}
                        for t in pending if t['tx']=='Bought' and t.get('kind','ST')!='OP' and fresh(t.get('date'),t['filed'])]   # stock buys only (an option's price isn't the stock's)
    keep=(today-dt.timedelta(days=60)).isoformat(); st['seen']={k:v for k,v in seen.items() if v>=keep}
    recent=(today-dt.timedelta(days=120)).isoformat(); st['posted']=[t for t in st['posted'] if t['filed']>=recent]
    Path(state_path).parent.mkdir(parents=True,exist_ok=True); Path(state_path).write_text(json.dumps(st,indent=1,sort_keys=True))
    return rep

def fresh(trade_date, filed, days=FRESH_DAYS):
    """True when a buy was made at most `days` before it was filed. Late filings can list years of old trades (one
    Dec 2026 filing listed 1,710 buys back to 2019); timing those from today's price says nothing about the alert."""
    try: return (dt.date.fromisoformat(str(filed)[:10])-dt.date.fromisoformat(str(trade_date)[:10])).days<=days
    except (TypeError,ValueError): return False

def prune_stale(ledger, days=FRESH_DAYS):
    """Drops tracked buys that were already old when filed (id = doc|ticker|trade date|owner). Returns how many."""
    keep=[a for a in ledger['alerts'] if len(str(a.get('id','')).split('|'))<3 or fresh(a['id'].split('|')[2],a.get('posted'),days)]
    n=len(ledger['alerts'])-len(keep); ledger['alerts']=keep; return n

def track_backfill(state):
    """Stock buys already posted (kept 120 days in the state) for the track record; ids match run()'s, so nothing is added twice."""
    return [{'id':'%s|%s|%s|%s'%(t['doc'],t['ticker'],t['date'],t['owner']),'ticker':t['ticker'],'posted':t['filed'],
             'who':'%s (%s)'%(t['member'],t['tag']),'detail':t['amount'],'url':t['url']}
            for t in state.get('posted',[]) if t.get('tx')=='Bought' and t.get('kind','ST')!='OP' and t.get('doc') and fresh(t.get('date'),t['filed'])]

def sample(today):
    row={'filed':today,'StateDst':'TX00'}
    tr=[{'owner':'Spouse','asset':'Example Corp','ticker':'EXMP','kind':'ST','tx':'Bought','date':(today-dt.timedelta(days=20)).isoformat(),'notified':today.isoformat(),'amount':'$250,001 - $500,000','low':250001},
        {'owner':'Self','asset':'Sample Inc','ticker':'SMPL','kind':'ST','tx':'Sold','date':(today-dt.timedelta(days=18)).isoformat(),'notified':today.isoformat(),'amount':'$15,001 - $50,000','low':15001}]
    m=message([embed(row,tr,'Jane Example','R-TX00','R','https://disclosures-clerk.house.gov/')],[(card_html(row,tr,'Jane Example','R-TX00','R'),card_height(len(tr)))])
    m['embeds'][0]['title']='🧪 SAMPLE — '+m['embeds'][0]['title']
    m['content']='🧪 **Sample with a made-up member of Congress** — this is what real alerts look like.'
    return m

def main():
    mode=os.environ.get('MODE','run').strip() or 'run'; today=dt.datetime.now(dt.timezone(dt.timedelta(hours=-5))).date()
    if mode=='probe':
        rows=[r for r in parse_index(fetch_bytes(INDEX%today.year)) if is_efiled(r['DocID'])]
        rows.sort(key=lambda r:r['filed']); print('PTR rows',len(rows),'latest',rows[-1]['filed'] if rows else None)
        for r in rows[-4:]:
            text=pdf_text(fetch_bytes(PDF%(today.year,r['DocID'])))
            print('=====',r['DocID'],r.get('Last'),r['filed']); print(text[:2500]); print('PARSED',json.dumps(parse_trades(text))[:1500])
        return
    hook=os.environ.get('DISCORD_WEBHOOK_URL')
    if not hook: sys.exit('DISCORD_WEBHOOK_URL is not set (Settings → Secrets and variables → Actions)')
    if mode=='sample': ok=deliver(hook,sample(today)); print('sample delivered' if ok else 'sample failed'); sys.exit(0 if ok else 1)
    rep=run(hook,today); tracked=rep.pop('tracked',[]); print(json.dumps(rep))
    import track
    led=track.load(); pruned=prune_stale(led); added=track.add(led,tracked+track_backfill(load_state()))
    tr=track.daily(led,dt.datetime.now(dt.timezone.utc),os.environ.get('SCOREBOARD_WEBHOOK_URL') or hook,'📊 Congress buys: track record','Congress buy',
                   username=_who()['username'])
    track.save(led); print(json.dumps({'track_added':added,'track_pruned':pruned,**tr}))
    Path('recap.json').write_text(json.dumps(recap_data(load_state(),today),indent=1,sort_keys=True))
    if rep['errors'] and not rep['filings']: sys.exit('Could not read the House index: '+'; '.join(rep['errors'][:3]))
if __name__=='__main__': main()
