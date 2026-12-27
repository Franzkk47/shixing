"""StarFlow V2 multiscale blur and protected gradient estimation."""
from typing import Tuple
import cv2
import numpy as np
def _fast_blur(img: np.ndarray, sigma: float) -> np.ndarray:
    """Fast large-sigma Gaussian blur via multi-step down/upsampling."""
    if sigma <= 3.5:
        return cv2.GaussianBlur(img, (0, 0), sigma)
    h, w = img.shape[:2]
    scale = 4 if sigma < 24.0 else 8
    sh, sw = max(8, h // scale), max(8, w // scale)
    small = cv2.resize(img, (sw, sh), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), sigma / scale)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)


def remove_background_gradient(
    sky_linear: np.ndarray,
    sky_mask: np.ndarray,
    strength: float = 0.88,
    milky_way_protect: bool = True,
) -> Tuple[np.ndarray, np.ndarray]:
    """Milky-Way-protected 2D cubic + radial chromatic background & Sony-ring removal.

    Fits a smooth surface (2D cubic polynomial + radial ring terms r^2, r^3, r^4, r^5)
    strictly on non-Milky-Way dark sky background cells via iterative asymmetric
    sigma-clipping (rejecting positive outliers tightly so Milky Way nebulosity is
    NEVER subtracted!). Subtracts uneven gradient/rings while keeping a clean neutral
    dark-sky reference pedestal.
    """
    h, w = sky_linear.shape[:2]
    if strength <= 0.0:
        return sky_linear.copy(), np.zeros_like(sky_linear)

    # Work on clean ~180px grid via block median (wipes all stars completely!)
    gh = 120
    gw = max(60, int(round(gh * w / h)))
    small = cv2.resize(sky_linear, (gw, gh), interpolation=cv2.INTER_AREA)
    small_mask = cv2.resize(sky_mask, (gw, gh), interpolation=cv2.INTER_AREA)
    # 5x5 median per channel wipes bright stars cleanly
    small_med = np.empty_like(small)
    for c in range(3):
        small_med[:, :, c] = cv2.medianBlur(small[:, :, c].astype(np.float32), 5)

    valid = small_mask > 0.75
    if int(valid.sum()) < 80:
        return sky_linear.copy(), np.zeros_like(sky_linear)

    yy, xx = np.mgrid[0:gh, 0:gw].astype(np.float64)
    xn = (xx - 0.5 * (gw - 1)) / (0.5 * max(gw, gh))
    yn = (yy - 0.5 * (gh - 1)) / (0.5 * max(gw, gh))
    rn = np.hypot(xn, yn)

    # Design matrix: 2D quadratic + radial terms (captures airglow ramp + residual Sony rings!)
    def build_design(x, y, r):
        return np.column_stack(
            [
                np.ones_like(x),
                x, y,
                x * x, x * y, y * y,
                x * x * x, x * x * y, x * y * y, y * y * y,
                r * r, r ** 3, r ** 4,
            ]
        )

    # Detect & exclude the bright Milky Way band from background fitting!
    luma_s = 0.2126 * small_med[:, :, 0] + 0.7152 * small_med[:, :, 1] + 0.0722 * small_med[:, :, 2]
    if milky_way_protect:
        # First fit a coarse 2D plane to luma so horizon airglow isn't confused with Milky Way
        v_idx = valid.ravel()
        A_p = np.column_stack([np.ones(v_idx.sum()), xn.ravel()[v_idx], yn.ravel()[v_idx], rn.ravel()[v_idx] ** 2])
        coef_p, *_ = np.linalg.lstsq(A_p, luma_s.ravel()[v_idx], rcond=None)
        plane = (
            coef_p[0] + coef_p[1] * xn + coef_p[2] * yn + coef_p[3] * (rn ** 2)
        )
        excess = luma_s - plane
        # Keep the darkest 62% of sky pixels (excludes bright Milky Way band!)
        thr_mw = float(np.percentile(excess[valid], 62))
        bg_sample = valid & (excess <= thr_mw)
    else:
        bg_sample = valid.copy()

    A_all = build_design(xn.ravel(), yn.ravel(), rn.ravel())
    bg_small = np.empty_like(small_med)
    # Regularize high-order radial/cubic terms lightly
    reg = np.diag([0.0, 1e-4, 1e-4, 5e-4, 5e-4, 5e-4, 2e-3, 2e-3, 2e-3, 2e-3, 5e-4, 2e-3, 5e-3])

    for c in range(3):
        vals = small_med[:, :, c].ravel().astype(np.float64)
        mask_c = bg_sample.ravel().copy()
        coef = np.zeros(A_all.shape[1], dtype=np.float64)
        # 4 rounds of asymmetric sigma-clipping (tight upper clip hugs true dark sky floor!)
        for _ in range(4):
            if int(mask_c.sum()) < 40:
                break
            A = A_all[mask_c]
            y = vals[mask_c]
            coef = np.linalg.solve(A.T @ A + reg, A.T @ y)
            res = vals - A_all @ coef
            r_sub = res[mask_c]
            mad = float(np.median(np.abs(r_sub - np.median(r_sub)))) * 1.4826
            mad = max(mad, 1e-6)
            mask_c = bg_sample.ravel() & (res > -3.0 * mad) & (res < 1.6 * mad)

        surf = (A_all @ coef).reshape(gh, gw).astype(np.float32)
        # Additional smooth radial residual ring table (captures narrow Sony concentric rings!)
        res_2d = small_med[:, :, c] - surf
        n_bins = 32
        r_edges = np.linspace(0.0, float(rn.max()) + 1e-4, n_bins + 1)
        r_centers = 0.5 * (r_edges[:-1] + r_edges[1:])
        r_vals = np.zeros(n_bins, dtype=np.float32)
        bg_2d = mask_c.reshape(gh, gw)
        for b in range(n_bins):
            bm = bg_2d & (rn >= r_edges[b]) & (rn < r_edges[b + 1])
            if int(bm.sum()) >= 6:
                r_vals[b] = float(np.percentile(res_2d[bm], 38))
        # Smooth radial residual slightly so it doesn't introduce new rings
        r_vals = cv2.GaussianBlur(r_vals.reshape(1, -1), (0, 0), sigmaX=1.0).ravel()
        ring_surf = np.interp(rn, r_centers, r_vals).astype(np.float32)
        bg_small[:, :, c] = surf + ring_surf * 0.92

    # Second pass: purely chromatic radial Sony-ring cancellation on (R - G) and (B - G)!
    # Preserves Milky Way luminance completely while erasing circular green/magenta Sony rings!
    res_all = small_med - bg_small
    n_cbins = 36
    re_c = np.linspace(0.0, float(rn.max()) + 1e-4, n_cbins + 1)
    rc_c = 0.5 * (re_c[:-1] + re_c[1:])
    for c in (0, 2):
        chroma_res = res_all[:, :, c] - res_all[:, :, 1]
        c_ring = np.zeros(n_cbins, dtype=np.float32)
        for b in range(n_cbins):
            bm = bg_sample & (rn >= re_c[b]) & (rn < re_c[b + 1])
            if int(bm.sum()) >= 6:
                c_ring[b] = float(np.median(chroma_res[bm]))
        c_ring = cv2.GaussianBlur(c_ring.reshape(1, -1), (0, 0), sigmaX=1.0).ravel()
        bg_small[:, :, c] += np.interp(rn, rc_c, c_ring).astype(np.float32) * 0.90

    # Upsample smooth background surface to full resolution
    bg_full = cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_CUBIC)

    # Subtract uneven gradient + chromatic cast using the NOISE-FREE smooth background model!
    # IMPORTANT: Never subtract raw per-pixel low percentiles (p18), because wider read noise
    # in R/B than G shifts p18 unevenly and causes magenta background bias!
    # Instead, align every channel's NOISE-FREE smoothed dark-sky floor cleanly to 0.0!
    bg_ref = np.empty(3, dtype=np.float32)
    for c in range(3):
        bg_ref[c] = float(np.percentile(bg_small[:, :, c][valid], 22))
    # Full gradient subtraction removes spatial variation AND neutralizes global R/G/B sky color
    cleaned = sky_linear - (bg_full * float(strength) + bg_ref[None, None, :] * (1.0 - float(strength)))

    # Fine-tune exact zero-point on heavily smoothed residual (zero pixel-noise bias!)
    sm_res = cv2.resize(cleaned, (gw, gh), interpolation=cv2.INTER_AREA)
    sm_res = cv2.GaussianBlur(sm_res, (7, 7), 0)
    for c in range(3):
        p20 = float(np.percentile(sm_res[:, :, c][valid], 20))
        cleaned[:, :, c] -= p20

    return cleaned.astype(np.float32), bg_full.astype(np.float32)


