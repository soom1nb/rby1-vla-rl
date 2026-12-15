# RB-Y1 실로봇 RL 실행기

실행 진입점은 `python -m rby1_resfit.executor.loop`다. 저장소 루트에서 `source ./env.sh`로 UPC용 환경을 선택한다. 모의 실행은 장비와 네트워크에 접근하지 않는다. 현장 연결 및 실물 정지는 미검증 상태다.

## 장비 없이 사용할 명령

```bash
source ./env.sh
run=$(mktemp -d)
python -m rby1_resfit.executor.loop --mode train --attempts 2 --run "$run"
python -m rby1_resfit.executor.loop --mode eval --full-task --run "$run"
python -m rby1_resfit.executor.loop --mode base_only --run "$run"
```

각 모의 실행은 합성 모델로 독립적으로 시작한다. `mock_online`, `mock_checkpoints`, `mock_full`, `mock_evaluation`에 저장하며 실측 데이터와 섞지 않는다.

[시작 자세와 평가 기록](15_evaluation.md)에서 모의 A/B 실행과 전체 작업 집계 예시를 확인한다.

## 현장에서 준비할 파일

1. UPC에서 `python -m rby1_resfit.tools.setup_cameras`로 카메라 세 대를 위치별로 지정한다. 로컬에만 저장되는 `rby1_resfit/configs/robot.local.yaml`을 만든다. 이미 사본이 있다면 시리얼과 새 지시문을 확인한다. 실녹화 예시는 [수집 절차](05_data_collection.md)를 따른다.
2. [제조사 안내](https://rainbowrobotics.github.io/rby1-dev/)와 현장 절차에 따라 담당자가 장비를 준비한다. 포트 자세 수집기는 준비 동작이나 조작 명령을 보내지 않는다. `python -m rby1_resfit.tools.record_pairs --read-device --output "$run/pairs.npz"`에서 포트 입구와 완전 체결 상태마다 Enter를 누른다. 최소 5쌍을 기록한다. r은 현재 쌍 재기록, q는 저장 없이 종료다.
3. [버퍼 생성 절차](../rby1_resfit/README.md#3-오프라인-rl-버퍼-만들기)에 따라 port.npz를 만들고 포트 방향과 깊이를 실물에 대조한다. 시연 사전 계산에 앞서 아래 4번의 rule을 채우고 `--safety`로 로컬 설정을 지정한다. 규칙이 다른 기존 체크포인트는 현장 실행에서 거부한다. π0.5 서버 ID, 시연, init.pt의 설정이 같아야 한다.
4. `cp -n rby1_resfit/configs/safety.yaml rby1_resfit/configs/safety.local.yaml`로 사본을 만든다. 관절별 실측 한계, 양손 작업 범위, 보정 크기, 실제 그리퍼 엔코더 양 끝 값, 시간 제한, 포트 및 정책 ID를 입력한다. 양팔 순서는 오른팔, 왼팔이다. 빈 값과 합성 체크포인트는 거부한다. 전체 작업의 작업공간은 정렬 전용과 별도로 검토한다.
5. 그리퍼는 이미 보정된 상태여야 한다. 실행기는 전원, 서보, 원점 복귀, 제어기 오류 복구, 준비 자세 이동을 자동 수행하지 않는다. 시도 사이에는 담당자가 수동으로 리셋하고 새로 시작한다. 다른 제어기가 동시에 명령을 보내면 안 된다.

## 실행 인자

[단계 검사와 GPU 분리 학습](16_integration.md)을 참고한다. 현장 순서는 관측 전용 dry → 정렬 base_only → zero → 학습·보정 평가다. 앞 단계를 다시 시작하면 해당 단계부터 다시 통과해야 한다. 모의 실행은 현장 통과 기록을 만들지 않는다.

| 옵션 | 동작 |
|---|---|
| 기본 | 모의 입력과 축소 모델 |
| `--dry` | 실장비 읽기와 π0.5 추론, 제안값 검사. 명령 스트림을 만들지 않는다. 정렬 구간 전용 |
| `--real` | 실제 전송 경로. 현장 승인 후 로컬 설정에서 allow_real도 켜야 한다. 실측 및 독립 정지 확인 전에는 사용하지 않는다 |
| `--mode base_only` | π0.5 단독 평가. RL 체크포인트 생략 가능 |
| `--mode zero` | 초기 actor의 보정 0을 제안과 전송 결과 양쪽에서 검사 |
| `--stage-log` | 여러 실행 폴더에서 공유하는 현장 단계 기록 파일 |
| `--mode blind` | [배정된 정렬 평가](15_evaluation.md). 실제 시도는 평가용 기준 자세와 허용 오차가 필요하다 |
| `--mode eval` | 학습한 보정을 탐색 노이즈 없이 사용 |
| `--mode train` | 시도별 저장, 학습, 새 체크포인트 저장. 단일 PC는 `--demos`, 분리 학습은 `--learner` 사용 |
| `--full-task` | 전체 작업 평가 전용. 왼손 최초 파지, 오른손 헤드 파지와 왼손 놓기, 왼손 재파지와 오른손 놓기 순서를 관측한 다음 포트 앞에서 청크를 새로 요청한다 |
| `--attempts`, `--max-steps` | 반복 횟수와 시도당 명령 수 상한. 기본값은 1회, 450스텝이며 현장 한계를 초과할 수 없다 |

관측 전용 예시는 다음과 같다. `run`은 실측 시연과 체크포인트가 있는 실험 폴더로 지정한다. 기본 서버 주소는 루프백이며 별도 서버는 `--host`와 `--port`로 지정한다.

```bash
python -m rby1_resfit.executor.loop --dry --mode base_only --max-steps 30 \
  --run "$run" --robot rby1_resfit/configs/robot.local.yaml \
  --safety rby1_resfit/configs/safety.local.yaml \
  --calibration "$run/port.npz"
```

단일 PC 학습은 기존 `--checkpoint`와 `--demos "$run/demos"`를 사용한다. `--device`는 학습기 및 actor 장치다. 학습기를 같은 프로세스에서 실행하므로 업데이트가 끝난 뒤 다음 시도를 시작한다. 별도 GPU 서버에서 π0.5를 서빙할 수 있다. 재시작할 때 동일한 run, demos 및 최신 체크포인트를 지정한다. 기존 NPZ와 해시를 대조하고 저장됐지만 학습이 끝나지 않은 시도는 먼저 복원한다.

- 수동 리셋 후 `r`을 한 번 누르면 한 시도가 시작된다. 키에서 손을 떼도 동작이 계속된다. 1은 성공, 0은 실패 종료 후 정렬 2~8 또는 전체 작업 0~8을 입력해 유형 선택, x는 무효, s는 소프트웨어 정지, q는 종료다. 키보드를 물리적 비상정지로 사용할 수 없다.
- 독립 프로세스가 운영자 중단 요청, 부모 프로세스, 주기 신호와 토크·전류를 감시한다. [SDK의 1초 hold](https://rainbowrobotics.github.io/rby1-dev/sdk/controllers/generated/control_hold_time_and_minimum_time.html)는 목표 도달 후 유지 시간이다. 1초 안에 물리적으로 멈춘다는 보장은 없다. 팔 취소와 별도 버스의 그리퍼 동작을 현장에서 각각 확인해야 한다.
- 정상 시도는 online, evaluation, full에 분리한다. attempts에는 결과와 시각·상태 로그를 두고 무효 시도는 버퍼에서 제외한다. timing.npz의 trace 열은 직전 관측 시각, 명령 시각, 다음 관측 시각, 이후 각 26축 위치·토크·전류·중력이다. 30 Hz는 목표 주기다. 실측 지연, 카메라 방향과 동기화, 운영자 중단, 통신 두절, 제어 종료를 장비 담당자가 확인해야 한다.
