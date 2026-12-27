"""Resume public research inputs and verify them before preparing offline training data."""

import argparse
import ftplib
import hashlib
import json
import re
import shutil
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

VIRAL = "Yuan-Shenghai/NTU-VIRAL-DATASET"
REVISION = "4a1b869551e7baff1eb6157a61c2f5c3e3d5ffbd"
ETH = ("meadow", "courtyard", "terrace", "playground", "electro", "facade", "delivery_area",
       "kicker", "pipes", "relief", "relief_2", "terrains", "office")
MIP = "https://storage.googleapis.com/gresearch/refraw360/360_v2.zip"


def flights():
    import requests

    files = {}
    for group in ("calibration", "sequences"):
        response = requests.get(f"https://huggingface.co/api/datasets/{VIRAL}/tree/"
                                f"{REVISION}/{group}", timeout=35)
        response.raise_for_status()
        for entry in response.json():
            path = entry["path"]
            if not re.fullmatch(r"sequences/[a-z]+_0[123]\.zip|calibration/calib_stereo"
                                r"(?:\.zip|_imu\.bag)", path):
                continue
            digest = entry["lfs"]["oid"]
            if not re.fullmatch("[0-9a-f]{64}", digest):
                raise ValueError("Missing publisher digest")
            files[Path(path).name] = dict(
                url=f"https://huggingface.co/datasets/{VIRAL}/resolve/{REVISION}/{path}",
                size=entry["size"], sha256=digest, license="CC BY-NC-SA 4.0",
            )
    if len(files) != 20:
        raise ValueError("Incomplete NTU VIRAL listing")
    return files


def catalog(group):
    if group == "indoor":
        return {f"{part}-{kind}.jsonl.gz": dict(
            url=f"https://storage.googleapis.com/rxr-data/rxr_{original}_{kind}.jsonl.gz"
                f"?generation={rev}",
            license="CC BY, Ku et al. Room-Across-Room, 2020",
            reference="https://github.com/google-research-datasets/RxR",
            size=size, md5=md5,
        ) for part, original, kind, rev, size, md5 in (
            ("train", "train", "guide", 1602190759966596, 75628389,
             "e44c44cabcbecfedb3116c9e5ccb651d"),
            ("train", "train", "follower", 1602190706191859, 13379258,
             "c282e994fbe9dd6115ae328d51849947"),
            ("unseen", "val_unseen", "guide", 1602190836417658, 12531576,
             "d44de46bb03e6eb03c866a00b1f36be8"),
            ("unseen", "val_unseen", "follower", 1602190814565138, 1719325,
             "6a7bb60c96ec85ba24ccc287309a29c7"),
        )}
    if group == "glacier":
        folder = "https://zenodo.org/records/25632273/files/"
        meta = dict(license="CC BY 4.0", doi="10.5281/zenodo.25632273")
        return {
            "surface.zip": dict(meta, url=folder+"07_2024_Borebreen-Spring_Model_OBJ.zip",
                                size=12425552, md5="32ef5d528daf3f7e90bec5c4a1946ad4"),
            "elevation.tif": dict(meta, url=folder+"02_2024_Borebreen-Spring_DEM.tif",
                                  size=589689545, md5="583885754e746f6d83dee0ba0a9e5e4b"),
            "slope.bin": dict(
                meta, url=folder+"01_2024_Borebreen-Spring_Images.zip",
                offset=6495471008, size=6812878918-6495471008,
                directory="09596a1273e440c0009add5524f51ac2dbd484988df40e551a6058623207cd3d",
                prefix="DJI_202404101420_004/", images=57,
            ),
        }
    if group == "routes":
        origin = ("https://huggingface.co/datasets/LeonMiao/AerialVLN/resolve/"
                  "07e42576f569d8e58d006ce1384734c5f34c6103/")
        return {name+".json": dict(
            url=origin+key+".json", size=size, sha256=digest,
            license="AerialVLN research mirror, local evaluation and training only",
            reference="https://www.kaggle.com/datasets/shuboliu/aerialvln",
        ) for name, key, size, digest in (
            ("train", "train", 303722815,
             "1135f75e632a0b01da4de7baf3836cf6bf382887d223cfec92fbf6b164bb6482"),
            ("heldout", "val_unseen", 48982587,
             "717bc0c6f3ebef3086d95cb8ecd1c27102823b02ba889112c3bff7dd5887217f"),
        )}
    if group == "wildlife":
        return {f"flight_{flight}.zip": dict(
            url=f"https://zenodo.org/records/18905738/files/flight_{flight}.zip",
            size=size, md5=md5, license="CC BY 4.0", doi="10.5281/zenodo.18905738",
        ) for flight, size, md5 in (
            (148, 984611715, "f9bd186ddfe9bfd69cea124094693332"),
            (149, 1146537239, "2f13a9c26c0861487cf2a8acb1eadaef"),
            (145, 1171820736, "f3b9ee9f1df6c081a5ca9f7aaa9f0277"),
            (141, 1622142318, "61d63f0a612ca9defcbefe7b33e6f8a4"),
            (144, 1760880285, "97076a4ebd5461a63b65dd4c00b105b4"),
        )}
    if group == "circuits":
        return {"inav.zip": dict(
            url="https://zenodo.org/records/16992976/files/Speedybee%20DataSet.zip",
            size=580834225, md5="fa6210078d8f615118027a5310dfc99c",
            license="CC BY 4.0", doi="10.5281/zenodo.16992976",
        )}
    if group == "canada":
        return {name+".zip": dict(
            url="ftp://asrl3.utias.utoronto.ca/M600/"+upstream,
            size=size, modified=stamp, license="Research review only",
            reference="https://www.dynsyslab.org/cloud-dataset/",
        ) for name, upstream, size, stamp in (
            ("grassland", "suffield_trial3.zip", 379296254, "20210104195811"),
            ("field", "utiasfield_trial3.zip", 320293937, "20210205223123"),
        )}
    if group == "valley":
        files = {}
        for record, name, upstream, size, md5 in (
            (22306411, "lake.nc", "uas_profiles.nc", 714027, "8bf1c71212c587b5fbf5269fdd9d3332"),
            (23234203, "pass.csv", "nafingalm_imet_20260719-20.csv", 714160,
             "e92f81dc56a786372c99a769af1916f9"),
            (23234203, "wind.zip", "wind_processed.zip", 31264, "9ba3896a824e733e2d6e864102c029e8"),
        ):
            files[name] = dict(
                url=f"https://zenodo.org/records/{record}/files/{upstream}",
                size=size, md5=md5, license="CC BY 4.0", doi=f"10.5281/zenodo.{record}",
            )
        return files
    if group == "farm":
        import requests

        response = requests.get("https://zenodo.org/api/records/13691531", timeout=35)
        response.raise_for_status()
        source = response.json()
        labels = ("wind", "horizontal", "vertical", "sweep", "grid",
                  "pasture", "meadow", "profile", "survey")
        files = {}
        entries = sorted(source["files"], key=lambda x: x["key"])
        for entry, name in zip(entries, labels, strict=True):
            key = entry["key"]
            if (not re.fullmatch(r"\d{8}_\d{6}\.csv", key)
                    or not re.fullmatch("md5:[0-9a-f]{32}", entry["checksum"])
                    or source["metadata"]["license"]["id"] != "cc-by-4.0"):
                raise ValueError("Unexpected farm record")
            files[name+".csv"] = dict(
                url=f"https://zenodo.org/api/records/13691531/files/{key}/content",
                md5=entry["checksum"][4:], size=entry["size"],
                license="CC BY 4.0", doi="10.5281/zenodo.13691531",
            )
        return files
    if group == "alpine":
        return {"soundings.zip": dict(
            url="https://zenodo.org/records/13889613/files/Groos_et_al._2024_AMT.zip",
            size=39434481, md5="850c662adcdfd516a5bb80bc15242b33",
            license="CC BY 4.0", doi="10.5281/zenodo.13889613",
        )}
    if group == "swarm":
        # All three aircraft share the same field experiment and split.
        files = {}
        for uav, clock, size, md5 in (
            (6, "12", 2988460592, "d9d88fbb378e51bdf6ac57a4ca2be08f"),
            (8, "08", 3571349832, "ef86998f372689d95a4be696b3d92b88"),
            (9, "04", 3212142336, "adb55c9c6282b7bbd609cda5361b00f6"),
        ):
            bag = f"uav{uav}_swarm_formation_2024-12-04-15-29-{clock}_0_ok1.bag"
            files[f"uav{uav}.bag"] = dict(
                url=f"https://zenodo.org/records/14701641/files/{bag}?download=1",
                size=size, md5=md5, license="CC BY 4.0", doi="10.5281/zenodo.14701641",
            )
        return files
    if group == "viral":
        return flights()
    if group == "multiview":
        return {"multiview.zip": dict(url=MIP, size=12535427936,
                                       md5="cef2ef3aeaf0c062dbe65130bc249870")}
    return {name: {"url": "https://www.eth3d.net/data/" + name}
            for scene in ETH for kind in ("jpg", "depth")
            for name in (f"{scene}_dslr_{kind}.7z",)}


def validate(path, item):
    if path.stat().st_size != item["size"]:
        raise ValueError(f"Incomplete file {path.name}")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != item.get("sha256", digest):
        raise ValueError(f"Wrong SHA256 for {path.name}")
    if "md5" in item:
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "md5").hexdigest() != item["md5"]:
                raise ValueError("Unexpected publisher object")
    if "directory" in item:
        # A range ending at the central directory contains an entire flight.
        # Only read the selected members. The publisher's full ZIP MD5 does
        # not apply to the subset, so verify directory identity and every CRC.
        with path.open("rb") as fp, zipfile.ZipFile(path) as z:
            fp.seek(-262144, 2)
            if hashlib.sha256(fp.read()).hexdigest() != item["directory"]:
                raise ValueError("Changed flight archive directory")
            members = [i for i in z.infolist() if i.filename.startswith(item["prefix"])]
            if len(members) != item["images"] or len({i.filename for i in members}) != len(members):
                raise ValueError("Incomplete flight")
            for entry in members:
                if (entry.header_offset < 0 or entry.file_size > 32*1024**2
                        or not z.read(entry).startswith(b"\xff\xd8")):
                    raise ValueError("Invalid flight image")
    elif item["url"].endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            if len(set(z.namelist())) != len(z.filelist) or z.testzip() is not None:
                raise ValueError("Ambiguous or corrupt ZIP")
    if item["url"].endswith(".7z"):
        import py7zr

        with py7zr.SevenZipFile(path) as archive:
            if not archive.getnames() or archive.testzip() is not None:
                raise ValueError("Invalid ETH3D scene")
    return digest


def field_archive(part, item):
    """Anonymous, read-only Canadian CLOUD mirror. No remote files are executed."""
    name = item["url"].rsplit("/", 1)[1]
    if not re.fullmatch(r"(suffield|utiasfield)_trial3\.zip", name):
        raise ValueError("Unexpected field archive")
    for attempt in range(5):
        try:
            with ftplib.FTP("asrl3.utias.utoronto.ca", timeout=75) as server:
                server.login()
                server.cwd("M600")
                server.voidcmd("TYPE I")
                if (server.size(name) != item["size"]
                        or server.sendcmd("MDTM "+name) != "213 "+item["modified"]):
                    raise ValueError("Field archive changed")
                offset = part.stat().st_size if part.exists() else 0
                if offset < item["size"]:
                    with part.open("ab") as stream:
                        server.retrbinary("RETR "+name, stream.write, 1024*128, rest=offset or None)
                if part.stat().st_size == item["size"]:
                    return
        except ftplib.all_errors:
            if attempt == 4:
                raise
            time.sleep(2**attempt)
    raise OSError("Incomplete CLOUD archive")


def fetch(cache, target, item, workers):
    import requests

    size = item["size"]
    part = cache / (target.name + ".part")
    marks = cache / (target.name + ".ranges")
    if shutil.disk_usage(cache).free < size + 96 * 1024**3:
        raise OSError("Keep 96 GiB available for decoding, development and builds")
    if item["url"].startswith("ftp://"):
        field_archive(part, item)
        digest = validate(part, item)
        if target.exists():
            raise FileExistsError(target)
        part.rename(target)
        return digest
    complete = set(marks.read_text().splitlines()) if part.exists() and marks.exists() else set()
    part.touch(exist_ok=True)
    chunk = (16 if target.name == "multiview.zip" else
             2 if target.suffix == ".gml" else 8) * 1024**2

    def read(start):
        stop = min(start + chunk, size)
        offset = item.get("offset", 0)
        key = f"{start+offset}-{stop-1+offset}/{size+offset}"
        if key in complete and part.stat().st_size >= stop:
            return None
        for attempt in range(6):
            try:
                headers = {"Range": "bytes="+key.split("/")[0], "Accept-Encoding": "identity"}
                if item.get("etag"):
                    headers["If-Match"] = item["etag"]
                with requests.get(item["url"], headers=headers, timeout=(20, 90),
                                  stream=True) as response:
                    full = response.status_code == 200 and start+offset == 0 and stop == size
                    partial = (response.status_code == 206
                               and response.headers.get("Content-Range") == "bytes " + key)
                    if not (full or partial) or len(response.content) != stop - start:
                        raise OSError(f"Short range for {target.name}")
                    with part.open("r+b") as f:
                        f.seek(start)
                        f.write(response.content)
                return key
            except (requests.RequestException, OSError):
                if attempt == 5:
                    raise OSError(f"Unable to fetch {target.name} at {start}") from None
                time.sleep(2**attempt)
        return None

    with ThreadPoolExecutor(workers) as pool, marks.open("a" if complete else "w") as fp:
        jobs = [pool.submit(read, start) for start in range(0, size, chunk)]
        try:
            for job in as_completed(jobs):
                key = job.result()
                if key:
                    print(key, file=fp, flush=True)
        finally:
            for job in jobs:
                job.cancel()
    digest = validate(part, item)
    if target.exists():
        raise FileExistsError(target)
    part.rename(target)
    return digest


def collect(root, group, selection, workers, resume, decode):
    import requests

    cache = root / "Caches/downloads"
    folder = root / "Models/training" / {
        "viral": "reference/viral", "multiview": "scenes", "eth": "scenes/eth",
        "swarm": "reference/swarm", "alpine": "reference/alpine", "farm": "reference/farm",
        "valley": "reference/valley",
        "canada": "reference/canada", "circuits": "reference/circuits",
        "wildlife": "reference/wildlife",
        "glacier": "reference/glacier",
        "transects": "reference/transects",
        "routes": "routes",
        "indoor": "routes/indoor",
    }[group]
    cache.mkdir(exist_ok=True, parents=True)
    folder.mkdir(exist_ok=True, parents=True)
    if group == "transects":
        if selection:
            raise ValueError("The survey is indexed as a whole")
        if __package__:
            from .imaging import mapping, survey
        else:
            from imaging import mapping, survey
        if resume:
            survey(cache/"borebreen", folder)
        if decode:
            mapping(folder/"transects.zip")
        return
    manifest = folder / "sources.json"
    known = json.loads(manifest.read_bytes()) if manifest.exists() else {}
    # A known local selection remains verifiable without internet access.
    local = selection and all(n in known and Path(n).name == n and (folder/n).is_file()
                              for n in selection)
    items = {n: known[n] for n in selection} if local and not resume else catalog(group)
    if selection and not set(selection).issubset(items):
        raise ValueError("Names must match the publisher catalog")
    for name in selection or items:
        path = folder / name
        if not path.exists() and not resume:
            continue
        item = items[name]
        if name in known:
            if any(known[name][k] != val for k, val in item.items()):
                raise ValueError("Source changed")
            item = known[name].copy()
        if "size" not in item:
            with requests.get(item["url"], headers={"Range": "bytes=0-0"},
                              stream=True, timeout=40) as info:
                info.raise_for_status()
                item.update(size=int(info.headers["Content-Range"].split("/")[-1]),
                            etag=info.headers.get("ETag"))
        digest = validate(path, item) if path.exists() else fetch(cache, path, item, workers)
        role = ("calibration" if name.startswith("calib_") else
                "instructions" if group in {"routes", "indoor"} else
                "mesh" if name == "surface.zip" else
                "elevation" if name == "elevation.tif" else
                "flight" if folder.parent.name == "reference" else "scene")
        known[name] = dict(item, use="local research", role=role)
        known[name]["sha256"] = digest
        tmp = manifest.with_suffix(".building")
        tmp.write_text(json.dumps(known, indent=2) + "\n", encoding="utf8")
        tmp.replace(manifest)
        print(name, item["size"], "verified", flush=True)
        if decode and group in {"wildlife", "glacier"}:
            if __package__:
                from .imaging import elevation, forest, mapping, mesh
            else:
                from imaging import elevation, forest, mapping, mesh
            if group == "wildlife":
                forest(path)
            elif name == "surface.zip":
                mesh(path)
            elif name == "elevation.tif":
                elevation(path)
            else:
                mapping(path)
        if (decode and group in {"farm", "alpine", "swarm", "valley", "canada", "circuits"}
                and name != "wind.zip"):
            from telemetry import prepare as outdoor
            outdoor(path)
        if decode and group == "viral" and name.endswith(".zip") and not name.startswith("calib"):
            from records import align, prepare
            prepare(path)
            if (folder.parent / "prism.npz").is_file():
                align(path.with_suffix(".npz"))
        if decode and group == "eth":
            from records import laser
            scene = name.split("_dslr_")[0]
            if all(f"{scene}_dslr_{kind}.7z" in known for kind in ("jpg", "depth")):
                laser(folder, scene)
    if decode and group in {"routes", "indoor"}:
        if not __package__:
            import sys

            sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from training.data.sequences import directions, indoor
        (directions if group == "routes" else indoor)(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="DroneDream workspace")
    parser.add_argument("group", choices=("viral", "multiview", "eth", "swarm",
                                         "alpine", "farm", "valley", "canada", "circuits",
                                         "wildlife", "routes", "indoor", "glacier", "transects"))
    parser.add_argument("files", nargs="*")
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 9))
    parser.add_argument("--resume", action="store_true", help="Also fetch missing inputs")
    parser.add_argument("--decode", action="store_true", help="Prepare sensor or RGB-depth pairs")
    args = parser.parse_args()
    collect(args.root, args.group, args.files, args.workers, args.resume, args.decode)
