"""Deterministic offline tests; no live streams, no network, no account data."""
from pathlib import Path
import json,time
def run():
    report={}
    try:
        from ..src import energy_core as c
        from PySide6.QtWidgets import QApplication,QWidget
        from ddm import plugins as api
        import importlib.util,sys
        from types import SimpleNamespace as N
        e=c.Engine();t=10000.
        state={'101':('Small',True,'已连接'),'202':('Large',True,'已连接'),'303':('Unknown',False,'未监听')}
        e.sync(state,t)
        for i in range(120):
            now=t+i
            if i%5==0:e.ingest('101',{'kind':'danmaku','text':'平时聊天'},now)
            for k in range(2):e.ingest('202',{'kind':'danmaku','text':'正常聊天'},now+.01*k)
            e.tick(now)
        assert not e.events,[(x['room'],x['count']) for x in e.events]
        # Sudden 4x+ activity in the small room should outrank a larger steady room.
        for i in range(120,140):
            now=t+i
            for k in range(2):e.ingest('101',{'kind':'danmaku','text':'boss打死了 好强'},now+.01*k)
            for k in range(2):e.ingest('202',{'kind':'danmaku','text':'正常聊天'},now+.01*k)
            e.tick(now)
        assert len(e.events)==1 and e.events[0]['room']=='101',list(e.events)
        assert e.events[0]['summary'].startswith('「boss打死了 好强」')
        assert e.events[0]['category']=='游戏战况'
        assert e.metrics[0]['room']=='101'
        assert e.metrics[0]['score']>next(m['score'] for m in e.metrics if m['room']=='202')
        # Filters, privacy and duplicate event IDs.
        r=e.rooms['101'];before=sum(v[0] for v in r.buckets.values())
        e.ingest('101',{'kind':'gift','text':'gift'},t+140)
        e.ingest('101',{'kind':'danmaku','self_sent':True,'text':'mine'},t+140)
        e.ingest('101',{'kind':'danmaku','message_id':'one','text':'email a@example.com https://example.com @someone 12345678901'},t+140)
        e.ingest('101',{'kind':'danmaku','message_id':'one','text':'duplicate'},t+140)
        assert sum(v[0] for v in r.buckets.values())==before+1
        s=r.samples[-1][1];assert '@' not in s and 'example.com' not in s and '12345678901' not in s,s
        assert c.clean('哈哈哈 666666666')=='哈哈哈 66666666'
        assert c.clean('  Test+tag@example.org  @某人-1  HTTPS://example.org/a WWW.test.org  ') == '[邮箱] [提及] [链接] [链接]'
        assert c.clean('１２３４５６７\t123456\n888888888') == '[数字] 123456 88888888'
        assert c.clean(None) == '' and c.clean('哈' * 150) == '哈' * 140
        unknown=next(m for m in e.metrics if m['room']=='303');assert not unknown['connected'] and unknown['score']==0
        prior=e.events[0]
        e.sync({'101':('Small',False,'未监听'),'202':('Large',True,'已连接')},t+141)
        e.tick(t+141);assert not e.rooms['101'].samples
        e.tick(t+750);assert not e.events
        # Startup batch must not trigger high energy in the first second.
        cold=c.Engine();cold.sync({'1':('Cold',True,'已连接')},0)
        for i in range(100):cold.ingest('1',{'text':'哈哈哈'},1)
        assert not cold.tick(1);assert not cold.tick(32)
        # 200-room synthetic performance test (no connections).
        sim=c.Engine();sim.sync({str(i):(str(i),True,'online') for i in range(200)},1000)
        for r in sim.rooms.values():r.buckets={i:[2,1] for i in range(1000,1300)}
        perf=[]
        for i in range(10):
            start=time.perf_counter();sim.tick(1300+i);perf.append((time.perf_counter()-start)*1000)
        assert len(sim.metrics)==200
        # Real CE loader import and Qt dashboard with mock host.
        p=Path(__file__).resolve().parents[1]/'plugin.py'
        spec=importlib.util.spec_from_file_location('ddm_plugin_high_energy_validation',p)
        mod=importlib.util.module_from_spec(spec);sys.modules[spec.name]=mod;spec.loader.exec_module(mod)
        assert isinstance(mod.plugin,api.Plugin)
        app=QApplication.instance() or QApplication([])
        class Host(QWidget):
            def __init__(self):
                super().__init__();self._danmaku_clients={'101':object(),'202':object()};self._danmaku_status={'101':'已连接','202':'连接中'}
                self.resize(640,360)
                self.empty=QWidget(self);self.empty.room={};self.empty.setGeometry(0,0,200,180)
                self.tile=QWidget(self);self.tile.room={'room_id':'101','uname':'Small'};self.tile.setGeometry(200,0,200,180)
                self.wall=N(tiles=[self.tile,self.empty]);self.sidebar=N(rooms=lambda:[])
                self.hidden=QWidget(self);self.hidden.room={'room_id':'303','uname':'Hidden'};self.wall.tiles.append(self.hidden)
                self.hidden.hide()
                self.show();app.processEvents()
            def _tile_of(self,rid):return self.tile if rid=='101' else None
        class Context:
            def __init__(self):self.window=Host();self.settings={};self.notifications=[]
            def setting(self,k,d=None):return self.settings.get(k,d)
            def set_setting(self,k,v):self.settings[k]=v
            def register_workspace_control(self,*a,**k):return True
            def unregister_workspace_control(self,*a):pass
            def log(self,*a):pass
            def notify(self,*a,**k):self.notifications.append(a);self.callback=k.get("on_click")
        h=mod.HighEnergyPlugin();context=Context();h.on_load(context);h.timer.stop()
        h.tick();assert h.engine.rooms['101'].connected and '202' not in h.engine.rooms
        h.set_scope('all')
        assert '202' in h.engine.rooms
        h.set_scope('wall')
        for i in range(6):h.on_event(api.EVENT_DANMAKU,{'room_id':'101','message':{'kind':'danmaku','text':'测试'}})
        h.engine.tick();assert h.engine.metrics[0]['count']==6
        ev=dict(prior,room='101',time=time.time(),name='Small');h.engine.events.append(ev)
        # A platform snapshot is not a burst. A stale cache must not fall
        # through to the old private replay method.
        h.engine.ingest('stale',dict(text='history',history=True))
        assert 'stale' not in h.engine.rooms
        from types import SimpleNamespace as Service
        def changed(tile,action='status',**kwargs):
            if action=='status':return dict(ranges=((ev['time']-40,ev['time']+1),),cache_id=7)
            assert action=='seek' and kwargs==dict(at=ev['time']-30,cache_id=7)
            raise RuntimeError('changed session')
        service=Service(supports=lambda k:k=='replay',wall=Service(find=lambda _:dict(room_id='101'),replay=changed))
        assert not mod.replay_marker(context.window,ev,service)[0]
        h.show_panel();app.processEvents();assert h.panel.events.rowCount()==1
        assert '游戏战况' in h.panel.details.toPlainText()
        assert h.panel.details.toPlainText().startswith(ev['summary'])
        assert '喝彩×' in h.panel.details.toPlainText()
        assert h.panel.events.item(0,4).text()==ev['summary']
        assert h.panel.events.item(0,4).font().bold()
        assert h.panel.settings_box.isHidden() and h.panel.scope.isVisible()
        h.panel.settings_btn.click()
        assert h.panel.position.isVisible() and h.panel.ratio.isVisible()
        h.panel.settings_btn.click()
        assert h.panel.settings_box.isHidden()
        assert h.panel.actions['play'].property('role')=='primary'
        assert all(not b.icon().isNull() for b in h.panel.actions.values())
        assert not h.panel.save_button.isEnabled()
        context.window.settings={'recording_replay_enabled':False}
        context.window._ddm_audio_v1=N(available=lambda rid:True,parts=lambda rid:[dict(start=ev['time']-1,end=ev['time']+1)],export=lambda *args:None)
        h.panel.render()
        assert h.panel.save_button.isEnabled() and not h.panel.actions['play'].isEnabled()
        audio=context.window._ddm_audio_v1
        audio.recent=lambda rid:rid=='202'
        audio.enabled=True
        assert not h.can_audio()
        audio.follow_candidates=lambda limit:[]
        h.set_scope('audio')
        assert h.can_audio() and h.accepts_extra('202') and not h.accepts_extra('303')
        assert 'VUP' not in h.audio_reason()
        h.set_scope('wall')
        del context.window._ddm_audio_v1
        context.window.settings={}
        # Actual cache only: no cache -> no call, timestamp mapping and seek with synthetic clip metadata.
        assert mod.replay_marker(context.window,ev)[0] is False
        now=ev['time'];snap=N(clips=[N(captured_until=now+5,duration=60.)],offsets=[0.],start=0.)
        positions=[];view=N(snapshot=snap,seek=lambda p:positions.append(p))
        context.window.wall_replay=N(sources={'101':object()},_reviews={'101':view},_timeline=lambda *a:snap)
        ok,_=mod.replay_marker(context.window,ev);assert ok and positions==[25],positions
        assert mod.timeline_position(snap,now-70) is None
        assert context.window._high_energy_radar_snapshot()['101']['count']==6
        # Real Qt child overlay in packaged runtime; no media or stream access.
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage,QPainter
        tile=context.window.tile;high=h.highlights
        assert mod.wall_target(context.window,'101')[1]=='画面墙第2格'
        assert mod.wall_target(context.window,'202')==(None,'未上墙')
        assert mod.wall_target(context.window,'303')==(None,'未上墙')
        assert mod.burst_location(context.window,'101')=='右·第2格'
        assert mod.burst_location(context.window,'202')=='墙外'
        assert mod.burst_location(context.window,'303')=='墙内·未显示'
        context.window.picture_in_picture=N(parallel_tiles=[N(room={'room_id':'202'})])
        assert mod.burst_location(context.window,'202')=='画中画'
        context.window.wall.fullscreen_tile=tile
        assert mod.burst_location(context.window,'101')=='全屏'
        context.window.wall.fullscreen_tile=None
        assert not h.throttle and not h.panel.throttle.isChecked()
        context.window.resize(720,500)
        h.send_notices([ev],time.time())
        app.processEvents()
        assert len(h.cards)==1 and h.cards[0].isVisible()
        card=h.cards[0]
        assert card.isWindow() and card.testAttribute(Qt.WA_ShowWithoutActivating)
        assert card.timeout.interval()==4000 and card.width()==340
        assert 209<card.grab().toImage().pixelColor(10,45).alpha()<225
        h.panel.transparency.setValue(40)
        assert context.settings['notice_transparency']==40
        assert 147<card.grab().toImage().pixelColor(10,45).alpha()<160
        assert h.position=='br'
        for key in ('tl','bl','tr','br'):
            h.panel.position.setCurrentIndex(h.panel.position.findData(key))
            assert context.settings['notice_position']==key
            origin=context.window.mapToGlobal(mod.QPoint(0,0))
            pos=card.pos()-origin
            assert pos.x()==(16 if key.endswith('l') else context.window.width()-16-card.width())
            assert pos.y()==(20 if key.startswith('t') else context.window.height()-72-card.height())
            context.window.wall.fullscreen_tile=tile
            tile.bottom=QWidget(tile);tile.bottom.resize(100,80)
            h.arrange_cards()
            y=(card.pos()-origin).y()
            assert y>=64 and y+card.height()<=context.window.height()-100
            context.window.wall.fullscreen_tile=None
            h.arrange_cards()
        context.window.move(40,50);app.processEvents()
        assert card.pos()==context.window.mapToGlobal(pos)
        assert card.headline.text()==ev['headline'] and card.badge.text()=='游戏战况'
        assert card.headline.textFormat()==Qt.PlainText and '喝彩×' in card.reaction_line.text()
        assert card.headline.y()<card.subject.y()
        assert card.headline.geometry().right()<card.badge.x()
        from PySide6.QtCore import QEvent,QPointF
        from PySide6.QtGui import QEnterEvent
        def hover(widget):
            p=QPointF(widget.rect().center())
            app.sendEvent(widget,QEnterEvent(p,p,widget.mapToGlobal(p)))
        def leave(widget):
            app.sendEvent(widget,QEvent(QEvent.Leave))
        hover(card)
        assert card.hovered and not card.timeout.isActive()
        card.fade_out()
        assert not card.leaving and card in h.cards
        leave(card)
        assert card.timeout.interval()==1000 and card.timeout.isActive()
        hover(card)
        assert not card.timeout.isActive()
        place=card.pos()
        h.send_notices([dict(ev,name='Other') for _ in range(3)],time.time())
        assert card in h.cards and card.pos()==place
        for other in tuple(h.cards):
            if other is card:continue
            assert not card.geometry().intersects(other.geometry())
            other.dismiss()
        assert card.pos()==place
        leave(card)
        # The same visible card, table row and detail pane should pick up
        # new evidence. Neither the replay marker nor the timer is restarted.
        original=dict(ev)
        ev.update(c.summarize(['???']*12))
        h.tick();app.processEvents()
        assert h.cards==[card] and '主题待确认' in card.badge.text()
        ev.update(c.summarize(['猫猫外交开始了','猫猫外交成功','这就是猫猫外交啊']))
        h.tick();app.processEvents()
        assert h.cards==[card] and '猫猫外交' in card.headline.text()
        assert '猫猫外交' in h.panel.events.item(0,4).text()
        assert '猫猫外交 ×3' in h.panel.details.toPlainText()
        assert ev['time']==original['time']
        ev.update(c.summarize(['快递员送来了','送来了蛋糕','两个蛋糕']+['666']*12))
        h.tick();app.processEvents()
        assert card.headline.text()=='疑似快递员送来了两个蛋糕'
        assert '推测依据' in h.panel.details.toPlainText() and '「两个蛋糕」' in h.panel.details.toPlainText()
        assert '疑似快递员送来了两个蛋糕' in h.panel.events.item(0,4).text()
        assert '「快递员送来了」' in h.panel.events.item(0,4).toolTip()
        assert '疑似快递员送来了两个蛋糕' in mod.burst_notice(context.window,ev)
        assert ev['time']==original['time'] and h.cards==[card]
        ev.update(c.summarize(['今天终于在这个地方亲眼见证了猫猫外交','猫猫外交']))
        ev['headline']='「今天终于在这个地方亲眼见证了猫猫外交」'
        card.refresh_summary()
        assert '猫猫外交' in card.headline.text()
        ev.update(original);h.tick();app.processEvents()
        card.details.click()
        assert not h.cards and h.panel.selected_burst()==ev and positions==[25]
        h.send_notices([ev],time.time())
        h.cards[0].play.click()
        assert not h.cards and positions==[25,25] and not h.panel.isVisible()
        positions.pop()
        # Drive both animations to completion without sleeping or using a live stream.
        mod.motion=N(enabled=lambda:True)
        mod.motion_profile=N(curve=lambda scene,curve:curve,value=lambda scene,key:{'close':155,'distance':24}[key])
        frosts=[]
        sample=mod.QPixmap(60,60);sample.fill(Qt.red)
        mod.room_artwork=N(RoomArtwork=lambda rooms:N(banner=sample),
            notice_source=lambda widget,art:art.banner,
            notice_frost=lambda widget,art:sample,
            paint_room_background=lambda painter,rect,src,radius,focus,frost:frosts.append(frost))
        h.send_notices([ev],time.time())
        card=h.cards[0]
        assert card.animation.duration()==160
        card.animation.setCurrentTime(160)
        assert card.progress==1.
        card.grab();card.grab()
        assert len(frosts)==1 and frosts[0] is sample
        card.fade_out();assert card.animation.duration()==155
        card.animation.setCurrentTime(70)
        hover(card)
        assert card.progress==1. and not card.leaving and not card.timeout.isActive()
        leave(card)
        assert card.timeout.isActive() and card.timeout.interval()==1000
        card.fade_out()
        card.animation.setCurrentTime(155)
        assert not h.cards
        mod.motion=mod.motion_profile=mod.room_artwork=None
        # A 1.1.7 host passes the corner and opacity to the native renderer.
        sent=[];dismissals=[]
        def native_card(text,**fields):
            sent.append((text,fields))
            return True
        context.notify_card=native_card
        context.dismiss_notification=lambda **fields:dismissals.append(fields)
        style=h.panel.notice_style
        assert style.currentData()=='custom'
        style.setCurrentIndex(style.findData('native'))
        assert context.settings['notice_style']=='native'
        assert h.panel.position.isEnabled() and h.panel.transparency.isEnabled()
        assert h.panel.legacy_hint.isHidden() and h.position=='tl'
        for corner,where,amount in [('tl','top_left',0),('br','bottom_right',15),
                                    ('bl','bottom_left',25),('tr','top_right',60)]:
            h.panel.position.setCurrentIndex(h.panel.position.findData(corner))
            h.panel.transparency.setValue(amount)
            h.send_notices([ev],time.time())
            assert not h.cards and not context.notifications
            text,fields=sent[-1]
            assert fields['position']==where and fields['background_opacity']==(100-amount)/100
            assert fields['icon']=='icon.png' and fields['duration_ms']==4000
            assert fields['title']=='高能雷达 · Small' and not fields.get('group')
            assert fields['subtitle']=='右 · 第2格 · '+mod.stamp(ev['time'])
            assert ev['summary'] in text and '30 秒内' in text and '倍' in text
            assert [label for label,_ in fields['actions']]==['回看爆点','查看详情']
        assert len(sent)==4 and context.settings['notice_native_position']=='tr'
        assert context.settings['notice_native_transparency']==60
        style.setCurrentIndex(style.findData('custom'))
        assert not h.native_cards and dismissals[-1]==dict(history=False)
        assert h.position=='br' and h.transparency==40
        assert h.panel.position.currentData()=='br' and h.panel.transparency.value()==40
        # A legacy host retains a clickable notice and never overwrites the new options.
        del context.notify_card,context.dismiss_notification
        style.setCurrentIndex(style.findData('native'))
        assert not h.panel.position.isEnabled() and not h.panel.transparency.isEnabled()
        assert not h.panel.legacy_hint.isHidden()
        assert h.position=='tr' and h.transparency==60
        t=time.time()
        second=dict(ev,room='202',name='Other',score=100,time=t)
        h.send_notices([ev,second],t)
        assert len(context.notifications)==2 and 'Other' in context.notifications[-1][0]
        h.panel.throttle.setChecked(True)
        assert context.settings['notice_throttle']
        h.send_notices([ev],t)
        h.send_notices([second],t+9.9)
        assert len(context.notifications)==3
        h.send_notices([],t+10)
        assert len(context.notifications)==4 and 'Other' in context.notifications[-1][0]
        h.send_notices([ev],t+11)
        h.panel.throttle.setChecked(False)
        assert not context.settings['notice_throttle'] and not h.pending and len(context.notifications)==5
        delayed=dict(ev,time=time.time()-15)
        h.pending=[delayed];h.tick()
        msg=context.notifications[-1][0]
        assert msg.startswith('高能雷达 · 点击回看 【右·第2格】Small') and mod.stamp(delayed['time']) in msg and ev['summary'] in msg
        assert high.overlays['101'].mark==f"高能 {delayed['score']}分"
        high.flash(dict(ev,score=87))
        assert high.overlays['101'].mark=='高能 87分' and high.overlays['101'].name=='Small'
        high.clear()
        assert high.flash(ev,now=100)
        ov=high.overlays['101']
        assert ov.parentWidget() is tile and ov.geometry()==tile.rect()
        assert ov.testAttribute(Qt.WA_TransparentForMouseEvents) and ov.focusPolicy()==Qt.NoFocus
        image=QImage(ov.width(),ov.height(),QImage.Format_ARGB32_Premultiplied);image.fill(Qt.transparent)
        qp=QPainter(image);ov.paint_badge(qp);qp.end()
        assert image.pixelColor(2,90).name()==mod.highlight_color().name() and image.pixelColor(100,100).alpha()==0
        original=mod.ui.ce
        try:
            mod.ui.ce=N(ACCENT='#11ab56',qcolor=mod.QColor)
            high.refresh(102)
            key=ov._layered_render_key()
            mod.ui.ce.ACCENT='#4055cd'
            high.refresh(103)
            assert key!=ov._layered_render_key() and ov.accent.name()=='#4055cd'
            assert ov.mark==f"高能 {ev['score']}分"
        finally:mod.ui.ce=original
        assert image.pixelColor(175,40).alpha()>0
        tile.resize(220,180);high.refresh(105);assert ov.geometry()==tile.rect()
        high.refresh(110);assert not high.active and not high.overlays
        high.flash(ev,now=200);tile.room={'room_id':'404','uname':'Replacement'}
        high.refresh(201);assert not high.active and not high.overlays
        tile.room={'room_id':'101','uname':'Small'}
        context.callback();assert len(positions)==2 and abs(positions[-1]-(25+delayed["time"]-now))<1 and '101' in high.overlays and not h.panel.isVisible(),(positions,now,delayed['time'],high.overlays,h.panel.isVisible())
        h.set_highlight(False);assert not high.overlays
        h.set_highlight(True)
        context.window.hide()
        h.set_enabled(False);assert not h.engine.rooms;h.on_unload();app.processEvents()
        assert not hasattr(context.window,'_high_energy_radar_snapshot')
        # Read the 1.5.2 selector without rewriting settings, even on a legacy host.
        saved={'notice_position':'native','notice_transparency':20}
        context.settings=saved.copy()
        h=mod.HighEnergyPlugin();h.on_load(context);h.timer.stop()
        assert h.notice_style=='native' and h.position=='tl' and context.settings==saved
        h.set_notice_style('custom')
        assert h.position=='br' and h.transparency==20
        h.on_unload();app.processEvents()
        report={'result':'PASS','small_room_burst_vs_large_steady':'PASS','noise_and_warmup':'PASS','event_context_topic':'PASS','privacy_and_dedup':'PASS','disconnect_and_expiry':'PASS','actual_CE_loader':'PASS','dashboard_context':'PASS','existing_host_connections_only':'PASS','cache_seek_30s_fixture':'PASS','wall_highlight_10s':'PASS','tile_number_and_offwall':'PASS','transparent_border_and_badge':'PASS','replacement_no_wrong_tile':'PASS','card_replay_and_details':'PASS','network_calls':0,'synthetic_rooms':len(sim.metrics),'max_tick_ms':round(max(perf),2)}
    except Exception as exc:
        import traceback
        report={'result':'FAIL','error':str(exc),'trace':traceback.format_exc()}
    Path(__file__).with_name('selfcheck_result.json').write_text(json.dumps(report,ensure_ascii=True,indent=2),encoding='utf-8')
    return 0 if report.get('result')=='PASS' else 1
