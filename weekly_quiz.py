"""Weekly quiz: use actual episode markers, not unpublished planned days."""
import argparse, asyncio, datetime as dt, json, os, random, re
from pathlib import Path
from PIL import Image, ImageDraw
import studio_officiel_statique as studio
import publish_daily_public as yt
import facebook_reels_publish as fb
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

BASE=dt.date(2026,11,27)
CHANGE=dt.date(2026,11,29)
def index(day):
    return 3*(1+(day-BASE).days-sum((BASE+dt.timedelta(days=i)).weekday()==6 for i in range(max(0,(day-BASE).days))))

def youtube():
    c=Credentials(token=None,refresh_token=yt.required("YOUTUBE_REFRESH_TOKEN"),token_uri="https://oauth2.googleapis.com/token",client_id=yt.required("YOUTUBE_CLIENT_ID"),client_secret=yt.required("YOUTUBE_CLIENT_SECRET"),scopes=yt.SCOPES)
    y=build("youtube","v3",credentials=c,cache_discovery=False)
    channels=y.channels().list(part="id,contentDetails",mine=True).execute().get("items",[])
    matches=[x for x in channels if x["id"]==yt.CHANNEL_ID]
    if len(matches)!=1: raise RuntimeError("Wrong YouTube channel")
    return y,list(yt.uploaded_descriptions(y,matches[0]["contentDetails"]["relatedPlaylists"]["uploads"]))

def facebook():
    pid,token=fb.required("META_PAGE_ID"),fb.required("META_PAGE_ACCESS_TOKEN")
    page=fb.api("GET",f"{fb.GRAPH}/{pid}",token,params={"fields":"id,name"})
    if str(page.get("id"))!=pid or page.get("name")!="Léo & le Prof": raise RuntimeError("Wrong Facebook page")
    url=f"{fb.GRAPH}/{pid}/video_reels"; params={"fields":"id,description","limit":50}; entries=[]
    for _ in range(100):
        result=fb.api("GET",url,token,params=params)
        entries.extend(result.get("data",[]));url=result.get("paging",{}).get("next");params=None
        if not url:return pid,token,entries
    raise RuntimeError("Facebook history incomplete")

def frame(q,options,answer,n,total,count,path):
    im=Image.new("RGB",(720,1280),(7,25,48)); d=ImageDraw.Draw(im)
    for name,x in [("leo",45),("prof",475)]:
        pic=studio.image_cover(Image.open(studio.AVATARS/(name+".png")).convert("RGB"),200,220)
        im.paste(pic,(x,110))
    d.text((360,55),"LE GRAND QUIZ DU DIMANCHE",font=studio.ft(29),anchor="mm",fill="#ffcb48")
    d.text((360,360),f"QUESTION {n}/{total}",font=studio.ft(25),anchor="mm",fill="#46e1e9")
    lines=studio.wrap(d,q["question"],studio.ft(32),620)
    for i,line in enumerate(lines):d.text((360,405+i*39),line,font=studio.ft(32),anchor="mt",fill="white")
    for i,opt in enumerate(options):
        y=560+i*120
        d.rounded_rectangle((42,y,678,y+105),radius=18,fill="#176346" if answer==i else "#163d60",outline="#46e1e9" if answer==i else "#406782",width=3)
        d.text((62,y+49),chr(65+i)+".",font=studio.ft(28),anchor="lm",fill="white")
        lines=studio.wrap(d,opt,studio.ft(25),540)
        for j,line in enumerate(lines):d.text((110,y+52+(j-(len(lines)-1)/2)*30),line,font=studio.ft(25),anchor="lm",fill="white")
    d.text((360,1095),f"{count} s" if count else ("BONNE RÉPONSE : "+chr(65+answer) if answer is not None else "À TOI DE JOUER !"),font=studio.ft(34),anchor="mm",fill="#ffcb48")
    d.text((360,1170),"Note ton score et partage-le !",font=studio.ft(24),anchor="mm",fill="white")
    im.save(path)

async def render(questions,choices,out,day,part):
    out.mkdir(parents=True,exist_ok=True); clips=[]
    def clip(image,audio,seconds=None):
        p=out/f"clip{len(clips):03}.mp4"
        args=["-loop","1","-framerate","25","-i",image]
        if audio:args+=["-i",audio]
        else:args+=["-f","lavfi","-i","anullsrc=r=44100:cl=stereo","-t",str(seconds)]
        studio.cmd(*args,"-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-c:a","aac","-ar","44100","-ac","2","-shortest",p)
        clips.append(p)
    for n,q in enumerate(questions,1):
        opts=list(choices[q["id"]]); correct=opts[0];random.Random(f"{day}-{q['id']}").shuffle(opts);a=opts.index(correct)
        im=out/f"q{n}.png";audio=out/f"q{n}.mp3"
        frame(q,opts,None,n,len(questions),None,im)
        await studio.speak(q["question"],"fr-FR-EloiseNeural",audio,"+4%");clip(im,audio)
        for t in range(5,0,-1):
            im=out/f"q{n}-{t}.png";frame(q,opts,None,n,len(questions),t,im);clip(im,None,1)
        im=out/f"a{n}.png";audio=out/f"a{n}.mp3";frame(q,opts,a,n,len(questions),None,im)
        await studio.speak("La bonne réponse est "+chr(65+a)+". "+correct+".","fr-FR-HenriNeural",audio,"-5%");clip(im,audio)
    listing=out/"concat.txt";listing.write_text("".join(f"file '{p.name}'\n" for p in clips))
    final=out/"quiz.mp4";studio.cmd("-f","concat","-safe","0","-i",listing,"-c","copy","-movflags","+faststart",final)
    return final

def publish_y(y,prior,marker,title,desc,file):
    if any(marker in d for d,v in prior):print("Quiz YouTube déjà présent",marker);return
    req=y.videos().insert(part="snippet,status",body={"snippet":{"title":title,"description":desc,"categoryId":"27","defaultLanguage":"fr"},"status":{"privacyStatus":"public","selfDeclaredMadeForKids":False}},media_body=MediaFileUpload(str(file),mimetype="video/mp4",resumable=True))
    result=None
    while result is None: _,result=req.next_chunk()
    if not result.get("id") or result.get("status",{}).get("privacyStatus")!="public":raise RuntimeError("YouTube non confirmé")
    print("Quiz YouTube:",result["id"])

def publish_f(pid,token,entries,marker,title,desc,file):
    if any(marker in (e.get("description") or "") for e in entries):print("Quiz Facebook déjà présent",marker);return
    start=fb.api("POST",f"{fb.GRAPH}/{pid}/video_reels",token,data={"upload_phase":"start"})
    vid=str(start.get("video_id",""))
    if not vid.isdecimal():raise RuntimeError("ID Meta absent")
    with file.open("rb") as f:
        result=fb.api("POST",fb.UPLOAD_BASE+vid,token,headers={"offset":"0","file_size":str(file.stat().st_size),"Content-Type":"application/octet-stream"},data=f,timeout=240)
    if result.get("success") is not True:raise RuntimeError("Transfert Meta non confirmé")
    result=fb.api("POST",f"{fb.GRAPH}/{pid}/video_reels",token,data={"upload_phase":"finish","video_id":vid,"video_state":"PUBLISHED","description":desc,"title":title})
    if result.get("success") is not True:raise RuntimeError("Meta non confirmé")
    print("Quiz Facebook accepté:",vid)

async def main():
    p=argparse.ArgumentParser();p.add_argument("--day",required=True);p.add_argument("--publish",action="store_true");args=p.parse_args()
    day=dt.date.fromisoformat(args.day)
    if day.weekday()!=6:raise ValueError("Le quiz est réservé au dimanche")
    catalog=json.loads(Path("questions.json").read_text());choices=json.loads(Path("quiz_choices.json").read_text())
    y,prior=youtube();pid,token,entries=facebook()
    selected=[]
    for offset in range(6,0,-1):
        date=day-dt.timedelta(days=offset)
        if date<BASE:continue
        marker="LEO-PROF-JOUR-"+str(date)
        # Require presence on at least one official channel, not a planned episode.
        if not (any(marker in d for d,v in prior) or any(marker in (e.get("description") or "") for e in entries)):continue
        start=index(date);batch=catalog[start:start+3]
        if len(batch)!=3:raise RuntimeError("Historique et catalogue incohérents")
        selected.extend(batch)
    if not selected:raise RuntimeError("Aucun épisode publié cette semaine")
    for q in selected:
        opts=choices.get(q["id"],[])
        if len(opts)!=4 or len(set(opts))!=4:raise RuntimeError("QCM validé manquant: "+q["id"])
    parts=[selected[i:i+6] for i in range(0,len(selected),6)]
    errors=[]
    for part,qs in enumerate(parts,1):
        marker=f"LEO-PROF-QUIZ-{day}-P{part}"
        title=f"Le Grand Quiz du dimanche | {part}/{len(parts)} | Léo & le Prof #Shorts"
        desc=f"{len(qs)} questions de la semaine. Donne ton score en commentaire !\nScore total : sur {len(selected)}.\nSources :\n"+"\n".join(q["source"] for q in qs)+"\n"+marker
        file=await render(qs,choices,Path("quiz_output")/f"part{part}",day,part)
        if args.publish:
            for label,fn in [("YouTube",lambda:publish_y(y,prior,marker,title,desc,file)),("Facebook",lambda:publish_f(pid,token,entries,marker,title,desc,file))]:
                try:fn()
                except Exception as e:errors.append(f"{label} partie {part}: {type(e).__name__}");print(errors[-1])
    if errors:raise RuntimeError("; ".join(errors))
if __name__=="__main__":asyncio.run(main())
