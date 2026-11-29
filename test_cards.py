import datetime as dt, json, os, unittest, urllib.error
import cardkit, congress as C

ROW={'filed':dt.date(2026,11,26),'StateDst':'CA11'}
TR=[{'owner':'Spouse','asset':'NVIDIA Corporation - Common Stock','ticker':'NVDA','kind':'ST','tx':'Bought','date':'2026-10-30','notified':'2026-11-02','amount':'$250,001 - $500,000','low':250001},
    {'owner':'Self','asset':'A&B <Co>','ticker':'AAPL','kind':'ST','tx':'Sold some','date':'2026-11-03','notified':'2026-11-03','amount':'$1,001 - $15,000','low':1001},
    {'owner':'Child','asset':'Microsoft Corporation','ticker':'MSFT','kind':'OP','tx':'Bought','date':'2026-11-04','notified':'2026-11-05','amount':'$15,001 - $50,000','low':15001},
    {'owner':'Self','asset':'Tesla Inc','ticker':'TSLA','kind':'ST','tx':'Sold','date':'2026-11-04','notified':'2026-11-05','amount':'$1,001 - $15,000','low':1001}]

class Card(unittest.TestCase):
    def test_content_order_and_escaping(self):
        h=C.card_html(ROW,TR,'Nancy Example','D-CA11','D')
        for s in ('$250K–$500K','Nancy Example','D-CA11','4 trades in this filing · 1 more not shown','BOUGHT NVDA','BY SPOUSE · NVIDIA CORPORATION','BOUGHT MSFT OPTION',
                  'SOLD SOME AAPL','A&amp;B &lt;CO&gt;','traded Oct 30','Disclosed 27 days after the trade','CONGRESS TRADES'): self.assertIn(s,h)
        self.assertNotIn('TSLA</div>',h); self.assertNotIn('<CO>',h)
        self.assertLess(h.index('BOUGHT NVDA'),h.index('BOUGHT MSFT'))
    def test_party_tint_and_late_flag(self):
        self.assertIn(cardkit.shade('#b91c1c',.55),C.card_html(ROW,TR[:1],'X','R-TX07','R'))
        late=dict(TR[0],date='2026-09-01'); self.assertIn('late, the limit is 45',C.card_html(ROW,[late],'X','D-CA11','D'))
    def test_height_grows_with_trades(self):
        self.assertLess(C.card_height(1),C.card_height(3)); self.assertEqual(C.card_height(3),C.card_height(8))
    @unittest.skipUnless(cardkit.chrome(),'needs Chrome (present on GitHub runners)')
    def test_real_render(self):
        p=cardkit.render(C.card_html(ROW,TR,'Nancy Example','D-CA11','D'),'t.png',C.card_height(len(TR)))
        self.assertTrue(p); self.assertEqual(open(p,'rb').read(4),b'\x89PNG')

class Deliver(unittest.TestCase):
    def setUp(self): self.old=os.environ.get('DISCORD_PICK_IMAGES'); os.environ['DISCORD_PICK_IMAGES']='on'; self.reqs=[]
    def tearDown(self):
        if self.old is None: os.environ.pop('DISCORD_PICK_IMAGES',None)
        else: os.environ['DISCORD_PICK_IMAGES']=self.old
    def opener(self, fail_multipart=False):
        test=self
        class R:
            status=200
            def __enter__(s): return s
            def __exit__(s,*a): return False
        def op(req,timeout):
            test.reqs.append(req)
            if fail_multipart and req.headers.get('Content-type','').startswith('multipart'): raise urllib.error.HTTPError(req.full_url,413,'big',{},None)
            return R()
        return op
    def fake(self, page, name, height=None):
        import tempfile, pathlib
        p=pathlib.Path(tempfile.mkdtemp(),name); p.write_bytes(b'\x89PNG'+b'0'*2000); return str(p)
    def msg(self): return C.message([C.embed(ROW,TR,'N','D-CA11','D','https://x')],[(C.card_html(ROW,TR,'N','D-CA11','D'),C.card_height(4))])

    def test_multipart_with_card(self):
        self.assertTrue(C.deliver('https://d/api/webhooks/1/t',self.msg(),self.opener(),lambda s:None,render=self.fake))
        q=self.reqs[0]; self.assertTrue(q.headers['Content-type'].startswith('multipart/form-data'))
        self.assertIn(b'attachment://congress-0.png',q.data); self.assertNotIn(b'_cards',q.data)
    def test_fallbacks(self):
        self.assertTrue(C.deliver('https://d/api/webhooks/1/t',self.msg(),self.opener(True),lambda s:None,attempts=1,render=self.fake))
        last=json.loads(self.reqs[-1].data); self.assertNotIn('image',last['embeds'][0]); self.assertNotIn('_cards',last)
        self.reqs=[]
        self.assertTrue(C.deliver('https://d/api/webhooks/1/t',self.msg(),self.opener(),lambda s:None,render=lambda p,n,h=None:None))
        self.assertEqual(self.reqs[0].headers['Content-type'],'application/json')
    def test_off_sends_plain_json(self):
        os.environ['DISCORD_PICK_IMAGES']='off'
        self.assertTrue(C.deliver('https://d/api/webhooks/1/t',self.msg(),self.opener(),lambda s:None,render=self.fake))
        self.assertEqual(self.reqs[0].headers['Content-type'],'application/json')
    def test_sample_has_card(self): self.assertIn('_cards',C.sample(dt.date(2026,11,26)))

if __name__=='__main__': unittest.main()
