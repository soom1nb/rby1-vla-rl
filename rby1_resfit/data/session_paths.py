"""Recording layout shared by the recorder and the offline tools."""

from pathlib import Path

RESFIT_META = "resfit_meta"


def session_meta_dir(root: str | Path, override: str | Path | None = None) -> Path:
    """Read/resume one complete set of sidecars. Never mix layouts by episode."""
    if override is not None:
        return Path(override).expanduser()
    root = Path(root).expanduser()
    inside = root / RESFIT_META
    if inside.exists() or inside.is_symlink():
        return inside
    legacy = root.with_name(root.name + "_resfit_meta")
    return legacy if legacy.is_dir() else inside
