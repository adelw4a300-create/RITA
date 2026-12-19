#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RITA — 50s vertical short generator (free stack)
  Config : config.json (idea, script, scenes, voice, title, schedule)
  TTS    : edge-tts (Microsoft neural voices, free)
  Images : pollinations.ai (free, no key) OR custom image_url per scene
  Video  : ffmpeg (Ken Burns + burned-in Arabic subtitles + progress bar)
Output: 1080x1920 MP4, ~50s, ready for YouTube Shorts / TikTok / Reels.
"""
import asyncio, json, os, subprocess, sys, time, urllib.parse, urllib.request

W, H, FPS = 1080, 1920, 30
HERE = os.path.dirname(os.path.abspath(__file__))
FONT = os.path.join(HERE, "fonts", "Cairo.ttf")
OUT = os.path.join(HERE, "out")
os.makedirs(OUT, exist_ok=True)

# ---------------- config ----------------
CFG_PATH = os.path.join(HERE, "config.json")
DEFAULTS = {
    "enabled": True,
    "schedule_time": "08:00",
    "timezone": "Africa/Cairo",
    "voice": "ar-EG-SalmaNeural",
    "voice_rate": "-8%",
    "title": "RITA",
    "intro_sub": "قصة غامضة · ٥٠ ثانية",
    "outro_sub": "فيديو واحد كل يوم",
    "idea": "",
    "script": "",
    "scenes": [],
}


def load_config():
    cfg = dict(DEFAULTS)
    if os.path.exists(CFG_PATH):
        with open(CFG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    return cfg


CFG = load_config()
VOICE = CFG.get("voice") or DEFAULTS["voice"]
VOICE_RATE = CFG.get("voice_rate") or DEFAULTS["voice_rate"]
TITLE = CFG.get("title") or "RITA"
INTRO_SUB = CFG.get("intro_sub") or DEFAULTS["intro_sub"]
OUTRO_SUB = CFG.get("outro_sub") or DEFAULTS["outro_sub"]

# scenes: list of {text, image_prompt, image_url}
SCENES = []
for s in CFG.get("scenes") or []:
    if not isinstance(s, dict):
        continue
    text = (s.get("text") or "").strip()
    if not text:
        continue
    SCENES.append({
        "text": text,
        "image_prompt": (s.get("image_prompt") or "").strip(),
        "image_url": (s.get("image_url") or "").strip(),
    })

if not SCENES:
    # fallback: split script into lines, one scene per line
    lines = [l.strip() for l in (CFG.get("script") or "").splitlines() if l.strip()]
    for l in lines:
        SCENES.append({"text": l, "image_prompt": "", "image_url": ""})

if not SCENES:
    print("ERROR: no scenes and no script in config.json", file=sys.stderr)
    sys.exit(1)

INTRO = 2.2      # seconds of title card
OUTRO = 2.6      # seconds of end card
GAP = 0.35       # silence between scenes


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        print(r.stdout[-2000:], r.stderr[-2000:], file=sys.stderr)
        raise SystemExit(f"cmd failed: {' '.join(cmd[:6])}")
    return r


def dur(path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", path])
    return float(r.stdout.strip())


# ---------------- tts ----------------
async def tts_line(text, voice, path):
    import edge_tts
    c = edge_tts.Communicate(text, voice, rate=VOICE_RATE, boundary="WordBoundary")
    words = []
    with open(path, "wb") as f:
        async for ch in c.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
            elif ch["type"] == "WordBoundary":
                words.append({"t": ch["offset"] / 1e7,
                              "d": ch["duration"] / 1e7,
                              "w": ch["text"]})
    return words


# ---------------- images ----------------
def download(url, path, attempts=3):
    last = None
    for k in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "RITA/1.0"})
            with urllib.request.urlopen(req, timeout=180) as r:
                data = r.read()
            if len(data) > 2000 and data[:2] == b"\xff\xd8":
                with open(path, "wb") as f:
                    f.write(data)
                return
            last = f"bad payload {len(data)}B"
        except Exception as e:
            last = str(e)
        print(f"  custom image retry {k+1}/{attempts} ({last})", flush=True)
        time.sleep(5)
    raise SystemExit(f"custom image download failed: {last}")


def fetch_image(prompt, path, seed, attempts=10):
    """pollinations free tier: 1 image / 45s per network -> retry on 402."""
    if os.path.exists(path) and os.path.getsize(path) > 200000:
        return
    q = urllib.parse.quote(prompt)
    url = (f"https://image.pollinations.ai/prompt/{q}"
           f"?width={W}&height={H}&nologo=true&seed={seed}")
    last = None
    for k in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "RITA/1.0"})
            with urllib.request.urlopen(req, timeout=180) as r:
                data = r.read()
            if len(data) > 20000 and data[:2] == b"\xff\xd8":
                with open(path, "wb") as f:
                    f.write(data)
                return
            last = f"bad payload {len(data)}B"
        except Exception as e:
            last = str(e)
        wait = 50
        print(f"  image {seed}: retry {k+1}/{attempts} in {wait}s ({last})", flush=True)
        time.sleep(wait)
    raise SystemExit(f"image fetch failed for seed {seed}: {last}")


# ---------------- subtitles ----------------
def ass_time(t):
    h = int(t // 3600); m = int(t % 3600 // 60); s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def build_ass(segments, path):
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,Cairo,74,&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,5,3,2,70,70,300,1
Style: Title,Cairo,120,&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,6,4,5,60,60,0,1
Style: Small,Cairo,46,&H00D8D8E8,&H00D8D8E8,&H00101010,&H80000000,0,0,0,0,100,100,0,0,1,3,2,2,60,60,120,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    for s, e, txt in segments:
        txt = txt.replace("\n", "\\N")
        lines.append(f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Sub,,0,0,0,,{{\\fad(180,180)}}{txt}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(head + "\n".join(lines) + "\n")


# ---------------- main ----------------
def main():
    work = os.path.join(OUT, "work")
    os.makedirs(work, exist_ok=True)

    # 1) TTS + images
    audio_paths, words_all, img_paths = [], [], []
    for i, sc in enumerate(SCENES):
        ap = os.path.join(work, f"v{i}.mp3")
        if not os.path.exists(ap):
            w = asyncio.run(tts_line(sc["text"], VOICE, ap))
            json.dump(w, open(os.path.join(work, f"v{i}.json"), "w"), ensure_ascii=False)
        else:
            w = json.load(open(os.path.join(work, f"v{i}.json")))
        audio_paths.append(ap); words_all.append(w)
        ip = os.path.join(work, f"img{i}.jpg")
        if sc["image_url"]:
            if not (os.path.exists(ip) and os.path.getsize(ip) > 2000):
                download(sc["image_url"], ip)
        else:
            prompt = sc["image_prompt"] or "cinematic dark moody scene, vertical composition"
            fetch_image(prompt, ip, seed=100 + i * 7)
        img_paths.append(ip)
        print(f"scene {i}: audio {dur(ap):.2f}s  img {os.path.getsize(ip)//1024}KB", flush=True)

    # 2) timeline
    t = INTRO
    segs, scene_times = [], []
    for i, ap in enumerate(audio_paths):
        d = dur(ap)
        scene_times.append((t, t + d))
        segs.append((t, t + d, SCENES[i]["text"]))
        t += d + GAP
    total = t - GAP + OUTRO
    print(f"total duration: {total:.2f}s", flush=True)

    # 3) concat audio with gaps
    parts = []
    for i, ap in enumerate(audio_paths):
        parts.append(ap)
        if i < len(audio_paths) - 1:
            sil = os.path.join(work, f"gap{i}.mp3")
            if not os.path.exists(sil):
                run(["ffmpeg", "-y", "-f", "lavfi", "-i",
                     "anullsrc=r=24000:cl=mono", "-t", str(GAP), "-q:a", "9", sil])
            parts.append(sil)
    lst = os.path.join(work, "audio.txt")
    with open(lst, "w") as f:
        for p in parts:
            f.write(f"file '{p}'\n")
    voice_track = os.path.join(work, "voice.mp3")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst,
         "-c:a", "libmp3lame", "-q:a", "4", voice_track])

    # 4) subtitles
    ass = os.path.join(work, "subs.ass")
    build_ass(segs, ass)

    # 5) video: one zoompan clip per scene, then concat
    clips = []
    for i, ip in enumerate(img_paths):
        s, e = scene_times[i]
        d = e - s
        frames = max(1, int(round(d * FPS)))
        if i % 2 == 0:
            z = f"zoompan=z='min(zoom+0.0009,1.18)':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS}"
        else:
            z = f"zoompan=z='if(lte(zoom,1.0),1.18,max(1.001,zoom-0.0009))':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS}"
        cp = os.path.join(work, f"clip{i}.mp4")
        run(["ffmpeg", "-y", "-loop", "1", "-i", ip, "-t", f"{d:.3f}",
             "-vf", f"scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2},{z},format=yuv420p",
             "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", cp])
        clips.append(cp)

    # intro + outro cards
    def card(text, sub, path, d):
        run(["ffmpeg", "-y", "-f", "lavfi", "-i",
             f"color=c=0x08080f:s={W}x{H}:d={d}:r={FPS}",
             "-vf", f"drawtext=fontfile={FONT}:text='{text}':fontcolor=white:fontsize=150:"
                    f"x=(w-text_w)/2:y=(h/2)-120:alpha='if(lt(t,0.6),t/0.6,1)',"
                    f"drawtext=fontfile={FONT}:text='{sub}':fontcolor=0x9a9ab0:fontsize=52:"
                    f"x=(w-text_w)/2:y=(h/2)+90:alpha='if(lt(t,0.9),t/0.9,1)'",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", path])

    intro = os.path.join(work, "intro.mp4")
    outro = os.path.join(work, "outro.mp4")
    card(TITLE, INTRO_SUB, intro, INTRO)
    card(TITLE, OUTRO_SUB, outro, OUTRO)

    vlst = os.path.join(work, "video.txt")
    with open(vlst, "w") as f:
        for p in [intro] + clips + [outro]:
            f.write(f"file '{p}'\n")
    silent = os.path.join(work, "silent.mp4")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", vlst,
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", silent])

    # 6) final: subtitles + audio + progress bar
    final = os.path.join(OUT, "rita_short_50s.mp4")
    vf = (f"ass={ass}:fontsdir={os.path.join(HERE,'fonts')},"
          f"drawbox=x=0:y=0:w='iw*t/{total:.3f}':h=10:color=0xff3d7f@0.95:t=fill")
    run(["ffmpeg", "-y", "-i", silent, "-i", voice_track,
         "-filter_complex", f"[0:v]{vf}[v];[1:a]apad,atrim=0:{total:.3f},volume=1.0[a]",
         "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", final])
    print("DONE:", final, f"{os.path.getsize(final)/1e6:.1f} MB", f"{dur(final):.2f}s", flush=True)


if __name__ == "__main__":
    main()
