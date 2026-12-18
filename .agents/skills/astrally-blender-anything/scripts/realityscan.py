#!/usr/bin/env python3
"""Run RealityScan on a folder of frames, without its window: align, mesh, export the mesh and the cameras.

    python realityscan.py work/frames work/rs
    python scan.py prepare work/rs/mesh.ply work/scan
    python scan.py cameras work/scan work/rs/cameras.csv work/solution.json --frames work/frames

Windows, with RealityScan installed and opened once by hand (Epic's sign-in and terms are yours to accept).
"""
import argparse, glob, os, subprocess, sys, time

HEADER = '#name,x,y,alt,yaw,pitch,roll'
CAMERAS = '{0CA18733-1EBC-4254-9974-17197EB409BD}'                               # "Internal/External Camera Parameters" in calibration.xml


def find(exe=None):
    exe = exe or os.environ.get('REALITYSCAN')
    if exe: return exe if os.path.isfile(exe) else sys.exit(f'no file at {exe}')
    hits = sorted(p for d in 'CDEFG' for p in glob.glob(f'{d}:/Program Files/Epic Games/RealityScan*/RealityScan.exe'))
    return hits[-1] if hits else sys.exit('RealityScan not found: pass --exe or set REALITYSCAN')


def command(exe, frames, out, detail='Normal'):
    at = lambda f: os.path.join(out, f)
    return [exe, '-headless', '-silent', out, '-set', 'appQuitOnError=true', '-addFolder', frames, '-selectAllImages', '-setConstantCalibrationGroups',   # one video is one lens
            '-align', '-align', '-selectMaximalComponent', '-setReconstructionRegionAuto',
            f'-calculate{detail}Model', '-exportSelectedModel', at('mesh.ply'), '-set', f'calexFileFormatId={CAMERAS}', '-exportRegistration', at('cameras.csv'), '-save', at('project.rsproj'), '-quit']


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0]); p.add_argument('frames'); p.add_argument('out'); p.add_argument('--exe'); p.add_argument('--detail', choices=['Preview', 'Normal', 'High'], default='Normal'); p.add_argument('--minutes', type=float, default=120, help='give up after this long')
    a = p.parse_args(); frames, out = os.path.abspath(a.frames), os.path.abspath(a.out); os.makedirs(out, exist_ok=True)
    if not glob.glob(os.path.join(frames, '*.jpg')): sys.exit(f'no .jpg frames in {frames}')
    mesh, cams = os.path.join(out, 'mesh.ply'), os.path.join(out, 'cameras.csv')
    for f in (mesh, cams):
        if os.path.exists(f): os.remove(f)                                        # so a failed run cannot pass off old results
    start = time.time()
    try: code = subprocess.run(command(find(a.exe), frames, out, a.detail), timeout=a.minutes * 60).returncode
    except subprocess.TimeoutExpired: sys.exit(f'stopped after {a.minutes:g} minutes. RealityScan may be waiting on a sign-in or licence window: open it once by hand.')
    missing = [os.path.basename(f) for f in (mesh, cams) if not os.path.exists(f)]
    if missing: sys.exit(f'RealityScan ended (code {code}) without writing {", ".join(missing)}. Open it by hand, run the same steps and see what it says.')
    with open(cams, encoding='utf-8-sig') as f: first = f.readline()
    if not first.startswith(HEADER):
        sys.exit('mesh exported, but not the cameras. In RealityScan open project.rsproj: Alignment tab, Export, Registration, file type "Internal/External Camera Parameters", save as cameras.csv.')
    with open(cams, encoding='utf-8-sig') as f: placed = sum(1 for line in f if line.strip()) - 1
    total = len(glob.glob(os.path.join(frames, '*.jpg')))
    print(f'{(time.time() - start) / 60:.1f} minutes, {placed} of {total} frames placed. wrote {mesh} and {cams}')
    if placed < .8 * total: print('the rest fell into other pieces and are left out. Film slower with more overlap or extract more frames; plain, glossy and mirrored surfaces lose it.')


if __name__ == '__main__':
    main()
