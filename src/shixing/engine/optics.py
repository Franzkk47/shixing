"""Adapted from StarFlow V2 raw_engine. Sensor coordinates before EXIF orientation."""
import math
from functools import lru_cache
from typing import Optional, List, Tuple
import cv2
import numpy as np
import exifread
# Standard CIE XYZ (D65) -> Linear sRGB matrix
XYZ_TO_SRGB = np.array(
    [
        [3.2404542, -1.5371385, -0.4985314],
        [-0.9692660, 1.8760108, 0.0415560],
        [0.0556434, -0.2040259, 1.0572252],
    ],
    dtype=np.float64,
)

def _bayer_hot_pixel_fix(raw_f32: np.ndarray, sigma_thresh: float = 8.0) -> np.ndarray:
    """Repair isolated hot/dead pixels per Bayer sub-plane before demosaic.

    Operates on each 2x2 phase separately so true stars (which span >=2x2 Bayer
    photosites) are untouched while single-photosite sensor hot pixels are replaced
    with their 3x3 same-color median.
    """
    out = raw_f32.copy()
    for dy in (0, 1):
        for dx in (0, 1):
            sub = out[dy::2, dx::2]
            med = cv2.medianBlur(sub, 3)
            diff = sub - med
            mad = float(np.median(np.abs(diff[::4, ::4]))) * 1.4826
            thr = max(mad * sigma_thresh, np.finfo(np.float32).eps)
            # Only replace extreme isolated spikes (also verify 4-neighbors are low)
            hot = diff > thr
            if np.any(hot):
                # Protect actual star peaks: a star peak has elevated same-color neighbors
                nb_max = np.maximum.reduce(
                    [
                        np.roll(sub, 1, axis=0),
                        np.roll(sub, -1, axis=0),
                        np.roll(sub, 1, axis=1),
                        np.roll(sub, -1, axis=1),
                    ]
                )
                isolated = hot & ((sub - nb_max) > 0.86 * diff)
                sub[isolated] = med[isolated]
                out[dy::2, dx::2] = sub
    return out


@lru_cache(maxsize=1)
def build_sony_lens_maps(
    h: int,
    w: int,
    distortion_params: Optional[List[int]],
    vignette_params: Optional[List[int]],
    max_vig_gain: float = 3.2,
    grid_step: int = 16,
) -> Tuple[Optional[Tuple[np.ndarray, np.ndarray]], Optional[np.ndarray]]:
    """Build smooth lens undistortion remap & multiplicative vignette flat-field gain.

    Uses Sony SubIFD0 0x7037 (DistortionCorrParams) and 0x7032 (VignettingCorrParams)
    evaluated on `r_k = sqrt((k + 0.5) / N)` normalized to sensor half-diagonal.
    """
    cy, cx = (h - 1) * 0.5, (w - 1) * 0.5
    rmax = math.hypot(cx, cy)

    # Coarse grid for speed, cubic-upsampled to full res
    gy = np.linspace(0.0, h - 1.0, max(16, h // grid_step + 1), dtype=np.float32)
    gx = np.linspace(0.0, w - 1.0, max(16, w // grid_step + 1), dtype=np.float32)
    xx, yy = np.meshgrid(gx, gy)
    dx = xx - cx
    dy = yy - cy
    rn = np.hypot(dx, dy) / rmax

    dist_maps = None
    if distortion_params is not None and len(distortion_params) >= 4:
        arr = np.asarray(distortion_params, dtype=np.float64)
        n = len(arr)
        knots = np.sqrt((np.arange(n, dtype=np.float64) + 0.5) / n)
        # Prepend r=0 -> 0 distortion
        k_ext = np.concatenate([[0.0], knots, [1.2]])
        v_ext = np.concatenate([[0.0], arr, [arr[-1]]])
        d_val = np.interp(rn, k_ext, v_ext).astype(np.float32)
        scale = 1.0 + d_val / 32768.0
        # Displacement from identity so upsampling is ultra-accurate
        disp_x = (dx * (scale - 1.0)).astype(np.float32)
        disp_y = (dy * (scale - 1.0)).astype(np.float32)
        full_dx = cv2.resize(disp_x, (w, h), interpolation=cv2.INTER_CUBIC)
        full_dy = cv2.resize(disp_y, (w, h), interpolation=cv2.INTER_CUBIC)
        ix = np.arange(w, dtype=np.float32)[None, :]
        iy = np.arange(h, dtype=np.float32)[:, None]
        map_x = ix + full_dx
        map_y = iy + full_dy
        dist_maps = (map_x, map_y)

    vig_gain = None
    if vignette_params is not None and len(vignette_params) >= 4:
        arr = np.asarray(vignette_params, dtype=np.float64)
        n = len(arr)
        knots = np.sqrt((np.arange(n, dtype=np.float64) + 0.5) / n)
        k_ext = np.concatenate([[0.0], knots, [1.2]])
        v_ext = np.concatenate([[arr[0]], arr, [arr[-1]]])
        # Evaluate vignette gain at the SOURCE (sensor) radius!
        if dist_maps is not None:
            rn_src = rn * scale
        else:
            rn_src = rn
        v_val = np.interp(rn_src, k_ext, v_ext).astype(np.float32)
        gain_coarse = np.power(2.0, v_val / 8192.0).astype(np.float32)
        gain_coarse = np.clip(gain_coarse, 1.0, float(max_vig_gain))
        vig_gain = cv2.resize(gain_coarse, (w, h), interpolation=cv2.INTER_CUBIC)

    return dist_maps, vig_gain


def compute_cam_to_linear_srgb_matrix(
    rgb_xyz_matrix: Optional[np.ndarray],
    wb_gains: Tuple[float, float, float],
) -> np.ndarray:
    """Compute 3x3 matrix mapping raw linear CamRGB -> linear sRGB with given WB gains.

    In LibRaw/Adobe DNG, `rgb_xyz_matrix` maps XYZ(D65) -> un-whitebalanced CamRGB,
    meaning `cam_d65 = rgb_xyz_matrix @ D65_XYZ` equals the camera's native D65 response.
    Therefore `cam_to_srgb_norm = (XYZ_TO_SRGB @ inv(M)) @ diag(cam_d65 / cam_d65[1])`
    maps white-balanced CamRGB (where neutral = [1, 1, 1]) -> linear sRGB with row sums = 1.
    Right-multiplying by `diag(wb)` then maps raw CamRGB directly to linear sRGB!
    """
    wb = np.asarray(wb_gains, dtype=np.float64)
    if rgb_xyz_matrix is None or np.allclose(rgb_xyz_matrix, 0.0):
        return np.diag(wb).astype(np.float32)

    try:
        M = rgb_xyz_matrix[:3, :3].astype(np.float64)
        d65 = np.array([0.95047, 1.0, 1.08883], dtype=np.float64)
        cam_d65 = M @ d65
        if abs(cam_d65[1]) < 1e-6:
            return np.diag(wb).astype(np.float32)
        cam_d65_rel = cam_d65 / cam_d65[1]
        cam_to_xyz = np.linalg.inv(M)
        cam_to_srgb = XYZ_TO_SRGB @ cam_to_xyz
        m_norm = cam_to_srgb @ np.diag(cam_d65_rel)
        row_sums = m_norm.sum(axis=1, keepdims=True)
        row_sums = np.where(np.abs(row_sums) < 1e-6, 1.0, row_sums)
        m_norm = m_norm / row_sums
        m = m_norm @ np.diag(wb)
        return m.astype(np.float32)
    except np.linalg.LinAlgError:
        return np.diag(wb).astype(np.float32)



def optics(file, raw, wb, meta):
    tags = exifread.process_file(file,details=True)
    def table(tag):
        row = tags.get("EXIF SubIFD0 Tag 0x"+tag)
        if row and 4 <= row.values[0] < len(row.values):
            return tuple(map(int,row.values[1:1+row.values[0]]))
    dist, vig = table("7037"), table("7032")
    m = raw.rgb_xyz_matrix[:3,:3]
    if not np.isfinite(m).all() or np.linalg.cond(m)>100 or not np.all(wb>0):
        raise ValueError("invalid camera calibration")
    matrix = compute_cam_to_linear_srgb_matrix(m,wb)
    meta["calibration"] = dict(matrix=matrix.tolist(),daylight=wb.tolist(),
        black=list(raw.black_level_per_channel),white=raw.white_level,
        distortion=dist,vignette=vig,distortion_divisor=32768,gain_divisor=8192,
        model=meta["model"],orientation=meta["orientation"],focal=meta["focal"],
        aperture=meta["aperture"],iso=meta["iso"],exposure=meta["exposure"])
    maps,gain=build_sony_lens_maps(*raw.raw_image_visible.shape,dist,vig)
    if maps and any(a.min()<0 or a.max()>n-1 for a,n in zip(maps,raw.raw_image_visible.shape[::-1])):
        raise ValueError("lens map exceeds sensor")
    return maps,gain
