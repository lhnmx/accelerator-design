"""Capture a real CLI run, then render its saved events as a 90-second demo.

The video visibly identifies itself as a recorded execution with rescaled elapsed time.
No measurements or model responses are fabricated. Capture makes paid requests;
render is offline. Use the frozen evaluation source via PYTHONPATH for capture.
"""
from pathlib import Path
import argparse
import json
import os
import subprocess
import sys
import time
import textwrap

ROOT=Path(__file__).resolve().parents[1]
DIRECTORY=ROOT/'build/final-submission/demo-recording'
RUN=DIRECTORY/'final-demo'/'recorded-four-agent'


def capture():
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env')
    DIRECTORY.mkdir(parents=True,exist_ok=True)
    claim=DIRECTORY/'capture-claim.json'
    with claim.open('x') as f: json.dump({'started':time.time(),'maximum_api_estimate_usd':0.38},f)
    command=[sys.executable,'-m','accelerator_design','run','--team','final-demo',
        '--output',str(DIRECTORY),'--run-id','recorded-four-agent','--method','four-agent',
        '--length','16','--candidates','6','--min-candidates','3','--patience','3',
        '--seed','73100','--goal','min-latency','--target-latency','8','--alpha','4',
        '--tokens','150000','--dollars-per-run','0.38','--input-usd-per-million','2.5',
        '--output-usd-per-million','10','--wall-seconds','300','--live','--provider','openai',
        '--model','gpt-4o','--response-format','json_schema']
    (DIRECTORY/'command.json').write_text(json.dumps(command,indent=2)+'\n')
    start=time.monotonic(); events=[]; previous=None
    with (DIRECTORY/'cli.log').open('w') as log:
        process=subprocess.Popen(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        while True:
            if (RUN/'run.json').exists():
                raw=(RUN/'run.json').read_text()
                if raw!=previous:
                    try:
                        record=json.loads(raw)
                        events.append({'elapsed':time.monotonic()-start,'run':record})
                        previous=raw
                    except json.JSONDecodeError: pass
            if process.poll() is not None: break
            time.sleep(0.25)
    final=json.loads((RUN/'run.json').read_text())
    events.append({'elapsed':time.monotonic()-start,'run':final})
    data={'duration_seconds':time.monotonic()-start,'returncode':process.returncode,'events':events}
    (DIRECTORY/'events.json').write_text(json.dumps(data,indent=2)+'\n')
    print(json.dumps({'returncode':process.returncode,'duration':data['duration_seconds'],
                      'status':final['status'],'latency':(final.get('selected') or {}).get('latency'),
                      'cost':final['usage']['estimated_cost_usd']}))
    if process.returncode: raise SystemExit(process.returncode)


def render():
    from PIL import Image,ImageDraw,ImageFont
    import imageio_ffmpeg
    data=json.loads((DIRECTORY/'events.json').read_text())
    final=data['events'][-1]['run']
    if not final.get('frozen_at'): raise ValueError('Demo execution did not finalize')
    output=ROOT/'final-project/demo/demo.mp4'
    if output.exists(): raise ValueError('Refuse to replace recorded demo')
    width,height=1280,720
    fonts='/System/Library/Fonts/Supplemental/'
    regular=fonts+'Arial.ttf'; bold=fonts+'Arial Bold.ttf';mono=fonts+'Courier New.ttf'
    def font(size,heavy=False,code=False): return ImageFont.truetype(mono if code else bold if heavy else regular,size)
    writer=imageio_ffmpeg.write_frames(str(output),(width,height),fps=10,codec='libx264',
        pix_fmt_in='rgb24',pix_fmt_out='yuv420p',quality=8,macro_block_size=16)
    writer.send(None)
    selected_source=(RUN/'candidates'/(final['selected']['candidate_hash']+'.sv')).read_text()
    transcript=[]
    for line in (RUN/'model_calls.jsonl').read_text().splitlines():
        event=json.loads(line)
        if event['event']=='response': transcript.append(event)
    for frame in range(900):
        second=frame/10
        image=Image.new('RGB',(width,height),'#0b1322'); draw=ImageDraw.Draw(image)
        def text(x,y,s,size=23,color='#d9e6f5',heavy=False,code=False):
            draw.text((x,y),str(s),font=font(size,heavy,code),fill=color)
        text(46,28,'ChipStudio | bounded four-agent accelerator search',32,heavy=True)
        text(46,74,'Recorded CLI execution  •  real GPT-4o + Icarus Verilog + Yosys',20,'#87a7c6')
        draw.line((46,110,1234,110),fill='#2d4562',width=2)
        if second<10:
            text(46,145,'1  Define a measurable hardware task',30,heavy=True)
            lines=['Signed 8-bit dot product, N = 16; exact 32-bit result.',
                   'Search up to six candidate attempts in a trusted RTL architecture space.',
                   'Require at most 8 cycles and at most 4× baseline generic cells.',
                   'Four roles: Orchestrator → Designer → Tester → Benchmarker.',
                   'The controller owns acceptance, measurements and spending limits.']
            for i,line in enumerate(lines): text(46,225+i*56,line,24)
            text(46,555,'Model suggestions never replace compiler, simulator or synthesis evidence.',23,'#63dec4')
            text(46,602,f'Actual recorded run: {data["duration_seconds"]:.1f}s. Search replay below rescales elapsed time.',20,'#87a7c6')
        elif second<68:
            elapsed=(second-10)/58*data['duration_seconds']
            available=[e for e in data['events'] if e['elapsed']<=elapsed]
            record=available[-1]['run'] if available else data['events'][0]['run']
            text(46,137,'2  Agents propose; trusted tools verify',30,heavy=True)
            text(46,185,f'Recorded elapsed {elapsed:.1f}s / {data["duration_seconds"]:.1f}s  |  elapsed time rescaled',20,'#87a7c6')
            attempts=record.get('attempts',[])
            text(46,239,'ATTEMPT     LANES     CYCLES     CELLS      RESULT',22,'#87a7c6',code=True)
            for i,attempt in enumerate(attempts[-6:]):
                result=attempt.get('result') or {}
                proposal=attempt.get('proposal') or {}
                lanes=(attempt.get('architecture') or {}).get('lanes',proposal.get('lanes','—'))
                if lanes=='—': lanes=attempt.get('lanes','—')
                status=result.get('status',attempt.get('status','in progress'))
                if result.get('status')=='pass': status='feasible' if attempt.get('feasible') else 'over constraint'
                line=f'{i+1:<12}{str(lanes):<10}{str(result.get("latency","—")):<11}{str(result.get("resources","—")):<11}{status}'
                text(46,283+i*40,line,21,code=True)
            usage=record.get('usage') or {}
            best=record.get('selected') or {}
            decisions=record.get('decisions',[])
            if decisions:
                last=decisions[-1]
                text(46,511,'Latest completed role: '+last['role'],21,'#87a7c6')
            text(46,559,f'Current selection: {best.get("latency","pending")} cycles  |  {best.get("resources","pending")} generic cells',24,'#63dec4')
            text(46,603,f'Status: {record["status"]}  •  tokens: {usage.get("accounted_tokens",0):,}  •  API estimate: ${usage.get("estimated_cost_usd",0):.4f}',20,'#87a7c6')
        elif second<80:
            selected=final['selected']; baseline=final['baseline']
            text(46,137,'3  Inspect the measured result and saved evidence',29,heavy=True)
            text(46,217,f'Baseline: {baseline["latency"]} cycles  →  selected: {selected["latency"]} cycles',34,'#63dec4',heavy=True)
            text(46,278,f'{selected["resources"]:,} generic cells; cap {final["resource_cap"]:,}.',28)
            text(46,327,f'Run status: {final["status"]}. Exact arithmetic and protocol checks passed.',23)
            text(46,377,f'Accounted tokens: {final["usage"]["accounted_tokens"]:,}; API estimate ${final["usage"]["estimated_cost_usd"]:.4f}.',23)
            text(46,441,'Saved: selected RTL, role decisions, model transcripts, tool logs, usage.',23)
            text(46,490,'Separate final evaluation compares two models, a single agent and an ablation.',22)
            text(46,555,'This demonstration is one development run; final pass@k uses held-out tests.',21,'#87a7c6')
            text(46,596,'Cycles and generic cells do not establish physical speed or silicon area.',21,'#87a7c6')
        else:
            text(46,137,'4  Inspect selected RTL and reproduce the run',29,heavy=True)
            text(46,203,'Actual lines from the selected candidate:',22,'#87a7c6')
            excerpt=[line.strip() for line in selected_source.splitlines()
                     if any(token in line for token in ('LANES =',' av =',' bv =','product = av * bv','accumulator <= accumulator'))]
            for i,line in enumerate(excerpt[:5]): text(46,251+i*43,line,20,code=True)
            text(46,494,'Source hash: '+final['selected']['candidate_hash'][:24]+'…',22,'#63dec4')
            text(46,542,'Evidence: run.json, model_calls.jsonl, candidate.sv, tb.sv, tool logs.',22)
            text(46,590,'See final-project/README.md for final metrics and verification commands.',22,'#87a7c6')
        draw.rectangle((46,681,46+int(1188*second/90),686),fill='#63dec4')
        writer.send(image.tobytes())
        if frame in (0,350,780): image.save(DIRECTORY/f'preview-{frame}.png')
    writer.close()
    print(json.dumps({'video':str(output),'seconds':90,'bytes':output.stat().st_size}))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('command',choices=['capture','render'])
    args=parser.parse_args()
    capture() if args.command=='capture' else render()
