"""Describe a video in words: paste a link (YouTube, Shorts, TikTok, anything yt-dlp reads) or give a file.

usage: az describe URL_OR_FILE [OUTDIR] [--by auto|claude|ollama|none] [--max-frames N] [--yes]

  1. download   yt-dlp (skipped for a local file)                      -> OUTDIR/video.mp4
  2. frames     ffmpeg: one at every cut, plus one every --every s      -> OUTDIR/frames/t012.40.jpg, contact.jpg
  3. speech     Parakeet, offline (skipped if the model is not here)    -> OUTDIR/transcript.txt
  4. describe   a vision model reads the frames and the transcript      -> OUTDIR/description.md
       claude   Anthropic API (paid: the cost is estimated and asked before anything is sent; --yes skips the ask)
       ollama   a local vision model on this computer (free; default model qwen2.5vl, --ollama-model to change)
       none     no model: writes OUTDIR/prompt.md beside the frames, to paste with them into any chat
     auto picks ollama if it is running, else claude if the anthropic package and a key/sign-in are present, else none.

description.md: what it is, a timestamped shot list (framing, camera move, subject, on-screen text, sound), the
look (palette, light, texture, type), pacing and editing, audio, and a ready-to-paste prompt to make something
in the same style. Runs anywhere with Python 3.10+, ffmpeg and `pip install yt-dlp` (plus `anthropic` for Claude).
"""
import argparse, base64, json, os, re, shutil, subprocess, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = "claude-opus-5-5"
PRICE_IN, PRICE_OUT = 4.00, 20.00          # $ per million tokens for MODEL (check current prices before relying on it)
OLLAMA = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")


def die(msg):
    sys.exit(f"describe: {msg}")


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def is_url(s):
    return re.match(r"https?://", s) is not None


# 1. download ------------------------------------------------------------------------------------------------
def download(url, out):
    os.makedirs(out, exist_ok=True)
    dest = os.path.join(out, "video.mp4")
    if os.path.exists(dest):
        print(f"· already downloaded: {dest}")
        return dest
    cmd = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-progress", "--write-info-json",
           "-f", "bv*[height<=1080]+ba/b[height<=1080]/b", "--merge-output-format", "mp4",
           "-o", os.path.join(out, "video.%(ext)s"), url]
    if not shutil.which("deno") and shutil.which("node"):
        cmd[3:3] = ["--js-runtimes", "node"]     # YouTube needs a JS runtime; yt-dlp looks for deno by default
    print("· downloading with yt-dlp …")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode or not os.path.exists(dest):
        tail = (r.stderr or r.stdout).strip().splitlines()[-6:]
        hint = ("\n  yt-dlp is not installed: pip install -U 'yt-dlp[default]'" if "No module named yt_dlp" in r.stderr
                else "\n  if YouTube refuses: update yt-dlp (pip install -U 'yt-dlp[default]'), or add "
                     "--cookies-from-browser chrome via YTDLP_ARGS, or download the video yourself and pass the file")
        die("download failed:\n  " + "\n  ".join(tail) + hint)
    return dest


def info_of(out):
    p = os.path.join(out, "video.info.json")
    if not os.path.exists(p):
        return {}
    j = json.load(open(p, encoding="utf-8"))
    return {k: j.get(k) for k in ("title", "uploader", "channel", "upload_date", "duration", "view_count",
                                  "description", "tags", "webpage_url") if j.get(k)}


# 2. frames --------------------------------------------------------------------------------------------------
def probe(path):
    j = json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]).stdout)
    v = next((s for s in j["streams"] if s["codec_type"] == "video"), None)
    if not v:
        die(f"{path} has no video stream")
    n, d = (v.get("avg_frame_rate") or "0/1").split("/")
    return {"duration": float(j["format"]["duration"]), "width": v["width"], "height": v["height"],
            "fps": round(float(n) / float(d or 1), 2) if float(d or 1) else 0,
            "audio": any(s["codec_type"] == "audio" for s in j["streams"])}


def cuts(path, threshold):
    """Times of every cut/scene change (ffmpeg's scene score)."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-an", "-vf",
                        f"select='gt(scene,{threshold})',showinfo", "-f", "null", "-"], capture_output=True, text=True)
    return [float(t) for t in re.findall(r"pts_time:([0-9.]+)", r.stderr)]


def pick_times(duration, cut_times, every, max_frames):
    """A frame just after every cut, plus a steady sample away from the cuts, thinned evenly to max_frames."""
    at_cuts = []                                      # one frame per cut, even when a dissolve scores twice
    for t in sorted({0.05} | {min(duration - 0.05, c + 0.15) for c in cut_times}):
        if not at_cuts or t - at_cuts[-1] >= 0.4:
            at_cuts.append(t)
    steady, t = [], every
    while t < duration - 0.1:
        if all(abs(t - c) >= 0.4 for c in at_cuts):
            steady.append(t)
        t += every
    ts = sorted(at_cuts + steady)
    if len(ts) > max_frames:                          # thin evenly, keeping first and last
        keep = sorted({round(i * (len(ts) - 1) / (max_frames - 1)) for i in range(max_frames)})
        ts = [ts[i] for i in keep]
    return ts


def grab(path, times, out, long_side):
    d = os.path.join(out, "frames")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    files = []
    for t in times:
        f = os.path.join(d, f"t{t:06.2f}.jpg")
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
             "-vf", f"scale='if(gt(iw,ih),{long_side},-2)':'if(gt(iw,ih),-2,{long_side})'", "-q:v", "3", f])
        if os.path.exists(f):
            files.append((t, f))
    return files


def contact_sheet(frames, out, cols=6):
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    ims = [Image.open(f) for _, f in frames]
    w = 240
    h = round(w * ims[0].height / ims[0].width)
    rows = -(-len(ims) // cols)
    sheet = Image.new("RGB", (cols * w, rows * (h + 18)), "white")
    dr = ImageDraw.Draw(sheet)
    for i, ((t, _), im) in enumerate(zip(frames, ims)):
        x, y = (i % cols) * w, (i // cols) * (h + 18)
        sheet.paste(im.resize((w, h)), (x, y + 18))
        dr.text((x + 4, y + 3), f"{t:.1f}s", fill="black")
    p = os.path.join(out, "contact.jpg")
    sheet.save(p, quality=85)
    return p


# 3. speech --------------------------------------------------------------------------------------------------
def transcript(path, out):
    sys.path.insert(0, HERE)
    try:
        import align
        if not os.path.exists(os.path.join(align.PARAKEET_DIR, "encoder.int8.onnx")):
            raise ImportError("no Parakeet model")
        words = align.transcribe(align.load_audio(path))
    except (ImportError, SystemExit) as e:
        print(f"· speech: skipped ({e or 'Parakeet not available'}); the model will only see pictures")
        return None
    lines, cur = [], []
    for w in words:                      # one line per phrase: break at pauses over 0.6 s
        if cur and w[0] - cur[-1][1] > 0.6:
            lines.append(cur)
            cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    text = "\n".join(f"[{ln[0][0]:6.2f}–{ln[-1][1]:6.2f}] " + " ".join(w[2].strip() for w in ln) for ln in lines)
    open(os.path.join(out, "transcript.txt"), "w", encoding="utf-8").write(text + "\n")
    json.dump(words, open(os.path.join(out, "words.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print(f"· speech: {len(words)} words heard" + ("" if words else " (music, effects or silence only)"))
    return text


# 4. describe ------------------------------------------------------------------------------------------------
BRIEF = """You are a film editor and art director writing a precise text description of a short video, for someone \
who cannot see it and wants to understand or recreate it. You get frames sampled from the video (each labelled with \
its time; one is taken just after every cut), the measured facts, and a speech transcript if there was speech. \
Describe only what the frames, facts and transcript show; when you infer (a camera move between two frames, music \
you cannot hear), say it is inferred. Never invent a title, creator or song name.

Write Markdown with these sections:
## In one paragraph
What the video is, who or what is in it, what happens, its mood and its apparent purpose.
## Shot list
A table: time range | shot (framing, angle, lens feel) | what is on screen | movement (camera and subject) | \
text on screen (quote it exactly) | sound / words (from the transcript). One row per shot; merge frames of one shot.
## Look
Palette (name the colours), light, texture and grain, rendering (live action, 3D, 2D, AI-generated, illustration, \
engraving …), typography and graphics, aspect ratio and framing habits.
## Pacing and editing
Number of shots, average shot length, how cuts and transitions are made, where the hook is, how it ends or loops.
## Audio
Narration, voice character, dialogue, music, sound effects, as far as the transcript and pictures show; mark guesses.
## Recreate it
A ready-to-paste prompt (one paragraph) for a video generator that would produce something in the same style, then \
a short beat list with times."""


def facts_text(meta, info, n_cuts, frames):
    f = [f"Duration {meta['duration']:.2f} s, {meta['width']}x{meta['height']}, {meta['fps']} fps, "
         f"{'with' if meta['audio'] else 'no'} audio track.",
         f"Cuts detected by ffmpeg: {n_cuts} (so about {n_cuts + 1} shots). Frames sent: {len(frames)}."]
    if info:
        f.append("Platform metadata (written by the uploader, may be inaccurate): " +
                 json.dumps({k: (v[:1500] if isinstance(v, str) else v) for k, v in info.items()}, ensure_ascii=False))
    return "\n".join(f)


def jpeg_b64(p):
    return base64.standard_b64encode(open(p, "rb").read()).decode()


def image_tokens(p):
    try:
        from PIL import Image
        w, h = Image.open(p).size
    except ImportError:
        w, h = 768, 432
    return w * h / 750


def by_claude(frames, facts, speech, yes):
    try:
        import anthropic
    except ImportError:
        die("the Claude option needs the anthropic package: pip install anthropic")
    tokens_in = sum(image_tokens(f) for _, f in frames) + (len(BRIEF) + len(facts) + len(speech or "")) / 3.5
    est_out = 6000                                   # description plus thinking, typical
    cost = tokens_in / 1e6 * PRICE_IN + est_out / 1e6 * PRICE_OUT
    print(f"· Claude ({MODEL}): about {tokens_in / 1000:.0f}k tokens in, {est_out / 1000:.0f}k out "
          f"≈ ${cost:.2f} (estimate at ${PRICE_IN:g}/${PRICE_OUT:g} per million tokens)")
    if not yes:
        if not sys.stdin.isatty():
            die("this would spend money: run again with --yes to allow it")
        if input("  send it? [y/N] ").strip().lower() not in ("y", "yes"):
            die("not sent")
    content = []
    for t, f in frames:
        content.append({"type": "text", "text": f"Frame at {t:.2f} s:"})
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": jpeg_b64(f)}})
    content.append({"type": "text", "text": facts + "\n\nTranscript:\n" + (speech or "(no speech detected or no "
                    "speech model available)") + "\n\nWrite the description."})
    client = anthropic.Anthropic()
    try:
        with client.beta.messages.stream(
                model=MODEL, max_tokens=64000, system=BRIEF,
                thinking={"type": "adaptive"}, output_config={"effort": "high"},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                messages=[{"role": "user", "content": content}]) as stream:
            msg = stream.get_final_message()
    except anthropic.AuthenticationError:
        die("no Anthropic credentials: run  ant auth login  (or set ANTHROPIC_API_KEY)")
    except anthropic.RateLimitError as e:
        die(f"rate limited, try again shortly: {e}")
    except anthropic.APIStatusError as e:
        die(f"the API refused the request ({e.status_code}): {e.message}")
    except anthropic.APIConnectionError as e:
        die(f"cannot reach the Anthropic API: {e}")
    if msg.stop_reason == "refusal":
        die("the model declined to describe this video")
    u = msg.usage
    real = u.input_tokens / 1e6 * PRICE_IN + u.output_tokens / 1e6 * PRICE_OUT
    print(f"· used {u.input_tokens} tokens in, {u.output_tokens} out ≈ ${real:.2f}")
    return "".join(b.text for b in msg.content if b.type == "text")


def ollama_up():
    try:
        with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=2) as r:
            return [m["name"] for m in json.load(r).get("models", [])]
    except OSError:
        return None


def by_ollama(frames, facts, speech, model):
    have = ollama_up()
    if have is None:
        die(f"Ollama is not running at {OLLAMA} (install it from ollama.com, then: ollama pull {model})")
    if not any(m.split(":")[0] == model.split(":")[0] for m in have):
        die(f"Ollama has no {model}: run  ollama pull {model}")
    # small local models handle fewer images well: send at most 16, the contact sheet covers the rest
    step = max(1, -(-len(frames) // 16))
    sent = frames[::step]
    labels = ", ".join(f"image {i + 1} = {t:.2f} s" for i, (t, _) in enumerate(sent))
    body = {"model": model, "stream": False, "options": {"num_ctx": 32768},
            "messages": [{"role": "system", "content": BRIEF},
                         {"role": "user", "content": f"Frames in order ({labels}).\n{facts}\n\nTranscript:\n"
                          f"{speech or '(none)'}\n\nWrite the description.",
                          "images": [jpeg_b64(f) for _, f in sent]}]}
    print(f"· {model} via Ollama, {len(sent)} frames (free, local; can take a few minutes) …")
    req = urllib.request.Request(OLLAMA + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        return json.load(r)["message"]["content"]


def claude_ready():
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return os.path.isdir(os.path.expanduser("~/.config/anthropic"))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("source", help="a link or a video file")
    ap.add_argument("out", nargs="?", help="output folder (default: described/<video id or file name>)")
    ap.add_argument("--by", default="auto", choices=["auto", "claude", "ollama", "none"])
    ap.add_argument("--ollama-model", default="qwen2.5vl")
    ap.add_argument("--max-frames", type=int, default=40)
    ap.add_argument("--every", type=float, help="steady sample interval in s (default: duration/24, 1–5 s)")
    ap.add_argument("--scene", type=float, default=0.3, help="cut sensitivity, 0–1 (lower finds more cuts)")
    ap.add_argument("--long-side", type=int, default=768, help="frame size sent to the model")
    ap.add_argument("--yes", action="store_true", help="allow a paid model call without asking")
    o = ap.parse_args()
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            die(f"{tool} is not installed (macOS: brew install ffmpeg; Windows: winget install ffmpeg)")

    if is_url(o.source):
        m = re.search(r"(?:v=|youtu\.be/|shorts/|video/)([\w-]{6,})", o.source)
        out = o.out or os.path.join("described", m.group(1) if m else "video")
        path = download(o.source, out)
    else:
        if not os.path.exists(o.source):
            die(f"no such file: {o.source}")
        out = o.out or os.path.join("described", os.path.splitext(os.path.basename(o.source))[0])
        os.makedirs(out, exist_ok=True)
        path = o.source
    info = info_of(out)
    meta = probe(path)
    print(f"· {meta['duration']:.1f} s, {meta['width']}x{meta['height']}, {meta['fps']} fps"
          + (f" — “{info['title']}”" if info.get("title") else ""))

    ct = cuts(path, o.scene)
    every = o.every or min(5.0, max(1.0, meta["duration"] / 24))
    frames = grab(path, pick_times(meta["duration"], ct, every, o.max_frames), out, o.long_side)
    sheet = contact_sheet(frames, out)
    print(f"· {len(ct)} cuts, {len(frames)} frames in {out}/frames" + (", contact sheet contact.jpg" if sheet else ""))

    speech = transcript(path, out) if meta["audio"] else None
    facts = facts_text(meta, info, len(ct), frames)

    by = o.by
    if by == "auto":
        by = "ollama" if ollama_up() else "claude" if claude_ready() else "none"
        print(f"· describing with: {by}")
    if by == "none":
        p = os.path.join(out, "prompt.md")
        open(p, "w", encoding="utf-8").write(
            BRIEF + "\n\n---\n" + facts + "\n\nFrames: the attached images, named by time in seconds (t012.40.jpg = "
            "12.40 s).\n\nTranscript:\n" + (speech or "(none)") + "\n\nWrite the description.\n")
        print(f"done: no model used. Paste {p} into a chat with the images in {out}/frames (or contact.jpg).")
        return
    text = by_claude(frames, facts, speech, o.yes) if by == "claude" else by_ollama(frames, facts, speech,
                                                                                    o.ollama_model)
    head = f"# {info.get('title') or os.path.basename(o.source)}\n\n" \
           f"Source: {info.get('webpage_url') or o.source}  \nDescribed by: {MODEL if by == 'claude' else o.ollama_model}" \
           f" from {len(frames)} frames" + (" and a transcript" if speech else "") + "\n\n"
    p = os.path.join(out, "description.md")
    open(p, "w", encoding="utf-8").write(head + text.strip() + "\n")
    print(f"done: {p}")


if __name__ == "__main__":
    main()
