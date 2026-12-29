"""Choose a video for the website. Input files are always read-only."""
import json
import math
import subprocess
from io import BytesIO
from pathlib import Path

from PIL import Image

MIN_VMAF = 95.0
INPUT_FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm"
CODECS = {
    "mp4": "-c:v libx264 -preset slow -crf 21 -threads 4 -movflags +faststart -c:a aac",
    "webm": ("-c:v libvpx-vp9 -b:v 0 -crf 31 -deadline good -cpu-used 2 "
             "-threads 5 -tile-columns 1 -row-mt 1 -c:a libopus"),
}


def ffmpeg(*args, work):
    # The pinned build includes libvmaf on both the runner and macOS.
    from imageio_ffmpeg import get_ffmpeg_exe
    return subprocess.check_output(
        [get_ffmpeg_exe(), "-nostdin", "-v", "error", "-xerror", "-y",
         "-protocol_whitelist", "file", "-format_whitelist", INPUT_FORMATS, "-threads", "3", *args],
        cwd=work, timeout=900,
    )


def dimensions(source):
    # Decode after autorotation and account for non-square pixels.
    frame = ffmpeg("-i", source, "-map", "0:v:0", "-frames:v", "1",
                   "-vf", "scale='min(iw,1280)':'min(ih,1280)':force_original_aspect_ratio=decrease:"
                   "force_divisible_by=2:reset_sar=1", "-c:v", "ppm", "-f", "image2pipe", "-",
                   work=source.parent)
    with Image.open(BytesIO(frame)) as image:
        return image.size


def sizes(reference):
    yield reference
    if max(reference) > 960:
        yield tuple(max(2, round(side * 480 / max(reference)) * 2) for side in reference)


def measure(source, candidate, reference):
    # Use one reference size for ALL candidates, including the 960px renditions.
    # Align decoded frames by index (WebM and MP4 use different time bases).
    w, h = reference
    norm = f"scale={w}:{h}:flags=lanczos,setsar=1,format=yuv420p,settb=AVTB,setpts=N/(30*TB)"
    graph = (f"[0:v:0]{norm}[a];[1:v:0]{norm},split[b][count];"
             "[a][b]libvmaf=n_threads=4:log_fmt=json:log_path=score.json:shortest=1[score]")
    work = candidate.parent
    log = work / "score.json"
    log.unlink(missing_ok=True)
    progress = ffmpeg("-i", candidate, "-protocol_whitelist", "file", "-format_whitelist", INPUT_FORMATS,
                      "-threads", "3", "-i", source,
                      "-filter_complex_threads", "3", "-filter_complex", graph,
                      "-map", "[count]", "-map", "[score]", "-fps_mode", "passthrough", "-enc_time_base", "filter",
                      "-progress", "pipe:1", "-f", "null", "-", work=work)
    result = json.loads(log.read_bytes())
    # Count the entire reference independently, even if the candidate is truncated.
    frames = [int(line[6:]) for line in progress.splitlines() if line.startswith(b"frame=")]
    if not frames or not frames[-1] or frames[-1] != len(result["frames"]):
        raise ValueError("Неполная проверка кадров")
    score = float(result["pooled_metrics"]["vmaf"]["mean"])
    if not math.isfinite(score) or not 0 <= score <= 100:
        raise ValueError("Некорректная оценка VMAF")
    return score


def select(source, candidates, quality):
    """Stop as soon as the smallest eligible rendition is known. Ties keep the source."""
    original_size = source.stat().st_size
    for candidate in sorted(candidates, key=lambda path: path.stat().st_size):
        size = candidate.stat().st_size
        if not size:
            raise ValueError("Пустая копия")
        if size >= original_size:
            break
        score = quality(candidate)
        if MIN_VMAF <= score <= 100:
            return candidate, score
    return source, 100.0


def inputs(source, size):
    w, h = size
    return ["-i", source, "-map", "0:v:0", "-map_metadata", "-1",
            "-vf", f"scale={w}:{h}:flags=lanczos,setsar=1,format=yuv420p",
            "-fps_mode", "passthrough", "-g", "90"]


def light_copies(source, work, reference, kbps):
    # Two-pass alternatives from the Alexandria comparison. Only try a target
    # below the input bitrate, allowing room for audio and container overhead.
    if max(reference) < 960 or kbps < 900:
        return
    high = kbps >= 4000 and max(reference) == 1280
    size = reference if high else list(sizes(reference))[-1]
    rate = "3200k" if high else "720k"
    for extension in CODECS:
        mp4 = extension == "mp4"
        dest = work / f"light.{extension}"
        for number in (1, 2):
            options = (["-c:v", "libx264", "-preset", "medium", "-threads", "3"] if mp4 else
                       ["-c:v", "libvpx-vp9", "-deadline", "good", "-cpu-used", "4" if number == 1 else "3",
                        "-threads", "4", "-tile-columns", "1", "-row-mt", "1"])
            output = ["-an", "-f", "null", "-"]
            if number == 2:
                output = ["-map", "0:a:0?", "-c:a", "aac" if mp4 else "libopus", "-b:a", "96k"]
                if mp4:
                    output.extend(["-movflags", "+faststart"])
                output.append(dest)
            ffmpeg(*inputs(source, size), *options, "-pass", str(number), "-passlogfile", extension,
                   "-b:v", rate, *output, work=work)
        yield dest


def choose_video(source: Path, work: Path):
    source, work = source.resolve(), work.resolve()
    # Do not let any scratch files (including two-pass logs) alias the input.
    if source.parent == work:
        raise ValueError("Для обработки нужна отдельная папка")
    work.mkdir(exist_ok=True)
    reference = dimensions(source)
    copies = []
    for w, h in sizes(reference):
        for extension, options in CODECS.items():
            dest = work / f"web-{w}x{h}.{extension}"
            progress = ffmpeg(*inputs(source, (w, h)), "-map", "0:a:0?", *options.split(), "-b:a", "96k",
                              "-progress", "pipe:1", dest, work=work)
            copies.append(dest)
    times = [line.split(b"=")[1] for line in progress.splitlines() if line.startswith(b"out_time_us=")]
    if times and times[-1].isdigit() and int(times[-1]):
        kbps = source.stat().st_size * 8000 / int(times[-1])
        copies.extend(light_copies(source, work, reference, kbps))
    return select(source, copies, lambda copy: measure(source, copy, reference))
