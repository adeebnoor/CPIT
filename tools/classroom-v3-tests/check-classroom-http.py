"""Real-origin Chromium verification of the reviewed iSCARB release.

Run against an HTTP-served staged site or the explicitly selected live site.
Student data is never used: each test gets a fresh browser context and QA-only
local state. The static assignment does not submit work to an LMS.
"""
import asyncio, hashlib, json, os, re, sys, traceback
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[2]
PUB=json.loads((ROOT/'curriculum/publication.json').read_text())
FIDELITY=json.loads((ROOT/'curriculum/iscarb-paper-fidelity.json').read_text())
BASE=os.environ.get('COURSE_BASE_URL','http://127.0.0.1:8765/').rstrip('/')+'/'
OUT=Path(os.environ.get('COURSE_TEST_OUTPUT','test-results/classroom-v3'));OUT.mkdir(parents=True,exist_ok=True)
CHS=[x['chapter'] for x in PUB['lectures']]
async def main():
 errors=[]; checked=0; records=[]; interactions=[]; figure_checks=[]
 async with async_playwright() as p:
  options={'headless':True}
  if os.environ.get('CHROMIUM_EXECUTABLE'): options['executable_path']=os.environ['CHROMIUM_EXECUTABLE']
  browser=await p.chromium.launch(**options)
  for viewport in [{'width':1440,'height':900},{'width':390,'height':844}]:
   for c in PUB['lectures']:
    ch=c['chapter'];ctx=await browser.new_context(viewport=viewport,accept_downloads=True);page=await ctx.new_page()
    page_http=[]
    page.on('pageerror',lambda e:errors.append({'javascript':str(e)}))
    page.on('response',lambda r:page_http.append({'http':r.status,'url':r.url}) if r.status>=400 and 'favicon.ico' not in r.url else None)
    page.on('dialog',lambda d:d.accept())
    try:
     response=await page.goto(urljoin(BASE,c['path'])+'#START',wait_until='networkidle');assert response.status==200
     await page.wait_for_function('!!window.iscarb');D=await page.evaluate('iscarb.data')
     scientific=dict(D)
     for k in ('version','release','presentationMode'): scientific.pop(k,None)
     digest=hashlib.sha256(json.dumps(scientific,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')).hexdigest()
     expected=FIDELITY['lectures'][str(ch)]['lecture_data_sha256']
     assert digest==expected and len(D['slides'])==20,(ch,'scientific-data-drift',digest,expected,D.get('version'))
     assert 'This earlier unit' not in await page.locator('#modal-body').inner_text(),'Existing hub entry must resolve'
     await page.evaluate('iscarb.closeModal()')
     assert not await page.evaluate("performance.getEntriesByType('resource').some(x=>/\\.(pdf|pptx)([?#]|$)/i.test(x.name))"),'Sources must be on demand'
     for i,s in enumerate(D['slides']):
      await page.evaluate('(i)=>iscarb.go(i)',i)
      await page.locator('#chapter-main img').evaluate_all('(imgs)=>Promise.all(imgs.map(im=>im.decode().catch(()=>{})))')
      if viewport['width']==1440 and s.get('figure'):
       raster=not str(s.get('figure')).lower().endswith('.svg')
       if raster:
        panel=page.locator('.source-vector-panel')
        assert await panel.count()==1,f'CH{ch} {s["id"]}: source vector missing'
        vector=panel.locator('.source-vector:visible')
        assert await vector.count()==1
        img=vector.locator('img');src=await img.evaluate("(i)=>i.currentSrc||i.src")
        src_path=urlsplit(src).path
        assert src_path.endswith('.svg') and '/source-vectors/' in src_path
        box=await img.bounding_box();assert box and max(box['width'],box['height'])>=260
        figure_checks.append({'chapter':ch,'slide':s['id'],'mode':'original-source-vector','width':round(box['width']),'height':round(box['height'])})
        await vector.click()
        assert not await page.locator('#modal').is_hidden()
        zoom=page.locator('#modal-body img.zoom-figure')
        assert await zoom.count()==1
        await zoom.evaluate("(i)=>i.decode().catch(()=>{})")
        zoom_info=await zoom.evaluate("(i)=>({src:i.currentSrc||i.src,width:i.naturalWidth,height:i.naturalHeight})")
        assert urlsplit(zoom_info['src']).path==src_path,(src,zoom_info)
        assert zoom_info['width']>0 and zoom_info['height']>0,zoom_info
        await page.locator('#modal-close').click()
       else:
        img=page.locator('.figure-button img')
        assert await img.count()==1,f'CH{ch} {s["id"]}: vector source figure missing'
        box=await img.bounding_box();assert box and max(box['width'],box['height'])>=260,f'CH{ch} {s["id"]}: SVG source figure too small {box}'
        figure_checks.append({'chapter':ch,'slide':s['id'],'mode':'original-svg','width':round(box['width']),'height':round(box['height'])})
      # Wait for fitText, including its image-dependent scaling. Long slides may
      # scroll, but the bottom of every item must be reachable above navigation.
      bad=await page.evaluate('''async()=>{await document.fonts.ready;
       await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
       const main=document.querySelector('#chapter-main'),footer=document.querySelector('.footerbar');
       const top=main.getBoundingClientRect().top,edge=footer.getBoundingClientRect().top;
       const issues=[],moved=new Map();
       for(const el of main.querySelectorAll('h1,p,li,td,th,img,textarea,button')){
        let r=el.getBoundingClientRect(); if(!r.width||!r.height)continue;
        if(r.left < -2 || r.right>innerWidth+2){issues.push('width: '+el.outerHTML.slice(0,95));continue;}
        if(innerWidth<=1000||r.bottom<=edge+2)continue;
        for(let a=el.parentElement;main.contains(a);a=a.parentElement){
         if(!/^(auto|scroll)$/.test(getComputedStyle(a).overflowY)||a.scrollHeight<=a.clientHeight)continue;
         moved.set(a,a.scrollTop);
         a.scrollTop+=Math.max(0,el.getBoundingClientRect().bottom-a.getBoundingClientRect().bottom+3);
        }
        r=el.getBoundingClientRect();
        if(r.bottom>edge+2||r.bottom<=top)issues.push('unreachable: '+el.outerHTML.slice(0,95));
        for(const [a,y] of moved)a.scrollTop=y;
        moved.clear();
       }
       return issues;}''')
      assert not bad,f'Layout CH{ch} {s["id"]} {viewport}: {bad}'
      assert await page.locator('#chapter-main img').evaluate_all('(a)=>a.every(i=>i.complete&&i.naturalWidth>0)')
      checked+=1
      if viewport['width']==1440 and i in (0,6,14):await page.screenshot(path=str(OUT/f'ch{ch}-{i}-desktop.png'))
      if viewport['width']==390 and i==6:await page.screenshot(path=str(OUT/f'ch{ch}-{i}-phone.png'))
     if viewport['width']==1440:
      # Visible station buttons, authored hints, real timer and persistent shared card.
      for st in D['stations']:
       await page.evaluate('(n)=>iscarb.go(n)',next(i for i,s in enumerate(D['slides']) if s['id']==st['at']))
       await page.locator('#stationBtn').click();await page.locator('#hintBtn').click()
       assert st['hint'] in await page.locator('#coach').inner_text()
       for k in st['fields']:await page.locator(f'[data-field="{k}"]').fill(f'QA CH{ch} station {st["no"]} {k}: bounded evidence, not student work.')
       seconds=st.get('seconds') or 180
       initial=f'{seconds//60:02d}:{seconds%60:02d}'
       timer=page.locator('#timer-output')
       assert await timer.inner_text()==initial
       await page.locator('#timer-start').click()
       await page.wait_for_function("start=>document.querySelector('#timer-output').textContent !==start",arg=initial,timeout=4000)
       await page.locator('#timer-start').click()
       t=await timer.inner_text()
       assert t<initial
       await page.wait_for_timeout(1100)
       assert await timer.inner_text()==t,f'CH{ch} station {st["no"]}: paused timer changed'
       await page.locator('#timer-reset').click()
       assert await timer.inner_text()==initial
       await page.locator('#station-back').click()
      await page.evaluate('iscarb.open("CARD")');claim=await page.locator('[data-field="claim"]').input_value()
      await page.reload(wait_until='networkidle');await page.evaluate('iscarb.open("CARD")');assert await page.locator('[data-field="claim"]').input_value()==claim
      async with page.expect_download() as download:
       await page.locator('[data-export="json"]').click()
      downloaded=await download.value;backup=OUT/f'ch{ch}-qa-backup.json';await downloaded.save_as(backup)
      package=json.loads(backup.read_text());assert package['chapter']==ch and package['state']['fields']['claim']==claim
      await page.locator('[data-field="claim"]').fill('temporary changed draft')
      async with page.expect_file_chooser() as chooser:await page.locator('#import').click()
      await (await chooser.value).set_files(str(backup));await page.wait_for_timeout(100)
      assert await page.locator('[data-field="claim"]').input_value()==claim
      await page.evaluate('iscarb.closeModal();iscarb.open("RULES")');assert await page.locator('[data-rule]').count()==20
      for r in D['rules']:
       for target in r['targets']:
        await page.evaluate('(t)=>iscarb.open(t)',target)
        assert 'This earlier unit' not in await page.locator('#modal-body').inner_text()
        await page.evaluate('iscarb.closeModal()')
      await page.evaluate('iscarb.open("QUIZ")');await page.locator('#quiz-check').click();assert 'Choose' in await page.locator('#quiz-feedback').inner_text()
      for i,q in enumerate(D['quiz']):
       await page.locator(f'[data-quiz="{i}"]').first.click();await page.locator(f'input[name="quiz"][value="{q["answer"]}"]').check();await page.locator('#quiz-check').click();assert 'Correct for' in await page.locator('#quiz-feedback').inner_text()
      if ch==11:
       await page.evaluate('iscarb.open("CALCULATOR")');assert '99.9%' in await page.locator('#calc-result').inner_text()
       await page.locator('#calc-events').fill('0');await page.locator('#calculate').click();assert 'not estimable' in await page.locator('#calc-result').inner_text()
       await page.locator('#calc-demands').fill('');await page.locator('#calculate').click();assert 'blank is not zero' in await page.locator('#calc-result').inner_text()
      # All source pages and real original binary resources resolve over HTTP.
      sr=await ctx.request.get(urljoin(BASE,c['study_path']));assert sr.status==200
      ids=set(map(int,re.findall(r'id="source-slide-(\d+)"',await sr.text())));assert ids==set(range(1,c['source_slide_count']+1))
      for target in [c['source_download'],c['offline_package']]:
       rr=await ctx.request.head(urljoin(BASE,target));assert rr.status==200,target
      interactions.append({'chapter':ch,'stations':3,'timer':True,'reload':True,'export_import':True,'quiz':5,'source_slides':len(ids)})
     # Retry transient CDN/server failures before treating a resource as broken.
     for item in page_http:
      if item['http']>=500:
       recovered=False
       for _ in range(3):
        await page.wait_for_timeout(250)
        rr=await ctx.request.get(item['url'])
        if rr.status<400:
         recovered=True;break
       if not recovered:errors.append(item)
      else:errors.append(item)
     records.append({'chapter':ch,'viewport':viewport,'slides':20,'pass':True})
     print('PASS HTTP CH',ch,viewport,flush=True)
    except Exception as e:
     errors.append({'chapter':ch,'viewport':viewport,'error':repr(e),'traceback':traceback.format_exc()});await page.screenshot(path=str(OUT/f'FAIL-{ch}-{viewport["width"]}.png'),full_page=True)
    finally:await ctx.close()
  # On a real origin, confirm all assessed cases still defer STRESS until commitment.
  for c in PUB['assignments']:
   ctx=await browser.new_context();page=await ctx.new_page();requests=[]
   page.on('request',lambda r:requests.append(r.url) if '/reveal/' in r.url else None)
   page.on('dialog',lambda d:d.accept())
   try:
    await page.add_init_script("sessionStorage.setItem("+json.dumps(c['access_key'])+",JSON.stringify("+json.dumps({'sid':'QA-RELEASE-ONLY','acknowledged':True,'edition':c['edition']})+"));")
    await page.goto(urljoin(BASE,c['path']),wait_until='networkidle');assert not requests
    assert await page.locator('#classroom-assignment-alignment').count()==1
    for k in ['fit','measure','bound','act','evidence','technical']:
     if await page.locator('#'+k).count():await page.locator('#'+k).fill('QA technical reasoning with a defined mechanism, an inspectable artifact and an explicit limit. Not student work.')
    await page.locator('#sourceUse').fill('Slide '+str(c['reading_pages'][0])+' explains the relevant mechanism and its assumptions. This source concept supports a bounded claim in the artifact.')
    if c.get('build')=='python-v2':
     await page.wait_for_function("document.querySelector('#labCases') && document.querySelector('#labCases').value.length > 0")
     starter=await page.locator('#labCases').input_value()
     await page.locator('#labPrediction').fill('QA build plan: run the current starter code, record the real Python result and verify runtime failure containment.')
     async def run_build():
      await page.locator('#buildRun').click()
      await page.wait_for_function("document.querySelector('#labEvidence').value.startsWith('BUILD RECORD') || !/Starting Python|Running/.test(document.querySelector('#labStatus').textContent)",timeout=145000)
      record=await page.locator('#labEvidence').input_value();status=await page.locator('#labStatus').inner_text()
      assert record.startswith('BUILD RECORD'),status
      return record
     record=await run_build()
     assert 'Course checks:' in record,record
     if c['chapter']==12:
      await page.locator('#labCases').fill('raise SystemExit(1)\n')
      record=await run_build()
      assert 'SystemExit: 1' in record,record
      await page.locator('#labCases').fill(starter)
      record=await run_build()
      assert 'Course checks:' in record,record
     # Keep the starter deliberately incomplete. These small QA examples exercise
     # coverage and change detection without supplying a student solution.
     ch=c['chapter']
     if ch==16:
      starter=starter.replace('return component.reserve(room_id, minutes)   # CHANGE ME: today the adapter forwards unchanged','return component.reserve(room_id, minutes * 60)')
     probes={
      12:['not occurs(revised, set())','cut_sets(current)'],
      13:['can_read({"id":"s1","role":"student","groups":[]},{"id":"p1","owner":"s1","group":"G1"})','callable(can_read)'],
      14:['callable(reconcile)','reconcile({}, []) == ({}, [])'],
      15:['fit("A", "booking") == "met"','fit("B", "recurring") == "gap"'],
      16:['reserve_minutes(FakeComponent(),"R",4)["end"] == 240','reserve_minutes(FakeComponent(),"R",2)["end"] == 120'],
      17:['BookingService({}).reserve("q","u","e")','BookingService({}).reserve("r","v","e")'],
      20:['display_state({"available":True,"updated":6},7)=="live"','display_state({"available":True,"updated":8},8)=="live"']
     }
     tests=''.join(f'\ndef test_qa_{i}():\n    assert {test}\n' for i,test in enumerate(probes[ch]))
     await page.locator('#labCases').fill(starter+tests)
     record=await run_build()
     assert 'Course checks:' in record and re.search(r'^Run [2-9] on this device',record,re.M),record
     await page.locator('#coverageNote').fill('QA: the additional test covers a second input, but does not establish behavior for malformed data.')
     if await page.locator('#theirRun').count():
      await page.locator('#theirRun').click()
      await page.wait_for_function("!document.querySelector('#theirRun').disabled",timeout=145000)
      assert 'THEIR CHANGE · run 3' in await page.locator('#labEvidence').input_value(),await page.locator('#theirStatus').inner_text()
      await page.locator('#theirGreen').select_option(index=1)
      await page.locator('#theirCorrect').select_option(index=2)
      await page.locator('#theirNote').fill('QA: compare the new shared result against the contract separately from the earlier local tests.')
    assert not requests,'Evidence revealed before commitment'
    issue=await page.evaluate('valA()')
    assert not issue,issue
    await page.evaluate('commit()')
    await page.locator('#partB').wait_for(state='visible',timeout=10000)
    assert len(requests)==1,requests
    assert await page.locator('#fit').evaluate('(e)=>e.readOnly')
    assert await page.locator('#partB').is_visible()
    first=await page.locator('#fit').input_value();await page.reload(wait_until='networkidle');assert await page.locator('#fit').input_value()==first and await page.locator('#fit').evaluate('(e)=>e.readOnly')
    assert len(requests)==1,'Reveal should restore from the correct saved edition'
    print('PASS HTTP assignment',c['chapter'],'commit / delayed reveal / locked reload',flush=True)
   except Exception as e:errors.append({'assignment':c['chapter'],'error':repr(e),'traceback':traceback.format_exc()});await page.screenshot(path=str(OUT/f'FAIL-assignment-{c["chapter"]}.png'),full_page=True)
   finally:await ctx.close()
  await browser.close()
 report={'base':BASE,'release':PUB['release'],'real_http_slide_checks':checked,'viewports':records,'interactions':interactions,'figure_checks':figure_checks,'errors':errors}
 (OUT/'http-results.json').write_text(json.dumps(report,indent=2))
 print(json.dumps({'checks':checked,'errors':errors},indent=2))
 if errors:raise SystemExit(1)
asyncio.run(main())
