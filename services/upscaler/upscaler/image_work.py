"""Local-only image transformations. Neither phase reads or writes job state."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from upscaler import analysis

_PILLOW_LOCK = threading.Lock()
_EXIF_ORIENTATION = 0x0112


class ImageWorkError(ValueError):
    """A validation error safe to show to the operator."""


def _icc_fits(icc: bytes, mode: str) -> bool:
    """Whether an ICC profile describes the colour space of image ``mode``."""
    space = icc[16:20]  # the profile header's data colour space signature
    if mode in ("RGB", "RGBA"):
        return space == b"RGB "
    if mode == "L":
        return space == b"GRAY"
    return False


def _save_proof(image: Image.Image, count: int, directory: Path) -> None:
    analysis.proof(image, count).convert("RGB").save(
        directory / "proof.jpg", quality=88
    )


def prepare(directory: Path, mode: str, model: str, limit: float) -> dict[str, Any]:
    warnings: list[str] = []
    blockers: list[str] = []
    tile_info = None
    input_name = ""
    base: tuple[int, int] = (0, 0)
    input_size: tuple[int, int] = (0, 0)

    def too_big(size: tuple[int, int]) -> bool:
        # Checked from arithmetic before any pad, grid or PNG is built, so a
        # large import is refused without holding a second copy in memory.
        mp = size[0] * size[1] / 1_000_000
        if mp <= limit:
            return False
        blockers.append(
            f"Replicate input would be {size[0]}×{size[1]} ({mp:.2f} MP), above "
            f"the {limit:g} MP limit set for "
            f"{model}. Resize the image to fewer pixels and "
            "import it again."
        )
        return True

    with Image.open(directory / "source") as img:
        img.load()
        fmt = img.format or ""
        dpi = img.info.get("dpi", (0, 0))[0]
        profile = img.info.get("icc_profile") or b""
        icc = bool(profile)
        icc_rgb = _icc_fits(profile, "RGB")
        if icc and not icc_rgb:
            warnings.append(
                "The source's ICC profile is not an RGB profile. Its pixels "
                "are converted to RGB without colour management, and the "
                "profile is left off the master."
            )
        # The model may honour EXIF orientation and return a rotated
        # result whose size no longer matches; send upright pixels.
        rotated = img.getexif().get(_EXIF_ORIENTATION, 1) not in (0, 1)
        src = ImageOps.exif_transpose(img) if rotated else img
        width, height = src.size
        seams = analysis.seam_report(src)

        if mode == "tile":
            try:
                tile = analysis.extract_tile(src, seams)
            except analysis.AnalysisError as exc:
                blockers.append(str(exc))
                tile = None
            if tile is not None:
                tile_info = {
                    "box": list(tile.box),
                    "seam_ratio": tile.seam_ratio,
                    "good": tile.good,
                }
                if not tile.good:
                    warnings.append(
                        f"The best tile's seam ratio is {tile.seam_ratio}; "
                        "check the proof before confirming."
                    )
                base = tile.tile.size
                input_size = (base[0] * 3, base[1] * 3)
                tile.tile.save(directory / "tile.png")
                _save_proof(tile.tile, 3, directory)
                if not too_big(input_size):
                    grid = analysis.repeat_grid(tile.tile, 3)
                    input_name = "input.png"
                    grid.save(directory / input_name)
        elif mode == "wrap":
            if seams.verdict != "seamless":
                warnings.append(
                    f"The edges do not look seamless (verdict: {seams.verdict}); "
                    "“Seamless pattern” keeps a seam that is already there."
                )
            base = (width, height)
            pad = 2 * analysis.WRAP_PAD
            input_size = (width + pad, height + pad)
            if not too_big(input_size):
                padded = analysis.wrap_pad(src)
                input_name = "input.png"
                padded.save(directory / input_name)
        else:
            base = (width, height)
            input_size = (width, height)
            if too_big(input_size):
                pass
            elif not rotated and fmt == "PNG" and src.mode in ("RGB", "RGBA", "L"):
                input_name = "source"
            else:
                input_name = "input.png"
                rgb = src.convert("RGBA" if "A" in src.getbands() else "RGB")
                rgb.save(directory / input_name)
    input_mp = input_size[0] * input_size[1] / 1_000_000
    return {
        "input_name": input_name,
        "warnings": warnings,
        "blockers": blockers,
        "source": {
            "width": width,
            "height": height,
            "megapixels": round(width * height / 1_000_000, 2),
            "format": fmt,
            "dpi_tag": round(float(dpi)) if dpi else 0,
            "icc": icc,
            "icc_rgb": icc_rgb,
            "exif_rotated": rotated,
        },
        "seams": {
            "lr_ratio": seams.lr_ratio,
            "tb_ratio": seams.tb_ratio,
            "verdict": seams.verdict,
            "period_h": seams.periods_h[0][0] if seams.periods_h else None,
            "period_v": seams.periods_v[0][0] if seams.periods_v else None,
            "analysed_at_scale": round(seams.scale, 3),
        },
        "tile": tile_info,
        "base": list(base),
        "input": {
            "width": input_size[0],
            "height": input_size[1],
            "megapixels": round(input_mp, 2),
        },
    }


def postprocess(
    directory: Path, output: str, job: dict[str, Any], limit: float, dpi: int
) -> dict[str, str]:
    output_path = Path(output)
    with Image.open(directory / "source") as src:
        icc = src.info.get("icc_profile")
    scale = job["scale"]
    expected = (job["input"]["width"] * scale, job["input"]["height"] * scale)
    prefit = job.get("prefit", 1)
    returned = (expected[0] * prefit, expected[1] * prefit)
    output_limit = int(limit * 1_000_000)
    if returned[0] * returned[1] > output_limit:
        raise ImageWorkError(
            f"Provider output is {returned[0]}×{returned[1]} before the "
            "prefit correction, above the "
            f"{limit:g} MP output limit"
        )
    # Compare the provider-controlled header before decoding pixels. This
    # avoids loading an unexpectedly huge response merely to reject its size.
    with _PILLOW_LOCK:
        previous_limit = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = output_limit
        try:
            with Image.open(output_path) as out:
                if out.size != returned:
                    raise ImageWorkError(
                        f"Output is {out.size[0]}×{out.size[1]}, expected "
                        f"{returned[0]}×{returned[1]}"
                    )
                out.load()
                full = out.resize(expected, Image.LANCZOS) if prefit > 1 else out
                box = analysis.crop_box(job["mode"], tuple(job["base"]), scale)
                master = full.crop(box) if box else full.copy()
                if full is not out:
                    full.close()
                out.close()
        finally:
            Image.MAX_IMAGE_PIXELS = previous_limit
    if master.mode not in ("RGB", "RGBA", "L"):
        master = master.convert("RGB")
    # A CMYK or grey profile on RGB pixels would make colour-managed tools
    # misread the master, so copy the source's profile only when it fits.
    # Always passed: Pillow would otherwise write whatever profile the
    # provider's output carried.
    save_kwargs: dict[str, Any] = {
        "format": "PNG",
        "dpi": (dpi, dpi),
        "icc_profile": icc if icc and _icc_fits(icc, master.mode) else None,
    }
    master.save(directory / "master.png", **save_kwargs)
    if job["mode"] in ("wrap", "tile"):
        _save_proof(master, 2, directory)
    return {"size": f"{master.width}x{master.height}"}
