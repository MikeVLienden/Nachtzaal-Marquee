import unittest
import urllib.error
from types import SimpleNamespace

from app.quality import Identity, Video, Choice, choose, identities, matches, media_video, resolve, same_video


def stream(w,h,rate,typ='SDR',codec='hevc'):
    return {'Type':'Video','Width':w,'Height':h,'BitRate':rate,'BitDepth':10,'VideoRangeType':typ,'Codec':codec}


def version(v,w,h,rate,typ='SDR',protocol='File',supports=True):
    return {'Id':v,'Protocol':protocol,'SupportsDirectPlay':supports,'MediaStreams':[stream(w,h,rate,typ)]}


def movie(pid='tt1234567',**more):
    out={'Type':'Movie','Name':'Een film','ProviderIds':{'Imdb':pid},'RunTimeTicks':60000000000}
    out.update(more)
    return out


def plex_movie(pid='tt1234567',**more):
    out={'type':'movie','title':'Een film','Guid':[{'id':'imdb://'+pid}],'duration':6000000,
         'Media':[{'width':3840,'height':2160,'bitrate':40000,'videoCodec':'hevc',
                   'Part':[{'key':'/library/parts/4/a.mkv','Stream':[{'streamType':1,'codec':'hevc','colorTrc':'smpte2084','bitDepth':10}]}]}]}
    out.update(more)
    return out


class Fixture:
    def __init__(self,kind,details,versions=None,rows=None,children=None):
        self.details=details;self.versions=versions or {};self.children_rows=children or {}
        self.snap={'library':rows or [],'resume':[]};self.kind=kind;self.c=self;self.actions=[]
    def detail(self,id,**k):
        self.actions.append(('detail',id));v=self.details[id]
        if isinstance(v,Exception):raise v
        return v
    detail_native=detail
    def playback_sources(self,id,**k):
        self.actions.append(('playback-info-only',id));return 'session-'+id,self.versions[id]
    def children(self,id,**k):
        self.actions.append(('children',id));return self.children_rows[id]


class SelectionTests(unittest.TestCase):
    def test_strict_ids_and_titles(self):
        self.assertTrue(matches(identities(['tmdb://123','imdb://tt0123456']),identities(['imdb://tt0123456'])))
        self.assertFalse(matches({'imdb':'tt123','tmdb':'123'},{'imdb':'tt123','tmdb':'124'}))
        self.assertFalse(identities(['imdb://tt123','imdb://tt456','fake://mine']))
        a=Identity('episode',{},'The Betrayal',2,3,'show',22000,0,'')
        b=Identity('episode',{},'The Betrayal',2,3,'show',22000,0,'')
        self.assertFalse(same_video(a,b))
        self.assertTrue(same_video(a,b,True))
        self.assertFalse(same_video(a,Identity('episode',{},'Episode 3',2,3,'show',22000,0,''),True))
        other=Identity('episode',{},'The Betrayal',2,4,'show',22000,0,'')
        self.assertFalse(same_video(a,other,True))
        self.assertFalse(same_video(Identity('episode',{},'Aflevering 3',2,3,'show',22000,0,''),Identity('episode',{},'Aflevering 3',2,3,'show',22000,0,''),True))

    def test_one_jellyfin_title_uses_best_supported_original_instead_of_first(self):
        j=Fixture('jellyfin',{'1':movie()}, {'1':[version('hd',1920,1080,18000000),version('8k',7680,4320,90000000),
            version('dv',3840,2160,88000000,'DOVI'),version('no-direct',3840,2160,88000000,'HDR10',supports=False),
            version('remote',3840,2160,94000000,'HDR10',protocol='Rtmp'),version('sdr',3840,2160,30000000),
            version('hdr',3840,2160,22000000,'HDR10')]})
        c,_,_=resolve({'jellyfin':j},'jellyfin','1','jellyfin')
        self.assertEqual((c.version_id,c.video.hdr,c.session),('hdr','HDR10','session-1'))
        self.assertEqual(j.actions,[('detail','1'),('playback-info-only','1')])

    def test_source_pref_does_not_overrule_quality_and_resume_uses_real_copy(self):
        j=Fixture('jellyfin',{'1':movie(UserData={'PlaybackPositionTicks':1234560000})},{'1':[version('hd',1920,1080,7000000)]})
        p=Fixture('plex',{'7':plex_movie()},rows=[{'id':'p_7','type':'Movie','guids':['imdb://tt1234567']}])
        c,name,resume=resolve({'jellyfin':j,'plex':p},'jellyfin','1','jellyfin')
        self.assertEqual((c.provider,c.id,c.route,name,resume),('plex','7','/library/parts/4/a.mkv','Een film',123456))
        self.assertIn('Plex · 4K · HDR10 · 10-bit', c.video.label('plex'))
        self.assertEqual(p.actions,[('detail','7')])

    def test_wrong_version_claims_do_not_switch_edition_or_different_title(self):
        for pp in [plex_movie('tt7654321'),plex_movie(editionTitle='Director’s Cut'),plex_movie(duration=6300000)]:
            p=Fixture('plex',{'7':pp},rows=[{'id':'p_7','type':'Movie','guids':['imdb://tt1234567']}])
            j=Fixture('jellyfin',{'1':movie()},{'1':[version('hd',1920,1080,7000000)]})
            selected,_,_=resolve({'jellyfin':j,'plex':p},'jellyfin','1','jellyfin',('p_7',))
            self.assertEqual(selected.provider,'jellyfin')

    def test_tv_copy_discovery_via_series_identity_and_season_then_episode(self):
        j_ep={'Type':'Episode','Name':'The Betrayal','SeriesId':'js','ParentIndexNumber':2,'IndexNumber':3,'RunTimeTicks':24000000000}
        p_ep={'type':'episode','title':'The Betrayal','grandparentRatingKey':'ps','parentIndex':2,'index':3,'duration':2400000,
              'Media':plex_movie()['Media']}
        j=Fixture('jellyfin',{'je':j_ep,'js':{'Type':'Series','ProviderIds':{'Tvdb':'23456'}}},
                  {'je':[version('je1',1920,1080,8000000)]})
        p=Fixture('plex',{'pe':p_ep,'ps':{'type':'show','Guid':[{'id':'tvdb://23456'}]}},
                  rows=[{'id':'p_ps','type':'Series','guids':['tvdb://23456']}],
                  children={'ps':[{'id':'p_pseason','type':'Season','season':2}],
                            'pseason':[{'id':'p_pe','type':'Episode','episode':3}]})
        selected,_,_=resolve({'jellyfin':j,'plex':p},'jellyfin','je','jellyfin')
        self.assertEqual(selected.id,'pe')
        p.details['pe']['index']=4
        selected,_,_=resolve({'jellyfin':j,'plex':p},'jellyfin','je','jellyfin')
        self.assertEqual(selected.id,'je')

    def test_optional_provider_failure_leaves_selected_source_playable(self):
        p=Fixture('plex',{'7':urllib.error.HTTPError('localhost',404,'gone',{},None)},rows=[{'id':'p_7','type':'Movie','guids':['imdb://tt1234567']}])
        j=Fixture('jellyfin',{'1':movie()},{'1':[version('hd',1920,1080,7000000)]})
        selected,_,_=resolve({'jellyfin':j,'plex':p},'jellyfin','1','plex')
        self.assertEqual(selected.provider,'jellyfin')

    def test_hdr_fallback_and_same_codec_bitrate(self):
        ps={'streamType':'1','codec':'hevc','DOVIPresent':1,'DOVIProfile':5,'DOVIBLPresent':1,'colorTrc':'smpte2084'}
        self.assertFalse(media_video('plex',{'width':3840,'height':2160},[ps]).usable())
        ps.update(DOVIProfile=8,DOVIBLCompatID=1)
        hybrid=media_video('plex',{'width':3840,'height':2160},[ps])
        self.assertTrue(hybrid.usable());self.assertEqual(hybrid.hdr,'HDR10')
        self.assertTrue(media_video('jellyfin',{},[stream(3840,2160,20000000,'DOVIWithHDR10')]).usable())
        ident=Identity('movie',{},'Test',None,None,'',0,0,'')
        def ch(provider,rate,codec='hevc'):
            return Choice(provider,'1',ident,Video(3840,2160,codec,10,rate,'SDR'),'',())
        self.assertEqual(choose([ch('jellyfin',10),ch('plex',20)],'jellyfin').provider,'plex')
        self.assertEqual(choose([ch('jellyfin',20),ch('plex',20)],'jellyfin').provider,'jellyfin')
        self.assertEqual(choose([ch('jellyfin',10),ch('plex',40,'h264')],'jellyfin').provider,'jellyfin')

    def test_known_unsupported_codec_is_rejected_and_aliases_share_a_bitrate_lane(self):
        ident=Identity('movie',{},'Test',None,None,'',0,0,'')
        def ch(provider,codec,rate,width=3840,height=2160):
            return Choice(provider,'1',ident,Video(width,height,codec,10,rate,'SDR'),'',())
        unsupported=ch('plex','mpeg1video',50_000_000)
        playable=ch('jellyfin','h264',8_000_000,1920,1080)
        self.assertFalse(unsupported.video.usable())
        self.assertEqual(choose([unsupported,playable],'plex'),playable)
        self.assertTrue(ch('plex','',1).video.usable())
        self.assertEqual(choose([ch('plex','hevc',40_000_000),ch('jellyfin','h265',10_000_000)],
                                'jellyfin').provider,'plex')

if __name__=='__main__':unittest.main()
