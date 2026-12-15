# VLA-RL Project 12 · RB-Y1 왼손 삽입

[시연 녹화 키 안내표](../docs/recording_keys.md) · [포트 보정, 단계 검사와 GPU 분리 학습](../docs/16_integration.md)

왼손으로 먼저 집고 오른손으로 헤드를 잡아 방향을 맞추며 왼손에 다시 건넨 뒤 오른손은 보드를 지지한다. π0.5가 전체 작업의 16차원 목표를 생성한다. 정렬부터 체결까지 ResFiT가 **왼팔 7개 관절만** 보정한다. 이 폴더와 같은 저장소의 `rby1-openpi`, `rby1-lerobot`, `third_party/lerobot_conversion`을 함께 사용한다.

**현재 검증 범위**는 모의 녹화, 변환, SDK 오프라인 운동학, 합성 데이터 학습·재개, 명령을 보내지 않는 정책 재생과 평가 집계다. [실행기와 장비 어댑터](../docs/14_live_rl.md)를 추가했다. 장비 연결 및 물리적 정지는 아직 검증하지 않았다. 녹화와 기존 비동기 클라이언트는 실제 장비를 움직일 수 있다. 아래 검증 명령은 장비에 연결하지 않는다.

[시작 자세 추출, 눈가림 A/B와 전체 작업 평가](../docs/15_evaluation.md)에서 실행 예시와 영상 판정 방법을 확인한다.

## 1. 저장소 최상위 폴더에서 확인하기

```bash
./verify.sh
```

매번 새 임시 경로를 출력한다. 테스트 통과 후 `smoke/`에 합성 시연, 실패·성공 시도, `mock.pt`, `shadow.npz`가 생긴다. 축소 모델에서 시도 10스텝과 Critic 업데이트 21회가 실행된다. `other_channels_changed`가 false인지 확인한다. 성공·실패는 지정된 모의 판정이며 성능 수치로 쓰지 않는다.

Python 3.12, LeRobot 0.6.2, rby1-sdk 0.10.0, PyTorch, NumPy, SciPy, Pillow, PyYAML, PyArrow, libx264 지원 PyAV, msgpack, pyzmq와 로컬 플러그인을 준비한다. 비동기 클라이언트 검사에는 grpcio 1.73.1 이상과 호환 protobuf도 필요하다. Python 3.11 이상에서 제공하는 파일 해시 API를 사용한다. OpenPI는 [별도 고정 환경](../docs/06_pi05_finetune_eval.md)을 사용한다.

플러그인이 다른 사본에서 로드되지 않게 저장소 루트에서 아래 환경 변수를 설정한다. `verify.sh`는 검증 중에 자동으로 설정한다.

```bash
source ./env.sh
python -c "import lerobot_robot_rby1 as rb; print(rb.__file__)"
```

## 2. 파일럿과 시연 수집

1. [수집 안내 §7](../docs/05_data_collection.md)에서 모의 녹화를 먼저 확인한다. 실제 장비에서는 `python -m rby1_resfit.tools.setup_cameras`로 장비 전용 설정을 만든다. 주소, Model M 1.2, 장치 목록을 검증한다. 실장비 녹화에는 `--stage.mock=false`와 `--stage.confirm_real=true`가 모두 필요하다.
2. 전체 시연은 정렬 시작에서 `a`를 누른다. 실장비 정렬 전용 시연은 `a`를 누른 뒤 녹화를 시작한다. 완전 체결은 `1`, 실패는 `0`이다. 단순 종료 `→`는 성공을 뜻하지 않는다. `q`로 중단한 시연은 제외한다.
3. [검수·변환 §6, 파일럿 §8](../docs/05_data_collection.md)을 따른다. 원본 v3와 별도 JSON·NPZ를 유지한다. 검수 통과한 실제 성공 시연만 새 v2.1 데이터에 다시 번호를 붙여 넣는다. `meta/resfit_selection.json`이 원본 ID와 변환 결과를 연결한다.
4. [π0.5 학습·서빙](../docs/06_pi05_finetune_eval.md)에 따라 파일럿과 본 학습을 분리한다. 전체 작업 시연의 앞부분도 π0.5 학습에 사용한다. 이후 RL에는 원본 v3의 정렬 이후 구간만 사용한다.

## 3. 오프라인 RL 버퍼 만들기

[운동학](executor/kinematics.py)은 SDK로 로컬 Model M v1.2 URDF를 읽는다. 같은 파지로 정렬한 포트 입구 자세와 완전 체결 자세를 짝으로 측정한다. `pairs.npz`의 `approach_q`와 `inserted_q`는 각각 같은 순서의 5쌍 이상, 모양 `[N,26]`인 SDK 관절 위치다. 왼손 EE 위치의 평균 변위가 포트 +Z가 된다. 이 방향과 깊이를 실제 영상과 대조한다. 기구 또는 파지 자세가 달라지면 다시 측정한다.

아래 예시는 출력 경로와 체크포인트 ID를 실제 실험에 맞춰 사용한다. 서버 로그의 `Checkpoint id`는 설정 이름, 실험 이름, 스텝 폴더명 순서다. 같은 이름으로 가중치를 교체하면 구분할 수 없으므로 실험 이름을 재사용하지 않는다. 사설망 추론은 원본 영상을 전송하며 인증·암호화가 없다. 기본 주소는 이 PC다.

```bash
run="$HOME/rb_runs/connector_01"
raw="$HOME/rb_data/rby1_connector_insertion"
mkdir -p "$run/online"
python -m rby1_resfit.tools.calibrate_port "$run/pairs.npz" "$run/port.npz"
python -m rby1_resfit.data.precompute_base_actions \
  --root "$raw" --output "$run/demos" --calibration "$run/port.npz" \
  --safety rby1_resfit/configs/safety.local.yaml --host 127.0.0.1 --port 5555 --checkpoint-id pi05_rby1_connector/connector_v1/5000
```

- 기본 메타데이터 경로는 `<raw>_resfit_meta`다. 다른 곳에 있다면 `--meta-dir`을 쓴다. 현장 rule을 먼저 채운다. 자동 정렬 진입이 없거나 마지막 프레임에 진입하면 버퍼 생성을 중단한다. 수동 표시와 15프레임 넘게 다르면 영상 확인과 사유 메모가 필요하다.
- 정렬 시작에 청크를 초기화한다. 매번 40개 중 0~19번만 순서대로 소비한다. 시연의 기본 행동은 해당 관측을 서버에 재생해 구한다. 학습 정답은 시연자가 보낸 관절·그리퍼 목표다.
- N개 관측에서 N−1개 전이를 만든다. 마지막 관측은 리셋 전 체결 상태다. 마지막 상태의 기본 행동은 직전 값으로 채우며 종료 시 다음 가치를 쓰지 않는다.
- `manifest.json`은 모든 에피소드를 쓴 뒤에 생긴다. `suggested_scale_m`은 시연과 기본 정책의 차이를 계산한 후보이며 장비 설정에 자동 적용하지 않는다.

## 4. 학습과 전송 없는 재생

```bash
python -m rby1_resfit.rl.train --demos "$run/demos" --online "$run/online" --output "$run/init.pt"
```

온라인 폴더가 비어 있으면 정규화 통계와 출력 0인 초기 모델을 저장한다. 이 단계의 학습 횟수는 0이다. [세션 함수](executor/session.py)의 `run_attempt`가 한 시도마다 체크포인트와 고정된 π0.5 식별자·캘리브레이션·지시문을 확인한다. 검증된 환경 어댑터가 필요하다. `mode="train"`에서 받은 NPZ를 `online/000001.npz`처럼 시간순으로 보존한다. 평가·모의 파일은 별도 폴더에 둔다. 새 에피소드가 생기면 다음과 같이 학습한다.

```bash
python -m rby1_resfit.rl.train --demos "$run/demos" --online "$run/online" \
  --resume "$run/init.pt" --output "$run/step_01.pt"
python -m rby1_resfit.executor.run shadow --checkpoint "$run/step_01.pt" \
  --episode "$run/online/000001.npz" --output "$run/proposals_01.npz"
```

- [학습 기본값](configs/rl.yaml)은 초기 수집 3,000스텝, Critic 단독 5,000회, 이후 UTD 4, 배치 256, 시연과 온라인 각 절반, 3-step, γ=0.995, Q 10개 중 타깃에 2개, Actor 지연 4회다. CPU 검증용 축소 설정과 구분한다. GPU 사용 시 학습에 `--device cuda`를 준다.
- [버퍼](rl/replay.py)는 최종 전송 목표와 프레임별 역자코비안·회전을 보존한다. [학습기](rl/learner.py)는 시점 t+k에서 기본 목표와 변환을 함께 가져온다. 실패, 부분 삽입, 시간 초과는 보상 0으로 종료한다. 무효 시도와 평가 시도는 학습에서 제외한다.
- [학습 CLI](rl/train.py)는 시연 해시, 기존 온라인 파일 이름·내용과 설정을 대조한다. 10개 단위 중간 저장과 최종 저장 모두 새 파일을 쓴다. `--resume`은 이전 시도도 다시 읽어 버퍼를 복원하고 새 시도만 학습한다.
- [FullTaskPreview](executor/session.py)는 전체 작업 관측을 순서대로 받아 보정 전후 후보를 반환한다. 정렬 전에는 기본 행동을 유지한다. 정렬 진입 시 새 청크로 시작하고 종료 또는 이탈 뒤에는 명령을 만들지 않는다.

## 5. 실험 전 확인

[환경 계약](executor/episode_runner.py)의 실제 장비 구현과 독립적인 정지 감시, 30 Hz 주기, 리셋 동작, 명령 유지 만료 동작, 카메라 시간 동기화는 현장 검증이 필요하다. [사전 검사](safety/checks.py)는 양팔 토크·전류·추종 오차, 관절·속도·작업공간, 관측 시간을 확인한다. [안전 설계](../docs/08_safety.md)의 미측정값을 운영 한계로 채우지 않았다. 현재 버전은 한계 초과 시 명령을 거부한다. 프로그램이 장비의 물리적 정지를 보장하지 않는다.

[평가 안내](../docs/10_evaluation_protocol.md)에 따라 같은 초기 조건에서 동기 실행기 `base_only`와 `eval`을 비교한다. 전체 작업 결과는 별도로 집계한다. [코드 검토 반영 내역](../docs/13_integration.md)에서 검증 범위를 확인할 수 있다.
