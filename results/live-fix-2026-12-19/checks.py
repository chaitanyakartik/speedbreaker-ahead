import sys, json, copy, os
W = '/Users/chaitanyakartik/Projects/speedbreaker-ahead/.claude/worktrees/wf_e3a672bf-451-1'
os.chdir(W)
sys.path.insert(0, 'results/live-fix-2026-12-19')
import diag, score_live as S
from sba.config import load_params
R = 'results/live-fix-2026-12-19'
p = load_params(diag.REPO / 'sba/params/default.json')
# 1. bus drive: offline with car and bus wheelbase near 394.1 / 544.8
did = '01MA4MR9ZJW8WVYA7GN37P348P'
drive, chunks = diag.load_raw(did)
t0 = drive['clock_pairs'][0][1]
for veh in ['car', 'bus']:
    pp = copy.deepcopy(p)
    pp['vehicles']['car'] = p['vehicles'][veh]
    off = diag.offline(drive, chunks, pp)
    tg = off['grid'].t_mono
    for ts in [394.1, 544.8]:
        c = [(round((tg[ev.i_e] - t0) / 1000, 2), f['hit_len_m'], f['hf_frac'], round(f['jolt_peak'], 2))
             for ev, f in off['evs'] if abs((tg[ev.i_e] - t0) / 1000 - ts) < 2]
        print('bus drive offline wb', veh, ts, c)
# 2. phone log vs replay
for did in ['01MA718YETNJ2XJTDP5GCSD9MW', '01MA4MR9ZJW8WVYA7GN37P348P', '01MA703T6NBNW06103XQEK87DT']:
    drive, _ = diag.load_raw(did)
    c0 = drive['clock_pairs'][0][1]
    L = [x for x in drive['client_log'] if x['type'] == 'live_event']
    B = json.load(open(f'{R}/replay-before/{did}.car.json'))['evs']
    bt = {round(e['t_mono_ms'], 1): e for e in B}
    same = sum(1 for x in L if round(x['t_mono_ms'], 1) in bt and bt[round(x['t_mono_ms'], 1)]['hf_frac'] == x['hf_frac']
               and bt[round(x['t_mono_ms'], 1)]['kind'] == x['kind'])
    print('phone vs replay', did, 'logged', len(L), 'replay', len(B), 'same t+hf+kind', same)
    miss = [x for x in L if round(x['t_mono_ms'], 1) not in bt][:5]
    print('  logged not in replay', [(round((x['t_mono_ms'] - c0) / 1000, 1), x['hf_frac'], x.get('tags')) for x in miss])
    diff = [(round((x['t_mono_ms'] - c0) / 1000, 1), x['hf_frac'], bt[round(x['t_mono_ms'], 1)]['hf_frac']) for x in L
            if round(x['t_mono_ms'], 1) in bt and bt[round(x['t_mono_ms'], 1)]['hf_frac'] != x['hf_frac']][:5]
    print('  hf differs', diff)
# 0.91 in drive-check raw
d = json.load(open('results/drive-check-2026-12-19/raw-01MA718YETNJ2XJTDP5GCSD9MW.json'))
for ts in [549.9, 660.55, 687.6, 723.8, 741.4, 774.2]:
    print('dc live near', ts, [(e['t_s'], e['hf_frac'], e['hit_len_m'], e['kind']) for e in d['live_events'] if ts - 4 <= e['t_s'] <= ts + 1.5])
