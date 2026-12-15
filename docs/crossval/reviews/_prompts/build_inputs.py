"""Build numbered review inputs and print each area's attachments for scripts/xreview.sh.

python docs/crossval/reviews/_prompts/build_inputs.py            # build _inputs/ and ref/, print sizes
python docs/crossval/reviews/_prompts/build_inputs.py --list C1  # attachments of one area
"""

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
REV = REPO / "docs/crossval/reviews"
INPUTS = REV / "_inputs"
REF = REV / "_prompts/ref"
COMMON = REV / "_prompts/_common_rules.md"
LIMIT = 120_000

# name: (source, [(first, last), ...] or None for the whole file)
REFS = {
    "resfit_residual_td3_config.txt": ("third_party/residual-offpolicy-rl/resfit/rl_finetuning/config/residual_td3.py", None),
    "resfit_q_agent.txt": ("third_party/residual-offpolicy-rl/resfit/rl_finetuning/off_policy/rl/q_agent.py", None),
    "resfit_residual_env_wrapper.txt": (
        "third_party/residual-offpolicy-rl/resfit/rl_finetuning/wrappers/residual_env_wrapper.py", None),
    "openpi_rby1_config.txt": ("rby1-openpi/src/openpi/training/config.py", [(225, 281), (603, 617), (650, 720)]),
    "openpi_rby1_policy.txt": ("rby1-openpi/src/openpi/policies/rby1_policy.py", None),
    "openpi_connector_dataset.txt": ("rby1-openpi/src/openpi/training/connector_dataset.py", None),
    "openpi_zmq_policy_server.txt": ("rby1-openpi/src/openpi/serving/zmq_policy_server.py", None),
    "lerobot_rby1_plugin.txt": ("rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/rby1.py",
                                [(261, 445), (556, 720), (795, 830)]),
    "lerobot_rby1_command_builders.txt": ("rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/command_builders.py",
                                          [(30, 45), (225, 260)]),
    "rby1_sdk_stop_and_hold.txt": ("rby1-sdk/include/rby1-sdk/robot.h", [(300, 335)]),
}
PAPER = "resfit_paper_excerpt.txt"  # pdftotext of docs/ref/resfit_paper.pdf, built separately

R = "rby1_resfit/"
AREAS = {
    "A": [R + f for f in ("executor/pi05_client.py", "executor/episode_runner.py", "executor/session.py",
                          "data/stage_recorder.py", "robot/recording_rby1.py", "robot/hold_rby1.py",
                          "tools/mock_pi05_server.py", "data/precompute_base_actions.py", "configs/robot.yaml")]
         + ["ref:openpi_rby1_config.txt", "ref:openpi_rby1_policy.txt", "ref:openpi_zmq_policy_server.txt",
            "ref:lerobot_rby1_command_builders.txt"],
    "B": [R + f for f in ("rl/learner.py", "executor/kinematics.py", "executor/episode_runner.py", "safety/checks.py",
                          "configs/rl.yaml", "configs/safety.yaml")]
         + ["ref:resfit_residual_env_wrapper.txt", "ref:" + PAPER],
    "C1": [R + f for f in ("rl/learner.py", "configs/rl.yaml")]
          + ["ref:resfit_q_agent.txt", "ref:resfit_residual_td3_config.txt", "ref:" + PAPER],
    "C2": [R + f for f in ("rl/replay.py", "rl/train.py", "rl/learner_service.py", "rl/retention.py",
                           "executor/exchange.py", "rl/learner.py", "configs/rl.yaml")] + ["ref:" + PAPER],
    "D": [R + f for f in ("data/precompute_base_actions.py", "rl/replay.py", "rl/train.py", "data/qa_episodes.py",
                          "executor/pi05_client.py", "executor/stage_detector.py", "executor/episode_runner.py",
                          "executor/session.py")],
    "E": [R + f for f in ("executor/stage_detector.py", "executor/episode_runner.py", "executor/session.py",
                          "safety/config.py", "configs/safety.yaml", "data/precompute_base_actions.py",
                          "executor/rby1_env.py", "executor/kinematics.py")],
    "F1": [R + f for f in ("safety/checks.py", "safety/config.py", "safety/watchdog.py", "executor/rby1_env.py",
                           "robot/hold_rby1.py", "executor/episode_runner.py", "configs/safety.yaml",
                           "configs/robot.yaml")]
          + ["ref:lerobot_rby1_plugin.txt", "ref:lerobot_rby1_command_builders.txt", "ref:rby1_sdk_stop_and_hold.txt"],
    "F2": [R + f for f in ("executor/robot_run.py", "safety/config.py", "tools/deploy_stamp.py",
                           "configs/safety.yaml")],
    "G": [R + f for f in ("executor/episode_runner.py", "executor/rby1_env.py", "executor/pi05_client.py",
                          "executor/exchange.py", "rl/learner_service.py", "tools/episode_logger.py",
                          "robot/hold_rby1.py", "robot/reader.py", "safety/watchdog.py", "executor/session.py")]
         + ["ref:openpi_zmq_policy_server.txt"],
    "H": [R + f for f in ("data/record_with_stages.py", "data/stage_recorder.py", "data/key_listener.py",
                          "data/recording_keys.py", "data/qa_episodes.py", "data/validate_samples.py",
                          "data/edit_stage_meta.py", "configs/robot.yaml")]
         + ["third_party/lerobot_conversion/convert_v3_to_v2.py", "ref:openpi_connector_dataset.txt",
            "ref:openpi_rby1_config.txt"],
    "I": [R + f for f in ("tools/ab_assign.py", "executor/evaluation.py", "tools/sample_starts.py",
                          "tools/episode_logger.py", "executor/robot_run.py")],
    "J": [R + f for f in ("executor/robot_run.py", "rl/retention.py", "tools/deploy_stamp.py", "README.md")]
         + ["docs/09_operations_runbook.md", "verify.sh", "rby1_resfit/verify.sh"],
}


for _items in AREAS.values():
    _items.insert(0, "raw:docs/crossval/CODEMAP.md")


def numbered(source: str, ranges=None) -> str:
    lines = (REPO / source).read_text().splitlines()
    spans = ranges or [(1, len(lines))]
    label = ", ".join(f"{a}-{b}" for a, b in spans)
    out = [f"# 원본: {source} 줄 {label} (각 줄 앞 'NNNN| '는 원래 줄 번호)"]
    for a, b in spans:
        if out[-1] != out[0]:
            out.append("....| (생략)")
        out += [f"{i:4d}| {lines[i - 1]}" for i in range(a, min(b, len(lines)) + 1)]
    return "\n".join(out) + "\n"


def path_of(item: str) -> Path:
    if item.startswith("raw:"):
        return REPO / item[4:]
    return REF / item[4:] if item.startswith("ref:") else INPUTS / item


def build() -> None:
    REF.mkdir(parents=True, exist_ok=True)
    for name, (source, ranges) in REFS.items():
        (REF / name).write_text(numbered(source, ranges))
    for items in AREAS.values():
        for item in items:
            if not item.startswith(("ref:", "raw:")):
                target = INPUTS / item
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(numbered(item))


def size(area: str, instruction: Path) -> int:
    total = COMMON.stat().st_size + (instruction.stat().st_size if instruction.exists() else 3000)
    return total + sum(path_of(i).stat().st_size + 2 * len(str(path_of(i))) + 30 for i in AREAS[area])


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--list")
    args = p.parse_args()
    if args.list:
        print(" ".join(str(path_of(i).relative_to(REPO)) for i in AREAS[args.list]))
        return
    build()
    bad = False
    for area in AREAS:
        n = size(area, REV / f"_prompts/area_{area}.md")
        bad |= n > LIMIT
        print(f"{area:3s} {n:7d} {'OVER' if n > LIMIT else ''}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
