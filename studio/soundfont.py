"""Local-only instrument resources shared by the score editor and MIDI renderer."""
from functools import lru_cache
import hashlib
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

from models.fetch import BANK, BANK_HASH

MODULES = Path(__file__).resolve().parents[1] / "node_modules"
CORE = MODULES / "spessasynth_core"
LITE = MODULES / "@coderline/alphatab/dist/soundfont/sonivox.sf2"
router = APIRouter()


@lru_cache(maxsize=2)
def _verified(path, mtime_ns, size):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() == BANK_HASH


def instrument_bank():
    try:
        info = BANK.stat()
        if _verified(BANK, info.st_mtime_ns, info.st_size):
            return BANK, "GeneralUser GS"
    except OSError:
        pass
    if LITE.is_file():
        return LITE, "Sonivox"
    raise FileNotFoundError("Run the Fretveil installer to restore the instrument library.")


@router.get("/api/instruments/bank")
def bank():
    path, name = instrument_bank()
    return FileResponse(path, media_type="application/octet-stream", headers={"X-SoundFont": name})


@router.get("/api/instruments/{name}")
def module(name: str):
    # ES module workers have no import map. Resolve the pinned npm package's
    # two bare imports here, without exposing node_modules as a directory.
    kind = "text/javascript"
    if name == "core.js":
        code = (CORE / "dist/index.js").read_text("utf8")
        code = code.replace('from "stb-vorbis"', 'from "./vorbis.js"')
        code = code.replace('from "fflate"', 'from "./inflate.js"')
        return Response(code, media_type=kind)
    inflate = CORE / "node_modules/fflate/esm/browser.js"
    modules = {
        "vorbis.js": MODULES / "stb-vorbis/dist/index.js",
        "inflate.js": inflate if inflate.exists() else MODULES / "fflate/esm/browser.js",
    }
    modules.update({p.name: p for p in (CORE / "dist").glob("rolldown-runtime-*.js")})
    if name not in modules:
        raise HTTPException(status_code=404)
    return FileResponse(modules[name], media_type=kind)
