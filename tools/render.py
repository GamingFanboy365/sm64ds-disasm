"""A small software rasterizer for model previews.

Orthographic camera, z-buffer, one texture per triangle with colour
modulation, texel and polygon opacity. Everything is plain Python, so the
inner loop is written for speed first.
"""

import math

import png

BACKGROUND = (58, 64, 78), (104, 112, 128)     # top and bottom of the picture


class Surface:
    """What a triangle is painted with."""

    __slots__ = ("width", "height", "texels", "wrap_s", "wrap_t", "alpha",
                 "front", "back", "blend", "tables")

    def __init__(self, width=0, height=0, texels=None, wrap_s="clamp",
                 wrap_t="clamp", alpha=255, front=True, back=True,
                 blend=False):
        """texels: width * height tuples (r, g, b, a), or None."""
        self.width, self.height, self.texels = width, height, texels
        self.wrap_s, self.wrap_t = wrap_s, wrap_t
        self.alpha, self.front, self.back = alpha, front, back
        self.blend = blend or alpha < 255
        self.tables = None

    def lookup(self):
        """Tables from a texel coordinate (reduced by a mask) to a column and
        to the start of a row."""
        if self.tables is None:
            self.tables = (_axis(self.width, self.wrap_s, 1),
                           _axis(self.height, self.wrap_t, self.width))
        return self.tables


def _axis(size, wrap, factor):
    if wrap == "clamp":
        return None
    span = list(range(size))
    if wrap == "mirror":
        span += span[::-1]
    return [i * factor for i in span]


class Camera:
    """Looks at the origin from `yaw` degrees around the vertical axis and
    `pitch` degrees above the horizon."""

    def __init__(self, yaw=30.0, pitch=25.0):
        a, b = math.radians(yaw), math.radians(pitch)
        ca, sa, cb, sb = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
        self.right = (ca, 0.0, -sa)
        self.up = (-sa * sb, cb, -ca * sb)
        self.towards = (sa * cb, sb, ca * cb)       # from the scene to the eye

    def view(self, p):
        x, y, z = p
        r, u, t = self.right, self.up, self.towards
        return (x * r[0] + y * r[1] + z * r[2], x * u[0] + y * u[1] + z * u[2],
                x * t[0] + y * t[1] + z * t[2])


def frame(points, size, margin=0.05):
    """(scale, dx, dy) that fits view-space points into a square picture."""
    if not points:
        return 1.0, size / 2, size / 2
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    left, right, low, high = min(xs), max(xs), min(ys), max(ys)
    extent = max(right - left, high - low) or 1.0
    scale = size * (1 - 2 * margin) / extent
    return (scale, size / 2 - scale * (left + right) / 2,
            size / 2 + scale * (low + high) / 2)


def visible_area(triangles, camera):
    """Sum of the projected areas of all faces that show towards the camera."""
    total, view = 0.0, camera.view
    for surface, corners in triangles:
        a, b, c = [view(corner[0]) for corner in corners]
        area = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
        if surface.front if area > 0 else surface.back:
            total += abs(area)
    return total


def render(triangles, camera, size):
    """triangles: list of (surface, three vertices), a vertex being
    ((x, y, z), (u, v) in texels, (r, g, b) from 0 to 255).
    Returns size * size RGB pixels."""
    top, bottom = BACKGROUND
    red, green, blue = [], [], []
    for y in range(size):
        k = y / max(1, size - 1)
        for plane, a, b in zip((red, green, blue), top, bottom):
            plane.extend([a + (b - a) * k] * size)
    depth = [-1e30] * (size * size)

    cache = {}
    seen = []
    for surface, corners in triangles:
        view = []
        for corner in corners:
            p = corner[0]
            v = cache.get(p)
            if v is None:
                v = cache[p] = camera.view(p)
            view.append(v)
        seen.append((surface, view, corners))
    scale, dx, dy = frame(list(cache.values()), size)

    solid, clear = [], []
    for surface, view, corners in seen:
        points = [(v[0] * scale + dx, dy - v[1] * scale, v[2]) for v in view]
        (ax, ay, _), (bx, by, _), (cx, cy, _) = points
        area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        if not area or not (surface.back if area > 0 else surface.front):
            continue
        item = (sum(p[2] for p in points), surface, points, corners, area)
        (clear if surface.blend else solid).append(item)
    clear.sort(key=lambda item: item[0])
    planes = red, green, blue, depth, size
    for _, surface, points, corners, area in solid:
        _fill(planes, surface, points, corners, area, False)
    for _, surface, points, corners, area in clear:
        _fill(planes, surface, points, corners, area, True)

    out = bytearray(3 * size * size)
    for channel, plane in enumerate((red, green, blue)):
        out[channel::3] = bytes([min(255, max(0, int(v))) for v in plane])
    return bytes(out)


def _fill(planes, surface, points, corners, area, blend):
    red, green, blue, depth, size = planes
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = points
    y0 = max(0, math.ceil(min(ay, by, cy) - 0.5))
    y1 = min(size - 1, math.floor(max(ay, by, cy) - 0.5))
    if y0 > y1:
        return
    # Barycentric weights of b and c change by these amounts per pixel.
    wbx, wby = (cy - ay) / area, -(cx - ax) / area
    wcx, wcy = -(by - ay) / area, (bx - ax) / area
    (_, (au, av), ac), (_, (bu, bv), bc), (_, (cu, cv), cc) = corners

    def plane(a, b, c):
        gx = (b - a) * wbx + (c - a) * wcx
        gy = (b - a) * wby + (c - a) * wcy
        return a - gx * (ax - 0.5) - gy * (ay - 0.5), gx, gy

    z_0, z_x, z_y = plane(az, bz, cz)
    texels = surface.texels
    if texels is not None:
        u_0, u_x, u_y = plane(au, bu, cu)
        v_0, v_x, v_y = plane(av, bv, cv)
        columns, rows = surface.lookup()
        width, height = surface.width, surface.height
        last_s, last_t = width - 1, height - 1
        mask_s = len(columns) - 1 if columns else 0
        mask_t = len(rows) - 1 if rows else 0
    flat = ac == bc == cc
    if flat:
        r, g, b = ac
        plain = r == g == b == 255
        if texels is None:
            fr, fg, fb = r, g, b
        kr, kg, kb = r / 255, g / 255, b / 255
    else:
        plain = False
        r_0, r_x, r_y = plane(ac[0], bc[0], cc[0])
        g_0, g_x, g_y = plane(ac[1], bc[1], cc[1])
        b_0, b_x, b_y = plane(ac[2], bc[2], cc[2])
    opacity = surface.alpha / 255

    edges = ((ax, ay, bx, by), (bx, by, cx, cy), (cx, cy, ax, ay))
    for y in range(y0, y1 + 1):
        middle = y + 0.5
        cross = []
        for px, py, qx, qy in edges:
            if (py <= middle) != (qy <= middle):
                cross.append(px + (middle - py) * (qx - px) / (qy - py))
        if len(cross) != 2:
            continue
        left, right = cross if cross[0] < cross[1] else cross[::-1]
        x0, x1 = max(0, math.ceil(left - 0.5)), min(size, math.ceil(right - 0.5))
        base = y * size
        for x in range(x0, x1):
            at = base + x
            z = z_0 + z_x * x + z_y * y
            if z <= depth[at]:
                continue
            if texels is None:
                a = opacity
                if not flat:
                    fr = r_0 + r_x * x + r_y * y
                    fg = g_0 + g_x * x + g_y * y
                    fb = b_0 + b_x * x + b_y * y
            else:
                s = int((u_0 + u_x * x + u_y * y) // 1)
                t = int((v_0 + v_x * x + v_y * y) // 1)
                if columns:
                    s = columns[s & mask_s]
                elif s < 0:
                    s = 0
                elif s > last_s:
                    s = last_s
                if rows:
                    t = rows[t & mask_t]
                elif t < 0:
                    t = 0
                else:
                    t = (last_t if t > last_t else t) * width
                fr, fg, fb, a = texels[t + s]
                if not a:
                    continue
                if flat:
                    if not plain:
                        fr, fg, fb = fr * kr, fg * kg, fb * kb
                else:
                    fr *= (r_0 + r_x * x + r_y * y) / 255
                    fg *= (g_0 + g_x * x + g_y * y) / 255
                    fb *= (b_0 + b_x * x + b_y * y) / 255
                a = a * opacity / 255
            if blend and a < 0.99:
                red[at] += (fr - red[at]) * a
                green[at] += (fg - green[at]) * a
                blue[at] += (fb - blue[at]) * a
            else:
                red[at], green[at], blue[at] = fr, fg, fb
                depth[at] = z


def shrink(pixels, size, factor):
    """Average factor * factor blocks of an RGB picture."""
    if factor == 1:
        return pixels
    small = size // factor
    out = bytearray(3 * small * small)
    parts = factor * factor
    for channel in range(3):
        plane = pixels[channel::3]
        for y in range(small):
            rows = []
            for k in range(factor):
                start = (y * factor + k) * size
                row = plane[start:start + small * factor]
                rows += [row[i::factor] for i in range(factor)]
            start = 3 * y * small + channel
            out[start:start + 3 * small:3] = bytes(
                [sum(v) // parts for v in zip(*rows)])
    return bytes(out)


def picture(triangles, size=256, camera=None, smooth=2):
    """PNG bytes of a preview; drawn `smooth` times larger, then averaged."""
    big = size * smooth
    pixels = render(triangles, camera or Camera(), big)
    return png.encode(size, size, shrink(pixels, big, smooth))
