# rby1-vla-rl · RB-Y1 왼손 삽입

왼손으로 커넥터를 집고 오른손으로 헤드를 잡아 방향을 맞춘 뒤 왼손으로 다시 받는다. 오른손으로 보드를 지지하고 왼손으로 삽입한다. π0.5가 전체 동작을 예측하고, 정렬과 삽입 단계에서는 ResFiT가 왼팔의 7개 관절만 보정한다.

## 모의 테스트 실행

[개발 환경](#개발-환경)을 준비한 다음, 클론한 저장소의 최상위 폴더에서 실행한다.

```bash
./verify.sh
```

현재 폴더의 LeRobot과 RB-Y1 플러그인을 불러오는지 검사한 뒤 테스트와 모의 학습을 실행한다. 실제 장비에 연결하지 않는다. 결과에서 `OK`, `"updates": 21`, `"other_channels_changed": false`를 확인한다. 임시 출력 경로는 로그 첫 부분에 표시된다.

## 작업 순서

| 단계 | 열어 볼 파일 |
|---|---|
| 프로젝트 범위와 진행 상태 | [계획서](ref/project_plan.pdf) · [ResFiT 논문](ref/resfit_paper.pdf) · [통합 검증 내역](13_integration.md) |
| 시연 녹화와 검수 | [녹화 설정](../rby1_resfit/configs/robot.yaml) · [수집 절차](05_data_collection.md) · [검수 코드](../rby1_resfit/data/qa_episodes.py) |
| π0.5 파인튜닝 | [학습과 서빙](06_pi05_finetune_eval.md) · [OpenPI 설정](../rby1-openpi/src/openpi/training/config.py) |
| 왼손 삽입 RL | [실행 안내](../rby1_resfit/README.md) · [학습 설정](../rby1_resfit/configs/rl.yaml) · [학습기](../rby1_resfit/rl/learner.py) · [실행기](../rby1_resfit/executor/episode_runner.py) |
| 장비 검증과 평가 | [안전 설계](08_safety.md) · [A/B 평가](10_evaluation_protocol.md) |

[실행기와 정지 감시](14_live_rl.md), [시작 자세와 평가](15_evaluation.md)를 구현했다. 카메라 시리얼, 포트 보정, 실측 한계와 현장 정지 검증은 남아 있다. 실제 시연 데이터와 학습된 모델 가중치는 포함하지 않았다.

## 개발 환경

[필요한 패키지](../rby1_resfit/README.md)를 설치하고 저장소 최상위 폴더에서 `source ./env.sh`를 실행한다. `./verify.sh`는 이 설정을 자동으로 불러온다.

저장소의 `.venv`를 우선 사용한다. 가상환경이 다른 위치에 있다면 `git config --local rby1.venv "/path/to/venv"`에 실제 절대 경로를 지정한다. 이 값은 해당 PC의 Git 설정에만 저장된다. 두 설정이 없으면 현재 셸의 Python을 사용한다.

OpenPI는 별도 버전의 LeRobot을 사용한다. **새 터미널**에서 [OpenPI 안내](06_pi05_finetune_eval.md)에 따라 `rby1-openpi/uv.lock`으로 환경을 구성한다. UPC와 GPU 서버 예시의 `~/rb`는 각 원격 장비의 경로다.

## 소스 구성

- `rby1_resfit/`에 녹화, 시연 변환, 포트 좌표계, 학습·평가와 테스트가 있다. `rby1-lerobot/`과 `rby1-sdk/`에 장비 플러그인과 SDK 소스, Model M URDF가 있다.
- `third_party/lerobot/`에 개발 PC에서 사용한 LeRobot 0.6.2 소스와 패키지 파일을 담았다. `third_party/lerobot_conversion/`은 검수된 시연의 변환기, `third_party/residual-offpolicy-rl/`은 참고 구현이다.
- [사용한 소스 버전](../SOURCE_VERSIONS.txt)과 [초기 파일 해시](../SOURCE.sha256)를 기록했다. 저장소 최상위 폴더에서 `sha256sum -c SOURCE.sha256`으로 초기 파일을 대조할 수 있다.
