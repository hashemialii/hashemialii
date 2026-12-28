"""Draw the profile graphics from commit history, including private repositories.

Only totals per day and per project area reach the output. Repository names and
author emails come from PROFILE_CONFIG (or the git-ignored profile.config.json)
and are never written or printed.
"""
import datetime as dt, json, math, os, re, sys, urllib.error, urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fontTools import subset
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parent.parent
FONT = "/usr/share/fonts/truetype/ubuntu/UbuntuSans[wdth,wght].ttf"
AREAS = {"bi": "Contracts & BI", "esg": "ESG & carbon", "edu": "Education platform",
         "sites": "Portfolio sites", "geo": "Geospatial", "other": "Other"}
STACK = {"bi": ["Django", "PostgreSQL", "Redis", "Celery", "pandas", "React", "Docker"],
         "esg": ["Django", "FastAPI", "PostgreSQL", "Redis", "Celery", "Next.js", "Docker"],
         "edu": ["Django", "PostgreSQL", "Redis", "Celery", "Next.js", "React", "Docker", "Grafana"],
         "sites": ["Django", "PostgreSQL", "Redis", "Next.js", "Docker"],
         "geo": ["FastAPI", "Redis"]}
TECH = ["pandas", "Celery", "Django", "PostgreSQL", "Redis", "FastAPI", "Docker", "Next.js", "React", "Grafana"]
THEMES = {
 "light": dict(sea="#e6f0f3", grid="#c9dce2", ink="#12303b", soft="#476773", halo="#f7fbfb", peak="#b3195e", bg="#ffffff",
   land=["#d5e9e4","#bcdcd4","#9fccc2","#80baae","#61a699","#458f83","#2f776d","#1d5f57","#0f4842"],
   text="#1f2328", muted="#59636e", line="#d1d9e0",
   area=dict(bi="#257de0", esg="#f47230", edu="#00b894", sites="#f2a600", geo="#ee7fac", other="#9aa4ae")),
 "dark": dict(sea="#0e2029", grid="#1c3641", ink="#e8f4f3", soft="#9bb9c0", halo="#0b1a21", peak="#ff7fb2", bg="#0d1117",
   land=["#14313a","#183f47","#1c4f55","#226163","#2a7672","#378c84","#4ca497","#6cbdac","#9ad7c5"],
   text="#f0f6fc", muted="#9198a1", line="#30363d",
   area=dict(bi="#338ced", esg="#e76624", edu="#00a888", sites="#d28e05", geo="#e24d8b", other="#6e7781")),
}

# --- data -------------------------------------------------------------------
def api(url, token, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "profile-build"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r), r.headers.get("Link", "")

def collect(cfg, token, start):
    ids = {e.lower() for e in cfg["identities"]}
    def one(item):
        n, (repo, area) = item
        out, url = [], f"https://api.github.com/repos/{repo}/commits?per_page=100&since={start}T00:00:00Z"
        try:
            while url:
                page, link = api(url, token)
                for c in page:
                    a = c["commit"]["author"]
                    if a["email"].lower() in ids and len(c["parents"]) < 2 and a["date"][:10] >= str(start):
                        out.append((c["sha"], a["date"][:10], area))
                m = re.search(r'<([^>]+)>; rel="next"', link)
                url = m and m[1]
        except urllib.error.HTTPError as e:
            if e.code != 409:  # 409: empty repository
                sys.exit(f"Repository #{n + 1} in the config returned HTTP {e.code}. Check the token's access.")
        return out
    with ThreadPoolExecutor(6) as ex:
        rows = [r for part in ex.map(one, enumerate(cfg["repos"].items())) for r in part]
    q = "{viewer{pullRequests(states:MERGED){totalCount}}}"
    prs = api("https://api.github.com/graphql", token, {"query": q})[0]["data"]["viewer"]["pullRequests"]["totalCount"]
    return {"commits": sorted({s: (d, a) for s, d, a in rows}.values()), "prs": prs}

# --- type: outlined, because GitHub blocks web fonts in SVG images ----------
class Face:
    def __init__(self, wght, wdth):
        f, s = TTFont(FONT), subset.Subsetter()
        s.populate(unicodes=range(32, 127)); s.subset(f)
        self.f = instantiateVariableFont(f, {"wght": wght, "wdth": wdth})
        self.g, self.c, self.u = self.f.getGlyphSet(), self.f.getBestCmap(), self.f["head"].unitsPerEm
    def width(self, s, size): return sum(self.g[self.c[ord(ch)]].width for ch in s) * size / self.u
    def draw(self, s, x, y, size, fill, anchor="start", halo=None):
        x -= {"start": 0, "middle": .5, "end": 1}[anchor] * self.width(s, size)
        k, pen = size / self.u, SVGPathPen(self.g, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
        for ch in s:
            gl = self.g[self.c[ord(ch)]]
            gl.draw(TransformPen(pen, (k, 0, 0, -k, x, y))); x += gl.width * k
        d = pen.getCommands()
        h = f'<path d="{d}" fill="none" stroke="{halo}" stroke-width="6" stroke-linejoin="round"/>' if halo else ""
        return f'{h}<path d="{d}" fill="{fill}"/>'

def svg(w, h, title, body, style=""):
    title = title.replace("&", "&amp;")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-label="{title}">'
            f'<title>{title}</title><style>{style}</style>{body}</svg>\n')

# --- terrain ----------------------------------------------------------------
def contour(z, level, step, y0):
    """Closed loops around z >= level (marching squares; z has a zero border)."""
    nxt = {}
    def cut(a, b):
        (i, j), (k, l) = a, b
        t = (level - z[j][i]) / (z[l][k] - z[j][i])
        return ((i + (k - i) * t) * step, y0 + (j + (l - j) * t) * step)
    pts = {}
    def edge(a, b):
        key = (min(a, b), max(a, b)); pts[key] = cut(*key); return key
    for j in range(len(z) - 1):
        for i in range(len(z[0]) - 1):
            c = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
            on = [z[q][p] >= level for p, q in c]
            if all(on) or not any(on): continue
            # each run of "on" corners is cut off by one segment, inside on the right
            for n in range(4):
                if on[n] and not on[n - 1]:
                    m = n
                    while on[(m + 1) % 4]: m = (m + 1) % 4
                    nxt[edge(c[m], c[(m + 1) % 4])] = edge(c[n - 1], c[n])
    d = ""
    while nxt:
        first, k = nxt.popitem(); loop = [first]
        while k != first: loop.append(k); k = nxt.pop(k)
        if len(loop) > 5: d += "M" + "L".join(f"{pts[p][0]:.1f} {pts[p][1]:.1f}" for p in loop) + "Z"
    return d

def terrain(data, start, today, t, F):
    W, H, y0, step = 1000, 672, 178, 5
    x0, dx, top, dy = 34, 932 / 52, y0 + 66, 45
    first = start - dt.timedelta(days=start.weekday())
    pos = lambda d: (x0 + (d - first).days // 7 * dx, top + d.weekday() * dy)
    nx, ny = W // step + 1, 82
    def field(area=None):
        z = [[0.0] * nx for _ in range(ny)]
        days = Counter(dt.date.fromisoformat(d) for d, a in data["commits"] if area in (None, a))
        for day, n in days.items():
            px, py = pos(day)
            for j in range(1, ny - 1):
                v = (y0 + j * step - py) / 25
                if abs(v) > 3.2: continue
                for i in range(max(1, int((px - 55) / step)), min(nx - 1, int((px + 55) / step) + 2)):
                    u = (i * step - px) / 17
                    if abs(u) < 3.2: z[j][i] += n * math.exp(-(u * u + v * v) / 2)
        return z
    z = field(); hi = max(map(max, z)); b = [f'<rect width="{W}" height="{H}" rx="14" fill="{t["sea"]}"/>']
    m = dt.date(start.year, start.month, 1)
    while m <= today:
        x = x0 + (m - first).days / 7 * dx
        if m >= start:
            b.append(f'<path d="M{x:.1f} {y0 + 14}V606" stroke="{t["grid"]}"/>')
            if x < W - 50: b.append(F["r"].draw(m.strftime("%b"), x + 6, 604, 20, t["soft"]))
        m = (m.replace(day=28) + dt.timedelta(days=5)).replace(day=1)
    for n, c in enumerate(t["land"]):
        d = contour(z, hi * (.025 + .86 * (n / 8) ** 1.5), step, y0)
        b.append(f'<path class="l" style="animation-delay:{n * .14:.2f}s" d="{d}" fill="{c}" fill-rule="evenodd" stroke="{t["ink"]}" stroke-opacity=".28" stroke-width=".8"/>')
    placed = []
    for a in ("edu", "bi", "esg", "sites", "geo"):
        za = field(a); v, i, j = max((za[j][i], i, j) for j in range(ny) for i in range(nx))
        if v < 4: continue
        x, y = i * step, y0 + j * step
        w = F["b"].width(AREAS[a], 23); tx = min(max(x, w / 2 + 24), W - w / 2 - 24)
        for off in (-16, 34, -46, 64, -76, 94, -106, 124):
            ty = y + off
            if y0 + 30 < ty < 570 and all(abs(tx - p) > (w + q) / 2 + 14 or abs(ty - r) > 30 for p, r, q in placed): break
        placed.append((tx, ty, w))
        b.append(f'<path d="M{x} {y - 8}l7.5 13h-15z" fill="{t["peak"]}" stroke="{t["halo"]}" stroke-width="2"/>')
        b.append(F["b"].draw(AREAS[a], tx, ty, 23, t["ink"], "middle", t["halo"]))
    b.append(F["x"].draw("Ali Hashemi", 32, 100, 92, t["ink"]))
    b.append(F["r"].draw("Backend developer and technical product lead, Tehran", 36, 150, 29, t["soft"]))
    n, k = len(data["commits"]), len({d for d, _ in data["commits"]})
    b.append(F["r"].draw(f"My past 12 months as terrain: {n:,} commits on {k} days. Higher ground means more commits.", 36, 646, 22, t["ink"]))
    css = ".l{animation:r .7s ease-out both}@keyframes r{from{opacity:0}}@media(prefers-reduced-motion:reduce){.l{animation:none}}"
    return svg(W, H, f"Ali Hashemi. Contour map of {n:,} commits on {k} days in the past 12 months, with peaks named after project areas.", "".join(b), css)

# --- project / technology graph ---------------------------------------------
def network(t, F):
    W, H = 1000, 590; b = []
    ay = {a: 75 + i * 110 for i, a in enumerate(STACK)}; ty = {s: 47 + i * 55 for i, s in enumerate(TECH)}
    for a, ss in STACK.items():
        for s in ss:
            b.append(f'<path d="M296 {ay[a]}C500 {ay[a]} 520 {ty[s]} 730 {ty[s]}" fill="none" stroke="{t["area"][a]}" stroke-width="2.5" stroke-opacity=".75"/>')
    for a, y in ay.items():
        b.append(f'<circle cx="296" cy="{y}" r="11" fill="{t["area"][a]}" stroke="{t["bg"]}" stroke-width="3"/>')
        b.append(F["b"].draw(AREAS[a], 270, y + 9, 27, t["text"], "end"))
    for s, y in ty.items():
        n = sum(s in v for v in STACK.values())
        b.append(f'<circle cx="730" cy="{y}" r="{4 + n * 1.8:.1f}" fill="{t["text"]}" stroke="{t["bg"]}" stroke-width="3"/>')
        b.append(F["r"].draw(s, 756, y + 9, 27, t["text"]))
    return svg(W, H, "Graph linking project areas to technologies. " + " ".join(f"{AREAS[a]}: {', '.join(v)}." for a, v in STACK.items()), "".join(b))

# --- commits per month ------------------------------------------------------
def months(data, today, t, F):
    W, H, base, L = 1000, 430, 370, 62
    keys = []; y, m = today.year, today.month
    for _ in range(12): keys.insert(0, f"{y}-{m:02}"); y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    by = defaultdict(Counter)
    for d, a in data["commits"]: by[d[:7]][a] += 1
    tot = {k: sum(by[k].values()) for k in keys}; hi = max(tot.values()) or 1
    unit = next(u for u in (5, 10, 20, 25, 50, 100, 200, 500, 1000) if hi / u <= 5)
    top = math.ceil(hi / unit) * unit; sc = 268 / top; b = []
    for v in range(0, top + 1, unit):
        yy = base - v * sc
        b.append(f'<path d="M{L} {yy:.1f}H990" stroke="{t["line"]}"/>' + F["r"].draw(str(v), L - 12, yy + 7, 20, t["muted"], "end"))
    order = [a for a in AREAS if any(by[k][a] for k in keys)]; x = L
    for a in order:
        b.append(f'<rect x="{x}" y="15" width="16" height="16" rx="4" fill="{t["area"][a]}"/>' + F["r"].draw(AREAS[a], x + 24, 31, 22, t["text"])); x += 54 + F["r"].width(AREAS[a], 22)
    slot = (990 - L) / 12; peak = max(keys, key=tot.get)
    for i, k in enumerate(keys):
        cx, yy = L + slot * (i + .5), base; segs = [(a, by[k][a] * sc) for a in order if by[k][a]]
        for n, (a, h) in enumerate(segs):
            last = n == len(segs) - 1; hh = max(h - (0 if last else 2), 1); r = min(4, hh) if last else 0
            b.append(f'<path d="M{cx - 14:.1f} {yy:.1f}v{-(hh - r):.1f}q0 {-r:.1f} {r:.1f} {-r:.1f}h{28 - 2 * r:.1f}q{r:.1f} 0 {r:.1f} {r:.1f}v{hh - r:.1f}z" fill="{t["area"][a]}"/>'); yy -= h
        if k in (peak, keys[-1]): b.append(F["b"].draw(str(tot[k]), cx, yy - 10, 23, t["text"], "middle"))
        b.append(F["r"].draw(dt.date.fromisoformat(k + "-01").strftime("%b"), cx, 402, 21, t["muted"], "middle"))
    return svg(W, H, "Commits per month. " + ", ".join(f"{dt.date.fromisoformat(k + '-01'):%B %Y}: {tot[k]}" for k in keys) + ".", "".join(b))

def main():
    today = dt.date.today(); start = today - dt.timedelta(days=364)
    raw = os.environ.get("PROFILE_CONFIG") or (ROOT / "profile.config.json").read_text()
    cache = ROOT / ".cache.json"
    if "--cached" in sys.argv: data = json.loads(cache.read_text())
    else:
        data = collect(json.loads(raw), os.environ["METRICS_TOKEN"], start)
        if "--cache" in sys.argv: cache.write_text(json.dumps(data))
    if not data["commits"]: sys.exit("No commits found, so the existing graphics were kept.")
    F = {"r": Face(450, 87), "b": Face(700, 87), "x": Face(800, 75)}
    (ROOT / "assets").mkdir(exist_ok=True)
    for name, t in THEMES.items():
        for part, s in (("terrain", terrain(data, start, today, t, F)), ("stack", network(t, F)), ("months", months(data, today, t, F))):
            (ROOT / "assets" / f"{part}-{name}.svg").write_text(s)
    n, k = len(data["commits"]), len({d for d, _ in data["commits"]})
    line = f"**{n:,} commits** on {k} days in the past 12 months, and **{data['prs']:,} merged pull requests** in total. Updated {today:%-d %B %Y}."
    p = ROOT / "README.md"; s = p.read_text()
    p.write_text(re.sub(r"(<!-- totals -->\n).*?(\n<!-- /totals -->)", lambda m: m[1] + line + m[2], s, flags=re.S))
    print(line)

if __name__ == "__main__": main()
