"""Tests for joint-level transition mapping diagnostics."""

import unittest
import os
import tempfile

import numpy as np

from analyze_transition_mapping import analyze_transition
from manny_lafan_transform import LAFAN_TO_MANNY, matrix_to_quat_xyzw
from visualize_transition_diagnostic import render_report


BONES = list(LAFAN_TO_MANNY.values())


def x_rotation(degrees):
    radians = np.radians(degrees)
    cosine = np.cos(radians)
    sine = np.sin(radians)
    return np.array(
        [[1.0, 0.0, 0.0], [0.0, cosine, -sine], [0.0, sine, cosine]],
        dtype=np.float64,
    )


def source_document(frame_angles, joint="lowerarm_l"):
    frames = []
    for frame_index, angle in enumerate(frame_angles):
        bones = []
        for name in BONES:
            rotation = x_rotation(angle if name == joint else 0.0)
            bones.append(
                {
                    "name": name,
                    "world": {
                        "rotation_xyzw": matrix_to_quat_xyzw(rotation).tolist(),
                        "translation": [float(frame_index), 0.0, 0.0],
                    },
                }
            )
        frames.append({"frame_index": frame_index, "bones": bones})
    return {"sample_rate_hz": 30.0, "frame_count": len(frames), "frames": frames}


def transition_document(frame_angles, mapping_error=0.0, joint="lowerarm_l"):
    frames = []
    for frame_index, angle in enumerate(frame_angles):
        bones = []
        for name in BONES:
            rotation = x_rotation(angle if name == joint else 0.0)
            bones.append(
                {
                    "name": name,
                    "component_rotation_xyzw": matrix_to_quat_xyzw(rotation).tolist(),
                }
            )
        frames.append(
            {
                "frame_index": frame_index,
                "pelvis_component_translation_cm": [float(frame_index), 0.0, 0.0],
                "bones": bones,
            }
        )
    return {
        "sample_rate_hz": 30.0,
        "manny_bone_order": BONES,
        "frame_count": len(frames),
        "frames": frames,
        "validation": {
            "inverse_mapping": {
                "max_inverse_rotation_roundtrip_error_degrees": mapping_error,
                "passed": mapping_error < 0.001,
            },
            "passed": mapping_error < 0.001,
        },
    }


class TransitionMappingDiagnosticTests(unittest.TestCase):
    def test_smooth_transition_passes(self):
        report = analyze_transition(
            source_document([0.0, 0.0]),
            transition_document([0.0, 0.0, 0.0]),
            source_document([0.0, 0.0]),
        )
        self.assertEqual(
            report["summary"]["classification"], "no_large_discontinuity_detected"
        )
        self.assertEqual(report["summary"]["largest_boundary_step_degrees"], 0.0)
        self.assertEqual(report["timeline"]["step_count"], 6)

    def test_joint_boundary_jump_is_ranked_and_not_blame_mapping(self):
        report = analyze_transition(
            source_document([0.0, 0.0]),
            transition_document([30.0, 30.0, 30.0]),
            source_document([0.0, 0.0]),
        )
        self.assertEqual(
            report["summary"]["classification"], "transition_or_boundary_issue_likely"
        )
        self.assertEqual(report["summary"]["most_suspicious_joint"], "lowerarm_l")
        self.assertAlmostEqual(
            report["top_suspicious_joints"][0]["start_boundary_step_degrees"],
            30.0,
            places=6,
        )
        start = report["timeline"]["start_boundary_step_index"]
        self.assertAlmostEqual(
            report["timeline"]["joint_step_degrees"]["lowerarm_l"][start],
            30.0,
            places=6,
        )

    def test_large_mapping_roundtrip_error_takes_priority(self):
        report = analyze_transition(
            source_document([0.0, 0.0]),
            transition_document([30.0, 30.0], mapping_error=2.0),
            source_document([0.0, 0.0]),
        )
        self.assertEqual(report["summary"]["classification"], "mapping_issue_possible")

    def test_missing_mapping_validation_is_explicit(self):
        transition = transition_document([0.0, 0.0])
        transition.pop("validation")
        report = analyze_transition(
            source_document([0.0, 0.0]),
            transition,
            source_document([0.0, 0.0]),
        )
        self.assertEqual(
            report["summary"]["classification"], "mapping_validation_unavailable"
        )

    def test_invalid_input_is_rejected(self):
        before = source_document([0.0, 0.0])
        before["frames"][0]["bones"] = before["frames"][0]["bones"][:-1]
        with self.assertRaises(ValueError):
            analyze_transition(
                before,
                transition_document([0.0, 0.0]),
                source_document([0.0, 0.0]),
            )

        after = source_document([0.0, 0.0])
        after["sample_rate_hz"] = 60.0
        with self.assertRaisesRegex(ValueError, "sample rates must match"):
            analyze_transition(
                source_document([0.0, 0.0]),
                transition_document([0.0, 0.0]),
                after,
            )

    def test_visualization_png_is_created(self):
        report = analyze_transition(
            source_document([0.0, 0.0]),
            transition_document([30.0, 20.0, 0.0]),
            source_document([0.0, 0.0]),
        )
        with tempfile.TemporaryDirectory() as directory:
            output = render_report(report, os.path.join(directory, "diagnostic.png"))
            self.assertTrue(os.path.exists(output))
            self.assertGreater(os.path.getsize(output), 1000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
