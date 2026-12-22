"""Build and test the native simulator sensor plugin in an explicit staging root."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from dronedream_agent_core.plugins.files import hash_plugin_file
from dronedream_agent_core.sensors.runtime import (
    MAGNETIC_SENSOR_CONTRACT,
    MAGNETIC_SENSOR_CONTRACT_SHA256,
    MAX_BRIDGE_SOURCE_BYTES,
    magnetic_wire_contract,
    verify_magnetic_bridge,
)


def pinned_bridge(pins: Path, px4_root: Path) -> dict:
    commits = [
        line.removeprefix("PX4_GIT_COMMIT=")
        for line in pins.read_text(encoding="utf-8").splitlines()
        if line.startswith("PX4_GIT_COMMIT=")
    ]
    if len(commits) != 1:
        raise ValueError("Expected one pinned PX4 commit")
    source = px4_root / "src/modules/simulation/gz_bridge/GZBridge.cpp"
    digest = hash_plugin_file(source, limit=MAX_BRIDGE_SOURCE_BYTES)
    return magnetic_wire_contract(commits[0], digest)


# 功能：
#   从当前原生源码和指定 PX4 磁场表构建运行库，测试通过且输入未变化才写构建回执。
# 输入：
#   无：命令行指定输出目录和 PX4 源码目录。
# 输出：
#   None：产物和回执写入指定目录，构建或校验失败抛出错误。
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--px4-root", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    source = root / "native/gazebo_sensors"
    output = args.output.resolve()
    receipt = output / "native-sensor-runtime.json"
    if receipt.exists():
        raise FileExistsError("use a new build root; frozen receipts cannot be overwritten")
    # 功能：
    #   逐文件计算原生源码摘要，用于检查编译前后源码是否发生变化。
    # 输入：
    #   无：读取外层固定的 source 目录。
    # 输出：
    #   hashes：文件名到内容摘要的映射。
    def source_hashes():
        hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                  for path in sorted(source.iterdir()) if path.is_file()}
        return hashes

    original_sources = source_hashes()
    pins = root.parent / "runtime/installer/pins.env"
    bridge = pinned_bridge(pins, args.px4_root)
    verify_magnetic_bridge(args.px4_root, bridge)
    table = args.px4_root / "src/lib/world_magnetic_model/geo_magnetic_tables.hpp"
    original_table = hashlib.sha256(table.read_bytes()).hexdigest()
    subprocess.run(["cmake", "-S", str(source), "-B", str(output),
                    "-DCMAKE_BUILD_TYPE=Release", f"-DDRONEDREAM_PX4_ROOT={args.px4_root}"],
                   check=True)
    subprocess.run(["cmake", "--build", str(output), "-j", "2"], check=True)
    subprocess.run(["ctest", "--test-dir", str(output), "--output-on-failure"], check=True)
    library = output / "libdronedream-magnetometer.so"
    verify_magnetic_bridge(args.px4_root, bridge)
    if (pinned_bridge(pins, args.px4_root) != bridge or source_hashes() != original_sources
            or hashlib.sha256(table.read_bytes()).hexdigest() != original_table
            or hashlib.sha256((output / table.name).read_bytes()).hexdigest() != original_table):
        raise RuntimeError("native sensor build inputs changed; rebuild in a new directory")
    result = {"wire_contract": MAGNETIC_SENSOR_CONTRACT["wire"], "px4_bridge": bridge,
              "native_tests_passed": True,
              "sensor_contract_sha256": MAGNETIC_SENSOR_CONTRACT_SHA256,
              "px4_magnetic_table_sha256": original_table,
              "field_probe_sha256": hashlib.sha256(
                  (output / "magnetic-field-probe").read_bytes()).hexdigest(),
              "library_sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
              "sources": original_sources}
    receipt.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
