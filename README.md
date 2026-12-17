# Rainbow_Robotics_Dev

## RB-Y1 왼손 삽입 시연 녹화

LeRobot 환경에서 이 저장소 최상위 폴더로 이동한다. `./rby1-record`는 `env.sh`를 자동으로 읽고 저장소의 LeRobot 녹화 루프를 실행한다. 기존 `lerobot-record` 명령도 그대로 사용할 수 있지만, 프로젝트의 정렬·판정·토크 기록은 `./rby1-record`로 수집한다.

**명령행에 쓴 값이 우선한다.** 생략한 옵션에는 프로젝트와 LeRobot 기본값을 사용한다. 예를 들어 `--dataset.fps=15`로 녹화하면 영상·프레임·별도 기록도 15 Hz 기준이다. 프로젝트 학습용은 기존 기준인 30 Hz와 왼손 삽입 지시문을 유지한다. [녹화 인자와 예시](docs/recording_options.md)를 참고한다.

음성 안내는 기본으로 켜진다. 끄려면 `--play_sounds=false`를 추가한다. 기본 저장 위치는 로컬이다. `--dataset.push_to_hub=true`를 지정하면 녹화 종료 후 HF에 녹화별 `소유자/이름_YYYYMMDD_HHMMSS` 데이터셋을 만들고 최상위에 `data/`, `meta/`, `videos/`, `resfit_meta/`를 올린다. 예전 방식은 `--stage.hub_layout=sessions`로 지정한다. 새 저장소는 기본 비공개다. [이전 녹화 업로드와 GPU 서버 다운로드](docs/recording_options.md#hugging-face-hub-업로드)를 참고한다.

**녹화 후 Hugging Face에 공개하기**

UPC에서 `hf auth login`으로 로그인한 뒤 `hf auth whoami`로 계정을 확인한다. 아래 `USERNAME`을 쓰기 권한이 있는 계정이나 조직 이름으로 교체한다. `--real`은 실제 로봇과 그리퍼를 연결하므로 장비를 준비한 뒤 실행한다.

```bash
./rby1-record --real --stage.mode=full \
  --dataset.repo_id=USERNAME/vlarl_real --dataset.num_episodes=25 \
  --dataset.push_to_hub=true --dataset.private=false
```

저장된 에피소드가 있으면 녹화 종료 후 `USERNAME/vlarl_real_YYYYMMDD_HHMMSS`로 전송한다. 완료 로그의 **Visualize Dataset** 링크 또는 데이터셋 카드의 같은 버튼으로 첫 시연을 연다. 영상과 관절 기록, 판정, 토크가 공개된다. `--dataset.private=false`를 빼면 새 저장소는 비공개다.

**장비 없이 확인하기**

```bash
./rby1-record --help
./rby1-record --mock --dataset.repo_id=local/resfit_mock --dataset.num_episodes=1 --dataset.episode_time_s=10
```

**실장비 녹화**는 로봇과 그리퍼가 움직인다. 실장비와 모의 녹화 모두 기본으로 `rby1_resfit/configs/robot.yaml`을 읽는다. UPC의 이 파일에 카메라 시리얼 3개가 이미 설정돼 있으면 그대로 사용한다. 처음에는 `source ./env.sh` 후 `python -m rby1_resfit.tools.setup_cameras`로 시리얼만 설정할 수 있다. [이전 설정에서 시리얼 옮기기](docs/recording_options.md#카메라-설정)를 참고한다. 장비별 시리얼은 Git에 커밋하지 않는다.

```bash
./rby1-record --real --dataset.repo_id=local/rby1_connector_pilot --dataset.num_episodes=4 --dataset.episode_time_s=120
```

- `Recording episode 0`부터 첫 시연을 시작한다. 왼손으로 집고 오른손으로 헤드를 잡아 왼손에 다시 건넨다. 오른쪽 손목 카메라에 커넥터와 포트가 보이는 상태에서 왼손으로 포트 앞 정밀 정렬을 시작할 때 `a`, 완전 체결 시 `1`, 실패 시 `0`을 누른다.
- `←`는 저장 전 다시 찍기, `→`는 현재 구간 종료, `q`는 세션 종료다. `→`만으로 성공 처리되지 않는다. 인코딩 중에는 `q`만 받는다.
- 같은 ID로 반복 실행하면 매번 날짜와 시간이 붙은 **새 폴더**가 생긴다. 새 세션은 `data/`, `meta/`, `videos/`, `resfit_meta/`를 담은 `dataset=…` 폴더 하나를 보관한다. 이전 형식은 세션 옆의 `<세션>_resfit_meta/`도 함께 보관한다. `--dataset.root="$HOME/datasets/vlarl"`로 저장 위치를 고정해도 새 세션에 시간이 붙는다.
- 이미 수집한 데이터는 [수집 안내 §6](docs/05_data_collection.md)에서 단일 세션 검수 또는 여러 ID 병합 방법을 확인한다.

[수집용 키](docs/recording_keys.md) · [파일럿과 검수](docs/05_data_collection.md) · [학습 및 실행기](rby1_resfit/README.md)
