import concurrent.futures
import imageio.v2 as iio
import argparse
import hashlib
import time
import sys
import os

from typing import Callable, Dict, List, Optional, Union
from dataclasses import dataclass
from pathlib import Path
from PIL import Image

class Chrono:
    def __init__(self) -> None:
        self.t0 = time.perf_counter()
    
    def split(self) -> float:
        return time.perf_counter() - self.t0

class Strata:
    def __init__(self, val: str) -> None:
        self.val = val
    
    def __str__(self) -> str:
        return self.val
    
    def __repr__(self) -> str:
        return f"<Strata {self.val!r}>"

@dataclass(frozen = True)
class DIRS:
    in_root: Path
    out_root: Path
    tmp_root: Path

@dataclass(frozen = True)
class RunCFG:
    delay: int
    width: int
    threads: int
    loops: int
    redo: int

    transp: bool
    optimize: bool
    strict: bool

@dataclass(frozen = True)
class Job:
    src: Path
    cfg: RunCFG
    dst: Path

    fprint: str

@dataclass(frozen = True)
class JobInfo:
    frames: List[Image.Image]
    meta: Dict[str, Union[int, str]]

@dataclass(frozen = True)
class JobRSLT:
    ok: bool
    fprint: str
    byte_out: int
    reason: Optional[str]
    duration: float

    dst: Path
    src: Path

class RealRun:
    def __init__(self, dirs: DIRS, cfg: RunCFG) -> None:
        self.cfg = cfg
        self.dirs = dirs
        self.stages: Dict[str, Callable[[Job], JobRSLT]] = {"INGEST": self.JobEmits}
    
    def run(self, jobs: List[Job]) -> List[JobRSLT]:
        if not jobs:
            return []
        
        rslts: List[JobRSLT] = []
        
        with concurrent.futures.ThreadPoolExecutor(max_workers = self.cfg.threads) as pool:
            futs = [pool.submit(self.call, Strata("INGEST"), j) for j in jobs]
            
            for ext in concurrent.futures.as_completed(futs):
                rslts.append(ext.result())
        
        return rslts
    
    def call(self, stage: Strata, job: Job) -> JobRSLT:
        fnd = self.stages.get(str(stage))
        
        if not fnd:
            return JobRSLT(src = job.src, dst = job.dst, ok = False, reason = "Error (1) ~~ couldnt find stage", duration = 0.0, byte_out = 0, fprint = job.fprint)
        
        return fnd(job)
    
    def JobEmits(self, job: Job) -> JobRSLT:
        t = Chrono()
        
        if not job.src.exists():
            return JobRSLT(src = job.src, dst = job.dst, ok = False, reason = "Error (2) ~~ couldnt find File", duration = 0.0, byte_out = 0, fprint = job.fprint)
        
        try:
            proj = self.TakeNew(job)

        except Exception as e:
            return JobRSLT(src = job.src, dst = job.dst, ok = False, reason = f"Error (3) ~~ ingest failed: {e}", duration = 0.0, byte_out = 0, fprint = job.fprint)
        
        try:
            buf_path = self.emit(job, proj)

        except Exception as e:
            return JobRSLT(src = job.src, dst = job.dst, ok = False, reason = f"Error (4) ~~ emit failed: {e}", duration = t.split(), byte_out = 0, fprint = job.fprint)
        
        try:
            sz = buf_path.stat().st_size

        except Exception:
            sz = 0
        
        return JobRSLT(src = job.src, dst = job.dst, ok = True, reason = None, duration = t.split(), byte_out = sz, fprint = job.fprint)
    
    def TakeNew(self, job: Job) -> JobInfo:
        rdr = iio.get_reader(job.src)
        
        try:
            meta = rdr.get_meta_data()
            src_fps = float(meta.get("fps", 0.0)) if isinstance(meta, dict) else 0.0
            dur_s = float(meta.get("duration", 0.0)) if isinstance(meta, dict) else 0.0
        
        except Exception:
            src_fps = 0.0
            dur_s = 0.0
        
        step = max(1, job.cfg.redo)
        idx = 0
        
        collected: List[Image.Image] = []
        
        for frame in rdr:
            take = (idx % step) == 0
            idx += 1

            if not take:
                continue
            
            im = Image.fromarray(frame)
            
            if job.cfg.width and im.size[0] > job.cfg.width:
                w = job.cfg.width
                h = int(im.size[1] * (w / im.size[0]))
                im = im.resize((w, h), Image.LANCZOS)
            
            if job.cfg.transp:
                im = im.convert("RGBA")
                key = (123, 7, 123, 255)

                bg = Image.new("RGBA", im.size, key)
                bg.paste(im, mask = im.split()[3] if "A" in im.getbands() else None)

                pal = bg.convert("P", palette = Image.ADAPTIVE, colors = 255)

                collected.append(pal)
            else:
                base = im.convert("RGB")
                pal = base.convert("P", palette = Image.ADAPTIVE, colors = 255)

                collected.append(pal)
        
        rdr.close()
        
        if src_fps <= 0 and dur_s > 0 and idx > 0:
            src_fps = idx / dur_s
        
        if src_fps <= 0:
            src_fps = 30.0
        
        auto_delay = int(round(1000 * step / src_fps))
        
        if auto_delay < 20:
            k = max(1, int(round(20 / max(auto_delay, 1))))
            auto_delay = int(round(auto_delay * k))
        
        meta_out = {"src_fps": f"{src_fps:.3f}", "auto_delay": str(auto_delay), "step": str(step)}
        
        return JobInfo(frames = collected, meta = meta_out)
    
    def emit(self, job: Job, proj: JobInfo) -> Path:
        out = job.dst
        
        if not proj.frames:
            out.parent.mkdir(parents = True, exist_ok = True)

            blank = Image.new("P", (1, 1))
            dur = job.cfg.delay if job.cfg.delay > 0 else 33

            blank.save(out, format = "GIF", save_all = True, duration = dur, loop = job.cfg.loops, optimize = job.cfg.optimize, disposal = 2)
            
            return out
        
        out.parent.mkdir(parents = True, exist_ok = True)
        
        dur_meta = proj.meta.get("auto_delay", "33")
        dur_auto = int(dur_meta) if dur_meta.isdigit() else 33
        dur = job.cfg.delay if job.cfg.delay > 0 else dur_auto

        if dur <= 0:
            dur = 33
        
        proj.frames[0].save(
            out,
            format = "GIF",
            save_all = True,
            append_images = proj.frames[1:],
            optimize = job.cfg.optimize,
            loop = job.cfg.loops,
            duration = dur,
            disposal = 2
        )
        
        return out

def dir_check(p: Path) -> Path:
    p.mkdir(parents = True, exist_ok = True)
    return p

def mp4_check(root: Path) -> List[Path]:
    if not root.exists():
        return []
    
    return sorted([p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".mp4"])

def build_fprint(path: Path) -> str:
    h = hashlib.sha1()
    
    with path.open("rb") as f:
        while True:
            b = f.read(1 << 15)
            
            if not b:
                break
            
            h.update(b)
    
    return h.hexdigest()

def plan_jobs(vids: List[Path], dirs: DIRS, cfg: RunCFG) -> List[Job]:
    jobs: List[Job] = []
    
    for p in vids:
        fp = build_fprint(p)
        rel = p.relative_to(dirs.in_root)
        out = dirs.out_root.joinpath(rel.parent, rel.stem + ".gif")
        
        jobs.append(Job(src = p, dst = out, fprint = fp, cfg = cfg))
    
    return jobs

def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog = "mp42gif_transformator")
    
    ap.add_argument("--input", type = str, default = "input")
    ap.add_argument("--output", type = str, default = "output")
    ap.add_argument("--tmp", type = str, default = ".transform_cache")
    ap.add_argument("--threads", type = int, default = max(2, os.cpu_count() or 2))
    ap.add_argument("--delay", type = int, default = 0)
    ap.add_argument("--loops", type = int, default = 0)
    ap.add_argument("--optimize", action = "store_true")
    ap.add_argument("--strict", action = "store_true")
    ap.add_argument("--transp", action = "store_true")
    ap.add_argument("--redo", type = int, default = 2)
    ap.add_argument("--width", type = int, default = 480)
    
    return ap.parse_args(argv)

def MKCleanName(name: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-._" else "_" for ch in name)

def main(argv: Optional[List[str]] = None) -> int:
    recv = parse_args(argv)
    
    in_root = dir_check(Path(recv.input).expanduser().resolve())
    out_root = dir_check(Path(recv.output).expanduser().resolve())
    tmp_root = dir_check(Path(recv.tmp).expanduser().resolve())
    
    cfg = RunCFG(
        redo = recv.redo,
        delay = recv.delay,
        threads = recv.threads,
        transp = bool(recv.transp),
        optimize = bool(recv.optimize),
        strict = bool(recv.strict),
        loops = recv.loops,
        width = recv.width
    )
    
    print("==============================================")
    print("─── PARSED ARGS ───")
    print(f"Input: {in_root}")
    print(f"Delay: {cfg.delay}")
    print(f"Loops: {cfg.loops}")
    print(f"Width: {cfg.width}")
    print(f"Output: {out_root}")
    print(f"Threads: {cfg.threads}")
    print(f"Optimize: {cfg.optimize}")
    print(f"Transpcy: {cfg.transp}")
    print("==============================================")

    time.sleep(3.5)

    os.system("cls")
    print("Formatting...")
    
    vids = mp4_check(in_root)
    
    if not vids:
        print("==============================================")
        print("Error (5) ~~ Couldnt find any MP4 in input")
        print("==============================================")
        return 0
    
    jobs = plan_jobs(vids, DIRS(in_root = in_root, out_root = out_root, tmp_root = tmp_root), cfg)
    runner = RealRun(dirs = DIRS(in_root = in_root, out_root = out_root, tmp_root = tmp_root), cfg = cfg)
    
    idk = Chrono(); rslts = runner.run(jobs)
    took = idk.split()

    byte_ammt = sum(r.byte_out for r in rslts)
    ok_ammt = sum(1 for r in rslts if r.ok)
    fails_ammt = len(rslts) - ok_ammt
    
    fprint_pack = hashlib.sha1("".join(r.fprint for r in rslts).encode()).hexdigest() if rslts else "0" * 40
    session_tag = MKCleanName(f"S{int(time.time())}_{fprint_pack[:12]}")
    
    os.system("cls")
    
    print(f"")
    print("==============================================")
    print("─── RESULT ───")
    print(f"ID: {session_tag}")
    print(f"")
    print(f"Created: {ok_ammt}")
    print(f"Input: {len(vids)}")
    print(f"Fails: {fails_ammt}")
    print(f"Bytes: {byte_ammt}")
    print(f"")
    print(f"Output: {out_root.resolve()}")
    print(f"Needed: {took:.3f}s to complete")
    print("==============================================")
    
    if cfg.strict and fails_ammt:
        return 2
    
    return 0

if __name__ == "__main__":
    sys.exit(main())