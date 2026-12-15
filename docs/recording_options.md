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
./rby1-record --mock --dataset.repo_id=local/resfit_mock --dataset.num_episodes=1 --dataset.episode_time_s=10
```

### 전체 시연 녹화

실장비에서는 로봇과 그리퍼가 움직인다. 카메라를 설정한 `rby1_resfit/configs/robot.local.yaml`과 키를 입력할 수 있는 터미널이 필요하다. 아래는 기존에 사용한 100개, 녹화와 리셋 각 10,000초 상한을 유지한 예시다.

```bash
./rby1-record --real \
  --dataset.repo_id=rainbowrobotics/vlarl \
  --dataset.root="$HOME/datasets/vlarl" \
  --dataset.num_episodes=100 \
  --dataset.episode_time_s=10000 \
  --dataset.reset_time_s=10000
```

`[stage] dataset=… meta=…`는 경로 안내다. `Recording episode 0`이 나오면 첫 시연을 시작한다. 왼손 최초 파지 → 오른손 헤드 파지 → 왼손 재파지 → 오른손 보드 지지 순으로 진행하고 왼손으로 포트 앞 미세 정렬을 시작할 때 `a`를 누른다. 완전 체결은 `1`, 실패는 `0`으로 끝낸다. `←`로 저장 전 다시 찍을 수 있다. `→`는 현재 구간 종료이며 성공으로 판정되지 않는다. `Reset the environment` 중 `→`로 리셋을 단축할 수 있다. 저장 중에는 `q`만 받는다. `q`는 세션 종료다.

### 같은 ID로 다시 실행하거나 이어서 녹화하기

같은 명령을 다시 실행하면 `vlarl_YYYYMMDD_HHMMSS`와 `vlarl_YYYYMMDD_HHMMSS_resfit_meta`가 생긴다. 이때 ID와 경로 접두사는 그대로 둔다. 같은 초에 폴더가 겹치면 덮어쓰지 않고 중단한다.

기존 세션에 추가하려면 `--resume=true`와 원래 `repo_id`, 로그에 표시된 실제 데이터 폴더를 사용한다. 아래 예시는 원래 ID가 `rainbowrobotics/vlarl`인 세션에 정렬 전용 시연 1개를 추가한다. `read`에서 날짜·시간이 포함된 실제 절대경로를 입력한다. 별도 메타데이터 폴더를 직접 지정했다면 `--stage.meta_dir`도 기존 경로로 지정한다.

```bash
read -r -p '기존 데이터 폴더 절대경로 > ' session
./rby1-record --real --dataset.repo_id=rainbowrobotics/vlarl \
  --resume=true --dataset.root="$session" --stage.mode=align_only \
  --dataset.num_episodes=1 --dataset.episode_time_s=120
```

이어 녹화에는 v3.0, 같은 로봇·ID·FPS·실장비 여부와 호환되는 데이터 구조가 필요하다. RB-Y1의 기존 JSON과 NPZ는 모두 보관한다. 작업 문장은 같은 세션에서도 에피소드별로 지정할 수 있다.

### Hugging Face Hub 업로드

기본은 로컬 저장이다. `--dataset.push_to_hub=true`를 명시하면 한 에피소드 이상 저장된 경우 녹화 종료 처리 중에 영상과 데이터를 올린다. 인증과 쓰기 권한이 필요하다. 새 비공개 데이터셋이 필요하면 다음 옵션을 녹화 명령에 추가한다.

`--dataset.push_to_hub=true --dataset.private=true`

`--dataset.private`는 새 데이터셋을 생성할 때 적용된다. 기존 저장소의 공개 여부를 전환하지 않는다. 업로드 대상은 `--dataset.repo_id`의 **정확한 ID**다. 로컬에 다른 날짜의 폴더가 생겨도 같은 ID의 Hub 파일은 갱신될 수 있다. 독립적인 세션을 합쳐 올리려면 수집 중에는 `false`를 유지하고 먼저 로컬에서 병합한다. 별도 `_resfit_meta`는 업로드 대상 밖에 있으므로 반드시 함께 보관한다.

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
| `--dataset.root` | `$HF_LEROBOT_HOME/<repo_id>` | 새 세션은 이 경로 끝에 시각을 붙인다. 일반적인 기본 상위 경로는 `~/.cache/huggingface/lerobot`이다. |
| `--dataset.num_episodes` | `50` | 이번 실행에서 저장할 개수다. 1 이상의 정수이며 이어 녹화 때도 추가 개수다. |
| `--dataset.episode_time_s` | `60` | 에피소드 최대 녹화 시간이다. 0보다 큰 초 단위 값이다. |
| `--dataset.reset_time_s` | `60` | 시연 사이에 수동으로 다음 시연을 준비할 시간이다. 0 이상이며 마지막 시연 뒤에는 생략한다. |
| `--resume` | `false` | `true`면 동일 세션에 이어 쓴다. |
| `--display_data` | `false` | `true`면 Rerun으로 카메라와 데이터를 시각화한다. |
| `--play_sounds` | `false` | `true`면 녹화 이벤트를 음성으로 안내한다. |

### 장비와 프로젝트 설정

| 인자 | 기본값 또는 선택지 | 의미 |
|---|---|---|
| `--stage.config` | 실장비 `robot.local.yaml`, 모의 `robot.yaml` | 기본 위치는 `rby1_resfit/configs/`다. 다른 YAML 파일을 지정할 수 있다. |
| `--stage.meta_dir` | `<실제 세션 폴더>_resfit_meta` | 판정·정렬 JSON과 토크·전류 NPZ를 저장한다. 직접 지정해도 새 세션이면 시각을 붙인다. |
| `--stage.cameras` | `config` | `cli`를 쓸 때는 `--robot.cameras`도 지정한다. 일반적으로 `--robot.cameras`만 입력하면 된다. |
| `--robot.cameras` | YAML 카메라 목록 | 명령행 LeRobot 카메라 설정 객체로 전체 목록을 교체한다. |
| `--robot.type` | `rby1` | 등록된 로봇 종류다. 다른 종류는 해당 플러그인의 인자를 쓴다. |
| `--robot.address` | YAML의 `robot.address` | 이번 실행에 연결할 RB-Y1 주소다. |
| `--robot.id` | 미지정 | 같은 종류의 로봇을 구분하는 이름이다. |
| `--teleop.type` | `rby1_leader_arm` | 등록된 텔레오퍼레이터 종류다. |
| `--teleop.id` | 미지정 | 리더암을 구분하는 이름이다. |
| `--dataset.fps` | `30` | 초당 목표 프레임 수다. 양의 정수로 지정한다. |
| `--dataset.single_task` | YAML의 `task_prompt` | 직접 지정한 문장을 그대로 저장한다. |
| `--dataset.push_to_hub` | `false` | `true`면 녹화 종료 시 Hub 업로드를 요청한다. |
| `--dataset.private` | 미지정 | 새 Hub 저장소를 비공개로 만들려면 `true`를 지정한다. |
| `--dataset.tags` | 미지정 | Hub 태그 목록이다. 예를 들어 `--dataset.tags='["pilot"]'`로 지정한다. |
| `--dataset.no_stamp` | `false` | `true`면 새 데이터와 메타데이터 경로에 시간 접미사를 붙이지 않는다. |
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

`--help` 또는 `-h`로 요약을 본다. `--dataset.vcodec`은 `--dataset.rgb_encoder.vcodec`의 별칭이다. 두 이름을 동시에 쓰면 중복으로 처리한다. 표에 없는 LeRobot의 `robot.*`, `teleop.*`, `dataset.*` 세부 옵션도 선택한 플러그인과 설치 버전에서 지원하면 그대로 사용할 수 있다.

## 기준 코드

- `rby1_resfit/data/record_with_stages.py`
- `third_party/lerobot/src/lerobot/configs/dataset.py`
- `third_party/lerobot/src/lerobot/configs/video.py`
- `third_party/lerobot/src/lerobot/scripts/lerobot_record.py`
