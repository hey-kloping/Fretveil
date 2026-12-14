"""Verify local models and restore missing weights from pinned upstream releases."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile


MODEL = Path(__file__).with_name("nmp.onnx")
REVISION = "fa5997af0a8210982619003269994a1be25eddf3"
URL = (f"https://raw.githubusercontent.com/spotify/basic-pitch/{REVISION}"
       "/basic_pitch/saved_models/icassp_2022/nmp.onnx")
DIGEST = "2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec"


def ensure_model(path=MODEL, url=URL, digest=DIGEST):
    path.parent.mkdir(exist_ok=True, parents=True)
    if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
        return
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        download = Path(folder) / path.name
        subprocess.run(["curl", "-fsSL", "--max-time", "240", "--retry", "2",
                        url, "-o", str(download)], check=True)
        if hashlib.sha256(download.read_bytes()).hexdigest() != digest:
            raise SystemExit("Model checksum mismatch. Download discarded.")
        download.replace(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument('--solo', action='store_true', help='Only verify the guitar model')
    args = parser.parse_args()
    ensure_model()
    if args.solo:
        print("Basic Pitch verified.")
        raise SystemExit(0)
    ensure_model(MODEL.parent / 'demucs' / '5c90dfd2-34c22ccb.th',
                 'https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/5c90dfd2-34c22ccb.th',
                 '34c22ccb381c6f9fdbf324f04e1e2fe21aaaf293f5ded163a162697ff9a02ddd')
    print("Basic Pitch and Demucs models verified.")
