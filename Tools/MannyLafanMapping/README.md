# Manny ↔ LAFAN1 매핑

UE5 Manny 애니메이션과 LAFAN1 기반 Motion In-betweening 모델의 프레임당 135차원 상태를 양방향으로 변환하는 도구입니다.

## 현재 구현 범위

- Manny에서 사용하는 22개 관절과 LAFAN1 관절 순서 대응
- UE 좌표계와 LAFAN1 좌표계 변환
- 관절 회전을 6D 회전 표현으로 변환
- `22 × 6D 회전 + Hips 위치 3개`로 135차원 상태 생성
- Context Transformer의 원점·진행 방향 정렬 및 정규화 전처리
- 변환 왕복 및 입력값 자동 검증
- LAFAN1 모델 출력의 6D 회전을 Manny 컴포넌트 공간 회전으로 역변환
- Manny 스켈레톤 정보가 있으면 22개 모델 관절을 89개 뼈 로컬 포즈로 확장
- 매핑 왕복 오차와 전환 경계의 관절 회전·속도 변화를 함께 진단
- 문제 가능성이 큰 관절의 JSON 보고서와 PNG 시각화 생성

`Manny → LAFAN1 모델 입력`과 `LAFAN1 모델 출력 → Manny 포즈 JSON`이 구현되어 있습니다. 생성한 포즈 JSON을 실제 UE `AnimSequence`로 저장하는 단계는 플러그인 측에서 담당합니다.

모델이 다루지 않는 Manny의 트위스트·IK·손가락 뼈는 스켈레톤을 함께 전달했을 때 기준 자세의 로컬 변환을 유지합니다. 모델의 22개 관절은 목표 컴포넌트 회전에 맞도록 실제 Manny 계층에서 로컬 회전을 다시 계산합니다.

`rest_pose_corrections_22_prototype.json`은 현재 검증에 사용한 보정값입니다. 입력 파이프라인과 수치 왕복 검사는 통과했지만, 한 기준 자세에서 산출한 값이므로 최종 애니메이션 품질을 확정하기 전에는 시각 검증이 필요합니다.

테스트용 `manny_mm_idle_frames_0_9.json`의 에셋 경로는 최초 추출 프로젝트의 기록입니다. 테스트에서는 저장된 관절값만 사용합니다. 새 데이터를 추출할 때는 `Unreal/` 스크립트에 설정된 현재 저장소의 `/Game/ControlRig/...` 경로가 사용됩니다.

## 구성

- `manny_lafan_transform.py`: 관절 대응, 좌표계, 회전행렬 및 6D 회전 변환
- `convert_manny_sequence_135.py`: UE에서 추출한 임의의 Manny 시퀀스를 raw 135차원 상태로 변환
- `official_context_preprocess.py`: 모델 입력의 방향 정렬, 정규화와 역변환
- `convert_lafan_output_to_manny.py`: 135차원 모델 출력을 Manny 포즈 JSON으로 역매핑
- `rest_pose_corrections_22_prototype.json`: 22관절 기준 자세 보정값
- `manny_mm_idle_frames_0_9.json`: 자동 테스트용 최소 Manny 샘플
- `test_mapping_v2.py`: 매핑 회귀 테스트
- `test_context_preprocess.py`: 전처리 왕복 테스트
- `test_inverse_mapping.py`: 역매핑·89개 뼈 확장 회귀 테스트
- `analyze_transition_mapping.py`: 전환 전·생성 구간·전환 후 포즈의 관절별 불연속 진단
- `visualize_transition_diagnostic.py`: 진단 JSON을 관절별 그래프와 순위 PNG로 시각화
- `test_transition_mapping.py`: 전환 진단 및 시각화 회귀 테스트
- `Unreal/`: UE Editor Python 환경에서 실행하는 Manny 추출 스크립트

UE 추출 스크립트의 기본 에셋 경로는 이 저장소의 `Content/ControlRig` 구조에 맞춰져 있습니다. 프로젝트에서 에셋 위치를 옮긴 경우 스크립트 상단의 경로 상수를 변경해야 합니다.

## 테스트

```bash
python -m pip install -r requirements.txt
python -m unittest test_mapping_v2.py test_context_preprocess.py test_inverse_mapping.py test_transition_mapping.py
```

UE에서 Walk를 추출한 뒤 변환하는 예시는 다음과 같습니다.

```bash
python convert_manny_sequence_135.py Unreal/manny_walk_fwd_sequence.json -o manny_walk_fwd_135_raw.json
```

## LAFAN1 출력 → Manny 역매핑

원시 135차원 모델 출력을 22개 Manny 컴포넌트 포즈로 변환합니다.

```bash
python convert_lafan_output_to_manny.py model_output.json -o lafan_output_manny_pose.json
```

UE에서 `Unreal/extract_manny_skeleton.py`를 실행해 만든 스켈레톤 JSON을 함께 주면 플러그인에서 바로 소비할 수 있는 89개 뼈 로컬 포즈도 출력됩니다.

```bash
python convert_lafan_output_to_manny.py model_output.json \
  --skeleton Unreal/manny_skeleton_ue58.json \
  -o lafan_output_manny_pose.json
```

모델 출력 JSON은 `predictions_tx135`, `vectors_tx135`, `output_tx135` 중 하나를 포함해야 합니다. 정규화된 출력이면 `normalization_applied: true`를 명시하고 학습에 사용한 통계 파일을 `--stats`로 전달해야 합니다. 방향 정렬을 되돌리려면 입력 생성 시 보존한 `heading_position_offset_xz`와 `heading_rotation_offset`도 같은 JSON에 포함합니다. 원래 월드 위치까지 복원하려면 `root_position_offset_lafan`을 포함합니다.

출력의 `frames`에는 22개 관절의 `component_rotation_xyzw`와 pelvis 위치가 들어 있습니다. `--skeleton`을 사용하면 `full_local_pose_frames`에 모든 Manny 뼈의 로컬 이동·회전·스케일이 추가됩니다.

## 전환 매핑 진단

이 도구는 이전 동작의 마지막 구간, 역매핑된 생성 전환, 다음 동작의 시작 구간을 비교합니다. 매핑 왕복 오차가 기준을 넘는지 확인하고, 각 관절의 경계 회전 변화와 프레임 간 회전 속도 변화를 계산해 우선 확인할 관절을 정리합니다.

```bash
python analyze_transition_mapping.py before.json transition_manny_pose.json after.json \
  -o transition_mapping_diagnostic.json

python visualize_transition_diagnostic.py transition_mapping_diagnostic.json \
  -o transition_mapping_diagnostic.png
```

`before.json`과 `after.json`에는 최소 2프레임 이상의 Manny 포즈가 필요합니다. `transition_manny_pose.json`은 `convert_lafan_output_to_manny.py`가 만든 `frames`와 `validation` 정보를 사용합니다. 세 입력은 동일한 22개 Manny 관절 순서와 샘플레이트를 가져야 합니다.

기본 판정 기준은 다음과 같습니다.

- 매핑 왕복 오차: `0.1°`
- 전환 경계 회전 변화: `15°`
- 프레임 간 회전 속도 변화: `10°/frame`

이 값은 문제 원인을 확정하는 품질 점수가 아니라, 매핑 문제와 생성 전환·연결 프레임 문제 중 무엇을 먼저 확인할지 정하는 진단 기준입니다. 최종 자연스러움은 Unreal 재생으로 확인해야 합니다.

모델 체크포인트, LAFAN1 전체 데이터셋, 생성 결과 JSON 및 보고서 파일은 포함하지 않습니다.


