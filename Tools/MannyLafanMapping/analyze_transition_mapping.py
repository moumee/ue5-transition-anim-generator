"""Diagnose joint discontinuities around a generated Manny transition.

The tool compares the end of a source animation, the Manny pose frames
produced by ``convert_lafan_output_to_manny.py``, and the beginning of a
target animation.  It does not score which candidate looks best.  Instead it
reports which joint jumps, at which boundary, and whether the mapping's own
round-trip validation is large enough to suspect the mapping layer.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, Iterable, Tuple

import numpy as np

from manny_lafan_transform import (
    LAFAN_TO_MANNY,
    matrix_to_quat_xyzw,
    quat_to_matrix,
)


DEFAULT_BONE_ORDER = list(LAFAN_TO_MANNY.values())


def load_json(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)


def _as_rotation(value: Iterable[float], field_name: str) -> np.ndarray:
    values = np.asarray(value, dtype=np.float64)
    if values.shape != (4,) or not np.isfinite(values).all():
        raise ValueError(f"{field_name} must be a finite XYZW quaternion")
    return quat_to_matrix(dict(zip(("x", "y", "z", "w"), values)))


def _rotation_vector_degrees(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Return the shortest component-space rotation from ``a`` to ``b``."""
    quaternion = np.asarray(matrix_to_quat_xyzw(a.T @ b), dtype=np.float64)
    if quaternion[3] < 0.0:
        quaternion = -quaternion
    vector_length = float(np.linalg.norm(quaternion[:3]))
    if vector_length < 1e-12:
        return np.zeros(3, dtype=np.float64)
    angle = 2.0 * np.arctan2(vector_length, np.clip(quaternion[3], -1.0, 1.0))
    return quaternion[:3] / vector_length * np.degrees(angle)


def _extract_frames(document: dict, label: str) -> Tuple[np.ndarray, np.ndarray, list[str], float]:
    frames = document.get("frames")
    if not isinstance(frames, list) or not frames:
        raise ValueError(f"{label} JSON must contain a non-empty frames list")

    bone_order = document.get("manny_bone_order", DEFAULT_BONE_ORDER)
    if not isinstance(bone_order, list) or not bone_order:
        raise ValueError(f"{label} has an invalid manny_bone_order")
    if len(set(bone_order)) != len(bone_order):
        raise ValueError(f"{label} contains duplicate bone names")

    rotations = []
    positions = []
    for frame_index, frame in enumerate(frames):
        payloads = frame.get("bones")
        if not isinstance(payloads, list):
            raise ValueError(f"{label} frame {frame_index} has no bones list")
        by_name = {bone.get("name"): bone for bone in payloads}
        missing = [name for name in bone_order if name not in by_name]
        if missing:
            raise ValueError(
                f"{label} frame {frame_index} is missing mapped bones: "
                + ", ".join(missing)
            )

        frame_rotations = []
        for name in bone_order:
            bone = by_name[name]
            if "component_rotation_xyzw" in bone:
                quaternion = bone["component_rotation_xyzw"]
            elif isinstance(bone.get("world"), dict) and "rotation_xyzw" in bone["world"]:
                quaternion = bone["world"]["rotation_xyzw"]
            else:
                raise ValueError(
                    f"{label} frame {frame_index} bone {name} has no component/world rotation"
                )
            frame_rotations.append(
                _as_rotation(quaternion, f"{label} frame {frame_index} bone {name}")
            )
        rotations.append(frame_rotations)

        if "pelvis_component_translation_cm" in frame:
            position = frame["pelvis_component_translation_cm"]
        else:
            pelvis = by_name.get("pelvis", {})
            position = pelvis.get("world", {}).get("translation")
        if position is None:
            positions.append([np.nan, np.nan, np.nan])
        else:
            position = np.asarray(position, dtype=np.float64)
            if position.shape != (3,) or not np.isfinite(position).all():
                raise ValueError(f"{label} frame {frame_index} has an invalid pelvis position")
            positions.append(position)

    sample_rate = float(document.get("sample_rate_hz", 30.0))
    if not np.isfinite(sample_rate) or sample_rate <= 0.0:
        raise ValueError(f"{label} sample_rate_hz must be positive")
    return (
        np.asarray(rotations, dtype=np.float64),
        np.asarray(positions, dtype=np.float64),
        bone_order,
        sample_rate,
    )


def _step_vectors(rotations: np.ndarray) -> np.ndarray:
    if len(rotations) < 2:
        return np.empty((0, rotations.shape[1], 3), dtype=np.float64)
    return np.asarray(
        [
            [_rotation_vector_degrees(a, b) for a, b in zip(rotations[index], rotations[index + 1])]
            for index in range(len(rotations) - 1)
        ],
        dtype=np.float64,
    )


def _mapping_roundtrip_error(document: dict) -> Tuple[float | None, dict]:
    validation = document.get("validation", {})
    inverse = validation.get("inverse_mapping", {}) if isinstance(validation, dict) else {}
    expansion = (
        validation.get("full_skeleton_expansion", {}) if isinstance(validation, dict) else {}
    )
    candidates: Dict[str, float] = {}
    for name, value in (
        (
            "inverse_rotation_roundtrip_degrees",
            inverse.get("max_inverse_rotation_roundtrip_error_degrees"),
        ),
        (
            "mapped_component_rotation_degrees",
            expansion.get("max_mapped_component_rotation_error_degrees"),
        ),
    ):
        if value is not None:
            number = float(value)
            if np.isfinite(number):
                candidates[name] = number
    return (max(candidates.values()) if candidates else None), candidates


def _root_metrics(before: np.ndarray, transition: np.ndarray, after: np.ndarray) -> dict:
    if not (
        np.isfinite(before).all()
        and np.isfinite(transition).all()
        and np.isfinite(after).all()
    ):
        return {"available": False}

    start_step = transition[0] - before[-1]
    end_step = after[0] - transition[-1]
    before_step = before[-1] - before[-2]
    after_step = after[1] - after[0]
    return {
        "available": True,
        "start_boundary_step_cm": float(np.linalg.norm(start_step)),
        "end_boundary_step_cm": float(np.linalg.norm(end_step)),
        "start_velocity_jump_cm_per_frame": float(np.linalg.norm(start_step - before_step)),
        "end_velocity_jump_cm_per_frame": float(np.linalg.norm(after_step - end_step)),
    }


def analyze_transition(
    before_document: dict,
    transition_document: dict,
    after_document: dict,
    *,
    mapping_error_threshold_degrees: float = 0.1,
    boundary_step_threshold_degrees: float = 15.0,
    velocity_jump_threshold_degrees: float = 10.0,
    top_k: int = 5,
) -> dict:
    """Analyze mapping consistency and joint motion at both transition boundaries."""
    if top_k < 1:
        raise ValueError("top_k must be at least 1")
    if min(
        mapping_error_threshold_degrees,
        boundary_step_threshold_degrees,
        velocity_jump_threshold_degrees,
    ) < 0.0:
        raise ValueError("thresholds must be non-negative")

    before, before_positions, before_order, before_rate = _extract_frames(
        before_document, "before"
    )
    transition, transition_positions, transition_order, transition_rate = _extract_frames(
        transition_document, "transition"
    )
    after, after_positions, after_order, after_rate = _extract_frames(after_document, "after")

    if len(before) < 2 or len(after) < 2:
        raise ValueError("before and after animations need at least two frames")
    if transition_order != before_order or transition_order != after_order:
        raise ValueError("before, transition, and after bone orders must match")
    if not (
        np.isclose(before_rate, transition_rate)
        and np.isclose(transition_rate, after_rate)
    ):
        raise ValueError("before, transition, and after sample rates must match")

    before_steps = _step_vectors(before)
    transition_steps = _step_vectors(transition)
    after_steps = _step_vectors(after)
    start_boundary_vectors = np.asarray(
        [
            _rotation_vector_degrees(before[-1, joint], transition[0, joint])
            for joint in range(len(transition_order))
        ],
        dtype=np.float64,
    )
    end_boundary_vectors = np.asarray(
        [
            _rotation_vector_degrees(transition[-1, joint], after[0, joint])
            for joint in range(len(transition_order))
        ],
        dtype=np.float64,
    )
    combined_steps = np.concatenate(
        (
            before_steps,
            start_boundary_vectors[np.newaxis, :, :],
            transition_steps,
            end_boundary_vectors[np.newaxis, :, :],
            after_steps,
        ),
        axis=0,
    )
    combined_step_angles = np.linalg.norm(combined_steps, axis=2)
    start_boundary_index = len(before_steps)
    end_boundary_index = start_boundary_index + 1 + len(transition_steps)
    joint_rows = []
    for joint, name in enumerate(transition_order):
        start_boundary = start_boundary_vectors[joint]
        end_boundary = end_boundary_vectors[joint]
        start_velocity_jump = start_boundary - before_steps[-1, joint]
        end_velocity_jump = after_steps[0, joint] - end_boundary

        if len(transition_steps):
            internal_angles = np.linalg.norm(transition_steps[:, joint], axis=1)
            maximum_index = int(np.argmax(internal_angles))
            maximum_internal = float(internal_angles[maximum_index])
        else:
            maximum_index = None
            maximum_internal = 0.0

        row = {
            "joint": name,
            "start_boundary_step_degrees": float(np.linalg.norm(start_boundary)),
            "end_boundary_step_degrees": float(np.linalg.norm(end_boundary)),
            "start_velocity_jump_degrees_per_frame": float(
                np.linalg.norm(start_velocity_jump)
            ),
            "end_velocity_jump_degrees_per_frame": float(np.linalg.norm(end_velocity_jump)),
            "max_internal_step_degrees": maximum_internal,
            "max_internal_step_frame_pair": (
                [maximum_index, maximum_index + 1] if maximum_index is not None else None
            ),
        }
        row["diagnostic_score"] = max(
            row["start_boundary_step_degrees"],
            row["end_boundary_step_degrees"],
            row["start_velocity_jump_degrees_per_frame"],
            row["end_velocity_jump_degrees_per_frame"],
            row["max_internal_step_degrees"],
        )
        joint_rows.append(row)

    ranked = sorted(joint_rows, key=lambda row: row["diagnostic_score"], reverse=True)
    mapping_error, mapping_details = _mapping_roundtrip_error(transition_document)
    largest_boundary_step = max(
        max(row["start_boundary_step_degrees"], row["end_boundary_step_degrees"])
        for row in joint_rows
    )
    largest_velocity_jump = max(
        max(
            row["start_velocity_jump_degrees_per_frame"],
            row["end_velocity_jump_degrees_per_frame"],
        )
        for row in joint_rows
    )

    if mapping_error is None:
        classification = "mapping_validation_unavailable"
        explanation = (
            "The transition has no inverse-mapping round-trip metric, so the diagnostic "
            "cannot separate mapping error from generated motion with confidence."
        )
    elif mapping_error > mapping_error_threshold_degrees:
        classification = "mapping_issue_possible"
        explanation = (
            "The mapping round-trip error exceeds the configured threshold. "
            "Inspect coordinate/rest-pose correction before blaming the generated motion."
        )
    elif (
        largest_boundary_step > boundary_step_threshold_degrees
        or largest_velocity_jump > velocity_jump_threshold_degrees
    ):
        classification = "transition_or_boundary_issue_likely"
        explanation = (
            "Mapping is numerically consistent, but a joint discontinuity exceeds the "
            "boundary threshold. Inspect the generated motion or selected connection frames."
        )
    else:
        classification = "no_large_discontinuity_detected"
        explanation = "No mapping or boundary discontinuity exceeded the configured thresholds."

    return {
        "schema_version": 1,
        "description": "Joint-level mapping diagnostic for a generated Manny transition.",
        "bone_order": transition_order,
        "frame_counts": {
            "before": len(before),
            "transition": len(transition),
            "after": len(after),
        },
        "sample_rate_hz": {
            "before": before_rate,
            "transition": transition_rate,
            "after": after_rate,
        },
        "thresholds": {
            "mapping_error_degrees": mapping_error_threshold_degrees,
            "boundary_step_degrees": boundary_step_threshold_degrees,
            "velocity_jump_degrees_per_frame": velocity_jump_threshold_degrees,
        },
        "mapping_validation": {
            "available": mapping_error is not None,
            "max_roundtrip_error_degrees": mapping_error,
            "source_metrics": mapping_details,
        },
        "summary": {
            "classification": classification,
            "explanation": explanation,
            "largest_boundary_step_degrees": largest_boundary_step,
            "largest_velocity_jump_degrees_per_frame": largest_velocity_jump,
            "most_suspicious_joint": ranked[0]["joint"],
        },
        "root_motion": _root_metrics(before_positions, transition_positions, after_positions),
        "timeline": {
            "value": "joint_rotation_step_degrees",
            "step_count": int(len(combined_steps)),
            "start_boundary_step_index": int(start_boundary_index),
            "end_boundary_step_index": int(end_boundary_index),
            "segments": {
                "before": [0, int(start_boundary_index)],
                "transition": [int(start_boundary_index), int(end_boundary_index + 1)],
                "after": [int(end_boundary_index + 1), int(len(combined_steps))],
            },
            "joint_step_degrees": {
                name: combined_step_angles[:, joint].tolist()
                for joint, name in enumerate(transition_order)
            },
        },
        "top_suspicious_joints": ranked[: min(top_k, len(ranked))],
        "joints": joint_rows,
        "limitations": [
            "Thresholds are diagnostics, not perceptual quality scores.",
            "A small mapping round-trip error does not prove that model motion is visually natural.",
            "The report identifies likely causes; visual review in Unreal remains necessary.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Report which Manny joints jump around a generated transition and whether "
            "the mapping round-trip error is large enough to suspect the mapping layer."
        )
    )
    parser.add_argument("before", help="source animation JSON ending before the transition")
    parser.add_argument("transition", help="Manny pose JSON from convert_lafan_output_to_manny.py")
    parser.add_argument("after", help="target animation JSON starting after the transition")
    parser.add_argument("-o", "--output", default="transition_mapping_diagnostic.json")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--mapping-error-threshold", type=float, default=0.1)
    parser.add_argument("--boundary-step-threshold", type=float, default=15.0)
    parser.add_argument("--velocity-jump-threshold", type=float, default=10.0)
    args = parser.parse_args()

    report = analyze_transition(
        load_json(args.before),
        load_json(args.transition),
        load_json(args.after),
        mapping_error_threshold_degrees=args.mapping_error_threshold,
        boundary_step_threshold_degrees=args.boundary_step_threshold,
        velocity_jump_threshold_degrees=args.velocity_jump_threshold,
        top_k=args.top_k,
    )
    output_path = Path(args.output)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "output": str(output_path.resolve()),
                "classification": report["summary"]["classification"],
                "most_suspicious_joint": report["summary"]["most_suspicious_joint"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
