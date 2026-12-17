# 02 레포 탐색 결과 (Repo Survey)

> 목적: 공식 레포·SDK·ResFiT 코드에서 확인한 사실을 근거(`경로:줄`)와 함께 한곳에 모은다.
> 설계 문서(03~10)는 이 문서의 사실만 인용한다. 공식 레포를 바꾸면 맨 아래 "공식 레포 변경 기록"에 남긴다.

- 상태: 초기 조사 기록. 2026-12-14 통합 후의 수집·변환·학습 절차는 `docs/05`, `docs/06`을 따른다. 초기 행 번호와 동작은 변경 전 기준일 수 있다.
- 마지막 수정: 2026-12-14
- 라벨: [확인됨] 코드·바이너리에서 직접 확인 / [추정] 코드에서 추론 / [미확인] 찾지 못함
- 경로는 `~/rb` 기준. 약어: `OP`=`rby1-openpi`, `LR`=`rby1-lerobot`, `LRR`=`LR/lerobot-robot-rby1/lerobot_robot_rby1`, `LRA`=`LR/lerobot-async-rby1/lerobot_async_inference`, `SDK`=`rby1-sdk`, `RF`=`third_party/residual-offpolicy-rl/resfit/rl_finetuning`

## 0. 결론 요약

1. π0.5 행동은 **16D 절대 관절값**(오른팔 7, 왼팔 7, 오른 그리퍼, 왼 그리퍼)이고, 한 chunk는 **40스텝**(30 fps 기준 1.33 s)이다. 토르소와 헤드는 정책 입출력에 없다.
2. 서버(`OP` ZMQ REP)는 언노멀라이즈와 delta→absolute를 끝낸 `(40,16)` 절대값을 반환한다. 클라이언트(`LRA/robot_client.py`)는 **553행에서 한 스텝씩 꺼내 563행에서 `robot.send_action`** 한다. 이 사이가 residual hook 자리다.
3. async 클라이언트는 겹치는 chunk를 가중평균(0.3/0.7)하고 5스텝 guard를 두며, 동작이 추론 지연에 따라 달라진다. 이 소비 스케줄은 오프라인에서 재현할 수 없어서, 시연 a_base 사전계산과 충돌한다. → RL 구간은 동기 실행기로 바꾸자고 제안한다(§8).
4. SDK에는 FK와 Jacobian(`compute_body_jacobian` 등)이 있다. Model M v1.2 URDF로 FK, Jacobian, 변환을 한 번 계산하는 데 **약 4 µs**가 걸렸다(CPU 기준). 따라서 EE Δx → J⁺ 방식의 residual을 쓸 수 있다.
5. **Model M v1.2 URDF에는 F/T 센서 링크가 없다**(v1.0에는 있음). 상태 구조체에 `ft_sensor_right/left` 필드는 있으므로, 하드웨어에 실제로 달려 있는지 확인해야 한다.
6. ResFiT 공식 코드는 **시뮬레이션 전용 단일 프로세스**다. actor/learner 분리와 실로봇 코드는 없으므로 직접 구현해야 한다. `action_scale`은 정규화된 [-1,1] 행동 공간에서의 값이다.
7. CPU에서 모의 검증을 진행했다. π0.5 학습과 서빙에는 별도의 GPU 환경을 사용한다.

## 1. 초기 검증 환경 (2026-12-14)

| 항목 | 값 | 근거 |
|---|---|---|
| 아키텍처 | x86_64, CPU | [확인됨] |
| SDK 환경 | `rby1_sdk 0.10.0`, `torch 2.14.0+cpu`, `grpcio` | [확인됨] |
| SDK FK+Jacobian 속도 | `load_robot_from_urdf(SDK/models/rby1m/urdf/model_v1.2.urdf)`에서 FK, body J, 변환 1회 ≈ 4 µs, J shape (6,26) | [확인됨] 직접 측정 |

## 2. rby1-openpi

### 2-1. RB-Y1 config

| 항목 | 값 | 근거 |
|---|---|---|
| 정책 모듈 | `RBY1Inputs`, `RBY1Outputs`, `ACTION_DIM = 16` | [확인됨] `OP/src/openpi/policies/rby1_policy.py:8,31,70` |
| 데이터 config | `LeRobotRBY1DataConfig(DataConfigFactory)`, `use_delta_joint_actions=True` | [확인됨] `OP/src/openpi/training/config.py:231,234` |
| 등록된 TrainConfig | `pi05_rby1_sample` 하나뿐 | [확인됨] `config.py:617` |
| 모델 | `Pi0Config(pi05=True, action_horizon=40)`, action_dim 32(패딩), max_token_len 200 | [확인됨] `config.py:618-621`, `OP/src/openpi/models/pi0_config.py:25,39` |
| 학습 | 전체 파인튜닝(`freeze_filter=nnx.Nothing`), batch 32, 50k step, save 5k, peak_lr 5e-5, warmup 10k | [확인됨] `config.py:627-647` |
| base ckpt | `gs://openpi-assets/checkpoints/pi05_base/params` | [확인됨] `config.py:627` |
| repo_id | `"your_dataset_repo_id"`(직접 바꿔야 함) | [확인됨] `config.py:623` |
| 다른 브랜치 | `origin/feat/rby1-single-arm`(8D 한 팔), `origin/feat/with_thor`(Jetson Thor TensorRT) | [확인됨] git branch (에이전트 조사) |

### 2-2. state / action / 카메라

- state와 action 순서: `0:7` 오른팔, `7:14` 왼팔, `14` 오른 그리퍼, `15` 왼 그리퍼. [확인됨] `rby1_policy.py:34-38`
- state는 `observation.state`를 그대로 쓰고 shape 검사는 없다. [확인됨] `rby1_policy.py:47`, `config.py:247`
- 출력은 `actions[:, :16]`만 반환하며 `state`는 버린다. [확인됨] `rby1_policy.py:74`
- 카메라는 데이터셋 키에서 모델 키로 이렇게 매핑된다. [확인됨] `config.py:244-246`, `rby1_policy.py:48-52`
  - `observation.images.front` → `base_0_rgb`
  - `observation.images.left` → `left_wrist_0_rgb`
  - `observation.images.right` → `right_wrist_0_rgb`
  - 세 카메라 모두 필수이고, mask는 모두 True다.
- 이미지는 서버가 224×224로 resize-with-pad한다. [확인됨] `config.py:132`

### 2-3. 변환 순서 (residual 위치 판단 근거)

| 단계 | 순서 | 근거 |
|---|---|---|
| 학습 입력 | Repack → `RBY1Inputs` → `DeltaActions` → `Normalize(quantile)` → prompt/resize/tokenize → `PadStatesAndActions(32)` | [확인됨] `OP/src/openpi/training/data_loader.py:140-149` (에이전트), `config.py:265` |
| delta mask | `make_bool_mask(14, -2)`: 관절 14개는 delta, 그리퍼 2개는 absolute | [확인됨] `config.py:265`, `OP/src/openpi/transforms.py:433` |
| delta 연산 | chunk의 모든 스텝을 현재 state 기준으로 뺀다(`DeltaActions`), 추론 때는 다시 더한다(`AbsoluteActions`) | [확인됨] `transforms.py:204,226` |
| 추론 출력 | model → `Unnormalize` → `AbsoluteActions` → `RBY1Outputs` → repack.outputs | [확인됨] `OP/src/openpi/policies/policy_config.py:85-88` |
| 정규화 | pi05는 quantile 정규화(q01/q99 → [-1,1], clip 없음) | [확인됨] `config.py:188`, `transforms.py:115` |

→ 서버 응답은 이미 **절대 관절 목표값**이다. residual은 클라이언트 쪽 절대값에 더하면 되고, openpi는 고칠 필요가 없다.

### 2-4. norm stats, 서빙, 명령

- norm stats는 `./assets/<config_name>/<repo_id>/norm_stats.json`에 생기고, 체크포인트의 `assets/`에 복사된다. [확인됨] `OP/scripts/compute_norm_stats.py` (에이전트: `:111-113`)
  - 관절 통계는 **delta 행동**의 통계다. [확인됨] 데이터 변환을 적용한 뒤에 계산하기 때문이다.
- ZMQ 서버: `OP/src/openpi/serving/zmq_policy_server.py`. [확인됨]
  - `zmq.REP`, 기본 포트 5555, host 0.0.0.0, `RCVTIMEO` 30000 ms (`:26,79`)
  - 요청: msgpack `{"endpoint": "ping"|"reset"|"get_action", "data": {"observation": {...}}}`
  - ndarray 인코딩: `{"__ndarray_class__": True, "as_npy": <np.save bytes>}`
  - 관측 키: `observation/front_image`, `observation/left_image`, `observation/right_image`, `observation/state`(16,), `prompt`(필수)
  - 응답: `{"actions": (40,16), "policy_timing": {"infer_ms"}}`. `reset`은 아무 동작도 하지 않는다.
  - `config_name` 기본값 `"pi05_rby1"`은 등록돼 있지 않다(`:57`). **반드시 `--config-name`을 넘겨야 한다.**
  - openpi_client의 websocket·msgpack_numpy와는 호환되지 않는다. [확인됨]
- 초기 README의 명령을 프로젝트 기준으로 조정했다. 경로와 변수는 `docs/06`에 있다.
  - 설치: `GIT_LFS_SKIP_SMUDGE=1 uv sync` (`:49`)
  - norm stats: `uv run scripts/compute_norm_stats.py --config-name <cfg>` (`:111`)
  - 학습: `uv run scripts/train.py "$cfg" --exp-name=connector_v1`. 커넥터 설정은 덮어쓰기를 거부한다.
  - 서빙: `uv run src/openpi/serving/zmq_policy_server.py --config-name <cfg> --checkpoint-dir <dir> --host 0.0.0.0 --port 5555` (`:160-164`)
- config 등록: `_CONFIGS` 정적 리스트에 직접 추가해야 하며, 플러그인 방식은 없다. [확인됨] `config.py:614,1063,1070`
  - `train.py`는 CLI override를 받지만 norm stats와 서버는 받지 않는다. → **`config.py` 수정이 불가피하다**(규칙 2, 승인 필요). [추정]
- [확인됨] OpenPI의 `uv.lock`은 LeRobot `0cf8648`(v2.1)과 `datasets 3.6.0`을 지정한다. 프로젝트 변환기는 `third_party/lerobot_conversion`에 있다. `docs/05` §6의 검수된 출력 폴더만 학습에 사용한다.
- GPU 요구량: 현재 README에는 수치가 없다. upstream 기준(`git show c23745b:README.md`)은 다음과 같다. [확인됨] (에이전트)
  - 추론 > 8 GB
  - LoRA > 22.5 GB
  - 전체 FT > 70 GB(A100/H100)
- 커밋 `0b4a2ce`의 메시지: "Not-tested: Full training/inference run not executed." [확인됨]

## 3. rby1-lerobot

### 3-1. 로봇 플러그인 (`--robot.type=rby1`)

| 필드 | 기본값 | 근거 |
|---|---|---|
| `address` | `"192.168.30.1:50051"` | [확인됨] `LRR/config_rby1.py:89` |
| `model` / `version` | `"auto"` / `"auto"`(probe 실패 시 1.2) | [확인됨] `config_rby1.py`, `LRR/model_probe.py` |
| `use_gripper` / `use_torso` | True / False | [확인됨] `config_rby1.py:110,120` |
| `action_mode` | `"joint"` | [확인됨] `config_rby1.py:133` |
| `use_impedance` | False | [확인됨] `config_rby1.py:152` |
| `startup_min_time` → `normal_min_time` | 5.0 s → 0.07 s(5 s 동안 램프) | [확인됨] `config_rby1.py:201-202` |
| `cameras` | `{}`(기본값 없음). 주석 템플릿은 front, right, left D435 | [확인됨] `config_rby1.py:60-82` |

- action 순서(16D): `right_arm_0..6, left_arm_0..6, right_gripper_0, left_gripper_0`. [확인됨] `LRR/constants.py:35,37`, `LRR/rby1.py:253-255`
- 그리퍼 값은 데이터셋에서 **1=열림, 0=닫힘**이고 하드웨어와는 반대라서 플러그인이 뒤집는다. [확인됨] `rby1.py:555-559` (에이전트)
- connect 순서. [확인됨] `rby1.py:261-375`
  1. `power_on` → `servo_on` → fault면 `reset_fault_control_manager` → `enable_control_manager`
  2. `create_command_stream(priority=1)` (`:350`)
  3. 그리퍼 12V 공급 후 Dynamixel 연결
  4. `set_parameter("joint_position_command.cutoff_frequency", "5")` (`:421`)
  5. `move_to_ready_pose`
- `send_action`(`:619`) → `_send_joint_action`(`:635`). [확인됨]
  - 명령은 `BodyComponentBasedCommandBuilder` 안의 팔별 `JointPositionCommandBuilder`로 만든다.
  - URDF 한계로 clip, `set_velocity_limit(URDF)`, `set_acceleration_limit(URDF×30)`
  - **`control_hold_time=600 s`** (`LRR/command_builders.py:40,238-256`)
  - **clip하기 전의 입력을 반환한다**(`rby1.py:633`). 따라서 실행값은 반환값이 아니라 우리 쪽에서 직접 기록해야 한다.
- minimum_time 램프 시작점은 `disconnect`할 때만 초기화된다(`rby1.py:401,641`). 두 번째 에피소드부터는 느린 시작이 없다. [확인됨]
- `reset()`은 `reset_*_on_record=False`(기본값)이면 아무 동작도 하지 않는다. [확인됨] `rby1.py:424`
- 그리퍼는 gRPC가 아니라 **UPC의 USB Dynamixel 버스**(`/dev/rby1_gripper`)로 제어한다. 매 `send_action`마다 버스 읽기가 한 번 추가된다. [확인됨] `LRR/gripper.py:54`, `rby1.py:763`
- 플러그인에 **없는 것**: 소프트 E-stop, 작업공간 박스, NaN 검사, 스텝당 변화량 제한, watchdog. [미확인]

### 3-2. 텔레옵과 수집

- `--teleop.type=rby1_leader_arm`: 14DOF 리더암(UPC `/dev/rby1_leader_arm`), 100 Hz 중력보상 루프. [확인됨] `LR/lerobot-teleoperator-rby1/...`, `LR/README.md:41-46`
- 수집 명령. [확인됨] `LR/README.md:134-158`
  ```
  lerobot-record --robot.type=rby1 --robot.address=192.168.30.1:50051 --teleop.type=rby1_leader_arm \
    --dataset.repo_id=<user>/<name> --dataset.single_task="<task>" --dataset.num_episodes=50 --dataset.fps=30
  ```
  로컬에만 저장하려면 `--dataset.root=./datasets --dataset.push_to_hub=false`를 붙인다.
- 세션 이름의 날짜·시간은 rby1-lerobot이 아니라 LeRobot이 붙인다. `DatasetRecordConfig.stamp_repo_id()`가 `repo_id`에 `_%Y%m%d_%H%M%S`를 붙이고 `--dataset.no_stamp=true`면 붙이지 않는다. 새 데이터셋을 만들 때만 호출하고 이어 녹화에서는 호출하지 않는다. `--dataset.root`를 주면 폴더 이름은 그대로다(`root`로 생성). [확인됨] LeRobot 0.6.2 `third_party/lerobot/src/lerobot/configs/dataset.py:75-89`, `scripts/lerobot_record.py:437-466`. UPC 설치본에 같은 함수가 있는지는 [미확인](래퍼는 없으면 같은 형식으로 만든다, ADR-049).
- 데이터셋 병합: `lerobot-edit-dataset --operation.type merge --operation.repo_ids [...] --operation.roots [...]`가 `dataset_tools.merge_datasets` → `aggregate.aggregate_datasets`를 부른다. 에피소드 번호는 입력 순서대로 이어지고 에피소드별 통계 열은 보존된다. [확인됨] `third_party/lerobot/src/lerobot/scripts/lerobot_edit_dataset.py:79-100,487-529`, `datasets/dataset_tools.py:271-314`, `datasets/aggregate.py:307-345`. 모의 세션 2개로 확인(e2e 1번).
- lerobot 버전 요구는 `>=0.4`(플러그인)와 `>=0.5.2`(async)이다. 이 버전대가 기록하는 데이터셋은 v3이므로 openpi에 쓰려면 v3→v2 변환이 필요하다. [추정]
- **단계 경계(정렬 시작 프레임)를 기록하는 기능은 없다.** task는 `--dataset.single_task` 하나뿐이다. [미확인]
- `LR/README.md:9`: "only robots version 1.2 or lower are supported". [확인됨] 우리 로봇은 v1.2이므로 해당된다.

### 3-3. lerobot-async-rby1 (π0.5 실행 클라이언트)

- 백엔드는 `grpc`, `groot_zmq`, `pi05_zmq` 세 가지다. [확인됨] `LRA/constants.py:27`
- `pi05_zmq`는 ZMQ **REQ** 소켓이고 `OP` 서버와 같은 msgpack/npy 형식을 쓴다. [확인됨] `LRA/policy/pi05_zmq.py:54,72,102`
  - 행동 키가 정확히 16개가 아니면 거부한다(`:145`).
- 실행 명령: `lerobot-robot-client --backend=pi05_zmq --robot.type=rby1 --server_address=<IP>:5555`. [확인됨] `OP/README.md:187-190`
- **스텝 실행 위치(residual hook 후보).** [확인됨]
  - `LRA/robot_client.py:545` `control_loop_action`
  - `:553` `timed_action = self.action_queue.get_nowait()`
  - `:558` dict 변환
  - `:563` `self.robot.send_action(logging_actions)`
  - 넣을 자리는 558행과 563행 사이다(16D, rad, 그리퍼 1=열림).
- **chunk 저장 위치.** [확인됨]
  - `receive_remote_actions`(`:793`) → `get_action`(`:815`) → `_aggregate_action_queues`(`:377`) → 큐 교체(`:439`)
- 주기는 `fps` 기본 30(`LRA/configs.py:149`)이다. 루프는 "행동 1개 실행 → 필요하면 관측 전송 → 남은 시간 sleep" 순서다. [확인됨] `robot_client.py:881-912`
- chunk 재요청은 `qsize/chunk_size <= 0.5`일 때 한다. 40스텝이면 20스텝 남았을 때다. [확인됨] `configs.py:148`
- 겹침 처리. [확인됨]
  - `aggregate_fn_name="weighted_average"`(0.3·old + 0.7·new) (`configs.py:32,174-175`)
  - `guard_steps = 5` (`robot_client.py:402`)
  - 추론 지연만큼 지난 스텝은 버린다.
  - → 실행되는 a_base는 **두 chunk의 혼합이고 타이밍에 따라 달라진다**. [확인됨 메커니즘 / 추정 영향]
- **관측은 매 스텝 읽지 않는다.** chunk를 요청할 때만 `get_observation`을 호출한다(`robot_client.py:595-598`). [확인됨]
- 큐를 잠금 밖에서 순회하므로 같은 행동이 두 번 실행될 수 있다. [추정] (에이전트, `:390-436`)
- 로봇 클라이언트는 그리퍼, 카메라, 리더암이 UPC USB에 붙어 있으므로 **UPC(ARM64, Jetson으로 보임)에서 실행**해야 한다. [추정] `LR/README.md:33-46,78-82`

## 4. rby1-sdk (Python, 0.10.0)

| 항목 | 내용 | 근거 |
|---|---|---|
| Model M 관절 | 26DOF. wheel 0–3, torso 4–9, right_arm 10–16, left_arm 17–23, head 24–25 | [확인됨] `SDK/include/rby1-sdk/model.h:92-108`, 설치 바이너리 `Model_M()` |
| 내부 제어 주기 | `kControlPeriod = 0.002`(500 Hz) | [확인됨] `model.h:108` |
| 연결 | `rby.create_robot(addr, "m")`, `connect()`, `get_robot_info()` | [확인됨] `SDK/python/robot.cpp:850` |
| 상태 | `get_state()`: `position`, `velocity`, `current`, `torque`, `target_position`, `ft_sensor_right/left`(`force`, `torque`, `time_since_last_update`), `collisions`, `emo_states` | [확인됨] `SDK/python/robot.cpp:1198`, `SDK/python/robot_state.cpp:377,688,692,698` |
| 상태 스트림 | `start_state_update(cb, rate)`, 예제 10–100 Hz. 서버 최대값은 [미확인] | [확인됨] `robot.cpp:1139` |
| 명령 스트림 | `create_command_stream(priority=1)` → `send_command(builder)`, `cancel()` | [확인됨] `robot.cpp:1288` |
| 관절 명령 | `JointPositionCommandBuilder`: `set_position`, `set_minimum_time`, `set_velocity_limit`, `set_acceleration_limit`. `CommandHeaderBuilder().set_control_hold_time` | [확인됨] `SDK/python/robot_command_builder.cpp:12-164` (에이전트) |
| 스트리밍 예제 | 100 Hz에 `min_time≈1.02·dt`가 표준 패턴(`examples/python/25_wiggle_motion.py`, `35_...py`) | [추정] |
| FK/Jacobian | `robot.get_dynamics()` 또는 `dynamics.load_robot_from_urdf(path, "base")` → `make_state(links, joints)`, `compute_forward_kinematics`, `compute_body_jacobian`, `compute_space_jacobian`, `compute_transformation` | [확인됨] `robot.cpp:1578`, `SDK/python/dynamics.cpp:1219,1419,1464,1486,2203`, `SDK/examples/python/19_dynamics_robot.py:28-61` |
| Jacobian 행 순서 | [ω; v](각속도가 먼저) | [확인됨] (에이전트) `SDK/src/math/se3.cpp:405-406` |
| `get_dynamics(urdf_model)` | 인자는 경로가 아니라 URDF 문자열이다 | [확인됨] (에이전트) `SDK/src/robot.cpp:2042-2049` |
| 정지 | `cancel_control()`, `StopCommandBuilder`, `power_off`, `disable_control_manager` | [확인됨] `robot.cpp:924,1063`, `robot_command_builder.cpp:1349` |
| 파라미터 | `set_parameter(name, value, write_db=True)`: **기본으로 로봇 DB에 영구 저장** | [확인됨] `robot.cpp:1427` |
| 충돌 | `state.collisions`, `detect_collisions_or_nearest_links`, 예제 `27_collisions.py`(거리 감시 후 cancel) | [확인됨] |
| 그리퍼 | `DynamixelBus`(UPC USB), `set_tool_flange_output_voltage` | [확인됨] `robot.cpp:1066` |
| **F/T 링크** | `models/rby1m/urdf/model.urdf`(=v1.0)에는 `FT_sensor_R/L`이 있음. **`model_v1.2.urdf`에는 없음**. v1.3은 주석 처리됨 | [확인됨] grep 개수 8 / 0 / 2 |
| v1.2 vs v1.3 | v1.3은 손목 관절 범위가 좁다. lerobot은 v1.2 이하만 지원 | [확인됨] (에이전트) |

## 5. rby1_sim

- `rby1_sim/docker-compose.sim.yaml`: 이미지가 **`rby1-sim:0.10.6-a_v1.2`(Model A)**다. `network_mode: host`, X11 공유. [확인됨]
  - 우리 로봇(Model M v1.2)용 이미지 `0.10.6-m_v1.2`는 로컬에 이미 받아져 있다.
- 접속 주소는 `localhost:50051` 또는 `127.0.0.1:50051`이다. [확인됨] `SDK/README.md:104`, `SDK/python-tutorial.ipynb`
- sim이 지원하지 않는 것: 리더암, 그리퍼(Dynamixel), 카메라, F/T(MJCF에 `<sensor>` 없음). 일부 SDK 예제는 sim에서 돌아가지 않는다(30, 35 등). [확인됨] (에이전트)
- → **드라이런 범위**: SDK 연결, 관절 스트리밍, Jacobian residual 변환, 안전 모듈, 실행기 루프. 카메라와 그리퍼는 mock으로 대체해야 한다. [추정]

## 6. ResFiT 공식 코드 (`third_party/residual-offpolicy-rl`)

### 6-1. 파일 맵 [확인됨]

| 역할 | 위치 |
|---|---|
| 메인 학습 루프 | `RF/scripts/train_residual_td3.py` |
| actor | `RF/off_policy/rl/actor.py:68` `Actor` |
| critic | `RF/off_policy/rl/critic.py:250`. 공유 trunk + K개 head 앙상블 |
| agent | `RF/off_policy/rl/q_agent.py:21` `QAgent` (`update_critic:302`, `update_actor:476`) |
| 버퍼 | torchrl `TensorDictPrioritizedReplayBuffer`, n-step `RF/utils/rb_transforms.py:13` |
| residual 래퍼 | `RF/wrappers/residual_env_wrapper.py:23` `BasePolicyVecEnvWrapper` |
| 정규화 | `RF/utils/normalization.py:19` `ActionScaler` |
| 인코더 | `RF/off_policy/networks/min_vit.py` MinViT. 84×84, 카메라별 1개, 처음부터 학습, critic loss로만 갱신 |
| DrQ | `RF/off_policy/common_utils/data_aug.py:9` `RandomShiftsAug`(pad 4) |
| config | `RF/config/rlpd.py`(기본값), `RF/config/residual_td3.py`(residual override) |

### 6-2. residual 합성 [확인됨]

- actor 입력은 이미지 특징을 압축한 값, proprio, base action을 이어 붙인 것이다(`actor.py:155-166`). 출력 끝단은 `Tanh`다(`actor.py:26-27`).
- `action_scale`은 **정규화된 [-1,1] 공간**에서 곱한다(`actor.py:172`). `ActionScaler`는 범위를 `(1+action_scale)`배로 넓혀 residual이 들어갈 여유를 둔다(`normalization.py:71`).
- 실행 행동은 `a_b + a_r`이고 env 쪽에서만 [-1,1]로 clamp한다(`normalization.py:129`). 버퍼에는 clamp하기 전 값을 저장한다.
- critic은 `(feat, state, a)`를 받으며, base action을 따로 받지 않는다(`critic.py:573`).
- 출력층 초기화 0은 `actor_last_layer_init_scale=0.0`으로 한다(`RF/config/residual_td3.py:98`).

### 6-3. 하이퍼파라미터 (논문 III-C · 코드 기본값 · 실행 스크립트)

| 항목 | 논문 | 코드 기본(`rlpd.py` / `residual_td3.py`) | README·paper_runs |
|---|---|---|---|
| UTD | >1, 4면 충분 (Fig. 6) | `num_updates_per_iteration=4` (`rlpd.py:154`) | 4~8 |
| n-step | 3 (III-C) | 3 (`rlpd.py:165`) | 3~5 |
| Q 앙상블 / subset | REDQ subset min | `num_q=10`, `min_q_heads=2` (`rlpd.py:48,58`) | 10 |
| actor 지연 | 2~8 critic 업데이트마다 | critic 4회마다 1회 | – |
| Polyak τ | 0.005 | 0.005 (`residual_td3.py:95`) | 0.005 |
| target smoothing clip | 사용 | `stddev_clip=0.3` (`rlpd.py:102`) | – |
| 탐색 std | – | 0.05 (residual) | 0.025~0.05 |
| batch / 오프라인 비율 | 50:50 | 256 / `offline_fraction=0.5` (`rlpd.py:146,159`) | – |
| buffer | – | 200k (`rlpd.py:147`) | 300k |
| learning_starts | – | 10k (`rlpd.py:148`) | 10k~50k |
| critic warmup | – | 10k (`residual_td3.py:49`) | 10k~20k |
| warmup 노이즈 | U(±noise) + base | 0.2(정규화 공간) (`residual_td3.py:56`) | 0.05 |
| action_scale | – | 0.1 (`residual_td3.py:97`) | 0.2 |
| lr actor / critic | – | 1e-6 / 1e-4 | 1e-6~5e-6 / 1e-4 |
| γ | – | 0.99 | 0.995 |
| LayerNorm | critic 필수 | actor·critic 모두 True | – |
| 제어 주기 | sim 20 Hz (IV-A) | – | – |

### 6-4. 시연 버퍼, warmup, chunk [확인됨]

- 시연 a_base는 base 정책을 시연 프레임에 돌려서 얻는다(`use_base_policy_for_base_actions=True`, `RF/config/residual_td3.py:19`). 저장하는 행동 `a`는 **시연 GT 행동**이다. 보상은 `float(done)`이다.
- base 정책은 **k스텝 실행 후 재계획**한다(ACT 20스텝 큐). 시간 앙상블은 쓰지 않는다.
- 시연 라벨링 중 에피소드 사이에 base를 reset하지 않는 버그가 있다. [추정] (에이전트)
- warmup은 정규화 공간에서 `base + U(-0.2, 0.2)`다. `len(online_rb) >= learning_starts`가 될 때까지 돌리고, 그다음 critic만 warmup한다.
- truncation일 때도 bootstrap하지 않는다(`done = terminated | truncated`).
- **actor/learner 분리, 실로봇 코드, 프로세스 간 통신은 없다** [미확인]. 논문 IV-B의 서술("에피소드가 끝나면 learner가 최신 버퍼를 읽어 업데이트하고, 그동안 수집기는 리셋")만 있다.
- 논문과 다른 점([추정], 에이전트)은 다음과 같다.
  - critic loss가 (head 평균 |TD|)²다.
  - CLI로 stddev를 override해도 반영되지 않을 수 있다.
  - 버퍼에는 clamp하지 않은 행동, target에는 clamp한 행동을 쓴다.

## 7. rby1-dev 공식 문서 (https://rainbowrobotics.github.io/rby1-dev/)

- Model M은 26DOF(wheel 4, torso 6, arm 7×2, head 2)이고 그리퍼 언급은 없다. `/sdk/models/generated/model_m.html` [확인됨]
- `control_hold_time`: 목표 도달 후 유지 시간. 이 시간 동안 새 명령이 없으면 제어가 종료된다. `minimum_time`: 목표 도달 최소 시간. `/sdk/controllers/generated/control_hold_time_and_minimum_time.html` [확인됨]
- E-stop: 버튼형과 원격형 두 가지이며 둘 다 전원을 차단한다. `/getting-started/estop-basics.html` [확인됨]
- 시뮬레이터: `docker compose -f docker-compose.sim.yaml up`. `/simulators/mujoco.html` [확인됨]
- 다음 항목은 문서에서 찾지 못했다. [미확인]
  - 하드웨어 v1.2의 F/T 장착 여부
  - 권장 스트리밍 주기
  - FK/Jacobian 함수 설명
  - 펌웨어 호환표

## 8. 2-2 기본안과 레포 근거 대조

| # | 기본안 | 레포 근거 | 판정 | 조정안 |
|---|---|---|---|---|
| 1 | residual은 언노멀라이즈·delta→abs가 끝난 뒤, 로봇 직전 명령에 더한다 | 서버가 절대값 (40,16)을 반환(`policy_config.py:85-88`). 클라이언트가 스텝마다 pop→send(`robot_client.py:553,563`) | 일치 | hook은 rby1_resfit 실행기에서 send 직전에 둔다 |
| 2 | 시연 a_base를 온라인과 같은 chunk 소비 스케줄로 사전계산 | async 클라이언트는 가중평균, guard 5, 지연에 따른 skip을 거쳐 비결정적이다(`configs.py:32`, `robot_client.py:402`) | **충돌** | RL 구간과 같은 조건의 π0.5 단독 평가는 **동기 실행기**로 돌린다. chunk 요청 → k스텝 실행 → 재요청하고, 블렌딩하지 않는다. ResFiT 코드와 같은 방식이다 |
| 3 | residual 입력(손목 영상, 자세)을 매 스텝 사용 | async 클라이언트는 chunk 요청 때만 관측을 읽는다(`robot_client.py:595-598`) | **충돌**(구현) | 동기 실행기가 매 스텝 `get_observation`을 호출한다. 카메라와 그리퍼 버스 읽기 지연은 측정해야 한다 |
| 4 | EE Δx → J⁺(DLS) → 관절 보정 | `compute_body_jacobian` 등이 있고 약 4 µs | 일치 | J 행 순서 [ω;v]에 주의. 로봇 쪽 5 Hz 저역통과(`rby1.py:421`)와 min_time 0.07 s 때문에 residual 응답이 지연된다 |
| 5 | 다른 팔, 그리퍼, 토르소, 헤드의 residual은 0 | action 16D에 torso와 head가 없다(`config_rby1.py:120`) | 일치 | – |
| 6 | 출력 = tanh×action_scale + clip, 0-초기화 | 코드도 같다. 단 action_scale은 정규화 공간 값이다(`actor.py:172`) | 부분 충돌 | 0.1/0.2를 그대로 쓰지 않는다. 시연 대비 base의 EE 오차 분포로 미터 단위 시작값을 정한다 |
| 7 | (암묵) critic은 a = a_b + a_r를 받는다 | 같은 공간에서 더하는 구조다(`critic.py:573`). 우리 residual은 EE 공간이라 합이 정의되지 않는다 | 조정 필요 | critic 행동 = 실제 실행된 삽입 팔 관절 명령 q_cmd(정규화). 시연 전이에는 시연 행동을 그대로 쓴다. actor 기울기는 q_cmd = q_base + J⁺Δx를 통해 전달한다 |
| 8 | 정렬 시작 조건에서 에피소드 시작 | 플러그인 `reset()`은 아무 동작도 안 하고, 램프는 한 번만 적용된다(`rby1.py:401,424,641`) | 구현 필요 | 자체 리셋 루틴: 느린 min_time으로 시작 자세까지 이동 |
| 9 | 수집할 때 단계 경계를 남긴다 | lerobot-record에 해당 기능이 없다 | **충돌**(도구) | 녹화 후 주석 도구(sidecar JSON)를 쓰거나, 녹화 래퍼에 키 입력을 추가한다 |
| 10 | learning_starts와 critic warmup을 step 예산으로 다시 계산 | 제어 30 Hz(`LRA/configs.py:149`, 수집 `--dataset.fps=30`) | 일치 | docs/07에서 30 Hz 기준으로 계산 |
| 11 | actor/learner 분리 | 공식 코드에 없다 | 구현 필요 | 논문 IV-B 방식으로 에피소드 단위 동기화 |

## 9. 미결·신규 질문 (Step B 결과)

- 사용자 답변(2026-12-14)을 받았다. §8의 충돌 항목은 다음과 같이 정리됐다.
  - #2·#3 → 동기 실행기(ADR-002)
  - #6 → 미터 단위 action_scale(ADR-017)
  - #7 → critic 행동 = 실행된 손 B 관절 명령(ADR-018)
  - #9 → 녹화 래퍼 + QA(ADR-004)
- 시뮬레이터는 쓰지 않는다(ADR-010). §5의 sim 정보는 참고용이다.
- 남은 질문은 `docs/12` §2에 있다.
- 추가 확인(Step C 작성 중)
  - lerobot `build_body_command`는 `hold_time`을 `build_limb_command`에 넘기지 않는다. 그래서 hold를 바꾸려면 서브클래스에서 직접 호출해야 한다(`LRR/command_builders.py:225-260,290-324`). [확인됨]
  - `Rby1.disconnect()`는 control manager를 끄고 tool flange 전압을 0으로 내린다(`LRR/rby1.py:389-392`). [확인됨]
  - 임피던스 모드 옵션이 있다. 기본은 False이고 팔 토크 한계는 40 Nm다(`LRR/config_rby1.py:152,162-164`). [확인됨]
  - SDK 상태에는 `gravity`(중력 항)가 있다(`SDK/python/robot_state.cpp:707`, `SDK/include/rby1-sdk/robot_state.h:132-133`). [확인됨]
  - 초기 변환기(6b74d7f)는 기존 백업을 삭제할 수 있었다. 현재 `third_party/lerobot_conversion/convert_v3_to_v2.py`는 기존 경로를 덮어쓰지 않고 검수한 에피소드만 별도 v2.1 폴더에 저장한다.
- 추가 확인(세션 2, 녹화 래퍼 작성 중). 자세한 근거는 `docs/05` §3, §6에 있다.
  - lerobot 0.5.1, 0.6.1, 0.7.1(PyPI wheel)의 `scripts/lerobot_record.py` record 루프는 구조가 같다. 프레임마다 `get_observation` 1회 → `add_frame`, 리셋 루프 뒤 `save_episode`다. [확인됨]
  - `Rby1.get_observation`은 `get_state()`를 1회 부르고(`LRR/rby1.py:538`), EE 모드가 아니어도 `_read_ee_observation(obs, state)`를 항상 부른다(`:550`). 녹화 래퍼는 이 메서드를 서브클래스에서 감싼다. [확인됨]
  - SDK 상태의 `timestamp`는 Python에서 datetime으로 나온다(`SDK/python/robot_state.cpp:684`). [확인됨]
  - 현재 변환기는 PyArrow, NumPy, PyAV를 사용한다. [확인됨] LeRobot 0.6.2의 모의 녹화 사본과 시험용 레이블로 변환 후 `0cf8648`과 `datasets 3.6.0`에서 30프레임, 40×16 행동 묶음, 세 카메라를 읽었다. 0.5.x 및 실제 데이터, GPU 학습은 파일럿에서 별도 검증한다.

## 10. 공식 레포 변경 기록

| 날짜 | 레포 / 파일 | 변경 요약(diff) | 이유 | 승인 |
|---|---|---|---|---|
| 2026-12-14 | `rby1-openpi` / `src/openpi/training/config.py` | +61줄, 삭제 0. `pi05_rby1_sample` 뒤(:649~709)에 `TrainConfig` 2개를 추가했다. ① `pi05_rby1_connector`: sample 복제, `repo_id="local/rby1_connector_insertion"` ② `pi05_rby1_connector_lora`: `gemma_2b_lora`/`gemma_300m_lora`, `get_freeze_filter()`, `ema_decay=None`. `git diff --stat`: 1 file, 61 insertions | 새 데이터셋용 config. openpi에는 `_CONFIGS` 목록에 추가하는 것 말고 등록 방법이 없다(ADR-005) | 사용자(Step B 승인 1) |

| 2026-12-14 | `rby1-openpi` / 6개 파일(`config.py`, `connector_dataset.py` 신규, `data_loader.py`, `compute_norm_stats.py`, `zmq_policy_server.py`, `examples/aloha_real/robot_utils.py` 주석 1줄) | 204줄 추가, 3줄 삭제. 원본 81fafb6 대비 전체 차이를 [`patches/rby1-openpi.patch`](../patches/rby1-openpi.patch)로 분리했다. 원본에 적용하면 이 저장소의 사본과 같아진다(`.github`, `.vscode` 삭제 제외) | 이 저장소는 초기 커밋에 공식 레포 변경이 섞여 있어 별도 커밋으로 나눌 수 없다. 원본 갱신 시 patch로 다시 적용한다 | 사용자(12/14 지시) |

| 2026-12-16 | `third_party/lerobot_conversion` / `convert_v3_to_v2.py`, `README.md` | f471fc3·bebe9d0. 30줄 추가, 11줄 삭제. `REPOS` 고정 검사 → `recording_repo()`(사용자 지정 녹화 ID 허용, 표준 파일럿·본 수집 ID 교차 금지). 출력 `task_index`를 0으로 통일, `total_tasks=1`. `resfit_selection.json`에 `recording_repo_id`, `recording_session`, `recording_episode`, `recorded_task`, `task_order`, `recording_repo_ids` 추가. 기본 별도 기록 위치를 `<source>/resfit_meta/`로(예전 `<source>_resfit_meta/` 대체 경로 유지) | 지시문 통일(ADR-050)과 세션 병합(ADR-049) 뒤 변환. 커밋 당시 기록 누락, 2026-12-17 사후 기록 | 사용자(2026-12-17 지시로 사후 기록) |
| 2026-12-17 | `third_party/lerobot` / `src/lerobot/cameras/realsense/camera_realsense.py` | f471fc3에서 추가한 `last_color_read`(영상과 캡처 시각 쌍, 3곳)를 **되돌렸다**. d30ae7a(LeRobot 0.6.2 원본)과 차이 0. 같은 기능은 `rby1_resfit/robot/camera_stamps.py`가 실행기 `HoldRby1`의 카메라 객체에만 인스턴스 메서드로 붙인다 | 공식 LeRobot과 동일하게 동작(ADR-051). 녹화와 다른 프로세스는 원본 리더를 쓴다 | 사용자(2026-12-17 "공식 lerobot과 최대한 동일") |

- 통합 변경(2026-12-14). 위 표의 첫 행은 초기 설정 추가 시점의 기록이다. 현재 `rby1-openpi`의 `config.py`에는 파일럿과 본 학습 전용 설정이 각각 전체 FT 및 LoRA로 등록돼 있다. 학습용 ID는 `local/rby1_connector_pilot_v21`과 `local/rby1_connector_insertion_v21`이다. `connector_dataset.py`, `data_loader.py`, `scripts/compute_norm_stats.py`가 선정 목록과 학습 통계를 연결한다.
- 참고: `rby1-openpi`의 `.github/` 삭제 3건(CODEOWNERS, workflows 2개)은 이 작업 전부터 있던 미커밋 변경이다. 이번 변경과 무관하다.
- 변환기 원본은 `third_party/lerobot_conversion`의 6b74d7f이며 통합하면서 로컬 파일을 수정했다.
