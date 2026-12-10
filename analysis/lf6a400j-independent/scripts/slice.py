#!/usr/bin/env python3
"""Inter-procedural data-dependency graph over evidence/deps.jsonl (DumpDeps.java output).

Nodes
  R:addr      RAM variable (by address; size ignored)
  K:addr      ROM scalar read at a constant address (literal-pool reads inside code are tagged LIT)
  T:desc      output of a calibration lookup (descriptor address, from calibrations.json call sites)
  X:desc:k    axis input k (1/2) of descriptor desc
  A:fn:i      parameter i of function fn
  RET:fn      return value of fn
  S:fn:off    address-taken stack slot of fn
  BR:fn:at    conditional branch (sink only)

Edges src -> dst mean "dst is computed from src" (data dependency, context-insensitive).
Pointer parameters are resolved through the constant / &stack bases that callers pass
(fixpoint over pure forwarding), so struct writes through out-pointers are followed.

Library use:  G = load(); G.backward('R:FFFF0E5E'); G.forward('T:2C7FC')
CLI: slice.py back <node> [maxdepth] | fwd <node> [maxdepth] | all  (writes evidence/slices.json)
"""
import json, sys, os, collections
HERE = os.path.dirname(os.path.abspath(__file__))
EV = os.path.join(HERE, '..', 'evidence')

def h(x): return int(x, 16)

class Graph:
    def __init__(self):
        self.fwd = collections.defaultdict(set)   # src -> {(dst, site)}
        self.rev = collections.defaultdict(set)   # dst -> {(src, site)}
    def add(self, src, dst, site):
        if src == dst: return
        self.fwd[src].add((dst, site)); self.rev[dst].add((src, site))

def load(code_end=0x180000):
    F = {}
    for l in open(os.path.join(EV, 'deps.jsonl')):
        d = json.loads(l); F[h(d['fn'])] = d.get('ops', [])
    cal = json.load(open(os.path.join(EV, 'calibrations.json')))
    site2desc = collections.defaultdict(set); lookups = set()
    for r in cal:
        for c in r['calls']:
            site2desc[c['call']].add(r['descriptor']); lookups.add(c['target'])
    # function ranges for literal-pool detection
    fstarts = sorted(F)
    import bisect
    def fn_of(a):
        i = bisect.bisect_right(fstarts, a) - 1
        return fstarts[i] if i >= 0 else None
    def leaf(fn, s):
        """convert a dep string of fn into graph node(s) (unresolved pointer leaves handled by caller)"""
        if s.startswith('R:'): return 'R:' + s.split(':')[1]
        if s.startswith('K:'):
            a = h(s.split(':')[1])
            # a ROM read whose address lies inside the code region of the same function = literal pool
            return ('LIT:' if fn_of(a) == fn and a > 0x40000 else 'K:') + '%X' % a
        if s.startswith('A'): return 'A:%X:%s' % (fn, s[1:])
        if s.startswith('S:'): return 'S:%X:%s' % (fn, s[2:])
        return None
    # ---- pointer-parameter bindings: (fn, i) -> set of ('C', const) | ('S', callerfn, off)
    bind = collections.defaultdict(set)
    calls = []  # (fn, op)
    for fn, ops in F.items():
        for op in ops:
            if op['k'] == 'call' and op['t']:
                calls.append((fn, op))
                for i, c in enumerate(op['c']):
                    if c is not None: bind[(h(op['t']), i)].add(('C', h(c)))
                    for d in op['a'][i]:
                        if d.startswith('&S:'): bind[(h(op['t']), i)].add(('S', fn, h(d[3:])))
    changed = True
    while changed:
        changed = False
        for fn, op in calls:
            t = h(op['t'])
            for i, ds in enumerate(op['a']):
                if len(ds) == 1 and ds[0].startswith('A') and ds[0][1:].isdigit() and op['c'][i] is None:
                    src = bind.get((fn, int(ds[0][1:])), set())
                    if src - bind[(t, i)]:
                        bind[(t, i)] |= src; changed = True
    def resolve_p(fn, s):
        """'P<i>+off:sz' -> list of nodes via bindings"""
        p, rest = s[1:].split('+'); off = h(rest.split(':')[0]); out = []
        for b in bind.get((fn, int(p)), ()):
            if b[0] == 'C':
                a = (b[1] + off) & 0xffffffff
                out.append(('K:%X' if a < code_end else 'R:%X') % a)
            else:
                out.append('S:%X:%X' % (b[1], (b[2] + off) & 0xffffffff))
        return out
    def nodes(fn, ds):
        out = []
        for s in ds:
            if s.startswith('P'): out += resolve_p(fn, s)
            elif s.startswith('C:'): out.append(('CALL', h(s[2:])))
            elif s.startswith('I:') or s == 'X' or s.startswith('REG'): continue
            else:
                n = leaf(fn, s)
                if n: out.append(n)
        return out
    G = Graph(); G.F = F; G.site2desc = site2desc; G.lookups = lookups; G.bind = bind
    callsite = {}
    for fn, ops in F.items():
        for op in ops:
            if op['k'] == 'call': callsite[h(op['at'])] = (fn, op)
    def callnode(site):
        """node(s) for the output of call at site"""
        if site in site2desc: return ['T:%X' % d for d in site2desc[site]]
        if site in callsite and callsite[site][1]['t']:
            t = h(callsite[site][1]['t'])
            if t in lookups:
                # descriptor passed through parameters: resolve via bindings of arg 0
                op = callsite[site][1]; fn = callsite[site][0]; res = []
                if op['c'] and op['c'][0]: res.append('T:%X' % h(op['c'][0]))
                for d in op['a'][0] if op['a'] else []:
                    if d.startswith('A') and d[1:].isdigit():
                        res += ['T:%X' % b[1] for b in bind.get((fn, int(d[1:])), ()) if b[0] == 'C']
                return res or ['RET:%X' % t]
            return ['RET:%X' % t]
        return []
    def expand(fn, ds):
        out = []
        for n in nodes(fn, ds):
            if isinstance(n, tuple): out += callnode(n[1])
            else: out.append(n)
        return out
    for fn, ops in F.items():
        for op in ops:
            site = '%X' % h(op['at'])
            k = op['k']
            if k == 'st':
                dst = op['dst']
                if dst.startswith('R:'): dn = ['R:' + dst.split(':')[1]]
                elif dst.startswith('S:'): dn = ['S:%X:%s' % (fn, dst[2:])]
                elif dst.startswith('P'): dn = resolve_p(fn, dst)
                else: dn = []
                for d in dn:
                    for s in expand(fn, op['v']): G.add(s, d, site)
            elif k == 'ret':
                for s in expand(fn, op['v']): G.add(s, 'RET:%X' % fn, site)
            elif k == 'br':
                for s in expand(fn, op['v']): G.add(s, 'BR:%X:%s' % (fn, site), site)
            elif k == 'call' and op['t']:
                t = h(op['t']); s_at = h(op['at'])
                descs = site2desc.get(s_at) or set()
                if t in lookups:
                    if not descs: descs = {int(x[2:], 16) for x in callnode(s_at) if x.startswith('T:')}
                    for d in descs:
                        for i, ds in enumerate(op['a'][1:3], 1):
                            for s in expand(fn, ds): G.add(s, 'X:%X:%d' % (d, i), site)
                else:
                    for i, ds in enumerate(op['a']):
                        for s in expand(fn, ds): G.add(s, 'A:%X:%d' % (t, i), site)
    return G

def bfs(G, start, rev=False, maxd=12, stop=None):
    """returns {node: (dist, prev, site)}"""
    E = G.rev if rev else G.fwd
    seen = {start: (0, None, None)}; q = collections.deque([start])
    while q:
        n = q.popleft(); d = seen[n][0]
        if d >= maxd or (stop and n != start and stop(n)): continue
        for m, site in E.get(n, ()):
            if m not in seen:
                seen[m] = (d + 1, n, site); q.append(m)
    return seen

def path(seen, n):
    p = []
    while n is not None:
        d, prev, site = seen[n]; p.append((n, site)); n = prev
    return p

def anchors():
    sys.path.insert(0, HERE)
    from variables import V
    return {'R:%X' % a: v for a, v in V.items()}

if __name__ == '__main__':
    G = load()
    cmd = sys.argv[1]
    if cmd in ('back', 'fwd'):
        n = sys.argv[2]; md = int(sys.argv[3]) if len(sys.argv) > 3 else 12
        s = bfs(G, n, rev=(cmd == 'back'), maxd=md, stop=lambda x: x.startswith('T:') and cmd == 'back')
        for m, (d, p, site) in sorted(s.items(), key=lambda kv: kv[1][0]):
            if m.startswith(('T:', 'R:', 'K:')): print(d, m, '<-' if cmd == 'back' else '->', p, '@', site)
