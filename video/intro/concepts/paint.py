"""Small 2.5D sketch painter for creature concepts.

Shapes are tapered brush strokes and filled outlines, in metres, facing left,
ground at y=0. Each carries a height, so the drawing can be lit and inked.
"""
import numpy as np
from PIL import Image
from scipy import ndimage as nd
from scipy.spatial import cKDTree

PPM = 480                       # working pixels per metre
W, H, X0 = 4.5, 2.75, -2.35     # canvas in metres, left edge
GROUND = .28                    # metres of floor below y=0


def curve(pts, n=260):
    """Centripetal-ish Catmull-Rom through pts (any number of columns)."""
    p = np.asarray(pts, float)
    p = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
    k = len(p) - 3
    out = []
    for u in np.linspace(0, k - 1e-6, n):
        i, t = int(u), u % 1
        a, b, c, d = p[i:i + 4]
        out.append(.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
    return np.array(out)


class Sketch:
    def __init__(self, seed=0):
        self.h, self.w = int((H + GROUND) * PPM), int(W * PPM)
        self.z = np.full((self.h, self.w), -9.0)
        self.id = np.zeros((self.h, self.w), int)
        self.col = np.zeros((self.h, self.w, 3))
        self.dep = np.zeros((self.h, self.w))
        self.em = np.zeros((self.h, self.w))
        self.far = np.zeros((self.h, self.w))
        self.gloss = np.zeros((self.h, self.w))
        self.n = 0
        self.flip = False        # mirror, to face right
        self.tint, self.halo = (1, .52, .13), (1, .33, .06)
        self.place()
        self.rng = np.random.default_rng(seed)
        r = self.rng.standard_normal((self.h, self.w))
        g = lambda s: (lambda a: a / a.std())(nd.gaussian_filter(r, s))
        self.fine, self.mid, self.big = g(1.6), g(7), g(38)

    def place(self, k=1.0, rot=0.0, about=(0, 0), move=(0, 0), depth=0.0, haze=0.0):
        """Scale, turn (radians, anticlockwise) and shift everything drawn next."""
        self.k, self.rot, self.about, self.move, self.depth, self.haze = k, rot, np.array(about, float), np.array(move, float), depth, haze

    def _t(self, p):
        p = np.asarray(p, float) - self.about
        c, d = np.cos(self.rot), np.sin(self.rot)
        q = np.stack([p[:, 0] * c - p[:, 1] * d, p[:, 0] * d + p[:, 1] * c], -1) * self.k + self.about + self.move
        return q * (-1, 1) if self.flip else q

    def px(self, p):
        p = np.asarray(p, float)
        return np.stack([(p[..., 0] - X0) * PPM, (H - p[..., 1]) * PPM], -1)

    def _put(self, sl, mask, h, base, col, far, glow, gloss):
        self.n += 1
        z = base + h
        m = mask & (z > self.z[sl])
        for arr, v in ((self.z, z), (self.id, self.n), (self.far, far), (self.dep, self.depth), (self.em, glow), (self.gloss, gloss)):
            a = arr[sl]
            a[m] = v[m] if isinstance(v, np.ndarray) else v
        self.col[sl][m] = col

    def stroke(self, pts, w, base=0.0, col=(.2, .1, .08), far=0.0, glow=0.0, tex=None, k=0, amt=.12, gloss=.3):
        """Tapered stroke. tex: 'fib' sinew, 'seg' overlapping rings, 'rib' ridges."""
        pts, base, far = self._t(pts), base * self.k + self.depth, max(far, self.haze)
        w = self.k * np.interp(np.linspace(0, 1, len(pts)), np.linspace(0, 1, len(w)), w)
        c = curve(np.column_stack([np.asarray(pts, float), w]))
        r = np.maximum(c[:, 2], .0015) * PPM
        q = self.px(c[:, :2])
        m = int(r.max() * 1.3 + 4)
        x0, y0 = np.maximum(q.min(0).astype(int) - m, 0)
        x1, y1 = q.max(0).astype(int) + m
        if min(y1, self.h) - y0 < 2 or min(x1, self.w) - x0 < 2:
            return              # off the canvas
        sl = (slice(y0, min(y1, self.h)), slice(x0, min(x1, self.w)))
        yy, xx = np.mgrid[sl]
        if yy.size == 0:
            return
        d, i = cKDTree(q).query(np.stack([xx, yy], -1).reshape(-1, 2))
        d, i = d.reshape(xx.shape), i.reshape(xx.shape)
        t = np.gradient(q, axis=0)[i]
        v = np.sign(t[..., 0] * (yy - q[i, 1]) - t[..., 1] * (xx - q[i, 0])) * d / r[i]
        s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(q, axis=0).T))])[i] / s_len(q)
        rr = r[i]
        bump = np.zeros_like(d)
        if tex == "seg":
            saw = (s * k + .10 * v * v) % 1
            bump = amt * (saw - .5)
            rr = rr * (1 + amt * .9 * (saw - .6))
        elif tex == "fib":
            bump = amt * (np.sin(v * k * 1.3 + self.big[sl] * .8 + s * 6) * .75 + .35 * np.sin(v * k * 2.9 - s * 9) + .12 * self.mid[sl])
        elif tex == "rib":
            bump = amt * np.sin(s * k * 2 * np.pi)
        e = np.clip(1 - (d / rr) ** 2, 0, 1)
        h = (np.sqrt(e) + bump * np.minimum(1, e * 4)) * rr / PPM
        self._put(sl, d < rr, h, base, col, far, glow, gloss)

    def shape(self, pts, base=0.0, col=(.1, .06, .06), bulge=.09, far=0.0, glow=0.0, tex=None, k=0, amt=.05, gloss=.6, sharp=False, soft=.12):
        """Filled outline, domed toward the viewer."""
        pts, base, far = self._t(pts), base * self.k + self.depth, max(far, self.haze)
        bulge, soft = bulge * self.k, soft * self.k
        c = pts if sharp else curve(np.vstack([pts, pts[:1]]))[:, :2]
        q = self.px(c)
        x0, y0 = np.maximum(q.min(0).astype(int) - 3, 0)
        x1, y1 = q.max(0).astype(int) + 3
        if min(y1, self.h) - y0 < 2 or min(x1, self.w) - x0 < 2:
            return              # off the canvas
        sl = (slice(y0, min(y1, self.h)), slice(x0, min(x1, self.w)))
        from PIL import ImageDraw
        im = Image.new("L", (sl[1].stop - x0, sl[0].stop - y0))
        ImageDraw.Draw(im).polygon([tuple(p - (x0, y0)) for p in q], fill=255)
        m = np.asarray(im) > 0
        d = nd.distance_transform_edt(m) / PPM
        e = np.clip(d / soft, 0, 1)
        h = bulge * np.sqrt(1 - (1 - e) ** 2)
        yy, xx = np.mgrid[sl]
        if tex == "rays":        # growth lines fanning from the first point
            a = np.arctan2(yy - q[0, 1], xx - q[0, 0])
            h = h + amt * bulge * np.sin(a * k + (self.mid[sl] * .5 if amt < .2 else self.big[sl] * .9)) * e
        elif tex == "rings":
            r = np.hypot(yy - q[0, 1], xx - q[0, 0]) / PPM
            h = h + amt * bulge * (((r * k) % 1) - .5) * e
        elif tex == "pit":
            h = h + amt * bulge * self.mid[sl] * e
        self._put(sl, m, h, base, col, far, glow, gloss)

    def plate(self, pts, base=0.0, col=(.1, .3, .32), t=.03, bevel=.03, far=0.0, wear=1.0, gloss=.55, glow=0.0):
        """Flat armour plate: straight edges, a chamfer all round, rubbed corners."""
        from PIL import ImageDraw
        q = self.px(self._t(pts))
        base, far, t, bevel = base * self.k + self.depth, max(far, self.haze), t * self.k, bevel * self.k
        x0, y0 = np.maximum(q.min(0).astype(int) - 3, 0)
        x1, y1 = q.max(0).astype(int) + 3
        if min(y1, self.h) - y0 < 2 or min(x1, self.w) - x0 < 2:
            return
        sl = (slice(y0, min(y1, self.h)), slice(x0, min(x1, self.w)))
        im = Image.new("L", (sl[1].stop - x0, sl[0].stop - y0))
        ImageDraw.Draw(im).polygon([tuple(p - (x0, y0)) for p in q], fill=255)
        m = np.asarray(im) > 0
        d = nd.distance_transform_edt(m) / PPM
        self._put(sl, m, t * np.clip(d / bevel, 0, 1), base, col, far, glow, gloss)
        mine = self.id[sl] == self.n
        rub = np.exp(-((d - .3 * bevel) / (.0045 * self.k + .001)) ** 2) * np.clip(self.mid[sl] * .8 + .35, 0, 1) * wear
        chips = (self.fine[sl] + self.mid[sl] * 1.2 > 2.5) * .55 * wear
        grime = np.clip(self.big[sl] * .22 + self.mid[sl] * .10, 0, .5) * wear
        c = self.col[sl]
        c[mine] = (c * (1 - grime[..., None]))[mine]
        a = np.clip(rub + chips, 0, .85)[..., None]
        c[mine] = (c * (1 - a) + np.array([.52, .55, .54]) * a)[mine]

    def mark(self, pts, w, col=(.02, .025, .03), a=.85, last=True):
        """Paint a line on what is already there: seams, stripes, scratches."""
        q = self.px(self._t(pts))
        q = np.concatenate([np.linspace(u, v, max(2, int(np.hypot(*(v - u)) / 2))) for u, v in zip(q, q[1:])])
        r = w * self.k * PPM
        x0, y0 = np.maximum((q.min(0) - r - 2).astype(int), 0)
        x1, y1 = (q.max(0) + r + 3).astype(int)
        sl = (slice(y0, min(y1, self.h)), slice(x0, min(x1, self.w)))
        yy, xx = np.mgrid[sl]
        if yy.size == 0:
            return
        d = cKDTree(q).query(np.stack([xx, yy], -1).reshape(-1, 2))[0].reshape(xx.shape)
        k = np.clip(r - d + .5, 0, 1) * a * ((self.id[sl] == self.n) if last else 1)
        self.col[sl] = self.col[sl] * (1 - k[..., None]) + np.array(col) * k[..., None]

    def render(self, scale=.5, figure=None):
        z = np.where(self.id > 0, self.z - self.dep, 0)
        on = self.id > 0
        zz = nd.gaussian_filter(z, 1.0) * PPM + self.fine * .16 + self.mid * .13
        gy, gx = np.gradient(zz)
        n = np.stack([-gx, gy, np.ones_like(gx)], -1)
        n /= np.linalg.norm(n, axis=-1, keepdims=True)
        def L(*v):
            v = np.array(v, float)
            return np.clip((n * (v / np.linalg.norm(v))).sum(-1), 0, 1)
        key, rim, fill = L(-.45, .8, .55), L(.95, .42, .10), L(-.8, -.25, .5)
        occ = np.clip((nd.gaussian_filter(np.where(on, z, z[on].min()), 16) - z) * 7, 0, 1)
        key = key * .8 + .2 * np.clip((key - .42) * 7, 0, 1)           # a little paint-stroke stepping
        c = self.col[..., :]
        img = c * (.16 + 1.25 * key[..., None] * np.array([1, .95, .88]) + .30 * fill[..., None] * np.array([.7, .9, 1.1]))
        img = img * (1 - .75 * occ[..., None])
        img += (np.clip(rim - .35, 0, 1) ** 1.3)[..., None] * np.array([1.0, .60, .30]) * (.30 + .7 * self.gloss[..., None]) * .85
        half = L(-.35, .75, 1.1)
        img += (half ** 40)[..., None] * self.gloss[..., None] * .35
        img *= (1 + .10 * self.mid + .05 * self.fine)[..., None]
        # backdrop: dusty dusk, a pale pool of light behind the figure
        yy, xx = np.mgrid[:self.h, :self.w]
        u, v = xx / self.w, yy / self.h
        pool = np.exp(-(((u - .52) / .42) ** 2 + ((v - .52) / .45) ** 2))
        bg = np.array([.50, .49, .47]) * (.62 + .55 * pool + .030 * self.big + .012 * self.mid)[..., None]
        gl = H * PPM
        fl = np.clip((yy - gl + .10 * PPM + self.big * 6) / (.22 * PPM), 0, 1)
        bg = bg * (1 - .28 * fl[..., None]) * np.array([1, .985, .96])
        cols = np.where(on.any(0), 1.0, 0)
        low = (on & (yy > gl - .35 * PPM)).sum(0) / (.35 * PPM)
        sh = nd.gaussian_filter1d(cols * .45 + low * 1.3, 38)[None] * np.exp(-((yy - gl - 8) / (.065 * PPM)) ** 2)
        bg = bg * (1 - .62 * np.clip(sh, 0, 1)[..., None])
        if figure is not None:
            bg = bg * (1 - .30 * figure[..., None])
        img = img * (1 - self.far[..., None]) + bg * .62 * self.far[..., None]
        # ink where one shape passes over another
        zf = np.where(on, self.z, -1)
        jump = np.maximum(np.abs(nd.sobel(zf, 0)), np.abs(nd.sobel(zf, 1)))
        ids = nd.maximum_filter(self.id, 3) != nd.minimum_filter(self.id, 3)
        ink = nd.gaussian_filter((ids & (jump > .05)).astype(float), 1.0 ) * (.75 + .25 * self.mid.clip(-1, 1))
        a = nd.gaussian_filter(on.astype(float), .8)[..., None]
        img = bg * (1 - a) + np.clip(img, 0, 1) * a
        img *= 1 - .75 * np.clip(ink * 1.2, 0, 1)[..., None]
        g = self.em * on
        img = img * (1 - np.clip(g, 0, 1)[..., None]) + np.array(self.tint) * np.clip(g, 0, 1)[..., None]
        for s, k in ((7, .55), (30, .65), (80, .5)):
            img += nd.gaussian_filter(g, s)[..., None] * np.array(self.halo) * k
        img = np.clip(img, 0, 1) ** (1 / 1.35)
        img += self.rng.standard_normal(on.shape)[..., None] * .014
        im = Image.fromarray((np.clip(img, 0, 1) * 255).astype("uint8"))
        return im.resize((int(self.w * scale), int(self.h * scale)), Image.LANCZOS)


def s_len(q):
    return max(1e-6, np.hypot(*np.diff(q, axis=0).T).sum())
