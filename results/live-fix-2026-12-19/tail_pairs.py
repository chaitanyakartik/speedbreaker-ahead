import sys, json, os
W = '/Users/chaitanyakartik/Projects/speedbreaker-ahead/.claude/worktrees/wf_e3a672bf-451-1'
os.chdir(W)
sys.path.insert(0, 'results/live-fix-2026-12-19')
import diag
from sba.config import load_params
R = 'results/live-fix-2026-12-19'
p = load_params(diag.REPO / 'sba/params/default.json')
for did in ['01MA718YETNJ2XJTDP5GCSD9MW', '01MA4MR9ZJW8WVYA7GN37P348P']:
    drive, chunks = diag.load_raw(did)
    t0 = drive['clock_pairs'][0][1]
    off = diag.offline(drive, chunks, p)
    tg = off['grid'].t_mono
    A = json.load(open(f'{R}/replay-after/{did}.car.json'))['evs']
    n = big = same_win = 0
    for e in A:
        if e['hf_frac'] is None:
            continue
        c = [(abs(tg[ev.i_e] - e['t_mono_ms']), ev, f) for ev, f in off['evs'] if abs(tg[ev.i_e] - e['t_mono_ms']) <= 500 and f['hf_frac'] is not None]
        if not c:
            continue
        _, ev, f = min(c, key=lambda x: x[0])
        n += 1
        d = abs(e['hf_frac'] - f['hf_frac'])
        lw = ((e['t_mono_ms'] - 500 - t0) / 1000, (e['t_end_mono_ms'] + 500 - t0) / 1000)
        ow = ((tg[ev.i0] - t0) / 1000, (tg[ev.i1 - 1] - t0) / 1000)
        dw = max(abs(lw[0] - ow[0]), abs(lw[1] - ow[1]))
        if d > 0.1:
            big += 1
            if dw <= 0.2:
                same_win += 1
            print(did[:8], f'hf live {e["hf_frac"]:.3f} off {f["hf_frac"]:.3f} | live win {lw[0]:.2f}-{lw[1]:.2f} off win {ow[0]:.2f}-{ow[1]:.2f} | max edge diff {dw:.2f} s')
    print(did[:8], 'paired', n, '|diff|>0.1', big, 'of which windows within 0.2 s', same_win)
