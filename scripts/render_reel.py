#!/usr/bin/env python3
"""Produce editorial 9:16 Reels from PRE-VERIFIED, free licensed footage.
Uses standard Ubuntu FFmpeg only; never adds copyrighted/trending music.
Fails closed on missing or invalid real video inputs.
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import requests
from PIL import Image, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.media_source import acquire, digest, https_url
from scripts.render_output import output_root, staged_output

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/"content"/"reels"
OUTPUT=output_root(ROOT/"media"/"reels")
WIDTH, HEIGHT, FPS = 1080, 1920, 30
FONT_REG="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_SERIF="/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
VIDEO_HOSTS = {"www.pexels.com", "videos.pexels.com", "cdn.pixabay.com", "upload.wikimedia.org"}


def run(*cmd, cwd=None):
    p=subprocess.run([str(x) for x in cmd],capture_output=True,text=True,timeout=180,cwd=cwd)
    if p.returncode:
        raise RuntimeError(f"Command failed: {p.args[:3]}:\n{p.stderr[-3500:]}")
    return p.stdout

def probe(path):
    p=json.loads(run("ffprobe","-v","error","-show_streams","-show_format","-of","json",path))
    streams=[x for x in p.get("streams",[]) if x.get("codec_type")=="video" and not x.get("disposition", {}).get("attached_pic")]
    if not streams: raise ValueError("Video file has no video stream")
    v=streams[0]
    width,height=int(v.get("width",0)),int(v.get("height",0))
    duration=float(p.get("format",{}).get("duration") or 0)
    if width<650 or height<650 or duration<2.5:
        raise ValueError(f"Unusable source clip: {width}x{height}, {duration:.2f}s")
    return {"width":width,"height":height,"duration":duration,
            "codec":v.get("codec_name"), "pixel_format":v.get("pix_fmt"),
            "fps":v.get("avg_frame_rate"), "sar":v.get("sample_aspect_ratio"),
            "format":p["format"].get("format_name","").split(","),
            "audio_streams":sum(x.get("codec_type")=="audio" for x in p["streams"])}

def download(clip):
    path, sha, data = acquire(clip["download_url"], VIDEO_HOSTS, "video", 240 * 1024 * 1024, probe)
    return path, {"source_sha256": sha, "source_bytes": path.stat().st_size, **data}


def verify_motion(path, start, seconds):
    # Test the actual source segment before adding any graphics or duplicating frames.
    frames = run("ffmpeg", "-v", "error", "-ss", start, "-i", path, "-t", seconds,
                 "-map", "0:V:0", "-an", "-vf", "fps=4,scale=128:-2", "-f", "framemd5", "-")
    hashes = {row.rsplit(",", 1)[-1].strip() for row in frames.splitlines() if not row.startswith("#")}
    if len(hashes) < 3:
        raise ValueError("Selected source segment has no usable frame motion")


def validate_export(path, expected_duration):
    meta = probe(path)
    if (meta["width"], meta["height"], meta["codec"], meta["pixel_format"], meta["fps"], meta["sar"], meta["audio_streams"]) != (
        WIDTH, HEIGHT, "h264", "yuv420p", f"{FPS}/1", "1:1", 0
    ) or "mp4" not in meta["format"]:
        raise ValueError("Expected silent 1080×1920 H.264 MP4 with square pixels at 30 fps")
    if abs(meta["duration"] - expected_duration) > 0.5:
        raise ValueError(f"Video is incomplete: {meta['duration']:.2f}s vs {expected_duration:.2f}s expected")
    if path.stat().st_size > 38 * 1024 * 1024:
        raise ValueError("Final Reel file exceeds GitHub upload quality/size cap")
    return meta


def wrap_text(message, max_width=865, fontsize=57, max_lines=2, face_path=FONT_SERIF):
    face=ImageFont.truetype(face_path,fontsize)
    if "\n" in str(message):
        explicit=str(message).splitlines()
        if len(explicit)>max_lines or any(face.getlength(line)>max_width for line in explicit):
            raise ValueError("Explicit overlay lines exceed mobile safe area")
        return "\n".join(explicit)
    lines=[]
    buf=""
    for word in str(message).split():
        proposal=(buf+" "+word).strip()
        if face.getlength(proposal)<=max_width:
            buf=proposal
        else:
            if buf: lines.append(buf)
            if face.getlength(word)>max_width: raise ValueError(f"On-screen word exceeds safe width: {word}")
            buf=word
    if buf:lines.append(buf)
    if len(lines)>max_lines:raise ValueError(f"Overlay too long at mobile size: {message}")
    return "\n".join(lines)

def text_file(tmp_dir,name,value):
    filename=tmp_dir/(name+".txt")
    filename.write_text(value,encoding="utf-8")
    return filename

def textfilter(path,size,y,color="white",font=FONT_BOLD,center=False):
    # drawtext textfile and precise fixed margins maintain accessibility and safe framing
    x="(w-text_w)/2" if center else "90"
    return f"drawtext=fontfile={font}:textfile={path.name}:expansion=none:fontsize={size}:fontcolor={color}:x={x}:y={y}:line_spacing=12:shadowcolor=black@0.65:shadowx=2:shadowy=3"

def validate_shots(brief):
    clips = brief["clips"]
    minimum = 7 if brief.get("editorial_version", 0) >= 8 else 5
    if not minimum <= len(clips) <= 10:
        raise ValueError(f"Reels require {minimum}–10 distinct shots")
    if len({x["page_url"] for x in clips}) != len(clips) or len({x["download_url"] for x in clips}) != len(clips):
        raise ValueError("Duplicate footage cannot satisfy the shot minimum")
    if len(brief.get("caption", "")) > 2200:
        raise ValueError("Instagram caption exceeds 2200 characters")
    if brief.get("editorial_version", 0) >= 7:
        for clip in clips:
            for field in ("location_evidence", "reader_value", "distinct_contribution"):
                if len(clip.get(field, "").strip()) < 35:
                    raise ValueError(f"V7 shot lacks substantive {field}")
        if sum(bool(x.get("overlay", "").strip()) for x in clips) < 3:
            raise ValueError("V7 video needs useful on-screen context beyond a hook and CTA")

def main(postfile):
    brief=json.loads(postfile.read_text(encoding="utf-8"))
    required=("reel_number","slug","destination","hook","caption","editorial_intent","share_reason","clips","fact_sources")
    for key in required:
        if not brief.get(key):raise ValueError(f"Missing {key}")
    if not re.fullmatch(r"[0-9]{3}-[a-z0-9-]+",brief["slug"]):raise ValueError("Bad slug")
    clips=brief["clips"]
    discovery=brief.get("treatment")=="discovery_v1"
    if brief.get("treatment") == "photo_slideshow_v1":
        raise ValueError("Photo slideshow Reels are retired")
    validate_shots(brief)
    for clip in clips:
        for k in ("page_url","photographer","license","description","download_url","activity_source"):
            if not clip.get(k):raise ValueError(f"Missing source field {k}")
        if clip["license"] not in ("Pexels License","CC BY 4.0","CC BY-SA 4.0"):
            raise ValueError("Unsupported/unverified video license")
        if clip["activity_source"] not in brief["fact_sources"]:
            raise ValueError("No independent activity/fact source")
        page = https_url(clip["page_url"], {"www.pexels.com", "commons.wikimedia.org"})
        if not page.path.startswith("/video/" if page.hostname == "www.pexels.com" else "/wiki/File:"):
            raise ValueError("Video page URL must point at the original source")
        if clip["photographer"].strip().casefold() not in brief["caption"].casefold() or not clip["photographer"].strip():
            raise ValueError(f"Missing public footage credit: {clip['photographer']}")
        if clip["license"].startswith("CC "):
            if not all(clip.get(k, "").strip() for k in ("license_url", "credit_line", "changes")):
                raise ValueError("Creative Commons footage requires attribution, licence and changes")
            https_url(clip["license_url"])
        if not isinstance(clip.get("overlay"),str) or (not discovery and not clip["overlay"]):
            raise ValueError("Overlay must be text; blank only in discovery treatment")
        if not 0<=float(clip.get("crop_x",0.5))<=1:raise ValueError("Invalid crop anchor")
        if len(clip["overlay"])>68:raise ValueError("Text too long for 9:16 Reel overlay")
        https_url(clip["download_url"], VIDEO_HOSTS)
    if brief.get("audio_policy") != "no_music":
        raise ValueError("Owner requires no music on all new Reel exports")

    overlays = [
        wrap_text(clip["overlay"], fontsize=(56 if i == 0 else 58 if i == len(clips) - 1 else 53) if discovery else 57,
                  face_path=FONT_BOLD if discovery else FONT_SERIF)
        for i, clip in enumerate(clips)
    ]
    if discovery:
        location = wrap_text((brief.get("country_label") or brief["destination"]).upper(),
                             fontsize=29, max_lines=1, face_path=FONT_BOLD)
    else:
        location = wrap_text(brief["destination"].split(",")[0].upper(), max_width=900, fontsize=74)

    with staged_output(OUTPUT / brief["slug"]) as output:
        render_reel(postfile, brief, output, discovery, overlays, location)


def render_reel(postfile, brief, output, discovery, overlays, location):
    clips = brief["clips"]
    temp = output / "_work"
    temp.mkdir()
    pieces=[]
    evidence=[]
    try:
        for i,clip in enumerate(clips):
            try:
                src, meta = download(clip)
                if any(item["source_sha256"] == meta["source_sha256"] for item in evidence):
                    raise ValueError("Duplicate source footage bytes")
                start = float(clip.get("start", 0))
                seconds = float(clip.get("seconds", 3.4))
                if not (0 <= start and 2.5 <= seconds <= 6 and start + seconds <= meta["duration"] + 0.03):
                    raise ValueError(f"Segment {start}+{seconds}s exceeds source duration {meta['duration']}s or permitted length")
                verify_motion(src, start, seconds)
            except requests.RequestException as exc:
                raise requests.RequestException(f"Shot {i+1} ({clip['description']}): {exc}") from exc
            except (ValueError, RuntimeError, OSError) as exc:
                raise ValueError(f"Shot {i+1} ({clip['description']}): {exc}") from exc
            txt = text_file(temp, f"caption{i}", overlays[i])
            brand = text_file(temp, f"brand{i}", "@yourtravelatlas" if discovery else "YOUR TRAVEL ATLAS")
            # 9:16 full bleed, intentional text only in safe bands.
            filters=[
                "scale=1080:1920:force_original_aspect_ratio=increase",
                f"crop=1080:1920:x=(iw-ow)*{float(clip.get('crop_x',0.5))}:y=(ih-oh)/2",
                "setsar=1",
                "format=yuv420p",
            ]
            if discovery:
                filters.append(textfilter(brand,28,163,font=FONT_REG))
                # Strongly legible editorial lower third: full width graded dark backdrop,
                # large bold face and a clear location kicker on the opening scene.
                filters.append("drawbox=x=0:y=1135:w=iw:h=475:color=black@0.44:t=fill")
                if i==0:
                    kicker = text_file(temp, "kicker", location)
                    filters.append(textfilter(kicker,29,1215,font=FONT_BOLD,center=True))
                    for j,line in enumerate(txt.read_text().splitlines()):
                        filters.append(textfilter(text_file(temp,f"introline{i}_{j}",line),56,1290+j*85,font=FONT_BOLD,center=True))
                elif clip["overlay"]:
                    is_last=(i==len(clips)-1)
                    for j,line in enumerate(txt.read_text().splitlines()):
                        filters.append(textfilter(text_file(temp,f"line{i}_{j}",line),58 if is_last else 53,1355+j*75,font=FONT_BOLD,center=True))
            else:
                destination = text_file(temp, "destination", location)
                filters.extend([
                    textfilter(brand,28,153,font=FONT_REG),
                    textfilter(destination,74,229,font=FONT_SERIF),
                    textfilter(txt,57,1405,font=FONT_SERIF),
                ])
            # End of layout; no clip counts, no carousel issue numbers.
            piece=temp/f"piece{i:02d}.mp4"
            run("ffmpeg","-hide_banner","-loglevel","error","-y",
                "-ss",clip.get("start",0),"-i",src,"-map","0:V:0","-t",str(seconds),
                "-vf",",".join(filters),"-an","-r",str(FPS),
                "-c:v","libx264","-threads","2","-preset","veryfast","-crf","24",
                "-pix_fmt","yuv420p","-movflags","+faststart",
                str(piece), cwd=temp)
            pieces.append(piece)
            evidence.append({
                "page_url":clip["page_url"],"download_url":clip["download_url"],"photographer":clip["photographer"],
                "license":clip["license"],"description":clip["description"],
                "activity_source":clip["activity_source"],"overlay":clip["overlay"],
                "clip_seconds":round(seconds,2),"start":float(clip.get("start",0)),
                "crop_x":float(clip.get("crop_x",0.5)),"location_evidence":clip.get("location_evidence"),
                "reader_value":clip.get("reader_value"),"distinct_contribution":clip.get("distinct_contribution"),**meta,
            })
            evidence[-1].update({key: clip[key] for key in ("license_url", "credit_line", "changes") if key in clip})
            print(f"  {i+1}/{len(clips)} {clip['description']} ({seconds:.2f}s)",flush=True)
        concat=temp/"files.txt"
        concat.write_text("".join(f"file '{p.name}'\n" for p in pieces),encoding="utf-8")
        final = output / "reel.mp4"
        run("ffmpeg","-hide_banner","-loglevel","error","-y","-f","concat","-safe","1",
            "-i",concat,"-map","0:V:0","-c:v","copy","-an","-movflags","+faststart",final)
        final_meta = validate_export(final, sum(item["clip_seconds"] for item in evidence))
        duration = final_meta["duration"]
        # Silent audio is an intentional editorial default, not unlicensed music.
        manifest={
            "reel_number":brief["reel_number"],"slug":brief["slug"],"destination":brief["destination"],
            "hook":brief["hook"],"status":"rendered-not-published",
            "editorial_version":brief.get("editorial_version",0),
            "brief_sha256":hashlib.sha256(postfile.read_bytes()).hexdigest(),
            "video_sha256":digest(final),
            "treatment":brief.get("treatment","legacy"),
            "shot_count_exception":brief.get("shot_count_exception"),
            "editorial_intent":brief["editorial_intent"],"share_reason":brief["share_reason"],
            "caption":brief["caption"],"fact_sources":brief["fact_sources"],
            "audio_policy":"no_music",
            "audio_streams":0,
            "video":"reel.mp4",
            "width":WIDTH,"height":HEIGHT,"fps":FPS,
            "duration_seconds":round(duration,2),"size_bytes":final.stat().st_size,
            "clips":evidence
        }
        (output/"manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
        (output/"caption.txt").write_text(brief["caption"]+"\n",encoding="utf-8")
        # Generate an opening cover and a multi-frame review contact sheet.
        thumbnails=[]
        middle=0.0
        for i,clip in enumerate(clips):
            mid=middle+evidence[i]["clip_seconds"]/2
            frame=temp/f"frame{i}.jpg"
            run("ffmpeg","-hide_banner","-loglevel","error","-y","-ss",str(mid),
                "-i",str(final),"-frames:v","1",str(frame))
            original=Image.open(frame).convert("RGB")
            thumbnails.append(original.resize((540,960),Image.Resampling.LANCZOS))
            middle += evidence[i]["clip_seconds"]
        contact=Image.new("RGB",(1080,960*((len(thumbnails)+1)//2)),(25,28,30))
        for i,frame in enumerate(thumbnails):
            contact.paste(frame,((i%2)*540,(i//2)*960))
        contact.save(output/"storyboard.jpg",quality=86,optimize=True)
        shutil.copy2(temp/"frame0.jpg",output/"cover.jpg")
        print("WROTE",final,f"{duration:.2f}s", "with no music or audio stream",flush=True)
    finally:
        shutil.rmtree(temp,ignore_errors=True)

def render_is_current(path, brief):
    output = OUTPUT / brief["slug"]
    try:
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        video = output / "reel.mp4"
        if (manifest["brief_sha256"] != digest(path) or manifest["video_sha256"] != digest(video)
                or len(manifest["clips"]) != len(brief["clips"])
                or (output / "caption.txt").read_text(encoding="utf-8") != brief["caption"] + "\n"):
            return False
        validate_export(video, sum(clip["clip_seconds"] for clip in manifest["clips"]))
        for name, dimensions in (("cover.jpg", (WIDTH, HEIGHT)), ("storyboard.jpg", (1080, 960 * ((len(brief["clips"]) + 1) // 2)))):
            with Image.open(output / name) as image:
                if image.format != "JPEG" or image.size != dimensions:
                    return False
                image.verify()
        return True
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError):
        return False


def batch():
    slugs = sys.argv[1:]
    if any(not re.fullmatch(r"[0-9]{3}-[a-z0-9-]+", slug) for slug in slugs):
        raise ValueError("Expected Reel slugs from content/reels")
    files = [SOURCE / f"{slug}.json" for slug in slugs] if slugs else sorted(SOURCE.glob("*.json"))
    errors = []
    for path in files:
        try:
            brief = json.loads(path.read_text(encoding="utf-8"))
            if brief.get("editorial_status") in {"rejected", "revision_required"} or brief.get("treatment") == "photo_slideshow_v1":
                print(f"SKIP RETIRED OR REJECTED REEL: {path.name}", flush=True)
                continue
            if OUTPUT == ROOT / "media" / "reels" and (brief.get("editorial_status") == "approved_scheduled"
                    or brief["reel_number"] in (3, 4)):
                print(f"PRESERVE HISTORIC OR BOOKED REEL: {path.name}", flush=True)
                continue
            if not slugs and render_is_current(path, brief):
                print(f"UNCHANGED VERIFIED REEL: {path.name}", flush=True)
                continue
            main(path)
        except (requests.RequestException, OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
            errors.append({"slug": path.stem, "status": "blocked_source_download" if isinstance(exc, requests.RequestException) else "blocked_render", "reason": str(exc)[:4000]})
            print(f"BLOCKED: {path.name}: {exc}", flush=True)
    report = (ROOT / "review" if OUTPUT == ROOT / "media" / "reels" else OUTPUT) / "reel-errors.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(errors, indent=2) + "\n")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(batch())
