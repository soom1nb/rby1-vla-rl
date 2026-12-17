# RB-Y1 녹화 인자 안내

명령행에 지정한 값이 우선한다. 생략한 값은 프로젝트 설정과 LeRobot 기본값에서 가져온다. 실행 중 입력한 인자가 YAML 파일을 수정하지 않는다.

## 바로 쓰는 명령

```bash
cd ~/rby1-vla-rl
conda activate lerobot
./rby1-record --help
```

`./rby1-record`는 실행할 때 `env.sh`를 읽는다. `--real`과 `--mock`은 값 없이 쓴다. 다른 옵션은 `--이름=값` 형태로 한 번씩 쓴다. 참·거짓은 소문자 `true`, `false`를 사용한다.

### 장비 없이 10초 모의 녹화

```bash
./rby1-record --mock --dataset.repo_id=local/resfit_mock --dataset.num_episodes=1 --dataset.episode_time_s=10 \
  --dataset.push_to_hub=false
```

### 카메라 설정

실장비와 모의 녹화 모두 `rby1_resfit/configs/robot.yaml`을 기본으로 쓴다. 시작 로그의 `[stage] config=...`에서 선택한 경로를 확인한다. 기존 `robot.local.yaml`이 옆에 있어도 자동으로 읽지 않는다. 다른 파일은 `--stage.config=경로`로 지정한다. 개별 명령행 인자가 YAML보다 우선한다.

UPC의 `robot.yaml`에 실제 시리얼이 이미 있으면 아래 단계는 생략한다. 시리얼이 이전 파일에만 있으면 저장소 루트에서 한 번 옮긴다.

```bash
source ./env.sh
python -m rby1_resfit.tools.setup_cameras --from-config rby1_resfit/configs/robot.local.yaml
```

이 명령은 장비에 연결하지 않고 `front`, `left`, `right`의 시리얼만 기본 파일에 반영한다. 주소, 지시문, 초기 자세 등 다른 값은 그대로 둔다. 처음 설정할 때는 `--from-config`를 생략해 연결된 카메라의 시리얼을 위치별로 입력한다. `robot.yaml`은 Git 추적 파일이므로 시리얼을 커밋하지 않는다. 이 파일의 업데이트를 받기 전에는 UPC 설정을 별도로 백업한다.

### 전체 시연 녹화

실장비에서는 로봇과 그리퍼가 움직인다. 카메라를 설정한 `rby1_resfit/configs/robot.yaml`과 키를 입력할 수 있는 터미널이 필요하다. 아래는 기존에 사용한 100개, 녹화와 리셋 각 10,000초 상한을 유지한 예시다.

```bash
./rby1-record --real \
  --dataset.repo_id=rainbowrobotics/vlarl \
  --dataset.root="$HOME/datasets/vlarl" \
  --dataset.num_episodes=100 \
  --dataset.episode_time_s=10000 \
  --dataset.reset_time_s=10000
```

이 명령은 `$HOME/datasets/vlarl_YYYYMMDD_HHMMSS`에 저장하고, 끝나면 `rainbowrobotics/vlarl_YYYYMMDD_HHMMSS`로 올린다(아래 Hub 절). `[stage] dataset=… meta=…`는 경로 안내다. `Recording episode 0`이 나오면 첫 시연을 시작한다. 왼손 최초 파지 → 오른손 헤드 파지 → 왼손 재파지 → 오른쪽 손목 카메라 시야 확보 순으로 진행하고 왼손으로 포트 앞 미세 정렬을 시작할 때 `a`를 누른다. 완전 체결은 `1`, 실패는 `0`으로 끝낸다. `←`로 저장 전 다시 찍을 수 있다. `→`는 현재 구간 종료이며 성공으로 판정되지 않는다. `Reset the environment` 중 `→`로 리셋을 단축할 수 있다. 저장 중에는 `q`만 받는다. `q`는 세션 종료다.

### 같은 ID로 다시 실행하거나 이어서 녹화하기

공식 `lerobot-record`와 같다. 새로 녹화할 때마다 LeRobot이 `--dataset.repo_id` 뒤에 날짜와 시간을 붙인다(`DatasetRecordConfig.stamp_repo_id`). 예를 들어 `rainbowrobotics/vlarl`은 `rainbowrobotics/vlarl_YYYYMMDD_HHMMSS`가 되고, 로컬 폴더와 HF 저장소 이름이 모두 이 이름을 쓴다. `--dataset.root`를 직접 지정했으면 그 폴더 이름 끝에도 같은 시각을 붙인다. 같은 초에 폴더가 겹치면 덮어쓰지 않고 중단한다. `--dataset.no_stamp=true`면 시각을 붙이지 않는다.

```text
vlarl_YYYYMMDD_HHMMSS/
├── data/
├── meta/
├── videos/
└── resfit_meta/
    ├── episodes/episode_000000.json
    └── torque/episode_000000.npz
```

`resfit_meta/`는 데이터셋 폴더 안에 있으므로 백업, 서버 전송, HF 업로드·다운로드 때 함께 움직인다. 검수와 변환에는 `[stage] dataset=…`에 표시된 세션 폴더를 `--source`로 전달한다. 예전 세션은 내부 `resfit_meta/`가 없으면 바로 옆의 `<세션>_resfit_meta/`를 읽는다. 두 위치가 모두 있으면 내부 폴더를 우선하며 에피소드별로 섞지 않는다.

기존 세션에 추가하려면 `lerobot-record`처럼 `--resume=true`와 **시각이 붙은 ID**를 쓴다. 기본 위치(`$HF_LEROBOT_HOME/<ID>`)가 아닌 폴더에 녹화했다면 `--dataset.root`에 그 폴더를 그대로 준다. 이어 녹화는 시각을 다시 붙이지 않고, 업로드도 같은 HF 저장소로 간다. 아래 예시는 정렬 전용 시연 1개를 추가한다.

```bash
./rby1-record --real --dataset.repo_id=rainbowrobotics/vlarl_20261216_095800 --resume=true \
  --stage.mode=align_only --dataset.num_episodes=1 --dataset.episode_time_s=120
```

이어 녹화에는 v3.0, 같은 로봇·녹화 ID·FPS·실장비 여부와 호환되는 데이터 구조가 필요하다. RB-Y1의 기존 JSON과 NPZ는 모두 보관한다. 작업 문장은 같은 세션에서도 에피소드별로 지정할 수 있다.

### Hugging Face Hub 업로드와 다운로드

공식 `lerobot-record`와 같다. 기본값이 `--dataset.push_to_hub=true`이므로, 한 에피소드 이상 저장하고 세션을 마치면 LeRobot이 인코딩·저장과 장비 연결 해제를 마친 뒤 `LeRobotDataset.push_to_hub`로 위의 시각이 붙은 저장소에 올린다. UPC에서 먼저 `hf auth login`으로 쓰기 권한이 있는 계정에 로그인한다. 올리지 않으려면 `--dataset.push_to_hub=false`를 붙인다. 시작 로그의 `[stage] 녹화가 끝나면 LeRobot push_to_hub로 …`에서 목적지와 공개 범위를 확인한다.

- 공개 범위: `--dataset.private`을 생략하면 LeRobot 기본값(`None`)이라 HF 계정 기본값을 따른다. **개인 계정이면 공개 저장소가 된다.** 비공개로 올리려면 `--dataset.private=true`를 붙인다.
- 올라가는 내용: 데이터셋 폴더 전체(`images/` 제외)다. `resfit_meta/`의 판정·정렬 JSON과 토크·전류 NPZ도 함께 올라간다. JSON의 `dataset_root`에는 폴더 이름만 기록한다. 메모 `note`는 그대로 올라가므로 개인 정보를 적지 않는다. 이 방식 전에 녹화한 세션을 이어 녹화하면 이전 JSON의 `dataset_root`에 로컬 절대경로가 남아 있을 수 있으니 공개 업로드 전에 확인한다. 데이터셋 카드와 `v3.0` 태그는 LeRobot이 만든다. 카드의 **Visualize Dataset**으로 영상과 상태·행동을 볼 수 있다.
- `q`로 세션을 끝내려면 `1` 또는 `0`으로 판정한 뒤 `Reset the environment` 중에 누른다. 판정 전에 `q`를 누른 에피소드는 `aborted`로 저장된다. 영상으로 완전 체결을 확인했다면 `python -m rby1_resfit.data.edit_stage_meta --source <세션 폴더> --episode N --success true`로 판정을 기록한다(`outcome_source=manual`).
- 업로드가 실패해도 로컬 데이터는 그대로 남는다. 같은 LeRobot 함수로 다시 올린다.

```bash
cd ~/rby1-vla-rl && source ./env.sh
python -c 'import sys; from lerobot.datasets.lerobot_dataset import LeRobotDataset as D; D(sys.argv[1], root=sys.argv[2]).push_to_hub()' \
  USERNAME/vlarl_20261216_095800 "$HOME/.cache/huggingface/lerobot/USERNAME/vlarl_20261216_095800"
```

**여러 세션을 합쳐 올릴 때**는 [수집 안내 §6](05_data_collection.md)의 `merge_sessions`에 `--push_to_hub USERNAME/이름`을 붙인다. `lerobot-edit-dataset --operation.type merge … --push_to_hub true`와 같은 LeRobot 업로드다.

**GPU 서버에서 다운로드**할 때는 Hugging Face 공식 CLI를 쓴다. `resfit_meta/`까지 받는다.

```bash
hf download USERNAME/vlarl_20261216_095800 --repo-type dataset --local-dir "$HOME/rb_data/vlarl_20261216_095800"
```

예전 래퍼가 `sessions/<세션명>/` 아래에 올린 저장소는 `--include "sessions/<세션명>/*"`로 받은 뒤 `<받은 폴더>/sessions/<세션명>`을 세션 폴더로 쓴다. 예전 업로드에 들어 있는 `resfit_meta/session.json`은 검수·변환에서 쓰지 않는다. 받은 폴더를 [수집 안내 §6](05_data_collection.md)의 검수·병합·변환에 사용한다.

**이전 지시문을 정정해야 하는 경우**에는 모든 시연에서 왼손으로 삽입하고 오른쪽 손목 카메라로 관찰한 것이 확인된 경우에만 아래 명령으로 새 사본을 만든다. 서로 다른 동작이 섞여 있으면 일괄 확인하지 않는다. 원본을 유지하고, 새 사본의 과거 문구는 `original_task`에 둔다. 성공 여부 검수는 그대로 적용한다. 새로 녹화한 시연은 이 단계가 필요 없다.

```bash
python -m rby1_resfit.data.unify_task \
  --source "$HOME/rb_data/sessions/vlarl_real_20261216_163447" \
  --output "$HOME/rb_data/vlarl_real_20261216_163447" --confirm-current-task
```

### 프로젝트 학습 호환성

명령행 설정대로 녹화해도 프로젝트의 [검수 기준](05_data_collection.md)은 그대로다. 학습용은 RB-Y1, 30 Hz, 두 팔과 그리퍼, 전면·왼손·오른손 영상, 정해진 왼손 삽입 작업을 사용한다. 카메라 센서의 FPS는 카메라 설정으로, 녹화 주기는 `--dataset.fps`로 각각 설정한다. 다른 로봇은 해당 LeRobot 플러그인을 사용하며 RB-Y1 전용 토크 파일은 생성하지 않는다. `--mock`은 RB-Y1 모의 어댑터만 지원한다.

## 주요 인자와 기본값

### 기본 조작과 데이터 저장

| 인자 | 기본값 또는 선택지 | 의미 |
|---|---|---|
| `--real` | 장비 모드 선택 필수 | 실장비에 연결해 녹화한다. |
| `--mock` | 장비 모드 선택 필수 | 장비에 연결하지 않는다. 실수집용 표준 ID는 사용할 수 없다. |
| `--dataset.repo_id` | 필수 | `소유자/이름` 형식의 데이터셋 ID다. 새 녹화의 이름에는 `eval_` 접두사를 쓰지 않는다. |
| `--stage.mode` | `full` 또는 `align_only` | 기본은 전체 시연이다. 실장비 정렬 전용은 `a` 이후부터 저장하며 준비 시간도 제한에 포함된다. |
| `--dataset.root` | `$HF_LEROBOT_HOME/<시각이 붙은 repo_id>` | LeRobot과 같은 기본 위치다. 직접 지정하면 그 폴더 끝에 같은 시각을 붙인다. 일반적인 기본 상위 경로는 `~/.cache/huggingface/lerobot`이다. |
| `--dataset.num_episodes` | `50` | 이번 실행에서 저장할 개수다. 1 이상의 정수이며 이어 녹화 때도 추가 개수다. |
| `--dataset.episode_time_s` | `60` | 에피소드 최대 녹화 시간이다. 0보다 큰 초 단위 값이다. |
| `--dataset.reset_time_s` | `60` | 시연 사이에 수동으로 다음 시연을 준비할 시간이다. 0 이상이며 마지막 시연 뒤에는 생략한다. |
| `--resume` | `false` | `true`면 동일 세션에 이어 쓴다. |
| `--display_data` | `false` | `true`면 Rerun으로 카메라와 데이터를 시각화한다. |
| `--play_sounds` | `true` | 녹화 이벤트를 음성으로 안내한다. 끄려면 `--play_sounds=false`를 쓴다. Linux에서는 `spd-say`를 사용한다. |

### 장비와 프로젝트 설정

| 인자 | 기본값 또는 선택지 | 의미 |
|---|---|---|
| `--stage.config` | `rby1_resfit/configs/robot.yaml` | 실장비와 모의 녹화가 같은 기본 파일을 쓴다. 다른 YAML 파일을 직접 지정할 수 있다. |
| `--stage.meta_dir` | `<실제 세션 폴더>/resfit_meta` | 판정·정렬 JSON과 토크·전류 NPZ를 저장한다. 외부 경로를 지정하면 새 세션에는 데이터 폴더와 같은 시각 접미사를 붙인다. |
| `--stage.cameras` | `config` | `cli`를 쓸 때는 `--robot.cameras`도 지정한다. 일반적으로 `--robot.cameras`만 입력하면 된다. |
| `--robot.cameras` | YAML 카메라 목록 | 명령행 LeRobot 카메라 설정 객체로 전체 목록을 교체한다. |
| `--robot.type` | `rby1` | 등록된 로봇 종류다. 다른 종류는 해당 플러그인의 인자를 쓴다. |
| `--robot.address` | YAML의 `robot.address` | 이번 실행에 연결할 RB-Y1 주소다. |
| `--robot.id` | 미지정 | 같은 종류의 로봇을 구분하는 이름이다. |
| `--teleop.type` | `rby1_leader_arm` | 등록된 텔레오퍼레이터 종류다. |
| `--teleop.id` | 미지정 | 리더암을 구분하는 이름이다. |
| `--dataset.fps` | `30` | 초당 목표 프레임 수다. 양의 정수로 지정한다. |
| `--dataset.single_task` | YAML의 `task_prompt` | 직접 지정한 문장을 그대로 저장한다. |
| `--dataset.push_to_hub` | `true` (LeRobot) | 녹화 종료 시 LeRobot이 시각이 붙은 저장소로 올린다. 로컬에만 두려면 `false`다. |
| `--dataset.private` | 미지정 (LeRobot) | HF 계정 기본값을 따른다. 개인 계정은 공개다. 비공개는 `true`다. |
| `--dataset.tags` | 미지정 | Hub 태그 목록이다. 예를 들어 `--dataset.tags='["pilot"]'`로 지정한다. |
| `--dataset.no_stamp` | `false` | `true`면 LeRobot처럼 ID, 데이터 폴더, HF 저장소 이름에 시각을 붙이지 않는다. |
| `--dataset.video` | `true` | 영상 형식 저장 여부다. |
| `--stage.mock` | 구형 장비 선택 | `true`는 모의, `false`는 실장비다. |
| `--stage.confirm_real` | 구형 실장비 확인 | `--stage.mock=false`와 함께 `true`를 지정한다. |

짧은 장비 선택 옵션과 구형 옵션은 섞지 않는다. `--real`은 `--stage.mock=false --stage.confirm_real=true`와 같고, `--mock`은 `--stage.mock=true`와 같다.

### 영상 저장과 인코딩

| 인자 | 기본값 | 의미 |
|---|---|---|
| `--dataset.num_image_writer_processes` | `0` | PNG 저장 프로세스 수다. 0이면 스레드만 사용한다. |
| `--dataset.num_image_writer_threads_per_camera` | `4` | 카메라당 PNG 저장 스레드 수다. |
| `--dataset.video_encoding_batch_size` | `1` | 일반 녹화에서 몇 에피소드씩 모아 영상으로 인코딩할지 정한다. |
| `--dataset.streaming_encoding` | `false` | `true`면 수집 중에 영상을 인코딩한다. |
| `--dataset.encoder_queue_maxsize` | `30` | 스트리밍 인코딩 시 카메라별 버퍼의 최대 프레임 수다. |
| `--dataset.encoder_threads` | 자동 | 인코더 스레드 수를 지정한다. |
| `--dataset.rgb_encoder.vcodec` | `libsvtav1` | RGB 영상 코덱이다. `h264`, `hevc`, `auto` 등도 지정할 수 있다. 장비와 설치 환경에 따라 지원 범위가 다르다. |

`--help` 또는 `-h`로 요약을 본다. `--dataset.vcodec`은 `--dataset.rgb_encoder.vcodec`의 별칭이다. 두 이름을 동시에 쓰면 중복으로 처리한다. 표에 없는 LeRobot의 `robot.*`, `teleop.*`, `dataset.*` 세부 옵션도 선택한 플러그인과 설치 버전에서 지원하면 그대로 사용할 수 있다. 단 `--real`에서는 `--robot.*` 중 제어 방식(`action_mode`)과 속도·가속·토크·강성·감쇠·임피던스·최소 시간·램프·유지 시간·점프 임계·게인 옵션을 받지 않는다. 설정 파일 인자(`--robot.config_path` 등)는 모드와 상관없이 받지 않는다. 이 값들은 안전 파라미터라 승인 후 설정 파일로만 바꾼다([docs/08 §7](08_safety.md)).

## 기준 코드

- `rby1_resfit/data/record_with_stages.py`
- `third_party/lerobot/src/lerobot/configs/dataset.py`
- `third_party/lerobot/src/lerobot/configs/video.py`
- `third_party/lerobot/src/lerobot/scripts/lerobot_record.py`
