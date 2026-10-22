"""Synthetic price transport regressions. Never contacts a provider or real books."""
import threading
import time
import pandas as pd
import pytest
import yf_session as yfs
import portfolio_state as state

@pytest.fixture(autouse=True)
def transport(tmp_path, monkeypatch):
    monkeypatch.setattr(yfs, '_CACHE_DIR', tmp_path/'bars')
    monkeypatch.setattr(yfs, '_DOWNLOAD_LOCK', threading.Lock())
    monkeypatch.setattr(yfs, '_DOWNLOAD_STUCK', threading.Event())
    monkeypatch.setattr(yfs, '_DOWNLOAD_STATE_LOCK', threading.Lock(), raising=False)

def frame():
    return pd.DataFrame({'Close':[10.,11.]}, index=pd.date_range('2026-10-07',periods=2))

def test_position_prices_cannot_overlap_cached_download(monkeypatch):
    entered=threading.Event();second=threading.Event();release=threading.Event()
    active=0;peak=0;guard=threading.Lock();results={}
    def provider(tickers, **kwargs):
        nonlocal active,peak
        with guard:active+=1;peak=max(peak,active)
        if tickers=='AAA':entered.set();assert release.wait(3)
        else:second.set()
        with guard:active-=1
        return frame()
    monkeypatch.setattr(yfs.yf,'download',provider)
    a=threading.Thread(target=lambda:results.update(cache=yfs.cached_download('AAA',period='3mo')))
    b=threading.Thread(target=lambda:results.update(prices=state.fetch_prices_batch(['BBB'])))
    a.start();assert entered.wait(1);b.start()
    try:assert not second.wait(.15),'position pricing bypassed the shared transport lock'
    finally:release.set();a.join(3);b.join(3)
    assert not a.is_alive() and not b.is_alive()
    assert peak==1
    assert results['prices'][0]=={'BBB':11.} and results['prices'][1]==[]

def test_quarantined_download_also_blocks_position_prices(monkeypatch):
    monkeypatch.setattr(yfs,'_CACHED_DOWNLOAD_TIMEOUT_SECONDS',.02)
    release=threading.Event();done=threading.Event();calls=[]
    def provider(tickers, **kwargs):
        calls.append(tickers)
        if tickers=='AAA':assert release.wait(3)
        return frame()
    monkeypatch.setattr(yfs.yf,'download',provider)
    try:
        assert yfs.cached_download('AAA',period='3mo').empty
        prices,failures,_,_=state.fetch_prices_batch(['BBB'])
        assert prices=={} and failures==['BBB']
        assert calls==['AAA']
    finally:
        release.set()
        deadline=time.monotonic()+3
        while yfs._DOWNLOAD_STUCK.is_set() and time.monotonic()<deadline:time.sleep(.005)
        assert not yfs._DOWNLOAD_STUCK.is_set()

def test_admission_wait_has_a_deadline(monkeypatch):
    called=[];result={}
    monkeypatch.setattr(yfs.yf,'download',lambda *a,**k:called.append(a) or frame())
    yfs._DOWNLOAD_LOCK.acquire()
    t=threading.Thread(target=lambda:result.update(df=yfs.uncached_download('BBB',timeout_s=.05)))
    t.start()
    try:
        t.join(.3)
        assert not t.is_alive(),'waiting for another price request exceeded the caller deadline'
        assert result['df'].empty and not called
    finally:yfs._DOWNLOAD_LOCK.release();t.join(3)

def test_completed_transport_cannot_leave_quarantine_latched(monkeypatch):
    # A worker can still be alive during interpreter/thread teardown after the
    # provider returned and its finally block released transport ownership.
    class FinishingThread:
        def __init__(self,target,**kwargs):self.target=target
        def start(self):self.target()
        def join(self,timeout=None):pass
        def is_alive(self):return True
    monkeypatch.setattr(yfs.threading,'Thread',FinishingThread)
    monkeypatch.setattr(yfs.yf,'download',lambda *a,**k:frame())
    result=yfs.uncached_download('AAA',timeout_s=.05)
    assert not result.empty
    assert not yfs._DOWNLOAD_STUCK.is_set()


def test_dashboard_benchmark_cannot_overlap_cached_download(monkeypatch):
    from analytics import PortfolioAnalytics
    analytics=PortfolioAnalytics.__new__(PortfolioAnalytics)
    analytics.config={'benchmark_symbol':'BENCH','fallback_benchmark':'FALL'}
    entered=threading.Event();second=threading.Event();release=threading.Event();calls=[];results={}
    def provider(tickers, **kwargs):
        calls.append((tickers,kwargs))
        if tickers=='AAA':entered.set();assert release.wait(3)
        else:second.set()
        return frame()
    monkeypatch.setattr(yfs.yf,'download',provider)
    a=threading.Thread(target=lambda:results.update(cache=yfs.cached_download('AAA',period='3mo')))
    b=threading.Thread(target=lambda:results.update(benchmark=analytics.fetch_benchmark_data('2026-01-01','2026-10-01')))
    a.start();assert entered.wait(1);b.start()
    try:assert not second.wait(.15),'dashboard benchmark bypassed shared transport ownership'
    finally:release.set();a.join(3);b.join(3)
    assert not a.is_alive() and not b.is_alive()
    assert not results['benchmark'].empty
    request=next(kw for ticker,kw in calls if ticker=='BENCH')
    assert request.get('period') is None and request['start']=='2026-01-01' and request['end']=='2026-10-01'
