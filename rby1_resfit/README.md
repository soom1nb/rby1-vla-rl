# VLA-RL Project 12 · RB-Y1 왼손 삽입

왼손으로 커넥터를 집고 오른손으로 헤드를 잡아 왼손에 다시 건넨다. 오른쪽 손목 카메라로 커넥터와 포트를 비추며 왼손으로 삽입한다. π0.5가 전체 작업의 16차원 목표를 생성한다. 정렬부터 체결까지 ResFiT가 **왼팔 7개 관절만** 보정한다. 이 폴더와 같은 저장소의 `rby1-openpi`, `rby1-lerobot`, `third_party/lerobot_conversion`을 함께 사용한다.

**현재 검증 범위**는 모의 녹화, 변환, SDK 오프라인 운동학, 합성 데이터 학습·재개, 명령을 보내지 않는 정책 재생, 평가 집계, 그리고 실장비 실행기(`executor/robot_run.py`)의 **mock** 실행이다. 실행기는 로봇에서 아직 돌리지 않았다. 녹화, 기존 비동기 클라이언트, 실행기의 `--real` 단계는 실제 장비를 움직일 수 있다. 아래 검증 명령은 장비에 연결하지 않는다.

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

1. [수집 안내 §7](../docs/05_data_collection.md)에 따라 `./rby1-record --mock --dataset.repo_id=local/resfit_mock --dataset.num_episodes=1 --dataset.push_to_hub=false`로 확인한다. 실장비의 카메라 시리얼은 `configs/robot.yaml`에서 관리한다. `--real`은 기존 `--stage.mock=false --stage.confirm_real=true`와 같다. 이때는 실제 로봇이 움직인다.
2. `Recording episode`가 나오면 전체 시연을 시작한다. 포트 앞 정밀 정렬 시작은 `a`, 완전 체결은 `1`, 실패는 `0`이다. 실장비 정렬 전용 시연은 `a`부터 프레임을 저장한다. `→`는 판정 없이 구간을 끝내고 `←`는 저장 전 시연을 버린다. `q`로 세션을 종료한다. [녹화 키](../docs/recording_keys.md)를 참조한다.
3. [검수·변환 §6, 파일럿 §8](../docs/05_data_collection.md)을 따른다. 녹화가 끝나면 LeRobot `push_to_hub`가 세션을 HF에 올린다. [GPU 서버에서 받을 때](../docs/recording_options.md#hugging-face-hub-업로드와-다운로드)는 `hf download <ID> --repo-type dataset --local-dir <폴더>`를 쓴다. 한 세션은 바로 검수할 수 있다. 같은 조건으로 수집한 여러 세션은 `rby1_resfit.data.merge_sessions`로 합친다. 원본 v3와 별도 JSON·NPZ를 보관한다. 실제 성공 시연 중 검수 통과분만 새 v2.1에 저장하고 `meta/resfit_selection.json`에 출처를 남긴다.
4. [π0.5 학습·서빙](../docs/06_pi05_finetune_eval.md)에 따라 파일럿과 본 학습을 분리한다. 전체 작업 시연의 앞부분도 π0.5 학습에 사용한다. 이후 RL에는 원본 v3의 정렬 이후 구간만 사용한다.

## 3. 오프라인 RL 버퍼 만들기

[운동학](executor/kinematics.py)은 SDK로 로컬 Model M v1.2 URDF를 읽는다. 같은 파지로 정렬한 포트 입구 자세와 완전 체결 자세를 짝으로 측정한다. [기록 도구](tools/capture_port_pairs.py)가 로봇 상태만 읽어(명령 없음) `pairs.npz`를 만든다. 텔레옵으로 자세를 잡은 채 다른 터미널에서 `a`(입구) → `i`(체결)를 5쌍 이상 누르고 `w`로 저장한다. `approach_q`와 `inserted_q`는 같은 순서의 모양 `[N,26]`인 SDK 관절 위치다. 왼손 EE 위치의 평균 변위가 포트 +Z가 된다. 이 방향과 깊이를 실제 영상과 대조한다. 기구 또는 파지 자세가 달라지면 다시 측정한다.

아래 예시는 출력 경로와 체크포인트 ID를 실제 실험에 맞춰 사용한다. 서버 로그의 `Checkpoint id`는 설정 이름, 실험 이름, 스텝 폴더명 순서다. 같은 이름으로 가중치를 교체하면 구분할 수 없으므로 실험 이름을 재사용하지 않는다. 사설망 추론은 원본 영상을 전송하며 인증·암호화가 없다. 기본 주소는 이 PC다.

```bash
run="$HOME/rb_runs/connector_01"
raw="$HOME/rb_data/rby1_connector_insertion_merged_20261216"   # merge_sessions 출력(docs/05 §6)
mkdir -p "$run/online"
python -m rby1_resfit.tools.capture_port_pairs --output "$run/pairs.npz"   # 로봇 상태 읽기만
python -m rby1_resfit.tools.calibrate_port "$run/pairs.npz" "$run/port.npz"
python -m rby1_resfit.data.precompute_base_actions \
  --root "$raw" --output "$run/demos" --calibration "$run/port.npz" \
  --host 127.0.0.1 --port 5555 --checkpoint-id pi05_rby1_connector/connector_v1/5000
```

- 메타데이터 경로는 `<raw>/resfit_meta/`다. 내부 폴더가 없으면 예전 `<raw>_resfit_meta/`를 자동으로 읽는다. 다른 곳에 있다면 `--meta-dir`을 쓴다. 자동 정렬 진입 시점이 없거나 수동 표시와 15프레임 넘게 다르면 영상 확인과 사유 메모가 필요하다.
- 정렬 시작에 청크를 초기화한다. 매번 40개 중 0~19번만 순서대로 소비한다. 시연의 기본 행동은 해당 관측을 서버에 재생해 구한다. 학습 정답은 시연자가 보낸 관절·그리퍼 목표다.
- N개 관측에서 N−1개 전이를 만든다. 마지막 관측은 리셋 전 체결 상태다. 마지막 상태의 기본 행동은 직전 값으로 채우며 종료 시 다음 가치를 쓰지 않는다.
- `manifest.json`은 모든 에피소드를 쓴 뒤에 생긴다. `suggested_scale_m`은 시연과 기본 정책의 차이를 계산한 후보이며 장비 설정에 자동 적용하지 않는다.

## 4. 학습과 전송 없는 재생

```bash
mkdir -p "$run/online"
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

## 6. 실장비 실행기

[실행기](executor/robot_run.py)는 `mock` → `dry` → `base_only` → `zero` → `train`·`eval`·`ab`·`full` 순서만 허용한다(ADR-039, ADR-043). `mock`은 로봇에 접속하지 않고 이 코드 버전으로 모든 송신 단계를 대역으로 한 번 돌려 `dry`를 연다. 앞 단계 통과 기록이 없거나 [safety.yaml](configs/safety.yaml)에 빈 값(null)이 있으면 시작하지 않는다. 접속 단계(dry 포함)는 `--real`, robot.yaml `executor.allow_real: true`, safety.yaml 승인자·날짜가 모두 필요하다. 실로봇 `ab`는 평가용 시작 자세 목록(`--catalogue`, `--start-tolerance`)이 필요하다(ADR-044). UPC에 git이 없으면 배포 전에 `python -m rby1_resfit.tools.deploy_stamp`로 코드 버전 스탬프를 만든다(ADR-045). 단계 기준과 정지 절차는 [안전 §0, §2](../docs/08_safety.md), 키와 명령 예는 [런북](../docs/09_operations_runbook.md), A/B와 전체 작업 기록은 [평가 §5](../docs/10_evaluation_protocol.md)에 있다. learner는 옆PC GPU에서 [learner 서비스](rl/learner_service.py)로 돈다(CUDA 필수).

로봇 없이 확인하는 명령이다. `mock`은 `runs/stage_log.jsonl`에 기록되어 `dry`를 연다. 같은 코드로 `mock`을 다시 돌리면 그 뒤 단계(`dry`, `base_only`, `zero`) 통과가 취소된다. 증거 파일이 지워지면 통과로 치지 않으므로 `--run`은 재부팅에도 남는 경로에 둔다.

```bash
# [개발PC 또는 UPC] cd <레포 루트>
./verify.sh                                                   # 단위 테스트 + 완료 기준 1~10(docs/merge/verify_result.md)
python -m rby1_resfit.e2e 7                                   # 완료 기준 하나만
python -m rby1_resfit.executor.robot_run mock --run ~/rb_runs/mock   # 송신 단계 전부를 대역으로 한 번
d=$(mktemp -d)/mock
python -m rby1_resfit.executor.robot_run mock-setup --output "$d"
C="--mock --calibration $d/port.npz --safety $d/safety.yaml --init $d/init.pt"
python -m rby1_resfit.executor.robot_run base_only $C --run "$d/base" --mock-verdicts 1,05
python -m rby1_resfit.executor.robot_run train $C --run "$d/train" --learner "$d/learner" --demos "$d/demos" \
  --rl-config "$d/rl.yaml" --episodes 3 --mock-verdicts 1,s,05
```
