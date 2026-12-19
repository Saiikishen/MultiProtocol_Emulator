"""Prepare OpenROAD inputs for the Day 7 right-edge global-routing replay.

Use the unmodified GDS_logs ZIP from GitHub Actions run 49122704203.
Run python3 tools/replay_routing.py GDS_logs.zip, then follow the printed
command in the new output directory. No shell or Tcl code is read from the ZIP.
"""
import argparse
import hashlib
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "reports/local"
ARCHIVE_SHA256 = "63638f971dfe53aebfb6d1bcf09a38aea6dab2603dc1f7c261e8ffb2a66d50d7"
ODB_MEMBER = "runs/wokwi/38-openroad-resizertimingpostcts/tt_um_saiikishen_mpe.odb"
SDC_SHA256 = "a65ce47896576b5cca8626fd6d1caaffaf9a17a3d98932b2d3b01310fb15cf54"
PDK = "https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/e73adb4045731ddec21634146d536380057f6a26/"
# The CMOS5L SRAM directory links to the SG13G2 files in the pinned PDK.
LIBRARIES = {
    "ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib":
        "34163f3e7de9f854afac57332ba06f1739b78e7ac35660a8a5ddd39c570124ad",
    "ihp-sg13cmos5l/libs.ref/sg13cmos5l_io/lib/sg13cmos5l_io_typ_1p2V_3p3V_25C.lib":
        "024eb5be8858aca1416cf7bdccb91b25e5b1951a5ea5b242968047a2bd26d9f3",
    "ihp-sg13g2/libs.ref/sg13g2_sram/lib/RM_IHPSG13_1P_512x32_c2_bm_bist_typ_1p20V_25C.lib":
        "1a7409f75c7107385d01f8b2e9cde5d22ee54e1e914643b70e19833e03f3e9b0",
}
IMAGE = "ghcr.io/librelane/librelane@sha256:95c84e53d1859d0c2a1a766038679845b0cfd215d317785880c909d949818e07"


def library_bytes(relative, cache, offline):
    expected = LIBRARIES[relative]
    path = cache / Path(relative).name
    cached = path.exists()
    if cached or offline:
        data = path.read_bytes()
    else:
        with urlopen(PDK + relative, timeout=60) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Incorrect library SHA-256 for {path.name}")
    if not cached:
        cache.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return data


def prepare(archive, out, cache, *, offline=False):
    if out.exists():
        raise FileExistsError(f"Use a fresh --out directory to keep reports separate: {out}")
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ARCHIVE_SHA256:
            raise ValueError("Expected the original Day 7 GDS_logs ZIP from run 49122704203")
        with ZipFile(stream) as zf:
            odb = zf.read(ODB_MEMBER)
    sdc = (ROOT / "src/mpe.sdc").read_bytes()
    if hashlib.sha256(sdc).hexdigest() != SDC_SHA256:
        raise ValueError("src/mpe.sdc differs from the Day 7 constraints")
    inputs = {Path(key).name: library_bytes(key, cache, offline) for key in LIBRARIES}
    inputs["38.odb"] = odb
    inputs["mpe.sdc"] = sdc
    inputs["replay_routing.tcl"] = Path(__file__).with_suffix(".tcl").read_bytes()
    out.mkdir(parents=True)
    for name, data in inputs.items():
        (out / name).write_bytes(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Original GDS_logs ZIP")
    parser.add_argument("--out", type=Path, default=LOCAL / "day8-replay", help="New replay directory")
    parser.add_argument("--cache", type=Path, default=LOCAL / "day8-libs", help="Verified Liberty cache")
    parser.add_argument("--offline", action="store_true", help="Require the three cached Liberty files")
    args = parser.parse_args()
    try:
        prepare(args.archive, args.out, args.cache, offline=args.offline)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"Prepared {args.out}")
    print("Run from that directory in Linux or WSL. Expect GRT-0116 and 362 overflow units.")
    print('docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp '
          '-v "$PWD:/work" -w /work --entrypoint openroad '
          f'{IMAGE} -exit -threads 4 -no_splash replay_routing.tcl > route.log 2>&1')


if __name__ == "__main__":
    main()
