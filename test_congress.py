import unittest, datetime as dt, io, json, zipfile, tempfile
from pathlib import Path
import congress as C

PTR='''Clerk of the House of Representatives • Legislative Resource Center • B81 Cannon Building • Washington, DC 20515
F I
Name: Hon. Jane Example
Status: Member
State/District:TX07
T
ID Owner Asset Transaction
Type
Date Notification
Date
Amount Cap.
Gains >
$200?
SP NVIDIA Corporation - Common Stock
(NVDA) [ST]
P 10/30/2026 11/02/2026 $250,001 -
$500,000
F S : New
S O : Brokerage Account
D : Purchased shares.
Apple Inc. - Common Stock (AAPL)
[ST]
S (partial) 11/03/2026 11/03/2026 $1,001 - $15,000
F S : New
JT US Treasury Bill [GS] P 11/01/2026 11/01/2026 $15,001 - $50,000
DC Microsoft Corporation (MSFT) [OP] P 11/04/2026 11/05/2026 $15,001 - $50,000
F S : New
D : Call options; Strike price $500.
* For the complete list of asset type abbreviations, please visit https://fd.house.gov/reference/asset-type-codes.aspx.
'''
REAL='''ID Owner Asset Transaction
Type
Date Notification
Date
Amount Cap.
Gains >
$200?
SP NVIDIA Corporation - Common Stock
(NVDA) [ST]
S (partial) 10/27/2026 11/13/2026 $1,001 - $15,000
F      S     : New
S          O : Schwab Brokerage Account
US Bancorp Del DEPOSITARY SH S G (USB$N) [ST] S 10/29/2026 10/29/2026 $1,001 - $15,000
F      S     : New
JT ROYAL BK CDA MTN ZERO CPN 0.00000% 01/10/2031 [CS] S 10/27/2026 11/19/2026 $250,001 - $500,000
* For the complete list of asset type abbreviations, please visit https://fd.house.gov/reference/asset-type-codes.aspx.
'''
TODAY=dt.date(2026,11,27)

def index_zip(rows):
    head='Prefix\tLast\tFirst\tSuffix\tFilingType\tStateDst\tYear\tFilingDate\tDocID'
    body='\n'.join('\t'.join(r) for r in rows)
    b=io.BytesIO(); z=zipfile.ZipFile(b,'w'); z.writestr('2026FD.txt',head+'\n'+body); z.writestr('2026FD.xml','<x/>'); z.close(); return b.getvalue()

ROWS=[['Hon.','Example','Jane','','P','TX07','2026','11/25/2026','20034784'],
      ['Hon.','Paper','Pat','','P','OH01','2026','11/26/2026','9116142'],
      ['Hon.','Annual','Al','','O','CA12','2026','11/26/2026','10070000'],
      ['Hon.','Old','Ollie','','P','NY01','2026','10/01/2026','20030000']]
LEGIS=json.dumps([{'name':{'first':'Jane','last':'Example','official_full':'Jane Q. Example'},'terms':[{'type':'rep','state':'TX','party':'Republican','district':7}]}])

class Parse(unittest.TestCase):
    def test_trades(self):
        t=C.parse_trades(PTR)
        self.assertEqual([(x['ticker'],x['tx'],x['owner'],x['low']) for x in t],
                         [('NVDA','Bought','Spouse',250001),('AAPL','Sold some','Self',1001),('MSFT','Bought','Child',15001)])
        self.assertEqual(t[0]['amount'],'$250,001 - $500,000'); self.assertEqual(t[2]['kind'],'OP'); self.assertEqual(t[0]['date'],'2026-10-30')
    def test_real_filing_layout(self):
        self.assertEqual([(t['ticker'],t['tx'],t['owner']) for t in C.parse_trades(REAL)],[('NVDA','Sold some','Spouse'),('USB$N','Sold','Self')])
    def test_index_keeps_ptrs(self):
        rows=C.parse_index(index_zip(ROWS)); self.assertEqual([r['DocID'] for r in rows],['20034784','9116142','20030000'])
    def test_efiled(self): self.assertTrue(C.is_efiled('20034784')); self.assertFalse(C.is_efiled('9116142'))
    def test_money(self):
        self.assertEqual(C.money('$250,001 - $500,000'),'$250K–$500K'); self.assertEqual(C.money('$1,000,001 - $5,000,000'),'$1M–$5M'); self.assertEqual(C.money('Over $50,000,000'),'over $50M')
    def test_member_party(self):
        self.assertEqual(C.member({'First':'Jane','Last':'Example','StateDst':'TX07'},C.legislator_map(LEGIS)),('Jane Q. Example','R-TX07','R'))
        self.assertEqual(C.member({'First':'Pat','Last':'Nobody','StateDst':'OH01'},{}),('Pat Nobody','OH01',None))

class Run(unittest.TestCase):
    def setUp(self): self.d=tempfile.TemporaryDirectory(); self.p=Path(self.d.name,'s.json'); self.sent=[]
    def tearDown(self): self.d.cleanup()
    def fetch(self,url):
        if url.endswith('FD.zip'): return index_zip(ROWS)
        if 'legislators' in url: return LEGIS.encode()
        return b'pdf'
    def send(self,h,m): self.sent.append(m); return True
    def go(self): 
        orig=C.pdf_text; C.pdf_text=lambda b:PTR
        try: return C.run('H',TODAY,self.fetch,self.send,self.p,pause=0)
        finally: C.pdf_text=orig
    def test_posts_once(self):
        r=self.go(); self.assertEqual((r['filings'],r['new'],r['scanned_paper'],r['posted']),(2,2,1,1))
        e=self.sent[0]['embeds']; self.assertEqual(e[0]['title'],'🏛️ CONGRESS TRADE · Jane Q. Example (R-TX07)')
        d=e[0]['description']; self.assertTrue(d.startswith('🟢 **Bought NVDA** — $250K–$500K · traded Oct 30 (Spouse)'),d)
        self.assertIn('🔴 **Sold some AAPL** — $1K–$15K',d); self.assertIn('MSFT** option',d); self.assertIn('🔥',d); self.assertIn('⏱️ Disclosed 26 days',d)
        self.assertIn('How to read this',e[-1]['description'])
        self.assertEqual(self.go()['posted'],0); self.assertEqual(len(self.sent),1)
        r=C.recap_data(C.load_state(self.p),TODAY)['trades']; self.assertEqual([(t['ticker'],t['member'],t['tag']) for t in r][:1],[('NVDA','Jane Q. Example','R-TX07')]); self.assertEqual(len(r),3)
    def test_old_state_format(self):
        self.p.write_text(json.dumps({'20034784':'2026-11-25'})); self.assertEqual(self.go()['new'],1)
    def test_small_filings_skipped(self):
        orig=C.MIN_AMOUNT; C.MIN_AMOUNT=10**9
        try: r=self.go()
        finally: C.MIN_AMOUNT=orig
        self.assertEqual((r['posted'],r['below_min']),(0,1)); self.assertEqual(self.sent,[])
    def test_failed_send_retries_next_time(self):
        self.send=lambda h,m: False; self.assertEqual(self.go()['posted'],0)
        self.send=lambda h,m: self.sent.append(m) or True; self.assertEqual(self.go()['posted'],1)
    def test_track_record_gets_stock_buys_only(self):
        r=self.go(); ids=[a['ticker'] for a in r['tracked']]
        self.assertEqual(ids,['NVDA'])                              # AAPL was sold, MSFT was an option
        self.assertEqual(r['tracked'][0]['posted'],TODAY.isoformat()); self.assertIn('Jane Q. Example (R-TX07)',r['tracked'][0]['who'])
        back=C.track_backfill(C.load_state(self.p)); self.assertEqual([b['id'] for b in back],[a['id'] for a in r['tracked']])   # same ids: never added twice
    def test_sample(self): self.assertTrue(C.sample(TODAY)['embeds'][0]['title'].startswith('🧪 SAMPLE'))

if __name__=='__main__': unittest.main()


class FreshBuys(unittest.TestCase):
    def test_fresh_is_within_45_days_of_filing(self):
        self.assertTrue(C.fresh('2026-11-06','2026-12-21')); self.assertFalse(C.fresh('2026-11-05','2026-12-21'))
        self.assertFalse(C.fresh('2019-08-01','2026-12-23')); self.assertFalse(C.fresh(None,'2026-12-23'))
    def test_old_buys_in_a_late_filing_are_not_tracked(self):
        st={'posted':[{'doc':'1','filed':'2026-12-23','member':'A','tag':'X','url':'u','ticker':'AAPL','tx':'Bought','amount':'$1','date':'2023-02-01','owner':'Self'},
                      {'doc':'1','filed':'2026-12-23','member':'A','tag':'X','url':'u','ticker':'MSFT','tx':'Bought','amount':'$1','date':'2026-12-01','owner':'Self'}]}
        self.assertEqual([b['ticker'] for b in C.track_backfill(st)],['MSFT'])
    def test_prune_stale_drops_old_tracked_buys(self):
        led={'alerts':[{'id':'1|AAPL|2023-02-01|Self','posted':'2026-12-23'},{'id':'1|MSFT|2026-12-01|Self','posted':'2026-12-23'},{'id':'odd','posted':'2026-12-23'}]}
        self.assertEqual(C.prune_stale(led),1); self.assertEqual([a['id'] for a in led['alerts']],['1|MSFT|2026-12-01|Self','odd'])

class WhyLine(unittest.TestCase):
    def test_fresh_and_late(self):
        import congress as C
        self.assertIn('only 3 days late', C.why_line(3))
        self.assertIn('30 days after the trade, so the price may already have moved', C.why_line(30))
        self.assertTrue(C.why_line(1).startswith('💡 **Why it matters:**'))
