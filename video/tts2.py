import json, subprocess, time, re
segs = json.load(open("vo.json"))
def dur(f): return float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",f],capture_output=True,text=True).stdout.strip() or 0)
def vtt(f):
    cues=[]; L=open(f).read().strip().split("\n\n")
    for blk in L:
        m=re.search(r"(\d+):(\d+):(\d+)[,.](\d+) --> (\d+):(\d+):(\d+)[,.](\d+)\n(.+)", blk, re.S)
        if m:
            g=list(map(int,m.groups()[:8])); a=g[0]*3600+g[1]*60+g[2]+g[3]/1000; b=g[4]*3600+g[5]*60+g[6]+g[7]/1000
            cues.append([a,b,m.group(9).replace("\n"," ").strip()])
    return cues
for s in segs:
    out=f"tmp/vo_{s['id']}.mp3"; sub=f"tmp/vo_{s['id']}.vtt"
    for attempt in range(5):
        r=subprocess.run(["edge-tts","--voice","en-US-AndrewNeural","--rate=+7%","--text",s["text"],"--write-media",out,"--write-subtitles",sub],capture_output=True)
        if r.returncode==0 and dur(out)>0: break
        time.sleep(3)
    s["dur"]=dur(out); s["cues"]=vtt(sub)
    print(s["id"], round(s["dur"],2), len(s["cues"]), flush=True)
json.dump(segs, open("tmp/vo_timed.json","w"), indent=1)
print("total", round(sum(s["dur"] for s in segs),1))
