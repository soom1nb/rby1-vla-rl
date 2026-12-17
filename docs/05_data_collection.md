# 05 시연 데이터 수집

[현장용 녹화 키 안내표](recording_keys.md) · [포트 자세 기록과 파일럿 분석](../rby1_resfit/README.md)

> 목적: π0.5 학습용 시연 100개(전체 80 + 정렬 전용 20)를 같은 조건에서 수집하고, 정렬 시작 표시·토크/전류 로그와 함께 검수·변환하는 절차를 정한다.
> 12/15 수집 전 파일럿 5개로 녹화 래퍼, 실측 fps, 정렬 표시, 힘 임계 후보, 학습 파이프라인을 한 번에 확인한다(§7, §8).

- 마지막 수정 2026-12-15
- 마지막 수정: 2026-12-14
- 실로봇을 움직이는 명령(녹화, 텔레옵)은 사용자가 실행한다(ADR-024). 모든 명령 블록은 [머신] + `cd` 경로를 적는다.

## 0. 확정 사항

| 항목 | 값 | 근거 |
|---|---|---|
| 손 배치 | 손 A = 오른손(헤드 파지, 손목 카메라로 삽입 관찰), 손 B = 왼손(최초 파지, 재파지, 정렬, 삽입). config `insert_hand: left` | ADR-050 |
| 지시문 | `configs/robot.yaml`의 `task_prompt` 하나: `Pick up the connector with your left hand, grasp its head with your right hand, and align it as you pass it back to your left hand. Keep the connector and port in view of the right wrist camera while inserting the connector with your left hand.` | ADR-050 |
| 이전 지시문 | `legacy_task_prompts`에 적힌 지시문(이전 `pick up the connector, hand it over to the other hand, and insert it into the port`)으로 녹화한 시연은 운영자가 동작 순서를 `--task-order final`로 기록한 것만 QA가 받는다. 옛 순서(`legacy`)이거나 기록이 없으면 제외한다. 받은 시연의 검수 결과와 v2.1 변환·a_base 사전계산은 최종 지시문을 쓴다 | ADR-042, ADR-044 |
| 제어 모드 | position 모드(`use_impedance=false`, 공식 기본). 시연과 실행이 같다 | ADR-022 |
| 단계 키 | 보조자가 녹화 래퍼 터미널(ssh)에서 키를 누른다 | ADR-023 |
| fps | 30 | ADR-011 |
| 프로젝트 경로 | 개발 PC는 클론한 폴더, UPC 예시는 `~/rby1-vla-rl`, 서버 예시는 `~/rb` | ADR-025 |
| 데이터 경로 | `export HF_LEROBOT_HOME=$HOME/.cache/huggingface/lerobot`(lerobot 기본값을 명시). 녹화 세션마다 `--dataset.root` 이름 뒤에 날짜·시간이 붙는다. 본 데이터셋은 `$HF_LEROBOT_HOME/local/rby1_connector_insertion_YYYYMMDD_HHMMSS`, 파일럿은 `.../local/rby1_connector_pilot_YYYYMMDD_HHMMSS`다(§3-1). 검수 전에 세션을 하나로 합친다(§6) | lerobot 0.5.1 `utils/constants.py:66-67`, `third_party/lerobot/src/lerobot/configs/dataset.py:78-89` |

- UPC에서 `rby1_resfit/configs/robot.yaml`에 시리얼 3개를 입력하거나 `python -m rby1_resfit.tools.setup_cameras`로 설정한다. 래퍼가 이 값으로 `--robot.cameras`를 만든다. 실장비에서는 자리표시자를 거부한다. 이 파일은 Git이 추적하므로 장비별 시리얼은 커밋하지 않는다.

## 1. 작업 환경 고정 (12/14)

| 항목 | 방법 |
|---|---|
| 책상·보드 | 보드를 클램프로 작업대에 고정한다. 책상 모서리와 보드 위치를 테이프로 표시한다. 보드를 옮기면 포트 캘리브레이션을 다시 한다(`docs/04` §2-2) |
| 케이블 시작 위치 | 왼손이 닿는 책상 영역(예: 10×10 cm)과 방향 범위(예: ±30°)를 테이프로 표시한다. 시연마다 영역 안에서 바꾼다 [결정 필요] |
| 커넥터 표시선 | 파지 위치 표시선(왼손)과 완전 삽입 깊이 표시선(`docs/04` §4) |
| 리셋 지그 | 정렬 전용 시연과 RL 리셋에 쓴다. 위치를 고정하고 표시한다(`docs/04` §3) |
| 카메라 | front, left(손 B 손목), right(손 A 손목) RealSense. 손목 마운트 나사를 고정한다. 조명은 고정하고 창가 직사광을 피한다 |
| 회전 | 손목 카메라는 480×640, `rotation: 90`(공식 템플릿, `LRR/config_rby1.py:60-82`). CLI JSON에서는 `"rotation": 90`으로 쓴다(lerobot 0.5.1 파서로 확인. `"ROTATE_90"`도 받는다) |

## 2. 시연 구성

전체 녹화 순서는 왼손 최초 파지 → 오른손 헤드 파지와 왼손 놓기 → 방향을 맞추며 왼손 재파지 → 오른손 놓기와 손목 카메라 시야 확보, 왼손 포트 접근 → 정밀 정렬 → 완전 삽입이다. 보조자는 포트 앞 정밀 정렬 시작에만 `a`를 누른다. 재전달 과정의 방향 맞추기는 이 경계보다 앞선다. 정렬 전용 녹화는 재파지까지 마친 상태에서 시작한다. 양손 전환 순서는 영상을 보며 검수한다.

| 종류 | 수 | 래퍼 모드 | 시작 상태 | 끝 |
|---|---|---|---|---|
| 전체 시퀀스 | 80 | `--stage.mode=full` | ready pose. 커넥터는 책상 표시 영역 안 | 완전 체결 직후 보조자가 `1` |
| 정렬 전용 | 20 | `--stage.mode=align_only` | 첫 연결 직후에도 준비 자세에서 시작할 수 있다. 텔레옵으로 샘플 자세에 도달하고 정렬 시작 조건을 충족하면 보조자가 `a`로 첫 프레임을 기록한다 | 같음 |

- **에피소드의 마지막 프레임 = 체결 완료 프레임**으로 쓴다(`docs/07` §4). 완전 체결을 확인한 보조자가 `1`을 눌러 성공으로 종료한다. 영상에서 마지막 프레임에 체결이 실제로 보이는지 확인한다.
- 실패한 시연은 그 자리에서 `r`로 재녹화한다. 저장 후 실패를 알았으면 `edit_stage_meta --outcome failure`로 수정한다. QA에서 제외한다.
- 정렬 전용 시연의 시작 조건 샘플 ID는 녹화 후 `edit_stage_meta --note`로 남긴다.

## 3. 녹화 래퍼 (`rby1_resfit/data/record_with_stages.py`)

### 3-1. 동작

`./rby1-record`는 [명령행 인자](recording_options.md)를 우선 적용한다. `env.sh`를 읽고 이 저장소의 LeRobot과 RB-Y1 플러그인을 사용한다. 기존 `python -m rby1_resfit.data.record_with_stages`도 `source ./env.sh` 후 쓸 수 있다.

실장비에서 전체 시연 3개를 수집하는 예시다. 로봇과 그리퍼가 움직이므로 카메라 설정과 작업 공간을 먼저 확인한다.

```bash
./rby1-record --real --dataset.repo_id=rainbowrobotics/vlarl --dataset.num_episodes=3
```

| 옵션 | 생략한 경우 |
|---|---|
| `--stage.config` | 실장비와 모의 모두 `rby1_resfit/configs/robot.yaml`이 기본이다. 명시한 파일과 개별 명령행 인자가 우선한다. |
| `--stage.mode` | 전체 시연 `full`이다. 정렬 전용은 `--stage.mode=align_only`를 붙인다. |
| `--dataset.single_task` | 최종 지시문을 쓴다. 로컬 파일에서 등록된 옛 지시문을 발견하면 안내 후 이번 녹화에만 최종 문장을 쓴다. `--dataset.single_task="작업 문장"`을 지정하면 해당 문장을 그대로 사용한다. |
| `--dataset.num_episodes` | 기본 50개다. 이어 녹화 시 추가할 개수를 뜻한다. |
| `--dataset.episode_time_s`, `--dataset.reset_time_s` | 녹화와 리셋 각각 60초다. 길게 찍으려면 두 옵션을 늘린다. |
| `--dataset.fps` | 기본 30 Hz다. 지정한 양의 정수로 녹화하고 JSON과 NPZ에도 같은 시간 기준을 쓴다. |
| `--dataset.push_to_hub` | LeRobot 기본 `true`다. 녹화가 끝나면 `LeRobotDataset.push_to_hub`가 시각이 붙은 ID의 HF 저장소에 데이터셋 폴더(`resfit_meta/` 포함)를 올린다. 로컬에만 두려면 `false`다. |
| `--dataset.private` | LeRobot 기본 미지정이다. HF 계정 기본값을 따르므로 개인 계정은 공개다. 비공개는 `true`다. |
| `--play_sounds` | 기본 `true`다. 음성 안내를 끄려면 `false`를 지정한다. |
| `--dataset.no_stamp` | LeRobot처럼 새 녹화의 ID와 폴더에 날짜와 시간을 붙인다. `true`면 입력한 이름 그대로 쓴다. |

예전처럼 `$HOME/datasets` 아래에 저장하려면 매번 같은 `--dataset.root="$HOME/datasets/vlarl"`을 붙인다.

- `record_with_stages.py`는 로봇·텔레옵·카메라·지시문처럼 LeRobot이 모르는 프로젝트 값만 채우고 LeRobot의 `RecordConfig`로 한 번 해석한다. 나머지 기본값과 세션 시각, HF 업로드는 `lerobot_record.record()`가 그대로 처리한다. `--real`에서는 `--robot.*` 제어 방식과 안전 한계 옵션(속도·가속·토크·강성·감쇠·임피던스·최소 시간·램프·유지 시간·점프 임계·게인)을 거부한다(docs/08 §7). 동일한 설정을 녹화 루프와 별도 기록에 전달한다. `--robot.address`, `--robot.cameras` 등 명령행 설정은 YAML보다 우선한다.
- 프로젝트 학습용 시연은 30 Hz, 카메라 3개, 두 팔과 그리퍼, 정해진 작업 순서와 지시문을 사용한다. 다른 설정으로 녹화한 데이터의 학습 가능 여부는 §6의 검수 결과로 확인한다.
- 새 녹화는 LeRobot `DatasetRecordConfig.stamp_repo_id`로 ID에 `_YYYYMMDD_HHMMSS`가 한 번 붙는다. 폴더는 `$HF_LEROBOT_HOME/<repo_id>_YYYYMMDD_HHMMSS`이고, `--dataset.root`를 주면 그 끝에 같은 시각을 붙인다. HF 저장소 이름도 같다. JSON과 NPZ는 `<세션 폴더>/resfit_meta/`에 저장한다. 처음 나오는 `[stage] dataset=… meta=…`에서 실제 경로를 확인한다. 검수와 병합에 쓰는 JSON의 `repo_id`는 시각 없는 녹화 ID로 유지하고, `dataset_root`에는 폴더 이름만 남긴다. 이어 녹화는 시각이 붙은 ID와 `--resume=true`를 쓴다.
- **이어 녹화**: 특정 세션에 더 녹화하려면 `--resume=true`와 함께 그 세션 폴더(날짜 포함)를 `--dataset.root`로 준다. 이때는 날짜를 붙이지 않는다. 같은 세션에서 작업 문장은 바꿀 수 있다. FPS나 데이터 구조가 달라지면 새 세션을 만든다.
- 녹화 프로세스 안에서 아래 함수를 감싸고 종료 시 원래 함수를 복구한다. 래퍼는 기존 UPC 플러그인과의 호환을 위해 전송 전에 플러그인과 동일한 관절·그리퍼 제한을 적용한다. LeRobot `action`에는 이 목표 명령을 저장한다. 실제 관절 위치는 `observation.state`와 별도 기록에서 확인한다.

| 래핑 지점 | 목적 | 근거 |
|---|---|---|
| `lerobot_record.make_robot_from_config` → `RecordingRby1`(Rby1 서브클래스) | `get_observation`이 읽은 **같은 SDK state**에서 26축 position, velocity, torque, current, gravity, target_position을 잡는다. 추가 gRPC 호출이 없다 | `LRR/rby1.py:538`(get_state 1회), `:550`(`_read_ee_observation(obs, state)` 항상 호출), `SDK/python/robot_state.cpp:695-699,707` |
| `LeRobotDataset.add_frame / save_episode / clear_episode_buffer` | 프레임 인덱스 집계(lerobot과 동일 규칙), 에피소드별 JSON과 npz 저장, 재녹화 시 표시 폐기 | lerobot 0.5.1 `datasets/dataset_writer.py:179-180`(frame_index = buffer size, timestamp = frame_index/fps), `:130`(episode_index = total_episodes) |
| `lerobot_record.init_keyboard_listener` | 저장소에 포함된 LeRobot의 `TerminalKeyListener`(`third_party/lerobot/src/lerobot/utils/keyboard_input.py:181`) 하나로 입력을 읽고 `apply_recording_control`(`:153`)로 방향키를 처리한다. `Esc` 단독은 무시한다 | LeRobot 0.6.2의 터미널 리스너와 키 입력 충돌 방지 |
| `lerobot_record.record_loop` | 리셋과 녹화 구분, 시간 초과 판정, 빈 에피소드 저장 방지 | 녹화 호출에는 `dataset`이 있다 |

- **record 루프 확인**: lerobot 0.5.1, 0.6.1, 0.7.1의 `scripts/lerobot_record.py`가 모두 같은 구조다. 순서는 `record_loop`(프레임마다 `get_observation` 1회 → `add_frame`), 리셋 `record_loop`(dataset 없음), 재녹화면 `clear_episode_buffer`, 아니면 `save_episode`다. 세 버전 모두 위 이름들을 `lerobot_record` 모듈로 import한다.
  - 플러그인(`lerobot-async-rby1`)이 쓰는 import(`lerobot.types`, `lerobot.utils.feature_utils`)로 보면 UPC의 lerobot은 0.5.1과 0.6.0 사이의 git 버전으로 추정된다. [추정] 정확한 버전은 파일럿 P0에서 확인한다.
  - 래퍼는 시작할 때 위 이름들이 있는지 검사하고, 없으면 녹화를 시작하지 않는다.
- `Recording episode 0`이 첫 시연의 시작 신호다. `Reset the environment`에서 다음 시연을 준비한다. 장비 준비·저장 중에는 `q`만 받으며 방향키를 다음 녹화에 전달하지 않는다.

| 키 | 동작 |
|---|---|
| `a` | 정렬 시작 = 지금까지 저장된 마지막 프레임. 다시 누르면 덮어쓰고 알린다. 리셋 중 또는 마지막 프레임 후 0.5초 이상 지났으면 무시한다. 실장비 정렬 전용 모드에서는 이 키 이후 저장되는 첫 프레임을 0으로 둔다 |
| `1` / `0` | 현재 녹화를 성공 / 실패로 끝낸다. 성공에는 정렬 시작 프레임과 후속 관측이 필요하다 |
| `→` / `n` | 현재 녹화 또는 리셋을 끝낸다. 성공 판정은 `1`로만 기록한다 |
| `←` / `r` | 저장 전 현재 시연과 표시를 버리고 재녹화한다 |
| `q` | 녹화 세션을 중단한다. 녹화 중에 누르면 그 에피소드는 `aborted`다. 판정(`1`/`0`/시간 초과) 뒤 리셋 구간에서 누르면 판정을 유지한 채 저장하고 끝낸다. `Esc` 단독 입력은 무시한다(ssh에서 쪼개진 방향키의 ESC 바이트로 녹화가 끊기지 않게 한다) |

- 전체 모드에서 `a` 없이 저장된 에피소드는 **저장 직후 경고**(벨 포함)를 띄우고, 세션이 끝날 때 목록을 다시 출력한다.
- 실장비 정렬 전용 모드는 `a` 입력 전에도 텔레옵으로 로봇을 조작한다. 이 준비 구간은 저장하지 않는다. 준비 시간도 `episode_time_s`에 포함된다. 리셋 구간이라면 `→`로 리셋을 마친 뒤 다음 녹화에서 `a`를 누른다. 모의 정렬 전용 모드만 첫 프레임을 자동 저장한다.
- `a`를 누르기 전에 정렬 전용 녹화를 끝내 저장할 프레임이 없으면 세션을 종료한다. 빈 데이터셋 폴더가 생겼으면 다음 세션은 다른 빈 경로에 시작한다.
- `q`만 녹화 중단 키다. 로봇 비상정지는 장비 절차를 따른다.
- 시작 전에 거부하는 경우
  - FPS나 개수가 양의 정수가 아니거나 녹화 시간이 0 이하이거나 리셋 시간이 음수인 경우
  - 날짜가 붙은 세션 폴더가 이미 있을 때(같은 초에 두 번 시작한 경우). 1초 뒤 다시 실행한다
  - 장비 선택 누락, 중복되거나 알 수 없는 옵션, 등록되지 않은 로봇 또는 리더암 종류
  - `--real`과 `--mock`을 섞거나 예전 장비 선택 옵션과 중복 지정한 경우. 예전 명령의 `--stage.mock=false --stage.confirm_real=true` 또는 `--stage.mock=true`도 계속 쓸 수 있다.
  - 실장비용 터미널이 없거나 RB-Y1에서 지정한 RealSense 장치를 찾지 못한 경우. RB-Y1은 실제 모델과 버전이 Model M 1.2인지 확인한다.
  - 모의 데이터와 실제 데이터를 섞어 이어 녹화하는 경우, 기존 데이터와 별도 기록의 에피소드 수가 다른 경우

### 3-2. 기존 mock 검증 결과 (2026-12-14, [개발PC], lerobot 0.5.1, 로봇 미접속)

| 항목 | 결과 |
|---|---|
| 데이터셋 | v3.0, `robot_type=rby1`. feature는 `action`, `observation.state`, `observation.images.{front,left,right}` 등 표준 구성 |
| 프레임 정합 | 5 에피소드 모두 parquet = npz = JSON 프레임 수. `frame_index`와 `timestamp`가 완전히 같음 |
| 호출 빈도 | `get_observation`이 녹화 프레임마다 정확히 1회 |
| 실측 fps | 29.9 Hz, 최대 간격 34 ms |
| 당시 키 | 정렬 표시 및 재녹화 동작. 리셋 구간 `a` 거부, 재녹화 시 표시 폐기, `a` 누락 경고, 정렬 전용 자동 0, `--resume` 이어 녹화(에피소드 3, 4) |
| 입력 검증 | 기존 폴더, 지시문 불일치, 빈 시리얼을 모두 거부 |

- 통합 후 LeRobot 0.6.2 모의 재검증에서 10프레임째 `q`는 중단, 30프레임 제한시간 경과는 시간 초과로 저장됐다. 준비 9프레임을 제외한 정렬 전용 시험에서 저장된 11프레임은 0부터 시작했고 Parquet과 NPZ 시간축이 같았다.
- 실로봇에서는 카메라 3대, 그리퍼 버스, 영상 인코딩 부하로 fps가 달라질 수 있다 → 파일럿 P2에서 확인한다.

## 4. 세션 내부의 에피소드 메타데이터

새 시연은 `<세션 폴더>/resfit_meta/`에 저장한다. `merge_sessions`가 합친 데이터셋도 `<출력>/resfit_meta/`에 번호를 다시 매긴 사본을 둔다(§6).
원본 v3 세션 폴더를 통째로 보존한다. 변환기는 검수 통과분을 새 경로에 쓴다.

| 파일 | 내용 |
|---|---|
| `episodes/episode_NNNNNN.json` | **`episode_index`, `align_start_frame`, `outcome`, `success`, `mock`, `note`** + robot_model, robot_version, demo_type, align_start_source(key/auto/manual), num_frames, fps, task, insert_hand, 시작/끝 시각, 키 로그, lerobot 버전, git rev |
| `torque/episode_NNNNNN.npz` | 프레임별 `frame_index`, `dataset_timestamp`(= frame_index/fps, 데이터셋과 같음), `add_frame_wall_time`, `obs_wall_time`, `state_time`(로봇 시계), `obs_count`, 26축 `position`, `velocity`, `torque`, `current`, `gravity`, `target_position`, `right_arm_idx`(10~16), `left_arm_idx`(17~23) |
| `pilot_report.json` | §7 분석 결과 |

- `outcome`은 미판정 `unreviewed`, 성공 `success`, 실패 `failure`, 시간 초과 `timeout`, 중단 `aborted` 중 하나다. 성공을 명시한 경우에만 `success=true`로 저장한다.
- 마지막 에피소드도 영상으로 확인한 뒤 `python -m rby1_resfit.data.edit_stage_meta --meta-dir <dir> --episode N --success true`로 확정할 수 있다. 전체 시연의 경계 수정은 `--align-start-frame F`, 메모는 `--note "내용"`을 쓴다. 판정 전에 `q`로 세션을 끝내 `aborted`가 된 시연도 영상으로 완전 체결을 확인했으면 같은 명령으로 판정을 남긴다. 이때 `outcome_source=manual`이 기록되고 검수는 이 판정을 따른다. 시간 초과는 변경할 수 없다.

## 5. 품질 검수 (그날 수집분은 그날 검수)

| 검사 | 기준 | 처리 |
|---|---|---|
| 프레임 정합 | JSON `num_frames` = npz 길이 = 데이터셋 에피소드 길이 | 다르면 그 에피소드 제외 후 원인 조사 |
| 실측 fps | `pilot_report` 1번: 중앙 fps ≥ 29.5, 1.5배 간격 초과 프레임 < 1% | 벗어나면 `qa_episodes`가 채택한 에피소드에 `timing_warning`을 남긴다(제외하지 않음). 영상의 끊김을 확인하고 반복되면 UPC 부하를 점검한다 |
| 정렬 시작 | 전체 모드 에피소드는 모두 `align_start_frame`이 있다 | 없으면 영상을 보고 `edit_stage_meta --align-start-frame`(source=manual) 또는 제외 |
| 영상 | 검은 프레임이나 정지 프레임이 없다. 왼손 손목 카메라에 커넥터가 보인다 | 재녹화 |
| 그리퍼 | 핸드투핸드 구간에서 `left_gripper_0` 닫힘, `right_gripper_0` 열림이 분명하다 | g_close/g_open 분포 추정에 사용 |
| 키 경계와 자동 규칙 | 자동 규칙(`docs/04` §2-1)으로 계산한 경계와 키 경계의 차이가 15프레임 이하. T_port 캘리브레이션 후 계산할 수 있다 | 넘으면 영상 확인 후 채택값과 사유를 note에 기록. 자동 경계와의 대조는 캘리브레이션 후 별도 확인한다 |
| 성공 | 실제 녹화, `outcome=success`, `success=true` | §6에서 `rby1_resfit.data.qa_episodes`로 채택 내역 확인 |

## 6. 성공 시연 검수와 LeRobot v3 → v2.1 변환

GPU 서버에서 `~/rb`로 이동한 뒤 실행한다. 이 PC에서 작업할 때는 실제 저장소 경로를 사용한다. 변환 환경은 Python 3.10 이상, NumPy, PyArrow와 libx264를 포함한 PyAV가 필요하다. 녹화 환경에 이미 설치돼 있다면 그대로 쓴다. 독립된 환경에서는 `python -m pip install ./third_party/lerobot_conversion`으로 의존성을 설치한다.

원본 v3의 `resfit_meta/`를 먼저 찾고, 없으면 기존 `<원본>_resfit_meta/`를 자동으로 읽는다. 구형 세션에 이어 녹화할 때도 원래 위치를 유지한다. 따로 보관했다면 단일 세션 검수와 변환에 같은 `--meta-dir`를 지정한다. 녹화 ID와 원본 폴더 이름을 바꿀 필요가 없다. 출력 경로의 끝은 파일럿이면 `local/rby1_connector_pilot_v21`, 본 수집이면 `local/rby1_connector_insertion_v21`이다.

**세션 합치기**: 녹화 세션마다 폴더가 따로 생기므로(§3-1) 먼저 하나로 합친다. 이후 검수, 지시문 통일, 변환, RL 사전 계산(`precompute_base_actions --root`)은 합친 폴더 하나에 한 번씩 실행한다. `merge_sessions`는 v3 데이터를 LeRobot 공식 병합 함수 `merge_datasets`(`third_party/lerobot/src/lerobot/datasets/dataset_tools.py:271`)로 합친다. 이 함수는 `lerobot-edit-dataset --operation.type merge`가 쓰는 것과 같다(`scripts/lerobot_edit_dataset.py:487-529`). 별도 기록(JSON·NPZ)도 같은 순서로 번호를 다시 매겨 `<출력>/resfit_meta`에 복사한다.
- LeRobot이 필요하다. 저장소 루트에서 `source ./env.sh`를 먼저 실행하면 저장소의 LeRobot 0.6.2(`third_party/lerobot`)를 쓴다.
- 에피소드 번호는 `--sources`에 적은 순서를 따른다. 아래 glob은 날짜순이다. 날짜 꼬리가 정확히 `_8자리_6자리`인 폴더만 고르므로 `_resfit_meta` 폴더는 섞이지 않는다. 날짜 없는 예전 폴더도 `--sources`에 넣을 수 있다.
- 병합본의 JSON에는 처음 수집한 `source_repo_id`, `source_dataset_root`(폴더 이름), `source_episode_index`를 남긴다. `--push_to_hub 소유자/이름`을 붙이면 병합본을 LeRobot `push_to_hub`로 올린다(`lerobot-edit-dataset … --push_to_hub true`와 같은 함수). HF에 있는 세션은 먼저 `hf download <ID> --repo-type dataset --local-dir <폴더>`로 받아 `--sources`에 넣는다. JSON 또는 NPZ가 없는 에피소드는 `missing_sidecars`에 표시되며 검수에서 제외된다. 이미 있는 출력 경로는 덮어쓰지 않는다.
- **예전 ID가 다른 세션**은 아래처럼 목적을 명시한다. 두 폴더가 실제로 같은 조건의 파일럿인 경우만 이 예시를 사용한다. 예비 판과 최종 판, 파일럿과 본 수집은 분리한다. 사용자 지정 ID만으로는 판의 종류를 알 수 없다. 표준 파일럿과 본 수집 ID는 서로 섞거나 바꿀 수 없다.

```bash
source ./env.sh
raw="$HOME/datasets/vlarl_pilot_merged"
python -m rby1_resfit.data.merge_sessions \
  --sources "$HOME/datasets/vlarl" "$HOME/datasets/vlarl_3" \
  --repo-id local/rby1_connector_pilot --output "$raw"
python -m rby1_resfit.data.qa_episodes --source "$raw"
```

**기존 세션 하나만 쓰는 경우** 병합을 생략하고 `raw="$HOME/datasets/vlarl_3"`처럼 실제 경로를 지정한다. `python -m rby1_resfit.data.qa_episodes --source "$raw"` 결과의 `accepted_ids`와 `excluded`를 영상과 대조한다. 옛 지시문으로 녹화한 시연은 실제로 왼손으로 집어 오른손에 건넨 뒤 다시 왼손으로 잡고 삽입했을 때만 `--task-order final`로 표시한다. 원본을 유지하려면 병합본이나 별도의 메타데이터 사본에 표시한다.

파일럿으로 확인한 데이터는 다음처럼 변환한다. 기존 출력이 있으면 새 상위 폴더를 지정한다.

```bash
export HF_LEROBOT_HOME="$HOME/rb_data/approved"
python -m third_party.lerobot_conversion.convert_v3_to_v2 \
  --source "$raw" --destination "$HF_LEROBOT_HOME/local/rby1_connector_pilot_v21"
```

`resfit_selection.json`의 `source_repo_id`는 OpenPI가 확인하는 표준 ID다. `recording_repo_ids`와 `mapping`의 `recording_repo_id`, `recording_session`, `recording_episode`에서 실제 수집 출처를 찾는다.

**본 수집 세션 병합 및 변환**

```bash
set -e
export HF_LEROBOT_HOME="$HOME/rb_data/approved"
python -m rby1_resfit.data.merge_sessions \
  --sources "$HOME"/rb_data/rby1_connector_insertion_????????_?????? \
  --output "$HOME/rb_data/rby1_connector_insertion_merged_$(date +%Y%m%d)"
raw="$HOME/rb_data/rby1_connector_insertion_merged_$(date +%Y%m%d)"
python -m rby1_resfit.data.qa_episodes --source "$raw"
python -m third_party.lerobot_conversion.convert_v3_to_v2 \
  --source "$raw" --destination "$HF_LEROBOT_HOME/local/rby1_connector_insertion_v21"
```

- `qa_episodes`는 왼손 삽입, Model M 1.2, 실제 녹화, 명시적 성공, 유효한 정렬 구간과 다음 관측을 확인한다. 16개 관절·그리퍼 순서와 카메라 3개를 검사한다. Parquet과 별도 JSON·NPZ의 길이, 시간, 14개 관절 위치를 대조한다. 실제 프레임 간격은 기준(중앙 ≥ 29.5 Hz, 1.5배 간격 < 1%)을 벗어나면 `timing_warning`으로만 남긴다. UPC 녹화 루프는 29.4~29.6 Hz라 엄격 기준이면 정상 시연 대부분이 빠진다(ADR-051). 기존 기본 성공 표시만 있는 기록과 모의·실패·중단·시간 초과·미판정 시연은 제외한다. 중단 시연은 `edit_stage_meta`로 판정한 경우만 채택한다.
- 출력의 `accepted_ids`와 `excluded`를 §5의 영상 검수 결과와 대조한다. 영상 내용과 체결 성공 판정은 작업자가 확인한다. 채택 0건, 파일 불일치로 변환 중단, 검수 결과 불일치 시 학습을 진행하지 않는다.
- 변환기도 검수를 다시 수행한다. 원본 v3와 별도 기록은 그대로 보존한다. 새 v2.1 폴더에 연속된 에피소드·프레임 번호, 개별 영상과 선택된 시연의 통계를 쓴다. 영상은 PyAV로 정확한 프레임을 잘라 H.264 CRF 0으로 저장하므로 여유 공간을 확인한다.
- **지시문 통일(ADR-042)**: 별도 JSON의 `task`가 `task_prompt`이거나 `legacy_task_prompts` 중 하나면 받는다. 그 밖의 지시문은 제외 사유 `task prompt is neither ...`로 제외한다. 옛 지시문 에피소드는 `edit_stage_meta --task-order final|legacy`로 실제 동작 순서를 기록해야 하고, `final`만 받는다(ADR-044). 검수 출력과 `resfit_selection.json`의 `episodes`에 에피소드마다 상태, 녹화 지시문, `task_order`, 지시문 처리, 제외 사유가 남는다. 받은 시연은 검수 결과에서 `task`를 최종 지시문으로 바꾸고 원래 값을 `recorded_task`에 둔다. 그래서 변환기의 `meta/tasks.jsonl`·`episodes.jsonl`과 RL 사전 계산은 최종 지시문을 쓰고, `meta/resfit_selection.json`의 `recorded_tasks`(원래 지시문별 개수)에 원래 지시문이 남는다. 원본 v3와 별도 JSON은 바꾸지 않는다.
- 지시문이 섞인 v3도 바로 변환할 수 있다. 원래 프레임의 `task_index`와 지시문을 대조한 뒤 검수 통과분만 최종 지시문 하나와 `task_index=0`으로 내보낸다. `unify_task`는 단일 지시문의 v3 사본이 필요한 경우에 쓴다. `task_order=legacy`는 문장과 관계없이 제외한다. 최종 문장과 옛 순서가 충돌하면 검수 결과에 사유가 남는다.
- 출력의 `meta/resfit_selection.json`은 원본 ID와 새 ID, 프레임 수, 제외 사유와 Parquet SHA-256을 담는다. OpenPI는 정규화와 학습 때 이 목록과 파일을 대조한다. RL 사전 계산은 **원본 v3와 해당 별도 기록**을 읽어 같은 검수 기준을 적용한다. 온라인 RL의 실패 전이는 별도로 유지한다.
- 기존 출력·백업·원본을 이동하거나 지우지 않는다. 재변환할 때는 새로운 상위 경로를 `HF_LEROBOT_HOME`으로 지정하고 기존 결과를 보존한다. 학습 통계와 실험 경로는 `docs/06` §2를 따른다.

## 7. 파일럿 녹화 체크리스트 (파일럿 5개, 12/15 본 수집 전)

파일럿은 별도 데이터셋 `local/rby1_connector_pilot`에 녹화한다. 구성은 전체 모드 4개 + 정렬 전용 1개다.

| # | 확인 항목 | 방법 | 통과 기준 | 결과 기록 |
|---|---|---|---|---|
| P0 | 설치 버전과 래핑 지점 | §7-1 명령 | lerobot 버전이 출력된다. `_read_ee_observation(obs, state)` 행이 보인다. UPC에서 mock 녹화 1개가 성공한다 | worklog |
| P1 | **`--dataset.root` 의미** [미확인 해소] | 파일럿 후 `ls -d $HF_LEROBOT_HOME/local/rby1_connector_pilot_????????_??????/meta/info.json` | root가 데이터셋 폴더 자체다(lerobot 0.5.1 `datasets/dataset_metadata.py:619`). 세션마다 위 파일이 바로 있다 | 이 표 |
| P2 | **실측 fps, 프레임 드롭** | `pilot_report` 1번. 녹화 로그에 `Record loop is running slower` 경고가 있는지 | 중앙 fps ≥ 29.5, 1.5배 간격 초과 0~1%, 경고 없음 | `docs/03` §4 |
| P3 | **`get_observation` 호출 빈도** [미확인 해소] | `pilot_report` 1번 `obs_calls_per_frame` | `[1]`(녹화 프레임당 1회) | 이 표 |
| P4 | **손목 카메라 회전 CLI 표기** [미확인 해소] | 녹화 시작 로그의 config 출력에서 `rotation`, `pilot_report --frames-out` PNG의 방향 | `rotation: ROTATE_90`으로 파싱되고, 영상이 똑바로 선 방향(480×640)이다 | 이 표 |
| P5 | **터미널 키 조작** | ssh 터미널에서 모의 녹화 | `a`, `1`, `0`, `→`, `←`, `q`가 한 번씩만 적용되고, `Esc` 단독은 무시된다 | 이 표 |
| P6 | **정렬 시작 JSON과 영상 프레임 일치** | `pilot_report --frames-out`이 정렬 프레임 −15/0/+15의 left, front PNG를 만든다 | 0번 PNG에서 핸드오버가 끝났고(오른손 놓음, 왼손 쥠) 포트 앞이다. 어긋남 ≤ 15프레임 | 이 표, 어긋나면 키 누르는 시점을 보조자와 다시 맞춘다 |
| P7 | **삽입 구간 토크·전류 분포** | `pilot_report` 3번(관절별 p50/p99/p99.9/max, 자유공간과 삽입 구간) | 후보 τ_th, i_th와 자유공간 잡음 대비 여유가 계산된다 | `docs/08` §4 표 "파일럿 후보" |
| P8 | 손 B EE 속도 | `pilot_report` 4번 | 후보 v_port가 계산된다 | `docs/08` §4 표 |
| P9 | 저장 시간 | 녹화 로그에서 에피소드 끝과 다음 녹화 시작 사이 시간 | 리셋 시간 안에 끝난다. 길면 `--dataset.streaming_encoding=true` 검토 [미확인: 설치 버전 지원 여부] | worklog |
| P10 | 시계 차이 | `pilot_report` `state_lag_ms_median` | UPC와 로봇 시계 차이 참고용. 속도는 연속된 `state_time`의 차이로 계산한다. 시계 역전 시 후보 계산에서 제외한다 | worklog |

### 7-1. 파일럿 명령 (순서대로)

**[UPC]** `cd ~/rby1-vla-rl` — P0 버전과 래핑 지점 확인(로봇 미접속)
```bash
source ./env.sh
export HF_LEROBOT_HOME="$HOME/.cache/huggingface/lerobot"
python -c "import importlib.metadata as m; print('lerobot', m.version('lerobot'), 'rby1-sdk', m.version('rby1-sdk'))"
python -c "import lerobot_robot_rby1.rby1 as r; print(r.__file__)" | xargs grep -n "_read_ee_observation(obs, state)\|state = self._robot.get_state()"
python -c "import yaml, numpy; print('yaml ok')"
```

**[UPC]** `cd ~/rby1-vla-rl` — P0 mock 녹화 1개(로봇 미접속, 키 `a` → `1`로 확인)
```bash
mock_dir=$(mktemp -d)
./rby1-record --mock --dataset.repo_id=local/resfit_mock --dataset.root="$mock_dir/trial" \
  --dataset.num_episodes=1 --dataset.episode_time_s=10
echo "$mock_dir"
```

**[UPC]** `cd ~/rby1-vla-rl` — 파일럿 전체 모드 4개(**사용자 실행, 로봇이 움직인다**)
```bash
mkdir -p ~/rb_logs
./rby1-record --real --dataset.repo_id=local/rby1_connector_pilot --dataset.num_episodes=4 \
  --dataset.episode_time_s=120 --dataset.reset_time_s=120 \
  2>&1 | tee ~/rb_logs/pilot_full_$(date +%m%d_%H%M).log
# 위 명령의 [stage] dataset= 에 나온 실제 경로를 붙여 넣는다. meta= 뒤의 경로는 제외한다.
read -r -p '파일럿 세션 경로 > ' pilot
```
- 아래 명령은 같은 터미널에서 파일럿 세션에 이어 녹화한다. 새 터미널에서는 `source ./env.sh`를 실행하고 위 `read`로 경로를 다시 지정한다.

**[UPC]** `cd ~/rby1-vla-rl` — 파일럿 정렬 전용 1개(**사용자 실행**)
```bash
./rby1-record --real --stage.mode=align_only --dataset.repo_id=local/rby1_connector_pilot \
  --resume=true --dataset.root="$pilot" --dataset.num_episodes=1 --dataset.reset_time_s=120 \
  2>&1 | tee ~/rb_logs/pilot_align_$(date +%m%d_%H%M).log
```
- `tee`로 남긴 로그에서 P4, P5, P9를 본다. `mkdir -p ~/rb_logs`를 먼저 한다.

**[UPC]** 선택 사항인 빈 그리퍼 닫힘 시연 1개는 g_empty 후보용이다. 커넥터 없이 왼손 그리퍼를 2초 이상 닫고 `0`으로 끝낸다. `n`은 `→`와 같으므로 메모는 저장 후 남긴다.
```bash
./rby1-record --real --dataset.repo_id=local/rby1_connector_pilot --resume=true \
  --dataset.root="$pilot" --dataset.num_episodes=1 --dataset.episode_time_s=30 \
  2>&1 | tee ~/rb_logs/pilot_empty_$(date +%m%d_%H%M).log
# 실제로 저장된 에피소드 번호가 5인지 확인한 뒤 실행한다.
python -m rby1_resfit.data.edit_stage_meta --source "$pilot" --episode 5 --note "empty close"
```

**[UPC]** `cd ~/rby1-vla-rl` — 파일럿 분석(로봇 미접속). `--port`는 포트 보정 파일(`docs/04` §2-2)이고, 빈 그리퍼 에피소드를 녹화하지 않았으면 `--empty-episodes`를 뺀다
```bash
python -m rby1_resfit.tools.pilot_report --dataset-root "$pilot" \
  --repo-id local/rby1_connector_pilot --frames-out ~/rb_logs/pilot_frames \
  --port ./calib/port.npz --empty-episodes 5
ls "$pilot/meta/info.json"
```
- 출력 끝의 `safety.yaml candidates` 블록은 `configs/safety.yaml`과 같은 키 이름이다. 승인값이 아니다(`docs/08` §4, §7). `align_start_angle`은 정렬 시작 때 손목 각도 오차 분포로, 12/18 F3 원인 분류의 기준선이다.
- `pilot_report.json`에서 `qa_approved_ids`와 `excluded`를 먼저 확인한다. 모의·실패·미판정 시연은 시간과 영상 진단만 가능하다. 임계 후보는 검수를 통과한 실장비 시연과 Model M 1.2 URDF가 있을 때만 생성하며 장비 설정으로 자동 적용하지 않는다.
- PNG(`~/rb_logs/pilot_frames`)는 [개발PC]로 가져와서 본다(§9).

**본 수집**은 파일럿과 별도 ID를 사용한다. 아래 두 명령은 각각 새 세션을 만든다. 두 세션을 §6에서 합친다. 실장비가 움직이므로 각 모드의 준비를 마친 후 해당 명령만 실행한다.

```bash
./rby1-record --real --dataset.repo_id=local/rby1_connector_insertion --dataset.num_episodes=80 --dataset.episode_time_s=120 --dataset.reset_time_s=120
```

```bash
./rby1-record --real --stage.mode=align_only --dataset.repo_id=local/rby1_connector_insertion --dataset.num_episodes=20 --dataset.reset_time_s=120
```

## 8. 파일럿 전용 데이터로 π0.5 학습 경로 점검

GPU 서버에서 §9로 받은 파일럿만 사용한다. §6과 같은 변환 환경에서 `~/rb`로 이동해 다음을 실행한다. 기존 출력이 있으면 새 상위 경로와 실험 이름을 사용한다.

```bash
set -e
export HF_LEROBOT_HOME="$HOME/rb_data/approved"
python -m rby1_resfit.data.merge_sessions \
  --sources "$HOME"/rb_data/rby1_connector_pilot_????????_?????? \
  --output "$HOME/rb_data/rby1_connector_pilot_merged_$(date +%Y%m%d)"
raw="$HOME/rb_data/rby1_connector_pilot_merged_$(date +%Y%m%d)"
python -m rby1_resfit.data.qa_episodes --source "$raw"
python -m third_party.lerobot_conversion.convert_v3_to_v2 \
  --source "$raw" --destination "$HF_LEROBOT_HOME/local/rby1_connector_pilot_v21"
```

검수 결과를 확인하고 OpenPI 학습 환경에서 아래 명령을 실행한다. 전체 FT 설정은 `pi05_rby1_connector_pilot`, LoRA는 `pi05_rby1_connector_pilot_lora`다. 파일럿 두 설정 모두 30스텝이며 실험 경로와 정규화 통계도 본 학습과 분리된다. 필요한 GPU 메모리를 확인한 뒤 실행할 설정을 고른다.

```bash
set -e
cd ~/rb/rby1-openpi
export HF_LEROBOT_HOME="$HOME/rb_data/approved"
cfg=pi05_rby1_connector_pilot_lora
uv run scripts/compute_norm_stats.py --config-name "$cfg"
WANDB_MODE=disabled uv run scripts/train.py "$cfg" --exp-name=pilot_v1
```

| 확인 항목 | 통과 기준 |
|---|---|
| 선정·변환 | `meta/resfit_selection.json`의 채택 수와 ID가 검수 결과와 같고, `meta/info.json`의 버전은 v2.1이다 |
| 정규화 | `assets/$cfg/local/rby1_connector_pilot_v21/`에 `norm_stats.json`과 `resfit_selection.sha256`이 있다. 상태와 행동 통계가 유한하다 |
| 학습 | 채택 에피소드·프레임 수가 정규화 때와 같다. 3개 영상, 상태·행동 패딩, 40스텝 예측, π0.5 가중치와 해당 시 LoRA 초기화를 확인한다. loss와 grad_norm이 유한하다 |
| 보존 | `checkpoints/$cfg/pilot_v1`과 통계를 남긴다. 본 데이터·백업·학습 통계는 변경되지 않는다 |

## 9. 머신 간 동기화 (rsync)

`UPC`와 `GPU` 환경변수에 각 PC의 SSH 별칭을 지정한다. 명령을 실행하는 PC에 `~/rb` 경로가 없으면 실제 저장소에서 실행한다. 아래 예시는 대상 PC의 저장소를 `~/rb`로 가정한다. 기존 변경분이 있으면 먼저 별도 보존하고 동기화 전에 `rsync`의 `--dry-run`으로 전송 범위를 확인한다.

**개발 PC에서 UPC로 수집 코드를 전송하는 경우** 기존 로컬 변경을 먼저 확인한다. 같은 커밋을 UPC에서 체크아웃한 경우 아래 전송은 생략한다. UPC의 `robot.yaml`을 덮어쓰지 않도록 전송에서 제외한다. 첫 설치 시 UPC에서 저장소를 클론하고, 이후 기본 설정이 바뀌면 UPC의 시리얼을 보존하면서 변경 사항을 반영한다.

```bash
set -eu
ssh "$UPC" 'mkdir -p ~/rby1-vla-rl ~/rb_logs'
git ls-files -z -- env.sh rby1-record rby1_resfit rby1-lerobot third_party/lerobot third_party/lerobot_conversion \
  ':(exclude)rby1_resfit/configs/robot.yaml' |
  rsync -av --from0 --files-from=- ./ "$UPC:~/rby1-vla-rl/"
```

UPC에 설치된 플러그인이 이 저장소 사본과 같은 코드인지 P0에서 확인한다.

**개발 PC의 폴더에서 GPU 서버와 추론용 PC로 옮길 파일**

각 대상에 새 작업 폴더를 마련하고 `rby1-openpi/` 전체를 복사한다. 학습 설정과 검수 로더, 체크포인트 ID를 대조하는 추론 서버가 함께 들어 있다. 데이터 검수와 변환에는 `rby1_resfit/`과 `third_party/lerobot_conversion/`이 필요하다. 포트 보정 및 RL 버퍼를 계산할 PC에는 `rby1-sdk/`와 `third_party/lerobot/`도 복사한다. 기존 대상에 작업한 코드가 있다면 먼저 별도로 보존한다.

**HF를 사용하면** [세션별 업로드와 GPU 다운로드](recording_options.md#hugging-face-hub-업로드)를 따른다. GPU 서버에서 받은 세션에는 `resfit_meta/`가 포함되어 있어 아래 데이터 복사를 생략한다.

**UPC에서 GPU 서버로 직접 전송할 때** 새 세션은 아래처럼 폴더 전체를 복사한다. 구형 세션에는 옆에 있는 `<세션>_resfit_meta/`도 함께 전송한다. 본 데이터셋은 `pilot`을 `insertion`으로 바꾼다.

```bash
set -eu
rsync -av "$HF_LEROBOT_HOME"/local/rby1_connector_pilot_????????_?????? "$GPU:~/rb_data/"
```

**개발 PC에서 파일럿 보고서와 정렬 영상을 확인한다.**

```bash
set -eu
mkdir -p ~/rb_data
rsync -av "$UPC:~/rb_logs/" ~/rb_data/upc_logs/
rsync -av "$UPC:~/.cache/huggingface/lerobot/local/rby1_connector_pilot*" ~/rb_data/
```

GPU 서버에는 세션 내부의 `resfit_meta/`를 유지한다. 구형 세션을 직접 복사했으면 원본과 별도 기록을 나란히 둔다. OpenPI 학습용 출력은 §6처럼 별도 경로에 둔다.
